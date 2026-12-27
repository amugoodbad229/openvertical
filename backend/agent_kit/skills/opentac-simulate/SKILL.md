---
name: opentac-simulate
description: Simulate what a touch sensor reads when something presses, twists or slides on it. Lightest and hardest press, position, sideways force, and how far each number can be trusted.
---

# Simulate a touch sensor

Run it on the delivered folder, so a changed sensor gives new answers:

    read = ovtouch.press("touch", 5.0, "sphere", at=(12, 18), radius_mm=10)

| key | meaning |
|---|---|
| `force_n`, `xy` | newtons on each point, and where the points are |
| `read_n` | their sum. Less than the press means part of it missed the points |
| `centre` | where the sensor believes the contact is |
| `counts` | readings of the weakest and the strongest repeat that was measured, 0 to 3884 |
| `felt` | points clearly above the noise, even in the weakest repeat |
| `full` | points at the end of the scale in the strongest repeat |
| `beyond` | points pressed harder than the film was ever measured |

The model follows the lid that was made: foam for flat and cut lids, bumps for a lid with bumps. Do not choose it yourself.

## Presses worth running

1. The lightest press of the goal, with the smallest thing that touches: `felt` is at least 1.
2. The hardest press: `full` is 0. If not, change the film or use the 60-pin board and pass its step as `gain` (1/3.1, 1/10, 1/38, 1/148).
   Check the lightest press again at the same step, unless the board switches steps within a frame (HDR, 60-pin only).
3. In the middle, at every corner of the area, and between points: the error of `centre`, and `read_n` against the press.
4. Two contacts at the smallest distance of the goal: add the two `force_n` and look for a valley between them.
5. The tools and shapes that really touch it. Flat and cut lids: `sphere`, `disc`, `bar` (`length_mm`, `angle_deg`). Bumps: `sphere`,
   `cylinder`, `plane`.

## Sideways force, only with bumps

    model = ovtouch.sensor("touch", e_eff_mpa=15, mu=1.0)
    frames = model.twist([0, 0.25, 0.5, 1, 2], force_n=8.0, radius_mm=250.0)
    change = model.decode_shear(frames[-1]) - model.decode_shear(frames[0])       # newtons (x, y) on each bump, in model.bump_xy_mm

- Always subtract the frame before the turn: a round object shows sideways force while it only presses.
- The thing has to touch several bumps. A 20 mm ball sits on one, and turning it reads 0. A small ball between bumps touches nothing, and
  the model says that the force cannot be reached. That is a real gap: use a finer spacing or a flat lid.
- Leave out what `model.degenerate_axes()` marks.
- The stiffness of printed TPU is not known. Run `e_eff_mpa` 3, 15 and 44 with `mu` 0.7 and 1.2 (in `press`: `material={"e_eff_mpa": 3}`)
  and report the worst.
- Near slipping, the value read is 73 to 100% of the real sideways force, because a corner of the bump lifts off.

## Check the model first

These have known answers: the points add up to the press within 2% in the middle of a flat lid; `centre` lies within 0.3 mm of a ball in the
middle; a bump that slips carries `mu` x its load.

## How far to trust it

- Foam model, compared by its makers with real presses: the centre was off by 1.6 mm in the middle case, the contact area 1.4 times too
  large. It was measured under a layer of foam, not under a printed lid. It knows no time, no creep, no hysteresis.
- Bump model: never compared with a real sensor. It ranks designs and shows trends. A pass is a prediction.
- Readings: the same press varies by 30% from one time to the next, and the makers do not state the amplifier setting they measured at. Keep
  a factor of 2 to every limit on readings. Under bumps the readings come out too high.
- For a rolled sensor these numbers hold for the flat state only.

In simulation.json write newtons and positions as results, and readings as estimates. A requirement such as "accurate to 5%" cannot pass
here: mark it as needing a calibrated sample (skill opentac-build).
