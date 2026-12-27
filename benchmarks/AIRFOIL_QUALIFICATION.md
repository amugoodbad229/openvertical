# Subsonic airfoil research and design screening

**Decision — exploratory use only.** These results can guide selection of follow-up tests. They do not establish a design release, a safe operating envelope, NASA approval or industrial certification.

## Scope of use

The intended use is preliminary comparison of subsonic airfoil sections. The proposed exercise is narrower. It asks how well three methods reproduce historical NACA 0012 tunnel coefficients. Actual use covers one geometry and two nominal Mach numbers. No authority has approved a permissible prediction envelope or accepted a production use. Do not extrapolate to other sections, finite wings, stall, transient loads or flight decisions.

The historical reference is [Ladson, NASA TM 4074](https://ntrs.nasa.gov/citations/19880019495), Tables X and XI, printed pages 20–21. These tables give paired lift and drag at fixed transition. The test used grit on both surfaces at 5% chord. The trip settings represent location only. Nondimensional lift acts normal to the freestream and drag along it. Incidence is in degrees.

## Numerical development at Mach 0.30

The old CPU comparison used a 1,200-step cap. The new run uses the [SU2 8.6 reference case](https://github.com/su2code/SU2/blob/v8.6.0/TestCases/rans/naca0012/turb_NACA0012_sa.cfg) as a starting point. Changes include least-squares gradients, SA-neg, adaptive stepping, tighter linear solves and smaller first-cell spacing. Several factors changed together. Their individual effects have not been isolated. All cases use Reynolds number 6 million and a fully turbulent wall model.

On the first grid, 5/5 met the equation screen, 5/5 met force stationarity and 5/5 met the wall-resolution limit. Static pressure exceeded ideal inlet total pressure in 5 cases. The largest excess was 0.215%. This warning warrants review of the local field. It cannot quantify an error in the force.

| Angle (°) | Cells | Steps | Min. drop (decades) | Max. y⁺ | Mass imbalance (%) | Lift error (%) | Drag error (%) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 2.06 | 8448 | 1540 | 4.122 | 0.475 | 0.000059 | +2.01 | +22.95 |
| 4.02 | 8448 | 1463 | 4.913 | 0.541 | 0.000099 | -0.16 | +37.34 |
| 6.14 | 8448 | 1458 | 5.339 | 0.611 | 0.000167 | -1.06 | +51.14 |
| 8.11 | 8448 | 2035 | 6.437 | 0.665 | 0.000255 | -2.23 | +61.65 |
| 10.12 | 8448 | 1927 | 8.073 | 0.701 | 0.000369 | -3.91 | +55.13 |
| 2.06 | 19008 | 3265 | 6.863 | 0.324 | 0.000041 | +3.76 | +8.86 |
| 2.06 | 42768 | 4200 | 5.067 | 0.219 | 0.000035 | +4.47 | +3.75 |

The residual screen compares the peak log₁₀ RMS over the first and final 50 samples and requires four decades for every equation. The force check uses the final fifth of the history. The mass estimate integrates the exported nodal momentum along the outer contour and divides the absolute net flux by the incoming flux. This independent estimate differs from a solver-native discrete flux sum. The energy estimate uses convective enthalpy flux only.

- The 19008-cell run first stopped at 2265 steps. The limiting residual drop changed from 3.982 to 6.863 decades after continuation. The initial residual reference and full history were retained.
- The 42768-cell run first stopped at 3200 steps. The limiting residual drop changed from 3.529 to 5.067 decades after continuation. The initial residual reference and full history were retained.

### Mesh dependence at 2.06°

- Lift coefficients from finest to coarsest were 0.2387182, 0.2370844, 0.2330935. Fine GCI 0.684% (monotonic). The 1.5% screen was met.
- Drag coefficients from finest to coarsest were 0.008590436, 0.009013561, 0.01017989. Fine GCI 4.926% (monotonic). The 1.5% screen was missed or unresolved.

Only one angle received three grids. The remaining angles cannot inherit this result. The unequal-ratio calculation also reproduced the [pyGCS published example](https://github.com/tomrobin-teschner/pyGCS) with a fine GCI of 2.174987%. This checks arithmetic only.

## Additional tunnel points at Mach 0.15

The historical [MIT XFOIL 6.99 baseline](https://web.mit.edu/drela/Public/web/xfoil/) provides a separate viscous panel method with prescribed transition. The comparison uses Table XI at three Reynolds numbers, with 120, 180 and 270 panel nodes per point. The 270-node result is compared with the measurement. The panel spread is the largest minus the smallest prediction.

The provisional absolute limits are 0.05 for lift and 0.001 for drag. These correspond to half of assumed differences of 0.10 and 0.002 between design options. They were recorded before the additional runs. This is a decision assumption, not a tunnel uncertainty or an industry requirement. The same experiment supplied the development data.

Within those limits, 8/15 lift predictions and 15/15 drag predictions met the screen. 8/15 met both.

| Re (million) | Angle (°) | Tunnel lift | Lift error | Lift spread | Tunnel drag | Drag error | Drag spread |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 3.95 | 2.09 | 0.2165 | +0.0253 | 0.0001 | 0.00867 | -0.00005 | 0.00003 |
| 3.95 | 4.09 | 0.4336 | +0.0388 | 0.0002 | 0.00872 | +0.00020 | 0.00005 |
| 3.95 | 6.05 | 0.6448 | +0.0516 | 0.0004 | 0.00924 | +0.00024 | 0.00006 |
| 3.95 | 8.19 | 0.8703 | +0.0630 | 0.0006 | 0.01100 | -0.00009 | 0.00006 |
| 3.95 | 10.08 | 1.0623 | +0.0739 | 0.0009 | 0.01272 | -0.00011 | 0.00007 |
| 6 | 2.15 | 0.2236 | +0.0262 | 0.0001 | 0.00823 | -0.00019 | 0.00004 |
| 6 | 4.11 | 0.4397 | +0.0372 | 0.0002 | 0.00879 | -0.00049 | 0.00005 |
| 6 | 6.01 | 0.6487 | +0.0461 | 0.0003 | 0.00842 | +0.00044 | 0.00005 |
| 6 | 8.08 | 0.8701 | +0.0563 | 0.0002 | 0.00995 | +0.00012 | 0.00002 |
| 6 | 10.10 | 1.0775 | +0.0688 | 0.0008 | 0.01175 | -0.00007 | 0.00007 |
| 8.9 | 1.97 | 0.2050 | +0.0248 | 0.0001 | 0.00776 | -0.00024 | 0.00003 |
| 8.9 | 4.01 | 0.4329 | +0.0343 | 0.0002 | 0.00765 | +0.00011 | 0.00005 |
| 8.9 | 6.13 | 0.6659 | +0.0449 | 0.0003 | 0.00823 | +0.00018 | 0.00003 |
| 8.9 | 8.21 | 0.8920 | +0.0530 | 0.0005 | 0.00929 | +0.00024 | 0.00005 |
| 8.9 | 10.08 | 1.0852 | +0.0654 | 0.0004 | 0.01108 | -0.00018 | 0.00003 |

## Transition sensitivity at Mach 0.30

Mean absolute percentage differences over the five angles at each Reynolds number follow. The 100% setting allows natural transition. The 4.5% and 5.5% settings test sensitivity around the nominal strip position. [AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) applies compressibility corrections to [NeuralFoil](https://github.com/peterdsharpe/NeuralFoil). NeuralFoil learned from XFOIL, so their agreement cannot establish independent validation.

| Method | Re (million) | Trip (% chord) | Lift error (%) | Drag error (%) |
|---|---:|---:|---:|---:|
| NeuralFoil | 4 | 4.5 | 6.57 | 4.44 |
| NeuralFoil | 4 | 5 | 6.61 | 4.49 |
| NeuralFoil | 4 | 5.5 | 6.66 | 4.68 |
| NeuralFoil | 4 | 100 | 5.50 | 28.30 |
| XFOIL | 4 | 4.5 | 9.02 | 1.90 |
| XFOIL | 4 | 5 | 9.05 | 1.86 |
| XFOIL | 4 | 5.5 | 9.09 | 1.82 |
| XFOIL | 4 | 100 | 7.47 | 23.30 |
| NeuralFoil | 6 | 4.5 | 5.45 | 6.13 |
| NeuralFoil | 6 | 5 | 5.49 | 6.34 |
| NeuralFoil | 6 | 5.5 | 5.54 | 6.62 |
| NeuralFoil | 6 | 100 | 4.42 | 28.61 |
| XFOIL | 6 | 4.5 | 8.01 | 3.08 |
| XFOIL | 6 | 5 | 8.05 | 3.03 |
| XFOIL | 6 | 5.5 | 8.08 | 3.06 |
| XFOIL | 6 | 100 | 6.62 | 24.24 |

## Warnings, risk and follow-up

- Across 165 panel attempts, 1 failed, 9 had initialization warnings and 4 had local warnings during the requested angle calculation. A missing panel result blocks a three-resolution comparison for that condition. Only complete 270-node sets enter the sensitivity table.
- Failed panel case `m0.30_re6000000_a10.12_x1.000_n120`.
- The SU2 log warnings below are retained for review. Unavailable pressure-drop and time monitors cannot be used as evidence in this single-wall steady study.
  - WARNING: SURFACE_PRESSURE_DROP can only be computed for at least 2 surfaces (outlet, inlet, ...)
  - Warning: No (valid) fields chosen for time convergence monitoring. Time convergence monitoring inactive.
- An incorrect ranking can eliminate a promising design. Retain alternatives when the observed bias, numerical variation or unknown uncertainty could reverse the decision.
- The historical experiment reports repeatability near zero incidence. Those numbers cannot establish pointwise uncertainty at the angles studied here. No statistical coverage is claimed.
- Pressure anomalies and grid dependence require investigation.
- Grit, tunnel and transition equivalence have not been established.
- Measurement, input and model uncertainty remain incomplete.
- Independent review and acceptance of the intended use are outstanding.

## Evidence inventory for independent review

This inventory uses the [2026 NASA handbook](https://standards.nasa.gov/standard/NASA/NASA-HDBK-7009), especially §§5.5–5.7 and 6 and Appendices B, D, E and F. The older [NASA-STD-7009B](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) is the normative reference named by that handbook. Its identifiers organize this voluntary review. Recorded means evidence exists, partial identifies remaining work and open identifies a missing decision or artifact. No row represents a compliance ruling.

| Section | M&S ID | Subject | Evidence | Finding |
|---|---:|---|---|---|
| 4.1.1.1 | 40 | Intended decision | recorded | Investigate subsonic NACA 0012 section trends before selecting higher-fidelity tests. |
| 4.1.1.2 | 6 | Decision consequences | partial | An incorrect ranking can waste a test or discard a candidate. Project owner must classify criticality. |
| 4.1.1.3 | 41 | Life-cycle plan | partial | Reproduction and version checks are provided. Assign responsibility for configuration changes and retirement. |
| 4.1.1.4 | 42 | Metrics | recorded | Equation reduction, force drift, pressure flags, balance, mesh change and coefficient error. |
| 4.1.1.5 | 43 | Decision boundaries | partial | Provisional coefficient limits are fixed for Table XI. Approval and uncertainty margins are open. |
| 4.1.1.6 | 44 | Special reporting needs | recorded | Identify Reynolds and Mach numbers, transition input, dimensions, angle, solver and resolution. |
| 4.1.1.7 | 9 | Review history | open | An independent practitioner must record objections, dispositions and dates. |
| 4.1.1.8 | 51 | Defect history | partial | Old and revised campaigns retained. Pressure concentrations and response dependence remain unresolved. |
| 4.2.1.1 | 10 | Tunnel reference | partial | TM 4074 Tables X and XI. Check as-built profile, wall corrections and surface roughness. |
| 4.2.1.2 | 45 | Retained files | partial | Plans, local raw files and checksums exist. Establish controlled retention outside the working directory. |
| 4.2.1.3 | 46 | Dimensions and axes | recorded | Chord-normalized position, incidence in degrees, lift normal to and drag along freestream, unit reference area per span. |
| 4.2.1.4 | 11 | Assumptions | recorded | Steady two-dimensional section. The effect of real grit geometry is unresolved. |
| 4.2.1.5 | 12 | Formulation | partial | SU2, XFOIL and NeuralFoil version and settings recorded. Assess implementation and model-form limits separately. |
| 4.2.1.6 | 13 | Applicability limits | recorded | Use only the listed section, flow conditions and responses. No stall, finite-wing or transient inference. |
| 4.2.1.7 | 14 | Permitted decisions | open | No authorization for a design release or certification decision. |
| 4.2.1.8 | 48 | Model capability | partial | The development and panel tests support comparisons within the study. Formal capability review is pending. |
| 4.2.1.9 | 47 | Operating instructions | recorded | See the local replay procedure. Record deviations before interpreting new results. |
| 4.2.3.1 | 15 | Implementation verification | partial | Three-grid arithmetic benchmark, input and history checks. Independent solver order tests remain open. |
| 4.2.3.2 | 16 | Verified range | partial | Only the tested input and output checks are demonstrated. No solver-wide accuracy claim. |
| 4.2.5.1 | 17 | Empirical comparisons | partial | Two historical tunnel tables. Physical equivalence, uncertainty and independent acceptance remain open. |
| 4.2.5.2 | 18 | Validated range | open | No authorized prediction envelope. The points constrain further study only. |
| 4.2.7.1 | 19 | Development uncertainty method | partial | Grid and panel variation are diagnostics. A model-discrepancy method is needed. |
| 4.2.7.2 | 21 | Development uncertainty sources | partial | Transition, mesh, closure, geometry and measurement terms identified. Joint coverage is unknown. |
| 4.3.1.1 | 22 | Requested application | recorded | Subsonic section research and preliminary comparison of design alternatives. |
| 4.3.1.2 | 23 | Suitability | partial | Compare exploratory trends. Do not eliminate or select a design from these coefficients alone. |
| 4.3.1.3 | 24 | Input traceability | recorded | Table, block, test angle and source digest recorded. Original paper retained locally. |
| 4.3.1.4 | 25 | Run rationale | recorded | Use SU2 reference numerics, a thinner first spacing and separate trip-location experiments. |
| 4.3.1.5 | 26 | Out-of-range warning | recorded | No approved domain exists. Using these values for release can misstate margins. |
| 4.3.1.6 | 27 | Solver diagnostics | partial | Run logs, unsuccessful points and local pressure peaks retained. Resolve before release. |
| 4.3.3.1 | 28 | Application uncertainty method | partial | Assess mesh, trip and resolution sensitivity. Input distributions have not been established. |
| 4.3.3.2 | 29 | Application uncertainty values | open | No defensible joint experimental, input and numerical uncertainty interval. |
| 4.3.5 | 30 | Sensitivity | partial | Trip position, panel count and grid spacing varied. Further assess setup and closure changes. |
| 4.3.6.1 | 31 | Result assessment | partial | Per-response and per-condition tests available. Independent assessment remains outstanding. |
| 4.3.6.2 | 49 | Decision risk | partial | Systematic lift bias and drag sensitivity can change rankings. Require a second method and independent data. |
| 4.3.8.1 | 32 | Failure disclosure | recorded | The report shows missed criteria, incomplete coverage, warning counts and effects on use. |
| 4.3.8.2 | 33 | Reported uncertainty | open | No confidence interval supplied. Reported errors are point differences. |
| 4.3.8.3 | 34 | Uncertainty derivation | partial | The record defines absolute errors and spreads. No probabilistic assumptions have been approved. |
| 4.3.8.4 | 50 | Capability report | partial | Read development evidence separately from the specific design-screening exercise. |
| 4.3.8.5 | 35 | Results report | partial | Comparisons and limitations are visible in the review package. Independent sign-off is absent. |
| 4.3.8.6 | 36 | Independent findings | open | Attach dated findings, resolutions and dissent from the technical review. |
| 4.3.8.7 | 37 | Personnel competence | open | The responsible organization must establish operator and reviewer competence. |
| 4.3.8.8 | 38 | Record delivery | partial | The local package links run data. A controlled delivery and retention process remains open. |
| 4.3.8.9 | 39 | Residual risk acceptance | open | The designated authority has made no acceptance decision. |

[Numerical evidence](validation/airfoil_review.json) · [Reproduction steps](validation/README.md)
