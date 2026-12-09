"""Attended, bounded serial capture. Importing this module never opens hardware.

Original console bytes, invalid trials and abort reasons survive. The only
physical operation exposed is the explicitly armed passive firmware protocol.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .board import authorize_claims, load_attestation
from .dataset import create_dataset
from .pipeline import source_identity
from .telemetry import (
    MAX_LINE_BYTES,
    CaptureError,
    CaptureState,
    choice,
    hash_file,
    obj,
    require,
    safe_dataset_path,
    strict_json,
    text,
)

MAX_CAPTURE_BYTES = 8 * 1024 * 1024
CAPABILITY_PREFIX = b"ESPTELEPATHY_CAPABILITIES "
STATUS_PREFIX = b"ESPTELEPATHY_STATUS "
INFO_FIELDS = {
    "schema_version",
    "passive_capture_compiled",
    "operator_profile",
    "board_id",
    "hardware_id",
    "physical_board_id",
    "profile_id",
    "profile_sha256",
    "verification_sha256",
    "touch_gpio_mask",
    "post_frame_probe",
}


def validate_plan(plan: dict) -> dict:
    obj(
        plan,
        (
            "schema",
            "schema_version",
            "protocol",
            "operator",
            "environment",
            "fixture",
            "exclusions",
        ),
        "capture plan",
    )
    require(
        plan["schema"] == "esptelepathy.capture-plan"
        and type(plan["schema_version"]) is int
        and plan["schema_version"] == 1,
        "unsupported capture plan",
    )
    text(plan["operator"], "operator", 128)
    require(
        plan["operator"].strip() not in {"", "pending", "TODO"}, "operator must complete the plan"
    )
    protocol = obj(plan["protocol"], ("id", "version"), "protocol")
    require(
        protocol["id"] == "stock-passive-baseline-v1"
        and type(protocol["version"]) is int
        and protocol["version"] == 1,
        "acquire only executes the admitted passive baseline protocol",
    )
    environment = obj(
        plan["environment"], ("power", "surface", "ambient", "nearby_objects"), "environment"
    )
    for key in ("power", "surface", "ambient", "nearby_objects"):
        text(environment[key], key, 1024)
        require(
            environment[key].strip() not in {"", "pending", "TODO"}, f"complete environment.{key}"
        )
    fixture = obj(
        plan["fixture"], ("id", "neighbour_present", "observed_led_state", "placement"), "fixture"
    )
    text(fixture["id"], "fixture ID")
    text(fixture["placement"], "fixture placement", 1024)
    require(type(fixture["neighbour_present"]) is bool, "fixture neighbour truth must be explicit")
    choice(
        fixture["observed_led_state"],
        {"operator-observed-off", "on", "unknown"},
        "observed LED state",
    )
    require(isinstance(plan["exclusions"], list), "exclusions must be a list")
    return plan


class CaptureRecorder:
    """Bounded byte framing and immutable capture selection, also host-testable."""

    def __init__(
        self,
        directory: Path,
        *,
        evidence: str | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
        attestation: dict | None = None,
    ):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.console_path = self.directory / "console.bin"
        self.raw_path = self.directory / "telemetry.ndjson"
        self.console = self.console_path.open("xb")
        self.raw = self.raw_path.open("xb")
        self.state = CaptureState()
        self.pending = bytearray()
        self.received_bytes = 0
        self.saved_bytes = 0
        self.capabilities = None
        self.statuses = []
        self.end_reason = None
        self.expected_evidence = evidence
        self.run_id = run_id
        self.session_id = session_id
        self.attestation = attestation
        self.closed = False
        self.invalid_capture = False

    def consume(self, chunk: bytes) -> None:
        try:
            self._consume(chunk)
        except (CaptureError, UnicodeDecodeError, OSError) as exc:
            # Framing, disk and byte-budget failures invalidate the entire trial,
            # including an otherwise valid NDJSON prefix. Console bytes survive.
            self.invalid_capture = True
            raise CaptureError(str(exc)) from exc

    def _consume(self, chunk: bytes) -> None:
        require(
            type(chunk) is bytes and len(chunk) <= 4096, "transport read chunk exceeds 4096 bytes"
        )
        self.received_bytes += len(chunk)
        remaining = MAX_CAPTURE_BYTES - self.saved_bytes
        kept = chunk[:remaining]
        self.console.write(kept)
        self.saved_bytes += len(kept)
        require(len(kept) == len(chunk), "console byte budget exceeded; trial is incomplete")
        self.pending.extend(chunk)
        while b"\n" in self.pending:
            raw, _, rest = self.pending.partition(b"\n")
            line = bytes(raw) + b"\n"
            self.pending = bytearray(rest)
            require(len(line) <= MAX_LINE_BYTES, "transport line exceeds bound")
            self._line(line)
        require(len(self.pending) < MAX_LINE_BYTES, "unterminated transport line exceeds bound")

    def _line(self, line: bytes) -> None:
        if line.startswith(CAPABILITY_PREFIX):
            value = obj(strict_json(line[len(CAPABILITY_PREFIX) :]), name="capabilities")
            # Earlier diagnostic boot lines are preserved in console.bin but
            # cannot complete the explicit versioned INFO handshake.
            if (
                type(value.get("schema_version")) is int
                and value["schema_version"] == 1
                and INFO_FIELDS <= value.keys()
            ):
                self.capabilities = value
        elif line.startswith(STATUS_PREFIX):
            message = line[len(STATUS_PREFIX) :].decode("utf-8", errors="strict").strip()
            if len(self.statuses) < 128:
                self.statuses.append(message)
            if message.startswith("REFUSED"):
                raise CaptureError(f"firmware {message}")
        elif line.lstrip().startswith(b"{"):
            self.raw.write(line)  # Preserve malformed records for rejection/reanalysis too.
            record = obj(strict_json(line), name="capture record")
            require(
                record.get("schema") == "esptelepathy.capture", "unexpected JSON on capture channel"
            )
            if self.expected_evidence is not None:
                require(
                    record.get("evidence") == self.expected_evidence,
                    "device evidence differs from requested capture",
                )
            if self.run_id is not None:
                require(record.get("run_id") == self.run_id, "unexpected run identity")
            if self.session_id is not None:
                require(
                    record.get("session_id") == self.session_id, "unexpected boot/session identity"
                )
            if record.get("record") == "touch_sample" and self.attestation is not None:
                pin = record.get("data", {}).get("gpio")
                require(
                    type(pin) is int
                    and pin in range(1, 8)
                    and pin in self.attestation["verified_gpio"],
                    "passive capture returned a pin outside the attested stock touch claim",
                )
            self.state.accept(record)
            if record["record"] == "session" and self.attestation is not None:
                data = record["data"]
                require(
                    record["board_id"] == self.attestation["board_id"],
                    "captured logical board ID differs from attestation",
                )
                for key in (
                    "hardware_id",
                    "physical_board_id",
                    "profile_sha256",
                    "verification_sha256",
                ):
                    require(
                        data.get(key) == self.attestation[key],
                        f"captured {key} differs from attestation",
                    )
                require(
                    data["board_profile"] == self.attestation["profile_id"],
                    "captured profile differs from attestation",
                )
                require(
                    data["firmware"]["idf_version"] in {"v6.1", "v6.1.0"},
                    "capture requires pinned IDF v6.1",
                )
            if record["record"] == "event" and record["data"]["kind"] == "capture_end":
                self.end_reason = record["data"]["message"]

    def close(self) -> None:
        if not self.closed:
            self.console.close()
            self.raw.close()
            self.closed = True

    def summary(self) -> dict:
        return {
            **self.state.summary(),
            "received_bytes": self.received_bytes,
            "saved_console_bytes": self.saved_bytes,
            "incomplete_tail_bytes": len(self.pending),
            "invalid_capture": self.invalid_capture,
            "capture_end": self.end_reason,
            "statuses": self.statuses,
            "console_sha256": hash_file(self.console_path),
            "raw_sha256": hash_file(self.raw_path),
        }

    def completion_failure(self) -> str | None:
        """Require a complete, lossless envelope; sample validity remains separate.

        SDK console writes are not end-to-end acknowledgments. A clean parse
        alone must not turn an observed sequence gap into a successful capture.
        Failed but structurally valid raw data remains available for diagnosis.
        """
        if self.invalid_capture:
            return "invalid_capture"
        if self.pending:
            return "incomplete_console_tail"
        if self.end_reason != "duration_complete":
            return self.end_reason or "capture_end_missing"
        if self.state.families.get("touch_sample", 0) == 0:
            return "no_touch_samples_captured"
        summary = self.state.summary()
        if any(
            summary[name]
            for name in (
                "sequence_gaps",
                "declared_dropped_records",
                "transport_dropped_records",
            )
        ):
            return "capture_loss_detected"
        return None


def _write(port, data: bytes) -> None:
    require(port.write(data) == len(data), "partial serial command write")


def _check_capabilities(capabilities: dict, attestation: dict) -> None:
    require(
        type(capabilities.get("schema_version")) is int and capabilities["schema_version"] == 1,
        "unsupported capability protocol",
    )
    require(
        capabilities.get("passive_capture_compiled") is True
        and capabilities.get("operator_profile") is True,
        "firmware is diagnostic or lacks actual-board profile",
    )
    for key in (
        "hardware_id",
        "board_id",
        "physical_board_id",
        "profile_id",
        "profile_sha256",
        "verification_sha256",
    ):
        require(
            capabilities.get(key) == attestation[key],
            f"INFO {key} differs from actual-board attestation",
        )
    require(
        capabilities.get("touch_gpio_mask") == 254
        and capabilities.get("post_frame_probe") is False,
        "unexpected firmware acquisition capabilities",
    )
    authorize_claims(attestation, touch=list(range(1, 8)), runtime_mac=capabilities["hardware_id"])


def acquire_serial(
    *,
    port_name: str,
    attestation_path: Path,
    plan_path: Path,
    output: Path,
    seconds: float = 30,
    operator_present: bool = False,
    baud: int = 115200,
    serial_factory=None,
    monotonic=time.monotonic,
) -> dict:
    """One explicit attended run. No flashing, reset command, retry or active probe.

    serial_factory/monotonic are driver seams for tests. Real serial access uses
    optional pinned pySerial only after all static/operator preconditions pass.
    """
    require(operator_present is True, "--operator-present is required before serial access")
    require(
        type(seconds) in (int, float) and math.isfinite(seconds) and 1 <= seconds <= 30,
        "capture duration must be 1..30 seconds",
    )
    require(
        type(baud) is int and baud == 115200,
        "first passive capture retains the 115200 host serial setting",
    )
    text(port_name, "serial port", 256)
    attestation_path, plan_path, output = Path(attestation_path), Path(plan_path), Path(output)
    attestation = load_attestation(attestation_path)
    authorize_claims(attestation, touch=list(range(1, 8)))
    require(
        plan_path.is_file() and plan_path.stat().st_size <= 65536,
        "capture plan must be a regular file of at most 64 KiB",
    )
    plan_bytes = plan_path.read_bytes()
    plan = validate_plan(strict_json(plan_bytes, limit=65536))
    require(
        attestation_path.is_file() and attestation_path.stat().st_size <= 65536,
        "attestation must be a regular file of at most 64 KiB",
    )
    attestation_bytes = attestation_path.read_bytes()
    require(
        strict_json(attestation_bytes, limit=65536) == attestation,
        "attestation changed during validation; no port opened",
    )
    proof = safe_dataset_path(attestation_path.parent, attestation["verification_file"])
    require(
        proof.is_file() and proof.stat().st_size <= MAX_CAPTURE_BYTES,
        "verification proof must be a regular file of at most 8 MiB",
    )
    proof_bytes = proof.read_bytes()
    require(
        hashlib.sha256(proof_bytes).hexdigest() == attestation["verification_sha256"],
        "verification proof changed during validation; no port opened",
    )
    if serial_factory is None:
        try:
            import serial
        except ImportError as exc:
            raise CaptureError(
                "install optional acquisition dependency: python -m pip install -r host/requirements-acquire.txt"
            ) from exc
        require(serial.VERSION == "3.5", "acquisition uses pinned pySerial 3.5")
        serial_factory = serial.Serial
    run_id, session_id = str(uuid.uuid4()), str(uuid.uuid4())
    host_source = source_identity()  # Snapshot before opening any physical port.
    recorder = CaptureRecorder(
        output, evidence="measured", run_id=run_id, session_id=session_id, attestation=attestation
    )
    port, armed, failure = None, False, None
    try:
        # Seal the exact validated inputs before opening a port. Later edits of
        # the owner's working files cannot change the declaration used to ARM.
        (output / "inputs").mkdir()
        for filename, data in (
            ("attestation.json", attestation_bytes),
            ("capture-plan.json", plan_bytes),
            ("verification.bin", proof_bytes),
        ):
            with (output / "inputs" / filename).open("xb") as stream:
                stream.write(data)
        port = serial_factory(
            port=None,
            baudrate=baud,
            timeout=0.05,
            write_timeout=0.2,
            rtscts=False,
            dsrdtr=False,
            xonxoff=False,
        )
        # Set both before open; OS/adapter glitches remain possible (documented).
        port.dtr = False
        port.rts = False
        port.port = port_name
        port.open()
        _write(port, b"INFO\n")
        deadline = monotonic() + 3
        while recorder.capabilities is None and monotonic() < deadline:
            recorder.consume(port.read(4096))
        require(recorder.capabilities is not None, "INFO timeout; no ARM sent")
        _check_capabilities(recorder.capabilities, attestation)
        armed = True  # Ensure ABORT even if a partially completed write errors.
        _write(port, f"ARM {run_id} {session_id} {int(seconds * 1000)} PRESENT\n".encode("ascii"))
        start, heartbeat = monotonic(), monotonic()
        while monotonic() < start + seconds + 3 and recorder.end_reason is None:
            now = monotonic()
            if now >= heartbeat and now < start + seconds:
                _write(port, b"HEARTBEAT\n")
                heartbeat = now + 0.5
            recorder.consume(port.read(4096))
        require(recorder.end_reason is not None, "capture_end missing; preserve incomplete run")
    except KeyboardInterrupt:
        failure = "operator_interrupt"
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"
    finally:
        if port is not None:
            if armed:
                try:
                    _write(port, b"ABORT\n")
                    deadline = monotonic() + 0.5
                    while recorder.end_reason is None and monotonic() < deadline:
                        recorder.consume(port.read(4096))
                except Exception:
                    # The firmware's independent hard duration/heartbeat guard remains active.
                    pass
            try:
                port.close()
            except Exception as exc:
                failure = failure or f"serial close failed: {exc}"
        recorder.close()
    failure = failure or recorder.completion_failure()
    status = {
        "schema": "esptelepathy.acquisition-result",
        "schema_version": 1,
        "host_source": host_source,
        "ok": failure is None,
        "failure": failure,
        "evidence": recorder.state.evidence or "hypothesis",
        "physical_observability": "unresolved",
        "touch_samples": recorder.state.families.get("touch_sample", 0),
        "sample_validity_is_separate_from_transport_success": True,
        "transport_delivery_acknowledged": False,
        "capture": recorder.summary(),
        "dataset": None,
    }
    if recorder.state.records and not recorder.pending and not recorder.invalid_capture:
        metadata = {
            "created_utc": datetime.now(UTC).isoformat(),
            "host_source": host_source,
            "protocol": plan["protocol"],
            "operator": plan["operator"],
            "environment": plan["environment"],
            "fixture": plan["fixture"],
            "analysis": {
                "command": ["python", "-m", "host.esptelepathy_host", "analyse", "dataset"],
                "method": "passive-baseline-no-code",
            },
            "exclusions": plan["exclusions"]
            + ([] if status["ok"] else [failure or recorder.end_reason]),
            "capture_outcome": "complete" if status["ok"] else "aborted_or_incomplete",
            "verification_sha256": attestation["verification_sha256"],
            "operator_input_paths": {
                "attestation": "raw/attestation.json",
                "plan": "raw/capture-plan.json",
                "original_verification_file": attestation["verification_file"],
                "sealed_verification_file": "raw/verification.bin",
            },
            "stimulus_seed": 0,
        }
        try:
            # A raw invalid trial cannot become admitted data: create_dataset revalidates every byte.
            status["validation"] = create_dataset(
                output / "dataset",
                raw_file=recorder.raw_path,
                schedule=[],
                metadata=metadata,
                attachments={
                    "raw/console.bin": recorder.console_path,
                    "raw/attestation.json": output / "inputs/attestation.json",
                    "raw/capture-plan.json": output / "inputs/capture-plan.json",
                    "raw/verification.bin": output / "inputs/verification.bin",
                },
            )
            status["dataset"] = str(output / "dataset")
        except (CaptureError, OSError) as exc:
            status["ok"] = False
            status["failure"] = f"dataset rejected: {exc}"
    (output / "acquisition.json").write_text(
        json.dumps(status, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return status
