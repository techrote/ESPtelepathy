"""Plans, controls, budgets and geometry are reproducible software artifacts."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from host.esptelepathy_host.campaign import (
    KINDS,
    build_campaign,
    capture_plan_template,
    fixture_design,
    fixture_svg,
    serial_budget,
    verify_campaign,
)


class CampaignTests(unittest.TestCase):
    def test_blank_operator_form_never_invents_measurements(self) -> None:
        plan = capture_plan_template()
        self.assertEqual(plan["schema"], "esptelepathy.capture-plan")
        self.assertEqual(plan["operator"], "")
        self.assertTrue(all(value == "" for value in plan["environment"].values()))
        self.assertEqual(plan["fixture"]["observed_led_state"], "unknown")
        self.assertFalse(plan["fixture"]["neighbour_present"])

    def test_deterministic_order_and_tamper_rejection(self) -> None:
        for kind in KINDS:
            with self.subTest(kind=kind):
                a = build_campaign(kind, seed=173, repeats=3)
                b = build_campaign(kind, seed=173, repeats=3)
                self.assertEqual(a, b)
                verify_campaign(a)
                self.assertEqual(a["evidence"], "hypothesis")
                self.assertFalse(a["physical_execution_authorized"])
                self.assertFalse(a["physical_data_available"])
                changed = copy.deepcopy(a)
                changed["trials"][0]["duration_us"] += 1
                with self.assertRaisesRegex(ValueError, "hash"):
                    verify_campaign(changed)
                self.assertNotEqual(
                    a["campaign_sha256"], build_campaign(kind, seed=174)["campaign_sha256"]
                )

    def test_stock_pair_and_reseating_controls(self) -> None:
        value = build_campaign("stock-passive", board_ids=["received-a", "received-b"])
        self.assertEqual(len(value["trials"]), 21)
        for block in range(3):
            trials = [trial for trial in value["trials"] if trial["reseating_block"] == block]
            self.assertEqual(trials[0]["condition"]["label"], "no-neighbour-before")
            self.assertEqual(trials[-1]["condition"]["label"], "no-neighbour-after")
            self.assertEqual(
                {trial["condition"]["quarter_turns"] for trial in trials[1:-1]},
                {0, 1, 2, 3},
            )
            for trial in trials:
                self.assertEqual(trial["duration_us"], 30_000_000)
                self.assertEqual(trial["nominal_valid_scan_upper_bound"], 27)
                self.assertIsNone(trial["actual_start_us"])
                self.assertIsNone(trial["capture_path"])
        with self.assertRaises(ValueError):
            build_campaign("stock-passive", board_ids=["only-one"])

    def test_equal_load_and_independent_code_controls(self) -> None:
        value = build_campaign("led-permutations", repeats=1)
        frames = [
            trial["condition"]
            for trial in value["trials"]
            if trial["condition"].get("load", {}).get("total_rgb", 0) > 0
        ]
        self.assertEqual(len(frames), 4)
        self.assertEqual({frame["load"]["total_rgb"] for frame in frames}, {128})
        self.assertEqual(len({frame["load"]["frame_id"] for frame in frames}), 4)
        self.assertTrue(all(frame["emitter_board_id"] == "owner-board-b" for frame in frames))
        self.assertEqual(build_campaign("led-self")["hypotheses"], ["H2"])
        coded = build_campaign("coded-probe", repeats=1)
        controls = {
            trial["condition"]["label"]: trial
            for trial in coded["trials"]
            if trial["condition"]["label"] in {"correct-code", "wrong-code", "emitter-disabled"}
        }
        self.assertEqual({trial["duration_us"] for trial in controls.values()}, {3_200_000})
        correct = controls["correct-code"]["condition"]
        wrong = controls["wrong-code"]["condition"]
        self.assertNotEqual(correct["code"]["code_id"], wrong["code"]["code_id"])
        self.assertEqual(correct["analysis_reference_code_id"], wrong["analysis_reference_code_id"])
        for trial in (correct, wrong):
            self.assertEqual(len(trial["planned_symbols"]), 32)
            for slot in trial["planned_symbols"]:
                self.assertIsNone(slot["actual_t_us"])
                self.assertEqual(slot["clock_scope"], "not-yet-aligned")

    def test_uart_model_rejects_fast_stream_assumption(self) -> None:
        baseline = serial_budget()
        self.assertTrue(baseline["fits_planning_budget"])
        self.assertFalse(baseline["transport_verified"])
        fast = serial_budget(scan_period_us=20_000)
        self.assertFalse(fast["fits_planning_budget"])
        self.assertGreater(fast["utilization"], 20)
        with self.assertRaises(ValueError):
            serial_budget(scan_period_us=True)

    def test_no_measured_or_infinite_campaigns(self) -> None:
        for repeats in (0, 21, True):
            with self.assertRaises(ValueError):
                build_campaign(repeats=repeats)
        for boards in (["same", "same"], [""], ["space board"]):
            with self.assertRaises(ValueError):
                build_campaign(board_ids=boards)
        value = build_campaign()
        value["evidence"] = "measured"
        with self.assertRaises(ValueError):
            verify_campaign(value)

    def test_fixture_geometry_and_print_scale_are_explicit(self) -> None:
        design = fixture_design()
        self.assertEqual(design["evidence"], "hypothesis")
        self.assertFalse(design["fabricated"])
        self.assertEqual({item["gpio"] for item in design["electrodes"]}, {1, 2, 4, 5})
        self.assertEqual(design["minimum_board_edge_gap_with_two_abutting_carriers_mm"], 10)
        svg = ET.fromstring(fixture_svg(design))
        self.assertEqual(svg.attrib["width"], "100mm")
        self.assertEqual(svg.attrib["height"], "72mm")
        self.assertEqual(svg.attrib["viewBox"], "-35 -30 100 72")
        changed = fixture_design(board_width_mm=25.2)
        self.assertNotEqual(design["design_sha256"], changed["design_sha256"])
        with self.assertRaises(ValueError):
            fixture_design(board_width_mm=float("nan"))

    def test_cli_refuses_to_overwrite_operator_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "campaign.json"
            command = [
                sys.executable,
                "-m",
                "host.esptelepathy_host.campaign",
                "plan",
                "--kind",
                "stock-passive",
                "--seed",
                "73",
                "--output",
                str(output),
            ]
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            value = json.loads(output.read_text())
            verify_campaign(value)
            before = output.read_bytes()
            repeat = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(repeat.returncode, 0)
            self.assertEqual(output.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
