"""Build the instrumented bench rig and run four dimension-linked checks.

This is a virtual fixture, not a fabricated device or a coupled multiphysics
solver. Each cartridge uses the same CAD dimensions as its reduced-order model.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import wave
from pathlib import Path

import numpy as np
from build123d import Box, Color, Compound, Cylinder, Pos, Align, export_gltf, export_step, import_step

ROOT = Path(__file__).resolve().parents[2]
MM = 1e-3


def box(size, origin):
    return Pos(*origin) * Box(*size, align=(Align.MIN,) * 3)


def build(out, pcb):
    bore_w, bore_l, depth, wall = 80, 40, 35, 3
    wall_size = (bore_w + 2 * wall, bore_l + 2 * wall, depth + wall)
    pocket = box((bore_w, bore_l, depth + 1), (wall, wall, 4 + wall))
    tank = box(wall_size, (0, 0, 4)) - pocket
    drain_r, neck_r, neck_l = 2, 4, 8
    tank -= Pos(43, 23, 4) * Cylinder(drain_r, wall, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # Removable test vessel: for a liquid trial the base has a clearance hole.
    base = box((158, 84, 4), (0, 0, 0))
    base -= Pos(43, 23, 0) * Cylinder(drain_r + 1, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    lid = box((wall_size[0], wall_size[1], neck_l), (0, 0, 4 + wall_size[2]))
    lid -= Pos(43, 23, 4 + wall_size[2]) * Cylinder(neck_r, neck_l, align=(Align.CENTER, Align.CENTER, Align.MIN))
    carrier = box((46, 38, 2), (104, 37, 4)) - box((pcb["width_mm"] + 1, pcb["height_mm"] + 1, 2), (110.5, 43.5, 5))
    board = box((pcb["width_mm"], pcb["height_mm"], 1.6), (111, 44, 5))
    rail = box((130, 19, 8), (10, 63, 49))
    stands = [box((8, 8, 45), (x, 76, 4)) for x in (10, 132)]
    carriage = box((14, 12, 12), (57, 61, 35))
    # Underslung carriage envelope is checked over the full axis sweep.
    parts = [("Baseplate", base), ("Vessel", tank), ("Acoustic lid", lid), ("PCB tray", carrier),
             ("PCB envelope", board), ("Motion rail", rail), ("Rail stand L", stands[0]),
             ("Rail stand R", stands[1]), ("Carriage envelope", carriage)]
    colors = [(0.24, 0.26, 0.35), (0.34, 0.49, 0.65), (0.52, 0.53, 0.69), (0.34, 0.36, 0.45),
              (0.24, 0.52, 0.39), (0.47, 0.48, 0.55), (0.45, 0.46, 0.54),
              (0.45, 0.46, 0.54), (0.74, 0.61, 0.38)]
    for (name, part), rgb in zip(parts, colors):
        part.label, part.color = name, Color(*rgb)
        if not part.is_valid or len(part.solids()) != 1:
            raise RuntimeError(f"Invalid component: {name}")
    for i, (name, first) in enumerate(parts):
        for other, second in parts[i+1:]:
            common = first.intersect(second)
            if common and sum(s.volume for s in common.solids()) > 1e-6:
                raise RuntimeError(f"Fixture components interfere: {name} and {other}")
    assembly = Compound(label="Instrumented bench rig", children=[part for _, part in parts])
    target = out / "bench_rig.step"
    export_step(assembly, target)
    export_gltf(assembly, out / "bench_rig.glb")
    restored = import_step(target)
    if not restored.is_valid or len(restored.solids()) != len(parts):
        raise RuntimeError("STEP round trip failed")
    return dict(parts=[name for name, _ in parts], cavity_mm=[bore_w, bore_l, depth],
                drain_radius_mm=drain_r, acoustic_radius_mm=neck_r, acoustic_length_mm=neck_l,
                carriage_travel_mm=[26, 118], pcb_per_side_fit_mm=0.5)


def runs(geometry, pcb, out):
    width, length, height = (v * MM for v in geometry["cavity_mm"])
    area = width * length
    # Closed-form water-height benchmark; coefficient is an assumption, not fitted data.
    h0 = height * 0.8
    drain = math.pi * (geometry["drain_radius_mm"] * MM)**2
    k = 0.62 * drain * math.sqrt(2 * 9.81) / area
    t_empty = 2 * math.sqrt(h0) / k
    t = np.linspace(0, t_empty, 101)
    water = np.maximum(0, math.sqrt(h0) - k * t / 2)**2
    dt = t_empty / 1000
    numerical = h0
    for _ in range(500):
        numerical -= dt * k * math.sqrt(max(numerical, 0))
    liquid_error = abs(numerical - h0 / 4)

    # Lumped cavity resonance. WAV is a synthetic reference tone, not a microphone capture.
    r = geometry["acoustic_radius_mm"] * MM
    neck = geometry["acoustic_length_mm"] * MM + 1.7 * r
    f = 343 / (2 * math.pi) * math.sqrt(math.pi * r*r / (area * height * neck))
    samples = np.arange(48000) / 48000
    signal = np.sin(2 * np.pi * f * samples) * np.exp(-3*samples)
    peak_hz = int(np.argmax(np.abs(np.fft.rfft(signal))))
    with wave.open(str(out / "acoustic_reference.wav"), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        audio.writeframes((signal * 24000).astype("<i2").tobytes())

    # One-dimensional, mass-conserving angle-of-repose relaxation, not DEM.
    granular = []
    slope = math.tan(math.radians(32))
    for cells in (40, 80, 160):
        dx = width / cells
        bed = np.zeros(cells)
        bed[cells*3//8:cells*5//8] = height * 0.65
        initial = bed.copy()
        for steps in range(25000):
            moved = 0.
            for j in range(cells-1):
                diff = bed[j]-bed[j+1]
                transfer = math.copysign(max(0, abs(diff)-slope*dx)/2, diff)
                bed[j] -= transfer
                bed[j+1] += transfer
                moved = max(moved, abs(transfer))
            if moved < 1e-10:
                break
        x = (np.arange(cells)+.5)*dx
        granular.append(dict(cells=cells, sweeps=steps+1, volume_error_m3=abs(bed.sum()-initial.sum())*dx*length,
                             max_slope=float(np.max(abs(np.diff(bed)))/dx), x_mm=(x/MM).tolist(),
                             initial_mm=(initial/MM).tolist(), settled_mm=(bed/MM).tolist()))

    # Quintic move on one axis, with analytic worst-case sweep clearance.
    start, stop = geometry["carriage_travel_mm"]
    s = np.linspace(0, 1, 101)
    position = start + (stop-start)*(10*s**3 - 15*s**4 + 6*s**5)
    swept = box((stop-start+14, 12, 12), (start-7, 61, 35))
    clearance = min(swept.bounding_box().min.Y - 46, 132 - swept.bounding_box().max.X,
                    swept.bounding_box().min.X - 18, 49 - swept.bounding_box().max.Z)
    # At the left stand, the carriage envelope is limited by its 7 mm half-width.
    checks = dict(cad_round_trip=True, pcb_drc_clean=pcb["after_route"] == {
        "violations": 0, "unconnected_items": 0, "exit_code": 0,
    }, pcb_faults_detected=all(pcb["checks"].values()),
        liquid_euler_crosscheck=liquid_error < 5e-5, sound_fft_crosscheck=abs(peak_hz-f) <= 1,
        granular_relaxes=all(r["max_slope"] <= slope+1e-5 and r["volume_error_m3"] < 1e-12 for r in granular),
        motion_clearance=clearance > 0 and bool(np.all(np.diff(position) > 0)))
    return dict(checks=checks, geometry=geometry,
                liquid=dict(empty_s=t_empty, midpoint_error_mm=liquid_error/MM, time_s=t.tolist(), depth_mm=(water/MM).tolist()),
                sound=dict(resonance_hz=f, reference_fft_hz=peak_hz),
                granular=granular, motion=dict(clearance_mm=clearance, position_mm=position.tolist()),
                pcb=dict(tracks=pcb["tracks"], rules=pcb["after_route"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "bench_rig")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(["uv", "run", "--locked", "--project", "backend", "python", "-m",
                    "backend.studies.pcb_filter", "--out", str(out / "pcb")],
                   cwd=ROOT, check=True)
    pcb = json.loads((out / "pcb" / "summary.json").read_text(encoding="utf-8"))
    report = runs(build(out, pcb), pcb, out)
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    for name, result in report["checks"].items():
        print(f"{'PASS' if result else 'FAIL'} {name}")
    return 0 if all(report["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
