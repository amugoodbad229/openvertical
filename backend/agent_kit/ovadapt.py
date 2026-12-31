"""Goal-oriented mesh refinement for ovrans: cells are split where they spoil the force most.

    tree = ovadapt.Tree(points, blocks, bounds, walls=["wing"], monitor=["wing"])
    mesh = tree.mesh()                             # what ovrans.GPU / ovrans.solve take
    ... solve -> gpu, q ...
    share, total = ovadjoint.Adjoint(gpu).error([0, 0, 1])     # total: how much the force is still going to change
    mesh, old = tree.adapt(ovadapt.mark(mesh, share, tree, grow=1.6)); q = q[old]

A marked tetrahedron, wedge or hexahedron is cut into one hexahedron per corner (4, 6 or 8), any number of times.
A larger neighbour keeps its shape and simply gets more faces, so every cell stays closed exactly. Thin wall layers are
split as whole stacks, from the wall to where the cells are no longer flat.
Marking by the size of flow features was tried first and lost to a hand-made mesh; it also fails in the comparison of
Michal et al., AIAA J. 2021, doi 10.2514/1.J060088. A fixed share of cells per round follows Wege et al., arXiv 2605.05234.
shortcut: new wall points lie on the facets of the first mesh; a subclass can put them on the true surface (_mean, _place).
"""
import numpy as np

if __package__:
    from . import ovmesh3d
else:
    import ovmesh3d

# corners of every face, turning outward
FACES = {
    "tetra": [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
    "wedge": [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],
    "hexahedron": [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
}
# right-handed neighbours of every corner
CORNERS = {
    "tetra": [(1, 2, 3), (2, 0, 3), (0, 1, 3), (1, 0, 2)],
    "wedge": [(1, 2, 3), (2, 0, 4), (0, 1, 5), (5, 4, 0), (3, 5, 1), (4, 3, 2)],
    "hexahedron": [(1, 3, 4), (2, 0, 5), (3, 1, 6), (0, 2, 7), (7, 5, 0), (4, 6, 1), (5, 7, 2), (6, 4, 3)],
}
SIZE = {4: "tetra", 6: "wedge", 8: "hexahedron"}
MIRROR = {4: [0, 2, 1, 3], 6: [0, 2, 1, 3, 5, 4], 8: [0, 3, 2, 1, 4, 7, 6, 5]}


def _hash(face):
    """one number per set of corners (padded with -1)"""
    s = np.sort(face, axis=1).astype(np.uint64)
    h = np.zeros(len(s), np.uint64)
    for c in s.T:
        h = (h ^ (c + np.uint64(0x9E3779B97F4A7C15))) * np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(29)
    return h


class _Book:
    """sorted key -> row of values, grows with every refinement"""

    def __init__(self, width):
        self.key, self.val = np.empty(0, np.uint64), np.empty((0, width), np.int32)

    def find(self, key):
        i = np.minimum(np.searchsorted(self.key, key), max(len(self.key) - 1, 0))
        return i, (self.key[i] == key) if len(self.key) else np.zeros(len(key), bool)

    def add(self, key, val):
        key = np.r_[self.key, key]
        o = np.argsort(key, kind="stable")
        self.key, self.val = key[o], np.concatenate([self.val, val])[o]


class Folded(ValueError):
    def __init__(self, cells, beside):
        super().__init__(f"{len(cells)} cells are too thin for the bend of a smaller neighbour")
        self.cells, self.beside = cells, beside


class Tree:
    def __init__(self, points, blocks, bounds, walls, monitor, symmetry=(), far=("far",), group=None):
        """group: optional number of the merged cell each element belongs to (several elements = one cell)"""
        self.points = np.asarray(points, float)
        self.cells = np.concatenate([self._pad(e, 8) for _, e in blocks])
        self.kind = np.concatenate([np.full(len(e), np.asarray(e).shape[1], np.uint8) for _, e in blocks])
        if not set(np.unique(self.kind)) <= set(SIZE):
            raise ValueError("Tetrahedra, wedges and hexahedra only")
        n = len(self.cells)
        self.level = np.zeros(n, np.int8)
        self.group = np.arange(n) if group is None else np.unique(group, return_inverse=True)[1].reshape(-1)
        code = lambda k: (-3 if k in monitor else -2) if k in walls else -4 if k in symmetry else -1
        if set(bounds) != set(walls) | set(symmetry) | set(far):
            raise ValueError(f"Each patch needs one type: {list(bounds)}")
        rows = [(code(k), self._pad(a, 4)) for k, v in bounds.items() for a in v]
        self.edge = np.concatenate([a for _, a in rows])
        self.code = np.concatenate([np.full(len(a), c, np.int32) for c, a in rows])
        self.mids, self.centres, self.parts = _Book(1), _Book(1), _Book(16)
        for n, name in SIZE.items():                                                              # corners of all faces run outward from here on
            sel = np.flatnonzero(self.kind == n)
            c = self.cells[sel, :n]
            x = self._place()[c]
            x = x - x.mean(1, keepdims=True)
            v = sum(np.einsum("ij,ij->i", x[:, q].mean(1), np.cross(x[:, q[2]] - x[:, q[0]], x[:, q[-1]] - x[:, q[1]])) for q in FACES[name])
            left = v < 0
            if len(sel):
                self.cells[sel[left], :n] = c[left][:, MIRROR[n]]

    @staticmethod
    def _pad(a, n):
        a = np.asarray(a, np.int32)
        return np.c_[a, np.full((len(a), n - a.shape[1]), -1, np.int32)]

    def _place(self):
        """where the points are; a subclass may keep other coordinates in points (surface or mesh numbers)"""
        return self.points

    def _new(self, book, key, xyz):
        """numbers of the points with these keys; unknown ones are created"""
        u, first, inv = np.unique(key, return_index=True, return_inverse=True)
        i, known = book.find(u)
        out = np.empty(len(u), np.int32)
        out[known] = book.val[i[known], 0]
        fresh = np.flatnonzero(~known)
        out[fresh] = len(self.points) + np.arange(len(fresh))
        self.points = np.concatenate([self.points, xyz(first[fresh])])
        book.add(u[fresh], out[fresh, None])
        return out[inv.reshape(-1)]

    def _mean(self, corners):
        return self.points[corners].mean(1)

    def refine(self, marked):
        """split the marked cells (numbers of mesh()); returns for every new cell the old one it came from"""
        flag = np.zeros(self.group.max() + 1, bool)
        flag[marked] = True
        hit, size = flag[self.group], np.bincount(self.group)[self.group]
        old_group = self.group.copy()
        self.group = np.where(hit & (size > 1), self.group.max() + 1 + np.arange(len(hit)), self.group)   # merged cells first fall apart
        go = np.flatnonzero(hit & (size == 1))
        new, parent = [], []
        for n, name in SIZE.items():
            sel = go[self.kind[go] == n]
            if not len(sel):
                continue
            c, faces = self.cells[sel, :n], FACES[name]
            pts = self._mean
            m = {}
            pairs = sorted({tuple(sorted((a, b))) for a, t in enumerate(CORNERS[name]) for b in t})
            e = np.concatenate([c[:, p] for p in pairs])
            ids = self._new(self.mids, _hash(e), lambda i: pts(e[i])).reshape(len(pairs), -1)
            for p, i in zip(pairs, ids):
                m[p] = m[p[::-1]] = i
            f = np.concatenate([self._pad(c[:, q], 4) for q in faces])
            fk, tri = _hash(f), f[:, 3] < 0
            def centre(i):
                return np.where(tri[i][:, None], pts(f[i, :3]), pts(f[i]))
            mid = self._new(self.centres, fk, centre).reshape(len(faces), -1)
            quads = np.full((len(faces), len(sel), 4, 4), -1, np.int32)
            for a, q in enumerate(faces):
                for b in range(len(q)):
                    quads[a, :, b] = np.stack([c[:, q[b]], m[q[b], q[(b + 1) % len(q)]], mid[a], m[q[b - 1], q[b]]], 1)
            u, first = np.unique(fk, return_index=True)
            fresh = ~self.parts.find(u)[1]
            self.parts.add(u[fresh], quads.reshape(-1, 16)[first[fresh]])
            heart = len(self.points) + np.arange(len(sel), dtype=np.int32)
            self.points = np.concatenate([self.points, pts(c)])
            face = lambda *v: mid[next(i for i, q in enumerate(faces) if set(v) <= set(q))]
            for a, (r, s, t) in enumerate(CORNERS[name]):
                new.append(np.stack([c[:, a], m[a, r], face(a, r, s), m[a, s], m[a, t], face(a, r, t), heart, face(a, s, t)], 1))
                parent.append(sel)
        keep = np.ones(len(self.cells), bool)
        keep[go] = False
        src = np.r_[np.flatnonzero(keep), np.concatenate(parent)] if new else np.flatnonzero(keep)
        k = int(keep.sum())
        lev = self.level[src]
        lev[k:] += 1
        grp = self.group[src]
        grp[k:] = self.group.max() + 1 + np.arange(len(src) - k)
        self.cells = np.concatenate([self.cells[keep]] + new)
        self.kind = np.r_[self.kind[keep], np.full(len(src) - k, 8, np.uint8)]
        self.level = lev
        uniq, first, inv = np.unique(grp, return_index=True, return_inverse=True)
        self.group = inv.reshape(-1)
        return old_group[src[first]]

    def adapt(self, marked, most=4):
        """split the marked cells, and any that cannot follow a neighbour's bend; returns the mesh and the old cell of each new one

        The few that still cannot are merged with the neighbour across their largest face."""
        old = self.refine(marked)
        for _ in range(most):
            try:
                return self.mesh(), old
            except Folded as e:
                old = old[self.refine(e.cells)]
        for _ in range(most):
            try:
                return self.mesh(), old
            except Folded as e:
                to = np.arange(len(old))
                for a, b in zip(e.cells, e.beside):                                               # a neighbour may be folded itself
                    to[to == to[a]] = to[b]
                left, self.group = np.unique(to[self.group], return_inverse=True)
                old = old[left]
        return self.mesh(), old

    def _pairs(self):
        """all faces with the two sides they belong to; a face of a large cell is replaced by the parts its neighbours use"""
        face, own = [self.edge], [self.code]
        for n, name in SIZE.items():
            sel = np.flatnonzero(self.kind == n).astype(np.int32)
            for q in FACES[name] if len(sel) else ():
                face.append(self._pad(self.cells[np.ix_(sel, q)], 4))
                own.append(sel)
        face, own = np.concatenate(face), np.concatenate(own)
        done = []
        while len(face):
            key = _hash(face)
            o = np.argsort(key, kind="stable")
            k = key[o]
            same = np.flatnonzero(k[1:] == k[:-1])
            if np.any(same[1:] == same[:-1] + 1):
                raise ValueError("A face belongs to more than two cells")
            a, b = o[same], o[same + 1]
            a, b = np.where(own[a] > own[b], a, b), np.where(own[a] > own[b], b, a)               # as seen from the cell with the higher number
            done.append((face[a], own[a], own[b]))
            one = np.ones(len(face), bool)
            one[a] = one[b] = False
            one = np.flatnonzero(one)
            i, known = self.parts.find(key[one])
            if len(one) and not known.any():
                raise ValueError(f"{len(one)} faces have no neighbour and no boundary patch")
            part, big = self.parts.val[i[known]].reshape(-1, 4, 4), face[one[known]]
            at = (big == part[:, :1, 0]).argmax(1)
            turned = big[np.arange(len(big)), (at + 1) % (3 + (big[:, 3] >= 0))] != part[:, 1, 0]
            part[turned] = part[turned][:, :, [0, 3, 2, 1]]
            part = part.reshape(-1, 4)                                                            # small faces wait for the parts of the large one
            real = part[:, 0] >= 0
            face, own = np.concatenate([face[one[~known]], part[real]]), np.r_[own[one[~known]], np.repeat(own[one[known]], 4)[real]]
        return [np.concatenate(x) for x in zip(*done)]

    def _bend(self, f, area, mid):
        """faces whose edges are split by a smaller neighbour follow the new points, so cells close on curved walls too"""
        P, n = self._place(), 3 + (f[:, 3] >= 0)
        who = np.repeat(np.arange(len(f)), n)
        k = np.arange(len(who)) - np.repeat(np.cumsum(n) - n, n)
        e = np.c_[f[who, k], f[who, (k + 1) % n[who]]]
        split = np.unique(who[self.mids.find(_hash(e))[1]])
        use = np.isin(who, split)
        who, e = np.searchsorted(split, who[use]), e[use]
        o = mid[split]
        A, done = np.zeros((len(split), 3)), []
        while len(e):
            i, known = self.mids.find(_hash(e))
            a, b, w = P[e[~known, 0]], P[e[~known, 1]], who[~known]
            t = np.cross(a - o[w], b - o[w]) / 2
            done.append((w, t, (a + b + o[w]) / 3))
            for x in range(3):
                A[:, x] += np.bincount(w, t[:, x], len(split))
            m = self.mids.val[i[known], 0]
            who, e = np.r_[who[known], who[known]], np.concatenate([np.c_[e[known, 0], m], np.c_[m, e[known, 1]]])
        w, t, c = (np.concatenate(x) for x in zip(*done)) if done else (who, A[:0], A[:0])
        m = np.einsum("ij,ij->i", t, A[w])                                                         # signed: a bent strip may miss its own centre
        for x in range(3):
            mid[split, x] = np.bincount(w, m * c[:, x], len(split)) / np.bincount(w, m, len(split))
        area[split] = A
        return split

    def mesh(self):
        P = self._place()
        f, i, j = self._pairs()
        if np.any(i < 0):
            raise ValueError("Boundary face without a cell")
        tri = f[:, 3] < 0
        a, b, c, d = (P[v] for v in f.T)
        d = np.where(tri[:, None], c, d)
        area = np.cross(c - a, d - b) / 2
        mid = np.where(tri[:, None], (a + b + c) / 3, (a + b + c + d) / 4)
        del a, b, c, d
        split = self._bend(f, area, mid)
        n = len(self.cells)
        s, both = np.linalg.norm(area, axis=1), j >= 0
        who, s, m = np.r_[i, j[both]], np.r_[s, s[both]], np.concatenate([mid, mid[both]])
        inside = np.stack([np.bincount(who, s * m[:, x], n) for x in range(3)], 1) / np.bincount(who, s, n)[:, None]
        k = self.kind[:, None] > np.arange(8)
        heart = np.stack([np.where(k, P[self.cells, x], 0).sum(1) for x in range(3)], 1) / self.kind[:, None]
        bent = np.unique(np.r_[i[split], j[split]])                                               # their corners say little about their middle
        bent = bent[bent >= 0]
        heart[bent] = inside[bent]
        del who, s, m, both, k, inside
        inner = j >= 0
        vol, fold = np.zeros(n), np.zeros(n, bool)
        for who, s in ((i, 1.0), (j[inner], -1.0)):
            A, m = (area, mid) if s > 0 else (area[inner], mid[inner])
            v = s * np.einsum("ij,ij->i", A, m - heart[who]) / 3
            fold[who[~(v > 0)]] = True
            vol += np.bincount(who, v, n)
        # merged cells
        g, N = self.group, self.group.max() + 1
        fold &= np.bincount(g, minlength=N)[g] == 1                                               # a merged cell only needs a positive volume
        fold |= (np.bincount(g, vol, N) <= 0)[g]
        if fold.any():
            s = np.linalg.norm(area, axis=1)
            a, b, s = np.r_[i[inner], j[inner]], np.r_[j[inner], i[inner]], np.r_[s[inner], s[inner]]
            use = fold[a] & (g[a] != g[b])
            a, b = a[use], b[use]
            o = np.lexsort((-s[use], g[a]))
            cells, first = np.unique(g[a[o]], return_index=True)
            raise Folded(cells, g[b[o[first]]])
        cen = np.stack([np.bincount(g, vol * heart[:, x], N) for x in range(3)], 1)              # corner means as in ovmesh3d: true centroids never settled
        vol = np.bincount(g, vol, N)
        cen /= vol[:, None]
        i, j = g[i], np.where(inner, g[np.maximum(j, 0)], j)
        use = i != j
        i, j, area, mid, f = i[use], j[use], area[use], mid[use], f[use]
        inner = j >= 0
        wall = (j == -2) | (j == -3)
        tris = np.concatenate([f[wall, :3], f[wall & (f[:, 3] >= 0)][:, [0, 2, 3]]])
        mag = np.linalg.norm(area, axis=1)
        merged = np.bincount(g, minlength=N) > 1
        many = inner & merged[i] & merged[np.maximum(j, 0)]                                       # one face between two merged cells
        if many.any():
            m = np.flatnonzero(many)
            sw = i[m] > j[m]
            lo, hi, A = np.where(sw, j[m], i[m]), np.where(sw, i[m], j[m]), area[m] * np.where(sw, -1, 1)[:, None]
            o = np.lexsort((hi, lo))
            s = np.flatnonzero(np.r_[True, (np.diff(lo[o]) != 0) | (np.diff(hi[o]) != 0)])
            w = np.maximum(mag[m][o], 1e-300)
            M = np.add.reduceat(mid[m][o] * w[:, None], s) / np.add.reduceat(w, s)[:, None]
            r = np.flatnonzero(~many)
            i, j = np.r_[lo[o][s], i[r]], np.r_[hi[o][s], j[r]]
            area, mid = np.concatenate([np.add.reduceat(A[o], s), area[r]]), np.concatenate([M, mid[r]])
            mag, inner = np.linalg.norm(area, axis=1), j >= 0
        ok = mag > 1e-12 * vol.min() ** (2 / 3)
        i, j, area, mid, inner = i[ok], j[ok], area[ok], mid[ok], inner[ok]
        # both directions, ordered by cell
        I, J = np.r_[i, j[inner]], np.r_[j, i[inner]]
        area, mid = np.concatenate([area, -area[inner]]), np.concatenate([mid, mid[inner]])
        o = np.argsort(I, kind="stable")
        I, J, area, mid = I[o], J[o], area[o], mid[o]
        mag = np.linalg.norm(area, axis=1)
        close = np.linalg.norm([np.bincount(I, area[:, x], N) for x in range(3)], axis=0)
        if not (close < 1e-8 * np.bincount(I, mag, N)).all():
            raise ValueError("Cell faces do not close")
        inner = J >= 0
        unit, off = area / mag[:, None], mid - cen[I]
        gap = np.einsum("ij,ij->i", unit, off)
        delta = off.copy()
        delta[inner] = cen[J[inner]] - cen[I[inner]]
        dn = np.einsum("ij,ij->i", delta, unit)
        high = vol[I] / mag                                                                       # height of the cell above this face
        wide = np.where(inner, (high + vol[np.maximum(J, 0)] / mag) / 2, high / 2)
        self.poor = int(np.sum((gap < 0.1 * high) | (dn < 0.2 * wide)))                           # strongly skewed faces, bounded below
        gap, dn = np.maximum(gap, 0.1 * high), np.maximum(dn, 0.2 * wide)
        skew = np.zeros_like(off)
        skew[inner] = mid[inner] - 0.5 * (cen[I[inner]] + cen[J[inner]])
        dist = self._distance(cen, P[tris])
        w = (J == -2) | (J == -3)
        np.minimum.at(dist, I[w], gap[w])
        order = np.argsort(self._curve(cen), kind="stable").astype(np.int32)
        groups = np.empty(N, np.int32)
        groups[order] = np.arange(N) // 8
        self.cell_level = np.zeros(N, np.int8)
        self.cell_level[g] = self.level
        return {
            "x": cen, "corners": np.full(N, 8, np.uint8), "vol": vol, "dist": dist,
            "ptr": np.r_[0, np.bincount(I, minlength=N).cumsum()].astype(np.int32), "nb": J.astype(np.int32),
            "normal": np.c_[unit, mag], "delta": np.c_[delta, dn], "skew": np.c_[skew, gap].astype(np.float32),
            "group": groups, "members": order, "exact": True,                                      # full second order across 2:1 faces
        }

    @staticmethod
    def _distance(x, tris):
        """exact close to the walls, to the nearest facet centre further away"""
        if not len(tris):
            return np.ones(len(x))
        from scipy.spatial import cKDTree

        centre = tris.mean(1)
        d, i = cKDTree(centre).query(x, workers=-1)
        near = np.flatnonzero(d < 6 * np.linalg.norm(tris - centre[:, None], axis=2).max(1)[i])
        d[near] = ovmesh3d._distance(x[near], tris)
        return np.maximum(d, 1e-9 * np.ptp(x, axis=0).max())

    @staticmethod
    def _curve(x):
        r = ((x - x.min(0)) / np.maximum(np.ptp(x, axis=0), 1e-20) * 1023).astype(np.int64)
        return sum(((r[:, a] >> b) & 1) << (3 * b + a) for b in range(10) for a in range(3))


def stacks(mesh):
    """number of the wall-normal stack each cell belongs to; flat cells are joined across their large faces"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(mesh["vol"])
    own = np.repeat(np.arange(n), np.diff(mesh["ptr"]))
    nb, A = mesh["nb"], mesh["normal"]
    flat = np.sqrt(A[:, 3]) > 3 * mesh["delta"][:, 3]
    f = np.flatnonzero(flat)
    first = f[np.unique(own[f], return_index=True)[1]]
    axis = np.zeros((n, 3))
    axis[own[first]] = A[first, :3]
    along = np.abs(np.einsum("ij,ij->i", A[f, :3], axis[own[f]]))
    needle = np.zeros(n, bool)
    needle[own[f[along < 0.7]]] = True                                                            # thin in two directions: a long cell, no layer
    f = f[(nb[f] >= 0) & ~needle[own[f]]]
    f = f[~needle[nb[f]]]
    return connected_components(coo_matrix((np.ones(len(f), bool), (own[f], nb[f])), (n, n)), directed=False)[1]


def mark(mesh, share, tree, grow=1.6, levels=2):
    """cells to split: the largest error shares per added cell until the mesh would have grow x the present cells.

    share: error of each cell (ovadjoint); levels: how often a cell of the first mesh may be split
    """
    n = len(mesh["vol"])
    own = np.repeat(np.arange(n), np.diff(mesh["ptr"]))
    f = np.flatnonzero(mesh["nb"] >= 0)
    i, j = own[f], mesh["nb"][f]
    size = np.bincount(tree.group, minlength=n)
    free = (size > 1) | (tree.cell_level < levels)
    cost = np.where(size > 1, size - 1, 7) * free
    s = stacks(mesh)
    gain, price = np.bincount(s, np.abs(share) * free), np.bincount(s, cost)
    o = np.argsort(-gain / np.maximum(price, 1), kind="stable")

    def pick(k):
        """the k worst stacks and whatever they need so that neighbours differ by one level at most"""
        take = np.zeros(len(gain), bool)
        take[o[:k]] = True
        while True:
            flag = take[s] & free
            want = tree.cell_level + (flag & (size == 1))
            low = np.unique(s[j[(want[i] > want[j] + 1) & free[j]]])
            if take[low].all():
                return flag
            take[low] = True

    lo, hi = 0, int((gain > 0).sum())
    while hi - lo > max(1, len(gain) // 2000):
        k = (lo + hi) // 2
        lo, hi = (k, hi) if cost[pick(k)].sum() <= (grow - 1) * n else (lo, k)
    return np.flatnonzero(pick(max(lo, 1)))
