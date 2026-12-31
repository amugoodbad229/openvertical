"""Repeat the historical step and Ahmed-body diagnostics without CPU solver fallback."""
import argparse
import json
import os
from pathlib import Path

import ovfoam
from backend.tests.aero_benchmarks import _make_ahmed_step, _run_bfs_driver_seegmiller


def recheck(root, cases):
    if os.environ.get("OV_REQUIRE_GPU") != "1" or not ovfoam._foamwin():
        raise RuntimeError("Use aero run ovfoam with a working FoamWin installation")
    root.mkdir(parents=True, exist_ok=False)
    result = {"validated": False, "solver": str(ovfoam._foamwin()[3])}

    def save(key, data):
        result[key] = data
        (root / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False))
        print(key, data, flush=True)

    for level in (1, 2, 3):
        if f"step_{level}" not in cases:
            continue
        x, dt, gpu = _run_bfs_driver_seegmiller(root / f"step_{level}", refinement=level, steps=1200)
        if not gpu:
            raise RuntimeError("Missing GPU evidence")
        save(f"step_{level}", dict(xr_H=x, seconds=dt, within=abs(x-6.26) <= .10*6.26))
    if "ahmed" not in cases:
        return
    for angle, reference, tol in [(25, .285, .08), (35, .260, .12)]:
        step = root / f"ahmed_{angle}.step"
        _make_ahmed_step(step, float(angle))
        case = ovfoam.around(str(step), root / f"car_{angle}", speed=40., area=.112,
                             length=1.044, ground=0., half=True, fine=1., steps=400, gpu=True)
        if not case["gpu"]:
            raise RuntimeError("Missing GPU evidence")
        save(str(angle), case | {"within": abs(case["drag"]-reference) <= reference*tol})
    drop = result["25"]["drag"] - result["35"]["drag"]
    save("drop", dict(value=drop, within=abs(drop-.025) <= .8*.025))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    choices = ("step_1", "step_2", "step_3", "ahmed")
    parser.add_argument("--cases", choices=choices, nargs="+", default=choices)
    args = parser.parse_args()
    recheck(args.output.resolve(), args.cases)
