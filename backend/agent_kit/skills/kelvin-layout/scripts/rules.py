"""Set the design rules of a KiCad project before its board is built.

    uv run rules.py NAME.kicad_pro [--track 0.2] [--gap 0.15] [--class NAME:TRACK:GAP:NET,NET] ...
"""

import argparse
import json
from pathlib import Path

ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ask.add_argument("project", type=Path)
ask.add_argument("--track", type=float, default=0.2)
ask.add_argument("--gap", type=float, default=0.15)
ask.add_argument("--class", dest="classes", action="append", default=[], metavar="NAME:TRACK:GAP:NET,NET")
want = ask.parse_args()


def size(name, track, gap, order):
    return {"name": name, "track_width": track, "clearance": gap, "via_diameter": 0.6, "via_drill": 0.3, "priority": order}


data = json.loads(want.project.read_text(encoding="utf-8"))
classes, patterns = [size("Default", want.track, want.gap, 2147483647)], []
for order, text in enumerate(want.classes):
    name, track, gap, nets = text.split(":", 3)
    classes.append(size(name, float(track), float(gap), order))
    patterns += [{"netclass": name, "pattern": net} for net in nets.split(",") if net]
data["net_settings"] = {"meta": {"version": 4}, "classes": classes, "netclass_patterns": patterns}
smallest = {key: min(c[key] for c in classes) for key in ("track_width", "clearance")}
data.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {}).update(
    {"min_clearance": smallest["clearance"], "min_track_width": min(0.15, smallest["track_width"]), "min_copper_edge_clearance": 0.3,
     "min_via_diameter": 0.5, "min_through_hole_diameter": 0.3})
want.project.write_text(json.dumps(data, indent=2), encoding="utf-8")
print(", ".join(f"{c['name']} {c['track_width']} mm / {c['clearance']} mm" for c in classes))
