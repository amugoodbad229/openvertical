"""OpenVertical 2D Yee-grid FDTD verification (TMz, vacuum + PEC).

Two independent cases are run:
  * vacuum_pulse : Gaussian pulse travels between two probes; measured delay
                   is compared with the analytic c = 299792458 m/s travel time.
  * pec_reflection: a pulse reflects from a PEC wall; Ez must invert sign and
                   the wall tangential field must remain zero.

Reads JSON from stdin: {"summary_path": "...", "image_path": "..."}.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

C0 = 299_792_458.0


def run_case(nx: int, ny: int, src: tuple[int, int], probe: tuple[int, int], steps: int, pec: bool = False) -> Dict[str, Any]:
    dx = 1.0e-3
    cfl = 0.5
    dt = cfl * dx / C0
    ez = np.zeros((nx, ny), dtype=np.float64)
    hx = np.zeros((nx, ny), dtype=np.float64)
    hy = np.zeros((nx, ny), dtype=np.float64)
    samples = np.zeros(steps, dtype=np.float64)
    snapshot = None

    for n in range(steps):
        if n < 40:
            ez[src] += math.exp(-((n - 20) / 5.0) ** 2)
        hx[:, :-1] -= cfl * (ez[:, 1:] - ez[:, :-1])
        hy[:-1, :] += cfl * (ez[1:, :] - ez[:-1, :])
        ez[1:-1, 1:-1] += cfl * (
            (hy[1:-1, 1:-1] - hy[:-2, 1:-1])
            - (hx[1:-1, 1:-1] - hx[1:-1, :-2])
        )
        # PEC outer boundary: tangential Ez is zero.
        ez[0, :] = ez[-1, :] = ez[:, 0] = ez[:, -1] = 0.0
        samples[n] = ez[probe]
        if n == steps - 1:
            snapshot = ez.copy()

    assert snapshot is not None
    times = np.arange(steps, dtype=np.float64) * dt
    direct_end = 160 if pec else steps
    direct_idx = int(np.argmax(samples[:direct_end]))
    reflected_idx = int(np.argmin(samples[160:])) + 160 if pec else -1
    result: Dict[str, Any] = {
        "nx": nx,
        "ny": ny,
        "dx_m": dx,
        "dt_s": dt,
        "steps": steps,
        "samples_finite": bool(np.isfinite(samples).all()),
        "boundary_max_abs_ez": float(max(np.max(np.abs(snapshot[0, :])), np.max(np.abs(snapshot[-1, :])), np.max(np.abs(snapshot[:, 0])), np.max(np.abs(snapshot[:, -1])))),
        "snapshot_energy": float(np.sum(snapshot**2)),
        "direct_peak": float(samples[direct_idx]),
        "direct_peak_time_s": float(times[direct_idx]),
        "field_peak_abs": float(np.max(np.abs(snapshot))),
    }
    if pec:
        result["reflected_min"] = float(samples[reflected_idx])
        result["reflected_time_s"] = float(times[reflected_idx])
        result["reflection_ratio"] = float(samples[reflected_idx] / samples[direct_idx]) if samples[direct_idx] else 0.0
    else:
        result["probe_distance_m"] = float(math.hypot(probe[0] - src[0], probe[1] - src[1]) * dx)
        result["expected_travel_s"] = result["probe_distance_m"] / C0
        result["measured_travel_s"] = float(times[direct_idx] - 20 * dt)
        result["speed_ratio"] = float(result["expected_travel_s"] / result["measured_travel_s"])
    return {"summary": result, "samples": samples, "times": times, "snapshot": snapshot}


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    summary_path = Path(payload.get("summary_path") or "runs/engineering_tasks/fdtd_summary.json")
    image_path = Path(payload.get("image_path") or summary_path.with_name("fdtd_field.png"))
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.parent.mkdir(parents=True, exist_ok=True)

    vacuum = run_case(200, 200, (100, 100), (140, 100), 260, pec=False)
    pec = run_case(200, 120, (160, 60), (140, 60), 360, pec=True)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), constrained_layout=True)
    im = axes[0].imshow(vacuum["snapshot"].T, origin="lower", cmap="RdBu_r", extent=[0, 0.2, 0, 0.2])
    axes[0].set_title("Vacuum TMz field after pulse launch")
    axes[0].set_xlabel("x (m)")
    axes[0].set_ylabel("y (m)")
    fig.colorbar(im, ax=axes[0], label="normalized Ez")
    axes[1].plot(vacuum["times"] * 1e12, vacuum["samples"], label="vacuum probe")
    axes[1].set_title("Probe response")
    axes[1].set_xlabel("time (ps)")
    axes[1].set_ylabel("normalized Ez")
    axes[1].grid(alpha=0.25)
    axes[1].legend()
    fig.savefig(image_path, dpi=150)
    plt.close(fig)

    result = {
        "engine": "OpenVertical 2D Yee-grid FDTD (NumPy)",
        "status": "passed" if (
            vacuum["summary"]["samples_finite"]
            and 0.95 <= vacuum["summary"]["speed_ratio"] <= 1.05
            and pec["summary"]["samples_finite"]
            and pec["summary"]["boundary_max_abs_ez"] == 0.0
            and pec["summary"]["reflection_ratio"] < -0.3
        ) else "failed",
        "vacuum_pulse": vacuum["summary"],
        "pec_reflection": pec["summary"],
        "image": str(image_path),
    }
    summary_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
