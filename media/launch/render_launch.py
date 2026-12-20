"""Render the OpenVertical cinematic launch film from real project footage."""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "media" / "launch" / "source"
OUT = ROOT / "media" / "launch"
STILLS = OUT / "stills"

W, H, FPS = 1920, 1080, 30
BG = (0, 0, 0)
FONT_COPY = "C:/Windows/Fonts/segoeui.ttf"
MASK_SCALE = 4
MASK_X = np.linspace(0, W - 1, W // MASK_SCALE, dtype=np.float32)[None, :]
MASK_Y = np.linspace(0, H - 1, H // MASK_SCALE, dtype=np.float32)[:, None]


def soft_mask(values: np.ndarray) -> Image.Image:
    return Image.fromarray((values * 255).astype(np.uint8)).resize(
        (W, H), Image.Resampling.BILINEAR
    )


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease_out_cubic(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1.0 - (1.0 - t) ** 3


def smoothstep(a: float, b: float, x: np.ndarray | float) -> np.ndarray | float:
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def perspective_coeffs(dst: list[tuple[float, float]], src: list[tuple[float, float]]) -> list[float]:
    matrix = []
    rhs = []
    for (x, y), (u, v) in zip(dst, src):
        matrix.append([x, y, 1, 0, 0, 0, -x * u, -y * u])
        rhs.append(u)
        matrix.append([0, 0, 0, x, y, 1, -x * v, -y * v])
        rhs.append(v)
    return np.linalg.solve(np.array(matrix, dtype=np.float64), np.array(rhs, dtype=np.float64)).tolist()


def transform_plate(
    plate: Image.Image,
    *,
    mag: float,
    pitch: float,
    roll: float,
    yaw: float,
    tx: float,
    ty: float,
    focal: float,
) -> Image.Image:
    pw, ph = plate.size
    r, p, y = [math.radians(v) for v in (roll, pitch, yaw)]
    corners = [(-pw / 2, -ph / 2), (pw / 2, -ph / 2), (pw / 2, ph / 2), (-pw / 2, ph / 2)]
    projected = []
    distance = focal / mag
    for x, yy in corners:
        x1 = x * math.cos(r) - yy * math.sin(r)
        y1 = x * math.sin(r) + yy * math.cos(r)
        y2 = y1 * math.cos(p)
        z2 = y1 * math.sin(p)
        x3 = x1 * math.cos(y) + z2 * math.sin(y)
        z3 = -x1 * math.sin(y) + z2 * math.cos(y)
        sx = W / 2 + focal * (x3 + tx) / (distance + z3)
        sy = H / 2 + focal * (y2 + ty) / (distance + z3)
        projected.append((sx, sy))
    src = [(0, 0), (pw, 0), (pw, ph), (0, ph)]
    coeffs = perspective_coeffs(projected, src)
    return plate.convert("RGBA").transform(
        (W, H), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0)
    )


def composite_dof(layer: Image.Image, *, band_y: float, slope: float, band_width: float, blur: float) -> Image.Image:
    black = Image.new("RGB", (W, H), BG)
    sharp = black.copy()
    sharp.paste(layer, mask=layer.getchannel("A"))
    bokeh = layer.filter(ImageFilter.GaussianBlur(blur))
    blurred = black.copy()
    blurred.paste(bokeh, mask=bokeh.getchannel("A"))
    blurred = ImageEnhance.Brightness(blurred).enhance(0.72)
    distance = np.abs((MASK_Y - band_y) - slope * (MASK_X - W / 2))
    sharp_weight = 1.0 / (1.0 + (distance / max(1.0, band_width)) ** 4)
    return Image.composite(sharp, blurred, soft_mask(sharp_weight))


def apply_pool(
    image: Image.Image,
    *,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    flag: str | None = None,
) -> np.ndarray:
    xx, yy = MASK_X, MASK_Y
    dx = (xx - cx) / rx
    dy = (yy - cy) / ry
    q = np.sqrt(dx * dx + dy * dy)
    pool = 1.0 - smoothstep(0.42, 1.12, q)
    pool = np.clip(pool, 0.0, 1.0)
    hotspot = 0.84 + 0.16 * np.exp(-(((xx - cx - 0.14 * rx) / (0.45 * rx)) ** 2 + ((yy - cy + 0.1 * ry) / (0.45 * ry)) ** 2))
    if flag == "left":
        flag_mask = smoothstep(cx - rx * 1.05, cx - rx * 0.45, xx)
        pool *= 0.38 + 0.62 * flag_mask
    elif flag == "right":
        flag_mask = 1.0 - smoothstep(cx + rx * 0.45, cx + rx * 1.05, xx)
        pool *= 0.38 + 0.62 * flag_mask
    vignette = np.clip(1.0 - 0.32 * (((xx - W / 2) / (W * 0.72)) ** 2 + ((yy - H / 2) / (H * 0.72)) ** 2), 0.62, 1.0)
    return np.asarray(
        Image.composite(image, Image.new("RGB", (W, H), BG), soft_mask(pool * hotspot * vignette)),
        dtype=np.float32,
    )


@lru_cache(maxsize=64)
def load_crop(name: str, box: tuple[int, int, int, int] | None = None) -> Image.Image:
    image = Image.open(SOURCE / name).convert("RGB")
    return image.crop(box) if box else image


def load_sim_frame(folder: str, index: int) -> Image.Image:
    return Image.open(SOURCE / folder / f"frame_{index:03d}.jpg").convert("RGB")


SHOTS = [
    dict(id="verify", start=0.0, end=2.5, kind="image", name="verification_overview.png", crop=(0, 165, 1120, 315),
         mag0=1.68, mag1=1.8, pitch=35, roll=-12, yaw=8, tx0=-8, tx1=8, ty0=0, ty1=8, focal=1300,
         band=96, blur=14, spill=(0.58, 0.46), flag="left"),
    dict(id="cad", start=2.5, end=7.0, kind="image", name="task_01_cad.png", crop=(220, 215, 1150, 305),
         mag0=1.85, mag1=1.98, pitch=38, roll=14, yaw=-6, tx0=14, tx1=-14, ty0=-10, ty1=12, focal=1300,
         band=78, blur=14, spill=(0.58, 0.44), flag="right"),
    dict(id="runout", start=7.0, end=11.0, kind="image", name="task_02_runout.png", crop=(220, 220, 1150, 310),
         mag0=1.95, mag1=2.08, pitch=40, roll=-15, yaw=7, tx0=-18, tx1=18, ty0=6, ty1=-6, focal=1300,
         band=74, blur=14, spill=(0.58, 0.44), flag=None),
    dict(id="kelvin", start=11.0, end=15.0, kind="image", name="task_09_kelvin.png", crop=(100, 220, 1020, 310),
         mag0=2.25, mag1=2.38, pitch=36, roll=15, yaw=-8, tx0=12, tx1=-12, ty0=6, ty1=-6, focal=1300,
         band=72, blur=14, spill=(0.58, 0.44), flag="left"),
    dict(id="aero", start=15.0, end=20.0, kind="image", name="task_05_aero.png", crop=(220, 220, 1150, 310),
         mag0=1.85, mag1=1.98, pitch=34, roll=-12, yaw=6, tx0=-14, tx1=14, ty0=-8, ty1=14, focal=1350,
         band=82, blur=14, spill=(0.58, 0.45), flag=None),
    dict(id="thermal", start=20.0, end=24.5, kind="image", name="task_04_thermal.png", crop=(220, 220, 1150, 310),
         mag0=1.9, mag1=2.03, pitch=37, roll=13, yaw=-7, tx0=14, tx1=-14, ty0=8, ty1=-8, focal=1300,
         band=78, blur=14, spill=(0.58, 0.45), flag="right"),
    dict(id="bread", start=24.5, end=32.5, kind="sim", folder="bread", frames=86,
         mag0=1.42, mag1=1.54, pitch=33, roll=-11, yaw=8, tx0=-25, tx1=45, ty0=8, ty1=-8, focal=1500,
         band=135, blur=13, spill=(0.62, 0.52), flag="left"),
    dict(id="pour", start=32.5, end=36.5, kind="sim", folder="pour", frames=61,
         mag0=1.55, mag1=1.65, pitch=38, roll=14, yaw=-8, tx0=18, tx1=-18, ty0=-16, ty1=24, focal=1500,
         band=120, blur=13, spill=(0.60, 0.52), flag="right"),
    dict(id="fluid", start=36.5, end=40.5, kind="sim", folder="fluid", frames=61,
         mag0=1.48, mag1=1.6, pitch=34, roll=-13, yaw=7, tx0=-22, tx1=22, ty0=6, ty1=-6, focal=1500,
         band=125, blur=13, spill=(0.62, 0.52), flag=None),
    dict(id="wide", start=40.5, end=45.0, kind="image", name="string_lab_ui.png", crop=None,
         mag0=0.94, mag1=0.98, pitch=10, roll=0, yaw=2, tx0=0, tx1=0, ty0=12, ty1=0, focal=2000,
         band=520, blur=4, spill=(0.84, 0.70), flag=None),
]

COPY_START, COPY_END = 45.0, 49.0
LOGO_START, LOGO_END = 49.0, 53.0
TOTAL = LOGO_END


def render_plate_shot(shot: dict, t: float) -> np.ndarray:
    duration = shot["end"] - shot["start"]
    u = min(1.0, max(0.0, (t - shot["start"]) / duration))
    if shot["kind"] == "image":
        plate = load_crop(shot["name"], shot.get("crop"))
        plate = ImageEnhance.Brightness(plate).enhance(1.42)
        plate = ImageEnhance.Contrast(plate).enhance(1.08)
    else:
        index = int(round(u * (shot["frames"] - 1)))
        plate = load_sim_frame(shot["folder"], index)
        if index > 0:
            plate = Image.blend(load_sim_frame(shot["folder"], index - 1), plate, 0.78)
        plate = ImageEnhance.Brightness(plate).enhance(1.35)
        plate = ImageEnhance.Contrast(plate).enhance(1.05)
    mag = lerp(shot["mag0"], shot["mag1"], u)
    tx = lerp(shot["tx0"], shot["tx1"], u)
    ty = lerp(shot["ty0"], shot["ty1"], u)
    layer = transform_plate(plate, mag=mag, pitch=shot["pitch"], roll=shot["roll"], yaw=shot["yaw"], tx=tx, ty=ty, focal=shot["focal"])
    slope = math.tan(math.radians(shot["roll"]))
    image = composite_dof(layer, band_y=H / 2 + ty, slope=slope, band_width=shot["band"], blur=shot["blur"])
    image = apply_pool(
        image,
        cx=W / 2 + tx,
        cy=H / 2 + ty,
        rx=W * shot["spill"][0],
        ry=H * shot["spill"][1],
        flag=shot.get("flag"),
    )
    return image


def render_copy_frame(t: float) -> np.ndarray:
    u = min(1.0, max(0.0, (t - COPY_START) / 0.9))
    appear = ease_out_cubic(u)
    text = "OpenVertical — Engineering, verified."
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = ImageFont.truetype(FONT_COPY, 86)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((W - tw) / 2, (H - th) / 2 - bbox[1]), text, font=font, fill=(246, 246, 252, 255))
    blur = 16.0 * (1.0 - appear)
    if blur > 0.2:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    arr = np.asarray(layer, dtype=np.float32).copy()
    arr[:, :, 3] *= appear
    rgb = arr[:, :, :3] * (arr[:, :, 3:4] / 255.0)
    return np.clip(rgb, 0, 255)


def render_logo_frame(_t: float) -> np.ndarray:
    return np.asarray(load_crop("logo_still.png"), dtype=np.float32)


def render_frame(t: float) -> np.ndarray:
    if t < COPY_START:
        for shot in SHOTS:
            if shot["start"] <= t < shot["end"]:
                return render_plate_shot(shot, t)
        return render_plate_shot(SHOTS[-1], min(t, SHOTS[-1]["end"] - 1e-6))
    if t < LOGO_START:
        return render_copy_frame(t)
    return render_logo_frame(t)


def add_grain(frame: np.ndarray, frame_index: int) -> np.ndarray:
    rng = np.random.default_rng(9000 + frame_index)
    luma = (frame[:, :, 0] + frame[:, :, 1] + frame[:, :, 2])[:, :, None] / 765.0
    noise = rng.standard_normal((H, W, 1), dtype=np.float32) * (0.24 + 1.76 * luma)
    return np.clip(frame + noise, 0, 255)


def write_audio(path: Path) -> None:
    sample_rate = 48000
    total_samples = int(TOTAL * sample_rate)
    audio = np.zeros((total_samples, 2), dtype=np.float32)
    rng = np.random.default_rng(42)

    def add_click(at: float, gain: float = 0.045) -> None:
        start = int(at * sample_rate)
        n = int(0.045 * sample_rate)
        if start + n > total_samples:
            return
        t = np.arange(n) / sample_rate
        tone = (np.sin(2 * np.pi * 920 * t) * 0.55 + np.sin(2 * np.pi * 1540 * t) * 0.25) * np.exp(-t * 95)
        audio[start : start + n, 0] += tone * gain
        audio[start : start + n, 1] += tone * gain * 0.85

    def add_whoosh(at: float, length: float = 0.9, gain: float = 0.028) -> None:
        start = int(at * sample_rate)
        n = int(length * sample_rate)
        if start + n > total_samples:
            return
        t = np.arange(n) / sample_rate
        envelope = np.sin(np.pi * t / length) ** 2
        noise = rng.normal(0, 1, n).astype(np.float32)
        kernel = np.ones(24) / 24.0
        smooth = np.convolve(noise, kernel, mode="same")
        audio[start : start + n, 0] += smooth * envelope * gain
        audio[start : start + n, 1] += smooth[::-1] * envelope * gain * 0.9

    for shot in SHOTS:
        add_click(shot["start"], 0.035 if shot["id"] in {"verify", "wide"} else 0.028)
        if shot["kind"] == "sim":
            add_whoosh(shot["start"], 0.85, 0.022)
    audio[int(COPY_START * sample_rate) :, :] *= 0.15
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 0.75:
        audio *= 0.75 / peak
    pcm = (audio * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def render_stills() -> None:
    STILLS.mkdir(parents=True, exist_ok=True)
    points = [(shot["id"], (shot["start"] + shot["end"]) / 2) for shot in SHOTS]
    points += [("copy", (COPY_START + COPY_END) / 2), ("logo", (LOGO_START + LOGO_END) / 2)]
    thumbs = []
    for index, (name, t) in enumerate(points):
        frame = add_grain(render_frame(t), index).astype(np.uint8)
        path = STILLS / f"{index + 1:02d}_{name}.jpg"
        Image.fromarray(frame).save(path, quality=90)
        thumbs.append((name, path))
    cols = 3
    cw, ch = 640, 380
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, rows * ch), (8, 8, 10))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(FONT_COPY, 20)
    for i, (name, path) in enumerate(thumbs):
        r, c = divmod(i, cols)
        image = Image.open(path).convert("RGB")
        image.thumbnail((620, 320), Image.Resampling.LANCZOS)
        x, y = c * cw + 10, r * ch + 10
        draw.text((x, y), name, fill=(240, 240, 246), font=font)
        sheet.paste(image, (x, y + 32))
    sheet.save(OUT / "openvertical_launch_contact_sheet.jpg", quality=90)
    print(f"stills: {len(thumbs)} -> {OUT / 'openvertical_launch_contact_sheet.jpg'}")


def render_video(output_dir: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required")
    output_dir.mkdir(parents=True, exist_ok=True)
    silent = output_dir / "openvertical_launch_silent.mp4"
    audio = output_dir / "openvertical_launch_audio.wav"
    final = output_dir / "openvertical_launch.mp4"
    write_audio(audio)
    encode = subprocess.Popen(
        [
            ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
            "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent),
        ],
        stdin=subprocess.PIPE,
    )
    assert encode.stdin is not None
    frame_index = 0
    for shot in SHOTS:
        count = int(round((shot["end"] - shot["start"]) * FPS))
        prev2 = prev1 = None
        for i in range(count):
            t = shot["start"] + i / FPS
            cur = render_frame(t)
            if prev1 is not None:
                if prev2 is not None:
                    blended = prev2 * 0.18 + prev1 * 0.64 + cur * 0.18
                else:
                    blended = prev1 * 0.8 + cur * 0.2
                frame = add_grain(blended, frame_index).astype(np.uint8)
                encode.stdin.write(frame.tobytes())
                frame_index += 1
            prev2, prev1 = prev1, cur
        if prev1 is not None:
            blended = prev2 * 0.2 + prev1 * 0.8 if prev2 is not None else prev1
            frame = add_grain(blended, frame_index).astype(np.uint8)
            encode.stdin.write(frame.tobytes())
            frame_index += 1
        print(f"Shot {shot['id']}: {frame_index} frames encoded", flush=True)
    for t in np.arange(COPY_START, LOGO_START, 1 / FPS):
        frame = add_grain(render_frame(float(t)), frame_index).astype(np.uint8)
        encode.stdin.write(frame.tobytes())
        frame_index += 1
    for t in np.arange(LOGO_START, LOGO_END, 1 / FPS):
        frame = add_grain(render_frame(float(t)), frame_index).astype(np.uint8)
        encode.stdin.write(frame.tobytes())
        frame_index += 1
    encode.stdin.close()
    code = encode.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg video encode failed with {code}")
    subprocess.run(
        [
            ffmpeg, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(audio),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            "-metadata", "title=OpenVertical — Engineering, verified.", str(final),
        ],
        check=True,
    )
    silent.unlink(missing_ok=True)
    audio.unlink(missing_ok=True)
    print(f"video: {frame_index} frames ({frame_index / FPS:.2f}s) -> {final} ({final.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stills", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=OUT)
    args = parser.parse_args()
    if args.stills:
        render_stills()
    else:
        render_video(args.output_dir)


if __name__ == "__main__":
    main()
