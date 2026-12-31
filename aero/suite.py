"""Registry, environment resolver, health doctor, and runner for OpenVertical's aerodynamic suite.

This module wraps the canonical solver files in `backend/agent_kit/`, native Rust GPU binaries in
`solvers/`, isolated `uv` environments in `envs/`, and OpenVertical's managed toolbox without
moving or modifying any existing OpenVertical path or pinned validation hash.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_DIR = REPO_ROOT / "backend" / "agent_kit"
SKILLS_DIR = KIT_DIR / "skills"


@dataclass(frozen=True)
class SolverSpec:
    id: str
    module: str
    backend: str
    regime: str
    project: str | None = None          # relative path for `uv run --project <project>`
    python: str | None = None           # used with `--no-project --python <ver>` when project is None
    with_packages: tuple[str, ...] = () # extra `--with` deps if needed
    binary: str | None = None           # expected native/toolbox executable name
    check_expr: str | None = None       # short Python check expression (or None to run module __main__)
    status: str = ""
    limits: str = ""
    skills: tuple[str, ...] = ()

    @property
    def source_path(self) -> Path:
        return KIT_DIR / f"{self.module}.py"


SOLVERS: dict[str, SolverSpec] = {
    "ovrans": SolverSpec(
        id="ovrans",
        module="ovrans",
        backend="PyOpenCL GPU (no CPU fallback)",
        regime="3D compressible Euler / laminar / SA / SST-2003V RANS on unstructured Gmsh/SU2 tet+prism meshes (configurable gamma/Pr/Sutherland; up to 4.45M cells in 4.07 GB VRAM)",
        project="envs/ovrans",
        check_expr="import ovrans; ovrans.check()",
        status="Matrix-free 3D Euler-Jacobian lusgs_prism_lines, bounded corr(), geometric skew/volume guards; isolated Square reaches res=6.09e-5/w=1.68e-5/y+=0.164; 4.45M-cell installed Square_DW reaches y+=0.912 (wall_yplus_ok=True) & CA=0.1118",
        limits="Needs an OpenCL GPU (FP64 only for precision='double'). Isolated k lingers near 2-4e-4; installed Square_DW needs more iterations for <1e-4 & leading-edge p/p0>1 review remains open.",
        skills=("aero-study", "aero-fast"),
    ),
    "ovmesh3d": SolverSpec(
        id="ovmesh3d",
        module="ovmesh3d",
        backend="CPU NumPy/SciPy/meshio (paired with ovrans)",
        regime="3D unstructured Gmsh/SU2 mesh reader, conformal slip-patch adaptive boundary-layer prism inflation, and closed-volume FV topology builder",
        project="envs/ovrans",
        check_expr="import ovmesh3d; print('ovmesh3d OK:', sorted(ovmesh3d.FACES))",
        status="Verified on 182k..1.52M isolated prism+tet grids and 4.45M-cell prism-inflated installed Square_DW SU2 half-models (0 folded cells)",
        limits="Requires watertight closed cells (rejects non-closing hanging-node snappyHexMesh meshes)",
        skills=("aero-study", "aero-fast"),
    ),
    "ovflow": SolverSpec(
        id="ovflow",
        module="ovflow_gpu",
        backend="Native Rust/wgpu Vulkan/Metal/DX12 GPU (no CPU fallback)",
        regime="2D compressible Euler, laminar NS, and SA-neg RANS on structured airfoil C-grids, supersonic ramps, and nozzles (2-15 MB VRAM)",
        project="backend",
        binary="ovflow.exe" if os.name == "nt" else "ovflow",
        check_expr="from aero import ovflow; ovflow.check()",
        status="Perturbation fluxes + no_fold 48-bit double-single TwoSum + stretched-grid kappa=1/3 MUSCL; pilot crosses <1e-4 on all 5 eqs; Ladson a=2.06 3-grid diagnostic drag GCI=0.99% (Richardson CD=0.008282 vs 0.008280)",
        limits="61k-cell fine SA needs ~135k steps for <1e-4 (currently 2.43e-4 at 115k) and 4/5 remaining Ladson angles remain to be swept on GPU.",
        skills=("aero-study", "aero-fast"),
    ),
    "su2": SolverSpec(
        id="su2",
        module="ovflow",
        backend="SU2 8.6.0 CPU (OpenMP/MPI)",
        regime="2D/3D compressible & incompressible RANS, transonic airfoils, shocks, nozzles, pitching/gusts, adjoint sensitivities",
        project="backend",
        with_packages=("gmsh",),
        binary="SU2_CFD.exe" if os.name == "nt" else "SU2_CFD",
        check_expr="import shutil, ovflow; p = shutil.which('SU2_CFD'); print('SU2_CFD:', p); assert p",
        status="10/10 ledger pass; 15/15 Ladson low-Mach converged, 0/15 p/p0 flags, 5/5 lift GCI <= 1.5%",
        limits="4/5 Ladson drag GCI > 1.5% (1.87-6.79%); 3/7 NASA TMR alpha=0 SA-neg residual drop misses; slower than GPU solvers",
        skills=("aero-study", "aero-fast", "aero-moving"),
    ),
    "ovaero": SolverSpec(
        id="ovaero",
        module="ovaero",
        backend="CPU NumPy (seconds)",
        regime="Standard atmosphere/tunnel state, 3D finite-wing VLM, stability derivatives, strip-theory flutter, choking open-area, 3-grid ASME V&V 20 GCI",
        project="backend",
        check_expr=None,
        status="12/12 verification ledger checks pass",
        limits="Inviscid thin-wing VLM (M < 0.7, no stall/shocks/friction); use as first check and GCI calculator alongside RANS",
        skills=("aero-study", "aero-moving"),
    ),
    "ovair": SolverSpec(
        id="ovair",
        module="ovair",
        backend="Native Rust/wgpu Vulkan/Metal/DX12 GPU (55 B/cell FP16S)",
        regime="3D unsteady incompressible D3Q27 cumulant LBM for bluff bodies, separated wakes, vortex shedding, gusts, wind loads",
        project="backend",
        with_packages=("gmsh",),
        binary="ovair.exe" if os.name == "nt" else "ovair",
        check_expr="import subprocess, ovair; subprocess.run([ovair._program(), 'bench', '--n', '32', '--steps', '50'], check=True)",
        status="22/22 pass on Vulkan GPU (LBM-03/06/10 fixed with settled=True)",
        limits="Incompressible (M < 0.3), not for thin attached high-Re airfoils",
        skills=("aero-study", "aero-eddies", "aero-ground"),
    ),
    "ovxlb": SolverSpec(
        id="ovxlb",
        module="ovxlb",
        backend="NVIDIA CUDA/Warp GPU (Autodesk XLB D3Q27 KBC, optional Modal cloud)",
        regime="High-resolution 3D unsteady bluff-body wakes, vortex shedding, turbulent cascades, Bouzidi curved walls",
        project="envs/xlb",
        check_expr="import ovxlb; a=ovxlb.available(); print(a); assert a['cuda'] and a['xlb_installed']",
        status="5/5 ledger pass (TGV Re=1600, cube, flat disc)",
        limits="NVIDIA CUDA only (falls back to ovair on other GPUs); incompressible M < 0.3",
        skills=("aero-study", "aero-eddies", "aero-ground"),
    ),
    "ovpyfr": SolverSpec(
        id="ovpyfr",
        module="ovpyfr",
        backend="PyFR high-order Flux Reconstruction (OpenCL / CUDA / Metal / HIP)",
        regime="High-order compressible supersonic/transonic shocks, wave drag, and scale-resolving LES/DNS on Gmsh meshes",
        project=None,
        python="3.14",
        with_packages=("pyfr", "h5py", "numpy", "gmsh"),
        check_expr="import ovpyfr; print('ovpyfr backend:', ovpyfr.detect_backend())",
        status="7/7 ledger pass (Mach 3 wedge, Mach 2 diamond airfoil)",
        limits="High-order shock-capturing & wall-resolved high-Re RANS require carefully graded curved meshes",
        skills=("aero-study", "aero-fast", "aero-eddies"),
    ),
    "ovfoam": SolverSpec(
        id="ovfoam",
        module="ovfoam",
        backend="FoamWin or brae CUDA solver with OpenFOAM mesh tools",
        regime="3D body-fitted incompressible/compressible RANS, vehicles/buildings, pipes/ducts, fans/MRF, CHT, multiphase",
        project="backend",
        with_packages=("gmsh",),
        binary="simpleFoam.exe" if os.name == "nt" else "simpleFoam",
        check_expr="import ovfoam; print('OpenFOAM home:', ovfoam._home()); assert ovfoam._foamwin() or ovfoam._brae()",
        status="4/4 pass on FoamWin CUDA/AmgX GPU (Ahmed 25 +1.2%, Ahmed 35 +8.6% settled=True, drag drop >0, BFS 6.252 vs 6.260 -0.1%)",
        limits="Ahmed 25-deg steady RANS slant-bubble Cl drift keeps settled=False; requires NVIDIA CUDA GPU when OV_REQUIRE_GPU=1",
        skills=("aero-study", "aero-ground", "aero-rotor", "aero-particles"),
    ),
    "ovpipeline": SolverSpec(
        id="ovpipeline",
        module="ovpipeline",
        backend="CPU NumPy/Matplotlib/Trimesh helper",
        regime="16-stage aero setup & verification helpers: regime detection, y+ sizing, mesh quality audits, ASME GCI, Cp/Cf & smooth field plotting",
        project="backend",
        check_expr="import ovpipeline; print('ovpipeline OK')",
        status="Active shared verification helper across OpenVertical",
        limits="Helper library; pair with a flow solver above",
        skills=("aero-study",),
    ),
}


ALIASES = {"ovflow_gpu": "ovflow"}


def _toolbox_env(base: dict[str, str]) -> dict[str, str]:
    """Merge OpenVertical's managed toolbox PATH and tool home variables without side effects."""
    root_str = str(REPO_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    try:
        from backend import toolbox

        return toolbox.environment(dict(base))
    except Exception:
        # Minimal fallback if invoked outside backend deps: prepend built Rust release binaries.
        env = dict(base)
        ours = [
            str(REPO_ROOT / "solvers" / name / "target" / "release")
            for name in ("ovflow", "ovair")
            if (REPO_ROOT / "solvers" / name / "target" / "release").is_dir()
        ]
        if ours:
            env["PATH"] = os.pathsep.join([*ours, env.get("PATH", "")])
        return env


def solver_env(name: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess environment with OpenVertical toolbox binaries and agent_kit on PYTHONPATH."""
    name = ALIASES.get(name, name)
    if name not in SOLVERS:
        raise KeyError(f"Unknown solver {name!r}. Choose from: {', '.join(SOLVERS)}")
    env = _toolbox_env(dict(os.environ))
    # Clear VIRTUAL_ENV so `uv run --project <other>` does not warn or mix environments.
    env.pop("VIRTUAL_ENV", None)
    if name in {"ovair", "ovflow"}:
        local = REPO_ROOT / "solvers" / name / "target" / "release"
        if (local / SOLVERS[name].binary).is_file():
            env["PATH"] = os.pathsep.join([str(local), env.get("PATH", "")])
    py_paths = [str(REPO_ROOT), str(KIT_DIR)]
    if name == "ovflow":
        # Only the direct native runner shadows the legacy bare SU2 import.
        py_paths.insert(0, str(REPO_ROOT / "aero/native"))
    if existing := env.get("PYTHONPATH"):
        py_paths.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(py_paths)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    if name == "ovfoam":
        env["OV_REQUIRE_GPU"] = "1"
    return env


def uv_command(name: str, python_args: Sequence[str]) -> list[str]:
    """Return the exact `uv run ... python <args>` command for a solver."""
    name = ALIASES.get(name, name)
    if name not in SOLVERS:
        raise KeyError(f"Unknown solver {name!r}. Choose from: {', '.join(SOLVERS)}")
    spec = SOLVERS[name]
    cmd = ["uv", "run"]
    if spec.project:
        cmd += ["--project", str(REPO_ROOT / spec.project)]
    else:
        cmd += ["--no-project"]
        if spec.python:
            cmd += ["--python", spec.python]
    for pkg in spec.with_packages:
        cmd += ["--with", pkg]
    cmd += ["python", *python_args]
    return cmd


def _find_binary(binary: str | None, env: dict[str, str]) -> str | None:
    if not binary:
        return None
    found = shutil.which(binary, path=env.get("PATH", ""))
    if found:
        return found
    # OpenFOAM binaries live under WM_PROJECT_DIR/platforms/*/bin
    if binary.startswith("simpleFoam"):
        for root_var in ("WM_PROJECT_DIR", "OPENVERTICAL_TOOL"):
            root = env.get(root_var)
            if root and Path(root).is_dir():
                matches = list(Path(root).glob(f"platforms/*/bin/{binary}"))
                if matches:
                    return str(matches[0])
    return None


def doctor() -> dict[str, object]:
    """Inspect local readiness of every aerodynamic solver without launching heavy simulations."""
    uv_bin = shutil.which("uv")
    rows = {}
    for name, spec in SOLVERS.items():
        env = solver_env(name)
        src_ok = spec.source_path.is_file()
        proj_path = (REPO_ROOT / spec.project) if spec.project else None
        env_ok = True if proj_path is None else (proj_path / "pyproject.toml").is_file()
        bin_path = _find_binary(spec.binary, env)
        override = {"ovflow": "OVFLOW_GPU_BIN", "ovair": "OPENVERTICAL_OVAIR"}.get(name)
        if override and env.get(override):
            bin_path = env[override] if Path(env[override]).is_file() else None
        bin_ok = True if spec.binary is None else (bin_path is not None)
        ready = bool(uv_bin and src_ok and env_ok and bin_ok)
        probe = None
        if ready and name in {"ovflow", "ovair", "ovrans", "ovfoam", "ovpyfr", "ovxlb"}:
            # A readiness check should never download a solver environment.
            env["UV_OFFLINE"] = "1"
            probe_code = {
                "ovrans": "import pyopencl as cl, ovrans; print(ovrans.select_device(cl).name)",
                "ovfoam": "import ovfoam; fw=ovfoam._foamwin(); print(fw[3] if fw else ovfoam._brae() or '')",
            }.get(name, spec.check_expr)
            command = ([bin_path, "info"] if name in {"ovflow", "ovair"}
                       else uv_command(name, ["-c", probe_code]))
            try:
                result = subprocess.run(command, env=env, capture_output=True, text=True,
                                        timeout=20, errors="replace")
                probe = (result.stdout if result.returncode == 0 else result.stderr).strip()[-480:]
                ready = result.returncode == 0 and bool(probe)
            except (OSError, subprocess.TimeoutExpired) as exc:
                ready, probe = False, str(exc)
        rows[name] = {
            "ready": ready,
            "device_probe": probe,
            "source": str(spec.source_path),
            "project": spec.project or f"--no-project --python {spec.python}",
            "with_packages": list(spec.with_packages),
            "binary": bin_path if spec.binary else None,
            "binary_ok": bin_ok,
            "backend": spec.backend,
            "status": spec.status,
            "limits": spec.limits,
            "skills": [str(SKILLS_DIR / s / "SKILL.md") for s in spec.skills],
        }
    return {
        "repo_root": str(REPO_ROOT),
        "uv": uv_bin,
        "ready_count": sum(1 for r in rows.values() if r["ready"]),
        "total_count": len(rows),
        "aliases": ALIASES,
        "solvers": rows,
    }


def run_script(name: str, script: str | Path, args: Sequence[str] = (), *, cwd: str | Path | None = None) -> int:
    """Run any Python script inside `name`'s exact uv environment and OpenVertical toolbox PATH."""
    script_path = Path(script).resolve()
    if not script_path.is_file():
        raise FileNotFoundError(f"Script not found: {script_path}")
    cmd = uv_command(name, [str(script_path), *args])
    env = solver_env(name)
    proc = subprocess.run(cmd, cwd=str(cwd or REPO_ROOT), env=env)
    return int(proc.returncode)


def check_solver(name: str, *, full: bool = False) -> int:
    """Run a solver's built-in smoke check (or full self-test script when full=True)."""
    name = ALIASES.get(name, name)
    if name not in SOLVERS:
        raise KeyError(f"Unknown solver {name!r}. Choose from: {', '.join(SOLVERS)}")
    spec = SOLVERS[name]
    if full or spec.check_expr is None:
        args = [str(spec.source_path)]
    else:
        args = ["-c", spec.check_expr]
    cmd = uv_command(name, args)
    env = solver_env(name)
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env)
    return int(proc.returncode)


def _format_table(report: dict[str, object]) -> str:
    lines = [
        f"OpenVertical Aerodynamic Suite ({report['ready_count']}/{report['total_count']} ready)",
        f"Repo: {report['repo_root']}",
        f"uv:   {report['uv'] or 'MISSING'}",
        "",
        f"{'Solver':12s} {'Ready':6s} {'Env':18s} {'Backend'}",
        "-" * 88,
    ]
    for name, row in report["solvers"].items():
        tag = "OK" if row["ready"] else "MISS"
        env_label = row["project"]
        lines.append(f"{name:12s} {tag:6s} {env_label:18s} {row['backend']}")
        if row["binary"]:
            lines.append(f"{'':12s}        bin: {row['binary']}")
        if row["device_probe"]:
            lines.append(f"{'':12s}        device: {row['device_probe']}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m aero",
        description="Direct CLI entry point for OpenVertical's aerodynamic solver suite.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check installed solvers, binaries, and uv environments")
    p_doc.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    p_list = sub.add_parser("list", help="List aerodynamic solvers with regimes, status, and known limits")
    p_list.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    p_chk = sub.add_parser("check", help="Run a solver's built-in verification check in its exact uv env")
    p_chk.add_argument("solver", type=lambda s: ALIASES.get(s, s), choices=sorted(SOLVERS))
    p_chk.add_argument("--full", action="store_true", help="Run the solver module's full __main__ benchmark suite")

    p_run = sub.add_parser("run", help="Run a Python script in a solver's exact uv env + toolbox PATH")
    p_run.add_argument("solver", type=lambda s: ALIASES.get(s, s), choices=sorted(SOLVERS))
    p_run.add_argument("script", help="Path to Python script to execute")
    p_run.add_argument("script_args", nargs=argparse.REMAINDER, help="Arguments forwarded to the script")

    args = parser.parse_args(argv)

    if args.command == "doctor":
        rep = doctor()
        print(json.dumps(rep, indent=2) if args.json else _format_table(rep))
        return 0

    if args.command == "list":
        if args.json:
            print(json.dumps({k: asdict(v) for k, v in SOLVERS.items()}, indent=2))
        else:
            for name, spec in SOLVERS.items():
                print(f"{name} ({spec.backend})")
                print(f"  Regime: {spec.regime}")
                print(f"  Status: {spec.status}")
                print(f"  Limits: {spec.limits}")
                print(f"  Invoke: uv run --project backend python -m aero run {name} your_script.py")
        return 0

    if args.command == "check":
        return check_solver(args.solver, full=args.full)

    if args.command == "run":
        forwarded = list(args.script_args)
        if forwarded and forwarded[0] == "--":
            forwarded = forwarded[1:]
        return run_script(args.solver, args.script, forwarded)

    return 2
