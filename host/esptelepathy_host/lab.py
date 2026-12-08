"""Interactive, local-only synthetic surface laboratory and deterministic replay.

Run from repository root: python -m host.esptelepathy_host.lab
No endpoint connects to a board, flashes firmware, or operates physical hardware.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .effects import render_surface
from .inference import demo_pipeline
from .protocol import Message, PeerTable, encode_message, hello_payload
from .topology import rotate, solve_topology

ASSETS = Path(__file__).with_name("lab_assets")
MAX_REQUEST_BYTES = 12 * 1024 * 1024
LAB_VERSION = "surfaces-lab-1"


def _node(name, x, y, q=0):
    return {"id": name, "x": x, "y": y, "quarter_turns": q}


def scenario_config(name="pair"):
    scenarios = {
        "pair": ([_node("sim-a", 0, 0), _node("sim-b", -8, 0)], [("sim-a", "sim-b")]),
        "ribbon": (
            [_node("sim-a", 0, 0), _node("sim-b", -8, 0), _node("sim-c", -16, 0)],
            [("sim-a", "sim-b"), ("sim-b", "sim-c")],
        ),
        "corner": (
            [_node("sim-a", 0, 0), _node("sim-b", -8, 0, 1), _node("sim-c", -8, -8, 1)],
            [("sim-a", "sim-b"), ("sim-b", "sim-c")],
        ),
        "loop": (
            [
                _node("sim-a", 0, 0),
                _node("sim-b", -8, 0, 1),
                _node("sim-c", -8, -8, 2),
                _node("sim-d", 0, -8, 3),
            ],
            [("sim-a", "sim-b"), ("sim-b", "sim-c"), ("sim-c", "sim-d"), ("sim-d", "sim-a")],
        ),
        "offset": (
            [_node("sim-a", 0, 0), _node("sim-b", -8, 2), _node("sim-c", -16, 0)],
            [("sim-a", "sim-b"), ("sim-b", "sim-c")],
        ),
        "separated": (
            [_node("sim-a", 0, 0), _node("sim-b", -8, 0), _node("sim-c", -21, 0)],
            [("sim-a", "sim-b"), ("sim-b", "sim-c")],
        ),
    }
    fault = name == "contradiction"
    lookup = "loop" if fault else name
    if lookup not in scenarios:
        raise ValueError("unknown laboratory scenario")
    nodes, pairs = scenarios[lookup]
    return {
        "scenario": name,
        "nodes": nodes,
        "pairs": [list(pair) for pair in pairs],
        "seed": 99371,
        "noise": 4.0,
        "coupling": 120.0,
        "ambiguous": False,
        "missing_channels": [],
        "missing_nodes": [],
        "age_us": 0,
        "fault": "cycle_turn" if fault else "none",
    }


SCENARIO_NAMES = ("pair", "ribbon", "corner", "loop", "offset", "separated", "contradiction")


def _finite(value, low, high, label):
    if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} outside finite range {low}..{high}")
    return value


def validate_config(value):
    if not isinstance(value, dict):
        raise ValueError("laboratory configuration must be an object")
    config = scenario_config(value.get("scenario", "pair"))
    unknown = set(value) - set(config)
    if unknown:
        raise ValueError("unknown laboratory configuration fields")
    config.update(copy.deepcopy(value))
    for key, high in (("seed", 2**32 - 614), ("age_us", 1_500_000)):
        if type(config[key]) is not int or not 0 <= config[key] <= high:
            raise ValueError(f"{key} outside bound")
    _finite(config["noise"], 0, 100, "noise")
    _finite(config["coupling"], 0, 240, "coupling")
    if type(config["ambiguous"]) is not bool or config["fault"] not in ("none", "cycle_turn"):
        raise ValueError("invalid ambiguity/fault setting")
    if not isinstance(config["nodes"], list) or not 2 <= len(config["nodes"]) <= 8:
        raise ValueError("laboratory requires 2..8 nodes")
    ids = set()
    for node in config["nodes"]:
        if not isinstance(node, dict) or set(node) != {"id", "x", "y", "quarter_turns"}:
            raise ValueError("node must provide id, x, y, quarter_turns")
        name = node["id"]
        if not isinstance(name, str) or not name.startswith("sim-") or not 5 <= len(name) <= 24:
            raise ValueError("synthetic board IDs must start sim- and be bounded")
        if (
            any(not (char.isascii() and (char.isalnum() or char in "-_")) for char in name)
            or name in ids
        ):
            raise ValueError("invalid or duplicate board identity")
        ids.add(name)
        _finite(node["x"], -64, 64, "node x")
        _finite(node["y"], -64, 64, "node y")
        if type(node["quarter_turns"]) is not int or not 0 <= node["quarter_turns"] <= 3:
            raise ValueError("node quarter-turns must be 0..3")
    pairs = config["pairs"]
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 8:
        raise ValueError("laboratory requires 1..8 directed receiver/emitter pairs")
    seen = set()
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or any(p not in ids for p in pair):
            raise ValueError("pair references unknown node")
        if pair[0] == pair[1] or tuple(pair) in seen:
            raise ValueError("self or repeated directed pair")
        seen.add(tuple(pair))
    channels = config["missing_channels"]
    if not isinstance(channels, list) or len(channels) > 7 or len(set(channels)) != len(channels):
        raise ValueError("missing channels must be unique")
    if any(type(ch) is not int or not 1 <= ch <= 7 for ch in channels):
        raise ValueError("only stock-accessible channels 1..7")
    missing = config["missing_nodes"]
    if (
        not isinstance(missing, list)
        or len(missing) > 8
        or any(node not in ids for node in missing)
    ):
        raise ValueError("invalid missing peer list")
    return config


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def evaluate_lab(config):
    """Actual synthetic raw acquisition/analysis/estimator for every directed pair.

    Arrangement is independently configured simulator truth. It determines
    synthetic field generation only; inference receives raw features without
    this geometry. The left receiver edge model is the only admitted model here.
    """
    config = validate_config(config)
    nodes = {node["id"]: node for node in config["nodes"]}
    runs, observations, events = [], [], []
    for index, (source, target) in enumerate(config["pairs"]):
        a, b = nodes[source], nodes[target]
        dx, dy = rotate(b["x"] - a["x"], b["y"] - a["y"], -a["quarter_turns"])
        q = (b["quarter_turns"] - a["quarter_turns"]) % 4
        present = (
            abs(dx + 8) < 0.001
            and abs(dy) < 8
            and source not in config["missing_nodes"]
            and target not in config["missing_nodes"]
        )
        # Out-of-range arrangements become a no-neighbour control, never a
        # fabricated supported right/top/bottom edge response.
        offset = max(-7.5, min(7.5, dy)) if present else 0.0
        run = demo_pipeline(
            seed=(config["seed"] + index * 1009) % (2**32 - 614),
            quarter_turns=q,
            offset=offset,
            noise=config["noise"],
            coupling=config["coupling"],
            present=present,
            ambiguous=config["ambiguous"],
            source=source,
            target=target,
            missing_channels=tuple(config["missing_channels"]),
            include_psd=False,
        )
        observation = copy.deepcopy(run["observation"])
        run["laboratory_fixture"] = {
            "dx": dx,
            "dy": dy,
            "quarter_turns": q,
            "supported_left_edge_contact": present,
            "truth_source": "operator_configured_simulator_geometry",
        }
        runs.append(run)
        observations.append(observation)
        events.append(
            {
                "pair": [source, target],
                "event": observation["status"],
                "reason": observation["reason"],
                "evidence": "simulated",
            }
        )
    if config["fault"] == "cycle_turn":
        # This particular test isolates graph fault handling. It is explicitly a
        # simulated observation fixture, separate from each preserved estimator
        # output, and never advertised as the estimator's inferred result.
        observations = []
        for index, ((source, target), run) in enumerate(zip(config["pairs"], runs, strict=True)):
            fixture = run["laboratory_fixture"]
            transform = {
                "dx": fixture["dx"],
                "dy": fixture["dy"],
                "quarter_turns": (fixture["quarter_turns"] + (index == len(runs) - 1)) % 4,
            }
            observations.append(
                {
                    "source": source,
                    "target": target,
                    "status": "accepted",
                    "evidence": "simulated",
                    "confidence": 1.0,
                    "t_us": run["observation"]["t_us"],
                    "ttl_us": 1_000_000,
                    "transform": transform,
                    "reason": "explicit_cycle_fault_fixture",
                    "support": {
                        "origin": "fixture",
                        "clock_scope": "replay",
                        "source_hashes": [_digest({"fixture": fixture, "injected": transform})],
                        "fault_injected": True,
                        "physical_claim": False,
                    },
                }
            )
        events.append(
            {
                "event": "fault_injected",
                "reason": "Last relation quarter-turn changed; graph fixture only.",
                "evidence": "simulated",
            }
        )
    observed_us = max(observation["t_us"] for observation in observations)
    now_us = observed_us + config["age_us"]
    topology = solve_topology(observations, now_us=now_us, nodes=list(nodes))
    peers = PeerTable()
    wire = []
    for index, node in enumerate(config["nodes"]):
        mac = (0x020000000001 + index).to_bytes(6, "big")
        message = Message(
            1,
            int.from_bytes(mac, "big"),
            100 + index,
            0,
            1,
            observed_us,
            "simulated",
            hello_payload(node["id"][:15]),
        )
        packet = encode_message(message)
        peers.ingest(packet, mac=mac, now_us=observed_us, rssi=-45 - index * 5)
        wire.append(packet.hex())
    peer_states = peers.snapshot(now_us)
    for state, node in zip(peer_states, config["nodes"], strict=True):
        if node["id"] in config["missing_nodes"]:
            state.update(state="simulated_missing", physical_adjacency="unknown")
    payload = {
        "schema": "esptelepathy.lab",
        "schema_version": 1,
        "lab_version": LAB_VERSION,
        "evidence": "simulated",
        "physical_claim": False,
        "config": config,
        "admission_mode": "explicit_observation_fault_fixture"
        if config["fault"] != "none"
        else "synthetic_raw_signal_inference",
        "runs": runs,
        "observations": observations,
        "topology": topology,
        "peer_states": peer_states,
        "wire_packets": wire,
        "events": events,
        "initial_surface": render_surface(topology, tick=0),
        "limits": [
            "Synthetic field assumptions are not empirical calibration.",
            "Only the simulated left receiver edge model is available; other contacts return unknown.",
            "Fixture arrangement does not enter predictive features.",
            "Diagnostic scores are not physical pose probabilities.",
            "Independent components and quarantined tiles render local fallback frames.",
        ],
    }
    payload["sha256"] = _digest(payload)
    return payload


def replay_lab(payload):
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != "esptelepathy.lab"
        or payload.get("schema_version") != 1
    ):
        raise ValueError("unsupported lab replay")
    if (
        payload.get("lab_version") != LAB_VERSION
        or payload.get("evidence") != "simulated"
        or payload.get("physical_claim") is not False
    ):
        raise ValueError("incompatible lab version or evidence boundary")
    expected = payload.get("sha256")
    original = {
        key: value for key, value in payload.items() if key not in {"sha256", "replay_verified"}
    }
    if expected != _digest(original):
        raise ValueError("lab replay content hash mismatch")
    reproduced = evaluate_lab(payload["config"])
    if reproduced["sha256"] != expected:
        raise ValueError("replay does not reproduce captured synthetic signals/analysis/topology")
    reproduced["replay_verified"] = True
    return reproduced


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


class LabHandler(BaseHTTPRequestHandler):
    server_version = "ESPtelepathyLab/1"

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format, *args):
        print("lab:", format % args, file=sys.stderr)

    def _send(self, status, payload, mime="application/json; charset=utf-8"):
        content = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/scenarios":
            self._send(200, {"scenarios": {name: scenario_config(name) for name in SCENARIO_NAMES}})
            return
        if path == "/api/health":
            self._send(
                200, {"lab_version": LAB_VERSION, "evidence": "simulated", "physical_access": False}
            )
            return
        names = {
            "/": "index.html",
            "/index.html": "index.html",
            "/lab.js": "lab.js",
            "/lab.css": "lab.css",
        }
        if path not in names:
            self._send(404, {"error": "not found"})
            return
        asset = ASSETS / names[path]
        self._send(
            200,
            asset.read_bytes(),
            (mimetypes.guess_type(asset.name)[0] or "application/octet-stream") + "; charset=utf-8",
        )

    def do_POST(self):
        if self.path not in {"/api/analyze", "/api/replay"}:
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_REQUEST_BYTES:
                raise ValueError("request exceeds bounded laboratory input")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("application/json required")
            value = json.loads(
                self.rfile.read(length),
                object_pairs_hook=_unique,
                parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")),
            )
            result = evaluate_lab(value) if self.path == "/api/analyze" else replay_lab(value)
            self._send(200, result)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            self._send(400, {"error": str(exc), "evidence": "simulated"})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8781)
    parser.add_argument("--scenario", choices=SCENARIO_NAMES, default="pair")
    parser.add_argument(
        "--export",
        type=Path,
        help="write a deterministic complete simulated replay JSON; no overwrite",
    )
    parser.add_argument("--replay", type=Path, help="verify and rerun a saved synthetic replay")
    args = parser.parse_args(argv)
    if args.export:
        result = evaluate_lab(scenario_config(args.scenario))
        with args.export.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, sort_keys=True, separators=(",", ":"), allow_nan=False)
            stream.write("\n")
        print(
            json.dumps(
                {
                    "path": str(args.export),
                    "sha256": result["sha256"],
                    "evidence": "simulated",
                    "topology": result["topology"]["counts"],
                }
            )
        )
        return 0
    if args.replay:
        if args.replay.stat().st_size > MAX_REQUEST_BYTES:
            raise ValueError("replay exceeds input bound")
        result = replay_lab(
            json.loads(args.replay.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        )
        print(
            json.dumps(
                {
                    "verified": True,
                    "sha256": result["sha256"],
                    "evidence": "simulated",
                    "topology": result["topology"]["counts"],
                }
            )
        )
        return 0
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    server = HTTPServer(("127.0.0.1", args.port), LabHandler)
    server.timeout = 5
    print(f"ESPtelepathy synthetic Surface Lab: http://127.0.0.1:{args.port}", flush=True)
    print(
        "First analysis prepares frozen synthetic calibration. Ctrl+C stops the local server.",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
