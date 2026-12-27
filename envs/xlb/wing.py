"""Visualize the flow over a finite NACA 0018 wing with XLB.

From the repo root, run each case in a fresh process:
    uv run --project envs/xlb --frozen python envs/xlb/wing.py --coarse
    uv run --project envs/xlb --frozen python envs/xlb/wing.py
"""

import argparse
import json
import math
import sys
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np
import warp as wp

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "runs" / "run_xlb_wing"
# The fused Warp stepper can reuse a kernel built for different boundary conditions.
# Keep this case separate from other XLB examples on the same machine.
wp.config.kernel_cache_dir = str(OUT / "warp-naca0018-inlet-extrapolation")

import xlb
from xlb.cell_type import BC_SOLID
from xlb.grid import grid_factory
from xlb.helper import initialize_eq
from xlb.operator.boundary_condition import (
    ExtrapolationOutflowBC,
    FullwayBounceBackBC,
    HalfwayBounceBackBC,
    RegularizedBC,
)
from xlb.operator.macroscopic import Macroscopic
from xlb.operator.postprocess.q_criterion import QCriterion
from xlb.operator.stepper import IncompressibleNavierStokesStepper

CHORD = 0.1  # m
SPEED = 0.975  # m/s, kinematic viscosity 1.5e-5 m²/s
RE = SPEED * CHORD / 1.5e-5
U = 0.045  # lattice cells per step
ANGLE = math.radians(15)
FRAMES = 180


def thickness(t):
    """NACA 00xx half-thickness in chord units, with a closed trailing edge."""
    return 0.9 * (0.2969 * np.sqrt(t) - 0.126 * t - 0.3516 * t**2 + 0.2843 * t**3 - 0.1036 * t**4)


def geometry(n, chord):
    x, y, z = np.ogrid[0 : n[0], 0 : n[1], 0 : n[2]]
    x, z = x - 2 * chord / 3, z - 2 * chord / 3
    c, s = math.cos(ANGLE), math.sin(ANGLE)
    t = (x * c - z * s) / chord
    height = abs(x * s + z * c)
    span = abs(y - (n[1] - 1) / 2) - 0.375 * chord
    # Positive inside. Use the same zero crossing for the solid mask and its image.
    section = np.minimum(chord * thickness(np.clip(t, 0, 1)) - height, chord * np.minimum(t, 1 - t))
    return np.minimum(section, -span).astype(np.float32)


def prepare(n, chord):
    precision, backend = xlb.PrecisionPolicy.FP32FP32, xlb.ComputeBackend.WARP
    lattice = xlb.velocity_set.D3Q27(precision_policy=precision, compute_backend=backend)
    xlb.init(velocity_set=lattice, default_backend=backend, default_precision_policy=precision)
    if not wp.get_device().is_cuda:
        raise RuntimeError("This reference case needs a CUDA GPU.")
    grid = grid_factory(n, compute_backend=backend)
    shape = geometry(n, chord)
    foil = shape >= 0
    # XLB examples/cfd/windtunnel_3d.py uses no-slip tunnel walls, an inlet
    # with prescribed velocity and an extrapolating outlet.
    faces = grid.bounding_box_indices(remove_edges=True)
    wall = np.zeros(n, bool)
    wall[:, [0, -1], :] = wall[:, :, [0, -1]] = True
    bc = [
        FullwayBounceBackBC(indices=[a.tolist() for a in np.nonzero(wall)]),
        RegularizedBC("velocity", prescribed_value=(U, 0.0, 0.0), indices=faces["left"]),
        ExtrapolationOutflowBC(indices=faces["right"]),
        HalfwayBounceBackBC(indices=[a.tolist() for a in np.nonzero(foil)]),
    ]
    stepper = IncompressibleNavierStokesStepper(grid=grid, boundary_conditions=bc, collision_type="KBC")
    f, other, mask, missing = stepper.prepare_fields()
    tags = mask.numpy()
    # The index masker pads the solid with its neighbours. Restore the interior
    # tag so the stepper skips the solid, keeping the link masks on the fluid.
    tags[0, foil] = BC_SOLID
    mask = wp.array(tags, dtype=wp.uint8)
    velocity = np.zeros((3, *n), np.float32)
    velocity[0] = U * np.tanh(np.maximum(-shape, 0.0) / (0.07 * chord))
    velocity[:, wall] = 0
    f = initialize_eq(f, grid, lattice, precision, backend, u=wp.array(velocity))
    # The outlet reads the previous incoming populations from the opposite
    # slots. Seed those slots at equilibrium before the first streaming step.
    for i in np.flatnonzero(lattice._c[0] < 0):
        plane = (n[0] - 1, slice(1, n[1] - 1), slice(1, n[2] - 1))
        wp.copy(f[(int(lattice._opp_indices[i]), *plane)], f[(int(i), *plane)])
    return grid, stepper, f, other, mask, missing, shape


def measure(rho, u, fluid):
    """Check the whole fluid field, plus flow rates just inside the tunnel ends."""
    r = rho[fluid]
    v = u[:, fluid]
    if not (np.isfinite(v).all() and np.isfinite(r).all()) or r.min() <= 0:
        raise ValueError("Invalid fluid velocity or density")
    inlet = float(u[0, 0, 1:-1, 1:-1].mean())
    mach = float(np.sqrt(3 * np.max(np.sum(v * v, axis=0))))
    flux = (rho[[3, -4], 1:-1, 1:-1] * u[0, [3, -4], 1:-1, 1:-1]).sum((1, 2), dtype=float)
    if not np.isfinite([inlet, *flux]).all() or abs(inlet / U - 1) > 0.001 or mach >= 0.3 or min(flux) <= 0:
        raise ValueError(f"Invalid tunnel flow: inlet={inlet}, Mach={mach}, flux={flux}")
    return {
        "inlet_m_s": inlet * SPEED / U,
        "max_mach": mach,
        "rho_min": float(r.min()),
        "rho_max": float(r.max()),
        "flux_in": float(flux[0]),
        "flux_out": float(flux[1]),
    }


def check_q(u, q, mask):
    """Independently evaluate -tr(grad(u)^2)/2 at interior fluid points."""
    idx = np.array(np.nonzero((mask == 0) & (q > 0)))
    if idx.shape[1] < 4096:
        raise ValueError("Too few resolved vortical cells")
    p = idx[:, np.linspace(0, idx.shape[1] - 1, 4096, dtype=int)]

    def at(offset):
        return u[(slice(None), *(p + offset[:, None]))].astype(float)

    grad = np.stack([(at(d) - at(-d)) / 2 for d in np.eye(3, dtype=int)], axis=1)
    expected = -0.5 * np.einsum("ijn,jin->n", grad, grad)
    actual = q[tuple(p)]
    np.testing.assert_allclose(actual, expected, rtol=2e-4, atol=1e-10)
    return float(np.max(np.abs(actual - expected)))


def run(coarse=False):
    start = time.monotonic()
    chord, gap = (80, 24) if coarse else (120, 36)
    n = tuple(round(k * chord / 120) for k in (448, 160, 144))
    dest = OUT / str(chord)
    dest.mkdir(parents=True, exist_ok=True)
    grid, stepper, f, other, mask, missing, shape = prepare(n, chord)
    tag = mask.numpy()[0]
    fluid = (tag == 0) | (tag == stepper.boundary_conditions[3].id)
    mac, criterion = Macroscopic(), QCriterion()
    rho, u, curl, q = (grid.create_field(dim) for dim in (1, 3, 1, 1))
    omega = 1 / (3 * U * chord / RE + 0.5)
    dt = U * CHORD / (SPEED * chord)
    warmup = 3 * chord / U
    steps = round(warmup) + FRAMES * gap
    checks = []
    film = None
    for i in range(1, steps + 1):
        f, other = stepper(f, other, mask, missing, omega, i - 1)
        f, other = other, f
        shot = i > round(warmup) and (steps - i) % gap == 0
        inspect = i % 500 == 0 or i == steps or (shot and (steps - i) % (gap * 12) == 0)
        if inspect or shot:
            mac(f, rho, u)
        if inspect:
            row = measure(rho.numpy()[0], u.numpy(), fluid)
            checks.append(dict(step=i, **row))
            print(
                i,
                "of",
                steps,
                "Mach",
                round(row["max_mach"], 4),
                "elapsed",
                round(time.monotonic() - start, 1),
                flush=True,
            )
        if shot:
            criterion(u, mask, curl, q)
            if not coarse:
                if film is None:
                    sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
                    from wing_film import Film

                    film = Film(shape, chord, CHORD, ANGLE, thickness, U, SPEED, FRAMES)
                film.add(q[0], u, i * dt)
    error = check_q(u.numpy(), q.numpy()[0], tag)
    late = [r for r in checks if r["step"] > round(warmup)]
    imbalance = abs(sum(r["flux_out"] for r in late) / sum(r["flux_in"] for r in late) - 1)
    if imbalance > 0.02 or max(abs(r[k] - 1) for r in late for k in ("rho_min", "rho_max")) > 0.05:
        raise ValueError(f"Tunnel balance or density outside limits: {imbalance=}, {late[-1]}")
    if film:
        film.save(dest)
    report = {
        "xlb": version("xlb"),
        "warp": version("warp-lang"),
        "grid": n,
        "chord_cells": chord,
        "chord_m": CHORD,
        "speed_m_s": SPEED,
        "reynolds": RE,
        "angle_deg": math.degrees(ANGLE),
        "dt_s": dt,
        "steps": steps,
        "frames": FRAMES if film else 0,
        "sampled_flux_imbalance": imbalance,
        "q_max_abs_error_lattice": error,
        "samples": checks,
        "seconds": time.monotonic() - start,
    }
    (dest / "diagnostics.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print({k: v for k, v in report.items() if k != "samples"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coarse", action="store_true", help="Run the smaller grid without filming")
    run(parser.parse_args().coarse)
