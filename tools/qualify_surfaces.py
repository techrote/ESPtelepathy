#!/usr/bin/env python3
"""Reproduce bounded synthetic controls, frozen models and seven assembly replays.

No device discovery, serial open, flashing, RF transmission or physical stimulus.
All raw observations generated here remain explicitly simulated.
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from host.esptelepathy_host.dataset import create_dataset, write_report  # noqa: E402
from host.esptelepathy_host.inference import (  # noqa: E402
    _demo_model,
    build_demo_model,
    evaluate_baseline,
    evaluate_feature_ablations,
    fit_baseline,
    permute_training_labels,
    synthetic_response_volume,
)
from host.esptelepathy_host.lab import (  # noqa: E402
    SCENARIO_NAMES,
    evaluate_lab,
    replay_lab,
    scenario_config,
)
from host.esptelepathy_host.observability import canonical_hash  # noqa: E402
from host.esptelepathy_host.pipeline import (  # noqa: E402
    demonstrate,
    evaluate_synthetic_dataset,
    read_validated_dataset,
    replay_demonstration,
    source_identity,
)
from host.esptelepathy_host.response import (  # noqa: E402
    assert_no_leakage,
    materialise_split,
    split_response_volume,
)
from host.esptelepathy_host.simulation import SimulationConfig  # noqa: E402
from host.esptelepathy_host.telemetry import hash_file, require  # noqa: E402

CONTROL_SEED = 825110  # Separate from the frozen model campaign and its controls.


def result_summary(value: dict) -> dict:
    analysis = value["analysis"]["analyses"][0]
    return {
        "evidence": "simulated",
        "source_manifest_sha256": value["source_manifest_sha256"],
        "pose_status": value["observation"]["status"],
        "pose_reason": value["observation"]["reason"],
        "confidence": value["observation"]["confidence"],
        "signal_detected": analysis["signal_gate"]["detected"],
        "familywise_permutation_p": analysis["controls"]["familywise_permutation_p"],
        "rank": analysis["rank"],
        "topology": value["topology"]["counts"],
        "sha256": value["sha256"],
        "physical_claim": False,
    }


def require_no_pose(name: str, value: dict) -> None:
    """A negative control must withhold both a transform and a graph edge."""
    require(
        value["observation"]["status"] != "accepted"
        and value["observation"]["transform"] is None
        and value["topology"]["counts"]["accepted"] == 0,
        f"negative control admitted a pose or topology edge: {name}",
    )


def qualify(output: Path, *, rebuild_models: bool = True) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    report = {
        "schema": "esptelepathy.software_qualification",
        "schema_version": 1,
        "created_utc": datetime.now(UTC).isoformat(),
        "evidence": "simulated",
        "source": source_identity(),
        "seed": CONTROL_SEED,
        "disposition": "Experimental / Draft / HOLD",
        "hardware_operated": False,
        "physical_hypotheses": {f"H{i}": "unresolved" for i in range(1, 9)},
        "controls": {},
        "assemblies": {},
        "frozen_models": {},
    }
    conditions = {
        "aligned": SimulationConfig(),
        "rotated": SimulationConfig(quarter_turns=1),
        "offset": SimulationConfig(quarter_turns=3, offset=2),
        "no-neighbour": SimulationConfig(present=False),
        "total-load-only": SimulationConfig(model="total_load", equal_total_brightness=False),
        "radio-active": SimulationConfig(radio_active=True),
        "common-ground-no-neighbour": SimulationConfig(model="common_ground", present=False),
        "orientation-alias": SimulationConfig(model="orientation_alias"),
        "all-channels-missing": SimulationConfig(missing_channels=tuple(range(1, 8))),
        "high-noise": SimulationConfig(noise=1000),
        "unsupported-offset": SimulationConfig(offset=1),
        "board-fingerprint": SimulationConfig(model="board_fingerprint"),
    }
    for index, (name, config) in enumerate(conditions.items()):
        folder = output / "controls" / name
        demonstrate(folder, config=config, seed=CONTROL_SEED + 1009 * index)
        verified = replay_demonstration(folder)
        value = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        report["controls"][name] = {
            **result_summary(value),
            "replay_verified": verified["verified"],
        }
        if name in {"aligned", "rotated", "offset", "radio-active"}:
            require(
                value["observation"]["status"] == "accepted"
                and value["observation"]["transform"] == value["response"]["truth"]["transform"],
                f"positive control failed its independent fixture transform: {name}",
            )
        else:
            # This includes the common-ground/no-neighbour counterexample:
            # code correlation alone cannot qualify a pose or an edge.
            require_no_pose(name, value)
    original = output / "controls/aligned/dataset"
    manifest, _, schedule, _ = read_validated_dataset(original)
    original_value = json.loads((original.parent / "result.json").read_text(encoding="utf-8"))
    # Two controls deliberately reuse the exact raw capture. They are not extra
    # independent replicates and never enter a train/evaluation split.
    for name in ("wrong-code", "shuffled-truth-label"):
        metadata, alternative = copy.deepcopy(manifest), copy.deepcopy(schedule)
        metadata["stimulus_seed"] = manifest["stimulus"]["seed"]
        metadata["control"] = {
            "kind": name,
            "same_raw_source_sha256": manifest["captures"][0]["sha256"],
            "independent_replicate": False,
        }
        if name == "wrong-code":
            values = [slot["modes"] for slot in alternative]
            random.Random(CONTROL_SEED + 77777).shuffle(values)
            for slot, modes in zip(alternative, values, strict=True):
                slot["modes"] = modes
        else:
            metadata["fixture"]["truth"]["transform"]["quarter_turns"] = 2
            metadata["fixture"]["truth"]["quarter_turns"] = 2
        folder = output / "controls" / name
        folder.mkdir(parents=True)
        create_dataset(
            folder / "dataset",
            raw_file=original / "raw/capture.ndjson",
            schedule=alternative,
            metadata=metadata,
        )
        value = evaluate_synthetic_dataset(folder / "dataset")
        write_report(folder / "result.json", value)
        report["controls"][name] = {
            **result_summary(value),
            "independent_replicate": False,
            "replay_verified": replay_demonstration(folder)["verified"],
        }
        if name == "wrong-code":
            require_no_pose(name, value)
        else:
            require(
                value["observation"] == original_value["observation"],
                "fixture truth leaked into predictive inference",
            )
    expected = {
        "pair": (1, 0),
        "ribbon": (2, 0),
        "corner": (2, 0),
        "loop": (4, 0),
        "offset": (2, 0),
        "separated": (1, 1),
        "contradiction": (0, 4),
    }
    for name in SCENARIO_NAMES:
        value = json.loads(json.dumps(evaluate_lab(scenario_config(name)), allow_nan=False))
        replay = replay_lab(value)
        require(replay["sha256"] == value["sha256"], "assembly replay changed")
        counts = value["topology"]["counts"]
        require(
            (counts["accepted"], counts["rejected"]) == expected[name],
            f"assembly contract changed: {name}",
        )
        write_report(output / "assemblies" / f"{name}.json", value)
        report["assemblies"][name] = {
            "evidence": "simulated",
            "sha256": value["sha256"],
            "topology": counts,
            "replay_verified": True,
            "observation_origin": "explicit-contradiction-fixture"
            if name == "contradiction"
            else "synthetic-raw-inference",
        }
    for ambiguous, name in ((False, "spatial"), (True, "orientation-alias")):
        model, qualification = _demo_model(ambiguous)
        reproduced = None
        if rebuild_models:
            again, again_qualification = build_demo_model(ambiguous)
            require(
                again["sha256"] == model["sha256"]
                and canonical_hash(again_qualification) == canonical_hash(qualification),
                "frozen model or held-out qualification is not independently reproducible",
            )
            reproduced = True
        report["frozen_models"][name] = {
            "model_sha256": model["sha256"],
            "recomputed_from_seed": reproduced,
            "qualification": copy.deepcopy(qualification),
        }
    volume = synthetic_response_volume()
    split = split_response_volume(volume["samples"], mode=("pair", "session", "board"), seed=6133)
    assert_no_leakage(volume["samples"], split)
    parts = materialise_split(volume["samples"], split)
    shuffled = fit_baseline(
        permute_training_labels(parts["train"], seed=CONTROL_SEED + 934), parts["calibration"]
    )
    report["shuffled_training_labels"] = {
        "readiness": shuffled["readiness"],
        "evaluation": evaluate_baseline(shuffled, parts["evaluation"]),
    }
    require(shuffled["readiness"] != "simulated_calibration", "shuffled labels qualified a model")
    report["feature_ablations"] = evaluate_feature_ablations(volume["samples"], split)
    write_report(output / "response-volume.json", volume)
    write_report(output / "response-split.json", split)
    report["limits"] = [
        "No physical measurement, calibration, negative observability result or physical no-go is claimed.",
        "Code correlation can arise from common ground without a neighbour.",
        "Diagnostic confidence is not a probability; one held-out synthetic pair is weak assurance.",
        "Equal-load permutations and radio controls exercise invented fields, not actual LED/RF coupling.",
        "The baseline optical and thermal state still require operator observation.",
    ]
    report["files"] = [
        {
            "path": str(path.relative_to(output)),
            "bytes": path.stat().st_size,
            "sha256": hash_file(path),
        }
        for path in sorted(output.rglob("*"))
        if path.is_file()
    ]
    write_report(output / "qualification.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--skip-model-rebuild",
        action="store_true",
        help="explicitly omit expensive frozen-model reconstruction; reported as untested",
    )
    args = parser.parse_args()
    result = qualify(args.output, rebuild_models=not args.skip_model_rebuild)
    print(
        json.dumps(
            {
                "path": str(args.output),
                "evidence": "simulated",
                "controls": len(result["controls"]),
                "assemblies": len(result["assemblies"]),
                "physical_hypotheses": result["physical_hypotheses"],
                "source": result["source"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
