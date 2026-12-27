# /// script
# requires-python = ">=3.12"
# dependencies = ["fastapi", "pydantic", "python-multipart", "numpy", "scipy", "shapely", "ezdxf", "trimesh", "mapbox-earcut", "manifold3d", "networkx", "segno", "matplotlib"]
# ///
"""A thin, flexible touch sensor for any flat or rollable surface: a grid of pressure points on a flat cable, a sheet over
it that conducts better the harder it is pressed, and a printed case. Then what it reads when something presses it.

    import ovtouch                       (your script needs the dependencies in the block above)
    result = ovtouch.make([(0, 0), (24, 0), (24, 36), (0, 36)], "touch", point_mm=3.6, pitch_mm=3.9, cable="bottom")
    result["points"], result["errors"], result["report"]
    read = ovtouch.press("touch", 5.0, "sphere", at=(12, 18), radius_mm=10)
    read["force_n"], read["read_n"], read["felt"], read["full"], read["centre"]

Give the outline in mm; the cable leaves at "bottom", "right", "top" or "left" and needs a straight edge there of about 20 mm (30-pin,
up to 15 x 15 points) or 32 mm (60-pin, up to 30 x 30). Points are at least 1.5 mm. film: "linqstat" 0.2 mm, "textile" 0.15 mm or
"velostat" 0.1 mm; the pocket of the case fits it. case={"bumps": True} prints a lid that also reads sideways force, {"hatch": True}
one that spreads a press less. Written into the folder: board.kicad_pcb with its Gerbers, velostat/, case_bottom.stl, case_top.stl,
case.json, preview.svg, and touch.glb beside it for the Viewer and the assembly. The case, touch.glb and press() all use the
outline's own frame: its x and y, z out of the sensor. manifest.json does not: it starts at the middle of the cable edge.
"""

import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

HOME = Path(os.environ.get("OPENVERTICAL_TOOL") or Path.home() / ".openvertical" / "toolbox" / "opentac")
CABLE = 0.11  # mm, the flexible board
FILMS = {"linqstat": (0.2, "v2"), "textile": (0.15, "v3"), "velostat": (0.1, None)}  # mm, and OpenTac's measured response


def make(outline, folder="touch", point_mm=3.6, pitch_mm=3.9, cable="bottom", grow=True, case=None, film="linqstat", **more):
    sys.path[:0] = [str(HOME), str(HOME / ".claude/skills/opentac/helpers")]
    import generate
    import numpy as np
    import outline as shapes
    import preflight

    sheet_mm = FILMS[film][0]
    shapes._SIDES = {"bottom": 0, "right": 1, "top": 2, "left": 3}  # OpenTac 0.1.0 has the other three mixed up
    ring = shapes.resample_closed(np.asarray(outline, float), n=160, smooth=False)
    along, up = (0, 1) if cable in ("bottom", "top") else (1, 0)
    columns, rows = (int(np.ptp(ring[:, i]) // pitch_mm) for i in (along, up))
    edge = shapes.with_flat_cable_edge(ring, side=cable, width_mm=max(20, shapes.min_cable_edge_mm(rows, columns, readout_board=more.get("readout_board", "auto")) or 20))
    if wrong := shapes.validate(edge, rows=rows, cols=columns):
        raise ValueError("The outline does not work: " + "; ".join(map(str, wrong)))
    sizes = dict(pixel_w_mm=point_mm, pixel_h_mm=point_mm, pitch_x_mm=pitch_mm, pitch_y_mm=pitch_mm)
    warned = preflight.preflight(edge, point_mm, point_mm, pitch_mm, pitch_mm, router="hug")["warnings"]
    done = generate.generate_board(edge, folder, board_mode="expand" if grow else "fixed_keepout", **sizes, **more)
    edit, drc = done["edit_data"], done["drc"]

    from opentac.cad import main
    from opentac.cad.export.velostat import velostat_polygon
    from opentac.cad.pipeline.case import build_case
    from opentac.cad.pipeline.geometry import cable_transform
    import trimesh

    board, wanted = main._case_inputs(edit, {"recess_depth_mm": round(CABLE + sheet_mm, 1)} | (case or {}), None)
    shell = build_case(*board["args"], wanted, tail_extension=board["tail_extension"])
    folder = Path(folder)
    turned, middle, flip = cable_transform(edge)
    back = np.eye(4)
    back[:2, :2], back[:2, 3] = turned.T * (-1 if flip else 1), middle  # from the board's frame to the outline's
    shell.bottom.apply_transform(back)
    shell.top.apply_transform(back)
    (folder / "case.json").write_text(json.dumps({"film": film, "to_outline": back.tolist(), **shell.stats}, indent=1), encoding="utf-8")
    for name, mesh in (("case_bottom", shell.bottom), ("case_top", shell.top)):
        mesh.export(folder / f"{name}.stl")
    sheet = velostat_polygon(edit["layout"], np.asarray(edit["outline"], float))
    sheet = trimesh.util.concatenate([trimesh.creation.extrude_polygon(p, sheet_mm) for p in getattr(sheet, "geoms", [sheet])])
    sheet.apply_transform(back)
    floor = wanted.plate_thickness_mm
    _show(folder, sheet, shell, floor, floor + wanted.recess_depth_mm, back, "Velostat sheet" if film == "velostat" else "Pressure sheet")
    return {"points": len(board["active"]), "errors": drc, "report": done["report"], "warnings": [*warned, *shell.warnings], "case": shell.stats}


def sensor(folder, **material):
    """The finished sensor as a model to press: OpenTac's bump model for a lid with bumps, otherwise its foam model."""
    sys.path[:0] = [str(HOME)]
    from opentac.sim import Sensor, foam

    bumps = json.loads((Path(folder) / "case.json").read_text(encoding="utf-8"))["bumps"]
    model = Sensor(str(Path(folder) / "manifest.json"), model="mujoco" if bumps else "foam", **material)
    if not bumps:
        # On its own 0.5 mm grid each point collects from more than one pitch, and the points add up to as much as 1.6 times the press.
        cells = 2 * int(model.pitch_mm) + 1
        foam.GRID_MM = model.pitch_mm / cells * 1.0001
    return model


def press(folder, force_n, shape="sphere", at=None, gain=1.0, material=None, **more):
    """What the sensor reads under a press of force_n newtons at a point of the outline.

    Shapes: "sphere", "disc", "bar" (length_mm, angle_deg) for a flat lid; "sphere", "cylinder", "plane" for a lid with bumps; all
    with radius_mm. gain scales the amplifier: 1, 1/3.1, 1/10, 1/38, 1/148 are the steps of the 60-pin readout board.
    """
    import numpy as np

    model, notes = sensor(folder, **(material or {})), json.loads((Path(folder) / "case.json").read_text(encoding="utf-8"))
    from opentac.sim import Readout

    back = np.array(notes["to_outline"])
    where = None if at is None else back[:2, :2].T @ (np.asarray(at, float) - back[:2, 3])
    if "angle_deg" in more:
        more["angle_deg"] -= float(np.degrees(np.arctan2(back[1, 0], back[0, 0])))
    force = np.nan_to_num(model.press(shape, where, force_n, **more).taxels)
    xy = model.manifest.xy @ back[:2, :2].T + back[:2, 3]
    out = {"force_n": force, "xy": xy, "read_n": float(force.sum()), "centre": (force @ xy / force.sum()).tolist() if force.sum() else None}
    if profile := FILMS[notes["film"]][1]:
        response, pitch = Readout.from_profile(profile), model._pitch_m()
        # The same press reads differently from one time to the next; the lowest and the highest that were measured.
        low, high = (response.counts(force, pitch, gain=gain * g) for g in response.gain_range)
        out |= {"counts": (low, high), "felt": int((low > 3 * response.noise_counts).sum()), "full": int((high >= response.adc_max).sum()),
                "beyond": int(response.extrapolating(force, pitch).sum())}
    return out


def _show(folder, sheet, shell, floor, lid, back, film):
    """touch.glb: the case, the sheet and the flat cable, each a named part where it belongs."""
    import trimesh

    import ovparts

    def part(mesh, name, colour, up=0.0):
        mesh = mesh.copy()
        mesh.apply_translation((0, 0, up))
        colour = [round(255 * (c / 255) ** 2.2) for c in colour] + [255]  # glTF counts light, not what a screen shows
        mesh.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(name=name, baseColorFactor=colour, metallicFactor=0.0, roughnessFactor=0.7))
        scene.add_geometry(mesh, node_name=name, geom_name=name)

    scene = trimesh.Scene()
    part(shell.bottom, "Case bottom", [52, 56, 64])
    part(sheet, film, [70, 72, 80], floor + CABLE)
    part(shell.top, "Case top", [222, 118, 62], lid)
    with tempfile.TemporaryDirectory() as temp:
        solids, cable = Path(temp) / "solids.glb", Path(temp) / "cable.glb"
        scene.export(solids)
        # The file says 1.6 mm like every KiCad board; the 3D picture has to be as thin as the real film.
        text = (folder / "board.kicad_pcb").read_text(encoding="utf-8")
        (Path(temp) / "cable.kicad_pcb").write_text(text.replace("(thickness 1.6)", f"(thickness {CABLE})"), encoding="utf-8")
        ovparts.export_board(Path(temp) / "cable.kicad_pcb", cable)
        # The picture's origin is the middle of the made board, connector end included; KiCad counts y downwards.
        cuts = [c.split('"Edge.Cuts"')[0] for c in text.split("(gr_")[1:] if '"Edge.Cuts"' in c]
        edge = [(float(x), -float(y)) for c in cuts for x, y in re.findall(r"\((?:start|mid|end|xy) (\S+) ([^\s)]+)\)", c)]
        x, y = ((min(p[i] for p in edge) + max(p[i] for p in edge)) / 2 for i in (0, 1))
        at = [float(back[i][0] * x + back[i][1] * y + back[i][3]) for i in (0, 1)]
        ovparts.assembly(folder.parent / f"{folder.name}.glb", [
            {"file": solids, "unit": "mm", "up": "z"},
            {"file": cable, "names": {"PCB": "Flat cable"}, "at": (*at, floor + CABLE / 2),
             "turn": (0, 0, math.degrees(math.atan2(back[1][0], back[0][0])))},
        ])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        made = make([(0, 0), (40, 0), (40, 40), (0, 40)], Path(temp) / "touch")
        read = press(Path(temp) / "touch", 5.0, radius_mm=6, at=(20, 20))
        print(f"{made['points']} points, {made['errors']}, 5 N reads {read['read_n']:.2f} N at {read['centre']}")
        assert abs(read["read_n"] / 5 - 1) < 0.1 and math.dist(read["centre"], (20, 20)) < 1
