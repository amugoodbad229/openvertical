"""Retest three wake metrics using longer sampling. Keep the original ledger intact."""
import argparse
import json
import math
import subprocess
from pathlib import Path

import gmsh
import numpy as np
import ovair
from backend.tests.aero_benchmarks import _make_step_extruded_polygon


def run(folder, cells, passages):
    folder.mkdir(parents=True, exist_ok=False)
    device = subprocess.check_output([ovair._program(), "info"], text=True).strip()
    print(device, flush=True)
    for name, points, key, target, tol in (
        ("LBM-03b", [(-50,-50), (50,-50), (50,50), (-50,50)], "St", .129, .25),
        ("LBM-06a", [(-50,-50), (50,0), (-50,50)], "drag", 2.398, .15),
        ("LBM-10", None, "drag", 1.17, .12),
    ):
        path = folder / (name + ".step")
        if points:
            _make_step_extruded_polygon(path, points, 300.)
            case = dict(speed=1.5, area=.03, length=.1, through=True, room=(4.,8.,4.))
        else:
            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.model.occ.addCylinder(0, 0, 0, 15, 0, 0, 100)
                gmsh.model.occ.synchronize()
                gmsh.write(str(path))
            finally:
                gmsh.finalize()
            case = dict(speed=10., area=math.pi*.1**2, length=.2, room=(3.5,7.,3.5))
        result = ovair.around(str(path), **case, cells=cells, passages=passages, curved=True)
        np.savetxt(path.with_suffix(".csv"), result.pop("history"), delimiter=",",
                   header="seconds,drag,lift,side")
        result["St"] = result["frequency"] * case["length"] / case["speed"]
        result["settled"] = bool(result["settled"])
        result.update(device=device, metric=key, target=target, tolerance=tol, passages=passages,
                      requested_cells=cells, case=case, within=bool(abs(result[key]-target)<=tol*target),
                      validated=False)
        path.with_suffix(".json").write_text(json.dumps(result, indent=2, allow_nan=False, default=float))
        print(name, result[key], result["within"], result["settled"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--cells", type=int, default=2500000)
    parser.add_argument("--passages", type=int, default=120)
    args = parser.parse_args()
    run(args.folder, args.cells, args.passages)
