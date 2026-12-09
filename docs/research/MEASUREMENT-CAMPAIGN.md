# First owner campaign: raw stock-board baseline

Status: Experimental / Draft / HOLD. This protocol is executable software and
a predeclared physical procedure. No run described here has been performed.
ETP-002 actual identity and ETP-004 board bring-up remain physically unverified.
This isolated raw-capture prototype prepares part of ETP-005; an attended passive
recording does not complete ETP-004's LED/IMU bring-up or the full ETP-005 channel
qualification. See [hardware verification](HARDWARE-VERIFICATION.md) and the
normative [experiment method](../../rag/04-experiment-method.md).

## What the first recording can answer

The most useful next measurement is a short passive run from verified GPIO1–7:
does the actual device return valid, changing raw counters without resets,
unreported loss or configuration ambiguity? The default is one whole seven-channel
scan each second for at most 30 seconds. Preserve the first three warmup scans
as invalid rather than discarding them. A nominal full run has at most 27 valid
samples per channel, often fewer after scheduling and transport effects.

This is enough to inspect basic channel health, gross noise, drift and recurring
failure. It cannot establish code recovery, spatial resolution, stable covariance
rank or an orientation classifier. Temporal autocorrelation further reduces the
effective sample count. A clean first trace allows a larger, transport-qualified
campaign; it does not pass H1 or any pose gate.

## Prepare the exact plan and record

Generate incomplete operator metadata and a deterministic declaration before
collecting data. Generation never opens a serial port or supplies invented data:

```sh
python -m host.esptelepathy_host.campaign template --output experiments/operator-plan.json
python -m host.esptelepathy_host.campaign plan --kind baseline --seed 173 --repeats 3 --board received-a --output experiments/baseline-declaration.json
```

Complete the empty plan fields with the real operator, supply and cable, USB
ground topology, table/material, ambient observations, nearby conductive objects
and hands, fixture identity and actual placement. If a thermometer/hygrometer is
not present, say `not measured`; do not invent a temperature or humidity. The
physical LED observation is `operator-observed-off`, `on` or `unknown`. Driver
state alone cannot fill that field. Record what the chosen transport is and any
expected console traffic. Keep the declaration immutable; use a new declaration
and record the reason for a changed design.

The actual-board attestation must already pass the checks in
[HARDWARE-VERIFICATION.md](HARDWARE-VERIFICATION.md). Build/flash identity and
attestation must agree. Physical flashing requires a separate attended owner
action; the acquisition command does not flash or reset boards intentionally.

## Attend one bounded recording

After the owner has authorized access, selected the correct physical port and
completed the plan, the parent acquisition command is:

```sh
python -m host.esptelepathy_host acquire --port COMx --attestation actual-board.json --plan experiments/operator-plan.json --output captures/baseline-a-01 --seconds 30 --operator-present
```

Use the actual device path on the owner's operating system. Acquisition needs
the documented optional serial dependency. Opening a serial port can cause
OS/driver-specific RTS/DTR transitions even when software requests inactive
lines; observe the board, retain startup console bytes, and restart with a new
session if a reset occurs. This caveat follows the
[pySerial API documentation](https://pyserial.readthedocs.io/en/latest/pyserial_api.html#serial.Serial.open).

The runtime control grammar is deliberately small:

```text
INFO
ARM <run_uuid> <session_uuid> <duration_ms 1000..30000> PRESENT
HEARTBEAT
ABORT
```

The host validates metadata before opening the port, uses `INFO` to compare the
actual MAC/profile, then explicitly arms a new session. It sends heartbeat at
least every 500 ms; the device lease is two seconds and cannot extend the total
run duration. A late heartbeat cannot resurrect an expired run. `ABORT` stops
passive acquisition. Remain present, retain the ability to disconnect power,
and stop immediately for reset/brownout, unexpected current/heat/light or a
wrong physical unit. Do not interact with unrelated serial devices.

Raw touch reads are not electrically inert: the capacitive peripheral charges
the verified touch channels as part of sensing. It remains a separately armed,
bounded operation. The command does not activate digital probe outputs, change
LED frames, start radio or configure the IMU.

The current stock transport is primary USB Serial/JTAG with a bounded installed
receive driver. The host retains a 115200 serial line setting for compatibility;
the planner's 8N1 UART budget is not native USB throughput evidence. The SDK VFS
does not acknowledge delivery of complete records. Keep 1 Hz until actual
record sizes, stalls, framing, sequence gaps and end-of-capture delivery have
been observed. A zero firmware queue-drop count does not establish lossless USB.

## Preserve and inspect everything

The acquisition directory retains original console bytes and extracted NDJSON,
including invalid records. A successfully validated immutable capture bundle is
under `output/dataset`. A failed or truncated recording remains a failure artifact
with its original bytes; do not trim it until it passes validation. Name a new
output directory for each attempt.

```sh
python -m host.esptelepathy_host validate-dataset captures/baseline-a-01/dataset
python -m host.esptelepathy_host analyse captures/baseline-a-01/dataset --output analysis/baseline-a-01.json
```

The analysis command selects the passive baseline path when no stimulus schedule
exists; its observability result remains `not_tested`. Inspect every channel's
raw trace, valid/invalid counts,
reason distribution, sequence gaps and declared losses, scan duration, scheduling
lateness, clock continuity, gross drift and noise. Retain warmup raw values for
debugging but exclude them from inference with an explicit reason. Neither null
smooth/proximity fields nor absent radio/IMU data are zero-valued measurements.

`scan_start_us` and `scan_end_us` bound the entire sequential one-shot scan.
Every channel shares this conservative window; channels are not simultaneous.
The envelope timestamp or UART arrival time is not a substitute for that window.
Later code analysis must reject windows that straddle a symbol transition or
whose alignment uncertainty is too large.

The whole-scan timeout is 100 ms and the per-channel hardware timeout is 20 ms.
The pinned SDK polls individual channels at RTOS tick boundaries, so a seven-channel
window can be tens of milliseconds even when its hardware FSM interval is 32 µs.
Inspect actual windows instead of treating the configuration interval as timing
ground truth. A nonzero `hardware_timeout_mask` invalidates the entire scan with
reason `measurement_timeout`, even if the SDK function returned success. Such a
run must be retained and diagnosed, not repaired with a wider unverified timeout.

## Repeat and introduce controls in order

Repeat the baseline with complete removal/reseating, with separate session IDs.
Keep hands, USB routes and nearby objects consistent during each run, then change
one nuisance variable in a deliberately labelled control. Preserve unfavorable
and failed runs. Compare distributions by whole session, not by treating adjacent
samples as independent repetitions.

Once raw acquisition and its transport budget are demonstrated, use the stock
two-board declaration:

```sh
python -m host.esptelepathy_host.campaign plan --kind stock-passive --seed 173 --repeats 3 --board received-a --board received-b --output experiments/stock-passive-declaration.json
```

Each reseating block brackets five randomized conditions with no-neighbour runs:
one unpowered neighbour and four powered-neighbour quarter turns. The initial
planned gap is 1 mm and offset zero. These are targets, not fabricated truth;
record actual measured gap, orientation, facing edges and offset from the fixture
or operator. Touch-accessible stock electrodes exist on one edge of the reference
board, not four. A negative condition on an uninstrumented edge does not prove
that every augmented geometry is impossible.

Use a separate declaration to sweep gap (for example 0.5, 1, 3 and 10 mm), signed
offset and facing edge after the first result. Do not electrically contact boards
or short pads. Power-source/USB-ground topology is a nuisance variable: a shared
host can create common-ground artefacts. Compare explicitly documented alternative
safe power arrangements without disconnecting protective grounds or defeating
isolation. Add a known insulated conductive target as a positive capacitance
control only under owner authorization; its failure distinguishes an insensitive
measurement chain from a stock-neighbour no-go.

An initial pair can assess feasibility. A project claim requires independent
physical units and held-out board pairs, plus held-out reseating sessions. Freeze
the final split and thresholds before final evaluation. Fields containing the
operator's geometry, board-pair label or intended stimulus identity must never
be used as unexplained predictors of pose.

## Active campaigns are declarations with unresolved prerequisites

`--kind led-self`, `led-permutations` and `coded-probe` create complete reproducible
software schedules with explicit blockers. They cannot be executed by passive
`ARM`. `led-self` investigates H2 on the receiver; `led-permutations` investigates
H3 using a neighbouring emitter. The spatial controls use four distinct patterns
with exactly the same RGB sum (128): uniform green 2, complementary checkerboards
at green 4, and a seeded half-filled frame at green 4. The off frame is separate.
Logical frame hashes, channel/row/column/quadrant loads and serial-transition counts
are retained. Those descriptors are hypotheses about interference covariates,
not measurements of emitted fields or current.

The coded declaration uses 32-symbol Hadamard rows 1 and 2 with 100 ms symbols;
wrong-code trials retain the correct-code analysis reference. An emitter-disabled
control has the same 3.2 s duration. Actual start timestamps and uncertainty stay
null until an authorized implementation measures them. Independent receiver-local
alignment is mandatory. Radio packet arrival is not exact emitter timing. PRBS7
seeds are cyclic shifts, so using another seed with a free lag search is not an
independent wrong-code control. Shuffle labels at whole-trial/session level while
preserving temporal structure.

Fast capture remains a real prerequisite: at seven channels and an assumed
900-byte NDJSON sample, 50 scans/s requires 315,000 bytes/s, versus 11,520 bytes/s
for 115200-baud 8N1 before overhead. The default 1 Hz stream needs 6,300 bytes/s
under that assumption. `campaign.serial_budget()` reports these planning values
without declaring the transport verified. Measure actual record lengths, stalls,
control overhead and losses before selecting faster native USB or a bounded
buffered acquisition design. Do not write a fast sampling interval into metadata
while the UART silently sets a different interval.

Active trials additionally need actual pin/load/pixel/polarity conformance,
measured electrical timing, conservative LED limits, a tested independent
shutdown/watchdog path and current/thermal observations. Five seconds is the
active software maximum, followed by at least ten seconds for operator reassessment
and longer if necessary. No current model proves safe temperature. Post-frame
WS2812 probes are always refused pending ETP-007/H4 conformance. Safe alternatives
are static low-load LED basis frames after ordinary LED qualification, or a
verified isolated direct GPIO/electrode path after its separate gates.

## Decision and concise operator checklist

Promote a physical hypothesis only with retained controls that survive reseating,
nuisance variables and held-out sessions/pairs. If neighbour and control
distributions do not generalize, report the measured condition-specific limit,
return unknown pose, and keep the physical issue open or close it only with the
normative negative-result evidence. A passing firmware build is not that evidence.

- Name, photograph and verify the actual unit; bind its MAC and exact profile hash.
- Complete real environment/fixture metadata and predeclare the trial.
- Confirm owned port, firmware identity, passive opt-in mode and an attended abort.
- Observe physical LED/power state; do not infer it from driver initialization.
- Capture at most 30 seconds with heartbeat and a new session/output path.
- Preserve original bytes, invalid records, loss and reset evidence.
- Validate, inspect raw channels, then repeat complete reseating controls.
- Escalate transport, neighbour or electrode tests only after the preceding evidence exists.
