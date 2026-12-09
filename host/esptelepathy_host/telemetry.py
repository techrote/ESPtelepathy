"""Strict version-1 capture contract. Unknown additive fields are preserved."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID

SCHEMA = "esptelepathy.capture"
SCHEMA_VERSION = 1
MANIFEST_SCHEMA = "esptelepathy.dataset"
MAX_LINE_BYTES = 16384
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_RAW_BYTES = 128 * 1024 * 1024
MAX_RECORDS = 2_000_000
MAX_SESSIONS = 256
MAX_BOARDS = 64
UINT32_MAX = (1 << 32) - 1
UINT64_MAX = (1 << 64) - 1
EVIDENCE = frozenset({"measured", "derived", "simulated", "hypothesis"})
FAMILIES = frozenset(
    {
        "session",
        "touch_sample",
        "led_state",
        "led_tx",
        "gpio_probe",
        "espnow_rx",
        "espnow_tx",
        "imu_sample",
        "pose_truth",
        "event",
    }
)


class CaptureError(ValueError):
    """Invalid, unsupported or ambiguous evidence; never silently repaired."""


def require(test, reason):
    if not test:
        raise CaptureError(reason)


def text(value, name="text", limit=128, empty=False):
    require(isinstance(value, str), f"{name} must be text")
    require((empty or len(value) > 0) and len(value) <= limit, f"{name} length invalid")
    require(all(ord(c) >= 32 and ord(c) != 127 for c in value), f"{name} contains controls")
    return value


def integer(value, name="integer", low=0, high=UINT64_MAX):
    require(type(value) is int and low <= value <= high, f"{name} must be integer {low}..{high}")
    return value


def number(value, name="number"):
    require(
        type(value) in (int, float) and abs(value) <= UINT64_MAX and math.isfinite(value),
        f"{name} must be finite",
    )
    return value


def boolean(value, name="boolean"):
    require(type(value) is bool, f"{name} must be boolean")
    return value


def obj(value, fields=(), name="object"):
    require(isinstance(value, dict), f"{name} must be object")
    missing = sorted(set(fields) - value.keys())
    require(not missing, f"{name} missing fields: {', '.join(missing)}")
    return value


def choice(value, options, name="value"):
    require(isinstance(value, str) and value in options, f"unsupported {name}")
    return value


def uuid(value, name="UUID"):
    text(value, name, 36)
    try:
        require(str(UUID(value)) == value, f"{name} must be canonical UUID")
    except ValueError as exc:
        raise CaptureError(f"{name} must be canonical UUID") from exc
    return value


def sha256(value, name="SHA-256"):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), f"invalid {name}")
    return value


def json_bounds(value, depth=0):
    require(depth <= 16, "JSON nesting exceeds 16 levels")
    if isinstance(value, dict):
        require(len(value) <= 128, "JSON object exceeds 128 fields")
        for key, child in value.items():
            text(key, "JSON key")
            json_bounds(child, depth + 1)
    elif isinstance(value, list):
        require(len(value) <= 4096, "JSON array exceeds 4096 elements")
        for child in value:
            json_bounds(child, depth + 1)
    elif type(value) is float:
        require(math.isfinite(value), "nonfinite JSON value")
    elif type(value) is int:
        require(abs(value) <= UINT64_MAX, "JSON integer exceeds uint64 magnitude")
    elif isinstance(value, str):
        require(len(value) <= MAX_LINE_BYTES, "JSON string exceeds bound")
    else:
        require(value is None or type(value) is bool, "unsupported JSON value")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def strict_json(data, *, limit=MAX_LINE_BYTES):
    require(isinstance(data, (str, bytes)), "JSON input must be text or bytes")
    require(
        len(data if isinstance(data, bytes) else data.encode("utf-8")) <= limit,
        "JSON input exceeds byte bound",
    )
    try:
        result = json.loads(data, object_pairs_hook=_unique)
        json_bounds(result)
        return result
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise CaptureError(f"invalid UTF-8 JSON: {exc}") from exc


def canonical_json(value):
    json_bounds(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def firmware(value):
    obj(value, ("git_sha", "build_config", "idf_version"), "firmware")
    text(value["git_sha"], "git_sha")
    require(
        value["git_sha"] == "unknown" or re.fullmatch(r"[0-9a-f]{40}", value["git_sha"]),
        "git_sha requires full 40-character commit or explicit unknown",
    )
    text(value["build_config"], "build_config")
    text(value["idf_version"], "idf_version")
    if "elf_sha256" in value:
        sha256(value["elf_sha256"], "ELF hash")


def validate_record(record):
    obj(
        record,
        (
            "schema",
            "schema_version",
            "record",
            "evidence",
            "run_id",
            "session_id",
            "board_id",
            "seq",
            "t_us",
            "stimulus_id",
            "data",
        ),
        "envelope",
    )
    json_bounds(record)
    require(record["schema"] == SCHEMA, "unknown capture schema")
    require(
        type(record["schema_version"]) is int and record["schema_version"] == 1,
        "unsupported capture schema version",
    )
    family = choice(record["record"], FAMILIES, "record family")
    evidence = choice(record["evidence"], EVIDENCE, "evidence class")
    uuid(record["run_id"], "run_id")
    uuid(record["session_id"], "session_id")
    text(record["board_id"], "board_id", 64)
    integer(record["seq"], "sequence", high=UINT32_MAX)
    integer(record["t_us"], "local timestamp")
    if record["stimulus_id"] is not None:
        text(record["stimulus_id"], "stimulus_id")
    if "transport_drops" in record:
        integer(record["transport_drops"], "transport_drops")
    data = obj(record["data"], name="data")
    if family == "session":
        obj(
            data,
            (
                "physical_board_id",
                "hardware_id",
                "board_profile",
                "board_verification",
                "firmware",
                "role",
                "clock",
                "capabilities",
                "configurations",
            ),
            "session",
        )
        for key in ("physical_board_id", "hardware_id", "board_profile"):
            text(data[key], key)
        for key in ("profile_sha256", "verification_sha256"):
            if key in data:
                sha256(data[key], key)
        choice(
            data["board_verification"],
            {"reference_only", "verified", "suspected_clone", "simulated"},
            "board verification",
        )
        if evidence in {"measured", "derived"}:
            require(
                data["board_verification"] != "simulated",
                "measured/derived session declares simulated board",
            )
            require(
                not data["physical_board_id"].lower().startswith(("sim-", "unassigned")),
                "measured/derived session needs assigned physical ID",
            )
            require(
                not data["hardware_id"].lower().startswith("sim-"),
                "measured/derived session has simulated hardware",
            )
        firmware(data["firmware"])
        choice(data["role"], {"receiver", "emitter", "coordinator", "standalone"}, "role")
        clock = obj(data["clock"])
        require(
            clock.get("unit") == "us" and clock.get("bits") == 64 and clock.get("scope") == "local",
            "clock must be local uint64 microseconds",
        )
        capabilities = obj(data["capabilities"])
        if "touch_channels" in capabilities:
            channels = capabilities["touch_channels"]
            require(
                isinstance(channels, list) and 1 <= len(channels) <= 14,
                "declared touch channels must be a bounded nonempty list",
            )
            for channel in channels:
                integer(channel, "declared touch channel", 1, 14)
            require(len(channels) == len(set(channels)), "duplicate declared touch channel")
        if "touch_gpio_mask" in capabilities:
            mask = integer(capabilities["touch_gpio_mask"], "touch GPIO mask", 1, 0x7FFE)
            require(mask & 1 == 0, "GPIO0 is not a touch channel")
            if "touch_channels" in capabilities:
                require(
                    mask == sum(1 << channel for channel in capabilities["touch_channels"]),
                    "declared touch channel list/mask mismatch",
                )
        for name, config in obj(data["configurations"]).items():
            text(name, "config ID")
            obj(config)
    elif family == "touch_sample":
        obj(
            data,
            (
                "channel",
                "gpio",
                "raw",
                "smooth",
                "benchmark",
                "proximity",
                "valid",
                "reason",
                "config_id",
                "led_state",
                "radio_state",
            ),
            family,
        )
        integer(data["channel"], "touch channel", 1, 14)
        require(
            type(data["gpio"]) is int and data["gpio"] == data["channel"],
            "touch GPIO must equal channel",
        )
        for key in ("raw", "smooth", "benchmark", "proximity"):
            if data[key] is not None:
                integer(data[key], key, high=UINT32_MAX)
        valid = boolean(data["valid"], "validity")
        text(data["reason"], "reason")
        require(
            not valid or (data["raw"] is not None and data["reason"] == "ok"),
            "valid sample needs raw/ok",
        )
        require(valid or data["reason"] != "ok", "invalid sample must give reason")
        for key in ("config_id", "led_state", "radio_state"):
            text(data[key], key)
        for key in ("denoise", "filter_enabled"):
            if key in data:
                boolean(data[key], key)
        for key in ("scan_start_us", "scan_end_us", "scheduled_us"):
            if key in data:
                integer(data[key], key)
        require(
            data.get("scan_start_us", 0) <= data.get("scan_end_us", UINT64_MAX),
            "scan end precedes start",
        )
    elif family == "led_state":
        obj(data, ("frame_id", "brightness_limit", "load"), family)
        sha256(data["frame_id"], "frame ID")
        limit = integer(data["brightness_limit"], "brightness_limit", high=255)
        obj(data["load"])
        if "rgb" in data:
            require(
                isinstance(data["rgb"], list) and len(data["rgb"]) == 64,
                "frame needs 64 RGB triples",
            )
            flat = []
            for pixel in data["rgb"]:
                require(isinstance(pixel, list) and len(pixel) == 3, "pixel must have RGB values")
                flat.extend(integer(v, "LED component", high=limit) for v in pixel)
            require(
                hashlib.sha256(bytes(flat)).hexdigest() == data["frame_id"],
                "LED content hash mismatch",
            )
    elif family == "led_tx":
        obj(
            data,
            (
                "start_us",
                "end_us",
                "byte_count",
                "bit_count",
                "mode",
                "payload_sha256",
                "reset_us",
                "probe_id",
            ),
            family,
        )
        for key in ("start_us", "end_us", "byte_count", "bit_count", "reset_us"):
            integer(data[key], key)
        require(data["end_us"] >= data["start_us"], "LED TX time regressed")
        require(data["bit_count"] == 8 * data["byte_count"], "LED TX bit/byte mismatch")
        text(data["mode"], "mode")
        sha256(data["payload_sha256"])
        if data["probe_id"] is not None:
            text(data["probe_id"], "probe_id")
    elif family == "gpio_probe":
        obj(
            data,
            ("pin_mask", "code_family", "code_index", "seed", "symbol_us", "symbols", "enabled"),
            family,
        )
        integer(data["pin_mask"], "pin_mask", high=(1 << 49) - 1)
        text(data["code_family"], "code_family")
        integer(data["code_index"], "code index", high=255)
        integer(data["seed"], "seed", high=UINT32_MAX)
        integer(data["symbol_us"], "symbol_us", 1, 1_000_000)
        integer(data["symbols"], "symbols", high=4096)
        boolean(data["enabled"])
    elif family in {"espnow_rx", "espnow_tx"}:
        obj(data, ("peer_id", "peer_seq", "local_us", "packet_type", "status"), family)
        for key in ("peer_id", "packet_type", "status"):
            text(data[key], key)
        integer(data["peer_seq"], "peer sequence", high=UINT32_MAX)
        integer(data["local_us"], "local_us")
        if data.get("rssi_dbm") is not None:
            integer(data["rssi_dbm"], "RSSI", -127, 20)
    elif family == "imu_sample":
        obj(data, ("accel_m_s2", "gyro_rad_s", "temperature_c", "valid", "config_id"), family)
        valid = boolean(data["valid"])
        for key in ("accel_m_s2", "gyro_rad_s"):
            vector = data[key]
            require(not valid or vector is not None, "valid IMU needs both vectors")
            if vector is not None:
                require(isinstance(vector, list) and len(vector) == 3, "IMU vector needs 3 values")
                for value in vector:
                    number(value, key)
        if data["temperature_c"] is not None:
            number(data["temperature_c"], "IMU temperature")
        text(data["config_id"], "config_id")
    elif family == "pose_truth":
        obj(
            data,
            (
                "source",
                "target",
                "method",
                "presence",
                "quarter_turns",
                "offset_mm",
                "gap_mm",
                "fixture_id",
            ),
            family,
        )
        for key in ("source", "target", "fixture_id"):
            text(data[key], key)
        choice(data["method"], {"operator", "fixture", "simulation"}, "truth method")
        require(
            evidence == "simulated" or data["method"] != "simulation",
            "simulation truth needs simulated evidence",
        )
        boolean(data["presence"])
        if data["quarter_turns"] is not None:
            integer(data["quarter_turns"], "quarter_turns", high=3)
        for key in ("offset_mm", "gap_mm"):
            if data[key] is not None:
                number(data[key], key)
        require(data["gap_mm"] is None or data["gap_mm"] >= 0, "gap cannot be negative")
    elif family == "event":
        obj(data, ("kind", "message", "dropped_records"), family)
        text(data["kind"], "event kind")
        text(data["message"], "event message", 1024, empty=True)
        integer(data["dropped_records"], "dropped_records")
    return record


def make_record(
    *,
    record,
    run_id,
    session_id,
    board_id,
    seq,
    t_us,
    data,
    evidence="simulated",
    stimulus_id=None,
    **extensions,
):
    return validate_record(
        dict(
            extensions,
            schema=SCHEMA,
            schema_version=1,
            record=record,
            evidence=evidence,
            run_id=run_id,
            session_id=session_id,
            board_id=board_id,
            seq=seq,
            t_us=t_us,
            stimulus_id=stimulus_id,
            data=data,
        )
    )


@dataclass
class CaptureState:
    require_session: bool = True
    records: int = 0
    gaps: int = 0
    declared_drops: int = 0
    invalid_samples: int = 0
    run_id: str | None = None
    evidence: str | None = None
    families: Counter = field(default_factory=Counter)
    sessions: dict = field(default_factory=dict)
    boards: set = field(default_factory=set)

    def accept(self, record):
        validate_record(record)
        require(self.records < MAX_RECORDS, "record limit exceeded")
        if self.run_id is None:
            self.run_id, self.evidence = record["run_id"], record["evidence"]
        require(record["run_id"] == self.run_id, "capture mixes run IDs")
        require(record["evidence"] == self.evidence, "capture mixes evidence classes")
        key = (record["board_id"], record["session_id"])
        prev = self.sessions.get(key)
        family, data = record["record"], record["data"]
        if prev is None:
            require(len(self.sessions) < MAX_SESSIONS, "session limit exceeded")
            require(
                not self.require_session or family == "session",
                "session identity must precede samples",
            )
            require(len(self.boards | {key[0]}) <= MAX_BOARDS, "board limit exceeded")
            prev = {
                "seq": record["seq"],
                "t_us": record["t_us"],
                "identity": data if family == "session" else None,
                "transport_drops": record.get("transport_drops", 0),
                "frames": set(),
            }
            self.sessions[key] = prev
            self.boards.add(key[0])
        else:
            require(family != "session", "duplicate session identity; reboot needs new UUID")
            delta = (record["seq"] - prev["seq"]) & UINT32_MAX
            require(0 < delta < (1 << 31), "duplicate, stale or ambiguous sequence")
            require(record["t_us"] >= prev["t_us"], "local timestamp regressed")
            drops = record.get("transport_drops", prev["transport_drops"])
            require(drops >= prev["transport_drops"], "transport drop counter regressed")
            self.gaps += delta - 1
            prev.update(seq=record["seq"], t_us=record["t_us"], transport_drops=drops)
        if family in {"touch_sample", "imu_sample"} and prev["identity"] is not None:
            require(
                data["config_id"] in prev["identity"]["configurations"],
                "unknown sample configuration",
            )
            if family == "touch_sample":
                capabilities = prev["identity"]["capabilities"]
                if "touch_channels" in capabilities:
                    require(
                        data["channel"] in capabilities["touch_channels"],
                        "sample channel absent from declared touch channels",
                    )
                if "touch_gpio_mask" in capabilities:
                    require(
                        capabilities["touch_gpio_mask"] & (1 << data["channel"]),
                        "sample channel absent from declared touch mask",
                    )
                config = prev["identity"]["configurations"][data["config_id"]]
                if "channel_mask" in config:
                    mask = integer(config["channel_mask"], "configured channel mask", 1, 0x7FFE)
                    require(
                        mask & (1 << data["channel"]),
                        "sample channel absent from configuration mask",
                    )
        if family == "led_state":
            if "rgb" in data:
                require(
                    len(prev["frames"]) < 4096 or data["frame_id"] in prev["frames"],
                    "frame dictionary bound",
                )
                prev["frames"].add(data["frame_id"])
            else:
                require(data["frame_id"] in prev["frames"], "LED reference precedes definition")
        if family == "event":
            self.declared_drops += data["dropped_records"]
        if family in {"touch_sample", "imu_sample"} and not data["valid"]:
            self.invalid_samples += 1
        self.families[family] += 1
        self.records += 1

    def summary(self):
        return {
            "schema_version": 1,
            "run_id": self.run_id,
            "evidence": self.evidence,
            "records": self.records,
            "boards": sorted(self.boards),
            "sessions": len(self.sessions),
            "families": dict(sorted(self.families.items())),
            "sequence_gaps": self.gaps,
            "declared_dropped_records": self.declared_drops,
            "invalid_samples": self.invalid_samples,
            "transport_dropped_records": sum(s["transport_drops"] for s in self.sessions.values()),
        }


def iter_capture(path, *, state=None, expected_sha256=None):
    state = state if state is not None else CaptureState()
    require(Path(path).is_file(), "capture must be a regular file")
    digest = hashlib.sha256()
    total_bytes = 0
    with Path(path).open("rb") as stream:
        line_number = 0
        while line := stream.readline(MAX_LINE_BYTES + 1):
            total_bytes += len(line)
            require(total_bytes <= MAX_RAW_BYTES, "raw capture exceeds 128 MiB")
            digest.update(line)
            line_number += 1
            try:
                require(len(line) <= MAX_LINE_BYTES, "capture line exceeds bound")
                require(line.endswith(b"\n"), "truncated capture line")
                record = strict_json(line)
                state.accept(record)
            except CaptureError as exc:
                raise CaptureError(f"{Path(path).name}:{line_number}: {exc}") from exc
            yield record
    require(state.records > 0, "empty capture")
    if expected_sha256 is not None:
        require(digest.hexdigest() == expected_sha256, "capture SHA-256 mismatch in parsed stream")


def hash_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_dataset_path(root, relative):
    text(relative, "dataset path", 256)
    require(
        not Path(relative).is_absolute() and ".." not in Path(relative).parts,
        "dataset path traversal",
    )
    root = Path(root).resolve()
    path = (root / relative).resolve()
    require(path.is_relative_to(root), "dataset path escapes root")
    return path


def validate_manifest(manifest):
    obj(
        manifest,
        (
            "schema",
            "schema_version",
            "evidence",
            "run_id",
            "created_utc",
            "protocol",
            "operator",
            "boards",
            "firmware",
            "environment",
            "fixture",
            "stimulus",
            "captures",
            "analysis",
            "exclusions",
        ),
        "manifest",
    )
    json_bounds(manifest)
    require(
        manifest["schema"] == MANIFEST_SCHEMA
        and type(manifest["schema_version"]) is int
        and manifest["schema_version"] == 1,
        "unsupported manifest schema/version",
    )
    choice(manifest["evidence"], EVIDENCE, "manifest evidence")
    require(
        manifest["evidence"] != "derived",
        "raw dataset cannot assert derived lineage; write a separate report from validated measured sources",
    )
    uuid(manifest["run_id"], "manifest run ID")
    try:
        date = datetime.fromisoformat(
            text(manifest["created_utc"], "UTC timestamp").replace("Z", "+00:00")
        )
        require(
            date.utcoffset() is not None and date.utcoffset().total_seconds() == 0,
            "timestamp must be UTC",
        )
    except ValueError as exc:
        raise CaptureError("invalid UTC timestamp") from exc
    for key in ("environment", "fixture", "analysis"):
        obj(manifest[key], name=key)
    protocol = obj(manifest["protocol"], ("id", "version"), "protocol")
    text(protocol["id"], "protocol ID")
    integer(protocol["version"], "protocol version", 1, 10000)
    text(manifest["operator"], "operator")
    firmware(manifest["firmware"])
    boards = manifest["boards"]
    require(isinstance(boards, list) and 1 <= len(boards) <= MAX_BOARDS, "invalid board list")
    seen = set()
    for board in boards:
        fields = ("board_id", "physical_board_id", "hardware_id", "profile_id", "verification")
        obj(board, fields, "board")
        for key in fields:
            text(board[key], key)
        require(board["board_id"] not in seen, "duplicate logical board")
        seen.add(board["board_id"])
        if "firmware" in board:
            firmware(board["firmware"])
    captures = manifest["captures"]
    require(isinstance(captures, list) and 1 <= len(captures) <= 64, "invalid capture list")
    seen = set()
    for capture in captures:
        obj(capture, ("path", "sha256", "bytes", "records"), "capture")
        text(capture["path"], "capture path", 256)
        require(capture["path"] not in seen, "duplicate capture path")
        seen.add(capture["path"])
        sha256(capture["sha256"])
        integer(capture["bytes"], "capture bytes", 1, MAX_RECORDS * MAX_LINE_BYTES)
        integer(capture["records"], "capture count", 1, MAX_RECORDS)
    stimulus = obj(manifest["stimulus"], ("schedule_file", "sha256", "seed"), "stimulus")
    text(stimulus["schedule_file"], "schedule file", 256)
    sha256(stimulus["sha256"])
    integer(stimulus["seed"], "stimulus seed", high=UINT32_MAX)
    require(isinstance(manifest["exclusions"], list), "exclusions must be list")
    attachments = manifest.get("attachments", [])
    require(isinstance(attachments, list) and len(attachments) <= 16, "invalid attachments")
    names = {item["path"] for item in manifest["captures"]} | {
        "manifest.json",
        stimulus["schedule_file"],
    }
    for attachment in attachments:
        obj(attachment, ("path", "bytes", "sha256"), "attachment")
        text(attachment["path"], "attachment path", 256)
        require(attachment["path"] not in names, "attachment path collision")
        names.add(attachment["path"])
        integer(attachment["bytes"], "attachment bytes", high=8 * 1024 * 1024)
        sha256(attachment["sha256"])
    if manifest["evidence"] == "simulated":
        model = obj(
            manifest.get("simulation"), ("model", "seed", "assumptions"), "simulation provenance"
        )
        text(model["model"], "simulation model")
        integer(model["seed"], "simulation seed", high=UINT32_MAX)
        require(
            isinstance(model["assumptions"], list) and bool(model["assumptions"]),
            "simulation assumptions required",
        )
    return manifest


def validate_dataset(directory):
    root = Path(directory)
    path = root / "manifest.json"
    require(path.is_file(), "manifest must be a regular file")
    with path.open("rb") as stream:
        manifest_bytes = stream.read(MAX_MANIFEST_BYTES + 1)
        manifest = validate_manifest(strict_json(manifest_bytes, limit=MAX_MANIFEST_BYTES))
    require(
        sum(item["bytes"] for item in manifest["captures"]) <= 128 * 1024 * 1024,
        "raw dataset exceeds 128 MiB; split into bounded session bundles",
    )
    schedule = safe_dataset_path(root, manifest["stimulus"]["schedule_file"])
    require(
        schedule.is_file() and schedule.stat().st_size <= 2 * 1024 * 1024,
        "schedule must be a regular file of at most 2 MiB",
    )
    with schedule.open("rb") as stream:
        schedule_bytes = stream.read(2 * 1024 * 1024 + 1)
    require(
        hashlib.sha256(schedule_bytes).hexdigest() == manifest["stimulus"]["sha256"],
        "stimulus schedule hash mismatch",
    )
    schedule_rows = strict_json(schedule_bytes, limit=2 * 1024 * 1024)
    require(
        isinstance(schedule_rows, list) and all(isinstance(row, dict) for row in schedule_rows),
        "schedule must be a bounded JSON array of stimulus objects",
    )
    for attachment in manifest.get("attachments", []):
        attached = safe_dataset_path(root, attachment["path"])
        require(attached.is_file(), "attachment must be a regular file")
        require(attached.stat().st_size == attachment["bytes"], "attachment byte count mismatch")
        require(hash_file(attached) == attachment["sha256"], "attachment SHA-256 mismatch")
    boards = {b["board_id"]: b for b in manifest["boards"]}
    require(
        manifest["firmware"] in [b.get("firmware", manifest["firmware"]) for b in boards.values()],
        "default firmware identity is not used by any declared board",
    )
    summaries, sessions = [], set()
    for item in manifest["captures"]:
        raw = safe_dataset_path(root, item["path"])
        require(raw.is_file(), "capture must be a regular file")
        require(raw.stat().st_size == item["bytes"], "capture byte count mismatch")
        state = CaptureState()
        for record in iter_capture(raw, state=state, expected_sha256=item["sha256"]):
            require(record["run_id"] == manifest["run_id"], "capture run differs from manifest")
            require(
                record["evidence"] == manifest["evidence"], "capture evidence differs from manifest"
            )
            board = boards.get(record["board_id"])
            require(board is not None, "capture board missing from manifest")
            if record["record"] == "session":
                key = (record["board_id"], record["session_id"])
                require(key not in sessions, "session duplicated across capture files")
                sessions.add(key)
                for key, target in (
                    ("physical_board_id", "physical_board_id"),
                    ("hardware_id", "hardware_id"),
                    ("board_profile", "profile_id"),
                    ("board_verification", "verification"),
                ):
                    require(
                        record["data"][key] == board[target], f"session {key} differs from manifest"
                    )
                expected = board.get("firmware", manifest["firmware"])
                require(
                    record["data"]["firmware"] == expected,
                    "session firmware identity mismatch (including ELF and extension fields)",
                )
                for field in ("profile_sha256", "verification_sha256"):
                    require(
                        record["data"].get(field) == board.get(field),
                        f"session {field} differs from manifest board",
                    )
        require(state.records == item["records"], "capture record count mismatch")
        summaries.append({"path": item["path"], "sha256": item["sha256"], **state.summary()})
    return {
        "schema": "esptelepathy.validation",
        "schema_version": 1,
        "valid": True,
        "evidence": manifest["evidence"],
        "run_id": manifest["run_id"],
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "captures": summaries,
        "physical_observability": "unresolved",
    }


def analysis_evidence(classes):
    values = set(classes)
    require(bool(values) and values <= EVIDENCE, "invalid evidence lineage")
    if values <= {"measured", "derived"}:
        return "derived"
    require(len(values) == 1, "cannot mix measured, simulated or hypothetical evidence")
    return next(iter(values))
