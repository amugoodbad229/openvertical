"""MuJoCo rigid-body contact verification for OpenVertical.

Runs a free sphere dropping onto a frictional plane and records contact forces,
penetration, settling height and energy dissipation.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import mujoco
import numpy as np

XML = """<mujoco>
  <option timestep="0.002" gravity="0 0 -9.81"/>
  <worldbody>
    <geom name="floor" type="plane" size="2 2 0.1" friction="0.8 0.02 0.002"/>
    <body name="ball" pos="0 0 0.5">
      <freejoint/>
      <geom name="sphere" type="sphere" size="0.05" mass="1" friction="0.8 0.02 0.002"/>
    </body>
  </worldbody>
</mujoco>"""


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    summary_path = Path(payload.get("summary_path") or "runs/engineering_tasks/contact_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    model = mujoco.MjModel.from_xml_string(XML)
    data = mujoco.MjData(model)
    initial_energy = float(data.qpos[2] * 9.81)
    min_z = 9.0
    contact_steps = 0
    max_force = 0.0
    final_x = 0.0
    final_y = 0.0
    for _ in range(800):
        mujoco.mj_step(model, data)
        min_z = min(min_z, float(data.qpos[2]))
        if data.ncon > 0:
            contact_steps += 1
            for index in range(data.ncon):
                force = np.zeros(6, dtype=np.float64)
                mujoco.mj_contactForce(model, data, index, force)
                max_force = max(max_force, float(force[0]))
        final_x, final_y = float(data.qpos[0]), float(data.qpos[1])
    final_height = float(data.qpos[2])
    final_energy = 0.5 * float(np.dot(data.qvel[:3], data.qvel[:3])) + 9.81 * final_height
    result = {
        "engine": f"MuJoCo {mujoco.__version__}",
        "status": "passed" if contact_steps > 100 and max_force > 100 and 0.045 <= final_height <= 0.055 and math.hypot(final_x, final_y) < 1e-3 and final_energy < initial_energy else "failed",
        "contact_steps": contact_steps,
        "min_sphere_center_z_m": min_z,
        "max_contact_force_n": max_force,
        "final_center_z_m": final_height,
        "final_velocity_mps": [float(v) for v in data.qvel[:3]],
        "final_xy_drift_m": math.hypot(final_x, final_y),
        "initial_energy_j": initial_energy,
        "final_energy_j": final_energy,
    }
    summary_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
