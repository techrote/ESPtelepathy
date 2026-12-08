#!/usr/bin/env python3
"""Generate C constants from one canonical unverified reference; no hardware I/O."""
import argparse
import hashlib
import json
from pathlib import Path


def generate(source: Path) -> str:
    raw = source.read_bytes()
    profile = json.loads(raw)
    if profile["schema_version"] != 1 or profile["purchased_unit_verified"] is not False:
        raise ValueError("only an unverified v1 reference is accepted")
    pins = profile["ownership"]

    def mask(values: list[int]) -> str:
        if not all(type(x) is int and 0 <= x <= 48 for x in values):
            raise ValueError("invalid GPIO")
        return f"UINT64_C(0x{sum(1 << x for x in set(values)):016x})"

    constants = {
        "ETP_REFERENCE_PROFILE_ID": json.dumps(profile["profile_id"]),
        "ETP_REFERENCE_SOURCE_SHA256": json.dumps(hashlib.sha256(raw).hexdigest()),
        "ETP_REFERENCE_TOUCH_MASK": mask(profile["stock_touch_gpio"]),
        "ETP_REFERENCE_PROBE_MASK": mask(profile["stock_digital_probe_gpio"]),
        "ETP_REFERENCE_LED_PIN": pins["led_din"],
        "ETP_REFERENCE_IMU_SDA": pins["imu_sda"],
        "ETP_REFERENCE_IMU_SCL": pins["imu_scl"],
        "ETP_REFERENCE_IMU_INT1": pins["imu_int1"],
        "ETP_REFERENCE_IMU_INT2": pins["imu_int2"],
        "ETP_LED_MAX_COMPONENT": profile["led"]["max_component_pwm"],
        "ETP_LED_MAX_TOTAL_RGB": profile["led"]["max_total_rgb"],
        "ETP_LED_MAX_ACTIVE_MS": profile["led"]["max_active_duration_ms"],
    }
    lines = [
        "/* Generated from waveshare-matrix-reference-v1.json; do not edit. */",
        "#pragma once",
        "#include <stdint.h>",
    ]
    lines.extend(f"#define {key} {value}" for key, value in constants.items())
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(generate(args.source), encoding="utf-8")


if __name__ == "__main__":
    main()
