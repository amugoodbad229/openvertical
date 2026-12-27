---
name: aero-eddies
description: Workflows for separated air and the eddies themselves. Stall and beyond, slats and flaps, transonic buffet, detailed turbulence (LES, DES, DNS) and the noise of air.
---

# Separated air, eddies, noise

Read aero-study first, and "Time comes first" in aero-moving. Steady methods model every eddy. Once large eddies make the force, their answer is a guess, however smooth it looks. Each workflow below finds the point where that happens.

## Stall

1. Steady, in small steps of the angle, each started from the last one. Near the highest lift a start from rest can end in another flow.
2. Go back down as well. A gap between the two branches is real and belongs in the report.
3. Watch where the air leaves the surface and how that point moves: from the rear (gentle) or from the nose (sudden).
4. At low Reynolds numbers a bubble at the nose decides. It needs a transition model and a scheme with little damping, or it disappears.
5. The answer ends at the first angle where the force no longer settles, or two turbulence models part. Say this angle.
6. Beyond it: measured data for flat, stalled sections, or eddies in 3D over some chords of span. 2D over time gives far too much force.

## Slats and flaps

1. Each part has its own Reynolds number and its own wake. The wake of the front part must reach the next one, so the cells follow it.
2. One low angle first, all layers attached: compare the pressure on each part, not only the sum.
3. Then climb as for stall. On a whole wing steady methods are known to fail near the highest lift, on any mesh. Stop before and say so.
4. Gap and overlap are the design. Vary them together, they trade.

## Buffet: a shock that swings

1. Steady runs up in lift. Note where separation behind the shock joins the rear edge: the onset is near.
2. Choose a turbulence model that can show it. The usual ones often stay steady, so no swing is no proof. Check on a section with measured buffet first.
3. Over time from the last steady answer, with a sharp scheme and steps small against the time the air needs for one chord.
4. Several swings after the start has gone. Then angle by angle to the onset.
5. Report the onset as a range over model and step, the frequency with its miss on the known case.

## Detailed turbulence

1. What is needed from the eddies: a mean, a spectrum, a peak? A mean often does not need them.
2. Smallest eddy and layer at the wall from the Reynolds number, so cells, steps and hours. Choose from that: all eddies, large ones only, or large ones away from the wall (DES). On a graphics card `ovair.py` does the large ones in minutes where sharp edges fix the separation; its head says where it fails.
3. Prove the scheme on a decaying flow without walls: the loss of energy computed in two ways must agree. The gap is what the grid eats.
4. The air that comes in brings its own eddies if the real one does.
5. Check that enough is resolved: spectrum, and share of the energy the grid carries.
6. Average after the start has gone, and give the error of the mean from separate stretches.
7. Show the eddies of one moment, moving. A mean picture has none left. Numbers come from the mean, the picture from the moment.

## Noise

1. Tone or hiss? A tone comes from something regular and can be computed cheaply. Hiss needs the eddies.
2. Is the thing small against the wavelength? Then the changing force on it is the source: compute the flow, take the sound from the force (Curle). Otherwise from a surface around it (Ffowcs Williams and Hawkings), or directly.
3. Direct sound: the wave is tiny against the flow. Fine cells to where you listen, a soft border behind, and a test that nothing comes back.
4. Sound in 2D and 3D fades differently. Convert, and use the length over which the vortices swing together.
5. Report frequency, level with its reference, distance and direction. Frequencies are good, levels vary much between studies.
