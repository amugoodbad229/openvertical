# OpenVertical Aerodynamic Suite — Agent Instructions

Use this folder when operating OpenVertical's aerodynamic solvers directly (without the desktop app UI). Read [README.md](README.md) for the full solver selection matrix, verified status, and API recipes.

## Ground Rules

1. **Always run through `uv` and `python -m aero`:** Never use raw `python`, `pip`, or hand-built virtualenvs.
   - Health check: `$env:PYTHONPATH="."; uv run --project backend python -m aero doctor`
   - Run any script in the exact right solver env + toolbox PATH:
     `$env:PYTHONPATH="."; uv run --project backend python -m aero run <solver> <script.py> [args...]`
   - Built-in self-check: `$env:PYTHONPATH="."; uv run --project backend python -m aero check <solver>`
2. **One GPU job at a time (GPU-only, zero CPU fallback):** `ovrans`, `ovflow`, `ovair`, `ovxlb`, `ovpyfr`, and `ovfoam` run strictly on physical GPUs (`OV_BACKEND=vulkan|dx12|metal`, `OV_DEVICE=<substring>`). Never launch concurrent GPU simulations on a shared 6 GB VRAM card.
3. **Never relax verification thresholds or hide failures:**
   - Report all five governing-equation residuals, force drift, mass imbalance, `max y⁺`, `max p/p₀`, and `cells_above_p0`.
   - Use `ovrans.verify(...)` for 3D `ovrans` studies and `ovpipeline.gci_three_grid(...)` / `ovaero.gci(...)` for 3-grid checks; withhold GCI if any grid is unsettled.
   - Never claim experimental validation from a single condition or an isolated geometry.
4. **Do not break OpenVertical:**
   - In the direct `aero` suite, use native `ovflow` (legacy `ovflow_gpu` stays as an alias; CPU SU2 is exposed separately as `su2`).
   - Do **not** modify `backend/agent_kit/ovflow.py` or `backend/agent_kit/ovflow_gpu.py` (their SHA-256 hashes are pinned by `backend/airfoil_followup.py` replay checks).
   - Keep `vendor/` untouched.
   - Save new simulation outputs under `runs/run_<name>/`, not inside `aero/` or `backend/`.
5. **Rebuilding native Rust GPU binaries (only if editing `solvers/ovflow/` or `solvers/ovair/`):**
   - On Windows, build with MSVC: `cargo +stable-x86_64-pc-windows-msvc build --release`.
