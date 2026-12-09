"""Versioned response volumes and jointly leakage-safe deterministic group splits."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence

from .observability import canonical_hash, finite_number

RESPONSE_VERSION, MAX_SAMPLES, MAX_FEATURES = 1, 20_000, 112
SPLIT_NAMES = ("train", "calibration", "evaluation")
SCOPES = ("session", "pair", "board", "environment")


def pose_label(truth: dict) -> str:
    """Independent fixture labels only, never called by predictive feature extraction."""
    if not isinstance(truth, dict):
        raise ValueError("truth must be an object")
    if truth.get("presence") is False:
        if truth.get("transform") is not None:
            raise ValueError("absent truth cannot carry a transform")
        return "none"
    if truth.get("presence") is not True:
        raise ValueError("independent truth must declare presence")
    transform = truth.get("transform")
    if not isinstance(transform, dict) or set(transform) != {"dx", "dy", "quarter_turns"}:
        raise ValueError("truth transform needs dx, dy, quarter_turns")
    if any(not finite_number(transform[k]) or abs(transform[k]) > 32 for k in ("dx", "dy")):
        raise ValueError("truth translation must be finite and bounded")
    if type(transform["quarter_turns"]) is not int or transform["quarter_turns"] not in (0, 1, 2, 3):
        raise ValueError("truth supports non-mirrored quarter turns only")
    return json.dumps({"dx": float(transform["dx"]), "dy": float(transform["dy"]), "quarter_turns": transform["quarter_turns"]}, sort_keys=True, separators=(",", ":"))


def validate_sample(sample: dict) -> dict:
    if not isinstance(sample, dict) or sample.get("schema") != "esptelepathy.response_sample" or type(sample.get("schema_version")) is not int or sample.get("schema_version") != 1:
        raise ValueError("unsupported response sample schema")
    if sample.get("evidence") not in ("derived", "simulated"):
        raise ValueError("response must be measured-derived or simulated")
    if not isinstance(sample.get("sample_id"), str) or not 1 <= len(sample["sample_id"]) <= 256:
        raise ValueError("response sample identity invalid")
    names, values = sample.get("feature_names"), sample.get("features")
    if not isinstance(names, list) or not isinstance(values, list) or not 1 <= len(names) <= MAX_FEATURES or len(names) != len(values):
        raise ValueError("bounded response feature vector invalid")
    if any(not isinstance(name, str) or not re.fullmatch(r"coupling\.ch(?:[1-9]|1[0-4])\.mode[0-7]", name) for name in names) or len(set(names)) != len(names):
        raise ValueError("features must be touch/code coefficients, not IDs or truth")
    if any(v is not None and not finite_number(v) for v in values):
        raise ValueError("non-finite response feature")
    hashes = sample.get("source_hashes", [])
    if not isinstance(hashes, list) or not hashes or any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes):
        raise ValueError("response source hashes required")
    metadata = sample.get("metadata", {})
    if any(not isinstance(metadata.get(k), str) or not metadata[k] for k in ("session_id", "run_id", "environment")):
        raise ValueError("response group metadata missing")
    boards = metadata.get("board_pair")
    if not isinstance(boards, list) or len(boards) != 2 or any(not isinstance(b, str) or not b for b in boards) or len(set(boards)) != 2:
        raise ValueError("response needs two distinct board identities")
    pose_label(sample.get("truth", {}))
    if not isinstance(sample.get("signal_gate"), dict) or not isinstance(sample["signal_gate"].get("detected"), bool):
        raise ValueError("response lacks explicit observability gate")
    return sample


def build_response_sample(diagnostics: dict, truth: dict, metadata: dict) -> dict:
    if diagnostics.get("schema") != "esptelepathy.observability" or diagnostics.get("schema_version") != 1:
        raise ValueError("response needs versioned observability analysis")
    if diagnostics.get("session_id") != metadata.get("session_id") or diagnostics.get("run_id") != metadata.get("run_id"):
        raise ValueError("response group identity disagrees with capture")
    sample = {"schema": "esptelepathy.response_sample", "schema_version": 1, "sample_id": metadata.get("sample_id"),
              "evidence": diagnostics["evidence"], "source_hashes": list(diagnostics["source_hashes"]), "schedule_sha256": diagnostics["schedule_sha256"],
              "feature_spec": "locally-aligned-nuisance-adjusted-coupling-v1", "feature_names": list(diagnostics["feature_names"]),
              "features": list(diagnostics["features"]), "signal_gate": dict(diagnostics["signal_gate"]), "rank": dict(diagnostics["rank"]),
              "truth": json.loads(json.dumps(truth, allow_nan=False)),
              "metadata": {k: metadata[k] for k in ("session_id", "run_id", "board_pair", "environment")}, "t_us": diagnostics["t_us"]}
    return validate_sample(sample)


def volume_summary(samples: Sequence[dict]) -> dict:
    for sample in samples:
        validate_sample(sample)
    poses = Counter(pose_label(s["truth"]) for s in samples)
    pairs = Counter("|".join(sorted(s["metadata"]["board_pair"])) for s in samples)
    coverage = defaultdict(Counter)
    for sample in samples:
        coverage["|".join(sorted(sample["metadata"]["board_pair"]))][pose_label(sample["truth"])] += 1
    return {"sample_count": len(samples), "pose_counts": dict(sorted(poses.items())), "pair_counts": dict(sorted(pairs.items())),
            "session_counts": dict(sorted(Counter(s["metadata"]["session_id"] for s in samples).items())),
            "environment_counts": dict(sorted(Counter(s["metadata"]["environment"] for s in samples).items())),
            "coverage_by_pair": {k: dict(sorted(v.items())) for k, v in sorted(coverage.items())},
            "missing_pair_pose_cells": [{"pair": pair, "pose": pose} for pair in sorted(pairs) for pose in sorted(poses) if not coverage[pair][pose]],
            "missing_feature_count": sum(sum(v is None for v in s["features"]) for s in samples),
            "signal_rejected_count": sum(not s["signal_gate"]["detected"] for s in samples), "interpolation": "none", "exclusions": []}


def response_volume(samples: Sequence[dict], *, campaign: dict | None = None) -> dict:
    if not 1 <= len(samples) <= MAX_SAMPLES:
        raise ValueError("response volume needs 1..20000 samples")
    for sample in samples:
        validate_sample(sample)
    if len({s["sample_id"] for s in samples}) != len(samples):
        raise ValueError("duplicate response sample ID")
    evidence = {s["evidence"] for s in samples}
    if len(evidence) != 1 or len({tuple(s["feature_names"]) for s in samples}) != 1:
        raise ValueError("response evidence/feature layout differs; missing channels must use null")
    ordered = sorted(samples, key=lambda s: s["sample_id"])
    return {"schema": "esptelepathy.response_volume", "schema_version": 1, "evidence": next(iter(evidence)),
            "calibrated_physical_volume": False, "samples": ordered, "samples_sha256": canonical_hash(ordered),
            "campaign": campaign or {}, "summary": volume_summary(ordered)}


def _scopes(mode: str | Sequence[str]) -> tuple[str, ...]:
    values = (mode,) if isinstance(mode, str) else tuple(mode)
    if not values or any(s not in SCOPES for s in values):
        raise ValueError("split scope must be session, pair, board or environment")
    return tuple(sorted(set(values) | {"session"}))


def group_tokens(sample: dict, scopes: Sequence[str]) -> set[tuple[str, str]]:
    metadata = sample["metadata"]
    tokens = {("capture", h) for h in sample["source_hashes"]}
    for scope in scopes:
        if scope == "pair":
            tokens.add((scope, json.dumps(sorted(metadata["board_pair"]), separators=(",", ":"))))
        elif scope == "board":
            tokens.update((scope, b) for b in metadata["board_pair"])
        elif scope == "session":
            tokens.update((("session", metadata["session_id"]), ("run", metadata["run_id"])))
        elif scope == "environment":
            tokens.add((scope, metadata["environment"]))
        else:
            raise ValueError(f"unsupported split scope {scope}")
    return tokens


def split_response_volume(samples: Sequence[dict], *, mode: str | Sequence[str] = "pair", seed: int = 6133,
                          fractions: tuple[float, float, float] = (.6, .2, .2)) -> dict:
    """Union connected leakage groups BEFORE assignment, even if sessions span pairs."""
    if not 3 <= len(samples) <= MAX_SAMPLES:
        raise ValueError("split needs 3..20000 samples")
    for sample in samples:
        validate_sample(sample)
    if len({s["sample_id"] for s in samples}) != len(samples):
        raise ValueError("duplicate sample IDs cannot be split")
    if len(fractions) != 3 or any(not finite_number(f) or f <= 0 for f in fractions) or abs(sum(fractions)-1) > 1e-9:
        raise ValueError("three positive split fractions must sum to one")
    scopes, parents, seen = _scopes(mode), list(range(len(samples))), {}
    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for i, sample in enumerate(samples):
        for token in sorted(group_tokens(sample, scopes)):
            if token in seen:
                parents[root(i)] = root(seen[token])
            else:
                seen[token] = i
    components = defaultdict(list)
    for i, sample in enumerate(samples):
        components[root(i)].append(sample)
    if len(components) < 3:
        raise ValueError("fewer than three independent leakage components; requested holdout impossible")
    groups = [sorted(g, key=lambda s: s["sample_id"]) for g in components.values()]
    def group_hash(group: list[dict]) -> str:
        identities = sorted({t for s in group for t in group_tokens(s, scopes) if t[0] != "capture"})
        return hashlib.sha256(json.dumps([seed, identities], separators=(",", ":")).encode()).hexdigest()
    groups.sort(key=group_hash)
    partitions, assignments = {name: [] for name in SPLIT_NAMES}, []
    targets = {n: len(samples)*f for n, f in zip(SPLIT_NAMES, fractions, strict=True)}
    for i, group in enumerate(groups):
        name = SPLIT_NAMES[i] if i < 3 else max(SPLIT_NAMES, key=lambda n: (targets[n]-len(partitions[n]), -SPLIT_NAMES.index(n)))
        ids = [s["sample_id"] for s in group]
        partitions[name].extend(ids)
        assignments.append({"component": group_hash(group), "split": name, "sample_ids": ids})
    result = {"schema": "esptelepathy.response_split", "schema_version": 1, "seed": seed, "scopes": list(scopes), "fractions": list(fractions),
              "source_sha256": canonical_hash(sorted(samples, key=lambda s: s["sample_id"])), "partitions": {n: sorted(ids) for n, ids in partitions.items()},
              "components": assignments, "uses_labels_for_assignment": False}
    assert_no_leakage(samples, result)
    result["sha256"] = canonical_hash(result)
    return result


def assert_no_leakage(samples: Sequence[dict], split: dict) -> None:
    if split.get("schema") != "esptelepathy.response_split" or split.get("schema_version") != 1:
        raise ValueError("unsupported split schema")
    if split.get("source_sha256") != canonical_hash(sorted(samples, key=lambda s: s["sample_id"])):
        raise ValueError("frozen split does not match response volume hash")
    by_id = {s["sample_id"]: s for s in samples}
    if len(by_id) != len(samples):
        raise ValueError("duplicate response IDs")
    scopes, partitions, assigned, token_sets = _scopes(split.get("scopes", [])), split.get("partitions", {}), set(), {}
    if set(partitions) != set(SPLIT_NAMES):
        raise ValueError("train/calibration/evaluation partitions required")
    for name in SPLIT_NAMES:
        ids = partitions[name]
        if not ids or len(set(ids)) != len(ids) or assigned & set(ids) or any(i not in by_id for i in ids):
            raise ValueError("missing, repeated or unknown split sample")
        assigned.update(ids)
        token_sets[name] = {t for i in ids for t in group_tokens(by_id[i], scopes)}
    if assigned != set(by_id):
        raise ValueError("split excludes samples without explicit exclusion")
    for i, left in enumerate(SPLIT_NAMES):
        for right in SPLIT_NAMES[i+1:]:
            if token_sets[left] & token_sets[right]:
                raise ValueError(f"leakage between {left} and {right}")


def materialise_split(samples: Sequence[dict], split: dict) -> dict[str, list[dict]]:
    assert_no_leakage(samples, split)
    by_id = {s["sample_id"]: s for s in samples}
    return {n: [by_id[i] for i in split["partitions"][n]] for n in SPLIT_NAMES}
