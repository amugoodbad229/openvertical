"""OpenVertical 2026 Launch Film — Cinetic Studio 3.1 renderer & audio mixer.

1920x1080, 60 fps progressive, 28.80 s (1,728 frames = 12 bars at 100.0 BPM).
Every visual is a real OpenVertical output: GPU-path-traced Desk Press Dimmer
(assembled, 60-frame explode/reassemble, knolling, STM32 PCB macro), live
Workflow closed-loop failure catch, live 6-field WebGPU simulation wall,
live 20.4M-cell Q-criterion wake, and publication-grade Iris verification plots.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[3]
CINETIC_SCRIPTS = Path(r"C:\Users\Ayman\.gemini\config\skills\cinetic-studio\scripts")
SCRATCH = Path(
    r"C:\Users\Ayman\.t3\userdata\providers\antigravity\ac0a3dfd6dddb20962cecff6ee5fe65e19d3923be20e52c5ab52ff877f7e4c32\antigravity-acp\brain\0616da6f-221c-48f9-b178-0d467a5c9ff1\scratch"
)
sys.path.insert(0, str(CINETIC_SCRIPTS))
import stage as st  # noqa: E402

W, H = 1920, 1080
FPS = 60
SECONDS = 28.80  # 1,728 frames = 12 four-beat bars at 100.0 BPM (36 f/beat, 144 f/bar)
FRAMES = int(round(SECONDS * FPS))
CUTS = (144, 324, 432, 576, 864, 1008, 1152, 1440, 1548)

BG = (10, 10, 11)
INK = (244, 244, 245)
INK_2 = (212, 215, 224)
INK_3 = (188, 194, 208)
ACCENT_BLUE = (122, 168, 255)
ACCENT_ORANGE = (255, 168, 92)
ACCENT_TEAL = (76, 220, 184)
ACCENT_FAIL = (248, 148, 146)

FONT_BOLD = r"C:\Windows\Fonts\Inter-Bold-slnt=0.ttf"
FONT_REG = r"C:\Windows\Fonts\Inter-Regular-slnt=0.ttf"
FONT_MONO = r"C:\Windows\Fonts\CascadiaMono.ttf"


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _extract_brandmark_polygon() -> list[tuple[float, float]]:
    text = (ROOT / "ui/src/components/BrandMark.tsx").read_text(encoding="utf-8")
    m = re.search(r'MARK_PATH\s*=\s*"([^"]+)"', text)
    if not m:
        raise RuntimeError("Could not read BrandMark path")
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(1))]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _render_brandmark_rgba(height_px: int, color=(244, 244, 245, 255)) -> Image.Image:
    """Render official OpenVertical BrandMark at 4x supersampling, tightly cropped to visible ink."""
    pts = _extract_brandmark_polygon()
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    ss = 4
    scale = (height_px * ss) / (max_y - min_y)
    w_ss = int(math.ceil((max_x - min_x) * scale)) + 16
    h_ss = int(math.ceil((max_y - min_y) * scale)) + 16
    img = Image.new("RGBA", (w_ss, h_ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    poly = [((x - min_x) * scale + 8, (y - min_y) * scale + 8) for x, y in pts]
    draw.polygon(poly, fill=color)
    out = img.resize((w_ss // ss, h_ss // ss), Image.Resampling.LANCZOS)
    bbox = out.getbbox()
    return out.crop(bbox) if bbox else out


def _make_vertical_scrim(height: int, top_alpha: int, bottom_alpha: int) -> Image.Image:
    grad = np.linspace(top_alpha, bottom_alpha, height, dtype=np.float32)
    arr = np.zeros((height, W, 4), dtype=np.uint8)
    arr[:, :, 0] = BG[0]
    arr[:, :, 1] = BG[1]
    arr[:, :, 2] = BG[2]
    arr[:, :, 3] = np.clip(grad[:, None], 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def _crop_zoom(img: Image.Image, cx_frac: float, cy_frac: float, zoom: float) -> Image.Image:
    """High-quality fractional crop+resize preserving 16:9 aspect ratio."""
    iw, ih = img.size
    # Cover 16:9 first
    target_ar = W / H
    src_ar = iw / ih
    if src_ar > target_ar:
        base_h = ih
        base_w = ih * target_ar
    else:
        base_w = iw
        base_h = iw / target_ar
    cw = base_w / max(zoom, 1e-4)
    ch = base_h / max(zoom, 1e-4)
    cx = cx_frac * iw
    cy = cy_frac * ih
    x0 = max(0.0, min(iw - cw, cx - cw * 0.5))
    y0 = max(0.0, min(ih - ch, cy - ch * 0.5))
    return img.resize((W, H), Image.Resampling.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))


def _fit_contain(img: Image.Image, pad_x: int = 72, pad_top: int = 112, pad_bot: int = 72) -> Image.Image:
    canvas = Image.new("RGB", (W, H), BG)
    avail_w = W - 2 * pad_x
    avail_h = H - pad_top - pad_bot
    iw, ih = img.size
    s = min(avail_w / iw, avail_h / ih)
    nw, nh = int(round(iw * s)), int(round(ih * s))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (W - nw) // 2
    oy = pad_top + (avail_h - nh) // 2
    canvas.paste(resized, (ox, oy))
    return canvas


def _draw_text_alpha(base: Image.Image, pos: tuple[float, float], text: str, font: ImageFont.FreeTypeFont,
                     color: tuple[int, int, int], alpha: float = 1.0, anchor: str = "la"):
    if alpha <= 0.005 or not text:
        return
    a = int(round(max(0.0, min(1.0, alpha)) * 255))
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.text(pos, text, font=font, fill=(*color, a), anchor=anchor)
    base.alpha_composite(overlay)


class Assets:
    def __init__(self):
        self.f_title = _load_font(FONT_BOLD, 56)
        self.f_sub = _load_font(FONT_REG, 30)
        self.f_prompt = _load_font(FONT_REG, 34)
        self.f_mono = _load_font(FONT_MONO, 24)
        self.f_mono_sm = _load_font(FONT_MONO, 20)
        self.f_brand = _load_font(FONT_BOLD, 78)

        self.knolling = Image.open(ROOT / "media/readme/dimmer-knolling.png").convert("RGB")
        self.pcb = Image.open(ROOT / "media/readme/dimmer-pcb.png").convert("RGB")
        # Use the clean wide graph-only workflow crop (zero clipped bottom strip, larger legible text)
        self.workflow_canvas = Image.open(ROOT / "media/readme/workflow-loop-crop.png").convert("RGB")
        self.knolling_framed = _fit_contain(self.knolling, pad_x=48, pad_top=178, pad_bot=26)
        self.pcb_framed = _fit_contain(self.pcb, pad_x=32, pad_top=168, pad_bot=20)
        self.iris_dark = Image.open(ROOT / "media/readme/verification_evidence_dark.png").convert("RGB")
        iw, ih = self.iris_dark.size
        # Cleanly crop below the figure's own suptitle (leaving crisp 4 panels without redundant double-title!)
        self.iris_panels_all = _fit_contain(self.iris_dark.crop((0, int(ih * 0.115), iw, int(ih * 0.948))), pad_x=72, pad_top=168, pad_bot=24)
        # Clean top-row crop (Panels a + b complete with their x-axis labels, zero half-sliced lower panels!)
        self.iris_panels_top = _fit_contain(self.iris_dark.crop((0, int(ih * 0.115), iw, int(ih * 0.555))), pad_x=48, pad_top=172, pad_bot=28)

        self.explode_paths = sorted((SCRATCH / "bob_explode_frames").glob("frame_*.png"))
        self.webgpu_paths = sorted((SCRATCH / "clips/webgpu").glob("f_*.png"))
        self.wake_paths = sorted((SCRATCH / "clips/wake").glob("f_*.png"))
        assert len(self.explode_paths) == 60, f"expected 60 explode frames, got {len(self.explode_paths)}"
        assert len(self.webgpu_paths) >= 72, "missing webgpu frames"
        assert len(self.wake_paths) >= 72, "missing wake frames"

        # Preload small 1080p frame pools cleanly in RAM (only ~180 frames -> very fast, zero disk thrash)
        self.explode_imgs = [Image.open(p).convert("RGB") for p in self.explode_paths]
        self.webgpu_imgs = [Image.open(p).convert("RGB") for p in self.webgpu_paths]
        self.wake_imgs = [Image.open(p).convert("RGB") for p in self.wake_paths]

        self.mark_lg = _render_brandmark_rgba(74, (*INK, 255))
        self.mark_sm = _render_brandmark_rgba(24, (*INK_3, 255))
        self.scrim_top = _make_vertical_scrim(220, 215, 0)
        self.scrim_bot = _make_vertical_scrim(220, 0, 225)


def _sample_seq(imgs: list[Image.Image], pos: float) -> Image.Image:
    """Fractional frame lookup with smooth linear blend between adjacent rendered frames."""
    pos = max(0.0, min(len(imgs) - 1.0001, pos))
    i0 = int(math.floor(pos))
    i1 = min(len(imgs) - 1, i0 + 1)
    frac = pos - i0
    if frac < 0.02:
        return imgs[i0]
    if frac > 0.98:
        return imgs[i1]
    return Image.blend(imgs[i0], imgs[i1], frac)


def _place_headline_top(rgba: Image.Image, assets: Assets, line: str, alpha: float, y_offset: float = 0.0,
                        kicker: str = "", accent: tuple[int, int, int] = INK_3):
    if alpha <= 0.005:
        return
    # Soft top scrim so sans-serif type stays razor-legible with generous top safe margin
    scrim = assets.scrim_top
    if alpha < 0.99:
        scrim = scrim.copy()
        a = scrim.getchannel("A").point(lambda v: int(v * alpha))
        scrim.putalpha(a)
    rgba.alpha_composite(scrim, (0, 0))
    if kicker:
        _draw_text_alpha(rgba, (W / 2, 56 + y_offset), kicker, assets.f_mono_sm, accent, alpha * 0.96, anchor="ma")
        _draw_text_alpha(rgba, (W / 2, 88 + y_offset), line, assets.f_title, INK, alpha, anchor="ma")
    else:
        _draw_text_alpha(rgba, (W / 2, 66 + y_offset), line, assets.f_title, INK, alpha, anchor="ma")


def _place_headline_bottom(rgba: Image.Image, assets: Assets, line: str, alpha: float, y_offset: float = 0.0,
                           kicker: str = "", accent: tuple[int, int, int] = INK_3):
    if alpha <= 0.005:
        return
    scrim = assets.scrim_bot
    if alpha < 0.99:
        scrim = scrim.copy()
        a = scrim.getchannel("A").point(lambda v: int(v * alpha))
        scrim.putalpha(a)
    rgba.alpha_composite(scrim, (0, H - scrim.height))
    if kicker:
        _draw_text_alpha(rgba, (W / 2, H - 122 + y_offset), kicker, assets.f_mono_sm, accent, alpha * 0.96, anchor="ma")
        _draw_text_alpha(rgba, (W / 2, H - 90 + y_offset), line, assets.f_title, INK, alpha, anchor="ma")
    else:
        _draw_text_alpha(rgba, (W / 2, H - 98 + y_offset), line, assets.f_title, INK, alpha, anchor="ma")


def make_scene(assets: Assets):
    goal_text = "Desk press dimmer: force touch pad, 5 V to 3.3 V board, printed case"

    def scene(t: float, frame: int) -> np.ndarray:
        f = t * FPS

        # =====================================================================
        # BAR 1 (f 0..143): Real engineering goal prompt -> hardware opens beneath it
        # =====================================================================
        if frame < 144:
            # Hardware reveals smoothly at Beat 3 (f=72) via vertical aperture + settle
            open_p = st.arrive(f, 70, 108)
            img = Image.new("RGBA", (W, H), (*BG, 255))
            if open_p > 0.001:
                hw = _crop_zoom(assets.explode_imgs[0], 0.50, 0.52, st.mix(1.09, 1.01, open_p)).convert("RGBA")
                # Fade + crisp aperture reveal from center
                hw.putalpha(int(round(255 * min(1.0, open_p * 1.15))))
                img.alpha_composite(hw)

            # Real minimal goal input line: centered first, then lifts gently to top reading zone as hardware opens
            prompt_y = st.mix(H * 0.50, 118.0, open_p)
            bar_w = 1320
            bar_h = 80
            bx0 = (W - bar_w) // 2
            by0 = int(round(prompt_y - bar_h / 2))
            prompt_alpha = 1.0 - st.travel(f, 118, 140)
            if prompt_alpha > 0.01:
                ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                d = ImageDraw.Draw(ov)
                a_bg = int(round(220 * prompt_alpha))
                a_ln = int(round(190 * prompt_alpha))
                d.rounded_rectangle([bx0, by0, bx0 + bar_w, by0 + bar_h], radius=14,
                                    fill=(20, 20, 24, a_bg), outline=(66, 68, 78, a_ln), width=2)
                # Type characters smoothly from f=8 to f=66
                typed_n = int(round(len(goal_text) * max(0.0, min(1.0, (f - 8.0) / 56.0))))
                shown = goal_text[:typed_n]
                a_txt = int(round(248 * prompt_alpha))
                d.text((bx0 + 30, prompt_y), shown, font=assets.f_prompt, fill=(*INK, a_txt), anchor="lm")
                # Subtle caret blinks before submission at f=72
                if f < 74 and (int(f // 15) % 2 == 0 or typed_n < len(goal_text)):
                    tw = d.textlength(shown, font=assets.f_prompt)
                    cx = bx0 + 34 + tw
                    d.rectangle([cx, prompt_y - 19, cx + 3, prompt_y + 19], fill=(*ACCENT_BLUE, a_txt))
                img.alpha_composite(ov)

            # Editorial opening phrase "One goal in."
            t_in = st.arrive(f, 10, 28)
            t_out = 1.0 - st.travel(f, 126, 142)
            # Before hardware opens, sits quietly above prompt; after f=72 stays on clean top anchor
            if open_p < 0.01:
                _draw_text_alpha(img, (W / 2, H * 0.50 - 94 + st.mix(14, 0, t_in)), "One goal in.",
                                 assets.f_title, INK, t_in * t_out, anchor="ma")
            else:
                _draw_text_alpha(img, (W / 2, st.mix(H * 0.50 - 94, 24.0, open_p)), "One goal in.",
                                 assets.f_title, INK, t_in * t_out, anchor="ma")
            return np.asarray(img.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 2..3a (f 144..323): Real 60-frame GPU-path-traced Explode of 26 parts
        # =====================================================================
        if frame < 324:
            # Play frames 0 -> 59 smoothly across f=144..294 (2.50 s), hold on full exploded stack 294..323
            p = max(0.0, min(1.0, (f - 144.0) / 148.0))
            seq_idx = p * 59.0
            base = _sample_seq(assets.explode_imgs, seq_idx).convert("RGBA")
            a_in = st.arrive(f, 156, 174)
            a_out = 1.0 - st.travel(f, 306, 322)
            _place_headline_bottom(
                base, assets,
                "26 real parts. CAD, PCB, firmware.",
                a_in * a_out,
                y_offset=st.mix(12, 0, a_in),
                kicker="EXPLODED ASSEMBLY  ·  45 CHECKS PASSED",
                accent=ACCENT_BLUE,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 3b (f 324..431): Knolling / Laid-Out studio bench
        # =====================================================================
        if frame < 432:
            p = st.travel(f, 324, 432, power=1.4)
            base = _crop_zoom(assets.knolling_framed, 0.50, 0.54, st.mix(1.00, 1.035, p)).convert("RGBA")
            a_in = st.arrive(f, 328, 342)
            a_out = 1.0 - st.travel(f, 416, 430)
            _place_headline_top(
                base, assets,
                "Every part laid out. Nothing invented.",
                a_in * a_out,
                y_offset=st.mix(10, 0, a_in),
                kicker="KNOLLING BOM  ·  PETG · BRASS · SILICONE · FR4",
                accent=INK_3,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 4 (f 432..575): STM32G030 + TLV62569 + USB-C 2-layer PCB Macro
        # =====================================================================
        if frame < 576:
            p = st.travel(f, 432, 576, power=1.3)
            base = _crop_zoom(assets.pcb_framed, st.mix(0.49, 0.515, p), st.mix(0.54, 0.52, p), st.mix(1.00, 1.07, p)).convert("RGBA")
            a_in = st.arrive(f, 440, 456)
            a_out = 1.0 - st.travel(f, 558, 574)
            _place_headline_top(
                base, assets,
                "Routed, checked, ready for fab.",
                a_in * a_out,
                y_offset=st.mix(10, 0, a_in),
                kicker="STM32G030  ·  TLV62569  ·  0 UNCONNECTED NETS",
                accent=ACCENT_TEAL,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 5..6 (f 576..863): Real OpenVertical Workflow UI catches -0.045 mm clearance
        # =====================================================================
        if frame < 864:
            # Tight crisp graph-only crop fitted cleanly below top caption zone (zero clipped bottom strip!)
            push = st.travel(f, 648, 744, power=2.0)
            wf_base = _fit_contain(assets.workflow_canvas, pad_x=36, pad_top=176, pad_bot=28)
            if push < 0.005:
                base = wf_base.convert("RGBA")
            else:
                base = _crop_zoom(wf_base, st.mix(0.50, 0.43, push), st.mix(0.50, 0.49, push), st.mix(1.00, 1.14, push)).convert("RGBA")
            if push > 0.01:
                hdr = Image.new("RGBA", (W, 164), (*BG, int(round(244 * push))))
                base.alpha_composite(hdr, (0, 0))

            if frame < 720:
                a_in = st.arrive(f, 584, 600)
                a_out = 1.0 - st.travel(f, 708, 720)
                _place_headline_top(
                    base, assets,
                    "Clearance missed: −0.045 mm.",
                    a_in * a_out,
                    y_offset=st.mix(10, 0, a_in),
                    kicker="SIMULATE CAUGHT A FAILURE",
                    accent=ACCENT_FAIL,
                )
            else:
                a_in = st.arrive(f, 720, 736)
                a_out = 1.0 - st.travel(f, 846, 862)
                _place_headline_top(
                    base, assets,
                    "Sent back to Design. Fixed to +0.15 mm.",
                    a_in * a_out,
                    y_offset=st.mix(10, 0, a_in),
                    kicker="CLOSED FEEDBACK LOOP  ·  RE-VERIFIED",
                    accent=ACCENT_TEAL,
                )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 7 (f 864..1007): MUSICAL LIFT -> Live 6-Field WebGPU Multi-Physics Wall
        # =====================================================================
        if frame < 1008:
            clip_pos = (f - 864.0) * 0.50
            raw = _sample_seq(assets.webgpu_imgs, clip_pos)
            rw, rh = raw.size
            wall_only = raw.crop((int(rw * 0.268), int(rh * 0.118), int(rw * 0.992), int(rh * 0.940)))
            wall_fit = _fit_contain(wall_only, pad_x=44, pad_top=22, pad_bot=168)
            p = st.travel(f, 864, 1008, power=1.2)
            base = _crop_zoom(wall_fit, 0.50, 0.465, st.mix(1.00, 1.035, p)).convert("RGBA")
            a_in = st.arrive(f, 870, 884)
            a_out = 1.0 - st.travel(f, 992, 1006)
            _place_headline_bottom(
                base, assets,
                "Six GPU physics fields. Solved in parallel.",
                a_in * a_out,
                y_offset=st.mix(12, 0, a_in),
                kicker="AERO  ·  10 GHz FDTD  ·  MAGNETICS  ·  MODAL  ·  STRESS  ·  THERMAL",
                accent=ACCENT_ORANGE,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 8 (f 1008..1151): Live 20.4M-Cell Q-Criterion Turbulent Wake
        # =====================================================================
        if frame < 1152:
            clip_pos = (f - 1008.0) * 0.52
            raw = _sample_seq(assets.wake_imgs, clip_pos)
            wake_fit = _fit_contain(raw, pad_x=24, pad_top=18, pad_bot=156)
            p = st.travel(f, 1008, 1152, power=1.2)
            base = _crop_zoom(wake_fit, 0.50, 0.465, st.mix(1.00, 1.05, p)).convert("RGBA")
            a_in = st.arrive(f, 1014, 1028)
            a_out = 1.0 - st.travel(f, 1136, 1150)
            _place_headline_bottom(
                base, assets,
                "20.4M-cell wakes on one laptop GPU.",
                a_in * a_out,
                y_offset=st.mix(12, 0, a_in),
                kicker="NATIVE RUST / WGPU  ·  D3Q27 CUMULANT LBM",
                accent=ACCENT_BLUE,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 9..10 (f 1152..1439): Publication-Grade Iris Verification Evidence
        # =====================================================================
        if frame < 1440:
            # First 1.8 s (1152..1260): all 4 panels clean below header (redundant chart suptitle removed!)
            # Next 3.0 s (1260..1439): crisp crossfade into complete top row (Panels a + b, zero half-sliced lower panels!)
            xf = st.travel(f, 1260, 1304, power=1.6)
            if xf <= 0.005:
                base = assets.iris_panels_all.copy().convert("RGBA")
            elif xf >= 0.995:
                base = assets.iris_panels_top.copy().convert("RGBA")
            else:
                base = Image.blend(assets.iris_panels_all, assets.iris_panels_top, xf).convert("RGBA")

            a_in = st.arrive(f, 1160, 1176)
            a_out = 1.0 - st.travel(f, 1422, 1438)
            _place_headline_top(
                base, assets,
                "Five equations. Every miss stays visible.",
                a_in * a_out,
                y_offset=st.mix(10, 0, a_in),
                kicker="NASA TM 4074  ·  NASA TMR 2DN00  ·  HONEST EVIDENCE LEDGER",
                accent=ACCENT_TEAL,
            )
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 11a (f 1440..1547): Hardware Return — 26 parts snap smoothly back shut!
        # =====================================================================
        if frame < 1548:
            # Reassemble from exploded (59) -> assembled (0) over 72 frames (1440..1512), hold crisp shut 1512..1547
            p = max(0.0, min(1.0, (f - 1440.0) / 72.0))
            seq_idx = (1.0 - p) * 59.0
            base = _sample_seq(assets.explode_imgs, seq_idx).convert("RGBA")
            # Gentle dark breath at very end before BrandMark cut
            fade_end = st.travel(f, 1536, 1548)
            if fade_end > 0.005:
                ov = Image.new("RGBA", (W, H), (*BG, int(round(255 * fade_end))))
                base.alpha_composite(ov)
            return np.asarray(base.convert("RGB"), dtype=np.uint8)

        # =====================================================================
        # BAR 11b..12 (f 1548..1727): Clean Optically-Centered OpenVertical Lockup
        # =====================================================================
        img = Image.new("RGBA", (W, H), (*BG, 255))
        a_mark = st.arrive(f, 1554, 1582)
        a_sub = st.arrive(f, 1580, 1612)

        # Measure true visible width of [BrandMark + gap + "OpenVertical"] for exact optical centering
        tmp = ImageDraw.Draw(img)
        word = "OpenVertical"
        tb = tmp.textbbox((0, 0), word, font=assets.f_brand)
        word_w = tb[2] - tb[0]
        word_h = tb[3] - tb[1]
        gap = 28
        total_w = assets.mark_lg.width + gap + word_w
        start_x = (W - total_w) / 2.0
        cy_lock = H * 0.47 + st.mix(14.0, 0.0, a_mark)

        if a_mark > 0.005:
            mk = assets.mark_lg.copy()
            if a_mark < 0.999:
                mk.putalpha(mk.getchannel("A").point(lambda v: int(v * a_mark)))
            mk_x = int(round(start_x))
            mk_y = int(round(cy_lock - mk.height / 2.0))
            img.alpha_composite(mk, (mk_x, mk_y))
            # Align cap-height optical center of wordmark to mark center
            word_x = start_x + assets.mark_lg.width + gap - tb[0]
            word_y = cy_lock - word_h / 2.0 - tb[1]
            _draw_text_alpha(img, (word_x, word_y), word, assets.f_brand, INK, a_mark, anchor="la")

        if a_sub > 0.005:
            _draw_text_alpha(
                img,
                (W / 2.0, cy_lock + 78 + st.mix(10.0, 0.0, a_sub)),
                "Design.  Simulate.  Verify.",
                assets.f_sub,
                INK_2,
                a_sub,
                anchor="ma",
            )
            _draw_text_alpha(
                img,
                (W / 2.0, cy_lock + 128 + st.mix(8.0, 0.0, a_sub)),
                "Local-first autonomous hardware engineering workbench",
                assets.f_mono_sm,
                INK_3,
                a_sub * 0.85,
                anchor="ma",
            )
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    return scene


def build_audio_and_mix(picture_mp4: Path, out_mp4: Path, cue_log: Path):
    audio_dir = SCRATCH / "audio"
    resonance = str(audio_dir / "scott_buckley_resonance.mp3")
    holga = str(audio_dir / "holga_shutter.ogg")
    pen = str(audio_dir / "pen_click.mp3")
    keys = str(audio_dir / "computer_keyboard.ogg")

    # Beat-locked score: 100.0 BPM (36 f/beat, 144 f/bar).
    # Frame 0 -> 145.311133s; Frame 864 (14.4s) hits the composer's big energy lift at 159.711s!
    # Frame 1296 (21.6s) crossfades cleanly on the downbeat into the natural ending cadence at 254.506836s!
    bed = st.music_cut(
        resonance,
        edits=[(0, 145.311133), (1296, 254.506836)],
        seconds=SECONDS,
        fps=FPS,
        overlap=0.032,
    )

    cues = [
        # Soft tactile typing during opening goal prompt (f=10..66)
        st.Cue(keys, frame=10, hit_ms=320.0, start=0.25, length=0.95, db=-20.0, action="Typing goal prompt", tail=0.08),
        # Beat 3 (f=72): crisp detent click as hardware opens
        st.Cue(pen, frame=72, hit_ms=327.08, start=0.28, length=0.14, db=-14.0, action="Hardware opens"),
        # Bar 2 (f=144): mechanical shutter latch as 26 parts explode apart
        st.Cue(holga, frame=144, hit_ms=381.02, start=0.28, length=0.26, db=-12.5, action="26 parts explode"),
        # Bar 3 Beat 3 (f=324): crisp detent cut to knolling bench
        st.Cue(pen, frame=324, hit_ms=1264.00, start=1.22, length=0.14, db=-15.0, action="Cut to knolling"),
        # Bar 4 (f=432): crisp detent cut to PCB macro
        st.Cue(pen, frame=432, hit_ms=2178.04, start=2.13, length=0.14, db=-15.0, action="Cut to STM32 PCB"),
        # Bar 5 (f=576): mechanical latch entering real Workflow UI
        st.Cue(holga, frame=576, hit_ms=809.15, start=0.72, length=0.22, db=-14.0, action="Enter Workflow failure"),
        # Bar 6 (f=720): crisp click as failure flips to Sent back to Design -> Fixed
        st.Cue(pen, frame=720, hit_ms=5411.00, start=5.36, length=0.14, db=-13.5, action="Loop fixes clearance"),
        # Bar 7 (f=864) intentionally silent — composer's big energy lift drives the WebGPU cut!
        # Bar 9 (f=1152): subtle click into Iris verification evidence
        st.Cue(pen, frame=1152, hit_ms=6246.00, start=6.20, length=0.14, db=-16.0, action="Verification evidence"),
        # Bar 11 Beat 3 (f=1512): decisive mechanical closure right as hardware snaps shut
        st.Cue(holga, frame=1512, hit_ms=381.02, start=0.28, length=0.28, db=-11.5, action="Hardware latches shut"),
    ]
    ducks = [
        (144, 0.08, 0.14, 2.5),
        (576, 0.08, 0.14, 2.5),
        (1512, 0.10, 0.18, 3.0),
    ]

    info = st.finish(
        str(picture_mp4),
        str(out_mp4),
        seconds=SECONDS,
        fps=FPS,
        bed=bed,
        cues=cues,
        ducks=ducks,
        fade=1.4,
        lufs=-14.5,
        log=str(cue_log),
        max_peak=-1.0,
    )
    print("AUDIO MIX RESULT:", json.dumps(info, indent=2), flush=True)
    return cues


def export_readme_gif(master_mp4: Path, out_gif: Path):
    """Build a crisp, GitHub-safe (<7 MB) 720px 8fps README showcase GIF from the master launch film."""
    palette = SCRATCH / "readme_gif_palette.png"
    vf_base = "fps=8,scale=720:-1:flags=lanczos"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(master_mp4),
         "-vf", f"{vf_base},palettegen=max_colors=96:stats_mode=diff", str(palette)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(master_mp4), "-i", str(palette),
         "-lavfi", f"{vf_base} [x]; [x][1:v] paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle", str(out_gif)],
        check=True,
    )
    print(f"README GIF SAVED: {out_gif} ({out_gif.stat().st_size / (1024*1024):.2f} MB)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proof-only", action="store_true", help="Render key stills only for fast inspection")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "media/launch/cinetic_2026")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    assets = Assets()
    scene = make_scene(assets)

    if args.proof_only:
        proof_dir = SCRATCH / "cinetic_proofs"
        proof_dir.mkdir(parents=True, exist_ok=True)
        key_frames = [42, 108, 220, 360, 490, 630, 780, 920, 1060, 1210, 1360, 1500, 1660]
        for idx in key_frames:
            arr = scene(idx / FPS, idx)
            Image.fromarray(arr).save(proof_dir / f"f_{idx:04d}.png")
        print(f"Saved {len(key_frames)} key proof stills to {proof_dir}")
        return

    pic_mp4 = SCRATCH / "openvertical_launch_picture.mp4"
    master_mp4 = args.out_dir / "openvertical_launch_2026.mp4"
    cue_log = SCRATCH / "openvertical_launch_cues.json"
    if master_mp4.exists():
        master_mp4.unlink()
    if pic_mp4.exists():
        pic_mp4.unlink()
    if cue_log.exists():
        cue_log.unlink()

    print(f"Rendering {FRAMES} frames ({SECONDS:.2f}s @ {FPS}fps) to {pic_mp4}...", flush=True)
    st.render(
        scene,
        str(pic_mp4),
        SECONDS,
        width=W,
        height=H,
        fps=FPS,
        samples=1,
        crf=16,
        cuts=CUTS,
        threads=2,
    )
    print("Picture render done. Mixing beat-locked audio & foley...", flush=True)
    cues = build_audio_and_mix(pic_mp4, master_mp4, cue_log)

    # Verify cue sync against encoded master
    matches = st.sync_cues(str(master_mp4), cues, fps=FPS)
    (SCRATCH / "openvertical_launch_sync.json").write_text(json.dumps(matches, indent=2), encoding="utf-8")
    print("Sync check saved.", flush=True)

    # Export README animated preview GIF
    export_readme_gif(master_mp4, ROOT / "media/showcase/openvertical-launch.gif")


if __name__ == "__main__":
    main()
