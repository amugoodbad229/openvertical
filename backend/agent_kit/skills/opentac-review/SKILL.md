---
name: opentac-review
description: Review a finished touch sensor. Board rules, connections, size and place in the product, simulated reads, manufacturing files, and what only a sample can prove.
---

# Review a touch sensor

Work from the files in the folder, not from what the design says about itself.

## 1. The board

    kelvin pcb drc --severity-error --exit-code-violations --format json -o drc.json touch/board.kicad_pcb

It has to exit with 0, with no unconnected items. Keep board.kicad_dru beside the board; it holds the rules of this kind of board. Then delete
one track in a copy and run it again: it has to complain.

## 2. The grid

From manifest.json: `pixels` are the points in mm (x, y, row, column).

- Their number, rows and columns match the report. At most 15 x 15 on a 30-pin connector, 30 x 30 on a 60-pin one.
- They cover the area that has to feel. Compute the largest bare spot; do not judge it from the picture.
- With bumps: `ovtouch.sensor("touch").degenerate_axes()` is false for every bump that counts.

The board house and the readout agree on the connector:

    uv run --python 3.14 --with numpy --with scipy python -m opentac.cli manifest check touch/manifest.json

with PYTHONPATH set to ~/.openvertical/toolbox/opentac. "fits" has to name the board that is in the assembly.

## 3. In the product

Measure in assembly.glb and the CAD, not by eye:

- The sensor lies on its face: same plane, same turn, cable on the side it was meant for. No part goes through it.
- The case, with its rim, ends inside the face or overhangs on purpose.
- The cable reaches the readout board without a crease, and its stiff end enters the connector straight.
- The USB plug can be reached. Something pushes on the lid only where a push is meant; a housing that touches it reads as a press.

## 4. The reads

Repeat the lightest and the hardest press of the goal yourself with `ovtouch.press`, at a corner too, not only where the simulation did.
Compare `read_n` with the press. Look for claims the model cannot carry: percentages of accuracy, sideways force as a tested value,
readings without their spread, behaviour over time.

## 5. The files

- gerber/ holds copper, mask and outline for both sides, the drill file, and `User_Drawings` with `User_Comments` for the stiffener. A
  4-layer board has `In1` and `In2` too.
- velostat/ is cut from the outline. case_bottom.stl and case_top.stl are closed bodies.
- The pocket is as deep as board plus film. case.json names the film; the parts list has to name the same one.

## 6. What only a sample proves

Force in newtons, drift, hysteresis, life, temperature, sideways accuracy. State them as open, each with the test that settles it. A report that
lists none of them is wrong.
