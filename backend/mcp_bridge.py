import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict

try:  # mcp >= 2.0 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp 1.x compatibility
    from mcp.server.fastmcp import FastMCP as _MCPServer

from backend.gpu_dispatcher import detect_gpu_hardware

mcp = _MCPServer("openvertical-physics")
RUNS_DIR = Path("runs")
RUNS_DIR.mkdir(exist_ok=True)

_ACTIVE_PROCS: Dict[str, subprocess.Popen] = {}


@mcp.tool()
def get_gpu_budget() -> str:
    """Returns detected GPU name, free VRAM, and VRAM-adaptive h-refinement DOF schedule."""
    return json.dumps(detect_gpu_hardware())


@mcp.tool()
def dispatch_t3_physics_run(
    run_id: str, manifest_json: str, fidelity: str = "tier1_fast"
) -> str:
    """Spawns an isolated T3 Code Git worktree asynchronously to prevent MCP timeouts."""
    run_path = RUNS_DIR / run_id
    run_path.mkdir(parents=True, exist_ok=True)
    (run_path / "assembly_manifest.json").write_text(manifest_json)

    if not shutil.which("t3code"):
        return json.dumps(
            {
                "status": "ERROR",
                "run_id": run_id,
                "message": "t3code CLI is not on PATH; manifest was saved but no worktree was dispatched.",
            }
        )

    prompt = (
        f"Read {run_path}/assembly_manifest.json and .t3code/skills/openvertical-loop/SKILL.md. "
        f"Execute the {fidelity} multi-physics pipeline using BaratiLab CAD-building skills, "
        f"agentcad MCP, Runout FP64 GPU verification, Kelvin MCP, and isolated uv environments "
        f"(envs/gpu-sim, envs/aero-emag, envs/string-world). "
        f"Export model_colored.glb, runout_report.json, board.svg, and metrics.json into {run_path}."
    )

    with open(run_path / "t3code.log", "w") as log_file:
        proc = subprocess.Popen(
            ["t3code", "run", "--worktree", run_id, "--prompt", prompt],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
    _ACTIVE_PROCS[run_id] = proc
    return json.dumps(
        {
            "status": "RUNNING",
            "run_id": run_id,
            "pid": proc.pid,
            "message": "Dispatched asynchronously. Poll get_run_status(run_id) for results.",
        }
    )


@mcp.tool()
def get_run_status(run_id: str) -> str:
    """Polls the status of a dispatched T3 Code worktree and returns metrics.json when ready."""
    run_path = RUNS_DIR / run_id
    metrics_path = run_path / "metrics.json"
    if metrics_path.exists():
        return metrics_path.read_text()

    proc = _ACTIVE_PROCS.get(run_id)
    if proc is not None:
        code = proc.poll()
        if code is None:
            return json.dumps({"status": "RUNNING", "run_id": run_id})
        log_path = run_path / "t3code.log"
        tail = log_path.read_text()[-1500:] if log_path.exists() else ""
        return json.dumps(
            {"status": "ERROR", "run_id": run_id, "exit_code": code, "log_tail": tail}
        )

    return json.dumps({"status": "NOT_FOUND", "run_id": run_id})


if __name__ == "__main__":
    mcp.run()
