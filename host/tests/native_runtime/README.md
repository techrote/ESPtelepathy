# Native control-runtime qualification

Run `python -m unittest host.tests.test_capture_runtime -v` from the repository
root. The normal `python tools/dev.py check` includes these tests.

The harness includes byte-for-byte temporary copies of the actual
`firmware/main/etp_capture_runtime.c` and firmware telemetry implementation.
Portable board, guard and sample-validity code is linked unchanged. A separate
diagnostic build links the runtime with physical capture disabled and no hardware
implementation at all.

All SDK, clock, console, queue and touch-driver boundaries are synthetic. The
finite queue follows the runtime's allocation limit; its deliberately stalled
consumer exercises overflow. An in-memory command stream exercises the actual
console loop. No serial port, ESP32, physical pin, background RTOS task or network
is accessed. The synthetic 70 ms scan interval is an explicit test assumption,
not a measured timing result or a scheduler conformance claim.

The telemetry initialization seam asserts that the physical runtime requests
`measured`, then initializes its context as `simulated` before any emission.
Every generated record is checked for that evidence class and passed through
the normal host capture validator. Generated operator declarations contain
invented, conspicuously labelled test identities; they exist only in disposable
test directories and never authorize hardware or become measurement datasets.

Covered contracts include complete boot/INFO identities, distinct maximum-length
logical and physical IDs, generated-header stamps, stale reference hashes,
missing profiles, MAC mismatch, missing verified pins, duration bounds and strict
decimal syntax (including unsigned-wrap, signed and trailing-text refusal), malformed
console input, raw-mode null semantics, retained warmup samples, both timeout
scopes, session/line capacity, heartbeat and total-duration expiry, explicit
abort, missed scan slots, hardware timeout callbacks with a zero SDK return
error, and full-queue shutdown. An overflow may also drop the terminal event;
the test retains an incomplete capture instead of fabricating completion.

These tests qualify software branches and serialization. The separate
`native_measurement` fake-SDK tests exercise the actual touch adapter. Neither
test family establishes SDK timing on silicon, electrical safety, raw touch
observability, calibration, physical adjacency, thermal behavior, or the
reliability of USB/UART transport on an owner's board.
