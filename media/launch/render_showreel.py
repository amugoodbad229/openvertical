"""OpenVertical launch showreel - flat motion graphics drawn entirely in code.

Every visual is rebuilt as vector/particle motion from the repository's own
artifacts: the dual-channel RC filter board, the mounting-tab FEA study, the
dry-sand MPM particle frames and the Newton XPBD contact trace. Nothing here is
a screenshot. Picture and score read the same TIMING table so every hit lands
on its cut.

Usage (from the repository root):
    uv run --project backend python media/launch/render_showreel.py --stills
    uv run --project backend python media/launch/render_showreel.py --audio
    uv run --project backend python media/launch/render_showreel.py --video
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import time
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "media" / "launch" / "showreel"
RUNS = ROOT / "runs"
FONT_DIR = Path("C:/Windows/Fonts")
if not FONT_DIR.exists():
    FONT_DIR = Path("C:/Windows/Fonts")

W, H, FPS = 1920, 1080, 60
PREROLL = 0.3

# ---------------------------------------------------------------- timing ---
# One source of truth. Scenes are in film time (seconds, including pre-roll).
SCENES = [
    ("terminal", 0.3, 9.3),
    ("pcb", 9.3, 15.3),
    ("fea", 15.3, 21.3),
    ("granular", 21.3, 27.3),
    ("contact", 27.3, 32.3),
    ("payoff", 32.3, 36.3),
]
TOTAL = 36.3

TIMING = dict(
    terminal=dict(
        ok=3.50,
        check13=7.00,
        lines=[
            dict(kind="typed", text="uv run --project backend python -m unittest", t0=0.50, cps=23.2, prompt=True),
            dict(kind="burst", text="  backend.tests.test_engineering_bench", t0=2.45, dur=0.14),
            dict(kind="burst", text="  backend.tests.test_mounting_tab_artifacts", t0=2.63, dur=0.14),
            dict(kind="burst", text="  backend.tests.test_grille_study", t0=2.81, dur=0.14),
            dict(kind="burst", text="  backend.tests.test_kelvin_power_paths", t0=2.99, dur=0.14),
            dict(kind="out", text="Ran 10 tests", t0=3.25, style="dim"),
            dict(kind="out", text="OK", t0=3.50, style="ok"),
            dict(kind="typed", text="uv run --project backend python -m", t0=4.00, cps=30.4, prompt=True),
            dict(kind="typed", text="  backend.tests.test_engineering_analyses", t0=5.20, cps=38.0),
            dict(kind="burst", text="  --reuse-runs --only 13", t0=6.30, dur=0.14),
            dict(kind="out", text="Check 13 · PASS · 10/10", t0=7.00, style="pass"),
        ],
    ),
    pcb=dict(route_start=1.25, route_end=2.90, drc_start=3.00, drc_end=3.55,
             bridge_in=3.60, short_hit=4.05, bridge_out=4.50, recovered=4.85),
    fea=dict(mesh_start=0.10, mesh_end=1.25, sweep_start=1.30, sweep_end=2.10,
             load=2.50, tip_metric=2.85, graph=3.30, verdict=4.80),
    granular=dict(collapse_end=5.55, verdict=5.15),
    contact=dict(drop=0.30, slow_end=3.34, fast_end=4.10, impact=2.50, verdict=3.60),
    payoff=dict(tile0=0.10, tile_step=0.085, tiles=13, counter_end=1.25,
                phase_out=1.95, logo_in=2.05, tagline=2.60),
)

# ------------------------------------------------------------------ util ---
INK = (242, 244, 247)
DIM = (148, 154, 164)
FAINT = (76, 83, 94)
LINE = (36, 41, 49)
BG = (8, 9, 11)
GREEN = (64, 224, 148)
RED = (255, 92, 92)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    t = clamp(t)
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def ease_out(t):
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in(t):
    t = clamp(t)
    return t ** 3


def ease_in_out(t):
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def ease_out_back(t, s=1.9):
    t = clamp(t)
    return 1.0 + (s + 1.0) * (t - 1.0) ** 3 + s * (t - 1.0) ** 2


def ramp(t, t0, dur):
    return clamp((t - t0) / dur) if dur > 0 else (1.0 if t >= t0 else 0.0)


@lru_cache(None)
def font(name, size):
    return ImageFont.truetype(str(FONT_DIR / name), size)


def mono(size, bold=False):
    return font("consolab.ttf" if bold else "consola.ttf", size)


def sans(size, bold=False, semi=False):
    if bold:
        return font("segoeuib.ttf", size)
    if semi:
        return font("seguisb.ttf", size)
    return font("segoeui.ttf", size)


def scale_alpha(layer: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 0.999:
        return layer
    a = np.asarray(layer, dtype=np.float32).copy()
    a[..., 3] *= max(0.0, alpha)
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def paste_layer(base: Image.Image, layer: Image.Image, alpha=1.0, dx=0, dy=0):
    layer = scale_alpha(layer, alpha)
    base.paste(layer, (int(round(dx)), int(round(dy))), layer)


def draw_check(d, cx, cy, size, color, width=5, progress=1.0):
    pts = [(-0.46, 0.04), (-0.12, 0.36), (0.50, -0.34)]
    p0 = (cx + pts[0][0] * size, cy + pts[0][1] * size)
    p1 = (cx + pts[1][0] * size, cy + pts[1][1] * size)
    p2 = (cx + pts[2][0] * size, cy + pts[2][1] * size)
    l1 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    l2 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    total = (l1 + l2) * clamp(progress)
    if total <= 0.5:
        return
    if total <= l1:
        f = total / l1
        end = (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f)
        d.line([p0, end], fill=color, width=width, joint="curve")
    else:
        f = (total - l1) / l2
        end = (p1[0] + (p2[0] - p1[0]) * f, p1[1] + (p2[1] - p1[1]) * f)
        d.line([p0, p1, end], fill=color, width=width, joint="curve")


def draw_tracked(d, cx, y, text, fnt, fill, tracking=4.0):
    widths = [d.textlength(ch, font=fnt) for ch in text]
    total = sum(widths) + tracking * (len(text) - 1)
    x = cx - total / 2.0
    for ch, w in zip(text, widths):
        d.text((x, y), ch, font=fnt, fill=fill, anchor="lm")
        x += w + tracking
    return total


def dot_grid(bg=(8, 9, 11), dot=(22, 25, 31), step=48):
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for y in range(24, H, step):
        for x in range(24, W, step):
            d.ellipse((x - 1, y - 1, x + 1, y + 1), fill=dot)
    return img


@lru_cache(None)
def vignette():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r2 = ((xx - W / 2) / (W * 0.62)) ** 2 + ((yy - H / 2) / (H * 0.62)) ** 2
    return (1.0 - 0.24 * np.clip(r2, 0, 1.3))[..., None].astype(np.float32)


def apply_bloom(img: Image.Image, threshold=160, radius=8, strength=0.5, scale=4) -> Image.Image:
    # bloom is low-frequency: threshold and blur at quarter resolution, then add in C
    small = img.resize((W // scale, H // scale), Image.Resampling.BOX)
    s = np.asarray(small, dtype=np.float32)
    mx = s.max(axis=2, keepdims=True)
    k = np.clip((mx - threshold) / max(1.0, 255.0 - threshold), 0.0, 1.0) * strength
    bright = np.clip(s * k, 0, 255).astype(np.uint8)
    glow = Image.fromarray(bright).filter(ImageFilter.GaussianBlur(radius)).resize((W, H), Image.Resampling.BILINEAR)
    return ImageChops.add(img, glow)


def zoom_about(img: Image.Image, zoom=1.0, cx=W / 2, cy=H / 2) -> Image.Image:
    if zoom <= 1.0005:
        return img
    vw, vh = W / zoom, H / zoom
    x0 = min(max(cx - vw / 2, 0.0), W - vw)
    y0 = min(max(cy - vh / 2, 0.0), H - vh)
    box = (int(round(x0)), int(round(y0)), int(round(x0 + vw)), int(round(y0 + vh)))
    return img.crop(box).resize((W, H), Image.Resampling.BILINEAR)


def with_overlays(img: Image.Image, t: float, tag: str) -> Image.Image:
    d = ImageDraw.Draw(img, "RGBA")
    d.text((64, 44), "OpenVertical", font=sans(25, semi=True), fill=(242, 244, 247, 215), anchor="lm")
    tw = d.textlength("OpenVertical", font=sans(25, semi=True))
    d.text((64 + tw + 18, 45), "/", font=mono(20), fill=(110, 117, 128, 200), anchor="lm")
    d.text((64 + tw + 42, 46), tag, font=mono(20), fill=(130, 137, 148, 220), anchor="lm")
    d.rectangle((64, 1064, 1856, 1065), fill=(255, 255, 255, 26))
    d.rectangle((64, 1064, int(64 + 1792 * clamp(t / TOTAL)), 1065), fill=(230, 233, 238, 150))
    return img


def with_progress(img: Image.Image, t: float) -> Image.Image:
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle((64, 1064, 1856, 1065), fill=(255, 255, 255, 22))
    d.rectangle((64, 1064, int(64 + 1792 * clamp(t / TOTAL)), 1065), fill=(230, 233, 238, 130))
    return img


# ============================================================== TERMINAL ===
TERM_START = 0.3
WIN = (150, 108, 1770, 934)
TX0, TY0, TLH = 290, 206, 58
TERM_FONT = 40
PROMPT_W = 56

HERO_LINES = [
    ("cmd", "> uv run --project backend python -m backend.tests.test_engineering_analyses --reuse-runs --only 13"),
    ("pass", "Check 13 · PASS · 10/10"),
    ("cmd", "> node scripts/smoke_workbench.mjs http://127.0.0.1:5173"),
    ("pass", "workbench smoke · PASS"),
]


@lru_cache(None)
def term_bg():
    return dot_grid()


def draw_window_frame(d):
    d.rounded_rectangle(WIN, radius=20, fill=(13, 15, 18), outline=(58, 64, 75), width=2)
    for i in range(3):
        d.ellipse((188 + i * 30, 128, 206 + i * 30, 146), fill=(66, 73, 85))
    d.text((960, 138), "openvertical  —  engineering bench", font=mono(21), fill=(148, 155, 166), anchor="mm")
    d.line([(152, 166), (1768, 166)], fill=(46, 52, 62), width=2)


def _cmd_tokens(d, x, y, text, fnt, fill_default=INK, fill_flag=(134, 141, 152)):
    for tok in re.split(r"(\s+)", text):
        if not tok:
            continue
        col = fill_flag if tok.startswith("--") else fill_default
        d.text((x, y), tok, font=fnt, fill=col, anchor="lm")
        x += d.textlength(tok, font=fnt)
    return x


def draw_hero(d, alpha, dy):
    """Key-art opening frame: wordmark + completed commands and outputs."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(layer)
    dd.text((TX0, 238 + dy), "OpenVertical", font=sans(84, bold=True), fill=(236, 238, 242, 255), anchor="lm")
    dd.text((TX0 + 4, 328 + dy), "Design. Simulate. Verify.", font=mono(33), fill=(186, 192, 202, 255), anchor="lm")
    dd.line([(TX0, 372 + dy), (1722, 372 + dy)], fill=(56, 62, 73, 255), width=2)
    y = 426 + dy
    for kind, text in HERO_LINES:
        if kind == "cmd":
            fnt = mono(26)
            x = TX0
            if text.startswith("> "):
                dd.text((x, y), ">", font=mono(26, True), fill=GREEN + (255,), anchor="lm")
                x += 30
                _cmd_tokens(dd, x, y, text[2:], fnt)
            else:
                _cmd_tokens(dd, x, y, text, fnt)
            y += 60
        else:
            fnt = mono(32, True)
            dd.text((TX0 + 30, y), text, font=fnt, fill=GREEN + (255,), anchor="lm")
            tw = dd.textlength(text, font=fnt)
            draw_check(dd, TX0 + 30 + tw + 34, y, 30, GREEN + (255,), width=6)
            y += 68
    dd.line([(TX0, 746 + dy), (1722, 746 + dy)], fill=(56, 62, 73, 255), width=2)
    sx = TX0
    for txt in ("13 / 13 engineering checks", "498 / 498 assertions"):
        draw_check(dd, sx + 16, 812 + dy, 26, GREEN + (255,), width=6)
        dd.text((sx + 48, 814 + dy), txt, font=mono(27), fill=(214, 219, 226, 255), anchor="lm")
        sx += 48 + dd.textlength(txt, font=mono(27)) + 74
    a = np.asarray(layer, dtype=np.float32).copy()
    a[:168, :, 3] = 0
    a[932:, :, 3] = 0
    a[:, :152, 3] = 0
    a[:, 1768:, 3] = 0
    a[..., 3] *= max(0.0, alpha)
    layer = Image.fromarray(a.astype(np.uint8), "RGBA")
    d._image.paste(layer, (0, 0), layer)


def _visible_chars(ln, local):
    if ln["kind"] == "typed":
        return min(len(ln["text"]), int(max(0.0, local - ln["t0"]) * ln["cps"]))
    frac = ease_out(clamp((local - ln["t0"]) / ln["dur"]))
    return int(round(len(ln["text"]) * frac))


def draw_session(d, local):
    spec = TIMING["terminal"]["lines"]
    fnt = mono(TERM_FONT)
    fnt_b = mono(TERM_FONT, True)
    last_cmd = None
    next_pending = None
    y = TY0
    n_shown = 0
    for i, ln in enumerate(spec):
        if local < ln["t0"]:
            if next_pending is None and ln["kind"] in ("typed", "burst"):
                next_pending = i
            continue
        n_shown += 1
        kind = ln["kind"]
        if kind in ("typed", "burst"):
            last_cmd = i
            vis = ln["text"][:_visible_chars(ln, local)]
            x = TX0
            if ln.get("prompt"):
                d.text((x, y), ">", font=fnt_b, fill=GREEN, anchor="lm")
                x += PROMPT_W
            _cmd_tokens(d, x, y, vis, fnt)
        elif ln.get("style") == "dim":
            d.text((TX0, y), ln["text"], font=mono(34), fill=(146, 153, 164), anchor="lm")
        elif ln.get("style") == "ok":
            pop = math.exp(-max(0.0, local - ln["t0"]) * 12.0)
            size = int(round(48 + 8 * pop))
            d.text((TX0, y), ln["text"], font=mono(size, True), fill=GREEN, anchor="lm")
            tw = d.textlength(ln["text"], font=mono(size, True))
            prog = ease_out(clamp((local - ln["t0"] - 0.08) / 0.16))
            draw_check(d, TX0 + tw + 50, y, 40, GREEN, width=8, progress=prog)
        else:  # pass
            d.text((TX0, y), ln["text"], font=mono(40, True), fill=GREEN, anchor="lm")
            tw = d.textlength(ln["text"], font=mono(40, True))
            prog = ease_out(clamp((local - ln["t0"] - 0.08) / 0.16))
            draw_check(d, TX0 + tw + 48, y, 38, GREEN, width=8, progress=prog)
        y += TLH

    # cursor
    blink = ((local * 2.2) % 1.0) < 0.58
    cw, ch = 21, 42
    still_typing = False
    ln = None
    if last_cmd is not None:
        ln = spec[last_cmd]
        still_typing = _visible_chars(ln, local) < len(ln["text"])
    if ln is not None and still_typing:
        x = TX0 + (PROMPT_W if ln.get("prompt") else 0) + d.textlength(ln["text"][:_visible_chars(ln, local)], font=fnt)
        cy = TY0 + last_cmd * TLH
        d.rectangle((x + 3, cy - ch / 2, x + 3 + cw, cy + ch / 2), fill=GREEN)
    elif next_pending is not None:
        if blink:
            ln2 = spec[next_pending]
            x = TX0 + (PROMPT_W if ln2.get("prompt") else 0)
            cy = TY0 + next_pending * TLH
            d.rectangle((x + 3, cy - ch / 2, x + 3 + cw, cy + ch / 2), fill=GREEN)
    else:
        # fresh prompt under the outputs
        cy = TY0 + n_shown * TLH
        d.text((TX0, cy), ">", font=fnt_b, fill=GREEN, anchor="lm")
        if blink:
            d.rectangle((TX0 + PROMPT_W + 3, cy - ch / 2, TX0 + PROMPT_W + 3 + cw, cy + ch / 2), fill=GREEN)


def scene_terminal(t: float) -> Image.Image:
    local = t - TERM_START
    img = term_bg().copy()
    d = ImageDraw.Draw(img)
    draw_window_frame(d)
    if local < 0.20:
        p = ease_in_out(clamp(local / 0.20)) if local > 0 else 0.0
        draw_hero(d, alpha=1.0 - p, dy=-300.0 * p)
    else:
        draw_session(d, local)
    e = ease_in_out(clamp(local / 9.0))
    zoom = 1.0 + 0.035 * e + 0.04 * ease_out(clamp((local - 6.9) / 2.1))
    img = zoom_about(img, zoom, cx=960 - 26 * e, cy=548 + 10 * e)
    img = apply_bloom(img, 164, 7, 0.46)
    return with_progress(img, t)


# ==================================================================== PCB ===
PCB_FILE = RUNS / "pcb_filter" / "dual_rc.kicad_pcb"
PBX, PBY, PSCALE = 160, 238, 28.0


@lru_cache(None)
def pcb_data():
    txt = PCB_FILE.read_text(encoding="utf-8")
    segs = []
    pat = re.compile(
        r'\(segment\s*\(start ([\d.\-]+) ([\d.\-]+)\)\s*\(end ([\d.\-]+) ([\d.\-]+)\)\s*'
        r'\(width ([\d.]+)\)\s*\(layer "([^"]+)"\)\s*\(net "([^"]+)"\)'
    )
    for m in pat.finditer(txt):
        segs.append(dict(x1=float(m[1]), y1=float(m[2]), x2=float(m[3]), y2=float(m[4]),
                         w=float(m[5]), net=m[7]))
    fps = []
    r_i = c_i = 0
    for chunk in txt.split('(footprint "')[1:]:
        name = chunk.split('"', 1)[0].split(":")[-1]
        at = re.search(r'\(at ([\d.\-]+) ([\d.\-]+)\)', chunk)
        fx, fy = float(at[1]), float(at[2])
        if name == "R0805":
            r_i += 1
            ref = f"R{r_i}"
        elif name == "C0805":
            c_i += 1
            ref = f"C{c_i}"
        elif name == "FilterPadsIn":
            ref = "J1"
        else:
            ref = "J2"
        pads = []
        for pm in re.finditer(
            r'\(pad "([^"]+)" smd (\w+)\s*\(at ([\d.\-]+) ([\d.\-]+)\)\s*\(size ([\d.]+) ([\d.]+)\)[\s\S]*?\(net "([^"]+)"\)',
            chunk,
        ):
            pads.append(dict(num=pm[1], dx=float(pm[3]), dy=float(pm[4]), w=float(pm[5]), h=float(pm[6]), net=pm[7]))
        fps.append(dict(name=name, ref=ref, fx=fx, fy=fy, pads=pads))
    return segs, fps


def mmx(v):
    return PBX + v * PSCALE


def mmy(v):
    return PBY + v * PSCALE


def draw_partial_rect(d, box, progress, color, width):
    l, t, r, b = box
    edges = [((l, t), (r, t)), ((r, t), (r, b)), ((r, b), (l, b)), ((l, b), (l, t))]
    lengths = [math.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1]) for e in edges]
    remaining = sum(lengths) * clamp(progress)
    for (p0, p1), L in zip(edges, lengths):
        if remaining <= 0:
            break
        f = min(1.0, remaining / L)
        d.line([p0, (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f)], fill=color, width=width)
        remaining -= L


def scene_pcb(t: float) -> Image.Image:
    local = t - 9.3
    tm = TIMING["pcb"]
    segs, fps = pcb_data()
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)

    # ---- board substrate
    bl, bt, br, bb = PBX, PBY, PBX + 32 * PSCALE, PBY + 24 * PSCALE
    d.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, fill=(10, 12, 15), outline=(24, 28, 34), width=2)
    for i in range(1, 32):
        if i % 2 == 0:
            d.line([(mmx(i), bt), (mmx(i), bb)], fill=(17, 20, 25), width=1)
    for j in range(1, 24):
        if j % 2 == 0:
            d.line([(bl, mmy(j)), (br, mmy(j))], fill=(17, 20, 25), width=1)
    edge_col = mix((235, 238, 242), GREEN, 0.6 * math.exp(-max(0.0, local - tm["drc_end"]) * 5.0) if local > tm["drc_end"] else 0.0)
    draw_partial_rect(d, (bl, bt, br, bb), ease_out(clamp(local / 0.55)), edge_col, 3)

    # ---- route schedule
    n_seg = len(segs)
    ts = [tm["route_start"] + (tm["route_end"] - tm["route_start"] - 0.16) * k / n_seg for k in range(n_seg)]
    net_done = {}
    for k, s in enumerate(segs):
        net_done[s["net"]] = max(net_done.get(s["net"], 0.0), ts[k] + 0.16)

    # ---- footprints pop in
    for i, fp in enumerate(fps):
        t_pop = 0.50 + 0.125 * i
        if local < t_pop:
            continue
        p = clamp((local - t_pop) / 0.18)
        s = 0.55 + 0.45 * ease_out_back(p)
        cx, cy = mmx(fp["fx"]), mmy(fp["fy"])
        if fp["name"] in ("R0805", "C0805"):
            cw, chh = 3.5 * PSCALE * s, 2.04 * PSCALE * s
        else:
            cw, chh = 3.4 * PSCALE * s, 12.2 * PSCALE * s
        d.rounded_rectangle((cx - cw / 2, cy - chh / 2, cx + cw / 2, cy + chh / 2), radius=8,
                            fill=(22, 25, 31), outline=(62, 68, 79), width=2)
        for pad in fp["pads"]:
            px, py = cx + pad["dx"] * PSCALE * s, cy + pad["dy"] * PSCALE * s
            pw, ph = pad["w"] * PSCALE * s, pad["h"] * PSCALE * s
            done = local >= net_done.get(pad["net"], 99.0)
            if done:
                flash = math.exp(-max(0.0, local - net_done[pad["net"]]) * 4.0)
                col = mix((64, 224, 148), (235, 255, 246), flash)
            else:
                col = (62, 69, 80)
            d.rounded_rectangle((px - pw / 2, py - ph / 2, px + pw / 2, py + ph / 2), radius=5, fill=col)
        ref_pos = {"R1": (12, 5.15), "R2": (12, 18.9), "C1": (20, 6.25), "C2": (20, 17.8), "J1": (2.35, 12), "J2": (29.65, 12)}[fp["ref"]]
        d.text((mmx(ref_pos[0]), mmy(ref_pos[1])), fp["ref"], font=mono(20, True), fill=(140, 147, 158), anchor="mm")

    # ---- copper routes draw in
    for k, s in enumerate(segs):
        if local < ts[k]:
            continue
        frac = ease_out(clamp((local - ts[k]) / 0.16))
        x1, y1, x2, y2 = mmx(s["x1"]), mmy(s["y1"]), mmx(s["x2"]), mmy(s["y2"])
        hx, hy = x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac
        w = max(6, int(round(s["w"] * PSCALE)))
        d.line([(x1, y1), (hx, hy)], fill=(246, 247, 249), width=w)
        d.ellipse((x1 - w / 2, y1 - w / 2, x1 + w / 2, y1 + w / 2), fill=(246, 247, 249))
        d.ellipse((hx - w / 2, hy - w / 2, hx + w / 2, hy + w / 2), fill=(246, 247, 249))
        if frac < 1.0:
            d.ellipse((hx - 8, hy - 8, hx + 8, hy + 8), fill=(200, 255, 228))

    # ---- DRC scan line
    if tm["drc_start"] <= local <= tm["drc_end"] + 0.10:
        p = clamp((local - tm["drc_start"]) / (tm["drc_end"] - tm["drc_start"]))
        sx = bl + p * (br - bl)
        for k in range(1, 14):
            a = (1 - k / 14.0) ** 2
            col = mix((10, 12, 15), (120, 255, 200), 0.42 * a)
            d.line([(sx - k * 5, bt - 8), (sx - k * 5, bb + 8)], fill=col, width=4)
        d.line([(sx, bt - 10), (sx, bb + 10)], fill=(170, 255, 220), width=4)
        d.ellipse((sx - 7, bt - 16, sx + 7, bt - 2), fill=(210, 255, 236))
        d.ellipse((sx - 7, bb + 2, sx + 7, bb + 16), fill=(210, 255, 236))

    # ---- copper bridge negative control
    if tm["bridge_in"] <= local <= tm["bridge_out"] + 0.22:
        if local < tm["short_hit"]:
            fb = ease_out(clamp((local - tm["bridge_in"]) / 0.30))
        elif local < tm["bridge_out"]:
            fb = 1.0
        else:
            fb = 1.0 - ease_in_out(clamp((local - tm["bridge_out"]) / 0.22))
        bx1, by1 = mmx(5.0), mmy(7.0)
        bx2, by2 = bx1, by1 + (mmy(12.0) - by1) * fb
        d.line([(bx1, by1), (bx2, by2)], fill=RED, width=9)
        d.ellipse((bx2 - 8, by2 - 8, bx2 + 8, by2 + 8), fill=(255, 190, 190))
        if fb > 0.02 and local >= tm["short_hit"]:
            mx, my = bx1, (by1 + mmy(12.0)) / 2
            pulse = 1.0 + 0.12 * math.sin((local - tm["short_hit"]) * 28)
            rr = 24 * pulse
            d.ellipse((mx - rr, my - rr, mx + rr, my + rr), outline=RED, width=4)
            d.line([(mx - 9, my - 9), (mx + 9, my + 9)], fill=RED, width=4)
            d.line([(mx + 9, my - 9), (mx - 9, my + 9)], fill=RED, width=4)
        # red wash on hit
        if local >= tm["short_hit"]:
            wash = 0.20 * math.exp(-(local - tm["short_hit"]) * 7.0)
            if wash > 0.01:
                d.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, outline=mix((24, 28, 34), RED, wash * 3.0), width=4)

    # ---- verdict pill under board
    pill_txt, pill_col = None, GREEN
    if local >= tm["drc_end"]:
        if tm["short_hit"] <= local < tm["recovered"]:
            pill_txt, pill_col = "copper bridge → short caught · rejected", RED
        else:
            pill_txt, pill_col = "routed · 0 opens · 0 violations", GREEN
    if pill_txt:
        fnt = mono(25, True)
        tw = d.textlength(pill_txt, font=fnt)
        pw = tw + 92
        px0 = PBX + 432 - pw / 2
        py = bb + 46
        d.rounded_rectangle((px0, py - 25, px0 + pw, py + 25), radius=25, fill=mix((10, 12, 15), pill_col, 0.14), outline=pill_col, width=2)
        if pill_col == GREEN:
            draw_check(d, px0 + 34, py, 22, pill_col, width=5, progress=clamp((local - tm["drc_end"] - 0.05) / 0.15))
        else:
            d.line([(px0 + 24, py - 9), (px0 + 42, py + 9)], fill=pill_col, width=5)
            d.line([(px0 + 42, py - 9), (px0 + 24, py + 9)], fill=pill_col, width=5)
        d.text((px0 + 62, py), pill_txt, font=fnt, fill=pill_col, anchor="lm")

    # ---- right column
    RX = 1120
    hdr = ease_out(clamp(local / 0.55))
    d.text((RX, 248), "02 / ECAD", font=mono(25), fill=DIM, anchor="lm")
    d.text((RX, 304 + 26 * (1 - hdr)), "DUAL RC FILTER", font=sans(72, bold=True), fill=INK, anchor="lm")
    d.text((RX, 360 + 20 * (1 - hdr)), "two passive channels · 1 kΩ + 100 nF · fc 1.59 kHz", font=mono(25), fill=DIM, anchor="lm")

    # stat A: open nets
    done_nets = sum(1 for net, td in net_done.items() if local >= td)
    opens = 9 if local < ts[0] else (0 if local >= tm["route_end"] else int(round(9.0 * (len(net_done) - done_nets) / len(net_done))))
    val_col = GREEN if opens == 0 else INK
    d.text((RX, 440), "OPEN NETS", font=mono(23), fill=DIM, anchor="lm")
    d.text((RX, 502), f"{opens}", font=mono(96, True), fill=val_col, anchor="lm")
    d.text((RX + 80, 524), "before route → after route" if opens == 0 else "before route", font=mono(23), fill=DIM, anchor="lm")

    # stat B: tracks
    drawn = sum(1 for k in range(n_seg) if local >= ts[k])
    d.text((RX, 612), "TRACK SEGMENTS", font=mono(23), fill=DIM, anchor="lm")
    d.text((RX, 674), f"{drawn if drawn < n_seg else 18}", font=mono(96, True), fill=INK, anchor="lm")
    d.text((RX + 150, 696), "32 × 24 mm · 6 footprints · 5 nets", font=mono(23), fill=DIM, anchor="lm")

    # stat C: DRC
    if local >= tm["short_hit"] and local < tm["recovered"]:
        cval, ccol, clabel, csub = "3", RED, "COPPER BRIDGE", "short detected · rejected"
    elif local >= tm["drc_end"]:
        cval, ccol, clabel, csub = "0", GREEN, "DRC VIOLATIONS", "routed board · clean"
    elif local >= tm["drc_start"]:
        cval, ccol, clabel, csub = "…", INK, "DRC VIOLATIONS", "sweeping board"
    else:
        cval, ccol, clabel, csub = "—", FAINT, "DRC VIOLATIONS", "awaiting route"
    d.text((RX, 790), clabel, font=mono(23), fill=ccol if ccol != INK else DIM, anchor="lm")
    pop = 0.0
    if local >= tm["short_hit"]:
        pop = math.exp(-max(0.0, local - (tm["short_hit"] if local < tm["recovered"] else tm["recovered"])) * 12)
    d.text((RX, 852), cval, font=mono(int(96 + 10 * pop), True), fill=ccol, anchor="lm")
    d.text((RX + 110, 874), csub, font=mono(23), fill=DIM, anchor="lm")

    # camera
    zoom = 1.0 + 0.03 * ease_in_out(clamp(local / 6.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    if local >= tm["short_hit"] and local < tm["short_hit"] + 0.45:
        dt = local - tm["short_hit"]
        sh = int(round(9 * math.exp(-dt * 16) * math.sin(dt * 95)))
        arr = np.asarray(img)
        arr = np.roll(arr, sh, axis=1)
        arr[: max(0, sh), :, :] = 8
        arr[H - max(0, -sh):, :, :] = 8
        img = Image.fromarray(arr)
    img = apply_bloom(img, 168, 8, 0.5)
    return with_overlays(img, t, "ECAD")


# ==================================================================== FEA ===
FS = 20.0
FOX = 270.0
FGY = 790.0


def fx(mx):
    return FOX + mx * FS


def fy(my):
    return FGY - my * FS


@lru_cache(None)
def fea_study():
    return json.loads((RUNS / "mounting_tab" / "study.json").read_text())["fea"]


FEA_POLY = [(0, 0), (50, 0), (50, 18), (40, 18), (40, 4), (0, 4)]
FEA_REGION = (240, 380, 1320, 850)  # l, t, r, b


@lru_cache(None)
def fea_static():
    l, t, r, b = FEA_REGION
    rw, rh = r - l, b - t
    mask_im = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask_im)
    md.polygon([(fx(px), fy(py)) for px, py in FEA_POLY], fill=255)
    mask = np.asarray(mask_im.crop((l, t, r, b)), dtype=np.float32) / 255.0
    yy, xx = np.mgrid[t:b, l:r].astype(np.float32)
    mx = (xx - FOX) / FS
    my = (FGY - yy) / FS
    f = np.clip((50.0 - mx) / 50.0, 0, 1) ** 1.12 * (0.62 + 0.38 * np.clip(np.abs(my - 2.0) / 16.0, 0, 1))
    stops = [0.0, 0.28, 0.55, 0.8, 1.0]
    cols = [(20, 23, 29), (58, 62, 70), (124, 128, 137), (205, 208, 213), (252, 253, 255)]
    fringe = np.zeros((rh, rw, 3), dtype=np.float32)
    for c in range(3):
        fringe[..., c] = np.interp(f, stops, [col[c] for col in cols])
    dark = np.array([20, 24, 31], dtype=np.float32)
    Xmm = np.broadcast_to(mx, (rh, rw)).copy()
    return dict(box=FEA_REGION, rw=rw, rh=rh, mask=mask, fringe=fringe, dark=dark, Xmm=Xmm)


def fea_deflect(local):
    tl = TIMING["fea"]["load"]
    if local < tl:
        return 0.0
    tau = local - tl
    return 1.0 - math.exp(-tau * 7.5) * math.cos(tau * 11.0)


def fea_w(mx):
    return clamp((mx - 6.0) / 44.0) ** 2


def scene_fea(t: float) -> Image.Image:
    local = t - 15.3
    tm = TIMING["fea"]
    st = fea_study()
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)

    delta = 44.0 * fea_deflect(local)
    base = np.asarray(img, dtype=np.float32).copy()
    reg = fea_static()
    l, tt, r, b = reg["box"]
    rw, rh = reg["rw"], reg["rh"]
    if local < tm["sweep_start"]:
        vis = 0.0
    elif local >= tm["sweep_end"]:
        vis = 1.0
    else:
        vis = 1.0 - ease_in_out((local - tm["sweep_start"]) / (tm["sweep_end"] - tm["sweep_start"]))
        # scan moves from tip (x=50) toward root (x=0): reveal columns x >= scan_x
    if isinstance(vis, float):
        vism = np.full((rh, rw), vis, dtype=np.float32)
    else:
        vism = np.zeros((rh, rw), dtype=np.float32)
    if local >= tm["sweep_start"] and local < tm["sweep_end"]:
        p = ease_in_out((local - tm["sweep_start"]) / (tm["sweep_end"] - tm["sweep_start"]))
        scan_x = 50.0 * (1.0 - p)
        vism = np.clip((reg["Xmm"] - (scan_x - 1.6)) / 3.2, 0.0, 1.0)
        vism = vism * vism * (3 - 2 * vism)
    region = reg["dark"][None, None, :] * (1 - vism[..., None]) + reg["fringe"] * vism[..., None]
    region = region * reg["mask"][..., None] + base[tt:b, l:r] * (1 - reg["mask"][..., None])
    if delta > 0.05:
        cols_mm = (np.arange(l, r, dtype=np.float32) - FOX) / FS
        shift = np.round(delta * np.clip((cols_mm - 6.0) / 44.0, 0, 1) ** 2).astype(np.int32)
        rows = np.arange(rh)[:, None]
        idx = np.clip(rows - shift[None, :], 0, rh - 1)
        region = np.take_along_axis(region, idx[..., None], axis=0)
    base[tt:b, l:r] = region
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)

    def P(mx, my):
        return (fx(mx), fy(my) + delta * fea_w(mx))

    # mesh draw-in
    mr = ease_in_out(clamp((local - tm["mesh_start"]) / (tm["mesh_end"] - tm["mesh_start"])))
    front = mr * 50.0

    def seg_mesh(p0, p1, col, w=1):
        if mr <= 0.0 or p0[0] >= front:
            return
        q0, q1 = p0, p1
        if p1[0] > front:
            if p1[0] == p0[0]:
                return
            f = (front - p0[0]) / (p1[0] - p0[0])
            q1 = (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f)
        d.line([P(*q0), P(*q1)], fill=col, width=w)

    gcol, gcol2 = (150, 155, 164), (104, 110, 120)
    # horizontal grid
    for my in (0.0, 4.0, 7.5, 11.0, 14.5, 18.0):
        x0 = 0.0 if my <= 4.0 else 40.0
        seg_mesh((x0, my), (50.0, my), gcol)
    # vertical grid
    for mx in list(range(0, 51, 4)):
        y1 = 4.0 if mx < 40.0 else 18.0
        if mx in (40.0, 50.0):
            y1 = 18.0
        seg_mesh((float(mx), 0.0), (float(mx), y1), gcol)
    # diagonals
    for mx in range(0, 48, 4):
        seg_mesh((float(mx), 0.0), (float(mx + 4), 4.0), gcol2)
    for mx in (40.0, 45.0):
        for my in (4.0, 7.5, 11.0, 14.5):
            seg_mesh((mx, my), (mx + 5.0, my + 3.5), gcol2)

    # outline (ghost of the undeformed shape shows the droop)
    if delta > 2.0:
        d.line([(fx(px), fy(py)) for px, py in FEA_POLY] + [(fx(FEA_POLY[0][0]), fy(FEA_POLY[0][1]))], fill=(96, 102, 112), width=2)
    d.line([P(*p) for p in FEA_POLY] + [P(*FEA_POLY[0])], fill=(240, 242, 246), width=3, joint="curve")

    # fixed wall
    d.line([(FOX, 336), (FOX, 846)], fill=(232, 235, 240), width=4)
    for yy_ in range(346, 840, 34):
        d.line([(FOX, yy_), (FOX - 24, yy_ + 24)], fill=(104, 110, 120), width=2)
    d.text((FOX - 38, 330), "FIXED", font=mono(22), fill=DIM, anchor="rm")

    # load arrow
    tl = tm["load"]
    if local >= tl - 0.38:
        ap = ease_out(clamp((local - (tl - 0.38)) / 0.22))
        tipx = fx(45.0)
        tipy = fy(18.0) + delta * fea_w(45.0)
        wob = 0.0
        if local >= tl:
            wob = 6.0 * math.sin((local - tl) * 14.0) * math.exp(-(local - tl) * 2.2)
        y_end = tipy - 10.0 + wob
        y_start = y_end - 232.0 - 70.0 * (1 - ap)
        d.line([(tipx, y_start), (tipx, y_end - 22)], fill=(245, 247, 250), width=7)
        d.polygon([(tipx - 22, y_end - 30), (tipx + 22, y_end - 30), (tipx, y_end + 4)], fill=(245, 247, 250))
        d.text((tipx + 36, y_start + 26), "30 N", font=mono(48, True), fill=INK, anchor="lm")
        d.text((tipx + 36, y_start - 10), "APPLIED LOAD", font=mono(21), fill=DIM, anchor="lm")

    # right column
    RX = 1350
    hdr = ease_out(clamp(local / 0.55))
    d.text((RX, 248), "03 / FEA", font=mono(25), fill=DIM, anchor="lm")
    d.text((RX, 302 + 26 * (1 - hdr)), "MOUNTING TAB", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((RX, 356 + 18 * (1 - hdr)), "cantilever bracket · static tip load", font=mono(25), fill=DIM, anchor="lm")

    def metric(t0, value, label, vy):
        if local < t0:
            return
        a = ease_out(clamp((local - t0) / 0.25))
        dy = int(round(18 * (1 - a)))
        d.text((RX, vy - 38 + dy), label, font=mono(22), fill=DIM, anchor="lm")
        d.text((RX, vy + dy), value, font=mono(74, True), fill=INK, anchor="lm")

    metric(0.90, f"{int(st['tetrahedra']):,}", f"TETRAHEDRA · {int(st['coarse']['tetrahedra']):,} → {int(st['tetrahedra']):,}", 466)
    metric(tl, f"{st['reaction_n']:.1f} N", "REACTION · EQUALS APPLIED LOAD", 610)
    mult = 44.0 / (st["tip_mm"] * FS)
    metric(tm["tip_metric"], f"{st['tip_mm']:.3f} mm", f"TIP DEFLECTION · ×{mult:.0f} DRAWN", 754)

    # convergence graph
    if local >= tm["graph"]:
        a = ease_out(clamp((local - tm["graph"]) / 0.6))
        d.text((RX, 850), "MESH CONVERGENCE", font=mono(22), fill=DIM, anchor="lm")
        gx0, gx1, gtop, gbot = RX + 40, RX + 420, 884, 960
        d.line([(gx0 - 14, gbot), (gx1 + 14, gbot)], fill=(52, 58, 68), width=2)
        d.line([(gx0 - 14, gbot), (gx0 - 14, gtop - 8)], fill=(52, 58, 68), width=2)
        pts = []
        for tets, tip in ((st["coarse"]["tetrahedra"], st["coarse"]["tip_mm"]), (st["tetrahedra"], st["tip_mm"])):
            px = lerp(gx0, gx1, (tets - 65280.0) / (102000.0 - 65280.0))
            py = lerp(gbot - 10, gtop + 6, (tip - 0.188) / (0.1955 - 0.188))
            pts.append((px, py))
        ex = (pts[0][0] + (pts[1][0] - pts[0][0]) * a, pts[0][1] + (pts[1][1] - pts[0][1]) * a)
        d.line([pts[0], ex], fill=(205, 209, 216), width=3)
        d.ellipse((pts[0][0] - 7, pts[0][1] - 7, pts[0][0] + 7, pts[0][1] + 7), fill=INK)
        d.text((pts[0][0], gbot + 22), f"{int(st['coarse']['tetrahedra']):,}", font=mono(20), fill=DIM, anchor="mm")
        if a > 0.98:
            d.ellipse((pts[1][0] - 9, pts[1][1] - 9, pts[1][0] + 9, pts[1][1] + 9), outline=GREEN, width=4)
            d.ellipse((pts[1][0] - 4, pts[1][1] - 4, pts[1][0] + 4, pts[1][1] + 4), fill=GREEN)
            d.text((pts[1][0], gbot + 22), f"{int(st['tetrahedra']):,}", font=mono(20), fill=DIM, anchor="mm")
            d.text((RX + 254, 850), f"Δ {st['mesh_change_pct']:.2f}%", font=mono(22, True), fill=GREEN, anchor="lm")

    # verdict
    if local >= tm["verdict"]:
        a = ease_out(clamp((local - tm["verdict"]) / 0.25))
        vy = 1018
        draw_check(d, RX + 14, vy, 24, GREEN, width=5, progress=a)
        d.text((RX + 38, vy), f"equilibrium · residual {st['free_residual_n']:.1e} N", font=mono(25, True), fill=GREEN, anchor="lm")

    zoom = 1.0 + 0.035 * ease_in_out(clamp(local / 6.0))
    img = zoom_about(img, zoom, cx=968, cy=548)
    img = apply_bloom(img, 175, 8, 0.42)
    return with_overlays(img, t, "FEA")


# =============================================================== GRANULAR ===
@lru_cache(None)
def granular_frames():
    d = RUNS / "granular_study" / "raw"
    frames = []
    for i in range(96):
        raw = (d / f"sim_{i:010d}.ply").read_bytes()
        idx = raw.index(b"end_header\n") + len(b"end_header\n")
        frames.append(np.frombuffer(raw[idx:], dtype="<f4").reshape(-1, 3).astype(np.float32))
    return frames


@lru_cache(None)
def granular_stats():
    frames = granular_frames()
    w90 = np.array([np.percentile(f[:, 0], 95) - np.percentile(f[:, 0], 5) for f in frames], dtype=np.float64)
    h95 = np.array([np.percentile(f[:, 2], 95) - 0.13 for f in frames], dtype=np.float64)
    return w90, h95


@lru_cache(None)
def granular_summary():
    return json.loads((RUNS / "granular_study" / "summary.json").read_text())


def granular_project(pos, u, theta, S, cx, cy, k=0.8):
    x = pos[:, 0] - 0.5
    y = pos[:, 1] - 0.5
    z = pos[:, 2] - 0.13
    ct, st = math.cos(theta), math.sin(theta)
    X = x * ct + y * st
    D = -x * st + y * ct
    p = 1.0 / (1.0 + D * k)
    sx = cx + S * X * p
    sy = cy - S * z * p
    return sx, sy, p


def scene_granular(t: float) -> Image.Image:
    local = t - 21.3
    tm = TIMING["granular"]
    frames = granular_frames()
    w90, h95 = granular_stats()
    summ = granular_summary()
    u = clamp(local / tm["collapse_end"])
    s = u * 95.0
    i0 = int(math.floor(s))
    i1 = min(i0 + 1, 95)
    frac = s - i0
    pos = frames[i0] * (1 - frac) + frames[i1] * frac
    prev = frames[max(i0 - 2, 0)]

    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    floor_y = 846.0 - 66.0 * ease_in_out(u)
    S = 3100.0 + 1900.0 * ease_in_out(u)
    cx = 960.0
    theta = math.radians(-16.0 + 32.0 * u)
    sx, sy, pp = granular_project(pos, u, theta, S, cx, floor_y)
    pxs, pys, _ = granular_project(prev, u, theta, S, cx, floor_y)

    spd = np.linalg.norm(pos - prev, axis=1)
    bright = 0.62 + 0.38 * np.clip(spd * 180.0, 0, 1)
    weight = bright * (0.42 + 0.58 * np.clip(pp, 0.6, 1.35) / 1.35)

    hw, hh = W // 2, H // 2
    buf = np.zeros((hh, hw), dtype=np.float32)
    ix = np.clip((sx * 0.5).astype(np.int32), 0, hw - 1)
    iy = np.clip((sy * 0.5).astype(np.int32), 0, hh - 1)
    np.add.at(buf, (iy, ix), weight)
    ixp = np.clip((pxs * 0.5).astype(np.int32), 0, hw - 1)
    iyp = np.clip((pys * 0.5).astype(np.int32), 0, hh - 1)
    np.add.at(buf, (iyp, ixp), weight * 0.42)
    b8 = np.clip(buf * 255.0 * 0.95, 0, 255).astype(np.uint8)
    glow_im = Image.fromarray(b8).filter(ImageFilter.GaussianBlur(0.85)).resize((W, H), Image.Resampling.BILINEAR)
    glow = np.asarray(glow_im, dtype=np.float32)

    core = np.zeros((H, W), dtype=np.float32)
    ixf = np.clip(sx.astype(np.int32), 0, W - 1)
    iyf = np.clip(sy.astype(np.int32), 0, H - 1)
    np.add.at(core, (iyf, ixf), weight)
    core = np.clip(core, 0, 1.7)

    base = np.asarray(img, dtype=np.float32)
    arr = base + glow[..., None] * 1.02 + core[..., None] * 185.0
    # cool-tint the hot cores slightly toward white-green
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)

    # floor
    d.line([(300, floor_y), (1620, floor_y)], fill=(120, 126, 136), width=2)
    for x in range(300, 1621, 60):
        d.line([(x, floor_y + 4), (x, floor_y + 14)], fill=(58, 64, 74), width=2)
    d.text((1620, floor_y + 30), "floor · z = 0.130 m", font=mono(22), fill=DIM, anchor="rm")

    # header
    d.text((110, 132), "04 / GRANULAR", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 186), "DRY SAND COLUMN", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((110, 238), "3,989 material points · 64³ grid · 35° friction", font=mono(25), fill=DIM, anchor="lm")

    # live readouts (computed from the actual particle frames)
    w_cm = w90[i0] * 100.0
    h_cm = h95[i0] * 100.0
    d.text((110, 888), "SPREAD · p5–p95", font=mono(22), fill=DIM, anchor="lm")
    d.text((110, 936), f"{w_cm:.1f} cm", font=mono(62, True), fill=INK, anchor="lm")
    d.text((110, 986), f"{summ['width_90_initial_m']*100:.1f} → {summ['width_90_final_m']*100:.1f} cm", font=mono(24), fill=DIM, anchor="lm")

    d.text((1810, 888), "HEIGHT · p95", font=mono(22), fill=DIM, anchor="rm")
    d.text((1810, 936), f"{h_cm:.1f} cm", font=mono(62, True), fill=INK, anchor="rm")
    d.text((1810, 986), f"{summ['height_p95_initial_m']*100:.1f} → {summ['height_p95_final_m']*100:.1f} cm", font=mono(24), fill=DIM, anchor="rm")

    # verdict
    if local >= tm["verdict"]:
        a = ease_out(clamp((local - tm["verdict"]) / 0.25))
        txt = "3,989 / 3,989 points finite · floor bound ok"
        fnt = mono(25, True)
        tw = d.textlength(txt, font=fnt)
        draw_check(d, 1810 - tw - 26, 152, 24, GREEN, width=5, progress=a)
        d.text((1810, 152), txt, font=fnt, fill=GREEN, anchor="rm")

    img = apply_bloom(img, 172, 6, 0.55)
    return with_overlays(img, t, "GRANULAR")


# ================================================================ CONTACT ===
@lru_cache(None)
def contact_data():
    j = json.loads((RUNS / "newton_contact" / "summary.json").read_text())
    return j, np.array(j["trace"], dtype=np.float64)


def contact_sim_time(local):
    tm = TIMING["contact"]
    if local < tm["drop"]:
        return 0.0
    if local < tm["slow_end"]:
        return (local - tm["drop"]) / (tm["slow_end"] - tm["drop"]) * 0.46
    if local < tm["fast_end"]:
        return 0.46 + (local - tm["slow_end"]) / (tm["fast_end"] - tm["slow_end"]) * (2.0 - 0.46)
    return 2.0


def scene_contact(t: float) -> Image.Image:
    local = t - 27.3
    tm = TIMING["contact"]
    summ, tr = contact_data()
    st = contact_sim_time(local)
    sz = float(np.interp(st, tr[:, 0], tr[:, 1]))
    bz = float(np.interp(st, tr[:, 0], tr[:, 2]))
    contacts = int(round(float(np.interp(st, tr[:, 0], tr[:, 3]))))

    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    FLOOR_Y, PXM = 838.0, 900.0
    SCX, BCX = 1120.0, 820.0
    SR_PX = 0.12 * PXM
    BHW, BHH = 0.11 * PXM, 0.10 * PXM

    # floor
    d.line([(180, FLOOR_Y), (1280, FLOOR_Y)], fill=(150, 156, 166), width=2)
    for x in range(200, 1270, 46):
        d.line([(x, FLOOR_Y + 3), (x - 16, FLOOR_Y + 21)], fill=(48, 53, 62), width=2)
    d.text((180, FLOOR_Y + 30), "ground", font=mono(22), fill=DIM, anchor="lm")

    # trails
    for dt in (0.11, 0.07, 0.035):
        z2 = float(np.interp(max(0.0, st - dt), tr[:, 0], tr[:, 1]))
        b2 = float(np.interp(max(0.0, st - dt), tr[:, 0], tr[:, 2]))
        if sz - z2 > 0.003:
            yy_ = FLOOR_Y - z2 * PXM
            d.ellipse((SCX - SR_PX, yy_ - SR_PX, SCX + SR_PX, yy_ + SR_PX), outline=(70, 76, 86), width=2)
        if bz - b2 > 0.003:
            yy_ = FLOOR_Y - b2 * PXM
            d.rounded_rectangle((BCX - BHW, yy_ - BHH, BCX + BHW, yy_ + BHH), radius=14, outline=(70, 76, 86), width=2)

    # block
    by = FLOOR_Y - bz * PXM
    d.rounded_rectangle((BCX - BHW, by - BHH, BCX + BHW, by + BHH), radius=14, fill=(25, 28, 34), outline=(236, 238, 242), width=3)
    # sphere (flat-shaded)
    sy = FLOOR_Y - sz * PXM
    d.ellipse((SCX - SR_PX, sy - SR_PX, SCX + SR_PX, sy + SR_PX), fill=(222, 225, 231))
    r2 = SR_PX * 0.86
    d.ellipse((SCX - r2 - 7, sy - r2 - 7, SCX + r2 - 7, sy + r2 - 7), fill=(240, 242, 246))
    r3 = SR_PX * 0.36
    d.ellipse((SCX - r3 - 30, sy - r3 - 30, SCX + r3 - 30, sy + r3 - 30), fill=(255, 255, 255))
    d.ellipse((SCX - SR_PX, sy - SR_PX, SCX + SR_PX, sy + SR_PX), outline=(250, 251, 253), width=3)

    # contact rings
    if local >= tm["impact"]:
        for ring in (0.0, 0.16):
            pr = clamp((local - tm["impact"] - ring) / 0.75)
            if 0.0 < pr < 1.0:
                rr = 34 + 160 * ease_out(pr)
                col = mix(GREEN, (20, 26, 24), 1.0 - (1.0 - pr) ** 2)
                d.ellipse((SCX - rr, FLOOR_Y - rr * 0.42, SCX + rr, FLOOR_Y + rr * 0.42), outline=col, width=4)
                rr2 = 30 + 110 * ease_out(pr)
                d.ellipse((BCX - rr2, FLOOR_Y - rr2 * 0.36, BCX + rr2, FLOOR_Y + rr2 * 0.36), outline=mix(GREEN, (20, 26, 24), 1.0 - (1.0 - pr) ** 2), width=3)

    # header
    d.text((110, 132), "05 / RIGID CONTACT", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 186), "XPBD · WARP", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((110, 238), "sphere r 12 cm · block 20 cm · 2.0 s drop", font=mono(25), fill=DIM, anchor="lm")

    # right column
    RX = 1330
    d.text((RX, 380), "CONTACT POINTS", font=mono(23), fill=DIM, anchor="lm")
    ccol = GREEN if contacts >= 5 else INK
    d.text((RX, 456), f"{contacts}", font=mono(116, True), fill=ccol, anchor="lm")
    d.text((RX + 112, 480), "peak 5 · sphere and block", font=mono(23), fill=DIM, anchor="lm")

    if local >= tm["verdict"]:
        a = ease_out(clamp((local - tm["verdict"]) / 0.25))
        d.text((RX, 590), "FINAL SPEED · SETTLED", font=mono(23), fill=DIM, anchor="lm")
        d.text((RX, 648), "0.000 m/s", font=mono(62, True), fill=INK, anchor="lm")
        d.text((RX, 744), "REST HEIGHTS", font=mono(23), fill=DIM, anchor="lm")
        d.text((RX, 798), "0.120 / 0.100 m", font=mono(50, True), fill=INK, anchor="lm")
        d.text((RX, 842), "sphere / block · nominal contact", font=mono(23), fill=DIM, anchor="lm")
        draw_check(d, RX + 16, 930, 26, GREEN, width=6, progress=a)
        d.text((RX + 44, 930), "5 contacts · settled · v = 0", font=mono(26, True), fill=GREEN, anchor="lm")

    # graph
    gx0, gx1, gy_top, gy_bot = 130.0, 1010.0, 922.0, 1012.0
    d.text((110, 906), "HEIGHT · z (m) vs t (s)", font=mono(21), fill=DIM, anchor="lm")
    d.line([(gx0 - 8, gy_bot + 4), (gx1 + 10, gy_bot + 4)], fill=(52, 58, 68), width=2)
    d.line([(gx0 - 8, gy_bot + 4), (gx0 - 8, gy_top - 8)], fill=(52, 58, 68), width=2)

    def gpt(ts, z):
        return (gx0 + (ts / 0.55) * (gx1 - gx0), gy_bot - (z - 0.08) / (0.66 - 0.08) * (gy_bot - gy_top))

    tmax = min(st, 0.55)
    if tmax > 0.004:
        samples = np.linspace(0.0, tmax, 48)
        zs = np.interp(samples, tr[:, 0], tr[:, 1])
        bs = np.interp(samples, tr[:, 0], tr[:, 2])
        d.line([gpt(a_, b_) for a_, b_ in zip(samples, bs)], fill=(128, 135, 146), width=2)
        d.line([gpt(a_, b_) for a_, b_ in zip(samples, zs)], fill=(244, 246, 249), width=3)
        cs = np.interp(samples, tr[:, 0], tr[:, 3])
        for a_, z_, c_ in zip(samples, zs, cs):
            if c_ >= 0.5:
                px, py = gpt(a_, z_)
                d.ellipse((px - 3, py - 3, px + 3, py + 3), fill=GREEN)
        if st >= 0.3333:
            ix = gx0 + (0.3333 / 0.55) * (gx1 - gx0)
            for yy_ in range(int(gy_top - 4), int(gy_bot), 10):
                d.line([(ix, yy_), (ix, yy_ + 5)], fill=(64, 224, 148), width=2)
            d.text((ix + 8, gy_top - 2), "impact · t = 0.33 s", font=mono(19), fill=GREEN, anchor="lm")
        ex, ey = gpt(tmax, float(np.interp(tmax, tr[:, 0], tr[:, 1])))
        d.ellipse((ex - 6, ey - 6, ex + 6, ey + 6), fill=GREEN if contacts >= 5 else INK)

    zoom = 1.0 + 0.025 * ease_in_out(clamp(local / 5.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    if local >= tm["impact"] and local < tm["impact"] + 0.5:
        dt = local - tm["impact"]
        sh = int(round(10 * math.exp(-dt * 13) * math.sin(dt * 75)))
        arr = np.asarray(img)
        arr = np.roll(arr, sh, axis=0)
        arr[: max(0, sh), :, :] = 8
        arr[H - max(0, -sh):, :, :] = 8
        img = Image.fromarray(arr)
    img = apply_bloom(img, 178, 8, 0.45)
    return with_overlays(img, t, "RIGID CONTACT")


# ================================================================= PAYOFF ===
@lru_cache(None)
def logo_arr():
    img = Image.open(ROOT / "media" / "launch" / "source" / "logo_still.png").convert("RGB")
    return np.asarray(img, dtype=np.float32)


def scaled_logo(scale):
    base = logo_arr()
    if abs(scale - 1.0) < 0.002:
        return base
    img = Image.fromarray(base.astype(np.uint8))
    nw, nh = int(round(W * scale)), int(round(H * scale))
    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = (nw - W) // 2
    y0 = (nh - H) // 2
    return np.asarray(img.crop((x0, y0, x0 + W, y0 + H)), dtype=np.float32)


def scene_payoff(t: float) -> Image.Image:
    local = t - 32.3
    tm = TIMING["payoff"]
    arr = np.zeros((H, W, 3), dtype=np.float32) + np.array([6, 7, 9], dtype=np.float32)

    # phase 1: thirteen verification tiles
    a1 = 1.0 - ease_in_out(clamp((local - tm["phase_out"]) / 0.30))
    if a1 > 0.004:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        dy = -26.0 * (1.0 - a1)
        n_tiles = tm["tiles"]
        tile, gap = 86, 24
        total_w = n_tiles * tile + (n_tiles - 1) * gap
        x0 = (W - total_w) // 2
        cy = 392 + dy
        d.text((960, 300 + dy), "VERIFICATION SUITE", font=mono(26), fill=(150, 156, 166, 255), anchor="mm")
        stamped = 0
        for k in range(n_tiles):
            ts = tm["tile0"] + tm["tile_step"] * k
            cx = x0 + k * (tile + gap) + tile / 2
            if local < ts:
                d.rounded_rectangle((cx - tile / 2, cy - tile / 2, cx + tile / 2, cy + tile / 2), radius=18,
                                    fill=(12, 14, 17, 255), outline=(46, 52, 62, 255), width=2)
                continue
            stamped += 1
            p = clamp((local - ts) / 0.17)
            s = 1.0 + 0.07 * math.sin(math.pi * min(1.0, p)) if p < 1.0 else 1.0
            h = tile * s / 2
            fill = mix((46, 62, 55), GREEN, ease_out(clamp(p / 0.35)))
            d.rounded_rectangle((cx - h, cy - h, cx + h, cy + h), radius=int(18 * s), fill=fill + (255,))
            draw_check(d, cx, cy, 44 * s, (7, 20, 15, 255), width=8, progress=ease_out(clamp((p - 0.10) / 0.65)))
        # counter
        f_big = mono(150, True)
        s_num = str(stamped)
        w_num = d.textlength(s_num, font=f_big)
        w_den = d.textlength("/13", font=f_big)
        sx = 960 - (w_num + w_den) / 2
        d.text((sx, 628 + dy), s_num, font=f_big, fill=GREEN + (255,), anchor="lm")
        d.text((sx + w_num, 628 + dy), "/13", font=f_big, fill=(96, 103, 114, 255), anchor="lm")
        cnt = int(round(498 * ease_out(clamp((local - tm["tile0"]) / (tm["counter_end"] - tm["tile0"])))))
        d.text((960, 742 + dy), f"{cnt} assertions", font=mono(40), fill=(176, 182, 192, 255), anchor="mm")
        layer = scale_alpha(layer, a1)
        base = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        base.paste(layer, (0, 0), layer)
        arr = np.asarray(base, dtype=np.float32)

    # phase 2: logo + tagline
    la = ease_in_out(clamp((local - tm["logo_in"]) / 0.45))
    if la > 0.002:
        sc = 1.18 - 0.08 * ease_out(clamp((local - tm["logo_in"]) / 0.65))
        logo = scaled_logo(sc)
        arr = arr * (1 - la) + logo * la
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    ta = ease_out(clamp((local - tm["tagline"]) / 0.35))
    if ta > 0.002:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(layer)
        y = 676 + 14 * (1 - ta)
        draw_tracked(dd, 960, y, "Design. Simulate. Verify.", mono(35), (196, 202, 212, 255), tracking=5.0)
        # thin green rule above the tagline grows out from centre
        rw = 64 * ta
        dd.rectangle((960 - rw, 630, 960 + rw, 632), fill=GREEN + (255,))
        layer = scale_alpha(layer, ta)
        img.paste(layer, (0, 0), layer)
    img = apply_bloom(img, 205, 9, 0.26)
    return img


# ================================================================ RENDER ===
def render_frame(t: float) -> np.ndarray:
    t = min(max(t, 0.0), TOTAL - 1e-6)
    if t < 9.3:
        img = scene_terminal(t)
    elif t < 15.3:
        img = scene_pcb(t)
    elif t < 21.3:
        img = scene_fea(t)
    elif t < 27.3:
        img = scene_granular(t)
    elif t < 32.3:
        img = scene_contact(t)
    else:
        img = scene_payoff(t)
    arr = np.asarray(img, dtype=np.float32).copy()
    idx = int(round(t * FPS))
    rng = np.random.default_rng(9000 + idx)
    grain = rng.standard_normal((H // 2, W // 2, 1), dtype=np.float32) * 3.4
    grain = np.repeat(np.repeat(grain, 2, axis=0), 2, axis=1)
    arr += grain
    arr *= vignette()
    return np.clip(arr, 0, 255).astype(np.uint8)


# ================================================================== AUDIO ===
SR = 48000
N_TOTAL = int(round(TOTAL * SR))


def _fft_gain(x, kind, fc, q=1.0):
    n = len(x)
    if n == 0:
        return x
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    fs = np.maximum(f, 1e-3)
    if kind == "lp":
        g = 1.0 / np.sqrt(1.0 + (fs / fc) ** 4)
    elif kind == "hp":
        g = 1.0 / np.sqrt(1.0 + (fc / fs) ** 4)
    else:
        bw = fc / max(q, 0.1)
        g = 1.0 / np.sqrt(1.0 + ((fs - fc) / bw) ** 4)
    return np.fft.irfft(spec * g, n=n)


def s_kick(rng, gain=1.0, dur=0.28, f_lo=45.0, f_hi=150.0, decay=10.5):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = f_lo + (f_hi - f_lo) * np.exp(-t * 26.0)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * decay)
    click = _fft_gain(rng.standard_normal(n), "hp", 2500.0) * np.exp(-t * 220.0) * 0.35
    return np.tanh((body + click) * 1.4) / 1.4 * gain


def s_hat(rng, gain=1.0, decay=95.0, dur=0.06, fc=7500.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    nz = _fft_gain(rng.standard_normal(n), "hp", fc)
    return nz * np.exp(-t * decay) * gain * 0.5


def s_clap(rng, gain=1.0, dur=0.22):
    n = int(dur * SR)
    t = np.arange(n) / SR
    nz = _fft_gain(rng.standard_normal(n), "bp", 1500.0, 0.9)
    env = np.zeros(n)
    for dl in (0.0, 0.011, 0.024):
        td = t - dl
        env += np.where(td >= 0, np.exp(-np.maximum(td, 0) * 55.0), 0.0)
    env += 0.8 * np.exp(-t * 20.0)
    return nz * env * gain * 0.5


def s_snare(rng, gain=1.0):
    n = int(0.16 * SR)
    t = np.arange(n) / SR
    nz = _fft_gain(rng.standard_normal(n), "bp", 2100.0, 0.8)
    tone = np.sin(2 * np.pi * 185.0 * t)
    return (nz * np.exp(-t * 30.0) * 0.9 + tone * np.exp(-t * 38.0) * 0.5) * gain


def s_bass(freq, dur, gain=1.0, drive=1.8, cutoff=420.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    saw = 2.0 * ((t * freq) % 1.0) - 1.0
    sq = np.sign(np.sin(2 * np.pi * freq * t))
    x = _fft_gain(0.65 * saw + 0.35 * sq, "lp", cutoff)
    x = np.tanh(x * drive)
    env = np.minimum(1.0, t / 0.004) * np.exp(-t * 2.2) * np.clip((dur - t) / 0.015, 0, 1)
    return x * env * gain


def s_pluck(freq, dur=0.34, gain=1.0, bright=2600.0, decay=8.5):
    n = int(dur * SR)
    t = np.arange(n) / SR
    saw = 2.0 * ((t * freq) % 1.0) - 1.0 + 0.6 * (2.0 * ((t * freq * 1.004) % 1.0) - 1.0)
    x = _fft_gain(saw, "lp", bright)
    env = np.minimum(1.0, t / 0.002) * np.exp(-t * decay) * np.clip((dur - t) / 0.01, 0, 1)
    return x * env * gain


def s_pad(freqs, dur, rng, gain=0.5, cutoff=1500.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.zeros(n)
    for f in freqs:
        for det in (-0.007, 0.0, 0.006):
            ph = rng.uniform(0, 1)
            x += 2.0 * ((t * f * (1 + det) + ph) % 1.0) - 1.0
    x = _fft_gain(x, "lp", cutoff)
    env = np.minimum(1.0, t / 0.35) * np.minimum(1.0, (dur - t) / 0.35)
    return x * env * gain / (3.0 * len(freqs))


def s_riser(rng, dur, gain=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    u = t / dur
    nz = rng.standard_normal(n)
    out = np.zeros(n)
    centers = (350.0, 800.0, 1700.0, 3400.0, 6500.0)
    for i, fc in enumerate(centers):
        band = _fft_gain(nz, "bp", fc, 1.3)
        w = np.exp(-((u * (len(centers) - 1) - i) ** 2) / 0.55)
        out += band * w
    sweep = np.sin(2 * np.pi * np.cumsum(160.0 + 700.0 * u ** 2) / SR) * 0.35
    return (out * 0.7 + sweep) * u ** 2.4 * gain


def s_impact(rng, gain=1.0, dur=1.3, f0=32.0, f1=90.0, sub_decay=3.8):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = f0 + (f1 - f0) * np.exp(-t * 14.0)
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * sub_decay)
    crash = _fft_gain(rng.standard_normal(n), "bp", 1100.0, 0.6) * np.exp(-t * 8.0) * 0.4
    click = _fft_gain(rng.standard_normal(n), "hp", 3000.0) * np.exp(-t * 180.0) * 0.5
    return np.tanh((sub + crash + click) * 1.2) / 1.2 * gain


def s_blip(freq, dur=0.10, gain=1.0, sq=0.0, decay=34.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * freq * t)
    if sq > 0:
        x = (1 - sq) * x + sq * np.sign(x) * 0.6
    env = np.minimum(1.0, t / 0.002) * np.exp(-t * decay) * np.clip((dur - t) / 0.008, 0, 1)
    return x * env * gain


def s_key(rng, gain=1.0):
    n = int(0.022 * SR)
    t = np.arange(n) / SR
    nz = _fft_gain(rng.standard_normal(n), "bp", 3200.0, 0.8)
    ping = np.sin(2 * np.pi * (1500.0 + rng.uniform(-120, 120)) * t)
    return (nz * 0.8 + ping * 0.45) * np.exp(-t * 240.0) * gain


def s_granular(rng, dur, gain=0.3):
    n = int(dur * SR)
    t = np.arange(n) / SR
    imp = (rng.random(n) < 0.0014).astype(np.float32) * rng.standard_normal(n).astype(np.float32)
    x = _fft_gain(imp, "bp", 2400.0, 1.1) * 6.0
    env = np.minimum(1.0, t / 0.5) * np.minimum(1.0, (dur - t) / 0.4)
    return x * env * gain


class Mixer:
    def __init__(self):
        self.buf = np.zeros((N_TOTAL, 2), dtype=np.float32)

    def add(self, t, sig, gain=1.0, pan=0.0):
        i = int(round(t * SR))
        n = len(sig)
        if i >= N_TOTAL:
            return
        if i + n > N_TOTAL:
            n = N_TOTAL - i
            sig = sig[:n]
        if i < 0:
            sig = sig[-i:]
            n = len(sig)
            i = 0
        if n <= 0:
            return
        a = (pan + 1.0) * 0.25 * math.pi
        self.buf[i:i + n, 0] += sig * (gain * math.cos(a))
        self.buf[i:i + n, 1] += sig * (gain * math.sin(a))

    def add_echo(self, t, sig, gain=1.0, pan=0.0, delay=0.375, fb=0.34):
        self.add(t, sig, gain, pan)
        self.add(t + delay, sig, gain * fb, -pan)
        self.add(t + 2 * delay, sig, gain * fb * fb, pan)


CH_PAD = {
    "Am": [110.0, 164.81, 220.0, 261.63],
    "F": [174.63, 220.0, 261.63, 349.23],
    "G": [196.0, 246.94, 293.66, 392.0],
    "C": [130.81, 196.0, 261.63, 329.63],
    "Dm": [146.83, 174.61, 220.0, 293.66],
    "A": [110.0, 138.59, 164.81, 220.0, 277.18],
}
CH_BASS = {"Am": 55.0, "F": 43.65, "G": 49.0, "C": 65.41, "Dm": 73.42, "A": 55.0}
CH_ARP = {
    "Am": [220.0, 261.63, 329.63, 440.0, 523.25],
    "F": [174.63, 220.0, 261.63, 349.23, 440.0],
    "G": [196.0, 246.94, 293.66, 392.0, 493.88],
    "C": [261.63, 329.63, 392.0, 523.25, 659.25],
    "Dm": [293.66, 349.23, 440.0, 587.33, 698.46],
    "A": [440.0, 554.37, 659.25, 880.0, 1108.73],
}
ARP_PAT = [0, 2, 1, 3, 2, 4, 3, 1, 0, 2, 1, 3, 4, 2, 3, 1]


def _drums(m, rng, t0, n_beats, kick_gain=0.9, clap_gain=0.5, hat_gain=0.17, skip=None):
    skip = skip or set()
    for k in range(n_beats):
        if k in skip:
            continue
        tb = t0 + 0.5 * k
        m.add(tb, s_kick(rng, 1.0), gain=kick_gain)
        if k % 2 == 1:
            m.add(tb, s_clap(rng, 1.0), gain=clap_gain, pan=0.06)
        for j in range(4):
            if k in skip:
                continue
            hg = hat_gain * (1.25 if j == 2 else 0.72)
            m.add(tb + 0.125 * j, s_hat(rng, 1.0, decay=105.0 if j != 2 else 60.0), gain=hg, pan=(-0.22 if j % 2 else 0.22))


def _arp_bar(m, rng, t0, chord, gain=0.22, steps=16):
    pool = CH_ARP[chord]
    for i in range(steps):
        f = pool[ARP_PAT[i % 16]]
        sig = s_pluck(f, 0.30, gain=gain, bright=2400.0)
        m.add_echo(t0 + 0.125 * i, sig, 1.0, pan=(0.35 if i % 2 else -0.35))


def _bass_eighths(m, rng, t0, chord, n=8, gain=0.52):
    root = CH_BASS[chord]
    for i in range(n):
        m.add(t0 + 0.25 * i, s_bass(root, 0.23, gain=gain), pan=0.0)


def build_mix():
    m = Mixer()
    rng = np.random.default_rng(20261221)
    B = lambda k: PREROLL + 0.5 * k  # noqa: E731

    # ---------------- 01 terminal (0.3 - 9.3): typing is the percussion
    m.add(PREROLL, s_impact(rng, 1.0, 0.9, 36.0, 80.0, 6.0), gain=0.42)
    for k in range(0, 18, 2):
        m.add(B(k), s_bass(55.0, 0.9, gain=0.42), pan=0.0)
    for k in range(4, 18):
        m.add(B(k), s_kick(rng, 1.0), gain=0.55 + 0.015 * (k - 4))
    for j in range(16, 72):
        hg = 0.15 if j % 4 == 2 else 0.085
        m.add(PREROLL + 0.125 * j, s_hat(rng, 1.0, decay=115.0), gain=hg, pan=(-0.2 if j % 2 else 0.2))
    m.add(4.3, s_pad(CH_PAD["Am"], 5.0, rng, gain=0.42), pan=0.0)
    for ln in TIMING["terminal"]["lines"]:
        if ln["kind"] == "typed":
            for c in range(0, len(ln["text"]), 2):
                tt = PREROLL + ln["t0"] + c / ln["cps"]
                m.add(tt, s_key(rng, 1.0), gain=0.15, pan=float(rng.uniform(-0.18, 0.18)))
        elif ln["kind"] == "burst":
            for c in range(5):
                tt = PREROLL + ln["t0"] + c * 0.024
                m.add(tt, s_key(rng, 1.0), gain=0.11, pan=float(rng.uniform(-0.22, 0.22)))
    tok = PREROLL + TIMING["terminal"]["ok"]
    m.add(tok, s_blip(880.0, 0.16, gain=0.34, sq=0.3, decay=22.0), pan=0.0)
    m.add(tok, s_blip(1318.5, 0.18, gain=0.22, sq=0.3, decay=20.0), pan=0.1)
    m.add(tok, s_blip(1760.0, 0.2, gain=0.14, decay=18.0), pan=-0.1)
    t13 = PREROLL + TIMING["terminal"]["check13"]
    for i, f in enumerate((880.0, 1108.73, 1318.51)):
        m.add(t13 + 0.045 * i, s_blip(f, 0.16, gain=0.27, sq=0.25, decay=22.0), pan=(-0.12 + 0.12 * i))
    m.add(8.3, s_riser(rng, 1.0, gain=0.36), pan=0.0)

    # ---------------- 02 pcb (9.3 - 15.3)
    t0 = 9.3
    m.add(t0, s_impact(rng, 1.0), gain=0.82)
    chords = ["F", "G", "Am"]
    for ci, ch in enumerate(chords):
        tb = t0 + 2.0 * ci
        m.add(tb, s_pad(CH_PAD[ch], 2.08, rng, gain=0.58), pan=0.0)
        _arp_bar(m, rng, tb, ch, gain=0.21)
        _bass_eighths(m, rng, tb, ch, gain=0.52)
    _drums(m, rng, t0, 12, kick_gain=0.92, clap_gain=0.52, hat_gain=0.18)
    for k in range(18):
        ts = TIMING["pcb"]["route_start"] + (TIMING["pcb"]["route_end"] - TIMING["pcb"]["route_start"] - 0.16) * k / 18
        m.add(t0 + ts, s_blip(2300.0, 0.05, gain=0.12, sq=0.2, decay=70.0), pan=(-0.3 + 0.6 * k / 17))
    th = t0 + TIMING["pcb"]["short_hit"]
    m.add(th, s_blip(369.99, 0.26, gain=0.20, sq=0.85, decay=12.0), pan=-0.15)
    m.add(th, s_blip(392.0, 0.26, gain=0.20, sq=0.85, decay=12.0), pan=0.15)
    m.add(th, s_impact(rng, 0.6, 0.6, 40.0, 120.0, 8.0), gain=0.55)
    m.add(t0 + TIMING["pcb"]["recovered"], s_blip(880.0, 0.16, gain=0.26, sq=0.25, decay=22.0), pan=0.0)
    m.add(14.3, s_riser(rng, 1.0, gain=0.36), pan=0.0)

    # ---------------- 03 fea (15.3 - 21.3)
    t0 = 15.3
    m.add(t0, s_impact(rng, 1.0), gain=0.84)
    chords = ["Am", "F", "C"]
    for ci, ch in enumerate(chords):
        tb = t0 + 2.0 * ci
        m.add(tb, s_pad(CH_PAD[ch], 2.08, rng, gain=0.58), pan=0.0)
        _arp_bar(m, rng, tb, ch, gain=0.21)
        _bass_eighths(m, rng, tb, ch, gain=0.52)
    _drums(m, rng, t0, 12, kick_gain=0.92, clap_gain=0.52, hat_gain=0.18)
    m.add(t0 + 0.90, s_blip(659.25, 0.12, gain=0.18, sq=0.25, decay=30.0), pan=-0.15)
    tl = t0 + TIMING["fea"]["load"]
    m.add(tl, s_impact(rng, 1.0, 0.8, 36.0, 110.0, 7.0), gain=0.58)
    m.add(tl, s_blip(110.0, 0.3, gain=0.22, sq=0.5, decay=10.0), pan=0.0)
    m.add(t0 + TIMING["fea"]["tip_metric"], s_blip(880.0, 0.14, gain=0.2, sq=0.25, decay=28.0), pan=0.15)
    m.add(t0 + TIMING["fea"]["verdict"], s_blip(1108.73, 0.18, gain=0.24, sq=0.25, decay=20.0), pan=0.0)
    m.add(20.3, s_riser(rng, 1.0, gain=0.38), pan=0.0)

    # ---------------- 04 granular (21.3 - 27.3)
    t0 = 21.3
    m.add(t0, s_impact(rng, 1.0), gain=0.82)
    chords = ["Dm", "Am", "F"]
    for ci, ch in enumerate(chords):
        tb = t0 + 2.0 * ci
        m.add(tb, s_pad(CH_PAD[ch], 2.08, rng, gain=0.56), pan=0.0)
        _arp_bar(m, rng, tb, ch, gain=0.21)
        _bass_eighths(m, rng, tb, ch, gain=0.52)
        m.add(tb, s_granular(rng, 2.0, gain=0.26), pan=float(rng.uniform(-0.35, 0.35)))
    _drums(m, rng, t0, 12, kick_gain=0.9, clap_gain=0.5, hat_gain=0.19)
    m.add(26.3, s_riser(rng, 1.0, gain=0.40), pan=0.0)

    # ---------------- 05 contact (27.3 - 32.3)
    t0 = 27.3
    for k in range(4):
        m.add(t0 + 0.5 * k, s_kick(rng, 1.0), gain=0.85)
    for i in range(8):
        m.add(t0 + 0.25 * i, s_bass(55.0, 0.23, gain=0.5), pan=0.0)
    m.add(t0, s_pad(CH_PAD["Am"], 2.55, rng, gain=0.5), pan=0.0)
    for j in range(20):
        m.add(t0 + 0.125 * j, s_hat(rng, 1.0, decay=110.0), gain=0.1 + 0.008 * j, pan=(-0.2 if j % 2 else 0.2))
    for j in range(8):
        m.add(t0 + 1.5 + 0.125 * j, s_snare(rng, 1.0), gain=0.10 + 0.035 * j, pan=0.0)
    m.add(28.3, s_riser(rng, 1.5, gain=0.42), pan=0.0)
    ti = t0 + TIMING["contact"]["impact"]
    m.add(ti, s_impact(rng, 1.0, 1.5, 30.0, 85.0, 3.2), gain=1.0)
    m.add(ti, _fft_gain(rng.standard_normal(int(0.9 * SR)), "hp", 2800.0) * np.exp(-np.arange(int(0.9 * SR)) / SR * 5.0), gain=0.22, pan=0.0)
    # re-entry after impact
    for k in range(4):
        m.add(30.3 + 0.5 * k, s_kick(rng, 1.0), gain=0.85)
        if k % 2 == 1:
            m.add(30.3 + 0.5 * k, s_clap(rng, 1.0), gain=0.48, pan=0.05)
    for i in range(8):
        m.add(30.3 + 0.25 * i, s_bass(43.65, 0.23, gain=0.5), pan=0.0)
    m.add(30.3, s_pad(CH_PAD["F"], 2.05, rng, gain=0.6), pan=0.0)
    _arp_bar(m, rng, 30.3, "F", gain=0.22)
    m.add(t0 + TIMING["contact"]["verdict"], s_blip(880.0, 0.16, gain=0.24, sq=0.25, decay=22.0), pan=0.0)
    m.add(31.3, s_riser(rng, 1.0, gain=0.42), pan=0.0)

    # ---------------- 06 payoff (32.3 - 36.3)
    t0 = 32.3
    m.add(t0, s_impact(rng, 1.0, 1.6, 32.0, 95.0, 3.0), gain=0.95)
    m.add(t0, s_pad(CH_PAD["A"], 3.95, rng, gain=0.72, cutoff=1900.0), pan=0.0)
    m.add(t0, s_bass(55.0, 1.8, gain=0.55), pan=0.0)
    for k in range(6):
        m.add(t0 + 0.5 * k, s_kick(rng, 1.0), gain=0.88)
        if k % 2 == 1:
            m.add(t0 + 0.5 * k, s_clap(rng, 1.0), gain=0.5, pan=0.05)
    for j in range(28):
        m.add(t0 + 0.125 * j, s_hat(rng, 1.0, decay=105.0), gain=0.15 if j % 4 == 2 else 0.09, pan=(-0.22 if j % 2 else 0.22))
    for i in range(14):
        m.add(t0 + 0.25 * i, s_bass(55.0 if i < 8 else 43.65, 0.23, gain=0.48), pan=0.0)
    pool = CH_ARP["A"]
    for i in range(14):
        f = pool[[0, 1, 2, 3, 2, 1, 2, 3, 4, 3, 2, 4, 3, 4][i]]
        m.add_echo(t0 + 0.25 * i, s_pluck(f, 0.32, gain=0.19, bright=3000.0), 1.0, pan=(0.3 if i % 2 else -0.3))
    scale = [440.0, 493.88, 554.37, 659.25, 739.99, 880.0, 987.77, 1108.73, 1318.51, 1479.98, 1760.0, 1975.53, 2217.46]
    for k in range(TIMING["payoff"]["tiles"]):
        m.add(t0 + TIMING["payoff"]["tile0"] + TIMING["payoff"]["tile_step"] * k,
              s_blip(scale[k], 0.11, gain=0.24, sq=0.35, decay=40.0), pan=(-0.4 + 0.8 * k / 12))
    tl = t0 + TIMING["payoff"]["logo_in"]
    m.add(tl, s_impact(rng, 1.0, 1.4, 36.0, 95.0, 3.6), gain=0.75)
    for i, f in enumerate((880.0, 1318.51, 1760.0, 2217.46)):
        m.add(tl + 0.06 * i, s_blip(f, 0.25, gain=0.17, decay=12.0), pan=(-0.25 + 0.17 * i))
    return m.buf


def master_audio(buf):
    x = buf.astype(np.float64).copy()
    for ch in range(2):
        x[:, ch] = _fft_gain(x[:, ch], "hp", 24.0)
    n_in = int(0.02 * SR)
    x[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    n_out = int(0.30 * SR)
    x[-n_out:] *= (np.linspace(1, 0, n_out) ** 1.4)[:, None]
    return x


def write_wav(path: Path, x):
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as h:
        h.setnchannels(2)
        h.setsampwidth(2)
        h.setframerate(SR)
        h.writeframes(pcm.tobytes())


def measure_loudness(wav_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    p = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(wav_path), "-map", "0:a:0",
                        "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    txt = p.stderr
    i = float(re.findall(r"I:\s+(-?[\d.]+)\s+LUFS", txt)[-1])
    lra = float(re.findall(r"LRA:\s+(-?[\d.]+)\s+LU", txt)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[\d.]+)\s+dBFS", txt)[-1])
    return i, lra, peak


def write_audio(path: Path, target_lufs=-13.0):
    x = master_audio(build_mix())
    tmp = path.with_suffix(".tmp.wav")
    ceil = 10 ** (-1.0 / 20.0)
    info = None
    for _ in range(5):
        pk = float(np.max(np.abs(x)))
        if pk > 0.0:
            x *= min(1.5, 0.98 / pk) if pk > 0.98 else 1.0
        write_wav(tmp, x)
        lufs, lra, tp = measure_loudness(tmp)
        info = (lufs, lra, tp)
        if abs(lufs - target_lufs) < 0.15 and tp <= -1.0:
            break
        g = 10 ** ((target_lufs - lufs) / 20.0)
        x = x * g
        pk = float(np.max(np.abs(x)))
        if pk > ceil:
            x = np.tanh(x / ceil * 0.92) * ceil / 0.92
    tmp.replace(path)
    print(f"audio: {info[0]:.2f} LUFS integrated, LRA {info[1]:.2f} LU, true peak {info[2]:.2f} dBFS -> {path}", flush=True)
    return info


# ================================================================= BUILD ===
def render_stills():
    OUT.mkdir(parents=True, exist_ok=True)
    STILLS = OUT / "stills"
    STILLS.mkdir(parents=True, exist_ok=True)
    shots = [
        ("00_hero_preroll", 0.10),
        ("01_terminal_type", 1.45),
        ("01_terminal_ok", 3.86),
        ("01_terminal_check13", 7.60),
        ("02_pcb_place", 9.30 + 1.15),
        ("02_pcb_route", 9.30 + 2.25),
        ("02_pcb_drc", 9.30 + 3.30),
        ("02_pcb_short", 9.30 + 4.22),
        ("02_pcb_clean", 9.30 + 5.30),
        ("03_fea_mesh", 15.30 + 1.05),
        ("03_fea_sweep", 15.30 + 1.85),
        ("03_fea_load", 15.30 + 2.80),
        ("03_fea_verdict", 15.30 + 5.05),
        ("04_gran_early", 21.30 + 1.60),
        ("04_gran_mid", 21.30 + 3.30),
        ("04_gran_end", 21.30 + 5.60),
        ("05_contact_fall", 27.30 + 1.80),
        ("05_contact_impact", 27.30 + 2.62),
        ("05_contact_settled", 27.30 + 4.35),
        ("06_payoff_stamp", 32.30 + 0.72),
        ("06_payoff_tiles", 32.30 + 1.50),
        ("06_payoff_logo", 32.30 + 3.20),
    ]
    thumbs = []
    t_start = time.time()
    for name, t in shots:
        frame = render_frame(t)
        path = STILLS / f"{name}.jpg"
        Image.fromarray(frame).save(path, quality=92)
        thumbs.append((name, path))
    print(f"stills: {len(thumbs)} rendered in {time.time() - t_start:.1f}s", flush=True)
    # poster + thumbnail
    Image.fromarray(render_frame(35.55)).save(OUT / "poster.jpg", quality=94)
    Image.fromarray(render_frame(0.12)).save(OUT / "thumbnail.jpg", quality=94)
    # contact sheet
    cols = 3
    cw, ch = 640, 388
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, rows * ch), (10, 11, 13))
    sd = ImageDraw.Draw(sheet)
    fnt = sans(20)
    for i, (name, path) in enumerate(thumbs):
        r, c = divmod(i, cols)
        im = Image.open(path).convert("RGB").resize((620, 349), Image.Resampling.LANCZOS)
        x, y = c * cw + 10, r * ch + 8
        sd.text((x + 2, y), name, fill=(232, 235, 240), font=fnt)
        sheet.paste(im, (x, y + 32))
    sheet.save(OUT / "contact_sheet.jpg", quality=90)
    print(f"contact sheet -> {OUT / 'contact_sheet.jpg'}", flush=True)


def encode_video(silent: Path, fps=FPS):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required on PATH")
    n_frames = int(round(TOTAL * fps))
    enc = subprocess.Popen(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264",
         "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-movflags", "+faststart", str(silent)],
        stdin=subprocess.PIPE,
    )
    assert enc.stdin is not None
    t_start = time.time()
    for i in range(n_frames):
        t = i / fps
        frame = render_frame(t)
        enc.stdin.write(frame.tobytes())
        if i % 120 == 0:
            el = time.time() - t_start
            print(f"frame {i}/{n_frames}  t={t:5.2f}s  elapsed {el:5.1f}s  ({(i + 1) / max(el, 1e-6):.1f} fps)", flush=True)
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg video encode failed")
    print(f"encoded {n_frames} frames in {time.time() - t_start:.1f}s -> {silent}", flush=True)


def render_video(fps=FPS, name="openvertical_showreel_1080p60.mp4", audio_name="openvertical_showreel_score.wav"):
    OUT.mkdir(parents=True, exist_ok=True)
    silent = OUT / ("silent_" + name)
    wav = OUT / audio_name
    final = OUT / name
    info = write_audio(wav)
    encode_video(silent, fps=fps)
    ffmpeg = shutil.which("ffmpeg")
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
         "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
         "-metadata", "title=OpenVertical — Design. Simulate. Verify.", str(final)],
        check=True,
    )
    silent.unlink(missing_ok=True)
    (OUT / "loudness.txt").write_text(
        f"integrated_lufs={info[0]:.2f}\nlra_lu={info[1]:.2f}\ntrue_peak_dbfs={info[2]:.2f}\ntarget_lufs=-13.0\nmeasured_with=ffmpeg ebur128=peak=true\n",
        encoding="utf-8",
    )
    print(f"final: {final} ({final.stat().st_size / 1e6:.2f} MB)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stills", action="store_true")
    ap.add_argument("--audio", action="store_true")
    ap.add_argument("--video", action="store_true")
    ap.add_argument("--fps", type=int, default=FPS)
    args = ap.parse_args()
    if args.stills:
        render_stills()
    elif args.audio:
        OUT.mkdir(parents=True, exist_ok=True)
        write_audio(OUT / "openvertical_showreel_score.wav")
    elif args.video:
        render_video(fps=args.fps)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
