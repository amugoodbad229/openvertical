"""Motion: a film of a person becomes the motion of a robot, tested in physics.

Each film gets a folder with its motion.json. The work is done by agent_kit/ovperson.py, one film at a time and without an agent.
The robot is one of the humanoids of MuJoCo Menagerie, fetched when it is first used, or a model file of your own.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from uuid import uuid4

from backend import agents, toolbox
from backend.goal_runs import _kill

OUTPUT = Path(os.environ.get("OPENVERTICAL_MOTIONS") or Path.home() / ".openvertical" / "motions")
MAX_FILE = 2 * 10**9  # half a minute of 4K from a phone is a few hundred megabytes
KEPT = ("id", "name", "robot", "status", "step", "share", "created_at", "error", "result")
ROBOTS = {"unitree_g1": "Unitree G1", "unitree_h1": "Unitree H1", "apptronik_apollo": "Apptronik Apollo", "booster_t1": "Booster T1", "fourier_n1": "Fourier N1", "pal_talos": "PAL TALOS",
          "pndbotics_adam_lite": "PNDbotics Adam Lite", "robotis_op3": "Robotis OP3", "toddlerbot_2xc": "ToddlerBot", "berkeley_humanoid": "Berkeley Humanoid"}
TURN, LOCK, WORKING = Lock(), Lock(), {}


def _row(key):
    try:
        return json.loads((folder_of(key) / "motion.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise KeyError(key) from None


def _save(key, **updates):
    with LOCK:
        row = _row(key) | updates
        fresh = OUTPUT / key / "motion.tmp"
        fresh.write_text(json.dumps(row), encoding="utf-8")
        fresh.replace(OUTPUT / key / "motion.json")
    return row


def folder_of(key):
    if not re.fullmatch(r"[0-9a-f]{32}", str(key)) or not (OUTPUT / key).is_dir():
        raise KeyError(key)
    return OUTPUT / key


def ready():
    """Whether the tools for it are here, and what to say while they are not."""
    row = next(r for r in toolbox.ROWS if r["id"] == "motion")
    state = toolbox.STATE["motion"]
    return {"ready": toolbox._installed(row), "note": state["note"] or "The motion tools are still being set up."}


def _python(row, script, *told):
    return ["uv", "run", "--no-project", "--python", row["python"], *(p for name in toolbox._libraries(row) for p in ("--with", name)), "python", str(agents.KIT / script), *told]


def _own():
    return {p.name: p.stem for p in sorted((OUTPUT / "robots").glob("*")) if p.is_file()}


def robots():
    return [{"id": key, "name": name} for key, name in (ROBOTS | _own()).items()]


def add_robot(name, data):
    """A robot of the user's own: a .zip with its MJCF or URDF and the meshes, or a single file. It is only kept when it can be used."""
    if not ready()["ready"]:
        raise ValueError(ready()["note"])
    name = re.sub(r"[^\w .-]", "_", Path(str(name).replace("\\", "/")).name)[-80:].lstrip(". ")
    if Path(name).suffix.lower() not in (".zip", ".xml", ".urdf"):
        raise ValueError("That is not a robot. Use a .zip with its MJCF or URDF and the meshes.")
    folder, row = OUTPUT / "robots", next(r for r in toolbox.ROWS if r["id"] == "motion")
    with TemporaryDirectory() as aside:
        path = Path(aside) / name
        path.write_bytes(data)
        try:
            said = subprocess.run(_python(row, "ovrobots.py", str(path)), env=agents.environment() | {"PYTHONIOENCODING": "utf-8"}, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            said = json.loads(said.strip().splitlines()[-1])
        except (IndexError, ValueError, subprocess.TimeoutExpired):
            said = {"error": "This robot could not be read."}
        if "error" in said:
            raise ValueError(said["error"])
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, folder / name)
    return {"id": name, "name": Path(name).stem} | said


def _robot(key):
    if key in ROBOTS or key in _own():
        return key
    raise ValueError("This robot is not here.")


def snapshot():
    rows = []
    for path in OUTPUT.glob("*/motion.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if row["status"] in ("queued", "running") and row["id"] not in WORKING:  # the service was closed in the middle
            row = _save(row["id"], status="error", error="It was interrupted. Start it again.")
        rows.append({"robot": "unitree_g1"} | {k: row.get(k) for k in KEPT if k in row} | {"pictures": len(list(path.parent.glob("seen/*.jpg")))})
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)


def place(name):
    """A new folder for a film, and the file it goes into."""
    if not ready()["ready"]:
        raise ValueError(ready()["note"])
    key, end = uuid4().hex, Path(str(name)).suffix.lower()
    if end not in (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".ogv"):
        raise ValueError("That is not a film. Use MP4, MOV or WebM.")
    (OUTPUT / key).mkdir(parents=True)
    title = re.sub(r"[\x00-\x1f]", "", Path(str(name).replace("\\", "/")).stem)[:120]
    return key, title, OUTPUT / key / f"film{end}"


def start(key, name, film, robot="unitree_g1"):
    row = {"id": key, "name": name, "robot": robot, "status": "queued", "step": "watch", "share": 0, "film": film.name, "created_at": datetime.now(timezone.utc).isoformat()}
    (OUTPUT / key / "motion.json").write_text(json.dumps(row), encoding="utf-8")
    return _begin(key)


def again(key, robot=None):
    row = _row(key)
    if key in WORKING:
        return row
    if not ready()["ready"]:
        raise ValueError(ready()["note"])
    if robot:
        _save(key, robot=_robot(robot))
    return _begin(key)


def _begin(key):
    row = _save(key, status="queued", step="watch", share=0, error=None, result=None)
    WORKING[key] = None
    Thread(target=_work, args=(key, row["film"], row.get("robot", "unitree_g1")), daemon=True).start()
    return row


def _work(key, film, robot):
    try:
        with TURN:
            folder, row = OUTPUT / key, next(r for r in toolbox.ROWS if r["id"] == "motion")
            with LOCK, (folder / "error.log").open("wb") as errors:
                if key not in WORKING:
                    return
                shutil.rmtree(folder / "seen", ignore_errors=True)
                WORKING[key] = proc = subprocess.Popen(
                    _python(row, "ovperson.py", film, ".", "--files", str(toolbox.BOX / "motion"), "--robot", robot if robot in ROBOTS else str(OUTPUT / "robots" / robot)), cwd=folder,
                    env=agents.environment() | {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "OPENBLAS_NUM_THREADS": "1"}, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8", errors="replace",
                    start_new_session=os.name != "nt", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _save(key, status="running")
            end = {"error": "It could not be finished."}
            for line in proc.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if "step" in said:
                    _save(key, step=said["step"], share=said["share"])
                else:
                    end = said
            proc.wait()
            if key in WORKING:
                _save(key, **({"status": "done", "result": end["done"]} if "done" in end else {"status": "error", "error": end["error"]}))
    except KeyError:
        pass  # deleted while it was worked on
    except OSError as problem:
        _save(key, status="error", error=str(problem)[:200])
    finally:
        WORKING.pop(key, None)


def stop(key):
    folder_of(key)
    with LOCK:
        proc = WORKING.pop(key, None)
    if proc:
        _kill(proc)
        proc.wait()
    if _row(key)["status"] in ("queued", "running"):
        _save(key, status="stopped")


def delete(key):
    """The film shows a person, so it goes for good when they want that."""
    stop(key)
    shutil.rmtree(folder_of(key), ignore_errors=True)
