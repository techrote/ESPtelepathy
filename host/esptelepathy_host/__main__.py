"""Versioned measurement and explicitly synthetic surface laboratory commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .identity import parse_identity_line
from .telemetry import CaptureState, iter_capture, validate_dataset


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="esptelepathy-host")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    identity = sub.add_parser("parse-identity", help="parse a firmware build identity")
    identity.add_argument("line", nargs="?", help="one line; defaults to stdin")
    for name, help_text in (
        ("validate-capture", "validate immutable raw NDJSON"),
        ("validate-dataset", "validate raw hashes, schedule and provenance"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("path", type=Path)
    for name in ("simulate", "demo"):
        command = sub.add_parser(
            name,
            help="write a synthetic raw dataset"
            if name == "simulate"
            else "run raw dataset -> analysis -> synthetic topology/effects",
        )
        command.add_argument("output", type=Path)
        command.add_argument("--seed", type=int, default=99371)
        command.add_argument(
            "--model",
            choices=(
                "spatial",
                "null",
                "total_load",
                "common_ground",
                "orientation_alias",
                "board_fingerprint",
            ),
            default="spatial",
        )
        command.add_argument("--quarter-turns", type=int, choices=range(4), default=0)
        command.add_argument("--offset", type=float, default=0)
        command.add_argument("--noise", type=float, default=4)
        command.add_argument("--coupling", type=float, default=120)
        command.add_argument("--samples", type=int, default=96)
        command.add_argument(
            "--missing-channel", type=int, choices=range(1, 8), action="append", default=[]
        )
        command.add_argument("--no-neighbour", action="store_true")
        command.add_argument("--radio-active", action="store_true")
        command.add_argument("--variable-total-brightness", action="store_true")
    replay = sub.add_parser("replay", help="verify and recompute a saved demo directory")
    replay.add_argument("path", type=Path)
    analysis = sub.add_parser(
        "analyse", help="analyse a validated capture; physical pose remains unknown"
    )
    analysis.add_argument("path", type=Path)
    analysis.add_argument("--output", type=Path)
    analysis.add_argument("--no-traces", action="store_true")
    analysis.add_argument("--no-psd", action="store_true")
    analysis.add_argument("--control-seed", type=int)
    analysis.add_argument("--permutations", type=int)
    profile = sub.add_parser(
        "board-profile", help="show reference capabilities and optional owner declaration"
    )
    profile.add_argument("--attestation", type=Path)
    profile.add_argument("--output", type=Path)
    template = sub.add_parser(
        "attestation-template", help="write an incomplete actual-board verification form"
    )
    template.add_argument("--board-id", default="owner-board-a")
    template.add_argument("--output", required=True, type=Path)
    export = sub.add_parser(
        "export-profile", help="validate an owner declaration and generate an opt-in build header"
    )
    export.add_argument("attestation", type=Path)
    export.add_argument("--output", required=True, type=Path)
    acquire = sub.add_parser(
        "acquire", help="one explicitly attended passive serial run; no flashing"
    )
    acquire.add_argument("--port", required=True)
    acquire.add_argument("--attestation", required=True, type=Path)
    acquire.add_argument("--plan", required=True, type=Path)
    acquire.add_argument("--output", required=True, type=Path)
    acquire.add_argument("--seconds", type=float, default=30)
    acquire.add_argument("--operator-present", action="store_true")
    volume = sub.add_parser(
        "response-volume", help="generate a labelled synthetic response dataset"
    )
    volume.add_argument("--output", required=True, type=Path)
    volume.add_argument("--seed", type=int, default=2903)
    volume.add_argument("--pairs", type=int, default=6)
    volume.add_argument(
        "--model",
        choices=("spatial", "orientation_alias", "null", "total_load", "common_ground"),
        default="spatial",
    )
    split = sub.add_parser("split", help="make reproducible session/pair/board-disjoint partitions")
    split.add_argument("path", type=Path)
    split.add_argument("--output", required=True, type=Path)
    split.add_argument("--seed", type=int, default=6133)
    split.add_argument(
        "--scope", action="append", choices=("session", "pair", "board", "environment")
    )
    sub.add_parser(
        "lab", help="interactive localhost lab; use lab --help for export/replay options"
    )
    sub.add_parser("campaign", help="physical campaign/fixture planner; use campaign --help")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv and argv[0] == "lab":
            from .lab import main as lab_main

            return lab_main(argv[1:])
        if argv and argv[0] == "campaign":
            from .campaign import main as campaign_main

            return campaign_main(argv[1:])
        args = build_parser().parse_args(argv)
        if args.command == "parse-identity":
            value = parse_identity_line(
                args.line if args.line is not None else sys.stdin.readline()
            ).as_dict()
        elif args.command == "validate-capture":
            state = CaptureState()
            for _ in iter_capture(args.path, state=state):
                pass
            value = state.summary()
        elif args.command == "validate-dataset":
            value = validate_dataset(args.path)
        elif args.command in {"simulate", "demo"}:
            from .pipeline import demonstrate, save_simulation
            from .simulation import SimulationConfig

            config = SimulationConfig(
                model=args.model,
                samples=args.samples,
                quarter_turns=args.quarter_turns,
                offset=args.offset,
                noise=args.noise,
                coupling=args.coupling,
                missing_channels=tuple(args.missing_channel),
                present=not args.no_neighbour,
                radio_active=args.radio_active,
                equal_total_brightness=not args.variable_total_brightness,
            )
            value = (save_simulation if args.command == "simulate" else demonstrate)(
                args.output, config=config, seed=args.seed
            )
        elif args.command == "analyse":
            from .pipeline import analyse_dataset, print_or_save

            print_or_save(
                analyse_dataset(
                    args.path,
                    include_traces=False if args.no_traces else None,
                    include_psd=False if args.no_psd else None,
                    control_seed=args.control_seed,
                    permutations=args.permutations,
                ),
                args.output,
            )
            return 0
        elif args.command == "replay":
            from .pipeline import replay_demonstration

            value = replay_demonstration(args.path)
        elif args.command in {"board-profile", "attestation-template", "export-profile"}:
            from .board import (
                attestation_c_header,
                attestation_template,
                capability_report,
                load_attestation,
            )
            from .pipeline import print_or_save

            if args.command == "board-profile":
                declaration = (
                    load_attestation(args.attestation, require_verified=False)
                    if args.attestation
                    else None
                )
                print_or_save(capability_report(declaration), args.output)
            elif args.command == "attestation-template":
                print_or_save(attestation_template(args.board_id), args.output)
            else:
                declaration = load_attestation(args.attestation)
                header = attestation_c_header(declaration)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(header)
                print(
                    json.dumps(
                        {
                            "path": str(args.output),
                            "board_id": declaration["board_id"],
                            "verification_sha256": declaration["verification_sha256"],
                            "hardware_operated": False,
                        }
                    )
                )
            return 0
        elif args.command == "acquire":
            from .acquisition import acquire_serial

            value = acquire_serial(
                port_name=args.port,
                attestation_path=args.attestation,
                plan_path=args.plan,
                output=args.output,
                seconds=args.seconds,
                operator_present=args.operator_present,
            )
            print(json.dumps(value, sort_keys=True, indent=2))
            return 0 if value["ok"] else 2
        elif args.command == "response-volume":
            from .inference import synthetic_response_volume
            from .pipeline import print_or_save

            print_or_save(
                synthetic_response_volume(seed=args.seed, pairs=args.pairs, model=args.model),
                args.output,
            )
            return 0
        elif args.command == "split":
            from .observability import canonical_hash
            from .pipeline import print_or_save, read_json_file
            from .response import assert_no_leakage, split_response_volume
            from .telemetry import require

            volume = read_json_file(args.path)
            require(
                volume.get("schema") == "esptelepathy.response_volume"
                and type(volume.get("schema_version")) is int
                and volume["schema_version"] == 1,
                "unsupported response volume",
            )
            require(
                canonical_hash(volume["samples"]) == volume["samples_sha256"],
                "response volume hash mismatch",
            )
            split = split_response_volume(
                volume["samples"],
                mode=tuple(args.scope or ("pair", "session", "board")),
                seed=args.seed,
            )
            assert_no_leakage(volume["samples"], split)
            print_or_save(split, args.output)
            return 0
        else:
            raise AssertionError(f"unhandled command: {args.command}")
        print(json.dumps(value, sort_keys=True, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"request rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
