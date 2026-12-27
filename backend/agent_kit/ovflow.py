"""Air, gas and water around and through things, with SU2: lift, drag, pressure, shocks, heat.

    import ovflow
    ovflow.around(outline, "wing.su2", length=0.3)              # a section in 2D, outline in metres
    found = ovflow.solve("wing.su2", "flow", speed=40, angle=4, area=0.3, length=0.3, picture="simulation_air.glb")
    found["lift"], found["drag"], found["settled"], found["y_plus"]

Any mesh works that gmsh writes as .su2 with named boundaries (physical groups). `around` names them wall and far. Units are SI everywhere. Coefficients use area (2D: chord times 1 m) and 0.5 density speed^2.

    solve(..., mach=2.0, pressure=101325, temperature=288)   gas that compresses, needed above Mach 0.3
    solve(..., friction=False)                               no friction and no turbulence: shocks, wave drag, a first look
    solve(..., bounds={"inlet": ("INLET", 300, 2e5, 1, 0, 0), "outlet": ("OUTLET", 5e4)})   for what flows through a thing
    solve(..., walls={"plate": ("ISOTHERMAL", 330)})         walls are ("HEATFLUX", 0) unless told otherwise
    solve(..., AXISYMMETRIC="YES", ITER=2000)                any option of SU2, over what is set here
    solve(..., time=(0.01, 400))                             flow that changes: 400 steps of 0.01 s, see below
    outside("wing.step", "wing.su2", plane=0.0)              a whole wing or body in fast gas, for friction=False

Options of SU2 that were tried here and work. The numbers are examples, choose yours from the flow:
    a layer that is still smooth at the nose     SA_OPTIONS="BCM", FREESTREAM_TURBULENCEINTENSITY=0.001, CFL_NUMBER=100, ITER=3000   (KIND_TRANS_MODEL="LM" never settled)
    start from another answer                    copy its restart.csv into the new folder as solution.csv, then RESTART_SOL="YES", SOLUTION_FILENAME="solution", READ_BINARY_RESTART="NO"
    a shock that may swing                       SA_OPTIONS="COMPRESSIBILITY" starts and runs; plain SA often shows no swing
    a grid that pitches, f in hertz              time=, GRID_MOVEMENT="RIGID_MOTION", MACH_MOTION=mach, MOTION_ORIGIN="0.25 0 0", PITCHING_OMEGA=f"0 0 {2 * pi * f}", PITCHING_AMPL="0 0 1.0"
    a gust                                       time=, WIND_GUST="YES", GUST_TYPE="ONE_M_COSINE", GUST_DIR="Y_DIR", GUST_WAVELENGTH=, GUST_PERIODS=1, GUST_AMPL=, GUST_BEGIN_TIME=0, GUST_BEGIN_LOC=,
                                                 and the grid motion above with PITCHING_OMEGA="0 0 0", PITCHING_AMPL="0 0 0", or SU2 stops without a word
    heat through a wall                          walls={"wall": ("ISOTHERMAL", 300)}, CONV_CAUCHY_EPS=1e-7, ITER=4000, then Heat_Flux in surface()
With time= every step gets up to 60 inner steps. If history() shows many that needed all 60, the step is too long. Below about Mach 0.2 use speed=, not mach=: the solver for gas damps vortices away.

How far to trust it. `python ovflow.py` compares a wing section and a shock with known answers. Always repeat with a mesh twice as fine
(fine=2) and report both.
    A section in 2D: lift within 2 %, drag within 10 to 20 % on the default mesh, 25 % on a coarse one. Under a minute or two.
    Shocks and nozzles: pressures within 1 %.
    A whole wing below Mach 0.7: lift and induced drag from ovaero.lattice, friction from the section at that lift.
    A whole wing or body above Mach 0.3: outside() without friction. Lift and shocks are good, friction has to be added by hand.
    Near the highest lift of a section drag was 30 % too high, behind it nothing can be trusted. A low Reynolds number with BCM: lift and drag within 3 %.
    Heat and friction on a plate at Mach 2 within 3 %. A pitching section: size of the swing within 1 % of theory, 5 degrees late. A rounded gust: peak 7 % below theory.
    A body in 3D in slow air belongs to ovfoam.py. SU2 gives far too much drag there on any mesh this computer can hold.
One turbulence model (Spalart-Allmaras) unless told otherwise. Behind blunt things the wake swings and "settled" is often False. Say so.
"""

import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time as clock

import ovfoam

AIR = {"density": 1.2, "viscosity": 1.8e-5}
STEADY = 0.005  # lift and drag may move by this much of the larger one over the last fifth of the way


def first_cell(speed, length, density=1.2, viscosity=1.8e-5, y_plus=1.0):
    """How thick the first layer on a wall has to be, in metres, from the friction of a flat plate."""
    reynolds = density * speed * length / viscosity
    friction = speed * math.sqrt(0.5 * 0.026 / reynolds ** (1 / 7))
    return y_plus * viscosity / density / friction


def _layers(first, thick, ratio):
    """Heights of the layers on a wall, each `ratio` times the last."""
    heights, step = [first], first
    while heights[-1] < thick:
        step *= ratio
        heights.append(heights[-1] + step)
    return heights


def around(outline, path, length=1.0, speed=50.0, far=None, fine=1.0, y_plus=0.25, **fluid):
    """A mesh around a closed 2D outline [(x, y), ...] in metres, with thin y+ < 1 layers on the wall. Corners sharper than 60 degrees get a fan."""
    import gmsh
    import numpy as np

    ring = np.asarray(outline, float)
    if np.allclose(ring[0], ring[-1]):
        ring = ring[:-1]
    middle, far = (ring.min(0) + ring.max(0)) / 2, far or 300 * length
    ahead, behind = np.roll(ring, -1, 0) - ring, ring - np.roll(ring, 1, 0)
    bend = np.degrees(np.abs((np.arctan2(*ahead.T[::-1]) - np.arctan2(*behind.T[::-1]) + np.pi) % (2 * np.pi) - np.pi))
    corners = np.flatnonzero(bend > 30)
    if len(corners) == 0:
        corners = np.array([int(ring[:, 0].argmax())])
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        g, m = gmsh.model.geo, gmsh.model.mesh
        points = [g.addPoint(x, y, 0) for x, y in ring]
        sides = []
        if len(corners) == 1:  # one sharp end, such as an airfoil: meshed from both ends of its two sides
            far_end = int(np.hypot(*(ring - ring[corners[0]]).T).argmax())
            corners = np.sort(np.append(corners, far_end))
        for a, b in zip(corners, np.roll(corners, -1)):
            run = [points[i % len(ring)] for i in range(a, (b if b > a else b + len(ring)) + 1)]
            sides.append(g.addSpline(run) if len(run) > 2 else g.addLine(*run))
        centre = g.addPoint(*middle, 0)
        rim = [g.addPoint(middle[0] + far * math.cos(t), middle[1] + far * math.sin(t), 0) for t in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
        arcs = [g.addCircleArc(rim[i], centre, rim[(i + 1) % 4]) for i in range(4)]
        air = g.addPlaneSurface([g.addCurveLoop(arcs), g.addCurveLoop(sides, reorient=True)])
        g.synchronize()
        whole = sum(_long(gmsh, s) for s in sides)
        for s in sides:
            count = max(16, round(500 * fine * _long(gmsh, s) / whole))
            m.setTransfiniteCurve(s, count, "Bump", 0.03 if count > 60 else 0.2)
        away = m.field.add("Distance")
        m.field.setNumbers(away, "CurvesList", sides)
        m.field.setNumber(away, "Sampling", 400)
        size = m.field.add("Threshold")
        for key, value in {"InField": away, "SizeMin": 0.004 * length / fine, "SizeMax": far / 8 / max(1.0, fine ** 0.5), "DistMin": 0.05 * length, "DistMax": far}.items():
            m.field.setNumber(size, key, value)
        m.field.setAsBackgroundMesh(size)
        thin = m.field.add("BoundaryLayer")
        m.field.setNumbers(thin, "CurvesList", sides)
        fans = [points[i] for i in np.flatnonzero(bend > 60)]
        if fans:
            m.field.setNumbers(thin, "FanPointsList", fans)
        # Refine wall-normal growth ratio alongside tangential resolution so 2D element counts scale ~ fine^2 (GCI r >= 1.3)
        bl_ratio = 1.0 + 0.16 / (fine ** 0.5)
        for key, value in {"Size": first_cell(speed, length, y_plus=y_plus, **fluid) / fine, "Ratio": bl_ratio, "Quads": 1}.items():
            m.field.setNumber(thin, key, value)
        m.field.setAsBoundaryLayer(thin)
        gmsh.option.setNumber("Mesh.BoundaryLayerFanElements", max(12, round(15 * fine)))
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.model.addPhysicalGroup(1, sides, name="wall")
        gmsh.model.addPhysicalGroup(1, arcs, name="far")
        gmsh.model.addPhysicalGroup(2, [air], name="air")
        for thick in (0.025, 0.015, 0.008, 0.004):  # thick layers cross each other at the thin tail of some sections
            m.field.setNumber(thin, "Thickness", thick * length)
            try:
                m.generate(2)
                break
            except Exception:
                if thick == 0.004:
                    raise
                m.clear()
        gmsh.write(str(path))
        return len(m.getNodes()[0])
    finally:
        gmsh.finalize()


def outside(step, path, plane=None, unit=0.001, fine=1.0, far=None):
    """A mesh around a solid from a STEP file, for fast gas without friction: solve(..., mach=0.84, friction=False). x points back, z is up, and `unit` is metres per
    unit of the file. plane=0.0 keeps the side y > 0 of something symmetric, or of a wing that starts there. The result has the boundaries wall, far and symmetry. Returns the number of points."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Geometry.OCCScaling", unit)
        occ, m = gmsh.model.occ, gmsh.model.mesh
        solids = [part for part in occ.importShapes(str(step)) if part[0] == 3]
        occ.synchronize()
        box = gmsh.model.getBoundingBox(-1, -1)
        big = max(box[i + 3] - box[i] for i in range(3))
        middle, far = [(box[i] + box[i + 3]) / 2 for i in range(3)], far or 15 * big
        half, middle[1] = plane is not None, middle[1] if plane is None else plane
        air = [(3, occ.addSphere(*middle, far))]
        if half:
            air = occ.intersect(air, [(3, occ.addBox(middle[0] - 2 * far, plane, middle[2] - 2 * far, 4 * far, 2 * far, 4 * far))])[0]
        occ.cut(air, solids)
        occ.synchronize()
        names = {"wall": [], "far": [], "symmetry": []}
        for _, face in gmsh.model.getEntities(2):
            low, high = gmsh.model.getBoundingBox(2, face)[:3], gmsh.model.getBoundingBox(2, face)[3:]
            wide = max(h - l for l, h in zip(low, high))
            on_plane = half and abs(low[1] - plane) < 1e-5 * far and abs(high[1] - plane) < 1e-5 * far
            names["symmetry" if on_plane else "far" if wide > far else "wall"].append(face)
        edges = [edge for _, edge in gmsh.model.getBoundary([(2, face) for face in names["wall"]], combined=False, oriented=False)]
        fields = []
        for kind, tags, near, reach in (("SurfacesList", names["wall"], big / 50, 0.05 * big), ("CurvesList", edges, big / 250, 0.01 * big)):
            away, size = m.field.add("Distance"), m.field.add("Threshold")
            m.field.setNumbers(away, kind, tags)
            m.field.setNumber(away, "Sampling", 100)
            for key, value in {"InField": away, "SizeMin": near / fine, "SizeMax": far / 6, "DistMin": reach, "DistMax": far}.items():
                m.field.setNumber(size, key, value)
            fields.append(size)
        least = m.field.add("Min")
        m.field.setNumbers(least, "FieldsList", fields)
        m.field.setAsBackgroundMesh(least)
        for option, value in {"MeshSizeExtendFromBoundary": 0, "MeshSizeFromPoints": 0, "MeshSizeFromCurvature": 24, "MeshSizeMin": big / 1000 / fine, "Algorithm3D": 10}.items():
            gmsh.option.setNumber("Mesh." + option, value)
        for name, faces in names.items():
            if faces:
                gmsh.model.addPhysicalGroup(2, faces, name=name)
        gmsh.model.addPhysicalGroup(3, [tag for _, tag in gmsh.model.getEntities(3)], name="air")
        m.generate(3)
        gmsh.write(str(path))
        return len(m.getNodes()[0])
    finally:
        gmsh.finalize()


def _long(gmsh, curve):
    import numpy as np

    low, high = (v[0] for v in gmsh.model.getParametrizationBounds(1, curve))
    spots = gmsh.model.getValue(1, curve, np.linspace(low, high, 200)).reshape(-1, 3)
    return float(np.hypot(*np.diff(spots, axis=0)[:, :2].T).sum())


def solve(mesh, folder, speed=None, angle=0.0, slip=0.0, area=1.0, length=1.0, density=1.2, viscosity=1.8e-5, mach=None, pressure=101325.0, temperature=288.15,
          friction=True, walls=None, far=("far",), symmetry=("symmetry", "ground"), bounds=None, about=(0.0, 0.0, 0.0), picture=None, what="speed", threads=None, wait=3600, time=None, **more):
    """Runs SU2 until lift and drag stand still. A road that moves with the air holds nothing back, so it counts as symmetry.
    time=(seconds of a step, number of steps) computes a flow that changes; lift and drag are then the mean of the second half, and settled is None: judge it from history()."""
    program = shutil.which("SU2_CFD")
    if not program:
        raise SystemExit("SU2 is not in the toolbox yet.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    text = Path(mesh).read_text(encoding="utf-8")
    flat = "NDIME= 2" in text[:200] or "NDIME=2" in text[:200]
    named = [line.split("=")[1].strip() for line in text.splitlines() if line.startswith("MARKER_TAG")]
    walls = walls or {"wall": ("HEATFLUX", 0.0)}
    listed = lambda names: "( " + ", ".join(map(str, names)) + " )"
    a, b = math.radians(angle), math.radians(slip)
    way = (math.cos(a), math.sin(a), 0.0) if flat else (math.cos(a) * math.cos(b), math.sin(b), math.sin(a) * math.cos(b))
    gas = mach is not None
    told = {
        "SOLVER": ("" if gas else "INC_") + ("RANS" if friction else "EULER"), "KIND_TURB_MODEL": "SA" if friction else "NONE",
        "AOA": angle, "SIDESLIP_ANGLE": slip, "REF_AREA": area, "REF_LENGTH": length, "REF_ORIGIN_MOMENT_X": about[0], "REF_ORIGIN_MOMENT_Y": about[1], "REF_ORIGIN_MOMENT_Z": about[2],
        "NUM_METHOD_GRAD": "GREEN_GAUSS" if flat else "WEIGHTED_LEAST_SQUARES", "MUSCL_FLOW": "YES",  # each is the more accurate one there, and the other way round 2D diverges
        "SLOPE_LIMITER_FLOW": ("VENKATAKRISHNAN" if flat else "VENKATAKRISHNAN_WANG") if (gas or "BCM" in str(more.get("SA_OPTIONS", ""))) else "NONE", "VENKAT_LIMITER_COEFF": 0.1 if flat else 0.05, "TIME_DISCRE_FLOW": "EULER_IMPLICIT",
        "LINEAR_SOLVER": "FGMRES", "LINEAR_SOLVER_PREC": "ILU", "LINEAR_SOLVER_ERROR": 0.01, "LINEAR_SOLVER_ITER": 25, "ITER": 2000,
        "CONV_FIELD": "( LIFT, DRAG )", "CONV_STARTITER": 100, "CONV_CAUCHY_ELEMS": 100, "CONV_CAUCHY_EPS": 1e-5,  # tight Cauchy stops only when drag has settled
        "MARKER_MONITORING": listed(walls), "MARKER_PLOTTING": listed(walls), "MESH_FILENAME": "mesh.su2", "CONV_FILENAME": "history",
        "HISTORY_OUTPUT": "( ITER, RMS_RES, AERO_COEFF )", "SCREEN_OUTPUT": "( INNER_ITER, LIFT, DRAG )", "OUTPUT_FILES": "( RESTART_ASCII, SURFACE_CSV )", "OUTPUT_WRT_FREQ": 50, "WRT_RESTART_COMPACT": "NO",
        "VOLUME_OUTPUT": "( COORDINATES, SOLUTION, PRIMITIVE )",
    }
    if gas:
        told |= {"MACH_NUMBER": mach, "FREESTREAM_PRESSURE": pressure, "FREESTREAM_TEMPERATURE": temperature, "INIT_OPTION": "TD_CONDITIONS", "FREESTREAM_OPTION": "TEMPERATURE_FS",
                 "REF_DIMENSIONALIZATION": "DIMENSIONAL", "CONV_NUM_METHOD_FLOW": "ROE" if friction or mach < 1.5 else "AUSMPLUSUP2",
                 "CFL_NUMBER": 10, "CFL_ADAPT": "YES", "CFL_ADAPT_PARAM": "( 0.5, 1.1, 1.0, 50.0, 0.001 )"}
    else:
        told |= {"INC_DENSITY_MODEL": "CONSTANT", "INC_ENERGY_EQUATION": "NO", "INC_DENSITY_INIT": density, "INC_VELOCITY_INIT": listed(speed * v for v in way), "INC_NONDIM": "DIMENSIONAL",
                 "VISCOSITY_MODEL": "CONSTANT_VISCOSITY", "MU_CONSTANT": viscosity, "CONV_NUM_METHOD_FLOW": "FDS", "CFL_NUMBER": 100 if friction and flat else 50}
    if not friction and more.get("AXISYMMETRIC") == "YES":  # SU2 8.6 crashes on it without any friction, so it gets next to none
        told |= {"SOLVER": told["SOLVER"].replace("EULER", "NAVIER_STOKES"), "VISCOSITY_MODEL": "CONSTANT_VISCOSITY", "MU_CONSTANT": 1e-9}
    if time:
        del told["ITER"]
        told |= {"TIME_DOMAIN": "YES", "TIME_MARCHING": "DUAL_TIME_STEPPING-2ND_ORDER", "TIME_STEP": time[0], "TIME_ITER": time[1], "MAX_TIME": 1e9, "OUTPUT_WRT_FREQ": time[1],
                 "INNER_ITER": 60, "CONV_FIELD": "REL_RMS_DENSITY" if gas else "REL_RMS_PRESSURE", "CONV_RESIDUAL_MINVAL": -3 if gas else -2, "CONV_STARTITER": 0}  # every step settles before the next
        if not gas:
            told["CFL_NUMBER"] = 50  # with 1000 the steps never settle and the drag swings by ten times its size
    if friction:
        told |= {"CONV_NUM_METHOD_TURB": "SCALAR_UPWIND", "MUSCL_TURB": "YES", "TIME_DISCRE_TURB": "EULER_IMPLICIT"}
    lines: dict[str, list] = {}
    for name, (kind, *numbers) in ({n: w if friction else ("EULER",) for n, w in walls.items()}
                                   | {n: ("FAR",) for n in far if n in named} | {n: ("SYM",) for n in symmetry if n in named} | (bounds or {})).items():
        if name not in named:
            raise ValueError(f"The mesh has no boundary {name}. It has {', '.join(named)}.")
        lines.setdefault("MARKER_" + kind, []).extend([name, *numbers])
    left = set(named) - {n for names in lines.values() for n in names if isinstance(n, str)}
    if left:
        raise ValueError(f"Nothing is said about {', '.join(sorted(left))}.")
    told |= {key: listed(names) for key, names in lines.items()} | more
    (folder / "flow.cfg").write_text("".join(f"{key}= {value}\n" for key, value in told.items()), encoding="utf-8")
    if Path(mesh).resolve() != (folder / "mesh.su2").resolve():
        shutil.copyfile(mesh, folder / "mesh.su2")  # SU2 takes no path with a colon or a space
    for old in [folder / "history.csv", *folder.glob("restart*.csv"), *folder.glob("surface*.csv")]:
        old.unlink(missing_ok=True)
    began, seen = clock.monotonic(), 0.0
    with open(folder / "log.txt", "w", encoding="utf-8") as log:
        proc = subprocess.Popen([program, "-t", str(threads or ovfoam.cores()), "flow.cfg"], cwd=folder, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            while proc.poll() is None:
                clock.sleep(0.25)
                if clock.monotonic() - began > wait:
                    proc.terminate()
                wrote = (folder / "restart.csv").stat().st_mtime if picture and (folder / "restart.csv").exists() else 0
                if wrote > seen:
                    seen = wrote
                    _draw(mesh, folder, picture, what, live=True)
        finally:
            if proc.poll() is None:
                proc.kill()
    if proc.returncode != 0:
        tail = (folder / "log.txt").read_text(encoding="utf-8", errors="replace")[-600:]
        raise RuntimeError(f"SU2 exited with {proc.returncode}. Partial output excluded. {tail}")
    for name in ("restart", "surface") if time else ():  # the last moment, under the usual name
        for last in sorted(folder.glob(f"{name}_*.csv"))[-1:]:
            last.replace(folder / f"{name}.csv")
    rows = history(folder)
    if not rows or not all(math.isfinite(rows[-1][k]) for k in ("CL", "CD")) or abs(rows[-1]["CD"]) > 1e6:
        said = [line for line in (folder / "log.txt").read_text(encoding="utf-8", errors="replace").splitlines() if line.strip(" -")]
        at = next((i for i, line in enumerate(said) if line.startswith("Error in")), len(said) - 2)
        raise RuntimeError(f"SU2 found no flow: {' '.join(said[at + 1:at + 3])} If it diverged, look at the mesh first, then try a lower CFL_NUMBER.")
    if picture:
        _draw(mesh, folder, picture, what, live=False)
    skin = surface(folder)
    last = rows[-1]
    if time:
        last = {key: sum(row[key] for row in rows[len(rows) // 2:]) / len(rows[len(rows) // 2:]) for key in last}
    return {"lift": last["CL"], "drag": last["CD"], "side": last.get("CSF", 0.0), "moment": last["CMz" if flat else "CMy"], "settled": None if time else _settled(folder), "steps": len(rows),
            "y_plus": max((r.get("Y_Plus", 0.0) for r in skin), default=None), "seconds": round(clock.monotonic() - began, 1)}


def _table(path):
    try:
        with open(path, encoding="utf-8", newline="") as file:
            rows = [[c.strip().strip('"').strip() for c in line] for line in csv.reader(file)]
    except OSError:
        return []
    names, out = rows[0] if rows else [], []
    for row in rows[1:]:
        try:
            out.append(dict(zip(names, map(float, row), strict=True)))
        except ValueError:
            continue  # the line that is being written right now
    return out


def history(folder):
    """Lift (CL), drag (CD) and the rest at every step."""
    return _table(Path(folder) / "history.csv")


def surface(folder):
    """Every point of the walls: x, y, Pressure_Coefficient, Skin_Friction_Coefficient_x, Y_Plus, Heat_Flux."""
    return _table(Path(folder) / "surface.csv")


def volume(folder):
    """Every point of the mesh, in the mesh's order."""
    return _table(Path(folder) / "restart.csv")


def _settled(folder):
    rows = history(folder)
    if len(rows) < 20:
        return False
    tail = rows[-max(10, len(rows) // 5):]
    size = max(abs(tail[-1]["CD"]), abs(tail[-1]["CL"]) * 0.02, 1e-9)
    return all(max(r[k] for r in tail) - min(r[k] for r in tail) < STEADY * max(abs(tail[-1][k]), size) for k in ("CL", "CD"))


_MESHES = {}


def read(mesh):
    """Points, elements by their number of corners, and the elements of every named boundary."""
    import numpy as np

    key = (str(Path(mesh).resolve()), Path(mesh).stat().st_mtime)
    if key in _MESHES:
        return _MESHES[key]
    lines, i, points, cells, named = Path(mesh).read_text(encoding="utf-8").splitlines(), 0, None, {}, {}
    corners = {3: 2, 5: 3, 9: 4, 10: 4, 12: 8, 13: 6, 14: 5}
    while i < len(lines):
        head, _, value = lines[i].partition("=")
        i += 1
        if head == "NPOIN":
            count = int(value.split()[0])
            points = np.array([line.split() for line in lines[i:i + count]], float)
        elif head in ("NELEM", "MARKER_ELEMS"):
            count = int(value.split()[0])
            home = cells if head == "NELEM" else named.setdefault(tag, {})
            for line in lines[i:i + count]:
                kind, *nodes = map(int, line.split())
                home.setdefault(kind, []).append(nodes[:corners[kind]])
        elif head == "MARKER_TAG":
            tag = value.strip()
            continue
        else:
            continue
        i += count
    flat = "2" in next(line for line in lines if line.startswith("NDIME"))
    tidy = lambda some: {kind: np.array(nodes) for kind, nodes in some.items()}
    _MESHES.clear()
    _MESHES[key] = points[:, :2 if flat else 3], tidy(cells), {name: tidy(some) for name, some in named.items()}
    return _MESHES[key]


def _triangles(cells):
    import numpy as np

    return np.concatenate([nodes if nodes.shape[1] == 3 else np.concatenate([nodes[:, [0, 1, 2]], nodes[:, [0, 2, 3]]]) for kind, nodes in cells.items() if kind in (5, 9)])


def amount(rows, what):
    """speed, pressure, mach or temperature at every point, with its unit."""
    import numpy as np

    of = lambda name: np.array([r[name] for r in rows])
    if what == "speed":
        if "Velocity_x" in rows[0]:
            return np.sqrt(sum(of(k) ** 2 for k in ("Velocity_x", "Velocity_y", "Velocity_z") if k in rows[0])), "m/s"
        return np.sqrt(sum(of(k) ** 2 for k in ("Momentum_x", "Momentum_y", "Momentum_z") if k in rows[0])) / of("Density"), "m/s"
    return of({"pressure": "Pressure", "mach": "Mach", "temperature": "Temperature"}[what]), {"pressure": "Pa", "mach": "", "temperature": "K"}[what]


def _draw(mesh, folder, path, what, live):
    """The flow near the thing in 2D, the pressure on its walls in 3D."""
    import numpy as np

    import ovfield

    try:
        points, cells, named = read(mesh)
        rows = volume(folder)
        if len(rows) != len(points):
            return  # it is being written
        flat = points.shape[1] == 2
        rows.sort(key=lambda r: r["PointID"])
        values, unit = amount(rows, what if flat else "pressure")
        walls = np.unique(np.concatenate([nodes.ravel() for name, some in named.items() if name not in ("far", "symmetry", "ground") for nodes in some.values()]))
        low, high = points[walls].min(0), points[walls].max(0)
        if flat:
            room = 0.6 * max(high - low)
            faces = _triangles(cells)
        else:
            near = np.zeros(len(points), bool)
            near[walls] = True
            faces = np.concatenate([_triangles(some) for name, some in named.items() if name not in ("far", "symmetry", "ground")])
            faces = faces[near[faces].all(1)]
        if flat:
            faces = faces[((points[faces].max(1) > low - room) & (points[faces].min(1) < high + room * np.array([2.5, 1]))).all(1)]
            points = np.clip(points, low - room, high + room * np.array([2.5, 1]))  # a straight edge
        used, faces = np.unique(faces, return_inverse=True)
        name = {"speed": "Flow speed", "pressure": "Pressure", "mach": "Mach number", "temperature": "Temperature"}[what if flat else "pressure"]
        ovfield.save(path, points[used] if not flat else points[used] @ np.array([[1, 0, 0], [0, 0, 1.0]]), faces.reshape(-1, 3), values[used], name, unit, metres=True, live=live,
                     note=f"{len(points):,} points, step {len(history(folder)):,}")
    except (OSError, ValueError, KeyError) as error:  # a picture must never end a simulation
        print(f"No picture: {error}", file=sys.stderr)


def check():
    """Rows of (what, found, known answer, allowed relative difference), in the current folder. About a minute."""
    import gmsh
    import numpy as np

    # NACA 0012 at 10 degrees, Reynolds number 6 million: NASA's turbulence modelling resource (exact closed-TE definition, CFL3D SA).
    s = 0.5 * (1 - np.cos(np.linspace(0, math.pi, 201)))
    scale = 1.008930411365
    xs = s * scale
    y = 0.6 * (0.2969 * np.sqrt(xs) - 0.1260 * xs - 0.3516 * xs**2 + 0.2843 * xs**3 - 0.1015 * xs**4) / scale
    y[-1] = 0
    around(np.concatenate([np.stack([s, y], 1), np.stack([s, -y], 1)[-2:0:-1]])[::-1], "section.su2", speed=50, viscosity=1e-5, fine=1.0)
    wing = solve("section.su2", "section", speed=50, viscosity=1e-5, angle=10)
    # Mach 2 against a slope of 10 degrees: the oblique shock relations.
    turn, g = math.radians(10), 1.4
    low, high = math.radians(31), math.radians(60)
    for _ in range(60):
        beta = (low + high) / 2
        turned = 2 / math.tan(beta) * (4 * math.sin(beta) ** 2 - 1) / (4 * (g + math.cos(2 * beta)) + 2)
        low, high = (beta, high) if turned < math.tan(turn) else (low, beta)
    jump = 1 + 2 * g / (g + 1) * (4 * math.sin(low) ** 2 - 1)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        geo = gmsh.model.geo
        points = [geo.addPoint(*p, 0, 0.015) for p in ((-0.3, 0), (0, 0), (1, math.tan(turn)), (1, 1.2), (-0.3, 1.2))]
        lines = [geo.addLine(points[i], points[(i + 1) % 5]) for i in range(5)]
        inside = geo.addPlaneSurface([geo.addCurveLoop(lines)])
        geo.synchronize()
        for name, tags in {"symmetry": lines[:1], "wall": lines[1:2], "out": lines[2:3], "far": lines[3:]}.items():
            gmsh.model.addPhysicalGroup(1, tags, name=name)
        gmsh.model.addPhysicalGroup(2, [inside], name="air")
        gmsh.model.mesh.generate(2)
        gmsh.write("slope.su2")
    finally:
        gmsh.finalize()
    slope = solve("slope.su2", "slope", mach=2.0, friction=False, bounds={"out": ("OUTLET", 1000)})
    middle = [row["Pressure"] for row in surface("slope") if 0.3 < row["x"] < 0.8]
    return [("lift of a wing section at 10 degrees", wing["lift"], 1.0909, 0.03), ("its drag", wing["drag"], 0.01231, 0.12),
            ("pressure behind a shock, times the one before", sum(middle) / len(middle) / 101325, jump, 0.01),
            ("wave drag", slope["drag"], (jump - 1) / (0.5 * g * 4) * math.tan(turn), 0.03)]


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        rows = check()
        os.chdir(Path(__file__).parent)
    for what, found, known, allowed in rows:
        print(f"{what}: {found:.4g}, known {known:.4g}, {'ok' if abs(found - known) <= allowed * abs(known) else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
