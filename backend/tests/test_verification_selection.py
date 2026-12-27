"""Regression tests for selective engineering verification."""

import contextlib
import io
import unittest
from unittest.mock import patch

from backend.tests import test_engineering_analyses as suite


class VerificationSelectionTests(unittest.TestCase):
    def test_group_and_check_selection_are_deduplicated(self):
        args = suite._parse_suite_args(
            ["--reuse-runs", "--group", "mechanical", "--group", "fields", "--only", "4"]
        )
        self.assertEqual(args.only, [1, 2, 4, 5, 6, 11])
        self.assertEqual(args.report.name, "verification_partial.json")

    def test_only_full_run_defaults_to_the_workbench_report(self):
        self.assertEqual(suite._parse_suite_args([]).report, suite.DEFAULT_REPORT)
        self.assertNotEqual(suite._parse_suite_args(["--reuse-runs"]).report, suite.DEFAULT_REPORT)

    def test_partial_run_cannot_replace_the_workbench_report(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            suite._parse_suite_args(["--group", "electronics", "--report", str(suite.DEFAULT_REPORT)])

    def test_parallel_evaluation_needs_fresh_timings(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            suite._parse_suite_args(["--group", "workflow", "--reuse-runs"])

    def test_reused_runs_report_parallel_evaluation_as_skipped(self):
        with patch("backend.server.sync_ledger", return_value=[]), patch.object(
            suite, "_load_runs", return_value={}
        ), patch.object(suite, "_run_check", return_value={
            "status": "PASS", "assertions_passed": 1, "assertions_total": 1, "duration_s": 0,
        }), contextlib.redirect_stdout(io.StringIO()):
            report = suite.run_suite(regenerate=False, only=[8, 13])
        self.assertEqual([item["id"] for item in report["skipped_checks"]], [8])
        self.assertEqual(report["summary"], {"total": 1, "passed": 1, "failed": 0, "status": "PASS", "scope": "partial"})
        self.assertTrue(report["command"].endswith("--reuse-runs --only 8 --only 13"))
