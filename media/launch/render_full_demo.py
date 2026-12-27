"""OpenVertical - full engineering suite demo on one reference build (under 5 min).

4:46 flat motion-graphics demonstration: a typed goal and suite run, then one
product dossier through CAD, DFM/DFA, ECAD, structural FEA, thermal, CFD, aero,
magnetics, RF, FDTD, granular flow, rigid contact and verification. Every
visual is drawn in code from the repository's own artifacts; picture and score
share one timing table. Imports helpers and instruments from render_showreel.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import time
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import render_showreel as R  # noqa: E402

ROOT = R.ROOT
OUT = ROOT / "media" / "launch" / "demo5"
RUNS = R.RUNS
W, H, FPS = R.W, R.H, R.FPS
PREROLL = 0.3
GREEN, RED, INK, DIM, FAINT, BG = R.GREEN, R.RED, R.INK, R.DIM, R.FAINT, R.BG
clamp, lerp, mix = R.clamp, R.lerp, R.mix
ease_out, ease_in, ease_in_out, ease_out_back, ramp = R.ease_out, R.ease_in, R.ease_in_out, R.ease_out_back, R.ramp
mono, sans, font = R.mono, R.sans, R.font
draw_check, draw_tracked, dot_grid, apply_bloom, zoom_about = R.draw_check, R.draw_tracked, R.dot_grid, R.apply_bloom, R.zoom_about

# ------------------------------------------------------------------ timing ---
SCENES = [
    ("terminal", 0.3, 28.3),
    ("product", 28.3, 48.3),
    ("cad", 48.3, 74.3),
    ("dfa", 74.3, 96.3),
    ("pcb", 96.3, 142.3),
    ("fea", 142.3, 164.3),
    ("thermal", 164.3, 192.3),
    ("cfd", 192.3, 218.3),
    ("emag", 218.3, 244.3),
    ("granular", 244.3, 256.3),
    ("contact", 256.3, 268.3),
    ("verify", 268.3, 286.3),
]
TOTAL = 286.3
TAGS = {
    "terminal": "BRIEF & SUITE", "product": "REFERENCE BUILD", "cad": "01 · CAD", "dfa": "02 · DFM + DFA",
    "pcb": "03 · ECAD", "fea": "04 · STRUCTURAL FEA", "thermal": "05 · THERMAL", "cfd": "06 · CFD",
    "emag": "07 · AERO · EM · RF", "granular": "08 · GRANULAR", "contact": "09 · RIGID CONTACT",
    "verify": "10 · VERIFY",
}

CHECKS = [
    "CAD & parametric B-rep",
    "Geometry, DFM & DFA runout",
    "ECAD & cross-domain coupling",
    "Thermal & structural FEA",
    "Aero, magnetics & RF",
    "Mesh independence & GCI",
    "Solver verification · strings",
    "Parallel candidate evaluation",
    "PCB rule & connectivity audit",
    "CFD & heat transfer",
    "FDTD electromagnetics",
    "Rigid-body contact",
    "Particle & continuum simulation",
]

TERM_ROWS = [
    dict(kind="typed", text="goal: OV-Sense 2 — a 32 × 24 mm dual-channel", t0=0.40, cps=27.0, prompt=True),
    dict(kind="burst", text="  sensor front end on a 50 × 24 mm carrier.", t0=2.20, dur=0.16),
    dict(kind="typed", text="  design it, route it, and prove it through the", t0=2.75, cps=30.0),
    dict(kind="burst", text="  full engineering suite.", t0=4.35, dur=0.14),
    dict(kind="typed", text="uv run --project backend python -m", t0=5.20, cps=29.0, prompt=True),
    dict(kind="typed", text="  backend.tests.test_engineering_analyses --reuse-runs", t0=6.55, cps=42.0),
    dict(kind="out", text="reusing saved runs · 13 checks", t0=8.20, style="dim"),
    dict(kind="out", text="PASS · 13/13 checks · 498/498 assertions", t0=8.60, style="pass"),
    dict(kind="label", text="SUITE · 13 CHECKS", t0=9.55),
]
for _k, _name in enumerate(CHECKS):
    TERM_ROWS.append(dict(kind="check", idx=_k + 1, text=_name, t0=10.60 + 0.44 * _k))
TERM_ROWS.append(dict(kind="out", text="498 / 498 assertions · 0 failures", t0=16.70, style="pass"))

DEMO_HERO = [
    ("cmd", "> goal: OV-Sense 2 — a 32 × 24 mm sensor front end on a 50 × 24 mm carrier"),
    ("cmd", "> uv run --project backend python -m backend.tests.test_engineering_analyses --reuse-runs"),
    ("pass", "full suite · PASS"),
    ("pass", "13 / 13 checks · 498 / 498 assertions"),
]


# ------------------------------------------------------------------ shared ---
def with_overlays(img: Image.Image, t: float, tag: str) -> Image.Image:
    d = ImageDraw.Draw(img, "RGBA")
    d.text((64, 44), "OpenVertical", font=sans(25, semi=True), fill=(242, 244, 247, 215), anchor="lm")
    tw = d.textlength("OpenVertical", font=sans(25, semi=True))
    d.text((64 + tw + 18, 45), "/", font=mono(20), fill=(110, 117, 128, 200), anchor="lm")
    d.text((64 + tw + 42, 46), tag, font=mono(20), fill=(130, 137, 148, 220), anchor="lm")
    d.rectangle((64, 1064, 1856, 1065), fill=(255, 255, 255, 26))
    d.rectangle((64, 1064, int(64 + 1792 * clamp(t / TOTAL)), 1065), fill=(230, 233, 238, 150))
    return img


def progress_only(img: Image.Image, t: float) -> Image.Image:
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle((64, 1064, 1856, 1065), fill=(255, 255, 255, 22))
    d.rectangle((64, 1064, int(64 + 1792 * clamp(t / TOTAL)), 1065), fill=(230, 233, 238, 130))
    return img


def header(d, x, y, idx_label, title, sub, title_size=64, sub_size=26):
    d.text((x, y), idx_label, font=mono(25), fill=DIM, anchor="lm")
    d.text((x, y + 52), title, font=sans(title_size, bold=True), fill=INK, anchor="lm")
    d.text((x, y + 104), sub, font=mono(sub_size), fill=DIM, anchor="lm")


def stat_block(d, x, y, label, value, sub=None, vcol=INK, vsize=72, alpha=1.0, lcol=None):
    if alpha <= 0.01:
        return
    lcol = lcol or DIM
    dy = int(round(14 * (1 - alpha)))
    d.text((x, y + dy), label, font=mono(23), fill=lcol, anchor="lm")
    d.text((x, y + 56 + dy), value, font=mono(vsize, True), fill=vcol, anchor="lm")
    if sub:
        d.text((x, y + 56 + vsize * 0.62 + 22 + dy), sub, font=mono(23), fill=DIM, anchor="lm")


# ================================================================ TERMINAL ===
WIN = R.WIN
TX0, TY0, TLH, TFONT, PROMPT_W = 290, 206, 58, 40, 56


def _vis(ln, local):
    if ln["kind"] == "typed":
        return min(len(ln["text"]), int(max(0.0, local - ln["t0"]) * ln["cps"]))
    frac = ease_out(clamp((local - ln["t0"]) / ln["dur"]))
    return int(round(len(ln["text"]) * frac))


def draw_demo_hero(d, alpha, dy):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(layer)
    dd.text((TX0, 238 + dy), "OpenVertical", font=sans(84, bold=True), fill=(236, 238, 242, 255), anchor="lm")
    dd.text((TX0 + 4, 328 + dy), "Full engineering suite · one reference build", font=mono(33), fill=(186, 192, 202, 255), anchor="lm")
    dd.line([(TX0, 372 + dy), (1722, 372 + dy)], fill=(56, 62, 73, 255), width=2)
    y = 426 + dy
    for kind, text in DEMO_HERO:
        if kind == "cmd":
            fnt = mono(26)
            x = TX0
            if text.startswith("> "):
                dd.text((x, y), ">", font=mono(26, True), fill=GREEN + (255,), anchor="lm")
                x += 30
                R._cmd_tokens(dd, x, y, text[2:], fnt)
            else:
                R._cmd_tokens(dd, x, y, text, fnt)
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
        draw_check(dd, sx + 16, 814 + dy, 26, GREEN + (255,), width=6)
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


def draw_demo_session(d, local):
    fnt = mono(TFONT)
    fnt_b = mono(TFONT, True)
    last_idx = -1
    for i, ln in enumerate(TERM_ROWS):
        if local >= ln["t0"]:
            last_idx = i
    scroll_px = 0.0
    if last_idx > 12:
        prev = max(0, last_idx - 1 - 12)
        cur = last_idx - 12
        p = ease_out(clamp((local - TERM_ROWS[last_idx]["t0"]) / 0.22))
        scroll_px = lerp(prev, cur, p) * TLH

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(layer)
    last_cmd = None
    next_pending = None
    n_drawn = 0
    for i, ln in enumerate(TERM_ROWS):
        if local < ln["t0"]:
            if next_pending is None and ln["kind"] in ("typed", "burst"):
                next_pending = i
            continue
        n_drawn += 1
        y = TY0 + i * TLH - scroll_px
        if y < 150 or y > 950:
            continue
        kind = ln["kind"]
        if kind in ("typed", "burst"):
            last_cmd = i
            vis = ln["text"][:_vis(ln, local)]
            x = TX0
            if ln.get("prompt"):
                dd.text((x, y), ">", font=fnt_b, fill=GREEN + (255,), anchor="lm")
                x += PROMPT_W
            R._cmd_tokens(dd, x, y, vis, fnt)
        elif kind == "label":
            dd.text((TX0, y), ln["text"], font=mono(30), fill=(150, 157, 168, 255), anchor="lm")
            tw = dd.textlength(ln["text"], font=mono(30))
            dd.line([(TX0 + tw + 24, y), (1722, y)], fill=(48, 54, 64, 255), width=2)
        elif kind == "check":
            p = clamp((local - ln["t0"]) / 0.16)
            draw_check(dd, TX0 + 20, y, 30, GREEN + (255,), width=7, progress=ease_out(p))
            dd.text((TX0 + 66, y), f"{ln['idx']:02d}", font=mono(32), fill=(130, 137, 148, 255), anchor="lm")
            dd.text((TX0 + 132, y), ln["text"], font=mono(36), fill=(236, 239, 243, 255), anchor="lm")
        elif ln.get("style") == "dim":
            dd.text((TX0, y), ln["text"], font=mono(34), fill=(146, 153, 164, 255), anchor="lm")
        else:
            dd.text((TX0, y), ln["text"], font=mono(38, True), fill=GREEN + (255,), anchor="lm")
            tw = dd.textlength(ln["text"], font=mono(38, True))
            prog = ease_out(clamp((local - ln["t0"] - 0.08) / 0.16))
            draw_check(dd, TX0 + tw + 46, y, 36, GREEN + (255,), width=8, progress=prog)

    blink = ((local * 2.2) % 1.0) < 0.58
    cw, chh = 21, 42
    if last_cmd is not None:
        ln = TERM_ROWS[last_cmd]
        typing = _vis(ln, local) < len(ln["text"])
        y = TY0 + last_cmd * TLH - scroll_px
        if typing and 150 <= y <= 930:
            x = TX0 + (PROMPT_W if ln.get("prompt") else 0) + dd.textlength(ln["text"][:_vis(ln, local)], font=fnt)
            dd.rectangle((x + 3, y - chh / 2, x + 3 + cw, y + chh / 2), fill=GREEN + (255,))
        elif not typing and next_pending is not None and blink:
            ln2 = TERM_ROWS[next_pending]
            y2 = TY0 + next_pending * TLH - scroll_px
            if 150 <= y2 <= 930:
                x = TX0 + (PROMPT_W if ln2.get("prompt") else 0)
                dd.rectangle((x + 3, y2 - chh / 2, x + 3 + cw, y2 + chh / 2), fill=GREEN + (255,))
        elif not typing and next_pending is None:
            y3 = TY0 + n_drawn * TLH - scroll_px
            if 150 <= y3 <= 930:
                dd.text((TX0, y3), ">", font=fnt_b, fill=GREEN + (255,), anchor="lm")
                if blink:
                    dd.rectangle((TX0 + PROMPT_W + 3, y3 - chh / 2, TX0 + PROMPT_W + 3 + cw, y3 + chh / 2), fill=GREEN + (255,))
    a = np.asarray(layer, dtype=np.float32).copy()
    a[:168, :, 3] = 0
    a[932:, :, 3] = 0
    a[:, :152, 3] = 0
    a[:, 1768:, 3] = 0
    layer = Image.fromarray(a.astype(np.uint8), "RGBA")
    d._image.paste(layer, (0, 0), layer)


def scene_terminal(t: float) -> Image.Image:
    local = t - PREROLL
    img = R.term_bg().copy()
    d = ImageDraw.Draw(img)
    R.draw_window_frame(d)
    if local < 0.20:
        p = ease_in_out(clamp(local / 0.20)) if local > 0 else 0.0
        draw_demo_hero(d, 1.0 - p, -300.0 * p)
    else:
        draw_demo_session(d, local)
    e = ease_in_out(clamp(local / 28.0))
    zoom = 1.0 + 0.03 * e + 0.035 * ease_out(clamp((local - 16.6) / 3.5))
    img = zoom_about(img, zoom, cx=960 - 18 * e, cy=548 + 8 * e)
    img = apply_bloom(img, 164, 7, 0.46)
    return progress_only(img, t)


# ================================================================= PRODUCT ===
CARRIER_POLY = [(0, 0), (50, 0), (50, 18), (40, 18), (40, 4), (0, 4)]


def _poly_partial(d, pts, progress, color, width):
    loop = pts + [pts[0]]
    lens = [math.hypot(loop[i + 1][0] - loop[i][0], loop[i + 1][1] - loop[i][1]) for i in range(len(pts))]
    remaining = sum(lens) * clamp(progress)
    for i in range(len(pts)):
        if remaining <= 0:
            break
        p0, p1 = loop[i], loop[i + 1]
        f = min(1.0, remaining / lens[i])
        d.line([p0, (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f)], fill=color, width=width)
        remaining -= lens[i]


def scene_product(t: float) -> Image.Image:
    local = t - 28.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    hdr = ease_out(clamp(local / 0.6))
    d.text((110, 132), "REFERENCE BUILD", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 206 + 24 * (1 - hdr)), "OV-SENSE 2", font=sans(104, bold=True), fill=INK, anchor="lm")
    d.text((114, 272 + 16 * (1 - hdr)), "dual-channel sensor front end + machined carrier", font=mono(28), fill=DIM, anchor="lm")
    d.line([(110, 310), (1810, 310)], fill=(36, 41, 49), width=2)

    rows = [
        (0.8, "FRONT END", "32 × 24 mm PCB", "6 footprints · 5 nets · 18 tracks · fc 1.59 kHz"),
        (2.2, "CARRIER", "50 × 24 mm bracket", "4 mm plate · 10 × 14 × 24 mm tab · 5,440 mm³"),
        (3.6, "LOAD CASE", "30 N tip · 15.889 W heat", "0.05 m/s cooling inlet · 15.889 W electronics load"),
        (5.0, "PROOF", "13 checks · 498 assertions", "one dossier · every discipline"),
    ]
    for ri, (t0, lab, val, sub) in enumerate(rows):
        if local < t0:
            continue
        a = ease_out(clamp((local - t0) / 0.3))
        dy = int(round(16 * (1 - a)))
        y = 382 + ri * 150
        d.text((110, y + dy), lab, font=mono(24), fill=DIM, anchor="lm")
        d.text((110, y + 46 + dy), val, font=mono(46, True), fill=INK, anchor="lm")
        d.text((110, y + 90 + dy), sub, font=mono(24), fill=DIM, anchor="lm")

    cs, ox, oy = 11.0, 730.0, 800.0
    cpts = [(ox + px * cs, oy - py * cs) for px, py in CARRIER_POLY]
    cp = ease_out(clamp((local - 0.2) / 1.3))
    if cp > 0.98:
        d.polygon(cpts, fill=(20, 24, 30))
    _poly_partial(d, cpts, cp, (238, 241, 245), 3)
    if local >= 1.5:
        pa = ease_out(clamp((local - 1.5) / 0.4))
        y_dim = oy + 34
        x1, x2 = ox, ox + 50 * cs
        xm = lerp(x1, x2, pa)
        d.line([(x1, y_dim), (xm, y_dim)], fill=(150, 156, 166), width=2)
        d.line([(x1, oy + 6), (x1, y_dim + 8)], fill=(90, 96, 106), width=2)
        d.line([(x2, oy + 6), (x2, y_dim + 8)], fill=(90, 96, 106), width=2)
        if pa > 0.9:
            d.text(((x1 + x2) / 2, y_dim + 22), "50 mm", font=mono(24), fill=DIM, anchor="mm")
    if local >= 2.6:
        tx, ty = ox + 45 * cs, oy - 18 * cs
        d.line([(tx, ty), (tx + 60, ty - 56)], fill=(150, 156, 166), width=2)
        d.text((tx + 68, ty - 58), "tab 10 × 14 mm", font=mono(24), fill=DIM, anchor="lm")
    d.text((ox, oy + 96), "machined carrier · 5,440 mm³", font=mono(24), fill=DIM, anchor="lm")

    pcb = ease_out(clamp((local - 0.9) / 0.8))
    if pcb > 0.01:
        ps, px0, py0 = 12.0, 1390.0 + 110 * (1 - pcb), 250.0
        d.text((1390, 228), "PCB · 32 × 24 mm", font=mono(24), fill=DIM, anchor="lm")
        d.rounded_rectangle((px0, py0, px0 + 32 * ps, py0 + 24 * ps), radius=10, fill=(12, 14, 18), outline=(58, 64, 75), width=2)
        segs, fps = R.pcb_data()
        rp = clamp((local - 1.6) / 1.6)
        for k, s in enumerate(segs):
            if k / len(segs) > rp:
                break
            d.line([(px0 + s["x1"] * ps, py0 + s["y1"] * ps), (px0 + s["x2"] * ps, py0 + s["y2"] * ps)], fill=(238, 241, 245), width=3)
        for fp in fps:
            for pad in fp["pads"]:
                cx, cy = px0 + (fp["fx"] + pad["dx"]) * ps, py0 + (fp["fy"] + pad["dy"]) * ps
                pw, ph = pad["w"] * ps, pad["h"] * ps
                d.rounded_rectangle((cx - pw / 2, cy - ph / 2, cx + pw / 2, cy + ph / 2), radius=3, fill=mix((60, 66, 76), GREEN, rp))
        if local >= 3.0:
            ap = ease_out(clamp((local - 3.0) / 0.8))
            a0 = (px0 + 20 * ps, py0 + 24 * ps + 4)
            a1 = (ox + 45 * cs, oy - 18 * cs - 8)
            pts = []
            for i in range(25):
                f = i / 24 * ap
                bx = lerp(a0[0], a1[0], f)
                by = lerp(a0[1], a1[1], f) - 40 * math.sin(math.pi * f)
                pts.append((bx, by))
            for i in range(0, len(pts) - 1, 2):
                d.line([pts[i], pts[i + 1]], fill=(120, 127, 138), width=2)
            if ap > 0.95:
                d.polygon([(a1[0], a1[1] + 4), (a1[0] + 14, a1[1] - 12), (a1[0] - 6, a1[1] - 12)], fill=(160, 166, 176))
                d.text((lerp(a0[0], a1[0], 0.5) + 20, lerp(a0[1], a1[1], 0.5) - 60), "assembles onto tab", font=mono(23), fill=DIM, anchor="lm")

    zoom = 1.0 + 0.035 * ease_in_out(clamp(local / 20.0))
    img = zoom_about(img, zoom, cx=960, cy=540)
    img = apply_bloom(img, 170, 7, 0.42)
    return with_overlays(img, t, TAGS["product"])


# ===================================================================== CAD ===
def _dim_h(d, x1, x2, y, label, p):
    if p <= 0:
        return
    xm = lerp(x1, x2, ease_out(p))
    d.line([(x1, y), (xm, y)], fill=(150, 156, 166), width=2)
    d.line([(x1, y - 10), (x1, y + 10)], fill=(150, 156, 166), width=2)
    if p > 0.95:
        d.line([(x2, y - 10), (x2, y + 10)], fill=(150, 156, 166), width=2)
        d.text(((x1 + x2) / 2, y - 22), label, font=mono(28, True), fill=INK, anchor="mm")


def _dim_v(d, x, y1, y2, label, p, side=1):
    if p <= 0:
        return
    ym = lerp(y1, y2, ease_out(p))
    d.line([(x, y1), (x, ym)], fill=(150, 156, 166), width=2)
    d.line([(x - 10, y1), (x + 10, y1)], fill=(150, 156, 166), width=2)
    if p > 0.95:
        d.line([(x - 10, y2), (x + 10, y2)], fill=(150, 156, 166), width=2)
        d.text((x + 22 * side, (y1 + y2) / 2), label, font=mono(28, True), fill=INK, anchor=("lm" if side > 0 else "rm"))


def scene_cad(t: float) -> Image.Image:
    local = t - 48.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    header(d, 110, 128, "01 / CAD DESIGN", "PARAMETRIC B-REP", "mounting carrier · two boxes → one watertight solid")
    s, ox, oy = 17.0, 230.0, 770.0
    pts = [(ox + px * s, oy - py * s) for px, py in CARRIER_POLY]
    cp = ease_out(clamp((local - 0.2) / 1.5))
    if cp > 0.6:
        d.polygon(pts, fill=(18, 22, 28))
    _poly_partial(d, pts, cp, (240, 242, 246), 3)

    if local >= 4.6:
        ep = ease_out(clamp((local - 4.6) / 1.1))
        dx, dy = 54 * ep, -42 * ep
        back = [(x + dx, y + dy) for x, y in pts]
        if ep > 0.9:
            d.polygon(back, outline=(58, 64, 75))
            for i in range(len(pts)):
                d.line([pts[i], back[i]], fill=(86, 92, 102), width=2)
            d.line(back + [back[0]], fill=(110, 116, 126), width=2)
            d.text((back[1][0] + 12, back[1][1] + 26), "24 mm deep", font=mono(26), fill=DIM, anchor="lm")

    _dim_h(d, pts[0][0], pts[1][0], oy + 52, "50 mm", ramp(local, 1.7, 0.5))
    _dim_v(d, ox - 52, oy, pts[5][1], "4 mm", ramp(local, 2.4, 0.45), side=-1)
    _dim_v(d, pts[2][0] + 56, pts[2][1], pts[4][1], "14 mm", ramp(local, 3.1, 0.45), side=1)
    _dim_h(d, pts[4][0], pts[2][0], pts[2][1] - 42, "10 mm", ramp(local, 3.8, 0.45))

    if local >= 7.2:
        pul = 0.5 + 0.5 * math.sin((local - 7.2) * 4.0)
        col = mix((240, 242, 246), GREEN, 0.35 + 0.35 * pul)
        d.line([pts[2], pts[3], pts[4], pts[5]], fill=col, width=4)
        d.text((pts[4][0] - 22, pts[4][1] + 96), "load path → tab", font=mono(24), fill=DIM, anchor="rm")

    RX = 1240
    if local >= 1.5:
        stat_block(d, RX, 356, "SOLID VOLUME", "5,440 mm³", "two boxes · one closed solid", alpha=ease_out(ramp(local, 1.5, 0.3)), vsize=70)
    if local >= 2.7:
        stat_block(d, RX, 520, "TOPOLOGY", "1 solid · 1 shell", "re-opened and checked · 0 free edges", alpha=ease_out(ramp(local, 2.7, 0.3)), vsize=54)
    if local >= 3.7:
        stat_block(d, RX, 664, "EXPORT", "STEP + STL", "STL watertight · volume matches STEP", alpha=ease_out(ramp(local, 3.7, 0.3)), vsize=54)
    if local >= 5.2:
        stat_block(d, RX, 808, "B-REP REFERENCE", "19,775 mm³", "5 / 5 features · deliverable validation passed", alpha=ease_out(ramp(local, 5.2, 0.3)), vsize=54)
    if local >= 6.8:
        a = ease_out(ramp(local, 6.8, 0.3))
        d.text((RX, 946), "86 / 86 assertions", font=mono(32, True), fill=mix(BG, GREEN, a), anchor="lm")
    if local >= 8.0:
        a = ease_out(ramp(local, 8.0, 0.3))
        draw_check(d, RX + 16, 1010, 28, GREEN, width=6, progress=a)
        d.text((RX + 46, 1010), "PASS · watertight · STEP + STL verified", font=mono(27, True), fill=mix(BG, GREEN, a), anchor="lm")

    zoom = 1.0 + 0.04 * ease_in_out(clamp(local / 26.0))
    img = zoom_about(img, zoom, cx=960 + 10 * ease_in_out(clamp(local / 26.0)), cy=548)
    img = apply_bloom(img, 172, 7, 0.42)
    return with_overlays(img, t, TAGS["cad"])


# ===================================================================== DFA ===
def scene_dfa(t: float) -> Image.Image:
    local = t - 74.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    header(d, 110, 128, "02 / DFM + DFA", "RUNOUT · SWEPT DISASSEMBLY", "clearance · wall thickness · extraction path on one geometry")

    ha = ease_out(clamp((local - 0.5) / 0.9))
    if ha > 0.01:
        xoff = -60 * (1 - ha)
        d.rounded_rectangle((140 + xoff, 372, 1080 + xoff, 428), radius=10, fill=(28, 32, 39), outline=(96, 102, 112), width=2)
        d.rounded_rectangle((140 + xoff, 736, 1080 + xoff, 792), radius=10, fill=(28, 32, 39), outline=(96, 102, 112), width=2)
        for hx in range(170, 1060, 34):
            d.line([(hx + xoff, 380), (hx + 18 + xoff, 400)], fill=(56, 62, 72), width=2)
            d.line([(hx + xoff, 744), (hx + 18 + xoff, 764)], fill=(56, 62, 72), width=2)
        d.text((140 + xoff, 350), "housing", font=mono(24), fill=DIM, anchor="lm")

    if local >= 1.7:
        slide = ease_in_out(clamp((local - 3.0) / 6.0))
        px0 = 320 + 420 * slide
        py0, py1 = 500, 730
        for g in (0.25, 0.5, 0.75):
            gx = 320 + 420 * slide * g
            if slide > g + 0.02:
                d.rounded_rectangle((gx, py0, gx + 150, py1), radius=12, outline=(48, 54, 64), width=2)
        d.rounded_rectangle((px0, py0, px0 + 150, py1), radius=12, fill=(26, 30, 37), outline=(238, 241, 245), width=3)
        d.text((px0 + 75, (py0 + py1) / 2), "part", font=mono(26, True), fill=INK, anchor="mm")
        if slide > 0.02:
            d.line([(340, 846), (340 + 420 * slide, 846)], fill=(150, 156, 166), width=2)
            d.polygon([(340 + 420 * slide + 12, 846), (340 + 420 * slide - 6, 838), (340 + 420 * slide - 6, 854)], fill=(170, 176, 186))
            d.text((340, 878), f"travel {60 * slide:.0f} mm", font=mono(24), fill=DIM, anchor="lm")

        if local >= 4.0:
            ca = ease_out(clamp((local - 4.0) / 0.4))
            gx, gy = 600.0, 448.0
            d.ellipse((gx - 62, gy - 62, gx + 62, gy + 62), fill=(10, 12, 15), outline=mix(BG, (238, 241, 245), ca), width=3)
            d.line([(gx - 44, gy - 18), (gx + 44, gy - 18)], fill=(150, 156, 166), width=3)
            d.line([(gx - 44, gy + 18), (gx + 44, gy + 18)], fill=(238, 241, 245), width=3)
            d.line([(gx, gy - 40), (gx, gy + 40)], fill=mix(BG, GREEN, ca), width=3)
            d.polygon([(gx, gy - 46), (gx - 8, gy - 30), (gx + 8, gy - 30)], fill=mix(BG, GREEN, ca))
            d.polygon([(gx, gy + 46), (gx - 8, gy + 30), (gx + 8, gy + 30)], fill=mix(BG, GREEN, ca))
            d.text((gx + 82, gy - 10), "clearance", font=mono(24), fill=DIM, anchor="lm")
            d.text((gx + 82, gy + 20), "0.12 mm", font=mono(30, True), fill=mix(BG, INK, ca), anchor="lm")

        if local >= 5.4:
            wa = ease_out(clamp((local - 5.4) / 0.4))
            wx = px0 + 150
            d.line([(wx - 2, 540), (wx + 44, 540)], fill=mix(BG, GREEN, wa), width=3)
            d.line([(wx - 2, 690), (wx + 44, 690)], fill=mix(BG, GREEN, wa), width=3)
            d.line([(wx + 36, 540), (wx + 36, 690)], fill=mix(BG, GREEN, wa), width=2)
            d.text((wx + 58, 606), "wall", font=mono(24), fill=DIM, anchor="lm")
            d.text((wx + 58, 636), "1.50 mm", font=mono(30, True), fill=mix(BG, INK, wa), anchor="lm")

    RX = 1200
    if local >= 2.3:
        stat_block(d, RX, 356, "MIN CLEARANCE", "0.12 mm", "static pass", alpha=ease_out(ramp(local, 2.3, 0.3)), vsize=64)
    if local >= 3.3:
        stat_block(d, RX, 512, "THINNEST WALL", "1.50 mm", "wall pass · ≥ 1.2 mm gate", alpha=ease_out(ramp(local, 3.3, 0.3)), vsize=64)
    if local >= 9.2:
        stat_block(d, RX, 668, "CERTIFIED TRAVEL", "60 mm", "swept withdrawal · no collision", alpha=ease_out(ramp(local, 9.2, 0.3)), vsize=64)
    if local >= 9.7:
        stat_block(d, RX, 824, "CLASHES · VIOLATIONS", "0 · 0", "max overlap 0.0 mm³", vcol=GREEN, alpha=ease_out(ramp(local, 9.7, 0.3)), vsize=64)
    if local >= 11.6:
        a = ease_out(ramp(local, 11.6, 0.3))
        draw_check(d, RX + 16, 1010, 28, GREEN, width=6, progress=a)
        d.text((RX + 46, 1010), "disassembly pass · 44 / 44 assertions", font=mono(27, True), fill=mix(BG, GREEN, a), anchor="lm")

    zoom = 1.0 + 0.035 * ease_in_out(clamp(local / 22.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    img = apply_bloom(img, 172, 7, 0.42)
    return with_overlays(img, t, TAGS["dfa"])


# ===================================================================== PCB ===
PBX, PBY, PSCALE = R.PBX, R.PBY, R.PSCALE
mmx, mmy = R.mmx, R.mmy

PCB_T = dict(
    schematic_end=6.7,
    place=6.7,
    route=(10.4, 19.6),
    drc=(19.9, 20.5), drc_ok=20.75,
    bridge_in=23.4, short_hit=24.1, bridge_out=27.0, recovered=27.5,
    cut_in=28.4, cut_hit=29.2, cut_restore=32.2, cut_ok=32.7,
    coupling=33.8, verdict=35.8,
)

RATS = [
    ("IN_A", (5, 7), (11, 7)),
    ("OUT_A", (13, 7), (19, 8)),
    ("OUT_A", (19, 8), (27, 7)),
    ("GND", (5, 12), (21, 8)),
    ("GND", (21, 8), (21, 16)),
    ("GND", (21, 16), (27, 12)),
    ("IN_B", (5, 17), (11, 17)),
    ("OUT_B", (13, 17), (19, 16)),
    ("OUT_B", (19, 16), (27, 17)),
]
OPEN_SEQ = [9, 7, 5, 4, 2, 0]


def _dashed_line(d, p0, p1, color, width=2, dash=10, gap=8, offset=0.0):
    L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    if L <= 1:
        return
    ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
    pos = -offset % (dash + gap)
    while pos < L:
        a = max(0.0, pos)
        b = min(L, pos + dash)
        if b > a:
            d.line([(p0[0] + ux * a, p0[1] + uy * a), (p0[0] + ux * b, p0[1] + uy * b)], fill=color, width=width)
        pos += dash + gap


def _draw_channel(d, y, prog, local, tag):
    col = (238, 241, 245)
    reveal = 230 + 690 * prog

    def on(x):
        return reveal >= x

    if on(230):
        d.ellipse((218, y - 12, 242, y + 12), outline=col, width=3)
        d.text((230, y - 36), f"IN_{tag}", font=mono(26, True), fill=INK, anchor="mm")
    if on(260):
        d.line([(242, y), (min(360, reveal), y)], fill=col, width=3)
    if on(482):
        zz = [(360, y), (370, y), (378, y - 18), (394, y + 18), (410, y - 18), (426, y + 18), (442, y - 18), (458, y + 18), (466, y), (482, y)]
        d.line(zz, fill=col, width=3, joint="curve")
        d.text((421, y - 42), f"R{1 if tag == 'A' else 2}", font=mono(27, True), fill=INK, anchor="mm")
        d.text((421, y + 46), "1 kΩ", font=mono(26), fill=DIM, anchor="mm")
    if on(540):
        d.line([(482, y), (min(700, reveal), y)], fill=col, width=3)
    if on(700):
        d.ellipse((690, y - 10, 710, y + 10), fill=col)
    if on(786):
        d.line([(700, y + 10), (700, y + 86)], fill=col, width=3)
        d.line([(664, y + 86), (736, y + 86)], fill=col, width=5)
    if on(804):
        d.line([(664, y + 106), (736, y + 106)], fill=col, width=5)
        d.line([(700, y + 106), (700, y + 144)], fill=col, width=3)
        d.line([(672, y + 144), (728, y + 144)], fill=col, width=3)
        d.line([(684, y + 156), (716, y + 156)], fill=col, width=3)
        d.line([(694, y + 168), (706, y + 168)], fill=col, width=3)
        d.text((752, y + 86), f"C{1 if tag == 'A' else 2}", font=mono(27, True), fill=INK, anchor="lm")
        d.text((752, y + 120), "100 nF", font=mono(26), fill=DIM, anchor="lm")
    if on(800):
        d.line([(700, y), (min(920, reveal), y)], fill=col, width=3)
    if on(920):
        d.ellipse((908, y - 12, 932, y + 12), outline=col, width=3)
        d.text((920, y - 36), f"OUT_{tag}", font=mono(26, True), fill=INK, anchor="mm")
        for k in range(3):
            p = ((local * 0.42 + k * 0.33 + (0.5 if tag == "B" else 0.0)) % 1.0)
            px = 230 + p * 690
            d.ellipse((px - 6, y - 6, px + 6, y + 6), fill=GREEN)


def scene_pcb(t: float) -> Image.Image:
    local = t - 96.3
    segs, fps = R.pcb_data()
    n_seg = len(segs)
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    bl, bt, br, bb = PBX, PBY, PBX + 32 * PSCALE, PBY + 24 * PSCALE
    RX = 1120

    if local < PCB_T["schematic_end"] + 0.35:
        sa = 1.0 - ease_in_out(clamp((local - PCB_T["schematic_end"]) / 0.30))
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(layer)
        dd.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, fill=(10, 12, 15, 255), outline=(48, 54, 64, 255), width=2)
        pA = ease_in_out(clamp((local - 0.35) / 2.4))
        pB = ease_in_out(clamp((local - 1.35) / 2.4))
        _draw_channel(dd, 430, pA, local, "A")
        _draw_channel(dd, 700, pB, local, "B")
        if local >= 3.6:
            fa = ease_out(clamp((local - 3.6) / 0.4))
            dd.text((bl + 448, 868), "fc = 1 / (2πRC) = 1.59 kHz", font=mono(34, True), fill=mix((10, 12, 15), GREEN, fa), anchor="mm")
        layer = R.scale_alpha(layer, sa)
        img.paste(layer, (0, 0), layer)
        d = ImageDraw.Draw(img)

        hdr = ease_out(clamp(local / 0.55))
        d.text((RX, 248), "03 / ECAD", font=mono(25), fill=DIM, anchor="lm")
        d.text((RX, 304 + 24 * (1 - hdr)), "DUAL-CHANNEL RC FILTER", font=sans(50, bold=True), fill=INK, anchor="lm")
        d.text((RX, 352 + 16 * (1 - hdr)), "two passive channels · one shared ground", font=mono(23), fill=DIM, anchor="lm")
        if local >= 2.0:
            a = ease_out(clamp((local - 2.0) / 0.35))
            d.text((RX, 448), "IDEAL UNLOADED CUTOFF", font=mono(23), fill=DIM, anchor="lm")
            d.text((RX, 518), "1.59 kHz", font=mono(86, True), fill=mix(BG, INK, a), anchor="lm")
        for i, txt in enumerate(["1 kΩ series · 100 nF shunt", "ports IN_A / OUT_A / IN_B / OUT_B", "32 × 24 mm board · 6 footprints", "5 nets · 18 track segments"]):
            if local >= 3.0 + 0.4 * i:
                a = ease_out(clamp((local - 3.0 - 0.4 * i) / 0.3))
                draw_check(d, RX + 14, 640 + 46 * i, 22, mix(BG, GREEN, a), width=5, progress=a)
                d.text((RX + 40, 640 + 46 * i), txt, font=mono(26), fill=mix(BG, (210, 215, 222), a), anchor="lm")

    if local >= PCB_T["place"] - 0.05:
        d.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, fill=(10, 12, 15), outline=(24, 28, 34), width=2)
        for i in range(1, 32):
            if i % 2 == 0:
                d.line([(mmx(i), bt), (mmx(i), bb)], fill=(17, 20, 25), width=1)
        for j in range(1, 24):
            if j % 2 == 0:
                d.line([(bl, mmy(j)), (br, mmy(j))], fill=(17, 20, 25), width=1)
        edge_flash = math.exp(-(local - PCB_T["drc_ok"]) * 5.0) if local >= PCB_T["drc_ok"] else 0.0
        edge_col = mix((235, 238, 242), GREEN, 0.6 * edge_flash)
        R.draw_partial_rect(d, (bl, bt, br, bb), ease_out(clamp((local - PCB_T["place"]) / 0.55)), edge_col, 3)

        rs, re_ = PCB_T["route"]
        ts = [rs + (re_ - rs - 0.2) * k / n_seg for k in range(n_seg)]
        net_done = {}
        for k, s in enumerate(segs):
            net_done[s["net"]] = max(net_done.get(s["net"], 0.0), ts[k] + 0.2)
        done_nets = sum(1 for net, td in net_done.items() if local >= td)

        for i, fp in enumerate(fps):
            t_pop = PCB_T["place"] + 0.35 + 0.13 * i
            if local < t_pop:
                continue
            p = clamp((local - t_pop) / 0.18)
            sc = 0.55 + 0.45 * ease_out_back(p)
            cx, cy = mmx(fp["fx"]), mmy(fp["fy"])
            if fp["name"] in ("R0805", "C0805"):
                cw, chh = 3.5 * PSCALE * sc, 2.04 * PSCALE * sc
            else:
                cw, chh = 3.4 * PSCALE * sc, 12.2 * PSCALE * sc
            d.rounded_rectangle((cx - cw / 2, cy - chh / 2, cx + cw / 2, cy + chh / 2), radius=8, fill=(22, 25, 31), outline=(62, 68, 79), width=2)
            for pad in fp["pads"]:
                px, py = cx + pad["dx"] * PSCALE * sc, cy + pad["dy"] * PSCALE * sc
                pw, ph = pad["w"] * PSCALE * sc, pad["h"] * PSCALE * sc
                done = local >= net_done.get(pad["net"], 99.0)
                if done:
                    flash = math.exp(-max(0.0, local - net_done[pad["net"]]) * 4.0)
                    col = mix((64, 224, 148), (235, 255, 246), flash)
                else:
                    col = (62, 69, 80)
                d.rounded_rectangle((px - pw / 2, py - ph / 2, px + pw / 2, py + ph / 2), radius=5, fill=col)
            ref_pos = {"R1": (12, 5.15), "R2": (12, 18.9), "C1": (20, 6.25), "C2": (20, 17.8), "J1": (2.35, 12), "J2": (29.65, 12)}[fp["ref"]]
            d.text((mmx(ref_pos[0]), mmy(ref_pos[1])), fp["ref"], font=mono(20, True), fill=(140, 147, 158), anchor="mm")

        rat_alpha = clamp((local - (PCB_T["place"] + 1.5)) / 0.7) * (1.0 - clamp((local - rs) / 0.4))
        if rat_alpha > 0.02:
            for net, p0, p1 in RATS:
                if local >= net_done.get(net, 99.0):
                    continue
                _dashed_line(d, (mmx(p0[0]), mmy(p0[1])), (mmx(p1[0]), mmy(p1[1])), mix((10, 12, 15), (150, 157, 168), rat_alpha), width=2, dash=9, gap=8, offset=(local * 26) % 17)
            d.text((bl + 16, bt + 24), "ratsnest · 9 open items", font=mono(23), fill=mix((10, 12, 15), (160, 166, 176), rat_alpha), anchor="lm")

        cut = next(k for k, s in enumerate(segs) if s["net"] == "OUT_A" and abs(s["x1"] - 20) < 1e-6 and abs(s["y1"] - 7) < 1e-6 and abs(s["x2"] - 27) < 1e-6)
        cut_frac = 0.0
        if PCB_T["cut_in"] <= local < PCB_T["cut_restore"] + 0.25:
            cut_frac = ease_out(clamp((local - PCB_T["cut_in"]) / 0.35)) * (1.0 - ease_out(clamp((local - PCB_T["cut_restore"]) / 0.25)))

        for k, s in enumerate(segs):
            if local < ts[k]:
                continue
            frac = ease_out(clamp((local - ts[k]) / 0.2))
            x1, y1, x2, y2 = mmx(s["x1"]), mmy(s["y1"]), mmx(s["x2"]), mmy(s["y2"])
            if k == cut and cut_frac > 0.01:
                rp = 1.0 - cut_frac
                if rp > 0.01:
                    d.line([(x1, y1), (x1 + (x2 - x1) * rp, y1 + (y2 - y1) * rp)], fill=(246, 247, 249), width=8)
                gx0, gx1 = x1 + (x2 - x1) * rp, x2
                _dashed_line(d, (gx0, y1), (gx1, y2), mix((30, 20, 22), RED, cut_frac), width=5, dash=12, gap=9, offset=(local * 20) % 21)
                if cut_frac > 0.7:
                    mx_, my_ = (gx0 + gx1) / 2, y1
                    d.line([(mx_ - 12, my_ - 12), (mx_ + 12, my_ + 12)], fill=RED, width=5)
                    d.line([(mx_ + 12, my_ - 12), (mx_ - 12, my_ + 12)], fill=RED, width=5)
                continue
            hx, hy = x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac
            w = 8
            d.line([(x1, y1), (hx, hy)], fill=(246, 247, 249), width=w)
            d.ellipse((x1 - w / 2, y1 - w / 2, x1 + w / 2, y1 + w / 2), fill=(246, 247, 249))
            d.ellipse((hx - w / 2, hy - w / 2, hx + w / 2, hy + w / 2), fill=(246, 247, 249))
            if frac < 1.0:
                d.ellipse((hx - 8, hy - 8, hx + 8, hy + 8), fill=(200, 255, 228))

        ds, de = PCB_T["drc"]
        if ds <= local <= de + 0.1:
            p = clamp((local - ds) / (de - ds))
            sx = bl + p * (br - bl)
            for k in range(1, 14):
                a = (1 - k / 14.0) ** 2
                d.line([(sx - k * 5, bt - 8), (sx - k * 5, bb + 8)], fill=mix((10, 12, 15), (120, 255, 200), 0.42 * a), width=4)
            d.line([(sx, bt - 10), (sx, bb + 10)], fill=(170, 255, 220), width=4)
            d.ellipse((sx - 7, bt - 16, sx + 7, bt - 2), fill=(210, 255, 236))
            d.ellipse((sx - 7, bb + 2, sx + 7, bb + 16), fill=(210, 255, 236))

        if PCB_T["bridge_in"] <= local <= PCB_T["bridge_out"] + 0.25:
            if local < PCB_T["short_hit"]:
                fb = ease_out(clamp((local - PCB_T["bridge_in"]) / 0.3))
            elif local < PCB_T["bridge_out"]:
                fb = 1.0
            else:
                fb = 1.0 - ease_in_out(clamp((local - PCB_T["bridge_out"]) / 0.25))
            bx1, by1 = mmx(5.0), mmy(7.0)
            bx2, by2 = bx1, by1 + (mmy(12.0) - by1) * fb
            d.line([(bx1, by1), (bx2, by2)], fill=RED, width=9)
            d.ellipse((bx2 - 8, by2 - 8, bx2 + 8, by2 + 8), fill=(255, 190, 190))
            if fb > 0.02 and local >= PCB_T["short_hit"]:
                mx_, my_ = bx1, (by1 + mmy(12.0)) / 2
                rr = 24 * (1.0 + 0.12 * math.sin((local - PCB_T["short_hit"]) * 28))
                d.ellipse((mx_ - rr, my_ - rr, mx_ + rr, my_ + rr), outline=RED, width=4)
                d.line([(mx_ - 9, my_ - 9), (mx_ + 9, my_ + 9)], fill=RED, width=4)
                d.line([(mx_ + 9, my_ - 9), (mx_ - 9, my_ + 9)], fill=RED, width=4)
            if local >= PCB_T["short_hit"]:
                wash = 0.20 * math.exp(-(local - PCB_T["short_hit"]) * 7.0)
                if wash > 0.01:
                    d.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, outline=mix((24, 28, 34), RED, wash * 3.0), width=4)
        if PCB_T["cut_hit"] <= local < PCB_T["cut_restore"]:
            wash = 0.20 * math.exp(-(local - PCB_T["cut_hit"]) * 7.0)
            if wash > 0.01:
                d.rounded_rectangle((bl - 16, bt - 16, br + 16, bb + 16), radius=20, outline=mix((24, 28, 34), RED, wash * 3.0), width=4)

        pill_txt, pill_col = None, GREEN
        if local >= PCB_T["drc_ok"]:
            if PCB_T["short_hit"] <= local < PCB_T["recovered"]:
                pill_txt, pill_col = "copper bridge → short caught · rejected", RED
            elif PCB_T["cut_hit"] <= local < PCB_T["cut_ok"]:
                pill_txt, pill_col = "removed copper → 2 opens detected", RED
            elif local >= PCB_T["verdict"]:
                pill_txt, pill_col = "routed · 0 opens · 0 violations · faults caught", GREEN
            else:
                pill_txt, pill_col = "routed · 0 opens · 0 violations", GREEN
        if pill_txt:
            fnt = mono(25, True)
            tw = d.textlength(pill_txt, font=fnt)
            pw = tw + 92
            px0 = PBX + 448 - pw / 2
            py = bb + 44
            d.rounded_rectangle((px0, py - 25, px0 + pw, py + 25), radius=25, fill=mix((10, 12, 15), pill_col, 0.14), outline=pill_col, width=2)
            if pill_col == GREEN:
                draw_check(d, px0 + 34, py, 22, pill_col, width=5, progress=clamp((local - PCB_T["drc_ok"] - 0.05) / 0.15))
            else:
                d.line([(px0 + 24, py - 9), (px0 + 42, py + 9)], fill=pill_col, width=5)
                d.line([(px0 + 42, py - 9), (px0 + 24, py + 9)], fill=pill_col, width=5)
            d.text((px0 + 62, py), pill_txt, font=fnt, fill=pill_col, anchor="lm")

        if local >= PCB_T["coupling"]:
            a = ease_out(clamp((local - PCB_T["coupling"]) / 0.35))
            strip = "15 footprints · 16 nets · 15.889 W → thermal   |   PCB audit 0 violations · 0 opens"
            d.text((PBX + 448, bb + 102), strip, font=mono(24), fill=mix(BG, (196, 202, 212), a), anchor="mm")

        hdr = ease_out(clamp((local - PCB_T["place"] + 0.3) / 0.55))
        d.text((RX, 248), "03 / ECAD", font=mono(25), fill=DIM, anchor="lm")
        d.text((RX, 304 + 22 * (1 - hdr)), "DUAL-CHANNEL RC FILTER", font=sans(50, bold=True), fill=INK, anchor="lm")
        d.text((RX, 352 + 14 * (1 - hdr)), "two passive channels · 1 kΩ + 100 nF · fc 1.59 kHz", font=mono(22), fill=DIM, anchor="lm")

        if local < PCB_T["cut_in"]:
            opens = 9 if local < ts[0] else (0 if local >= re_ else OPEN_SEQ[done_nets])
            aval, acol, alabel, asub = f"{opens}", (GREEN if opens == 0 and local >= re_ else INK), "OPEN NETS", ("before route → after route" if opens == 0 else ("ratsnest before route" if local < ts[0] else "routing…"))
        elif local < PCB_T["cut_restore"]:
            aval, acol, alabel, asub = "2", RED, "OPEN NETS", "removed output trace → 2 opens"
        else:
            aval, acol, alabel, asub = "0", GREEN, "OPEN NETS", "restored · back to 0 opens"
        pop = 0.0
        for chg in (ts[0], re_, PCB_T["cut_hit"], PCB_T["cut_ok"]):
            if local >= chg:
                pop = max(pop, math.exp(-(local - chg) * 12.0))
        d.text((RX, 440), alabel, font=mono(23), fill=(acol if acol == RED else DIM), anchor="lm")
        d.text((RX, 502), aval, font=mono(int(96 + 8 * pop), True), fill=acol, anchor="lm")
        d.text((RX + 84, 524), asub, font=mono(23), fill=DIM, anchor="lm")

        drawn = sum(1 for k in range(n_seg) if local >= ts[k])
        d.text((RX, 612), "TRACK SEGMENTS", font=mono(23), fill=DIM, anchor="lm")
        d.text((RX, 674), f"{drawn}", font=mono(96, True), fill=INK, anchor="lm")
        d.text((RX + 140, 696), "32 × 24 mm · 6 footprints · 5 nets", font=mono(23), fill=DIM, anchor="lm")

        if PCB_T["short_hit"] <= local < PCB_T["recovered"]:
            cval, ccol, clabel, csub = "3", RED, "COPPER BRIDGE", "short detected · rejected"
        elif PCB_T["cut_hit"] <= local < PCB_T["cut_ok"]:
            cval, ccol, clabel, csub = "2", RED, "MISSING COPPER", "opens detected · rejected"
        elif local >= PCB_T["drc_ok"]:
            cval, ccol, clabel, csub = "0", GREEN, "DRC VIOLATIONS", "routed board · clean"
        elif local >= ds:
            cval, ccol, clabel, csub = "…", INK, "DRC VIOLATIONS", "sweeping board"
        else:
            cval, ccol, clabel, csub = "—", FAINT, "DRC VIOLATIONS", "awaiting route"
        d.text((RX, 790), clabel, font=mono(23), fill=(ccol if ccol in (RED, GREEN) else DIM), anchor="lm")
        popc = 0.0
        for chg in (PCB_T["drc_ok"], PCB_T["short_hit"], PCB_T["recovered"], PCB_T["cut_hit"], PCB_T["cut_ok"]):
            if local >= chg:
                popc = max(popc, math.exp(-(local - chg) * 12.0))
        d.text((RX, 852), cval, font=mono(int(96 + 10 * popc), True), fill=ccol, anchor="lm")
        d.text((RX + 110, 874), csub, font=mono(23), fill=DIM, anchor="lm")

    zoom = 1.0 + 0.03 * ease_in_out(clamp(local / 46.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    for hit in (PCB_T["short_hit"], PCB_T["cut_hit"]):
        if hit <= local < hit + 0.45:
            dt = local - hit
            sh = int(round(9 * math.exp(-dt * 16) * math.sin(dt * 95)))
            arr = np.asarray(img)
            arr = np.roll(arr, sh, axis=1)
            arr[: max(0, sh), :, :] = 8
            arr[H - max(0, -sh):, :, :] = 8
            img = Image.fromarray(arr)
    img = apply_bloom(img, 168, 8, 0.5)
    return with_overlays(img, t, TAGS["pcb"])


# ===================================================================== FEA ===
def _fea_deflect(local, tl):
    if local < tl:
        return 0.0
    tau = local - tl
    return 1.0 - math.exp(-tau * 7.5) * math.cos(tau * 11.0)


def scene_fea(t: float) -> Image.Image:
    local = t - 142.3
    tl = 3.8
    st = R.fea_study()
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    delta = 44.0 * _fea_deflect(local, tl)
    base = np.asarray(img, dtype=np.float32).copy()
    reg = R.fea_static()
    l, tt, r, b = reg["box"]
    rw, rh = reg["rw"], reg["rh"]
    if local < 1.9:
        vism = np.zeros((rh, rw), dtype=np.float32)
    elif local >= 3.0:
        vism = np.ones((rh, rw), dtype=np.float32)
    else:
        p = ease_in_out((local - 1.9) / 1.1)
        scan_x = 50.0 * (1.0 - p)
        vism = np.clip((reg["Xmm"] - (scan_x - 1.6)) / 3.2, 0.0, 1.0)
        vism = vism * vism * (3 - 2 * vism)
    region = reg["dark"][None, None, :] * (1 - vism[..., None]) + reg["fringe"] * vism[..., None]
    region = region * reg["mask"][..., None] + base[tt:b, l:r] * (1 - reg["mask"][..., None])
    if delta > 0.05:
        cols_mm = (np.arange(l, r, dtype=np.float32) - R.FOX) / R.FS
        shift = np.round(delta * np.clip((cols_mm - 6.0) / 44.0, 0, 1) ** 2).astype(np.int32)
        rows = np.arange(rh)[:, None]
        idx = np.clip(rows - shift[None, :], 0, rh - 1)
        region = np.take_along_axis(region, idx[..., None], axis=0)
    base[tt:b, l:r] = region
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)

    def P(mx, my):
        return (R.fx(mx), R.fy(my) + delta * R.fea_w(mx))

    mr = ease_in_out(clamp((local - 0.4) / 1.5))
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
    for my in (0.0, 4.0, 7.5, 11.0, 14.5, 18.0):
        x0 = 0.0 if my <= 4.0 else 40.0
        seg_mesh((x0, my), (50.0, my), gcol)
    for mx in range(0, 51, 4):
        y1 = 4.0 if mx < 40 else 18.0
        seg_mesh((float(mx), 0.0), (float(mx), y1), gcol)
    for mx in range(0, 48, 4):
        seg_mesh((float(mx), 0.0), (float(mx + 4), 4.0), gcol2)
    for mx in (40.0, 45.0):
        for my in (4.0, 7.5, 11.0, 14.5):
            seg_mesh((mx, my), (mx + 5.0, my + 3.5), gcol2)
    if delta > 2.0:
        d.line([(R.fx(px), R.fy(py)) for px, py in R.FEA_POLY] + [(R.fx(R.FEA_POLY[0][0]), R.fy(R.FEA_POLY[0][1]))], fill=(96, 102, 112), width=2)
    d.line([P(*p) for p in R.FEA_POLY] + [P(*R.FEA_POLY[0])], fill=(240, 242, 246), width=3, joint="curve")
    d.line([(R.FOX, 336), (R.FOX, 846)], fill=(232, 235, 240), width=4)
    for yy_ in range(346, 840, 34):
        d.line([(R.FOX, yy_), (R.FOX - 24, yy_ + 24)], fill=(104, 110, 120), width=2)
    d.text((R.FOX - 38, 330), "FIXED", font=mono(22), fill=DIM, anchor="rm")

    if local >= tl - 0.7:
        ap = ease_out(clamp((local - (tl - 0.7)) / 0.25))
        tipx = R.fx(45.0)
        tipy = R.fy(18.0) + delta * R.fea_w(45.0)
        wob = 6.0 * math.sin((local - tl) * 14.0) * math.exp(-(local - tl) * 2.2) if local >= tl else 0.0
        y_end = tipy - 10.0 + wob
        y_start = y_end - 232.0 - 70.0 * (1 - ap)
        d.line([(tipx, y_start), (tipx, y_end - 22)], fill=(245, 247, 250), width=7)
        d.polygon([(tipx - 22, y_end - 30), (tipx + 22, y_end - 30), (tipx, y_end + 4)], fill=(245, 247, 250))
        d.text((tipx + 36, y_start + 26), "30 N", font=mono(48, True), fill=INK, anchor="lm")
        d.text((tipx + 36, y_start - 10), "APPLIED LOAD", font=mono(21), fill=DIM, anchor="lm")

    # spring-back inset (bottom-left)
    if local >= tl:
        ix0, ix1, iy0, iy1 = 130.0, 760.0, 900.0, 1006.0
        d.text((110, 884), "SPRING-BACK · tip response z / z∞", font=mono(21), fill=DIM, anchor="lm")
        d.line([(ix0 - 8, iy1), (ix1 + 10, iy1)], fill=(52, 58, 68), width=2)
        d.line([(ix0 - 8, iy1), (ix0 - 8, iy0 - 6)], fill=(52, 58, 68), width=2)
        tmax = min(max(0.0, local - tl), 5.0)
        n = max(2, int(120 * tmax / 5.0))
        pts = []
        for i in range(n + 1):
            tau = tmax * i / n
            val = 1.0 - math.exp(-tau * 7.5) * math.cos(tau * 11.0)
            pts.append((ix0 + (tau / 5.0) * (ix1 - ix0), iy1 - 10 - (val / 1.45) * (iy1 - iy0 - 14)))
        d.line(pts, fill=(244, 246, 249), width=3)
        ex, ey = pts[-1]
        d.ellipse((ex - 6, ey - 6, ex + 6, ey + 6), fill=GREEN)

    RX = 1350
    hdr = ease_out(clamp(local / 0.55))
    d.text((RX, 248), "04 / STRUCTURAL FEA", font=mono(25), fill=DIM, anchor="lm")
    d.text((RX, 302 + 24 * (1 - hdr)), "MOUNTING TAB", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((RX, 356 + 16 * (1 - hdr)), "cantilever bracket · static tip load", font=mono(25), fill=DIM, anchor="lm")

    def metric(t0, value, label, vy):
        if local < t0:
            return
        a = ease_out(clamp((local - t0) / 0.25))
        dy = int(round(18 * (1 - a)))
        d.text((RX, vy - 38 + dy), label, font=mono(22), fill=DIM, anchor="lm")
        d.text((RX, vy + dy), value, font=mono(74, True), fill=INK, anchor="lm")

    metric(1.5, f"{int(st['tetrahedra']):,}", f"TETRAHEDRA · {int(st['coarse']['tetrahedra']):,} → {int(st['tetrahedra']):,}", 466)
    metric(tl + 0.1, f"{st['reaction_n']:.1f} N", "REACTION · EQUALS APPLIED LOAD", 610)
    metric(tl + 0.5, f"{st['tip_mm']:.3f} mm", f"TIP DEFLECTION · ×{44.0 / (st['tip_mm'] * R.FS):.0f} DRAWN", 754)

    if local >= 4.8:
        a = ease_out(clamp((local - 4.8) / 0.6))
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

    if local >= 6.8:
        a = ease_out(clamp((local - 6.8) / 0.25))
        draw_check(d, RX + 14, 1018, 24, GREEN, width=5, progress=a)
        d.text((RX + 38, 1018), f"equilibrium · residual {st['free_residual_n']:.1e} N", font=mono(25, True), fill=GREEN, anchor="lm")

    zoom = 1.0 + 0.04 * ease_in_out(clamp(local / 22.0))
    img = zoom_about(img, zoom, cx=968, cy=548)
    img = apply_bloom(img, 175, 8, 0.42)
    return with_overlays(img, t, TAGS["fea"])


# ================================================================= THERMAL ===
def scene_thermal(t: float) -> Image.Image:
    local = t - 164.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    header(d, 110, 128, "05 / THERMAL", "ELECTRONICS COOLING", "reference electronics build · 15.889 W heat load · 14-fin duct")
    tj = 52.92 * ease_out(clamp((local - 2.2) / 2.0))
    gci_a = ease_in_out(clamp((local - 12.2) / 0.6))

    if gci_a < 0.999:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(layer)
        # base plate strips
        bp = ease_out(clamp((local - 0.3) / 0.9))
        x_end = 160 + 960 * bp
        for i in range(60):
            x0 = 160 + i * 16
            if x0 + 16 > x_end:
                break
            h = clamp(1.0 - i / 50.0) ** 1.25
            col = mix((62, 68, 78), (246, 248, 250), 0.22 + 0.78 * h)
            dd.rectangle((x0, 640, x0 + 16, 684), fill=col + (255,))
        # fins grow
        for i in range(14):
            p = ease_out(clamp((local - 0.6 - 0.055 * i) / 0.55))
            if p <= 0:
                continue
            fh = 160 * p
            h = clamp(1.0 - i / 15.0)
            col = mix((62, 68, 78), (244, 246, 250), 0.25 + 0.75 * h)
            fx_ = 200 + i * 64
            dd.rounded_rectangle((fx_, 640 - fh, fx_ + 16, 640), radius=4, fill=col + (255,))
        # heat particles
        if local >= 1.6:
            for k in range(44):
                if k % 2 == 0:
                    fi = k % 14
                    ph = (local * 0.55 + k * 0.137) % 1.0
                    px = 200 + fi * 64 + 8
                    py = 636 - 150 * ph
                    a = math.sin(math.pi * ph)
                    dd.ellipse((px - 4, py - 4, px + 4, py + 4), fill=(255, 255, 255, int(230 * a)))
                else:
                    px = 160 + ((local * 170 + k * 97) % 960)
                    dd.ellipse((px - 3, 660, px + 3, 666), fill=(255, 255, 255, 210))
        # mosfet
        if local >= 1.0:
            dd.rounded_rectangle((160, 604, 240, 640), radius=6, fill=(252, 253, 255, 255))
            dd.text((160, 588), "MOSFET · heat source", font=mono(22), fill=DIM + (255,), anchor="lm")
        # thermometer
        dd.rectangle((1142, 420, 1158, 700), fill=(14, 17, 21, 255), outline=(96, 102, 112, 255), width=2)
        fill_h = (tj / 80.0) * 280
        col_t = GREEN if tj >= 52.9 else (240, 242, 246, 255)
        if fill_h > 1:
            dd.rectangle((1145, 700 - fill_h, 1155, 697), fill=(col_t if len(col_t) == 4 else col_t + (255,)))
        ylim = 700 - (55.0 / 80.0) * 280
        for xs in range(1120, 1182, 10):
            dd.line([(xs, ylim), (xs + 4, ylim)], fill=(255, 196, 110, 230), width=3)
        dd.text((1132, ylim), "55 °C gate", font=mono(21), fill=(220, 190, 140, 255), anchor="rm")
        dd.text((1150, 396), f"Tj {tj:.2f} °C", font=mono(30, True), fill=(GREEN if tj >= 52.9 else INK) + (255,), anchor="mm")

        # candidate bars
        if local >= 3.4:
            bp2 = ease_out(clamp((local - 3.4) / 2.2))
            dd.text((160, 780), "TWO CANDIDATES · 55 °C THERMAL GATE", font=mono(23), fill=DIM + (255,), anchor="lm")
            dd.text((160, 820), "run_001", font=mono(25, True), fill=INK + (255,), anchor="lm")
            dd.text((160, 870), "run_002", font=mono(25, True), fill=INK + (255,), anchor="lm")
            l1 = 96.94 * 7.84 * bp2
            l2 = 52.92 * 7.84 * bp2
            dd.rounded_rectangle((330, 808, 330 + l1, 832), radius=6, fill=RED + (255,))
            dd.rounded_rectangle((330, 858, 330 + l2, 882), radius=6, fill=GREEN + (255,))
            dd.text((330 + l1 + 14, 820), f"{96.94 * bp2:.2f} °C", font=mono(28, True), fill=RED + (255,), anchor="lm")
            dd.text((330 + l2 + 14, 870), f"{52.92 * bp2:.2f} °C", font=mono(28, True), fill=GREEN + (255,), anchor="lm")
            xl = 330 + 55 * 7.84
            for yy_ in range(796, 900, 12):
                dd.line([(xl, yy_), (xl, yy_ + 6)], fill=(255, 196, 110, 230), width=2)
            if local >= 6.0:
                dd.text((160, 932), "run_001 fails the gate · run_002 clears it with headroom", font=mono(24), fill=DIM + (255,), anchor="lm")

        # 1.5x probe
        if local >= 8.0:
            pa = ease_out(clamp((local - 8.0) / 0.4))
            pxx = lerp(760.0, 520.0, ease_in_out(clamp((local - 8.0) / 1.6)))
            dd.line([(pxx, 548), (pxx, 634)], fill=(238, 241, 245, 255), width=4)
            dd.ellipse((pxx - 9, 626, pxx + 9, 644), fill=GREEN + (255,))
            dd.text((520, 528), "1.5× heat probe", font=mono(23), fill=DIM + (255,), anchor="lm")
            dd.text((520, 568), "66.87 °C", font=mono(42, True), fill=(240, 242, 246, 255), anchor="lm")
        layer = R.scale_alpha(layer, 1.0 - gci_a)
        img.paste(layer, (0, 0), layer)
        d = ImageDraw.Draw(img)

    if gci_a > 0.002:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(layer)
        dd.text((160, 372), "MESH INDEPENDENCE · GCI", font=mono(28), fill=DIM + (255,), anchor="lm")
        dd.text((160, 484), "0.082%", font=mono(118, True), fill=GREEN + (255,), anchor="lm")
        dd.text((160, 562), "fine-grid GCI · observed order p = 2.0 · converged", font=mono(28), fill=(205, 210, 218, 255), anchor="lm")
        chips = [("126 DOFs", 13.4), ("238 DOFs", 14.0), ("462 DOFs", 14.6)]
        for i, (txt, t0) in enumerate(chips):
            if local < t0:
                continue
            a = ease_out(clamp((local - t0) / 0.3))
            cx = 160 + i * 228
            dd.rounded_rectangle((cx, 652 + 10 * (1 - a), cx + 184, 716 + 10 * (1 - a)), radius=14, fill=(18, 22, 28, int(255 * a)), outline=(120, 127, 138, int(255 * a)), width=2)
            dd.text((cx + 92, 684 + 10 * (1 - a)), txt, font=mono(27, True), fill=INK + (int(255 * a),), anchor="mm")
            if i < 2:
                dd.text((cx + 204, 684), "→", font=mono(28), fill=DIM + (int(255 * a),), anchor="mm")
        if local >= 15.2:
            a = ease_out(clamp((local - 15.2) / 0.3))
            dd.text((842, 684), "→", font=mono(28), fill=DIM + (int(255 * a),), anchor="mm")
            dd.rounded_rectangle((880, 652, 1180, 716), radius=14, fill=(16, 34, 27, int(255 * a)), outline=GREEN + (int(255 * a),), width=2)
            dd.text((1030, 684), "Richardson 52.882 °C", font=mono(25, True), fill=GREEN + (int(255 * a),), anchor="mm")
        if local >= 16.0:
            a = ease_out(clamp((local - 16.0) / 0.3))
            dd.text((160, 800), "43 / 43 assertions", font=mono(34, True), fill=mix(BG, GREEN, a) + (255,), anchor="lm")
            draw_check(dd, 176, 866, 28, GREEN + (255,), width=6, progress=a)
            dd.text((206, 866), "thermal mesh independence verified", font=mono(28, True), fill=mix(BG, GREEN, a) + (255,), anchor="lm")
        layer = R.scale_alpha(layer, gci_a)
        img.paste(layer, (0, 0), layer)
        d = ImageDraw.Draw(img)

    RX = 1270
    if local >= 2.4:
        stat_block(d, RX, 360, "PEAK JUNCTION · LIMIT < 55 °C", f"{tj:.2f} °C", "run_002 · gate passed" if tj >= 52.9 else "rising…", vcol=GREEN if tj >= 52.9 else INK, alpha=ease_out(ramp(local, 2.4, 0.3)), vsize=64)
    if local >= 3.4:
        stat_block(d, RX, 520, "SAFETY FACTOR", "188.62", "von Mises · reference", alpha=ease_out(ramp(local, 3.4, 0.3)), vsize=60)
    if local >= 4.4:
        stat_block(d, RX, 668, "MASS · FUNDAMENTAL", "64.07 g · 28.0 kHz", "modal estimate", alpha=ease_out(ramp(local, 4.4, 0.3)), vsize=46)
    if local >= 8.2:
        stat_block(d, RX, 808, "1.5× HEAT PROBE", "66.87 °C", "headroom check", alpha=ease_out(ramp(local, 8.2, 0.3)), vsize=54)

    zoom = 1.0 + 0.035 * ease_in_out(clamp(local / 28.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    img = apply_bloom(img, 178, 8, 0.42)
    return with_overlays(img, t, TAGS["thermal"])


# ===================================================================== CFD ===
def _grille_panel(d, x0, title, sub, depth_mm, dp_pa, cells, change, local, t_bar, speed):
    d.text((x0, 302), title, font=mono(29, True), fill=INK, anchor="lm")
    d.text((x0, 338), sub, font=mono(24), fill=DIM, anchor="lm")
    top, bot = 384.0, 676.0
    d.line([(x0, top), (x0 + 760, top)], fill=(120, 126, 136), width=6)
    d.line([(x0, bot), (x0 + 760, bot)], fill=(120, 126, 136), width=6)
    depth_px = depth_mm * 4.2
    xc = x0 + 380
    sl, sr = xc - depth_px / 2, xc + depth_px / 2
    d.rounded_rectangle((sl, top, sr, bot), radius=6, fill=(28, 32, 39), outline=(200, 205, 212), width=2)
    gaps = [(408, 456), (506, 554), (604, 652)]
    for gy0, gy1 in gaps:
        d.rectangle((sl - 2, gy0, sr + 2, gy1), fill=(10, 12, 15))
        d.line([(sl - 2, gy0), (sr + 2, gy0)], fill=(120, 126, 136), width=2)
        d.line([(sl - 2, gy1), (sr + 2, gy1)], fill=(120, 126, 136), width=2)
        for k in range(4):
            ph = (local * speed + k * 0.25 + (gy0 % 7) * 0.03) % 1.0
            sx = x0 + 30 + ph * 700
            yy = (gy0 + gy1) / 2 + (k - 1.5) * 9
            col = mix((46, 52, 62), (238, 242, 247), 0.45 + 0.55 * math.sin(math.pi * ph))
            d.line([(sx, yy), (sx + 44, yy)], fill=col, width=3)
    # pressure bar
    if local >= t_bar:
        p = ease_out(clamp((local - t_bar) / 1.6))
        d.text((x0, 744), "STATIC PRESSURE DROP", font=mono(22), fill=DIM, anchor="lm")
        d.rounded_rectangle((x0, 768, x0 + 520, 794), radius=8, fill=(22, 26, 32))
        ln = (dp_pa / 0.032) * 520 * p
        d.rounded_rectangle((x0, 768, x0 + max(12, ln), 794), radius=8, fill=(236, 239, 243) if depth_mm > 30 else GREEN)
        d.text((x0 + ln + 16, 781), f"{dp_pa * p:.4f} Pa", font=mono(32, True), fill=INK, anchor="lm")
        d.text((x0, 838), f"{cells:,} cells · mesh 0.5 mm · change {change:.1f}%", font=mono(23), fill=DIM, anchor="lm")


def scene_cfd(t: float) -> Image.Image:
    local = t - 192.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    header(d, 110, 128, "06 / CFD · AIRFLOW", "GRILLE · 50% CHORD", "same nine openings · half the depth · 0.05 m/s inlet · 64% open area")
    _grille_panel(d, 110, "BASELINE · 100% CHORD", "40 mm depth · 9 openings · 8 mm on 10 mm pitch", 40.0, 0.02969653284, 52480, 5.257, local, 5.0, 0.85)
    _grille_panel(d, 960, "HALF DEPTH · 50% CHORD", "20 mm depth · same openings, half the chord", 20.0, 0.0172658658, 58240, 6.066, local, 5.3, 1.0)
    if local >= 7.4:
        a = ease_out(clamp((local - 7.4) / 0.4))
        pw, ph = 620, 62
        px0, py = 960 - pw / 2, 892
        d.rounded_rectangle((px0, py - ph / 2, px0 + pw, py + ph / 2), radius=31, fill=(15, 32, 26), outline=mix(BG, GREEN, a), width=2)
        draw_check(d, px0 + 40, py, 26, mix(BG, GREEN, a), width=6, progress=a)
        d.text((px0 + 74, py), "−41.9% pressure drop · same openings", font=mono(29, True), fill=mix(BG, GREEN, a), anchor="lm")
    if local >= 9.0:
        a = ease_out(clamp((local - 9.0) / 0.4))
        d.text((110, 962), "OpenFOAM 2506 · channel flow 1.45× inlet · conduction mean 350 K · span 95 K", font=mono(24), fill=mix(BG, (196, 202, 212), a), anchor="lm")
        d.text((110, 998), "carrier airflow · 30,599 cells · 1,031 iterations · continuity −9.6e-11", font=mono(24), fill=mix(BG, DIM, a), anchor="lm")
    if local >= 10.4:
        a = ease_out(clamp((local - 10.4) / 0.3))
        draw_check(d, 1640, 980, 26, GREEN, width=6, progress=a)
        d.text((1668, 980), "both cases converged · mesh checked", font=mono(26, True), fill=mix(BG, GREEN, a), anchor="lm")

    zoom = 1.0 + 0.03 * ease_in_out(clamp(local / 26.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    img = apply_bloom(img, 176, 8, 0.42)
    return with_overlays(img, t, TAGS["cfd"])


# ==================================================================== EMAG ===
def _airfoil_pts(cx, cy, chord):
    m, p, t = 0.04, 0.4, 0.12
    up, lo = [], []
    for i in range(41):
        x = 0.5 * (1 - math.cos(math.pi * i / 40))
        yt = 5 * t * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
        yc = (m / p ** 2) * (2 * p * x - x ** 2) if x < p else (m / (1 - p) ** 2) * ((1 - 2 * p) + 2 * p * x - x ** 2)
        up.append((cx + (x - 0.5) * chord, cy - (yc + yt) * chord))
        lo.append((cx + (x - 0.5) * chord, cy - (yc - yt) * chord))
    return up, lo


def scene_emag(t: float) -> Image.Image:
    local = t - 218.3
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    header(d, 110, 128, "07 / MULTIPHYSICS", "AERO · MAGNETICS · RF · FDTD", "four solvers on the same bench", title_size=58)
    panels = [(110, 286), (980, 286), (110, 656), (980, 656)]
    PW, PH = 830, 344

    def panel(k, title):
        x0, y0 = panels[k]
        t0 = 0.2 + 0.3 * k
        if local < t0:
            return None
        a = ease_out(clamp((local - t0) / 0.4))
        dy = int(round(26 * (1 - a)))
        yy = y0 + dy
        d.rounded_rectangle((x0, yy, x0 + PW, yy + PH), radius=18, fill=(10, 12, 15), outline=(40, 46, 54), width=2)
        d.text((x0 + 28, yy + 34), title, font=mono(24), fill=DIM, anchor="lm")
        return x0, yy

    # TL aero
    p = panel(0, "AERO · AIRFOIL")
    if p:
        x0, y0 = p
        cx, cy, ch = x0 + 250, y0 + 190, 300
        up, lo = _airfoil_pts(cx, cy, ch)
        for k, off in enumerate((-104, -66, -32, 32, 66, 104)):
            pts = []
            for i in range(61):
                px = x0 + 40 + i * 7.6
                base_y = cy + off
                u = (px - (cx - ch / 2)) / ch
                bump = 0.0
                if 0 <= u <= 1:
                    bump = math.sin(math.pi * u) * (46 if off > 0 else -46) * math.exp(-abs(off) / 95.0)
                pts.append((px, base_y + bump))
            for i in range(len(pts) - 1):
                if ((pts[i][0] * 0.011 - local * 0.55 + k * 0.17) % 1.0) < 0.62:
                    d.line([pts[i], pts[i + 1]], fill=(150, 156, 166), width=2)
        d.polygon(up + lo[::-1], fill=(30, 34, 42), outline=(238, 241, 245))
        for i, (txt, t0) in enumerate((("CL 0.562", 2.0), ("CD 0.119", 2.3), ("L/D 4.73", 2.6), ("Re 17,915", 2.9))):
            if local >= t0:
                a = ease_out(clamp((local - t0) / 0.3))
                d.text((x0 + 560, y0 + 104 + 54 * i), txt, font=mono(38 if i < 3 else 26, True if i < 3 else False), fill=mix((10, 12, 15), INK if i < 3 else DIM, a), anchor="lm")

    # TR magnetics
    p = panel(1, "MAGNETICS · COIL + FLUX")
    if p:
        x0, y0 = p
        cx, cy = x0 + 230, y0 + 190
        for k in range(1, 5):
            d.ellipse((cx - 100 - 38 * k, cy - 62 - 26 * k, cx + 100 + 38 * k, cy + 62 + 26 * k), outline=(54, 60, 70), width=2)
        for k in range(3):
            d.ellipse((cx - 44 - 24 * k, cy - 28 - 18 * k, cx + 44 + 24 * k, cy + 28 + 18 * k), outline=(232, 235, 240), width=3)
        for j in range(8):
            ang = local * 0.9 + j * math.pi / 4
            rx = 140 + 30 * (j % 3)
            ry = 90 + 22 * (j % 3)
            px, py = cx + rx * math.cos(ang), cy + ry * math.sin(ang)
            d.ellipse((px - 5, py - 5, px + 5, py + 5), fill=GREEN)
        for i, (txt, t0) in enumerate((("Lorentz 19.53 N", 2.1), ("Br 1.046 T", 2.4), ("probe 3.58 mT", 2.7), ("dipole Δ 1.67%", 3.0))):
            if local >= t0:
                a = ease_out(clamp((local - t0) / 0.3))
                d.text((x0 + 560, y0 + 104 + 54 * i), txt, font=mono(38 if i < 2 else 28, True if i < 2 else False), fill=mix((10, 12, 15), INK if i < 2 else DIM, a), anchor="lm")

    # BL RF
    p = panel(2, "RF · RETURN LOSS")
    if p:
        x0, y0 = p
        gx0, gx1, gt, gb = x0 + 80, x0 + 480, y0 + 96, y0 + 240
        d.rectangle((gx0, y0 + 152, gx1, gb), fill=(13, 26, 22))
        d.line([(gx0, gb), (gx1 + 10, gb)], fill=(70, 76, 86), width=2)
        d.line([(gx0, gb), (gx0, gt - 8)], fill=(70, 76, 86), width=2)
        for xx in range(gx0, gx1 + 1, 16):
            d.line([(xx, y0 + 152), (xx + 5, y0 + 152)], fill=(64, 224, 148), width=2)
        d.text((gx1 + 6, y0 + 152), "−10 dB", font=mono(19), fill=GREEN, anchor="lm")
        pr = clamp((local - 1.8) / 1.8)
        pts = []
        for i in range(81):
            f = 0.05 + 0.9 * i / 80
            if f > 0.05 + 0.9 * pr:
                break
            db = -4.2 - 14.62 * math.exp(-((f - 0.55) / 0.105) ** 2)
            pts.append((gx0 + (f - 0.05) / 0.9 * (gx1 - gx0), gt + (-db) / 25.0 * (gb - gt)))
        if len(pts) > 1:
            d.line(pts, fill=(244, 246, 249), width=4)
        if pr > 0.95:
            mx_, my_ = gx0 + (0.55 - 0.05) / 0.9 * (gx1 - gx0), gt + (18.82 / 25.0) * (gb - gt)
            pul = 0.5 + 0.5 * math.sin(local * 6.0)
            d.ellipse((mx_ - 9, my_ - 9, mx_ + 9, my_ + 9), outline=GREEN, width=4)
            d.ellipse((mx_ - 4, my_ - 4, mx_ + 4, my_ + 4), fill=mix(GREEN, (235, 255, 246), pul))
        for i, (txt, t0) in enumerate((("S11 −18.82 dB", 2.2), ("Z0 72.22 Ω", 2.6), ("pass < −10 dB", 3.0))):
            if local >= t0:
                a = ease_out(clamp((local - t0) / 0.3))
                d.text((x0 + 560, y0 + 110 + 58 * i), txt, font=mono(38 if i == 0 else 28, True if i == 0 else False), fill=mix((10, 12, 15), INK if i == 0 else (GREEN if i == 2 else DIM), a), anchor="lm")

    # BR FDTD
    p = panel(3, "FDTD · 2D YEE GRID")
    if p:
        x0, y0 = p
        for gx in range(x0 + 46, x0 + 430, 36):
            d.line([(gx, y0 + 76), (gx, y0 + 304)], fill=(24, 28, 34), width=1)
        for gy in range(y0 + 80, y0 + 306, 28):
            d.line([(x0 + 46, gy), (x0 + 430, gy)], fill=(24, 28, 34), width=1)
        sx, sy = x0 + 150, y0 + 192
        d.ellipse((sx - 6, sy - 6, sx + 6, sy + 6), fill=(252, 253, 255))
        for k in range(4):
            rad = ((local * 95 + k * 68) % 280)
            a = clamp(1.0 - rad / 280.0)
            if rad > 6:
                d.ellipse((sx - rad, sy - rad * 0.82, sx + rad, sy + rad * 0.82), outline=mix((10, 12, 15), (190, 246, 228), a), width=2)
        d.line([(x0 + 470, y0 + 66), (x0 + 470, y0 + 314)], fill=(244, 246, 249), width=5)
        d.text((x0 + 480, y0 + 70), "PEC", font=mono(20), fill=DIM, anchor="lm")
        for i, (txt, t0) in enumerate((("speed 1.026 c", 2.3), ("PEC reflection −0.53", 2.7), ("boundary 0.0", 3.1))):
            if local >= t0:
                a = ease_out(clamp((local - t0) / 0.3))
                d.text((x0 + 560, y0 + 110 + 58 * i), txt, font=mono(36 if i == 0 else 27, True if i == 0 else False), fill=mix((10, 12, 15), INK if i == 0 else DIM, a), anchor="lm")

    if local >= 5.6:
        a = ease_out(clamp((local - 5.6) / 0.3))
        draw_check(d, 126, 1034, 26, GREEN, width=6, progress=a)
        d.text((156, 1034), "102 / 102 assertions · aero + EMAG", font=mono(27, True), fill=mix(BG, GREEN, a), anchor="lm")
    zoom = 1.0 + 0.03 * ease_in_out(clamp(local / 26.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    img = apply_bloom(img, 178, 8, 0.42)
    return with_overlays(img, t, TAGS["emag"])


# ================================================================ GRANULAR ===
def scene_granular(t: float) -> Image.Image:
    local = t - 244.3
    frames = R.granular_frames()
    w90, h95 = R.granular_stats()
    summ = R.granular_summary()
    u = clamp(local / 11.0)
    s = u * 95.0
    i0 = int(math.floor(s))
    i1 = min(i0 + 1, 95)
    frac = s - i0
    pos = frames[i0] * (1 - frac) + frames[i1] * frac
    prev = frames[max(i0 - 2, 0)]
    img = dot_grid().copy()
    floor_y = 846.0 - 66.0 * ease_in_out(u)
    S = 3100.0 + 1900.0 * ease_in_out(u)
    cx = 960.0
    theta = math.radians(-16.0 + 32.0 * u)
    sx, sy, pp = R.granular_project(pos, u, theta, S, cx, floor_y)
    pxs, pys, _ = R.granular_project(prev, u, theta, S, cx, floor_y)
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
    glow = np.asarray(Image.fromarray(b8).filter(ImageFilter.GaussianBlur(0.85)).resize((W, H), Image.Resampling.BILINEAR), dtype=np.float32)
    core = np.zeros((H, W), dtype=np.float32)
    ixf = np.clip(sx.astype(np.int32), 0, W - 1)
    iyf = np.clip(sy.astype(np.int32), 0, H - 1)
    np.add.at(core, (iyf, ixf), weight)
    core = np.clip(core, 0, 1.7)
    arr = np.asarray(img, dtype=np.float32) + glow[..., None] * 1.02 + core[..., None] * 185.0
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    d.line([(300, floor_y), (1620, floor_y)], fill=(120, 126, 136), width=2)
    for x in range(300, 1621, 60):
        d.line([(x, floor_y + 4), (x, floor_y + 14)], fill=(58, 64, 74), width=2)
    d.text((1620, floor_y + 30), "floor · z = 0.130 m", font=mono(22), fill=DIM, anchor="rm")
    d.text((110, 132), "08 / GRANULAR FLOW", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 186), "DRY SAND COLUMN", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((110, 238), "3,989 material points · 64³ grid · 35° friction", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 888), "SPREAD · p5–p95", font=mono(22), fill=DIM, anchor="lm")
    d.text((110, 936), f"{w90[i0] * 100:.1f} cm", font=mono(62, True), fill=INK, anchor="lm")
    d.text((110, 986), f"{summ['width_90_initial_m'] * 100:.1f} → {summ['width_90_final_m'] * 100:.1f} cm", font=mono(24), fill=DIM, anchor="lm")
    d.text((1810, 888), "HEIGHT · p95", font=mono(22), fill=DIM, anchor="rm")
    d.text((1810, 936), f"{h95[i0] * 100:.1f} cm", font=mono(62, True), fill=INK, anchor="rm")
    d.text((1810, 986), f"{summ['height_p95_initial_m'] * 100:.1f} → {summ['height_p95_final_m'] * 100:.1f} cm", font=mono(24), fill=DIM, anchor="rm")
    if local >= 10.0:
        a = ease_out(clamp((local - 10.0) / 0.25))
        txt = "3,989 / 3,989 points finite · floor bound ok"
        fnt = mono(25, True)
        tw = d.textlength(txt, font=fnt)
        draw_check(d, 1810 - tw - 26, 152, 24, GREEN, width=5, progress=a)
        d.text((1810, 152), txt, font=fnt, fill=GREEN, anchor="rm")
    img = apply_bloom(img, 172, 6, 0.55)
    return with_overlays(img, t, TAGS["granular"])


# ================================================================= CONTACT ===
def scene_contact(t: float) -> Image.Image:
    local = t - 256.3
    summ, tr = R.contact_data()
    if local < 0.35:
        st = 0.0
    elif local < 8.15:
        st = (local - 0.35) / 7.80 * 0.46
    elif local < 9.15:
        st = 0.46 + (local - 8.15) * (2.0 - 0.46)
    else:
        st = 2.0
    sz = float(np.interp(st, tr[:, 0], tr[:, 1]))
    bz = float(np.interp(st, tr[:, 0], tr[:, 2]))
    contacts = int(round(float(np.interp(st, tr[:, 0], tr[:, 3]))))
    img = dot_grid().copy()
    d = ImageDraw.Draw(img)
    FLOOR_Y, PXM = 838.0, 900.0
    SCX, BCX = 1120.0, 820.0
    SR_PX = 0.12 * PXM
    BHW, BHH = 0.11 * PXM, 0.10 * PXM
    d.line([(180, FLOOR_Y), (1280, FLOOR_Y)], fill=(150, 156, 166), width=2)
    for x in range(200, 1270, 46):
        d.line([(x, FLOOR_Y + 3), (x - 16, FLOOR_Y + 21)], fill=(48, 53, 62), width=2)
    d.text((180, FLOOR_Y + 30), "ground", font=mono(22), fill=DIM, anchor="lm")
    for dt in (0.11, 0.07, 0.035):
        z2 = float(np.interp(max(0.0, st - dt), tr[:, 0], tr[:, 1]))
        b2 = float(np.interp(max(0.0, st - dt), tr[:, 0], tr[:, 2]))
        if sz - z2 > 0.003:
            yy_ = FLOOR_Y - z2 * PXM
            d.ellipse((SCX - SR_PX, yy_ - SR_PX, SCX + SR_PX, yy_ + SR_PX), outline=(70, 76, 86), width=2)
        if bz - b2 > 0.003:
            yy_ = FLOOR_Y - b2 * PXM
            d.rounded_rectangle((BCX - BHW, yy_ - BHH, BCX + BHW, yy_ + BHH), radius=14, outline=(70, 76, 86), width=2)
    by = FLOOR_Y - bz * PXM
    d.rounded_rectangle((BCX - BHW, by - BHH, BCX + BHW, by + BHH), radius=14, fill=(25, 28, 34), outline=(236, 238, 242), width=3)
    sy = FLOOR_Y - sz * PXM
    d.ellipse((SCX - SR_PX, sy - SR_PX, SCX + SR_PX, sy + SR_PX), fill=(222, 225, 231))
    r2 = SR_PX * 0.86
    d.ellipse((SCX - r2 - 7, sy - r2 - 7, SCX + r2 - 7, sy + r2 - 7), fill=(240, 242, 246))
    r3 = SR_PX * 0.36
    d.ellipse((SCX - r3 - 30, sy - r3 - 30, SCX + r3 - 30, sy + r3 - 30), fill=(255, 255, 255))
    d.ellipse((SCX - SR_PX, sy - SR_PX, SCX + SR_PX, sy + SR_PX), outline=(250, 251, 253), width=3)
    IMPACT = 6.0
    if local >= IMPACT:
        for ring in (0.0, 0.16):
            pr = clamp((local - IMPACT - ring) / 0.85)
            if 0.0 < pr < 1.0:
                rr = 34 + 160 * ease_out(pr)
                col = mix(GREEN, (20, 26, 24), 1.0 - (1.0 - pr) ** 2)
                d.ellipse((SCX - rr, FLOOR_Y - rr * 0.42, SCX + rr, FLOOR_Y + rr * 0.42), outline=col, width=4)
                rr2 = 30 + 110 * ease_out(pr)
                d.ellipse((BCX - rr2, FLOOR_Y - rr2 * 0.36, BCX + rr2, FLOOR_Y + rr2 * 0.36), outline=col, width=3)
    d.text((110, 132), "09 / RIGID CONTACT", font=mono(25), fill=DIM, anchor="lm")
    d.text((110, 186), "XPBD DROP TEST", font=sans(64, bold=True), fill=INK, anchor="lm")
    d.text((110, 238), "sphere r 12 cm · block 20 cm · 2.0 s drop", font=mono(25), fill=DIM, anchor="lm")
    RX = 1330
    d.text((RX, 380), "CONTACT POINTS", font=mono(23), fill=DIM, anchor="lm")
    ccol = GREEN if contacts >= 5 else INK
    d.text((RX, 456), f"{contacts}", font=mono(116, True), fill=ccol, anchor="lm")
    d.text((RX + 112, 480), "peak 5 · sphere and block", font=mono(23), fill=DIM, anchor="lm")
    if local >= 8.6:
        a = ease_out(clamp((local - 8.6) / 0.25))
        d.text((RX, 590), "FINAL SPEED · SETTLED", font=mono(23), fill=DIM, anchor="lm")
        d.text((RX, 648), "0.000 m/s", font=mono(62, True), fill=INK, anchor="lm")
        d.text((RX, 744), "REST HEIGHTS", font=mono(23), fill=DIM, anchor="lm")
        d.text((RX, 798), "0.120 / 0.100 m", font=mono(50, True), fill=INK, anchor="lm")
        d.text((RX, 842), "sphere / block · nominal contact", font=mono(23), fill=DIM, anchor="lm")
        draw_check(d, RX + 16, 930, 26, GREEN, width=6, progress=a)
        d.text((RX + 44, 930), "5 contacts · settled · v = 0", font=mono(26, True), fill=GREEN, anchor="lm")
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
    zoom = 1.0 + 0.025 * ease_in_out(clamp(local / 12.0))
    img = zoom_about(img, zoom, cx=960, cy=548)
    if IMPACT <= local < IMPACT + 0.5:
        dt = local - IMPACT
        sh = int(round(10 * math.exp(-dt * 13) * math.sin(dt * 75)))
        arr = np.asarray(img)
        arr = np.roll(arr, sh, axis=0)
        arr[: max(0, sh), :, :] = 8
        arr[H - max(0, -sh):, :, :] = 8
        img = Image.fromarray(arr)
    img = apply_bloom(img, 178, 8, 0.45)
    return with_overlays(img, t, TAGS["contact"])


# ================================================================== VERIFY ===
def scene_verify(t: float) -> Image.Image:
    local = t - 268.3
    arr = np.zeros((H, W, 3), dtype=np.float32) + np.array([6, 7, 9], dtype=np.float32)
    a1 = 1.0 - ease_in_out(clamp((local - 3.4) / 0.30))
    if a1 > 0.004:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        dy = -26.0 * (1.0 - a1)
        n_tiles = 13
        tile, gap = 86, 24
        total_w = n_tiles * tile + (n_tiles - 1) * gap
        x0 = (W - total_w) // 2
        cy = 392 + dy
        d.text((960, 300 + dy), "VERIFICATION SUITE", font=mono(26), fill=(150, 156, 166, 255), anchor="mm")
        stamped = 0
        for k in range(n_tiles):
            ts = 0.10 + 0.085 * k
            cx = x0 + k * (tile + gap) + tile / 2
            if local < ts:
                d.rounded_rectangle((cx - tile / 2, cy - tile / 2, cx + tile / 2, cy + tile / 2), radius=18, fill=(12, 14, 17, 255), outline=(46, 52, 62, 255), width=2)
                continue
            stamped += 1
            p = clamp((local - ts) / 0.17)
            s = 1.0 + 0.07 * math.sin(math.pi * min(1.0, p)) if p < 1.0 else 1.0
            h = tile * s / 2
            fill = mix((46, 62, 55), GREEN, ease_out(clamp(p / 0.35)))
            d.rounded_rectangle((cx - h, cy - h, cx + h, cy + h), radius=int(18 * s), fill=fill + (255,))
            draw_check(d, cx, cy, 44 * s, (7, 20, 15, 255), width=8, progress=ease_out(clamp((p - 0.10) / 0.65)))
        f_big = mono(150, True)
        s_num = str(stamped)
        w_num = d.textlength(s_num, font=f_big)
        w_den = d.textlength("/13", font=f_big)
        sx = 960 - (w_num + w_den) / 2
        d.text((sx, 628 + dy), s_num, font=f_big, fill=GREEN + (255,), anchor="lm")
        d.text((sx + w_num, 628 + dy), "/13", font=f_big, fill=(96, 103, 114, 255), anchor="lm")
        cnt = int(round(498 * ease_out(clamp((local - 0.10) / 1.15))))
        d.text((960, 742 + dy), f"{cnt} assertions", font=mono(40), fill=(176, 182, 192, 255), anchor="mm")
        if local >= 1.7:
            a = ease_out(clamp((local - 1.7) / 0.3))
            draw_check(d, 770, 822 + dy, 24, GREEN + (int(255 * a),), width=5, progress=a)
            d.text((800, 822 + dy), "parallel candidates · 21.2 s overlap", font=mono(28), fill=mix((6, 7, 9), (190, 196, 206), a) + (255,), anchor="lm")
        layer = R.scale_alpha(layer, a1)
        base = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        base.paste(layer, (0, 0), layer)
        arr = np.asarray(base, dtype=np.float32)
    la = ease_in_out(clamp((local - 3.8) / 0.45))
    if la > 0.002:
        sc = 1.18 - 0.08 * ease_out(clamp((local - 3.8) / 0.65))
        logo = R.scaled_logo(sc)
        arr = arr * (1 - la) + logo * la
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    ta = ease_out(clamp((local - 4.7) / 0.35))
    if ta > 0.002:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(layer)
        y = 676 + 14 * (1 - ta)
        draw_tracked(dd, 960, y, "Design. Simulate. Verify.", mono(35), (196, 202, 212, 255), tracking=5.0)
        rw = 64 * ta
        dd.rectangle((960 - rw, 630, 960 + rw, 632), fill=GREEN + (255,))
        if local >= 5.15:
            ua = ease_out(clamp((local - 5.15) / 0.35))
            dd.text((960, 742 + 10 * (1 - ua)), "github.com/amugoodbad229/openvertical", font=mono(28), fill=(150, 157, 168, int(255 * ua)), anchor="mm")
        layer = R.scale_alpha(layer, ta)
        img.paste(layer, (0, 0), layer)
    img = apply_bloom(img, 205, 9, 0.26)
    fade = 1.0 - ease_in_out(clamp((local - 17.35) / 0.6))
    if fade < 0.999:
        img = Image.fromarray(np.clip(np.asarray(img, dtype=np.float32) * fade, 0, 255).astype(np.uint8))
    return img


# ================================================================== RENDER ===
def _scene_name(t):
    if t < SCENES[0][1]:
        return "terminal"
    for name, a, b in SCENES:
        if a <= t < b:
            return name
    return SCENES[-1][0]


def render_frame(t: float) -> np.ndarray:
    t = min(max(t, 0.0), TOTAL - 1e-6)
    name = _scene_name(t)
    if name == "terminal":
        img = scene_terminal(t)
    elif name == "verify":
        img = scene_verify(t)
    else:
        img = {
            "product": scene_product, "cad": scene_cad, "dfa": scene_dfa, "pcb": scene_pcb,
            "fea": scene_fea, "thermal": scene_thermal, "cfd": scene_cfd, "emag": scene_emag,
            "granular": scene_granular, "contact": scene_contact,
        }[name](t)
        img = with_overlays(img, t, TAGS[name])
    arr = np.asarray(img, dtype=np.float32).copy()
    idx = int(round(t * FPS))
    rng = np.random.default_rng(9000 + idx)
    grain = rng.standard_normal((H // 2, W // 2, 1), dtype=np.float32) * 3.4
    grain = np.repeat(np.repeat(grain, 2, axis=0), 2, axis=1)
    arr += grain
    arr *= R.vignette()
    return np.clip(arr, 0, 255).astype(np.uint8)


# =================================================================== AUDIO ===
SR = R.SR
N_TOTAL = int(round(TOTAL * SR))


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


def groove(m, rng, t0, bars, chords, kick=0.9, clap=0.5, hat=0.17, bass=0.5, arp=0.2, pad=0.55, bright=2400.0):
    for bi in range(bars):
        tb = t0 + 2.0 * bi
        ch = chords[bi % len(chords)]
        m.add(tb, R.s_pad(R.CH_PAD[ch], 2.08, rng, gain=pad), pan=0.0)
        for k in range(4):
            tbeat = tb + 0.5 * k
            m.add(tbeat, R.s_kick(rng, 1.0), gain=kick)
            if k % 2 == 1:
                m.add(tbeat, R.s_clap(rng, 1.0), gain=clap, pan=0.06)
            for j in range(4):
                hg = hat * (1.25 if j == 2 else 0.72)
                m.add(tbeat + 0.125 * j, R.s_hat(rng, 1.0, decay=105.0 if j != 2 else 60.0), gain=hg, pan=(-0.22 if j % 2 else 0.22))
        pool = R.CH_ARP[ch]
        for i in range(16):
            sig = R.s_pluck(pool[R.ARP_PAT[i]], 0.30, gain=arp, bright=bright)
            m.add_echo(tb + 0.125 * i, sig, 1.0, pan=(0.35 if i % 2 else -0.35))
        root = R.CH_BASS[ch]
        for i in range(8):
            m.add(tb + 0.25 * i, R.s_bass(root, 0.23, gain=bass), pan=0.0)


def build_demo_mix():
    m = Mixer()
    rng = np.random.default_rng(20261221)
    # 01 terminal 0.3-28.3 (14 bars): typing is the percussion
    t0 = 0.3
    m.add(t0, R.s_impact(rng, 1.0, 0.9, 36.0, 80.0, 6.0), gain=0.42)
    for bi in range(14):
        tb = t0 + 2.0 * bi
        if bi >= 2:
            for k in range(4):
                for j in range(4):
                    hg = 0.14 if j == 2 else 0.08
                    m.add(tb + 0.5 * k + 0.125 * j, R.s_hat(rng, 1.0, decay=115.0), gain=hg, pan=(-0.2 if j % 2 else 0.2))
            m.add(tb, R.s_pad(R.CH_PAD["Am"], 2.08, rng, gain=0.26 + 0.025 * bi), pan=0.0)
        if bi >= 4:
            for k in range(4):
                m.add(tb + 0.5 * k, R.s_kick(rng, 1.0), gain=0.55 + 0.02 * (bi - 4))
        if bi >= 4 and bi % 2 == 0:
            m.add(tb, R.s_bass(55.0, 1.8, gain=0.42), pan=0.0)
    for ln in TERM_ROWS:
        if ln["kind"] == "typed":
            for c in range(0, len(ln["text"]), 2):
                tt = PREROLL + ln["t0"] + c / ln["cps"]
                m.add(tt, R.s_key(rng, 1.0), gain=0.15, pan=float(rng.uniform(-0.18, 0.18)))
        elif ln["kind"] == "burst":
            for c in range(5):
                m.add(PREROLL + ln["t0"] + c * 0.024, R.s_key(rng, 1.0), gain=0.11, pan=float(rng.uniform(-0.22, 0.22)))
    tp = PREROLL + 8.60
    for i, f in enumerate((880.0, 1108.73, 1318.51, 1760.0)):
        m.add(tp + 0.05 * i, R.s_blip(f, 0.18, gain=0.26, sq=0.28, decay=20.0), pan=(-0.18 + 0.12 * i))
    penta = [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66, 1318.51, 1567.98, 1760.0, 2093.0, 2349.32, 2637.02]
    for k in range(13):
        m.add(PREROLL + 10.60 + 0.44 * k, R.s_blip(penta[k], 0.12, gain=0.22, sq=0.32, decay=34.0), pan=(-0.35 + 0.7 * k / 12))
    tf = PREROLL + 16.70
    for i, f in enumerate((880.0, 1318.51, 1760.0, 2637.02)):
        m.add(tf + 0.05 * i, R.s_blip(f, 0.2, gain=0.22, sq=0.25, decay=18.0), pan=(-0.15 + 0.1 * i))
    m.add(27.3, R.s_riser(rng, 1.0, gain=0.36), pan=0.0)
    # 02 product 28.3-48.3 (10 bars)
    groove(m, rng, 28.3, 10, ["Am", "F", "C", "G", "Am", "F", "C", "G", "F", "G"])
    m.add(28.3, R.s_impact(rng, 1.0), gain=0.8)
    m.add(47.3, R.s_riser(rng, 1.0, gain=0.34), pan=0.0)
    # 03 cad 48.3-74.3 (13 bars)
    groove(m, rng, 48.3, 13, ["Am", "F", "C", "G"])
    m.add(48.3, R.s_impact(rng, 1.0), gain=0.8)
    for tt, f in ((48.3 + 1.7, 659.25), (48.3 + 2.4, 783.99), (48.3 + 3.1, 880.0), (48.3 + 3.8, 1046.5)):
        m.add(tt, R.s_blip(f, 0.1, gain=0.16, sq=0.25, decay=40.0), pan=0.1)
    m.add(73.3, R.s_riser(rng, 1.0, gain=0.34), pan=0.0)
    # 04 dfa 74.3-96.3 (11 bars)
    groove(m, rng, 74.3, 11, ["Dm", "Am", "F", "G"])
    m.add(74.3, R.s_impact(rng, 1.0), gain=0.8)
    m.add(74.3 + 9.2, R.s_blip(880.0, 0.16, gain=0.24, sq=0.25, decay=22.0), pan=0.0)
    m.add(74.3 + 11.6, R.s_blip(1108.73, 0.16, gain=0.22, sq=0.25, decay=22.0), pan=0.0)
    m.add(95.3, R.s_riser(rng, 1.0, gain=0.36), pan=0.0)
    # 05 pcb 96.3-142.3 (23 bars)
    groove(m, rng, 96.3, 23, ["Am", "F", "C", "G"])
    m.add(96.3, R.s_impact(rng, 1.0), gain=0.84)
    for k in range(18):
        ts = 10.4 + (19.6 - 10.4 - 0.2) * k / 18
        m.add(96.3 + ts, R.s_blip(2300.0, 0.05, gain=0.12, sq=0.2, decay=70.0), pan=(-0.3 + 0.6 * k / 17))
    th = 96.3 + 24.1
    m.add(th, R.s_blip(369.99, 0.26, gain=0.20, sq=0.85, decay=12.0), pan=-0.15)
    m.add(th, R.s_blip(392.0, 0.26, gain=0.20, sq=0.85, decay=12.0), pan=0.15)
    m.add(th, R.s_impact(rng, 0.6, 0.6, 40.0, 120.0, 8.0), gain=0.55)
    m.add(96.3 + 27.5, R.s_blip(880.0, 0.16, gain=0.26, sq=0.25, decay=22.0), pan=0.0)
    tc = 96.3 + 29.2
    m.add(tc, R.s_blip(311.13, 0.24, gain=0.18, sq=0.85, decay=12.0), pan=-0.15)
    m.add(tc, R.s_blip(329.63, 0.24, gain=0.18, sq=0.85, decay=12.0), pan=0.15)
    m.add(tc, R.s_impact(rng, 0.5, 0.5, 40.0, 120.0, 9.0), gain=0.45)
    m.add(96.3 + 32.7, R.s_blip(880.0, 0.16, gain=0.24, sq=0.25, decay=22.0), pan=0.0)
    m.add(96.3 + 35.8, R.s_blip(1318.51, 0.2, gain=0.24, sq=0.25, decay=18.0), pan=0.0)
    m.add(141.3, R.s_riser(rng, 1.0, gain=0.36), pan=0.0)
    # 06 fea 142.3-164.3 (11 bars)
    groove(m, rng, 142.3, 11, ["Am", "F", "C", "G"])
    m.add(142.3, R.s_impact(rng, 1.0), gain=0.84)
    m.add(142.3 + 1.5, R.s_blip(659.25, 0.12, gain=0.18, sq=0.25, decay=30.0), pan=-0.15)
    tl = 142.3 + 3.8
    m.add(tl, R.s_impact(rng, 1.0, 0.8, 36.0, 110.0, 7.0), gain=0.58)
    m.add(tl, R.s_blip(110.0, 0.3, gain=0.22, sq=0.5, decay=10.0), pan=0.0)
    m.add(142.3 + 4.3, R.s_blip(880.0, 0.14, gain=0.2, sq=0.25, decay=28.0), pan=0.15)
    m.add(142.3 + 6.8, R.s_blip(1108.73, 0.18, gain=0.24, sq=0.25, decay=20.0), pan=0.0)
    m.add(163.3, R.s_riser(rng, 1.0, gain=0.38), pan=0.0)
    # 07 thermal 164.3-192.3 (14 bars)
    groove(m, rng, 164.3, 14, ["Dm", "Am", "F", "C"])
    m.add(164.3, R.s_impact(rng, 1.0), gain=0.82)
    m.add(164.3 + 8.2, R.s_blip(987.77, 0.14, gain=0.2, sq=0.25, decay=26.0), pan=0.1)
    m.add(164.3 + 16.0, R.s_blip(1108.73, 0.18, gain=0.24, sq=0.25, decay=20.0), pan=0.0)
    m.add(191.3, R.s_riser(rng, 1.0, gain=0.38), pan=0.0)
    # 08 cfd 192.3-218.3 (13 bars)
    groove(m, rng, 192.3, 13, ["Am", "F", "C", "G"])
    m.add(192.3, R.s_impact(rng, 1.0), gain=0.82)
    n_air = int(26.0 * SR)
    air = R._fft_gain(rng.standard_normal(n_air), "bp", 900.0, 0.7) * 0.5
    tair = np.arange(n_air) / SR
    air *= np.minimum(1.0, tair / 1.0) * np.minimum(1.0, (26.0 - tair) / 0.8)
    m.add(192.3, air.astype(np.float32), gain=0.13, pan=0.0)
    m.add(192.3 + 7.4, R.s_blip(1318.51, 0.18, gain=0.24, sq=0.25, decay=20.0), pan=0.0)
    m.add(217.3, R.s_riser(rng, 1.0, gain=0.38), pan=0.0)
    # 09 emag 218.3-244.3 (13 bars)
    groove(m, rng, 218.3, 13, ["Am", "F", "C", "G"], arp=0.23, bright=3000.0)
    m.add(218.3, R.s_impact(rng, 1.0), gain=0.82)
    for i, f in enumerate((659.25, 880.0, 1108.73, 1318.51)):
        m.add(218.3 + 0.2 + 0.3 * i, R.s_blip(f, 0.14, gain=0.18, sq=0.25, decay=26.0), pan=(-0.25 + 0.17 * i))
    m.add(218.3 + 5.6, R.s_blip(1108.73, 0.18, gain=0.22, sq=0.25, decay=20.0), pan=0.0)
    m.add(243.3, R.s_riser(rng, 1.0, gain=0.38), pan=0.0)
    # 10 granular 244.3-256.3 (6 bars)
    groove(m, rng, 244.3, 6, ["Dm", "Am", "F"])
    m.add(244.3, R.s_impact(rng, 1.0), gain=0.8)
    for ci in range(3):
        m.add(244.3 + 2.0 * ci, R.s_granular(rng, 2.0, gain=0.26), pan=float(rng.uniform(-0.35, 0.35)))
    m.add(255.3, R.s_riser(rng, 1.0, gain=0.4), pan=0.0)
    # 11 contact 256.3-268.3 (12 s): build -> impact at 6.0 -> re-entry
    t0 = 256.3
    for k in range(12):
        m.add(t0 + 0.5 * k, R.s_kick(rng, 1.0), gain=0.85)
    for i in range(12):
        m.add(t0 + 0.25 * i, R.s_bass(55.0, 0.23, gain=0.5), pan=0.0)
    m.add(t0, R.s_pad(R.CH_PAD["Am"], 5.6, rng, gain=0.5), pan=0.0)
    for j in range(32):
        m.add(t0 + 0.125 * j, R.s_hat(rng, 1.0, decay=110.0), gain=0.1 + 0.004 * j, pan=(-0.2 if j % 2 else 0.2))
    for j in range(16):
        m.add(t0 + 4.0 + 0.125 * j, R.s_snare(rng, 1.0), gain=0.08 + 0.022 * j, pan=0.0)
    m.add(t0 + 4.0, R.s_riser(rng, 2.0, gain=0.44), pan=0.0)
    ti = t0 + 6.0
    m.add(ti, R.s_impact(rng, 1.0, 1.5, 30.0, 85.0, 3.2), gain=1.0)
    crash = R._fft_gain(rng.standard_normal(int(0.9 * SR)), "hp", 2800.0) * np.exp(-np.arange(int(0.9 * SR)) / SR * 5.0)
    m.add(ti, crash, gain=0.22, pan=0.0)
    for k in range(11):
        tt = ti + 0.5 + 0.5 * k
        if tt >= t0 + 11.9:
            break
        m.add(tt, R.s_kick(rng, 1.0), gain=0.86)
        if k % 2 == 1:
            m.add(tt, R.s_clap(rng, 1.0), gain=0.48, pan=0.05)
    for i in range(11):
        m.add(ti + 0.5 + 0.25 * i, R.s_bass(43.65, 0.23, gain=0.5), pan=0.0)
    m.add(ti + 0.5, R.s_pad(R.CH_PAD["F"], 5.4, rng, gain=0.6), pan=0.0)
    for i in range(22):
        m.add(ti + 0.5 + 0.25 * i, R.s_pluck(R.CH_ARP["F"][R.ARP_PAT[i % 16]], 0.30, gain=0.19, bright=2400.0), pan=(0.3 if i % 2 else -0.3))
    m.add(t0 + 8.6, R.s_blip(880.0, 0.16, gain=0.24, sq=0.25, decay=22.0), pan=0.0)
    m.add(267.3, R.s_riser(rng, 1.0, gain=0.4), pan=0.0)
    # 12 verify 268.3-286.3 (9 bars)
    t0 = 268.3
    m.add(t0, R.s_impact(rng, 1.0, 1.6, 32.0, 95.0, 3.0), gain=0.95)
    m.add(t0, R.s_pad(R.CH_PAD["A"], 17.6, rng, gain=0.72, cutoff=1900.0), pan=0.0)
    m.add(t0, R.s_bass(55.0, 1.8, gain=0.55), pan=0.0)
    for k in range(16):
        tt = t0 + 0.5 * k
        m.add(tt, R.s_kick(rng, 1.0), gain=0.88)
        if k % 2 == 1:
            m.add(tt, R.s_clap(rng, 1.0), gain=0.5, pan=0.05)
        for j in range(4):
            if tt + 0.125 * j < 284.0:
                m.add(tt + 0.125 * j, R.s_hat(rng, 1.0, decay=105.0), gain=0.15 if j == 2 else 0.09, pan=(-0.22 if j % 2 else 0.22))
    for i in range(30):
        m.add(t0 + 0.25 * i, R.s_bass(55.0 if i < 16 else 43.65, 0.23, gain=0.48), pan=0.0)
    pool = R.CH_ARP["A"]
    for i in range(26):
        f = pool[[0, 1, 2, 3, 2, 1, 2, 3, 4, 3, 2, 4, 3, 4][i % 14]]
        m.add_echo(t0 + 0.25 * i, R.s_pluck(f, 0.32, gain=0.19, bright=3000.0), 1.0, pan=(0.3 if i % 2 else -0.3))
    scale = [440.0, 493.88, 554.37, 659.25, 739.99, 880.0, 987.77, 1108.73, 1318.51, 1479.98, 1760.0, 1975.53, 2217.46]
    for k in range(13):
        m.add(t0 + 0.10 + 0.085 * k, R.s_blip(scale[k], 0.11, gain=0.24, sq=0.35, decay=40.0), pan=(-0.4 + 0.8 * k / 12))
    tl = t0 + 3.8
    m.add(tl, R.s_impact(rng, 1.0, 1.4, 36.0, 95.0, 3.6), gain=0.75)
    for i, f in enumerate((880.0, 1318.51, 1760.0, 2217.46)):
        m.add(tl + 0.06 * i, R.s_blip(f, 0.25, gain=0.17, decay=12.0), pan=(-0.25 + 0.17 * i))
    return m.buf


def master_audio(buf):
    x = buf.astype(np.float64).copy()
    for ch in range(2):
        x[:, ch] = R._fft_gain(x[:, ch], "hp", 24.0)
    n_in = int(0.02 * SR)
    x[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    n_out = int(0.45 * SR)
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
    p = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(wav_path), "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    txt = p.stderr
    i = float(re.findall(r"I:\s+(-?[\d.]+)\s+LUFS", txt)[-1])
    lra = float(re.findall(r"LRA:\s+(-?[\d.]+)\s+LU", txt)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[\d.]+)\s+dBFS", txt)[-1])
    return i, lra, peak


def write_audio(path: Path, target_lufs=-13.0):
    x = master_audio(build_demo_mix())
    tmp = path.with_suffix(".tmp.wav")
    ceil = 10 ** (-1.0 / 20.0)
    info = None
    for _ in range(5):
        pk = float(np.max(np.abs(x)))
        if pk > 0.98:
            x *= 0.98 / pk
        write_wav(tmp, x)
        lufs, lra, tp = measure_loudness(tmp)
        info = (lufs, lra, tp)
        if abs(lufs - target_lufs) < 0.15 and tp <= -1.0:
            break
        x = x * 10 ** ((target_lufs - lufs) / 20.0)
        pk = float(np.max(np.abs(x)))
        if pk > ceil:
            x = np.tanh(x / ceil * 0.92) * ceil / 0.92
    tmp.replace(path)
    print(f"audio: {info[0]:.2f} LUFS integrated, LRA {info[1]:.2f} LU, true peak {info[2]:.2f} dBFS -> {path}", flush=True)
    return info


# =================================================================== BUILD ===
def render_stills():
    OUT.mkdir(parents=True, exist_ok=True)
    STILLS = OUT / "stills"
    STILLS.mkdir(parents=True, exist_ok=True)
    shots = [
        ("00_hero", 0.12), ("01_typing", 1.6), ("01_suite_checks", 13.2), ("01_suite_done", 18.2),
        ("02_product", 44.5), ("03_cad", 71.0), ("04_dfa", 90.5), ("05_pcb_schematic", 99.8),
        ("05_pcb_place", 104.5), ("05_pcb_route", 110.5), ("05_pcb_short", 120.6), ("05_pcb_cut", 126.0),
        ("05_pcb_clean", 139.0), ("06_fea_sweep", 145.6), ("06_fea_verdict", 159.5), ("07_thermal", 172.5),
        ("07_gci", 186.5), ("08_cfd", 211.0), ("09_emag", 238.0), ("10_granular", 254.0),
        ("11_contact_impact", 262.55), ("11_contact_settled", 266.0), ("12_verify_tiles", 269.9), ("12_logo", 282.0),
    ]
    thumbs = []
    t_start = time.time()
    for name, t in shots:
        frame = render_frame(t)
        path = STILLS / f"{name}.jpg"
        Image.fromarray(frame).save(path, quality=92)
        thumbs.append((name, path))
    print(f"stills: {len(thumbs)} rendered in {time.time() - t_start:.1f}s", flush=True)
    Image.fromarray(render_frame(283.0)).save(OUT / "poster.jpg", quality=94)
    Image.fromarray(render_frame(0.12)).save(OUT / "thumbnail.jpg", quality=94)
    cols = 4
    cw, ch = 480, 296
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, rows * ch), (10, 11, 13))
    sd = ImageDraw.Draw(sheet)
    fnt = sans(17)
    for i, (name, path) in enumerate(thumbs):
        r, c = divmod(i, cols)
        im = Image.open(path).convert("RGB").resize((466, 262), Image.Resampling.LANCZOS)
        x, y = c * cw + 7, r * ch + 5
        sd.text((x + 2, y), name, fill=(232, 235, 240), font=fnt)
        sheet.paste(im, (x, y + 24))
    sheet.save(OUT / "contact_sheet.jpg", quality=88)
    print(f"contact sheet -> {OUT / 'contact_sheet.jpg'}", flush=True)


def encode_chunk(start: int, end: int, out_path: Path, fps: int):
    ffmpeg = shutil.which("ffmpeg")
    enc = subprocess.Popen(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
         "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-g", str(fps * 2), "-movflags", "+faststart", str(out_path)],
        stdin=subprocess.PIPE,
    )
    assert enc.stdin is not None
    t_start = time.time()
    for i in range(start, end):
        enc.stdin.write(render_frame(i / fps).tobytes())
        if (i - start) % 300 == 0:
            print(f"{out_path.name}: frame {i}/{end} elapsed {time.time() - t_start:.1f}s", flush=True)
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError(f"chunk encode failed: {out_path}")
    print(f"{out_path.name}: done {end - start} frames in {time.time() - t_start:.1f}s", flush=True)


def render_video(fps=60, workers=5, name="openvertical_full_suite_demo_1080p60.mp4"):
    OUT.mkdir(parents=True, exist_ok=True)
    wav = OUT / "openvertical_full_demo_score.wav"
    info = write_audio(wav)
    n = int(round(TOTAL * fps))
    bounds = [round(n * k / workers) for k in range(workers + 1)]
    parts = [OUT / f"part_{k:02d}.mp4" for k in range(workers)]
    procs = []
    t_start = time.time()
    for k in range(workers):
        cmd = [sys.executable, str(Path(__file__).resolve()), "--chunk", str(bounds[k]), str(bounds[k + 1]), str(parts[k]), "--fps", str(fps)]
        procs.append(subprocess.Popen(cmd))
    codes = [p.wait() for p in procs]
    if any(codes):
        raise RuntimeError(f"chunk workers failed: {codes}")
    print(f"all chunks done in {time.time() - t_start:.1f}s", flush=True)
    concat = OUT / "concat.txt"
    concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    ffmpeg = shutil.which("ffmpeg")
    silent = OUT / "silent_demo.mp4"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(silent)], check=True)
    final = OUT / name
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
         "-metadata", "title=OpenVertical — Full Engineering Suite Demo", str(final)],
        check=True,
    )
    for p in parts:
        p.unlink(missing_ok=True)
    concat.unlink(missing_ok=True)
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
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--fps", type=int, default=FPS)
    ap.add_argument("--chunk", nargs=3, metavar=("START", "END", "OUT"))
    args = ap.parse_args()
    if args.chunk:
        encode_chunk(int(args.chunk[0]), int(args.chunk[1]), Path(args.chunk[2]), args.fps)
    elif args.stills:
        render_stills()
    elif args.audio:
        OUT.mkdir(parents=True, exist_ok=True)
        write_audio(OUT / "openvertical_full_demo_score.wav")
    elif args.video:
        render_video(fps=args.fps, workers=args.workers)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
