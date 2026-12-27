"""A solver is only kept when it is better, general and measured by somebody else."""

import contextlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from backend import evolve
from backend.agent_kit import ovevolve

JUDGE = '''WHAT = "Decay of a warm body in cold air"
SOURCE = "Exact solution, Newton's law of cooling"
TARGET = 0.001
CASES = [{"k": 0.5, "t": 2.0}, {"k": 0.1, "t": 5.0}, {"k": 1.5, "t": 1.0, "control": True}]


def exact(case):
    import math
    return math.exp(-case["k"] * case["t"])


def check(case, answer):
    return ["It warms up by itself"] if answer > 1 else []
'''
EULER = "def solve(case):\n    y = 1.0\n    for _ in range({n}):\n        y -= case['k'] * case['t'] / {n} * y\n    return y\n"
FITTED = "def solve(case):\n    return {0.5: 0.36787944, 0.1: 0.60653066}.get(case['k'], 0.9)\n"


class EvolveTests(unittest.TestCase):
    def setUp(self):
        self.goal = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.goal, ignore_errors=True)
        methods, evolve.METHODS = evolve.METHODS, self.goal / "kept"
        self.addCleanup(setattr, evolve, "METHODS", methods)
        here = contextlib.chdir(self.goal)
        here.__enter__()
        self.addCleanup(here.__exit__, None, None, None)
        Path("evolve/cooling").mkdir(parents=True)
        Path("evolve/cooling/judge.py").write_text(JUDGE, encoding="utf-8")

    def attempt(self, code, why="x"):
        Path("mine.py").write_text(code, encoding="utf-8")
        return ovevolve.trial("cooling", "mine.py", why)

    def test_only_what_is_better_and_general_passes_and_is_kept(self):
        rows = [self.attempt(EULER.format(n=4)), self.attempt("def solve(case):\n    return 1 / 0\n"), self.attempt("def solve(case):\n    return 2.0\n"), self.attempt(FITTED)]
        self.assertEqual([(r["better"], r["passed"], bool(r["crash"]), bool(r["broken"])) for r in rows], [(True, False, False, False), (False, False, True, False), (False, False, False, True), (True, False, False, False)])
        self.assertIn("not general yet", Path("evolve/cooling/NEXT.md").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(RuntimeError, "no solver that passed"):
            ovevolve.load("evolve/cooling")
        self.assertEqual(evolve.keep(self.goal), [])
        self.assertTrue(self.attempt(EULER.format(n=4000))["passed"])
        self.assertAlmostEqual(ovevolve.load("evolve/cooling").solve({"k": 0.5, "t": 2.0}), 0.3679, 3)
        self.assertEqual([len(s["rounds"]) for s in evolve.shown(self.goal)], [5])
        self.assertEqual((evolve.keep(self.goal), evolve.keep(self.goal)), (["cooling"], []))
        later = self.goal / "later"
        later.mkdir()
        self.assertIn("methods/cooling: Decay of a warm body", evolve.offer(later))
        self.assertTrue(ovevolve.load(later / "methods" / "cooling"))

    def test_the_judge_stays_as_it_was_and_a_changed_solver_is_not_trusted(self):
        self.attempt(EULER.format(n=4))
        judge = Path("evolve/cooling/judge.py")
        judge.write_text(JUDGE.replace("0.001", "0.9"), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "judge.py changed"):
            self.attempt(EULER.format(n=8))
        judge.write_text(JUDGE, encoding="utf-8")
        self.attempt(EULER.format(n=4000))
        Path("evolve/cooling/solver.py").write_text("def solve(case):\n    return 0.5\n", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            ovevolve.load("evolve/cooling")
        self.assertEqual(evolve.keep(self.goal), [])


if __name__ == "__main__":
    unittest.main()
