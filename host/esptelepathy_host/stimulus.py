"""Deterministic bounded LED frames and coded-stimulus software references.

Generated bits and frames are software artifacts. Their electrical effect is
unmeasured. The source of truth for output limits is the canonical board JSON.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from .board import load_reference_profile

_REFERENCE = load_reference_profile()
MAX_COMPONENT = _REFERENCE["led"]["max_component_pwm"]
MAX_TOTAL_RGB = _REFERENCE["led"]["max_total_rgb"]
PATTERNS = (
    "off",
    "uniform",
    "checker",
    "row",
    "column",
    "quadrant",
    "sparse",
    "random_half",
    "diagonal",
)
CODE_FAMILIES = ("low", "high", "prbs7", "hadamard32", "balanced128")


def _uint(value: int, name: str, maximum: int = 0xFFFFFFFF) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{name} must be an unsigned integer <= {maximum}")
    return value


def _next(state: int) -> int:
    state ^= (state << 13) & 0xFFFFFFFF
    state ^= state >> 17
    state ^= (state << 5) & 0xFFFFFFFF
    return state & 0xFFFFFFFF


def _permutation(size: int, seed: int) -> list[int]:
    state = seed or 0x6D2B79F5
    values = list(range(size))
    for i in range(size - 1, 0, -1):
        state = _next(state)
        j = state % (i + 1)
        values[i], values[j] = values[j], values[i]
    return values


def validate_frame(frame: Sequence[Sequence[int]]) -> None:
    if len(frame) != 64:
        raise ValueError("exactly 64 RGB pixels required")
    total = 0
    for pixel in frame:
        if len(pixel) != 3:
            raise ValueError("each pixel must have RGB components")
        for component in pixel:
            _uint(component, "component", MAX_COMPONENT)
            total += component
    if total > MAX_TOTAL_RGB:
        raise ValueError("total RGB budget exceeded; no silent brightness clipping")


def make_frame(
    pattern: str,
    rgb: tuple[int, int, int] = (0, 4, 0),
    *,
    seed: int = 1,
    phase: int = 0,
) -> list[list[int]]:
    if pattern not in PATTERNS:
        raise ValueError("unknown frame pattern")
    _uint(seed, "seed")
    _uint(phase, "phase")
    if len(rgb) != 3:
        raise ValueError("RGB needs three components")
    for component in rgb:
        _uint(component, "component", MAX_COMPONENT)
    selected: set[int] = set()
    for y in range(8):
        for x in range(8):
            if (
                pattern == "uniform"
                or (pattern == "checker" and (x + y + phase) % 2 == 0)
                or (pattern == "row" and y == phase % 8)
                or (pattern == "column" and x == phase % 8)
                or (pattern == "quadrant" and (y // 4) * 2 + x // 4 == phase % 4)
                or (pattern == "sparse" and y * 8 + x == phase % 64)
                or (pattern == "diagonal" and (x + y + phase) % 8 == 0)
            ):
                selected.add(y * 8 + x)
    if pattern == "random_half":
        selected = set(_permutation(64, seed)[:32])
    frame = [list(rgb) if i in selected else [0, 0, 0] for i in range(64)]
    validate_frame(frame)
    return frame


def frame_bytes(frame: Sequence[Sequence[int]]) -> bytes:
    validate_frame(frame)
    return bytes(component for pixel in frame for component in pixel)


def frame_id(frame: Sequence[Sequence[int]]) -> str:
    """Hash logical row-major RGB bytes, independent of any claimed physical map."""
    return "sha256:" + hashlib.sha256(frame_bytes(frame)).hexdigest()


def pack_grb(frame: Sequence[Sequence[int]], mapping: Sequence[int]) -> bytes:
    """Pure software packing; callers must separately verify physical mapping."""
    validate_frame(frame)
    if (
        len(mapping) != 64
        or any(type(x) is not int for x in mapping)
        or sorted(mapping) != list(range(64))
    ):
        raise ValueError("physical mapping must be a complete permutation")
    packed = bytearray(192)
    for logical, pixel in enumerate(frame):
        physical = mapping[logical]
        packed[physical * 3 : physical * 3 + 3] = bytes((pixel[1], pixel[0], pixel[2]))
    return bytes(packed)


def load_summary(
    frame: Sequence[Sequence[int]],
    previous: Sequence[Sequence[int]] | None = None,
) -> dict:
    validate_frame(frame)
    if previous is not None:
        validate_frame(previous)
    row_totals = [0] * 8
    column_totals = [0] * 8
    quadrant_totals = [0] * 4
    rgb_totals = [0] * 3
    active_pixels = 0
    for index, pixel in enumerate(frame):
        y, x = divmod(index, 8)
        value = sum(pixel)
        row_totals[y] += value
        column_totals[x] += value
        quadrant_totals[(y // 4) * 2 + x // 4] += value
        active_pixels += value > 0
        for component in range(3):
            rgb_totals[component] += pixel[component]
    last = 0
    transitions = 0
    for byte in pack_grb(frame, list(range(64))):
        for shift in range(7, -1, -1):
            bit = (byte >> shift) & 1
            transitions += bit != last
            last = bit
    transitions += last != 0
    total = sum(rgb_totals)
    return {
        "frame_id": frame_id(frame),
        "total_rgb": total,
        "rgb_totals": rgb_totals,
        "row_totals": row_totals,
        "column_totals": column_totals,
        "quadrant_totals": quadrant_totals,
        "active_pixels": active_pixels,
        "logical_grb_bit_transitions": transitions,
        "changed_pixels": (
            sum(list(a) != list(b) for a, b in zip(frame, previous, strict=True))
            if previous is not None
            else None
        ),
        "delta_rgb": (
            sum(
                abs(a - b)
                for p, q in zip(frame, previous, strict=True)
                for a, b in zip(p, q, strict=True)
            )
            if previous is not None
            else None
        ),
        "predicted_dynamic_led_ma": total * 20 / 255,
        "current_model": "unverified 20mA per full channel; excludes idle/MCU/radio",
        "measured_current_ma": None,
    }


def generate_code(family: str, *, seed: int = 1, index: int = 1) -> list[int]:
    """Return exact symbols. Different metadata is not necessarily a different code."""
    if family not in CODE_FAMILIES:
        raise ValueError("unknown code family")
    _uint(seed, "seed")
    _uint(index, "index")
    if family == "low":
        return [0]
    if family == "high":
        return [1]
    if family == "hadamard32":
        if not 1 <= index < 32:
            raise ValueError("Hadamard row must be 1..31; row0 is a DC control")
        return [1 - ((index & column).bit_count() % 2) for column in range(32)]
    if family == "balanced128":
        ones = set(_permutation(128, seed)[:64])
        return [int(i in ones) for i in range(128)]
    if not 1 <= seed <= 127:
        raise ValueError("PRBS7 nonzero initial state must be 1..127")
    state = seed
    code = []
    for _ in range(127):
        code.append(state & 1)
        feedback = ((state >> 6) ^ (state >> 5)) & 1
        state = ((state << 1) | feedback) & 127
    return code


def code_id(symbols: Sequence[int]) -> str:
    if not 1 <= len(symbols) <= 128 or any(type(x) is not int or x not in (0, 1) for x in symbols):
        raise ValueError("code needs 1..128 binary symbols")
    return "sha256:" + hashlib.sha256(bytes(symbols)).hexdigest()


def code_descriptor(
    family: str,
    *,
    seed: int = 1,
    index: int = 1,
    symbol_us: int = 100000,
) -> dict:
    if type(symbol_us) is not int or not 1000 <= symbol_us <= 1_000_000:
        raise ValueError("symbol_us must be 1000..1000000")
    symbols = generate_code(family, seed=seed, index=index)
    return {
        "algorithm": "etp-codes-v1",
        "family": family,
        "seed": seed,
        "index": index,
        "symbol_us": symbol_us,
        "symbols": symbols,
        "code_id": code_id(symbols),
        "period_us": len(symbols) * symbol_us,
        "physical_execution_authorized": False,
        "warning": "PRBS7 seeds are cyclic shifts; wrong-code controls need fixed alignment.",
    }
