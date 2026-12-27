# How I used Nexus — OpenVertical

## Submission answer

I used Nexus Auto through ChatGPT with Codex inside T3 Code to build and debug OpenVertical, a workbench for mechanical, electrical, and robotics engineers. My goal was to turn a design brief into a comparison with evidence, instead of making engineers piece together results across tools. I used Nexus to connect parametric CAD, clearance and assembly checks, PCB layout and design-rule checks, structural and thermal FEA, and mesh convergence. It helped me integrate airflow and heat transfer, magnetostatic field analysis, RF and time-domain electromagnetic checks, and add robot joint tracking, vibration benchmarks, rigid-body and filament contact, material fracture, and free-surface fluid replays. I also used it to write verification tests and surface their results in the UI. Nexus Auto routed the coding work without manual model selection; the engineering computations ran in local solvers.

## What I had in mind

“I’m Ayman Khan, a mechanical engineer from Bangladesh, pursuing my master’s in robotics at Ritsumeikan University in Japan, focused on embodied AI. I wanted a single place to go from an engineering objective to a design comparison and then see why a candidate passed or failed. I started with a cooling duct and its board, then added a mounting tab, a ventilation grille, and a simulated seven-axis arm to show that the workbench isn’t tied to one product.”

## What the demo shows

- **Design and manufacturing:** parametric solid CAD, STEP export, feature validation, wall thickness, clearance, swept disassembly, and board routing and connectivity checks.
- **Continuum and field analysis:** structural FEA, thermal load sensitivity, three-grid convergence, aerodynamic estimates, laminar airflow through CAD sections, heat transfer, static magnetic fields, RF transmission-line estimates, and 2D time-domain electromagnetics.
- **Robotics and material behavior:** scripted joint tracking and actuator loads; vibration benchmarks; rigid-body and filament contact; fracture and free-surface flows.
- **Verification:** separate, inspectable reports and replays. The live cooling-duct run and the saved thirteen-check verification suite are distinct.

## A concrete Nexus example to explain aloud

“One example is the half-depth grille comparison. I used Nexus Auto with Codex to wire both CAD depths into the same airflow setup, add coarse and fine mesh runs, and bring pressure drop and convergence into the workbench. That pattern then carried across the structural, electromagnetic and robotics examples. The numerical results came from the local solvers.”

Only use that example if it matches the Nexus work you can substantiate with your build history. In public copy, distinguish the 13 checks from independent physical validation, and describe the material and fluid animations as saved replays.

## Which video to share

The cinematic cut is a short promotional edit from actual footage, with quiet foley and no narration. The longer [goal-to-results recording guide](../goal-first/NARRATION.md) is for the human-narrated Buildathon recording; do not substitute the promo.
