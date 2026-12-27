"""Re-use the NACA 0012 study grids with the independent local SU2 executable."""
import argparse
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/agent_kit")]
import ovflow
from backend.validation_evidence import review_airfoil, sha


def export_mesh(source, target, cfg):
    ni, nj = cfg["ni"], cfg["nj"]
    wall = cfg["i_wall_start"]
    pts = np.fromfile(source, dtype="<f8").reshape(ni + 1, nj + 1, 2)
    if not np.array_equal(pts[:wall+1, 0], pts[::-1][:wall+1, 0]):
        raise ValueError("C-grid wake seam does not coincide")
    # Both sides of the downstream cut are interior fluid. Weld the equal
    # coordinates, including the trailing edge, before writing SU2 quads.
    keep = np.ones((ni+1, nj+1), dtype=bool)
    keep[ni-wall:, 0] = False
    ids = np.zeros(keep.shape, dtype=int)
    ids[keep] = np.arange(keep.sum())
    ids[ni-wall:, 0] = ids[:wall+1, 0][::-1]
    with target.open("w", encoding="ascii") as f:
        f.write(f"NDIME= 2\nNELEM= {ni*nj}\n")
        for i in range(ni):
            for j in range(nj):
                f.write(f"9 {ids[i,j]} {ids[i+1,j]} {ids[i+1,j+1]} {ids[i,j+1]} {i*nj+j}\n")
        f.write(f"NPOIN= {keep.sum()}\n")
        for k, (x, y) in enumerate(pts[keep]):
            f.write(f"{x:.17g} {y:.17g} {k}\n")
        f.write("NMARK= 2\n")
        for tag, chain in [("wall", ids[wall:ni-wall+1, 0]),
                           ("far", np.concatenate([ids[-1, :-1], ids[::-1, -1], ids[0, -2::-1]]))]:
            f.write(f"MARKER_TAG= {tag}\nMARKER_ELEMS= {len(chain)-1}\n")
            for a, b in zip(chain, chain[1:]):
                f.write(f"3 {a} {b}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gpu_run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    args = parser.parse_args()
    if not shutil.which("SU2_CFD"):
        os.environ["PATH"] += os.pathsep + str(Path.home() / ".openvertical/toolbox/su2/bin")
    exe = shutil.which("SU2_CFD")
    if not exe:
        raise SystemExit("SU2_CFD unavailable")
    protocol = ROOT / "benchmarks/validation/ladson.json"
    study = review_airfoil(args.gpu_run, protocol)
    args.output.mkdir(parents=True, exist_ok=False)
    metadata = {"solver_sha256": sha(Path(exe)), "protocol_sha256": sha(protocol),
                "gpu_manifest_sha256": study["manifest_sha256"], "runner_sha256": sha(Path(__file__)),
                "interface_sha256": sha(Path(ovflow.__file__)), "cases": {}}

    def run(key):
        source = args.gpu_run / key
        cfg = json.loads((source / "case.json").read_text())
        folder = args.output / key
        folder.mkdir()
        mesh = folder / "mesh.su2"
        export_mesh(source / "grid.bin", mesh, cfg)
        try:
            result = ovflow.solve(
                mesh, folder, mach=cfg["mach"], angle=cfg["angle_deg"], threads=3, wait=480,
                INIT_OPTION="REYNOLDS", REYNOLDS_NUMBER=cfg["reynolds"], REYNOLDS_LENGTH=1.0,
                ITER=1200, CONV_FIELD="RMS_DENSITY", CONV_RESIDUAL_MINVAL=-12,
                OUTPUT_WRT_FREQ=1200, SLOPE_LIMITER_FLOW="NONE",
            )
            (folder / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False))
            print(key, result["steps"], result["seconds"], flush=True)
            return {f: sha(folder / f) for f in ("flow.cfg", "mesh.su2", "history.csv", "result.json", "surface.csv")}
        except (RuntimeError, OSError, ValueError) as exc:
            print(key, str(exc)[:250], flush=True)
            return {"failure": str(exc)}

    keys = list(json.loads((args.gpu_run / "manifest.json").read_text())["runs"])
    first = metadata["cases"][keys[0]] = run(keys[0])
    if "failure" in first:
        raise SystemExit(first["failure"])
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for key, record in zip(keys[1:], pool.map(run, keys[1:])):
            metadata["cases"][key] = record
            (args.output / "manifest.json").write_text(json.dumps(metadata, indent=2))
    if any("failure" in r for r in metadata["cases"].values()):
        raise SystemExit("See manifest for failed runs")


if __name__ == "__main__":
    main()
