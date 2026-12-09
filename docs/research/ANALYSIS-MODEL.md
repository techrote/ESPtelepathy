# Observability and rejecting pose analysis

**Experimental / Draft / HOLD.** This software contains no physical coupling recordings, measured pose model or four-edge sensing evidence. H1–H8 remain unresolved. A trustworthy noise baseline or negative observability result is useful without a pose classifier.

## Dependency and evidence boundary

| Roadmap work | Executable software | Physical prerequisite still missing |
|---|---|---|
| ETP-010 | No-code baseline, raw/normalised traces, drift, robust noise, PSD and supported channel covariance | Named-board noise campaign |
| ETP-011 | Independent-run effect sizes and no-neighbour analysis path | Stock-board, power and reseating measurements |
| ETP-013 | Local code regression, nuisance controls, wrong/shuffled codes and coupling spectrum | Actual probe feasibility and timing qualification |
| ETP-014 | Response volumes, missing-cell coverage and connected group splits | Calibrated physical response volume |
| ETP-015 | Transparent templates, frozen calibration, explicit rejection and held-out metrics | Measured calibration and independent replication |
| ETP-016 | No RF/IMU-only pose; unsupported transitions remain unknown | Evidence of incremental fusion value |

Only ETP-001 was merged at intake. The mission explicitly permits isolated later-stage software; it does not bypass physically gated issues. See [SURFACES-CONTRACT.md](SURFACES-CONTRACT.md), the [measurement contract](../../rag/03-measurement-contract.md), [experiment method](../../rag/04-experiment-method.md), and [analysis requirements](../../rag/06-analysis-and-pose.md).

## Passive baseline: no invented source code

Use `analyse_baseline(records)` for the first passive capture. It requires no stimulus schedule and reports per-channel baseline, linear drift in counts/second, variance, detrended standard deviation, MAD, outliers, raw/normalised traces and a Hann periodogram when sampling is regular. Missing samples remain invalid; they are not replaced with zero.

```python
from host.esptelepathy_host.telemetry import iter_capture
from host.esptelepathy_host.observability import analyse_baseline
report = analyse_baseline(list(iter_capture("capture.ndjson")))
```

The schema is `esptelepathy.baseline_analysis`, with signal status `not_tested`, detected false, and no features or pose transform. That is the expected result of a noise-floor capture. It cannot establish a neighbour's presence or absence.

Covariance uses exactly coincident local timestamps and publishes support counts; sequential channels are not silently synchronised. PSD refuses irregular/missing samples instead of interpolating them. Measured-derived analysis requires a named physical session. Synthetic session/timing provenance cannot be relabelled as measured.

## Attributable code analysis and time uncertainty

`analyse_capture(records, schedule, ...)` handles one receiver, boot session and run. Only local acquisition time, raw numeric samples and known source values enter extraction. Fixture pose, board/peer names, stimulus IDs and RF strength are excluded from predictive features.

Each schedule slot supplies local `t_us`, `actual_t_us`, `duration_us`, `uncertainty_us`, `clock_scope`, `modes`, `total_load`, `radio_active`. There are 1–8 source modes normalised to [-1,1]. Radio state is 0/1; aggregate RGB load is bounded. Physical analysis requires actual receiver-local times and uncertainty; ESP-NOW arrival is refused as a phase reference.

If a sample carries `scan_start_us` and `scan_end_us`, its whole acquisition interval must fit in one symbol after uncertainty guards. This includes the sequential whole-channel scan, not just the final timestamp. Samples crossing transitions are excluded and counted as unaligned. Slots may not overlap.

The transparent model is:

`raw = intercept + drift + total-load nuisance + radio nuisance + H * source-modes + residual`

Nuisance columns are normalised/orthogonalised; coefficients are numerical diagnostics, not calibrated current sensitivity. Constant/redundant nuisance columns are omitted. Source/nuisance collinearity refuses the fit. H is response in raw counts per normalised source unit.

Outputs include correct-code correlations, independent wrong-code correlations, seeded shuffled-code distributions, a maximum statistic across channels/modes, noise-normalised response strength, and singular/effective rank. Effective rank describes numeric response modes; it does not count physical LEDs or identify a coupling mechanism.

The local signal gate requires three supported channels, predeclared SNR/validity thresholds, a diagnostic permutation result and separation from wrong code. Its strongest status is `signal_in_this_capture`; physical_claim stays false. The common-ground fixture deliberately passes a code correlation test with no neighbour. Physical adjacency therefore still requires no-neighbour, power-source, reseat and held-out pair controls.

Permutation results are capture-level diagnostics. Time autocorrelation and repeated observations within one fixture placement require independent blocked replication. Bootstrap effect sizes should use independent run summaries, not raw samples treated as independent experiments.

## Synthetic assumptions and negative controls

Receiver sites lie on one edge at (-3.5, channel-4). Four hypothetical sources lie at (±2,±2), rotated and translated by the requested software pose. The illustrative response is proportional to gain/(1+0.12*squared_distance). This is an invented software test field, not a calibrated electrostatic model or a claim of four physical electrodes.

Independent seeded streams generate permuted Walsh source codes, noise, missing samples and board gains. A separate column varies total load; equal-load spatial permutations keep that total fixed. Source identities/seeds do not encode pose.

| Model | Assumption tested | Interpretation |
|---|---|---|
| spatial | Pose changes a hypothetical source-to-channel field | Exercises successful synthetic inference |
| null | No peer response | Unknown, no transform |
| total_load | Only global load is visible | Equal-load spatial permutations cannot identify pose |
| common_ground | Shared nuisance carries a code even without a neighbour | Correlation does not prove adjacency |
| orientation_alias | Rotation does not change raw readings | Orientation must stay unknown/ambiguous |
| board_fingerprint | Identity, not pose, changes the response | Held-out pairs expose memorisation |

The default model covers a left-facing receiving edge, quarter turns 0–3 and offsets -2,0,2 in software pixel pitches. Unsupported offsets/gaps/facing configurations are rejected, not interpolated. These units are not measured millimetres. Peer attribution comes from the synthetic schedule, not discovered physical identity.

## Dataset and split integrity

`build_response_sample(diagnostics, truth, metadata)` separates numeric features from independently supplied fixture truth/group labels. Version-1 sample/volume schemas whitelist touch/code coefficient names. Missing channels remain null. Mixed evidence, feature layouts/specifications, repeated IDs and non-finite values are rejected. Physical calibration remains false.

Analysis source_hashes are SHA-256 over canonical parsed record arrays, explicitly labelled with that hash kind. They differ from exact NDJSON file hashes in the parent capture manifest; the latter remain authoritative for byte preservation.

`split_response_volume(..., mode=("session", "pair", "board"))` unions connected leakage groups before allocation. Sessions spanning several pairs, shared physical boards and repeated raw source hashes cannot cross the requested partitions. Every split is session/run-disjoint. Fewer than three independent components fails explicitly rather than weakening the holdout.

Assignments use group identities and a frozen seed, never response values or pose labels. The complete source volume hash is sealed into the split. Coverage reports show missing pair/pose cells, exclusions and unsupported regions; no interpolation manufactures measurements.

## Rejection and score meaning

Templates are means of complete training vectors that passed the raw observability gate. Feature scales use within-class training residuals with a fixed floor. Only a disjoint calibration set selects the predeclared distance quantile and separation margin; final evaluation never selects thresholds.

Missing calibration classes or false accepts leave a model unqualified. Inference ignores truth/metadata and checks evidence, feature semantics, signal admission, missing-channel fraction, distance and competing-template margin. Every unknown/ambiguous result has no transform.

The confidence value is a diagnostic distance/margin/completeness score, not a probability. Topology must honour explicit acceptance and provenance. Real measured-derived models cannot publish a transform in this branch until the physical gates are implemented and reviewed.

Evaluation exposes confusion matrices, class balance, majority/chance baselines, coverage, false accepts, rejection counts, per-pair/environment metrics and score bins. Wilson intervals assume independent accepted samples; within-pair correlation can make them optimistic. Independent board-pair count is reported. No physical assurance follows from a small synthetic evaluation.

Feature ablations keep the group allocation frozen and compare all coefficients, one receiver channel and one source mode. Each subset has training-only templates and calibration-only rejection. The raw observability gate is held fixed, so these are conditional pose-feature ablations, not new presence experiments. No subset is automatically promoted from evaluation.

RSSI/IMU fields do not enter this baseline and cannot create an edge. Their incremental temporal value remains an ETP-016 measurement question.

## Reproduction and host laboratory

```python
from host.esptelepathy_host.inference import demo_pipeline
result = demo_pipeline(seed=99371, quarter_turns=0, offset=0, noise=4,
                       coupling=120, present=True, ambiguous=False,
                       source="sim-a", target="sim-b")
```

The laboratory loads an integrity-checked fixed synthetic model/qualification when bundled assets are present. Otherwise `build_demo_model()` reproduces the same seeded campaign. Interactive pose/noise controls never refit the model to the requested answer. Returned raw records, independent truth, traces, diagnosis, pose hypothesis and frozen evaluation expose the complete software path.

Synthetic default run and session UUIDs include the complete canonical configuration hash, simulation version, board identities, observation seed and independent schedule seed. Sample identities additionally include the resolved run and session. Identical arguments reproduce identical captures; changing an orientation, noise level, field model or schedule seed cannot silently reuse a default capture identity. Explicit run/session overrides remain available for intentional grouping. These identifiers never enter the predictive feature vector.

```sh
python tools/dev.py check
python -m unittest host.tests.test_analysis host.tests.test_response -v
```

Tests cover numerical regression/eigenvalue/PSD witnesses, no-code capture, malformed inputs, missing channels, full acquisition timing windows, wrong/shuffled/null/total-load/common-ground controls, aliasing, connected holdout leakage, truth/protocol injection, feature ablations and out-of-coverage rejection. Exact integrated CI is authoritative. Compilation and synthetic tests do not close physically gated issues.
