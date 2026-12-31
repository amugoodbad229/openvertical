"""Smooth values anywhere in a finite-volume flow: for cuts, lines and probes that show the flow, not the shape of the cells.

    v = ovsample.sample(mesh, q, points)               mesh as ovrans and ovmesh3d use it, q (cells,) or (cells, k), points (n, 3)
    P, T, v = ovsample.cut(mesh, q, points, triangles)  the same on a sheet (ovfield.sheet), trimmed exactly along the walls
    ovsample.figure(path, mesh, q, x, y, z, panels)     a cut for a paper: .pdf and .png, walls as vector lines, the flow computed at every pixel

A cell stores one average. Every cell gets a quadratic (P2) through its own value, fitted to the cells around it, and at a
point the quadratics of the cells whose reach it lies in are blended with weights that fade out smoothly: no steps, and at
the centre of a cell the picture shows what was computed there (modified quadratic Shepard method, Renka, ACM TOMS 14
(1988) 139, with the reach measured in the shape of each cell). Cells are found through the mesh, never by distance:
nothing leaks through a wall, however thin. Points inside a solid give nan, or with solid=True the value at the wall and
the depth below it. A coarse mesh stays inaccurate; it only stops looking like blocks."""

from concurrent.futures import ThreadPoolExecutor

import numpy as np

_REACH = 4.5                                                                   # of a cell, in units where its face centres are at 1.7, its corners at 3 and the next centre at 3.5


def _shape(mesh, own):
    """size and direction of every cell"""
    count = np.diff(mesh["ptr"])
    away = np.where((mesh["nb"] >= 0)[:, None], 0.5, 1.0) * mesh["delta"][:, :3]   # towards every face: half way to a neighbour, all the way to a wall
    return np.stack([np.bincount(own, away[:, i] * away[:, j], len(count)) / count for i in range(3) for j in range(i, 3)], 1)


def _full(s):
    m = s[..., [0, 1, 2, 1, 3, 4, 2, 4, 5]].reshape(*s.shape[:-1], 3, 3)
    return m + 1e-6 * np.trace(m, axis1=-2, axis2=-1)[..., None, None] * np.eye(3)


def _nearest(x, points):
    p = points[np.linspace(0, len(points) - 1, min(len(points), 20)).astype(int)]
    return [int(((x - a) ** 2).sum(1).argmin()) for a in p]


def _around(mesh, points):
    """the part of a large mesh that the points can see"""
    x, ptr, nb = mesh["x"], mesh["ptr"], mesh["nb"]
    reach = 1.5 * np.maximum.reduceat(np.abs(mesh["delta"][:, :3]), ptr[:-1])  # its real extent along every axis: thin cells are much longer than their volume says
    keep = ((x > points.min(0) - reach) & (x < points.max(0) + reach)).all(1)
    keep[_nearest(x, points)] = True
    own = np.repeat(np.arange(len(x)), np.diff(ptr))
    for _ in range(4):
        keep[nb[keep[own] & (nb >= 0)]] = True
    f, new = keep[own], np.cumsum(keep) - 1
    n = nb[f]
    inside = n >= 0
    gone = inside & ~keep[np.where(inside, n, 0)]
    n = np.where(gone, -9, np.where(inside, new[np.where(inside, n, 0)], n))
    return {"x": x[keep], "ptr": np.r_[0, np.cumsum(np.diff(ptr)[keep])], "nb": n, "normal": mesh["normal"][f], "delta": mesh["delta"][f], **({"skew": mesh["skew"][f]} if "skew" in mesh else {}), **({"dist": mesh["dist"][keep]} if "dist" in mesh else {})}, keep


def sample(mesh, q, points, solid=False, chunk=4000, find=False):
    from scipy.spatial import cKDTree

    points, q = np.atleast_2d(np.asarray(points, float)), np.asarray(q, float)
    v = q.reshape(len(mesh["x"]), -1)
    mesh, kept = _around(mesh, points)
    x, ptr, nb, v = mesh["x"], mesh["ptr"], mesh["nb"], v[kept]
    faces = np.diff(ptr)
    own = np.repeat(np.arange(len(x)), faces)
    size = _full(_shape(mesh, own))
    metric = np.linalg.inv(size)
    width = int(faces.max())
    ring = np.full((len(x), width + 1), -1, np.int64)                          # a cell and those that share a face with it
    ring[:, 0] = np.arange(len(x))
    ring[own, np.arange(len(nb)) - ptr[own] + 1] = np.where(nb >= 0, nb, -1)
    f = np.flatnonzero((nb == -2) | (nb == -3))                                # walls: the plane of every wall face and how far its cell is from it
    f = f[np.argsort(own[f], kind="stable")]
    slot = np.arange(len(f)) - np.searchsorted(own[f], own[f])
    walls = int(slot.max()) + 1 if len(f) else 0
    plane = np.zeros((len(x), max(walls, 1), 5))                               # normal, offset, gap (0: no wall)
    n = mesh["normal"][f, :3]
    gap = np.einsum("ij,ij->i", mesh["delta"][f, :3], n)
    plane[own[f], slot] = np.c_[n, np.einsum("ij,ij->i", x[own[f]], n) + gap, np.maximum(gap, 1e-12)]
    k = np.arange(len(nb)) - ptr[own]
    side, through = np.zeros((len(x), width, 4)), np.full((len(x), width), -1, np.int64)   # every face of a cell: normal, distance from the centre, what is behind
    side[:, :, 3] = np.inf
    n = mesh["normal"][:, :3]
    reach = np.einsum("ij,ij->i", mesh["skew"][:, 3:4] * n if "skew" in mesh else mesh["delta"][:, :3] * np.where(nb >= 0, 0.5, 1.0)[:, None], n)
    side[own, k] = np.c_[n, np.maximum(reach, 1e-12)]
    through[own, k] = nb
    tree = cKDTree(x)
    out, deep = np.empty((len(points), v.shape[1])), np.full(len(points), -np.inf)

    def rho(c, p):
        d = p[:, None] - x[c]
        return np.where(c >= 0, np.einsum("ija,ijab,ijb->ij", d, metric[c], d), np.inf)

    def locate(p):
        """the cell every point lies in: walk from close cells through the faces between. Solid: a wall is in the way from all of them"""
        starts = tree.query(p, k=min(16, len(x)), workers=-1)[1].reshape(len(p), -1)
        home, hit, below = starts[:, 0].copy(), np.zeros(len(p), int), np.full(len(p), np.inf)
        todo = np.arange(len(p))
        for turn in range(16 + 12):                                            # then, for the few points left, by the shape of the cells: beside a thin edge the closest centres may all be on the other side
            if turn == 16:
                more = tree.query(p[todo], k=min(256, len(x)), workers=-1)[1].reshape(len(todo), -1)
                more = np.take_along_axis(more, rho(more, p[todo]).argsort(1)[:, :12], 1)
                index = np.full(len(p), -1)
                index[todo] = np.arange(len(todo))
            if turn < 16:
                first = starts[:, min(turn, starts.shape[1] - 1)][todo]
            else:
                first = more[index[todo], min(turn - 16, more.shape[1] - 1)]
            at, h = todo, first
            blocked = []
            for _ in range(40):
                far = np.einsum("ij,ikj->ik", p[at] - x[h], side[h, :, :3])    # along every face normal, against the way to the face
                t = np.where(far > side[h, :, 3] * (1 + 1e-9), side[h, :, 3] / np.maximum(far, 1e-300), np.inf)
                k = t.argmin(1)
                row = np.arange(len(at))
                go = through[h, k]
                out_, wall_ = np.isfinite(t[row, k]), (go == -2) | (go == -3)
                there = ~out_ | (out_ & ~wall_ & (go < 0) & (go != -9))         # inside, or at the open edge of the mesh
                home[at[there]], below[at[there]] = h[there], 0
                stop = out_ & wall_
                if stop.any():
                    i, f, n = at[stop], h[stop], (far - side[h, :, 3])[row, k][stop]
                    less = n < below[i]
                    home[i[less]], hit[i[less]], below[i[less]] = f[less], k[stop][less], n[less]
                    blocked.append(i)
                left_ = out_ & (go == -9)                                      # out of the part that was looked at: this way says nothing
                blocked.append(at[left_])
                on = ~there & ~stop & ~left_
                at, h = at[on], go[on]
                if not len(at):
                    break
            if len(at):                                                        # curved cells can send a point in circles: it is between them if it is close to one
                far = np.einsum("ij,ikj->ik", p[at] - x[h], side[h, :, :3])
                close = (far / side[h, :, 3]).max(1) < 1.3
                home[at[close]], below[at[close]] = h[close], 0
                blocked.append(at[~close])
            todo = np.concatenate(blocked) if blocked else np.zeros(0, int)
            if not len(todo):
                break
        below[np.isinf(below)] = 0                                             # no wall anywhere: the nearest cell
        solid = below > 0
        return home, hit, solid, np.where(solid, below, 0)

    def once(c):
        """every cell once in a row, the rest -1, no wider than needed"""
        c = -np.sort(-c, 1)
        c[:, 1:][c[:, 1:] == c[:, :-1]] = -1
        c = -np.sort(-c, 1)
        return c[:, :max((c >= 0).sum(1).max(), 1)]

    def step(c):
        return np.where(c[:, :, None] >= 0, ring[c], -1).reshape(len(c), -1)

    def reached(cell):
        """pairs: a cell, and every cell that its reach touches. Walks outwards from the cell, always on from those found last"""
        found = new = cell * len(x) + cell
        while len(new):
            a, j = np.divmod(new, len(x))
            j = ring[j, 1:]
            on = j >= 0
            new = np.unique((np.repeat(a, on.sum(1)) * len(x) + j[on]))
            new = new[~np.isin(new, found, assume_unique=True)]
            a, j = np.divmod(new, len(x))
            d, inv = x[j] - x[a], metric[a]
            far = np.sqrt(np.einsum("ia,iab,ib->i", d, inv, d)) - np.sqrt(9 * np.einsum("iab,iab->i", inv, size[j]))   # 3 would go to the corners of a box; irregular cells go further
            new = new[far < _REACH]
            found = np.concatenate([found, new])
        a, j = np.divmod(found, len(x))
        return j[wanted[j]], a[wanted[j]]

    def powers(d):
        a, b, e = d[..., 0], d[..., 1], d[..., 2]
        return np.stack([a, b, e, a * a, b * b, e * e, a * b, a * e, b * e], -1)

    def quadratic(cell):
        """through the value of the cell, as close as possible to those up to two faces away"""
        c = once(step(step(cell[:, None])))
        i = np.where(c >= 0, c, cell[:, None])
        d = np.einsum("ija,iab->ijb", x[i] - x[cell][:, None], root[cell])
        weight = np.where(i != cell[:, None], 1 / (1e-3 + (d ** 2).sum(2) ** 2), 0)
        basis, jump = powers(d), v[i] - v[cell][:, None]
        left = np.einsum("ij,ijk,ijl->ikl", weight, basis, basis)
        left += np.einsum("ij->i", weight)[:, None, None] * np.diag([*[1e-10] * 3, *[1e-3] * 6]) + 1e-30 * np.eye(9)   # too few cells: a plane
        poly[cell] = np.linalg.solve(left, np.einsum("ij,ijk,ijl->ikl", weight, basis, jump))
        near = np.where((ring[cell] >= 0)[:, :, None], v[ring[cell]], v[cell][:, None])
        low[cell], high[cell] = near.min(1), near.max(1)

    def everywhere(work, n, size):                                             # shortcut: four at a time, about 1 GB; more only with more memory
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(work, (slice(s, s + size) for s in range(0, n, size))))

    order = np.argsort(tree.query(points, workers=-1)[1], kind="stable")       # points of one cell together
    home, foot = np.empty(len(points), int), np.empty((len(points), 3))

    def find_(part):
        at = order[part]
        p = points[at]
        h, hit, solid_, depth = locate(p)
        w = plane[h]
        t = np.where(w[:, :, 4] > 0, np.einsum("ij,ikj->ik", p, w[:, :, :3]) - w[:, :, 3], -np.inf).max(1)
        deep[at] = np.where(solid_, depth, np.minimum(t, -1e-12))              # below the wall, or how far above it
        home[at], foot[at] = h, p - np.where(solid_, depth, 0)[:, None] * side[h, hit, :3]   # inside a solid: the nearest point of the wall

    everywhere(find_, len(points), chunk)
    if find:                                                                   # only where: the value of the cell itself
        return v[home].reshape(len(points), *q.shape[1:]), deep

    wanted = np.zeros(len(x), bool)
    wanted[home] = True
    pairs = everywhere(lambda part: reached(np.arange(len(x))[part]), len(x), chunk)
    a, c = (np.concatenate(k) for k in zip(*pairs))
    a, c = (k[np.argsort(a, kind="stable")] for k in (a, c))                   # for every cell that holds a point: the cells that reach it
    begin, end = np.searchsorted(a, np.arange(len(x))), np.searchsorted(a, np.arange(len(x)), "right")
    root = np.linalg.cholesky(metric)
    poly, low, high = np.zeros((len(x), 9, v.shape[1])), np.zeros_like(v), np.zeros_like(v)
    use = np.unique(c)
    everywhere(lambda part: quadratic(use[part]), len(use), chunk)
    room = 1.5 * (high - low)                                                  # a quadratic may go on to the end of its reach as a straight line would, but not run away

    def blend(part):
        at = order[part]
        p, h = foot[at], home[at]
        many = end[h] - begin[h]
        k = begin[h][:, None] + np.arange(many.max())
        i = np.where(k < end[h][:, None], c[np.minimum(k, len(c) - 1)], -1)
        d = np.einsum("ija,ijab->ijb", p[:, None] - x[i], root[i])
        weight = np.maximum(1 - (d ** 2).sum(2) / _REACH ** 2, 0) ** 3 * (i >= 0)
        for j in range(plane.shape[1]):                                        # a cell does not reach through its own wall
            g = plane[i, j]
            behind = np.einsum("ia,ija->ij", p, g[:, :, :3]) - g[:, :, 3]
            weight *= np.where(g[:, :, 4] > 0, np.maximum(1 - np.maximum(behind, 0) / np.maximum(g[:, :, 4], 1e-300), 0) ** 2, 1)
        weight += 1e-9 * (i == h[:, None])                                     # the corner of an odd cell: its own quadratic
        some = np.argsort(-weight, 1)[:, :(weight > 0).sum(1).max()]           # only what counts
        i, weight, d = np.take_along_axis(i, some, 1), np.take_along_axis(weight, some, 1), np.take_along_axis(d, some[..., None], 1)
        f = np.clip(v[i] + np.einsum("ijk,ijkl->ijl", powers(d), poly[i]), (low - room)[i], (high + room)[i])
        out[at] = np.einsum("ij,ijl->il", weight, f) / weight.sum(1)[:, None]

    everywhere(blend, len(points), chunk)
    out = out.reshape(len(points), *q.shape[1:])
    if solid:
        return out, deep
    out[deep > 1e-9 * np.ptp(x)] = np.nan
    return out


def cut(mesh, q, points, triangles):
    """values on a sheet of triangles, with the solids cut out along the wall itself, not along the triangles"""
    v, depth = sample(mesh, q, points, solid=True)
    flat = v.reshape(len(v), -1)
    P, V = np.asarray(points, float)[triangles], flat[triangles]
    s = np.maximum(depth, -1e3 * np.ptp(points))[triangles]
    inside = s > 0
    count = inside.sum(1)
    keepP, keepV = [P[count == 0]], [V[count == 0]]
    for many in (1, 2):
        i = np.flatnonzero(count == many)
        lone = np.where(many == 1, inside[i].argmax(1), (~inside[i]).argmax(1))
        o = (lone[:, None] + np.arange(3)) % 3
        t, a, b = np.take_along_axis(s[i], o, 1), np.take_along_axis(P[i], o[:, :, None], 1), np.take_along_axis(V[i], o[:, :, None], 1)
        r = [(t[:, 0] / (t[:, 0] - t[:, k]))[:, None] for k in (1, 2)]
        p, w = [a[:, 0] + r[k] * (a[:, k + 1] - a[:, 0]) for k in (0, 1)], [b[:, 0] + r[k] * (b[:, k + 1] - b[:, 0]) for k in (0, 1)]
        if many == 1:
            keepP += [np.stack([p[0], a[:, 1], a[:, 2]], 1), np.stack([p[0], a[:, 2], p[1]], 1)]
            keepV += [np.stack([w[0], b[:, 1], b[:, 2]], 1), np.stack([w[0], b[:, 2], w[1]], 1)]
        else:
            keepP.append(np.stack([a[:, 0], p[0], p[1]], 1))
            keepV.append(np.stack([b[:, 0], w[0], w[1]], 1))
    P, V = np.concatenate(keepP).reshape(-1, 3), np.concatenate(keepV).reshape(-1, flat.shape[1])
    _, first, back = np.unique(np.round(P / np.ptp(P) * 1e8), axis=0, return_index=True, return_inverse=True)
    return P[first], back.reshape(-1, 3), V[first].reshape(len(first), *v.shape[1:])


def outline(mesh, place, a, b, step, levels=5):
    """the walls in a plane as closed lines, solid on the left. place(u, v) gives the points of the plane; a, b: its range; step: the first grid, halved `levels` times where a wall is near"""
    fine = 2 ** levels
    s = step / fine
    n, m = (int(np.ceil((r[1] - r[0]) / step)) + 4 for r in (a, b))            # two steps wider than the picture on every side
    I, J = (g.ravel() * fine for g in np.meshgrid(np.arange(n), np.arange(m), indexing="ij"))
    corner = np.array([(0, 0), (1, 0), (1, 1), (0, 1)])
    for level in range(levels + 1):
        w = fine >> level
        c = np.stack([I, J], 1)[:, None] + corner * w
        key, back = np.unique(c[..., 0] * (m * fine + 1) + c[..., 1], return_inverse=True)
        i, j = np.divmod(key, m * fine + 1)
        p = place(a[0] + i * s - 2 * step, b[0] + j * s - 2 * step)
        away, depth = sample(mesh, mesh["dist"], p, solid=True, find=True)
        depth = np.where(depth > 0, depth, -np.maximum(np.minimum(-depth, 0.3 * away), 1e-9 * s))   # a cell that touches no wall: its centre is this far from one, its near side less
        depth[(i == 0) | (j == 0) | (i == n * fine) | (j == m * fine)] = -s     # lines close outside the picture
        d = depth[back.reshape(-1, 4)]
        if level < levels:
            near = ((d > 0).any(1) & (d <= 0).any(1)) | (abs(d).min(1) < 1.5 * w * s)
            half = w // 2
            I, J = (np.concatenate([k[near] + e * half for e in o]) for k, o in ((I, (0, 1, 1, 0)), (J, (0, 0, 1, 1))))
    d = np.clip(d, -2 * s, 2 * s)
    start, end = [], []
    for t in ((0, 1, 2), (0, 2, 3)):                                           # both triangles of a square: at most one piece of wall in each
        e, q = d[:, t], c[:, t].astype(float)
        inside = e > 0
        for lone in range(3):
            o = [lone, (lone + 1) % 3, (lone + 2) % 3]
            for many in (1, 2):
                k = (inside.sum(1) == many) & (inside[:, lone] == (many == 1))
                x0, x1, x2 = (q[k][:, h] for h in o)
                e0, e1, e2 = (e[k][:, h][:, None] for h in o)
                f, g = x0 + e0 / (e0 - e1) * (x1 - x0), x0 + e0 / (e0 - e2) * (x2 - x0)
                start.append(f if many == 1 else g)
                end.append(g if many == 1 else f)
    start, end = np.concatenate(start), np.concatenate(end)
    if not len(start):
        return []
    _, name = np.unique(np.round(np.r_[start, end] * 1e5).astype(np.int64), axis=0, return_inverse=True)
    first, last = name.ravel()[:len(start)], name.ravel()[len(start):]
    follow = {}
    for k in np.flatnonzero(first != last):
        follow.setdefault(int(first[k]), []).append(k)
    lines = []
    while follow:
        at, line = next(iter(follow)), []
        while at in follow:
            k = follow[at].pop()
            if not follow[at]:
                del follow[at]
            line.append(start[k])
            at = int(last[k])
        if len(line) > 2:
            lines.append(np.array(line) * s + [a[0] - 2 * step, b[0] - 2 * step])
    return lines


def _range(x, y, z):
    """the two directions of a cut with their ranges, and a function that gives its points in space"""
    axes = [np.atleast_1d(np.asarray(a, float)) for a in (x, y, z)]
    i, j = (k for k in range(3) if len(axes[k]) == 2)

    def place(u, w):
        p = np.empty((len(u), 3))
        p[:, 3 - i - j], p[:, i], p[:, j] = axes[3 - i - j][0], u, w
        return p

    return i, j, axes[i], axes[j], place


def part(mesh, x, y, z):
    """Only the cells that a cut needs, as a mesh of its own: a few MB instead of the whole. Its ["cells"] says which they are.

    small = part(mesh, (0, 9), 0.5, (-3, 3)); ovmesh3d.save("cut.mesh", small)     once for a mesh
    np.savez_compressed("cut_a10.npz", q=q[small["cells"]].astype(np.float32))      for every flow condition
    figure("cut_a10", small, that q, ...)                                          whenever wanted, also of a smaller range"""
    i, j, a, b, place = _range(x, y, z)
    r = 0.01 * (a[1] - a[0])                                                   # a little more: the outline looks beyond the picture
    small, keep = _around(mesh, place(*(g.ravel() for g in np.meshgrid(np.linspace(a[0] - r, a[1] + r, 5), np.linspace(b[0] - r, b[1] + r, 4)))))
    n = int(keep.sum())
    return small | {"vol": mesh["vol"][keep], "corners": mesh["corners"][keep], "members": np.arange(n, dtype=np.int32), "group": (np.arange(n) // 8).astype(np.int32), "cells": np.flatnonzero(keep).astype(np.int32)}


def _colours(values, name, low, high):
    """without steps: the scale is interpolated, not looked up in 256 colours, and the rounding to 8 bits is spread as noise too fine to see"""
    import matplotlib

    scale = matplotlib.colormaps[name]
    scale = scale(np.arange(scale.N))[:, :3]
    t = np.clip((values - low) / (high - low), 0, 1) * (len(scale) - 1)
    rgb = np.stack([np.interp(t, np.arange(len(scale)), scale[:, k]) for k in range(3)], -1) * 255
    r = np.random.default_rng(0)
    return np.clip(np.round(rgb + r.random(rgb.shape) - r.random(rgb.shape)), 0, 255).astype(np.uint8)


def figure(path, mesh, q, x, y, z, panels, width=180, dpi=600, labels=("x (mm)", "y (mm)", "z (mm)"), shift=(0, 0, 0)):
    """A cut through the flow for a paper. Two of x, y, z are (from, to), the third is a number. One panel: (column of q, title, colour scale, low, high); low or high None: as far as the picture goes.

    path.pdf has the walls and the text as vectors: sharp at any size. path.png is the same at `dpi`. width in mm; `shift` is taken off the axis labels."""
    import matplotlib
    from matplotlib.figure import Figure
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path

    v = np.asarray(q, float).reshape(len(mesh["x"]), -1)
    i, j, a, b, place = _range(x, y, z)
    left, gap, right, top, low = 16, 17, 14, 8, 11                              # mm around the panels
    wide = (width - left - right - gap * (len(panels) - 1)) / len(panels)
    tall = wide * (b[1] - b[0]) / (a[1] - a[0])
    height = tall + top + low
    nx, ny = round(wide / 25.4 * dpi), round(tall / 25.4 * dpi)
    U, W = np.meshgrid(a[0] + (np.arange(nx) + .5) / nx * (a[1] - a[0]), b[0] + (np.arange(ny) + .5) / ny * (b[1] - b[0]))
    r = 8 * (a[1] - a[0]) / nx                                                 # once here, not in every call: the outline looks a little beyond the picture
    mesh, kept = _around(mesh, place(*(g.ravel() for g in np.meshgrid(np.linspace(a[0] - 2 * r, a[1] + 2 * r, 5), np.linspace(b[0] - 2 * r, b[1] + 2 * r, 4)))))
    v = v[kept]
    values = sample(mesh, v[:, [p[0] for p in panels]], place(U.ravel(), W.ravel()), solid=True)[0].reshape(ny, nx, -1)
    panels = [(c, t, e, values[..., k].min() if lo is None else lo, values[..., k].max() if hi is None else hi) for k, (c, t, e, lo, hi) in enumerate(panels)]
    walls = outline(mesh, place, a, b, 4 * (a[1] - a[0]) / nx)
    with matplotlib.rc_context({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 8, "pdf.fonttype": 42, "axes.linewidth": .5, "xtick.major.width": .5, "ytick.major.width": .5}):
        f = Figure((width / 25.4, height / 25.4), facecolor="white")
        for k, (_, title, scale, lo, hi) in enumerate(panels):
            x0 = left + k * (wide + gap)
            ax = f.add_axes([x0 / width, low / height, wide / width, tall / height])
            box = (a[0] - shift[i], a[1] - shift[i], b[0] - shift[j], b[1] - shift[j])
            ax.imshow(_colours(values[..., k], scale, lo, hi), extent=box, origin="lower", interpolation="none", aspect="auto")
            if walls:
                loops = [Path(np.r_[w, w[:1]] - [shift[i], shift[j]], [Path.MOVETO] + [Path.LINETO] * (len(w) - 1) + [Path.CLOSEPOLY]) for w in walls]
                ax.add_patch(PathPatch(Path.make_compound_path(*loops), facecolor="#3a3a3a", edgecolor="none"))
            ax.set(xlim=box[:2], ylim=box[2:], xlabel=labels[i])
            ax.set_title(title, loc="left", fontsize=8)
            if k:
                ax.set_yticklabels([])
            else:
                ax.set_ylabel(labels[j])
            c = f.add_axes([(x0 + wide + 2) / width, low / height, 2.5 / width, tall / height])
            c.imshow(_colours(np.linspace(lo, hi, 2 * ny)[:, None] * np.ones(60), scale, lo, hi), extent=(0, 1, lo, hi), origin="lower", interpolation="none", aspect="auto")
            c.set_xticks([])
            c.yaxis.tick_right()
        path = str(path).removesuffix(".pdf").removesuffix(".png")
        f.savefig(path + ".pdf", dpi=dpi)
        f.savefig(path + ".png", dpi=dpi)
    return walls
