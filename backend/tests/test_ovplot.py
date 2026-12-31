import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "agent_kit"))
import ovplot

LINE = {"name": "computed", "x": [20, 0, 10], "y": [2, 0, 1]}


class Graph(unittest.TestCase):
    def draw(self, lines, **more):
        with tempfile.TemporaryDirectory() as folder:
            ovplot.graph("lift", "Lift", "Angle (deg)", "CL", lines, folder=folder, **more)
            files = {p.name: p.read_bytes() for p in Path(folder).iterdir()}
        return json.loads(files["lift.json"]), files

    def test_files_are_small_and_the_miss_is_of_the_points_that_can_be_compared(self):
        got, files = self.draw([LINE, {"name": "tunnel", "x": [5, 15, 30], "y": [.6, 1.5, 4], "error": [.1] * 3, "points": True, "of": "computed"}])
        self.assertEqual(sorted(files), ["lift.csv", "lift.json", "lift.pdf", "lift.png", "lift.svg"])
        table = files["lift.csv"].decode("utf-8-sig").splitlines()
        self.assertEqual((table[0], table[1], table[-1]), ("line,Angle (deg),CL,error", "computed,20.0,2.0,", "tunnel,30.0,4.0,0.1"))
        self.assertIn(b"Angle (deg)", files["lift.svg"])  # words stay words, so they can be edited
        self.assertLess(sum(map(len, files.values())), 300_000)
        tunnel = got["lines"][1]
        self.assertAlmostEqual(tunnel["miss"]["percent"], 100 * (.1 ** 2 / 2) ** .5 / 4)
        self.assertEqual((tunnel["miss"]["points"], tunnel["miss"]["all"], tunnel["color"]), (2, 3, 0))

    def test_what_cannot_be_drawn_is_refused(self):
        for lines, log in (([{**LINE, "y": [1, 2]}], ""), ([{**LINE, "y": [1, 2, float("nan")]}], ""), ([LINE, LINE], ""), ([LINE], "x"),
                           ([{**LINE, "error": [1]}], ""), ([{**LINE, "of": "nothing"}], ""), ([{**LINE, "x": [], "y": []}], "")):
            with self.assertRaises(ValueError):
                self.draw(lines, log=log)


if __name__ == "__main__":
    unittest.main()
