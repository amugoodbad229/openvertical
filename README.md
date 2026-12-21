# OpenVertical

**OpenVertical is an AI engineer for hardware teams: it designs, routes, simulates and verifies CAD, PCB and physics in one workbench, so you see which design passes and why.**

Run a reference study, inspect the evidence for each check, or replay a physics simulation in the browser. OpenVertical is your AI engineer by your side — from goal to finish.

## Watch

[![OpenVertical launch video — click to watch the 36-second launch film](media/showcase/launch_video_poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/showreel)

**▶ [Launch video](https://github.com/amugoodbad229/openvertical/releases/tag/showreel)** — 36 s, 1080p60, original score. Opens with the test-suite commands typed live. [Share copy, 16 MB](media/showcase/openvertical_terminal_launch_showreel_share.mp4) · [Release master, 170 MB](https://github.com/amugoodbad229/openvertical/releases/download/showreel/openvertical_showreel_1080p60.mp4)

[![OpenVertical real full-suite demo — click to watch the working workbench](media/showcase/real_demo_poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/demo-kit)

**▶ [Full-suite real demo](https://github.com/amugoodbad229/openvertical/releases/tag/demo-kit)** — 4:24 real-time capture of the working app (chatbox → docked brief → CAD, PCB, grille, simulations, verification, granular, contact). Also in the kit: 2:56 sped-up cut, flat 52 s trailer, [narration](media/demo-kit/NARRATION.md), [product dossier](media/demo-kit/PRODUCT.md).

[Explore the CAD study](runs/mounting_tab/README.md) · [Buildathon checklist](HACKATHON.md)

## Quick start: browse the saved studies

Install [Git](https://git-scm.com/install), [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 24](https://nodejs.org/en/download) with npm. Open PowerShell on Windows or a terminal on macOS/Linux. Use these same commands on all three:

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --locked --project backend --python 3.14
npm --prefix ui ci
npm --prefix ui run build
uv run --locked --project backend uvicorn backend.server:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** and select **CAD Study**, **Grille Study**, **Simulations** or **Verification**. These tabs use bundled results. **No NVIDIA GPU, Docker, solver checkout, API key or paid subscription is needed to browse them.** On a fresh clone, the live mission board has no locally generated candidates until you run one.

In a second terminal, run `node scripts/smoke_workbench.mjs` to check the server and bundled assets. The [setup and hardware guide](docs/engineering-setup.md) covers Windows, macOS and Linux, solver reruns, developer mode and troubleshooting.

## Try the CAD study

Open **CAD Study → Mounting tab** to orbit the solid, download its STEP or STL, and inspect three analyses tied to the same part. The [study files and plots](runs/mounting_tab/README.md) are also available without starting the app.

- **Structural FEA:** Clamp the left face and load the right face. Inspect the stress field, deflection, reaction force and mesh sensitivity.
- **Airflow:** Inspect the velocity field around the actual CAD section, not an isolated airfoil estimate.
- **Magnetic field:** Inspect the flux density and probe result for a separate, uniformly magnetized material case on the same geometry.

Open **Grille Study** for a [50% chord airflow comparison](runs/grille_study/README.md): same openings, half the depth, with pressure drop and mesh checks for both designs.

## Demo library

[Watch the real full-suite demo](https://github.com/amugoodbad229/openvertical/releases/tag/full-suite-demo): a real-time capture of the working workbench on **OV-MTC**, a bench-top multi-physics test cell. Start at the chatbox, type one goal, hit **Run** — the chat docks to a narrow brief on the left while the workbench, CAD, PCB, grille, simulations, verification and physics benches run on the right. [Product dossier](media/launch/demo5/real/PRODUCT.md) · [Narration script](media/launch/demo5/real/NARRATION.md) · [Capture notes](media/launch/demo5/real/README.md).

[Watch the 36-second launch showreel](https://github.com/amugoodbad229/openvertical/releases/tag/showreel): flat motion graphics drawn in code, not screenshots. Real test suites are typed in the terminal, then the dual-channel RC filter is routed and deliberately shorted, the mounting tab is meshed and loaded, 3,989 granular particles collapse, the XPBD contact drop lands on the beat, and the verification tiles stamp to 13/13 — all scored to an original 120 BPM track. [How it is made and claim sources](media/launch/showreel/README.md) · [Shot list](media/launch/showreel/SHOT_LIST.md).

[Watch the PCB and granular bench](https://github.com/amugoodbad229/openvertical/releases/tag/pcb-granular): a fresh two-channel PCB from circuit and placement to routed copper and fault tests, followed by dry sand collapse and Newton/Warp rigid contact. Open **PCB Study**, **Granular**, or **Rigid Contact** in the workbench.

[Watch the 52-second flat cinematic cut](https://github.com/amugoodbad229/openvertical/releases/tag/cinematic-flat): every screen shown straight to the viewer — no tilted angles — cut from the current real recording that says **Run**. The earlier oblique `cinematic-proof` cut is superseded. [Cut notes](media/demo/cinematic/FLAT_CUT.md) · [Project story and Nexus disclosure](media/demo/cinematic/NEXUS_AND_STORY.md).

The earlier **goal-to-results film** starts with a blank study, types the goal into the app, and records the actual two-candidate run. It also includes the now-archived [Panda arm study](runs/panda_study/README.md), saved physics replays, and the thirteen-check evidence. [Watch the 4:18 film](https://github.com/amugoodbad229/openvertical/releases/tag/goal-to-results) · [Narration and chapters](media/demo/goal-first/NARRATION.md).

[![A goal being typed into an empty OpenVertical study](media/demo/goal-first/goal-first-poster.jpg)](https://github.com/amugoodbad229/openvertical/releases/tag/goal-to-results)

To try the opening workflow, choose **New study** in the workbench or open `http://127.0.0.1:8000/?new=1`. The written goal is saved with the run; the two cooling-duct candidates are predefined.

[Watch the earlier 4:55 evidence reel](media/demo/openvertical_all_tasks_silent.mp4) or browse the [separate clip for every engineering task](DEMOS.md). These task clips show saved reference evidence.

[![OpenVertical all-task walkthrough](media/demo/tasks/00-introduction-poster.jpg)](media/demo/openvertical_all_tasks_silent.mp4)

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

The build and reference runs used an **Acer Nitro AN515-45 laptop** with **Windows 11 Home**, an **AMD Ryzen 5 5600H** (6 cores / 12 threads), **16 GB-class RAM** (15.4 GiB reported by Windows) and an **NVIDIA RTX 3060 Laptop GPU with 6 GB VRAM**. See the [hardware guide](docs/engineering-setup.md#hardware) for recommendations by task.

## How OpenVertical is built

The interface is a React and TypeScript app built with Vite, with Three.js for the 3D viewer and Keyline Icons for interface icons. A Python FastAPI gateway connects it to isolated solver environments and writes each result to disk for inspection.

The engineering stack combines:

- **Mechanical design:** AgentCAD, build123d and CadQuery for parametric solid CAD, with BaratiLab skills for mechanical design checks.
- **PCB:** KiCad and Kelvin for routing, design rules and connectivity, with kicad-happy for board audits, mounting points and loss estimates.
- **Geometry and simulation:** Runout for clearance, wall thickness and disassembly checks; NVIDIA Warp for GPU structural and thermal analysis; OpenFOAM for airflow and heat conduction; **Newton XPBD on Warp** for the current rigid-contact study. The old MuJoCo results are preserved as archive evidence.
- **Aero, magnetics and RF:** NeuralFoil, AeroSandbox, Magpylib and scikit-rf, plus a native 2D FDTD check.
- **STRING:** String_Agent for vibrating-string solver checks, and STRING World MPM/FEM with Newton for the bread tear, water pour, dam break and filament-contact runs.
- **Granular flow:** The upstream STRING World sand case uses Warp MPM on CUDA. It is a separate run from the Newton rigid-contact check.
- **Launch film:** Python with Pillow, NumPy and FFmpeg. The trailer uses synthesized sound effects, not narration.

OpenVertical's original code is [MIT-licensed](LICENSE). The upstream engineering repositories are publicly available and keep their own licenses; some, such as STRING, specify terms by component. The [third-party notices](THIRD_PARTY_NOTICES.md) list licenses and terms, including the separate terms for hosted services and optional tools.

## Buildathon disclosure

For the Fireworks Ultra-fast Buildathon, the coding agent was **Codex inside T3 Code**. The Nexus model option was **Nexus Auto through ChatGPT**; the builder used ChatGPT only and did not select individual models. The builder has a **$20 ChatGPT subscription** and also reports a **Claude subscription for this month**. The builder reports that Nexus Auto handled model selection without hitting a quota limit, including at maximum settings. This is the builder's experience, not a guarantee of Nexus limits.

Codex/T3 Code also assisted with implementation, tests, documentation and the separate launch trailer. Nexus usage evidence is submitted privately through the event portal; see the [buildathon checklist](HACKATHON.md) for the submission details.
