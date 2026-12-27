"""Report comparisons separately from experimental validation and certification.

Run with uv run --project backend python -m backend.validation_suite.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from backend.validation_evidence import number, require, review_airfoil, review_crosscheck, review_series, sha

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks/validation"
REPORT_PATH = ROOT / "benchmarks/VALIDATION_REPORT.md"


def read(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    json.dumps(data, allow_nan=False)
    return data


def verify_replay(gpu_folder, su2_folder):
    """Compare every reviewed value and raw file digest to the bundled baseline."""
    saved = load_scorecard()
    require(not saved["warnings"], "resolve snapshot warnings before replay")
    gpu = review_airfoil(gpu_folder, DATA / "ladson.json")
    require(gpu == saved["campaign"], "GPU evidence differs from the release")
    su2 = review_crosscheck(su2_folder, gpu_folder, DATA / "ladson.json")
    require(su2 == saved["crosscheck"], "SU2 evidence differs from the release")
    return {"gpu_runs": gpu["runs"], "su2_runs": su2["completed"],
            "matches_saved_reviews": True, "validated": False, "certified": False}


def _archive_row(row, root):
    value, ref, tol = row["measured"], row["reference"], row["tol_pct"]
    require(number(value) and number(ref) and ref != 0, "invalid archived quantity")
    require(tol is None or (number(tol) and tol > 0), "invalid archived tolerance")
    require(row["settled"] is None or type(row["settled"]) is bool, "invalid settlement flag")
    error = 100 * abs(value - ref) / abs(ref)
    require(math.isfinite(error), "invalid comparison")
    # A historical record cannot promote itself via a stored pass or validation flag.
    state = "missing"
    if row.get("value_file") and not row["value_file"].startswith("~/"):
        state = "matched"
        for key in ("value", "status"):
            if not row.get(key + "_file"):
                continue
            path = (root / row[key + "_file"]).resolve()
            require(path.is_relative_to(root.resolve()), "invalid archive path")
            if not path.is_file():
                state = "unavailable"
                break
            if sha(path) != row[key + "_sha256"]:
                state = "changed"
                break
    elif row.get("value_file"):
        state = "display only"
    return {**row, "file_state": state, "error_pct": round(error, 4),
            "within_tolerance": None if tol is None or state == "changed" else error <= tol,
            "status": "historical", "passed": None, "validated": False}


def load_scorecard(data_dir=None, root=ROOT):
    folder = data_dir or DATA
    groups, diagnostics, warnings = {}, [], []
    campaign = crosscheck = screening = followup = None
    try:
        index = read(folder / "checksums.json")
        def checked(name):
            path = folder / name
            require(sha(path) == index[name], f"changed snapshot {name}")
            return read(path)

        archive = checked("archive.json")
        rows = [_archive_row(r, root) for r in archive["rows"]]
        require(len(rows) == 36 and len({r["row"] for r in rows}) == len(rows),
                "incomplete archive or duplicate metrics")
        diagnostics = archive["excluded"]
        if any(row["file_state"] == "changed" for row in rows):
            warnings.append("Archived run files have changed. Review the source hashes before use.")
        for row in rows:
            groups.setdefault(row["group"], []).append(row)
        protocol = checked("ladson.json")
        saved = checked("ladson_review.json")
        require(saved["protocol_sha256"] == index["ladson.json"] and saved["id"] == protocol["id"]
                and saved["status"] == "diagnostic" and saved["validated"] is False,
                "wrong campaign scope")
        campaign = saved
        independent = checked("su2_review.json")
        require(independent["protocol_sha256"] == index["ladson.json"]
                and independent["gpu_manifest_sha256"] == saved["manifest_sha256"]
                and independent["runs"] == saved["runs"] == len(protocol["points"]) * 3
                and independent["validated"] is False and independent["status"] == "diagnostic",
                "wrong cross-check scope")
        crosscheck = independent
        review = checked("airfoil_review.json")
        sources = ("ladson.json", "airfoil_development.json", "airfoil_challenge.json",
                   "airfoil_handbook.json", "trip_sensitivity.json")
        require(review["evidence"] == {name: index[name] for name in sources}
                and all(sha(folder / name) == index[name] for name in sources)
                and review["source_sha256"] == protocol["pdf_sha256"]
                and review["validated"] is False and review["certified"] is False
                and review["status"] == "development", "invalid screening record")
        counts = review["su2"]["counts"]
        first = [r for r in review["su2"]["cases"] if r["level"] == 0]
        require([r["angle"] for r in first] == [p["alpha_deg"] for p in protocol["points"]]
                and len(first) == counts["angles"]
                and all(counts[k] == sum(r["gates"][k] for r in first) for k in first[0]["gates"])
                and counts["pressure_flags"] == sum(r["state"]["above_p0"] > 0 for r in first),
                "inconsistent screening counts")
        panels = review["panels"]
        test = [r for r in panels["comparisons"] if r["mach"] == 0.15]
        require(len(test) == panels["challenge_points"] == 15
                and len({(c["angle"], c["reynolds"]) for c in test}) == len(test)
                and all(panels["inside_screen"][k] == sum(
                    k in c and abs(c[k]["difference"]) <= review["challenge"][k] for c in test)
                    for k in ("lift", "drag")), "inconsistent panel counts")
        screening = {"scope": review["scope"], "counts": counts, "limits": review["challenge"],
                     "inside_screen": panels["inside_screen"], "points": len(test),
                     "blockers": review["blockers"], "comparisons": [
                         {"angle": c["angle"], **c["relative_pct"]} for c in first]}
        if "airfoil_followup.json" in index:
            fu = checked("airfoil_followup.json")
            fu_sources = ("ladson.json", "airfoil_development.json", "airfoil_challenge.json",
                          "airfoil_review.json", "airfoil_low_mach.json", "airfoil_transfer.json",
                          "airfoil_tmr.json", "airfoil_uncertainty.json", "airfoil_followup_handbook.json")
            require(fu["evidence"] == {name: index[name] for name in fu_sources}
                    and all(sha(folder / name) == index[name] for name in fu_sources)
                    and fu["source_sha256"] == protocol["pdf_sha256"]
                    and fu["validated"] is False and fu["certified"] is False
                    and fu["status"] == "development", "invalid follow-up record")
            su2_lm = fu["su2_low_mach"]
            lm_cases = su2_lm["cases"]
            lm_fine = [c for c in lm_cases if c["level"] == 2]
            lm_counts = su2_lm["counts"]
            require(len(lm_cases) == lm_counts["cases"] == len(protocol["points"]) * 3
                    and [c["angle"] for c in lm_fine] == [p["alpha_deg"] for p in protocol["points"]]
                    and all(lm_counts[k] == sum(c["gates"][k] for c in lm_cases) for k in lm_cases[0]["gates"])
                    and lm_counts["converged"] == sum(c["converged"] for c in lm_cases)
                    and lm_counts["pressure_flags"] == sum(c["state"]["above_p0"] > 0 for c in lm_cases)
                    and lm_counts["mesh_studies_passed"] == sum(
                        g["passed"] for s in su2_lm["refinement_by_angle"].values() for g in s.values()),
                    "inconsistent follow-up SU2 counts")
            tr = fu["transfer"]
            require([len(tr["groups"][k]) for k in ("retrospective", "new", "extension")] == [15, 38, 12],
                    "inconsistent transfer coverage")
            tmr = fu["tmr_verification"]
            tmr_cases = list(tmr["cases"].values())
            require(len(tmr_cases) == tmr["counts"]["cases"] == 7
                    and tmr["counts"]["converged"] == sum(c["converged"] for c in tmr_cases)
                    and tmr["counts"]["pressure_flags"] == sum(c["state"]["above_p0"] > 0 for c in tmr_cases),
                    "inconsistent TMR verification counts")
            hb_fu = checked("airfoil_followup_handbook.json")
            require(len(hb_fu["records"]) == 43
                    and fu["handbook_counts"] == {s: sum(r["status"] == s for r in hb_fu["records"])
                                                  for s in ("recorded", "partial", "open")},
                    "inconsistent follow-up handbook counts")
            fine_rows = []
            for c in lm_fine:
                ref = su2_lm["refinement_by_angle"][f"{c['angle']:.2f}"]
                fine_rows.append({
                    "angle": c["angle"],
                    "lift_pct": c["relative_pct"]["lift"],
                    "drag_pct": c["relative_pct"]["drag"],
                    "lift_gci_pct": ref["lift"]["gci_fine_pct"],
                    "drag_gci_pct": ref["drag"]["gci_fine_pct"],
                    "lift_gci_passed": ref["lift"]["passed"],
                    "drag_gci_passed": ref["drag"]["passed"],
                    "above_p0": c["state"]["above_p0"],
                })
            cc = tmr["code_comparison"]
            greg = tmr["gregory_out_of_facility"]
            followup = {
                "scope": fu["scope"],
                "counts": lm_counts,
                "comparisons": fine_rows,
                "tmr": {
                    "counts": tmr["counts"],
                    "alpha0_cd_diff_pct": cc["alpha_0_cd"]["fine_diff_vs_cfl3d_pct"],
                    "alpha10_cl_diff_pct": cc["alpha_10_cl"]["fine_diff_vs_diskin_pct"],
                    "alpha10_cd_diff_pct": cc["alpha_10_cd"]["fine_diff_vs_diskin_pct"],
                    "farfield_delta_lift_pct": tmr["farfield_sensitivity"]["delta_lift_pct"],
                    "farfield_delta_drag_pct": tmr["farfield_sensitivity"]["delta_drag_pct"],
                    "gregory_cp_mae_a0": tmr["surface_cp"]["alpha_0"]["mae"],
                    "gregory_cp_mae_a10": tmr["surface_cp"]["alpha_10"]["mae"],
                },
                "transfer": {
                    "scale": tr["scales"][0],
                    "limits": tr["limits"],
                    "retrospective_both": tr["totals"]["retrospective"]["adjusted"]["both"],
                    "new_both": tr["totals"]["new"]["adjusted"]["both"],
                    "extension_both": tr["totals"]["extension"]["adjusted"]["both"],
                    "failures": len(tr["failures"]),
                    "gregory_points": greg["points"],
                    "gregory_raw_inside": greg["raw_inside_limit"],
                    "gregory_cal_inside": greg["calibrated_inside_limit"],
                },
                "uncertainty": {
                    "partial_only": fu["uncertainty"]["partial_only"],
                    "max_grit_cd_spread": max(r["cd_spread"] for r in fu["uncertainty"]["cross_grit_m030_re6m"].values()),
                    "zero_alpha_cl_mean": fu["uncertainty"]["repeatability"]["zero_alpha_cl_mean"],
                },
                "handbook_counts": fu["handbook_counts"],
                "blockers": fu["blockers"],
            }
    except (KeyError, TypeError, OSError, ValueError, OverflowError) as exc:
        warnings.append(f"Evidence unavailable or inconsistent ({type(exc).__name__}). Recheck the release files.")
        followup = None
    rows = [r for group in groups.values() for r in group]
    return {
        "schema_version": 2, "status": "incomplete" if warnings else "unvalidated",
        "certified": False, "validated": False, "warnings": warnings,
        "scope": "Archived comparisons and a subsonic airfoil study. No industrial certification.",
        "historical_comparisons": len(rows), "diagnostics": diagnostics,
        "archive_file_states": dict(Counter(r["file_state"] for r in rows)),
        "suites": [{"name": name, "checks": group} for name, group in groups.items()],
        "campaign": campaign, "crosscheck": crosscheck, "screening": screening, "followup": followup,
    }


def write_report(scorecard=None, path=None):
    data = scorecard if scorecard is not None else load_scorecard()
    lines = ["# OpenVertical benchmark evidence", "",
             "**Experimental validation remains open. No certification is claimed.**", "",
             "Historical tolerances measure numerical agreement only. The checks below do not "
             "support an application-wide accuracy percentage.", ""]
    lines.extend(data["warnings"])
    if data.get("followup"):
        fu = data["followup"]
        fc = fu["counts"]
        tmr = fu["tmr"]
        tr = fu["transfer"]
        lines += [
            "## Subsonic airfoil verification & code cross-check follow-up", "",
            "The [follow-up verification and uncertainty report](AIRFOIL_FOLLOWUP.md) covers the 15-case "
            "all-angle low-Mach SU2 campaign, NASA Langley TMR 2DN00 code-to-code verification, "
            "within-facility and out-of-facility XFOIL transfer tests, and a partial ASME V&V 20 / NASA-HDBK-7009 "
            "uncertainty budget. The [initial screening study](AIRFOIL_QUALIFICATION.md) and original GPU/CPU "
            "campaigns below remain retained as immutable baselines.", "",
            f"- **Low-Mach SU2 (5 angles × 3 grids):** {fc['converged']}/{fc['cases']} converged, "
            f"{fc['pressure_flags']}/{fc['cases']} pressure flags, "
            f"{fc['mesh_studies_passed']}/{fc['mesh_studies_total']} GCI studies ≤ 1.5%.",
            f"- **NASA TMR 2DN00 code check (M=0.15, Re=6M, 500c):** {tmr['counts']['converged']}/{tmr['counts']['cases']} converged, "
            f"α=0° CD diff vs CFL3D {tmr['alpha0_cd_diff_pct']:+.2f}%, "
            f"α=10° CL diff vs Diskin et al. {tmr['alpha10_cl_diff_pct']:+.2f}%, CD diff {tmr['alpha10_cd_diff_pct']:+.2f}%.",
            f"- **XFOIL transfer:** Ladson {tr['retrospective_both']}/15 retrospective, {tr['new_both']}/38 new, "
            f"{tr['extension_both']}/12 high-angle extension ({tr['failures']} failures); out-of-facility Gregory & O'Reilly "
            f"{tr['gregory_raw_inside']}/{tr['gregory_points']} raw vs {tr['gregory_cal_inside']}/{tr['gregory_points']} Ladson-scaled.", "",
        ]
    elif data.get("screening"):
        lines += ["## Subsonic airfoil research", "",
                  "The [screening study and NASA handbook evidence inventory](AIRFOIL_QUALIFICATION.md) "
                  "cover the revised CPU solver, transition sensitivity and additional wind-tunnel cases. "
                  "The original GPU and CPU campaigns below remain as baselines.", ""]
    campaign = data["campaign"]
    if campaign:
        lines += ["## NACA 0012 wind-tunnel comparison", "",
                  f"[{campaign['source']}]({campaign['url']}). {campaign['scope']}", "",
                  f"{campaign['converged']} of {campaign['runs']} solutions passed the numerical checks. "
                  f"{campaign['grid_checks_passed']} of {len(campaign['cases'])*2} response studies "
                  "met the mesh criterion. Each comparison uses the final ten samples of the finest grid.",
                  "", "| Check | Runs passing |", "|---|---:|"]
        for k, count in campaign["gate_counts"].items():
            lines.append(f"| {k.replace('_', ' ')} | {count}/{campaign['runs']} |")
        lines += ["", f"Each equation must fall below {campaign['residual_limit']:g} of its own "
                  "iteration-50 norm at all ten final samples. The table shows the range of those "
                  "final-window maxima across runs.", "",
                  "| Equation | Minimum ratio | Maximum ratio | Runs passing |", "|---|---:|---:|---:|"]
        for eq, stats in campaign["residual_summary"].items():
            lines.append(f"| {eq} | {stats['min']:.4g} | {stats['max']:.4g} | {stats['passing']} |")
        lines += ["", f"Final static pressure exceeded the inlet stagnation pressure in "
                  f"{campaign['pressure_flags']} runs. The largest excess was "
                  f"{100*(campaign['max_static_to_inlet_total'] - 1):.3f}%. "
                  "This retrospective flag identifies cells to investigate. It does not quantify force error.", ""]
        lines += ["", "| Angle (°) | Coefficient | Tunnel | Computed | Difference (%) | Grid check |",
                  "|---:|---|---:|---:|---:|---|"]
        for p in campaign["cases"]:
            for name, m in p["metrics"].items():
                study = m["refinement"]
                gci = study["gci_fine_pct"]
                result = study["kind"] if gci is None else f"{gci:.3g}% GCI"
                delta = "undefined" if m["relative_pct"] is None else f"{m['relative_pct']:+.2f}"
                lines.append(f"| {p['alpha_deg']} | {name} | {m['reference']:.6g} | "
                             f"{m['measured']:.6g} | {delta} | {result} |")
        lines += ["", "### Remaining limitations", ""] + ["- " + b for b in campaign["blockers"]]
        lines += ["", "[Study protocol](validation/ladson.json) · [Evidence and checksums](validation/ladson_review.json)", ""]
    independent = data["crosscheck"]
    if independent:
        lines += ["## Independent solver diagnostic", "",
                  f"SU2 completed {independent['completed']} of {independent['runs']} runs on the exported grids. "
                  f"{independent['force_stationarity']} passed its force check, {independent['equation_screen']} "
                  f"passed the retrospective residual screen and {independent['both']} passed both.",
                  "", "For each of the five equations the maximum log₁₀ RMS over the last 50 iterations "
                  "must fall at least four decades below the maximum over the first 50. SU2 force ranges "
                  "use the final fifth of the history. These checks differ from the GPU monitors. "
                  "The following numbers are final 50-iteration means on the finest mesh.",
                  "", "| Angle (°) | Lift | Drag | Smallest drop (decades) | Stable forces |",
                  "|---:|---:|---:|---:|---|"]
        for r in independent["cases"]:
            if "failure" in r:
                lines.append(f"| {r['alpha_deg']} | Grid {r['grid_level']} failed | — | — | — |")
            elif r["grid_level"] == 2:
                lines.append(f"| {r['alpha_deg']} | {r['means']['lift']:.6g} | {r['means']['drag']:.6g} | "
                             f"{min(r['decades'].values()):.3f} | {'yes' if r['force_stationarity'] else 'no'} |")
        lines += ["", "[SU2 evidence](validation/su2_review.json) · [Review procedure](validation/README.md)", ""]
    lines += ["## Historical comparisons", "",
              "The archive keeps reported targets separate from their reviewed corrections. "
              "Values in the tolerance column are project choices. An unknown status supplies no "
              "convergence evidence. The [source inventory](validation/archive.json) records the "
              "original paths, evidence types and available file hashes.", ""]
    for suite in data["suites"]:
        lines += ["### " + suite["name"], "",
                  "| Metric | Solver | Value | Target | Error | Tolerance | Settled | Source and limitations |",
                  "|---|---|---:|---:|---:|---:|---|---|"]
        for r in suite["checks"]:
            tol = "—" if r["tol_pct"] is None else f"{r['tol_pct']:g}%"
            status = {None: "unknown", True: "yes", False: "no"}[r["settled"]]
            lines.append(f"| {r['metric']} | {r['solver']} | {r['measured']:.6g} | {r['reference']:g} "
                         f"| {r['error_pct']:.2f}% | {tol} | {status} | {r['reference_type']}. "
                         f"{r['reason']} Evidence file {r['file_state']}. |")
        lines.append("")
    lines += ["## Excluded records", ""]
    lines.extend(f"- {r['paper_id']} · {r['diagnostic']}" for r in data["diagnostics"])
    target = path or REPORT_PATH
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--campaign", type=Path, help="Recompute the NACA study from its raw run directory")
    mode.add_argument("--crosscheck", type=Path, help="Recheck the independent SU2 campaign")
    mode.add_argument("--verify-replay", type=Path, nargs=2, metavar=("GPU_DIR", "SU2_DIR"),
                      help="Audit both raw campaigns against the bundled reviews")
    parser.add_argument("--gpu-run", type=Path, help="Original GPU evidence for SU2 mesh comparison")
    mode.add_argument("--series", type=Path, help="Review a steady experimental series packet")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if bool(args.crosscheck) != bool(args.gpu_run):
        parser.error("--crosscheck and --gpu-run are required together")
    if args.verify_replay:
        result = verify_replay(*args.verify_replay)
    elif args.series:
        packet = read(args.series)
        result = review_series(packet["protocol"], packet["cases"], args.series.parent)
    elif args.crosscheck:
        result = review_crosscheck(args.crosscheck, args.gpu_run, DATA / "ladson.json")
    elif args.campaign:
        result = review_airfoil(args.campaign, DATA / "ladson.json")
    else:
        data = load_scorecard()
        if data["warnings"]:
            raise SystemExit(data["warnings"][0])
        print(write_report(data, args.output))
        return
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    if args.series and not result["eligible_for_review"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
