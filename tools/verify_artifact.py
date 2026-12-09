#!/usr/bin/env python3
"""Verify and replay a trusted ESPtelepathy host ZIP outside a Git checkout.

Checks bind every payload file to the manifest; they are not a publisher signature
or a sandbox for untrusted Python. Use artifacts from the expected research CI.
No serial device, firmware, radio, HTTP server or physical stimulus is started.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_CENTRAL_BYTES = 1024 * 1024
MAX_ENTRIES = 2048
MAX_OUTPUT_BYTES = 256 * 1024
COMMAND_TIMEOUT_S = 30
CHUNK_BYTES = 64 * 1024
MANIFEST = "ARTIFACT-MANIFEST.json"
GENERATED = {MANIFEST, "START-HERE.txt"}
ASSEMBLIES = ("pair", "ribbon", "corner", "loop", "offset", "separated", "contradiction")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def safe_path(value: str) -> str:
    """Admit portable file paths, including on case-insensitive Windows hosts."""
    require(
        isinstance(value, str)
        and 0 < len(value) <= 240
        and re.fullmatch(r"[A-Za-z0-9._/-]+", value) is not None,
        "unsafe archive path",
    )
    reserved = {"CON", "PRN", "AUX", "NUL"} | {
        f"{prefix}{number}" for prefix in ("COM", "LPT") for number in range(1, 10)
    }
    for part in value.split("/"):
        require(
            part not in {"", ".", ".."}
            and part.casefold() != ".git"
            and not part.endswith(".")
            and part.split(".")[0].upper() not in reserved,
            "unsafe archive path",
        )
    return value


def strict_json(raw: bytes):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate JSON key")
            result[key] = value
        return result

    def nonfinite(_):
        raise ValueError("non-finite JSON number")

    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
    except (UnicodeError, RecursionError) as error:
        raise ValueError("invalid or excessively nested JSON") from error


def _preflight(stream) -> int:
    """Bound central-directory allocation before ZipFile reads any metadata."""
    stream.seek(0, 2)
    size = stream.tell()
    require(22 <= size <= MAX_ARCHIVE_BYTES, "archive size exceeds bounds")
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    at = tail.rfind(b"PK\x05\x06")
    require(at >= 0 and len(tail) - at >= 22, "missing ZIP end record")
    _, disk, central_disk, disk_count, count, central_bytes, offset, comment = struct.unpack(
        "<4s4H2LH", tail[at : at + 22]
    )
    require(
        disk == central_disk == 0
        and disk_count == count
        and 0 < count <= MAX_ENTRIES
        and central_bytes <= MAX_CENTRAL_BYTES
        and offset + central_bytes == size - len(tail) + at
        and at + 22 + comment == len(tail),
        "unsupported or oversized ZIP directory (multi-disk and ZIP64 refused)",
    )
    stream.seek(offset)
    central = stream.read(central_bytes)
    cursor = 0
    for _ in range(count):
        require(
            cursor + 46 <= len(central) and central[cursor : cursor + 4] == b"PK\x01\x02",
            "invalid ZIP directory",
        )
        name, extra, note = struct.unpack_from("<3H", central, cursor + 28)
        cursor += 46 + name + extra + note
    require(cursor == len(central), "ZIP directory count/length mismatch")
    stream.seek(0)
    return count


def _manifest(raw: bytes, expected_commit: str | None) -> dict:
    value = strict_json(raw)
    require(isinstance(value, dict), "artifact manifest must be an object")
    require(
        value.get("schema") == "esptelepathy.artifact"
        and type(value.get("schema_version")) is int
        and value["schema_version"] == 1
        and value.get("kind") == "host"
        and value.get("profile") == "host-toolkit"
        and value.get("source_clean") is True
        and value.get("hardware_operated") is False
        and value.get("disposition") == "Experimental / Draft / HOLD",
        "unsupported artifact manifest or evidence classification",
    )
    for key in ("source_commit", "source_tree"):
        require(
            isinstance(value.get(key), str) and GIT_SHA.fullmatch(value[key]) is not None,
            "invalid source identity",
        )
    if expected_commit is not None:
        require(
            GIT_SHA.fullmatch(expected_commit) is not None
            and value["source_commit"] == expected_commit,
            "artifact source commit differs from expected exact head",
        )
    require(
        isinstance(value.get("files"), list) and 0 < len(value["files"]) <= MAX_ENTRIES - 2,
        "invalid manifest file list",
    )
    return value


def extract_verified_archive(
    archive_path: Path, destination: Path, *, expected_commit: str | None = None
) -> dict:
    """Extract into a new directory only; caller removes it after any failure."""
    with archive_path.open("rb") as stream:
        count = _preflight(stream)
        archive_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            infos = archive.infolist()
            require(len(infos) == count, "ZIP directory count mismatch")
            members, folded, total = {}, set(), 0
            for info in infos:
                name = safe_path(info.filename)
                require(info.orig_filename == name, "truncated archive path")
                require(name.casefold() not in folded, "duplicate or case-colliding archive path")
                require(
                    stat.S_IFMT(info.external_attr >> 16) in {0, stat.S_IFREG}
                    and not info.is_dir()
                    and not info.flag_bits & 1
                    and info.compress_type in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED},
                    "archive entry must be an unencrypted regular file",
                )
                require(0 <= info.file_size <= MAX_FILE_BYTES, "archive file exceeds size bound")
                total += info.file_size
                require(total <= MAX_TOTAL_BYTES, "archive expansion exceeds total bound")
                members[name] = info
                folded.add(name.casefold())
            for name in folded:
                require(
                    all(
                        "/".join(name.split("/")[:i]) not in folded
                        for i in range(1, len(name.split("/")))
                    ),
                    "file/directory path collision",
                )
            require(GENERATED <= members.keys(), "missing generated artifact manifest/readme")
            require(
                members[MANIFEST].file_size <= MAX_MANIFEST_BYTES, "manifest exceeds size bound"
            )
            require(members["START-HERE.txt"].file_size <= CHUNK_BYTES, "artifact readme too large")
            manifest = _manifest(archive.read(MANIFEST), expected_commit)
            declared = {}
            for item in manifest["files"]:
                require(isinstance(item, dict), "invalid manifest file entry")
                name = safe_path(item.get("path"))
                require(name not in declared and name not in GENERATED, "duplicate manifest file")
                require(
                    type(item.get("bytes")) is int
                    and 0 <= item["bytes"] <= MAX_FILE_BYTES
                    and isinstance(item.get("sha256"), str)
                    and SHA256.fullmatch(item["sha256"]) is not None,
                    "invalid manifest file identity",
                )
                require(
                    name in members and members[name].file_size == item["bytes"],
                    "manifest/archive file size mismatch",
                )
                declared[name] = item
            require(set(members) == set(declared) | GENERATED, "unlisted or missing archive file")
            destination.mkdir(exist_ok=False)
            for name, info in members.items():
                path = destination.joinpath(*name.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                digest, written = hashlib.sha256(), 0
                with archive.open(info) as source, path.open("xb") as output:
                    while block := source.read(CHUNK_BYTES):
                        written += len(block)
                        require(written <= info.file_size, "expanded file exceeds declared size")
                        digest.update(block)
                        output.write(block)
                require(written == info.file_size, "truncated archive file")
                if name in declared:
                    require(
                        digest.hexdigest() == declared[name]["sha256"], f"hash mismatch: {name}"
                    )
    return {
        "manifest": manifest,
        "archive_sha256": archive_hash,
        "payload_files": len(declared),
        "expanded_bytes": total,
    }


def run_bounded(command: list[str], cwd: Path, *, timeout=COMMAND_TIMEOUT_S) -> dict:
    """Bound runtime and captured output without communicate() buffering a flood."""
    output = bytearray()
    overflow = threading.Event()
    with subprocess.Popen(
        command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as process:

        def read_output():
            while block := process.stdout.read1(4096):
                if len(output) + len(block) > MAX_OUTPUT_BYTES:
                    overflow.set()
                    return
                output.extend(block)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                require(not overflow.is_set(), "CLI output exceeds bound")
                require(time.monotonic() < deadline, "CLI replay timed out")
                overflow.wait(0.01)
            reader.join(timeout=1)
            require(not reader.is_alive() and not overflow.is_set(), "CLI output exceeds bound")
            require(
                process.returncode == 0,
                "CLI replay failed: " + output.decode("utf-8", "replace")[-2000:],
            )
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            reader.join(timeout=1)
    value = strict_json(bytes(output))
    require(
        isinstance(value, dict)
        and value.get("verified") is True
        and value.get("evidence") == "simulated"
        and value.get("physical_claim", False) is False
        and isinstance(value.get("sha256"), str)
        and SHA256.fullmatch(value["sha256"]) is not None,
        "CLI did not verify an explicitly simulated replay",
    )
    return value


def verify_artifact(archive_path: Path, *, expected_commit=None, all_assemblies=False) -> dict:
    require(sys.version_info[:2] == (3, 12), "artifact replay requires pinned Python 3.12")
    scenarios = ASSEMBLIES if all_assemblies else ("loop",)
    with tempfile.TemporaryDirectory(prefix="esptelepathy-artifact-") as temporary:
        root = Path(temporary) / "extracted"
        checked = extract_verified_archive(archive_path, root, expected_commit=expected_commit)
        require(
            not any((parent / ".git").exists() for parent in (root, *root.parents)),
            "temporary extraction must be outside a Git checkout",
        )
        prefix = [sys.executable, "-E", "-s", "-B", "-m", "host.esptelepathy_host"]
        controls = {
            "aligned": run_bounded(prefix + ["replay", "qualification/controls/aligned"], root)
        }
        assemblies = {}
        for scenario in scenarios:
            assemblies[scenario] = run_bounded(
                prefix + ["lab", "--replay", f"qualification/assemblies/{scenario}.json"], root
            )
    return {
        "schema": "esptelepathy.artifact_verification",
        "schema_version": 1,
        "verified": True,
        "source_commit": checked["manifest"]["source_commit"],
        "source_tree": checked["manifest"]["source_tree"],
        "archive_sha256": checked["archive_sha256"],
        "payload_files": checked["payload_files"],
        "expanded_bytes": checked["expanded_bytes"],
        "python": sys.version.split()[0],
        "outside_git": True,
        "controls": controls,
        "assemblies": assemblies,
        "evidence": "simulated",
        "hardware_operated": False,
        "publisher_authenticated": False,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--expected-commit", help="require this full 40-character source commit")
    parser.add_argument("--all", action="store_true", help="replay all seven bundled assemblies")
    args = parser.parse_args(argv)
    try:
        result = verify_artifact(
            args.archive, expected_commit=args.expected_commit, all_assemblies=args.all
        )
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
