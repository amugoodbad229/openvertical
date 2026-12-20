# OpenVertical

OpenVertical is a local workbench for engineers who need to compare CAD, PCB, and simulation results without switching tools. Run a reference study, inspect the evidence for each check, or replay a physics simulation in the browser.

[**Watch the 53-second launch film**](https://github.com/amugoodbad229/openvertical/releases/tag/launch-film) · [Engineering evidence](runs/engineering_evidence/INDEX.md) · [Buildathon checklist](HACKATHON.md)

[![A STRING World bread-tear simulation in the OpenVertical launch film](media/launch/openvertical_launch_poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/launch-film)

The trailer uses OpenVertical screenshots and local simulation outputs with original sound effects. It is not the human-narrated submission demo.

## Try the workbench

Install Git, [uv](https://docs.astral.sh/uv/) and Node.js 24 with npm. The gateway uses Python 3.14; uv manages Python and the separate solver environments.

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --project backend
npm --prefix ui ci
uv run --project backend uvicorn backend.server:app --port 8000
```

In a second terminal, run `npm --prefix ui run dev` and open `http://localhost:5173`. Select **STRING** to play, pause, scrub, step through, or change the playback speed of four saved runs. Playback uses included frames; it does not rerun the solver or require an API key.

To run the engineering suite, clone [Runout](https://github.com/Axial-Compute/runout) into `vendor/runout` and [STRING](https://github.com/ExcitedButter/String) into `vendor/String`, put Kelvin and KiCad's CLI on PATH, and make Docker with `opencfd/openfoam-default:2506` available. The full reference study uses an NVIDIA CUDA GPU. Install the solver environments and local skill repositories before running it: See the [architecture and solver notes](openvertical_blueprint.md).

```sh
git clone https://github.com/BaratiLab/mechanical-engineering-skills skills/cad-mechanical
git -C skills/cad-mechanical checkout 119b1a946e2ea43784f5d045057b59757a1a7dd1
git clone https://github.com/aklofas/kicad-happy skills/ecad-pcb
git -C skills/ecad-pcb checkout 6b9767e19979cdef91631573753b1547efdbeab9
uv sync --project envs/cad-ecad
uv sync --project envs/aero-emag
uv sync --project envs/gpu-sim
uv sync --project envs/contact-sim
uv sync --project envs/string-world
uv run --project backend python -m backend.run_vertical_slice
uv run --project backend python -m backend.tests.test_engineering_analyses
```

## Try the CAD study

Open **CAD Study → Mounting tab** to orbit the solid, download its STEP or STL, and inspect three analyses tied to the same part. The [study files and plots](runs/mounting_tab/README.md) are also available without starting the app.

- **Structural FEA:** Clamp the left face and load the right face. Inspect the stress field, deflection, reaction force and mesh sensitivity.
- **Airflow:** Inspect the OpenFOAM velocity field around the actual CAD section, not an isolated airfoil estimate.
- **Magnetic field:** Inspect the flux density and probe result for a separate, uniformly magnetized material case on the same geometry.

## What was verified

The December 20, 2026 local run passed **13 engineering checks and 498 assertions**. The [evidence index](runs/engineering_evidence/INDEX.md) has a screenshot for every check.

| Area | What the reference study covers |
| --- | --- |
| Mechanical CAD | Parametric B-rep design, manufacturability checks, clearance, wall thickness and swept disassembly |
| PCB | Routing and Kelvin DRC/connectivity on two reference boards; heat and mounting data passed to the mechanical model |
| Structural and thermal | CUDA stress and thermal checks, modal estimate and three-grid convergence |
| Aero, RF and electromagnetics | Airfoil and duct estimates, magnetic force, transmission-line analysis and a 2D FDTD check |
| CFD and contact | OpenFOAM channel flow and conduction; MuJoCo rigid-body contact |
| Parallel study | Overlapping evaluation of two candidates, with selected GPU stages serialized |
| STRING | Solver exercises and local runs for bread tear, water pour, dam break and filament contact |

These checks apply to the recorded cases, not to arbitrary designs. The baseline intentionally misses design targets. PCB DRC is not fabrication sign-off; the OpenFOAM cases are not a coupled multi-region heat-transfer model; full-resolution STRING reference and snowball runs were not verified.

## Tools and disclosure

OpenVertical contributes the workbench, orchestration, solver adapters, reference checks and replay UI. It uses AgentCAD/CadQuery, BaratiLab skills, Runout, Kelvin/KiCad, NVIDIA Warp, OpenFOAM, MuJoCo, Magpylib, AeroSandbox, NeuralFoil, scikit-rf, and STRING World/STRING Agent with Newton. The web stack uses FastAPI, React, Vite, Three.js, gpucanvas, Bklit UI and Keyline Icons.

AI coding assistance through Codex/T3 Code helped implement and test the project, draft documentation, and produce the trailer using the Cinetic Studio and Cinematic Shot workflows. The app has an optional Fireworks provider route. That integration is not proof of Nexus coding usage. See [third-party notices and licenses](THIRD_PARTY_NOTICES.md) for what is included and what you install separately.

Original OpenVertical source uses the [MIT License](LICENSE). Third-party components keep their own terms.
