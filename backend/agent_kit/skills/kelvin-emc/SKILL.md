---
name: kelvin-emc
description: Find what makes a board radiate, pick up noise or fail an ESD test, before it is built. Ground under signals, loops, clocks, cables, ESD parts.
---

# Interference (EMC)

This finds the usual mistakes. It does not predict a laboratory result: write "reviewed", never "complies with FCC or CE".

## 1. The ground under every signal

A signal's return current runs right below it. Where the ground is missing the current goes around, and that loop is an antenna.
Fill the zones and save, then run the script beside this file:

    uv run --with shapely SKILL_FOLDER/scripts/returnpath.py NAME.kicad_pcb --json > returnpath.json

It gives, for every net, the length without ground on the next layer and the longest piece with its place, and the vias that change layer without
a ground via within 3 mm. Name other grounds with `--ground GND,PGND` and slow nets that do not matter with `--ignore /LED,/NRST`. Judge by speed:

- Clocks, USB, fast SPI, RF and gate drives: no piece over 1 mm. Move the track or the thing that cuts the ground.
- Switching node of a regulator: the short copper itself is normal. Its loop counts, see below.
- Buttons, LEDs and slow sensor lines: report it, leave it.

Ground vias for a layer change or along an edge: `kelvin pcb stitch NAME.kicad_pcb --net GND --along edge --dry-run`, then without `--dry-run`.
A useful distance is a twentieth of the wavelength in the board at the highest harmonic: about 7 mm at 1 GHz.

## 2. Loops and sources

- Switching regulator: input capacitor, switch and diode (or second switch) side by side, on one layer, ground right below. Switching node no larger than
  its current needs. An inductor of the shielded kind, not next to an analogue input, a crystal or an antenna.
- Decoupling: `kelvin ax review --project NAME.kicad_pro --json` lists supply pins whose capacitor is more than 6.35 mm away. 2 mm is better.
- Clocks: short, away from the edge and from connectors, on an inner layer when there is one. A series resistor at the source.
- Crosstalk: fast and sensitive tracks at least three times their height above the ground apart.

## 3. Where cables leave

Cables radiate more than boards do. For each connector:

- a filter or ferrite on lines that go outside, at the connector and not halfway across the board;
- at least one ground pin for about every four fast signals;
- the ESD part before anything else on the line, within 5 mm of the connector, with its own ground via beside its pad;
- the shield joined to ground close to the connector, in more than one place.

## 4. A filter, by numbers

Simulate it with the real source and load, and with the inductor's own capacitance and the capacitor's own inductance from their datasheets
(`kelvin sch sim`, or ovspice.py). The corner belongs at a tenth of the switching frequency or lower, and its peak has to be damped.

## Prove the check

Cut the ground under one fast track in a copy, fill, and run the script again: the net has to appear with that length.

A finding names the net, the place, the length and the reason. Say which of the four parts you did not look at.
