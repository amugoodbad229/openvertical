# Mounting tab — CAD to simulation

Open the **CAD Study** tab in OpenVertical. Orbit the saved model, switch between solver results, or download the actual solid as [STEP](mounting_tab.step) and the triangulated surface as [STL](mounting_tab.stl). The CAD file was exported, reopened and checked as one watertight solid. Nothing was manufactured or tested on a bench.

| View | Actual calculation | Evidence |
| --- | --- | --- |
| Structural FEA | 3D linear-elastic tetrahedral model, 69 GPa elastic modulus, fixed left face and 30 N distributed on the right face. The two meshes refine in-plane while holding the 2 mm widthwise spacing fixed. | [Mid-width stress plot](fea.png) |
| Airflow | Steady laminar flow past the exact STEP section cut out of a Cartesian channel mesh. It is a 2D section, not a 3D external-flow study. | [Velocity plot](airflow.png) |
| Magnetostatics | Magnetic field from finite solid volumes for the same CAD volume with prescribed +Y magnetization. The cross marks the probe at (30, 25, 0) mm. It is an independent material case, not the FEA aluminum responding to a magnet. | [Flux density plot](magnetics.png) |

See [study.json](study.json) for measured values, numerical checks and the SHA-256 of the STEP file used. The stress plot averages cells in a mid-width layer. Stress at the sharp corner is mesh-sensitive; this study does not establish a working load, failure criterion, 3D drag, or RF performance.

## Reproduce

Install the existing `envs/cad-ecad` and `envs/aero-emag` uv environments and make Docker with `opencfd/openfoam-default:2506` available. From the repository root:

```sh
uv run --project envs/cad-ecad python -m backend.studies.mounting_tab --output runs/mounting_tab
uv run --project backend python -m unittest backend.tests.test_mounting_tab_artifacts
```

The study rebuilds its B-rep, triangulation, finite element system, OpenFOAM case, and magnetic field from the geometry in the source. Re-exports can have a different STEP timestamp or byte fingerprint; the report follows its own exported file.
