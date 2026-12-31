"""OpenVertical Aerodynamic Suite — clean, non-breaking entry point for direct solver use.

Usage (from repository root D:/Projects/openvertical):
    uv run --project backend python -m aero doctor
    uv run --project backend python -m aero list
    uv run --project backend python -m aero check ovrans
    uv run --project backend python -m aero run ovrans path/to/script.py [args...]

Direct Python import (inside the solver's uv environment):
    import aero
    ovaero = aero.load("ovaero")
    ovrans = aero.load("ovrans")
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

from .suite import (
    KIT_DIR,
    REPO_ROOT,
    SOLVERS,
    SolverSpec,
    check_solver,
    doctor,
    run_script,
    solver_env,
    uv_command,
)

__all__ = [
    "KIT_DIR",
    "REPO_ROOT",
    "SOLVERS",
    "SolverSpec",
    "check_solver",
    "doctor",
    "load",
    "run_script",
    "solver_env",
    "uv_command",
]

_EXPORTABLE = {
    "ovaero",
    "ovair",
    "ovenv",
    "ovflow",
    "su2",
    "ovflow_gpu",
    "ovfoam",
    "ovadapt",
    "ovadjoint",
    "ovdual",
    "ovmesh3d",
    "ovpipeline",
    "ovpyfr",
    "ovrans",
    "ovrans_kernels",
    "ovsample",
    "ovsplit",
    "ovxlb",
}


def load(name: str):
    """Lazily import a canonical solver module from backend/agent_kit without duplicating code."""
    if name not in _EXPORTABLE:
        known = ", ".join(sorted(_EXPORTABLE))
        raise KeyError(f"Unknown aero module {name!r}. Available: {known}")
    kit = str(KIT_DIR)
    if kit not in sys.path:
        sys.path.insert(0, kit)
    if name in {"ovflow", "ovflow_gpu"}:
        return importlib.import_module("aero.native.ovflow")
    if name == "su2":
        return importlib.import_module("backend.agent_kit.ovflow")
    if name == "ovfoam":
        return importlib.import_module("aero.foam")
    return importlib.import_module(name)


def __getattr__(name: str):
    if name in _EXPORTABLE:
        return load(name)
    raise AttributeError(f"module 'aero' has no attribute {name!r}")
