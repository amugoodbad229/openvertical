"""The cameras of a real robot, live: one on each wrist and one above both arms, as on Flash ALOHA and Live Imitation.

agent_kit/ovcamera.py reads them in a process of its own, which runs only while somebody looks or records. A recording is a run
like any other (agent_kit/ovrecord.py), so it opens in the Viewer and an agent can go on from it.
"""

from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Full, Queue
import subprocess
from threading import Condition, Thread
import time
from uuid import uuid4

from backend import agents, goal_runs
from backend.agent_kit import ovcamera

KNOWN = Path(os.environ.get("OPENVERTICAL_CAMERAS") or Path.home() / ".openvertical" / "cameras.json")
PLACES = {"left": "Left wrist", "overhead": "Overhead", "right": "Right wrist"}
MAX_AGE = 0.2  # seconds without a picture until a camera counts as lost, the limit of Live Imitation
AWAY = 5  # seconds after the last look until the cameras are switched off
NOW = Condition()
STATE = {"proc": None, "seen": 0.0, "devices": None, "pictures": {}, "number": 0, "pace": {}, "error": {}, "take": None}


def _command():
    return [goal_runs.UV, "run", "--quiet", "--script", str(agents.KIT / "ovcamera.py")]


def _known():
    """{place: {device, name, rotate, fixed}} for the places that have a camera."""
    try:
        told = json.loads(KNOWN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in told.items() if k in PLACES and isinstance(v, dict) and v.get("device")} if isinstance(told, dict) else {}


def _keep(known):
    KNOWN.parent.mkdir(parents=True, exist_ok=True)
    fresh = KNOWN.with_suffix(".tmp")
    fresh.write_text(json.dumps(known, indent=1), encoding="utf-8")
    fresh.replace(KNOWN)
    _send(known)


def _send(known):
    if STATE["proc"]:
        try:
            STATE["proc"].stdin.write(json.dumps({k: known.get(k) for k in PLACES}).encode() + b"\n")
            STATE["proc"].stdin.flush()
        except OSError:
            pass  # it has just ended; the next look starts it again


def _read(proc):
    for place, at, data in ovcamera.packets(proc.stdout):
        with NOW:
            if place:
                name = ovcamera.PLACES[place - 1]
                STATE["number"] += 1
                STATE["pictures"][name] = (STATE["number"], at, data)
                STATE["pace"].setdefault(name, deque(maxlen=30)).append(at)
                _film(name, at, data)
            else:
                words = json.loads(data)
                if "devices" in words:
                    STATE["devices"] = words["devices"]
                if "fixed" in words and (known := _known()).get(words["place"]):
                    known[words["place"]]["fixed"] = words["fixed"]
                    STATE["error"][words["place"]] = words.get("error")
                    _keep(known)
            NOW.notify_all()
    with NOW:
        if STATE["proc"] is proc:
            STATE.update(proc=None, devices=None, pictures={}, pace={})


def _mind(proc):
    while proc.poll() is None:
        time.sleep(0.5)
        with NOW:
            if time.monotonic() - STATE["seen"] > AWAY and not STATE["take"]:
                proc.stdin.close()
                STATE.update(proc=None, devices=None, pictures={}, pace={})
                break
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:  # a driver that hangs must not keep the camera on
        goal_runs._kill(proc)


def state():
    """Who is where and how each one is doing. Switches nothing on."""
    with NOW:
        now, known = time.monotonic(), _known()
        here = None if STATE["devices"] is None else {d["id"] for d in STATE["devices"]}
        rows = []
        for key, name in PLACES.items():
            own, last, pace = known.get(key), STATE["pictures"].get(key), STATE["pace"].get(key) or [0]
            live = bool(own and last and now - last[1] <= MAX_AGE)
            rows.append({"id": key, "name": name, "device": own and own["device"], "camera": own and own["name"], "rotate": own and own["rotate"] or 0, "fixed": bool(own and own.get("fixed")), "error": STATE["error"].get(key),
                         "state": "none" if not own else "live" if live else "lost" if last or here is not None and own["device"] not in here else "starting",
                         "rate": round((len(pace) - 1) / (pace[-1] - pace[0])) if live and pace[-1] > pace[0] else 0})
        take = STATE["take"]
        return {"on": STATE["proc"] is not None, "devices": STATE["devices"], "places": rows, "take": take and {"run": take["run"], "seconds": round(now - take["from"], 1) if take["from"] else None, "missed": take["missed"]}}


def watch():
    """Somebody looks: the cameras stay on for a few more seconds."""
    with NOW:
        STATE["seen"] = time.monotonic()
        if not STATE["proc"]:
            proc = STATE["proc"] = subprocess.Popen(_command(), env=agents.environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _send(_known())
            Thread(target=_read, args=(proc,), daemon=True).start()
            Thread(target=_mind, args=(proc,), daemon=True).start()
    return state()


def choose(place, told):
    """Which camera is there, how it is turned, and whether its picture is held still."""
    if place not in PLACES:
        raise KeyError(place)
    with NOW:
        known, there = _known(), {d["id"]: d["name"] for d in STATE["devices"] or []}
        own = known.get(place)
        if "device" in told:
            if told["device"] and told["device"] not in there:
                raise ValueError("This camera is not connected.")
            if STATE["take"]:
                raise ValueError("Stop the recording first.")
            # A camera is in one place only.
            known = {k: v for k, v in known.items() if k != place and v["device"] != told["device"]}
            if told["device"]:
                own = known[place] = {"device": told["device"], "name": there[told["device"]], "rotate": 0, "fixed": None}
            for gone in PLACES.keys() - known.keys() | {place}:
                STATE["pictures"].pop(gone, None), STATE["pace"].pop(gone, None), STATE["error"].pop(gone, None)
        if told.keys() & {"rotate", "fixed"} and not own:
            raise ValueError("Choose a camera first.")
        if "rotate" in told:
            if told["rotate"] not in (0, 90, 180, 270):
                raise ValueError("A picture turns by 90, 180 or 270 degrees.")
            own["rotate"] = told["rotate"]
        if "fixed" in told:
            own["fixed"] = True if told["fixed"] else None
            STATE["error"].pop(place, None)
        _keep(known)
    return state()


def picture(place, after=0):
    """The next picture after number `after`, as (number, JPEG). None when none comes for a second."""
    if place not in PLACES:
        raise KeyError(place)
    with NOW:
        fresh = lambda: (STATE["pictures"].get(place) or (0,))[0] > after
        return STATE["pictures"][place][::2] if NOW.wait_for(fresh, 1) else None


# ---------------------------------------------------------------- Recording

def _film(name, at, data):
    """Hands a picture on to the recording, and says there when a camera was away."""
    take = STATE["take"]
    if not take or not take["from"]:
        return
    if (gap := at - take["last"].get(name, at)) > MAX_AGE:
        words = json.dumps({"text": f"{PLACES[name]} camera gave no picture for {gap:.1f} s", "level": "WARN"}).encode()
    take["last"][name] = at
    try:
        if gap > MAX_AGE:
            take["queue"].put_nowait((0, at, words))
        take["queue"].put_nowait((ovcamera.PLACES.index(name) + 1, at, data))
    except Full:
        take["missed"] += 1


def record():
    """Starts a recording of every camera that is live, as a run of its own."""
    with NOW:
        if STATE["take"]:
            raise ValueError("This is being recorded already.")
        if not any(p["state"] == "live" for p in state()["places"]):
            raise ValueError("Connect a camera first.")
        run_id, title = uuid4().hex, f"Camera recording, {datetime.now():%d %b %H:%M}"
        # shortcut: 1500 pictures may wait, 15 s of three cameras; write them to disk first when someone records on a slower computer.
        take = STATE["take"] = {"run": run_id, "from": None, "last": {}, "missed": 0, "queue": Queue(1500)}
    try:
        (goal_runs.OUTPUT / run_id).mkdir(parents=True)
        goal_runs._record(run_id, id=run_id, goal=title, message=title, thread=run_id, number=1, history=[], parent=None, approved=False, attachments=[], created_at=goal_runs._now(), status="running", stage=None, loop=[], **goal_runs._worker(None, None))
        proc = goal_runs._spawn(run_id, [goal_runs.UV, "run", "--quiet", "--script", str(agents.KIT / "ovrecord.py"), "--cameras"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        STATE["take"] = None
        raise
    Thread(target=_write, args=(take, proc), daemon=True).start()
    return state()


def _write(take, proc):
    try:
        if proc.stdout.readline().strip() == b"ready":  # the first one ever has to fetch Rerun
            with NOW:
                take["from"] = time.monotonic()
            while (got := take["queue"].get()) and proc.poll() is None:
                proc.stdin.write(ovcamera.packet(*got))
        proc.stdin.close()
        proc.stdout.read()
    except OSError:
        pass  # the run was stopped in the goal list
    code = proc.wait()
    with NOW:
        STATE["take"] = None
    stopped = take["run"] in goal_runs.STOPPED
    goal_runs._record(take["run"], status="answered" if code == 0 else "stopped" if stopped else "error", error=None if code == 0 or stopped else "The recording could not be written.")


def finish():
    """Ends the recording. Returns its run."""
    with NOW:
        if not (take := STATE["take"]):
            raise ValueError("Nothing is being recorded.")
        if not take["from"]:
            goal_runs.stop(take["run"])
    take["queue"].put(None)
    return {"run": take["run"]}
