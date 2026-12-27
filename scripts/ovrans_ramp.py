"""Independent extruded shock benchmark for the actual 3D finite-volume path."""

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
import ovmesh3d
import ovrans


def ramp(n):
    # Flow along x. y is the ramp normal before turning. Symmetry caps in z.
    def node(i, j, k):
        return (k * (n + 1) + j) * (n + 1) + i

    x = np.linspace(-0.25, 1, n + 1)
    slope = math.tan(math.radians(10))
    points = np.array(
        [
            (s, (y := max(s, 0) * slope) + (1 - y) * j / n, k * 1.25 / n)
            for k in (0, 1)
            for j in range(n + 1)
            for s in x
        ]
    )
    cells = []
    sides = []
    wall = []
    far = []
    for j in range(n):
        for i in range(n):
            a, b, c, d = [
                node(i + u, j + v, 0) for u, v in [(0, 0), (1, 0), (1, 1), (0, 1)]
            ]
            e, f, g, h = [t + (n + 1) ** 2 for t in (a, b, c, d)]
            cells.append([a, b, c, d, e, f, g, h])
            sides.extend([[a, b, c, d], [e, f, g, h]])
            if j == 0:
                wall.append([a, b, f, e])
            if j == n - 1:
                far.append([d, c, g, h])
            if i == 0:
                far.append([a, d, h, e])
            if i == n - 1:
                far.append([b, c, g, f])
    return ovmesh3d.prepare(
        points,
        [("hexahedron", np.array(cells))],
        {"far": [np.array(far)], "wall": [np.array(wall)], "sym": [np.array(sides)]},
        ["wall"],
        ["wall"],
        symmetry=["sym"],
    )


def exact():
    gamma = 1.4

    def f(beta):
        return 2 / math.tan(beta) * (4 * math.sin(beta) ** 2 - 1) / (
            4 * (gamma + math.cos(2 * beta)) + 2
        ) - math.tan(math.radians(10))

    beta = brentq(f, math.pi / 6, math.pi / 3)
    return 4 * (4 * math.sin(beta) ** 2 - 1) / ((gamma + 1) * 4)


def failures(records):
    """An accurate median pressure alone cannot establish a steady solution."""
    failed = []
    if not abs(records[-1]["error_pct"]) < 3:
        failed.append("fine-grid pressure error")
    for row in records:
        if row["limited"]:
            failed.append(f"n={row['n']} positivity backtracks")
        if not row["converged"]:
            failed.append(f"n={row['n']} unconverged ({', '.join(row['failed_checks'])})")
        if row["pressure_review"]:
            failed.append(f"n={row['n']} pressure anomaly")
    return failed


def main(folder, *, extended=False):
    records = []
    sizes = (30, 45, 50, 65, 80) if extended else (30, 45, 65)
    for n in sizes:
        m = ramp(n)
        path = folder / str(n)
        case = ovrans.Case(2.0, 0.0, 1e5, 1.0, "euler", cfl=1.2)
        r = ovrans.solve(
            m,
            case,
            path,
            steps=30 * n,
            checkpoint=500,
            scope="benchmark",
            family="ramp",
        )
        with np.load(path / "state.npz") as z:
            q = z["state"][:n]
        p = 0.4 * (q[:, 4] - 0.5 * (q[:, 1:4] ** 2).sum(1) / q[:, 0])
        x = m["x"][:n, 0]
        cp = float(np.median((p[(x > 0.3) & (x < 0.8)] - 1 / 1.4) / 2))
        records.append(
            {
                "n": n,
                "cp": cp,
                "exact": exact(),
                "error_pct": 100 * (cp / exact() - 1),
                "residual": r["history"][-1]["residual"],
                "limited": r["history"][-1]["limited_updates"],
                "residual_ratio": r["assessment"]["residual_ratio"],
                "max_mass_imbalance": max(s["mass_imbalance"] for s in r["history"][-20:]),
                "converged": r["assessment"]["converged"],
                "failed_checks": [k for k, ok in r["assessment"]["gates"].items() if not ok],
                "pressure_review": r["post_update_pressure"]["requires_review"],
            }
        )
        print(records[-1], flush=True)
    (folder / "shock.json").write_text(json.dumps(records, indent=2))
    failed = failures(records)
    if extended and not abs(next(x for x in records if x["n"] == 65)["error_pct"]) < 3:
        failed.append("original n=65 pressure error")
    if failed:
        raise RuntimeError("Shock benchmark failed: " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT / "runs" / "run_ovrans_ramp")
    parser.add_argument("--extended", action="store_true", help="Also check grids of 50 and 80")
    args = parser.parse_args()
    main(args.folder, extended=args.extended)
