"""Canonical reference capabilities and fail-closed operator attestations.

No function accesses serial ports, flashes boards, or turns a reference design
into verification of a purchased unit.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

REFERENCE_PATH = (
    Path(__file__).resolve().parents[2]
    / "firmware/components/board/profiles/waveshare-matrix-reference-v1.json"
)
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,48}\Z")
_MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


class BoardError(ValueError):
    """A capability or declaration cannot authorize the requested operation."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise BoardError(f"duplicate attestation key: {key}")
        value[key] = item
    return value


def load_reference_profile() -> dict[str, Any]:
    """Read the same canonical JSON used by the firmware generator."""
    raw = REFERENCE_PATH.read_bytes()
    profile = json.loads(raw, object_pairs_hook=_unique_object)
    if (
        profile.get("schema") != "esptelepathy.board-profile"
        or profile.get("schema_version") != 1
        or profile.get("purchased_unit_verified") is not False
        or profile.get("authority") != "reference-design-only"
    ):
        raise BoardError("invalid reference profile: reference must remain unverified")
    profile["source_sha256"] = hashlib.sha256(raw).hexdigest()
    return profile


def attestation_template(board_id: str = "owner-board-a") -> dict[str, Any]:
    """Return an incomplete operator form, never an authorization."""
    if not isinstance(board_id, str) or not _ID.fullmatch(board_id):
        raise BoardError("invalid logical board ID")
    reference = load_reference_profile()
    return {
        "schema": "esptelepathy.board-attestation",
        "schema_version": 1,
        "evidence": "hypothesis",
        "board_id": board_id,
        "physical_board_id": "",
        "hardware_id": "",
        "profile_id": reference["profile_id"],
        "profile_sha256": reference["source_sha256"],
        "verification": "pending",
        "verification_file": "",
        "verification_sha256": "",
        "operator": "",
        "actual_revision": "unverified",
        "verified_gpio": [],
        "pin_ownership_verified": False,
        "memory_package_checked": False,
        "output_loads_checked": False,
        "led_mapping_verified": False,
        "led_polarity_verified": False,
        "led_invert_output": False,
        "logical_to_physical": None,
        "led_max_component": reference["led"]["max_component_pwm"],
        "led_max_total_rgb": reference["led"]["max_total_rgb"],
        "notes": "Complete HARDWARE-VERIFICATION.md on the named actual board.",
    }


def _pin_set(value: Any, name: str) -> set[int]:
    if (
        not isinstance(value, list)
        or len(value) > 49
        or any(type(pin) is not int or not 0 <= pin <= 48 for pin in value)
        or len(set(value)) != len(value)
    ):
        raise BoardError(f"{name} must contain unique GPIO integers 0..48")
    return set(value)


def validate_attestation(attestation: dict[str, Any], *, require_verified: bool = True) -> None:
    """Validate the declaration; this cannot independently verify physics."""
    reference = load_reference_profile()
    if (
        not isinstance(attestation, dict)
        or attestation.get("schema") != "esptelepathy.board-attestation"
        or type(attestation.get("schema_version")) is not int
        or attestation.get("schema_version") != 1
    ):
        raise BoardError("unsupported board attestation schema")
    if (
        attestation.get("profile_id") != reference["profile_id"]
        or attestation.get("profile_sha256") != reference["source_sha256"]
    ):
        raise BoardError("attestation must name the exact reviewed reference profile/hash")
    logical_id = attestation.get("board_id")
    if not isinstance(logical_id, str) or not _ID.fullmatch(logical_id):
        raise BoardError("invalid logical board ID")
    for field in (
        "pin_ownership_verified",
        "memory_package_checked",
        "output_loads_checked",
        "led_mapping_verified",
        "led_polarity_verified",
        "led_invert_output",
    ):
        if type(attestation.get(field)) is not bool:
            raise BoardError(f"{field} must be a boolean")
    allowed = set(reference["stock_touch_gpio"] + reference["stock_digital_probe_gpio"])
    allowed.update(
        reference["ownership"][key]
        for key in ("led_din", "imu_sda", "imu_scl", "imu_int1", "imu_int2")
    )
    if not _pin_set(attestation.get("verified_gpio"), "verified_gpio") <= allowed:
        raise BoardError("unknown pins need a separately reviewed profile")
    for field, maximum in (
        ("led_max_component", reference["led"]["max_component_pwm"]),
        ("led_max_total_rgb", reference["led"]["max_total_rgb"]),
    ):
        value = attestation.get(field)
        if type(value) is not int or not 0 <= value <= maximum:
            raise BoardError(f"{field} cannot raise the reference safety policy")
    mapping = attestation.get("logical_to_physical")
    if attestation["led_mapping_verified"]:
        if (
            not isinstance(mapping, list)
            or len(mapping) != 64
            or any(type(x) is not int for x in mapping)
            or sorted(mapping) != list(range(64))
        ):
            raise BoardError("LED mapping must be a complete 64-pixel permutation")
    elif mapping is not None:
        raise BoardError("unverified mapping must be null")
    verification = attestation.get("verification")
    if verification not in {"pending", "verified", "rejected"}:
        raise BoardError("invalid verification state")
    if require_verified or verification == "verified":
        if verification != "verified" or attestation.get("evidence") != "measured":
            raise BoardError("actual-board measured verification is pending")
        for field in ("physical_board_id", "actual_revision"):
            value = attestation.get(field)
            if not isinstance(value, str) or not _ID.fullmatch(value):
                raise BoardError(f"{field} is required for a named actual unit")
        hardware_id = attestation.get("hardware_id")
        if not isinstance(hardware_id, str) or not _MAC.fullmatch(hardware_id):
            raise BoardError("hardware_id must be the measured lowercase efuse base MAC")
        digest = attestation.get("verification_sha256")
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise BoardError("verification artifact SHA-256 is required")
        operator = attestation.get("operator")
        if not isinstance(operator, str) or not operator.strip():
            raise BoardError("operator is required")
        if not attestation["pin_ownership_verified"]:
            raise BoardError("actual pin ownership must be checked")
    elif attestation.get("evidence") not in {"hypothesis", "measured"}:
        raise BoardError("simulation cannot become an actual-board attestation")


def load_attestation(path: Path, *, require_verified: bool = True) -> dict[str, Any]:
    """Validate an attestation and its immutable operator verification artifact."""
    if path.stat().st_size > 65536:
        raise BoardError("attestation exceeds 64 KiB")
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    validate_attestation(value, require_verified=require_verified)
    if value["verification"] == "verified":
        name = value.get("verification_file")
        if not isinstance(name, str) or not name:
            raise BoardError("verification_file must be a safe relative path")
        relative = Path(name)
        root = path.resolve().parent
        if relative.is_absolute() or ".." in relative.parts:
            raise BoardError("verification_file must be a safe relative path")
        evidence_file = (root / relative).resolve()
        if not evidence_file.is_relative_to(root) or not evidence_file.is_file():
            raise BoardError("verification artifact missing or outside attestation directory")
        if evidence_file.stat().st_size > 10 * 1024 * 1024:
            raise BoardError("verification artifact exceeds 10 MiB")
        if hashlib.sha256(evidence_file.read_bytes()).hexdigest() != value["verification_sha256"]:
            raise BoardError("verification artifact hash mismatch")
    return value


def authorize_claims(
    attestation: dict[str, Any],
    *,
    touch: list[int] | None = None,
    probes: list[int] | None = None,
    led: bool = False,
    imu: bool = False,
    post_frame_probe: bool = False,
    runtime_mac: str | None = None,
) -> dict[str, Any]:
    """Check declared prerequisites only; this never operates hardware."""
    validate_attestation(attestation)
    reference = load_reference_profile()
    touches = _pin_set([] if touch is None else touch, "touch")
    outputs = _pin_set([] if probes is None else probes, "probes")
    if any(type(x) is not bool for x in (led, imu, post_frame_probe)):
        raise BoardError("mode flags must be booleans")
    if post_frame_probe:
        raise BoardError("post-frame probing refused: ETP-007/H4 has no conformance evidence")
    if not touches <= set(reference["stock_touch_gpio"]):
        raise BoardError("stock touch acquisition is restricted to GPIO1-7")
    if not outputs <= set(reference["stock_digital_probe_gpio"]) or touches & outputs:
        raise BoardError("probe GPIO conflicts with stock ownership")
    if runtime_mac is not None and runtime_mac != attestation["hardware_id"]:
        raise BoardError("runtime MAC does not match this physical-board attestation")
    if outputs and not attestation["memory_package_checked"]:
        raise BoardError("GPIO33-40 require actual chip/memory-package verification")
    if (outputs or led) and not attestation["output_loads_checked"]:
        raise BoardError("output loading and absence of driven connections must be checked")
    ownership = reference["ownership"]
    used = touches | outputs
    if led:
        used.add(ownership["led_din"])
        if not attestation["led_mapping_verified"] or not attestation["led_polarity_verified"]:
            raise BoardError("actual LED index map and output polarity are unverified")
    if imu:
        used.update(ownership[x] for x in ("imu_sda", "imu_scl", "imu_int1", "imu_int2"))
    missing = used - set(attestation["verified_gpio"])
    if missing:
        raise BoardError(f"unverified GPIO claims: {sorted(missing)}")
    return {
        "board_id": attestation["board_id"],
        "physical_board_id": attestation["physical_board_id"],
        "hardware_id": attestation["hardware_id"],
        "profile_id": attestation["profile_id"],
        "verification": attestation["verification"],
        "used_gpio": sorted(used),
        "duration_limit_us": 5_000_000 if outputs or led else 30_000_000,
        "heartbeat_limit_us": 2_000_000,
        "physical_execution_authorized": False,
    }


def capability_report(attestation: dict[str, Any] | None = None) -> dict[str, Any]:
    reference = load_reference_profile()
    report = {
        "schema": "esptelepathy.capabilities",
        "schema_version": 1,
        "evidence": "hypothesis",
        "profile_id": reference["profile_id"],
        "profile_sha256": reference["source_sha256"],
        "verification": "pending",
        "stock_touch_gpio": reference["stock_touch_gpio"],
        "stock_digital_probe_gpio": reference["stock_digital_probe_gpio"],
        "unavailable_touch_gpio": reference["unavailable_touch_gpio"],
        "four_edge_electrodes": False,
        "post_frame_probe_admitted": False,
        "physical_gate_passed": False,
    }
    if attestation is not None:
        validate_attestation(attestation, require_verified=False)
        report["operator_declaration"] = copy.deepcopy(attestation)
    return report


def attestation_c_header(attestation: dict[str, Any]) -> str:
    """Emit a build input. Call load_attestation first to verify the source file hash."""
    validate_attestation(attestation)
    mapping = attestation["logical_to_physical"] or list(range(64))
    mask = sum(1 << pin for pin in attestation["verified_gpio"])
    lines = [
        "/* Operator declaration only; not automatic physical qualification. */",
        "#pragma once",
        '#include "etp_board.h"',
        "#include <string.h>",
        "#define ETP_OPERATOR_PROFILE_PRESENT 1",
        f"#define ETP_OPERATOR_BOARD_ID {json.dumps(attestation['board_id'])}",
        "#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 "
        + json.dumps(attestation["profile_sha256"]),
        "static inline void etp_load_operator_profile(etp_board_profile_t *profile)",
        "{",
        "    etp_board_reference(profile);",
    ]
    for field in ("profile_id", "physical_board_id", "hardware_id", "verification_sha256"):
        value = json.dumps(attestation[field], ensure_ascii=True)
        lines.append(f"    memcpy(profile->{field}, {value}, sizeof({value}));")
    lines.extend(
        [
            "    profile->purchased_unit_verified = true;",
            f"    profile->verified_gpio_mask = UINT64_C(0x{mask:016x});",
        ]
    )
    for field in (
        "led_mapping_verified",
        "led_polarity_verified",
        "led_invert_output",
        "output_loads_checked",
        "memory_package_checked",
    ):
        lines.append(f"    profile->{field} = {str(attestation[field]).lower()};")
    for field in ("led_max_component", "led_max_total_rgb"):
        lines.append(f"    profile->{field} = {attestation[field]};")
    lines.append("    static const uint8_t map[64] = {" + ",".join(map(str, mapping)) + "};")
    lines.extend(["    memcpy(profile->logical_to_physical, map, sizeof(map));", "}"])
    return "\n".join(lines) + "\n"
