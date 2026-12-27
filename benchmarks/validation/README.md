# Reviewing simulation evidence

The [benchmark report](../VALIDATION_REPORT.md) records the current evidence. The app displays the same results in **Settings → Benchmarks**. Each historical row describes an individual comparison. Neither the number of papers nor the number of rows within tolerance establishes an accuracy rate.

## Subsonic airfoil screening package

Use the [qualification record](../AIRFOIL_QUALIFICATION.md) to inspect Phase 2 numerical development, assumptions, sensitivity, limits on use and the NASA handbook inventory, and the [Phase 3 follow-up record](../AIRFOIL_FOLLOWUP.md) for the all-angle low-Mach SU2 refinement campaign, NASA Langley TMR 2DN00 code-to-code benchmark, Gregory & O'Reilly out-of-facility falsification, and partial ASME V&V 20 / NASA-HDBK-7009 uncertainty decomposition. The [revised SU2 plan](airfoil_development.json), [additional tunnel conditions](airfoil_challenge.json), [low-Mach plan](airfoil_low_mach.json), [TMR plan](airfoil_tmr.json), [uncertainty source data](airfoil_uncertainty.json) and handbook inventories are kept separate from the original baseline.

### Recheck the retained Phase 2 and Phase 3 runs

The raw files remain in the local run folders. From the root of this checkout run the following commands. Each checks the original source PDF and archived references, recomputes every measured gate from raw solver histories and fields, and verifies byte-for-byte agreement with both the machine-readable JSON and rendered Markdown reports.

```powershell
$env:PYTHONPATH = "."
uv run --project backend --frozen python -m backend.airfoil_qualification runs/run_ladson_su2_dev02 runs/run_airfoil_challenge_01 --extensions runs/run_ladson_su2_followup
uv run --project backend --frozen python -m backend.airfoil_followup runs/run_ladson_low_mach02 runs/run_airfoil_challenge_01 runs/run_airfoil_transfer_01 runs/run_su2_tmr_verify_01
```

### Regenerate the study without changing the archived results

Use SU2 8.6.0 and the historical [MIT XFOIL 6.99](https://web.mit.edu/drela/Public/web/xfoil/) executable. The latter provides an independent panel-method implementation with an explicit transition location. The additional Mach 0.15 series tests the response at different tunnel conditions within the same paper. It cannot establish generalization to other facilities. Provide the executable through `OPENVERTICAL_XFOIL` or the program search path. Keep the original NASA paper at the path below. These commands write to new directories and refuse to overwrite an earlier run.

```powershell
uv run --project backend --frozen python scripts/run_su2_development.py runs/run_su2_new --refine
uv run --project backend --frozen python scripts/continue_airfoil.py runs/run_su2_new/alpha_2.06_grid_1 runs/run_followup_new/alpha_2.06_grid_1
uv run --project backend --frozen python scripts/continue_airfoil.py runs/run_su2_new/alpha_2.06_grid_2 runs/run_followup_new/alpha_2.06_grid_2
uv run --project backend --frozen python scripts/airfoil_challenge.py runs/run_panel_new
uv run --project envs/aero-emag --frozen python scripts/airfoil_trip_sensitivity.py runs/run_panel_new/trip_sensitivity.json
uv run --project backend --frozen python -m backend.airfoil_qualification runs/run_su2_new runs/run_panel_new --extensions runs/run_followup_new --trip-data runs/run_panel_new/trip_sensitivity.json --output runs/run_screening_new
```

The two continuation cases reproduce this study's response to incomplete turbulence convergence. They tighten the density stopping target and permit another 1,000 steps. The review keeps the first 50 samples from the initial run as the residual reference. Each continuation requires an exact copy of the original state and mesh, the same SU2 executable and a matching configuration apart from restart and stopping controls.

The [XFOIL cold-start runner](../../scripts/airfoil_xfoil.py) is an optional diagnostic. The main challenge uses the same incremental angle approach at every condition, including previously unsuccessful ones. It retains the startup warnings and checks the final polar separately. A failed point remains visible in the manifest. No nearby angle or other model supplies a replacement value.

### Meaning of the review

The [2026 handbook](https://standards.nasa.gov/standard/NASA/NASA-HDBK-7009) distinguishes intended, permissible, proposed, accepted and actual use. The inventory uses the identifiers in its companion [standard](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) to track the evidence. It records this project’s engineering judgment. An authority would still have to determine applicable requirements, review the physical and numerical evidence and accept the risks for a particular decision. The review grants no authority to an agent to approve a design.

## Reproduce the original airfoil review

Use the repository root in PowerShell. The first command reads the bundled evidence. The second also needs the original local run folders. It recomputes the two reviews and checks the exported SU2 meshes against the original grids. A successful replay means that the files reproduce the saved assessment, including failed checks.

```powershell
$env:PYTHONPATH = "."
uv run --project backend --frozen python -m backend.validation_suite
uv run --project backend --frozen python -m backend.validation_suite --verify-replay runs/run_ladson_gpu_01 runs/run_ladson_su2_01
```

For a fresh run, choose new output folders. Install a release build of ovflow and a local SU2 executable. Place the [NASA paper](https://ntrs.nasa.gov/citations/19880019495) at `benchmarks/papers_50/pdfs/P01_naca0012_ladson.pdf`. The runner checks the PDF against the digest in [the protocol](ladson.json).

```powershell
cargo +stable-x86_64-pc-windows-msvc build --release --locked --manifest-path solvers/ovflow/Cargo.toml
uv run --project backend --frozen python scripts/run_airfoil_validation.py runs/run_ladson_gpu_new
uv run --project backend --frozen python scripts/crosscheck_airfoil.py runs/run_ladson_gpu_new runs/run_ladson_su2_new
uv run --project backend --frozen python -m backend.validation_suite --campaign runs/run_ladson_gpu_new --output runs/run_ladson_gpu_new/review.json
uv run --project backend --frozen python -m backend.validation_suite --crosscheck runs/run_ladson_su2_new --gpu-run runs/run_ladson_gpu_new --output runs/run_ladson_su2_new/review.json
```

Retain the original manifests and histories. New runs have different timestamps, timings and paths. Compare their individual response values and residual histories. The exact replay command is for the original evidence. The packaged app checks the saved JSON digests without rerunning either solver. SHA-256 detects changes relative to the supplied index. It cannot authenticate that index or a reviewer.

### What the airfoil cases measure

The historical baseline is Ladson's 1988 NASA TM 4074, Table X, printed page 20, second block. It supplies paired lift and drag measurements at five distinct angles for the same nominal Mach number and Reynolds number. The experiment used a physical transition strip. Both simulations omit it and the tunnel walls. The comparison lacks per-point experimental and input uncertainty. It cannot qualify a model for predicting drag.

* **GPU** — Each equation uses the maximum of the final ten sampled L2 norms divided by its norm at iteration 50. Each ratio must be below 0.0001. For lift and drag the change between the two final ten-sample means must be below 0.2% per 100 iterations. This test measures drift and can miss oscillations. Sampling every 50 iterations also limits the clipping check to the sampled stages. The mesh screen, first-cell wall distance and solver stopping flag are separate checks.
* **Pressure** — The review reconstructs absolute pressure from the final conservative state before applying any pressure floor. It records the peak cell and counts cells above the ideal freestream stagnation pressure. This retrospective warning needs local inspection. It cannot establish the contribution of numerical error to integrated forces.
* **SU2** — The separate calculation uses the exported grids and its own solver settings, including a 1,200-iteration cap. For each equation the retrospective screen compares the largest log₁₀ RMS in the first and last 50 iterations and requires a four-decade decrease. The force check bounds the range of each coefficient over the last fifth of the history at 0.5% of the larger of its final magnitude, absolute final drag, 2% of absolute final lift and 10⁻⁹. These solver-specific checks cannot establish a speed ranking.

## Review another steady series

The command below screens a series with one independent variable, a common geometry and three consistently refined meshes at every condition. It returns a nonzero exit code for invalid evidence or a missed allowance. Its strongest outcome is eligibility for review. Keep the source, protocol, decisions, raw runs and files under version control or other change control.

```powershell
uv run --project backend --frozen python -m backend.validation_suite --series runs/run_study/packet.json --output runs/run_study/review-result.json
```

The packet contains `protocol` and `cases`. Every file reference is an object with a relative `file` path inside the packet folder and a `sha256` digest of the original bytes. [SeriesTests](../../backend/tests/test_validation_suite.py) builds a complete synthetic example for testing the software only.

1. **Freeze the decision before simulation.** Record `intended_use`, `solver_version`, `geometry`, `model`, spatial `dimension`, `operator`, `reviewer`, `condition_name`, `condition_unit` and at least three distinct numeric `conditions`. Set the response `units` and absolute `limits`, equation `residual_limits`, normalized conservation `balance_limits` and `window_samples` of at least ten. Keep a dated, independently controlled copy of the protocol.
2. **Trace the measurements.** Set `reference_type` to `experiment` and record a precise `reference_locator`. Include file references for `source` and `observations`. The observations JSON lists each `condition` and its response `values`. Each response records `value`, `unit` and positive `experimental_allowance`. Use consistent units for the operating condition and document any conversions.
3. **Supply every case.** Each entry in `cases` carries `condition`, `held_out`, `matched_setup`, response-specific `input_allowance` and `iteration_allowance`, and three `solutions` file references. Each solution repeats the solver version, geometry, model, condition, condition name and unit, and response units. Record the number of `cells` and `steps`, the response `means`, and file references for `mesh` and `history`. Include boolean `gates` for `equations`, `stationarity`, `conservation`, `physical_consistency` and `mesh_quality`.
4. **Retain the numerical traces.** A history contains `mesh_sha256`, `condition`, positive integer `stride` and `samples`. Each sample has an `iteration`, unscaled equation `norms`, normalized `imbalances` and response `values`. Sampling starts at the stride and ends at the reported step. The final window must satisfy the residual and balance limits. The final two windows must remain within the iteration allowance of the final-window mean.
5. **Bind the review to the evidence.** The separate `protocol.review` file contains the independent `reviewer`, a `decision` of `reviewed`, and `scope_sha256` from `backend.validation_evidence.packet_digest(protocol, cases)`. Changes to the protocol, cases or referenced evidence require a new review. Establish reviewer identity, competence and independence outside this file.

### Interpretation and limits

The grid convergence index (GCI) uses cell-count spacing in the declared spatial dimension, a minimum refinement ratio of 1.3 and a safety factor of 1.25. The order estimate allows unequal refinement ratios and the extrapolation caps the order at two. Insufficient refinement, oscillatory or indistinguishable changes, near-zero denominators and missing convergence evidence withhold the estimate. Review the refinement pattern and asymptotic behavior independently.

For each response the project screen requires a fine-grid GCI at most 1.5%. The sum of absolute discrepancy, experimental, input and iteration allowances, and absolute fine-grid GCI must fit within the declared tolerance. This conservative sum is a project screening rule. It supplies no statistical confidence level. The reviewer must establish uncertainty coverage, correlations, relevant physics, mesh quality, calibration separation, setup equivalence and adequacy of the test range. Three operating conditions are a software minimum. A particular decision can require many more.

The [2026 NASA modeling and simulation handbook](https://standards.nasa.gov/standard/NASA/NASA-HDBK-7009) provides current process guidance. The historical [ASME V&V 20 overview](https://files.asme.org/Catalog/Codes/PrintBook/33929.pdf) is included because previous project reports cited it. Its scope concerns specified variables and validation points. This workflow makes no claim of compliance with either publication. Qualification for an industrial decision requires a defined application, applicable requirements and acceptance by the responsible authority.
