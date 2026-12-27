<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/readme/wordmark-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="media/readme/wordmark-light.svg" />
    <img src="media/readme/wordmark-dark.svg" alt="OpenVertical" width="220" />
  </picture>
</p>

<p align="center">Local-first AI workbench for hardware engineering.</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="#features">Features</a> ·
  <a href="#examples">Examples</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="docs/engineering-setup.md">Docs</a>
</p>

<p align="center">
  <img src="media/showcase/openvertical-launch.gif" width="600" alt="OpenVertical workflow, 3D hardware assembly, PCB layout, GPU multi-physics viewer, and verification plots" />
</p>

OpenVertical connects coding agents to local CAD, PCB, and GPU physics tools in one desktop and web app. Describe what you want to build and what must hold true — OpenVertical generates the geometry and board, runs simulations on your GPU, checks every requirement, and routes failures back to the stage that needs to fix them.

It works with the agents you are already signed in to — [Claude Code](https://code.claude.com/docs/en/setup), [Codex](https://developers.openai.com/codex/cli), OpenCode, or Pi — without reselling tokens.

## Features

- **Parametric CAD.** Build B-rep solids (`STEP`, `STL`, `GLB`) with build123d, CadQuery, and AgentCAD. Check wall thickness, fastener clearances, and swept disassembly, and render studio, exploded, and knolling views on your GPU.
- **PCB design.** Run schematics, netlists, component placement, routing, DRC, SPICE simulation, BOM sourcing, and Gerber export on KiCad projects, coupled back to mechanical clearances and thermal loads.
- **GPU simulation.** Run structural and thermal FEA, compressible and incompressible CFD, lattice-Boltzmann wakes, electromagnetics, RF, and rigid/continuum physics on your local GPU.
- **Verification loop.** Run solvers and assertions in isolated environments instead of trusting an agent's summary. Check multi-grid mesh convergence (GCI), equation residuals, conservation, and fault tests, with an optional second-agent review.
- **Local-first.** Your files, CAD models, solver outputs, and verification logs stay on your machine.

## Examples

Output from one prompt (*"Desk press dimmer: force touch pad, 5 V to 3.3 V board and printed case"*), rendered directly from the generated `assembly.glb` and `pcb.glb`:

<table>
  <tr>
    <td align="center" width="25%">
      <img src="media/readme/dimmer-assembly.png" width="190" alt="Full assembly" /><br />
      <sub>Full assembly</sub>
    </td>
    <td align="center" width="25%">
      <img src="media/readme/dimmer-exploded.png" width="190" alt="Exploded view (26 parts)" /><br />
      <sub>Exploded (26 parts)</sub>
    </td>
    <td align="center" width="25%">
      <img src="media/readme/dimmer-knolling.png" width="190" alt="Laid-out BOM" /><br />
      <sub>Knolling layout</sub>
    </td>
    <td align="center" width="25%">
      <img src="media/readme/dimmer-pcb.png" width="190" alt="Populated 2-layer PCB" /><br />
      <sub>STM32 main PCB</sub>
    </td>
  </tr>
</table>

Live workflow and multi-physics viewer in the app:

<table>
  <tr>
    <td align="center" width="50%">
      <img src="media/readme/workflow-loop-crop.png" width="380" alt="Closed-loop engineering workflow" /><br />
      <sub>Closed-loop workflow catching and fixing a −0.045 mm clearance clash</sub>
    </td>
    <td align="center" width="50%">
      <img src="media/readme/app-fine-mesh-wall-updated.png" width="380" alt="GPU multi-physics viewer wall" /><br />
      <sub>Parallel GPU multi-physics viewer (aero, shock, FSI, stress, wakes)</sub>
    </td>
  </tr>
</table>

## Quick start

### Desktop app

The native desktop app (`desktop/`) is built in Rust with Rune for Windows, macOS, and Linux. On first launch it detects your signed-in agents and GPU, then installs its isolated solver toolbox (~3.7–4.6 GB).

See [docs/engineering-setup.md](docs/engineering-setup.md#desktop-app) for build and platform instructions.

### Run from source

Requires [Git](https://git-scm.com/install), [Node.js 24](https://nodejs.org/en/download), and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --locked --project backend --python 3.14
npm --prefix ui ci
npm --prefix ui run build
uv run --locked --project backend python -m backend
```

Open `http://127.0.0.1:8000` in your browser.

### Sign in to an agent

OpenVertical uses an agent already installed on your machine, such as [Claude Code](https://code.claude.com/docs/en/setup) or [Codex CLI](https://developers.openai.com/codex/cli). Sign in to one before starting a run.

## Benchmarks

Solver checks, mesh convergence studies, and saved run logs are tracked directly in the repo:

| Study | Scope | Report |
| :--- | :--- | :--- |
| **Validation ledger** | Audited benchmark runs, residual checks, and NACA 0012 diagnostics | [benchmarks/VALIDATION_REPORT.md](benchmarks/VALIDATION_REPORT.md) |
| **Airfoil study** | Wall-resolved SU2 and XFOIL runs against NASA TM 4074 data | [benchmarks/AIRFOIL_QUALIFICATION.md](benchmarks/AIRFOIL_QUALIFICATION.md) |
| **Airfoil follow-up** | 15/15 converged low-Mach runs, surface Cp, and uncertainty budget | [benchmarks/AIRFOIL_FOLLOWUP.md](benchmarks/AIRFOIL_FOLLOWUP.md) |
| **Replay procedure** | Checksums and commands to re-verify saved runs from raw files | [benchmarks/validation/README.md](benchmarks/validation/README.md) |
| **Reference studies** | Coupled mounting tab and cooling grille comparison runs | [mounting_tab](runs/mounting_tab/README.md) · [grille_study](runs/grille_study/README.md) |

## Architecture

- **`desktop/`** — Rust/Rune native desktop shell.
- **`ui/`** — React, TypeScript, and Three.js WebGPU viewer and workflow UI.
- **`backend/`** — Python FastAPI server managing isolated `uv` solver environments and run outputs (`runs/`).
- **Solvers & tools** — build123d, CadQuery, Runout, Bob GPU path tracer (`ovbob`), KiCad/SPICE, native GPU LBM (`ovair`), GPU FEM (`ovfem`), Maxwell FDTD (`ovem`), OpenFOAM, SU2, CalculiX, NGSolve, Magpylib, and NVIDIA Warp / MuJoCo.

See [docs/engineering-setup.md](docs/engineering-setup.md#hardware) for hardware notes.

## License

OpenVertical's original source code is licensed under the [MIT License](LICENSE). Third-party tools and dependencies keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
