---
name: kelvin-fabrication
description: Make and check the manufacturing files of a board with Kelvin. Gerbers, drills, parts list, placement file, preflight.
---

# Manufacturing files

    kelvin pcb fab NAME.kicad_pcb --preset jlcpcb -o fab

Presets: `jlcpcb`, `pcbway`, `oshpark`. It writes the Gerbers and their ZIP, drill files, parts list, placement file, pictures of both sides
and `NAME-jlcpcb-report.json`, a preflight against that maker's limits. Read every row of the report:

- `fail`: the board cannot be made like this. Change the layout, never the file.
- `warn`: decide on each one and write the decision down. Common ones: no part numbers (assembly needs one per part), a part whose rotation
  has to be checked in the maker's own preview, a mask web that is too thin.

Then check the package itself, not the board it came from:

    kelvin fab check . fab --json          (--bare-board when no parts are to be placed)

Exit code 5 means defects. Read `unverified`: what was not checked is not proven.

Make the files again after every change of the board. Files older than the board are worse than none.

## Can it be bought and assembled?

- Every part with maker, part number and one source that has it in stock today: `kelvin parts search PART_NUMBER --json` gives `stock`, `price`
  and `basic` (true: the board maker has it on its machines, no extra fee). Name a second choice for the ones only one maker sells.
- Parts on one side if possible. Nothing smaller than 0402 unless the goal needs it. At least 3 mm between parts and a cut edge.
- Board outline closed, inner corners with a radius of 1 mm or more. Three fiducials when a machine places the parts.
- State layers, thickness, copper weight, finish and mask colour in the report. They decide the price.
