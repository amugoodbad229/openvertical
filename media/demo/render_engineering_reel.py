"""Render a silent 4:55 evidence reel covering all thirteen checks, for Ayman's narration."""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "media" / "demo"
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1920, 1080
BG = "#080b10"
PANEL = "#111722"
LINE = "#293243"
INK = "#f2f3f7"
MUTED = "#9aa7ba"
COPPER = "#e7a36d"
GREEN = "#73d7a1"
FONT = "C:/Windows/Fonts/segoeui.ttf"
BOLD = "C:/Windows/Fonts/segoeuib.ttf"
MONO = "C:/Windows/Fonts/consola.ttf"


def f(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(MONO if mono else BOLD if bold else FONT, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, current = [], ""
    for word in text.split():
        candidate = (current + " " + word).strip()
        if draw.textlength(candidate, font=font) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def base_slide(kicker: str, title: str, subtitle: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    # restrained light pools, matching the workbench palette
    d.ellipse((-340, -420, 820, 360), fill="#0d1420")
    d.ellipse((1380, 740, 2350, 1500), fill="#0d131d")
    d.text((72, 44), kicker, font=f(22, bold=True), fill=COPPER)
    d.text((72, 86), title, font=f(58, bold=True), fill=INK)
    d.text((74, 164), subtitle, font=f(27), fill=MUTED)
    d.line((72, 208, W - 72, 208), fill=LINE, width=2)
    return im, d


def footer(d: ImageDraw.ImageDraw, current: int, total: int) -> None:
    x, y, width = 72, 1038, W - 144
    d.rounded_rectangle((x, y, x + width, y + 6), radius=3, fill="#222b3a")
    d.rounded_rectangle((x, y, x + max(8, round(width * current / total)), y + 6), radius=3, fill=COPPER)
    d.text((x, 1008), "OpenVertical  /  engineering evidence", font=f(17), fill=MUTED)
    d.text((W - 250, 1008), f"{current:02d} / {total:02d}", font=f(17, mono=True), fill=MUTED)


def fit_image(im: Image.Image, path: Path, box: tuple[int, int, int, int]) -> None:
    x, y, w, h = box
    src = Image.open(path).convert("RGB")
    contained = ImageOps.contain(src, (w, h), Image.Resampling.LANCZOS)
    layer = Image.new("RGB", (w, h), "#0b1018")
    layer.paste(contained, ((w - contained.width) // 2, (h - contained.height) // 2))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=20, fill=255)
    im.paste(layer, (x, y), mask)
    ImageDraw.Draw(im).rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=20, outline=LINE, width=2)


def metric_panel(im: Image.Image, title: str, metrics: list[str], note: str) -> None:
    d = ImageDraw.Draw(im)
    x, y, w, h = 1450, 234, 398, 744
    d.rounded_rectangle((x, y, x + w, y + h), radius=20, fill=PANEL, outline=LINE, width=2)
    d.text((x + 28, y + 28), "MEASURED RESULT", font=f(19, bold=True), fill=COPPER)
    cy = y + 72
    for line in metrics:
        wrapped = wrap(d, line, f(29, bold=True), w - 56)
        for row in wrapped:
            d.text((x + 28, cy), row, font=f(29, bold=True), fill=INK)
            cy += 38
        cy += 24
    if cy < y + h - 110:
        d.line((x + 28, y + h - 108, x + w - 28, y + h - 108), fill=LINE, width=1)
        cy = y + h - 88
        for row in wrap(d, note, f(20), w - 56):
            d.text((x + 28, cy), row, font=f(20), fill=MUTED)
            cy += 26


def intro_slide() -> Image.Image:
    im, d = base_slide("FIREWORKS ULTRA-FAST BUILDATHON  /  OPENVERTICAL", "OpenVertical", "13 engineering checks. One workbench.")
    d.text((72, 292), "Ayman Khan", font=f(78, bold=True), fill=INK)
    d.text((74, 394), "Bangladesh", font=f(36), fill=COPPER)
    d.line((74, 462, 780, 462), fill=LINE, width=2)
    d.text((74, 506), "Master's in Robotics", font=f(42, bold=True), fill=INK)
    d.text((74, 566), "Focus: Embodied AI systems", font=f(34), fill=MUTED)
    d.text((74, 632), "Ritsumeikan University, Japan", font=f(34), fill=INK)
    d.text((74, 728), "Background: Mechanical Engineering", font=f(32), fill=MUTED)
    # right panel with one-line scope
    x, y, w, h = 1170, 292, 678, 548
    d.rounded_rectangle((x, y, x + w, y + h), radius=24, fill=PANEL, outline=LINE, width=2)
    d.text((x + 36, y + 38), "WHAT THIS DEMO COVERS", font=f(21, bold=True), fill=COPPER)
    items = ["CAD and DFA", "PCB routing and DRC", "Structural and thermal FEA", "Aerodynamics, magnetics and RF", "CFD, FDTD and contact", "STRING solver and material runs"]
    cy = y + 100
    for i, item in enumerate(items, 1):
        d.text((x + 36, cy), f"{i:02d}", font=f(23, mono=True), fill=COPPER)
        d.text((x + 98, cy - 3), item, font=f(31), fill=INK)
        cy += 66
    footer(d, 0, 15)
    return im


def outro_slide() -> Image.Image:
    im, d = base_slide("OPENVERTICAL  /  VERIFIED REFERENCE EVIDENCE", "13 / 13 checks passed", "498 / 498 assertions in the recorded local run")
    d.text((72, 312), "github.com/amugoodbad229/openvertical", font=f(48, bold=True), fill=COPPER)
    d.text((74, 410), "Built with Codex inside T3 Code", font=f(40), fill=INK)
    d.text((74, 478), "Nexus Auto through ChatGPT", font=f(40), fill=INK)
    d.text((74, 590), "Original code is MIT-licensed. Upstream tools keep their own terms.", font=f(29), fill=MUTED)
    d.text((74, 648), "Saved reference evidence · 20 December 2026", font=f(29), fill=MUTED)
    footer(d, 15, 15)
    return im


TASKS = [
    ("CAD design / B-Rep", "Parametric solid modelling and manufacturability", "engineering_evidence/cad-design.png",
     ["5 / 5 features matched", "STEP volume: 19,775 mm³", "Manufacturable: 8 pass, 0 fail", "Single valid solid"], "AgentCAD check-spec and BaratiLab design audit"),
    ("CAD analysis / Runout DFA", "Clearance, wall thickness and swept disassembly", "engineering_evidence/cad-analysis-runout.png",
     ["Clearance: 0.12 mm", "Minimum wall: 1.50 mm", "Swept withdrawal: PASS", "0 clashes on the variant"], "Runout FP64 geometry checks on the reference assembly"),
    ("ECAD and cross-domain coupling", "From PCB mounting points to mechanical and thermal inputs", "engineering_evidence/ecad-and-coupling.png",
     ["0 native DRC errors", "0 DFM violations", "15 footprints", "15.889 W heat load passed forward"], "Board audit, mounting holes and loss estimates feed the CAD and thermal models"),
    ("Thermal and structural FEA", "Junction temperature, stress margin and heat sensitivity", "engineering_evidence/structural-modal.png",
     ["Tj: 52.92 °C", "Safety factor: 188.62", "1.5× heat probe: 66.87 °C", "GPU fields exported to GLB"], "The baseline exceeded the thermal limit; the variant passes the reference gates"),
    ("Aero, magnetics and RF", "Blade-section aero, coil force and transmission-line response", "engineering_evidence/aero-magnetics-rf.png",
     ["CL 0.562  /  CD 0.119", "Lift-to-drag: 4.73", "Lorentz force: 19.53 N", "Br 1.046 T  ·  S11 −18.82 dB"], "NeuralFoil, AeroSandbox, Magpylib and scikit-rf reference evaluation"),
    ("Mesh convergence / GCI", "Three grids and Richardson extrapolation", "engineering_evidence/mesh-convergence.png",
     ["Fine-grid GCI: 0.082%", "Limit: below 1.5%", "DOFs: 126 / 238 / 462", "Richardson: 52.882 °C"], "The temperature quantity of interest is checked for discretization sensitivity"),
    ("STRING solver verification", "Vibrating-string film chains and the A4 harp", "engineering_evidence/string_chains_report.png",
     ["Four-chain residual: 4.7 × 10⁻¹⁵", "A4 harp: 0.696 µm RMS", "3 film-chain trials", "5 A4 trials"], "STRING solver exercises run through the local verification suite"),
    ("Parallel candidate evaluation", "Two candidates move through the same checks", "engineering_evidence/tasks/08_parallel_candidates.png",
     ["2 candidates evaluated", "21.2 s overlap", "Shared GPU slot serialized", "Baseline FAIL → variant PASS"], "CPU work overlaps while selected GPU stages share one device slot"),
    ("PCB routing and DRC audit", "Independent board checks on both reference candidates", "engineering_evidence/tasks/09_kelvin_pcb_audit.png",
     ["0 violations", "0 unconnected items", "KiCad 10.0.8 · Kelvin 0.2.0", "Board SVG export: 58,779 B"], "Design-rule and connectivity checks; not fabrication sign-off"),
    ("CFD and heat transfer", "Channel flow and transient conduction", "engineering_evidence/openfoam_profiles.png",
     ["Peak flow: 1.45× inlet", "Mean temperature: 350.0 K", "Temperature span: 95.0 K", "160 cells per case"], "OpenFOAM reference cases; not a coupled multi-region CHT model"),
    ("FDTD electromagnetics", "A native two-dimensional Yee-grid propagation check", "engineering_evidence/fdtd_field.png",
     ["Vacuum pulse: 1.026× c", "PEC reflection: −0.53", "Boundary field: 0.0", "200 × 200 vacuum grid"], "A numerical propagation and reflection check, not an RF product simulation"),
    ("MuJoCo rigid-body contact", "Sphere-plane contact and energy dissipation", "engineering_evidence/tasks/12_mujoco_contact.png",
     ["649 contact steps", "Peak force: 306.6 N", "Final height: 0.050 m", "Energy: 4.905 J → 0.488 J"], "A local rigid-body contact verification case"),
    ("STRING World simulations", "Bread tear, water dam break, water pour and filament contact", "string_world_mpm/string_world_simulations_contact_sheet.png",
     ["Bread tear: 2 fragments", "Separation: 0.463 m", "Dam break: 15,058 particles", "Pour: 57,796 · filament: 60 frames"], "Saved material and fluid runs on the local RTX 3060 6 GB"),
]


def main() -> None:
    durations = [15] + [20] * len(TASKS) + [20]
    slides: list[tuple[Image.Image, int, str]] = [(intro_slide(), 15, "intro")]
    for idx, (title, subtitle, rel, metrics, note) in enumerate(TASKS, 1):
        im, d = base_slide(f"OPENVERTICAL  /  ENGINEERING CHECK {idx:02d} OF 13", title, subtitle)
        fit_image(im, ROOT / "runs" / rel, (72, 234, 1340, 744))
        metric_panel(im, title, metrics, note)
        footer(d, idx, 15)
        slides.append((im, 20, f"task_{idx:02d}"))
    slides.append((outro_slide(), 20, "outro"))
    assert sum(d for _, d, _ in slides) == 295
    with tempfile.TemporaryDirectory(prefix="openvertical-reel-") as td:
        tmp = Path(td)
        lines: list[str] = []
        for i, (im, seconds, name) in enumerate(slides):
            path = tmp / f"{i:02d}_{name}.png"
            im.save(path)
            lines += [f"file '{path.as_posix()}'", f"duration {seconds}"]
        lines.append(f"file '{tmp / '14_outro.png'}'")
        concat = tmp / "slides.txt"
        concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = OUT / "openvertical_all_tasks_silent.mp4"
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
                        "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                        "-r", "30", "-t", str(sum(durations)), "-movflags", "+faststart", "-an", str(out)], check=True)
        # contact sheet for a quick visual check
        cols, tw, th = 3, 640, 360
        rows = math.ceil(len(slides) / cols)
        sheet = Image.new("RGB", (cols * tw, rows * th), BG)
        for i, (im, _, _) in enumerate(slides):
            r, c = divmod(i, cols)
            thumb = im.resize((tw, th), Image.Resampling.LANCZOS)
            sheet.paste(thumb, (c * tw, r * th))
        sheet.save(OUT / "all_tasks_contact_sheet.jpg", quality=90)
    print(f"Wrote {OUT / 'openvertical_all_tasks_silent.mp4'}")


if __name__ == "__main__":
    main()
