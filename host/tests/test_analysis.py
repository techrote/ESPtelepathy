from __future__ import annotations

import copy
import math
import unittest
from dataclasses import replace

from host.esptelepathy_host.observability import (
    analyse_baseline,
    analyse_capture,
    correlation,
    coupling_rank,
    detrend,
    effect_size,
    least_squares,
    periodogram,
    symmetric_eigenvalues,
)
from host.esptelepathy_host.simulation import SimulationConfig, simulate_capture, stimulus_schedule
from host.esptelepathy_host.telemetry import validate_record


def analyse(config=None, *, seed=1141, **kwargs):
    capture = simulate_capture(config, seed=seed)
    return capture, analyse_capture(
        capture["records"], capture["schedule"], permutations=19, include_psd=False, **kwargs
    )


class NumericAnalysisTests(unittest.TestCase):
    def test_small_matrix_spectrum_and_rank(self):
        values = symmetric_eigenvalues([[2, 1], [1, 2]])
        self.assertAlmostEqual(values[0], 3)
        self.assertAlmostEqual(values[1], 1)
        result = coupling_rank([[1, 2], [2, 4], [3, 6]])
        self.assertEqual(result["threshold_rank"], 1)
        self.assertAlmostEqual(result["effective_rank"], 1, places=5)
        self.assertEqual(coupling_rank([[0, 0], [0, 0]])["effective_rank"], 0)

    def test_regression_recovers_coefficients_and_refuses_alias(self):
        rows = [[1, float(i), (-1) ** i] for i in range(32)]
        values = [3 + 2 * r[1] - 4 * r[2] for r in rows]
        coefficients, residual = least_squares(rows, values)
        for actual, expected in zip(coefficients, [3, 2, -4], strict=True):
            self.assertAlmostEqual(actual, expected)
        self.assertLess(max(map(abs, residual)), 1e-9)
        with self.assertRaisesRegex(ValueError, "collinear"):
            least_squares([[1, i, i] for i in range(32)], values)

    def test_drift_and_psd_known_frequency(self):
        times = [i * 1000 for i in range(128)]
        values = [
            300 + 50 * t / 1_000_000 + 10 * math.sin(2 * math.pi * 125 * t / 1_000_000)
            for t in times
        ]
        residual, slope = detrend(times, [300 + 50 * t / 1_000_000 for t in times])
        self.assertAlmostEqual(slope, 50)
        self.assertLess(max(map(abs, residual)), 1e-9)
        psd = periodogram(times, values)
        peak = max(range(1, len(psd["power"])), key=lambda i: psd["power"][i])
        self.assertEqual(psd["frequencies_hz"][peak], 125)
        self.assertEqual(
            periodogram(times[:30] + times[31:], values[:30] + values[31:])["status"],
            "irregular_or_missing_samples",
        )

    def test_effect_distribution_deterministic(self):
        result = effect_size([1, 2, 3, 4], [4, 5, 6, 7], seed=919, bootstrap=99)
        self.assertEqual(result, effect_size([1, 2, 3, 4], [4, 5, 6, 7], seed=919, bootstrap=99))
        self.assertEqual(result["mean_difference"], 3)
        self.assertGreater(result["mean_difference_ci95"][0], 0)
        self.assertAlmostEqual(correlation([1, 2, 3], [-1, -2, -3]), -1)


class SyntheticObservabilityTests(unittest.TestCase):
    def test_reproducible_raw_canonical_telemetry_and_independent_seeds(self):
        one = simulate_capture(seed=92)
        self.assertEqual(one, simulate_capture(seed=92))
        for record in one["records"]:
            validate_record(record)
            self.assertEqual(record["evidence"], "simulated")
            self.assertEqual(record["stimulus_id"], "basis-v1")
        self.assertNotEqual(one["provenance"]["noise_seed"], one["provenance"]["schedule_seed"])
        other = simulate_capture(replace(SimulationConfig(), quarter_turns=3), seed=92)
        self.assertEqual(one["schedule"], other["schedule"])
        self.assertNotEqual(one["records"][0]["data"]["raw"], other["records"][0]["data"]["raw"])

    def test_default_identity_includes_configuration_and_schedule_seed(self):
        original = simulate_capture(seed=92)
        variants = [
            simulate_capture(replace(SimulationConfig(), **change), seed=92)
            for change in ({"quarter_turns": 1}, {"noise": 5}, {"model": "null"})
        ]
        variants.append(simulate_capture(seed=92, schedule_seed=442))
        for capture in variants:
            for key in ("sample_id", "run_id", "session_id"):
                self.assertNotEqual(original["metadata"][key], capture["metadata"][key])
        self.assertEqual(original, simulate_capture(seed=92))
        explicit = simulate_capture(
            seed=92,
            session_id=variants[0]["metadata"]["session_id"],
            run_id=variants[0]["metadata"]["run_id"],
        )
        self.assertEqual(explicit["metadata"]["session_id"], variants[0]["metadata"]["session_id"])
        self.assertNotEqual(original["metadata"]["sample_id"], explicit["metadata"]["sample_id"])

    def test_detects_modelled_signal_without_physical_claim(self):
        _, result = analyse(include_traces=True)
        self.assertTrue(result["signal_gate"]["detected"])
        self.assertFalse(result["signal_gate"]["physical_claim"])
        self.assertEqual(result["evidence"], "simulated")
        self.assertLessEqual(result["controls"]["familywise_permutation_p"], 0.05)
        self.assertGreater(
            result["controls"]["max_correct_abs"], result["controls"]["max_wrong_abs"] + 0.1
        )
        self.assertEqual(len(result["features"]), 28)
        self.assertEqual(len(result["traces"]["1"]["raw"]), 96)

    def test_no_neighbour_null_and_total_load_controls_are_not_pose_signal(self):
        for config in (
            SimulationConfig(present=False),
            SimulationConfig(model="null"),
            SimulationConfig(
                model="total_load", equal_total_brightness=False, nuisance_strength=400
            ),
            SimulationConfig(
                model="total_load", equal_total_brightness=True, nuisance_strength=400
            ),
        ):
            with self.subTest(config=config):
                _, result = analyse(config)
                self.assertFalse(result["signal_gate"]["detected"])

    def test_radio_and_load_adjustment_preserve_known_spatial_response(self):
        _, quiet = analyse(SimulationConfig(noise=2))
        _, nuisance = analyse(
            SimulationConfig(
                noise=2, radio_active=True, equal_total_brightness=False, nuisance_strength=400
            )
        )
        self.assertTrue(nuisance["signal_gate"]["detected"])
        self.assertIn("radio_active", nuisance["channel_summaries"]["1"]["nuisance_features"])
        self.assertIn("total_load", nuisance["channel_summaries"]["1"]["nuisance_features"])
        for left, right in zip(quiet["features"], nuisance["features"], strict=True):
            self.assertAlmostEqual(left, right, delta=2)

    def test_common_ground_can_correlate_but_cannot_prove_adjacency(self):
        _, result = analyse(SimulationConfig(model="common_ground", present=False))
        self.assertTrue(result["signal_gate"]["detected"])
        self.assertLess(result["rank"]["effective_rank"], 1.2)
        self.assertFalse(result["signal_gate"]["physical_claim"])
        self.assertIn("power", result["signal_gate"]["reason"])

    def test_all_channels_missing_and_high_noise_reject(self):
        _, missing = analyse(SimulationConfig(missing_channels=(1, 2, 3, 4, 5, 6, 7)))
        self.assertFalse(missing["signal_gate"]["detected"])
        self.assertTrue(all(v is None for v in missing["features"]))
        _, noisy = analyse(SimulationConfig(noise=2000))
        self.assertFalse(noisy["signal_gate"]["detected"])

    def test_partial_missing_is_retained_and_not_interpolated(self):
        _, result = analyse(SimulationConfig(missing_channels=(4,), missing_fraction=0.1))
        self.assertGreater(result["invalid_samples"], 96)
        self.assertEqual(result["channel_summaries"]["4"]["coupling"], [None] * 4)
        self.assertEqual(len(result["features"]), 28)

    def test_collinear_codes_fail_closed(self):
        capture = simulate_capture()
        for slot in capture["schedule"]:
            slot["modes"][1] = slot["modes"][0]
        result = analyse_capture(
            capture["records"], capture["schedule"], permutations=19, include_psd=False
        )
        self.assertFalse(result["signal_gate"]["detected"])
        self.assertEqual(result["channel_summaries"]["1"]["fit_status"], "unidentifiable_design")

    def test_bad_capture_and_clock_domains_rejected(self):
        capture = simulate_capture()
        duplicate = copy.deepcopy(capture["records"])
        duplicate.append(duplicate[0])
        mixed = copy.deepcopy(capture["records"])
        mixed[0]["evidence"] = "measured"
        invalid = copy.deepcopy(capture["records"])
        invalid[0]["data"]["raw"] = -1
        for records in (duplicate, mixed, invalid):
            with self.assertRaises(ValueError):
                analyse_capture(records, capture["schedule"], permutations=19, include_psd=False)
        bad = copy.deepcopy(capture["schedule"])
        bad[0]["clock_scope"] = "espnow-arrival"
        with self.assertRaisesRegex(ValueError, "receiver-local"):
            analyse_capture(capture["records"], bad, permutations=19, include_psd=False)

    def test_uncertain_symbol_boundary_is_not_precise_timing(self):
        capture = simulate_capture()
        for slot in capture["schedule"]:
            slot["uncertainty_us"] = 100
        result = analyse_capture(
            capture["records"], capture["schedule"], permutations=19, include_psd=False
        )
        self.assertFalse(result["signal_gate"]["detected"])
        self.assertEqual(result["unaligned_samples"], len(capture["records"]))
        capture["schedule"][0]["uncertainty_us"] = 5000
        with self.assertRaisesRegex(ValueError, "uncertainty"):
            analyse_capture(
                capture["records"], capture["schedule"], permutations=19, include_psd=False
            )

    def test_cannot_relabel_synthetic_inputs_as_measured(self):
        capture = simulate_capture()
        for record in capture["records"]:
            record["evidence"] = "measured"
        with self.assertRaisesRegex(ValueError, "physical session provenance"):
            analyse_capture(
                capture["records"], capture["schedule"], permutations=19, include_psd=False
            )

    def test_rotation_alias_has_identical_observations_for_different_truth(self):
        first = simulate_capture(
            SimulationConfig(model="orientation_alias", quarter_turns=0), seed=391
        )
        other = simulate_capture(
            SimulationConfig(model="orientation_alias", quarter_turns=3), seed=391
        )
        self.assertEqual(
            [r["data"] for r in first["records"]], [r["data"] for r in other["records"]]
        )
        self.assertEqual(first["schedule"], other["schedule"])
        self.assertNotEqual(first["metadata"]["run_id"], other["metadata"]["run_id"])
        self.assertNotEqual(first["truth"], other["truth"])

    def test_giant_and_unscaled_code_values_rejected(self):
        capture = simulate_capture()
        for value in (2, 2**4096, float("inf")):
            schedule = copy.deepcopy(capture["schedule"])
            schedule[0]["modes"][0] = value
            with self.assertRaises(ValueError):
                analyse_capture(capture["records"], schedule, permutations=19, include_psd=False)

    def test_invalid_and_bounded_simulation_configuration(self):
        for config in (
            SimulationConfig(samples=999999),
            SimulationConfig(noise=float("nan")),
            SimulationConfig(quarter_turns=True),
            SimulationConfig(quarter_turns=1.0),
            SimulationConfig(channels=(8,)),
        ):
            with self.assertRaises(ValueError):
                simulate_capture(config)
        with self.assertRaises(ValueError):
            stimulus_schedule(1, 2, 100)


class PassiveBaselineTests(unittest.TestCase):
    def test_no_code_baseline_does_not_manufacture_observability(self):
        capture = simulate_capture(SimulationConfig(present=False))
        result = analyse_baseline(capture["records"], include_psd=False)
        self.assertEqual(result["schema"], "esptelepathy.baseline_analysis")
        self.assertEqual(result["signal_gate"]["status"], "not_tested")
        self.assertFalse(result["signal_gate"]["detected"])
        self.assertNotIn("features", result)
        self.assertNotIn("transform", result)
        self.assertEqual(result["channel_summaries"]["1"]["count"], 96)
        self.assertEqual(result["covariance_pair_counts"][0][1], 96)

    def test_sequential_channels_are_not_silently_synchronised(self):
        capture = simulate_capture(SimulationConfig(present=False))
        for record in capture["records"]:
            record["t_us"] += record["data"]["channel"]
        result = analyse_baseline(capture["records"], include_psd=False)
        self.assertEqual(result["covariance_pair_counts"][0][1], 0)
        self.assertIsNone(result["channel_covariance"][0][1])

    def test_whole_scan_straddling_symbols_is_excluded(self):
        capture = simulate_capture()
        for record in capture["records"]:
            record["data"].update(
                scan_start_us=max(0, record["t_us"] - 1000), scan_end_us=record["t_us"]
            )
        result = analyse_capture(
            capture["records"], capture["schedule"], permutations=19, include_psd=False
        )
        self.assertFalse(result["signal_gate"]["detected"])
        self.assertGreater(result["unaligned_samples"], 600)
        capture["records"][0]["data"]["scan_end_us"] = 1
        with self.assertRaisesRegex(ValueError, "acquisition window"):
            analyse_capture(
                capture["records"], capture["schedule"], permutations=19, include_psd=False
            )

    def test_baseline_invalid_samples_retained(self):
        capture = simulate_capture(SimulationConfig(missing_channels=(2,)))
        result = analyse_baseline(capture["records"], include_psd=False)
        self.assertEqual(result["invalid_samples"], 96)
        self.assertEqual(result["channel_summaries"]["2"]["status"], "no_valid_samples")


if __name__ == "__main__":
    unittest.main()
