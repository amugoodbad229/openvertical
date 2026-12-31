# OpenVertical — Agent Instructions

This workspace is the OpenVertical autonomous multi-physics engineering studio.

## Moto — an AI engineer by your side

**Design. Simulate. Verify.** OpenVertical is the AI engineer beside the hardware engineer from the first sentence of a goal to the signed-off evidence. One goal in; a designed, simulated and verified product out.

### Five pillars — from goal to finish

1. **Goal** — the engineer writes what must be true (chatbox: "What do you want to check?"). The goal is saved with the run; OpenVertical splits it into the checks the study needs and runs them together.
2. **Design** — parametric CAD (B-rep, STEP/STL) and ECAD (schematic, placement, routing) are built and checked: topology, DFM/DFA clearance, wall thickness, swept disassembly.
3. **Simulate** — the same geometry goes through the multi-physics suite: structural and thermal FEA, CFD/airflow and heat transfer, aero, magnetics, RF and FDTD, granular MPM and rigid contact, plus liquid and particle replays.
4. **Verify** — no result is accepted on one mesh: mesh-independence and GCI studies, fault-injection tests (shorts, removed copper), conservation and equilibrium checks, and assertion-level evidence behind every claim.
5. **Decide and deliver** — candidates are compared side by side; the Verification drawer lists every check and assertion with its measured value; models, reports and evidence are exported ready to hand over.

### Organized testing suites

- **Mechanical suite (BaratiLab skills ingrained):** skills/cad-mechanical carries the BaratiLab mechanical-engineering skills (parametric B-rep, GD&T, DFM/DFA, tolerances, quick FEA). Every mechanical study includes a mesh-independence study (coarse vs fine, GCI, Richardson estimate) beside stress, deflection, reaction and modal checks — e.g. mounting tab 65,280 to 102,000 tetrahedra, delta 2.26%; electronics cooling DOFs 126/238/462, GCI 0.082%.
- **Electronics suite:** schematic and netlist, placement, routing, DRC, connectivity and injected-fault tests (dual RC filter: 9 opens to 0, 18 tracks, 0 violations; bridge control 3 violations; removed-trace control 2 opens).
- **Fluids and thermal suite:** grille 50% chord comparison, channel flow and conduction, electronics cooling gate below 55 C, mesh checks for both cases.
- **Fields suite:** aero estimates, magnetostatics (force, flux, probe), RF return loss, 2D FDTD wave check.
- **Media and contact suite:** granular column collapse (MPM) and XPBD drop/contact.
- **Harness:** one verification report (13 checks, 498 assertions on the saved reference run), parallel candidate evaluation, and the Workbench / Data / Workflow / Verification views that surface it.


## Pointers

- **Architecture & implementation spec:** [openvertical_blueprint.md](openvertical_blueprint.md) — read the relevant section before changing code or configuration.
- **Upstream reference clones:** `vendor/` (gitignored, read-only) — `kelvin`, `runout`, `simcode`, `String`, `t3code`.
- **Domain skills & solver wrappers:** `skills/` — `cad-mechanical` (BaratiLab mechanical-engineering-skills), `ecad-pcb` (aklofas/kicad-happy), plus GPU solver skill folders.
- **Direct aerodynamic solver suite (no app required):** [aero/README.md](aero/README.md) & [aero/AGENTS.md](aero/AGENTS.md) — unified non-breaking CLI/Python entry point (`$env:PYTHONPATH="."; uv run --project backend python -m aero doctor`) wrapping GPU-native `ovrans`, `ovmesh3d`, `ovflow` (native Rust/wgpu GPU; `ovflow_gpu` compat alias), `ovair`, `ovxlb`, `ovpyfr`, `ovfoam` (GPU-required), plus `ovaero`, `ovpipeline`, and legacy `su2`.
- **Upstream repository:** https://github.com/amugoodbad229/openvertical

## Working rules

- Run all Python through `uv`; never use `pip`, `python`, or hand-created virtualenvs.
  - Backend: `uv run --project backend ...` (from the repository root with `PYTHONPATH=.`).
  - Isolated solvers live under `envs/<name>/` and run with `uv run --project envs/<name> ...`.
- Keep `vendor/` untouched; it is a local read-only mirror of upstream projects.
- Backend code lives in `backend/`, run outputs in `runs/run_<id>/`, and agent skills in `.t3code/skills/`.
- Treat external CLIs (`t3code`, `kelvin`) as optional: check `shutil.which(...)` before invoking them.
