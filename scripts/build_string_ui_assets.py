"""Render STRING World simulation artifacts into UI frame sequences."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
OUT = RUNS / "string_world_ui"

BG = "#101116"
INK = "#efeff5"
MUTED = "#a0a0b2"
GRID = "#8b8b9f"
LINE = "#414152"
ACCENT = "#b4a9fa"
WATER = "#7cc4ff"
LEFT = "#8fb8ff"
RIGHT = "#f3b37a"
CRUMB = "#f18d8b"


def read_ply(path: Path) -> np.ndarray:
    data = path.read_bytes()
    marker = b"end_header\n"
    start = data.index(marker) + len(marker)
    header = data[:start].decode("ascii")
    count = int(
        next(line for line in header.splitlines() if line.startswith("element vertex")).split()[-1]
    )
    return np.frombuffer(data[start : start + count * 12], dtype="<f4").reshape(count, 3).copy()


def figure() -> tuple[plt.Figure, plt.Axes]:
    fig = plt.figure(figsize=(9.6, 5.6), dpi=100)
    fig.patch.set_facecolor(BG)
    ax = fig.add_axes([0.07, 0.11, 0.9, 0.82])
    ax.set_facecolor(BG)
    return fig, ax


def style(ax: plt.Axes, xlim: tuple[float, float], ylim: tuple[float, float]) -> None:
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal")
    ax.set_xlabel("x (m)", color=MUTED)
    ax.set_ylabel("z (m)", color=MUTED)
    ax.tick_params(colors=MUTED)
    ax.grid(alpha=0.15, color=GRID)
    for spine in ax.spines.values():
        spine.set_color(LINE)


def save_frames(fig: plt.Figure, folder: Path, count: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.jpg"):
        old.unlink()
    for index in range(count):
        fig.savefig(folder / f"frame_{index:03d}.jpg", dpi=100, facecolor=fig.get_facecolor())


def build_bread() -> dict:
    source = RUNS / "string_world_mpm" / "tear64"
    files = sorted(source.glob("sim_*.ply"))
    frames = [read_ply(path) for path in files]
    labels = np.load(source / "damage.npz")["labels"]
    indices = list(range(0, len(frames), 3))
    if indices[-1] != len(frames) - 1:
        indices.append(len(frames) - 1)
    folder = OUT / "bread-tear"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.jpg"):
        old.unlink()
    fig, ax = figure()
    for output_index, index in enumerate(indices):
        ax.clear()
        ax.set_facecolor(BG)
        points = frames[index]
        ax.scatter(points[labels == 0, 0], points[labels == 0, 2], s=7, c=LEFT, alpha=0.84, linewidths=0)
        ax.scatter(points[labels == 1, 0], points[labels == 1, 2], s=7, c=RIGHT, alpha=0.84, linewidths=0)
        ax.scatter(points[labels < 0, 0], points[labels < 0, 2], s=7, c=CRUMB, alpha=0.9, linewidths=0)
        hand = np.load(source / f"hand_{index:06d}.npz")
        centers, radii = hand["centers"], hand["radii"]
        ax.scatter(centers[:, 0], centers[:, 2], s=np.clip(radii * 420, 2, 45), facecolors="none", edgecolors=ACCENT, alpha=0.35, linewidths=0.7)
        style(ax, (0.15, 0.85), (0.08, 0.43))
        fig.savefig(folder / f"frame_{output_index:03d}.jpg", dpi=100, facecolor=BG)
    plt.close(fig)
    return {
        "id": "bread-tear", "title": "Bread tear", "subtitle": "Two-handed pull",
        "frames": len(indices), "fps": 15,
        "duration_s": round(len(indices) / 15, 2), "width": 960, "height": 560,
        "frame_pattern": "bread-tear/frame_{index:03d}.jpg", "source_frames": len(frames),
        "gif_url": "/artifacts/string_world_mpm/tear64/tear64.gif",
        "stats": [{"label": "Grid", "value": "64³"}, {"label": "Particles", "value": "1,484"}, {"label": "Fragments", "value": "2"}, {"label": "Separation", "value": "0.463 m"}, {"label": "Verdict", "value": "V3 PASS"}],
        "description": "Two hands grasp and pull the loaf apart. Colors distinguish the two main fragments and crumbs.",
    }


def build_water(kind: str) -> dict:
    source = RUNS / "string_world_mpm" / kind
    files = sorted(source.glob("sim_*.ply"))
    folder = OUT / kind
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.jpg"):
        old.unlink()
    fig, ax = figure()
    for index, path in enumerate(files):
        points = read_ply(path)
        ax.clear()
        ax.set_facecolor(BG)
        ax.scatter(points[:, 0], points[:, 2], s=0.8, c=WATER, alpha=0.72, linewidths=0)
        if kind == "fluid":
            ax.add_patch(plt.Rectangle((0.2, 0.13), 0.6, 0.6, fill=False, ec=ACCENT, lw=1.3))
            style(ax, (0.16, 0.84), (0.1, 0.76))
        else:
            ax.add_patch(plt.Rectangle((0.12, 0.03), 0.12, 0.12, fill=False, ec=ACCENT, lw=1.4))
            style(ax, (0.08, 0.32), (0.0, 0.32))
        fig.savefig(folder / f"frame_{index:03d}.jpg", dpi=100, facecolor=BG)
    plt.close(fig)
    if kind == "fluid":
        return {
            "id": "fluid", "title": "Water dam break", "subtitle": "Open-box collapse",
            "frames": len(files), "fps": 12, "duration_s": round(len(files) / 12, 2),
            "width": 960, "height": 560, "frame_pattern": "fluid/frame_{index:03d}.jpg", "source_frames": len(files),
            "gif_url": "/artifacts/string_world_mpm/fluid/fluid_mpm.gif",
            "stats": [{"label": "Grid", "value": "100³"}, {"label": "Particles", "value": "15,058"}, {"label": "Frames", "value": "61"}, {"label": "FPS", "value": "30"}],
            "description": "A water column collapses and sloshes in an open box.",
        }
    return {
        "id": "pour", "title": "Water pour", "subtitle": "Test tube into a container",
        "frames": len(files), "fps": 12, "duration_s": round(len(files) / 12, 2),
        "width": 960, "height": 560, "frame_pattern": "pour/frame_{index:03d}.jpg", "source_frames": len(files),
        "gif_url": "/artifacts/string_world_mpm/pour/pour_mpm.gif",
        "stats": [{"label": "Grid", "value": "80³"}, {"label": "Particles", "value": "57,796"}, {"label": "Frames", "value": "61"}, {"label": "FPS", "value": "30"}],
        "description": "A tilted test tube pours water into a pool. The plot shows particle positions in the x-z plane.",
    }


def build_filament() -> dict:
    trace = np.load(RUNS / "string_world_filament" / "filament_trace.npz")
    positions = trace["positions"]
    folder = OUT / "filament"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.jpg"):
        old.unlink()
    fig, ax = figure()
    for index, points in enumerate(positions):
        ax.clear()
        ax.set_facecolor(BG)
        offset = 2.0 * (index + 1) / len(positions)
        ax.plot(points[:, 0], points[:, 2], "-o", color=ACCENT, lw=2, ms=3)
        ax.axvline(offset - 0.28, color=CRUMB, alpha=0.55)
        ax.axvline(offset + 0.28, color=CRUMB, alpha=0.55)
        style(ax, (-2.4, 3.2), (5.8, 12.3))
        fig.savefig(folder / f"frame_{index:03d}.jpg", dpi=100, facecolor=BG)
    plt.close(fig)
    return {
        "id": "filament", "title": "Filament contact", "subtitle": "Moving pads pull a cable",
        "frames": len(positions), "fps": 12,
        "duration_s": round(len(positions) / 12, 2), "width": 960, "height": 560,
        "frame_pattern": "filament/frame_{index:03d}.jpg", "source_frames": len(positions),
        "gif_url": "/artifacts/string_world_filament/filament_contact.gif",
        "stats": [{"label": "Nodes", "value": "28"}, {"label": "Frames", "value": "60"}, {"label": "Max tension", "value": "0.0468 mN"}, {"label": "Finite", "value": "Yes"}],
        "description": "The red guides mark two pads as they pull the cable 2 mm.",
    }


def save_replay(sim: dict) -> None:
    """Export the same unbranded frames used in the simulator."""
    from PIL import Image

    frames = []
    for index in range(sim["frames"]):
        with Image.open(OUT / sim["frame_pattern"].format(index=index)) as frame:
            frame.thumbnail((720, 420), Image.Resampling.LANCZOS)
            frames.append(frame.convert("RGB").quantize(colors=96))
    frames[0].save(OUT / sim["id"] / "replay.gif", save_all=True, append_images=frames[1:],
                   duration=round(1000 / sim["fps"]), loop=0)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    simulations = [build_bread(), build_water("fluid"), build_water("pour"), build_filament()]
    for simulation in simulations:
        save_replay(simulation)
    manifest = {
        "generated_at": "2026-12-21",
        "simulations": simulations,
    }
    (OUT / "index.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(OUT), "simulations": [row["id"] for row in simulations], "frames": [row["frames"] for row in simulations]}))


if __name__ == "__main__":
    main()
