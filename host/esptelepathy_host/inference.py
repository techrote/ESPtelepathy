"""Inspectable templates, calibration-only rejection and explicit unsupported states.

Only simulated transforms are admitted in this branch. Real data can exercise the
analysis but remains unknown pending the research roadmap's physical gates.
"""

from __future__ import annotations

import copy
import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from .observability import analyse_capture, canonical_hash, finite_number, mean, quantile, variance
from .response import (
    assert_no_leakage,
    build_response_sample,
    group_tokens,
    materialise_split,
    pose_label,
    response_volume,
    split_response_volume,
    validate_sample,
)
from .simulation import SimulationConfig, simulate_capture

MODEL_VERSION = "nearest-response-with-rejection-v1"


@dataclass(frozen=True, slots=True)
class BaselineConfig:
    feature_scale_floor: float = 2.0
    maximum_missing_fraction: float = 0.25
    minimum_margin: float = 0.12
    calibration_quantile: float = 0.95
    radius_multiplier: float = 1.25
    minimum_calibration_per_class: int = 1

    def validate(self) -> None:
        if any(
            not finite_number(v)
            for v in (
                self.feature_scale_floor,
                self.maximum_missing_fraction,
                self.minimum_margin,
                self.calibration_quantile,
                self.radius_multiplier,
            )
        ):
            raise ValueError("baseline parameters must be finite")
        if not 0 < self.feature_scale_floor <= 100 or not 0 <= self.maximum_missing_fraction <= 0.5:
            raise ValueError("invalid feature scale or missing policy")
        if (
            not 0 < self.minimum_margin < 1
            or not 0.5 <= self.calibration_quantile < 1
            or not 1 <= self.radius_multiplier <= 3
        ):
            raise ValueError("invalid rejection calibration policy")
        if (
            isinstance(self.minimum_calibration_per_class, bool)
            or not isinstance(self.minimum_calibration_per_class, int)
            or self.minimum_calibration_per_class < 1
        ):
            raise ValueError("minimum calibration count must be positive")


def _distances(model: dict, features: Sequence[float | None]) -> list[tuple[float, str]]:
    observed = [i for i, value in enumerate(features) if value is not None]
    if not observed:
        return []
    return sorted(
        (
            math.sqrt(
                mean(
                    [
                        ((features[i] - centroid[i]) / model["feature_scales"][i]) ** 2
                        for i in observed
                    ]
                )
            ),
            label,
        )
        for label, centroid in model["centroids"].items()
    )


def _margin(distances: list[tuple[float, str]]) -> float:
    if len(distances) < 2:
        return 0.0
    best, second = distances[0][0], distances[1][0]
    return max(0.0, min(1.0, (second - best) / max(1e-12, second)))


def wilson_upper(errors: int, count: int) -> float | None:
    if count <= 0:
        return None
    z, rate = 1.95996398454, errors / count
    return (
        rate
        + z * z / (2 * count)
        + z * math.sqrt(rate * (1 - rate) / count + z * z / (4 * count * count))
    ) / (1 + z * z / count)


def fit_baseline(
    train: Sequence[dict], calibration: Sequence[dict], *, config: BaselineConfig | None = None
) -> dict:
    config = config or BaselineConfig()
    config.validate()
    if not train or not calibration or len(train) + len(calibration) > 20_000:
        raise ValueError("baseline needs bounded nonempty train/calibration")
    all_samples = list(train) + list(calibration)
    for sample in all_samples:
        validate_sample(sample)
    train_tokens = {t for s in train for t in group_tokens(s, ("session", "pair"))}
    calibration_tokens = {t for s in calibration for t in group_tokens(s, ("session", "pair"))}
    if train_tokens & calibration_tokens or len({s["sample_id"] for s in all_samples}) != len(
        all_samples
    ):
        raise ValueError("training/calibration session, run, pair or capture leakage")
    evidence, layouts = (
        {s["evidence"] for s in all_samples},
        {tuple(s["feature_names"]) for s in all_samples},
    )
    specifications = {s.get("feature_spec", "touch-code-coefficients-v1") for s in all_samples}
    if len(evidence) != 1 or len(layouts) != 1 or len(specifications) != 1:
        raise ValueError("evidence or feature layout mismatch")
    grouped, excluded = defaultdict(list), []
    for sample in train:
        label = pose_label(sample["truth"])
        reason = (
            "no-neighbour control"
            if label == "none"
            else (
                "no-observable-code"
                if not sample["signal_gate"]["detected"]
                else (
                    "incomplete feature vector"
                    if any(v is None for v in sample["features"])
                    else None
                )
            )
        )
        if reason:
            excluded.append({"sample_id": sample["sample_id"], "reason": reason})
        else:
            grouped[label].append(sample)
    width = len(train[0]["feature_names"])
    centroids = {
        label: [mean([s["features"][i] for s in group]) for i in range(width)]
        for label, group in sorted(grouped.items())
    }
    scales = [
        max(
            config.feature_scale_floor,
            math.sqrt(
                variance(
                    [
                        s["features"][i] - centroids[label][i]
                        for label, group in grouped.items()
                        for s in group
                    ]
                )
            ),
        )
        for i in range(width)
    ]
    model = {
        "schema": "esptelepathy.pose_model",
        "schema_version": 1,
        "model_version": MODEL_VERSION,
        "evidence": next(iter(evidence)),
        "physical_admission": False,
        "feature_spec": next(iter(specifications)),
        "feature_names": list(next(iter(layouts))),
        "feature_scales": scales,
        "centroids": centroids,
        "config": asdict(config),
        "train_sha256": canonical_hash(sorted(train, key=lambda s: s["sample_id"])),
        "calibration_sha256": canonical_hash(sorted(calibration, key=lambda s: s["sample_id"])),
        "train_ids": sorted(s["sample_id"] for s in train),
        "calibration_ids": sorted(s["sample_id"] for s in calibration),
        "fit_group_tokens": [list(t) for t in sorted(train_tokens | calibration_tokens)],
        "source_hashes": sorted({h for s in all_samples for h in s["source_hashes"]}),
        "excluded_training_samples": excluded,
        "radius": 0.0,
        "margin_threshold": config.minimum_margin,
        "confidence_semantics": "diagnostic distance/margin score, not calibrated probability",
        "readiness": "no_observable_training_signal" if not centroids else "uncalibrated",
    }
    distances_ok, margins_ok, rows, counts = [], [], [], Counter()
    for sample in calibration:
        distances, expected = _distances(model, sample["features"]), pose_label(sample["truth"])
        missing = sum(v is None for v in sample["features"]) / width
        if (
            not distances
            or not sample["signal_gate"]["detected"]
            or missing > config.maximum_missing_fraction
        ):
            rows.append(
                {
                    "sample_id": sample["sample_id"],
                    "expected": expected,
                    "predicted": "unknown",
                    "correct": expected == "none",
                    "distance": None,
                    "margin": 0.0,
                }
            )
            continue
        distance, predicted = distances[0]
        margin, correct = _margin(distances), predicted == expected
        rows.append(
            {
                "sample_id": sample["sample_id"],
                "expected": expected,
                "predicted": predicted,
                "correct": correct,
                "distance": distance,
                "margin": margin,
            }
        )
        if correct:
            distances_ok.append(distance)
            margins_ok.append(margin)
            counts[expected] += 1
    missing_classes = [
        label for label in centroids if counts[label] < config.minimum_calibration_per_class
    ]
    if centroids and not missing_classes and distances_ok:
        model["radius"] = max(
            0.5, quantile(distances_ok, config.calibration_quantile) * config.radius_multiplier
        )
        model["margin_threshold"] = max(
            config.minimum_margin,
            min(0.8, quantile(margins_ok, 1 - config.calibration_quantile) * 0.75),
        )
        model["readiness"] = (
            "simulated_calibration"
            if model["evidence"] == "simulated"
            else "physical_gates_unresolved"
        )
    elif centroids:
        model["readiness"] = "calibration_missing_or_confounded_classes"
    accepted = [
        r
        for r in rows
        if r["distance"] is not None
        and r["distance"] <= model["radius"]
        and r["margin"] >= model["margin_threshold"]
    ]
    errors = sum(not r["correct"] for r in accepted)
    if errors:
        model["readiness"] = "calibration_contains_false_accepts"
    model["calibration"] = {
        "samples": len(calibration),
        "missing_classes": missing_classes,
        "accepted": len(accepted),
        "false_accepts": errors,
        "observed_error": errors / len(accepted) if accepted else None,
        "coverage": len(accepted) / len(calibration),
        "binomial_error_upper95": wilson_upper(errors, len(accepted)),
        "rows": rows,
        "scope": "calibration only; final evaluation never selects thresholds",
    }
    model["sha256"] = canonical_hash(model)
    return model


def infer_pose(
    model: dict,
    sample: dict,
    *,
    source: str,
    target: str,
    t_us: int | None = None,
    ttl_us: int = 1_000_000,
) -> dict:
    """Only numeric features, signal gate and evidence affect the inferred relation.

    Truth and metadata are deliberately not read. Source/target names label the
    output only. Real data remains unknown until physical admission is added.
    """
    if model.get("schema") != "esptelepathy.pose_model" or model.get("schema_version") != 1:
        raise ValueError("unsupported pose model")
    if not source or not target or source == target:
        raise ValueError("inference needs distinct source and target")
    if isinstance(ttl_us, bool) or not isinstance(ttl_us, int) or not 1 <= ttl_us <= 60_000_000:
        raise ValueError("ttl_us must be 1..60000000")
    timestamp = sample.get("t_us") if t_us is None else t_us
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or not 0 <= timestamp < 2**64:
        raise ValueError("inference timestamp invalid")
    values = sample.get("features", [])
    if (
        sample.get("feature_names") != model["feature_names"]
        or len(values) != len(model["feature_names"])
        or sample.get("feature_spec", "touch-code-coefficients-v1") != model["feature_spec"]
    ):
        raise ValueError("inference feature layout mismatch")
    if any(v is not None and not finite_number(v) for v in values):
        raise ValueError("inference feature non-finite")
    evidence = sample.get("evidence")
    if evidence not in ("derived", "simulated") or evidence != model.get("evidence"):
        raise ValueError("cannot cross simulated/measured evidence classes")
    result = {
        "source": source,
        "target": target,
        "status": "unknown",
        "evidence": evidence,
        "confidence": 0.0,
        "t_us": timestamp,
        "ttl_us": ttl_us,
        "transform": None,
        "reason": "unqualified_model",
        "support": {
            "origin": "inference",
            "clock_scope": "replay",
            "source_hashes": list(sample.get("source_hashes", [])),
            "model_sha256": model["sha256"],
            "feature_sha256": canonical_hash(values),
            "confidence_semantics": model["confidence_semantics"],
            "physical_claim": False,
            "calibration_readiness": model["readiness"],
        },
    }
    if evidence != "simulated":
        result["reason"] = "physical_observability_and_calibration_gates_unresolved"
        return result
    if model["readiness"] != "simulated_calibration":
        result["reason"] = model["readiness"]
        return result
    if sample.get("signal_gate", {}).get("detected") is not True:
        result["reason"] = "no_observable_code_or_failed_controls"
        return result
    missing = sum(v is None for v in values) / len(values)
    result["support"]["missing_feature_fraction"] = missing
    if missing > model["config"]["maximum_missing_fraction"]:
        result["reason"] = "insufficient_channels"
        return result
    distances = _distances(model, values)
    if not distances:
        result["reason"] = "no_templates"
        return result
    distance, label = distances[0]
    margin = _margin(distances)
    result["support"].update(
        distance=distance,
        margin=margin,
        radius=model["radius"],
        minimum_margin=model["margin_threshold"],
        candidate_count=len(distances),
    )
    if margin < model["margin_threshold"]:
        result.update(status="ambiguous", reason="competing_pose_templates")
    elif distance > model["radius"]:
        result["reason"] = "outside_calibrated_response_coverage"
    else:
        score = max(0.0, min(1.0, margin * (1 - distance / (2 * model["radius"])) * (1 - missing)))
        result.update(
            status="accepted",
            transform=json.loads(label),
            confidence=score,
            reason="supported_by_simulated_response_templates",
        )
    return result


def evaluate_baseline(model: dict, evaluation: Sequence[dict]) -> dict:
    if not evaluation:
        raise ValueError("evaluation cannot be empty")
    fit_tokens = {tuple(t) for t in model["fit_group_tokens"]}
    for sample in evaluation:
        validate_sample(sample)
        if (
            group_tokens(sample, ("session", "pair")) & fit_tokens
            or sample["sample_id"] in model["train_ids"] + model["calibration_ids"]
        ):
            raise ValueError("evaluation leaks fit/calibration identity or capture")
    rows, confusion, groups = [], defaultdict(Counter), defaultdict(list)
    for sample in evaluation:
        source, target = sample["metadata"]["board_pair"]
        output = infer_pose(model, sample, source=source, target=target)
        expected = pose_label(sample["truth"])
        predicted = (
            pose_label({"presence": True, "transform": output["transform"]})
            if output["status"] == "accepted"
            else output["status"]
        )
        row = {
            "sample_id": sample["sample_id"],
            "expected": expected,
            "predicted": predicted,
            "accepted": output["status"] == "accepted",
            "correct": predicted == expected,
            "confidence": output["confidence"],
            "reason": output["reason"],
        }
        rows.append(row)
        confusion[expected][predicted] += 1
        groups["pair:" + "|".join(sorted(sample["metadata"]["board_pair"]))].append(row)
        groups["environment:" + sample["metadata"]["environment"]].append(row)

    def summarize(items: list[dict]) -> dict:
        accepted = [r for r in items if r["accepted"]]
        errors = sum(not r["correct"] for r in accepted)
        return {
            "count": len(items),
            "accepted": len(accepted),
            "coverage": len(accepted) / len(items),
            "false_accepts": errors,
            "selective_error": errors / len(accepted) if accepted else None,
            "error_upper95": wilson_upper(errors, len(accepted)),
            "unknown_or_ambiguous": len(items) - len(accepted),
        }

    bins = []
    for low, high in ((0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.000001)):
        items = [r for r in rows if r["accepted"] and low <= r["confidence"] < high]
        bins.append(
            {
                "score_range": [low, min(1.0, high)],
                "count": len(items),
                "observed_accuracy": mean([float(r["correct"]) for r in items]) if items else None,
            }
        )
    counts = Counter(r["expected"] for r in rows)
    return {
        "schema": "esptelepathy.pose_evaluation",
        "schema_version": 1,
        "evidence": model["evidence"],
        "model_sha256": model["sha256"],
        "evaluation_sha256": canonical_hash(sorted(evaluation, key=lambda s: s["sample_id"])),
        "metrics": summarize(rows),
        "class_balance": dict(sorted(counts.items())),
        "majority_baseline": max(counts.values()) / len(rows),
        "balanced_chance": 1 / len(counts),
        "confusion": {k: dict(v) for k, v in sorted(confusion.items())},
        "by_group": {k: summarize(v) for k, v in sorted(groups.items())},
        "score_reliability": bins,
        "score_is_probability": False,
        "rows": rows,
        "physical_claim": False,
        "independent_board_pairs": len(
            {tuple(sorted(s["metadata"]["board_pair"])) for s in evaluation}
        ),
        "interval_caution": "Wilson assumes independent accepted samples; within-pair correlation can make this optimistic. It is not a physical assurance bound.",
    }


def permute_training_labels(samples: Sequence[dict], *, seed: int) -> list[dict]:
    result = copy.deepcopy(list(samples))
    truths = [s["truth"] for s in result]
    random.Random(seed).shuffle(truths)
    for sample, truth in zip(result, truths, strict=True):
        sample["truth"] = truth
    return result


def synthetic_response_volume(
    *,
    seed: int = 2903,
    model: str = "spatial",
    pairs: int = 6,
    orientations: Sequence[int] = (0, 1, 2, 3),
    offsets: Sequence[float] = (-2, 0, 2),
    noise: float = 4.0,
    coupling: float = 120.0,
    permutations: int = 19,
    include_absent: bool = True,
) -> dict:
    if (
        not 3 <= pairs <= 24
        or not orientations
        or not offsets
        or len(orientations) * len(offsets) > 128
    ):
        raise ValueError("synthetic campaign size bound")
    samples, counter = [], 0
    for pair in range(pairs):
        conditions = [(q, off, True) for q in orientations for off in offsets] + (
            [(0, 0, False)] if include_absent else []
        )
        for q, off, present in conditions:
            capture = simulate_capture(
                SimulationConfig(
                    model=model,
                    quarter_turns=q,
                    offset=float(off),
                    noise=noise,
                    coupling=coupling,
                    samples=64,
                    present=present,
                ),
                seed=seed + counter * 1009,
                board_id=f"sim-p{pair}-a",
                peer_id=f"sim-p{pair}-b",
            )
            diagnostics = analyse_capture(
                capture["records"],
                capture["schedule"],
                control_seed=seed + counter * 7919 + 43,
                permutations=permutations,
                include_psd=False,
            )
            samples.append(
                build_response_sample(diagnostics, capture["truth"], capture["metadata"])
            )
            counter += 1
    return response_volume(
        samples,
        campaign={
            "generator": "synthetic_response_volume-v1",
            "seed": seed,
            "field_model": model,
            "pairs": pairs,
            "orientations": list(orientations),
            "offsets": list(offsets),
            "noise": noise,
            "coupling": coupling,
            "physical_calibration": False,
        },
    )


def build_demo_model(ambiguous: bool = False) -> tuple[dict, dict]:
    volume = synthetic_response_volume(model="orientation_alias" if ambiguous else "spatial")
    split = split_response_volume(volume["samples"], mode=("pair", "session", "board"), seed=6133)
    parts = materialise_split(volume["samples"], split)
    model = fit_baseline(parts["train"], parts["calibration"])
    evaluation = evaluate_baseline(model, parts["evaluation"])
    return model, {
        "split": split,
        "evaluation": evaluation,
        "campaign": volume["campaign"],
        "samples_sha256": volume["samples_sha256"],
    }


def validate_builtin_model(bundle: dict, *, ambiguous: bool | None = None) -> tuple[dict, dict]:
    """Validate content identity and synthetic lineage of a frozen laboratory model."""
    if (
        not isinstance(bundle, dict)
        or bundle.get("schema") != "esptelepathy.builtin_synthetic_model"
        or type(bundle.get("schema_version")) is not int
        or bundle.get("schema_version") != 1
    ):
        raise ValueError("unsupported built-in synthetic model asset")
    if bundle.get("evidence") != "simulated" or type(bundle.get("ambiguous")) is not bool:
        raise ValueError("built-in asset must declare simulated lineage and field mode")
    if ambiguous is not None and bundle["ambiguous"] != ambiguous:
        raise ValueError("built-in synthetic field mode mismatch")
    model, qualification = bundle.get("model"), bundle.get("qualification")
    if not isinstance(model, dict) or not isinstance(qualification, dict):
        raise ValueError("built-in model and qualification must be objects")
    body = {k: v for k, v in model.items() if k != "sha256"}
    if canonical_hash(body) != model.get("sha256") or model.get("model_version") != MODEL_VERSION:
        raise ValueError("built-in synthetic model integrity/version mismatch")
    if model.get("evidence") != "simulated" or model.get("physical_admission") is not False:
        raise ValueError("built-in model cannot claim physical admission")
    if canonical_hash(qualification) != bundle.get("qualification_sha256"):
        raise ValueError("built-in qualification integrity mismatch")
    evaluation = qualification.get("evaluation", {})
    if (
        evaluation.get("model_sha256") != model["sha256"]
        or evaluation.get("evidence") != "simulated"
    ):
        raise ValueError("built-in qualification belongs to another model or evidence class")
    return model, qualification


@lru_cache(maxsize=2)
def _demo_model(ambiguous: bool = False) -> tuple[dict, dict]:
    """Load immutable synthetic qualification; rebuild only if asset is absent."""
    name = "synthetic_alias_v1.json" if ambiguous else "synthetic_left_edge_v1.json"
    path = Path(__file__).with_name("data") / name
    if not path.exists():
        return build_demo_model(ambiguous)
    if path.stat().st_size > 2_000_000:
        raise ValueError("built-in synthetic model exceeds asset bound")
    bundle = json.loads(path.read_text(encoding="utf-8"))
    return validate_builtin_model(bundle, ambiguous=ambiguous)


def demo_pipeline(
    *,
    seed: int = 99371,
    quarter_turns: int = 0,
    offset: float = 0,
    noise: float = 4,
    coupling: float = 120,
    present: bool = True,
    ambiguous: bool = False,
    source: str = "sim-a",
    target: str = "sim-b",
    missing_channels: tuple[int, ...] = (),
    include_psd: bool = False,
) -> dict:
    """Synthetic raw trace -> identification -> pose; interactive values never refit the model."""
    model, qualification = _demo_model(ambiguous)
    capture = simulate_capture(
        SimulationConfig(
            model="orientation_alias" if ambiguous else "spatial",
            quarter_turns=quarter_turns,
            offset=offset,
            noise=noise,
            coupling=coupling,
            present=present,
            missing_channels=missing_channels,
        ),
        seed=seed,
        board_id=source,
        peer_id=target,
    )
    diagnostics = analyse_capture(
        capture["records"],
        capture["schedule"],
        control_seed=seed + 613,
        permutations=39,
        include_traces=True,
        include_psd=include_psd,
    )
    sample = build_response_sample(diagnostics, capture["truth"], capture["metadata"])
    observation = infer_pose(model, sample, source=source, target=target)
    return {
        "schema": "esptelepathy.synthetic_pipeline",
        "schema_version": 1,
        "evidence": "simulated",
        "records": capture["records"],
        "schedule": capture["schedule"],
        "truth": capture["truth"],
        "provenance": capture["provenance"],
        "metadata": capture["metadata"],
        "diagnostics": diagnostics,
        "observation": observation,
        "qualification": copy.deepcopy(qualification),
        "model_sha256": model["sha256"],
        "physical_claim": False,
    }


def evaluate_feature_ablations(samples: Sequence[dict], split: dict) -> dict:
    """Freeze group allocation while evaluating channel/mode subsets.

    Observability admission is held fixed from raw acquisition. These are pose
    feature ablations conditional on that gate, not new presence experiments.
    Each subset gets training-only templates and calibration-only rejection;
    evaluation labels never select a feature subset or threshold.
    """
    assert_no_leakage(samples, split)
    names = samples[0]["feature_names"]
    first_channel = names[0].split(".")[1]
    masks = {
        "all_channels_all_modes": list(range(len(names))),
        "one_channel_only": [
            i for i, name in enumerate(names) if name.split(".")[1] == first_channel
        ],
        "one_source_mode_only": [i for i, name in enumerate(names) if name.endswith(".mode0")],
    }
    results = {}
    for name, indices in masks.items():
        if not indices:
            continue
        selected = copy.deepcopy(list(samples))
        for sample in selected:
            sample["feature_names"] = [sample["feature_names"][i] for i in indices]
            sample["features"] = [sample["features"][i] for i in indices]
            sample["feature_spec"] = (
                sample.get("feature_spec", "touch-code-coefficients-v1") + ":" + name
            )
        frozen = copy.deepcopy(split)
        frozen["source_sha256"] = canonical_hash(sorted(selected, key=lambda s: s["sample_id"]))
        frozen.pop("sha256", None)
        frozen["sha256"] = canonical_hash(frozen)
        parts = materialise_split(selected, frozen)
        model = fit_baseline(parts["train"], parts["calibration"])
        results[name] = {
            "feature_names": selected[0]["feature_names"],
            "model_readiness": model["readiness"],
            "model_sha256": model["sha256"],
            "evaluation": evaluate_baseline(model, parts["evaluation"]),
        }
    return {
        "schema": "esptelepathy.feature_ablations",
        "schema_version": 1,
        "evidence": samples[0]["evidence"],
        "frozen_group_split": split["sha256"],
        "results": results,
        "physical_claim": False,
        "selection": "No subset is automatically promoted from evaluation results.",
    }
