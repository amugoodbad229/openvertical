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
    cfl_max: float = 1.2
    order: int = 2
    venkat_k: float = 0.3
    multigrid: bool = True

    def __post_init__(self):
        if self.model not in MODELS or self.order not in (1, 2) or any(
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
            )
            <= 0
        ):
            raise ValueError("Flow scales and CFL must be positive")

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
            [1, self.mach * np.cos(a), 0, self.mach * np.sin(a), 1 / 1.4, k, w, 0],
            dtype=float,
        )


def load(path, **kwargs):
    return ovmesh3d.prepare(
        *ovmesh3d.read(path, patches=kwargs.pop("patches", None)), **kwargs
    )


class GPU:
    def __init__(self, mesh, case, q):
        import pyopencl as cl

        self.cl = cl
        devices = [
            d
            for p in cl.get_platforms()
            for d in p.get_devices(cl.device_type.GPU)
            if d.double_fp_config
        ]
        if not devices:
            raise RuntimeError("Requires an FP64 OpenCL GPU")
        self.device = max(devices, key=lambda d: d.global_mem_size)
        context = cl.Context([self.device])
        self.queue = cl.CommandQueue(context)
        program = cl.Program(context, SOURCE).build()
        self.kernels = {k.function_name: k for k in program.all_kernels()}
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
        self.nm = buf(nm)
        self.ds = buf(mesh["delta"] / case.length)
        skew = (
            mesh["skew"].astype(np.float32) / np.float32(case.length)
            if "skew" in mesh
            else np.zeros((len(mesh["nb"]), 4), np.float32)
        )
        self.skew = buf(skew)
        self.vol = buf(mesh["vol"] / case.length**3)
        self.wall = buf(mesh["dist"] / case.length)
        self.q = buf(q)
        self.free = buf(case.free())
        # FP32 gradients (8 float4 = 128 B/cell) + Venkatakrishnan limiters (float8 = 32 B/cell)
        self.grad = buf(n * 128)
        self.lim = buf(n * 32)
        self.eddy = buf(n * 32)
        # FP64 rhs & monitor; FP32 implicit multigrid smoother vectors & matrix coefficients
        self.rhs, self.mon = [buf(n * 64) for _ in range(2)]
        self.dx, self.tmp = [buf(n * 32) for _ in range(2)]
        self.cx, self.cy = [buf(self.nc * 32) for _ in range(2)]
        self.diag = buf(n * 4)
        self.off = buf(len(mesh["nb"]) * 4)
        self.flags = buf(np.zeros(2, np.int32))
        self.cfl_now = float(case.cfl)
        self.props = (
            np.float64(case.mach / case.reynolds),
            np.float64(110.4 / case.temperature),
            np.int32(MODELS.index(case.model)),
        )
        self.host = np.empty_like(q)
        self.res_host = np.empty_like(q)

    def copy(self, target, src):
        self.cl.enqueue_copy(self.queue, target, src, is_blocking=True)

    def _run(self, name, *args):
        self.kernels[name](
            self.queue, (self.nc if name == "coarse" else self.n,), None, *args
        )

    def evaluate(self):
        """Evaluate the fluxes at the current state without advancing pseudo-time."""
        run = self._run
        geom = (self.q, self.ptr, self.nb, self.nm)
        run(
            "gradients",
            *geom,
            self.ds,
            self.vol,
            self.wall,
            self.grad,
            self.free,
            self.eddy,
            *self.props,
        )
        if self.case.order >= 2:
            run(
                "limiters",
                self.q,
                self.ptr,
                self.nb,
                self.ds,
                self.skew,
                self.vol,
                self.grad,
                self.lim,
                np.float32(self.case.venkat_k),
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
            self.off,
            self.mon,
            *self.props,
            np.float64(self.cfl_now),
            np.int32(self.case.order),
        )

    def step(self):
        def zero_f(v):
            self.cl.enqueue_fill_buffer(self.queue, v, np.float32(0), 0, v.size)

        run = self._run
        self.evaluate()
        mat = (self.ptr, self.nb, self.off, self.diag, self.rhs)
        zero_f(self.dx)
        run("smooth", *mat, self.dx, self.tmp)
        run("smooth", *mat, self.tmp, self.dx)
        if self.case.multigrid:
            zero_f(self.cx)
            coarse = (*mat, self.dx, self.members, self.group)
            run("coarse", *coarse, self.cx, self.cy, np.int32(self.n))
            run("coarse", *coarse, self.cy, self.cx, np.int32(self.n))
            run("coarse", *coarse, self.cx, self.cy, np.int32(self.n))
            run("coarse", *coarse, self.cy, self.cx, np.int32(self.n))
            run("prolong", self.dx, self.group, self.cx)
        run("smooth", *mat, self.dx, self.tmp)
        run("smooth", *mat, self.tmp, self.dx)
        run(
            "advance",
            self.q,
            self.dx,
            self.eddy,
            self.vol,
            self.diag,
            self.rhs,
            self.props[-1],
            np.int32(self.case.order),
            self.flags,
        )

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
        scale = np.maximum(np.max(np.abs(self.res_host[:, 5:7]), axis=0), 1e-30)
        turbulence = scale * np.sqrt(
            np.mean((self.res_host[:, 5:7] / scale) ** 2, axis=0)
        )
        m = self.host.sum(axis=0)
        scale = 0.5 * self.case.mach**2 * self.case.area / self.case.length**2
        return {
            "iteration": it,
            "cfl": float(self.cfl_now),
            "CA": m[0] / scale,
            "CN": m[2] / scale,
            "CA_viscous": m[3] / scale,
            "turbulence": turbulence.tolist(),
            "mass_imbalance": abs(m[4]) / max(m[5], 1e-30),
            "max_yplus": self.host[:, 6].max(),
            "residual": np.sqrt(m[7] / self.n),
            "limited_updates": int(flags[1]),
        }


def assess(history):
    """10-iteration samples, two consecutive 200-iteration windows."""
    if len(history) < 40:
        return {"converged": False, "reason": "need 400 iterations"}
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
    return {
        "converged": all(gates.values()),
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
    pressure = 0.4 * (q[:, 4] - 0.5 * rho * speed2)
    if not np.all(np.isfinite(pressure) & (pressure > 0)):
        raise FloatingPointError("Nonpositive or nonfinite static pressure")
    inlet_t0 = 1.0 + 0.2 * case.mach**2
    inlet_p0 = inlet_t0**3.5 / 1.4
    temperature = 1.4 * pressure / rho
    peak = int(pressure.argmax())
    out = {
        "min_density_over_free": float(rho.min()),
        "min_temperature_K": float(temperature.min() * case.temperature),
        "max_total_temperature_over_inlet": float(np.max(temperature + 0.2 * speed2) / inlet_t0),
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
        # Match the normal-velocity penalty used by the wall flux in residual().
        pw = np.maximum(0.01 * p, p + rho[cells] * un * (np.abs(un) + np.sqrt(temperature[cells])))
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
    if resume:
        with np.load(restart, allow_pickle=False) as z:
            if str(z["sig"]) != sig or str(z["scope"]) != scope:
                raise ValueError("Restart inputs changed")
            q = z["state"]
            history = json.loads(str(z["history"]))
            start = history[-1]["iteration"]
            if steps <= start:
                raise ValueError("Increase the absolute step target")
    else:
        if restart.exists():
            raise FileExistsError("Choose resume=True or a fresh output directory")
        q = np.tile(case.free(), (n, 1))
        q[:, 4] = 2.5 / 1.4 + 0.5 * case.mach**2
    if q.shape != (n, 8) or q.dtype != np.float64 or not np.isfinite(q).all():
        raise ValueError("Bad checkpoint")
    mesh_quality = ovmesh3d.quality(mesh)
    interface = np.unique(ovmesh3d.transition(mesh)[1])
    if resume:
        pressure_screen(mesh, case, q)
    gpu = GPU(mesh, case, q)
    if history:
        gpu.copy(gpu.flags, np.array([0, history[-1]["limited_updates"]], np.int32))
        gpu.cfl_now = float(history[-1]["next_cfl"])
    prev_limited = history[-1]["limited_updates"] if history else 0
    prev_res = history[-1]["residual"] if history else None
    t = time.perf_counter()
    for it in range(start + 1, steps + 1):
        gpu.step()
        if it % 10:
            continue
        row = gpu.sample(it)
        # Residual-monitored SER adaptive CFL (deterministic & stored in history for bit-exact restarts).
        if case.cfl_max > case.cfl:
            if row["limited_updates"] > prev_limited:
                gpu.cfl_now = max(0.5 * case.cfl, gpu.cfl_now * 0.5)
            elif prev_res is not None and row["residual"] > 1.05 * prev_res:
                gpu.cfl_now = max(case.cfl, gpu.cfl_now * 0.75)
            elif prev_res is not None and row["residual"] <= prev_res:
                gpu.cfl_now = min(case.cfl_max, gpu.cfl_now * 1.15)
        prev_limited = row["limited_updates"]
        prev_res = row["residual"]
        row["next_cfl"] = float(gpu.cfl_now)
        history.append(row)
        if it % checkpoint and it != steps:
            continue
        gpu.copy(q, gpu.q)
        # History and res_host describe the last pre-update flux. Re-evaluate
        # monitored forces so the pressure and signed shares use the same q.
        gpu.evaluate()
        gpu.copy(gpu.host, gpu.mon)
        pressure = pressure_screen(mesh, case, q, gpu.host)
        with (path / "state.tmp").open("wb") as f:
            np.savez(
                f,
                state=q,
                history=json.dumps(history, allow_nan=False),
                sig=sig,
                scope=scope,
            )
        _commit(path / "state.tmp", restart)
        report = {
            "family": family,
            "scope": scope,
            "case": asdict(case),
            "signature": sig,
            "cells": n,
            "device": gpu.device.name,
            "device_buffer_bytes": gpu.allocated,
            "seconds_this_segment": time.perf_counter() - t,
            "start_iteration": start,
            "history": history,
            "assessment": assess(history),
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
    """Uniform Mach 2 flow through a two-prism box on the actual GPU."""
    import tempfile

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
    with tempfile.TemporaryDirectory() as folder:
        case = Case(2.0, 0.0, 1e5, 1.0, "euler")
        result = solve(mesh, case, folder, steps=10, scope="benchmark")
        if result["history"][0]["residual"] > 1e-12:
            raise ValueError("Uniform-flow residual failed")
        print("Uniform prism flow passed on", result["device"])


if __name__ == "__main__":
    check()
