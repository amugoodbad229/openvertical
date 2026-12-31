"""Polyhedral mesh from any Gmsh mesh: one cell round every node (the median dual).

    points, blocks, bounds = ovmesh3d.read("wing.msh")
    mesh = ovdual.dual(points, blocks, bounds, walls=["wing"], monitor=["wing"], symmetry=["side"])

A tetrahedron has 4 neighbours, too few for a stable slope, so the limiter has to blur the flow. A dual cell has about 14.
Wall layers of wedges or hexahedra stay layers. The cells next to the wall are half as high as the first layer.
"""
import numpy as np

if __package__:
    from . import ovmesh3d
else:
    import ovmesh3d


def _sum(i, v, n):
    return np.stack([np.bincount(i, v[:, k], n) for k in range(3)], 1)


def dual(points, blocks, bounds, walls, monitor, symmetry=(), far=("far",), crease=30.0):
    """crease: wall triangles that turn more than this (degrees) from the mean of their node keep a face of their own"""
    P = np.asarray(points, float)
    N = len(P)
    if set(bounds) != set(walls) | set(symmetry) | set(far) or not set(monitor) <= set(walls):
        raise ValueError(f"Each patch needs one type and monitors must be walls: {list(bounds)}")
    pairs = {k: sorted({tuple(sorted((f[a - 1], f[a]))) for f in ovmesh3d.FACES[k] for a in range(len(f))}) for k, _ in blocks}
    key = np.unique(np.concatenate([np.sort(np.asarray(e)[:, p], 1).astype(np.int64) @ [N, 1] for k, e in blocks for p in pairs[k]]))
    E = len(key)
    code = {k: (-3 if k in monitor else -2) if k in walls else -4 if k in symmetry else -1 for k in bounds}
    tris = [np.asarray(q)[:, c] for k in walls for q in bounds[k] for c in ([0, 1, 2], [0, 2, 3])[: q.shape[1] - 2]]
    high = ovmesh3d._distance(P, P[np.concatenate(tris)]) if tris else np.ones(N)
    if tris:
        high[np.concatenate([t.ravel() for t in tris])] = 0.0
    vol, cen, area, mid, size = np.zeros(N), np.zeros((N, 3)), np.zeros((E, 3)), np.zeros((E, 3)), np.zeros(E)
    dist, face_high = np.zeros(N), np.zeros(E)                                                    # mean wall distance of cells and faces
    for kind, elem in blocks:
        for part in np.array_split(np.asarray(elem, np.int64), len(elem) // 200000 + 1):                 # keeps the memory small
            C, hC = P[part].mean(1), high[part].mean(1)
            for f in ovmesh3d.FACES[kind]:
                F, hF = P[part[:, f]].mean(1), high[part[:, f]].mean(1)
                for k in range(len(f)):
                    a, b = np.sort(part[:, [f[k - 1], f[k]]], 1).T
                    m, hm = (P[a] + P[b]) / 2, (high[a] + high[b]) / 2
                    s = np.cross(F - m, C - m) / 2
                    s *= np.where(np.einsum("ij,ij->i", s, P[b] - P[a]) < 0, -1.0, 1.0)[:, None]                     # from a to b
                    e, w = np.searchsorted(key, a * N + b), np.linalg.norm(s, axis=1)
                    area += _sum(e, s, E)
                    mid += _sum(e, (m + F + C) / 3 * w[:, None], E)
                    face_high += np.bincount(e, (hm + hF + hC) / 3 * w, E)
                    size += np.bincount(e, w, E)
                    for n in (a, b):
                        v = np.abs(np.einsum("ij,ij->i", s, m - P[n])) / 3
                        vol += np.bincount(n, v, N)
                        dist += np.bincount(n, v * (high[n] + hm + hF + hC) / 4, N)
                        cen += _sum(n, v[:, None] * (P[n] + m + F + C) / 4, N)
    if not (vol > 0).all():
        raise ValueError("Points without a cell")
    cen /= vol[:, None]
    dist /= vol
    mid /= size[:, None]
    face_high /= size
    I, J, S, M = [key // N], [key % N], [area], [mid]
    H = [face_high]
    # patch faces come in any direction: the cell behind each one tells which way is out
    edge = np.zeros(N, bool)
    for arrays in bounds.values():
        for q in arrays:
            edge[np.asarray(q)] = True
    name_of = lambda q: np.sort(ovmesh3d._pad(q), 1).view("V16").ravel()
    keys, hearts = [], []
    for kind, elem in blocks:
        elem = np.asarray(elem, np.int32)
        for f in ovmesh3d.FACES[kind]:
            k = np.flatnonzero(edge[elem[:, f]].all(1))
            keys.append(name_of(elem[np.ix_(k, f)]))
            hearts.append(P[elem[k]].mean(1))
    keys, hearts = np.concatenate(keys), np.concatenate(hearts)
    order = keys.argsort()
    keys, hearts = keys[order], hearts[order]
    for name, arrays in bounds.items():
        node, cut, spot, up = [], [], [], []
        for q in arrays:
            q = np.asarray(q, np.int64)
            F = P[q].mean(1)
            at = np.minimum(np.searchsorted(keys, name_of(q.astype(np.int32))), len(keys) - 1)
            if not (keys[at] == name_of(q.astype(np.int32))).all():
                raise ValueError(f"Patch {name} has faces without a cell")
            out = F - hearts[at]
            for k in range(q.shape[1]):
                a = P[q[:, k]]
                e, f = (a + P[q[:, (k + 1) % q.shape[1]]]) / 2, (a + P[q[:, k - 1]]) / 2
                node.append(q[:, k])
                s = np.cross(F - a, f - e) / 2
                cut.append(s * np.where(np.einsum("ij,ij->i", s, out) < 0, -1.0, 1.0)[:, None])
                spot.append((a + e + F + f) / 4)
                up.append((high[q[:, k]] + (high[q[:, k]] + high[q[:, (k + 1) % q.shape[1]]]) / 2 + high[q].mean(1) + (high[q[:, k]] + high[q[:, k - 1]]) / 2) / 4)
        node, cut, spot, up = map(np.concatenate, (node, cut, spot, up))
        w = np.linalg.norm(cut, axis=1)
        mean = _sum(node, cut, N)
        mean /= np.maximum(np.linalg.norm(mean, axis=1), 1e-300)[:, None]
        own = np.einsum("ij,ij->i", cut, mean[node]) < np.cos(np.deg2rad(crease)) * w
        _, g = np.unique(np.where(own, N + np.arange(len(node)), node), return_inverse=True)
        G = g.max() + 1
        first = np.zeros(G, np.int64)
        first[g] = node
        I.append(first)
        J.append(np.full(G, code[name]))
        S.append(_sum(g, cut, G))
        M.append(_sum(g, spot * w[:, None], G) / np.bincount(g, w, G)[:, None])
        H.append(np.bincount(g, up * w, G) / np.bincount(g, w, G))
    I, J, S, M, H = map(np.concatenate, (I, J, S, M, H))
    inner = J >= 0
    i, j = np.r_[I, J[inner]], np.r_[J, I[inner]]
    S, M, H = np.concatenate([S, -S[inner]]), np.concatenate([M, M[inner]]), np.r_[H, H[inner]]
    o = np.argsort(i, kind="stable")
    i, j, S, M, H = i[o], j[o], S[o], M[o], H[o]
    mag = np.linalg.norm(S, axis=1)
    if not (np.linalg.norm(_sum(i, S, N), axis=1) < 1e-8 * np.bincount(i, mag, N)).all():
        raise ValueError("Cell faces do not close")
    inner = j >= 0
    unit, off = S / np.maximum(mag, 1e-300)[:, None], M - cen[i]
    back = off.copy()                                                          # face centre as seen from the other cell
    back[inner] = M[inner] - cen[j[inner]]
    # Flat cells on a curved wall: the bend is deeper than the layer is high, so offsets away from the wall are taken as
    # differences in wall distance (the approximate mapping of Diskin & Thomas).
    if tris:
        away = _sum(i, S * H[:, None], N) / vol[:, None]
        steep = np.linalg.norm(away, axis=1)
        ends = np.stack([np.maximum.reduceat(v, np.r_[0, np.flatnonzero(np.diff(i)) + 1]) for v in (H, -H, mag)])
        thin = np.sqrt(ends[2]) > 4 * (ends[0] + ends[1])                          # wide against its height above the wall
        thin &= np.abs(steep - 1) < 0.5
        away = np.where(thin[:, None], away / np.maximum(steep, 1e-300)[:, None], 0)
        k = np.where(inner, j, i)
        n = away[i] + away[k]
        both = thin[i] & thin[k]
        n = np.where(both[:, None], n / np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None], 0)
        off += ((H - dist[i]) * both - np.einsum("ij,ij->i", off, n))[:, None] * n
        back += ((H - dist[k]) * both - np.einsum("ij,ij->i", back, n))[:, None] * n
    delta = np.where(inner[:, None], off - back, off)
    length = np.linalg.norm(delta, axis=1)
    near, dn = np.einsum("ij,ij->i", unit, off), np.einsum("ij,ij->i", unit, delta)
    w = (j == -2) | (j == -3)
    near[w] = dn[w] = np.where(dist[i[w]] > 0, dist[i[w]], near[w])
    skewed = ~w & ~((dn > 0) & (near > 0) & (np.sqrt(mag) > 4 * dn))
    near[skewed] = np.maximum(near, 0.05 * length)[skewed]
    dn[skewed] = np.maximum(dn, 0.2 * length)[skewed]
    skew = np.where(inner[:, None], (off + back) / 2, 0)
    r = ((cen - cen.min(0)) / np.maximum(np.ptp(cen, axis=0), 1e-20) * 1023).astype(np.int64)
    order = np.argsort(sum(((r[:, a] >> k) & 1) << (3 * k + a) for k in range(10) for a in range(3)), kind="stable").astype(np.int32)
    group = np.empty(N, np.int32)
    group[order] = np.arange(N) // 8
    return {
        "x": cen, "corners": np.full(N, 8, np.uint8), "vol": vol, "dist": dist,
        "ptr": np.r_[0, np.bincount(i, minlength=N).cumsum()].astype(np.int32), "nb": j.astype(np.int32),
        "normal": np.c_[unit, mag], "delta": np.c_[delta, dn], "skew": np.c_[skew, near].astype(np.float32),
        "group": group, "members": order, "exact": True,
    }
