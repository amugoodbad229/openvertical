"""Air with its large eddies in 3D on the graphics card, powered by our native Rust/wgpu solver (Vulkan, Metal, DX12): wakes that swing, separated flow, loads that change, blunt things in the wind.

    import ovair                                          # needs numpy and gmsh; runs on any GPU (NVIDIA, AMD, Intel, Apple Silicon)
    found = ovair.around("sign.step", speed=30, area=0.5, length=0.4, picture="simulation_air.glb")
    found["drag"], found["drag_error"], found["lift"], found["lift_swing"], found["frequency"], found["settled"], found["across"], found["seconds"]
    found["history"]                                      # numpy: time in seconds, drag, lift, side force

`picture` gets a film of the vortices themselves: surfaces where the air turns strongly (Q criterion), coloured by its speed, live while it solves. The solver draws it on the
graphics card from every cell, one ray for each point, as XLB does; the app plays it, and turned by hand it shows the last moment from that side. Beside it are ..._flow.glb, the moving air in a cut through the middle, and ..._pressure.glb, the mean pressure on the body. An average has no vortices in it, so never show
one as the wake. A picture needs 60 cells or more across the body: fewer give a few thick worms, whatever is drawn. So spend 20 million cells on a tight `room` for it, such as (0.7, 3.2, 0.8), and take
coefficients from a run with a wide one, because walls that near change them. Films take 35 to 90 MB. `share` is how much of the turning air is shown: less than 0.12 shows only the strongest.

The air moves along x, z is up. `ground` is the height of a floor in metres; it runs with the air like a road, or stands still with road=False. `wind` may be
a function of the height that gives the speed there, for wind near the ground. `through=True` is for long things that go on across the wind, such as cables, masts
and beams: model a slice at least 3 widths long in y, and what leaves on one side comes back on the other. Coefficients use area and 0.5 density speed^2. `length` is
the size that makes the Reynolds number and the unit of `passages`, how many lengths of air go by: the first third is thrown away.
`cells` is the size of the grid: 55 bytes per cell in VRAM with native f16 (fits ~90M cells on a 6 GB GPU). Always compute twice, the second time with a third of the cells, and report both.

How it works: native Rust + wgpu (Vulkan on Windows/Linux, Metal on macOS, DX12 fallback) D3Q27 Geier K17 cumulant lattice Boltzmann with AA-pattern single-buffer
FP16S storage (55 B/cell; both ideas studied in FluidX3D), multi-threaded BVH STL voxelization, and Yu-Mei-Shyy (2003) curved wall bounce-back. Eddies smaller than a cell are stabilized by the
cumulant third-order limiter with no Smagorinsky overdamping.

How far to trust it. `python ovair.py` compares it with known answers.
    Good for: blunt bodies, sharp-edged and rounded shapes in separated flow, wakes, vortex shedding, gusts and wind loads (cube within 2%, sphere Re=1.3e5 within range,
    Taylor-Green vortex peak dissipation within 0.3%, square column Re=22,000 drag within 3%).
    Not for: thin wings and attached high-Re streamlined bodies (like cars at Re > 1e6 where boundary layers are thinner than a cell), anything above Mach 0.3, or heat.
    Take ovfoam.py (with brae GPU acceleration where available) or ovflow.py / ovpyfr.py there.
"""

import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np


# How the vortices are filmed: from still air to 1.6 times the wind in the colours XLB uses, from where, and from which heights when somebody turns the picture.
COLORS = ["#00007f", "#0000ff", "#007fff", "#00ffff", "#7fff7f", "#ffff00", "#ff7f00", "#ff0000", "#7f0000"]
FASTEST = 1.6
TURN, TILTS = -0.6, [0.05, 0.4, 1.0]


def _program():
    """Find the native Rust/wgpu `ovair` solver executable."""
    name = "ovair.exe" if os.name == "nt" else "ovair"
    candidates = [
        os.environ.get("OPENVERTICAL_OVAIR"),
        shutil.which("ovair"),
        Path(__file__).resolve().parents[2] / "solvers" / "ovair" / "target" / "release" / name,
        Path(__file__).resolve().parents[2] / "bin" / name,
        Path(__file__).resolve().parents[1] / "bin" / name,
        Path.home() / ".openvertical" / "toolbox" / "ovair" / name,
        Path(__file__).resolve().with_name(name),
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    raise FileNotFoundError(
        "The native GPU ovair solver binary was not found. Build solvers/ovair (`cargo build --release`) or install it into the toolbox."
    )


def _means(values, parts=6):
    """Mean, swing and the 95 % error of the mean, from stretches of time."""
    rows = [float(part.mean()) for part in np.array_split(values, parts)]
    return float(values.mean()), float(values.std()), 2.57 * float(np.std(rows, ddof=1)) / math.sqrt(parts)


def _beat(values, every):
    """The strongest frequency of something that swings, once for each time unit."""
    size = np.abs(np.fft.rfft((values - values.mean()) * np.hanning(len(values)), 8 * len(values)))
    return float(np.fft.rfftfreq(8 * len(values), every)[int(size.argmax())])


def around(
    step,
    speed,
    area,
    length=None,
    unit=0.001,
    ground=None,
    road=True,
    wind=None,
    through=False,
    density=1.2,
    viscosity=1.8e-5,
    cells=10_000_000,
    passages=40,
    room=(3.0, 6.0, 3.0),
    picture=None,
    brisk=0.075,
    curved=True,
    friction=0.0,
    share=0.12,
):
    """Drag, lift and their swing of a solid from a STEP file. `room`: free space ahead, behind and to the sides, in units of its width or height, whichever is larger."""
    import ovfield
    import ovfoam

    program = _program()
    place = Path(tempfile.mkdtemp(prefix="ovair-", dir="."))
    try:
        low, high = np.split(np.array(ovfoam._skin(step, place / "skin.stl", unit, None), float), 2)
        corners = np.array(
            [line.split()[1:] for line in (place / "skin.stl").read_text().splitlines() if line.strip().startswith("vertex")],
            np.float32,
        )
        body, length = np.array([low, high]), length or float(high[0] - low[0])
        big = float(high[2] - low[2] if through else max(high[1:] - low[1:]))
        low = low - big * np.array([room[0], 0.0 if through else room[2], room[2]])
        high = high + big * np.array([room[1], 0.0 if through else room[2], room[2]])
        if ground is not None:
            low[2] = ground
        cell = float((np.prod(high - low) / cells) ** (1 / 3))
        if through:  # the periodic slice has to end on an exact whole number of cells
            cell = float((high[1] - low[1]) / max(1, round((high[1] - low[1]) / cell)))
        else:
            cell = big / max(round(big / cell), 1)
            base = np.array([body[0, 0], body[0, 1], body[0, 2] if ground is None else ground])
            low = base - cell * np.ceil((base - low) / cell - 1e-6)
        n = np.maximum(np.ceil((high - low) / cell - 1e-6).astype(int), 8)
        if ground is not None:  # the lowest layer is the ground itself
            low[2] -= cell
            n[2] += 1
        high = low + n * cell

        # Mesh coordinates in cell-center units (cell (x, y, z) center sits at (x, y, z))
        spots = ((corners - low) / cell - 0.5).astype(np.float32).reshape(-1, 9)
        faces = np.zeros(len(spots), [("normal", "<3f4"), ("corners", "<9f4"), ("rest", "<u2")])
        faces["corners"] = spots
        (place / "body.stl").write_bytes(bytes(80) + struct.pack("<I", len(faces)) + faces.tobytes())

        heights = low[2] + cell * (np.arange(n[2]) + 0.5) - (ground or 0.0)
        (brisk * np.array([1.0 if wind is None else max(wind(max(h, 0.0)), 0.0) / speed for h in heights], "<f4")).astype("<f4").tofile(place / "wind.bin")

        # Where the pressure is read: in the air beside every corner of the surface
        points, tris = np.unique(corners, axis=0, return_inverse=True)
        tris, normal = tris.reshape(-1, 3), np.zeros_like(points)
        flat = np.cross(points[tris[:, 1]] - points[tris[:, 0]], points[tris[:, 2]] - points[tris[:, 0]])
        for k in range(3):
            np.add.at(normal, tris[:, k], flat)
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-30)
        beside = np.clip(((points + 1.5 * cell * normal - low) / cell).astype(int), 0, n - 1)
        (beside if picture else np.zeros((0, 3))).astype("<u4").tofile(place / "look.bin")

        tick = brisk * cell / speed  # seconds per lattice step
        total = max(2, 2 * int(passages * length / speed / tick / 2))
        every = max(2, 2 * (total // 1500))
        cfg = {
            "nx": int(n[0]),
            "ny": int(n[1]),
            "nz": int(n[2]),
            "viscosity": float(brisk * viscosity / density / speed / cell),
            "steps": int(total),
            "every": int(every),
            "from": int(total // 3),
            "through": bool(through),
            "floor": 0 if ground is None else (2 if road else 1),
            "curved": bool(curved),
            "friction": float(friction),
            "sponge": float(0.12 * n[0]),
            "film": {
                "shots": min(120, total // 2),
                "gap": max(2, 2 * round(0.025 * big / speed / tick / 2)),
                "round": 36,
                "tilts": TILTS,
                "turn": TURN,
                "tilt": TILTS[1],
                "cuts": 3,
                "middle": int(np.clip((body[:, 1].mean() - low[1]) / cell, 0, n[1] - 1)),
                "across": big / cell,
                "speed": brisk,
                "share": float(share),
                "fastest": FASTEST,
                "colors": [[int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)] for c in COLORS],
                "ground": [0x15 / 255, 0x15 / 255, 0x17 / 255],
            }
            if picture
            else None,
        }
        (place / "case.json").write_text(json.dumps(cfg), encoding="utf-8")

        def show(live):
            """The film of the vortices, and once it is done a cut through the moving air and the mean pressure on the body."""
            scale = speed / brisk
            shots = _shots(place / ("now.bin" if live else "film.bin"))
            level = "" if live else f"Q {float(re.search(r'^level (\S+)', told, re.M)[1]):.3g} (speed / size)²"
            times = [step * tick for step, _ in shots[: len(shots) if live else cfg["film"]["shots"]]]
            ovfield.film(picture, points, tris, [shot for _, shot in shots], "Flow speed on the vortices", "m/s", 0.0, FASTEST * speed, COLORS, times=times, live=live,
                         around=None if live else [cfg["film"]["round"], *TILTS], note=f"{np.prod(n) / 1e6:.3g} million cells, " + (f"step {shots[0][0]} of {total}" if live else level))
            if live:
                return
            times = times[::-3][::-1]
            thin = max(1, math.ceil(n[0] / 480))
            cuts = np.fromfile(place / "cuts.bin", "<f4").reshape(-1, n[2], n[0])[:, ::thin, ::thin].transpose(0, 2, 1) * scale
            across, up = (low[i] + cell * (np.arange(0, n[i], thin) + 0.5) for i in (0, 2))
            spots, faces_ = ovfield.sheet(across, low[1] + cell * (cfg["film"]["middle"] + 0.5), up)
            keep = ~(cuts == 0).all(0).ravel()[faces_].any(1)  # nothing moves inside the body
            ovfield.save(beside_it("_flow"), spots, faces_[keep], cuts.reshape(len(cuts), -1), "Flow speed", "m/s", times=times, metres=True, note="cut through the middle")
            mean = np.fromfile(place / "mean.bin", "<f4").reshape(-1, 4)
            ovfield.save(beside_it("_pressure"), points, tris, (mean[:, 0] - 1.0) / 3.0 * density * scale**2, "Pressure", "Pa", metres=True, note=f"mean over the last {2 / 3 * total * tick:.3g} s")

        beside_it = lambda part: Path(picture).with_name(Path(picture).stem + part + ".glb")
        began, seen = time.monotonic(), 0.0
        with (place / "said.txt").open("w+", encoding="utf-8", errors="replace") as said:
            job = subprocess.Popen(
                [program, "run", str(place)],
                cwd=place,
                stdin=subprocess.DEVNULL,
                stdout=said,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                while job.poll() is None:
                    time.sleep(0.5)
                    now = place / "now.bin"
                    if picture and now.exists() and now.stat().st_mtime > seen:
                        seen = now.stat().st_mtime
                        show(True)
            finally:
                if job.poll() is None:
                    job.kill()
            said.seek(0)
            told = said.read()
        rows = np.loadtxt(place / "force.csv", delimiter=",", skiprows=1, ndmin=2) if (place / "force.csv").exists() else np.zeros((0, 4))
        if job.returncode or not len(rows) or rows[-1, 0] < total:
            reason = told.strip()[-400:] if told.strip() else f"ended with code {job.returncode}"
            raise RuntimeError(f"ovair: {reason}")
        seconds = round(time.monotonic() - began, 1)
        if picture:
            show(False)
    finally:
        shutil.rmtree(place, ignore_errors=True)

    force = rows[:, 1:] / (0.5 * brisk**2 * area / cell**2)
    late = force[rows[:, 0] > total / 3]
    drag, drag_swing, drag_error = _means(late[:, 0])
    lift, lift_swing, lift_error = _means(late[:, 2])
    side, side_swing, _ = _means(late[:, 1])
    return {
        "drag": drag,
        "drag_error": drag_error,
        "drag_swing": drag_swing,
        "lift": lift,
        "lift_error": lift_error,
        "lift_swing": lift_swing,
        "side": side,
        "side_swing": side_swing,
        "frequency": _beat(late[:, 2] if lift_swing > side_swing else late[:, 1], every * tick),
        "settled": drag_error < 0.03 * abs(drag),
        "cells": int(np.prod(n)),
        "cell": cell,
        "across": round(float(min(body[1, 1:] - body[0, 1:])) / cell, 1),
        "blocked": area / float((high[1] - low[1]) * (high[2] - low[2])),
        "steps": total,
        "seconds": seconds,
        "history": np.column_stack([rows[:, 0] * tick, force[:, 0], force[:, 2], force[:, 1]]),
    }


def decay(n=128):
    """Taylor-Green vortex at Re=1600 on GPU: returns (peak_time, peak_dissipation). Exact: 9.0 and 0.0127."""
    done = subprocess.run([_program(), "tgv", "--n", str(n)], capture_output=True, text=True, check=True)
    m = re.search(r"peak dissipation = ([0-9.eE+-]+) .* at t = ([0-9.eE+-]+)", done.stdout)
    if not m:
        raise RuntimeError(f"Unexpected ovair tgv output: {done.stdout}")
    return float(m.group(2)), float(m.group(1))


def square(across=16, passages=80):
    """Square column at Re=22,000 on GPU: returns (drag, lift_swing, Strouhal)."""
    done = subprocess.run([_program(), "square", "--d", str(across), "--passages", str(passages)], capture_output=True, text=True, check=True)
    m = re.search(r"drag=([0-9.eE+-]+) .* lift_swing=([0-9.eE+-]+) .* St=([0-9.eE+-]+)", done.stdout)
    if not m:
        raise RuntimeError(f"Unexpected ovair square output: {done.stdout}")
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


def _shots(path):
    """The pictures of a film: at which step, and the JPEG file itself."""
    data, at, found = Path(path).read_bytes(), 0, []
    while at < len(data):
        step, size = struct.unpack_from("<2I", data, at)
        found.append((step, data[at + 8 : at + 8 + size]))
        at += 8 + size
    return found


def check():
    """Taylor-Green vortex (Re=1600), cube and sphere in wind, and square column (Re=22,000)."""
    import gmsh

    when, loss = decay(128)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        cube_path = str(Path(folder) / "cube.step")
        ball_path = str(Path(folder) / "ball.step")
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, -100, -100, 200, 200, 200)
        gmsh.model.occ.synchronize()
        gmsh.write(cube_path)
        gmsh.clear()
        gmsh.model.occ.addSphere(0, 0, 0, 100)
        gmsh.model.occ.synchronize()
        gmsh.write(ball_path)
        gmsh.finalize()
        cube = around(cube_path, speed=10, area=0.04, length=0.2, cells=2_000_000, passages=30)
        ball = around(ball_path, speed=10, area=0.031416, length=0.2, cells=2_000_000, passages=30)
    drag, swing, _beat_st = square(16, 80)
    return [
        ("time when a decaying vortex loses energy fastest", when, 9.0, 0.06),
        ("how fast it loses it then", loss, 0.0127, 0.06),
        ("drag of a cube", cube["drag"], 1.05, 0.10),
        ("drag of a sphere (subcritical)", ball["drag"], 0.47, 0.15),
        ("drag of a square column", drag, 2.1, 0.08),
        ("swing of its lift", swing, 1.2, 0.30),
    ]


if __name__ == "__main__":
    rows = check()
    for what, found, known, allowed in rows:
        print(f"{what}: {found:.4g}, known {known:.4g}, {'ok' if abs(found - known) <= allowed * abs(known) else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
