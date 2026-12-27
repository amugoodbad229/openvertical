"""Run a native Newton XPBD rigid contact validation on Warp CUDA."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import newton
import numpy as np
import warp as wp

OUT = Path(__file__).resolve().parents[2] / "runs/newton_contact"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    wp.init()
    with wp.ScopedDevice("cuda:0"):
        builder = newton.ModelBuilder()
        builder.add_ground_plane()
        rz = .12
        half_height = .10
        sphere = builder.add_body(xform=wp.transform(wp.vec3(-.4,0,.62),wp.quat_identity()),label="sphere")
        block = builder.add_body(xform=wp.transform(wp.vec3(.4,0,.62),wp.quat_identity()),label="block")
        builder.add_shape_sphere(sphere,radius=rz)
        builder.add_shape_box(block,hx=.15,hy=.12,hz=half_height)
        model = builder.finalize()
        solver = newton.solvers.SolverXPBD(model,iterations=10)
        collision = newton.CollisionPipeline(model)
        contacts = collision.contacts()
        state, updated = model.state(),model.state()
        control = model.control()
        trace = []
        dt = 1/240
        for step in range(481):
            state.clear_forces()
            collision.collide(state,contacts)
            if step%4==0:
                trace.append([round(step*dt,6),*[float(x) for x in state.body_q.numpy()[:,2]],int(contacts.rigid_contact_count.numpy()[0])])
            if step==480:
                break
            solver.step(state,updated,control,contacts,dt)
            state,updated = updated,state
        z = state.body_q.numpy()[:,2]
        speed = np.linalg.norm(state.body_qd.numpy(),axis=1)
        if (not np.isfinite(trace).all() or not np.allclose(z,[rz,half_height],atol=.012)
                or speed.max()>.12 or max(row[-1] for row in trace)<2):
            raise RuntimeError(f"Rigid contact checks failed: {z=} {speed=}")
    args.out.mkdir(parents=True,exist_ok=True)
    payload={"engine":"Newton SolverXPBD + Warp","newton_version":newton.__version__,"warp_version":wp.__version__,
             "device":"cuda:0","duration_s":2,"sphere_radius_m":rz,"block_half_height_m":half_height,
             "sphere_final_m":float(z[0]),"block_final_m":float(z[1]),"max_final_speed":float(speed.max()),
             "peak_contacts":max(row[-1] for row in trace),"trace":trace,"passed":True}
    (args.out/"summary.json").write_text(json.dumps(payload,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in payload.items() if k!="trace"},indent=2))


if __name__ == "__main__":
    main()
