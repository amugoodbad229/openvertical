"""PYTHONPATH=. uv run --project backend python -m unittest backend.tests.test_terminal"""
import io
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import __main__ as terminal

ROOT = Path(__file__).resolve().parents[2]
TOOL = {"id": "a", "title": "CAD", "label": "Models", "disk": 1000, "state": "ready", "done": 0, "total": 0}
GOAL = {"id": "a", "goal": "A bracket", "title": "", "status": "running", "stage": "simulate", "created_at": "2026-12-24T05:00:00+00:00",
        "loop": [{"stage": "simulate", "attempt": 2, "at": "2026-12-24T05:00:00+00:00", "parts": [{"status": "running"}, {"status": "running"}, {"status": "passed"}]}]}


def draw(goals=(), tools=(TOOL,), agents=(), t=0.0, width=90):
    return terminal.screen({"url": "http://127.0.0.1:8000", "agents": agents, "tools": list(tools), "goals": list(goals)}, t, width)


class TerminalTests(unittest.TestCase):
    def test_every_state_fits_the_window(self):
        odd = [{**GOAL, "status": s, "stage": g, "title": "長い名前" * 40} for s in ("running", "queued", "waiting", *terminal.ENDS) for g in (None, "design", "audit")]
        busy = {**TOOL, "state": "working", "done": 300, "total": 1000}
        for width in (60, 90, 200):
            for t in (0.0, 0.9, 7.3):
                for tools in ([TOOL], [busy, TOOL], [{**TOOL, "state": "failed"}], [{**TOOL, "state": "waiting"}]):
                    for line in draw(odd, tools, None, t, width):
                        self.assertLessEqual(terminal.wide(line), width, line)

    def test_a_goal_says_what_runs_at_once(self):
        self.assertIn("Simulate · 2 of 3 running", "\n".join(draw([GOAL])))
        self.assertIn("round 2", "\n".join(draw([{**GOAL, "loop": [{**GOAL["loop"][0], "parts": []}]}])))

    def test_a_title_cannot_steer_the_terminal(self):
        line = terminal.goal({**GOAL, "title": "\x1b]0;taken\x07\x1b[2J\nnext"}, 0, 90)
        self.assertNotRegex(terminal.SGR.sub("", line), r"[\x00-\x1f]")

    def test_no_color_is_respected(self):
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertNotIn("\x1b", "\n".join(draw([GOAL])))

    def test_redraws_in_place_and_keeps_warnings(self):
        view = terminal.Screen("http://127.0.0.1:8000", io.StringIO())
        view.show()
        view.said.append("a warning")
        view.show()
        first, second = view.out.getvalue().split("\x1b[J")[:2]
        self.assertTrue(second.startswith(f"\x1b[{first.count(chr(10))}A\ra warning"))

    def test_shows_goals_at_work_and_those_that_ended_since_the_start(self):
        view = terminal.Screen("http://127.0.0.1:8000", io.StringIO())
        rows = [{**GOAL, "id": "live"}, {**GOAL, "id": "now", "status": "verified", "stage_at": "2999-01-01T00:00:00+00:00"}, {**GOAL, "id": "old", "status": "verified"}]
        with patch.object(terminal.goal_runs, "_all", lambda: rows), patch.object(view.over, "wait", side_effect=[False, True]):
            view.look()
        self.assertEqual([g["id"] for g in view.state["goals"]], ["live", "now"])

    def test_the_packages_hold_every_file_the_service_needs(self):
        listed = (ROOT / "desktop/Cargo.toml").read_text(encoding="utf-8")
        for path in (ROOT / "backend/agent_kit").rglob("*.*"):
            if "__pycache__" not in path.parts and not path.name.startswith("__"):  # a leftover of a mesher
                self.assertIn(path.relative_to(ROOT).as_posix() + ":", listed)
        used = {"server"}
        for _ in range(4):
            used |= {name.strip() for module in used if (code := ROOT / f"backend/{module}.py").exists()
                     for names in re.findall(r"^from backend import (.+)|^from backend\.(?!agent_kit)(\w+) import", code.read_text(encoding="utf-8"), re.M) for name in ",".join(names).split(",") if name.strip()}
        for module in used:
            self.assertIn(f"backend/{module}.py:", listed)


if __name__ == "__main__":
    unittest.main()
