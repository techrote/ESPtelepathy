"""Software-only capability, bounds and native measurement contracts."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host.esptelepathy_host import board

ROOT = Path(__file__).resolve().parents[2]


def declared_gate_fixture() -> dict:
    """Invented in-memory parser input, never physical evidence or a firmware default."""
    value = board.attestation_template("simulated-parser-fixture")
    value.update(
        evidence="measured",
        verification="verified",
        physical_board_id="simulated-gate-fixture",
        hardware_id="02:00:00:00:00:01",
        actual_revision="simulated-test-only",
        verification_file="verification.txt",
        verification_sha256="a" * 64,
        operator="software-unit-test",
        pin_ownership_verified=True,
        verified_gpio=[1, 2, 3, 4, 5, 6, 7],
    )
    return value


class BoardTests(unittest.TestCase):
    def test_reference_cannot_authorize_hardware(self) -> None:
        reference = board.load_reference_profile()
        self.assertFalse(reference["purchased_unit_verified"])
        self.assertEqual(reference["stock_touch_gpio"], list(range(1, 8)))
        self.assertEqual(reference["stock_digital_probe_gpio"], list(range(33, 41)))
        self.assertFalse(board.capability_report()["physical_gate_passed"])
        template = board.attestation_template()
        board.validate_attestation(template, require_verified=False)
        with self.assertRaisesRegex(board.BoardError, "pending"):
            board.authorize_claims(template, touch=[1])

    def test_mac_pin_and_unknown_board_refusals(self) -> None:
        declaration = declared_gate_fixture()
        result = board.authorize_claims(
            declaration, touch=[1, 7], runtime_mac=declaration["hardware_id"]
        )
        self.assertEqual(result["used_gpio"], [1, 7])
        self.assertFalse(result["physical_execution_authorized"])
        for change in (
            {"runtime_mac": "02:00:00:00:00:02"},
            {"touch": [8]},
            {"touch": [33]},
            {"post_frame_probe": True},
            {"led": True},
            {"probes": [33]},
        ):
            with self.subTest(change=change), self.assertRaises(board.BoardError):
                board.authorize_claims(declaration, **change)
        declaration["profile_sha256"] = "b" * 64
        with self.assertRaisesRegex(board.BoardError, "exact"):
            board.validate_attestation(declaration)

    def test_output_prerequisites_cannot_be_skipped(self) -> None:
        declaration = declared_gate_fixture()
        declaration["verified_gpio"].extend([14, 33])
        with self.assertRaises(board.BoardError):
            board.authorize_claims(declaration, probes=[33])
        declaration["memory_package_checked"] = True
        with self.assertRaises(board.BoardError):
            board.authorize_claims(declaration, probes=[33])
        declaration["output_loads_checked"] = True
        result = board.authorize_claims(declaration, probes=[33])
        self.assertEqual(result["duration_limit_us"], 5_000_000)
        with self.assertRaises(board.BoardError):
            board.authorize_claims(declaration, led=True)
        declaration.update(
            led_mapping_verified=True,
            led_polarity_verified=True,
            logical_to_physical=list(reversed(range(64))),
        )
        board.authorize_claims(declaration, led=True)
        declaration["logical_to_physical"][0] = declaration["logical_to_physical"][1]
        with self.assertRaisesRegex(board.BoardError, "permutation"):
            board.validate_attestation(declaration)

    def test_bad_types_and_raised_limits_reject(self) -> None:
        baseline = declared_gate_fixture()
        for field, value in (
            ("verified_gpio", [True]),
            ("led_max_component", 9),
            ("led_max_total_rgb", 513),
            ("output_loads_checked", 1),
            ("hardware_id", "bad"),
            ("evidence", "simulated"),
            ("verification_sha256", "bad"),
            ("schema_version", True),
        ):
            test = copy.deepcopy(baseline)
            test[field] = value
            with self.subTest(field=field), self.assertRaises(board.BoardError):
                board.validate_attestation(test)

    def test_verification_document_hash_and_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="etp-attestation-test-") as directory:
            root = Path(directory)
            # Artificial parser fixture only; never copied to a capture or firmware build.
            proof = b"SIMULATED SOFTWARE TEST. This is not physical verification.\n"
            (root / "verification.txt").write_bytes(proof)
            declaration = declared_gate_fixture()
            declaration["verification_sha256"] = hashlib.sha256(proof).hexdigest()
            path = root / "test.json"
            path.write_text(json.dumps(declaration), encoding="utf-8")
            self.assertEqual(
                board.load_attestation(path)["physical_board_id"], "simulated-gate-fixture"
            )
            header = board.attestation_c_header(declaration)
            self.assertIn("etp_load_operator_profile", header)
            self.assertIn('#define ETP_OPERATOR_BOARD_ID "simulated-parser-fixture"', header)
            self.assertIn(
                '#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 "'
                + declaration["profile_sha256"]
                + '"',
                header,
            )
            (root / "verification.txt").write_bytes(b"changed")
            with self.assertRaisesRegex(board.BoardError, "hash mismatch"):
                board.load_attestation(path)
            declaration["verification_file"] = "../outside.txt"
            path.write_text(json.dumps(declaration), encoding="utf-8")
            with self.assertRaisesRegex(board.BoardError, "safe relative"):
                board.load_attestation(path)

    def test_duplicate_attestation_fields_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="etp-attestation-test-") as directory:
            path = Path(directory) / "bad.json"
            path.write_text('{"schema_version":1,"schema_version":2}', encoding="utf-8")
            with self.assertRaisesRegex(board.BoardError, "duplicate"):
                board.load_attestation(path)


class MeasurementNativeTests(unittest.TestCase):
    def test_portable_firmware_gates_and_validity(self) -> None:
        compiler = shutil.which("cc") or shutil.which("gcc")
        self.assertIsNotNone(compiler, "C compiler required for portable firmware checks")
        components = ROOT / "firmware/components"
        with tempfile.TemporaryDirectory(prefix="etp-measurement-test-") as directory:
            temporary = Path(directory)
            subprocess.run(
                [
                    sys.executable,
                    str(components / "board/generate_profile.py"),
                    str(board.REFERENCE_PATH),
                    str(temporary / "etp_reference_profile.h"),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            executable = temporary / "measurement-test"
            command = [
                compiler,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                "-fsanitize=undefined",
                "-I",
                str(temporary),
            ]
            for component in ("board", "experiment", "touch_rx"):
                command.extend(["-I", str(components / component / "include")])
            command.extend(
                [
                    str(ROOT / "host/tests/native_measurement/test_measurement_core.c"),
                    str(components / "board/etp_board.c"),
                    str(components / "experiment/etp_experiment.c"),
                    str(components / "touch_rx/etp_touch.c"),
                    "-o",
                    str(executable),
                ]
            )
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            run = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, "")
            evidence = json.loads(run.stdout)
            self.assertEqual(evidence["result"], "PASS")
            self.assertEqual(evidence["evidence"], "simulated")
            self.assertLessEqual(evidence["profile_bytes"], 512)
            self.assertLessEqual(evidence["sample_bytes"], 128)


if __name__ == "__main__":
    unittest.main()
