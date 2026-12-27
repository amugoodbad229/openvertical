---
name: kelvin-review
description: Review a finished board with Kelvin. Rule checks, connections, power, spacing, and what no tool checks.
---

# Review

Assume something is wrong and look for it.

## 1. The rules

    kelvin pcb drc --severity-error --exit-code-violations --format json -o drc.json NAME.kicad_pcb
    kelvin sch erc --severity-error --exit-code-violations --format json -o erc.json NAME.kicad_sch

Both have to exit with 0. Then read the warnings. The ones that a footprint or symbol library is "not included in the current configuration"
are about this computer, not the board. Look in the project file for rules that were weakened or excluded to get here.

## 2. The design

    kelvin ax review --project NAME.kicad_pro --json

It looks at supplies, decoupling distance, crystals, pairs and heat relief, and lists what it did not check. Those areas are yours: return
paths, impedance, creepage, protection, and whether the parts suit their job.

## 3. Prove that the check works

Break a copy and see that it is noticed: delete one track (one open connection), or move one part onto another (an overlap). A check that
finds nothing on a broken board proves nothing on the good one.

## 4. Do not take its word for it

Kelvin made the board, so check against something it did not make:

- The nets of your own netlist against the copper: `kelvin.connections({ref: ["U1"], source: "board"})` gives the pads the copper really joins.
- Part count and positions in the placement file against params.json and the parts list.
- Three dimensions and the pin 1 mark of every chip against the package drawing in its datasheet.

## 5. What no tool sees

- Does every pin do what the datasheet says, in this package? Mirrored footprints and swapped pins pass every rule check.
- Is each connector the right way round, seen from the plug?
- Does pcb.glb fit into the case, with its tallest part and its plugs, in assembly.glb?
- Can it be soldered, programmed and measured? Polarity marks, test points, a way in for the programmer.
- What happens with the supply reversed, shorted or at its highest?

A fault goes back with the reference, the net, the position and the measured value.
