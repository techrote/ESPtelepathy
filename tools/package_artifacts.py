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


def package(kind: str, profile: str, output: Path, qualification: Path | None = None) -> Path:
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
        config_path = ROOT / "firmware" / f"sdkconfig.{profile}.generated"
        configuration = set(config_path.read_text(encoding="utf-8").splitlines())
        required_console = {
            "CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y",
            "CONFIG_ESP_CONSOLE_SECONDARY_NONE=y",
            "CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG_ENABLED=y",
            "CONFIG_USJ_ENABLE_USB_SERIAL_JTAG=y",
        }
        forbidden_console = {
            "CONFIG_ESP_CONSOLE_UART_DEFAULT=y",
            "CONFIG_ESP_CONSOLE_UART_CUSTOM=y",
            "CONFIG_ESP_CONSOLE_USB_CDC=y",
        }
        if not required_console <= configuration or forbidden_console & configuration:
            raise ValueError("stock USB-C artifact requires primary bidirectional USB Serial/JTAG")
        for flag in ("CONFIG_ETP_PASSIVE_CAPTURE=y", "CONFIG_ETP_EXPERIMENTAL_ESPNOW=y"):
            if (flag in configuration) != (profile == "experimental"):
                raise ValueError("firmware artifact mode differs from requested profile")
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
        files.append(config_path)
        files.extend([ROOT / "toolchain/versions.env", ROOT / "docs/research/SURFACES-CONTRACT.md"])
    entries = [(path, str(path.relative_to(ROOT))) for path in sorted(files)]
    if qualification is not None:
        if kind != "host":
            raise ValueError("synthetic qualification belongs in the host toolkit")
        qualification = qualification.resolve()
        report_path = qualification / "qualification.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            report.get("schema") != "esptelepathy.software_qualification"
            or report.get("evidence") != "simulated"
            or report.get("hardware_operated") is not False
            or report["source"]["source_commit"] != head
            or report["source"]["source_tree"] != tree
            or report["source"]["source_clean"] is not True
        ):
            raise ValueError(
                "qualification must come from this exact clean source and remain simulated"
            )
        for item in report["files"]:
            path = (qualification / item["path"]).resolve()
            if (
                not path.is_relative_to(qualification)
                or not path.is_file()
                or path.stat().st_size != item["bytes"]
                or digest(path) != item["sha256"]
            ):
                raise ValueError("qualification file identity mismatch")
            entries.append((path, "qualification/" + item["path"]))
        entries.append((report_path, "qualification/qualification.json"))
    identities = [
        {"path": name, "bytes": path.stat().st_size, "sha256": digest(path)}
        for path, name in entries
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
    label = profile if kind == "firmware" else "research"
    filename = output / f"ESPtelepathy-{kind}-{label}-{head[:12]}.zip"
    readme = (
        "ESPtelepathy experimental evaluation artifact\n\n"
        f"Source commit: {head}\nSource tree: {tree}\nProfile: {profile}\n\n"
        "No physical board was operated to create this artifact. Compilation and simulation are software evidence.\n"
        "Diagnostic firmware starts no touch/LED/probe/radio driver. The experimental image only compiles opt-in paths;\n"
        "without a named actual-board attestation and explicit operator ARM it refuses sensing.\n"
        "No package script flashes hardware. Follow docs/research and verify the received board before any operation.\n"
        "Host evaluator: Python 3.12; run 00-LAB.cmd on Windows or python -m host.esptelepathy_host lab.\n"
        "If bundled, qualification/ contains raw synthetic datasets, negative controls and full assembly replays.\n"
        "Replay: python -m host.esptelepathy_host replay qualification/controls/aligned\n"
        "Synthetic topology, inference and effects do not prove physical coupling. See ARTIFACT-MANIFEST.json for hashes.\n"
    )
    with zipfile.ZipFile(filename, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, name in entries:
            archive.write(path, name)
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
    parser.add_argument("--qualification", type=Path)
    args = parser.parse_args()
    package(args.kind, args.profile, args.output, args.qualification)


if __name__ == "__main__":
    main()
