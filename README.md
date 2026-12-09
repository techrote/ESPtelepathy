# ESPtelepathy

ESPtelepathy is an experimental research project for estimating the relative edge-to-edge pose of compact ESP32-S3 RGB matrix boards using hardware that is already present on the target module: ESP32-S3 capacitive touch sensing, the 8×8 WS2812B-0807 LED matrix and its serial chain, ESP-NOW, RSSI, and the onboard QMI8658C IMU.

The initial hardware target is the 25 mm × 25 mm ESP32-S3 Matrix board sold under/compatible with the Waveshare ESP32-S3-Matrix design and the user-selected AliExpress module. The exact purchased hardware is authoritative: clone/substitution differences must be verified during bring-up rather than assumed from the reference schematic.

This repository is intentionally evidence-first. A negative result is a valid result; fabricated, simulated-as-measured, or cherry-picked hardware evidence is not.

Start with [`rag/INDEX.md`](rag/INDEX.md) and [`AGENTS.md`](AGENTS.md). For a clean development checkout, see [`DEVELOPMENT.md`](DEVELOPMENT.md).

## Executable surface research platform — Draft / HOLD

The `renaissance/self-assembling-surfaces-001` prototype supplies a bounded raw
touch capture runtime, immutable datasets, observability analysis, a rejecting
synthetic pose estimator, conservative topology and a multi-tile visual lab.
**There are no physical coupling recordings or passed physical H1–H8 gates.**
Only ETP-001 was merged at intake. Later code is isolated experimental work;
the roadmap issues and their physical prerequisites remain open.

With Python **3.12**, launch the local laboratory:

```sh
python -m host.esptelepathy_host lab
```

Open <http://127.0.0.1:8781>. Windows users can run `00-LAB.cmd`; Unix users can
run `./00-LAB.sh`. The simulator needs no third-party runtime package. All seven
assemblies, raw traces, uncertainty states and effects are explicitly simulated.
Dragging tiles changes a hypothetical field; it is software integration evidence.

Create and exactly replay a complete raw-to-effect bundle:

```sh
python -m host.esptelepathy_host demo captures/demo-001
python -m host.esptelepathy_host replay captures/demo-001
python -m host.esptelepathy_host analyse captures/demo-001/dataset --output captures/demo-001/analysis.json
python tools/qualify_surfaces.py --output captures/qualification-001
```

The last command executes 14 controls and seven assemblies, regenerates both
frozen synthetic models from their declared seeds, checks disjoint splits and
evaluates ablations. It creates no serial connection or physical stimulus.
An immutable [golden raw capture](fixtures/capture-v1/README.md) is committed too.

For actual hardware, begin with the [first measurement checklist](docs/research/FIRST-MEASUREMENT.md)
and [actual-board verification](docs/research/HARDWARE-VERIFICATION.md). The
diagnostic image starts no sensor, LED, GPIO probe or radio. The experimental
image also starts disarmed and refuses capture without a matching actual-board
declaration and an explicitly attended ARM/heartbeat session. Physical LED and
GPIO stimulus execution and post-frame chain probing remain unavailable.

| Guide | Purpose |
|---|---|
| [Results and hypothesis disposition](docs/research/SURFACES-RESULTS.md) | Software results, unresolved physical claims and useful next experiment |
| [Measurement campaign](docs/research/MEASUREMENT-CAMPAIGN.md) | Repeatable stock trials, controls, timing, abort and fixture labels |
| [Capture and inference contract](docs/research/SURFACES-CONTRACT.md) | Raw identity, timing, evidence, hashes and graph semantics |
| [Analysis model](docs/research/ANALYSIS-MODEL.md) | Observability, synthetic assumptions, splits, confidence and rejection |
| [Topology and laboratory](docs/research/TOPOLOGY-AND-LAB.md) | Peer protocol, quiet scheduling, graph consistency and common effect kernels |
| [Qualification record](docs/research/LAB-QUALIFICATION.md) | Actual browser checks and their exact source scope |

Draft PR: <https://github.com/techrote/ESPtelepathy/pull/22>. Exact-head CI builds
both pinned firmware profiles and publishes three artifacts: the host toolkit
with synthetic evidence, diagnostic firmware and experimental firmware. ZIP
manifests identify the exact source tree and every packaged file hash. Firmware
artifacts contain no actual-unit operator header; they do not authorize sensing.

## Development foundation

The toolchain is pinned in `toolchain/versions.env`: ESP-IDF v6.1 for ESP32-S3,
Python 3.12 and Ruff 0.16.7 for development. Host analysis and simulation use the
standard library. Attended serial acquisition separately requires the optional
pin `pyserial==3.5` from `host/requirements-acquire.txt`.

```sh
python -m venv .venv
# activate the virtual environment
python tools/dev.py bootstrap
python tools/dev.py check
python tools/dev.py firmware-build
python tools/dev.py firmware-build --profile experimental
```

The firmware build uses Espressif's official pinned Docker image by default. No physical-hardware success is implied by a successful CI build.

## Research objective

Determine whether two boards placed edge-to-edge can robustly estimate some or all of:

- neighbour presence and identity;
- facing edge / relative quarter-turn orientation;
- lateral seam offset;
- approximate gap / coupling quality;
- motion-consistent temporal pose;
- eventually, local multi-tile topology.

The project explicitly investigates whether known or deliberately manipulated LED electrical activity can act as a sparse, coded near-field reference pattern rather than merely as interference.
