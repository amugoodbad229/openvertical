"""Run the additional fixed-trip cases and keep the free-transition retry separate."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.airfoil_xfoil import DATA, PANELS, deck, sha


def attempts(spec):
    rows = [(m, r, a, spec["trip_chords"], n) for m, r, a, _, _ in spec["points"] for n in PANELS]
    return rows + [tuple(spec["retry"])]


def inputs(key):
    mach, re, angle, trip, n = key
    name = f"m{mach:.2f}_re{re}_a{angle:.2f}_x{trip:.3f}_n{n}"
    # Smaller steps at high incidence. Never accumulate a warm-up point in the polar.
    step = .5 if trip == 1 else 1.
    sign = -1 if angle < 0 else 1
    ramp = "".join(f"ALFA {sign*i*step:g}\n" for i in range(int(abs(angle)/step)+1)
                   if abs(angle)-i*step >= .4*step)
    command = deck(angle, re, trip, n, mach).replace("PACC\npolar", ramp+"PACC\npolar")
    return name, command.encode("ascii")


def protocol():
    return {f.name: sha(f) for f in (DATA / "airfoil_transfer.json", DATA / "airfoil_review.json",
            DATA / "airfoil_challenge.json", Path(__file__), ROOT / "scripts/airfoil_xfoil.py")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe", default=os.environ.get("OPENVERTICAL_XFOIL") or shutil.which("xfoil"))
    args = parser.parse_args()
    if not args.exe or not Path(args.exe).is_file():
        parser.error("Supply XFOIL 6.99 with --exe or OPENVERTICAL_XFOIL")
    exe = Path(args.exe).resolve()
    spec = json.loads((DATA / "airfoil_transfer.json").read_text())
    keys = attempts(spec)
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate conditions")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    meta = dict(sources=protocol(), executable_sha256=sha(exe), conditions=keys)
    (root / "plan.json").write_text(json.dumps(meta, indent=2))

    def solve(key):
        name, command = inputs(key)
        folder = root / name
        folder.mkdir()
        (folder / "input.txt").write_bytes(command)
        with (folder / "log.txt").open("wb") as log:
            try:
                attempt = subprocess.run([str(exe)], input=command, cwd=folder, stdout=log, timeout=60,
                                         stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                code = attempt.returncode
            except subprocess.TimeoutExpired:
                code = "timeout"
        return name, dict(exit=code, files={p.name: sha(p) for p in sorted(folder.iterdir()) if p.is_file()})

    with ThreadPoolExecutor(2) as pool:
        results = dict(pool.map(solve, keys))
    if meta["sources"] != protocol() or meta["executable_sha256"] != sha(exe):
        raise ValueError("protocol or solver changed mid-run")
    (root / "manifest.json").write_text(json.dumps(dict(plan_sha256=sha(root / "plan.json"),
                                                       results=results), indent=2))
    print(len(results), "attempts recorded")


if __name__ == "__main__":
    main()
