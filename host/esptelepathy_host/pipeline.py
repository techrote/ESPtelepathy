"""Immutable raw dataset -> validated analysis -> rejecting synthetic surface.

Physical captures stop at diagnostics until the research gates are admitted.
Every simulated result retains the exact input bundle, model and assumptions.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from .dataset import create_dataset, write_report
from .effects import render_surface
from .inference import _demo_model, infer_pose
from .observability import analyse_baseline, analyse_capture, canonical_hash
from .response import build_response_sample
from .simulation import SIMULATION_VERSION, SimulationConfig, simulate_capture
from .telemetry import (
    MAX_MANIFEST_BYTES,
    analysis_evidence,
    canonical_json,
    hash_file,
    integer,
    iter_capture,
    make_record,
    require,
    safe_dataset_path,
    strict_json,
    validate_dataset,
)
from .topology import solve_topology

ROOT = Path(__file__).resolve().parents[2]
MAX_ANALYSIS_RECORDS = 200_000
MAX_REPORT_BYTES = 16 * 1024 * 1024


def source_identity() -> dict:
    """Check declared package bytes; this does not authenticate the publisher."""
    identity = {"source_commit": "unknown", "source_tree": "unknown", "source_clean": None}
    packaged = ROOT / "ARTIFACT-MANIFEST.json"
    if packaged.exists() or packaged.is_symlink():
        identity.update(
            source_clean=False,
            source_identity_origin="artifact_manifest_declaration",
            package_files_verified=False,
            package_integrity_scope="manifest-listed-payload-files",
            publisher_authenticated=False,
        )
        try:
            require(
                packaged.is_file() and not packaged.is_symlink(),
                "package manifest must be a regular file, not a link",
            )
            with packaged.open("rb") as stream:
                raw = stream.read(MAX_MANIFEST_BYTES + 1)
            value = strict_json(raw, limit=MAX_MANIFEST_BYTES)
            identity["package_manifest_sha256"] = hashlib.sha256(raw).hexdigest()
            require(
                isinstance(value, dict)
                and value.get("schema") == "esptelepathy.artifact"
                and type(value.get("schema_version")) is int
                and value["schema_version"] == 1
                and value.get("kind") == "host"
                and value.get("profile") == "host-toolkit"
                and type(value.get("source_clean")) is bool,
                "unsupported package source declaration",
            )
            for key in ("source_commit", "source_tree"):
                declared = value.get(key)
                require(
                    isinstance(declared, str)
                    and len(declared) == 40
                    and all(c in "0123456789abcdef" for c in declared),
                    "package needs full declared Git identities",
                )
                identity[key] = declared
            files = value.get("files")
            require(
                isinstance(files, list) and 0 < len(files) <= 2046,
                "package file list must contain 1..2046 entries",
            )
            root, checked, names, folded, total = ROOT.resolve(), [], set(), set(), 0
            reserved = {"CON", "PRN", "AUX", "NUL"} | {
                f"{prefix}{number}" for prefix in ("COM", "LPT") for number in range(1, 10)
            }
            for item in files:
                require(isinstance(item, dict), "package file entry must be an object")
                name = item.get("path")
                require(
                    isinstance(name, str)
                    and 0 < len(name) <= 240
                    and all(
                        c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-"
                        for c in name
                    ),
                    "unsafe package payload path",
                )
                parts = name.split("/")
                require(
                    all(
                        part not in {"", ".", ".."}
                        and part.casefold() != ".git"
                        and not part.endswith(".")
                        and part.split(".")[0].upper() not in reserved
                        for part in parts
                    )
                    and name not in {"ARTIFACT-MANIFEST.json", "START-HERE.txt"}
                    and name.casefold() not in folded,
                    "unsafe, generated or duplicate package payload path",
                )
                names.add(name)
                folded.add(name.casefold())
                size = integer(item.get("bytes"), "package payload bytes", high=32 * 1024 * 1024)
                digest = item.get("sha256")
                require(
                    isinstance(digest, str)
                    and len(digest) == 64
                    and all(c in "0123456789abcdef" for c in digest),
                    "invalid package payload hash",
                )
                total += size
                require(total <= 128 * 1024 * 1024, "package payload exceeds 128 MiB")
                candidate = root
                for part in parts:
                    candidate /= part
                    require(not candidate.is_symlink(), "package payload contains a link")
                path = safe_dataset_path(root, name)
                checked.append((path, size, digest))
            executing = Path(__file__).resolve().relative_to(root).as_posix()
            require(executing in names, "package declaration omits executing pipeline source")
            for path, size, expected in checked:
                require(
                    path.is_file() and path.stat().st_size == size,
                    "package payload is missing, nonregular or has changed size",
                )
                digest, remaining = hashlib.sha256(), size
                with path.open("rb") as stream:
                    while remaining:
                        block = stream.read(min(65536, remaining))
                        require(bool(block), "package payload truncated during verification")
                        digest.update(block)
                        remaining -= len(block)
                    require(not stream.read(1), "package payload grew during verification")
                require(digest.hexdigest() == expected, "package payload hash mismatch")
            identity.update(
                source_clean=value["source_clean"],
                package_files_verified=True,
                package_verified_files=len(checked),
                package_verified_bytes=total,
            )
        except (OSError, ValueError) as exc:
            identity["package_verification_error"] = str(exc)[:1024]
    else:
        try:

            def git(*args):
                return subprocess.check_output(
                    ["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL, text=True, timeout=3
                ).strip()

            identity.update(
                source_commit=git("rev-parse", "HEAD"),
                source_tree=git("rev-parse", "HEAD^{tree}"),
                source_clean=not bool(git("status", "--porcelain", "--untracked-files=no")),
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return {**identity, "python": sys.version.split()[0], "kind": "host-software"}


def save_simulation(output, *, config: SimulationConfig | None = None, seed: int = 99371) -> dict:
    """Create an explicitly synthetic raw capture, never a physical attestation."""
    config = config or SimulationConfig()
    # The simulator uses dataclass tuples internally; the persisted contract is
    # strict JSON (arrays). This conversion changes no numeric observations.
    bundle = json.loads(json.dumps(simulate_capture(config, seed=seed), allow_nan=False))
    first = bundle["records"][0]
    identity = make_record(
        record="session",
        evidence="simulated",
        run_id=first["run_id"],
        session_id=first["session_id"],
        board_id=first["board_id"],
        seq=0,
        t_us=0,
        data={
            "physical_board_id": "sim-unit-a",
            "hardware_id": "sim-no-physical-hardware",
            "board_profile": SIMULATION_VERSION,
            "board_verification": "simulated",
            "firmware": {
                "git_sha": "unknown",
                "build_config": "host-simulation-no-firmware",
                "idf_version": "not-applicable-host",
            },
            "role": "receiver",
            "clock": {"unit": "us", "bits": 64, "scope": "local"},
            "capabilities": {
                "touch_channels": list(config.channels),
                "four_edge_sensing_verified": False,
            },
            "configurations": {"synthetic-raw-v1": bundle["provenance"]["configuration"]},
            "simulation_model": SIMULATION_VERSION,
            "simulated_peer_id": bundle["metadata"]["peer_id"],
        },
    )
    metadata = {
        "created_utc": datetime.now(UTC).isoformat(),
        "protocol": {"id": "synthetic-response-field-v1", "version": 1},
        "operator": "host-simulator",
        "host_source": source_identity(),
        "environment": {"kind": "invented-linear-field", "physical_measurements": False},
        "fixture": {"kind": "simulation-input", "truth": bundle["truth"]},
        "analysis": {
            "method": "observability-v1",
            "control_seed": seed + 613,
            "permutations": 39,
            "include_traces": True,
            "include_psd": False,
        },
        "exclusions": [],
        "simulation": bundle["provenance"],
        "stimulus_seed": seed,
        "response_metadata": bundle["metadata"],
    }
    return create_dataset(
        output,
        records=[identity, *bundle["records"]],
        schedule=bundle["schedule"],
        metadata=metadata,
    )


def read_validated_dataset(directory) -> tuple[dict, dict, list, dict]:
    """Validate bytes before allocating the smaller bounded analysis working set."""
    root = Path(directory)
    validation = validate_dataset(root)
    manifest_file = root / "manifest.json"
    require(manifest_file.is_file(), "manifest must be a regular file")
    with manifest_file.open("rb") as stream:
        manifest_bytes = stream.read(MAX_MANIFEST_BYTES + 1)
    manifest = strict_json(manifest_bytes, limit=MAX_MANIFEST_BYTES)
    require(
        hashlib.sha256(manifest_bytes).hexdigest() == validation["manifest_sha256"],
        "manifest changed between validation and analysis",
    )
    require(
        sum(item["records"] for item in manifest["captures"]) <= MAX_ANALYSIS_RECORDS,
        "analysis allocation exceeds 200000 records; split into independent sessions",
    )
    schedule_file = safe_dataset_path(root, manifest["stimulus"]["schedule_file"])
    require(schedule_file.is_file(), "schedule must be a regular file")
    with schedule_file.open("rb") as stream:
        schedule_bytes = stream.read(2 * 1024 * 1024 + 1)
    schedule = strict_json(schedule_bytes, limit=2 * 1024 * 1024)
    require(
        hashlib.sha256(schedule_bytes).hexdigest() == manifest["stimulus"]["sha256"],
        "schedule changed between validation and analysis",
    )
    groups = defaultdict(list)
    actual_records = 0
    for item in manifest["captures"]:
        for record in iter_capture(
            safe_dataset_path(root, item["path"]), expected_sha256=item["sha256"]
        ):
            actual_records += 1
            require(
                actual_records <= MAX_ANALYSIS_RECORDS,
                "actual analysis allocation exceeds 200000 records",
            )
            groups[(record["board_id"], record["session_id"])].append(record)
    require(
        not schedule or len(groups) == 1,
        "coded analysis requires one receiver-local session per dataset; no clock inference",
    )
    return manifest, validation, schedule, dict(groups)


def _analyse_loaded(
    manifest,
    validation,
    schedule,
    groups,
    *,
    include_traces: bool | None = None,
    include_psd: bool | None = None,
    control_seed: int | None = None,
    permutations: int | None = None,
) -> dict:
    defaults = manifest["analysis"]
    control_seed = defaults.get("control_seed", 9109) if control_seed is None else control_seed
    permutations = defaults.get("permutations", 99) if permutations is None else permutations
    include_traces = (
        defaults.get("include_traces", True) if include_traces is None else include_traces
    )
    include_psd = defaults.get("include_psd", True) if include_psd is None else include_psd
    integer(control_seed, "control seed")
    integer(permutations, "permutations", 19, 999)
    require(
        type(include_traces) is bool and type(include_psd) is bool, "analysis flags must be boolean"
    )
    diagnostics = []
    for key in sorted(groups):
        records = groups[key]
        if not any(record["record"] == "touch_sample" for record in records):
            continue
        kwargs = {"include_traces": include_traces, "include_psd": include_psd}
        diagnostics.append(
            analyse_capture(
                records, schedule, control_seed=control_seed, permutations=permutations, **kwargs
            )
            if schedule
            else analyse_baseline(records, **kwargs)
        )
    require(bool(diagnostics), "no raw touch samples available for analysis")
    return {
        "schema": "esptelepathy.dataset_analysis",
        "schema_version": 1,
        "evidence": analysis_evidence([manifest["evidence"]]),
        "run_id": manifest["run_id"],
        "source_manifest_sha256": validation["manifest_sha256"],
        "source_capture_sha256": [item["sha256"] for item in manifest["captures"]],
        "source_evidence": manifest["evidence"],
        "validation": validation,
        "parameters": {
            "control_seed": control_seed,
            "permutations": permutations,
            "include_traces": include_traces,
            "include_psd": include_psd,
        },
        "method": "coded-observability" if schedule else "passive-baseline",
        "analyses": diagnostics,
        "physical_observability": "unresolved",
        "pose_admission": "synthetic-demonstrator-only"
        if manifest["evidence"] == "simulated"
        else "unknown-physical-prerequisites-unresolved",
    }


def analyse_dataset(directory, **kwargs) -> dict:
    software = source_identity()
    report = _analyse_loaded(*read_validated_dataset(directory), **kwargs)
    # Execution provenance belongs to the standalone report. The canonical
    # replay computation stays independent of the checkout that verifies it.
    report["analysis_software"] = software
    return report


def evaluate_synthetic_dataset(directory) -> dict:
    """Run the frozen synthetic estimator only on its explicit simulation bundle."""
    manifest, validation, schedule, groups = read_validated_dataset(directory)
    require(
        manifest.get("evidence") == "simulated",
        "physical inference is not admitted; use analyse for measured captures",
    )
    report = _analyse_loaded(manifest, validation, schedule, groups)
    require(
        len(report["analyses"]) == 1 and report["method"] == "coded-observability",
        "synthetic pose demo requires one coded receiver session",
    )
    require(
        manifest["simulation"]["model"] == SIMULATION_VERSION,
        "unsupported synthetic model; no silent calibration substitution",
    )
    config = manifest["simulation"]["configuration"]
    SimulationConfig(**config).validate()
    require(
        config["model"] == manifest["simulation"]["field_model"]
        and canonical_hash(config) == manifest["simulation"]["configuration_sha256"],
        "simulation field/configuration hash mismatch",
    )
    session = next(
        record for records in groups.values() for record in records if record["record"] == "session"
    )
    require(
        session["data"]["configurations"].get("synthetic-raw-v1") == config,
        "simulation configuration differs from captured session",
    )
    model, qualification = _demo_model(config["model"] == "orientation_alias")
    metadata = manifest["response_metadata"]
    require(
        metadata["board_id"] == report["analyses"][0]["board_id"]
        and metadata["peer_id"] == session["data"].get("simulated_peer_id")
        and metadata["peer_id"] != metadata["board_id"]
        and sorted(metadata["board_pair"]) == sorted([metadata["board_id"], metadata["peer_id"]]),
        "response metadata does not bind the captured receiver and declared simulated source",
    )
    sample = build_response_sample(report["analyses"][0], manifest["fixture"]["truth"], metadata)
    observation = infer_pose(model, sample, source=metadata["board_id"], target=metadata["peer_id"])
    topology = solve_topology(
        [observation],
        now_us=observation["t_us"],
        nodes=metadata["board_pair"],
        clock_scope="replay",
    )
    effects = {
        name: [
            render_surface(topology, tick=tick, effect=name, brightness=12) for tick in (0, 7, 31)
        ]
        for name in ("waves", "particles", "weave")
    }
    result = {
        "schema": "esptelepathy.surface_replay",
        "schema_version": 1,
        "evidence": "simulated",
        "physical_claim": False,
        "source_manifest_sha256": report["source_manifest_sha256"],
        "analysis": report,
        "response": sample,
        "observation": observation,
        "model_sha256": model["sha256"],
        "qualification": copy.deepcopy(qualification),
        "topology": topology,
        "effects": effects,
        "limits": [
            "Invented coupling geometry; no physical calibration.",
            "Fixture labels are retained for evaluation, never used as pose features.",
            "Effects are logical 8x8 pixels; physical wiring and LED mapping remain gated.",
        ],
    }
    result["sha256"] = canonical_hash(result)
    return result


def demonstrate(output, *, config: SimulationConfig | None = None, seed: int = 99371) -> dict:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    save_simulation(output / "dataset", config=config, seed=seed)
    result = evaluate_synthetic_dataset(output / "dataset")
    write_report(output / "result.json", result)
    return {
        "path": str(output),
        "evidence": "simulated",
        "sha256": result["sha256"],
        "pose": result["observation"]["status"],
        "topology": result["topology"]["counts"],
        "physical_claim": False,
    }


def replay_demonstration(directory) -> dict:
    software = source_identity()
    root = Path(directory)
    saved = root / "result.json"
    require(
        saved.is_file() and saved.stat().st_size <= MAX_REPORT_BYTES, "replay report exceeds bound"
    )
    expected = strict_json(saved.read_bytes(), limit=MAX_REPORT_BYTES)
    actual = evaluate_synthetic_dataset(root / "dataset")
    require(
        canonical_json(expected) == canonical_json(actual),
        "replay differs: source, model or result changed; saved result was not replaced",
    )
    return {
        "verified": True,
        "evidence": "simulated",
        "sha256": actual["sha256"],
        "result_file_sha256": hash_file(saved),
        "replay_software": software,
        "topology": actual["topology"]["counts"],
        "physical_claim": False,
    }


def read_json_file(path: Path, *, limit=MAX_REPORT_BYTES):
    require(path.is_file() and path.stat().st_size <= limit, "JSON input exceeds bound")
    with path.open("rb") as stream:
        return strict_json(stream.read(limit + 1), limit=limit)


def print_or_save(value: dict, output: Path | None) -> None:
    if output is None:
        print(json.dumps(value, sort_keys=True, indent=2, allow_nan=False))
    else:
        write_report(output, value)
        print(
            json.dumps(
                {
                    "path": str(output),
                    "sha256": hash_file(output),
                    "evidence": value.get("evidence", "hypothesis"),
                },
                sort_keys=True,
            )
        )
