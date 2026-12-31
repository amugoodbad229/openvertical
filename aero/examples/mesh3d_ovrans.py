"""Minimal example: 3D FP64 OpenCL GPU RANS via ovmesh3d + ovrans.

Runs a quick uniform Mach 2 prism verification box by default, or solves any Gmsh .msh file
with optional adaptive prism-layer inflation when `--mesh` is provided.

Run from repo root:
    $env:PYTHONPATH="."; uv run --project backend python -m aero run ovrans aero/examples/mesh3d_ovrans.py
    $env:PYTHONPATH="."; uv run --project backend python -m aero run ovrans aero/examples/mesh3d_ovrans.py --mesh fin.msh --wall fin --out runs/run_trial
"""
import argparse
import json
from pathlib import Path
import ovmesh3d
import ovrans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesh", default=None, help="Path to Gmsh .msh mesh (omit to run built-in uniform prism check)")
    ap.add_argument("--wall", default="fin", help="Wall physical group name to monitor/inflate")
    ap.add_argument("--other-wall", action="append", default=[], help="Additional wall to inflate together")
    ap.add_argument("--symmetry", action="append", default=[], help="Planar symmetry patch meeting the wall")
    ap.add_argument("--far", action="append", help="Far-field patch, repeat for multiple patches")
    ap.add_argument("--installed", action="store_true", help="Record body and section as one installed case")
    ap.add_argument("--first", type=float, default=1e-5, help="First prism height in mesh units")
    ap.add_argument("--jacobi", action="store_true", help="Use point smoothing for a controlled comparison")
    ap.add_argument("--layers", type=int, default=5, help="Adaptive boundary-layer prism count (0 to skip)")
    ap.add_argument("--mach", type=float, default=2.0)
    ap.add_argument("--alpha", type=float, default=10.0)
    ap.add_argument("--reynolds", type=float, default=165400.0)
    ap.add_argument("--area", type=float, default=12.972)
    ap.add_argument("--steps", type=int, default=400)
    ap.add_argument("--out", default="runs/run_ovrans_example")
    args = ap.parse_args()

    if not args.mesh:
        ovrans.check()
        return

    pts, blocks, bounds = ovmesh3d.read(args.mesh)
    walls = [args.wall, *args.other_wall]
    diagnostics = {}
    if args.layers < 0 or args.first <= 0:
        ap.error("Use nonnegative layers and positive first spacing")
    if args.layers > 0:
        pts, blocks, bounds = ovmesh3d.inflate(
            pts, blocks, bounds, walls, first=args.first, growth=1.4, layers=args.layers,
            adapt_layers=True, slip_patches=args.symmetry, diagnostics=diagnostics,
        )
    mesh = ovmesh3d.prepare(pts, blocks, bounds, walls=walls, monitor=[args.wall],
                            symmetry=args.symmetry, far=args.far or ["far"])
    case = ovrans.Case(
        mach=args.mach,
        alpha=args.alpha,
        reynolds=args.reynolds,
        area=args.area,
        model="sst",
        prism_lines=not args.jacobi,
    )
    out = Path(args.out)
    rep = ovrans.solve(
        mesh, case, out, steps=args.steps, checkpoint=min(400, args.steps),
        resume=(out / "state.npz").exists(), scope="installed" if args.installed else "isolated",
        family=Path(args.mesh).stem,
    )
    ver = ovrans.verify([rep])
    print(json.dumps({"assessment": rep["assessment"], "verify": ver, "inflation": diagnostics,
                      "smoother": rep["smoother"], "pressure": rep["post_update_pressure"]}, indent=2))


if __name__ == "__main__":
    main()
