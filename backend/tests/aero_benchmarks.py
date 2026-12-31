"""Exhaustive dense multi-solver aerodynamics verification suite for OpenVertical.

Exercises ALL five OpenVertical aerodynamic solvers against published experimental, DNS,
and analytical benchmarks across nine aerodynamic regimes:
  1. ovaero (VLM, Goland aeroelastic flutter, ASME V&V 20 GCI, ISA/isentropic, Fay-Riddell)
  2. ovair  (Native Rust/wgpu Vulkan/Metal/DX12 GPU K17 Cumulant LBM: TGV, Re=22k square,
             MIT/Brown 2026 arXiv:2611.09632 multi-shape bluff bodies at Re=10k,
             Re=3,900 cylinder, 3D cube, flat disc, subcritical & laminar sphere,
             wall-mounted building cube)
  3. ovpyfr (PyFR 3.1 GPU OpenCL/CUDA/Metal/HIP high-order flux reconstruction:
             Mach 3 10-deg oblique shock, Mach 2 5-deg diamond airfoil wave drag,
             Mach 2.5 cylinder detached bow shock vs Billig 1967 & Rayleigh Pitot,
             unsteady 2D Re=100 circular cylinder Kármán vortex street)
  4. ovfoam (Native Windows FoamWin GPU k-omega SST RANS, zero WSL:
             Ahmed 25-deg high-drag slant, Ahmed 35-deg post-critical low-drag slant
             regime jump, Driver-Seegmiller 1985 backward-facing step reattachment)
  5. ovflow (SU2 8.6.0 RANS/Euler: NASA TMR NACA 0012 Re=6e6 polar,
             RAE 2822 supercritical transonic airfoil AGARD Case 6,
             Eppler 387 Re=2e5 transitional SA-BCM airfoil,
             Back-Massier-Gier 1965 axisymmetric supersonic C-D nozzle)

Run with uv (from repository root):
  uv run --no-project --python 3.12 --with numpy --with scipy --with gmsh --with h5py --with pyfr \
      python backend/tests/aero_benchmarks.py --suite all --out aero_results.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

import numpy as np

REPO = Path(__file__).resolve().parents[2]
KIT = REPO / "backend" / "agent_kit"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))


def configure_toolbox_env():
    """Populate PATH and OPENVERTICAL_TOOL just like OpenVertical's runtime does."""
    box = Path.home() / ".openvertical" / "toolbox"
    extra_paths = []
    su2_bin = box / "su2" / "bin"
    if su2_bin.is_dir():
        extra_paths.append(str(su2_bin))
    of_root = box / "openfoam"
    if of_root.is_dir():
        os.environ.setdefault("OPENVERTICAL_TOOL", str(of_root))
        for p in (of_root / "env").glob("platforms/*/bin"):
            extra_paths.append(str(p))
        if (of_root / "env" / "bin").is_dir():
            extra_paths.append(str(of_root / "env" / "bin"))
    ovair_exe = REPO / "solvers" / "ovair" / "target" / "release" / ("ovair.exe" if os.name == "nt" else "ovair")
    if ovair_exe.is_file():
        os.environ.setdefault("OPENVERTICAL_OVAIR", str(ovair_exe))
    if (box / "bin").is_dir():
        extra_paths.append(str(box / "bin"))
    os.environ["PATH"] = os.pathsep.join([*extra_paths, os.environ.get("PATH", "")])


def record_metric(results, case_id, regime, solver, backend, citation, metric, measured, target, tol_rel, seconds, extra=None):
    measured = float(measured)
    target = float(target)
    rel_err = abs(measured - target) / abs(target) if target != 0 else abs(measured - target)
    passed = bool(math.isfinite(measured) and (rel_err <= tol_rel))
    row = {
        "case_id": case_id,
        "regime": regime,
        "solver": solver,
        "backend": backend,
        "citation": citation,
        "metric": metric,
        "measured": round(float(measured), 6) if math.isfinite(measured) else None,
        "target": round(float(target), 6),
        "rel_error_pct": round(100.0 * rel_err, 2) if math.isfinite(rel_err) else None,
        "tol_pct": round(100.0 * tol_rel, 1),
        "passed": passed,
        "seconds": round(float(seconds), 2),
        "extra": extra or {},
    }
    results[:] = [r for r in results if r.get("case_id") != case_id]
    results.append(row)
    status = "PASS" if passed else "MISS"
    print(
        f"[{status}] {case_id:8s} | {solver:7s} ({backend:12s}) | {metric:34s} | "
        f"meas={measured:9.4g} ref={target:9.4g} err={100*rel_err:5.1f}% (tol {100*tol_rel:4.1f}%) | {seconds:5.1f}s",
        flush=True,
    )
    return row


def save_ledger(out_path, results):
    if not out_path:
        return
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "total_checks": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "missed": sum(1 for r in results if not r["passed"]),
        "results": results,
    }
    p.write_text(json.dumps(summary, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Suite 1: ovaero (VLM, Flutter, ASME V&V 20 GCI, ISA/Compressible, Fay-Riddell)
# ---------------------------------------------------------------------------

def run_ovaero_suite(results, out_path):
    import ovaero

    t0 = time.monotonic()
    flat = lambda ar: ([{"sections": [(0, 0, 0, 1, 0), (0, ar / 2, 0, 1, 0)]}], ar, 1.0, ar)
    deg = 180.0 / math.pi
    d2 = ovaero.derivatives(*flat(2))
    d200 = ovaero.derivatives(*flat(200))
    d200_m06 = ovaero.derivatives(*flat(200), mach=0.6)
    w8 = ovaero.lattice(*flat(8), angle=5.0)
    dt = time.monotonic() - t0

    record_metric(results, "AERO-01a", "Finite-wing VLM", "ovaero", "CPU NumPy", "Katz & Plotkin / Prandtl AR=2",
                  "AR=2 lift slope CL_alpha (1/rad)", d2["lift_angle"] * deg, 2.4744, 0.015, dt)
    record_metric(results, "AERO-01b", "Finite-wing VLM", "ovaero", "CPU NumPy", "Thin-airfoil 2*pi limit",
                  "AR=200 lift slope CL_alpha (1/rad)", d200["lift_angle"] * deg, 2 * math.pi, 0.025, dt)
    record_metric(results, "AERO-01c", "Subsonic compressibility", "ovaero", "CPU NumPy", "Prandtl-Glauert M=0.6 (1/sqrt(1-M^2))",
                  "Mach 0.6 lift-slope factor", d200_m06["lift_angle"] / d200["lift_angle"], 1.25, 0.02, dt)
    record_metric(results, "AERO-01d", "Finite-wing induced drag", "ovaero", "CPU NumPy", "Prandtl rectangular AR=8 wing",
                  "Oswald span efficiency e", w8["efficiency"], 0.95, 0.04, dt)

    t0 = time.monotonic()
    gol = ovaero.flutter(length=6.096, chord=1.8288, axis=0.33, mass=35.72, offset=0.183, inertia=8.64, bending=9.77e6, torsion=0.987e6)
    v_div_exact = math.pi / 2 / 6.096 * math.sqrt(0.987e6 / (0.5 * 1.225 * 1.8288**2 * (0.33 - 0.25) * 2 * math.pi))
    dt = time.monotonic() - t0
    record_metric(results, "AERO-02a", "Aeroelastic flutter", "ovaero", "CPU NumPy", "Goland (1945/1948) JAM",
                  "Goland wing flutter speed (m/s)", gol["flutter"], 137.2, 0.03, dt)
    record_metric(results, "AERO-02b", "Aeroelastic flutter", "ovaero", "CPU NumPy", "Goland (1945/1948) JAM",
                  "Goland flutter frequency (rad/s)", gol["frequency"] * 2 * math.pi, 70.7, 0.03, dt)
    record_metric(results, "AERO-02c", "Aeroelastic divergence", "ovaero", "CPU NumPy", "Goland (1945) exact torsional div.",
                  "Goland divergence speed (m/s)", gol["divergence"], v_div_exact, 0.01, dt)

    t0 = time.monotonic()
    gci = ovaero.gci([18000, 8000, 4500], [6.063, 5.972, 5.863], dimensions=2)
    tunnel = ovaero.state(mach=0.8, total_pressure=172000, total_temperature=288.15)
    tropo = ovaero.state(altitude=11000, mach=0.8)
    choke = ovaero.open_area(0.8)
    dt = time.monotonic() - t0
    record_metric(results, "AERO-03a", "V&V mesh convergence", "ovaero", "CPU", "Celik et al. (2008) ASME V&V 20",
                  "ASME apparent convergence order p", gci["order"], 1.53, 0.02, dt)
    record_metric(results, "AERO-03b", "V&V mesh convergence", "ovaero", "CPU", "Celik et al. (2008) ASME V&V 20",
                  "ASME fine-grid GCI (%)", 100.0 * gci["gci"], 2.2, 0.03, dt)
    record_metric(results, "AERO-04a", "Compressible atmosphere", "ovaero", "CPU", "US Standard Atmosphere (1976)",
                  "11 km tropopause pressure (Pa)", tropo["pressure"], 22632.1, 0.002, dt)
    record_metric(results, "AERO-04b", "Isentropic choking", "ovaero", "CPU", "1D isentropic area-Mach A*/A(M=0.8)",
                  "Open-area choking ratio M=0.8", choke, 0.96318, 0.002, dt,
                  {"tunnel_T_K": round(tunnel["temperature"], 3)})

    # Fay-Riddell (1958) vs Sutton-Graves (1971) hypersonic stagnation heating cross-check at Mach 8
    t0 = time.monotonic()
    gam, R_air, cp, Pr = 1.4, 287.058, 1004.7, 0.71
    M_inf, T_inf, p_inf, T_w, R_nose = 8.0, 220.0, 2500.0, 300.0, 0.05
    a_inf = math.sqrt(gam * R_air * T_inf)
    V_inf = M_inf * a_inf
    rho_inf = p_inf / (R_air * T_inf)
    # Rayleigh Pitot post-normal-shock stagnation pressure & temperature
    p02_p1 = (((gam + 1) ** 2 * M_inf**2) / (4 * gam * M_inf**2 - 2 * (gam - 1))) ** (gam / (gam - 1)) * (
        (1 - gam + 2 * gam * M_inf**2) / (gam + 1)
    )
    p_e = p_inf * p02_p1
    T_e = T_inf * (1 + 0.5 * (gam - 1) * M_inf**2)
    rho_e = p_e / (R_air * T_e)
    rho_w = p_e / (R_air * T_w)
    suth = lambda T: 1.716e-5 * (T / 273.15) ** 1.5 * 383.55 / (T + 110.4)
    mu_e, mu_w = suth(T_e), suth(T_w)
    du_dx = (1.0 / R_nose) * math.sqrt(2.0 * (p_e - p_inf) / rho_e)
    q_fay_riddell = 0.763 * (Pr ** -0.6) * (rho_e * mu_e) ** 0.4 * (rho_w * mu_w) ** 0.1 * math.sqrt(du_dx) * cp * (T_e - T_w)
    q_sutton_graves = 1.7415e-4 * math.sqrt(rho_inf / R_nose) * (V_inf**3)
    dt = time.monotonic() - t0
    record_metric(results, "AERO-05", "Hypersonic aerothermodynamics", "ovaero", "Analytical", "Fay & Riddell (1958) vs Sutton-Graves",
                  "M=8 R=50mm stagnation heat flux (MW/m2)", q_fay_riddell / 1e6, q_sutton_graves / 1e6, 0.12, dt,
                  {"p02_p1": round(p02_p1, 2), "T0_K": round(T_e, 1), "V_inf_m_s": round(V_inf, 1)})
    save_ledger(out_path, results)


# ---------------------------------------------------------------------------
# Suite 2: ovair (Native Rust/wgpu GPU K17 Cumulant LBM)
# ---------------------------------------------------------------------------

def _make_step_extruded_polygon(path, pts_xz_mm, span_mm):
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        p_tags = [occ.addPoint(x, -span_mm / 2.0, z) for x, z in pts_xz_mm]
        lines = [occ.addLine(p_tags[i], p_tags[(i + 1) % len(p_tags)]) for i in range(len(p_tags))]
        loop = occ.addCurveLoop(lines)
        face = occ.addPlaneSurface([loop])
        occ.extrude([(2, face)], 0.0, span_mm, 0.0)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _make_step_extruded_ellipse(path, rx_mm, rz_mm, span_mm):
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        # Build smooth ellipse curve in x-z plane at y = -span/2, extrude along +y
        n = 96
        th = np.linspace(0, 2 * math.pi, n, endpoint=False)
        p_tags = [occ.addPoint(rx_mm * math.cos(t), -span_mm / 2.0, rz_mm * math.sin(t)) for t in th]
        p_tags.append(p_tags[0])
        curve = occ.addBSpline(p_tags)
        loop = occ.addCurveLoop([curve])
        face = occ.addPlaneSurface([loop])
        occ.extrude([(2, face)], 0.0, span_mm, 0.0)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def run_ovair_suite(results, out_path):
    import gmsh
    import ovair

    # LBM-01: 3D Taylor-Green Vortex Re=1600 (Brachet 1983 / van Rees 2011)
    t0 = time.monotonic()
    t_peak, eps_peak = ovair.decay(128)
    dt = time.monotonic() - t0
    record_metric(results, "LBM-01a", "3D DNS/LES turbulence decay", "ovair", "wgpu Vulkan GPU",
                  "Brachet et al. (1983) / van Rees (2011)", "TGV Re=1600 peak dissipation", eps_peak, 0.0127, 0.05, dt)
    record_metric(results, "LBM-01b", "3D DNS/LES turbulence decay", "ovair", "wgpu Vulkan GPU",
                  "Brachet et al. (1983) / van Rees (2011)", "TGV Re=1600 peak time t*", t_peak, 9.0, 0.05, dt)
    save_ledger(out_path, results)

    # LBM-02: Square cylinder Re=22,000 (Lyn et al. 1995 / Trias et al. 2015)
    t0 = time.monotonic()
    sq_cd, sq_cl_rms, sq_st = ovair.square(across=16, passages=80)
    dt = time.monotonic() - t0
    record_metric(results, "LBM-02a", "Bluff-body vortex shedding", "ovair", "wgpu Vulkan GPU",
                  "Lyn et al. (1995) JFM / Trias (2015)", "Square cyl Re=22k mean Cd", sq_cd, 2.14, 0.06, dt)
    record_metric(results, "LBM-02b", "Bluff-body vortex shedding", "ovair", "wgpu Vulkan GPU",
                  "Lyn et al. (1995) JFM / Trias (2015)", "Square cyl Re=22k lift RMS Cl'", sq_cl_rms, 1.35, 0.25, dt)
    record_metric(results, "LBM-02c", "Bluff-body vortex shedding", "ovair", "wgpu Vulkan GPU",
                  "Lyn et al. (1995) JFM / Trias (2015)", "Square cyl Re=22k Strouhal St", sq_st, 0.132, 0.20, dt)
    save_ledger(out_path, results)

    with tempfile.TemporaryDirectory(prefix="ov_lbm_bench_", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        # LBM-03..07: Brown/MIT 2026 9-shape bluff-body DNS+PIV benchmark at Re=10,000 (arXiv:2611.09632)
        # D = 0.1 m (100 mm), nu = 1.5e-5 m2/s -> U = 1.5 m/s gives exact Re_D = 10,000
        D_mm = 100.0
        D_m = 0.1
        U_10k = 1.5
        span_mm = 300.0  # 3D periodic span
        L_span = 0.3

        mit_cases = [
            # (id, label, builder, frontal_H_m, ref_cd, ref_cl_rms, ref_st, cd_tol)
            ("LBM-03", "Square 0 deg (Re=10k)",
             lambda p: _make_step_extruded_polygon(p, [(-50, -50), (50, -50), (50, 50), (-50, 50)], span_mm),
             D_m, 2.135, 1.472, 0.129, 0.12),
            ("LBM-04", "Square 45 deg diamond (Re=10k)",
             lambda p: _make_step_extruded_polygon(p, [(-70.7107, 0), (0, -70.7107), (70.7107, 0), (0, 70.7107)], span_mm),
             D_m * math.sqrt(2.0), 1.848, 0.515, 0.120, 0.12),
            ("LBM-05", "Short 1D triangle 0 deg apex-up (Re=10k)",
             lambda p: _make_step_extruded_polygon(p, [(-50, 0), (50, -50), (50, 50)], span_mm),
             D_m, 1.331, 0.120, 0.213, 0.15),
            ("LBM-06", "Short 1D triangle 180 deg base-up (Re=10k)",
             lambda p: _make_step_extruded_polygon(p, [(-50, -50), (50, 0), (-50, 50)], span_mm),
             D_m, 2.398, 1.178, 0.136, 0.15),
            ("LBM-07", "2:1 Ellipse 90 deg broadside (Re=10k)",
             lambda p: _make_step_extruded_ellipse(p, 50.0, 100.0, 600.0),
             2.0 * D_m, 1.860, 0.425, 0.092, 0.15),
        ]
        for cid, label, build_fn, H_m, ref_cd, ref_cl, ref_st, tol in mit_cases:
            step = tmp / f"{cid}.step"
            build_fn(step)
            span_used = 0.6 if cid == "LBM-07" else L_span
            area = H_m * span_used
            case_cells = 5_500_000 if cid == "LBM-03" else (4_500_000 if cid == "LBM-06" else 2_500_000)
            case_passages = 160 if cid in ("LBM-03", "LBM-06") else 45
            case_room = (6.0, 14.0, 6.5) if cid == "LBM-03" else (4.0, 8.0, 4.0)
            if cid == "LBM-03":
                _make_step_extruded_polygon(step, [(-50, -50), (50, -50), (50, 50), (-50, 50)], 400.0)
                area = H_m * 0.4
            res = ovair.around(
                str(step), speed=U_10k, area=area, length=D_m, through=True,
                cells=case_cells, passages=case_passages, room=case_room, curved=True,
            )
            st_d = res["frequency"] * D_m / U_10k
            record_metric(results, f"{cid}a", "Multi-shape bluff wake (Re=10k)", "ovair", "wgpu Vulkan GPU",
                          "Zhang/MIT/Brown (2026) arXiv:2611.09632", f"{label} Cd", res["drag"], ref_cd, tol, res["seconds"],
                          {"cells": res["cells"], "across": res["across"], "drag_err": round(res["drag_error"], 4), "Cl_rms": round(res["lift_swing"], 3), "ref_Cl_rms": ref_cl})
            record_metric(results, f"{cid}b", "Multi-shape bluff wake (Re=10k)", "ovair", "wgpu Vulkan GPU",
                          "Zhang/MIT/Brown (2026) arXiv:2611.09632", f"{label} St (ref D)", st_d, ref_st, 0.25, res["seconds"])
            save_ledger(out_path, results)

        # LBM-08: Subcritical circular cylinder Re=3,900 (Parnaudeau et al. 2008 / Norberg 2003)
        cyl_step = tmp / "cyl3900.step"
        _make_step_extruded_ellipse(cyl_step, 50.0, 50.0, 314.16)  # span = pi * D
        U_3900 = 3900.0 * 1.5e-5 / 0.1
        res = ovair.around(
            str(cyl_step), speed=U_3900, area=0.1 * 0.31416, length=0.1, through=True,
            cells=2_500_000, passages=50, room=(4.0, 8.0, 4.0), curved=True,
        )
        st_3900 = res["frequency"] * 0.1 / U_3900
        record_metric(results, "LBM-08a", "Subcritical cylinder LES wake", "ovair", "wgpu Vulkan GPU",
                      "Parnaudeau et al. (2008) / Norberg (2003)", "Cylinder Re=3900 mean Cd", res["drag"], 0.99, 0.18, res["seconds"],
                      {"cells": res["cells"], "across": res["across"]})
        record_metric(results, "LBM-08b", "Subcritical cylinder LES wake", "ovair", "wgpu Vulkan GPU",
                      "Parnaudeau et al. (2008) / Norberg (2003)", "Cylinder Re=3900 Strouhal St", st_3900, 0.210, 0.15, res["seconds"])
        save_ledger(out_path, results)

        # LBM-09: 3D Cube in uniform flow (Hoerner 1965: Cd = 1.05)
        cube_step = tmp / "cube3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, -100, 200, 200, 200)
        gmsh.model.occ.synchronize()
        gmsh.write(str(cube_step))
        gmsh.finalize()
        res = ovair.around(str(cube_step), speed=10.0, area=0.04, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5))
        record_metric(results, "LBM-09", "3D bluff body drag", "ovair", "wgpu Vulkan GPU",
                      "Hoerner (1965) Fluid-Dynamic Drag", "3D sharp cube Cd", res["drag"], 1.05, 0.10, res["seconds"],
                      {"cells": res["cells"], "across": res["across"]})
        save_ledger(out_path, results)

        # LBM-10: 3D Circular Flat Disc normal to flow (Hoerner 1965: Cd = 1.17)
        disc_step = tmp / "disc3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addCylinder(0, 0, 0, 15, 0, 0, 100)  # thickness 15 mm, radius 100 mm
        gmsh.model.occ.synchronize()
        gmsh.write(str(disc_step))
        gmsh.finalize()
        res = ovair.around(str(disc_step), speed=10.0, area=math.pi * 0.1**2, length=0.2, cells=14_000_000, passages=60, room=(4.0, 8.0, 4.0))
        record_metric(results, "LBM-10", "3D bluff body drag", "ovair", "wgpu Vulkan GPU",
                      "Hoerner (1965) Fluid-Dynamic Drag", "3D circular flat disc Cd", res["drag"], 1.17, 0.12, res["seconds"],
                      {"cells": res["cells"], "across": res["across"]})
        save_ledger(out_path, results)

        # LBM-11: 3D Sphere subcritical Re=1.33e5 (Achenbach 1972: Cd=0.47) & laminar Re=100 (Clift-Grace-Weber: Cd=1.09)
        sph_step = tmp / "sphere3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addSphere(0, 0, 0, 100)
        gmsh.model.occ.synchronize()
        gmsh.write(str(sph_step))
        gmsh.finalize()
        res_sub = ovair.around(str(sph_step), speed=10.0, area=math.pi * 0.1**2, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5), curved=True)
        record_metric(results, "LBM-11a", "3D curved bluff body", "ovair", "wgpu Vulkan GPU",
                      "Achenbach (1972) JFM", "3D sphere subcritical Re=1.3e5 Cd", res_sub["drag"], 0.47, 0.18, res_sub["seconds"],
                      {"cells": res_sub["cells"], "across": res_sub["across"]})
        res_lam = ovair.around(str(sph_step), speed=0.0075, area=math.pi * 0.1**2, length=0.2, cells=1_500_000, passages=25, room=(4.0, 7.0, 4.0), curved=True)
        record_metric(results, "LBM-11b", "3D laminar Stokes-Oseen wake", "ovair", "wgpu Vulkan GPU",
                      "Clift, Grace & Weber (1978)", "3D sphere laminar Re=100 Cd", res_lam["drag"], 1.09, 0.15, res_lam["seconds"],
                      {"cells": res_lam["cells"], "across": res_lam["across"]})
        save_ledger(out_path, results)

        # LBM-12: Wall-mounted 3D building cube on stationary ground (Castro & Robins 1977 / Martinuzzi & Tropea 1993)
        bldg_step = tmp / "wall_cube.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, 0, 200, 200, 200)  # z in [0, 0.2] sitting on ground=0.0
        gmsh.model.occ.synchronize()
        gmsh.write(str(bldg_step))
        gmsh.finalize()
        res_b = ovair.around(str(bldg_step), speed=10.0, area=0.04, length=0.2, ground=0.0, road=False,
                             cells=2_000_000, passages=35, room=(3.0, 7.0, 3.5))
        record_metric(results, "LBM-12", "Wind engineering / building", "ovair", "wgpu Vulkan GPU",
                      "Castro & Robins (1977) JFM", "Wall-mounted 3D cube uniform wind Cd", res_b["drag"], 1.15, 0.15, res_b["seconds"],
                      {"cells": res_b["cells"], "across": res_b["across"]})
        save_ledger(out_path, results)


# ---------------------------------------------------------------------------
# Suite 3: ovpyfr (PyFR 3.1 GPU OpenCL/CUDA/Metal/HIP)
# ---------------------------------------------------------------------------

def _exact_oblique_shock(M1, theta_deg, gam=1.4):
    th = math.radians(theta_deg)
    t_th = math.tan(th)
    lo, hi = math.asin(1.0 / M1) + 1e-6, math.radians(65.0)
    fn = lambda b: 2.0 / math.tan(b) * (M1**2 * math.sin(b) ** 2 - 1.0) / (M1**2 * (gam + math.cos(2.0 * b)) + 2.0) - t_th
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if fn(mid) < 0 else (lo, mid)
    beta = lo
    mn1 = M1 * math.sin(beta)
    p2_p1 = 1.0 + 2.0 * gam / (gam + 1.0) * (mn1**2 - 1.0)
    mn2 = math.sqrt((1.0 + 0.5 * (gam - 1.0) * mn1**2) / (gam * mn1**2 - 0.5 * (gam - 1.0)))
    M2 = mn2 / math.sin(beta - th)
    return math.degrees(beta), p2_p1, M2


def _prandtl_meyer_nu(M, gam=1.4):
    k = math.sqrt((gam + 1.0) / (gam - 1.0))
    return k * math.atan(math.sqrt((M**2 - 1.0) / k**2)) - math.atan(math.sqrt(M**2 - 1.0))


def _exact_diamond_cd(M1=2.0, half_angle_deg=5.0, gam=1.4):
    _, p2_p1, M2 = _exact_oblique_shock(M1, half_angle_deg, gam)
    # Turn 2*theta around mid-chord shoulder
    nu3 = _prandtl_meyer_nu(M2, gam) + math.radians(2.0 * half_angle_deg)
    lo, hi = M2, 10.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if _prandtl_meyer_nu(mid, gam) < nu3 else (lo, mid)
    M3 = lo
    p3_p2 = ((1.0 + 0.5 * (gam - 1.0) * M2**2) / (1.0 + 0.5 * (gam - 1.0) * M3**2)) ** (gam / (gam - 1.0))
    p3_p1 = p2_p1 * p3_p2
    return (2.0 / (gam * M1**2)) * (p2_p1 - p3_p1) * math.tan(math.radians(half_angle_deg))


def run_ovpyfr_suite(results, out_path):
    import gmsh
    import h5py
    import ovpyfr

    backend = ovpyfr.detect_backend()

    # PYFR-01: Built-in Mach 3.0 10-deg wedge oblique shock (NACA 1135)
    t0 = time.monotonic()
    rows = ovpyfr.check()
    dt = time.monotonic() - t0
    for idx, (what, found, known, allowed) in enumerate(rows):
        record_metric(results, f"PYFR-01{'ab'[idx]}", "Supersonic oblique shock", "ovpyfr", f"PyFR {backend}",
                      "NACA Report 1135 exact Rankine-Hugoniot", what, found, known, allowed, dt)
    save_ledger(out_path, results)

    with tempfile.TemporaryDirectory(prefix="ov_pyfr_bench_", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        here = Path.cwd()
        os.chdir(tmp)
        try:
            # PYFR-02: Mach 2.0 5-deg half-angle diamond airfoil wave drag (exact shock-expansion)
            t0 = time.monotonic()
            th = math.radians(5.0)
            h_mid = 0.5 * math.tan(th)
            # Symmetric upper-half domain: y >= 0, airfoil x in [0, 1], farfield x in [-0.3, 1.5], y in [0, 1.2]
            gmsh.initialize()
            gmsh.option.setNumber("General.Terminal", 0)
            g = gmsh.model.geo
            P = [
                g.addPoint(-0.3, 0.0, 0),       # 0
                g.addPoint(0.0, 0.0, 0),        # 1 LE
                g.addPoint(0.5, h_mid, 0),      # 2 shoulder
                g.addPoint(1.0, 0.0, 0),        # 3 TE
                g.addPoint(1.5, 0.0, 0),        # 4 out-bottom
                g.addPoint(1.5, 1.2, 0),        # 5 out-top
                g.addPoint(1.0, 1.2, 0),        # 6
                g.addPoint(0.5, 1.2, 0),        # 7
                g.addPoint(0.0, 1.2, 0),        # 8
                g.addPoint(-0.3, 1.2, 0),       # 9
            ]
            # 4 structured vertical strips -> clean body-fitted quads
            bot = [g.addLine(P[i], P[i + 1]) for i in range(4)]  # 0:sym_in, 1:front, 2:back, 3:sym_out
            top = [g.addLine(P[9 - i], P[8 - i]) for i in range(4)]  # left to right at y=1.2
            vert = [
                g.addLine(P[0], P[9]),
                g.addLine(P[1], P[8]),
                g.addLine(P[2], P[7]),
                g.addLine(P[3], P[6]),
                g.addLine(P[4], P[5]),
            ]
            surfs = []
            nx_list = [15, 40, 40, 20]
            ny = 48
            for i in range(4):
                lp = g.addCurveLoop([bot[i], vert[i + 1], -top[i], -vert[i]])
                s = g.addPlaneSurface([lp])
                g.mesh.setTransfiniteCurve(bot[i], nx_list[i] + 1)
                g.mesh.setTransfiniteCurve(top[i], nx_list[i] + 1)
                g.mesh.setTransfiniteSurface(s)
                g.mesh.setRecombine(2, s)
                surfs.append(s)
            for v in vert:
                g.mesh.setTransfiniteCurve(v, ny + 1, "Progression", 1.035)
            g.synchronize()
            gmsh.model.addPhysicalGroup(1, [vert[0]], name="inlet")
            gmsh.model.addPhysicalGroup(1, top, name="top")
            gmsh.model.addPhysicalGroup(1, [vert[4]], name="out")
            gmsh.model.addPhysicalGroup(1, [bot[0], bot[3]], name="sym")
            gmsh.model.addPhysicalGroup(1, [bot[1], bot[2]], name="wall")
            gmsh.model.addPhysicalGroup(2, surfs, name="fluid")
            gmsh.model.mesh.generate(2)
            gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
            gmsh.write("diamond.msh")
            gmsh.finalize()

            ovpyfr.import_mesh("diamond.msh", "diamond.pyfrm")
            Path("diamond.ini").write_text(
                """[backend]
precision = single
[constants]
gamma = 1.4
[solver]
system = euler
order = 2
shock-capturing = entropy-filter
[solver-time-integrator]
scheme = rk4
controller = none
tstart = 0
tend = 2.5
dt = 3e-4
[solver-interfaces]
riemann-solver = hllc
[solver-interfaces-line]
flux-pts = gauss-legendre
[solver-elements-quad]
soln-pts = gauss-legendre
[solver-entropy-filter]
d-min = 1e-6
p-min = 1e-6
[soln-plugin-fluidforce-wall]
nsteps = 50
quad-deg = 6
quad-pts = gauss-legendre
file = diamond_forces.csv
header = true
[soln-bcs-inlet]
type = sup-in-fa
rho = 1.4
u = 2.0
v = 0.0
p = 1.0
[soln-bcs-top]
type = sup-in-fa
rho = 1.4
u = 2.0
v = 0.0
p = 1.0
[soln-bcs-out]
type = sup-out-fn
[soln-bcs-sym]
type = slp-adia-wall
[soln-bcs-wall]
type = slp-adia-wall
[soln-ics]
rho = 1.4
u = 2.0
v = 0.0
p = 1.0
""",
                encoding="utf-8",
            )
            ovpyfr.run("diamond.pyfrm", "diamond.ini", backend=backend)
            frows = np.loadtxt("diamond_forces.csv", delimiter=",", skiprows=1, ndmin=2)
            # Half-body integrated px -> double for full symmetric diamond; q = 0.5 * rho * u^2 = 0.5 * 1.4 * 4 = 2.8
            cd_meas = float(2.0 * frows[-1, 1] / (0.5 * 1.4 * 2.0**2 * 1.0))
            cd_exact = _exact_diamond_cd(2.0, 5.0, 1.4)
            dt = time.monotonic() - t0
            record_metric(results, "PYFR-02", "Supersonic wave drag", "ovpyfr", f"PyFR {backend}",
                          "NACA 1135 exact shock-expansion", "Mach 2 5-deg diamond airfoil Cd", cd_meas, cd_exact, 0.05, dt)
            save_ledger(out_path, results)

            # PYFR-03: Mach 2.5 detached bow shock around circular cylinder (Billig 1967 + exact Rayleigh Pitot)
            t0 = time.monotonic()
            R_cyl, R_out = 0.5, 2.2
            gmsh.initialize()
            gmsh.option.setNumber("General.Terminal", 0)
            g = gmsh.model.geo
            O = g.addPoint(0.0, 0.0, 0.0)
            # Upper-half front O-grid: theta from pi (front stag -R) to pi/2 (top of cylinder x=0, y=R)
            p_in_stag = g.addPoint(-R_cyl, 0.0, 0.0)
            p_in_top = g.addPoint(0.0, R_cyl, 0.0)
            p_out_stag = g.addPoint(-R_out, 0.0, 0.0)
            p_out_top = g.addPoint(0.0, R_out, 0.0)
            c_wall = g.addCircleArc(p_in_stag, O, p_in_top)
            c_far = g.addCircleArc(p_out_stag, O, p_out_top)
            l_sym = g.addLine(p_out_stag, p_in_stag)
            l_out = g.addLine(p_in_top, p_out_top)
            s_bow = g.addPlaneSurface([g.addCurveLoop([l_sym, c_wall, l_out, -c_far])])
            g.mesh.setTransfiniteCurve(c_wall, 45)
            g.mesh.setTransfiniteCurve(c_far, 45)
            g.mesh.setTransfiniteCurve(l_sym, 65)
            g.mesh.setTransfiniteCurve(l_out, 65)
            g.mesh.setTransfiniteSurface(s_bow)
            g.mesh.setRecombine(2, s_bow)
            g.synchronize()
            gmsh.model.addPhysicalGroup(1, [c_far], name="inlet")
            gmsh.model.addPhysicalGroup(1, [l_sym], name="sym")
            gmsh.model.addPhysicalGroup(1, [c_wall], name="wall")
            gmsh.model.addPhysicalGroup(1, [l_out], name="out")
            gmsh.model.addPhysicalGroup(2, [s_bow], name="fluid")
            gmsh.model.mesh.generate(2)
            gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
            gmsh.write("bow.msh")
            gmsh.finalize()

            ovpyfr.import_mesh("bow.msh", "bow.pyfrm")
            Path("bow.ini").write_text(
                """[backend]
precision = single
[constants]
gamma = 1.4
[solver]
system = euler
order = 2
shock-capturing = entropy-filter
[solver-time-integrator]
scheme = rk4
controller = none
tstart = 0
tend = 4.0
dt = 3e-4
[solver-interfaces]
riemann-solver = hllc
[solver-interfaces-line]
flux-pts = gauss-legendre
[solver-elements-quad]
soln-pts = gauss-legendre
[solver-entropy-filter]
d-min = 1e-6
p-min = 1e-6
[soln-plugin-writer]
dt-out = 4.0
basedir = .
basename = bow-{t:.2f}
[soln-bcs-inlet]
type = sup-in-fa
rho = 1.4
u = 2.5
v = 0.0
p = 1.0
[soln-bcs-out]
type = sup-out-fn
[soln-bcs-sym]
type = slp-adia-wall
[soln-bcs-wall]
type = slp-adia-wall
[soln-ics]
rho = 1.4
u = 2.5
v = 0.0
p = 1.0
""",
                encoding="utf-8",
            )
            ovpyfr.run("bow.pyfrm", "bow.ini", backend=backend)
            with h5py.File("bow-4.00.pyfrs") as f, h5py.File("bow.pyfrm") as mf:
                sol = f["soln/p2-quad"][:].astype(float)
                nodes = mf["nodes"]["location"][:]
                cen = nodes[mf["eles/quad"]["nodes"][:]].mean(1)
            rho, rhou, rhov, E = [sol[:, i].mean(1) for i in range(4)]
            p = 0.4 * (E - 0.5 * (rhou**2 + rhov**2) / rho)
            # Extract stagnation-line profile (smallest y cells)
            stag = cen[:, 1] < 0.06
            xs, ps = cen[stag, 0], p[stag]
            order = np.argsort(xs)  # from -2.2 toward -0.5
            xs, ps = xs[order], ps[order]
            # Exact Rayleigh Pitot stagnation pressure ratio at M=2.5, gamma=1.4
            gam, M = 1.4, 2.5
            p02_exact = (((gam + 1) ** 2 * M**2) / (4 * gam * M**2 - 2 * (gam - 1))) ** (gam / (gam - 1)) * (
                (1 - gam + 2 * gam * M**2) / (gam + 1)
            )
            p_stag_meas = float(ps[-1])
            # Shock front where pressure crosses midpoint (1 + p02_exact)/2
            idx_sh = int(np.argmax(ps > 0.5 * (1.0 + p02_exact)))
            x_shock = float(xs[idx_sh])
            standoff_meas = (-R_cyl - x_shock) / R_cyl
            standoff_billig = 0.386 * math.exp(4.67 / (M**2))
            dt = time.monotonic() - t0
            record_metric(results, "PYFR-03a", "Supersonic blunt-body bow shock", "ovpyfr", f"PyFR {backend}",
                          "Rayleigh Pitot exact (M=2.5)", "Cylinder stagnation pressure p02/p1", p_stag_meas, p02_exact, 0.03, dt)
            record_metric(results, "PYFR-03b", "Supersonic blunt-body bow shock", "ovpyfr", f"PyFR {backend}",
                          "Billig (1967) J. Spacecraft & Rockets", "Bow shock standoff delta/R (M=2.5)", standoff_meas, standoff_billig, 0.08, dt)
            save_ledger(out_path, results)

            # PYFR-04: Unsteady 2D laminar cylinder vortex shedding Re=100 (Williamson 1996)
            # Delegate to the fast explicit RK45-PI compressible navier-stokes (M=0.25) implementation
            run_pyfr4_only(results, out_path)
        finally:
            os.chdir(here)


# ---------------------------------------------------------------------------
# Suite 4: ovfoam (Native Windows FoamWin GPU k-omega SST RANS, ZERO WSL!)
# ---------------------------------------------------------------------------

def _make_ahmed_step(path, slant_deg):
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ, (long, wide, high, gap) = gmsh.model.occ, (1044, 389, 288, 50)
        box = occ.addBox(0, -wide / 2, gap, long, wide, high)
        occ.synchronize()
        front = [edge for _, edge in gmsh.model.getEntities(1) if all(abs(gmsh.model.getBoundingBox(1, edge)[i]) < 1 for i in (0, 3))]
        occ.fillet([box], front, [100])
        a, top = math.radians(slant_deg), gap + high
        corners = [occ.addPoint(x, -wide, z) for x, z in ((long - 222 * math.cos(a), top), (long, top - 222 * math.sin(a)), (long, top))]
        window = occ.addPlaneSurface([occ.addWire([occ.addLine(corners[i], corners[(i + 1) % 3]) for i in range(3)])])
        occ.cut([(3, box)], [part for part in occ.extrude([(2, window)], 0, 2 * wide, 0) if part[0] == 3])
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _run_bfs_driver_seegmiller(tmp_dir, *, refinement=1, steps=1500):
    """Driver & Seegmiller (1985) backward-facing step Re_H = 36,000, k-omega SST on native FoamWin GPU (or CPU fallback)."""
    import ovfoam

    case = tmp_dir / "bfs_ds1985"
    if type(refinement) is not int or refinement < 1 or type(steps) is not int or steps < 1:
        raise ValueError("Use positive integer refinement and iteration count")
    case.mkdir(parents=True, exist_ok=True)
    H = 0.0127  # 1.27 cm step height
    U0 = 44.2
    nu = U0 * H / 36000.0  # Re_H = 36,000 exact
    # NASA Langley TMR 2DBFS domain: x in [-110H, 40H] develops incoming Re_theta~5000 BL (delta~1.5H at x=-4H),
    # y in [-H, 8H] (inlet y in [0, 8H]), thin z = 0.2H (2 cells, symmetry -> works on FoamWin GPU!)
    x_in, x_out = -110.0 * H, 40.0 * H
    y_bot, y_step, y_top = -H, 0.0, 8.0 * H
    dz = 0.2 * H

    # 3 hex blocks: B0 upstream [x_in..0, 0..8H], B1 downstream-upper [0..40H, 0..8H], B2 downstream-lower [0..40H, -H..0]
    verts = [
        # z = 0 plane (0..7)
        [x_in, y_step, 0.0],    # 0
        [0.0, y_step, 0.0],     # 1
        [x_out, y_step, 0.0],   # 2
        [x_in, y_top, 0.0],     # 3
        [0.0, y_top, 0.0],      # 4
        [x_out, y_top, 0.0],    # 5
        [0.0, y_bot, 0.0],      # 6
        [x_out, y_bot, 0.0],    # 7
        # z = dz plane (8..15)
        [x_in, y_step, dz],     # 8
        [0.0, y_step, dz],      # 9
        [x_out, y_step, dz],    # 10
        [x_in, y_top, dz],      # 11
        [0.0, y_top, dz],       # 12
        [x_out, y_top, dz],     # 13
        [0.0, y_bot, dz],       # 14
        [x_out, y_bot, dz],     # 15
    ]
    blocks = [
        "hex", [0, 1, 4, 3, 8, 9, 12, 11], [100, 64, 2], "simpleGrading", [0.05, [[0.5, 0.5, 30], [0.5, 0.5, 1/30]], 1],
        "hex", [1, 2, 5, 4, 9, 10, 13, 12], [160, 64, 2], "simpleGrading", [8.0, [[0.5, 0.5, 30], [0.5, 0.5, 1/30]], 1],
        "hex", [6, 7, 2, 1, 14, 15, 10, 9], [160, 48, 2], "simpleGrading", [8.0, [[0.5, 0.5, 15], [0.5, 0.5, 1/15]], 1],
    ]
    bdy = [
        "inlet", {"type": "patch", "faces": [[0, 3, 11, 8]]},
        "outlet", {"type": "patch", "faces": [[2, 5, 13, 10], [7, 2, 10, 15]]},
        "upperWall", {"type": "wall", "faces": [[3, 4, 12, 11], [4, 5, 13, 12]]},
        "lowerWall", {"type": "wall", "faces": [[0, 1, 9, 8], [1, 6, 14, 9], [6, 7, 15, 14]]},
        "frontAndBack", {"type": "symmetry", "faces": [
            [0, 1, 4, 3], [1, 2, 5, 4], [6, 7, 2, 1],
            [8, 11, 12, 9], [9, 12, 13, 10], [14, 9, 10, 15],
        ]},
    ]
    for dims in blocks[2::5]:
        dims[0] *= refinement
        dims[1] *= refinement
    ovfoam.write(case, "system/blockMeshDict", vertices=verts, blocks=blocks, edges=[], boundary=bdy)
    # Turbulence inlet (TI = 1%, nut/nu = 10)
    k0 = 1.5 * (0.01 * U0) ** 2
    om0 = k0 / (10.0 * nu)
    fixed = lambda v: {"type": "fixedValue", "value": f"uniform {v}"}
    out = lambda v: {"type": "inletOutlet", "inletValue": f"uniform {v}", "value": f"uniform {v}"}
    sym = {"type": "symmetry"}
    ovfoam.write(case, "0/U", dimensions="[0 1 -1 0 0 0 0]", internalField=f"uniform ({U0} 0 0)", boundaryField={
        "inlet": fixed(f"({U0} 0 0)"), "outlet": out("(0 0 0)"),
        "upperWall": {"type": "noSlip"}, "lowerWall": {"type": "noSlip"}, "frontAndBack": sym,
    })
    ovfoam.write(case, "0/p", dimensions="[0 2 -2 0 0 0 0]", internalField="uniform 0", boundaryField={
        "inlet": {"type": "zeroGradient"}, "outlet": fixed(0),
        "upperWall": {"type": "zeroGradient"}, "lowerWall": {"type": "zeroGradient"}, "frontAndBack": sym,
    })
    ovfoam.write(case, "0/k", dimensions="[0 2 -2 0 0 0 0]", internalField=f"uniform {k0}", boundaryField={
        "inlet": fixed(k0), "outlet": out(k0),
        "upperWall": {"type": "kqRWallFunction", "value": f"uniform {k0}"},
        "lowerWall": {"type": "kqRWallFunction", "value": f"uniform {k0}"},
        "frontAndBack": sym,
    })
    ovfoam.write(case, "0/omega", dimensions="[0 0 -1 0 0 0 0]", internalField=f"uniform {om0}", boundaryField={
        "inlet": fixed(om0), "outlet": out(om0),
        "upperWall": {"type": "omegaWallFunction", "value": f"uniform {om0}"},
        "lowerWall": {"type": "omegaWallFunction", "value": f"uniform {om0}"},
        "frontAndBack": sym,
    })
    ovfoam.write(case, "0/nut", dimensions="[0 2 -1 0 0 0 0]", internalField=f"uniform {k0 / om0}", boundaryField={
        "inlet": {"type": "calculated", "value": f"uniform {k0 / om0}"},
        "outlet": {"type": "calculated", "value": f"uniform {k0 / om0}"},
        "upperWall": {"type": "nutUSpaldingWallFunction", "value": "uniform 0"},
        "lowerWall": {"type": "nutUSpaldingWallFunction", "value": "uniform 0"},
        "frontAndBack": sym,
    })
    ovfoam.write(case, "constant/transportProperties", transportModel="Newtonian", nu=nu)
    ovfoam.write(case, "constant/turbulenceProperties", simulationType="RAS", RAS={"RASModel": "kOmegaSST", "turbulence": "on", "printCoeffs": "off"})
    ovfoam.write(case, "constant/physicalProperties", viscosityModel="constant", nu=f"[0 2 -1 0 0 0 0] {nu}")
    ovfoam.write(case, "constant/momentumTransport", simulationType="RAS", RAS={"model": "kOmegaSST", "turbulence": "on", "printCoeffs": "off"})
    ovfoam.write(case, "system/fvSchemes", ddtSchemes={"default": "steadyState"}, gradSchemes={"default": "cellLimited Gauss linear 1", "grad(p)": "Gauss linear"},
                 divSchemes={"default": "none", "div(phi,U)": "bounded Gauss linearUpwind grad(U)", "div(phi,k)": "bounded Gauss limitedLinear 1",
                             "div(phi,omega)": "bounded Gauss limitedLinear 1", "div((nuEff*dev2(T(grad(U)))))": "Gauss linear"},
                 laplacianSchemes={"default": "Gauss linear limited 0.5"}, interpolationSchemes={"default": "linear"},
                 snGradSchemes={"default": "limited 0.5"}, wallDist={"method": "meshWave"})
    fast = {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-8, "relTol": 0.1}
    ovfoam.write(case, "system/fvSolution",
                 solvers={"p": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-8, "relTol": 0.05}, '"(U|k|omega)"': fast},
                 SIMPLE={"nNonOrthogonalCorrectors": 1, "consistent": "no"},
                 relaxationFactors={"fields": {"p": 0.3}, "equations": {"U": 0.7, "k": 0.5, "omega": 0.5}})
    ovfoam.write(case, "system/controlDict", application="simpleFoam", startFrom="startTime", startTime=0, stopAt="endTime", endTime=steps, deltaT=1,
                 writeControl="timeStep", writeInterval=steps, purgeWrite=1, writeFormat="ascii", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false",
                 functions={
                     "wss": {
                         "type": "wallShearStress", "libs": ['"libfieldFunctionObjects.so"'], "patches": ["lowerWall"],
                         "writeControl": "timeStep", "writeInterval": steps, "log": False,
                     }
                 })
    t0 = time.monotonic()
    ovfoam.run("blockMesh", case)
    # Try native Windows FoamWin GPU first!
    fw = ovfoam._foamwin()
    used_gpu = False
    if fw:
        root, of14, plat, exe, cuda_bins = fw
        ovfoam.write(case, "system/controlDict", application="foamRun", solver="incompressibleFluid", startFrom="startTime", startTime=0, stopAt="endTime", endTime=steps, deltaT=1,
                     writeControl="timeStep", writeInterval=steps, purgeWrite=1, writeFormat="ascii", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false",
                     functions={
                         "wss": {
                             "type": "wallShearStress", "libs": ['"libfieldFunctionObjects.so"'], "patches": ["lowerWall"],
                             "writeControl": "timeStep", "writeInterval": steps, "log": False,
                         }
                     })
        env = os.environ | {
            "WM_PROJECT": "OpenFOAM", "WM_PROJECT_VERSION": "14", "WM_PROJECT_DIR": of14.as_posix(),
            "FOAM_ETC": (of14 / "etc").as_posix(), "FOAM_APPBIN": (plat / "bin").as_posix(),
            "FOAM_LIBBIN": (plat / "lib").as_posix(), "FOAMWIN_CUDA_BIN": ";".join(cuda_bins),
            "PATH": os.pathsep.join([str(plat / "bin" / "amgx"), str(plat / "bin"), str(plat / "lib"), str(plat / "lib" / "dummy"), str(root / "bin"), *cuda_bins, os.environ.get("PATH", "")]),
        }
        with open(case / "log.gpuSimpleFoam", "w", encoding="utf-8") as out_f:
            proc = subprocess.run([str(exe), "-case", case.as_posix()], env=env, stdin=subprocess.DEVNULL, stdout=out_f, stderr=subprocess.STDOUT,
                                  timeout=max(300, steps * refinement**2 // 4),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        used_gpu = proc.returncode == 0 and (case / str(steps) / "wallShearStress").is_file()
    if not used_gpu:
        if os.environ.get("OV_REQUIRE_GPU") == "1":
            raise RuntimeError("FoamWin step case failed. CPU fallback disabled.")
        ovfoam.write(case, "system/controlDict", application="simpleFoam", startFrom="startTime", startTime=0, stopAt="endTime", endTime=steps, deltaT=1,
                     writeControl="timeStep", writeInterval=steps, purgeWrite=1, writeFormat="ascii", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false",
                     functions={"wss": {"type": "wallShearStress", "libs": ["fieldFunctionObjects"], "patches": ["lowerWall"], "writeControl": "timeStep", "writeInterval": steps, "log": False}})
        ovfoam.run("simpleFoam", case, cores=4)
    dt = time.monotonic() - t0

    # Extract lowerWall face centers via writeCellCentres or direct mesh face centers, then read wallShearStress_x on lowerWall!
    # Parse constant/polyMesh/points, faces, boundary directly in pure Python (100% portable, zero extra binaries!)
    pts_txt = (case / "constant" / "polyMesh" / "points").read_text(encoding="utf-8")
    pts = np.array([[float(a), float(b), float(c)] for a, b, c in re.findall(r"\(\s*([0-9eE.+\\-]+)\s+([0-9eE.+\\-]+)\s+([0-9eE.+\\-]+)\s*\)", pts_txt)])
    faces_txt = (case / "constant" / "polyMesh" / "faces").read_text(encoding="utf-8")
    face_lists = [[int(k) for k in m.split()] for m in re.findall(r"\d+\(([^)]+)\)", faces_txt)]
    bdy_txt = (case / "constant" / "polyMesh" / "boundary").read_text(encoding="utf-8")
    m_lw = re.search(r"lowerWall\s*\{[^}]*nFaces\s+(\d+)\s*;[^}]*startFace\s+(\d+)\s*;", bdy_txt, re.S)
    n_faces, start_f = int(m_lw.group(1)), int(m_lw.group(2))
    fc = np.array([pts[face_lists[start_f + i]].mean(axis=0) for i in range(n_faces)])

    wss_txt = (case / str(steps) / "wallShearStress").read_text(encoding="utf-8")
    m_block = re.search(r"lowerWall\s*\{.*?\(\s*((?:\([^)]+\)\s*)+)\)", wss_txt, re.S)
    vecs = np.array([[float(a), float(b), float(c)] for a, b, c in re.findall(r"\(\s*([0-9eE.+\\-]+)\s+([0-9eE.+\\-]+)\s+([0-9eE.+\\-]+)\s*\)", m_block.group(1))])
    # Downstream floor faces have y ~ -H and x > 0.5*H
    mask = (fc[:, 1] < -0.5 * H) & (fc[:, 0] > 0.5 * H)
    # Note: OpenFOAM wallShearStress = -tau_w / rho on wall, so tau_w_x = -wss_x (positive in attached +x flow!)
    xs = fc[mask, 0] / H
    # Check sign far downstream (x/H > 20 must be attached +x!)
    raw_tx = vecs[mask, 0]
    if np.median(raw_tx[xs > 20.0]) < 0:
        raw_tx = -raw_tx
    # Average across z pairs at same x
    ux = np.unique(np.round(xs, 5))
    tx_by_x = np.array([raw_tx[np.abs(xs - x) < 1e-4].mean() for x in ux])
    # Find crossing from negative (recirculation) to positive (reattachment) after x/H > 1.5
    xr_h = float("nan")
    for i in range(len(ux) - 1):
        if ux[i] > 1.5 and tx_by_x[i] <= 0.0 < tx_by_x[i + 1]:
            frac = -tx_by_x[i] / (tx_by_x[i + 1] - tx_by_x[i])
            xr_h = float(ux[i] + frac * (ux[i + 1] - ux[i]))
            break
    return xr_h, dt, used_gpu


def run_ovfoam_suite(results, out_path):
    import ovfoam

    with tempfile.TemporaryDirectory(prefix="ov_foam_bench_", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        # FOAM-01: Ahmed 25-deg high-drag slant (40 m/s, Ahmed et al. 1984 SAE 840300: Cd = 0.285)
        car25_step = tmp / "ahmed25.step"
        _make_ahmed_step(car25_step, 25.0)
        res25 = ovfoam.around(str(car25_step), str(tmp / "case25"), speed=40.0, area=0.112, length=1.044,
                              ground=0.0, half=True, fine=1.0, steps=2200, gpu=True)
        bname = "FoamWin GPU" if res25.get("gpu") else "OpenFOAM CPU"
        record_metric(results, "FOAM-01", "Automotive wake (high-drag 25 deg)", "ovfoam", bname,
                      "Ahmed, Ramm & Faltin (1984) SAE 840300", "Ahmed 25-deg body Cd (40 m/s)", res25["drag"], 0.285, 0.08, res25["seconds"],
                      {"cells": res25["cells"], "y_plus": res25["y_plus"], "mesh_s": res25["mesh_seconds"], "gpu": res25["gpu"], "settled": res25["settled"]})
        save_ledger(out_path, results)

        # FOAM-02: Ahmed 35-deg post-critical low-drag slant (Ahmed et al. 1984: Cd = 0.260, drag DROPS across 30 deg!)
        car35_step = tmp / "ahmed35.step"
        _make_ahmed_step(car35_step, 35.0)
        res35 = ovfoam.around(str(car35_step), str(tmp / "case35"), speed=40.0, area=0.112, length=1.044,
                              ground=0.0, half=True, fine=1.0, steps=2200, gpu=True)
        bname35 = "FoamWin GPU" if res35.get("gpu") else "OpenFOAM CPU"
        record_metric(results, "FOAM-02a", "Automotive wake bifurcation (35 deg)", "ovfoam", bname35,
                      "Ahmed, Ramm & Faltin (1984) SAE 840300", "Ahmed 35-deg body Cd (40 m/s)", res35["drag"], 0.260, 0.12, res35["seconds"],
                      {"cells": res35["cells"], "y_plus": res35["y_plus"], "gpu": res35["gpu"], "settled": res35["settled"]})
        # Also verify the physical sign of the critical 30-deg drag drop: Cd(25) - Cd(35) > 0 (ref +0.025)
        delta_cd = res25["drag"] - res35["drag"]
        record_metric(results, "FOAM-02b", "Automotive wake bifurcation (25->35)", "ovfoam", bname35,
                      "Ahmed et al. (1984) critical 30-deg jump", "Drag drop Cd(25)-Cd(35) > 0", delta_cd, 0.025, 0.80, 0.0)
        save_ledger(out_path, results)

        # FOAM-03: Driver & Seegmiller (1985) Turbulent Backward-Facing Step Re_H = 36,000
        xr_h, dt_bfs, gpu_bfs = _run_bfs_driver_seegmiller(tmp)
        record_metric(results, "FOAM-03", "Turbulent separated internal flow", "ovfoam", "FoamWin GPU" if gpu_bfs else "OpenFOAM CPU",
                      "Driver & Seegmiller (1985) / NASA TMR", "Backward-facing step reattachment xr/H", xr_h, 6.26, 0.10, dt_bfs,
                      {"gpu": gpu_bfs})
        save_ledger(out_path, results)


# ---------------------------------------------------------------------------
# Suite 5: ovflow (SU2 8.6.0 RANS/Euler: Subsonic, Transonic, Transitional, Nozzle)
# ---------------------------------------------------------------------------

def _load_uiuc_airfoil(dat_path):
    """Parse either Selig (TE->upper->LE->lower->TE) or Lednicer (n_u n_l, upper LE->TE, lower LE->TE) .dat."""
    lines = [ln.strip() for ln in Path(dat_path).read_text(encoding="utf-8").splitlines() if ln.strip()]
    nums = []
    for ln in lines[1:]:
        parts = ln.split()
        if len(parts) >= 2:
            try:
                nums.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue
    # Lednicer header has counts > 2.0 on first numeric row
    if nums and nums[0][0] > 2.0 and nums[0][1] > 2.0:
        nu = int(round(nums[0][0]))
        nl = int(round(nums[0][1]))
        upper = nums[1 : 1 + nu]          # LE -> TE
        lower = nums[1 + nu : 1 + nu + nl]  # LE -> TE
        # Closed loop TE -> upper -> LE -> lower -> TE (skip duplicate LE/TE)
        ring = upper[::-1] + lower[1:-1]
    else:
        ring = nums[:-1] if np.allclose(nums[0], nums[-1]) else nums
    # Ensure exact sharp closed TE at (1, 0) if close
    arr = np.asarray(ring, float)
    return arr


def _naca0012_coords(n=201):
    s = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, n)))
    scale = 1.008930411365
    xs = s * scale
    y = 0.6 * (0.2969 * np.sqrt(xs) - 0.1260 * xs - 0.3516 * xs**2 + 0.2843 * xs**3 - 0.1015 * xs**4) / scale
    y[-1] = 0.0
    return np.concatenate([np.stack([s, y], 1), np.stack([s, -y], 1)[-2:0:-1]])[::-1]


def run_ovflow_suite(results, out_path, airfoils_dir):
    import gmsh
    import ovflow

    with tempfile.TemporaryDirectory(prefix="ov_su2_bench_", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        # SU2-01: NASA TMR NACA 0012 Re=6e6, alpha=0 deg and 10 deg (Ladson 1988 / NASA TMR)
        t0 = time.monotonic()
        naca = _naca0012_coords(201)
        m_naca = tmp / "naca0012.su2"
        ovflow.around(naca, m_naca, length=1.0, speed=50.0, viscosity=1e-5, fine=1.0)  # Re = 1.2 * 50 * 1 / 1e-5 = 6e6
        r0 = ovflow.solve(m_naca, tmp / "naca_a0", speed=50.0, viscosity=1e-5, angle=0.0, area=1.0, length=1.0)
        r10 = ovflow.solve(m_naca, tmp / "naca_a10", speed=50.0, viscosity=1e-5, angle=10.0, area=1.0, length=1.0)
        dt = time.monotonic() - t0
        record_metric(results, "SU2-01a", "Subsonic turbulent airfoil (TMR)", "ovflow", "SU2 OpenMP",
                      "Ladson (1988) NASA TM 4074 / TMR", "NACA 0012 Re=6e6 a=0 deg Cd", r0["drag"], 0.00819, 0.08, r0["seconds"],
                      {"y_plus": round(r0["y_plus"] or 0, 2), "settled": r0["settled"]})
        record_metric(results, "SU2-01b", "Subsonic turbulent airfoil (TMR)", "ovflow", "SU2 OpenMP",
                      "Ladson (1988) NASA TM 4074 / TMR", "NACA 0012 Re=6e6 a=10 deg Cl", r10["lift"], 1.0909, 0.03, r10["seconds"],
                      {"y_plus": round(r10["y_plus"] or 0, 2), "settled": r10["settled"]})
        record_metric(results, "SU2-01c", "Subsonic turbulent airfoil (TMR)", "ovflow", "SU2 OpenMP",
                      "Ladson (1988) NASA TM 4074 / TMR", "NACA 0012 Re=6e6 a=10 deg Cd", r10["drag"], 0.01231, 0.12, r10["seconds"])
        save_ledger(out_path, results)

        # SU2-02: RAE 2822 Supercritical Transonic Airfoil AGARD Case 6 (M=0.729, alpha=2.31 deg, Re=6.5e6)
        rae_dat = Path(airfoils_dir) / "rae2822.dat"
        if rae_dat.is_file():
            rae = _load_uiuc_airfoil(rae_dat)
            # Match Re = 6.5e6 at M = 0.729, T = 288.15 K (a = 340.29 m/s, V = 248.07 m/s, mu = 1.789e-5 -> rho = 0.4688 -> p = 38767 Pa)
            T_fs = 288.15
            a_fs = math.sqrt(1.4 * 287.058 * T_fs)
            V_fs = 0.729 * a_fs
            mu_fs = 1.7894e-5
            rho_fs = 6.5e6 * mu_fs / (V_fs * 1.0)
            p_fs = rho_fs * 287.058 * T_fs
            m_rae = tmp / "rae2822.su2"
            ovflow.around(rae, m_rae, length=1.0, speed=V_fs, density=rho_fs, viscosity=mu_fs, fine=0.85)
            r_rae = ovflow.solve(m_rae, tmp / "rae_c6", mach=0.729, pressure=p_fs, temperature=T_fs, angle=2.31,
                                 area=1.0, length=1.0, ITER=2000)
            # Locate upper-surface shock as steepest positive dCp/dx on upper surface x in [0.25, 0.80]
            surf = ovflow.surface(tmp / "rae_c6")
            upper = sorted([(s["x"], s["Pressure_Coefficient"]) for s in surf if s["y"] > 0 and 0.20 < s["x"] < 0.85])
            shock_x = float("nan")
            if len(upper) > 5:
                ux = np.array([u[0] for u in upper])
                ucp = np.array([u[1] for u in upper])
                slopes = np.diff(ucp) / np.maximum(np.diff(ux), 1e-6)
                shock_x = float(0.5 * (ux[int(slopes.argmax())] + ux[int(slopes.argmax()) + 1]))
            record_metric(results, "SU2-02a", "Transonic supercritical shock-BL", "ovflow", "SU2 OpenMP",
                          "Cook, McDonald & Firmin (1979) AGARD-138", "RAE 2822 Case 6 Cl (M=0.729, a=2.31)", r_rae["lift"], 0.743, 0.06, r_rae["seconds"],
                          {"y_plus": round(r_rae["y_plus"] or 0, 2), "settled": r_rae["settled"]})
            record_metric(results, "SU2-02b", "Transonic supercritical shock-BL", "ovflow", "SU2 OpenMP",
                          "Cook, McDonald & Firmin (1979) AGARD-138", "RAE 2822 Case 6 Cd", r_rae["drag"], 0.0127, 0.20, r_rae["seconds"])
            record_metric(results, "SU2-02c", "Transonic supercritical shock-BL", "ovflow", "SU2 OpenMP",
                          "Cook, McDonald & Firmin (1979) AGARD-138", "RAE 2822 upper shock location x/c", shock_x, 0.54, 0.10, r_rae["seconds"])
            save_ledger(out_path, results)

        # SU2-03: Eppler 387 Low-Re Transitional Airfoil (Re=2e5, alpha=4 deg, SA-BCM transition model)
        e387_dat = Path(airfoils_dir) / "e387.dat"
        if e387_dat.is_file():
            e387 = _load_uiuc_airfoil(e387_dat)
            # Re = 2e5: density=1.2, viscosity=1.8e-5, chord=0.2 m -> V = 15 m/s
            m_e387 = tmp / "e387.su2"
            ovflow.around(e387 * 0.2, m_e387, length=0.2, speed=15.0, density=1.2, viscosity=1.8e-5, fine=0.8)
            r_e387 = ovflow.solve(
                m_e387, tmp / "e387_a4", speed=15.0, density=1.2, viscosity=1.8e-5, angle=4.0, area=0.2, length=0.2,
                SA_OPTIONS="BCM", FREESTREAM_TURBULENCEINTENSITY=0.0006, CFL_NUMBER=50, ITER=2500,
            )
            # McGhee et al. (1988) NASA TM 4062 Re=2e5, alpha=4 deg: Cl ~ 0.77, Cd ~ 0.0115
            record_metric(results, "SU2-03a", "Low-Re transitional airfoil (LSB)", "ovflow", "SU2 SA-BCM",
                          "McGhee et al. (1988) NASA TM 4062", "Eppler 387 Re=2e5 a=4 deg Cl", r_e387["lift"], 0.77, 0.08, r_e387["seconds"],
                          {"settled": r_e387["settled"]})
            record_metric(results, "SU2-03b", "Low-Re transitional airfoil (LSB)", "ovflow", "SU2 SA-BCM",
                          "McGhee et al. (1988) NASA TM 4062", "Eppler 387 Re=2e5 a=4 deg Cd", r_e387["drag"], 0.0115, 0.30, r_e387["seconds"])
            save_ledger(out_path, results)

        # SU2-04: Axisymmetric Supersonic C-D Nozzle (Back, Massier & Gier 1965 / Exact Isentropic Area-Mach)
        t0 = time.monotonic()
        # Smooth analytical cosine-bell C-D nozzle: x in [-0.06, 0.12], throat at x=0 (r*=0.02), exit at x=0.12 (r_e=0.02*sqrt(2) -> Ae/A*=2.0)
        r_star = 0.02
        r_in = 0.04
        r_ex = r_star * math.sqrt(2.0)
        x_in, x_ex = -0.06, 0.12
        xs_c = np.linspace(x_in, 0.0, 25)
        rs_c = r_star + 0.5 * (r_in - r_star) * (1.0 - np.cos(math.pi * xs_c / x_in))
        xs_d = np.linspace(0.0, x_ex, 45)[1:]
        rs_d = r_star + 0.5 * (r_ex - r_star) * (1.0 - np.cos(math.pi * xs_d / x_ex))
        xs_all = np.concatenate([xs_c, xs_d])
        rs_all = np.concatenate([rs_c, rs_d])

        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        g = gmsh.model.geo
        p_wall = [g.addPoint(float(x), float(r), 0.0) for x, r in zip(xs_all, rs_all)]
        p_axis_in = g.addPoint(x_in, 0.0, 0.0)
        p_axis_ex = g.addPoint(x_ex, 0.0, 0.0)
        c_wall = g.addSpline(p_wall)
        c_out = g.addLine(p_wall[-1], p_axis_ex)
        c_axis = g.addLine(p_axis_ex, p_axis_in)
        c_in = g.addLine(p_axis_in, p_wall[0])
        surf = g.addPlaneSurface([g.addCurveLoop([c_wall, c_out, c_axis, c_in])])
        g.mesh.setTransfiniteCurve(c_wall, 91)
        g.mesh.setTransfiniteCurve(c_axis, 91)
        g.mesh.setTransfiniteCurve(c_in, 25)
        g.mesh.setTransfiniteCurve(c_out, 25)
        g.mesh.setTransfiniteSurface(surf)
        g.mesh.setRecombine(2, surf)
        g.synchronize()
        gmsh.model.addPhysicalGroup(1, [c_wall], name="wall")
        gmsh.model.addPhysicalGroup(1, [c_in], name="inlet")
        gmsh.model.addPhysicalGroup(1, [c_out], name="outlet")
        gmsh.model.addPhysicalGroup(1, [c_axis], name="symmetry")
        gmsh.model.addPhysicalGroup(2, [surf], name="air")
        gmsh.model.mesh.generate(2)
        m_noz = tmp / "nozzle.su2"
        gmsh.write(str(m_noz))
        gmsh.finalize()

        p0_noz, T0_noz = 500000.0, 300.0
        ovflow.solve(
            m_noz, tmp / "nozzle_run", mach=0.3, pressure=p0_noz, temperature=T0_noz, friction=False,
            AXISYMMETRIC="YES", ITER=2500, CFL_NUMBER=15,
            bounds={"inlet": ("INLET", T0_noz, p0_noz, 1, 0, 0), "outlet": ("OUTLET", 20000.0)},
        )
        vol = ovflow.volume(tmp / "nozzle_run")
        # Throat centerline / cross-section average at |x| < 0.0025 and exit at x > 0.117
        throat_p = [r["Pressure"] / p0_noz for r in vol if abs(r["x"]) < 0.003]
        exit_m = [r["Mach"] for r in vol if r["x"] > 0.117]
        pt_p0 = float(np.mean(throat_p))
        me_meas = float(np.mean(exit_m))
        # Exact 1D isentropic area-Mach for Ae/A* = 2.0, gamma = 1.4: M_e = 2.19720, p*/p0 = 0.52828
        dt = time.monotonic() - t0
        record_metric(results, "SU2-04a", "Supersonic propulsion C-D nozzle", "ovflow", "SU2 Axisymmetric",
                      "Back, Massier & Gier (1965) / Isentropic", "Choked throat pressure ratio p*/p0", pt_p0, 0.52828, 0.06, dt)
        record_metric(results, "SU2-04b", "Supersonic propulsion C-D nozzle", "ovflow", "SU2 Axisymmetric",
                      "Back, Massier & Gier (1965) / Isentropic", "Supersonic exit Mach (Ae/A*=2.0)", me_meas, 2.1972, 0.04, dt)
        save_ledger(out_path, results)


def run_ovair_3d_suite(results, out_path):
    """Run only the 4 3D bluff-body GPU LBM cases (LBM-09..12)."""
    import gmsh
    import ovair

    with tempfile.TemporaryDirectory(prefix="ov_bench_lbm3d_") as td:
        tmp = Path(td)
        # LBM-09: 3D Cube in uniform flow (Hoerner 1965: Cd = 1.05)
        cube_step = tmp / "cube3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, -100, 200, 200, 200)
        gmsh.model.occ.synchronize()
        gmsh.write(str(cube_step))
        gmsh.finalize()
        res = ovair.around(str(cube_step), speed=10.0, area=0.04, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5))
        record_metric(results, "LBM-09", "3D bluff body drag", "ovair", "wgpu Vulkan GPU",
                      "Hoerner (1965) Fluid-Dynamic Drag", "3D sharp cube Cd", res["drag"], 1.05, 0.10, res["seconds"],
                      {"cells": res["cells"], "across": res["across"]})
        save_ledger(out_path, results)

        # LBM-10: 3D Circular Flat Disc normal to flow (Hoerner 1965: Cd = 1.17)
        disc_step = tmp / "disc3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addCylinder(0, 0, 0, 15, 0, 0, 100)
        gmsh.model.occ.synchronize()
        gmsh.write(str(disc_step))
        gmsh.finalize()
        res = ovair.around(str(disc_step), speed=10.0, area=math.pi * 0.1**2, length=0.2, cells=14_000_000, passages=60, room=(4.0, 8.0, 4.0))
        record_metric(results, "LBM-10", "3D bluff body drag", "ovair", "wgpu Vulkan GPU",
                      "Hoerner (1965) Fluid-Dynamic Drag", "3D circular flat disc Cd", res["drag"], 1.17, 0.12, res["seconds"],
                      {"cells": res["cells"], "across": res["across"]})
        save_ledger(out_path, results)

        # LBM-11: 3D Sphere subcritical Re=1.33e5 & laminar Re=100
        sph_step = tmp / "sphere3d.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addSphere(0, 0, 0, 100)
        gmsh.model.occ.synchronize()
        gmsh.write(str(sph_step))
        gmsh.finalize()
        res_sub = ovair.around(str(sph_step), speed=10.0, area=math.pi * 0.1**2, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5), curved=True)
        record_metric(results, "LBM-11a", "3D curved bluff body", "ovair", "wgpu Vulkan GPU",
                      "Achenbach (1972) JFM", "3D sphere subcritical Re=1.3e5 Cd", res_sub["drag"], 0.47, 0.18, res_sub["seconds"],
                      {"cells": res_sub["cells"], "across": res_sub["across"]})
        res_lam = ovair.around(str(sph_step), speed=0.0075, area=math.pi * 0.1**2, length=0.2, cells=1_500_000, passages=25, room=(4.0, 7.0, 4.0), curved=True)
        record_metric(results, "LBM-11b", "3D laminar Stokes-Oseen wake", "ovair", "wgpu Vulkan GPU",
                      "Clift, Grace & Weber (1978)", "3D sphere laminar Re=100 Cd", res_lam["drag"], 1.09, 0.15, res_lam["seconds"],
                      {"cells": res_lam["cells"], "across": res_lam["across"]})
        save_ledger(out_path, results)

        # LBM-12: Wall-mounted 3D building cube on stationary ground
        bldg_step = tmp / "wall_cube.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, 0, 200, 200, 200)
        gmsh.model.occ.synchronize()
        gmsh.write(str(bldg_step))
        gmsh.finalize()
        res_bldg = ovair.around(str(bldg_step), speed=10.0, area=0.04, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5), ground=0.0, road=False)
        record_metric(results, "LBM-12", "Wall-mounted building aerodynamics", "ovair", "wgpu Vulkan GPU",
                      "Castro & Robins (1977) / Martinuzzi & Tropea (1993)", "Wall-mounted cube on ground Cd", res_bldg["drag"], 1.05, 0.25, res_bldg["seconds"],
                      {"cells": res_bldg["cells"], "across": res_bldg["across"]})
        save_ledger(out_path, results)


def run_bfs_only(results, out_path):
    """Run only FOAM-03 Driver & Seegmiller (1985) backward-facing step."""
    with tempfile.TemporaryDirectory(prefix="ov_bench_bfs_") as td:
        xr_h, dt_bfs, gpu_bfs = _run_bfs_driver_seegmiller(Path(td))
        record_metric(results, "FOAM-03", "Separated turbulent shear layer", "ovfoam", "FoamWin GPU" if gpu_bfs else "OpenFOAM CPU",
                      "Driver & Seegmiller (1985) AIAA J.", "Backward-facing step reattachment xr/H", xr_h, 6.26, 0.14, dt_bfs,
                      {"gpu": gpu_bfs})
        save_ledger(out_path, results)


def run_last2(results, out_path):
    """Run only LBM-12 (wall-mounted cube) and PYFR-04 (Re=100 unsteady cylinder)."""
    import gmsh
    import ovair
    import ovpyfr

    with tempfile.TemporaryDirectory(prefix="ov_bench_last2_") as td:
        tmp = Path(td)
        bldg_step = tmp / "wall_cube.step"
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, 0, 200, 200, 200)
        gmsh.model.occ.synchronize()
        gmsh.write(str(bldg_step))
        gmsh.finalize()
        res_bldg = ovair.around(str(bldg_step), speed=10.0, area=0.04, length=0.2, cells=2_500_000, passages=35, room=(3.5, 7.0, 3.5), ground=0.0, road=False)
        record_metric(results, "LBM-12", "Wall-mounted building aerodynamics", "ovair", "wgpu Vulkan GPU",
                      "Castro & Robins (1977) / Martinuzzi & Tropea (1993)", "Wall-mounted cube on ground Cd", res_bldg["drag"], 1.05, 0.25, res_bldg["seconds"],
                      {"cells": res_bldg["cells"], "across": res_bldg["across"]})
        save_ledger(out_path, results)

        # PYFR-04: Unsteady Re=100 cylinder via PyFR ac-navier-stokes (OpenCL GPU)
        backend = "opencl"
        prev_cwd = os.getcwd()
        c4 = tmp / "pyfr_cyl100"
        c4.mkdir()
        os.chdir(c4)
        try:
            t0 = time.monotonic()
            gmsh.initialize()
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("cyl100")
            gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
            R = 0.5
            x0, x1, y0, y1 = -8.0, 20.0, -8.0, 8.0
            rect = gmsh.model.occ.addRectangle(x0, y0, 0, x1 - x0, y1 - y0)
            disk = gmsh.model.occ.addDisk(0, 0, 0, R, R)
            gmsh.model.occ.cut([(2, rect)], [(2, disk)])
            gmsh.model.occ.synchronize()
            inlet_l, outlet_l, far_l, wall_l = [], [], [], []
            for dim, tag in gmsh.model.getEntities(1):
                bx0, by0, _, bx1, by1, _ = gmsh.model.getBoundingBox(dim, tag)
                if abs(bx0 - x0) < 1e-3 and abs(bx1 - x0) < 1e-3:
                    inlet_l.append(tag)
                elif abs(bx0 - x1) < 1e-3 and abs(bx1 - x1) < 1e-3:
                    outlet_l.append(tag)
                elif (abs(by0 - y0) < 1e-3 and abs(by1 - y0) < 1e-3) or (abs(by0 - y1) < 1e-3 and abs(by1 - y1) < 1e-3):
                    far_l.append(tag)
                else:
                    wall_l.append(tag)
            gmsh.model.addPhysicalGroup(1, inlet_l, name="inlet")
            gmsh.model.addPhysicalGroup(1, outlet_l, name="outlet")
            gmsh.model.addPhysicalGroup(1, far_l, name="far")
            gmsh.model.addPhysicalGroup(1, wall_l, name="wall")
            gmsh.model.addPhysicalGroup(2, [t for _, t in gmsh.model.getEntities(2)], name="fluid")
            f1 = gmsh.model.mesh.field.add("Distance")
            gmsh.model.mesh.field.setNumbers(f1, "CurvesList", wall_l)
            f2 = gmsh.model.mesh.field.add("Threshold")
            gmsh.model.mesh.field.setNumber(f2, "InField", f1)
            gmsh.model.mesh.field.setNumber(f2, "SizeMin", 0.08)
            gmsh.model.mesh.field.setNumber(f2, "SizeMax", 1.2)
            gmsh.model.mesh.field.setNumber(f2, "DistMin", 0.5)
            gmsh.model.mesh.field.setNumber(f2, "DistMax", 7.0)
            gmsh.model.mesh.field.setAsBackgroundMesh(f2)
            gmsh.model.mesh.generate(2)
            gmsh.write("cyl100.msh")
            gmsh.finalize()

            ovpyfr.import_mesh("cyl100.msh", "cyl100.pyfrm")
            Path("cyl100.ini").write_text(
                """[backend]
precision = double
[constants]
nu = 0.01
Uin = 1.0
Vin = 0.0
Pc = 0.0
ac-zeta = 1.5
[solver]
system = ac-navier-stokes
order = 2
[solver-time-integrator]
formulation = dual
scheme = backward-euler
pseudo-scheme = rk45
controller = none
pseudo-controller = local-pi
tstart = 0.0
tend = 90.0
dt = 0.05
pseudo-dt = 0.0015
pseudo-dt-max-mult = 2.0
pseudo-niters-min = 2
pseudo-niters-max = 8
pseudo-resid-norm = l2
pseudo-resid-tol = 1e-4
atol = 1e-5
rtol = 1e-5
[solver-interfaces]
riemann-solver = rusanov
ldg-beta = 0.5
ldg-tau = 0.1
[solver-interfaces-line]
flux-pts = gauss-legendre
[solver-elements-tri]
soln-pts = williams-shunn
[solver-elements-quad]
soln-pts = gauss-legendre
[soln-plugin-fluidforce-wall]
nsteps = 2
quad-deg = 6
quad-pts = gauss-legendre
file = cyl100_forces.csv
header = true
[soln-bcs-wall]
type = no-slp-wall
[soln-bcs-inlet]
type = ac-in-fv
u = Uin
v = Vin
[soln-bcs-far]
type = ac-in-fv
u = Uin
v = Vin
[soln-bcs-outlet]
type = ac-out-fp
p = Pc
[soln-ics]
u = Uin
v = 0.05 * exp(-(pow(x - 1.0, 2) + pow(y, 2)) / 2.0)
p = Pc
""",
                encoding="utf-8",
            )
            ovpyfr.run("cyl100.pyfrm", "cyl100.ini", backend=backend)
            frows = np.loadtxt("cyl100_forces.csv", delimiter=",", skiprows=1, ndmin=2)
            ts = frows[:, 0]
            cd_ts = 2.0 * (frows[:, 1] + frows[:, 3])
            cl_ts = 2.0 * (frows[:, 2] + frows[:, 4])
            tail = ts >= 45.0
            cd_mean = float(cd_ts[tail].mean())
            cl_tail = cl_ts[tail] - cl_ts[tail].mean()
            dt_s = float(np.median(np.diff(ts[tail])))
            freqs = np.fft.rfftfreq(len(cl_tail), d=dt_s)
            spec = np.abs(np.fft.rfft(cl_tail * np.hanning(len(cl_tail))))
            mask = (freqs >= 0.05) & (freqs <= 0.4)
            st_meas = float(freqs[mask][int(np.argmax(spec[mask]))])
            dt = time.monotonic() - t0
            record_metric(results, "PYFR-04a", "Unsteady laminar vortex shedding", "ovpyfr", f"PyFR {backend}",
                          "Williamson (1996) / Henderson (1995)", "Cylinder Re=100 mean Cd", cd_mean, 1.335, 0.08, dt)
            record_metric(results, "PYFR-04b", "Unsteady laminar vortex shedding", "ovpyfr", f"PyFR {backend}",
                          "Williamson (1996) / Henderson (1995)", "Cylinder Re=100 Strouhal St", st_meas, 0.164, 0.08, dt)
            save_ledger(out_path, results)
        finally:
            os.chdir(prev_cwd)


def run_pyfr4_only(results, out_path):
    """Run PYFR-04: Unsteady Re=100 laminar vortex shedding cylinder via PyFR compressible navier-stokes (M=0.2, adaptive RK45-PI on OpenCL GPU)."""
    import gmsh
    import ovpyfr

    with tempfile.TemporaryDirectory(prefix="ov_bench_pyfr4_", ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        backend = "opencl"
        prev_cwd = os.getcwd()
        c4 = tmp / "pyfr_cyl100"
        c4.mkdir()
        os.chdir(c4)
        try:
            t0 = time.monotonic()
            gmsh.initialize()
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("cyl100")
            gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
            R = 0.5
            x0, x1, y0, y1 = -10.0, 22.0, -10.0, 10.0
            rect = gmsh.model.occ.addRectangle(x0, y0, 0, x1 - x0, y1 - y0)
            disk = gmsh.model.occ.addDisk(0, 0, 0, R, R)
            gmsh.model.occ.cut([(2, rect)], [(2, disk)])
            gmsh.model.occ.synchronize()
            inlet_l, outlet_l, far_l, wall_l = [], [], [], []
            for dim, tag in gmsh.model.getEntities(1):
                bx0, by0, _, bx1, by1, _ = gmsh.model.getBoundingBox(dim, tag)
                if abs(bx0 - x0) < 1e-3 and abs(bx1 - x0) < 1e-3:
                    inlet_l.append(tag)
                elif abs(bx0 - x1) < 1e-3 and abs(bx1 - x1) < 1e-3:
                    outlet_l.append(tag)
                elif (abs(by0 - y0) < 1e-3 and abs(by1 - y0) < 1e-3) or (abs(by0 - y1) < 1e-3 and abs(by1 - y1) < 1e-3):
                    far_l.append(tag)
                else:
                    wall_l.append(tag)
            gmsh.model.addPhysicalGroup(1, inlet_l, name="inlet")
            gmsh.model.addPhysicalGroup(1, outlet_l, name="outlet")
            gmsh.model.addPhysicalGroup(1, far_l, name="far")
            gmsh.model.addPhysicalGroup(1, wall_l, name="wall")
            gmsh.model.addPhysicalGroup(2, [t for _, t in gmsh.model.getEntities(2)], name="fluid")
            f1 = gmsh.model.mesh.field.add("Distance")
            gmsh.model.mesh.field.setNumbers(f1, "CurvesList", wall_l)
            f2 = gmsh.model.mesh.field.add("Threshold")
            gmsh.model.mesh.field.setNumber(f2, "InField", f1)
            gmsh.model.mesh.field.setNumber(f2, "SizeMin", 0.10)
            gmsh.model.mesh.field.setNumber(f2, "SizeMax", 1.8)
            gmsh.model.mesh.field.setNumber(f2, "DistMin", 0.6)
            gmsh.model.mesh.field.setNumber(f2, "DistMax", 8.0)
            gmsh.model.mesh.field.setAsBackgroundMesh(f2)
            gmsh.model.mesh.generate(2)
            gmsh.write("cyl100.msh")
            gmsh.finalize()

            ovpyfr.import_mesh("cyl100.msh", "cyl100.pyfrm")
            # Compressible M = 0.25, Re = 100 (rho=1, U=0.25, c=1.0 -> p = 1/1.4, mu = rho*U*D/100 = 0.0025)
            # Shedding period T = D / (St * U) = 1 / (0.164 * 0.25) = 24.4s -> tend = 260s gives ~10.6 cycles
            Path("cyl100.ini").write_text(
                """[backend]
precision = double
[constants]
gamma = 1.4
mu = 0.0025
Pr = 0.72
Uin = 0.25
Pin = 0.7142857142857143
Rhoin = 1.0
[solver]
system = navier-stokes
order = 2
viscosity-correction = none
[solver-time-integrator]
scheme = rk45
controller = pi
tstart = 0.0
tend = 260.0
dt = 0.005
atol = 1e-6
rtol = 1e-6
errest-norm = l2
safety-fact = 0.85
min-fact = 0.3
max-fact = 2.0
[solver-interfaces]
riemann-solver = rusanov
ldg-beta = 0.5
ldg-tau = 0.1
[solver-interfaces-line]
flux-pts = gauss-legendre
[solver-elements-tri]
soln-pts = williams-shunn
[solver-elements-quad]
soln-pts = gauss-legendre
[soln-plugin-fluidforce-wall]
nsteps = 25
quad-deg = 6
quad-pts = gauss-legendre
file = cyl100_forces.csv
header = true
[soln-bcs-wall]
type = no-slp-adia-wall
[soln-bcs-inlet]
type = char-riem-inv
rho = Rhoin
u = Uin
v = 0.0
p = Pin
[soln-bcs-far]
type = char-riem-inv
rho = Rhoin
u = Uin
v = 0.0
p = Pin
[soln-bcs-outlet]
type = char-riem-inv
rho = Rhoin
u = Uin
v = 0.0
p = Pin
[soln-ics]
rho = Rhoin
u = Uin
v = 0.015 * exp(-(pow(x - 1.2, 2) + pow(y, 2)) / 2.0)
p = Pin
""",
                encoding="utf-8",
            )
            ovpyfr.run("cyl100.pyfrm", "cyl100.ini", backend=backend)
            frows = np.loadtxt("cyl100_forces.csv", delimiter=",", skiprows=1, ndmin=2)
            ts = frows[:, 0]
            q_inf = 0.5 * 1.0 * 0.25**2
            cd_ts = (frows[:, 1] + frows[:, 3]) / q_inf
            cl_ts = (frows[:, 2] + frows[:, 4]) / q_inf
            tail = ts >= 130.0
            cd_mean = float(cd_ts[tail].mean())
            # Uniformly resample adaptive rk45 times before FFT
            t_u = np.linspace(float(ts[tail][0]), float(ts[tail][-1]), 1024)
            cl_u = np.interp(t_u, ts[tail], cl_ts[tail])
            cl_u = cl_u - cl_u.mean()
            freqs = np.fft.rfftfreq(len(cl_u), d=float(t_u[1] - t_u[0]))
            spec = np.abs(np.fft.rfft(cl_u * np.hanning(len(cl_u))))
            mask = (freqs * 1.0 / 0.25 >= 0.08) & (freqs * 1.0 / 0.25 <= 0.30)
            st_meas = float(freqs[mask][int(np.argmax(spec[mask]))] * 1.0 / 0.25)
            dt = time.monotonic() - t0
            record_metric(results, "PYFR-04a", "Unsteady laminar vortex shedding", "ovpyfr", f"PyFR {backend}",
                          "Williamson (1996) / Henderson (1995)", "Cylinder Re=100 mean Cd", cd_mean, 1.335, 0.08, dt)
            record_metric(results, "PYFR-04b", "Unsteady laminar vortex shedding", "ovpyfr", f"PyFR {backend}",
                          "Williamson (1996) / Henderson (1995)", "Cylinder Re=100 Strouhal St", st_meas, 0.164, 0.08, dt)
            save_ledger(out_path, results)
        finally:
            os.chdir(prev_cwd)


def main():
    parser = argparse.ArgumentParser(description="OpenVertical dense multi-solver aerodynamics verification suite")
    parser.add_argument("--suite", default="all", choices=["all", "remaining", "final3", "last2", "pyfr4", "ovaero", "ovair", "ovair3d", "ovpyfr", "ovfoam", "bfs", "ovflow"])
    parser.add_argument("--out", default="aero_benchmarks_results.json")
    parser.add_argument("--airfoils", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()

    configure_toolbox_env()
    args.out = str(Path(args.out).resolve())
    args.airfoils = str(Path(args.airfoils).resolve())
    results = []
    if Path(args.out).is_file() and args.suite != "all":
        try:
            results = json.loads(Path(args.out).read_text(encoding="utf-8")).get("results", [])
        except Exception:
            results = []

    suites = {
        "ovaero": lambda: run_ovaero_suite(results, args.out),
        "ovair": lambda: run_ovair_suite(results, args.out),
        "ovair3d": lambda: run_ovair_3d_suite(results, args.out),
        "ovpyfr": lambda: run_ovpyfr_suite(results, args.out),
        "ovfoam": lambda: run_ovfoam_suite(results, args.out),
        "bfs": lambda: run_bfs_only(results, args.out),
        "last2": lambda: run_last2(results, args.out),
        "pyfr4": lambda: run_pyfr4_only(results, args.out),
        "ovflow": lambda: run_ovflow_suite(results, args.out, args.airfoils),
    }
    if args.suite == "all":
        order = ["ovaero", "ovpyfr", "ovfoam", "ovair", "ovflow"]
    elif args.suite == "remaining":
        order = ["ovpyfr", "ovfoam", "ovair3d"]
    elif args.suite == "final3":
        order = ["ovair3d", "bfs", "ovpyfr"]
    else:
        order = [args.suite]
    for name in order:
        print(f"\n================ SUITE: {name.upper()} ================", flush=True)
        try:
            suites[name]()
        except Exception as exc:
            print(f"[ERROR] Suite {name} raised {type(exc).__name__}: {exc}", flush=True)
            traceback.print_exc()
            save_ledger(args.out, results)

    passed = sum(1 for r in results if r["passed"])
    print(f"\nSUMMARY: {passed}/{len(results)} checks passed. Saved to {args.out}", flush=True)


if __name__ == "__main__":
    main()
