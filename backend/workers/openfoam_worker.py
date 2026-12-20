"""OpenFOAM CFD + heat-conduction verification through the local Docker image.

Creates two fresh cases under the requested output directory:
  * channel : laminar incompressible channel flow with simpleFoam.
  * thermal : transient heat conduction with laplacianFoam.

Reads JSON from stdin: {"out_root": "...", "summary_path": "..."}.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict

IMAGE = "opencfd/openfoam-default:2506"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


def _hdr(cls: str, obj: str) -> str:
    return f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {cls};\n    object {obj};\n}}\n"


def _mesh(case: Path, boundary: str) -> None:
    _write(case / "system/blockMeshDict", _hdr("dictionary", "blockMeshDict") + f"""
scale 1;
vertices
(
    (0 0 0) (0.02 0 0) (0.02 0.004 0) (0 0.004 0)
    (0 0 0.001) (0.02 0 0.001) (0.02 0.004 0.001) (0 0.004 0.001)
);
blocks ( hex (0 1 2 3 4 5 6 7) (20 8 1) simpleGrading (1 1 1) );
edges ();
boundary
(
{boundary}
);
""")


def _channel(case: Path) -> None:
    _mesh(case, """
    inlet { type patch; faces ((0 4 7 3)); }
    outlet { type patch; faces ((1 2 6 5)); }
    walls { type wall; faces ((0 1 5 4) (3 7 6 2)); }
    frontAndBack { type empty; faces ((0 3 2 1) (4 5 6 7)); }
""")
    _write(case / "system/controlDict", _hdr("dictionary", "controlDict") + """
application simpleFoam;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 200;
deltaT 1;
writeControl timeStep;
writeInterval 1;
purgeWrite 1;
writeFormat ascii;
writePrecision 7;
writeCompression off;
timeFormat general;
timePrecision 6;
runTimeModifiable true;
""")
    _write(case / "system/fvSchemes", _hdr("dictionary", "fvSchemes") + """
ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) bounded Gauss linearUpwind grad(U); div((nuEff*dev2(T(grad(U))))) Gauss linear; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
""")
    _write(case / "system/fvSolution", _hdr("dictionary", "fvSolution") + """
solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.1; }
    U { solver smoothSolver; smoother GaussSeidel; tolerance 1e-8; relTol 0.1; }
}
SIMPLE { nNonOrthogonalCorrectors 0; consistent yes; residualControl { p 1e-5; U 1e-5; } }
relaxationFactors { equations { U 0.7; } fields { p 0.3; } }
""")
    _write(case / "constant/transportProperties", _hdr("dictionary", "transportProperties") + """
transportModel Newtonian;
nu [0 2 -1 0 0 0 0] 1e-5;
""")
    _write(case / "constant/turbulenceProperties", _hdr("dictionary", "turbulenceProperties") + "simulationType laminar;\n")
    _write(case / "0/U", _hdr("volVectorField", "U") + """
dimensions [0 1 -1 0 0 0 0];
internalField uniform (0 0 0);
boundaryField
{
    inlet { type fixedValue; value uniform (0.05 0 0); }
    outlet { type zeroGradient; }
    walls { type noSlip; }
    frontAndBack { type empty; }
}
""")
    _write(case / "0/p", _hdr("volScalarField", "p") + """
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField
{
    inlet { type zeroGradient; }
    outlet { type fixedValue; value uniform 0; }
    walls { type zeroGradient; }
    frontAndBack { type empty; }
}
""")


def _thermal(case: Path) -> None:
    _mesh(case, """
    hot { type patch; faces ((1 2 6 5)); }
    cold { type patch; faces ((0 4 7 3)); }
    insulated { type wall; faces ((0 1 5 4) (3 7 6 2)); }
    frontAndBack { type empty; faces ((0 3 2 1) (4 5 6 7)); }
""")
    _write(case / "system/controlDict", _hdr("dictionary", "controlDict") + """
application laplacianFoam;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 0.2;
deltaT 0.002;
writeControl timeStep;
writeInterval 100;
purgeWrite 1;
writeFormat ascii;
writePrecision 7;
writeCompression off;
timeFormat general;
timePrecision 6;
runTimeModifiable true;
""")
    _write(case / "system/fvSchemes", _hdr("dictionary", "fvSchemes") + """
ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
""")
    _write(case / "system/fvSolution", _hdr("dictionary", "fvSolution") + """
solvers { T { solver PCG; preconditioner DIC; tolerance 1e-8; relTol 0.01; } }
""")
    _write(case / "constant/transportProperties", _hdr("dictionary", "transportProperties") + "DT [0 2 -1 0 0 0 0] 0.01;\n")
    _write(case / "0/T", _hdr("volScalarField", "T") + """
dimensions [0 0 0 1 0 0 0];
internalField uniform 300;
boundaryField
{
    hot { type fixedValue; value uniform 400; }
    cold { type fixedValue; value uniform 300; }
    insulated { type zeroGradient; }
    frontAndBack { type empty; }
}
""")


def _internal_block(path: Path, kind: str) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"internalField\s+nonuniform\s+List<\w+>\s+\d+\s*\((.*?)\)\s*;", text, re.S)
    if not match:
        raise RuntimeError(f"Could not parse internalField from {path}")
    return match.group(1)


def _parse_fields(out_root: Path) -> Dict[str, Any]:
    channel = out_root / "channel"
    final_dirs = sorted(
        [p for p in channel.iterdir() if p.is_dir() and p.name.isdigit() and p.name != "0"],
        key=lambda p: int(p.name),
    )
    if not final_dirs:
        raise RuntimeError("simpleFoam produced no time directory")
    u_text = _internal_block(final_dirs[-1] / "U", "vector")
    vectors = [tuple(float(v) for v in m.groups()) for m in re.finditer(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)", u_text)]
    ux = [v[0] for v in vectors]
    uy = [v[1] for v in vectors]
    t_text = _internal_block(out_root / "thermal" / "0.2" / "T", "scalar")
    temperatures = [float(m.group(0)) for m in re.finditer(r"[-+0-9.eE]+", t_text)]
    return {
        "channel_time": final_dirs[-1].name,
        "channel_cells": len(vectors),
        "inlet_velocity_m_s": 0.05,
        "max_velocity_x_m_s": max(ux),
        "max_velocity_y_m_s": max(abs(v) for v in uy),
        "velocity_ratio": max(ux) / 0.05,
        "temperature_cells": len(temperatures),
        "min_temperature_k": min(temperatures),
        "max_temperature_k": max(temperatures),
        "mean_temperature_k": sum(temperatures) / len(temperatures),
        "temperature_span_k": max(temperatures) - min(temperatures),
    }


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    out_root = Path(payload.get("out_root") or "runs/engineering_tasks/openfoam").resolve()
    summary_path = Path(payload.get("summary_path") or (out_root / "openfoam_summary.json"))
    out_root.mkdir(parents=True, exist_ok=True)
    channel = out_root / "channel"
    thermal = out_root / "thermal"
    for case in (channel, thermal):
        if case.exists():
            shutil.rmtree(case)
    _channel(channel)
    _thermal(thermal)

    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("docker executable not found on PATH")
    script = "cd /case/channel && blockMesh > log.blockMesh 2>&1 && simpleFoam > log.simpleFoam 2>&1 && cd /case/thermal && blockMesh > log.blockMesh 2>&1 && laplacianFoam > log.laplacianFoam 2>&1"
    proc = subprocess.run(
        [
            docker, "run", "--rm", "--mount", f"type=bind,source={out_root.as_posix()},target=/case",
            "--entrypoint", "/bin/bash", IMAGE, "-lc", script,
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"OpenFOAM Docker run failed ({proc.returncode}): {proc.stderr[-1500:]}")
    metrics = _parse_fields(out_root)
    result = {"engine": f"OpenFOAM 2506 ({IMAGE})", "status": "passed" if metrics["velocity_ratio"] > 1.3 and abs(metrics["mean_temperature_k"] - 350.0) < 1.0 else "failed", "metrics": metrics}
    summary_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
