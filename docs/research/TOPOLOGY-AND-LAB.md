# Experimental topology, peer protocol and Surface Lab

**Disposition: Experimental / Draft / HOLD.** This software is an isolated
cross-cutting prototype. ETP-009 still depends on ETP-003/004; ETP-017 still
depends on the physical identification and inference programme. Neither a
compiled packet codec nor a simulated seam closes those dependencies. There
are no physical RF, touch-coupling, LED, IMU or four-edge pose results here.

## Run the complete software laboratory

From the repository root with pinned Python 3.12:

~~~sh
python -m host.esptelepathy_host.lab
~~~

Open **http://127.0.0.1:8781**. The server binds loopback only and has no
serial, flash or physical-board endpoint. Analysis loads an integrity-checked
frozen synthetic model asset; changing the visible test configuration does not
refit or recalibrate it.

The laboratory can arrange, rotate, disconnect and reassemble virtual boards.
Noise, coupling, missing channels, orientation aliasing and observation age are
operator controls. It displays raw, normalised and residual traces, correct and
wrong-code correlations, permutation controls, effective rank, accepted and
rejected transforms, independent component frames, simulated peer state and
event history. Diagnostic scores are not pose probabilities.

Ordinary scenarios execute this actual path for each directed pair:

1. Independently configured virtual fixture geometry controls a named synthetic
   field model.
2. The model emits versioned raw capture records and a locally timed schedule.
3. Observability analysis consumes raw values and known stimulus timing.
4. A frozen response-template estimator receives numeric signal features,
   without fixture coordinates or identity labels in the predictive input.
5. Explicit accepted/unknown/ambiguous hypotheses feed the topology solver.
6. Only consistent components receive shared effect coordinates.

The simulated receiver model exposes its **left touch edge only**. Moving a
board onto an unsupported edge produces a no-neighbour software control. The
default calibration uses offsets -2, 0 and 2 pixel pitches; it is a discrete
synthetic response model, not empirical continuous offset calibration. The blue
edge in the fixture view shows this limitation. The view is independently
configured simulator truth; the effect coordinates come from the solver.

| Scenario | Purpose | Expected default software outcome |
|---|---|---|
| Two-tile seam | Raw signal to pose to a shared effect | 1 admitted relation |
| Three-tile ribbon | Chained local frames | 2 admitted relations |
| Rotated corner | Quarter-turn composition | 2 admitted relations |
| Four-tile rotating loop | Nontrivial consistent cycle | 4 admitted relations |
| Offset seams | Positive and negative calibrated seam offsets | 2 admitted relations |
| Separated peer | RF reachability without physical adjacency inference | 1 admitted and 1 unknown relation |
| Contradictory loop fixture | Explicit simulated observation corruption | All 4 relations quarantined |

The contradiction scenario is separately labelled **explicit observation fault
fixture**. It preserves original raw runs and estimator outputs, then constructs
an independent observation fixture with one wrong quarter-turn. It tests graph
rejection only. It is never represented as measured evidence or a normal
estimator success.

The colour preview boosts display luminance for readability. The underlying RGB
values are capped at 12/255 per channel. This is a software frame bound, not a
measured current estimate or thermal qualification.

## Save, replay and export

The UI's **Save full replay** stores raw records, schedules, simulator truth,
model identity, controls, qualification, observations, topology and a canonical
SHA-256. **Verify replay** verifies the content hash, regenerates the synthetic
raw observations with the frozen model, reruns analysis and topology, and rejects
a changed result. Unknown and rejected cases are included.

~~~sh
python -m host.esptelepathy_host.lab --scenario loop --export loop-replay.json
python -m host.esptelepathy_host.lab --replay loop-replay.json
~~~

Exports refuse to overwrite an existing file. Use new names for new runs.
Replay is scoped to the versioned model and pinned Python software; a future
model change must not silently reinterpret an old capture. The parent capture
toolkit remains authoritative for immutable measured datasets. Laboratory
replays are always simulated.

## Conservative graph contract

A transform maps target local coordinates into the source frame. It rotates
around pixel centre (3.5,3.5), then translates tile centres by dx,dy in pixel
pitches. Positive quarter-turns are clockwise in screen coordinates. An aligned
edge has centre spacing 8. Lateral offsets require positive seam overlap.

The solver accepts only explicit hypotheses with status, evidence, bounded
diagnostic score, timestamp/TTL, clock scope, transform, reason and source
hashes. Nonaccepted hypotheses cannot carry transforms. Reflection, diagonal
corner contacts, unsupported gaps/tilts, nonfinite coordinates, unmapped remote
clock timestamps and expired observations are rejected.

Observation values are detached bounded JSON snapshots (32 KiB text, at most
1,024 values and depth 12). Mutating a caller's input, a returned support field
or displayed event history cannot alter retained topology. Future-dated tracker
updates are rejected without storage and cannot become active later. Source
hashes are references: the solver checks their syntax, while capture validation
and inference must verify the underlying evidence. A syntactically valid digest
does not authenticate a peer or prove a physical measurement gate passed.

The peer-observation bridge requires an explicit bounded radio-ID-to-board-ID
mapping. It resolves both the sender and the payload target, refuses missing or
aliased mappings, and preserves radio IDs, boot nonce, sequence and sender time.
The receiver must admit the packet through the MAC/session/sequence checks in
`PeerTable` before calling `observation_from_message`. Receipt time is not a
clock calibration: a separately established mapped observation time and explicit
clock scope are required. CRC and these identity associations do not provide
authentication. On peer reboot, expiry or loss of an operator-defined liveness
condition, the controller must issue explicit unknown observations or allow the
short observation TTL to expire; radio reachability itself creates no graph edge.

The default score cutoff is zero because estimator-specific diagnostic scores
are not interchangeable probabilities; explicit estimator admission is the
decision. A caller may set a documented additional cutoff. The solver never
ranks away a contradictory observation because another has a larger score.

Contradictory cycles, multiple neighbours in one edge slot, overlapping tiles,
same-timestamp conflicts and mixed evidence in a component quarantine the
**entire connected component**. There is no arbitrary spanning-tree winner.
Disconnected components retain independent origins. Expired, revoked,
quarantined and unconnected tiles render a local fallback; they cannot receive
a falsely shared coordinate frame.

Bounds are 32 nodes, 128 observations and a 10-second maximum topology TTL.
The tracker retains 128 event entries. A receiver/replay clock regression
requires an explicit state reset. The graph output's physical-adjacency claim
flag is always false: graph consistency alone cannot establish a physical gate.

## Wire protocol v1

The portable C and Python codecs use the same canonical big-endian packet.
Maximum packet length is **112 bytes**; payloads have exact kind-specific
lengths. CRC-32 detects accidental corruption. It is **not authentication**.
Unencrypted ESP-NOW research packets must not be treated as trusted physical
identity, an electrical-operation authorization, or calibrated pose proof.

| Byte range | Field |
|---|---|
| 0–3 | ASCII ETP1 |
| 4 | Protocol major 1 |
| 5 | Kind: HELLO=1, ANNOUNCE=2, ACK=3, OBSERVATION=4, STATUS=5 |
| 6 | Evidence: measured=0, derived=1, simulated=2, hypothesis=3 |
| 7 | Reserved zero |
| 8–15 | MAC-derived sender ID, unsigned 48-bit value in 64 bits |
| 16–23 | Nonzero boot nonce |
| 24–27 | Local uint32 sequence |
| 28–31 | Capabilities bitmask |
| 32–39 | Sender-local uint64 microseconds; not a shared clock |
| 40–41 | Payload length |
| 42–43 | Reserved zero |
| 44 onward | Kind-specific payload, at most 64 bytes |
| Last 4 | CRC-32 over all preceding bytes |

HELLO identifies telemetry major, role, claimed board-verification state and a
bounded logical label. A claim in HELLO does not verify a purchased board.

ANNOUNCE carries experiment ID, future coordinator epoch, capture duration,
guard, clock uncertainty, emitter ID, slot/count/repeat limits, permitted probe
mode and deterministic seed. ACK carries experiment ID, announcement sequence,
acceptance, mapped local epoch and uncertainty. OBSERVATION carries target ID,
q8 fixed-point dx/dy, quarter-turn, accepted/unknown/ambiguous/rejected status,
diagnostic q15 score, TTL, a full 32-byte analysis digest and timing uncertainty.
Unknown/rejected observations must have no transform or score. GPIO/LED probe
dispatch is not implemented in this packet adapter.

The peer table has 8 slots. The source MAC must match the packet sender ID.
Sequences use uint32 half-range ordering, including wrap; duplicates and
out-of-order packets never refresh freshness. Sender-clock regression is
rejected. A new boot requires HELLO. Four retired boot IDs are retained per
peer; once this bound is reached, another reboot requires explicit operator
reset rather than evicting replay history. Peers become stale after 5 seconds
without an accepted new message. Staleness is based on **local receipt time**.
RSSI is metadata only.

## Scheduling and physical radio boundary

The local scheduler requires acknowledgements from every declared peer before
arming a sorted, unique, bounded slot plan. A lost acknowledgement or missed
arm deadline refuses the schedule. It reports scheduled and actual local time,
uncertainty, lateness and missed captures. Late probes are not replayed.

An explicit separately established clock map converts coordinator epochs into
local time. The map has an uncertainty bound and expiry. The implementation
does not infer precise phase from packet arrival; it does not claim an
implemented or measured clock-synchronisation accuracy.

Each slot has pre/post guards. The pure scheduler's TX guard is insufficient to
claim RF quiet. For a quiet sample, the application must supply confirmation
that the local radio stopped. The ESP-IDF adapter deinitialises ESP-NOW and
calls esp_wifi_stop; it reports whether that operation succeeded. This confirms
local driver state, not absence of ambient RF or a measured quiet field.
Parent telemetry must retain that distinction and actual transition timing.

The IDF adapter is compiled only with CONFIG_ETP_EXPERIMENTAL_ESPNOW=y.
Default firmware remains radio-silent. Even an opt-in image requires:

- explicit operator acknowledgement;
- named actual-board verification supplied by the canonical board workflow;
- a chosen channel, bounded 1–60000 ms run duration;
- a live operator/controller heartbeat at least every 2 seconds;
- a functioning stop/abort path.

A heartbeat cannot extend the hard duration or restart an expired lease.
The deadline watchdog disables the session and stops transport; no late send is
accepted while shutdown is pending. Callback work only copies bounded metadata
and a packet to a static queue of eight entries. Parsing occurs outside the
Wi-Fi callback. Sends are explicitly requested, one in flight, at most 20 per
second; there is no automatic broadcast storm or implicit retransmission.
Queue loss and send failures are visible. NVS is never erased to conceal an
initialisation failure. No packet starts touch, GPIO or LED hardware.

This is experimental adapter code. Physical two-board RF timing, quiet-window
settling, actual pin ownership and operator workflow still require the
roadmap's hardware campaign. It must not be enabled unattended.

## Visual kernels and qualification

Waves, drifting particles and woven interference share the same integer
algorithms in Python, portable firmware C and browser JavaScript. Frame
generation is independent of the hardware LED-index mapping. Firmware must
route logical RGB through the canonical verified board mapping and its own
current/brightness/duration/abort policy.

~~~sh
python -m unittest host.tests.test_surface_protocol -v
python tools/dev.py check
python tools/dev.py firmware-build
~~~

Portable tests compile the C codec, scheduler and renderer with C11,
-Wall -Wextra -Werror -pedantic. They compare packet golden vectors, malformed
records, rotation/offset frames, random pixel kernels and missed/quiet timing
against the host implementation. Additional tests exercise stale/duplicate
packets, sequence wrap, reboot replay, peer bounds, impossible loops, evidence
mixing, revocation and absence of shared effects on rejected links. A C compiler
is required for that layer; CI must run it.

Primary implementation references:

- [Pinned ESP-IDF v6.1 ESP-NOW API](https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-reference/network/esp_now.html)
- [Pinned v6.1 esp_now.h](https://github.com/espressif/esp-idf/blob/v6.1/components/esp_wifi/include/esp_now.h)
- [Project measurement contract](../../rag/03-measurement-contract.md)
- [Project firmware architecture](../../rag/05-firmware-architecture.md)
- [Hypothesis register H1–H8](../../rag/08-hypothesis-register.md)

No hypothesis is promoted by this laboratory. The next useful physical work
remains actual-board verification and a controlled stock-board raw-noise/
no-neighbour/passive-neighbour campaign, using the parent capture toolkit and
Specialist A's operator protocol.

