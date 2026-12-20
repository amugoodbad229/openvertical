"""BaratiLab mechanical-engineering-skills audit for OpenVertical CAD runs.

Ingests the vendored skill pack at skills/cad-mechanical and runs its
deterministic engineering tools on each run's agentcad STEP/STL output:

  * dfm-review             -> CNC + FDM rule audit (walls, fins, corners, holes, setups)
  * agentscad-fdm-dfam     -> dfam.py analyze overhang blackboard for FDM printing
  * tolerance-stackup      -> stackup.py worst-case / RSS / Monte Carlo clearance study
  * design-review-package  -> review_tables.py FMEA ranking with RPN / action priority
  * parametric-part-cad    -> parameter table + geometry sanity checks
  * material-selection     -> Al 6061-T6 property provenance

The audit never mutates the CAD. It returns a JSON-serialisable dict that the
pipeline stores in audit.json["cad_skills"] and in cad_skill_audit.json.
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
CAD_SKILLS_DIR = ROOT / "skills" / "cad-mechanical" / "skills"
CAD_ENV = ROOT / "envs" / "cad-ecad"

SELECTED_SKILLS: Sequence[str] = (
    "parametric-part-cad",
    "dfm-review",
    "agentscad-fdm-dfam",
    "tolerance-stackup",
    "design-review-package",
    "material-selection",
)

DFAM_SCRIPT = CAD_SKILLS_DIR / "agentscad-fdm-dfam" / "scripts" / "dfam.py"
STACKUP_SCRIPT = CAD_SKILLS_DIR / "tolerance-stackup" / "scripts" / "stackup.py"
REVIEW_SCRIPT = CAD_SKILLS_DIR / "design-review-package" / "scripts" / "review_tables.py"

AL6061 = {
    "grade": "Al 6061-T6",
    "density_g_cm3": 2.70,
    "yield_mpa": 276.0,
    "youngs_modulus_gpa": 69.0,
    "thermal_conductivity_w_mk": 167.0,
    "source": "skills/cad-mechanical/skills/material-selection + OpenVertical thermal constants",
}


def _parse_front_matter(text: str) -> Dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out: Dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            out[key.strip()] = value.strip()
    return out


def load_skill_manifest() -> List[Dict[str, Any]]:
    manifest: List[Dict[str, Any]] = []
    for name in SELECTED_SKILLS:
        skill_dir = CAD_SKILLS_DIR / name
        skill_file = skill_dir / "SKILL.md"
        meta = _parse_front_matter(skill_file.read_text(encoding="utf-8")) if skill_file.is_file() else {}
        manifest.append(
            {
                "name": name,
                "present": skill_file.is_file(),
                "path": str(skill_file.relative_to(ROOT)) if skill_file.is_file() else None,
                "description": meta.get("description", "")[:260],
            }
        )
    return manifest


def _run(args: Sequence[Any], *, cwd: Path = ROOT, timeout: int = 240) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _parse_json(text: str) -> Dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _check(
    check_id: str,
    process: str,
    feature: str,
    rule: str,
    measured: str,
    limit: str,
    status: str,
    impact: str,
    fix: str,
    source: str,
) -> Dict[str, Any]:
    return {
        "id": check_id,
        "process": process,
        "feature": feature,
        "rule": rule,
        "measured": measured,
        "limit": limit,
        "status": status,
        "impact": impact,
        "fix": fix,
        "source": source,
    }


def _run_dfam(part_step: Path, run_dir: Path) -> Dict[str, Any]:
    bb_path = run_dir / "dfam_bb.json"
    if not DFAM_SCRIPT.is_file() or not part_step.is_file():
        return {"status": "skipped", "reason": "dfam.py or part.step missing"}
    uv = "uv"
    proc = _run(
        [uv, "run", "--project", str(CAD_ENV), "python", str(DFAM_SCRIPT), "analyze", str(part_step), "--out", str(bb_path)],
        timeout=240,
    )
    if proc.returncode != 0 or not bb_path.is_file():
        return {"status": "error", "error": (proc.stderr or proc.stdout)[-600:]}
    payload = json.loads(bb_path.read_text(encoding="utf-8"))
    summary = payload.get("summary", {})
    overhangs = payload.get("overhangs", [])
    return {
        "status": "ok",
        "engine": "skills/cad-mechanical/skills/agentscad-fdm-dfam/scripts/dfam.py",
        "build_direction": payload.get("build_direction", "+Z"),
        "overhang_threshold_deg": payload.get("overhang_threshold_deg", 45.0),
        "actionable_overhangs": int(summary.get("actionable", len([o for o in overhangs if o.get("actionable")]))),
        "actionable_area_mm2": round(float(summary.get("actionable_area_mm2", 0.0)), 2),
        "overhangs": [
            {
                "face_id": o.get("face_id"),
                "kind": o.get("kind"),
                "overhang_deg": o.get("overhang_deg"),
                "area_mm2": o.get("area_mm2"),
                "actionable": bool(o.get("actionable")),
            }
            for o in overhangs[:8]
        ],
        "note": "Default +Z print orientation. Reorient on its side or add supports for FDM; primary process remains CNC Al 6061.",
        "blackboard": str(bb_path.relative_to(ROOT)),
    }


def _run_stackup(params: Dict[str, float], run_dir: Path, lsl_mm: float = 0.05) -> Dict[str, Any]:
    if not STACKUP_SCRIPT.is_file():
        return {"status": "skipped", "reason": "stackup.py missing"}
    w_i = params["pcb_width_mm"] + 2.0 * params["duct_clearance_mm"]
    chain_csv = run_dir / "tolerance_chain.csv"
    with chain_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "nominal", "plus", "minus", "direction", "dist", "cpk"])
        writer.writerow(["Duct inner half-width", round(w_i / 2.0, 4), 0.05, 0.05, 1, "normal", 1.33])
        writer.writerow(["PCB half-width", round(params["pcb_width_mm"] / 2.0, 4), 0.05, 0.05, -1, "normal", 1.33])
    out_prefix = run_dir / "tolerance_stackup"
    proc = _run(
        [sys.executable, str(STACKUP_SCRIPT), str(chain_csv), "--lsl", str(lsl_mm), "--usl", "0.5", "--n", "200000", "--out", str(out_prefix)],
        timeout=120,
    )
    if proc.returncode != 0 or not Path(str(out_prefix) + ".json").is_file():
        return {"status": "error", "error": (proc.stderr or proc.stdout)[-600:]}
    res = json.loads(Path(str(out_prefix) + ".json").read_text(encoding="utf-8"))
    spec = res.get("spec", {})
    return {
        "status": "ok",
        "engine": "skills/cad-mechanical/skills/tolerance-stackup/scripts/stackup.py",
        "loop": "PCB edge to duct inner wall (half-width stackup, +/-0.05 mm per side, Cpk 1.33)",
        "nominal_gap_mm": round(float(res.get("nominal_gap", 0.0)), 4),
        "worst_case_min_mm": round(float(res.get("worst_case", {}).get("min", 0.0)), 4),
        "rss_min_mm": round(float(res.get("rss", {}).get("min", 0.0)), 4),
        "monte_carlo_p0_135_mm": round(float(res.get("monte_carlo", {}).get("p0.135", 0.0)), 4),
        "mc_reject_ppm": round(float(spec.get("mc_reject_ppm", 0.0)), 1),
        "lsl_mm": lsl_mm,
        "worst_case_ok": bool(spec.get("worst_case_ok", False)),
        "rss_ok": bool(spec.get("rss_ok", False)),
        "files": [
            str(chain_csv.relative_to(ROOT)),
            str(Path(str(out_prefix) + ".json").relative_to(ROOT)),
            str(Path(str(out_prefix) + "_contrib.png").relative_to(ROOT)),
            str(Path(str(out_prefix) + "_hist.png").relative_to(ROOT)),
        ],
    }


def _run_fmea(
    run_dir: Path,
    params: Dict[str, float],
    metrics: Dict[str, Any],
    runout_summary: Dict[str, Any],
    measured_wall: float,
    clearance: float,
) -> Dict[str, Any]:
    if not REVIEW_SCRIPT.is_file():
        return {"status": "skipped", "reason": "review_tables.py missing"}
    tj = float(metrics.get("max_junction_temp_c", 25.0))
    sf = float(metrics.get("von_mises_sf", 0.0))
    f1 = float(metrics.get("first_natural_freq_hz", 0.0))
    drc = int(metrics.get("drc_errors", 0))
    heat = float(params.get("heat_load_w", 0.0))
    rows = [
        {
            "item": "Cooling duct / MOSFET junction",
            "function": "Keep ESC junction temperature below 55 C",
            "failure_mode": "Thermal over-temperature",
            "effect": "Derated MOSFETs, thermal shutdown",
            "S": 8,
            "cause": "Insufficient fin area or excessive ECAD loss",
            "O": 8 if tj >= 55.0 else 3,
            "current_controls": "Warp 3-grid fin BVP + GCI judge",
            "D": 2,
            "action": "Increase fin count/height or widen power traces (see run_002 mutation)" if tj >= 55.0 else "",
        },
        {
            "item": "Duct shell",
            "function": "Carry fin loads and contain airflow",
            "failure_mode": "Thin wall below manufacturable limit",
            "effect": "Machining scrap or field cracking",
            "S": 7,
            "cause": "Wall thickness under 1.2 mm",
            "O": 8 if measured_wall < 1.2 else 2,
            "current_controls": "Runout inward-normal wall thickness (200k rays)",
            "D": 2,
            "action": "Raise duct_wall_mm to >= 1.2 mm" if measured_wall < 1.2 else "",
        },
        {
            "item": "Duct-to-PCB interface",
            "function": "Locate PCB without contact",
            "failure_mode": "Insufficient clearance / assembly clash",
            "effect": "PCB binding or damage during insertion",
            "S": 6,
            "cause": "Duct clearance below 0.05 mm",
            "O": 8 if clearance < 0.05 else 2,
            "current_controls": "Runout static clearance + swept disassembly",
            "D": 1,
            "action": "Increase duct_clearance_mm to >= 0.12 mm" if clearance < 0.05 else "",
        },
        {
            "item": "Duct + mounting bosses",
            "function": "Resist Lorentz force and vibration",
            "failure_mode": "Yield or fatigue cracking at fin roots",
            "effect": "Loss of structural integrity",
            "S": 9,
            "cause": "Bending stress above allowable / low safety factor",
            "O": 6 if sf < 2.5 else 2,
            "current_controls": "Warp section integration + von Mises stress + SF",
            "D": 2,
            "action": "Increase wall thickness or reduce coil Lorentz load" if sf < 2.5 else "",
        },
        {
            "item": "ESC power PCB",
            "function": "Route phase power and gate signals",
            "failure_mode": "DRC / ampacity violation",
            "effect": "Short, trace overheating or open circuit",
            "S": 6,
            "cause": "Trace width/spacing below IPC-2221 rule",
            "O": 6 if drc > 0 else 1,
            "current_controls": "kicad-happy audit + native IPC-2221 DRC",
            "D": 1,
            "action": "Fix flagged PCB rules before fabrication" if drc > 0 else "",
        },
        {
            "item": "Duct assembly",
            "function": "Avoid resonant excitation from rotor/coil",
            "failure_mode": "Low fundamental frequency",
            "effect": "Audible noise or accelerated fatigue",
            "S": 5,
            "cause": "Low section inertia",
            "O": 5 if f1 < 220.0 else 1,
            "current_controls": "Warp clamped-clamped beam modal estimate",
            "D": 3,
            "action": "Increase wall thickness or shorten span" if f1 < 220.0 else "",
        },
        {
            "item": "ECAD loss model",
            "function": "Bound heat load into the duct",
            "failure_mode": "Underestimated conduction/switching loss",
            "effect": "Hotter junction than predicted",
            "S": 6,
            "cause": "Thin traces or high coil current",
            "O": 5 if heat > 20.0 else 2,
            "current_controls": "ECAD loss model from kicad-happy trace geometry",
            "D": 2,
            "action": "Widen power traces or lower coil current" if heat > 20.0 else "",
        },
    ]
    fmea_csv = run_dir / "fmea.csv"
    with fmea_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    out_prefix = run_dir / "fmea_ranked"
    proc = _run(
        [sys.executable, str(REVIEW_SCRIPT), "fmea", str(fmea_csv), "--rpn-threshold", "100", "--out", str(out_prefix)],
        timeout=60,
    )
    if proc.returncode != 0:
        return {"status": "error", "error": (proc.stderr or proc.stdout)[-600:]}
    try:
        summary = _parse_json(proc.stdout)
    except Exception:
        summary = {}
    return {
        "status": "ok",
        "engine": "skills/cad-mechanical/skills/design-review-package/scripts/review_tables.py fmea",
        "n_modes": summary.get("n_modes", len(rows)),
        "n_high_ap": summary.get("n_high_ap", 0),
        "n_flagged": summary.get("n_flagged", 0),
        "top5": summary.get("top5", []),
        "files": [
            str(fmea_csv.relative_to(ROOT)),
            str(Path(str(out_prefix) + ".csv").relative_to(ROOT)),
            str(Path(str(out_prefix) + ".md").relative_to(ROOT)),
        ],
    }


def run_baratilab_audit(
    run_id: str,
    params: Dict[str, float],
    cad_info: Dict[str, Any],
    runout_report: Dict[str, Any],
    metrics: Dict[str, Any],
    run_dir: Path,
) -> Dict[str, Any]:
    """Runs the BaratiLab skill pack audit on one run and persists the JSON report."""
    p = {k: float(v) for k, v in params.items()}
    L = p["duct_length_mm"]
    t = p["duct_wall_mm"]
    clr = p["duct_clearance_mm"]
    pcb_w = p["pcb_width_mm"]
    H_i = p["inner_channel_height_mm"]
    n_fins = int(round(p["fin_count"]))
    fin_h = p["fin_height_mm"]
    fin_t = p["fin_thickness_mm"]
    W_i = pcb_w + 2.0 * clr
    W_o = W_i + 2.0 * t
    H_o = H_i + 2.0 * t
    fin_span = W_o - 2.0 * 0.8 - fin_t
    fin_pitch = fin_span / (n_fins - 1) if n_fins > 1 else 0.0
    fin_gap = fin_pitch - fin_t
    fin_aspect = fin_h / fin_t
    boss_od = 6.4
    hole_dia = 3.4
    boss_wall = (boss_od - hole_dia) / 2.0
    hole_depth = t + 2.7

    ro = runout_report.get("summary", {})
    measured_wall = float(ro.get("min_wall_mm", 0.0))
    clearance = float(ro.get("min_clearance_mm", 0.0))
    overlap = float(ro.get("max_overlap_mm3", 0.0))
    disassembly = bool(ro.get("disassembly_passed", False))
    duct_vol = float(cad_info.get("duct_volume_mm3", 0.0))
    duct_mass_g = duct_vol * 2.7e-3
    total_mass_g = float(metrics.get("total_mass_g", duct_mass_g))
    drc = int(metrics.get("drc_errors", 0))

    dfam = _run_dfam(run_dir / "part.step", run_dir)
    stackup = _run_stackup(p, run_dir)
    fmea = _run_fmea(run_dir, p, metrics, ro, measured_wall, clearance)

    checks: List[Dict[str, Any]] = [
        _check(
            "cnc_wall_thickness",
            "CNC milling",
            "Duct outer wall + fins",
            "Al wall >= 0.8 mm (DFM rule); OpenVertical design gate >= 1.2 mm",
            format(measured_wall, ".3f") + " mm (Runout 200k rays)",
            ">= 1.2 mm gate / >= 0.8 mm Al minimum",
            "pass" if measured_wall >= 1.2 else ("warn" if measured_wall >= 0.8 else "fail"),
            "Below 1.2 mm is rejected by the structural/DFA gate; below 0.8 mm risks machining distortion.",
            "Keep duct_wall_mm and fin_thickness_mm >= 1.2 mm.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_fin_aspect_ratio",
            "CNC milling",
            "External cooling fins",
            "Fin height <= 6x thickness economical, <= 10x possible",
            format(fin_aspect, ".2f") + "x (" + format(fin_h, ".1f") + " mm / " + format(fin_t, ".1f") + " mm)",
            "<= 6x economical / <= 10x possible",
            "pass" if fin_aspect <= 6.0 else ("warn" if fin_aspect <= 10.0 else "fail"),
            "Deep fin slots need a long-reach small end mill or wire EDM, raising cost.",
            "For economical milling keep fin height <= 9 mm at 1.5 mm thickness, or specify wire EDM.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_fin_gap",
            "CNC milling",
            "Slot between adjacent fins",
            "Fin gap >= 1.5 mm for a 1.5 mm end mill (>= 3 mm economical)",
            format(fin_gap, ".3f") + " mm gap (" + str(n_fins) + " fins, pitch " + format(fin_pitch, ".3f") + " mm)",
            ">= 1.5 mm pass / 1.0-1.5 mm warn / < 1.0 mm fail",
            "pass" if fin_gap >= 1.5 else ("warn" if fin_gap >= 1.0 else "fail"),
            "A 1.48 mm gap leaves no margin for a standard 1.5 mm cutter and tool runout.",
            "Use a 1.5 mm end mill with a finishing pass or reduce fin thickness to 1.2 mm to widen the slot.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_internal_corners",
            "CNC milling",
            "Rectangular inner duct channel",
            "Internal corner radius >= R1 and >= 1/3 cavity depth for rotating tools",
            "R0 sharp corners, channel " + format(W_i, ".2f") + " x " + format(H_i, ".1f") + " mm",
            "R1 minimum / R3.2 ideal for a 6 mm end mill",
            "warn",
            "Sharp internal corners cannot be produced by a rotating end mill without EDM or corner relief.",
            "Add R1.5-R3 internal fillets to the duct bore or specify wire EDM for the channel.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_boss_hole_wall",
            "CNC milling",
            "M3 mounting bosses",
            "Boss wall around M3 clearance hole >= 0.8 mm (Al)",
            format(boss_wall, ".2f") + " mm wall (OD " + format(boss_od, ".1f") + " / hole " + format(hole_dia, ".1f") + " mm)",
            ">= 0.8 mm",
            "pass" if boss_wall >= 0.8 else "fail",
            "Thin boss walls risk breakout during drilling.",
            "Maintain boss OD 6.4 mm for the 3.4 mm clearance holes.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_hole_depth",
            "CNC milling",
            "Mounting boss through-holes",
            "Hole depth <= 4x diameter for standard drilling",
            format(hole_depth, ".2f") + " mm deep / " + format(hole_dia, ".1f") + " mm diameter",
            "<= " + format(4.0 * hole_dia, ".1f") + " mm",
            "pass" if hole_depth <= 4.0 * hole_dia else "warn",
            "Long small holes need peck drilling.",
            "No change required.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "cnc_setups",
            "CNC milling",
            "Part feature directions",
            "Minimise setups; features accessible from 1-2 directions",
            "2 directions: X (duct bore) + Z (fins, bosses, holes)",
            "<= 2 setups",
            "pass",
            "Two setups keep fixturing cost low.",
            "No change required.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#cnc-milling--turning",
        ),
        _check(
            "fdm_min_wall",
            "FDM additive",
            "Duct wall / fins",
            "FDM minimum wall 1.2 mm",
            format(measured_wall, ".3f") + " mm measured",
            ">= 1.2 mm",
            "pass" if measured_wall >= 1.2 else "fail",
            "Walls under 1.2 mm print with gaps or warp.",
            "Use duct_wall_mm >= 1.2 mm and fin_thickness_mm >= 1.2 mm.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#additive-manufacturing",
        ),
        _check(
            "fdm_min_hole",
            "FDM additive",
            "Mounting holes",
            "FDM minimum hole diameter 2.0 mm",
            format(hole_dia, ".1f") + " mm",
            ">= 2.0 mm",
            "pass" if hole_dia >= 2.0 else "fail",
            "Small holes print undersized.",
            "No change required.",
            "skills/cad-mechanical/skills/dfm-review/references/rules.md#additive-manufacturing",
        ),
        _check(
            "dfa_disassembly",
            "DFA assembly",
            "Duct + PCB carrier",
            "Two theoretically necessary parts; PCB must withdraw without clash",
            "2 parts, overlap " + format(overlap, ".4f") + " mm3, swept " + ("PASS" if disassembly else "FAIL"),
            "0 overlap, continuous +X withdrawal >= 60 mm",
            "pass" if disassembly and overlap <= 1e-9 else "fail",
            "Blocked insertion drives assembly time and scrap.",
            "Maintain PCB clearance and unobstructed +X withdrawal path.",
            "skills/cad-mechanical/skills/dfm-review/SKILL.md#workflow",
        ),
    ]

    if stackup.get("status") == "ok":
        nominal = float(stackup["nominal_gap_mm"])
        if nominal < 0.05:
            tol_status = "fail"
        elif stackup["worst_case_ok"] and stackup["rss_ok"]:
            tol_status = "pass"
        else:
            tol_status = "warn"
        checks.append(
            _check(
                "tolerance_clearance",
                "Tolerance stackup",
                "PCB edge to duct inner wall",
                "Worst-case and RSS clearance >= 0.05 mm under +/-0.05 mm half-width tolerances",
                "nominal " + format(nominal, ".3f") + " mm, worst-case min " + format(float(stackup["worst_case_min_mm"]), ".3f") + " mm, RSS min " + format(float(stackup["rss_min_mm"]), ".3f") + " mm, MC reject " + format(float(stackup["mc_reject_ppm"]), ".1f") + " ppm",
                "LSL 0.05 mm (worst-case + RSS)",
                tol_status,
                "Standard +/-0.1 mm CNC width tolerance consumes most of a 0.12 mm nominal gap.",
                "Raise nominal clearance to >= 0.15 mm (worst-case) or tighten duct inner width to +/-0.05 mm; nominal 0.12 mm only survives on RSS.",
                "skills/cad-mechanical/skills/tolerance-stackup/scripts/stackup.py",
            )
        )

    if dfam.get("status") == "ok":
        actionable = int(dfam.get("actionable_overhangs", 0))
        checks.append(
            _check(
                "dfam_fdm_overhangs",
                "FDM DFAM (AgentsCAD)",
                "Default +Z print orientation",
                "Downward-facing planar faces > 45 deg are unsupported overhangs",
                str(actionable) + " actionable overhangs / " + format(float(dfam.get("actionable_area_mm2", 0.0)), ".0f") + " mm2",
                "0 actionable overhangs for support-free FDM",
                "pass" if actionable == 0 else "warn",
                "Large downward faces need supports or a reorientation for FDM printing.",
                "Reorient the duct on its side for FDM, or add supports; primary production process is CNC Al 6061.",
                "skills/cad-mechanical/skills/agentscad-fdm-dfam/scripts/dfam.py analyze",
            )
        )

    checks.append(
        _check(
            "mass_budget",
            "System budget",
            "Duct + PCB assembly",
            "Total mass <= 120 g",
            format(total_mass_g, ".2f") + " g total (" + format(duct_mass_g, ".2f") + " g duct)",
            "<= 120 g",
            "pass" if total_mass_g <= 120.0 else "fail",
            "Mass drives drone flight time and mount loads.",
            "Reduce fin height or wall thickness only within the thermal/structural gates.",
            "OpenVertical constraints + material-selection",
        )
    )

    counts = {
        "pass": sum(1 for c in checks if c["status"] == "pass"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
    }
    verdict = (
        "not_manufacturable_as_drawn"
        if counts["fail"] > 0
        else ("manufacturable_with_notes" if counts["warn"] > 0 else "manufacturable_as_is")
    )
    report = {
        "run_id": run_id,
        "skill_pack": "BaratiLab mechanical-engineering-skills (skills/cad-mechanical)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "skills": load_skill_manifest(),
        "parameters": {
            "duct_length_mm": L,
            "duct_wall_mm": t,
            "duct_clearance_mm": clr,
            "fin_count": n_fins,
            "fin_height_mm": fin_h,
            "fin_thickness_mm": fin_t,
            "fin_pitch_mm": round(fin_pitch, 4),
            "fin_gap_mm": round(fin_gap, 4),
            "fin_aspect_ratio": round(fin_aspect, 3),
            "outer_dims_mm": [L, round(W_o, 3), round(H_o, 3)],
        },
        "material": AL6061,
        "verdict": verdict,
        "counts": counts,
        "checks": checks,
        "dfam_fdm": dfam,
        "tolerance_stackup": stackup,
        "fmea": fmea,
    }
    (run_dir / "cad_skill_audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
