---
name: aero-study
description: The workflow every aerodynamic study shares. Turn the goal into a question, find the regime, pick the method, prove the setup on a known case, get the answer with its error, compare variants and improve a shape. Start here, then open the skill for the kind of study.
---

# An aerodynamic study

Nothing here is a setting to copy. Every value in a setup comes from this goal: its size, speed, air and the accuracy it needs. Write the reason beside each choice in plan.md. If you cannot give a reason, it is a guess: test it by changing it.

## 1. Full 16-Stage Pre-Simulation to Post-Simulation Pipeline (`ovpipeline.py`)

Use `import ovpipeline` to run and log every stage in order — never jump straight to colorful contours:

### Part 1 — Pre-Simulation (Setup & Preparation)
1. **Physics & Flow Regime (`ovpipeline.regime`):** Compute Re, M, St, reduced frequency `k` before picking a solver (`M < 0.3` incompressible vs `M >= 0.3` compressible; steady RANS vs unsteady DES/LES/LBM/FVW; FSI / CAA / CHT couplings).
2. **CAD Cleanup & Watertight Audit (`ovpipeline.audit_geometry`):** Confirm closed watertight solid, zero sliver faces, clean trailing edge, named boundary patches.
3. **Domain & Blockage Sizing (`ovpipeline.domain_sizing`):** External free-air `15c–20c` upstream/top/bottom and `25c–40c` wake; wind tunnels / ground vehicles blockage ratio `<= 3%` (hard limit `< 5%`).
4. **Boundary Layer & y+ Sizing (`ovpipeline.boundary_layer_sizing`):** Compute `Cf`, `u_tau`, exact first-cell `dy1`, and 15–30 prism layers (`r = 1.15–1.25`) covering `delta` for `y+ ~ 1` (wall-resolved) or `30 < y+ < 300` (wall functions) — avoid the `5 < y+ < 30` buffer zone.
5. **Automatic Fine Mesh with Local Mesh Control (`ovfem.mesh(..., auto_control=True)` / `ovpipeline.MeshControl` / `ovflow_gpu(..., shock_control=True)`):** Always build and deliver the **best fine mesh with automatic local mesh control applied** on fillets, holes, leading/trailing edges, narrow gaps (3–5 cells across), shock waves, and nested wake Body-of-Influence boxes. Never present coarse or blocky meshes as the delivered visualization.
6. **Pre-Solve Mesh Quality Audit (`ovpipeline.audit_mesh_2d` / `audit_mesh_3d`):** Gate before solving: non-orthogonality `< 85 deg` (mean `< 15 deg`), skewness `< 0.85`, core aspect ratio `< 100`, adjacent volume ratio `< 20`, zero inverted cells.
7. **Boundary & Initial Conditions:** Realistic inlet turbulence (`I = 0.05–0.2%` wind tunnel, `1–5%` atmospheric), moving ground for vehicles, Riemann non-reflecting farfield + point-vortex circulation for airfoils, MRF/AMI for rotating rotors.
8. **Solver Numerics & Monitors:** 2nd-order upwind (or bounded central for LES/DES), `CFL <= 1` in unsteady wakes, live `CL / CD / Cm` + mass-balance monitors.

### Part 2 — Post-Simulation (Verification & Analysis)
1. **Convergence & Conservation:** Normalized residual drop `1e-4` to `1e-6`, force stability `< 0.1%`, net mass-flow imbalance `< 0.01%–0.1%`.
2. **Post-Solve y+ & Shock/CFL Check (`ovpipeline.check_yplus_post`):** Verify actual wall `y+` stays outside the `5 < y+ < 30` buffer zone.
3. **Silent Three-Grid ASME V&V 20 GCI (`ovpipeline.gci_three_grid`):** Run coarser check grids under the hood (`r >= 1.3`, `Fs = 1.25`, target `GCI_fine < 1.5–2%`) and report GCI numbers in `checks.json` / `report.md`; always deliver the finest mesh-controlled solution as the final geometry & visual field.
4. **Integral Force & Moment Breakdown:** `CL, CD, CY, L/D`, Pressure vs Viscous drag split, component accounting, `Cm / Cl / Cn`.
5. **Surface Diagnostics (`ovpipeline.surface_diagnostics_2d`):** `Cp(x/c)`, `Cf(x/c)` with separation detection (`Cf <= 0`), surface oil-flow streamlines.
6. **Off-Body Flow & Wake Visualization:** Total pressure loss `Cp0`, Q-criterion vortex cores, Mach & numerical Schlieren `||grad(rho)||` for shocks — always rendered with smooth vertex-interpolated shading (`ovpipeline.plot_field_2d` / Gouraud / smooth nodal `.glb`, zero cell pixelation).
7. **Unsteady & Aeroacoustic Post-Processing (`ovpipeline.unsteady_acoustics`):** Discard startup transient, average 5–10 flow-through times, FFT/PSD Strouhal spectrum, FW-H far-field SPL (dB).
8. **Final Industrial Report & Validation Overlay:** Present the fine mesh-controlled result, zoomed critical regions, and experimental/benchmark overlay cleanly in `report.md` and interactive plots.

## 2. The question

Write down which number decides the goal (a force, a frequency, a temperature, a ranking) and how exact it must be for the decision. A ranking of designs needs far less than a value for a permit. That accuracy picks the method, not the wish for the best method.

## 2. The regime

Compute these before choosing anything (`ovaero.state` gives the state of the air):

| Number | It decides |
|---|---|
| Mach number, also the highest local one | constant density or gas, shocks, heating |
| Reynolds number of each part, not only of the whole | smooth, changing or turbulent layers near the wall |
| Angle, thickness, bluntness | does the air stay on the surface |
| Time of the air to pass, against time of any motion or vibration | steady or changing |
| Size of the gaps between molecules against the part (Knudsen) | still a gas in the usual sense |
| Mass of drops or dust against air | do they push back |

A goal can be in two regimes at once (cruise and landing). Those are two studies.

## 3. The kind of study

| Question | Skill |
|---|---|
| Lift, drag, moment of wings, sections and streamlined bodies | this one, section 7 |
| Shocks, supersonic flow, nozzles, passages that choke, heating | aero-fast |
| Vortex shedding, gusts, damping, flutter, wings that bend | aero-moving |
| Stall, slats and flaps, buffet, detailed turbulence, noise | aero-eddies |
| Propellers, fans, turbines | aero-rotor |
| Cars, buildings, natural wind, ground effect | aero-ground |
| Drops, ice, dust | aero-particles |

## 4. The method

Go from cheap to dear and stop when the answer is exact enough: hand formula, panels or beam theory, steady flow, flow over time, resolved eddies. Keep the cheaper answer: it is the first check of the dearer one.

Work out the cost of the dear one before you plan it: cells x steps, from a short trial on this computer. If it does not fit, say so in the plan and offer the cheaper answer with its limit, or the size of computer it needs.

## 5. Prove the setup first

1. Find a measured or exact case with the same regime: same Mach range, same kind of layer, same kind of separation. Search the literature for it; the closest case beats the famous one.
2. Get its conditions and values from the source itself: tables or vector lines, not by eye. Check whether the reference is a measurement or another computation, and how uncertain it is.
3. Write down the limit for "matches" before the run. Use at least two points, because one can fit by luck.
4. Run it with the method, mesh rule and model you want to use for the goal. Then keep them.

If nothing measured exists, compare with theory in a limit (thin, slow, slender) and call the result a prediction.

## 6. Error of the answer

- Mesh and time step are two errors. Refine one, then the other, not both together. Three levels give an error bar (`ovaero.gci`); two give only a feeling, say which.
- Settled means that the number the goal asks for stands still and what flows in flows out. If it swings, the flow changes in time and the study changes too.
- Borders, turbulence model and unknown inputs each get one run with another sensible choice. The largest change is the honest error bar.
- A check that cannot fail is not a check. Neither is one that compares an input with itself.
- When it does not match, change one thing at a time, in this order: units and reference values, conditions far away, geometry, symmetry, mesh, borders, friction off, model, another solver. Never tune a number until it fits. A miss that stays is a result: say where the setup holds and where not.

## 7. Wings, sections and streamlined bodies

1. Conditions and reference values: area, length, moment point, axes.
2. Whole wing below the shocks: panels (`ovaero.lattice`) for lift, balance and the load along the span. They know no friction and no stall.
3. Sections (`ovflow.around`): lift and drag at the Reynolds number and lift that the wing has there. Add friction along the span to the panel result.
4. Is a layer still smooth over part of the chord? At low Reynolds numbers this decides the drag, sometimes the lift. Compute with and without a transition model, and with the turbulence of the real air.
5. A blunt body: 3D from the start (`ovfoam.around`), skill aero-ground.
6. Compare at equal lift. Trim it, then compare again.

## 8. Better shapes

1. Fix what must not change (lift, room inside, thickness, moment, what can be built) and every condition the thing meets, with weights. An optimiser uses each freedom you forget.
2. Describe the shape with as few numbers as can express the idea. Few numbers: search. Many: gradients (adjoint).
3. Search with the cheap method, but first check on five or so shapes that it ranks them like the better one.
4. Mesh and compute the winner anew with the better method, off the design point too. A gain smaller than the error of the comparison is no gain.
5. Learned models only for a first look. They fail quietly on shapes they have not seen.

## 9. Report

Method and why, conditions, the known case and its miss, error bar and what is in it, where the answer holds, what was not tested. "Verified" is against exact answers, "validated" against measurements, "predicted" is all else.
