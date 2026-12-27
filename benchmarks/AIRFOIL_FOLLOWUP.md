# Subsonic airfoil verification, code cross-check and uncertainty follow-up

**Decision — research and preliminary design screening only.** This follow-up resolves the pressure-overshoot and single-angle grid-study gaps from the [initial screening record](AIRFOIL_QUALIFICATION.md), adds NASA Langley TMR 2DN00 code-to-code verification and out-of-facility checks, and assembles a partial uncertainty budget. It does **not** grant industrial certification, design-release authority or NASA approval.

## 1. Stabilized low-Mach SU2 study across all five angles and three grids (Mach 0.30, Re 6M)

Relative to the baseline SU2 run (`run_ladson_su2_dev02`), this study enables Roe low-Mach preconditioning (`LOW_MACH_CORR = YES`), raises flow MUSCL blending (`MUSCL_KAPPA_FLOW = 0.75`), caps adaptive CFL at 1000 with tightened implicit solves (`CFL_ADAPT_PARAM = ( 0.5, 1.3, 5.0, 1000.0, 0.05, 30 )`, `LINEAR_SOLVER_ITER = 30`, `LINEAR_SOLVER_ERROR = 1e-8`, eliminating the CFL=5000 limit-cycle bounce observed at 10.12° in intermediate trial `run_ladson_low_mach01`), and runs **all three meshes at every angle** (8,448 / 19,008 / 42,768 cells, 15 cases total) with identical outer acceptance limits.

- **All numerical gates passed:** 15/15 cases (equations 15/15, stationarity 15/15, wall y⁺ ≤ 1.0 15/15, mass balance 15/15, mesh quality 15/15).
- **Pressure overshoot flags:** **0/15** cases above ideal inlet total pressure (max excess 0.0000%, down from 5/5 and 0.215% previously).
- **Three-grid GCI (≤ 1.5% screen):** **6/10** passed (lift 5/5, drag 1/5).

| Angle (°) | Fine cells | Fine steps | Min. drop (decades) | Max. y⁺ | Max p/p₀ | Lift fine | Lift err (%) | Lift GCI (%) | Drag fine | Drag err (%) | Drag GCI (%) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2.06 | 42768 | 1856 | 5.548 | 0.219 | 0.999959 | 0.23927 | +4.72 | 0.287 (pass) | 0.008416 | +1.64 | 1.269 (pass) |
| 4.02 | 42768 | 1779 | 5.859 | 0.254 | 0.999824 | 0.46548 | +2.82 | 0.355 (pass) | 0.009069 | +9.00 | 1.871 (miss) |
| 6.14 | 42768 | 1631 | 6.028 | 0.293 | 0.999827 | 0.70677 | +2.51 | 0.449 (pass) | 0.010321 | +13.05 | 3.380 (miss) |
| 8.11 | 42768 | 1461 | 6.112 | 0.322 | 0.999899 | 0.92572 | +2.12 | 0.558 (pass) | 0.012103 | +14.18 | 5.048 (miss) |
| 10.12 | 42768 | 1475 | 7.269 | 0.343 | 0.999935 | 1.14067 | +1.56 | 0.719 (pass) | 0.014731 | +3.74 | 6.791 (miss) |

## 2. NASA Langley TMR 2DN00 code-to-code verification & surface Cp (Mach 0.15, Re 6M, 500c)

To address implementation verification (NASA-STD-7009B M&S ID 15), the same SU2 SA-neg solver settings were run on three nested 500-chord C-grids (11,264 / 25,344 / 57,024 cells) at the standard NASA Langley Turbulence Modeling Resource 2DN00 conditions (M = 0.15, Re = 6 million, α = 0° and 10°) and compared with the published 7-code TMR spread (CFL3D, FUN3D, NTS, JOE, SUMB, TURNS, GGNS) and Diskin et al. (AIAA J. 54(9):2563–2588, 2016) Family II no-point-vortex solutions.

- **TMR numerical gates:** 4/7 converged, 0/7 pressure flags.

| Quantity | SU2 fine (500c) | SU2 Richardson | Fine GCI (%) | Obs. order p | NASA TMR reference | Fine diff (%) | Inside 7-code spread |
|---|---:|---:|---:|---:|---|---:|---|
| α = 0° CD | 0.008164 | — | withheld | — | CFL3D 0.00819 (7-code 0.00812–0.00830) | -0.32 | yes |
| α = 10° CL | 1.094497 | 1.099041 | 0.519 | 1.82 | Diskin F-II 1.09085–1.09103 (7-code 1.0891–1.1000) | +0.33 | yes |
| α = 10° CD | 0.012859 | 0.012217 | 6.241 | 1.53 | Diskin F-II 0.012271–0.012274 (7-code 0.01225–0.01245) | +4.78 | no |

- **Farfield boundary truncation check (α = 10°, 40c vs 500c on fine mesh):** ΔCL = -0.00237 (-0.22%), ΔCD = +0.000524 (+4.08%). Consistent with NASA TMR / Thomas & Salas (1986), omitting a farfield point-vortex boundary condition at 40c reduces high-alpha lift and slightly shifts drag; this quantified sensitivity enters the partial uncertainty budget below.
- **Local upper-surface Cp(x/c) vs Gregory & O'Reilly (1970, NPL UK, digitized photocopy, Re = 2.88M):** α = 0° (24 stations): MAE = 0.0304, RMSE = 0.0615 (SU2 min Cp -0.413 vs exp -0.419); α = 10° (24 stations): MAE = 0.0655, RMSE = 0.1353 (SU2 min Cp -5.661 vs exp -5.241).

## 3. XFOIL within-facility transfer and out-of-facility falsification

A single origin-constrained lift slope (0.92324; single-Re fits 0.91870 and 0.92778) was fitted **exclusively** to the 10 Table X 270-node XFOIL predictions, leaving drag unmodified. Across 151 additional XFOIL runs (`run_airfoil_transfer_01`), **0 failed** (including the retried free-transition case `m0.30_re6000000_a10.12_x1.000_n120`, which converged with rms = 4.94e-05).

| Dataset | Points | Raw lift | Raw drag | Raw both | Adjusted lift | Adjusted drag | Adjusted both | Panel+fit stable both |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Ladson Table XI retrospective (M=0.15, ≤10.1°) | 15 | 8/15 | 15/15 | 8/15 | 15/15 | 15/15 | 15/15 | 15/15 |
| Ladson Tables XI & XII new (M=0.15 & 0.30, ≤10.25°) | 38 | 30/38 | 38/38 | 30/38 | 38/38 | 38/38 | 38/38 | 38/38 |
| Ladson high-angle extension (11.1°–12.3°) | 12 | 0/12 | 10/12 | 0/12 | 12/12 | 10/12 | 10/12 | 10/12 |

Two high-angle drag predictions at Mach 0.15 (12.29° at Re 3.95M, err +0.00145; 12.13° at Re 6M, err +0.00105) remained outside ±0.001 and stay visible.

**Out-of-facility falsification test (Gregory & O'Reilly, 1970, NPL UK, Re = 2.88M, M = 0.15):** Applying Ladson's 0.92324 lift slope to an independent wind tunnel degraded agreement against Gregory & O'Reilly (MAE 0.0195 raw → 0.0333 calibrated; 6/6 raw vs 5/6 calibrated within ±0.05), whereas against McCroskey's cross-facility consensus slope it improved MAE from 0.0346 to 0.0123. This directly demonstrates that empirical lift scaling is **facility-specific** and must never be treated as a universal physics correction.

| α (°) | Gregory CL | McCroskey CL | XFOIL raw | Raw err (Greg.) | Calibrated (×0.9232) | Cal. err (Greg.) |
|---:|---:|---:|---:|---:|---:|---:|
| 0.09 | 0.0257 | 0.0095 | 0.0104 | -0.0153 | 0.0096 | -0.0161 |
| 1.97 | 0.2311 | 0.2087 | 0.2271 | -0.0040 | 0.2097 | -0.0214 |
| 2.89 | 0.3338 | 0.3061 | 0.3329 | -0.0009 | 0.3073 | -0.0264 |
| 5.94 | 0.6582 | 0.6292 | 0.6813 | +0.0231 | 0.6290 | -0.0292 |
| 9.04 | 0.9849 | 0.9576 | 1.0201 | +0.0352 | 0.9418 | -0.0431 |
| 12.13 | 1.2929 | 1.2849 | 1.3316 | +0.0387 | 1.2294 | -0.0635 |

## 4. Partial uncertainty budget and NASA TM 4074 grit/repeatability audit

Direct audit of 10 zero-angle repeat pairs in Ladson NASA TM 4074 Tables X–XIV confirms max |ΔCL| = 0.0024 and max |ΔCD| = 0.00007 for |Δα| ≤ 0.02° (consistent with TM 4074 p. 2: ΔCn ≤ 0.004, ΔCd ≤ 0.0002), and reveals a systematic zero-angle lift offset of -0.0090 (range -0.0133 to -0.0043, implying ≈-0.082° tunnel flow angularity). Comparing Ladson's three 5%-chord grit sizes at M = 0.30, Re ≈ 6M (Table X No. 80, Table XII No. 120, Table XIV No. 180) shows experimental drag spread rising from 0.00009 (1.1%) at 2°–4° to **0.00130 (9.7%) at 10.1°–10.2°** — exceeding the ±0.001 screening limit.

The partial ASME V&V 20 / NASA-HDBK-7009 RSS budget below combines fine-grid GCI, iterative half-range, 40c-vs-500c farfield sensitivity, zero-angle repeatability, 0.25% transducer accuracy, incidence repeatability (±0.01°), and cross-grit half-spread. **Unquantified biases remain excluded** (non-zero-α bias, 1975 LTPT turbulence intensity, 3D sidewall interference, and discrete grit drag), so no statistical coverage is claimed.

| Angle (°) | Metric | |E| = |S−D| | U_GCI | u_farfield | u_grit | u_repeat | u_partial (RSS) | |E|/u_partial |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 2.06 | lift | 0.01077 | 0.00069 | 0.00052 | 0.00000 | 0.00400 | 0.00428 | 2.52 |
| 2.06 | drag | 0.000136 | 0.000107 | 0.000025 | 0.000045 | 0.000200 | 0.000233 | 0.58 |
| 4.02 | lift | 0.01278 | 0.00165 | 0.00101 | 0.00000 | 0.00400 | 0.00472 | 2.71 |
| 4.02 | drag | 0.000749 | 0.000170 | 0.000095 | 0.000045 | 0.000200 | 0.000283 | 2.65 |
| 6.14 | lift | 0.01727 | 0.00318 | 0.00153 | 0.00000 | 0.00400 | 0.00571 | 3.02 |
| 6.14 | drag | 0.001191 | 0.000349 | 0.000219 | 0.000100 | 0.000200 | 0.000469 | 2.54 |
| 8.11 | lift | 0.01922 | 0.00517 | 0.00201 | 0.00000 | 0.00400 | 0.00729 | 2.64 |
| 8.11 | drag | 0.001503 | 0.000611 | 0.000375 | 0.000130 | 0.000200 | 0.000756 | 1.99 |
| 10.12 | lift | 0.01757 | 0.00820 | 0.00247 | 0.00000 | 0.00400 | 0.00992 | 1.77 |
| 10.12 | drag | 0.000531 | 0.001000 | 0.000569 | 0.000650 | 0.000200 | 0.001337 | 0.40 |

## 5. Remaining blockers and updated NASA-STD-7009B evidence inventory

- Grid convergence index exceeded 1.5% in 4/10 angle-response studies.
- Grit-to-smooth wall equivalence and 1975 LTPT freestream turbulence remain unmodeled; cross-grit drag spread reaches 0.00130 at 10.1 deg.
- Out-of-facility Gregory & O'Reilly check confirms the 0.9232 XFOIL lift scale is specific to Ladson LTPT and does not generalize across tunnels.
- Partial RSS uncertainty omits pointwise non-zero-angle experimental bias and 3D sidewall interference; no statistical confidence interval is claimed.
- Independent technical review, personnel competence verification and formal residual-risk acceptance by a governing authority remain open.

Updated inventory status across all 43 M&S IDs: **15 recorded**, **20 partial**, **8 open** (still zero compliance rulings; authority acceptance, independent review and personnel competence remain open).

| Section | M&S ID | Subject | Evidence | Finding |
|---|---:|---|---|---|
| 4.1.1.1 | 40 | Intended decision | recorded | Investigate subsonic NACA 0012 section trends and numerical/facility sensitivities before selecting higher-fidelity tests. |
| 4.1.1.2 | 6 | Decision consequences | partial | An incorrect ranking can waste a test or discard a candidate. Project owner must classify criticality. |
| 4.1.1.3 | 41 | Life-cycle plan | partial | Deterministic replay, SHA-256 checksums, and immutable phase records are provided. Assign responsibility for configuration control and retirement. |
| 4.1.1.4 | 42 | Metrics | recorded | Five-equation residual reduction, force stationarity, y+, mass balance, static-to-total pressure screen, three-grid GCI, surface Cp MAE/RMSE, and coefficient error. |
| 4.1.1.5 | 43 | Decision boundaries | partial | Provisional numerical and screening limits are frozen without relaxation. Authority approval and full uncertainty margins remain open. |
| 4.1.1.6 | 44 | Special reporting needs | recorded | Identify Reynolds and Mach numbers, farfield extent, transition input, dimensions, angle, solver recipe, resolution, and out-of-facility transfer limits. |
| 4.1.1.7 | 9 | Review history | open | An independent practitioner must record objections, dispositions, and dates. |
| 4.1.1.8 | 51 | Defect history | partial | Pressure overshoots resolved (0/15 above p0) and 10.12 deg CFL=5000 limit cycle fixed via CFL=1000 + FGMRES 30. Drag GCI > 1.5% at 4/5 angles and slow symmetric alpha=0 SA-neg residual decay remain retained and open. |
| 4.2.1.1 | 10 | Tunnel reference | partial | NASA TM 4074 Tables X-XIV (including 10 zero-alpha repeat pairs, cross-grit drag, and pp. 2-3 instrumentation accuracy) plus archived NASA TMR 2DN00 and Gregory & O'Reilly (1970) datasets. 1975 LTPT freestream turbulence and as-built roughness remain unrecorded. |
| 4.2.1.2 | 45 | Retained files | partial | Plans, archived NASA TMR primary files, local raw solver outputs, and SHA-256 manifests exist. Establish controlled retention outside the working directory. |
| 4.2.1.3 | 46 | Dimensions and axes | recorded | Chord-normalized position, incidence in degrees, lift normal to and drag along freestream, unit reference area per span, closed TMR trailing-edge scaling. |
| 4.2.1.4 | 11 | Assumptions | recorded | Steady 2D section without tunnel sidewalls or discrete carborundum grit geometry; empirical lift scaling is proven facility-specific and not a universal physics model. |
| 4.2.1.5 | 12 | Formulation | partial | SU2 8.6.0 SA-neg (low-Mach Roe preconditioning, MUSCL kappa=0.75, CFL<=1000), XFOIL 6.99, and NeuralFoil settings recorded. Model-form closure error remains separate. |
| 4.2.1.6 | 13 | Applicability limits | recorded | Restricted to attached subsonic NACA 0012 section screening at listed Re/M. No stall, transonic, finite-wing, or transient inference. |
| 4.2.1.7 | 14 | Permitted decisions | open | No authorization for a design release or industrial certification decision. |
| 4.2.1.8 | 48 | Model capability | partial | 15/15 converged low-Mach SU2 runs, 5/5 lift GCI passes, NASA TMR alpha=10 code-to-code agreement, and 65-point XFOIL transfer plus NPL falsification constrain capability. Formal review is pending. |
| 4.2.1.9 | 47 | Operating instructions | recorded | Exact replay and fresh-run commands recorded in benchmarks/validation/README.md. Record deviations before interpreting new runs. |
| 4.2.3.1 | 15 | Implementation verification | partial | Three-grid GCI arithmetic checks plus NASA Langley TMR 2DN00 7-code benchmark at M=0.15, Re=6M, 500c (alpha=10 fine CL=1.0945 inside 1.0891-1.1000 spread, +0.33% vs Diskin et al.). Formal MMS solver-order verification remains open. |
| 4.2.3.2 | 16 | Verified range | partial | Demonstrated across attached subsonic NACA 0012 conditions (M=0.15-0.30, Re=2.88M-6M) on tested C-grids. No solver-wide accuracy claim. |
| 4.2.5.1 | 17 | Empirical comparisons | partial | Covers Ladson Tables X-XIV (15 SU2 + 65 XFOIL conditions) and Gregory & O'Reilly NPL surface Cp(x/c) and out-of-facility CL falsification. Physical grit equivalence and independent acceptance remain open. |
| 4.2.5.2 | 18 | Validated range | open | No authorized prediction envelope. Results constrain research and preliminary screening only. |
| 4.2.7.1 | 19 | Development uncertainty method | partial | Partial ASME V&V 20 / NASA-HDBK-7009 RSS decomposition implemented across GCI, iterative range, farfield truncation, repeatability, transducer accuracy, and cross-grit spread. Full model-discrepancy calibration remains open. |
| 4.2.7.2 | 21 | Development uncertainty sources | partial | Quantified numerical, farfield, grit, and repeatability terms itemized alongside unquantified non-zero-alpha bias, 1975 LTPT turbulence intensity, and 3D sidewall interference. |
| 4.3.1.1 | 22 | Requested application | recorded | Subsonic airfoil research and preliminary screening of design alternatives. |
| 4.3.1.2 | 23 | Suitability | partial | Suitable for comparative screening with explicit uncertainty caveats; do not eliminate or release flight/industrial hardware from these coefficients alone. |
| 4.3.1.3 | 24 | Input traceability | recorded | Table, block, test angle, grit size, archived NASA TMR files, and source SHA-256 digests recorded and verified at replay. |
| 4.3.1.4 | 25 | Run rationale | recorded | Low-Mach Roe preconditioning removes leading-edge p/p0 overshoots; CFL<=1000 with FGMRES 30 removes high-alpha limit cycles; 500c TMR and NPL tests separate discretization from facility bias. |
| 4.3.1.5 | 26 | Out-of-range warning | recorded | No approved release domain exists; empirical Ladson lift scaling degraded NPL accuracy and must not be extrapolated outside LTPT. |
| 4.3.1.6 | 27 | Solver diagnostics | recorded | All 15 low-Mach SU2 runs pass all 6 numerical gates with 0/15 pressure flags; all 151 transfer XFOIL runs converge; TMR symmetric alpha=0 residual behavior retained transparently. |
| 4.3.3.1 | 28 | Application uncertainty method | partial | Deterministic partial RSS decomposition and deterministic sensitivity bounds implemented. Joint probability distributions for unquantified tunnel biases are not established. |
| 4.3.3.2 | 29 | Application uncertainty values | open | No complete statistical confidence interval; partial RSS values omit unquantified experimental bias and 3D sidewall interference. |
| 4.3.5 | 30 | Sensitivity | recorded | Quantified 3-grid mesh spacing at all 5 angles, 40c-vs-500c farfield truncation (-0.22% CL, +4.08% CD), No. 80/120/180 grit drag spread (up to 9.7%), panel resolution, and out-of-facility transfer. |
| 4.3.6.1 | 31 | Result assessment | partial | Per-response, per-angle, and surface Cp checks recomputed from raw files. Independent technical assessment remains outstanding. |
| 4.3.6.2 | 49 | Decision risk | partial | Drag GCI exceeds 1.5% above 2.06 deg and grit spread reaches 0.00130 at 10.1 deg; require finer wake grids, independent verification, and tunnel testing before hardware selection. |
| 4.3.8.1 | 32 | Failure disclosure | recorded | Report explicitly discloses missed drag GCI criteria (4/5), two high-angle XFOIL drag misses, NPL calibration failure, and symmetric alpha=0 TMR residual limits. |
| 4.3.8.2 | 33 | Reported uncertainty | open | No statistical confidence interval supplied; partial RSS terms and unquantified sources are reported separately. |
| 4.3.8.3 | 34 | Uncertainty derivation | recorded | Reproducible partial ASME V&V 20 / NASA-HDBK-7009 RSS derivation implemented in backend/airfoil_followup.py from archived primary data without fabricated probabilistic assumptions. |
| 4.3.8.4 | 50 | Capability report | partial | Code verification (NASA TMR 2DN00), development mesh studies, within-facility transfer, and out-of-facility falsification are reported in separate sections. |
| 4.3.8.5 | 35 | Results report | partial | Machine-readable JSON, rendered Markdown, and replayable evidence package link every table to raw solver histories. Independent sign-off is absent. |
| 4.3.8.6 | 36 | Independent findings | open | Attach dated findings, resolutions, and dissent from an independent technical reviewer. |
| 4.3.8.7 | 37 | Personnel competence | open | The responsible organization must establish operator and reviewer competence. |
| 4.3.8.8 | 38 | Record delivery | partial | Reproducible ZIP archive and SHA-256 checksums verify local integrity. A controlled external configuration-management archive remains open. |
| 4.3.8.9 | 39 | Residual risk acceptance | open | The designated authority has made no acceptance decision. |

[Follow-up numerical evidence](validation/airfoil_followup.json) · [Initial screening record](AIRFOIL_QUALIFICATION.md) · [Reproduction steps](validation/README.md)
