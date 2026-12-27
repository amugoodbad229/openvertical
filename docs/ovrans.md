# OVRANS 3D GPU solver

Experimental local backend for compressible external flow. The solver uses an FP64 OpenCL GPU. CPU work includes mesh construction, wall distances, report reductions, checkpoint I/O and orchestration. There is no cloud or CPU fallback for the flow kernels.

## Run locally

Use PowerShell from the OpenVertical root. The first command prepares the separate locked environment. The ramp benchmark requires a fresh output folder.

```powershell
uv sync --project envs/ovrans --frozen
uv run --project envs/ovrans --frozen python backend/agent_kit/ovrans.py
uv run --project envs/ovrans --frozen python -m pytest -q envs/ovrans/test_ovrans.py
uv run --project envs/ovrans --frozen python scripts/ovrans_ramp.py runs/run_ramp_new
uv run --project envs/ovrans --frozen python scripts/ovrans_ramp.py runs/run_ramp_extended --extended
uv run --project envs/ovrans --frozen python scripts/ovrans_shear.py
```

The grid-fin driver consumes the Aero_Grid_Fins mesh builder's local outputs. It checks the Mach 2, 10° conditions and uses a 5 mm chord, 324.3 mm² reference area and the archived tunnel state. Mesh coordinates are in chords. Keep both input archives and the CAD sources. Use a fresh output directory for a new experiment.

```powershell
$grid = 'D:/Researches/Aero_Grid_Fins'
$builder = "$grid/scripts/verify/openvertical"
uv run --project $builder --frozen python "$builder/check_gpu.py" --fins Square SER1 SER2 RTH RTV
$archive = "$grid/.relay/ovcheck"
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --models sst --fins Square SER1 SER2 RTH RTV --steps 600 --out runs/run_fins_new
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --models sst --fins Square SER1 SER2 RTH RTV --steps 1600 --resume --out runs/run_fins_new
uv run --project envs/ovrans --frozen python scripts/ovrans_report.py runs/run_fins_new
```

Use `--models sa` for Spalart–Allmaras or `--models laminar euler` for viscous laminar and inviscid checks. The driver uses three wedge layers, growth 1.2 and first thickness 0.00002 chord. The RTH mesher removes nearly collinear vertices only where mitering reverses a segment. The RTV root outline uses 0.001 mm simplification. These are optional CAD repairs for the GPU trials. All other users of the CAD builder retain its original default. The archive's facet volume and number of passages are checked. Compare the local shape separately before interpreting differences between designs.

## Adaptive layer checks

Use `--mesh-only` to check a candidate before solving. With `--adapt-layers`, the mesher holds the wall vertices, first nominal height and number of layers fixed. It reduces the growth near threatened core tetrahedra and bounds the variation in nominal outer step height between adjacent columns. When a cell still fails, the mesher projects free interior vertices along the signed-volume gradient. All boundary vertices are pinned during this projection. The input geometry stays unchanged.

```powershell
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --mesh-only --layers 15 --adapt-layers --fins Square RTH RTV SER1 SER2 --out runs/run_layer_trial
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --layers 15 --adapt-layers --models sst --fins Square --steps 1600 --out runs/run_layer_trial
uv run --project envs/ovrans --frozen python scripts/ovrans_profiles.py $archive runs/run_layer_trial/Square/sst_prism15_adaptive --layers 15 --adapt-layers
```

Each design gets a mesh JSON with the number of adjusted vertices, maximum interior shift, nominal depth range and worst volume ratio. Distances are in chords. Multiply by 5,000 for micrometres on this geometry. The actual normal spacing at a corner depends on the extrusion direction. The mesher rejects a core tetrahedron at or below 10% of its original signed volume and any nonpositive wedge Jacobian, including folds within a layer. These local tests cannot rule out all nonlocal intersections. Examine the worst transitions, wall profiles and gap clearance separately. The adaptive route is opt-in and uses separate output paths.

The profile command rebuilds the specified mesh and checks its signature, solver configuration and checkpoint history before writing `wall_profile.json`. It follows each monitored triangle through the opposite faces of the prisms into the adjacent tetrahedron. At each station it projects velocity onto the original wall plane and records wall-area-weighted statistics. Starting with zero velocity at the wall, the script sums the magnitudes of consecutive tangential velocity changes. It reports the area where the final step into the core accounts for more than half the sum. Lateral offsets between cell centres can also contribute to the jump. This diagnostic cannot establish the physical boundary-layer edge or independently qualify a wall model.

## Model and limits

* Cell-centred finite volumes on linear tetrahedra, wedges, hexahedra or pyramids. Use named boundary patches with `ovmesh3d.read`, optionally `ovmesh3d.inflate` on an external closed triangular wall in a tetrahedral core, then `ovmesh3d.prepare`. Inflation checks local cell orientation and collapse. Distant surfaces can still intersect.
* Compressible ideal gas with gamma 1.4 and Sutherland viscosity. Adiabatic no-slip viscous walls, slip Euler walls, symmetry and a freestream exterior flux. Pressure forces include a normal-velocity penalty. CA and CN follow body x and z, with reference dynamic pressure and area.
* The default `order=2` uses MUSCL for density, velocity and pressure with inverse-distance weighted least squares, a Green–Gauss fallback and a Venkatakrishnan limiter. Density and pressure share the tighter slope bound, which also caps each velocity limiter. A pressure-jump sensor blends HLLC with local Lax–Friedrichs dissipation on the normal Euler subsystem. The added flux carries tangential momentum, its kinetic energy and turbulence with the same signed mass flux. HLLC retains a separate full-state fallback for inadmissible star states. The achieved order and effect on loads remain unverified. Use `order=1` for a first-order comparison.
* The experimental SA-noft2 and SST closures use first-order advective reconstruction, Green–Gauss viscous and source gradients, approximate nearest-triangle wall distance, two-point turbulence diffusion and bounded source updates. The momentum closure uses deviatoric eddy stress. Turbulent kinetic energy is excluded from total energy. The historical [Turbulence Modeling Resource flat-plate comparison](https://tmbwg.github.io/turbmodels/flatplate_sst.html) provides independent results over five related grids. It uses SST-Vm. Match the variant and boundary conditions before comparing skin friction.
* Local pseudo-time stepping uses an approximate scalar Jacobian. Two damped Jacobi sweeps bracket a two-level correction with Morton-ordered groups. Turbulence uses separate diagonal updates. The default CFL starts at 0.65 and adapts up to 1.2. State and fluxes use FP64. Stored gradients, limiters, face offsets and smoother corrections use FP32. Device buffer bytes exclude driver and compiler allocations.
* The checkpoint stores the post-update state and next CFL. History samples describe the flux evaluation before each tenth update. Restart checks the mesh, case, kernel, geometry family and scope. Use a fresh folder after a kernel or checkpoint format change. Archived states remain available for analysis. The step target is absolute and elapsed time covers the current solver segment.

## Reading a report

* `assessment` requires force drift below 0.2% per 100 iterations across two consecutive 200-iteration windows. The latest window must have no new positivity backtracks, mass imbalance below 0.001 and peak flow and turbulence residual ratios below 0.0001 relative to the first sample. A low final sample cannot override an earlier failure in the window.
* `pre_update_residuals` records the RMS and peak cell of each integrated equation imbalance. The interface share sums squared imbalances over distinct tetrahedra touching wedges. It identifies where a residual is concentrated without assigning a cause.
* `post_update_pressure` checks density and pressure positivity, temperature extrema, cell pressure and wall pressure. For this steady unpowered flow it flags static pressure above inlet total pressure for review. It evaluates forces again on the saved state without advancing it. Signed shares include shear on monitored faces. They can be negative or exceed 100% and do not estimate error. Ambiguous mixed-face cells and near-zero denominators yield no share.
* `mesh_quality` reports volume ratios per wedge–tetrahedron face and cells lacking a face neighbour in their coarse group. `wall_yplus_ok` checks monitored first-cell spacing alone. `wall_resolved` stays unknown. Review local profiles, transitions and coverage before accepting the mesh.
* `ovrans.verify(reports, reference, wall_reviews=reviews)` reviews **one operating condition** across three matched installed grids. Supply a mapping from each report signature to a nonempty evidence ID for an approved wall-profile and transition review. The caller is responsible for checking that evidence. Supply the reference source, family, mach, alpha, reynolds, area and a pair of measured value and absolute tolerance for each available force. Check installation, force conventions, grid similarity and experimental uncertainty independently. The historical GCI procedure used by `ovaero` provides continuity with previous studies. The numerical check caps order at one, requires refinement ratios of at least 1.3 and fine-grid GCI below 1.5%.
* `comparison` shows the raw difference even if a numerical check fails. `matching_at_this_condition` lists only coefficients within tolerance after all numerical and evidence checks pass. Outstanding pressure flags or missing diagnostics prevent a match. A missing axial-force measurement gives no evidence for CA.
* Three grids and multiple coefficients still represent one condition. This function always returns `result_scope="single_condition"`, `validated=false` and an empty `accepted_coefficients` list. Report experimental validation separately, with evidence across distinct matched conditions for each measured response.

## Scope of the benchmarks

The historical 10° compression ramp supplies an analytical pressure coefficient for the same 3D Euler kernels used by OVRANS. The script saves measurements even when the benchmark fails. It requires a fine-grid pressure error below 3%, zero backtracks across all three grids, converged histories and clear pressure checks. The grid-fin cases omit the body, sting, canards and other fins. Keep their isolated loads separate from installed HiSA and wind-tunnel data. HiSA provides a solver comparison. Experimental validation requires matched measurements.

## Local regression evidence

Five isolated Mach 2 SST cases were replayed on an RTX 3060 Laptop GPU for 1,600 iterations each. Each design used its original core and three prism layers to isolate changes in the solver. This is one mesh per design. The archived calculation provides a historical baseline for reproducibility. No set supports a design ranking.

| Diagnostic across five designs | Archived | Previous full-state blend | Normal flux with coupled limiting |
|---|---:|---:|---:|
| Converged cases | 0 of 5 | 0 of 5 | 0 of 5 |
| Mean-flow residual ratio | 0.00535–0.00653 | 0.0147–0.0595 | 0.0556–0.0817 |
| Turbulent kinetic energy residual ratio | 0.0415–0.0985 | 0.000213–0.00375 | 0.0994–0.225 |
| Peak wall pressure / inlet total pressure | 1.54–1.67 | 1.37–1.60 | 1.29–1.49 |
| Flagged wall area | 0.117–0.177% | 0.240–0.261% | 0.033–0.048% |
| Signed axial load share on flagged faces | 18.6–28.6% | 11.8–13.4% | 3.92–5.81% |
| Final viscous CA | 0.00528–0.00623 | 0.203–0.220 | 0.0306–0.0359 |

The archived signed shares come from the original state audit. The new solver recomputes shares at the saved state. A smaller percentage can result from a larger denominator. Axial load and its shear component changed substantially, and every revised run failed the force-drift check. Investigate the viscous flux, near-wall discretization and convergence before interpreting that change.

The median tetrahedron to outer prism volume ratio was 1,560–1,635 across the five meshes. Holding the first layer at 0.1 μm and growth at 1.2, uniform inflation inverted core cells on Square, RTH and SER1 at 15 layers. All five failed at 30 uniform layers. Adaptive inflation produced five geometrically admissible 15-layer meshes with median jumps of 175–194. SER1 required two interior nodes to move by up to 0.358 μm. Its worst remaining jump was 3,884. Passing the inflation test alone supplies no wall-profile evidence.

All five adaptive 20-layer meshes passed local checks. At 30 layers RTH failed with a minimum signed core volume ratio of −0.258. The other four passed. For Square, increasing from 15 to 30 layers reduced the median volume jump from 176 to 14.8 while increasing the maximum from 1,007 to 2,946. Inspect the distribution and locations before selecting a grid.

Only Square was solved on the 15-layer mesh. This 422,141-cell run took 1,288 seconds on the laptop GPU (one run). At 1,600 steps the area with most tangential velocity change at the core fell from 99.99% on three layers to 70.59% on 15 layers. Mean CA changed from 0.14804 to 0.17019, while the turbulent kinetic energy residual ratio increased from 0.225 to 0.707. Axial drift on 15 layers was 2.23% per 100 iterations. Both runs failed convergence. The discrepancy includes iterative error and cannot quantify discretization uncertainty.

At fixed CFL 0.65 the Square first-order control gave mean CA 0.12999 against 0.12986 in the archive. With the previous second-order flux blend mean CA reached 0.38455. With the new normal flux and coupled limiter it was 0.15230. The corresponding mean viscous contributions were 0.00627, 0.23683 and 0.04162. These averages cover the last 200 iterations. All three histories failed convergence.

In a separate 400-step Square diagnostic, the final viscous CA with the previous pressure blend was 0.280 with reconstruction and 0.318 without it. Removing only that blend gave 0.0382 and 0.0384 respectively. These paired changes identify the extra dissipation as a contributor to shear sensitivity. They do not establish the correct physical load.

The previous 65-grid ramp failed with a residual ratio of 0.000641. The new 30, 45, 50, 65 and 80 grids all passed with zero backtracks. The pressure coefficient errors ranged from 0.0304% to 0.0595%. On prescribed laminar profiles, the wall operator reproduced linear shear to roundoff. Quadratic traction error halved from 3.125% at 8 cells to 0.390625% at 64 cells over three refinements. This verifies a first-order wall difference on that orthogonal mesh. It leaves the coupled turbulent flow unverified.

Reproduce the two Square controls with the same fixed CFL and core.

```powershell
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --models sst --fins Square --steps 1600 --order 1 --cfl-max 0.65 --out runs/run_square_first
uv run --project envs/ovrans --frozen python scripts/ovrans_fins.py $archive --models sst --fins Square --steps 1600 --order 2 --cfl-max 0.65 --out runs/run_square_second
```

