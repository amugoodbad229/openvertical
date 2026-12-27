"""Replay isolated grid-fin meshes locally."""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
import ovmesh3d
import ovrans


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "archive", type=Path, help="Directory containing the *_occ mesh folders"
    )
    p.add_argument("--out", type=Path, default=ROOT / "runs" / "run_ovrans_fins")
    p.add_argument("--steps", type=int, default=600)
    p.add_argument("--models", nargs="+", default=["sa", "sst"], choices=ovrans.MODELS)
    p.add_argument("--fins", nargs="+", default=["Square", "SER1"])
    p.add_argument("--layers", type=int, default=3)
    p.add_argument("--first", type=float, default=2e-5)
    p.add_argument("--adapt-layers", action="store_true",
                   help="Reduce local growth and relax threatened interior nodes without moving the wall")
    p.add_argument("--mesh-only", action="store_true",
                   help="Build and check each mesh, save diagnostics, and skip the GPU solve")
    p.add_argument("--order", type=int, choices=(1, 2), default=ovrans.Case.order)
    p.add_argument("--cfl-max", type=float, default=ovrans.Case.cfl_max,
                   help="Set to 0.65 for the fixed-CFL historical comparison")
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    if a.layers < 0:
        p.error("Use zero or more layers")
    if a.adapt_layers and not a.layers:
        p.error("--adapt-layers requires at least one prism layer")
    if a.cfl_max < ovrans.Case.cfl:
        p.error("Maximum CFL must be at least the initial CFL")
    for name in a.fins:
        folder = a.archive / (name + "_occ")
        metadata = json.loads((folder / "mesh.json").read_text())
        c = metadata["conditions"]
        if (
            c["mach"] != 2
            or c["alpha_deg"] != 10
            or abs(c["T"] - 160.083) > 0.01
            or abs(c["q"] - 91610.3) > 1
        ):
            raise ValueError(
                "Expected the archived Mach 2, 10 degree tunnel conditions"
            )
        data = ovmesh3d.read(folder / "fin.msh")
        if metadata["tets"] != sum(len(e) for _, e in data[1]):
            raise ValueError("Geometry metadata mismatch")
        details = {}
        suffix = f"_prism{a.layers}" if a.layers else ""
        if a.adapt_layers:
            suffix += "_adaptive"
        if a.layers:
            data = ovmesh3d.inflate(*data, "fin", a.first, layers=a.layers,
                                    adapt_layers=a.adapt_layers, diagnostics=details)
        mesh = ovmesh3d.prepare(*data, walls=["fin"], monitor=["fin"])
        print(name, len(mesh["vol"]), mesh["vol"].sum(), mesh["dist"].min(), flush=True)
        if a.mesh_only or a.adapt_layers:
            path = a.out / name / ("mesh" + suffix + ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "family": name, "cells": len(mesh["vol"]), "length_unit": "chord",
                "chord_mm": 5.0, "volume": float(mesh["vol"].sum()),
                "min_wall_distance": float(mesh["dist"].min()),
                "inflation": details, "quality": ovmesh3d.quality(mesh),
                "validated": False,
            }
            output = json.dumps(record, indent=2, allow_nan=False) + "\n"
            if path.exists():
                if path.read_text(encoding="utf-8") != output:
                    raise FileExistsError(f"Different mesh diagnostics already exist in {path}")
            else:
                path.write_text(output, encoding="utf-8")
        if a.mesh_only:
            continue
        for model in a.models:
            run = a.out / name / (model + suffix)
            # Mesh coordinates are in chord lengths. The study uses 324.3 mm², c=5 mm.
            case = ovrans.Case(
                c["mach"],
                c["alpha_deg"],
                0.711866 * c["U"] * 0.005 / 1.09178e-5,
                324.3 / 25,
                model,
                temperature=c["T"],
                order=a.order,
                cfl_max=a.cfl_max,
            )
            start = time.monotonic()
            report = ovrans.solve(
                mesh,
                case,
                run,
                steps=a.steps,
                resume=a.resume,
                family=name,
                checkpoint=100,
                scope="isolated",
            )
            print(
                name,
                model,
                "elapsed",
                round(time.monotonic() - start, 2),
                report["history"][-1],
                report["assessment"],
                flush=True,
            )
            time.sleep(2)


if __name__ == "__main__":
    main()
