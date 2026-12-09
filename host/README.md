# Host measurement, analysis and surface laboratory

Python **3.12** is pinned. Simulation, validation, analysis, inference, topology
and the browser server use the standard library. Development uses Ruff 0.16.7;
attended serial acquisition separately requires `pyserial==3.5` from
`requirements-acquire.txt`. No command automatically flashes a device.

## Start with preserved synthetic evidence

From the repository or extracted host toolkit root:

```sh
python -m host.esptelepathy_host --help
python -m host.esptelepathy_host replay fixtures/capture-v1/synthetic-pair
python -m host.esptelepathy_host demo captures/demo-001
python -m host.esptelepathy_host replay captures/demo-001
python -m host.esptelepathy_host lab
```

The lab runs at `http://127.0.0.1:8781` and is simulated only. Inspect traces,
code responses, missing channels, ambiguity, peers, local frames and history
while arranging virtual tiles. Full replays include raw observations and frozen
model identity. Outputs refuse replacement. See
[TOPOLOGY-AND-LAB.md](../docs/research/TOPOLOGY-AND-LAB.md).

## CLI and modules

| Commands / modules | Purpose |
|---|---|
| `parse-identity`, `identity.py` | Preserve the ETP-001 build identity marker |
| `validate-capture`, `validate-dataset`, `telemetry.py`, `dataset.py` | Bounded raw parsing, immutable provenance and hashes |
| `board-profile`, `attestation-template`, `export-profile`, `board.py` | Reference capabilities and actual-unit declarations |
| `acquire`, `acquisition.py` | One attended serial recording, exact input snapshots and failure bytes |
| `campaign`, `campaign.py`, `stimulus.py` | Procedure/fixture/frame/code declarations; no physical execution |
| `simulate`, `demo`, `replay`, `pipeline.py` | Raw simulation through rejecting pose, topology and effects |
| `analyse`, `observability.py` | Baseline/coded analysis with timing, nuisance and controls |
| `response-volume`, `split`, `response.py`, `inference.py` | Response datasets, connected group splits and frozen templates |
| `protocol.py`, `topology.py`, `effects.py`, `lab.py` | Peer codec/state, conservative graph, common rendering and loopback UI |

`python tools/qualify_surfaces.py --output captures/qualification-001` reproduces
14 controls, seven assemblies, both models, splits and ablations. CI bundles its
raw output with exact source. From the extracted artifact:

```sh
python -m host.esptelepathy_host replay qualification/controls/aligned
python -m host.esptelepathy_host lab --replay qualification/assemblies/loop.json
```

## Evidence and physical use

There are no physical recordings in this branch. The simulator assumes one
receiving edge and invented fields, not four-edge stock electrodes. Diagnostic
confidence is not a pose probability. Physical inference refuses transforms
until measured prerequisites and calibration exist. A baseline with no schedule
reports observability `not_tested`.

Use [FIRST-MEASUREMENT.md](../docs/research/FIRST-MEASUREMENT.md) for the initial
owner recording. Actual MAC/pin/proof checks, a unit-bound experimental image,
explicit presence and a completed plan precede opening a port. Console bytes,
invalid samples, failed attempts and drop information are retained. Framing
success does not certify sensor quality or physical coupling.

Run `python tools/dev.py check`. It includes actual portable C/runtime code with
simulated SDK boundaries, malformed capture rejection, leakage controls and
graph failures. [Results and limits](../docs/research/SURFACES-RESULTS.md) separate
tested software from unresolved hardware claims.
