<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="media/readme/wordmark-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="media/readme/wordmark-light.svg" />
  <img src="media/readme/wordmark-dark.svg" alt="OpenVertical" width="296" />
</picture>

<br />

<p align="center">
  <strong>Local-first autonomous hardware engineering workbench.</strong><br />
  Type what must be built and what must be true of it. OpenVertical authors parametric B-rep CAD and full-flow PCBs,<br />
  runs parallel GPU physics solvers, checks requirements against refined meshes and injected faults, and audits its own evidence.
</p>

<p align="center">
  <a href="docs/engineering-setup.md#desktop-app"><img src="https://img.shields.io/badge/desktop-Windows%20·%20macOS%20·%20Linux-2563eb?style=flat-square&labelColor=18181b" alt="Desktop App" /></a>
  &nbsp;
  <a href="#quick-start"><img src="https://img.shields.io/badge/runtime-Local--First%20·%20BYO%20Agent-475569?style=flat-square&labelColor=18181b" alt="Local-First BYO Agent" /></a>
  &nbsp;
  <a href="benchmarks/VALIDATION_REPORT.md"><img src="https://img.shields.io/badge/verification-Honest%20Evidence%20Ledger-1f6f5b?style=flat-square&labelColor=18181b" alt="Honest Evidence Ledger" /></a>
  &nbsp;
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-3f3f46?style=flat-square&labelColor=18181b" alt="MIT License" /></a>
</p>

<p align="center">
  <a href="#real-hardware-study">Hardware Study</a> &nbsp;·&nbsp;
  <a href="#closed-loop-and-gpu-physics">Closed Loop &amp; GPU Physics</a> &nbsp;·&nbsp;
  <a href="#verification-and-honest-benchmarks">Verification Evidence</a> &nbsp;·&nbsp;
  <a href="#what-openvertical-builds">Capabilities</a> &nbsp;·&nbsp;
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="#architecture-and-stack">Architecture</a>
</p>

</div>

---

<p align="center">
  <a href="https://github.com/amugoodbad229/openvertical/releases/download/launch-2026/openvertical_launch_2026.mp4">
    <img src="media/showcase/openvertical-launch.gif" alt="OpenVertical launch film: Desk Press Dimmer exploding into 26 real parts, knolling BOM, STM32 PCB, closed-loop clearance fix, parallel WebGPU multi-physics, and verified NACA 0012 curves" width="100%" />
  </a>
  <br />
  <sub>
    <strong>29-second launch film preview (100% real OpenVertical renders &amp; solver captures)</strong> —
    <a href="https://github.com/amugoodbad229/openvertical/releases/download/launch-2026/openvertical_launch_2026.mp4">Watch 1080p 60fps MP4 with sound</a>
    &nbsp;·&nbsp;
    <a href="media/launch/cinetic_2026/CREDITS.md">Credits &amp; provenance</a>
    &nbsp;·&nbsp;
    <a href="DEMOS.md">Browse all recorded task videos</a>
  </sub>
</p>

---

## Real Hardware Study

Every image below comes from one real OpenVertical run built from a single prompt — *"Desk press dimmer: force touch pad, 5 V to 3.3 V board and printed case"* — path-traced directly from the generated `assembly.glb` and `pcb.glb` using OpenVertical's GPU studio renderer (`ovbob`). Result: **45 automated checks pass, 0 fail, and 4 physical bench tests flagged explicitly.**

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="media/readme/dimmer-assembly.png" alt="Full assembled Desk Press Dimmer path-traced from OpenVertical's generated assembly.glb" width="100%" />
      <br />
      <strong>Full Assembly</strong><br />
      <sub>98 × 68 × 24 mm printed PETG enclosure with recessed nickel-plated brass force pad, USB-C cutout, flush M3×8 lid screws, and zero CAD interference against the largest standard USB-C plug.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="media/readme/dimmer-exploded.png" alt="Exploded view of all 26 physical parts of the Desk Press Dimmer in exact mechanical assembly order" width="100%" />
      <br />
      <strong>Exploded Assembly (26 Parts)</strong><br />
      <sub>Mechanically ordered teardown: rubber feet, PETG base, M3 heat-set brass inserts, 4-wire harness, FDC1004 capacitive pad PCB, STM32G030 main PCB, 4 silicone foam posts, M2.5×6 screws, brass pad plate, PETG lid, and M3×8 screws.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="media/readme/dimmer-knolling.png" alt="Knolling laid-out flat-lay render of all Desk Press Dimmer components and fasteners" width="100%" />
      <br />
      <strong>Knolling / Laid-Out BOM</strong><br />
      <sub>Every enclosure body, PCB, flex harness, foam post, threaded insert, rubber foot, and fastener laid flat on the bench by OpenVertical's teardown layout engine before export.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="media/readme/dimmer-pcb.png" alt="Photoreal studio render of OpenVertical's populated 2-layer STM32G030 and TLV62569 main PCB" width="100%" />
      <br />
      <strong>Populated 2-Layer Main PCB (34 × 44 mm)</strong><br />
      <sub>STM32G030F6Px controller, TLV62569 5 V → 3.3 V switching regulator, 2.2 µH inductor, USB-C power input with 5.1 kΩ CC resistors, 4-pin LED terminal, 0 unconnected nets, 0.15 mm minimum copper clearance, Gerbers, drills, BOM, and compiled C firmware.</sub>
    </td>
  </tr>
</table>

---

## Closed Loop &amp; GPU Physics

An agent's claim **never** counts as a verified result. OpenVertical executes the solvers and verification scripts itself in isolated environments, feeds measured failures back to the exact stage at fault, and runs a second adversarial agent to try to break the result.

<p align="center">
  <img src="media/readme/workflow-loop-crop.png" alt="Live OpenVertical Workflow canvas routing a failed -0.045 mm clearance check back from Simulate to Design" width="100%" />
  <br />
  <sub>
    <strong>Closed Design → Simulate → Verify → Audit Loop</strong> — Live capture from the Desk Press Dimmer run: <code>Simulate</code> caught a <code>−0.045 mm</code> hard-stop clearance failure at 10 N, routed the measured value back to <code>Design</code>, resolved clearance to <code>+0.150 mm</code>, and kept physical bench checks explicit.
  </sub>
</p>

<br />

<p align="center">
  <img src="media/readme/webgpu-wall-crop.png" alt="Six 3D GPU multi-physics simulations running side by side in OpenVertical's WebGPU Simulation Wall" width="100%" />
  <br />
  <sub>
    <strong>Parallel WebGPU Multi-Physics Wall</strong> — Six 3D fields solved and inspected side by side with synced cameras and live colorbars: 1.65M-cell aero wake, 10 GHz Maxwell FDTD waveguide, copper-coil |B|, 3D modal vibration, Von Mises stress, and a 947 Mcells/s GPU heat sink.
  </sub>
</p>

<details>
<summary><strong>Explore more real in-app WebGPU Viewer outputs: 20.4M-cell vortex wake &amp; 15-case multi-physics wall</strong></summary>
<br />
<table>
  <tr>
    <td width="50%" valign="top">
      <img src="media/wake_in_app.png" alt="20.4 million cell turbulent vortex wake around a cube rendered live inside OpenVertical's WebGPU Viewer" width="100%" />
      <br />
      <sub><strong>20.4M-Cell Turbulent Wake (Q-Criterion)</strong> — Native cross-vendor Rust/wgpu D3Q27 cumulant LBM rendered live alongside electromagnetics and RF fields on one laptop GPU.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="media/viewer_upgraded_wall.png" alt="15-case aerodynamics, structural FEA, adjoint, and rarefied DSMC GPU viewer wall inside OpenVertical" width="100%" />
      <br />
      <sub><strong>15-Case Multi-Discipline GPU Viewer Wall</strong> — 3D wing wakes, supersonic grid fins, RAE 2822 transonic airfoil, Ahmed bodies, coupled FSI, auto-meshed steel L-bracket stress, ONERA M6 adjoint sensitivity, and Mach 5 rarefied DSMC in one viewer.</sub>
    </td>
  </tr>
</table>
</details>

---

## Verification &amp; Honest Benchmarks

> [!IMPORTANT]
> **OpenVertical has no general industrial certification.** Every verification ledger separates five independent milestones — solver execution, five-equation residual convergence, three-grid mesh independence, experimental comparison, and out-of-facility transfer — and reports missed gates directly beside passing ones.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/readme/verification_evidence_dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="media/readme/verification_evidence_light.png" />
    <img src="media/readme/verification_evidence_dark.png" alt="Four-panel NACA 0012 verification figure showing 5-equation SU2 residual convergence, 3-grid fine GCI passes and misses against the 1.5 percent gate, upper-surface Cp against Gregory and O'Reilly wind-tunnel taps, and drag refinement against NASA TM 4074 cross-grit spread" width="100%" />
  </picture>
  <br />
  <sub>
    Reproducible 4-panel verification figure generated directly from saved SU2 SA-neg histories, surface fields, Ladson (NASA TM 4074), and Gregory &amp; O'Reilly (1970) via
    <a href="scripts/render_readme_verification_figure.py"><code>scripts/render_readme_verification_figure.py</code></a>
    (<a href="media/readme/verification_evidence.svg">editable SVG</a> · <a href="media/readme/verification_evidence.pdf">vector PDF</a>).
  </sub>
</p>

| Evidence Record | What it covers | Link |
| :--- | :--- | :--- |
| **Benchmark &amp; Validation Ledger** | Audited historical records, excluded unsupported claims, original GPU/CPU NACA 0012 diagnostics, and explicit failure reporting | [benchmarks/VALIDATION_REPORT.md](benchmarks/VALIDATION_REPORT.md) |
| **Subsonic Airfoil Qualification Record** | Initial revised wall-resolved SU2 &amp; XFOIL studies against Ladson (NASA TM 4074), transition sensitivity, and 43-item NASA-STD-7009B inventory | [benchmarks/AIRFOIL_QUALIFICATION.md](benchmarks/AIRFOIL_QUALIFICATION.md) |
| **Phase 3 Verification, TMR &amp; Uncertainty Follow-Up** | 15/15 converged all-angle low-Mach SU2 runs (`0/15` pressure flags), NASA Langley TMR 2DN00 7-code benchmark &amp; surface $C_p$, Gregory &amp; O'Reilly out-of-facility falsification, and partial ASME V&amp;V 20 / NASA-HDBK-7009 uncertainty budget | [benchmarks/AIRFOIL_FOLLOWUP.md](benchmarks/AIRFOIL_FOLLOWUP.md) |
| **Reproducible Replay Procedure** | Exact SHA-256 verification commands and independent steady-series review rules recomputed from raw solver histories, meshes, and fields | [benchmarks/validation/README.md](benchmarks/validation/README.md) |

<details>
<summary><strong>Reference multi-discipline suite summary (13 checks · 498 assertions on fixed cases)</strong></summary>
<br />

The December 20, 2026 local reference run passed **13 engineering checks and 498 assertions** across fixed reference studies:

| Area | Recorded reference scope |
| :--- | :--- |
| **Mechanical CAD** | Parametric B-rep design, manufacturability checks, clearance, minimum wall thickness, and swept disassembly |
| **PCB** | Routing, design rules, and connectivity on two reference boards; thermal and mounting data coupled back to CAD |
| **Structural &amp; thermal** | GPU stress and thermal checks, modal estimate, and three-grid convergence |
| **Aero, RF &amp; electromagnetics** | Airfoil and duct estimates, magnetic force, transmission-line analysis, and a 2D FDTD check |
| **CFD &amp; contact** | Channel flow, heat conduction, and rigid-body contact |
| **Parallel study** | Overlapping evaluation of two design candidates, with selected GPU stages serialized |
| **Material &amp; fluid simulations** | Solver exercises and local runs for bread tear, water pour, dam break, and filament contact |

<sub>These checks apply only to the recorded reference cases, not to arbitrary designs. PCB DRC is not fabrication sign-off; flow and conduction cases are not a coupled multi-region CHT model; high-resolution material runs and the snowball case were not verified.</sub>

</details>

---

## What OpenVertical Builds

| Pillar | What runs &amp; what gets verified |
| :--- | :--- |
| **Parametric Mechanical CAD** | B-rep solid modeling (STEP/STL/GLB), feature-level topology verification, manufacturability review, minimum wall thickness, fastener clearance, swept disassembly, exploded views, knolling layouts, and GPU path-traced studio renders. |
| **Full-Flow PCB Engineering** | Schematics, netlists, component placement, trace routing, DRC, connectivity, SPICE circuit simulation, BOM/part sourcing, Gerber &amp; drill outputs, injected short/open fault tests, and mechanical clearance coupling. |
| **Multi-Physics Simulation** | Structural &amp; modal FEA, steady/transient thermal conduction &amp; cooling, compressible &amp; incompressible RANS CFD, GPU D3Q27 cumulant lattice-Boltzmann wakes, magnetostatics, RF &amp; 2D/3D Maxwell FDTD, rigid contact, and continuum mechanics. |
| **Verification &amp; Audit** | Three-grid Richardson extrapolation &amp; GCI studies, five-equation residual monitors, mass/energy conservation diagnostics, static-to-total pressure anomaly detection, assertion-level ledgers, and independent second-agent adversarial review. |

---

## Quick Start

OpenVertical runs **locally on your machine** using your existing [Claude Code](https://code.claude.com/docs/en/setup) or [Codex](https://developers.openai.com/codex/cli) subscription — it detects signed-in agents automatically and never sees your password.

<table>
<tr>
<td width="50%" valign="top">

### Option A · Native Desktop App

Written in Rust with Rune for **Windows, macOS, and Linux**. On first launch it detects your CPU/GPU and installs its isolated engineering toolbox automatically (~3.7–4.6 GB).

- Detects signed-in agents and hardware on startup
- Opens directly into the workbench, 3D WebGPU viewer (Assembled / Exploded / Laid out), and live workflow
- Unsigned early builds: on Windows choose **More info → Run anyway**; on macOS choose **Open Anyway** in **System Settings → Privacy &amp; Security**

See the [Desktop App Setup &amp; Build Guide](docs/engineering-setup.md#desktop-app).

</td>
<td width="50%" valign="top">

### Option B · Run in Your Browser

Requires [Git](https://git-scm.com/install), [Node.js 24](https://nodejs.org/en/download), and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --locked --project backend --python 3.14
npm --prefix ui ci
npm --prefix ui run build
uv run --locked --project backend python -m backend
```

Open **http://127.0.0.1:8000** and enter an engineering goal.

</td>
</tr>
</table>

> [!NOTE]
> Agents and generated simulation scripts execute locally on your machine. Codex runs in its own sandbox; Claude Code and solver scripts run natively in your environment, so use a machine where local script execution is appropriate. See [docs/engineering-setup.md](docs/engineering-setup.md) for platform coverage and smoke tests.

---

## Reference Studies &amp; Demos

- **[Mounting Tab Study](runs/mounting_tab/README.md)** — coupled mechanical stress, airflow, and magnetic-field verification on a single parametric part (with STEP/STL/GLB artifacts and plots)
- **[Grille Comparison Study](runs/grille_study/README.md)** — identical openings at half depth, comparing pressure drop and three-grid mesh independence side by side
- **[Workbench Walkthrough (Release)](https://github.com/amugoodbad229/openvertical/releases/tag/full-suite-demo)** — end-to-end cooling-duct comparison across CAD, PCB, airflow, and physics views
- **[PCB &amp; Granular Physics Bench (Release)](https://github.com/amugoodbad229/openvertical/releases/tag/pcb-granular)** — routed dual-channel board with injected-fault checks, dry-sand collapse, and rigid contact
- **[Full Demo Library](DEMOS.md)** — chaptered clips and supporting receipts for every task

---

## Architecture &amp; Stack

OpenVertical pairs a **Rust/Rune native desktop app** (`desktop/`) and **React + TypeScript + Three.js WebGPU studio** (`ui/`) with a **Python FastAPI gateway** (`backend/`) that orchestrates isolated `uv` solver environments and writes every run, manifest, and assertion to disk for inspection.

<details>
<summary><strong>Full solver &amp; engineering stack + reference hardware</strong></summary>
<br />

- **Mechanical design &amp; studio rendering:** AgentCAD, build123d, and CadQuery for parametric B-rep CAD with BaratiLab design procedures; Runout for clearance, wall thickness, and swept disassembly; Bob GPU path tracer (`ovbob`) for photoreal studio stills, exploded/knolling views, and orthographic hidden-line drawings.
- **PCB engineering:** Full schematic, layout, routing, DRC, SPICE simulation, BOM sourcing, and manufacturing file pipeline on KiCad projects.
- **Flow &amp; aerodynamics:** Native Rust/wgpu D3Q27 cumulant LBM (`ovair`) across Vulkan/Metal/DX12, OpenFOAM, SU2 for compressible RANS/shocks/nozzles, PyFR, XFOIL, NeuralFoil, and AeroSandbox.
- **Solids, thermal &amp; fields:** Native GPU structural/thermal FEM (`ovfem`) and Maxwell FDTD (`ovem`), CalculiX for nonlinear contact/yielding/buckling, NGSolve and Magpylib for magnetics, scikit-rf for RF.
- **Multi-body &amp; continuum physics:** String World on NVIDIA Warp and MuJoCo for mechanisms, robots, granular media, fluids, sound, and touch.
- **Self-evolving solvers:** `ovevolve.py` runs isolated judge-and-holdout trials to iteratively improve numerical methods and save verified procedures locally.

**Reference build &amp; test hardware:** Acer Nitro AN515-45 laptop · Windows 11 · AMD Ryzen 5 5600H (6c/12t) · 16 GB RAM · NVIDIA RTX 3060 Laptop GPU (6 GB VRAM). See the [hardware guide](docs/engineering-setup.md#hardware) for per-task recommendations.

</details>

---

## License &amp; Notices

OpenVertical's original code is [MIT-licensed](LICENSE). Upstream engineering repositories retain their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the complete license inventory and optional-tool terms.
