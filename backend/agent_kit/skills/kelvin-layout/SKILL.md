---
name: kelvin-layout
description: Place, route and pour a board with Kelvin so that it works, fits its case and can be made. Track widths, placement, planes, routing.
---

# Layout

## 1. Rules first, in the project file

A script cannot change the rules: Kelvin holds such a save. Set them before the first build with the script beside this file:

    uv run SKILL_FOLDER/scripts/rules.py NAME.kicad_pro --class Power:0.8:0.2:+5V,+3V3 --class Motor:2.0:0.3:VMOT

A class is name:track mm:clearance mm:nets. Defaults are 0.2 mm tracks, 0.15 mm gaps and 0.6/0.3 mm vias, which every cheap maker can do.

Track width for outer copper of 35 um and a rise of 10 degrees (IPC-2221): 1 A 0.3 mm, 2 A 0.8 mm, 3 A 1.4 mm, 5 A 2.8 mm.
Double it for inner layers. Over 5 A use a poured area. Above 30 V take the spacing from IPC-2221, not from habit.

## 2. Say where things go

The case decides the outline, the holes and the connectors; read them from params.json so that both change together.

    const board = {place: "auto", size_mm: [30, 20], holes: 2,
      anchors_mm: {J1: [103, 110, 0]},                      // must be exactly here: x, y, angle
      preferred_mm: {C1: [108, 108], U1: [114, 108]},       // about here
      keepouts: [{name: "Antenna", box_mm: [100, 100, 130, 105], layers: ["F.Cu", "B.Cu"], forbids: ["tracks", "vias", "copperpour"]}]};

A new outline starts at 100, 100 and y points down. Placement by hand beats automatic placement for these, so give them a preferred spot:

- Decoupling capacitors within 2 mm of the pin they serve, on the same side.
- Switching regulators: input capacitor, switch and diode in the smallest loop, away from anything analogue.
- Crystals within 10 mm of the chip. Antennas at the edge, with their keepout.
- Hot parts apart from each other and from batteries, sensors and electrolytic capacitors.
- Connectors on the edge, with room for the plug and the hand.
- Tall parts where the case has the height. Check with the 3D file, not by eye.

## 3. Build it in one go

    return kelvin.build({parts, nets, board, finish: {pour: {net: "GND", layers: ["F.Cu", "B.Cu"]}}});

A save with open connections is refused, so placing and routing belong in one script. Read in the answer:

| Field | Wanted |
|---|---|
| `finish.unconnected.total` | 0 |
| `board.outside_outline`, `board.courtyard_overlaps` | none |
| `board.preferred.shifted` | small; a part that moved far needs a better spot |
| `finish.silk.left` | empty |
| `persisted` | true |

When routing fails: move the parts apart, turn a chip by 90 degrees, use both sides, then make the board larger or use four layers. Never
lower a clearance to get through. To route again after a move:
`kelvin.apply("board.autoroute", {moved: ["U1"], retry: true, max_seconds: 60})`.

Fast or sensitive signals (USB, RF, clocks above 20 MHz) want four layers with an unbroken ground plane right below them. Set the stack
with `board_stackup: {preset: "jlcpcb-4-7628"}` and the width from its `impedance_report`. Route those nets first.

## 4. Look at it

Run `ovparts.py board NAME.kicad_pro` after every build. Open view/pcb/layout.svg and ask: does the ground reach everywhere, does the
current take the short way, is there a large empty area to save?
