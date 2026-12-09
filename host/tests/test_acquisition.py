"""Synthetic transport seams only. No serial port or physical board is accessed."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.esptelepathy_host.acquisition import (
    CAPABILITY_PREFIX,
    CaptureRecorder,
    _check_capabilities,
    acquire_serial,
    validate_plan,
)
from host.esptelepathy_host.dataset import create_dataset
from host.esptelepathy_host.telemetry import (
    MAX_LINE_BYTES,
    CaptureError,
    canonical_json,
    make_record,
    validate_dataset,
)
from host.tests.test_telemetry import RUN, SESSION, metadata, sample, session


def plan():
    return {
        "schema": "esptelepathy.capture-plan",
        "schema_version": 1,
        "operator": "synthetic-test-only",
        "protocol": {"id": "stock-passive-baseline-v1", "version": 1},
        "environment": {
            "power": "fixture-only",
            "surface": "fixture-only",
            "ambient": "fixture-only",
            "nearby_objects": "none",
        },
        "fixture": {
            "id": "test",
            "neighbour_present": False,
            "observed_led_state": "unknown",
            "placement": "simulated",
        },
        "exclusions": [],
    }


def capabilities():
    return {
        "schema_version": 1,
        "passive_capture_compiled": True,
        "operator_profile": True,
        "hardware_id": "02:00:00:00:00:01",
        "board_id": "unit-test-logical",
        "physical_board_id": "unit-test-only",
        "profile_id": "unit-test-profile",
        "profile_sha256": "a" * 64,
        "verification_sha256": "b" * 64,
        "touch_gpio_mask": 254,
        "post_frame_probe": False,
    }


class CapturePlanTests(unittest.TestCase):
    def test_fragmented_legacy_boot_does_not_complete_info_handshake(self):
        """Mock transport only: no physical records or port are created."""
        caps = capabilities()
        caps["verification_file"] = "verification.txt"
        proof = b"Unit test only; no physical verification or hardware exists."
        caps["verification_sha256"] = hashlib.sha256(proof).hexdigest()
        chunks = [
            CAPABILITY_PREFIX + b'{"passive_capture_compiled":true}\n',
            CAPABILITY_PREFIX[:8],
            CAPABILITY_PREFIX[8:] + (canonical_json(caps) + "\n").encode(),
            b"ESPTELEPATHY_STATUS REFUSED unit_test_transport_only\n",
        ]
        writes = []
        clock = [0.0]

        class FakePort:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def open(self):
                assert self.kwargs["port"] is None and self.dtr is False and self.rts is False
                (root / "plan.json").write_text("changed during fake capture")

            def write(self, data):
                writes.append(data)
                return len(data)

            def read(self, count):
                return chunks.pop(0) if chunks else b""

            def close(self):
                pass

        def monotonic():
            clock[0] += 0.1
            return clock[0]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan.json").write_text(canonical_json(plan()))
            (root / "not-a-physical-attestation.json").write_text(canonical_json(caps))
            (root / "verification.txt").write_bytes(proof)
            with (
                patch("host.esptelepathy_host.acquisition.load_attestation", return_value=caps),
                patch("host.esptelepathy_host.acquisition.authorize_claims"),
            ):
                result = acquire_serial(
                    port_name="UNIT-TEST-NO-DEVICE",
                    attestation_path=root / "not-a-physical-attestation.json",
                    plan_path=root / "plan.json",
                    output=root / "capture",
                    seconds=1,
                    operator_present=True,
                    serial_factory=FakePort,
                    monotonic=monotonic,
                )
            self.assertFalse(result["ok"])
            self.assertEqual(writes[0], b"INFO\n")
            self.assertTrue(writes[1].startswith(b"ARM "))
            self.assertEqual(writes[-1], b"ABORT\n")
            self.assertIn("unit_test_transport_only", result["failure"])
            self.assertIsNone(result["dataset"])
            self.assertEqual(
                json.loads((root / "capture/inputs/capture-plan.json").read_bytes()), plan()
            )
            self.assertEqual((root / "capture/inputs/verification.bin").read_bytes(), proof)

    def test_operator_plan_and_no_implicit_stimulus(self):
        self.assertEqual(validate_plan(plan())["fixture"]["observed_led_state"], "unknown")
        for field, value in (("operator", ""), ("schema_version", True), ("environment", {})):
            with self.subTest(field=field), self.assertRaises(CaptureError):
                bad = plan()
                bad[field] = value
                validate_plan(bad)
        bad = plan()
        bad["protocol"]["id"] = "active-probe"
        with self.assertRaises(CaptureError):
            validate_plan(bad)

    def test_no_port_access_without_operator_or_bounded_duration(self):
        calls = []

        def fake(**kwargs):
            calls.append(kwargs)
            raise AssertionError("serial must not open")

        for present, seconds in ((False, 30), (True, 31), (True, float("nan")), (True, 0)):
            with self.assertRaises(CaptureError):
                acquire_serial(
                    port_name="NO-PHYSICAL-PORT",
                    attestation_path=Path("missing.json"),
                    plan_path=Path("missing.json"),
                    output=Path("unused"),
                    operator_present=present,
                    seconds=seconds,
                    serial_factory=fake,
                )
        self.assertFalse(calls)

    def test_diagnostic_profile_and_mac_mismatch_refuse_before_arm(self):
        attestation = {
            "hardware_id": "02:00:00:00:00:01",
            "physical_board_id": "test-only",
            "profile_id": "test-only",
            "verification_sha256": "a" * 64,
        }
        with self.assertRaises(CaptureError):
            _check_capabilities(
                {"schema_version": 1, "passive_capture_compiled": False}, attestation
            )
        caps = {
            "schema_version": 1,
            "passive_capture_compiled": True,
            "operator_profile": True,
            "hardware_id": "02:00:00:00:00:02",
        }
        with self.assertRaisesRegex(CaptureError, "hardware_id"):
            _check_capabilities(caps, attestation)


class CaptureRecorderTests(unittest.TestCase):
    def test_completion_requires_samples_end_framing_and_no_observed_loss(self):
        """Actual byte parser and outcome rule; every record is simulated."""
        cases = (
            ("complete", 2, 0, 0, True, b"", None),
            ("gap", 3, 0, 0, True, b"", "capture_loss_detected"),
            ("declared", 2, 2, 0, True, b"", "capture_loss_detected"),
            ("transport", 2, 0, 1, True, b"", "capture_loss_detected"),
            ("empty", 1, 0, 0, False, b"", "no_touch_samples_captured"),
            ("tail", 2, 0, 0, True, b"partial", "incomplete_console_tail"),
        )
        for name, seq, drops, transport, has_sample, tail, expected in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                recorder = CaptureRecorder(Path(tmp) / "capture", evidence="simulated")
                end = make_record(
                    record="event",
                    evidence="simulated",
                    run_id=RUN,
                    session_id=SESSION,
                    board_id="sim-a",
                    seq=seq,
                    t_us=2000,
                    data={
                        "kind": "capture_end",
                        "message": "duration_complete",
                        "dropped_records": drops,
                    },
                )
                end["transport_drops"] = transport
                records = [session(), *([sample()] if has_sample else []), end]
                recorder.consume(
                    ("\n".join(canonical_json(record) for record in records) + "\n").encode()
                )
                recorder.consume(tail)
                recorder.close()
                self.assertEqual(recorder.completion_failure(), expected)

    def test_fragmented_bytes_crlf_and_console_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = CaptureRecorder(Path(tmp) / "capture", evidence="simulated")
            original = (
                b"boot diagnostic\r\n"
                + (json.dumps(session()) + "\r\n" + json.dumps(sample()) + "\r\n").encode()
            )
            for start in range(0, len(original), 13):
                recorder.consume(original[start : start + 13])
            recorder.close()
            self.assertEqual(recorder.console_path.read_bytes(), original)
            self.assertEqual(recorder.raw_path.read_bytes(), original.split(b"\n", 1)[1])
            self.assertEqual(recorder.summary()["records"], 2)

    def test_malformed_and_duplicate_raw_lines_are_preserved_and_not_admitted(self):
        for bad in (
            b'{"schema":"esptelepathy.capture","schema_version":99}\n',
            (canonical_json(sample()) + "\n").encode(),
        ):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                recorder = CaptureRecorder(Path(tmp) / "capture", evidence="simulated")
                prefix = (
                    canonical_json(session()) + "\n" + canonical_json(sample()) + "\n"
                ).encode()
                recorder.consume(prefix)
                with self.assertRaises(CaptureError):
                    recorder.consume(bad)
                recorder.close()
                self.assertTrue(recorder.invalid_capture)
                self.assertEqual(recorder.raw_path.read_bytes(), prefix + bad)
                with self.assertRaises(CaptureError):
                    create_dataset(
                        Path(tmp) / "dataset",
                        raw_file=recorder.raw_path,
                        schedule=[],
                        metadata=metadata(),
                    )

    def test_wrong_evidence_and_unexpected_run_fail_closed(self):
        for kwargs in (
            {"evidence": "measured"},
            {"run_id": "00000000-0000-4000-8000-000000000099"},
        ):
            with tempfile.TemporaryDirectory() as tmp:
                recorder = CaptureRecorder(Path(tmp) / "capture", **kwargs)
                with self.assertRaises(CaptureError):
                    recorder.consume((canonical_json(session()) + "\n").encode())
                recorder.close()
                self.assertTrue(recorder.invalid_capture)

    def test_info_refusal_bounds_and_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = CaptureRecorder(Path(tmp) / "capture")
            recorder.consume(CAPABILITY_PREFIX + b'{"schema_version":1}\n')
            self.assertIsNone(recorder.capabilities)
            recorder.consume(CAPABILITY_PREFIX + (canonical_json(capabilities()) + "\n").encode())
            self.assertEqual(recorder.capabilities["schema_version"], 1)
            with self.assertRaises(CaptureError):
                recorder.consume(b"ESPTELEPATHY_STATUS REFUSED unverified\n")
            recorder.consume(b"partial-tail")
            recorder.close()
            self.assertEqual(recorder.summary()["incomplete_tail_bytes"], 12)

    def test_valid_prefix_followed_by_bad_framing_is_invalid(self):
        for terminated in (True, False):
            with self.subTest(terminated=terminated), tempfile.TemporaryDirectory() as tmp:
                recorder = CaptureRecorder(Path(tmp) / "capture")
                recorder.consume((canonical_json(session()) + "\n").encode())
                tail = b"z" * MAX_LINE_BYTES + (b"\n" if terminated else b"")
                with self.assertRaises(CaptureError):
                    for start in range(0, len(tail), 4096):
                        recorder.consume(tail[start : start + 4096])
                recorder.close()
                self.assertTrue(recorder.invalid_capture)
                self.assertEqual(recorder.state.records, 1)
        with tempfile.TemporaryDirectory() as tmp:
            recorder = CaptureRecorder(Path(tmp) / "capture")
            recorder.consume((canonical_json(session()) + "\n").encode())
            with patch(
                "host.esptelepathy_host.acquisition.MAX_CAPTURE_BYTES", recorder.saved_bytes + 2
            ):
                with self.assertRaises(CaptureError):
                    recorder.consume(b"trailing bytes")
            recorder.close()
            self.assertTrue(recorder.invalid_capture)

    def test_complete_simulated_capture_and_attachment_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = CaptureRecorder(Path(tmp) / "capture", evidence="simulated")
            end = make_record(
                record="event",
                evidence="simulated",
                run_id=RUN,
                session_id=SESSION,
                board_id="sim-a",
                seq=2,
                t_us=2000,
                data={"kind": "capture_end", "message": "duration_complete", "dropped_records": 0},
            )
            for record in (session(), sample(), end):
                recorder.consume((canonical_json(record) + "\n").encode())
            recorder.close()
            output = Path(tmp) / "dataset"
            create_dataset(
                output,
                raw_file=recorder.raw_path,
                schedule=[],
                metadata=metadata(),
                attachments={"raw/console.bin": recorder.console_path},
            )
            self.assertTrue(validate_dataset(output)["valid"])
            (output / "raw/console.bin").write_bytes(b"tamper")
            with self.assertRaises(CaptureError):
                validate_dataset(output)

    def test_attachment_cannot_replace_raw_or_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            attachment = Path(tmp) / "data.bin"
            attachment.write_bytes(b"data")
            for name in ("../escape", "raw/capture.ndjson", "manifest.json"):
                with self.subTest(name=name), self.assertRaises(CaptureError):
                    create_dataset(
                        Path(tmp) / "dataset",
                        records=[session()],
                        schedule=[],
                        metadata=metadata(),
                        attachments={name: attachment},
                    )


if __name__ == "__main__":
    unittest.main()
