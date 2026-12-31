"""Evaluate the wall traction operator on prescribed laminar velocity fields.

This is a spatial operator check. The state is never advanced and the test
does not check a turbulence closure or convergence of a flow solution.
"""

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
import ovmesh3d
import ovrans


def column(n):
    """Unit-area wall at y=0, n cells normal to the wall."""
    points = np.array([
        (x, j / n, z) for j in range(n + 1)
        for x, z in ((0, 0), (1, 0), (1, 1), (0, 1))
    ])
    cells = np.arange(8)[None, :] + 4 * np.arange(n)[:, None]
    sides = np.vstack([cells[:, f] for f in ovmesh3d.FACES["hexahedron"][2:]])
    bounds = {
        "plate": [cells[:1, :4]],
        "far": [sides, cells[-1:, 4:]],
    }
    return ovmesh3d.prepare(points, [("hexahedron", cells)], bounds, ["plate"], ["plate"])


def traction(n):
    mesh = column(n)
    c = ovrans.Case(mach=0.5, alpha=0, reynolds=1e4, area=1, model="laminar", precision="double")
    q = np.tile(c.free(), (n, 1))
    y = mesh["x"][:, 1]
    # Two tangential components with opposite signs exercise the stress tensor.
    velocity = c.mach * np.array([0.8, 0.0, -0.6])
    mu = c.mach / c.reynolds
    result = {"cells": n, "wall_distance": float(y[0])}
    for name, shape, derivative in (("linear", y, 1), ("quadratic", y * (2 - y), 2)):
        q[:, 1:4] = shape[:, None] * velocity
        q[:, 4] = 2.5 / 1.4 + 0.5 * np.sum(q[:, 1:4] ** 2, axis=1)
        gpu = ovrans.GPU(mesh, c, q)
        gpu.evaluate()
        gpu.copy(gpu.host, gpu.mon)
        result["device"] = gpu.device.name
        measured = gpu.host[:, [0, 2]].sum(axis=0)
        expected = mu * derivative * velocity[[0, 2]]
        error = float(np.max(np.abs(measured / expected - 1)))
        result[name] = {
            "traction_xz": measured.tolist(),
            "exact_xz": expected.tolist(),
            "relative_error": error,
        }
    return result


def check():
    rows = [traction(n) for n in (8, 16, 32, 64)]
    errors = np.array([row["quadratic"]["relative_error"] for row in rows])
    orders = np.log2(errors[:-1] / errors[1:])
    # The current wall term is a one-sided difference at half-cell spacing.
    # For 2y-y² the exact relative truncation error is h/4.
    passed = (
        all(row["linear"]["relative_error"] < 1e-10 for row in rows)
        and np.allclose(errors, [0.25 / row["cells"] for row in rows], rtol=1e-8, atol=0)
        and np.allclose(orders, 1, rtol=1e-8, atol=0)
    )
    return {"passed": bool(passed), "grids": rows, "observed_wall_orders": orders.tolist()}


if __name__ == "__main__":
    report = check()
    output = json.dumps(report, indent=2, allow_nan=False)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(output + "\n", encoding="utf-8")
    print(output)
    if not report["passed"]:
        raise SystemExit("Wall-traction regression failed")
