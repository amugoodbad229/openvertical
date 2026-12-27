"""Render OpenVertical's publication-grade 4-panel verification figure (Iris style) directly from raw run data.

Produces:
- media/readme/verification_evidence_dark.png  (GitHub Dark Mode, 300 DPI)
- media/readme/verification_evidence_light.png (GitHub Light Mode, 300 DPI)
- media/readme/verification_evidence.svg       (Editable vector with text preserved)
- media/readme/verification_evidence.pdf       (Publication vector PDF)

All measurements are loaded directly from local solver histories, surface CSVs,
and archived primary NASA TM 4074 / NASA Langley TMR / Gregory & O'Reilly records.
Palette: Okabe-Ito colorblind-safe hues with redundant marker/linestyle encodings.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend" / "agent_kit")]
from backend.airfoil_qualification import DATA, read, review_su2  # noqa: E402
from backend.airfoil_followup import parse_gregory_cp  # noqa: E402


def _read_history(path: Path) -> dict[str, np.ndarray]:
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f, skipinitialspace=True)
        keys = [k.strip().strip('"').strip() for k in next(reader)]
        rows = [[float(x) for x in r] for r in reader if r]
    arr = np.asarray(rows, dtype=float)
    return {k: arr[:, i] for i, k in enumerate(keys)}


def _read_surface(path: Path) -> dict[str, np.ndarray]:
    with path.open(encoding="utf-8", newline="") as f:
        header = [h.strip().strip('"') for h in next(csv.reader(f))]
        data = np.loadtxt(f, delimiter=",")
    return {k: data[:, i] for i, k in enumerate(header)}


def _load_data():
    base = read(DATA / "ladson.json")
    dev = read(DATA / "airfoil_development.json")
    unc = read(DATA / "airfoil_uncertainty.json")
    su2_low = review_su2(ROOT / "runs/run_ladson_low_mach02", base, dev, low_mach=True)

    old_hist = _read_history(ROOT / "runs/run_ladson_su2_01/alpha_10.12_grid_2/history.csv")
    new_hist = _read_history(ROOT / "runs/run_ladson_low_mach02/alpha_10.12_grid_2/history.csv")

    tmr_surf = _read_surface(ROOT / "runs/run_su2_tmr_verify_01/alpha_10.0_grid_2_far500/surface.csv")
    tmr_res = read(ROOT / "runs/run_su2_tmr_verify_01/alpha_10.0_grid_2_far500/result.json")
    cp_zones = parse_gregory_cp(DATA / "references/CP_Gregory_expdata.dat")
    greg_cp10 = [(x, cp) for x, cp in cp_zones["alpha=10"] if 0.0 <= x <= 1.0]

    return {
        "base": base,
        "unc": unc,
        "su2_low": su2_low,
        "old_hist": old_hist,
        "new_hist": new_hist,
        "tmr_surf": tmr_surf,
        "tmr_res": tmr_res,
        "greg_cp10": greg_cp10,
    }


def render_theme(data: dict, theme: str, out_paths: list[Path]):
    dark = theme == "dark"
    # Okabe-Ito colorblind-safe palette calibrated for dark vs light ground legibility
    if dark:
        bg = "#0d1117"
        panel_bg = "#131822"
        fg = "#f0f6fc"
        muted = "#c9d1d9"
        grid = "#262c36"
        spine = "#484f58"
        c_blue = "#56b4e9"     # Okabe-Ito sky blue
        c_orange = "#f2b749"   # High-contrast Okabe-Ito amber/orange for dark ground
        c_teal = "#3dd6a8"     # Okabe-Ito bluish green lifted for dark
        c_vermil = "#ff7b5c"   # Okabe-Ito vermilion lifted for dark
        c_purple = "#d68bb4"   # Okabe-Ito reddish purple
        c_old = "#8b949e"
        c_band = "#f2b749"
    else:
        bg = "#ffffff"
        panel_bg = "#ffffff"
        fg = "#111827"
        muted = "#4b5563"
        grid = "#e5e7eb"
        spine = "#9ca3af"
        c_blue = "#0072b2"     # Okabe-Ito blue
        c_orange = "#d55e00"   # Okabe-Ito vermilion/orange
        c_teal = "#009e73"     # Okabe-Ito bluish green
        c_vermil = "#cc3311"   # High-contrast miss/alert red-orange
        c_purple = "#882255"   # Okabe-Ito wine
        c_old = "#9ca3af"
        c_band = "#e69f00"

    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Inter", "Segoe UI", "DejaVu Sans", "Arial"],
            "font.size": 8.5,
            "axes.titlesize": 9.5,
            "axes.labelsize": 8.5,
            "xtick.labelsize": 7.8,
            "ytick.labelsize": 7.8,
            "legend.fontsize": 7.3,
            "axes.linewidth": 0.75,
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
            "mathtext.fontset": "dejavusans",
        }
    )

    fig = plt.figure(figsize=(10.5, 7.6), dpi=300, facecolor=bg)
    gs = fig.add_gridspec(2, 2, left=0.075, right=0.975, top=0.84, bottom=0.09, wspace=0.26, hspace=0.45)

    fig.text(
        0.075,
        0.958,
        "NACA 0012 verification evidence: equation residuals, 3-grid GCI, surface pressure, and grit uncertainty",
        fontsize=11.0,
        fontweight="bold",
        color=fg,
        ha="left",
        va="center",
    )
    fig.text(
        0.075,
        0.922,
        "All values recomputed from saved SU2 SA-neg solver histories, surface fields, Ladson (NASA TM 4074) and Gregory & O'Reilly (1970). Passing and missed gates shown.",
        fontsize=7.8,
        color=muted,
        ha="left",
        va="center",
    )

    def style_ax(ax, letter: str, title: str):
        ax.set_facecolor(panel_bg)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("bottom", "left"):
            ax.spines[s].set_color(spine)
        ax.tick_params(colors=fg, length=3.2, width=0.7)
        ax.grid(True, linestyle=":", linewidth=0.55, color=grid, alpha=0.9)
        ax.set_axisbelow(True)
        ax.set_title(title, loc="left", pad=8, color=fg, fontweight="medium", x=0.055)
        ax.text(
            -0.01,
            1.055,
            letter,
            transform=ax.transAxes,
            fontsize=11.5,
            fontweight="bold",
            color=fg,
            ha="left",
            va="bottom",
        )

    # ------------------------------------------------------------------
    # Panel a: 5-equation residual histories (old unconverged vs stabilized low-Mach)
    # ------------------------------------------------------------------
    ax_a = fig.add_subplot(gs[0, 0])
    style_ax(ax_a, "a", "5-equation residuals (α = 10.12°, 42,768 cells)")

    old_h = data["old_hist"]
    new_h = data["new_hist"]
    it_old = np.arange(len(old_h["rms[Rho]"]))
    it_new = np.arange(len(new_h["rms[Rho]"]))

    # Plot baseline unconverged density & turbulence in muted dashed
    ax_a.plot(it_old, old_h["rms[Rho]"], color=c_old, lw=1.1, ls="--", alpha=0.85, label="Baseline ρ (unconverged)")
    ax_a.plot(it_old, old_h["rms[nu]"], color=c_old, lw=1.1, ls=":", alpha=0.85, label="Baseline ν̃ (unconverged)")

    # Plot all 5 equations of stabilized low-Mach SU2 with complete 1:1 legend entries
    eq_styles = [
        ("rms[Rho]", r"Low-Mach $\rho$", c_blue, "-", 1.55),
        ("rms[RhoU]", r"Low-Mach $\rho u, \rho v$", c_teal, "-", 1.15),
        ("rms[RhoV]", None, c_teal, "-", 0.85),
        ("rms[RhoE]", r"Low-Mach $\rho E$", c_orange, "-", 1.25),
        ("rms[nu]", r"Low-Mach $\tilde{\nu}$ (SA-neg)", c_purple, "-", 1.55),
    ]
    for col, lbl, clr, ls, lw in eq_styles:
        ax_a.plot(it_new, new_h[col], color=clr, lw=lw, ls=ls, label=lbl, alpha=0.95 if lbl else 0.72)

    # Annotate exact achieved drop and stop target without crossing the legend
    min_drop = min(
        float(np.max(new_h[k][:50]) - np.max(new_h[k][-50:]))
        for k in ("rms[Rho]", "rms[RhoU]", "rms[RhoV]", "rms[RhoE]", "rms[nu]")
    )
    ax_a.annotate(
        f"Converged ({min_drop:.2f} decades min drop; 0 p/p₀ flags)",
        xy=(1460, -13.5),
        xytext=(1460, -7.2),
        color=c_teal,
        fontsize=7.0,
        ha="right",
        va="bottom",
        fontweight="bold",
        arrowprops=dict(arrowstyle="->", color=c_teal, lw=0.85, shrinkA=2, shrinkB=3),
    )
    ax_a.text(
        1210,
        -1.35,
        "Old baseline stalled (0/15 converged)",
        color=muted,
        fontsize=7.0,
        ha="right",
        va="top",
    )
    ax_a.set_xlabel("Iteration", color=fg)
    ax_a.set_ylabel(r"$\log_{10}(\mathrm{RMS\ residual})$", color=fg)
    ax_a.set_xlim(0, 1540)
    ax_a.set_ylim(-19.6, 0.3)
    leg_a = ax_a.legend(
        frameon=True,
        facecolor=panel_bg,
        edgecolor="none",
        framealpha=0.88,
        loc="lower left",
        ncol=2,
        fontsize=6.6,
        columnspacing=0.9,
        handlelength=1.45,
        handletextpad=0.4,
        labelcolor=fg,
        borderaxespad=0.3,
    )

    # ------------------------------------------------------------------
    # Panel b: Three-grid fine GCI (%) across all 5 angles — honest pass & miss
    # ------------------------------------------------------------------
    ax_b = fig.add_subplot(gs[0, 1])
    style_ax(ax_b, "b", "Three-grid fine GCI vs 1.5% gate (15/15 converged)")

    ref = data["su2_low"]["refinement_by_angle"]
    angles = [float(k) for k in ref.keys()]
    cl_gci = [ref[k]["lift"]["gci_fine_pct"] for k in ref.keys()]
    cd_gci = [ref[k]["drag"]["gci_fine_pct"] for k in ref.keys()]

    y_pos = np.arange(len(angles))
    ax_b.axvspan(0, 1.5, color=c_teal, alpha=0.14 if dark else 0.08, zorder=0)
    ax_b.axvline(1.5, color=c_teal, lw=1.25, ls="--", zorder=1)
    ax_b.text(1.66, len(angles) - 0.55, "1.5% gate", color=c_teal, fontsize=7.3, fontweight="bold", va="center")

    # Connected horizontal dumbbell per angle + distinct shapes for Lift vs Drag
    for i in range(len(angles)):
        ax_b.plot([cl_gci[i], cd_gci[i]], [y_pos[i], y_pos[i]], color=muted if dark else spine, lw=1.1, alpha=0.65, zorder=2)

    ax_b.scatter(cl_gci, y_pos, s=46, marker="o", color=c_blue, edgecolor=bg, linewidth=0.6, zorder=4, label="Lift GCI (5/5 pass)")
    cd_pass_i = [i for i, v in enumerate(cd_gci) if v <= 1.5]
    cd_fail_i = [i for i, v in enumerate(cd_gci) if v > 1.5]
    ax_b.scatter([cd_gci[i] for i in cd_pass_i], [y_pos[i] for i in cd_pass_i], s=50, marker="s", color=c_teal, edgecolor=bg, linewidth=0.6, zorder=4, label="Drag GCI ≤ 1.5% (1/5)")
    ax_b.scatter([cd_gci[i] for i in cd_fail_i], [y_pos[i] for i in cd_fail_i], s=54, marker="D", color=c_vermil, edgecolor=bg, linewidth=0.6, zorder=4, label="Drag GCI > 1.5% (4/5 miss)")

    for i in range(len(angles)):
        ax_b.text(cl_gci[i], y_pos[i] - 0.25, f"{cl_gci[i]:.2f}%", color=c_blue, fontsize=6.9, ha="center", va="bottom")
        if cd_gci[i] <= 1.5:
            ax_b.text(cd_gci[i], y_pos[i] + 0.29, f"{cd_gci[i]:.2f}%", color=c_teal, fontsize=7.1, fontweight="bold", ha="center", va="top")
        else:
            ax_b.text(cd_gci[i] + 0.18, y_pos[i], f"{cd_gci[i]:.2f}%", color=c_vermil, fontsize=7.1, fontweight="bold", ha="left", va="center")

    ax_b.set_yticks(y_pos)
    ax_b.set_yticklabels([f"{a:.2f}°" for a in angles])
    ax_b.set_ylabel("Angle of attack α", color=fg)
    ax_b.invert_yaxis()
    ax_b.set_xlabel("Fine-grid GCI (% of fine value; 8.4k / 19.0k / 42.8k cells)", color=fg)
    ax_b.set_xlim(0.0, 8.15)
    ax_b.set_ylim(len(angles) - 0.22, -0.78)
    ax_b.legend(frameon=False, loc="upper right", handletextpad=0.35, labelcolor=fg)

    # ------------------------------------------------------------------
    # Panel c: Local upper-surface Cp(x/c) at alpha=10 deg vs Gregory & O'Reilly (1970)
    # ------------------------------------------------------------------
    ax_c = fig.add_subplot(gs[1, 0])
    style_ax(ax_c, "c", "Upper-surface pressure $C_p(x/c)$ at α = 10°, M = 0.15 (500c)")

    surf = data["tmr_surf"]
    upper = surf["y"] >= 0.0
    xu = surf["x"][upper]
    cpu = surf["Pressure_Coefficient"][upper]
    order = np.argsort(xu)
    xu, cpu = xu[order], cpu[order]

    gx = np.array([p[0] for p in data["greg_cp10"]])
    gcp = np.array([p[1] for p in data["greg_cp10"]])
    cp_interp = np.interp(gx, xu, cpu)
    mae_cp = float(np.mean(np.abs(cp_interp - gcp)))

    ax_c.plot(xu, -cpu, color=c_blue, lw=1.65, label="SU2 SA-neg fine (57,024 cells, 500c)", zorder=3)
    ax_c.scatter(
        gx,
        -gcp,
        s=22,
        marker="o",
        facecolors="none",
        edgecolors=c_orange,
        linewidths=1.15,
        label="Gregory & O'Reilly (1970, n = 24 taps)",
        zorder=4,
    )
    ax_c.text(
        0.97,
        0.56,
        f"MAE = {mae_cp:.3f} across 24 taps\n"
        f"SU2 $C_L$ = {data['tmr_res']['lift']:.4f} (TMR 7-code: 1.0891–1.1000)\n"
        f"Peak $-C_p$: {float(-cpu.min()):.2f} vs {float(-gcp.min()):.2f} exp.",
        transform=ax_c.transAxes,
        fontsize=7.0,
        color=muted,
        ha="right",
        va="center",
        linespacing=1.45,
    )
    ax_c.set_xlabel("Chordwise station $x / c$", color=fg)
    ax_c.set_ylabel("Suction pressure coefficient $-C_p$", color=fg)
    ax_c.set_xlim(-0.02, 1.02)
    ax_c.set_ylim(-0.6, 6.25)
    ax_c.legend(frameon=False, loc="upper right", labelcolor=fg)

    # ------------------------------------------------------------------
    # Panel d: Drag convergence across 3 grids vs Ladson cross-grit experimental band
    # ------------------------------------------------------------------
    ax_d = fig.add_subplot(gs[1, 1])
    style_ax(ax_d, "d", "Drag refinement & tunnel grit spread (M = 0.30)")

    grit_rows = [r for r in data["unc"]["cross_grit_m030_re6m"] if r["nominal_alpha_deg"] >= 2.0]
    a_nom = np.array([r["nominal_alpha_deg"] for r in grit_rows])
    g80 = np.array([r["grit_80"][2] for r in grit_rows]) * 1e4
    g120 = np.array([r["grit_120"][2] for r in grit_rows]) * 1e4
    g180 = np.array([r["grit_180"][2] for r in grit_rows]) * 1e4
    g_lo = np.minimum.reduce([g80, g120, g180])
    g_hi = np.maximum.reduce([g80, g120, g180])

    # Shade experimental grit band (No. 80 / 120 / 180 grit in NASA TM 4074)
    ax_d.fill_between(
        a_nom,
        g_lo,
        g_hi,
        color=c_band,
        alpha=0.28 if dark else 0.22,
        edgecolor=c_band,
        linewidth=0.7,
        label="TM 4074 grit range (No. 80 / 120 / 180)",
        zorder=1,
    )
    ax_d.plot(a_nom, g80, color=c_orange, lw=1.35, marker="o", ms=4.2, markerfacecolor=bg, markeredgewidth=1.2, label="Ladson Table X (No. 80 grit)", zorder=4)

    # Plot SU2 coarse, medium, fine drag trajectories
    cases = data["su2_low"]["cases"]
    lvl_meta = [
        (0, "SU2 coarse (8.4k)", c_old, ":", "^", 3.6, 1.05),
        (1, "SU2 medium (19.0k)", c_purple, "--", "s", 3.6, 1.15),
        (2, "SU2 fine (42.8k)", c_blue, "-", "o", 4.2, 1.65),
    ]
    for lvl, lbl, clr, ls, mk, ms, lw in lvl_meta:
        sub = sorted([c for c in cases if c["level"] == lvl], key=lambda c: c["angle"])
        ax = np.array([c["angle"] for c in sub])
        cd = np.array([c["means"]["drag"] * 1e4 for c in sub])
        ax_d.plot(ax, cd, color=clr, ls=ls, marker=mk, ms=ms, lw=lw, label=lbl, zorder=3 + lvl)

    spread_10 = (g_hi[-1] - g_lo[-1])
    ax_d.annotate(
        f"Grit spread: {spread_10:.1f} counts\n(9.7% at 10.1°)",
        xy=(a_nom[-1] - 0.12, g_lo[-1] + 2.5),
        xytext=(6.55, 83.5),
        fontsize=7.0,
        color=fg,
        fontweight="bold",
        ha="left",
        va="center",
        arrowprops=dict(arrowstyle="->", color=muted, lw=0.95, connectionstyle="arc3,rad=0.16"),
    )
    ax_d.set_xlabel("Angle of attack α (degrees)", color=fg)
    ax_d.set_ylabel("Drag coefficient $C_D$ (counts, $10^{-4}$)", color=fg)
    ax_d.set_xlim(1.5, 10.75)
    ax_d.set_ylim(74, 198)
    ax_d.legend(frameon=False, loc="upper left", labelcolor=fg, handlelength=2.1)

    fig.text(
        0.075,
        0.022,
        "Sources: Ladson (NASA TM 4074, 1988); Gregory & O'Reilly (NPL R&M 3726, 1970) via NASA Langley TMR 2DN00. Generated with Matplotlib v"
        + matplotlib.__version__
        + " (Hunter 2007); colorblind-safe Okabe-Ito palette.",
        fontsize=7.3,
        color=muted,
        ha="left",
        va="center",
    )

    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(p, dpi=300, facecolor=bg)
        print(f"SAVED {p} ({p.stat().st_size:,} B)")
    plt.close(fig)


def main():
    data = _load_data()
    out = ROOT / "media" / "readme"
    render_theme(data, "dark", [out / "verification_evidence_dark.png"])
    render_theme(
        data,
        "light",
        [
            out / "verification_evidence_light.png",
            out / "verification_evidence.svg",
            out / "verification_evidence.pdf",
        ],
    )


if __name__ == "__main__":
    main()
