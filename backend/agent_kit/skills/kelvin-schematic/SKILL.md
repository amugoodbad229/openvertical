---
name: kelvin-schematic
description: Turn a circuit idea into a checked schematic and netlist with Kelvin. Parts, pins, values, nets and rule checks.
---

# Schematic

Work out the circuit first, on paper: supply range, current of every load, worst-case values. Then let Kelvin draw it.

## Start

Copy the three blank files (their folder is named in your instructions) and give them one name: `NAME.kicad_pro`,
`NAME.kicad_sch`, `NAME.kicad_pcb`. Keep the circuit in a script, `board.js`, so the next change is one edit and one run:

    kelvin do NAME.kicad_pro - --save < board.js

It checks before it writes. Only `persisted: true` in the answer means saved. On exit code 3 nothing was written: read `saved.why`,
correct the script and run it again. Without `--save` it is a preview.

## Find real parts before naming them

    return {
      known: kelvin.lib.resolve([{pick: "cap 100nF 0603"}, "Regulator_Linear:AMS1117-3.3"]),
      ideas: kelvin.lib.find("usb c", {kind: "footprint"})
    }

- `pick` covers resistors, capacitors, LEDs and similar with a size. For everything else give `symbol` and `footprint` from the library.
- Read `status`, `missing_pads` and `extra_pads`: the pin numbers have to match the pads. That does not prove the package fits, so
  compare pitch and body with the datasheet as well.
- `kelvin parts search "AMS1117-3.3" --limit 5 --json` gives real parts with maker, package, price, stock and the address of the datasheet.
  `kelvin parts import C6186` brings that part's symbol and footprint into the project.
- Take pin functions and limits from the datasheet, never from memory. Put its PDF into the project folder and read it in a script
  (LCSC's address opens a page; the file itself is the `https://datasheet.lcsc.com/datasheet/pdf/....pdf` inside that page):
  `return kelvin.datasheet({file: "u1.pdf", find: ["pin configuration", "absolute maximum"]})`. Write its address into the report.
- A part the library lacks: `kelvin.lib.create({library:"Local", register:true, name, pins:[{number,name,type,at_mm,size_mm}]})`,
  with every size from the package drawing.

## Draw it

    const parts = [
      {ref: "J1", symbol: "Connector_Generic:Conn_01x02", footprint: "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", value: "5V in"},
      {ref: "U1", symbol: "Regulator_Linear:AMS1117-3.3", footprint: "Package_TO_SOT_SMD:SOT-223-3_TabPin2"},
      {ref: "C1", pick: "cap 10uF 0805"}, {ref: "C2", pick: "cap 22uF 0805"}];
    const nets = {"+5V": ["J1.1", "U1.VI", "C1.1"], "+3V3": ["U1.VO", "C2.1"], "GND": ["J1.2", "U1.GND", "C1.2", "C2.2"]};
    return kelvin.build({parts, nets});

- A pin is `REF.NAME` or `REF.NUMBER`. `"U2.GND[*]"` takes every pin called GND.
- Name nets for what they carry. Rails start with `+`, and the ground is `GND`.
- Leave no pin undecided. `unused: "no_connect"` only for pins the datasheet says may float.

## What a good circuit has

- One 100 nF capacitor per supply pin of every chip, plus the bulk capacitor its datasheet asks for. Ceramic capacitors lose a
  good part of their value at their rated voltage: choose twice the working voltage.
- Pull resistors on reset, enable, boot and open-drain lines. No input left floating.
- Protection where people touch it: reverse polarity and overcurrent at the supply, ESD at connectors.
- Every part inside 80% of its voltage, current and power rating at the worst corner. Show the sum for the hottest one.
- Test points on supplies and on the signals someone will want to measure.

## Finish

`kelvin sch erc --severity-error --exit-code-violations NAME.kicad_sch` has to end with 0. Then run `ovparts.py board NAME.kicad_pro`
so that the schematic can be seen while the layout is still to come.
