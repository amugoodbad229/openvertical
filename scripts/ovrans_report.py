"""Collect local OVRANS diagnostics without accepting isolated loads as tunnel data."""

import argparse
import json
import sys
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
import ovrans


def number(value, spec=".3g"):
    return "—" if value is None else format(value, spec)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    a = p.parse_args()
    rows = []
    for f in sorted(a.folder.glob("*/*/report.json")):
        r = json.loads(f.read_text())
        checks = ovrans.assess(r["history"])
        if r["assessment"] != checks:
            raise ValueError(f"Stale assessment in {f}")
        s = r["history"][-1]
        window = r["history"][-20:]
        shear = [sample.get("CA_viscous") for sample in window]
        mean_shear = fmean(shear) if "means" in checks and None not in shear else None
        rows.append(
            {
                "fin": r["family"],
                "model": r["case"]["model"],
                "case": r["case"],
                "signature": r.get("signature"),
                "cells": r["cells"],
                "iterations": s["iteration"],
                "last_viscous_CA": s.get("CA_viscous"),
                "mean_viscous_CA": mean_shear,
                "last_yplus_max": None if r["case"]["model"] == "euler" else s["max_yplus"],
                "wall_yplus_ok": r.get("wall_yplus_ok"),
                "mesh_quality": r.get("mesh_quality", {}),
                "post_update_pressure": r.get("post_update_pressure", {}),
                "pre_update_residuals": r.get("pre_update_residuals", {}),
                "device_buffer_bytes": r["device_buffer_bytes"],
                "gpu": r["device"],
                "assessment": checks,
                "verification": ovrans.verify([r]),
                "report": f.relative_to(a.folder).as_posix(),
            }
        )
    if not rows:
        raise ValueError("No reports found")
    (a.folder / "summary.json").write_text(
        json.dumps(rows, indent=2, allow_nan=False) + "\n"
    )
    lines = [
        "# Isolated fin GPU checks",
        "",
        "**Unvalidated.** These solver diagnostics cover isolated fins. The geometry omits installation effects. Do not use the loads to rank designs or claim tunnel agreement.",
        "",
    ]
    if all(row["case"] == rows[0]["case"] for row in rows):
        case = rows[0]["case"]
        lines.extend([
            f"Mach {case['mach']:g}, {case['alpha']:g}° incidence, Re {case['reynolds']:,.0f}. "
            f"Requested order {case.get('order', 'unrecorded')}. "
            f"Initial CFL {case['cfl']:g}, maximum {case.get('cfl_max', case['cfl']):g}.",
            "",
        ])
    lines += [
        "| Fin | Model | Cells | Steps | Final max y+ | CN drift | CA drift | Flow residual ratio | Mean CA | Mean viscous CA | Failed checks |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        check = row["assessment"]
        failed = ", ".join(
            k for k, v in check.get("gates", {}).items() if not v
        ) or check.get("reason", "none")
        drift = check.get("drift_pct_per_100", {})
        lines.append(
            f"| [{row['fin']}]({row['report']}) | {row['model'].upper()} | {row['cells']:,} | {row['iterations']} | "
            f"{number(row['last_yplus_max'], '.3f')} | {number(drift.get('CN'), '.3f')}% | {number(drift.get('CA'), '.3f')}% | "
            f"{number(check.get('residual_ratio'))} | {number(check.get('means', {}).get('CA'), '.5f')} | "
            f"{number(row['mean_viscous_CA'], '.5f')} | {failed} |"
        )
    lines.extend(
        [
            "",
            "Drift is the absolute change per 100 iterations from consecutive 200-iteration windows sampled every 10 steps. Residual ratios compare the maximum in the last window to the first sample. Flow and each active turbulence equation must fall below 0.0001.",
            "",
            "Mean CA and its viscous contribution use the same 200-iteration window. Both coefficients are dimensionless.",
            "",
            "## Local checks",
            "",
            "| Fin | Model | Median tet / prism volume | k or SA ratio | ω ratio | Interface share of k or SA (%) | Peak wall p / inlet p₀ | Flagged wall area (%) | Signed CA share (%) | Pressure review |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for row in rows:
        p = row["post_update_pressure"]
        ratio = row["mesh_quality"].get("tet_to_wedge_volume_ratio", {}).get("median")
        share = row["pre_update_residuals"].get("turbulence_1", {}).get("interface_share_pct")
        tr = row["assessment"].get("turbulence_ratios")
        k = tr[0] if tr and row["model"] in ("sa", "sst") else None
        omega = tr[1] if tr and row["model"] == "sst" else None
        review = {True: "required", False: "clear", None: "unknown"}[p.get("requires_review")]
        lines.append(
            f"| {row['fin']} | {row['model'].upper()} | {number(ratio, ',.0f')} | {number(k)} | {number(omega)} | "
            f"{number(share)} | {number(p.get('max_wall_pressure_over_inlet_total'), '.3f')} | "
            f"{number(p.get('high_pressure_wall_area_pct'), '.3f')} | "
            f"{number(p.get('high_pressure_signed_CA_share_pct'), '.2f')} | {review} |"
        )
    lines.extend([
        "",
        "First-cell y⁺ alone cannot establish wall-profile resolution. The interface column gives the percentage of squared integrated residual in tetrahedra touching prisms, sampled before the last update.",
        "",
        "Pressure and load shares use the saved post-update state. Flagged wall faces exceed the prescribed inlet total pressure. Their signed share of monitored axial force includes shear and does not estimate force error. A dash denotes an unavailable or inapplicable measurement.",
    ])
    (a.folder / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
