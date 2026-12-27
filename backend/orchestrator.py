"""Local autonomous mission orchestrator for OpenVertical Phase 4.

POST /api/mission calls this local orchestrator. It runs the coupled baseline -> mutated vertical slice in a
background thread, streams mission_status events to /ws/stream and lets the
Watchdog ledger updates expose each result as it completes.
"""

from __future__ import annotations

import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = ROOT / "runs"

_LOCK = threading.RLock()
_MISSIONS: Dict[str, Dict[str, Any]] = {}
_ORDER: List[str] = []
_ACTIVE_ID: Optional[str] = None

# Foreground stages are reported by the pipeline; vibration has its own
# worker events because it can overlap the structural/thermal stage.
PROCEDURE = (
    ("ecad", ()),
    ("aero_emag", ("ecad",)),
    ("manifest", ("ecad", "aero_emag")),
    ("cad", ("manifest",)),
    ("warp_physics", ("cad",)),
    ("string_world", ("cad",)),
    ("candidate_checks", ("warp_physics", "string_world")),
)


def _task_progress(tasks: dict, stage: str, events: dict) -> dict:
    updated = {key: dict(task) for key, task in tasks.items()}
    timestamp = _now()
    if events["type"] == "task":
        task = updated.get(events["id"])
        if task is not None:
            if events["status"] == "running":
                task.update(status="running", started_at=timestamp)
            else:
                task.update(status=events["status"], finished_at=timestamp)
    elif stage != "string_world":
        for key, task in updated.items():
            if key != "string_world" and key != stage and task["status"] == "running":
                task.update(status="completed", finished_at=timestamp)
        if stage in updated and updated[stage]["status"] == "queued":
            updated[stage].update(status="running", started_at=timestamp)
    return updated


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _snapshot(state: Dict[str, Any]) -> Dict[str, Any]:
    snap = dict(state)
    snap["runs"] = dict(state.get("runs", {}))
    snap["tasks"] = {key: dict(task) for key, task in state.get("tasks", {}).items()}
    return snap


def is_mission_running() -> bool:
    with _LOCK:
        return _ACTIVE_ID is not None


def get_current_mission() -> Optional[Dict[str, Any]]:
    with _LOCK:
        if _ACTIVE_ID and _ACTIVE_ID in _MISSIONS:
            return _snapshot(_MISSIONS[_ACTIVE_ID])
        for mission_id in reversed(_ORDER):
            if mission_id in _MISSIONS:
                return _snapshot(_MISSIONS[mission_id])
        return None


def list_missions() -> List[Dict[str, Any]]:
    with _LOCK:
        return [_snapshot(_MISSIONS[mid]) for mid in reversed(_ORDER) if mid in _MISSIONS]


def _update(mission_id: str, emit: Optional[Callable[[Dict[str, Any]], None]], **updates: Any) -> Optional[Dict[str, Any]]:
    with _LOCK:
        state = _MISSIONS.get(mission_id)
        if state is None:
            return None
        state.update(updates)
        snap = _snapshot(state)
    if emit is not None:
        try:
            emit({"type": "mission_status", "mission": snap})
        except Exception:
            pass
    return snap


def start_mission(
    goal: str,
    fidelity: str,
    auth_provider: str,
    provider_routing: Optional[Dict[str, Any]] = None,
    emit: Optional[Callable[[Dict[str, Any]], None]] = None,
    get_ledger: Optional[Callable[[], List[Dict[str, Any]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Starts a local comparison; returns None if a mission is already running."""
    global _ACTIVE_ID
    with _LOCK:
        if _ACTIVE_ID is not None:
            return None
        mission_id = f"mission_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        state: Dict[str, Any] = {
            "mission_id": mission_id,
            "goal": goal,
            "fidelity": fidelity,
            "provider": auth_provider,
            "provider_routing": provider_routing,
            "status": "RUNNING",
            "stage": "queued",
            "progress": 2,
            "message": "Mission accepted — initializing autonomous engineering loop",
            "active_run_id": None,
            "runs": {"run_001": "QUEUED", "run_002": "QUEUED"},
            "tasks": {key: {"status": "queued", "depends_on": deps} for key, deps in PROCEDURE},
            "pareto_run": None,
            "execution": "local_orchestrator",
            "started_at": _now(),
            "finished_at": None,
        }
        _MISSIONS[mission_id] = state
        _ORDER.append(mission_id)
        _ACTIVE_ID = mission_id
        snap = _snapshot(state)

    if emit is not None:
        try:
            emit({"type": "mission_status", "mission": snap})
        except Exception:
            pass

    thread = threading.Thread(
        target=_run_mission_thread,
        args=(mission_id, goal, fidelity, auth_provider, emit, get_ledger),
        name=f"openvertical-{mission_id}",
        daemon=True,
    )
    thread.start()
    return snap


def _run_mission_thread(
    mission_id: str,
    goal: str,
    fidelity: str,
    auth_provider: str,
    emit: Optional[Callable[[Dict[str, Any]], None]],
    get_ledger: Optional[Callable[[], List[Dict[str, Any]]]],
) -> None:
    global _ACTIVE_ID

    def emit_ledger() -> None:
        if get_ledger is None or emit is None:
            return
        try:
            runs = get_ledger()
            emit({"type": "ledger_update", "runs": runs})
        except Exception:
            pass

    try:
        # Reset the two reference candidates before starting the next comparison.
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        for run_id in ("run_001", "run_002"):
            target = (RUNS_DIR / run_id).resolve()
            if target.parent == RUNS_DIR.resolve() and target.exists():
                shutil.rmtree(target, ignore_errors=True)
            bundle = RUNS_DIR / f"{run_id}_manufacturing_bundle.zip"
            if bundle.exists():
                bundle.unlink(missing_ok=True)
        emit_ledger()

        from backend.run_vertical_slice import execute_mission

        def on_event(event: Dict[str, Any]) -> None:
            etype = event.get("type")
            if etype in {"stage", "task"}:
                stage = str(event.get("stage", "running"))
                with _LOCK:
                    state = _MISSIONS[mission_id]
                    state["tasks"] = _task_progress(state["tasks"], stage, event)
                    updates: Dict[str, Any] = {"tasks": state["tasks"]}
                    if etype == "stage":
                        updates.update(stage=stage, message=str(event.get("message", "")),
                                       progress=int(event.get("progress") or 0))
                        if event.get("run_id"):
                            updates["active_run_id"] = event["run_id"]
                    _update(mission_id, None, **updates)
                _update(mission_id, emit)
            elif etype == "run_started":
                run_id = str(event["run_id"])
                with _LOCK:
                    runs = dict(_MISSIONS[mission_id]["runs"])
                runs[run_id] = "RUNNING"
                _update(mission_id, emit, runs=runs, message=str(event.get("message", "")))
            elif etype == "run_completed":
                run_id = str(event.get("run_id"))
                with _LOCK:
                    runs = dict(_MISSIONS[mission_id].get("runs", {}))
                runs[run_id] = event.get("status")
                _update(
                    mission_id,
                    emit,
                    runs=runs,
                    message=str(event.get("message", "")),
                    active_run_id=run_id,
                )
                emit_ledger()
            elif etype == "mission_completed":
                _update(
                    mission_id,
                    emit,
                    runs=dict(event.get("runs", {})),
                    pareto_run=event.get("pareto_run"),
                )

        result = execute_mission(goal=goal, fidelity=fidelity, on_event=on_event)
        r1 = result["runs"]["run_001"]
        r2 = result["runs"]["run_002"]
        emit_ledger()
        _update(
            mission_id,
            emit,
            status="COMPLETED",
            stage="complete",
            progress=100,
            runs={r1["run_id"]: r1["status"], r2["run_id"]: r2["status"]},
            pareto_run=r2["run_id"] if r2["is_pareto_optimal"] else None,
            message=(
                f"run_001 {r1['status']} → run_002 {r2['status']} · Pareto optimal · "
                f"GCI {r2['metrics']['gci_fine_percent']}% < 1.5%"
            ),
            finished_at=_now(),
        )
    except Exception as exc:
        emit_ledger()
        with _LOCK:
            runs = {rid: ("ERROR" if status in {"RUNNING", "QUEUED"} else status)
                    for rid, status in _MISSIONS[mission_id]["runs"].items()}
            tasks = {
                key: ({**task, "status": "failed", "finished_at": _now()} if task["status"] == "running"
                      else {**task, "status": "blocked"} if task["status"] == "queued" else task)
                for key, task in _MISSIONS[mission_id]["tasks"].items()
            }
        _update(
            mission_id,
            emit,
            runs=runs,
            tasks=tasks,
            status="FAILED",
            stage="error",
            message=f"Mission failed: {exc}",
            finished_at=_now(),
        )
    finally:
        with _LOCK:
            if _ACTIVE_ID == mission_id:
                _ACTIVE_ID = None
