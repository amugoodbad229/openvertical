---
name: aero-fast
description: Workflows for fast air and gas. Wings near Mach 1, supersonic bodies, nozzles and jets, grids and intakes that may choke, heating by friction, blunt noses at very high speed.
---

# Fast air

Read aero-study first. Exact calls are in the head of `ovflow.py`.

## Wing or section with shocks

1. Without friction first: where is the shock, how strong is it. This takes minutes and tells where the mesh must be fine.
2. With friction. The layer moves the shock forward, so lift drops. For a whole wing on a small computer take friction from sections and say so.
3. Compare the pressure along the chord and the place of the shock with the known case. Lift alone can be right for the wrong reason.
4. Is the shock strong enough to lift the layer off (local Mach number above about 1.3)? Then turbulence models disagree. Run two and report the span. If the force swings, go to buffet in aero-eddies.
5. Sweep the Mach number, not only the angle: drag rises steeply, and a design point beside the rise is a poor one.

Drag of a whole wing is a sum: shocks and lift, friction, thickness, mesh error. Give the parts.

## Supersonic body

1. Hand answer: oblique shock or cone tables, linear theory for thin wings.
2. Attached or standing off? Compare the nose angle with the largest one a shock can stay attached to.
3. The border only has to lie outside the shock. No wave may come back from it onto the body.
4. Cells follow the shock. Move the refined region where the first run shows it.
5. The base behind the body has its own drag and is the least certain part. Report it apart.

## Nozzle, jet, duct

1. One-dimensional flow first: throat area, pressure ratio, does it choke, where does a shock stand.
2. Give total pressure and temperature at the inlet and static pressure outside.
3. Mass in equals mass out, and total temperature stays. These are the first checks, before thrust.
4. A nozzle at the wrong back pressure separates inside. That flow can lean to one side: compute all of it, not half.

## Passages that may choke

Grids, lattices, intakes, rows of blades, plates with holes.

1. Smallest open area from the CAD, less the layers on the walls, against the area the flow needs (`ovaero.open_area`).
2. Far from the limit: normal study. Near it a small change of wall thickness changes everything: make the tolerance of the part an input and run both ends.
3. Look at the Mach number inside, passage by passage. The passages do not choke together.
4. Just around choking, steady answers can be wrong while they look settled and fine meshes agree. Trust them only where a measurement of a similar thing confirms them, and leave the gap open.
5. Many small holes: compute one with periodic sides, use its loss for the whole plate, then check the plate as a whole.

## Heating

1. Is the layer laminar or turbulent, and where does it change? That matters more than anything else. If unknown, compute both and design for the worse.
2. Flat stretch by hand (reference temperature method), nose with Fay and Riddell.
3. The wall needs a temperature. When the part heats up, exchange heat flux and wall temperature with a heat simulation until both stand still.
4. Cells at the wall decide the heat flux. Halve the first one alone and see. Heat settles long after lift: watch the heat, not the lift.
5. Places where a shock meets a wall are the hottest and the least certain in every steady method. Give them a margin of their own.

## Very high speed

1. Temperature behind the shock first. It says whether air still has a constant heat capacity and whether it falls apart.
2. A constant one places the shock too far out. Name which chemistry is missing, or use a solver that has it.
3. Grid lines along the shock and a scheme that does not grow a false spike on the axis. Compare the distance of the shock with a published formula.
4. Very thin air: Knudsen number. The usual equations end there, particle methods begin.
