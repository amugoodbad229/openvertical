"""Finer Gmsh mesh where it is needed, without a new one: long edges are cut in half, longest first (Rivara 1997).

    mesh, state, rows = study(points, blocks, bounds, case, drag, walls=["wing"], flat=["side"], onto=onto_cad(faces))

Tetrahedra, wedges and pyramids. Edges that face each other in a wedge are cut together, so wall layers stay whole columns
and nothing hangs. New wall points go to `onto(points)`, the column above follows. The flow at a new point is the mean of both ends.
Where to cut comes from the error each cell adds to one force (ovadjoint).
"""
import numpy as np

if __package__:
    from . import ovadjoint, ovdual, ovrans
else:
    import ovadjoint
    import ovdual
    import ovrans

TET = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
PYRAMID = np.array([(0, 1), (1, 2), (3, 2), (0, 3), (0, 4), (1, 4), (2, 4), (3, 4)])
WEDGE = np.array([(0, 1), (1, 2), (0, 2), (3, 4), (4, 5), (3, 5)])


def _bundles(low, high, n):
    """one number for all edges that face each other through a column of wedges"""
    root = np.arange(n)
    while True:
        a, b = root[low], root[high]
        if (a == b).all():
            return root
        np.minimum.at(root, np.maximum(a, b), np.minimum(a, b))
        while (root[root] != root).any():
            root = root[root]


def columns(wedges, n):
    """points above each other in the wall layers (and in layers along a wake) share a number"""
    return np.unique(_bundles(wedges[:, :3].ravel(), wedges[:, 3:].ravel(), n), return_inverse=True)[1]


def _cut(elem, a, b, m, rows):
    """every row in two: once with the middle in place of b, once in place of a"""
    one, two = elem[rows].copy(), elem[rows].copy()
    k = np.arange(len(rows))
    for i, j, c in zip(a, b, m):
        one[k, j], two[k, i] = c, c
    keep = np.ones(len(elem), bool)
    keep[rows] = False
    return np.concatenate([elem[keep], one, two])


def volume(P, elem):
    x = P[elem]
    det = lambda a, b, c, d: np.einsum("ij,ij->i", np.cross(x[:, b] - x[:, a], x[:, c] - x[:, a]), x[:, d] - x[:, a]) / 6
    if elem.shape[1] == 5:
        return det(0, 1, 2, 4) + det(0, 2, 3, 4)
    return det(0, 1, 2, 3) if elem.shape[1] == 4 else det(0, 1, 2, 3) + det(1, 2, 3, 4) + det(2, 3, 4, 5)


def split(points, blocks, bounds, size, fields=None, onto=None, walls=(), flat=(), longest=1.4, most=200, limit=None):
    """cut until no edge is longer than 1.4 of the size wanted at its ends, or until there are `limit` points"""
    P, H = np.asarray(points, float), np.asarray(size, float)
    Q = np.zeros((len(P), 0)) if fields is None else np.asarray(fields, float)
    if {k for k, _ in blocks} - {"tetra", "wedge", "pyramid"}:
        raise ValueError("Only tetrahedra, wedges and pyramids can be split")
    join = lambda kind, n: np.concatenate([np.asarray(e) for k, e in blocks if k == kind] + [np.empty((0, n), int)]).astype(np.int64)
    T, W, Y = join("tetra", 4), join("wedge", 6), join("pyramid", 5)
    B = {k: [np.asarray(q, np.int64) for q in v] for k, v in bounds.items()}
    for turn in range(most):
        N = len(P)
        key = lambda e: np.sort(e, -1) @ np.array([N, 1])
        kt, kw, ky = key(T[:, TET]), key(W[:, WEDGE]), key(Y[:, PYRAMID])
        E, inv = np.unique(np.r_[kt.ravel(), kw.ravel(), ky.ravel()], return_inverse=True)
        et, ew = inv[: kt.size].reshape(kt.shape), inv[kt.size : kt.size + kw.size].reshape(kw.shape)
        ey = inv[kt.size + kw.size :].reshape(ky.shape)
        a, b = E // N, E % N
        root = _bundles(np.r_[ew[:, :3].ravel(), ey[:, :2].ravel()], np.r_[ew[:, 3:].ravel(), ey[:, 2:4].ravel()], len(E))
        length = np.linalg.norm(P[b] - P[a], axis=1) * 2 / (H[a] + H[b])
        length[np.isin(E, key(np.stack([W[:, :3], W[:, 3:]], 2)))] = 0                               # layers keep their height
        for e, own in ((et, np.arange(6)), (ey, np.array([0, 1, 0, 1, 4, 5, 6, 7]))):                   # both ends of a column in one cell
            o = root[e].argsort(1, kind="stable")
            r, own = np.take_along_axis(root[e], o, 1), own[o]
            length[np.isin(root, r[:, 1:][(r[:, 1:] == r[:, :-1]) & (own[:, 1:] != own[:, :-1])])] = 0
        far = np.zeros(len(E))
        np.maximum.at(far, root, length)
        rank = np.empty(len(E), np.int64)
        rank[np.lexsort((np.arange(len(E)), far))] = np.arange(len(E))                          # no two edges are equally long
        rank = rank[root]
        many = np.partition(far, -(N // 20))[-(N // 20)] if N >= 20 else 0
        want = far[root] > max(longest, min(0.7 * far.max(), many))                                       # the longest first, so it can end any time
        if not want.any() or (limit and N >= limit):
            break
        top = [np.take_along_axis(e, rank[e].argmax(1)[:, None], 1)[:, 0] for e in (et, ew, ey)]
        while True:                                                                            # a longer edge beside it goes first
            before = want.sum()
            for e, t in zip((et, ew, ey), top):
                want[root[t[want[root[e]].any(1)]]] = True
            want = want[root]
            if want.sum() == before:
                break
        go = want.copy()
        for e, t in zip((et, ew, ey), top):
            go[root[e[rank[e] < rank[t][:, None]]]] = False
        go = go[root]
        if not go.any():
            break
        cut = np.flatnonzero(go)
        num = np.full(len(E), -1)
        num[cut] = N + np.arange(len(cut))
        mid = (P[a[cut]] + P[b[cut]]) / 2
        move = np.zeros((len(E), 3))
        if onto is not None:
            skin = np.unique(np.concatenate([key(q[:, [i, i - 1]]) for k in walls for q in B[k] for i in range(q.shape[1])]))
            hit = np.flatnonzero(np.isin(E[cut], skin))
            by = onto(mid[hit]) - mid[hit]                                          # shortcut: a point on a sharp edge lands on one of its two faces
            for k in flat:                                                                   # symmetry planes stay flat
                plane, x = np.unique(np.concatenate([q.ravel() for q in B[k]])), B[k][0][0]
                n = np.cross(P[x[1]] - P[x[0]], P[x[2]] - P[x[0]])
                n /= np.linalg.norm(n)
                rim = np.isin(a[cut[hit]], plane) & np.isin(b[cut[hit]], plane)
                by[rim] -= (by[rim] @ n)[:, None] * n
            move[root[cut[hit]]] = by
        P, H, Q = np.r_[P, mid], np.r_[H, (H[a[cut]] + H[b[cut]]) / 2], np.r_[Q, (Q[a[cut]] + Q[b[cut]]) / 2]
        rows, at = np.nonzero(go[et])
        T = _cut(T, [TET[at, 0]], [TET[at, 1]], [num[et[rows, at]]], rows)
        rows, at = np.nonzero(go[ew[:, :3]])
        i, j = WEDGE[at].T
        W = _cut(W, [i, i + 3], [j, j + 3], [num[ew[rows, at]], num[ew[rows, at + 3]]], rows)
        rows, at = np.nonzero(go[ey[:, 4:]])
        half, m = Y[rows], num[ey[rows, at + 4]]
        turned = np.take_along_axis(half, (at[:, None] + np.arange(4)) % 4, 1)                           # the cut edge starts at corner 0
        extra = [np.c_[m, turned[:, 1], turned[:, 2], half[:, 4]], np.c_[m, turned[:, 2], turned[:, 3], half[:, 4]]]
        low, pair = np.nonzero(go[ey[:, :2]])
        i, j = PYRAMID[pair].T
        pieces = _cut(Y, [i, PYRAMID[pair + 2, 0]], [j, PYRAMID[pair + 2, 1]], [num[ey[low, pair]], num[ey[low, pair + 2]]], low)
        if len(rows):
            pieces = np.delete(pieces, rows - np.searchsorted(low, rows), 0)
        T, Y = np.concatenate([T, *extra]), np.concatenate([pieces, np.c_[half[:, :4], m]])
        for _ in range(8):                                                                     # no move may crush a cell
            X = P.copy()
            X[N:] += move[root[cut]]
            bad = [e[(e >= N).any(1)] for e in (T, W, Y)]
            bad = np.concatenate([e[volume(X, e) < 0.2 * volume(P, e)].ravel() for e in bad])
            bad = bad[bad >= N]
            if not len(bad):
                break
            move[root[cut[bad - N]]] *= 0.5 if _ < 6 else 0
        P = X
        look = lambda k: np.where(E[np.minimum(np.searchsorted(E, k), len(E) - 1)] == k, num[np.minimum(np.searchsorted(E, k), len(E) - 1)], -1)
        for name, arrays in B.items():
            for s, q in enumerate(arrays):
                n = q.shape[1]
                ring = look(key(np.stack([q, np.roll(q, -1, 1)], 2)))
                rows, at = np.nonzero(ring[:, : 3 if n == 3 else 2] >= 0)
                nxt = (at + 1) % n
                if n == 3:
                    arrays[s] = _cut(q, [at], [nxt], [ring[rows, at]], rows)
                else:
                    arrays[s] = _cut(q, [at, (at + 3) % 4], [nxt, at + 2], [ring[rows, at], ring[rows, (at + 2) % 4]], rows)
    return P, [("tetra", T), ("wedge", W), ("pyramid", Y)], B, Q


def refine(points, blocks, bounds, share, fields, walls, flat=(), onto=None, grow=2.0):
    """about `grow` times the points, spent where the error is: new size / old size goes with error^(-1/(2+d)) (Fidkowski & Darmofal 2011)"""
    n, d = len(points), dict((k, np.asarray(e).astype(np.int64)) for k, e in blocks)
    empty = np.empty((0, 6), np.int64)
    T, W, Y = d.get("tetra", empty), d.get("wedge", empty), d.get("pyramid", empty)
    s = columns(W, n) if len(W) else np.arange(n)
    pairs = [T[:, TET].reshape(-1, 2)] * (len(T) > 0) + [W[:, WEDGE].reshape(-1, 2)] * (len(W) > 0) + [Y[:, PYRAMID[4:]].reshape(-1, 2)] * (len(Y) > 0)
    e = np.unique(np.sort(np.concatenate(pairs), 1), axis=0)
    e = e[s[e[:, 0]] != s[e[:, 1]]]
    long, own = np.linalg.norm(points[e[:, 1]] - points[e[:, 0]], axis=1), np.r_[e[:, 0], e[:, 1]]
    now = np.bincount(own, np.r_[long, long], n) / np.maximum(np.bincount(own, minlength=n), 1)
    N = np.bincount(s)                                                                    # a column is refined as one
    now, error, dim = np.bincount(s, now) / N, np.bincount(s, np.abs(share)), np.where(N > 1, 2.0, 3.0)
    worth = error / (N * dim)                                                            # a column costs as many points as it is high
    ratio = (np.maximum(worth, 1e-6 * worth.max()) / worth.mean()) ** (-1 / (2 + dim))
    lo, hi = 1e-3, 1e3
    for _ in range(60):
        c = (lo * hi) ** 0.5
        lo, hi = (c, hi) if (N * np.clip(c * ratio, 1 / 3, 1) ** -dim).sum() > grow * n else (lo, c)
    return split(points, blocks, bounds, (now * np.clip(c * ratio, 1 / 3, 1))[s], fields, onto, walls, flat, limit=grow * n)


def onto_cad(faces):
    """nearest point on these faces of the model that is open in Gmsh"""
    import gmsh

    box = {k: np.array(gmsh.model.getBoundingBox(2, k)) for k in faces}
    room = 0.01 * max(np.ptp(b.reshape(2, 3), axis=0).max() for b in box.values())

    def onto(x):
        best, out = np.full(len(x), np.inf), x.copy()
        for k, b in box.items():
            j = np.flatnonzero(((x > b[:3] - room) & (x < b[3:] + room)).all(1))
            if len(j):
                y = np.array(gmsh.model.getClosestPoint(2, k, x[j].ravel())[0]).reshape(-1, 3)
                far = np.linalg.norm(y - x[j], axis=1)
                near = far < best[j]
                best[j[near]], out[j[near]] = far[near], y[near]
        return out

    return onto


def settle(mesh, case, state, direction, steps=1200, blank=True):
    """run until the force stands still; back to the last good state with smaller steps when a cell fails"""
    n = len(mesh["vol"])
    gpu = ovrans.GPU(mesh, case, state)
    good, at, top, k, since, back, force = gpu.snapshot(), 0, 50.0, 0, 0, 0, []
    scale = 0.5 * case.mach**2 * case.area
    while k < steps:
        k += 1
        gpu.cfl_now = min(top, (2 if blank else 5) * 1.5 ** ((k - 1 - since) // (50 if blank else 25)))
        gpu.step()
        if k % 25:
            continue
        try:
            gpu.sample(k)
        except FloatingPointError:
            back += 1
            if back > 6:
                raise
            top = gpu.cfl_now / 2
            gpu.restore(good)
            k = since = at
            force = force[: k // 25]
            continue
        gpu.copy(gpu.host, gpu.mon)
        force.append(gpu.host[:, :3].astype(float).sum(0) / scale)
        if k % 100 == 0:
            good, at = gpu.snapshot(good), k
        last = np.array(force[-8:]) @ direction
        still = np.ptp(last) < 2e-3 * abs(last.mean())
        if still and k >= (500 if blank else 300) and k - since >= 200:
            break
    out = np.empty((n, 8))
    gpu.copy(out, gpu.q)
    return gpu, out, np.mean(force[-4:], 0), dict(steps=k, settled=bool(still), swing=float(np.ptp(last)), recoveries=back)


def study(points, blocks, bounds, case, direction, walls, flat=(), far=("far",), onto=None, tolerance=0.05, most=600_000, grow=2.0, say=print):
    """refine until the estimated error of the force along `direction` is below `tolerance` of it, or the next mesh gets too big"""
    direction, state, rows = np.asarray(direction, float), None, []
    while True:
        mesh = ovdual.dual(points, blocks, bounds, walls, walls, flat, far)
        n, blank = len(points), state is None
        if blank:
            state = np.tile(case.free(), (n, 1))
            state[:, 4] = 1 / (case.gamma - 1) / case.gamma + 0.5 * case.mach**2
        gpu, state, force, row = settle(mesh, case, state, direction, blank=blank)
        share, error = ovadjoint.Adjoint(gpu).error(direction)
        del gpu
        value = float(force @ direction)
        row = dict(cells=n, value=value, error=float(error), corrected=value + float(error), force=force.tolist(), **row)
        row["reached"] = bool(row["settled"] and abs(error) < tolerance * abs(value))
        rows.append(row)
        say(row)
        if row["reached"] or grow * n > most:
            return mesh, state, rows
        points, blocks, bounds, state = refine(points, blocks, bounds, share, state, walls, flat, onto, grow)
