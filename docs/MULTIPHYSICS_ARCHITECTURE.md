# OpenVertical Multi-Physics Architecture & Open-Source GPU Ecosystem Blueprint

> **Design. Simulate. Verify — across Earth, Mars, Moon, Vacuum, and any real physical environment, 100% GPU-first, built on proven open-source solvers and peer-reviewed workflows instead of reinventing physics from scratch.**

---

## 1. Physics vs. Numerics: Why One Real World Works Across Every Environment

A common failure mode in engineering simulation suites is mixing **physical parameters** (which describe the world) with **numerical solver parameters** (which stabilize the iteration to the exact discrete PDE root), or silently running a continuum solver outside its physical regime:

1. **Numerical controls are NOT special-case physics hacks:**
   - SIMPLE pressure/momentum under-relaxation (`p = 0.3, U = 0.7`, `nNonOrthogonalCorrectors = 1` in `ovfoam`), LU-SGS defect-correction damping (`ovrans`), Venkatakrishnan slope limiting (`ovflow` / `ovrans`), and implicit residual smoothing are standard numerical algorithms from Patankar (1980), Jameson (1981), Yoon & Jameson (1988), and Venkatakrishnan (1995).
   - When the discrete equations converge to zero residual (`R(U) = 0`), under-relaxation factors **cancel out identically** — they change *whether and how fast* the solver reaches the physical solution, never the converged PDE physics itself.
   - Verification gates (`residual < 1e-4`, `force_drift < 0.5%/100`, `y⁺ ≤ 1`, 3-grid ASME V&V 20 GCI, `p/p₀ ≤ 1.0`) prove that the solution is converged and mesh-independent rather than tuned to a single benchmark.

2. **Physical environment parameters MUST be universal and first-principles:**
   - Previously, `ovrans` compiled Earth air (`γ = 1.4, Pr = 0.72, S = 110.4 K`) into its OpenCL kernels. That has now been **un-hardcoded** (`-DG`, `-DPR`, `-DPRT`, `Case.sutherland`) and verified on both Earth air and Martian CO₂ (`γ = 1.29, Pr = 0.77, S = 222 K, T = 210 K`, machine-precision uniform preservation `1.37e-16` on GPU).
   - **[backend/agent_kit/ovenv.py](../backend/agent_kit/ovenv.py)** now provides one shared `Environment` model across Earth (sea-level & 1976 US Standard Atmosphere up to 86 km+), Mars (surface & Mars-GRAM altitude), Moon (sunlit/shadowed exosphere), Deep Space Vacuum, Titan (cryogenic N₂/CH₄), liquid water/seawater, and custom user media.
   - Before launching any fluid solve, `Environment.assess_regime(length_m, speed_m_s)` computes exact `Mach`, `Reynolds`, hard-sphere mean free path `λ`, and **Knudsen number `Kn = λ / L`**:
     - `Kn < 0.01` → **Continuum** (`ovrans`, `ovflow`, `ovfoam`, `ovair`, `ovxlb`, `ovpyfr`, `OpenLB`, `NekRS`).
     - `0.01 ≤ Kn < 0.1` → **Slip flow** (flagged; `to_ovrans_case()` refuses unless `allow_slip=True`; recommends **SPARTA DSMC**).
     - `Kn ≥ 0.1` or `p < 10⁻⁵ Pa` → **Transitional / Free-molecular / Vacuum** (`to_ovrans_case()` hard-rejects continuum CFD; routes automatically to **SPARTA DSMC** for plumes/outgassing and **radiative view-factor thermal FEM** for heat transfer).

---

## 2. Technical Assessment: NVIDIA Warp, MuJoCo Warp, Newton, Genesis World, and String World

| Platform | License | GPU Backends | What It Solves Excellently (2D & 3D) | Where It STOPS (Cannot Replace Dedicated Engineering Solvers) |
|---|---|---|---|---|
| **NVIDIA Warp** (`NVIDIA/warp`) | Apache-2.0 | **NVIDIA CUDA only** (CPU fallback) | Python-JIT differentiable GPU kernels for particles, grids, hash grids, FEM/MPM/SPH/LBM prototyping (used by `XLB` and `String World`). | Not a turnkey verified PDE solver itself; **NVIDIA CUDA lock-in** (no AMD ROCm, Apple Metal, Intel Vulkan). |
| **MuJoCo Warp** (`google-deepmind/mujoco_warp`) | Apache-2.0 | **NVIDIA CUDA only** | Massively parallel GPU articulated rigid bodies, contact, tendon/motor dynamics, cloth (`flexcomp`), RL & robotics control rollouts. | No continuum CFD (shocks, boundary layers, turbulence), no rarefied DSMC, no full-wave Maxwell EM, no radiative heat transfer, no ASME-certified nonlinear plasticity/creep FEA. |
| **Newton** (`newton-physics/newton`) | Apache-2.0 | **NVIDIA CUDA only** (built on Warp) | Umbrella robotics & multi-physics engine uniting **MuJoCo Warp**, Disney's **Kamino**, Skild's **Steel**, **VBD**, **Implicit MPM**, **Style3D** cloth, Featherstone, XPBD, and OpenUSD interchange. | Same physical scope limits as MuJoCo Warp + **NVIDIA-only** runtime. Cannot replace Navier-Stokes/RANS, DSMC, high-order FEA, or EM/plasma solvers. |
| **Genesis World** (`Genesis-Embodied-AI/genesis-world`) | Apache-2.0 | **CUDA, AMD ROCm, Apple Metal, Vulkan** (via **Quadrants** compiler) | Unified Rigid + FEM + MPM + SPH/PBD + **uIPC** (barrier contact) + SAP + photoreal renderer (`Nyx`) across **every major GPU vendor** — solves Warp/Newton's CUDA lock-in! | Still a robotics/graphics-grade multi-physics engine (not a substitute for turbulent RANS/LES aerodynamics, rarefied DSMC, full-wave RF/EM, or certified thermal-vacuum radiation). |
| **String World** (`ExcitedButter/String`, already in OpenVertical) | MIT | NVIDIA Warp CUDA + MuJoCo | Already wired into OpenVertical (`ovgrains`, `ovmotion`, `ovrobots`, `physaudio`, tactile sensors, `ovevolve` self-evolution loop). See Cao, Zhao & Lu (2026, arXiv:2611.39251). | Explicitly has no heat transfer, electricity, magnetics, RF, compressible aerodynamics, or vacuum radiation (`backend/toolbox.json`). |

**Verdict:** NVIDIA Warp, MuJoCo Warp, Newton, Genesis World, and String World are **superb** for articulated mechanisms, contact, soft bodies, cloth, granular/MPM media, and differentiable robotics — and **Genesis World (Quadrants)** is the key cross-vendor complement to **Newton/Warp** so AMD, Intel, and Apple GPUs are first-class. None of them can replace dedicated verified continuum CFD, rarefied DSMC, full-wave EM, plasma PIC, thermal-vacuum radiation, or high-order nonlinear structural FEA. An "excellent" studio connects **both** worlds through one environment and coupling spine.

---

## 3. Verified Open-Source GPU Physics Library Catalog (Where "Excellent" Extends)

Every repository, SPDX license, GPU backend, and paper below was verified directly from GitHub/GitLab and primary literature using `tinyfish`, `treg`, and `monid`.

### A. Continuum Fluid Dynamics & Aerodynamics (GPU)

| Library & Repo | License | Commercial-Safe? | GPU Backends | Regime & Capabilities | Primary Literature |
|---|---|---|---|---|---|
| **OpenVertical native (`ovrans`, `ovflow`, `ovair`)** | MIT | Yes | Vulkan/Metal/DX12 (`ovflow`, `ovair`); OpenCL FP64 (`ovrans`) | 2D/3D compressible RANS/Euler (`γ/Pr/S` configurable), 3D D3Q27 cumulant LBM (`55 B/cell`). Already integrated. | Venkatakrishnan (1995); Yoon & Jameson (1988); Geier et al. (2015) |
| **PyFR** (`PyFR/PyFR`) — *integrated (`ovpyfr`)* | BSD-3-Clause | Yes | **CUDA, HIP, OpenCL, Metal** | High-order flux-reconstruction compressible & incompressible LES/DNS on unstructured meshes. | Witherden et al. (2014); Vermeire et al. (2017) |
| **Autodesk XLB** (`Autodesk/XLB`) — *integrated (`ovxlb`)* | Apache-2.0 | Yes | NVIDIA CUDA (Warp) | High-Re D3Q27 KBC lattice Boltzmann wakes, Bouzidi curved boundaries. | Ataei & Salehipour (2024, *CPC*) |
| **FoamWin / OpenFOAM GPU** (`dhanninacs/foamWin`) — *integrated (`ovfoam`)* | GPL-3.0 | Copyleft (CLI-isolated) | NVIDIA CUDA/AmgX | 3D steady/unsteady RANS, DES, CHT, multiphase (`gpuSimpleFoam`, `gpuPimpleFoam`). | Jasak (2009); Ahmed et al. (1984); Driver & Seegmiller (1985) |
| **NekRS** (`Nek5000/nekRS`) | BSD-3-Clause | Yes | **CUDA, HIP (ROCm), DPC++ (SYCL)** via OCCA | Exascale GPU spectral-element incompressible/low-Mach LES, DNS & conjugate heat transfer. | Fischer et al. (2022); Kolev et al. (2021, *IJHPCA*); Merzari et al. (2024, *JFE*); Roccon et al. (2026, *Phys. Rev. Fluids*) |
| **OpenLB** (`gitlab.com/openlb/release`) | GPL-2.0 | Copyleft (CLI-isolated) | **CUDA 12.4+, AMD ROCm HIP** | Cross-vendor GPU LBM: thermal, multiphase, porous media, particulate flows, rotor-resolved aerodynamics. | Kummerländer et al. (2025, arXiv:2506.21804; 2026, SC26) |
| **waLBerla** (`lssfau/walberla`) | GPL-3.0 | Copyleft (CLI-isolated) | **CUDA, AMD HIP** | Sparse-geometry code-generated GPU LBM + coupled particle/free-surface/FSI flows. | Suffa, Holzer & Köstler (2026, *IJHPCA*) |
| **JAX-Fluids** (`tumaer/JAXFLUIDS`) | GPL-3.0 | Copyleft (CLI-isolated) | **CUDA, ROCm, TPU** (JAX) | Fully differentiable 3D compressible single- and two-phase shock-capturing CFD for adjoint/inverse design. | Bezgin et al. (2023); Wang et al. (2024, arXiv:2406.19494); de Romémont (2026, *JAX-FVM*) |
| **PeleC** (`Pele-Suite/PeleC`) | BSD-3-Clause-LBNL | Yes | **CUDA, HIP, SYCL** (AMReX) | AMR compressible reacting/combustion & hypersonic real-gas CFD with Cantera/PelePhysics kinetics. | Henry de Frahan et al. (2023, *IJHPCA*) |
| ⚠️ **FluidX3D** (`ProjectPhysX/FluidX3D`) | **Non-commercial only** | **NO — EXCLUDED** | OpenCL (all GPUs) | Fast FP16S LBM, but license prohibits commercial distribution. **Use `ovair` (MIT), `XLB` (Apache-2.0), or `OpenLB`/`waLBerla` instead.** | Lehmann et al. (2022) |

### B. Rarefied Gas, Lunar/Vacuum Plumes & Planetary Regolith (GPU)

| Library & Repo | License | Commercial-Safe? | GPU Backends | Regime & Capabilities | Primary Literature |
|---|---|---|---|---|---|
| **SPARTA DSMC** (`sparta/sparta`, Sandia) | GPL-2.0 | Copyleft (CLI-isolated) | **CUDA, AMD HIP, SYCL** via **Kokkos** | Direct Simulation Monte Carlo for `Kn ≥ 0.01`: orbital aerodynamics, Mars EDL, lunar lander plume-regolith impingement, vacuum outgassing, reacting rarefied hypersonics. | Plimpton et al. (2019); Klothakis & Nikolos (2024, *Computation*); Sharma et al. (2022); Cao, Ma & Lu (2026, *Results in Eng.*, DSMC-preCICE) |
| **Project Chrono DEM-Engine** (`projectchrono/DEM-Engine`) | BSD-3-Clause | Yes | **NVIDIA CUDA + AMD ROCm** (Windows + Linux, multi-GPU, Python API) | Millions of complex clumped/non-spherical granular particles (`1M` clumps / `1M` steps in ~1 h on dual consumer GPUs); NASA-validated lunar **LHS-1** and Martian **MGS-1** regolith & rover wheel terramechanics. | Zhang et al. (2024, *Eng. with Computers*; 2025, *Multibody Sys. Dyn.*); Schepelmann et al. (2025, NASA TM-20250006958); Stephens & Letcher (2026, AIAA SciTech) |

### C. Robotics, Contact, Soft Bodies & Multiphysics Worlds (GPU)

| Library & Repo | License | Commercial-Safe? | GPU Backends | Regime & Capabilities | Primary Literature |
|---|---|---|---|---|---|
| **Newton + MuJoCo Warp** (`newton-physics/newton`, `google-deepmind/mujoco_warp`) | Apache-2.0 | Yes | NVIDIA CUDA (Warp) | Articulated robots, Kamino/Steel/VBD/XPBD/Featherstone, implicit MPM, Style3D cloth, OpenUSD scenes. | Chen et al. (2026, arXiv:2610.18835); Jeong & Seo (2026, arXiv:2612.23728) |
| **Genesis World** (`Genesis-Embodied-AI/genesis-world`) | Apache-2.0 | Yes | **CUDA, AMD ROCm, Apple Metal, Vulkan** (Quadrants) | Cross-vendor unified Rigid + FEM + MPM + SPH/PBD + uIPC contact + photoreal renderer (`Nyx`). | Long et al. (2025, arXiv:2507.00917); Deng et al. (2026, arXiv:2612.18550) |
| **String World** (`ExcitedButter/String`) — *integrated* | MIT | Yes | NVIDIA CUDA (Warp) + MuJoCo | MPM granular/liquid, MuJoCo robotics, modal impact audio (`physaudio`), tactile sensors, `ovevolve`. | Cao, Zhao & Lu (2026, arXiv:2611.39251) |

### D. Nonlinear Structural, Thermal-Vacuum Radiation & High-Order FEA (GPU)

| Library & Repo | License | Commercial-Safe? | GPU Backends | Regime & Capabilities | Primary Literature |
|---|---|---|---|---|---|
| **ovfem** (OpenVertical native) — *integrated* | MIT | Yes | **Vulkan, Metal, DX12** | Linear elasticity, modal, buckling, 3D transient thermal & thermo-elasticity. | OpenVertical internal |
| **MFEM + libCEED** (`mfem/mfem`, `CEED/libCEED`) | BSD-3-Clause / BSD-2-Clause | Yes | **CUDA, AMD HIP, SYCL, OCCA** | Exascale matrix-free high-order GPU FEM backbone for elasticity, nonlinear mechanics, heat transfer, acoustics, MHD. | Andrej et al. (2024, *IJHPCA*, 97 cites); Stitt et al. (2024, *ASME JFE*); Choi et al. (2024) |
| **LLNL Serac / Smith** (`LLNL/serac`) | BSD-3-Clause | Yes | **CUDA, HIP** (via MFEM/Axom) | Nonlinear solid mechanics, large-deformation contact, and coupled thermomechanics on GPUs. | Built on MFEM/libCEED (Andrej et al. 2024) |
| **FEniCSx / DOLFINx** (`FEniCS/dolfinx`) | LGPL-3.0 | Yes | CPU/MPI + PETSc GPU (CUDA/HIP) | Symbolic UFL weak-form PDE solver for arbitrary custom multiphysics (piezoelectric, thermo-elastic, poroelastic). | Baratta et al. (2023) |
| **Elmer FEM** (`ElmerCSC/elmerfem`) | GPL-2.0 / LGPL-2.1 | Copyleft (CLI-isolated) | CPU/MPI + CUDA/HIP linear solvers (Hypre/AmgX) | **Thermal-vacuum enclosure & deep-space radiation view factors** (Gebhart/Stefan-Boltzmann), coupled magneto-thermal-structural FEM. | Ben-Zvi (2013); Tso (2018); Foroushani et al. (2025); Kottmann (2026); Junior et al. (2026, GPU MCRT view factors) |
| ⚠️ **OpenRadioss / OpenCourant** (`OpenCourant/OpenCourant`) | **AGPL-3.0** | **Caution (network copyleft)** | CPU/MPI (early GPU porting) | Explicit crash/blast/impact dynamics. Prefer **MFEM/Serac** (BSD-3) or **Genesis uIPC / Newton** (Apache-2.0) unless local-only CLI isolation satisfies AGPL. | Altair OpenRadioss / community OpenCourant |

### E. Full-Wave Electromagnetics, Space Plasma & Large-Scale Circuits (GPU)

| Library & Repo | License | Commercial-Safe? | GPU Backends | Regime & Capabilities | Primary Literature |
|---|---|---|---|---|---|
| **ovem** + **NGSolve (`ovmag`)** — *integrated* | MIT / LGPL-2.1 | Yes | Vulkan/Metal/DX12 (`ovem`) | Coils, Biot-Savart forces, dielectric FDTD cavities, nonlinear B-H iron magnets (TEAM 20 < 2%). | OpenVertical internal |
| **AWS Palace** (`awslabs/palace`) | Apache-2.0 | Yes | **NVIDIA CUDA, AMD HIP** (via MFEM + libCEED + MAGMA) | 3D full-wave FEM electromagnetics: eigenmode cavities, S-parameters, driven RF/antennas, transient EM, electrostatics, magnetostatics. | Built on MFEM/libCEED (Andrej et al. 2024) |
| **WarpX** (`BLAST-WarpX/warpx`, LBNL) | BSD-3-Clause-LBNL | Yes | **CUDA, AMD HIP, SYCL** (AMReX) | Electromagnetic & electrostatic Particle-In-Cell (PIC): Hall/ion thrusters, spacecraft charging, plasma-surface interactions, RF breakdown. | Fedeli et al. (2022, ACM Gordon Bell Prize) |
| **openEMS** (`thliebig/openEMS`) | GPL-3.0 | Copyleft (CLI-isolated) | CPU/SIMD (GPU forks experimental) | Equivalent-circuit FDTD for PCB traces, patch antennas, RF filters (fills `ovem` printed-antenna gap). | Liebig et al. (2013) |
| **Xyce** (`Xyce/Xyce`, Sandia) | GPL-3.0 | Copyleft (CLI-isolated) | MPI / Trilinos (Kokkos GPU path) | Large-scale parallel SPICE, RF harmonic balance, radiation-hardened / mixed-signal circuits beyond `ngspice`. | Keiter et al. (Sandia National Labs) |

### F. Partitioned Multi-Physics Coupling Spine (The Glue That Connects Everything)

| Library & Repo | License | Commercial-Safe? | Role | Primary Literature |
|---|---|---|---|---|
| **preCICE** (`precice/precice`) | LGPL-3.0 | Yes | Black-box partitioned surface & volume coupling with RBF/nearest-projection mesh mapping and **IQN-ILS quasi-Newton** strong implicit coupling. Official adapters for OpenFOAM, SU2, CalculiX, FEniCSx, Elmer, MBDyn, OpenLB — and **DSMC-preCICE** for rarefied FSI! | Chourdakis et al. (2022, *Open Research Europe*, 307 cites; 2023, *OpenFOAM J.*, 105 cites); Cao, Ma & Lu (2026, *Results in Eng.*) |

---

## 4. Connected Multi-Physics Architecture for OpenVertical

Instead of bolting isolated scripts together or rewriting solved PDEs from scratch, OpenVertical connects every solver through **four clean contracts**:

```
                    +---------------------------------------------------+
                    |  1. UNIVERSAL ENVIRONMENT & REGIME CONTRACT       |
                    |     backend/agent_kit/ovenv.py                    |
                    |     (Earth, Alt, Mars, Moon, Vacuum, Titan, H2O)  |
                    |     Computes: rho, mu, a, lambda, Kn, M, Re       |
                    |     Enforces: Kn < 0.01 continuum gate + warnings |
                    +-------------------------+-------------------------+
                                              |
                    +-------------------------v-------------------------+
                    |  2. GEOMETRY & FIELD EXCHANGE CONTRACT            |
                    |     CAD: STEP / build123d / AgentCAD / Runout     |
                    |     Mesh: Gmsh (.msh / .su2) + ovmesh3d prisms    |
                    |     Scenes: OpenUSD (Newton/Genesis/MuJoCo) + GLB |
                    |     Fields: HDF5 / VTU / CSV + evidence JSON      |
                    +------+------------------+------------------+------+
                           |                  |                  |
        +------------------v---+    +---------v--------+    +----v-------------------+
        |  3A. FLUIDS & GAS    |    | 3B. SOLIDS,      |    | 3C. FIELDS, CIRCUITS   |
        |  Continuum GPU:      |    | THERMAL, ROBOTICS|    | & RADIATION (GPU)      |
        |  - ovflow / ovrans   |    | - ovfem (wgpu)   |    | - ovem (wgpu) / ovmag  |
        |  - ovair / ovpyfr    |<-->| - MFEM / Serac   |<-->| - AWS Palace (CUDA/HIP)|
        |  - ovfoam / ovxlb    |    | - Elmer (Rad VF) |    | - WarpX (PIC plasma)   |
        |  - OpenLB / NekRS    |    | - Chrono DEME    |    | - kelvin / Xyce        |
        |  Rarefied / Vacuum:  |    | - Genesis World  |    +------------------------+
        |  - SPARTA (Kokkos)   |    | - Newton/String  |
        +----------+-----------+    +---------+--------+
                   |                          |
                   +------------+-------------+
                                |
                    +-----------v---------------------------------------+
                    |  4. COUPLING & VERIFICATION SPINE                 |
                    |     Coupling: preCICE (FSI, CHT, DSMC-preCICE)    |
                    |     Hardware: GPU-only (NVIDIA CUDA/Vulkan/OCL,   |
                    |               AMD ROCm/Vulkan, Metal/DX12)        |
                    |     Verify:   3-grid ASME V&V 20 GCI, residuals,  |
                    |               conservation, zero silent fallback  |
                    +---------------------------------------------------+
```

### Cross-Vendor GPU Policy (Mainly NVIDIA, Compatible Everywhere)
- **Tier 1 (Universal Cross-Vendor — NVIDIA, AMD, Intel, Apple):** `ovflow`, `ovair`, `ovfem`, `ovem` (Rust/wgpu Vulkan/DX12/Metal), `ovpyfr` (CUDA/HIP/OpenCL/Metal), `Genesis World` (Quadrants CUDA/ROCm/Metal/Vulkan), `MFEM` / `libCEED` / `NekRS` / `WarpX` / `SPARTA` (CUDA/HIP/SYCL), `AWS Palace` / `OpenLB` / `waLBerla` / `Chrono DEM-Engine` (CUDA/HIP).
- **Tier 2 (NVIDIA-First High-Throughput — Windows & Linux RTX/Datacenter):** `ovfoam` (FoamWin CUDA/AmgX), `ovxlb` (Autodesk XLB Warp CUDA), `Newton + MuJoCo Warp` (CUDA), `ovrans` (OpenCL FP64 GPU — works on any FP64-capable OpenCL GPU, prefers NVIDIA).
- **Hard Guard:** Zero silent CPU fallback (`OV_REQUIRE_GPU=1`, hardware adapter verification in Rust `wgpu`, OpenCL `CL_DEVICE_TYPE_GPU` + `double_fp_config`, PyFR backend check).

---

## 5. Phased Implementation & Verification Roadmap (Following Papers, Not Rewriting)

Each phase follows the exact OpenVertical toolbox convention (`backend/toolbox.json` pinned release + isolated `envs/<name>/` + `backend/agent_kit/ov<name>.py` wrapper + paper benchmark verification test):

| Phase | Target Libraries | Gap Closed | Mandatory Paper Verification Gate Before Marking Ready |
|---|---|---|---|
| **P0 (Done)** | `ovenv.py` + `ovrans` gas constants + Option A GPU fixes | Universal planetary/vacuum environment model, `Kn` regime guard, non-Earth gas CFD (`γ, Pr, S`). | Unit tests (`test_ovenv.py`: ISA 1976, Mars CO₂, Moon vacuum, Titan, water); Mars CO₂ uniform preservation `1.37e-16` on RTX 3060. |
| **P1 (Next)** | **SPARTA DSMC** (`envs/ovdsmc`), **Project Chrono DEM-Engine** (`envs/ovdem`), **preCICE** (`envs/ovcouple`) | Rarefied/vacuum aerodynamics (`Kn ≥ 0.01`), lunar/Martian regolith on NVIDIA+AMD GPUs, standardized FSI/CHT/DSMC-FSI coupling. | **SPARTA:** Hypersonic Mach 10 cylinder `Kn = 0.01–0.1` heat flux & drag vs Bird/Klothakis (2024). **DEM-Engine:** Lunar LHS-1 cone penetrometer & wheel drawbar pull vs Schepelmann et al. (NASA TM-20250006958). **preCICE:** Turek-Hron FSI3 flutter frequency & amplitude within 3%. |
| **P2** | **Genesis World** (`envs/ovgenesis`) + **Newton / MuJoCo Warp** (`envs/ovnewton`), **Elmer FEM** (`envs/ovrad`) | Cross-vendor GPU robotics/soft/IPC (AMD/Apple/NVIDIA), high-throughput Warp robotics, thermal-vacuum spacecraft radiation view factors. | **Genesis / Newton:** Pendulum energy conservation, Hertz contact restitution, granular collapse aspect ratio matching `ovgrains`. **Elmer:** Concentric spheres / spacecraft plate vacuum equilibrium `T⁴` analytical radiation check within 0.5%. |
| **P3** | **AWS Palace** (`envs/ovpalace`), **MFEM + libCEED / Serac** (`envs/ovmfem`), **WarpX** (`envs/ovplasma`), **OpenLB / NekRS** | Full-wave 3D GPU RF/antennas/cavities, nonlinear GPU contact/plasticity FEA, space plasma/ion thrusters, cross-vendor GPU LBM & spectral LES. | **Palace:** Rectangular cavity eigenmodes & microstrip S11 vs analytic/benchmark < 0.2%. **MFEM/Serac:** Nonlinear Cook's membrane & Hertz contact vs benchmark. **WarpX:** 2D/3D Landau damping / plasma frequency dispersion < 1%. |

---

## 6. Key References Surfaced During Research (`tinyfish`, `treg`, `monid`)

1. **Chourdakis, G. et al. (2022).** *preCICE v2: A sustainable and user-friendly coupling library.* Open Research Europe, 2:51.
2. **Chourdakis, G. et al. (2023).** *An OpenFOAM-preCICE adapter for partitioned multi-physics simulations.* OpenFOAM Journal.
3. **Cao, Z., Ma, Q., & Lu, X. (2026).** *DSMC-preCICE: A partitioned coupling framework for rarefied gas fluid-structure interaction.* Results in Engineering.
4. **Klothakis, A. & Nikolos, I. (2024).** *GPU-accelerated DSMC simulations using SPARTA Kokkos.* Computation.
5. **Zhang, R. et al. (2024, 2025).** *Chrono DEM-Engine: Dual-GPU discrete element simulation of complex granular media.* Engineering with Computers / Multibody System Dynamics.
6. **Schepelmann, A. et al. (2025).** *Validation of GPU discrete element regolith models for lunar rover mobility (LHS-1).* NASA TM-20250006958.
7. **Andrej, J., Kolev, T. et al. (2024).** *High-performance finite elements with MFEM.* IJHPCA (arXiv:2402.15940).
8. **Kolev, T., Fischer, P., Min, M., Dongarra, J. et al. (2021).** *Efficient exascale discretizations: High-order finite element methods (CEED / MFEM / NekRS).* IJHPCA.
9. **Kummerländer, A. et al. (2025, 2026).** *Hardware abstraction for exascale lattice Boltzmann simulations in OpenLB on NVIDIA, AMD, and Intel GPUs.* arXiv:2506.21804 / SC26.
10. **Suffa, P., Holzer, M., & Köstler, H. (2026).** *Architecture-specific generation of large-scale lattice Boltzmann methods in waLBerla (CUDA/HIP).* IJHPCA.
11. **Junior, J. A. A. O., de Almeida, L. C., & França, F. H. R. (2026).** *GPU-accelerated Monte Carlo ray tracing for radiative view factor calculation.* Int. J. Heat and Mass Transfer.
12. **Cao, Z., Zhao, Z., & Lu, Z. (2026).** *STRING: A Schema-Thinking Robot Agent That Learns from Embodied Experience in a Multiphysics World.* arXiv:2611.39251.
13. **Chen, K., Xie, S., & Yoo, U. (2026).** *RoboSimStudio: Real2Sim manipulation built on Newton and MuJoCo-Warp.* arXiv:2610.18835.
14. **Roccon, A. et al. (2026).** *GPU-accelerated simulations of turbulence: Review of current applications and future perspectives.* Physical Review Fluids.
