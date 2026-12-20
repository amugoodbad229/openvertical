# Engineering suite setup

To run the engineering suite, clone [Runout](https://github.com/Axial-Compute/runout) into `vendor/runout` and [STRING](https://github.com/ExcitedButter/String) into `vendor/String`, put Kelvin and KiCad's CLI on PATH, and make Docker with `opencfd/openfoam-default:2506` available. The full reference study uses an NVIDIA CUDA GPU. Install the solver environments and local skill repositories before running it. See the [architecture notes](../openvertical_blueprint.md).

```sh
git clone https://github.com/BaratiLab/mechanical-engineering-skills skills/cad-mechanical
git -C skills/cad-mechanical checkout 119b1a946e2ea43784f5d045057b59757a1a7dd1
git clone https://github.com/aklofas/kicad-happy skills/ecad-pcb
git -C skills/ecad-pcb checkout 6b9767e19979cdef91631573753b1547efdbeab9
uv sync --project envs/cad-ecad
uv sync --project envs/aero-emag
uv sync --project envs/gpu-sim
uv sync --project envs/contact-sim
uv sync --project envs/string-world
uv run --project backend python -m backend.run_vertical_slice
uv run --project backend python -m backend.tests.test_engineering_analyses
```

[Raw engineering evidence and upstream verification](../runs/engineering_evidence/INDEX.md).
