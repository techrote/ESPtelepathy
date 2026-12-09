"""End-to-end synthetic lab, replay integrity and browser-kernel parity checks."""
from __future__ import annotations

import copy
import json
import os
import random
import shutil
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

from host.esptelepathy_host.effects import pixel_rgb
from host.esptelepathy_host.lab import (
    SCENARIO_NAMES,
    LabHandler,
    evaluate_lab,
    replay_lab,
    scenario_config,
    validate_config,
)

ROOT = Path(__file__).resolve().parents[2]


class LabContractTests(unittest.TestCase):
    def test_bounded_configuration_rejects_ambiguous_inputs(self):
        for key, value in (("seed", True), ("noise", float("nan")), ("coupling", -1),
                           ("age_us", 2_000_000), ("missing_channels", [1, 1]),
                           ("missing_channels", [33]), ("missing_nodes", ["unknown"])):
            config = scenario_config()
            config[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_config(config)
        config = scenario_config()
        config["nodes"][1]["id"] = config["nodes"][0]["id"]
        with self.assertRaises(ValueError):
            validate_config(config)
        config = scenario_config()
        config["pairs"] = [["sim-a", "sim-a"]]
        with self.assertRaises(ValueError):
            validate_config(config)
        config["unexpected"] = True
        with self.assertRaises(ValueError):
            validate_config(config)

    def test_no_physical_replay_evidence_admission(self):
        payload = {"schema": "esptelepathy.lab", "schema_version": 1, "lab_version": "surfaces-lab-1",
                   "evidence": "measured", "physical_claim": False}
        with self.assertRaisesRegex(ValueError, "evidence"):
            replay_lab(payload)

    def test_local_server_assets_and_rejection(self):
        server = HTTPServer(("127.0.0.1", 0), LabHandler)
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urllib.request.urlopen(base + "/", timeout=3) as response:
                self.assertIn(b"PHYSICAL SENSING UNPROVEN", response.read())
                self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base + "/../../AGENTS.md", timeout=3)
            self.assertEqual(caught.exception.code, 404)
            request = urllib.request.Request(base + "/api/analyze",
                                             data=b'{"noise":NaN}', headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=3)
            self.assertEqual(caught.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)


class LabIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {name: evaluate_lab(scenario_config(name)) for name in SCENARIO_NAMES}

    def test_actual_raw_signal_path_and_expected_assemblies(self):
        expected = {"pair": (2, 1, 0), "ribbon": (3, 2, 0), "corner": (3, 2, 0),
                    "loop": (4, 4, 0), "offset": (3, 2, 0), "separated": (3, 1, 1),
                    "contradiction": (4, 0, 4)}
        for name, result in self.results.items():
            with self.subTest(scenario=name):
                self.assertEqual(result["evidence"], "simulated")
                self.assertFalse(result["physical_claim"])
                counts = result["topology"]["counts"]
                self.assertEqual((counts["nodes"], counts["accepted"], counts["rejected"]), expected[name])
                for run in result["runs"]:
                    self.assertTrue(any(record["record"] == "touch_sample" for record in run["records"]))
                    self.assertTrue(run["schedule"])
                    self.assertTrue(run["diagnostics"]["source_hashes"])
                    self.assertFalse(run["physical_claim"])
        fixture = self.results["contradiction"]
        self.assertEqual(fixture["admission_mode"], "explicit_observation_fault_fixture")
        self.assertEqual(fixture["topology"]["counts"]["quarantined_components"], 1)
        self.assertTrue(all(o["support"]["origin"] == "fixture" for o in fixture["observations"]))
        self.assertTrue(all(tile["coordinate_mode"] == "local_fallback"
                            for tile in fixture["initial_surface"]["tiles"].values()))

    def test_full_replay_recomputes_and_tampering_rejected(self):
        result = self.results["pair"]
        self.assertTrue(replay_lab(result)["replay_verified"])
        changed = copy.deepcopy(result)
        sample = next(r for r in changed["runs"][0]["records"] if r["record"] == "touch_sample")
        sample["data"]["raw"] += 1
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            replay_lab(changed)

    def test_missing_peer_and_stale_never_share_frame(self):
        config = scenario_config("pair")
        config["missing_nodes"] = ["sim-b"]
        absent = evaluate_lab(config)
        self.assertEqual(absent["topology"]["accepted"], [])
        self.assertEqual(absent["observations"][0]["status"], "unknown")
        config = scenario_config("pair")
        config["age_us"] = 1_000_000
        stale = evaluate_lab(config)
        self.assertEqual(stale["topology"]["accepted"], [])
        self.assertTrue(all(t["coordinate_mode"] == "local_fallback" for t in stale["initial_surface"]["tiles"].values()))

    def test_no_neighbour_and_orientation_alias_reject(self):
        config = scenario_config("pair")
        config["coupling"] = 0
        self.assertEqual(evaluate_lab(config)["observations"][0]["status"], "unknown")
        config = scenario_config("pair")
        config["ambiguous"] = True
        self.assertNotEqual(evaluate_lab(config)["observations"][0]["status"], "accepted")


class BrowserKernelTests(unittest.TestCase):
    def test_javascript_python_integer_kernel_parity(self):
        node = os.environ.get("CODEX_PRIMARY_RUNTIME_NODE") or shutil.which("node")
        if not node:
            self.skipTest("Node is required for browser-kernel parity; CI supplies Node")
        rng = random.Random(82219)
        samples = [[rng.randrange(-100000, 100000), rng.randrange(-100000, 100000),
                    rng.randrange(2**32), effect, 12]
                   for effect in ("waves", "particles", "weave") for _ in range(120)]
        module = ROOT / "host/esptelepathy_host/lab_assets/lab.js"
        script = "const k=require(process.argv[1]);let d='';process.stdin.on('data',c=>d+=c);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(d).map(v=>k.pixelRGB(...v)))));"
        result = subprocess.run([node, "-e", script, str(module)], input=json.dumps(samples),
                                text=True, capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout), [pixel_rgb(*sample) for sample in samples])


if __name__ == "__main__":
    unittest.main()

