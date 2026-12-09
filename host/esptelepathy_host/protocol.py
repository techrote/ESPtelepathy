"""Bounded ESP-NOW protocol and local timing; received RF is never adjacency."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

MAGIC, VERSION = b"ETP1", 1
MAX_PEERS, MAX_PAYLOAD, MAX_PACKET, MAX_RETIRED_BOOTS = 8, 64, 112, 4
MAX_SESSION_US, MAX_PEER_AGE_US = 60_000_000, 5_000_000
CAP_RAW_TOUCH, CAP_LED_STIMULUS, CAP_GPIO_PROBE, CAP_IMU, CAP_POSE, CAP_RADIO_QUIET = 1, 2, 4, 8, 16, 32
HELLO, ANNOUNCE, ACK, OBSERVATION, STATUS = range(1, 6)
EVIDENCE = ("measured", "derived", "simulated", "hypothesis")
STATUS_NAMES = ("unknown", "accepted", "ambiguous", "rejected")
HEADER = struct.Struct("!4sBBBBQQIIQHH")
HELLO_BODY = struct.Struct("!BBBB16s")
ANNOUNCE_BODY = struct.Struct("!IQIIIQBBBBI")
ACK_BODY = struct.Struct("!IIB3xQI")
OBSERVATION_BODY = struct.Struct("!QhhBBHI32sI")
STATUS_BODY = struct.Struct("!II")
KINDS = {HELLO: HELLO_BODY, ANNOUNCE: ANNOUNCE_BODY, ACK: ACK_BODY,
         OBSERVATION: OBSERVATION_BODY, STATUS: STATUS_BODY}


def _integer(value: object, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _identity(value: object, name: str = "sender_id") -> int:
    return _integer(value, 1, (1 << 48) - 1, name)


def validate_payload(kind: int, payload: bytes) -> tuple:
    if kind not in KINDS or not isinstance(payload, bytes) or len(payload) != KINDS[kind].size:
        raise ValueError("unknown kind or incorrect payload length")
    values = KINDS[kind].unpack(payload)
    if kind == HELLO:
        schema, role, verification, reserved, label = values
        if schema != 1 or role > 3 or verification > 2 or reserved:
            raise ValueError("incompatible identity capability/schema declaration")
        name, separator, tail = label.partition(b"\0")
        if not separator or not name or any(tail) or any(c < 33 or c > 126 for c in name):
            raise ValueError("label needs bounded ASCII and canonical NUL padding")
    elif kind == ANNOUNCE:
        exp, epoch, duration, guard, uncertainty, emitter, slot, count, repeats, probe, _ = values
        _identity(emitter, "emitter")
        if not exp or not epoch or not 1 <= duration <= 2_000_000:
            raise ValueError("invalid experiment, epoch or duration")
        if not 1 <= guard <= 1_000_000 or uncertainty > guard:
            raise ValueError("clock uncertainty exceeds guard")
        if not 1 <= count <= MAX_PEERS or slot >= count or not 1 <= repeats <= 64 or probe > 2:
            raise ValueError("unsupported probe or slot plan")
        total = (duration + 2 * guard) * count * repeats
        if total > MAX_SESSION_US or epoch + total > (1 << 64) - 1:
            raise ValueError("unbounded or overflowing schedule")
    elif kind == ACK:
        exp, _, accepted, epoch, uncertainty = values
        if not exp or accepted > 1 or (accepted and (not epoch or uncertainty > 1_000_000)):
            raise ValueError("invalid acknowledgement")
        if payload[9:12] != b"\0\0\0":
            raise ValueError("nonzero reserved bytes")
    elif kind == OBSERVATION:
        target, dx, dy, q, status, confidence, ttl_ms, digest, uncertainty = values
        _identity(target, "target")
        if q > 3 or status > 3 or confidence > 32767 or not 1 <= ttl_ms <= 10_000:
            raise ValueError("invalid observation")
        if abs(dx) > 8192 or abs(dy) > 8192 or uncertainty > ttl_ms * 1000:
            raise ValueError("unsupported transform or timing uncertainty")
        if status != 1 and (dx or dy or q or confidence):
            raise ValueError("nonaccepted observation cannot carry a transform")
        if status == 1 and not any(digest):
            raise ValueError("accepted observation needs analysis provenance digest")
    return values


@dataclass(frozen=True, slots=True)
class Message:
    kind: int
    sender_id: int
    boot_id: int
    seq: int
    capabilities: int
    sender_t_us: int
    evidence: str
    payload: bytes


def encode_message(message: Message) -> bytes:
    """Canonical big-endian framing. CRC is corruption detection, not authentication."""
    _identity(message.sender_id)
    _integer(message.boot_id, 1, (1 << 64) - 1, "boot_id")
    _integer(message.seq, 0, 0xFFFFFFFF, "sequence")
    _integer(message.capabilities, 0, 63, "capabilities")
    _integer(message.sender_t_us, 0, (1 << 64) - 1, "sender_t_us")
    if message.evidence not in EVIDENCE:
        raise ValueError("unknown evidence")
    validate_payload(message.kind, message.payload)
    data = HEADER.pack(MAGIC, VERSION, message.kind, EVIDENCE.index(message.evidence), 0,
                       message.sender_id, message.boot_id, message.seq, message.capabilities,
                       message.sender_t_us, len(message.payload), 0) + message.payload
    return data + struct.pack("!I", zlib.crc32(data))


def decode_message(packet: bytes) -> Message:
    if not isinstance(packet, bytes) or not HEADER.size + 4 <= len(packet) <= MAX_PACKET:
        raise ValueError("packet length outside bound")
    magic, version, kind, evidence, flags, sender, boot, seq, caps, t_us, length, reserved = HEADER.unpack_from(packet)
    if magic != MAGIC or version != VERSION or flags or reserved or evidence >= len(EVIDENCE):
        raise ValueError("incompatible packet header")
    if length > MAX_PAYLOAD or length + HEADER.size + 4 != len(packet):
        raise ValueError("payload length mismatch")
    expected, = struct.unpack("!I", packet[-4:])
    if zlib.crc32(packet[:-4]) != expected:
        raise ValueError("checksum mismatch")
    result = Message(kind, sender, boot, seq, caps, t_us, EVIDENCE[evidence], packet[44:-4])
    if encode_message(result) != packet:
        raise ValueError("noncanonical packet")
    return result


def hello_payload(label: str, *, role: int = 0, verification: int = 0) -> bytes:
    encoded = label.encode("ascii")
    if not 1 <= len(encoded) <= 15:
        raise ValueError("label length must be 1..15")
    result = HELLO_BODY.pack(1, role, verification, 0, encoded.ljust(16, b"\0"))
    validate_payload(HELLO, result)
    return result


def sequence_delta(new: int, old: int) -> int:
    _integer(new, 0, 0xFFFFFFFF, "new sequence")
    _integer(old, 0, 0xFFFFFFFF, "old sequence")
    return (new - old) & 0xFFFFFFFF


@dataclass(slots=True)
class Peer:
    sender_id: int
    mac: bytes
    boot_id: int
    seq: int
    last_rx_us: int
    sender_t_us: int
    capabilities: int
    evidence: str
    label: str
    retired_boots: list[int] = field(default_factory=list)
    lost: int = 0
    duplicates: int = 0
    reordered: int = 0
    reboots: int = 0
    rssi: int | None = None


class PeerTable:
    """No eviction of retired sessions: at capacity an explicit operator reset is required."""

    def __init__(self, *, max_peers: int = MAX_PEERS, timeout_us: int = MAX_PEER_AGE_US):
        self.max_peers = _integer(max_peers, 1, MAX_PEERS, "max_peers")
        self.timeout_us = _integer(timeout_us, 1, MAX_PEER_AGE_US, "timeout_us")
        self.peers: dict[int, Peer] = {}
        self.now_us = 0
        self.rejected = 0

    def _reject(self, reason: str) -> dict:
        self.rejected += 1
        return {"status": "rejected", "reason": reason, "message": None, "loss": 0}

    def ingest(self, packet: bytes, *, mac: bytes, now_us: int, rssi: int | None = None) -> dict:
        _integer(now_us, self.now_us, (1 << 64) - 1, "receiver timestamp")
        self.now_us = now_us
        if not isinstance(mac, bytes) or len(mac) != 6 or not any(mac) or mac[0] & 1:
            return self._reject("invalid_source_mac")
        if rssi is not None:
            _integer(rssi, -127, 0, "RSSI")
        try:
            m = decode_message(packet)
        except ValueError as exc:
            return self._reject(f"malformed:{exc}")
        if m.sender_id != int.from_bytes(mac, "big"):
            return self._reject("identity_mac_mismatch")
        p = self.peers.get(m.sender_id)
        label = validate_payload(HELLO, m.payload)[4].split(b"\0")[0].decode("ascii") if m.kind == HELLO else ""
        if p is None:
            if m.kind != HELLO:
                return self._reject("hello_required")
            if len(self.peers) >= self.max_peers:
                return self._reject("peer_capacity")
            self.peers[m.sender_id] = Peer(m.sender_id, mac, m.boot_id, m.seq, now_us,
                                          m.sender_t_us, m.capabilities, m.evidence, label, rssi=rssi)
            return {"status": "accepted", "reason": "new_peer", "message": m, "loss": 0}
        if p.evidence != m.evidence:
            return self._reject("evidence_changed")
        if p.capabilities != m.capabilities and p.boot_id == m.boot_id:
            return self._reject("capabilities_changed_within_boot")
        loss, reason = 0, "in_sequence"
        if m.boot_id != p.boot_id:
            if m.boot_id in p.retired_boots:
                return self._reject("retired_boot_replay")
            if m.kind != HELLO:
                return self._reject("new_boot_requires_hello")
            if len(p.retired_boots) >= MAX_RETIRED_BOOTS:
                return self._reject("boot_history_full_operator_reset_required")
            p.retired_boots.append(p.boot_id)
            p.boot_id = m.boot_id
            p.reboots += 1
            p.label = label
            reason = "reboot"
        else:
            delta = sequence_delta(m.seq, p.seq)
            if delta == 0:
                p.duplicates += 1
                return self._reject("duplicate")
            if delta >= 0x80000000:
                p.reordered += 1
                return self._reject("out_of_order")
            if m.sender_t_us < p.sender_t_us:
                return self._reject("sender_clock_regressed")
            loss = delta - 1
            p.lost += loss
        p.seq, p.sender_t_us, p.last_rx_us = m.seq, m.sender_t_us, now_us
        p.capabilities, p.rssi = m.capabilities, rssi
        return {"status": "accepted", "reason": reason, "message": m, "loss": loss}

    def snapshot(self, now_us: int) -> list[dict]:
        _integer(now_us, self.now_us, (1 << 64) - 1, "now_us")
        return [
            {"sender_id": f"{p.sender_id:012x}", "label": p.label, "boot_id": p.boot_id,
             "age_us": now_us - p.last_rx_us,
             "state": "stale" if now_us - p.last_rx_us >= self.timeout_us else "reachable",
             "capabilities": p.capabilities, "evidence": p.evidence, "rssi": p.rssi,
             "lost": p.lost, "duplicates": p.duplicates, "reordered": p.reordered,
             "reboots": p.reboots, "physical_adjacency": "unknown"}
            for p in sorted(self.peers.values(), key=lambda value: value.sender_id)]


@dataclass(frozen=True, slots=True)
class ClockMap:
    """Separately established mapping: local = coordinator + offset. Not RX phase lock."""
    offset_us: int
    uncertainty_us: int
    valid_until_us: int

    def local(self, epoch_us: int, *, now_us: int, guard_us: int) -> int:
        _integer(epoch_us, 1, (1 << 64) - 1, "coordinator epoch")
        _integer(now_us, 0, (1 << 64) - 1, "receiver timestamp")
        _integer(guard_us, 1, 1_000_000, "guard duration")
        _integer(self.offset_us, -(1 << 63), (1 << 63) - 1, "clock offset")
        _integer(self.uncertainty_us, 0, 1_000_000, "clock uncertainty")
        _integer(self.valid_until_us, 0, (1 << 64) - 1, "clock map expiry")
        if now_us >= self.valid_until_us or self.uncertainty_us > guard_us:
            raise ValueError("clock map expired or uncertainty exceeds guard")
        result = epoch_us + self.offset_us
        if result - guard_us <= now_us or result >= self.valid_until_us:
            raise ValueError("epoch not safely future or mapping expires")
        return _integer(result, 1, (1 << 64) - 1, "mapped epoch")


@dataclass(frozen=True, slots=True)
class SlotPlan:
    experiment_id: int
    epoch_us: int
    duration_us: int = 20_000
    guard_us: int = 5_000
    peers: tuple[int, ...] = ()
    repeats: int = 1
    uncertainty_us: int = 0
    radio_quiet: bool = True

    @property
    def stride_us(self) -> int:
        return self.duration_us + 2 * self.guard_us

    @property
    def total_us(self) -> int:
        return self.stride_us * len(self.peers) * self.repeats

    def validate(self) -> None:
        _integer(self.experiment_id, 1, 0xFFFFFFFF, "experiment_id")
        _integer(self.epoch_us, 1, (1 << 64) - 1, "epoch_us")
        _integer(self.duration_us, 1, 2_000_000, "duration_us")
        _integer(self.guard_us, 1, 1_000_000, "guard_us")
        _integer(self.repeats, 1, 64, "repeats")
        _integer(self.uncertainty_us, 0, self.guard_us, "uncertainty_us")
        if type(self.radio_quiet) is not bool:
            raise ValueError("radio_quiet must be boolean")
        if not 1 <= len(self.peers) <= MAX_PEERS or len(set(self.peers)) != len(self.peers):
            raise ValueError("peer slots must be unique and bounded")
        for peer in self.peers:
            _identity(peer)
        if tuple(sorted(self.peers)) != self.peers:
            raise ValueError("slots must use sorted identities")
        if self.total_us > MAX_SESSION_US or self.epoch_us < self.guard_us:
            raise ValueError("schedule duration exceeds bound")
        if self.epoch_us + self.total_us > (1 << 64) - 1:
            raise ValueError("schedule timestamp overflow")


class QuietScheduler:
    """Local timer schedule. Quiet requires confirmed physical radio shutdown."""

    def __init__(self, plan: SlotPlan):
        plan.validate()
        self.plan = plan
        self.acknowledged: set[int] = set()
        self.armed = False
        self.aborted = False
        self.last_now = 0
        self.next_expiry = 0
        self.accounted_slots: set[int] = set()

    def acknowledge(self, peer: int, *, experiment_id: int, now_us: int) -> bool:
        _identity(peer)
        _integer(experiment_id, 1, 0xFFFFFFFF, "experiment_id")
        _integer(now_us, 0, (1 << 64) - 1, "ack timestamp")
        if self.armed or self.aborted or peer not in self.plan.peers or experiment_id != self.plan.experiment_id:
            return False
        if now_us >= self.plan.epoch_us - self.plan.guard_us:
            return False
        self.acknowledged.add(peer)
        return True

    def arm(self, now_us: int) -> None:
        _integer(now_us, 0, (1 << 64) - 1, "arm timestamp")
        if self.aborted or self.armed or self.acknowledged != set(self.plan.peers):
            raise ValueError("all peer acknowledgements required")
        if now_us >= self.plan.epoch_us - self.plan.guard_us:
            raise ValueError("arm deadline missed")
        self.armed, self.last_now = True, now_us

    def abort(self) -> None:
        self.aborted, self.armed = True, False

    def state(self, now_us: int, *, radio_off_confirmed: bool = False) -> dict:
        _integer(now_us, self.last_now, (1 << 64) - 1, "now_us")
        if type(radio_off_confirmed) is not bool:
            raise ValueError("radio quiet confirmation must be explicit boolean")
        self.last_now = now_us
        p = self.plan
        base = {"experiment_id": p.experiment_id, "now_us": now_us,
                "clock_uncertainty_us": p.uncertainty_us, "missed_slots": 0,
                "scheduled_us": None, "lateness_us": None, "peer": None,
                "probe_allowed": False, "radio_state": "active", "tx_allowed": True}
        if self.aborted:
            return {**base, "phase": "aborted", "tx_allowed": False}
        if not self.armed:
            return {**base, "phase": "unarmed"}
        elapsed = now_us - (p.epoch_us - p.guard_us)
        if elapsed < 0:
            return {**base, "phase": "waiting"}
        count = len(p.peers) * p.repeats
        index = min(elapsed // p.stride_us, count)
        missing = 0
        while self.next_expiry < count:
            ended = p.epoch_us + self.next_expiry * p.stride_us + p.duration_us
            if now_us < ended:
                break
            if self.next_expiry not in self.accounted_slots:
                missing += 1
                self.accounted_slots.add(self.next_expiry)
            self.next_expiry += 1
        base["missed_slots"] = missing
        if index == count:
            return {**base, "phase": "finished"}
        slot_time = p.epoch_us + index * p.stride_us
        base.update(peer=p.peers[index % len(p.peers)], slot=index,
                    scheduled_us=slot_time, lateness_us=now_us - slot_time,
                    tx_allowed=not p.radio_quiet,
                    radio_state=("quiet_confirmed" if radio_off_confirmed else "quiet_unconfirmed")
                    if p.radio_quiet else "active")
        offset = now_us - slot_time
        if offset < 0:
            return {**base, "phase": "guard_before"}
        if offset >= p.duration_us:
            return {**base, "phase": "guard_after"}
        timely = offset <= p.uncertainty_us and index not in self.accounted_slots
        allowed = timely and (not p.radio_quiet or radio_off_confirmed)
        if index not in self.accounted_slots:
            self.accounted_slots.add(index)
            if not allowed:
                base["missed_slots"] += 1
        return {**base, "phase": "capture", "probe_allowed": allowed,
                "sample_valid": (not p.radio_quiet or radio_off_confirmed)}


def observation_from_message(message: Message, *, identities: dict[int, str],
                             local_observed_us: int, now_us: int, clock_scope: str) -> dict:
    """Bind wire identities through an explicit map and separately mapped time.

    Invoke only after PeerTable has admitted the packet/MAC/session. The map is
    operator/controller metadata, not RF proof of physical identity or adjacency.
    """
    encode_message(message)  # Refuse invalid headers/evidence on direct host API calls too.
    if message.kind != OBSERVATION:
        raise ValueError("not observation packet")
    target_id, dx, dy, q, status, confidence, ttl_ms, digest, uncertainty = validate_payload(message.kind, message.payload)
    if type(identities) is not dict or not 1 <= len(identities) <= MAX_PEERS + 1:
        raise ValueError("explicit bounded radio identity map required")
    labels = set()
    for identity, label in identities.items():
        _identity(identity, "mapped radio identity")
        if (identity >> 40) & 1:
            raise ValueError("mapped radio identity must be unicast")
        if (not isinstance(label, str) or not 1 <= len(label) <= 48
                or any(ord(c) < 33 or ord(c) > 126 for c in label) or label in labels):
            raise ValueError("board labels must be distinct bounded identifiers")
        labels.add(label)
    if message.sender_id == target_id:
        raise ValueError("self observation cannot establish a neighbour")
    if message.sender_id not in identities or target_id not in identities:
        raise ValueError("source and payload target must both resolve in identity map")
    if (not isinstance(clock_scope, str) or not 1 <= len(clock_scope) <= 128
            or any(ord(c) < 33 or ord(c) > 126 for c in clock_scope)):
        raise ValueError("explicit bounded clock scope required")
    _integer(now_us, 0, (1 << 64) - 1, "receiver timestamp")
    _integer(local_observed_us, 0, now_us, "mapped observation timestamp")
    name = STATUS_NAMES[status]
    if now_us - local_observed_us + uncertainty >= ttl_ms * 1000:
        name = "unknown"
    accepted = name == "accepted"
    return {"source": identities[message.sender_id], "target": identities[target_id],
            "status": name, "evidence": message.evidence,
            "confidence": confidence / 32767 if accepted else 0.0,
            "t_us": local_observed_us, "ttl_us": ttl_ms * 1000,
            "transform": {"dx": dx / 256, "dy": dy / 256, "quarter_turns": q} if accepted else None,
            "reason": "explicit_peer_observation" if accepted else "unknown_or_expired_peer_observation",
            "support": {"origin": "peer_observation", "clock_scope": clock_scope,
                        "source_hashes": [digest.hex()], "timing_uncertainty_us": uncertainty,
                        "radio_source_id": f"{message.sender_id:012x}",
                        "radio_target_id": f"{target_id:012x}",
                        "radio_boot_id": f"{message.boot_id:016x}",
                        "radio_sequence": message.seq, "sender_t_us": message.sender_t_us,
                        "identity_basis": "explicit_controller_map_not_authentication",
                        "authenticated": False}}
