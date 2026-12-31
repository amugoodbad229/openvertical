"""Cutting edges keeps a mesh whole: same volume, closed cells, upright layers, linear flow untouched."""
import numpy as np
import ovdual
import ovsplit
import pytest


def block(n=4, layers=3, top=3):
    """wall layers of wedges with tetrahedra on top, over a unit square"""
    z = np.r_[np.linspace(0, 0.06, layers + 1), 0.06 + np.linspace(0, 1, top + 1)[1:]]
    P = np.array([(x / n, y / n, h) for h in z for y in range(n + 1) for x in range(n + 1)])
    at = lambda x, y, k: k * (n + 1) ** 2 + y * (n + 1) + x
    W, T, B = [], [], {"wall": [], "far": []}
    for x in range(n):
        for y in range(n):
            for a, b, c in (((x, y), (x + 1, y), (x + 1, y + 1)), ((x, y), (x + 1, y + 1), (x, y + 1))):
                for k in range(layers + top):
                    w = [at(*p, k + up) for up in (0, 1) for p in (a, b, c)]
                    if k < layers:
                        W.append(w)
                    else:                                                      # the same diagonal from both sides: lowest number first
                        lo, hi = sorted(w[:3]), sorted(w[3:])
                        T += [[lo[0], lo[1], lo[2], hi[2]], [lo[0], lo[1], hi[1], hi[2]], [lo[0], hi[0], hi[1], hi[2]]]
                B["wall"].append([at(*p, 0) for p in (a, b, c)])
                B["far"].append([at(*p, layers + top) for p in (a, b, c)])
    T = np.array(T)
    wrong = ovsplit.volume(P, T) < 0
    T[wrong] = T[wrong][:, [1, 0, 2, 3]]
    seen = {}
    for kind, elem in (("wedge", W), ("tetra", T.tolist())):
        for e in elem:
            for f in ((0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)) if kind == "wedge" else ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)):
                q = [e[i] for i in f]
                seen.setdefault(tuple(sorted(q)), []).append(q)
    sides = [v[0] for v in seen.values() if len(v) == 1 and np.ptp(P[v[0]][:, 2]) > 1e-9]
    B["side"] = [q for q in sides if len(q) == 4]
    B = {"wall": [np.array(B["wall"])], "far": [np.array(B["far"])], "side": [np.array(B["side"]), np.array([q for q in sides if len(q) == 3])]}
    return P, [("tetra", T), ("wedge", np.array(W))], B


def total(P, blocks):
    return sum(ovsplit.volume(P, e).sum() for _, e in blocks)


def test_split_keeps_the_mesh_whole():
    P, blocks, B = block()
    size = 0.06 + 0.5 * np.linalg.norm(P - [0.3, 0.6, 0.1], axis=1)
    p, new, b, q = ovsplit.split(P, blocks, B, size, P @ [[1.0], [2.0], [3.0]])
    assert len(p) > 1.5 * len(P)
    assert np.isclose(total(p, new), total(P, blocks), rtol=1e-12)
    assert all((ovsplit.volume(p, e) > 0).all() for _, e in new)
    assert np.allclose(q, p @ [[1.0], [2.0], [3.0]])                                                       # the flow is carried over
    s = ovsplit.columns(dict(new)["wedge"], len(p))
    N = np.bincount(s)
    assert set(N) == {1, 4}                                                                      # layers are cut from bottom to top
    assert np.allclose(np.bincount(s, p[:, 2])[N == 4], 0.12)
    m = ovdual.dual(p, new, b, ["wall"], ["wall"], ["side"])                                                 # raises when a cell does not close
    assert np.isclose(m["vol"].sum(), 1.06)


def test_new_wall_points_go_to_the_surface():
    P, blocks, B = block()
    bump = lambda x: np.c_[x[:, :2], 0.02 * np.sin(np.pi * x[:, 0])]
    P = P + [0, 0, 1] * (bump(P)[:, 2:] * (P[:, 2:] < 0.07))
    p, new, b, _ = ovsplit.split(P, blocks, B, np.full(len(P), 0.12), onto=bump, walls=["wall"], flat=["side"])
    wall = np.unique(b["wall"][0])
    assert len(wall) > 60 and np.allclose(p[wall, 2], bump(p[wall])[:, 2])
    assert all((ovsplit.volume(p, e) > 0).all() for _, e in new)


def test_refine_spends_points_where_the_error_is():
    P, blocks, B = block(6, top=6)
    share = np.where((P[:, 0] < 0.4) & (P[:, 2] > 0.5), 1.0, 1e-4)
    p, *_ = ovsplit.refine(P, blocks, B, share, P, ["wall"], grow=1.5)
    new = p[len(P):]
    assert 1.4 * len(P) < len(p) < 2 * len(P)
    assert (new[:, 0] < 0.55).mean() > 0.8 and (new[:, 2] > 0.06).mean() > 0.8


def test_only_known_cells():
    P, _, B = block(2)
    with pytest.raises(ValueError, match="can be split"):
        ovsplit.split(P, [("hexahedron", np.zeros((1, 8), int))], B, np.ones(len(P)))
