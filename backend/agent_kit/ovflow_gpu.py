"""Native cross-vendor GPU Compressible Euler / NS / SA-neg RANS interface (`solvers/ovflow`).

Runs 100% GPU-resident via wgpu (Vulkan / Metal / DX12) on NVIDIA, AMD, Intel, and Apple Silicon.
Generates high-quality orthogonal structured C-grids, supersonic wedge grids, and axisymmetric
converging-diverging nozzle grids, invokes the compiled `ovflow` binary, and exports results +
interactive 3D/2D fields for OpenVertical's WebGPU and Desktop viewers.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
_BIN_CANDIDATES = [
    ROOT / "solvers" / "ovflow" / "target" / "release" / ("ovflow.exe" if os.name == "nt" else "ovflow"),
    ROOT / "solvers" / "ovflow" / "target" / "debug" / ("ovflow.exe" if os.name == "nt" else "ovflow"),
]


def binary_path() -> Path | None:
    env = os.environ.get("OVFLOW_GPU_BIN")
    if env and Path(env).is_file():
        return Path(env)
    for p in _BIN_CANDIDATES:
        if p.is_file():
            return p
    found = shutil.which("ovflow")
    return Path(found) if found else None


def available() -> bool:
    return binary_path() is not None


def naca4_closed(digits: str = "0012", n_side: int = 129) -> tuple[np.ndarray, np.ndarray]:
    """Exact closed-TE NASA TMR NACA 4-digit airfoil coordinates (upper and lower, LE->TE)."""
    m = int(digits[0]) / 100.0
    p = int(digits[1]) / 10.0
    t = int(digits[2:]) / 100.0
    # Cosine + slight TE/LE refinement
    beta = np.linspace(0.0, math.pi, n_side)
    s = 0.5 * (1.0 - np.cos(beta))
    # Exact TMR closed trailing edge (scale = 1.008930411365)
    scale = 1.008930411365
    xs = s * scale
    yt = 5.0 * t * (
        0.2969 * np.sqrt(np.maximum(xs, 0.0))
        - 0.1260 * xs
        - 0.3516 * xs**2
        + 0.2843 * xs**3
        - 0.1015 * xs**4
    ) / scale
    yt[0] = 0.0
    yt[-1] = 0.0

    if m == 0.0 or p == 0.0:
        yc = np.zeros_like(s)
        dyc = np.zeros_like(s)
    else:
        yc = np.where(
            s < p,
            m / p**2 * (2.0 * p * s - s**2),
            m / (1.0 - p) ** 2 * ((1.0 - 2.0 * p) + 2.0 * p * s - s**2),
        )
        dyc = np.where(
            s < p,
            2.0 * m / p**2 * (p - s),
            2.0 * m / (1.0 - p) ** 2 * (p - s),
        )
    th = np.arctan(dyc)
    xu = s - yt * np.sin(th)
    yu = yc + yt * np.cos(th)
    xl = s + yt * np.sin(th)
    yl = yc - yt * np.cos(th)
    return np.column_stack([xu, yu]), np.column_stack([xl, yl])


def load_dat_airfoil(path: str | Path, n_side: int = 129) -> tuple[np.ndarray, np.ndarray]:
    """Load Selig or Lednicer .dat airfoil file and resample smoothly onto n_side points per surface."""
    raw = []
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.strip().split()
        if len(parts) == 2:
            try:
                vx, vy = float(parts[0]), float(parts[1])
                # Skip Lednicer header count lines like "65. 65."
                if not raw and (vx > 2.0 or vy > 2.0):
                    continue
                raw.append((vx, vy))
            except ValueError:
                pass
    arr = np.asarray(raw, dtype=np.float64)
    if len(arr) < 10:
        raise ValueError(f"Invalid airfoil .dat: {path}")

    # Detect Selig (TE -> upper -> LE -> lower -> TE) vs Lednicer (two blocks LE->TE)
    le_idx = int(np.argmin(arr[:, 0]))
    if arr[0, 0] > 0.5 and 0 < le_idx < len(arr) - 1:
        upper_raw = arr[: le_idx + 1][::-1]
        lower_raw = arr[le_idx:]
    else:
        # Lednicer format: find jump back to x ~ 0
        jumps = np.where(np.diff(arr[:, 0]) < -0.5)[0]
        if len(jumps):
            split = int(jumps[0]) + 1
            upper_raw = arr[:split]
            lower_raw = arr[split:]
        else:
            upper_raw = arr[: le_idx + 1][::-1]
            lower_raw = arr[le_idx:]

    def _cubic_interp(t_src: np.ndarray, y_src: np.ndarray, t_dst: np.ndarray) -> np.ndarray:
        """Pure-NumPy natural cubic spline interpolation (eliminates facet kinks on .dat airfoils)."""
        n = len(t_src)
        h = np.diff(t_src)
        a = y_src.copy()
        alpha = np.zeros(n)
        for i in range(1, n - 1):
            alpha[i] = 3.0 * ((a[i + 1] - a[i]) / h[i] - (a[i] - a[i - 1]) / h[i - 1])
        l = np.ones(n); mu = np.zeros(n); z = np.zeros(n)
        for i in range(1, n - 1):
            l[i] = 2.0 * (t_src[i + 1] - t_src[i - 1]) - h[i - 1] * mu[i - 1]
            mu[i] = h[i] / l[i]
            z[i] = (alpha[i] - h[i - 1] * z[i - 1]) / l[i]
        c = np.zeros(n); b = np.zeros(n - 1); d = np.zeros(n - 1)
        for j in range(n - 2, -1, -1):
            c[j] = z[j] - mu[j] * c[j + 1]
            b[j] = (a[j + 1] - a[j]) / h[j] - h[j] * (c[j + 1] + 2.0 * c[j]) / 3.0
            d[j] = (c[j + 1] - c[j]) / (3.0 * h[j])
        idx = np.clip(np.searchsorted(t_src, t_dst, side="right") - 1, 0, n - 2)
        dt = t_dst - t_src[idx]
        return a[idx] + b[idx] * dt + c[idx] * dt**2 + d[idx] * dt**3

    def resample(pts: np.ndarray) -> np.ndarray:
        ds = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
        keep = np.concatenate([[True], ds > 1e-10])
        pts = pts[keep]
        s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1])))])
        s /= s[-1]
        beta = np.linspace(0.0, math.pi, n_side)
        t_new = 0.5 * (1.0 - np.cos(beta))
        x_new = _cubic_interp(s, pts[:, 0], t_new)
        y_new = _cubic_interp(s, pts[:, 1], t_new)
        return np.column_stack([x_new, y_new])

    upper = resample(upper_raw)
    lower = resample(lower_raw)
    # Force exact closed LE and TE
    le = 0.5 * (upper[0] + lower[0])
    te = 0.5 * (upper[-1] + lower[-1])
    upper[0] = lower[0] = le
    upper[-1] = lower[-1] = te
    return upper, lower


def _stretch_geometric(n: int, ds0: float, length: float) -> np.ndarray:
    """Solve for geometric growth ratio r such that ds0 * (r^n - 1) / (r - 1) = length."""
    if n <= 1:
        return np.array([0.0, length], dtype=np.float64)
    if ds0 * n >= length:
        return np.linspace(0.0, length, n + 1)
    lo, hi = 1.0001, 2.5
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        val = ds0 * (mid**n - 1.0) / (mid - 1.0)
        if val < length:
            lo = mid
        else:
            hi = mid
    r = 0.5 * (lo + hi)
    k = np.arange(n + 1, dtype=np.float64)
    s = ds0 * (r**k - 1.0) / (r - 1.0)
    s[0] = 0.0
    s[-1] = length
    return s


def _stretch_two_zone(
    n: int,
    ds0: float,
    near_dist: float,
    total: float,
    near_frac: float = 0.55,
) -> np.ndarray:
    """Two-zone smooth stretching: packs `near_frac` of cells in [0, near_dist] for crisp shock/wake resolution,
    then stretches smoothly from the boundary cell size out to `total` with zero size jump."""
    if near_dist <= 0.0 or near_dist >= 0.80 * total or n < 20:
        return _stretch_geometric(n, ds0, total)
    n1 = max(8, min(n - 8, int(round(n * near_frac))))
    n2 = n - n1
    # Ensure Zone 1 actually expands (ds0 * n1 < 0.92 * near_dist)
    ds0_eff = min(ds0, 0.85 * near_dist / n1)
    s1 = _stretch_geometric(n1, ds0_eff, near_dist)
    ds_mid = max(float(s1[-1] - s1[-2]), ds0_eff)
    if ds_mid * n2 >= 0.95 * (total - near_dist):
        return _stretch_geometric(n, ds0, total)
    s2 = near_dist + _stretch_geometric(n2, ds_mid, total - near_dist)
    return np.concatenate([s1, s2[1:]])


def _solve_block_tridiag_2x2(
    A: np.ndarray, B: np.ndarray, C: np.ndarray, D: np.ndarray
) -> np.ndarray:
    """Pure-NumPy 2x2 block-Thomas solver for A[i]*x[i-1] + B[i]*x[i] + C[i]*x[i+1] = D[i]."""
    n = len(D)
    cp = np.empty((n, 2, 2), dtype=np.float64)
    dp = np.empty((n, 2), dtype=np.float64)

    # i = 0
    inv = np.linalg.inv(B[0])
    cp[0] = inv @ C[0]
    dp[0] = inv @ D[0]

    for i in range(1, n):
        m = B[i] - A[i] @ cp[i - 1]
        inv = np.linalg.inv(m)
        if i < n - 1:
            cp[i] = inv @ C[i]
        dp[i] = inv @ (D[i] - A[i] @ dp[i - 1])

    x = np.empty((n, 2), dtype=np.float64)
    x[-1] = dp[-1]
    for i in range(n - 2, -1, -1):
        x[i] = dp[i] - cp[i] @ x[i + 1]
    return x


def _hyperbolic_march(
    line: np.ndarray,
    steps: np.ndarray,
    outflow: np.ndarray,
    smoothing: float = 3.0,
) -> np.ndarray:
    """Steger-Chaussee (1980) hyperbolic orthogonal C-grid marching with Chan-Steger implicit smoothing."""
    n, nj = len(line), len(steps)
    layers = np.empty((n, nj + 1, 2), dtype=np.float64)
    layers[:, 0] = line
    r = line.copy()
    w = outflow / np.linalg.norm(outflow)
    m = np.array([-w[1], w[0]])
    eye = np.eye(2)
    b_end = np.stack([w, m])
    b_inn = np.stack([np.zeros(2), -m])

    for k, ds in enumerate(steps):
        r_xi = np.empty_like(r)
        r_xi[1:-1] = 0.5 * (r[2:] - r[:-2])
        r_xi[0] = r[1] - r[0]
        r_xi[-1] = r[-1] - r[-2]

        length2 = np.maximum(np.sum(r_xi**2, axis=1), 1e-24)
        area = ds * np.sqrt(length2)
        for _ in range(2):
            area = np.concatenate([[area[0]], 0.5 * area[1:-1] + 0.25 * (area[:-2] + area[2:]), [area[-1]]])
        # Outward normal along +j: (-r_xi.y, r_xi.x)
        r_eta = (area / length2)[:, None] * np.stack([-r_xi[:, 1], r_xi[:, 0]], axis=1)
        x_xi, y_xi = r_xi[:, 0], r_xi[:, 1]
        x_eta, y_eta = r_eta[:, 0], r_eta[:, 1]
        inv = 1.0 / length2

        Cmat = np.empty((n, 2, 2))
        Cmat[:, 0, 0] = inv * (x_xi * x_eta - y_xi * y_eta)
        Cmat[:, 0, 1] = inv * (x_xi * y_eta + y_xi * x_eta)
        Cmat[:, 1, 0] = inv * (y_xi * x_eta + x_xi * y_eta)
        Cmat[:, 1, 1] = inv * (y_xi * y_eta - x_xi * x_eta)
        g = np.stack([-y_xi, x_xi], axis=1) * (inv * 2.0 * area)[:, None]

        d2 = np.zeros_like(r)
        d2[1:-1] = r[2:] - 2.0 * r[1:-1] + r[:-2]
        rhs = g + r - smoothing * d2

        sub = np.zeros((n, 2, 2), dtype=np.float64)
        dia = np.zeros((n, 2, 2), dtype=np.float64)
        sup = np.zeros((n, 2, 2), dtype=np.float64)

        sub[1:-1] = -0.5 * Cmat[1:-1] - smoothing * eye[None, :, :]
        dia[1:-1] = (1.0 + 2.0 * smoothing) * eye[None, :, :]
        sup[1:-1] = 0.5 * Cmat[1:-1] - smoothing * eye[None, :, :]

        # End boundaries: w . r_end = w . r_end(k), m . (r_end - r_inner) = 0
        dia[0] = b_end
        sup[0] = b_inn
        rhs[0] = [float(w @ r[0]), 0.0]

        sub[-1] = b_inn
        dia[-1] = b_end
        rhs[-1] = [float(w @ r[-1]), 0.0]

        r = _solve_block_tridiag_2x2(sub, dia, sup, rhs)
        layers[:, k + 1] = r
    return layers


def build_airfoil_cgrid(
    upper: np.ndarray,
    lower: np.ndarray,
    n_wake: int = 48,
    nj: int = 80,
    farfield: float = 40.0,
    dy_wall: float = 1e-5,
    shock_control: bool = False,
    near_dist: float = 1.6,
) -> tuple[np.ndarray, int, int, int, int]:
    """Generate an orthogonal Steger-Chaussee hyperbolic C-grid around an airfoil.

    When `shock_control=True`, applies two-zone radial & wake mesh control so ~65% of
    cells stay tightly clustered inside `near_dist` chords to keep shocks and wakes crisp.
    Returns (pts, ni, nj, i_wall_start, i_wall_end) where pts has shape (ni+1, nj+1, 2).
    """
    n_lo = len(lower) - 1
    n_up = len(upper) - 1
    assert n_lo == n_up, "upper and lower surfaces must have equal segment counts for wake symmetry"

    te = 0.5 * (upper[-1] + lower[-1])
    upper = upper.copy()
    lower = lower.copy()
    upper[-1] = lower[-1] = te

    # Wake along bisector of upper/lower TE tangents
    t_lo = lower[-1] - lower[-2]
    t_up = upper[-1] - upper[-2]
    wake_dir = t_lo / max(np.linalg.norm(t_lo), 1e-12) + t_up / max(np.linalg.norm(t_up), 1e-12)
    wake_dir /= max(np.linalg.norm(wake_dir), 1e-12)
    ds_te = 0.5 * (np.linalg.norm(t_lo) + np.linalg.norm(t_up))
    if shock_control:
        wake_s = _stretch_two_zone(n_wake, max(ds_te * 1.05, 1e-3), min(near_dist, 0.4 * farfield), farfield, near_frac=0.65)
    else:
        wake_s = _stretch_geometric(n_wake, max(ds_te * 1.05, 1e-3), farfield)
    wake_pts = te[None, :] + wake_s[:, None] * wake_dir[None, :]

    # Inner boundary j=0: lower wake (+far -> TE), lower (TE -> LE), upper (LE -> TE), upper wake (TE -> +far)
    inner = np.vstack([
        wake_pts[:0:-1],   # n_wake points down to TE+1
        lower[::-1],       # TE -> LE (n_lo + 1 points)
        upper[1:],         # LE+1 -> TE (n_up points)
        wake_pts[1:],      # TE+1 -> +far (n_wake points)
    ])
    ni = len(inner) - 1
    i_wall_start = n_wake
    i_wall_end = n_wake + n_lo + n_up
    wall_pts = np.vstack([lower[::-1], upper[1:]])

    # Auto-select Chan-Steger smoothing so concave aft-camber airfoils (e.g. RAE 2822) never fold
    pts = None
    last_bad = 0
    for smooth in (3.0, 6.0, 12.0, 24.0, 48.0):
        total = farfield
        cand = None
        for _ in range(3):
            if shock_control:
                steps = np.diff(_stretch_two_zone(nj, dy_wall, min(near_dist, 0.35 * total), total, near_frac=0.55))
            else:
                steps = np.diff(_stretch_geometric(nj, dy_wall, total))
            cand = _hyperbolic_march(inner, steps, outflow=wake_dir, smoothing=smooth)
            outer = cand[:, -1, :]
            d_min = float(np.hypot(outer[:, None, 0] - wall_pts[None, ::4, 0], outer[:, None, 1] - wall_pts[None, ::4, 1]).min())
            if abs(d_min - farfield) <= 0.02 * farfield:
                break
            total *= farfield / max(d_min, 1e-3)
        assert cand is not None
        p00 = cand[:-1, :-1]; p10 = cand[1:, :-1]; p11 = cand[1:, 1:]; p01 = cand[:-1, 1:]
        area2 = (p11[..., 0] - p00[..., 0]) * (p01[..., 1] - p10[..., 1]) - (p11[..., 1] - p00[..., 1]) * (p01[..., 0] - p10[..., 0])
        if np.min(area2) * np.max(area2) > 0.0:
            pts = cand
            break
        last_bad = int(np.sum(area2 * np.median(area2) <= 0.0))

    if pts is None:
        raise RuntimeError(f"C-grid has {last_bad} inverted cells even at smoothing=24; check airfoil geometry")

    # Relax first-layer spacing along the far wake (avoids 1e6 aspect ratios in the wake cut)
    h_wake = np.minimum(dy_wall * (1.2 ** np.arange(n_wake + 1)), max(ds_te, dy_wall))
    heights = np.concatenate([h_wake[:0:-1], np.zeros(n_lo + n_up + 1), h_wake[1:]])
    for i in np.flatnonzero(heights > 0):
        line_i = pts[i]
        s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(line_i, axis=0), axis=1))])
        st = np.diff(s)
        if heights[i] > st[0] * (1.0 + 1e-9):
            t_new = np.concatenate([[0.0], np.cumsum(np.maximum(st, heights[i]))])
            t_new *= s[-1] / t_new[-1]
            pts[i, :, 0] = np.interp(t_new, s, line_i[:, 0])
            pts[i, :, 1] = np.interp(t_new, s, line_i[:, 1])

    return pts, ni, nj, i_wall_start, i_wall_end


def build_ramp_grid(
    angle_deg: float = 10.0,
    ni: int = 160,
    nj: int = 80,
    x_in: float = -0.25,
    x_out: float = 1.0,
    height: float = 1.0,
) -> np.ndarray:
    """2D supersonic compression ramp grid (ni+1, nj+1, 2)."""
    xs = np.linspace(x_in, x_out, ni + 1)
    th = math.radians(angle_deg)
    y_bot = np.where(xs > 0.0, xs * math.tan(th), 0.0)
    eta = np.linspace(0.0, 1.0, nj + 1)
    pts = np.zeros((ni + 1, nj + 1, 2), dtype=np.float64)
    for i in range(ni + 1):
        pts[i, :, 0] = xs[i]
        pts[i, :, 1] = y_bot[i] + eta * (height - y_bot[i])
    return pts


def build_nozzle_grid(
    x_coords: Sequence[float],
    r_wall: Sequence[float],
    ni: int = 160,
    nj: int = 48,
    viscous: bool = False,
    dy_wall: float = 2e-4,
) -> np.ndarray:
    """2D / axisymmetric converging-diverging nozzle grid (y=0 axis at j=0, wall at j=nj)."""
    xc = np.asarray(x_coords, dtype=np.float64)
    rw = np.asarray(r_wall, dtype=np.float64)
    xs = np.linspace(xc[0], xc[-1], ni + 1)
    rs = np.interp(xs, xc, rw)
    if viscous:
        s_rev = _stretch_geometric(nj, dy_wall, 1.0)
        eta = 1.0 - s_rev[::-1]
    else:
        eta = np.linspace(0.0, 1.0, nj + 1)
    pts = np.zeros((ni + 1, nj + 1, 2), dtype=np.float64)
    for i in range(ni + 1):
        pts[i, :, 0] = xs[i]
        pts[i, :, 1] = eta * rs[i]
    return pts


def _run_ovflow(pts: np.ndarray, cfg: dict, out_dir: Path | None = None) -> dict:
    exe = binary_path()
    if exe is None:
        raise RuntimeError("ovflow GPU binary not found. Build solvers/ovflow with cargo build --release.")
    ni = pts.shape[0] - 1
    nj = pts.shape[1] - 1

    tmp_ctx = None
    if out_dir is None:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="ovflow_gpu_")
        work = Path(tmp_ctx.name)
    else:
        work = Path(out_dir)
        work.mkdir(parents=True, exist_ok=True)

    try:
        grid_bin = work / "grid.bin"
        np.ascontiguousarray(pts, dtype="<f8").tofile(grid_bin)

        full_cfg = {
            "ni": ni,
            "nj": nj,
            "grid_bin": str(grid_bin),
            "out_dir": str(work),
            **cfg,
        }
        cfg_path = work / "case.json"
        cfg_path.write_text(json.dumps(full_cfg, indent=2), encoding="utf-8")

        proc = subprocess.run(
            [str(exe), str(cfg_path)],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ovflow GPU failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")

        res = json.loads((work / "result.json").read_text(encoding="utf-8"))
        # Attach parsed surface Cp & field arrays if requested
        surf_path = work / "surface.csv"
        if surf_path.is_file():
            rows = []
            for line in surf_path.read_text(encoding="utf-8").splitlines()[1:]:
                if line.strip():
                    rows.append([float(v) for v in line.split(",")])
            res["surface_points"] = len(rows)
            if rows:
                sarr = np.asarray(rows, dtype=np.float64)
                res["cp_min"] = float(np.min(sarr[:, 2]))
                res["cp_max"] = float(np.max(sarr[:, 2]))
                res["mach_max_surf"] = float(np.max(sarr[:, 3]))
        res["work_dir"] = str(work) if out_dir is not None else ""
        return res
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def _clip_poly_2d(
    poly: list[tuple[float, float, float]],
    x0: float,
    x1: float,
    y0: float,
    y1: float,
) -> list[tuple[float, float, float]]:
    """Exact Sutherland-Hodgman 2D polygon clipping of (x, y, val) vertices against [x0, x1] x [y0, y1]."""
    planes = (
        (lambda p: p[0] >= x0, lambda a, b: (x0 - a[0]) / (b[0] - a[0])),
        (lambda p: p[0] <= x1, lambda a, b: (x1 - a[0]) / (b[0] - a[0])),
        (lambda p: p[1] >= y0, lambda a, b: (y0 - a[1]) / (b[1] - a[1])),
        (lambda p: p[1] <= y1, lambda a, b: (y1 - a[1]) / (b[1] - a[1])),
    )
    out = poly
    for inside, param in planes:
        if not out:
            return []
        nxt: list[tuple[float, float, float]] = []
        prev = out[-1]
        prev_in = inside(prev)
        for cur in out:
            cur_in = inside(cur)
            if cur_in != prev_in:
                t = float(param(prev, cur))
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                nxt.append((
                    prev[0] + t * (cur[0] - prev[0]),
                    prev[1] + t * (cur[1] - prev[1]),
                    prev[2] + t * (cur[2] - prev[2]),
                ))
            if cur_in:
                nxt.append(cur)
            prev = cur
            prev_in = cur_in
        out = nxt
    return out


def save_field_glb(
    pts: np.ndarray,
    field_bin: Path,
    mach: float,
    out_glb: str | Path,
    gamma: float = 1.4,
    quantity: str = "Mach",
    clip_box: tuple[float, float, float, float] = (-0.5, 2.0, -1.0, 1.0),
    note: str = "",
    live: bool = False,
) -> Path:
    """Export the GPU-computed structured 2D field to OpenVertical's .glb format with razor-sharp rectangular boundaries."""
    import ovfield

    ni = pts.shape[0] - 1
    nj = pts.shape[1] - 1
    q = np.fromfile(field_bin, dtype="<f4").reshape(ni, nj, 4)

    # Compute smooth cell scalar values on the full structured grid
    rho = np.maximum(q[..., 0].astype(np.float64), 1e-4)
    u = q[..., 1].astype(np.float64)
    v = q[..., 2].astype(np.float64)
    pg = q[..., 3].astype(np.float64)
    p_inf = 1.0 / gamma
    a = np.sqrt(gamma * np.maximum(p_inf + pg, 0.05 * p_inf) / rho)
    if quantity.lower() == "cp":
        val_cell = pg / (0.5 * max(mach, 1e-4) ** 2)
        unit = ""
        name = "Pressure Coefficient"
    else:
        val_cell = np.hypot(u, v) / a
        unit = ""
        name = "Mach Number"

    # Area/count-averaged nodal scalar field across the entire C-grid so clipped edges interpolate cleanly
    val_sum = np.zeros((ni + 1, nj + 1), dtype=np.float64)
    val_cnt = np.zeros((ni + 1, nj + 1), dtype=np.int32)
    for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
        val_sum[di : di + ni, dj : dj + nj] += val_cell
        val_cnt[di : di + ni, dj : dj + nj] += 1
    val_node = val_sum / np.maximum(val_cnt, 1)

    # Average coincident lower/upper wake-cut nodes along j=0 to remove any seam line
    half_i = ni // 2
    if half_i > 0:
        d_wake = np.hypot(
            pts[:half_i, 0, 0] - pts[ni : ni - half_i : -1, 0, 0],
            pts[:half_i, 0, 1] - pts[ni : ni - half_i : -1, 0, 1],
        )
        seam = np.nonzero(d_wake < 1e-5)[0]
        if len(seam):
            avg = 0.5 * (val_node[seam, 0] + val_node[ni - seam, 0])
            val_node[seam, 0] = avg
            val_node[ni - seam, 0] = avg

    x0, x1, y0, y1 = (float(c) for c in clip_box)
    qx = np.stack([pts[:-1, :-1, 0], pts[1:, :-1, 0], pts[1:, 1:, 0], pts[:-1, 1:, 0]], axis=-1)
    qy = np.stack([pts[:-1, :-1, 1], pts[1:, :-1, 1], pts[1:, 1:, 1], pts[:-1, 1:, 1]], axis=-1)

    q_xmin, q_xmax = qx.min(axis=-1), qx.max(axis=-1)
    q_ymin, q_ymax = qy.min(axis=-1), qy.max(axis=-1)
    overlaps = (q_xmax >= x0) & (q_xmin <= x1) & (q_ymax >= y0) & (q_ymin <= y1)
    fully_in = (q_xmin >= x0) & (q_xmax <= x1) & (q_ymin >= y0) & (q_ymax <= y1)
    border = overlaps & (~fully_in)

    # 1) Fast vectorized path for all quads strictly inside clip_box
    node_map = np.full((ni + 1, nj + 1), -1, dtype=np.int32)
    fi, fj = np.nonzero(fully_in)
    if len(fi):
        used_mask = np.zeros((ni + 1, nj + 1), dtype=bool)
        for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
            used_mask[fi + di, fj + dj] = True
        ui, uj = np.nonzero(used_mask)
        node_map[ui, uj] = np.arange(len(ui), dtype=np.int32)
        nodes_x = pts[ui, uj, 0].astype(np.float64).tolist()
        nodes_y = pts[ui, uj, 1].astype(np.float64).tolist()
        nodes_v = val_node[ui, uj].astype(np.float64).tolist()
        i00 = node_map[fi, fj]
        i10 = node_map[fi + 1, fj]
        i11 = node_map[fi + 1, fj + 1]
        i01 = node_map[fi, fj + 1]
        tri_inside = np.concatenate(
            [np.stack([i00, i10, i11], axis=1), np.stack([i00, i11, i01], axis=1)],
            axis=0,
        )
    else:
        nodes_x, nodes_y, nodes_v = [], [], []
        tri_inside = np.zeros((0, 3), dtype=np.int32)

    # 2) Exact Sutherland-Hodgman clipping for quads crossing the rectangular border
    clip_cache: dict[tuple[int, int], int] = {}
    bi, bj = np.nonzero(border)
    tri_border: list[tuple[int, int, int]] = []
    for ci, cj in zip(bi.tolist(), bj.tolist()):
        poly = [
            (float(pts[ci, cj, 0]), float(pts[ci, cj, 1]), float(val_node[ci, cj])),
            (float(pts[ci + 1, cj, 0]), float(pts[ci + 1, cj, 1]), float(val_node[ci + 1, cj])),
            (float(pts[ci + 1, cj + 1, 0]), float(pts[ci + 1, cj + 1, 1]), float(val_node[ci + 1, cj + 1])),
            (float(pts[ci, cj + 1, 0]), float(pts[ci, cj + 1, 1]), float(val_node[ci, cj + 1])),
        ]
        clipped = _clip_poly_2d(poly, x0, x1, y0, y1)
        if len(clipped) < 3:
            continue
        ids: list[int] = []
        for vx, vy, vv in clipped:
            key = (int(round(vx * 1e6)), int(round(vy * 1e6)))
            idx = clip_cache.get(key)
            if idx is None:
                idx = len(nodes_x)
                clip_cache[key] = idx
                nodes_x.append(vx)
                nodes_y.append(vy)
                nodes_v.append(vv)
            ids.append(idx)
        v0 = ids[0]
        for k in range(1, len(ids) - 1):
            a_i, b_i = ids[k], ids[k + 1]
            if v0 != a_i and a_i != b_i and b_i != v0:
                tri_border.append((v0, a_i, b_i))

    if not nodes_x:
        raise ValueError(f"No grid cells intersect clip_box={clip_box}")

    verts = np.column_stack([
        np.asarray(nodes_x, dtype=np.float32),
        np.asarray(nodes_y, dtype=np.float32),
        np.zeros(len(nodes_x), dtype=np.float32),
    ])
    scalars = np.asarray(nodes_v, dtype=np.float32)
    if tri_border:
        faces = np.concatenate([tri_inside, np.asarray(tri_border, dtype=np.int32)], axis=0).astype(np.uint32)
    else:
        faces = tri_inside.astype(np.uint32)

    out_p = Path(out_glb)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    meta_note = note or f"M = {mach:.2f}"
    ovfield.save(
        str(out_p), verts, faces, scalars, name=name, unit=unit, note=meta_note,
        tool="OpenVertical ovflow (GPU)",
        method=f"2D Compressible CFD · {ni}×{nj} structured C-grid",
        metres=True, live=live,
    )
    return out_p


def _prolongate_u(u_coarse: np.ndarray, ni_fine: int, nj_fine: int) -> np.ndarray:
    """Bilinear prolongation of conservative state U (ni_c, nj_c, 5) -> (ni_f, nj_f, 5) for FMG."""
    ni_c, nj_c, nc = u_coarse.shape
    si = np.linspace(0.0, ni_c - 1.0, ni_fine)
    sj = np.linspace(0.0, nj_c - 1.0, nj_fine)
    i0 = np.clip(np.floor(si).astype(np.int32), 0, ni_c - 2)
    j0 = np.clip(np.floor(sj).astype(np.int32), 0, nj_c - 2)
    wi = (si - i0)[:, None, None]
    wj = (sj - j0)[None, :, None]
    out = (
        (1.0 - wi) * (1.0 - wj) * u_coarse[i0[:, None], j0[None, :], :]
        + wi * (1.0 - wj) * u_coarse[(i0 + 1)[:, None], j0[None, :], :]
        + (1.0 - wi) * wj * u_coarse[i0[:, None], (j0 + 1)[None, :], :]
        + wi * wj * u_coarse[(i0 + 1)[:, None], (j0 + 1)[None, :], :]
    )
    return np.ascontiguousarray(out, dtype="<f4")


def solve_airfoil_gpu(
    airfoil: str | Path = "0012",
    mach: float = 0.15,
    angle: float = 10.0,
    reynolds: float = 6e6,
    turbulent: bool = True,
    viscous: bool = True,
    n_side: int = 129,
    n_wake: int = 48,
    nj: int = 80,
    farfield: float = 40.0,
    dy_wall: float | None = None,
    iters: int = 15000,
    cfl_start: float = 0.5,
    cfl_max: float = 1.3,
    limiter: bool | None = None,
    venkat_k: float = 8.0,
    flux: str = "roe",
    fmg: bool = True,
    point_vortex: bool = True,
    shock_control: bool | None = None,
    out_dir: Path | None = None,
    picture: str | Path | None = None,
    picture_quantity: str = "Mach",
    picture_clip: tuple[float, float, float, float] = (-0.4, 1.75, -0.85, 0.85),
) -> dict:
    """Solve 2D compressible Euler, Laminar NS, or SA-neg RANS around an airfoil on the GPU.

    When `fmg=True`, runs 3-level Full Multigrid grid sequencing (coarse -> medium -> fine)
    for 3-5x faster convergence and cleaner low-Mach pressure drag.
    """
    p = Path(airfoil)

    def _get_coords(ns: int) -> tuple[np.ndarray, np.ndarray]:
        if p.is_file():
            return load_dat_airfoil(p, n_side=ns)
        digits = str(airfoil).upper().replace("NACA", "").strip()
        return naca4_closed(digits, n_side=ns)

    if dy_wall is None:
        if not viscous:
            dy_wall = 2e-3
        elif turbulent:
            cf = 0.027 * (max(reynolds, 1e4) ** (-1.0 / 7.0))
            dy_wall = max(1e-6, min(5e-4, 0.45 / (max(reynolds, 1e4) * math.sqrt(0.5 * cf))))
        else:
            dy_wall = max(2e-5, min(2e-3, 0.05 / math.sqrt(max(reynolds, 100.0))))

    visc_mode = 0 if not viscous else (2 if turbulent else 1)
    # Keep Venkatakrishnan limiter active on all passes (use gentler venkat_k=15 for smooth subsonic)
    fine_lim = True if limiter is None else limiter
    eff_venkat = venkat_k if (mach > 0.45 or limiter is not None) else max(venkat_k, 15.0)

    levels: list[tuple[int, int, int, float, int, bool, float]] = []
    if fmg and n_side >= 97 and nj >= 64:
        ns1 = max(49, ((n_side - 1) // 3) + 1)
        nw1 = max(20, n_wake // 2)
        nj1 = max(32, nj // 2)
        levels.append((ns1, nw1, nj1, dy_wall * 2.5, max(5000, iters // 2), True, min(cfl_max, 1.3)))
        if n_side >= 161:
            ns2 = max(97, (n_side + ns1) // 2)
            nw2 = max(32, (n_wake + nw1) // 2)
            nj2 = max(56, (nj + nj1) // 2)
            levels.append((ns2, nw2, nj2, dy_wall * 1.4, max(6000, iters // 2), True, min(cfl_max, 1.3)))
    levels.append((n_side, n_wake, nj, dy_wall, iters, fine_lim, cfl_max if fine_lim else min(cfl_max, 1.0)))

    total_sec = 0.0
    total_steps = 0
    prev_u: np.ndarray | None = None
    last_res: dict = {}

    use_shock_control = (mach >= 1.05) if shock_control is None else bool(shock_control)
    tmp_fmg = tempfile.TemporaryDirectory(prefix="ovflow_fmg_")
    try:
        for lv_idx, (ns_l, nw_l, nj_l, dy_l, it_l, lim_l, cfl_l) in enumerate(levels):
            is_last = lv_idx == len(levels) - 1
            up_l, lo_l = _get_coords(ns_l)
            pts_l, ni_l, nj_actual, i_ws, i_we = build_airfoil_cgrid(
                up_l, lo_l, n_wake=nw_l, nj=nj_l, farfield=farfield, dy_wall=dy_l, shock_control=use_shock_control
            )
            lv_dir = Path(out_dir) if (is_last and out_dir is not None) else (Path(tmp_fmg.name) / f"lv{lv_idx}")
            lv_dir.mkdir(parents=True, exist_ok=True)
            cfg = {
                "i_wall_start": i_ws,
                "i_wall_end": i_we,
                "bc_bottom": 4,
                "bc_top": 0,
                "bc_left": 0,
                "bc_right": 0,
                "viscous": visc_mode,
                "wall_slip": 0 if viscous else 1,
                "flux_kind": 1 if flux.lower() == "hllc" else 0,
                "limiter_on": 1 if lim_l else 0,
                "axisym": 0,
                "mach": float(mach),
                "angle_deg": float(angle),
                "reynolds": float(reynolds),
                "cfl_start": float(cfl_start if prev_u is None else min(0.8, cfl_l)),
                "cfl_max": float(cfl_l),
                "venkat_k": float(eff_venkat),
                "point_vortex": bool(point_vortex and mach < 0.92),
                "iters": int(it_l),
                "tol": 1e-6,
            }
            if prev_u is not None:
                u_fine = _prolongate_u(prev_u, ni_l, nj_actual)
                init_p = lv_dir / "init_u.bin"
                u_fine.tofile(init_p)
                cfg["init_bin"] = str(init_p)

            res = _run_ovflow(pts_l, cfg, out_dir=lv_dir)
            total_sec += res["seconds"]
            total_steps += res["steps"]
            if picture is not None and (lv_dir / "field.bin").is_file():
                save_field_glb(
                    pts_l,
                    lv_dir / "field.bin",
                    mach=float(mach),
                    out_glb=picture,
                    quantity=picture_quantity,
                    clip_box=picture_clip,
                    note=f"M={mach:.2f} α={angle:.1f}° · {ni_l}×{nj_actual} GPU" + ("" if is_last else f" (FMG {lv_idx + 1}/{len(levels)})"),
                    live=not is_last,
                )
            if not is_last:
                prev_u = np.fromfile(lv_dir / "state_u.bin", dtype="<f4").reshape(ni_l, nj_actual, 5)
            else:
                last_res = res
                last_res["seconds"] = round(total_sec, 3)
                last_res["total_steps_fmg"] = total_steps
                last_res["fmg_levels"] = len(levels)
                last_res["dy_wall"] = dy_wall
                last_res["grid"] = f"{ni_l}x{nj_actual}"
                if picture is not None:
                    last_res["picture"] = str(Path(picture))
        return last_res
    finally:
        tmp_fmg.cleanup()


def solve_ramp_gpu(
    mach: float = 2.0,
    angle_deg: float = 10.0,
    ni: int = 160,
    nj: int = 80,
    iters: int = 1500,
    out_dir: Path | None = None,
) -> dict:
    """Solve 2D inviscid supersonic compression ramp on the GPU."""
    pts = build_ramp_grid(angle_deg=angle_deg, ni=ni, nj=nj)
    cfg = {
        "i_wall_start": 0,
        "i_wall_end": ni,
        "bc_bottom": 2,
        "bc_top": 0,
        "bc_left": 0,
        "bc_right": 0,
        "viscous": 0,
        "wall_slip": 1,
        "flux_kind": 1,
        "limiter_on": 1,
        "axisym": 0,
        "mach": float(mach),
        "angle_deg": 0.0,
        "reynolds": 0.0,
        "cfl_start": 2.0,
        "cfl_max": 100.0,
        "venkat_k": 1.0,
        "iters": int(iters),
        "tol": 1e-6,
    }
    return _run_ovflow(pts, cfg, out_dir=out_dir)


def check() -> None:
    """Permanent self-test verifying native GPU ovflow against exact and published benchmarks."""
    assert available(), "ovflow GPU binary not found"
    # 1. Exact Mach 2, 10 deg oblique shock (Rankine-Hugoniot: Cp2 = 0.2524, M2 = 1.6405)
    with tempfile.TemporaryDirectory(prefix="ovflow_chk_ramp_") as td:
        out_d = Path(td)
        pts = build_ramp_grid(angle_deg=10.0, ni=120, nj=60)
        cfg = dict(
            i_wall_start=0, i_wall_end=120, bc_bottom=2, bc_top=0, bc_left=0, bc_right=0,
            viscous=0, wall_slip=1, flux_kind=1, limiter_on=1, axisym=0, mach=2.0, angle_deg=0.0,
            reynolds=0.0, cfl_start=0.5, cfl_max=1.0, venkat_k=1.0, iters=1000, tol=1e-6,
        )
        r_ramp = _run_ovflow(pts, cfg, out_dir=out_d)
        rows = np.loadtxt(out_d / "surface.csv", delimiter=",", skiprows=1)
        post = rows[rows[:, 0] > 0.3]
        cp_m = float(np.median(post[:, 2]))
        m2_m = float(np.median(post[:, 3]))
        assert abs(cp_m - 0.2524) / 0.2524 < 0.02, f"Ramp Cp {cp_m:.4f} vs 0.2524"
        assert abs(m2_m - 1.6405) / 1.6405 < 0.02, f"Ramp M2 {m2_m:.4f} vs 1.6405"
        print(f"PASS [1/2] Mach 2 10 deg oblique shock (GPU {r_ramp['backend']}): Cp={cp_m:.4f} (0.2524), M2={m2_m:.4f} (1.6405) in {r_ramp['seconds']}s, {r_ramp['vram_mb']} MB")

    # 2. Transonic NACA 0012 Euler (M=0.80, a=1.25 deg; Vassberg & Jameson 2010: CL=0.3517, CD=0.02263)
    r_eu = solve_airfoil_gpu(
        airfoil="0012", mach=0.80, angle=1.25, reynolds=0.0,
        viscous=False, turbulent=False, n_side=129, n_wake=40, nj=64,
        iters=10000, cfl_start=0.5, cfl_max=1.35, flux="roe",
    )
    assert abs(r_eu["lift"] - 0.3517) / 0.3517 < 0.06, f"Euler CL {r_eu['lift']:.4f} vs 0.3517"
    assert abs(r_eu["drag"] - 0.02263) / 0.02263 < 0.06, f"Euler CD {r_eu['drag']:.5f} vs 0.02263"
    print(f"PASS [2/2] NACA 0012 Euler M=0.80 a=1.25 (GPU {r_eu['backend']}): CL={r_eu['lift']:.4f} (0.3517), CD={r_eu['drag']:.5f} (0.02263) in {r_eu['seconds']}s, {r_eu['vram_mb']} MB")


if __name__ == "__main__":
    check()
