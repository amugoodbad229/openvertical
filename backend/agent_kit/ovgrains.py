"""Sand, powder, snow, dough, foam, jelly and water: String World's particle solver (MPM), checked and ready to use.

    import ovgrains                                        # needs numpy, warp-lang and h5py; everything is in metres, kilograms, seconds
    column = ovgrains.block((0, 0, 0), (0.5, 0.06, 0.5), 0.015)            # points, one every 15 mm
    heap = ovgrains.Grains(column, 0.015, "sand", size=2.4, cell=0.03, density=1600, E=2e5, nu=0.3, friction_angle=31)
    heap.plane((0, 0, 0), (0, 0, 1), friction=0.6)          # a floor; a normal points to the side the material is on
    heap.run(1.2)                                           # seconds. Again: goes on from there
    heap.points                                             # numpy, (n, 3)
    uv run --python 3.14 ovgrains.py                        # its own check against a published measurement, about a minute without a graphics card

It runs on an NVIDIA card when there is one and on the processor otherwise. `cell` should be twice the distance between the points. The
material lives in a cube with `size` metres to a side that starts at `low`; what gets near its walls is stopped there. An upright or level
wall acts at the nearest whole number of cells from `low`: choose a cell that divides the size of the tank. Names of
materials: jelly, metal (yield_stress), sand (friction_angle), foam, snow, plasticine, water (bulk_modulus instead of E and nu).
A softer E than the real one is normal for sand and snow: keep the material's settling small, and the answer hardly changes.
`friction_angle` is what a triaxial test gives. In a thin slice between two walls (`flat=True`) the same law is much stronger, so it is
converted to the angle that slides there as it does in reality. `slosh` below shows the settings for water.
"""

import contextlib
import io
import math
import os
from pathlib import Path
import sys
import types

STRING = Path(os.environ.get("OPENVERTICAL_TOOL") or Path.home() / ".openvertical/toolbox/string") / "String_World" / "solvers" / "MPM"


def _solver():
    if str(STRING) not in sys.path:
        # PyTorch is only how String's own demos hand over their points: gigabytes that this does not need.
        with contextlib.suppress(ImportError):
            import torch  # noqa: F401
        sys.modules.setdefault("torch", types.ModuleType("torch"))
        sys.path.insert(0, str(STRING))
    import warp
    warp.config.quiet = True
    from coupling import install_domain_guard, install_friction_plane
    from mpm_solver_warp import MPM_Simulator_WARP
    return warp, MPM_Simulator_WARP, install_friction_plane, install_domain_guard


def block(low, high, apart):
    """Points that fill a box, each in the middle of its own little cube."""
    import numpy as np
    axes = [a + (np.arange(max(1, round((b - a) / apart))) + 0.5) * apart for a, b in zip(low, high)]
    return np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)


class Grains:
    def __init__(self, points, apart, material, size, cell, density, low=None, speed=(0, 0, 0), gravity=9.81, flat=False, device=None, **settings):
        import numpy as np
        self.wp, solver, self._plane, guard = _solver()
        self.device = device or ("cuda:0" if self.wp.is_cuda_available() else "cpu")
        points = np.asarray(points, float)
        n = math.ceil(size / cell - 1e-6)
        # Three free cells around the material: the solver looks that far.
        self.low = np.asarray(low if low is not None else points.min(0) - apart / 2, float) - 3 * cell
        self.cell, self.time = cell, 0.0
        if flat and "friction_angle" in settings:
            s = 3**0.5 * math.sin(math.radians(settings["friction_angle"]))
            settings["friction_angle"] = math.degrees(math.asin(3 * s / (6 + s)))
        array = lambda values, kind: self.wp.array(np.asarray(values, "float32"), dtype=kind, device=self.device)
        with contextlib.redirect_stdout(io.StringIO()):
            self.solver = solver(len(points), n_grid=n, grid_lim=n * cell, device=self.device)
            state = self.solver.mpm_state
            self.solver.n_particles = len(points)
            state.particle_x, state.particle_v = array(points - self.low, self.wp.vec3), array(np.broadcast_to(speed, points.shape), self.wp.vec3)
            state.particle_vol, state.particle_Jp = array(np.full(len(points), apart**3), float), array(np.ones(len(points)), float)
            state.particle_F_trial = array(np.broadcast_to(np.eye(3), (len(points), 3, 3)), self.wp.mat33)
            self.solver.set_parameters_dict({"material": material, "density": density, "g": [0.0, 0.0, -gravity], **settings}, device=self.device)
            if "E" in settings:
                self.solver.finalize_mu_lam_bulk(device=self.device)
            guard(self.solver)
        E, nu = settings.get("E", 0), settings.get("nu", 0)
        stiff = settings.get("bulk_modulus") or E * (1 - nu) / (1 + nu) / (1 - 2 * nu)
        # Sound may cross a third of a cell in a step.
        self.step = 0.3 * self.cell / math.sqrt(stiff / density)

    def plane(self, point, normal, friction=0.0):
        """A wall that material slides on and lifts off. (The solver's own `add_surface_collider` holds on to everything, whatever it is told.)"""
        import numpy as np
        normal = np.asarray(normal, float) / np.linalg.norm(normal)
        point = np.asarray(point, float) - self.low
        # Only grid nodes feel a wall. One between two nodes would act a whole cell too far back, and a thin tank would lose a third of its depth.
        axis = np.abs(normal).argmax()
        if abs(normal[axis]) > 1 - 1e-9:
            point[axis] = round(point[axis] / self.cell) * self.cell
        # Nodes that lie exactly on the wall belong to it. Left to rounding, the processor and the graphics card disagree by 80%.
        self._plane(self.solver, point + 1e-3 * self.cell * normal, normal, friction)

    def run(self, seconds):
        steps = max(1, math.ceil(seconds / self.step))
        for i in range(steps):
            self.solver.p2g2p(i, seconds / steps, device=self.device)
        self.time += seconds
        import numpy as np
        if not np.isfinite(self.points).all():
            raise FloatingPointError("The material flew apart. Use a smaller `cell`, or a softer E.")

    @property
    def points(self):
        return self.solver.mpm_state.particle_x.numpy().astype(float) + self.low

    @property
    def speeds(self):
        return self.solver.mpm_state.particle_v.numpy().astype(float)


def reach(tall, wide=0.5, cell=0.05, **options):
    """How far a column of sand spreads along a wall once it is let go, in widths."""
    import numpy as np
    apart, deep = cell / 2, 2 * cell
    heap = Grains(block((0, 0, 0), (wide, deep, tall), apart), apart, "sand", size=2.4, cell=cell, density=1600, E=2e5, nu=0.3, friction_angle=31, flat=True, **options)
    heap.plane((0, 0, 0), (0, 0, 1), friction=0.6)
    for point, normal in (((0, 0, 0), (1, 0, 0)), ((0, 0, 0), (0, 1, 0)), ((0, deep, 0), (0, -1, 0))):
        heap.plane(point, normal)
    heap.run(4 * math.sqrt(tall / 9.81) + 0.3)
    # Where the heap ends: a few grains always roll on alone.
    return (np.quantile(heap.points[:, 0], 0.98) - wide) / wide


def slosh(wide=0.5, deep=0.25, cell=0.025, **options):
    """Seconds that water in a tilted tank takes to swing from one side to the other, and how deep it stands afterwards."""
    import numpy as np
    apart, thin = cell / 2, 2 * cell
    water = block((0, 0, 0), (wide, thin, 1.4 * deep), apart)
    water = water[water[:, 2] < deep + 0.2 * deep * np.cos(np.pi * water[:, 0] / wide)]
    tank = Grains(water, apart, "water", size=2 * wide, cell=cell, density=1000, low=(0, 0, 0),
                  bulk_modulus=160 * 1000 * 9.81 * deep, fluid_gamma=7.0, fluid_viscosity=1e-3, fluid_tension=0, flip=0.8, **options)
    for point, normal in (((0, 0, 0), (0, 0, 1)), ((0, 0, 0), (1, 0, 0)), ((wide, 0, 0), (-1, 0, 0)), ((0, 0, 0), (0, 1, 0)), ((0, thin, 0), (0, -1, 0))):
        tank.plane(point, normal)
    times, lean = [], []
    for _ in range(250):
        tank.run(0.02 * math.sqrt(wide / 9.81))
        times.append(tank.time), lean.append(tank.points[:, 0].mean() - wide / 2)
    lean, times = np.array(lean), np.array(times)
    at = np.where(np.diff(np.sign(lean)))[0]
    level = times[at] - lean[at] * (times[at + 1] - times[at]) / (lean[at + 1] - lean[at])
    return float(np.diff(level).mean()), 2 * float(tank.points[:, 2].mean())


def main():
    for tall in (0.5, 1.0):
        found, known = reach(tall), 1.2 * tall / 0.5  # Lube et al. 2005, doi:10.1103/PhysRevE.72.041301
        print(f"A column {tall} m tall and 0.5 m wide spreads {found:.2f} widths, measured {known:.2f}")
        assert abs(found / known - 1) < 0.2
    k = math.pi / 0.5
    (found, depth), known = slosh(), math.pi / math.sqrt(9.81 * k * math.tanh(k * 0.25))
    print(f"Water 0.25 m deep in a 0.5 m tank swings over in {found:.3f} s, by the wave formula {known:.3f} s, and stands {depth:.3f} m deep")
    assert abs(found / known - 1) < 0.08 and abs(depth / 0.25 - 1) < 0.06


if __name__ == "__main__":
    if "warp" not in sys.modules:
        try:
            import warp  # noqa: F401
        except ImportError:
            import subprocess
            sys.exit(subprocess.run(["uv", "run", "--no-project", "--with", "numpy", "--with", "warp-lang", "--with", "h5py", "python", __file__]).returncode)
    main()
