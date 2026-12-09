"""Extracted-package provenance fixtures; no publisher or physical authentication."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.esptelepathy_host import pipeline

COMMIT, TREE = "1" * 40, "2" * 40
PIPELINE = "host/esptelepathy_host/pipeline.py"
HELPER = "host/esptelepathy_host/example.py"


class PackagedSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="source-identity-fixture-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "extracted"
        self.root.mkdir()
        self.files = {
            PIPELINE: b"# synthetic package fixture\n",
            HELPER: b"# declared helper fixture\n",
            "VERSION": b"fixture-only\n",
        }
        for relative, content in self.files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.manifest = {
            "schema": "esptelepathy.artifact",
            "schema_version": 1,
            "kind": "host",
            "profile": "host-toolkit",
            "source_commit": COMMIT,
            "source_tree": TREE,
            "source_clean": True,
            "hardware_operated": False,
            "disposition": "Experimental / Draft / HOLD",
            "files": [
                {"path": name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                for name, content in self.files.items()
            ],
        }
        self.write_manifest()

    def write_manifest(self, value=None):
        (self.root / "ARTIFACT-MANIFEST.json").write_text(
            json.dumps(self.manifest if value is None else value), encoding="utf-8"
        )

    def identity(self):
        # __file__ is a driver seam for a function loaded from the extracted fixture.
        with (
            patch.object(pipeline, "ROOT", self.root),
            patch.object(pipeline, "__file__", str(self.root / PIPELINE)),
            patch.object(
                pipeline.subprocess,
                "check_output",
                side_effect=AssertionError("package verification must not fall back to Git"),
            ),
        ):
            return pipeline.source_identity()

    def assert_not_clean(self):
        result = self.identity()
        self.assertFalse(result["source_clean"])
        self.assertFalse(result["package_files_verified"])
        self.assertFalse(result["publisher_authenticated"])
        self.assertIn("package_verification_error", result)
        return result

    def test_unchanged_declared_payload_is_clean_but_not_authenticated(self):
        result = self.identity()
        self.assertTrue(result["source_clean"])
        self.assertTrue(result["package_files_verified"])
        self.assertFalse(result["publisher_authenticated"])
        self.assertEqual(result["source_identity_origin"], "artifact_manifest_declaration")
        self.assertEqual(result["package_integrity_scope"], "manifest-listed-payload-files")
        self.assertEqual(result["source_commit"], COMMIT)
        self.assertEqual(result["source_tree"], TREE)
        self.assertEqual(result["package_verified_files"], len(self.files))
        self.assertEqual(result["package_verified_bytes"], sum(map(len, self.files.values())))

    def test_same_size_modified_executing_source_is_not_clean(self):
        path = self.root / PIPELINE
        changed = self.files[PIPELINE].replace(b"fixture", b"changed")
        self.assertEqual(len(changed), len(self.files[PIPELINE]))
        path.write_bytes(changed)
        result = self.assert_not_clean()
        self.assertIn("hash mismatch", result["package_verification_error"])

    def test_missing_other_declared_source_is_not_clean(self):
        (self.root / HELPER).unlink()
        self.assert_not_clean()

    def test_irrelevant_manifest_cannot_omit_executing_pipeline(self):
        self.manifest["files"] = [
            entry for entry in self.manifest["files"] if entry["path"] != PIPELINE
        ]
        self.write_manifest()
        result = self.assert_not_clean()
        self.assertIn("omits executing pipeline", result["package_verification_error"])

    def test_dirty_build_declaration_cannot_become_clean_after_hash_checks(self):
        self.manifest["source_clean"] = False
        self.write_manifest()
        result = self.identity()
        self.assertTrue(result["package_files_verified"])
        self.assertFalse(result["source_clean"])

    def test_duplicate_json_and_empty_file_list_are_not_clean(self):
        path = self.root / "ARTIFACT-MANIFEST.json"
        path.write_text('{"schema":"esptelepathy.artifact","schema":"duplicate"}')
        self.assert_not_clean()
        self.manifest["files"] = []
        self.write_manifest()
        self.assert_not_clean()

    def test_oversized_manifest_is_not_clean(self):
        with (self.root / "ARTIFACT-MANIFEST.json").open("wb") as stream:
            stream.truncate(pipeline.MAX_MANIFEST_BYTES + 1)
        self.assert_not_clean()

    def test_unsafe_and_duplicate_payload_paths_are_not_clean(self):
        for relative in (
            "../outside.py",
            "/absolute.py",
            "C:/drive.py",
            "host/CON.py",
            "host//x.py",
            PIPELINE.upper(),
        ):
            with self.subTest(relative=relative):
                value = copy.deepcopy(self.manifest)
                value["files"].append(
                    {"path": relative, "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()}
                )
                self.write_manifest(value)
                self.assert_not_clean()

    @unittest.skipUnless(hasattr(os, "symlink"), "link fixture requires symlink support")
    def test_linked_declared_payload_is_not_clean(self):
        path = self.root / HELPER
        original = path.read_bytes()
        path.unlink()
        target = self.root / "same-bytes.py"
        target.write_bytes(original)
        try:
            path.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"symlink fixture unavailable: {exc}")
        self.assert_not_clean()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO fixture needs POSIX")
    def test_nonregular_manifest_and_payload_are_not_opened(self):
        original_open = Path.open
        for path in (self.root / "ARTIFACT-MANIFEST.json", self.root / HELPER):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.unlink()
                os.mkfifo(path)

                def guard_open(candidate, *args, **kwargs):
                    if Path(candidate) == path:
                        self.fail("nonregular package file reached open")
                    return original_open(candidate, *args, **kwargs)

                with patch.object(Path, "open", guard_open):
                    self.assert_not_clean()
                path.unlink()
                path.write_bytes(original)

    def test_file_count_and_declared_byte_budgets_fail_before_payload_reads(self):
        value = copy.deepcopy(self.manifest)
        value["files"] = [
            {"path": f"payload-{i}.py", "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()}
            for i in range(2047)
        ]
        self.write_manifest(value)
        self.assertIn("2046", self.assert_not_clean()["package_verification_error"])
        value = copy.deepcopy(self.manifest)
        value["files"][0]["bytes"] = 32 * 1024 * 1024 + 1
        self.write_manifest(value)
        self.assertIn("payload bytes", self.assert_not_clean()["package_verification_error"])
        value = copy.deepcopy(self.manifest)
        value["files"] = [
            {"path": f"payload-{i}.py", "bytes": 32 * 1024 * 1024, "sha256": "0" * 64}
            for i in range(5)
        ]
        self.write_manifest(value)
        self.assertIn("128 MiB", self.assert_not_clean()["package_verification_error"])

    def test_git_identity_shape_and_cleanliness_are_unchanged(self):
        (self.root / "ARTIFACT-MANIFEST.json").unlink()
        for status, clean in (("", True), (" M host/example.py", False)):
            with self.subTest(status=status):
                with (
                    patch.object(pipeline, "ROOT", self.root),
                    patch.object(
                        pipeline.subprocess, "check_output", side_effect=[COMMIT, TREE, status]
                    ),
                ):
                    result = pipeline.source_identity()
                self.assertEqual(
                    result,
                    {
                        "source_commit": COMMIT,
                        "source_tree": TREE,
                        "source_clean": clean,
                        "python": sys.version.split()[0],
                        "kind": "host-software",
                    },
                )


if __name__ == "__main__":
    unittest.main()
