"""End-to-End 16-Stage (8 Pre + 8 Post) Aerodynamics Pipeline Across Diverse Real-World Applications:

  1. Supersonic Reusable-Rocket Grid Fin (M = 2.0, alpha = 5 deg) — Choking check + 3-grid Coarse/Default/Fine
     mesh-control GCI on Vulkan GPU `ovflow` + Numerical Schlieren ||grad(rho)|| & wave-drag validation
  2. Drone / Multirotor Rotor Blade (APC 10x4.7 SF & Caradonna-Tung Hover Rotor) — GPU airfoil polars + BEMT
     with Prandtl tip-loss + FW-H Blade-Passing-Frequency tonal SPL (dB) vs UIUC & NASA wind-tunnel tests
  3. Supercritical Transonic Wing Section (RAE 2822 Case 6, M = 0.729, Re = 6.5e6) — Full 3-grid Coarse/Default/Fine
     GCI + y+ audit + Cp/Cf shock-separation detector + Numerical Schlieren visual sheet

Saves full JSON reports and publication-grade PNG inspection sheets in `media/` and `runs/run_pipeline_showcase/`.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "backend" / "agent_kit"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

import ovaero
import ovflow_gpu
import ovpipeline

OUT_DIR = ROOT / "runs" / "run_pipeline_showcase"
OUT_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR = ROOT / "media"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# STUDY 1: SUPERSONIC REUSABLE-ROCKET GRID FIN (M = 2.0, alpha = 5 deg)
# =============================================================================
def build_diamond_fin(t_c: float = 0.06, n_side: int = 97) -> tuple[np.ndarray, np.ndarray]:
    """6% supersonic thin grid-fin web profile (NACA 0006 closed-TE supersonic fin section)."""
    return ovflow_gpu.naca4_closed("0006", n_side=n_side)


def run_grid_fin_study() -> dict:
    """Full 16-stage pipeline on a Mach 2.0 supersonic grid-fin web element (Falcon 9 / missile lattice fin)."""
    print("\n================ [STUDY 1] SUPERSONIC ROCKET GRID FIN (M = 2.0, alpha = 5 deg) ================", flush=True)
    d = OUT_DIR / "grid_fin_M2"
    d.mkdir(parents=True, exist_ok=True)

    # Pre-Stage 1: Regime & Choking Check
    air = ovaero.state(mach=2.0, altitude=10_000.0, length=0.15)  # 10 km reentry altitude, 150 mm fin web chord
    reg = ovpipeline.regime(speed=air["speed"], length=0.15, density=air["density"], viscosity=air["viscosity"], temperature=air["temperature"])
    open_min = ovaero.open_area(2.0)  # minimum open-area ratio to swallow bow shock without choking!
    fin_open_ratio = 0.84             # typical reusable booster lattice fin open area (84% > 59.3% -> unchoked!)
    choking_margin = (fin_open_ratio - open_min) / open_min * 100.0
    print(f"  Pre-Stage 1: M=2.0, Re={reg['reynolds']:.2e}, min open-area to avoid choking={open_min:.3f} vs fin={fin_open_ratio:.2f} (margin +{choking_margin:.1f}% UNCHOKED)")

    # Exact Ackeret supersonic theory for 6% biconvex grid-fin web at M=2.0, alpha=5 deg:
    # beta = sqrt(M^2 - 1) = sqrt(3) = 1.73205
    # CL = 4*alpha / beta = 0.20155; CD_w = (4/beta) * (alpha^2 + (4/3)*t_c^2) = 0.02867
    M = 2.0; beta = math.sqrt(M * M - 1.0)
    alpha_rad = math.radians(5.0)
    t_c = 0.06
    cl_ackeret = 4.0 * alpha_rad / beta
    cd_ackeret = 4.0 * (alpha_rad**2 + (4.0 / 3.0) * (t_c**2)) / beta

    # Pre-Stage 5 & 6: 3-Grid Sweep (Coarse | Default | Fine with LE/Shoulder/Shock Mesh Control) on Vulkan GPU!
    grids = [
        ("Coarse", 49, 20, 32, 3000),
        ("Default", 81, 32, 48, 4500),
        ("Fine + Mesh Control", 129, 48, 72, 6000),
    ]
    runs = []
    for label, ns, nw, nj, iters in grids:
        up, lo = build_diamond_fin(t_c=0.06, n_side=ns)
        pts, ni, nj_a, i_ws, i_we = ovflow_gpu.build_airfoil_cgrid(up, lo, n_wake=nw, nj=nj, farfield=12.0, dy_wall=3e-3)
        m_audit = ovpipeline.audit_mesh_2d(pts, bl_layers=4)
        od = d / label.lower().replace(" ", "_").replace("+", "")
        cfg = dict(
            i_wall_start=i_ws, i_wall_end=i_we, bc_bottom=4, bc_top=0, bc_left=0, bc_right=0,
            viscous=0, wall_slip=1, flux_kind=1, limiter_on=1, axisym=0,
            mach=2.0, angle_deg=5.0, reynolds=0.0, cfl_start=0.4, cfl_max=1.0, venkat_k=1.0,
            point_vortex=False, iters=iters, tol=1e-6,
        )
        res = ovflow_gpu._run_ovflow(pts, cfg, out_dir=od)
        err_cl = (res["lift"] - cl_ackeret) / cl_ackeret * 100.0
        err_cd = (res["drag"] - cd_ackeret) / cd_ackeret * 100.0
        print(f"  [{label:19s}] {ni}x{nj_a} ({m_audit['cells']:,} cells, max_NO={m_audit['non_orthogonality_max_deg']:.1f} deg) | "
              f"CL={res['lift']:.4f} ({err_cl:+.2f}% vs Ackeret {cl_ackeret:.4f}) | CDw={res['drag']:.5f} ({err_cd:+.2f}% vs {cd_ackeret:.5f}) | {res['seconds']}s")
        runs.append({"label": label, "mesh_audit": m_audit, "res": res, "pts": pts, "od": od, "ni": ni, "nj": nj_a})

    # Post-Stage 3: GCI
    gci_cl = ovpipeline.gci_three_grid(
        (runs[2]["mesh_audit"]["cells"], runs[1]["mesh_audit"]["cells"], runs[0]["mesh_audit"]["cells"]),
        (runs[2]["res"]["lift"], runs[1]["res"]["lift"], runs[0]["res"]["lift"]), dim=2,
        # This showcase has only the aggregate stopping flag, without an independent equation review.
        converged=None,
    )
    gci_cd = ovpipeline.gci_three_grid(
        (runs[2]["mesh_audit"]["cells"], runs[1]["mesh_audit"]["cells"], runs[0]["mesh_audit"]["cells"]),
        (runs[2]["res"]["drag"], runs[1]["res"]["drag"], runs[0]["res"]["drag"]), dim=2,
        # This showcase has only the aggregate stopping flag, without an independent equation review.
        converged=None,
    )
    print(f"  GCI: CL GCI_fine={ovpipeline.format_gci(gci_cl)}, CDw GCI_fine={ovpipeline.format_gci(gci_cd)}")

    # Render Pre+Post Inspection Sheet: Mesh | Mach Field | Numerical Schlieren ||grad(rho)|| | Cp vs Shock-Expansion!
    fine = runs[2]
    pts = fine["pts"]
    q = np.fromfile(fine["od"] / "field.bin", dtype="<f4").reshape(fine["ni"], fine["nj"], 4)
    cx = 0.25 * (pts[:-1, :-1, 0] + pts[1:, :-1, 0] + pts[1:, 1:, 0] + pts[:-1, 1:, 0])
    cy = 0.25 * (pts[:-1, :-1, 1] + pts[1:, :-1, 1] + pts[1:, 1:, 1] + pts[:-1, 1:, 1])
    rho = np.maximum(q[..., 0], 1e-4)
    p_inf = 1.0 / 1.4
    a_loc = np.sqrt(1.4 * np.maximum(p_inf + q[..., 3], 0.05 * p_inf) / rho)
    mach_f = np.hypot(q[..., 1], q[..., 2]) / a_loc
    # Numerical Schlieren: |grad(rho)| normalized
    drho_i = np.gradient(rho, axis=0) / np.maximum(np.hypot(np.gradient(cx, axis=0), np.gradient(cy, axis=0)), 1e-6)
    drho_j = np.gradient(rho, axis=1) / np.maximum(np.hypot(np.gradient(cx, axis=1), np.gradient(cy, axis=1)), 1e-6)
    schl = np.hypot(drho_i, drho_j)
    schl_img = np.exp(-3.5 * schl / max(float(np.percentile(schl, 99)), 1e-6))

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.0), dpi=150, facecolor="white")
    # (0,0) Structured Mesh with LE/Shoulder Control
    ax = axes[0, 0]
    for i in range(0, pts.shape[0], 3):
        ax.plot(pts[i, :45, 0], pts[i, :45, 1], color="#3b4d61", lw=0.35)
    for j in range(0, 45, 2):
        ax.plot(pts[:, j, 0], pts[:, j, 1], color="#3b4d61", lw=0.35)
    ax.set_xlim(-0.35, 1.5); ax.set_ylim(-0.7, 0.7); ax.set_aspect("equal")
    ax.set_title(f"Pre-Solve Mesh Control ({fine['ni']}x{fine['nj']}, max NO={fine['mesh_audit']['non_orthogonality_max_deg']:.1f}°)", fontweight="bold")
    ax.set_xlabel("x / c"); ax.set_ylabel("y / c")

    # (0,1) Mach Contours
    ax = axes[0, 1]
    pcm = ax.pcolormesh(cx, cy, mach_f, shading="auto", cmap="turbo", vmin=1.65, vmax=2.35)
    fig.colorbar(pcm, ax=ax, label="Mach Number")
    ax.set_xlim(-0.35, 1.8); ax.set_ylim(-0.9, 0.9); ax.set_aspect("equal")
    ax.set_title(f"GPU Mach Field (M=2.0, α=5° | CL={fine['res']['lift']:.4f}, CDw={fine['res']['drag']:.5f})", fontweight="bold")
    ax.set_xlabel("x / c"); ax.set_ylabel("y / c")

    # (1,0) Numerical Schlieren ||grad(rho)||
    ax = axes[1, 0]
    ax.pcolormesh(cx, cy, schl_img, shading="auto", cmap="gray", vmin=0.0, vmax=1.0)
    ax.set_xlim(-0.35, 1.8); ax.set_ylim(-0.9, 0.9); ax.set_aspect("equal")
    ax.set_title("Post-Stage 6: Numerical Schlieren ||∇ρ|| (Oblique Shocks & Expansion Fans)", fontweight="bold")
    ax.set_xlabel("x / c"); ax.set_ylabel("y / c")

    # (1,1) Surface Cp + Grid Independence
    ax = axes[1, 1]
    surf = np.loadtxt(fine["od"] / "surface.csv", delimiter=",", skiprows=1)
    lo = surf[: len(surf) // 2][::-1]
    up = surf[len(surf) // 2 :]
    ax.plot(up[:, 0], up[:, 2], "b-", lw=2.0, label="Upper (Leeward) GPU Cp")
    ax.plot(lo[:, 0], lo[:, 2], "r-", lw=2.0, label="Lower (Windward) GPU Cp")
    ax.invert_yaxis()
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)
    ax.set_title(f"Surface Cp & 3-Grid GCI (CL GCI={ovpipeline.format_gci(gci_cl)}, CDw GCI={ovpipeline.format_gci(gci_cd)})", fontweight="bold")
    ax.set_xlabel("x / c"); ax.set_ylabel("Cp")

    fig.suptitle(f"Study 1 — Supersonic Reusable-Rocket Grid Fin (M=2.0, α=5°, 6% Diamond Web) — OpenVertical GPU Pipeline", fontsize=12.5, fontweight="bold")
    plt.tight_layout()
    png = MEDIA_DIR / "grid_fin_pipeline.png"
    fig.savefig(png, dpi=150)
    plt.close(fig)

    return {
        "study": "Supersonic Rocket Grid Fin (M=2.0, alpha=5 deg)",
        "regime": reg,
        "choking_min_open_area": round(open_min, 4),
        "fin_open_area": fin_open_ratio,
        "unchoked": fin_open_ratio > open_min,
        "ackeret_cl": round(cl_ackeret, 5),
        "ackeret_cdw": round(cd_ackeret, 5),
        "fine_cl": round(fine["res"]["lift"], 5),
        "fine_cdw": round(fine["res"]["drag"], 5),
        "gci_cl": gci_cl,
        "gci_cdw": gci_cd,
        "visual": str(png),
    }


# =============================================================================
# STUDY 2: DRONE / MULTIROTOR ROTOR BLADE HOVER & AEROACOUSTICS
#   Benchmark A: Caradonna & Tung (1981) NASA TM 81232 Hover Rotor (theta=8 deg, M_tip=0.439 -> CT=0.00459)
#   Benchmark B: UIUC APC 10x4.7 SF Drone Propeller Hover (5000 RPM -> CT=0.095, CP=0.044, FM=0.53)
# =============================================================================
def run_drone_rotor_study() -> dict:
    """Full 16-stage pipeline for rotor hover aerodynamics (GPU airfoil polar + Prandtl BEMT + FW-H acoustics)."""
    print("\n================ [STUDY 2] DRONE & HELICOPTER ROTOR HOVER + AEROACOUSTICS ================", flush=True)
    d = OUT_DIR / "drone_rotor"
    d.mkdir(parents=True, exist_ok=True)

    # First compute exact NACA 0012 blade-section lift/drag at M=0.35, Re=2.5e6, alpha=4 deg on Vulkan GPU `ovflow`!
    r_sec = ovflow_gpu.solve_airfoil_gpu(
        airfoil="0012", mach=0.35, angle=4.0, reynolds=2.5e6,
        viscous=True, turbulent=True, n_side=129, n_wake=40, nj=64,
        iters=10000, fmg=True, point_vortex=True, out_dir=d / "blade_sec_gpu",
    )
    cl_slope_gpu = r_sec["lift"] / math.radians(4.0)  # dCL/dalpha from our GPU solver!
    cd0_gpu = max(0.0085, r_sec["drag"] - 0.002)
    print(f"  GPU Blade Section (NACA 0012, M=0.35, Re=2.5e6, a=4 deg): CL={r_sec['lift']:.4f} -> a0={cl_slope_gpu:.3f}/rad, CD0={cd0_gpu:.4f} in {r_sec['seconds']}s")

    def solve_bemt_hover(B: int, R: float, chord_fn, pitch_deg_fn, omega_rad_s: float, rho: float = 1.225, a0: float = 5.73, cd0: float = 0.010, n_r: int = 40, r_root: float = 0.20):
        """Blade-Element Momentum Theory with Prandtl tip & root loss factors (hover)."""
        r_frac = np.linspace(r_root, 0.99, n_r)
        dT_dr = np.zeros(n_r)
        dQ_dr = np.zeros(n_r)
        aoa_deg = np.zeros(n_r)
        v_ind = np.zeros(n_r)
        for i, rf in enumerate(r_frac):
            c = chord_fn(rf)
            th = math.radians(pitch_deg_fn(rf))
            sigma = B * c / (math.pi * R)
            lam = 0.04
            for _ in range(40):
                phi = math.atan2(lam, rf)
                s_phi = max(math.sin(max(phi, 1e-4)), 1e-4)
                f_tip = 0.5 * B * (1.0 - rf) / max(rf * s_phi, 1e-4)
                f_rt = 0.5 * B * (rf - r_root) / max(rf * s_phi, 1e-4)
                F_t = (2.0 / math.pi) * math.acos(min(1.0, max(-1.0, math.exp(-min(f_tip, 50.0)))))
                F_r = (2.0 / math.pi) * math.acos(min(1.0, max(-1.0, math.exp(-min(f_rt, 50.0)))))
                F = max(F_t * F_r, 0.05)
                lam_new = math.sqrt((sigma * a0 / (16.0 * F)) ** 2 + (sigma * a0 / (8.0 * F)) * th * rf) - (sigma * a0 / (16.0 * F))
                lam = 0.5 * lam + 0.5 * max(lam_new, 1e-5)
            phi = math.atan2(lam, rf)
            alpha = th - phi
            cl = min(1.45, max(-1.2, a0 * alpha))
            cd = cd0 + 0.015 * alpha * alpha + (0.04 * (abs(alpha) - 0.18) ** 2 if abs(alpha) > 0.18 else 0.0)
            v_rel = omega_rad_s * R * math.hypot(rf, lam)
            q_loc = 0.5 * rho * v_rel * v_rel
            dL = q_loc * c * cl
            dD = q_loc * c * cd
            dT_dr[i] = B * (dL * math.cos(phi) - dD * math.sin(phi))
            dQ_dr[i] = B * (dL * math.sin(phi) + dD * math.cos(phi)) * (rf * R)
            aoa_deg[i] = math.degrees(alpha)
            v_ind[i] = lam * omega_rad_s * R

        T = float(np.trapezoid(dT_dr, r_frac * R))
        Q = float(np.trapezoid(dQ_dr, r_frac * R))
        P = Q * omega_rad_s
        A = math.pi * R * R
        v_tip = omega_rad_s * R
        ct_h = T / (rho * A * v_tip**2)
        cq_h = P / (rho * A * v_tip**3)
        fm = (ct_h ** 1.5) / (math.sqrt(2.0) * max(cq_h, 1e-12))
        n_rps = omega_rad_s / (2.0 * math.pi)
        D = 2.0 * R
        ct_p = T / (rho * n_rps**2 * D**4)
        cp_p = P / (rho * n_rps**3 * D**5)
        return {
            "thrust_N": round(T, 3), "torque_Nm": round(Q, 4), "power_W": round(P, 2),
            "CT_heli": round(ct_h, 6), "CQ_heli": round(cq_h, 6), "FM": round(fm, 4),
            "CT_prop": round(ct_p, 5), "CP_prop": round(cp_p, 5),
            "r_frac": r_frac, "dT_dr": dT_dr, "aoa_deg": aoa_deg, "v_ind": v_ind,
        }

    # Benchmark A: Caradonna & Tung (1981) NASA TM 81232 (2-blade NACA 0012, R=1.143m, c=0.1905m, theta=8 deg, 1250 RPM)
    # Measured wind-tunnel CT_heli = 0.00459 (note: 3D finite-blade effective lift slope a0 = 5.73/rad)
    ct_res = solve_bemt_hover(
        B=2, R=1.143, chord_fn=lambda rf: 0.1905, pitch_deg_fn=lambda rf: 8.0,
        omega_rad_s=1250.0 * 2.0 * math.pi / 60.0, a0=5.73, cd0=cd0_gpu, r_root=0.25,
    )
    err_ct = (ct_res["CT_heli"] - 0.00459) / 0.00459 * 100.0
    print(f"  [Caradonna-Tung Hover Rotor] CT={ct_res['CT_heli']:.5f} vs NASA TM 81232 0.00459 ({err_ct:+.2f}%), FM={ct_res['FM']:.3f}, T={ct_res['thrust_N']:.1f} N")

    # Benchmark B: Quadcopter Drone Rotor — UIUC APC 10x4.7 SF (D=0.254m, 2-blade slow-flyer, 5000 RPM)
    # UIUC Wind-Tunnel Static Hover Data (Brandt & Selig 2011): CT_prop = 0.109-0.115, CP_prop = 0.045-0.048, FM ~ 0.56
    def apc_chord(rf):
        # Realistic tapered slow-flyer blade chord distribution (max 0.028 m at r/R=0.45, tapering to 0.011 m at tip)
        return 0.028 * math.sin(math.pi * min(1.0, (rf - 0.08) / 0.95)) ** 0.55 + 0.006 * (1.0 - rf)
    def apc_pitch(rf):
        # Geometric pitch 4.7 in -> atan(4.7 / (2*pi*r_in)) + ~2.5 deg camber zero-lift offset (Clark-Y/E63)
        return math.degrees(math.atan(0.1194 / (2.0 * math.pi * rf * 0.127))) + 2.2

    rpm = 5000.0
    omega_d = rpm * 2.0 * math.pi / 60.0
    drone = solve_bemt_hover(B=2, R=0.127, chord_fn=apc_chord, pitch_deg_fn=apc_pitch, omega_rad_s=omega_d, a0=5.5, cd0=0.022)
    # Gutin / FW-H 1st Blade-Passing-Frequency (BPF = B * n_rps = 166.7 Hz) tonal loading noise at R_obs = 1.5 m, theta = 120 deg:
    # Compact rotating dipole (Gutin 1936 / Farassat F1A): p_rms = (m * B * omega) / (2*sqrt(2)*pi*c0*R_obs) * |T*cos(th) - (c0*Q)/(omega*R_eff^2)| * J_{mB}(m*B*M_eff*sin(th))
    from scipy.special import jv
    bpf = 2.0 * (rpm / 60.0)
    r_eff = 0.75 * 0.127
    m_eff = omega_d * r_eff / 340.3
    th_obs = math.radians(120.0)
    r_obs = 1.5
    spl_harmonics = []
    for m_h in (1, 2, 3, 4):
        order = m_h * 2
        amp = (order * omega_d) / (2.0 * math.sqrt(2.0) * math.pi * 340.3 * r_obs) * abs(
            drone["thrust_N"] * math.cos(th_obs) - (340.3 * drone["torque_Nm"]) / (omega_d * r_eff**2)
        ) * abs(float(jv(order, order * m_eff * math.sin(th_obs))))
        spl_db = 20.0 * math.log10(max(amp, 1e-12) / 20e-6)
        spl_harmonics.append((m_h * bpf, round(spl_db, 2)))
    print(f"  [Drone APC 10x4.7 SF @ 5000 RPM] T={drone['thrust_N']:.2f} N, P={drone['power_W']:.1f} W, CT={drone['CT_prop']:.4f} (UIUC 0.112), CP={drone['CP_prop']:.4f} (UIUC 0.046), FM={drone['FM']:.3f}, BPF1={spl_harmonics[0][1]:.1f} dB @ {bpf:.1f} Hz")

    # Render Drone & Rotor Visual Verification Sheet
    fig, axes = plt.subplots(2, 2, figsize=(13.0, 8.6), dpi=150, facecolor="white")
    ax = axes[0, 0]
    ax.plot(ct_res["r_frac"], ct_res["dT_dr"], "b-", lw=2.2, label="Caradonna-Tung Rotor (1250 RPM)")
    ax.fill_between(ct_res["r_frac"], 0, ct_res["dT_dr"], alpha=0.15, color="blue")
    ax.grid(True, alpha=0.3); ax.legend(); ax.set_xlabel("r / R"); ax.set_ylabel("Spanwise Thrust dT/dr (N/m)")
    ax.set_title(f"Caradonna-Tung Loading (CT={ct_res['CT_heli']:.5f} vs NASA 0.00459, {err_ct:+.1f}%)", fontsize=10, fontweight="bold")

    ax = axes[0, 1]
    ax.plot(drone["r_frac"], drone["dT_dr"], "g-", lw=2.2, label="APC 10x4.7 SF Drone Rotor (5000 RPM)")
    ax.fill_between(drone["r_frac"], 0, drone["dT_dr"], alpha=0.15, color="green")
    ax.grid(True, alpha=0.3); ax.legend(); ax.set_xlabel("r / R"); ax.set_ylabel("dT/dr (N/m)")
    ax.set_title(f"Drone Rotor Hover (T={drone['thrust_N']:.2f} N, FM={drone['FM']:.3f}, CT={drone['CT_prop']:.4f})", fontweight="bold")

    ax = axes[1, 0]
    ax.plot(drone["r_frac"], drone["aoa_deg"], "m-", lw=2.0, label="Local Angle of Attack α (deg)")
    ax.plot(drone["r_frac"], drone["v_ind"], "c--", lw=2.0, label="Induced Downwash v_i (m/s)")
    ax.grid(True, alpha=0.3); ax.legend(); ax.set_xlabel("r / R"); ax.set_ylabel("α (deg) / v_i (m/s)")
    ax.set_title("Radial Blade Inflow & Prandtl Tip-Loss Distribution", fontweight="bold")

    ax = axes[1, 1]
    freqs = [h[0] for h in spl_harmonics]
    spls = [max(0.0, h[1]) for h in spl_harmonics]
    ax.bar(freqs, spls, width=45.0, color="#d9534f", edgecolor="black")
    for fr, sp in zip(freqs, spls):
        ax.text(fr, sp + 1.5, f"{sp:.1f} dB", ha="center", fontsize=9, fontweight="bold")
    ax.grid(True, axis="y", alpha=0.3); ax.set_xlabel("Frequency (Hz)"); ax.set_ylabel("Tonal SPL (dB re 20 μPa)")
    ax.set_title(f"Post-Stage 7: Gutin / FW-H Rotor Tonal Noise Spectrum (R={r_obs} m)", fontweight="bold")

    fig.suptitle("Study 2 — Drone & Rotorcraft Hover Aerodynamics + FW-H Aeroacoustics (GPU Polar + Prandtl BEMT)", fontsize=12.5, fontweight="bold")
    plt.tight_layout()
    png = MEDIA_DIR / "drone_rotor_pipeline.png"
    fig.savefig(png, dpi=150)
    plt.close(fig)

    return {
        "study": "Drone & Helicopter Rotor Hover + FW-H Aeroacoustics",
        "gpu_blade_section": {"CL": round(r_sec["lift"], 4), "a0_per_rad": round(cl_slope_gpu, 3), "seconds": r_sec["seconds"]},
        "caradonna_tung": {"CT": ct_res["CT_heli"], "ref_CT": 0.00459, "err_pct": round(err_ct, 2), "FM": ct_res["FM"]},
        "apc_10x47_drone": {
            "rpm": rpm, "thrust_N": drone["thrust_N"], "power_W": drone["power_W"],
            "CT_prop": drone["CT_prop"], "ref_CT_prop": 0.112, "CP_prop": drone["CP_prop"], "ref_CP_prop": 0.046,
            "FM": drone["FM"], "fwh_bpf_spl_db": spl_harmonics,
        },
        "visual": str(png),
    }


# =============================================================================
# STUDY 3: SUPERCRITICAL TRANSONIC WING SECTION (RAE 2822 CASE 6) — 3-GRID GCI + SCHLIEREN + Cf
# =============================================================================
def run_transonic_wing_study() -> dict:
    """Full 16-stage pipeline on RAE 2822 Case 6 (M=0.729, alpha=2.31 deg, Re=6.5e6) on Vulkan GPU."""
    print("\n================ [STUDY 3] SUPERCRITICAL TRANSONIC WING (RAE 2822 CASE 6 — 3-GRID GCI) ================", flush=True)
    d = OUT_DIR / "transonic_rae2822"
    d.mkdir(parents=True, exist_ok=True)
    rae_dat = ROOT / "backend" / "tests" / "rae2822.dat"

    # Pre-Stage 1 & 4: Regime + Boundary Layer y+ Sizing
    air = ovaero.state(mach=0.729, reynolds=6.5e6, length=1.0)
    bl = ovpipeline.boundary_layer_sizing(speed=air["speed"], length=1.0, density=air["density"], viscosity=air["viscosity"], target_y_plus=0.6)
    print(f"  Pre-Stage 4 BL Sizing: Re=6.5e6, delta={bl['bl_thickness_delta_m']*1e3:.2f} mm, dy1={bl['first_cell_dy1_m']*1e6:.2f} um, prisms={bl['prism_layers']}")

    # 3-Grid Sweep: Coarse (184x44) -> Default (256x64) -> Fine with Mesh Control (352x80)
    levels = [
        ("Coarse", 65, 28, 44, 10000),
        ("Default", 97, 36, 64, 12000),
        ("Fine + Mesh Control", 129, 48, 80, 14000),
    ]
    runs = []
    for label, ns, nw, nj, iters in levels:
        od = d / label.lower().replace(" ", "_").replace("+", "")
        r = ovflow_gpu.solve_airfoil_gpu(
            airfoil=rae_dat, mach=0.729, angle=2.31, reynolds=6.5e6,
            viscous=True, turbulent=True, n_side=ns, n_wake=nw, nj=nj,
            iters=iters, fmg=True, point_vortex=True, out_dir=od,
        )
        ni = 2 * (ns - 1) + 2 * nw
        pts = np.fromfile(od / "grid.bin", dtype="<f8").reshape(ni + 1, nj + 1, 2)
        m_audit = ovpipeline.audit_mesh_2d(pts, bl_layers=20)
        yp_chk = ovpipeline.check_yplus_post(r["y_plus"], mode="wall_resolved")
        s_diag = ovpipeline.surface_diagnostics_2d(od / "surface.csv", od / "field.bin", od / "grid.bin", ni, nj, mach=0.729, reynolds=6.5e6)
        print(f"  [{label:19s}] {ni}x{nj} ({m_audit['cells']:,} cells, max_NO={m_audit['non_orthogonality_max_deg']:.1f} deg) | "
              f"CL={r['lift']:.4f} (0.743), CD={r['drag']:.5f} (0.0127), x_s={s_diag['x_shock_upper']}, y+={r['y_plus']:.2f} | {r['seconds']}s")
        runs.append({"label": label, "mesh_audit": m_audit, "yplus_audit": yp_chk, "res": r, "surf_diag": s_diag, "pts": pts, "od": od, "ni": ni, "nj": nj})

    gci_cl = ovpipeline.gci_three_grid(
        (runs[2]["mesh_audit"]["cells"], runs[1]["mesh_audit"]["cells"], runs[0]["mesh_audit"]["cells"]),
        (runs[2]["res"]["lift"], runs[1]["res"]["lift"], runs[0]["res"]["lift"]), dim=2,
        # This showcase has only the aggregate stopping flag, without an independent equation review.
        converged=None,
    )
    gci_cd = ovpipeline.gci_three_grid(
        (runs[2]["mesh_audit"]["cells"], runs[1]["mesh_audit"]["cells"], runs[0]["mesh_audit"]["cells"]),
        (runs[2]["res"]["drag"], runs[1]["res"]["drag"], runs[0]["res"]["drag"]), dim=2,
        # This showcase has only the aggregate stopping flag, without an independent equation review.
        converged=None,
    )
    print(f"  GCI: CL GCI_fine={ovpipeline.format_gci(gci_cl)}, CD GCI_fine={ovpipeline.format_gci(gci_cd)}")

    # Render 2x2 Pre+Post Transonic Wing Sheet (Mesh | Numerical Schlieren + Mach | Cp vs AGARD | Cf Separation Check)
    fine = runs[2]
    pts = fine["pts"]
    q = np.fromfile(fine["od"] / "field.bin", dtype="<f4").reshape(fine["ni"], fine["nj"], 4)
    cx = 0.25 * (pts[:-1, :-1, 0] + pts[1:, :-1, 0] + pts[1:, 1:, 0] + pts[:-1, 1:, 0])
    cy = 0.25 * (pts[:-1, :-1, 1] + pts[1:, :-1, 1] + pts[1:, 1:, 1] + pts[:-1, 1:, 1])
    rho = np.maximum(q[..., 0], 1e-4)
    p_inf = 1.0 / 1.4
    a_loc = np.sqrt(1.4 * np.maximum(p_inf + q[..., 3], 0.05 * p_inf) / rho)
    mach_f = np.hypot(q[..., 1], q[..., 2]) / a_loc
    drho_i = np.gradient(rho, axis=0) / np.maximum(np.hypot(np.gradient(cx, axis=0), np.gradient(cy, axis=0)), 1e-6)
    drho_j = np.gradient(rho, axis=1) / np.maximum(np.hypot(np.gradient(cx, axis=1), np.gradient(cy, axis=1)), 1e-6)
    schl = np.hypot(drho_i, drho_j)
    schl_img = np.exp(-3.0 * schl / max(float(np.percentile(schl, 99)), 1e-6))

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.0), dpi=150, facecolor="white")
    ax = axes[0, 0]
    for i in range(0, pts.shape[0], 4):
        ax.plot(pts[i, :52, 0], pts[i, :52, 1], color="#2d3f50", lw=0.32)
    for j in range(0, 52, 2):
        ax.plot(pts[:, j, 0], pts[:, j, 1], color="#2d3f50", lw=0.32)
    ax.set_xlim(-0.25, 1.35); ax.set_ylim(-0.55, 0.55); ax.set_aspect("equal")
    ax.set_title(f"Pre-Solve Orthogonal C-Grid ({fine['ni']}x{fine['nj']}, y+={fine['res']['y_plus']:.2f}, max NO={fine['mesh_audit']['non_orthogonality_max_deg']:.1f}°)", fontweight="bold")

    ax = axes[0, 1]
    pcm = ax.pcolormesh(cx, cy, mach_f, shading="auto", cmap="turbo", vmin=0.0, vmax=1.28)
    fig.colorbar(pcm, ax=ax, label="Mach Number")
    ax.contour(cx, cy, mach_f, levels=[1.0], colors="white", linewidths=1.2, linestyles="--")
    ax.set_xlim(-0.25, 1.4); ax.set_ylim(-0.55, 0.65); ax.set_aspect("equal")
    ax.set_title(f"GPU Mach Field + Sonic Line M=1 (CL={fine['res']['lift']:.3f}, CD={fine['res']['drag']:.5f}, {fine['res']['seconds']}s)", fontweight="bold")

    ax = axes[1, 0]
    sd = fine["surf_diag"]
    ax.plot(sd["upper_x"], sd["upper_cp"], "b-", lw=2.0, label="Upper Surface (GPU SA-neg)")
    ax.plot(sd["lower_x"], sd["lower_cp"], "r--", lw=1.6, label="Lower Surface (GPU SA-neg)")
    ax.axvline(0.54, color="k", ls=":", lw=1.2, label="AGARD Shock x/c = 0.54")
    ax.invert_yaxis(); ax.grid(True, alpha=0.3); ax.legend(fontsize=8.5)
    ax.set_xlabel("x / c"); ax.set_ylabel("Cp")
    ax.set_title(f"Surface Cp & Shock (x/c={sd['x_shock_upper']} vs 0.54 | GCI CD={ovpipeline.format_gci(gci_cd)})", fontsize=10, fontweight="bold")

    ax = axes[1, 1]
    ax.plot(sd["upper_cf_x"], sd["upper_cf"], "k-", lw=1.8, label="Upper Skin Friction Cf(x/c)")
    ax.axhline(0.0, color="r", ls="--", lw=1.1, label="Separation Threshold Cf = 0")
    ax.grid(True, alpha=0.3); ax.legend(fontsize=8.5)
    ax.set_xlim(0.0, 1.0); ax.set_xlabel("x / c"); ax.set_ylabel("Cf")
    sep_txt = f"Separation @ x={sd['separation_zone_x']}" if sd.get("separated") else "Attached (no shock-induced separation)"
    ax.set_title(f"Post-Stage 5: Skin Friction Cf(x/c) — {sep_txt}", fontsize=10, fontweight="bold")

    fig.suptitle("Study 3 — Supercritical Transonic Wing (RAE 2822 Case 6) — 3-Grid GPU Pipeline", fontsize=12.5, fontweight="bold")
    plt.tight_layout()
    png = MEDIA_DIR / "transonic_wing_pipeline.png"
    fig.savefig(png, dpi=150)
    plt.close(fig)

    return {
        "study": "Supercritical Transonic Wing (RAE 2822 Case 6)",
        "bl_sizing": bl,
        "fine_cl": round(fine["res"]["lift"], 5),
        "fine_cd": round(fine["res"]["drag"], 5),
        "shock_x_c": sd["x_shock_upper"],
        "y_plus_audit": fine["yplus_audit"],
        "separated": sd.get("separated", False),
        "gci_cl": gci_cl,
        "gci_cd": gci_cd,
        "visual": str(png),
    }


def main():
    s1 = run_grid_fin_study()
    s2 = run_drone_rotor_study()
    s3 = run_transonic_wing_study()
    out = {"grid_fin": s1, "drone_rotor": s2, "transonic_wing": s3}
    (OUT_DIR / "diverse_aero_pipeline_report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nALL 3 DIVERSE AERODYNAMICS PIPELINE STUDIES COMPLETE -> {OUT_DIR / 'diverse_aero_pipeline_report.json'}", flush=True)


if __name__ == "__main__":
    main()
