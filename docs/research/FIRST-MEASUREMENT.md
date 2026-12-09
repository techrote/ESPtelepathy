# First physical measurement: owner checklist

**Experimental / Draft / HOLD. No step below has been performed on hardware by
this project run.** The useful next result is a trustworthy raw baseline from
one identified received board. It is not a pose demonstration. ETP-002 actual
unit verification and ETP-004 LED/IMU bring-up remain unresolved; this isolated
passive prototype does not declare either issue complete.

## What to have ready

Use the actual received ESP32-S3 Matrix, its normal USB-C data cable, a stable
normal power source, a nonconductive support, a computer running Python 3.12,
and an operator who can see and disconnect the board. Firmware builds also need
Docker, or an activated exact ESP-IDF v6.1 environment using `--native`.
Record the supply, cable,
ground connections and nearby conductive objects. No second board, electrodes,
probe wires, changed GPIO bias or LED output are needed for this first run.

Read [the hardware checks](HARDWARE-VERIFICATION.md) and
[the complete campaign](MEASUREMENT-CAMPAIGN.md) first. Do not proceed on an
unidentified clone or a board with unexplained pin ownership, heating, damage,
reset or brownout. A reference schematic is not a received-unit inspection.

The stock reference admits touch on GPIO1–7 only. GPIO33–40 are digital pins;
GPIO8–14 are unavailable to this passive profile. GPIO19/20 remain reserved for
native USB. No driver is allowed to guess an unused pin. The stock board has no
verified four-edge electrode layout.

## Identify and document the unit

Give the board a durable physical label. Preserve front/back photographs,
supplier/revision information, actual dimensions and visible pin/chip markings
in an owner verification document. Record which GPIO1–7 ownership checks were
performed. See the pin table in the hardware guide; do not set unrelated LED,
GPIO output or memory-package verification flags merely to make a form pass.

The default diagnostic firmware reports its build identity. To obtain the unit's
efuse base MAC through `INFO`, an owner can separately build and install the
experimental profile **without an operator header**:

```sh
python tools/dev.py firmware-build --profile experimental
```

Flashing is an attended owner action outside this command. The unverified image
starts its bounded console transport and reports identity, but refuses `ARM` and
does not initialize touch, LED, GPIO probe or radio. Keep its
`ESPTELEPATHY_IDENTITY` and complete `ESPTELEPATHY_CAPABILITIES` output. The actual
MAC, logical board ID, physical label, reference-profile hash and verification
document hash must later agree; a USB device name is not sufficient identity.

Both build profiles select primary USB Serial/JTAG for stock USB-C input and
output. The experimental command loop installs bounded USB receive/transmit
buffers before enabling nonblocking input. An installation or console setup
failure refuses runtime startup. Native software tests exercise this integration;
the current head's pinned firmware builds are a separate CI gate. The received
unit's USB path remains unqualified until this campaign is run.

## Prepare an actual declaration and a passive plan

From the repository root, generate incomplete forms:

```sh
python -m host.esptelepathy_host attestation-template --board-id received-a --output experiments/actual-board-a.json
python -m host.esptelepathy_host campaign template --output experiments/operator-plan-a.json
python -m host.esptelepathy_host campaign plan --kind baseline --seed 173 --repeats 3 --board received-a --output experiments/baseline-declaration-a.json
```

The commands supply no physical observations. Complete the attestation with the
real unit label, actual MAC, checked GPIO1–7 ownership and exact relative
verification-file path/hash. Only a document containing actual observations can
be labelled `verified`/`measured`. Keep the proof at or below **8 MiB** for the
acquisition attachment limit, even though standalone board validation accepts
up to 10 MiB. Blank forms and invented verification fail the intended workflow.

Complete every required plan field: operator, power and USB ground arrangement,
surface, ambient observations, nearby objects/hands, fixture ID and actual
placement. Record temperature or humidity as `not measured` when no instrument
is present. Set neighbour presence false for this baseline. Record the actual
observed light state as `operator-observed-off`, `on` or `unknown`.

The runtime's `led_state: not_initialized` does **not** mean the LEDs are dark:
a WS2812 frame can remain latched across an MCU reset. Do not call a lit or
unknown board an LED-off control. Stop and resolve unexpected light using the
separately authorized board bring-up procedure; this capture command will not
write a blank frame. `radio_state: not_started` describes this firmware's radio,
not the surrounding RF environment.

After real verification, generate the unit-specific ignored header and rebuild:

```sh
python -m host.esptelepathy_host export-profile experiments/actual-board-a.json --output firmware/main/operator_profile.h
python tools/dev.py firmware-build --profile experimental
python -m pip install -r host/requirements-acquire.txt
```

The optional acquisition dependency is pinned to pySerial 3.5. Simulation and
analysis need no third-party runtime package. Retain build commit, ELF and
configuration hashes. The header binds this build to the declared physical unit;
never redistribute it as a generic stock image. Installation remains a separate,
attended owner operation. No repository command flashes a board automatically.

## Record one bounded trial

Select the actual board's port, close other monitors and remain present. Replace
the placeholder port below; it is not a device discovery command:

```sh
python -m host.esptelepathy_host acquire --port COMx --attestation experiments/actual-board-a.json --plan experiments/operator-plan-a.json --output captures/baseline-a-01 --seconds 30 --operator-present
```

On Linux or macOS use the verified device path instead. The host checks all
metadata before opening the port, snapshots the exact validated input files,
requests `INFO`, compares the actual identities, and sends one explicit `ARM`.
RTS/DTR are requested inactive before opening; OS/driver transitions remain
possible. Observe any restart and retain its bytes. Do not silently resume a
reset trial under the old identity.

The runtime schedules one sequential seven-channel scan per second. A delayed
slot can make actual start intervals shorter; timestamps and missed slots are
retained rather than inferred from the nominal rate. The
first three warmup scans remain in raw data with invalid status. A nominal full
30-second trial has at most 27 valid samples per channel, often fewer after
startup, scheduling or driver effects. Each sample records the conservative
whole-scan start/end interval; channel measurements are not simultaneous.
Smooth/benchmark/proximity modes absent from this initial raw configuration are
null, not fabricated zeros.

The host sends a heartbeat about every 500 ms. The firmware has a two-second
lease and a fixed maximum 30-second arm duration; heartbeats cannot extend it.
Ctrl-C requests `ABORT` and preserves received bytes. If the host or cable fails,
the passive lease expires. Keep an immediate power-disconnect option and stop
for abnormal heat, light, current indication, resets or the wrong unit. Passive
touch sensing itself charges verified sensing channels; it is not electrically
inert even though no digital probe, LED, radio or IMU operation is started.

## Check the record before repeating

The output retains `console.bin`, `telemetry.ndjson`, `acquisition.json` and exact
operator input snapshots. A structurally valid raw dataset is additionally sealed
under `dataset/`. An incomplete or lossy trial can be preserved with an exclusion;
it cannot become a successful trial by trimming damaged bytes. Invalid/truncated
capture bytes remain available without admission as a valid dataset.

```sh
python -m host.esptelepathy_host validate-dataset captures/baseline-a-01/dataset
python -m host.esptelepathy_host analyse captures/baseline-a-01/dataset --output captures/baseline-a-01/analysis.json
```

Inspect raw traces, per-channel validity/reasons, warmup values, missed scans,
sequence gaps, declared loss, transport drops, scan durations and timing
regression. The acquisition success flag requires samples, a duration-complete
end, complete framing and no observed loss. It does not certify useful sensor
data or physical observability. A valid raw dataset may intentionally contain
failed samples or an excluded attempt.

The SDK console VFS does not acknowledge complete delivery of every emitted
record. A successful firmware queue/write is not proof that USB delivered it.
Sequence/framing/end checks are therefore mandatory; a zero firmware drop
counter alone is insufficient. This first run must establish the actual console
budget before increasing sample rate. The campaign planner's 115200-baud 8N1
calculation is a UART planning comparison, not a throughput measurement or speed
limit for native USB Serial/JTAG.

Because this plan contains no coded stimulus schedule, analysis returns passive
baseline diagnostics and observability `not_tested`. At 1 Hz the result can expose
gross drift, noise or channel failures. It cannot qualify fast interference,
code-phase recovery, stable coupling rank or orientation.

Complete three separately armed 30-second attempts with a full physical reseat
between them, using new output directories and updated actual fixture notes.
Record failed attempts too. Never execute a hidden loop of physical trials.

## Decision after the first three attempts

If identity, transport or channel validity is inconsistent, stop progression and
retain all failure records. The next action is to resolve that measured failure,
not fit a pose model. If the baseline is reproducible, review it under ETP-002,
ETP-004 and ETP-005 before expanding the acquisition settings or claiming those
issues complete.

The next planned comparison is the stock passive neighbour/no-neighbour campaign
in [MEASUREMENT-CAMPAIGN.md](MEASUREMENT-CAMPAIGN.md): randomized conditions,
independent reseats, separately labelled gaps/offsets/orientations, identical
power/ground arrangements and held-out named board pairs. Establish repeatable
signal separation before any pose experiment. A non-generalizing result should
remain unknown and can justify a quantified stock no-go only after the normative
controls have actually been measured.

Removable electrode drawings in [ELECTRODE-FIXTURES.md](ELECTRODE-FIXTURES.md) are
hypotheses for a later authorized stage. Do not attach them during the stock
baseline. Active LED/GPIO adapters and post-frame chain probes remain unavailable
pending their physical and shutdown gates. No custom board is justified by the
current software-only evidence.
