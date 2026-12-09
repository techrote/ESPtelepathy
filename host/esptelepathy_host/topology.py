"""Conservative topology from explicit provenance-labelled relative transforms.

Coordinates are tile centers in pixel pitches; quarter-turns are clockwise
in screen coordinates. Contradictory connected components are quarantined in
full. Radio reachability never creates an edge. Scores are not probabilities.
"""
from __future__ import annotations

import json
import math
from collections import deque
from dataclasses import dataclass

MAX_NODES = 32
MAX_OBSERVATIONS = 128
MAX_TTL_US = 10_000_000
MAX_OBSERVATION_BYTES = 32_768
MAX_OBSERVATION_VALUES = 1024
EVIDENCE = {"measured", "derived", "simulated", "hypothesis"}
ORIGINS = {"inference", "peer_observation", "manual", "fixture"}
EPSILON = 1e-7


def _number(value: object, name: str, *, low: float, high: float) -> float:
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{name} must be finite in [{low}, {high}]")
    return float(value)


def _uint(value: object, name: str, maximum: int = (1 << 64) - 1) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{name} must be an unsigned integer")
    return value


def _node(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 48:
        raise ValueError("node identity must contain 1..48 characters")
    if any(ord(char) < 33 or ord(char) > 126 for char in value):
        raise ValueError("node identity must be printable ASCII without spaces")
    return value


def _clock_scope(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ValueError("clock scope must be an explicit bounded identifier")
    if any(ord(char) < 33 or ord(char) > 126 for char in value):
        raise ValueError("clock scope must be printable ASCII without spaces")
    return value


def _detached_json(value: object) -> object:
    """Bounded value snapshot; caller mutations cannot alter retained evidence."""
    remaining = [MAX_OBSERVATION_BYTES, MAX_OBSERVATION_VALUES]

    def visit(item, depth):
        remaining[1] -= 1
        if depth > 12 or remaining[1] < 0:
            raise ValueError("observation nesting or value count exceeds bound")
        if type(item) is str:
            if len(item) > remaining[0]:
                raise ValueError("observation text exceeds bound")
            remaining[0] -= len(item.encode("utf-8"))
            if remaining[0] < 0:
                raise ValueError("observation text exceeds bound")
            return item
        if item is None or type(item) is bool:
            return item
        if type(item) is int:
            if item.bit_length() > 64:
                raise ValueError("observation integer exceeds 64-bit bound")
            return item
        if type(item) is float:
            if not math.isfinite(item):
                raise ValueError("observation contains a nonfinite number")
            return item
        if type(item) is list:
            return [visit(child, depth + 1) for child in item]
        if type(item) is dict:
            copied = {}
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError("observation object keys must be strings")
                copied[visit(key, depth + 1)] = visit(child, depth + 1)
            return copied
        raise ValueError("observation must contain only JSON values")

    return visit(value, 0)


def rotate(x: float, y: float, q: int) -> tuple[float, float]:
    return ((x, y), (-y, x), (-x, -y), (y, -x))[q % 4]


@dataclass(frozen=True, slots=True)
class Transform:
    dx: float = 0.0
    dy: float = 0.0
    quarter_turns: int = 0

    @classmethod
    def parse(cls, value: object) -> Transform:
        if not isinstance(value, dict) or set(value) != {"dx", "dy", "quarter_turns"}:
            raise ValueError("transform must be exactly dx, dy, quarter_turns; mirrors unsupported")
        return cls(_number(value["dx"], "dx", low=-64, high=64),
                   _number(value["dy"], "dy", low=-64, high=64),
                   _uint(value["quarter_turns"], "quarter_turns", 3))

    def then(self, child: Transform) -> Transform:
        x, y = rotate(child.dx, child.dy, self.quarter_turns)
        return Transform(self.dx + x, self.dy + y, (self.quarter_turns + child.quarter_turns) % 4)

    def inverse(self) -> Transform:
        q = (-self.quarter_turns) % 4
        x, y = rotate(-self.dx, -self.dy, q)
        return Transform(x, y, q)

    def point(self, x: float, y: float) -> tuple[float, float]:
        x, y = rotate(x - 3.5, y - 3.5, self.quarter_turns)
        return x + self.dx + 3.5, y + self.dy + 3.5

    def equal(self, other: Transform) -> bool:
        return (self.quarter_turns == other.quarter_turns
                and abs(self.dx - other.dx) <= EPSILON and abs(self.dy - other.dy) <= EPSILON)

    def as_dict(self) -> dict:
        return {"dx": self.dx, "dy": self.dy, "quarter_turns": self.quarter_turns}


def facing_slot(transform: Transform) -> str:
    dx, dy = transform.dx, transform.dy
    if abs(abs(dx) - 8) <= EPSILON and abs(dy) < 8 - EPSILON:
        return "right" if dx > 0 else "left"
    if abs(abs(dy) - 8) <= EPSILON and abs(dx) < 8 - EPSILON:
        return "bottom" if dy > 0 else "top"
    raise ValueError("unsupported_geometry: edge contact and positive seam overlap required")


def _validate_observation(observation: object, now_us: int, confidence_min: float, clock_scope: str) -> dict:
    if not isinstance(observation, dict):
        raise ValueError("observation must be an object")
    observation = _detached_json(observation)
    required = {"source", "target", "status", "evidence", "confidence", "t_us", "ttl_us",
                "transform", "reason", "support"}
    if not required.issubset(observation):
        raise ValueError("incomplete observation contract")
    source, target = _node(observation["source"]), _node(observation["target"])
    if source == target:
        raise ValueError("self observation is not adjacency")
    status, evidence = observation["status"], observation["evidence"]
    if status not in {"accepted", "unknown", "ambiguous", "rejected"} or evidence not in EVIDENCE:
        raise ValueError("unsupported status or evidence")
    confidence = _number(observation["confidence"], "confidence", low=0, high=1)
    observed_us = _uint(observation["t_us"], "t_us")
    ttl_us = _uint(observation["ttl_us"], "ttl_us", MAX_TTL_US)
    if not ttl_us:
        raise ValueError("observation TTL must be positive")
    if not isinstance(observation["reason"], str) or len(observation["reason"]) > 512:
        raise ValueError("reason must be bounded text")
    support = observation["support"]
    if not isinstance(support, dict) or support.get("clock_scope") != clock_scope:
        raise ValueError("observation clock scope is not mapped to this receiver/replay")
    origin = support.get("origin")
    if origin not in ORIGINS:
        raise ValueError("explicit inference/manual/fixture/peer origin required")
    if origin == "manual" and evidence != "hypothesis":
        raise ValueError("manually configured topology must remain hypothesis")
    if evidence == "hypothesis" and origin not in {"manual", "fixture"}:
        raise ValueError("unverified inference cannot become an accepted topology")
    if evidence == "measured" and origin != "fixture":
        raise ValueError("inferred geometry is derived, not a raw measurement")
    uncertainty = _uint(support.get("timing_uncertainty_us", 0), "timing uncertainty", MAX_TTL_US)
    copied = {**observation, "source": source, "target": target, "confidence": confidence,
              "support": dict(support), "age_us": now_us - observed_us, "input_status": status}
    if observed_us > now_us:
        copied.update(status="rejected", reason="future_observation")
    elif now_us - observed_us + uncertainty >= ttl_us:
        copied.update(status="rejected", reason="stale_observation")
    if status != "accepted":
        if observation["transform"] is not None:
            raise ValueError("nonaccepted observation must not contain a transform")
        return copied
    if origin != "manual":
        hashes = support.get("source_hashes")
        if not isinstance(hashes, list) or not 1 <= len(hashes) <= 32:
            raise ValueError("accepted observation needs bounded source hashes")
        if any(not isinstance(h, str) or len(h) != 64 or
               any(c not in "0123456789abcdef" for c in h) for h in hashes):
            raise ValueError("source hashes must be full lowercase SHA-256 digests")
    transform = Transform.parse(observation["transform"])
    copied["source_slot"] = facing_slot(transform)
    copied["target_slot"] = facing_slot(transform.inverse())
    copied["transform"] = transform.as_dict()
    if confidence < confidence_min:
        copied.update(status="rejected", reason="low_confidence")
    return copied


def solve_topology(observations: list[dict], *, now_us: int, nodes: tuple[str, ...] | list[str] = (),
                   confidence_min: float = 0.0, clock_scope: str = "replay") -> dict:
    """Explicit estimator acceptance is authoritative; score cutoff is optional policy."""
    _uint(now_us, "now_us")
    _number(confidence_min, "confidence_min", low=0, high=1)
    _clock_scope(clock_scope)
    if not isinstance(observations, (list, tuple)) or len(observations) > MAX_OBSERVATIONS:
        raise ValueError("observation capacity exceeded")
    if not isinstance(nodes, (list, tuple)) or len(nodes) > MAX_NODES:
        raise ValueError("node capacity exceeded")
    all_nodes = {_node(node) for node in nodes}
    latest: dict[tuple[str, str], dict] = {}
    rejected: list[dict] = []
    duplicate_conflicts: set[tuple[str, str]] = set()
    for index, raw in enumerate(observations):
        try:
            value = _validate_observation(raw, now_us, confidence_min, clock_scope)
        except (ValueError, TypeError) as exc:
            identities = {"source": None, "target": None}
            if isinstance(raw, dict):
                for key in identities:
                    try:
                        identities[key] = _node(raw.get(key))
                    except ValueError:
                        pass
            rejected.append({"input_index": index, "status": "rejected", "reason": str(exc),
                             **identities})
            continue
        all_nodes.update((value["source"], value["target"]))
        if len(all_nodes) > MAX_NODES:
            raise ValueError("node capacity exceeded")
        key = value["source"], value["target"]
        previous = latest.get(key)
        if previous is None or value["t_us"] > previous["t_us"]:
            if previous is not None:
                rejected.append({**previous, "status": "rejected", "reason": "superseded"})
            latest[key] = value
            duplicate_conflicts.discard(key)
        elif value["t_us"] < previous["t_us"]:
            rejected.append({**value, "status": "rejected", "reason": "superseded"})
        elif value != previous:
            duplicate_conflicts.add(key)
            rejected.append({**value, "status": "rejected", "reason": "same_time_conflict"})
        else:
            rejected.append({**value, "status": "rejected", "reason": "duplicate_observation"})
    candidates = []
    for key in sorted(latest):
        value = latest[key]
        if value["status"] != "accepted":
            rejected.append(value)
        else:
            candidates.append(value)
    adjacency: dict[str, list[tuple[str, Transform, int]]] = {node: [] for node in all_nodes}
    for index, edge in enumerate(candidates):
        source, target = edge["source"], edge["target"]
        transform = Transform.parse(edge["transform"])
        adjacency[source].append((target, transform, index))
        adjacency[target].append((source, transform.inverse(), index))
    accepted: list[dict] = []
    components: list[dict] = []
    frames: dict[str, dict] = {}
    remaining = set(all_nodes)
    while remaining:
        root = min(remaining)
        queue = deque([root])
        assigned = {root: Transform()}
        edge_indices: set[int] = set()
        faults: set[str] = set()
        while queue:
            node = queue.popleft()
            for neighbor, relative, edge_index in sorted(adjacency[node], key=lambda item: (item[0], item[2])):
                edge_indices.add(edge_index)
                predicted = assigned[node].then(relative)
                if neighbor in assigned:
                    if not assigned[neighbor].equal(predicted):
                        faults.add("inconsistent_cycle")
                else:
                    assigned[neighbor] = predicted
                    queue.append(neighbor)
        component_nodes = sorted(assigned)
        remaining.difference_update(component_nodes)
        edges = [candidates[index] for index in sorted(edge_indices)]
        evidence = sorted({edge["evidence"] for edge in edges})
        if len(evidence) > 1:
            faults.add("mixed_evidence_component")
        if any((edge["source"], edge["target"]) in duplicate_conflicts for edge in edges):
            faults.add("same_time_conflict")
        slots: dict[tuple[str, str], set[str]] = {}
        for edge in edges:
            slots.setdefault((edge["source"], edge["source_slot"]), set()).add(edge["target"])
            slots.setdefault((edge["target"], edge["target_slot"]), set()).add(edge["source"])
        if any(len(neighbors) > 1 for neighbors in slots.values()):
            faults.add("multiple_neighbors_in_slot")
        for first, node in enumerate(component_nodes):
            for other in component_nodes[first + 1:]:
                a, b = assigned[node], assigned[other]
                if abs(a.dx - b.dx) < 8 - EPSILON and abs(a.dy - b.dy) < 8 - EPSILON:
                    faults.add("overlapping_tiles")
        component_id = f"component-{len(components)}"
        confidence = min((edge["confidence"] for edge in edges), default=0.0)
        state = "quarantined" if faults else "connected" if edges else "isolated"
        components.append({"id": component_id, "root": root, "nodes": component_nodes,
                           "status": state, "reasons": sorted(faults), "evidence": evidence,
                           "confidence": confidence if not faults else 0.0})
        for node in component_nodes:
            frames[node] = {"component": component_id, "status": state,
                            "transform": assigned[node].as_dict() if not faults else None,
                            "evidence": evidence, "confidence": confidence if not faults else 0.0}
        if faults:
            rejected.extend({**edge, "status": "rejected",
                             "reason": "component_quarantined:" + ",".join(sorted(faults))} for edge in edges)
        else:
            accepted.extend(edges)
    accepted.sort(key=lambda edge: (edge["source"], edge["target"]))
    rejected.sort(key=lambda edge: (str(edge.get("source", "")), str(edge.get("target", "")), edge["reason"]))
    return {"schema": "esptelepathy.topology", "schema_version": 1, "t_us": now_us,
            "clock_scope": clock_scope, "confidence_semantics": "diagnostic_score_not_probability",
            "physical_adjacency_claim": False, "physical_validation": "external_measurement_gates_required",
            "evidence": sorted({edge["evidence"] for edge in accepted}),
            "nodes": sorted(all_nodes), "frames": frames, "components": components,
            "accepted": accepted, "rejected": rejected,
            "counts": {"nodes": len(all_nodes), "accepted": len(accepted), "rejected": len(rejected),
                       "quarantined_components": sum(c["status"] == "quarantined" for c in components)}}


class TopologyTracker:
    def __init__(self, *, nodes: tuple[str, ...] = (), clock_scope: str = "replay"):
        if not isinstance(nodes, (tuple, list)) or len(nodes) > MAX_NODES:
            raise ValueError("node capacity exceeded")
        self.nodes = tuple(_node(node) for node in nodes)
        self.clock_scope = _clock_scope(clock_scope)
        self.observations: dict[tuple[str, str], dict] = {}
        self.history: deque[dict] = deque(maxlen=MAX_OBSERVATIONS)
        self.now_us = 0

    def update(self, observation: dict, *, now_us: int) -> bool:
        _uint(now_us, "now_us")
        if now_us < self.now_us:
            raise ValueError("topology replay clock regressed")
        retained = _detached_json(observation)
        value = _validate_observation(retained, now_us, 0.0, self.clock_scope)
        key = value["source"], value["target"]
        if value["t_us"] > now_us:
            self.now_us = now_us
            self.history.append({"t_us": now_us, "source": key[0], "target": key[1],
                                 "event": "rejected_future_observation"})
            return False
        if key not in self.observations and len(self.observations) >= MAX_OBSERVATIONS:
            raise ValueError("observation capacity exceeded")
        previous = self.observations.get(key)
        self.now_us = now_us
        if previous and previous["t_us"] >= value["t_us"]:
            if previous["t_us"] == value["t_us"] and previous != retained:
                revoked = retained
                revoked.update(status="ambiguous", confidence=0.0, transform=None, reason="same_time_conflict")
                self.observations[key] = revoked
            self.history.append({"t_us": now_us, "source": key[0], "target": key[1],
                                 "event": "old_or_duplicate_observation"})
            return False
        self.observations[key] = retained
        self.history.append({"t_us": now_us, "source": key[0], "target": key[1],
                             "event": observation["status"], "reason": observation["reason"]})
        return True

    def snapshot(self, now_us: int) -> dict:
        _uint(now_us, "now_us")
        if now_us < self.now_us:
            raise ValueError("topology replay clock regressed")
        self.now_us = now_us
        result = solve_topology(list(self.observations.values()), now_us=now_us,
                                nodes=self.nodes, clock_scope=self.clock_scope)
        result["history"] = [dict(event) for event in self.history]
        return result


def graphviz(topology: dict) -> str:
    lines = ["graph surface {", "  graph [overlap=false];", "  node [shape=box];"]
    for node in topology["nodes"]:
        state = topology["frames"][node]["status"]
        lines.append(f"  {json.dumps(node)} [label={json.dumps(node + ' / ' + state)}];")
    for edge in topology["accepted"]:
        label = f"{edge['evidence']} {edge['confidence']:.2f} q{edge['transform']['quarter_turns']}"
        lines.append(f"  {json.dumps(edge['source'])} -- {json.dumps(edge['target'])} "
                     f"[label={json.dumps(label)}];")
    return "\n".join(lines + ["}"]) + "\n"
