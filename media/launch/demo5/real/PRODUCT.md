# OV-MTC — the end-to-end product behind the demo

The demo is about **one product: a bench-top multi-physics test cell**. It is not a single solid part. It is a small machine that holds a sample and runs several physical tests on it — liquid, air, load, heat, magnetic field, powder and drop — with its own sensor board, cooling duct, intake grille, carrier and verification harness.

**One line:** *OV-MTC is a compact, liquid-capable sample cell that lets one workbench design it, test it, and prove every subsystem before anything is built.*

## System architecture

```
                         +-----------------------------------------------+
                         |            OV-MTC TEST CELL                   |
                         |                                               |
   LIQUID LOOP  -------->|  [ sample well / fluid channel ]              |<-------- POWDER BED
   (flow, pressure drop, |      |                                        |          (granular sample
    conduction)          |      +-- thermal jacket --+                   |           cell, MPM)
                         |      |                     |                   |
   AIRFLOW  ------------>|  [ intake grille ]   [ 14-fin cooling duct ]  |<-------- DROP FIXTURE
   (ventilation,         |      |                     |                   |          (sphere + block
    electronics cooling) |  [ carrier / load frame ] [ sensor PCB ]       |           contact)
                         |      |                     |                   |
   MAGNETIC / RF  ------>|  [ probe coil ]       [ dual RC front end ]   |<-------- LOAD FRAME
   (flux, S11, FDTD)     |      |                     |                   |          (30 N tip load)
                         |      +------ controller / harness ------------+|
                         +-----------------------------------------------+
```

## Subsystems and the verified study behind each one

| # | Subsystem of the cell | What it does in the product | Verified study in this repo | Key measured result |
| --- | --- | --- | --- | --- |
| 1 | **Carrier / load frame** | Holds the sample well and takes the 30 N tip load | `runs/mounting_tab` (STEP + STL + FEA + airflow + magnetics) | 5,440 mm³ solid; 102,000 tets; tip 0.194 mm at 30 N; reaction 30.0 N; residual 5.2e-9 N; 65,280→102,000 mesh change 2.26% |
| 2 | **Sensor / signal-conditioning board** | Reads the cell's two sensing channels and filters them | `runs/pcb_filter` (dual-channel RC filter) | 32×24 mm, 6 footprints, 5 nets, 18 tracks, 1 kΩ + 100 nF, fc 1.59 kHz; 9 opens before route → 0 after; 0 DRC violations; bridge control 3 violations; removed-trace control 2 opens |
| 3 | **Cooling duct / electronics bay** | Removes heat from the cell electronics | Reference electronics-cooling study (check 4 + check 6) | 15.889 W heat load, 14 fins; Tj 52.92 °C (gate < 55 °C); safety factor 188.62; mass 64.07 g; f1 28.0 kHz; 1.5× probe 66.87 °C; GCI 0.082% |
| 4 | **Intake grille** | Lets air into the cell without throttling it | `runs/grille_study` (50% chord) | 9 openings, 8 mm on 10 mm pitch, 64% open area; 40→20 mm chord: Δp 0.0297→0.0173 Pa (−41.9%); 52,480 / 58,240 fine cells |
| 5 | **Liquid path** | Carries the working fluid and conducts heat | OpenFOAM 2506 channel + conduction checks (check 10) | channel max velocity 1.45× inlet; conduction mean 350 K, span 95 K |
| 6 | **Powder / granular sample cell** | Tests granular media in the same well | `runs/granular_study` (Warp MPM, 64³) | 3,989 points, 96 frames, 35° friction; spread 8.1→19.6 cm; height 24.0→4.2 cm; floor bound 0.130 m |
| 7 | **Drop fixture** | Checks contact and settling | `runs/newton_contact` (Newton XPBD + Warp) | sphere r 0.12 m, block 0.20 m; 5 contact points; rest z 0.120 / 0.100 m; 0.000 m/s final speed |
| 8 | **Probe suite (aero, magnetic, RF, FDTD)** | Characterises the cell's field and flow environment | Checks 5 + 11, `runs/mounting_tab/magnetics.json` | CL 0.562, CD 0.119, L/D 4.73; Lorentz 19.53 N; Br 1.046 T; probe 3.58 mT (Δ 1.67%); S11 −18.82 dB, Z0 72.22 Ω; FDTD speed 1.026 c, PEC −0.53, boundary 0.0 |
| 9 | **Verification harness** | Records which design passes and why | `runs/verification_report.json` | 13 checks, 498 assertions on the saved reference run; parallel candidate overlap 21.2 s |

## How the tests run on one product

1. **Write the goal** in the chatbox; OpenVertical splits it into the checks the study needs and runs them together.
2. **Geometry and manufacturability** — carrier solid, clearances, walls, swept disassembly (checks 1–2).
3. **Electronics** — schematic, placement, routing, DRC and injected-fault tests on the sensor board (checks 3, 9).
4. **Structure and heat** — carrier stress and deflection; electronics junction temperature, safety factor, modal estimate and mesh independence (checks 4, 6).
5. **Fluids** — intake grille comparison, channel flow and heat conduction; liquid-column and pour replays from the saved simulation library (checks 10, 13).
6. **Fields** — airfoil estimate, magnetic force and flux, return loss, and a 2D FDTD wave check (checks 5, 11).
7. **Media and contact** — dry-sand collapse for powder samples and the XPBD drop fixture (checks 12–13).
8. **Decision** — the Workbench comparison, Data, Workflow and the Verification drawer show which candidate passed and the measured value behind every assertion.

## What is verified today, and what is still system design

- **Verified now:** every number in the table above comes from a saved run in this repository (the December 20, 2026 reference report, plus the bench studies listed). Those runs were executed on their own geometries and boundary conditions.
- **System design:** OV-MTC is the product definition that ties these verified subsystems together — the fluid well, powder well, drop fixture and probe suite share one carrier, one sensor board and one cooling path. A single coupled assembly simulation of the whole cell (for example a conjugate liquid–air–structure run on one mesh) has **not** been run yet, and no physical cell has been built. The demo shows the real workbench and its saved subsystem studies; the narration presents them as the cell's subsystem dossier.
- **Reference-run note:** the app header and drawer show the saved 13/13 · 498/498 reference report. A fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 `run_001` Kelvin audit reported 23 findings and 15 unconnected items locally).

## Next build steps for the integrated cell

1. Parametric assembly CAD: carrier + sample well + duct + grille + board standoffs in one STEP assembly with an exploded view and mass roll-up.
2. One shared manifest: sample material, fluid, heat load, inlet speed, tip load and drop height feed every solver from the same inputs.
3. Coupled thermal–fluid run on the assembled well (conjugate heat transfer), then a coupled drop test of the populated board on the carrier.
4. Fabrication package: STEP/STL, Gerbers and drill files, BOM, and a bench test plan keyed to the same assertions.
