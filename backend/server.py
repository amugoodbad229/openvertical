import asyncio
import json
import threading
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from backend.gpu_dispatcher import detect_gpu_hardware
from backend import orchestrator
from backend.providers import DEFAULT_PROVIDER_ID, list_providers, resolve_provider

RUNS_DIR = Path(__file__).resolve().parents[1] / "runs"
RUNS_DIR.mkdir(exist_ok=True)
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _MAIN_LOOP
    loop = asyncio.get_running_loop()
    _MAIN_LOOP = loop
    observer = Observer()
    observer.schedule(RunFolderHandler(loop), str(RUNS_DIR), recursive=True)
    observer.start()
    try:
        yield
    finally:
        observer.stop()
        observer.join()
        _MAIN_LOOP = None


app = FastAPI(title="OpenVertical Gateway", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)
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


@app.post("/api/mission")
async def api_mission(payload: dict):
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
UI_DIST = RUNS_DIR.parent / "ui" / "dist"
if (UI_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=UI_DIST, html=True), name="workbench")
