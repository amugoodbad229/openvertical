"""Check XLB against OpenVertical's historical LBM-01 benchmark at Re = 1600.

The peak time and energy loss limits match backend/tests/aero_benchmarks.py.
Run this periodic case separately from the wind tunnel.
"""

import json
import math
from pathlib import Path

import numpy as np
import warp as wp

DEST = Path(__file__).resolve().parents[2] / "runs" / "run_xlb_wing"
wp.config.kernel_cache_dir = str(DEST / "warp-periodic")

import xlb
from xlb.grid import grid_factory
from xlb.helper import initialize_eq
from xlb.operator.macroscopic import Macroscopic
from xlb.operator.stepper import IncompressibleNavierStokesStepper


def decay(n, lattice, precision, backend):
    speed = 0.05
    length = n / math.tau
    omega = 1 / (0.5 + 3 * speed * length / 1600)
    grid = grid_factory((n, n, n), compute_backend=backend)
    stepper = IncompressibleNavierStokesStepper(grid=grid, boundary_conditions=[], collision_type="KBC")
    f, other, mask, missing = stepper.prepare_fields()
    axis = ((np.arange(n) + 0.5) / length).astype(np.float32)
    x, y, z = np.meshgrid(axis, axis, axis, indexing="ij", sparse=True)
    u = np.zeros((3, n, n, n), np.float32)
    u[0] = speed * np.sin(x) * np.cos(y) * np.cos(z)
    u[1] = -speed * np.cos(x) * np.sin(y) * np.cos(z)
    r = 1 + 3 * speed**2 / 16 * (np.cos(2 * x) + np.cos(2 * y)) * (np.cos(2 * z) + 2)
    rho, velocity = wp.array(r[None]), wp.array(u)
    f = initialize_eq(f, grid, lattice, precision, backend, rho=rho, u=velocity)
    mac = Macroscopic()
    time, energy = [], []
    interval = int(0.1 * length / speed)
    for i in range(int(11 * length / speed) + 1):
        if i % interval == 0:
            mac(f, rho, velocity)
            v = velocity.numpy()
            kinetic = rho.numpy()[0] * (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) * 0.5
            energy.append(float(kinetic.mean(dtype=float) / speed**2))
            time.append(i * speed / length)
        f, other = stepper(f, other, mask, missing, omega, i)
        f, other = other, f
    if not np.isfinite(energy).all() or abs(energy[0] - 0.125) > 1e-5:
        raise ValueError("Invalid Taylor–Green energy history")
    loss = -np.gradient(energy, time)
    peak = int(np.argmax(loss[2:-2])) + 2
    return {
        "side": n,
        "peak_time": time[peak],
        "peak_loss": float(loss[peak]),
        "time_within_5pct": abs(time[peak] / 9.0 - 1) <= 0.05,
        "loss_within_5pct": bool(abs(loss[peak] / 0.0127 - 1) <= 0.05),
        "time": time,
        "energy": energy,
    }


if __name__ == "__main__":
    DEST.mkdir(parents=True, exist_ok=True)
    precision, backend = xlb.PrecisionPolicy.FP32FP32, xlb.ComputeBackend.WARP
    lattice = xlb.velocity_set.D3Q27(precision_policy=precision, compute_backend=backend)
    xlb.init(velocity_set=lattice, default_backend=backend, default_precision_policy=precision)
    results = []
    for size in (96, 128, 160):
        row = decay(size, lattice, precision, backend)
        print({k: v for k, v in row.items() if k not in ("time", "energy")}, flush=True)
        results.append(row)
    (DEST / "taylor_green.json").write_text(json.dumps(results, indent=2, allow_nan=False), encoding="utf-8")
    if not all(r["time_within_5pct"] and r["loss_within_5pct"] for r in results):
        raise SystemExit("At least one grid missed the 5% benchmark tolerance. See taylor_green.json.")
