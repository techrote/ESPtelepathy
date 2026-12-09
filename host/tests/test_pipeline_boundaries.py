"""Synthetic-only replay trust controls; no serial access or physical claims."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.esptelepathy_host import pipeline
from host.esptelepathy_host.observability import canonical_hash
from host.esptelepathy_host.telemetry import MAX_MANIFEST_BYTES, canonical_json


class SyntheticPipelineBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="etp-pipeline-boundaries-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "dataset"
        pipeline.save_simulation(self.root)
        self.manifest_path = self.root / "manifest.json"

    def manifest(self):
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def put_manifest(self, value):
        self.manifest_path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def raw_records(self):
        path = self.root / self.manifest()["captures"][0]["path"]
        return path, [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def put_raw(self, records, *, update_manifest=True):
        manifest = self.manifest()
        descriptor = manifest["captures"][0]
        path = self.root / descriptor["path"]
        content = "".join(canonical_json(record) + "\n" for record in records).encode()
        path.write_bytes(content)
        if update_manifest:
            descriptor.update(
                sha256=hashlib.sha256(content).hexdigest(), bytes=len(content), records=len(records)
            )
            self.put_manifest(manifest)

    def assert_refused_before_pose(self):
        with patch.object(
            pipeline,
            "infer_pose",
            side_effect=AssertionError("unadmitted input reached pose inference"),
        ) as infer:
            with self.assertRaises(ValueError):
                pipeline.evaluate_synthetic_dataset(self.root)
        infer.assert_not_called()

    def test_response_receiver_must_match_captured_board(self):
        manifest = self.manifest()
        metadata = manifest["response_metadata"]
        metadata["board_id"] = "sim-unobserved-receiver"
        metadata["board_pair"] = sorted([metadata["board_id"], metadata["peer_id"]])
        self.put_manifest(manifest)
        self.assert_refused_before_pose()

    def test_response_peer_must_match_declared_simulated_stimulus_source(self):
        manifest = self.manifest()
        metadata = manifest["response_metadata"]
        metadata["peer_id"] = "sim-undeclared-source"
        metadata["board_pair"] = sorted([metadata["board_id"], metadata["peer_id"]])
        self.put_manifest(manifest)
        self.assert_refused_before_pose()

    def test_response_pair_must_contain_exactly_receiver_and_declared_peer(self):
        original = self.manifest()
        receiver = original["response_metadata"]["board_id"]
        peer = original["response_metadata"]["peer_id"]
        for pair in (
            [receiver],
            [receiver, receiver],
            [receiver, "sim-missing"],
            [receiver, peer, "sim-extra"],
        ):
            with self.subTest(pair=pair):
                manifest = copy.deepcopy(original)
                manifest["response_metadata"]["board_pair"] = pair
                self.put_manifest(manifest)
                self.assert_refused_before_pose()

    def test_unregistered_field_law_cannot_silently_select_spatial_calibration(self):
        manifest = self.manifest()
        config = manifest["simulation"]["configuration"]
        config["model"] = "unregistered-field-law"
        manifest["simulation"]["field_model"] = config["model"]
        manifest["simulation"]["configuration_sha256"] = canonical_hash(config)
        self.put_manifest(manifest)
        _, records = self.raw_records()
        records[0]["data"]["configurations"]["synthetic-raw-v1"] = copy.deepcopy(config)
        self.put_raw(records)
        self.assert_refused_before_pose()

    def test_field_model_must_match_declared_configuration(self):
        manifest = self.manifest()
        manifest["simulation"]["field_model"] = "orientation_alias"
        self.put_manifest(manifest)
        self.assert_refused_before_pose()

    def test_configuration_hash_must_match_declared_values(self):
        manifest = self.manifest()
        manifest["simulation"]["configuration_sha256"] = "0" * 64
        self.put_manifest(manifest)
        self.assert_refused_before_pose()

    def test_manifest_configuration_must_match_registered_raw_configuration(self):
        _, records = self.raw_records()
        records[0]["data"]["configurations"]["synthetic-raw-v1"]["coupling"] += 1
        self.put_raw(records)
        self.assert_refused_before_pose()

    def test_malformed_manifest_fails_before_pose(self):
        self.manifest_path.write_bytes(b'{"schema": "broken", "schema": "duplicate"}\n')
        self.assert_refused_before_pose()

    def test_oversized_manifest_is_not_read_into_an_unbounded_buffer(self):
        with self.manifest_path.open("wb") as stream:
            stream.truncate(MAX_MANIFEST_BYTES + 1)
        original_read = Path.read_bytes

        def guard_read(path):
            if Path(path) == self.manifest_path:
                self.fail("oversized manifest reached unbounded read_bytes")
            return original_read(path)

        with patch.object(Path, "read_bytes", guard_read):
            self.assert_refused_before_pose()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO negative control needs POSIX")
    def test_nonregular_manifest_is_not_read_before_admission(self):
        self.manifest_path.unlink()
        os.mkfifo(self.manifest_path)
        original_read = Path.read_bytes
        original_open = Path.open

        def guard_read(path):
            if Path(path) == self.manifest_path:
                self.fail("FIFO manifest reached unbounded read_bytes")
            return original_read(path)

        def guard_open(path, *args, **kwargs):
            if Path(path) == self.manifest_path:
                self.fail("FIFO manifest reached open before admission")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "read_bytes", guard_read), patch.object(Path, "open", guard_open):
            self.assert_refused_before_pose()

    def test_result_qualification_does_not_alias_cached_model_state(self):
        pipeline._demo_model.cache_clear()
        self.addCleanup(pipeline._demo_model.cache_clear)
        first = pipeline.evaluate_synthetic_dataset(self.root)
        expected = copy.deepcopy(first["qualification"])
        first["qualification"]["evaluation"]["metrics"]["accepted"] = -123
        first["qualification"]["split"]["partitions"]["train"].clear()
        second = pipeline.evaluate_synthetic_dataset(self.root)
        self.assertEqual(second["qualification"], expected)

    def test_raw_byte_hash_tampering_is_rejected_before_pose(self):
        path, records = self.raw_records()
        original_length = path.stat().st_size
        sample = next(record for record in records if record["record"] == "touch_sample")
        raw = sample["data"]["raw"]
        sample["data"]["raw"] = raw + 1 if len(str(raw + 1)) == len(str(raw)) else raw - 1
        self.put_raw(records, update_manifest=False)
        self.assertEqual(path.stat().st_size, original_length)
        self.assert_refused_before_pose()

    def test_actual_stream_records_cannot_exceed_analysis_allocation_budget(self):
        declared = sum(item["records"] for item in self.manifest()["captures"])
        original_iter = pipeline.iter_capture

        def grown_stream(*args, **kwargs):
            # Reader seam models a changed stream. The allocation guard must be
            # independent of declared counts and any eventual digest rejection.
            last = None
            for record in original_iter(*args, **kwargs):
                last = record
                yield record
            extra = copy.deepcopy(last)
            extra["seq"] += 1
            extra["t_us"] += 1
            yield extra

        with (
            patch.object(pipeline, "MAX_ANALYSIS_RECORDS", declared),
            patch.object(pipeline, "iter_capture", side_effect=grown_stream),
        ):
            with self.assertRaises(ValueError):
                pipeline.read_validated_dataset(self.root)


if __name__ == "__main__":
    unittest.main()
