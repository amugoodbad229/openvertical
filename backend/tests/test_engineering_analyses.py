"""OpenVertical Phase 6 - comprehensive engineering verification suite.

Validates every physics and manufacturing gate end-to-end against freshly
regenerated run_001 (baseline, intentional FAIL) and run_002 (mutated PASS,
Pareto-optimal, GCI < 1.5%) artifacts:

  1. CAD & Parametric B-Rep       (build123d / agentcad in envs/cad-ecad)
  2. GPU Geometry & DFA           (runout check / wall / swept in envs/gpu-sim)
  3. ECAD & Cross-Domain Coupling (skills/ecad-pcb kicad-happy + manifest)
  4. Thermal & Structural FEA     (Warp kernels in envs/gpu-sim + field_exporter)
  5. Aero & Electromagnetics      (NeuralFoil / AeroSandbox + Magpylib in envs/aero-emag)
  6. Mesh Independence & GCI      (backend/gpu_dispatcher.py Richardson / GCI)
  7. STRING solver                (String_Agent four-chain + A4 harp)
  8. Parallel candidate evaluation (overlapping run windows)
  9. Kelvin PCB audit             (DRC JSON + SVG export)
 10. CFD and heat transfer        (OpenFOAM 2506 channel + conduction)
 11. FDTD electromagnetics        (2D Yee-grid vacuum + PEC reflection)
 12. Rigid-body contact           (MuJoCo sphere-plane contact)
 13. STRING World simulations     (MPM bread/fluid/pour + FEM filament contact)

Run from the repository root (PowerShell):
    $env:PYTHONPATH='.'; uv run --project backend python backend/tests/test_engineering_analyses.py

The suite writes a machine-readable summary to runs/verification_report.json
and exits non-zero unless all 13 engineering checks pass.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import matplotlib
import numpy as np
import trimesh
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backend.run_vertical_slice as rv  # noqa: E402
from backend.kelvin_board import run_drc as run_kelvin_drc  # noqa: E402
from backend.field_exporter import export_scalar_glb  # noqa: E402
from backend.gpu_dispatcher import (  # noqa: E402
    compute_gci,
    detect_gpu_hardware,
    plan_h_refinement,
    run_mesh_independence_study,
)
from backend.manifest_schema import AssemblyManifest  # noqa: E402

RUN_IDS: Tuple[str, str] = ("run_001", "run_002")
DEFAULT_REPORT = rv.RUNS_DIR / "verification_report.json"
UV_EXE = shutil.which("uv")


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _json_safe(value: Any) -> Any:
    """Recursively converts numpy/path objects to strict JSON-compatible values."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def _require_uv() -> str:
    if not UV_EXE:
        raise RuntimeError("uv executable not found on PATH")
    return UV_EXE


def _run_cmd(
    args: Sequence[Any],
    *,
    input_text: Optional[str] = None,
    cwd: Path = ROOT,
    timeout: int = 300,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd),
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_runs() -> Dict[str, Dict[str, Any]]:
    runs: Dict[str, Dict[str, Any]] = {}
    for rid in RUN_IDS:
        run_dir = rv.RUNS_DIR / rid
        runs[rid] = {
            "dir": run_dir,
            "manifest_path": run_dir / "assembly_manifest.json",
            "manifest": AssemblyManifest.model_validate_json(
                (run_dir / "assembly_manifest.json").read_text(encoding="utf-8")
            ),
            "metrics": _load_json(run_dir / "metrics.json"),
            "audit": _load_json(run_dir / "audit.json"),
            "runout": _load_json(run_dir / "runout_report.json"),
        }
    return runs


def _run_cad_builder(jobs: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Executes rv.CAD_BUILDER_SCRIPT inside envs/cad-ecad for custom CAD variants."""
    uv = _require_uv()
    with tempfile.TemporaryDirectory(prefix="ov_verify_cad_") as tmp:
        tmp_path = Path(tmp)
        summary_path = tmp_path / "cad_summary.json"
        script_path = tmp_path / "cad_builder.py"
        script_path.write_text(rv.CAD_BUILDER_SCRIPT, encoding="utf-8")
        payload = {"summary_path": str(summary_path), "jobs": list(jobs)}
        proc = _run_cmd(
            [uv, "run", "--project", str(rv.CAD_ENV), "python", str(script_path)],
            input_text=json.dumps(payload),
            timeout=420,
        )
        if proc.returncode != 0 or not summary_path.exists():
            raise RuntimeError(
                f"CAD builder failed (exit {proc.returncode}).\n"
                f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
            )
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    return {row["run_id"]: row for row in summary["results"]}


def _agentcad_inspect(step_path: Path) -> Dict[str, Any]:
    """Runs agentcad inspect --summary in a temp cwd (avoids polluting repo .agentcad/)."""
    uv = _require_uv()
    with tempfile.TemporaryDirectory(prefix="ov_verify_agentcad_") as tmp:
        proc = _run_cmd(
            [
                uv,
                "run",
                "--project",
                str(rv.CAD_ENV),
                "agentcad",
                "inspect",
                str(step_path.resolve()),
                "--summary",
            ],
            cwd=Path(tmp),
            timeout=180,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"agentcad inspect failed (exit {proc.returncode}).\n"
            f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )
    return rv._parse_json_from_output(proc.stdout)


def _extract_agentcad_volume(payload: Dict[str, Any]) -> Optional[float]:
    layers = (payload.get("validation") or {}).get("layers") or {}
    containers = [
        layers.get("structure") or {},
        payload.get("structure") or {},
        payload,
    ]
    for container in containers:
        if not isinstance(container, dict):
            continue
        solids = container.get("solids")
        if isinstance(solids, list) and solids and isinstance(solids[0], dict):
            volume = solids[0].get("volume")
            if volume is not None and math.isfinite(float(volume)) and float(volume) > 0.0:
                return float(volume)
    return None


def _build123d_step_volume(step_path: Path) -> float:
    """Fallback STEP volume evaluation via build123d import_step inside envs/cad-ecad."""
    uv = _require_uv()
    code = (
        "import sys; from build123d import import_step; "
        "shape = import_step(sys.argv[1]); print(float(shape.volume))"
    )
    proc = _run_cmd(
        [uv, "run", "--project", str(rv.CAD_ENV), "python", "-c", code, str(step_path.resolve())],
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"build123d import_step failed: {proc.stderr[-1000:]}")
    return float(proc.stdout.strip().splitlines()[-1])


AERO_EMAG_PROBE_SCRIPT = r'''
import json
import sys
from pathlib import Path

import aerosandbox as asb
import magpylib as magpy
import neuralfoil as nf
import numpy as np
import skrf as rf

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from backend.workers.aero_emag_worker import compute_aero, compute_lorentz_force

payload = json.loads(sys.stdin.read())
p2 = {k: float(v) for k, v in payload["run_002_params"].items()}
p1 = {k: float(v) for k, v in payload["run_001_params"].items()}
reynolds = float(payload["reynolds"])

airfoil = asb.Airfoil("naca4412")
alphas = [-4.0, 0.0, 4.0, 8.0, 12.0]
polar = []
for alpha in alphas:
    res = nf.get_aero_from_airfoil(airfoil=airfoil, alpha=alpha, Re=reynolds, model_size="large")
    polar.append(
        {
            "alpha_deg": alpha,
            "cl": float(np.asarray(res["CL"]).ravel()[0]),
            "cd": float(np.asarray(res["CD"]).ravel()[0]),
            "cm": float(np.asarray(res["CM"]).ravel()[0]),
            "analysis_confidence": float(np.asarray(res["analysis_confidence"]).ravel()[0]),
        }
    )

res10 = nf.get_aero_from_airfoil(airfoil=airfoil, alpha=10.0, Re=reynolds, model_size="large")
alpha10 = {
    "cl": float(np.asarray(res10["CL"]).ravel()[0]),
    "cd": float(np.asarray(res10["CD"]).ravel()[0]),
    "analysis_confidence": float(np.asarray(res10["analysis_confidence"]).ravel()[0]),
}

emag1 = compute_lorentz_force(p1)
emag2 = compute_lorentz_force(p2)
emag2_turns_2x = compute_lorentz_force(
    {**p2, "stator_coil_turns": p2["stator_coil_turns"] * 2.0}
)
aero1 = compute_aero(p1)
aero2 = compute_aero(p2)

out = {
    "versions": {
        "aerosandbox": str(getattr(asb, "__version__", "unknown")),
        "neuralfoil": str(getattr(nf, "__version__", "unknown")),
        "magpylib": str(getattr(magpy, "__version__", "unknown")),
        "scikit_rf": str(getattr(rf, "__version__", "unknown")),
        "numpy": np.__version__,
    },
    "polar": polar,
    "alpha10": alpha10,
    "emag_run_001": emag1,
    "emag_run_002": emag2,
    "emag_run_002_turns_2x": emag2_turns_2x,
    "aero_run_001": aero1,
    "aero_run_002": aero2,
}
Path(payload["out_path"]).write_text(json.dumps(out, indent=2), encoding="utf-8")
'''


def _run_aero_emag_probe(payload: Dict[str, Any]) -> Dict[str, Any]:
    uv = _require_uv()
    with tempfile.TemporaryDirectory(prefix="ov_verify_aero_") as tmp:
        tmp_path = Path(tmp)
        script_path = tmp_path / "aero_emag_probe.py"
        out_path = tmp_path / "aero_emag_probe.json"
        script_path.write_text(AERO_EMAG_PROBE_SCRIPT, encoding="utf-8")
        full_payload = {**payload, "out_path": str(out_path)}
        proc = _run_cmd(
            [uv, "run", "--project", str(rv.AERO_ENV), "python", str(script_path), str(ROOT)],
            input_text=json.dumps(full_payload),
            timeout=300,
        )
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(
                f"aero-emag probe failed (exit {proc.returncode}).\n"
                f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-2000:]}"
            )
        return json.loads(out_path.read_text(encoding="utf-8"))


class Recorder:
    """Collects named assertions and measurements for one engineering check."""

    def __init__(self, check_id: int, key: str, name: str):
        self.check_id = check_id
        self.key = key
        self.name = name
        self.assertions: List[Dict[str, Any]] = []
        self.measurements: Dict[str, Any] = {}

    def check(self, name: str, condition: Any, detail: Any = None) -> None:
        passed = bool(condition)
        entry: Dict[str, Any] = {"name": name, "passed": passed}
        if detail is not None:
            entry["detail"] = _json_safe(detail)
        self.assertions.append(entry)
        if not passed:
            message = f"Assertion failed: {name}"
            if detail is not None:
                message += f" | {detail}"
            raise AssertionError(message)

    def finite(
        self,
        name: str,
        value: Any,
        *,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
    ) -> float:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            self.check(name, False, f"non-numeric value: {value!r}")
            raise AssertionError(f"non-numeric value: {value!r}")
        ok = math.isfinite(numeric)
        if ok and min_value is not None:
            ok = numeric >= min_value
        if ok and max_value is not None:
            ok = numeric <= max_value
        detail: Dict[str, Any] = {"value": numeric}
        if min_value is not None:
            detail["min"] = min_value
        if max_value is not None:
            detail["max"] = max_value
        self.check(name, ok, detail)
        return numeric

    def measure(self, key: str, value: Any) -> None:
        self.measurements[key] = _json_safe(value)


# ---------------------------------------------------------------------------
# Check 1: CAD & Parametric B-Rep
# ---------------------------------------------------------------------------


def check_cad_parametric_brep(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    r2 = runs["run_002"]
    m2: AssemblyManifest = r2["manifest"]
    p2 = {k: float(v) for k, v in m2.parameters.items()}
    run_dir: Path = r2["dir"]

    # --- Pydantic manifest schema (single source of truth) ---
    for rid in RUN_IDS:
        manifest = runs[rid]["manifest"]
        params = manifest.parameters
        rec.check(f"{rid}: assembly_manifest.json validates as AssemblyManifest", isinstance(manifest, AssemblyManifest))
        rec.check(
            f"{rid}: fin_count and duct_wall_mm are positive",
            float(params.get("fin_count", 0.0)) > 0.0 and float(params.get("duct_wall_mm", 0.0)) > 0.0,
            {"fin_count": params.get("fin_count"), "duct_wall_mm": params.get("duct_wall_mm")},
        )
    invalid_manifest = {**m2.model_dump(mode="json"), "fidelity": "not_a_valid_fidelity"}
    invalid_rejected = False
    try:
        AssemblyManifest.model_validate(invalid_manifest)
    except ValidationError:
        invalid_rejected = True
    rec.check("AssemblyManifest rejects invalid fidelity literal", invalid_rejected)

    # --- STEP B-Rep validation via agentcad (inside envs/cad-ecad) ---
    step_path = run_dir / "part.step"
    stl_path = run_dir / "part.stl"
    pcb_stl_path = run_dir / "pcb.stl"
    rec.check("run_002 part.step exists (>10 KB)", step_path.is_file() and step_path.stat().st_size > 10_000, step_path.stat().st_size if step_path.is_file() else None)
    rec.check("run_002 part.stl exists (>10 KB)", stl_path.is_file() and stl_path.stat().st_size > 10_000, stl_path.stat().st_size if stl_path.is_file() else None)
    rec.check("run_002 pcb.stl exists (>1 KB)", pcb_stl_path.is_file() and pcb_stl_path.stat().st_size > 1_000, pcb_stl_path.stat().st_size if pcb_stl_path.is_file() else None)
    header = step_path.read_bytes()[:64].decode("ascii", errors="replace")
    rec.check("run_002 part.step has ISO-10303-21 STEP header", "ISO-10303-21" in header, header[:40])

    inspect_payload = _agentcad_inspect(step_path)
    inspect_message = (inspect_payload.get("validation") or {}).get("message") or inspect_payload.get("message")
    rec.measure(
        "agentcad_inspect",
        {
            "status": inspect_payload.get("status"),
            "is_valid": inspect_payload.get("is_valid"),
            "solid_count": inspect_payload.get("solid_count"),
            "shell_count": inspect_payload.get("shell_count"),
            "format_detected": inspect_payload.get("format_detected"),
            "size_bytes": inspect_payload.get("size_bytes"),
            "validation_message": inspect_message,
        },
    )
    rec.check("agentcad inspect returns success", inspect_payload.get("status") == "success", inspect_message)
    rec.check("agentcad validates STEP B-Rep as valid", inspect_payload.get("is_valid") is True)
    rec.check(
        "agentcad STEP contains a single solid with a single closed shell",
        inspect_payload.get("solid_count") == 1 and inspect_payload.get("shell_count") == 1,
        {"solid_count": inspect_payload.get("solid_count"), "shell_count": inspect_payload.get("shell_count")},
    )
    layers = (inspect_payload.get("validation") or {}).get("layers") or {}
    for layer_name in ("file_parse", "kernel_load", "brep_check", "shell_closure", "mesh_manifold", "structure"):
        layer_status = (layers.get(layer_name) or {}).get("status")
        rec.check(f"agentcad validation layer '{layer_name}' passes", layer_status == "pass", layer_status)
    shell = layers.get("shell_closure") or {}
    rec.check(
        "STEP shell closure: 1 closed shell, 0 open shells, 0 free edges",
        shell.get("closed_shell_count") == 1 and shell.get("open_shell_count") == 0 and shell.get("free_edge_count") == 0,
        {k: shell.get(k) for k in ("closed_shell_count", "open_shell_count", "free_edge_count")},
    )
    mesh_layer = layers.get("mesh_manifold") or {}
    rec.check(
        "agentcad mesh manifold layer passes with >1000 triangles",
        mesh_layer.get("status") == "pass" and int(mesh_layer.get("triangle_count") or 0) > 1000,
        {k: mesh_layer.get(k) for k in ("status", "triangle_count", "vertex_count")},
    )
    step_volume = _extract_agentcad_volume(inspect_payload)
    if step_volume is None:
        step_volume = _build123d_step_volume(step_path)
    step_volume = rec.finite("STEP B-Rep volume positive (mm^3)", step_volume, min_value=1000.0)

    # --- agentcad project workflow: run + check-spec + persisted report ---
    agentcad_report_path = run_dir / "agentcad_report.json"
    rec.check("run_002 agentcad_report.json exists", agentcad_report_path.is_file(), str(agentcad_report_path))
    agentcad_report = _load_json(agentcad_report_path)
    ac_run = agentcad_report.get("run") or {}
    ac_spec = agentcad_report.get("check_spec") or {}
    rec.check(
        "run_002 built through agentcad run (status success, valid B-Rep, delivery ready)",
        ac_run.get("status") == "success"
        and (ac_run.get("metrics") or {}).get("is_valid") is True
        and (ac_run.get("validation") or {}).get("is_valid") is True
        and (ac_run.get("delivery_readiness") or {}).get("ready") is True,
        {"status": ac_run.get("status"), "is_valid": (ac_run.get("metrics") or {}).get("is_valid")},
    )
    rec.check(
        "run_002 agentcad mesh validation reports watertight + manifold STL",
        (((ac_run.get("mesh_validation") or {}).get("stl") or {}).get("watertight") is True)
        and (((ac_run.get("mesh_validation") or {}).get("stl") or {}).get("manifold") is True),
        (ac_run.get("mesh_validation") or {}).get("stl", {}).get("message"),
    )
    spec_features = ac_spec.get("matched_features") or []
    spec_names = {row.get("name") for row in spec_features}
    rec.check(
        "run_002 agentcad check-spec passes all ECAD-hole / boss / keepout / material probes",
        ac_spec.get("passed") is True
        and len(spec_features) >= 5
        and all(row.get("passed") is True for row in spec_features)
        and {"ecad_mounting_holes", "mounting_bosses", "inner_channel_keepout", "fin_material_probe", "top_wall_probe"} <= spec_names,
        {"passed": ac_spec.get("passed"), "features": sorted(spec_names)},
    )
    audit2 = r2["audit"]
    rec.check(
        "run_002 audit.json records agentcad engine + check-spec pass",
        "agentcad" in str(audit2.get("cad_engine", ""))
        and (audit2.get("agentcad") or {}).get("check_spec_passed") is True,
        audit2.get("cad_engine"),
    )

    # --- BaratiLab mechanical-engineering-skills audit (DFM / DFAM / stackup / FMEA) ---
    skills_audit = audit2.get("cad_skills") or {}
    skill_rows = skills_audit.get("skills") or []
    skill_names = {row.get("name") for row in skill_rows}
    rec.check(
        "BaratiLab mechanical-engineering-skills pack ingested (6 skills present)",
        "BaratiLab" in str(skills_audit.get("skill_pack", ""))
        and len(skill_rows) >= 6
        and all(row.get("present") is True for row in skill_rows)
        and {"dfm-review", "agentscad-fdm-dfam", "tolerance-stackup", "design-review-package", "parametric-part-cad", "material-selection"} <= skill_names,
        sorted(skill_names),
    )
    skill_checks = {row.get("id"): row for row in (skills_audit.get("checks") or [])}
    rec.check(
        "BaratiLab DFM audit evaluates CNC, FDM, DFA, tolerance, DFAM and mass rules",
        {"cnc_wall_thickness", "cnc_fin_aspect_ratio", "cnc_fin_gap", "cnc_internal_corners", "fdm_min_wall", "dfa_disassembly", "tolerance_clearance", "dfam_fdm_overhangs", "mass_budget"} <= set(skill_checks),
        sorted(skill_checks),
    )
    rec.check(
        "run_002 BaratiLab verdict: manufacturable_with_notes, 0 failures, wall/DFA pass",
        skills_audit.get("verdict") == "manufacturable_with_notes"
        and int((skills_audit.get("counts") or {}).get("fail", -1)) == 0
        and (skill_checks.get("cnc_wall_thickness") or {}).get("status") == "pass"
        and (skill_checks.get("fdm_min_wall") or {}).get("status") == "pass"
        and (skill_checks.get("dfa_disassembly") or {}).get("status") == "pass",
        {"verdict": skills_audit.get("verdict"), "counts": skills_audit.get("counts")},
    )
    stackup = skills_audit.get("tolerance_stackup") or {}
    rec.check(
        "BaratiLab tolerance stackup executes: nominal 0.12 mm, worst-case 0.02 mm, 45 ppm MC reject",
        stackup.get("status") == "ok"
        and abs(float(stackup.get("nominal_gap_mm", 0.0)) - 0.12) < 1e-3
        and abs(float(stackup.get("worst_case_min_mm", 0.0)) - 0.02) < 1e-3
        and float(stackup.get("mc_reject_ppm", 1e9)) < 100.0
        and (skill_checks.get("tolerance_clearance") or {}).get("status") == "warn",
        {"nominal_mm": stackup.get("nominal_gap_mm"), "worst_case_min_mm": stackup.get("worst_case_min_mm"), "mc_reject_ppm": stackup.get("mc_reject_ppm")},
    )
    dfam = skills_audit.get("dfam_fdm") or {}
    rec.check(
        "BaratiLab AgentsCAD dfam.py analyze runs on run_002 STEP (overhang blackboard)",
        dfam.get("status") == "ok"
        and dfam.get("actionable_overhangs") is not None
        and float(dfam.get("actionable_area_mm2", -1.0)) > 0.0
        and (run_dir / "dfam_bb.json").is_file(),
        {"actionable": dfam.get("actionable_overhangs"), "area_mm2": dfam.get("actionable_area_mm2")},
    )
    fmea2 = skills_audit.get("fmea") or {}
    rec.check(
        "BaratiLab design-review FMEA runs: 7 failure modes ranked, 0 high-AP for run_002",
        fmea2.get("status") == "ok" and int(fmea2.get("n_modes", 0)) == 7 and int(fmea2.get("n_high_ap", -1)) == 0,
        {"n_modes": fmea2.get("n_modes"), "n_high_ap": fmea2.get("n_high_ap"), "n_flagged": fmea2.get("n_flagged")},
    )
    for fname in ("cad_skill_audit.json", "dfam_bb.json", "tolerance_stackup.json", "fmea_ranked.md", "agentcad_spec.json", "agentcad_report.json"):
        rec.check(f"run_002 artifact '{fname}' exists", (run_dir / fname).is_file() and (run_dir / fname).stat().st_size > 100, fname)
    skills_audit1 = runs["run_001"]["audit"].get("cad_skills") or {}
    skill_checks1 = {row.get("id"): row for row in (skills_audit1.get("checks") or [])}
    rec.check(
        "run_001 BaratiLab verdict: not_manufacturable_as_drawn (FDM wall + tolerance fail)",
        skills_audit1.get("verdict") == "not_manufacturable_as_drawn"
        and (skill_checks1.get("fdm_min_wall") or {}).get("status") == "fail"
        and (skill_checks1.get("tolerance_clearance") or {}).get("status") == "fail"
        and int((skills_audit1.get("counts") or {}).get("fail", 0)) >= 2,
        {"verdict": skills_audit1.get("verdict"), "counts": skills_audit1.get("counts")},
    )
    rec.measure(
        "agentcad_build",
        {
            "engine": agentcad_report.get("engine"),
            "version": ac_run.get("version"),
            "label": ac_run.get("label"),
            "metrics": ac_run.get("metrics"),
            "check_spec": ac_spec,
        },
    )
    rec.measure(
        "baratilab_audit",
        {
            "verdict": skills_audit.get("verdict"),
            "counts": skills_audit.get("counts"),
            "checks": [{"id": c.get("id"), "status": c.get("status"), "measured": c.get("measured")} for c in (skills_audit.get("checks") or [])],
            "dfam_fdm": dfam,
            "tolerance_stackup": stackup,
            "fmea": fmea2,
            "run_001_verdict": skills_audit1.get("verdict"),
        },
    )

    # --- STL watertightness + dimensional consistency with manifest ---
    part_mesh = trimesh.load(str(stl_path), force="mesh")
    rec.check(
        "part.stl loads as triangle mesh",
        isinstance(part_mesh, trimesh.Trimesh) and len(part_mesh.vertices) > 500 and len(part_mesh.faces) > 1000,
        {"vertices": len(part_mesh.vertices), "faces": len(part_mesh.faces)},
    )
    rec.check("part.stl is watertight", bool(part_mesh.is_watertight))
    rec.check("part.stl has consistent winding", bool(part_mesh.is_winding_consistent))
    rec.check("part.stl vertices are all finite", bool(np.isfinite(part_mesh.vertices).all()))
    stl_volume = rec.finite("part.stl volume positive (mm^3)", float(part_mesh.volume), min_value=1000.0)
    rec.check(
        "part.stl volume agrees with STEP B-Rep volume within 1%",
        abs(stl_volume - step_volume) / step_volume < 0.01,
        {"stl_mm3": round(stl_volume, 3), "step_mm3": round(step_volume, 3)},
    )

    wall = p2["duct_wall_mm"]
    clr = p2["duct_clearance_mm"]
    L = p2["duct_length_mm"]
    H_i = p2["inner_channel_height_mm"]
    fin_h = p2["fin_height_mm"]
    fin_t = p2["fin_thickness_mm"]
    W_o = p2["pcb_width_mm"] + 2.0 * clr + 2.0 * wall
    H_o = H_i + 2.0 * wall
    lo, hi = part_mesh.bounds
    span = hi - lo
    rec.check("part.stl X span equals duct_length_mm", abs(float(span[0]) - L) < 0.05, {"span_x": round(float(span[0]), 4), "expected": L})
    rec.check("part.stl Y span equals W_o = pcb + 2*clearance + 2*wall", abs(float(span[1]) - W_o) < 0.05, {"span_y": round(float(span[1]), 4), "expected": W_o})
    rec.check("part.stl top Z equals H_o/2 + fin_height_mm", abs(float(hi[2]) - (H_o / 2.0 + fin_h)) < 0.05, {"top_z": round(float(hi[2]), 4), "expected": H_o / 2.0 + fin_h})
    rec.check("part.stl bottom Z equals -H_o/2 - 2.5 mm mounting bosses", abs(float(lo[2]) - (-H_o / 2.0 - 2.5)) < 0.05, {"bottom_z": round(float(lo[2]), 4), "expected": -H_o / 2.0 - 2.5})

    pcb_mesh = trimesh.load(str(pcb_stl_path), force="mesh")
    rec.check(
        "pcb.stl is watertight with positive volume",
        bool(pcb_mesh.is_watertight) and float(pcb_mesh.volume) > 0.0,
        {"watertight": bool(pcb_mesh.is_watertight), "volume_mm3": round(float(pcb_mesh.volume), 3)},
    )
    rec.check(
        "pcb.stl envelope matches 38 x 38 x 1.6 mm",
        np.allclose(pcb_mesh.bounds[1] - pcb_mesh.bounds[0], [p2["pcb_length_mm"], p2["pcb_width_mm"], p2["pcb_thickness_mm"]], atol=0.05),
        (pcb_mesh.bounds[1] - pcb_mesh.bounds[0]).tolist(),
    )

    # --- Parametric mutation of fin_count / duct_wall_mm in validated manifests ---
    holes = [[float(x), float(y)] for x, y in m2.coupled_interfaces.pcb_mounting_holes_mm]
    variants: Dict[str, Dict[str, float]] = {
        "baseline": dict(p2),
        "fin_count_18": {**p2, "fin_count": 18.0},
        "wall_2p4": {**p2, "duct_wall_mm": 2.4},
        "combined": {**p2, "fin_count": 18.0, "duct_wall_mm": 2.4},
    }
    mutant_summaries: Dict[str, Dict[str, Any]] = {}
    mutant_metrics: Dict[str, Dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix="ov_verify_cad_mut_") as tmp:
        tmp_path = Path(tmp)
        jobs = []
        for name, params in variants.items():
            mutated_manifest = {**m2.model_dump(mode="json"), "run_id": f"verify_{name}", "parameters": params}
            AssemblyManifest.model_validate(mutated_manifest)
            jobs.append({"run_id": name, "params": params, "holes": holes, "out_dir": str(tmp_path / name)})
        mutant_summaries = _run_cad_builder(jobs)
        ctx["cad_probe"] = mutant_summaries
        for name in variants:
            row = mutant_summaries[name]
            rec.check(
                f"CAD mutant '{name}': valid single manifold solid",
                row.get("duct_valid") is True and row.get("duct_solids") == 1,
                {"duct_valid": row.get("duct_valid"), "duct_solids": row.get("duct_solids")},
            )
            vol_step = rec.finite(f"CAD mutant '{name}': positive STEP volume", row.get("duct_volume_mm3"), min_value=1000.0)
            rec.check(
                f"CAD mutant '{name}': STEP and STL files emitted",
                row.get("step_bytes", 0) > 10_000 and row.get("stl_bytes", 0) > 10_000,
                {"step_bytes": row.get("step_bytes"), "stl_bytes": row.get("stl_bytes")},
            )
            mesh = trimesh.load(str(tmp_path / name / "part.stl"), force="mesh")
            rec.check(
                f"CAD mutant '{name}': STL watertight with positive volume",
                bool(mesh.is_watertight) and float(mesh.volume) > 0.0,
                {"watertight": bool(mesh.is_watertight), "volume_mm3": round(float(mesh.volume), 3)},
            )
            rec.check(
                f"CAD mutant '{name}': STL volume matches STEP volume within 1%",
                abs(float(mesh.volume) - vol_step) / vol_step < 0.01,
                {"stl_mm3": round(float(mesh.volume), 3), "step_mm3": round(vol_step, 3)},
            )
            mutant_metrics[name] = {
                "volume_step": vol_step,
                "volume_stl": float(mesh.volume),
                "bounds": mesh.bounds.tolist(),
                "span": (mesh.bounds[1] - mesh.bounds[0]).tolist(),
                "mass_g": vol_step * rv.ALUMINUM_DENSITY_G_MM3,
                "fin_count": variants[name]["fin_count"],
                "duct_wall_mm": variants[name]["duct_wall_mm"],
                "outer_dims_mm": row["outer_dims_mm"],
                "fin_ys_mm": row["fin_ys_mm"],
            }

    base = mutant_metrics["baseline"]
    rec.check(
        "temp baseline reproduces run_002 STEP volume within 0.1%",
        abs(base["volume_step"] - step_volume) / step_volume < 0.001,
        {"temp_mm3": base["volume_step"], "run_002_mm3": step_volume},
    )
    rec.check(
        "temp baseline bounds match run_002 STL bounds within 0.01 mm",
        bool(np.allclose(base["bounds"], part_mesh.bounds, atol=0.01)),
        {"temp": base["bounds"], "run_002": part_mesh.bounds.tolist()},
    )

    # fin_count 14 -> 18: isolated mass/volume response
    fin = mutant_metrics["fin_count_18"]
    expected_fin_delta = (18.0 - 14.0) * (L - 4.0) * fin_t * fin_h
    fin_delta = fin["volume_step"] - base["volume_step"]
    rec.check(
        "fin_count 14->18 adds the analytic fin volume (+3150 mm^3) within 1%",
        abs(fin_delta - expected_fin_delta) <= 0.01 * expected_fin_delta,
        {"delta_mm3": round(fin_delta, 3), "expected_mm3": round(expected_fin_delta, 3)},
    )
    rec.check(
        "fin_count 14->18 increases duct mass by >10%",
        fin["mass_g"] > base["mass_g"] * 1.10 and fin_delta > 2000.0,
        {"mass_g": round(fin["mass_g"], 3), "base_mass_g": round(base["mass_g"], 3)},
    )
    rec.check(
        "fin_count 14->18 preserves outer X/Y/Z envelope",
        bool(np.allclose(fin["span"], base["span"], atol=0.02)),
        {"span_mm": fin["span"], "base_span_mm": base["span"]},
    )
    rec.check(
        "fin_count mutation emits 14 -> 18 fin Y positions in CAD summary",
        len(base["fin_ys_mm"]) == 14 and len(fin["fin_ys_mm"]) == 18,
        {"baseline_fins": len(base["fin_ys_mm"]), "mutated_fins": len(fin["fin_ys_mm"])},
    )
    base_spacing = float(np.mean(np.diff(base["fin_ys_mm"])))
    fin_spacing = float(np.mean(np.diff(fin["fin_ys_mm"])))
    rec.check(
        "fin pitch tightens when fin_count increases (mean spacing decreases)",
        fin_spacing < base_spacing,
        {"base_pitch_mm": round(base_spacing, 4), "mutated_pitch_mm": round(fin_spacing, 4)},
    )

    # duct_wall_mm 1.8 -> 2.4: isolated mass + bounding dimension response
    wall_mut = mutant_metrics["wall_2p4"]
    dt = 2.4 - wall
    expected_wall_delta = L * (2.0 * dt * (W_o + H_o) + 4.0 * dt * dt) - 4.0 * math.pi * (1.7**2) * dt
    wall_delta = wall_mut["volume_step"] - base["volume_step"]
    rec.check(
        "duct_wall_mm 1.8->2.4 adds analytic hollow-wall volume minus mounting holes within 0.5%",
        abs(wall_delta - expected_wall_delta) <= 0.005 * expected_wall_delta,
        {"delta_mm3": round(wall_delta, 3), "expected_mm3": round(expected_wall_delta, 3)},
    )
    rec.check(
        "duct_wall_mm 1.8->2.4 increases duct mass by >10%",
        wall_mut["mass_g"] > base["mass_g"] * 1.10,
        {"mass_g": round(wall_mut["mass_g"], 3), "base_mass_g": round(base["mass_g"], 3)},
    )
    rec.check(
        "duct_wall_mm 1.8->2.4 grows Y and Z bounding spans by 2*dt = 1.2 mm (X unchanged)",
        abs((wall_mut["span"][1] - base["span"][1]) - 2.0 * dt) < 0.02
        and abs((wall_mut["span"][2] - base["span"][2]) - 2.0 * dt) < 0.02
        and abs(wall_mut["span"][0] - base["span"][0]) < 0.02,
        {"delta_span_mm": [round(wall_mut["span"][i] - base["span"][i], 4) for i in range(3)], "expected_yz": 2.0 * dt},
    )
    rec.check(
        "duct_wall_mm 1.8->2.4 shifts top Z +0.6 mm and boss bottom Z -0.6 mm",
        abs((wall_mut["bounds"][1][2] - base["bounds"][1][2]) - dt) < 0.02
        and abs((wall_mut["bounds"][0][2] - base["bounds"][0][2]) + dt) < 0.02,
        {"top_z_delta": round(wall_mut["bounds"][1][2] - base["bounds"][1][2], 4), "bottom_z_delta": round(wall_mut["bounds"][0][2] - base["bounds"][0][2], 4)},
    )
    rec.check(
        "wall mutation outer dims equal [L, W_o+2*dt, H_o+2*dt]",
        np.allclose(wall_mut["outer_dims_mm"], [L, W_o + 2.0 * dt, H_o + 2.0 * dt], atol=1e-3),
        wall_mut["outer_dims_mm"],
    )

    # combined mutation: additive mass + enlarged envelope
    comb = mutant_metrics["combined"]
    comb_delta = comb["volume_step"] - base["volume_step"]
    rec.check(
        "combined fin_count+wall mutation volume delta is additive within 1 mm^3",
        abs(comb_delta - (fin_delta + wall_delta)) < 1.0,
        {"combined_delta_mm3": round(comb_delta, 3), "sum_parts_mm3": round(fin_delta + wall_delta, 3)},
    )
    rec.check(
        "combined mutation increases duct mass by >25%",
        comb["mass_g"] > base["mass_g"] * 1.25,
        {"mass_g": round(comb["mass_g"], 3), "base_mass_g": round(base["mass_g"], 3)},
    )
    rec.check(
        "combined mutation grows Y and Z spans by 1.2 mm each",
        abs((comb["span"][1] - base["span"][1]) - 2.0 * dt) < 0.02 and abs((comb["span"][2] - base["span"][2]) - 2.0 * dt) < 0.02,
        {"delta_span_mm": [round(comb["span"][i] - base["span"][i], 4) for i in range(3)]},
    )

    rec.measure("run_002_step_volume_mm3", round(step_volume, 3))
    rec.measure("run_002_stl_volume_mm3", round(stl_volume, 3))
    rec.measure(
        "parametric_variants",
        {
            name: {
                "fin_count": data["fin_count"],
                "duct_wall_mm": data["duct_wall_mm"],
                "step_volume_mm3": round(data["volume_step"], 3),
                "stl_volume_mm3": round(data["volume_stl"], 3),
                "duct_mass_g": round(data["mass_g"], 3),
                "span_mm": [round(float(v), 4) for v in data["span"]],
                "outer_dims_mm": [round(float(v), 4) for v in data["outer_dims_mm"]],
            }
            for name, data in mutant_metrics.items()
        },
    )


# ---------------------------------------------------------------------------
# Check 2: GPU Geometry & DFA (runout)
# ---------------------------------------------------------------------------


def check_gpu_geometry_dfa(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    gpu = detect_gpu_hardware()
    gpu_present = float(gpu.get("vram_total_gb", 0.0)) > 0.0

    fresh: Dict[str, Dict[str, Any]] = {}
    for rid in RUN_IDS:
        run_dir: Path = runs[rid]["dir"]
        assembly = run_dir / "assembly"
        check_code, check_payload = rv._run_runout(["check", str(assembly), "--min-clearance", "0.05", "--json"])
        wall_code, wall_payload = rv._run_runout(["wall", str(run_dir / "part.stl"), "--min-wall", "1.2", "--samples", "200000", "--json"])
        swept_code, swept_payload = rv._run_runout(["swept", str(assembly), "--part", "pcb", "--dir", "1,0,0", "--travel", "60", "--json"])
        fresh[rid] = {
            "check": {"code": check_code, "payload": check_payload},
            "wall": {"code": wall_code, "payload": wall_payload},
            "swept": {"code": swept_code, "payload": swept_payload},
        }
        rec.measure(
            f"{rid}_fresh_runout",
            {
                "exit_codes": {"check": check_code, "wall": wall_code, "swept": swept_code},
                "device": check_payload.get("device"),
                "static_passed": check_payload.get("passed"),
                "min_clearance_mm": check_payload.get("min_clearance_mm"),
                "max_overlap_mm3": check_payload.get("max_overlap_mm3"),
                "wall_passed": wall_payload.get("passed"),
                "thinnest_measured_mm": wall_payload.get("thinnest_measured_mm"),
                "n_violations": wall_payload.get("n_violations"),
                "disassembly_passed": swept_payload.get("passed"),
                "certified_travel_mm": swept_payload.get("certified_travel_mm"),
            },
        )
    ctx["runout_fresh"] = fresh

    # --- run_001: intentional geometric + wall violations ---
    r1 = fresh["run_001"]
    c1, w1, s1 = r1["check"], r1["wall"], r1["swept"]
    rec.check("run_001 runout check exits 1 (violation detected)", c1["code"] == 1, c1["code"])
    rec.check("run_001 static clearance check fails", c1["payload"].get("passed") is False)
    rec.check("run_001 check enforces 0.05 mm minimum clearance", float(c1["payload"].get("min_clearance_required_mm", -1)) == 0.05, c1["payload"].get("min_clearance_required_mm"))
    min_clr1 = rec.finite("run_001 min clearance finite", c1["payload"].get("min_clearance_mm"))
    rec.check("run_001 min clearance ~0.02 mm and below 0.05 mm gate", 0.015 <= min_clr1 <= 0.025 and min_clr1 < 0.05, min_clr1)
    rec.check("run_001 max overlap / clash volume is 0.0 mm^3 (clearance violation, not interpenetration)", float(c1["payload"].get("max_overlap_mm3", -1)) == 0.0, c1["payload"].get("max_overlap_mm3"))
    pairs1 = c1["payload"].get("pairs") or []
    rec.check(
        "run_001 reports one failing (duct, pcb) pair with zero overlap",
        len(pairs1) == 1
        and pairs1[0].get("part_a") == "duct"
        and pairs1[0].get("part_b") == "pcb"
        and pairs1[0].get("passed") is False
        and abs(float(pairs1[0].get("min_distance_mm", -1)) - min_clr1) < 1e-3
        and float(pairs1[0].get("overlap_mm3", -1)) == 0.0,
        pairs1[0] if pairs1 else None,
    )
    rec.check("run_001 check lists problem diagnostics", bool(c1["payload"].get("problems")) and int(c1["payload"].get("n_pairs_failed", 0)) == 1, c1["payload"].get("problems"))

    rec.check("run_001 runout wall exits 1 (thin wall detected)", w1["code"] == 1, w1["code"])
    rec.check("run_001 wall thickness check fails", w1["payload"].get("passed") is False)
    rec.check("run_001 wall check enforces 1.2 mm minimum wall", float(w1["payload"].get("min_wall_mm", -1)) == 1.2, w1["payload"].get("min_wall_mm"))
    thin1 = rec.finite("run_001 thinnest measured wall finite", w1["payload"].get("thinnest_measured_mm"))
    rec.check("run_001 thinnest wall ~1.0 mm and below 1.2 mm gate", 0.98 <= thin1 <= 1.02 and thin1 < 1.2, thin1)
    rec.check(
        "run_001 wall check reports violations over >20% of sampled area",
        int(w1["payload"].get("n_violations", 0)) > 0 and float(w1["payload"].get("violation_area_frac", 0.0)) > 0.2,
        {"n_violations": w1["payload"].get("n_violations"), "violation_area_frac": w1["payload"].get("violation_area_frac")},
    )
    rec.check(
        "run_001 wall check sampled 200000 inward-normal rays with >190000 valid hits",
        int(w1["payload"].get("n_rays", 0)) == 200000 and int(w1["payload"].get("n_valid_hits", 0)) > 190000,
        {"n_rays": w1["payload"].get("n_rays"), "n_valid_hits": w1["payload"].get("n_valid_hits")},
    )

    rec.check("run_001 disassembly sweep exits 0", s1["code"] == 0, s1["code"])
    rec.check(
        "run_001 PCB withdraws continuously along +X for 60 mm",
        s1["payload"].get("passed") is True
        and s1["payload"].get("status") == "pass"
        and s1["payload"].get("moving") == ["pcb"]
        and s1["payload"].get("placed") == ["duct"]
        and s1["payload"].get("outward") == [1.0, 0.0, 0.0]
        and s1["payload"].get("blocked_by") is None
        and float(s1["payload"].get("certified_travel_mm", 0.0)) >= 59.99,
        {k: s1["payload"].get(k) for k in ("passed", "status", "moving", "placed", "outward", "blocked_by", "certified_travel_mm", "min_gap_mm")},
    )

    # --- run_002: all DFA gates pass, zero clashes ---
    r2 = fresh["run_002"]
    c2, w2, s2 = r2["check"], r2["wall"], r2["swept"]
    rec.check("run_002 runout check exits 0", c2["code"] == 0, c2["code"])
    rec.check("run_002 static clearance check passes", c2["payload"].get("passed") is True)
    rec.check("run_002 check enforces 0.05 mm minimum clearance", float(c2["payload"].get("min_clearance_required_mm", -1)) == 0.05, c2["payload"].get("min_clearance_required_mm"))
    min_clr2 = rec.finite("run_002 min clearance finite", c2["payload"].get("min_clearance_mm"))
    rec.check("run_002 min clearance ~0.12 mm and above 0.05 mm gate", 0.115 <= min_clr2 <= 0.125 and min_clr2 >= 0.05, min_clr2)
    rec.check("run_002 max overlap / clash volume is 0.0 mm^3", float(c2["payload"].get("max_overlap_mm3", -1)) == 0.0, c2["payload"].get("max_overlap_mm3"))
    pairs2 = c2["payload"].get("pairs") or []
    rec.check(
        "run_002 (duct, pcb) pair passes with zero penetration and zero overlap",
        len(pairs2) == 1
        and pairs2[0].get("passed") is True
        and float(pairs2[0].get("max_penetration_mm", -1)) == 0.0
        and float(pairs2[0].get("overlap_mm3", -1)) == 0.0
        and int(c2["payload"].get("n_pairs_failed", -1)) == 0
        and not c2["payload"].get("problems"),
        pairs2[0] if pairs2 else None,
    )
    rec.check(
        "run_002 check reports no single-component violations",
        not c2["payload"].get("single_component_violations"),
        c2["payload"].get("single_component_violations"),
    )

    rec.check("run_002 runout wall exits 0", w2["code"] == 0, w2["code"])
    rec.check("run_002 wall thickness check passes", w2["payload"].get("passed") is True)
    thin2 = rec.finite("run_002 thinnest measured wall finite", w2["payload"].get("thinnest_measured_mm"))
    rec.check("run_002 thinnest wall >= 1.2 mm gate (fin-limited ~1.5 mm)", 1.2 <= thin2 <= 1.55, thin2)
    rec.check(
        "run_002 wall check reports zero violations across 200000 rays",
        int(w2["payload"].get("n_violations", -1)) == 0
        and float(w2["payload"].get("violation_area_frac", -1.0)) == 0.0
        and int(w2["payload"].get("n_rays", 0)) == 200000
        and int(w2["payload"].get("n_valid_hits", 0)) > 190000,
        {k: w2["payload"].get(k) for k in ("n_violations", "violation_area_frac", "n_rays", "n_valid_hits", "median_mm", "slenderness_ratio")},
    )

    rec.check("run_002 disassembly sweep exits 0", s2["code"] == 0, s2["code"])
    rec.check(
        "run_002 PCB withdraws continuously along +X for 60 mm with >=0.05 mm path clearance",
        s2["payload"].get("passed") is True
        and s2["payload"].get("status") == "pass"
        and s2["payload"].get("moving") == ["pcb"]
        and s2["payload"].get("placed") == ["duct"]
        and s2["payload"].get("outward") == [1.0, 0.0, 0.0]
        and s2["payload"].get("blocked_by") is None
        and float(s2["payload"].get("certified_travel_mm", 0.0)) >= 59.99
        and float(s2["payload"].get("min_gap_mm", 0.0)) >= 0.05,
        {k: s2["payload"].get(k) for k in ("passed", "status", "moving", "placed", "outward", "blocked_by", "certified_travel_mm", "min_gap_mm")},
    )

    # --- Coupling to manifest clearance + saved report/metrics consistency ---
    for rid, fresh_row in (("run_001", r1), ("run_002", r2)):
        manifest = runs[rid]["manifest"]
        saved = runs[rid]["runout"]
        metrics = runs[rid]["metrics"]
        expected_clr = float(manifest.parameters["duct_clearance_mm"])
        measured_clr = float(fresh_row["check"]["payload"]["min_clearance_mm"])
        rec.check(
            f"{rid}: runout min clearance equals manifest duct_clearance_mm within 0.002 mm",
            abs(measured_clr - expected_clr) < 0.002,
            {"measured_mm": round(measured_clr, 4), "manifest_mm": expected_clr},
        )
        rec.check(
            f"{rid}: saved runout_report.json exit codes match fresh runout execution",
            saved["exit_codes"] == {"check": fresh_row["check"]["code"], "wall": fresh_row["wall"]["code"], "swept": fresh_row["swept"]["code"]},
            {"saved": saved["exit_codes"], "fresh": {"check": fresh_row["check"]["code"], "wall": fresh_row["wall"]["code"], "swept": fresh_row["swept"]["code"]}},
        )
        rec.check(
            f"{rid}: saved runout summary matches fresh clearance/wall/travel",
            abs(float(saved["summary"]["min_clearance_mm"]) - round(measured_clr, 4)) <= 1e-4
            and abs(float(saved["summary"]["min_wall_mm"]) - round(float(fresh_row["wall"]["payload"]["thinnest_measured_mm"]), 4)) <= 1e-4
            and abs(float(saved["summary"]["certified_travel_mm"]) - float(fresh_row["swept"]["payload"]["certified_travel_mm"])) <= 1e-3,
            saved["summary"],
        )
        rec.check(
            f"{rid}: metrics.json clearance/wall/disassembly match runout summary",
            float(metrics["metrics"]["min_clearance_mm"]) == float(saved["summary"]["min_clearance_mm"])
            and float(metrics["metrics"]["min_wall_mm"]) == float(saved["summary"]["min_wall_mm"])
            and bool(metrics["metrics"]["disassembly_passed"]) == bool(saved["summary"]["disassembly_passed"]),
            {"metrics": {k: metrics["metrics"][k] for k in ("min_clearance_mm", "min_wall_mm", "disassembly_passed")}, "runout": saved["summary"]},
        )
        device = str(fresh_row["check"]["payload"].get("device") or "")
        rec.check(f"{rid}: runout reports its execution device", bool(device), device)
        if gpu_present:
            rec.check(f"{rid}: runout executes on CUDA when a GPU is present", device.startswith("cuda"), device)


# ---------------------------------------------------------------------------
# Check 3: ECAD & Cross-Domain Coupling
# ---------------------------------------------------------------------------


def check_ecad_cross_domain(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    rec.check("skills/ecad-pcb repository is present", (ROOT / "skills" / "ecad-pcb").is_dir())
    rec.check("skills/cad-mechanical repository is present", (ROOT / "skills" / "cad-mechanical").is_dir())
    rec.check("skills/ecad-pcb kicad-happy analyzer script exists", rv.KICAD_HAPPY_ANALYZER.is_file(), str(rv.KICAD_HAPPY_ANALYZER))
    kelvin_path = shutil.which("kelvin")
    rec.measure("kelvin_cli", kelvin_path or "missing - skills/ecad-pcb kicad-happy fallback active")

    # --- Re-run kicad-happy analyzer directly on run_002 PCB ---
    analysis = rv._analyze_pcb_with_kicad_happy(runs["run_002"]["dir"] / "board.kicad_pcb")
    rec.check("skills/ecad-pcb analyzer executes cleanly on run_002 board.kicad_pcb", analysis.get("ok") is True, analysis.get("error"))
    payload = analysis.get("payload") or {}
    fps = payload.get("footprints") or []
    rec.check("kicad-happy analyzer detects 15 footprints on run_002", len(fps) == 15, len(fps))
    mh_holes = sorted(
        [
            [round(float(fp["x"]), 3), round(float(fp["y"]), 3)]
            for fp in fps
            if str(fp.get("reference", "")).upper().startswith("MH")
        ],
        key=lambda p: (p[1], p[0]),
    )
    rec.check("kicad-happy analyzer detects 4 MH mounting holes", len(mh_holes) == 4, mh_holes)
    rec.check(
        "kicad-happy analyzer DFM violation_count == 0",
        int((payload.get("dfm_summary") or {}).get("violation_count", -1)) == 0,
        (payload.get("dfm_summary") or {}).get("violation_count"),
    )
    rec.check(
        "kicad-happy analyzer design_rule_compliance.compliant is true",
        (payload.get("design_rule_compliance") or {}).get("compliant") is True,
        payload.get("design_rule_compliance"),
    )
    rec.check(
        "kicad-happy analyzer statistics footprint_count == 15",
        int((payload.get("statistics") or {}).get("footprint_count", -1)) == 15,
        (payload.get("statistics") or {}).get("footprint_count"),
    )
    rec.measure(
        "kicad_happy_direct_run",
        {
            "schema_version": payload.get("schema_version"),
            "kicad_version": payload.get("kicad_version"),
            "footprint_count": (payload.get("statistics") or {}).get("footprint_count"),
            "mh_holes_mm": mh_holes,
            "dfm_violation_count": (payload.get("dfm_summary") or {}).get("violation_count"),
            "routing_complete": (payload.get("connectivity") or {}).get("routing_complete"),
            "routed_nets": (payload.get("connectivity") or {}).get("routed_nets"),
        },
    )

    heat_by_run: Dict[str, float] = {}
    coupling_measure: Dict[str, Any] = {}
    for rid in RUN_IDS:
        run_dir: Path = runs[rid]["dir"]
        manifest: AssemblyManifest = runs[rid]["manifest"]
        audit = runs[rid]["audit"]
        params = manifest.parameters

        # --- board.svg vector render ---
        svg_path = run_dir / "board.svg"
        rec.check(f"{rid}: board.svg exists (>5 KB)", svg_path.is_file() and svg_path.stat().st_size > 5000, svg_path.stat().st_size if svg_path.is_file() else None)
        svg_text = svg_path.read_text(encoding="utf-8")
        svg_root = ET.fromstring(svg_text)
        rec.check(
            f"{rid}: board.svg parses as valid SVG XML with viewBox",
            svg_root.tag.split("}")[-1] == "svg" and "viewBox" in svg_root.attrib,
            {"root": svg_root.tag, "viewBox": svg_root.attrib.get("viewBox")},
        )
        tag_counts = Counter(el.tag.split("}")[-1] for el in svg_root.iter())
        vector_elements = sum(tag_counts.get(t, 0) for t in ("line", "polyline", "polygon", "path", "rect", "circle", "text"))
        rec.check(f"{rid}: board.svg contains rich vector primitives (>=100)", vector_elements >= 100, {"vector_elements": vector_elements, "rect": tag_counts.get("rect", 0), "text": tag_counts.get("text", 0), "circle": tag_counts.get("circle", 0)})
        rec.check(f"{rid}: board.svg contains no NaN tokens", "NaN" not in svg_text)

        # --- Native KiCad PCB file ---
        pcb_path = run_dir / "board.kicad_pcb"
        rec.check(f"{rid}: board.kicad_pcb exists", pcb_path.is_file() and pcb_path.stat().st_size > 5_000, pcb_path.stat().st_size if pcb_path.is_file() else None)
        pcb_text = pcb_path.read_text(encoding="utf-8")
        rec.check(f"{rid}: board.kicad_pcb has (kicad_pcb header", pcb_text.lstrip().startswith("(kicad_pcb"))
        footprint_count = pcb_text.count("(footprint ")
        rec.check(f"{rid}: board.kicad_pcb declares 15 footprints", footprint_count == 15, footprint_count)

        # --- DRC / ERC audit ---
        rec.check(f"{rid}: audit.json exists and parses", isinstance(audit, dict) and bool(audit))
        rec.check(f"{rid}: DRC error count == 0", int(audit.get("drc_errors", -1)) == 0, audit.get("drc_errors"))
        rec.check(f"{rid}: ERC error count == 0", int(audit.get("erc_errors", -1)) == 0, audit.get("erc_errors"))
        rec.check(f"{rid}: DRC violations list is empty", audit.get("violations") == [], audit.get("violations"))
        rec.check(
            f"{rid}: all native DRC checks pass",
            bool(audit.get("checks")) and all(bool(c.get("passed")) for c in audit["checks"]),
            {c.get("name"): c.get("passed") for c in audit.get("checks", [])},
        )
        rec.check(
            f"{rid}: all IPC-2221 ampacity checks pass",
            bool(audit.get("ampacity_ipc2221")) and all(bool(row.get("passed")) for row in audit["ampacity_ipc2221"]),
            {"nets_checked": len(audit.get("ampacity_ipc2221", []))},
        )
        rec.check(
            f"{rid}: audit kelvin_cli_available matches PATH probe",
            bool(audit.get("kelvin_cli_available")) == (kelvin_path is not None),
            {"audit": audit.get("kelvin_cli_available"), "path": kelvin_path},
        )
        if kelvin_path is None:
            rec.check(
                f"{rid}: skills/ecad-pcb fallback engine active when kelvin CLI is absent",
                "kicad-happy" in str(audit.get("ecad_engine", "")) and (audit.get("kicad_happy") or {}).get("fallback_used") is True,
                audit.get("ecad_engine"),
            )
        if rid == "run_002":
            kh = audit.get("kicad_happy") or {}
            rec.check("run_002: kicad-happy analyzer available in audit", kh.get("available") is True)
            rec.check("run_002: kicad-happy DFM violation_count == 0", int((kh.get("dfm_summary") or {}).get("violation_count", -1)) == 0)
            rec.check("run_002: kicad-happy design rule compliance true", (kh.get("design_rule_compliance") or {}).get("compliant") is True)
            rec.check("run_002: kicad-happy statistics footprint_count == 15", int((kh.get("statistics") or {}).get("footprint_count", -1)) == 15)

        # --- Coupling: ECAD -> manifest -> CAD / thermal ---
        audit_holes = sorted([[round(float(x), 3), round(float(y), 3)] for x, y in audit.get("mounting_holes_mm", [])], key=lambda p: (p[1], p[0]))
        manifest_holes = sorted(
            [[round(float(x), 3), round(float(y), 3)] for x, y in manifest.coupled_interfaces.pcb_mounting_holes_mm],
            key=lambda p: (p[1], p[0]),
        )
        rec.check(f"{rid}: manifest pcb_mounting_holes_mm equals audit mounting_holes_mm", manifest_holes == audit_holes, {"manifest": manifest_holes, "audit": audit_holes})
        rec.check(f"{rid}: 4 mounting holes propagate from kicad-happy analyzer into manifest", len(manifest_holes) == 4 and manifest_holes == mh_holes, {"manifest": manifest_holes, "analyzer": mh_holes})

        thermal = audit.get("ecad_thermal") or {}
        heat = float(manifest.coupled_interfaces.ecad_to_thermal_heat_load_w)
        heat_by_run[rid] = heat
        rec.check(f"{rid}: manifest ecad_to_thermal_heat_load_w equals audit ecad_thermal.heat_load_w", abs(heat - float(thermal.get("heat_load_w", -1))) <= 1e-9, {"manifest": heat, "audit": thermal.get("heat_load_w")})
        rec.check(f"{rid}: manifest parameters.heat_load_w equals coupled heat load", abs(float(params.get("heat_load_w", -1)) - heat) <= 1e-9, {"params": params.get("heat_load_w"), "coupled": heat})
        components_sum = float(thermal.get("trace_joule_loss_w", 0.0)) + float(thermal.get("mosfet_cond_loss_w", 0.0)) + float(thermal.get("switching_loss_w", 0.0))
        rec.check(f"{rid}: heat load equals sum of ECAD loss components within 0.002 W", abs(components_sum - heat) <= 0.002, {"components_sum": round(components_sum, 4), "heat_load_w": heat})
        rec.check(f"{rid}: ECAD heat load is positive and finite", math.isfinite(heat) and heat > 0.0, heat)

        current = float(params["coil_current_a"])
        trace_w = float(params["trace_width_mm"])
        turns = float(params["stator_coil_turns"])
        expected_cond = current * current * 0.45 * (0.50 / trace_w)
        expected_sw = 1.586 * current * (turns / 48.0)
        rec.check(
            f"{rid}: MOSFET conduction loss matches I^2 * R_ds(trace_width) within 0.002 W",
            abs(float(thermal.get("mosfet_cond_loss_w", 0.0)) - expected_cond) <= 0.002,
            {"audit": thermal.get("mosfet_cond_loss_w"), "analytic": round(expected_cond, 4)},
        )
        rec.check(
            f"{rid}: switching loss matches 1.586 * I * (turns/48) within 0.002 W",
            abs(float(thermal.get("switching_loss_w", 0.0)) - expected_sw) <= 0.002,
            {"audit": thermal.get("switching_loss_w"), "analytic": round(expected_sw, 4)},
        )
        rec.check(
            f"{rid}: trace resistance and copper Joule loss are positive",
            float(thermal.get("trace_resistance_ohm", 0.0)) > 0.0 and float(thermal.get("trace_joule_loss_w", 0.0)) > 0.0,
            {"R_ohm": thermal.get("trace_resistance_ohm"), "P_trace_w": thermal.get("trace_joule_loss_w")},
        )
        coupling_measure[rid] = {
            "heat_load_w": heat,
            "trace_joule_loss_w": thermal.get("trace_joule_loss_w"),
            "mosfet_cond_loss_w": thermal.get("mosfet_cond_loss_w"),
            "switching_loss_w": thermal.get("switching_loss_w"),
            "mounting_holes_mm": manifest_holes,
            "drc_errors": audit.get("drc_errors"),
        }

    # ECAD physical responsiveness between runs
    t1 = runs["run_001"]["audit"]["ecad_thermal"]
    t2 = runs["run_002"]["audit"]["ecad_thermal"]
    rec.check(
        "ECAD heat load responds: run_001 (0.35 mm trace, 5.6 A) > run_002 (0.50 mm trace, 4.2 A) by >10 W",
        heat_by_run["run_001"] > heat_by_run["run_002"] + 10.0,
        {"run_001_w": heat_by_run["run_001"], "run_002_w": heat_by_run["run_002"]},
    )
    rec.check(
        "trace Joule loss decreases with wider traces (run_002 < run_001)",
        float(t2["trace_joule_loss_w"]) < float(t1["trace_joule_loss_w"]),
        {"run_001_w": t1["trace_joule_loss_w"], "run_002_w": t2["trace_joule_loss_w"]},
    )

    # --- Mounting holes + heat load propagation into CAD geometry ---
    manifest2: AssemblyManifest = runs["run_002"]["manifest"]
    p2 = {k: float(v) for k, v in manifest2.parameters.items()}
    H_o = p2["inner_channel_height_mm"] + 2.0 * p2["duct_wall_mm"]
    part_mesh = trimesh.load(str(runs["run_002"]["dir"] / "part.stl"), force="mesh")
    pcb_mesh = trimesh.load(str(runs["run_002"]["dir"] / "pcb.stl"), force="mesh")
    part_v = np.asarray(part_mesh.vertices)
    pcb_v = np.asarray(pcb_mesh.vertices)
    hole_geometry: List[Dict[str, Any]] = []
    for hx, hy in manifest2.coupled_interfaces.pcb_mounting_holes_mm:
        hx_f, hy_f = float(hx), float(hy)
        r_part = np.hypot(part_v[:, 0] - hx_f, part_v[:, 1] - hy_f)
        boss_mask = (r_part < 3.4) & (part_v[:, 2] < -H_o / 2.0 + 0.2)
        rec.check(f"run_002: CAD mounting boss exists at ECAD hole ({hx_f}, {hy_f})", int(boss_mask.sum()) > 50, int(boss_mask.sum()))
        r_boss = r_part[boss_mask]
        z_boss = part_v[boss_mask, 2]
        rec.check(f"run_002: boss hole radius 1.7 mm at ({hx_f}, {hy_f})", abs(float(r_boss.min()) - 1.7) < 0.03, round(float(r_boss.min()), 4))
        rec.check(f"run_002: boss outer radius 3.2 mm at ({hx_f}, {hy_f})", abs(float(r_boss.max()) - 3.2) < 0.03, round(float(r_boss.max()), 4))
        rec.check(f"run_002: boss reaches z = -H_o/2 - 2.5 at ({hx_f}, {hy_f})", abs(float(z_boss.min()) - (-H_o / 2.0 - 2.5)) < 0.03, round(float(z_boss.min()), 4))
        r_pcb = np.hypot(pcb_v[:, 0] - hx_f, pcb_v[:, 1] - hy_f)
        rec.check(f"run_002: PCB hole radius 1.6 mm at ({hx_f}, {hy_f})", abs(float(r_pcb.min()) - 1.6) < 0.03, round(float(r_pcb.min()), 4))
        hole_geometry.append(
            {
                "x": hx_f,
                "y": hy_f,
                "boss_hole_radius_mm": round(float(r_boss.min()), 4),
                "boss_outer_radius_mm": round(float(r_boss.max()), 4),
                "boss_z_min_mm": round(float(z_boss.min()), 4),
                "pcb_hole_radius_mm": round(float(r_pcb.min()), 4),
            }
        )
    expected_pcb_volume = (p2["pcb_length_mm"] * p2["pcb_width_mm"] - 4.0 * math.pi * (1.6**2)) * p2["pcb_thickness_mm"]
    rec.check(
        "run_002: PCB STL volume matches 38x38x1.6 plate minus four M3 holes within 0.5%",
        abs(float(pcb_mesh.volume) - expected_pcb_volume) / expected_pcb_volume < 0.005,
        {"stl_mm3": round(float(pcb_mesh.volume), 3), "analytic_mm3": round(expected_pcb_volume, 3)},
    )

    # --- Hole mutation probe: shifting pcb_mounting_holes_mm moves CAD standoffs ---
    holes_base = [[float(x), float(y)] for x, y in manifest2.coupled_interfaces.pcb_mounting_holes_mm]
    shifted = [list(h) for h in holes_base]
    shifted[0] = [shifted[0][0] + 5.0, shifted[0][1]]
    old_center, new_center = holes_base[0], shifted[0]
    with tempfile.TemporaryDirectory(prefix="ov_verify_hole_mut_") as tmp:
        out_dir = Path(tmp) / "hole_mutation"
        row = _run_cad_builder(
            [
                {
                    "run_id": "hole_mutation",
                    "params": {k: float(v) for k, v in p2.items()},
                    "holes": shifted,
                    "out_dir": str(out_dir),
                }
            ]
        )["hole_mutation"]
        rec.check("hole-mutated CAD builds a valid single manifold solid", row.get("duct_valid") is True and row.get("duct_solids") == 1, {"valid": row.get("duct_valid"), "solids": row.get("duct_solids")})
        mutated_mesh = trimesh.load(str(out_dir / "part.stl"), force="mesh")
        mv = np.asarray(mutated_mesh.vertices)
        r_new = np.hypot(mv[:, 0] - new_center[0], mv[:, 1] - new_center[1])
        new_mask = (r_new < 3.4) & (mv[:, 2] < -H_o / 2.0 + 0.2)
        rec.check(
            "hole mutation: boss follows shifted ECAD hole (+5 mm X) with r=1.7/3.2 mm",
            int(new_mask.sum()) > 50 and abs(float(r_new[new_mask].min()) - 1.7) < 0.03 and abs(float(r_new[new_mask].max()) - 3.2) < 0.03,
            {"n_vertices": int(new_mask.sum()), "r_min": round(float(r_new[new_mask].min()), 4) if new_mask.any() else None, "r_max": round(float(r_new[new_mask].max()), 4) if new_mask.any() else None},
        )
        r_old = np.hypot(mv[:, 0] - old_center[0], mv[:, 1] - old_center[1])
        old_ring_mask = (np.abs(r_old - 1.7) < 0.03) & (np.abs(mv[:, 2] - (-H_o / 2.0 - 2.5)) < 0.05)
        rec.check(
            "hole mutation: original boss/hole ring is no longer present at the old ECAD coordinate",
            int(old_ring_mask.sum()) == 0,
            int(old_ring_mask.sum()),
        )
        mutated_pcb = trimesh.load(str(out_dir / "pcb.stl"), force="mesh")
        mpv = np.asarray(mutated_pcb.vertices)
        r_pcb_new = np.hypot(mpv[:, 0] - new_center[0], mpv[:, 1] - new_center[1])
        rec.check(
            "hole mutation: PCB hole follows shifted coordinate (radius 1.6 mm)",
            abs(float(r_pcb_new.min()) - 1.6) < 0.03,
            round(float(r_pcb_new.min()), 4),
        )

    rec.measure("ecad_coupling", coupling_measure)
    rec.measure("cad_hole_geometry", hole_geometry)
    rec.measure("hole_mutation_probe", {"original_center_mm": old_center, "shifted_center_mm": new_center})


# ---------------------------------------------------------------------------
# Check 4: Thermal & Structural FEA (Warp + field_exporter)
# ---------------------------------------------------------------------------


def check_thermal_structural_fea(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    m1: AssemblyManifest = runs["run_001"]["manifest"]
    m2: AssemblyManifest = runs["run_002"]["manifest"]
    met1 = runs["run_001"]["metrics"]["metrics"]
    met2 = runs["run_002"]["metrics"]["metrics"]
    aud1 = runs["run_001"]["audit"]
    aud2 = runs["run_002"]["audit"]
    st1 = aud1["warp_physics"]["structural"]
    st2 = aud2["warp_physics"]["structural"]

    # --- Constraint thresholds ---
    tj2 = rec.finite("run_002 peak MOSFET junction temperature finite (C)", met2.get("max_junction_temp_c"))
    rec.check("run_002 max_junction_temp_c < 55 C", tj2 < 55.0, tj2)
    sf2 = rec.finite("run_002 von Mises safety factor finite", met2.get("von_mises_sf"))
    rec.check("run_002 von_mises_sf >= 2.5", sf2 >= 2.5, sf2)
    tj1 = rec.finite("run_001 peak MOSFET junction temperature finite (C)", met1.get("max_junction_temp_c"))
    rec.check("run_001 intentionally fails thermal gate (Tj > 55 C)", tj1 > 55.0, tj1)
    sf1 = rec.finite("run_001 von Mises safety factor finite", met1.get("von_mises_sf"))
    rec.check("run_001 safety factor is positive", sf1 > 0.0, sf1)
    rec.check("run_002 runs >30 C cooler than run_001", tj2 < tj1 - 30.0, {"run_001_c": tj1, "run_002_c": tj2})
    rec.check("run_002 safety factor improves over run_001 by >50", sf2 > sf1 + 50.0, {"run_001": sf1, "run_002": sf2})
    rec.check(
        "run_002 fundamental frequency >= 220 Hz and improves over run_001",
        float(met2.get("first_natural_freq_hz", 0.0)) >= 220.0 and float(met2.get("first_natural_freq_hz", 0.0)) > float(met1.get("first_natural_freq_hz", 0.0)),
        {"run_001_hz": met1.get("first_natural_freq_hz"), "run_002_hz": met2.get("first_natural_freq_hz")},
    )
    rec.check("run_002 total mass is within (0, 120] g", 0.0 < float(met2.get("total_mass_g", 0.0)) <= 120.0, met2.get("total_mass_g"))

    # --- Audit consistency + closed-form physics cross-checks ---
    plan = plan_h_refinement()
    cells = [int(c) for c in plan["cells_per_fin"]]
    gpu = detect_gpu_hardware()
    gpu_present = float(gpu.get("vram_total_gb", 0.0)) > 0.0
    duct_vol2 = pcb_vol2 = None
    for rid, manifest, met, aud, st in (
        ("run_001", m1, met1, aud1, st1),
        ("run_002", m2, met2, aud2, st2),
    ):
        params = {k: float(v) for k, v in manifest.parameters.items()}
        wp = aud["warp_physics"]
        rec.check(f"{rid}: audit structural SF matches metrics.json", abs(float(st["von_mises_sf"]) - float(met["von_mises_sf"])) < 0.02, {"audit": st["von_mises_sf"], "metrics": met["von_mises_sf"]})
        rec.check(f"{rid}: audit structural frequency matches metrics.json", abs(float(st["first_natural_freq_hz"]) - float(met["first_natural_freq_hz"])) < 0.2, {"audit": st["first_natural_freq_hz"], "metrics": met["first_natural_freq_hz"]})
        rec.check(f"{rid}: audit structural total mass matches metrics.json", abs(float(st["total_mass_g"]) - float(met["total_mass_g"])) < 0.02, {"audit": st["total_mass_g"], "metrics": met["total_mass_g"]})

        grids = wp["thermal_grids"]
        rec.check(f"{rid}: audit contains 3 thermal h-refinement grids (coarse/medium/fine)", [g["level"] for g in grids] == ["coarse", "medium", "fine"], [g["level"] for g in grids])
        rec.check(f"{rid}: thermal grids use VRAM-planned cells_per_fin", [int(g["n_cells"]) for g in grids] == cells, {"grid_cells": [g["n_cells"] for g in grids], "planned": cells})
        rec.check(f"{rid}: fine thermal grid T_j matches metrics max_junction_temp_c", abs(float(grids[-1]["T_j"]) - float(met["max_junction_temp_c"])) <= 0.01, {"fine_T_j": grids[-1]["T_j"], "metrics": met["max_junction_temp_c"]})
        rec.check(f"{rid}: grid DOF counts increase with refinement", int(grids[0]["dof_count"]) < int(grids[1]["dof_count"]) < int(grids[2]["dof_count"]), [g["dof_count"] for g in grids])

        # Structural section/bending physics from first principles.
        F = float(manifest.coupled_interfaces.emag_to_structural_force_n)
        pressure = float(manifest.coupled_interfaces.cfd_to_shell_pressure_pa)
        L = params["duct_length_mm"]
        t = params["duct_wall_mm"]
        H_i = params["inner_channel_height_mm"]
        W_i = params["pcb_width_mm"] + 2.0 * params["duct_clearance_mm"]
        H_o = H_i + 2.0 * t
        inertia = float(st["inertia_mm4"])
        z_eff = (H_o / 2.0) * (1.0 - 1.0 / 128.0)  # section_kernel nz=128 cell centres
        expected_sigma_b = 1.35 * F * L / inertia * z_eff
        expected_sigma_hoop = pressure * 1e-6 * W_i / (2.0 * t)
        expected_vm = math.sqrt(expected_sigma_b**2 + expected_sigma_hoop**2 + expected_sigma_b * expected_sigma_hoop)
        rec.check(
            f"{rid}: sigma_bending_max matches kt*F*L/I*z_eff within 0.5%",
            abs(float(st["sigma_bending_max_mpa"]) - expected_sigma_b) / expected_sigma_b < 0.005,
            {"audit": st["sigma_bending_max_mpa"], "analytic": round(expected_sigma_b, 5)},
        )
        rec.check(
            f"{rid}: sigma_hoop matches p*W_i/(2t) within 1%",
            abs(float(st["sigma_hoop_mpa"]) - expected_sigma_hoop) / max(expected_sigma_hoop, 1e-12) < 0.01,
            {"audit": st["sigma_hoop_mpa"], "analytic": round(expected_sigma_hoop, 6)},
        )
        rec.check(
            f"{rid}: von Mises stress matches compression-side formula within 0.5%",
            abs(float(st["von_mises_mpa"]) - expected_vm) / expected_vm < 0.005,
            {"audit": st["von_mises_mpa"], "analytic": round(expected_vm, 5)},
        )
        rec.check(
            f"{rid}: safety factor equals 276 MPa / von Mises within 0.02",
            abs(float(st["von_mises_sf"]) - 276.0 / float(st["von_mises_mpa"])) < 0.02,
            {"audit": st["von_mises_sf"], "yield_over_vm": round(276.0 / float(st["von_mises_mpa"]), 2)},
        )

        # Mass from CAD volumes + material densities.
        cad_row = (ctx.get("cad_probe") or {}).get("baseline") if rid == "run_002" else None
        if cad_row:
            duct_vol = float(cad_row["duct_volume_mm3"])
            pcb_vol = float(cad_row["pcb_volume_mm3"])
        else:
            duct_vol = float(trimesh.load(str(runs[rid]["dir"] / "part.stl"), force="mesh").volume)
            pcb_vol = float(trimesh.load(str(runs[rid]["dir"] / "pcb.stl"), force="mesh").volume)
        if rid == "run_002":
            duct_vol2, pcb_vol2 = duct_vol, pcb_vol
        expected_duct_mass = duct_vol * 1e-9 * 2700.0 * 1000.0
        expected_pcb_mass = pcb_vol * 1e-9 * 1850.0 * 1000.0 + 6.5
        rec.check(f"{rid}: duct mass matches Al 6061 volume within 0.06 g", abs(float(st["duct_mass_g"]) - expected_duct_mass) < 0.06, {"audit": st["duct_mass_g"], "analytic": round(expected_duct_mass, 3)})
        rec.check(f"{rid}: PCB mass matches FR4 volume + 6.5 g components within 0.06 g", abs(float(st["pcb_mass_g"]) - expected_pcb_mass) < 0.06, {"audit": st["pcb_mass_g"], "analytic": round(expected_pcb_mass, 3)})
        rec.check(f"{rid}: total mass equals duct + PCB mass", abs(float(st["total_mass_g"]) - (float(st["duct_mass_g"]) + float(st["pcb_mass_g"]))) < 0.02, {"total": st["total_mass_g"], "sum": round(float(st["duct_mass_g"]) + float(st["pcb_mass_g"]), 2)})

        mass_per_length = (float(st["total_mass_g"]) * 1e-3) / (L * 1e-3)
        expected_f1 = (4.73004074**2 / (2.0 * math.pi * (L * 1e-3) ** 2)) * math.sqrt(69.0e9 * (inertia * 1e-12) / mass_per_length)
        rec.check(
            f"{rid}: first natural frequency matches clamped-clamped beam formula within 0.2%",
            abs(float(st["first_natural_freq_hz"]) - expected_f1) / expected_f1 < 0.002,
            {"audit": st["first_natural_freq_hz"], "analytic": round(expected_f1, 1)},
        )
        device = str(st.get("device") or "")
        rec.check(f"{rid}: Warp reports its execution device", bool(device), device)
        if gpu_present:
            rec.check(f"{rid}: Warp executes on CUDA when a GPU is present", device.startswith("cuda"), device)

    # --- Warp sensitivity probes: heat load, fin count, force, wall thickness ---
    assert duct_vol2 is not None and pcb_vol2 is not None
    base_job = {
        "run_id": "probe_base",
        "params": {k: float(v) for k, v in m2.parameters.items()},
        "coupled": m2.coupled_interfaces.model_dump(),
        "cad": {"duct_volume_mm3": duct_vol2, "pcb_volume_mm3": pcb_vol2},
    }
    probe_jobs = [base_job]
    j_heat = copy.deepcopy(base_job)
    j_heat["run_id"] = "probe_heat_1p5x"
    j_heat["params"]["heat_load_w"] *= 1.5
    j_heat["coupled"]["ecad_to_thermal_heat_load_w"] = j_heat["params"]["heat_load_w"]
    probe_jobs.append(j_heat)
    j_fin10 = copy.deepcopy(base_job)
    j_fin10["run_id"] = "probe_fin_10"
    j_fin10["params"]["fin_count"] = 10.0
    probe_jobs.append(j_fin10)
    j_fin20 = copy.deepcopy(base_job)
    j_fin20["run_id"] = "probe_fin_20"
    j_fin20["params"]["fin_count"] = 20.0
    probe_jobs.append(j_fin20)
    j_force = copy.deepcopy(base_job)
    j_force["run_id"] = "probe_force_2x"
    j_force["coupled"]["emag_to_structural_force_n"] *= 2.0
    probe_jobs.append(j_force)
    j_wall = copy.deepcopy(base_job)
    j_wall["run_id"] = "probe_wall_2p4"
    j_wall["params"]["duct_wall_mm"] = 2.4
    probe_jobs.append(j_wall)
    probe = rv.run_warp_physics_worker(probe_jobs, cells)

    def _tj(result: Dict[str, Any]) -> float:
        return float(result["thermal_grids"][-1]["T_j"])

    base = probe["probe_base"]
    rec.check("Warp probe base reproduces run_002 T_j within 0.02 C", abs(_tj(base) - tj2) < 0.02, {"probe": _tj(base), "run_002": tj2})
    rec.check("Warp probe base reproduces run_002 SF within 0.05", abs(float(base["structural"]["von_mises_sf"]) - sf2) < 0.05, {"probe": base["structural"]["von_mises_sf"], "run_002": sf2})
    rec.check("Warp probe base reproduces run_002 von Mises within 0.005 MPa", abs(float(base["structural"]["von_mises_mpa"]) - float(st2["von_mises_mpa"])) < 0.005, {"probe": base["structural"]["von_mises_mpa"], "run_002": st2["von_mises_mpa"]})

    ambient = float(m2.parameters["ambient_temp_c"])
    heat = probe["probe_heat_1p5x"]
    heat_ratio = (_tj(heat) - ambient) / (_tj(base) - ambient)
    rec.check("1.5x ECAD heat load raises peak junction temperature by >5 C", _tj(heat) > _tj(base) + 5.0, {"base_c": _tj(base), "heat_1p5x_c": _tj(heat)})
    rec.check("1.5x heat load scales (T_j - T_ambient) by 1.5 (linear thermal network)", abs(heat_ratio - 1.5) < 0.02, round(heat_ratio, 4))
    rec.check("heat load change does not alter structural safety factor", abs(float(heat["structural"]["von_mises_sf"]) - float(base["structural"]["von_mises_sf"])) < 1e-6)

    fin10 = probe["probe_fin_10"]
    fin20 = probe["probe_fin_20"]
    rec.check("fewer fins (14->10) raise T_j by >2 C", _tj(fin10) > _tj(base) + 2.0, {"fin10_c": _tj(fin10), "base_c": _tj(base)})
    rec.check("more fins (14->20) lower T_j by >2 C", _tj(fin20) < _tj(base) - 2.0, {"fin20_c": _tj(fin20), "base_c": _tj(base)})
    rec.check("fin-count thermal response is monotonic (fin10 > base > fin20)", _tj(fin10) > _tj(base) > _tj(fin20), [_tj(fin10), _tj(base), _tj(fin20)])

    force2 = probe["probe_force_2x"]
    vm_base = float(base["structural"]["von_mises_mpa"])
    vm_force2 = float(force2["structural"]["von_mises_mpa"])
    sf_base = float(base["structural"]["von_mises_sf"])
    sf_force2 = float(force2["structural"]["von_mises_sf"])
    rec.check("2x Lorentz force doubles von Mises stress within 5%", abs(vm_force2 / vm_base - 2.0) < 0.05 and vm_force2 > vm_base * 1.8, {"base_mpa": vm_base, "force_2x_mpa": vm_force2, "ratio": round(vm_force2 / vm_base, 4)})
    rec.check("2x Lorentz force halves safety factor within 5%", abs(sf_base / sf_force2 - 2.0) < 0.05 and sf_force2 < sf_base * 0.6, {"base_sf": sf_base, "force_2x_sf": sf_force2, "ratio": round(sf_base / sf_force2, 4)})

    wall24 = probe["probe_wall_2p4"]
    rec.check("wall 1.8->2.4 mm increases section area >20%", float(wall24["structural"]["area_mm2"]) > float(base["structural"]["area_mm2"]) * 1.2, {"base_mm2": base["structural"]["area_mm2"], "wall24_mm2": wall24["structural"]["area_mm2"]})
    rec.check("wall 1.8->2.4 mm increases second moment of area >30%", float(wall24["structural"]["inertia_mm4"]) > float(base["structural"]["inertia_mm4"]) * 1.3, {"base_mm4": base["structural"]["inertia_mm4"], "wall24_mm4": wall24["structural"]["inertia_mm4"]})
    rec.check("wall 1.8->2.4 mm raises safety factor >20%", float(wall24["structural"]["von_mises_sf"]) > sf_base * 1.2, {"base_sf": sf_base, "wall24_sf": wall24["structural"]["von_mises_sf"]})
    rec.check("wall 1.8->2.4 mm raises fundamental frequency", float(wall24["structural"]["first_natural_freq_hz"]) > float(base["structural"]["first_natural_freq_hz"]), {"base_hz": base["structural"]["first_natural_freq_hz"], "wall24_hz": wall24["structural"]["first_natural_freq_hz"]})

    rec.measure(
        "warp_sensitivity_probe",
        {
            rid: {
                "T_j_c": round(_tj(res), 4),
                "T_base_c": round(float(res["thermal_grids"][-1]["T_base"]), 4),
                "von_mises_mpa": res["structural"]["von_mises_mpa"],
                "von_mises_sf": res["structural"]["von_mises_sf"],
                "area_mm2": res["structural"]["area_mm2"],
                "inertia_mm4": res["structural"]["inertia_mm4"],
                "first_natural_freq_hz": res["structural"]["first_natural_freq_hz"],
                "device": res["structural"].get("device"),
            }
            for rid, res in probe.items()
        },
    )

    # --- Vertex-colored GLB scalar field verification ---
    turbo = matplotlib.colormaps["turbo"]
    lut = (turbo(np.linspace(0.0, 1.0, 256))[:, :3] * 255.0).astype(np.float64)

    def _colormap_t(rgb: np.ndarray) -> np.ndarray:
        diffs = ((rgb[:, None, :].astype(np.float64) - lut[None, :, :]) ** 2).sum(axis=2)
        return np.argmin(diffs, axis=1) / 255.0

    glb_measure: Dict[str, Any] = {}
    for rid in RUN_IDS:
        glb_path: Path = runs[rid]["dir"] / "model_colored.glb"
        raw = glb_path.read_bytes()
        magic, version, declared_length = struct.unpack("<4sII", raw[:12])
        rec.check(
            f"{rid}: model_colored.glb has valid glTF 2.0 binary header",
            magic == b"glTF" and version == 2 and declared_length == len(raw),
            {"magic": magic.decode("ascii", errors="replace"), "version": version, "bytes": len(raw)},
        )
        scene = trimesh.load(str(glb_path))
        geoms = list(scene.geometry.values()) if hasattr(scene, "geometry") else [scene]
        rec.check(f"{rid}: model_colored.glb loads in trimesh as geometry", len(geoms) >= 1 and isinstance(geoms[0], trimesh.Trimesh), len(geoms))
        glb_mesh = geoms[0]
        rec.check(
            f"{rid}: GLB mesh has subdivided vertices/faces",
            len(glb_mesh.vertices) > 1000 and len(glb_mesh.faces) > 2000,
            {"vertices": len(glb_mesh.vertices), "faces": len(glb_mesh.faces)},
        )
        rec.check(f"{rid}: GLB vertices are finite", bool(np.isfinite(glb_mesh.vertices).all()))
        vc = np.asarray(glb_mesh.visual.vertex_colors)
        rec.check(
            f"{rid}: GLB carries per-vertex RGBA colors",
            vc.shape == (len(glb_mesh.vertices), 4) and vc.dtype == np.uint8,
            {"shape": list(vc.shape), "dtype": str(vc.dtype)},
        )
        rec.check(f"{rid}: GLB colors are fully opaque", bool(np.all(vc[:, 3] == 255)))
        unique_colors = np.unique(vc, axis=0)
        rec.check(
            f"{rid}: GLB vertex colors are non-uniform (>=3 distinct colors)",
            len(unique_colors) >= 3,
            int(len(unique_colors)),
        )
        rec.check(
            f"{rid}: GLB color channels vary (max std > 5)",
            float(vc[:, :3].std(axis=0).max()) > 5.0,
            [round(float(v), 2) for v in vc[:, :3].std(axis=0)],
        )
        stl_mesh = trimesh.load(str(runs[rid]["dir"] / "part.stl"), force="mesh")
        rec.check(
            f"{rid}: GLB bounds match part.stl within 0.02 mm",
            bool(np.allclose(glb_mesh.bounds, stl_mesh.bounds, atol=0.02)),
            {"glb": glb_mesh.bounds.tolist(), "stl": stl_mesh.bounds.tolist()},
        )
        glb_measure[rid] = {
            "bytes": len(raw),
            "vertices": len(glb_mesh.vertices),
            "faces": len(glb_mesh.faces),
            "unique_colors": int(len(unique_colors)),
            "bounds_mm": glb_mesh.bounds.tolist(),
        }

        if rid == "run_002":
            p = {k: float(v) for k, v in m2.parameters.items()}
            top_z = (p["inner_channel_height_mm"] + 2.0 * p["duct_wall_mm"]) / 2.0
            verts = np.asarray(glb_mesh.vertices)
            t_val = _colormap_t(vc[:, :3])
            wall_mask = verts[:, 2] <= top_z + 1e-6
            fin_mask = verts[:, 2] > top_z + 1e-6
            rec.check("run_002 GLB contains fin vertices above duct wall", int(fin_mask.sum()) > 100, int(fin_mask.sum()))
            wall_t_mean = float(t_val[wall_mask].mean())
            rec.check("run_002 GLB duct wall maps to hot end of turbo colormap (t > 0.95)", wall_t_mean > 0.95, round(wall_t_mean, 4))
            corr = float(np.corrcoef(verts[fin_mask, 2], t_val[fin_mask])[0, 1])
            rec.check("run_002 GLB fin temperature decreases with height (corr(z, t) < -0.95)", corr < -0.95, round(corr, 5))
            tip_mask = fin_mask & (np.abs(verts[:, 2] - verts[:, 2].max()) < 1e-3)
            tip_t_mean = float(t_val[tip_mask].mean())
            rec.check("run_002 GLB fin tip maps to cool end of turbo colormap (t < 0.05)", tip_t_mean < 0.05, round(tip_t_mean, 4))
            glb_measure["run_002"].update(
                {
                    "wall_colormap_t_mean": round(wall_t_mean, 4),
                    "fin_colormap_t_mean": round(float(t_val[fin_mask].mean()), 4),
                    "fin_tip_colormap_t_mean": round(tip_t_mean, 4),
                    "corr_z_t": round(corr, 5),
                    "fin_vertices": int(fin_mask.sum()),
                    "wall_vertices": int(wall_mask.sum()),
                }
            )

    # --- Synthetic scalar gradient through field_exporter.export_scalar_glb ---
    with tempfile.TemporaryDirectory(prefix="ov_verify_glb_") as tmp:
        tmp_path = Path(tmp)
        ico = trimesh.creation.icosphere(subdivisions=3)
        stl_syn = tmp_path / "ico.stl"
        ico.export(stl_syn)
        ico_re = trimesh.load(str(stl_syn), force="mesh")
        scalars = np.asarray(ico_re.vertices)[:, 2].copy()
        glb_syn = tmp_path / "ico_colored.glb"
        export_scalar_glb(str(stl_syn), scalars, str(glb_syn), cmap="turbo", subdivisions=0)
        syn_scene = trimesh.load(str(glb_syn))
        syn_mesh = list(syn_scene.geometry.values())[0] if hasattr(syn_scene, "geometry") else syn_scene
        syn_vc = np.asarray(syn_mesh.visual.vertex_colors)
        syn_z = np.asarray(syn_mesh.vertices)[:, 2]
        syn_t = _colormap_t(syn_vc[:, :3])
        syn_unique = int(len(np.unique(syn_vc, axis=0)))
        syn_corr = float(np.corrcoef(syn_z, syn_t)[0, 1])
        rec.check("export_scalar_glb synthetic gradient: vertex count preserved", len(syn_mesh.vertices) == len(ico_re.vertices), {"exported": len(syn_mesh.vertices), "source": len(ico_re.vertices)})
        rec.check("export_scalar_glb synthetic gradient: >=50 unique colors", syn_unique >= 50, syn_unique)
        rec.check("export_scalar_glb synthetic gradient: colormap parameter tracks scalar (corr > 0.995)", syn_corr > 0.995, round(syn_corr, 5))
        rec.check("export_scalar_glb synthetic gradient: spans full turbo range", float(syn_t.min()) < 0.02 and float(syn_t.max()) > 0.98, {"t_min": round(float(syn_t.min()), 4), "t_max": round(float(syn_t.max()), 4)})
        glb_measure["synthetic_gradient"] = {"vertices": len(syn_mesh.vertices), "unique_colors": syn_unique, "corr_z_t": round(syn_corr, 5), "t_min": round(float(syn_t.min()), 4), "t_max": round(float(syn_t.max()), 4)}

    rec.measure("glb_fields", glb_measure)

def check_string(rec: Recorder, ctx: Dict[str, Any]) -> None:
    sw = _load_json(ctx["runs_dir"] / "run_002" / "audit.json").get("string_world") or {}
    exercises = sw.get("exercises") or {}
    chains = exercises.get("film_chains") or {}
    harp = exercises.get("a4_harp") or {}
    rec.check("run_002 audit.json embeds STRING World results", "STRING" in str(sw.get("engine", "")), sw.get("engine"))
    rec.check(
        "STRING World status passed with both exercises independently verified",
        sw.get("status") == "passed"
        and chains.get("status") == "passed"
        and chains.get("verified") is True and chains.get("verify_exit_code") == 0
        and harp.get("status") == "passed"
        and harp.get("verified") is True and harp.get("verify_exit_code") == 0,
        {"status": sw.get("status"), "chains": chains.get("status"), "a4": harp.get("status")},
    )
    chain_checks = (chains.get("best") or {}).get("chain_checks") or []
    rec.check(
        "STRING four-chain film check has 4 cases with no failures",
        len(chain_checks) == 4 and all(row.get("failure") == "none" for row in chain_checks),
        [row.get("failure") for row in chain_checks],
    )
    max_residual = float((chains.get("best") or {}).get("max_chain_residual") or 1.0)
    rec.check("STRING chain residuals are at numerical precision (<1e-9)", math.isfinite(max_residual) and max_residual < 1e-9, max_residual)
    rec.check(
        "STRING A4 harp solver beats the 1 um RMS target within 5 trials",
        int(harp.get("trials", 99)) <= 5 and float((harp.get("best") or {}).get("rms_um") or 99.0) < 1.0,
        {"trials": harp.get("trials"), "rms_um": (harp.get("best") or {}).get("rms_um")},
    )
    for label, rel in (
        ("chains report.html", chains.get("report") or ""),
        ("chains response.wav", chains.get("audio") or ""),
        ("a4 report.html", harp.get("report") or ""),
        ("a4 solver.py", harp.get("solver") or ""),
    ):
        artifact = (ROOT / rel) if rel else None
        rec.check(
            f"STRING artifact exists: {label}",
            artifact is not None and artifact.is_file() and artifact.stat().st_size > 500,
            str(artifact),
        )
    rec.measure(
        "string_world",
        {
            "engine": sw.get("engine"),
            "status": sw.get("status"),
            "scope_note": sw.get("scope_note"),
            "film_chains": {
                "trials": chains.get("trials"),
                "verified": chains.get("verified"),
                "max_chain_residual": max_residual,
                "report_bytes": chains.get("report_bytes"),
                "audio_bytes": chains.get("audio_bytes"),
            },
            "a4_harp": {
                "trials": harp.get("trials"),
                "verified": harp.get("verified"),
                "rms_um": (harp.get("best") or {}).get("rms_um"),
                "substeps": (harp.get("best") or {}).get("substeps"),
                "method": (harp.get("best") or {}).get("method"),
                "report_bytes": harp.get("report_bytes"),
            },
        },
    )


# ---------------------------------------------------------------------------
# Check 5: Aero & Electromagnetics
# ---------------------------------------------------------------------------


def check_aero_emag(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    m1: AssemblyManifest = runs["run_001"]["manifest"]
    m2: AssemblyManifest = runs["run_002"]["manifest"]
    aud1 = runs["run_001"]["audit"]
    aud2 = runs["run_002"]["audit"]
    met1 = runs["run_001"]["metrics"]["metrics"]
    met2 = runs["run_002"]["metrics"]["metrics"]

    forces: Dict[str, float] = {}
    aero_measure: Dict[str, Any] = {}
    for rid, manifest, met, aud in (
        ("run_001", m1, met1, aud1),
        ("run_002", m2, met2, aud2),
    ):
        block = aud.get("emag_aero_rf") or {}
        emag = block.get("emag") or {}
        aero = block.get("aero") or {}
        rf = block.get("rf") or {}
        params = {k: float(v) for k, v in manifest.parameters.items()}

        # --- Magpylib electromagnetics ---
        force = rec.finite(f"{rid}: Magpylib Lorentz force finite (N)", emag.get("emag_force_n"))
        forces[rid] = force
        rec.check(f"{rid}: Lorentz force is in the physical 18-30 N range", 18.0 <= force <= 30.0, force)
        vec = emag.get("emag_force_vector_n") or []
        rec.check(f"{rid}: force vector has 3 finite components", len(vec) == 3 and all(math.isfinite(float(v)) for v in vec), vec)
        vec_mag = float(np.linalg.norm([float(v) for v in vec]))
        rec.check(
            f"{rid}: force vector is axial-dominant (|Fz|/|F| > 0.999) and matches scalar magnitude",
            abs(float(vec[2])) / vec_mag > 0.999 and abs(vec_mag - force) < 0.01,
            {"vector": vec, "magnitude": round(vec_mag, 4)},
        )
        rec.check(f"{rid}: transverse force components are ~0", abs(float(vec[0])) < 0.01 and abs(float(vec[1])) < 0.01, vec)
        b_rad = rec.finite(f"{rid}: mean radial gap flux density finite (T)", emag.get("mean_radial_b_t"))
        rec.check(f"{rid}: radial gap flux density is physically reasonable (0.9-1.2 T)", 0.9 <= b_rad <= 1.2, b_rad)
        b_mag = rec.finite(f"{rid}: mean |B| finite (T)", emag.get("mean_b_magnitude_t"))
        rec.check(
            f"{rid}: radial field dominates |B| (>95%)",
            b_mag > 0.9 and abs(b_mag - b_rad) / b_mag < 0.05,
            {"radial_t": b_rad, "magnitude_t": b_mag},
        )
        rec.check(
            f"{rid}: emag turns and current match manifest parameters",
            float(emag.get("turns", -1)) == params["stator_coil_turns"] and float(emag.get("current_a", -1)) == params["coil_current_a"],
            {"turns": emag.get("turns"), "current_a": emag.get("current_a")},
        )
        r_coil = float(emag.get("coil_radius_mm", 0.0)) * 1e-3
        rec.check(f"{rid}: coil radius positive finite", math.isfinite(r_coil) and r_coil > 0.0, emag.get("coil_radius_mm"))
        analytic_force = abs(b_rad) * params["coil_current_a"] * params["stator_coil_turns"] * 2.0 * math.pi * r_coil
        rec.check(
            f"{rid}: Lorentz force matches F = B_r * I * N * 2*pi*r_coil within 1%",
            abs(force - analytic_force) / analytic_force < 0.01,
            {"audit_n": force, "analytic_n": round(analytic_force, 4)},
        )
        coupled_force = float(manifest.coupled_interfaces.emag_to_structural_force_n)
        rec.check(f"{rid}: manifest emag_to_structural_force_n equals audit Lorentz force", abs(coupled_force - force) <= 0.002, {"manifest": coupled_force, "audit": force})
        rec.check(f"{rid}: metrics lorentz_pull_n matches audit Lorentz force", abs(float(met["lorentz_pull_n"]) - force) <= 0.01, {"metrics": met["lorentz_pull_n"], "audit": force})

        # --- AeroSandbox + NeuralFoil ---
        cl = rec.finite(f"{rid}: NeuralFoil CL finite", aero.get("cl"))
        cd = rec.finite(f"{rid}: NeuralFoil CD finite", aero.get("cd"))
        conf = rec.finite(f"{rid}: NeuralFoil analysis confidence finite", aero.get("analysis_confidence"))
        rec.check(f"{rid}: CL is physically reasonable (0.2-1.2)", 0.2 <= cl <= 1.2, cl)
        rec.check(f"{rid}: CD is physically reasonable (0.02-0.3)", 0.02 <= cd <= 0.3, cd)
        ld = rec.finite(f"{rid}: lift-to-drag ratio finite", aero.get("ld_ratio"))
        rec.check(f"{rid}: L/D > 2 and equals CL/CD within 0.01", ld > 2.0 and abs(ld - cl / cd) < 0.01, {"ld": ld, "cl_over_cd": round(cl / cd, 4)})
        rec.check(f"{rid}: NeuralFoil confidence > 0.8", conf > 0.8, conf)
        rec.check(f"{rid}: airfoil is naca4412 at alpha = 10 deg", aero.get("airfoil") == "naca4412" and float(aero.get("alpha_deg", -1)) == 10.0, {"airfoil": aero.get("airfoil"), "alpha_deg": aero.get("alpha_deg")})
        reynolds = rec.finite(f"{rid}: blade Reynolds number finite", aero.get("reynolds"))
        mach = rec.finite(f"{rid}: blade Mach number finite", aero.get("mach"))
        rec.check(f"{rid}: low-Re incompressible regime (Re > 1000, 0 < Mach < 0.3)", reynolds > 1000.0 and 0.0 < mach < 0.3, {"Re": reynolds, "Mach": mach})
        rho = rec.finite(f"{rid}: air density finite (kg/m^3)", aero.get("air_density_kg_m3"))
        rec.check(f"{rid}: sea-level air density ~1.225 kg/m^3", 1.0 <= rho <= 1.4, rho)
        dp = rec.finite(f"{rid}: duct pressure drop finite (Pa)", aero.get("pressure_drop_pa"))
        fan = rec.finite(f"{rid}: fan pressure rise finite (Pa)", aero.get("fan_pressure_rise_pa"))
        margin = rec.finite(f"{rid}: fan pressure margin finite (Pa)", aero.get("fan_margin_pa"))
        rec.check(f"{rid}: fan pressure rise exceeds duct pressure drop (positive margin)", fan > dp > 0.0 and abs(margin - (fan - dp)) < 0.02, {"rise_pa": fan, "drop_pa": dp, "margin_pa": margin})
        W_i = params["pcb_width_mm"] + 2.0 * params["duct_clearance_mm"]
        H_i = params["inner_channel_height_mm"]
        L = params["duct_length_mm"]
        v_air = params["airflow_velocity_m_s"]
        d_h = 2.0 * (W_i * 1e-3) * (H_i * 1e-3) / ((W_i + H_i) * 1e-3)
        friction = float(aero.get("duct_friction_factor", 0.0))
        analytic_dp = (friction * (L * 1e-3) / d_h + 20.7) * 0.5 * rho * v_air**2
        rec.check(f"{rid}: duct pressure drop matches Darcy-Weisbach + minor loss within 0.5 Pa", abs(dp - analytic_dp) < 0.5, {"audit_pa": dp, "analytic_pa": round(analytic_dp, 3)})
        rec.check(f"{rid}: pressure drop propagates into manifest cfd_to_shell_pressure_pa", abs(float(manifest.coupled_interfaces.cfd_to_shell_pressure_pa) - dp) <= 0.01, {"manifest": manifest.coupled_interfaces.cfd_to_shell_pressure_pa, "audit": dp})
        rec.check(f"{rid}: pressure drop matches metrics pressure_drop_pa", abs(float(met["pressure_drop_pa"]) - dp) <= 0.01, {"metrics": met["pressure_drop_pa"], "audit": dp})

        # --- scikit-rf S-parameters ---
        s11 = rec.finite(f"{rid}: worst S11 finite (dB)", rf.get("s11_worst_db"))
        z0 = rec.finite(f"{rid}: microstrip Z0 finite (ohm)", rf.get("z0_ohm"))
        rec.check(f"{rid}: return-loss gate S11 < -15 dB", s11 < -15.0 and rf.get("return_loss_ok") is True, {"s11_db": s11, "return_loss_ok": rf.get("return_loss_ok")})
        rec.check(f"{rid}: microstrip Z0 within 40-130 ohm range", 40.0 <= z0 <= 130.0, z0)
        rec.check(f"{rid}: RF trace resistance and inductance are positive", float(rf.get("trace_resistance_ohm", 0.0)) > 0.0 and float(rf.get("trace_inductance_nh", 0.0)) > 0.0)
        pt = rf.get("power_trace") or {}
        gt = rf.get("gate_trace") or {}
        rec.check(
            f"{rid}: worst S11 equals max(power trace, gate trace)",
            abs(s11 - max(float(pt["s11_worst_db"]), float(gt["s11_worst_db"]))) < 0.002,
            {"power_db": pt.get("s11_worst_db"), "gate_db": gt.get("s11_worst_db")},
        )
        aero_measure[rid] = {
            "emag_force_n": force,
            "mean_radial_b_t": b_rad,
            "cl": cl,
            "cd": cd,
            "ld_ratio": ld,
            "analysis_confidence": conf,
            "reynolds": reynolds,
            "pressure_drop_pa": dp,
            "fan_pressure_rise_pa": fan,
            "s11_worst_db": s11,
            "z0_ohm": z0,
        }

    rec.check(
        "Lorentz force responds to coil drive: run_001 (5.6 A, 40 turns) > run_002 (4.2 A, 48 turns), both >= 18 N",
        forces["run_001"] > forces["run_002"] >= 18.0,
        forces,
    )

    # --- Fresh aero-emag worker reproduction ---
    jobs = []
    for rid, manifest in (("run_001", m1), ("run_002", m2)):
        aud = runs[rid]["audit"]
        trace_len = float(aud["emag_aero_rf"]["rf"]["power_trace"]["trace_length_mm"])
        jobs.append(
            {
                "run_id": rid,
                "params": {k: float(v) for k, v in manifest.parameters.items()},
                "trace_length_mm": trace_len,
            }
        )
    fresh = rv.run_aero_emag_worker(jobs)
    for rid in RUN_IDS:
        saved = runs[rid]["audit"]["emag_aero_rf"]
        got = fresh[rid]
        rec.check(f"{rid}: fresh aero-emag worker reproduces Lorentz force within 0.002 N", abs(float(got["emag"]["emag_force_n"]) - float(saved["emag"]["emag_force_n"])) <= 0.002, {"fresh": got["emag"]["emag_force_n"], "saved": saved["emag"]["emag_force_n"]})
        rec.check(f"{rid}: fresh worker reproduces CL and CD within 0.001", abs(float(got["aero"]["cl"]) - float(saved["aero"]["cl"])) <= 0.001 and abs(float(got["aero"]["cd"]) - float(saved["aero"]["cd"])) <= 0.001, {"fresh": [got["aero"]["cl"], got["aero"]["cd"]], "saved": [saved["aero"]["cl"], saved["aero"]["cd"]]})
        rec.check(f"{rid}: fresh worker reproduces pressure drop within 0.02 Pa", abs(float(got["aero"]["pressure_drop_pa"]) - float(saved["aero"]["pressure_drop_pa"])) <= 0.02, {"fresh": got["aero"]["pressure_drop_pa"], "saved": saved["aero"]["pressure_drop_pa"]})
        rec.check(f"{rid}: fresh worker reproduces worst S11 within 0.01 dB", abs(float(got["rf"]["s11_worst_db"]) - float(saved["rf"]["s11_worst_db"])) <= 0.01, {"fresh": got["rf"]["s11_worst_db"], "saved": saved["rf"]["s11_worst_db"]})

    # --- NeuralFoil polar sweep + Magpylib linearity probe inside envs/aero-emag ---
    reynolds_run2 = float(aud2["emag_aero_rf"]["aero"]["reynolds"])
    probe = _run_aero_emag_probe(
        {
            "run_001_params": {k: float(v) for k, v in m1.parameters.items()},
            "run_002_params": {k: float(v) for k, v in m2.parameters.items()},
            "reynolds": reynolds_run2,
        }
    )
    versions = probe.get("versions") or {}
    rec.check(
        "envs/aero-emag solver versions reported (aerosandbox, neuralfoil, magpylib, scikit-rf)",
        all(str(versions.get(k, "")) not in ("", "unknown") for k in ("aerosandbox", "neuralfoil", "magpylib", "scikit_rf")),
        versions,
    )
    polar = probe.get("polar") or []
    alphas = [float(row["alpha_deg"]) for row in polar]
    rec.check("NeuralFoil polar sweep covers alphas [-4, 0, 4, 8, 12] deg", alphas == [-4.0, 0.0, 4.0, 8.0, 12.0], alphas)
    cls = [float(row["cl"]) for row in polar]
    cds = [float(row["cd"]) for row in polar]
    confs = [float(row["analysis_confidence"]) for row in polar]
    rec.check("polar CL, CD and confidence are all finite", all(math.isfinite(v) for v in cls + cds + confs))
    rec.check(
        "polar CL increases monotonically through the linear range",
        all(cls[i] < cls[i + 1] for i in range(len(cls) - 1)) and cls[0] < -0.2 and cls[-1] > 0.6,
        [round(v, 4) for v in cls],
    )
    rec.check("polar CD is positive at every angle", all(v > 0.02 for v in cds), [round(v, 4) for v in cds])
    rec.check("polar NeuralFoil confidence > 0.8 at every angle", all(v > 0.8 for v in confs), [round(v, 4) for v in confs])
    ld4 = cls[2] / cds[2]
    rec.check("polar L/D at alpha = 4 deg exceeds 3", ld4 > 3.0, round(ld4, 3))

    alpha10 = probe.get("alpha10") or {}
    saved_aero2 = aud2["emag_aero_rf"]["aero"]
    rec.check(
        "independent NeuralFoil alpha=10 evaluation matches worker CL/CD within 0.005",
        abs(float(alpha10.get("cl", 0.0)) - float(saved_aero2["cl"])) <= 0.005 and abs(float(alpha10.get("cd", 0.0)) - float(saved_aero2["cd"])) <= 0.005,
        {"probe": [alpha10.get("cl"), alpha10.get("cd")], "worker": [saved_aero2["cl"], saved_aero2["cd"]]},
    )
    em1 = probe.get("emag_run_001") or {}
    em2 = probe.get("emag_run_002") or {}
    em2x = probe.get("emag_run_002_turns_2x") or {}
    rec.check(
        "Magpylib probe reproduces run_001 and run_002 Lorentz forces within 0.002 N",
        abs(float(em1.get("emag_force_n", 0.0)) - forces["run_001"]) <= 0.002 and abs(float(em2.get("emag_force_n", 0.0)) - forces["run_002"]) <= 0.002,
        {"run_001": em1.get("emag_force_n"), "run_002": em2.get("emag_force_n")},
    )
    linearity = float(em2x.get("emag_force_n", 0.0)) / float(em2.get("emag_force_n", 1.0))
    rec.check("Magpylib force scales linearly with coil turns (2x turns -> 2.000x within 0.5%)", abs(linearity - 2.0) < 0.005, round(linearity, 5))
    rec.check("Magpylib radial gap flux remains ~1.045 T (0.9-1.2 T)", 0.9 <= float(em2.get("mean_radial_b_t", 0.0)) <= 1.2, em2.get("mean_radial_b_t"))

    rec.measure("aero_emag_audit", aero_measure)
    rec.measure(
        "neuralfoil_polar",
        [{"alpha_deg": row["alpha_deg"], "cl": round(row["cl"], 4), "cd": round(row["cd"], 4), "cm": round(row["cm"], 4), "confidence": round(row["analysis_confidence"], 4)} for row in polar],
    )
    rec.measure("solver_versions", versions)
    rec.measure("magpylib_turns_linearity", {"run_002_force_n": em2.get("emag_force_n"), "turns_2x_force_n": em2x.get("emag_force_n"), "ratio": round(linearity, 5)})


# ---------------------------------------------------------------------------
# Check 6: Mesh Independence & GCI
# ---------------------------------------------------------------------------


def check_mesh_independence_gci(rec: Recorder, ctx: Dict[str, Any]) -> None:
    runs = ctx["runs"]
    plan = plan_h_refinement()
    rec.check("h-refinement plan defines coarse/medium/fine levels", plan.get("levels") == ["coarse", "medium", "fine"], plan.get("levels"))
    plan_cells = [int(c) for c in plan.get("cells_per_fin", [])]
    rec.check("planned cells_per_fin strictly increasing across 3 levels", len(plan_cells) == 3 and plan_cells[0] < plan_cells[1] < plan_cells[2], plan_cells)
    dof_schedule = plan.get("dof_schedule", [])
    rec.check("planned DOF budget has 3 increasing tiers", len(dof_schedule) == 3 and dof_schedule[0] < dof_schedule[1] < dof_schedule[2], dof_schedule)
    rec.check("GPU plan reports non-negative free VRAM", float(plan.get("vram_free_gb", 0.0)) >= 0.0, plan.get("vram_free_gb"))

    manifest2: AssemblyManifest = runs["run_002"]["manifest"]
    metrics2 = runs["run_002"]["metrics"]
    mesh = metrics2["mesh_independence"]
    wp2 = runs["run_002"]["audit"]["warp_physics"]
    grids = wp2["thermal_grids"]
    met2 = metrics2["metrics"]

    rec.check("run_002 mesh_independence levels are coarse/medium/fine", mesh.get("discretization_levels") == ["coarse", "medium", "fine"], mesh.get("discretization_levels"))
    dofs = [int(v) for v in mesh.get("dof_counts", [])]
    rec.check("run_002 mesh_independence has 3 strictly increasing DOF counts", len(dofs) == 3 and dofs[0] < dofs[1] < dofs[2], dofs)
    qois = [float(v) for v in mesh.get("qoi_values", [])]
    rec.check("run_002 mesh_independence has 3 finite QoI values", len(qois) == 3 and all(math.isfinite(v) for v in qois), qois)
    rec.check("run_002 QoI is max_junction_temp_c", mesh.get("qoi_name") == "max_junction_temp_c", mesh.get("qoi_name"))
    rec.check("run_002 formal order p == 2.0", float(mesh.get("observed_order_p", 0.0)) == 2.0, mesh.get("observed_order_p"))
    gci_stored = rec.finite("run_002 stored GCI finite", mesh.get("gci_fine_percent"))
    rec.check("run_002 GCI_fine < 1.5%", 0.0 <= gci_stored < 1.5, gci_stored)
    rec.check("run_002 mesh independence certified converged", mesh.get("converged") is True)

    # Thermal grid structure + DOF accounting
    n_fins = int(round(float(manifest2.parameters["fin_count"])))
    rec.check("run_002 thermal grids use coarse/medium/fine labels", [g["level"] for g in grids] == ["coarse", "medium", "fine"], [g["level"] for g in grids])
    rec.check("run_002 thermal grid cell counts match planned cells_per_fin", [int(g["n_cells"]) for g in grids] == plan_cells, {"grids": [g["n_cells"] for g in grids], "plan": plan_cells})
    expected_dofs = [n_fins * (int(g["n_cells"]) + 1) for g in grids]
    rec.check("run_002 grid DOFs equal fin_count * (n_cells + 1)", [int(g["dof_count"]) for g in grids] == expected_dofs, {"grids": [g["dof_count"] for g in grids], "expected": expected_dofs})
    rec.check("run_002 metrics mesh_independence DOF counts match audit thermal grids", dofs == [int(g["dof_count"]) for g in grids], {"metrics": dofs, "audit": [g["dof_count"] for g in grids]})
    rec.check("run_002 fine QoI matches metrics max_junction_temp_c within 0.01 C", abs(qois[-1] - float(met2["max_junction_temp_c"])) <= 0.01, {"qoi": qois[-1], "metric": met2["max_junction_temp_c"]})
    heat = float(manifest2.coupled_interfaces.ecad_to_thermal_heat_load_w)
    for g in grids:
        tj = float(g["T_j"])
        tb = float(g["T_base"])
        rec.check(
            f"run_002 {g['level']} grid T_j - T_base equals heat_load * 0.75 K",
            abs((tj - tb) - heat * rv.JUNCTION_TO_BASE_R_K_W) <= 0.01,
            {"T_j": tj, "T_base": tb, "delta_K": round(tj - tb, 4), "expected_K": round(heat * rv.JUNCTION_TO_BASE_R_K_W, 4)},
        )

    # Recompute through run_mesh_independence_study and compute_gci
    study = run_mesh_independence_study(grids, qoi_name="max_junction_temp_c", order_p=2.0)
    rec.check("run_mesh_independence_study reproduces stored DOF counts", [int(v) for v in study["dof_counts"]] == dofs, study["dof_counts"])
    rec.check(
        "run_mesh_independence_study reproduces stored QoI values within 0.001 C",
        all(abs(float(a) - float(b)) <= 0.001 for a, b in zip(study["qoi_values"], qois)),
        {"recomputed": study["qoi_values"], "stored": qois},
    )
    rec.check("run_mesh_independence_study reproduces stored GCI within 0.001%", abs(float(study["gci_fine_percent"]) - gci_stored) <= 0.001, {"recomputed": study["gci_fine_percent"], "stored": gci_stored})
    rec.check("run_mesh_independence_study reports converged true with GCI < 1.5%", study["converged"] is True and float(study["gci_fine_percent"]) < 1.5, study["gci_fine_percent"])

    direct = compute_gci(dofs, qois, order_p=2.0)
    rec.check("compute_gci direct call reproduces stored GCI within 0.001%", abs(float(direct["gci_fine_percent"]) - gci_stored) <= 0.001, {"direct": direct["gci_fine_percent"], "stored": gci_stored})
    rec.check("compute_gci returns converged true and observed_order_p 2.0", direct["converged"] is True and float(direct["observed_order_p"]) == 2.0, {"converged": direct["converged"], "order_p": direct["observed_order_p"]})
    rec.check("compute_gci echoes DOF counts and QoI values", [int(v) for v in direct["dof_counts"]] == dofs and [float(v) for v in direct["qoi_values"]] == qois)

    # Independent Richardson Extrapolation + GCI formula check
    n_coarse, n_med, n_fine = [float(v) for v in dofs]
    f_coarse, f_med, f_fine = qois
    p_order = 2.0
    r21 = (n_fine / n_med) ** (1.0 / 3.0)
    eps21 = abs((f_med - f_fine) / (f_fine + 1e-12))
    independent_gci = (1.25 * eps21 / (r21**p_order - 1.0)) * 100.0
    rec.check(
        "GCI matches independent Richardson formula (Fs=1.25, p=2) within 0.001%",
        abs(gci_stored - independent_gci) <= 0.001,
        {"reported_pct": gci_stored, "independent_pct": round(independent_gci, 5), "r21": round(r21, 5)},
    )
    richardson = f_fine + (f_fine - f_med) / (r21**p_order - 1.0)
    rec.finite("Richardson extrapolated QoI finite (C)", richardson)
    richardson_delta_pct = abs(richardson - f_fine) / abs(f_fine) * 100.0
    rec.check(
        "Richardson extrapolation agrees with GCI error band (|f_ext-f_fine|/f_fine*100 == GCI/1.25)",
        abs(richardson_delta_pct - independent_gci / 1.25) <= 0.002 and richardson_delta_pct < 1.5,
        {"f_fine_c": f_fine, "f_extrapolated_c": round(richardson, 5), "delta_pct": round(richardson_delta_pct, 5), "gci_over_1p25_pct": round(independent_gci / 1.25, 5)},
    )

    # Baseline mesh study also converged (context)
    mesh1 = runs["run_001"]["metrics"]["mesh_independence"]
    rec.check(
        "run_001 mesh study also uses 3 increasing grids and is converged (GCI < 1.5%)",
        len(mesh1.get("dof_counts", [])) == 3
        and mesh1["dof_counts"][0] < mesh1["dof_counts"][1] < mesh1["dof_counts"][2]
        and mesh1.get("converged") is True
        and float(mesh1.get("gci_fine_percent", 99.0)) < 1.5,
        {"dof_counts": mesh1.get("dof_counts"), "gci": mesh1.get("gci_fine_percent"), "converged": mesh1.get("converged")},
    )

    # --- Invalid inputs must raise clean ValueError (never ZeroDivisionError/NaN) ---
    invalid_cases: List[Tuple[str, Tuple[Any, Any, float]]] = [
        ("equal non-increasing DOFs [100,100,100]", ([100, 100, 100], [50.0, 50.0, 50.0], 2.0)),
        ("decreasing DOFs [400,300,200]", ([400, 300, 200], [50.0, 50.0, 50.0], 2.0)),
        ("non-increasing coarse/medium [200,100,400]", ([200, 100, 400], [50.0, 50.0, 50.0], 2.0)),
        ("non-positive DOF [0,100,200]", ([0, 100, 200], [50.0, 50.0, 50.0], 2.0)),
        ("negative middle DOF [100,-5,400]", ([100, -5, 400], [50.0, 50.0, 50.0], 2.0)),
        ("fewer than 3 DOF levels [100,200]", ([100, 200], [50.0, 50.0], 2.0)),
        ("fewer than 3 QoI values [100,200,400]", ([100, 200, 400], [50.0, 50.0], 2.0)),
        ("non-finite NaN QoI", ([100, 200, 400], [50.0, float("nan"), 50.0], 2.0)),
        ("non-finite Inf QoI", ([100, 200, 400], [50.0, float("inf"), 50.0], 2.0)),
        ("non-positive formal order p=0", ([100, 200, 400], [50.0, 50.0, 50.0], 0.0)),
    ]
    validation_results: List[Dict[str, Any]] = []
    for label, args in invalid_cases:
        raised_value_error: Optional[str] = None
        zero_div = False
        try:
            compute_gci(*args)
        except ValueError as exc:
            raised_value_error = str(exc)
        except ZeroDivisionError:
            zero_div = True
        rec.check(f"compute_gci rejects {label} with clean ValueError (no ZeroDivisionError)", raised_value_error is not None and not zero_div, raised_value_error or "no ValueError raised")
        validation_results.append({"case": label, "error": raised_value_error})

    few_grids_error: Optional[str] = None
    try:
        run_mesh_independence_study(
            [
                {"level": "coarse", "dof_count": 100, "T_j": 50.0},
                {"level": "medium", "dof_count": 200, "T_j": 50.1},
            ]
        )
    except ValueError as exc:
        few_grids_error = str(exc)
    rec.check("run_mesh_independence_study rejects fewer than 3 grids with ValueError", few_grids_error is not None, few_grids_error or "no ValueError raised")

    constant = compute_gci([100, 200, 400], [50.0, 50.0, 50.0], order_p=2.0)
    rec.check(
        "constant QoI yields finite GCI 0.0 and converged true (no division by zero)",
        constant["gci_fine_percent"] == 0.0 and constant["converged"] is True and math.isfinite(float(constant["gci_fine_percent"])),
        constant,
    )

    rec.measure(
        "run_002_mesh_independence",
        {
            "dof_counts": dofs,
            "qoi_values": qois,
            "r21": round(r21, 6),
            "observed_order_p": p_order,
            "gci_fine_percent": gci_stored,
            "richardson_extrapolated_c": round(richardson, 5),
            "richardson_delta_pct": round(richardson_delta_pct, 5),
            "converged": bool(mesh["converged"]),
            "plan_cells_per_fin": plan_cells,
        },
    )
    rec.measure("invalid_input_validation", validation_results)


# ---------------------------------------------------------------------------
# Suite runner, environment capture, report generation
# ---------------------------------------------------------------------------


def _collect_environment() -> Dict[str, Any]:
    tools = {name: shutil.which(name) for name in ("uv", "nvidia-smi", "kelvin", "docker", "cargo", "rustc", "t3code", "git")}
    try:
        gpu: Dict[str, Any] = detect_gpu_hardware()
    except Exception as exc:  # pragma: no cover - defensive
        gpu = {"error": str(exc)}
    try:
        plan: Dict[str, Any] = plan_h_refinement()
    except Exception as exc:  # pragma: no cover - defensive
        plan = {"error": str(exc)}
    git_head = None
    git_porcelain: Optional[List[str]] = None
    if tools.get("git"):
        try:
            head = _run_cmd([tools["git"], "rev-parse", "--short", "HEAD"], cwd=ROOT, timeout=15)
            if head.returncode == 0:
                git_head = head.stdout.strip()
            status = _run_cmd([tools["git"], "status", "--porcelain"], cwd=ROOT, timeout=15)
            if status.returncode == 0:
                git_porcelain = [line for line in status.stdout.splitlines() if line.strip()]
        except Exception:
            pass
    envs = {}
    for name, path in (
        ("cad-ecad", rv.CAD_ENV),
        ("gpu-sim", rv.GPU_ENV),
        ("aero-emag", rv.AERO_ENV),
        ("string-world", rv.STRING_ENV),
        ("contact-sim", ROOT / "envs" / "contact-sim"),
        ("backend", ROOT / "backend"),
    ):
        envs[name] = {
            "path": str(path),
            "present": path.is_dir(),
            "pyproject": (path / "pyproject.toml").is_file(),
        }
    return {
        "platform": platform.platform(),
        "python_version": sys.version,
        "python_executable": sys.executable,
        "repo_root": str(ROOT),
        "git_head": git_head,
        "git_porcelain": git_porcelain,
        "gpu": gpu,
        "h_refinement_plan": plan,
        "tools": tools,
        "tools_available": {name: bool(path) for name, path in tools.items()},
        "isolated_envs": envs,
        "skills": {name: (ROOT / "skills" / name).is_dir() for name in ("cad-mechanical", "ecad-pcb")},
        "kicad_happy_analyzer": str(rv.KICAD_HAPPY_ANALYZER),
        "kicad_happy_analyzer_present": rv.KICAD_HAPPY_ANALYZER.is_file(),
    }


def _run_check(
    check_id: int,
    key: str,
    name: str,
    fn: Callable[[Recorder, Dict[str, Any]], None],
    ctx: Dict[str, Any],
) -> Dict[str, Any]:
    rec = Recorder(check_id, key, name)
    started = time.perf_counter()
    error: Optional[str] = None
    tb: Optional[str] = None
    try:
        fn(rec, ctx)
        status = "PASS"
    except Exception as exc:
        status = "FAIL"
        error = f"{type(exc).__name__}: {exc}"
        tb = traceback.format_exc()[-4000:]
    return {
        "id": check_id,
        "key": key,
        "name": name,
        "status": status,
        "duration_s": round(time.perf_counter() - started, 3),
        "assertions_total": len(rec.assertions),
        "assertions_passed": sum(1 for item in rec.assertions if item["passed"]),
        "assertions": rec.assertions,
        "measurements": rec.measurements,
        "error": error,
        "traceback": tb,
    }


def check_parallel_candidates(rec: Recorder, ctx: Dict[str, Any]) -> None:
    result = ctx.get("pipeline_result") or {}
    overlap = result.get("candidate_overlap_s")
    rec.measure("candidate_overlap_s", overlap)
    rec.check("Both candidates ran with overlapping evaluation windows", bool(overlap and overlap > 0), overlap)


def _kelvin_executable() -> Optional[str]:
    found = shutil.which("kelvin")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "kelvin.cmd"
    return str(fallback) if fallback.is_file() else None


def check_kelvin_pcb_drc(rec: Recorder, ctx: Dict[str, Any]) -> None:
    kelvin = _kelvin_executable()
    rec.check("Kelvin CLI is installed and discoverable", bool(kelvin), kelvin)
    board = ctx["runs_dir"] / "run_002" / "board.kicad_pcb"
    out_dir = ctx["runs_dir"] / "engineering_tasks" / "kelvin"
    out_dir.mkdir(parents=True, exist_ok=True)
    drc_path = out_dir / "drc.json"
    svg_path = out_dir / "board.svg"

    version = _run_cmd([kelvin, "version"], timeout=60)
    rec.check("Kelvin CLI reports its version", version.returncode == 0 and bool(version.stdout.strip()), version.stdout.strip())
    audits = {}
    for rid in RUN_IDS:
        candidate = ctx["runs_dir"] / rid / "board.kicad_pcb"
        receipt = drc_path if rid == "run_002" else out_dir / f"{rid}_drc.json"
        audits[rid] = run_kelvin_drc(kelvin, candidate, receipt)
    rec.measure("kelvin_candidates", audits)
    report = _load_json(drc_path)
    violations = report.get("violations") or []
    unconnected = report.get("unconnected_items") or []
    rec.check("Kelvin DRC report has violation and unconnected arrays", isinstance(violations, list) and isinstance(unconnected, list))
    rec.check("Kelvin reports KiCad 10 schema", str(report.get("kicad_version", "")).startswith("10."), report.get("kicad_version"))

    svg = _run_cmd(
        [
            kelvin, "pcb", "export", "svg", "--mode-single", "-o", str(svg_path),
            "--layers", "F.Cu,F.SilkS,Edge.Cuts", "--page-size-mode", "2", "--fit-page-to-board", str(board),
        ],
        timeout=120,
    )
    rec.check("Kelvin exports the board SVG", svg.returncode == 0 and svg_path.is_file() and svg_path.stat().st_size > 10_000, svg_path.stat().st_size if svg_path.is_file() else 0)

    severity_counts = Counter(str(row.get("severity", "unknown")) for row in violations)
    rec.measure(
        "kelvin_pcb_audit",
        {
            "version": version.stdout.strip(),
            "kicad_version": report.get("kicad_version"),
            "violations": len(violations),
            "violation_severities": dict(severity_counts),
            "unconnected_items": len(unconnected),
            "drc_clean": len(violations) == 0 and len(unconnected) == 0,
            "svg_bytes": svg_path.stat().st_size if svg_path.is_file() else 0,
            "report": str(drc_path.relative_to(ROOT)),
            "svg": str(svg_path.relative_to(ROOT)),
        },
    )
    for rid, result in audits.items():
        rec.check(f"{rid}: Kelvin DRC has zero findings and no unconnected items", not any(result.values()), result)


def check_openfoam_cfd_heat(rec: Recorder, ctx: Dict[str, Any]) -> None:
    out_root = ctx["runs_dir"] / "engineering_tasks" / "openfoam"
    summary_path = ctx["runs_dir"] / "engineering_tasks" / "openfoam_summary.json"
    worker = rv.WORKERS_DIR / "openfoam_worker.py"
    proc = _run_cmd(
        [sys.executable, str(worker)],
        input_text=json.dumps({"out_root": str(out_root), "summary_path": str(summary_path)}),
        timeout=300,
    )
    rec.check("OpenFOAM worker completes", proc.returncode == 0 and summary_path.is_file(), proc.stderr[-1200:])
    result = _load_json(summary_path)
    metrics = result.get("metrics") or {}
    rec.check("OpenFOAM worker reports passed", result.get("status") == "passed", result)
    rec.check("simpleFoam converges laminar channel flow", (out_root / "channel" / "log.simpleFoam").is_file() and "SIMPLE solution converged" in (out_root / "channel" / "log.simpleFoam").read_text(encoding="utf-8", errors="replace"))
    rec.check("laplacianFoam completes transient conduction", (out_root / "thermal" / "log.laplacianFoam").is_file() and "End" in (out_root / "thermal" / "log.laplacianFoam").read_text(encoding="utf-8", errors="replace"))
    rec.finite("channel mesh has 160 cells", metrics.get("channel_cells"), min_value=160, max_value=160)
    rec.finite("channel peak velocity is 1.35-1.55x inlet", metrics.get("velocity_ratio"), min_value=1.35, max_value=1.55)
    rec.finite("thermal mean temperature is 350 K", metrics.get("mean_temperature_k"), min_value=349.0, max_value=351.0)
    rec.finite("thermal span is 95 K", metrics.get("temperature_span_k"), min_value=94.0, max_value=96.0)
    rec.check("thermal hot wall is ~397.5 K", 397.0 <= float(metrics.get("max_temperature_k", 0.0)) <= 398.0, metrics.get("max_temperature_k"))
    rec.measure("openfoam_cfd_heat", result)


def check_fdtd_electromagnetics(rec: Recorder, ctx: Dict[str, Any]) -> None:
    summary_path = ctx["runs_dir"] / "engineering_tasks" / "fdtd_summary.json"
    image_path = ctx["runs_dir"] / "engineering_tasks" / "fdtd_field.png"
    worker = rv.WORKERS_DIR / "fdtd_worker.py"
    proc = _run_cmd(
        [sys.executable, str(worker)],
        input_text=json.dumps({"summary_path": str(summary_path), "image_path": str(image_path)}),
        timeout=180,
    )
    rec.check("FDTD worker completes", proc.returncode == 0 and summary_path.is_file(), proc.stderr[-1200:])
    result = _load_json(summary_path)
    vacuum = result.get("vacuum_pulse") or {}
    pec = result.get("pec_reflection") or {}
    rec.check("FDTD worker reports passed", result.get("status") == "passed", result)
    rec.check("vacuum FDTD samples are finite", vacuum.get("samples_finite") is True)
    rec.finite("vacuum pulse speed matches c within 5%", vacuum.get("speed_ratio"), min_value=0.95, max_value=1.05)
    rec.finite("PEC boundary tangential Ez stays zero", pec.get("boundary_max_abs_ez"), min_value=0.0, max_value=0.0)
    rec.finite("PEC reflection inverts pulse sign", pec.get("reflection_ratio"), min_value=-1.0, max_value=-0.3)
    rec.check("FDTD field image exists", image_path.is_file() and image_path.stat().st_size > 10_000, image_path.stat().st_size if image_path.is_file() else 0)
    rec.measure("fdtd_electromagnetics", result)


def check_rigid_contact(rec: Recorder, ctx: Dict[str, Any]) -> None:
    env = ROOT / "envs" / "newton-contact"
    with tempfile.TemporaryDirectory(prefix="openvertical-contact-") as directory:
        summary = Path(directory) / "summary.json"
        proc = _run_cmd(
            [_require_uv(), "run", "--locked", "--project", env, "python", "-m",
             "backend.studies.newton_contact", "--out", directory],
            timeout=180,
        )
        rec.check("Rigid contact worker writes a fresh receipt", proc.returncode == 0 and summary.is_file(),
                  proc.stderr[-1200:])
        result = _load_json(summary)

    rec.check("Rigid contact validation passes on CUDA", result["passed"] is True and result["device"] == "cuda:0")
    trace = np.asarray(result["trace"], dtype=float)
    rec.check("Drop trace is finite and spans two seconds", trace.shape == (121, 4)
              and np.isfinite(trace).all() and np.all(np.diff(trace[:, 0]) > 0)
              and trace[0, 0] == 0 and trace[-1, 0] == 2)
    rec.check("Contact develops after release", trace[0, 3] == 0
              and trace[:, 3].max() == result["peak_contacts"] >= 2)
    rec.finite("Sphere settles at its radius", result["sphere_final_m"], min_value=0.108, max_value=0.132)
    rec.finite("Block settles at its half-height", result["block_final_m"], min_value=0.088, max_value=0.112)
    rec.finite("Both bodies settle", result["max_final_speed"], min_value=0, max_value=0.12)
    rec.measure("rigid_contact", {key: value for key, value in result.items() if key != "trace"})


def check_string_world_mpm(rec: Recorder, ctx: Dict[str, Any]) -> None:
    root = ctx["runs_dir"] / "string_world_mpm"
    tear = _load_json(root / "tear64" / "summary.json")
    fluid = _load_json(root / "fluid" / "summary.json")
    pour = _load_json(root / "pour" / "summary.json")
    filament = _load_json(ctx["runs_dir"] / "string_world_filament" / "summary.json")
    rec.check("STRING World bread tear reaches two major fragments", int(tear.get("major_fragments_final", 0)) == 2, tear.get("major_fragments_final"))
    rec.finite("STRING World bread fragments separate", tear.get("max_separation_m"), min_value=0.15)
    rec.finite("STRING World bread remains above the table", tear.get("min_table_clearance_m"), min_value=0.0)
    rec.check("STRING World bread tear has 255 frames", int(tear.get("frames", 0)) == 255, tear.get("frames"))
    rec.check("STRING World fluid dam break has 61 frames", int(fluid.get("frames", 0)) == 61, fluid.get("frames"))
    rec.check("STRING World fluid uses 15,058 particles", int(fluid.get("particles", 0)) == 15058, fluid.get("particles"))
    rec.check("STRING World water pour has 61 frames", int(pour.get("frames", 0)) == 61, pour.get("frames"))
    rec.check("STRING World water pour uses 57,796 particles", int(pour.get("particles", 0)) == 57796, pour.get("particles"))
    rec.check("STRING World filament contact is finite", filament.get("finite") is True, filament.get("finite"))
    rec.finite("STRING World filament develops tension", filament.get("pull_max_tension_mn"), min_value=0.0)
    rec.measure("string_world_simulations", {"bread_tear": tear, "fluid": fluid, "pour": pour, "filament_contact": filament})


CHECK_SPECS: List[Tuple[int, str, str, Callable[[Recorder, Dict[str, Any]], None]]] = [
    (1, "cad_parametric_brep", "CAD & Parametric B-Rep (build123d / agentcad)", check_cad_parametric_brep),
    (2, "gpu_geometry_dfa", "GPU Geometry & DFA Verification (runout)", check_gpu_geometry_dfa),
    (3, "ecad_cross_domain_coupling", "ECAD & Cross-Domain Coupling (kicad-happy + manifest)", check_ecad_cross_domain),
    (4, "thermal_structural_fea", "Thermal & Structural FEA (Warp + field_exporter)", check_thermal_structural_fea),
    (5, "aero_emag", "Aero & Electromagnetics (NeuralFoil/AeroSandbox + Magpylib)", check_aero_emag),
    (6, "mesh_independence_gci", "Mesh Independence & GCI (gpu_dispatcher)", check_mesh_independence_gci),
    (7, "string_solver", "STRING · Four-chain film and A4 harp", check_string),
    (8, "parallel_candidates", "Parallel candidate evaluation", check_parallel_candidates),
    (9, "kelvin_pcb_drc", "Kelvin PCB audit and SVG export", check_kelvin_pcb_drc),
    (10, "openfoam_cfd_heat", "CFD and heat transfer (OpenFOAM 2506)", check_openfoam_cfd_heat),
    (11, "fdtd_electromagnetics", "FDTD electromagnetics (2D Yee grid)", check_fdtd_electromagnetics),
    (12, "rigid_contact", "Rigid-body contact", check_rigid_contact),
    (13, "string_world_mpm", "STRING World simulations (MPM + FEM)", check_string_world_mpm),
]

SUITE_GROUPS = {
    "mechanical": (1, 2, 4, 6),
    "electronics": (3, 9),
    "fluids": (5, 10),
    "fields": (5, 11),
    "simulation": (7, 12, 13),
    "workflow": (8,),
}


def _parse_suite_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenVertical engineering verification suite")
    parser.add_argument("--reuse-runs", action="store_true", help="Skip pipeline regeneration and verify existing artifacts")
    parser.add_argument("--only", type=int, action="append", choices=[spec[0] for spec in CHECK_SPECS])
    parser.add_argument("--group", action="append", choices=SUITE_GROUPS, help="Select a discipline; repeat to combine groups")
    parser.add_argument("--report", type=Path, help="Path for the JSON summary report")
    args = parser.parse_args(argv)
    selected = set(args.only or ())
    for group in args.group or ():
        selected.update(SUITE_GROUPS[group])
    if args.reuse_runs and selected == {8}:
        parser.error("Parallel evaluation requires a fresh pipeline run; omit --reuse-runs.")
    args.only = sorted(selected) or None
    partial = bool(selected) or args.reuse_runs
    if args.report is None:
        args.report = DEFAULT_REPORT.with_name("verification_partial.json") if partial else DEFAULT_REPORT
    elif partial and args.report.resolve() == DEFAULT_REPORT.resolve():
        parser.error("A partial run cannot replace the workbench report; choose another --report path.")
    return args


def run_suite(*, regenerate: bool = True, only: Optional[Sequence[int]] = None) -> Dict[str, Any]:
    started = time.perf_counter()
    ctx: Dict[str, Any] = {"runs_dir": rv.RUNS_DIR, "root": ROOT}
    pipeline_info: Dict[str, Any] = {
        "regenerated": False,
        "duration_s": 0.0,
        "run_ids": [],
        "runs": {},
        "error": None,
    }

    if regenerate:
        t0 = time.perf_counter()
        try:
            result = rv.execute_mission()
            pipeline_info["regenerated"] = True
            pipeline_info["duration_s"] = round(time.perf_counter() - t0, 3)
            pipeline_info["run_ids"] = list(result["runs"].keys())
            pipeline_info["runs"] = {
                rid: {
                    "status": row["status"],
                    "is_pareto_optimal": row["is_pareto_optimal"],
                    "metrics": row["metrics"],
                    "failed_constraints": row["failed_constraints"],
                    "mesh_independence": row["mesh_independence"],
                }
                for rid, row in result["runs"].items()
            }
            ctx["pipeline_result"] = result
            pipeline_info["candidate_overlap_s"] = result["candidate_overlap_s"]
        except Exception as exc:
            pipeline_info["duration_s"] = round(time.perf_counter() - t0, 3)
            pipeline_info["error"] = f"{type(exc).__name__}: {exc}"
            pipeline_info["traceback"] = traceback.format_exc()[-4000:]
    else:
        pipeline_info["note"] = "Reused existing runs/run_001 and runs/run_002 artifacts (--reuse-runs)."

    # Keep runs/ledger.json consistent with metrics.json artifacts.
    try:
        from backend.server import sync_ledger

        ledger = sync_ledger()
        pipeline_info["ledger"] = {
            "synced": True,
            "run_ids": [row.get("run_id") for row in ledger],
            "statuses": {row.get("run_id"): row.get("status") for row in ledger},
        }
    except Exception as exc:
        pipeline_info["ledger"] = {"synced": False, "error": str(exc)}

    artifacts_error: Optional[str] = None
    try:
        ctx["runs"] = _load_runs()
    except Exception as exc:
        artifacts_error = f"{type(exc).__name__}: {exc}"
        ctx["runs"] = {}

    checks: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for check_id, key, name, fn in CHECK_SPECS:
        if only and check_id not in only:
            continue
        if key == "parallel_candidates" and not regenerate:
            skipped.append({"id": check_id, "key": key, "name": name, "reason": "Requires fresh execution timings."})
            print(f"[SKIP] Check {check_id}: {name} - requires a fresh pipeline run")
            continue
        blocking_error = pipeline_info.get("error") or artifacts_error
        if blocking_error:
            checks.append(
                {
                    "id": check_id,
                    "key": key,
                    "name": name,
                    "status": "FAIL",
                    "duration_s": 0.0,
                    "assertions_total": 0,
                    "assertions_passed": 0,
                    "assertions": [],
                    "measurements": {},
                    "error": f"Prerequisite failure: {blocking_error}",
                    "traceback": None,
                }
            )
            print(f"[FAIL] Check {check_id}: {name} - prerequisite failure: {blocking_error}")
            continue
        row = _run_check(check_id, key, name, fn, ctx)
        checks.append(row)
        print(
            f"[{row['status']}] Check {check_id}: {name} "
            f"({row['assertions_passed']}/{row['assertions_total']} assertions, {row['duration_s']:.2f}s)"
        )
        if row["status"] == "FAIL":
            print(f"       -> {row['error']}")

    passed = sum(1 for row in checks if row["status"] == "PASS")
    failed = len(checks) - passed
    report = {
        "report_version": "1.0",
        "suite": "backend/tests/test_engineering_analyses.py",
        "project": "OpenVertical",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "skipped_checks": skipped,
        "duration_s": round(time.perf_counter() - started, 3),
        "command": "PYTHONPATH=. uv run --project backend python backend/tests/test_engineering_analyses.py"
        + ("" if regenerate else " --reuse-runs")
        + "".join(f" --only {check_id}" for check_id in (only or ())),
        "environment": _collect_environment(),
        "pipeline": pipeline_info,
        "checks": checks,
        "summary": {
            "total": len(checks),
            "passed": passed,
            "failed": failed,
            "status": "PASS" if checks and failed == 0 else "FAIL",
            "scope": "full" if len(checks) == len(CHECK_SPECS) else "partial",
        },
    }
    return _json_safe(report)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_suite_args(argv)

    report = run_suite(regenerate=not args.reuse_runs, only=args.only)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    summary = report["summary"]
    print("=" * 78)
    print(
        f"OpenVertical Phase 6 verification: {summary['status']} "
        f"({summary['passed']}/{summary['total']} checks passed, {len(report['skipped_checks'])} skipped; "
        f"{summary['scope']}) in {report['duration_s']}s"
    )
    for row in report["checks"]:
        print(
            f"  Check {row['id']} [{row['status']}] {row['name']} - "
            f"{row['assertions_passed']}/{row['assertions_total']} assertions, {row['duration_s']}s"
        )
    print(f"Report: {report_path.resolve()}")
    return 0 if summary["status"] == "PASS" else 1


def test_engineering_analyses_suite() -> None:
    """Optional pytest entry point: validates existing run artifacts without regenerating."""
    report = run_suite(regenerate=False)
    failures = [row["error"] for row in report["checks"] if row["status"] != "PASS"]
    assert report["summary"]["status"] == "PASS", failures


if __name__ == "__main__":
    raise SystemExit(main())
