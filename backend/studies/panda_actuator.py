"""Simulate scripted joint tracking with the Menagerie Panda position actuators."""
from __future__ import annotations
import argparse
import json
import subprocess
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--menagerie", required=True, type=Path)
    p.add_argument("--out", type=Path, default=ROOT / "runs" / "panda_study")
    p.add_argument("--render", action="store_true")
    args = p.parse_args()
    import mujoco
    model_path = Path(args.menagerie) / "franka_emika_panda" / "scene.xml"
    m = mujoco.MjModel.from_xml_path(str(model_path))
    if args.render:
        m.vis.global_.offwidth = 1280
        m.vis.global_.offheight = 720
    d = mujoco.MjData(m)
    mujoco.mj_resetDataKeyframe(m, d, 0)
    mujoco.mj_forward(m, d)
    home = d.qpos[:7].copy()
    hand = m.body("hand").id
    frames = 240
    peak_tau = 0.0
    tracking = []
    torque_trace = []
    path = 0.0
    prev = d.xpos[hand].copy()
    max_dev = 0.0
    renderer = None
    frame_dir = args.out / "frames"
    if args.render:
        from PIL import Image
        frame_dir.mkdir(parents=True, exist_ok=True)
        renderer = mujoco.Renderer(m, height=720, width=1280)
        camera = mujoco.MjvCamera()
        mujoco.mjv_defaultFreeCamera(m, camera)
        camera.distance *= .84
        azimuth = camera.azimuth
    completed = 0
    for frame in range(frames):
        end = round((frame + 1) / (30 * m.opt.timestep))
        for _ in range(completed, end):
            t = d.time
            offset = np.array([
                0.30 * np.sin(2*np.pi*.16*t), 0.08 * np.sin(2*np.pi*.18*t), 0.0,
                0.20 * np.sin(2*np.pi*.19*t), 0.12 * np.sin(2*np.pi*.17*t),
                0.14 * np.sin(2*np.pi*.21*t), 0.18 * np.sin(2*np.pi*.15*t),
            ])
            target = home + offset
            d.ctrl[:7] = np.clip(target, m.actuator_ctrlrange[:7, 0], m.actuator_ctrlrange[:7, 1])
            d.ctrl[7] = m.key_ctrl[0, 7]
            mujoco.mj_step(m, d)
            peak_tau = max(peak_tau, float(np.abs(d.qfrc_actuator[:7]).max()))
            tracking.append(float(np.sqrt(np.mean((target - d.qpos[:7]) ** 2))))
            path += float(np.linalg.norm(d.xpos[hand] - prev))
            prev = d.xpos[hand].copy()
            max_dev = max(max_dev, float(np.abs(d.qpos[:7] - home).max()))
        completed = end
        torque_trace.append(np.abs(d.qfrc_actuator[:7]).copy())
        if renderer is not None:
            camera.azimuth = azimuth - 10 + 20 * frame / (frames - 1)
            renderer.update_scene(d, camera=camera)
            Image.fromarray(renderer.render()).save(frame_dir / f"frame_{frame:03d}.jpg", quality=88)
    if renderer is not None:
        renderer.close()
    summary = {
        "product": "Franka Emika Panda (MuJoCo Menagerie)",
        "duration_s": round(d.time, 6),
        "joints": 7,
        "peak_joint_torque_nm": peak_tau,
        "rms_tracking_error_rad": float(np.sqrt(np.mean(np.square(tracking)))),
        "max_rms_tracking_error_rad": max(tracking),
        "end_effector_path_m": path,
        "max_joint_deviation_rad": max_dev,
        "frames": frames,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    np.savez(args.out / "torque_trace.npz", peak_abs_nm=np.stack(torque_trace), rms_error_rad=np.array(tracking))
    if args.render:
        out = args.out / "replay.mp4"
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-framerate", "30", "-i", str(frame_dir / "frame_%03d.jpg"), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out)], check=True)
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
