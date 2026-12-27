---
name: aero-moving
description: Workflows for air that changes in time and parts that move or bend in it. Vortex shedding, things that shake in the wind, gusts, pitching and damping, stability, wings that bend, divergence and flutter.
---

# Moving air, moving parts

Read aero-study first. Exact calls are in the head of `ovflow.py`.

## Time comes first

List the times: air passing the chord or width, the expected swing, each own frequency of the structure, the motion that is forced. Two that lie close together are the study. If all are far apart, a steady answer is enough.

For every flow over time:

1. Choose the step from the fastest thing that matters, then halve it once with the mesh kept.
2. Every step must settle before the next. Look at the inner history, not only at the force.
3. Throw the start away, and show that it is over: two later stretches give the same mean and swing.
4. Average whole periods. Report mean, swing, frequency and how many periods.
5. 2D is honest only while the wake is two-dimensional. Above that the swing is too large; use measured numbers for the frequency or go to 3D.

## Vortices and what they shake

1. Frequency from measured Strouhal numbers at the real Reynolds number. Compute the wake only in the range where the method holds, as proof.
2. Own frequencies of the part with its real supports: compute clamped and hinged, the truth lies between.
3. Speeds where the two meet, for each mode, up to one mode beyond the highest wind.
4. Size of the swing depends on mass and damping. Damping is measured, not computed: name the test.
5. Remedy: another frequency, more damping, or a shape that breaks the vortices. Compute it again.

## Gusts

1. Shape and length of the gust from the rule or the place. Try several lengths, the worst one goes with the size and the own frequency.
2. Quick answer from theory (Kuessner) with the lift slope of the wing.
3. Compute it when the gust is large, near stall or near Mach 1. First a small gust, which must agree with theory.
4. Loads: with the structure allowed to bend and move.

## Stability and damping

1. `ovaero.derivatives` about the centre of mass, for the most forward and rearward one.
2. Stable means the moment turns back towards balance. Give the distance in chords, not a yes.
3. Damping from a small forced motion at the real frequency: the part of the moment in step with the angle is stiffness, the part a quarter period ahead is damping.
4. Do a very slow motion first. It must give the steady answers.

## Wings that bend

1. Load from the air, onto the structure, new shape, load again. Total force and moment must be the same on both sides at every exchange.
2. Stop when the shape stands still. If it grows in every round, you are above the divergence speed.
3. The bent wing carries other loads than the drawn one: strength is judged on the bent one.

## Flutter

1. Mass, centre of mass, inertia and stiffness from this design. The own frequencies of the simple model must match the finite element model.
2. `ovaero.flutter` for slow, attached air. Find the lowest speed over height, loading and a range of stiffness and mass.
3. Near Mach 1 the safe speed dips. Then the air forces come from forced motions of the section, one for bending and one for twist at two or more frequencies around the expected one, put into the equations of motion.
4. Separated air: published predictions scatter there more than the value itself. Do not give a number without a test.
5. Compare with the margin the rules ask for. Below it, change the design and start at step 1. More bending stiffness alone can make it worse.
