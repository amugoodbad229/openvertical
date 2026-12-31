"""Run at repo root with PYTHONPATH=. and uv run --project envs/fem python -m unittest discover -s envs/fem."""
import copy
import tempfile
import unittest
from unittest.mock import patch

import gmsh
import numpy as np
from scipy.sparse import eye
from scipy.spatial import Delaunay
from skfem import MeshTet, MeshTri

from backend.agent_kit import ovfem, ovsolid
from scripts.fem_sleeve import fit


class FailureTests(unittest.TestCase):
    def test_new_gmsh_file_names_the_fix(self):
        with tempfile.TemporaryDirectory() as folder:
            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)
                gmsh.model.occ.synchronize()
                gmsh.model.mesh.generate(3)
                for version, binary in ((4.1, 0), (4.1, 1), (4.2, 0), (4.2, 1)):
                    gmsh.option.setNumber("Mesh.MshFileVersion", version)
                    gmsh.option.setNumber("Mesh.Binary", binary)
                    gmsh.write(f"{folder}/{version}_{binary}.msh")
            finally:
                gmsh.finalize()
            for binary in (0, 1):
                self.assertGreater(ovsolid.string_mesh(f"{folder}/4.1_{binary}.msh", metres_per_unit=1.).nelements, 0)
                with self.assertRaisesRegex(ValueError, "MshFileVersion"):
                    ovsolid.string_mesh(f"{folder}/4.2_{binary}.msh", metres_per_unit=1.)

    def test_strict_solver_missing(self):
        with patch.object(ovfem, "_gpu_program", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "fallback disabled"):
                ovfem.solve(eye(3).tocsr(), np.ones(3), gpu="force")

    def test_strict_solver_recomputes_residual(self):
        with patch.object(ovfem, "_gpu_program", return_value="test"), patch.object(
            ovfem, "solve_gpu_csr", return_value=(np.ones(3)+1e-8, {"ok": True})
        ):
            with self.assertRaisesRegex(RuntimeError, "failed tolerance"):
                ovfem.solve(eye(3).tocsr(), np.ones(3), gpu="force", tol=1e-9)

    def test_bore_fit_limits(self):
        self.assertTrue(fit(20, 36, 12, 0, 0, housing_min=36.05)["passed"])
        self.assertFalse(fit(20, 36, 12, 0, .008, housing_min=36.05)["checks"]["housing_fit"])
        self.assertFalse(fit(20, 36, 12, -.006, 0)["checks"]["shaft_fit"])
        self.assertFalse(fit(20, 23, 12, 0, 0)["checks"]["wall"])
        self.assertFalse(fit(10, 36, 12, 0, 0)["checks"]["tool_access"])

    def test_bad_restraints(self):
        with self.assertRaisesRegex(ValueError, "rigid motion"):
            ovsolid._constraints(MeshTet(), [(np.arange(8), "xy")])

    def test_degenerate_cells(self):
        m = MeshTet()
        m.p[2, :] = 0.
        with self.assertRaisesRegex(ValueError, "Degenerate"):
            ovsolid._check_mesh(m)

    def test_disconnected(self):
        m = MeshTet()
        disjoint = MeshTet(np.hstack([m.p, m.p+2]), np.hstack([m.t, m.t+m.nvertices]))
        with self.assertRaisesRegex(ValueError, "Disconnected"):
            ovsolid._check_mesh(disjoint)

    def test_gci_rejects_inconsistent_or_invalid_evidence(self):
        data = dict(inputs={"reference_C":20}, material={}, safety_factor=2., max_movement_m=.01,
                    balance=dict(heat=True, force=True, moment=True),
                    limits=dict(temperature=True, yield_margin=True, movement=True),
                    thermal={"solver":{"residual":1e-11}}, structural={"solver":{"residual":1e-11}})
        rows = [copy.deepcopy(data) | dict(cells=n, rise_K=x, movement_m=x*1e-5, peak_vm_Pa=x*1e6)
                for n, x in [(100, 10.16), (800, 10.04), (6400, 10.01)]]
        good = ovsolid.review(rows)
        self.assertTrue(good["numerical_screen_passed"])
        self.assertFalse(good["manufacturing_release"])
        rows[0]["balance"]["heat"] = False
        self.assertIsNone(ovsolid.review(rows)["grids"]["rise_K"]["gci_fine_pct"])
        rows[0]["inputs"]["reference_C"] = 30
        with self.assertRaisesRegex(ValueError, "Different"):
            ovsolid.review(rows)


class PhysicsTests(unittest.TestCase):
    def test_insulated_wire(self):
        # scikit-fem Example 17. Independently chosen SI parameters. Piecewise
        # radial solution with uniform generation only in the conductor.
        a, b, k0, k1, q, h = .005, .01, 10., .5, 2e6, 100.
        rings = [np.zeros((1, 2))]
        for j in range(1, 33):
            angle = np.linspace(0, 2*np.pi, 8*j, endpoint=False)
            rings.append(j*b/32 * np.column_stack((np.cos(angle), np.sin(angle))))
        p = np.vstack(rings)
        mesh = MeshTri(p.T.copy(), Delaunay(p).simplices.T.copy())
        def core(x):
            return np.hypot(x[0], x[1]) <= a

        T, _, audit = ovfem.thermal(mesh, lambda x: np.where(core(x), k0, k1),
                                    q=lambda x: q*core(x), robin=[(mesh.boundary_facets(), h, 0.)],
                                    gpu="force", audit=True)
        r = np.linalg.norm(p, axis=1)
        expected = q*a*a/(2*h*b) + q*a*a/(2*k1)*np.log(b/np.maximum(r, a))
        expected += q*np.maximum(a*a-r*r, 0)/(4*k0)
        self.assertLess(abs(T-expected).max()/expected.max(), .002)
        self.assertLess(abs(audit["imbalance_W"]), 1e-6)
        self.assertEqual(audit["solver"]["backend"], "gpu")

    def test_constrained_expansion(self):
        m = MeshTet.init_tensor(*([np.linspace(0, .01, 4)]*3))
        # No normal movement on each of the six faces. Hydrostatic stress
        # survives even when the von Mises stress is zero.
        fixed = np.concatenate([3*np.flatnonzero((x == 0) | (x == .01))+i for i,x in enumerate(m.p)])
        u, vm, stress, basis = ovfem.thermo_elastic(m, 60., 20., 70e9, .3, 23e-6, fixed, gpu="force")
        self.assertEqual(len(u), basis.N)
        self.assertLess(abs(u).max(), 1e-12)
        self.assertLess(vm.max(), .01)
        self.assertLess(abs(stress[0, 0]+70e9*23e-6*40/.4).max(), .01)

    def test_transient_heat_capacity(self):
        # Insulated solid with uniform generation, exact temperature ramp.
        m = MeshTet()
        times, history, _ = ovfem.thermal_transient(m, 15., 2e6, .5, 8, 20., q=1e6, gpu="force")
        self.assertLess(abs(history - 20. - .5*times[:, None]).max(), 1e-6)

    def test_reject_unanchored_heat_and_interior_load(self):
        m = MeshTet()
        mat = ovsolid.Material(70e9, .3, 160., 23e-6, 240e6, 100.)
        opts = dict(reference_C=20., supports=[(np.arange(m.nvertices), "xyz")],
                    safety_factor=2., max_movement_m=.01)
        with self.assertRaisesRegex(ValueError, "convection"):
            ovsolid.solve(m, mat, **opts)
        with self.assertRaisesRegex(ValueError, "exterior"):
            ovsolid.solve(m, mat, convection=[(np.where(m.f2t[1] >= 0)[0], 1., 20.)], **opts)

    def test_quadratic_p2_constrained_expansion_and_save(self):
        import tempfile
        from pathlib import Path

        m = MeshTet.init_tensor(*([np.linspace(0, .01, 3)] * 3))
        mat = ovsolid.Material(70e9, .3, 160., 23e-6, 240e6, 100.)
        def nodes(a, v):
            return np.flatnonzero(np.isclose(m.p[a], v, atol=1e-12, rtol=0))
        def facets(ids):
            return np.flatnonzero(np.all(np.isin(m.facets, ids), axis=0))
        supports = [
            (nodes(0, 0.), "x"), (nodes(0, .01), "x"),
            (nodes(1, 0.), "y"), (nodes(1, .01), "y"),
            (nodes(2, 0.), "z"), (nodes(2, .01), "z"),
        ]
        # Uniform temperature 60 C (ambient 60 C with high h) -> exact zero displacement, exact hydrostatic stress.
        res = ovsolid.solve(m, mat, reference_C=20., supports=supports,
                            convection=[(facets(nodes(2, .01)), 1e4, 60.)],
                            safety_factor=2., max_movement_m=.01, gpu="force", order=2)
        self.assertEqual(res.report["order"], 2)
        self.assertEqual(res.report["structural"]["solver"]["backend"], "gpu")
        self.assertTrue(all(res.report["balance"].values()))
        self.assertLess(abs(res.temperature - 60.).max(), 1e-8)
        self.assertLess(abs(res.displacement).max(), 1e-12)
        self.assertLess(res.vm.max(), 1.0)
        expected_hydro = -70e9 * 23e-6 * 40. / (1. - 2. * .3)
        self.assertLess(abs(res.stress[0, 0] - expected_hydro).max(), 1.0)
        with tempfile.TemporaryDirectory() as td:
            res.save(Path(td))
            with np.load(Path(td) / "fields.npz", allow_pickle=False) as d:
                self.assertEqual(int(d["order"]), 2)
                self.assertEqual(len(d["tets"]), 8 * m.nelements)
                self.assertIn("vm_sub_Pa", d)
                self.assertTrue((Path(td) / "simulation_stress.glb").is_file())
                self.assertTrue((Path(td) / "simulation_temperature.glb").is_file())
