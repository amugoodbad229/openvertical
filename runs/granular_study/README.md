# Dry sand column collapse

Open **Granular** for the [replay](replay.mp4) and the initial/final views. The upstream STRING World sand example runs its frictional material-point update on NVIDIA Warp/CUDA. It is not one of the water cases, and it does not call Newton or either MuJoCo solver.

The [run summary](summary.json) records 3,989 points, a 64³ grid, 96 frames, and 0.665 s of simulated time. Width between the 5th and 95th x percentiles grows from 8.1 to 19.6 cm. The 95th-percentile height above the floor falls from 24.0 to 4.2 cm. These are statistics of material points, not physical grain diameters or a measured angle of repose. All samples remain finite, count is conserved, and the floor condition passes the check.

To reproduce on the tested Windows/CUDA setup, clone STRING to `vendor/String` and check out `f39e293a4775f7251f77d71a1070d1760801b5d3`. Use the upstream solver without editing it:

```powershell
$env:UV_INDEX='https://download.pytorch.org/whl/cu126'
uv run --no-project --python 3.12 --with 'torch==2.14.1+cu126' --with 'warp-lang==1.16.0' python vendor/String/String_World/MPM/run_mpm.py sand --frames 95 --substeps 35 --dt 0.0002 --n-grid 64 --device cuda:0 --output runs/granular_study/raw
Remove-Item Env:UV_INDEX
uv run --locked --project backend python scripts/render_granular_study.py
```

Only the verification summary and our visualization of generated positions are published. The vendored source and PLY set are not included. The video is slowed for inspection.
