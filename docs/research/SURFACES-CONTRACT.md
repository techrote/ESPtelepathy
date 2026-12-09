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

The four classifications remain distinct across the system. Immutable raw
datasets admit `measured`, `simulated` and `hypothesis`; a `derived` report cannot
be relabelled as a new raw capture. Derived analysis references the validated
measured manifest/raw identities. Simulated model provenance cannot be promoted
by changing one evidence field. Missing data or absent hardware is not a measured
negative result.

Each acquired session binds logical board ID, physical unit ID, actual efuse
MAC, canonical reference-profile hash, actual verification-document hash and
full firmware/configuration identity. Host INFO and session comparisons use the
same declaration. The exact validated attestation, plan and proof bytes are
sealed before port access. A new ARM receives new run/session UUIDs; a reboot or
clock restart cannot continue an earlier identity.

Actual acquisition snapshots host software identity before port access.
Standalone analysis records its execution software separately from raw source
identity. Replay summaries likewise name the verifying software without changing
the canonical saved scientific result. Extracted packages verify bounded hashes
of all manifest-listed payloads before reporting clean source; changed or missing
files report dirty/unverified. This is consistency with a declared manifest,
not independent publisher authentication.

Primary files must be regular files under the bundle. Manifest, schedule and
raw limits are 1 MiB, 2 MiB and 128 MiB respectively; the attended recorder is
bounded to 8 MiB. Hash verification covers the actual parsed byte snapshots and
stream, not an earlier file read that can subsequently change. The integrated
analysis limit is 200,000 actual streamed records; a forged declared count cannot
weaken it. Strict JSON rejects duplicate keys, nonfinite values, overlong numeric
tokens, truncation and excessive depth/arrays. Invalid raw bytes are retained as
failure evidence rather than repaired invisibly.

Local `t_us` is not a shared clock. Sequential channel scans carry their whole
start/end interval. Coded analysis admits a sample only when that full interval
fits within one receiver-local symbol after timing uncertainty guards. Radio
arrival time, USB receipt time and fixture labels cannot supply phase or pose
ground truth. No measured shared-clock accuracy is claimed.

## Passive transport and completion

Both profiles select primary USB Serial/JTAG. Experimental startup installs
bounded 256-byte RX/TX driver buffers before nonblocking stdin, with failure
refusal. Raw telemetry uses a separate fixed eight-record queue; enqueue success
is not physical delivery confirmation. The pinned SDK VFS may drop output while
its write reports success. Firmware queue-drop counts do not measure that lower
transport boundary; host framing, sequence and capture-end checks are essential.

Acquisition success requires at least one touch record, `duration_complete`, no
incomplete tail, no invalid record and no observed sequence/declared/transport
loss. Sensor validity and experimental usefulness remain separate. Failed but
structurally valid trials may be sealed with explicit exclusions; corrupt or
truncated bytes cannot become an admitted raw dataset. USB throughput, timing
and actual sensor quality must be established by an attended owner campaign.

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

The current estimator can publish transforms only from a qualified explicit
synthetic model. Physical-derived inputs return unknown until the normative
measurement/calibration gates exist. The topology solver consumes declared
observations and verifies consistency, not their physical truth or peer
authentication. Manually configured fault fixtures remain labelled separately
from inferred simulated relations. Consistent simulated effects prove software
integration only.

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
