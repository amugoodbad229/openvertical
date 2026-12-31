"""Minimal example: atmosphere state, 3D finite-wing VLM, flutter, and 3-grid ASME GCI via ovaero.

Run from repo root:
    $env:PYTHONPATH="."; uv run --project backend python -m aero run ovaero aero/examples/wing_vlm_gci.py
"""
import json
import ovaero


def main():
    air = ovaero.state(mach=2.0, total_pressure=256000.0, total_temperature=288.15, length=0.005)
    wing = {"sections": [(0.0, 0.0, 0.0, 1.0, 2.0), (0.25, 4.0, 0.1, 0.6, 0.0)]}
    vlm = ovaero.lattice([wing], area=6.4, chord=0.82, span=8.0, about=(0.25, 0.0, 0.0), angle=4.0, mach=0.2)
    gci = ovaero.gci([1523944, 302151, 182161], [0.676604, 0.680159, 0.682547], dimensions=3)
    print(
        json.dumps(
            {
                "mach2_tunnel_air": {k: round(air[k], 6) for k in ("speed", "pressure", "temperature", "reynolds")},
                "vlm": {"lift": round(vlm["lift"], 5), "induced_drag": round(vlm["induced_drag"], 6)},
                "gci_example": gci,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
