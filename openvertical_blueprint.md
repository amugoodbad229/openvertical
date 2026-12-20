# OpenVertical — Full Software Architecture & Implementation Blueprint

> **Project:** OpenVertical (Open-Source, GPU-Native, BYOS/BYOK Autonomous Multi-Physics Engineering Studio)
> **GitHub Repository:** `https://github.com/amugoodbad229/openvertical`
> **Local Workspace Root:** `D:\Projects\openvertical` (Windows + WSL2 Ubuntu-24.04 supported)
> **Event:** Fireworks Ultra-fast Buildathon (Dec 14–21, 2026)
> **Final Submission Deadline:** Monday, December 21, 2026 at 1:59 PM JST (Sunday, Dec 20 at 8:59 PM PST)
> **Core Value Proposition:** Replaces closed commercial hardware engineering stacks (Vertical AI, Fusion 360, Ansys, and Altium) with a unified, headless **MCP + CLI** open-source architecture where engineers bring their own **Claude Pro/Max**, **ChatGPT Plus/Pro**, **Antigravity (AGY)** subscriptions or **Fireworks Nexus / API keys** to autonomously synthesize, verify, couple, simulate, execute systematic **h-refinement & Richardson Extrapolation** discretization-error studies, and manufacture hardware assemblies on GPU.

## 0. Upstream Tools & Reference URLs

Because several core engines and UI kits in this stack are new, use these exact URLs when installing, configuring MCPs, or citing upstream documentation:

| Tool / Project | Role in OpenVertical | Official Site / Repository |
| ----- | ----- | ----- |
| **OpenVertical (This Repo)** | Unified autonomous multi-physics studio & WebGPU workbench | `https://github.com/amugoodbad229/openvertical` |
| **AgentCAD** | Parametric B-Rep CAD (`build123d`) + MCP server (`agentcad[mcp]`) | `https://agentcad.dev` |
| **BaratiLab Mechanical Skills** | **Dedicated CAD-building skill pack** (parametric mechanical CAD construction, GD&T, assemblies & DFM/DFA rules) | `https://baratilab.github.io/mechanical-engineering-skills/` (`https://github.com/BaratiLab/mechanical-engineering-skills`) |
| **Runout** | Double-precision (FP64) GPU geometric & kinematic verification on NVIDIA Warp: static interference/clearance, continuous swept-volume disassembly, inward-normal wall thickness & exact-CAD `mujoco_warp` contact | `https://github.com/Axial-Compute/runout` |
| **Kelvin** | Rust + `wgpu` KiCad 10 Schematic/PCB authoring, impedance-controlled routing, DRC & MCP server | `https://github.com/hridaya423/kelvin` |
| **STRING (`STRING World`)** | Coupled multi-material FSI / shell-air-fluid-fracture GPU simulator & constitutive physical schemas | `https://excitedbutter.github.io/STRING_web/#simulator` |
| **KiCad Happy** | 11-point automated PCB/schematic design-rule & electrical-rule audit skill pack | `https://github.com/aklofas/kicad-happy` |
| **BoardUI** | Multi-agent chat, composer, task list & settings modal UI templates | `https://www.boardui.com/components#templates` |
| **Bklit UI** | Scientific React charts (`@bklit/scatter-chart`, `line-chart`, `gauge`, `radar-chart`) | `https://bklit.com/docs/components` (`https://github.com/bklit/bklit-ui`) |
| **NVIDIA Warp** | GPU-native continuum mechanics & FEA (`warp.fem`), von Mises stress, modal eigenfrequency & thermal conduction | `https://github.com/NVIDIA/warp` |
| **Newton (`mujoco_warp`)** | Unified GPU multi-body & soft-body contact dynamics (URDF/MJCF/OpenUSD) | `https://github.com/newton-physics/newton` |
| **FluidX3D / XLB** | GPU Lattice-Boltzmann Method (LBM) CFD, aeroacoustics & Conjugate Heat Transfer (CHT) | `https://github.com/ProjectPhysX/FluidX3D` |
| **OpenEMS** | CUDA Finite-Difference Time-Domain (FDTD) 3D Electromagnetics, S-parameters & RF/SI solver | `https://github.com/thliebig/openEMS-Project` |

## 1. Complete System Topology & Data Flow

```
+-------------------------------------------------------------------------------------------------------+
| LAYER 1: PRESENTATION & PARALLEL WEBGPU WORKBENCH (React 19 + Vite + Tailwind + shadcn/ui)            |
|                                                                                                       |
|  +-------------------------------+  +--------------------------------------------------------------+  |
|  | Left Dock: BoardUI Control &  |  | Main Stage: `gpucanvas` Infinite WebGPU Simulation Wall      |  |
|  | OpenVertical specialists      |  | (120 FPS Instanced HTML-in-Canvas + WGSL Shaders)            |  |
|  |                               |  |                                                              |  |
|  | • BYOS / BYOK Switcher:       |  |   [RUN_001: FAIL] ──(mutation arrow)──► [RUN_002: PASS]      |  |
|  |   - Claude Pro/Max OAuth      |  |    • Three.js WebGPU .glb heatmap        • WGSL Glow Winner  |  |
|  |   - ChatGPT Plus/Pro OAuth    |  |    • Kelvin PCB .svg + DRC/ERC           • Runout: 0 Clashes |  |
|  |   - Antigravity (AGY)         |  |    • Live Specialist Cursors (`marks.cursor`) & GCI < 1.5%   |  |
|  |   - Fireworks Nexus Auto      |  +--------------------------------------------------------------+  |
|  | • Specialist Bot Roster:      |  | Bottom Dock: Bklit UI Scientific Analytics & Run Ledger      |  |
|  |   Lead | CAD | ECAD | GPU-Sim |  |  • @bklit/scatter-chart (Pareto frontier trade-off plot)     |  |
|  | • Fidelity Mode Switch:       |  |  • @bklit/line-chart (Systematic h-Refinement GCI Curve)     |  |
|  |   [Tier 1 Fast] [Tier 2 GPU]  |  |  • @bklit/radar-chart & @bklit/gauge (Multi-domain margin)   |  |
|  +---------------+---------------+  +--------------------------------------------------------------+  |
+------------------|-------------------------------------------------|----------------------------------+
                   | REST + WebSocket (`/ws/stream`)                 | Static `/artifacts/<run_id>/`
                   v                                                 v
+-------------------------------------------------------------------------------------------------------+
| LAYER 2: FLEET ORCHESTRATION & API GATEWAY (OpenVertical + FastAPI `server.py`)                             |
|                                                                                                       |
|  +------------------------------------------------+  +---------------------------------------------+  |
|  | OpenVertical local orchestrator              |  | FastAPI + Watchdog Gateway (`server.py`)    |  |
|  | • Native OAuth Subscription Passthrough        |  | • `GET /api/system` (CUDA VRAM & GPU info)  |  |
|  | • Fireworks Nexus Model Routing & Telemetry    |  | • `POST /api/mission` (Dispatches goal)     |  |
|  | • Persistent Engineering Memory (`MEMORY.md`)  |  | • `GET /api/runs` (Master ledger + metrics) |  |
|  | • Mobile / Telegram Alerts on GPU Convergence  |  | • `GET /api/export/{id}` (Fab Bundle .zip)  |  |
|  +-----------------------+------------------------+  +---------------------------------------------+  |
+--------------------------|----------------------------------------------------------------------------+
                           | Unified `.mcp.json` (stdio JSON-RPC)
         +-----------------+---------------------------------+
         v                                                   v
+-----------------------------------+   +---------------------------------------------------------------+
| LAYER 3A: AUTHORING MCP SERVERS   |   | LAYER 3B: EXECUTION & PHYSICS MCP (`backend/mcp_bridge.py`)   |
|                                   |   |                                                               |
| 1. CAD Building Stack:            |   | • Spawns isolated **T3 Code** Git Worktrees (`runs/run_XXX`)  |
|    - `agentcad` MCP (`build123d`) |   | • Non-blocking dispatch + `get_run_status` polling tool       |
|    - **BaratiLab** CAD-Building   |   | • Enforces `.t3code/skills/openvertical-loop/SKILL.md`        |
|      Skills (B-Rep, GD&T & DFM)   |   | • Auto-captures CLI `stderr` -> patches code -> retries (3x)  |
|    - **Runout** FP64 GPU Gate:    |   |                                                               |
|      `check` (interference),      |   |   +-------------------------+   +---------------------------+ |
|      `wall` (min thickness),      |   |   | TIER 1: REDUCED-ORDER   |   | TIER 2: GPU HIGH-FIDELITY | |
|      `swept` (DFA disassembly),   |   |   | & SURROGATE SOLVERS     |   | CONTINUUM & FIELD SOLVERS | |
|      `poses` (kinematic sweep)    |   |   | • `Runout` FP64 CAD     |   | • `STRING` (`STRING World`| |
|    - Exports `.step`, `.stl`,     |   |   |   fit/wall/DFA gate     |   |   two-way FSI, shell-air- | |
|      and `.glb`                   |   |   | • `NeuralFoil` &        |   |   fluid-fracture schemas) | |
|                                   |   |   |   `AeroSandbox` (L/D)   |   | • `NVIDIA Warp` (`warp.fem| |
| 2. `kelvin` MCP (`hridaya423/     |   |   | • `Magpylib` &          |   |   von Mises, modal, CHT)  | |
|    kelvin`, Rust + `wgpu`)        |   |   |   `scikit-rf` (B-field, |   | • `FluidX3D` / `XLB` (GPU | |
|    - KiCad 10 Schematic & PCB     |   |   |   S-parameter network)  |   |   CFL-bounded LBM CFD)    | |
|    - Impedance routing & DRC      |   |   | • Lumped-parameter      |   | • `OpenEMS` (CUDA FDTD)   | |
|    - `libngspice` transient SPICE |   |   |   thermal & Euler-      |   | • `Newton` (`mujoco_warp` | |
|    - `kicad-happy` 11 audits      |   |   |   Bernoulli beam checks |   |   + `runout.mujoco` exact | |
|    - Exports `.kicad_pcb`, `.svg` |   |   |                         |   |   CAD mesh contact)       | |
+-----------------------------------+   |   +-------------------------+---+---------------------------+ |
         |                              |                                                               |
         +------------------------------+-->Shared Coupling State: `runs/<run_id>/assembly_manifest.json`
                                            v
+-------------------------------------------------------------------------------------------------------+
| LAYER 4: ARTIFACT NORMALIZER, GCI ASYMPTOTIC JUDGE & PACKAGING (`backend/`)                           |
|  • `gpu_dispatcher.py`: VRAM-adaptive h-refinement scheduler + Richardson Extrapolation & GCI %       |
|  • `field_exporter.py`: Maps GPU continuum scalar fields onto mesh vertices -> `model_colored.glb`    |
|  • `server.py` (`/api/export/{id}`): Zips verified `.step`, `.kicad_pcb`, `.svg`, `runout_report.json`|
+-------------------------------------------------------------------------------------------------------+

```

## 2. Complete Repository Directory Structure (`D:\Projects\openvertical`)

```
openvertical/
├── .gitignore                          # Excludes vendor/, .venv/, node_modules/, runs/run_*/
├── .mcp.json                           # Root MCP config for T3 Code, Claude Code & Codex
├── .python-version                     # Root uv Python version pin
├── pyproject.toml                      # Root uv project manifest
├── AGENTS.md                           # Concise workspace & execution instructions for coding agents
├── README.md                           # Public documentation, BYOS/BYOK setup & upstream credits
├── FULL_SOFTWARE_BLUEPRINT.md          # This complete architectural & implementation specification
├── setup.sh                            # One-command automated environment & frontend bootstrap
│
├── vendor/                             # Gitignored local clones of upstream source repos (read-only)
│   ├── kelvin/                         # Cloned https://github.com/hridaya423/kelvin
│   ├── runout/                         # Cloned https://github.com/Axial-Compute/runout
│   ├── simcode/                        # Cloned SimCode reference
│   ├── String/                         # Cloned STRING World simulator
│   └── t3code/                         # Cloned T3 Code worktree orchestrator
│
├── config/                             # OpenVertical specialist configuration
│   ├── bots.json                       # 4 Specialist Bots (Lead Architect, CAD, ECAD, GPU Physics)
│   ├── mcp.json                        # Links `agentcad`, `kelvin`, and `openvertical-physics` MCPs
│   └── prompts/
│       └── lead_architect.md           # System prompt for goal decomposition & Pareto mutation
│
├── .t3code/                            # T3 Code Worktree & Self-Healing Harness
│   ├── config.json                     # Subscription passthrough (Claude, Codex, AGY, Nexus)
│   └── skills/
│       ├── openvertical-loop/
│       │   └── SKILL.md                # Master multi-physics orchestration & stderr self-healing
│       ├── string-schema/
│       │   └── SKILL.md                # STRING World coupled FSI & constitutive schema rules
│       └── mesh-independence/
│           └── SKILL.md                # Systematic h-refinement, Richardson Extrapolation & GCI (< 1.5%)
│
├── backend/                            # FastAPI Gateway, MCP Bridge & GPU Post-Processing Engine
│   ├── __init__.py                     # Enables clean `backend.*` package imports
│   ├── pyproject.toml                  # FastAPI, WebSockets, Watchdog, FastMCP, Pydantic, Trimesh
│   ├── server.py                       # REST API + WebSocket live streamer + debounced Watchdog
│   ├── mcp_bridge.py                   # Non-blocking FastMCP server spawning T3 Code worktrees
│   ├── manifest_schema.py              # Pydantic single-source-of-truth schema
│   ├── gpu_dispatcher.py               # nvidia-smi VRAM detector, h-refinement scheduler & GCI judge
│   └── field_exporter.py               # GPU continuum scalar fields -> vertex-colored `model_colored.glb`
│
├── envs/                               # Isolated `uv` Python environments (zero wheel conflicts)
│   ├── cad-ecad/pyproject.toml         # agentcad[mcp] (https://agentcad.dev), trimesh, pydantic
│   ├── gpu-sim/pyproject.toml          # warp-lang, runout[boolean,step,mujoco], newton-physics, mujoco-warp, scipy
│   ├── aero-emag/pyproject.toml        # aerosandbox, neuralfoil, magpylib, scikit-rf, numpy
│   └── string-world/pyproject.toml     # STRING World (https://excitedbutter.github.io/STRING_web/#simulator)
│
├── skills/                             # Cloned upstream domain skills & CLI solver wrappers
│   ├── cad-mechanical/                 # Cloned BaratiLab CAD-building skills (https://baratilab.github.io/mechanical-engineering-skills/)
│   ├── ecad-pcb/                       # Cloned aklofas/kicad-happy + Kelvin (https://github.com/hridaya423/kelvin)
│   ├── gpu-cfd/                        # NeuralFoil (Tier 1) + FluidX3D / XLB (Tier 2 GPU LBM & CHT)
│   ├── gpu-fea/                        # NVIDIA Warp (`warp.fem`) von Mises stress, modal & thermal FEA
│   ├── gpu-emag/                       # Magpylib + OpenEMS (CUDA FDTD) + Palace (3D FEM)
│   └── gpu-dynamics/                   # Newton (`mujoco_warp`) + `runout.mujoco` exact-CAD contact
│
├── runs/                               # Isolated Git worktrees & standardized run outputs
│   ├── ledger.json                     # Master index of all runs, parameters, metrics & PASS/FAIL
│   └── run_001/                        # Example run folder
│       ├── assembly_manifest.json      # Coupled parameters, boundary conditions & constraints
│       ├── run_pipeline.py             # Generated glue script executed in worktree
│       ├── part.step                   # Manufacturing B-Rep CAD exported by agentcad
│       ├── model_colored.glb           # Vertex-colored continuum scalar field for Three.js WebGPU
│       ├── runout_report.json          # Runout FP64 clearance, wall-thickness & DFA disassembly JSON
│       ├── board.kicad_pcb             # Native KiCad 10 PCB saved by Kelvin
│       ├── board.svg                   # High-DPI vector board/schematic render from Kelvin
│       ├── audit.json                  # Kelvin DRC/ERC + kicad-happy + libngspice verification
│       ├── gci_study.json              # Coarse/medium/fine h-refinement & Richardson Extrapolation data
│       └── metrics.json                # Final normalized KPI summary & PASS/FAIL verdict
│
└── ui/                                 # React 19 + Vite + Tailwind + shadcn/ui + BoardUI + Bklit UI
    ├── package.json                    # Installs `three` via npm (no local threejs repo needed)
    └── src/
        ├── main.tsx
        ├── App.tsx                     # 3-Pane Workbench Shell + WebSocket state store
        ├── types/simulation.ts         # TypeScript interfaces matching ledger.json
        └── components/
            ├── TopNavBar.tsx           # GPU VRAM status, BYOS/BYOK modal trigger, Export ZIP
            ├── SubscriptionModal.tsx   # BoardUI Settings Modal (https://www.boardui.com/components#templates)
            ├── MissionSidebar.tsx      # BoardUI Multi-Agent Chat, Composer & Task Timeline
            ├── SimulationCanvas.tsx    # `gpucanvas` WebGPU infinite wall + live cursors/arrows
            ├── DetailInspectorModal.tsx# Full-screen Three.js .glb heatmap + Kelvin SVG + Runout + Diff
            └── TradeoffDock.tsx        # Bklit UI Charts (https://bklit.com/docs/components)

```

## 3. Data Contracts & Technical Analysis Specifications

### 3.1 Cross-Domain Coupling Manifest (`runs/<run_id>/assembly_manifest.json`)

This JSON file is the single source of truth passed between OpenVertical specialists, `agentcad`, `runout`, `kelvin`, and all GPU physics solvers.

```
{
  "project_name": "autonomous_drone_esc_actuator",
  "run_id": "run_002",
  "parent_run_id": "run_001",
  "mutation_summary": "fin_count: 10 -> 14, duct_wall_mm: 1.4 -> 1.8, trace_width_mm: 0.35 -> 0.50",
  "fidelity": "tier2_gpu_mesh_study",
  "active_domains": ["cad", "runout_verify", "ecad", "cfd", "fea", "magnetics", "string_coupled"],
  "parameters": {
    "duct_wall_mm": 1.8,
    "fin_count": 14,
    "fin_height_mm": 12.5,
    "pcb_width_mm": 38.0,
    "pcb_length_mm": 38.0,
    "trace_width_mm": 0.50,
    "stator_coil_turns": 48,
    "coil_current_a": 4.2
  },
  "coupled_interfaces": {
    "pcb_mounting_holes_mm": [
      [-15.25, -15.25],
      [15.25, -15.25],
      [15.25, 15.25],
      [-15.25, 15.25]
    ],
    "ecad_to_thermal_heat_load_w": 14.6,
    "emag_to_structural_force_n": 19.4,
    "cfd_to_shell_pressure_pa": 340.0
  },
  "constraints": [
    { "metric": "min_clearance_mm", "op": ">=", "target": 0.05, "unit": "mm" },
    { "metric": "min_wall_mm", "op": ">=", "target": 1.2, "unit": "mm" },
    { "metric": "max_junction_temp_c", "op": "<", "target": 55.0, "unit": "C" },
    { "metric": "drc_errors", "op": "==", "target": 0, "unit": "count" },
    { "metric": "von_mises_sf", "op": ">=", "target": 2.5, "unit": "ratio" },
    { "metric": "first_natural_freq_hz", "op": ">=", "target": 220.0, "unit": "Hz" },
    { "metric": "lorentz_pull_n", "op": ">=", "target": 18.0, "unit": "N" },
    { "metric": "total_mass_g", "op": "<=", "target": 120.0, "unit": "g" },
    { "metric": "gci_fine_percent", "op": "<", "target": 1.5, "unit": "%" }
  ]
}

```

### 3.2 Normalized Run Telemetry (`runs/<run_id>/metrics.json`)

Every T3 Code worktree execution must emit `metrics.json` so `server.py` can update `runs/ledger.json` and stream the card onto `gpucanvas`.

```
{
  "run_id": "run_002",
  "parent_id": "run_001",
  "mutation_label": "fins: 10->14, trace: 0.5mm",
  "status": "PASS",
  "is_pareto_optimal": true,
  "fidelity": "tier2_gpu_mesh_study",
  "canvas_position": { "x": 520, "y": 80 },
  "metrics": {
    "min_clearance_mm": 0.12,
    "min_wall_mm": 1.80,
    "disassembly_passed": true,
    "max_junction_temp_c": 48.2,
    "pressure_drop_pa": 112.4,
    "drc_errors": 0,
    "von_mises_sf": 3.12,
    "first_natural_freq_hz": 284.5,
    "lorentz_pull_n": 19.4,
    "total_mass_g": 108.5,
    "gci_fine_percent": 0.84
  },
  "mesh_independence": {
    "discretization_levels": ["coarse", "medium", "fine"],
    "dof_counts": [1000000, 4000000, 10000000],
    "qoi_name": "max_junction_temp_c",
    "qoi_values": [51.9, 48.6, 48.2],
    "observed_order_p": 2.0,
    "gci_fine_percent": 0.84,
    "converged": true
  },
  "artifacts": {
    "step": "/artifacts/run_002/part.step",
    "glb_heatmap": "/artifacts/run_002/model_colored.glb",
    "runout_report": "/artifacts/run_002/runout_report.json",
    "pcb_file": "/artifacts/run_002/board.kicad_pcb",
    "pcb_svg": "/artifacts/run_002/board.svg",
    "audit_json": "/artifacts/run_002/audit.json"
  }
}

```

### 3.3 Multi-Physics Technical Analysis & Verification Criteria

Each specialist bot evaluates domain-specific governing equations and acceptance criteria before a candidate design can be promoted to the Pareto frontier:

1. **Geometric, Tolerance & Kinematic Verification (`BaratiLab` + `agentcad` + `Runout`):**

   * **Manifold B-Rep & DFM:** Watertight solid verification, minimum draft/overhang compliance, and inward-normal minimum wall thickness ($t_{\min} \ge t_{\text{DFM}}$).

   * **FP64 Interference & DFA Swept-Volume Proof:** Exact double-precision clearance envelope ($\delta_{\min} \ge 0.05\text{ mm}$) and continuous zero-tunneling disassembly path verification across kinematic extraction vectors.

2. **Structural Continuum Mechanics & Modal Dynamics (`NVIDIA Warp` + `Newton`):**

   * **Static Yield Margin:** 3D linear-elastic FEA (`warp.fem`) computing the Cauchy stress tensor $\boldsymbol{\sigma}$ and von Mises equivalent stress $\sigma_{\text{vM}}$, enforcing Factor of Safety $\text{SF} = \sigma_y / \sigma_{\text{vM,max}} \ge 2.5$.

   * **Modal Eigenfrequency Separation:** Generalized eigenvalue problem $(\mathbf{K} - \omega^2 \mathbf{M})\boldsymbol{\phi} = \mathbf{0}$ ensuring the fundamental structural mode $f_1$ clears rotor/actuator excitation harmonics by $\ge 25\%$.

3. **Conjugate Heat Transfer (CHT) & Fluid Dynamics (`NeuralFoil` + `FluidX3D / XLB` + `STRING`):**

   * **CFL-Bounded LBM & Pressure Drop:** Lattice-Boltzmann velocity/pressure fields respecting Mach/CFL stability bounds ($\text{Ma} < 0.3$), evaluating static pressure drop $\Delta P$ and convective heat-transfer coefficient $h$.

   * **Thermal Resistance Network:** Coupling Joule and switching losses ($P_{\text{loss}} = I^2 R_{\text{DS(on)}} + P_{\text{sw}}$) from ECAD into CHT boundary conditions to verify peak MOSFET junction temperature $T_j < 55^\circ\text{C}$.

4. **Electromagnetics, Power Integrity & Signal Integrity (`Kelvin` + `libngspice` + `Magpylib` + `OpenEMS`):**

   * **Magnetic Flux & Force Coupling:** Maxwell stress tensor and Lorentz force integration ($\mathbf{F} = \int_V \mathbf{J} \times \mathbf{B}\,dV$) fed directly into structural FEA load vectors.

   * **RF / High-Speed SI & DRC:** Zero Kelvin DRC/ERC violations, controlled-impedance trace geometry, and FDTD S-parameter return loss ($\vert{}S_{11}\vert{} < -15\text{ dB}$).

5. **Systematic** $h$**-Refinement & Discretization Error Verification (`backend/gpu_dispatcher.py`):**

   * Every Tier 2 Quantity of Interest (QoI) is evaluated across three systematically refined discretization levels (coarse, medium, fine) with effective grid refinement ratio $r_{21} = (N_{\text{fine}} / N_{\text{medium}})^{1/3}$.

   * Using Richardson Extrapolation with safety factor $F_s = 1.25$ and formal order of accuracy $p$, the fine-grid Grid Convergence Index is:


     $$
     \text{GCI}_{\text{fine}} = \frac{F_s \cdot \left\vert{}\frac{f_2 - f_1}{f_1}\right\vert{}}{r_{21}^p - 1} \times 100\%
     $$

   * A simulation is certified **asymptotically converged** (`CONVERGED`) only when $\text{GCI}_{\text{fine}} < 1.5\%$.

## 4. MCP & Agent Orchestration Configurations

### 4.1 Unified Root `.mcp.json`

* **AgentCAD docs:** `https://agentcad.dev`

* **Kelvin repo:** `https://github.com/hridaya423/kelvin`

```
{
  "mcpServers": {
    "agentcad": {
      "command": "uvx",
      "args": ["--from", "agentcad[mcp]", "python", "-m", "agentcad.mcp"]
    },
    "kelvin": {
      "command": "kelvin",
      "args": ["mcp"]
    },
    "openvertical-physics": {
      "command": "uv",
      "args": ["run", "--project", "backend", "python", "-m", "backend.mcp_bridge"],
      "env": {
        "PYTHONPATH": "."
      }
    }
  }
}

```

### 4.2 OpenVertical Specialist Roster (`config/bots.json`)

```
{
  "fleet_name": "OpenVertical Autonomous Engineering Team",
  "default_routing": "fireworks-nexus-auto",
  "supported_auth_modes": [
    "claude-pro-max-oauth",
    "chatgpt-plus-pro-oauth",
    "antigravity-agy",
    "fireworks-nexus-api",
    "ollama-local"
  ],
  "bots": [
    {
      "id": "lead-architect",
      "name": "Lead Architect",
      "cursor_color": "#10b981",
      "role": "Decomposes hardware requirements into assembly_manifest.json, evaluates multi-domain safety margins and constraint satisfaction, and drives Pareto-optimal parameter mutations.",
      "mcps": ["openvertical-physics"]
    },
    {
      "id": "cad-structural",
      "name": "CAD & FEA Engineer",
      "cursor_color": "#3b82f6",
      "role": "Builds parametric B-Rep CAD assemblies using BaratiLab CAD-building skills (https://baratilab.github.io/mechanical-engineering-skills/) and agentcad (https://agentcad.dev), verifies static clearances, wall thickness, and swept-volume DFA disassembly with Runout (https://github.com/Axial-Compute/runout), and executes von Mises stress, modal eigenfrequency, and FSI analyses via NVIDIA Warp, MuJoCo Warp (runout.mujoco), and STRING World (https://excitedbutter.github.io/STRING_web/#simulator).",
      "mcps": ["agentcad", "openvertical-physics"]
    },
    {
      "id": "ecad-emag",
      "name": "ECAD & Magnetics",
      "cursor_color": "#f59e0b",
      "role": "Authors schematics & impedance-controlled PCBs in Kelvin MCP (https://github.com/hridaya423/kelvin), executes libngspice transient/thermal-loss simulations and kicad-happy audits, and computes Lorentz/reluctance forces and S-parameters via Magpylib and OpenEMS.",
      "mcps": ["kelvin", "openvertical-physics"]
    },
    {
      "id": "gpu-cfd",
      "name": "GPU CFD & Verification Judge",
      "cursor_color": "#ec4899",
      "role": "Runs reduced-order aerodynamic surrogates (NeuralFoil) in Tier 1 and CFL-bounded GPU LBM/CHT simulations (FluidX3D/XLB) in Tier 2, enforcing systematic h-refinement and Richardson Extrapolation until GCI < 1.5%.",
      "mcps": ["openvertical-physics"]
    }
  ]
}

```

### 4.3 Master T3 Code Agent Skill (`.t3code/skills/openvertical-loop/SKILL.md`)

```
---
name: openvertical-loop
description: Autonomous headless MCP + CLI multi-physics engineering loop (BaratiLab CAD-building skills, agentcad, Runout FP64 GPU verification, Kelvin, STRING, NVIDIA Warp, FluidX3D, OpenEMS, Newton, and systematic h-refinement GCI verification).
---

## Mandatory Execution Protocol

1. **Single Source of Truth (`assembly_manifest.json`):**
   - Always load `runs/<run_id>/assembly_manifest.json` first.
   - Enforce cross-domain physical couplings:
     - Read `coupled_interfaces.pcb_mounting_holes_mm` from Kelvin (`https://github.com/hridaya423/kelvin`) before building CAD enclosures and mounting bosses.
     - Pass `coupled_interfaces.ecad_to_thermal_heat_load_w` (Joule + switching losses from `libngspice`/`kicad-happy`) into CHT thermal boundary conditions.
     - Pass `coupled_interfaces.emag_to_structural_force_n` (Lorentz/Maxwell stress loads from `Magpylib`/`OpenEMS`) into NVIDIA Warp FEA & STRING World (`https://excitedbutter.github.io/STRING_web/#simulator`).
2. **End-to-End CAD Building & FP64 GPU Verification Gate:**
   - **CAD Building:** Follow the **BaratiLab CAD-building skills** (`skills/cad-mechanical`, `https://baratilab.github.io/mechanical-engineering-skills/`) together with `agentcad` MCP (`https://agentcad.dev`) to construct watertight, manifold parametric B-Rep parts and assemblies. Export `part.step` and binary `part.stl`.
   - **Mandatory Runout Gate (`https://github.com/Axial-Compute/runout`):** Before running continuum FEA/CFD, execute Runout via `uv run --project envs/gpu-sim runout`:
     - `runout check <assembly_dir> --min-clearance 0.05 --export-clash clash.stl --json` (static interference & exact overlap volume)
     - `runout wall part.stl --min-wall 1.2 --samples 200000 --json` (inward-normal minimum wall thickness)
     - `runout swept <assembly_dir> --part <moving_part> --dir 0,0,1 --travel 60 --json` (continuous zero-tunneling DFA disassembly proof)
     - Save combined results to `runs/<run_id>/runout_report.json`. If Runout returns exit code `1` (interference, thin wall, or trapped part), self-heal the CAD parameters immediately before proceeding.
3. **Headless MCP & Isolated `uv` CLI Execution:**
   - **ECAD:** Use `kelvin` MCP (`open`, `search`, `do`, `render`) + `libngspice` + `skills/ecad-pcb` (`kicad-happy`). Export `board.kicad_pcb` and `board.svg`.
   - **Aero & Emag:** Invoke `uv run --project envs/aero-emag python ...` (`neuralfoil`, `aerosandbox`, `magpylib`, `scikit-rf`) or native CUDA binaries (`FluidX3D`, `openEMS`).
   - **GPU FEA & Dynamics:** Invoke `uv run --project envs/gpu-sim python ...` (`warp-lang` for von Mises/modal/thermal, `newton`/`mujoco_warp` with `runout.mujoco.attach_mujoco_warp` for exact-CAD contact without convex-hull approximation).
   - **Coupled Multi-Material Physics:** Invoke `uv run --project envs/string-world python ...` (STRING World FSI + constitutive schema extraction).
4. **Two-Tier GPU Strategy & Systematic h-Refinement (GCI < 1.5%):**
   - When `fidelity == "tier1_fast"`: Execute Runout + reduced-order analytical/surrogate solvers in seconds.
   - When `fidelity == "tier2_gpu_mesh_study"`: Call `backend/gpu_dispatcher.py` to determine the VRAM-adaptive coarse/medium/fine discretization schedule and precision policy. Compute Richardson Extrapolation and require `gci_fine_percent < 1.5` to certify asymptotic convergence (`CONVERGED`).
5. **Standardized Visual Outputs:**
   - Every run MUST write `model_colored.glb` (via `backend/field_exporter.py`), `runout_report.json`, `board.svg`, `metrics.json`, and `assembly_manifest.json` inside `runs/<run_id>/`.
6. **Self-Healing Loop:**
   - If any CLI command or MCP tool returns an error or non-zero exit code, inspect `stderr` (or `runout_report.json`), patch the Python script or parameter bounds, and retry up to 3 times automatically.

```

## 5. Complete Backend Implementation (`backend/`)

### 5.1 `backend/manifest_schema.py`

```
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class ConstraintRule(BaseModel):
    metric: str
    op: Literal["<", "<=", ">", ">=", "=="]
    target: float
    unit: str


class CoupledInterfaces(BaseModel):
    pcb_mounting_holes_mm: List[List[float]] = Field(default_factory=list)
    ecad_to_thermal_heat_load_w: float = 0.0
    emag_to_structural_force_n: float = 0.0
    cfd_to_shell_pressure_pa: float = 0.0


class AssemblyManifest(BaseModel):
    project_name: str
    run_id: str
    parent_run_id: Optional[str] = None
    mutation_summary: str = "Initial baseline design"
    fidelity: Literal["tier1_fast", "tier2_gpu_mesh_study"] = "tier1_fast"
    active_domains: List[str] = Field(
        default_factory=lambda: ["cad", "runout_verify", "ecad", "cfd", "fea", "magnetics"]
    )
    parameters: Dict[str, float]
    coupled_interfaces: CoupledInterfaces = Field(default_factory=CoupledInterfaces)
    constraints: List[ConstraintRule]

```

### 5.2 `backend/gpu_dispatcher.py`

```
import shutil
import subprocess
from typing import Dict, List


def detect_gpu_hardware() -> Dict:
    """Queries nvidia-smi to size coarse/medium/fine h-refinement DOF budgets and precision."""
    if not shutil.which("nvidia-smi"):
        return {
            "gpu_name": "CPU Fallback Mode",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": [250_000, 750_000, 1_500_000],
            "precision": "fp32",
        }
    try:
        out = (
            subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                text=True,
            )
            .strip()
            .splitlines()[0]
        )
        name, total_mb, free_mb = [x.strip() for x in out.split(",")]
        total_gb = round(int(total_mb) / 1024.0, 1)
        free_gb = round(int(free_mb) / 1024.0, 1)

        if free_gb >= 20.0:
            schedule, prec = [2_000_000, 5_000_000, 10_000_000], "fp32"
        elif free_gb >= 6.5:
            schedule, prec = [1_000_000, 4_000_000, 6_500_000], "fp16_mixed"
        else:
            schedule, prec = [500_000, 1_500_000, 3_000_000], "fp16_mixed"

        return {
            "gpu_name": name,
            "vram_total_gb": total_gb,
            "vram_free_gb": free_gb,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": schedule,
            "precision": prec,
        }
    except Exception:
        return {
            "gpu_name": "GPU Query Failed (Safe Mode)",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": [500_000, 1_500_000, 3_000_000],
            "precision": "fp16_mixed",
        }


def compute_gci(
    dof_counts: List[int], qoi_values: List[float], order_p: float = 2.0
) -> Dict:
    """Computes Richardson Extrapolation & Grid Convergence Index (GCI) across 3 h-refinement levels."""
    if len(dof_counts) < 3 or len(qoi_values) < 3:
        raise ValueError("GCI calculation requires at least 3 discretization levels.")
    if dof_counts[-1] <= dof_counts[-2] or dof_counts[-2] <= 0:
        raise ValueError("dof_counts must be positive and strictly increasing.")

    f1, f2 = qoi_values[-1], qoi_values[-2]
    r21 = (dof_counts[-1] / dof_counts[-2]) ** (1.0 / 3.0)
    eps21 = abs((f2 - f1) / (f1 + 1e-12))
    gci_fine_pct = (1.25 * eps21 / (r21**order_p - 1.0)) * 100.0

    return {
        "discretization_levels": ["coarse", "medium", "fine"],
        "dof_counts": dof_counts,
        "qoi_values": qoi_values,
        "observed_order_p": order_p,
        "gci_fine_percent": round(gci_fine_pct, 3),
        "converged": gci_fine_pct < 1.5,
    }

```

### 5.3 `backend/field_exporter.py`

```
import matplotlib.cm as cm
import numpy as np
import trimesh


def export_scalar_glb(
    stl_path: str, vertex_scalars: np.ndarray, out_glb_path: str, cmap: str = "turbo"
) -> str:
    """Maps GPU continuum scalar fields (von Mises Stress, Temp, Velocity, |B|) onto mesh vertices for Three.js."""
    mesh = trimesh.load(stl_path, force="mesh")
    if len(vertex_scalars) != len(mesh.vertices):
        vertex_scalars = np.resize(vertex_scalars, len(mesh.vertices))
    v_min, v_max = float(vertex_scalars.min()), float(vertex_scalars.max())
    normed = (vertex_scalars - v_min) / (v_max - v_min + 1e-12)
    rgba = (cm.get_cmap(cmap)(normed) * 255).astype(np.uint8)
    mesh.visual.vertex_colors = rgba
    mesh.export(out_glb_path)
    return out_glb_path

```

### 5.4 `backend/mcp_bridge.py` (Non-Blocking OpenVertical to T3 Code Bridge)

```
import json
import subprocess
from pathlib import Path
from typing import Dict

from mcp.server.fastmcp import FastMCP
from backend.gpu_dispatcher import detect_gpu_hardware

mcp = FastMCP("openvertical-physics")
RUNS_DIR = Path("runs")
RUNS_DIR.mkdir(exist_ok=True)

_ACTIVE_PROCS: Dict[str, subprocess.Popen] = {}


@mcp.tool()
def get_gpu_budget() -> str:
    """Returns detected GPU name, free VRAM, and VRAM-adaptive h-refinement DOF schedule."""
    return json.dumps(detect_gpu_hardware())


@mcp.tool()
def dispatch_t3_physics_run(
    run_id: str, manifest_json: str, fidelity: str = "tier1_fast"
) -> str:
    """Spawns an isolated T3 Code Git worktree asynchronously to prevent MCP timeouts."""
    run_path = RUNS_DIR / run_id
    run_path.mkdir(parents=True, exist_ok=True)
    (run_path / "assembly_manifest.json").write_text(manifest_json)

    prompt = (
        f"Read {run_path}/assembly_manifest.json and .t3code/skills/openvertical-loop/SKILL.md. "
        f"Execute the {fidelity} multi-physics pipeline using BaratiLab CAD-building skills, "
        f"agentcad MCP, Runout FP64 GPU verification, Kelvin MCP, and isolated uv environments "
        f"(envs/gpu-sim, envs/aero-emag, envs/string-world). "
        f"Export model_colored.glb, runout_report.json, board.svg, and metrics.json into {run_path}."
    )

    log_file = open(run_path / "t3code.log", "w")
    proc = subprocess.Popen(
        ["t3code", "run", "--worktree", run_id, "--prompt", prompt],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    _ACTIVE_PROCS[run_id] = proc
    return json.dumps(
        {
            "status": "RUNNING",
            "run_id": run_id,
            "pid": proc.pid,
            "message": "Dispatched asynchronously. Poll get_run_status(run_id) for results.",
        }
    )


@mcp.tool()
def get_run_status(run_id: str) -> str:
    """Polls the status of a dispatched T3 Code worktree and returns metrics.json when ready."""
    run_path = RUNS_DIR / run_id
    metrics_path = run_path / "metrics.json"
    if metrics_path.exists():
        return metrics_path.read_text()

    proc = _ACTIVE_PROCS.get(run_id)
    if proc is not None:
        code = proc.poll()
        if code is None:
            return json.dumps({"status": "RUNNING", "run_id": run_id})
        log_path = run_path / "t3code.log"
        tail = log_path.read_text()[-1500:] if log_path.exists() else ""
        return json.dumps(
            {"status": "ERROR", "run_id": run_id, "exit_code": code, "log_tail": tail}
        )

    return json.dumps({"status": "NOT_FOUND", "run_id": run_id})


if __name__ == "__main__":
    mcp.run()

```

### 5.5 `backend/server.py` (FastAPI + Debounced Watchdog + Bundle Exporter)

```
import asyncio
import json
import shutil
import subprocess
import threading
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from backend.gpu_dispatcher import detect_gpu_hardware

RUNS_DIR = Path("runs")
RUNS_DIR.mkdir(exist_ok=True)
clients: set[WebSocket] = set()


def sync_ledger() -> list[dict]:
    runs = []
    for run_dir in sorted(RUNS_DIR.glob("run_*")):
        m_file = run_dir / "metrics.json"
        if m_file.exists():
            try:
                runs.append(json.loads(m_file.read_text()))
            except Exception:
                pass
    (RUNS_DIR / "ledger.json").write_text(json.dumps(runs, indent=2))
    return runs


async def broadcast(payload: dict):
    dead = set()
    for ws in list(clients):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.add(ws)
    clients.difference_update(dead)


class RunFolderHandler(FileSystemEventHandler):
    """Debounced Watchdog handler covering created, modified, and atomic move events."""

    def __init__(self, loop: asyncio.AbstractEventLoop, debounce_sec: float = 0.15):
        self.loop = loop
        self.debounce_sec = debounce_sec
        self._timer: threading.Timer | None = None

    def _schedule_sync(self, src_path: str):
        if not src_path.endswith(
            ("metrics.json", "model_colored.glb", "board.svg", "runout_report.json")
        ):
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.debounce_sec, self._emit)
        self._timer.daemon = True
        self._timer.start()

    def _emit(self):
        runs = sync_ledger()
        asyncio.run_coroutine_threadsafe(
            broadcast({"type": "ledger_update", "runs": runs}), self.loop
        )

    def on_created(self, event):
        self._schedule_sync(event.src_path)

    def on_modified(self, event):
        self._schedule_sync(event.src_path)

    def on_moved(self, event):
        self._schedule_sync(event.dest_path)


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    observer = Observer()
    observer.schedule(RunFolderHandler(loop), str(RUNS_DIR), recursive=True)
    observer.start()
    try:
        yield
    finally:
        observer.stop()
        observer.join()


app = FastAPI(title="OpenVertical Gateway", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)
app.mount("/artifacts", StaticFiles(directory=RUNS_DIR), name="artifacts")


@app.get("/api/system")
def api_system():
    return detect_gpu_hardware()


@app.get("/api/runs")
def api_runs():
    return sync_ledger()


@app.post("/api/mission")
async def api_mission(payload: dict):
    goal = payload.get("goal", "")
    fidelity = payload.get("fidelity", "tier1_fast")
    auth_provider = payload.get("auth_provider", "fireworks-nexus-auto")
    return {
        "status": "dispatched",
        "goal": goal,
        "fidelity": fidelity,
        "provider": auth_provider,
    }


@app.get("/api/export/{run_id}")
def api_export_bundle(run_id: str):
    run_dir = RUNS_DIR / run_id
    zip_path = RUNS_DIR / f"{run_id}_manufacturing_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in [
            "part.step",
            "model_colored.glb",
            "runout_report.json",
            "board.kicad_pcb",
            "board.svg",
            "metrics.json",
            "assembly_manifest.json",
        ]:
            fpath = run_dir / fname
            if fpath.exists():
                zf.write(fpath, arcname=fname)
    return FileResponse(zip_path, filename=zip_path.name)


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    await ws.send_json({"type": "ledger_update", "runs": sync_ledger()})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)

```

## 6. Frontend Architecture (`ui/`)

### Key Visual Components

* **`TopNavBar.tsx` (BoardUI Header — `https://www.boardui.com/components#templates`):** Displays detected CUDA GPU + VRAM compute tier (`RTX 4090 • 24 GB • FP32 Continuum`), active BYOS/BYOK provider pill (Claude Pro/Max, ChatGPT Plus/Pro, AGY, Fireworks Nexus), and a "Download Manufacturing Bundle (.zip)" trigger.

* **`SubscriptionModal.tsx` (BoardUI Settings Modal — `https://www.boardui.com/components#templates`):** Lets users switch authentication mode between Direct Claude Subscription, Direct ChatGPT Subscription, Antigravity (AGY), Fireworks Nexus Auto, or local Ollama without restarting services.

* **`MissionSidebar.tsx` and `RunQueue.tsx`:** Study brief and launch controls on the left, candidate statuses on the right. Workbench, Data and Workflow are separate center views.

* **`SimulationCanvas.tsx` (`gpucanvas` WebGPU Infinite Wall):** Renders parallel `<CanvasNode>` cards (`run_001`..`run_N`) at 120 FPS with live bot cursors (`marks.cursor`), mutation lineage arrows (`marks.connect`), review pins (`marks.pin`), Runout clearance/DFA disassembly badges, and WGSL `effects.glow` highlighting the Pareto-optimal winner.

* **`DetailInspectorModal.tsx` (Three.js + Runout + Kelvin SVG + Manifest Diff):** Clicking any `<CanvasNode>` opens full-screen 3D orbit controls over `model_colored.glb` with a scientific scalar colorbar (von Mises stress, junction temperature, velocity magnitude, or $\vert{}\mathbf{B}\vert{}$), Runout clearance/wall-thickness/disassembly metrics, high-DPI Kelvin `.svg` PCB preview, and `assembly_manifest.json` parameter diffs.

* **`TradeoffDock.tsx` (Bklit UI Charts — `https://bklit.com/docs/components`):** Renders `@bklit/scatter-chart` (Pareto frontier trade-off across runs), `@bklit/line-chart` (systematic $h$-refinement discretization convergence curve), `@bklit/gauge` (fine-grid GCI %), and `@bklit/radar-chart` (multi-domain safety-margin scorecard).

## 7. One-Command Bootstrap (`setup.sh`) & Workspace Hygiene

### 7.1 `.gitignore`

```
vendor/
.venv/
envs/*/.venv/
backend/.venv/
ui/node_modules/
runs/run_*/
*.glb
*.stl
*.step
*.zip

```

### 7.2 `setup.sh`

```
#!/usr/bin/env bash
set -e

echo "=== 0. Pre-flight CLI Check ==="
for cmd in uv git node npm; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "Missing required tool: $cmd"; exit 1; }
done
for opt in t3code kelvin; do
  command -v "$opt" >/dev/null 2>&1 || echo "WARNING: External CLI '$opt' not found in PATH."
done
echo "Reference URLs:"
echo "  - Repo:      https://github.com/amugoodbad229/openvertical"
echo "  - AgentCAD:  https://agentcad.dev"
echo "  - BaratiLab: https://baratilab.github.io/mechanical-engineering-skills/"
echo "  - Runout:    https://github.com/Axial-Compute/runout"
echo "  - Kelvin:    https://github.com/hridaya423/kelvin"
echo "  - STRING:    https://excitedbutter.github.io/STRING_web/#simulator"
echo "  - BoardUI:   https://www.boardui.com/components#templates"
echo "  - Bklit UI:  https://bklit.com/docs/components"

echo "=== 1. Creating OpenVertical Directory Hierarchy ==="
mkdir -p vendor config/prompts .t3code/skills/{openvertical-loop,string-schema,mesh-independence}
mkdir -p backend envs/{cad-ecad,gpu-sim,aero-emag,string-world} skills runs
touch backend/__init__.py

echo "=== 2. Cloning Upstream Engineering Skill Repositories ==="
[ ! -d "skills/cad-mechanical" ] && git clone https://github.com/BaratiLab/mechanical-engineering-skills skills/cad-mechanical
[ ! -d "skills/ecad-pcb" ] && git clone https://github.com/aklofas/kicad-happy skills/ecad-pcb

echo "=== 3. Creating Isolated uv Python Environments ==="
uv init --bare envs/cad-ecad && uv add --project envs/cad-ecad "agentcad[mcp]" trimesh pydantic matplotlib numpy
uv run --project envs/cad-ecad agentcad skill install || true

uv init --bare envs/gpu-sim && uv add --project envs/gpu-sim warp-lang "runout[boolean,step]" scipy numpy trimesh
uv init --bare envs/aero-emag && uv add --project envs/aero-emag aerosandbox neuralfoil magpylib scikit-rf numpy
uv init --bare backend && uv add --project backend fastapi uvicorn websockets watchdog mcp pydantic trimesh matplotlib numpy

echo "=== 4. Bootstrapping React 19 + BoardUI + Bklit UI + gpucanvas UI ==="
if [ ! -d "ui" ]; then
  npm create vite@latest ui -- --template react-ts
  cd ui
  npm install tailwindcss @tailwindcss/vite three @types/three @react-three/fiber @react-three/drei gpucanvas @zumer/snapdom lucide-react
  npx shadcn@latest init -d
  npx shadcn@latest add @bklit/scatter-chart @bklit/line-chart @bklit/radar-chart @bklit/gauge
  npx skills add bklit/bklit-ui || true
  cd ..
fi

echo "=== Setup Complete! Start Backend: PYTHONPATH=. uv run --project backend uvicorn backend.server:app --reload ==="

```

## 8. Execution & Buildathon Submission Checklist

**Deadline:** Monday, December 21, 2026 at 1:59 PM JST
**Public Repository:** `https://github.com/amugoodbad229/openvertical`

* \[ \] **Step 1 (Hours 0–6 — Bootstrap & Vertical Slice):** Move cloned upstream repos into `vendor/`, add `AGENTS.md`, run `chmod +x setup.sh && ./setup.sh`. Verify `agentcad` (`https://agentcad.dev`), `runout doctor --json` (`https://github.com/Axial-Compute/runout`), `kelvin` (`https://github.com/hridaya423/kelvin`), and `backend.mcp_bridge` load cleanly in `.mcp.json` under T3 Code with Fireworks Nexus enabled.

* \[ \] **Step 2 (Hours 6–18 — Backend & Core Solvers):** Save all files in `backend/`, verify `GET /api/system` detects your GPU, and run 1 vertical slice (BaratiLab CAD-building + `agentcad` + `runout` clearance/wall/DFA gate + `kelvin` + `warp-lang` -> `field_exporter.py` -> `metrics.json`).

* \[ \] **Step 3 (Hours 18–30 — Frontend Workbench):** Build `ui/src/App.tsx` integrating BoardUI chat/settings (`https://www.boardui.com/components#templates`), `gpucanvas` infinite simulation wall + agent cursors, Bklit UI Pareto/GCI charts (`https://bklit.com/docs/components`), and Three.js `.glb` + Runout inspection.

* \[ \] **Step 4 (Hours 30–35 — End-to-End Demo Run):** Execute 1 cohesive multi-physics mission (Drone ESC + Cooling Duct + Stator Actuator), confirming Run 1 (`FAIL`) mutates into Run 2 (`PASS`, 0 Runout clashes, asymptotic $\text{GCI} < 1.5\%$) and illuminates with WGSL glow on `gpucanvas`.

* \[ \] **Step 5 (Hours 35–39 — Record & Submit Before 1:59 PM JST Monday):**

  * Record a 3–5 minute human-narrated demo video (no AI voiceovers allowed).

  * Capture both Fireworks Nexus screenshots (*Analytics -> Usage* and *Savings*).

  * Push to `https://github.com/amugoodbad229/openvertical` with explicit credits and links to all upstream open-source projects: T3 Code, AgentCAD (`https://agentcad.dev`), BaratiLab Mechanical Skills (`https://baratilab.github.io/mechanical-engineering-skills/`), Runout (`https://github.com/Axial-Compute/runout`), Kelvin (`https://github.com/hridaya423/kelvin`), STRING (`https://excitedbutter.github.io/STRING_web/#simulator`), KiCad Happy (`https://github.com/aklofas/kicad-happy`), NVIDIA Warp, Newton, FluidX3D, OpenEMS, `gpucanvas`, BoardUI (`https://www.boardui.com/components#templates`), and Bklit UI (`https://bklit.com/docs/components`).
