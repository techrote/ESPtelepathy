# Firmware component boundaries

**Experimental / Draft / HOLD.** Only ETP-001 was merged at intake. These isolated
components prepare later work; their physical gates remain open. Reference facts
never substitute for actual-unit verification.

| Component | Implemented software | Owning roadmap / outstanding gate |
|---|---|---|
| `board` | Reference generation, identity, pin claims, MAC/proof checks and refusal | ETP-002 received-unit verification |
| `telemetry` | Bounded JSON/NDJSON, versioned identity, sequences and queue-loss counts | ETP-003 actual transport qualification |
| `touch_rx` | Portable acquisition and IDF6.1 driver; optional modes, timeout/lease cleanup | ETP-005 after ETP-002–004; actual channel qualification |
| `led_matrix` | Exact frame families, logical mapping and brightness/load guard | ETP-004/006 physical LED output, mapping and shutdown absent |
| `gpio_probe` | PRBS/Hadamard/balanced codes and output prerequisites | ETP-008 active adapter and electrical qualification absent |
| `experiment` | Fixed duration, heartbeat, pin/active-mode guards and abort | Owner authorization and independent shutdown required |
| `espnow_link` | C wire codec and separate bounded IDF adapter | ETP-009 actual RF/clock/quiet qualification |
| `scheduler` | Declared slots, all-peer ACKs, clock uncertainty, quiet guards and missed slots | Actual timing and local RF settling absent |
| `surface` | Integer wave/particle/weave kernels matching host/browser | ETP-017 follows physical inference; no physical LED routing |
| `imu` | Not implemented; telemetry/cue fields reserved | ETP-004 QMI8658C and ETP-016 temporal evaluation |
| `led_probe` | No physical implementation; post-frame mode refused | ETP-007 chain conformance absent |

`main/etp_capture_runtime.c` integrates explicitly armed passive capture only.
Radio reachability creates no physical neighbour; packets cannot authorize touch,
LED or GPIO excitation. Test seams are simulated. Source/build identity must
accompany every result. A pin map, drawing or passing compiler cannot become
measured evidence. See [the integration contract](../../docs/research/SURFACES-CONTRACT.md).
