"""Regression checks for the NACA 0012 development evidence and decision limits."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from backend import airfoil_qualification as q
from backend import validation_suite as suite
from scripts.airfoil_xfoil import parse
from scripts.continue_airfoil import configuration


class AirfoilQualificationTests(unittest.TestCase):
    def setUp(self):
        self.base = q.read(q.DATA / "ladson.json")
        self.plan = q.read(q.DATA / "airfoil_development.json")
        self.challenge = q.read(q.DATA / "airfoil_challenge.json")

    def test_unequal_grid_reference(self):
        # Historical pyGCS regression example exercises the unequal-ratio branch.
        # https://github.com/tomrobin-teschner/pyGCS
        study = q.gci_three_grid((18000, 8000, 4500), (6.063, 5.972, 5.863),
                                 dim=2, converged=(True, True, True))
        self.assertAlmostEqual(study["apparent_order_p"], 1.5339690796314442, places=6)
        self.assertAlmostEqual(study["gci_fine_pct"], 2.174986947064777, places=6)
        self.assertAlmostEqual(study["gci_med_pct"], 4.11285086616991, places=6)

    def test_duplicate_and_missing_tunnel_points(self):
        targets = q.experiment_points(self.base, self.plan, self.challenge)
        self.assertEqual(len(targets), 25)
        self.assertEqual(targets[(0.15, 3950000, 2.09)], (.2165, .00867))
        self.challenge["points"][-1] = self.challenge["points"][0]
        with self.assertRaises(ValueError):
            q.experiment_points(self.base, self.plan, self.challenge)

    def test_su2_screen_fails_if_any_equation_rebounds(self):
        rows = [dict(Inner_Iter=i, CL=.25, CD=.01, **{f"rms[{name}]": -3 if i < 50 else -9
                                                   for name in q.HISTORY_FIELDS}) for i in range(200)]
        result = dict(steps=200, lift=.25, drag=.01, settled=True)
        self.assertTrue(q.screen_history(rows, result, self.plan)["equations"])
        rows[-5]["rms[nu]"] = -6.982
        self.assertFalse(q.screen_history(rows, result, self.plan)["equations"])
        rows[-10]["CD"] *= 1.2
        with self.assertRaisesRegex(ValueError, "force"):
            q.screen_history(rows, result, self.plan)
        rows[-1]["Inner_Iter"] = 100
        with self.assertRaisesRegex(ValueError, "gaps"):
            q.screen_history(rows, result, self.plan)

    def test_continuation_preserves_physics_and_tightens_stop(self):
        old = "MACH_NUMBER= 0.3\nSOLVER= RANS\nCONV_RESIDUAL_MINVAL= -12\nITER= 3200\n"
        new = configuration(old)
        self.assertIn("MACH_NUMBER= 0.3", new)
        self.assertIn("SOLVER= RANS", new)
        self.assertIn("RESTART_SOL= YES", new)
        self.assertIn("CONV_RESIDUAL_MINVAL= -15", new)
        self.assertEqual(new.count("CONV_RESIDUAL_MINVAL="), 1)

    def test_panel_warnings_stay_visible(self):
        polar = ("XFOIL Version 6.99 NACA 0012\nxtrf = 0.050 (top) 0.050 (bottom)\n"
                 "Mach = 0.300 Re = 6.000 e 6 Ncrit = 9.000\n 2.060 0.2497 0.00807 0.0 0.0 .0500 .0500\n")
        log = ("Number of panel nodes 270\nMRCHDU: Convergence failed at 1\n"
               "rms: 0.15E-6\nPoint written to save file polar.txt\n")
        self.assertEqual(len(parse(log, polar, 2.06, 6000000, .05, 270, .3)["warnings"]), 1)
        for invalid in (log + "VISCAL: Convergence failed", log.replace("0.15E-6", ".1"),
                        log.replace("270", "180"), log.replace("Point written", "Failed")):
            with self.assertRaises(ValueError):
                parse(invalid, polar, 2.06, 6000000, .05, 270, .3)

    def test_changed_raw_input_or_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seed.csv"
            seed.write_text("solution from another grid")
            with self.assertRaisesRegex(ValueError, "changed"):
                q.check_files(root, {"seed.csv": "not-the-original-hash"}, ("seed.csv",))

    def test_screening_snapshot_reports_limits(self):
        data = suite.load_scorecard()
        screen = data["screening"]
        self.assertFalse(data["validated"] or data["certified"])
        self.assertEqual(screen["counts"]["angles"], 5)
        self.assertEqual(screen["counts"]["pressure_flags"], 5)
        self.assertEqual(screen["inside_screen"], dict(lift=8, drag=15, both=8))
        self.assertEqual(len(screen["comparisons"]), 5)
        self.assertIn("NACA 0012", screen["scope"])
        self.assertTrue(screen["blockers"])

    def test_invalid_screening_record_is_withheld(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shutil.copytree(q.DATA, folder, dirs_exist_ok=True)
            record = folder / "airfoil_review.json"
            contents = q.read(record)
            contents["certified"] = True
            record.write_text(json.dumps(contents))
            index = q.read(folder / "checksums.json")
            index[record.name] = q.sha(record)
            (folder / "checksums.json").write_text(json.dumps(index))
            data = suite.load_scorecard(folder)
            self.assertEqual(data["status"], "incomplete")
            self.assertIsNone(data["screening"])

    def test_coverage_is_not_compliance(self):
        matrix = q.read(q.DATA / "airfoil_handbook.json")["records"]
        self.assertEqual(len({r["id"] for r in matrix}), 43)
        self.assertEqual(next(r["status"] for r in matrix if r["id"] == 39), "open")
        self.assertTrue(all(r["status"] in {"recorded", "partial", "open"} for r in matrix))

    def test_followup_snapshot_reports_resolved_and_open_limits(self):
        data = suite.load_scorecard()
        self.assertEqual(data["status"], "unvalidated")
        self.assertEqual(data["warnings"], [])
        self.assertFalse(data["validated"] or data["certified"])
        fu = data["followup"]
        self.assertIsNotNone(fu)
        self.assertEqual(fu["counts"]["cases"], 15)
        self.assertEqual(fu["counts"]["converged"], 15)
        self.assertEqual(fu["counts"]["pressure_flags"], 0)
        self.assertEqual(fu["counts"]["mesh_studies_total"], 10)
        self.assertEqual(fu["counts"]["mesh_studies_passed"], 6)
        self.assertEqual(fu["counts"]["lift_gci_passed"], 5)
        self.assertEqual(fu["counts"]["drag_gci_passed"], 1)
        self.assertEqual(fu["tmr"]["counts"]["cases"], 7)
        self.assertEqual(fu["tmr"]["counts"]["converged"], 4)
        self.assertEqual(fu["tmr"]["counts"]["pressure_flags"], 0)
        self.assertEqual(fu["transfer"]["retrospective_both"], 15)
        self.assertEqual(fu["transfer"]["new_both"], 38)
        self.assertEqual(fu["transfer"]["extension_both"], 10)
        self.assertEqual(fu["transfer"]["failures"], 0)
        self.assertGreater(fu["transfer"]["gregory_raw_inside"], fu["transfer"]["gregory_cal_inside"])
        self.assertTrue(fu["uncertainty"]["partial_only"])
        self.assertEqual(fu["handbook_counts"], dict(recorded=15, partial=20, open=8))
        self.assertTrue(fu["blockers"])

    def test_tampered_followup_record_is_withheld(self):
        for mutator in (
            lambda d: d.__setitem__("certified", True),
            lambda d: d["su2_low_mach"]["counts"].__setitem__("mesh_studies_passed", 10),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                shutil.copytree(q.DATA, folder, dirs_exist_ok=True)
                record = folder / "airfoil_followup.json"
                contents = q.read(record)
                mutator(contents)
                record.write_text(json.dumps(contents), encoding="utf-8")
                index = q.read(folder / "checksums.json")
                index[record.name] = q.sha(record)
                (folder / "checksums.json").write_text(json.dumps(index), encoding="utf-8")
                data = suite.load_scorecard(folder)
                self.assertEqual(data["status"], "incomplete")
                self.assertIsNone(data["followup"])

    def test_followup_handbook_keeps_authority_and_uncertainty_open(self):
        matrix = q.read(q.DATA / "airfoil_followup_handbook.json")["records"]
        self.assertEqual(len(matrix), 43)
        self.assertEqual(len({r["id"] for r in matrix}), 43)
        by_id = {r["id"]: r["status"] for r in matrix}
        for open_id in (9, 14, 18, 29, 33, 36, 37, 39):
            self.assertEqual(by_id[open_id], "open")

    def test_desktop_bundle_resources_load_scorecard_in_isolation(self):
        import tomllib
        cargo = tomllib.loads((q.ROOT / "desktop/Cargo.toml").read_text(encoding="utf-8"))
        resources = cargo["package"]["metadata"]["rune"]["bundle"]["resources"]
        bundled = []
        for entry in resources:
            src_rel = entry.split(":", 1)[0]
            if "benchmarks/validation/" in src_rel:
                bundled.append((q.ROOT / "desktop" / src_rel).resolve())
        self.assertGreaterEqual(len(bundled), 15)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for path in bundled:
                self.assertTrue(path.is_file(), f"Missing bundled resource: {path}")
                shutil.copy2(path, folder / path.name)
            data = suite.load_scorecard(folder, root=folder)
            self.assertEqual(data["status"], "unvalidated")
            self.assertEqual(data["warnings"], [])
            self.assertIsNotNone(data["campaign"])
            self.assertIsNotNone(data["crosscheck"])
            self.assertIsNotNone(data["screening"])
            self.assertIsNotNone(data["followup"])
