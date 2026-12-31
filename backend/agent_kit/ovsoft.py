"""Cloth, straps, cables, foam, rubber and loose parts that touch and never pass through each other: ZOZO's Contact Solver.

    import ovsoft                                           # needs numpy, pillow, tqdm and cbor2; metres, kilograms, seconds, Z up
    scene = ovsoft.Scene()
    scene.cloth("Bag", points, triangles, thickness=4e-4, density=600, E=5e6, nu=0.3, bending=2e-5)
    scene.cloth("Shirt", points, triangles, thickness=3e-4, density=500, E=4e6, shear=40, bending=1e-5)     # woven, see below
    scene.solid("Foam", points, tets, density=40, E=1e5, nu=0.2)            # tetrahedra: rubber, foam, a soft gripper pad
    scene.rope("Cable", points, thickness=5e-3, density=1200, E=2e7)        # points in a row, further apart than 1.2 thicknesses
    scene.rigid("Crate", points, triangles, density=700)                    # a closed surface that keeps its shape
    scene.still("Table", points, triangles, friction=0.4)                   # stays where it is
    scene.wall((0, 0, 0), (0, 0, 1), friction=0.4)                          # a floor; the normal points to the side things are on
    grip = scene.hold("Bag", which)                         # the points with these numbers stay, or go where they are led:
    grip.move_by([0, 0, 0.3], 0.5, 1.5)                     # metres, from second, to second. Also grip.spin(center, axis, degrees/s, from, to)
    moves = scene.run(2.0, film="simulation_bag.glb")       # and grip.unpin(1.8). moves["Bag"] is (frames, points, 3), scene.times the moments
    moves = scene.run(8.0, rest=1.0)                        # when only the shape at rest counts, see below; scene.rested says whether it got there
    uv run --python 3.14 ovsoft.py                          # its own check against exact answers, under a minute

Woven cloth (cotton, canvas, ripstop) hardly stretches along its threads and shears easily between them; that is what makes it fold around things.
Give `shear` for it, the shear stiffness in N/m (cotton shirt 20 to 100, against 1000 and more along a thread, which is E x thickness). The threads run
along x and y of the flat cloth, or of `uv` (points, 2; metres). Without `shear` it is a film or a sheet of rubber, the same in all directions.
`rest`: from this second on, when everything has landed and no grip moves any more, the air gets 20 times thicker, so that slow swings die, and the
run ends as soon as nothing moves. It does not push on cloth at rest. Do not start it earlier: folds that form in thick air are other folds.
How a cloth folds hangs on chance: let it fall from two heights or on two meshes and report the spread, not one number to the millimetre.
Any other setting of the solver goes in by name: strain_limit=0.05 (cloth that hardly stretches), pressure, plasticity, deformation_damping...
It runs on an NVIDIA, AMD or Apple graphics card and on the processor; scenes under 300 points go to the processor, which is faster there.
Nothing may touch or overlap at the start: leave 1 mm and half of each thickness between parts. The least friction of a pair counts.
`bending` is the stiffness of the sheet in N m, by default that of a solid sheet; woven cloth is 10 to 1000 times softer, so measure or look it up.
What it does not do: report contact forces, tear, or work out friction exactly with fewer `rounds` than 8. A run that finds no way
without passing through stops with an error: slower grips, a shorter dt or thinner parts help. Halve the mesh and dt before you trust a number.
"""

import contextlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import types

import numpy as np

HERE = Path(os.environ.get("CONTACT_SOLVER") or Path.home() / ".openvertical/toolbox/contact")
BEND = 1.28e-5  # m^4/s^2: the solver's bend number times this is stiffness (N m) for each kg/m^2


def _solver():
    if str(HERE) not in sys.path:
        for name in ("pythreejs", "IPython", "IPython.display"):  # only for notebooks, and hundreds of megabytes with what they bring
            sys.modules.setdefault(name, types.ModuleType(name))
        sys.modules["IPython.display"].display = lambda *a, **k: None
        sys.modules["IPython"].get_ipython = lambda: None
        os.environ["TQDM_DISABLE"] = "1"
        os.environ["PATH"] = str(HERE / "bin") + os.pathsep + os.environ["PATH"]
        sys.path.insert(0, str(HERE))
    from frontend import App
    return App


def _ring(line, radius, sides=8):
    """Points around a rope, the same number for every shape it takes."""
    along = np.gradient(line, axis=0)
    along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
    side = np.empty_like(line)
    last = np.cross(along[0], np.eye(3)[np.argmin(abs(along[0]))])
    for i, a in enumerate(along):
        last = last - last @ a * a
        last = side[i] = last / max(np.linalg.norm(last), 1e-30)
    turn = np.arange(sides) * 2 * np.pi / sides
    return (line[:, None] + radius * (np.cos(turn)[:, None] * side[:, None] + np.sin(turn)[:, None] * np.cross(along, side)[:, None])).reshape(-1, 3)


class Scene:
    def __init__(self, gravity=(0, 0, -9.81), backend=None):
        """`backend`: cuda, rocm, metal or cpu; by itself it takes what is fastest here."""
        self.backend, self.gravity, self.parts, self.last = backend, [float(g) for g in gravity], {}, None
        self.folder = Path(tempfile.mkdtemp(prefix=".soft-", dir="."))  # what the solver writes, gone after the run
        app = _solver()
        app.get_data_dirpath = staticmethod(lambda: str(self.folder.resolve()))
        self.app = app.create("run", cache_dir=str(self.folder.resolve() / "cache"))
        self.scene = self.app.scene.create()

    def _add(self, kind, name, points, skin, cells, values, rigid=False):
        points, cells = np.array(points, float), [np.ascontiguousarray(c, np.uint32) for c in cells]
        if name in self.parts:
            raise ValueError(f"There is a part {name!r} already.")
        edge = np.concatenate([cells[0][:, [i, i - 1]] for i in range(cells[0].shape[1])])
        short = np.linalg.norm(points[edge[:, 0]] - points[edge[:, 1]], axis=1).min()
        if not short > 0:
            raise ValueError(f"{name!r} has a triangle with two corners in the same place. Merge double points (np.unique on rounded points, axis=0) and drop triangles that name one twice.")
        getattr(self.app.asset.add, kind)(name, points, *cells)
        part = self.scene.add(name)
        part = part.as_pdrd() if rigid else part
        for key, value in ({"contact-gap": min(1e-3, short / 5)} | {k.replace("_", "-"): v for k, v in values.items()}).items():
            part.param.set(key, value if isinstance(value, str) else float(value))
        self.parts[name] = {"part": part, "points": points, "edge": edge, "skin": skin}
        return part

    def cloth(self, name, points, triangles, thickness, density, E, nu=0.3, bending=None, friction=0.3, shear=None, uv=None, **more):
        weight = density * thickness  # kg/m^2
        bending = E * thickness**3 / 12 / (1 - nu**2) if bending is None else bending
        nu = min(max(nu, 0.01), 0.45)  # the solver cannot do 0 or 0.5
        if shear is not None:
            # Its woven sheet is as stiff as E t / 2(1 + nu) along each thread and E t nu / (1 + nu)(1 - 2 nu) in shear.
            uv = np.asarray(points, float)[:, np.ptp(points, axis=0) > 1e-9] if uv is None else np.asarray(uv, float)
            if uv.shape[1] != 2:
                raise ValueError(f"{name!r} is not flat in x, y or z, so give `uv`: where every point is on the flat cloth, in metres, with the threads along x and y.")
            more = {"model": "baraff-witkin", "shear-scale": shear * (1 - 2 * nu) / (2 * nu * E * thickness)} | more
            E = E * 2 * (1 + nu)
        part = self._add("tri", name, points, np.asarray(triangles), [triangles], {"model": "snhk", "density": weight, "young-mod": E / density, "poiss-rat": nu,
                  "bend": bending / weight / BEND, "contact-offset": thickness / 2, "friction": friction} | more)
        if shear is not None:
            part.set_uv([uv[t].astype(np.float32) for t in np.asarray(triangles)])

    def solid(self, name, points, tets, density, E, nu=0.3, friction=0.3, **more):
        import ovfield
        points, tets = np.asarray(points, float), np.array(tets)
        a, b, c, d = points[tets].transpose(1, 0, 2)
        turned = np.einsum("ij,ij->i", np.cross(b - a, c - a), d - a) < 0
        tets[turned] = tets[turned][:, [0, 2, 1, 3]]
        skin = ovfield.skin(tets)
        self._add("tet", name, points, skin, [skin, tets], {"model": "snhk", "density": density, "young-mod": E / density, "poiss-rat": nu, "friction": friction} | more)

    def rope(self, name, points, thickness, density, E, bending=None, friction=0.3, **more):
        """`bending` is E I in N m^2, by default that of a solid round rod; a stranded rope is far softer."""
        weight, i = density * np.pi * thickness**2 / 4, np.arange(len(points) - 1)
        bending = E * np.pi * thickness**4 / 64 if bending is None else bending
        self._add("rod", name, points, thickness / 2, [np.stack([i, i + 1], 1)], {"density": weight, "young-mod": E / density, "bend": bending / weight * 1e4, "contact-offset": thickness / 2, "friction": friction} | more)

    def rigid(self, name, points, triangles, density, friction=0.3, **more):
        self._add("tri", name, points, np.asarray(triangles), [triangles], {"density": density, "friction": friction} | more, rigid=True)

    def still(self, name, points, triangles, friction=0.3, **more):
        self._add("tri", name, points, np.asarray(triangles), [triangles], {"friction": friction} | more).pin()

    def wall(self, point=(0, 0, 0), normal=(0, 0, 1), friction=0.3):
        self.scene.add.invisible.wall([float(p) for p in point], [float(n) for n in normal]).param.set("friction", float(friction))

    def hold(self, name, which):
        return self.parts[name]["part"].pin(np.asarray(which, int).tolist())

    def _still(self, rest):
        """Whether nothing went further than a thousandth of the scene in the last quarter of a second."""
        lately = self.times >= self.times[-1] - 0.25
        if self.times[-1] < rest + 0.5:
            return False
        size = max(np.ptp(q[-1], axis=0).max() for q in self.moves.values())
        return all(np.linalg.norm(q[lately] - q[-1], axis=2).max() < 1e-3 * size for q in self.moves.values())

    def run(self, seconds, fps=24, dt=0.005, rounds=8, film=None, rest=None, **more):
        """The way of every point. `film` is a GLB for the app, which shows it while it is being worked out."""
        fps, count = float(fps), round(seconds * fps)
        app = type(self.app)
        app.set_backend(self.backend or ("cpu" if sum(len(p["points"]) for p in self.parts.values()) < 300 else None))
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            fixed = self.scene.build()
            session = self.app.session.create(fixed)
            for key, value in ({"frames": count, "fps": fps, "dt": dt, "min-newton-steps": rounds, "gravity": self.gravity} | {k.replace("_", "-"): v for k, v in more.items()}).items():
                session.param.set(key, value)
            if rest is not None:
                session.param.dyn("air-density").time(float(rest)).hold().time(rest + 0.2).change(20 * float(more.get("air_density", 1e-3)))
            session = session.build()
            place, frames, start = fixed._map_by_name, [], time.time()
            session.start(blocking=False, force=True)
            running, self.rested = True, False
            try:
                while running:
                    running = session.is_running()
                    latest = session.get.latest_frame()
                    while len(frames) <= (latest if running else count) and (got := session.get.vertex(len(frames))) is not None:
                        frames.append(got[0])
                    self.moves = {n: np.stack([f[place[n]] for f in frames]) if n in place else np.broadcast_to(p["points"], (max(1, len(frames)), *p["points"].shape)) for n, p in self.parts.items()} if frames else {}
                    self.times = np.arange(len(frames)) / fps
                    if film and running and len(frames) > 1:
                        self.save(film, live=True)
                    self.rested = rest is not None and len(frames) > 1 and self._still(rest)
                    if self.rested:
                        break
                    if running:
                        time.sleep(0.3)
            finally:
                if session.is_running():
                    self.app.session.clear(force=True)
            done, trouble = session.finished(), " ".join(session.get.log.stderr()[-6:])
        self.took, self.backend = time.time() - start, self._used()
        if not self.rested and (not done or len(frames) <= count):
            raise RuntimeError(f"The solver stopped after {max(0, len(frames) - 1) / fps:.3g} of {seconds} s. {trouble or said.getvalue()[-600:]}")
        shutil.rmtree(self.folder, ignore_errors=True)
        if film:
            self.save(film)
        return self.moves

    def _used(self):
        from frontend import get_backend
        return get_backend()

    def stretch(self, name):
        """How much longer the most stretched edge at every point is than at rest, in %, for every frame."""
        part, moves = self.parts[name], self.moves[name]
        a, b = part["edge"].T
        rest = np.linalg.norm(part["points"][a] - part["points"][b], axis=1)
        out = np.zeros(moves.shape[:2])
        for frame, q in zip(out, moves):
            more = 100 * (np.linalg.norm(q[a] - q[b], axis=1) / rest - 1)
            np.maximum.at(frame, a, more)
            np.maximum.at(frame, b, more)
        return out

    def save(self, path, live=False):
        """All parts in one picture that moves, coloured by how far they are stretched."""
        import ovfield
        ways, values, skins, count = [], [], [], 0
        pick = np.unique(np.linspace(0, len(self.times) - 1, min(len(self.times), ovfield.MOMENTS)).round().astype(int))
        for name, part in self.parts.items():
            way, value, skin = self.moves[name][pick], self.stretch(name)[pick], part["skin"]
            if np.isscalar(skin):  # a rope is drawn as thick as it is
                n = way.shape[1]
                way, value = np.stack([_ring(q, skin) for q in way]), np.repeat(value, 8, 1)
                a = (np.arange(n - 1)[:, None] * 8 + np.arange(8)).ravel()
                b = (np.arange(n - 1)[:, None] * 8 + (np.arange(8) + 1) % 8).ravel()
                skin = np.r_[np.c_[a, b, b + 8], np.c_[a, b + 8, a + 8]]
            ways.append(way)
            values.append(value)
            skins.append(skin + count)
            count += way.shape[1]
        ways = np.concatenate(ways, 1)
        ovfield.save(path, ways[0], np.concatenate(skins), np.concatenate(values, 1), "Stretch", "%", times=self.times[pick], moved=ways - ways[0], magnify=1, metres=True, live=live,
                     tool="ZOZO's Contact Solver", note=f"{count:,} points, nothing passes through")


def _bar(low, high, cells):
    axes = [np.linspace(a, b, n + 1) for a, b, n in zip(low, high, cells)]
    points = np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)
    at = np.arange(len(points)).reshape([n + 1 for n in cells])
    c = np.stack([at[x:cells[0] + x, y:cells[1] + y, z:cells[2] + z].ravel() for x in (0, 1) for y in (0, 1) for z in (0, 1)], 1)
    return points, np.concatenate([c[:, [0, u, v, 7]] for u, v in ((4, 6), (6, 2), (2, 3), (3, 1), (1, 5), (5, 4))])


def main():
    import ovfield
    low = np.radians(30)
    slope = Scene(gravity=(9.81 * np.sin(low), 0, -9.81 * np.cos(low)))
    points, tets = _bar((0, 0, 0.002), (0.1, 0.1, 0.042), (4, 4, 2))
    slope.rigid("Block", points, ovfield.skin(tets), 1000)
    slope.wall()
    way = slope.run(0.4, fps=100)["Block"][:, :, 0].mean(1)
    pull = 2 * np.polyfit(slope.times[12:], way[12:], 2)[0]

    hang = Scene()
    points, tets = _bar((0, 0, 0), (0.02, 0.02, 0.2), (2, 2, 20))
    hang.solid("Bar", points, tets, 1000, 1e5)
    hang.hold("Bar", np.flatnonzero(points[:, 2] > 0.2 - 1e-9))
    longer = -(hang.run(2, fps=5)["Bar"][-1] - points)[points[:, 2] < 1e-9, 2].mean()

    strip, wide, h = Scene(), 0.03, 0.0025
    x, y = np.meshgrid(np.linspace(0, 0.12, 49), np.linspace(0, wide, 13), indexing="ij")
    a = (np.arange(48)[:, None] * 13 + np.arange(12)).ravel()
    points = np.stack([x.ravel(), y.ravel(), 0 * x.ravel()], 1)
    strip.cloth("Strip", points, np.r_[np.c_[a, a + 13, a + 14], np.c_[a, a + 14, a + 1]], 2e-4, 1000, 5e7, bending=4.905e-3)
    strip.hold("Strip", np.flatnonzero(points[:, 0] < 0.02 + 1e-9))
    droop = -strip.run(1.5, fps=10, film="strip.glb")["Strip"][-1][points[:, 0] > 0.12 - 1e-9, 2].mean()

    # Woven: a strip along the threads that hangs from its end, and one cut at 45 degrees. E x thickness is 40 N/m, shear 5 N/m.
    long = {}
    for angle in (0, 45):
        woven, turn = Scene(gravity=(9.81, 0, 0)), np.radians(angle)
        x, y = np.meshgrid(np.linspace(0, 0.2, 21), np.linspace(0, 0.03, 4), indexing="ij")
        a = (np.arange(20)[:, None] * 4 + np.arange(3)).ravel()
        points = np.stack([x.ravel(), y.ravel(), 0 * x.ravel()], 1)
        uv = points[:, :2] @ [[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]]
        woven.cloth("Strip", points, np.r_[np.c_[a, a + 4, a + 5], np.c_[a, a + 5, a + 1]], 1e-3, 200, 4e4, bending=1e-6, shear=5, uv=uv)
        woven.hold("Strip", np.flatnonzero(points[:, 0] < 1e-9))
        way = woven.run(8, fps=20, rest=0.3)["Strip"]
        long[angle] = (way[-1] - points)[points[:, 0] > 0.2 - 1e-9, 0].mean() * 1e3
        print(f"woven strip at {angle} degrees: at rest {woven.rested} after {woven.times[-1]:.2f} s")
    load = 0.2 * 9.81 * 0.2**2 / 2 * 1e3

    good = True
    for what, got, exact, allowed in (("Block on a 30 degree slope, friction 0.3: acceleration, m/s2", pull, 9.81 * (np.sin(low) - 0.3 * np.cos(low)), 0.02),
                                      ("Soft bar that hangs: longer by, mm", longer * 1e3, 1000 * 9.81 * 0.2**2 / 2 / 1e5 * 1e3, 0.02),
                                      # A strip of such triangles bends as a plate with a Poisson's ratio of 0.33 to 0.4 would: up to a fifth softer than `bending`.
                                      ("Clamped strip: its end hangs down by, mm", droop * 1e3, 0.2 * 9.81 * 0.1**4 / 8 / 4.905e-3 / (1 - 0.35**2) * 1e3, 0.12),
                                      ("Woven strip that hangs along its threads: longer by, mm", long[0], load / 40, 0.03),
                                      ("The same strip cut at 45 degrees: longer by, mm", long[45], load * (2 / 40 + 1 / 5) / 4, 0.06)):
        ok = abs(got / exact - 1) < allowed
        good &= ok
        print(f"{'ok  ' if ok else 'FAIL'} {what}: {got:.4g}, exact {exact:.4g}, allowed {allowed:.0%}")
    raise SystemExit(not good)


if __name__ == "__main__":
    main()
