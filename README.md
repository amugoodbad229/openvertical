# OpenVertical

OpenVertical is a local workbench for engineers who need to compare CAD, PCB, and simulation results without switching tools. Run a reference study, inspect the evidence for each check, or replay a physics simulation in the browser.

[Explore the CAD study](runs/mounting_tab/README.md) · [Buildathon checklist](HACKATHON.md)

## Try the workbench

Install Git, [uv](https://docs.astral.sh/uv/) and Node.js 24 with npm. The gateway uses Python 3.14; uv manages Python and the separate solver environments.

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --project backend
npm --prefix ui ci
uv run --project backend uvicorn backend.server:app --port 8000
```

In a second terminal, run `npm --prefix ui run dev` and open `http://localhost:5173`. Select **Simulations** to play, pause, scrub, step through, or change the playback speed of four saved runs. Playback uses included frames; it does not rerun the solver or require an API key.

[Developer setup and verification evidence](docs/engineering-setup.md).

## Try the CAD study

Open **CAD Study → Mounting tab** to orbit the solid, download its STEP or STL, and inspect three analyses tied to the same part. The [study files and plots](runs/mounting_tab/README.md) are also available without starting the app.

- **Structural FEA:** Clamp the left face and load the right face. Inspect the stress field, deflection, reaction force and mesh sensitivity.
- **Airflow:** Inspect the velocity field around the actual CAD section, not an isolated airfoil estimate.
- **Magnetic field:** Inspect the flux density and probe result for a separate, uniformly magnetized material case on the same geometry.

Open **Grille Study** for a [50% chord airflow comparison](runs/grille_study/README.md): same openings, half the depth, with pressure drop and mesh checks for both designs.

## What was verified

The December 20, 2026 local run passed **13 engineering checks and 498 assertions**. Open **Verification** in the app to review the checks.

| Area | What the reference study covers |
| --- | --- |
| Mechanical CAD | Parametric B-rep design, manufacturability checks, clearance, wall thickness and swept disassembly |
| PCB | Routing, design rules, and connectivity on two reference boards; heat and mounting data passed to the mechanical model |
| Structural and thermal | GPU stress and thermal checks, modal estimate and three-grid convergence |
| Aero, RF and electromagnetics | Airfoil and duct estimates, magnetic force, transmission-line analysis and a 2D FDTD check |
| CFD and contact | Channel flow, heat conduction, and rigid-body contact |
| Parallel study | Overlapping evaluation of two candidates, with selected GPU stages serialized |
| Material and fluid simulations | Solver exercises and local runs for bread tear, water pour, dam break and filament contact |

These checks apply to the recorded cases, not to arbitrary designs. The baseline intentionally misses design targets. PCB DRC is not fabrication sign-off; the flow and conduction cases are not a coupled multi-region heat-transfer model; high-resolution material simulations and the snowball case were not verified.

## License and disclosure

OpenVertical uses the [MIT License](LICENSE) for original code. External components retain their own terms; see the [third-party notices](THIRD_PARTY_NOTICES.md). AI-assisted development and event-specific disclosures are documented in the [buildathon checklist](HACKATHON.md).
