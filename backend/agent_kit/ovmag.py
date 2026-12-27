"""Coils, magnets, iron and charged parts in 3D, with NGSolve. Lengths in metres, everything in SI.

    from netgen.occ import Box, Cylinder, Pnt, Z      # or OCCGeometry("part.step").shape.Scale(Pnt(0, 0, 0), 1e-3)
    import ovmag

    mesh = ovmag.around({"pole": (pole, 0.001), "yoke": (yoke, 0.0025), "coil": (coil, 0.003)})     # shape, size of its pieces
    J = ovmag.winding(mesh, "coil", 1000, width=0.018, height=0.0966, half=0.0195, corner=0.005)    # ampere-turns
    out = ovmag.solve(mesh, current=J, steel={"pole": (B, H), "yoke": (B, H)})                      # the curve of the datasheet
    out.force("pole"), out.at([[0, 0, 0.02]]), out.linkage / 1.0**2                                 # N, T, inductance in H at 1 A
    ovmag.save("simulation_magnet.glb", out, ["pole", "yoke"], note="1000 A-turns")

Steel is a list of B (T) and H (A/m) from its datasheet, or one number: its relative permeability while it is far from
saturated. Magnets: magnets={"disc": (0, 0, 1.2)}, the remanence in T; their recoil permeability goes into steel, 1.05 for
neodymium. Keep order=2: with order=1 thin steel came out 15 to 40 % low in a measured benchmark, and it looked just as good.
Solve again with pieces 1.5 times smaller, and give the change as the uncertainty.

Symmetry: around(..., keep="xy") models only x > 0 and y > 0. No flux crosses those planes; name a plane that the flux crosses
straight in upright="z". Forces and energies are then those of the part that is modelled.
Charged parts: static(mesh, {"plate": 1.0, "ground": 0.0}, eps={"board": 4.4}) gives energy, charge, capacitance and out.at() in V/m.
Not here: currents that change with time, eddy currents, radiation.
"""

import math
import os

import numpy as np
from netgen.occ import Box, Glue, OCCGeometry, Pnt
from ngsolve import (BilinearForm, BND, BSpline, CoefficientFunction as CF, GridFunction, H1, HCurl, IfPos, InnerProduct, Integrate, Mesh, Norm,
                     Preconditioner, SetNumThreads, SymbolicEnergy, curl, dx, grad, solvers, sqrt, x, y, z)

MU0, EPS0 = 4e-7 * math.pi, 8.8541878128e-12
SetNumThreads(max(2, (os.cpu_count() or 4) // 2))


def around(parts, margin=4.0, keep="", near=None, grading=0.35, curve=2):
    """A mesh of the parts and the air around them, out to `margin` times their size."""
    shapes = []
    for name, (shape, size) in parts.items():
        shape.mat(name)
        shape.maxh = size
        shapes.append(shape)
    box = [shape.bounding_box for shape in shapes]
    low = np.min([[p.x, p.y, p.z] for p, _ in box], 0)
    high = np.max([[p.x, p.y, p.z] for _, p in box], 0)
    span = float(max(high - low))
    middle = (low + high) / 2
    a, b = middle - margin * span / 2, middle + margin * span / 2
    for axis in keep:
        a["xyz".index(axis)] = 0.0
    air = Box(Pnt(*a), Pnt(*b))
    air.faces.name = "far"
    for shape in shapes:
        air = air - shape
    # The cut goes through the parts as well as the air: a face left out would let the field leak away.
    for axis in keep:
        i = "xyz".index(axis)
        for face in (f for shape in (*shapes, air) for f in shape.faces):
            p, q = face.bounding_box
            if max(abs(p[i]), abs(q[i])) < 1e-6 * span:
                face.name = "plane_" + axis
    air.mat("air")
    out = Mesh(OCCGeometry(Glue([*shapes, air])).GenerateMesh(maxh=near or margin * span / 8, grading=grading))
    return out.Curve(curve)


def winding(mesh, part, ampere_turns, width, height, half=0.0, corner=0.0, center=(0.0, 0.0)):
    """Current around the z axis in a coil of even width. A round one needs neither half nor corner; for one on a square former
    `half` is half the side of its hole and `corner` the radius of that hole's corners."""
    px, py, flat = x - center[0], y - center[1], half - corner
    cx = IfPos(px - flat, px - flat, IfPos(-px - flat, px + flat, 0.0))
    cy = IfPos(py - flat, py - flat, IfPos(-py - flat, py + flat, 0.0))
    away = sqrt(cx * cx + cy * cy) + 1e-30
    return mesh.MaterialCF({part: CF((-cy / away, cx / away, 0)) * (ampere_turns / (width * height))}, default=CF((0, 0, 0)))


def _curve(b, h):
    b, h = np.asarray(b, float), np.asarray(h, float)
    if b[0] > 0:
        b, h = np.append(0.0, b), np.append(0.0, h)
    if len(b) != len(h) or (np.diff(b) <= 0).any() or (np.diff(h) <= 0).any() or h[0] != 0:
        raise ValueError("B and H must both start at 0 and rise all the way.")
    # Past the last point the steel is full: only the field of empty space is added.
    b, h = np.append(b, b[-1] + 5.0), np.append(h, h[-1] + 5.0 / MU0)
    return BSpline(2, [0.0, *b.tolist()], h.tolist())


class Field:
    def __init__(self, mesh, B, H, energy, linkage, unknowns):
        self.mesh, self.B, self.H, self.energy, self.linkage, self.unknowns = mesh, B, H, energy, linkage, unknowns

    def at(self, points):
        """The field at these points."""
        return np.array([self.B(self.mesh(*map(float, p))) for p in np.atleast_2d(points)])

    def force(self, part):
        """What pulls on a part that air surrounds, from the stress of the field in the layer of air around it."""
        near = GridFunction(H1(self.mesh, order=1))
        near.Set(1.0, definedon=self.mesh.Materials(part))
        B, g = self.B, grad(near)
        pull = (B * InnerProduct(B, g) - 0.5 * InnerProduct(B, B) * g) / MU0
        return -np.array([Integrate(pull[i] * dx("air", bonus_intorder=2), self.mesh) for i in range(3)])


def solve(mesh, current=None, steel=None, magnets=None, outside=None, order=2, upright="", tol=1e-9, steps=40):
    """The still field of currents and magnets. `outside` is an even field in T that everything stands in."""
    steel, magnets = steel or {}, magnets or {}
    if unknown := (set(steel) | set(magnets)) - set(mesh.GetMaterials()):
        raise ValueError(f"No part called {', '.join(unknown)}. There are: {', '.join(sorted(set(mesh.GetMaterials())))}")
    held = "|".join(name for name in set(mesh.GetBoundaries()) if name == "far" or name.startswith("plane_") and name[-1] not in upright)
    V = HCurl(mesh, order=order, dirichlet=held, nograds=True)
    u = V.TrialFunction()
    b2 = curl(u) * curl(u)
    curves = {name: _curve(*row) for name, row in steel.items() if not np.isscalar(row)}
    ease = {name: 1.0 / (MU0 * row) for name, row in steel.items() if np.isscalar(row)}
    a = BilinearForm(V, symmetric=True, condense=True)
    for name in dict.fromkeys(mesh.GetMaterials()):
        here = mesh.Materials(name)
        if name in curves:
            a += SymbolicEnergy(curves[name].Integrate()(sqrt(b2 + 1e-16)), definedon=here, bonus_intorder=2)
        else:
            a += SymbolicEnergy(0.5 * ease.get(name, 1 / MU0) * b2, definedon=here)
        if name in magnets:
            a += SymbolicEnergy(-ease.get(name, 1 / MU0) * InnerProduct(CF(tuple(magnets[name])), curl(u)), definedon=here)
    a += SymbolicEnergy(0.5e-6 / MU0 * u * u)  # picks one of the many potentials of the same field
    if current is not None:
        a += SymbolicEnergy(-InnerProduct(current, u))
    before = Preconditioner(a, "bddc")
    A = GridFunction(V)
    if outside is not None:
        bx, by, bz = outside
        A.Set(0.5 * CF((by * z - bz * y, bz * x - bx * z, bx * y - by * x)), BND)
    rest, way, start = (A.vec.CreateVector() for _ in range(3))
    level, first = a.Energy(A.vec), None
    for step in range(steps):
        a.Apply(A.vec, rest)
        a.AssembleLinearization(A.vec)
        rest.data += a.harmonic_extension_trans * rest
        way.data = solvers.CGSolver(a.mat, before.mat, tol=1e-9, maxiter=2000) * rest
        way.data += a.harmonic_extension * way
        way.data += a.inner_solve * rest
        left = abs(InnerProduct(way, rest))
        first = first or left or 1.0
        start.data, share = A.vec, 1.0
        while True:
            A.vec.data = start - share * way
            now = a.Energy(A.vec)
            if now <= level + 1e-9 * abs(level) or share < 1e-3:
                break
            share /= 2
        level = now
        if left <= tol * max(abs(level), 1e-30) or not curves and step:
            break
    else:
        raise RuntimeError(f"The field did not settle in {steps} steps. Check the B-H curve, or use smaller pieces in the steel.")
    B = curl(A)
    size = sqrt(B * B + 1e-16)
    over = mesh.MaterialCF({name: 1.0 / MU0 for name in mesh.GetMaterials()} | ease | {name: c(size) / size for name, c in curves.items()})
    H = over * (B - mesh.MaterialCF({k: CF(tuple(v)) for k, v in magnets.items()}, default=CF((0, 0, 0)))) if magnets else over * B
    linkage = Integrate(InnerProduct(current, A), mesh) if current is not None else 0.0
    return Field(mesh, B, H, Integrate(0.5 * InnerProduct(B, H), mesh), linkage, V.ndof)


def static(mesh, volts, eps=None, order=3):
    """Parts held at a voltage. energy in J, charge in C on each part, at() in V/m; between two parts the capacitance is 2 energy / volt**2."""
    V = H1(mesh, order=order, dirichlet="far")
    u, v = V.TnT()
    phi, free = GridFunction(V), V.FreeDofs()
    phi.Set(mesh.MaterialCF(volts, default=0.0), definedon=mesh.Materials("|".join(volts)))
    fixed = V.GetDofs(mesh.Materials("|".join(volts)))
    free &= ~fixed
    # Set() spreads a little into the air: only what belongs to the parts stays.
    held = np.array([fixed[i] for i in range(V.ndof)])
    phi.vec.FV().NumPy()[~held] = 0.0
    share = mesh.MaterialCF(eps or {}, default=1.0) * EPS0
    a = BilinearForm(share * grad(u) * grad(v) * dx).Assemble()
    rest = phi.vec.CreateVector()
    rest.data = a.mat * phi.vec
    phi.vec.data -= solvers.CGSolver(a.mat, a.mat.CreateSmoother(free), tol=1e-10, maxiter=5000) * rest
    rest.data = a.mat * phi.vec
    out = Field(mesh, -grad(phi), None, 0.5 * InnerProduct(phi.vec, rest), 0.0, V.ndof)
    out.phi, out.charge = phi, {}
    for name in volts:
        one = GridFunction(V)
        one.Set(1.0, definedon=mesh.Materials(name))
        mine = V.GetDofs(mesh.Materials(name))
        out.charge[name] = float(rest.FV().NumPy() @ (one.vec.FV().NumPy() * [mine[i] for i in range(V.ndof)]))
    return out


def save(path, out, parts, name="Magnetic flux density", unit="T", note=""):
    """The strength of the field on the outside of these parts, for the viewer."""
    import ovfield

    mesh = out.mesh
    tets = [(el.nr, [v.nr for v in el.vertices]) for el in mesh.Materials("|".join(parts)).Elements()]
    corners = np.array([t for _, t in tets])
    each = np.array(Integrate(Norm(out.B), mesh, element_wise=True)) / np.array(Integrate(CF(1.0), mesh, element_wise=True))
    points = np.array([v.point for v in mesh.vertices])
    ovfield.save(path, points, ovfield.skin(corners), ovfield.at_points(corners, each[[n for n, _ in tets]], len(points)), name, unit, note=note, metres=True)


def check():
    """Two known answers in a few seconds: an iron ball in an even field, and a charged ball in a shell."""
    from netgen.occ import Sphere

    mu, a, b = 1000.0, 0.01, 0.02
    ball = around({"ball": (Sphere(Pnt(0, 0, 0), a), a / 3)}, margin=8, curve=3)
    inside = solve(ball, steel={"ball": mu}, outside=(0, 0, 0.01)).at([[0, 0, 0]])[0, 2] / 0.01
    core = Sphere(Pnt(0, 0, 0), a)
    shell = Sphere(Pnt(0, 0, 0), 1.2 * b) - Sphere(Pnt(0, 0, 0), b)
    pair = around({"core": (core, a / 2), "shell": (shell, b / 3)}, curve=3)
    return [("iron ball, field inside over field outside", inside, 3 * mu / (mu + 2), 0.02),
            ("ball in a shell, F", 2 * static(pair, {"core": 1.0, "shell": 0.0}).energy, 4 * math.pi * EPS0 / (1 / a - 1 / b), 0.005)]


if __name__ == "__main__":
    for what, got, known, allowed in check():
        assert abs(got / known - 1) < allowed, f"{what}: {got:.6g}, known {known:.6g}"
        print(f"{what}: {got:.6g}, known {known:.6g}")
