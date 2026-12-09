"""Independent negative controls for dataset admission; no physical data or ports.

All inputs are deliberately constructed synthetic test fixtures. Tests that put
an invalid evidence label on a fixture verify rejection, not a physical claim.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.esptelepathy_host import telemetry
from host.esptelepathy_host.dataset import create_dataset
from host.esptelepathy_host.telemetry import (
    MAX_MANIFEST_BYTES,
    CaptureError,
    CaptureState,
    validate_dataset,
    validate_manifest,
    validate_record,
)
from host.tests.test_telemetry import metadata, sample, session


class EvidenceAdmissionBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="etp-evidence-boundaries-")
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def bundle(self, name="fixture", records=None):
        root = self.root / name
        create_dataset(
            root,
            records=[session(), sample()] if records is None else records,
            schedule=[],
            metadata=metadata(),
        )
        return root

    def manifest(self, root):
        return json.loads((root / "manifest.json").read_text(encoding="utf-8"))

    def put_manifest(self, root, value):
        (root / "manifest.json").write_text(json.dumps(value) + "\n", encoding="utf-8")

    def replace_schedule(self, root, content):
        (root / "schedule.json").write_bytes(content)
        manifest = self.manifest(root)
        manifest["stimulus"]["sha256"] = hashlib.sha256(content).hexdigest()
        self.put_manifest(root, manifest)

    def test_derived_records_cannot_relabel_explicit_simulated_identity(self):
        for key, contradiction in (
            ("board_verification", "simulated"),
            ("physical_board_id", "sim-unit-a"),
            ("hardware_id", "sim-mac-a"),
        ):
            with self.subTest(field=key):
                record = session()
                record["evidence"] = "derived"
                record["data"].update(
                    board_verification="reference_only",
                    physical_board_id="negative-control-only",
                    hardware_id="02:00:00:00:00:01",
                )
                record["data"][key] = contradiction
                with self.assertRaises(CaptureError):
                    validate_record(record)

    def test_raw_manifest_cannot_be_derived_from_unresolved_asserted_hashes(self):
        root = self.bundle()
        manifest = self.manifest(root)
        manifest["evidence"] = "derived"
        manifest["sources"] = [{"evidence": "measured", "sha256": "0" * 64}]
        with self.assertRaises(CaptureError):
            validate_manifest(manifest)

    def test_create_dataset_rejects_derived_raw_bundles_even_without_sim_markers(self):
        records = [session(), sample()]
        for record in records:
            record["evidence"] = "derived"
        records[0]["data"].update(
            board_verification="reference_only",
            physical_board_id="negative-control-only",
            hardware_id="02:00:00:00:00:01",
        )
        meta = metadata()
        meta.pop("simulation")
        meta["sources"] = [{"evidence": "measured", "sha256": "0" * 64}]
        with self.assertRaises(CaptureError):
            create_dataset(self.root / "derived", records=records, schedule=[], metadata=meta)
        self.assertFalse((self.root / "derived").exists())

    def test_schedule_hash_does_not_make_non_json_valid(self):
        root = self.bundle()
        self.replace_schedule(root, b"not JSON and not an actual source schedule\n")
        with self.assertRaises(CaptureError):
            validate_dataset(root)

    def test_schedule_requires_array_of_objects(self):
        for index, value in enumerate(({}, "schedule", [None], [1], ["slot"], [[{}]])):
            with self.subTest(value=value):
                root = self.bundle(str(index))
                self.replace_schedule(root, (json.dumps(value) + "\n").encode())
                with self.assertRaises(CaptureError):
                    validate_dataset(root)

    def test_schedule_json_uses_strict_duplicate_and_nonfinite_rejection(self):
        for index, content in enumerate((b'[{"t_us":1,"t_us":2}]', b'[{"t_us":NaN}]')):
            with self.subTest(content=content):
                root = self.bundle(str(index))
                self.replace_schedule(root, content)
                with self.assertRaises(CaptureError):
                    validate_dataset(root)

    def test_schedule_byte_budget_checked_before_parsing(self):
        root = self.bundle()
        # Individually bounded object rows; aggregate file exceeds the v1 2 MiB budget.
        content = json.dumps([{"note": "x" * 1200} for _ in range(2048)]).encode()
        self.assertGreater(len(content), 2 * MAX_MANIFEST_BYTES)
        self.replace_schedule(root, content)
        with self.assertRaises(CaptureError):
            validate_dataset(root)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO negative control needs POSIX")
    def test_nonregular_schedule_refused_before_hashing_can_block(self):
        root = self.bundle()
        schedule = root / "schedule.json"
        schedule.unlink()
        os.mkfifo(schedule)
        original_hash = telemetry.hash_file

        def guard_hash(path):
            if Path(path) == schedule:
                self.fail("schedule reached hashing before regular-file admission")
            return original_hash(path)

        # A broken implementation fails immediately; this test never opens the FIFO.
        with patch.object(telemetry, "hash_file", side_effect=guard_hash):
            with self.assertRaises(CaptureError):
                validate_dataset(root)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO negative control needs POSIX")
    def test_nonregular_manifest_refused_before_opening_can_block(self):
        root = self.bundle()
        manifest = root / "manifest.json"
        manifest.unlink()
        os.mkfifo(manifest)
        original_open = Path.open

        def guard_open(path, *args, **kwargs):
            if Path(path) == manifest:
                self.fail("manifest reached open before regular-file admission")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", guard_open):
            with self.assertRaises(CaptureError):
                validate_dataset(root)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO negative control needs POSIX")
    def test_nonregular_zero_byte_attachment_refused_before_hashing_can_block(self):
        root = self.bundle()
        attachment = root / "operator-evidence.bin"
        os.mkfifo(attachment)
        manifest = self.manifest(root)
        manifest["attachments"] = [
            {
                "path": attachment.name,
                "bytes": 0,
                "sha256": hashlib.sha256(b"").hexdigest(),
            }
        ]
        self.put_manifest(root, manifest)
        original_hash = telemetry.hash_file

        def guard_hash(path):
            if Path(path) == attachment:
                self.fail("attachment reached hashing before regular-file admission")
            return original_hash(path)

        with patch.object(telemetry, "hash_file", side_effect=guard_hash):
            with self.assertRaises(CaptureError):
                validate_dataset(root)

    def test_touch_samples_must_obey_declared_channels_and_configuration(self):
        for declaration in ("list", "mask", "config"):
            with self.subTest(declaration=declaration):
                identity = session()
                if declaration == "list":
                    identity["data"]["capabilities"] = {"touch_channels": [1]}
                elif declaration == "mask":
                    identity["data"]["capabilities"] = {"touch_gpio_mask": 1 << 1}
                else:
                    identity["data"]["configurations"]["raw-v1"]["channel_mask"] = 1 << 1
                state = CaptureState()
                state.accept(identity)
                record = sample()
                record["data"].update(channel=2, gpio=2)
                with self.assertRaises(CaptureError):
                    state.accept(record)

    def test_manifest_elf_hash_cannot_disagree_with_raw_session(self):
        identity = session()
        identity["data"]["firmware"]["elf_sha256"] = "a" * 64
        root = self.bundle(records=[identity, sample()])
        manifest = self.manifest(root)
        manifest["firmware"]["elf_sha256"] = "b" * 64
        manifest["boards"][0]["firmware"]["elf_sha256"] = "b" * 64
        self.put_manifest(root, manifest)
        with self.assertRaises(CaptureError):
            validate_dataset(root)

    def test_exact_firmware_extensions_cannot_disagree_or_be_invented(self):
        for index, raw_extension in enumerate((None, "source-build-fingerprint")):
            identity = session()
            if raw_extension is not None:
                identity["data"]["firmware"]["build_fingerprint"] = raw_extension
            root = self.bundle(str(index), records=[identity, sample()])
            manifest = self.manifest(root)
            manifest["firmware"]["build_fingerprint"] = "another-build-fingerprint"
            manifest["boards"][0]["firmware"]["build_fingerprint"] = "another-build-fingerprint"
            self.put_manifest(root, manifest)
            with self.assertRaises(CaptureError):
                validate_dataset(root)

    def test_oversized_raw_source_refused_before_copy(self):
        source = self.root / "oversized-sparse.ndjson"
        with source.open("wb") as stream:
            stream.truncate(128 * 1024 * 1024 + 1)
        with patch(
            "host.esptelepathy_host.dataset.shutil.copyfile",
            side_effect=AssertionError("raw source copied before maximum-byte admission"),
        ):
            with self.assertRaises(CaptureError):
                create_dataset(
                    self.root / "oversized",
                    raw_file=source,
                    schedule=[],
                    metadata=metadata(),
                )
        self.assertFalse((self.root / "oversized").exists())


if __name__ == "__main__":
    unittest.main()
