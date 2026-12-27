# Ventilation grille at 50% chord

Open **Grille Study** in OpenVertical. Toggle the baseline and half-depth cases, compare pressure drop at the same flow rate, and inspect the CAD models or the shared-scale airflow plot.

| Case | Chord (depth in the direction of flow) | CAD |
| --- | ---: | --- |
| Baseline | 40 mm (100%) | [STEP](grille-40.step) |
| Half depth | 20 mm (50%) | [STEP](grille-20.step) |

The CAD parts both have nine 8 mm square openings on a 10 mm pitch. The simulation uses a 3D representative central cell, with symmetry planes standing in for neighboring cells. Both cases use a 0.05 m/s inlet, an outlet at zero gauge pressure, and no-slip grille walls. Static pressure drop is measured from the same inlet and outlet planes. Each case was run at 1 mm and 0.5 mm spacing to check mesh sensitivity.

[CAD comparison](cad.png) · [Air-speed comparison](velocity.png) · [Results and mesh checks](study.json)

This is a stationary ventilation example: a steady laminar simulation, not a physical test or a prediction of performance in an installed duct. Edge leakage, turbulence and installation effects are not modeled.

## Reproduce

Use the existing CAD environment and the airflow container listed in the [developer setup](../../docs/engineering-setup.md).

```sh
uv run --project envs/cad-ecad python -m backend.studies.grille_study
uv run --project backend python -m unittest backend.tests.test_grille_study
```
