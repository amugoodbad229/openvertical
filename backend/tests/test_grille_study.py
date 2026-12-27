"""Check the saved grille comparison and the provenance of both CAD files."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "runs" / "grille_study"


class GrilleStudyTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((ROOT / "study.json").read_text())

    def test_geometry(self):
        baseline, half = self.report["cases"]
        self.assertEqual([baseline["chord_pct"], half["chord_pct"]], [100, 50])
        self.assertEqual(half["depth_mm"] * 2, baseline["depth_mm"])
        self.assertAlmostEqual(2 * half["cad_volume_mm3"], baseline["cad_volume_mm3"])
        self.assertAlmostEqual(self.report["open_area_pct"], 64)
        for case in (baseline, half):
            self.assertEqual(hashlib.sha256((ROOT / case["file"]).read_bytes()).hexdigest(),case["sha256"])
        for name in ("cad.png","velocity.png"):
            self.assertTrue((ROOT/name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_pressure_drop(self):
        baseline, half = self.report["cases"]
        for case in (baseline, half):
            self.assertGreater(case["fine"]["cells"],case["coarse"]["cells"])
            self.assertLess(case["mesh_change_pct"],10)
            for mesh in ("coarse","fine"):
                self.assertTrue(case[mesh]["converged"])
                self.assertLess(abs(case[mesh]["continuity_global"]),1e-6)
                self.assertGreater(case[mesh]["pressure_drop_pa"],0)
            self.assertLess(half["fine"]["pressure_drop_pa"],baseline["fine"]["pressure_drop_pa"])
        expected = 100*(1-half["fine"]["pressure_drop_pa"]/baseline["fine"]["pressure_drop_pa"])
        self.assertAlmostEqual(self.report["pressure_drop_reduction_pct"],expected)
