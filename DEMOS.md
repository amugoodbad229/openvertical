# OpenVertical demo library

[New: PCB design, fault tests, granular flow and rigid contact](https://github.com/amugoodbad229/openvertical/releases/tag/pcb-granular). See the [PCB project and receipts](runs/pcb_filter/README.md), [dry sand setup](runs/granular_study/README.md), and [Newton/Warp contact test](runs/newton_contact/README.md).

[![Routed two-channel filter board](media/demo/pcb-granular/poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/pcb-granular)

[Chaptered narration for the PCB and granular bench](media/demo/pcb-granular/NARRATION.md).

[52-second cinematic cut](https://github.com/amugoodbad229/openvertical/releases/tag/cinematic-proof) · [What OpenVertical is and how Nexus was used](media/demo/cinematic/NEXUS_AND_STORY.md)

[![Panda arm tracking in the cinematic cut](media/demo/cinematic/cinematic-poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/cinematic-proof)

**Start here:** [Goal to results, 4:18](https://github.com/amugoodbad229/openvertical/releases/tag/goal-to-results) opens on an empty study, shows the goal being typed and the comparison actually running, and then visits the CAD, grille and [Panda arm](runs/panda_study/README.md) studies. The long solver wait is sped up and labelled. The [narration guide](media/demo/goal-first/NARRATION.md) distinguishes the fresh run from saved evidence.

The complete evidence walkthrough is [openvertical_all_tasks_silent.mp4](media/demo/openvertical_all_tasks_silent.mp4): **4:55, 1920 × 1080, 30 fps, H.264, no audio**. It covers all thirteen engineering checks in order. The timed narration is in [ALL_TASKS_NARRATION.md](media/demo/ALL_TASKS_NARRATION.md).

[![Watch the full walkthrough](media/demo/tasks/00-introduction-poster.jpg)](media/demo/openvertical_all_tasks_silent.mp4)

**Full video:** [Watch or download the MP4](media/demo/openvertical_all_tasks_silent.mp4). Every task is also available as a separate 20-second clip below. These are silent visual tracks built from the saved reference evidence; they are not narrated demos.

## Introduction

Ayman Khan introduces OpenVertical and the engineering checks covered.

[![Introduction](media/demo/tasks/00-introduction-poster.jpg)](media/demo/tasks/00-introduction.mp4)

[Watch the 15-second introduction](media/demo/tasks/00-introduction.mp4)

## 01 · CAD design / B-Rep

Parametric solid modelling and manufacturability. Five of five required features matched; STEP volume 19,775 mm³; manufacturability review 8 pass and 0 fail.

[![CAD design / B-Rep](media/demo/tasks/01-cad-design-poster.jpg)](media/demo/tasks/01-cad-design.mp4)

[Watch the CAD design clip](media/demo/tasks/01-cad-design.mp4)

## 02 · CAD analysis / Runout DFA

Clearance, wall thickness and swept disassembly. Clearance 0.12 mm; minimum wall 1.50 mm; swept withdrawal PASS; 0 clashes on the variant.

[![CAD analysis / Runout DFA](media/demo/tasks/02-cad-analysis-dfa-poster.jpg)](media/demo/tasks/02-cad-analysis-dfa.mp4)

[Watch the CAD analysis clip](media/demo/tasks/02-cad-analysis-dfa.mp4)

## 03 · ECAD and cross-domain coupling

The board audit finds 15 footprints, no DFM violations and no native DRC errors. Four mounting holes and a 15.889 W heat load pass to the mechanical and thermal models.

[![ECAD and cross-domain coupling](media/demo/tasks/03-ecad-coupling-poster.jpg)](media/demo/tasks/03-ecad-coupling.mp4)

[Watch the ECAD coupling clip](media/demo/tasks/03-ecad-coupling.mp4)

## 04 · Thermal and structural FEA

The variant holds a junction temperature of 52.92 °C and a stress safety factor of 188.62. A 1.5× heat probe reaches 66.87 °C.

[![Thermal and structural FEA](media/demo/tasks/04-thermal-structural-fea-poster.jpg)](media/demo/tasks/04-thermal-structural-fea.mp4)

[Watch the thermal and structural FEA clip](media/demo/tasks/04-thermal-structural-fea.mp4)

## 05 · Aero, magnetics and RF

Blade section CL 0.562 and CD 0.119; lift-to-drag 4.73; Lorentz force 19.53 N; Br 1.046 T; worst return loss −18.82 dB.

[![Aero, magnetics and RF](media/demo/tasks/05-aero-magnetics-rf-poster.jpg)](media/demo/tasks/05-aero-magnetics-rf.mp4)

[Watch the aero, magnetics and RF clip](media/demo/tasks/05-aero-magnetics-rf.mp4)

## 06 · Mesh convergence / GCI

Three grids with 126 / 238 / 462 degrees of freedom. Fine-grid GCI 0.082%, below the 1.5% limit; Richardson extrapolation 52.882 °C.

[![Mesh convergence / GCI](media/demo/tasks/06-mesh-convergence-gci-poster.jpg)](media/demo/tasks/06-mesh-convergence-gci.mp4)

[Watch the mesh convergence clip](media/demo/tasks/06-mesh-convergence-gci.mp4)

## 07 · STRING solver verification

Four-chain residual 4.7 × 10⁻¹⁵; A4 harp 0.696 µm RMS error.

[![STRING solver verification](media/demo/tasks/07-string-solver-poster.jpg)](media/demo/tasks/07-string-solver.mp4)

[Watch the STRING solver clip](media/demo/tasks/07-string-solver.mp4)

## 08 · Parallel candidate evaluation

Two candidates run through the same checks with 21.2 s of overlap between evaluation windows. The baseline fails and the modified variant passes.

[![Parallel candidate evaluation](media/demo/tasks/08-parallel-candidates-poster.jpg)](media/demo/tasks/08-parallel-candidates.mp4)

[Watch the parallel candidates clip](media/demo/tasks/08-parallel-candidates.mp4)

## 09 · PCB routing and DRC audit

Zero violations and zero unconnected items with KiCad 10.0.8 and Kelvin 0.2.0. Board SVG export is 58,779 bytes.

[![PCB routing and DRC audit](media/demo/tasks/09-pcb-routing-drc-poster.jpg)](media/demo/tasks/09-pcb-routing-drc.mp4)

[Watch the PCB routing and DRC clip](media/demo/tasks/09-pcb-routing-drc.mp4)

## 10 · CFD and heat transfer

Channel-flow peak is 1.45× inlet. Transient conduction mean temperature is 350.0 K across a 95.0 K span.

[![CFD and heat transfer](media/demo/tasks/10-cfd-heat-transfer-poster.jpg)](media/demo/tasks/10-cfd-heat-transfer.mp4)

[Watch the CFD and heat transfer clip](media/demo/tasks/10-cfd-heat-transfer.mp4)

## 11 · FDTD electromagnetics

A 2D Yee-grid vacuum pulse travels at 1.026× the reference speed. PEC reflection −0.53 and boundary field 0.0.

[![FDTD electromagnetics](media/demo/tasks/11-fdtd-electromagnetics-poster.jpg)](media/demo/tasks/11-fdtd-electromagnetics.mp4)

[Watch the FDTD electromagnetics clip](media/demo/tasks/11-fdtd-electromagnetics.mp4)

## 12 · MuJoCo rigid-body contact

The sphere settles in 649 contact steps. Peak contact force 306.6 N; final height 0.050 m; energy drops from 4.905 J to 0.488 J.

[![MuJoCo rigid-body contact](media/demo/tasks/12-mujoco-contact-poster.jpg)](media/demo/tasks/12-mujoco-contact.mp4)

[Watch the MuJoCo contact clip](media/demo/tasks/12-mujoco-contact.mp4)

## 13 · STRING World simulations

Bread tear into two fragments with 0.463 m separation; dam break 15,058 particles; water pour 57,796 particles; filament contact 60 frames.

[![STRING World simulations](media/demo/tasks/13-string-world-poster.jpg)](media/demo/tasks/13-string-world.mp4)

[Watch the STRING World simulations clip](media/demo/tasks/13-string-world.mp4)

## Closing

All 13 checks passed with 498 assertions. Repository and Nexus Auto note.

[![Closing](media/demo/tasks/14-closing-poster.jpg)](media/demo/tasks/14-closing.mp4)

[Watch the closing clip](media/demo/tasks/14-closing.mp4)
