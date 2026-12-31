"""A smooth picture must show the flow: exact for a linear field, no steps, nothing through a wall, nothing in a solid."""
import numpy as np
import ovmesh3d
import ovsample


def channel(n=12, wide=1, squeeze=1):
    """two layers of flow with an infinitely thin plate at z = 0.5 between them"""
    g = np.linspace(0, 1, n + 1)
    z = np.r_[np.linspace(0, .5, n // 2 + 1), np.linspace(.5, 1, n // 2 + 1)]    # the middle points twice: nothing connects the halves
    warp = lambda a: .5 + .5 * np.sign(a - .5) * abs(2 * a - 1) ** squeeze       # small cells in the middle, large ones beside them
    P = np.array([(warp(a), b * wide, c) for a in g for b in g for c in z])
    m = len(z)
    at = lambda i, j, k: (i * (n + 1) + j) * m + k
    H, B = [], {"wall": [], "far": []}
    for i in range(n):
        for j in range(n):
            for k in range(m - 1):
                if k == n // 2:
                    continue
                e = [at(i, j, k), at(i + 1, j, k), at(i + 1, j + 1, k), at(i, j + 1, k), at(i, j, k + 1), at(i + 1, j, k + 1), at(i + 1, j + 1, k + 1), at(i, j + 1, k + 1)]
                H.append(e)
                for f, edge in (((0, 1, 2, 3), k in (0, n // 2 + 1)), ((4, 5, 6, 7), k in (n // 2 - 1, m - 2))):
                    if edge:
                        B["wall"].append([e[a] for a in f])
                for f, edge in (((0, 1, 5, 4), j == 0), ((3, 2, 6, 7), j == n - 1), ((0, 3, 7, 4), i == 0), ((1, 2, 6, 5), i == n - 1)):
                    if edge:
                        B["far"].append([e[a] for a in f])
    return ovmesh3d.prepare(P, [("hexahedron", np.array(H))], {k: [np.array(v)] for k, v in B.items()}, ["wall"], ["wall"])


def test_linear_field_is_exact_and_walls_hold():
    m = channel()
    x = m["x"]
    top = x[:, 2] > .5
    q = np.stack([1 + 2 * x[:, 0] - 3 * x[:, 1] + 4 * x[:, 2], np.where(top, 5., -5.)], 1)
    p = np.random.default_rng(1).uniform(.02, .98, (4000, 3))
    p = p[abs(p[:, 2] - .5) > 1e-3]
    v = ovsample.sample(m, q, p)
    assert np.allclose(v[:, 0], 1 + 2 * p[:, 0] - 3 * p[:, 1] + 4 * p[:, 2], atol=1e-6)
    assert np.allclose(v[:, 1], np.where(p[:, 2] > .5, 5., -5.))
    assert np.isnan(ovsample.sample(m, q, [[.5, .5, -.01]])).all()


def test_long_thin_cells_are_not_overlooked():
    m = channel(12, wide=30)                                                     # a cut half way between the centres of cells 30 times longer than thick
    p = np.tile([.1, 15., .52], (61, 1))
    p[30] = .9, 15., .9                                                          # far from all others
    assert np.allclose(ovsample.sample(m, m["x"][:, 0], p), p[:, 0], atol=1e-6)


def test_curved_field_has_no_steps():
    errors = []
    for n in (8, 16):
        m = channel(n)
        f = lambda x: np.sin(3 * x[:, 0]) * np.cos(2 * x[:, 1])
        p = np.c_[np.linspace(.2, .8, 2001), np.full(2001, .43), np.full(2001, .27)]
        v = ovsample.sample(m, f(m["x"]), p)
        errors.append(abs(v - f(p)).max())
        assert abs(np.diff(v)).max() < 3 * abs(np.diff(f(p))).max()
    assert errors[1] < errors[0] / 3                                             # second order


def test_a_cut_ends_exactly_at_the_wall():
    m = channel()
    g = np.linspace(-.13, 1.13, 40)
    X, Z = np.meshgrid(np.linspace(.2, .8, 30), g, indexing="ij")
    a = (np.arange(29)[:, None] * 40 + np.arange(39)).ravel()
    T = np.concatenate([np.stack([a, a + 40, a + 41], 1), np.stack([a, a + 41, a + 1], 1)])
    P, T, v = ovsample.cut(m, m["x"][:, 0], np.c_[X.ravel(), np.full(X.size, .5), Z.ravel()], T)
    assert abs(P[:, 2].min()) < 1e-6 and abs(P[:, 2].max() - 1) < 1e-6
    area = np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1).sum() / 2
    assert abs(area - .6) < 1e-6 and np.allclose(v, P[:, 0], atol=1e-6)


def test_outline_and_figure(tmp_path):
    m = channel()
    place = lambda u, w: np.c_[u, np.full(len(u), .53), w]
    walls = ovsample.outline(m, place, (.2, .8), (-.1, 1.1), .02)
    assert len(walls) == 2                                                       # the solid below and the solid above
    edge = np.concatenate(walls)
    edge = edge[(edge[:, 0] > .2) & (edge[:, 0] < .8) & (edge[:, 1] > -.1) & (edge[:, 1] < 1.1)]
    assert abs(edge[:, 1] * (1 - edge[:, 1])).max() < 1e-6                       # exactly at z = 0 and z = 1
    ovsample.figure(tmp_path / "cut", m, m["x"][:, 0], (.2, .8), .53, (-.1, 1.1), [(0, "x", "RdBu_r", 0, 1)], width=60, dpi=150)
    assert (tmp_path / "cut.pdf").read_bytes()[:4] == b"%PDF" and (tmp_path / "cut.png").stat().st_size > 1000


def test_colours_have_no_bands():
    c = ovsample._colours(np.tile(np.linspace(.5, .52, 2000), (200, 1)), "RdBu_r", -1, 1).astype(float).mean(0)
    assert abs(np.diff(np.convolve(c[:, 1], np.ones(25) / 25, "valid"))).max() < .15   # a table of 256 colours jumps by several units


def test_no_small_steps_between_cells():
    m = channel(12)
    v = ovsample.sample(m, np.sin(9 * m["x"][:, 0]) * np.cos(7 * m["x"][:, 1]) + m["x"][:, 2] ** 3, np.linspace([.2, .31, .55], [.8, .72, .9], 6001))
    d = np.diff(v)
    assert abs(d[1:-1] - (d[2:] + d[:-2]) / 2).max() < 2e-6                      # a jump shows up here in full, a smooth curve hardly at all


def test_shows_what_was_computed():
    m = channel(16, squeeze=3)                                                   # a thin layer in small cells: the large cells beside it must keep their own values
    u = np.exp(-((m["x"][:, 0] - .5) * 25) ** 2) + m["x"][:, 2]
    k = np.flatnonzero(abs(m["x"][:, 1] - .54) < .05)
    assert abs(ovsample.sample(m, u, m["x"][k]) - u[k]).max() < .03


def test_saved_mesh_is_small_and_the_same(tmp_path):
    m = channel()
    np.savez(tmp_path / "m.npz", **m)
    ovmesh3d.save(tmp_path / "m.mesh", m)
    n = ovmesh3d.load(tmp_path / "m.mesh")
    assert (tmp_path / "m.mesh").stat().st_size < (tmp_path / "m.npz").stat().st_size / 4
    np.testing.assert_array_equal(n["ptr"], m["ptr"])
    np.testing.assert_array_equal(n["vol"], m["vol"])
    cell = np.repeat(np.arange(len(m["vol"])), np.diff(m["ptr"]))
    for i in range(0, len(m["vol"]), 97):                                       # the faces of a cell may come in another order
        a, b = (np.column_stack([k["nb"], k["normal"], k["delta"], k["skew"]])[cell == i] for k in (m, n))
        a, b = (k[np.lexsort(k[:, 1:4].round(6).T)] for k in (a, b))
        np.testing.assert_allclose(b, a, rtol=1e-6, atol=1e-7)


def test_the_cells_of_a_cut_draw_the_same_picture():
    m = channel(16)
    x = m["x"]
    q = np.stack([np.sin(4 * x[:, 0]) * x[:, 2], x[:, 1] ** 2], 1)
    small = ovsample.part(m, (.3, .5), .5, (.6, .8))
    assert len(small["vol"]) < len(m["vol"]) / 2
    p = np.random.default_rng(3).uniform([.3, .5, .6], [.5, .5, .8], (500, 3))
    np.testing.assert_allclose(ovsample.sample(small, q[small["cells"]], p), ovsample.sample(m, q, p), atol=1e-6)
