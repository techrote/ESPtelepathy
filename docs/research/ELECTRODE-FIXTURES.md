# Removable electrode and alignment studies

Status: **hypothesis / not fabricated / no physical gate passed**. Stock boards
come first. These designs make a later augmentation reproducible; they do not
imply that stock measurements failed or that four-edge coupling will work.
The normative order remains stock board, removable electrodes, alignment fixture,
then a custom PCB proposal only if quantified evidence justifies it.

## Stock placement ground truth

Use a nonconductive, dry support with independently measured board outlines and
axes. The physical received board defines width/height, not the 25 mm reference.
Record what is meant by the LED-face view, the touch edge, the labelled board
origin and positive offset. A top photograph with a calibrated scale and labelled
fiducials is useful ground truth; touch values, ESP-NOW identities and RSSI are not.

Begin at a 1 mm physical edge gap to avoid inadvertent contact. Use measured
nonconductive spacers to change gap and a translation guide to set signed seam
offset. The fixture must not cover pads, force connectors, short edges or compress
components. Record actual gap and offset uncertainty, material, thickness, support
height, USB strain and lead routes. Remove and reseat both units between blocks.
The plan's nominal targets must not be copied into truth without checking them.

For later sweeps, quarter turns 0/1/2/3, gaps 0.5/1/3/10 mm and offsets -6/0/+6 mm
are a small candidate grid. It is a proposed experiment, not a set of observed
or inferable poses. Do not exhaust the grid until baseline and positive-control
response justify the time. Use independently assigned fixture labels, then freeze
held-out sessions/pairs before evaluating a pose model.

## A deliberately simple removable foil carrier

The executable generator produces exact JSON geometry and a dimensioned SVG:

```sh
python -m host.esptelepathy_host.campaign fixture --width-mm 25 --height-mm 25 --output experiments/removable-carrier.json
```

Replace the dimensions with measured unit dimensions. The 100 × 72 mm SVG page
contains a 20 mm ruler; verify the printed ruler after disabling fit-to-page.
The output is a study drawing, not a verified fabrication file or an authorization
to connect hardware. Both geometry and its content hash enter the future manifest.

For a 25 × 25 mm unit, the design uses a 35 × 35 mm nonconductive carrier centered
under the board. Four electrically insulated foil strips are each 18 × 1.5 mm.
Their centres are 14.5 mm from the origin along the appropriate axis, leaving
1.25 mm between the nearest foil edge and the board outline. Each lead has a
50 mm target length with a ±2 mm recorded tolerance. The initial assignment is:

| Electrode | Centre (x, y), mm | Size (x, y), mm | Verified touch input required |
|---|---:|---:|---|
| West | (-14.5, 0) | (1.5, 18) | GPIO1 |
| East | (14.5, 0) | (1.5, 18) | GPIO2 |
| North | (0, -14.5) | (18, 1.5) | GPIO4 |
| South | (0, 14.5) | (18, 1.5) | GPIO5 |

This deliberately avoids GPIO3's boot strap and all GPIO8–14 onboard ownership.
The assignment is still contingent on the actual unit's pin verification. Insulate
foil and routing from every board conductor, neighboring electrode and metal
support; inspect for stray strands and conductive adhesive. Route each lead
separately with recorded geometry and strain relief. Do not wire two outputs
together. Nothing here specifies a safe driven output connection or an external
voltage. A future direct-probe emitter has a separate load/electrical gate.

The wide carrier has an explicit cost: two abutting carriers impose a **10 mm
board-edge gap**. Results therefore apply to that augmented geometry, not a
stock zero-gap tiled surface. Reducing the carrier size, making upright foil
flaps or moving electrodes onto a PCB would be a new design with new clearances
and measurements. Do not silently change the geometry to get a stronger signal.

Before any capture, an authorized operator must document actual foil dimensions,
foil/adhesive/insulator thickness, lead lengths and routes, per-channel connectivity,
inter-electrode isolation, photographs and the exact fixture ID. Small resistance
or capacitance values must be measured rather than inferred from foil area. This
version intentionally does not claim an optimal electrode area or prescribe an
unverified analog protection network.

## Falsifiable comparison

Use the same receiver and retained acquisition configuration for stock and augmented
conditions, with new sessions and separate evidence labels for the geometry.
Compare per-channel noise/drift, positive-control response, neighbour/no-neighbour
separation, reseating variation and cross-channel response rank. Include an
unconnected-carrier sham and changed lead routing as nuisance controls. More signal
with greater instability is not automatically better pose observability.

A successful augmented positive control can show that the measurement chain works
while the stock geometry is weak. It cannot establish a stock four-edge capability.
A failed augmented control may reflect acquisition sensitivity, parasitic wiring,
geometry or environment; retain the raw traces and report the conditions. A custom
board proposal should cite these quantified comparisons and a measurable benefit
that the simpler removable design cannot provide.

The coordinate model, dimensions, plan generation and SVG are reproducible software
artifacts. No fabricated fixture, capacitance measurement or physical adjacency
classification is included in this branch.
