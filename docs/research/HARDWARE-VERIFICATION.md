# Actual-board verification before passive acquisition

Status: Experimental / Draft / HOLD. No physical board has been inspected or
excited by this implementation. The reference profile is a hypothesis about a
Waveshare design, not an attestation of the user's received units. ETP-002
([issue #3](https://github.com/techrote/ESPtelepathy/issues/3)) remains open.

The canonical source is
[`waveshare-matrix-reference-v1.json`](../../firmware/components/board/profiles/waveshare-matrix-reference-v1.json).
Both the firmware generator and host parser use its exact SHA-256. A changed
profile invalidates existing attestations until it is reviewed again.

## Record the actual unit

An owner who authorizes physical access should give each unit a permanent,
nonambiguous physical ID. Before installing research firmware, record clear
front/back photographs, the supplier listing and revision, visible chip/package
markings, USB connector and exposed-pad labels, and dimensions measured on that
unit. Keep the original photographs and a short verification document together.
Do not treat the advertised SKU, USB name or a look-alike PCB as clone compatibility.

The ordinary diagnostic image reports the build commit, ELF identity and ESP-IDF
version, but does not emit the efuse MAC. To identify the unit before generating
its operator header, use the experimental build **without** an
`operator_profile.h` and retain its boot `ESPTELEPATHY_CAPABILITIES` or `INFO`
response. That image reads the efuse base MAC and initializes the bounded console
transport; touch, LED, GPIO probes and radio remain uninitialized. Its
`operator_profile` is false and `ARM` refuses. Installing either image is a
separate attended owner action.

The same named MAC must appear in the host attestation and match the runtime
`INFO` response before `ARM`. The declaration binds software to a named unit;
it does not by itself establish the electrical correctness of that unit. No
default profile contains a real MAC or a pre-verified board.

## Reference ownership to check

The official schematic is the source for the following reference nets. Verify
these against the actual board and preserve discrepancies. A discrepancy needs
a separately reviewed profile; do not edit an attestation to repurpose a pin.

| Pins / resource | Reference role | This implementation's boundary |
|---|---|---|
| GPIO1–7 | Exposed stock touch channels | Only these channels are admitted to passive acquisition, after per-pin verification. |
| GPIO3 | Included in the exposed touch group; also an ESP32-S3 strapping pin | Do not attach a driven load or change boot-time bias. Initial removable electrode design omits it. |
| GPIO8–9 | Unresolved/possibly reserved onboard use | No acquisition or probe claim admitted. |
| GPIO10 | QMI8658C INT1 | Reserved for the IMU; never assumed free touch input. |
| GPIO11 / GPIO12 | QMI8658C SDA / SCL | Reserved I2C signals. No automatic I2C write or guessed device configuration. |
| GPIO13 | QMI8658C INT2 | Reserved for the IMU. |
| GPIO14 | LED matrix DIN through Q1 level shifting | Not available for touch acquisition or a touch shield driver in this profile. |
| GPIO19 / GPIO20 | Native USB | Reserved; do not attach experiment electrodes. |
| GPIO33–40 | Exposed digital GPIOs | They are **not touch channels**. Output use additionally requires actual chip/memory-package and load checks. |
| GPIO43 / GPIO44 | Reference UART TX / RX | Reserved for the chosen console transport. |
| DOUT / TP1 | Output of the last LED in the reference chain | No output-to-output connection. Post-frame probing is always refused. |

The schematic labels the LEDs WS2812B-0807 and the IMU QMI8658C. Its SA0/SDO
net is tied to ground, but this implementation intentionally leaves the actual
I2C address and WHO_AM_I result null. Verify the exact part's address convention
and the received device before bringing up the IMU; this passive slice does not
need the IMU. Similarly, chain order, output inversion and waveform conformance
must be checked independently before enabling any LED driver. The reference
25 × 25 mm outline is not a measurement of a received unit.

## Attestation artifact

`board.attestation_template()` returns an incomplete JSON form. The main host CLI
also exposes profile export after validation. Fill the form only after performing
the corresponding checks on the named unit:

- `board_id`: logical identity used in captures; `physical_board_id`: durable unit label.
- `hardware_id`: lowercase efuse base MAC, such as the format `xx:xx:xx:xx:xx:xx`.
- `profile_id` and `profile_sha256`: exact reviewed canonical profile.
- `verification_file`: relative path to the actual verification document;
  `verification_sha256`: SHA-256 of that exact file.
- `operator`, `actual_revision`, `verified_gpio`, `pin_ownership_verified`:
  record what was checked; do not mark unused pins checked automatically.
- `verification: verified` and `evidence: measured`: only after the document
  contains actual observations. An untouched form remains `pending/hypothesis`.

Passive GPIO1–7 acquisition does not need `led_mapping_verified`,
`led_polarity_verified`, `output_loads_checked` or `memory_package_checked` to
be set true. Leave unrelated checks false. LED mapping must remain null until
an actual complete 64-pixel permutation is known. The generated C header can
carry an internal default permutation, but its false verification flag prevents
using that permutation to claim physical LED coordinates.

The parser rejects duplicate JSON keys, mismatched profile hashes, unknown pins,
bad MACs, unsafe relative paths, changed verification documents, a false-to-true
type trick, incomplete maps and increased LED limits. Verification documents are
limited to 10 MiB by standalone board validation, and to 8 MiB when sealed as an
acquisition attachment; attestations are limited to 64 KiB. These are software checks, not proof
that an operator's declaration is factually correct.

Generate an owner-specific build input only after the artifact passes validation:

```sh
python -m host.esptelepathy_host export-profile actual-board.json --output firmware/main/operator_profile.h
python tools/dev.py firmware-build --profile experimental
```

The generated header also stamps the logical board ID and the exact canonical
reference hash as `ETP_OPERATOR_BOARD_ID` and
`ETP_OPERATOR_PROFILE_REFERENCE_SHA256`. The runtime must compare the latter
against `ETP_REFERENCE_SOURCE_SHA256` from its own generated profile before arm;
an old header cannot implicitly attest changed reference defaults. Host `INFO`
and session checks must retain the logical ID separately from the physical ID.

Keep this unit-specific header out of reusable default firmware. The ordinary
`python tools/dev.py firmware-build` builds diagnostics; `--profile experimental`
compiles `CONFIG_ETP_PASSIVE_CAPTURE=y` and the separately gated ESP-NOW component.
Neither configuration activates sensors or radio automatically. Both retain the
pinned ESP-IDF v6.1 toolchain. Any
flashing is a separate, attended owner action. An experimental build still
requires explicit `ARM`; compilation never grants hardware access.

## Electrical and thermal boundaries

The passive runtime initializes neither LED output nor radio. This means
`led_state: not_initialized` and `radio_state: not_started`, **not** a measured
claim that the LEDs are off or that the environment is RF-quiet. An LED frame can
remain latched across an MCU reset. Record observed physical light state before
each trial; an unexpected illuminated board invalidates an intended off control.

For separately authorized future LED work, the software policy limits each RGB
component to 8/255 and the sum of all 192 components to 512. An active run is
limited to five seconds. The planning estimate `total_rgb × 20/255 mA` excludes
LED idle current, MCU, radio, regulator loss and actual part variation; it is
**not** a measured current bound or thermal guarantee. Use lower limits if actual
observations require them. Do not proceed with abnormal heating, flicker,
instability, brownout or reset. No board-temperature sensor is assumed here.

No active physical path is enabled by this passive runtime. Future GPIO/LED
drivers need independently tested shutdown/watchdog behavior, a current/thermal
protocol, verified loads and actual waveform conformance. A polling-only duration
check cannot prove shutdown if its owning task stalls; resetting the MCU cannot
prove latched LEDs are blank. The operator must retain a safe power-disconnect
abort. Post-frame LED-chain behavior remains H4/ETP-007, not a hidden capability.

## Primary references

- [Waveshare official board documentation and thermal warning](https://docs.waveshare.com/ESP32-S3-Matrix).
- [Waveshare schematic](https://files.waveshare.com/wiki/ESP32-S3-Matrix/ESP32-S3-Matrix-Sch.pdf).
- [ESP-IDF v6.1 ESP32-S3 touch driver](https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-reference/peripherals/cap_touch_sens.html).
- [Pinned touch API header](https://github.com/espressif/esp-idf/blob/v6.1/components/esp_driver_touch_sens/include/driver/touch_sens.h).
- [ESP32-S3 GPIO restrictions](https://docs.espressif.com/projects/esp-idf/en/v6.1/esp32s3/api-reference/peripherals/gpio.html).
- [ESP32-S3 datasheet](https://www.espressif.com/sites/default/files/documentation/esp32-s3_datasheet_en.pdf).

Reviewed 2026-12-08. The sources describe reference silicon and the vendor board;
they do not substitute for the actual-unit record.
