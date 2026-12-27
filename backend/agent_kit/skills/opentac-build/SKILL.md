---
name: opentac-build
description: Turn a designed touch sensor into a real one. Ordering the flexible board and readout board, film and prints, assembly, first readings, and calibration to newtons.
---

# Order, build and calibrate

Write this for the person who will do it, into the delivery notes. Never flash a board, order or pay for anything yourself.
Names and prices are from OpenTac's documentation of October and November 2026; tell the reader to check them.

## Before ordering

Print printable_1to1.pdf at 100%. Its ruler has to measure 100 mm. Cut it out, lay it on the part, lead the tail to the readout board.

## The flexible board (JLCPCB, upload the zipped gerber folder)

| option | choose |
|---|---|
| Base material | Flex |
| Layers | as designed, 2 or 4 |
| Gold fingers | Yes, thickness 0.3 mm |
| Stiffener | Polyimide, 0.20 mm for 2 layers; for 4 layers ask which gives 0.3 mm in total |

- The stiffener goes on top, the side of the points. The contacts are on the bottom. Its size is in the drawing layer: 6 mm deep, 16.6 mm wide
  (30-pin) or 31.6 mm (60-pin). Total 0.30 mm +/- 0.05 at the connector.
- If they ask about narrow bridges in the cover film between points: they may merge into one opening. Gaps of 0.2 mm in the points are meant.
- Example, five boards of 89 x 60 mm: $16 with 2 layers, $105 with 4, plus shipping.

## Readout board

KiCad projects, parts lists and placement files are in the OpenTac repository: `hardware/readout_30pin/production` and
`hardware/readout_60pin/production` (https://github.com/opentac/opentac, CERN-OHL-P-2.0). About $375 for five, assembled, of either kind.

## Film and prints

| `film=` | product |
|---|---|
| `linqstat` | LINQSTAT MVCF-8S10K or MVCF-8S50K, 0.2 mm |
| `textile` | Yunjia conductive fabric 220 g/m2, 90% conductive fibre and 10% spandex, 0.15 mm |
| `velostat` | Velostat, 0.1 mm |

Another film means a new `make()`, because the pocket has to fit, and a new calibration. Cut it with velostat/velostat_cut.dxf, or fold
velostat_fold_template.pdf around it and cut with scissors. Print both halves in TPU 85A to 95A, flat side down, in layers of 0.1 mm so that
the pocket gets its depth.

## Assembly

1. Thin double-sided tape on the back of the board, press it into the tray, points up.
2. The film on top. It covers every point.
3. Press the lid on all the way around until the rib holds.
4. Open the latch of the connector. The tail goes in straight to the stop, stiffener up, contacts down. Close it.
5. An extension needs a flat cable with contacts on the same side at both ends (type A), 0.5 mm pitch, 30 or 60 pins.

## First readings

In a copy of the repository, with the board on a USB data cable:

    uv run opentac flash                     once per board
    uv run opentac setup FOLDER/manifest.json     whenever another sensor is plugged in
    uv run opentac view                      then b with nothing touching sets zero; add --shear for a lid with bumps

Press each corner and see it light up in the right place. Mirrored: wrong cable type. A dark row or column: the tail is not fully in. Many
points at the top: `--set GAIN_SW=1`, 2, 4 or 8 on the 60-pin board, or `--hdr`.

## Newtons

The board gives readings from 0 to 4095. They become force only through a calibration of this stack: same points, film, lid and amplifier step.

1. Press the new sensor again and again for three hours first. Its readings at the same force climb during that time, then hold.
2. Press with known weights or a load cell at ten or more loads over the whole range, up and down, at several places, three times each.
3. Fit force = a x (reading - zero)^b for one point, on two of the three rounds. The third round gives the error to report.
4. Repeat the zero before every use, and the calibration when the film or lid changes.

With bumps, load sideways too and fit x and y separately. The makers reached 0.11 to 0.16 N on a patch of 4 x 4 points, on the data they
fitted. Do not promise better.
