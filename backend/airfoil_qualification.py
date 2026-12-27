"""Recompute the NACA 0012 screening study. No automated release authority."""
from __future__ import annotations

import argparse
import csv
import json
import math
import tempfile
from pathlib import Path
from statistics import fmean

import numpy as np

from backend.validation_evidence import EQUATIONS, audit_mesh_2d, grid_study, number, require, sha
from backend.agent_kit.ovpipeline import gci_three_grid

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks/validation"
HISTORY_FIELDS = ("Rho", "RhoU", "RhoV", "RhoE", "nu")


def read(path):
    obj = json.loads(path.read_text(encoding="utf8"))
    json.dumps(obj, allow_nan=False)
    return obj


def check_files(folder, files, names):
    require(set(files) == set(names), "missing or unexpected raw files")
    for name in names:
        require(sha(folder / name) == files[name], f"changed {folder.name}/{name}")


def screen_history(rows, result, plan):
    """Preserve the original SU2 screens across the change in numerical settings."""
    window = plan["history_window"]
    require(2 * window <= len(rows) == result["steps"] <= plan["solver_settings"]["ITER"],
            "incomplete history")
    for i, row in enumerate(rows):
        require(row["Inner_Iter"] == i and all(number(v) for v in row.values()),
                "history has gaps or nonfinite values")
    drops = {}
    for eq, var in zip(EQUATIONS, HISTORY_FIELDS, strict=True):
        series = [r[f"rms[{var}]"] for r in rows]
        drops[eq] = max(series[:window]) - max(series[-window:])
    tail = rows[-(len(rows)//5):]
    scale = max(abs(rows[-1]["CD"]), .02 * abs(rows[-1]["CL"]), 1e-9)
    means, ranges = {}, {}
    for key, field in (("lift", "CL"), ("drag", "CD")):
        require(rows[-1][field] == result[key], "history and result disagree")
        values = [r[field] for r in tail]
        ranges[key] = (max(values) - min(values)) / max(abs(values[-1]), scale)
        means[key] = fmean(values[-window:])
    force = max(ranges.values()) < plan["force_range_limit"]
    require(force is result["settled"], "inconsistent force check")
    return dict(drops=drops, means=means, ranges=ranges, force=force,
                equations=min(drops.values()) >= plan["minimum_decades"])


def field_checks(path, mach=0.3):
    """Integrate edge fluxes of the exported nodal state as an independent diagnostic."""
    with (path / "restart.csv").open() as stream:
        names = next(csv.reader(stream))
        data = np.loadtxt(stream, delimiter=",")
    v = dict(zip(names, data.T, strict=True))
    require(np.isfinite(data).all() and np.array_equal(v["PointID"], np.arange(len(data)))
            and min(v["Density"].min(), v["Pressure"].min(), v["Temperature"].min()) > 0,
            "invalid flow field or node order")
    lines = (path / "mesh.su2").read_text().splitlines()
    marker = next(i for i, s in enumerate(lines) if s.startswith("NPOIN="))
    n = int(lines[marker].split("=")[1])
    points = np.loadtxt(lines[marker+1:marker+1+n], usecols=(0, 1))
    require(n == len(data) and np.allclose(points, np.stack((v["x"], v["y"]), axis=1),
                                           rtol=1e-12, atol=1e-12), "wrong field coordinates")
    idx = lines.index("MARKER_TAG= far")
    length = int(lines[idx+1].split("=")[1])
    edges = np.loadtxt(lines[idx+2:idx+2+length], dtype=int, usecols=(1, 2))
    a, b = edges.T
    require(np.array_equal(b, np.roll(a, -1)) and len(set(a)) == len(a), "invalid outer contour")
    dx, dy = (points[b] - points[a]).T
    flux = v["Momentum_x"], v["Momentum_y"]
    enthalpy = (v["Energy"] + v["Pressure"]) / v["Density"]
    def imbalance(weight):
        fx, fy = flux[0] * weight, flux[1] * weight
        edge_flux = .5 * ((fx[a]+fx[b])*dy - (fy[a]+fy[b])*dx)
        inlet = -edge_flux[edge_flux < 0].sum()
        require(inlet > 0 and edge_flux.max() > 0, "degenerate farfield")
        return float(abs(edge_flux.sum()) / inlet)
    # In this SU2 run pressure is nondimensionalized with freestream static pressure.
    p0 = (1 + .2 * mach**2)**3.5
    peak = int(v["Pressure"].argmax())
    return dict(mass_fraction=imbalance(1.), energy_fraction=imbalance(enthalpy),
                max_static_over_p0=float(v["Pressure"][peak]/p0),
                peak_xy_chords=points[peak].tolist(), above_p0=int(np.sum(v["Pressure"] > p0)),
                min_density=float(v["Density"].min()), min_temperature=float(v["Temperature"].min()))


def review_case(folder, files, angle, level, base, plan, *, extension=None, solver_sha=None):
    from scripts.crosscheck_airfoil import export_mesh
    from backend.agent_kit.ovflow_gpu import naca4_closed, build_airfoil_cgrid
    check_files(folder, files, ("flow.cfg", "grid.bin", "mesh.su2", "history.csv",
                                "surface.csv", "restart.csv", "log.txt", "result.json"))
    pairs = [line.split("=", 1) for line in (folder / "flow.cfg").read_text().splitlines() if "=" in line]
    cfg = {key.strip(): value.strip() for key, value in pairs}
    expected = dict(plan["solver_settings"], SOLVER="RANS", KIND_TURB_MODEL="SA", AOA=angle,
                    MACH_NUMBER=base["mach"], REYNOLDS_NUMBER=base["reynolds"], REF_AREA=1.0,
                    MUSCL_FLOW="YES", MUSCL_TURB="YES", MESH_FILENAME="mesh.su2",
                    MARKER_HEATFLUX="( wall, 0.0 )", MARKER_FAR="( far )")
    require(len(cfg) == len(pairs) and all(cfg[k] == str(value) for k, value in expected.items()),
            "different solver settings")
    grid = base["grids"][level]
    pts, ni, nj, start, _ = build_airfoil_cgrid(
        *naca4_closed("0012", n_side=grid["n_side"]), n_wake=grid["n_wake"], nj=grid["nj"],
        farfield=40., dy_wall=plan["first_spacing_chords"][level], shock_control=False)
    require(np.array_equal(np.fromfile(folder / "grid.bin", "<f8"), pts.ravel()), "different C-grid")
    mesh = audit_mesh_2d(pts)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "mesh.su2"
        export_mesh(folder / "grid.bin", copy, dict(ni=ni, nj=nj, i_wall_start=start))
        require(copy.read_text() == (folder / "mesh.su2").read_text(), "different SU2 mesh")
    def history(path):
        with (path / "history.csv").open(newline="") as stream:
            table = csv.reader(stream, skipinitialspace=True)
            keys = [s.strip() for s in next(table)]
            return [dict(zip(keys, map(float, row), strict=True)) for row in table]

    rows = history(folder)
    result = read(folder / "result.json")
    review = screen_history(rows, result, plan)
    log = (folder / "log.txt").read_text(errors="replace")
    require("Exit Success (SU2_CFD)" in log, "incomplete solve")
    original = None
    if extension is not None:
        from scripts.continue_airfoil import configuration, OVERRIDES
        extra = read(extension / "manifest.json")
        check_files(extension, extra, ("plan.json", "seed.csv", "mesh.su2", "flow.cfg", "restart.csv",
                                       "history.csv", "log.txt", "surface.csv", "result.json"))
        resumed = read(extension / "plan.json")
        require(resumed["original"] == files and resumed["parent"] == folder.name
                and resumed["solver_sha256"] == solver_sha and extra["seed.csv"] == files["restart.csv"]
                and extra["mesh.su2"] == files["mesh.su2"] and resumed["overrides"] == OVERRIDES
                and (extension / "flow.cfg").read_text() == configuration((folder / "flow.cfg").read_text()),
                "restart does not preserve solver, grid, state or numerical method")
        ext_log = (extension / "log.txt").read_text(errors="replace")
        require("Read flow solution from: seed." in ext_log and "Exit Success (SU2_CFD)" in ext_log,
                "missing restart confirmation")
        original = dict(steps=len(rows), review=review, extension_files=extra, initial_state=field_checks(folder))
        ext_result = read(extension / "result.json")
        more = history(extension)
        require(len(more) == ext_result["steps"] <= int(OVERRIDES["ITER"])
                and all(r["Inner_Iter"] == i for i, r in enumerate(more)), "bad restart history")
        offset = len(rows)
        rows.extend(r | {"Inner_Iter": offset+i} for i, r in enumerate(more))
        result = ext_result | {"steps": len(rows), "seconds": result["seconds"] + ext_result["seconds"]}
        combined = plan | {"solver_settings": {"ITER": plan["solver_settings"]["ITER"]+int(OVERRIDES["ITER"])}}
        review = screen_history(rows, result, combined)
        log += "\n" + ext_log
        folder = extension
    warnings = [s.strip() for s in log.splitlines() if "warning:" in s.lower() or "non-physical" in s]
    state = field_checks(folder, mach=base["mach"])
    with (folder / "surface.csv").open() as stream:
        header = next(csv.reader(stream))
        yp = np.loadtxt(stream, delimiter=",", usecols=header.index("Y_Plus"))
    require(np.isfinite(yp).all() and yp.min() >= 0 and math.isclose(yp.max(), result["y_plus"]),
            "inconsistent wall data")
    gates = {"equations": review["equations"], "stationarity": review["force"],
             "wall_resolution": 0 < result["y_plus"] <= plan["max_y_plus"],
             "mesh": mesh["passed"], "mass": state["mass_fraction"] < plan["mass_limit"],
             "physical_states": not any("non-physical" in w for w in warnings)}
    return dict(case=f"{angle:.2f}", angle=angle, level=level, files=files, gates=gates,
                converged=all(gates.values()), mesh=mesh, cells=ni*nj, grid_sha256=files["mesh.su2"],
                steps=len(rows), seconds=result["seconds"], y_plus=result["y_plus"], warnings=warnings,
                state=state, original=original, **review)


def review_su2(root, base, plan, extensions=None, *, low_mach=False):
    record = read(root / "manifest.json")
    source = DATA / "airfoil_development.json"
    refine_all = False
    if low_mach:
        source = DATA / "airfoil_low_mach.json"
        changes = read(source)
        require(changes["parent_sha256"] == sha(DATA / "airfoil_development.json")
                and plan == read(DATA / "airfoil_development.json")
                and base == read(DATA / "ladson.json"), "different parent study")
        plan = plan | {"solver_settings": plan["solver_settings"] | changes["overrides"]}
        refine_all = bool(changes.get("refine_all"))
        files = ("scripts/run_su2_development.py", "scripts/crosscheck_airfoil.py",
                 "backend/agent_kit/ovflow.py", "backend/agent_kit/ovflow_gpu.py")
        require(record["sources"] == {f: sha(ROOT / f) for f in files}, "changed SU2 workflow")
    require(record["plan_sha256"] == sha(source)
            and record.get("finished") and record["refine"] is True
            and (not refine_all or record.get("refine_all") is True), "unrelated or unfinished run")
    if refine_all:
        specs = [(angle, i) for angle in plan["angles"] for i in (0, 1, 2)]
    else:
        specs = [(angle, 0) for angle in plan["angles"]] + [(plan["refinement_angle"], i) for i in (1, 2)]
    keys = {f"alpha_{a:.2f}_grid_{i}": (a, i) for a, i in specs}
    require(set(record["cases"]) == set(keys), "missing operating points")
    ext = {} if extensions is None else {p.name: p for p in extensions.iterdir() if p.is_dir()}
    require(ext.keys() <= keys.keys(), "unrelated continuation")
    cases = [review_case(root / key, record["cases"][key], a, i, base, plan, extension=ext.get(key),
                         solver_sha=record["solver_sha256"]) for key, (a, i) in keys.items()]
    for lvl in (0, 1, 2) if refine_all else (0,):
        require(len({c["grid_sha256"] for c in cases if c["level"] == lvl}) == 1, "mixed grids")
    family = [c for c in cases if c["angle"] == plan["refinement_angle"]]
    refinement = {k: grid_study(family, k, limit_pct=base["gci_limit_pct"]) for k in ("lift", "drag")}
    out = {"metadata": {k: v for k, v in record.items() if k != "cases"},
           "manifest_sha256": sha(root / "manifest.json"), "cases": cases, "refinement": refinement}
    if refine_all:
        out["refinement_by_angle"] = {
            f"{angle:.2f}": {k: grid_study([c for c in cases if c["angle"] == angle], k,
                                           limit_pct=base["gci_limit_pct"]) for k in ("lift", "drag")}
            for angle in plan["angles"]
        }
    return out


def experiment_points(base, plan, challenge):
    """Index both historical tables by actual test conditions, never by nearest angle."""
    targets = {(challenge["mach"], re, a): (cl, cd) for re, a, cl, cd in challenge["points"]}
    for reynolds, points in ((base["reynolds"], base["points"]), (4000000, plan["additional_points_Re4e6"])):
        targets.update({(base["mach"], reynolds, p["alpha_deg"]): (p["lift"], p["drag"]) for p in points})
    require(len(targets) == 25 and all(number(v) and v > 0 for r in targets.values() for v in r),
            "incomplete or duplicate tunnel data")
    return targets


def panel_review(root, targets, plan, challenge):
    from scripts.airfoil_xfoil import PANELS, parse, deck
    m = read(root / "manifest.json")
    require(m["challenge_sha256"] == sha(DATA / "airfoil_challenge.json")
            and m["plan_sha256"] == sha(DATA / "airfoil_development.json")
            and m["parser_sha256"] == sha(ROOT / "scripts/airfoil_xfoil.py")
            and m["runner_sha256"] == sha(ROOT / "scripts/airfoil_challenge.py"), "changed panel workflow")
    expected = {(mach, re, a, trip, n) for mach, re, a in targets for n in PANELS
                for trip in ([challenge["trip_chords"]] if mach == challenge["mach"] else plan["trip_chords"])}
    rows = {}
    for case in m["cases"]:
        key = tuple(case[k] for k in ("mach", "reynolds", "alpha_deg", "trip", "nodes"))
        require(key in expected and key not in rows, "duplicate or unrelated XFOIL case")
        mach, re, a, trip, n = key
        require(case["id"] == f"m{mach:.2f}_re{re}_a{a:.2f}_x{trip:.3f}_n{n}", "wrong case label")
        path = root / case["id"]
        files = case["files"]
        check_files(path, files, ("log.txt", "input.txt", "polar.txt"))
        warmup = "".join(f"ALFA {v}\n" for v in range(0, int(a), 2) if a-v >= 1)
        require((path / "input.txt").read_text() == deck(a, re, trip, n, mach).replace(
            "PACC\npolar", warmup+"PACC\npolar"), "changed XFOIL inputs")
        log = (path / "log.txt").read_text(encoding="ascii", errors="replace")
        before, sep, final = log.rpartition("Polar accumulation enabled")
        require(sep and case["startup_warnings"] == before.lower().count("convergence failed"),
                "unverified panel initialization")
        panel_count = "\n".join(s for s in before.splitlines() if "Number of panel nodes" in s)
        try:
            parsed = parse(panel_count+"\n"+final, (path / "polar.txt").read_text(), a, re, trip, n, mach)
        except ValueError as exc:
            require(case.get("failure") == str(exc), "unreported panel failure")
        else:
            require("failure" not in case and all(case[k] == v for k,v in parsed.items()),
                    "reported polar differs from output")
        rows[key] = case
    require(set(rows) == expected, "missing panel attempts")
    comparisons = []
    for key, (cl, cd) in targets.items():
        series = [rows[(*key, .05, n)] for n in PANELS]
        record = dict(mach=key[0], reynolds=key[1], angle=key[2])
        if any("failure" in r for r in series):
            record["failure"] = "missing panel solution"
        else:
            for metric, label, target in (("lift", "CL", cl), ("drag", "CD", cd)):
                values = [c[label] for c in series]
                record[metric] = dict(target=target, values=values, difference=values[-1]-target,
                                      panel_spread=max(values)-min(values))
                if key[0] == challenge["mach"]:
                    limit = challenge["absolute_screen"][metric]
                    record[metric]["inside_screen"] = abs(values[-1]-target) <= limit
                    record[metric]["all_panels_inside"] = all(abs(v-target) <= limit for v in values)
        comparisons.append(record)
    test = [c for c in comparisons if c["mach"] == challenge["mach"]]
    counts = {name: sum(c.get(name, {}).get("inside_screen", False) for c in test) for name in ("lift", "drag")}
    counts["both"] = sum(all(c.get(k, {}).get("inside_screen", False) for k in ("lift", "drag")) for c in test)
    return {"comparisons": comparisons, "attempts": len(rows), "challenge_points": len(test),
            "inside_screen": counts, "manifest_sha256": sha(root / "manifest.json"),
            "failures": [r["id"] for r in rows.values() if "failure" in r],
            "startup_warnings": sum(r["startup_warnings"] > 0 for r in rows.values()),
            "terminal_warnings": sum(bool(r.get("warnings")) for r in rows.values()),
            "executable_sha256": m["executable_sha256"]}, rows


def sensitivity(targets, plan, panels, trip_path):
    data = read(trip_path)
    require(data["plan_sha256"] == sha(DATA / "airfoil_development.json")
            and data["runner_sha256"] == sha(ROOT / "scripts/airfoil_trip_sensitivity.py")
            and data["lock_sha256"] == sha(ROOT / "envs/aero-emag/uv.lock"), "stale sensitivity data")
    model = {(data["mach"], r["reynolds"], r["alpha_deg"], r["trip"]): r for r in data["rows"]}
    require(len(model) == len(data["rows"]) == 40, "missing or duplicate sensitivity sample")
    output = []
    for reynolds in (4000000, 6000000):
        points = [key for key in targets if key[:2] == (.30, reynolds)]
        for name in ("NeuralFoil", "XFOIL"):
            for x in plan["trip_chords"]:
                results = [model[(*k, x)] if name == "NeuralFoil" else panels[(*k, x, 270)] for k in points]
                # Never shrink the denominator to hide a failed angle.
                entry = dict(solver=name, reynolds=reynolds, trip=x, angles=len(points),
                             failures=sum("failure" in r for r in results))
                if not entry["failures"]:
                    for i, variable in enumerate(("CL", "CD")):
                        errors = [abs(row[variable]-targets[k][i])/targets[k][i] for k,row in zip(points,results)]
                        entry[variable+"_mape"] = fmean(errors)*100
                output.append(entry)
    return output


def assess(su2_path, panel_path, extensions, trip_path=DATA / "trip_sensitivity.json"):
    base = read(DATA / "ladson.json")
    plan = read(DATA / "airfoil_development.json")
    challenge = read(DATA / "airfoil_challenge.json")
    source = ROOT / "benchmarks/papers_50/pdfs/P01_naca0012_ladson.pdf"
    require(sha(source) == base["pdf_sha256"] and sha(DATA/"ladson.json") == plan["baseline_sha256"],
            "different NASA source or protocol")
    targets = experiment_points(base, plan, challenge)
    panels, raw = panel_review(panel_path, targets, plan, challenge)
    study = review_su2(su2_path, base, plan, extensions)
    cases = [r for r in study["cases"] if r["level"] == 0]
    for c in study["cases"]:
        target = targets[base["mach"], base["reynolds"], c["angle"]]
        c["relative_pct"] = {k: 100*(c["means"][k]-y)/y for k,y in zip(("lift", "drag"), target)}
    study["counts"] = {k: sum(r["gates"][k] for r in cases) for k in cases[0]["gates"]}
    study["counts"]["pressure_flags"] = sum(c["state"]["above_p0"] > 0 for c in cases)
    study["counts"]["angles"] = len(cases)
    study["counts"]["mesh_studies"] = sum(g["passed"] for g in study["refinement"].values())
    study["counts"]["max_pressure_excess_pct"] = 100*max(0., max(c["state"]["max_static_over_p0"]-1 for c in cases))
    handbook = read(DATA / "airfoil_handbook.json")
    require(len(handbook["records"]) == 43 and len({r["id"] for r in handbook["records"]}) == 43
            and all(r["status"] in {"recorded", "partial", "open"} for r in handbook["records"]),
            "incomplete handbook inventory")
    # Independent published arithmetic example. It does not qualify any physical solver.
    example = gci_three_grid((18000, 8000, 4500), (6.063, 5.972, 5.863), dim=2, converged=(True,)*3)
    require(math.isclose(example["gci_fine_pct"], 2.174986947064777, rel_tol=1e-6)
            and math.isclose(example["apparent_order_p"], 1.5339690796314442, rel_tol=1e-6),
            "pyGCS reference case mismatch")
    evidence = {name: sha(DATA / name) for name in ("ladson.json", "airfoil_handbook.json",
                "airfoil_development.json", "airfoil_challenge.json")}
    evidence["trip_sensitivity.json"] = sha(trip_path)
    return dict(status="development", validated=False, certified=False, evidence=evidence, gci_example=example,
                scope="NACA 0012 subsonic section research and preliminary design screening",
                source_sha256=base["pdf_sha256"], su2=study, panels=panels,
                sensitivity=sensitivity(targets, plan, raw, trip_path), challenge=challenge["absolute_screen"],
                blockers=["Pressure anomalies and grid dependence require investigation.",
                          "Grit, tunnel and transition equivalence have not been established.",
                          "Measurement, input and model uncertainty remain incomplete.",
                          "Independent review and acceptance of the intended use are outstanding."])


def report(data):
    """Produce a reviewable record with explicit limits, including unsuccessful attempts."""
    handbook = read(DATA / "airfoil_handbook.json")
    study = data["su2"]
    counts, tests = study["counts"], data["panels"]
    limits = data["challenge"]
    lines = [
        "# Subsonic airfoil research and design screening", "",
        "**Decision — exploratory use only.** These results can guide selection of follow-up tests. "
        "They do not establish a design release, a safe operating envelope, NASA approval or industrial certification.", "",
        "## Scope of use", "",
        "The intended use is preliminary comparison of subsonic airfoil sections. The proposed exercise is narrower. "
        "It asks how well three methods reproduce historical NACA 0012 tunnel coefficients. "
        "Actual use covers one geometry and two nominal Mach numbers. No authority has approved a permissible "
        "prediction envelope or accepted a production use. Do not extrapolate to other sections, finite wings, "
        "stall, transient loads or flight decisions.", "",
        "The historical reference is [Ladson, NASA TM 4074](https://ntrs.nasa.gov/citations/19880019495), "
        "Tables X and XI, printed pages 20–21. These tables give paired lift and drag at fixed transition. "
        "The test used grit on both surfaces at 5% chord. The trip settings represent location only. "
        "Nondimensional lift acts normal to the freestream and drag along it. Incidence is in degrees.", "",
        "## Numerical development at Mach 0.30", "",
        "The old CPU comparison used a 1,200-step cap. The new run uses the "
        "[SU2 8.6 reference case](https://github.com/su2code/SU2/blob/v8.6.0/TestCases/rans/naca0012/turb_NACA0012_sa.cfg) "
        "as a starting point. Changes include least-squares gradients, SA-neg, adaptive stepping, tighter "
        "linear solves and smaller first-cell spacing. Several factors changed together. Their individual effects "
        "have not been isolated. All cases use Reynolds number 6 million and a fully turbulent wall model.", "",
        f"On the first grid, {counts['equations']}/{counts['angles']} met the equation screen, "
        f"{counts['stationarity']}/{counts['angles']} met force stationarity and "
        f"{counts['wall_resolution']}/{counts['angles']} met the wall-resolution limit. "
        f"Static pressure exceeded ideal inlet total pressure in {counts['pressure_flags']} cases. "
        f"The largest excess was {counts['max_pressure_excess_pct']:.3f}%. "
        "This warning warrants review of the local field. It cannot quantify an error in the force.", "",
        "| Angle (°) | Cells | Steps | Min. drop (decades) | Max. y⁺ | Mass imbalance (%) | Lift error (%) | Drag error (%) |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in study["cases"]:
        lines.append(f"| {c['angle']:.2f} | {c['cells']} | {c['steps']} | {min(c['drops'].values()):.3f} | "
                     f"{c['y_plus']:.3f} | {100*c['state']['mass_fraction']:.6f} | "
                     f"{c['relative_pct']['lift']:+.2f} | {c['relative_pct']['drag']:+.2f} |")
    lines += ["", "The residual screen compares the peak log₁₀ RMS over the first and final 50 samples "
              "and requires four decades for every equation. The force check uses the final fifth of the history. "
              "The mass estimate integrates the exported nodal momentum along the outer contour and divides "
              "the absolute net flux by the incoming flux. This independent estimate differs from a solver-native "
              "discrete flux sum. The energy estimate uses convective enthalpy flux only.", ""]
    for c in study["cases"]:
        if c["original"]:
            old = c["original"]["review"]
            lines.append(f"- The {c['cells']}-cell run first stopped at {c['original']['steps']} steps. "
                         f"The limiting residual drop changed from {min(old['drops'].values()):.3f} "
                         f"to {min(c['drops'].values()):.3f} decades after continuation. "
                         "The initial residual reference and full history were retained.")
    lines += ["", "### Mesh dependence at 2.06°", ""]
    for key, g in study["refinement"].items():
        estimate = "withheld" if g["gci_fine_pct"] is None else f"{g['gci_fine_pct']:.3f}%"
        lines.append(f"- {key.capitalize()} coefficients from finest to coarsest were "
                     f"{', '.join(f'{v:.7g}' for v in g['values'])}. Fine GCI {estimate} "
                     f"({g['kind']}). The 1.5% screen was {'met' if g['passed'] else 'missed or unresolved'}.")
    lines += ["", "Only one angle received three grids. The remaining angles cannot inherit this result. "
              "The unequal-ratio calculation also reproduced the [pyGCS published example](https://github.com/tomrobin-teschner/pyGCS) "
              f"with a fine GCI of {data['gci_example']['gci_fine_pct']:.6f}%. This checks arithmetic only.", "",
              "## Additional tunnel points at Mach 0.15", "",
              "The historical [MIT XFOIL 6.99 baseline](https://web.mit.edu/drela/Public/web/xfoil/) "
              "provides a separate viscous panel method with prescribed transition. The comparison uses Table XI "
              "at three Reynolds numbers, with 120, 180 and 270 panel nodes per point. The 270-node result "
              "is compared with the measurement. The panel spread is the largest minus the smallest prediction.", "",
              f"The provisional absolute limits are {limits['lift']} for lift and {limits['drag']} for drag. "
              "These correspond to half of assumed differences of 0.10 and 0.002 between design options. "
              "They were recorded before the additional runs. This is a decision assumption, not a tunnel "
              "uncertainty or an industry requirement. The same experiment supplied the development data.", "",
              f"Within those limits, {tests['inside_screen']['lift']}/15 lift predictions and "
              f"{tests['inside_screen']['drag']}/15 drag predictions met the screen. "
              f"{tests['inside_screen']['both']}/15 met both.", "",
              "| Re (million) | Angle (°) | Tunnel lift | Lift error | Lift spread | Tunnel drag | Drag error | Drag spread |",
              "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c in tests["comparisons"]:
        if c["mach"] != .15:
            continue
        if "failure" in c:
            lines.append(f"| {c['reynolds']/1e6:g} | {c['angle']} | Missing | — | — | — | — | — |")
            continue
        l, d = c["lift"], c["drag"]
        lines.append(f"| {c['reynolds']/1e6:g} | {c['angle']:.2f} | {l['target']:.4f} | {l['difference']:+.4f} | "
                     f"{l['panel_spread']:.4f} | {d['target']:.5f} | {d['difference']:+.5f} | {d['panel_spread']:.5f} |")
    lines += ["", "## Transition sensitivity at Mach 0.30", "",
              "Mean absolute percentage differences over the five angles at each Reynolds number follow. "
              "The 100% setting allows natural transition. The 4.5% and 5.5% settings test sensitivity around "
              "the nominal strip position. [AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) applies "
              "compressibility corrections to [NeuralFoil](https://github.com/peterdsharpe/NeuralFoil). "
              "NeuralFoil learned from XFOIL, so their agreement cannot establish independent validation.", "",
              "| Method | Re (million) | Trip (% chord) | Lift error (%) | Drag error (%) |",
              "|---|---:|---:|---:|---:|"]
    for r in data["sensitivity"]:
        scores = "incomplete | incomplete" if r["failures"] else f"{r['CL_mape']:.2f} | {r['CD_mape']:.2f}"
        lines.append(f"| {r['solver']} | {r['reynolds']/1e6:g} | {100*r['trip']:g} | {scores} |")
    lines += ["", "## Warnings, risk and follow-up", "",
              f"- Across {tests['attempts']} panel attempts, {len(tests['failures'])} failed, "
              f"{tests['startup_warnings']} had initialization warnings and {tests['terminal_warnings']} "
              "had local warnings during the requested angle calculation. A missing panel result blocks "
              "a three-resolution comparison for that condition. Only complete 270-node sets enter the sensitivity table.",
              *[f"- Failed panel case `{k}`." for k in tests["failures"]],
              "- The SU2 log warnings below are retained for review. Unavailable pressure-drop and time monitors "
              "cannot be used as evidence in this single-wall steady study.",
              *[f"  - {s}" for s in sorted({s for c in study["cases"] for s in c["warnings"]})],
              "- An incorrect ranking can eliminate a promising design. Retain alternatives when the observed "
              "bias, numerical variation or unknown uncertainty could reverse the decision.",
              "- The historical experiment reports repeatability near zero incidence. Those numbers cannot "
              "establish pointwise uncertainty at the angles studied here. No statistical coverage is claimed.",
              *["- "+s for s in data["blockers"]], "",
              "## Evidence inventory for independent review", "",
              "This inventory uses the [2026 NASA handbook](https://standards.nasa.gov/standard/NASA/NASA-HDBK-7009), "
              "especially §§5.5–5.7 and 6 and Appendices B, D, E and F. The older "
              "[NASA-STD-7009B](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) is the normative reference "
              "named by that handbook. Its identifiers organize this voluntary review. Recorded means evidence "
              "exists, partial identifies remaining work and open identifies a missing decision or artifact. "
              "No row represents a compliance ruling.", "",
              "| Section | M&S ID | Subject | Evidence | Finding |", "|---|---:|---|---|---|"]
    for r in handbook["records"]:
        lines.append(f"| {r['section']} | {r['id']} | {r['subject']} | {r['status']} | {r['finding']} |")
    lines += ["", "[Numerical evidence](validation/airfoil_review.json) · [Reproduction steps](validation/README.md)", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("su2", type=Path)
    parser.add_argument("panels", type=Path)
    parser.add_argument("--extensions", type=Path)
    parser.add_argument("--trip-data", type=Path, default=DATA / "trip_sensitivity.json")
    parser.add_argument("--output", type=Path, help="Create a fresh evidence directory, otherwise verify the release")
    args = parser.parse_args()
    data = assess(args.su2, args.panels, args.extensions, args.trip_data)
    document = report(data)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output/"airfoil_review.json").write_text(json.dumps(data, indent=2, allow_nan=False)+"\n", encoding="utf8")
        (args.output/"AIRFOIL_QUALIFICATION.md").write_text(document, encoding="utf8")
    else:
        require(data == read(DATA/"airfoil_review.json"), "recomputed evidence differs")
        require(document == (DATA.parent/"AIRFOIL_QUALIFICATION.md").read_text(encoding="utf8"),
                "recomputed report differs")
    print(data["su2"]["counts"], data["panels"]["inside_screen"])


if __name__ == "__main__":
    main()
