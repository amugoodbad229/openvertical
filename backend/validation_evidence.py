"""Evidence review for steady, three-grid studies. No solver is launched on import."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import tempfile
from pathlib import Path
from statistics import fmean

import numpy as np

from backend.agent_kit.ovpipeline import audit_mesh_2d, gci_three_grid

EQUATIONS = ("mass", "momentum_x", "momentum_y", "energy", "sa")
LOADS = ("lift", "drag")


def sha(path: Path) -> str:
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def review_history(samples, result, plan):
    """All five unscaled L2 norms come from the same final RK stage every 50 steps."""
    k = plan["window_samples"]
    require(type(k) is int and k >= 2 and len(samples) >= 2 * k, "short history")
    require(len(samples) * 50 == result["steps"] <= plan["iterations"], "incomplete history")
    for i, row in enumerate(samples, 1):
        require(row["iteration"] == i * 50, "nonconsecutive history")
        require(all(number(v) for v in row.values()), "nonfinite history")
        require(all(row[key] >= 0 for key in (*EQUATIONS, "residual_rel", "sampled_clipped_cells")),
                "invalid residual or clip count")
    for key in (*LOADS, "residual_rel", "moment", "y_plus"):
        require(number(result[key]) and math.isclose(samples[-1][key], result[key], rel_tol=1e-12),
                f"history and result disagree on {key}")
    require(all(samples[0][eq] > 0 for eq in EQUATIONS), "missing residual scale")
    previous, last = samples[-2*k:-k], samples[-k:]
    ratios = {eq: max(s[eq] for s in last) / samples[0][eq] for eq in EQUATIONS}
    means = {key: fmean(s[key] for s in last) for key in LOADS}
    drift = {key: abs(means[key] - fmean(s[key] for s in previous))
             / max(abs(means[key]), 1e-12) * 100 * 100 / (50 * k) for key in LOADS}
    gates = {
        "solver_settled": result.get("settled") is True,
        "equations": max(ratios.values()) < plan["residual_max"],
        "force_stationarity": max(drift.values()) < plan["drift_pct_per_100"],
        "no_sampled_clipping": all(row["sampled_clipped_cells"] == 0 for row in last),
        "first_cell": all(0 < row["y_plus"] <= 1 for row in last),
    }
    return {"gates": gates, "samples": len(samples), "means": means, "residual_ratios": ratios,
            "drift_pct_per_100": drift, "converged": all(gates.values())}


def grid_study(grids, metric, *, dimension=2, limit_pct=1.5):
    """Require the same condition and model, independent grids, and reviewed solutions."""
    require(len(grids) == 3, "three grids required")
    require(len({g["case"] for g in grids}) == 1 and grids[0]["case"], "mixed or missing conditions")
    require(len({g["grid_sha256"] for g in grids}) == 3 and all(g["grid_sha256"] for g in grids),
            "repeated or missing grid identity")
    ordered = sorted(grids, key=lambda g: g["cells"], reverse=True)
    return gci_three_grid(
        tuple(g["cells"] for g in ordered), tuple(g["means"][metric] for g in ordered),
        dim=dimension, converged=tuple(g["converged"] for g in ordered), limit_pct=limit_pct)


def review_airfoil_state(state, mesh, mach):
    """Check a final ovflow state before any primitive-variable flooring.

    The fourth stored component is the total energy density with the
    freestream internal energy density subtracted. Units use rho_inf = a_inf = 1.
    """
    require(mesh.ndim == 3 and mesh.shape[2] == 2 and min(mesh.shape[:2]) >= 2, "invalid grid shape")
    ni, nj = mesh.shape[0] - 1, mesh.shape[1] - 1
    require(state.shape in ((ni, nj, 5), (ni * nj, 5)), "state does not match grid")
    state = state.reshape(ni * nj, 5)
    require(np.isfinite(state).all() and (state[:, 0] > 0).all(), "invalid final state")
    rho, mx, my, eg, _ = state.astype(np.float64).T
    gamma = 1.4
    pressure = 1 / gamma + (gamma - 1) * (eg - (mx*mx + my*my) / (2*rho))
    temperature = gamma * pressure / rho
    require((pressure > 0).all() and np.isfinite(temperature).all(), "invalid pressure or temperature")
    p0 = (1 + (gamma - 1) * mach**2 / 2)**(gamma / (gamma - 1)) / gamma
    i, j = divmod(int(pressure.argmax()), mesh.shape[1] - 1)
    return {"min_density_relative": float(rho.min()), "min_temperature_relative": float(temperature.min()),
            "max_static_to_inlet_total": float(pressure.max()/p0),
            "cells_above_inlet_total": int((pressure > p0).sum()),
            "peak_cell_ij": [i, j], "peak_cell_xy_chords": mesh[i:i+2, j:j+2].mean(axis=(0, 1)).tolist()}


def review_airfoil_run(folder, files, plan, point, grid):
    for filename in ("case.json", "grid.bin", "result.json", "surface.csv", "history.csv", "state_u.bin"):
        require(sha(folder / filename) == files[filename], f"checksum mismatch for {filename}")
    cfg = json.loads((folder / "case.json").read_text())
    result = json.loads((folder / "result.json").read_text())
    ni, nj = 2 * (grid["n_side"] - 1 + grid["n_wake"]), grid["nj"]
    expected = {
        "ni": ni, "nj": nj, "mach": plan["mach"], "reynolds": plan["reynolds"],
        "angle_deg": point["alpha_deg"], "iters": plan["iterations"], "viscous": 2,
        "bc_bottom": 4, "bc_top": 0, "bc_left": 0, "bc_right": 0,
        "i_wall_start": grid["n_wake"], "i_wall_end": ni - grid["n_wake"],
        "axisym": 0, "wall_slip": 0, "flux_kind": 0, "limiter_on": 1,
        "point_vortex": True, "cfl_start": 0.5, "cfl_max": 1.3, "venkat_k": 15.0, "tol": 1e-6,
    }
    require(all(cfg.get(key) == value for key, value in expected.items())
            and result["cells"] == ni * nj and set(cfg) == set(expected) | {"grid_bin", "out_dir"},
            "case settings mismatch")
    mesh = np.fromfile(folder / "grid.bin", dtype="<f8").reshape(ni + 1, nj + 1, 2)
    require(np.isfinite(mesh).all(), "nonfinite mesh")
    quality = audit_mesh_2d(mesh)
    state = np.fromfile(folder / "state_u.bin", dtype="<f4").reshape(ni * nj, 5)
    physics = review_airfoil_state(state, mesh, plan["mach"])
    with (folder / "history.csv").open(newline="") as stream:
        history = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(stream)]
    review = review_history(history, result, plan)
    review["gates"]["mesh_quality"] = quality["passed"]
    review["converged"] = all(review["gates"].values())
    return review | {"case": folder.name.split("_grid_")[0], "grid_sha256": files["grid.bin"],
                     "mesh_quality": quality, "state_diagnostic": physics,
                     "cells": result["cells"], "seconds": result["seconds"],
                     "device": result["gpu"], "backend": result["backend"], "files": files}


def review_airfoil(folder: Path, protocol: Path):
    """Check the frozen input selection against the recorded run hashes."""
    plan = json.loads(protocol.read_text())
    manifest = json.loads((folder / "manifest.json").read_text())
    require(manifest["protocol_sha256"] == sha(protocol), "changed reference or simulation plan")
    require(manifest.get("finished") and manifest.get("solver_sha256"), "unfinished campaign")
    keys = {f"alpha_{p['alpha_deg']:.2f}_grid_{i}" for p in plan["points"] for i in range(3)}
    require(len(keys) == len(plan["points"]) * 3 and len(keys) >= 9
            and len(plan["grids"]) == 3 and keys == set(manifest["runs"]), "incomplete or duplicate campaign")
    results = []
    for p in plan["points"]:
        grids = []
        for i, grid in enumerate(plan["grids"]):
            key = f"alpha_{p['alpha_deg']:.2f}_grid_{i}"
            files = manifest["runs"][key]
            require("failure" not in files, f"{key} failed")
            grids.append(review_airfoil_run(folder / key, files, plan, p, grid))
        require([g["cells"] for g in grids] == sorted(g["cells"] for g in grids), "grid order")
        metrics = {}
        for name in LOADS:
            value = grids[-1]["means"][name]
            metrics[name] = {"measured": value, "reference": p[name], "difference": value - p[name],
                             "relative_pct": 100 * (value - p[name]) / abs(p[name]) if p[name] else None,
                             "refinement": grid_study(grids, name, limit_pct=plan["gci_limit_pct"])}
        results.append({"alpha_deg": p["alpha_deg"], "grids": grids, "metrics": metrics})
    flat = [g for p in results for g in p["grids"]]
    require(len({(g["device"], g["backend"]) for g in flat}) == 1, "mixed compute platforms")
    for level in range(3):
        require(len({p["grids"][level]["grid_sha256"] for p in results}) == 1,
                "grid changed between operating conditions")
    ratios = {eq: [g["residual_ratios"][eq] for g in flat] for eq in EQUATIONS}
    peaks = [g["state_diagnostic"]["max_static_to_inlet_total"] for g in flat]
    return {
        "id": plan["id"], "source": plan["source"], "url": plan["url"], "scope": plan["scope"],
        "protocol_sha256": sha(protocol), "manifest_sha256": sha(folder / "manifest.json"),
        "solver_sha256": manifest["solver_sha256"], "sources": manifest["sources"],
        "started": manifest["started"], "finished": manifest["finished"],
        "cases": results, "runs": len(flat), "solver_seconds": sum(g["seconds"] for g in flat),
        "gate_counts": {gate: sum(g["gates"][gate] for g in flat) for gate in flat[0]["gates"]},
        "residual_limit": plan["residual_max"],
        "residual_summary": {eq: {"min": min(v), "max": max(v),
                                 "passing": sum(x < plan["residual_max"] for x in v)}
                             for eq, v in ratios.items()},
        "pressure_flags": sum(p > 1 for p in peaks), "max_static_to_inlet_total": max(peaks),
        "converged": sum(g["converged"] for g in flat),
        "grid_checks_passed": sum(m["refinement"]["passed"] for p in results for m in p["metrics"].values()),
        "validated": False, "status": "diagnostic",
        "blockers": ["Transition and tunnel setup differ", "Experimental and input uncertainty unavailable",
                     "Global conservation and wall profiles unverified", "Independent review outstanding"],
    }


def review_crosscheck(folder: Path, gpu_folder: Path, protocol: Path):
    """Review SU2 as a separate diagnostic. Its residual screens are retrospective."""
    from scripts.crosscheck_airfoil import export_mesh

    gpu = review_airfoil(gpu_folder, protocol)
    plan = json.loads(protocol.read_text())
    manifest = json.loads((folder / "manifest.json").read_text())
    require(manifest["gpu_manifest_sha256"] == gpu["manifest_sha256"]
            and manifest["protocol_sha256"] == sha(protocol), "unrelated comparison runs")
    keys = {f"alpha_{p['alpha_deg']:.2f}_grid_{i}": (p, i)
            for p in gpu["cases"] for i in range(3)}
    require(set(keys) == set(manifest["cases"]), "incomplete SU2 campaign")
    results = []
    for key, (point, level) in keys.items():
        files = manifest["cases"][key]
        case = {"id": key, "alpha_deg": point["alpha_deg"], "grid_level": level}
        if "failure" in files:
            results.append(case | {"failure": files["failure"]})
            continue
        path = folder / key
        for name in ("mesh.su2", "flow.cfg", "result.json", "history.csv", "surface.csv"):
            require(sha(path / name) == files[name], f"changed SU2 {key}/{name}")
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "mesh.su2"
            original = gpu_folder / key
            export_mesh(original / "grid.bin", target, json.loads((original / "case.json").read_text()))
            # Text meshes written on Windows and POSIX differ by newline convention.
            require(target.read_text() == (path / "mesh.su2").read_text(), "different airfoil grids")
        cfg = dict(tuple(part.strip() for part in line.split("=", 1))
                   for line in (path / "flow.cfg").read_text().splitlines() if "=" in line)
        require(cfg["SOLVER"] == "RANS" and cfg["KIND_TURB_MODEL"] == "SA"
                and cfg["MESH_FILENAME"] == "mesh.su2" and cfg["INIT_OPTION"] == "REYNOLDS"
                and float(cfg["REYNOLDS_NUMBER"]) == plan["reynolds"]
                and float(cfg["REYNOLDS_LENGTH"]) == 1 and float(cfg["MACH_NUMBER"]) == plan["mach"]
                and float(cfg["AOA"]) == point["alpha_deg"] and int(cfg["ITER"]) == 1200,
                "SU2 configuration mismatch")
        result = json.loads((path / "result.json").read_text())
        with (path / "history.csv").open(newline="") as stream:
            reader = csv.reader(stream, skipinitialspace=True)
            header = [k.strip() for k in next(reader, [])]
            rows = [dict(zip(header, map(float, row), strict=True)) for row in reader]
        require(100 <= len(rows) == result["steps"] <= 1200
                and all(row["Inner_Iter"] == i and all(number(v) for v in row.values())
                        for i, row in enumerate(rows)), "incomplete or invalid SU2 history")
        drops = {}
        for eq, field in zip(EQUATIONS, ("Rho", "RhoU", "RhoV", "RhoE", "nu")):
            trace = [row[f"rms[{field}]"] for row in rows]
            drops[eq] = max(trace[:50]) - max(trace[-50:])
        means = {}
        for name, field in zip(LOADS, ("CL", "CD")):
            require(rows[-1][field] == result[name], "inconsistent SU2 final force")
            means[name] = fmean(r[field] for r in rows[-50:])
        tail = rows[-(len(rows)//5):]
        scale = max(abs(result["drag"]), abs(result["lift"]) * 0.02, 1e-9)
        stable = all(max(r[k] for r in tail) - min(r[k] for r in tail)
                     < 0.005 * max(abs(tail[-1][k]), scale) for k in ("CL", "CD"))
        require(stable is result["settled"], "inconsistent SU2 force monitor")
        results.append(case | {"files": files, "steps": len(rows), "seconds": result["seconds"],
                               "y_plus": result["y_plus"], "means": means, "decades": drops,
                               "equation_screen": min(drops.values()) >= 4,
                               "force_stationarity": stable})
    complete = [r for r in results if "failure" not in r]
    return {"status": "diagnostic", "validated": False, "solver": "SU2 RANS SA",
            "scope": "Retrospective cross-check on the exported GPU grids. No experimental qualification.",
            "manifest_sha256": sha(folder / "manifest.json"),
            **{k: v for k, v in manifest.items() if k != "cases"},
            "runs": len(results), "completed": len(complete), "cases": results,
            "equation_screen": sum(r["equation_screen"] for r in complete),
            "force_stationarity": sum(r["force_stationarity"] for r in complete),
            "both": sum(r["force_stationarity"] and r["equation_screen"] for r in complete)}


def packet_digest(protocol, cases):
    """Bind a review to the precise scope and file digests. This does not authenticate a person."""
    body = {"protocol": {k: v for k, v in protocol.items() if k != "review"}, "cases": cases}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def check_series_history(history, solution, protocol, point):
    """Compute steady-state screens from full response and balance traces."""
    equations, balances = protocol["residual_limits"], protocol["balance_limits"]
    for limits in (equations, balances):
        require(isinstance(limits, dict) and limits and all(
            key.strip() and number(limit) and 0 < limit < 1 for key, limit in limits.items()),
            "invalid residual or conservation limit")
    k = protocol["window_samples"]
    rows = history["samples"]
    require(type(k) is int and k >= 10 and len(rows) >= 2*k
            and history["mesh_sha256"] == solution["mesh"]["sha256"]
            and number(history["condition"]) and history["condition"] == point["condition"]
            and rows[-1]["iteration"] == solution["steps"], "incomplete or unrelated history")
    stride = history["stride"]
    require(type(stride) is int and stride > 0, "invalid sample stride")
    for i, row in enumerate(rows, 1):
        require(type(row["iteration"]) is int and row["iteration"] == i*stride,
                "missing history sample")
        for key, expected in (("norms", equations), ("imbalances", balances), ("values", protocol["limits"])):
            require(set(row[key]) == set(expected) and all(number(x) for x in row[key].values()),
                    "incomplete or nonfinite trace")
        require(all(v >= 0 for v in row["norms"].values()), "invalid residual")
    tail = rows[-k:]
    for eq, limit in equations.items():
        scale = rows[0]["norms"][eq]
        require(scale > 0 and max(r["norms"][eq] for r in tail) / scale <= limit,
                f"unconverged equation {eq}")
    for name, limit in balances.items():
        require(max(abs(r["imbalances"][name]) for r in tail) <= limit,
                f"conservation failure {name}")
    for name, mean in solution["means"].items():
        allowance = point["iteration_allowance"][name]
        require(number(allowance) and allowance >= 0
                and math.isclose(mean, fmean(r["values"][name] for r in tail), rel_tol=1e-12)
                and max(abs(r["values"][name] - mean) for r in rows[-2*k:]) <= allowance,
                f"unstable or inconsistent {name}")


def review_series(protocol, cases, evidence_root: Path):
    """Screen a predeclared steady series for independent review, never certify it.

    All allowances are absolute, in the response's own units. Their conservative
    sum is a project decision rule, not a confidence interval or an ASME rule.
    """
    seen, mesh_digests = set(), set()

    def artifact(record, *, mesh=False):
        root = evidence_root.resolve()
        file = (root / record["file"]).resolve()
        require(file.is_relative_to(root) and file.is_file() and file.stat().st_size > 0
                and sha(file) == record["sha256"], "missing or changed evidence")
        digest = record["sha256"]
        require(digest not in seen, "reused evidence")
        if mesh:
            mesh_digests.add(digest)
        else:
            require(digest not in mesh_digests, "mesh reused as other evidence")
            seen.add(digest)
        return file

    conditions = protocol["conditions"]
    limits = protocol["limits"]
    require(all(isinstance(x, str) and x.strip() for x in
                (protocol["intended_use"], protocol["solver_version"], protocol["geometry"],
                 protocol["reference_locator"], protocol["model"], protocol["condition_name"],
                 protocol["condition_unit"], protocol["operator"], protocol["reviewer"])),
            "missing scope or source")
    require(type(protocol["dimension"]) is int and protocol["dimension"] in (1, 2, 3),
            "invalid grid dimension")
    require(protocol["reference_type"] == "experiment", "independent measurements required")
    require(isinstance(conditions, list) and len(conditions) >= 3
            and all(number(x) for x in conditions) and len(set(conditions)) == len(conditions),
            "need at least three distinct test conditions")
    require(isinstance(limits, dict) and limits and set(limits) == set(protocol["units"])
            and all(name.strip() and number(v) and v > 0 for name, v in limits.items()),
            "invalid absolute tolerances")
    require(len(cases) == len(conditions) and all(number(p["condition"]) for p in cases)
            and {p["condition"] for p in cases} == set(conditions),
            "missing, duplicate or unexpected condition")
    artifact(protocol["source"])
    observations = json.loads(artifact(protocol["observations"]).read_text(encoding="utf-8"))
    require(len(observations) == len(conditions) and all(number(p["condition"]) for p in observations)
            and {p["condition"] for p in observations} == set(conditions), "reference coverage mismatch")
    require(protocol["operator"].strip() and protocol["reviewer"].strip()
            and protocol["operator"].strip().casefold() != protocol["reviewer"].strip().casefold(),
            "independent reviewer required")
    review = json.loads(artifact(protocol["review"]).read_text(encoding="utf-8"))
    digest = packet_digest(protocol, cases)
    require(review["reviewer"] == protocol["reviewer"] and review["decision"] == "reviewed"
            and review["scope_sha256"] == digest, "review does not cover this evidence")
    comparisons, family = [], None
    for point in cases:
        x = point["condition"]
        observation = next(p for p in observations if p["condition"] == x)
        require(set(observation["values"]) == set(limits), "response coverage mismatch")
        require(point["held_out"] is True and point["matched_setup"] is True,
                "calibration or setup mismatch")
        grids = []
        for record in point["solutions"]:
            solution = json.loads(artifact(record).read_text(encoding="utf-8"))
            require(all(solution[k] == protocol[k] for k in ("solver_version", "geometry", "model",
                                                            "condition_name", "condition_unit"))
                    and number(solution["condition"]) and type(solution["cells"]) is int
                    and solution["condition"] == x, "solution scope mismatch")
            require(set(solution["means"]) == set(limits)
                    and all(number(v) for v in solution["means"].values()), "invalid responses")
            history = json.loads(artifact(solution["history"]).read_text(encoding="utf-8"))
            artifact(solution["mesh"], mesh=True)
            check_series_history(history, solution, protocol, point)
            gates = solution["gates"]
            require(all(gates.get(k) is True for k in (
                "equations", "stationarity", "conservation", "physical_consistency", "mesh_quality"
            )), "unresolved numerical checks")
            grids.append(dict(solution, case=str(x), grid_sha256=solution["mesh"]["sha256"],
                              converged=True))
        hashes = sorted((g["cells"], g["grid_sha256"]) for g in grids)
        if family is None:
            family = hashes
        require(family == hashes, "different mesh family across conditions")
        for key, tolerance in limits.items():
            study = grid_study(grids, key, dimension=protocol["dimension"], limit_pct=1.5)
            measured = study["values"][0]
            ref = observation["values"][key]
            require(isinstance(ref["unit"], str) and ref["unit"] == protocol["units"][key] and ref["unit"].strip()
                    and number(ref["value"]), "reference value or unit mismatch")
            require(all(g["units"][key] == ref["unit"] for g in grids), "solution unit mismatch")
            allowances = [ref["experimental_allowance"], point["input_allowance"][key],
                          point["iteration_allowance"][key]]
            require(all(number(v) and v >= 0 for v in allowances) and allowances[0] > 0,
                    "missing uncertainty budget")
            error = abs(measured - ref["value"])
            margin = None
            if study["passed"]:
                margin = tolerance - error - sum(allowances) - abs(measured) * study["gci_fine_pct"] / 100
            comparisons.append({"condition": x, "response": key, "unit": ref["unit"],
                                "measured": measured, "reference": ref["value"], "limit": tolerance,
                                "experimental_allowance": allowances[0], "input_allowance": allowances[1],
                                "iteration_allowance": allowances[2],
                                "error": error, "margin": margin, "refinement": study,
                                "within_budget": margin is not None and margin >= 0})
    return {"scope": protocol["intended_use"], "scope_sha256": digest, "comparisons": comparisons,
            "numerical_gates": "Recomputed residuals, balance limits and stationarity from supplied traces. "
                               "Mesh quality and physical consistency require independent review.",
            "eligible_for_review": all(c["within_budget"] for c in comparisons),
            "certified": False}
