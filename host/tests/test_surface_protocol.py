"""Software-only negative controls and portable C/Python interoperability."""
from __future__ import annotations

import ctypes as ct
import dataclasses
import itertools
import json
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from host.esptelepathy_host.effects import EFFECTS, pixel_rgb, render_frame, render_surface
from host.esptelepathy_host.protocol import (
    ACK,
    ACK_BODY,
    ANNOUNCE,
    ANNOUNCE_BODY,
    HELLO,
    OBSERVATION,
    OBSERVATION_BODY,
    ClockMap,
    Message,
    PeerTable,
    QuietScheduler,
    SlotPlan,
    decode_message,
    encode_message,
    hello_payload,
    observation_from_message,
)
from host.esptelepathy_host.topology import TopologyTracker, Transform, solve_topology

MAC = bytes.fromhex("020000000001")
SENDER = int.from_bytes(MAC, "big")
ROOT = Path(__file__).resolve().parents[2]


def golden_vectors():
    value = json.loads((ROOT / "host/tests/fixtures/espnow-v1-golden.json").read_text())
    for vector in value["vectors"]:
        message = Message(vector["kind"], int(vector["sender_id_hex"], 16),
                          int(vector["boot_id_hex"], 16), vector["seq"],
                          vector["capabilities"], vector["sender_t_us"],
                          vector["evidence"], bytes.fromhex(vector["payload_hex"]))
        yield message, bytes.fromhex(vector["packet_hex"])


def hello(seq=0, boot=0x1020304050607080, time=100):
    return Message(HELLO, SENDER, boot, seq, 1, time, "simulated", hello_payload("sim-a"))


def edge(source="sim-a", target="sim-b", dx=8, dy=0, q=0, **changes):
    value = {"source": source, "target": target, "status": "accepted", "evidence": "simulated",
             "confidence": 0.95, "t_us": 100, "ttl_us": 1000,
             "transform": {"dx": dx, "dy": dy, "quarter_turns": q}, "reason": "synthetic_test",
             "support": {"origin": "inference", "clock_scope": "replay", "source_hashes": ["a" * 64]}}
    value.update(changes)
    return value


class ProtocolTests(unittest.TestCase):
    def test_frozen_all_kind_vectors(self):
        kinds = set()
        for message, packet in golden_vectors():
            kinds.add(message.kind)
            self.assertEqual(encode_message(message), packet)
            self.assertEqual(decode_message(packet), message)
        self.assertEqual(kinds, {1, 2, 3, 4, 5})

    def test_golden_identity(self):
        packet = encode_message(hello(seq=0xFFFFFFFE))
        self.assertEqual(packet[:44].hex(), "455450310101020000000200000000011020304050607080fffffffe00000001000000000000006400140000")
        self.assertEqual(packet[44:-4].hex(), "0100000073696d2d610000000000000000000000")
        self.assertEqual(decode_message(packet), hello(seq=0xFFFFFFFE))

    def test_all_single_bit_errors(self):
        packet = encode_message(hello())
        for byte in range(len(packet)):
            for bit in range(8):
                bad = bytearray(packet)
                bad[byte] ^= 1 << bit
                with self.assertRaises(ValueError):
                    decode_message(bytes(bad))

    def test_reserved_version_length_and_identity(self):
        packet = encode_message(hello())
        for offset, value in ((4, 2), (7, 1), (42, 1), (44, 2), (47, 1)):
            bad = bytearray(packet)
            bad[offset] = value
            bad = bytes(bad[:-4]) + struct.pack("!I", zlib.crc32(bad[:-4]))
            with self.assertRaises(ValueError):
                decode_message(bad)
        for bad in (packet + b"x", packet[:40], b"x" * 1_000_000):
            with self.assertRaises(ValueError):
                decode_message(bad)
        for key, bad in (("seq", True), ("boot_id", 0), ("capabilities", 64), ("sender_t_us", -1)):
            with self.assertRaises(ValueError):
                encode_message(dataclasses.replace(hello(), **{key: bad}))

    def test_payload_types_and_serial_refusal(self):
        payloads = [
            (ANNOUNCE, ANNOUNCE_BODY.pack(7, 1000000, 20000, 5000, 200, SENDER, 0, 2, 3, 0, 991)),
            (ACK, ACK_BODY.pack(7, 12, 1, 1002000, 200)),
            (OBSERVATION, OBSERVATION_BODY.pack(SENDER + 1, -2048, 512, 3, 1, 30000, 1000, b"\x12" * 32, 100)),
        ]
        for kind, payload in payloads:
            message = dataclasses.replace(hello(), kind=kind, payload=payload)
            self.assertEqual(decode_message(encode_message(message)), message)
        serial = ANNOUNCE_BODY.pack(7, 1000000, 20000, 5000, 200, SENDER, 0, 1, 1, 3, 991)
        with self.assertRaises(ValueError):
            encode_message(dataclasses.replace(hello(), kind=ANNOUNCE, payload=serial))

    def test_unknown_cannot_smuggle_pose(self):
        for status, digest in ((0, b"\x12" * 32), (1, b"\0" * 32)):
            payload = OBSERVATION_BODY.pack(SENDER + 1, -2048, 0, 1, status, 20000, 1000, digest, 100)
            with self.assertRaises(ValueError):
                encode_message(dataclasses.replace(hello(), kind=OBSERVATION, payload=payload))

    def test_wrap_loss_stale_duplicate(self):
        table = PeerTable()
        table.ingest(encode_message(hello(seq=0xFFFFFFFE)), mac=MAC, now_us=1000)
        self.assertEqual(table.ingest(encode_message(hello(seq=1, time=200)), mac=MAC, now_us=2000)["loss"], 2)
        self.assertEqual(table.ingest(encode_message(hello(seq=1, time=200)), mac=MAC, now_us=3000)["reason"], "duplicate")
        self.assertEqual(table.ingest(encode_message(hello(seq=0, time=150)), mac=MAC, now_us=4000)["reason"], "out_of_order")
        state = table.snapshot(5002000)[0]
        self.assertEqual((state["state"], state["lost"], state["physical_adjacency"]), ("stale", 2, "unknown"))

    def test_identity_clocks_and_evidence(self):
        table = PeerTable()
        self.assertEqual(table.ingest(encode_message(hello()), mac=b"\x02\0\0\0\0\x02", now_us=1)["reason"], "identity_mac_mismatch")
        table.ingest(encode_message(hello()), mac=MAC, now_us=2)
        self.assertEqual(table.ingest(encode_message(hello(seq=1, time=99)), mac=MAC, now_us=3)["reason"], "sender_clock_regressed")
        self.assertEqual(table.ingest(encode_message(dataclasses.replace(hello(seq=1), evidence="measured")), mac=MAC, now_us=4)["reason"], "evidence_changed")
        with self.assertRaises(ValueError):
            table.ingest(encode_message(hello(seq=2)), mac=MAC, now_us=3)

    def test_reboot_history_is_bounded_without_replay_eviction(self):
        table = PeerTable()
        for boot in range(1, 6):
            self.assertEqual(table.ingest(encode_message(hello(boot=boot)), mac=MAC, now_us=boot * 100)["status"], "accepted")
        self.assertEqual(table.ingest(encode_message(hello(boot=1)), mac=MAC, now_us=600)["reason"], "retired_boot_replay")
        self.assertEqual(table.ingest(encode_message(hello(boot=6)), mac=MAC, now_us=700)["reason"], "boot_history_full_operator_reset_required")

    def test_capacity_and_bad_labels(self):
        table = PeerTable(max_peers=1)
        table.ingest(encode_message(hello()), mac=MAC, now_us=1)
        other = dataclasses.replace(hello(), sender_id=SENDER + 1)
        self.assertEqual(table.ingest(encode_message(other), mac=(SENDER + 1).to_bytes(6, "big"), now_us=2)["reason"], "peer_capacity")
        for label in ("", "x" * 16, "with spaces", "nul\0word"):
            with self.assertRaises(ValueError):
                hello_payload(label)

    def test_observation_time_mapping_and_expiry(self):
        payload = OBSERVATION_BODY.pack(SENDER + 1, -2048, 0, 1, 1, 30000, 1000, b"\x12" * 32, 500)
        message = dataclasses.replace(hello(), kind=OBSERVATION, payload=payload)
        identities = {SENDER: "sim-a", SENDER + 1: "sim-b"}
        live = observation_from_message(message, identities=identities, local_observed_us=1000, now_us=2000, clock_scope="replay")
        self.assertEqual(live["status"], "accepted")
        self.assertEqual((live["source"], live["target"]), ("sim-a", "sim-b"))
        self.assertEqual(live["support"]["radio_target_id"], f"{SENDER + 1:012x}")
        self.assertEqual(live["support"]["radio_boot_id"], "1020304050607080")
        self.assertFalse(live["support"]["authenticated"])
        stale = observation_from_message(message, identities=identities, local_observed_us=1000, now_us=1000500, clock_scope="replay")
        self.assertEqual((stale["status"], stale["transform"]), ("unknown", None))

    def test_observation_cannot_relabel_payload_target_or_hide_identity(self):
        payload = OBSERVATION_BODY.pack(SENDER + 1, -2048, 0, 1, 1, 30000, 1000, b"\x12" * 32, 500)
        message = dataclasses.replace(hello(), kind=OBSERVATION, payload=payload)
        for identities in ({SENDER: "sim-a", SENDER + 2: "sim-c"},
                           {SENDER: "same", SENDER + 1: "same"},
                           {True: "sim-a", SENDER + 1: "sim-b"},
                           {SENDER: "sim-a", SENDER + 1: "invalid label"}):
            with self.subTest(identities=identities), self.assertRaises(ValueError):
                observation_from_message(message, identities=identities, local_observed_us=1000, now_us=2000, clock_scope="replay")
        with self.assertRaises(ValueError):
            observation_from_message(message, identities={SENDER: "a", SENDER + 1: "b"},
                                     local_observed_us=1000, now_us=2000, clock_scope=None)


class SchedulerTests(unittest.TestCase):
    def scheduler(self, **changes):
        plan = SlotPlan(11, 100000, peers=(SENDER, SENDER + 1), repeats=2, uncertainty_us=100)
        return QuietScheduler(dataclasses.replace(plan, **changes))

    def arm(self, scheduler):
        for peer in scheduler.plan.peers:
            self.assertTrue(scheduler.acknowledge(peer, experiment_id=11, now_us=100))
        scheduler.arm(101)

    def test_malformed_clock_values_never_authorize_timing(self):
        mapping = ClockMap(0, 100, 1_000_000)
        for now in (float("nan"), -1, True, 2**64):
            with self.subTest(now=now), self.assertRaises(ValueError):
                mapping.local(100_000, now_us=now, guard_us=5000)
            with self.assertRaises(ValueError):
                self.scheduler().acknowledge(SENDER, experiment_id=11, now_us=now)
        scheduler = self.scheduler()
        self.arm(scheduler)
        with self.assertRaises(ValueError):
            scheduler.state(100_000, radio_off_confirmed=1)
        self.assertTrue(scheduler.state(100_000, radio_off_confirmed=True)["probe_allowed"])

    def test_ack_loss_collision_and_late_ack_refuse(self):
        scheduler = self.scheduler()
        scheduler.acknowledge(SENDER, experiment_id=11, now_us=100)
        with self.assertRaises(ValueError):
            scheduler.arm(1000)
        self.assertFalse(scheduler.acknowledge(SENDER + 1, experiment_id=12, now_us=1000))
        self.assertFalse(scheduler.acknowledge(SENDER + 1, experiment_id=11, now_us=95000))
        with self.assertRaises(ValueError):
            self.scheduler(peers=(SENDER, SENDER))

    def test_software_guard_is_not_physical_quiet(self):
        scheduler = self.scheduler()
        self.arm(scheduler)
        self.assertFalse(scheduler.state(95000)["tx_allowed"])
        state = scheduler.state(100000, radio_off_confirmed=False)
        self.assertEqual((state["probe_allowed"], state["sample_valid"], state["missed_slots"]), (False, False, 1))
        self.assertFalse(scheduler.state(100010, radio_off_confirmed=True)["probe_allowed"])

    def test_no_late_probe_replay_or_hidden_drops(self):
        scheduler = self.scheduler()
        self.arm(scheduler)
        self.assertTrue(scheduler.state(100010, radio_off_confirmed=True)["probe_allowed"])
        self.assertFalse(scheduler.state(100020, radio_off_confirmed=True)["probe_allowed"])
        self.assertEqual(scheduler.state(130101, radio_off_confirmed=True)["missed_slots"], 1)
        end = scheduler.state(220000, radio_off_confirmed=True)
        self.assertEqual((end["phase"], end["missed_slots"]), ("finished", 2))
        scheduler.abort()
        self.assertFalse(scheduler.state(220001)["tx_allowed"])

    def test_guard_only_visit_counts_missed_capture(self):
        scheduler = self.scheduler()
        self.arm(scheduler)
        scheduler.state(95000)
        self.assertEqual(scheduler.state(120001)["missed_slots"], 1)

    def test_clock_mapping_and_duration_bound(self):
        mapping = ClockMap(2000, 100, 2000000)
        self.assertEqual(mapping.local(100000, now_us=10000, guard_us=5000), 102000)
        for now, guard in ((100000, 5000), (0, 99), (2000001, 5000)):
            with self.assertRaises(ValueError):
                mapping.local(100000, now_us=now, guard_us=guard)
        with self.assertRaises(ValueError):
            self.scheduler(repeats=64, duration_us=2000000)


class TopologyTests(unittest.TestCase):
    def test_center_rotation_inverse(self):
        for q in range(4):
            t = Transform(8, 2, q)
            self.assertTrue(t.then(t.inverse()).equal(Transform()))
            self.assertEqual(t.point(3.5, 3.5), (11.5, 5.5))
        self.assertEqual(Transform(0, 0, 1).point(0, 0), (7, 0))

    def test_rotated_offset_chain_with_radio_only_peer(self):
        result = solve_topology([edge(q=1, dy=2), edge("sim-b", "sim-c", q=2)], now_us=200, nodes=["radio-only"])
        self.assertEqual(result["frames"]["sim-c"]["transform"], {"dx": 8.0, "dy": 10.0, "quarter_turns": 3})
        self.assertEqual(result["frames"]["radio-only"]["status"], "isolated")
        self.assertFalse(result["physical_adjacency_claim"])

    def test_cycle_permutations(self):
        edges = [edge("a", "b", q=1), edge("b", "c", q=1), edge("c", "d", q=1), edge("d", "a", q=1)]
        expected = solve_topology(edges, now_us=200)
        self.assertEqual(expected["counts"]["accepted"], 4)
        for ordering in itertools.permutations(edges):
            self.assertEqual(solve_topology(ordering, now_us=200), expected)

    def test_inconsistent_cycle_quarantined_and_no_shared_effect_frame(self):
        edges = [edge("a", "b", q=1), edge("b", "c", q=1), edge("c", "d", q=1), edge("d", "a", q=0)]
        result = solve_topology(edges, now_us=200)
        self.assertEqual(result["accepted"], [])
        self.assertIn("inconsistent_cycle", result["components"][0]["reasons"])
        surface = render_surface(result, tick=42)
        self.assertTrue(all(t["coordinate_mode"] == "local_fallback" for t in surface["tiles"].values()))

    def test_slot_conflict_not_ranked_away(self):
        result = solve_topology([edge(), edge("sim-a", "sim-c", confidence=0.8)], now_us=200)
        self.assertEqual(result["accepted"], [])
        self.assertIn("multiple_neighbors_in_slot", result["components"][0]["reasons"])

    def test_no_mixed_evidence_laundering(self):
        result = solve_topology([edge(), edge("sim-b", "sim-c", evidence="derived")], now_us=200)
        self.assertEqual(result["accepted"], [])
        self.assertIn("mixed_evidence_component", result["components"][0]["reasons"])

    def test_unknown_stale_low_score_local_fallback(self):
        for observation, now in [(edge(status="unknown", transform=None, confidence=0), 200),
                                 (edge(confidence=0.2), 200), (edge(), 1100)]:
            result = solve_topology([observation], now_us=now, confidence_min=0.75)
            self.assertEqual(result["accepted"], [])
            self.assertTrue(all(t["coordinate_mode"] == "local_fallback" for t in render_surface(result, tick=1)["tiles"].values()))

    def test_unsupported_geometry_and_provenance(self):
        cases = [edge(dx=9), edge(dx=8, dy=8), edge(dx=float("nan")), edge(status="unknown")]
        mirrored = edge()
        mirrored["transform"]["mirrored"] = True
        cases.append(mirrored)
        wrong_clock = edge()
        wrong_clock["support"]["clock_scope"] = "remote"
        cases.append(wrong_clock)
        manual = edge()
        manual["support"]["origin"] = "manual"
        cases.append(manual)
        for case in cases:
            result = solve_topology([case], now_us=200)
            self.assertEqual(result["accepted"], [])
            self.assertEqual(len(result["rejected"]), 1)

    def test_revocation_and_same_timestamp_conflict(self):
        tracker = TopologyTracker()
        tracker.update(edge(), now_us=200)
        tracker.update(edge(q=1), now_us=200)
        self.assertEqual(tracker.snapshot(201)["accepted"], [])
        tracker.update(edge(t_us=250), now_us=300)
        self.assertEqual(len(tracker.snapshot(301)["accepted"]), 1)
        tracker.update(edge(t_us=350, status="ambiguous", transform=None, confidence=0), now_us=400)
        self.assertEqual(tracker.snapshot(401)["accepted"], [])
        with self.assertRaises(ValueError):
            tracker.snapshot(400)

    def test_tracker_retains_detached_input_and_output_provenance(self):
        tracker = TopologyTracker()
        value = edge()
        tracker.update(value, now_us=200)
        value["transform"]["dy"] = 2
        value["support"]["source_hashes"][0] = "b" * 64
        first = tracker.snapshot(201)
        self.assertEqual(first["accepted"][0]["transform"]["dy"], 0)
        self.assertEqual(first["accepted"][0]["support"]["source_hashes"], ["a" * 64])
        first["accepted"][0]["support"]["source_hashes"][0] = "c" * 64
        first["history"][0]["event"] = "mutated"
        second = tracker.snapshot(202)
        self.assertEqual(second["accepted"][0]["support"]["source_hashes"], ["a" * 64])
        self.assertEqual(second["history"][0]["event"], "accepted")

    def test_future_observation_never_activates_later(self):
        tracker = TopologyTracker(nodes=("sim-a", "sim-b"))
        self.assertFalse(tracker.update(edge(t_us=500), now_us=200))
        self.assertEqual(tracker.snapshot(600)["accepted"], [])
        self.assertTrue(tracker.update(edge(t_us=700), now_us=700))
        self.assertEqual(len(tracker.snapshot(701)["accepted"]), 1)
        with self.assertRaises(ValueError):
            tracker.snapshot(float("nan"))
        self.assertEqual(len(tracker.snapshot(702)["accepted"]), 1)

    def test_provenance_allocation_and_explicit_clock_bounds(self):
        for extra in ("x" * 32769, [0] * 1025, {"n": 2**1000}, float("inf")):
            value = edge()
            value["support"]["extra"] = extra
            self.assertEqual(solve_topology([value], now_us=200)["accepted"], [])
        nested = edge()
        nested["support"]["loop"] = nested
        self.assertEqual(solve_topology([nested], now_us=200)["accepted"], [])
        malformed_identity = edge()
        malformed_identity["source"] = malformed_identity
        rejected = solve_topology([malformed_identity], now_us=200)
        self.assertIsNone(rejected["rejected"][0]["source"])
        json.dumps(rejected)  # Malformed references must not escape into output.
        value = edge()
        value["support"].pop("clock_scope")
        with self.assertRaises(ValueError):
            solve_topology([value], now_us=200, clock_scope=None)

    def test_capacity(self):
        with self.assertRaises(ValueError):
            solve_topology([edge()] * 129, now_us=200)
        with self.assertRaises(ValueError):
            solve_topology([], now_us=200, nodes=[str(i) for i in range(33)])


class CMessage(ct.Structure):
    _fields_ = [("kind", ct.c_uint8), ("evidence", ct.c_uint8), ("sender_id", ct.c_uint64),
                ("boot_id", ct.c_uint64), ("seq", ct.c_uint32), ("capabilities", ct.c_uint32),
                ("sender_t_us", ct.c_uint64), ("payload_len", ct.c_uint16), ("payload", ct.c_uint8 * 64)]


class CFrame(ct.Structure):
    _fields_ = [("dx_q8", ct.c_int32), ("dy_q8", ct.c_int32), ("quarter_turns", ct.c_uint8)]


class CPlan(ct.Structure):
    _fields_ = [("experiment_id", ct.c_uint32), ("epoch_us", ct.c_uint64),
                ("duration_us", ct.c_uint32), ("guard_us", ct.c_uint32), ("uncertainty_us", ct.c_uint32),
                ("peers", ct.c_uint64 * 8), ("peer_count", ct.c_uint8), ("repeats", ct.c_uint8), ("radio_quiet", ct.c_bool)]


class CScheduler(ct.Structure):
    _fields_ = [("plan", CPlan), ("acknowledged", ct.c_uint8), ("armed", ct.c_bool), ("aborted", ct.c_bool),
                ("last_now_us", ct.c_uint64), ("next_expiry", ct.c_uint16), ("accounted", ct.c_uint8 * 64)]


class CState(ct.Structure):
    _fields_ = [("phase", ct.c_int), ("slot", ct.c_uint16), ("missed_slots", ct.c_uint16),
                ("scheduled_us", ct.c_uint64), ("peer", ct.c_uint64), ("lateness_us", ct.c_int64),
                ("tx_allowed", ct.c_bool), ("probe_allowed", ct.c_bool), ("sample_valid", ct.c_bool),
                ("radio_quiet_confirmed", ct.c_bool)]


class PortableCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if compiler is None:
            raise unittest.SkipTest("portable C checks require a C compiler; mandatory in CI")
        cls.tmp = tempfile.TemporaryDirectory(prefix="etp-portable-")
        library = Path(cls.tmp.name) / "libetp.so"
        components = ROOT / "firmware/components"
        command = [compiler, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared", "-fPIC"]
        for name in ("espnow_link", "scheduler", "surface"):
            command += ["-I", str(components / name / "include")]
        command += [str(components / "espnow_link/etp_link.c"),
                    str(components / "scheduler/etp_scheduler.c"), str(components / "surface/etp_surface.c"),
                    "-o", str(library)]
        subprocess.run(command, check=True, capture_output=True)
        cls.lib = ct.CDLL(str(library))
        cls.lib.etp_link_decode.argtypes = [ct.c_void_p, ct.c_size_t, ct.POINTER(CMessage)]
        cls.lib.etp_link_encode.argtypes = [ct.POINTER(CMessage), ct.c_void_p, ct.c_size_t, ct.POINTER(ct.c_size_t)]
        cls.lib.etp_surface_pixel.argtypes = [ct.c_int32, ct.c_int32, ct.c_uint32, ct.c_int, ct.c_uint8, ct.c_void_p]
        cls.lib.etp_surface_pixel.restype = ct.c_bool
        cls.lib.etp_surface_render.argtypes = [ct.POINTER(CFrame), ct.c_uint32, ct.c_int, ct.c_uint8, ct.c_void_p]
        cls.lib.etp_surface_render.restype = ct.c_bool
        cls.lib.etp_scheduler_init.argtypes = [ct.POINTER(CScheduler), ct.POINTER(CPlan)]
        cls.lib.etp_scheduler_init.restype = ct.c_bool
        cls.lib.etp_scheduler_ack.argtypes = [ct.POINTER(CScheduler), ct.c_uint64, ct.c_uint32, ct.c_uint64]
        cls.lib.etp_scheduler_ack.restype = ct.c_bool
        cls.lib.etp_scheduler_arm.argtypes = [ct.POINTER(CScheduler), ct.c_uint64]
        cls.lib.etp_scheduler_arm.restype = ct.c_bool
        cls.lib.etp_scheduler_state.argtypes = [ct.POINTER(CScheduler), ct.c_uint64, ct.c_bool, ct.POINTER(CState)]
        cls.lib.etp_scheduler_state.restype = ct.c_bool

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_golden_codec_all_kinds_and_malformed_bytes(self):
        for message, packet in golden_vectors():
            self.assertEqual(encode_message(message), packet)
            output = CMessage()
            self.assertEqual(self.lib.etp_link_decode(packet, len(packet), ct.byref(output)), 0)
            encoded, length = ct.create_string_buffer(112), ct.c_size_t()
            self.assertEqual(self.lib.etp_link_encode(ct.byref(output), encoded, 112, ct.byref(length)), 0)
            self.assertEqual(encoded.raw[:length.value], packet)
        rng = random.Random(94117)
        for _ in range(400):
            packet = rng.randbytes(rng.randrange(0, 180))
            self.assertNotEqual(self.lib.etp_link_decode(packet, len(packet), ct.byref(CMessage())), 0)

    def test_effect_kernels_and_rotated_frame_parity(self):
        rng = random.Random(337)
        rgb = (ct.c_uint8 * 3)()
        for mode, effect in enumerate(EFFECTS):
            for _ in range(150):
                x, y, tick = rng.randrange(-100000, 100000), rng.randrange(-100000, 100000), rng.randrange(2**32)
                self.assertTrue(self.lib.etp_surface_pixel(x, y, tick, mode, 12, rgb))
                self.assertEqual(list(rgb), pixel_rgb(x, y, tick, effect, 12))
            for q in range(4):
                frame = CFrame(-2048, 512, q)
                output = (ct.c_uint8 * 192)()
                self.assertTrue(self.lib.etp_surface_render(ct.byref(frame), 941, mode, 12, output))
                expected = render_frame({"dx": -8, "dy": 2, "quarter_turns": q}, 941, effect)
                self.assertEqual(list(output), [value for pixel in expected for value in pixel])
        self.assertFalse(self.lib.etp_surface_pixel(0, 0, 0, 0, 17, rgb))

    def test_scheduler_cpparities_under_missing_quiet_and_skips(self):
        py = QuietScheduler(SlotPlan(11, 100000, peers=(SENDER, SENDER + 1), repeats=2, uncertainty_us=100))
        cp = CPlan(11, 100000, 20000, 5000, 100, (ct.c_uint64 * 8)(SENDER, SENDER + 1), 2, 2, True)
        cs, result = CScheduler(), CState()
        self.assertTrue(self.lib.etp_scheduler_init(ct.byref(cs), ct.byref(cp)))
        for peer in py.plan.peers:
            py.acknowledge(peer, experiment_id=11, now_us=100)
            self.assertTrue(self.lib.etp_scheduler_ack(ct.byref(cs), peer, 11, 100))
        py.arm(101)
        self.assertTrue(self.lib.etp_scheduler_arm(ct.byref(cs), 101))
        phases = ("unarmed", "waiting", "guard_before", "capture", "guard_after", "finished", "aborted")
        for now, quiet in ((90000, False), (95000, False), (100000, False), (100010, True),
                           (120001, True), (130101, True), (220000, True)):
            expected = py.state(now, radio_off_confirmed=quiet)
            self.assertTrue(self.lib.etp_scheduler_state(ct.byref(cs), now, quiet, ct.byref(result)))
            self.assertEqual(phases[result.phase], expected["phase"])
            self.assertEqual((result.missed_slots, result.probe_allowed, result.tx_allowed),
                             (expected["missed_slots"], expected["probe_allowed"], expected["tx_allowed"]))


if __name__ == "__main__":
    unittest.main()
