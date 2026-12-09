# Surface laboratory software qualification

Disposition: **Experimental / Draft / HOLD**. Evidence: **simulated** and software test results. No hardware was connected, flashed, driven or physically measured.

## Integrated browser qualification

The complete browser workflow passed on exact clean source **`5e939278f74214b8d3d088ec3faebdc081eae4b7`**. The [machine-readable record](artifacts/browser-qualification-5e93927.json) preserves the 16 interaction results and SHA-256 identities of the 14 relevant source/model files.

The checks covered the initial pair, target quarter-turn, actual pointer drag to open a gap, reassembly, ribbon, rotated corner, offsets, separated peer, rotating loop and contradictory loop. Additional controls covered peer removal/restoration, zero coupling, orientation aliasing, all seven missing channels (672 invalid samples retained), and expired observations. The 1,669,215-byte browser download was uploaded and reproduced exactly; altering one raw sample was rejected with a content-hash mismatch. The 390-pixel layout had no horizontal document overflow.

The successful run had no JavaScript page errors or failed requests. Assembly and replay stages used two fresh browser contexts. Two preceding attempts suffered renderer crashes while shared storage and memory were constrained; their cause was not established. Sampled JavaScript heap during the successful run ranged from 3,135,228 to 7,032,976 bytes. These samples are diagnostics, not a general performance qualification.

The final loop and contradiction screenshots were inspected successfully, but an executor reset removed their temporary files before they could be checkpointed. The earlier committed screenshot below is retained and explicitly scoped to its original source. The final interaction results survived the reset and are preserved in the linked record. No physical evidence or hardware result was lost or inferred.

## Earlier qualified source

Laboratory checkpoint: `e230c36b35bf23bcd2ee591b7507f42c3b79df1e`, including analysis implementation `4b76dffb5e9cc49b9e1cd74cbb687ea011da4b2c`. Parent integration must qualify subsequent source and model assets separately.

The preceding tree `dbb5602eeefa0a7c75cbc3121d70d35ca5e6f85a` passed `python tools/dev.py check`: RAG validation, Ruff 0.16.7 and **95 tests**, no skips, in 18.259 seconds. Portable C used C11 with `-Wall -Wextra -Werror -pedantic -O2`. Tests cover codec parity, corrupt packets, identity, sequence wrap, loss, retired boot replay, bounded capacity, clock regression, quiet scheduling, cycle/slot/overlap rejection, evidence separation and visual fallback. Integer kernel parity covers C/Python and JavaScript/Python.

The final frontend-only repair preserves exact response JSON for download and uploads file text unchanged. Browser replay caught the original defect: JavaScript reserialization changed integral floating point representations and invalidated the hash. The repaired browser path and JavaScript/Python kernel parity passed.

## Executed scenarios

Every ordinary pair follows raw synthetic acquisition, observability checks and frozen inference. Fixture truth configures the simulator and is excluded from estimator features.

| Scenario | Tiles | Admitted links | Unresolved links | Condition |
| --- | ---: | ---: | ---: | --- |
| Pair | 2 | 1 | 0 | One left-edge model seam |
| Ribbon | 3 | 2 | 0 | Repeated seam |
| Rotated corner | 3 | 2 | 0 | Quarter-turn orientation |
| Rotating loop | 4 | 4 | 0 | Consistent closed cycle |
| Offset seams | 3 | 2 | 0 | Calibrated +2 and -2 pixel offsets |
| Separated peer | 3 | 1 | 1 | Radio presence does not create adjacency |
| Contradictory loop | 4 | 0 | 4 | Explicit observation fault; component quarantined |

The contradiction case retains original signal inference separately and deliberately corrupts explicit simulated transforms. It is a graph robustness fixture, not normal estimator output.

## Actual browser checks

The shipped assets ran through a local loopback HTTP server and an installed Chromium headless browser.

- Pair accepted; rotating loop admitted four links; contradictory loop admitted none.
- Full replay: **1,638,766 bytes** downloaded and uploaded, then raw signals, analysis and topology reproduced exactly.
- Removed peer: no seam. Restored peer: seam returned.
- Coupling zero: unknown after observability/control failure.
- Observation age 1,000 ms: stale link rejected, independent local frames restored.
- At 390-pixel viewport width there was no horizontal document overflow.
- No JavaScript page errors or failed requests during the successful run.

![Actual simulated rotating-loop laboratory screenshot](assets/surface-lab-loop.png)

The screenshot is actual software output from the qualified checkpoint. Traces and virtual LEDs are simulated. Display brightness is boosted; generated framebuffer values remain capped at 12/255 per RGB component.

## Boundaries

These results establish software integration and rejection behavior. They do not establish physical coupling, neighbour identity, physical edge observability, distance or empirical uncertainty calibration. Quarter-turn fixtures using a one-edge simulator do not prove four-edge stock hardware sensing.

Actual-board attestation and empirical response volumes were unavailable. ETP-002 hardware identity and ETP-004/related physical observability prerequisites remain unresolved. Parent integration records pinned IDF compile results; radio transmission, clock calibration, quiet-window timing and physical current/thermal behavior were not measured.

The separately bounded acquisition path requires actual-board verification, pin ownership, operator presence, duration, heartbeat and abort controls. The laboratory never opens a serial port or exposes a hardware action endpoint.

