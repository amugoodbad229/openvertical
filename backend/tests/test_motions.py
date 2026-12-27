import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import motions
from backend.server import app

SAYS = "import json; print('noise'); print(json.dumps({'step': 'move', 'share': 0.5})); print(json.dumps({'done': {'seconds': 2}}))"


class MotionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.script, self.api = SAYS, TestClient(app)
        run = lambda command, **options: subprocess.Popen([sys.executable, "-c", self.script], **options)
        for change in (patch.object(motions, "OUTPUT", Path(folder.name)), patch.object(motions, "ready", lambda: {"ready": True, "note": ""}),
                       patch.object(motions, "subprocess", SimpleNamespace(**vars(subprocess) | {"Popen": run})), patch.object(motions.agents, "environment", lambda: {})):
            change.start()
            self.addCleanup(change.stop)

    def send(self, name, film):
        return self.api.post("/api/motions", params={"name": name}, content=film)

    def ended(self, key):
        for _ in range(200):
            row = next(r for r in motions.snapshot() if r["id"] == key)
            if row["status"] not in ("queued", "running"):
                return row
            time.sleep(0.05)
        self.fail("It never ended.")

    def test_a_film_becomes_a_motion_and_goes_for_good(self):
        row = self.send("C:\\films\\My dance.MP4", b"abcd").json()
        end = self.ended(row["id"])
        self.assertEqual((end["name"], end["status"], end["result"]), ("My dance", "done", {"seconds": 2}))
        self.assertEqual((motions.OUTPUT / row["id"] / "film.mp4").read_bytes(), b"abcd")
        self.assertNotIn("film", end)
        self.api.post(f"/api/motions/{row['id']}/delete")
        self.assertEqual((motions.snapshot(), list(motions.OUTPUT.iterdir())), ([], []))

    def test_what_cannot_be_used_is_refused_and_leaves_nothing(self):
        with patch.object(motions, "MAX_FILE", 8):
            self.assertEqual([self.send(*film).status_code for film in (("notes.txt", b"x"), ("long.mp4", b"x" * 9))], [422, 413])
        self.assertEqual(list(motions.OUTPUT.iterdir()), [])
        self.assertEqual([self.api.post(f"/api/motions/{key}/stop").status_code for key in ("x", "0" * 32)], [404, 404])

    def test_the_robot_is_chosen_and_changed(self):
        self.script = "import json, sys; print(json.dumps({'done': {'robot': sys.argv[-1]}}))"
        run = lambda command, **options: subprocess.Popen([sys.executable, "-c", self.script, *command[-2:]], **options)
        with patch.object(motions.subprocess, "Popen", run):
            key = self.api.post("/api/motions", params={"name": "a.mp4", "robot": "unitree_h1"}, content=b"x").json()["id"]
            self.assertEqual(self.ended(key)["result"], {"robot": "unitree_h1"})
            self.api.post(f"/api/motions/{key}/again", json={"robot": "pal_talos"})
            self.assertEqual((self.ended(key)["result"], self.ended(key)["robot"]), ({"robot": "pal_talos"}, "pal_talos"))
        self.assertEqual([self.api.post("/api/motions", params={"name": "a.mp4", "robot": r}, content=b"x").status_code for r in ("hal", "../film")], [422, 422])

    def test_an_own_robot_is_kept_only_when_it_works(self):
        for says, code in (("{'error': 'No two legs were found in this model.'}", 422), ("{'joints': 20, 'notes': []}", 201)):
            with patch.object(motions.subprocess, "run", lambda *a, **o: SimpleNamespace(stdout=f"noise\n{json.dumps(eval(says))}\n")):
                answer = self.api.post("/api/motion-robots", params={"name": "..\\my bot.zip"}, content=b"x")
            self.assertEqual(answer.status_code, code)
        self.assertEqual(answer.json()["id"], "my bot.zip")
        self.assertIn({"id": "my bot.zip", "name": "my bot"}, self.api.get("/api/motions").json()["robots"])
        self.assertEqual(self.api.post("/api/motion-robots", params={"name": "bot.exe"}, content=b"x").status_code, 422)

    def test_it_can_be_stopped_and_started_again(self):
        self.script = "import time; time.sleep(60)"
        key = self.send("a.mov", b"x").json()["id"]
        time.sleep(0.5)
        self.api.post(f"/api/motions/{key}/stop")
        self.assertEqual(self.ended(key)["status"], "stopped")
        self.script = "import json; print(json.dumps({'error': 'Nobody is in this film.'}))"
        self.api.post(f"/api/motions/{key}/again")
        self.assertEqual(self.ended(key)["error"], "Nobody is in this film.")

    def test_a_service_that_was_closed_in_the_middle_says_so(self):
        folder = motions.OUTPUT / ("a" * 32)
        folder.mkdir()
        (folder / "motion.json").write_text(json.dumps({"id": "a" * 32, "name": "x", "status": "running", "step": "watch", "share": 0, "film": "film.mp4", "created_at": "1"}))
        self.assertEqual(self.ended("a" * 32)["status"], "error")


if __name__ == "__main__":
    unittest.main()
