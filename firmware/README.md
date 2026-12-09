# ESP32-S3 firmware — experimental research

**Draft / HOLD. No physical hypothesis is qualified by a successful build.**
ESP-IDF v6.1 and target ESP32-S3 are pinned in `../toolchain/versions.env`.

## Build profiles

From the repository root:

```sh
python tools/dev.py firmware-build
python tools/dev.py firmware-build --profile experimental
```

Both use the official `espressif/idf:v6.1` image. An active exact native SDK can
use `--native`; other versions are refused. Commands build and do not flash.
Generated configurations and build directories are separate per profile.

| Profile | Startup behavior | Hardware boundary |
|---|---|---|
| Diagnostic, default | Build identity and capability summary | No touch, LED, probe or radio driver |
| Experimental | Bounded primary USB command transport and complete INFO | Starts disarmed; touch requires actual-unit profile, matching MAC and attended ARM |

Experimental builds compile `ETP_PASSIVE_CAPTURE` and the separately gated
ESP-NOW adapter. Passive main never starts radio. The command transport installs
explicit 256-byte RX/TX USB Serial/JTAG buffers, selects the driver-backed VFS,
then enables nonblocking input. Setup failure refuses startup. Both profiles
select primary native USB console; secondary USB logs alone cannot receive
commands. GPIO19/20 remain USB-owned.

## Identity and capture

Boot emits `ESPTELEPATHY_IDENTITY` JSON: project/version, full Git SHA, compiled
ESP-IDF, target, telemetry schema version 1, generated configuration SHA-256,
ELF SHA-256 and compile time. The ETP-001 marker remains parseable. Experimental
INFO adds actual efuse MAC, logical/physical IDs, reference/verification hashes,
pin capability and explicit unavailable modes.

Raw sessions preserve those identities, local monotonic timing, configuration,
sequence and validity. The initial passive preset scans GPIO1–7 sequentially at
1 Hz, retains three warmup scans as invalid and records whole-scan windows.
Whole-scan and per-channel hardware timeouts are distinct; SDK success cannot
hide a hardware timeout flag.

```text
INFO
ARM <run_uuid> <session_uuid> <duration_ms 1000..30000> PRESENT
HEARTBEAT
ABORT
```

Duration is strict unsigned decimal. ARM requires the named unit's ignored
`main/operator_profile.h`, matching embedded reference/proof hashes and actual
MAC, and verified pin claims. The host validates the proof document before
export/acquisition; the MCU checks its embedded declaration, not the proof file.
A two-second live lease cannot extend the fixed 30-second maximum. A nonblocking
command loop and separate bounded eight-record TX queue preserve responsiveness.

USB VFS writes do not acknowledge delivery of complete records. Queue drop
counts cover their own boundary; zero does not prove USB lost no bytes. Host
sequence/framing/end checks and actual throughput qualification remain mandatory.
See [the first owner checklist](../docs/research/FIRST-MEASUREMENT.md).

## Unavailable physical behavior

There is no physical LED output driver, enabled direct GPIO waveform adapter or
QMI8658C driver in this slice. Portable patterns, codes and effect kernels work,
while active execution requires electrical, mapping, current, thermal and
independent shutdown qualification. Post-frame WS2812 probes always refuse.
An uninitialized LED driver does not establish darkness; previously latched
light must be observed by the owner.

The future active-frame policy allows at most 8/255 per RGB component and a total
sum of 512, for at most five seconds. These ceilings are not measured current or
temperature guarantees. Browser preview bounds are separate: hardware output
would need verified mapping and the stricter physical guard.

Native tests compile actual runtime/driver/control source with simulated SDK
seams. Exact-head CI builds both profiles against IDF v6.1. Neither is an actual
received physical board test. See [component status](components/README.md).
