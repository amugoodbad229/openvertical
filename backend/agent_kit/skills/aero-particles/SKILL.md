---
name: aero-particles
description: Workflows for drops, ice, dust and spray that air carries. Which particles hit a surface or are caught, icing of wings and wires, rain, cyclones, filters and bent ducts, dust that settles, erosion.
---

# Drops, ice and dust in air

Read aero-study first. Sand that lies or flows as a heap and splashing water belong to String World.

## Three numbers first

1. Stokes number: time a particle needs to follow, against the time the flow gives it. Far below one it goes with the air, far above it flies straight. Only between them is there much to compute.
2. Reynolds number of the particle: simple drag holds only far below one. Very small ones slip.
3. Load. Little dust: air first, then particles in it. Much: both together. Crowded: they also hit each other. Say which one you assume and why.

Test the drag law with a falling particle against its known end speed before using it.

## How much hits a surface

1. Air around the body. Large drops hardly notice the layer at the wall, small ones do.
2. Start a row of particles far enough ahead, with the speed of the air there. Move the start once.
3. The paths that just miss give the share caught. Neighbours at the start against where they land give it place by place.
4. Known case: a cylinder, for which there are measurements and a standard for ice on wires (ISO 12494). Then the real shape.
5. All sizes of the cloud with their shares, not only the middle one. Double the number of particles.
6. Large drops splash and break up. Without a model for it the result is an upper limit.

## Ice

1. Water caught, place by place.
2. Heat balance there: does all of it freeze at once, or does some run back? This decides the kind of ice.
3. Grow it in steps and renew air and drops with the new shape, until more steps change nothing.
4. The iced shape is rough and stalls early: only its attached range can be computed with trust.
5. Cold clear ice shapes are good, wet ones with horns are rough guesses. Certified icing needs a test.

## Bends, cyclones, filters

1. Hand formula first for the size that is half caught and for the loss of pressure.
2. Air alone, and right before any particle: loss of pressure and speed across the middle against a measurement. In strong swirl the usual two-equation models put the vortex wrong. Take one that knows directions, or eddies over time.
3. Particles with the turbulence and without. A large gap means that the small sizes are uncertain.
4. What happens at the wall: stuck, bouncing, picked up again. Vary it; it often matters more than the mesh.
5. Enough particles of each size that a second throw gives the same curve.
6. Report the curve over size, the half-caught size, the loss of pressure, and the smallest size you trust.

## Erosion

Speed, angle and number of hits from the paths, then a wear law measured for that pair of materials. Without it only the places are known, not the depth.
