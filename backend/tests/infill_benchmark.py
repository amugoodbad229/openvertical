"""Printed brackets that were loaded until they broke, against what ovinfill computes for them.

Noor, Polymers (2026), doi 10.3390/polym18192321: 80 brackets of PLA with one wall (taken as 0.45 mm) and ten layouts of zigzag infill, denser near
the bolts and the corner. ovinfill reckons with gyroid. The bracket is read off their figure 1 (43,291 mm³ against their 43,288), the regions are close to theirs but not the same, and
the loads are the averages in the text. What has to hold: no computed wall reaches its strength later than the real bracket broke.

Run (about 45 s):
  uv run --no-project --python 3.14 --with pytetwild --with pyvista --with numpy --with scipy --with pyamg --with scikit-image --with manifold3d python backend/tests/infill_benchmark.py
"""
from pathlib import Path
import sys

import manifold3d as solid
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "agent_kit"))
import ovinfill  # noqa: E402

# Newton at which they broke, by layout: how many regions, and their infill in percent from the outside to the bolts.
BROKE = {"1R15": 280.4, "1R30": 456.8, "2R15-30": 428.9, "2R15-50": 405.6, "2R15-70": 309.5, "3R15-30-50": 440.6, "3R15-50-70": 457.0, "2R30-50": 516.2, "2R30-70": 436.7, "3R30-50-70": 509.0}


def bracket():
    """An arm along x and a leg along y, both 60 x 10 x 40 mm, a fillet of 10 mm between them and a hole of 10 mm in each."""
    turn = np.linspace(-np.pi / 2, -np.pi, 33)
    outline = [(0, 0), (60, 0), (60, 10), *zip(20 + 10 * np.cos(turn), 20 + 10 * np.sin(turn)), (10, 60), (0, 60)]
    hole = solid.Manifold.cylinder(30, 5, 5, 64, True)
    body = solid.Manifold.extrude(solid.CrossSection([np.array(outline)]), 40) - hole.rotate([90, 0, 0]).translate([40, 5, 20]) - hole.rotate([0, 90, 0]).translate([5, 40, 20])
    mesh = body.to_mesh()
    return np.asarray(mesh.vert_properties[:, :3], float)[mesh.tri_verts]


def main():
    tris = bracket()
    face, middle = ovinfill.faces(tris), tris.mean(1)
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    hole = lambda along, across: np.bincount(face[(np.hypot(middle[:, across] - 40, middle[:, 2] - 20) < 5.01) & (np.abs(normal[:, along]) < 0.1)]).argmax()
    body = ovinfill.Body(tris, face, 0.45, 20000)
    x, y, z = np.moveaxis(body.at, -1, 0)
    arm, leg, fillet = np.hypot(x - 40, z - 20), np.hypot(y - 40, z - 20), np.hypot(x - 20, y - 20)
    near = (arm < 10) & (x > 20) | (leg < 10) & (y > 20) | (fillet < 12.7) | (np.hypot(x + 27, y - 26) < 32)
    round_it = ~near & ((arm < 18.5) & (x > 20) | (leg < 18.5) & (y > 20) | (fillet < 18) | (np.hypot(x + 16, y - 26) < 27))
    plastic, infill = ovinfill.PLASTICS["PLA"], 1 - body.wall
    held, load = body.held([hole(0, 1)]), body.load([{"face": hole(1, 0), "at": [40, 5, 20], "spot": False, "way": [0, 1, 0], "newtons": 100.0}])
    print(f"{'layout':12}{'broke at':>10}{'walls give':>12}{'infill gives':>14}")
    shares = []
    for name, broke in BROKE.items():
        of = [int(v) / 100 for v in name[2:].split("-")]
        density = np.full(x.shape, of[0])
        density[near] = of[-1]
        density[round_it] = of[1] if len(of) == 3 else of[0]
        stress = body._pull(body.solve(density, load, held, plastic[0]), body.bary, plastic)
        ask = body.spread(stress * ovinfill.STIFF(density) / ovinfill.STRONG(density), infill)[body.spread(np.ones_like(stress), infill) > 0.5]
        gives = [100 * plastic[1] / most / broke for most in (body.spread(stress, body.wall).max(), ask.max())]
        shares.append(gives)
        print(f"{name:12}{broke:8.0f} N{gives[0]:12.0%}{gives[1]:14.0%}", flush=True)
    low, high = np.min(shares, 0), np.max(shares, 0)
    print(f"walls {low[0]:.0%} to {high[0]:.0%}, infill {low[1]:.0%} to {high[1]:.0%} of the load that broke the real one")
    assert high[0] < 1, "a real bracket broke before the computed walls gave"


if __name__ == "__main__":
    main()
