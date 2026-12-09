"""Integer 8x8 surface kernels, matched by portable firmware C; software only."""
from __future__ import annotations

from .topology import Transform

EFFECTS = ("waves", "particles", "weave")
MAX_BRIGHTNESS = 16


def _tri(phase: int) -> int:
    phase %= 256
    return phase * 2 if phase < 128 else 510 - phase * 2


def pixel_rgb(gx_q8: int, gy_q8: int, tick: int, effect: str = "waves", brightness: int = 12) -> list[int]:
    if effect not in EFFECTS:
        raise ValueError("unsupported effect")
    if type(brightness) is not int or not 0 <= brightness <= MAX_BRIGHTNESS:
        raise ValueError("brightness must be an integer 0..16")
    if type(tick) is not int or not 0 <= tick <= 0xFFFFFFFF:
        raise ValueError("tick must be uint32")
    if type(gx_q8) is not int or type(gy_q8) is not int or max(abs(gx_q8), abs(gy_q8)) > 1_000_000:
        raise ValueError("coordinate exceeds bounded effect domain")
    phase = ((gx_q8 * 5 + gy_q8 * 3 + (tick & 255) * 768) % 65536) // 256
    if effect == "waves":
        values = [_tri(phase + 171), _tri(phase + 85), _tri(phase)]
    elif effect == "weave":
        crossing = (gx_q8 // 1024 + gy_q8 // 1024) & 1
        pulse = _tri(phase)
        values = [pulse // 3, 180 + pulse // 4, 130 + pulse // 3] if crossing else [
            160 + pulse // 3, pulse // 2, 200 - pulse // 4]
    else:
        dx = abs((gx_q8 - ((tick & 127) * 64)) % 4096 - 2048)
        dy = abs((gy_q8 - ((tick & 127) * 32)) % 4096 - 2048)
        glow = max(0, 255 - (dx + dy) // 4)
        values = [glow, glow * 3 // 4 + _tri(phase) // 12, min(255, glow + 12)]
    return [min(255, channel) * brightness // 255 for channel in values]


def render_frame(transform: dict | Transform | None = None, tick: int = 0, effect: str = "waves",
                 brightness: int = 12) -> list[list[int]]:
    """Row-major logical pixels; physical index mapping belongs to board profile."""
    frame = Transform() if transform is None else transform
    if isinstance(frame, dict):
        frame = Transform.parse(frame)
    if not isinstance(frame, Transform):
        raise ValueError("invalid tile frame")
    result = []
    for y in range(8):
        for x in range(8):
            gx, gy = frame.point(x, y)
            result.append(pixel_rgb(round(gx * 256), round(gy * 256), tick, effect, brightness))
    return result


def render_surface(topology: dict, *, tick: int, effect: str = "waves", brightness: int = 12) -> dict:
    tiles = {}
    for node in topology["nodes"]:
        frame = topology["frames"][node]
        usable = frame["status"] == "connected"
        tiles[node] = {
            "rgb": render_frame(frame["transform"] if usable else None, tick, effect, brightness),
            "coordinate_mode": "component" if usable else "local_fallback",
            "component": frame["component"], "evidence": frame["evidence"]}
    return {"schema": "esptelepathy.surface", "schema_version": 1, "tick": tick,
            "effect": effect, "brightness_cap": brightness, "evidence": topology["evidence"],
            "physical_sensing_proven": False, "tiles": tiles}
