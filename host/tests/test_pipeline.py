"""Executable synthetic capture/replay and no-code baseline integration."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.esptelepathy_host.__main__ import main
from host.esptelepathy_host.dataset import create_dataset
from host.esptelepathy_host.pipeline import analyse_dataset, save_simulation
from host.esptelepathy_host.simulation import SimulationConfig
from host.esptelepathy_host.telemetry import CaptureError, hash_file


class PipelineIntegrationTests(unittest.TestCase):
    def test_execution_provenance_is_separate_from_canonical_replay(self):
        from host.esptelepathy_host.pipeline import replay_demonstration

        root = Path(__file__).resolve().parents[2] / "fixtures/capture-v1/synthetic-pair"
        reports, replays = [], []
        for digit in ("1", "2"):
            identity = {"source_commit": digit * 40, "source_clean": digit == "1"}
            with patch("host.esptelepathy_host.pipeline.source_identity", return_value=identity):
                report = analyse_dataset(root / "dataset")
                replay = replay_demonstration(root)
            self.assertEqual(report.pop("analysis_software"), identity)
            self.assertEqual(replay.pop("replay_software"), identity)
            reports.append(report)
            replays.append(replay)
        self.assertEqual(reports[0], reports[1])
        self.assertEqual(replays[0], replays[1])

    def test_committed_synthetic_golden_replays(self):
        from host.esptelepathy_host.pipeline import replay_demonstration

        root = Path(__file__).resolve().parents[2]
        result = replay_demonstration(root / "fixtures/capture-v1/synthetic-pair")
        self.assertTrue(result["verified"])
        self.assertEqual(
            result["sha256"], "0199ce991e6cd9f9894f3dd5b13102c317f655485e1ac35176410ddd9509997f"
        )

    def test_cli_raw_to_effect_replay_and_immutable_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            capture = root / "demo"
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["demo", str(capture)]), 0)
            self.assertEqual(json.loads(out.getvalue())["pose"], "accepted")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["replay", str(capture)]), 0)
            self.assertTrue(json.loads(out.getvalue())["verified"])
            report = root / "analysis.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(["analyse", str(capture / "dataset"), "--output", str(report)]), 0
                )
            value = json.loads(report.read_text())
            self.assertEqual(value["evidence"], "simulated")
            self.assertEqual(
                value["source_capture_sha256"], [hash_file(capture / "dataset/raw/capture.ndjson")]
            )
            before = report.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    main(["analyse", str(capture / "dataset"), "--output", str(report)]), 2
                )
            self.assertEqual(report.read_bytes(), before)

    def test_raw_generator_reproducibility_and_no_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("one", "two"):
                save_simulation(root / name, seed=7281)
            self.assertEqual(
                (root / "one/raw/capture.ndjson").read_bytes(),
                (root / "two/raw/capture.ndjson").read_bytes(),
            )
            with self.assertRaises(CaptureError):
                save_simulation(root / "one", seed=44)

    def test_empty_schedule_yields_only_passive_baseline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_simulation(root / "source", config=SimulationConfig(model="null"), seed=42)
            metadata = json.loads((root / "source/manifest.json").read_text())
            metadata["analysis"] = {"method": "passive-baseline", "include_psd": False}
            create_dataset(
                root / "passive",
                raw_file=root / "source/raw/capture.ndjson",
                schedule=[],
                metadata=metadata,
            )
            result = analyse_dataset(root / "passive")
            self.assertEqual(result["method"], "passive-baseline")
            self.assertEqual(result["analyses"][0]["signal_gate"]["status"], "not_tested")
            self.assertNotIn("features", result["analyses"][0])
            self.assertNotIn("transform", result)

    def test_owner_template_cannot_generate_armed_header(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            declaration, header = root / "pending.json", root / "operator_profile.h"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["attestation-template", "--output", str(declaration)]), 0)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    main(["export-profile", str(declaration), "--output", str(header)]), 2
                )
            self.assertFalse(header.exists())


if __name__ == "__main__":
    unittest.main()
