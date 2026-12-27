"""Run NASA TMR 2DN00 code verification (SU2 SA-neg, 500c) and Gregory out-of-facility XFOIL check."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/agent_kit")]
import ovflow
import ovflow_gpu
from backend.validation_evidence import audit_mesh_2d, require, sha
from scripts.airfoil_xfoil import PANELS, deck, parse
from scripts.crosscheck_airfoil import export_mesh

DATA = ROOT / "benchmarks/validation"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument("--wait", type=int, default=7200)
    parser.add_argument("--complete-failed", action="store_true",
                        help="Keep completed cases intact in an existing folder and rerun only failed/missing SU2 cases.")
    parser.add_argument("--xfoil", default=os.environ.get("OPENVERTICAL_XFOIL") or shutil.which("xfoil"))
    args = parser.parse_args()
    os.environ["PATH"] += os.pathsep + str(Path.home() / ".openvertical/toolbox/su2/bin")
    exe = shutil.which("SU2_CFD")
    require(exe, "SU2_CFD unavailable")
    require(args.xfoil and Path(args.xfoil).is_file(), "Supply XFOIL 6.99 with --xfoil or OPENVERTICAL_XFOIL")
    xfoil_exe = Path(args.xfoil).resolve()

    tmr_path = DATA / "airfoil_tmr.json"
    dev_path = DATA / "airfoil_development.json"
    low_path = DATA / "airfoil_low_mach.json"
    tmr = json.loads(tmr_path.read_text(encoding="utf-8"))
    dev = json.loads(dev_path.read_text(encoding="utf-8"))
    low = json.loads(low_path.read_text(encoding="utf-8"))
    require(tmr["parent_sha256"] == sha(dev_path) and low["parent_sha256"] == sha(dev_path), "changed parent plan")
    for name, expected_hash in tmr["references"].items():
        require(sha(DATA / "references" / name) == expected_hash, f"changed TMR reference {name}")

    recipe = dev["solver_settings"] | low["overrides"]
    root = args.output.resolve()
    if args.complete_failed and (root / "manifest.json").exists():
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        require(manifest["solver_sha256"] == sha(Path(exe)) and manifest["tmr_sha256"] == sha(tmr_path)
                and manifest["low_mach_sha256"] == sha(low_path) and manifest["dev_sha256"] == sha(dev_path),
                "incompatible existing manifest")
        manifest["sources"] = {p.relative_to(ROOT).as_posix(): sha(p) for p in (
            Path(__file__).resolve(), ROOT / "scripts/crosscheck_airfoil.py",
            ROOT / "scripts/airfoil_xfoil.py", Path(ovflow.__file__), Path(ovflow_gpu.__file__))}
        manifest["threads"] = args.threads
        manifest["jobs"] = args.jobs
    else:
        root.mkdir(parents=True, exist_ok=False)
        manifest = dict(
            started=datetime.now(timezone.utc).isoformat(),
            platform=platform.platform(),
            solver_sha256=sha(Path(exe)),
            xfoil_sha256=sha(xfoil_exe),
            tmr_sha256=sha(tmr_path),
            low_mach_sha256=sha(low_path),
            dev_sha256=sha(dev_path),
            threads=args.threads,
            jobs=args.jobs,
            sources={p.relative_to(ROOT).as_posix(): sha(p) for p in (
                Path(__file__).resolve(), ROOT / "scripts/crosscheck_airfoil.py",
                ROOT / "scripts/airfoil_xfoil.py", Path(ovflow.__file__), Path(ovflow_gpu.__file__))},
            su2_cases={},
            gregory_xfoil={},
        )

    # 3 grids at alpha=0 and alpha=10 with 500c farfield, plus 1 fine grid at alpha=10 with 40c farfield.
    su2_specs = [
        (10.0, 2, tmr["farfield_chords"]),
        (10.0, 2, tmr["farfield_sensitivity_chords"]),
        (0.0, 2, tmr["farfield_chords"]),
        (10.0, 1, tmr["farfield_chords"]),
        (0.0, 1, tmr["farfield_chords"]),
        (10.0, 0, tmr["farfield_chords"]),
        (0.0, 0, tmr["farfield_chords"]),
    ]

    def save():
        tmp = root / "manifest.tmp"
        tmp.write_text(json.dumps(manifest, indent=2, allow_nan=False))
        tmp.replace(root / "manifest.json")

    def run_su2(angle, level, farfield):
        tag = f"alpha_{angle:.1f}_grid_{level}_far{int(farfield)}"
        folder = root / tag
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir()
        grid = tmr["grids"][level]
        up, lo = ovflow_gpu.naca4_closed("0012", n_side=grid["n_side"])
        pts, ni, nj, start_wall, _ = ovflow_gpu.build_airfoil_cgrid(
            up, lo, n_wake=grid["n_wake"], nj=grid["nj"],
            farfield=float(farfield), dy_wall=grid["dy_wall"], shock_control=False,
        )
        quality = audit_mesh_2d(pts)
        require(quality["passed"], f"invalid mesh {quality}")
        pts.astype("<f8").tofile(folder / "grid.bin")
        export_mesh(folder / "grid.bin", folder / "mesh.su2",
                    dict(ni=ni, nj=nj, i_wall_start=start_wall))
        result = ovflow.solve(
            folder / "mesh.su2", folder, mach=tmr["mach"], angle=angle,
            threads=args.threads, wait=args.wait, REYNOLDS_NUMBER=tmr["reynolds"], **recipe,
        )
        (folder / "result.json").write_text(json.dumps(result, allow_nan=False, indent=2))
        print(tag, result["steps"], result["seconds"], round(result["lift"], 6), round(result["drag"], 6), flush=True)
        return {name: sha(folder / name) for name in (
            "flow.cfg", "grid.bin", "mesh.su2", "history.csv",
            "surface.csv", "restart.csv", "log.txt", "result.json")}

    save()
    todo_specs = [
        (a, lvl, far) for a, lvl, far in su2_specs
        if not (args.complete_failed
                and f"alpha_{a:.1f}_grid_{lvl}_far{int(far)}" in manifest["su2_cases"]
                and "failure" not in manifest["su2_cases"][f"alpha_{a:.1f}_grid_{lvl}_far{int(far)}"])
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        pending = {pool.submit(run_su2, a, lvl, far): f"alpha_{a:.1f}_grid_{lvl}_far{int(far)}"
                   for a, lvl, far in todo_specs}
        for job in as_completed(pending):
            key = pending[job]
            try:
                manifest["su2_cases"][key] = job.result()
            except Exception as exc:
                manifest["su2_cases"][key] = {"failure": str(exc)}
                print(key, str(exc)[:280], flush=True)
            save()

    # Out-of-facility XFOIL check against Gregory & O'Reilly (1970, NPL UK)
    greg = tmr["gregory_out_of_facility"]
    xf_root = root / "gregory_xfoil"
    if not (args.complete_failed and len(manifest.get("gregory_xfoil", {})) == len(greg["points"]) * len(PANELS)):
        if xf_root.exists():
            shutil.rmtree(xf_root)
        xf_root.mkdir()
        for angle, _ in greg["points"]:
            for n in PANELS:
                key = f"m{greg['mach']:.2f}_re{greg['reynolds']}_a{angle:.2f}_x{greg['trip_chords']:.3f}_n{n}"
                d = xf_root / key
                d.mkdir()
                ramp = "".join(f"ALFA {i}\n" for i in range(0, int(angle)) if angle - i >= 0.4)
                cmd = deck(angle, greg["reynolds"], greg["trip_chords"], n, greg["mach"]).replace(
                    "PACC\npolar", ramp + "PACC\npolar").encode("ascii")
                (d / "input.txt").write_bytes(cmd)
                rec = dict(id=key, mach=greg["mach"], reynolds=greg["reynolds"],
                           alpha_deg=angle, trip=greg["trip_chords"], nodes=n)
                try:
                    proc = subprocess.run([str(xfoil_exe)], input=cmd, cwd=d, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, timeout=45,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    (d / "log.txt").write_bytes(proc.stdout)
                    if proc.returncode:
                        raise ValueError(f"exit {proc.returncode}")
                    log = proc.stdout.decode("ascii", "replace")
                    before, sep, final = log.rpartition("Polar accumulation enabled")
                    if not sep:
                        raise ValueError("Missing start of polar")
                    rec["startup_warnings"] = before.lower().count("convergence failed")
                    count = "\n".join(s for s in before.splitlines() if "Number of panel nodes" in s)
                    rec.update(parse(count + "\n" + final, (d / "polar.txt").read_text(),
                                     angle, greg["reynolds"], greg["trip_chords"], n, greg["mach"]))
                except Exception as exc:
                    rec["failure"] = str(exc)
                rec["files"] = {p.name: sha(p) for p in sorted(d.iterdir()) if p.is_file()}
                manifest["gregory_xfoil"][key] = rec
    manifest["finished"] = datetime.now(timezone.utc).isoformat()
    save()
    if any("failure" in r for r in manifest["su2_cases"].values()):
        raise SystemExit("Some SU2 TMR cases failed.")
    print("TMR verification & Gregory XFOIL check complete.", flush=True)


if __name__ == "__main__":
    main()
