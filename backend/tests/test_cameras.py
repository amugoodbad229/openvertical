"""The cameras of a robot: who is where, live, lost, back again, recorded, and off when nobody looks."""

import io
import json
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend import cameras, goal_runs
from backend.server import app

FAKE = Path(__file__).with_name("fake_cameras.py")


class CameraTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name, color in (("USB camera at port 1", "red"), ("USB camera at port 2", "lime"), ("USB camera, no exposure", "blue")):
            (self.root / "usb" / name).mkdir(parents=True)
            Image.new("RGB", (640, 480), color).save(self.root / "usb" / name / "0.jpg")
        for place, name, value in ((goal_runs, "OUTPUT", self.root / "runs"), (cameras, "KNOWN", self.root / "cameras.json"), (cameras, "AWAY", 3),
                                   (cameras, "_command", lambda: [goal_runs.UV, "run", "--quiet", "--script", str(FAKE), str(self.root / "usb")])):
            change = patch.object(place, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.api = TestClient(app)

    def until(self, wanted, seconds=60):
        end = time.monotonic() + seconds
        while not wanted(now := self.api.post("/api/cameras/watch").json()):
            self.assertLess(time.monotonic(), end, now)
            time.sleep(0.1)
        return {p["id"]: p for p in now["places"]} | {"all": now}

    def put(self, place, status=200, **told):
        answer = self.api.post(f"/api/cameras/{place}", json=told)
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def seen(self, place):
        answer = self.api.get(f"/api/cameras/{place}/picture")
        self.assertEqual(answer.status_code, 200)
        picture = Image.open(io.BytesIO(answer.content)).convert("RGB")
        return picture.size, tuple(v > 128 for v in picture.getpixel((99, 99)))

    def test_from_the_first_look_to_a_recording(self):
        live = lambda *places: lambda now: all(p["state"] == "live" for p in now["places"] if p["id"] in places)
        self.assertFalse(self.api.get("/api/cameras").json()["on"])  # asking switches nothing on
        self.assertEqual(self.api.post("/api/cameras/record", json={"on": True}).status_code, 422)
        self.assertEqual([d["name"] for d in self.until(lambda now: now["devices"])["all"]["devices"]], ["USB camera", "USB camera", "USB camera, no exposure"])

        # Two cameras of the same kind stay apart by their port, and one camera is in one place only.
        self.put("left", device="USB camera at port 1"), self.put("overhead", device="USB camera at port 2"), self.put("right", device="USB camera, no exposure")
        self.until(live(*cameras.PLACES))
        self.assertEqual([self.seen(p) for p in cameras.PLACES], [((640, 480), (True, False, False)), ((640, 480), (False, True, False)), ((640, 480), (False, False, True))])
        self.assertEqual([p["device"] for p in self.put("left", device="USB camera at port 2")["places"]], ["USB camera at port 2", None, "USB camera, no exposure"])
        self.put("overhead", device="USB camera at port 1")
        self.put("overhead", 422, device="something else"), self.put("left", 422, rotate=45), self.put("ceiling", 404, rotate=90)

        # Turned, and held still where the camera allows it.
        self.put("left", rotate=90, fixed=True), self.put("right", fixed=True)
        now = self.until(lambda now: live(*cameras.PLACES)(now) and now["places"][2]["error"] and json.loads(cameras.KNOWN.read_text())["left"]["fixed"] is not True)
        time.sleep(0.2)
        self.assertEqual(self.seen("left")[0], (480, 640))
        self.assertEqual((now["left"]["fixed"], now["right"]["fixed"]), (True, False))
        self.assertEqual(json.loads(cameras.KNOWN.read_text())["left"]["fixed"]["exposure"], -6)

        # Recorded, with a cable that comes loose in the middle.
        take = self.api.post("/api/cameras/record", json={"on": True}).json()["take"]
        self.until(lambda now: (now["take"]["seconds"] or 0) > 1.5, 120)
        loose = self.root / "usb" / "USB camera at port 1" / "unplugged"
        loose.touch()
        self.until(lambda now: now["places"][1]["state"] == "lost")
        loose.unlink()
        self.until(live(*cameras.PLACES))
        time.sleep(1)
        self.assertEqual(self.api.post("/api/cameras/record", json={"on": False}).json(), {"run": take["run"]})
        self.until(lambda now: not now["take"], 60)
        run = self.api.get(f"/api/goal-runs/{take['run']}").json()
        self.assertEqual(run["status"], "answered", run["error"])
        blob = (goal_runs.OUTPUT / take["run"] / "recording.glb").read_bytes()
        film = json.loads(blob[20:20 + struct.unpack("<I", blob[12:16])[0]])["animations"][0]["extras"]
        self.assertEqual({i["name"] for i in film["images"]}, {"camera/left", "camera/overhead", "camera/right"})
        times = next(i["times"] for i in film["images"] if i["name"] == "camera/left")
        self.assertGreater(len(times), 40)
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), 0.2)
        self.assertRegex(film["logs"][0]["texts"][0], r"^Overhead camera gave no picture for \d\.\d s$")

        # Nobody looks any more.
        time.sleep(4.5)
        self.assertFalse(self.api.get("/api/cameras").json()["on"])


if __name__ == "__main__":
    unittest.main()
