"""Run the fixed, subsonic NACA 0012 comparison. No reference loads enter the solves."""
import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.agent_kit import ovflow_gpu


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New run directory, never overwritten")
    path = parser.parse_args().output.resolve()
    plan = ROOT / "benchmarks/validation/ladson.json"
    spec = json.loads(plan.read_text())
    binary = ovflow_gpu.binary_path()
    if not binary:
        raise SystemExit("Build solvers/ovflow in release mode first.")
    pdf = ROOT / "benchmarks/papers_50/pdfs/P01_naca0012_ladson.pdf"
    if sha(pdf) != spec["pdf_sha256"]:
        raise SystemExit("The local reference differs from the reviewed PDF.")
    path.mkdir(parents=True, exist_ok=False)
    manifest = {
        "protocol_sha256": sha(plan), "solver_sha256": sha(binary),
        "started": datetime.now(timezone.utc).isoformat(), "platform": platform.platform(),
        "sources": {f.relative_to(ROOT).as_posix(): sha(f) for f in [
            Path(__file__).resolve(), ROOT / "backend/agent_kit/ovflow_gpu.py",
            ROOT / "solvers/ovflow/src/main.rs", ROOT / "solvers/ovflow/src/shader.wgsl",
            ROOT / "solvers/ovflow/Cargo.lock"]}, "runs": {},
    }

    def save():
        temp = path / "manifest.tmp"
        temp.write_text(json.dumps(manifest, indent=2, allow_nan=False))
        temp.replace(path / "manifest.json")

    save()
    for point in spec["points"]:
        for level, grid in enumerate(spec["grids"]):
            key = f"alpha_{point['alpha_deg']:.2f}_grid_{level}"
            folder = path / key
            if sha(binary) != manifest["solver_sha256"] or sha(plan) != manifest["protocol_sha256"]:
                raise RuntimeError("Protocol or executable changed during campaign")
            try:
                result = ovflow_gpu.solve_airfoil_gpu(
                    airfoil="0012", angle=point["alpha_deg"], mach=spec["mach"],
                    reynolds=spec["reynolds"], iters=spec["iterations"], fmg=False,
                    out_dir=folder, **grid,
                )
                manifest["runs"][key] = {name: sha(folder / name) for name in (
                    "case.json", "grid.bin", "result.json", "history.csv", "surface.csv", "state_u.bin")}
                print(key, result["gpu"], result["cells"], result["settled"], result["seconds"], flush=True)
            except (RuntimeError, OSError, ValueError) as exc:
                manifest["runs"][key] = {"failure": str(exc)}
                print(key, "failed", str(exc)[:300], flush=True)
            save()
    manifest["finished"] = datetime.now(timezone.utc).isoformat()
    save()
    if any("failure" in record for record in manifest["runs"].values()):
        raise SystemExit("One or more cases failed. The manifest retains those attempts.")


if __name__ == "__main__":
    main()
