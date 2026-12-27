"""Motion: a person's or an animal's movement carried over to a robot, tested in physics, and played back in the 3D view.

    times, points, parents = ovmotion.bvh("walk.bvh")             joint name -> (frames, 3) in metres, Z up; joint -> its parent
    points = ovmotion.refit(points, [("elbow", "shoulder", 0.30)])  same directions, but the robot's own lengths between joints
    qpos, miss = ovmotion.retarget(model, {"gripper": points["hand"]}, times)   joint angles within the limits; miss in metres
    moved = ovmotion.track(model, qpos, times)                    what motors with real limits make of it: .qpos .torque .share .off
    gap = ovmotion.balance(model, qpos, times)                    legged robots: metres the ground force stays inside the feet

    film = ovmotion.Film(model)                                   any MuJoCo model: robot, linkage, gearbox, hand with an object
    for i, t in enumerate(times):
        film.add(t, moved.qpos[i], reference=qpos[i], signals={"Tracking error (mm)": 1000 * moved.off[i]})
    film.save("motion.glb", limits={"Tracking error (mm)": "<= 5"})

The 3D view plays motion.glb with a time line, shows the reference as a ghost and each signal against its limit. A mechanism
without a MuJoCo model is written with `save(path, shapes, poses, times)`. MuJoCo model units are metres, kilograms, seconds.
track() is feed-forward torque with position feedback. It holds arms, hands, legs on a stand and machines. A robot that walks
freely also needs a balancing controller, which it does not have: balance() says whether the motion could stand up at all.
"""

import json
import struct
from types import SimpleNamespace

import numpy as np


# ---------------------------------------------------------------- Where a motion comes from

def bvh(path, scale=0.01):
    """A motion capture file. Most are in centimetres and Y up; the answer is in metres (times `scale`) and Z up."""
    words = open(path, encoding="utf-8", errors="replace").read().split()
    joints, stack, at = [], [], 0
    while words[at] != "MOTION":
        word = words[at]
        if word in ("ROOT", "JOINT", "End"):
            name = words[at + 1] if word != "End" else stack[-1][0] + "_end"
            joints.append([name, stack[-1][0] if stack else None, np.zeros(3), []])
            stack.append(joints[-1])
        elif word == "OFFSET":
            stack[-1][2] = np.array(words[at + 1:at + 4], float)
        elif word == "CHANNELS":
            count = int(words[at + 1])
            stack[-1][3] = words[at + 2:at + 2 + count]
        elif word == "}":
            stack.pop()
        at += 1
    frames, step = int(words[at + 2]), float(words[at + 5])
    table = np.array(words[at + 6:], float).reshape(frames, -1)
    turned, points, column = {}, {}, 0
    for name, parent, offset, channels in joints:
        place, turn = np.tile(offset, (frames, 1)), np.tile(np.eye(3), (frames, 1, 1))
        for channel in channels:
            value, axis = table[:, column], "XYZ".index(channel[0])
            column += 1
            if channel.endswith("position"):
                place[:, axis] = value if parent is None else offset[axis] + value
            else:
                c, s, r = np.cos(np.radians(value)), np.sin(np.radians(value)), np.tile(np.eye(3), (frames, 1, 1))
                a, b = (axis + 1) % 3, (axis + 2) % 3
                r[:, a, a], r[:, a, b], r[:, b, a], r[:, b, b] = c, -s, s, c
                turn = turn @ r
        if parent is None:
            points[name], turned[name] = place, turn
        else:
            points[name] = points[parent] + np.einsum("fij,fj->fi", turned[parent], place)
            turned[name] = turned[parent] @ turn
    up = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]]) * scale
    return np.arange(frames) * step, {n: p @ up for n, p in points.items()}, {n: p for n, p, _, _ in joints}


def refit(points, segments, travel=1.0):
    """The same movement on other proportions. `segments` are (joint, the joint it hangs on, length on the robot), from the
    root outwards. `travel` scales how far everything else moves, usually the robot's leg length over the person's."""
    out = {name: np.asarray(p, float) * travel for name, p in points.items()}
    for name, parent, length in segments:
        way = np.asarray(points[name], float) - points[parent]
        out[name] = out[parent] + length * way / np.linalg.norm(way, axis=1, keepdims=True)
    return out


# ---------------------------------------------------------------- Onto the robot

def _spot(model, name):
    import mujoco

    for kind in (mujoco.mjtObj.mjOBJ_SITE, mujoco.mjtObj.mjOBJ_BODY):
        found = mujoco.mj_name2id(model, kind, name)
        if found >= 0:
            return kind == mujoco.mjtObj.mjOBJ_SITE, found
    raise KeyError(f"The model has no site or body named {name!r}.")


def _place(model, data, name):
    site, i = _spot(model, name)
    return (data.site_xpos if site else data.xpos)[i].copy()


def retarget(model, targets, times, weights=None, start=None, planted=(), smooth=1e-3, rounds=30):
    """Joint positions that bring every named site or body to its target path, frame after frame, within the joint limits.
    `planted` names feet: while one rests on the ground its target stands still, so the robot does not skate.
    `smooth` is how much moving a joint costs, which settles what the targets leave open. Returns qpos and the miss in metres."""
    import mujoco

    data, times = mujoco.MjData(model), np.asarray(times, float)
    data.qpos[:] = model.qpos0 if start is None else start
    targets = {n: np.array(p, float) for n, p in targets.items()}
    for name in planted:
        path = targets[name]
        speed = np.linalg.norm(np.gradient(path[:, :2], times, axis=0), axis=1)
        still = (path[:, 2] < path[:, 2].min() + 0.03) & (speed < 0.25)
        for i in range(1, len(path)):
            if still[i] and still[i - 1]:
                path[i] = path[i - 1]
    names = list(targets)
    spots = [_spot(model, n) for n in names]
    pull = np.repeat([(weights or {}).get(n, 1.0) for n in names], 3)
    limited = [(j, model.jnt_qposadr[j]) for j in range(model.njnt) if model.jnt_limited[j] and model.jnt_type[j] >= 2]
    jacobian, out, miss = np.zeros((3, model.nv)), [], []
    for frame in range(len(times)):
        before = data.qpos.copy()
        for _ in range(rounds if frame else rounds * 10):
            mujoco.mj_kinematics(model, data)
            mujoco.mj_comPos(model, data)
            rows, gaps = [], []
            for name, (site, i) in zip(names, spots):
                (mujoco.mj_jacSite if site else mujoco.mj_jacBody)(model, data, jacobian, None, i)
                rows.append(jacobian.copy())
                gaps.append(targets[name][frame] - (data.site_xpos if site else data.xpos)[i])
            a, gap = np.vstack(rows) * pull[:, None], np.concatenate(gaps) * pull
            back = np.zeros(model.nv)
            if frame:
                mujoco.mj_differentiatePos(model, back, 1.0, data.qpos, before)
            # A joint at its stop leaves the sum, or it would swallow what the others could still do.
            free = np.ones(model.nv, bool)
            for _ in range(4):
                b = a[:, free]
                step = np.zeros(model.nv)
                step[free] = np.linalg.solve(b.T @ b + (smooth**2 + 1e-9) * np.eye(free.sum()), b.T @ gap + smooth**2 * back[free])
                stuck = []
                for j, q in limited:
                    dof, (low, high) = model.jnt_dofadr[j], model.jnt_range[j]
                    if free[dof] and not low - 1e-9 <= data.qpos[q] + step[dof] <= high + 1e-9:
                        data.qpos[q] = np.clip(data.qpos[q] + step[dof], low, high)
                        stuck.append(dof)
                if not stuck:
                    break
                free[stuck] = False
            size = np.abs(step).max()
            mujoco.mj_integratePos(model, data.qpos, step * min(1.0, 0.5 / max(size, 1e-12)), 1.0)
            for j, q in limited:
                data.qpos[q] = np.clip(data.qpos[q], *model.jnt_range[j])
            if size < 1e-6:
                break
        mujoco.mj_kinematics(model, data)
        out.append(data.qpos.copy())
        miss.append([np.linalg.norm(targets[n][frame] - (data.site_xpos if site else data.xpos)[i]) for n, (site, i) in zip(names, spots)])
    return np.array(out), np.array(miss)


def _rates(model, qpos, times):
    import mujoco

    def change(i, j):
        v = np.zeros(model.nv)
        mujoco.mj_differentiatePos(model, v, times[j] - times[i], qpos[i], qpos[j])
        return v

    last = len(times) - 1
    speed = np.array([change(max(i - 1, 0), min(i + 1, last)) for i in range(last + 1)])
    return speed, np.gradient(speed, times, axis=0)


def _limits(model):
    """The most each joint's motors can give, in the joint's own units. A joint with no motor gets none."""
    import mujoco

    most = np.zeros(model.nv)
    for i in range(model.nu):
        if model.actuator_trntype[i] != mujoco.mjtTrn.mjTRN_JOINT:
            raise ValueError("track() needs motors that act on joints. Write the loop for tendons and other drives yourself.")
        joint, gear = model.actuator_trnid[i, 0], abs(model.actuator_gear[i, 0])
        if model.actuator_forcelimited[i]:
            force = np.abs(model.actuator_forcerange[i]).min()
        elif model.actuator_ctrllimited[i] and model.actuator_biastype[i] == mujoco.mjtBias.mjBIAS_NONE:
            force = np.abs(model.actuator_ctrlrange[i]).min() * abs(model.actuator_gainprm[i, 0])
        else:
            force = np.inf
        most[model.jnt_dofadr[joint]] += force * gear
    return most


def track(model, qpos, times, stiffness=400.0, damping=None):
    """The motion as motors drive it: the torque it needs by inverse dynamics, plus feedback on the error (`stiffness` in 1/s2,
    scaled with the inertia at each joint), cut off at the motor limits. Contact, friction and gravity are simulated.
    Returns .qpos, .torque, .share (torque over the motor's limit) per frame and joint, and .off: how far the worst body is off, in metres."""
    import mujoco

    qpos, times = np.asarray(qpos, float), np.asarray(times, float)
    damping = 2 * stiffness**0.5 if damping is None else damping
    speed, push = _rates(model, qpos, times)
    most = _limits(model)
    data, plan = mujoco.MjData(model), mujoco.MjData(model)
    data.qpos[:], data.qvel[:] = qpos[0], speed[0]
    keep = model.opt.disableflags
    out = SimpleNamespace(qpos=[], torque=[], off=[])
    mass, gap = np.zeros((model.nv, model.nv)), np.zeros(model.nv)

    def desired(t):
        i = int(np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 2))
        k = np.clip((t - times[i]) / (times[i + 1] - times[i]), 0, 1)
        q, way = qpos[i].copy(), np.zeros(model.nv)
        mujoco.mj_differentiatePos(model, way, 1.0, qpos[i], qpos[i + 1])
        mujoco.mj_integratePos(model, q, way, k)
        return q, speed[i] * (1 - k) + speed[i + 1] * k, push[i] * (1 - k) + push[i + 1] * k

    frame = 0
    try:
        while frame < len(times):
            t = times[0] + data.time
            q, v, a = desired(t)
            mujoco.mj_differentiatePos(model, gap, 1.0, data.qpos, q)
            wish = a + stiffness * gap + damping * (v - data.qvel)
            mujoco.mj_fwdPosition(model, data)
            mujoco.mj_fwdVelocity(model, data)
            mujoco.mj_fullM(model, data, mass)
            torque = np.clip(mass @ wish + data.qfrc_bias - data.qfrc_passive, -most, most)
            if t >= times[frame] - 1e-9:
                plan.qpos[:] = qpos[frame]
                mujoco.mj_kinematics(model, plan)
                mujoco.mj_kinematics(model, data)
                out.qpos.append(data.qpos.copy())
                out.torque.append(torque.copy())
                out.off.append(np.linalg.norm(data.xipos - plan.xipos, axis=1).max())
                frame += 1
            model.opt.disableflags = keep | mujoco.mjtDisableBit.mjDSBL_ACTUATION
            data.qfrc_applied[:] = torque
            mujoco.mj_step(model, data)
    finally:
        model.opt.disableflags = keep
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.nan_to_num(np.abs(out.torque) / most, nan=0.0)
    return SimpleNamespace(qpos=np.array(out.qpos), torque=np.array(out.torque), share=share, off=np.array(out.off))


def balance(model, qpos, times, ground=0.0, near=0.02):
    """For a robot on its feet (its first joint is free): how far inside its footprint the ground has to push, in metres.
    Below zero no controller can do this motion without tipping. NaN while both feet are in the air."""
    import mujoco
    from scipy.spatial import ConvexHull, QhullError

    qpos, times, data = np.asarray(qpos, float), np.asarray(times, float), mujoco.MjData(model)
    speed, push = _rates(model, qpos, times)
    keep, out = model.opt.disableflags, []
    model.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_CONTACT | mujoco.mjtDisableBit.mjDSBL_ACTUATION
    try:
        for i in range(len(times)):
            data.qpos[:], data.qvel[:], data.qacc[:] = qpos[i], speed[i], push[i]
            mujoco.mj_inverse(model, data)
            force = data.qfrc_inverse[:3]
            turn = data.xmat[model.jnt_bodyid[0]].reshape(3, 3) @ data.qfrc_inverse[3:6]
            low = [p for g in range(model.ngeom) if model.geom_bodyid[g] and model.geom_contype[g] | model.geom_conaffinity[g]
                   for p in _corners(model, data, g) if p[2] < ground + near]
            if len(low) < 3 or force[2] < 1e-6:
                out.append(np.nan)
                continue
            arm = data.qpos[2] - ground
            at = data.qpos[:2] - np.array([turn[1] + arm * force[0], arm * force[1] - turn[0]]) / force[2]
            try:
                sides = ConvexHull(np.array(low)[:, :2]).equations
            except QhullError:
                out.append(np.nan)
                continue
            out.append(-(sides[:, :2] @ at + sides[:, 2]).max())
    finally:
        model.opt.disableflags = keep
    return np.array(out)


def _corners(model, data, g):
    return _shape(model, g).vertices @ data.geom_xmat[g].reshape(3, 3).T + data.geom_xpos[g]


# ---------------------------------------------------------------- The film

_SHAPES = {}


def _shape(model, g):
    """What a geom looks like, around its own centre."""
    import mujoco
    import trimesh

    key = (id(model), g)
    if key in _SHAPES:
        return _SHAPES[key]
    kind, size, G = model.geom_type[g], model.geom_size[g], mujoco.mjtGeom
    if kind == G.mjGEOM_MESH:
        m = model.geom_dataid[g]
        v, f = model.mesh_vertadr[m], model.mesh_faceadr[m]
        shape = trimesh.Trimesh(model.mesh_vert[v:v + model.mesh_vertnum[m]], model.mesh_face[f:f + model.mesh_facenum[m]], process=False)
    elif kind == G.mjGEOM_BOX:
        shape = trimesh.creation.box(size * 2)
    elif kind == G.mjGEOM_CYLINDER:
        shape = trimesh.creation.cylinder(size[0], 2 * size[1], sections=32)
    elif kind == G.mjGEOM_CAPSULE:
        shape = trimesh.creation.capsule(2 * size[1], size[0], count=[24, 12])
        shape.apply_translation([0, 0, -shape.bounds.mean(0)[2]])
    elif kind in (G.mjGEOM_SPHERE, G.mjGEOM_ELLIPSOID):
        shape = trimesh.creation.icosphere(3)
        shape.apply_scale(size[0] if kind == G.mjGEOM_SPHERE else size)
    else:
        raise ValueError(f"No picture for geom type {kind}.")
    _SHAPES[key] = shape
    return shape


class Film:
    """Records a MuJoCo model while it moves. Geoms in group 3 and above are collision shapes by custom and stay out."""

    def __init__(self, model, fps=30):
        import mujoco

        self.model, self.data, self.every = model, mujoco.MjData(model), 1 / fps
        self.times, self.poses, self.ghosts, self.signals = [], [], [], {}
        flat = (mujoco.mjtGeom.mjGEOM_PLANE, mujoco.mjtGeom.mjGEOM_HFIELD)
        solid = [g for g in range(model.ngeom) if model.geom_type[g] not in flat]
        self.geoms = [g for g in solid if model.geom_group[g] < 3] or solid
        self.floor = [g for g in range(model.ngeom) if model.geom_type[g] == flat[0]]

    def _pose(self, qpos):
        import mujoco

        self.data.qpos[:] = qpos
        mujoco.mj_kinematics(self.model, self.data)
        return np.hstack([self.data.xpos, self.data.xquat])

    def add(self, t, qpos, reference=None, signals=None):
        """Call it at every step if that is easier: it keeps `fps` frames for each second."""
        if self.times and t < self.times[-1] + self.every * 0.999:
            return
        self.times.append(float(t))
        self.poses.append(self._pose(qpos))
        if reference is not None:
            self.ghosts.append(self._pose(reference))
        for name, value in (signals or {}).items():
            self.signals.setdefault(name, []).append(float(value))

    def save(self, path, limits=None, extra=({}, {})):
        """`extra`: more shapes and poses, as in save(), at the same moments."""
        import mujoco
        import trimesh

        model, shapes, poses, ghosts = self.model, {}, {}, {}
        track = np.array(self.poses)
        for b in range(model.nbody):
            pieces = []
            for g in self.geoms:
                if model.geom_bodyid[g] == b:
                    shape, place, turn = _shape(model, g).copy(), np.eye(4), np.zeros(9)
                    mujoco.mju_quat2Mat(turn, model.geom_quat[g])
                    place[:3, :3], place[:3, 3] = turn.reshape(3, 3), model.geom_pos[g]
                    material = model.geom_matid[g]
                    pieces.append((shape.apply_transform(place), (model.mat_rgba[material] if material >= 0 else model.geom_rgba[g])[:3]))
            if pieces:
                name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b) or f"Body {b}"
                shapes[name], poses[name] = pieces, track[:, b]
                if self.ghosts and b and np.ptp(track[:, b], axis=0).max() > 1e-6:
                    ghosts[name] = np.array(self.ghosts)[:, b]
        if self.floor and shapes:
            g = self.floor[0]
            mujoco.mj_kinematics(model, self.data)
            spread = track[:, 1:, :2].reshape(-1, 2)
            middle, reach = (spread.min(0) + spread.max(0)) / 2, float(np.ptp(spread, axis=0).max()) / 2 + 0.3
            slab = trimesh.creation.box([2 * reach, 2 * reach, 0.01])
            slab.apply_translation([0, 0, -0.005])
            shapes["Floor"] = [(slab, (0.2, 0.21, 0.24))]
            poses["Floor"] = np.tile([*middle, self.data.geom_xpos[g][2], *self.data.xquat[0]], (len(self.times), 1))
        save(path, shapes | extra[0], poses | extra[1], self.times, ghosts=ghosts, signals=self.signals, limits=limits)


def save(path, shapes, poses, times, ghosts=None, signals=None, limits=None):
    """One GLB with everything in it. shapes: part name -> a trimesh, or a list of (trimesh, (r, g, b)). poses and ghosts: part
    name -> (frames, 7), position in metres and quaternion w x y z, Z up. signals: "Name (unit)" -> one value per frame.
    limits: the same names -> "<= 5" or ">= 0"."""
    import trimesh

    times = np.asarray(times, float) - times[0]
    if len(times) < 2 or (np.diff(times) <= 0).any():
        raise ValueError("A motion needs at least two frames with rising times.")
    for name, values in (signals or {}).items():
        if len(values) != len(times):
            raise ValueError(f"Signal {name!r} has {len(values)} values for {len(times)} frames.")
    if wrong := set(limits or {}) - set(signals or {}):
        raise ValueError(f"No signal is named {sorted(wrong)}.")
    data, views, accessors, meshes, materials, nodes = bytearray(), [], [], [], [], [{"name": "Scene", "rotation": [-(0.5**0.5), 0, 0, 0.5**0.5], "children": []}]
    samplers, channels, colors = [], [], {}

    def put(array, kind, bounds=False):
        array = np.asarray(array)
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": array.nbytes})
        data.extend(array.tobytes())
        accessors.append({"bufferView": len(views) - 1, "componentType": 5125 if array.dtype == np.uint32 else 5126, "count": len(array), "type": kind})
        if bounds:
            accessors[-1].update(min=np.atleast_1d(array.min(0)).tolist(), max=np.atleast_1d(array.max(0)).tolist())
        return len(accessors) - 1

    def paint(color, ghost):
        key = (*(round(float(c) ** 2.2, 4) for c in color), ghost)  # the file wants light, not screen values
        if key not in colors:
            colors[key] = len(materials)
            materials.append({"pbrMetallicRoughness": {"baseColorFactor": [*key[:3], 0.3 if ghost else 1.0], "metallicFactor": 0, "roughnessFactor": 0.85}, **({"alphaMode": "BLEND"} if ghost else {})})
        return colors[key]

    clock, geometry = put(times.astype(np.float32), "SCALAR", True), {}
    for ghost, group in ((False, poses), (True, ghosts or {})):
        for name, path7 in group.items():
            pieces = shapes[name] if isinstance(shapes[name], list) else [(shapes[name], (0.62, 0.66, 0.72))]
            if name not in geometry:
                geometry[name] = []
                for shape, _ in pieces:
                    shape = trimesh.graph.smooth_shade(shape, angle=np.radians(35))
                    geometry[name].append(({"POSITION": put(shape.vertices.astype(np.float32), "VEC3", True), "NORMAL": put(shape.vertex_normals.astype(np.float32), "VEC3")},
                                           put(shape.faces.astype(np.uint32).reshape(-1), "SCALAR")))
            meshes.append({"primitives": [{"attributes": a, "indices": i, "material": paint((0.55, 0.78, 1.0) if ghost else color, ghost)} for (a, i), (_, color) in zip(geometry[name], pieces)]})
            path7 = np.asarray(path7, float)
            if path7.shape != (len(times), 7):
                raise ValueError(f"The path of {name!r} has shape {path7.shape}, not ({len(times)}, 7).")
            turn = path7[:, [4, 5, 6, 3]] / np.linalg.norm(path7[:, 3:], axis=1, keepdims=True)
            flips = np.cumprod(np.r_[1, np.where((turn[1:] * turn[:-1]).sum(1) < 0, -1, 1)])  # q and -q are the same turn: stay on one side
            turn = turn * flips[:, None]
            nodes[0]["children"].append(len(nodes))
            nodes.append({"name": ("Reference " if ghost else "") + name, "mesh": len(meshes) - 1, "translation": path7[0, :3].tolist(), "rotation": turn[0].tolist()})
            for what, values, kind in (("translation", path7[:, :3], "VEC3"), ("rotation", turn, "VEC4")):
                if np.ptp(values, axis=0).max() > 1e-9:
                    samplers.append({"input": clock, "output": put(values.astype(np.float32), kind), "interpolation": "LINEAR"})
                    channels.append({"sampler": len(samplers) - 1, "target": {"node": len(nodes) - 1, "path": what}})
    if not channels:
        raise ValueError("Nothing moves in this motion.")
    told = [{"name": n, "values": [None if not np.isfinite(v) else round(float(v), 6) for v in values], **({"limit": limits[n]} if n in (limits or {}) else {})} for n, values in (signals or {}).items()]
    doc = {"asset": {"version": "2.0", "generator": "OpenVertical"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "meshes": meshes, "materials": materials,
           "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(data)}],
           "animations": [{"name": "Motion", "samplers": samplers, "channels": channels, "extras": {"times": [round(float(t), 6) for t in times], "signals": told}}]}
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as out:
        out.write(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(data)))
        out.write(struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(data), b"BIN\0") + data)
