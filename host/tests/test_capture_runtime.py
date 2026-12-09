"""Actual firmware control/serialization under synthetic clock, SDK and transport.

These tests create no physical capture. The test seam asserts that the runtime
requests its measured telemetry context, then replaces that context's evidence
with simulated before any record can be emitted. Test profiles, raw counters,
70 ms scan windows and queue scheduling are explicitly artificial.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host.esptelepathy_host import board
from host.esptelepathy_host.telemetry import CaptureState
from host.tests.test_measurement import declared_gate_fixture

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "host/tests/native_runtime"
GIT_SHA = "1234567890abcdef1234567890abcdef12345678"
CONFIG_SHA = "0123456789abcdef" * 4
LOGICAL_ID = "sim-" + "l" * 44
PHYSICAL_ID = "sim-" + "p" * 44


class CaptureRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        compiler = shutil.which("cc") or shutil.which("gcc")
        if compiler is None:
            raise AssertionError("C compiler required for actual runtime contract checks")
        cls.directory = tempfile.TemporaryDirectory(prefix="etp-runtime-test-")
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = Path(cls.directory.name)
        cls.compiler = compiler
        cls.executables: dict[str, Path] = {}
        # Include copies preserve actual implementation bytes while keeping
        # every generated attestation and binary outside the firmware source.
        for source, target in (
            ("firmware/main/etp_capture_runtime.c", "runtime_under_test.c"),
            ("firmware/components/telemetry/etp_telemetry.c", "telemetry_under_test.c"),
        ):
            shutil.copyfile(ROOT / source, cls.root / target)
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "firmware/components/board/generate_profile.py"),
                str(board.REFERENCE_PATH),
                str(cls.root / "etp_reference_profile.h"),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        declaration = declared_gate_fixture()
        declaration.update(board_id=LOGICAL_ID, physical_board_id=PHYSICAL_ID)
        cls.good_header = board.attestation_c_header(declaration)

    def executable(self, variant: str = "good") -> Path:
        if variant in self.executables:
            return self.executables[variant]
        folder = self.root / variant
        folder.mkdir()
        header = self.good_header
        if variant == "absent":
            header = "/* No operator profile: synthetic refusal fixture. */\n"
        elif variant == "stale":
            header = header.replace(
                '#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 "'
                + board.load_reference_profile()["source_sha256"]
                + '"',
                '#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 "' + "0" * 64 + '"',
            )
        elif variant == "legacy":
            header = "\n".join(
                line
                for line in header.splitlines()
                if not line.startswith(
                    (
                        "#define ETP_OPERATOR_BOARD_ID ",
                        "#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 ",
                    )
                )
            )
        (folder / "operator_profile.h").write_text(header, encoding="utf-8")
        command = [
            self.compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-fsanitize=undefined",
            f'-DESPTELEPATHY_GIT_SHA="{GIT_SHA}"',
            f'-DESPTELEPATHY_BUILD_CONFIG_ID="{CONFIG_SHA}"',
        ]
        for include in (
            folder,
            self.root,
            NATIVE / "fakes",
            ROOT / "host/tests/native_measurement/fakes",
            ROOT / "firmware/main",
            *(
                ROOT / "firmware/components" / name / "include"
                for name in ("board", "experiment", "touch_rx", "telemetry")
            ),
        ):
            command.extend(["-I", str(include)])
        executable = folder / "runtime-test"
        command.extend(
            str(path)
            for path in (
                NATIVE / "test_capture_runtime.c",
                ROOT / "firmware/components/board/etp_board.c",
                ROOT / "firmware/components/experiment/etp_experiment.c",
                ROOT / "firmware/components/touch_rx/etp_touch.c",
            )
        )
        command.extend(["-o", str(executable)])
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.executables[variant] = executable
        return executable

    def scenario(self, name: str, variant: str = "good") -> dict:
        result = subprocess.run(
            [str(self.executable(variant)), name], capture_output=True, text=True, timeout=5
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        value = json.loads(result.stdout)
        self.assertEqual(value["evidence"], "simulated")
        self.assertLessEqual(value["maximum_queue_depth"], 8)
        self.assertLess(value["maximum_line_bytes"], 4096)
        state = CaptureState()
        for record in value["records"]:
            self.assertEqual(record["evidence"], "simulated")
            state.accept(record)
        value["capture_summary"] = state.summary()
        return value

    def test_info_is_complete_before_any_arm(self) -> None:
        result = self.scenario("info")
        self.assertEqual((result["opens"], result["requested_measured"]), (0, 0))
        self.assertEqual(result["records"], [])
        self.assertEqual(len(result["capabilities"]), 2)
        self.assertEqual(result["capabilities"][0], result["capabilities"][1])
        capabilities = result["capabilities"][0]
        self.assertEqual(capabilities["schema_version"], 1)
        self.assertTrue(capabilities["operator_profile"])
        self.assertEqual(capabilities["board_id"], LOGICAL_ID)
        self.assertEqual(capabilities["physical_board_id"], PHYSICAL_ID)
        self.assertEqual(capabilities["hardware_id"], "02:00:00:00:00:01")
        self.assertEqual(
            capabilities["profile_sha256"], board.load_reference_profile()["source_sha256"]
        )
        self.assertEqual(capabilities["verification_sha256"], "a" * 64)
        self.assertEqual(capabilities["touch_gpio_mask"], 254)
        self.assertFalse(capabilities["default_drivers_active"])
        self.assertFalse(capabilities["post_frame_probe"])

    def test_usb_driver_is_bounded_and_selected_before_nonblocking_input(self) -> None:
        # The C seam asserts exact buffer bounds and install -> use -> fcntl ->
        # read ordering on the actual runtime path; no USB hardware is involved.
        for name in ("info", "capture"):
            with self.subTest(name=name):
                result = self.scenario(name)
                self.assertEqual(result["usb_installs"], 1)
                self.assertEqual(result["usb_uses"], 1)
                self.assertEqual(result["stdin_configs"], 1)
                self.assertGreater(result["console_reads"], 0)
                self.assertTrue(result["usb_installed"])
                self.assertTrue(result["usb_vfs_driver"])
                self.assertEqual(result["usb_uninstalls"], 0)
                self.assertEqual(result["capabilities"][0]["console_transport"], "usb-serial-jtag")

    def test_usb_startup_failure_never_initializes_touch_or_reads_commands(self) -> None:
        for name, reason in (
            ("usb_install_failure", "usb_console_driver_initialization"),
            ("stdin_failure", "nonblocking_console_required"),
            ("queue_init_failure", "bounded_transport_unavailable"),
            ("tx_task_failure", "bounded_transport_unavailable"),
        ):
            with self.subTest(name=name):
                result = self.scenario(name)
                self.assertEqual(
                    (result["opens"], result["scans"], result["console_reads"]), (0, 0, 0)
                )
                self.assertEqual(result["usb_installs"], 1)
                self.assertFalse(result["usb_installed"])
                self.assertFalse(result["usb_vfs_driver"])
                self.assertEqual(result["records"], [])
                self.assertEqual(result["capabilities"], [])
                self.assertEqual(result["statuses"], [f"REFUSED {reason}"])
                expected = 0 if name == "usb_install_failure" else 1
                for key in ("usb_uses", "usb_releases", "usb_uninstalls", "stdin_configs"):
                    self.assertEqual(result[key], expected)

    def test_profiles_and_mac_refuse_before_touch_initialization(self) -> None:
        for variant in ("absent", "stale", "legacy"):
            with self.subTest(variant=variant):
                result = self.scenario("refusal", variant)
                self.assertFalse(result["capabilities"][0]["operator_profile"])
                self.assertEqual(result["opens"], 0)
                self.assertEqual(result["records"], [])
        for case in ("wrong_mac", "missing_pin", "bounds"):
            with self.subTest(case=case):
                result = self.scenario(case)
                self.assertEqual(result["opens"], 0)
                self.assertEqual(result["records"], [])
                self.assertTrue(all(item.startswith("REFUSED ") for item in result["statuses"]))

    def test_capture_session_capacity_raw_samples_and_duration(self) -> None:
        result = self.scenario("capture")
        self.assertEqual((result["opens"], result["scans"], result["closes"]), (1, 5, 1))
        self.assertEqual(result["requested_measured"], 1)
        session = result["records"][0]
        self.assertEqual(session["board_id"], LOGICAL_ID)
        self.assertEqual(session["data"]["physical_board_id"], PHYSICAL_ID)
        firmware = session["data"]["firmware"]
        self.assertEqual(firmware["git_sha"], GIT_SHA)
        self.assertEqual(firmware["build_config"], CONFIG_SHA)
        self.assertEqual(firmware["idf_version"], "v6.1")
        self.assertEqual(firmware["elf_sha256"], "0" * 64)
        config = session["data"]["configurations"]["stock-passive-1hz-v1"]
        for key, value in {
            "channel_mask": 254,
            "sample_period_us": 1_000_000,
            "timeout_ms": 100,
            "whole_scan_timeout_ms": 100,
            "channel_hardware_timeout_us": 20_000,
            "rtos_tick_period_us": 10_000,
            "proximity_mask": 0,
            "filter_enabled": False,
            "denoise_enabled": False,
        }.items():
            self.assertEqual(config[key], value)
        samples = [r["data"] for r in result["records"] if r["record"] == "touch_sample"]
        self.assertEqual(len(samples), 35)
        self.assertEqual(sum(sample["valid"] for sample in samples), 14)
        self.assertEqual([s["reason"] for s in samples[:21]], ["warmup"] * 21)
        for sample in samples:
            self.assertIsInstance(sample["raw"], int)
            for mode in ("smooth", "benchmark", "proximity"):
                self.assertIsNone(sample[mode])
            self.assertEqual(sample["scan_end_us"] - sample["scan_start_us"], 70_000)
            self.assertEqual(sample["hardware_timeout_mask"], 0)
            self.assertEqual(sample["led_state"], "not_initialized")
            self.assertEqual(sample["radio_state"], "not_started")
        self.assertEqual(result["records"][-1]["data"]["message"], "duration_complete")
        self.assertEqual(result["capture_summary"]["sequence_gaps"], 0)

    def test_duration_parser_rejects_wrap_sign_padding_and_suffix(self) -> None:
        result = self.scenario("numeric_bounds")
        self.assertEqual((result["opens"], result["scans"], result["closes"]), (0, 0, 0))
        self.assertEqual(result["records"], [])
        self.assertEqual(len(result["statuses"]), 6)
        self.assertTrue(all(status.startswith("REFUSED ") for status in result["statuses"]))
        for name in ("minimum_duration", "maximum_duration"):
            with self.subTest(name=name):
                result = self.scenario(name)
                self.assertEqual((result["opens"], result["closes"]), (1, 1))
                self.assertEqual(result["records"][-1]["data"]["message"], "operator_abort")

    def test_heartbeat_and_abort_do_not_extend_duration_or_restart(self) -> None:
        for case, end in (("heartbeat", "timeout"), ("renew_and_abort", "operator_abort")):
            with self.subTest(case=case):
                result = self.scenario(case)
                self.assertEqual((result["opens"], result["scans"], result["closes"]), (1, 0, 1))
                self.assertEqual(result["records"][-1]["data"]["message"], end)

    def test_bounded_queue_overflow_closes_receiver(self) -> None:
        result = self.scenario("overflow")
        self.assertEqual((result["opens"], result["scans"], result["closes"]), (1, 1, 1))
        self.assertEqual(result["maximum_queue_depth"], 8)
        self.assertGreaterEqual(result["transport_drops"], 1)
        # A full queue can also drop capture_end. Preserve an incomplete capture;
        # do not manufacture a successful terminal record for it.
        self.assertEqual([r["record"] for r in result["records"]], ["session"])

    def test_late_scan_reports_dropped_slots_and_hardware_timeout_is_invalid(self) -> None:
        result = self.scenario("missed_slots")
        samples = [r["data"] for r in result["records"] if r["record"] == "touch_sample"]
        self.assertEqual(len(samples), 28)
        self.assertEqual([s["reason"] for s in samples[-7:]], ["late"] * 7)
        self.assertEqual(result["capture_summary"]["declared_dropped_records"], 7)
        result = self.scenario("hardware_timeout")
        samples = [r["data"] for r in result["records"] if r["record"] == "touch_sample"]
        self.assertEqual(len(samples), 7)
        for sample in samples:
            self.assertFalse(sample["valid"])
            self.assertEqual(sample["hardware_timeout_mask"], 8)
            self.assertEqual(sample["driver_error"], 0)
            self.assertEqual(sample["reason"], "measurement_timeout")
        self.assertEqual(result["closes"], 1)
        self.assertEqual(result["records"][-1]["data"]["message"], "timeout")

    def test_actual_console_loop_aborts_overlong_command(self) -> None:
        result = self.scenario("malformed")
        self.assertEqual((result["opens"], result["scans"], result["closes"]), (1, 0, 1))
        self.assertEqual(result["records"][-1]["data"]["message"], "malformed_operator_command")

    def test_diagnostic_image_links_without_any_hardware_implementation(self) -> None:
        executable = self.root / "diagnostic-test"
        result = subprocess.run(
            [
                self.compiler,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                "-DCONFIG_ETP_PASSIVE_CAPTURE=0",
                "-I",
                str(NATIVE / "fakes"),
                "-I",
                str(ROOT / "firmware/main"),
                str(ROOT / "firmware/main/etp_capture_runtime.c"),
                str(NATIVE / "test_diagnostic.c"),
                "-o",
                str(executable),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        run = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 2)
        capabilities = json.loads(lines[0].removeprefix("ESPTELEPATHY_CAPABILITIES "))
        self.assertFalse(capabilities["passive_capture_compiled"])
        self.assertFalse(capabilities["default_drivers_active"])
        self.assertIn("DISARMED diagnostic_image_no_physical_drivers", lines[1])


if __name__ == "__main__":
    unittest.main()
