"""Any humanoid robot, from its model file to doing a movement in physics.

    robot = ovrobots.load("unitree_h1")             a robot of MuJoCo Menagerie, by name, or your own: an .xml, a .urdf, a .zip or a folder
    plan = ovperson.robot_motion(robot, seen)       a person's movement on this robot's proportions, within its joint limits
    ran = ovrobots.follow(robot, plan)              the robot does it in physics, with nothing holding it
    ovperson.film(robot, plan, ran, "motion.glb")   the 3D view plays it, with the plan as a ghost

    ovrobots.names("arm")                           what Menagerie has: arms, hands, quadrupeds, drones, grippers and more
    spec = ovrobots.spec("franka_fr3")              the model of any of them, to put into your own scene with mujoco.MjSpec

load() needs no names: hips, knees, ankles, shoulders, elbows and hands are found from how the body is built. The neck and the fingers
are held still. follow() needs no training. At every moment it works out the next half second on a copy of the robot (iterative LQR
through the contacts) and starts on the best plan it found. It sees the whole state of the simulated robot, which no real robot can
measure so well, so a pass says that this body and these motors can do the movement. It is not the program to run on the machine.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import zipfile

import numpy as np

FPS = 50
SOFT, GRIP = [0, 0.95, 0.005, 0.5, 2], 0.8  # soles and floor give a few millimetres, like rubber
STEP, AHEAD = 0.01, 48  # the planner's own time step, and how many of them it looks ahead


# ---------------------------------------------------------------- Models

def _menagerie():
    os.environ.setdefault("MENAGERIE_CACHE_DIR", str(Path.home() / ".openvertical/toolbox/menagerie"))
    import mujoco_menagerie

    return mujoco_menagerie


def names(kind=None):
    """name -> (what it is called, its kind, its license)."""
    return {r.name: (r.display_name, r.category, r.license) for r in _menagerie().robots(kind)}


def spec(model):
    """A mujoco.MjSpec of a Menagerie name, or of a file, a folder or a .zip with an .xml or .urdf in it."""
    import mujoco

    path = Path(model)
    if not path.exists():
        shop = _menagerie()
        try:
            robot = shop.get(str(model))
        except (KeyError, ValueError):
            raise ValueError(f"There is no robot named {model!r} in MuJoCo Menagerie, and no such file.") from None
        return mujoco.MjSpec.from_file(str(robot.path() / robot.entry(robot.default_model).file))
    if path.suffix.lower() == ".zip":
        path = _unpack(path)
    if path.is_dir():
        path = _main_file(path)
    if path.suffix.lower() == ".urdf":
        return _urdf(path)
    try:
        return mujoco.MjSpec.from_file(str(path))
    except ValueError as problem:
        raise ValueError(f"MuJoCo can't read {path.name}: {str(problem)[:200]}") from None


def _unpack(path):
    into = path.with_suffix("")
    with zipfile.ZipFile(path) as packed:
        if sum(i.file_size for i in packed.infolist()) > 2 * 10**9:
            raise ValueError("This robot is larger than 2 GB.")
        packed.extractall(into)  # keeps every file inside the folder
    return into


def _main_file(folder):
    """The file with the robot in it: not a scene around it, not a part. The one with the most joints."""
    found = [p for end in ("*.xml", "*.urdf") for p in folder.rglob(end) if "__MACOSX" not in p.parts]
    joints = {p: p.read_text(encoding="utf-8", errors="replace").count("<joint") for p in found}
    if not joints or not max(joints.values()):
        raise ValueError("There is no robot model in it. An MJCF file (.xml) or a .urdf is needed, together with its meshes.")
    return max(joints, key=lambda p: (joints[p], -len(p.name)))


def _urdf(path):
    """URDF names its meshes package://…, and hangs in the air by its first link."""
    import re

    import mujoco

    text = path.read_text(encoding="utf-8")
    files = {p.name.lower(): p for up in (path.parent, path.parent.parent) for p in up.rglob("*") if p.suffix.lower() in (".stl", ".obj", ".msh")}
    lost = []

    def mesh(found):
        name = found[2].replace("\\", "/").split("/")[-1]
        at = files.get(name.lower()) or files.get(name.lower().rsplit(".", 1)[0] + ".stl") or files.get(name.lower().rsplit(".", 1)[0] + ".obj")
        if at is None:
            lost.append(name)
        return f"{found[1]}{at.as_posix() if at else name}{found[3]}"

    text = re.sub(r'(<mesh[^>]*filename=")([^"]+)(")', mesh, text)
    if lost:
        raise ValueError(f"These meshes are missing, as .stl or .obj: {', '.join(sorted(set(lost))[:5])}.")
    extra = '<mujoco><compiler strippath="false" discardvisual="false" balanceinertia="true"/></mujoco>'
    text = re.sub(r"<mujoco>.*?</mujoco>", "", text, flags=re.S)
    text = re.sub(r"(<robot[^>]*>)", lambda m: m[1] + extra, text, count=1)
    made = mujoco.MjSpec.from_string(text)
    if not any(j.type == mujoco.mjtJoint.mjJNT_FREE for j in made.joints):
        tops = made.worldbody.bodies
        if len(tops) != 1:
            # Its first link became the world. Everything on it needs a body of its own.
            raise ValueError("The first link of this URDF has no mass. Give it an <inertial>, or use the robot's MJCF file.")
        tops[0].add_freejoint(name="root")
    return made


# ---------------------------------------------------------------- What is where in the body

def _anatomy(model, data):
    """Which joints lead to the feet and to the hands, and where they bend. Everything from the tree and the pose it stands in."""
    import mujoco

    free = [j for j in range(model.njnt) if model.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE]
    if not free:
        raise ValueError("This robot is fixed to the world. A humanoid needs a free joint at its pelvis.")
    root = int(model.jnt_bodyid[free[0]])
    kids = {b: [] for b in range(model.nbody)}
    for b in range(1, model.nbody):
        kids[model.body_parentid[b]].append(b)
    turns = {b: [j for j in range(model.njnt) if model.jnt_bodyid[j] == b and model.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE] for b in range(model.nbody)}

    def under(b):
        return [b, *(x for k in kids[b] for x in under(k))]

    def way(b):
        out = []
        while b != root and b:
            out.insert(0, b)
            b = model.body_parentid[b]
        return out

    solid = {b: [g for g in range(model.ngeom) if model.geom_bodyid[g] == b and model.geom_type[g] not in (mujoco.mjtGeom.mjGEOM_PLANE, mujoco.mjtGeom.mjGEOM_HFIELD)] for b in range(model.nbody)}
    points = {b: np.concatenate([_hull(model, data, g) for g in solid[b]]) if solid[b] else data.xpos[b][None] for b in range(model.nbody)}
    # A limb is a chain of joints from the trunk to an end that nothing else hangs on.
    ends = [b for b in under(root) if turns[b] and not any(turns[k] for x in kids[b] for k in under(x))]
    chain = {b: [j for x in way(b) for j in turns[x]] for b in ends}
    low = {b: min(points[x][:, 2].min() for x in under(b)) for b in ends}
    feet = sorted((b for b in ends if len(chain[b]) >= 4), key=lambda b: low[b])[:2]
    if len(feet) < 2:
        raise ValueError("No two legs were found in this model.")
    # Some robots hang on their chest: what both legs share is then the waist, and the pelvis is below it.
    below = [j for j in chain[feet[0]] if j in chain[feet[1]]]
    for f in feet:
        chain[f] = [j for j in chain[f] if j not in below]
    if min(len(chain[f]) for f in feet) < 4:
        raise ValueError("No two legs were found in this model.")
    pelvis = int(model.body_parentid[model.jnt_bodyid[chain[feet[0]][0]]])
    anchor = lambda j: data.xanchor[j].copy()

    def bend(js, tip):
        """The joint halfway: a knee or an elbow."""
        return min(js[1:], key=lambda j: abs(np.linalg.norm(anchor(j) - anchor(js[0])) - np.linalg.norm(tip - anchor(j))))

    # Left is where the names say so, or else where it has to be for the toes to point ahead.
    across = anchor(chain[feet[0]][0]) - anchor(chain[feet[1]][0])
    across = across * [1, 1, 0] / np.linalg.norm(across[:2])
    said = [" ".join(mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j) or "" for j in chain[f]).lower() for f in feet]
    leftish = [("left" in s) - ("right" in s) or (s.startswith(("l_", "ll")) - s.startswith(("r_", "lr"))) for s in said]
    if leftish[0] == leftish[1]:
        toes = sum((points[f].mean(0) - anchor(chain[f][-1]) for f in feet), np.zeros(3))
        leftish = [1, -1] if np.cross(across, [0, 0, 1.0]) @ toes > 0 else [-1, 1]
    if leftish[0] < leftish[1]:
        feet, across = feet[::-1], -across
    ahead = np.cross(across, [0, 0, 1.0])
    out = SimpleNamespace(root=root, pelvis=pelvis, ahead=ahead, left=across, legs={}, arms={}, drop=set())
    for side, foot in zip("lr", feet):
        js = chain[foot]
        out.legs[side] = SimpleNamespace(joints=js, hip=js[min(1, len(js) - 3)], knee=bend(js[:-1], anchor(js[-1])), ankle=js[-1], foot=int(model.jnt_bodyid[js[-1]]))
        sole = np.concatenate([points[x] for x in under(foot)])
        out.legs[side].sole = float(anchor(js[-1])[2] - sole[:, 2].min())
        out.legs[side].toe = float(((sole - anchor(js[-1])) @ ahead).max())
    # An arm starts on the other side of the waist, out to the side, and ends where the fingers begin.
    hips = {int(model.jnt_bodyid[j]) for f in feet for j in chain[f]}
    best = {}
    for b in ends:
        js = [j for j in chain[b]]
        if set(way(b)) & hips or len(js) < 2:
            continue
        reach = np.concatenate([points[x] for x in under(b)])
        side = "l" if (anchor(js[-1]) - data.xpos[root]) @ across > 0 else "r"
        long = max(np.linalg.norm(p - data.xpos[root]) for p in (reach[np.argmax((reach - data.xpos[root]) @ across * (1 if side == "l" else -1))], reach.mean(0)))
        if abs((anchor(js[-1]) - data.xpos[root]) @ across) > 0.04 * abs(data.xpos[root][2]) and long > best.get(side, (0,))[0]:
            best[side] = long, b
    if len(best) == 2:
        shared = [j for j in chain[best["l"][1]] if j in chain[best["r"][1]]]
        for side, (_, b) in best.items():
            js = [j for j in chain[b] if j not in shared]
            if len(js) < 2:
                break
            root_of_hand = next((x for x in way(b) if x not in [int(model.jnt_bodyid[j]) for j in shared] and set(turns[x]) & set(js[2:]) and sum(any(turns[y] for y in under(k)) for k in kids[x]) > 1), b)
            js = [j for j in js if int(model.jnt_bodyid[j]) in way(root_of_hand)]
            hand = int(model.jnt_bodyid[js[-1]])
            grip = np.concatenate([points[x] for x in under(hand)])
            tip = grip[np.argmax(np.linalg.norm(grip - anchor(js[-1]), axis=1))]
            tip = grip[np.linalg.norm(grip - tip, axis=1) < 0.3 * np.linalg.norm(tip - anchor(js[-1])) + 1e-3].mean(0)
            elbow = bend(js, tip)
            wrist = js[-1] if np.linalg.norm(anchor(js[-1]) - anchor(elbow)) > 0.45 * np.linalg.norm(tip - anchor(elbow)) else None
            out.arms[side] = SimpleNamespace(joints=js, shoulder=js[min(1, len(js) - 2)], elbow=elbow, wrist=wrist, hand=hand, tip=tip)
        out.waist = shared
    else:
        out.waist = []
    if len(out.arms) < 2:
        out.arms = {}
    kept = {j for limb in [*out.legs.values(), *out.arms.values()] for j in limb.joints} | set(out.waist) | set(free[:1])
    out.waist = below + out.waist
    kept |= set(below)
    out.drop = set(range(model.njnt)) - kept
    out.torso = int(model.body_parentid[model.jnt_bodyid[out.arms["l"].joints[0]]]) if out.arms else pelvis
    return out


# Directions all around, to keep of a shape only the points that can touch something.
_WAYS = [np.array([np.cos(a) * np.cos(b), np.sin(a) * np.cos(b), np.sin(b)]) for a in np.arange(0, 2 * np.pi, np.pi / 8) for b in np.arange(-np.pi / 2, np.pi / 2 + 0.1, np.pi / 12)]


def _hull(model, data, g):
    import mujoco

    import ovmotion

    if model.geom_type[g] == mujoco.mjtGeom.mjGEOM_MESH:
        m = model.geom_dataid[g]
        a = model.mesh_vertadr[m]
        local = model.mesh_vert[a:a + model.mesh_vertnum[m]]
    else:
        local = ovmotion._shape(model, g).vertices
    return local @ data.geom_xmat[g].reshape(3, 3).T + data.geom_xpos[g]


def load(model, floor=True):
    """A humanoid with its real motors, on a floor. `.model`, `.home` (how it stands), `.names` of the moving joints, `.at` (where
    in the body each part is), and `.notes`, what had to be assumed."""
    import mujoco

    import ovmotion

    made, notes = spec(model), []
    first = made.compile()
    data = mujoco.MjData(first)
    if first.nkey:
        mujoco.mj_resetDataKeyframe(first, data, 0)
    mujoco.mj_kinematics(first, data)
    mujoco.mj_comPos(first, data)
    body, given = _anatomy(first, data), _strength(first)
    for thing in (*made.geoms, *made.sites, *made.joints, *made.bodies):  # names are the way back from the compiled model
        if not thing.name:
            thing.name = f"ov-{type(thing).__name__}-{id(thing)}"
    first = made.compile()
    ovmotion._SHAPES.clear()
    name = lambda j: first.joint(j).name
    pose = {name(j): float(data.qpos[first.jnt_qposadr[j]]) for j in range(first.njnt) if first.jnt_type[j] >= 2}

    def site(called, b, at):
        turn = data.xmat[b].reshape(3, 3)
        made.body(first.body(b).name).add_site(name=f"ov_{called}", pos=turn.T @ (np.asarray(at) - data.xpos[b]), group=5)

    up, bodies = np.array([0, 0, 1.0]), first.jnt_bodyid
    legs = body.legs
    pelvis = data.xpos[body.pelvis].copy()
    long = np.linalg.norm(data.xanchor[legs["l"].hip] - data.xanchor[legs["l"].knee]) + np.linalg.norm(data.xanchor[legs["l"].knee] - data.xanchor[legs["l"].ankle])
    site("pelvis", body.pelvis, pelvis)
    site("pelvis_up", body.pelvis, pelvis + 0.35 * long * up)
    chest = np.mean([data.xanchor[a.shoulder] for a in body.arms.values()], 0) if body.arms else pelvis
    base = data.xanchor[body.waist[-1]].copy() if body.waist else pelvis
    if body.arms:
        site("torso", body.torso, base)
        site("chest", body.torso, base + 0.35 * long * up)
    for side, leg in legs.items():
        ankle = data.xanchor[leg.ankle]
        hip, knee = data.xanchor[leg.hip], data.xanchor[leg.knee]
        # The thigh hangs straight down from here, wherever the maker put the drives.
        site(f"{side}_hip", bodies[leg.joints[leg.joints.index(leg.knee) - 1]], hip + ((knee - hip) @ body.left) * body.left)
        site(f"{side}_knee", bodies[leg.knee], data.xanchor[leg.knee])
        site(f"{side}_ankle", leg.foot, ankle)
        site(f"{side}_toe", leg.foot, ankle + 0.17 * long * body.ahead)
        site(f"{side}_side", leg.foot, ankle + 0.11 * long * body.left)
    for side, arm in body.arms.items():
        site(f"{side}_shoulder", bodies[arm.shoulder], data.xanchor[arm.shoulder])
        site(f"{side}_elbow", bodies[arm.elbow], data.xanchor[arm.elbow])
        site(f"{side}_wrist", bodies[arm.wrist] if arm.wrist is not None else arm.hand, data.xanchor[arm.wrist] if arm.wrist is not None else arm.tip)
        if arm.wrist is not None:
            site(f"{side}_hand", arm.hand, arm.tip)

    # Its own drives go, the same motors come back as one kind: a target angle, a spring towards it, the maker's limit on the force.
    drop = {name(j) for j in body.drop}
    for kind in ("actuators", "equalities", "tendons", "keys", "sensors", "excludes"):
        for thing in list(getattr(made, kind)):
            if kind != "excludes":
                made.delete(thing)
    for joint in list(made.joints):
        if joint.name in drop:
            made.delete(joint)
    if floor:
        for geom in [g for g in made.worldbody.geoms if g.type == mujoco.mjtGeom.mjGEOM_PLANE]:
            made.delete(geom)
        made.worldbody.add_geom(name="floor", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[0, 0, 1], friction=[GRIP, 0.005, 0.0001], contype=1, conaffinity=1, priority=1, solimp=SOFT, solref=[0.02, 1])
    if not any((g.contype or g.conaffinity) and g.name != "floor" for g in made.geoms):
        # It names every pair that may touch. The floor is new to it, so its shapes meet that and nothing else.
        parts = [g for g in made.geoms if g.name != "floor"]
        for geom in [g for g in parts if g.group == 3] or parts:
            geom.contype, geom.conaffinity = 1, 0
    made.option.timestep, made.option.integrator, made.option.cone = 0.002, mujoco.mjtIntegrator.mjINT_IMPLICITFAST, mujoco.mjtCone.mjCONE_PYRAMIDAL
    middle = made.compile()
    held = mujoco.MjData(middle)
    joints = range(1, middle.njnt)
    home = np.array([pose[middle.joint(j).name] for j in joints])
    held.qpos[7:] = home
    mujoco.mj_forward(middle, held)
    mass = np.zeros((middle.nv, middle.nv))
    mujoco.mj_fullM(middle, held, mass)
    total, limits = float(middle.body_subtreemass[0]), {name(j): given[j] for j in range(first.njnt)}
    leg = {name(j) for l in legs.values() for j in l.joints} | {name(j) for j in body.waist}
    unknown, bare = [], []
    for j in joints:
        called, limit = middle.joint(j).name, limits[middle.joint(j).name]
        swings = mass[middle.jnt_dofadr[j], middle.jnt_dofadr[j]]
        # Legs and waist carry everything above, so their springs have to be stiff enough to hold it up.
        stiff = max(swings * 25**2, 0.35 * total * 9.81 * long if called in leg else 0)
        if not np.isfinite(limit) or limit <= 0:
            unknown.append(called)
            limit = np.inf
        else:
            stiff = min(stiff, limit / 0.12)
            if not middle.dof_armature[middle.jnt_dofadr[j]]:
                bare.append(called)
                made.joint(called).armature = 2e-4 * limit
        drive = made.add_actuator(name=called, target=called, trntype=mujoco.mjtTrn.mjTRN_JOINT)
        drive.gainprm[0], drive.biastype = stiff, mujoco.mjtBias.mjBIAS_AFFINE
        drive.biasprm[1], drive.biasprm[2] = -stiff, -1.4 * np.sqrt(stiff * max(swings, 0.05 * total * long**2 if called in leg else 0))
        if np.isfinite(limit):
            drive.forcelimited, drive.forcerange = True, [-limit, limit]
    if unknown:
        notes.append(f"The model gives no motor limits for {len(unknown)} of its {len(home)} joints, so their load was not checked.")
    if bare:
        notes.append(f"The model leaves out the rotors of {len(bare)} motors. The inertia of a usual motor of that strength was put in.")
    final = made.compile()
    sole = float(np.mean([l.sole for l in legs.values()]))
    at = {k: f"ov_{k}" for k in ("pelvis", "pelvis_up", *(("torso", "chest") if body.arms else ()), *(f"{s}_{p}" for s in "lr" for p in ("hip", "knee", "ankle", "toe", "side")),
                                *(f"{s}_{p}" for s in body.arms for p in ("shoulder", "elbow", "wrist", *(("hand",) if body.arms[s].wrist is not None else ()))))}
    short = lambda text: text.removesuffix("_joint")
    # The corners of both feet, to see how deep one is in the floor.
    corners, still = [], mujoco.MjData(final)
    mujoco.mj_kinematics(final, still)
    for foot in {final.site(at[f"{s}_ankle"]).bodyid[0] for s in "lr"}:
        solid = [g for g in range(final.ngeom) if final.geom_bodyid[g] == foot]
        for g in [g for g in solid if final.geom_contype[g] or final.geom_conaffinity[g]] or solid:
            points = _hull(final, still, g)
            points = points[np.unique([np.argmin(points @ way) for way in _WAYS])]
            corners.append((foot, (points - still.xpos[foot]) @ still.xmat[foot].reshape(3, 3)))
    lowest = lambda d: min((p @ d.xmat[b].reshape(3, 3)[2]).min() + d.xpos[b][2] for b, p in corners)
    return SimpleNamespace(model=final, home=home, names=[short(final.joint(j).name) for j in joints], at=at, sole=sole, lowest=lowest, notes=notes, ahead=body.ahead, body=body,
                           reach=(0.35 * long, 0.17 * long, 0.11 * long), knee=0.07 * long)


def _strength(model):
    """The most the motors give at each joint, from the drives or from the joint itself. inf: the model does not say."""
    import mujoco

    most = np.zeros(model.njnt)
    for i in range(model.nu):
        if model.actuator_trntype[i] != mujoco.mjtTrn.mjTRN_JOINT:
            continue
        gear = abs(model.actuator_gear[i, 0])
        if model.actuator_forcelimited[i]:
            force = np.abs(model.actuator_forcerange[i]).min()
        elif model.actuator_ctrllimited[i] and model.actuator_biastype[i] == mujoco.mjtBias.mjBIAS_NONE:
            force = np.abs(model.actuator_ctrlrange[i]).min() * abs(model.actuator_gainprm[i, 0])
        else:
            force = np.inf
        most[model.actuator_trnid[i, 0]] += force * gear
    held = model.jnt_actfrclimited.astype(bool)
    own = np.abs(model.jnt_actfrcrange).min(1)
    most[held] = np.where(most[held] > 0, np.minimum(most[held], own[held]), own[held])
    return np.where(most > 0, most, np.inf)


# ---------------------------------------------------------------- The controller

def follow(robot, plan, files=None, tell=lambda share: None):
    """Physics from the first frame on, with nothing holding the robot. `.held` is how long it kept up, in seconds: it has failed
    once the pelvis is a quarter of its height off, or tips over. `.off` is how far the body is from the plan, in metres, seen from
    the pelvis, `.share` the hardest motor over its limit."""
    import mujoco

    model, data, ghost = robot.model, mujoco.MjData(robot.model), mujoco.MjData(robot.model)
    think = _Planner(robot, plan)
    last, tall = len(plan.times) - 1, float(np.median(plan.qpos[:, 2]))
    data.qpos[:], data.qvel[:] = plan.qpos[0], plan.qvel[0]
    sites = [model.site(robot.at[k]).id for k in robot.at if not k.endswith(("_up", "_side", "_toe"))]
    most = np.where(model.actuator_forcelimited, model.actuator_forcerange[:, 1], np.inf)
    out, per = SimpleNamespace(qpos=[], off=[], share=[], slip=[], held=None), round(1 / FPS / STEP)
    fine = round(STEP / model.opt.timestep)
    upright = lambda q: 1 - 2 * (q[4] ** 2 + q[5] ** 2)
    try:
        for f in range(last + 1):
            ghost.qpos[:] = plan.qpos[f]
            mujoco.mj_kinematics(model, ghost)
            mujoco.mj_kinematics(model, data)
            turn = lambda d: (lambda m: np.arctan2(m[1, 0], m[0, 0]))(d.xmat[robot.model.jnt_bodyid[0]].reshape(3, 3))
            spin = turn(data) - turn(ghost)
            around = np.array([[np.cos(spin), -np.sin(spin), 0], [np.sin(spin), np.cos(spin), 0], [0, 0, 1]])
            wanted = (ghost.site_xpos[sites] - ghost.site_xpos[sites[0]]) @ around.T
            out.qpos.append(data.qpos.copy())
            out.off.append(np.linalg.norm(data.site_xpos[sites] - data.site_xpos[sites[0]] - wanted, axis=1).mean())
            out.slip.append(np.linalg.norm(data.qpos[:2] - plan.qpos[f, :2]))
            if out.held is None and (abs(plan.qpos[f, 2] - data.qpos[2]) > 0.3 * tall or abs(upright(plan.qpos[f]) - upright(data.qpos)) > 0.8 or not np.isfinite(data.qpos).all()):
                out.held = plan.times[f]
            if out.held is not None and plan.times[f] > out.held + 0.6:
                out.share.append(out.share[-1])
                break
            states, controls, gains = think(f * per, data)
            hardest, gap = 0.0, np.zeros(model.nv)
            for k in range(per):
                mujoco.mj_differentiatePos(model, gap, 1.0, states[k][:model.nq], data.qpos)
                data.ctrl[:] = np.clip(controls[k] + gains[k] @ np.concatenate([gap, data.qvel - states[k][model.nq:]]), think.low, think.high)
                for _ in range(fine):
                    mujoco.mj_step(model, data)
                    hardest = max(hardest, float((np.abs(data.actuator_force) / most).max()))
            out.share.append(hardest)
            if f % 5 == 0:
                tell(f / last)
    finally:
        think.close()
    out.times, out.fell = plan.times[:len(out.qpos)], out.held is not None
    out.held = float(plan.times[-1]) if out.held is None else float(out.held)
    out.qpos, out.off, out.share, out.slip = map(np.array, (out.qpos, out.off, out.share, out.slip))
    return out


class _Planner:
    """Iterative LQR on a copy of the robot: what the next `AHEAD` steps cost, how that changes with every angle, speed and target,
    and the controls that make it least. Each call starts from what the call before found."""

    def __init__(self, robot, plan):
        import copy

        import mujoco

        self.model = m = copy.copy(robot.model)
        m.opt.timestep, m.opt.iterations, m.opt.ls_iterations = STEP, 12, 12
        # A contact or a stop that switches on at once has no slope to follow. Here they come on over the first millimetres.
        m.opt.enableflags |= mujoco.mjtEnableBit.mjENBL_OVERRIDE
        m.opt.o_solimp, m.opt.o_solref, m.opt.o_margin, m.opt.o_friction = SOFT, [0.02, 1], 0, [GRIP, GRIP, 0.005, 0.0001, 0.0001]
        m.jnt_solimp[:] = SOFT
        floor = [g for g in range(m.ngeom) if m.geom_bodyid[g] == 0]
        meets = (m.geom_contype | m.geom_conaffinity) != 0
        m.geom_contype[:], m.geom_conaffinity[:] = meets, 0
        m.geom_contype[floor], m.geom_conaffinity[floor] = 0, 1
        n = int(round(plan.times[-1] / STEP)) + 1
        at = np.arange(n) * STEP
        self.last = n - 1
        self.qpos, self.qvel = np.zeros((n, m.nq)), np.zeros((n, m.nv))
        for i, t in enumerate(at):
            a = min(int(t * FPS), len(plan.times) - 2)
            k, way = min(t * FPS - a, 1.0), np.zeros(m.nv)
            q = plan.qpos[a].copy()
            mujoco.mj_differentiatePos(m, way, 1.0, plan.qpos[a], plan.qpos[a + 1])
            mujoco.mj_integratePos(m, q, way, k)
            self.qpos[i], self.qvel[i] = q, plan.qvel[a] * (1 - k) + plan.qvel[a + 1] * k
        self.sites = [m.site(robot.at[k]).id for k in robot.at if k.endswith(("ankle", "toe", "side", "wrist", "chest"))]
        long = robot.reach[0] / 0.35
        weigh = {"ankle": 12.0, "toe": 6.0, "side": 3.0, "wrist": 2.0, "chest": 6.0}
        self.pull = np.repeat([weigh[robot.at[k].split("_")[-1]] for k in robot.at if k.endswith(("ankle", "toe", "side", "wrist", "chest"))], 3) / long**2
        data = mujoco.MjData(m)
        self.spots = np.zeros((n, len(self.sites), 3))
        for i in range(n):
            data.qpos[:] = self.qpos[i]
            mujoco.mj_kinematics(m, data)
            self.spots[i] = data.site_xpos[self.sites]
        self.drift, self.ahead = np.zeros(2), 200 / long**2
        self.lean = np.sqrt(np.median(plan.qpos[:, 2]) / 9.81)  # seconds in which an unchecked lean grows by e
        joints = m.nv - 6
        self.wq = np.concatenate([[8 / long**2] * 2, [20 / long**2], [8.0] * 3, [0.6] * joints])
        self.wv = np.concatenate([[0.25 / long**2] * 3, [0.15] * 3, [0.004] * joints])
        low, high = m.jnt_range[1:].T
        free = ~m.jnt_limited[1:].astype(bool)
        self.low, self.high = np.where(free, -np.inf, low - 0.6), np.where(free, np.inf, high + 0.6)
        self.wu = 0.5
        # A motor at its limit no longer answers to its target, so the way out would be invisible. Here a force near the limit costs instead.
        self.firm, self.damp = -m.actuator_biasprm[:, 1].copy(), -m.actuator_biasprm[:, 2].copy()
        self.most = np.where(m.actuator_forcelimited, 0.95 * m.actuator_forcerange[:, 1], np.inf)
        self.wf = 400 / np.where(np.isfinite(self.most), self.most, 1) ** 2
        m.actuator_forcelimited[:] = 0
        self.pool = ThreadPoolExecutor(max(2, (os.cpu_count() or 4) - 2))
        self.datas = [mujoco.MjData(m) for _ in range(AHEAD + 1)]
        self.controls, self.path, self.gains, self.mu, self.start = None, None, None, 1e-3, 0

    def close(self):
        self.pool.shutdown()

    def _cost(self, i, q, v, u, data):
        import mujoco

        i = min(i, self.last)
        gap = np.zeros(self.model.nv)
        mujoco.mj_differentiatePos(self.model, gap, 1.0, self.qpos[i], q)
        gap[:2] -= self.drift
        off = (data.site_xpos[self.sites] - self.spots[i] - [*self.drift, 0]).ravel()
        cost = self.wq @ gap**2 + self.wv @ (v - self.qvel[i]) ** 2 + self.pull @ off**2
        if u is None:  # at the end of the plan it has to be able to come to rest over its feet
            cost += self.ahead / 4 * ((gap[:2] + self.lean * (v - self.qvel[i])[:2]) ** 2).sum()
        else:
            cost += self.wu * ((u - self.qpos[i, 7:]) ** 2).sum() + self.wf @ self._over(q, v, u) ** 2
        return 0.5 * cost

    def _over(self, q, v, u):
        """The force beyond what each motor gives."""
        force = self.firm * (u - q[7:]) - self.damp * v[6:]
        return np.sign(force) * np.maximum(np.abs(force) - self.most, 0)

    def _roll(self, start, qpos, qvel, controls, states=None, gains=None, steps=None, size=1.0):
        """The robot from here on under these controls."""
        import mujoco

        m, data = self.model, self.probe
        data.qpos[:], data.qvel[:], data.qacc_warmstart[:] = qpos, qvel, self.warm
        path, used, cost, gap = [], [], 0.0, np.zeros(m.nv)
        for k in range(AHEAD):
            u = controls[k]
            if gains is not None:
                mujoco.mj_differentiatePos(m, gap, 1.0, states[k][:m.nq], data.qpos)
                u = u + (0 if steps is None else size * steps[k]) + gains[k] @ np.concatenate([gap, data.qvel - states[k][m.nq:]])
            # No motor gives more than its limit, whatever the feedback asks for.
            lean, room = data.qpos[7:] + self.damp * data.qvel[6:] / self.firm, self.most * 1.05 / self.firm
            u = np.clip(np.clip(u, self.low, self.high), lean - room, lean + room)
            data.ctrl[:] = u
            q, v = data.qpos.copy(), data.qvel.copy()
            mujoco.mj_step(m, data)  # leaves the places of the sites as they were before the step
            path.append(np.concatenate([q, v]))
            used.append(u)
            cost += self._cost(start + k, q, v, u, data)
            if not np.isfinite(cost) or np.abs(data.qvel).max() > 200:
                return None, None, np.inf
        path.append(np.concatenate([data.qpos, data.qvel]))
        mujoco.mj_kinematics(m, data)
        return path, used, cost + 4 * self._cost(start + AHEAD, data.qpos, data.qvel, None, data)

    def _slopes(self, k, state, u):
        """How the next state follows from this one, and how the cost changes here."""
        import mujoco

        m, data, i = self.model, self.datas[k], min(self.start + k, self.last)
        nv = m.nv
        data.qpos[:], data.qvel[:] = state[:m.nq], state[m.nq:]
        data.qacc_warmstart[:] = 0
        a, b = np.zeros((2 * nv, 2 * nv)), np.zeros((2 * nv, m.nu))
        if u is not None:
            data.ctrl[:] = u
            mujoco.mjd_transitionFD(m, data, 1e-5, False, a, b, None, None)
        data.qpos[:], data.qvel[:] = state[:m.nq], state[m.nq:]
        mujoco.mj_kinematics(m, data)
        mujoco.mj_comPos(m, data)
        jac = np.zeros((3 * len(self.sites), nv))
        for n, s in enumerate(self.sites):
            mujoco.mj_jacSite(m, data, jac[3 * n:3 * n + 3], None, s)
        gap = np.zeros(nv)
        mujoco.mj_differentiatePos(m, gap, 1.0, self.qpos[i], data.qpos)
        gap[:2] -= self.drift
        off = (data.site_xpos[self.sites] - self.spots[i] - [*self.drift, 0]).ravel()
        lx = np.concatenate([self.wq * gap + jac.T @ (self.pull * off), self.wv * (data.qvel - self.qvel[i])])
        lxx = np.zeros((2 * nv, 2 * nv))
        lxx[:nv, :nv] = jac.T @ (self.pull[:, None] * jac) + np.diag(self.wq)
        lxx[nv:, nv:] = np.diag(self.wv)
        if u is None:
            tips = np.zeros((2, 2 * nv))
            tips[[0, 1], [0, 1]], tips[[0, 1], [nv, nv + 1]] = 1, self.lean
            lx += self.ahead / 4 * tips.T @ (gap[:2] + self.lean * (data.qvel - self.qvel[i])[:2])
            lxx += self.ahead / 4 * tips.T @ tips
            return a, b, lx, lxx, None, None, None
        over = self._over(state[:m.nq], data.qvel, u)
        push = np.zeros((m.nu, 2 * nv))
        push[:, 6:nv], push[:, nv + 6:] = -np.diag(self.firm), -np.diag(self.damp)
        hard = np.where(over != 0, self.wf, 0)
        lx += push.T @ (self.wf * over)
        lxx += push.T @ (hard[:, None] * push)
        return a, b, lx, lxx, self.firm * self.wf * over, np.diag(self.firm**2 * hard), (self.firm * hard)[:, None] * push

    def __call__(self, start, data, rounds=3):
        import mujoco

        m, shift = self.model, start - self.start
        self.start = start
        if self.controls is None:
            self.probe, self.warm = mujoco.MjData(m), np.zeros(m.nv)
            self.controls, rounds = [self.qpos[min(k, self.last), 7:].copy() for k in range(AHEAD)], 12
        elif shift:
            tail = [self.controls[-1] + self.qpos[min(start + k, self.last), 7:] - self.qpos[min(start + AHEAD - shift - 1, self.last), 7:] for k in range(AHEAD - shift, AHEAD)]
            self.controls = self.controls[shift:] + tail
            # The body is never quite where the last plan put it. Replayed blindly that plan would tip over, so its feedback comes along.
            if self.gains is not None:
                late = [np.concatenate([self.qpos[i], self.qvel[i]]) for i in (min(start + k, self.last) for k in range(AHEAD - shift, AHEAD))]
                self.path, self.gains = [*self.path[shift:AHEAD], *late], np.concatenate([self.gains[shift:], np.repeat(self.gains[-1:], shift, 0)])
        # Nobody asks it to be on the exact spot. A step that went wide moves the rest of the way with it.
        self.drift += 0.05 * (data.qpos[:2] - self.qpos[min(start, self.last), :2] - self.drift)
        self.warm = data.qacc_warmstart.copy()
        qpos, qvel = data.qpos.copy(), data.qvel.copy()
        tries = [self._roll(start, qpos, qvel, self.controls)]
        if self.gains is not None:
            tries += [self._roll(start, qpos, qvel, self.controls, self.path, share * self.gains) for share in (1, 0.5)]
        path, used, cost = min(tries, key=lambda t: t[2])
        if path is None or cost > 1e4:
            self.controls = [self.qpos[min(start + k, self.last), 7:].copy() for k in range(AHEAD)]
            path, used, cost = self._roll(start, qpos, qvel, self.controls)
            if path is None:
                self.gains, self.cost = None, cost
                return [np.concatenate([qpos, qvel])] * AHEAD, self.controls, np.zeros((AHEAD, m.nu, 2 * m.nv))
        gains = np.zeros((AHEAD, m.nu, 2 * m.nv))
        for _ in range(rounds):
            slopes = list(self.pool.map(self._slopes, range(AHEAD + 1), path, [*used, None]))
            before = cost
            for _ in range(5):
                found = self._back(slopes, used)
                if found:
                    steps, gains = found
                    for size in (1.0, 0.5, 0.2, 0.05):
                        better = self._roll(start, qpos, qvel, used, path, gains, steps, size)
                        if better[2] < cost:
                            path, used, cost = better
                            break
                    if cost < before:
                        self.mu = max(self.mu / 5, 1e-6)
                        break
                self.mu = min(max(self.mu, 1e-5) * 10, 1e4)
            if before - cost < 0.1 * before:  # good enough: the next call carries on from here
                break
        self.controls, self.path, self.gains, self.cost = used, path, gains, cost
        return path, used, gains

    def _back(self, slopes, used):
        from scipy.linalg import LinAlgError, cho_factor, cho_solve

        nu = self.model.nu
        vx, vxx = 4 * slopes[-1][2], 4 * slopes[-1][3]
        steps, gains = np.zeros((AHEAD, nu)), np.zeros((AHEAD, nu, len(vx)))
        for k in range(AHEAD - 1, -1, -1):
            a, b, lx, lxx, fu, fuu, fux = slopes[k]
            lu = self.wu * (used[k] - self.qpos[min(self.start + k, self.last), 7:]) + fu
            va, vb = vxx @ a, vxx @ b
            qx, qu = lx + a.T @ vx, lu + b.T @ vx
            qxx, quu, qux = lxx + a.T @ va, b.T @ vb + fuu, b.T @ va + fux
            quu[np.diag_indices(nu)] += self.wu
            firm = quu + self.mu * np.eye(nu)
            try:
                solved = cho_factor(firm, check_finite=False)
            except (LinAlgError, ValueError):
                return None
            both = cho_solve(solved, np.column_stack([qu, qux]), check_finite=False)
            steps[k], gains[k] = -both[:, 0], -both[:, 1:]
            vx = qx + gains[k].T @ (quu @ steps[k] + qu) + qux.T @ steps[k]
            vxx = qxx + gains[k].T @ (quu @ gains[k] + qux) + qux.T @ gains[k]
            vxx = 0.5 * (vxx + vxx.T)
            if not np.isfinite(vx).all():
                return None
        return steps, gains


def main():
    """Whether a file is a humanoid that can be used: uv run python ovrobots.py ROBOT"""
    import json
    import sys

    try:
        robot = load(sys.argv[1])
        print(json.dumps({"joints": len(robot.names), "notes": robot.notes}))
    except ValueError as problem:
        print(json.dumps({"error": str(problem)}))


if __name__ == "__main__":
    main()
