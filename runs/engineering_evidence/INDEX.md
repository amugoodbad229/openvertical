# OpenVertical engineering evidence

Generated from the local run on 2026-12-20. Main report: [verification_report.json](../verification_report.json).

## Summary

- 13 / 13 engineering checks passed
- 498 / 498 assertions passed
- Suite time: 116.3 s
- Verification drawer screenshot: [verification-overview.png](verification-overview.png)
- Solver coverage screenshot: [solver-coverage.png](solver-coverage.png)
- Contact sheet of all task screenshots: [task_contact_sheet.png](task_contact_sheet.png)
- Interactive STRING UI: [string_lab_ui.png](string_lab_ui.png), [string_lab_pour.png](string_lab_pour.png)

## Task screenshots

| Task | Screenshot | Key evidence |
| --- | --- | --- |
| CAD design / B-Rep | [01_cad_parametric_brep.png](tasks/01_cad_parametric_brep.png) | AgentCAD check-spec pass, 5/5 features, STEP 19,775 mm3, BaratiLab 8 pass / 5 warn / 0 fail |
| CAD analysis / Runout DFA | [02_gpu_geometry_dfa.png](tasks/02_gpu_geometry_dfa.png) | run_002 clearance 0.12 mm, wall 1.50 mm, swept withdrawal pass, 0 clashes |
| ECAD and cross-domain coupling | [03_ecad_cross_domain.png](tasks/03_ecad_cross_domain.png) | 0 native DRC errors, 0 DFM violations, 15 footprints, 15.889 W heat load |
| Structural and thermal FEA | [04_thermal_structural_fea.png](tasks/04_thermal_structural_fea.png) | Tj 52.92 C, safety factor 188.62, 1.5x heat probe 66.87 C |
| Aero, magnetics and RF | [05_aero_emag_rf.png](tasks/05_aero_emag_rf.png) | CL 0.562 / CD 0.119, L/D 4.73, Lorentz 19.53 N, Br 1.046 T, S11 -18.82 dB |
| Mesh convergence / GCI | [06_mesh_independence_gci.png](tasks/06_mesh_independence_gci.png) | Fine-grid GCI 0.082%, DOFs 126 / 238 / 462, Richardson 52.882 C |
| STRING solver | [07_string_solver.png](tasks/07_string_solver.png) | Four-chain residual 4.7e-15, A4 harp 0.696 um RMS |
| Parallel candidate evaluation | [08_parallel_candidates.png](tasks/08_parallel_candidates.png) | 15.65 s overlap between candidate evaluation windows |
| Kelvin PCB audit | [09_kelvin_pcb_audit.png](tasks/09_kelvin_pcb_audit.png) | Kelvin 0.2.0, KiCad 10.0.8, 0 violations, 0 unconnected, SVG 58,779 B |
| OpenFOAM CFD and heat transfer | [10_openfoam_cfd_heat.png](tasks/10_openfoam_cfd_heat.png) | Channel flow 1.45x inlet; conduction mean 350.0 K, span 95.0 K |
| FDTD electromagnetics | [11_fdtd_electromagnetics.png](tasks/11_fdtd_electromagnetics.png) | Vacuum speed 1.026x c; PEC reflection -0.53; boundary 0.0 |
| MuJoCo rigid-body contact | [12_mujoco_contact.png](tasks/12_mujoco_contact.png) | 649 contact steps, peak 306.6 N, final height 0.050 m |
| STRING World simulations | [13_string_world_simulations.png](tasks/13_string_world_simulations.png) | Bread tear 2 fragments, fluid 15,058 particles, pour 57,796 particles, filament 60 frames |

Additional detail views: [cad-design.png](cad-design.png), [cad-manufacturing.png](cad-manufacturing.png), [cad-analysis-runout.png](cad-analysis-runout.png), [aero-magnetics-rf.png](aero-magnetics-rf.png), [structural-modal.png](structural-modal.png), [thermal-grids.png](thermal-grids.png), [string-workbench.png](string-workbench.png), [openfoam_profiles.png](openfoam_profiles.png), [fdtd_field.png](fdtd_field.png).

## STRING World simulations

- Bread tear MPM + Newton bench, 64^3, 255 frames, V3 PASS, 2 fragments, 0.463 m separation: [tear64.gif](../string_world_mpm/tear64/tear64.gif), [tear64_contact_sheet.png](../string_world_mpm/tear64/tear64_contact_sheet.png)
- Fluid dam break MPM, 100^3, 61 frames, 15,058 particles: [fluid_mpm.gif](../string_world_mpm/fluid/fluid_mpm.gif), [fluid_mpm_contact_sheet.png](../string_world_mpm/fluid/fluid_mpm_contact_sheet.png)
- Water pour MPM, 80^3, 61 frames, 57,796 particles: [pour_mpm.gif](../string_world_mpm/pour/pour_mpm.gif), [pour_mpm_contact_sheet.png](../string_world_mpm/pour/pour_mpm_contact_sheet.png)
- CPU filament contact FEM, 60 frames, 28 nodes, finite: [filament_contact.gif](../string_world_filament/filament_contact.gif), [filament_contact_sheet.png](../string_world_filament/filament_contact_sheet.png)
- Combined simulation sheet: [string_world_simulations_contact_sheet.png](../string_world_mpm/string_world_simulations_contact_sheet.png)

## STRING upstream audit

Clean Linux checkout of vendor/String at commit 7dd1aac672ec81b0f0a1e8e5fcbd46b194bf9827:

- Repository validator: PASS, 1,613 solver files, 184 snapshots, 7 object libraries, 105 events, 41 schemas.
- Upstream task tests: PASS, 20 tests, 0 skipped.
- String_Agent synthetic validation: PASS, 323 tests, 0 failures, 0 errors, 0 skipped.
- Summary screenshot: [string_upstream_audit.png](string_upstream_audit.png)

Integrated STRING reports: [string_chains_report.png](string_chains_report.png), [string_a4_report.png](string_a4_report.png).

## Limits

- Kelvin reference boards pass DRC and connectivity, but this is not fabrication or electrical sign-off.
- Full STRING World snowball and high-resolution reference runs were not attempted; they require substantially more GPU memory/time. The runnable bread, fluid, pour and filament-contact demos are above.
- FDTD is a native 2D Yee-grid solver, not openEMS.
- OpenFOAM verification covers laminar channel flow and transient heat conduction; it is not a coupled multi-region CHT case.
