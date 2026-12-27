import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "agent_kit"))
import ovparts  # noqa: E402


def cube(path, size, name):
    """A GLB with one box from the origin to size, y up."""
    corners = [(x * size[0], y * size[1], z * size[2]) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    blob = b"".join(struct.pack("<3f", *c) for c in corners)
    tree = {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": name}], "buffers": [{"byteLength": len(blob)}],
            "bufferViews": [{"buffer": 0, "byteLength": len(blob)}], "materials": [{"name": name}], "textures": [{"source": 0}], "images": [{"uri": name}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [0, 0, 0], "max": list(size)}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0, "mode": 0}]}]}
    tree["materials"][0]["pbrMetallicRoughness"] = {"baseColorTexture": {"index": 0}}
    text = json.dumps(tree).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(blob)) + struct.pack("<I", len(text)) + b"JSON" + text + struct.pack("<I", len(blob)) + b"BIN\0" + blob)


class PartsTests(unittest.TestCase):
    def test_an_assembly_puts_every_part_where_it_belongs(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cube(folder / "cad.glb", (0.04, 0.01, 0.02), "Lid")  # metres, y up: 40 wide, 10 high, 20 deep
            cube(folder / "raw.glb", (4, 2, 1), "Lid")           # the same kind of file in mm with z up
            sizes = ovparts.assembly(folder / "all.glb", [
                {"file": folder / "cad.glb"},
                {"file": folder / "raw.glb", "unit": "mm", "up": "z", "turn": (0, 0, 90), "at": (10, 0, 5)},
            ])
            self.assertEqual(sizes[str(folder / "cad.glb")], [[0, -20, 0], [40, 0, 10]])
            self.assertEqual(sizes[str(folder / "raw.glb")], [[8, 0, 5], [10, 4, 6]])
            tree, data = ovparts._read(folder / "all.glb")
            self.assertEqual([n["name"] for n in tree["nodes"] if "mesh" in n], ["Lid", "Lid (2)"])
            self.assertEqual([tree["materials"][m["primitives"][0]["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"] for m in tree["meshes"]], [0, 1])
            self.assertEqual([t["source"] for t in tree["textures"]], [0, 1])
            second = tree["bufferViews"][tree["accessors"][1]["bufferView"]]
            self.assertEqual(struct.unpack_from("<3f", data, second["byteOffset"] + 7 * 12), (4, 2, 1))
            both = ovparts.assembly(folder / "again.glb", [{"file": folder / "all.glb"}])  # an assembly can go into another
            self.assertEqual(both[str(folder / "all.glb")], [[0, -20, 0], [40, 4, 10]])

    def test_library_tables_of_this_computer_are_not_findings(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "drc.json"
            report.write_text(json.dumps({"violations": [{"type": "lib_footprint_issues"}, {"type": "clearance"}], "unconnected_items": [{"type": "unconnected_items"}]}), encoding="utf-8")
            self.assertEqual([r["type"] for r in ovparts._findings(report)], ["clearance", "unconnected_items"])
            self.assertIsNone(ovparts._findings(Path(temp) / "none.json"))


if __name__ == "__main__":
    unittest.main()
