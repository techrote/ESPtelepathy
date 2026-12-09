# ESPtelepathy development quick start

## Toolchain contract

The v0 foundation deliberately pins a reproducible baseline instead of following floating `latest` tags:

- ESP-IDF: **v6.1**
- firmware image: **`espressif/idf:v6.1`** (official Espressif image)
- firmware target: **ESP32-S3**
- host Python: **3.12**
- Ruff: **0.16.7** (development-only)
- optional attended serial acquisition: **pySerial 3.5**; analysis/lab remain standard-library-only

The canonical machine-readable pins live in `toolchain/versions.env`. Changing the ESP-IDF minor/major baseline requires a normal PR with successful firmware CI and explicit migration notes.

Primary upstream references:

- https://github.com/espressif/esp-idf/releases/tag/v6.1
- https://docs.espressif.com/projects/esp-idf/en/v6.1/
- https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-guides/tools/idf-docker-image.html
- https://hub.docker.com/r/espressif/idf/tags

## Repository layout

| Path | Responsibility |
|---|---|
| `firmware/main/` | Build identity and explicitly armed passive capture runtime |
| `firmware/components/` | Board, raw touch, telemetry, guarded stimuli, radio, scheduler and effects |
| `host/` | Capture/replay, identification, rejecting inference, topology and browser laboratory |
| `fixtures/` | Hypothesis-only operator plans, geometry and a versioned raw synthetic witness |
| `docs/research/` | Implementation limits, qualification and first physical campaign |
| `toolchain/versions.env` | Pinned build/runtime versions |
| `tools/dev.py` | Developer command entry point |
| `tools/qualify_surfaces.py` | Full raw synthetic controls, model reconstruction and assembly replays |
| `rag/` | Normative project authority; unchanged physical gates |
| `.github/workflows/` | Exact-head checks, two firmware profiles and downloadable artifacts |

## First setup

Python 3.12 and Docker are the only prerequisites for the default path.

```sh
python -m venv .venv
# Activate .venv using the normal command for your shell/OS.
python tools/dev.py bootstrap
python tools/dev.py check
python tools/dev.py firmware-build
python tools/dev.py firmware-build --profile experimental
```

`firmware-build` uses the official pinned Espressif image, so a separate local ESP-IDF installation is not required. If an exactly compatible native ESP-IDF v6.1 environment is already active, `python tools/dev.py firmware-build --native` is available for convenience.

## Developer commands

| Command | Purpose |
|---|---|
| `python tools/dev.py bootstrap` | install pinned development dependency/dependencies |
| `python tools/dev.py format` | format Python host/developer code with Ruff |
| `python tools/dev.py lint` | lint Python host/developer code |
| `python tools/dev.py host-test` | run deterministic standard-library unit tests |
| `python tools/dev.py rag` | validate RAG frontmatter/index/roadmap integrity |
| `python tools/dev.py check` | run RAG validation, lint, and host tests |
| `python tools/dev.py firmware-build` | build ESP32-S3 firmware in the pinned official Docker image |
| `python tools/dev.py firmware-build --profile experimental` | compile opt-in passive capture and radio adapter; remain disarmed |
| `python -m host.esptelepathy_host lab` | run the local synthetic surface laboratory |
| `python -m host.esptelepathy_host demo captures/demo-001` | preserve raw synthetic data and run the full inference/effect path |
| `python -m host.esptelepathy_host replay captures/demo-001` | verify inputs and exactly recompute the saved result |
| `python tools/qualify_surfaces.py --output captures/qualification-001` | execute 14 controls, seven assemblies and frozen-model reconstruction |

## Build identity contract

`VERSION` is the source of the project version supplied to ESP-IDF as `PROJECT_VER`. The firmware boot line begins with `ESPTELEPATHY_IDENTITY ` and carries JSON with:

- project and project version;
- repository Git SHA (or explicit `unknown` fallback outside a Git checkout);
- compiled ESP-IDF version;
- target;
- telemetry schema version `1` (the ETP-001 identity line remains parseable);
- build-configuration ID;
- ELF SHA-256;
- compile date/time.

The isolated surfaces prototype adds version-1 raw session/capture and dataset
contracts in `host/esptelepathy_host/telemetry.py`. Git identities are full
40-character commits. Configuration identity is a SHA-256 of the generated
sdkconfig; ELF identity is reported independently. Physical sessions also bind
the canonical reference-profile and actual verification-document hashes.

Both firmware profiles explicitly select the **primary USB Serial/JTAG console**
for bidirectional stock USB-C operation. Secondary USB output alone is not an
input channel; see the [pinned SDK guide](https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-guides/usb-serial-jtag-console.html).
Generated profile configurations and artifacts are separate; do not reuse a
stale sdkconfig or a unit-specific operator header as a generic image.

CI checks out the pull request's actual head SHA, runs the complete host/native-C
suite, reconstructs both frozen synthetic models and packages the raw controls
and replays. Firmware jobs independently build diagnostic and experimental
profiles. `ARTIFACT-MANIFEST.json` records exact source/tree/config/file hashes.
The packager rejects a wrong mode, missing primary USB input or a qualification
bundle from another source head. GitHub artifacts are retained for 30 days;
the committed source/golden fixture remains reproducible after expiry.

After packaging, CI verifies every declared ZIP file size/hash, extracts the
actual archive outside Git, and recomputes the aligned raw capture plus all seven
assembly replays with Python 3.12. Run the same check with
`python tools/verify_artifact.py artifacts/ESPtelepathy-host-research-<commit>.zip --expected-commit <full-commit> --all`.
The manifest binds declared identity and byte integrity; it is not an independent
publisher signature. Replay executes code from this trusted repository artifact.

The experiment header `firmware/main/operator_profile.h`, actual captures,
build directories and artifacts are ignored by Git. Complete actual-board
verification before generating a header. No command in this repository
automatically flashes a board; native C tests use explicitly simulated seams.

## Evidence boundary

There are no physical-board recordings in this branch. Compilation, native
driver tests and simulated surfaces are software evidence. ETP-002 actual-unit
verification, ETP-004 bring-up and all H1–H8 physical hypotheses remain open.
The full [disposition](docs/research/SURFACES-RESULTS.md) records implemented
software and missing prerequisites separately.
