"""Screen sensitivity to prescribed transition using the locked AeroSandbox/NeuralFoil environment."""
import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

import aerosandbox as asb
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks/validation"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compute():
    spec_path = DATA / "airfoil_development.json"
    plan = json.loads(spec_path.read_text())
    if sha(DATA / "ladson.json") != plan["baseline_sha256"]:
        raise ValueError("Different experimental targets")
    base = json.loads((DATA / "ladson.json").read_text())
    if sha(ROOT / "benchmarks/papers_50/pdfs/P01_naca0012_ladson.pdf") != base["pdf_sha256"]:
        raise ValueError("Unexpected reference source")
    profile = asb.Airfoil("naca0012")
    rows = []
    for reynolds, points in ((base["reynolds"], base["points"]), (4000000, plan["additional_points_Re4e6"])):
        angles = np.array([p["alpha_deg"] for p in points])
        for trip in plan["trip_chords"]:
            outputs = profile.get_aero_from_neuralfoil(
                alpha=angles, Re=reynolds, mach=base["mach"], n_crit=9.0,
                xtr_upper=trip, xtr_lower=trip, model_size="xxxlarge", include_360_deg_effects=False)
            for i, p in enumerate(points):
                row = {"alpha_deg": p["alpha_deg"], "reynolds": reynolds, "trip": trip}
                for field in ("CL", "CD", "Top_Xtr", "Bot_Xtr", "analysis_confidence"):
                    row[field] = float(outputs[field][i])
                for name, key in (("lift", "CL"), ("drag", "CD")):
                    row[name + "_difference"] = row[key] - p[name]
                    row[name + "_relative_pct"] = 100 * row[name + "_difference"] / p[name]
                rows.append(row)
    return {
        "role": "surrogate sensitivity only", "validated": False, "certified": False,
        "scope": "The trip input limits transition location. It does not resolve grit or tunnel walls. "
                 "Model confidence is not measurement uncertainty. Training independence is unestablished.",
        "versions": {k: version(k) for k in ("aerosandbox", "neuralfoil", "numpy")},
        "plan_sha256": sha(spec_path), "source_sha256": base["pdf_sha256"],
        "runner_sha256": sha(Path(__file__)), "lock_sha256": sha(ROOT / "envs/aero-emag/uv.lock"),
        "profile": "AeroSandbox naca0012", "model_size": "xxxlarge", "n_crit": 9.0,
        "mach": base["mach"], "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    results = compute()
    text = json.dumps(results, indent=2, allow_nan=False)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    print(len(results["rows"]), "surrogate evaluations", results["versions"])
