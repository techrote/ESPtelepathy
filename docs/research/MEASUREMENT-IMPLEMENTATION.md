# Measurement substrate: implementation and admitted evidence

Status: Experimental / Draft / HOLD. This cross-cutting software checkpoint
contains dependency-ready portions of ETP-002/003/004 and isolated later stimulus
algorithms. The original roadmap's physical acceptance gates remain open.

## Firmware seams

| Component | Working software | Physical boundary |
|---|---|---|
| `board` | Generates the C reference constants from the same hashed JSON used by Python; validates claims, MAC syntax, verified masks, LED maps and lowered limits. | Reference defaults are unverified. Runtime must compare actual efuse MAC before arm. |
| `experiment` | Explicit operator arm, fixed total deadline, bounded heartbeat lease, overflow/regression rejection, abort and no automatic re-arm. | It is a caller-polled guard. It cannot independently stop a stalled active-output task. |
| `touch_rx` | Actual ESP-IDF v6.1 controller/channel allocation and one-shot reads, portable sample/config logic, validity and timing windows. | Actual GPIO1–7 ownership and an armed passive session are required before hardware initialization. |
| `led_matrix` | Portable deterministic 64-pixel patterns, strict brightness rejection, logical load summaries and verified-permutation GRB packing. | No active LED runtime/driver is enabled. Physical pixel order, polarity, timing and shutdown remain gated. |
| `gpio_probe` | Portable PRBS7, Hadamard32 and balanced seeded code generation; pin/duration/load validation. | No active GPIO output path is enabled. Package/load/shutdown/timing verification is missing. Post-frame LED probes are refused. |

The passive application supplied by the parent owns serial control, session
identity, telemetry serialization, transport and final cleanup. Driver objects
are zero-initialized. `etp_touch_idf_open` validates the named profile/config and
the guard's exact allowed touch mask before allocating one controller and at most
seven channels. Scan loops allocate no heap memory. Failed initialization or
failed scans close their resources and invalidate the current arm; new hardware
work requires a new explicit operator arm.

`etp_touch_idf_scan` receives the requested schedule time and returns bounded
`etp_touch_sample_t` records plus an explicit status. It triggers one whole scan,
then reads the quiescent channel data. The raw reading is always requested.
Smooth and benchmark are available only when filtering is enabled. Proximity
is available only for a channel with a fresh proximity-completion callback during
that scan; a retained cached proximity counter is not relabelled as fresh data.
An unavailable field becomes null in telemetry through the availability mask.
On a proximity-enabled channel, the V2 benchmark register holds accumulation;
the normal `benchmark` field is therefore null even when filtering is enabled.
The completed accumulation is published only as fresh `proximity` data. Cleanup
explicitly deregisters proximity before deleting channels using the documented
NULL configuration path; it does not rely on the pinned SDK's per-channel
proximity cleanup ordering. Optional denoise changes the hardware raw counter
by internal subtraction; its enabled flag and full configuration must remain
with the data. The default first campaign disables both features.

The one-shot window is `scan_start_us` through `scan_end_us` on the device-local
monotonic timer. It is a conservative common window across sequential channels.
Warmup values, driver failures, timeout, abort and late sampling remain visible.
The caller must also preserve time spent serializing/transmitting and skipped
schedule opportunities; no assumption of equally spaced received records is
justified by a requested interval.

## Exact default measurement preset

The default whole scan period is 1,000,000 µs to fit the initial transport plan.
The portable validator admits 10,000–1,000,000 µs for later independently qualified
transports; admission is not a throughput measurement. Other defaults are channel
mask `0xfe`, charge count 128, hardware FSM interval 32 µs, whole-scan driver
timeout 100 ms, per-channel hardware measurement timeout 20,000 µs, charge speed 3,
three retained-invalid warmup scans, and no filtering,
denoise or proximity accumulation.

The pinned SDK's one-shot implementation explicitly loops over registered channels
and polls measurement completion with `vTaskDelay(1)`. With the SDK's default
100 Hz FreeRTOS tick, seven channels can incur approximately 70 ms of polling
latency. The hardware's 32 µs FSM interval is therefore not an actual inter-channel
timestamp. The earlier 20 ms whole-scan default was corrected after source review.
Record the actual RTOS tick period and scan start/end bounds; faster sampling is
unqualified until those measurements and transport budgets support it. Three
warmup scans are a declared exclusion policy, not a measured settling guarantee.

The same SDK can return `ESP_OK` after its per-channel hardware timeout handler
forces a measurement to finish. The adapter consequently registers `on_timeout`
unconditionally, including when proximity is disabled. `hardware_timeout_mask`
preserves the affected channel bits. All records in that shared scan window are
invalid with `measurement_timeout`, raw values remain retained, and acquisition
stops. `driver_error` retains the actual SDK return/read error, which can be zero
in this hardware-timeout case; API success is not a validity test.

These behaviors are visible in the pinned
[common one-shot implementation](https://github.com/espressif/esp-idf/blob/v6.1/components/esp_driver_touch_sens/common/touch_sens_common.c),
[V2 interrupt handler](https://github.com/espressif/esp-idf/blob/v6.1/components/esp_driver_touch_sens/hw_ver2/touch_version_specific.c)
and [FreeRTOS default](https://github.com/espressif/esp-idf/blob/v6.1/components/freertos/Kconfig).

The IDF v6.1 sample preset uses 0.5 V and 2.2 V charge limits and initial low
charge state. Driver defaults also define idle ground connection, self-bias and
power-on wait. Optional denoise uses charge speed 3, the SDK's 10 pF reference
enum and four-bit resolution; the SDK describes that enum's nominal reference
as 10.6 pF. Optional filtering uses the pinned SDK default macro. These are
configuration identities, not experimentally optimal settings. The full config
and pinned driver version belong in each session record.

ESP-IDF v6.1 source is authoritative for API/macro interpretation:
[touch_sens.h](https://github.com/espressif/esp-idf/blob/v6.1/components/esp_driver_touch_sens/include/driver/touch_sens.h)
and [the S3 API guide](https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-reference/peripherals/cap_touch_sens.html).
This implementation uses the new `driver/touch_sens.h` API, not the legacy
`touch_pad` driver. The actual acquisition's sensitivity and timing remain to be
measured on a received board.

## Deterministic stimulus software

Host `stimulus.py` and portable C generate the same bytes for off, uniform,
checkerboard, row, column, quadrant, sparse, seeded-half and diagonal frames.
All frames have exactly 64 logical pixels; maximum component 8 and total RGB
512 are hard failures rather than silent clipping. RGB content hashes use the
192 logical RGB bytes. GRB packing requires a complete explicit 64-index
permutation. Summary transition counts are for the logical identity-map stream;
they are not a measured physical DIN waveform and depend on mapping.

The code generators return exact binary waveforms. PRBS7 has 127 symbols and a
nonzero seven-bit seed. Non-DC Hadamard32 rows have 32 symbols; row zero is refused
as a coded channel. Balanced128 shuffles exactly 64 ones and 64 zeros using a
specified xorshift32/Fisher–Yates implementation. Code IDs hash actual symbols,
so a changed unused seed cannot pretend to define a different waveform.
PRBS seed changes are phase shifts and require fixed independent alignment for
wrong-code controls. None of these algorithms establishes physical coupling.

## Qualification performed

The measurement-only checkpoint `c77eb60d3e6d45d523568d828de409413f0a1ea9`
passed `python tools/dev.py check` with 44 host tests, including 20 new
measurement/stimulus/campaign tests plus the 24-test
identity/telemetry base. Native C seams compile with C11, `-Wall -Wextra -Werror
-pedantic` and undefined-behavior sanitizer. Evidence from these tests is software
simulation, never a physical recording.

Specific risk checks include:

- GPIO14/33 touch refusal, unverified actual-board/MAC/pin refusal, missing output
  load/package checks, unsupported post-frame mode and incomplete LED maps.
- Fixed duration, lease expiry, time regression, timestamp overflow and abort;
  failure cannot silently reopen under the same arm.
- Raw warmup, unavailable modes, read/scan failure and shared acquisition windows.
- Thirteen IDF setup failure positions with allocation cleanup; pre/post-enable
  lease expiry, fresh proximity completion only, hardware timeout despite API
  success, whole-scan timeout cleanup and aborted acquisition.
- C/Python equivalence for nine frame families and five code families, strict
  brightness, PRBS period/balance, Hadamard orthogonality and code identity.
- Reproducible reseating order and campaign hashes, equal-load controls,
  wrong-code independence, UART budget, incomplete operator forms, refusal to
  overwrite artifacts, and explicit fixture scale/geometry.

The fake IDF seam deliberately exercises logic without a device. Actual pinned
SDK compilation is a separate CI gate on the parent integrated commit; use that
commit's workflow/artifact identity, not this prose, to identify a firmware binary.
No local Docker toolchain or physical board is assumed by the native tests.

Integrated runtime qualification additionally includes nine tests in
`host/tests/test_capture_runtime.py`, using actual runtime/telemetry source with
synthetic SDK, console, clock, queue and raw-driver boundaries. They check
complete INFO/session identity, generated-header and MAC refusals, both timeout
scopes, strict decimal duration syntax, warmup/late/loss reporting, full-queue
shutdown, heartbeat and duration expiry, abort and malformed commands. The
diagnostic configuration also links without any hardware implementation.
Every emitted test record is labelled `simulated`. See
[the native runtime boundary](../../host/tests/native_runtime/README.md).
Use the integrated commit's qualification result for the full current test count.

## Hypothesis disposition

| Hypothesis | Software prepared | Physical disposition |
|---|---|---|
| H1 stock neighbour response | Raw capture, negative/reseating controls and stock pair declaration. | Unresolved: no named physical capture. |
| H2 receiver LED interference | Raw baseline, deterministic LED self-patterns and nuisance descriptors. | Unresolved: ordinary LED conformance and active shutdown/runtime missing. |
| H3 spatial LED fingerprints | Equal-total-load self/peer separation and exact pattern IDs. | Unresolved: no peer-field measurement; brightness artefact remains a primary alternative. |
| H4 invisible post-frame serial traffic | Explicit refusal and alternatives. | Unresolved and unavailable: no chain conformance evidence. |
| H5 direct GPIO code recovery | Exact codes, independent wrong-code declaration and output prerequisites. | Unresolved: no active physical driver enabled or electrical coupling evidence. |
| H6/H7 rank and pose | Raw data/timing contracts ready for independent analysis. | Unresolved: synthetic inference cannot calibrate a received board. |
| H8 IMU/RSSI aid | Sensor/radio absence is explicit; complementary-cue contract retained. | Unresolved: this substrate does not initialize or measure those cues. |

The next measurement is the attended, verified-unit passive baseline in
[MEASUREMENT-CAMPAIGN.md](MEASUREMENT-CAMPAIGN.md). A reproducible negative result
remains an acceptable eventual outcome. No firmware build, code vector or
hypothetical four-strip drawing is counted as a physical gate passing.
