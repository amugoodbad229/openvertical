"""A quarter of a ball in a round box, hexahedra only: frictionless air must give drag 0, so what is left is solver error."""
import numpy as np
import ovmesh3d

R, FAR, G = 0.5, 15.0, 0.2


def shells(h, first=0.0):
    r, s = [R], first or 1e9
    while s < 0.85 * (h + G * (r[-1] - R)):                       # thin layers at the wall
        r.append(r[-1] + s)
        s *= 1.35
    while r[-1] < FAR:
        r.append(r[-1] + 0.85 * (h + G * (r[-1] - R)))
    return np.array(r)


def mesh(h, first=0.0):
    """points, blocks, bounds"""
    n = max(2, int(round(np.pi / 4 * R / h))) * 2
    a = np.tan(np.linspace(-np.pi / 4, np.pi / 4, n + 1))
    A, B = np.meshgrid(a, a, indexing="ij")
    A[abs(A) < 1e-12] = B[abs(B) < 1e-12] = 0
    o, I = np.ones_like(A), np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    Q = np.stack([I[:-1, :-1], I[1:, :-1], I[1:, 1:], I[:-1, 1:]], -1).reshape(-1, 4)
    cube = [np.stack(v, -1).reshape(-1, 3) for v in ((o, A, B), (-o, A, B), (A, o, B), (A, -o, B), (A, B, o), (A, B, -o))]
    p = np.concatenate(cube)
    q = np.concatenate([Q + k * len(cube[0]) for k in range(6)])
    p *= R / np.linalg.norm(p, axis=1)[:, None]
    _, i, inv = np.unique(p.round(9) + 0.0, axis=0, return_index=True, return_inverse=True)
    p, q = p[i], inv.reshape(-1)[q]
    c = p[q].mean(1)
    u, inv = np.unique(q[(c[:, 1] > 0) & (c[:, 2] > 0)], return_inverse=True)
    x, q, r = p[u], inv.reshape(-1, 4), shells(h, first)
    P = np.concatenate([x * w / R for w in r])
    hexa = np.concatenate([np.c_[q + k * len(x), q + (k + 1) * len(x)] for k in range(len(r) - 1)])
    F = np.concatenate([hexa[:, f] for f in ovmesh3d.FACES["hexahedron"]])
    _, i, m = np.unique(np.sort(F, 1), axis=0, return_index=True, return_counts=True)
    F = F[i[m == 1]]
    flat = lambda k: (abs(P[F][..., k]) < 1e-9).all(1)
    d = np.linalg.norm(P[F], axis=2).max(1)
    out = ~flat(1) & ~flat(2)
    return P, [("hexahedron", hexa)], {"sy": [F[flat(1)]], "sz": [F[flat(2)]], "ball": [F[out & (d < 1.2 * R)]], "far": [F[out & (d > 1.2 * R)]]}


SIDES = dict(walls=["ball"], monitor=["ball"], symmetry=["sy", "sz"])
