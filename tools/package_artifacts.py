#!/usr/bin/env python3
"""Package source or firmware with exact Git, configuration and file identities."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(kind: str, profile: str, output: Path) -> Path:
    head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("packaging requires a committed source tree")
    output.mkdir(parents=True, exist_ok=True)
    files = []
    if kind == "host":
        for name in git("ls-files").splitlines():
            if name.startswith(
                (
                    "host/",
                    "tools/",
                    "docs/",
                    "experiments/",
                    "fixtures/",
                    "firmware/",
                    "rag/",
                    "toolchain/",
                )
            ) or name in {
                "README.md",
                "AGENTS.md",
                "DEVELOPMENT.md",
                "VERSION",
                "pyproject.toml",
                "00-LAB.cmd",
                "00-LAB.sh",
            }:
                files.append(ROOT / name)
    else:
        build = ROOT / "firmware" / ("build" if profile == "diagnostic" else "build-experimental")
        required = [
            "esptelepathy.bin",
            "esptelepathy.elf",
            "flasher_args.json",
            "flash_args",
            "bootloader/bootloader.bin",
            "partition_table/partition-table.bin",
            "project_description.json",
        ]
        files = [build / name for name in required]
        missing = [str(path.relative_to(ROOT)) for path in files if not path.is_file()]
        if missing:
            raise ValueError(f"firmware build incomplete: {missing}")
        files.append(ROOT / "firmware" / f"sdkconfig.{profile}.generated")
        files.extend([ROOT / "toolchain/versions.env", ROOT / "docs/research/SURFACES-CONTRACT.md"])
    identities = [
        {"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size, "sha256": digest(path)}
        for path in sorted(files)
    ]
    manifest = {
        "schema": "esptelepathy.artifact",
        "schema_version": 1,
        "kind": kind,
        "profile": profile if kind == "firmware" else "host-toolkit",
        "source_commit": head,
        "source_tree": tree,
        "source_clean": True,
        "disposition": "Experimental / Draft / HOLD",
        "hardware_operated": False,
        "physical_hypotheses": "H1-H8 unresolved",
        "files": identities,
    }
    operator_header = ROOT / "firmware/main/operator_profile.h"
    manifest["operator_profile_header_sha256"] = (
        digest(operator_header) if operator_header.exists() else None
    )
    filename = output / f"ESPtelepathy-{kind}-{profile}-{head[:12]}.zip"
    readme = (
        "ESPtelepathy experimental evaluation artifact\n\n"
        f"Source commit: {head}\nSource tree: {tree}\nProfile: {profile}\n\n"
        "No physical board was operated to create this artifact. Compilation and simulation are software evidence.\n"
        "Diagnostic firmware starts no touch/LED/probe/radio driver. The experimental image only compiles opt-in paths;\n"
        "without a named actual-board attestation and explicit operator ARM it refuses sensing.\n"
        "No package script flashes hardware. Follow docs/research and verify the received board before any operation.\n"
        "Host evaluator: Python 3.12; run 00-LAB.cmd on Windows or python -m host.esptelepathy_host lab.\n"
        "Synthetic topology, inference and effects do not prove physical coupling. See ARTIFACT-MANIFEST.json for hashes.\n"
    )
    with zipfile.ZipFile(filename, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(ROOT))
        archive.writestr(
            "ARTIFACT-MANIFEST.json", json.dumps(manifest, sort_keys=True, indent=2) + "\n"
        )
        archive.writestr("START-HERE.txt", readme)
    print(
        json.dumps(
            {
                "artifact": str(filename),
                "sha256": digest(filename),
                "source_commit": head,
                "source_tree": tree,
            },
            sort_keys=True,
        )
    )
    return filename


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("host", "firmware"))
    parser.add_argument("--profile", choices=("diagnostic", "experimental"), default="diagnostic")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    package(args.kind, args.profile, args.output)


if __name__ == "__main__":
    main()
