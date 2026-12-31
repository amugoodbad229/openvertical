import unittest
import numpy as np
import ovadapt, ovmesh3d

def box(n, kind):
    """a unit cube of hexahedra, wedges or tetrahedra with moved inner points"""
    g = np.linspace(0, 1, n + 1); P = np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3)
    inside = ((P > 0) & (P < 1)).all(1); P[inside] += np.random.default_rng(1).uniform(-.12, .12, (inside.sum(), 3)) / n
    i = np.arange((n + 1) ** 3).reshape(n + 1, n + 1, n + 1); c = lambda a, b, d: i[a:n + a, b:n + b, d:n + d].ravel()
    h = np.stack([c(0, 0, 0), c(1, 0, 0), c(1, 1, 0), c(0, 1, 0), c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)], 1)
    if kind == "wedge": h = np.concatenate([h[:, [0, 1, 2, 4, 5, 6]], h[:, [0, 2, 3, 4, 6, 7]]])
    if kind == "tetra": h = np.concatenate([h[:, t] for t in ([0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6], [0, 5, 1, 6])])
    f = [ovadapt.Tree._pad(h[:, q], 4) for q in ovmesh3d.FACES[kind]]; f = np.concatenate(f); k = np.sort(f, 1); u, first, m = np.unique(k, axis=0, return_index=True, return_counts=True); b = f[first[m == 1]]
    low = (np.where(b[:, :, None] >= 0, P[b], 0)[:, :, 2] == 0).all(1); split = lambda a: [a[a[:, 3] >= 0], a[a[:, 3] < 0][:, :3]]
    return P, [(kind, h)], {"wall": [x for x in split(b[low]) if len(x)], "far": [x for x in split(b[~low]) if len(x)]}

def gradients(m, v):
    n = len(m["vol"]); own = np.repeat(np.arange(n), np.diff(m["ptr"])); f = np.flatnonzero(m["nb"] >= 0); i, j, d = own[f], m["nb"][f], m["delta"][f, :3]
    A = np.stack([[np.bincount(i, d[:, a] * d[:, b], n) for a in range(3)] for b in range(3)]).transpose(2, 0, 1) + 1e-12 * np.eye(3)
    return np.linalg.solve(A, np.stack([[np.bincount(i, d[:, a] * (v[j, k] - v[i, k]), n) for k in range(2)] for a in range(3)]).transpose(2, 0, 1))

class Adapt(unittest.TestCase):
    def test_refined_meshes_stay_closed_and_exact(self):
        for kind in ("hexahedron", "wedge", "tetra"):
            P, blocks, bounds = box(4, kind); t = ovadapt.Tree(P, blocks, bounds, ["wall"], ["wall"]); m = t.mesh(); rng = np.random.default_rng(2)
            for _ in range(3):
                before = m["vol"]; old = t.refine(rng.choice(len(before), len(before) // 6, replace=False)); m = t.mesh()     # raises if a cell is open, folded or without neighbour
                self.assertAlmostEqual(m["vol"].sum(), 1, 9)
                own = np.repeat(np.arange(len(m["vol"])), np.diff(m["ptr"])); self.assertAlmostEqual(m["normal"][m["nb"] == -3, 3].sum(), 1, 9)
                np.testing.assert_allclose(np.bincount(old, m["vol"], len(before)).sum(), 1)
                g = gradients(m, m["x"] @ np.array([[1., 0], [2, 1], [-3, 4]])); ok = np.bincount(own, m["nb"] >= 0) > 3                # with fewer neighbours a gradient is not defined
                np.testing.assert_allclose(g[ok], np.broadcast_to([[1., 0], [2, 1], [-3, 4]], g[ok].shape), atol=1e-5)
            self.assertGreater(t.level.max(), 1)
    def test_merged_cells_fall_apart_before_they_are_split(self):
        P, blocks, bounds = box(4, "hexahedron"); t = ovadapt.Tree(P, blocks, bounds, ["wall"], ["wall"], group=np.arange(64) // 2); m = t.mesh(); self.assertEqual(len(m["vol"]), 32)
        t.refine([0]); self.assertEqual(len(t.mesh()["vol"]), 33); t.refine([int(np.flatnonzero(np.bincount(t.group) == 1)[0])]); self.assertEqual(len(t.mesh()["vol"]), 40)

    def test_thin_layers_on_a_curved_wall_close(self):
        class Bent(ovadapt.Tree):                                                   # new points lie on the true cylinder, the bend is far deeper than a layer
            def _place(self):
                x, y, z = self.points.T; r = 1 + 1e-3 * z; return np.c_[r * np.sin(x), y, r * np.cos(x)]
        P, blocks, bounds = box(4, "hexahedron"); P = np.round(4 * P) / 4; t = Bent(P, blocks, bounds, ["wall"], ["wall"]); m = t.mesh(); rng = np.random.default_rng(3); n = len(m["vol"])
        for _ in range(3):
            column = ovadapt.stacks(m); m, old = t.adapt(np.flatnonzero(rng.random(column.max() + 1)[column] < .2))
            self.assertEqual(len(old), len(m["vol"])); self.assertLess(old.max(), n); self.assertGreater(m["vol"].min(), 0); n = len(m["vol"])
        exact = ((1 + 1e-3) ** 2 - 1) / 2; self.assertLess(abs(m["vol"].sum() / exact - 1), .1)

    def test_marks_whole_wall_stacks_and_keeps_to_the_budget(self):
        z = np.r_[0, .002, .006, .014, .03, .062, .126, .25, .5, 1]; g = np.linspace(0, 1, 9); P = np.stack(np.meshgrid(g, g, z, indexing="ij"), -1).reshape(-1, 3); i = np.arange(len(P)).reshape(9, 9, 10)
        c = lambda a, b, d: i[a:8 + a, b:8 + b, d:9 + d].ravel(); h = np.stack([c(0, 0, 0), c(1, 0, 0), c(1, 1, 0), c(0, 1, 0), c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)], 1)
        f = np.concatenate([h[:, q] for q in ovmesh3d.FACES["hexahedron"]]); u, first, m = np.unique(np.sort(f, 1), axis=0, return_index=True, return_counts=True); b = f[first[m == 1]]; low = (P[b][:, :, 2] == 0).all(1)
        t = ovadapt.Tree(P, [("hexahedron", h)], {"wall": [b[low]], "far": [b[~low]]}, ["wall"], ["wall"]); m = t.mesh(); s = ovadapt.stacks(m); share = np.zeros(576)
        share[np.argmin(np.linalg.norm(m["x"] - [.5, .5, .001], axis=1))] = 1; k = ovadapt.mark(m, share, t, grow=1.2)
        thin = m["x"][:, 2] < .014; self.assertEqual(len(np.unique(s[thin])), 64); self.assertEqual(set(k), set(np.flatnonzero(s == s[np.argmax(share)]))); self.assertGreaterEqual(len(k), 4)
        k = ovadapt.mark(m, np.random.default_rng(1).random(576), t, grow=1.5); self.assertLessEqual(7 * len(k), .5 * 576); self.assertGreater(7 * len(k), .4 * 576)

if __name__ == "__main__": unittest.main()
