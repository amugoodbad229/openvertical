"""Run the historical XFOIL 6.99 baseline at three panel counts, keeping all attempts."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "benchmarks/validation"
PANELS = (120, 180, 270)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deck(alpha, reynolds, trip, nodes, mach):
    return (f"PLOP\nG\n\nNACA 0012\nPPAR\nN {nodes}\n\n\nOPER\nVISC {reynolds}\nMACH {mach}\n"
            f"ITER 300\nVPAR\nXTR {trip} {trip}\nN 9\n\nPACC\npolar.txt\n\nALFA {alpha}\nPACC\n\nQUIT\n")


def parse(log, polar, alpha, reynolds, trip, nodes, mach):
    counts = re.findall(r"Number of panel nodes\s+(\d+)", log)
    trips = re.search(r"xtrf\s*=\s*([.\d]+)\s*\(top\)\s*([.\d]+)", polar)
    conditions = re.search(r"Mach\s*=\s*([.\d]+)\s+Re\s*=\s*([.\d]+)\s*e\s*(\d+)\s+Ncrit\s*=\s*([.\d]+)", polar)
    rms = re.findall(r"\brms:\s*(\S+)", log)
    if not (counts and int(counts[-1]) == nodes and "Version 6.99" in polar and "NACA 0012" in polar
            and trips and all(float(v) == trip for v in trips.groups())
            and conditions and float(conditions[1]) == mach and float(conditions[4]) == 9
            and float(conditions[2]) * 10**int(conditions[3]) == reynolds):
        raise ValueError("Wrong XFOIL version, panels, geometry, transition or flow settings")
    values = [r.split() for r in polar.splitlines() if re.match(r"^\s*[-+]?\d+\.\d+\s+", r)]
    # MRCHDU warnings can occur during initialization even when VISCAL later
    # converges. Keep those warnings visible and require a saved polar point.
    warnings = [line.strip() for line in log.splitlines() if "convergence failed" in line.lower()]
    if (len(values) != 1 or len(values[0]) != 7 or not rms
            or any(not line.startswith("MRCHDU:") for line in warnings)
            or log.count("Point written to save file") != 1):
        raise ValueError("Missing, duplicate or unconverged XFOIL point")
    angle, cl, cd, _, _, top, bottom = map(float, values[0])
    residual = float(rms[-1])
    if not (all(math.isfinite(float(v)) for v in values[0]) and angle == alpha and cd > 0
            and 0 <= residual < 1e-4 and 0 <= top <= trip + .0001 and 0 <= bottom <= trip + .0001):
        raise ValueError("Invalid XFOIL polar, transition or final residual")
    return dict(CL=cl, CD=cd, Top_Xtr=top, Bot_Xtr=bottom, rms=residual, warnings=warnings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--exe", default=os.environ.get("OPENVERTICAL_XFOIL") or shutil.which("xfoil"))
    args = parser.parse_args()
    if not args.exe or not Path(args.exe).is_file():
        parser.error("Supply a local XFOIL 6.99 executable with --exe")
    exe = Path(args.exe).resolve()
    folder = args.folder.resolve()
    plan = DATA / "airfoil_development.json"
    spec = json.loads(plan.read_text())
    base = json.loads((DATA / "ladson.json").read_text())
    if sha(DATA / "ladson.json") != spec["baseline_sha256"]:
        raise ValueError("Different baseline")
    cases = [(p["alpha_deg"], re_num, x, n, base["mach"])
             for re_num, points in ((base["reynolds"], base["points"]), (4000000, spec["additional_points_Re4e6"]))
             for p in points for x in spec["trip_chords"] for n in PANELS]
    folder.mkdir(parents=True, exist_ok=False)
    report = {"role": "historical panel-method comparison", "validated": False, "certified": False,
              "runner_sha256": sha(Path(__file__)), "plan_sha256": sha(plan),
              "executable_sha256": sha(exe), "panels": list(PANELS), "cases": []}
    (folder / "plan.json").write_text(json.dumps(report | {"cases": cases}, indent=2))

    def run(case):
        alpha, re_num, trip, n, mach = case
        root = folder / f"re{re_num}_a{alpha:.2f}_x{trip:.3f}_n{n}"
        root.mkdir()
        record = dict(id=root.name, alpha_deg=alpha, reynolds=re_num, trip=trip, nodes=n)
        lines = deck(*case).encode("ascii")
        (root / "input.txt").write_bytes(lines)
        try:
            proc = subprocess.run([str(exe)], cwd=root, input=lines, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            (root / "log.txt").write_bytes(proc.stdout)
            if proc.returncode:
                raise ValueError(f"XFOIL exit status {proc.returncode}")
            record.update(parse(proc.stdout.decode("ascii", "replace"), (root / "polar.txt").read_text(), *case))
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            record["failure"] = str(exc)
        record["files"] = {p.name: sha(p) for p in sorted(root.iterdir()) if p.is_file()}
        return record

    with ThreadPoolExecutor(2) as pool:
        report["cases"] = list(pool.map(run, cases))
    (folder / "manifest.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    print(len(cases), "attempts,", sum("failure" in r for r in report["cases"]), "failures")


if __name__ == "__main__":
    main()
