"""Experimental 3D compressible GPU finite volumes for OpenVertical.

    import ovrans
    m = ovrans.load("fluid.msh", walls=["fin"], monitor=["fin"])
    case = ovrans.Case(mach=2, alpha=10, reynolds=165400, area=12.972)
    result = ovrans.solve(m,case,"trial",steps=500)

Mesh lengths, reference area and Reynolds length must use consistent units.
State scales: freestream density, sound speed and reference length. No CPU fallback.
"""

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

if __package__:
    from . import ovmesh3d
    from .ovrans_kernels import SOURCE
else:
    import ovmesh3d
    from ovrans_kernels import SOURCE

MODELS = ("euler", "laminar", "sa", "sst")


@dataclass(frozen=True)
class Case:
    mach: float
    alpha: float
    reynolds: float
    area: float
    model: str = "sa"
    temperature: float = 160.083
    length: float = 1.0
    intensity: float = 0.01
    viscosity_ratio: float = 10.0
    cfl: float = 0.65
    cfl_max: float = 100.0
    order: int = 2
    venkat_k: float = 1.0
    multigrid: bool = True
    prism_lines: bool = True
    lusgs: bool = True
    gmres: int = 6
    precision: str = "mixed"
    freeze_limiter: int = 0
    gamma: float = 1.4
    prandtl: float = 0.72
    prandtl_t: float = 0.90
    sutherland: float = 110.4

    def __post_init__(self):
        if self.precision not in ("mixed", "double") or self.model not in MODELS or self.order not in (1, 2) or any(
            not np.isfinite(x) for x in asdict(self).values() if not isinstance(x, str)
        ):
            raise ValueError("Unknown closure, order or non-finite input")
        if (
            min(
                self.mach,
                self.reynolds,
                self.area,
                self.length,
                self.temperature,
                self.cfl,
                self.cfl_max,
                self.venkat_k,
                self.intensity,
                self.viscosity_ratio,
                self.prandtl,
                self.prandtl_t,
            )
            <= 0
            or self.gamma <= 1.0
            or self.sutherland < 0.0
            or self.freeze_limiter < 0
            or self.gmres < 0
        ):
            raise ValueError("Flow scales, gas properties and CFL must be positive (gamma > 1)")

    def free(self):
        a = np.deg2rad(self.alpha)
        nu = self.mach / self.reynolds
        k = w = 0.0
        if self.model == "sa":
            k = 3 * nu
        if self.model == "sst":
            k = 1.5 * (self.intensity * self.mach) ** 2
            w = k / (nu * self.viscosity_ratio)
        return np.array(
            [1, self.mach * np.cos(a), 0, self.mach * np.sin(a), 1.0 / self.gamma, k, w, 0],
            dtype=float,
        )


def load(path, **kwargs):
    return ovmesh3d.prepare(
        *ovmesh3d.read(path, patches=kwargs.pop("patches", None)), **kwargs
    )


def select_device(cl, fp64=False):
    """Select a physical GPU, with FP64 only when a run asks for it. Skip broken ICDs on mixed-driver hosts."""
    match = os.environ.get("OV_DEVICE", "").strip().casefold()
    devices, errors = [], []
    for platform in cl.get_platforms():
        try:
            for device in platform.get_devices(cl.device_type.GPU):
                if (device.type & cl.device_type.GPU and (device.double_fp_config or not fp64)
                        and match in device.name.casefold()):
                    devices.append(device)
        except cl.Error as exc:
            errors.append(str(exc))
    if not devices:
        need = " with FP64, which precision='double' needs; 'mixed' runs on any GPU" if fp64 else ""
        raise RuntimeError(f"No OpenCL GPU matches OV_DEVICE={match!r}{need}. " + " ".join(errors))
    # a graphics card before the graphics inside a processor, which counts the whole RAM as its own
    return max(devices, key=lambda d: ("nvidia" in d.vendor.casefold(), not d.host_unified_memory, d.global_mem_size))


def _away(mesh):
    """unit vector away from the wall in the flat cells of wall layers, zero elsewhere"""
    n, nb, area = len(mesh["vol"]), mesh["nb"], mesh["normal"]
    out = np.zeros((n, 4), np.float32)
    if os.environ.get("OV_MAP", "1") == "0":
        return out
    own = np.repeat(np.arange(n), np.diff(mesh["ptr"]))
    flat = np.zeros(n, bool)
    flat[own[np.sqrt(area[:, 3]) > 3 * mesh["delta"][:, 3]]] = True
    d = mesh["dist"]
    f = np.where((nb == -2) | (nb == -3), 0.0, 0.5 * (d[own] + d[np.where(nb >= 0, nb, own)])) * area[:, 3]
    g = np.stack([np.bincount(own, f * area[:, k], n) for k in range(3)], 1)
    size = np.linalg.norm(g, axis=1)
    use = flat & (np.abs(size / mesh["vol"] - 1) < 0.5)                    # not in corners, where the nearest wall changes
    out[use, :3] = g[use] / size[use, None]
    return out


def _stacks(mesh, flat=4.0):
    """cell below and above (-1: none) in stacks of flat cells, from the wall outwards, for any cell shape and numbering"""
    n, nb, area, d = len(mesh["vol"]), mesh["nb"], mesh["normal"][:, 3], mesh["dist"]
    own = np.repeat(np.arange(n), np.diff(mesh["ptr"]))
    f = np.flatnonzero((nb >= 0) & (np.sqrt(area) > flat * mesh["delta"][:, 3]))
    f = f[np.argsort(area[f], kind="stable")]                                # the largest face is written last
    link = np.full((2, n), -1, np.int32)
    for k in (0, 1):
        g = f[(d[nb[f]] > d[own[f]]) if k else (d[nb[f]] < d[own[f]])]
        link[k, own[g]] = nb[g]
    here = np.arange(n)
    ok = [(link[k] >= 0) & (link[1 - k][np.maximum(link[k], 0)] == here) for k in (0, 1)]
    return np.stack([np.where(ok[k], link[k], -1) for k in (0, 1)], 1).astype(np.int32)


class GPU:
    def __init__(self, mesh, case, q):
        import pyopencl as cl

        self.cl = cl
        self.device = select_device(cl, fp64=case.precision == "double")
        self.context = context = cl.Context([self.device])
        self.queue = cl.CommandQueue(context)
        opts = [
            f"-DG={float(case.gamma):.17g}",
            f"-DPR={float(case.prandtl):.17g}",
            f"-DPRT={float(case.prandtl_t):.17g}",
        ]
        # mixed: fluxes, gradients and the implicit solve in FP32, the state and its update in FP64
        self.mixed = case.precision == "mixed"
        # split: no FP64 on this card, so the state is a pair of FP32 numbers; OV_FP64=0 asks for it anywhere
        self.split = self.mixed and (not self.device.double_fp_config or os.environ.get("OV_FP64") == "0")
        self.real = real = np.float32 if self.mixed else np.float64
        if self.mixed:
            opts += ["-DMIXED", "-cl-single-precision-constant"]
        if self.split:
            opts.append("-DSPLIT")
        if mesh.get("exact"):
            opts.append("-DEXACT")
        self.options = opts
        program = cl.Program(context, SOURCE).build(options=opts)
        self.kernels = {k.function_name: k for k in program.all_kernels()}
        self.workgroups = {}
        for name, kernel in self.kernels.items():
            cap = min(128, self.device.max_work_item_sizes[0], self.device.max_work_group_size,
                      kernel.get_work_group_info(cl.kernel_work_group_info.WORK_GROUP_SIZE, self.device))
            self.workgroups[name] = 1 << (int(cap).bit_length() - 1)
        self.n = n = len(q)
        self.nc = (n + 7) // 8
        self.case = case
        self.allocated = 0

        def buf(data):
            flags = cl.mem_flags
            size = data if isinstance(data, int) else data.nbytes
            self.allocated += size
            if (
                size > self.device.max_mem_alloc_size
                or self.allocated > 0.8 * self.device.global_mem_size
            ):
                raise MemoryError("OpenCL allocation exceeds configured device budget")
            if isinstance(data, int):
                return cl.Buffer(context, flags.READ_WRITE, size)
            return cl.Buffer(
                context,
                flags.READ_WRITE | flags.COPY_HOST_PTR,
                hostbuf=np.ascontiguousarray(data),
            )

        self.ptr, self.nb, self.group, self.members = [
            buf(mesh[k]) for k in ("ptr", "nb", "group", "members")
        ]
        nm = mesh["normal"].copy()
        nm[:, 3] /= case.length**2
        self.nm = buf(real(nm))
        self.ds = buf(real(mesh["delta"] / case.length))
        skew = (
            mesh["skew"].astype(np.float32) / np.float32(case.length)
            if "skew" in mesh
            else np.zeros((len(mesh["nb"]), 4), np.float32)
        )
        self.skew = buf(skew)
        self.vol = buf(real(mesh["vol"] / case.length**3))
        self.wall = buf(real(mesh["dist"] / case.length))
        self.away = buf(_away(mesh))
        self.q = buf(self._pair(q) if self.split else q)
        self.qf = buf(n * 32) if self.mixed else self.q  # the state as the kernels read it
        self.free = buf(real(case.free()))
        # FP32 gradients (8 float4 = 128 B/cell) + Venkatakrishnan limiters (float8 = 32 B/cell)
        self.grad = buf(n * 128)
        self.lim = buf(n * 32)
        self.eddy = buf(n * 4 * real().nbytes)
        # rhs & monitor; FP32 implicit multigrid smoother vectors & matrix coefficients
        self.rhs, self.mon = [buf(n * 8 * real().nbytes) for _ in range(2)]
        self.dx, self.tmp = [buf(n * 32) for _ in range(2)]
        self.cx, self.cy = [buf(self.nc * 32) for _ in range(2)]
        self.diag = buf(n * 4)
        self.diag_t = buf(n * 8)
        self.off = buf(len(mesh["nb"]) * 4)
        self.off_t = buf(len(mesh["nb"]) * 4)
        self.line_args = ()
        links = _stacks(mesh) if case.prism_lines else None
        if links is not None and links.max() >= 0:
            self.line_args = (buf(links), buf(n * 16)) + ((buf(n * 100),) if case.lusgs else ())
        # Optional Left-Preconditioned GMRES(m) workspace (automatically sized inside 80% VRAM budget).
        self.gmres_v = ()
        self.gmres_rhs = None
        self.gmres_turb = None
        self.dot_partials = None
        self.dot_host = None
        if case.lusgs and case.gmres > 0:
            dot_wg = self.workgroups["flow_dot"]
            n_groups = (n + dot_wg - 1) // dot_wg
            fixed_extra = n * 8 * real().nbytes + n * 32 + n_groups * 8
            budget = int(0.75 * self.device.global_mem_size) - self.allocated - fixed_extra
            max_m = min(int(case.gmres), max(0, budget // (n * 32)))
            if max_m >= 2:
                self.gmres_rhs = buf(n * 8 * real().nbytes)
                self.gmres_turb = buf(n * 32)
                self.gmres_v = tuple(buf(n * 32) for _ in range(max_m))
                self.dot_partials = buf(n_groups * 8)
                self.dot_host = np.empty((n_groups, 2), np.float32) if self.split else np.empty(n_groups)
        self.flags = buf(np.zeros(2, np.int32))
        self.cfl_now = float(case.cfl)
        self.limiter_frozen = False
        self.props = (
            real(case.mach / case.reynolds),
            real(case.sutherland / case.temperature),
            np.int32(MODELS.index(case.model)),
        )
        self.host = np.empty(q.shape, real)
        self.res_host = np.empty(q.shape, real)

    @staticmethod
    def _pair(q):
        """FP64 state as the FP32 pair of a card without FP64: 8 values, then their 8 rests"""
        value = q.astype(np.float32)
        return np.hstack((value, (q - value).astype(np.float32)))

    def copy(self, target, src):
        if self.split and src is self.q and isinstance(target, np.ndarray):
            pair = np.empty((self.n, 16), np.float32)
            self.cl.enqueue_copy(self.queue, pair, src, is_blocking=True)
            np.add(pair[:, :8], pair[:, 8:], out=target, dtype=np.float64)
            return
        if self.split and target is self.q and isinstance(src, np.ndarray):
            src = self._pair(src)
        self.cl.enqueue_copy(self.queue, target, src, is_blocking=True)

    def _run(self, name, *args):
        count = self.nc if name == "coarse" else self.n
        wg = self.workgroups[name]
        gsize = ((count + wg - 1) // wg) * wg
        kernel = self.kernels[name]
        if len(args) < kernel.num_args:
            kernel(self.queue, (gsize,), (wg,), *args, np.int32(count))
        else:
            kernel(self.queue, (gsize,), (wg,), *args)

    def _dot5(self, a, b):
        self._run("flow_dot", a, b, self.dot_partials)
        self.copy(self.dot_host, self.dot_partials)
        return float(self.dot_host.sum(dtype=np.float64))

    def evaluate(self):
        """Evaluate the fluxes at the current state without advancing pseudo-time."""
        run = self._run
        if self.mixed:
            run("pack", self.q, self.qf)
        geom = (self.qf, self.ptr, self.nb, self.nm)
        run(
            "gradients",
            *geom,
            self.ds,
            self.skew,
            self.vol,
            self.wall,
            self.grad,
            self.free,
            self.eddy,
            *self.props,
            self.away,
        )
        if self.case.order >= 2 and not self.limiter_frozen:
            run(
                "limiters",
                self.qf,
                self.ptr,
                self.nb,
                self.ds,
                self.skew,
                self.vol,
                self.grad,
                self.lim,
                np.float32(self.case.venkat_k),
                np.float32(self.case.mach),
            )
        run(
            "residual",
            *geom,
            self.ds,
            self.skew,
            self.vol,
            self.wall,
            self.grad,
            self.lim,
            self.free,
            self.eddy,
            self.rhs,
            self.diag,
            self.diag_t,
            self.off,
            self.off_t,
            self.mon,
            *self.props,
            self.real(self.cfl_now),
            np.int32(self.case.order),
        )

    def step(self):
        def zero_f(v):
            self.cl.enqueue_fill_buffer(self.queue, v, np.float32(0), 0, v.size)

        run = self._run
        self.evaluate()
        zero_f(self.dx)
        if self.case.lusgs:
            smoother = "lusgs_line_smooth" if self.line_args else "lusgs_smooth"
            if self.line_args:
                run("line_factor", self.qf, self.ptr, self.nb, self.nm, self.off, self.diag,
                    self.line_args[0], self.line_args[2])

            def precond(rhs_buf, out_buf, sweeps=2):
                zero_f(out_buf)
                smat = (
                    self.qf, self.ptr, self.nb, self.nm,
                    self.off, self.off_t, self.diag, self.diag_t, rhs_buf,
                ) + self.line_args
                for _ in range(sweeps):
                    run(smoother, *smat, out_buf, self.tmp)
                    run(smoother, *smat, self.tmp, out_buf)

            if self.gmres_v:
                # Left-preconditioned GMRES(m) (HiSA workflow): M^-1 A dx = M^-1 rhs for 5 flow eqs,
                # while turbulence updates reuse the initial M^-1 rhs solve (zero extra turbulence sweeps).
                m_k = len(self.gmres_v)
                precond(self.rhs, self.gmres_turb, sweeps=2)
                beta = float(np.sqrt(max(self._dot5(self.gmres_turb, self.gmres_turb), 0.0)))
                if beta > 1e-30 and np.isfinite(beta):
                    run("flow_scale", self.gmres_turb, self.gmres_v[0], np.float32(1.0 / beta))
                    H = np.zeros((m_k + 1, m_k), dtype=np.float64)
                    e1 = np.zeros(m_k + 1, dtype=np.float64)
                    e1[0] = beta
                    used = 0
                    y = np.zeros(0, dtype=np.float64)
                    for k in range(m_k):
                        run(
                            "flow_matvec",
                            self.qf, self.ptr, self.nb, self.nm,
                            self.off, self.diag, self.gmres_v[k], self.gmres_rhs,
                        )
                        precond(self.gmres_rhs, self.dx, sweeps=2)
                        for j in range(k + 1):
                            hij = self._dot5(self.dx, self.gmres_v[j])
                            H[j, k] = hij
                            if hij != 0.0:
                                run("flow_axpy", self.dx, self.gmres_v[j], np.float32(-hij))
                        hk1 = float(np.sqrt(max(self._dot5(self.dx, self.dx), 0.0)))
                        H[k + 1, k] = hk1
                        used = k + 1
                        y, _, _, _ = np.linalg.lstsq(H[: used + 1, :used], e1[: used + 1], rcond=None)
                        lin_res = float(np.linalg.norm(H[: used + 1, :used] @ y - e1[: used + 1]))
                        if lin_res <= 0.1 * beta or hk1 <= 1e-12 * beta:
                            break
                        if k + 1 < m_k:
                            run("flow_scale", self.dx, self.gmres_v[k + 1], np.float32(1.0 / hk1))
                    zero_f(self.dx)
                    for j in range(used):
                        if np.isfinite(y[j]) and y[j] != 0.0:
                            run("flow_axpy", self.dx, self.gmres_v[j], np.float32(y[j]))
                    run("flow_copy_turb", self.dx, self.gmres_turb)
                else:
                    precond(self.rhs, self.dx, sweeps=3)
            else:
                precond(self.rhs, self.dx, sweeps=3)
        else:
            mat = (self.ptr, self.nb, self.off, self.diag, self.rhs)
            smat = (self.ptr, self.nb, self.off, self.off_t, self.diag, self.diag_t, self.rhs)
            smoother = "line_smooth" if self.line_args else "smooth"
            smat += self.line_args
            for _ in range(2):
                run(smoother, *smat, self.dx, self.tmp)
                run(smoother, *smat, self.tmp, self.dx)
            if self.case.multigrid:
                zero_f(self.cx)
                coarse = (*mat, self.dx, self.members, self.group)
                for _ in range(3):
                    run("coarse", *coarse, self.cx, self.cy, np.int32(self.n))
                    run("coarse", *coarse, self.cy, self.cx, np.int32(self.n))
                run("prolong", self.dx, self.group, self.cx)
            for _ in range(2):
                run(smoother, *smat, self.dx, self.tmp)
                run(smoother, *smat, self.tmp, self.dx)
        run(
            "advance",
            self.q,
            self.dx,
            self.free,
            self.props[-1],
            np.int32(self.case.order),
            self.flags,
        )

    def snapshot(self, into=None):
        """copy of the flow state on the graphics card"""
        import pyopencl as cl

        into = into or cl.Buffer(self.context, cl.mem_flags.READ_WRITE, self.q.size)
        cl.enqueue_copy(self.queue, into, self.q)
        return into

    def restore(self, state, limited=0):
        import pyopencl as cl

        cl.enqueue_copy(self.queue, self.q, state)
        self.copy(self.flags, np.array([0, limited], np.int32))

    def sample(self, it):
        flags = np.empty(2, np.int32)
        self.copy(flags, self.flags)
        self.copy(self.host, self.mon)
        if flags[0] or not np.isfinite(self.host).all():
            raise FloatingPointError(
                f"Nonphysical step by iteration {it}, recover from last checkpoint"
            )
        self.copy(self.res_host, self.rhs)
        if not np.isfinite(self.res_host).all():
            raise FloatingPointError("Nonfinite turbulence residual")
        rt = self.res_host[:, 5:7].astype(float)
        scale = np.maximum(np.max(np.abs(rt), axis=0), 1e-30)
        turbulence = scale * np.sqrt(
            np.mean((rt / scale) ** 2, axis=0)
        )
        m = self.host.sum(axis=0, dtype=float)
        scale = 0.5 * self.case.mach**2 * self.case.area / self.case.length**2
        return {
            "iteration": it,
            "cfl": float(self.cfl_now),
            "CA": m[0] / scale,
            "CN": m[2] / scale,
            "CA_viscous": m[3] / scale,
            "turbulence": turbulence.tolist(),
            "mass_imbalance": abs(m[4]) / max(m[5], 1e-30),
            "max_yplus": float(self.host[:, 6].max()),
            "residual": float(np.sqrt(m[7] / self.n)),
            "limited_updates": int(flags[1]),
        }


def assess(history):
    """10-iteration samples, two consecutive 200-iteration windows."""
    if len(history) < 40:
        return {"converged": False, "settled": False, "reason": "need 400 iterations"}
    a, b = history[-40:-20], history[-20:]
    means = {}
    drift = {}
    for key in ("CA", "CN"):
        prev = np.mean([x[key] for x in a])
        means[key] = np.mean([x[key] for x in b])
        drift[key] = 50 * abs(means[key] - prev) / max(abs(means[key]), 1e-12)
    ratio = max(x["residual"] for x in b) / max(history[0]["residual"], 1e-30)
    tr = np.max([x["turbulence"] for x in b], axis=0) / np.maximum(
        history[0]["turbulence"], 1e-30
    )
    gates = {
        "turbulence": bool(max(tr) < 1e-4),
        "force_drift": bool(max(drift.values()) < 0.2),
        "residual": bool(ratio < 1e-4),
        "mass": bool(max(x["mass_imbalance"] for x in b) < 1e-3),
        "positivity": history[-1]["limited_updates"] == history[-21]["limited_updates"],
    }
    # Forces stand still although a few cells (a sharp tip, a small wake) keep moving. The residual must have fallen
    # a hundredfold: a solver that does nothing also shows steady forces.
    calm = max(x["residual"] for x in b) < 1e-2 * max(x["residual"] for x in history)
    return {
        "converged": all(gates.values()),
        "settled": bool(calm and gates["force_drift"] and gates["mass"] and gates["positivity"]),
        "gates": gates,
        "means": means,
        "drift_pct_per_100": drift,
        "residual_ratio": ratio,
        "turbulence_ratios": tr.tolist(),
    }


def pressure_screen(mesh, case, q, monitor=None):
    """Post-update ideal-gas screen for this unpowered, adiabatic external flow.

    Ratios use the prescribed freestream total pressure. Flagged faces require
    investigation. This diagnostic neither modifies the state nor estimates force error.
    """
    rho = q[:, 0]
    if not np.isfinite(q).all() or np.any(rho <= 0):
        raise FloatingPointError("Nonfinite state or nonpositive density")
    velocity = q[:, 1:4] / rho[:, None]
    speed2 = np.einsum("ij,ij->i", velocity, velocity)
    gamma = float(case.gamma)
    gm1 = gamma - 1.0
    pressure = gm1 * (q[:, 4] - 0.5 * rho * speed2)
    if not np.all(np.isfinite(pressure) & (pressure > 0)):
        raise FloatingPointError("Nonpositive or nonfinite static pressure")
    inlet_t0 = 1.0 + 0.5 * gm1 * case.mach**2
    inlet_p0 = inlet_t0 ** (gamma / gm1) / gamma
    temperature = gamma * pressure / rho
    peak = int(pressure.argmax())
    out = {
        "min_density_over_free": float(rho.min()),
        "min_temperature_K": float(temperature.min() * case.temperature),
        "max_total_temperature_over_inlet": float(np.max(temperature + 0.5 * gm1 * speed2) / inlet_t0),
        "max_cell_pressure_over_inlet_total": float(pressure[peak] / inlet_p0),
        "peak_cell": peak,
        "peak_cell_xyz": mesh["x"][peak].tolist(),
        "cells_above_inlet_total": int(np.count_nonzero(pressure > inlet_p0)),
    }
    wall = np.flatnonzero(np.isin(mesh["nb"], [-2, -3]))
    if len(wall):
        cells = np.searchsorted(mesh["ptr"], wall, side="right") - 1
        normal = mesh["normal"][wall]
        un = np.einsum("ij,ij->i", normal[:, :3], velocity[cells])
        p = pressure[cells]
        # Match the exact 1D acoustic wall pressure flux used in residual().
        pw = np.maximum(0.01 * p, p + rho[cells] * un * np.sqrt(temperature[cells]))
        high = pw > inlet_p0
        worst = int(pw.argmax())
        owner = int(cells[worst])
        out.update(
            max_wall_pressure_over_inlet_total=float(pw[worst] / inlet_p0),
            wall_faces_above_inlet_total=int(high.sum()),
            high_pressure_wall_area_pct=float(100 * normal[high, 3].sum() / normal[:, 3].sum()),
            peak_wall_cell=owner,
            peak_wall_face_xyz=(mesh["x"][owner] + mesh["delta"][wall[worst], :3]).tolist(),
        )
        monitored = mesh["nb"][wall] == -3
        if monitor is not None and monitored.any():
            # The force monitor is integrated per cell, including shear. A cell
            # with both flagged and unflagged monitored faces is ambiguous.
            flagged = np.unique(cells[monitored & high])
            unflagged = np.unique(cells[monitored & ~high])
            mixed = np.intersect1d(flagged, unflagged, assume_unique=True)
            out["ambiguous_force_cells"] = len(mixed)
            for name, column in (("CA", 0), ("CN", 2)):
                forces = monitor[:, column]
                if not np.isfinite(forces).all():
                    raise FloatingPointError("Nonfinite wall force")
                net = forces.sum()
                share = None
                if len(mixed) == 0 and abs(net) > 1e-12 * np.abs(forces).sum():
                    share = float(100 * forces[flagged].sum() / net)
                out[f"high_pressure_signed_{name}_share_pct"] = share
    out["requires_review"] = bool(out["cells_above_inlet_total"] or out.get("wall_faces_above_inlet_total", 0))
    return out


def residual_screen(rhs, interface_cells):
    """Pre-update, integrated cell imbalances. Use the same sample as the force history."""
    out = {}
    for k, name in enumerate(("mass", "momentum_x", "momentum_y", "momentum_z", "energy", "turbulence_1", "turbulence_2")):
        x = rhs[:, k]
        peak = int(np.argmax(np.abs(x)))
        scale = abs(x[peak])
        if scale == 0:
            out[name] = {"rms": 0.0, "peak_cell": None, "interface_share_pct": None}
            continue
        squared = (x / scale) ** 2
        out[name] = {
            "rms": float(scale * np.sqrt(squared.mean())),
            "peak_cell": peak,
            "interface_share_pct": float(100 * squared[interface_cells].sum() / squared.sum()),
        }
    return out


def fingerprint(mesh, case):
    h = hashlib.sha256(
        ("v3" + SOURCE + json.dumps(asdict(case), sort_keys=True)).encode()
    )
    for key in sorted(mesh):
        h.update(key.encode())
        h.update(np.ascontiguousarray(mesh[key]).view(np.uint8))
    return h.hexdigest()


def _commit(src, dest):
    """Windows viewers can briefly hold the destination without delete sharing."""
    for attempt in range(8):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.025 * 2**attempt)


def solve(
    mesh,
    case,
    folder,
    *,
    steps=400,
    resume=False,
    checkpoint=200,
    scope="isolated",
    family="",
):
    """Run to an absolute iteration target. Checkpoint data are committed atomically."""
    if steps < 10 or steps % 10 or checkpoint < 10 or checkpoint % 10:
        raise ValueError("Use positive multiples of 10")
    if scope not in ("isolated", "installed", "benchmark"):
        raise ValueError("Unknown scope")
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    restart = path / "state.npz"
    sig = fingerprint(mesh, case) + ":" + family
    n = len(mesh["vol"])
    history = []
    start = 0
    saved_lim = None
    if resume:
        with np.load(restart, allow_pickle=False) as z:
            if str(z["sig"]) != sig or str(z["scope"]) != scope:
                raise ValueError("Restart inputs changed")
            q = z["state"].astype(float)
            history = json.loads(str(z["history"]))
            start = history[-1]["iteration"]
            if "lim" in z:
                saved_lim = z["lim"]
            if steps <= start:
                raise ValueError("Increase the absolute step target")
    else:
        if restart.exists():
            raise FileExistsError("Choose resume=True or a fresh output directory")
        q = np.tile(case.free(), (n, 1))
        q[:, 4] = (1.0 / (case.gamma - 1.0)) / case.gamma + 0.5 * case.mach**2
    if q.shape != (n, 8) or q.dtype != np.float64 or not np.isfinite(q).all():
        raise ValueError("Bad checkpoint")
    mesh_quality = ovmesh3d.quality(mesh)
    interface = np.unique(ovmesh3d.transition(mesh)[1])
    if resume:
        pressure_screen(mesh, case, q)
    gpu = GPU(mesh, case, q)
    if saved_lim is not None:
        gpu.copy(gpu.lim, np.ascontiguousarray(saved_lim, dtype=np.float32))
        gpu.limiter_frozen = True
    if history:
        gpu.copy(gpu.flags, np.array([0, history[-1]["limited_updates"]], np.int32))
        gpu.cfl_now = float(history[-1]["next_cfl"])
    prev_limited = history[-1]["limited_updates"] if history else 0
    prev_res = history[-1]["residual"] if history else None
    t = time.perf_counter()
    good, good_at, top, recoveries = gpu.snapshot(), start, max(case.cfl, case.cfl_max), []
    it = start
    while it < steps:
        it += 1
        if case.freeze_limiter and it > case.freeze_limiter and not gpu.limiter_frozen:
            gpu.evaluate()
            gpu.limiter_frozen = True
        gpu.step()
        if it % 10:
            continue
        try:
            row = gpu.sample(it)
        except FloatingPointError:
            # One bad cell (a sharp edge, a skewed layer) must not end the run: go back and take smaller steps from there.
            if len(recoveries) == 5:
                raise
            recoveries.append({"iteration": it, "back_to": good_at, "cfl": float(gpu.cfl_now)})
            history = [h for h in history if h["iteration"] <= good_at]
            prev_limited = history[-1]["limited_updates"] if history else 0
            prev_res = history[-1]["residual"] if history else None
            top = max(gpu.cfl_now / 2, 0.5)
            gpu.cfl_now = top / 2
            gpu.restore(good, prev_limited)
            it = good_at
            continue
        # Residual-monitored SER adaptive CFL (deterministic & stored in history for bit-exact restarts).
        if case.cfl_max > case.cfl:
            if row["limited_updates"] > prev_limited:
                gpu.cfl_now = max(0.5 * case.cfl, gpu.cfl_now * 0.5)
            elif prev_res is not None and row["residual"] > 2.0 * prev_res:  # a real rise; small waves are normal on the way
                gpu.cfl_now = max(case.cfl, gpu.cfl_now * 0.7)
            elif prev_res is not None:
                gpu.cfl_now = min(top, gpu.cfl_now * 1.2)
        prev_limited = row["limited_updates"]
        prev_res = row["residual"]
        row["next_cfl"] = float(gpu.cfl_now)
        history.append(row)
        if it % 50 == 0:
            good, good_at = gpu.snapshot(good), it
        if it % checkpoint and it != steps:
            continue
        gpu.copy(q, gpu.q)
        # History and res_host describe the last pre-update flux. Re-evaluate
        # monitored forces so the pressure and signed shares use the same q.
        gpu.evaluate()
        gpu.copy(gpu.host, gpu.mon)
        pressure = pressure_screen(mesh, case, q, gpu.host)
        assessment = assess(history)
        done = it == steps and assessment["settled"]
        with (path / "state.tmp").open("wb") as f:
            # Only a run that is still on its way has to go on bit for bit; a settled one is kept in a fifth of the space.
            payload = dict(
                state=q.astype(np.float32) if done else q,
                history=json.dumps(history, allow_nan=False),
                sig=sig,
                scope=scope,
            )
            if gpu.limiter_frozen and not done:
                lim_host = np.empty((n, 8), np.float32)
                gpu.copy(lim_host, gpu.lim)
                payload["lim"] = lim_host
            (np.savez_compressed if done else np.savez)(f, **payload)
        _commit(path / "state.tmp", restart)
        report = {
            "family": family,
            "scope": scope,
            "case": asdict(case),
            "signature": sig,
            "cells": n,
            "device": gpu.device.name,
            "state": "FP32 pairs" if gpu.split else "FP64",
            "smoother": (
                ("gmres_lusgs_prism_lines" if gpu.line_args else "gmres_lusgs_point")
                if gpu.gmres_v
                else (("lusgs_prism_lines" if gpu.line_args else "lusgs_point") if case.lusgs else ("prism_lines" if gpu.line_args else "jacobi"))
            ),
            "limiter_frozen": bool(gpu.limiter_frozen),
            "device_buffer_bytes": gpu.allocated,
            "seconds_this_segment": time.perf_counter() - t,
            "start_iteration": start,
            "recoveries": recoveries,
            "history": history,
            "assessment": assessment,
            "mesh_quality": mesh_quality,
            "post_update_pressure": pressure,
            "pre_update_residuals": residual_screen(gpu.res_host, interface),
            "wall_yplus_ok": bool(
                case.model != "euler"
                and np.any(mesh["nb"] == -3)
                and 0 < max(s["max_yplus"] for s in history[-20:]) <= 1.0
            ),
            "wall_resolved": None,
            "validated": False,
        }
        (path / "report.tmp").write_text(json.dumps(report, indent=2, allow_nan=False))
        _commit(path / "report.tmp", path / "report.json")
    return report


def verify(reports, reference=None, *, wall_reviews=None):
    """Review one operating condition across grids, never an experimental campaign.

    The raw comparison remains visible even if numerical checks fail. Only
    matching_at_this_condition also requires those checks to pass.
    """
    if __package__:
        from . import ovaero
    else:
        import ovaero
    rows = sorted(reports, key=lambda x: x["cells"], reverse=True)
    if not rows:
        raise ValueError("At least one report is required")
    first = rows[0]
    if any(any(r[k] != first[k] for k in ("family", "case", "scope")) for r in rows):
        raise ValueError("Do not mix families, scopes, flow conditions or models")
    reasons = []
    if not first["family"]:
        reasons.append("missing geometry family")
    if first["scope"] != "installed":
        reasons.append("isolated or benchmark setup")
    if not all(r["assessment"]["converged"] for r in rows):
        reasons.append("unsettled histories")
    if not all(r.get("wall_yplus_ok") is True for r in rows):
        reasons.append("first-cell wall spacing unverified")
    reviews = {}
    for row in rows:
        sig = row.get("signature")
        if not isinstance(sig, str) or not sig.strip():
            continue
        evidence = (wall_reviews or {}).get(sig)
        if isinstance(evidence, str) and evidence.strip():
            reviews[sig] = evidence.strip()
    if len(reviews) != len(rows):
        reasons.append("missing wall-profile and layer-transition review")
    if any(r.get("post_update_pressure", {}).get("requires_review") is not False for r in rows):
        reasons.append("local pressure unverified or above inlet total")
    counts = [r["cells"] for r in rows]
    study = {}
    if len(set(counts)) != 3 or len(rows) != 3:
        reasons.append("three distinct grids required")
    elif all(r["assessment"]["converged"] for r in rows):
        for key in ("CN", "CA"):
            values = [float(r["assessment"]["means"][key]) for r in rows]
            if abs(values[0]) < 1e-12:
                reasons.append(key + " near zero")
                continue
            entry = ovaero.gci(counts, values)
            study[key] = entry
            if entry.get("kind") != "converging" or entry["coarse"]:
                reasons.append(key + " refinement inconclusive")
                continue
            # A requested reconstruction order is not a measured convergence rate.
            # Keep the conservative first-order cap until order verification is available.
            max_order = 1.0
            gci = (
                1.25
                * entry["change"]
                / (entry["ratios"][0] ** min(max_order, entry["order"]) - 1)
            )
            entry["first_order_gci"] = gci
            if not np.isfinite(gci) or gci >= 0.015:
                reasons.append(key + " GCI")
    comparison = {}
    if reference is None:
        reasons.append("no experimental reference")
    else:
        if (
            first["scope"] != "installed"
            or not isinstance(reference.get("source"), str)
            or not reference["source"].strip()
            or any(
                reference.get(k) != v
                for k, v in (
                    ("family", first["family"]),
                    ("mach", first["case"]["mach"]),
                    ("alpha", first["case"]["alpha"]),
                    ("area", first["case"]["area"]),
                    ("reynolds", first["case"]["reynolds"]),
                )
            )
        ):
            raise ValueError(
                "Reference source, installed geometry, area, Reynolds, Mach or incidence mismatch"
            )
        for key in ("CN", "CA"):
            if key not in reference or "means" not in first["assessment"]:
                continue
            value, tolerance = reference[key]
            if not np.isfinite([value, tolerance]).all() or tolerance <= 0:
                raise ValueError("Invalid reference")
            diff = first["assessment"]["means"][key] - value
            comparison[key] = {
                "error": diff,
                "within_tolerance": bool(abs(diff) <= tolerance),
                "error_pct": 100 * diff / abs(value) if value else None,
                # A match proves no more than this: a coarse balance agrees with almost anything.
                "tolerance_pct": 100 * tolerance / abs(value) if value else None,
            }
        if not comparison:
            reasons.append("no comparable force")
    matches = [k for k, v in comparison.items() if v["within_tolerance"] and not reasons]
    if reference is not None:
        reasons.append("single operating condition cannot establish experimental validation")
    return {
        "result_scope": "single_condition",
        "validated": False,
        "blockers": reasons,
        "wall_reviews": reviews,
        "grids": counts,
        "refinement": study,
        "comparison": comparison,
        "source": reference.get("source") if reference else None,
        "matching_at_this_condition": matches,
        # Preserve the legacy key for readers that use it as a validation flag.
        "accepted_coefficients": [],
    }


def check():
    """Uniform Mach 2 flow through a two-prism box on the actual GPU, and a state that keeps tiny steps."""
    import tempfile

    import pyopencl as cl

    xy = [[0, 0], [1, 0], [1, 1], [0, 1]]
    t = np.array([[0, 1, 2], [0, 2, 3]])
    pts, w = ovmesh3d.prism_stack(xy, t, 0.5, 1.0, 2)
    faces = [
        t,
        t + 8,
        np.array(
            [
                [i + z, (i + 1) % 4 + z, (i + 1) % 4 + z + 4, i + z + 4]
                for i in range(4)
                for z in (0, 4)
            ]
        ),
    ]
    mesh = ovmesh3d.prepare(pts, [("wedge", w)], {"far": faces}, [], [])
    case = Case(2.0, 0.0, 1e5, 1.0, "euler", order=1)
    q = np.tile(case.free(), (len(mesh["vol"]), 1))
    q[:, 4] = 1 / 0.56 + 2
    gpu = GPU(mesh, case, q)
    gpu.copy(gpu.dx, np.full(q.shape, 1e-9, np.float32))
    for _ in range(1000):
        gpu._run("advance", gpu.q, gpu.dx, gpu.free, gpu.props[-1], np.int32(1), gpu.flags)
    after = np.empty_like(q)
    gpu.copy(after, gpu.q)
    if np.abs((after - q)[:, :5] - 1e-6).max() > 1e-9:  # a plain FP32 state would not move at all
        raise ValueError(f"{gpu.device.name} loses small steps of the flow state")
    for precision, limit in (("double", 1e-12), ("mixed", 1e-6)):
        if precision == "double" and not select_device(cl).double_fp_config:
            continue
        with tempfile.TemporaryDirectory() as folder:
            case = Case(2.0, 0.0, 1e5, 1.0, "euler", precision=precision)
            result = solve(mesh, case, folder, steps=10, scope="benchmark")
        if result["history"][0]["residual"] > limit:
            raise ValueError(f"Uniform-flow residual failed in {precision} precision")
    print("Uniform prism flow passed on", result["device"])


if __name__ == "__main__":
    check()
