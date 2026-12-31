# /// script
# requires-python = "==3.11.*"
# dependencies = ["numpy>=2.3", "opencamlib>=2023.1.11", "raygeo>=2.10.1", "dunnock==2.0.0"]
# ///
"""From a finished part to a checked machine program and its film: 3D printer, CNC mill, laser cutter.

    uv run sprue.py printers p1s                                                   what is the printer called?
    uv run sprue.py setup part.stl --printer ... --then strong                      print_setup.stl, print_setup.glb: the strongest way up, on the bed of that printer (--then best: least support)
    uv run sprue.py print part.stl --printer "Bambu Lab P1S 0.4 nozzle" --material PLA      print.gcode, print.glb, print.json
    uv run sprue.py print arm.stl --printer ... --waves --smooth-top                 level overhangs in the air without supports; curved tops without steps
    uv run sprue.py print part.stl --printer ... --strong 0 0 0 20 40 12              twice the infill in that box: put it round the highest stress your FEA found
    uv run sprue.py print part.stl --printer ... --zone zone_1.stl 20 --zone zone_2.stl 35    a density of its own inside each closed STL, from the outside in; ovinfill.py makes them from loads
    uv run sprue.py cnc part.stl --material aluminium --every-side                 cam_*.nc, cam.glb and one film more for every further side, cam.json
    uv run sprue.py laser plate.svg lid.svg --material plywood --thickness 3 --copies 3     laser.nc, laser.glb, laser.json; laser_2 and so on for further sheets
    uv run sprue.py print --help                                                   every setting

--every-side picks the sides by what a tool in its holder reaches; "surface_finished_percent" and "warnings" say what stays, "stick_out_mm" how
long each tool has to be, "clamping" how the part is held. --both-sides only turns the block over.

The part is a closed solid as STL in mm, the way it lies on the machine, z up; a laser job also takes SVG or DXF. The answer is one JSON
object: "ok" with what was measured on the finished program and the sha256 of every file, or "why" it was refused, exit code 1.
It never starts a machine: a person looks at the film first.

https://github.com/amugoodbad229/sprue (AGPL-3.0, with the slicing engine of OrcaSlicer) runs as a program of its own.
"""

import json
import os
from pathlib import Path
import struct
import subprocess
import sys


def home():
    for place in (os.environ.get("OPENVERTICAL_TOOL"), os.environ.get("SPRUE"), Path.home() / ".openvertical" / "toolbox" / "sprue"):
        if place and (Path(place) / "src" / "sprue" / "cli.py").is_file():
            return Path(place)
    sys.exit(json.dumps({"ok": False, "why": "sprue is not on this computer yet. The app fetches it into its toolbox."}))


def _start(words, **how):
    env = os.environ | {"PYTHONPATH": str(home() / "src"), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-P", "-m", "sprue.cli", *map(str, words)], env=env, text=True, encoding="utf-8", **how)


def run(*words):
    """The answer of sprue, as a dict."""
    done = _start(words, capture_output=True)
    return json.loads(done.stdout) if done.returncode < 2 and done.stdout.strip() else {"ok": False, "why": done.stderr.strip()[-2000:]}


def _self_test():
    """A 20 x 20 x 3 mm plate through all three machines."""
    p = [(x, y, z) for z in (0, 3) for x, y in ((0, 0), (20, 0), (20, 20), (0, 20))]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [f for i in range(4) for f in ((i, (i + 1) % 4, 4 + (i + 1) % 4), (i, 4 + (i + 1) % 4, 4 + i))]
    Path("plate.stl").write_bytes(b"\0" * 80 + struct.pack("<I", len(faces)) + b"".join(struct.pack("<12fH", 0, 0, 0, *(v for k in f for v in p[k]), 0) for f in faces))
    for words, film in ((("laser", "plate.stl", "--material", "plywood"), "laser.glb"), (("cnc", "plate.stl"), "cam.glb"), (("print", "plate.stl", "--printer", "Prusa MK4S 0.4 nozzle"), "print.glb")):
        told = run(*words)
        assert told["ok"] and Path(film).is_file(), told
    assert abs(told["printed_height_mm"] - 3) < 0.05 and told["footprint_error_mm"] < 0.3, told
    print("sprue ok: laser, CNC and 3D print")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(_start(sys.argv[1:]).returncode)
    _self_test()
