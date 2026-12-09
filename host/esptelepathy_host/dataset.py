"""Immutable capture bundles. Existing datasets are never replaced."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .telemetry import (
    MANIFEST_SCHEMA,
    CaptureError,
    CaptureState,
    canonical_json,
    hash_file,
    iter_capture,
    safe_dataset_path,
    validate_dataset,
)


def session_boards(records):
    boards, firmware = {}, None
    for record in records:
        if record["record"] != "session":
            continue
        data = record["data"]
        board = {
            "board_id": record["board_id"],
            "physical_board_id": data["physical_board_id"],
            "hardware_id": data["hardware_id"],
            "profile_id": data["board_profile"],
            "verification": data["board_verification"],
            "firmware": data["firmware"],
        }
        board.update(
            {key: data[key] for key in ("profile_sha256", "verification_sha256") if key in data}
        )
        if board["board_id"] in boards and board != boards[board["board_id"]]:
            raise CaptureError("logical board changes physical identity or firmware within run")
        boards[board["board_id"]] = board
        firmware = firmware or data["firmware"]
    if not boards:
        raise CaptureError("dataset needs session identities")
    return [boards[k] for k in sorted(boards)], firmware


def create_dataset(output, *, records=None, raw_file=None, schedule, metadata, attachments=None):
    """Seal a new bundle; supplied raw_file bytes remain exactly unchanged."""
    if (records is None) == (raw_file is None):
        raise CaptureError("provide exactly one of records or raw_file")
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise CaptureError(f"refusing to replace immutable dataset: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{output.name}.partial-", dir=output.parent))
    try:
        (tmp / "raw").mkdir()
        raw = tmp / "raw/capture.ndjson"
        state, identities = CaptureState(), []
        if raw_file is not None:
            source = Path(raw_file)
            if not source.is_file() or source.stat().st_size > 128 * 1024 * 1024:
                raise CaptureError("raw source must be a regular file of at most 128 MiB")
            shutil.copyfile(raw_file, raw)
            for record in iter_capture(raw, state=state):
                if record["record"] == "session":
                    identities.append(record)
        else:
            with raw.open("xb") as stream:
                for record in records:
                    state.accept(record)
                    line = (canonical_json(record) + "\n").encode()
                    if stream.tell() + len(line) > 128 * 1024 * 1024:
                        raise CaptureError("raw dataset exceeds 128 MiB")
                    stream.write(line)
                    if record["record"] == "session":
                        identities.append(record)
        if not state.records:
            raise CaptureError("empty dataset")
        schedule_file = tmp / "schedule.json"
        schedule_file.write_text(canonical_json(schedule) + "\n", encoding="utf-8")
        boards, firmware = session_boards(identities)
        manifest = dict(metadata)
        manifest.update(
            schema=MANIFEST_SCHEMA,
            schema_version=1,
            evidence=state.evidence,
            run_id=state.run_id,
            boards=boards,
            firmware=firmware,
            captures=[
                {
                    "path": "raw/capture.ndjson",
                    "sha256": hash_file(raw),
                    "bytes": raw.stat().st_size,
                    "records": state.records,
                }
            ],
            stimulus={
                "schedule_file": "schedule.json",
                "sha256": hash_file(schedule_file),
                "seed": metadata.get("stimulus_seed", 0),
            },
        )
        manifest.pop("stimulus_seed", None)
        if attachments:
            if len(attachments) > 16:
                raise CaptureError("attachment count exceeds 16")
            manifest["attachments"] = []
            for name, source in sorted(attachments.items()):
                target = safe_dataset_path(tmp, name)
                source = Path(source)
                if (
                    name in {"manifest.json", "schedule.json", "raw/capture.ndjson"}
                    or target.exists()
                ):
                    raise CaptureError("attachment collides with dataset content")
                if not source.is_file() or source.stat().st_size > 8 * 1024 * 1024:
                    raise CaptureError("attachment missing or exceeds 8 MiB")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                manifest["attachments"].append(
                    {"path": name, "bytes": target.stat().st_size, "sha256": hash_file(target)}
                )
        (tmp / "manifest.json").write_text(canonical_json(manifest) + "\n", encoding="utf-8")
        report = validate_dataset(tmp)
        output.mkdir()  # exclusive reservation, including a concurrent creator
        for child in tmp.iterdir():
            os.rename(child, output / child.name)
        return report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_report(output, report):
    path = Path(output)
    encoded = canonical_json(report) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(encoded)
