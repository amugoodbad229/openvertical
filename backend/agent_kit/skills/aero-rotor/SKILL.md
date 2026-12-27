---
name: aero-rotor
description: Workflows for things that turn in air. Choosing or designing a propeller, drone rotor, fan or wind turbine, its thrust, torque and efficiency, and what its wake does to things around it.
---

# Propellers, fans, turbines

Read aero-study first. Write down which definition of the coefficients you use: propellers, helicopters and turbines differ.

## Choose or size one

1. Ideal power from the disc and the thrust. It shows at once whether the diameter is right: the disc matters more than the blades.
2. Tip speed: limits from noise and Mach number.
3. Match with the motor: where torque and turns of both meet, at every speed of the mission, not only at one.

## Performance over speed: blade elements

1. Chord and twist along the blade from measurement, the maker's file or the CAD. The pitch printed on a propeller is not the twist.
2. Reynolds and Mach number of every ring. They differ much between hub and tip.
3. Lift and drag of sections at those numbers, over all angles the ring meets. The rotor cannot be better than its sections: prove one of them against a measurement first, and spend the effort here.
4. Balance of momentum and blade force in each ring, with losses at tip and hub, and the known corrections for stalled sections near the hub and for strongly loaded discs.
5. Compare with a measured rotor of similar size, over the whole range. Standing still is the hardest point, state it apart.
6. Double the number of rings. Then vary what is uncertain: twist, section data, turbulence of the air.

## The real blade in 3D

1. Only when the wind comes along the axis is the flow steady in a frame that turns with the blade: one blade with periodic sides.
2. Otherwise, or with a wing, arm or tower near: the mesh turns and every angle counts. Estimate the days before.
3. Side, front and rear borders move the thrust, often more than the mesh. Vary them first.
4. Small blades: resolve the layer at the wall, because torque is mostly friction there.
5. Turbulence models differ in thrust by more than the mesh does. Run two at one speed and choose with a measured propeller, not by habit.
6. Report the thrust of blade and hub apart.

## Its wake on other things

A disc that pushes the air (thrust and swirl spread over the ring) is enough for wings, bodies and rooms some way behind. Check that thrust and flow through the disc agree with momentum theory. Not for noise or for parts close to the blades.

## Checks that catch most mistakes

Power larger than the ideal power. Efficiency below the ideal one at that load. At fixed ratio of speeds the thrust goes with the square of the turns. The sum over the blade equals the total. Sense of rotation and sign of the twist: look at the picture.
