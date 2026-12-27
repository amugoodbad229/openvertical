"""Parametric mounting plate worker. Run in the locked CAD environment."""

import argparse
import json
import math
from pathlib import Path

from build123d import Align, Box, Cylinder, Pos, Vector, export_gltf, export_step, import_step


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("width-mm", "height-mm", "thickness-mm", "hole-mm"):
        parser.add_argument("--" + key, type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    w, h, t, d = args.width_mm, args.height_mm, args.thickness_mm, args.hole_mm
    if not (20 <= min(w, h) <= max(w, h) <= 250 and 1 <= t <= 20 and 1 <= d <= 12
            and min(w, h) >= 4*d+4):
        parser.error("Invalid plate dimensions.")
    offset = d+2
    centers = [(x, y) for x in (offset, w-offset) for y in (offset, h-offset)]
    model = Box(w, h, t, align=(Align.MIN,) * 3)
    for x, y in centers:
        model -= Pos(x, y, -1)*Cylinder(d/2, t+2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    model.label = "Four-hole mounting plate"
    args.out.mkdir(parents=True, exist_ok=True)
    export_step(model, args.out / "plate.step")
    export_gltf(model, args.out / "plate.glb")
    reimport = import_step(args.out / "plate.step")
    expected = w*h*t - 4*math.pi*(d/2)**2*t
    checks = {
        "one_valid_solid": reimport.is_valid and len(reimport.solids()) == 1,
        "volume_matches_four_through_holes": math.isclose(reimport.volume, expected, rel_tol=1e-7),
        "all_four_hole_centers_clear": all(not reimport.solids()[0].is_inside(Vector(x,y,z))
                                           for x,y in centers for z in (.1*t, .5*t, .9*t)),
    }
    report = dict(width_mm=w, height_mm=h, thickness_mm=t, hole_mm=d, hole_centers_mm=centers,
                  volume_mm3=reimport.volume, checks=checks)
    (args.out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
