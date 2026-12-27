"""Run an additional Mach 0.15 comparison and a warm-start check at Mach 0.30."""
import argparse
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from airfoil_xfoil import DATA, PANELS, deck, parse, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe", default=os.environ.get("OPENVERTICAL_XFOIL") or shutil.which("xfoil"))
    args = parser.parse_args()
    if not args.exe or not Path(args.exe).is_file():
        parser.error("Set OPENVERTICAL_XFOIL or use --exe with XFOIL 6.99")
    exe = Path(args.exe).resolve()
    source = DATA / "airfoil_challenge.json"
    spec = json.loads(source.read_text())
    base = json.loads((DATA / "ladson.json").read_text())
    dev = json.loads((DATA / "airfoil_development.json").read_text())
    if sha(DATA.parents[1] / "benchmarks/papers_50/pdfs/P01_naca0012_ladson.pdf") != base["pdf_sha256"]:
        raise ValueError("Different source document")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    cases = [(angle, re_num, spec["trip_chords"], n, spec["mach"])
             for re_num, angle, _, _ in spec["points"] for n in PANELS]
    cases += [(p["alpha_deg"], re_num, x, n, base["mach"])
              for re_num, points in ((base["reynolds"], base["points"]), (4000000, dev["additional_points_Re4e6"]))
              for p in points for x in dev["trip_chords"] for n in PANELS]
    meta = {"challenge_sha256": sha(source), "runner_sha256": sha(Path(__file__)),
            "parser_sha256": sha(Path(__file__).with_name("airfoil_xfoil.py")),
            "plan_sha256": sha(DATA / "airfoil_development.json"),
            "executable_sha256": sha(exe), "role": "screening only", "validated": False, "certified": False}
    (root / "plan.json").write_text(json.dumps(meta | {"cases": cases}, indent=2))

    def run(case):
        alpha, re_num, trip, n, mach = case
        dest = root / f"m{mach:.2f}_re{re_num}_a{alpha:.2f}_x{trip:.3f}_n{n}"
        dest.mkdir()
        # Sequential solutions carry the boundary layer forward. Only the final
        # angle enters the polar. All initialization warnings remain in the log.
        warmup = "".join(f"ALFA {a}\n" for a in range(0, int(alpha), 2) if alpha-a >= 1)
        input_bytes = deck(*case).replace("PACC\npolar", warmup+"PACC\npolar").encode("ascii")
        (dest / "input.txt").write_bytes(input_bytes)
        result = dict(id=dest.name, alpha_deg=alpha, reynolds=re_num, trip=trip, nodes=n, mach=mach)
        try:
            proc = subprocess.run([str(exe)], input=input_bytes, cwd=dest, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=45,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            (dest / "log.txt").write_bytes(proc.stdout)
            if proc.returncode:
                raise ValueError(f"exit {proc.returncode}")
            log = proc.stdout.decode("ascii", "replace")
            before, sep, final = log.rpartition("Polar accumulation enabled")
            if not sep:
                raise ValueError("Missing start of polar")
            result["startup_warnings"] = sum("convergence failed" in s.lower() for s in before.splitlines())
            selection = "\n".join(s for s in before.splitlines() if "Number of panel nodes" in s)
            result.update(parse(selection+"\n"+final, (dest / "polar.txt").read_text(), *case))
        except (OSError, ValueError, subprocess.TimeoutExpired) as err:
            result["failure"] = str(err)
        result["files"] = {p.name: sha(p) for p in sorted(dest.iterdir()) if p.is_file()}
        return result

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, cases))
    (root / "manifest.json").write_text(json.dumps(meta | {"cases": results}, indent=2, allow_nan=False))
    print(len(cases), "attempts,", sum("failure" in r for r in results), "failures")


if __name__ == "__main__":
    main()
