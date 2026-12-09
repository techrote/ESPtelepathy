"""Cross-language waveform equivalence, brightness controls and driver fault tests."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host.esptelepathy_host import board, stimulus

ROOT = Path(__file__).resolve().parents[2]


class StimulusTests(unittest.TestCase):
    def test_spatial_permutations_have_equal_load(self) -> None:
        checker = stimulus.make_frame("checker")
        random = stimulus.make_frame("random_half", seed=173)
        reverse = stimulus.make_frame("checker", phase=1)
        self.assertNotEqual(checker, random)
        self.assertNotEqual(checker, reverse)
        self.assertEqual(stimulus.load_summary(checker)["total_rgb"], 128)
        self.assertEqual(stimulus.load_summary(random)["total_rgb"], 128)
        self.assertEqual(stimulus.load_summary(reverse)["total_rgb"], 128)
        self.assertNotEqual(stimulus.frame_id(checker), stimulus.frame_id(random))

    def test_frames_reject_excess_and_wrong_maps(self) -> None:
        with self.assertRaisesRegex(ValueError, "budget"):
            stimulus.make_frame("uniform", (8, 8, 8))
        for pixel in ((9, 0, 0), (-1, 0, 0), (True, 0, 0)):
            with self.subTest(pixel=pixel), self.assertRaises(ValueError):
                stimulus.make_frame("sparse", pixel)
        with self.assertRaises(ValueError):
            stimulus.pack_grb(stimulus.make_frame("off"), [0] * 64)

    def test_code_balance_orthogonality_and_identity(self) -> None:
        prbs = stimulus.generate_code("prbs7")
        self.assertEqual((len(prbs), sum(prbs)), (127, 64))
        self.assertEqual(len({tuple(prbs[i:] + prbs[:i]) for i in range(127)}), 127)
        rows = [stimulus.generate_code("hadamard32", index=i) for i in range(1, 32)]
        for i, row in enumerate(rows):
            self.assertEqual(sum(row), 16)
            for other in rows[i + 1 :]:
                self.assertEqual(
                    sum((2 * a - 1) * (2 * b - 1) for a, b in zip(row, other, strict=True)), 0
                )
        for seed in (0, 1, 123, 0xFFFFFFFF):
            self.assertEqual(sum(stimulus.generate_code("balanced128", seed=seed)), 64)
        # A changed unused seed never pretends to be a different Hadamard waveform.
        a = stimulus.code_descriptor("hadamard32", seed=1, index=3)
        b = stimulus.code_descriptor("hadamard32", seed=7, index=3)
        self.assertEqual(a["code_id"], b["code_id"])
        self.assertFalse(a["physical_execution_authorized"])


class NativeStimulusTests(unittest.TestCase):
    def compile_and_run(self, source: str, names: list[str], *, fake_idf: bool = False) -> str:
        compiler = shutil.which("cc") or shutil.which("gcc")
        self.assertIsNotNone(compiler)
        components = ROOT / "firmware/components"
        native = ROOT / "host/tests/native_measurement"
        with tempfile.TemporaryDirectory(prefix="etp-driver-test-") as directory:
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
            if fake_idf:
                command.extend(["-I", str(native / "fakes")])
            for name in ("board", "experiment", "touch_rx", "led_matrix", "gpio_probe"):
                command.extend(["-I", str(components / name / "include")])
            executable = temporary / "test"
            command.extend([str(native / source)])
            command.extend(str(components / name) for name in names)
            command.extend(["-o", str(executable)])
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            run = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, "")
            return run.stdout

    def test_c_and_python_frames_and_codes_match(self) -> None:
        output = self.compile_and_run(
            "test_stimulus_vectors.c",
            [
                "board/etp_board.c",
                "experiment/etp_experiment.c",
                "led_matrix/etp_led.c",
                "gpio_probe/etp_probe.c",
            ],
        )
        for line in output.splitlines():
            value = json.loads(line)
            if value["kind"] == "frame":
                frame = stimulus.make_frame(
                    stimulus.PATTERNS[value["pattern"]], (1, 2, 1), seed=123, phase=3
                )
                summary = stimulus.load_summary(frame, stimulus.make_frame("off"))
                self.assertEqual(bytes.fromhex(value["rgb_hex"]), stimulus.frame_bytes(frame))
                self.assertEqual(value["total_rgb"], summary["total_rgb"])
                self.assertEqual(value["active_pixels"], summary["active_pixels"])
                self.assertEqual(value["transitions"], summary["logical_grb_bit_transitions"])
                self.assertEqual(value["delta"], summary["delta_rgb"])
            else:
                code = stimulus.generate_code(
                    stimulus.CODE_FAMILIES[value["family"]], seed=123, index=3
                )
                self.assertEqual(value["bits"], "".join(map(str, code)))

    def test_idf_adapter_failure_cleanup_and_fresh_mode_availability(self) -> None:
        output = self.compile_and_run(
            "test_touch_driver.c",
            [
                "board/etp_board.c",
                "experiment/etp_experiment.c",
                "touch_rx/etp_touch.c",
                "touch_rx/etp_touch_idf.c",
            ],
            fake_idf=True,
        )
        self.assertEqual(json.loads(output)["open_failure_positions"], 13)


if __name__ == "__main__":
    unittest.main()
