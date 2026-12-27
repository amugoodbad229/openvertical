"""A film of a person becomes the motion of a humanoid robot, tested in physics.

    uv run python ovperson.py dance.mp4 OUT [--start 2 --end 9] [--robot unitree_h1]

    seen = ovperson.watch("dance.mp4", files)       the person in 3D, frame by frame, and what was wrong with the film
    plan = ovperson.robot_motion(model, seen)       the same movement for the Unitree G1, within its joint limits, 50 times a second
    ran = ovperson.follow(model, plan, files)       the MimicNow controller makes the robot do it in physics
    ovperson.film(model, plan, ran, "motion.glb")   the robot, the intended motion as a ghost, and the person beside it

InstantHMR sees the pose, RF-DETR finds the person, MimicNow (a controller trained once on hours of human motion, not on this film)
drives the 29 motors of the Unitree G1. Every other robot, from MuJoCo Menagerie or your own file, is driven by ovrobots.py. Physics is MuJoCo, as in String World's own robots. Lengths are metres, Z is up, the person starts facing +X.
"""

import argparse
import json
import pickle
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

FPS = 50  # the controller's own clock
EVERY = 0.08  # seconds between the pictures that are kept
LOOK = 4  # the person is looked for in every fourth picture, and is in between in between
JOINTS = dict(l_shoulder=5, r_shoulder=6, l_elbow=7, r_elbow=8, l_hip=9, r_hip=10, l_knee=11, r_knee=12, l_ankle=13, r_ankle=14, l_big=15, l_small=16, l_heel=17,
              r_big=18, r_small=19, r_heel=20, r_wrist=41, l_wrist=62, r_hand=32, l_hand=53, neck=69, nose=0)
BONES = [("neck", "nose"), ("neck", "l_shoulder"), ("neck", "r_shoulder"), ("l_shoulder", "l_elbow"), ("l_elbow", "l_wrist"), ("l_wrist", "l_hand"), ("r_shoulder", "r_elbow"),
         ("r_elbow", "r_wrist"), ("r_wrist", "r_hand"), ("neck", "l_hip"), ("neck", "r_hip"), ("l_hip", "r_hip"), ("l_hip", "l_knee"), ("l_knee", "l_ankle"), ("l_ankle", "l_heel"),
         ("l_heel", "l_big"), ("r_hip", "r_knee"), ("r_knee", "r_ankle"), ("r_ankle", "r_heel"), ("r_heel", "r_big")]


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _calm(values, rate, hertz):
    """Without the jitter above `hertz`, and without a delay."""
    from scipy.signal import butter, filtfilt

    values = np.asarray(values, float)
    if len(values) < 16 or hertz >= rate / 2:
        return values
    return filtfilt(*butter(2, hertz / (rate / 2)), values, axis=0, padlen=min(15, len(values) - 1))


# ---------------------------------------------------------------- The film

def _frames(path, start, end):
    """(time, picture) of a film, at 30 pictures a second or fewer, upright, no wider than 1280."""
    import cv2

    film = cv2.VideoCapture(str(path))
    if not film.isOpened():
        raise ValueError("This film can't be opened. Save it as MP4 and try again.")
    rate, last = film.get(cv2.CAP_PROP_FPS) or 30, -1.0
    count = 0
    while film.grab():
        t = film.get(cv2.CAP_PROP_POS_MSEC) / 1000 or count / rate
        count += 1
        if t < start or t < last + 1 / 31:
            continue
        if end and t > end:
            break
        ok, picture = film.retrieve()
        if not ok:
            break
        last = t
        if (wide := max(picture.shape[:2])) > 1280:
            picture = cv2.resize(picture, None, fx=1280 / wide, fy=1280 / wide, interpolation=cv2.INTER_AREA)
        yield t, cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)
    film.release()


def _session(path):
    import onnxruntime

    onnxruntime.set_default_logger_severity(3)
    avail = set(onnxruntime.get_available_providers())
    wanted = [p for p in ("DmlExecutionProvider", "CUDAExecutionProvider", "ROCMExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider") if p in avail]
    return onnxruntime.InferenceSession(str(path), providers=wanted or ["CPUExecutionProvider"])


def _people(finder, picture):
    """(x1, y1, x2, y2, how sure) of everyone in a picture."""
    import cv2

    h, w = picture.shape[:2]
    small = (cv2.resize(picture, (384, 384)) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    logits, boxes = finder.run(["logits", "pred_boxes"], {"pixel_values": small.astype(np.float32).transpose(2, 0, 1)[None]})
    sure = 1 / (1 + np.exp(-logits[0, :, 1]))
    x, y, bw, bh = boxes[0].T
    found = np.stack([(x - bw / 2) * w, (y - bh / 2) * h, (x + bw / 2) * w, (y + bh / 2) * h, sure], 1)
    return found[sure > 0.4]


def _overlap(a, b):
    w, h = np.minimum(a[2:4], b[2:4]) - np.maximum(a[:2], b[:2])
    both = max(w, 0) * max(h, 0)
    return both / (np.prod(a[2:4] - a[:2]) + np.prod(b[2:4] - b[:2]) - both)


def watch(path, files, start=0.0, end=None, longest=60, keep=None, tell=lambda share: None):
    """The person who fills most of the film: `.times`, `.points` (joint -> (frames, 3), floor at 0), `.flat` (2D joints as
    shares of the picture), and `.notes`, what would make the next film better. `keep` is a folder for the film with the found
    person drawn in, one picture for every `EVERY` seconds: phones film in formats that many players can't show."""
    import cv2

    files, notes = Path(files), []
    finder, tracks, times, tiny, shapes = _session(files / "person.onnx"), [], [], [], None
    for t, picture in _frames(path, start, end):
        if t > start + longest:
            notes.append(f"Only the first {longest} seconds were used.")
            break
        shapes = picture.shape[:2]
        i = len(times)
        times.append(t)
        tiny.append(cv2.resize(cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY), (320, 180)))
        for box in sorted(_people(finder, picture), key=lambda b: -b[4]) if i % LOOK == 0 else ():
            near = max((k for k in tracks if 0 < i - k["last"] <= 3 * LOOK), key=lambda k: _overlap(k["boxes"][k["last"]], box), default=None)
            if near and _overlap(near["boxes"][near["last"]], box) > 0.2:
                near["boxes"][i], near["last"] = box, i
            elif not any(k["last"] == i and _overlap(k["boxes"][i], box) > 0.6 for k in tracks):
                tracks.append({"boxes": {i: box}, "last": i})
        if i % 20 == 0:
            tell(0.3 * (t - start) / max((end or longest) - start, 1))
    if len(times) < 15:
        raise ValueError("The film is too short. Two seconds is the least.")
    if not tracks:
        raise ValueError("Nobody was found in this film. Film one person, head to toe.")

    # After a cut the pictures have nothing in common with the ones before; one broken picture is no cut. The longest piece is the film.
    alike = lambda i, j: np.corrcoef(tiny[max(i, 0)].ravel(), tiny[min(j, len(tiny) - 1)].ravel())[0, 1]
    cuts = [0, *(i for i in range(1, len(tiny)) if alike(i - 1, i) < 0.7 and max(alike(i - 2, i), alike(i - 1, i + 1), alike(i - 2, i + 1)) < 0.7), len(times)]
    size = lambda k, a, b: sum(np.prod(box[2:4] - box[:2]) for i, box in k["boxes"].items() if a <= i < b)
    pieces = [(size(k, a, b), k, a, b) for a, b in zip(cuts, cuts[1:]) for k in tracks]
    _, who, a, b = max(pieces, key=lambda p: p[0])
    seen = [i for i in sorted(who["boxes"]) if a <= i < b]
    a, b = seen[0], min(seen[-1] + LOOK, b)
    if b - a < 15:
        raise ValueError("The person is in the picture for less than half a second at a time.")
    if len(cuts) > 2:
        notes.append(f"The film has {len(cuts) - 2} cut{'s' * (len(cuts) > 3)}. Only {times[a]:.1f} to {times[b - 1]:.1f} s was used. Film in one take.")
    others = {i for k in tracks if k is not who and size(k, a, b) > 0.3 * size(who, a, b) for i in k["boxes"] if a <= i < b}
    if len(others) * LOOK > 0.1 * (b - a):
        notes.append("Other people are close by. Film one person alone.")
    boxes = np.array([[np.interp(i, seen, [who["boxes"][k][c] for k in seen]) for c in range(4)] for i in range(a, b)])
    if (found := len(seen) * LOOK / (b - a)) < 0.9:
        notes.append(f"The person was lost in {100 * (1 - found):.0f} % of the pictures. Use more light and nothing in between.")
    if _moves(tiny[a:b], boxes / np.tile([shapes[1] / 320, shapes[0] / 180], 2)):
        notes.append("The camera moves. Put it on something solid, or the robot walks where the camera went.")

    h, w = shapes
    focal, crop = 1.05 * np.hypot(h, w), _session(files / "pose.onnx")
    body = _session(files / "body.onnx")
    local, place, flat, shown = [], [], [], 0
    for n, (t, picture) in enumerate(_frames(path, times[a], times[b - 1] + 1e-4)):
        if n >= b - a:
            break
        looks, angles, squares = zip(*(_cut_out(picture, boxes[n], share / 0.866, focal) for share in (0.9, 0.7)))
        pose, shape, trans, at = crop.run(["mhr_params", "shape_params", "cam_trans", "joints_2d"], {
            "image": np.stack(looks), "cliff_cond": np.array(angles, np.float32), "crop_box": np.array(squares, np.float32), "cam": np.array([[focal, w / 2, h / 2]], np.float32)})
        local.append(body.run(["joints_3d"], {"mhr_params": pose, "shape_params": shape})[0][0])
        place.append(trans[0])
        flat.append(at[0] / [w, h])
        if keep and t - times[a] >= shown * EVERY - 1e-6:
            _draw(picture, at[0], Path(keep) / f"{shown:04}.jpg")
            shown += 1
        if n % 10 == 0:
            tell(0.3 + 0.7 * n / (b - a))
    times, local, place, flat = np.array(times[a:a + len(local)]), np.array(local), np.array(place), np.array(flat)

    rate = 1 / np.median(np.diff(times))
    feet, head = flat[:, [15, 17, 18, 20]], flat[:, 0]
    if (off := np.mean((feet[..., 1] > 1.0).any(1) | (feet[..., 0] < 0).any(1) | (feet[..., 0] > 1).any(1))) > 0.05:
        notes.append(f"The feet are outside the picture for {100 * off:.0f} % of the time. Step back until head and feet always fit.")
    if np.mean(head[:, 1] < 0) > 0.05:
        notes.append("The head is cut off. Step back until head and feet always fit.")
    if np.median(boxes[:, 3] - boxes[:, 1]) < 120:
        notes.append("The person is small in the picture. Come closer or film with more pixels.")
    if rate < 24:
        notes.append(f"{rate:.0f} pictures a second blur fast steps. Film with 30 or 60.")
    from scipy.signal import medfilt

    raw = local + place[:, None]
    local = _calm(medfilt(local.reshape(len(local), -1), (5, 1)), rate, 8).reshape(local.shape)
    place = _calm(medfilt(place, (9, 1)), rate, 2.5)
    points = {name: (local + place[:, None])[:, i] for name, i in JOINTS.items()}
    return SimpleNamespace(times=times - times[0], start=float(times[0]), points=_upright(points, rate), flat=flat, notes=notes, raw=raw)


def _cut_out(picture, box, share, focal):
    """The square around the person that InstantHMR wants, the direction it is seen from, and where it was."""
    import cv2

    h, w = picture.shape[:2]
    (x, y), size = (box[:2] + box[2:4]) / 2, max(box[2:4] - box[:2]) * share
    angle = [np.arctan((x - w / 2) / focal), np.arctan((y - h / 2) / focal), size / focal]
    side = size * 1.2
    x1, y1 = np.floor([x - side / 2, y - side / 2])
    x2, y2 = np.ceil([x + side / 2, y + side / 2])
    sx, sy = (x2 - x1) / 288, (y2 - y1) / 288
    way = np.array([[sx, 0, x1 + 0.5 * sx - 0.5], [0, sy, y1 + 0.5 * sy - 0.5]])
    return cv2.warpAffine(picture, way, (288, 288), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP), angle, (x1, y1, x2 - x1, y2 - y1)


def _draw(picture, joints, path):
    import cv2

    share = 480 / max(picture.shape[:2])
    small = cv2.cvtColor(cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR)
    for a, b in BONES:
        cv2.line(small, *(tuple(int(v) for v in np.round(joints[JOINTS[j]] * share)) for j in (a, b)), (92, 153, 219), 2, cv2.LINE_AA)
    path.write_bytes(cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes())


def _moves(tiny, boxes):
    """Does the room itself shift between the pictures? Small grey pictures, and boxes in their pixels."""
    import cv2

    first = cv2.goodFeaturesToTrack(tiny[0], 120, 0.02, 8)
    if first is None or len(first) < 12:
        return False
    for i in np.linspace(0, len(tiny) - 1, 8).astype(int)[1:]:
        now, ok, _ = cv2.calcOpticalFlowPyrLK(tiny[0], tiny[i], first, None, winSize=(21, 21), maxLevel=3)
        still = ok[:, 0] == 1
        for x1, y1, x2, y2 in (boxes[0], boxes[i]):
            still &= ~((first[:, 0, 0] > x1) & (first[:, 0, 0] < x2) & (first[:, 0, 1] > y1) & (first[:, 0, 1] < y2))
        if still.sum() > 10 and np.median(np.linalg.norm((now - first)[still, 0], axis=1)) > 4:
            return True
    return False


def _upright(points, rate):
    """From the camera's view to a room with a floor: which way is up comes from how the person stands, from the places the
    feet rested on, and from people holding cameras roughly level."""
    p = points
    ankles, hips = (p["l_ankle"] + p["r_ankle"]) / 2, (p["l_hip"] + p["r_hip"]) / 2
    tall = np.linalg.norm(p["neck"] - ankles, axis=1)
    stands = tall > 0.97 * np.percentile(tall, 95)
    level = np.array([0, -1.0, 0])
    axis = _unit(p["neck"] - ankles)[stands]
    lean = _unit(np.median(axis, axis=0))
    if lean @ level < np.cos(np.radians(35)):
        lean = level
    rests = []
    for side in "lr":
        foot = (p[f"{side}_heel"] + p[f"{side}_big"]) / 2
        slow = np.linalg.norm(np.gradient(foot, axis=0), axis=1) * rate < 0.25
        lower = foot @ lean < (p[f"{'r' if side == 'l' else 'l'}_heel"] @ lean) + 0.08
        rests.append(foot[slow & lower])
    rests = np.concatenate(rests)
    pull = np.eye(3) * (1 / np.radians(3) ** 2 + 1 / np.radians(12) ** 2)
    want = lean / np.radians(3) ** 2 + level / np.radians(12) ** 2
    if len(rests) > 10:
        off = rests - rests.mean(0)
        pull = pull + off.T @ off / len(rests) * 30 / 0.05**2
    up = _unit(np.linalg.solve(pull, want))
    ahead = np.cross((p["l_hip"] - p["r_hip"])[:10].mean(0), up)
    x = _unit(ahead - up * (ahead @ up))
    turn = np.stack([x, np.cross(up, x), up])
    origin = hips[0].copy()
    out = {name: (v - origin) @ turn.T for name, v in p.items()}
    soles = np.minimum.reduce([out[k][:, 2] for k in ("l_heel", "l_big", "r_heel", "r_big")])
    # The floor follows slow drift of the depth guess, but not a jump.
    from scipy.ndimage import percentile_filter

    wide = int(2 * rate) | 1
    floor = _calm(percentile_filter(soles, 25, wide, mode="nearest"), rate, 0.5)
    for v in out.values():
        v[:, 2] -= floor
    return out


# ---------------------------------------------------------------- The robot

def g1(folder):
    """The Unitree G1 with its real motors: 29 joints driven as MimicNow was trained, on a floor."""
    import mujoco

    small, middle, large, wrist = 0.003609725, 0.010177520, 0.025101925, 0.00425
    motors = {"hip_pitch": (88, middle), "hip_roll": (139, large), "hip_yaw": (88, middle), "knee": (139, large), "ankle_pitch": (50, 2 * small), "ankle_roll": (50, 2 * small),
              "waist_yaw": (88, middle), "waist_roll": (50, 2 * small), "waist_pitch": (50, 2 * small), "shoulder_pitch": (25, small), "shoulder_roll": (25, small),
              "shoulder_yaw": (25, small), "elbow": (25, small), "wrist_roll": (25, small), "wrist_pitch": (5, wrist), "wrist_yaw": (5, wrist)}
    stand = {"hip_pitch": -0.312, "knee": 0.669, "ankle_pitch": -0.363, "elbow": 0.6, "left_shoulder_roll": 0.2, "right_shoulder_roll": -0.2, "shoulder_pitch": 0.2}
    spec = mujoco.MjSpec.from_file(str(Path(folder) / "g1_29dof.xml"))
    spec.option.timestep, spec.option.integrator = 0.005, mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    spec.option.cone = mujoco.mjtCone.mjCONE_PYRAMIDAL
    spec.worldbody.add_geom(name="floor", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[0, 0, 1], friction=[1, 0.005, 0.0001])
    for geom in spec.geoms:
        if geom.group == 0 and geom.name != "floor":
            geom.group = 3  # shapes for contact, not for the eye
    for site, body, at in (("pelvis_up", "pelvis", (0, 0, 0.25)), ("chest", "torso_link", (0, 0, 0.25)), ("l_toe", "left_ankle_roll_link", (0.12, 0, 0)), ("r_toe", "right_ankle_roll_link", (0.12, 0, 0)),
                           ("l_side", "left_ankle_roll_link", (0, 0.08, 0)), ("r_side", "right_ankle_roll_link", (0, 0.08, 0))):
        spec.body(body).add_site(name=site, pos=at)
    home, reach = [], []
    for joint in spec.joints:
        if joint.name == "floating_base_joint":
            continue
        kind = joint.name.removesuffix("_joint")
        plain = kind.replace("left_", "").replace("right_", "")
        effort, inertia = motors[plain]
        stiff, damp = inertia * (20 * np.pi) ** 2, 4 * inertia * 20 * np.pi
        joint.armature = inertia
        drive = spec.add_actuator(name=kind, target=joint.name, trntype=mujoco.mjtTrn.mjTRN_JOINT)
        drive.gainprm[0], drive.biastype = stiff, mujoco.mjtBias.mjBIAS_AFFINE
        drive.biasprm[1], drive.biasprm[2] = -stiff, -damp
        drive.forcelimited, drive.forcerange = True, [-effort, effort]
        home.append(stand.get(kind, stand.get(plain, 0.0)))
        reach.append(0.25 * effort / stiff)
    model = spec.compile()
    at = {"pelvis": "pelvis", "pelvis_up": "pelvis_up", "torso": "torso_link", "chest": "chest", **{f"{s}_{k}": f"{s}_{k}" for s in "lr" for k in ("toe", "side")},
          **{f"{s}_{k}": f"{long}_{link}" for s, long in (("l", "left"), ("r", "right")) for k, link in (("hip", "hip_roll_link"), ("knee", "knee_link"), ("ankle", "ankle_roll_link"),
             ("shoulder", "shoulder_roll_link"), ("elbow", "elbow_link"), ("wrist", "wrist_yaw_link"), ("hand", "rubber_hand"))}}
    # `at`: where in the body each part is. `reach`: metres to the marks above the pelvis and ahead of and beside the ankle.
    return SimpleNamespace(model=model, home=np.array(home), gain=np.array(reach), names=[model.joint(j).name.removesuffix("_joint") for j in range(1, model.njnt)],
                           at=at, sole=0.035, knee=0.06, reach=(0.25, 0.12, 0.08), notes=[], lowest=None)


def robot_motion(robot, seen, speed=1.0):
    """The person's movement on the proportions of a robot from g1() or ovrobots.load(): feet that rest stay put, everything within the joint limits.
    `.qpos` and `.qvel` at 50 Hz, `.miss` in metres, `.points` the person at the same moments."""
    import mujoco
    from scipy.interpolate import CubicSpline

    import ovmotion

    model, data, at = robot.model, mujoco.MjData(robot.model), robot.at
    data.qpos[:] = model.qpos0
    mujoco.mj_kinematics(model, data)
    where = lambda part: ovmotion._place(model, data, at[part])
    arms, (high, before, beside) = "l_elbow" in at, robot.reach
    times = np.arange(0, seen.times[-1] / speed, 1 / FPS)
    p = {name: CubicSpline(seen.times / speed, path)(times) for name, path in seen.points.items()}

    person_leg = np.median(np.linalg.norm(p["l_hip"] - p["l_knee"], axis=1) + np.linalg.norm(p["l_knee"] - p["l_ankle"], axis=1))
    long = lambda a, b: np.linalg.norm(where(b) - where(a))
    thigh, shin = long("l_hip", "l_knee"), long("l_knee", "l_ankle")
    scale = (thigh + shin) / person_leg

    def frame(left, up):
        y = _unit(left)
        z = _unit(up - y * (up * y).sum(1, keepdims=True))
        return np.stack([np.cross(y, z), y, z], 2)

    hips = (p["l_hip"] + p["r_hip"]) / 2
    spine = p["neck"] - hips
    pelvis, chest = frame(p["l_hip"] - p["r_hip"], spine), frame(p["l_shoulder"] - p["r_shoulder"], spine)
    on = lambda turn, way: np.einsum("fij,j->fi", turn, way)
    root = where("pelvis")
    targets = {"pelvis": np.zeros((len(times), 3)), "pelvis_up": on(pelvis, np.array([0, 0, high]))}
    if arms:
        waist = on(pelvis, where("torso") - root)
        targets |= {"torso": waist, "chest": waist + on(chest, np.array([0, 0, high]))}
    rest, sole = {}, robot.sole  # the ankle axis is this far above the sole
    for side in "lr":
        hip = on(pelvis, where(f"{side}_hip") - root)
        knee = hip + thigh * _unit(p[f"{side}_knee"] - p[f"{side}_hip"])
        ankle = knee + shin * _unit(p[f"{side}_ankle"] - p[f"{side}_knee"])
        heel, toes = p[f"{side}_heel"], (p[f"{side}_big"] + p[f"{side}_small"]) / 2
        low, pace = np.minimum(heel[:, 2], toes[:, 2]), np.linalg.norm(np.gradient((heel + toes) / 2, times, axis=0), axis=1)
        rest[side] = _calm(((low < 0.07) & (pace < 0.45)).astype(float), FPS, 6).clip(0, 1)
        ahead = _unit(toes - heel)
        flatly = ahead * [1, 1, 0]
        level = rest[side][:, None] * (np.abs(ahead[:, 2:]) < 0.45)
        ahead = _unit(ahead * (1 - level) + _unit(flatly) * level)
        up = _unit(_unit(p[f"{side}_knee"] - p[f"{side}_ankle"]) * (1 - level) + np.array([0, 0, 1.0]) * level)
        left = _unit(np.cross(up, ahead))
        targets |= {f"{side}_hip": hip, f"{side}_knee": knee, f"{side}_ankle": ankle, f"{side}_toe": ankle + before * ahead, f"{side}_side": ankle + beside * left}
        if arms:
            spot = targets[f"{side}_shoulder"] = waist + on(chest, where(f"{side}_shoulder") - where("torso"))
            for a, b in (("shoulder", "elbow"), ("elbow", "wrist"), ("wrist", "hand")):
                if f"{side}_{b}" in at:
                    spot = targets[f"{side}_{b}"] = spot + long(f"{side}_{a}", f"{side}_{b}") * _unit(p[f"{side}_{b}"] - p[f"{side}_{a}"])

    # Where it stands: the lowest part touches the floor, higher only in a jump, and a foot at rest does not slide.
    ground = np.minimum.reduce([targets["l_ankle"][:, 2] - sole, targets["r_ankle"][:, 2] - sole, targets["l_knee"][:, 2] - robot.knee, targets["r_knee"][:, 2] - robot.knee])
    air = np.minimum.reduce([p[k][:, 2] for k in ("l_heel", "l_big", "r_heel", "r_big")])
    leap = np.where(np.maximum(rest["l"], rest["r"]) < 0.3, np.maximum(air - 0.05, 0), 0) * scale
    height = _calm(leap - ground, FPS, 5)
    path = np.column_stack([_settle(hips[:, :2] * scale, [(rest[s], targets[f"{s}_ankle"][:, :2]) for s in "lr"]), height])
    path[:, :2] -= path[0, :2]
    targets = {name: spot + path for name, spot in targets.items()}
    # Both feet of someone who stands on both are on the floor, whatever the camera made of it.
    for side in "lr":
        lift = rest[side] * np.clip(sole - targets[f"{side}_ankle"][:, 2], -0.4 * scale, 0.4 * scale)
        for part in ("knee", "ankle", "toe", "side"):
            targets[f"{side}_{part}"][:, 2] += lift * (0.5 if part == "knee" else 1)
    targets = {at[name]: spot for name, spot in targets.items()}

    weigh = {"pelvis": 1, "up": 0.6, "torso": 0.3, "chest": 1, "side": 0.4, "toe": 0.8, "hip": 0.5, "knee": 0.5, "ankle": 1.5, "shoulder": 0.3, "elbow": 0.7, "wrist": 0.7, "hand": 0.2}
    weights = {spot: weigh[part.split("_")[-1]] for part, spot in at.items()}
    first = model.qpos0.copy()
    first[:3], first[7:] = path[0], robot.home
    qpos, miss = ovmotion.retarget(model, targets, times, weights=weights, start=first, smooth=0.03, rounds=12)
    qpos[:, :3], qpos[:, 7:] = _calm(qpos[:, :3], FPS, 8), np.clip(_calm(qpos[:, 7:], FPS, 8), *np.where(model.jnt_limited[1:, None], model.jnt_range[1:], [-np.inf, np.inf]).T)
    # What the joint limits changed can leave a foot in the floor.
    for i, q in enumerate(qpos):
        data.qpos[:] = q
        mujoco.mj_kinematics(model, data)
        height[i] = (robot.lowest(data) if robot.lowest else min(where(f"{s}_ankle")[2] for s in "lr") - sole) - leap[i]
    qpos[:, 2] -= _calm(height, FPS, 5)
    qvel, _ = ovmotion._rates(model, qpos, times)
    qvel[:, 6:] = np.clip(qvel[:, 6:], -20, 20)
    important = [i for i, n in enumerate(targets) if n in [at[k] for k in at if k.endswith(("knee", "ankle", "elbow", "wrist", "chest"))]]
    return SimpleNamespace(times=times, qpos=qpos, qvel=qvel, miss=miss[:, important].mean(1), points=p, scale=scale, rest=rest)


def _settle(path, feet):
    """The walked path that keeps close to what was seen while no resting foot slides: one linear least squares problem."""
    from scipy.sparse import diags, eye
    from scipy.sparse.linalg import spsolve

    n = len(path)
    step = diags([-np.ones(n - 1), np.ones(n - 1)], [0, 1], (n - 1, n))
    bend = diags([-np.ones(n - 2), np.ones(n - 2)], [0, 1], (n - 2, n - 1)) @ step
    a, b = 0.0004 * eye(n), 0.0004 * path
    a = a + 0.5 * bend.T @ bend
    seen = np.diff(path, axis=0)
    loose = np.ones(n - 1) * 0.02
    a, b = a + step.T @ diags(loose) @ step, b + step.T @ (loose[:, None] * seen)
    for rest, foot in feet:
        hold = 4 * np.minimum(rest[1:], rest[:-1]) ** 2
        a, b = a + step.T @ diags(hold) @ step, b - step.T @ (hold[:, None] * np.diff(foot, axis=0))
    return np.column_stack([spsolve(a.tocsc(), b[:, k]) for k in range(2)])


# ---------------------------------------------------------------- The controller

def _weights(path):
    """The numbers in a PyTorch file, read without PyTorch. Nothing but arrays can come out of it."""
    kinds = {"FloatStorage": np.float32, "LongStorage": np.int64, "DoubleStorage": np.float64, "BoolStorage": np.bool_}

    class Plain(dict):
        pass

    class Reader(pickle.Unpickler):
        def find_class(self, module, name):
            if name in kinds:
                return name
            if name == "_rebuild_tensor_v2":
                return lambda store, start, shape, stride, *_: np.lib.stride_tricks.as_strided(store[start:], shape, [s * store.itemsize for s in stride]).copy()
            if (module, name) == ("collections", "OrderedDict"):
                return Plain
            raise pickle.UnpicklingError(f"{module}.{name} is not allowed in a file of weights.")

        def persistent_load(self, key):
            _, kind, number, _, _ = key
            return np.frombuffer(archive.read(f"{top}/data/{number}"), kinds[kind])

    with zipfile.ZipFile(path) as archive:
        top = archive.namelist()[0].split("/")[0]
        return Reader(archive.open(f"{top}/data.pkl")).load()


class MimicNow:
    """The trained controller: the last ten states of the robot and the next ten moments of the plan in, 29 joint targets out."""

    def __init__(self, path, robot):
        saved = _weights(path)
        self.net, self.robot, self.symmetric = saved["pi"], robot, "symmetric_policy" in saved["pi"]
        mirror = [robot.names.index(n.replace("left_", "@").replace("right_", "left_").replace("@", "right_")) for n in robot.names]
        flip = np.array([-1.0 if n.endswith(("_roll", "_yaw")) else 1.0 for n in robot.names])
        way, spin, turn = [1, -1, 1], [-1, 1, -1], [1, -1, -1, 1, 1, -1]
        at = lambda start: [start + i for i in mirror]
        self.act = np.array(mirror), flip
        self.obs = np.array([*at(0), *at(29), *range(58, 64), *at(64), *range(93, 99)]), np.concatenate([flip, flip, spin, way, flip, turn])
        one = [*range(15), *at(15), *at(44)]
        self.goal = np.array([73 * k + i for k in range(10) for i in one]), np.tile(np.concatenate([way, turn, way, spin, flip, flip]), 10)
        motor = robot.model.actuator_biasprm[:, 2] / robot.model.actuator_biasprm[:, 1]
        self.lead = 0.25 * motor

    def _through(self, name, x):
        layers = sorted({int(k.split(".")[1]) for k in self.net if k.startswith(name + ".")})
        for i in layers:
            x = x @ self.net[f"{name}.{i}.weight"].T + self.net[f"{name}.{i}.bias"]
            if i != layers[-1]:
                x = np.where(x > 0, x, np.expm1(np.minimum(x, 0)))
        return x

    def _norm(self, name, x):
        return (x - self.net[f"{name}.mean"]) / np.sqrt(self.net[f"{name}.var"] + 1e-4)

    def __call__(self, history, goal):
        if self.symmetric:
            history, goal = np.stack([history, history[:, self.obs[0]] * self.obs[1]]), np.stack([goal, goal[self.goal[0]] * self.goal[1]])
        else:
            history, goal = history[None], goal[None]
        history, goal = history.astype(np.float32), goal.astype(np.float32)
        code = np.tanh(self._through("enc", self._norm("goal_norm", goal)))
        out = self._through("dec", np.concatenate([code, self._norm("obs_norm", history).reshape(len(goal), -1)], 1))
        out = out + (goal[:, 15:44] - self.robot.home + self.lead * goal[:, 44:73] * 10) / self.robot.gain
        return (out[0] + out[1][self.act[0]] * self.act[1]) / 2 if self.symmetric else out[0]


def _turns(quaternions):
    w, x, y, z = _unit(np.asarray(quaternions, float)).T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)


def follow(robot, plan, files, push=0.0, tell=lambda share: None):
    """Physics from the first frame on, with nothing holding the robot. `.held` is how long it kept up, in seconds: it has failed
    once the pelvis is 25 cm off its height or tips over. `.off` is how far the bodies are from the plan, in metres, seen from the pelvis."""
    import mujoco

    model, data, ghost = robot.model, mujoco.MjData(robot.model), mujoco.MjData(robot.model)
    brain, last = MimicNow(Path(files) / "mimicnow.pt", robot), len(plan.times) - 1
    turn, before, history = _turns(plan.qpos[:, 3:7]), np.zeros(29), None
    data.qpos[:], data.qvel[:] = plan.qpos[0], plan.qvel[0]
    bodies = [model.body(n).id for n in ("pelvis", "torso_link", *(f"{s}_{b}" for s in ("left", "right") for b in ("hip_roll_link", "knee_link", "ankle_roll_link", "shoulder_roll_link", "elbow_link", "wrist_yaw_link")))]
    out, limits = SimpleNamespace(qpos=[], off=[], share=[], slip=[], held=None), model.actuator_forcerange[:, 1]
    for f in range(last + 1):
        now = _turns(data.qpos[None, 3:7])[0]
        rel = now.T @ turn[f]
        state = np.concatenate([data.qpos[7:] - robot.home, data.qvel[6:], data.qvel[3:6], -now[2], before, rel[:, :2].ravel()])
        history = np.tile(state, (10, 1)) if history is None else np.vstack([history[1:], state])
        ahead = np.minimum(np.arange(f + 1, f + 11), last)
        yaw = np.arctan2(turn[f][1, 0], turn[f][0, 0])
        flat = np.array([[np.cos(yaw), np.sin(yaw), 0], [-np.sin(yaw), np.cos(yaw), 0], [0, 0, 1]])
        goal = np.concatenate([(plan.qpos[ahead, :3] - plan.qpos[f, :3]) @ flat.T, (flat @ turn[ahead])[:, :, :2].reshape(10, 6),
                               np.einsum("fji,fj->fi", turn[ahead], plan.qvel[ahead, :3]), plan.qvel[ahead, 3:6], plan.qpos[ahead, 7:], 0.1 * plan.qvel[ahead, 6:]], 1).ravel()
        before = brain(history, goal)
        ghost.qpos[:] = plan.qpos[f]
        mujoco.mj_kinematics(model, ghost)
        mujoco.mj_kinematics(model, data)
        spin = now @ turn[f].T
        spin = np.arctan2(spin[1, 0], spin[0, 0])
        around = np.array([[np.cos(spin), -np.sin(spin), 0], [np.sin(spin), np.cos(spin), 0], [0, 0, 1]])
        wanted = (ghost.xpos[bodies] - ghost.xpos[1]) @ around.T
        out.qpos.append(data.qpos.copy())
        out.off.append(np.linalg.norm(data.xpos[bodies] - data.xpos[1] - wanted, axis=1).mean())
        out.slip.append(np.linalg.norm(data.qpos[:2] - plan.qpos[f, :2]))
        out.share.append(np.max(np.abs(data.actuator_force) / limits))
        if out.held is None and (abs(plan.qpos[f, 2] - data.qpos[2]) > 0.25 or abs(turn[f][2, 2] - now[2, 2]) > 0.8):
            out.held = plan.times[f]
        if out.held is not None and plan.times[f] > out.held + 1:
            break
        data.ctrl[:] = robot.home + robot.gain * before
        for _ in range(4):
            mujoco.mj_step(model, data)
        if f % 50 == 0:
            tell(f / last)
    out.times, out.fell = plan.times[:len(out.qpos)], out.held is not None
    out.held = plan.times[-1] if out.held is None else out.held
    out.qpos, out.off, out.share, out.slip = map(np.array, (out.qpos, out.off, out.share, out.slip))
    return out


# ---------------------------------------------------------------- What is handed over

def film(robot, plan, ran, path):
    """The robot in physics, the plan as its ghost, and the person as a stick figure beside it."""
    import trimesh

    import ovmotion

    show = ovmotion.Film(robot.model)
    for i, t in enumerate(ran.times):
        show.add(t, ran.qpos[i], plan.qpos[i], {"Off the plan (mm)": 1000 * ran.off[i], "Hardest motor (%)": 100 * ran.share[i]})
    picks = [int(round(t * FPS)) for t in show.times]
    middle = plan.qpos[picks, :3]
    size = plan.scale  # the person is shown as tall as the robot
    beside, stick, moves = np.array([0, 1.4 * size, 0]), {}, {}
    for a, b in BONES:
        start, end = plan.points[a][picks], plan.points[b][picks]
        long = size * np.median(np.linalg.norm(plan.points[b] - plan.points[a], axis=1))
        bone = trimesh.creation.capsule(long, 0.036 * size, count=[12, 8])
        bone.apply_translation([0, 0, -bone.bounds.mean(0)[2]])
        way = _unit(end - start)
        turn = _unit(np.column_stack([1 + way[:, 2], -way[:, 1], way[:, 0], np.zeros(len(way))]) + [1e-9, 0, 0, 0])
        centre = (start + end) / 2 * [1, 1, 1]
        stick[f"You {a} {b}"], moves[f"You {a} {b}"] = [(bone, (0.86, 0.6, 0.36))], np.hstack([centre, turn])
    hips = (plan.points["l_hip"] + plan.points["r_hip"])[picks] / 2
    drift = (middle - size * hips) * [1, 1, 0] + beside  # the person walks along with the robot, one step to its left
    for name in moves:
        moves[name][:, :3] = size * moves[name][:, :3] + drift
    show.save(path, limits={"Hardest motor (%)": "<= 100"}, extra=(stick, moves))


def table(robot, plan, path):
    """The motion as robots are fed it: one row for each 1/50 s, pelvis position, quaternion x y z w, then the joints in radians."""
    rows = np.column_stack([plan.times, plan.qpos[:, :3], plan.qpos[:, [4, 5, 6, 3]], plan.qpos[:, 7:]])
    np.savetxt(path, rows, "%.5f", ",", header=",".join(["time", "x", "y", "z", "qx", "qy", "qz", "qw", *robot.names]), comments="")


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("film")
    ask.add_argument("out", type=Path)
    ask.add_argument("--files", type=Path, default=Path.home() / ".openvertical/toolbox/motion")
    ask.add_argument("--start", type=float, default=0)
    ask.add_argument("--end", type=float)
    ask.add_argument("--robot", default="unitree_g1", help="a humanoid of MuJoCo Menagerie, or your own .xml, .urdf, .zip or folder")
    want = ask.parse_args()

    def tell(step, share=0.0):
        print(json.dumps({"step": step, "share": round(min(max(share, 0), 1), 3)}), flush=True)

    try:
        tell("watch")
        (want.out / "seen").mkdir(parents=True, exist_ok=True)
        seen = watch(want.film, want.files, want.start, want.end, keep=want.out / "seen", tell=lambda s: tell("watch", s))
        tell("fit")
        if want.robot == "unitree_g1":  # the one that MimicNow was trained on
            robot, drive = g1(want.files / "data/g1_description"), follow
        else:
            import ovrobots

            robot, drive = ovrobots.load(want.robot), ovrobots.follow
        tries, best = [], None
        # Too fast for its motors is the usual reason for a fall, so a fall is followed by a slower try.
        for speed in (1.0, 0.8, 0.6):
            plan = robot_motion(robot, seen, speed)
            tell("test")
            ran = drive(robot, plan, want.files, tell=lambda s: tell("test", s))
            tries.append({"speed": speed, "seconds": round(float(plan.times[-1]), 2), "held": round(float(ran.held), 2), "fell": ran.fell})
            if best is None or not ran.fell:
                best = plan, ran, speed
            if not ran.fell:
                break
        plan, ran, speed = best
        tell("save")
        film(robot, plan, ran, want.out / "motion.glb")
        table(robot, plan, want.out / "motion.csv")
        standing = ran.times <= ran.held
        result = {"fell": ran.fell, "held": round(float(ran.held), 2), "seconds": round(float(plan.times[-1]), 2), "speed": speed, "tries": tries, "notes": seen.notes, "robot_notes": robot.notes,
                  "from": round(seen.start, 2), "off_mm": round(1000 * float(ran.off[standing].mean())), "drift_mm": round(1000 * float(ran.slip[standing][-1])),
                  "motor": round(100 * float(np.percentile(ran.share[standing], 99))) if np.isfinite(robot.model.actuator_forcerange[robot.model.actuator_forcelimited.astype(bool)]).any() else None, "limits_mm": round(1000 * float(plan.miss.mean())),
                  "pictures": len(list((want.out / "seen").glob("*.jpg"))), "every": EVERY}
        (want.out / "result.json").write_text(json.dumps(result, indent=1))
        print(json.dumps({"done": result}), flush=True)
    except ValueError as problem:
        print(json.dumps({"error": str(problem)}), flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
