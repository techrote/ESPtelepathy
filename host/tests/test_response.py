from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from host.esptelepathy_host.inference import (
    _demo_model,
    demo_pipeline,
    evaluate_baseline,
    evaluate_feature_ablations,
    fit_baseline,
    infer_pose,
    permute_training_labels,
    validate_builtin_model,
)
from host.esptelepathy_host.observability import canonical_hash
from host.esptelepathy_host.response import (
    assert_no_leakage,
    build_response_sample,
    group_tokens,
    materialise_split,
    response_volume,
    split_response_volume,
    validate_sample,
)


def toy_sample(index, pair=None, session=None, environment="lab"):
    return {
        "schema": "esptelepathy.response_sample",
        "schema_version": 1,
        "sample_id": f"toy-{index}",
        "evidence": "simulated",
        "source_hashes": [canonical_hash(["test-only", index])],
        "feature_names": ["coupling.ch1.mode0", "coupling.ch2.mode0"],
        "features": [float(index), float(index + 1)],
        "signal_gate": {"detected": True, "physical_claim": False},
        "truth": {"presence": True, "transform": {"dx": -8, "dy": 0, "quarter_turns": index % 4}},
        "metadata": {
            "session_id": session or f"s-{index}",
            "run_id": f"r-{index}",
            "board_pair": pair or [f"sim-a{index}", f"sim-b{index}"],
            "environment": environment,
        },
        "t_us": 1000,
    }


class ResponseVolumeTests(unittest.TestCase):
    def test_reproducible_order_independent_split_and_no_label_use(self):
        samples = [toy_sample(i) for i in range(9)]
        split = split_response_volume(samples, mode=("pair", "board"), seed=913)
        self.assertEqual(
            split, split_response_volume(list(reversed(samples)), mode=("board", "pair"), seed=913)
        )
        shuffled = permute_training_labels(samples, seed=81)
        other = split_response_volume(shuffled, mode=("pair", "board"), seed=913)
        self.assertEqual(split["partitions"], other["partitions"])
        assert_no_leakage(samples, split)

    def test_sessions_spanning_pairs_join_connected_components(self):
        samples = [toy_sample(i) for i in range(8)]
        samples[1]["metadata"]["session_id"] = samples[0]["metadata"]["session_id"]
        samples[2]["metadata"]["board_pair"] = samples[1]["metadata"]["board_pair"]
        split = split_response_volume(samples, mode="pair")
        assignment = {i: name for name, ids in split["partitions"].items() for i in ids}
        self.assertEqual(assignment["toy-0"], assignment["toy-1"])
        self.assertEqual(assignment["toy-1"], assignment["toy-2"])

    def test_shared_board_and_repeated_capture_do_not_leak(self):
        samples = [toy_sample(i) for i in range(8)]
        samples[1]["metadata"]["board_pair"][0] = samples[0]["metadata"]["board_pair"][0]
        samples[2]["source_hashes"] = samples[1]["source_hashes"]
        split = split_response_volume(samples, mode="board")
        assignment = {i: name for name, ids in split["partitions"].items() for i in ids}
        self.assertEqual(assignment["toy-0"], assignment["toy-2"])

    def test_impossible_board_holdout_fails_explicitly(self):
        samples = [toy_sample(i, pair=["sim-common", f"sim-b{i}"]) for i in range(6)]
        with self.assertRaisesRegex(ValueError, "impossible"):
            split_response_volume(samples, mode="board")
        with self.assertRaisesRegex(ValueError, "impossible"):
            split_response_volume(samples, mode="environment")

    def test_manual_leakage_and_stale_frozen_volume_rejected(self):
        samples = [toy_sample(i, pair=[f"sim-a{i // 2}", f"sim-b{i // 2}"]) for i in range(8)]
        split = split_response_volume(samples)
        target = copy.deepcopy(split)
        left, right = target["partitions"]["train"], target["partitions"]["calibration"]
        left[0], right[0] = right[0], left[0]
        with self.assertRaisesRegex(ValueError, "leakage"):
            assert_no_leakage(samples, target)
        changed = copy.deepcopy(samples)
        changed[0]["features"][0] += 1
        with self.assertRaisesRegex(ValueError, "hash"):
            assert_no_leakage(changed, split)

    def test_malformed_response_schema_and_names_are_rejected(self):
        for field, bad in [
            ("schema_version", True),
            ("feature_names", [["invalid"], "coupling.ch2.mode0"]),
            ("truth", []),
            ("source_hashes", {"a" * 64: 1}),
        ]:
            sample = toy_sample(0)
            sample[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_sample(sample)
        sample = toy_sample(0)
        sample["truth"]["transform"]["quarter_turns"] = 1.0
        with self.assertRaises(ValueError):
            validate_sample(sample)

    def test_format_cannot_hide_identity_as_feature_or_mix_evidence(self):
        samples = [toy_sample(i) for i in range(4)]
        bad = copy.deepcopy(samples[0])
        bad["feature_names"][0] = "board_id"
        with self.assertRaisesRegex(ValueError, "coefficients"):
            validate_sample(bad)
        mixed = copy.deepcopy(samples)
        mixed[0]["evidence"] = "derived"
        with self.assertRaisesRegex(ValueError, "evidence"):
            response_volume(mixed)
        volume = response_volume(samples)
        self.assertFalse(volume["calibrated_physical_volume"])
        self.assertEqual(volume["summary"]["interpolation"], "none")


class AblationAndAmbiguityTests(unittest.TestCase):
    @staticmethod
    def campaign():
        samples = []
        for pair in range(6):
            for q in range(4):
                sample = toy_sample(pair * 4 + q, pair=[f"sim-p{pair}-a", f"sim-p{pair}-b"])
                sample["features"] = [float(20 * (-1) ** (q // 2)), float(20 * (-1) ** q)]
                samples.append(sample)
        split = split_response_volume(samples, mode=("pair", "session", "board"))
        return samples, split, materialise_split(samples, split)

    def test_frozen_feature_ablation_exposes_lost_dimensions(self):
        samples, split, _ = self.campaign()
        report = evaluate_feature_ablations(samples, split)
        full = report["results"]["all_channels_all_modes"]["evaluation"]["metrics"]
        single = report["results"]["one_channel_only"]["evaluation"]["metrics"]
        self.assertEqual(full["false_accepts"], 0)
        self.assertGreater(full["accepted"], 0)
        self.assertEqual(single["accepted"], 0)
        self.assertFalse(report["physical_claim"])
        self.assertEqual(report["frozen_group_split"], split["sha256"])

    def test_shuffled_training_labels_fail_calibration(self):
        _, _, parts = self.campaign()
        model = fit_baseline(
            permute_training_labels(parts["train"], seed=8111), parts["calibration"]
        )
        report = evaluate_baseline(model, parts["evaluation"])
        self.assertNotEqual(model["readiness"], "simulated_calibration")
        self.assertEqual(report["metrics"]["accepted"], 0)

    def test_feature_semantics_mismatch_refused(self):
        _, _, parts = self.campaign()
        model = fit_baseline(parts["train"], parts["calibration"])
        sample = copy.deepcopy(parts["evaluation"][0])
        sample["feature_spec"] = "different-statistic-with-same-feature-names"
        with self.assertRaisesRegex(ValueError, "layout"):
            infer_pose(model, sample, source="sim-a", target="sim-b")


class FrozenSyntheticModelTests(unittest.TestCase):
    def test_returned_qualification_cannot_poison_frozen_cache(self):
        _demo_model.cache_clear()
        self.addCleanup(_demo_model.cache_clear)
        expected = copy.deepcopy(_demo_model(False)[1])
        first = demo_pipeline()
        first["qualification"]["evaluation"]["metrics"]["accepted"] = -123
        first["qualification"]["split"]["partitions"]["train"].clear()
        second = demo_pipeline()
        self.assertEqual(second["qualification"], expected)
        self.assertEqual(_demo_model(False)[1], expected)

    def test_frozen_models_are_self_consistent_and_explicitly_simulated(self):
        directory = Path(__file__).parents[1] / "esptelepathy_host" / "data"
        for ambiguous, name in (
            (False, "synthetic_left_edge_v1.json"),
            (True, "synthetic_alias_v1.json"),
        ):
            bundle = json.loads((directory / name).read_text())
            model, qualification = validate_builtin_model(bundle, ambiguous=ambiguous)
            self.assertEqual(model["evidence"], "simulated")
            self.assertFalse(model["physical_admission"])
            self.assertEqual(qualification["evaluation"]["metrics"]["false_accepts"], 0)
            broken = copy.deepcopy(bundle)
            broken["model"]["radius"] += 1
            with self.assertRaisesRegex(ValueError, "integrity"):
                validate_builtin_model(broken)
            broken = copy.deepcopy(bundle)
            broken["qualification"]["evaluation"]["metrics"]["false_accepts"] = 23
            with self.assertRaisesRegex(ValueError, "integrity"):
                validate_builtin_model(broken)
            with self.assertRaisesRegex(ValueError, "mode mismatch"):
                validate_builtin_model(bundle, ambiguous=not ambiguous)


class RawToPoseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = demo_pipeline()
        cls.model, cls.qualification = _demo_model(False)
        cls.sample = build_response_sample(
            cls.bundle["diagnostics"], cls.bundle["truth"], cls.bundle["metadata"]
        )

    def test_default_vertical_slice_is_synthetic_and_reconstructs_pose(self):
        output = self.bundle["observation"]
        self.assertEqual(output["status"], "accepted")
        self.assertEqual(output["transform"], {"dx": -8.0, "dy": 0.0, "quarter_turns": 0})
        self.assertEqual(output["evidence"], "simulated")
        self.assertFalse(output["support"]["physical_claim"])
        self.assertEqual(output["support"]["clock_scope"], "replay")
        self.assertEqual(output["support"]["origin"], "inference")
        self.assertTrue(0 < output["confidence"] < 1)

    def test_sensor_values_not_labels_or_protocol_fields_determine_pose(self):
        expected = infer_pose(self.model, self.sample, source="sim-a", target="sim-b")
        changed = copy.deepcopy(self.sample)
        changed.pop("truth")
        changed.pop("metadata")
        changed["sample_id"] = "invented-label-q3"
        changed["stimulus_id"] = "quarter-turn-3"
        changed["rssi"] = -1
        changed["imu"] = {"absolute_yaw": 180}
        self.assertEqual(expected, infer_pose(self.model, changed, source="sim-a", target="sim-b"))

    def test_no_neighbour_high_noise_and_missing_channels_reject(self):
        for settings in (
            {"present": False},
            {"noise": 2000},
            {"missing_channels": (1, 2, 3, 4, 5, 6, 7)},
        ):
            with self.subTest(settings=settings):
                output = demo_pipeline(**settings)["observation"]
                self.assertNotEqual(output["status"], "accepted")
                self.assertIsNone(output["transform"])

    def test_aliased_raw_field_cannot_create_a_pose(self):
        output = demo_pipeline(ambiguous=True)["observation"]
        self.assertNotEqual(output["status"], "accepted")
        self.assertIsNone(output["transform"])

    def test_no_interpolation_outside_calibrated_offset(self):
        output = demo_pipeline(offset=1)["observation"]
        self.assertNotEqual(output["status"], "accepted")
        self.assertIsNone(output["transform"])

    def test_evaluation_is_frozen_and_reports_rejections_and_finite_sample_risk(self):
        result = self.qualification["evaluation"]
        self.assertFalse(result["physical_claim"])
        self.assertFalse(result["score_is_probability"])
        self.assertEqual(result["metrics"]["false_accepts"], 0)
        self.assertGreater(result["metrics"]["unknown_or_ambiguous"], 0)
        self.assertGreater(result["metrics"]["error_upper95"], 0)
        self.assertLess(result["metrics"]["coverage"], 1)

    def test_simulated_evidence_cannot_be_presented_as_derived(self):
        changed = copy.deepcopy(self.sample)
        changed["evidence"] = "derived"
        with self.assertRaisesRegex(ValueError, "evidence"):
            infer_pose(self.model, changed, source="sim-a", target="sim-b")

    def test_missing_feature_and_invalid_numeric_input_fail_closed(self):
        changed = copy.deepcopy(self.sample)
        changed["features"] = [None] * len(changed["features"])
        output = infer_pose(self.model, changed, source="sim-a", target="sim-b")
        self.assertEqual(output["reason"], "insufficient_channels")
        changed["features"][0] = float("nan")
        with self.assertRaisesRegex(ValueError, "non-finite"):
            infer_pose(self.model, changed, source="sim-a", target="sim-b")

    def test_fitting_and_evaluating_same_groups_is_forbidden(self):
        toy = [toy_sample(i) for i in range(9)]
        with self.assertRaisesRegex(ValueError, "leakage"):
            fit_baseline(toy[:4], toy[2:6])
        split = split_response_volume(toy)
        parts = materialise_split(toy, split)
        model = fit_baseline(parts["train"], parts["calibration"])
        with self.assertRaisesRegex(ValueError, "leaks"):
            evaluate_baseline(model, parts["train"])

    def test_requested_board_holdout_is_jointly_disjoint(self):
        split = self.qualification["split"]
        self.assertIn("board", split["scopes"])
        self.assertIn("session", split["scopes"])
        self.assertIn("pair", split["scopes"])
        # The unit split witness independently verifies the same invariants.
        samples = [toy_sample(i) for i in range(9)]
        actual = split_response_volume(samples, mode=("board", "pair", "session"))
        parts = materialise_split(samples, actual)
        token_sets = [
            {t for s in part for t in group_tokens(s, actual["scopes"])} for part in parts.values()
        ]
        self.assertFalse(token_sets[0] & token_sets[1])
        self.assertFalse(token_sets[0] & token_sets[2])
        self.assertFalse(token_sets[1] & token_sets[2])


if __name__ == "__main__":
    unittest.main()
