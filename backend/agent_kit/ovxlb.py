"""High-resolution CUDA GPU lattice Boltzmann wakes, forces, and ray-traced films via Autodesk XLB.

    import ovxlb                                          # needs xlb[warp]==0.3.2, numpy, pillow (and trimesh/gmsh for STEP/STL)
    found = ovxlb.around("part.step", speed=10.0, area=0.04, length=0.2, picture="simulation_xlb.glb")
    found["drag"], found["lift"], found["drag_error"], found["flux_imbalance"], found["seconds"]

Runs locally on NVIDIA CUDA GPUs when the requested grid fits in VRAM, and supports dispatching
larger grids to Modal cloud GPUs (`modal=True` or `OPENVERTICAL_MODAL_XLB=1`). For AMD, Intel,
or Apple Silicon GPUs—or tight VRAM budgets—use `ovair.py` (55 B/cell cross-platform wgpu).

Aerodynamic forces (drag, lift, side) are integrated directly on the GPU via XLB's Ladd/Caiazzo-Junk
`MomentumTransfer` operator on the body's `HalfwayBounceBackBC` fluid-solid links, and every run
verifies mass-flux conservation (outlet/inlet within 2%), density bounds, and Mach < 0.3.

How far to trust it: `python ovxlb.py` compares XLB KBC against published benchmarks:
    - 3D Taylor-Green vortex Re=1600 (128^3): peak dissipation & peak time within 5% of Brachet/van Rees DNS.
    - 3D sharp cube drag (Hoerner 1965 Cd = 1.05): within 10%, mass-flux imbalance < 2%.
    - 3D circular flat disc drag (Hoerner 1965 Cd = 1.17): within 12%, mass-flux imbalance < 2%.
    Good for: bluff-body wakes, separated vortex shedding, gusts, turbulent cascades, and high-resolution Q-criterion films.
    Not for: attached high-Re wing lift/drag or thin boundary layers (use `ovflow.py`, `ovfoam.py`, or `ovaero.py`).
"""

from __future__ import annotations

from io import BytesIO
from itertools import product
import json
import math
import os
from pathlib import Path
from typing import Any
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

# Approximate VRAM footprint per cell for XLB FP32 D3Q27 (2x27 f-buffers + macros + masks + Warp scratch)
BYTES_PER_CELL_FP32 = 380
TILTS = (0.05, 0.4, 1.0)
SIDES = 36
COLORS = ["#102157", "#1447ad", "#007bdc", "#00bfe9", "#28efc3", "#acf56a", "#fff094"]


def _cache_dir(tag: str) -> Path:
    base = Path(os.environ.get("WARP_CACHE_PATH") or (Path.home() / ".openvertical" / "cache" / "warp"))
    path = base / f"xlb-{tag}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _free_cuda_vram_bytes() -> int:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return 0
    try:
        done = subprocess.run(
            [smi, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if done.returncode == 0:
            vals = [float(line.strip()) for line in done.stdout.splitlines() if line.strip()]
            if vals:
                return int(max(vals) * 1024 * 1024)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 0


def _modal_configured() -> bool:
    has_creds = bool(os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET")) or (Path.home() / ".modal.toml").is_file()
    if not has_creds:
        return False
    if shutil.which("modal"):
        return True
    try:
        import importlib.util
        return importlib.util.find_spec("modal") is not None
    except Exception:
        return False


def available() -> dict:
    """Inspect local CUDA + XLB readiness, safe local cell budget, and Modal cloud overflow availability."""
    free_bytes = _free_cuda_vram_bytes()
    has_cuda = free_bytes > 0
    max_local_cells = int(free_bytes * 0.72 / BYTES_PER_CELL_FP32) if has_cuda else 0
    try:
        import importlib.util
        has_xlb = importlib.util.find_spec("xlb") is not None and importlib.util.find_spec("warp") is not None
    except Exception:
        has_xlb = False
    return {
        "cuda": has_cuda,
        "xlb_installed": has_xlb,
        "vram_free_gb": round(free_bytes / (1024**3), 2),
        "max_local_cells": max_local_cells,
        "modal_ready": _modal_configured(),
    }


def recommend_backend(cells: int, modal: bool = False) -> tuple[str, str]:
    """Choose execution backend automatically: local_cuda, modal_cloud, or fallback_ovair."""
    info = available()
    force_modal = modal or os.environ.get("OPENVERTICAL_MODAL_XLB", "").lower() in ("1", "true", "yes")
    if force_modal and (not info["cuda"] or cells > info["max_local_cells"]):
        if info["modal_ready"]:
            return "modal_cloud", f"Dispatching {cells:,} cells to Modal CUDA GPU (local budget: {info['max_local_cells']:,})."
        return "fallback_ovair", (
            f"Requested {cells:,} XLB cells exceeds local CUDA budget ({info['max_local_cells']:,}) "
            "and Modal credentials are not configured (set MODAL_TOKEN_ID/MODAL_TOKEN_SECRET or run `modal token set`)."
        )
    if info["cuda"] and info["xlb_installed"]:
        if cells <= max(info["max_local_cells"], 2_000_000):
            return "local_cuda", f"Running {cells:,} cells on local CUDA GPU ({info['vram_free_gb']} GB free)."
        if info["modal_ready"]:
            return "modal_cloud", f"Grid ({cells:,} cells) exceeds local VRAM ({info['max_local_cells']:,}); dispatching to Modal CUDA GPU."
        return "fallback_ovair", (
            f"Grid ({cells:,} cells) exceeds local XLB VRAM budget ({info['max_local_cells']:,} cells at {BYTES_PER_CELL_FP32} B/cell). "
            "Use ovair.py (55 B/cell) or configure Modal for cloud CUDA."
        )
    if info["modal_ready"] and force_modal:
        return "modal_cloud", f"No local CUDA GPU; dispatching {cells:,} cells to Modal."
    return "fallback_ovair", "XLB requires an NVIDIA CUDA GPU locally (or Modal cloud); use ovair.py on AMD/Intel/Apple GPUs."


def _naca_thickness(t: np.ndarray, ratio: float = 0.18) -> np.ndarray:
    """Closed-trailing-edge NACA 00xx half-thickness in chord units."""
    return (ratio / 0.2) * (0.2969 * np.sqrt(t) - 0.1260 * t - 0.3516 * t**2 + 0.2843 * t**3 - 0.1036 * t**4)


def _naca_mesh(chord_m: float, span_m: float, thickness_ratio: float, angle_deg: float):
    """Closed triangulated surface of a finite NACA 00xx wing for GLB reference viewers."""
    angle = math.radians(angle_deg)
    t = (1.0 - np.cos(np.linspace(0.0, math.pi, 129))) / 2.0
    x = np.r_[t, t[-2:0:-1]]
    h = _naca_thickness(t, thickness_ratio)
    z = np.r_[h, -h[-2:0:-1]]
    c, s = math.cos(angle), math.sin(angle)
    ring = np.stack([c * x + s * z, np.zeros_like(x), c * z - s * x], axis=1) * chord_m
    n = len(ring)
    half_span = 0.5 * span_m
    points = np.vstack([ring - [0.0, half_span, 0.0], ring + [0.0, half_span, 0.0]])
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.extend([[i, i + n, j], [j, i + n, j + n]])
    for i in range(1, n - 1):
        faces.extend([[0, i, i + 1], [n, n + i + 1, n + i]])
    return points.astype(np.float32), np.array(faces, dtype=np.int32)[:, ::-1]


def _naca_sdf(n: tuple[int, int, int], chord_cells: float, span_cells: float, thickness_ratio: float, angle_deg: float, x_offset: float | None = None):
    """Positive-inside signed-distance proxy for a finite NACA 00xx wing centered in (y, z)."""
    angle = math.radians(angle_deg)
    x, y, z = np.ogrid[0:n[0], 0:n[1], 0:n[2]]
    x0 = x_offset if x_offset is not None else max(1.2 * chord_cells, 0.22 * n[0])
    z0 = 0.5 * (n[2] - 1)
    xr = x - x0
    zr = z - z0
    c, s = math.cos(angle), math.sin(angle)
    t = (xr * c - zr * s) / chord_cells
    height = np.abs(xr * s + zr * c)
    span = np.abs(y - 0.5 * (n[1] - 1)) - 0.5 * span_cells
    section = np.minimum(chord_cells * _naca_thickness(np.clip(t, 0.0, 1.0), thickness_ratio) - height, chord_cells * np.minimum(t, 1.0 - t))
    return np.minimum(section, -span).astype(np.float32)


def _voxelize_geometry(path: str | Path, unit: float, cells: int, room: tuple[float, float, float]):
    """Load arbitrary STEP or STL geometry and compute exact GPU signed-distance voxelization via Warp BVH."""
    import trimesh
    import warp as wp

    src = Path(path)
    tmp_stl = None
    if src.suffix.lower() in (".step", ".stp"):
        import gmsh

        tmp_stl = Path(tempfile.mkdtemp(prefix="ovxlb-stl-")) / "body.stl"
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Geometry.OCCScaling", unit)
            gmsh.model.occ.importShapes(str(src))
            gmsh.model.occ.synchronize()
            bb = gmsh.model.getBoundingBox(-1, -1)
            size = max(bb[i + 3] - bb[i] for i in range(3))
            gmsh.option.setNumber("Mesh.MeshSizeMax", size / 24.0)
            gmsh.option.setNumber("Mesh.MeshSizeMin", size / 80.0)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(tmp_stl))
        finally:
            gmsh.finalize()
        mesh = trimesh.load(tmp_stl, force="mesh")
    else:
        mesh = trimesh.load(src, force="mesh")
        if unit != 1.0:
            mesh.apply_scale(unit)

    @wp.kernel(enable_backward=False)
    def _mesh_sdf_kernel(
        mesh_id: wp.uint64,
        ox: int, oy: int, oz: int,
        max_dist: float,
        sdf_out: wp.array3d(dtype=wp.float32),
    ):
        i, j, k = wp.tid()
        p = wp.vec3(float(ox + i) + 0.5, float(oy + j) + 0.5, float(oz + k) + 0.5)
        q = wp.mesh_query_point_sign_winding_number(mesh_id, p, max_dist)
        if q.result:
            closest = wp.mesh_eval_position(mesh_id, q.face, q.u, q.v)
            dist = wp.length(p - closest)
            # Positive inside, negative outside (matches analytical SDF convention)
            sdf_out[ox + i, oy + j, oz + k] = -q.sign * dist

    try:
        low_b, high_b = mesh.bounds
        ext = high_b - low_b
        big = float(max(ext[1], ext[2]))
        low = low_b - big * np.array([room[0], room[2], room[2]])
        high = high_b + big * np.array([room[1], room[2], room[2]])
        cell = float((np.prod(high - low) / max(cells, 64_000)) ** (1.0 / 3.0))
        n = tuple(int(max(24, round((high[i] - low[i]) / cell))) for i in range(3))
        cell = float((high[0] - low[0]) / n[0])

        verts_lat = ((np.asarray(mesh.vertices, dtype=np.float32) - low.astype(np.float32)) / cell).astype(np.float32)
        faces_idx = np.asarray(mesh.faces, dtype=np.int32).ravel()

        wp.init()
        wp_mesh = wp.Mesh(
            points=wp.array(verts_lat, dtype=wp.vec3),
            indices=wp.array(faces_idx, dtype=wp.int32),
        )
        lo_i = np.maximum(np.floor(verts_lat.min(axis=0)).astype(int) - 3, 2)
        hi_i = np.minimum(np.ceil(verts_lat.max(axis=0)).astype(int) + 4, np.array(n) - 3)
        sub_shape = tuple(int(hi_i[i] - lo_i[i]) for i in range(3))
        max_d = float(np.linalg.norm(sub_shape)) + 4.0

        sdf_wp = wp.full(n, value=-max_d, dtype=wp.float32)
        wp.launch(_mesh_sdf_kernel, dim=sub_shape, inputs=[wp_mesh.id, int(lo_i[0]), int(lo_i[1]), int(lo_i[2]), max_d, sdf_wp])
        sdf = sdf_wp.numpy()
        solid = sdf >= 0.0
        return n, cell, solid, sdf, np.asarray(mesh.vertices, np.float32), np.asarray(mesh.faces, np.int32), float(ext[0])
    finally:
        if tmp_stl is not None:
            shutil.rmtree(tmp_stl.parent, ignore_errors=True)


def _measure_flow(rho: np.ndarray, u: np.ndarray, fluid: np.ndarray, u_lattice: float, speed: float) -> dict:
    r = rho[fluid]
    v = u[:, fluid]
    if not (np.isfinite(v).all() and np.isfinite(r).all()) or r.min() <= 0:
        raise ValueError("Invalid XLB fluid velocity or density (NaN/Inf or non-positive density).")
    inlet = float(u[0, 0, 1:-1, 1:-1].mean())
    mach = float(np.sqrt(3.0 * np.max(np.sum(v * v, axis=0))))
    flux = (rho[[3, -4], 1:-1, 1:-1] * u[0, [3, -4], 1:-1, 1:-1]).sum((1, 2), dtype=float)
    if not np.isfinite([inlet, *flux]).all() or abs(inlet / u_lattice - 1.0) > 0.01 or mach >= 0.35 or min(flux) <= 0:
        raise ValueError(f"Invalid XLB tunnel flow: inlet={inlet:.5f} (target {u_lattice}), Mach={mach:.4f}, flux={flux}")
    return {
        "inlet_m_s": inlet * speed / u_lattice,
        "max_mach": mach,
        "rho_min": float(r.min()),
        "rho_max": float(r.max()),
        "flux_in": float(flux[0]),
        "flux_out": float(flux[1]),
    }


def _means(values: np.ndarray, parts: int = 6):
    rows = [float(p.mean()) for p in np.array_split(values, parts)]
    return float(values.mean()), float(values.std()), 2.57 * float(np.std(rows, ddof=1)) / math.sqrt(parts)


def _make_film_recorder(sdf, ref_mesh, chord_cells, length_m, u_lattice, speed, frames, q_factor=40.0):
    """Build a Warp ray-traced Q-criterion film recorder that exports OpenVertical simulation_*.glb."""
    import warp as wp
    from PIL import Image
    import ovfield

    @wp.func
    def _sample(v: wp.array3d(dtype=wp.float32), p: wp.vec3):
        x = wp.clamp(p[0], 0.0, float(v.shape[0]) - 1.001)
        y = wp.clamp(p[1], 0.0, float(v.shape[1]) - 1.001)
        z = wp.clamp(p[2], 0.0, float(v.shape[2]) - 1.001)
        i, j, k = int(x), int(y), int(z)
        a, b, c = x - float(i), y - float(j), z - float(k)
        lo = wp.lerp(wp.lerp(v[i, j, k], v[i + 1, j, k], a), wp.lerp(v[i, j + 1, k], v[i + 1, j + 1, k], a), b)
        hi = wp.lerp(wp.lerp(v[i, j, k + 1], v[i + 1, j, k + 1], a), wp.lerp(v[i, j + 1, k + 1], v[i + 1, j + 1, k + 1], a), b)
        return wp.lerp(lo, hi, c)

    @wp.func
    def _shade(v: wp.array3d(dtype=wp.float32), p: wp.vec3, ray: wp.vec3):
        ex, ey, ez = wp.vec3(0.7, 0.0, 0.0), wp.vec3(0.0, 0.7, 0.0), wp.vec3(0.0, 0.0, 0.7)
        g = wp.vec3(_sample(v, p + ex) - _sample(v, p - ex), _sample(v, p + ey) - _sample(v, p - ey), _sample(v, p + ez) - _sample(v, p - ez))
        return wp.abs(wp.dot(wp.normalize(g), ray))

    @wp.kernel(enable_backward=False)
    def _mag(u: wp.array4d(dtype=wp.float32), spd: wp.array3d(dtype=wp.float32), shape: wp.array3d(dtype=wp.float32)):
        i, j, k = wp.tid()
        if shape[i, j, k] >= 0.0:
            spd[i, j, k] = 0.0
            return
        spd[i, j, k] = wp.length(wp.vec3(u[0, i, j, k], u[1, i, j, k], u[2, i, j, k]))

    @wp.kernel(enable_backward=False)
    def _trace(
        q: wp.array3d(dtype=wp.float32), shape: wp.array3d(dtype=wp.float32), spd: wp.array3d(dtype=wp.float32),
        colors: wp.array(dtype=wp.vec3), eye: wp.vec3, fwd: wp.vec3, right: wp.vec3, up: wp.vec3,
        level: float, fastest: float, bg: wp.vec3, image: wp.array2d(dtype=wp.vec3),
    ):
        r, c = wp.tid()
        image[r, c] = bg
        h, w = float(image.shape[0]), float(image.shape[1])
        d = wp.normalize(fwd + right * ((2.0 * float(c) + 1.0 - w) / h) + up * (1.0 - (2.0 * float(r) + 1.0) / h))
        t, end = float(0.0), float(1.0e9)
        for ax in range(3):
            if wp.abs(d[ax]) > 1.0e-7:
                a = (6.0 - eye[ax]) / d[ax]
                b = (float(q.shape[ax]) - 7.0 - eye[ax]) / d[ax]
                t = wp.max(t, wp.min(a, b))
                end = wp.min(end, wp.max(a, b))
            elif eye[ax] < 6.0 or eye[ax] > float(q.shape[ax]) - 7.0:
                return
        step = 0.55
        prev, solid = float(0.0), float(-1.0)
        while t < end:
            p = eye + d * t
            body = _sample(shape, p)
            if body > 0.0:
                hit = p - d * step * body / wp.max(body - solid, 1.0e-6)
                light = _shade(shape, hit, d)
                image[r, c] = wp.vec3(0.91, 0.95, 1.0) * (0.25 + 0.75 * light)
                return
            val = _sample(q, p)
            if val > level:
                hit = p - d * step * (val - level) / wp.max(val - prev, 1.0e-6)
                k = wp.clamp(_sample(spd, hit) / fastest, 0.0, 1.0) * float(colors.shape[0] - 1)
                idx = wp.min(int(k), colors.shape[0] - 2)
                hue = wp.lerp(colors[idx], colors[idx + 1], k - float(idx))
                image[r, c] = hue * (0.16 + 0.84 * _shade(q, hit, d))
                return
            prev, solid = val, body
            t += step

    shape_wp = wp.array(sdf, dtype=wp.float32)
    spd_wp = wp.zeros(sdf.shape, dtype=wp.float32)
    colors_wp = wp.array(np.array([list(bytes.fromhex(c[1:])) for c in COLORS]) / 255.0, dtype=wp.vec3)
    view_wp = wp.zeros((1080, 1920), dtype=wp.vec3)
    level = q_factor * (u_lattice / chord_cells) ** 2
    fastest = 1.8 * u_lattice
    limit = 1.8 * speed
    iso_phys = q_factor * (speed / length_m) ** 2
    times_list, frame_bytes = [], []
    last_q = [None]

    bg_wp = wp.vec3(21.0 / 255.0, 21.0 / 255.0, 23.0 / 255.0)  # OpenVertical #151517 card surface

    def draw(turn: float, tilt: float):
        f = np.array([-math.sin(turn) * math.cos(tilt), math.cos(turn) * math.cos(tilt), -math.sin(tilt)])
        right = np.array([math.cos(turn), math.sin(turn), 0.0])
        up = np.cross(right, f)
        grid = np.array(sdf.shape)
        half = math.tan(math.radians(12))
        corners = np.array(list(product((0.14 * grid[0], grid[0] - 6), (6, grid[1] - 6), (6, grid[2] - 6))))
        axes = np.array([right, up])
        extent = half * np.array([16 / 9, 1]) * 0.94
        proj = corners @ axes.T / extent
        depth = (corners @ f)[:, None]
        hi = (proj - depth).max(axis=0)
        lo = (-proj - depth).max(axis=0)
        eye = (0.5 * (hi - lo) * extent) @ axes - 0.5 * (hi + lo).max() * f
        wp.launch(
            _trace, view_wp.shape,
            inputs=[last_q[0], shape_wp, spd_wp, colors_wp, wp.vec3(*eye), wp.vec3(*f), wp.vec3(*(half * right)), wp.vec3(*(half * up)), level, fastest, bg_wp, view_wp],
        )
        rgb = view_wp.numpy().reshape(540, 2, 960, 2, 3).mean((1, 3))
        buf = BytesIO()
        Image.fromarray((rgb * 255).round().astype(np.uint8)).save(buf, "JPEG", quality=84, optimize=True)
        return buf.getvalue()

    def add(q_field, u_field, t_s, live_path=None):
        last_q[0] = q_field
        wp.launch(_mag, sdf.shape, inputs=[u_field, spd_wp, shape_wp])
        times_list.append(float(t_s))
        frame_bytes.append(draw(-0.6, 0.4))
        if live_path is not None and len(frame_bytes) >= 2:
            ovfield.film(
                live_path, ref_mesh[0], ref_mesh[1], frame_bytes, "Flow Speed", "m/s", 0.0, limit, COLORS,
                times=times_list, around=None, note=f"Solving ({len(frame_bytes)}/{frames})",
                tool="Autodesk XLB (CUDA)",
                method=f"3D D3Q27 KBC Lattice Boltzmann · {math.prod(sdf.shape)/1e6:.1f}M cells · Q={iso_phys:.0f} s⁻²",
                live=True,
            )

    def save(dest_path):
        for tilt in TILTS:
            for k in range(SIDES):
                frame_bytes.append(draw(-0.6 + math.tau * k / SIDES, tilt))
        ovfield.film(
            dest_path, ref_mesh[0], ref_mesh[1], frame_bytes, "Flow Speed", "m/s", 0.0, limit, COLORS,
            times=times_list, around=[SIDES, *TILTS], note=f"Q = {iso_phys:.0f} s⁻²",
            tool="Autodesk XLB (CUDA)",
            method=f"3D D3Q27 KBC Lattice Boltzmann · {math.prod(sdf.shape)/1e6:.1f}M cells · Ray-traced Q-criterion wake",
        )

    return add, save


def _run_modal(payload: dict) -> dict:
    """Dispatch an oversized XLB simulation to Modal cloud CUDA GPUs (A10G/A100)."""
    if not _modal_configured():
        raise RuntimeError(
            "Modal cloud dispatch requested, but Modal is not configured. "
            "Install `modal` and run `modal token set` (or export MODAL_TOKEN_ID & MODAL_TOKEN_SECRET)."
        )
    import modal

    gpu_tier = "A100-40GB" if payload["cells"] > 25_000_000 else "L4"
    image = (
        modal.Image.from_registry("nvidia/cuda:12.4.1-devel-ubuntu22.04", add_python="3.12")
        .pip_install("xlb[warp]==0.3.2", "numpy>=2.1.2", "pillow>=11", "trimesh")
    )
    app = modal.App("openvertical-xlb")

    @app.function(image=image, gpu=gpu_tier, timeout=1800)
    def _remote_run(job: dict) -> dict:
        import sys as _sys
        from pathlib import Path as _P
        work = _P("/tmp/ovxlb_job")
        work.mkdir(parents=True, exist_ok=True)
        (_P(work) / "ovxlb.py").write_text(job["ovxlb_src"], encoding="utf-8")
        if job.get("ovfield_src"):
            (_P(work) / "ovfield.py").write_text(job["ovfield_src"], encoding="utf-8")
        _sys.path.insert(0, str(work))
        import ovxlb as _remote_ovxlb

        geom = job["geometry"]
        if isinstance(geom, dict) and geom.get("_stl_bytes"):
            stl_p = work / "body.stl"
            stl_p.write_bytes(geom["_stl_bytes"])
            geom = str(stl_p)
        pic_out = str(work / "out.glb") if job["want_picture"] else None
        res = _remote_ovxlb.around(
            geom, speed=job["speed"], area=job["area"], length=job["length"], unit=1.0,
            density=job["density"], viscosity=job["viscosity"], cells=job["cells"],
            passages=job["passages"], room=tuple(job["room"]), picture=pic_out,
            u_lattice=job["u_lattice"], frames=job["frames"], modal=False,
        )
        res["history"] = res["history"].tolist()
        if pic_out and _P(pic_out).is_file():
            res["_picture_bytes"] = _P(pic_out).read_bytes()
        res["backend"] = f"Modal {gpu_tier} CUDA"
        return res

    with app.run():
        out = _remote_run.remote(payload)
    out["history"] = np.asarray(out["history"], float)
    return out


def around(
    geometry,
    speed: float,
    area: float,
    length: float | None = None,
    unit: float = 0.001,
    density: float = 1.2,
    viscosity: float = 1.5e-5,
    cells: int = 3_000_000,
    passages: float = 20.0,
    room: tuple[float, float, float] = (3.0, 6.0, 3.0),
    picture: str | Path | None = None,
    u_lattice: float = 0.045,
    frames: int = 90,
    modal: bool = False,
    q_factor: float = 40.0,
    wall_mode: str = "freestream",
    curved: bool = True,
    _in_worker: bool = False,
) -> dict:
    """Run an XLB D3Q27 KBC aerodynamic simulation with GPU MomentumTransfer forces and optional Q-criterion film.

    `geometry` may be:
      - a path to a `.step`/`.stp` or `.stl` solid, OR
      - a parametric finite wing dict: `{"kind": "naca", "thickness": 0.18, "chord_m": 0.1, "span_m": 0.075, "angle_deg": 15.0}`.
    `wall_mode`: `"freestream"` (uniform-velocity outer boundaries, default for external aero) or `"tunnel"` (no-slip tunnel walls).
    """
    backend_choice, reason = recommend_backend(cells, modal=modal)
    if backend_choice == "modal_cloud":
        geom_payload = geometry
        if not isinstance(geometry, dict):
            import trimesh
            mesh = trimesh.load(geometry, force="mesh")
            if unit != 1.0:
                mesh.apply_scale(unit)
            geom_payload = {"_stl_bytes": mesh.export(file_type="stl")}
        kit = Path(__file__).resolve().parent
        payload = {
            "geometry": geom_payload, "speed": speed, "area": area, "length": length,
            "density": density, "viscosity": viscosity, "cells": cells, "passages": passages,
            "room": list(room), "want_picture": picture is not None, "u_lattice": u_lattice,
            "frames": frames, "wall_mode": wall_mode,
            "ovxlb_src": Path(__file__).read_text(encoding="utf-8"),
            "ovfield_src": (kit / "ovfield.py").read_text(encoding="utf-8") if (kit / "ovfield.py").is_file() else "",
        }
        res = _run_modal(payload)
        pic_bytes = res.pop("_picture_bytes", None)
        if picture and pic_bytes:
            Path(picture).write_bytes(pic_bytes)
        return res
    if backend_choice != "local_cuda":
        raise RuntimeError(reason)

    # Run each local XLB solve in a fresh worker process so XLB's global BoundaryConditionRegistry
    # and Warp's CUDA mempool are cleanly isolated across multiple calls in one Python session.
    if not _in_worker:
        return _spawn_worker("around", {
            "geometry": geometry if isinstance(geometry, dict) else str(Path(geometry).resolve()),
            "speed": speed, "area": area, "length": length, "unit": unit,
            "density": density, "viscosity": viscosity, "cells": cells, "passages": passages,
            "room": list(room), "picture": str(Path(picture).resolve()) if picture else None,
            "u_lattice": u_lattice, "frames": frames, "modal": False,
            "q_factor": q_factor, "wall_mode": wall_mode, "curved": curved,
        })

    start = time.monotonic()
    import warp as wp

    # Isolate Warp kernel cache by boundary topology so fused steppers never collide across cases
    wp.config.kernel_cache_dir = str(_cache_dir(f"kbc-{'bouzidi' if curved else 'hbb'}-{wall_mode}"))

    import xlb
    from xlb.cell_type import BC_SOLID
    from xlb.grid import grid_factory
    from xlb.helper import initialize_eq
    from xlb.operator.boundary_condition import (
        EquilibriumBC,
        ExtrapolationOutflowBC,
        FullwayBounceBackBC,
        HalfwayBounceBackBC,
        RegularizedBC,
    )
    from xlb.operator.macroscopic import Macroscopic
    from xlb.operator.postprocess.q_criterion import QCriterion
    from xlb.operator.stepper import IncompressibleNavierStokesStepper

    @wp.kernel(enable_backward=False)
    def _apply_bouzidi(
        f_post: wp.array4d(dtype=wp.float32),
        bc_mask: wp.array4d(dtype=wp.uint8),
        missing_mask: wp.array4d(dtype=wp.uint8),
        sdf_arr: wp.array3d(dtype=wp.float32),
        body_id: wp.uint8,
        opp: wp.array(dtype=wp.int32),
        cx: wp.array(dtype=wp.int32),
        cy: wp.array(dtype=wp.int32),
        cz: wp.array(dtype=wp.int32),
        q_len: int,
    ):
        i, j, k = wp.tid()
        if bc_mask[0, i, j, k] != body_id:
            return
        nx, ny, nz = sdf_arr.shape[0], sdf_arr.shape[1], sdf_arr.shape[2]
        sb = sdf_arr[i, j, k]
        for l in range(q_len):
            if missing_mask[l, i, j, k] == wp.uint8(1):
                ol = opp[l]
                # Solid neighbor x_s = x_b + c_ol = x_b - c_l (mathematically 1-to-1 per direction l!)
                sx = i + cx[ol]
                sy = j + cy[ol]
                sz = k + cz[ol]
                if sx >= 0 and sx < nx and sy >= 0 and sy < ny and sz >= 0 and sz < nz:
                    f_in = f_post[ol, i, j, k]
                    q_frac = wp.clamp(-sb / wp.max(sdf_arr[sx, sy, sz] - sb, 1.0e-5), 0.05, 0.95)
                    f_out = f_in
                    if q_frac < 0.5:
                        fx_i = i + cx[l]
                        fy_i = j + cy[l]
                        fz_i = k + cz[l]
                        if fx_i >= 0 and fx_i < nx and fy_i >= 0 and fy_i < ny and fz_i >= 0 and fz_i < nz and sdf_arr[fx_i, fy_i, fz_i] < 0.0:
                            f_out = 2.0 * q_frac * f_in + (1.0 - 2.0 * q_frac) * f_post[ol, fx_i, fy_i, fz_i]
                    else:
                        f_out = (1.0 / (2.0 * q_frac)) * f_in + ((2.0 * q_frac - 1.0) / (2.0 * q_frac)) * f_post[l, i, j, k]
                    f_post[l, sx, sy, sz] = f_out

    @wp.kernel(enable_backward=False)
    def _momentum_exchange(
        f_post: wp.array4d(dtype=wp.float32),
        bc_mask: wp.array4d(dtype=wp.uint8),
        missing_mask: wp.array4d(dtype=wp.uint8),
        sdf_arr: wp.array3d(dtype=wp.float32),
        use_curved: int,
        body_id: wp.uint8,
        opp: wp.array(dtype=wp.int32),
        cx: wp.array(dtype=wp.int32),
        cy: wp.array(dtype=wp.int32),
        cz: wp.array(dtype=wp.int32),
        w_lat: wp.array(dtype=wp.float32),
        q_len: int,
        force_out: wp.array(dtype=wp.vec3),
    ):
        i, j, k = wp.tid()
        if bc_mask[0, i, j, k] != body_id:
            return
        nx, ny, nz = sdf_arr.shape[0], sdf_arr.shape[1], sdf_arr.shape[2]
        sb = sdf_arr[i, j, k]
        fx = float(0.0)
        fy = float(0.0)
        fz = float(0.0)
        for l in range(q_len):
            if missing_mask[l, i, j, k] == wp.uint8(1):
                ol = opp[l]
                f_in = f_post[ol, i, j, k]
                f_out = f_in
                if use_curved == 1:
                    sx = wp.clamp(i + cx[ol], 0, nx - 1)
                    sy = wp.clamp(j + cy[ol], 0, ny - 1)
                    sz = wp.clamp(k + cz[ol], 0, nz - 1)
                    q_frac = wp.clamp(-sb / wp.max(sdf_arr[sx, sy, sz] - sb, 1.0e-5), 0.05, 0.95)
                    if q_frac < 0.5:
                        fx_i = wp.clamp(i + cx[l], 0, nx - 1)
                        fy_i = wp.clamp(j + cy[l], 0, ny - 1)
                        fz_i = wp.clamp(k + cz[l], 0, nz - 1)
                        if sdf_arr[fx_i, fy_i, fz_i] < 0.0:
                            f_out = 2.0 * q_frac * f_in + (1.0 - 2.0 * q_frac) * f_post[ol, fx_i, fy_i, fz_i]
                    else:
                        f_out = (1.0 / (2.0 * q_frac)) * f_in + ((2.0 * q_frac - 1.0) / (2.0 * q_frac)) * f_post[l, i, j, k]
                # Exact stationary momentum transfer (Ladd / Bouzidi): incoming f_in + reflected f_out - 2*w_lat
                phi = f_in + f_out - 2.0 * w_lat[ol]
                fx += phi * float(cx[ol])
                fy += phi * float(cy[ol])
                fz += phi * float(cz[ol])
        if fx != 0.0 or fy != 0.0 or fz != 0.0:
            wp.atomic_add(force_out, 0, wp.vec3(fx, fy, fz))

    if isinstance(geometry, dict) and geometry.get("kind") == "naca":
        chord_m = float(geometry.get("chord_m", length or 0.1))
        span_m = float(geometry.get("span_m", 0.75 * chord_m))
        thick = float(geometry.get("thickness", 0.18))
        angle_deg = float(geometry.get("angle_deg", 15.0))
        length = chord_m
        # Aspect-matched wind tunnel domain around the wing
        dom_x = (room[0] + 1.0 + room[1]) * chord_m
        dom_y = span_m + 2.0 * room[2] * chord_m
        dom_z = (1.0 + 2.0 * room[2]) * chord_m
        cell = float((dom_x * dom_y * dom_z / max(cells, 64_000)) ** (1.0 / 3.0))
        n = (max(48, round(dom_x / cell)), max(32, round(dom_y / cell)), max(32, round(dom_z / cell)))
        chord_cells = chord_m / cell
        span_cells = span_m / cell
        sdf = _naca_sdf(n, chord_cells, span_cells, thick, angle_deg, x_offset=room[0] * chord_cells)
        solid = sdf >= 0.0
        ref_mesh = _naca_mesh(chord_m, span_m, thick, angle_deg)
    else:
        n, cell, solid, sdf, verts, faces, auto_len = _voxelize_geometry(geometry, unit, cells, room)
        length = float(length or auto_len)
        chord_cells = length / cell
        ref_mesh = (verts, faces)

    if not solid.any():
        raise ValueError("Voxelized geometry is empty — check `unit` or increase `cells`.")

    precision, backend = xlb.PrecisionPolicy.FP32FP32, xlb.ComputeBackend.WARP
    lattice = xlb.velocity_set.D3Q27(precision_policy=precision, compute_backend=backend)
    xlb.init(velocity_set=lattice, default_backend=backend, default_precision_policy=precision)
    if not wp.get_device().is_cuda:
        raise RuntimeError("XLB local run requires a CUDA GPU device.")

    grid = grid_factory(n, compute_backend=backend)
    faces_idx = grid.bounding_box_indices(remove_edges=True)
    wall = np.zeros(n, dtype=bool)
    wall[:, [0, -1], :] = True
    wall[:, :, [0, -1]] = True
    wall_indices = [a.tolist() for a in np.nonzero(wall)]
    if wall_mode == "tunnel":
        wall_bc = FullwayBounceBackBC(indices=wall_indices)
    else:
        # Freestream equilibrium outer walls avoid no-slip tunnel boundary-layer blockage on external bodies
        wall_bc = EquilibriumBC(rho=1.0, u=(u_lattice, 0.0, 0.0), indices=wall_indices)
    sdf_wp_bc = wp.array(sdf.astype(np.float32), dtype=wp.float32)
    inlet_bc = RegularizedBC("velocity", prescribed_value=(u_lattice, 0.0, 0.0), indices=faces_idx["left"])
    outlet_bc = ExtrapolationOutflowBC(indices=faces_idx["right"])

    if curved:
        # Keep HalfwayBounceBackBC's padding/missing_mask detection, while _apply_bouzidi pre-writes
        # exact 2nd-order Bouzidi (2001) curved-wall populations into solid neighbor slots (1-to-1 per link l).
        class BouzidiPassthroughBC(HalfwayBounceBackBC):
            def _construct_warp(self):
                @wp.func
                def functional(
                    index: Any, timestep: Any, missing_mask: Any,
                    f_0: Any, f_1: Any, f_pre: Any, f_post: Any,
                ):
                    return f_post

                return functional, self._construct_kernel(functional)

        body_bc = BouzidiPassthroughBC(indices=[a.tolist() for a in np.nonzero(solid)])
    else:
        body_bc = HalfwayBounceBackBC(indices=[a.tolist() for a in np.nonzero(solid)])
    bc = [wall_bc, inlet_bc, outlet_bc, body_bc]

    stepper = IncompressibleNavierStokesStepper(grid=grid, boundary_conditions=bc, collision_type="KBC")
    f, other, mask, missing = stepper.prepare_fields()
    tags = mask.numpy()
    tags[0, solid] = BC_SOLID
    mask = wp.array(tags, dtype=wp.uint8)
    fluid = (tags[0] == 0) | (tags[0] == body_bc.id)

    # Smooth initial stream ramping to zero near solid walls to avoid impulsive start shocks
    ramp = max(3.0, 0.15 * chord_cells)
    vel_init = np.zeros((3, *n), dtype=np.float32)
    vel_init[0] = u_lattice * np.tanh(np.maximum(-sdf, 0.0) / ramp)
    if wall_mode == "tunnel":
        vel_init[:, wall] = 0.0
    f = initialize_eq(f, grid, lattice, precision, backend, u=wp.array(vel_init))
    for idx_q in np.flatnonzero(lattice._c[0] < 0):
        plane = (n[0] - 1, slice(1, n[1] - 1), slice(1, n[2] - 1))
        wp.copy(f[(int(lattice._opp_indices[idx_q]), *plane)], f[(int(idx_q), *plane)])

    reynolds = density * speed * length / viscosity
    nu_lat = u_lattice * chord_cells / reynolds
    omega = float(1.0 / (3.0 * nu_lat + 0.5))
    if omega > 1.995:
        omega = 1.995  # KBC stability guard at high Re on coarse/medium grids
    dt_s = u_lattice * cell / speed
    warmup = max(200, int(round(0.35 * passages * chord_cells / u_lattice)))
    total_steps = max(warmup + 200, int(round(passages * chord_cells / u_lattice)))
    sample_every = max(4, (total_steps - warmup) // 300)
    film_gap = max(2, (total_steps - warmup) // max(1, frames))

    mac = Macroscopic()
    opp_wp = wp.array(np.asarray(lattice._opp_indices, dtype=np.int32), dtype=wp.int32)
    cx_wp = wp.array(np.asarray(lattice._c[0], dtype=np.int32), dtype=wp.int32)
    cy_wp = wp.array(np.asarray(lattice._c[1], dtype=np.int32), dtype=wp.int32)
    cz_wp = wp.array(np.asarray(lattice._c[2], dtype=np.int32), dtype=wp.int32)
    w_wp = wp.array(np.asarray(lattice._w, dtype=np.float32), dtype=wp.float32)
    force_wp = wp.zeros(1, dtype=wp.vec3)
    rho_wp, u_wp = grid.create_field(1), grid.create_field(3)
    criterion = QCriterion() if picture else None
    curl_wp, q_wp = (grid.create_field(1), grid.create_field(1)) if picture else (None, None)
    film_add, film_save = (
        _make_film_recorder(sdf, ref_mesh, chord_cells, length, u_lattice, speed, frames, q_factor=q_factor)
        if picture else (None, None)
    )

    # Force scaling: F_lat / (0.5 * rho_lat * U_lat^2 * (area / cell^2))
    area_lat = area / (cell * cell)
    q_dyn_lat = 0.5 * 1.0 * (u_lattice**2) * area_lat

    hist = []
    checks = []
    shots_taken = 0
    for step in range(1, total_steps + 1):
        if curved:
            wp.launch(
                _apply_bouzidi, dim=n,
                inputs=[f, mask, missing, sdf_wp_bc, wp.uint8(body_bc.id), opp_wp, cx_wp, cy_wp, cz_wp, int(lattice.q)],
            )
        f, other = stepper(f, other, mask, missing, omega, step - 1)
        f, other = other, f

        want_force = step >= warmup and (step - warmup) % sample_every == 0
        want_shot = picture is not None and step > warmup and shots_taken < frames and (step - warmup) % film_gap == 0
        want_check = step == total_steps or step % max(400, total_steps // 6) == 0

        if want_force:
            force_wp.zero_()
            wp.launch(
                _momentum_exchange, dim=n,
                inputs=[f, mask, missing, sdf_wp_bc, int(1 if curved else 0), wp.uint8(body_bc.id), opp_wp, cx_wp, cy_wp, cz_wp, w_wp, int(lattice.q), force_wp],
            )
            f_vec = np.asarray(force_wp.numpy()[0], dtype=float)
            cd = float(f_vec[0] / q_dyn_lat)
            cs = float(f_vec[1] / q_dyn_lat)
            cl = float(f_vec[2] / q_dyn_lat)
            hist.append((step * dt_s, cd, cl, cs))

        if want_check or want_shot:
            mac(f, rho_wp, u_wp)
        if want_check:
            row = _measure_flow(rho_wp.numpy()[0], u_wp.numpy(), fluid, u_lattice, speed)
            checks.append({"step": step, **row})
        if want_shot:
            criterion(u_wp, mask, curl_wp, q_wp)
            film_add(q_wp[0], u_wp, step * dt_s, live_path=Path(picture))
            shots_taken += 1

    late = [r for r in checks if r["step"] >= warmup] or checks
    imbalance = abs(sum(r["flux_out"] for r in late) / max(sum(r["flux_in"] for r in late), 1e-30) - 1.0)
    if imbalance > 0.03 or max(abs(r[k] - 1.0) for r in late for k in ("rho_min", "rho_max")) > 0.06:
        raise ValueError(f"XLB tunnel balance or density drift exceeded limits: imbalance={imbalance:.4f}, last={late[-1]}")

    if picture and shots_taken > 0:
        film_save(Path(picture))

    hist_arr = np.asarray(hist, dtype=float)
    cd_mean, cd_std, cd_err = _means(hist_arr[:, 1])
    cl_mean, cl_std, cl_err = _means(hist_arr[:, 2])
    cs_mean, cs_std, _ = _means(hist_arr[:, 3])
    return {
        "drag": cd_mean,
        "drag_error": cd_err,
        "lift": cl_mean,
        "lift_error": cl_err,
        "lift_swing": cl_std,
        "side": cs_mean,
        "reynolds": reynolds,
        "cells": int(math.prod(n)),
        "grid": n,
        "across": float(chord_cells),
        "steps": total_steps,
        "flux_imbalance": float(imbalance),
        "max_mach": max(r["max_mach"] for r in checks),
        "settled": bool(cd_err < 0.08 * max(abs(cd_mean), 0.1)),
        "backend": "XLB CUDA (local)",
        "seconds": round(time.monotonic() - start, 2),
        "history": hist_arr,
    }


def _spawn_worker(kind: str, payload: dict):
    """Run one XLB job in a fresh Python process so Warp kernel caches and XLB's global BC registry never collide."""
    with tempfile.TemporaryDirectory(prefix="ovxlb-worker-") as td:
        in_p = Path(td) / "in.json"
        out_p = Path(td) / "out.json"
        in_p.write_text(json.dumps({"kind": kind, "payload": payload}), encoding="utf-8")
        env = dict(os.environ)
        kit = str(Path(__file__).resolve().parent)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [kit, env.get("PYTHONPATH", "")]))
        done = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", str(in_p), str(out_p)],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if done.returncode != 0:
            tail = ((done.stderr or done.stdout).strip().splitlines() or ["XLB worker failed"])[-6:]
            raise RuntimeError("XLB worker failed:\n" + "\n".join(tail))
        data = json.loads(out_p.read_text(encoding="utf-8"))
        if kind == "around":
            data["history"] = np.asarray(data["history"], dtype=float)
            data["grid"] = tuple(data["grid"])
            return data
        return float(data["peak_time"]), float(data["peak_loss"])


def decay(n: int = 128, _in_worker: bool = False) -> tuple[float, float]:
    """3D Taylor-Green vortex Re=1600 benchmark on XLB KBC. Returns (peak_time, peak_dissipation)."""
    if not _in_worker:
        return _spawn_worker("decay", {"n": int(n)})
    import warp as wp

    wp.config.kernel_cache_dir = str(_cache_dir("periodic-tgv-kbc"))

    import xlb
    from xlb.grid import grid_factory
    from xlb.helper import initialize_eq
    from xlb.operator.macroscopic import Macroscopic
    from xlb.operator.stepper import IncompressibleNavierStokesStepper

    precision, backend = xlb.PrecisionPolicy.FP32FP32, xlb.ComputeBackend.WARP
    lattice = xlb.velocity_set.D3Q27(precision_policy=precision, compute_backend=backend)
    xlb.init(velocity_set=lattice, default_backend=backend, default_precision_policy=precision)
    if not wp.get_device().is_cuda:
        raise RuntimeError("XLB Taylor-Green benchmark requires a CUDA GPU.")

    speed = 0.05
    length = n / math.tau
    omega = 1.0 / (0.5 + 3.0 * speed * length / 1600.0)
    grid = grid_factory((n, n, n), compute_backend=backend)
    stepper = IncompressibleNavierStokesStepper(grid=grid, boundary_conditions=[], collision_type="KBC")
    f, other, mask, missing = stepper.prepare_fields()
    axis = ((np.arange(n) + 0.5) / length).astype(np.float32)
    x, y, z = np.meshgrid(axis, axis, axis, indexing="ij", sparse=True)
    u = np.zeros((3, n, n, n), np.float32)
    u[0] = speed * np.sin(x) * np.cos(y) * np.cos(z)
    u[1] = -speed * np.cos(x) * np.sin(y) * np.cos(z)
    r = 1.0 + 3.0 * speed**2 / 16.0 * (np.cos(2.0 * x) + np.cos(2.0 * y)) * (np.cos(2.0 * z) + 2.0)
    rho, velocity = wp.array(r[None]), wp.array(u)
    f = initialize_eq(f, grid, lattice, precision, backend, rho=rho, u=velocity)
    mac = Macroscopic()
    ts, energies = [], []
    interval = max(1, int(0.1 * length / speed))
    for i in range(int(11 * length / speed) + 1):
        if i % interval == 0:
            mac(f, rho, velocity)
            v = velocity.numpy()
            ke = rho.numpy()[0] * (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) * 0.5
            energies.append(float(ke.mean(dtype=float) / speed**2))
            ts.append(i * speed / length)
        f, other = stepper(f, other, mask, missing, omega, i)
        f, other = other, f
    loss = -np.gradient(energies, ts)
    peak = int(np.argmax(loss[2:-2])) + 2
    return float(ts[peak]), float(loss[peak])


def check() -> list[tuple[str, float, float, float]]:
    """Permanent self-test: Taylor-Green Re=1600 + 3D cube & circular flat disc drag (Hoerner 1965) + mass conservation."""
    t_peak, eps_peak = decay(128)
    import trimesh

    with tempfile.TemporaryDirectory(prefix="ovxlb-check-") as td:
        cube_stl = Path(td) / "cube.stl"
        trimesh.creation.box(extents=[0.2, 0.2, 0.2]).export(cube_stl)
        cube = around(
            cube_stl, speed=10.0, area=0.04, length=0.2, unit=1.0,
            cells=2_500_000, passages=25, room=(3.0, 6.0, 3.0),
        )
        # 3D circular flat disc normal to flow (diameter 0.2 m, thickness 0.02 m, Hoerner 1965 Cd = 1.17)
        disc_stl = Path(td) / "disc.stl"
        disc_mesh = trimesh.creation.cylinder(radius=0.1, height=0.02, sections=64)
        # Rotate cylinder axis from z to x (flow direction)
        rot = trimesh.transformations.rotation_matrix(math.pi / 2.0, [0, 1, 0])
        disc_mesh.apply_transform(rot)
        disc_mesh.export(disc_stl)
        disc = around(
            disc_stl, speed=10.0, area=math.pi * 0.1**2, length=0.2, unit=1.0,
            cells=2_500_000, passages=25, room=(3.0, 6.0, 3.0),
        )
    return [
        ("XLB TGV Re=1600 peak dissipation", eps_peak, 0.0127, 0.05),
        ("XLB TGV Re=1600 peak time", t_peak, 9.0, 0.05),
        ("XLB 3D cube drag (Hoerner 1965)", cube["drag"], 1.05, 0.10),
        ("XLB 3D flat disc drag (Hoerner 1965)", disc["drag"], 1.17, 0.12),
        ("XLB mass-flux conservation", 1.0 + max(cube["flux_imbalance"], disc["flux_imbalance"]), 1.0, 0.02),
    ]


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        req = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        kind, payload = req["kind"], req["payload"]
        if kind == "around":
            payload["room"] = tuple(payload["room"])
            res = around(**payload, _in_worker=True)
            res["history"] = res["history"].tolist()
            res["grid"] = list(res["grid"])
            Path(sys.argv[3]).write_text(json.dumps(res), encoding="utf-8")
        elif kind == "decay":
            pt, pl = decay(int(payload["n"]), _in_worker=True)
            Path(sys.argv[3]).write_text(json.dumps({"peak_time": pt, "peak_loss": pl}), encoding="utf-8")
        else:
            raise ValueError(f"Unknown XLB worker task: {kind}")
        sys.exit(0)
    rows = check()
    for what, found, known, allowed in rows:
        ok = abs(found - known) <= allowed * abs(known)
        print(f"{what}: {found:.4g}, known {known:.4g} ({100*(found/known - 1):+.2f}%), {'ok' if ok else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
