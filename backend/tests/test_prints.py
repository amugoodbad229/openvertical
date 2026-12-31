import json
import os
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

from backend import goal_runs, prints, toolbox
from backend.agent_kit import ovprinter
from backend.server import app

RUN = "a" * 32
BOX = [(x, y, z) for z in (0, 0.02) for x, y in ((0, 0), (0.04, 0), (0.04, 0.03), (0, 0.03))]
FACES = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [f for i in range(4) for f in ((i, (i + 1) % 4, 4 + (i + 1) % 4), (i, 4 + (i + 1) % 4, 4 + i))]


def glb(path):
    """Two boxes of 40 x 30 x 20 mm, the second one mirrored and moved by its parent, and a sheet that is not closed."""
    spots, order = b"".join(struct.pack("<3f", *p) for p in BOX), b"".join(struct.pack("<3H", *f) for f in FACES)
    mesh = lambda count: {"primitives": [{"attributes": {"POSITION": 0}, "indices": count}]}
    tree = {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0, 1, 3, 4]}], "meshes": [mesh(1), mesh(2)],
            "nodes": [{"name": "Lid", "mesh": 0}, {"translation": [1, 0, 0], "children": [2]}, {"name": "Body", "mesh": 0, "scale": [-1, 1, 1]}, {"name": "Sheet", "mesh": 1}, {"name": "Reference frame", "mesh": 0}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"}] + [{"bufferView": 1, "componentType": 5123, "count": n, "type": "SCALAR"} for n in (36, 6)],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(spots)}, {"buffer": 0, "byteOffset": len(spots), "byteLength": len(order)}], "buffers": [{"byteLength": len(spots + order)}]}
    text = json.dumps(tree).encode()
    text += b" " * (-len(text) % 4)
    blob = spots + order
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(blob)) + struct.pack("<I", len(text)) + b"JSON" + text + struct.pack("<I", len(blob)) + b"BIN\0" + blob)


class PrintTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for place, name, value in ((goal_runs, "OUTPUT", Path(folder.name)), (ovprinter, "OWN", Path(folder.name)), (ovprinter, "KNOWN", Path(folder.name) / "printers.json")):
            change = patch.object(place, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.run_ = Path(folder.name) / RUN
        self.run_.mkdir()
        (self.run_ / "state.json").write_text("{}")
        glb(self.run_ / "cad.glb")
        self.api = TestClient(app)

    def ask(self, **told):
        return self.api.post(f"/api/goal-runs/{RUN}/print", json={"file": "cad.glb", "printer": "Prusa MK4S 0.4 nozzle", **told})

    def test_the_parts_have_the_names_of_the_viewer_and_are_closed_the_right_way_out(self):
        found = prints.parts(self.run_ / "cad.glb")
        self.assertEqual(list(found), ["Lid", "Body", "Sheet"])
        for name, left in (("Lid", 0), ("Body", 960)):
            t = found[name]
            self.assertAlmostEqual(float((t[:, 0] * np.cross(t[:, 1], t[:, 2])).sum() / 6), 24000, delta=1)
            self.assertAlmostEqual(float(t[..., 0].min()), left, places=2)

    def test_nothing_outside_the_run_is_read(self):
        self.assertEqual([self.ask(file=f).status_code for f in ("../x.glb", "state.json", "none.glb")], [404] * 3)
        self.assertEqual([self.api.get(f"/api/goal-runs/{RUN}/print/{k}/{n}").status_code for k, n in (("b" * 32, "print.glb"), ("..", "state.json"))], [404] * 2)

    def test_a_printer_is_connected_once_it_answers_and_only_a_click_starts_it(self):
        name, asked, doing = "Prusa MK4S 0.4 nozzle", [], {"state": "idle"}

        def call(printer, tool, seconds=30, **words):
            asked.append((tool, printer["host"], words.get("print")))
            return doing
        link = lambda **more: self.api.post("/api/printers/link", json={"printer": name, "kind": "prusa", "host": "192.168.1.20", "key": "secret-key", **more})
        with patch.object(ovprinter, "call", call):
            self.assertEqual([link(**wrong).status_code for wrong in ({"key": ""}, {"host": "a b"}, {"host": "-x;y"}, {"port": "x"}, {"kind": "bambu"}, {"printer": "Bambu Lab H2S 0.4 nozzle", "kind": "bambu"})], [422] * 6)
            doing = {"state": "offline"}
            self.assertIn("No printer answers", link().json()["message"])
            self.assertEqual((prints._links(), self.api.get("/api/printers/state", params={"printer": name}).status_code), ({}, 422))
            doing = {"state": "printing", "job": {"progress": 40, "remainingSec": 90}}
            self.assertEqual(link().json()["percent"], 40)
            self.assertNotIn("secret-key", json.dumps(prints._links()))
            self.assertEqual(self.api.get("/api/printers/state", params={"printer": name}).json()["left_s"], 90)
            # A program that was sliced goes to the printer it was sliced for, and no website may send it.
            key = "c" * 32
            here = self.run_ / ".print" / key
            here.mkdir(parents=True)
            (here / "print.gcode").write_text("G28")
            (here / "setup.json").write_text(json.dumps({"printer": name, "part": "Lid"}))
            to = f"/api/goal-runs/{RUN}/print/{key}/send"
            self.assertEqual(self.api.post(to).json()["message"], "Slice it first.")
            with patch.dict(prints.JOBS, {RUN: {"key": key, "what": "print", "status": "done", "process": None}}):
                self.assertEqual(self.api.post(to, headers={"origin": "https://example.com"}).status_code, 403)
                self.assertFalse(any(tool == "upload_gcode" for tool, *_ in asked))
                self.assertEqual(self.api.post(to).status_code, 200)
                self.assertEqual(asked[-1], ("upload_gcode", "192.168.1.20", True))
                (here / "setup.json").write_text(json.dumps({"printer": "Prusa MINI 0.4 nozzle", "part": "Lid"}))
                self.assertIn("not connected", self.api.post(to).json()["message"])
            self.api.post("/api/printers/stop", json={"printer": name})
            self.assertEqual(asked[-1][0], "cancel_print")
            self.api.post("/api/printers/unlink", json={"printer": name})
            self.assertEqual(ovprinter.printers(), {})
        self.assertEqual([[w["id"] for w in prints.ways(n)][:1] for n in ("Bambu Lab A1 mini 0.4 nozzle", "Bambu Lab H2S 0.4 nozzle", "Creality K1 (0.4 nozzle)", "Voron 2.4 300 0.4 nozzle")], [["bambu"], [], ["creality"], ["octoprint"]])

    def test_a_click_holds_or_pushes_a_face_and_a_second_one_takes_it_back(self):
        corners = {}
        found = prints.parts(self.run_ / "cad.glb", corners)
        lid, key = found["Lid"], "d" * 32
        here = self.run_ / ".print" / key
        here.mkdir(parents=True)
        rows = np.zeros(24, [("n", "<3f4"), ("p", "<f4", (3, 3)), ("a", "<u2")])
        rows["p"] = np.concatenate([lid, lid + [45, 0, 0]])  # two copies
        (here / "print_setup.stl").write_bytes(b"\0" * 80 + struct.pack("<I", 24) + rows.tobytes())
        np.save(here / "corners.npy", corners["Lid"])
        (here / "setup.json").write_text(json.dumps({"copies": 2, "part": "Lid", "material": "TPU", "printer": "x", "fits": True}))
        at = f"/api/goal-runs/{RUN}/print/{key}"
        say = lambda **told: self.api.post(at + "/loads", json=told)
        self.assertEqual(say().json() | {"version": 0}, {"held": [], "forces": [], "safety": 3, "version": 0})
        tris, face = prints._lying(here)
        self.assertEqual((len(np.unique(face)), np.load(here / "part.npz")["moves"].tolist()), (6, [[0, 0, 0], [45, 0, 0]]))
        k = lambda axis, side: int(face[(abs(tris[:, :, axis] - side) < 0.01).all(1)][0])  # the face of the box that looks this way
        left, top = k(0, 0), k(2, 30)
        touch = lambda f, as_, spot=(0.01, 0.03, 0.005): say(touch={"part": f"Face {f + 1}", "at": list(spot), "as": as_})  # metres with y up
        self.assertEqual(touch(left, "held").json()["held"], [left])
        told = touch(top, "force").json()
        self.assertEqual((told["held"], [(f["face"], np.round(f["at"], 3).tolist(), np.round(f["way"], 3).tolist(), f["into"], f["direction"]) for f in told["forces"]]), ([left], [(top, [20, -10, 30], [0, 0, -1], True, "in")]))
        one = told["forces"][0]
        moved = say(forces=[one | {"spot": True, "direction": "+x", "newtons": 80}]).json()
        self.assertEqual([moved["forces"][0][n] for n in ("at", "way", "newtons")], [[10, -5, 30], [1, 0, 0], 80])
        self.assertNotEqual(moved["version"], told["version"])
        names = [n["name"] for n in prints.ovparts._read(self.run_ / ".print" / key / "loads.glb")[0]["nodes"]]
        self.assertEqual(names, [f"Face {n}" for n in range(1, 7)] + ["Force 80 N"])
        # The same face cannot be held and pushed; the last click counts.
        self.assertEqual((touch(top, "held").json()["held"], say().json()["forces"]), ([left, top], []))
        self.assertEqual(touch(top, "held").json()["held"], [left])
        self.assertEqual(touch(99, "held").json()["held"], [left])
        self.assertEqual([say(**wrong).status_code for wrong in ({"held": [6]}, {"forces": [one | {"newtons": 0}]}, {"forces": [one | {"direction": "up"}]}, {"safety": "x"})], [422] * 4)
        self.assertEqual(self.api.post(at, json={"optimized": True}).json()["message"], "Optimize the infill first.")
        with patch.object(toolbox, "_installed", return_value=True):
            self.assertIn("Click where", self.api.post(at + "/infill").json()["message"])
            touch(top, "force")
            self.assertIn("printed TPU", self.api.post(at + "/infill").json()["message"])

    @unittest.skipUnless(toolbox._installed(prints._row()) or os.environ.get("OPENVERTICAL_TOOL"), "sprue is not here")
    def test_a_part_is_set_up_turned_and_sliced(self):
        self.assertEqual(self.ask(printer="").json()["message"], "Choose your printer.")
        self.assertIn("Sheet is not a closed solid", self.ask(part="Sheet").json()["message"])
        first = self.ask(part="Body", then="best", copies=2).json()
        self.assertEqual((first["part"], first["parts"], first["fits"], first["part_mm"]), ("Body", ["Lid", "Body", "Sheet"], True, [40, 30, 20]))
        self.assertEqual(self.api.get("/api/printers").json()["choice"]["printer"], "Prusa MK4S 0.4 nozzle")
        half = self.ask(part="Body", then="strong", scale=50).json()
        self.assertEqual((sorted(half["part_mm"]), half["scale_percent"], half["strength_percent"] >= first["strength_percent"] > 50), ([10, 15, 20], 50, True))
        # A click on the side that looks along +x, in metres with y up, puts that side down.
        flat = self.ask(part="Body", turn=[1, 0, 0, 0, 1, 0, 0, 0, 1], face=[0.02, 0.015, 0]).json()
        self.assertEqual(flat["part_mm"][2], 40)
        self.assertEqual(self.api.get(f"/api/goal-runs/{RUN}/print/{first['key']}").status_code, 404)  # only the newest setup is kept
        at = f"/api/goal-runs/{RUN}/print/{flat['key']}"
        self.assertEqual(self.api.post(at, json={"supports": "magic"}).status_code, 422)
        self.assertEqual(self.api.post(at, json={"supports": "needed", "infill": 30, "brim": "on"}).status_code, 202)
        for _ in range(600):
            told = self.api.get(at).json()
            if told["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(told["status"], "done", told)
        self.assertGreater(told["result"]["grams"], 3)
        code = self.api.get(at + "/print.gcode")
        self.assertIn('filename="Body.gcode"', code.headers["content-disposition"])
        self.assertIn("sparse_infill_density = 30%", code.text)
        self.assertEqual(self.api.get(at + "/print.glb").content[:4], b"glTF")
        self.assertNotIn(".print", " ".join(p.name for p in self.run_.iterdir() if not p.name.startswith(".")))
        # Held at the bottom and pushed at the top of its 40 mm: denser where the load goes, and the slicer gets the zones.
        if not toolbox._installed(prints._row("infill")) and not os.environ.get("OPENVERTICAL_TOOL"):
            return
        tris, face = prints._lying(self.run_ / ".print" / flat["key"])
        for z, as_ in ((0, "held"), (40, "force")):
            k = int(face[(abs(tris[:, :, 2] - z) < 0.01).all(1)][0])
            loads = self.api.post(at + "/loads", json={"touch": {"part": f"Face {k + 1}", "at": [0, z / 1000, 0], "as": as_}}).json()
        self.api.post(at + "/loads", json={"forces": [loads["forces"][0] | {"direction": "+x", "newtons": 100}]})
        with patch.object(toolbox, "_installed", return_value=True):
            self.assertEqual(self.api.post(at + "/infill").status_code, 202)
        for _ in range(1800):
            told = self.api.get(at + "/infill").json()
            if told["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(told["status"], "done", told)
        found = told["result"]
        self.assertGreater(found["infill_holds"], max(2.8, 1.5 * found["even_infill_holds"]))
        self.assertEqual([self.api.get(f"{at}/{n}").content[:4] for n in ("infill_stress.glb", "infill_map.glb", "loads.glb")], [b"glTF"] * 3)
        self.assertEqual(self.api.post(at, json={"optimized": True}).status_code, 202)
        for _ in range(600):
            told = self.api.get(at).json()
            if told["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(told["status"], "done", told)
        self.assertIn("sparse_infill_pattern = gyroid", self.api.get(at + "/print.gcode").text)
        # Another quality keeps the loads, another way up does not.
        same = self.ask(part="Body", turn=flat["turn"], quality="draft").json()["key"]
        self.assertEqual(len(self.api.post(f"/api/goal-runs/{RUN}/print/{same}/loads", json={}).json()["forces"]), 1)
        other = self.ask(part="Body", then="x").json()["key"]
        self.assertEqual(self.api.post(f"/api/goal-runs/{RUN}/print/{other}/loads", json={}).json()["forces"], [])


if __name__ == "__main__":
    unittest.main()
