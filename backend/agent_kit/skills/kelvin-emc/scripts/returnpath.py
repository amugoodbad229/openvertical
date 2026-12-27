"""Where a board's signals lose the ground beneath them, the usual reason why a board radiates.

    uv run --with shapely returnpath.py NAME.kicad_pcb [--ground GND,AGND] [--ignore /SLOW,/LED] [--json]

Two measurements on the saved board, with its zones filled: how much of every net runs without ground copper on the next layer, and which
vias take a signal to another layer without a ground via within 3 mm. Supply nets are left out when their name starts with + or V.
"""

import argparse
import json
import re
import sys
from collections import defaultdict

from shapely import STRtree, union_all
from shapely.geometry import LineString, Point, Polygon


def parse(text):
    stack = [[]]
    for quoted, mark, word in re.findall(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)', text):
        if mark == "(":
            stack.append([])
        elif mark == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(word or quoted)
    return stack[0][0]


def every(node, name):
    return [x for x in node if isinstance(x, list) and x and x[0] == name]


def one(node, name, default=None):
    return next((x[1:] for x in every(node, name)), default)


def xy(node, name):
    return tuple(map(float, one(node, name)[:2]))


def arc(start, middle, end):
    """KiCad gives an arc by three points; the two chords are off by less than a track's width."""
    return LineString([start, middle, end])


def measure(board, grounds, ignored=(), near=3.0):
    names = {n[1]: n[2] for n in every(board, "net") if len(n) > 2}  # before KiCad 10, nets were numbers
    net = lambda node: (lambda n: names.get(n, n))((one(node, "net") or [""])[0])
    # The list goes front, back, inner in the file; the stack is front, inner, back.
    listed = [x[1] for x in one(board, "layers") if x[1].endswith(".Cu")]
    stack = sorted(listed, key=lambda n: (n == "B.Cu", n != "F.Cu", int(re.sub(r"\D", "", n) or 0)))
    copper = defaultdict(list)
    for zone in every(board, "zone"):
        if (one(zone, "net_name") or [net(zone)])[0] in grounds:
            for fill in every(zone, "filled_polygon"):
                copper[one(fill, "layer")[0]].append(Polygon([tuple(map(float, p[1:3])) for p in one(fill, "pts")]).buffer(0))
    if not copper:
        raise SystemExit(f"No filled zone on {', '.join(sorted(grounds))}. Fill the zones and save, or name the ground with --ground.")
    signal = lambda n: n and n not in grounds and n not in ignored and not re.match(r"/?(\+|V[A-Z0-9]*$)", n)
    vias = [(net(v), Point(xy(v, "at"))) for v in every(board, "via")]
    # Clearance rings around pads and vias are not gaps: the current flows around them.
    ground = {layer: union_all(shapes).buffer(0.6).buffer(-0.6) for layer, shapes in copper.items()}
    lost, total = defaultdict(list), defaultdict(float)
    for track in every(board, "segment") + every(board, "arc"):
        name, layer = net(track), one(track, "layer")[0]
        if not signal(name) or layer not in stack:
            continue
        line = LineString([xy(track, "start"), xy(track, "end")]) if track[0] == "segment" else arc(xy(track, "start"), xy(track, "mid"), xy(track, "end"))
        at = stack.index(layer)
        beside = [ground[x] for x in stack[max(0, at - 1):at] + stack[at + 1:at + 2] if x in ground]
        total[name] += line.length
        bare = line.difference(union_all(beside)) if beside else line
        if bare.length > 0.5:
            spot = bare.representative_point()
            lost[name].append((bare.length, layer, round(spot.x, 1), round(spot.y, 1)))
    returns = [p for n, p in vias if n in grounds]
    tree = STRtree(returns)
    alone = [{"net": n, "at": [p.x, p.y]} for n, p in vias if signal(n) and not (returns and len(tree.query(p.buffer(near), "intersects")))]
    rows = [{"net": n, "length_mm": round(total[n], 1), "without_ground_mm": round(sum(x[0] for x in parts), 1), "worst": dict(zip(("mm", "layer", "x", "y"), (round(max(parts)[0], 1), *max(parts)[1:])))}
            for n, parts in lost.items()]
    return {"layers": stack, "nets": len(total), "without_ground": sorted(rows, key=lambda r: -r["without_ground_mm"]), "vias_without_ground_via": alone}


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("board"), ask.add_argument("--ground", default="GND,/GND,GNDA,AGND,PGND,VSS"), ask.add_argument("--ignore", default=""), ask.add_argument("--json", action="store_true")
    want = ask.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with open(want.board, encoding="utf-8") as file:
        found = measure(parse(file.read()), set(want.ground.split(",")), set(want.ignore.split(",")))
    if want.json:
        print(json.dumps(found))
    else:
        print(f"{found['nets']} signal nets on {', '.join(found['layers'])}")
        for r in found["without_ground"]:
            w = r["worst"]
            print(f"  {r['net']}: {r['without_ground_mm']} of {r['length_mm']} mm without ground, the longest piece {w['mm']} mm on {w['layer']} at {w['x']}, {w['y']}")
        for v in found["vias_without_ground_via"]:
            print(f"  {v['net']}: via at {v['at'][0]}, {v['at'][1]} has no ground via within 3 mm")
