---
name: opentac-design
description: Design a flexible touch sensor that fits a part. Its outline from the CAD face, pressure film, point spacing, lid, cable and room for the readout board.
---

# Design a touch sensor

A sensor is a stack 1.7 mm high: printed tray, flexible board with a grid of points, pressure film, printed lid. A flat cable runs from it to
a readout board. `ovtouch.make()` designs all of it except the readout board.

## 1. What must it feel?

Write these down as requirements with numbers: the lightest touch, the hardest press, the smallest distance between two contacts it must
tell apart, sideways force or not. They decide everything below. A light switch and a gripper finger are different sensors.

## 2. The surface

- Flat, or rolled in one direction (cylinder, cone, a strip around a corner): one board covers it.
- Curved both ways (ball, dome, rounded fingertip): no flat board covers it. Use flat facets, a hexagon with a flat top suits a round tip, or
  cover only the part that touches. Say what stays bare.

Take the outline from the part, never from memory. In build123d, for a flat face:

    plane = Plane(face)
    ring = [plane.to_local_coords(Vector(face.outer_wire() @ (i / 120))) for i in range(120)]
    result = ovtouch.make([(p.X, p.Y) for p in ring], "touch", point_mm=2.8, pitch_mm=3.0, film="textile", cable="right")

For a cylinder: width = wrapped angle in radians x (radius + 0.65 mm, the middle of the board in its tray), height as it is. The files show
the sensor flat; say so where it is rolled on.

The case is wider than the outline: about 8 mm on every side, because the board grows for its wiring. If that does not fit, `grow=False` keeps
the board inside the outline (4.2 mm of case remain on every side) and loses points: 89 instead of 121 on a 60 x 36 mm face.
`copper_layers=4` grows less and costs several times more. Compare before choosing.

## 3. Film and spacing

Simulated with a 20 mm ball on a flat lid at the highest amplifier setting, for 12 x 12 points:

| film | spacing | lightest press felt | first point at full scale |
|---|---|---|---|
| `linqstat` 0.2 mm | 2 mm | 0.2 N | between 5 and 20 N |
| `linqstat` 0.2 mm | 3 to 4 mm | 0.05 N | between 1 and 5 N |
| `textile` 0.15 mm | 2 to 4 mm | below 0.05 N | above 20 N |

- Start with `textile` for hands and grippers. Then run your own case (skill opentac-simulate); this table is only a start.
- Spacing: half the smallest detail, or finer. Points are 0.2 to 0.3 mm smaller than the spacing and at least 1.5 mm.
- `velostat` 0.1 mm has no measured response: forces can be simulated, readings cannot.
- One board has one spacing.

## 4. Lid

| lid | `case=` | reads |
|---|---|---|
| flat | nothing | how hard and where |
| cut along the points | `{"hatch": True}` | the same, spread less |
| bumps | `{"bumps": True}` | also sideways force, one bump on 2 x 2 points |

For bumps choose a spacing of 2 to 2.5 mm and an even number of rows and columns; with an odd number the bumps at the edge sit on one or two
points and cannot tell a direction. Print lids in TPU 85A to 95A. A hard lid reads no sideways force.

## 5. Grid and cable

- Up to 15 rows and 15 columns: 30-pin board, two stacked boards of 16 x 22.8 mm, fixed amplifier.
- Up to 30 and 30: 60-pin board, 37 x 34.3 mm, five amplifier steps down to 1/148. Take it with `readout_board="60pin"` when light and
  heavy presses both matter, even for a small grid.
- More than 30 in one direction does not exist. Use a wider spacing or two sensors.
- The cable leaves where the product has room: a straight edge of 20 mm (30-pin) or 32 mm (60-pin), and 12 mm or more to the connector.
  `cable_length_mm=` makes it longer. Never bend it over the stiff end.
- Points begin 2 to 3 mm inside the outline, on the cable's side up to 7 mm, more where the corners there are round. Let the cable leave on a
  side that need not feel. A press on a far corner reads a third to a half of its force.
- The readout board, its USB plug and the bend of the cable need a place in the housing. Put them in the assembly.

## 6. Look at the result

`result["errors"]["violations"]` has to be 0. Anything else means crossed wires or points that are not connected: widen the spacing or let the
board grow; trying again changes nothing. Read `result["warnings"]`, open preview.svg, and state `result["points"]` and the size of the
case as built, not as asked. `result["report"]` names the connector.

Put it on the part. touch.glb has the frame of the outline, so it takes the position of the face:

    ovparts.assembly("assembly.glb", [{"file": "case.glb"}, {"file": "touch.glb", "at": (0, 0, 6)}])

Rules beyond this (outlines with notches, custom tails): ~/.openvertical/toolbox/opentac/.claude/skills/opentac/SKILL.md. Two things there
are wrong in this version. Its `with_flat_cable_edge` swaps right, top and left; `ovtouch.make` corrects that. Its `mesh.surfaces` can list
one face of an STL several times and leave others out.
