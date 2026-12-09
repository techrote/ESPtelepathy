from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from host.esptelepathy_host.dataset import create_dataset
from host.esptelepathy_host.telemetry import (
    MAX_LINE_BYTES,
    CaptureError,
    CaptureState,
    analysis_evidence,
    canonical_json,
    iter_capture,
    make_record,
    strict_json,
    validate_dataset,
    validate_record,
)

RUN = "00000000-0000-4000-8000-000000000001"
SESSION = "00000000-0000-4000-8000-000000000002"


def session(seq=0, evidence="simulated"):
    return make_record(
        record="session",
        run_id=RUN,
        session_id=SESSION,
        board_id="sim-a",
        seq=seq,
        t_us=0,
        evidence=evidence,
        data={
            "physical_board_id": "sim-unit-a",
            "hardware_id": "sim-mac-a",
            "board_profile": "synthetic-v1",
            "board_verification": "simulated",
            "role": "receiver",
            "firmware": {
                "git_sha": "a" * 40,
                "build_config": "synthetic-v1",
                "idf_version": "v6.1",
            },
            "clock": {"unit": "us", "bits": 64, "scope": "local"},
            "capabilities": {"touch_channels": [1, 2]},
            "configurations": {"raw-v1": {"filter": False, "denoise": False}},
        },
    )


def sample(seq=1, t_us=1000):
    return make_record(
        record="touch_sample",
        run_id=RUN,
        session_id=SESSION,
        board_id="sim-a",
        seq=seq,
        t_us=t_us,
        stimulus_id="off",
        data={
            "channel": 1,
            "gpio": 1,
            "raw": 12345,
            "smooth": None,
            "benchmark": None,
            "proximity": None,
            "valid": True,
            "reason": "ok",
            "config_id": "raw-v1",
            "led_state": "off",
            "radio_state": "quiet",
            "denoise": False,
        },
    )


def metadata():
    return {
        "created_utc": "2026-12-08T00:00:00Z",
        "operator": "synthetic-test",
        "protocol": {"id": "golden-v1", "version": 1},
        "environment": {"simulated": True},
        "fixture": {"model": "test-only"},
        "analysis": {"command": ["validate-dataset"]},
        "exclusions": [],
        "simulation": {
            "model": "fixture-only-v1",
            "seed": 5,
            "assumptions": ["no physical coupling claimed"],
        },
    }


class TelemetryTests(unittest.TestCase):
    def test_round_trip_future_fields(self):
        value = sample()
        value["future"] = {"new": [1, 2, 3]}
        self.assertEqual(validate_record(strict_json(canonical_json(value))), value)

    def test_malformed_required_fields(self):
        for key, bad in [
            ("schema_version", 2),
            ("schema_version", True),
            ("schema", "other"),
            ("seq", True),
            ("seq", -1),
            ("seq", 2**32),
            ("t_us", -1),
            ("record", "future"),
            ("evidence", "synthetic"),
            ("run_id", "bad"),
            ("board_id", "bad\n"),
            ("data", []),
        ]:
            with self.subTest(key=key, bad=bad), self.assertRaises(CaptureError):
                value = sample()
                value[key] = bad
                validate_record(value)

    def test_duplicate_nonfinite_large_invalid_utf8_json(self):
        for value in [
            '{"a":1,"a":2}',
            '{"a":NaN}',
            '{"a":Infinity}',
            '{"a":1e1000}',
            '{"a":18446744073709551616}',
            b"\xff\n",
        ]:
            with self.subTest(value=value), self.assertRaises(CaptureError):
                strict_json(value)

    def test_resource_bounds(self):
        for value in ['"' + "a" * MAX_LINE_BYTES + '"', "[" * 18 + "0" + "]" * 18]:
            with self.assertRaises(CaptureError):
                strict_json(value)

    def test_invalid_sample_retained(self):
        value = sample()
        value["data"].update(raw=None, valid=False, reason="scan_timeout")
        state = CaptureState()
        state.accept(session())
        state.accept(value)
        self.assertEqual(state.invalid_samples, 1)
        value["data"]["valid"] = True
        with self.assertRaises(CaptureError):
            validate_record(value)

    def test_digital_pin_cannot_be_touch(self):
        value = sample()
        value["data"].update(channel=33, gpio=33)
        with self.assertRaises(CaptureError):
            validate_record(value)

    def test_sequence_wrap_loss_and_declared_drops(self):
        state = CaptureState()
        for value in [session(0xFFFFFFFE), sample(0xFFFFFFFF), sample(1, 2000)]:
            state.accept(value)
        self.assertEqual(state.gaps, 1)
        state.accept(
            make_record(
                record="event",
                run_id=RUN,
                session_id=SESSION,
                board_id="sim-a",
                seq=2,
                t_us=2000,
                data={"kind": "dropped_sample", "message": "queue overflow", "dropped_records": 1},
            )
        )
        self.assertEqual(state.declared_drops, 1)

    def test_duplicate_stale_clock_regression(self):
        for seq, stamp in [(1, 2000), (0, 2000), (2, 999), (0x80000001, 2000)]:
            with self.subTest(seq=seq), self.assertRaises(CaptureError):
                state = CaptureState()
                for value in [session(), sample(), sample(seq, stamp)]:
                    state.accept(value)

    def test_session_reset_resets_clock(self):
        state = CaptureState()
        state.accept(session())
        state.accept(sample(t_us=999999))
        value = session()
        value["session_id"] = "00000000-0000-4000-8000-000000000003"
        state.accept(value)
        self.assertEqual(len(state.sessions), 2)

    def test_identity_and_config_required(self):
        with self.assertRaises(CaptureError):
            CaptureState().accept(sample())
        state = CaptureState()
        state.accept(session())
        value = sample()
        value["data"]["config_id"] = "unrecorded"
        with self.assertRaises(CaptureError):
            state.accept(value)

    def test_evidence_never_promoted(self):
        state = CaptureState()
        state.accept(session())
        value = sample()
        value["evidence"] = "measured"
        with self.assertRaises(CaptureError):
            state.accept(value)
        with self.assertRaises(CaptureError):
            session(evidence="measured")
        self.assertEqual(analysis_evidence(["simulated"]), "simulated")
        self.assertEqual(analysis_evidence(["measured"]), "derived")
        with self.assertRaises(CaptureError):
            analysis_evidence(["measured", "simulated"])

    def test_frame_definition_hash_and_reference(self):
        frame = make_record(
            record="led_state",
            run_id=RUN,
            session_id=SESSION,
            board_id="sim-a",
            seq=1,
            t_us=1000,
            data={
                "rgb": [[0, 0, 0] for _ in range(64)],
                "frame_id": hashlib.sha256(bytes(192)).hexdigest(),
                "brightness_limit": 12,
                "load": {"total_rgb": 0},
            },
        )
        reference = copy.deepcopy(frame)
        del reference["data"]["rgb"]
        state = CaptureState()
        state.accept(session())
        with self.assertRaises(CaptureError):
            state.accept(reference)
        state = CaptureState()
        state.accept(session())
        state.accept(frame)
        reference["seq"] = 2
        state.accept(reference)
        frame["data"]["rgb"][0][0] = 1
        with self.assertRaises(CaptureError):
            validate_record(frame)

    def test_truncated_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.ndjson"
            path.write_text(canonical_json(session()))
            with self.assertRaisesRegex(CaptureError, "truncated"):
                list(iter_capture(path))


class DatasetTests(unittest.TestCase):
    def test_immutable_roundtrip_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dataset"
            report = create_dataset(
                path, records=[session(), sample()], schedule=[], metadata=metadata()
            )
            self.assertEqual(validate_dataset(path), report)
            with self.assertRaisesRegex(CaptureError, "replace"):
                create_dataset(path, records=[session()], schedule=[], metadata=metadata())
            raw = path / "raw/capture.ndjson"
            raw.write_bytes(raw.read_bytes().replace(b"12345", b"12346"))
            with self.assertRaisesRegex(CaptureError, "SHA-256"):
                validate_dataset(path)

    def test_raw_source_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "source.ndjson"
            data = (json.dumps(session()) + "\n" + json.dumps(sample()) + "\n").encode()
            raw.write_bytes(data)
            create_dataset(Path(tmp) / "dataset", raw_file=raw, schedule=[], metadata=metadata())
            self.assertEqual((Path(tmp) / "dataset/raw/capture.ndjson").read_bytes(), data)
            self.assertEqual(raw.read_bytes(), data)

    def test_failed_creation_not_admitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dataset"
            bad = sample()
            bad["data"]["raw"] = -1
            with self.assertRaises(CaptureError):
                create_dataset(path, records=[session(), bad], schedule=[], metadata=metadata())
            self.assertFalse(path.exists())

    def test_manifest_identity_schedule_path_evidence(self):
        for change in ["schedule", "identity", "traversal", "evidence"]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "dataset"
                create_dataset(
                    root, records=[session(), sample()], schedule=[], metadata=metadata()
                )
                path = root / "manifest.json"
                manifest = json.loads(path.read_text())
                if change == "schedule":
                    (root / "schedule.json").write_text("[1]\n")
                elif change == "identity":
                    manifest["boards"][0]["physical_board_id"] = "another-board"
                elif change == "traversal":
                    manifest["captures"][0]["path"] = "../source.ndjson"
                else:
                    manifest["evidence"] = "measured"
                path.write_text(canonical_json(manifest))
                with self.assertRaises(CaptureError):
                    validate_dataset(root)


if __name__ == "__main__":
    unittest.main()
