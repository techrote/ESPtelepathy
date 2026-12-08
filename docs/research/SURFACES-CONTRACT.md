# Self-assembling surfaces experimental integration contract

Status: Experimental / Draft / HOLD. No issue closure or physical gate promotion.

Intake main is `cfe285fc62cdb644e25eccb87cc72bafed9cc1d6`, merged ETP-001
([PR #21](https://github.com/techrote/ESPtelepathy/pull/21)). Issues #3–19,
ETP-002 through ETP-018, were open at intake. ETP-002/003 software is dependency
ready. Later components are isolated experimental prototypes: their prerequisite
physical campaigns have not happened. This branch does not bypass that ladder.

## Capture contract

`host/esptelepathy_host/telemetry.py` implements version 1. Every UTF-8 NDJSON
record has `schema: esptelepathy.capture`, `schema_version: 1`, a known `record`
family, `evidence`, canonical run/session UUIDs, `board_id`, uint32 `seq`, uint64
local monotonic `t_us`, nullable `stimulus_id`, and a family `data` object.
Unknown additive fields survive validation; unknown versions/families fail.
Each board/session starts with identity and full configuration declarations.
Unavailable sensor modes use null; invalid samples are retained with reasons.
Sequence wrap is modulo 2^32; duplicate, stale and half-range ambiguous records
are rejected. Clock restart needs a new session UUID. Gaps, declared losses and
cumulative transport drops are reported separately, without double counting.

Families are session, touch_sample, led_state, led_tx, gpio_probe, espnow_rx,
espnow_tx, imu_sample, pose_truth and event. LED RGB content IDs are SHA-256 over
192 RGB bytes in logical pixel order; definition must precede references.

`manifest.json` records firmware/config, named boards and verification state,
environment/fixture/operator/protocol, stimulus seed and schedule hash, exact
raw capture hashes/bytes/record counts, analysis command/config and exclusions.
Simulations additionally name their model, seed and assumptions. Raw captures
remain immutable; derived reports are separate files. Computation on synthetic
records remains `simulated`; only computation on measured data is `derived`.

## Pose and topology contract

Explicit hypotheses contain source/target, status (accepted/unknown/ambiguous/
rejected), evidence, confidence, t_us, ttl_us, transform, reason and support.
Confidence is a diagnostic score unless empirical calibration is documented.
Transforms map target local pixels to source coordinates: rotate quarter turns
about the tile center (3.5,3.5), then translate tile centers by dx,dy in pixel
pitches. Aligned adjacent centers are 8 apart. Mirrors and unsupported partial
overlaps are rejected. Radio reachability never creates a physical edge.
Unknown output has no transform; provenance and a clock scope are mandatory.
Contradictory connected components are quarantined rather than repaired by
silently selecting a convenient edge. Disconnected components remain separate.

## Ownership and hardware boundary

Parent owns capture/evidence/timing contracts, telemetry firmware, main/runtime,
CLI/build/CI, integrated replay and independent negative controls. Exactly three
specialists own measurement, analysis and topology/effects respectively. Their
source checkpoints are integrated independently; no nested agents are used.

Default firmware is diagnostic and initializes no touch, LED, GPIO probe or
radio. Operator-authorized acquisition needs a named actual-board attestation,
matching MAC, verified pin claims, bounded duration and a live abort/heartbeat.
Reference pin maps never grant physical permission. Post-frame WS2812 probing
is refused until ETP-007 physical conformance evidence exists. No hardware is
flashed or excited during this cloud/software mission.

## Recovery note

An environment reconnect cleared temporary storage during early implementation.
Source was reconstructed from recorded edits and is now committed on the
workspace. The initial unpushed local checkpoint IDs are superseded; published
source/build identities are recorded by subsequent commits and CI artifacts.
