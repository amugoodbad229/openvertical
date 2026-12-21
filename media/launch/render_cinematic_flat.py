"""Flat, front-facing 52-second cut of the real OpenVertical session.

Every shot is taken from the current real recording (the UI that says Run),
shown straight to the viewer: no tilt, roll, yaw, perspective warp, depth-of-
field blur or spotlight. Only a gentle straight push-in, mild grade, vignette
and light grain.
"""
from __future__ import annotations

import argparse
import math
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

import sys

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from render_cinematic_proof import W, H, FPS, OUT, cover, mark, encoder, foley, ff, grab  # noqa: E402

ROOT = HERE.parents[1]
SOURCE = ROOT / "media" / "launch" / "demo5" / "real" / "openvertical_full_suite_real_demo_1080p.mp4"
TITLE_S, MARK_S = 4, 4


@dataclass(frozen=True)
class FlatShot:
    name: str
    seconds: float
    start: float
    span: float
    crop: tuple[int, int, int, int]
    drift: tuple[float, float] = (0.0, 0.0)
    push: float = 0.03
    bright: float = 1.08


SHOTS = (
    FlatShot("Goal",         5.4,   4.2, 5.8, (560, 400, 1400, 790), (10, 4), 0.03, 1.10),
    FlatShot("Run",          2.4,  11.4, 2.4, (900, 560, 1440, 780), (6, 0), 0.04, 1.10),
    FlatShot("Workbench",    3.4,  17.5, 4.4, (0, 0, 1920, 1080),   (12, 0), 0.025, 1.08),
    FlatShot("Carrier",      3.2,  38.6, 3.8, (520, 260, 1420, 740), (8, 4), 0.03, 1.10),
    FlatShot("Stress",       3.6,  44.0, 4.2, (460, 240, 1720, 760), (-8, 2), 0.03, 1.10),
    FlatShot("Field",        2.8,  63.0, 3.4, (460, 240, 1720, 760), (8, -2), 0.03, 1.10),
    FlatShot("Circuit",      2.4,  73.2, 2.6, (430, 250, 1500, 760), (0, 4), 0.03, 1.10),
    FlatShot("Routed",       3.2,  87.0, 3.8, (430, 250, 1500, 780), (6, 2), 0.03, 1.10),
    FlatShot("Grille",       3.8, 113.0, 4.6, (420, 240, 1520, 800), (-8, 2), 0.03, 1.10),
    FlatShot("Simulation",   3.8, 149.0, 4.6, (480, 250, 1560, 800), (8, 0), 0.03, 1.10),
    FlatShot("Comparison",   3.4, 171.0, 4.0, (90, 40, 1830, 1060),  (10, 0), 0.025, 1.08),
    FlatShot("Verification", 3.4, 208.0, 4.0, (120, 60, 1800, 1040), (-8, 0), 0.025, 1.08),
    FlatShot("Granular",     2.8, 234.5, 3.2, (450, 250, 1470, 760), (6, 4), 0.03, 1.10),
)


def _vignette():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r2 = ((xx - W / 2) / (W * 0.64)) ** 2 + ((yy - H / 2) / (H * 0.64)) ** 2
    return (1.0 - 0.20 * np.clip(r2, 0, 1.3))[..., None].astype(np.float32)


VIG = _vignette()


def plate_flat(raw: Image.Image, s: FlatShot, t: float, i: int) -> Image.Image:
    u = min(1.0, max(0.0, t / s.seconds))
    w, h = raw.size
    base = max(W / w, H / h)
    zoom = base * (1.0 + s.push * u)
    nw, nh = max(W, int(round(w * zoom))), max(H, int(round(h * zoom)))
    im = raw.resize((nw, nh), Image.Resampling.LANCZOS)
    dx, dy = s.drift
    cx = nw / 2 + dx * (u - 0.5)
    cy = nh / 2 + dy * (u - 0.5)
    x0 = min(max(0, int(round(cx - W / 2))), nw - W)
    y0 = min(max(0, int(round(cy - H / 2))), nh - H)
    im = im.crop((x0, y0, x0 + W, y0 + H))
    im = ImageEnhance.Brightness(im).enhance(s.bright)
    im = ImageEnhance.Contrast(im).enhance(1.02)
    arr = np.asarray(im, dtype=np.float32).copy()
    arr *= VIG
    rng = np.random.default_rng(4100 + i)
    arr += rng.standard_normal((H, W, 1), dtype=np.float32) * 2.2
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def moving_job_flat(args) -> Path:
    s, idx, folder = args
    path = folder / f"{idx:02d}.mp4"
    count = round(s.seconds * FPS)
    x, y, x2, y2 = s.crop
    w, h = x2 - x, y2 - y
    factor = s.seconds / s.span
    dec = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(s.start), "-threads", "2", "-i", str(SOURCE),
         "-an", "-vcodec", "rawvideo", "-filter_threads", "2",
         "-vf", f"crop={w}:{h}:{x}:{y}:exact=1,setpts=(PTS-STARTPTS)*{factor:.9f},fps={FPS}",
         "-threads", "2", "-pix_fmt", "rgb24", "-frames:v", str(count), "-f", "rawvideo", "pipe:1"],
        stdout=subprocess.PIPE,
    )
    enc = encoder(path)
    assert dec.stdout and enc.stdin
    previous = None
    try:
        for i in range(count):
            pixels = dec.stdout.read(w * h * 3)
            if len(pixels) != w * h * 3:
                raise RuntimeError(f"Short read from {s.name} at frame {i}")
            raw = Image.frombytes("RGB", (w, h), pixels)
            current = plate_flat(raw, s, i / FPS, idx * 1000 + i)
            frame = Image.blend(current, previous, 0.10) if previous is not None else current
            enc.stdin.write(frame.tobytes())
            previous = current
    finally:
        dec.stdout.close()
        enc.stdin.close()
        input_rc, output_rc = dec.wait(), enc.wait()
    if input_rc or output_rc:
        raise RuntimeError(f"Encode failed for {s.name}: {input_rc}, {output_rc}")
    print(f"Cut {idx + 1}: {s.name}", flush=True)
    return path


def review(source: Path):
    imgs = [("Opening chatbox", grab(source, 12.2))]
    for idx, s in enumerate(SHOTS):
        im = grab(source, s.start + s.span * 0.55, s.crop)
        imgs.append((s.name, plate_flat(im, s, s.seconds * 0.55, idx)))
    imgs.extend((("End copy", cover(2)), ("Logo", mark())))
    cols, tw, th = 3, 640, 360
    sheet = Image.new("RGB", (cols * tw, math.ceil(len(imgs) / cols) * (th + 24)), (14, 16, 20))
    d = ImageDraw.Draw(sheet)
    fnt = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 17)
    for j, (name, im) in enumerate(imgs):
        x, y = j % cols * tw, j // cols * (th + 24)
        sheet.paste(im.resize((tw, th), Image.Resampling.LANCZOS), (x, y))
        d.text((x + 9, y + th + 3), name, fill="white", font=fnt)
    sheet.save(OUT / "review-flat.jpg", quality=90)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stills", action="store_true")
    p.add_argument("--workers", type=int, default=5)
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    assert SOURCE.exists(), SOURCE
    review(SOURCE)
    if args.stills:
        return
    total = sum(s.seconds for s in SHOTS) + TITLE_S + MARK_S
    print(f"total {total:.1f}s", flush=True)
    with tempfile.TemporaryDirectory(prefix="openvertical-flat-") as tmp:
        folder = Path(tmp)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            shots = list(pool.map(moving_job_flat, [(s, i, folder) for i, s in enumerate(SHOTS)]))
        end = folder / "end.mp4"
        enc = encoder(end)
        assert enc.stdin
        white_mark = mark().tobytes()
        for i in range(TITLE_S * FPS):
            enc.stdin.write(cover(i / FPS).tobytes())
        for _ in range(MARK_S * FPS):
            enc.stdin.write(white_mark)
        enc.stdin.close()
        if enc.wait():
            raise RuntimeError("End card encode failed")
        audio = folder / "foley.wav"
        foley(audio)
        concat = folder / "shots.txt"
        concat.write_text("".join(f"file '{clip.as_posix()}'\n" for clip in shots + [end]), encoding="utf-8")
        ff(["-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-i", str(audio), "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", "-map", "0:v", "-map", "1:a", str(OUT / "openvertical_cinematic_flat.mp4")])
    print("done", OUT / "openvertical_cinematic_flat.mp4", flush=True)


if __name__ == "__main__":
    main()
