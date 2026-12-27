# OpenVertical benchmark evidence

**Experimental validation remains open. No certification is claimed.**

Historical tolerances measure numerical agreement only. The checks below do not support an application-wide accuracy percentage.

## Subsonic airfoil verification & code cross-check follow-up

The [follow-up verification and uncertainty report](AIRFOIL_FOLLOWUP.md) covers the 15-case all-angle low-Mach SU2 campaign, NASA Langley TMR 2DN00 code-to-code verification, within-facility and out-of-facility XFOIL transfer tests, and a partial ASME V&V 20 / NASA-HDBK-7009 uncertainty budget. The [initial screening study](AIRFOIL_QUALIFICATION.md) and original GPU/CPU campaigns below remain retained as immutable baselines.

- **Low-Mach SU2 (5 angles × 3 grids):** 15/15 converged, 0/15 pressure flags, 6/10 GCI studies ≤ 1.5%.
- **NASA TMR 2DN00 code check (M=0.15, Re=6M, 500c):** 4/7 converged, α=0° CD diff vs CFL3D -0.32%, α=10° CL diff vs Diskin et al. +0.33%, CD diff +4.78%.
- **XFOIL transfer:** Ladson 15/15 retrospective, 38/38 new, 10/12 high-angle extension (0 failures); out-of-facility Gregory & O'Reilly 6/6 raw vs 5/6 Ladson-scaled.

## NACA 0012 wind-tunnel comparison

[C. L. Ladson, NASA TM 4074 (1988), Table X, printed p. 20, PDF p. 22, second block](https://ntrs.nasa.gov/citations/19880019495). Diagnostic comparison only. Transition and tunnel equivalence unverified. No per-point uncertainty budget.

0 of 15 solutions passed the numerical checks. 0 of 10 response studies met the mesh criterion. Each comparison uses the final ten samples of the finest grid.

| Check | Runs passing |
|---|---:|
| solver settled | 0/15 |
| equations | 0/15 |
| force stationarity | 12/15 |
| no sampled clipping | 15/15 |
| first cell | 15/15 |
| mesh quality | 15/15 |

Each equation must fall below 0.0001 of its own iteration-50 norm at all ten final samples. The table shows the range of those final-window maxima across runs.

| Equation | Minimum ratio | Maximum ratio | Runs passing |
|---|---:|---:|---:|
| mass | 0.002449 | 0.01551 | 0 |
| momentum_x | 0.003718 | 0.06929 | 0 |
| momentum_y | 0.001951 | 0.0158 | 0 |
| energy | 0.002084 | 0.01582 | 0 |
| sa | 0.5262 | 15.34 | 0 |

Final static pressure exceeded the inlet stagnation pressure in 12 runs. The largest excess was 0.182%. This retrospective flag identifies cells to investigate. It does not quantify force error.


| Angle (°) | Coefficient | Tunnel | Computed | Difference (%) | Grid check |
|---:|---|---:|---:|---:|---|
| 2.06 | lift | 0.2285 | 0.240093 | +5.07 | convergence unverified |
| 2.06 | drag | 0.00828 | 0.00908396 | +9.71 | convergence unverified |
| 4.02 | lift | 0.4527 | 0.466145 | +2.97 | convergence unverified |
| 4.02 | drag | 0.00832 | 0.00965361 | +16.03 | convergence unverified |
| 6.14 | lift | 0.6895 | 0.706407 | +2.45 | convergence unverified |
| 6.14 | drag | 0.00913 | 0.0108396 | +18.73 | convergence unverified |
| 8.11 | lift | 0.9065 | 0.92199 | +1.71 | convergence unverified |
| 8.11 | drag | 0.0106 | 0.0127866 | +20.63 | convergence unverified |
| 10.12 | lift | 1.1231 | 1.12736 | +0.38 | convergence unverified |
| 10.12 | drag | 0.0142 | 0.0157664 | +11.03 | convergence unverified |

### Remaining limitations

- Transition and tunnel setup differ
- Experimental and input uncertainty unavailable
- Global conservation and wall profiles unverified
- Independent review outstanding

[Study protocol](validation/ladson.json) · [Evidence and checksums](validation/ladson_review.json)

## Independent solver diagnostic

SU2 completed 15 of 15 runs on the exported grids. 0 passed its force check, 0 passed the retrospective residual screen and 0 passed both.

For each of the five equations the maximum log₁₀ RMS over the last 50 iterations must fall at least four decades below the maximum over the first 50. SU2 force ranges use the final fifth of the history. These checks differ from the GPU monitors. The following numbers are final 50-iteration means on the finest mesh.

| Angle (°) | Lift | Drag | Smallest drop (decades) | Stable forces |
|---:|---:|---:|---:|---|
| 2.06 | 0.24254 | 0.00941878 | -0.264 | no |
| 4.02 | 0.469938 | 0.0100337 | -0.651 | no |
| 6.14 | 0.71462 | 0.00875173 | -0.894 | no |
| 8.11 | 0.923141 | 0.0137965 | -1.095 | no |
| 10.12 | 1.11133 | 0.0199032 | -1.445 | no |

[SU2 evidence](validation/su2_review.json) · [Review procedure](validation/README.md)

## Historical comparisons

The archive keeps reported targets separate from their reviewed corrections. Values in the tolerance column are project choices. An unknown status supplies no convergence evidence. The [source inventory](validation/archive.json) records the original paths, evidence types and available file hashes.

### NASA TMR, AGARD & ERCOFTAC Aerospace

| Metric | Solver | Value | Target | Error | Tolerance | Settled | Source and limitations |
|---|---|---:|---:|---:|---:|---|---|
| 2D NACA 0012 CL (Re=5e4, a=5 deg) | ovflow_gpu | 0.50212 | 0.499 | 0.63% | 5% | no | DNS. Jones et al., Table 4, p. 187. Compare lift and drag together. Evidence file matched. |
| 3DF Transitional CL (honest scope check) | ovflow_gpu | 0.50212 | 0.615 | 18.35% | 10% | no | Cross-model. Forced three-dimensional reference compared with two-dimensional output. Evidence file matched. |
| RAE 2822 Case 6 CL | ovflow_gpu | 0.714996 | 0.743 | 3.77% | 8% | no | Tunnel comparison. Single RAE 2822 condition. Separate three-grid study had unsettled solutions. Evidence file matched. |
| RAE 2822 Case 6 CD | ovflow_gpu | 0.0123608 | 0.0127 | 2.67% | 8% | no | Tunnel comparison. Single RAE 2822 condition. Separate three-grid study had unsettled solutions. Evidence file matched. |
| RAE 2822 Case 6 shock x/c | ovflow_gpu | 0.533556 | 0.54 | 1.19% | 5% | no | Tunnel comparison. Single RAE 2822 condition. Separate three-grid study had unsettled solutions. Evidence file matched. |
| NACA 0012 a=0 deg CD (Re=6e6) | ovflow_gpu | 0.00868063 | 0.00819 | 5.99% | 8% | no | Numerical reference. NASA TMR reference. No independent experimental uncertainty budget. Evidence file matched. |
| NACA 0012 a=10 deg CL (512x96) | ovflow_gpu | 1.06246 | 1.0909 | 2.61% | 5% | no | Numerical reference. NASA TMR reference. No independent experimental uncertainty budget. Evidence file matched. |
| Flat-Plate Bypass Transition Turbulent Cf (x=1.2m) | ovfoam | 0.00413 | 0.00405 | 1.98% | 5% | unknown | Tunnel comparison. One skin-friction station cannot establish the transition profile. Evidence file matched. |
| 3D Swept Transonic Wing CL (M=0.8395, a=3.06 deg) | ovflow | 0.2897 | 0.29 | 0.10% | 3% | yes | Numerical reference. Saved target is Euler lift. No measured pressure distribution was compared. Evidence file matched. |
| 3D ONERA M6 Drag Sensitivity dCD/dAOA vs FD | ovflow_adjoint | 0.010174 | 0.009164 | 11.02% | 15% | unknown | Code comparison. Adjoint versus finite differences. No experimental measurement. Evidence file matched. |
| Backward-Facing Step Reattachment x_r/H (Re_H=36,000) | ovfoam | 6.084 | 6.26 | 2.81% | 8% | unknown | Tunnel comparison. One reattachment location. Solver, mesh and experimental uncertainty need review. Evidence file matched. |
| 2D NACA 0012 CD (Re=5e4, a=5 deg) | ovflow_gpu | 0.0237048 | 0.0307 | 22.79% | — | no | DNS. Jones et al., Table 4. Omitted from the original lift-only comparison. Evidence file matched. |
| NACA 0012 a=10 deg CD (Re=6e6) | ovflow_gpu | 0.0143043 | 0.01231 | 16.20% | — | no | Numerical reference. Companion drag value previously omitted. TMR target from the local benchmark code. Evidence file matched. |

### High-Speed Supersonic, Buffet & Rarefied Hypersonic

| Metric | Solver | Value | Target | Error | Tolerance | Settled | Source and limitations |
|---|---|---:|---:|---:|---:|---|---|
| Pressure jump x/c (M=0.72, a=4.1) | ovflow_gpu | 0.366664 | 0.34 | 7.84% | 10% | no | Numerical proxy. Crouch et al., Fig. 4 shows skin friction. A pressure jump alone cannot identify buffet onset. Evidence file matched. |
| Pressure jump x/c (M=0.76, a=3.0) | ovflow_gpu | 0.450999 | 0.43 | 4.88% | 10% | no | Numerical proxy. Crouch et al., Fig. 4 shows skin friction. A pressure jump alone cannot identify buffet onset. Evidence file matched. |
| Pressure jump x/c (M=0.80, a=1.9) | ovflow_gpu | 0.549001 | 0.51 | 7.65% | 10% | no | Numerical proxy. Crouch et al., Fig. 4 shows skin friction. A pressure jump alone cannot identify buffet onset. Evidence file matched. |
| Post-shock Cp (M=2.3, 8 deg) | ovflow_gpu | 0.163893 | 0.1647 | 0.49% | 2% | yes | Analytical. Exact inviscid jump conditions. The archived DOI identifies Priebe and Martín, a different turbulent flow. Evidence file matched. |
| Post-shock Mach (M=2.3, 8 deg) | ovflow_gpu | 1.98555 | 1.9845 | 0.05% | 2% | yes | Analytical. Exact inviscid jump conditions. The archived DOI identifies Priebe and Martín, a different turbulent flow. Evidence file matched. |
| Rarefied Hypersonic Freestream T (Kn=0.052, M=5.0) | dsmcFoam | 199.7 | 200 | 0.15% | 2% | unknown | Input consistency. Freestream temperature is an imposed input. This does not test wall heating. Evidence file matched. |

### AutoCFD (2024-2026) & Bluff-Body Wind Tunnel

| Metric | Solver | Value | Target | Error | Tolerance | Settled | Source and limitations |
|---|---|---:|---:|---:|---:|---|---|
| 3D Square-Back Ahmed Cd | ovfoam | 0.296226 | 0.274 | 8.11% | 12% | yes | Experiment. Grandemange et al., Table 1 gives 0.274 ± 0.003. The archived comparison used 0.270. Wake switching untested. Evidence file matched. |
| 3D Smooth Sphere Cd (Re=10k) | ovxlb | 0.44985 | 0.44 | 2.24% | 10% | unknown | Unsupported source. PW08 concerns trailing-edge noise. PW30 studies a falling sphere near drag crisis. Neither establishes this fixed-sphere target. Evidence file missing. |
| 3D Sharp Cube Cd | ovair | 1.05357 | 1.05 | 0.34% | 8% | unknown | Unsupported source. No primary measurement linked to this cube and condition. Evidence file missing. |
| 3D Circular Cylinder Shedding Strouhal St (Re=150) | ovair | 0.1981 | 0.184 | 7.66% | 10% | unknown | Mixed reference. Pier Fig. 6 compares a cylinder with a frequency curve. No archived digitization uncertainty. Evidence file matched. |
| 3D Ahmed 25 deg Fastback Cd (attached slant) | ovfoam | 0.3072 | 0.285 | 7.79% | 10% | no | Numerical proxy. Mathur and Cholemari report velocity and smoke concentration fields. The drag target needs its own source. Evidence file matched. |
| 3D Ahmed 35 deg Separated Cd (slant drag drop) | ovfoam | 0.2855 | 0.26 | 9.81% | 10% | no | Numerical proxy. Mathur and Cholemari report velocity and smoke concentration fields. The drag target needs its own source. Evidence file matched. |
| 3D Smooth Sphere Cd (Re=1.3e5, WMLES) | ovair | 0.4281 | 0.45 | 4.87% | 8% | unknown | Mixed reference. Single drag value. No measured uncertainty or wake statistics. Evidence file matched. |

### Turbulence DNS, 3D Wings, Rotors, FSI & Granular MPM

| Metric | Solver | Value | Target | Error | Tolerance | Settled | Source and limitations |
|---|---|---:|---:|---:|---:|---|---|
| Turbulent Channel Re_tau (Re_b=20k) | ovfoam | 971.76 | 1000 | 2.82% | 5% | unknown | DNS. Lee and Moser, Table 1, LM1000. Scalar friction Reynolds number only. Evidence file matched. |
| Turbulent Pipe Darcy f (Re_D=44k) | ovfoam | 0.0210072 | 0.02156 | 2.56% | 5% | unknown | DNS. Wu and Moin, p. 90. Use the published 0.02156 before rounding. Evidence file matched. |
| Granular Collapse Runout (a=1.0) | ovgrains | 1.0945 | 1.2 | 8.79% | 12% | unknown | Empirical scaling. Lagrée et al., Eq. 3.1 reports material-dependent granular runout. Outside aerodynamics. Evidence file matched. |
| Granular Collapse Runout (a=1.5) | ovgrains | 1.6948 | 1.8 | 5.84% | 12% | unknown | Empirical scaling. Lagrée et al., Eq. 3.1 reports material-dependent granular runout. Outside aerodynamics. Evidence file matched. |
| Granular Collapse Runout (a=2.0) | ovgrains | 2.3479 | 2.4 | 2.17% | 12% | unknown | Empirical scaling. Lagrée et al., Eq. 3.1 reports material-dependent granular runout. Outside aerodynamics. Evidence file matched. |
| 3D 45-deg Swept Finite Wing CL (AR=5, a=4 deg) | ovaero | 0.2239 | 0.2255 | 0.71% | 5% | unknown | Unverified source. Swept-wing reference attributed to Weber and Brebner. PW13 is a different finite-wing experiment in simulation. Evidence file display only. |
| Coupled 3D FSI Wing Tip Deflection (mm) | ovfem+ovaero | 8.218 | 8.228 | 0.12% | 2% | unknown | Numerical comparison. No independent measured deflection linked. PW13 studies a vortex interacting with a wing. Evidence file display only. |
| Cantilever Plate Flutter Critical U*_c (M*=0.6, H*=1.0) | fsi_galerkin | 10.8 | 10.3 | 4.85% | 10% | unknown | Experiment. Eloy et al., Fig. 2. Single onset value. Return branch and hysteresis untested. Evidence file display only. |
| Drone Rotor Hover Thrust CT_prop | ovaero_helical3d | 0.1018 | 0.106 | 3.96% | 8% | unknown | Unverified source. Single rotor condition. Propeller reference and apparatus equivalence unverified. Evidence file display only. |
| 3D Twisted Rotor Hover CT_prop (NACA 2412 blade approx) | ovfoam_mrf | 0.08045 | 0.106 | 24.10% | 25% | unknown | Unmatched setup. Approximate blade section. The historical tolerance was 25 percent. Evidence file matched. |

## Excluded records

- TEAM-20-1000AT · Static example with no replayable solution evidence.
- TEAM-20-5000AT · Static example with no replayable solution evidence.
- TEAM-13 · Static example with no replayable solution evidence.
- EM-WR90 · Static example with no replayable solution evidence.
- EM-COIL · Static example with no replayable solution evidence.
- THERM-FIN · Static example with no replayable solution evidence.
- FCM-BEAM · Static example with no replayable solution evidence.
- GF3D-SQ-M2 · An estimated installation correction was applied to an isolated Euler load. Installed geometry and grid convergence remain unverified.
- GF3D-SER1-M2 · The comparison value comes from another simulated design. It supplies no independent measurement.
