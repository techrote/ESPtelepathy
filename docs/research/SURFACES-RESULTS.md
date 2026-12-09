# Self-assembling electronic surfaces: results and disposition

**Experimental / Draft / HOLD.** This branch delivers an executable research
platform and a replayable synthetic surface demonstration. It contains no
physical coupling recordings, measured pose calibration or passed H1–H8 gate.
Missing physical data is not a negative observability result or a stock-hardware
no-go. The useful next step is a verified-unit passive baseline.

## Authority and source identity

Intake resolved main to `cfe285fc62cdb644e25eccb87cc72bafed9cc1d6`, the merged
[ETP-001 foundation, PR #21](https://github.com/techrote/ESPtelepathy/pull/21).
Issue #2 was closed; issues #3–19, ETP-002 through ETP-018, remained open. The
normative [roadmap](../../rag/07-roadmap.md), measurement contract, hardware truth
and hypothesis register continue to govern physical promotion. No issue is
closed or prerequisite declared satisfied by this cross-cutting prototype.

The implementation is reviewed in
[Draft PR #22](https://github.com/techrote/ESPtelepathy/pull/22), branch
`renaissance/self-assembling-surfaces-001`. Checks build the actual PR head rather
than a temporary merge commit. Downloadable artifact `ARTIFACT-MANIFEST.json`
files record the exact source commit/tree, profile and every included file hash.
Firmware also retains generated sdkconfig, ELF and boot/partition/application
binaries. Host qualification must match that clean source before bundling.

The independent browser qualification is explicitly scoped to checkpoint
`5e939278f74214b8d3d088ec3faebdc081eae4b7` and its listed lab/model file hashes.
The committed [golden raw witness](../../fixtures/capture-v1/README.md) also names
that clean generator checkpoint. Current CI reconstructs controls and both models
again on its exact head. Use the manifest and run identity to identify the tested
software; later edits do not silently change an earlier qualification record.

## Implemented work and boundaries

| Layer | Executable work | Remaining physical boundary |
|---|---|---|
| Board contract | Canonical reference profile, capabilities, per-unit attestation, MAC/profile/proof binding and refusal | No received board inspected; ETP-002 open |
| Raw acquisition | Actual ESP-IDF touch adapter, seven-channel passive runtime, ARM/heartbeat/abort, validity and loss records | Owner verification and attended hardware access required |
| Capture/replay | Immutable version-1 raw bundles, exact hashes/provenance, strict parser, optional serial recorder and CLI | Console throughput and sensor quality need measurement |
| Experiment planning | Reproducible baseline/reseat/LED/permutation/code plans, bounded frame/code algorithms and removable-carrier geometry | Active LED/GPIO execution remains disabled; plans contain no measurements |
| Identification | Traces/noise/drift/PSD, local timing, nuisance regression, wrong-code/permutation controls and coupling rank | No measured coupled response or physical signal gate |
| Pose | Response volumes, disjoint grouped splits, frozen transparent templates and rejection | Physical inference refuses a transform; no empirical calibration |
| Distributed substrate | C/Python packets, ESP-IDF ESP-NOW adapter, peer liveness and quiet-slot state machines | Adapter separate from passive main; no RF or shared-clock qualification |
| Topology | Relative transforms, cycle/slot/overlap checks, stale/revoked edges and disconnected frames | Consistency cannot establish physical adjacency or authenticate peers |
| Visual surface | Browser lab and matching C/Python/JavaScript waves, particles and weave | No physical LED output/mapping or thermal qualification; all seams simulated |

The QMI8658C driver and real calibration are not implemented. Portable LED frame
generation is not an enabled physical RMT driver. Direct GPIO code generation is
not an enabled active output adapter. The radio adapter compiles and has explicit
guards, but passive capture main does not start it. These are missing downstream
prerequisites, not physical tasks completed by compilation.

## Reproduce the software path

With Python 3.12, run from the repository root:

```sh
python -m host.esptelepathy_host demo captures/demo-001
python -m host.esptelepathy_host replay captures/demo-001
python -m host.esptelepathy_host analyse captures/demo-001/dataset --output captures/demo-001/analysis.json
python -m host.esptelepathy_host lab
python tools/qualify_surfaces.py --output captures/qualification-001
```

The lab binds only `127.0.0.1:8781`. Windows can use `00-LAB.cmd`; Unix can use
`./00-LAB.sh`. It has no serial, flashing or physical-stimulus endpoint. Raw
traces, code diagnostics, ambiguity, local frames, peers and history remain
inspectable. A complete replay regenerates raw observations, analysis, pose and
graph, and rejects changed content/results. Outputs refuse replacement.

Qualification writes 14 raw control bundles, seven assembly replays, a response
volume/split, full frozen-model reconstruction, shuffled-training-label results
and feature ablations. All remain `simulated`. There are **12 new raw draws on
the same synthetic identity pair and two dependent controls reusing raw data**,
not 14 independent replications. The CI host ZIP includes this evidence and its
file inventory, ready for inspection and replay.

## Synthetic results and limits

The independent parent control seed is 825110; model training uses a separate
declared campaign seed. These outcomes were reproduced from preserved raw
samples under the stated invented fields. They do not estimate ESP32 performance.

| Control | Code signal gate | Pose result | Interpretation |
|---|---|---|---|
| Aligned, rotated, calibrated offset | Detected | Accepted | Intended raw-to-transform software path works |
| Radio-active nuisance | Detected | Accepted | Declared synthetic nuisance handled; real radio interference unmeasured |
| No neighbour | Not detected | Unknown | No forced edge from radio identity or fixture labels |
| Total-load-only field | Not detected | Unknown | Global load does not satisfy spatial code admission |
| High noise / all channels missing | Not detected | Unknown | Insufficient observations do not become pose |
| Wrong code | Not detected | Unknown | Same raw data fail the changed code association |
| Common-ground artefact without neighbour | Detected | Ambiguous | Correlation alone does not establish adjacency |
| Board fingerprint | Detected | Ambiguous | Identity-related field does not become accepted pose |
| Orientation alias | Detected | Unknown | Detectable coupling is not identifiable orientation |
| Unsupported offset | Detected | Ambiguous | Discrete calibration does not silently interpolate |
| Changed fixture truth label | Unchanged | Same observation | Truth-label invariance checks leakage; it is not an accuracy or statistical null result |

The default frozen evaluation accepted **12 of 13** cases, all 12 correct, with
one rejected/unknown case: coverage **92.31%**. The grouped split is 52 training,
13 calibration and 13 evaluation samples. All use one synthetic environment;
evaluation has only **one held-out synthetic board pair**. The reported 95%
Wilson upper bound on selective error is **24.25%**. It assumes independent
accepted samples, so within-pair dependence can make it optimistic. Diagnostic
confidence is not a calibrated probability of correct physical pose.

The orientation-alias model accepts **0 of 13**. Shuffled training labels also
leave calibration unqualified and accept **0 of 13**. Connected session, run,
board-pair, board and raw-source groups cannot cross requested partitions. Final
evaluation does not select thresholds. Separate random seeds improve software
test independence, but do not provide independent physical environments or a
different simulator family.

The conditional feature ablations retain the raw observability gate:

| Pose features | Accepted / evaluated | Meaning |
|---|---|---|
| All receiver channels and source modes | 12 / 13 | Default synthetic result |
| One receiver channel, all source modes | 12 / 13 | This invented field retains information in one channel; no demonstrated benefit from seven receivers in this evaluation |
| One source mode, all receiver channels | 0 / 13 | Global calibration readiness fails; this is not proof every pose contains no information |

No ablation is selected from final evaluation. The model assumes one receiving
edge, seven imagined sample sites and four invented source locations, with
offsets -2, 0 and 2 in software pixel pitches. Peer identity comes from the
synthetic schedule. These are not measured millimetres, discovered physical
transmitters or a four-edge electrode layout. See [ANALYSIS-MODEL.md](ANALYSIS-MODEL.md).

Both frozen assets reconstruct exactly from their declared seeds:

- Spatial: `b7d0ec7589cabec287e98bc6035194bb41669baded4329d0d5665617672de141`.
- Alias: `497a9524d46fb5a29ea046387dad521a11ff5892261a8f6d1253d1fe7a55d330`.

Correcting capture IDs to include configuration changed deterministic group
allocation and frozen asset identity. That repair is not an estimator improvement
claim and was not a search for a better evaluation score.

## Seven simulated assemblies

| Assembly | Accepted / rejected relations | Exercised behavior |
|---|---|---|
| Pair | 1 / 0 | Basic seam and shared frame |
| Ribbon | 2 / 0 | Three-tile transform composition |
| Rotated corner | 2 / 0 | Quarter-turn correction |
| Four-tile loop | 4 / 0 | Consistent nontrivial cycle |
| Offset seams | 2 / 0 | Positive/negative supported offsets |
| Separated peer | 1 / 1 | Reachable peer remains unknown as a neighbour |
| Contradictory loop | 0 / 4 | Entire inconsistent component quarantined |

The contradiction case is an explicit observation-fault fixture added after
normal raw inference, not a measured bad loop. Other cases use synthetic raw
inference. Rejected, stale, disconnected or quarantined tiles use local fallback
effects. Reassembly recovers only from current consistent explicit relations.

Actual browser interaction exercised dragging, rotation, separation/reassembly,
all seven presets, noise/missing/stale/aliased cases, full replay download/upload,
tamper refusal and a 390-pixel viewport. The successful run had no JavaScript or
failed-request errors; two earlier renderer crashes under resource pressure had
no established cause. [LAB-QUALIFICATION.md](LAB-QUALIFICATION.md) records exact
source scope and accurately identifies the retained earlier screenshot.

## Qualification and corrections

Run `python tools/dev.py check`, `python tools/dev.py firmware-build` and
`python tools/dev.py firmware-build --profile experimental`. The workspace lacked
Docker, so local firmware builds could not execute the pinned image. Exact-head
GitHub CI provides actual ESP-IDF v6.1 builds for both profiles. Python 3.12 and
Ruff 0.16.7 remain pinned. Native C checks use strict warnings and undefined
behavior sanitizer where declared; these are software seams, not chip tests.

Tests cover malformed/truncated/duplicate capture data, immutable hashes,
allocation bounds, identity, timestamp/sequence wrap, stale/lost observations,
quiet-slot refusal, peer failure, ambiguity and contradictory cycles. Actual
runtime tests execute capture control and serialization source with synthetic
SDK boundaries: setup failure, expiry, late scans, hardware timeout despite an
SDK success return, queue overflow and malformed ARM durations. Test sensor
values are never emitted as physical measurements.

Review corrected primary USB input versus secondary USB logs and the pinned
SDK's nonblocking receive-driver prerequisite. Firmware artifacts verify primary
USB in generated sdkconfig. The bounded console driver still does not acknowledge
end-to-end record delivery: the host rejects observed loss, incomplete framing
or a missing end. A stored raw hash proves byte identity, not absence of sensor
or transport error.

Independent evidence-boundary checks also prevent truth/protocol labels entering
pose features, file declarations bypassing actual streamed-record bounds,
metadata edits replacing validated snapshots and caller edits changing cached
qualification. Full current counts belong to the exact-head CI logs.

CI also checks the actual packaged ZIP: every declared size/hash, bounded safe
extraction outside Git, and recomputation of the aligned raw control plus all
seven assembly replays. The independent packaging smoke passed at `ed13d77`;
the final head repeats it after packaging. Declared commit/tree identity and
file integrity are checked; the manifest is not a publisher signature.

## Hypothesis and dependency ledger

| Hypothesis | Prepared work | Missing evidence and disposition |
|---|---|---|
| H1: stock neighbour response | Raw capture, passive pair/reseat plan, no-neighbour analysis | ETP-002/004/005 unit/channel qualification and physical separation distributions; **unresolved** |
| H2: receiver LED interference | Baseline/nuisance regression, LED self-patterns and residual controls | ETP-004/006 LED conformance, shutdown and measured self-noise; **unresolved** |
| H3: visible LED pose fingerprints | Equal-total-load spatial patterns, coupling matrix/rank and load controls | Physical peer observations, equal-load reseats and held pairs; **unresolved** |
| H4: invisible post-frame traffic | Explicit refusal; ordinary LEDs or direct GPIO are separately gated alternatives | ETP-007 waveform/display conformance absent; **unavailable and unresolved** |
| H5: direct GPIO code recovery | Exact code vectors, wrong-code controls and output prerequisites | ETP-008 electrical/load checks, active driver/shutdown and coupling data; **unresolved** |
| H6: stable pose-dependent modes | Transparent identification, response volumes and nuisance tests | ETP-010–014 measured generalization across sessions/pairs; **unresolved** |
| H7: orientation with rejection | Synthetic templates, grouped splits, confusion/coverage and unknown | ETP-015 measured calibration and independent evaluation; **unresolved** |
| H8: IMU/RSSI temporal benefit | Cue/protocol fields, radio state and graph expiry; RSSI never distance | ETP-004/016 IMU bring-up and held-out temporal ablations; **unresolved** |

ETP-017 topology and visual integration are isolated downstream software.
ETP-018 replication has not occurred. The exact issue gates remain in the
normative roadmap; none is discharged by this table.

## Most valuable next measurement

Execute [FIRST-MEASUREMENT.md](FIRST-MEASUREMENT.md): identify one received unit,
complete its verification document, install a unit-bound experimental image as
an attended owner action, and collect three separately armed 30-second passive
baselines with full reseating. Resolve identity, transport, resets, invalid
channels and gross drift before adding a neighbour or increasing rate.

If baseline quality holds, stock neighbour/no-neighbour trials can test H1 with
controlled power/ground, orientation/offset labels, reseats and held-out board
pairs. Measured failure/generalization results determine escalation from stock
to removable electrodes, then an alignment fixture, then a custom board proposal.
Current software evidence justifies that measurement campaign; it does not yet
justify custom hardware or a physical self-assembly claim.
