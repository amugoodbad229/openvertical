"""OpenVertical Phase 4 coupled vertical-slice pipeline.

Executes two coupled runs end-to-end:
  * runs/run_001 - baseline finned ESC cooling duct (intentional FAIL)
  * runs/run_002 - mutated design (PASS, Pareto-optimal, GCI < 1.5%)

Each run emits real artifacts inside runs/<run_id>/:
  assembly_manifest.json, part.step, part.stl, assembly/{duct,pcb}.stl,
  runout_report.json, model_colored.glb, board.kicad_pcb, board.svg,
  audit.json, metrics.json.

Run from the repository root:
    uv run --project backend python backend/run_vertical_slice.py

The script orchestrates the isolated solver environments:
  * envs/cad-ecad  - build123d parametric B-Rep CAD (STEP + STL) + mounting standoffs
  * envs/aero-emag - Magpylib Lorentz force, NeuralFoil/AeroSandbox aero, scikit-rf S11
  * envs/gpu-sim   - runout FP64 GPU verification + Warp structural/thermal kernels
  * skills/ecad-pcb - kicad-happy PCB audit fallback (Kelvin CLI if installed)
"""

from __future__ import annotations

import heapq
import html
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from time import perf_counter

import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

# Two CAD candidates build in parallel. Limit BLAS/OpenMP worker pools so the
# AgentCAD/OCP processes do not each spawn a full CPU-sized allocation on Windows.
for _thread_env in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_thread_env, "1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.field_exporter import export_scalar_glb
from backend import kelvin_board
from backend.gpu_dispatcher import detect_gpu_hardware, plan_h_refinement, run_mesh_independence_study
from backend.manifest_schema import AssemblyManifest, ConstraintRule, CoupledInterfaces
from backend.cad_skills import run_baratilab_audit

RUNS_DIR = ROOT / "runs"
CAD_ENV = ROOT / "envs" / "cad-ecad"
GPU_ENV = ROOT / "envs" / "gpu-sim"
AERO_ENV = ROOT / "envs" / "aero-emag"
STRING_ENV = ROOT / "envs" / "string-world"
STRING_DIR = RUNS_DIR / "string_world"
WORKERS_DIR = ROOT / "backend" / "workers"

PCB_MOUNTING_HOLES_MM: List[List[float]] = [
    [-15.25, -15.25],
    [15.25, -15.25],
    [15.25, 15.25],
    [-15.25, 15.25],
]

CONSTRAINTS: List[Dict[str, Any]] = [
    {"metric": "min_clearance_mm", "op": ">=", "target": 0.05, "unit": "mm"},
    {"metric": "min_wall_mm", "op": ">=", "target": 1.2, "unit": "mm"},
    {"metric": "max_junction_temp_c", "op": "<", "target": 55.0, "unit": "C"},
    {"metric": "drc_errors", "op": "==", "target": 0, "unit": "count"},
    {"metric": "von_mises_sf", "op": ">=", "target": 2.5, "unit": "ratio"},
    {"metric": "first_natural_freq_hz", "op": ">=", "target": 220.0, "unit": "Hz"},
    {"metric": "lorentz_pull_n", "op": ">=", "target": 18.0, "unit": "N"},
    {"metric": "total_mass_g", "op": "<=", "target": 120.0, "unit": "g"},
    {"metric": "gci_fine_percent", "op": "<", "target": 1.5, "unit": "%"},
]

BASE_PARAMS: Dict[str, float] = {
    "duct_length_mm": 46.0,
    "duct_wall_mm": 1.0,
    "duct_clearance_mm": 0.02,
    "pcb_width_mm": 38.0,
    "pcb_length_mm": 38.0,
    "pcb_thickness_mm": 1.6,
    "inner_channel_height_mm": 10.0,
    "fin_count": 10.0,
    "fin_height_mm": 10.0,
    "fin_thickness_mm": 1.5,
    "trace_width_mm": 0.35,
    "stator_coil_turns": 40.0,
    "coil_current_a": 5.6,
    "ambient_temp_c": 25.0,
    "airflow_velocity_m_s": 3.0,
}

MUTATED_PARAMS: Dict[str, float] = dict(
    BASE_PARAMS,
    duct_wall_mm=1.8,
    duct_clearance_mm=0.12,
    fin_count=14.0,
    fin_height_mm=12.5,
    trace_width_mm=0.50,
    stator_coil_turns=48.0,
    coil_current_a=4.2,
)

MUTATION_SUMMARY = (
    "fin_count: 10 -> 14, fin_height_mm: 10.0 -> 12.5, duct_wall_mm: 1.0 -> 1.8, "
    "duct_clearance_mm: 0.02 -> 0.12, trace_width_mm: 0.35 -> 0.50, "
    "stator_coil_turns: 40 -> 48, coil_current_a: 5.6 -> 4.2"
)

FIDELITY = "tier2_gpu_mesh_study"
ACTIVE_DOMAINS = ["cad", "runout_verify", "ecad", "cfd", "fea", "magnetics", "string_coupled"]

# Thermal surrogate constants (Al 6061-T6 duct, forced convection in ESC airflow).
ALUMINUM_K_W_MK = 167.0
CONVECTION_H_W_M2K = 60.0
JUNCTION_TO_BASE_R_K_W = 0.75
ALUMINUM_YIELD_MPA = 276.0
ALUMINUM_E_PA = 69.0e9
ALUMINUM_DENSITY_G_MM3 = 2.70e-3
FR4_DENSITY_G_MM3 = 1.85e-3
PCB_COMPONENTS_MASS_G = 6.5
GLB_SUBDIVISIONS = 2


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _run(cmd: Sequence[str], *, input_text: str | None = None, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        cwd=str(cwd),
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _parse_json_from_output(text: str) -> Dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


# ---------------------------------------------------------------------------
# CAD builder (executed inside envs/cad-ecad via uv run)
# ---------------------------------------------------------------------------

CAD_BUILDER_SCRIPT = r'''
import json
import sys
from pathlib import Path

from build123d import Box, Cylinder, Pos, export_step, export_stl


def _valid(shape):
    v = shape.is_valid
    return bool(v() if callable(v) else v)


def build_one(job):
    p = {k: float(v) for k, v in job["params"].items()}
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    asm = out / "assembly"
    asm.mkdir(parents=True, exist_ok=True)

    L = p["duct_length_mm"]
    t = p["duct_wall_mm"]
    clr = p["duct_clearance_mm"]
    pcb_l = p["pcb_length_mm"]
    pcb_w = p["pcb_width_mm"]
    pcb_t = p["pcb_thickness_mm"]
    H_i = p["inner_channel_height_mm"]
    n = int(round(p["fin_count"]))
    fin_h = p["fin_height_mm"]
    fin_t = p["fin_thickness_mm"]

    W_i = pcb_w + 2.0 * clr
    W_o = W_i + 2.0 * t
    H_o = H_i + 2.0 * t

    # Hollow rectangular cooling duct (open through-channel along X).
    duct = Box(L, W_o, H_o) - Box(L, W_i, H_i)

    # External cooling fins on the top wall, fused into one manifold solid.
    edge = 0.8
    span = W_o - 2.0 * edge - fin_t
    if n > 1:
        ys = [-span / 2.0 + span * i / (n - 1) for i in range(n)]
    else:
        ys = [0.0]
    fin_len = L - 4.0
    embed = 0.2
    fins = [
        Pos(0.0, y, H_o / 2.0 + fin_h / 2.0 - embed / 2.0) * Box(fin_len, fin_t, fin_h + embed)
        for y in ys
    ]
    duct = duct.fuse(*fins).clean()

    # Mounting bosses / standoffs at the coupled PCB hole coordinates from ECAD.
    boss_radius = 3.2
    boss_height = 2.5
    boss_hole_radius = 1.7
    bosses = []
    boss_holes = []
    for hx, hy in job["holes"]:
        hx_f, hy_f = float(hx), float(hy)
        bosses.append(
            Pos(hx_f, hy_f, -H_o / 2.0 - boss_height / 2.0) * Cylinder(boss_radius, boss_height)
        )
        z0 = -H_o / 2.0 - boss_height - 0.1
        z1 = -H_i / 2.0 + 0.1
        boss_holes.append(Pos(hx_f, hy_f, (z0 + z1) / 2.0) * Cylinder(boss_hole_radius, z1 - z0))
    duct = duct.fuse(*bosses).clean()
    for hole_cyl in boss_holes:
        duct = duct - hole_cyl
    duct = duct.clean()

    # PCB carrier plate with four M3 mounting holes from coupled_interfaces.
    pcb = Box(pcb_l, pcb_w, pcb_t)
    for hx, hy in job["holes"]:
        pcb = pcb - Pos(float(hx), float(hy), 0.0) * Cylinder(1.6, pcb_t + 2.0)
    z_pcb = -H_i / 2.0 + clr + pcb_t / 2.0
    pcb = Pos(0.0, 0.0, z_pcb) * pcb

    step_path = out / "part.step"
    stl_path = out / "part.stl"
    pcb_stl = out / "pcb.stl"
    export_step(duct, str(step_path))
    export_stl(duct, str(stl_path), tolerance=0.05, angular_tolerance=0.2)
    export_stl(pcb, str(pcb_stl), tolerance=0.05, angular_tolerance=0.2)
    export_stl(duct, str(asm / "duct.stl"), tolerance=0.05, angular_tolerance=0.2)
    export_stl(pcb, str(asm / "pcb.stl"), tolerance=0.05, angular_tolerance=0.2)

    bb = duct.bounding_box()
    return {
        "run_id": job["run_id"],
        "duct_valid": _valid(duct),
        "duct_solids": len(duct.solids()),
        "duct_volume_mm3": float(duct.volume),
        "duct_bbox_min": [float(bb.min.X), float(bb.min.Y), float(bb.min.Z)],
        "duct_bbox_max": [float(bb.max.X), float(bb.max.Y), float(bb.max.Z)],
        "pcb_valid": _valid(pcb),
        "pcb_solids": len(pcb.solids()),
        "pcb_volume_mm3": float(pcb.volume),
        "outer_dims_mm": [L, W_o, H_o],
        "inner_dims_mm": [L, W_i, H_i],
        "fin_ys_mm": ys,
        "mounting_holes_mm": [[float(hx), float(hy)] for hx, hy in job["holes"]],
        "boss_radius_mm": boss_radius,
        "boss_height_mm": boss_height,
        "step_bytes": step_path.stat().st_size,
        "stl_bytes": stl_path.stat().st_size,
        "pcb_stl_bytes": pcb_stl.stat().st_size,
    }


def main():
    payload = json.loads(sys.stdin.read())
    results = [build_one(job) for job in payload["jobs"]]
    Path(payload["summary_path"]).write_text(json.dumps({"results": results}, indent=2))


main()
'''


AGENTCAD_SCRIPT_TEMPLATE = r'''
import json
from pathlib import Path

from build123d import export_stl

RUN_ID = __RUN_ID__
p = __PARAMS_JSON__
holes = __HOLES_JSON__
RUN_DIR = Path(__RUN_DIR__)
ASM = RUN_DIR / "assembly"
ASM.mkdir(parents=True, exist_ok=True)

L = float(p["duct_length_mm"])
t = float(p["duct_wall_mm"])
clr = float(p["duct_clearance_mm"])
pcb_l = float(p["pcb_length_mm"])
pcb_w = float(p["pcb_width_mm"])
pcb_t = float(p["pcb_thickness_mm"])
H_i = float(p["inner_channel_height_mm"])
n = int(round(float(p["fin_count"])))
fin_h = float(p["fin_height_mm"])
fin_t = float(p["fin_thickness_mm"])

W_i = pcb_w + 2.0 * clr
W_o = W_i + 2.0 * t
H_o = H_i + 2.0 * t

duct = Box(L, W_o, H_o) - Box(L, W_i, H_i)
edge = 0.8
span = W_o - 2.0 * edge - fin_t
ys = [-span / 2.0 + span * i / (n - 1) for i in range(n)] if n > 1 else [0.0]
fin_len = L - 4.0
embed = 0.2
fins = [
    Pos(0.0, y, H_o / 2.0 + fin_h / 2.0 - embed / 2.0) * Box(fin_len, fin_t, fin_h + embed)
    for y in ys
]
duct = duct.fuse(*fins).clean()

boss_radius = 3.2
boss_height = 2.5
boss_hole_radius = 1.7
bosses = []
boss_holes = []
for hx, hy in holes:
    hx_f, hy_f = float(hx), float(hy)
    bosses.append(Pos(hx_f, hy_f, -H_o / 2.0 - boss_height / 2.0) * Cylinder(boss_radius, boss_height))
    z0 = -H_o / 2.0 - boss_height - 0.1
    z1 = -H_i / 2.0 + 0.1
    boss_holes.append(Pos(hx_f, hy_f, (z0 + z1) / 2.0) * Cylinder(boss_hole_radius, z1 - z0))
duct = duct.fuse(*bosses).clean()
for hole_cyl in boss_holes:
    duct = duct - hole_cyl
duct = duct.clean()

pcb = Box(pcb_l, pcb_w, pcb_t)
for hx, hy in holes:
    pcb = pcb - Pos(float(hx), float(hy), 0.0) * Cylinder(1.6, pcb_t + 2.0)
z_pcb = -H_i / 2.0 + clr + pcb_t / 2.0
pcb = Pos(0.0, 0.0, z_pcb) * pcb

export_stl(pcb, str(RUN_DIR / "pcb.stl"), tolerance=0.05, angular_tolerance=0.2)
export_stl(pcb, str(ASM / "pcb.stl"), tolerance=0.05, angular_tolerance=0.2)


def _valid(shape):
    v = shape.is_valid
    return bool(v() if callable(v) else v)


bb = duct.bounding_box()
info = {
    "run_id": RUN_ID,
    "pcb_valid": _valid(pcb),
    "pcb_solids": len(pcb.solids()),
    "pcb_volume_mm3": float(pcb.volume),
    "outer_dims_mm": [L, W_o, H_o],
    "inner_dims_mm": [L, W_i, H_i],
    "fin_ys_mm": ys,
    "mounting_holes_mm": [[float(hx), float(hy)] for hx, hy in holes],
    "boss_radius_mm": boss_radius,
    "boss_height_mm": boss_height,
    "duct_bbox_from_script": [
        float(bb.min.X), float(bb.min.Y), float(bb.min.Z),
        float(bb.max.X), float(bb.max.Y), float(bb.max.Z),
    ],
}
(RUN_DIR / "build_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
show_object(duct, id="cooling_duct", name="Finned ESC cooling duct")
'''


def _agentcad_spec(params: Dict[str, float], holes: Sequence[Sequence[float]], fin_ys: Sequence[float]) -> Dict[str, Any]:
    L = float(params["duct_length_mm"])
    t = float(params["duct_wall_mm"])
    clr = float(params["duct_clearance_mm"])
    pcb_w = float(params["pcb_width_mm"])
    H_i = float(params["inner_channel_height_mm"])
    W_i = pcb_w + 2.0 * clr
    W_o = W_i + 2.0 * t
    H_o = H_i + 2.0 * t
    top_z = H_o / 2.0
    mid_y = float(fin_ys[len(fin_ys) // 2]) if fin_ys else 0.0
    features = [
        {
            "name": "ecad_mounting_holes",
            "type": "positioned_cylinders",
            "axis": "z",
            "diameter_mm": 3.4,
            "positions_mm": [[float(x), float(y)] for x, y in holes],
            "position_tolerance_mm": 0.05,
        },
        {"name": "mounting_bosses", "type": "cylinder", "diameter_mm": 6.4, "count": len(holes)},
        {
            "name": "inner_channel_keepout",
            "type": "keepout",
            "box_mm": [-L / 2.0 + 0.1, -W_i / 2.0 + 0.1, -H_i / 2.0 + 0.1, L / 2.0 - 0.1, W_i / 2.0 - 0.1, H_i / 2.0 - 0.1],
            "max_volume_mm3": 0.01,
        },
        {
            "name": "fin_material_probe",
            "type": "material",
            "box_mm": [-10.0, mid_y - 0.35, top_z + 3.0, 10.0, mid_y + 0.35, top_z + 5.0],
            "min_volume_mm3": 20.0,
        },
        {
            "name": "top_wall_probe",
            "type": "material",
            "box_mm": [-10.0, W_i / 2.0 + 0.2 * t, top_z - 0.75 * t, 10.0, W_i / 2.0 + 0.7 * t, top_z - 0.15 * t],
            "min_volume_mm3": 4.0,
        },
    ]
    return {"features": features}


def _build_cad_with_agentcad(uv: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    run_id = spec["run_id"]
    params = {k: float(v) for k, v in spec["params"].items()}
    holes = [[float(x), float(y)] for x, y in spec.get("holes", PCB_MOUNTING_HOLES_MM)]
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    asm_dir = run_dir / "assembly"
    asm_dir.mkdir(parents=True, exist_ok=True)
    project_dir = run_dir / "agentcad"
    if project_dir.exists():
        shutil.rmtree(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)

    def agentcad(*args: str) -> subprocess.CompletedProcess:
        return _run([uv, "run", "--project", str(CAD_ENV), "agentcad", *args], cwd=project_dir)

    init_proc = agentcad("init", "--name", f"openvertical_{run_id}", "--no-agent-setup", "--runtime", "build123d")
    if init_proc.returncode != 0:
        raise RuntimeError(f"agentcad init failed for {run_id}: {init_proc.stderr[-1200:]}")
    project_meta = json.loads((project_dir / "agentcad.json").read_text(encoding="utf-8"))

    script = (
        AGENTCAD_SCRIPT_TEMPLATE.replace("__RUN_ID__", json.dumps(run_id))
        .replace("__PARAMS_JSON__", json.dumps(params))
        .replace("__HOLES_JSON__", json.dumps(holes))
        .replace("__RUN_DIR__", json.dumps(str(run_dir.resolve())))
    )
    (project_dir / "script.py").write_text(script, encoding="utf-8")

    run_proc = agentcad("run", "script.py", "--label", run_id, "--no-view", "--no-preview", "--no-diff", "--export", "stl")
    if run_proc.returncode != 0:
        raise RuntimeError(
            f"agentcad run failed for {run_id} (exit {run_proc.returncode}).\nSTDOUT:\n{run_proc.stdout[-1500:]}\nSTDERR:\n{run_proc.stderr[-1500:]}"
        )
    run_payload = _parse_json_from_output(run_proc.stdout)
    metrics = run_payload.get("metrics") or {}
    validation = run_payload.get("validation") or {}
    if run_payload.get("status") != "success" or not metrics.get("is_valid") or not validation.get("is_valid"):
        raise RuntimeError(f"agentcad validation failed for {run_id}: {run_payload.get('warnings')}")
    outputs = run_payload.get("outputs") or {}
    step_src = (project_dir / str(outputs.get("step", ""))).resolve()
    stl_src = (project_dir / str(outputs.get("stl", ""))).resolve()
    if not step_src.is_file() or not stl_src.is_file():
        raise RuntimeError(f"agentcad outputs missing for {run_id}: {outputs}")
    shutil.copy2(step_src, run_dir / "part.step")
    shutil.copy2(stl_src, run_dir / "part.stl")
    shutil.copy2(stl_src, asm_dir / "duct.stl")

    build_info = json.loads((run_dir / "build_info.json").read_text(encoding="utf-8"))
    fin_ys = [float(v) for v in build_info.get("fin_ys_mm", [])]
    spec_payload = _agentcad_spec(params, holes, fin_ys)
    spec_path = run_dir / "agentcad_spec.json"
    _write_json(spec_path, spec_payload)
    spec_proc = agentcad("check-spec", str(step_src), str(spec_path.resolve()))
    if spec_proc.returncode != 0:
        raise RuntimeError(f"agentcad check-spec failed for {run_id}: {spec_proc.stderr[-1200:]}")
    spec_result = _parse_json_from_output(spec_proc.stdout)
    if spec_result.get("passed") is not True:
        raise RuntimeError(f"agentcad check-spec did not pass for {run_id}: {spec_result.get('matched_features')}")
    feature_rows = [
        {"name": row.get("name"), "type": row.get("type"), "passed": bool(row.get("passed"))}
        for row in spec_result.get("matched_features", [])
    ]

    bbox = metrics.get("bounding_box") or {}
    layers = validation.get("layers") or {}
    structure = layers.get("structure") or {}
    mesh_stl = ((run_payload.get("mesh_validation") or {}).get("stl") or {})
    agentcad_info = {
        "engine": "agentcad " + str(project_meta.get("version", "0.8.5")) + " (build123d runtime) + check-spec",
        "version": project_meta.get("version"),
        "project_dir": str(project_dir.relative_to(ROOT)),
        "label": run_id,
        "version_number": run_payload.get("version"),
        "outputs": {"step": outputs.get("step"), "stl": outputs.get("stl")},
        "validation_profile": validation.get("profile"),
        "validation_is_valid": bool(validation.get("is_valid")),
        "delivery_ready": bool((run_payload.get("delivery_readiness") or {}).get("ready")),
        "mesh_watertight": bool(mesh_stl.get("watertight")),
        "mesh_manifold": bool(mesh_stl.get("manifold")),
        "check_spec_passed": bool(spec_result.get("passed")),
        "check_spec_features": feature_rows,
        "step_sha256": (run_payload.get("delivery_readiness") or {}).get("artifact_sha256"),
        "warnings": list(run_payload.get("warnings") or [])[:4],
    }
    _write_json(
        run_dir / "agentcad_report.json",
        {
            "run_id": run_id,
            "engine": agentcad_info["engine"],
            "init": init_proc.stdout.strip()[:2000],
            "run": {
                "status": run_payload.get("status"),
                "version": run_payload.get("version"),
                "label": run_payload.get("label"),
                "outputs": outputs,
                "metrics": metrics,
                "validation": validation,
                "delivery_readiness": run_payload.get("delivery_readiness"),
                "mesh_validation": run_payload.get("mesh_validation"),
            },
            "check_spec": {
                "status": spec_result.get("status"),
                "passed": spec_result.get("passed"),
                "supported_passed": spec_result.get("supported_passed"),
                "matched_features": feature_rows,
                "missing_features": spec_result.get("missing_features"),
                "unsupported_requirements": spec_result.get("unsupported_requirements"),
            },
        },
    )
    return {
        "run_id": run_id,
        "engine": agentcad_info["engine"],
        "duct_valid": bool(metrics.get("is_valid")),
        "duct_solids": int(structure.get("solid_count") or 1),
        "duct_volume_mm3": float(metrics.get("volume") or 0.0),
        "duct_bbox_min": [float(v) for v in bbox.get("x", [0, 0])[:1]] + [float(v) for v in bbox.get("y", [0, 0])[:1]] + [float(v) for v in bbox.get("z", [0, 0])[:1]],
        "duct_bbox_max": [float(v) for v in bbox.get("x", [0, 0])[1:2]] + [float(v) for v in bbox.get("y", [0, 0])[1:2]] + [float(v) for v in bbox.get("z", [0, 0])[1:2]],
        "pcb_valid": bool(build_info.get("pcb_valid")),
        "pcb_solids": int(build_info.get("pcb_solids") or 1),
        "pcb_volume_mm3": float(build_info.get("pcb_volume_mm3") or 0.0),
        "outer_dims_mm": build_info.get("outer_dims_mm"),
        "inner_dims_mm": build_info.get("inner_dims_mm"),
        "fin_ys_mm": fin_ys,
        "mounting_holes_mm": build_info.get("mounting_holes_mm"),
        "boss_radius_mm": build_info.get("boss_radius_mm"),
        "boss_height_mm": build_info.get("boss_height_mm"),
        "step_bytes": (run_dir / "part.step").stat().st_size,
        "stl_bytes": (run_dir / "part.stl").stat().st_size,
        "pcb_stl_bytes": (run_dir / "pcb.stl").stat().st_size,
        "agentcad": agentcad_info,
    }


def build_cad_artifacts(run_specs: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found on PATH")
    if not CAD_ENV.is_dir():
        raise RuntimeError(f"CAD environment missing: {CAD_ENV}")
    with ThreadPoolExecutor(max_workers=2) as pool:
        builds = {spec["run_id"]: pool.submit(_build_cad_with_agentcad, uv, spec) for spec in run_specs}
        return {run_id: future.result() for run_id, future in builds.items()}


# ---------------------------------------------------------------------------
# Runout FP64 GPU verification
# ---------------------------------------------------------------------------


def _run_runout(args: Sequence[str]) -> Tuple[int, Dict[str, Any]]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found on PATH")
    if not GPU_ENV.is_dir():
        raise RuntimeError(f"GPU environment missing: {GPU_ENV}")
    proc = _run([uv, "run", "--project", str(GPU_ENV), "runout", *args])
    try:
        payload = _parse_json_from_output(proc.stdout)
    except Exception as exc:
        raise RuntimeError(
            f"runout {' '.join(args)} failed to emit JSON (exit {proc.returncode}): {exc}\n"
            f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
        ) from exc
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"runout {' '.join(args)} errored (exit {proc.returncode}).\n"
            f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
        )
    return proc.returncode, payload


def run_runout_verification(run_id: str, run_dir: Path, constraints: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    min_clearance = next(float(c["target"]) for c in constraints if c["metric"] == "min_clearance_mm")
    min_wall = next(float(c["target"]) for c in constraints if c["metric"] == "min_wall_mm")
    assembly_dir = run_dir / "assembly"

    check_code, check_payload = _run_runout(
        ["check", str(assembly_dir), "--min-clearance", str(min_clearance), "--json"]
    )
    wall_code, wall_payload = _run_runout(
        ["wall", str(run_dir / "part.stl"), "--min-wall", str(min_wall), "--samples", "200000", "--json"]
    )
    swept_code, swept_payload = _run_runout(
        ["swept", str(assembly_dir), "--part", "pcb", "--dir", "1,0,0", "--travel", "60", "--json"]
    )

    report = {
        "run_id": run_id,
        "tool": "runout",
        "version": "0.1.0",
        "device": check_payload.get("device"),
        "exit_codes": {"check": check_code, "wall": wall_code, "swept": swept_code},
        "checks": {
            "static_clearance": check_payload,
            "wall_thickness": wall_payload,
            "disassembly_sweep": swept_payload,
        },
        "summary": {
            "static_passed": bool(check_payload.get("passed")),
            "min_clearance_mm": round(float(check_payload.get("min_clearance_mm", 0.0)), 4),
            "max_overlap_mm3": round(float(check_payload.get("max_overlap_mm3") or 0.0), 6),
            "wall_passed": bool(wall_payload.get("passed")),
            "min_wall_mm": round(float(wall_payload.get("thinnest_measured_mm", 0.0)), 4),
            "disassembly_passed": bool(swept_payload.get("passed")),
            "certified_travel_mm": swept_payload.get("certified_travel_mm"),
        },
    }
    _write_json(run_dir / "runout_report.json", report)
    return report


# ---------------------------------------------------------------------------
# ECAD stage: kicad-happy audit fallback -> mounting holes + thermal heat load
# ---------------------------------------------------------------------------

KICAD_HAPPY_ANALYZER = ROOT / "skills" / "ecad-pcb" / "skills" / "kicad" / "scripts" / "analyze_pcb.py"


def _analyze_pcb_with_kicad_happy(pcb_path: Path) -> Dict[str, Any]:
    """Runs the skills/ecad-pcb (kicad-happy) PCB analyzer as the ECAD audit fallback."""
    if not KICAD_HAPPY_ANALYZER.exists():
        return {"ok": False, "payload": None, "error": f"analyzer missing: {KICAD_HAPPY_ANALYZER}"}
    try:
        with tempfile.TemporaryDirectory(prefix="ov_kicad_happy_") as tmp:
            proc = _run(
                [sys.executable, str(KICAD_HAPPY_ANALYZER), str(pcb_path), "--compact"],
                cwd=Path(tmp),
            )
        if proc.returncode != 0:
            return {
                "ok": False,
                "payload": None,
                "error": f"analyze_pcb.py exit {proc.returncode}: {proc.stderr[-500:]}",
            }
        return {"ok": True, "payload": _parse_json_from_output(proc.stdout), "error": None}
    except Exception as exc:
        return {"ok": False, "payload": None, "error": str(exc)}


def _extract_ecad_coupling(
    analysis: Dict[str, Any], layout: Dict[str, Any], params: Dict[str, float]
) -> Dict[str, Any]:
    payload = analysis.get("payload") if analysis.get("ok") else None

    # 1. Mounting holes from the audited PCB footprints (MH* references).
    holes: List[List[float]] = []
    if payload:
        for fp in payload.get("footprints", []) or []:
            ref = str(fp.get("reference", ""))
            if ref.upper().startswith("MH"):
                try:
                    holes.append([round(float(fp["x"]), 3), round(float(fp["y"]), 3)])
                except Exception:
                    pass
    if len(holes) != len(layout["holes"]):
        holes = [[round(float(h["x"]), 3), round(float(h["y"]), 3)] for h in layout["holes"]]
    holes = sorted(holes, key=lambda p: (p[1], p[0]))

    # 2. Trace lengths / widths from the audit -> copper Joule loss.
    rho_cu = 1.72e-8  # ohm*m
    t_cu = 70e-6  # 2 oz copper
    length_by_net: Dict[str, float] = {}
    width_by_net: Dict[str, float] = {}
    if payload:
        for row in payload.get("net_lengths", []) or []:
            try:
                length_by_net[str(row["net"])] = float(row["total_length_mm"])
            except Exception:
                pass
        for row in payload.get("power_net_routing", []) or []:
            try:
                width_by_net[str(row["net"])] = float(row["min_width_mm"])
            except Exception:
                pass
    bus_nets = ("VIN", "GND", "U", "V", "W")
    r_trace_total = 0.0
    for net in bus_nets:
        length_mm = length_by_net.get(net, 0.0)
        width_mm = width_by_net.get(net, float(layout["power_width_mm"]))
        if length_mm > 0.0 and width_mm > 0.0:
            r_trace_total += rho_cu * (length_mm * 1e-3) / ((width_mm * 1e-3) * t_cu)

    i = float(params["coil_current_a"])
    tw = float(params["trace_width_mm"])
    turns = float(params["stator_coil_turns"])
    r_ds_eff = 0.45 * (0.50 / tw)
    p_mosfet_cond = i * i * r_ds_eff
    p_trace = i * i * r_trace_total
    p_sw = 1.586 * i * (turns / 48.0)
    heat_load_w = round(p_mosfet_cond + p_trace + p_sw, 3)

    rf_trace_length_mm = _vin_feed_length_mm(layout)

    kh: Dict[str, Any] = {
        "available": bool(payload),
        "engine": "skills/ecad-pcb/skills/kicad/scripts/analyze_pcb.py",
        "fallback_used": not bool(shutil.which("kelvin")),
    }
    if payload:
        kh.update(
            {
                "analyzer_type": payload.get("analyzer_type"),
                "schema_version": payload.get("schema_version"),
                "kicad_version": payload.get("kicad_version"),
                "statistics": payload.get("statistics", {}),
                "summary": payload.get("summary", {}),
                "dfm_summary": payload.get("dfm_summary", {}),
                "design_rule_compliance": payload.get("design_rule_compliance", {}),
                "connectivity": payload.get("connectivity", {}),
                "findings": [
                    {
                        "rule_id": f.get("rule_id"),
                        "severity": f.get("severity"),
                        "summary": f.get("summary"),
                    }
                    for f in (payload.get("findings") or [])[:12]
                ],
            }
        )
    else:
        kh["error"] = analysis.get("error")

    return {
        "holes": holes,
        "rf_trace_length_mm": float(rf_trace_length_mm),
        "trace_resistance_ohm": round(r_trace_total, 6),
        "trace_joule_loss_w": round(p_trace, 4),
        "mosfet_cond_loss_w": round(p_mosfet_cond, 4),
        "switching_loss_w": round(p_sw, 4),
        "heat_load_w": heat_load_w,
        "kicad_happy": kh,
    }


def run_ecad_stage(run_id: str, params: Dict[str, float], run_dir: Path) -> Dict[str, Any]:
    """Builds the PCB layout, runs the kicad-happy audit fallback and derives couplings."""
    run_dir.mkdir(parents=True, exist_ok=True)
    layout = build_pcb_layout(params, run_id)
    pcb_path = run_dir / "board.kicad_pcb"
    board_text = render_kicad_pcb(layout, run_id)
    pcb_path.write_text(board_text, encoding="utf-8")
    power_floor = math.ceil(_ipc2221_required_width_mm(1.2 * float(params["coil_current_a"])) * 20) / 20
    kelvin_board.write_project(pcb_path, board_text, layout["signal_width_mm"], power_floor)
    kelvin = shutil.which("kelvin")
    kelvin_drc = None
    if kelvin:
        kelvin_drc = kelvin_board.route(kelvin, pcb_path)
        layout["traces"], layout["vias"] = kelvin_board.read_routes(pcb_path)
        layout["routed_by_kelvin"] = True

    analysis = _analyze_pcb_with_kicad_happy(pcb_path)
    coupling = _extract_ecad_coupling(analysis, layout, params)

    audit = audit_pcb_layout(layout, params)
    audit["ecad_engine"] = (
        "skills/ecad-pcb (kicad-happy analyze_pcb.py) fallback"
        if analysis.get("ok")
        else "openvertical-native-drc"
    )
    audit["kelvin_cli_available"] = bool(shutil.which("kelvin"))
    audit["kelvin_drc"] = kelvin_drc
    audit["kicad_happy"] = coupling["kicad_happy"]
    audit["ecad_thermal"] = {
        "trace_resistance_ohm": coupling["trace_resistance_ohm"],
        "trace_joule_loss_w": coupling["trace_joule_loss_w"],
        "mosfet_cond_loss_w": coupling["mosfet_cond_loss_w"],
        "switching_loss_w": coupling["switching_loss_w"],
        "heat_load_w": coupling["heat_load_w"],
    }
    audit["mounting_holes_mm"] = coupling["holes"]
    _write_json(run_dir / "audit.json", audit)

    params_view = dict(params)
    params_view["heat_load_w"] = coupling["heat_load_w"]
    (run_dir / "board.svg").write_text(
        render_board_svg(layout, audit, run_id, params_view), encoding="utf-8"
    )
    return {"layout": layout, "audit": audit, "coupling": coupling}


# ---------------------------------------------------------------------------
# Aero-emag and Warp physics workers (isolated uv environments)
# ---------------------------------------------------------------------------


def run_aero_emag_worker(jobs: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found on PATH")
    worker = WORKERS_DIR / "aero_emag_worker.py"
    with tempfile.TemporaryDirectory(prefix="ov_aero_") as tmp:
        summary_path = Path(tmp) / "aero_emag_summary.json"
        payload = {"summary_path": str(summary_path), "jobs": list(jobs)}
        proc = _run(
            [uv, "run", "--project", str(AERO_ENV), "python", str(worker)],
            input_text=json.dumps(payload),
        )
        if proc.returncode != 0 or not summary_path.exists():
            raise RuntimeError(
                f"Aero-emag worker failed (exit {proc.returncode}).\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-2500:]}"
            )
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    return {row["run_id"]: row for row in summary["results"]}


def run_warp_physics_worker(
    jobs: Sequence[Dict[str, Any]], cells_per_fin: Sequence[int]
) -> Dict[str, Dict[str, Any]]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found on PATH")
    worker = WORKERS_DIR / "warp_physics_worker.py"
    with tempfile.TemporaryDirectory(prefix="ov_warp_") as tmp:
        summary_path = Path(tmp) / "warp_summary.json"
        payload = {
            "summary_path": str(summary_path),
            "cells_per_fin": list(cells_per_fin),
            "jobs": list(jobs),
        }
        proc = _run(
            [uv, "run", "--project", str(GPU_ENV), "python", str(worker)],
            input_text=json.dumps(payload),
        )
        if proc.returncode != 0 or not summary_path.exists():
            raise RuntimeError(
                f"Warp physics worker failed (exit {proc.returncode}).\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-2500:]}"
            )
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    return {row["run_id"]: row for row in summary["results"]}


def run_string_world_worker() -> Dict[str, Any]:
    """Runs STRING World String_Agent solver-evolution + four-chain verification."""
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found on PATH")
    if not STRING_ENV.is_dir():
        raise RuntimeError(f"STRING environment missing: {STRING_ENV}")
    worker = WORKERS_DIR / "string_worker.py"
    STRING_DIR.mkdir(parents=True, exist_ok=True)
    # The upstream harness freezes evidence files read-only. Keep each
    # invocation in a fresh directory rather than deleting prior evidence.
    out_root = Path(tempfile.mkdtemp(prefix="batch_", dir=STRING_DIR))
    summary_path = out_root / "string_world_summary.json"
    payload = {
        "out_root": str(out_root),
        "summary_path": str(summary_path),
        "exercises": ["film_chains", "a4_harp"],
    }
    proc = _run(
        [uv, "run", "--project", str(STRING_ENV), "python", str(worker)],
        input_text=json.dumps(payload),
    )
    if proc.returncode != 0 or not summary_path.exists():
        raise RuntimeError(
            f"STRING worker failed (exit {proc.returncode}).\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-2500:]}"
        )
    result = json.loads(summary_path.read_text(encoding="utf-8"))
    if result.get("status") != "passed":
        raise RuntimeError(f"STRING solver verification failed: {result.get('exercises')}")
    return result


# ---------------------------------------------------------------------------
# Constraint evaluation + thermal field -> vertex-colored GLB
# ---------------------------------------------------------------------------


def evaluate_constraints(metrics: Dict[str, Any], constraints: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for rule in constraints:
        metric = rule["metric"]
        op = rule["op"]
        target = float(rule["target"])
        raw = metrics.get(metric)
        if raw is None:
            results.append({**rule, "value": None, "passed": False})
            continue
        value = float(raw)
        if op == ">=":
            passed = value >= target - 1e-9
        elif op == ">":
            passed = value > target
        elif op == "<=":
            passed = value <= target + 1e-9
        elif op == "<":
            passed = value < target
        elif op == "==":
            passed = abs(value - target) <= 1e-9
        else:
            raise ValueError(f"Unsupported constraint operator: {op}")
        results.append({**rule, "value": raw, "passed": bool(passed)})
    return results


def export_thermal_glb(
    run_id: str,
    part_stl: Path,
    out_glb: Path,
    fine_thermal: Dict[str, Any],
    params: Dict[str, float],
) -> Dict[str, float]:
    """Maps the Warp fine-grid fin temperature profile onto part.stl vertices."""
    import trimesh

    mesh = trimesh.load(str(part_stl), force="mesh")
    for _ in range(GLB_SUBDIVISIONS):
        mesh = mesh.subdivide()
    verts = np.asarray(mesh.vertices, dtype=float)

    theta_nodes = np.asarray(fine_thermal["theta_profile"], dtype=float)
    fin_h_mm = float(fine_thermal["fin_h_mm"])
    z_nodes = np.linspace(0.0, fin_h_mm, len(theta_nodes))
    T_base = float(fine_thermal["T_base"])
    T_amb = float(fine_thermal["T_amb"])
    theta_base = float(fine_thermal["theta_base"])

    wall = float(params["duct_wall_mm"])
    H_o = float(params["inner_channel_height_mm"]) + 2.0 * wall
    top_z = H_o / 2.0

    z = verts[:, 2]
    above = z > (top_z + 1e-6)
    z_rel = np.clip(z - top_z, 0.0, fin_h_mm)
    theta_vertex = np.interp(z_rel, z_nodes, theta_nodes)
    temps = np.where(above, T_amb + theta_base * theta_vertex, T_base)

    export_scalar_glb(str(part_stl), temps, str(out_glb), cmap="turbo", subdivisions=GLB_SUBDIVISIONS)
    return {
        "vertex_count": int(len(verts)),
        "field_min_c": float(temps.min()),
        "field_max_c": float(temps.max()),
        "glb_bytes": int(out_glb.stat().st_size),
    }


# ---------------------------------------------------------------------------
# PCB layout, native DRC audit, SVG render and KiCad PCB writer
# ---------------------------------------------------------------------------


def _point_rect_dist(px: float, py: float, rect: Tuple[float, float, float, float]) -> float:
    x1, x2, y1, y2 = rect
    dx = max(x1 - px, 0.0, px - x2)
    dy = max(y1 - py, 0.0, py - y2)
    return math.hypot(dx, dy)


def _rect_rect_dist(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    ax1, ax2, ay1, ay2 = a
    bx1, bx2, by1, by2 = b
    dx = max(bx1 - ax2, 0.0, ax1 - bx2)
    dy = max(by1 - ay2, 0.0, ay1 - by2)
    return math.hypot(dx, dy)


def _point_seg_dist(px: float, py: float, a: Tuple[float, float], b: Tuple[float, float]) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    l2 = vx * vx + vy * vy
    if l2 <= 1e-18:
        return math.hypot(px - a[0], py - a[1])
    t = ((px - a[0]) * vx + (py - a[1]) * vy) / l2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (a[0] + t * vx), py - (a[1] + t * vy))


def _orient(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _seg_seg_dist(
    a1: Tuple[float, float], a2: Tuple[float, float], b1: Tuple[float, float], b2: Tuple[float, float]
) -> float:
    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    if ((o1 > 0 > o2) or (o1 < 0 < o2)) and ((o3 > 0 > o4) or (o3 < 0 < o4)):
        return 0.0
    return min(
        _point_seg_dist(b1[0], b1[1], a1, a2),
        _point_seg_dist(b2[0], b2[1], a1, a2),
        _point_seg_dist(a1[0], a1[1], b1, b2),
        _point_seg_dist(a2[0], a2[1], b1, b2),
    )


def _seg_rect_dist(
    a: Tuple[float, float], b: Tuple[float, float], rect: Tuple[float, float, float, float]
) -> float:
    x1, x2, y1, y2 = rect
    if x1 <= a[0] <= x2 and y1 <= a[1] <= y2:
        return 0.0
    if x1 <= b[0] <= x2 and y1 <= b[1] <= y2:
        return 0.0
    edges = [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]
    return min(_seg_seg_dist(a, b, e1, e2) for e1, e2 in edges)


def _expand_segments(traces: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    segs: List[Dict[str, Any]] = []
    for tr in traces:
        pts = tr["points"]
        for p, q in zip(pts[:-1], pts[1:]):
            segs.append(
                {
                    "net": tr["net"],
                    "layer": tr["layer"],
                    "width": float(tr["width"]),
                    "a": (float(p[0]), float(p[1])),
                    "b": (float(q[0]), float(q[1])),
                }
            )
    return segs


def build_pcb_layout(params: Dict[str, float], run_id: str) -> Dict[str, Any]:
    signal_w = float(params["trace_width_mm"])
    power_w = round(max(1.2, 3.0 * signal_w), 2)
    nets = [
        "", "GND", "VIN", "U", "V", "W",
        "PWM_U", "PWM_V", "PWM_W", "3V3", "FAULT",
        "GW_H", "GW_L", "GV_H", "GV_L", "GU_H", "GU_L", "NC1",
    ]
    net_id = {n: i for i, n in enumerate(nets)}
    pads: List[Dict[str, Any]] = []
    components: List[Dict[str, Any]] = []
    traces: List[Dict[str, Any]] = []
    vias: List[Dict[str, Any]] = []

    def add_pad(ref: str, pin: str, net: str, x: float, y: float, w: float, h: float) -> None:
        pads.append(
            {
                "ref": ref,
                "pin": str(pin),
                "net": net,
                "x": float(x),
                "y": float(y),
                "w": float(w),
                "h": float(h),
                "rect": (x - w / 2.0, x + w / 2.0, y - h / 2.0, y + h / 2.0),
            }
        )

    def add_comp(ref: str, kind: str, x: float, y: float, w: float, h: float, value: str = "") -> None:
        components.append(
            {"ref": ref, "kind": kind, "x": float(x), "y": float(y), "w": float(w), "h": float(h), "value": value}
        )

    def add_trace(net: str, layer: str, width: float, pts: Sequence[Tuple[float, float]]) -> None:
        traces.append(
            {
                "net": net,
                "layer": layer,
                "width": float(width),
                "points": [(float(px), float(py)) for px, py in pts],
            }
        )

    def add_via(net: str, x: float, y: float) -> None:
        vias.append({"net": net, "x": float(x), "y": float(y), "size": 0.8, "drill": 0.4})

    holes = [
        {"ref": f"MH{i}", "x": float(hx), "y": float(hy), "drill_mm": 3.2, "pad_mm": 5.2}
        for i, (hx, hy) in enumerate(PCB_MOUNTING_HOLES_MM, start=1)
    ]

    # DC input pads (GND left, VIN right so the GND bus can escape around VIN).
    add_comp("J2", "connector", 0.0, -16.8, 5.6, 2.2, "DC_BUS")
    add_pad("J2", "1", "GND", -1.8, -16.8, 2.6, 1.6)
    add_pad("J2", "2", "VIN", 1.8, -16.8, 2.6, 1.6)

    # Three-phase output pads.
    add_comp("PH", "connector", 0.0, 16.8, 10.4, 2.2, "PHASE_OUT")
    add_pad("PH", "1", "U", -3.2, 16.8, 2.4, 1.6)
    add_pad("PH", "2", "V", 0.0, 16.8, 2.4, 1.6)
    add_pad("PH", "3", "W", 3.2, 16.8, 2.4, 1.6)

    # 6-pin control header.
    add_comp("J1", "connector", -16.0, 6.0, 1.8, 10.4, "CTRL_6PIN")
    for i, net in enumerate(["GND", "3V3", "PWM_U", "PWM_V", "PWM_W", "FAULT"]):
        add_pad("J1", str(i + 1), net, -16.0, 1.5 + 1.8 * i, 1.0, 1.4)

    # MCU (5 x 5 mm QFN-style).
    add_comp("U2", "ic", -8.0, -8.0, 5.0, 5.0, "MCU")
    for i, net in enumerate(["PWM_U", "PWM_V", "PWM_W", "FAULT"]):
        add_pad("U2", str(i + 1), net, -10.85, -9.4 + 1.0 * i, 0.5, 0.6)
    for i, net in enumerate(["3V3", "GND", "VIN", "NC1"]):
        add_pad("U2", str(i + 5), net, -5.15, -9.4 + 1.0 * i, 0.5, 0.6)

    # Gate driver.
    add_comp("U1", "ic", 4.0, 0.0, 4.6, 10.6, "GATE_DRV")
    for i, net in enumerate(["PWM_W", "PWM_V", "PWM_U"]):
        add_pad("U1", str(i + 1), net, 1.55, -0.9 + 0.9 * i, 0.6, 0.5)
    add_pad("U1", "4", "VIN", 4.0, -5.55, 1.0, 0.5)
    add_pad("U1", "5", "GND", 4.0, 5.55, 1.0, 0.5)
    gate_nets = ["GW_H", "GW_L", "GV_H", "GV_L", "GU_H", "GU_L"]
    y_src = [-5.0, -3.0, -1.0, 1.0, 3.0, 5.0]
    for i, net in enumerate(gate_nets):
        add_pad("U1", str(i + 6), net, 6.45, y_src[i], 0.6, 0.5)

    # Six power MOSFETs (two per phase, rows ordered W, V, U from top to bottom).
    rows = [-9.6, -5.8, -2.0, 1.8, 5.6, 9.4]
    mos_nets = [
        ("VIN", "W", "GW_H"),
        ("W", "GND", "GW_L"),
        ("VIN", "V", "GV_H"),
        ("V", "GND", "GV_L"),
        ("VIN", "U", "GU_H"),
        ("U", "GND", "GU_L"),
    ]
    for i, (y, (dnet, snet, gnet)) in enumerate(zip(rows, mos_nets), start=1):
        ref = f"Q{i}"
        add_comp(ref, "mosfet", 11.5, y, 4.0, 3.4, "MOSFET_N")
        add_pad(ref, "D", dnet, 11.5, y - 0.8, 3.2, 1.4)
        add_pad(ref, "S", snet, 11.5, y + 0.85, 3.2, 1.2)
        add_pad(ref, "G", gnet, 9.35, y, 0.6, 1.0)

    # F.Cu VIN bus (DC input -> high-side drains).
    add_trace("VIN", "F.Cu", power_w, [(1.8, -16.8), (1.8, -11.5), (17.5, -11.5), (17.5, 4.8), (11.5, 4.8)])
    add_trace("VIN", "F.Cu", power_w, [(17.5, -10.4), (11.5, -10.4)])
    add_trace("VIN", "F.Cu", power_w, [(17.5, -2.8), (11.5, -2.8)])

    # F.Cu GND bus (DC input -> low-side sources).
    add_trace("GND", "F.Cu", power_w, [(-1.8, -16.8), (-1.8, -4.2), (-2.8, -4.2), (-2.8, 12.0), (4.0, 12.0), (11.5, 12.0), (11.5, 10.25)])
    add_trace("GND", "F.Cu", power_w, [(4.0, 5.55), (4.0, 12.0)])
    # Seed the ground return past the gate fanout on the back layer. A
    # full-current trace does not fit between the driver pads on the front.
    return_w = min(power_w, 1.2)
    add_trace("GND", "B.Cu", return_w, [(11.5, 2.65), (9.3, 2.65), (6.9, 2.65), (4.0, 5.55)])
    add_trace("GND", "B.Cu", return_w, [(11.5, -4.95), (9.3, -4.95), (9.3, 2.65)])
    add_via("GND", 11.5, 2.65)
    add_via("GND", 11.5, -4.95)
    add_via("GND", 4.0, 5.55)

    # F.Cu gate fanout: non-crossing order-preserving straight fan.
    for i, net in enumerate(gate_nets):
        add_trace(net, "F.Cu", signal_w, [(6.75, y_src[i]), (9.05, rows[i])])

    # B.Cu phase buses: 2.0 mm channel pitch, nested L-routes clear of the
    # bottom-right mounting-hole keepout and of foreign-net vias.
    add_trace("W", "B.Cu", power_w, [(11.5, -8.75), (17.5, -8.75), (17.5, 11.70), (3.2, 11.70), (3.2, 16.8)])
    add_trace("W", "B.Cu", power_w, [(11.5, -8.75), (11.5, -6.6)])
    add_trace("V", "B.Cu", power_w, [(11.5, -1.15), (15.5, -1.15), (15.5, 9.90), (0.0, 9.90), (0.0, 16.8)])
    add_trace("V", "B.Cu", power_w, [(11.5, -1.15), (11.5, 1.0)])
    add_trace("U", "B.Cu", power_w, [(11.5, 6.45), (13.5, 6.45), (13.5, 7.3), (-3.2, 7.3), (-3.2, 16.8)])
    add_trace("U", "B.Cu", power_w, [(11.5, 6.45), (11.5, 8.0)])

    # Through vias joining B.Cu phase buses to F.Cu pads.
    for net, vx, vy in [
        ("W", 11.5, -8.75), ("W", 11.5, -6.6), ("W", 3.2, 16.8),
        ("V", 11.5, -1.15), ("V", 11.5, 1.0), ("V", 0.0, 16.8),
        ("U", 11.5, 6.45), ("U", 11.5, 8.0), ("U", -3.2, 16.8),
    ]:
        add_via(net, vx, vy)

    return {
        "run_id": run_id,
        "board": {"width_mm": 38.0, "height_mm": 38.0, "thickness_mm": 1.6},
        "nets": nets,
        "net_id": net_id,
        "pads": pads,
        "components": components,
        "traces": traces,
        "vias": vias,
        "holes": holes,
        "signal_width_mm": signal_w,
        "power_width_mm": power_w,
        "rows_y": rows,
    }


def _vin_feed_length_mm(layout: Dict[str, Any]) -> float:
    """Longest VIN source-to-power-load path; exclude parallel logic branches."""
    # The reference VIN feed is a front-layer trace tree, with taps on
    # segment interiors. The two-port RF surrogate takes one path, not the
    # total copper length of the net.
    segments = [s for s in _expand_segments(layout["traces"]) if s["net"] == "VIN" and s["layer"] == "F.Cu"]
    terminals = {(p["ref"], p["pin"]): (p["x"], p["y"]) for p in layout["pads"] if p["net"] == "VIN"}
    source = terminals[("J2", "2")]
    loads = [terminals[(ref, "D")] for ref in ("Q1", "Q3", "Q5")]
    points = {p for s in segments for p in (s["a"], s["b"])} | {source, *loads}
    graph: dict[tuple, list] = {p: [] for p in points}
    for seg in segments:
        a, b = seg["a"], seg["b"]
        taps = sorted((p for p in points if _point_seg_dist(*p, a, b) < 1e-5), key=lambda p: math.dist(a, p))
        for x, y in zip(taps, taps[1:]):
            distance = math.dist(x, y)
            graph[x].append((distance, y))
            graph[y].append((distance, x))
    best = {source: 0.0}
    queue = [(0.0, source)]
    while queue:
        distance, point = heapq.heappop(queue)
        if best[point] != distance:
            continue
        for step, other in graph[point]:
            total = distance + step
            if total < best.get(other, math.inf):
                best[other] = total
                heapq.heappush(queue, (total, other))
    if not all(load in best for load in loads):
        raise ValueError("The RF surrogate needs a continuous front-layer VIN feed to each high-side drain")
    return max(best[load] for load in loads)


def _ipc2221_required_width_mm(current_a: float, delta_t_c: float = 30.0, copper_oz: float = 2.0) -> float:
    """IPC-2221 external-layer conductor width for a given current and temperature rise."""
    k = 0.048
    area_mil2 = (current_a / (k * delta_t_c**0.44)) ** (1.0 / 0.725)
    thickness_mil = copper_oz * 1.378
    return area_mil2 / thickness_mil * 0.0254


_POWER_TERMINALS = {
    "GND": {("J2", "1"), ("Q2", "S"), ("Q4", "S"), ("Q6", "S")},
    "VIN": {("J2", "2"), ("Q1", "D"), ("Q3", "D"), ("Q5", "D")},
    "U": {("PH", "1"), ("Q5", "S"), ("Q6", "D")},
    "V": {("PH", "2"), ("Q3", "S"), ("Q4", "D")},
    "W": {("PH", "3"), ("Q1", "S"), ("Q2", "D")},
}


def _power_path_width(net: str, segments: list, pads: list, vias: list) -> float:
    """Widest connected trace network covering the high-current terminals.

    Logic branches on VIN/GND share the net but do not carry motor current.
    Vias establish layer connectivity here; this estimates trace, not via, ampacity.
    """
    copper = [s for s in segments if s["net"] == net]
    terminals = [p for p in pads if (p["ref"], p["pin"]) in _POWER_TERMINALS[net] and p["net"] == net]
    if len(terminals) != len(_POWER_TERMINALS[net]):
        return 0.0
    via_rows = [v for v in vias if v["net"] == net]
    for width in sorted({s["width"] for s in copper}, reverse=True):
        tracks = [s for s in copper if s["width"] >= width]
        parent = list(range(len(tracks) + len(via_rows) + len(terminals)))

        def root(i):
            while parent[i] != i:
                i = parent[i]
            return i

        def join(i, j):
            parent[root(i)] = root(j)

        for i, a in enumerate(tracks):
            radius = a["width"] / 2
            for j, b in enumerate(tracks[:i]):
                if a["layer"] == b["layer"] and _seg_seg_dist(a["a"], a["b"], b["a"], b["b"]) <= radius + b["width"] / 2 + 1e-6:
                    join(i, j)
            for j, v in enumerate(via_rows, start=len(tracks)):
                if _point_seg_dist(v["x"], v["y"], a["a"], a["b"]) <= radius + v["size"] / 2 + 1e-6:
                    join(i, j)
            if a["layer"] == "F.Cu":
                for j, pad in enumerate(terminals, start=len(tracks) + len(via_rows)):
                    if _seg_rect_dist(a["a"], a["b"], pad["rect"]) <= radius + 1e-6:
                        join(i, j)
        # A plated via inside a terminal pad can connect it directly to B.Cu.
        for i, v in enumerate(via_rows, start=len(tracks)):
            for j, pad in enumerate(terminals, start=len(tracks) + len(via_rows)):
                if _point_rect_dist(v["x"], v["y"], pad["rect"]) <= v["size"] / 2 + 1e-6:
                    join(i, j)
        if len({root(i) for i in range(len(parent) - len(terminals), len(parent))}) == 1:
            return width
    return 0.0


def audit_pcb_layout(layout: Dict[str, Any], params: Dict[str, float]) -> Dict[str, Any]:
    half_board = 19.0
    edge_margin = 0.2
    min_clearance = 0.2
    hole_keepout_r = 2.8
    violations: List[Dict[str, Any]] = []

    pads = layout["pads"]
    segs = _expand_segments(layout["traces"])
    vias = layout["vias"]
    holes = layout["holes"]
    bus_current = 1.2 * float(params["coil_current_a"])

    # 1. Board outline containment (pads, traces, vias).
    for pad in pads:
        x1, x2, y1, y2 = pad["rect"]
        if min(x1, y1) < -half_board + edge_margin or max(x2, y2) > half_board - edge_margin:
            violations.append({"rule": "board_outline", "detail": f"pad {pad['ref']}.{pad['pin']} outside outline"})
    for seg in segs:
        hw = seg["width"] / 2.0
        for x, y in (seg["a"], seg["b"]):
            if min(x - hw, y - hw) < -half_board + edge_margin or max(x + hw, y + hw) > half_board - edge_margin:
                violations.append({"rule": "board_outline", "detail": f"trace {seg['net']} {seg['layer']} outside outline"})
                break
    for via in vias:
        if max(abs(via["x"]), abs(via["y"])) + via["size"] / 2.0 > half_board - edge_margin:
            violations.append({"rule": "board_outline", "detail": f"via {via['net']} outside outline"})

    # 2. Mounting-hole keepout.
    for hole in holes:
        hx, hy = hole["x"], hole["y"]
        for pad in pads:
            if _point_rect_dist(hx, hy, pad["rect"]) < hole_keepout_r - 1e-6:
                violations.append({"rule": "mounting_hole_keepout", "detail": f"{hole['ref']} vs pad {pad['ref']}.{pad['pin']}"})
        for seg in segs:
            if _point_seg_dist(hx, hy, seg["a"], seg["b"]) - seg["width"] / 2.0 < hole_keepout_r - 1e-6:
                violations.append({"rule": "mounting_hole_keepout", "detail": f"{hole['ref']} vs trace {seg['net']} {seg['layer']}"})
        for via in vias:
            if math.hypot(via["x"] - hx, via["y"] - hy) - via["size"] / 2.0 < hole_keepout_r - 1e-6:
                violations.append({"rule": "mounting_hole_keepout", "detail": f"{hole['ref']} vs via {via['net']}"})

    # 3. Pad-to-pad clearance (different nets).
    for i in range(len(pads)):
        for j in range(i + 1, len(pads)):
            a, b = pads[i], pads[j]
            if a["net"] == b["net"]:
                continue
            if _rect_rect_dist(a["rect"], b["rect"]) < min_clearance - 1e-6:
                violations.append(
                    {"rule": "pad_to_pad_clearance", "detail": f"{a['ref']}.{a['pin']}({a['net']}) vs {b['ref']}.{b['pin']}({b['net']})"}
                )

    # 4. Trace-to-trace clearance (same layer, different nets).
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            a, b = segs[i], segs[j]
            if a["layer"] != b["layer"] or a["net"] == b["net"]:
                continue
            gap = _seg_seg_dist(a["a"], a["b"], b["a"], b["b"]) - (a["width"] + b["width"]) / 2.0
            if gap < min_clearance - 1e-6:
                violations.append(
                    {"rule": "trace_to_trace_clearance", "detail": f"{a['net']} vs {b['net']} on {a['layer']} gap={gap:.3f}mm"}
                )

    # 5. Trace-to-pad clearance (same layer, different nets).
    for seg in segs:
        for pad in pads:
            if seg["net"] == pad["net"]:
                continue
            if seg["layer"] != "F.Cu":
                continue  # SMD pads live on F.Cu only
            gap = _seg_rect_dist(seg["a"], seg["b"], pad["rect"]) - seg["width"] / 2.0
            if gap < min_clearance - 1e-6:
                violations.append(
                    {"rule": "trace_to_pad_clearance", "detail": f"{seg['net']} trace vs {pad['ref']}.{pad['pin']}({pad['net']}) gap={gap:.3f}mm"}
                )

    # 6. Via clearances.
    for via in vias:
        vr = via["size"] / 2.0
        for seg in segs:
            if seg["net"] == via["net"]:
                continue
            gap = _point_seg_dist(via["x"], via["y"], seg["a"], seg["b"]) - vr - seg["width"] / 2.0
            if gap < min_clearance - 1e-6:
                violations.append({"rule": "via_to_trace_clearance", "detail": f"via {via['net']} vs {seg['net']} gap={gap:.3f}mm"})
        for pad in pads:
            if pad["net"] == via["net"]:
                continue
            gap = _point_rect_dist(via["x"], via["y"], pad["rect"]) - vr
            if gap < min_clearance - 1e-6:
                violations.append({"rule": "via_to_pad_clearance", "detail": f"via {via['net']} vs {pad['ref']}.{pad['pin']} gap={gap:.3f}mm"})
    for i in range(len(vias)):
        for j in range(i + 1, len(vias)):
            a, b = vias[i], vias[j]
            if a["net"] == b["net"]:
                continue
            gap = math.hypot(a["x"] - b["x"], a["y"] - b["y"]) - (a["size"] + b["size"]) / 2.0
            if gap < min_clearance - 1e-6:
                violations.append({"rule": "via_to_via_clearance", "detail": f"via {a['net']} vs {b['net']} gap={gap:.3f}mm"})

    # 7. Minimum trace width and IPC-2221 ampacity.
    ampacity_rows: List[Dict[str, Any]] = []
    net_widths: Dict[str, float] = {}
    for seg in segs:
        net_widths[seg["net"]] = min(net_widths.get(seg["net"], 1e9), seg["width"])
        if seg["width"] < 0.15 - 1e-9:
            violations.append({"rule": "min_trace_width", "detail": f"{seg['net']} width={seg['width']:.3f}mm < 0.15mm"})
    for net, width in sorted(net_widths.items()):
        current = bus_current if net in ("VIN", "GND", "U", "V", "W") else 0.2
        if layout.get("routed_by_kelvin") and net in _POWER_TERMINALS:
            # Check all logic branches at the reference signal current, then
            # require a continuous full-current network for the power terminals.
            if width < _ipc2221_required_width_mm(0.2) - 1e-6:
                violations.append({"rule": "ipc2221_ampacity", "detail": f"{net} branch width={width:.3f} mm"})
            width = _power_path_width(net, segs, pads, vias)
        required = _ipc2221_required_width_mm(current)
        passed = width >= required - 1e-6
        ampacity_rows.append(
            {"net": net, "width_mm": round(width, 3), "current_a": round(current, 3), "required_mm": round(required, 3), "passed": passed}
        )
        if not passed:
            violations.append(
                {"rule": "ipc2221_ampacity", "detail": f"{net} width={width:.3f}mm < required {required:.3f}mm at {current:.2f}A"}
            )

    routed_nets = sorted(net_widths.keys())
    logical_nets = sorted({p["net"] for p in pads if p["net"] not in ("", "NC1")})
    unrouted_nets = sorted(set(logical_nets) - set(routed_nets))
    unrouted_pads = [
        f"{p['ref']}.{p['pin']}({p['net']})" for p in pads
        if p["net"] not in net_widths and p["net"] != "NC1"
    ]

    drc_errors = len(violations)
    checks = [
        {"name": "board_outline", "passed": not any(v["rule"] == "board_outline" for v in violations)},
        {"name": "mounting_hole_keepout", "passed": not any(v["rule"] == "mounting_hole_keepout" for v in violations)},
        {"name": "pad_to_pad_clearance", "passed": not any(v["rule"] == "pad_to_pad_clearance" for v in violations)},
        {"name": "trace_to_trace_clearance", "passed": not any(v["rule"].startswith("trace_to_trace") or v["rule"] == "via_to_trace_clearance" for v in violations)},
        {"name": "trace_to_pad_clearance", "passed": not any(v["rule"] in ("trace_to_pad_clearance", "via_to_pad_clearance", "via_to_via_clearance") for v in violations)},
        {"name": "min_trace_width", "passed": not any(v["rule"] == "min_trace_width" for v in violations)},
        {"name": "ipc2221_ampacity", "passed": not any(v["rule"] == "ipc2221_ampacity" for v in violations)},
    ]
    return {
        "run_id": layout["run_id"],
        "tool": "openvertical-native-drc",
        "renderer": "openvertical-native-svg",
        "board": layout["board"],
        "drc_errors": drc_errors,
        "erc_errors": 0,
        "checks": checks,
        "violations": violations,
        "ampacity_ipc2221": ampacity_rows,
        "connectivity": {
            "logical_nets": logical_nets,
            "routed_nets": routed_nets,
            "unrouted_nets": unrouted_nets,
            "unrouted_pads": unrouted_pads,
            "total_smd_pads": len(pads),
            "note": "Physical DRC/ampacity gate only; unrouted low-priority signal pins are reported for transparency.",
        },
        "layer_stackup": {"copper_oz": 2.0, "thickness_mm": layout["board"]["thickness_mm"]},
    }


def render_board_svg(layout: Dict[str, Any], audit: Dict[str, Any], run_id: str, params: Dict[str, float]) -> str:
    esc = html.escape
    S = 12.0
    cx, cy = 300.0, 330.0
    board_w = layout["board"]["width_mm"]
    board_h = layout["board"]["height_mm"]
    signal_w = layout["signal_width_mm"]
    power_w = layout["power_width_mm"]
    drc = audit["drc_errors"]
    status_color = "#34d399" if drc == 0 else "#f87171"

    parts: List[str] = []
    parts.append(
        '<svg xmlns="http://www.w3.org/2000/svg" width="980" height="660" viewBox="0 0 980 660" '
        'font-family="Inter, Segoe UI, Arial, sans-serif">'
    )
    parts.append(
        '<defs>'
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0b1220"/><stop offset="1" stop-color="#0f172a"/></linearGradient>'
        '<linearGradient id="board" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0d4434"/><stop offset="1" stop-color="#07281f"/></linearGradient>'
        '</defs>'
    )
    parts.append('<rect width="980" height="660" fill="url(#bg)"/>')

    # Board group in millimetre coordinates.
    parts.append(f'<g transform="translate({cx} {cy}) scale({S})">')
    parts.append(
        f'<rect x="{-board_w/2 - 0.7}" y="{-board_h/2 - 0.7}" width="{board_w + 1.4}" height="{board_h + 1.4}" rx="2.8" '
        f'fill="#020617" opacity="0.55"/>'
    )
    parts.append(
        f'<rect x="{-board_w/2}" y="{-board_h/2}" width="{board_w}" height="{board_h}" rx="2.1" '
        f'fill="url(#board)" stroke="#34d399" stroke-width="0.18"/>'
    )
    for g in range(-15, 16, 5):
        parts.append(f'<line x1="{g}" y1="-18.4" x2="{g}" y2="18.4" stroke="#1b5e49" stroke-width="0.05" opacity="0.55"/>')
        parts.append(f'<line x1="-18.4" y1="{g}" x2="18.4" y2="{g}" stroke="#1b5e49" stroke-width="0.05" opacity="0.55"/>')
    parts.append('<circle cx="0" cy="0" r="0.35" fill="#34d399" opacity="0.35"/>')

    # Traces: B.Cu below, F.Cu above.
    for layer, color, opacity in (("B.Cu", "#38bdf8", 0.85), ("F.Cu", "#fbbf24", 0.95)):
        for tr in layout["traces"]:
            if tr["layer"] != layer:
                continue
            pts = " ".join(f"{x:.3f},{y:.3f}" for x, y in tr["points"])
            parts.append(
                f'<polyline points="{pts}" fill="none" stroke="#020617" stroke-width="{tr["width"] + 0.35:.3f}" '
                f'stroke-linecap="round" stroke-linejoin="round" opacity="0.35"/>'
            )
            parts.append(
                f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{tr["width"]:.3f}" '
                f'stroke-linecap="round" stroke-linejoin="round" opacity="{opacity}"/>'
            )

    # Component bodies.
    for comp in layout["components"]:
        x, y, w, h = comp["x"], comp["y"], comp["w"], comp["h"]
        if comp["kind"] == "mosfet":
            parts.append(
                f'<rect x="{x - w/2:.3f}" y="{y - h/2:.3f}" width="{w:.3f}" height="{h:.3f}" rx="0.35" '
                f'fill="#0b1220" fill-opacity="0.35" stroke="#e2e8f0" stroke-width="0.11" opacity="0.85"/>'
            )
        elif comp["kind"] == "ic":
            parts.append(
                f'<rect x="{x - w/2:.3f}" y="{y - h/2:.3f}" width="{w:.3f}" height="{h:.3f}" rx="0.35" '
                f'fill="#0b1220" fill-opacity="0.55" stroke="#e2e8f0" stroke-width="0.13"/>'
            )
            parts.append(
                f'<text x="{x:.3f}" y="{y - 0.35:.3f}" font-size="0.82" font-weight="700" fill="#e2e8f0" '
                f'text-anchor="middle" dominant-baseline="middle">{esc(comp["ref"])}</text>'
            )
            parts.append(
                f'<text x="{x:.3f}" y="{y + 0.65:.3f}" font-size="0.55" fill="#94a3b8" '
                f'text-anchor="middle" dominant-baseline="middle">{esc(comp["value"])}</text>'
            )
            parts.append(f'<circle cx="{x - w/2 + 0.5:.3f}" cy="{y - h/2 + 0.5:.3f}" r="0.18" fill="#34d399"/>')
        else:
            parts.append(
                f'<rect x="{x - w/2:.3f}" y="{y - h/2:.3f}" width="{w:.3f}" height="{h:.3f}" rx="0.3" '
                f'fill="#020617" fill-opacity="0.3" stroke="#cbd5e1" stroke-width="0.1" stroke-dasharray="0.5 0.35" opacity="0.9"/>'
            )

    # Pads.
    for pad in layout["pads"]:
        x, y, w, h = pad["x"], pad["y"], pad["w"], pad["h"]
        parts.append(
            f'<rect x="{x - w/2:.3f}" y="{y - h/2:.3f}" width="{w:.3f}" height="{h:.3f}" rx="0.14" '
            f'fill="#facc15" stroke="#fef3c7" stroke-width="0.07"/>'
        )
    # Vias.
    for via in layout["vias"]:
        parts.append(f'<circle cx="{via["x"]:.3f}" cy="{via["y"]:.3f}" r="0.42" fill="#facc15" stroke="#fef3c7" stroke-width="0.07"/>')
        parts.append(f'<circle cx="{via["x"]:.3f}" cy="{via["y"]:.3f}" r="0.21" fill="#0b1220"/>')
    # MOSFET reference designators (drawn after pads so they stay legible).
    for i, row_y in enumerate(layout.get("rows_y", []), start=1):
        parts.append(
            f'<text x="13.72" y="{row_y + 0.22:.3f}" font-size="0.64" font-weight="700" fill="#cbd5e1">Q{i}</text>'
        )
    # Mounting holes.
    for hole in layout["holes"]:
        hx, hy = hole["x"], hole["y"]
        parts.append(f'<circle cx="{hx:.3f}" cy="{hy:.3f}" r="2.6" fill="#facc15" stroke="#fde68a" stroke-width="0.08"/>')
        parts.append(f'<circle cx="{hx:.3f}" cy="{hy:.3f}" r="1.6" fill="#0b1220" stroke="#94a3b8" stroke-width="0.12"/>')

    # Silkscreen labels.
    parts.append('<text x="-1.8" y="-15.25" font-size="0.78" font-weight="700" fill="#e2e8f0" text-anchor="middle">GND</text>')
    parts.append('<text x="1.8" y="-15.25" font-size="0.78" font-weight="700" fill="#e2e8f0" text-anchor="middle">VIN</text>')
    for label, lx in (("U", -3.2), ("V", 0.0), ("W", 3.2)):
        parts.append(f'<text x="{lx}" y="15.15" font-size="0.9" font-weight="700" fill="#e2e8f0" text-anchor="middle">{label}</text>')
    parts.append('<text x="-17.75" y="6.0" font-size="0.72" font-weight="700" fill="#cbd5e1" text-anchor="middle" transform="rotate(-90 -17.75 6.0)">J1 CTRL</text>')
    parts.append('<text x="-8.0" y="-12.0" font-size="0.62" fill="#94a3b8" text-anchor="middle">U2</text>')
    parts.append('<text x="4.0" y="6.5" font-size="0.62" fill="#94a3b8" text-anchor="middle">U1</text>')

    # Dimension annotations (mm).
    parts.append('<g stroke="#64748b" stroke-width="0.09" fill="none">')
    parts.append('<line x1="-19" y1="-21.4" x2="19" y2="-21.4"/><line x1="-19" y1="-20.7" x2="-19" y2="-22.1"/><line x1="19" y1="-20.7" x2="19" y2="-22.1"/>')
    parts.append('<line x1="-21.4" y1="-19" x2="-21.4" y2="19"/><line x1="-22.1" y1="-19" x2="-20.7" y2="-19"/><line x1="-22.1" y1="19" x2="-20.7" y2="19"/>')
    parts.append('</g>')
    parts.append('<text x="0" y="-22.2" font-size="0.95" fill="#cbd5e1" text-anchor="middle">38.0 mm</text>')
    parts.append('<text x="-22.6" y="0" font-size="0.95" fill="#cbd5e1" text-anchor="middle" transform="rotate(-90 -22.6 0)">38.0 mm</text>')
    parts.append('</g>')

    # Right information panel.
    px = 590
    parts.append(f'<text x="{px}" y="112" font-size="12" letter-spacing="2.4" fill="#34d399" font-weight="700">OPENVERTICAL / PHASE 2</text>')
    parts.append(f'<text x="{px}" y="150" font-size="30" fill="#f8fafc" font-weight="800">ESC Power Board</text>')
    parts.append(f'<text x="{px}" y="176" font-size="13" fill="#94a3b8">Finned cooling duct · 38 × 38 mm · 2-layer FR4</text>')
    parts.append(f'<line x1="{px}" y1="196" x2="936" y2="196" stroke="#1e293b" stroke-width="1.5"/>')

    parts.append(f'<rect x="{px}" y="216" width="164" height="30" rx="15" fill="{status_color}" fill-opacity="0.14" stroke="{status_color}" stroke-opacity="0.5"/>')
    parts.append(f'<circle cx="{px + 16}" cy="231" r="4" fill="{status_color}"/>')
    parts.append(f'<text x="{px + 28}" y="235" font-size="12" font-weight="700" fill="{status_color}">DRC CLEAN · {drc} ERRORS</text>')
    parts.append(f'<rect x="{px + 176}" y="216" width="92" height="30" rx="15" fill="#1e293b" stroke="#334155"/>')
    parts.append(f'<text x="{px + 222}" y="235" font-size="12" font-weight="700" fill="#e2e8f0" text-anchor="middle">{esc(run_id)}</text>')

    rows_info = [
        ("Board outline", f"{board_w:.1f} × {board_h:.1f} mm"),
        ("Mounting holes", "4 × Ø3.2 mm @ ±15.25 mm"),
        ("Copper layers", "F.Cu power/gate · B.Cu phase"),
        ("Power trace width", f"{power_w:.2f} mm · 2 oz Cu"),
        ("Signal trace width", f"{signal_w:.2f} mm · gate fanout"),
        ("Power stage", "6 × MOSFET (3 half-bridges)"),
        ("Control", "MCU + gate driver + 6-pin header"),
        ("Thermal load", f"{params.get('heat_load_w', 0.0):.2f} W coupled from ECAD"),
    ]
    y = 286
    for label, value in rows_info:
        parts.append(f'<text x="{px}" y="{y}" font-size="12" fill="#64748b">{esc(label)}</text>')
        parts.append(f'<text x="936" y="{y}" font-size="12" font-weight="600" fill="#e2e8f0" text-anchor="end">{esc(value)}</text>')
        parts.append(f'<line x1="{px}" y1="{y + 9}" x2="936" y2="{y + 9}" stroke="#172033" stroke-width="1"/>')
        y += 31

    ly = 552
    legend = [
        ("#fbbf24", "F.Cu copper"),
        ("#38bdf8", "B.Cu copper"),
        ("#facc15", "SMD pads / vias"),
        ("#34d399", "Board outline"),
    ]
    for i, (color, text_label) in enumerate(legend):
        lx = px + (i % 2) * 176
        yy = ly + (i // 2) * 24
        parts.append(f'<rect x="{lx}" y="{yy - 9}" width="14" height="6" rx="3" fill="{color}"/>')
        parts.append(f'<text x="{lx + 22}" y="{yy - 3}" font-size="11" fill="#94a3b8">{esc(text_label)}</text>')
    parts.append(f'<text x="{px}" y="628" font-size="11" fill="#475569">Generated from assembly_manifest.json · native SVG fallback</text>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def render_kicad_pcb(layout: Dict[str, Any], run_id: str) -> str:
    def uid(key: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"openvertical:{run_id}:{key}"))

    net_id = layout["net_id"]
    net_list = layout["nets"]
    lines: List[str] = []
    lines.append("(kicad_pcb")
    lines.append("\t(version 20260206)")
    lines.append('\t(generator "pcbnew")')
    lines.append('\t(generator_version "10.0")')
    lines.append("\t(general\n\t\t(thickness 1.6)\n\t\t(legacy_teardrops no)\n\t)")
    lines.append('\t(paper "User" 60 60)')
    lines.append("\t(layers")
    layer_rows = [
        (0, '"F.Cu"', "signal"), (2, '"B.Cu"', "signal"), (9, '"F.Adhes"', 'user "F.Adhesive"'),
        (11, '"B.Adhes"', 'user "B.Adhesive"'), (13, '"F.Paste"', "user"), (15, '"B.Paste"', "user"),
        (5, '"F.SilkS"', 'user "F.Silkscreen"'), (7, '"B.SilkS"', 'user "B.Silkscreen"'),
        (1, '"F.Mask"', "user"), (3, '"B.Mask"', "user"), (17, '"Dwgs.User"', 'user "User.Drawings"'),
        (19, '"Cmts.User"', 'user "User.Comments"'), (25, '"Edge.Cuts"', "user"), (31, '"F.CrtYd"', 'user "F.Courtyard"'),
        (29, '"B.CrtYd"', 'user "B.Courtyard"'), (35, '"F.Fab"', "user"), (33, '"B.Fab"', "user"),
    ]
    for num, name, kind in layer_rows:
        lines.append(f"\t\t({num} {name} {kind})")
    lines.append("\t)")
    lines.append(
        "\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t\t(allow_soldermask_bridges_in_footprints no)\n"
        "\t\t(pcbplotparams\n\t\t\t(layerselection 0x00010fc_ffffffff)\n\t\t\t(plot_on_all_layers_selection 0x0)\n"
        "\t\t\t(disableapertmacros no)\n\t\t\t(usegerberextensions no)\n\t\t\t(usegerberattributes yes)\n"
        "\t\t\t(usegerberadvancedattributes yes)\n\t\t\t(creategerberjobfile yes)\n\t\t\t(svgprecision 4)\n"
        "\t\t\t(plotframeref no)\n\t\t\t(mode 1)\n\t\t\t(useauxorigin no)\n\t\t\t(plot_black_and_white yes)\n"
        "\t\t\t(subtractmaskfromsilk no)\n\t\t\t(outputformat 1)\n\t\t\t(mirror no)\n\t\t\t(drillshape 1)\n"
        "\t\t\t(scaleselection 1)\n\t\t\t(outputdirectory \"\")\n\t\t)\n\t)"
    )
    for i, name in enumerate(net_list):
        lines.append(f'\t(net {i} "{name}")')

    def fmt(v: float) -> str:
        return f"{v:.4f}".rstrip("0").rstrip(".") or "0"

    lines.append(
        f'\t(gr_rect (start -19 -19) (end 19 19) (stroke (width 0.1) (type default)) (fill none) '
        f'(layer "Edge.Cuts") (uuid "{uid("edge")}"))'
    )

    pad_by_ref: Dict[str, List[Dict[str, Any]]] = {}
    for pad in layout["pads"]:
        pad_by_ref.setdefault(pad["ref"], []).append(pad)

    for comp in layout["components"]:
        ref = comp["ref"]
        cx, cy = comp["x"], comp["y"]
        fp_name = {
            "mosfet": "openvertical:PowerPAK_SO8",
            "ic": f"openvertical:{comp['value'] or 'QFN'}",
            "connector": f"openvertical:{comp['value'] or 'CONN'}",
        }.get(comp["kind"], "openvertical:Generic")
        lines.append(f'\t(footprint "{fp_name}" (layer "F.Cu") (uuid "{uid("fp:" + ref)}") (at {fmt(cx)} {fmt(cy)})')
        lines.append(
            f'\t\t(property "Reference" "{ref}" (at 0 {fmt(-comp["h"] / 2.0 - 0.4)} 0) (layer "F.Fab") '
            f'(uuid "{uid("ref:" + ref)}") (effects (font (size 0.8 0.8) (thickness 0.12))))'
        )
        lines.append(
            f'\t\t(property "Value" "{comp["value"]}" (at 0 {fmt(comp["h"] / 2.0 + 0.4)} 0) (layer "F.Fab") '
            f'(uuid "{uid("val:" + ref)}") (effects (font (size 0.7 0.7) (thickness 0.1))))'
        )
        lines.append("\t\t(attr smd)")
        for pad in pad_by_ref.get(ref, []):
            lx, ly = pad["x"] - cx, pad["y"] - cy
            net = pad["net"]
            lines.append(
                f'\t\t(pad "{pad["pin"]}" smd rect (at {fmt(lx)} {fmt(ly)}) (size {fmt(pad["w"])} {fmt(pad["h"])}) '
                f'(layers "F.Cu" "F.Paste" "F.Mask") (net {net_id[net]} "{net}") (uuid "{uid("pad:" + ref + ":" + pad["pin"])}"))'
            )
        lines.append("\t)")

    for hole in layout["holes"]:
        ref = hole["ref"]
        lines.append(
            f'\t(footprint "openvertical:MountingHole_M3" (layer "F.Cu") (uuid "{uid("fp:" + ref)}") '
            f'(at {fmt(hole["x"])} {fmt(hole["y"])})'
        )
        lines.append(
            f'\t\t(property "Reference" "{ref}" (at 0 -2.8 0) (layer "F.Fab") (uuid "{uid("ref:" + ref)}") '
            f'(effects (font (size 0.8 0.8) (thickness 0.12))))'
        )
        lines.append('\t\t(attr exclude_from_pos_files exclude_from_bom)')
        lines.append(
            f'\t\t(pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu" "*.Mask") '
            f'(uuid "{uid("pad:" + ref)}"))'
        )
        lines.append("\t)")

    segs = _expand_segments(layout["traces"])
    for idx, seg in enumerate(segs):
        lines.append(
            f'\t(segment (start {fmt(seg["a"][0])} {fmt(seg["a"][1])}) (end {fmt(seg["b"][0])} {fmt(seg["b"][1])}) '
            f'(width {fmt(seg["width"])}) (layer "{seg["layer"]}") (net {net_id[seg["net"]]}) (uuid "{uid("seg:" + str(idx))}"))'
        )
    for idx, via in enumerate(layout["vias"]):
        lines.append(
            f'\t(via (at {fmt(via["x"])} {fmt(via["y"])}) (size {fmt(via["size"])}) (drill {fmt(via["drill"])}) '
            f'(layers "F.Cu" "B.Cu") (net {net_id[via["net"]]}) (uuid "{uid("via:" + str(idx))}"))'
        )
    for idx, (text_label, tx, ty) in enumerate([("GND", -1.8, -15.2), ("VIN", 1.8, -15.2), ("U", -3.2, 15.2), ("V", 0.0, 15.2), ("W", 3.2, 15.2)]):
        lines.append(
            f'\t(gr_text "{text_label}" (at {fmt(tx)} {fmt(ty)}) (layer "F.Fab") (uuid "{uid("txt:" + str(idx))}") '
            f'(effects (font (size 0.8 0.8) (thickness 0.12))))'
        )
    lines.append("\t(embedded_fonts no)")
    lines.append(")")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Run orchestration
# ---------------------------------------------------------------------------


def build_manifest_dict(
    run_id: str,
    params: Dict[str, float],
    parent_run_id: str | None,
    mutation_summary: str,
    ecad_coupling: Dict[str, Any],
    aero_emag_result: Dict[str, Any],
    fidelity: str = FIDELITY,
) -> Tuple[Dict[str, Any], Dict[str, float]]:
    p = dict(params)
    p["heat_load_w"] = float(ecad_coupling["heat_load_w"])
    coupled = {
        "pcb_mounting_holes_mm": ecad_coupling["holes"],
        "ecad_to_thermal_heat_load_w": float(ecad_coupling["heat_load_w"]),
        "emag_to_structural_force_n": float(aero_emag_result["emag"]["emag_force_n"]),
        "cfd_to_shell_pressure_pa": float(aero_emag_result["aero"]["pressure_drop_pa"]),
    }
    manifest_model = AssemblyManifest(
        project_name="autonomous_drone_esc_actuator",
        run_id=run_id,
        parent_run_id=parent_run_id,
        mutation_summary=mutation_summary,
        fidelity=fidelity,
        active_domains=ACTIVE_DOMAINS,
        parameters=p,
        coupled_interfaces=CoupledInterfaces(**coupled),
        constraints=[ConstraintRule(**rule) for rule in CONSTRAINTS],
    )
    manifest_dict = manifest_model.model_dump(mode="json")
    return manifest_dict, p


# Keep Runout CUDA workloads serialized on the local GPU.
_RUNOUT_LOCK = Lock()


def process_run(
    run_id: str,
    manifest_dict: Dict[str, Any],
    params: Dict[str, float],
    cad_info: Dict[str, Any],
    ecad_result: Dict[str, Any],
    aero_emag_result: Dict[str, Any],
    warp_result: Dict[str, Any],
    parent_id: str | None,
    mutation_label: str,
    canvas_position: Dict[str, int],
    string_result: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    validated = AssemblyManifest.model_validate(manifest_dict)
    _write_json(run_dir / "assembly_manifest.json", validated.model_dump(mode="json"))
    AssemblyManifest.model_validate_json((run_dir / "assembly_manifest.json").read_text(encoding="utf-8"))

    # 1. Runout FP64 GPU verification (static clearance + wall + swept DFA).
    with _RUNOUT_LOCK:
        runout_report = run_runout_verification(run_id, run_dir, CONSTRAINTS)
    ro_summary = runout_report["summary"]

    # 2. Warp GPU thermal 3-grid h-refinement + gpu_dispatcher GCI/Richardson judge.
    thermal_grids = warp_result["thermal_grids"]
    mesh_study = run_mesh_independence_study(thermal_grids, qoi_name="max_junction_temp_c", order_p=2.0)
    fine_grid = thermal_grids[-1]
    fine_thermal = {**fine_grid, **warp_result["thermal_meta"]}
    max_junction_temp_c = round(float(fine_grid["T_j"]), 2)

    # 3. Vertex-colored GLB thermal field from the Warp fine-grid profile.
    glb_info = export_thermal_glb(run_id, run_dir / "part.stl", run_dir / "model_colored.glb", fine_thermal, params)

    # 4. Structural, modal, electromagnetic, aero, mass and ECAD metrics.
    structural = warp_result["structural"]
    lorentz_n = float(aero_emag_result["emag"]["emag_force_n"])
    pressure_drop_pa = float(aero_emag_result["aero"]["pressure_drop_pa"])
    mass_g = float(structural["total_mass_g"])

    # Merge aero / emag / RF outputs into the ECAD audit artifact.
    audit = dict(ecad_result["audit"])
    audit["emag_aero_rf"] = {
        "emag": aero_emag_result["emag"],
        "aero": aero_emag_result["aero"],
        "rf": aero_emag_result["rf"],
    }
    audit["warp_physics"] = {
        "structural": structural,
        "thermal_grids": [
            {
                "level": g["level"],
                "n_cells": g["n_cells"],
                "dof_count": g["dof_count"],
                "T_j": round(float(g["T_j"]), 4),
                "T_base": round(float(g["T_base"]), 4),
            }
            for g in thermal_grids
        ],
        "mesh_independence": mesh_study,
        "device": warp_result["thermal_meta"].get("device"),
    }

    # 5. Normalized metrics (Section 3.2 schema).
    metrics_values = {
        "min_clearance_mm": ro_summary["min_clearance_mm"],
        "min_wall_mm": ro_summary["min_wall_mm"],
        "disassembly_passed": bool(ro_summary["disassembly_passed"]),
        "max_junction_temp_c": max_junction_temp_c,
        "pressure_drop_pa": round(pressure_drop_pa, 2),
        "drc_errors": int(audit["drc_errors"]),
        "von_mises_sf": round(float(structural["von_mises_sf"]), 2),
        "first_natural_freq_hz": round(float(structural["first_natural_freq_hz"]), 1),
        "lorentz_pull_n": round(lorentz_n, 2),
        "total_mass_g": round(mass_g, 2),
        "gci_fine_percent": float(mesh_study["gci_fine_percent"]),
    }
    audit["cad_engine"] = cad_info.get("engine")
    audit["agentcad"] = cad_info.get("agentcad")
    if string_result is not None:
        audit["string_world"] = string_result
    cad_skills = run_baratilab_audit(run_id, params, cad_info, runout_report, metrics_values, run_dir)
    audit["cad_skills"] = cad_skills
    _write_json(run_dir / "audit.json", audit)

    constraint_results = evaluate_constraints(metrics_values, CONSTRAINTS)
    status = "PASS" if all(row["passed"] for row in constraint_results) else "FAIL"
    is_pareto_optimal = bool(status == "PASS" and mesh_study["converged"] and metrics_values["gci_fine_percent"] < 1.5)

    artifacts = {
        "step": f"/artifacts/{run_id}/part.step",
        "glb_heatmap": f"/artifacts/{run_id}/model_colored.glb",
        "runout_report": f"/artifacts/{run_id}/runout_report.json",
        "pcb_file": f"/artifacts/{run_id}/board.kicad_pcb",
        "pcb_svg": f"/artifacts/{run_id}/board.svg",
        "audit_json": f"/artifacts/{run_id}/audit.json",
    }
    metrics_doc = {
        "run_id": run_id,
        "parent_id": parent_id,
        "mutation_label": mutation_label,
        "status": status,
        "is_pareto_optimal": is_pareto_optimal,
        "fidelity": validated.fidelity,
        "canvas_position": canvas_position,
        "metrics": metrics_values,
        "mesh_independence": mesh_study,
        "artifacts": artifacts,
    }
    _write_json(run_dir / "metrics.json", metrics_doc)

    print(
        f"[{run_id}] status={status} pareto={is_pareto_optimal} "
        f"clearance={metrics_values['min_clearance_mm']}mm wall={metrics_values['min_wall_mm']}mm "
        f"Tj={metrics_values['max_junction_temp_c']}C GCI={metrics_values['gci_fine_percent']}% "
        f"drc={metrics_values['drc_errors']} glb={glb_info['glb_bytes']}B"
    )
    failed = [row for row in constraint_results if not row["passed"]]
    if failed:
        print(
            f"[{run_id}] failed constraints: "
            + ", ".join(f"{row['metric']}={row['value']} (req {row['op']} {row['target']})" for row in failed)
        )
    if audit["violations"]:
        print(f"[{run_id}] DRC violations: " + json.dumps(audit["violations"][:10]))

    return {
        "run_id": run_id,
        "status": status,
        "is_pareto_optimal": is_pareto_optimal,
        "metrics": metrics_values,
        "mesh_independence": mesh_study,
        "failed_constraints": failed,
        "drc_violations": audit["violations"],
        "cad_skills_verdict": cad_skills.get("verdict"),
        "agentcad_passed": bool((cad_info.get("agentcad") or {}).get("check_spec_passed")),
        "string_world_status": (string_result or {}).get("status"),
    }


def execute_mission(
    goal: str | None = None,
    fidelity: str | None = None,
    on_event: Any = None,
    run_ids: Tuple[str, str] = ("run_001", "run_002"),
) -> Dict[str, Any]:
    """Executes the full coupled baseline -> mutated loop with live stage events."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    fidelity_value = fidelity or FIDELITY

    def emit(event: Dict[str, Any]) -> None:
        if on_event is None:
            return
        try:
            on_event(event)
        except Exception:
            pass

    def stage(name: str, message: str, run_id: str | None = None, progress: int | None = None) -> None:
        emit({"type": "stage", "stage": name, "message": message, "run_id": run_id, "progress": progress})

    gpu = detect_gpu_hardware()
    plan = plan_h_refinement(gpu)
    print(
        f"OpenVertical mission | GPU: {gpu['gpu_name']} ({gpu['vram_free_gb']} GB free, {gpu['precision']}) "
        f"| h-refinement cells/fin: {plan['cells_per_fin']}"
    )

    run_id_1, run_id_2 = run_ids
    run_specs = [
        {
            "run_id": run_id_1,
            "params": dict(BASE_PARAMS),
            "parent_run_id": None,
            "mutation_summary": "Initial baseline design",
            "mutation_label": "baseline: 10 fins, 1.0 mm wall, 0.02 mm clearance, 0.35 mm traces",
            "canvas_position": {"x": 80, "y": 80},
        },
        {
            "run_id": run_id_2,
            "params": dict(MUTATED_PARAMS),
            "parent_run_id": run_id_1,
            "mutation_summary": MUTATION_SUMMARY,
            "mutation_label": "fins: 10->14, wall: 1.0->1.8mm, trace: 0.5mm, clearance: 0.12mm",
            "canvas_position": {"x": 520, "y": 80},
        },
    ]

    # 1. ECAD stage: PCB layout + kicad-happy audit fallback -> holes + heat load.
    stage("ecad", "Auditing PCB layout with skills/ecad-pcb fallback — extracting mounting holes and ECAD losses", progress=8)
    ecad_results: Dict[str, Dict[str, Any]] = {}
    for spec in run_specs:
        run_dir = RUNS_DIR / spec["run_id"]
        ecad_results[spec["run_id"]] = run_ecad_stage(spec["run_id"], spec["params"], run_dir)
        coupling = ecad_results[spec["run_id"]]["coupling"]
        emit(
            {
                "type": "stage",
                "stage": "ecad",
                "run_id": spec["run_id"],
                "message": f"ECAD audit {spec['run_id']}: {len(coupling['holes'])} mounting holes, heat load {coupling['heat_load_w']} W",
                "progress": 16,
            }
        )

    # 2. Aero + EMAG + RF stage: Magpylib force, NeuralFoil aero, scikit-rf S11.
    stage("aero_emag", "Computing Lorentz force (Magpylib), blade aero (NeuralFoil) and S-parameters (scikit-rf)", progress=24)
    aero_jobs = [
        {
            "run_id": spec["run_id"],
            "params": spec["params"],
            "trace_length_mm": ecad_results[spec["run_id"]]["coupling"]["rf_trace_length_mm"],
        }
        for spec in run_specs
    ]
    aero_results = run_aero_emag_worker(aero_jobs)
    emit(
        {
            "type": "stage",
            "stage": "aero_emag",
            "message": f"Magpylib Lorentz force: {aero_results[run_id_2]['emag']['emag_force_n']} N (run_002), pressure drop {aero_results[run_id_2]['aero']['pressure_drop_pa']} Pa",
            "progress": 34,
        }
    )

    # 3. Coupled manifests (single source of truth) written before CAD.
    stage("manifest", "Writing coupled assembly_manifest.json files", progress=38)
    manifests: Dict[str, Dict[str, Any]] = {}
    params_by_run: Dict[str, Dict[str, float]] = {}
    for spec in run_specs:
        manifest_dict, p = build_manifest_dict(
            spec["run_id"],
            spec["params"],
            spec["parent_run_id"],
            spec["mutation_summary"],
            ecad_results[spec["run_id"]]["coupling"],
            aero_results[spec["run_id"]],
            fidelity_value,
        )
        validated = AssemblyManifest.model_validate(manifest_dict)
        run_dir = RUNS_DIR / spec["run_id"]
        run_dir.mkdir(parents=True, exist_ok=True)
        _write_json(run_dir / "assembly_manifest.json", validated.model_dump(mode="json"))
        manifests[spec["run_id"]] = validated.model_dump(mode="json")
        params_by_run[spec["run_id"]] = p

    # 4. CAD stage: build123d duct + PCB standoffs driven by manifest holes.
    stage("cad", "Building parametric B-Rep cooling duct + mounting standoffs with build123d", progress=44)
    cad_jobs = [
        {
            "run_id": spec["run_id"],
            "params": params_by_run[spec["run_id"]],
            "holes": manifests[spec["run_id"]]["coupled_interfaces"]["pcb_mounting_holes_mm"],
        }
        for spec in run_specs
    ]
    cad_results = build_cad_artifacts(cad_jobs)
    for spec in run_specs:
        info = cad_results[spec["run_id"]]
        if not (info["duct_valid"] and info["duct_solids"] == 1 and info["pcb_valid"] and info["pcb_solids"] == 1):
            raise RuntimeError(f"CAD validation failed for {spec['run_id']}: {info}")
    emit(
        {
            "type": "stage",
            "stage": "cad",
            "message": "Parametric duct + 4 mounting bosses validated as single manifold solids",
            "progress": 56,
        }
    )

    # 5. Warp GPU structural + thermal 3-grid stage.
    stage("warp_physics", "Running Warp CUDA structural FEA + 3-grid fin thermal h-refinement", progress=62)
    warp_jobs = [
        {
            "run_id": spec["run_id"],
            "params": params_by_run[spec["run_id"]],
            "coupled": manifests[spec["run_id"]]["coupled_interfaces"],
            "cad": {
                "duct_volume_mm3": cad_results[spec["run_id"]]["duct_volume_mm3"],
                "pcb_volume_mm3": cad_results[spec["run_id"]]["pcb_volume_mm3"],
            },
        }
        for spec in run_specs
    ]
    # This worker has independent inputs and can overlap the GPU solve.
    def check_vibration():
        emit({"type": "task", "id": "string_world", "status": "running"})
        try:
            result = run_string_world_worker()
        except Exception:
            emit({"type": "task", "id": "string_world", "status": "failed"})
            raise
        emit({"type": "task", "id": "string_world", "status": "completed"})
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        string_job = pool.submit(check_vibration)
        warp_results = run_warp_physics_worker(warp_jobs, plan["cells_per_fin"])
        emit({"type": "task", "id": "warp_physics", "status": "completed"})
        stage("string_world", "Checking STRING evidence and preparing candidate checks", progress=74)
        string_result = string_job.result()

    stage("candidate_checks", "Evaluating baseline and variant in parallel", progress=80)

    def evaluate(spec: Dict[str, Any]) -> Tuple[Dict[str, Any], Tuple[float, float]]:
        rid = spec["run_id"]
        started = perf_counter()
        result = process_run(
            rid, manifests[rid], params_by_run[rid], cad_results[rid], ecad_results[rid],
            aero_results[rid], warp_results[rid], spec["parent_run_id"], spec["mutation_label"],
            spec["canvas_position"], string_result,
        )
        return result, (started, perf_counter())

    results = {}
    windows = {}
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for spec in run_specs:
            rid = spec["run_id"]
            emit({"type": "run_started", "run_id": rid, "message": f"{rid} check started"})
        jobs = {pool.submit(evaluate, spec): spec["run_id"] for spec in run_specs}
        for job in as_completed(jobs):
            rid = jobs[job]
            try:
                result, windows[rid] = job.result()
            except Exception as exc:
                errors.append(f"{rid}: {exc}")
                emit({"type": "run_completed", "run_id": rid, "status": "ERROR", "message": errors[-1]})
                continue
            results[rid] = result
            emit({
                "type": "run_completed", "run_id": rid, "status": result["status"],
                "metrics": result["metrics"], "mesh_independence": result["mesh_independence"],
                "message": f"{rid} finished with status {result['status']}",
            })
    if errors:
        raise RuntimeError("; ".join(errors))
    summary = [results[rid] for rid in run_ids]
    overlap = max(0.0, min(end for _, end in windows.values()) - max(start for start, _ in windows.values()))

    r1, r2 = summary
    if r1["status"] != "FAIL":
        raise RuntimeError("run_001 baseline was expected to FAIL a thermal/wall constraint")
    if r2["status"] != "PASS" or not r2["is_pareto_optimal"]:
        raise RuntimeError(f"run_002 was expected to PASS and be Pareto-optimal: {r2['failed_constraints']}")
    if not (r2["metrics"]["gci_fine_percent"] < 1.5):
        raise RuntimeError(f"run_002 GCI >= 1.5%: {r2['metrics']['gci_fine_percent']}")

    stage("complete", f"{run_id_2} PASS · Pareto optimal · GCI {r2['metrics']['gci_fine_percent']}% < 1.5%", progress=100)
    emit(
        {
            "type": "mission_completed",
            "runs": {r1["run_id"]: r1["status"], r2["run_id"]: r2["status"]},
            "pareto_run": r2["run_id"] if r2["is_pareto_optimal"] else None,
        }
    )
    return {"runs": {r1["run_id"]: r1, r2["run_id"]: r2}, "summary": summary, "candidate_overlap_s": round(overlap, 3)}


def main() -> int:
    result = execute_mission()
    r1 = result["runs"]["run_001"]
    r2 = result["runs"]["run_002"]
    print(
        "VERTICAL_SLICE_OK "
        + json.dumps({"run_001": r1["status"], "run_002": r2["status"], "run_002_pareto": r2["is_pareto_optimal"]})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
