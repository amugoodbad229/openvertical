"""Append an independently retained, stricter SU2 run to an existing development case."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend/agent_kit")]
import ovflow
from backend.validation_evidence import require, sha

OVERRIDES = dict(RESTART_SOL="YES", READ_BINARY_RESTART="NO", SOLUTION_FILENAME="seed",
                 ITER="1000", OUTPUT_WRT_FREQ="1000", CONV_RESIDUAL_MINVAL="-15")


def configuration(original):
    lines = dict(tuple(v.strip() for v in s.split("=", 1)) for s in original.splitlines() if "=" in s)
    return "".join(f"{k}= {v}\n" for k, v in (lines | OVERRIDES).items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    src, dest = args.original.resolve(), args.output.resolve()
    os.environ["PATH"] += os.pathsep + str(Path.home() / ".openvertical/toolbox/su2/bin")
    exe = Path(shutil.which("SU2_CFD") or "SU2_CFD")
    old = json.loads((src.parent / "manifest.json").read_text())
    files = old["cases"][src.name]
    require(sha(exe) == old["solver_sha256"] and all(sha(src/k) == h for k, h in files.items()),
            "inconsistent source files")
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(src / "restart.csv", dest / "seed.csv")
    shutil.copyfile(src / "mesh.su2", dest / "mesh.su2")
    (dest / "flow.cfg").write_text(configuration((src / "flow.cfg").read_text()))
    plan = dict(parent=src.name, original=files, solver_sha256=old["solver_sha256"],
                runner_sha256=sha(Path(__file__)), overrides=OVERRIDES)
    (dest / "plan.json").write_text(json.dumps(plan, indent=2))
    start = time.monotonic()
    with (dest / "log.txt").open("w") as stream:
        subprocess.run([str(exe), "-t", "3", "flow.cfg"], cwd=dest, stdout=stream,
                       stderr=subprocess.STDOUT, timeout=1200, check=True)
    rows = ovflow.history(dest)
    result = dict(seconds=round(time.monotonic()-start, 1), steps=len(rows), settled=ovflow._settled(dest),
                  lift=rows[-1]["CL"], drag=rows[-1]["CD"], y_plus=max(r["Y_Plus"] for r in ovflow.surface(dest)))
    (dest / "result.json").write_text(json.dumps(result, allow_nan=False, indent=2))
    hashes = {p.name: sha(p) for p in sorted(dest.iterdir()) if p.is_file()}
    (dest / "manifest.json").write_text(json.dumps(hashes, indent=2))
    print(src.name, result)


if __name__ == "__main__":
    main()
