"""Render continuous 3D GPU path-traced keynote motion clips for the OpenVertical Cinetic launch film.

Generates three 1920x1080 30fps Rec.709 H.264 clips with ZERO static frames using
OpenVertical's own Bob CUDA path tracer (`ovbob`) directly on the real Desk Press Dimmer
`assembly.glb` and `pcb.glb`:
  1. dimmer_explode_to_knoll.mp4 — Assembled -> 26-part Explode -> 3D SLERP morph to Flat Knolling bench
  2. pcb_macro_orbit.mp4         — Continuous low-angle studio macro orbit around populated STM32G030 PCB
  3. dimmer_snap_shut.mp4        — Crisp magnetic reassembly back to closed Desk Press Dimmer
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh
from trimesh import transformations as tf

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend" / "agent_kit"), str(ROOT / "scripts")]
import ovbob  # noqa: E402
from render_dimmer_showcase import (  # noqa: E402
    DEFAULT_RUN,
    STILL,
    _collect_units,
    _export_posed_glb,
    _middle,
    teardown_apart,
    teardown_flat,
)


def _quintic(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * u * (u * (6.0 * u - 15.0) + 10.0)


def _expo_out(u: float, k: float = 6.5) -> float:
    u = max(0.0, min(1.0, u))
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return (1.0 - math.exp(-k * u)) / (1.0 - math.exp(-k))


def _render_frame(
    glb_path: Path,
    out_png: Path,
    *,
    center: np.ndarray,
    dist: float,
    span: float,
    az_deg: float,
    el_deg: float,
    fov: float = 28.0,
    spp: int = 36,
    ground=(0.155, 0.165, 0.185),
    pipe_dir: Path,
    tag: str,
):
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    cam_x = cx + dist * math.cos(el) * math.cos(az)
    cam_y = cy + dist * math.cos(el) * math.sin(az)
    cam_z = cz + dist * math.sin(el)

    key_x = cx + dist * 1.15 * math.cos(az + 0.72)
    key_y = cy + dist * 1.15 * math.sin(az + 0.72)
    key_z = cz + dist * 1.15
    fill_x = cx + dist * 1.35 * math.cos(az - 0.95)
    fill_y = cy + dist * 1.35 * math.sin(az - 0.95)
    fill_z = cz + dist * 0.65
    rim_x = cx - dist * 1.10 * math.cos(az)
    rim_y = cy - dist * 1.10 * math.sin(az)
    rim_z = cz + dist * 0.95

    script = "\n".join(
        [
            f'load("{ovbob._pipe_path(glb_path)}", parts=true)',
            f"ground(color=({ground[0]:.4f}, {ground[1]:.4f}, {ground[2]:.4f}), roughness=0.45)",
            "world(top=(0.19, 0.21, 0.25), horizon=(0.12, 0.13, 0.15), bottom=(0.06, 0.065, 0.075), strength=1.10)",
            f'light("area", at=({key_x:.6g}, {key_y:.6g}, {key_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={20.0 * dist * dist:.6g}, size={span * 1.55:.6g}, color=(1.0, 0.985, 0.96))',
            f'light("area", at=({fill_x:.6g}, {fill_y:.6g}, {fill_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={17.5 * dist * dist:.6g}, size={span * 2.1:.6g}, color=(0.88, 0.93, 1.0))',
            f'light("area", at=({rim_x:.6g}, {rim_y:.6g}, {rim_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={16.0 * dist * dist:.6g}, size={span * 1.3:.6g}, color=(0.94, 0.96, 1.0))',
            f"camera(({cam_x:.6g}, {cam_y:.6g}, {cam_z:.6g}), ({cx:.6g}, {cy:.6g}, {cz:.6g}), fov={fov:.1f})",
            f'render(size=(1920, 1080), spp={spp}, bounces=8, denoise=true, tonemap="agx", ground=true, exposure=0.14, seed=42)',
        ]
    ) + "\n"
    pipe = pipe_dir / f"{tag}.pipe"
    pipe.write_text(script, encoding="utf-8")
    ovbob._run(["render", "--out", str(out_png.resolve()), str(pipe)], prefer_gpu=True)


def _encode_mp4(frame_dir: Path, out_mp4: Path, fps: int = 30):
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(frame_dir / "f_%04d.png"),
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    print(f"ENCODED {out_mp4} ({out_mp4.stat().st_size / (1024*1024):.2f} MB)", flush=True)


def _cam_dist_for_bbox(lo, hi, az_deg: float, el_deg: float, fov: float, fill_frac: float = 0.72) -> tuple[np.ndarray, float, float]:
    c = np.array([(lo[k] + hi[k]) * 0.5 for k in range(3)], dtype=float)
    ext = np.array([hi[k] - lo[k] for k in range(3)], dtype=float)
    az, el = math.radians(az_deg), math.radians(el_deg)
    cam_dir = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
    up_w = np.array([0.0, 0.0, 1.0]) if abs(cam_dir[2]) < 0.995 else np.array([0.0, 1.0, 0.0])
    right = np.cross(up_w, cam_dir)
    right /= np.linalg.norm(right)
    up_c = np.cross(cam_dir, right)
    proj_w = float(np.sum(np.abs(right) * ext))
    proj_h = float(np.sum(np.abs(up_c) * ext))
    proj_d = float(np.sum(np.abs(cam_dir) * ext))
    half_vfov = math.radians(fov * 0.5)
    half_hfov = math.atan(math.tan(half_vfov) * (16.0 / 9.0))
    dist = max((0.5 * proj_h / fill_frac) / math.tan(half_vfov), (0.5 * proj_w / fill_frac) / math.tan(half_hfov)) + 0.35 * proj_d
    return c, dist, float(ext.max())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "media/launch/cinetic-film/public/footage")
    parser.add_argument("--spp", type=int, default=36)
    parser.add_argument("--only", choices=["all", "explode_knoll", "pcb", "snap"], default="all")
    args = parser.parse_args()

    asm_path = args.run / "assembly.glb"
    pcb_path = args.run / "pcb.glb"
    scene = trimesh.load(str(asm_path))
    units = _collect_units(scene)
    print(f"Loaded {len(units)} physical parts from {asm_path}", flush=True)

    p_together = [{"at": _middle(u), "turn": STILL} for u in units]
    p_apart = teardown_apart(units, gap_scale=1.0)
    p_flat = teardown_flat(units, wide_aspect=2.75)

    # Precompute per-part quaternions from STILL -> flat rotation (turn holds columns -> R = turn.T)
    q0 = tf.quaternion_from_matrix(np.eye(4))
    q_flats = []
    for pf in p_flat:
        M1 = np.eye(4)
        M1[:3, :3] = np.array(pf["turn"], dtype=float).T
        q_flats.append(tf.quaternion_from_matrix(M1))

    with tempfile.TemporaryDirectory(prefix="ov_keynote_") as td:
        tdir = Path(td)
        g_asm, g_exp, g_knl = tdir / "asm.glb", tdir / "exp.glb", tdir / "knl.glb"
        _export_posed_glb(scene, units, p_together, g_asm)
        _export_posed_glb(scene, units, p_apart, g_exp)
        _export_posed_glb(scene, units, p_flat, g_knl)

        lo_asm, hi_asm = ovbob._overall_bbox(ovbob.inspect(g_asm))
        lo_exp, hi_exp = ovbob._overall_bbox(ovbob.inspect(g_exp))
        lo_knl, hi_knl = ovbob._overall_bbox(ovbob.inspect(g_knl))
        lo_pcb, hi_pcb = ovbob._overall_bbox(ovbob.inspect(pcb_path))

        # ------------------------------------------------------------------
        # CLIP 1: Assembled -> 26-Part Explode -> 3D SLERP Flat Knolling (135f @ 30fps = 4.5s)
        # ------------------------------------------------------------------
        if args.only in ("all", "explode_knoll"):
            fdir = tdir / "c1"
            fdir.mkdir()
            c_asm, d_asm, s_asm = _cam_dist_for_bbox(lo_asm, hi_asm, -38.0, 26.0, 28.0, fill_frac=0.68)
            c_exp, d_exp, s_exp = _cam_dist_for_bbox(lo_exp, hi_exp, -24.0, 20.0, 27.0, fill_frac=0.72)
            c_knl, d_knl, s_knl = _cam_dist_for_bbox(lo_knl, hi_knl, -90.0, 77.0, 24.0, fill_frac=0.78)
            n_exp = 65
            n_knl = 70
            total = n_exp + n_knl
            for i in range(total):
                if i < n_exp:
                    u = _quintic(i / (n_exp - 1))
                    poses = [
                        {
                            "at": [p_together[k]["at"][j] + (p_apart[k]["at"][j] - p_together[k]["at"][j]) * u for j in range(3)],
                            "turn": STILL,
                        }
                        for k in range(len(units))
                    ]
                    c = c_asm + (c_exp - c_asm) * u
                    dist = d_asm * ((d_exp / d_asm) ** u)
                    span = s_asm + (s_exp - s_asm) * u
                    az = -38.0 + (-24.0 - (-38.0)) * u
                    el = 26.0 + (20.0 - 26.0) * u
                    fov = 28.0 + (27.0 - 28.0) * u
                else:
                    raw_u = (i - n_exp) / (n_knl - 1)
                    u = _quintic(raw_u)
                    # Gentle upward lift arc mid-flight so bottom feet/parts glide cleanly over the floor
                    arc_lift = 0.024 * math.sin(math.pi * u)
                    poses = []
                    for k in range(len(units)):
                        # Slight per-part wave stagger (large bodies settle first, fasteners land right after)
                        st_off = (k % 5) * 0.025
                        uk = _quintic((raw_u - st_off) / max(1.0 - st_off, 1e-4))
                        R = tf.quaternion_matrix(tf.quaternion_slerp(q0, q_flats[k], uk))[:3, :3]
                        at = [
                            p_apart[k]["at"][0] + (p_flat[k]["at"][0] - p_apart[k]["at"][0]) * uk,
                            p_apart[k]["at"][1] + (p_flat[k]["at"][1] - p_apart[k]["at"][1]) * uk + arc_lift * (1.0 - 0.3 * uk),
                            p_apart[k]["at"][2] + (p_flat[k]["at"][2] - p_apart[k]["at"][2]) * uk,
                        ]
                        poses.append({"at": at, "turn": R.T.tolist()})
                    c = c_exp + (c_knl - c_exp) * u
                    dist = d_exp * ((d_knl / d_exp) ** u)
                    span = s_exp + (s_knl - s_exp) * u
                    az = -24.0 + (-90.0 - (-24.0)) * u
                    el = 20.0 + (77.0 - 20.0) * u
                    fov = 27.0 + (24.0 - 27.0) * u

                glb_f = tdir / f"c1_{i:04d}.glb"
                _export_posed_glb(scene, units, poses, glb_f)
                _render_frame(
                    glb_f, fdir / f"f_{i:04d}.png",
                    center=c, dist=dist, span=span, az_deg=az, el_deg=el, fov=fov, spp=args.spp,
                    pipe_dir=tdir, tag=f"c1_{i:04d}",
                )
                glb_f.unlink(missing_ok=True)
                if (i + 1) % 15 == 0 or i == total - 1:
                    print(f"CLIP1 (Explode->Knoll) {i+1}/{total}", flush=True)
            _encode_mp4(fdir, args.out_dir / "dimmer_explode_to_knoll.mp4", fps=30)

        # ------------------------------------------------------------------
        # CLIP 2: Populated STM32G030 PCB Macro 3D Orbit (75f @ 30fps = 2.5s)
        # ------------------------------------------------------------------
        if args.only in ("all", "pcb"):
            fdir = tdir / "c2"
            fdir.mkdir()
            c_pcb, d_pcb_base, s_pcb = _cam_dist_for_bbox(lo_pcb, hi_pcb, 138.0, 34.0, 26.0, fill_frac=0.72)
            n_pcb = 75
            for i in range(n_pcb):
                raw_u = i / (n_pcb - 1)
                # Fast smooth entry slowing gently into a rich gliding orbit (never stops dead!)
                u = 0.25 * raw_u + 0.75 * _expo_out(raw_u, k=3.2)
                az = 114.0 + (162.0 - 114.0) * u
                el = 31.0 + 7.5 * math.sin(math.pi * 0.5 * u)
                dist = d_pcb_base * (1.06 * ((0.90 / 1.06) ** u))
                _render_frame(
                    pcb_path, fdir / f"f_{i:04d}.png",
                    center=c_pcb, dist=dist, span=s_pcb, az_deg=az, el_deg=el, fov=26.0, spp=max(args.spp, 44),
                    pipe_dir=tdir, tag=f"c2_{i:04d}",
                )
                if (i + 1) % 15 == 0 or i == n_pcb - 1:
                    print(f"CLIP2 (PCB Orbit) {i+1}/{n_pcb}", flush=True)
            _encode_mp4(fdir, args.out_dir / "pcb_macro_orbit.mp4", fps=30)

        # ------------------------------------------------------------------
        # CLIP 3: Magnetic Reassembly Snap Shut to Front Ports View (45f @ 30fps = 1.5s)
        # ------------------------------------------------------------------
        if args.only in ("all", "snap"):
            fdir = tdir / "c3"
            fdir.mkdir()
            c_exp, d_exp, s_exp = _cam_dist_for_bbox(lo_exp, hi_exp, 18.0, 22.0, 27.0, fill_frac=0.72)
            c_asm, d_asm, s_asm = _cam_dist_for_bbox(lo_asm, hi_asm, 44.0, 26.0, 28.0, fill_frac=0.68)
            n_snap = 45
            for i in range(n_snap):
                raw_u = i / (n_snap - 1)
                # Snap shut by frame 33, then smooth gliding settle across frames 34..44
                u_parts = _expo_out(min(1.0, raw_u / 0.74), k=6.0)
                u_cam = _expo_out(raw_u, k=4.2)
                e_part = 1.0 - u_parts
                poses = [
                    {
                        "at": [p_together[k]["at"][j] + (p_apart[k]["at"][j] - p_together[k]["at"][j]) * e_part for j in range(3)],
                        "turn": STILL,
                    }
                    for k in range(len(units))
                ]
                c = c_exp + (c_asm - c_exp) * u_cam
                dist = d_exp * ((d_asm / d_exp) ** u_cam)
                span = s_exp + (s_asm - s_exp) * u_cam
                az = 18.0 + (44.0 - 18.0) * u_cam
                el = 22.0 + (26.0 - 22.0) * u_cam
                glb_f = tdir / f"c3_{i:04d}.glb"
                _export_posed_glb(scene, units, poses, glb_f)
                _render_frame(
                    glb_f, fdir / f"f_{i:04d}.png",
                    center=c, dist=dist, span=span, az_deg=az, el_deg=el, fov=28.0, spp=args.spp,
                    pipe_dir=tdir, tag=f"c3_{i:04d}",
                )
                glb_f.unlink(missing_ok=True)
                if (i + 1) % 15 == 0 or i == n_snap - 1:
                    print(f"CLIP3 (Snap Shut) {i+1}/{n_snap}", flush=True)
            _encode_mp4(fdir, args.out_dir / "dimmer_snap_shut.mp4", fps=30)


if __name__ == "__main__":
    main()
