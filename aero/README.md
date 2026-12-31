# OpenVertical Aerodynamic Solver Suite

Direct CLI and Python entry point to OpenVertical's aerodynamic solvers — **no desktop app or UI required.**

Every solver here is a thin, zero-duplication handle to the canonical implementations in `backend/agent_kit/`, native Rust/wgpu binaries in `solvers/`, isolated `uv` environments in `envs/`, and OpenVertical's managed toolbox (`~/.openvertical/toolbox`).

---

## Quickstart

Run from the repository root (`D:\Projects\openvertical`), always through `uv` (never raw `python` or `pip`):

```powershell
# 1. Check which aerodynamic solvers, GPU binaries, and uv environments are ready
$env:PYTHONPATH="."; uv run --project backend python -m aero doctor

# 2. List all solvers with regimes, verified status, and known limits
$env:PYTHONPATH="."; uv run --project backend python -m aero list

# 3. Run a solver's built-in self-check inside its exact uv environment
$env:PYTHONPATH="."; uv run --project backend python -m aero check ovrans
$env:PYTHONPATH="."; uv run --project backend python -m aero check ovflow
$env:PYTHONPATH="."; uv run --project backend python -m aero check ovaero

# 4. Run any custom script in a solver's exact environment + OpenVertical toolbox PATH
$env:PYTHONPATH="."; uv run --project backend python -m aero run ovrans aero/examples/mesh3d_ovrans.py
$env:PYTHONPATH="."; uv run --project backend python -m aero run ovflow aero/examples/airfoil.py
$env:PYTHONPATH="."; uv run --project backend python -m aero run ovaero aero/examples/wing_vlm_gci.py
```

---

## Solver Selection Matrix

Pick the cheapest solver that captures the physics of your problem, then cross-check with a higher-fidelity method:

| Solver | Regime / Use Case | Backend | `uv` Environment | Current Status & Honest Limits |
|---|---|---|---|---|
| `ovaero` | Air/tunnel state, 3D finite-wing VLM, stability derivatives, strip flutter, choking area, 3-grid ASME GCI | CPU NumPy | `backend` | **12/12 pass.** Inviscid thin-wing (`M < 0.7`, no stall/friction). |
| `ovflow` | 2D compressible Euler, laminar NS, SA-neg RANS airfoils, shocks, nozzles (2–15 MB VRAM; `ovflow_gpu` compat alias) | Native Rust/wgpu Vulkan/Metal/DX12 GPU (NVIDIA, AMD, Intel, Apple; no CPU fallback) | `backend` + `solvers/ovflow` | **Fixed** perturbation fluxes + `no_fold` 48-bit double-single `TwoSum`, exact stretched-grid `κ = 1/3` MUSCL, wake-coupled IRS; flow eqs reach `2e-6–1e-5`, SA reaches `5.3e-5` (pilot) / `1.04e-4` (97-pt Ladson), 3-grid diagnostic drag GCI `0.99%` (`CD = 0.008348`, Richardson `0.008282` vs Ladson `0.008280`). Limit: full 5-angle Ladson sweep & sub-`1e-4` SA on finest 61k grid still need ~135k steps. |
| `su2` | Legacy 2D/3D compressible & incompressible RANS, pitching, gusts, adjoint sensitivities | SU2 8.6.0 CPU (legacy reference) | `backend --with gmsh` + toolbox `SU2_CFD` | **10/10 ledger**; **15/15** Ladson low-Mach converged, **0/15** `p/p₀` flags, **5/5** lift GCI ≤ 1.5%. Limit: CPU-only; 4/5 Ladson drag GCI > 1.5% on coarse `65/97/145` family; 3/7 TMR α=0° residual misses. |
| `ovrans` + `ovmesh3d` | 3D compressible Euler / laminar / SA / SST-2003V RANS on unstructured Gmsh/SU2 tet+prism meshes (configurable `gamma`/`Pr`/`sutherland` for Earth, Mars CO₂, etc.; tested up to **4.45M cells** in 4.07 GB VRAM) | PyOpenCL GPU, any brand (no CPU fallback) | `envs/ovrans` | **Upgraded** matrix-free 3D Euler-Jacobian `lusgs_prism_lines`, bounded `corr()`, geometric skew/volume guards, optional `freeze_limiter`, native `.su2` reader + conformal slip-patch prism inflation (`ovmesh3d`). Isolated `Square` reaches `res = 6.09e-5`, `ω = 1.68e-5`, `y⁺ = 0.164`; installed `Square_DW` (4.45M cells) recovers `CA = 0.1118` (`-1.4%` vs HiSA). ONERA M6 on NASA's meshes: CD 0.0186 / 0.0175 at 135k / 1.08M cells (NASA codes 0.0190-0.0213 / 0.0172-0.0177, final 0.01695). Without FP64 (Apple M, many Intel) the state is kept as FP32 pairs with the same results; only `precision="double"` needs FP64. Limit: isolated `k` lingers near `2–4e-4` and leading-edge `p/p₀ > 1` review remains open. |
| `ovpyfr` | High-order compressible shocks, wave drag, scale-resolving LES/DNS on Gmsh meshes | PyFR GPU (OpenCL/CUDA/Metal/HIP; CPU disabled) | `--no-project --python 3.14 --with pyfr ...` | **7/7 pass** (Mach 3 wedge, Mach 2 diamond airfoil). |
| `ovair` | 3D unsteady incompressible wakes, bluff bodies, vortex shedding, gusts (55 B/cell FP16S) | Native Rust/wgpu Vulkan/Metal/DX12 GPU (no CPU fallback) | `backend --with gmsh` + `solvers/ovair` | **22/22 pass** (`LBM-03`, `LBM-06`, `LBM-10` verified `settled: true` on Vulkan GPU). Incompressible `M < 0.3` only. |
| `ovxlb` | High-resolution 3D CUDA LBM bluff-body wakes & Bouzidi curved walls (optional Modal cloud) | NVIDIA CUDA/Warp GPU | `envs/xlb` | **5/5 pass** (TGV, cube, disc). NVIDIA CUDA only; `M < 0.3`. |
| `ovfoam` | 3D body-fitted RANS/DES, ground vehicles, ducts/pipes, fans/MRF, CHT | FoamWin CUDA/AmgX GPU (`OV_REQUIRE_GPU=1`) | `backend --with gmsh` + toolbox OpenFOAM | **4/4 pass** on FoamWin GPU (`Ahmed 25°` `+1.2%`, `Ahmed 35°` `+8.6%` `settled: true`, `ΔCd > 0`, `BFS` `6.252` vs `6.260` `-0.1%`). Limit: Ahmed 25° steady `Cl` slant-bubble drift keeps `settled: false`. |
| `ovpipeline` | 16-stage setup & verification helpers (`y⁺` sizing, mesh quality audit, GCI, `Cp`/`Cf`, smooth plotting) | CPU NumPy/Matplotlib | `backend` | Helper library paired with any flow solver above. |

---

## Direct Python Recipes

Inside any script launched with `python -m aero run <solver> script.py`, `backend/agent_kit` and the repository root are already on `PYTHONPATH`, and `backend/toolbox.py` binaries (`ovflow.exe`, `ovair.exe`, `SU2_CFD.exe`, OpenFOAM) are on `PATH`.

### 1. 3D Compressible RANS on GPU (`ovmesh3d` + `ovrans`)

```python
import ovdual
import ovmesh3d
import ovrans

pts, blocks, bounds = ovmesh3d.read("fin.msh")
pts, blocks, bounds = ovmesh3d.inflate(
    pts, blocks, bounds, "fin", first=1e-5, growth=1.4, layers=10, adapt_layers=True
)
mesh = ovdual.dual(pts, blocks, bounds, walls=["fin"], monitor=["fin"])  # polyhedra; ovmesh3d.prepare keeps the original cells

case = ovrans.Case(
    mach=2.0, alpha=10.0, reynolds=165400.0, area=12.972,
    model="sst", temperature=160.083, length=1.0,
)
rep = ovrans.solve(mesh, case, "out/run_01", steps=2400, checkpoint=800, scope="isolated", family="Square")
# Resume safely from a saved checkpoint:
# rep = ovrans.solve(mesh, case, "out/run_01", steps=3600, checkpoint=800, resume=True, scope="isolated", family="Square")

ver = ovrans.verify([rep])  # strict gate: never promotes unconverged/single-grid runs
```

Let the mesh refine itself for one force (starts coarse, stops at the tolerance or at `most` cells):

```python
import ovsplit
case = ovrans.Case(mach=0.84, alpha=3.06, reynolds=14.6e6, area=1.153, model="sa", temperature=300.0, gmres=6, precision="mixed")
mesh, state, rows = ovsplit.study(pts, blocks, bounds, case, drag_direction, walls=["wing"], flat=["side"], tolerance=0.05)
```

`rows` holds force and estimated error of every mesh. Tested on one wing (ONERA M6): drag 0.0214, 0.0184, 0.0177 with 110,000, 237,000 and 484,000 cells; NASA's final value is 0.0170. The estimate was 1.7 to 2.7 times the true error there, so read it as a bound, not as a correction.

### 2. 2D Compressible Airfoil RANS on Native GPU (`ovflow`)

```python
from aero import ovflow

res = ovflow.solve_airfoil(
    airfoil="0012", mach=0.30, angle=2.06, reynolds=6e6,
    turbulent=True, viscous=True, n_side=129, n_wake=48, nj=96,
    iters=15000, cfl_max=1.3, fmg=True, out_dir="out/naca0012_gpu",
)
print(res["lift"], res["drag"], res["y_plus"], res["settled"])
```

Multi-GPU selection: set `OV_BACKEND=vulkan|dx12|metal` and `OV_DEVICE=<gpu substring>` (NVIDIA discrete GPUs are prioritized automatically; CPU software adapters are rejected).

### 3. Fast Sizing & 3-Grid ASME GCI (`ovaero`)

```python
import ovaero

air = ovaero.state(mach=2.0, total_pressure=256000.0, total_temperature=288.15, length=0.005)
gci = ovaero.gci([1523944, 302151, 182161], [0.67660, 0.68016, 0.68255], dimensions=3)
```

---

## Mandatory Verification Rules

Never claim a simulation is verified or validated from a single run or force plateau alone:

1. **Five governing equations:** Check mass, momentum, energy, and every turbulence equation (`< 1e-4` relative drop).
2. **Force stationarity & conservation:** Force drift `< 0.2%/100` iterations, net mass imbalance `< 1e-3`, zero positivity clips.
3. **Wall resolution & pressure sanity:** `max y⁺ ≤ 1.0` for wall-resolved RANS (no wall function in `ovrans`/`ovflow_gpu`), `0` cells exceeding ideal inlet stagnation pressure `p₀`.
4. **Mesh independence:** Three distinct grids (`r ≥ 1.3`) with `ovrans.verify()` or `ovaero.gci()`, target `GCI_fine ≤ 1.5%`. Withhold GCI whenever any contributing grid is unconverged.
5. **Single GPU job at a time:** On a 6 GB VRAM GPU (e.g., RTX 3060 Laptop), run GPU jobs sequentially (`ovrans`, `ovflow_gpu`, `ovair`, `ovxlb`, `ovpyfr`).

---

## Key References & Domain Skills

- **Latest Aerodynamic Suite & `Aero_Grid_Fins` Report:** [runs/run_aero_gridfin_suite/REPORT.md](../runs/run_aero_gridfin_suite/REPORT.md)
- **Subsonic Airfoil Verification & Uncertainty Budget:** [benchmarks/AIRFOIL_FOLLOWUP.md](../benchmarks/AIRFOIL_FOLLOWUP.md) · [benchmarks/VALIDATION_REPORT.md](../benchmarks/VALIDATION_REPORT.md)
- **Aerodynamic Workflow Skills:** [aero-study](../backend/agent_kit/skills/aero-study/SKILL.md) · [aero-fast](../backend/agent_kit/skills/aero-fast/SKILL.md) · [aero-moving](../backend/agent_kit/skills/aero-moving/SKILL.md) · [aero-eddies](../backend/agent_kit/skills/aero-eddies/SKILL.md) · [aero-rotor](../backend/agent_kit/skills/aero-rotor/SKILL.md) · [aero-ground](../backend/agent_kit/skills/aero-ground/SKILL.md) · [aero-particles](../backend/agent_kit/skills/aero-particles/SKILL.md)
- **Canonical Solver Sources:** `backend/agent_kit/ov*.py` and `solvers/{ovflow,ovair}/`
- **Runnable Examples:** [aero/examples/](examples/)
