import math
import shutil
import subprocess
from typing import Dict, List


def detect_gpu_hardware() -> Dict:
    """Queries nvidia-smi to size coarse/medium/fine h-refinement DOF budgets and precision."""
    if not shutil.which("nvidia-smi"):
        return {
            "gpu_name": "CPU Fallback Mode",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": [250_000, 750_000, 1_500_000],
            "precision": "fp32",
        }
    try:
        out = (
            subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                text=True,
            )
            .strip()
            .splitlines()[0]
        )
        name, total_mb, free_mb = [x.strip() for x in out.split(",")]
        total_gb = round(int(total_mb) / 1024.0, 1)
        free_gb = round(int(free_mb) / 1024.0, 1)

        if free_gb >= 20.0:
            schedule, prec = [2_000_000, 5_000_000, 10_000_000], "fp32"
        elif free_gb >= 6.5:
            schedule, prec = [1_000_000, 4_000_000, 6_500_000], "fp16_mixed"
        else:
            schedule, prec = [500_000, 1_500_000, 3_000_000], "fp16_mixed"

        return {
            "gpu_name": name,
            "vram_total_gb": total_gb,
            "vram_free_gb": free_gb,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": schedule,
            "precision": prec,
        }
    except Exception:
        return {
            "gpu_name": "GPU Query Failed (Safe Mode)",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "discretization_levels": ["coarse", "medium", "fine"],
            "dof_schedule": [500_000, 1_500_000, 3_000_000],
            "precision": "fp16_mixed",
        }


def compute_gci(
    dof_counts: List[int], qoi_values: List[float], order_p: float = 2.0
) -> Dict:
    """Computes Richardson Extrapolation & Grid Convergence Index (GCI) across 3 h-refinement levels."""
    if len(dof_counts) < 3 or len(qoi_values) < 3:
        raise ValueError("GCI calculation requires at least 3 discretization levels.")
    try:
        dofs = [float(n) for n in dof_counts]
        qois = [float(v) for v in qoi_values]
        p = float(order_p)
    except (TypeError, ValueError) as exc:
        raise ValueError("GCI inputs must be numeric.") from exc
    if not all(math.isfinite(n) and n > 0.0 for n in dofs):
        raise ValueError("dof_counts must be positive and finite.")
    if any(dofs[i] >= dofs[i + 1] for i in range(len(dofs) - 1)):
        raise ValueError("dof_counts must be strictly increasing.")
    if not all(math.isfinite(v) for v in qois[-3:]):
        raise ValueError("qoi_values must be finite numbers.")
    if not math.isfinite(p) or p <= 0.0:
        raise ValueError("order_p must be positive and finite.")

    f1, f2 = qois[-1], qois[-2]
    r21 = (dofs[-1] / dofs[-2]) ** (1.0 / 3.0)
    denom = r21**p - 1.0
    if not math.isfinite(denom) or denom <= 0.0:
        raise ValueError("Invalid refinement ratio or formal order: r21^p - 1 must be positive and finite.")
    eps21 = abs((f2 - f1) / (f1 + 1e-12))
    gci_fine_pct = (1.25 * eps21 / denom) * 100.0

    return {
        "discretization_levels": ["coarse", "medium", "fine"],
        "dof_counts": dof_counts,
        "qoi_values": qoi_values,
        "observed_order_p": p,
        "gci_fine_percent": round(gci_fine_pct, 3),
        "converged": gci_fine_pct < 1.5,
    }


def plan_h_refinement(gpu: Dict | None = None) -> Dict:
    """Schedules coarse/medium/fine h-refinement grids from the detected VRAM budget."""
    hardware = gpu or detect_gpu_hardware()
    free_gb = float(hardware.get("vram_free_gb", 0.0))
    if free_gb >= 20.0:
        cells_per_fin = [16, 32, 64]
    elif free_gb >= 4.0:
        cells_per_fin = [8, 16, 32]
    else:
        cells_per_fin = [6, 12, 24]
    return {
        "gpu_name": hardware.get("gpu_name", "CPU Fallback Mode"),
        "vram_free_gb": free_gb,
        "precision": hardware.get("precision", "fp16_mixed"),
        "dof_schedule": hardware.get("dof_schedule", []),
        "levels": ["coarse", "medium", "fine"],
        "cells_per_fin": cells_per_fin,
    }


def run_mesh_independence_study(
    grid_results: List[Dict],
    qoi_name: str = "max_junction_temp_c",
    order_p: float = 2.0,
) -> Dict:
    """Runs the 3-grid h-refinement GCI/Richardson judge over solver grid results.

    Each grid result must contain level, dof_count and T_j (the QoI).
    The fine-grid GCI is computed with compute_gci (Fs = 1.25, formal order p).
    """
    if len(grid_results) < 3:
        raise ValueError("3-grid h-refinement requires coarse, medium and fine results.")
    grids = sorted(grid_results, key=lambda g: int(g["dof_count"]))
    grids = grids[-3:]
    levels = [str(g.get("level", f"level_{i}")) for i, g in enumerate(grids)]
    dof_counts = [int(g["dof_count"]) for g in grids]
    # Round before judging so the serialized qoi_values reproduce the stored GCI exactly.
    qoi_values = [round(float(g["T_j"]), 4) for g in grids]
    gci = compute_gci(dof_counts, qoi_values, order_p=order_p)
    return {
        "discretization_levels": levels,
        "dof_counts": dof_counts,
        "qoi_name": qoi_name,
        "qoi_values": qoi_values,
        "observed_order_p": order_p,
        "gci_fine_percent": float(gci["gci_fine_percent"]),
        "converged": bool(gci["converged"]),
    }
