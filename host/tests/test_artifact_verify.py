"""Artifact tampering and extraction boundaries; no hardware or HTTP server."""

from __future__ import annotations

import hashlib
import json
import stat
import struct
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import verify_artifact as verifier

COMMIT = "1" * 40


def make_archive(path, *, files=None, actual=None, changes=None, extras=(), raw_manifest=None):
    files = files if files is not None else {"host/example.py": b"print('fixture')\n"}
    manifest = {
        "schema": "esptelepathy.artifact",
        "schema_version": 1,
        "kind": "host",
        "profile": "host-toolkit",
        "source_commit": COMMIT,
        "source_tree": "2" * 40,
        "source_clean": True,
        "hardware_operated": False,
        "disposition": "Experimental / Draft / HOLD",
        "files": [
            {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in files.items()
        ],
    }
    manifest.update(changes or {})
    with warnings.catch_warnings(), zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        warnings.simplefilter("ignore", UserWarning)  # Deliberate duplicate malicious member.
        for name, data in (files if actual is None else actual).items():
            archive.writestr(name, data)
        archive.writestr(verifier.MANIFEST, raw_manifest or json.dumps(manifest))
        archive.writestr("START-HERE.txt", "Synthetic archive fixture.\n")
        for name, data in extras:
            archive.writestr(name, data)
    return manifest


class ArtifactAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="artifact-verifier-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.archive = self.root / "host.zip"

    def extract(self):
        return verifier.extract_verified_archive(
            self.archive, self.root / "extracted", expected_commit=COMMIT
        )

    def test_valid_payload_hashes_and_exact_source_identity(self):
        files = {"host/example.py": b"print('fixture')\n", "docs/empty.md": b""}
        manifest = make_archive(self.archive, files=files)
        result = self.extract()
        self.assertEqual(result["manifest"], manifest)
        self.assertEqual(result["payload_files"], 2)
        self.assertEqual(
            result["archive_sha256"], hashlib.sha256(self.archive.read_bytes()).hexdigest()
        )
        self.assertEqual(
            (self.root / "extracted/host/example.py").read_bytes(), files["host/example.py"]
        )
        self.assertFalse((self.root / "extracted/.git").exists())

    def test_same_size_tamper_never_reaches_cli(self):
        make_archive(self.archive, files={"host/a.py": b"good"}, actual={"host/a.py": b"evil"})
        with patch.object(verifier, "run_bounded") as run:
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                verifier.verify_artifact(self.archive)
            run.assert_not_called()

    def test_wrong_source_commit_and_evidence_are_refused(self):
        cases = (
            {"source_commit": "3" * 40},
            {"source_tree": "unknown"},
            {"schema_version": True},
            {"source_clean": False},
            {"hardware_operated": True},
            {"kind": "firmware"},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                make_archive(self.archive, changes=changes)
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertFalse((self.root / "extracted").exists())

    def test_traversal_windows_names_and_git_metadata_are_refused(self):
        cases = (
            "../outside.py",
            "/absolute.py",
            "a/../b.py",
            "a//b.py",
            "a\\b.py",
            "C:/drive.py",
            "host/CON.txt",
            "host/file.",
            ".git/config",
            "host/.GIT/config",
            "host/a.py:stream",
            "host/name\x00ignored",
        )
        for name in cases:
            with self.subTest(name=name):
                make_archive(self.archive, files={name: b"x"})
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertFalse((self.root / "extracted").exists())
                self.assertFalse((self.root / "outside.py").exists())

    def test_duplicate_case_collision_and_file_parent_are_refused(self):
        for extras in (
            (("host/example.py", b"other"),),
            (("HOST/EXAMPLE.PY", b"other"),),
            (("HOST", b"file instead of directory"),),
        ):
            with self.subTest(extras=extras):
                make_archive(self.archive, extras=extras)
                with self.assertRaisesRegex(ValueError, "duplicate|collision"):
                    self.extract()
                self.assertFalse((self.root / "extracted").exists())

    def test_symlink_and_directory_are_refused(self):
        link = zipfile.ZipInfo("host/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        directory = zipfile.ZipInfo("host/folder/")
        for info in (link, directory):
            with self.subTest(name=info.filename):
                make_archive(self.archive, extras=((info, b"../outside"),))
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertFalse((self.root / "extracted").exists())

    def test_unlisted_missing_and_wrong_size_payloads_are_refused(self):
        for kwargs in (
            {"extras": (("host/injected.py", b"unexpected"),)},
            {"actual": {}},
            {"actual": {"host/example.py": b"short"}},
        ):
            with self.subTest(kwargs=kwargs):
                make_archive(self.archive, **kwargs)
                with self.assertRaisesRegex(ValueError, "unlisted|missing|size mismatch"):
                    self.extract()
                self.assertFalse((self.root / "extracted").exists())

    def test_duplicate_manifest_key_is_refused(self):
        make_archive(self.archive, raw_manifest='{"schema": "first", "schema": "second"}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.extract()

    def test_unbounded_directory_is_refused_before_zipfile_allocation(self):
        make_archive(self.archive)
        data = bytearray(self.archive.read_bytes())
        end = data.rfind(b"PK\x05\x06")
        struct.pack_into("<HH", data, end + 8, 65535, 65535)
        self.archive.write_bytes(data)
        with patch.object(verifier.zipfile, "ZipFile") as constructor:
            with self.assertRaisesRegex(ValueError, "oversized ZIP directory"):
                self.extract()
            constructor.assert_not_called()

    def test_expansion_and_file_bounds_are_checked_before_extraction(self):
        make_archive(self.archive, files={"host/zeros.bin": b"\0" * 4096})
        with patch.object(verifier, "MAX_FILE_BYTES", 2048):
            with self.assertRaisesRegex(ValueError, "file exceeds size bound"):
                self.extract()
        with patch.object(verifier, "MAX_TOTAL_BYTES", 4096):
            with self.assertRaisesRegex(ValueError, "expansion exceeds total bound"):
                self.extract()
        self.assertFalse((self.root / "extracted").exists())


class ReplayProcessBoundaryTests(unittest.TestCase):
    def run_python(self, script, **kwargs):
        with tempfile.TemporaryDirectory(prefix="artifact-cli-test-") as temporary:
            return verifier.run_bounded(
                [sys.executable, "-E", "-s", "-B", "-c", script], Path(temporary), **kwargs
            )

    def test_success_requires_explicit_simulated_verification(self):
        value = {"verified": True, "evidence": "simulated", "sha256": "a" * 64}
        self.assertEqual(self.run_python(f"print({json.dumps(value)!r})"), value)
        value["evidence"] = "measured"
        with self.assertRaisesRegex(ValueError, "explicitly simulated"):
            self.run_python(f"print({json.dumps(value)!r})")

    def test_failed_cli_and_invalid_json_are_refused(self):
        with self.assertRaisesRegex(ValueError, "CLI replay failed"):
            self.run_python("raise SystemExit(3)")
        with self.assertRaises(ValueError):
            self.run_python("print('not a replay report')")

    def test_hanging_cli_is_killed_within_timeout(self):
        with self.assertRaisesRegex(ValueError, "timed out"):
            self.run_python("import time; time.sleep(5)", timeout=0.05)

    def test_output_flood_is_bounded_and_killed(self):
        with patch.object(verifier, "MAX_OUTPUT_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "output exceeds bound"):
                self.run_python(
                    "import sys,time; sys.stdout.write('x'*50000); sys.stdout.flush(); time.sleep(5)"
                )


if __name__ == "__main__":
    unittest.main()
