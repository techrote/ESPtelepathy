"""Predeclared operator campaigns and reproducible hypothetical fixture geometry.

Plans contain no sensor values. They cannot attest a board, authorize hardware
or supply execution timestamps. The baseline matches the passive acquisition
runtime; all active modes remain explicitly blocked.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

from .stimulus import code_descriptor, load_summary, make_frame

SCHEMA = "esptelepathy.campaign"
KINDS = ("baseline", "stock-passive", "led-self", "led-permutations", "coded-probe")
MAX_PASSIVE_US = 30_000_000
MAX_ACTIVE_US = 5_000_000
DEFAULT_SCAN_US = 1_000_000
WARMUP_SCANS = 3


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _integer(value: int, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")
    return value


def capture_plan_template() -> dict:
    """Incomplete human form for acquire; blank fields must be completed."""
    return {
        "schema": "esptelepathy.capture-plan",
        "schema_version": 1,
        "protocol": {"id": "stock-passive-baseline-v1", "version": 1},
        "operator": "",
        "environment": {
            "power": "",
            "surface": "",
            "ambient": "",
            "nearby_objects": "",
        },
        "fixture": {
            "id": "",
            "neighbour_present": False,
            "observed_led_state": "unknown",
            "placement": "",
        },
        "notes": "",
        "exclusions": [],
    }


def serial_budget(
    *,
    baud: int = 115200,
    channels: int = 7,
    scan_period_us: int = DEFAULT_SCAN_US,
    bytes_per_record: int = 900,
    reserve_fraction: float = 0.4,
) -> dict:
    """8N1 planning budget. This arithmetic is not a measured transport test."""
    _integer(baud, "baud", 1200, 20_000_000)
    _integer(channels, "channels", 1, 7)
    _integer(scan_period_us, "scan_period_us", 10_000, 1_000_000)
    _integer(bytes_per_record, "bytes_per_record", 64, 16384)
    if type(reserve_fraction) not in (int, float) or not 0.1 <= reserve_fraction <= 0.9:
        raise ValueError("reserve_fraction must be in 0.1..0.9")
    required = channels * bytes_per_record * 1_000_000 / scan_period_us
    capacity = baud / 10
    return {
        "model": "8N1-ten-bits-per-byte-v1",
        "evidence": "hypothesis",
        "assumed_record_bytes": bytes_per_record,
        "baud": baud,
        "scan_period_us": scan_period_us,
        "required_bytes_per_second": required,
        "physical_bytes_per_second": capacity,
        "utilization": required / capacity,
        "reserve_fraction": reserve_fraction,
        "fits_planning_budget": required <= capacity * (1 - reserve_fraction),
        "transport_verified": False,
        "limitations": (
            "Measure complete record sizes, control traffic, USB/UART stalls and "
            "all losses; scan timestamps must not be reconstructed from this model."
        ),
    }


def _condition(
    label: str,
    *,
    neighbour: str = "absent",
    rotation: int | None = None,
    pattern: str | None = None,
    phase: int = 0,
    seed: int = 1,
) -> dict:
    value = {
        "label": label,
        "neighbour": neighbour,
        "quarter_turns": rotation,
        "gap_mm": 1.0 if neighbour != "absent" else None,
        "seam_offset_mm": 0.0 if neighbour != "absent" else None,
        "ground_truth_source": "operator-or-fixture-required",
        "physical_truth_measured": False,
    }
    if pattern is not None:
        rgb = (0, 2, 0) if pattern == "uniform" else (0, 4, 0)
        frame = make_frame(pattern, rgb, phase=phase, seed=seed)
        value["frame"] = frame
        value["load"] = load_summary(frame)
    return value


def _order(conditions: list[dict], seed: int, block: int) -> list[dict]:
    # Hash-sort defines ordering independently of Python's PRNG implementation.
    return sorted(
        copy.deepcopy(conditions),
        key=lambda value: _digest({"seed": seed, "block": block, "condition": value}),
    )


def _trial(
    index: int,
    block: int,
    condition: dict,
    *,
    active: bool = False,
    receiver: str,
    neighbour: str | None,
) -> dict:
    coded = "code" in condition or condition["label"] == "emitter-disabled"
    duration = 3_200_000 if coded else MAX_ACTIVE_US if active else MAX_PASSIVE_US
    period = 10_000 if active else DEFAULT_SCAN_US
    return {
        "trial_id": f"trial-{index:03d}",
        "reseating_block": block,
        "receiver_board_id": receiver,
        "neighbour_board_id": neighbour if condition["neighbour"] != "absent" else None,
        "condition": condition,
        "duration_us": duration,
        "requested_scan_period_us": period,
        "nominal_scan_count": duration // period,
        "nominal_valid_scan_upper_bound": max(0, duration // period - WARMUP_SCANS),
        "warmup_scans_retained_invalid": WARMUP_SCANS,
        "operator_rearm_required": True,
        "remove_and_reseat_before_block": True,
        "minimum_operator_pause_after_us": 10_000_000 if active else 0,
        "actual_start_us": None,
        "actual_end_us": None,
        "capture_path": None,
        "execution_status": "blocked-active-runtime" if active else "awaiting-operator",
    }


def build_campaign(
    kind: str = "baseline",
    *,
    seed: int = 1,
    repeats: int = 3,
    board_ids: list[str] | None = None,
) -> dict:
    """Return a deterministic declaration, never a physical recording."""
    if kind not in KINDS:
        raise ValueError("unknown campaign kind")
    _integer(seed, "seed", 0, 0xFFFFFFFF)
    _integer(repeats, "repeats", 1, 20)
    board_ids = ["owner-board-a", "owner-board-b"] if board_ids is None else board_ids
    if (
        not isinstance(board_ids, list)
        or not 1 <= len(board_ids) <= 16
        or any(
            not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,48}", value)
            for value in board_ids
        )
        or len(set(board_ids)) != len(board_ids)
    ):
        raise ValueError("board_ids must contain unique nonempty named boards")
    if kind in {"stock-passive", "led-permutations", "coded-probe"} and len(board_ids) < 2:
        raise ValueError("this campaign requires two named physical units")
    active = kind in {"led-self", "led-permutations", "coded-probe"}
    conditions: list[dict]
    if kind == "baseline":
        conditions = [_condition("no-neighbour-baseline")]
    elif kind == "stock-passive":
        conditions = [_condition("unpowered-neighbour", neighbour="unpowered", rotation=0)]
        conditions.extend(
            _condition(f"powered-q{q}", neighbour="powered", rotation=q) for q in range(4)
        )
    elif kind in {"led-self", "led-permutations"}:
        conditions = [
            _condition("led-off-command", pattern="off"),
            _condition("uniform-equal-load", pattern="uniform"),
            _condition("checker-a-equal-load", pattern="checker", phase=0),
            _condition("checker-b-equal-load", pattern="checker", phase=1),
            _condition("random-half-equal-load", pattern="random_half", seed=seed),
        ]
        for condition in conditions:
            condition["emitter_board_id"] = board_ids[0] if kind == "led-self" else board_ids[1]
            if kind == "led-permutations":
                condition.update(
                    neighbour="powered", quarter_turns=0, gap_mm=1.0, seam_offset_mm=0.0
                )
    else:
        correct = code_descriptor("hadamard32", index=1, symbol_us=100_000)
        wrong = code_descriptor("hadamard32", index=2, symbol_us=100_000)
        conditions = []
        for label, code in (("correct-code", correct), ("wrong-code", wrong)):
            condition = _condition(label, neighbour="powered", rotation=0)
            condition["code"] = code
            condition["analysis_reference_code_id"] = correct["code_id"]
            condition["planned_symbols"] = [
                {
                    "planned_t_us": i * code["symbol_us"],
                    "duration_us": code["symbol_us"],
                    "modes": [2 * bit - 1],
                    "actual_t_us": None,
                    "uncertainty_us": None,
                    "clock_scope": "not-yet-aligned",
                }
                for i, bit in enumerate(code["symbols"])
            ]
            conditions.append(condition)
        conditions.append(_condition("emitter-disabled", neighbour="powered", rotation=0))
    trials = []
    neighbour = board_ids[1] if len(board_ids) > 1 else None
    for block in range(repeats):
        ordered = _order(conditions, seed, block)
        if kind != "baseline":
            ordered = [
                _condition("no-neighbour-before"),
                *ordered,
                _condition("no-neighbour-after"),
            ]
        for condition in ordered:
            active_trial = active and not condition["label"].startswith("no-neighbour")
            trials.append(
                _trial(
                    len(trials),
                    block,
                    condition,
                    active=active_trial,
                    receiver=board_ids[0],
                    neighbour=neighbour,
                )
            )
    blockers = [
        "ETP-002 named actual-board identity, package and per-pin ownership verification",
        "Explicit owner-authorized physical access and continuously present operator",
        "Recorded power, cable, ground topology, surface, ambient and nearby objects",
    ]
    if kind != "baseline":
        blockers.append("ETP-004 valid raw baseline with measured losses and repeatability")
    if active:
        blockers.extend(
            [
                "Active runtime is not enabled by the passive ARM command",
                "Independently tested shutdown/watchdog and owner abort path",
                "Actual output loading, waveform conformance and thermal/current observations",
                "Verified faster transport or bounded buffered capture; 1 Hz is inadequate",
            ]
        )
    if kind in {"led-self", "led-permutations"}:
        blockers.append("ETP-005 actual LED index mapping and polarity verification")
    if kind == "coded-probe":
        blockers.extend(
            [
                "ETP-008 actual GPIO33-40 memory-package, load and isolated-electrode checks",
                "Receiver-local execution timestamps with uncertainty, independent of RF arrival",
                "A positive coupling control before attributing a null result to stock geometry",
            ]
        )
    value = {
        "schema": SCHEMA,
        "schema_version": 1,
        "evidence": "hypothesis",
        "status": "planned-not-executed",
        "kind": kind,
        "seed": seed,
        "ordering": "sha256-sort-canonical-condition-v1",
        "board_ids": board_ids,
        "physical_execution_authorized": False,
        "physical_data_available": False,
        "hypotheses": {
            "baseline": ["H2"],
            "stock-passive": ["H1"],
            "led-self": ["H2"],
            "led-permutations": ["H3"],
            "coded-probe": ["H5"],
        }[kind],
        "prerequisites": blockers,
        "runtime_states": {
            "receiver_led": "not_initialized",
            "receiver_radio": "not_started",
            "observed_physical_led_state": "operator-record-required",
            "ambient_radio": "uncontrolled-unless-independently-measured",
        },
        "capture_plan_template": capture_plan_template(),
        "trials": trials,
        "baseline_serial_budget": serial_budget(),
        "analysis_predeclaration": {
            "initial_analysis": "raw validity, loss, per-channel level/noise/drift only",
            "labels_are_not_predictors": True,
            "grouping": ["physical_board_pair", "reseating_session"],
            "final_split": "freeze session and physical board-pair-disjoint split before tuning",
            "unknown_until_observable": True,
            "negative_controls": [
                "no neighbour before/after",
                "complete removal/reseating",
                "unpowered neighbour where relevant",
                "wrong code with fixed independent timing where relevant",
                "shuffled labels at whole-trial/session level, not individual samples",
                "radio-active versus quiet in a separately gated later campaign",
                "LED-off verified by operator, not inferred from uninitialized driver",
                "equal-total-brightness spatial permutations in a later gated campaign",
                "changed power/cable/surface and held-out board pairs",
            ],
            "limitations": (
                "Twenty-seven nominal valid samples at 1 Hz in a 30 s run support "
                "initial diagnostics only. Autocorrelation reduces effective sample "
                "count. No code recovery, spatial rank or pose accuracy is claimed."
            ),
            "no_go_rule": (
                "If retained raw controls do not separate after reseating and nuisance "
                "controls, keep the relevant hypothesis unresolved or report the "
                "quantified condition-specific negative result; return unknown pose."
            ),
        },
    }
    value["campaign_sha256"] = _digest(value)
    return value


def verify_campaign(campaign: dict) -> None:
    """Reject modified declarations without silently regenerating their IDs."""
    if (
        not isinstance(campaign, dict)
        or campaign.get("schema") != SCHEMA
        or type(campaign.get("schema_version")) is not int
        or campaign.get("schema_version") != 1
        or campaign.get("evidence") != "hypothesis"
        or campaign.get("physical_execution_authorized") is not False
        or campaign.get("physical_data_available") is not False
    ):
        raise ValueError("unsupported or misleading campaign declaration")
    body = {key: value for key, value in campaign.items() if key != "campaign_sha256"}
    if campaign.get("campaign_sha256") != _digest(body):
        raise ValueError("campaign content hash mismatch")
    if not isinstance(campaign.get("trials"), list) or not 1 <= len(campaign["trials"]) <= 140:
        raise ValueError("campaign trial count out of bounds")
    for trial in campaign["trials"]:
        limit = (
            MAX_ACTIVE_US
            if trial.get("execution_status") == "blocked-active-runtime"
            else MAX_PASSIVE_US
        )
        _integer(trial.get("duration_us"), "trial duration", 1, limit)
        if trial.get("actual_start_us") is not None or trial.get("capture_path") is not None:
            raise ValueError("planned declaration cannot masquerade as completed capture")


def fixture_design(*, board_width_mm: float = 25, board_height_mm: float = 25) -> dict:
    """Hypothetical removable electrodes; no claim about received-board geometry."""
    for value in (board_width_mm, board_height_mm):
        if type(value) not in (int, float) or not 20 <= value <= 30:
            raise ValueError("measure board dimensions; supported range is 20..30 mm")
    width, height = float(board_width_mm), float(board_height_mm)
    cx, cy = width / 2 + 2, height / 2 + 2
    value = {
        "schema": "esptelepathy.fixture-design",
        "schema_version": 1,
        "evidence": "hypothesis",
        "design_id": "removable-four-strip-carrier-v1",
        "physical_gate_passed": False,
        "fabricated": False,
        "board_dimensions_mm": [width, height],
        "dimension_authority": "operator-input-or-unverified-reference",
        "carrier_material": "nonconductive, dry, measured, no conductive coating",
        "carrier_dimensions_mm": [width + 10, height + 10],
        "coordinate_origin": "board centre; x right, y down; board viewed from LED face",
        "electrode_material": "removable copper foil, electrically insulated from board",
        "electrodes": [
            {"name": "west", "gpio": 1, "centre_mm": [-cx, 0], "size_mm": [1.5, 18]},
            {"name": "east", "gpio": 2, "centre_mm": [cx, 0], "size_mm": [1.5, 18]},
            {"name": "north", "gpio": 4, "centre_mm": [0, -cy], "size_mm": [18, 1.5]},
            {"name": "south", "gpio": 5, "centre_mm": [0, cy], "size_mm": [18, 1.5]},
        ],
        "lead_length_mm_target": 50,
        "lead_length_mm_tolerance": 2,
        "foil_to_board_edge_clearance_mm": 1.25,
        "minimum_board_edge_gap_with_two_abutting_carriers_mm": 10,
        "conditions": [
            "Stock-board baseline and controlled negative result must be retained first",
            "Actual dimensions, pin ownership and per-electrode insulation verified",
            "No GPIO3 strap use, no GPIO8-14 repurposing, no driven-output connections",
            "No operator construction or excitation is authorized by this drawing",
            "Record lead routes, foil and adhesive thickness, resistance and photographs",
            "Ten-millimetre carrier gap is an augmentation condition, not a stock seam",
        ],
    }
    value["design_sha256"] = _digest(value)
    return value


def fixture_svg(design: dict) -> str:
    """Dimensioned SVG study drawing, not a verified fabrication file."""
    width, height = design["board_dimensions_mm"]
    carrier_w, carrier_h = design["carrier_dimensions_mm"]
    shapes = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="72mm" '
        'viewBox="-35 -30 100 72">',
        '<rect x="-35" y="-30" width="100" height="72" fill="white"/>',
        '<g fill="none" stroke-width="0.25">',
        f'<rect x="{-carrier_w / 2}" y="{-carrier_h / 2}" width="{carrier_w}" '
        f'height="{carrier_h}" stroke="#777"/>',
        f'<rect x="{-width / 2}" y="{-height / 2}" width="{width}" '
        f'height="{height}" stroke="#142c46"/>',
    ]
    for electrode in design["electrodes"]:
        x, y = electrode["centre_mm"]
        w, h = electrode["size_mm"]
        shapes.append(
            f'<rect x="{x - w / 2}" y="{y - h / 2}" width="{w}" height="{h}" '
            'fill="#c88948" stroke="#71421a"/>'
        )
    shapes.extend(
        [
            '<path d="M -10 23 H 10 M -10 22 V 24 M 10 22 V 24" stroke="#111"/>',
            '</g><g font-family="sans-serif" font-size="2.4" fill="#142c46">',
            '<text x="-25" y="-24">HYPOTHESIS / NOT FABRICATED</text>',
            f'<text x="23" y="-14">Board {width:g} x {height:g} mm</text>',
            '<text x="23" y="-9">Foil: 18 x 1.5 mm</text>',
            '<text x="23" y="-4">Clearance: 1.25 mm</text>',
            '<text x="23" y="1">Leads: 50 +/- 2 mm</text>',
            '<text x="23" y="6">W=GPIO1; E=GPIO2</text>',
            '<text x="23" y="11">N=GPIO4; S=GPIO5</text>',
            '<text x="-8" y="28">20 mm ruler</text>',
            '<text x="-25" y="34">Verify print scale and actual board; insulate every foil.</text>',
            '<text x="-25" y="39">Carrier sets a 10 mm minimum board gap for a paired fixture.</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(shapes) + "\n"


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    template = sub.add_parser("template", help="write incomplete passive operator form")
    template.add_argument("--output", type=Path, required=True)
    plan = sub.add_parser("plan", help="write a predeclared campaign without hardware access")
    plan.add_argument("--kind", choices=KINDS, default="baseline")
    plan.add_argument("--seed", type=int, default=1)
    plan.add_argument("--repeats", type=int, default=3)
    plan.add_argument("--board", action="append", dest="boards")
    plan.add_argument("--output", type=Path, required=True)
    fixture = sub.add_parser("fixture", help="write hypothetical removable electrode geometry")
    fixture.add_argument("--width-mm", type=float, default=25)
    fixture.add_argument("--height-mm", type=float, default=25)
    fixture.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "template":
        _write_json(args.output, capture_plan_template())
    elif args.command == "plan":
        value = build_campaign(
            args.kind, seed=args.seed, repeats=args.repeats, board_ids=args.boards
        )
        verify_campaign(value)
        _write_json(args.output, value)
    else:
        value = fixture_design(board_width_mm=args.width_mm, board_height_mm=args.height_mm)
        svg_path = args.output.with_suffix(".svg")
        if svg_path == args.output or svg_path.exists():
            raise ValueError("choose an unused JSON path with an unused sibling SVG path")
        _write_json(args.output, value)
        with svg_path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(fixture_svg(value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
