"""OpenVertical GPU Electromagnetics & Real Current-Carrying Wires Engine (`ovem`).

Powered by our native cross-vendor Rust/wgpu GPU solver (`solvers/ovem` — Vulkan / Metal / DX12 on NVIDIA, AMD, Intel, Apple Silicon)
plus complex axisymmetric eddy-current FEM (`scikit-fem`):

- Real 3D Current-Carrying Wires & Coils on GPU:
    coils = [ovem.solenoid(radius=0.02, length=0.10, turns=100, current=5.0, wire_radius=0.4e-3)]
    res = ovem.wires_gpu(coils, probes=pts, compute_inductance=True, compute_force=True)
    # Exact Biot-Savart B(r), vector potential A(r), Neumann self/mutual inductance matrix L_ij,
    # 3D Lorentz force & torque, real copper DC + AC skin-effect resistance & Joule heating!
- 3D Full-Wave Maxwell Yee FDTD on GPU (waveguides, cavities, dielectric blocks). Not for printed antennas or traces:
  metal here fills whole cells, so a thin sheet of it comes out wrong:
    res = ovem.fdtd_gpu(eps_r, sigma, pec, dx, dt, steps, source_pos, ...)
- Iron, magnets, forces on them and charged parts: ovmag.py (NGSolve), not here.
- Axisymmetric AC Eddy Currents & Skin Effect in Real Conductors (FEM):
    res = ovem.eddy_wire_ac(radius=1e-3, freq_hz=100e3, current=1.0)
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np

MU0 = 4.0e-7 * math.pi
EPS0 = 8.8541878128e-12
C0 = 299_792_458.0
ETA0 = math.sqrt(MU0 / EPS0)

# Real physical conductor & magnetic materials
CONDUCTORS = {
    "copper":   {"rho20": 1.678e-8, "alpha": 0.00393, "mu_r": 1.0},
    "aluminum": {"rho20": 2.650e-8, "alpha": 0.00429, "mu_r": 1.0},
    "silver":   {"rho20": 1.587e-8, "alpha": 0.00380, "mu_r": 1.0},
    "gold":     {"rho20": 2.214e-8, "alpha": 0.00340, "mu_r": 1.0},
    "brass":    {"rho20": 7.000e-8, "alpha": 0.00150, "mu_r": 1.0},
}

def awg_radius(awg: int) -> float:
    """Radius (m) of standard American Wire Gauge solid round conductor."""
    d_mm = 0.127 * (92.0 ** ((36.0 - awg) / 39.0))
    return 0.5 * d_mm * 1e-3


def skin_depth(freq_hz: float, material: str = "copper", temp_c: float = 20.0, mu_r: float | None = None) -> float:
    """Electromagnetic skin depth delta (m) = sqrt(2 * rho / (omega * mu))."""
    if freq_hz <= 0:
        return float("inf")
    m = CONDUCTORS[material]
    rho = m["rho20"] * (1.0 + m["alpha"] * (temp_c - 20.0))
    mu = MU0 * (m["mu_r"] if mu_r is None else mu_r)
    return math.sqrt(rho / (math.pi * freq_hz * mu))


def wire_resistance(length_m: float, radius_m: float, material: str = "copper", temp_c: float = 20.0, freq_hz: float = 0.0) -> dict:
    """Exact DC and AC (Kelvin/Bessel skin-effect) resistance of a real round wire and copper conductivity."""
    m = CONDUCTORS[material]
    rho = m["rho20"] * (1.0 + m["alpha"] * (temp_c - 20.0))
    sigma = 1.0 / rho
    r_dc = rho * length_m / (math.pi * radius_m * radius_m)
    if freq_hz <= 0.0:
        return {"r_dc": r_dc, "r_ac": r_dc, "ac_dc_ratio": 1.0, "skin_depth_m": float("inf"), "sigma": sigma}
    from scipy.special import jv

    delta = skin_depth(freq_hz, material, temp_c)
    # Exact Bessel surface impedance of round wire: Z_s / R_dc = (ka/2) * J0(ka) / J1(ka) where k = (1 - j)/delta
    ka = (1.0 - 1j) * radius_m / delta
    ratio_complex = 0.5 * ka * jv(0, ka) / jv(1, ka)
    ac_dc = max(1.0, float(ratio_complex.real))
    return {
        "r_dc": r_dc,
        "r_ac": r_dc * ac_dc,
        "ac_dc_ratio": ac_dc,
        "skin_depth_m": delta,
        "sigma": sigma,
        "l_int_ratio": float(ratio_complex.imag / max(0.25 * (radius_m / delta) ** 2, 1e-12)),
    }


def _program() -> str:
    name = "ovem.exe" if os.name == "nt" else "ovem"
    candidates = [
        os.environ.get("OPENVERTICAL_OVEM"),
        shutil.which("ovem"),
        Path(__file__).resolve().parents[2] / "solvers" / "ovem" / "target" / "release" / name,
        Path(__file__).resolve().parents[2] / "bin" / name,
        Path.home() / ".openvertical" / "toolbox" / "ovem" / name,
        Path(__file__).resolve().with_name(name),
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    raise FileNotFoundError("Native GPU ovem binary not found. Build solvers/ovem (`cargo build --release`).")


@dataclass
class WireCoil:
    """Real physical 3D current-carrying wire or multi-turn coil."""
    points: np.ndarray       # shape (M, 3) polyline vertices in metres
    current: float           # current in Amperes
    wire_radius: float       # conductor radius in metres
    material: str = "copper"
    temp_c: float = 20.0
    name: str = "coil"

    @property
    def length(self) -> float:
        diffs = np.diff(self.points, axis=0)
        return float(np.linalg.norm(diffs, axis=1).sum())

    def resistance(self, freq_hz: float = 0.0) -> dict:
        return wire_resistance(self.length, self.wire_radius, self.material, self.temp_c, freq_hz)

    def joule_watts(self, freq_hz: float = 0.0) -> float:
        return (self.current ** 2) * self.resistance(freq_hz)["r_ac"]


def straight_wire(p0, p1, current: float, wire_radius: float = 0.5e-3, segments: int = 32, material="copper", name="wire") -> WireCoil:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    t = np.linspace(0.0, 1.0, segments + 1)[:, None]
    return WireCoil(points=p0 + t * (p1 - p0), current=current, wire_radius=wire_radius, material=material, name=name)


def circular_loop(center=(0, 0, 0), radius: float = 0.05, axis: str = "z", current: float = 1.0,
                  wire_radius: float = 0.5e-3, segments: int = 128, material="copper", name="loop") -> WireCoil:
    th = np.linspace(0.0, 2.0 * math.pi, segments + 1)
    c = np.asarray(center, float)
    if axis == "z":
        pts = np.column_stack([radius * np.cos(th), radius * np.sin(th), np.zeros_like(th)]) + c
    elif axis == "x":
        pts = np.column_stack([np.zeros_like(th), radius * np.cos(th), radius * np.sin(th)]) + c
    else:
        pts = np.column_stack([radius * np.sin(th), np.zeros_like(th), radius * np.cos(th)]) + c
    return WireCoil(points=pts, current=current, wire_radius=wire_radius, material=material, name=name)


def solenoid(radius: float, length: float, turns: int, current: float, wire_radius: float = 0.4e-3,
             center=(0, 0, 0), segs_per_turn: int = 36, layers: int = 1, layer_pitch: float | None = None,
             material="copper", name="solenoid") -> WireCoil:
    """Real multi-turn / multi-layer helical solenoid coil along the z-axis."""
    c = np.asarray(center, float)
    dr = layer_pitch if layer_pitch is not None else 2.2 * wire_radius
    turns_per_layer = max(1, turns // layers)
    all_pts = []
    for lay in range(layers):
        r_l = radius + lay * dr
        n_t = turns - lay * turns_per_layer if lay == layers - 1 else turns_per_layer
        n_s = max(16, n_t * segs_per_turn)
        th = np.linspace(0.0, 2.0 * math.pi * n_t, n_s + 1)
        z0, z1 = (-0.5 * length, 0.5 * length) if lay % 2 == 0 else (0.5 * length, -0.5 * length)
        z = np.linspace(z0, z1, n_s + 1)
        pts = np.column_stack([r_l * np.cos(th), r_l * np.sin(th), z]) + c
        all_pts.append(pts if lay == 0 else pts[1:])
    return WireCoil(points=np.vstack(all_pts), current=current, wire_radius=wire_radius, material=material, name=name)


def helmholtz(radius: float, turns_per_coil: int, current: float, wire_radius: float = 0.5e-3,
              segs_per_turn: int = 64, material="copper") -> list[WireCoil]:
    """Matched Helmholtz coil pair separated by exact distance R along z (cancels d^2B/dz^2 at origin)."""
    coil_len = max(2.0 * wire_radius * max(turns_per_coil - 1, 0), 1e-6)
    if turns_per_coil == 1:
        c1 = circular_loop((0, 0, -0.5 * radius), radius, "z", current, wire_radius, segs_per_turn, material, "helmholtz_neg")
        c2 = circular_loop((0, 0, +0.5 * radius), radius, "z", current, wire_radius, segs_per_turn, material, "helmholtz_pos")
    else:
        c1 = solenoid(radius, coil_len, turns_per_coil, current, wire_radius, (0, 0, -0.5 * radius), segs_per_turn, material=material, name="helmholtz_neg")
        c2 = solenoid(radius, coil_len, turns_per_coil, current, wire_radius, (0, 0, +0.5 * radius), segs_per_turn, material=material, name="helmholtz_pos")
    return [c1, c2]


def toroid(major_radius: float, minor_radius: float, turns: int, current: float, wire_radius: float = 0.4e-3,
           segs_per_turn: int = 24, material="copper", name="toroid") -> WireCoil:
    """Real 3D toroidal winding around the z-axis."""
    n_s = turns * segs_per_turn
    phi = np.linspace(0.0, 2.0 * math.pi, n_s + 1)
    theta = turns * phi
    r = major_radius + minor_radius * np.cos(theta)
    pts = np.column_stack([r * np.cos(phi), r * np.sin(phi), minor_radius * np.sin(theta)])
    return WireCoil(points=pts, current=current, wire_radius=wire_radius, material=material, name=name)


def planar_spiral(r_inner: float, r_outer: float, turns: float, current: float, trace_width: float = 0.5e-3,
                  trace_thick: float = 35e-6, segs_per_turn: int = 48, material="copper", name="pcb_spiral") -> WireCoil:
    """Real planar Archimedean PCB copper spiral inductor (equivalent GMD wire radius for rectangular trace: 0.2235*(w+t))."""
    n_s = max(24, int(round(turns * segs_per_turn)))
    th = np.linspace(0.0, 2.0 * math.pi * turns, n_s + 1)
    r = np.linspace(r_inner, r_outer, n_s + 1)
    pts = np.column_stack([r * np.cos(th), r * np.sin(th), np.zeros_like(th)])
    # Rosa/Grover equivalent round-wire radius for a rectangular trace (GMD_rect = 0.2235*(w+t), GMD_round = 0.7788*a)
    a_eq = 0.2235 * (trace_width + trace_thick) / 0.7788
    return WireCoil(points=pts, current=current, wire_radius=a_eq, material=material, name=name)


def wires_gpu(coils: list[WireCoil], probes=None, compute_inductance: bool = True, compute_force: bool = True,
              b_ext=(0.0, 0.0, 0.0), torque_origin=(0.0, 0.0, 0.0), freq_hz: float = 0.0) -> dict:
    """Evaluate exact 3D Biot-Savart B(r), vector potential A(r), Neumann inductance matrix L_ij, and 3D Lorentz force/torque on GPU."""
    exe = _program()
    seg_chunks = []
    for cid, coil in enumerate(coils):
        pts = np.asarray(coil.points, dtype=np.float32)
        p0, p1 = pts[:-1], pts[1:]
        m = len(p0)
        arr = np.zeros((m, 12), dtype=np.float32)
        arr[:, 0:3] = p0
        arr[:, 3] = float(coil.current)
        arr[:, 4:7] = p1
        arr[:, 7] = float(coil.wire_radius)
        arr[:, 8] = float(cid)
        seg_chunks.append(arr)
    segs = np.vstack(seg_chunks) if seg_chunks else np.zeros((0, 12), dtype=np.float32)

    if probes is not None and len(probes) > 0:
        pr = np.asarray(probes, dtype=np.float32).reshape(-1, 3)
        probes4 = np.zeros((len(pr), 4), dtype=np.float32)
        probes4[:, :3] = pr
    else:
        probes4 = np.zeros((0, 4), dtype=np.float32)

    with tempfile.TemporaryDirectory(prefix="ovem_wires_") as td:
        td_p = Path(td)
        (td_p / "meta.json").write_text(json.dumps({
            "n_segs": int(len(segs)),
            "n_probes": int(len(probes4)),
            "n_coils": int(len(coils)),
            "compute_inductance": bool(compute_inductance),
            "compute_force": bool(compute_force),
            "b_ext": [float(v) for v in b_ext],
            "torque_origin": [float(v) for v in torque_origin],
        }), encoding="utf-8")
        segs.tofile(td_p / "segs.bin")
        if len(probes4) > 0:
            probes4.tofile(td_p / "probes.bin")
        proc = subprocess.run(
            [exe, "wires", str(td_p)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ovem wires failed: {(proc.stderr or proc.stdout).strip()[-400:]}")
        stats = json.loads(proc.stdout.strip().splitlines()[-1])
        B = np.fromfile(td_p / "B.bin", dtype=np.float32).reshape(-1, 4) if len(probes4) > 0 else np.zeros((0, 4), np.float32)
        A = np.fromfile(td_p / "A.bin", dtype=np.float32).reshape(-1, 4) if len(probes4) > 0 else np.zeros((0, 4), np.float32)

    L = np.asarray(stats["inductance_matrix"], dtype=np.float64)
    # Coupling matrix k_ij = M_ij / sqrt(L_ii * L_jj)
    k_mat = np.zeros_like(L)
    for i in range(len(coils)):
        for j in range(len(coils)):
            if L[i, i] > 0 and L[j, j] > 0:
                k_mat[i, j] = L[i, j] / math.sqrt(L[i, i] * L[j, j])
    elec = [c.resistance(freq_hz) | {"joule_w": c.joule_watts(freq_hz), "length_m": c.length} for c in coils]
    return {
        "B": B[:, :3], "B_mag": B[:, 3], "A": A[:, :3],
        "L": L, "k": k_mat,
        "forces": np.asarray(stats["forces"], dtype=np.float64),
        "torques": np.asarray(stats["torques"], dtype=np.float64),
        "conductors": elec,
        "gpu_ms": stats["gpu_ms"], "total_ms": stats["total_ms"],
        "gpu": stats["gpu"], "backend": stats["backend"],
    }


def fdtd_gpu(eps_r, sigma, pec, dx: float, dt: float, steps: int, source_pos, source_axis: int = 2,
             source_kind: str = "gaussian", source_freq: float = 0.0, source_t0: float = 0.0,
             source_spread: float = 1e-10, source_amp: float = 1.0, probes=(), pec_walls: bool | int = False,
             picture=None, slice_axis: int = 1, slice_index: int | None = None, slice_frames: int = 32,
             note: str = "") -> dict:
    """3D GPU full-wave Maxwell Yee FDTD simulation (`ovem fdtd`). Pass `picture="simulation_wave.glb"` for an animated 3D WebGPU wave."""
    exe = _program()
    eps_r = np.asarray(eps_r, dtype=np.float32)
    nz, ny, nx = eps_r.shape
    mat = np.zeros((nz, ny, nx, 4), dtype=np.float32)
    mat[..., 0] = eps_r
    mat[..., 1] = np.broadcast_to(np.asarray(sigma, np.float32), (nz, ny, nx))
    mat[..., 2] = np.broadcast_to(np.asarray(pec, np.float32), (nz, ny, nx))

    want_slice = picture is not None
    s_ax = int(slice_axis) if want_slice else -1
    s_idx = int(([nx, ny, nz][slice_axis] // 2) if slice_index is None else slice_index) if want_slice else 0
    s_fr = int(slice_frames) if want_slice else 0

    pw_val = 7 if pec_walls is True else (0 if pec_walls is False else int(pec_walls))
    with tempfile.TemporaryDirectory(prefix="ovem_fdtd_") as td:
        td_p = Path(td)
        (td_p / "meta.json").write_text(json.dumps({
            "nx": int(nx), "ny": int(ny), "nz": int(nz), "dx": float(dx), "dt": float(dt), "steps": int(steps),
            "pec_walls": pw_val,
            "source_pos": [int(v) for v in source_pos], "source_axis": int(source_axis),
            "source_kind": source_kind, "source_freq": float(source_freq),
            "source_t0": float(source_t0), "source_spread": float(source_spread), "source_amp": float(source_amp),
            "probes": [[int(v) for v in p] for p in probes],
            "slice_axis": s_ax, "slice_index": s_idx, "slice_frames": s_fr,
        }), encoding="utf-8")
        mat.tofile(td_p / "mat.bin")
        proc = subprocess.run(
            [exe, "fdtd", str(td_p)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ovem fdtd failed: {(proc.stderr or proc.stdout).strip()[-400:]}")
        stats = json.loads(proc.stdout.strip().splitlines()[-1])
        po = np.fromfile(td_p / "probes_out.bin", dtype=np.float32).reshape(steps, len(probes), 4) if len(probes) else np.zeros((steps, 0, 4), np.float32)
        slice_arr = None
        if want_slice and (td_p / "slice_out.bin").is_file():
            dims = (nz, ny) if s_ax == 0 else ((nz, nx) if s_ax == 1 else (ny, nx))
            slice_arr = np.fromfile(td_p / "slice_out.bin", dtype=np.float32).reshape(s_fr, dims[0], dims[1])

    if picture is not None and slice_arr is not None:
        import ovfield
        # A flat sheet, raised by the field so the wave can be seen. The cells right at the source are left out of the picture.
        raw_s = slice_arr.astype(float)
        if s_ax == 1 and source_pos[2] + 3 < raw_s.shape[1]:
            raw_s = raw_s[:, source_pos[2] + 3:, :]
        n_a, n_b = raw_s.shape[1], raw_s.shape[2]
        pts, tris = ovfield.sheet(np.arange(n_a) * dx, np.arange(n_b) * dx, 0.0)
        vals_vis = raw_s.reshape(s_fr, -1)
        moved = np.zeros((s_fr, len(pts), 3))
        moved[:, :, 2] = vals_vis / (np.abs(vals_vis).max() or 1.0) * 0.10 * max(n_a, n_b) * dx
        t_fr = np.linspace(0.0, (steps - 1) * dt * 1e9, s_fr)
        ovfield.save(picture, pts, tris, vals_vis, "Electric field", "V/m",
                     times=t_fr, moved=moved, magnify=1.0, metres=True,
                     note=note or f"{nx}×{ny}×{nz} GPU FDTD ({stats['mcells_s']:.0f} Mcells/s)")

    return {
        "probes_E": po[..., :3], "probes_Hmag": po[..., 3],
        "slice": slice_arr,
        "time": np.arange(steps, dtype=np.float64) * dt,
        "mcells_s": stats["mcells_s"], "gpu_ms": stats["gpu_ms"],
        "gpu": stats["gpu"], "backend": stats["backend"],
    }


def eddy_wire_ac(radius: float, freq_hz: float, current: float = 1.0, material: str = "copper", temp_c: float = 20.0, n_r: int = 120) -> dict:
    """Axisymmetric 1D radial complex FEM eddy-current solver for AC skin effect in a real cylindrical wire:
    Solves (1/r) d/dr (r dJz/dr) - j*omega*mu*sigma * Jz = 0 with total current integral int(2*pi*r*Jz dr) = I.
    """
    from skfem import Basis, BilinearForm, ElementLineP1, MeshLine

    m = CONDUCTORS[material]
    rho = m["rho20"] * (1.0 + m["alpha"] * (temp_c - 20.0))
    sigma = 1.0 / rho
    mu = MU0 * m["mu_r"]
    omega = 2.0 * math.pi * freq_hz

    # Cluster elements near outer wire skin (r -> radius) so high-frequency skin depths resolve cleanly!
    u = np.linspace(0.0, 1.0, n_r + 1)
    r_nodes = radius * (1.0 - (1.0 - u) ** 2.2)
    msh = MeshLine(r_nodes)
    basis = Basis(msh, ElementLineP1())

    @BilinearForm
    def a_diff(u_f, v_f, w):
        return w.x[0] * u_f.grad[0] * v_f.grad[0]

    @BilinearForm
    def a_mass(u_f, v_f, w):
        return w.x[0] * u_f * v_f

    K = a_diff.assemble(basis).astype(np.complex128)
    M = a_mass.assemble(basis).astype(np.complex128)
    A = K + 1j * omega * mu * sigma * M

    # Unit surface current density Jz(a) = 1.0 (Dirichlet at outer radius r = a), then scale by total current I
    free = np.arange(basis.N - 1)
    rhs = -A[free, basis.N - 1].toarray().ravel()
    from scipy.sparse.linalg import spsolve
    J_unit = np.ones(basis.N, dtype=np.complex128)
    J_unit[free] = spsolve(A[free][:, free].tocsc(), rhs)

    # Exact radial integral of 2*pi*r*J dr using finite-element mass weights
    I_unit = 2.0 * math.pi * float(np.real(M.sum(axis=1).A1 @ J_unit)) + 1j * 2.0 * math.pi * float(np.imag(M.sum(axis=1).A1 @ J_unit))
    J = J_unit * (current / I_unit)

    # Power dissipation per unit length: P' = (1/sigma) * int(2*pi*r |J|^2 dr) = I_rms^2 * R_ac' (with I peak -> 0.5)
    # For RMS current `current`: R_ac' = (1 / (sigma * I^2)) * int(2*pi*r |J|^2 dr)
    # Compute exact quadrature via FEM mass matrix: J^H M J = int(r |J|^2 dr)
    p_per_m = (2.0 * math.pi / sigma) * float(np.real(np.vdot(J, M @ J)))
    r_ac_per_m = p_per_m / (current ** 2)
    r_dc_per_m = rho / (math.pi * radius * radius)
    # Surface electric field E_z(a) = J(a)/sigma -> complex impedance Z' = E_z(a) / I = R_ac' + j*omega*L_int'
    z_per_m = (J[-1] / sigma) / current
    l_int_per_m = float(z_per_m.imag) / max(omega, 1e-30)
    return {
        "r_nodes": r_nodes, "J_complex": J, "J_mag": np.abs(J),
        "r_dc_per_m": r_dc_per_m, "r_ac_per_m": r_ac_per_m,
        "ac_dc_ratio": r_ac_per_m / r_dc_per_m,
        "l_int_per_m": l_int_per_m,
        "skin_depth_m": skin_depth(freq_hz, material, temp_c),
    }


def save_wires_field(path, coils: list[WireCoil], grid_n: int = 56, pad: float = 0.35,
                     freq_hz: float = 0.0, tube_scale: float = 2.0, note: str = "", *, vector_path=None) -> dict:
    """The coils and the field on a plane through their middle, for the viewer. With freq_hz: one period, the current being the peak."""
    import ovfield

    all_pts = np.vstack([c.points for c in coils])
    lo, hi = all_pts.min(0), all_pts.max(0)
    mid = 0.5 * (lo + hi)
    span = max(float(np.max(hi - lo)), 0.02)
    half = 0.5 * span * (1.0 + pad)

    # In glTF Y-up (+y CAD maps to -Z BEHIND the coils from the default +Z camera!), placing the backdrop
    # at y_back = hi[1] + 0.08*span keeps BOTH complete 360° 3D multi-turn copper Helmholtz coils unobstructed in front!
    xs = np.linspace(mid[0] - half, mid[0] + half, grid_n)
    zs = np.linspace(mid[2] - half, mid[2] + half, grid_n)
    y_back = float(hi[1]) + 0.08 * span
    s_pts, s_tris = ovfield.sheet(xs, y_back, zs)
    eval_pts = s_pts.copy()
    eval_pts[:, 1] = mid[1]
    res = wires_gpu(coils, probes=eval_pts, compute_inductance=False, compute_force=False)
    # The coils are drawn thicker than their wire, and coloured by the field at the surface that is drawn.
    tube_r = max(float(np.mean([c.wire_radius for c in coils])) * tube_scale, 0.0065 * span)
    t_pts, t_tris, _ = ovfield.tubes([c.points for c in coils], radius=tube_r, sides=8)
    near = wires_gpu(coils, probes=t_pts, compute_inductance=False, compute_force=False)
    pts, tris = np.vstack([s_pts, t_pts]), np.vstack([s_tris, t_tris + len(s_pts)])
    peak = np.concatenate([res["B_mag"], near["B_mag"]]).astype(float) * 1e3
    times = None
    if freq_hz:
        times = np.linspace(0.0, 1.0 / freq_hz, 24)
        peak = np.abs(np.cos(2 * math.pi * freq_hz * times))[:, None] * peak
    ovfield.save(path, pts, tris, peak, "Magnetic flux density", "mT", times=times, metres=True, note=note,
                 method="Midplane magnitude on offset backdrop · display wire radii enlarged")
    if vector_path is not None:
        vectors = np.asarray(res["B"], float)*1e3
        if times is not None:
            # Instantaneous signed direction, unlike the magnitude on the backdrop.
            vectors = np.cos(2*math.pi*freq_hz*times)[:, None, None]*vectors[None]
        ovfield.arrows(vector_path, eval_pts, vectors, "Magnetic flux density", "mT", times=times, tool="ovem")
    return res


def _self_test():
    # Quick smoke test on real circular copper loop: exact center field Bz = mu0 * I / (2 * R)
    R = 0.05
    I = 10.0
    loop = circular_loop(radius=R, current=I, wire_radius=0.5e-3, segments=128)
    res = wires_gpu([loop], probes=[[0.0, 0.0, 0.0]], compute_inductance=True, compute_force=False)
    bz = float(res["B"][0, 2])
    bz_exact = MU0 * I / (2.0 * R)
    L_meas = float(res["L"][0, 0])
    L_exact = MU0 * R * (math.log(8.0 * R / 0.5e-3) - 1.75)
    assert abs(bz - bz_exact) / bz_exact < 1e-3, f"Bz mismatch: {bz} vs {bz_exact}"
    assert abs(L_meas - L_exact) / L_exact < 0.02, f"L mismatch: {L_meas} vs {L_exact}"
    print(f"ovem ok ({res['gpu']} {res['backend']}): Bz={bz:.6e} T (exact {bz_exact:.6e}), L={L_meas*1e9:.2f} nH (exact {L_exact*1e9:.2f} nH) in {res['gpu_ms']:.2f} ms")


if __name__ == "__main__":
    _self_test()
