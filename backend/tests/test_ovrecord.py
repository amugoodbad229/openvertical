"""A recording becomes a film in which everything is where, when and what it was logged as."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

KIT = Path(__file__).parents[1] / "agent_kit"
HEAD = "\n".join((KIT / "ovrecord.py").read_text(encoding="utf-8").splitlines()[:4]) + "\n"
WORK = HEAD + '''
import io, sys, time
sys.path.insert(0, sys.argv[1])
import av, numpy as np, rerun as rr, ovrecord
ovrecord.start("bench")
rr.log("/", rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
rr.log("base", rr.Transform3D(translation=[1, 0, 0], rotation=rr.RotationAxisAngle([0, 0, 1], degrees=90)), static=True)
rr.log("base/arm", rr.Boxes3D(half_sizes=[[.1, .2, .3]], colors=[[255, 0, 0]]), static=True)
rr.log("base/arm/collision_box", rr.Boxes3D(half_sizes=[[.1, .2, .3]]), static=True)
rr.log("named", rr.Transform3D(translation=[0, 0, 5], child_frame="tool", parent_frame="tf#/base/arm"), static=True)
rr.log("shape", rr.CoordinateFrame("tool"), rr.Capsules3D(lengths=[1], radii=[.1]), static=True)
rr.log("error", rr.AnyValues(unit="mm", limit="<= 5"), static=True)
rr.log("many", rr.SeriesLines(names=["left", "right"]), static=True)
rr.log("camera", rr.Pinhole(focal_length=50, width=100, height=80), static=True)
rr.send_property("trial", rr.AnyValues(load_kg=2.5, passed=True))
film, box = io.BytesIO(), None
with av.open(film, "w", format="mp4") as out:
    stream = out.add_stream("libx264", rate=10); stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
    for i in range(20):
        out.mux(stream.encode(av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 12, np.uint8), format="rgb24")))
    out.mux(stream.encode())
video = rr.AssetVideo(contents=film.getvalue(), media_type="video/mp4")
rr.log("video", video, static=True)
at = video.read_frame_timestamps_nanos()
for i in range(21):
    rr.set_time("time", duration=10 + i * .1)
    rr.log("base/arm", rr.Transform3D(translation=[i * .1, 0, 0]))
    rr.log("error", rr.Scalars(i * .5))
    rr.log("many", rr.Scalars([i, -i]))
    rr.log("wide", rr.Scalars(np.arange(40) + i))
    if i % 10 == 0:
        rr.log("cloud", rr.Points3D(np.random.default_rng(i).random((500, 3)), radii=.01))
        rr.log("camera/picture", rr.Image(np.full((80, 100, 3), (i * 10, 0, 200), np.uint8)))
        rr.log("camera/depth", rr.DepthImage(np.linspace(1, 2, 8000, dtype=np.float32).reshape(80, 100), meter=1))
        rr.log("robot events", rr.TextLog(f"Step {i}", level="WARN" if i else "INFO"))
        rr.log("chart", rr.BarChart([1, 2]))
    if i < 20:
        rr.log("video", rr.VideoFrameReference(nanoseconds=at[i]))
if "live" in sys.argv:  # still running: the film has to be there already
    for _ in range(300):
        if __import__("os").path.exists("recording.glb"): break
        time.sleep(.1)
    else: raise SystemExit("Nothing to see while it runs.")
    print("LIVE")
'''


def film(path):
    raw = path.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc, data = json.loads(raw[20:20 + size]), raw[28 + size:]

    def numbers(accessor):
        told = doc["accessors"][accessor]
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[told["type"]]
        start = doc["bufferViews"][told["bufferView"]]["byteOffset"]
        flat = struct.unpack_from(f"<{told['count'] * width}f", data, start)
        return [flat[i:i + width] for i in range(0, len(flat), width)]
    return doc, numbers


@unittest.skipUnless(shutil.which("uv"), "uv runs the kit")
class Recording(unittest.TestCase):
    def test_everything_is_where_when_and_what_it_was_logged_as(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "work.py").write_text(WORK, encoding="utf-8")
            done = subprocess.run(["uv", "run", "work.py", str(KIT), "live"], cwd=folder, capture_output=True, text=True, timeout=240)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("LIVE", done.stdout)
            self.assertIn("Not shown: BarChart.", done.stdout)
            doc, numbers = film(folder / "recording.glb")
            film_ = doc["animations"][0]
            told, nodes = film_["extras"], {n["name"]: (i, n) for i, n in enumerate(doc["nodes"]) if "children" in n}  # the frames
            self.assertEqual(told["times"], [0, 2.0])
            self.assertEqual(told["facts"], {"load_kg": 2.5, "passed": True})
            self.assertEqual(told["hidden"], ["base/arm/collision_box"])

            def track(node, path):
                channel = next(c for c in film_["channels"] if c["target"] == {"node": node, "path": path})
                sampler = film_["samplers"][channel["sampler"]]
                return [t[0] for t in numbers(sampler["input"])], numbers(sampler["output"])
            # The base stands at x = 1 and is turned a quarter, so the arm's way along x goes along y.
            times, places = track(nodes["base/arm"][0], "translation")
            for t, at in zip(times, places):
                for a, b in zip(at, (1, t, 0)):
                    self.assertAlmostEqual(a, b, places=5)
            _, places = track(nodes["tool"][0], "translation")
            for a, b in zip(places[-1], (1, 2, 5)):
                self.assertAlmostEqual(a, b, places=5)
            # The first cloud is there from 0 to 1 s, the last one from 2 s on.
            clouds = [i for i, n in enumerate(doc["nodes"]) if n["name"] == "cloud" and "mesh" in n]
            self.assertEqual(len(clouds), 3)
            self.assertEqual([(round(t, 6), v[0]) for t, v in zip(*track(clouds[0], "scale"))], [(0, 1), (1, 0)])
            self.assertEqual([(round(t, 6), v[0]) for t, v in zip(*track(clouds[2], "scale"))], [(0, 0), (2, 1)])

            signals = {s["name"]: s for s in told["signals"]}
            self.assertEqual((signals["error"]["unit"], signals["error"]["limit"]), ("mm", "<= 5"))
            self.assertEqual((signals["error"]["times"][-1], signals["error"]["values"][-1]), (2.0, 10))
            self.assertEqual(signals["many/right"]["values"][3], -3)
            self.assertEqual(signals["wide/largest of 40"]["values"][0], 39)
            self.assertEqual([(l["name"], l["times"], l["levels"], l["texts"]) for l in told["logs"]], [("robot events", [0, 1.0, 2.0], ["INFO", "WARN", "WARN"], ["Step 0", "Step 10", "Step 20"])])

            pictures = {p["name"]: p for p in told["images"]}
            self.assertEqual((len(pictures["camera/picture"]["files"]), len(pictures["camera/depth"]["files"]), len(pictures["video"]["files"])), (3, 3, 20))
            look = HEAD + "import sys\nfrom PIL import Image\nfor p in sys.argv[1:]: print(*Image.open(p).convert('RGB').resize((1, 1)).getpixel((0, 0)))"
            (folder / "look.py").write_text(look, encoding="utf-8")
            seen = subprocess.run(["uv", "run", "look.py", *(str(folder / f) for f in (pictures["camera/picture"]["files"][1], pictures["video"]["files"][3], pictures["video"]["files"][18]))], cwd=folder, capture_output=True, text=True, timeout=120)
            colors = [tuple(map(int, line.split())) for line in seen.stdout.split("\n") if line]
            for color, meant in zip(colors, ((100, 0, 200), (36,) * 3, (216,) * 3), strict=True):
                for a, b in zip(color, meant):
                    self.assertLess(abs(a - b), 8, (color, meant))


if __name__ == "__main__":
    unittest.main()
