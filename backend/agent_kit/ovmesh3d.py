"""Mixed-element unstructured finite-volume geometry for ovrans. Coordinates in metres."""

import itertools
import json
import zipfile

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


def _read_su2(path, scale=1.0):
    """Fast native SU2 mesh reader supporting Gmsh-exported trailing node indices and mixed 3D blocks."""
    from pathlib import Path

    tets, hexs, wedges, pyrs = [], [], [], []
    bounds = {}
    pts = None
    with Path(path).open("r", encoding="utf-8", errors="ignore") as f:
        while True:
            line = f.readline()
            if not line:
                break
            s = line.strip()
            if s.startswith("NELEM="):
                n = int(s.split("=", 1)[1].split()[0])
                for _ in range(n):
                    p = f.readline().split()
                    k = p[0]
                    if k == "10":
                        tets.append((int(p[1]), int(p[2]), int(p[3]), int(p[4])))
                    elif k == "12":
                        hexs.append(tuple(int(p[j]) for j in range(1, 9)))
                    elif k == "13":
                        wedges.append(tuple(int(p[j]) for j in range(1, 7)))
                    elif k == "14":
                        pyrs.append(tuple(int(p[j]) for j in range(1, 6)))
            elif s.startswith("NPOIN="):
                n = int(s.split("=", 1)[1].split()[0])
                pts = np.empty((n, 3), dtype=float)
                for i in range(n):
                    p = f.readline().split()
                    pts[i] = (float(p[0]), float(p[1]), float(p[2]))
            elif s.startswith("MARKER_TAG="):
                tag = s.split("=", 1)[1].strip()
                ne = int(f.readline().split("=", 1)[1].split()[0])
                tris, quads = [], []
                for _ in range(ne):
                    p = f.readline().split()
                    if p[0] == "5":
                        tris.append((int(p[1]), int(p[2]), int(p[3])))
                    elif p[0] == "9":
                        quads.append((int(p[1]), int(p[2]), int(p[3]), int(p[4])))
                arrs = []
                if tris:
                    arrs.append(np.asarray(tris, dtype=np.int32))
                if quads:
                    arrs.append(np.asarray(quads, dtype=np.int32))
                if arrs:
                    bounds[tag] = arrs
    if pts is None:
        raise ValueError(f"No NPOIN section found in SU2 mesh: {path}")
    blocks = []
    if tets:
        blocks.append(("tetra", np.asarray(tets, dtype=np.int32)))
    if hexs:
        blocks.append(("hexahedron", np.asarray(hexs, dtype=np.int32)))
    if wedges:
        blocks.append(("wedge", np.asarray(wedges, dtype=np.int32)))
    if pyrs:
        blocks.append(("pyramid", np.asarray(pyrs, dtype=np.int32)))
    return pts * scale, blocks, bounds


def read(path, scale=1.0, patches=None):
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid length scale")
    if str(path).lower().endswith(".su2") and not patches:
        return _read_su2(path, scale=scale)
    import meshio

    try:
        mesh = meshio.read(path)
    except ValueError as error:
        raise ValueError("Cannot read this mesh. Gmsh 5 writes file version 4.2, which meshio cannot read: set "
                         "gmsh.option.setNumber('Mesh.MshFileVersion', 4.1) before gmsh.write") from error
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
    if w.any():
        dist = np.maximum(dist, gap[w].min())  # flat triangles of a curved wall can cut through the thin cells above it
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


def _pack(archive, name, data):
    """one array, its bytes sorted by weight: numbers of like size then compress well"""
    data = np.ascontiguousarray(data)
    head = json.dumps([data.dtype.str, data.shape]).encode()
    archive.writestr(name, len(head).to_bytes(4, "little") + head + data.view(np.uint8).reshape(-1, data.itemsize).T.tobytes())


def _unpack(archive, name):
    raw = archive.read(name)
    n = int.from_bytes(raw[:4], "little")
    kind, shape = json.loads(raw[4:4 + n])
    kind = np.dtype(kind)
    return np.frombuffer(raw, np.uint8, offset=4 + n).reshape(kind.itemsize, -1).T.copy().view(kind).reshape(shape)


def _derived(own, nb, x, unit, face):
    """what follows from the centres of cells and faces: the way to the neighbour, its share along the normal, the offset of the face from the middle, the gap"""
    inside = nb >= 0
    way = x[np.where(inside, nb, 0)] - x[own]
    way[~inside] = face[~inside]
    skew = np.where(inside[:, None], face - 0.5 * way, 0)
    return way, (way * unit).sum(1), skew, (face * unit).sum(1)


def save(path, mesh):
    """A mesh in about a sixth of the space: every face once, and nothing that can be worked out again.

    Same numbers to nine digits for the areas and eight for the offsets, more than any mesh error. Cells keep their order, the faces of a cell may not."""
    ptr, nb, x = mesh["ptr"], mesh["nb"], mesh["x"]
    own = np.repeat(np.arange(len(x), dtype=np.int32), np.diff(ptr))
    once = np.flatnonzero((nb < 0) | (own < nb))
    if 2 * ((nb >= 0) & (own < nb)).sum() != (nb >= 0).sum():
        raise ValueError("Some faces have only one side")
    i, j, normal = own[once], nb[once], mesh["normal"][once]
    inside = j >= 0
    face = np.where(inside[:, None], mesh["skew"][once, :3] + 0.5 * mesh["delta"][once, :3], mesh["delta"][once, :3]).astype(np.float32)
    area = normal[:, :3] * normal[:, 3:]
    rough = area.astype(np.float32)
    rest = np.round((area - rough) / np.maximum(np.spacing(abs(rough)), 1e-300) * 1000).astype(np.int16)   # three more digits
    core = {"count": np.bincount(i, minlength=len(x)).astype(np.uint16), "nb": np.where(inside, j - i, j - 2**30).astype(np.int32), "x": x, "area": rough, "rest": rest, "face": face,
            "vol": mesh["vol"], "dist": mesh["dist"].astype(np.float32), "corners": mesh["corners"], "order": np.zeros(0, np.int32) if np.array_equal(mesh["members"], np.arange(len(x))) else mesh["members"]}
    back = _whole(core)                                                          # a few faces of bad cells were given another size on purpose: kept as they are
    same = np.lexsort((nb, own)), np.lexsort((back["nb"], np.repeat(np.arange(len(x), dtype=np.int32), np.diff(back["ptr"]))))
    odd = np.zeros(len(nb), bool)
    scale = np.linalg.norm(mesh["delta"][same[0], :3], axis=1)
    for a, b in ((mesh["delta"][same[0], 3], back["delta"][same[1], 3]), (mesh["skew"][same[0], 3], back["skew"][same[1], 3])):
        odd |= abs(a - b) > 1e-6 * scale
    core |= {"own_" + k: mesh[k] for k in set(mesh) - set(back)}                 # anything else that came with it
    core["odd"] = same[1][odd]
    core["odd_value"] = np.c_[mesh["delta"][same[0][odd], 3], mesh["skew"][same[0][odd], 3]]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, data in core.items():
            _pack(archive, name, data)


def _whole(core):
    x, inside = core["x"], core["nb"] > -(2**29)
    i = np.repeat(np.arange(len(x), dtype=np.int32), core["count"])
    j = np.where(inside, core["nb"] + i, core["nb"] + 2**30).astype(np.int32)
    area = core["area"] + core["rest"] * (np.spacing(abs(core["area"])).astype(float) / 1000)
    face = core["face"].astype(float)
    own = np.r_[i, j[inside]]
    order = np.argsort(own, kind="stable")
    own, nb = own[order], np.r_[j, i[inside]][order]
    area = np.r_[area, -area[inside]][order]
    face = np.r_[face, face[inside] - (x[j[inside]] - x[i[inside]])][order]
    size = np.linalg.norm(area, axis=1)
    unit = area / size[:, None]
    way, along, skew, gap = _derived(own, nb, x, unit, face)
    if "odd" in core:
        along[core["odd"]], gap[core["odd"]] = core["odd_value"].T
    n = len(x)
    members = core["order"] if len(core["order"]) else np.arange(n, dtype=np.int32)
    group = np.empty(n, np.int32)
    group[members] = np.arange(n) // 8
    return {"x": x, "corners": core["corners"], "vol": core["vol"], "dist": core["dist"].astype(float), "ptr": np.r_[0, np.bincount(own, minlength=n).cumsum()].astype(np.int32), "nb": nb,
            "normal": np.c_[unit, size], "delta": np.c_[way, along], "skew": np.c_[skew, gap].astype(np.float32), "group": group, "members": members, **{k[4:]: core[k] for k in core if k.startswith("own_")}}


def load(path):
    with zipfile.ZipFile(path) as archive:
        return _whole({name: _unpack(archive, name) for name in archive.namelist()})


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


def _adapt_rates(points, ids, ix, normals, direction, tet, original, first, growth, layers, *, adapt_first=False):
    """Reduce expansion and, only if adapt_first=True and core tets are thinner than layers*first, scale stack height <= 1."""
    rates = np.full(len(ids), growth, dtype=float)
    scales = np.ones(len(ids), dtype=float)
    local = np.full(len(points), -1, np.int32)
    local[ids] = np.arange(len(ids))
    # Bound the ratio of adjacent *last* step heights by the requested growth.
    edge_factor = growth ** (1 / max(1, layers - 1))
    pts = points.copy()

    def _eval_stack(r_vec, s_vec):
        depth = first * s_vec * np.sum(r_vec[:, None] ** np.arange(layers), axis=1)
        pts[ids] = points[ids] + direction * depth[:, None]
        ratio = _tet_jacobian(pts, tet) / original
        bad_tet = (~np.isfinite(ratio)) | (ratio <= 0.15)
        return depth, ratio, bad_tet

    for _ in range(32):
        _, _, bad_tet = _eval_stack(rates, scales)
        affected = np.unique(local[tet[bad_tet]])
        affected = affected[affected >= 0]
        if layers == 1 or np.all(rates[affected] == 1.0):
            bad = np.zeros(len(ix), dtype=bool)
            lower = points[ids]
            offset = np.zeros(len(ids))
            for k in range(layers):
                offset += first * scales * (rates ** k)
                upper = points[ids] + direction * offset[:, None]
                bad |= _folded(upper, ix, normals) | _bad_wedges(lower[ix], upper[ix])
                lower = upper
            affected_prism = np.unique(ix[bad])
            if layers == 1 or (np.all(rates[affected] == 1.0) and np.all(rates[affected_prism] == 1.0)):
                break
            affected = np.union1d(affected, affected_prism)
        rates[affected] = np.maximum(1.0, rates[affected] - 0.1 * (growth - 1))
        for _ in range(layers):
            limit = rates[ix].min(axis=1) * edge_factor
            if np.all(rates[ix] <= limit[:, None]):
                break
            np.minimum.at(rates, ix.ravel(), np.repeat(limit, 3))

    if not adapt_first:
        return rates, scales

    # Optional local stack height scaling <= 1 for extreme sliver tets when adapt_first=True.
    for _ in range(40):
        _, _, bad_tet = _eval_stack(rates, scales)
        affected = np.unique(local[tet[bad_tet]])
        affected = affected[affected >= 0]
        bad_prism = np.zeros(len(ix), dtype=bool)
        lower = points[ids]
        offset = np.zeros(len(ids))
        for k in range(layers):
            offset += first * scales * (rates ** k)
            upper = points[ids] + direction * offset[:, None]
            bad_prism |= _folded(upper, ix, normals) | _bad_wedges(lower[ix], upper[ix])
            lower = upper
        affected = np.union1d(affected, np.unique(ix[bad_prism]))
        if not len(affected):
            break
        scales[affected] *= 0.65
        # Smooth neighboring height transitions so prism wedges never fold across steep scale jumps
        for _ in range(2):
            s_lim = scales[ix].min(axis=1) * 1.6
            if np.all(scales[ix] <= s_lim[:, None]):
                break
            np.minimum.at(scales, ix.ravel(), np.repeat(s_lim, 3))
    return rates, scales


def _relax_core(pts, tet, original, bounds, slip_planes=None):
    """Project threatened signed volumes along their gradients, pinning walls/farfield and sliding slip-patch nodes in-plane."""
    fixed = np.zeros(len(pts), dtype=bool)
    for name, patch in bounds.items():
        if slip_planes and name in slip_planes:
            continue
        for faces in patch:
            fixed[faces] = True
    # Slip-patch nodes that do not also touch a fixed patch can slide tangentially inside their incident slip planes
    slip_proj = {}
    if slip_planes:
        for name, (unit, verts) in slip_planes.items():
            for v in verts:
                if not fixed[v]:
                    slip_proj.setdefault(int(v), []).append(unit)
        eye3 = np.eye(3)
        for v, normals in list(slip_proj.items()):
            _, sv, vt = np.linalg.svd(np.asarray(normals, dtype=float), full_matrices=False)
            basis = vt[sv > 1e-6]
            if len(basis) >= 3:
                fixed[v] = True
                del slip_proj[v]
            else:
                slip_proj[v] = eye3 - basis.T @ basis

    for _ in range(32):
        ratio = _tet_jacobian(pts, tet) / original
        bad = np.flatnonzero((~np.isfinite(ratio)) | (ratio <= 0.1))
        if not len(bad):
            break
        cells = tet[bad]
        free = ~fixed[cells]
        movable = free.any(axis=1)
        if not np.any(movable):
            break
        bad = bad[movable]
        cells = cells[movable]
        free = free[movable]
        a, b, c, d = (pts[cells[:, k]] for k in range(4))
        gb = np.cross(c - a, d - a)
        gc = np.cross(d - a, b - a)
        gd = np.cross(b - a, c - a)
        grad = np.stack((-gb - gc - gd, gb, gc, gd), axis=1) / original[bad, None, None]
        grad[~free] = 0
        if slip_proj:
            for idx_row, idx_col in np.argwhere(free):
                v = int(cells[idx_row, idx_col])
                P = slip_proj.get(v)
                if P is not None:
                    grad[idx_row, idx_col] = P @ grad[idx_row, idx_col]
        norm2 = np.einsum("ijk,ijk->i", grad, grad)
        ok = norm2 > 1e-30
        if not np.any(ok):
            break
        bad, cells, free, grad, norm2 = bad[ok], cells[ok], free[ok], grad[ok], norm2[ok]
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


def _orient_wall_against_tets(points, tet, tri):
    """Orient every boundary triangle so (b-a) x (c-a) points strictly into the owning fluid tetrahedron."""
    tet = np.asarray(tet, dtype=np.int32)
    tri = np.asarray(tri, dtype=np.int32)
    face_defs = ((0, 1, 2, 3), (0, 1, 3, 2), (1, 2, 3, 0), (2, 0, 3, 1))
    tf = np.vstack([tet[:, f[:3]] for f in face_defs])
    opp = np.concatenate([tet[:, f[3]] for f in face_defs])
    tkeys = np.ascontiguousarray(np.sort(tf, axis=1)).view("V12").ravel()
    order = np.argsort(tkeys)
    tkeys_sorted = tkeys[order]
    opp_sorted = opp[order]

    wkeys = np.ascontiguousarray(np.sort(tri, axis=1)).view("V12").ravel()
    pos = np.searchsorted(tkeys_sorted, wkeys)
    if np.any(pos >= len(tkeys_sorted)) or np.any(tkeys_sorted[pos] != wkeys):
        raise ValueError("Wall triangle not found in tetrahedral core")
    opp_v = opp_sorted[pos]
    a, b, c = points[tri[:, 0]], points[tri[:, 1]], points[tri[:, 2]]
    n_raw = np.cross(b - a, c - a)
    flip = np.einsum("ij,ij->i", n_raw, points[opp_v] - a) < 0
    out = tri.copy()
    if np.any(flip):
        out[flip, 1], out[flip, 2] = tri[flip, 2], tri[flip, 1]
    return out


def _slip_plane_normal(points, arrays):
    """Area-weighted unit normal of a planar slip/symmetry/outlet patch."""
    acc = np.zeros(3, dtype=float)
    verts = []
    for arr in arrays:
        arr = np.asarray(arr, dtype=np.int32)
        verts.append(arr.ravel())
        a, b, c = points[arr[:, 0]], points[arr[:, 1]], points[arr[:, 2]]
        n = np.cross(b - a, c - a)
        # Align all face normals with the first non-zero face so opposing orientations don't cancel
        nz = np.flatnonzero(np.linalg.norm(n, axis=1) > 0)
        if len(nz):
            ref = n[nz[0]]
            n[np.einsum("ij,j->i", n, ref) < 0] *= -1.0
            acc += n.sum(axis=0)
    norm = np.linalg.norm(acc)
    if norm <= 0:
        raise ValueError("Degenerate slip patch")
    unit = acc / norm
    u = np.unique(np.concatenate(verts))
    proj = points[u] @ unit
    span = float(np.max(np.ptp(points[u], axis=0)))
    if float(np.ptp(proj)) > max(1e-4 * span, 1e-7):
        raise ValueError("Slip patch is not planar")
    return unit, u


def inflate(points, blocks, bounds, patch, first, growth=1.2, layers=3, *,
            adapt_layers=False, adapt_first=False, slip_patches=(), diagnostics=None):
    """Insert conformal wedges on one or more triangulated walls of a tetrahedral domain.

    Supports both closed external solids (`slip_patches=()`) and half-models / installed
    bodies whose wall patches meet planar symmetry or outlet patches (`slip_patches=("symmetry", "outlet")`).
    Wall vertices on slip patches extrude strictly inside the incident slip planes and the
    exposed prism side quads are appended to those slip patches to keep the mesh manifold.
    When `adapt_layers=True`, local growth rates are reduced down to 1.0 while strictly preserving
    `first` (raising ValueError if `first` itself collides with the core). Pass `adapt_first=True`
    to additionally permit smooth local first-height scaling (<= 1) around extreme sliver tetrahedra.
    """
    points = np.asarray(points, dtype=float)
    if not np.isfinite([first, growth]).all() or first <= 0 or growth < 1 or layers < 1:
        raise ValueError("Bad layer settings")
    single_patch = isinstance(patch, str)
    wall_patches = [patch] if single_patch else list(patch)
    if not wall_patches or any(p not in bounds for p in wall_patches):
        raise ValueError("Unknown wall patch for inflation")
    slip_patches = list(slip_patches)
    if any(s not in bounds or s in wall_patches for s in slip_patches):
        raise ValueError("Invalid slip_patches specification")
    if any(k != "tetra" for k, _ in blocks) or any(
        v.shape[1] != 3 for p in wall_patches for v in bounds[p]
    ):
        raise ValueError("Inflation requires tetrahedra and triangular walls")
    tet = np.vstack([v for _, v in blocks])
    patch_tris = [np.vstack(bounds[p]).astype(np.int32) for p in wall_patches]
    patch_counts = [len(t) for t in patch_tris]
    tri_all = np.vstack(patch_tris)
    tri_oriented = _orient_wall_against_tets(points, tet, tri_all)
    ids, ix = np.unique(tri_oriented.ravel(), return_inverse=True)
    ids = ids.astype(np.int32)
    ix = ix.reshape(-1, 3).astype(np.int32)

    # Identify open boundary half-edges of the unified wall surface
    e01 = ix[:, [0, 1]]
    e12 = ix[:, [1, 2]]
    e20 = ix[:, [2, 0]]
    half_edges = np.vstack([e01, e12, e20])
    undir = np.sort(half_edges, axis=1)
    ekeys = np.ascontiguousarray(undir).view("V8").ravel()
    u_keys, inv, counts = np.unique(ekeys, return_inverse=True, return_counts=True)
    if np.any(counts > 2):
        raise ValueError("Non-manifold wall surface edge")
    bdy_mask = counts[inv] == 1
    bdy_edges = half_edges[bdy_mask]

    if not slip_patches and len(bdy_edges):
        raise ValueError("Only closed external solids can be inflated")

    a, b_pt, c_pt = points[ids[ix[:, 0]]], points[ids[ix[:, 1]]], points[ids[ix[:, 2]]]
    normals = np.cross(b_pt - a, c_pt - a)
    n_mag = np.linalg.norm(normals, axis=1, keepdims=True)
    if np.any(n_mag <= 0):
        raise ValueError("Degenerate wall triangle")
    normals = normals / n_mag

    # Least squares miter: one unit of normal advance on every incident face.
    H = np.zeros((len(ids), 3, 3))
    rhs = np.zeros((len(ids), 3))
    for col in ix.T:
        np.add.at(H, col, normals[:, :, None] * normals[:, None, :])
        np.add.at(rhs, col, normals)

    # Project extrusion directions onto incident planar slip patches (e.g. symmetry, outlet)
    slip_info = {}
    slip_planes = {}
    local_id = np.full(len(points), -1, dtype=np.int32)
    local_id[ids] = np.arange(len(ids), dtype=np.int32)
    vert_planes = {}
    for sp in slip_patches:
        unit, sp_verts = _slip_plane_normal(points, bounds[sp])
        # Build undirected edge set of slip patch for exact side-quad assignment
        sp_edges = []
        for arr in bounds[sp]:
            arr = np.asarray(arr, dtype=np.int32)
            m = arr.shape[1]
            for k in range(m):
                sp_edges.append(np.sort(arr[:, [k, (k + 1) % m]], axis=1))
        sp_ekeys = np.unique(np.ascontiguousarray(np.vstack(sp_edges)).view("V8").ravel())
        slip_info[sp] = (unit, sp_ekeys)
        slip_planes[sp] = (unit, sp_verts)
        loc = local_id[sp_verts]
        for lv in loc[loc >= 0]:
            vert_planes.setdefault(int(lv), []).append(unit)

    direction = (np.linalg.pinv(H, rcond=1e-5) @ rhs[:, :, None])[:, :, 0]
    if vert_planes:
        eye3 = np.eye(3)
        for lv, planes in vert_planes.items():
            S = np.asarray(planes, dtype=float)
            _, sv, vt = np.linalg.svd(S, full_matrices=False)
            basis = vt[sv > 1e-6]
            P = eye3 - basis.T @ basis
            Hp = P @ H[lv] @ P
            bp = P @ rhs[lv]
            direction[lv] = np.linalg.pinv(Hp, rcond=1e-5) @ bp
    min_adv = float(np.min(np.einsum("ijk,ik->ij", direction[ix], normals)))
    if min_adv < (0.10 if slip_patches else 0.25):
        raise ValueError(f"No valid extrusion direction at wall corner (min advance {min_adv:g})")
    # Cap extreme miter ratios at sharp concave fin-body junctions when adapt_layers is enabled
    if adapt_layers:
        dnorm = np.linalg.norm(direction, axis=1)
        too_long = dnorm > 3.0
        if np.any(too_long):
            direction[too_long] *= (3.0 / dnorm[too_long])[:, None]

    base = points[ids]
    original = _tet_jacobian(points, tet)
    if np.any(original == 0) or not np.isfinite(original).all():
        raise ValueError("Degenerate core tetrahedron")
    rates = np.full(len(ids), growth, dtype=float)
    scales = np.ones(len(ids), dtype=float)
    if adapt_layers:
        rates, scales = _adapt_rates(
            points, ids, ix, normals, direction, tet, original, first, growth, layers,
            adapt_first=adapt_first,
        )
    depth = np.zeros(len(ids))
    stack = [base]
    for k in range(layers):
        depth += first * scales * (rates ** k)
        stack.append(base + direction * depth[:, None])
    pts = points.copy()
    pts[ids] = stack[-1]
    if adapt_layers:
        _relax_core(pts, tet, original, bounds, slip_planes=slip_planes)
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
    wedges = np.vstack([np.c_[a_i, b_i] for a_i, b_i in itertools.pairwise(idx)])
    new_bounds = {k: list(v) for k, v in bounds.items()}
    offset = 0
    for name, count in zip(wall_patches, patch_counts):
        new_bounds[name] = [idx[0][offset : offset + count]]
        offset += count

    # Append exposed prism side quads to their matching planar slip patches
    slip_quads_added = 0
    if len(bdy_edges):
        glob_bdy = np.sort(ids[bdy_edges], axis=1)
        bdy_keys = np.ascontiguousarray(glob_bdy).view("V8").ravel()
        assigned = np.zeros(len(bdy_edges), dtype=bool)
        node_layers = [len(points) + k * len(ids) + np.arange(len(ids), dtype=np.int32) for k in range(layers)] + [ids]
        for sp in slip_patches:
            _, sp_ekeys = slip_info[sp]
            pos = np.searchsorted(sp_ekeys, bdy_keys)
            hit = (pos < len(sp_ekeys)) & (sp_ekeys[np.minimum(pos, len(sp_ekeys) - 1)] == bdy_keys) & (~assigned)
            if np.any(hit):
                assigned |= hit
                e_sub = bdy_edges[hit]
                u_loc, v_loc = e_sub[:, 0], e_sub[:, 1]
                quads = np.vstack([
                    np.column_stack([
                        node_layers[k][u_loc],
                        node_layers[k][v_loc],
                        node_layers[k + 1][v_loc],
                        node_layers[k + 1][u_loc],
                    ])
                    for k in range(layers)
                ])
                new_bounds[sp].append(quads)
                slip_quads_added += len(quads)
        if not np.all(assigned):
            raise ValueError(f"{int(np.count_nonzero(~assigned))} wall boundary edges do not match any slip patch")

    if diagnostics is not None:
        moved = np.any(points != pts, axis=1)
        moved[ids] = False
        diagnostics.update(
            layers=layers, first=first, requested_growth=growth, adaptive=adapt_layers,
            wall_patches=wall_patches, slip_patches=slip_patches, slip_quads_added=slip_quads_added,
            moved_interior_nodes=int(moved.sum()),
            max_interior_shift=float(np.linalg.norm(pts[moved] - points[moved], axis=1).max(initial=0)),
            wall_vertices=len(ids), adjusted_vertices=int(np.count_nonzero(rates < growth)),
            scaled_vertices=int(np.count_nonzero(scales < 1.0)),
            min_first_scale=float(scales.min()),
            min_growth=float(rates.min()), max_growth=float(rates.max()),
            min_nominal_depth=float(depth.min()), max_nominal_depth=float(depth.max()),
            min_core_volume_ratio=float(ratio.min()),
        )
    return (
        np.vstack([pts, *stack[:-1]]),
        [*blocks, ("wedge", wedges)],
        new_bounds,
    )
