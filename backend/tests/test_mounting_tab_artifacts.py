"""Consistency checks for the distributable CAD study."""
import hashlib
import json
import unittest
from pathlib import Path


class MountingTabArtifacts(unittest.TestCase):
    def setUp(self):
        self.folder = Path(__file__).resolve().parents[2] / "runs" / "mounting_tab"
        self.report = json.loads((self.folder / "study.json").read_text())

    def test_cad_and_derived_evidence(self):
        geom = self.report["geometry"]
        step = (self.folder / "mounting_tab.step").read_bytes()
        self.assertEqual(hashlib.sha256(step).hexdigest(), geom["step_sha256"])
        self.assertAlmostEqual(geom["volume_mm3"], 5440)
        self.assertEqual((self.folder / "mounting_tab.glb").read_bytes()[:4], b"glTF")
        for filename in ("fea.png", "airflow.png", "magnetics.png"):
            self.assertTrue((self.folder / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_solver_checks(self):
        fea = self.report["fea"]
        self.assertAlmostEqual(fea["reaction_n"], fea["load_n"], places=5)
        self.assertLess(fea["free_residual_n"], 1e-6)
        self.assertLess(fea["mesh_change_pct"], 15)
        self.assertGreater(fea["tetrahedra"], fea["coarse"]["tetrahedra"])
        flow = self.report["airflow"]
        self.assertTrue(flow["converged"])
        self.assertGreater(flow["peak_m_s"], flow["inlet_m_s"])
        self.assertLess(abs(flow["continuity_global"]), 1e-4)
        self.assertGreater(self.report["magnetics"]["probe_mt"], 0)
        self.assertLess(self.report["magnetics"]["dipole_delta_pct"], 8)
