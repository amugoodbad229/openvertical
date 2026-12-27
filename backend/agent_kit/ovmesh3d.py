"""Mixed-element unstructured finite-volume geometry for ovrans. Coordinates in metres."""

import itertools

import numpy as np

# Gmsh/VTK corner numbering. Orient normals against the cell centre below.
FACES = {
    "tetra": [(0, 1, 2), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
    "wedge": [(0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],
    "hexahedron": [
        (0, 1, 2, 3),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ],
    "pyramid": [(0, 1, 2, 3), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)],
}


def prism_stack(xy, triangles, first, growth, layers):
    """Extrude a planar triangular patch along +z. Return nodes and linear wedge connectivity."""
    xy = np.asarray(xy, float)
    t = np.asarray(triangles, np.int32)
    if first <= 0 or growth < 1 or layers < 1 or t.min() < 0 or t.max() >= len(xy):
        raise ValueError("Invalid stack or triangle indices")
    z = np.r_[0, np.cumsum(first * growth ** np.arange(layers))]
    points = np.column_stack((np.tile(xy, (layers + 1, 1)), np.repeat(z, len(xy))))
    wedges = np.vstack([np.c_[t, t + len(xy)] + k * len(xy) for k in range(layers)])
    return points, wedges


def read(path, scale=1.0, patches=None):
    import meshio

    mesh = meshio.read(path)
    labels = {
        int(tag): name for name, (tag, dim) in mesh.field_data.items() if dim == 2
    }
    labels.update(patches or {})
    blocks = []
    bounds = {}
    physical = mesh.cell_data.get("gmsh:physical", mesh.cell_data.get("su2:tag"))
    for idx, b in enumerate(mesh.cells):
        if b.type in FACES:
            blocks.append((b.type, b.data))
        elif b.type in ("triangle", "quad"):
            if physical is None:
                raise ValueError("Boundary tags required")
            for tag in np.unique(physical[idx]):
                if tag not in labels:
                    raise ValueError(f"Missing name for boundary {tag}")
                bounds.setdefault(labels[tag], []).append(b.data[physical[idx] == tag])
        elif b.type not in ("line", "vertex"):
            raise ValueError(f"Unsupported cell type {b.type}")
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid length scale")
    return np.asarray(mesh.points, float) * scale, blocks, bounds


def _pad(v):
    z = np.full((len(v), 4), -1, np.int32)
    z[:, : v.shape[1]] = v
    return z


def _distance(x, wall):
    # Closest points on candidate triangles. Centroid search is approximate on graded meshes.
    from scipy.spatial import cKDTree
    from trimesh.triangles import closest_point

    if not len(wall):
        return np.ones(len(x))
    tree = cKDTree(wall.mean(1))
    out = []
    for pts in np.array_split(x, max(1, (len(x) + 3999) // 4000)):
        _, idx = tree.query(pts, k=min(12, len(wall)))
        idx = idx.reshape(len(pts), -1)
        samples = np.repeat(pts, idx.shape[1], axis=0)
        dist = np.linalg.norm(
            closest_point(wall[idx.ravel()], samples) - samples, axis=1
        )
        out.append(dist.reshape(idx.shape).min(1))
    return np.concatenate(out)


def prepare(points, blocks, bounds, walls, monitor, symmetry=(), far=("far",)):
    """Build oriented cell adjacency, quadrature geometry and spatial coarse aggregates."""
    points = np.asarray(points, float)
    sets = list(map(set, (walls, symmetry, far)))
    if (
        set(bounds) != set.union(*sets)
        or sum(map(len, sets)) != len(bounds)
        or not set(monitor) <= sets[0]
    ):
        raise ValueError(
            f"Each patch needs one type and monitors must be walls: {list(bounds)}"
        )
    faces = []
    cells = []
    centres = []
    corners = []
    n = 0
    for kind, elem in blocks:
        elem = np.asarray(elem, dtype=np.int32)
        if elem.min() < 0 or elem.max() >= len(points):
            raise ValueError("Invalid connectivity")
        centres.append(points[elem].mean(1))
        corners.append(np.full(len(elem), elem.shape[1], np.uint8))
        for f in FACES[kind]:
            faces.append(_pad(elem[:, f]))
            cells.append(np.arange(n, n + len(elem), dtype=np.int32))
        n += len(elem)
    x = np.vstack(centres)
    owner = np.concatenate(cells)
    codes = {
        name: (-3 if name in monitor else -2)
        if name in walls
        else -4
        if name in symmetry
        else -1
        for name in bounds
    }
    for name, arrays in bounds.items():
        for arr in arrays:
            faces.append(_pad(arr))
            cells.append(np.full(len(arr), codes[name], np.int32))
    face = np.vstack(faces)
    who = np.concatenate(cells)
    key = np.sort(face, axis=1).view("V16").ravel()
    order = key.argsort()
    keys = key[order]
    if (
        len(keys) % 2
        or np.any(keys[::2] != keys[1::2])
        or np.any(keys[1:-1:2] == keys[2::2])
    ):
        raise ValueError("Missing, duplicate or non-manifold face")
    other = np.empty_like(who)
    other[order] = who[order.reshape(-1, 2)[:, ::-1].ravel()]
    if np.any(other[len(owner) :] < 0) or np.any(other[: len(owner)] == owner):
        raise ValueError("Invalid face pairing")
    perm = np.argsort(owner, kind="stable")
    i = owner[perm]
    j = other[perm]
    f = face[perm]
    quad = f[:, 3] >= 0
    a, b, c, d = (points[v] for v in f.T)
    fc = (a + b + c) / 3
    area = np.cross(b - a, c - a) / 2
    if quad.any():
        fc[quad] = (a + b + c + d)[quad] / 4
        area[quad] += np.cross(c - a, d - a)[quad] / 2
    off = fc - x[i]
    area[np.sum(area * off, axis=1) < 0] *= -1
    mag = np.linalg.norm(area, axis=1)
    if not np.all(mag > 0):
        raise ValueError("Zero area face")
    unit = area / mag[:, None]
    gap = np.sum(unit * off, axis=1)
    if not np.all(gap > 0):
        raise ValueError("Nonconvex or degenerate cell")
    vol = np.bincount(i, weights=mag * gap / 3)
    closure = np.stack([np.bincount(i, weights=v) for v in area.T], axis=1)
    if not np.all(np.linalg.norm(closure, axis=1) < 1e-8 * np.bincount(i, weights=mag)):
        raise ValueError("Cell faces do not close")
    delta = off.copy()
    interior = j >= 0
    delta[interior] = x[j[interior]] - x[i[interior]]
    dn = (delta * unit).sum(1)
    if np.any(dn <= 0):
        raise ValueError("Inconsistent face orientation")
    # Offsets from the midpoint of the two centres to the shared face.
    skew = np.zeros_like(off)
    skew[interior] = fc[interior] - 0.5 * (x[i[interior]] + x[j[interior]])
    w = (j == -2) | (j == -3)
    tri = np.vstack([f[w, :3], f[w & quad][:, [0, 2, 3]]])
    dist = _distance(x, points[tri])
    np.minimum.at(dist, i[w], gap[w])
    if not np.all(dist > 0):
        raise ValueError("Wall distance must be positive")
    # Aggregate eight spatial neighbours using Morton ordering.
    xyz = ((x - x.min(0)) / np.maximum(np.ptp(x, axis=0), 1e-20) * 1023).astype(
        np.int64
    )
    morton = sum(
        ((xyz[:, ax] >> bit) & 1) << (3 * bit + ax)
        for bit in range(10)
        for ax in range(3)
    )
    members = np.argsort(morton, kind="stable").astype(np.int32)
    group = np.empty(n, np.int32)
    group[members] = np.arange(n) // 8
    return {
        "x": x,
        "corners": np.concatenate(corners),
        "vol": vol,
        "dist": dist,
        "ptr": np.r_[0, np.bincount(i).cumsum()].astype(np.int32),
        "nb": j,
        "normal": np.c_[unit, mag],
        "delta": np.c_[delta, dn],
        "skew": np.c_[skew, gap].astype(np.float32),
        "group": group,
        "members": members,
    }


def transition(mesh):
    """Core tetrahedra adjoining wedges, counted once per shared face."""
    nb, corners = mesh["nb"], mesh["corners"]
    # Only the wedge side of each interface contributes. Never index a boundary code.
    faces = np.flatnonzero(nb >= 0)
    faces = faces[corners[nb[faces]] == 4]
    owner = np.searchsorted(mesh["ptr"], faces, side="right") - 1
    take = corners[owner] == 6
    return owner[take], nb[faces[take]]


def quality(mesh):
    """Report layer transitions separately from first-cell wall spacing."""
    wedge, core = transition(mesh)
    same = np.flatnonzero(mesh["nb"] >= 0)
    owners = np.repeat(np.arange(len(mesh["vol"]), dtype=np.int32), np.diff(mesh["ptr"]))
    linked = mesh["group"][owners[same]] == mesh["group"][mesh["nb"][same]]
    out = {
        "cells_without_face_neighbor_in_group": int(len(mesh["vol"]) - len(np.unique(owners[same[linked]]))),
        "wedge_to_tet_faces": len(core),
        "interface_tetrahedra": len(np.unique(core)),
    }
    if len(core):
        ratios = mesh["vol"][core] / mesh["vol"][wedge]
        worst = int(np.argmax(ratios))
        out["tet_to_wedge_volume_ratio"] = dict(zip(("median", "p95", "max"), np.percentile(ratios, [50, 95, 100]).tolist()))
        out["largest_jump_cells"] = [int(wedge[worst]), int(core[worst])]
    return out


def _tet_jacobian(x, tet):
    a, b, c, d = (x[tet[:, k]] for k in range(4))
    return np.einsum("ij,ij->i", b - a, np.cross(c - a, d - a))


def _folded(xyz, ix, normals):
    a, b, c = xyz[ix].transpose(1, 0, 2)
    return np.einsum("ij,ij->i", np.cross(b - a, c - a), normals) <= 0


def _adapt_rates(points, ids, ix, normals, direction, tet, original, first, growth, layers):
    """Reduce expansion only at threatened core tets. Keep every wall node and first step."""
    rates = np.full(len(ids), growth, dtype=float)
    local = np.full(len(points), -1, np.int32)
    local[ids] = np.arange(len(ids))
    # Bound the ratio of adjacent *last* step heights by the requested growth.
    edge_factor = growth ** (1 / max(1, layers - 1))
    pts = points.copy()
    for _ in range(32):
        depth = first * np.sum(rates[:, None] ** np.arange(layers), axis=1)
        pts[ids] = points[ids] + direction * depth[:, None]
        ratio = _tet_jacobian(pts, tet) / original
        affected = np.unique(local[tet[ratio <= 0.1]])
        affected = affected[affected >= 0]
        if layers == 1:
            break
        if np.all(rates[affected] == 1.0):
            # Folds can also form between two admissible core interfaces.
            # Back off the three columns of each threatened prism and redo
            # the core check after redistributing the growth.
            bad = np.zeros(len(ix), dtype=bool)
            lower = points[ids]
            offset = np.zeros(len(ids))
            for k in range(layers):
                offset += first * rates ** k
                upper = points[ids] + direction * offset[:, None]
                bad |= _folded(upper, ix, normals) | _bad_wedges(lower[ix], upper[ix])
                lower = upper
            affected = np.unique(ix[bad])
            if np.all(rates[affected] == 1.0):
                break
        # Back off by a tenth of the requested expansion, never shrink a layer.
        rates[affected] = np.maximum(1.0, rates[affected] - 0.1 * (growth - 1))
        for _ in range(layers):
            limit = rates[ix].min(axis=1) * edge_factor
            if np.all(rates[ix] <= limit[:, None]):
                break
            np.minimum.at(rates, ix.ravel(), np.repeat(limit, 3))
    return rates


def _relax_core(pts, tet, original, bounds):
    """Project threatened signed volumes along their gradients, pinning all boundaries."""
    fixed = np.zeros(len(pts), dtype=bool)
    for patch in bounds.values():
        for faces in patch:
            fixed[faces] = True
    for _ in range(32):
        ratio = _tet_jacobian(pts, tet) / original
        bad = np.flatnonzero(ratio <= 0.1)
        if not len(bad):
            break
        cells = tet[bad]
        free = ~fixed[cells]
        if not free.any(axis=1).all():
            break
        a, b, c, d = (pts[cells[:, k]] for k in range(4))
        gb = np.cross(c - a, d - a)
        gc = np.cross(d - a, b - a)
        gd = np.cross(b - a, c - a)
        grad = np.stack((-gb - gc - gd, gb, gc, gd), axis=1) / original[bad, None, None]
        grad[~free] = 0
        norm2 = np.einsum("ijk,ijk->i", grad, grad)
        if not np.all(norm2 > 0):
            break
        # Aim above the rejection floor. Average conflicting proposals from
        # adjacent cells, then recheck *every* core cell on the next pass.
        moves = grad * ((0.2 - ratio[bad]) / norm2)[:, None, None]
        nodes, inverse, counts = np.unique(cells[free], return_inverse=True, return_counts=True)
        shift = np.zeros((len(nodes), 3))
        np.add.at(shift, inverse, moves[free])
        pts[nodes] += shift / counts[:, None]


def _bad_wedges(lower, upper):
    """Check the linear wedge map over its full reference domain."""
    # At fixed height the determinant is affine on the triangle, so its
    # minimum lies at a vertex. Along each of the three edges it is quadratic.
    delta = upper - lower

    def determinants(x):
        normal = np.cross(x[:, 1] - x[:, 0], x[:, 2] - x[:, 0])
        return np.einsum("ij,ikj->ik", normal, delta)

    start, end = determinants(lower), determinants(upper)
    a = determinants(delta)
    b = end - start - a
    z = np.divide(-b, 2 * a, out=np.zeros_like(b), where=a > 0).clip(0, 1)
    minimum = np.minimum(np.minimum(start, end), start + z * (b + z * a))
    return ~np.all(np.isfinite(minimum) & (minimum > 0), axis=1)


def inflate(points, blocks, bounds, patch, first, growth=1.2, layers=3, *,
            adapt_layers=False, diagnostics=None):
    """Insert conformal wedges on one closed triangulated wall of a tetrahedral domain.

    Displace the old wall into the fluid and reuse its triangles as the prism/tet interface.
    With adapt_layers, reduce growth at threatened vertices and relax affected
    interior nodes. Keep the first thickness and layer count. Reject unsafe cells.
    """
    points = np.asarray(points, dtype=float)
    if not np.isfinite([first, growth]).all() or first <= 0 or growth < 1 or layers < 1:
        raise ValueError("Bad layer settings")
    if any(k != "tetra" for k, _ in blocks) or any(
        v.shape[1] != 3 for v in bounds[patch]
    ):
        raise ValueError("Inflation requires tetrahedra and a triangular wall")
    tet = np.vstack([v for _, v in blocks])
    tri = np.vstack(bounds[patch])
    ids, ix = np.unique(tri.ravel(), return_inverse=True)
    ix = ix.reshape(-1, 3)
    import trimesh

    body = trimesh.Trimesh(points[ids], ix, process=False)
    if not body.is_watertight:
        raise ValueError("Only closed external solids can be inflated")
    body.fix_normals(multibody=True)
    ix = np.asarray(body.faces)
    normals = body.face_normals
    # Least squares miter: one unit of normal advance on every incident face.
    H = np.zeros((len(ids), 3, 3))
    b = np.zeros((len(ids), 3))
    for col in ix.T:
        np.add.at(H, col, normals[:, :, None] * normals[:, None, :])
        np.add.at(b, col, normals)
    direction = (np.linalg.pinv(H, rcond=1e-5) @ b[:, :, None])[:, :, 0]
    if np.min(np.einsum("ijk,ik->ij", direction[ix], normals)) < 0.25:
        raise ValueError("No valid extrusion direction at wall corner")
    base = points[ids]
    original = _tet_jacobian(points, tet)
    if np.any(original == 0) or not np.isfinite(original).all():
        raise ValueError("Degenerate core tetrahedron")
    rates = np.full(len(ids), growth, dtype=float)
    if adapt_layers:
        rates = _adapt_rates(points, ids, ix, normals, direction, tet, original, first, growth, layers)
    depth = np.zeros(len(ids))
    stack = [base]
    for k in range(layers):
        depth += first * rates ** k
        stack.append(base + direction * depth[:, None])
    pts = points.copy()
    pts[ids] = stack[-1]
    if adapt_layers:
        _relax_core(pts, tet, original, bounds)
    ratio = _tet_jacobian(pts, tet) / original
    if not np.all(np.isfinite(ratio) & (ratio > 0.1)):
        raise ValueError(
            f"Layer collides with core, minimum volume ratio {ratio.min():g}"
        )
    for xyz in stack:
        if np.any(_folded(xyz, ix, normals)):
            raise ValueError("Extrusion folds a triangle")
    for lower, upper in itertools.pairwise(stack):
        if np.any(_bad_wedges(lower[ix], upper[ix])):
            raise ValueError("Nonpositive or nonfinite prism Jacobian")
    idx = [len(points) + k * len(ids) + ix for k in range(layers)] + [ids[ix]]
    wedges = np.vstack([np.c_[a, b] for a, b in itertools.pairwise(idx)])
    if diagnostics is not None:
        moved = np.any(points != pts, axis=1)
        moved[ids] = False
        diagnostics.update(
            layers=layers, first=first, requested_growth=growth, adaptive=adapt_layers,
            moved_interior_nodes=int(moved.sum()),
            max_interior_shift=float(np.linalg.norm(pts[moved] - points[moved], axis=1).max(initial=0)),
            wall_vertices=len(ids), adjusted_vertices=int(np.count_nonzero(rates < growth)),
            min_growth=float(rates.min()), max_growth=float(rates.max()),
            min_nominal_depth=float(depth.min()), max_nominal_depth=float(depth.max()),
            min_core_volume_ratio=float(ratio.min()),
        )
    return (
        np.vstack([pts, *stack[:-1]]),
        [*blocks, ("wedge", wedges)],
        {**bounds, patch: [idx[0]]},
    )
