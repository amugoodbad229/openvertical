import numpy as np, ball, ovdual, ovmesh3d
def box(n=5):
    """columns of wedges beside columns of hexahedra, two thin layers at the wall; bounds from the unpaired faces"""
    g = np.linspace(0, 1, n); z = np.r_[0, .001, .003, np.linspace(.2, 1, n)]; k = len(z)
    P = np.stack(np.meshgrid(g, g, z, indexing="ij"), -1).reshape(-1, 3); I = np.arange(len(P)).reshape(n, n, k)
    c = np.stack([I[:-1, :-1, :-1], I[1:, :-1, :-1], I[1:, 1:, :-1], I[:-1, 1:, :-1], I[:-1, :-1, 1:], I[1:, :-1, 1:], I[1:, 1:, 1:], I[:-1, 1:, 1:]], -1)
    low, up = c[:2].reshape(-1, 8), c[2:].reshape(-1, 8)
    blocks = [("wedge", np.concatenate([low[:, [0, 1, 2, 4, 5, 6]], low[:, [0, 2, 3, 4, 6, 7]]])), ("hexahedron", up)]
    F = np.concatenate([ovmesh3d._pad(e[:, f]) for t, e in blocks for f in ovmesh3d.FACES[t]]); _, i, m = np.unique(np.sort(F, 1), axis=0, return_index=True, return_counts=True); F = F[i[m == 1]]
    wall = (np.where(F >= 0, P[F][..., 2], 0) == 0).all(1); cut = lambda f: [a for a in (f[f[:, 3] < 0][:, :3], f[f[:, 3] >= 0]) if len(a)]
    return P, blocks, {"wall": cut(F[wall]), "far": cut(F[~wall])}
def test_dual_fills_the_box_and_keeps_the_layers():
    P, b, B = box(); m = ovdual.dual(P, b, B, walls=["wall"], monitor=["wall"])
    assert abs(m["vol"].sum() - 1) < 1e-12 and len(m["vol"]) == len(P)
    w = m["nb"] == -3; assert abs(m["normal"][w, 3].sum() - 1) < 1e-12 and np.allclose(m["normal"][w, :3], [0, 0, -1])
    assert abs(np.sort(m["dist"])[0] - .00025) < 1e-6                                          # half of the first layer, its middle
    assert abs(m["normal"][m["nb"] == -1, 3].sum() - 5) < 1e-9
def test_unknown_patch_is_refused():
    P, b, B = box()
    try: ovdual.dual(P, b, B, walls=["wall"], monitor=["wall"], far=())
    except ValueError: return
    raise AssertionError
def test_layers_on_a_ball_keep_their_height():
    m = ovdual.dual(*ball.mesh(.12, 1e-5), **ball.SIDES)
    own = np.repeat(np.arange(len(m["vol"])), np.diff(m["ptr"])); w = m["nb"] == -3
    assert np.allclose(m["delta"][w, 3], .25e-5, rtol=.05) and np.allclose(m["dist"][own[w]], .25e-5, rtol=.05)
    n = m["normal"][w, :3]; x = m["x"][own[w]]; assert (np.einsum("ij,ij->i", n, -x / np.linalg.norm(x, axis=1)[:, None]) > .97).all()
    up = np.flatnonzero((m["nb"] >= 0) & np.isin(own, own[w]) & (np.sqrt(m["normal"][:, 3]) > 4 * m["delta"][:, 3])); assert len(up) == w.sum() and np.allclose(m["delta"][up, 3], (.5 + 1.675) / 2 * 1e-5 - .25e-5, rtol=.01)
