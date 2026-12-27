"""Shapes from fields: lattices, shells, blends, texture, and thickness that follows a simulation result.

A shape is a function of x, y, z (NumPy arrays) that is negative inside. Everything combines freely:

    skin = shell(sphere(20), 2)                                          a 2 mm wall
    core = sheet(gyroid(8), ramp(z, 0, 40, 0.6, 2.0))                    walls that grow from 0.6 to 2 mm with height
    part = join(skin, both(core, sphere(19)))                            keep the lattice inside
    part = cut(part, cylinder(4, 60), blend=1)                           with a rounded edge of about 1 mm
    vertices, faces = mesh(part, (-21, -21, -21), (21, 21, 21), 0.4)     closed triangles; 3 or more steps per wall
    save(vertices, faces, "part.stl")                                    .stl, .glb, .3mf or .obj

`from_mesh(file)` turns a part made elsewhere into such a function, so a lattice can fill a CAD part, and `sampled`
does the same with values on scattered points, such as stress from a finite element mesh.
`stiffness(filled)` gives the elastic constants of one repeating cell, to model a lattice as a plain solid.
Needs numpy, scipy, scikit-image and trimesh; stiffness() and topology() also pyamg.
"""

import numpy as np

x, y, z = (lambda *p: p[0]), (lambda *p: p[1]), (lambda *p: p[2])


def _at(value, p):
    return value(*p) if callable(value) else value


def sphere(radius, at=(0, 0, 0)):
    return lambda *p: np.sqrt(sum((q - c)**2 for q, c in zip(p, at))) - _at(radius, p)


def box(size, at=(0, 0, 0), rounded=0):
    def shape(*p):
        d = [abs(q - c) - s / 2 + rounded for q, c, s in zip(p, at, size)]
        return np.sqrt(sum(np.maximum(v, 0)**2 for v in d)) + np.minimum(np.maximum(np.maximum(d[0], d[1]), d[2]), 0) - rounded
    return shape


def cylinder(radius, height, at=(0, 0, 0), axis=2):
    def shape(*p):
        a, b = [p[i] - at[i] for i in range(3) if i != axis]
        side, end = np.sqrt(a * a + b * b) - _at(radius, p), abs(p[axis] - at[axis]) - height / 2
        return np.minimum(np.maximum(side, end), 0) + np.sqrt(np.maximum(side, 0)**2 + np.maximum(end, 0)**2)
    return shape


def _wave(function, slope):
    # Divided by its mean slope at the surface, so that the value is close to a distance there.
    def surface(cell):
        def shape(*p):
            size = _at(cell, p)
            each = size if isinstance(size, (tuple, list)) else (size,) * 3
            w = [2 * np.pi / s for s in each]
            return function(*(k * q for k, q in zip(w, p))) / (slope * 2 * np.pi / max(each))
        return shape
    return surface


gyroid = _wave(lambda a, b, c: np.sin(a) * np.cos(b) + np.sin(b) * np.cos(c) + np.sin(c) * np.cos(a), 1.5291)
schwarz = _wave(lambda a, b, c: np.cos(a) + np.cos(b) + np.cos(c), 1.3122)
diamond = _wave(lambda a, b, c: np.cos(a) * np.cos(b) * np.cos(c) - np.sin(a) * np.sin(b) * np.sin(c), 1.0554)


def struts(cell, radius, kind="bcc"):
    """Beam lattice. Kinds: cubic, bcc, octet."""
    ends = {"cubic": [((0, 0, 0), e) for e in np.eye(3)],
            "bcc": [((.5, .5, .5), corner) for corner in np.ndindex(2, 2, 2)],
            "octet": [(a, b) for i, a in enumerate(_FCC) for b in _FCC[i + 1:] if abs(np.linalg.norm(np.subtract(a, b)) - .5**.5) < 1e-9]}[kind]

    def shape(*p):
        q = np.stack(np.broadcast_arrays(*[np.mod(v / cell, 1) for v in p]))
        least = np.inf
        for a, b in ends:
            a, b = np.array(a, float), np.array(b, float)
            for move in ([(0, 0, 0)] if kind != "cubic" else [(i, j, k) for i, j, k in np.ndindex(2, 2, 2) if not np.dot((i, j, k), b - a)]):
                d = q - (a + move).reshape(3, *[1] * (q.ndim - 1))
                along = np.clip(np.tensordot(b - a, d, 1) / ((b - a) @ (b - a)), 0, 1)
                least = np.minimum(least, np.sqrt(((d - along * (b - a).reshape(3, *[1] * (q.ndim - 1)))**2).sum(0)))
        return least * cell - _at(radius, p)
    return shape


_FCC = [c for c in np.ndindex(2, 2, 2)] + [(.5, .5, 0), (.5, .5, 1), (.5, 0, .5), (.5, 1, .5), (0, .5, .5), (1, .5, .5)]


def sheet(shape, thickness):
    """A wall of this thickness along the surface of a shape."""
    return lambda *p: abs(shape(*p)) - _at(thickness, p) / 2


def shell(shape, thickness):
    """The outer skin of a shape, measured inwards."""
    return lambda *p: abs(shape(*p) + _at(thickness, p) / 2) - _at(thickness, p) / 2


def offset(shape, distance):
    """Grown by a distance, or by a field of them for texture; negative shrinks."""
    return lambda *p: shape(*p) - _at(distance, p)


def _least(a, b, blend):
    if not blend:
        return np.minimum(a, b)
    h = np.maximum(blend - abs(a - b), 0) / blend
    return np.minimum(a, b) - h * h * blend / 4


def join(*shapes, blend=0):
    def shape(*p):
        value = shapes[0](*p)
        for other in shapes[1:]:
            value = _least(value, other(*p), blend)
        return value
    return shape


def both(a, b, blend=0):
    return lambda *p: -_least(-a(*p), -b(*p), blend)


def cut(a, b, blend=0):
    return lambda *p: -_least(-a(*p), b(*p), blend)


def ramp(field, low, high, start, end, smooth=False):
    """`start` where the field is below `low`, `end` where it is above `high`, and even in between."""
    def value(*p):
        t = np.clip((field(*p) - low) / (high - low), 0, 1)
        return start + (end - start) * (t * t * (3 - 2 * t) if smooth else t)
    return value


def sampled(points, values):
    """A field from values at scattered points (N x 3), such as stress at the nodes of a finite element mesh."""
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

    inside, near = LinearNDInterpolator(points, values), NearestNDInterpolator(points, values)

    def field(*p):
        p = np.broadcast_arrays(*p)
        found = inside(*p)
        lost = np.isnan(found)
        if lost.any():
            found[lost] = near(*(q[lost] for q in p))
        return found
    return field


def from_mesh(file, step):
    """The distance to a closed triangle mesh, worked out once on a grid of this step."""
    import trimesh
    from scipy.interpolate import RegularGridInterpolator
    from scipy.spatial import cKDTree

    part = trimesh.load(file, force="mesh")
    if not part.is_watertight:
        raise ValueError(f"{file} is not closed.")
    low, high = part.bounds[0] - 4 * step, part.bounds[1] + 4 * step
    axes = [np.arange(a, b + step, step) for a, b in zip(low, high)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), -1)
    dots, _ = trimesh.sample.sample_surface(part, int(min(4e6, 40 * part.area / step**2)), seed=0)
    distance = cKDTree(dots).query(grid, workers=-1)[0]
    distance[_inside(part, axes)] *= -1
    look = RegularGridInterpolator(axes, distance, bounds_error=False, fill_value=float(distance.max()))
    return lambda *p: look(np.stack(np.broadcast_arrays(*p), -1))


def _inside(part, axes):
    """Which grid points lie in the part: count the faces passed on the way up from below."""
    corners = part.vertices[part.faces]
    xs, ys, zs = axes
    # Nudged off the grid so that no line runs exactly through an edge.
    shift = np.array([1.234e-5, 2.345e-5]) * (xs[1] - xs[0])
    count = np.zeros((len(xs), len(ys), len(zs) + 1), np.int32)
    for a, b, c in corners:
        i0, i1 = np.searchsorted(xs + shift[0], [min(a[0], b[0], c[0]), max(a[0], b[0], c[0])])
        j0, j1 = np.searchsorted(ys + shift[1], [min(a[1], b[1], c[1]), max(a[1], b[1], c[1])])
        if i0 == i1 or j0 == j1:
            continue
        px, py = np.meshgrid(xs[i0:i1] + shift[0], ys[j0:j1] + shift[1], indexing="ij")
        area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if not area:
            continue
        u = ((b[0] - px) * (c[1] - py) - (c[0] - px) * (b[1] - py)) / area
        v = ((c[0] - px) * (a[1] - py) - (a[0] - px) * (c[1] - py)) / area
        hit = (u >= 0) & (v >= 0) & (u + v <= 1)
        height = u * a[2] + v * b[2] + (1 - u - v) * c[2]
        i, j = np.nonzero(hit)
        np.add.at(count, (i + i0, j + j0, np.searchsorted(zs, height[hit])), 1)
    return np.cumsum(count, 2)[:, :, :-1] % 2 == 1


def mesh(shape, low, high, step):
    """Closed triangles of everything between two corners, as (vertices, faces)."""
    from skimage.measure import marching_cubes

    low, high = np.array(low, float), np.array(high, float)
    axes = [np.arange(a - step, b + 1.5 * step, step) for a, b in zip(low, high)]
    grid = np.meshgrid(*axes, indexing="ij", sparse=True)
    size = [len(a) for a in axes]
    value = np.broadcast_to(shape(*grid), size).astype(np.float32).copy()
    for axis in range(3):  # solid that runs past the corners is cut off flat there
        flat = np.maximum(low[axis] - axes[axis], axes[axis] - high[axis]).reshape([-1 if i == axis else 1 for i in range(3)])
        np.maximum(value, flat, out=value)
    value[abs(value) < 1e-4 * step] = 1e-4 * step  # a surface exactly through a grid point leaves flat triangles
    vertices, faces, _, _ = marching_cubes(value, 0.0, spacing=[step] * 3)
    return vertices + [a[0] for a in axes], faces


def save(vertices, faces, file):
    import trimesh

    part = trimesh.Trimesh(vertices, faces)
    if not part.is_watertight:
        raise ValueError("The surface is not closed. Use a smaller step, or thicker walls.")
    part.export(file)
    return part


def voxels(shape, low, high, count):
    """Which of count^3 (or a tuple of counts) little blocks between two corners are filled."""
    count = (count,) * 3 if np.isscalar(count) else count
    axes = [a + (np.arange(n) + 0.5) * (b - a) / n for a, b, n in zip(low, high, count)]
    return np.broadcast_to(shape(*np.meshgrid(*axes, indexing="ij", sparse=True)), count) < 0


def _brick(poisson):
    """Stiffness of a unit cube with eight corners and Young's modulus 1, and its load for each unit strain."""
    lam, mu = poisson / (1 + poisson) / (1 - 2 * poisson), 0.5 / (1 + poisson)
    c = np.diag([2 * mu] * 3 + [mu] * 3)
    c[:3, :3] += lam
    s = 2 * _CORNERS - 1
    ke, fe = np.zeros((24, 24)), np.zeros((24, 6))
    for p in s / np.sqrt(3):
        d = np.array([s[:, i] * np.prod([1 + s[:, j] * p[j] for j in range(3) if j != i], 0) / 4 for i in range(3)])
        b = np.zeros((6, 24))
        for i in range(3):
            b[i, i::3] = d[i]
        for row, (i, j) in enumerate(((1, 2), (0, 2), (0, 1)), 3):
            b[row, i::3], b[row, j::3] = d[j], d[i]
        ke += b.T @ c @ b / 8
        fe += b.T @ c / 8
    return ke, fe, c


_CORNERS = np.array([(a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)])


def _assemble(shape, wrap):
    cells = np.stack(np.meshgrid(*map(np.arange, shape), indexing="ij"), -1).reshape(-1, 3)
    size = np.array(shape) + (0 if wrap else 1)
    node = lambda at: np.ravel_multi_index(tuple((at % size if wrap else at).T), size)
    return np.stack([3 * node(cells + corner) + axis for corner in _CORNERS for axis in range(3)], 1), 3 * int(np.prod(size))


def _matrix(dofs, total, each, ke):
    from scipy.sparse import coo_matrix

    rows, cols = np.repeat(dofs, 24, 1).ravel(), np.tile(dofs, (1, 24)).ravel()
    return coo_matrix(((each[:, None, None] * ke).ravel(), (rows, cols)), (total, total)).tocsr()


def stiffness(young, poisson=0.3):
    """The 6 x 6 elastic matrix (xx, yy, zz, yz, xz, xy) of one repeating cell of cubes.

    `young` is a 3D array: True/False for solid and empty, or the modulus of every cube. Divide by the modulus of the
    material to compare: a lattice always comes out below its filled share times the solid.
    """
    import pyamg

    each = np.where(young, 1.0, 1e-6) if young.dtype == bool else np.asarray(young, float)
    ke, fe, _ = _brick(poisson)
    dofs, total = _assemble(each.shape, True)
    each = each.ravel()
    k = _matrix(dofs, total, each, ke)
    load = np.zeros((total, 6))
    for col in range(6):
        np.add.at(load[:, col], dofs, each[:, None] * fe[:, col])
    held = np.arange(3, total)  # one corner stays put
    a, u = k[held][:, held], np.zeros((total, 6))
    solver = pyamg.smoothed_aggregation_solver(a, B=np.eye(3)[np.arange(total) % 3][held], max_coarse=300)
    for col in range(6):
        u[held, col] = solver.solve(load[held, col], tol=1e-8, maxiter=500, accel="cg")
    unit = np.linalg.pinv(ke) @ fe
    apart = unit[None] - u[dofs]
    return np.einsum("e,eia,ij,ejb->ab", each, apart, ke, apart) / len(each)


def topology(shape, hold, push, fill, reach=1.5, poisson=0.3, steps=60, keep=None):
    """The stiffest layout of `fill` of the material in a block of cubes. Returns (density, work done by the loads).

    hold: list of (corner index array N x 3, axes) kept still; push: list of load cases, each a list of (corner
    indices, force vector) with the force shared evenly. Several cases count equally. keep: cubes that stay solid.
    Smooth the result with `sampled` or `mesh` and always analyse the finished part again.
    """
    import pyamg
    from scipy.ndimage import convolve

    ke, _, _ = _brick(poisson)
    dofs, total = _assemble(shape, False)
    corner = lambda at: np.ravel_multi_index(tuple(np.asarray(at).T), np.array(shape) + 1)
    fixed = np.unique(np.concatenate([(3 * corner(at)[:, None] + np.array(axes)).ravel() for at, axes in hold]))
    free = np.setdiff1d(np.arange(total), fixed)
    loads = np.zeros((total, len(push)))
    for case, forces in enumerate(push):
        for at, force in forces:
            for axis in range(3):
                np.add.at(loads[:, case], 3 * corner(at) + axis, force[axis] / len(at))
    span = int(np.ceil(reach)) - 1
    cone = np.maximum(0, reach - np.sqrt(sum(g**2 for g in np.mgrid[(slice(-span, span + 1),) * 3])))
    weight = convolve(np.ones(shape), cone, mode="constant")
    spots = np.stack(np.unravel_index(np.arange(total // 3), np.array(shape) + 1), 1).astype(float)
    spots -= spots.mean(0)
    rigid = np.zeros((total, 6))
    for axis in range(3):
        rigid[axis::3, axis] = 1
    for col, (i, j) in enumerate(((0, 1), (0, 2), (1, 2)), 3):
        rigid[j::3, col], rigid[i::3, col] = spots[:, i], -spots[:, j]
    density, u = np.full(shape, float(fill)), np.zeros((total, len(push)))
    for _ in range(steps):
        each = 1e-6 + density.ravel()**3
        a = _matrix(dofs, total, each, ke)[free][:, free]
        solver = pyamg.smoothed_aggregation_solver(a, B=rigid[free], max_coarse=300)
        for case in range(len(push)):
            u[free, case] = solver.solve(loads[free, case], x0=u[free, case], tol=1e-6, maxiter=300, accel="cg")
        work = float((loads * u).sum())
        slope = 3 * density**2 * np.einsum("eic,ij,ejc->e", u[dofs], ke, u[dofs]).reshape(shape)
        slope = convolve(slope * density, cone, mode="constant") / weight / np.maximum(1e-3, density)
        low, high = 0.0, slope.max() * 1e3
        while high - low > 1e-4 * (high + low):
            middle = (low + high) / 2
            new = np.clip(np.clip(density * np.sqrt(slope / middle), density - 0.2, density + 0.2), 1e-3, 1)
            if keep is not None:
                new[keep] = 1
            low, high = (middle, high) if new.mean() > fill else (low, middle)
        change, density = abs(new - density).max(), new
        if change < 0.02:
            break
    return density, work
