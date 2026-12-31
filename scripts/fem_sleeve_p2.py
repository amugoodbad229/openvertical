"""Solve the full STEP turned sleeve with quadratic P2 (MeshTet2) elements on the GPU.

Uses the exact same geometry, material, heat flux, convection, balanced axial
compression, and statically determinate 3-point supports as runs/run_viewer_sleeve,
upgraded from linear P1 (piecewise-constant stress) to curved quadratic P2
(linear stress per element, 8 conforming sub-tetrahedra per element).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from skfem import Basis, ElementTetP2

from backend.agent_kit import ovfem, ovsolid
from scripts.fem_sleeve import HEATING, H, LENGTH, PRESSURE, RI, RO, STOCK, T0


def solve_sleeve_p2(step: Path, out: Path, *, size_mm: float = 3.0, curvature_pts: int = 36, gpu: str = "force"):
    m_mm = ovfem.mesh(step, size=size_mm, order=2, auto_control=True, curvature_pts=curvature_pts)
    m = m_mm.scaled(1e-3)
    s_basis = Basis(m, ElementTetP2())

    # Facets are defined by their 3 corner vertices (indices < m.nvertices).
    corners = m.p[:, :m.nvertices]
    r_c = np.hypot(corners[0], corners[1])
    z_c = corners[2]
    tol = 2e-5

    def on_facets(mask):
        ids = np.flatnonzero(mask)
        return np.flatnonzero(np.all(np.isin(m.facets, ids), axis=0))

    outer_f = on_facets(np.abs(r_c - RO) < tol)
    bore_f = on_facets(np.abs(r_c - RI) < tol)
    top_f = on_facets(np.abs(z_c - LENGTH / 2) < tol)
    bot_f = on_facets(np.abs(z_c + LENGTH / 2) < tol)
    assert len(outer_f) and len(bore_f) and len(top_f) and len(bot_f), "Missing sleeve boundary facets"

    # Statically determinate 3-point rigid-motion restraint on bottom outer rim (identical to P1 baseline).
    pts = s_basis.doflocs
    def nearest(target):
        d = np.linalg.norm(pts.T - np.asarray(target, float), axis=1)
        return np.array([int(d.argmin())])

    supports = [
        (nearest([RO, 0.0, -LENGTH / 2]), "xyz"),
        (nearest([-RO, 0.0, -LENGTH / 2]), "yz"),
        (nearest([0.0, RO, -LENGTH / 2]), "z"),
    ]

    result = ovsolid.solve(
        m, STOCK,
        reference_C=T0,
        supports=supports,
        convection=[(outer_f, H, T0)],
        heat_flux=[(bore_f, HEATING)],
        tractions=[(top_f, (0.0, 0.0, -PRESSURE)), (bot_f, (0.0, 0.0, PRESSURE))],
        safety_factor=2.0,
        max_movement_m=2.5e-5,
        gpu=gpu,
        order=2,
    )

    r_all = np.hypot(pts[0], pts[1])
    exact_T = T0 + HEATING * RI * (1.0 / (RO * H) + np.log(RO / np.clip(r_all, RI, RO)) / STOCK.conductivity_W_mK)
    exact_vol = np.pi * (RO**2 - RI**2) * LENGTH
    exact_q = HEATING * 2.0 * np.pi * RI * LENGTH
    result.report.update(
        scope="Full STEP curved quadratic P2 (MeshTet2) solve on GPU; balanced axial pressure on both ends.",
        mesh_size_mm=size_mm,
        sub_cells=int(8 * m.nelements),
        nodes=int(s_basis.N),
        differences=dict(
            volume_fraction=float(abs(result.report["volume_m3"] / exact_vol - 1.0)),
            radial_temperature_K=float(abs(result.temperature - exact_T).max()),
            heat_input_fraction=float(abs(result.report["thermal"]["supplied_W"] / exact_q - 1.0)),
        ),
    )
    result.save(out)

    # Report smoothness metric (azimuthal std dev of nodal stress at mid-height outer wall — exact symmetry = 0)
    with np.load(out / "fields.npz", allow_pickle=False) as d:
        p = d["points_m"]
        vm_n = d["vm_nodal_Pa"] / 1e6
        vm_s = d["vm_sub_Pa"] / 1e6
        r_p = np.hypot(p[:, 0], p[:, 1])
        rim = (np.abs(r_p - RO) < 5e-5) & (np.abs(p[:, 2]) < 1.5e-3)
        az_std = float(vm_n[rim].std()) if rim.any() else float("nan")
        print(json.dumps({
            "cells_p2": int(m.nelements),
            "sub_tets": int(8 * m.nelements),
            "nodes": int(s_basis.N),
            "dofs": int(result.report["dofs"]),
            "thermal_gpu_ms": result.report["thermal"]["solver"].get("gpu_ms"),
            "structural_gpu_ms": result.report["structural"]["solver"].get("gpu_ms"),
            "thermal_backend": result.report["thermal"]["solver"].get("backend"),
            "structural_backend": result.report["structural"]["solver"].get("backend"),
            "balance": result.report["balance"],
            "peak_C": round(result.report["peak_C"], 4),
            "radial_T_err_K": round(result.report["differences"]["radial_temperature_K"], 6),
            "peak_vm_quad_MPa": round(result.report["peak_vm_Pa"] / 1e6, 4),
            "peak_vm_sub_MPa": round(float(vm_s.max()), 4),
            "peak_vm_nodal_MPa": round(float(vm_n.max()), 4),
            "outer_rim_az_std_MPa": round(az_std, 4),
        }, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=Path, default=Path("runs/run_solid_verification/sleeve/sleeve.step"))
    parser.add_argument("--out", type=Path, default=Path("runs/run_viewer_sleeve_p2"))
    parser.add_argument("--size", type=float, default=3.0)
    parser.add_argument("--curvature", type=int, default=36)
    args = parser.parse_args()
    solve_sleeve_p2(args.step, args.out, size_mm=args.size, curvature_pts=args.curvature)


if __name__ == "__main__":
    main()
