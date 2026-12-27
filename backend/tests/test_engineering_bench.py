"""Check the published electrical and physics receipts without solver dependencies."""
import json
import math
import unittest
import zipfile
from pathlib import Path

RUNS = Path(__file__).resolve().parents[2] / "runs"


def load(study, name="summary.json"):
    return json.loads((RUNS/study/name).read_text(encoding="utf-8"))


class EngineeringBenchTests(unittest.TestCase):
    def test_pcb_design_and_fault_controls(self):
        report=load("pcb_filter")
        spec=load("pcb_filter","design.json")
        self.assertEqual(len(spec["branches"]),2)
        self.assertEqual(report["before_route"]["unconnected_items"],9)
        self.assertEqual(report["after_route"],dict(violations=0,unconnected_items=0,exit_code=0))
        self.assertGreater(report["open_trace_control"]["unconnected_items"],0)
        short=load("pcb_filter","short_drc.json")
        self.assertTrue(any(item["type"]=="shorting_items" for item in short["violations"]))
        self.assertAlmostEqual(report["cutoff_hz"],1/(2*math.pi*1000*100e-9))
        with zipfile.ZipFile(RUNS/"pcb_filter"/"dual_rc_project.zip") as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertIn("dual_rc.kicad_pcb",bundle.namelist())
            self.assertIn("fp-lib-table",bundle.namelist())

    def test_mpm_and_newton_are_separate_runs(self):
        sand=load("granular_study")
        self.assertEqual((sand["particles"],sand["frame_count"]),(3989,96))
        self.assertTrue(all(sand["checks"].values()))
        self.assertGreater(sand["width_90_final_m"],sand["width_90_initial_m"])
        self.assertLess(sand["height_p95_final_m"],sand["height_p95_initial_m"])
        contact=load("newton_contact")
        self.assertTrue(contact["passed"])
        self.assertEqual(contact["device"],"cuda:0")
        self.assertAlmostEqual(contact["sphere_final_m"],contact["sphere_radius_m"],places=3)
        self.assertAlmostEqual(contact["block_final_m"],contact["block_half_height_m"],places=3)
