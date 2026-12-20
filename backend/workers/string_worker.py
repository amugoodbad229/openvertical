"""STRING World worker for OpenVertical.

Runs the upstream STRING String_Agent solver-evolution harness
(vendor/String/String_Agent, package h4d) on Windows without modifying the
vendored checkout. Two exercises are executed and verified:

  * film_chains : four vibrating string chains + damped modes (writes report.html + response.wav)
  * a4_harp     : A4 harp-string solver evolution to < 1 um RMS (writes report.html + solver.py)

Windows compatibility shims are installed in-process before importing h4d:
  * fcntl.flock advisory lock no-op
  * os.open(directory) for atomic_json's directory fsync -> temp fd
  * h4d.runner._stop -> process.terminate()/wait()

Reads JSON payload from stdin: {"out_root": "...", "exercises": ["film_chains", "a4_harp"]}
Writes summary JSON to payload["summary_path"] and prints it to stdout.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
STRING_AGENT = ROOT / "vendor" / "String" / "String_Agent"


def _install_windows_shims() -> None:
    if str(STRING_AGENT) not in sys.path:
        sys.path.insert(0, str(STRING_AGENT))

    if "fcntl" not in sys.modules:
        fcntl = types.ModuleType("fcntl")
        fcntl.LOCK_EX = 2
        fcntl.LOCK_SH = 1
        fcntl.LOCK_UN = 8
        fcntl.LOCK_NB = 4
        fcntl.flock = lambda fd, op: None
        sys.modules["fcntl"] = fcntl

    real_open = os.open
    real_close = os.close
    dummy: Dict[int, str] = {}

    def win_open(path, flags, mode=0o777, *args, **kwargs):
        try:
            return real_open(path, flags, mode, *args, **kwargs)
        except PermissionError:
            if os.path.isdir(path):
                fd, tmp = tempfile.mkstemp(prefix="h4d_dirsync_")
                dummy[fd] = tmp
                return fd
            raise

    def win_close(fd):
        real_close(fd)
        tmp = dummy.pop(fd, None)
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    if os.name == "nt":
        os.open = win_open
        os.close = win_close

    if not hasattr(signal, "SIGKILL"):
        signal.SIGKILL = signal.SIGTERM
    if not hasattr(os, "killpg"):
        os.killpg = lambda pgid, sig: None

    import h4d.runner as h4d_runner

    def win_stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except Exception:
                process.kill()
                process.wait()

    if os.name == "nt":
        h4d_runner._stop = win_stop


def _parse_json(text: str) -> Dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _run_h4d(h4d_main, argv: List[str]) -> tuple[int, str, str]:
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        try:
            code = int(h4d_main(argv) or 0)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out_buf.getvalue(), err_buf.getvalue()


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except Exception:
        return str(path)


def run_exercise(h4d_main, out_root: Path, name: str, extra: List[str]) -> Dict[str, Any]:
    target = (out_root / name).resolve()
    if target.parent != out_root.resolve():
        raise ValueError("STRING exercise directory must stay inside runs/string_world")
    if target.exists():
        raise FileExistsError(f"Choose a fresh STRING exercise directory: {target}")
    started = time.perf_counter()
    code, out, err = _run_h4d(h4d_main, ["evolve-solver", str(target), *extra])
    summary_path = target / "summary.json"
    if not summary_path.is_file():
        return {
            "name": name,
            "status": "error",
            "exit_code": code,
            "error": (err or out)[-800:],
            "duration_s": round(time.perf_counter() - started, 2),
        }
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    verify_code, verify_out, verify_err = _run_h4d(h4d_main, ["evolve-solver", str(target), "--verify"])
    verified = False
    verify_error = None
    try:
        verify_payload = _parse_json(verify_out)
        verified = code == 0 and verify_code == 0 and verify_payload.get("verified") is True and verify_payload.get("status") == summary.get("status")
        if not verified:
            verify_error = "verify payload did not confirm status"
    except Exception as exc:
        verify_error = str(exc) + " | " + verify_err[-400:]

    best = summary.get("best", {})
    report = target / "report.html"
    audio = target / "response.wav"
    solver = target / "solver.py"
    checks = best.get("check", []) if isinstance(best.get("check"), list) else []
    residuals = []
    for row in checks:
        for key in ("body_residual", "boundary", "defect", "ends", "lossError", "operator_residual"):
            value = row.get(key)
            if isinstance(value, (int, float)):
                residuals.append(abs(float(value)))
    return {
        "name": name,
        "status": "passed" if summary.get("status") == "passed" and verified else "failed",
        "h4d_status": summary.get("status"),
        "verified": verified,
        "verify_exit_code": verify_code,
        "verify_error": verify_error,
        "trials": summary.get("trials"),
        "target_um": summary.get("target_um"),
        "exercise": summary.get("exercise"),
        "best": {
            "method": best.get("method"),
            "substeps": best.get("substeps"),
            "rms_um": best.get("rms_um"),
            "control_rms_um": best.get("control_rms_um"),
            "amplitude_ratio": best.get("amplitude_ratio"),
            "max_um": best.get("max_um"),
            "folder": best.get("folder"),
            "source_sha256": best.get("source_sha256"),
            "feedback": best.get("feedback"),
            "chain_checks": checks,
            "max_chain_residual": max(residuals) if residuals else None,
        },
        "report": _rel(report),
        "report_url": "/artifacts/" + report.relative_to(ROOT / "runs").as_posix(),
        "solver": _rel(solver) if solver.is_file() else None,
        "audio": _rel(audio) if audio.is_file() else None,
        "report_bytes": report.stat().st_size if report.is_file() else 0,
        "audio_bytes": audio.stat().st_size if audio.is_file() else 0,
        "duration_s": round(time.perf_counter() - started, 2),
    }


def main() -> None:
    payload = json.loads(sys.stdin.read())
    out_root = Path(payload.get("out_root") or (ROOT / "runs" / "string_world")).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    requested = payload.get("exercises") or ["film_chains", "a4_harp"]
    _install_windows_shims()
    from h4d.entrypoint import main as h4d_main

    exercises: Dict[str, Any] = {}
    for name in requested:
        if name == "film_chains":
            exercises[name] = run_exercise(h4d_main, out_root, "chains", ["--film"])
        elif name == "a4_harp":
            exercises[name] = run_exercise(h4d_main, out_root, "a4", [])
        else:
            exercises[name] = {"name": name, "status": "error", "error": "unknown exercise"}

    passed = all(row.get("status") == "passed" and row.get("verified") for row in exercises.values())
    result = {
        "engine": "STRING World - String_Agent h4d evolve-solver",
        "upstream": "vendor/String/String_Agent (vibrating-string solver evolution + four-chain film checks)",
        "scope_note": "STRING vibrating-string simulation is live. Robot MPM/FEM demos (bread tear, snowball, water pour) require Linux/CUDA 13/Newton and are not wired.",
        "status": "passed" if passed and exercises else "failed",
        "exercises": exercises,
    }
    if payload.get("summary_path"):
        Path(payload["summary_path"]).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
