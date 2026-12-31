"""Regression tests for evidence handling. Synthetic inputs never enter the scorecard."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import validation_suite as suite
from backend.agent_kit.ovpipeline import gci_three_grid
from backend.validation_evidence import (
    EQUATIONS, packet_digest, review_airfoil_state, review_history, review_series, sha,
)


class ScorecardTests(unittest.TestCase):
    def test_no_success_from_archive_or_missing_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = suite.load_scorecard(root=Path(tmp))
        self.assertEqual(data["status"], "unvalidated")
        self.assertFalse(data["certified"] or data["validated"])
        self.assertNotIn("passed", data)
        rows = [r for group in data["suites"] for r in group["checks"]]
        self.assertEqual(len(rows), 36)
        self.assertEqual(len(data["diagnostics"]), 9)
        self.assertTrue(all(r["passed"] is None and r["validated"] is False for r in rows))
        self.assertTrue(any(r["settled"] is False and r["within_tolerance"] for r in rows))
        self.assertEqual(data["archive_file_states"]["unavailable"], 30)
        self.assertEqual(next(r for r in rows if r["paper_id"] == "PW06")["reference"], 0.274)

    def test_archived_claims_cannot_promote_themselves(self):
        row = suite.read(suite.DATA / "archive.json")["rows"][0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test").write_text("changed")
            row.update(value_file="test", passed=True, validated=True)
            saved = suite._archive_row(row, root)
            self.assertEqual(saved["file_state"], "changed")
            self.assertIsNone(saved["within_tolerance"])
            self.assertIsNone(saved["passed"])
            self.assertFalse(saved["validated"])
            row.update(value_file="../outside")
            with self.assertRaises(ValueError):
                suite._archive_row(row, root)

    def test_missing_or_changed_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(suite.load_scorecard(folder)["status"], "incomplete")
            shutil.copytree(suite.DATA, folder, dirs_exist_ok=True)
            (folder / "ladson_review.json").write_text('{"validated":true}')
            data = suite.load_scorecard(folder)
            self.assertEqual(data["status"], "incomplete")
            self.assertTrue(data["warnings"])
            self.assertIsNone(data["campaign"])
            self.assertIsNone(data["crosscheck"])

    def test_frozen_campaign_exposes_failures(self):
        data = suite.load_scorecard()
        gpu, su2 = data["campaign"], data["crosscheck"]
        self.assertEqual(gpu["gate_counts"]["force_stationarity"], 12)
        self.assertEqual(gpu["gate_counts"]["equations"], 0)
        self.assertEqual(gpu["pressure_flags"], 12)
        self.assertEqual(set(gpu["residual_summary"]), set(EQUATIONS))
        self.assertEqual(gpu["runs"], 15)
        self.assertEqual(gpu["converged"], 0)
        self.assertEqual(su2["gpu_manifest_sha256"], gpu["manifest_sha256"])
        self.assertEqual((su2["completed"], su2["both"]), (15, 0))
        self.assertEqual(len(gpu["cases"]), 5)
        for case in gpu["cases"]:
            self.assertEqual(len(case["grids"]), 3)
            for response in ("lift", "drag"):
                self.assertIsNone(case["metrics"][response]["refinement"]["gci_fine_pct"])
        with tempfile.TemporaryDirectory() as tmp:
            report = suite.write_report(data, Path(tmp) / "report.md").read_text(encoding="utf-8")
        self.assertIn("0 of 10", report)
        self.assertIn("SU2 completed 15", report)
        self.assertIn("No certification", report)
        self.assertNotIn("97.6%", report)

    def test_bench_endpoint_serializes_diagnostics(self):
        from backend import server
        with mock.patch.object(server.hardware, "detect", return_value={}), \
             mock.patch.object(server.agents, "bench", return_value=[]):
            response = json.loads(json.dumps(server.api_bench(), allow_nan=False))
        self.assertEqual(response["validation"]["schema_version"], 2)
        self.assertFalse(response["validation"]["validated"])


class NumericalTests(unittest.TestCase):
    def test_primitive_recovery_from_gauge_energy(self):
        import numpy as np
        mesh = np.zeros((2, 3, 2))
        state = np.array([[1., .3, 0., .045, 0.], [1., 0., 0., .5, 0.]])
        diagnostics = review_airfoil_state(state, mesh, .3)
        self.assertEqual(diagnostics, review_airfoil_state(state.reshape(1, 2, 5), mesh, .3))
        with self.assertRaisesRegex(ValueError, "state does not match"):
            review_airfoil_state(state.reshape(2, 1, 5), mesh, .3)
        self.assertAlmostEqual(diagnostics["min_temperature_relative"], 1.)
        self.assertEqual(diagnostics["peak_cell_ij"], [0, 1])
        self.assertEqual(diagnostics["cells_above_inlet_total"], 1)
        state[0, 3] = -10
        with self.assertRaisesRegex(ValueError, "pressure"):
            review_airfoil_state(state, mesh, .3)

    def test_refinement_with_unequal_ratios(self):
        for counts in [(1600, 400, 100), (3600, 900, 100)]:
            values = tuple(1 + 1.6 / n for n in counts)
            check = gci_three_grid(counts, values, 2, converged=(True,) * 3)
            self.assertTrue(check["passed"])
            self.assertAlmostEqual(check["apparent_order_p"], 2)
            self.assertAlmostEqual(check["extrapolated"], 1)
            self.assertAlmostEqual(check["gci_fine_pct"], 125 * (values[0] - 1) / values[0])

    def test_grid_study_refuses_unreliable_extrapolation(self):
        counts = (1600, 400, 100)
        for values in ((1, 1, 1), (1, 0.99, 1.01), (1, 1.2, 1.21), (0, 1, 5)):
            check = gci_three_grid(counts, values, 2, converged=(True,) * 3)
            self.assertIsNone(check["gci_fine_pct"])
            self.assertFalse(check["passed"])
        for evidence in (None, (True, False, True), (1, 1, 1)):
            check = gci_three_grid(counts, (1.001, 1.004, 1.016), 2, converged=evidence)
            self.assertEqual(check["kind"], "convergence unverified")
        self.assertFalse(gci_three_grid((102, 101, 100), (1, 2, 4), 2, converged=(True,) * 3)["passed"])
        for bad in (float("nan"), True, float("inf")):
            with self.assertRaises(ValueError):
                gci_three_grid(counts, (1, bad, 4), 2, converged=(True,) * 3)

    def setUp(self):
        self.plan = suite.read(suite.DATA / "ladson.json")
        self.rows = [dict(iteration=i*50, residual_rel=1e-7, lift=1, drag=0.01,
                          moment=0, sampled_clipped_cells=0, y_plus=0.4,
                          **dict.fromkeys(EQUATIONS, 1 if i == 1 else 1e-6)) for i in range(1, 21)]
        self.result = dict(self.rows[-1], steps=1000, settled=True)

    def test_five_equations_and_other_independent_gates(self):
        self.assertTrue(review_history(self.rows, self.result, self.plan)["converged"])
        for key, value in [*( (eq, 0.1) for eq in EQUATIONS ), ("lift", 2),
                           ("drag", 1), ("sampled_clipped_cells", 1), ("y_plus", 10)]:
            with self.subTest(key=key):
                rows = self.rows[:-2] + [self.rows[-2] | {key: value}, self.rows[-1]]
                self.assertFalse(review_history(rows, self.result, self.plan)["converged"])

    def test_reject_inconsistent_histories(self):
        for change in ({"iteration": 1}, {"energy": float("nan")}, {"mass": -1}, {"sa": 0}):
            with self.assertRaises(ValueError):
                review_history([self.rows[0] | change] + self.rows[1:], self.result, self.plan)
        with self.assertRaises(ValueError):
            review_history(self.rows, self.result | {"drag": 0}, self.plan)
        with self.assertRaises(ValueError):
            review_history(self.rows[:-1], self.result, self.plan)


class SeriesTests(unittest.TestCase):
    """Construct a synthetic scalar response, including raw traces and a separate review record."""

    def put(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return {"file": name, "sha256": sha(path)}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        conditions = [1, 2, 3]
        common = dict(geometry="coupon", model="test", solver_version="v1",
                      condition_name="loading", condition_unit="N", units={"x": "mm"})
        observations = [dict(condition=x, values={"x": dict(unit="mm", value=x, experimental_allowance=.005)})
                        for x in conditions]
        self.protocol = dict(common, intended_use="synthetic regression fixture", reference_type="experiment",
                             source=self.put("source", "fixture"), reference_locator="table 1",
                             observations=self.put("obs", observations), operator="A", reviewer="B",
                             limits={"x": .03}, dimension=2, conditions=conditions, window_samples=10,
                             residual_limits={"equilibrium": 1e-4}, balance_limits={"force": .001})
        self.cases = []
        for x in conditions:
            solutions = []
            for n in (100, 400, 1600):
                mesh = self.put(f"mesh-{n}", {"synthetic": n})
                mean = x + 1.6/n
                samples = [dict(iteration=i, norms={"equilibrium": 1 if i == 1 else 1e-6},
                                imbalances={"force": 1e-5}, values={"x": mean}) for i in range(1, 21)]
                trace = self.put(f"trace-{x}-{n}", dict(mesh_sha256=mesh["sha256"], condition=x,
                                                      samples=samples, stride=1))
                gates = dict.fromkeys(["equations", "stationarity", "conservation",
                                       "physical_consistency", "mesh_quality"], True)
                solutions.append(self.put(f"solution-{x}-{n}", dict(
                    common, cells=n, mesh=mesh, means={"x": mean}, history=trace, gates=gates,
                    steps=20, condition=x)))
            self.cases.append(dict(condition=x, solutions=solutions, held_out=True, matched_setup=True,
                                   input_allowance={"x": .002}, iteration_allowance={"x": .001}))

    def review(self):
        self.protocol["review"] = self.put("review", dict(decision="reviewed", reviewer="B",
                                                         scope_sha256=packet_digest(self.protocol, self.cases)))
        return review_series(self.protocol, self.cases, self.root)

    def test_review_is_scoped_and_never_certifies(self):
        reviewed = self.review()
        self.assertTrue(reviewed["eligible_for_review"])
        self.assertFalse(reviewed["certified"])
        self.assertEqual(len(reviewed["comparisons"]), 3)
        self.assertAlmostEqual(reviewed["comparisons"][0]["margin"], .03 - .001 - .008 - .00125)
        self.cases[0]["input_allowance"]["x"] = .03
        with self.assertRaisesRegex(ValueError, "review does not cover"):
            review_series(self.protocol, self.cases, self.root)
        self.assertFalse(self.review()["eligible_for_review"])

    def test_reject_self_review_and_nonexperimental_targets(self):
        for key, value in (("reviewer", " a "), ("conditions", [1, 2]), ("conditions", [1, 1, 3]),
                           ("reference_type", "simulation"), ("dimension", True), ("units", {"x": "m"})):
            with self.subTest(key=key), mock.patch.dict(self.protocol, {key: value}):
                with self.assertRaises(ValueError):
                    self.review()

    def test_reject_missing_mixed_or_reused_data(self):
        point = self.cases[0]
        for key, value in (("held_out", False), ("matched_setup", False), ("condition", True),
                           ("solutions", point["solutions"][:2]), ("solutions", point["solutions"][:1]*3)):
            with self.subTest(key=key), mock.patch.dict(point, {key: value}):
                with self.assertRaises(ValueError):
                    self.review()
        (self.root / "mesh-100").write_text("replaced")
        with self.assertRaisesRegex(ValueError, "missing or changed"):
            self.review()

    def test_recompute_trace_checks_even_for_an_asserted_pass(self):
        for field in ("norms", "imbalances", "values"):
            with self.subTest(field=field):
                solutions = self.cases[0]["solutions"]
                solution = suite.read(self.root / solutions[0]["file"])
                history = suite.read(self.root / "trace-1-100")
                row = history["samples"][-1][field]
                row[next(iter(row))] = 10
                solution["history"] = self.put("bad", history)
                solutions[0] = self.put("changed", solution)
                with self.assertRaises(ValueError):
                    self.review()


if __name__ == "__main__":
    unittest.main()
