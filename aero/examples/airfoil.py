"""Minimal example: 2D compressible GPU airfoil run via ovflow (Rust/wgpu).

Run from repo root:
    $env:PYTHONPATH="."; uv run --project backend python -m aero run ovflow aero/examples/airfoil.py --quick
"""
import argparse
import json
from pathlib import Path
import tempfile
from aero import ovflow


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--airfoil", default="0012")
    ap.add_argument("--mach", type=float, default=0.30)
    ap.add_argument("--angle", type=float, default=2.06)
    ap.add_argument("--reynolds", type=float, default=6e6)
    ap.add_argument("--out", default=None, help="Output folder (defaults to temporary directory)")
    ap.add_argument("--quick", action="store_true", help="Fast smoke-test grid and iteration cap")
    args = ap.parse_args()

    def _run(out_dir: Path):
        res = ovflow.solve_airfoil(
            airfoil=args.airfoil,
            mach=args.mach,
            angle=args.angle,
            reynolds=args.reynolds,
            turbulent=True,
            viscous=True,
            n_side=65 if args.quick else 129,
            n_wake=24 if args.quick else 48,
            nj=40 if args.quick else 80,
            iters=2000 if args.quick else 15000,
            cfl_max=2.0,
            fmg=not args.quick,
            out_dir=out_dir,
        )
        print(
            json.dumps(
                {
                    "backend": res["backend"],
                    "device": res["gpu"],
                    "lift": round(float(res["lift"]), 6),
                    "drag": round(float(res["drag"]), 6),
                    "y_plus": round(float(res["y_plus"]), 4),
                    "residual_rel": float(res["residual_rel"]),
                    "equation_ratios": res.get("equation_ratios"),
                    "max_static_to_inlet_total": res.get("max_static_to_inlet_total"),
                    "cells_above_inlet_total": res.get("cells_above_inlet_total"),
                    "settled": bool(res["settled"]),
                    "cells": int(res["cells"]),
                    "seconds": round(float(res["seconds"]), 2),
                },
                indent=2,
            )
        )

    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        _run(out)
    else:
        with tempfile.TemporaryDirectory(prefix="ovflow_example_") as tmp:
            _run(Path(tmp))


if __name__ == "__main__":
    main()
