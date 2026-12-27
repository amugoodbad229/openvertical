"""Run the CPU NACA 0012 development comparison on new wall-resolved meshes."""
import argparse
import json
import os
import platform
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/agent_kit")]
from scripts.crosscheck_airfoil import export_mesh
from backend.validation_evidence import audit_mesh_2d, require, sha
import ovflow
import ovflow_gpu

DATA = ROOT / "benchmarks/validation"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--refine", action="store_true", help="Also solve the two finer grids at 2.06 degrees")
    parser.add_argument("--refine-all", action="store_true", help="Solve all three grids at every angle")
    parser.add_argument("--low-mach", action="store_true", help="Use the subsonic follow-up settings")
    args = parser.parse_args()
    os.environ["PATH"] += os.pathsep + str(Path.home() / ".openvertical/toolbox/su2/bin")
    exe = shutil.which("SU2_CFD")
    require(exe, "SU2_CFD unavailable")
    plan = DATA / "airfoil_development.json"
    spec = json.loads(plan.read_text())
    if args.low_mach:
        plan = DATA / "airfoil_low_mach.json"
        change = json.loads(plan.read_text())
        require(change["parent_sha256"] == sha(DATA / "airfoil_development.json"), "changed parent plan")
        spec["solver_settings"].update(change["overrides"])
    base = json.loads((DATA / "ladson.json").read_text())
    require(sha(DATA / "ladson.json") == spec["baseline_sha256"], "baseline changed")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    recipe = spec["solver_settings"]
    if args.refine_all:
        # Schedule finest grids and highest angles first to minimize parallel tail latency.
        cases = [(angle, i) for i in (2, 1, 0) for angle in reversed(spec["angles"])]
    else:
        cases = [(angle, 0) for angle in spec["angles"]]
        if args.refine:
            cases = [(spec["refinement_angle"], i) for i in (2, 1)] + cases
    start = datetime.now(timezone.utc).isoformat()
    manifest = dict(started=start, platform=platform.platform(), solver_sha256=sha(Path(exe)),
                    plan_sha256=sha(plan), threads=3, jobs=args.jobs, refine=args.refine or args.refine_all,
                    refine_all=args.refine_all,
                    sources={p.relative_to(ROOT).as_posix(): sha(p) for p in (
                        Path(__file__).resolve(), ROOT / "scripts/crosscheck_airfoil.py",
                        Path(ovflow.__file__), Path(ovflow_gpu.__file__))}, cases={})

    def save():
        tmp = root / "manifest.tmp"
        tmp.write_text(json.dumps(manifest, indent=2, allow_nan=False))
        tmp.replace(root / "manifest.json")

    def run(angle, level):
        folder = root / f"alpha_{angle:.2f}_grid_{level}"
        folder.mkdir()
        require(sha(plan) == manifest["plan_sha256"] and sha(Path(exe)) == manifest["solver_sha256"],
                "changed plan or executable")
        grid = base["grids"][level]
        up, lo = ovflow_gpu.naca4_closed("0012", n_side=grid["n_side"])
        pts, ni, nj, start_wall, _ = ovflow_gpu.build_airfoil_cgrid(
            up, lo, n_wake=grid["n_wake"], nj=grid["nj"], farfield=40.,
            dy_wall=spec["first_spacing_chords"][level], shock_control=False)
        quality = audit_mesh_2d(pts)
        require(quality["passed"], f"invalid mesh {quality}")
        pts.astype("<f8").tofile(folder / "grid.bin")
        export_mesh(folder / "grid.bin", folder / "mesh.su2",
                    dict(ni=ni, nj=nj, i_wall_start=start_wall))
        result = ovflow.solve(folder / "mesh.su2", folder, mach=base["mach"], angle=angle,
                              threads=3, wait=3600, REYNOLDS_NUMBER=base["reynolds"], **recipe)
        (folder / "result.json").write_text(json.dumps(result, allow_nan=False, indent=2))
        print(folder.name, result["steps"], result["seconds"], flush=True)
        return {name: sha(folder / name) for name in ("flow.cfg", "grid.bin", "mesh.su2",
                "history.csv", "surface.csv", "restart.csv", "log.txt", "result.json")}

    save()
    with ThreadPoolExecutor(args.jobs) as pool:
        pending = {pool.submit(run, a, i): f"alpha_{a:.2f}_grid_{i}" for a, i in cases}
        for job in as_completed(pending):
            key = pending[job]
            try:
                manifest["cases"][key] = job.result()
            except Exception as exc:
                manifest["cases"][key] = {"failure": str(exc)}
                print(key, str(exc)[:280], flush=True)
            save()
    manifest["finished"] = datetime.now(timezone.utc).isoformat()
    save()
    if any("failure" in record for record in manifest["cases"].values()):
        raise SystemExit("Some cases failed. See the retained evidence.")


if __name__ == "__main__":
    main()
