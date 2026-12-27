# Newton rigid contact benchmark

Open **Rigid Contact**. A sphere and a block are dropped from the same starting height onto a fixed plane. The actual simulation uses Newton 1.5.1 **SolverXPBD** with Warp 1.20.1 on CUDA; it does not use the MuJoCo solver or MuJoCo Warp. This is an independent run, not a coupling claim about the sand case.

The [trace and receipt](summary.json) record the sphere and block settling to the expected dimensions (0.12 m and 0.10 m), with five peak contact points and zero measured final speed. This replaces the active Panda tab; the latter is archival.

```sh
uv run --locked --project envs/newton-contact --python 3.12 python -m backend.studies.newton_contact
```

The engineering verification suite runs the same benchmark in a temporary output directory, so verification does not overwrite the bundled replay.
