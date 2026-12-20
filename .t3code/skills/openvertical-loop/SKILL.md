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
