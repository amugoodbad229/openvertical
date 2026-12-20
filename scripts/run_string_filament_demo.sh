#!/bin/sh
# Real CPU STRING World filament contact extension: build in /tmp, keep
# vendor read-only, and write a short pull/release simulation to /out.
set -eu
apt-get update -qq
apt-get install -y -qq g++ libeigen3-dev python3-dev python3-numpy python3-pybind11 python3-matplotlib >/dev/null
mkdir -p /tmp/filament /out
cp -a /vendor/filament_contact/. /tmp/filament/
cd /tmp/filament
sed -i 's/\r$//' build.sh
PYTHON_EXE=python3 /bin/bash build.sh /out/build >/out/build.log 2>&1
cat > /tmp/demo.py <<'PY'
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.animation import PillowWriter
from filament_contact import World

out = Path("/out")
def tool(x=0, gap=0.30, height=10):
    return np.r_[x, 0, height, np.eye(3).ravel(), gap][None, :]
def pads(mu=0.82, spin=0.2):
    return np.array([[0.75, 0.28, 0.54, 0.08, mu, 630, 2600, spin]])

w = World()
w.dt = 1 / 720
count = 27
w.points([[0, 0, 10 + i * 0.4, 1e-7, 0.18] for i in range(-count, 1)])
w.cable(count + 1, 0.4, 1200, 0.012, 0.4, 520)
w.setg(0, 0, 0)  # isolate the contact-driven pull from free fall
w.start(tool(), pads())
frames, tensions = [], []
for step in range(60):
    w.advance(tool(2.0, gap=0.30), 4)
    frames.append(("pull", step, w.positions().copy()))
    tensions.append(float(np.max(np.abs(w.tension()))))
np.savez(out / "filament_trace.npz", positions=np.stack([f[2] for f in frames]), tensions=np.array(tensions))

fig, ax = plt.subplots(figsize=(7.2, 4.8), constrained_layout=True)
fig.patch.set_facecolor("#101116"); ax.set_facecolor("#101116")
def draw(index):
    ax.clear(); ax.set_facecolor("#101116")
    phase, step, p = frames[index]
    ax.plot(p[:, 0], p[:, 2], "-o", color="#b4a9fa", lw=2, ms=3)
    offset = 2.0 * (step + 1) / 60
    ax.axvline(offset - 0.28, color="#f18d8b", alpha=.55); ax.axvline(offset + 0.28, color="#f18d8b", alpha=.55)
    ax.set_xlim(-1.0, 3.2); ax.set_ylim(8.4, 21.2)
    ax.set_title(f"STRING World · filament contact · {phase} {step + 1}/60", color="#efeff5")
    ax.set_xlabel("x (mm)", color="#a0a0b2"); ax.set_ylabel("z (mm)", color="#a0a0b2")
    ax.tick_params(colors="#a0a0b2"); ax.grid(alpha=.18, color="#8b8b9f")
    for spine in ax.spines.values(): spine.set_color("#414152")
    return []

writer = PillowWriter(fps=12)
with writer.saving(fig, str(out / "filament_contact.gif"), dpi=110):
    for i in range(0, len(frames), 2):
        draw(i); writer.grab_frame()

select = [0, 10, 20, 30, 40, 50, 55, 59]
fig2, axes = plt.subplots(2, 4, figsize=(12, 5.2), constrained_layout=True)
fig2.patch.set_facecolor("#101116")
for ax2, idx in zip(axes.ravel(), select):
    phase, step, p = frames[idx]
    ax2.set_facecolor("#101116") if hasattr(ax2, "set_facecolor") else None
    ax2.set_facecolor("#101116"); ax2.plot(p[:, 0], p[:, 2], "-o", color="#b4a9fa", lw=1.5, ms=2)
    offset = 2.0 * (step + 1) / 60
    ax2.axvline(offset - 0.28, color="#f18d8b", alpha=.5); ax2.axvline(offset + 0.28, color="#f18d8b", alpha=.5)
    ax2.set_xlim(-1.0, 3.2); ax2.set_ylim(8.4, 21.2); ax2.set_title(f"{phase} {step + 1}", color="#efeff5", fontsize=10)
    ax2.tick_params(colors="#a0a0b2", labelsize=8); ax2.grid(alpha=.18, color="#8b8b9f")
    for spine in ax2.spines.values(): spine.set_color("#414152")
axes.ravel()[-1].axis("off")
fig2.savefig(out / "filament_contact_sheet.png", dpi=150)
summary = {
    "engine": "STRING World FEM filament_contact (CPU pybind11/C++17)",
    "frames": len(frames),
    "nodes": int(frames[0][2].shape[0]),
    "dt_s": w.dt,
    "pull_max_tension_mn": max(tensions),
    "pull_final_x_mm": float(frames[59][2][-1, 0]),
    "pull_final_z_mm": float(frames[-1][2][-1, 2]),
    "finite": bool(np.isfinite(np.stack([f[2] for f in frames])).all()),
}
(out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary))
PY
PYTHONPATH=/out/build python3 -B /tmp/demo.py
