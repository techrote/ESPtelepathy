"""Explicitly synthetic coupling fields with independent stimulus/noise RNG streams.

Invented test functions exercise software; no coefficient is an ESP32 measurement.
"""

from __future__ import annotations

import dataclasses
import hashlib
import random
import uuid
from dataclasses import dataclass

from .observability import canonical_hash, finite_number

SIMULATION_VERSION = "synthetic-response-field-v1"
MODELS = (
    "spatial",
    "null",
    "total_load",
    "common_ground",
    "orientation_alias",
    "board_fingerprint",
)
ASSUMPTIONS = [
    "Hypothetical linear quasi-static 7 by 4 source-to-receiver coefficients are added to raw counts.",
    "Receiver sites lie on one edge; four source sites, response law and gains are invented.",
    "Known codes share exact receiver-local timing; physical synchronisation is not demonstrated.",
    "Integer quantisation, independent Gaussian noise, drift and missing samples are simulated.",
    "Quarter-turn success in this model cannot establish physical board observability.",
]


@dataclass(frozen=True, slots=True)
class SimulationConfig:
    model: str = "spatial"
    samples: int = 96
    period_us: int = 5000
    channels: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)
    missing_channels: tuple[int, ...] = ()
    missing_fraction: float = 0.0
    noise: float = 4.0
    drift_per_second: float = 12.0
    coupling: float = 120.0
    baseline: int = 20_000
    quarter_turns: int = 0
    offset: float = 0.0
    facing: str = "left"
    gap: float = 0.0
    present: bool = True
    radio_active: bool = False
    equal_total_brightness: bool = True
    nuisance_strength: float = 25.0
    gain_variation: float = 0.025

    def validate(self) -> None:
        if self.model not in MODELS:
            raise ValueError("unknown synthetic field model")
        if (
            isinstance(self.samples, bool)
            or not isinstance(self.samples, int)
            or not 32 <= self.samples <= 4096
        ):
            raise ValueError("simulation samples must be 32..4096")
        if (
            isinstance(self.period_us, bool)
            or not isinstance(self.period_us, int)
            or not 100 <= self.period_us <= 1_000_000
        ):
            raise ValueError("simulation period must be integer 100..1000000 us")
        if (
            not self.channels
            or len(self.channels) > 7
            or len(set(self.channels)) != len(self.channels)
        ):
            raise ValueError("simulation needs unique stock channels")
        if any(
            isinstance(ch, bool) or not isinstance(ch, int) or not 1 <= ch <= 7
            for ch in self.channels
        ):
            raise ValueError("simulated stock channels are GPIO1..7")
        if not set(self.missing_channels) <= set(self.channels):
            raise ValueError("missing channels must be in configured channels")
        if type(self.quarter_turns) is not int or self.quarter_turns not in (0, 1, 2, 3):
            raise ValueError("quarter_turns must be 0..3")
        if self.facing not in ("left", "right", "top", "bottom"):
            raise ValueError("unknown simulated facing")
        for name in (
            "missing_fraction",
            "noise",
            "drift_per_second",
            "coupling",
            "offset",
            "gap",
            "nuisance_strength",
            "gain_variation",
        ):
            if not finite_number(getattr(self, name)):
                raise ValueError(f"non-finite simulation parameter {name}")
        if (
            not 0 <= self.missing_fraction <= 1
            or not 0 <= self.noise <= 10_000
            or not 0 <= self.coupling <= 10_000
        ):
            raise ValueError("simulation noise/coupling/missing limits exceeded")
        if abs(self.offset) >= 8 or not 0 <= self.gap <= 8 or not 0 <= self.gain_variation <= 0.5:
            raise ValueError("simulation geometry/gain limits exceeded")
        if (
            isinstance(self.baseline, bool)
            or not isinstance(self.baseline, int)
            or not 10_000 <= self.baseline <= 1_000_000
        ):
            raise ValueError("simulation baseline must be 10000..1000000")
        if any(
            not isinstance(getattr(self, key), bool)
            for key in ("present", "radio_active", "equal_total_brightness")
        ):
            raise ValueError("simulation state flags must be boolean")


def _seed(seed: int, stream: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}:{stream}".encode()).digest()[:8], "big")


def transform_for(config: SimulationConfig) -> dict:
    config.validate()
    d = 8 + config.gap
    dx, dy = {
        "left": (-d, config.offset),
        "right": (d, config.offset),
        "top": (config.offset, -d),
        "bottom": (config.offset, d),
    }[config.facing]
    return {"dx": dx, "dy": dy, "quarter_turns": config.quarter_turns}


def stimulus_schedule(
    seed: int,
    samples: int,
    period_us: int,
    *,
    radio_active: bool = False,
    equal_total_brightness: bool = True,
) -> list[dict]:
    """Permuted Walsh columns; pose-blind IDs and independently varied nuisance load."""
    if (
        not isinstance(samples, int)
        or not 32 <= samples <= 4096
        or not isinstance(period_us, int)
        or not 100 <= period_us <= 1_000_000
    ):
        raise ValueError("schedule sample/period bound")
    rng, order = random.Random(_seed(seed, "schedule")), []
    while len(order) < samples:
        block = list(range(16))
        rng.shuffle(block)
        order.extend(block)
    slots = []
    for index, row in enumerate(order[:samples]):
        modes = [1.0 if (row & mask).bit_count() % 2 == 0 else -1.0 for mask in (1, 2, 4, 8)]
        load_mode = 1 if (row & 3).bit_count() % 2 == 0 else -1
        slots.append(
            {
                "t_us": index * period_us,
                "actual_t_us": index * period_us,
                "duration_us": period_us,
                "uncertainty_us": 0,
                "clock_scope": "simulation-local",
                "modes": modes,
                "total_load": 384 if equal_total_brightness else 384 + 96 * load_mode,
                "radio_active": int(radio_active and rng.random() < 0.25),
                "stimulus_id": "basis-v1",
                "seed": seed,
            }
        )
    return slots


def _field(config: SimulationConfig, channel: int, mode: int, gain: float) -> float:
    if (
        config.model == "null"
        or (not config.present and config.model != "common_ground")
        or config.model == "total_load"
    ):
        return 0.0
    if config.model == "common_ground":
        return config.coupling * (1 + 0.02 * channel) * (1.0 if mode == 0 else 0.4)
    if config.model == "board_fingerprint":
        return config.coupling * gain * (0.5 + 0.1 * channel) * (1 + 0.2 * mode)
    transform = transform_for(config)
    q = 0 if config.model == "orientation_alias" else config.quarter_turns
    x, y = ((-2.0, -2.0), (2.0, -2.0), (2.0, 2.0), (-2.0, 2.0))[mode]
    for _ in range(q):
        x, y = -y, x
    x, y = x + transform["dx"], y + transform["dy"]
    return config.coupling * gain / (1 + 0.12 * ((x + 3.5) ** 2 + (y - (channel - 4.0)) ** 2))


def simulate_capture(
    config: SimulationConfig | None = None,
    *,
    seed: int = 1141,
    board_id: str = "sim-a",
    peer_id: str = "sim-b",
    session_id: str | None = None,
    run_id: str | None = None,
    schedule_seed: int | None = None,
) -> dict:
    config = config or SimulationConfig()
    config.validate()
    if type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF:
        raise ValueError("simulation seed must be uint32")
    if board_id == peer_id or not board_id.startswith("sim-") or not peer_id.startswith("sim-"):
        raise ValueError("simulation identities must be distinct and begin sim-")
    schedule_seed = _seed(seed, "independent-stimulus") if schedule_seed is None else schedule_seed
    if type(schedule_seed) is not int or not 0 <= schedule_seed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("simulation schedule seed must be uint64")
    configuration = dataclasses.asdict(config)
    configuration_hash = canonical_hash(configuration)
    identity_hash = canonical_hash(
        {
            "model": SIMULATION_VERSION,
            "identity_version": 2,
            "seed": seed,
            "schedule_seed": schedule_seed,
            "board_id": board_id,
            "peer_id": peer_id,
            "configuration_sha256": configuration_hash,
        }
    )
    session_id = session_id or str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"esptelepathy-sim:session:{identity_hash}")
    )
    run_id = run_id or str(uuid.uuid5(uuid.NAMESPACE_URL, f"esptelepathy-sim:run:{identity_hash}"))
    uuid.UUID(session_id)
    uuid.UUID(run_id)
    sample_hash = canonical_hash(
        {"identity_sha256": identity_hash, "session_id": session_id, "run_id": run_id}
    )
    schedule = stimulus_schedule(
        schedule_seed,
        config.samples,
        config.period_us,
        radio_active=config.radio_active,
        equal_total_brightness=config.equal_total_brightness,
    )
    noise, missing = random.Random(_seed(seed, "noise")), random.Random(_seed(seed, "missing"))
    identity_rng = random.Random(_seed(0, f"identity:{board_id}:{peer_id}"))
    gains = {
        ch: 1 + identity_rng.uniform(-config.gain_variation, config.gain_variation)
        for ch in config.channels
    }
    fingerprint = 0.5 + identity_rng.random()
    records = []
    for slot in schedule:
        for channel in config.channels:
            absent = (
                channel in config.missing_channels or missing.random() < config.missing_fraction
            )
            response = sum(
                _field(
                    config,
                    channel,
                    mode,
                    fingerprint if config.model == "board_fingerprint" else gains[channel],
                )
                * value
                for mode, value in enumerate(slot["modes"])
            )
            nuisance = config.nuisance_strength * (
                (slot["total_load"] - 384) / 96 + 0.7 * slot["radio_active"]
            )
            raw = max(
                0,
                min(
                    0xFFFFFFFF,
                    round(
                        config.baseline
                        + 71 * channel
                        + config.drift_per_second * slot["t_us"] / 1_000_000
                        + response
                        + nuisance
                        + noise.gauss(0, config.noise)
                    ),
                ),
            )
            records.append(
                {
                    "schema": "esptelepathy.capture",
                    "schema_version": 1,
                    "record": "touch_sample",
                    "evidence": "simulated",
                    "run_id": run_id,
                    "session_id": session_id,
                    "board_id": board_id,
                    "seq": len(records) + 1,
                    "t_us": slot["t_us"],
                    "stimulus_id": "basis-v1",
                    "data": {
                        "channel": channel,
                        "gpio": channel,
                        "raw": None if absent else raw,
                        "smooth": None,
                        "benchmark": None,
                        "proximity": None,
                        "valid": not absent,
                        "reason": "missing" if absent else "ok",
                        "config_id": "synthetic-raw-v1",
                        "led_state": "simulated-basis",
                        "radio_state": "active" if slot["radio_active"] else "quiet",
                    },
                }
            )
    truth = {
        "presence": config.present,
        "transform": transform_for(config) if config.present else None,
        "facing": config.facing if config.present else None,
        "offset": config.offset,
        "gap": config.gap,
        "quarter_turns": config.quarter_turns,
        "source": "simulation-input; separate from sensor extraction",
    }
    return {
        "schema": "esptelepathy.simulation",
        "schema_version": 1,
        "evidence": "simulated",
        "records": records,
        "schedule": schedule,
        "truth": truth,
        "provenance": {
            "model": SIMULATION_VERSION,
            "field_model": config.model,
            "seed": seed,
            "schedule_seed": schedule_seed,
            "noise_seed": _seed(seed, "noise"),
            "missing_seed": _seed(seed, "missing"),
            "configuration": configuration,
            "configuration_sha256": configuration_hash,
            "identity_version": 2,
            "identity_sha256": identity_hash,
            "assumptions": ASSUMPTIONS,
            "record_sha256": canonical_hash(records),
            "schedule_sha256": canonical_hash(schedule),
        },
        "metadata": {
            "sample_id": f"sim-{sample_hash}",
            "session_id": session_id,
            "run_id": run_id,
            "board_id": board_id,
            "peer_id": peer_id,
            "board_pair": sorted([board_id, peer_id]),
            "environment": "simulated-default",
            "reseeded_noise": True,
            "physical_calibration": False,
        },
    }
