"""Cut the real OpenVertical screen recording using its recorded action cue sheet."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
FPS = 60

@dataclass(frozen=True)
class Shot:
    title: str
    source: Path
    start: float
    span: float
    seconds: int
    badge: str = ""
    speed_up: bool = False


def run(args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def badge_file(folder: Path, label: str, n: int) -> Path:
    out = folder / f"caption-{n}.png"
    im = Image.new("RGBA", (1920, 1080))
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 24)
    x, y = 84, 1000
    d.rounded_rectangle((x, y, x + d.textlength(label, font=font) + 38, y + 48),
                        radius=8, fill=(12, 16, 23, 242), outline=(89, 100, 119, 255))
    d.text((x + 19, y + 8), label, font=font, fill=(244, 245, 247, 255))
    im.save(out)
    return out


def edit(n: int, shot: Shot, folder: Path) -> Path:
    out = folder / f"part-{n:02d}.mp4"
    factor = min(1, shot.seconds / shot.span) if shot.speed_up else 1
    filters = (
        f"setpts=(PTS-STARTPTS)*{factor:.8f},fps={FPS},"
        "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x0b0f15,setsar=1,"
        f"tpad=stop_mode=clone:stop_duration={shot.seconds},format=yuv420p"
    )
    args = ["-ss", str(round(shot.start, 3)), "-threads", "2", "-i", str(shot.source)]
    if shot.badge:
        badge = badge_file(folder, shot.badge, n)
        args += ["-i", str(badge), "-filter_complex", f"[0:v]trim=duration={shot.span},{filters}[body];[body][1:v]overlay[v]", "-map", "[v]"]
    else:
        args += ["-vf", f"trim=duration={shot.span},{filters}", "-map", "0:v:0"]
    args += ["-filter_threads", "2", "-filter_complex_threads", "2",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-threads", "3",
             "-frames:v", str(shot.seconds * FPS), "-pix_fmt", "yuv420p", str(out)]
    run(args)
    print(f"Cut {n+1:02}: {shot.title}", flush=True)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", type=Path, default=HERE / "live-capture.mp4")
    p.add_argument("--cues", type=Path, default=HERE / "cues.json")
    p.add_argument("--out", type=Path, default=HERE / "openvertical_goal_to_results.mp4")
    args = p.parse_args()
    c = json.loads(args.cues.read_text(encoding="utf-8-sig"))
    raw = args.capture.resolve()
    old = ROOT / "media" / "demo" / "tasks"

    def live(title, key, next_key, seconds, badge=""):
        start = c[key] + .28
        return Shot(title, raw, start, c[next_key] - start - .22, seconds, badge)

    shots = [
        Shot("Write the goal", raw, 0, c["launch"] + .28, 18),
        Shot("Run both variants", raw, c["launch"] + .32, c["result"] - c["launch"] - .15,
             18, "LIVE STUDY  ·  Solver wait sped up", True),
        live("Read the comparison", "result", "inspector", 10, "LIVE RESULT  ·  Cooling duct"),
        live("Inspect geometry and gates", "checks", "manufacturing", 7),
        live("Inspect multiphysics fields", "physics", "closeInspector", 9),
        live("Mounting tab: CAD", "cad", "fea", 7, "SAVED STUDY  ·  Mounting tab"),
        live("Mounting tab: structural", "fea", "airflow", 6),
        live("Mounting tab: airflow", "airflow", "magnetics", 6),
        live("Mounting tab: magnetics", "magnetics", "grille", 6),
        live("Grille pressure drop", "grille", "grilleCAD", 8, "SAVED STUDY  ·  Ventilation grille"),
        live("Full and half-depth geometry", "grilleCAD", "panda", 7),
        live("Panda in OpenVertical", "panda", "simulations", 9, "SAVED STUDY  ·  Robot dynamics"),
        Shot("Panda simulation close-up", ROOT / "runs/panda_study/replay.mp4", 0, 8, 8),
        Shot("Panda tracking metrics", raw, c["simulations"] - 1.60, 1.2, 7),
        live("Bread tear", "simulations", "damBreak", 5, "SAVED REPLAYS  ·  Material simulation"),
        live("Dam break", "damBreak", "waterPour", 4),
        live("Water pour", "waterPour", "filament", 4),
        Shot("Filament contact", raw, c["filament"] + .28, 4.1, 4),
    ]
    tests = sorted(old.glob("*.mp4"))[1:14]
    assert len(tests) == 13 and [v.name[:2] for v in tests] == [f"{i:02}" for i in range(1,14)]
    for path in tests:
        number, title = path.stem.split("-", 1)
        shots.append(Shot(f"Check {number}: {title.replace('-', ' ')}", path, .2, 7, 7,
                          f"SAVED VERIFICATION  ·  Check {number} of 13"))
    shots.append(Shot("Close", old / "14-closing.mp4", 0, 20, 24))
    assert sum(s.seconds for s in shots) == 258
    with tempfile.TemporaryDirectory(prefix="openvertical-goal-edit-") as tmp:
        temp = Path(tmp)
        with ThreadPoolExecutor(max_workers=3) as pool:
            parts = list(pool.map(lambda pair: edit(*pair, temp), enumerate(shots)))
        index = temp / "concat.txt"
        index.write_text("".join(f"file '{part.as_posix()}'\n" for part in parts), encoding="utf-8")
        run(["-f", "concat", "-safe", "0", "-i", str(index), "-c", "copy",
             "-movflags", "+faststart", str(args.out.resolve())])
    elapsed = 0
    rows = []
    for shot in shots:
        rows.append(f"{elapsed//60:02d}:{elapsed%60:02d}  {shot.title}")
        elapsed += shot.seconds
    args.out.with_suffix(".chapters.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
