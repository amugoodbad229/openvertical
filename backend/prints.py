"""Print: a part of a run on the bed of a 3D printer, turned the right way up and sliced.

sprue does the work, without an agent. Every setup gets a folder of its own under the run, and only the newest one is kept, so what is sliced
is what was on screen. Only `send` starts a printer, and only a person's click calls it.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from threading import Lock, Thread
from uuid import uuid4

import numpy as np

from backend import agents, goal_runs, toolbox
from backend.agent_kit import ovinfill, ovparts, ovprinter
from backend.motions import _python

SERVED = {"print_setup.glb", "print.glb", "print.gcode", "loads.glb", "infill_stress.glb", "infill_map.glb"}
SUPPORTS = {"needed": ("--supports", "on"), "waves": ("--waves",), "none": ("--supports", "off")}
BRIMS = {"auto": (), "on": ("--set", "brim_type=outer_only", "--set", "brim_width=5"), "off": ("--set", "brim_type=no_brim")}
# The ways to reach a printer, each with what has to be known: (name, usual port, what the key is called, whether there must be one).
KINDS = {"bambu": ("Bambu Lab", "", "Access code", True), "prusa": ("PrusaLink", "80", "API key", True), "octoprint": ("OctoPrint", "80", "API key", True), "klipper": ("Klipper (Moonraker)", "7125", "API key", False),
         "creality": ("Creality", "80", "API key", False), "duet": ("Duet", "80", "Password", False), "repetier": ("Repetier", "3344", "API key", True)}
WAYS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
TURN, JOBS, NAMES = Lock(), {}, []


def _row(name="sprue"):
    return next(r for r in toolbox.ROWS if r["id"] == name)


def _sprue(words, row="sprue", script="sprue.py", stderr=subprocess.PIPE):
    return subprocess.Popen(_python(_row(row), script, *map(str, words)), env=agents.environment() | {"PYTHONIOENCODING": "utf-8"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                            text=True, encoding="utf-8", errors="replace", start_new_session=os.name != "nt", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _answer(process, timeout=None):
    try:
        said, wrong = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        goal_runs._kill(process)
        raise ValueError("This took too long.") from None
    try:
        told = json.loads(said[said.index("{"):])
    except ValueError:
        raise ValueError(f"The slicer stopped. {wrong.strip()[-300:]}") from None
    if not told["ok"]:
        raise ValueError(told["why"])
    return told


def _choice():
    """What was chosen for the last print: the printer beside the desk does not change from run to run."""
    try:
        return json.loads((goal_runs.OUTPUT / "print.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _model(printer):
    """What the connection calls a Bambu printer, or nothing when it cannot start that one."""
    return ovprinter.MODELS.get(re.sub(r"^Bambu Lab | \d\.\d+ nozzle.*$", "", printer))


def _links():
    """The connected printers without their keys, and how the chosen one is likely to be reached."""
    return {name: {k: p[k] for k in ("kind", "host", "port")} | {"title": KINDS[p["kind"]][0]} for name, p in ovprinter.printers().items()}


def ways(printer):
    """How this printer can be connected, the likeliest first."""
    if printer.startswith("Bambu Lab "):
        first = ["bambu"] if _model(printer) else []
    else:
        first = [kind for kind in ("prusa", "creality") if printer.lower().startswith(kind)] + ["octoprint", "klipper", "duet", "repetier"]
    return [dict(zip(("title", "port", "key", "must"), KINDS[k]), id=k) for k in first]


def _keep(all_):
    ovprinter.OWN.mkdir(parents=True, exist_ok=True)
    draft = ovprinter.KNOWN.with_suffix(f".{uuid4().hex}")
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        json.dump(all_, file)
    draft.replace(ovprinter.KNOWN)


def _link(printer):
    try:
        return ovprinter.printers()[printer]
    except KeyError:
        raise ValueError("This printer is not connected.") from None


def link(told):
    """Connects a printer, once it has answered."""
    name, kind = str(told.get("printer") or ""), told.get("kind")
    if not name or kind not in [w["id"] for w in ways(name)]:
        raise ValueError("This printer cannot be connected yet. Save the G-code instead.")
    one = {"kind": kind} | {k: str(told.get(k) or "").strip() for k in ("host", "port", "key", "serial")} | {"model": _model(name) or ""}
    if not re.fullmatch(r"(https?://)?[\w.:\[\]-]+(/[\w./-]*)?", one["host"]) or not re.fullmatch(r"\d{0,5}", one["port"]):
        raise ValueError("That is not an address. It looks like 192.168.1.20.")
    if KINDS[kind][3] and not one["key"] or kind == "bambu" and not one["serial"]:
        raise ValueError(f"The {KINDS[kind][2].lower()}{' and the serial number are' if kind == 'bambu' else ' is'} missing.")
    one["port"] = one["port"] or KINDS[kind][1]
    now = ovprinter.state(one)
    if now["state"] == "offline":
        raise ValueError(" ".join(now["problems"]) or "No printer answers at this address. Is it on, and in the same network?")
    with TURN:
        _keep(ovprinter.printers() | {name: one})
    return now


def unlink(told):
    with TURN:
        _keep({name: p for name, p in ovprinter.printers().items() if name != told.get("printer")})
    return {}


def watch(printer):
    return ovprinter.state(_link(printer))


def halt(told):
    ovprinter.call(_link(told.get("printer")), "cancel_print")
    return {}


def send(run_id, key):
    """A person has looked at the plate and clicked: the program goes to the printer it was sliced for, and starts."""
    path, title = file(run_id, key, "print.gcode")
    if state(run_id, key)["status"] != "done":
        raise ValueError("Slice it first.")
    printer = _link(json.loads((path.parent / "setup.json").read_text(encoding="utf-8"))["printer"])
    ovprinter.call(printer, "upload_gcode", 300, gcode_path=str(path), filename=title, print=True)  # it looks at temperatures and at what the printer is doing first
    return {}


def refresh():
    """New printers, once a day. How they come about: https://github.com/amugoodbad229/sprue/blob/main/docs/UPDATES.md"""
    while not toolbox.STOP.is_set():
        there = toolbox._installed(_row())
        if there:
            try:
                if _answer(_sprue(["update"]), 300)["new"]:
                    NAMES.clear()
            except (OSError, ValueError):
                pass  # without a connection the printers stay as they are
        toolbox.STOP.wait(24 * 3600 if there else 60)


def printers():
    if not toolbox._installed(_row()):
        return {"ready": False, "note": toolbox.STATE["sprue"]["note"] or "The 3D printing tools are still being set up.", "printers": [], "choice": {}}
    if not NAMES:
        NAMES[:] = _answer(_sprue(["printers", "--all"]), 120)["printers"]
    return {"ready": True, "note": "", "printers": NAMES, "choice": _choice(), "links": _links()}


def parts(path, corners=None):
    """The parts of a GLB by the names the viewer shows: {name: triangles in mm with z up, (n, 3, 3)}. `corners` gets which points of the file each triangle stands on."""
    tree, blob = ovparts._read(path)
    out = {}

    def numbers(index):
        a = tree["accessors"][index]
        view = tree["bufferViews"][a["bufferView"]]
        kind, wide = np.dtype({5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]), {"SCALAR": 1, "VEC3": 3}[a["type"]]
        return np.ndarray((a["count"], wide), kind, blob, view.get("byteOffset", 0) + a.get("byteOffset", 0), (view.get("byteStride") or wide * kind.itemsize, kind.itemsize))

    def walk(index, over, above):
        node = tree["nodes"][index]
        here, name = over @ ovparts._own(node), node.get("name") or above
        if "mesh" in node and name not in out and not name.startswith("Reference "):
            pieces, points, many = [], [], 0
            for piece in tree["meshes"][node["mesh"]]["primitives"]:
                if piece.get("mode", 4) == 4:
                    spots = (numbers(piece["attributes"]["POSITION"]) @ here[:3, :3].T + here[:3, 3])[:, [0, 2, 1]] * (1000, -1000, 1000)
                    order = numbers(piece["indices"])[:, 0].astype(np.int64) if "indices" in piece else np.arange(len(spots))
                    points.append(order.reshape(-1, 3) + many)
                    many, spots = many + len(spots), spots[order]
                    pieces.append(spots.reshape(-1, 3, 3)[:, :: -1 if np.linalg.det(here[:3, :3]) < 0 else 1])
            if pieces:
                out[name] = np.concatenate(pieces)
                if corners is not None:
                    corners[name] = np.concatenate(points)
        for child in node.get("children", ()):
            walk(child, here, name)
    for root in tree["scenes"][tree.get("scene", 0)]["nodes"]:
        walk(root, np.eye(4), "Part")
    return out


def _numbers(value, count):
    if not isinstance(value, list) or len(value) != count or not all(isinstance(v, (int, float)) for v in value):
        raise ValueError("That is not a position.")
    return value


def setup(run_id, told):
    """Puts a part on the bed of the chosen printer. Returns the scene to show and what there is to know about it."""
    folder = goal_runs.folder_of(run_id).resolve()
    path = (folder / str(told.get("file"))).resolve()
    if not path.is_relative_to(folder) or path.suffix.lower() != ".glb" or not path.is_file():
        raise KeyError(run_id)
    if not toolbox._installed(_row()):
        raise ValueError(printers()["note"])
    choice = {k: str(told.get(k) or usual) for k, usual in (("printer", ""), ("material", "PLA"), ("quality", "normal"), ("plate", ""))}
    if not choice["printer"]:
        raise ValueError("Choose your printer.")
    # A name with a dash in front would be read as an option.
    words = [f"--{k}={v}" for k, v in choice.items() if v] + [f"--copies={min(200, max(1, int(told.get('copies') or 1)))}"]
    if told.get("scale") is not None:
        words.append(f"--scale={float(told['scale'])}")
    if told.get("turn"):
        words += ["--turn", *_numbers(told["turn"], 9)]
    if told.get("face"):  # where the model was clicked: metres with y up
        x, y, z = _numbers(told["face"], 3)
        words += ["--face-down", 1000 * x, -1000 * z, 1000 * y]
    elif told.get("then"):
        words.append(f"--then={told['then']}")
    with TURN:
        stop(run_id)
        corners = {}
        there = parts(path, corners)
        if not there:
            raise ValueError("There is no solid in this model.")
        name = told.get("part") if told.get("part") in there else next(iter(there))
        key = uuid4().hex
        here = folder / ".print" / key
        here.mkdir(parents=True)
        rows = np.zeros(len(there[name]), [("n", "<3f4"), ("p", "<f4", (3, 3)), ("a", "<u2")])
        rows["p"] = there[name]
        (here / "part.stl").write_bytes(b"\0" * 80 + struct.pack("<I", len(rows)) + rows.tobytes())
        try:
            facts = _answer(_sprue(["setup", here / "part.stl", *words, "--out", here]), 300)
        except ValueError as problem:
            shutil.rmtree(here, ignore_errors=True)
            raise ValueError(str(problem).replace("part.stl", name)) from None
        np.save(here / "corners.npy", corners[name])
        for old in here.parent.iterdir():
            if old != here and (old / "loads.json").is_file():  # another plastic or finer layers: the part and its loads are the same
                was = json.loads((old / "setup.json").read_text(encoding="utf-8"))
                if (was.get("file"), was["part"], was["turn"], was["part_mm"], was["copies"]) == (told["file"], name, facts["turn"], facts["part_mm"], facts["copies"]):
                    shutil.copy(old / "loads.json", here)
            if old != here:
                shutil.rmtree(old, ignore_errors=True)
        (goal_runs.OUTPUT / "print.json").write_text(json.dumps(choice | {"plate": facts["plate"] if choice["plate"] else ""}), encoding="utf-8")
        facts = {k: v for k, v in facts.items() if k not in ("ok", "part", "preview", "took_s")} | {"key": key, "file": told["file"], "part": name, "parts": list(there), "material": choice["material"], "quality": choice["quality"], "ways": ways(facts["printer"])}
        (here / "setup.json").write_text(json.dumps(facts), encoding="utf-8")
    return facts


def _place(run_id, key):
    here = goal_runs.folder_of(run_id) / ".print" / key
    if not re.fullmatch(r"[0-9a-f]{32}", key) or not (here / "setup.json").is_file():
        raise KeyError(key)
    return here


def slice(run_id, key, told):
    """Starts the slicer on a setup, in the background."""
    here = _place(run_id, key)
    facts = json.loads((here / "setup.json").read_text(encoding="utf-8"))
    if not facts["fits"]:
        raise ValueError(facts["why_not"])
    try:
        words = [*SUPPORTS[told.get("supports", "needed")], *BRIMS[told.get("brim", "auto")]]
    except KeyError:
        raise ValueError("That setting is not known.") from None
    if told.get("optimized"):
        try:
            found = json.loads((here / "infill.json").read_text(encoding="utf-8"))
        except OSError:
            raise ValueError("Optimize the infill first.") from None
        words += ["--set", f"sparse_infill_density={found['base']}%", "--set", "sparse_infill_pattern=gyroid"]
        for name, percent in found["files"]:
            words += ["--zone", here / name, percent]
    elif told.get("infill") is not None:
        words += ["--set", f"sparse_infill_density={min(100, max(0, int(told['infill'])))}%"]
    if told.get("smooth"):
        words.append("--smooth-top")
    with TURN:
        stop(run_id)
        process = _sprue(["print", here / "print_setup.stl", f"--printer={facts['printer']}", f"--material={facts['material']}", f"--quality={facts['quality']}", f"--plate={facts['plate']}", *words, "--out", here])
        job = JOBS[run_id] = {"key": key, "what": "print", "status": "running", "process": process}
    Thread(target=_finish, args=(job,), daemon=True).start()
    return state(run_id, key)


def _finish(job):
    try:
        told = _answer(job["process"])
        sums = told["statistics"]
        job["result"] = {"seconds": sums["time"], "grams": sums["weight"], "meters": round(sum(f["length"] for f in sums["filaments"]) / 1000, 2), "layers": sums["layer_count"], "warnings": [w for w in told["warnings"] if "automatically cap" not in w], "before": told["before"]}
        job["status"] = "done"
    except Exception as problem:  # whatever went wrong, nobody waits for it for ever
        job["error"], job["status"] = str(problem).replace("print_setup.stl", "The part"), "error"


def state(run_id, key, what="print"):
    _place(run_id, key)
    job = JOBS.get(run_id)
    there = job and (job["key"], job["what"]) == (key, what)
    return {k: job.get(k) for k in ("status", "result", "error", *(("stage", "share") if what == "infill" else ()))} if there else {"status": "ready", "result": None, "error": None}


def _lying(here):
    """The part as it lies on the bed, the faces of it, and how far the other copies are."""
    known = here / "part.npz"
    if not known.is_file():
        copies = json.loads((here / "setup.json").read_text(encoding="utf-8"))["copies"]
        whole = np.fromfile(here / "print_setup.stl", [("n", "<3f4"), ("p", "<f4", (3, 3)), ("a", "<u2")], offset=84)["p"].astype(float).reshape(copies, -1, 3, 3)
        order = np.load(here / "corners.npy").reshape(-1, 3)
        # The points of a CAD file belong to one face each: what hangs together by them is a face.
        name = ovinfill._groups(int(order.max()) + 1, order[:, [0, 1]].ravel(), order[:, [1, 2]].ravel())[order[:, 0]]
        np.savez(known, tris=whole[0], face=ovinfill.faces(whole[0], name), moves=(whole[:, 0, 0] - whole[0, 0, 0]))
    with np.load(known) as data:
        return data["tris"], data["face"]


def loads(run_id, key, told):
    """Where the part is held and pushed. `told` has what is there now and perhaps a click; the answer has what is there then, and loads.glb shows it."""
    here = _place(run_id, key)
    tris, face = _lying(here)
    try:
        now = {k: v for k, v in json.loads((here / "loads.json").read_text(encoding="utf-8")).items() if k in ("held", "forces", "safety")}
    except OSError:
        now = {"held": [], "forces": [], "safety": 3}
    many = int(face.max()) + 1

    def number(value, low, high):
        if not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"That is not a number from {low:g} to {high:g}.")
        return value
    held = [int(number(k, 0, many - 1)) for k in told.get("held", now["held"])]
    asked = [dict(f) for f in told.get("forces", now["forces"])][:20]
    if touch := told.get("touch"):
        found = re.fullmatch(r"Face (\d+)", str(touch.get("part")))
        k = int(found[1]) - 1 if found else -1
        if 0 <= k < many:
            x, y, z = _numbers(touch.get("at"), 3)
            was = k in held or k in [f["face"] for f in asked]
            again = k in held if touch.get("as") == "held" else k not in held and was  # a second click takes it away
            held, asked = [h for h in held if h != k], [f for f in asked if f["face"] != k]
            if not again and touch.get("as") == "held":
                held.append(k)
            elif not again:
                asked.append({"face": k, "click": [1000 * x, -1000 * z, 1000 * y], "spot": False, "direction": None, "newtons": 50})
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area = np.linalg.norm(normal, axis=1)
    forces = []
    for f in asked:
        on = face == int(number(f["face"], 0, many - 1))
        out = normal[on].sum(0) / area[on].sum()
        flat = float(np.linalg.norm(out)) > 0.99
        direction = f.get("direction") or ("in" if flat else "-z")
        if direction not in WAYS and not (flat and direction in ("in", "out")):
            raise ValueError("That direction is not known.")
        way = np.array(WAYS[direction], float) if direction in WAYS else out / np.linalg.norm(out) * (1 if direction == "out" else -1)
        click = _numbers(f.get("click"), 3)
        at = click if f.get("spot") else ((tris[on].mean(1) * area[on, None]).sum(0) / area[on].sum()).tolist()
        forces.append({"face": int(f["face"]), "click": click, "spot": bool(f.get("spot")), "direction": direction, "flat": flat, "newtons": number(f.get("newtons"), 0.01, 1e6), "at": at, "way": way.tolist(), "into": bool(way @ out <= 1e-6)})
    after = {"held": held, "forces": forces, "safety": number(told.get("safety", now["safety"]), 1, 10)}
    if after != now or not (here / "loads.glb").is_file():
        with TURN:
            stop(run_id)
            (here / "infill.json").unlink(missing_ok=True)
            ovinfill.scene(here / "loads.glb", tris, face, held, forces)
            (here / "loads.json").write_text(json.dumps(after), encoding="utf-8")
    return after | {"version": sha256(json.dumps(after).encode()).hexdigest()[:8]}


def optimize(run_id, key):
    """Starts the stress analysis that finds how dense the infill has to be, in the background."""
    here = _place(run_id, key)
    row, facts, now = _row("infill"), json.loads((here / "setup.json").read_text(encoding="utf-8")), loads(run_id, key, {})
    if not toolbox._installed(row):
        raise ValueError(toolbox.STATE["infill"]["note"] or "The tools for this are still being set up.")
    if not now["held"] or not now["forces"]:
        raise ValueError("Click where the part is held and where the force acts.")
    if facts["material"] not in ovinfill.PLASTICS:
        raise ValueError(f"How strong printed {facts['material']} is, is not known here. This works with {', '.join(ovinfill.PLASTICS)}.")
    with TURN:
        stop(run_id)
        (here / "infill.json").unlink(missing_ok=True)
        (here / "loads.json").write_text(json.dumps(now | {"material": facts["material"], "skin_mm": facts.get("skin_mm", 0.87)}), encoding="utf-8")
        process = _sprue([here], "infill", "ovinfill.py", subprocess.STDOUT)
        job = JOBS[run_id] = {"key": key, "what": "infill", "status": "running", "process": process, "stage": "Starting", "share": 0}
    Thread(target=_watch, args=(job,), daemon=True).start()
    return state(run_id, key, "infill")


def _watch(job):
    last = ""
    try:
        with job["process"].stdout as lines:
            for line in lines:
                last = line.strip() or last
                if line.startswith('{"stage"'):
                    told = json.loads(line)
                    job["stage"], job["share"] = told["stage"], told["part"]
        job["process"].wait()
        told = json.loads(last)
        job["result"], job["error"] = told.get("done"), None if "done" in told else told.get("error") or "Stopped."
        job["status"] = "error" if job["error"] else "done"
    except Exception:  # whatever went wrong, nobody waits for it for ever
        job["error"], job["status"] = f"The stress analysis stopped. {last[-300:]}", "error"


def stop(run_id):
    if (job := JOBS.get(run_id)) and job["status"] == "running":
        goal_runs._kill(job["process"])


def file(run_id, key, name):
    """One of the finished files, and the name to save it under."""
    path = _place(run_id, key) / name
    if name not in SERVED or not path.is_file():
        raise KeyError(name)
    part = json.loads((path.parent / "setup.json").read_text(encoding="utf-8"))["part"]
    return path, (re.sub(r"[^\w .-]", "_", part).strip(". ") or "part") + ".gcode" if name.endswith(".gcode") else None
