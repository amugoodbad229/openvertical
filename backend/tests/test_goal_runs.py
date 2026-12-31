from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import agents, goal_runs, search, updates
from backend.server import app

# Stands in for the agent CLI: same stream format, writes the files a real run writes.
# Flags make one stage go wrong the first time, so the loop has something to send back.
FAKE = '''
import json, pathlib, sys
prompt, flags = sys.stdin.read(), sys.argv[1:]
write = lambda name, text: pathlib.Path(name).write_text(text)
fixing = "came back to the" in prompt
SCRIPT = """import json
w = float(open('part.txt').read())
json.dump([{'requirement': 'R1', 'name': 'width', 'measured': w, 'limit': '<= 20', 'pass': w <= 20, 'fix': 'design'},
           {'name': 'own quality', 'measured': 1, 'limit': '%s', 'pass': %s, 'fix': '%s'}], open('%s', 'w'))
"""
if "can you" in prompt.split("</goal>")[0].splitlines()[-1]:
    write("answer.md", "Yes. " + str(sorted(p.name for p in pathlib.Path("previous").glob("*"))))
elif "Plan this goal." in prompt:
    concepts = [{"name": n, "idea": n + " it"} for n in ("Cast", "Print", "Mill")] if "--concepts" in flags else []
    questions = [{"text": "Which bolt?", "options": ["M5", "M6"]}, {"text": "How hot?"}] if "--unsure" in flags and "Answers to your" not in prompt else []
    old = json.loads(pathlib.Path("plan.json").read_text() if pathlib.Path("plan.json").exists() else "{}")
    assert not old.get("questions")
    pathlib.Path("plan.json").write_text(json.dumps({**old, "title": "Spacer", **({"quick": True, "minutes": 60, "requirements": [{"id": "R1", "source": "assumed" if "--own-limit" in flags else "stated"}]} if "--quick" in flags else {}), "steps": [{"id": "s1"}], "concepts": concepts, "questions": questions}), encoding="utf-8-sig")
elif "You are Learn" in prompt:
    write("beam.png", "x")
    write("lesson.md", "Stress is load over area. ![beam](beam.png) ![web](https://a.b/c.png)" + " again" * ("--resume" in flags))
elif prompt.startswith("You are auditing"):
    count = pathlib.Path("audits.txt")
    first = not count.exists()
    count.write_text("x")
    bad = "--audit-rejects" in flags and first
    write("review.json", json.dumps({"requirements": [{"text": "width", "status": "failed" if bad else "verified",
        "fix": "verify", "reason": "only one route"}], "findings": []}))
elif "DESIGN turn" in prompt:
    if "--infeasible" in flags:
        write("infeasible.md", "No spacer can be both.")
    width = 99 if "--never-fits" in flags or ("--too-wide" in flags and not fixing) else 10
    write("part.txt", str(width))
    write("params.json", json.dumps({"width_mm": width}))
    if "--search" in flags:
        # the first size misses its limit, and the widest one that holds it is wanted
        write("design.py", "import json\\nopen('part.txt', 'w').write(str(json.load(open('params.json'))['width_mm']))\\n")
        write("params.json", json.dumps({"width_mm": 40, "colour": "red"})); write("part.txt", "40")
        write("search.json", json.dumps({"vary": {"width_mm": [30 if "--no-size-fits" in flags and not fixing else 5, 60]}, "aim": {"name": "Width", "want": "most"}}))
elif "SIMULATION turn" in prompt and "--dawdles" in flags:
    import time
    write("simulate.py", SCRIPT % ("<= 2", True, "simulate", "simulation.json"))
    time.sleep(60)
elif "SIMULATION turn" in prompt and "--several" in flags:
    # heat and flow each wait until the other has started, so this passes only when they run at the same time
    meet = """import json, pathlib, sys, time
pathlib.Path('%s.on').write_text('')
until = time.time() + 60
while not pathlib.Path('%s.on').exists():
    if time.time() > until: sys.exit('alone')
    time.sleep(.05)
"""
    row = "json.dump([{'name': 'limit', 'measured': 1, 'limit': '<= 2', 'pass': True}], open('simulation_%s.json', 'w'))\\n"
    broken = "--heat-breaks" in flags and not fixing
    write("simulate_heat.py", meet % ("heat", "flow") + ("sys.exit('no convergence')\\n" if broken else "") + row % "heat")
    write("simulate_flow.py", meet % ("flow", "heat") + row % "flow")
    write("simulate_stress.py", "import json\\njson.load(open('simulation_heat.json'))\\n" + row % "stress")
    write("plan.json", json.dumps({"steps": [{"id": "flow", "kind": "simulate"}, {"id": "heat", "kind": "simulate"},
        {"id": "stress", "kind": "simulate", "title": "Hot stress", "depends_on": ["heat", "s1"]}]}))
elif "SIMULATION turn" in prompt:
    slow = "import time; time.sleep(30)\\n" if "--slow-model" in flags and not fixing else ""
    write("simulate.py", slow + SCRIPT % ("<= 2", True, "simulate", "simulation.json"))
elif "VERIFICATION turn" in prompt:
    suspect = "--verify-blames-simulation" in flags and not pathlib.Path("blamed.txt").exists()
    if suspect:
        write("verify.py", "import pathlib\\nfixed = pathlib.Path('blamed.txt').exists()\\npathlib.Path('blamed.txt').write_text('x')\\n"
              + SCRIPT.replace("%s, 'fix'", "fixed, 'fix'") % ("<= 2", "simulate", "checks.json"))
    else:
        write("verify.py", SCRIPT % ("<= 3" if fixing else "<= 2", True, "verify", "checks.json"))
    write("checks.json", '[{"name": "claimed by agent", "pass": true}]')
print(json.dumps({"type": "system", "subtype": "permission_denied", "message": "no permission"}))
print(json.dumps({"type": "assistant", "session_id": "s", "message": {"content": [
    {"type": "tool_use", "name": "Write", "input": {"file_path": "verify.py"}}, {"type": "text", "text": "Done."}]}}))
print(json.dumps({"type": "turn.completed"}))  # how Codex ends a turn; the others skip it
print(json.dumps({"type": "result", "session_id": "s", "is_error": False, "total_cost_usd": 0.5}))
'''


def route(run):
    """The path the work took: stage, and * when an agent worked rather than the service re-running a script."""
    return " ".join(e["stage"] + ("*" if e.get("worked") else "") + ("!" if e["status"] == "failed" else "") for e in run["loop"])


class GoalRunTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.fake = self.root / "fake.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        for patcher in (patch.object(goal_runs, "OUTPUT", self.root / "runs"), patch.object(goal_runs, "RUNS", {}),
                        patch.object(goal_runs.POOL, "submit", lambda fn, *args: fn(*args))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_goal(self, *flags):
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake), *flags]):
            response = TestClient(app).post("/api/goal-runs", json={"goal": "A 10 mm spacer, width under 20 mm"})
        self.assertEqual(response.status_code, 202)
        return goal_runs.detail(response.json()["id"])

    def test_run_computed_outside_the_service(self):
        folder = goal_runs.OUTPUT / ("a" * 32)
        folder.mkdir(parents=True)
        state = folder / "state.json"
        state.write_text(json.dumps({"id": folder.name, "goal": "g", "created_at": "2026", "status": "running", "outside": True}), encoding="utf-8")
        self.assertEqual(goal_runs._all()[0]["status"], "running")
        os.utime(state, (time.time() - 1000,) * 2)  # its script went silent
        self.assertEqual((goal_runs._all()[0]["status"], goal_runs._all()[0]["error"]), ("error", "The calculation stopped."))

    def test_any_goal_runs_and_is_verified_by_rerunning_the_test(self):
        run = self.run_goal()
        self.assertEqual(run["status"], "verified")
        self.assertEqual([c["name"] for c in run["checks"]], ["width", "own quality"])  # not the agent's own claim
        self.assertEqual(route(run), "design* simulate* verify* audit")
        self.assertEqual(run["cost_usd"], 2.5)  # the plan, three stages and the audit

    def test_a_failed_simulation_changes_the_design_and_simulates_again(self):
        run = self.run_goal("--too-wide")
        self.assertEqual(run["status"], "verified")
        self.assertEqual(route(run), "design* simulate*! design* simulate verify* audit")
        self.assertEqual(run["loop"][1]["sent_to"]["design"][0]["measured"], 99)
        self.assertEqual(run["loop"][2]["changed"], {"width_mm": [99, 10]})

    def test_a_size_that_misses_its_limit_is_found_by_searching_and_not_by_an_agent(self):
        with patch.object(goal_runs, "_room", lambda young: True):
            run = self.run_goal("--search")
            self.assertEqual((run["status"], route(run)), ("verified", "design* simulate* verify* audit"))
            found = run["loop"][1]["search"]
            tried = {d["id"]: d for d in found["designs"]}
            self.assertEqual(len(tried), 12)  # eight, then four around the best
            self.assertEqual({d["status"] for d in tried.values()}, {"passed", "failed"})
            won = tried[found["best"]]["params"]["width_mm"]
            self.assertEqual(won, max(d["params"]["width_mm"] for d in tried.values() if d["room"] >= 0.01))
            self.assertTrue(15 < won <= 20)
            self.assertEqual(run["loop"][1]["changed"], {"width_mm": [40, won]})
            self.assertEqual(run["params"], {"width_mm": won, "colour": "red"})
            self.assertEqual(run["checks"][0]["measured"], won)  # the full test measures the design that was built
            self.assertEqual({r["pass"] for r in run["sweep"]}, {True, False})
            self.assertFalse([n for n in run["files"] if n.startswith("designs")])
            self.assertEqual(run["wiring"]["design"], {"tool": "Python", "uses": ["width_mm"], "evolved": []})
            # When no size in the ranges does it, an agent changes something else, and then the sizes are searched again.
            hard = self.run_goal("--search", "--no-size-fits")
        self.assertEqual((hard["status"], route(hard)), ("verified", "design* simulate*! design* simulate verify* audit"))
        self.assertEqual([bool(e.get("search")) for e in hard["loop"]], [False, True, False, True, False, False])
        self.assertIn("0 held every limit", goal_runs._history(hard["loop"]))

    def test_the_best_design_holds_every_limit_before_it_is_light(self):
        vary = {"plate_mm": [3, 10], "ribs": [2, 8, 1]}
        tries = search.spread(vary, 8)
        self.assertEqual(sorted(int((d["plate_mm"] - 3) / 7 * 8 - 1e-9) for d in tries), list(range(8)))  # every part of the range once
        self.assertTrue(all(isinstance(d["ribs"], int) and 2 <= d["ribs"] <= 8 for d in tries))
        self.assertTrue(all(abs(d["plate_mm"] - 9.5) <= 0.9 for d in search.spread(vary, 6, around={"plate_mm": 9.5, "ribs": 3})))
        rows = lambda bend, mass: [{"name": "Bend", "measured": bend, "limit": "<= 0.5", "pass": bend <= 0.5}, {"name": "Mass", "measured": mass, "limit": "report", "pass": True},
                                   {"name": "mesh", "measured": 9, "limit": "<= 5", "pass": False, "fix": "simulate"}]
        aim = {"name": "mass", "want": "least"}
        judged = [{"id": n, "status": "passed", **search.judge(rows(*r), {}, aim)} for n, r in enumerate([(0.6, 1), (0.4, 3), (0.49, 2), (2, 0.5), (0.4999, 1.9)])]
        self.assertEqual([d["pass"] for d in judged], [False, True, True, False, True])
        self.assertEqual(search.best(judged, aim)["id"], 2)  # the lightest touches its limit
        self.assertEqual(search.best([judged[0], judged[4]], aim)["id"], 4)
        self.assertEqual(search.best([judged[0], judged[3]], aim)["id"], 0)  # none holds them: the nearest
        self.assertEqual(search.best(judged, None)["id"], 1)  # nothing to aim for: the most room
        self.assertIsNone(search.read({"vary": {"gone": [1, 2], "name": [1, 2], "flat": [2, 2]}}, {"name": "x", "flat": 2}))

    def test_simulations_of_one_design_run_at_the_same_time(self):
        with patch.object(goal_runs, "_room", lambda young: True), patch.object(goal_runs.os, "cpu_count", lambda: 8):
            run = self.run_goal("--several")
            self.assertEqual(run["status"], "verified")
            entry = run["loop"][1]
            self.assertEqual([(p["step"], p["status"]) for p in entry["parts"]], [("flow", "passed"), ("heat", "passed"), ("stress", "passed")])
            self.assertEqual({r["step"] for r in entry["rows"]}, {"flow", "heat", "stress"})
            self.assertGreaterEqual(entry["parts"][2]["at"], entry["parts"][1]["ended"])  # needs the temperatures
            self.assertEqual([s["status"] for s in run["steps"]], ["done"] * 3)
            self.assertEqual(len(json.loads((goal_runs.folder_of(run["id"]) / "simulation.json").read_text())), 3)
            broken = self.run_goal("--several", "--heat-breaks")
        self.assertEqual(route(broken), "design* simulate*! simulate* verify* audit")
        self.assertEqual([p["status"] for p in broken["loop"][1]["parts"]], ["passed", "failed", "skipped"])
        self.assertEqual([p["name"] for p in broken["loop"][1]["sent_to"]["simulate"]], ["simulate_heat.py did not give a result"])

    def test_low_memory_runs_them_one_after_another(self):
        folder = self.root / "runs" / "x"
        folder.mkdir(parents=True)
        for name in "ab":
            (folder / f"simulate_{name}.py").write_text(f"import json, time; time.sleep(1); json.dump([{{'pass': True}}], open('simulation_{name}.json', 'w'))")
        goal_runs.RUNS["x"], seen = {}, []
        with patch.object(goal_runs, "_room", lambda young: False):
            rows, crash = goal_runs._measure("x", "simulate", seen.append)
        self.assertEqual((len(rows), crash, max(sum(p["status"] == "running" for p in parts) for parts in seen)), (2, {}, 1))

    def test_every_picked_concept_is_built_in_its_own_run(self):
        client = TestClient(app)
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake), "--concepts"]):
            first = client.post("/api/goal-runs", json={"goal": "spacer"}).json()["id"]
            self.assertEqual([c["name"] for c in goal_runs.detail(first)["concepts"]], ["Cast", "Print", "Mill"])
            self.assertEqual(client.post(f"/api/goal-runs/{first}/approve", json={"concepts": []}).status_code, 422)
            client.post(f"/api/goal-runs/{first}/approve", json={"concepts": ["Mill", "Cast"]})
            runs = goal_runs.detail(first)["runs"]
            self.assertEqual([(r["number"], r["concept"]["name"], r["status"]) for r in runs], [(1, "Cast", "verified"), (2, "Mill", "verified")])
            record = (goal_runs.folder_of(runs[1]["id"]) / "plan.md").read_text(encoding="utf-8")
            self.assertIn("Build this concept: Mill. Mill it", record)
            self.assertNotIn("Run 1 ended", record)
            change = client.post("/api/goal-runs", json={"goal": "wider", "parent": first}).json()
        self.assertEqual((change["number"], change["concept"]["name"]), (3, "Cast"))

    def test_a_failed_test_can_send_the_simulation_back(self):
        run = self.run_goal("--verify-blames-simulation")
        self.assertEqual(run["status"], "verified")
        self.assertEqual(route(run), "design* simulate* verify*! simulate* verify audit")

    def test_the_audit_sends_work_back_and_sees_moved_limits(self):
        run = self.run_goal("--audit-rejects")
        self.assertEqual(run["status"], "verified")
        self.assertEqual(route(run), "design* simulate* verify* audit! verify* audit")
        self.assertEqual([e["rows"][0]["pass"] for e in run["loop"] if e["stage"] == "audit"], [False, True])
        self.assertEqual(run["loop"][4]["moved"], ["own quality: limit <= 2 became <= 3"])
        self.assertIn("LIMITS OR CHECKS CHANGED", goal_runs._history(run["loop"]))

    def test_a_report_from_before_the_last_fix_says_so(self):
        run = self.run_goal()
        (goal_runs.OUTPUT / run["id"] / "report.md").write_text("All good.", encoding="utf-8")
        self.assertEqual(goal_runs.detail(run["id"])["report"], "All good.")
        goal_runs._record(run["id"], loop=run["loop"] + [{"stage": "design", "attempt": 2, "status": "running"}])
        self.assertIn("Written before the latest fix", goal_runs.detail(run["id"])["report"])

    def test_the_loop_stops_at_its_limit_and_can_be_continued(self):
        with patch.object(goal_runs, "FIXES", 2):
            run = self.run_goal("--never-fits")
            self.assertEqual((run["status"], run["exhausted"]), ("failed", True))
            self.assertEqual(route(run), "design* simulate*! design* simulate! design* simulate!")
            with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
                goal_runs.resume(run["id"])
        self.assertEqual(goal_runs.detail(run["id"])["status"], "verified")

    def test_a_quick_study_has_few_fixes_and_short_turns(self):
        run = self.run_goal("--quick", "--never-fits")
        self.assertEqual((run["status"], run["exhausted"], run["minutes"]), ("failed", True, goal_runs.MINUTES))
        self.assertEqual(route(run), "design* simulate*! design* simulate! design* simulate!")
        for flags, told, not_told in ((("--quick",), goal_runs.QUICK, goal_runs.PROPORTION), ((), goal_runs.PROPORTION, goal_runs.QUICK)):
            run = self.run_goal("--infeasible", *flags)  # stops after the design turn, whose prompt opens with the rules
            prompt = (goal_runs.OUTPUT / run["id"] / agents.PROMPT_FILE).read_text(encoding="utf-8")
            self.assertEqual((told in prompt, not_told in prompt), (True, False))
        with patch.object(goal_runs, "QUICK_MINUTES", 0.05):  # 3 s
            begun = time.time()
            run = self.run_goal("--quick", "--dawdles")
        self.assertLess(time.time() - begun, 45)
        self.assertEqual((run["status"], route(run)), ("verified", "design* simulate* verify* audit"))

    def test_a_quick_study_reports_a_miss_of_its_own_limit_and_never_hides_it(self):
        run = self.run_goal("--quick", "--own-limit", "--never-fits")
        self.assertEqual((run["status"], route(run)), ("partial", "design* simulate* verify* audit"))
        self.assertFalse(run["checks"][0]["pass"])
        prompt = (goal_runs.OUTPUT / run["id"] / agents.PROMPT_FILE).read_text(encoding="utf-8")
        self.assertIn('"measured": 99', prompt)  # the auditor sees it
        self.assertEqual(self.run_goal("--quick", "--never-fits")["status"], "failed")  # a limit of the goal still counts
        ok, own = {"requirements": [{"status": "verified"}]}, {"requirement": "R1, R2", "pass": False, "fix": "design"}
        self.assertEqual([goal_runs.verdict([own], ok, a) for a in ({"R1", "R2"}, {"R1"}, set())], ["partial", "failed", "failed"])
        self.assertTrue(goal_runs.send_back("verify", [own | {"fix": "simulate"}], assumed={"R1", "R2"}))  # a wrong simulation is always sent back

    def test_an_impossible_goal_stops_with_the_reason(self):
        run = self.run_goal("--infeasible")
        self.assertEqual((run["status"], run["infeasible"]), ("failed", "No spacer can be both."))

    def test_routing_fixes_a_wrong_simulation_before_the_design(self):
        rows = [{"name": "stress", "pass": False, "fix": "design"}, {"name": "mesh", "pass": False, "fix": "simulate"}]
        self.assertEqual(list(goal_runs.send_back("simulate", rows)), ["simulate"])
        self.assertEqual(list(goal_runs.send_back("simulate", [{"pass": False, "fix": "verify"}])), ["design"])
        self.assertEqual(goal_runs.send_back("verify", [{"pass": True}, {"pass": None}]), {})
        self.assertEqual(list(goal_runs.send_back("verify", [], {"verify.py": "crashed"})), ["verify"])

    def test_a_signed_out_agent_says_so_and_another_can_take_over(self):
        refused = {"type": "result", "is_error": True, "api_error_status": 401, "result": "Failed to authenticate. API Error: 401"}
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, "-c", f"print({json.dumps(refused)!r})"]):
            run_id = goal_runs.start("spacer")["id"]
        run = goal_runs.detail(run_id)
        self.assertEqual((run["status"], run["signed_out"]), ("error", True))
        self.assertIn("Claude Code is signed out", run["error"])
        self.assertEqual(run["loop"], [])  # it stopped while planning
        used = []
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): used.append(agent) or [sys.executable, str(self.fake)]):
            TestClient(app).post(f"/api/goal-runs/{run_id}/resume", json={"agent": "codex"})
        self.assertEqual((goal_runs.detail(run_id)["status"], set(used)), ("verified", {"codex"}))

    def test_a_used_up_subscription_pauses_the_run_and_it_goes_on_by_itself(self):
        events = [{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": time.time() + 7200}},
                  {"type": "result", "is_error": True, "api_error_status": 429, "result": "You've hit your 5-hour limit · resets 4am"}]
        used_up = [sys.executable, "-c", "\n".join(f"print({json.dumps(e)!r})" for e in events)]
        with patch.object(goal_runs, "agent_command", lambda *a, **k: used_up):
            run_id, other = (goal_runs.start("spacer")["id"] for _ in range(2))
        run = goal_runs.detail(run_id)
        self.assertEqual(run["status"], "error")
        self.assertAlmostEqual(run["resumes_at"], time.time() + 7260, delta=30)
        self.assertRegex(run["error"], r"goes on by itself at (\d\d \w+, )?\d\d:\d\d")
        goal_runs.stop(other)
        with patch.object(goal_runs, "agent_command", lambda *a, **k: [sys.executable, str(self.fake)]):
            goal_runs.wake()
            self.assertEqual(goal_runs.detail(run_id)["status"], "error")  # too early
            goal_runs.RUNS.clear()  # the service was restarted meanwhile
            with patch.object(goal_runs.time, "time", lambda now=time.time(): now + 7300):
                goal_runs.wake()
        run = goal_runs.detail(run_id)
        self.assertEqual((run["status"], run["error"], run["resumes_at"]), ("verified", None, None))
        self.assertEqual(goal_runs.detail(other)["status"], "stopped")  # stopped by the engineer, so it stays so

    def test_every_agents_stream_is_understood(self):
        """One short turn from each: a command, an answer, and how it ends. Shapes copied from real output."""
        turns = {
            "claude": [{"type": "assistant", "session_id": "s", "message": {"content": [
                           {"type": "tool_use", "name": "Bash", "input": {"command": "uv run a.py"}}, {"type": "text", "text": "done"}]}},
                       {"type": "result", "session_id": "s", "is_error": False, "total_cost_usd": 0.5}],
            "codex": [{"type": "thread.started", "thread_id": "s"},
                      {"type": "item.completed", "item": {"type": "command_execution", "command": "uv run a.py"}},
                      {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}, {"type": "turn.completed"}],
            "opencode": [{"type": "tool_use", "sessionID": "s", "part": {"tool": "bash", "state": {"input": {"command": "uv run a.py"}}}},
                         {"type": "step_finish", "sessionID": "s", "part": {"reason": "tool-calls", "cost": 0.2}},
                         {"type": "text", "sessionID": "s", "part": {"text": "done"}},
                         {"type": "step_finish", "sessionID": "s", "part": {"reason": "stop", "cost": 0.3}}],
            "pi": [{"type": "session", "id": "s"},
                   {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": "overloaded"}},
                   {"type": "message_end", "message": {"role": "assistant", "usage": {"cost": {"total": 0.5}}, "content": [
                       {"type": "toolCall", "name": "bash", "arguments": {"command": "uv run a.py"}}, {"type": "text", "text": "done"}]}},
                   {"type": "agent_settled", "aborted": False}],
            "agy": [{"event": "init", "conversation_id": "s"},
                    {"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE", "tool_name": "run_command",
                                                             "tool_info": {"parameters": {"CommandLine": "uv run a.py"}}}},
                    {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "ACTIVE", "text_delta": "do"}},
                    {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE", "text_delta": "ne"}},
                    {"event": "result", "result": {"status": "SUCCESS"}}],
            "dsh": [{"type": "session", "sessionId": "s"}, {"type": "tool_call", "tool": "bash", "input": {"command": "uv run a.py"}},
                    {"type": "text", "text": "done"}, {"type": "final", "reason": {"kind": "completed"}, "text": "done"}],
        }
        failures = {
            "claude": {"type": "result", "is_error": True, "api_error_status": 401, "result": "API Error: 401"},
            "codex": {"type": "turn.failed", "error": {"message": "401 Unauthorized"}},
            "opencode": {"type": "error", "error": {"name": "APIError", "data": {"message": "Invalid key", "statusCode": 401}}},
            "agy": {"event": "result", "result": {"status": "ERROR", "error": "401"}},
            "dsh": {"type": "final", "reason": {"kind": "error", "error": {"message": "401: bad key", "code": "AUTH"}}},
        }
        self.assertEqual(set(turns), set(agents.AGENTS))
        for name, events in turns.items():
            stream, seen = agents.Stream(name), []
            for event in events:
                self.assertIsNone(stream.result, name)
                seen += [item["text"] for item in stream.read(event)]
            self.assertEqual((seen, stream.session, stream.result["error"]), (["uv run a.py", "done"], "s", None), name)
            self.assertEqual(stream.result["cost"], 0.5 if name in ("claude", "opencode", "pi") else 0, name)
        for name, event in failures.items():
            stream = agents.Stream(name)
            self.assertEqual((list(stream.read(event)), stream.result["signed_out"]), ([], True), name)
        limit = agents.Stream("agy")
        limit.read({"event": "result", "result": {"status": "ERROR", "error": "Quota reached. Resets in 87h."}})
        self.assertEqual((limit.result["error"], limit.result["signed_out"]), ("Quota reached. Resets in 87h.", False))
        for command in ("uv run a.py", '"C:\\Apps\\pwsh.exe" -NoProfile -Command \'uv run a.py\'', '"C:\\Apps\\pwsh.exe" -Command "uv run a.py"', "/bin/bash -lc 'uv run a.py'", "bash -c 'uv run a.py'"):
            told = list(agents.Stream("codex").read({"type": "item.completed", "item": {"type": "command_execution", "command": command}}))
            self.assertEqual(told[0]["text"], "uv run a.py", command)
        self.assertAlmostEqual(limit.result["resets"], time.time() + 87 * 3600, delta=30)
        for text, hours in (("You've hit your usage limit. Try again in 2 days 3 hours 30 minutes.", 51.5), ("Quota reached. Resets in 1h30m.", 1.5)):
            self.assertAlmostEqual(agents._limit(text, None)["resets"], time.time() + hours * 3600, delta=30)
        self.assertEqual(agents._limit("429: too many requests, slow down", None), {"limit": False, "resets": None})

    def test_attached_files_reach_the_agent_and_stay_with_the_thread(self):
        client = TestClient(app)
        with patch.object(goal_runs, "INBOX", self.root / "inbox"), \
                patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
            up = lambda name, body: client.post("/api/attachments", params={"name": name}, content=body).json()
            photo = up("..\\..\\bracket.png", b"one")
            self.assertEqual((photo["name"], photo["size"]), ("bracket.png", 3))
            first = client.post("/api/goal-runs", json={"goal": "like the photo", "attachments": [photo["id"]]}).json()
            again = client.post("/api/goal-runs", json={"goal": "x", "parent": first["id"], "attachments": [photo["id"]]})
            self.assertEqual(again.status_code, 422)  # already used
            self.assertEqual(client.post("/api/goal-runs", json={"goal": "x", "attachments": ["../.."]}).status_code, 422)
            second = client.post("/api/goal-runs", json={"goal": "and this", "parent": first["id"],
                                                         "attachments": [up("bracket.png", b"two")["id"]]}).json()
            with patch.object(goal_runs, "MAX_FILE", 2):
                self.assertEqual(client.post("/api/attachments", params={"name": "big"}, content=b"333").status_code, 413)
        folder = goal_runs.folder_of(second["id"])
        self.assertEqual([goal_runs.detail(r["id"])["attachments"] for r in (first, second)], [["bracket.png"], ["bracket (2).png"]])
        self.assertEqual((folder / "attachments" / "bracket (2).png").read_bytes(), b"two")
        self.assertIn("- attachments/bracket.png", goal_runs._full_goal(goal_runs._row(second["id"])))
        self.assertEqual(list((self.root / "inbox").glob("*")), [])

    def test_agents_run_without_the_persons_own_add_ons(self):
        with patch.object(agents.shutil, "which", lambda name: name), \
                patch.object(agents, "UV_CACHE", self.root / "uv"), patch.object(agents, "TEMP", self.root / "tmp"):
            codex, claude = agents.command("codex"), agents.command("claude")
            env = agents.run_environment("codex")
            pi = agents.command("pi")
        with patch.object(agents, "HOMES", self.root / "home"):
            opencode = agents.run_environment("opencode")
        self.assertTrue(opencode["HOME"].startswith(str(self.root)) and "deny" in opencode["OPENCODE_CONFIG_CONTENT"])
        self.assertIn("--no-mcp", pi)
        self.assertIn("--ignore-user-config", codex)
        self.assertEqual((codex[-1], env["TEMP"], (self.root / "tmp").is_dir()), ("-", str(self.root / "tmp"), True))
        self.assertIn("--strict-mcp-config", claude)
        self.assertIn("guard.py", claude[claude.index("--settings") + 1])

    def test_login_probes_are_read_without_account_details(self):
        signed_in = '{"loggedIn": true, "subscriptionType": "pro", "orgName": "someone@example.com"}'
        for name, code, output, state in (("claude", 0, signed_in, "ready"), ("claude", 1, '{"loggedIn": false}', "signed_out"),
                                          ("codex", 0, "Logged in using ChatGPT", "ready"), ("codex", 1, "Not logged in", "signed_out"),
                                          ("agy", 0, "gemini-pro", "ready"), ("agy", 0, "Please sign in", "signed_out")):
            self.assertEqual(agents._state(name, code, output), state, output)

    def test_requests_that_waited_share_one_look_at_the_agents(self):
        looks = []
        with patch.object(agents, "_probe", lambda name: (looks.append(name), time.sleep(0.2)) and {"id": name}), \
                patch.dict(agents._CACHE, {"at": 0.0, "rows": []}), ThreadPoolExecutor(5) as pool:
            rows = list(pool.map(lambda _: agents.detect(True), range(5)))
        self.assertEqual((len(looks), len(rows[4])), (len(agents.AGENTS), len(agents.AGENTS)))

    def test_nothing_but_the_app_is_needed(self):
        no_gpu = {
            "os": {"system": "win32-x64", "name": "Windows", "version": "11", "arch": "x64", "short": "Windows 11 x64"},
            "cpu": {"model": "Test CPU", "short": "Test CPU", "cores": 4, "threads": 8, "summary": "Test CPU 4c/8t"},
            "gpu": {"found": False, "model": "", "short": "No GPU", "vendor": "none", "vram_gb": 0.0, "backend": "CPU", "summary": "CPU only"},
            "gpus": [],
            "ram": {"gb": 16, "gib": 16, "short": "16 GB RAM"},
        }
        with patch.object(agents.hardware, "detect", lambda: no_gpu), patch.object(agents.shutil, "which", lambda name: name if name == "uv" else None), \
                patch.dict(agents.os.environ, {"ProgramFiles": str(self.root)}):
            rows = TestClient(app).get("/api/bench").json()["bench"]
            told = agents.machine()
        self.assertEqual([(r["id"], r["found"]) for r in rows], [("os", True), ("cpu", True), ("gpu", False), ("ram", True)])
        self.assertIn("KiCad is not installed", told)
        self.assertNotIn("matlab", told)

    def test_verdict_never_passes_without_evidence(self):
        ok = {"requirements": [{"status": "verified"}]}
        self.assertEqual(goal_runs.verdict([], ok), "failed")
        self.assertEqual(goal_runs.verdict([{"pass": "true"}], ok), "failed")
        self.assertEqual(goal_runs.verdict([{"pass": True}], None), "partial")
        self.assertEqual(goal_runs.verdict([{"pass": None}], ok), "partial")
        self.assertEqual(goal_runs.verdict([{"pass": True}], {"requirements": [{"status": "failed"}]}), "failed")
        self.assertEqual(goal_runs.verdict([{"pass": True}], ok), "verified")

    def test_agent_failure_is_reported(self):
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, "-c", "pass"]):
            row = goal_runs.start("anything")
        self.assertEqual(goal_runs.detail(row["id"])["status"], "error")

    def test_an_agents_own_claims_are_not_shown_as_results(self):
        claim = """open('checks.json', 'w').write('[{"name": "x", "pass": true}]')"""
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, "-c", claim]):
            row = goal_runs.start("spacer")
        run = goal_runs.detail(row["id"])
        self.assertEqual((run["status"], run["checks"]), ("error", []))

    def test_a_turn_over_the_time_limit_says_so(self):
        hang = [sys.executable, "-c", "import time; time.sleep(30)"]
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): hang), patch.object(goal_runs, "SILENT", 1):
            row = goal_runs.start("anything")
        self.assertIn("gave no answer", goal_runs.detail(row["id"])["error"])
        busy = [sys.executable, "-c", "import time; print('{}', flush=True); time.sleep(30)"]
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): busy), patch.object(goal_runs, "TIMEOUT", 1):
            row = goal_runs.start("anything")
        self.assertIn("limit for one agent turn", goal_runs.detail(row["id"])["error"])

    def test_a_script_over_its_time_limit_goes_back_for_a_simpler_model(self):
        with patch.object(goal_runs, "MINUTES", 0.05):  # 3 s
            run = self.run_goal("--slow-model")
        self.assertEqual((run["status"], route(run)), ("verified", "design* simulate*! simulate* verify* audit"))
        self.assertIn("simpler or coarser", run["loop"][1]["sent_to"]["simulate"][0]["reason"])

    def test_the_time_limit_is_the_one_in_the_plan(self):
        run = self.run_goal()
        self.assertNotIn("minutes", run)
        (goal_runs.OUTPUT / run["id"] / "plan.json").write_text('{"minutes": 20, "steps": []}', encoding="utf-8")
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
            later = goal_runs.detail(goal_runs.start("wider", run["id"])["id"])
        self.assertEqual(later["minutes"], 20)

    def test_a_state_file_someone_is_reading_does_not_stop_the_run(self):
        real, refused = Path.replace, []

        def busy(path, target):
            if len(refused) < 3:
                refused.append(path)
                raise PermissionError(5, "Access is denied")
            return real(path, target)
        with patch.object(Path, "replace", busy):
            run = self.run_goal()
        self.assertEqual((run["status"], len(refused)), ("verified", 3))

    def test_an_interrupted_run_can_be_continued(self):
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, "-c", "pass"]):
            run_id = goal_runs.start("spacer")["id"]
        client = TestClient(app)
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
            self.assertEqual(client.post(f"/api/goal-runs/{run_id}/resume").status_code, 202)
        self.assertEqual(goal_runs.detail(run_id)["status"], "verified")
        self.assertEqual(client.post(f"/api/goal-runs/{run_id}/resume").status_code, 422)

    def test_a_message_after_the_run_starts_a_follow_up(self):
        client = TestClient(app)
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
            first = client.post("/api/goal-runs", json={"goal": "spacer"}).json()["id"]
            self.assertEqual((goal_runs.detail(first)["status"], goal_runs.detail(first)["steps"][0]["status"]), ("verified", "done"))
            second = client.post("/api/goal-runs", json={"goal": "wider", "parent": first}).json()
        run = goal_runs.detail(second["id"])
        self.assertEqual((run["number"], run["thread"], run["history"]), (2, first, ["wider"]))
        self.assertEqual([r["number"] for r in run["runs"]], [1, 2])
        (goal_runs.folder_of(second["id"]) / "part.txt").write_text("12")
        self.assertIn("part.txt", goal_runs.detail(second["id"])["changed"])
        self.assertIn("-10\n+12", client.get(f"/api/goal-runs/{second['id']}/diff/part.txt").text)
        self.assertEqual(client.get(f"/api/goal-runs/{first}/diff/part.txt").status_code, 404)
        for key in ("title", "steps", "checks", "params", "activity"):
            self.assertIn(key, run["runs"][0])
        self.assertEqual([r["number"] for r in client.get("/api/goal-runs").json()["runs"]], [2, 1])

    def test_it_asks_only_when_unsure_and_plans_again_with_the_answers(self):
        client = TestClient(app)
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake), "--unsure"]):
            first = client.post("/api/goal-runs", json={"goal": "spacer"}).json()["id"]
            run = goal_runs.detail(first)
            self.assertEqual((run["status"], run["asks"], run["loop"]), ("waiting", True, []))
            self.assertEqual(run["questions"], [{"text": "Which bolt?", "options": ["M5", "M6"]}, {"text": "How hot?", "options": []}])
            self.assertEqual(client.post("/api/goal-runs", json={"goal": "wider", "parent": first}).status_code, 422)
            client.post(f"/api/goal-runs/{first}/approve", json={"answers": ["M6"], "change": "and in brass"})
            run = goal_runs.detail(first)
        self.assertEqual((run["status"], run["asks"], run["questions"]), ("verified", False, []))
        self.assertEqual(run["history"], ["Answers to your questions:\n  Which bolt? M6\n  How hot? Use your judgement.\n  and in brass"])

    def test_a_message_takes_over_from_the_run_at_work(self):
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]), \
                patch.object(goal_runs.POOL, "submit", ThreadPoolExecutor(3).submit):
            def until(run_id, done):
                for _ in range(600):
                    if done(run := goal_runs.detail(run_id)):
                        return run
                    time.sleep(0.05)
                self.fail(run)
            slow = patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, "-c", "import time; time.sleep(60)"])
            for message, status, before in (("wider", "verified", "stopped"), ("can you explain?", "answered", "verified")):
                with slow:
                    first = goal_runs.start("spacer")["id"]
                    until(first, lambda r: goal_runs.PROCS.get(first))
                second = goal_runs.start(message, first)["id"]
                until(second, lambda r: r["status"] == status)
                until(first, lambda r: r["status"] == before)  # a question lets it carry on

    def test_learn_explains_beside_the_work_and_keeps_the_talk(self):
        client, used = TestClient(app), []
        fake = lambda agent, session=None, model=None, effort=None, modes=(): used.append(session) or [sys.executable, str(self.fake), *(["--resume"] if session else [])]
        with patch.object(goal_runs, "agent_command", fake), patch.object(goal_runs.LEARN, "submit", lambda fn, *args: fn(*args)):
            first = client.post("/api/goal-runs", json={"goal": "spacer"}).json()["id"]
            second = client.post("/api/goal-runs", json={"goal": "wider", "parent": first}).json()["id"]
            before = goal_runs.detail(second)
            for ask in ("Explain it", "Quiz me"):
                self.assertEqual(client.post(f"/api/goal-runs/{second}/teach", json={"ask": ask}).status_code, 202)
            self.assertEqual(client.post(f"/api/goal-runs/{second}/teach", json={"ask": " "}).status_code, 422)
            after = goal_runs.detail(second)
        self.assertEqual([(t["ask"], t["status"]) for t in after["lessons"]], [("Explain it", "done"), ("Quiz me", "done")])
        self.assertEqual(after["lessons"][0]["answer"], "Stress is load over area. ![beam](lessons/beam.png) ![web](https://a.b/c.png)")
        self.assertTrue(after["lessons"][1]["answer"].endswith("again"))
        self.assertEqual(client.get(f"/api/goal-runs/{first}/files/lessons/beam.png").text, "x")
        self.assertEqual(goal_runs.detail(first)["lessons"], after["lessons"])  # one talk for the whole goal
        self.assertEqual({k: v for k, v in after.items() if k != "lessons"}, {k: v for k, v in before.items() if k != "lessons"})
        self.assertFalse(goal_runs.TEACHING)
        # Asked while the agents work, it knows what they are doing.
        now = goal_runs._doing({"status": "running", "stage": "simulate", "loop": [{"stage": "simulate", "status": "running", "parts": [{"title": "Heat", "status": "passed"}, {"title": "Stress", "status": "running"}]}]})
        self.assertIn("stage simulate: Stress.", now)
        self.assertIn("ended: verified", goal_runs._doing({"status": "verified"}))

    def test_learn_answers_and_a_goal_starts_where_no_goal_is_open(self):
        client, home, asked, turn = TestClient(app), goal_runs.HOME, [], goal_runs._turn
        fake = lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake), *(["--resume"] if session else [])]
        self.assertEqual(client.get(f"/api/goal-runs/{home}").json()["lessons"], [])
        with patch.object(goal_runs, "agent_command", fake), patch.object(goal_runs.LEARN, "submit", lambda fn, *args: fn(*args)), \
                patch.object(goal_runs, "_turn", lambda key, folder, worker, prompt, *rest: asked.append(prompt) or turn(key, folder, worker, prompt, *rest)):
            self.assertEqual(client.post(f"/api/goal-runs/{home}/teach", json={"ask": "Where do they go?", "page": "cameras"}).status_code, 202)
            run = client.post("/api/goal-runs", json={"goal": "Learn from these", "page": "cameras"}).json()["id"]
            odd = client.post("/api/goal-runs", json={"goal": "spacer", "page": ["x"]}).json()["id"]
        talk = client.get(f"/api/goal-runs/{home}").json()["lessons"]
        self.assertEqual([(t["ask"], t["status"]) for t in talk], [("Where do they go?", "done")])
        self.assertEqual(client.get(f"/api/goal-runs/{home}/files/lessons/beam.png").text, "x")
        self.assertIn("They are on the Cameras page", asked[0])
        self.assertNotIn(home, [r["id"] for r in client.get("/api/goal-runs").json()["runs"]])  # it is no goal
        for path, body in ((f"{home}/stop", {}), (f"{home}/resume", {}), ("", {"goal": "wider", "parent": home})):
            self.assertEqual(client.post(f"/api/goal-runs/{path}".rstrip("/"), json=body).status_code, 404, path)
        self.assertIn("written on the Cameras page", goal_runs._full_goal(goal_runs._row(run)))
        self.assertEqual(goal_runs._full_goal(goal_runs._row(odd)), "spacer")

    def test_a_skill_that_was_opened_is_on_record(self):
        path = "C:\\Users\\x\\.openvertical\\toolbox\\mechanics\\skills\\quick-fea\\SKILL.md"
        self.assertEqual(agents._tool_text({"description": "Look it up", "command": f"cat '{path}'"}), "Skill: quick-fea")
        self.assertEqual(agents._tool_text({"file_path": "/home/x/.openvertical/toolbox/string/String_Agent/.agents/skills/verify-stage/a.py"}), "Skill: verify-stage")
        self.assertEqual(agents._tool_text({"file_path": "/home/x/.agents/skills/other/SKILL.md"}), "/home/x/.agents/skills/other/SKILL.md")
        self.fake.write_text(FAKE.replace('{"file_path": "verify.py"}', json.dumps({"file_path": path})), encoding="utf-8")
        self.assertEqual(self.run_goal()["skills"], {name: ["quick-fea"] for name in ("planning", "design", "simulate", "verify", "audit")})

    def test_agents_take_over_from_each_other_with_everything_that_happened(self):
        client, used = TestClient(app), []
        fake = lambda agent, session=None, model=None, effort=None, modes=(): used.append((agent, model, effort)) or [sys.executable, str(self.fake)]
        with patch.object(goal_runs, "agent_command", fake):
            first = client.post("/api/goal-runs", json={"goal": "spacer", "agent": "claude", "model": "claude-opus-5-6"}).json()["id"]
            (goal_runs.folder_of(first) / "notes.md").write_text("Brass was too heavy.")
            second = client.post("/api/goal-runs", json={"goal": "wider", "parent": first, "agent": "claude", "model": "claude-sonnet-5-6"}).json()["id"]
            self.assertEqual(client.post("/api/goal-runs", json={"goal": "x", "agent": "pi", "model": "a b&c"}).status_code, 422)
            self.assertEqual(client.post("/api/goal-runs", json={"goal": "x", "effort": "a&b"}).status_code, 422)
            self.assertEqual(client.post("/api/goal-runs", json={"goal": "x", "modes": ["warp"]}).status_code, 422)
        self.assertEqual((used[0], used[-1]), (("claude", "claude-opus-5-6", None), ("claude", "claude-sonnet-5-6", None)))
        record = (goal_runs.folder_of(second) / "plan.md").read_text(encoding="utf-8")
        for part in ("**Engineer:** spacer", "**Claude Opus 5.6** (planning): Done.", "**Engineer:** wider", "Run 1 ended: verified", "Brass was too heavy.", "- [x] "):
            self.assertIn(part, record)
        self.assertEqual(goal_runs.detail(second)["by"], {"label": "Claude Sonnet 5.6", "maker": "anthropic"})

    def test_models_are_named_like_people_know_them(self):
        for model, label, maker in [("claude-opus-5-6", "Claude Opus 5.6", "anthropic"), ("gpt-6.3-astra", "GPT-6.3 Astra", "openai"),
                                    ("openrouter/qwen/qwen4-max", "Qwen4 Max", "qwen"), ("opencode/big-pickle", "Big Pickle", None)]:
            self.assertEqual(agents.named("opencode", model), {"label": label, "maker": maker})
        self.assertEqual(agents.named("codex"), {"label": "Default model", "maker": "openai"})

    def test_every_agent_gets_its_reasoning_level_in_its_own_words(self):
        with patch.object(agents.shutil, "which", lambda name: name), patch.object(agents, "UV_CACHE", self.root / "uv"), patch.object(agents, "TEMP", self.root / "tmp"):
            for name, model, words in [("claude", "claude-opus-5-6", ["--effort", "max"]), ("codex", "gpt-6.3-astra", ["-c", 'model_reasoning_effort="max"']),
                                       ("opencode", "a/b", ["--variant", "max"]), ("pi", "a/b", ["--thinking", "max"])]:
                line = agents.command(name, None, model, "max")
                self.assertIn(words, [line[i:i + 2] for i in range(len(line))])
            settings = lambda *modes: json.loads((line := agents.command("claude", None, "claude-opus-5-6", "max", modes))[line.index("--settings") + 1])
            self.assertEqual([(s.get("fastMode"), s.get("ultracode")) for s in (settings(), settings("fast", "ultracode"))], [(None, None), (True, True)])
            self.assertIn("xhigh", agents.command("claude", None, None, "max", ["ultracode"]))  # the only level it runs at
            self.assertIn('service_tier="fast"', agents.command("codex", None, "gpt-6.3-astra", None, ["fast"]))
            with patch.object(agents, "_saved", lambda *a: None):  # Opus 5.6 has no fast mode
                self.assertEqual({r["id"]: r["modes"] for r in agents._choices("claude")}["claude-opus-5-6"], ["ultracode"])
            self.assertIn("gemini-4-neon-low", agents.command("agy", None, "gemini-4-neon-high", "low"))
        listed = 'opencode/a\n{\n  "id": "a",\n  "variants": {\n    "high": {},\n    "low": {}\n  }\n}\nx/y/b\n{\n  "id": "b"\n}\n'
        self.assertEqual(agents._opencode_levels(listed), {"opencode/a": (["high", "low"], None, []), "x/y/b": ([], None, [])})
        with patch.object(agents, "_printed", lambda *a: [f"gemini-4-neon-{x}\tNeon" for x in ("xhigh", "low", "high")] + ["gemini-5\tFive"]), \
                patch.object(agents, "_saved", lambda *a: "gemini-4-neon-high"):
            rows = agents._choices("agy")
        self.assertEqual([(r["id"], r["label"], r["efforts"], r["effort"]) for r in rows],
                         [("gemini-4-neon-high", "Gemini 4 Neon", ["low", "high", "xhigh"], "high"), ("gemini-5", "Gemini 5", [], "")])

    def test_only_a_newer_version_of_the_app_is_an_update(self):
        asset = {"name": "OpenVertical" + updates.PACKAGE, "browser_download_url": "file"}
        for tag, found in [("showreel", None), ("v0.1.0", None), ("v0.10.0", {"version": "0.10.0", "url": "file"})]:
            release = {"tag_name": tag, "html_url": "page", "assets": [asset]}
            with patch.object(updates, "_latest", lambda: release), patch.dict("os.environ", {"OPENVERTICAL_VERSION": "0.2.0"}):
                self.assertEqual(updates.newer(), found)

    def test_a_question_is_answered_and_never_becomes_the_goal(self):
        with patch.object(goal_runs, "agent_command", lambda agent, session=None, model=None, effort=None, modes=(): [sys.executable, str(self.fake)]):
            asked = goal_runs.detail(goal_runs.start("what can you do")["id"])
            self.assertEqual((asked["status"], asked["answer"], asked["loop"]), ("answered", "Yes. []", []))
            built = goal_runs.detail(goal_runs.start("A spacer", asked["id"])["id"])
            self.assertEqual((built["status"], built["goal"], built["history"], built["number"]), ("verified", "A spacer", [], 2))
            why = goal_runs.detail(goal_runs.start("can you explain the width?", built["id"])["id"])
            self.assertEqual((why["status"], why["goal"], why["history"], why["loop"]), ("answered", "A spacer", [], []))
            self.assertIn("checks.json", why["answer"])
            again = goal_runs.detail(goal_runs.start("can you say more?", why["id"])["id"])
            self.assertIn("checks.json", again["answer"])
            later = goal_runs.detail(goal_runs.start("Make it red", why["id"])["id"])
            self.assertEqual((later["status"], later["history"]), ("verified", ["Make it red"]))

    def test_agents_cannot_stop_processes_by_name(self):
        guard = goal_runs.ROOT / "backend" / "agent_kit" / "guard.py"
        for command, code in (("(taskkill //F //IM python.exe 2>/dev/null || true) && echo killed", 2),
                              ("pkill -f fea.py", 2), ("Stop-Process -Name python -Force", 2),
                              ("Get-Process python | Stop-Process", 2), ("taskkill /F /T /PID 4242", 0),
                              ("Stop-Process -Id 4242", 0), ("uv run fea.py && kill %1", 0)):
            done = subprocess.run([sys.executable, str(guard)], capture_output=True, text=True,
                                  input=json.dumps({"tool_input": {"command": command}}))
            self.assertEqual(done.returncode, code, command)

    def test_websites_cannot_start_runs_and_files_stay_inside_the_run(self):
        client = TestClient(app)
        for origin in ("https://example.com", "null", "http://localhost.example.com"):
            response = client.post("/api/goal-runs", json={"goal": "x"}, headers={"origin": origin})
            self.assertEqual(response.status_code, 403, origin)
        run = self.run_goal()
        base = f"/api/goal-runs/{run['id']}/files/"
        self.assertEqual(client.get(base + "part.txt").text, "10")
        self.assertEqual(client.get(base + "..%2F..%2Ffake.py").status_code, 404)
        self.assertEqual(client.get("/api/goal-runs/nope").status_code, 404)

    def test_build_history_records_keyframes_without_colliding_with_prompt_history(self):
        run = self.run_goal()
        folder = goal_runs.folder_of(run["id"])
        cad_hist = folder / "history" / "cad"
        cad_hist.mkdir(parents=True)
        (cad_hist / "0001.glb").write_bytes(b"glb1")
        (cad_hist / "0002.glb").write_bytes(b"glb2")
        (cad_hist / "index.json").write_text(json.dumps([
            {"file": "history/cad/0001.glb", "label": "Stock billet", "at": 100},
            {"file": "history/cad/0002.glb", "label": "Bore cut", "at": 200},
        ]), encoding="utf-8")
        info = goal_runs.detail(run["id"])
        self.assertEqual(info["history"], [])
        self.assertNotIn("history/cad/0001.glb", info["files"])
        self.assertEqual([f["label"] for f in info["build_history"]["cad.glb"]], ["Stock billet", "Bore cut"])


if __name__ == "__main__":
    unittest.main()
