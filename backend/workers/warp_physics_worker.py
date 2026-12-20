"""OpenVertical Phase 4 Warp GPU structural + thermal worker.

Runs inside envs/gpu-sim (warp-lang, numpy). Reads a JSON job payload from stdin
and writes results to payload["summary_path"].

Structural evaluation (Warp CUDA kernel):
  * Integrates the hollow duct cross-section on a dense GPU grid to obtain
    area and second moment of area I_y.
  * Evaluates the von Mises stress field from the Magpylib Lorentz force
    (bending + shell pressure hoop stress) and reports the safety factor.
  * Computes the clamped-clamped fundamental bending frequency from the
    GPU-integrated section properties.

Thermal evaluation (Warp CUDA kernel):
  * Solves the 1D fin conduction BVP with a convective tip using the Thomas
    algorithm inside a Warp kernel for three h-refinement grids (coarse,
    medium, fine). Returns T_j, T_base, theta_base and the fine-grid
    temperature profile for model_colored.glb.
"""

from __future__ import annotations

import json
import logging
import math
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import warp as wp

wp.config.quiet = True
try:
    wp.config.log_level = logging.ERROR
except Exception:
    pass
wp.init()

ALUMINUM_YIELD_MPA = 276.0
ALUMINUM_E_PA = 69.0e9
ALUMINUM_K_W_MK = 167.0
CONVECTION_H_W_M2K = 60.0
JUNCTION_TO_BASE_R_K_W = 0.75
ALUMINUM_DENSITY_KG_M3 = 2700.0
FR4_DENSITY_KG_M3 = 1850.0
PCB_COMPONENTS_MASS_KG = 6.5e-3


@wp.kernel
def section_kernel(
    ny: int,
    nz: int,
    W_o: float,
    H_o: float,
    W_i: float,
    H_i: float,
    dA: wp.array(dtype=float),
    z2dA: wp.array(dtype=float),
    zvals: wp.array(dtype=float),
):
    tid = wp.tid()
    iy = tid % ny
    iz = tid // ny
    dy = W_o / float(ny)
    dz = H_o / float(nz)
    y = -W_o / 2.0 + (float(iy) + 0.5) * dy
    z = -H_o / 2.0 + (float(iz) + 0.5) * dz
    zvals[tid] = z
    inside_outer = wp.abs(y) <= W_o / 2.0 and wp.abs(z) <= H_o / 2.0
    inside_inner = wp.abs(y) < W_i / 2.0 and wp.abs(z) < H_i / 2.0
    solid = 1.0 if (inside_outer and not inside_inner) else 0.0
    area = dy * dz * solid
    dA[tid] = area
    z2dA[tid] = z * z * area


@wp.kernel
def stress_kernel(
    n: int,
    zvals: wp.array(dtype=float),
    solid_area: wp.array(dtype=float),
    kt_m_over_i: float,
    sigma_hoop: float,
    vm: wp.array(dtype=float),
):
    tid = wp.tid()
    if solid_area[tid] > 0.0:
        sigma_b = kt_m_over_i * zvals[tid]
        value = wp.sqrt(sigma_b * sigma_b + sigma_hoop * sigma_hoop - sigma_b * sigma_hoop)
        vm[tid] = value
    else:
        vm[tid] = 0.0


@wp.kernel
def fin_solve_kernel(
    N: int,
    beta: float,
    b_tip: float,
    cprime: wp.array(dtype=float),
    dprime: wp.array(dtype=float),
    theta: wp.array(dtype=float),
):
    tid = wp.tid()
    b1 = 2.0 + beta
    cprime[1] = -1.0 / b1
    dprime[1] = 1.0 / b1
    for i in range(2, N):
        denom = (2.0 + beta) + cprime[i - 1]
        cprime[i] = -1.0 / denom
        dprime[i] = dprime[i - 1] / denom
    denom_n = b_tip + cprime[N - 1]
    dprime[N] = dprime[N - 1] / denom_n
    theta[N] = dprime[N]
    for i in range(N - 1, 0, -1):
        theta[i] = dprime[i] - cprime[i] * theta[i + 1]
    theta[0] = 1.0


def _structural_eval(job: Dict[str, Any], device: str) -> Dict[str, Any]:
    params = {k: float(v) for k, v in job["params"].items()}
    coupled = job["coupled"]
    cad = job["cad"]
    force_n = float(coupled["emag_to_structural_force_n"])
    pressure_pa = float(coupled["cfd_to_shell_pressure_pa"])

    L = params["duct_length_mm"]
    t = params["duct_wall_mm"]
    W_i = params["pcb_width_mm"] + 2.0 * params["duct_clearance_mm"]
    H_i = params["inner_channel_height_mm"]
    W_o = W_i + 2.0 * t
    H_o = H_i + 2.0 * t

    ny, nz = 256, 128
    n = ny * nz
    dA = wp.zeros(n, dtype=float, device=device)
    z2dA = wp.zeros(n, dtype=float, device=device)
    zvals = wp.zeros(n, dtype=float, device=device)
    vm = wp.zeros(n, dtype=float, device=device)
    wp.launch(
        section_kernel,
        dim=n,
        inputs=[ny, nz, W_o, H_o, W_i, H_i, dA, z2dA, zvals],
        device=device,
    )
    dA_np = dA.numpy()
    area_mm2 = float(dA_np.sum())
    inertia_mm4 = float(z2dA.numpy().sum())

    moment_nmm = force_n * L
    kt_fin_root = 1.35
    sigma_hoop = pressure_pa * 1e-6 * W_i / (2.0 * t)
    kt_m_over_i = kt_fin_root * moment_nmm / inertia_mm4
    wp.launch(
        stress_kernel,
        dim=n,
        inputs=[n, zvals, dA, kt_m_over_i, sigma_hoop, vm],
        device=device,
    )
    vm_np = vm.numpy()
    max_vm = float(vm_np.max())
    safety_factor = ALUMINUM_YIELD_MPA / max(max_vm, 1e-12)
    sigma_b_max = float(kt_m_over_i * np.abs(zvals.numpy()).max())

    duct_mass_kg = float(cad["duct_volume_mm3"]) * 1e-9 * ALUMINUM_DENSITY_KG_M3
    pcb_mass_kg = float(cad["pcb_volume_mm3"]) * 1e-9 * FR4_DENSITY_KG_M3 + PCB_COMPONENTS_MASS_KG
    mass_per_length = (duct_mass_kg + pcb_mass_kg) / (L * 1e-3)
    inertia_m4 = inertia_mm4 * 1e-12
    lambda1 = 4.73004074
    f1_hz = (lambda1**2 / (2.0 * math.pi * (L * 1e-3) ** 2)) * math.sqrt(
        ALUMINUM_E_PA * inertia_m4 / mass_per_length
    )

    return {
        "area_mm2": round(area_mm2, 3),
        "inertia_mm4": round(inertia_mm4, 3),
        "section_grid_points": n,
        "von_mises_mpa": round(max_vm, 5),
        "von_mises_sf": round(safety_factor, 2),
        "sigma_bending_max_mpa": round(sigma_b_max, 5),
        "sigma_hoop_mpa": round(sigma_hoop, 6),
        "first_natural_freq_hz": round(f1_hz, 1),
        "duct_mass_g": round(duct_mass_kg * 1000.0, 2),
        "pcb_mass_g": round(pcb_mass_kg * 1000.0, 2),
        "total_mass_g": round((duct_mass_kg + pcb_mass_kg) * 1000.0, 2),
        "device": device,
    }


def _solve_fin_grid(params: Dict[str, float], n_cells: int, device: str):
    n_fins = int(round(params["fin_count"]))
    fin_h = params["fin_height_mm"] * 1e-3
    fin_t = params["fin_thickness_mm"] * 1e-3
    fin_len = (params["duct_length_mm"] - 4.0) * 1e-3
    wall = params["duct_wall_mm"] * 1e-3
    W_i = (params["pcb_width_mm"] + 2.0 * params["duct_clearance_mm"]) * 1e-3
    W_o = W_i + 2.0 * wall
    q_in = params["heat_load_w"]
    t_amb = params["ambient_temp_c"]
    h = CONVECTION_H_W_M2K
    k = ALUMINUM_K_W_MK

    dz = fin_h / n_cells
    a_c = fin_t * fin_len
    p_f = 2.0 * (fin_t + fin_len)
    m2 = h * p_f / (k * a_c)
    beta = m2 * dz * dz
    b_tip = 1.0 + h * dz / k + h * p_f * dz * dz / (2.0 * k * a_c)

    cprime = wp.zeros(n_cells + 1, dtype=float, device=device)
    dprime = wp.zeros(n_cells + 1, dtype=float, device=device)
    theta = wp.zeros(n_cells + 1, dtype=float, device=device)
    wp.launch(
        fin_solve_kernel,
        dim=1,
        inputs=[n_cells, beta, b_tip, cprime, dprime, theta],
        device=device,
    )
    th = theta.numpy()
    q_fin = k * a_c * (1.0 - th[1]) / dz + h * p_f * (dz / 2.0)
    a_unfinned = fin_len * max(W_o - n_fins * fin_t, 0.0)
    g_total = n_fins * q_fin + h * a_unfinned
    theta_base = q_in / g_total
    t_base = t_amb + theta_base
    t_j = t_base + q_in * JUNCTION_TO_BASE_R_K_W
    return {
        "n_cells": n_cells,
        "dof_count": int(n_fins * (n_cells + 1)),
        "T_j": float(t_j),
        "T_base": float(t_base),
        "theta_base": float(theta_base),
        "theta_profile": [float(v) for v in th],
    }


def _thermal_eval(job: Dict[str, Any], device: str, cells_per_fin: List[int]) -> Dict[str, Any]:
    params = {k: float(v) for k, v in job["params"].items()}
    labels = ["coarse", "medium", "fine"]
    grids = []
    for label, n_cells in zip(labels, cells_per_fin):
        res = _solve_fin_grid(params, int(n_cells), device)
        res["level"] = label
        grids.append(res)
    fine = grids[-1]
    return {
        "thermal_grids": grids,
        "fin_h_mm": float(params["fin_height_mm"]),
        "T_amb": float(params["ambient_temp_c"]),
        "T_base": fine["T_base"],
        "theta_base": fine["theta_base"],
        "device": device,
    }


def main() -> None:
    payload = json.loads(sys.stdin.read())
    device = "cuda:0" if wp.is_cuda_available() else "cpu"
    cells_per_fin = payload.get("cells_per_fin") or [8, 16, 32]
    results = []
    for job in payload["jobs"]:
        structural = _structural_eval(job, device)
        thermal = _thermal_eval(job, device, cells_per_fin)
        results.append(
            {
                "run_id": job["run_id"],
                "structural": structural,
                "thermal_grids": thermal["thermal_grids"],
                "thermal_meta": {
                    "fin_h_mm": thermal["fin_h_mm"],
                    "T_amb": thermal["T_amb"],
                    "T_base": thermal["T_base"],
                    "theta_base": thermal["theta_base"],
                    "device": device,
                },
            }
        )
    Path(payload["summary_path"]).write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
