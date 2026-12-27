# XLB wing replay

This optional CUDA case uses Autodesk XLB 0.3.2, its D3Q27 KBC stepper and
its Q-criterion operator. It runs from the checkout, independently of the
desktop installer's cross-platform `ovair` solver. The two Python environments
use different versions of Warp.

Run from the repository root in separate processes. The two examples use
different boundary conditions and keep their compiled Warp kernels separate.

```powershell
uv run --project envs/xlb --frozen python envs/xlb/test_wing.py
uv run --project envs/xlb --frozen python envs/xlb/wing.py --coarse
uv run --project envs/xlb --frozen python envs/xlb/wing.py
uv run --project envs/xlb --frozen python envs/xlb/taylor_green.py
```

The [XLB showcase](https://github.com/Autodesk/XLB#showcase) identifies a
NACA wing, KBC and about ten million cells. This case specifies its own
conditions. The NACA 0018 wing has a 100 mm chord and 75 mm span. Air enters
at 0.975 m/s at 15° incidence, with kinematic viscosity 1.5 × 10⁻⁵ m²/s,
giving Re = 6,500. The tunnel has solid side walls and a finite span.
The [XLB wind tunnel](https://github.com/Autodesk/XLB/blob/main/examples/cfd/windtunnel_3d.py)
provides the boundary scheme. The outlet populations are initialized before
the first streaming step.

## Reading the replay

The fine run writes `runs/run_xlb_wing/120/simulation_wing.glb`. OpenVertical
reads its 180 time samples and 108 views of the final field. Standard glTF
viewers show the static wing. The `orbit` folder contains the same 180
timesteps with a moving camera for the 30 fps movie. The six seconds of
playback cover about 0.248 seconds of simulated flow.

The Warp renderer follows the contour approach used by
[PhantomGaze](https://github.com/loliverhennigh/PhantomGaze). It traces
four rays per pixel, using a fixed Q threshold of 72 (U/c)² and a speed
scale of 0–1.95 m/s. The outer six cells along each tunnel boundary are
excluded from the picture. Lighting uses the Q gradient. The solver retains
the entire domain.

To exercise the desktop decoder on Windows after the fine run, use
`cargo +stable-x86_64-pc-windows-msvc test --manifest-path desktop/Cargo.toml --locked xlb_wing_replay -- --ignored`.

## Evidence and limits

The 80- and 120-cell chord cases write `diagnostics.json` under their
respective directories. Each checks the inlet velocity, density, lattice
Mach number and sampled mass flux at two sections inside the ends. After
three chord transit times, the ratio of summed outlet to inlet flux must
lie within 2% of unity and density within 5% of its initial value. A
separate gradient calculation checks Q at 4,096 points with positive Q in
the final field. Each movie frame also checks speed and Q before rendering.

These checks detect invalid fields and numerical drift. They establish
neither grid convergence of the vortices nor accuracy of wing forces.

The separate Taylor–Green run uses the project's historical
[LBM-01 benchmark](../../backend/tests/aero_benchmarks.py) to check
energy decay at Re = 1,600. It writes the time histories to
`runs/run_xlb_wing/taylor_green.json` and exits with a failure if any
grid misses the 5% limit for peak time or peak loss. On the recorded
run the 96³ peak occurred 5.10% early. Both criteria passed at 128³
and 160³. The peak loss error varied non-monotonically with grid size.
