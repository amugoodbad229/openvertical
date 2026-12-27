"""Bob (https://github.com/bndrwe/bob) — photoreal GPU/CPU path-tracing renderer and animator for CAD, PCB, and full assemblies.

Wraps the standalone `bob` / `bob-gpu` binary in `~/.openvertical/toolbox/bob` so agents and scripts can:
- `render(model, out_png, ...)`       -> studio photoreal PNG of any GLB/STL/OBJ/3MF assembly, CAD part, or PCB
- `turntable(model, out_media, ...)`  -> 360-degree orbiting animation (.gif, .y4m, or .mp4 via ffmpeg)
- `draw(model, out_svg)`              -> 3-view orthographic hidden-line engineering drawing (.svg)
- `inspect(model)`                    -> fast millisecond JSON geometry / bounding-box / solid diagnostics
- `eval_script(script, ...)`          -> run any custom Bob-Pipe (.pipe) modeling, material, or animation script
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

BOX = Path.home() / ".openvertical" / "toolbox" / "bob"


def _find_binary(prefer_gpu: bool = True) -> tuple[Path, bool]:
    """Return (executable_path, is_gpu_binary). Automatically falls back to CPU `bob` if GPU binary is unavailable."""
    ext = ".exe" if os.name == "nt" else ""
    roots = [
        Path(os.environ["OPENVERTICAL_BOB"]) if os.environ.get("OPENVERTICAL_BOB") else None,
        Path(os.environ["OPENVERTICAL_TOOL"]) if os.environ.get("OPENVERTICAL_TOOL") else None,
        BOX,
    ]
    allow_gpu = prefer_gpu and os.environ.get("OPENVERTICAL_NO_GPU") != "1"
    if allow_gpu:
        for root in filter(None, roots):
            gpu_exe = root / f"bob-gpu{ext}"
            if gpu_exe.is_file():
                return gpu_exe, True
        if found := shutil.which(f"bob-gpu{ext}") or shutil.which("bob-gpu"):
            return Path(found), True
    for root in filter(None, roots):
        exe = root / f"bob{ext}"
        if exe.is_file():
            return exe, False
    if found := shutil.which(f"bob{ext}") or shutil.which("bob"):
        return Path(found), False
    raise FileNotFoundError("Bob renderer not found. Expected bob.exe/bob in ~/.openvertical/toolbox/bob or PATH.")


def _run(args: list[str], cwd: Path | None = None, prefer_gpu: bool = True, timeout: int = 600) -> subprocess.CompletedProcess:
    exe, is_gpu = _find_binary(prefer_gpu=prefer_gpu)
    cmd = [str(exe), *args]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 and is_gpu and prefer_gpu:
        # Seamless fallback to CPU multi-core renderer if GPU driver fails
        cpu_exe, _ = _find_binary(prefer_gpu=False)
        proc = subprocess.run(
            [str(cpu_exe), *[a for a in args if a != "--gpu"]],
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip()[-500:]
        raise RuntimeError(f"bob failed ({proc.returncode}): {msg}")
    return proc


def inspect(model_path: str | Path) -> dict:
    """Return Bob's fast JSON geometry diagnostics (parts, faces, watertight, volume, bbox_min/max)."""
    path = Path(model_path).resolve()
    proc = _run(["inspect", "--json", str(path)], prefer_gpu=False)
    return json.loads(proc.stdout)


def _overall_bbox(info: dict) -> tuple[list[float], list[float]]:
    parts = info.get("parts") or {}
    if not parts:
        return [-0.5, -0.5, 0.0], [0.5, 0.5, 1.0]
    lo = [min(p["bbox_min"][i] for p in parts.values()) for i in range(3)]
    hi = [max(p["bbox_max"][i] for p in parts.values()) for i in range(3)]
    return lo, hi


def _pipe_path(path: Path) -> str:
    return path.resolve().as_posix().replace('"', '\\"')


def _studio_script(
    model_path: Path,
    size: tuple[int, int] = (1280, 720),
    spp: int = 64,
    elevation_deg: float = 34.0,
    azimuth_deg: float = -38.0,
    fov: float = 34.0,
    yup: bool | None = None,
    photo_mode: bool = False,
    studio: bool = True,
    ground_color: tuple[float, float, float] = (0.14, 0.145, 0.16),
    material: str | None = None,
    frames: int = 1,
    fps: int = 24,
    orbit: bool = False,
    shutter: float = 0.0,
) -> str:
    info = inspect(model_path)
    lo, hi = _overall_bbox(info)
    cx = 0.5 * (lo[0] + hi[0])
    cy = 0.5 * (lo[1] + hi[1])
    cz = 0.5 * (lo[2] + hi[2])
    span = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-4)
    # Camera distance so the whole CAD/PCB assembly fills ~72% of the frame cleanly
    dist = 0.54 * span / math.tan(math.radians(fov * 0.5))
    elev = math.radians(elevation_deg)
    az0 = math.radians(azimuth_deg)
    r_xy = dist * math.cos(elev)
    cam_z = cz + dist * math.sin(elev)

    # Note: Bob's `load()` already converts GLB Y-up into Z-up automatically; only pass yup= when explicitly asked.
    yup_arg = "" if yup is None else f", yup={'true' if yup else 'false'}"
    if material:
        body_line = f'design = load("{_pipe_path(model_path)}"{yup_arg}) | mat("{material}")'
    else:
        # Statement form `load(..., parts=true)` preserves every part name & PBR material (soldermask, copper, gold, anodized CAD, etc.)!
        body_line = f'load("{_pipe_path(model_path)}", parts=true{yup_arg})'

    if orbit and frames > 1:
        dur = frames / max(fps, 1)
        cam_line = (
            f"camera(({cx:.6g} + {r_xy:.6g}*cos({az0:.6f} + 2*pi*t/{dur:.6f}), "
            f"{cy:.6g} + {r_xy:.6g}*sin({az0:.6f} + 2*pi*t/{dur:.6f}), {cam_z:.6g}), "
            f"({cx:.6g}, {cy:.6g}, {cz:.6g}), fov={fov:.1f})"
        )
    else:
        cam_x = cx + r_xy * math.cos(az0)
        cam_y = cy + r_xy * math.sin(az0)
        cam_line = f"camera(({cam_x:.6g}, {cam_y:.6g}, {cam_z:.6g}), ({cx:.6g}, {cy:.6g}, {cz:.6g}), fov={fov:.1f})"

    r_w, r_h = size
    anim_opts = f", frames={frames}, fps={fps}, shutter={shutter}" if frames > 1 else ""
    if photo_mode:
        render_line = f"photo(size=({r_w}, {r_h}), spp={spp}, denoise=true{anim_opts})"
        ground_line = ""
        fill_line = ""
    else:
        studio_arg = ", studio=true" if studio else ""
        ground_line = f"ground(color=({ground_color[0]:.3f}, {ground_color[1]:.3f}, {ground_color[2]:.3f}), roughness=0.40)"
        # Subtle camera-side fill card lifts dark enclosure walls cleanly off the studio floor shadow
        fx = cx + r_xy * math.cos(az0 + 0.55) * 1.15
        fy = cy + r_xy * math.sin(az0 + 0.55) * 1.15
        fz = cz + span * 0.85
        fill_line = f'light("area", at=({fx:.6g}, {fy:.6g}, {fz:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={10.0 * dist * dist:.6g}, size={span * 1.4:.6g}, color=(0.92, 0.95, 1.0))'
        render_line = (
            f'render(size=({r_w}, {r_h}), spp={spp}, bounces=8, denoise=true, tonemap="agx"'
            f"{studio_arg}, ground=true{anim_opts})"
        )

    return "\n".join(line for line in [body_line, ground_line, fill_line, cam_line, render_line] if line) + "\n"


def render(
    model_path: str | Path,
    out_png: str | Path,
    *,
    size: tuple[int, int] = (1280, 720),
    spp: int = 96,
    elevation_deg: float = 34.0,
    azimuth_deg: float = -38.0,
    fov: float = 34.0,
    yup: bool | None = None,
    photo_mode: bool = False,
    studio: bool = True,
    material: str | None = None,
    gpu: bool = True,
) -> Path:
    """Path-trace a photoreal studio PNG of any CAD, PCB, or full assembly model using Bob."""
    src = Path(model_path).resolve()
    dst = Path(out_png).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    script = _studio_script(
        src, size=size, spp=spp, elevation_deg=elevation_deg, azimuth_deg=azimuth_deg,
        fov=fov, yup=yup, photo_mode=photo_mode, studio=studio, material=material,
    )
    with tempfile.TemporaryDirectory(prefix="ovbob_") as td:
        pipe = Path(td) / "scene.pipe"
        pipe.write_text(script, encoding="utf-8")
        args = ["render", "--out", str(dst), str(pipe)]
        if not gpu:
            args.insert(1, "--cpu")
        _run(args, prefer_gpu=gpu)
    return dst


def turntable(
    model_path: str | Path,
    out_media: str | Path,
    *,
    frames: int = 72,
    fps: int = 24,
    size: tuple[int, int] = (1280, 720),
    spp: int = 32,
    elevation_deg: float = 34.0,
    fov: float = 34.0,
    yup: bool | None = None,
    studio: bool = True,
    material: str | None = None,
    gpu: bool = True,
) -> Path:
    """Render a smooth 360-degree path-traced turntable animation (.gif, .y4m, or .mp4 via ffmpeg)."""
    src = Path(model_path).resolve()
    dst = Path(out_media).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    script = _studio_script(
        src, size=size, spp=spp, elevation_deg=elevation_deg, azimuth_deg=-38.0,
        fov=fov, yup=yup, studio=studio, material=material, frames=frames, fps=fps, orbit=True,
    )
    with tempfile.TemporaryDirectory(prefix="ovbob_anim_") as td:
        pipe = Path(td) / "orbit.pipe"
        pipe.write_text(script, encoding="utf-8")
        want_mp4 = dst.suffix.lower() == ".mp4"
        bob_out = Path(td) / "orbit.y4m" if want_mp4 else dst
        args = ["render", "--out", str(bob_out), str(pipe)]
        if not gpu:
            args.insert(1, "--cpu")
        _run(args, prefer_gpu=gpu, timeout=900)
        if want_mp4:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise RuntimeError("ffmpeg is required to encode .mp4 from Bob's .y4m output; use .gif or .y4m instead.")
            subprocess.run(
                [ffmpeg, "-y", "-i", str(bob_out), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(dst)],
                check=True, stdin=subprocess.DEVNULL, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    return dst


def draw(model_path: str | Path, out_svg: str | Path, *, yup: bool | None = None) -> Path:
    """Write a front/right/top orthographic hidden-line engineering drawing (.svg) of any model."""
    src = Path(model_path).resolve()
    dst = Path(out_svg).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    yup_arg = "" if yup is None else f", yup={'true' if yup else 'false'}"
    with tempfile.TemporaryDirectory(prefix="ovbob_draw_") as td:
        pipe = Path(td) / "draw.pipe"
        pipe.write_text(f'load("{_pipe_path(src)}", parts=true{yup_arg})\n', encoding="utf-8")
        _run(["eval", "-q", "--draw", str(dst), str(pipe)], prefer_gpu=False)
    return dst


def eval_script(script_text: str, out_files: dict[str, str | Path] | None = None, *, gpu: bool = True) -> dict:
    """Evaluate a raw Bob-Pipe script and return its JSON diagnostics."""
    with tempfile.TemporaryDirectory(prefix="ovbob_eval_") as td:
        pipe = Path(td) / "custom.pipe"
        pipe.write_text(script_text, encoding="utf-8")
        args = ["eval", "--json"]
        for flag, target in (out_files or {}).items():
            args.extend([flag, str(Path(target).resolve())])
        args.append(str(pipe))
        proc = _run(args, prefer_gpu=gpu)
        return json.loads(proc.stdout)


def _self_test():
    with tempfile.TemporaryDirectory(prefix="ovbob_test_") as td:
        td_path = Path(td)
        out_png = td_path / "check.png"
        out_glb = td_path / "check.glb"
        res = eval_script(
            'part = box(0.08, 0.06, 0.02, z0=0) | bevel(all, 0.003, segs=3) | cut(cyl(0.012, 0.04, z0=-0.01)) | mat("aluminum")\n'
            "render(size=(320, 240), spp=8, denoise=true)\n",
            out_files={"--out": out_glb, "--render": out_png},
        )
        assert res.get("ok"), f"bob eval failed: {res}"
        assert out_glb.is_file() and out_glb.stat().st_size > 100
        assert out_png.is_file() and out_png.stat().st_size > 100
        info = inspect(out_glb)
        assert info.get("ok"), f"bob inspect failed: {info}"
        print(f"ovbob ok: {len(info['parts'])} part(s), png={out_png.stat().st_size} B, glb={out_glb.stat().st_size} B")


if __name__ == "__main__":
    _self_test()
