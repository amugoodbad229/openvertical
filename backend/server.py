import asyncio
import json
import os
import re
import shutil
import threading
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from backend.gpu_dispatcher import detect_gpu_hardware
from backend import agents, cameras, goal_runs, hardware, motions, orchestrator, prints, share, toolbox, updates, usage, validation_suite
from backend.providers import DEFAULT_PROVIDER_ID, list_providers, resolve_provider

# An installed app may not write beside itself, so it says where to.
RUNS_DIR = Path(os.environ.get("OPENVERTICAL_STUDIES") or Path(__file__).resolve().parents[1] / "runs")
RUNS_DIR.mkdir(parents=True, exist_ok=True)
clients: set[WebSocket] = set()
_MAIN_LOOP: asyncio.AbstractEventLoop | None = None


def sync_ledger() -> list[dict]:
    runs = []
    for run_dir in sorted(RUNS_DIR.glob("run_*")):
        m_file = run_dir / "metrics.json"
        if m_file.exists():
            try:
                runs.append(json.loads(m_file.read_text()))
            except Exception:
                pass
    # A fresh checkout has no generated run folders. Don't overwrite the
    # bundled ledger with an empty list just because a viewer opened the app.
    if runs:
        (RUNS_DIR / "ledger.json").write_text(json.dumps(runs, indent=2))
    return runs


async def broadcast(payload: dict):
    dead = set()
    for ws in list(clients):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.add(ws)
    clients.difference_update(dead)


def broadcast_from_thread(payload: dict) -> None:
    """Schedules a broadcast from a worker thread onto the FastAPI event loop."""
    loop = _MAIN_LOOP
    if loop is None or loop.is_closed():
        return
    try:
        asyncio.run_coroutine_threadsafe(broadcast(payload), loop)
    except Exception:
        pass


class RunFolderHandler(FileSystemEventHandler):
    """Debounced Watchdog handler covering created, modified, and atomic move events."""

    def __init__(self, loop: asyncio.AbstractEventLoop, debounce_sec: float = 0.15):
        self.loop = loop
        self.debounce_sec = debounce_sec
        self._timer: threading.Timer | None = None

    def _schedule_sync(self, src_path: str):
        if not src_path.endswith(
            ("metrics.json", "model_colored.glb", "board.svg", "runout_report.json")
        ):
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.debounce_sec, self._emit)
        self._timer.daemon = True
        self._timer.start()

    def _emit(self):
        runs = sync_ledger()
        asyncio.run_coroutine_threadsafe(
            broadcast({"type": "ledger_update", "runs": runs}), self.loop
        )

    def on_created(self, event):
        self._schedule_sync(event.src_path)

    def on_modified(self, event):
        self._schedule_sync(event.src_path)

    def on_moved(self, event):
        self._schedule_sync(event.dest_path)


class GoalRunHandler(FileSystemEventHandler):
    """Real-time watcher for live CAD, PCB, and parallel simulation writes."""

    LIVE_MODELS = {"cad.glb", "pcb.glb", "assembly.glb", "touch.glb"}

    def __init__(self, loop: asyncio.AbstractEventLoop, root: Path, debounce_sec: float = 0.06):
        self.loop = loop
        self.root = root.resolve()
        self.debounce_sec = debounce_sec
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, int]] = {}
        self._timer: threading.Timer | None = None

    def _handle(self, raw_path: str):
        try:
            p = Path(raw_path).resolve()
            rel = p.relative_to(self.root)
        except Exception:
            return
        if len(rel.parts) < 2 or rel.parts[1] == "history" or p.name.startswith("."):
            return
        name = p.name.lower()
        if not (name.endswith(".glb") or name in {"state.json", "activity.jsonl", "review.json"} or rel.parts[1] == "view"):
            return
        run_id = rel.parts[0]
        rel_in_run = Path(*rel.parts[1:]).as_posix()
        if len(rel.parts) == 2 and name in self.LIVE_MODELS and p.is_file():
            try:
                from backend.agent_kit import ovparts
                ovparts.snapshot(p)
            except Exception:
                pass
        try:
            mtime = p.stat().st_mtime_ns // 10**6 if p.is_file() else 0
        except OSError:
            mtime = 0
        with self._lock:
            self._pending[run_id] = (rel_in_run, mtime)
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_sec, self._flush)
            self._timer.daemon = True
            self._timer.start()

    def _flush(self):
        with self._lock:
            batch = dict(self._pending)
            self._pending.clear()
        for run_id, (rel_path, mtime) in batch.items():
            asyncio.run_coroutine_threadsafe(
                broadcast({"type": "goal_run_update", "run_id": run_id, "file": rel_path, "at": mtime}),
                self.loop,
            )

    def on_created(self, event):
        if not event.is_directory:
            self._handle(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self._handle(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._handle(event.dest_path)


def _wake():
    while not toolbox.STOP.wait(30):
        try:
            goal_runs.wake()
        except Exception as trouble:  # one broken run must not keep the others asleep
            print(f"A paused run was not continued: {trouble}", flush=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _MAIN_LOOP
    loop = asyncio.get_running_loop()
    _MAIN_LOOP = loop
    observer = Observer()
    observer.schedule(RunFolderHandler(loop), str(RUNS_DIR), recursive=True)
    goal_runs.OUTPUT.mkdir(parents=True, exist_ok=True)
    observer.schedule(GoalRunHandler(loop, goal_runs.OUTPUT), str(goal_runs.OUTPUT), recursive=True)
    observer.start()
    toolbox.start()
    threading.Thread(target=prints.refresh, daemon=True).start()
    threading.Thread(target=_wake, daemon=True).start()
    threading.Thread(target=share.free, args=(goal_runs.OUTPUT,), daemon=True).start()
    if goal_runs.SHARE.ident is None:
        goal_runs.SHARE.start()
    try:
        yield
    finally:
        toolbox.STOP.set()
        goal_runs.SHARE.over.set()  # no solver may stay paused
        goal_runs.SHARE.join()
        observer.stop()
        observer.join()
        _MAIN_LOOP = None


app = FastAPI(title="OpenVertical Gateway", lifespan=lifespan)
LOCAL_ORIGIN = r"https?://(127\.0\.0\.1|localhost)(:\d+)?"


@app.middleware("http")
async def local_writes_only(request: Request, call_next):
    # A goal runs commands on this machine, so no website (or agent-made page) may submit one.
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and not re.fullmatch(LOCAL_ORIGIN, origin):
        return JSONResponse(status_code=403, content={"message": "Only the local workbench may do this."})
    return await call_next(request)


app.add_middleware(CORSMiddleware, allow_origin_regex=LOCAL_ORIGIN, allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Number"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.mount("/artifacts", StaticFiles(directory=RUNS_DIR), name="artifacts")


@app.get("/api/system")
def api_system():
    return detect_gpu_hardware()


@app.get("/api/runs")
def api_runs():
    return sync_ledger()


@app.get("/api/providers")
def api_providers():
    """Lists every BYOS/BYOK provider with auth mode and server-side credential status."""
    return {
        "default_provider": DEFAULT_PROVIDER_ID,
        "providers": list_providers(),
    }


@app.get("/api/missions/current")
def api_mission_current():
    return {"mission": orchestrator.get_current_mission()}


@app.get("/api/missions")
def api_missions():
    return {"missions": orchestrator.list_missions()}


@app.get("/api/goal-runs")
def api_goal_runs():
    return {"runs": goal_runs.snapshot()}


def _no_run():
    return JSONResponse(status_code=404, content={"message": "No such run."})


def _attempt(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except KeyError:
        return _no_run()
    except ValueError as exc:
        return JSONResponse(status_code=422, content={"message": str(exc)})


@app.post("/api/goal-runs", status_code=202)
def api_goal_start(payload: dict):
    return _attempt(goal_runs.start, payload.get("goal"), payload.get("parent"),
                    payload.get("agent"), payload.get("attachments"), payload.get("model"), payload.get("effort"), payload.get("modes"), payload.get("page"))


@app.post("/api/attachments", status_code=201)
async def api_attach(request: Request, name: str):
    """One file for the next message, as the raw request body."""
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > goal_runs.MAX_FILE:
            return JSONResponse(status_code=413, content={"message": f"{name[:80]} is larger than 100 MB."})
    return await asyncio.to_thread(goal_runs.receive, name, content)


@app.post("/api/goal-runs/{run_id}/approve", status_code=202)
def api_goal_approve(run_id: str, payload: dict):
    return _attempt(goal_runs.approve, run_id, payload.get("change"), payload.get("agent"), payload.get("model"), payload.get("concepts"),
                    payload.get("effort"), payload.get("answers"), payload.get("modes"))


@app.post("/api/goal-runs/{run_id}/teach", status_code=202)
def api_goal_teach(run_id: str, payload: dict):
    return _attempt(goal_runs.teach, run_id, payload.get("ask"), payload.get("agent"), payload.get("model"), payload.get("effort"), payload.get("modes"),
                    payload.get("page"))


@app.post("/api/goal-runs/{run_id}/hush")
def api_goal_hush(run_id: str):
    return _attempt(goal_runs.hush, run_id) or {"ok": True}


@app.get("/api/goal-runs/{run_id}")
def api_goal_detail(run_id: str):
    try:
        return goal_runs.detail(run_id)
    except KeyError:
        return _no_run()


@app.post("/api/goal-runs/{run_id}/stop")
def api_goal_stop(run_id: str):
    return _attempt(goal_runs.stop, run_id) or {"ok": True}


@app.post("/api/goal-runs/{run_id}/resume", status_code=202)
def api_goal_resume(run_id: str, payload: dict | None = None):
    payload = payload or {}
    return _attempt(goal_runs.resume, run_id, payload.get("agent"), payload.get("model"), payload.get("effort"), payload.get("modes"))


@app.get("/api/agents")
def api_agents(fresh: bool = False):
    """The agent CLIs on this machine and whether each is signed in."""
    return {"agents": agents.detect(fresh)}


@app.get("/api/agents/{name}/models")
def api_models(name: str):
    return _attempt(lambda: {"models": agents.models(name)})


@app.get("/api/update")
def api_update():
    """The newer version of the app, if there is one: {version, url}."""
    return {"update": updates.newer()}


@app.get("/api/toolbox")
def api_toolbox():
    """The engineering tools, and how far each one is with being installed."""
    return {"tools": toolbox.rows()}


@app.post("/api/toolbox/update", status_code=202)
def api_toolbox_update():
    """Brings the newer versions of the tools in as soon as nothing uses the old ones."""
    toolbox.update(lambda: not any(r["status"] in ("running", "queued") for r in [*goal_runs.snapshot(), *motions.snapshot()]))
    return {"ok": True}


@app.get("/api/bench")
def api_bench():
    """What this computer can design and simulate with, the validation scorecard, and about the app itself."""
    return {
        "bench": agents.bench(),
        "machine": hardware.detect(),
        "validation": validation_suite.load_scorecard(),
        "app": {"version": os.environ.get("OPENVERTICAL_VERSION", ""), "folder": str(goal_runs.OUTPUT)},
    }


@app.get("/api/usage")
def api_usage(days: int = 30):
    """Tokens and cost of the last 1, 7, 30 or 90 days, counted from the agents' own logs."""
    return usage.summary(days if days in (1, 7, 30, 90) else 30)


@app.get("/api/usage/limits")
def api_usage_limits():
    """How much of each signed-in plan is left, and when it starts again."""
    return usage.limits()


@app.post("/api/agents/{name}/login")
def api_agent_login(name: str):
    return _attempt(agents.login, name)


@app.get("/api/goal-runs/{run_id}/diff/{name:path}")
def api_goal_diff(run_id: str, name: str):
    try:
        return PlainTextResponse(goal_runs.diff(run_id, name))
    except KeyError:
        return _no_run()


@app.get("/api/goal-runs/{run_id}/files/{name:path}")
def api_goal_file(run_id: str, name: str):
    try:
        folder = goal_runs.folder_of(run_id).resolve()
    except KeyError:
        return _no_run()
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        return _no_run()
    # Agent-made HTML gets an opaque origin, so it cannot call this API.
    headers = {"Content-Security-Policy": "sandbox allow-scripts allow-downloads", "Cache-Control": "no-cache"}
    text = path.suffix.lower() in {".md", ".txt", ".log", ".py", ".json", ".csv", ".net", ".yaml", ".toml"}
    return FileResponse(path, headers=headers, media_type="text/plain; charset=utf-8" if text else None)


@app.get("/api/printers")
def api_printers():
    """The 3D printers sprue knows, and what was chosen last."""
    return _attempt(prints.printers)


@app.post("/api/printers/link")
def api_printer_link(payload: dict):
    """Connects a printer. Its key stays on this computer and is never given out again."""
    return _attempt(prints.link, payload)


@app.post("/api/printers/unlink")
def api_printer_unlink(payload: dict):
    return _attempt(prints.unlink, payload)


@app.get("/api/printers/state")
def api_printer_state(printer: str):
    return _attempt(prints.watch, printer)


@app.post("/api/printers/stop")
def api_printer_stop(payload: dict):
    return _attempt(prints.halt, payload)


@app.post("/api/goal-runs/{run_id}/print")
def api_print_setup(run_id: str, payload: dict):
    """A part of the run on the bed of a printer."""
    return _attempt(prints.setup, run_id, payload)


@app.post("/api/goal-runs/{run_id}/print/{key}", status_code=202)
def api_print_slice(run_id: str, key: str, payload: dict):
    return _attempt(prints.slice, run_id, key, payload)


@app.post("/api/goal-runs/{run_id}/print/{key}/loads")
def api_print_loads(run_id: str, key: str, payload: dict):
    """Where the part is held and pushed, for infill that follows the load."""
    return _attempt(prints.loads, run_id, key, payload)


@app.post("/api/goal-runs/{run_id}/print/{key}/infill", status_code=202)
def api_print_infill(run_id: str, key: str):
    return _attempt(prints.optimize, run_id, key)


@app.get("/api/goal-runs/{run_id}/print/{key}/infill")
def api_print_infill_state(run_id: str, key: str):
    return _attempt(prints.state, run_id, key, "infill")


@app.get("/api/goal-runs/{run_id}/print/{key}")
def api_print_state(run_id: str, key: str):
    return _attempt(prints.state, run_id, key)


@app.post("/api/goal-runs/{run_id}/print/{key}/send")
def api_print_send(run_id: str, key: str):
    """Starts the print on the connected printer."""
    return _attempt(prints.send, run_id, key)


@app.get("/api/goal-runs/{run_id}/print/{key}/{name}")
def api_print_file(run_id: str, key: str, name: str):
    try:
        path, title = prints.file(run_id, key, name)
    except KeyError:
        return _no_run()
    return FileResponse(path, filename=title, headers={"Cache-Control": "no-cache"})


@app.get("/api/cameras")
def api_cameras():
    """The cameras of a real robot and how they are doing. Asking switches none of them on."""
    return cameras.state()


@app.post("/api/cameras/watch")
def api_cameras_watch():
    return cameras.watch()


@app.post("/api/cameras/record", status_code=202)
def api_cameras_record(payload: dict):
    return _attempt(cameras.record if payload.get("on") else cameras.finish)


@app.post("/api/cameras/{place}")
def api_camera_choose(place: str, payload: dict):
    return _attempt(cameras.choose, place, payload)


@app.get("/api/cameras/{place}/picture")
def api_camera_picture(place: str, after: int = 0):
    """Waits for the picture after `after`, so whoever asks again and again sees it live."""
    found = _attempt(cameras.picture, place, after)
    if isinstance(found, Response):
        return found
    return Response(found[1], media_type="image/jpeg", headers={"X-Number": str(found[0]), "Cache-Control": "no-store"}) if found else Response(status_code=204)


@app.get("/api/motions")
def api_motions():
    """Films of people that became robot motions, newest first."""
    return motions.ready() | {"motions": motions.snapshot(), "robots": motions.robots()}


@app.post("/api/motions", status_code=202)
async def api_motion_start(request: Request, name: str, robot: str = "unitree_g1"):
    """A film, as the raw request body. It is worked on as soon as it is here."""
    try:
        motions._robot(robot)
        key, title, path = motions.place(name)
    except ValueError as exc:
        return JSONResponse(status_code=422, content={"message": str(exc)})
    size, whole = 0, False
    try:
        with path.open("wb") as film:
            async for part in request.stream():
                size += len(part)
                if size > motions.MAX_FILE:
                    return JSONResponse(status_code=413, content={"message": "The film is larger than 2 GB. Cut it shorter."})
                await asyncio.to_thread(film.write, part)
        whole = True
    finally:
        if not whole:
            shutil.rmtree(path.parent, ignore_errors=True)
    return motions.start(key, title, path, robot)


@app.post("/api/motion-robots", status_code=201)
async def api_motion_robot(request: Request, name: str):
    """A robot of the user's own, as the raw request body."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > 300 * 10**6:
            return JSONResponse(status_code=413, content={"message": "The robot is larger than 300 MB."})
    return await asyncio.to_thread(_attempt, motions.add_robot, name, bytes(data))


@app.post("/api/motions/{key}/again", status_code=202)
def api_motion_again(key: str, payload: dict | None = None):
    return _attempt(motions.again, key, (payload or {}).get("robot"))


@app.post("/api/motions/{key}/stop")
def api_motion_stop(key: str):
    return _attempt(motions.stop, key) or {"ok": True}


@app.post("/api/motions/{key}/delete")
def api_motion_delete(key: str):
    return _attempt(motions.delete, key) or {"ok": True}


@app.get("/api/motions/{key}/files/{name:path}")
def api_motion_file(key: str, name: str):
    try:
        folder = motions.folder_of(key).resolve()
    except KeyError:
        return _no_run()
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        return _no_run()
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@app.post("/api/mission")
async def api_mission(payload: dict):
    if payload.get("workflow") != "cooling-duct-reference":
        return JSONResponse(status_code=422, content={
            "message": "The cooling-duct reference workflow must be selected explicitly. For other goals, use Goal Runs.",
        })
    goal = str(payload.get("goal", "")).strip()
    fidelity = payload.get("fidelity", "tier1_fast")
    requested_provider = payload.get("auth_provider") or payload.get("provider") or DEFAULT_PROVIDER_ID
    if not goal:
        return JSONResponse(
            status_code=422,
            content={"status": "ERROR", "message": "goal is required"},
        )
    try:
        provider_routing = resolve_provider(str(requested_provider))
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={"status": "ERROR", "message": str(exc)},
        )

    if orchestrator.is_mission_running():
        return JSONResponse(
            status_code=409,
            content={
                "status": "BUSY",
                "message": "A mission is already running",
                "mission": orchestrator.get_current_mission(),
            },
        )
    state = orchestrator.start_mission(
        goal=goal,
        fidelity=fidelity,
        auth_provider=provider_routing["id"],
        provider_routing=provider_routing,
        emit=broadcast_from_thread,
        get_ledger=sync_ledger,
    )
    if state is None:
        return JSONResponse(
            status_code=409,
            content={"status": "BUSY", "message": "A mission is already running"},
        )
    return {
        "status": "RUNNING",
        "mission_id": state["mission_id"],
        "goal": goal,
        "fidelity": fidelity,
        "provider": provider_routing["id"],
        "provider_label": provider_routing["label"],
        "provider_mode": provider_routing["mode"],
        "provider_configured": provider_routing["configured"],
        "provider_warning": provider_routing["warning"],
        "execution": state["execution"],
    }


@app.get("/api/export/{run_id}")
def api_export_bundle(run_id: str):
    run_dir = RUNS_DIR / run_id
    zip_path = RUNS_DIR / f"{run_id}_manufacturing_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in [
            "part.step",
            "model_colored.glb",
            "runout_report.json",
            "board.kicad_pcb",
            "board.kicad_pro",
            "fp-lib-table",
            "kelvin_drc.json",
            "board.svg",
            "metrics.json",
            "assembly_manifest.json",
        ]:
            fpath = run_dir / fname
            if fpath.exists():
                zf.write(fpath, arcname=fname)
        for footprint in sorted((run_dir / "openvertical.pretty").glob("*.kicad_mod")):
            zf.write(footprint, arcname=f"openvertical.pretty/{footprint.name}")
    return FileResponse(zip_path, filename=zip_path.name)


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    await ws.send_json({"type": "ledger_update", "runs": sync_ledger()})
    current = orchestrator.get_current_mission()
    if current is not None:
        await ws.send_json({"type": "mission_status", "mission": current})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)


# Optional single-server mode for a production build. Register last so the
# existing API, artifact mounts and WebSocket keep their own routes.
UI_DIST = Path(__file__).resolve().parents[1] / "ui" / "dist"
if (UI_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=UI_DIST, html=True), name="workbench")
