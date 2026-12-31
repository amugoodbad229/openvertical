"""Air and water around whole things in 3D with OpenFOAM: drag, lift, pressure on every face. And any other OpenFOAM case.

    import ovfoam
    found = ovfoam.around("car.step", "air", speed=40, area=0.112, length=1.044, ground=0.0, half=True, picture="simulation_air.glb")
    found["drag"], found["lift"], found["settled"], found["cells"], found["y_plus"]

The air moves along x, z is up. `picture` gets the pressure on the thing, and simulation_air_flow.glb beside it the speed of the air. `ground` is the height of a road in metres, which moves along with the air; the thing must stay clear of it.
`half` computes the side y > 0 of something symmetric, in half the time; give the area of the whole thing all the same.
Coefficients use area and 0.5 density speed^2. `fine` makes the mesh finer: always compute twice, fine=1 and fine=1.4, and report both.

Everything else OpenFOAM can do starts from a case folder you write (0, constant, system):
    ovfoam.run("blockMesh", case)
    ovfoam.run("interFoam", case, cores=4)      # splits the case over the cores and joins the last result again
interFoam: liquids with a free surface. buoyantSimpleFoam, buoyantPimpleFoam: air that heat moves. chtMultiRegionSimpleFoam: heat through
solids and air together. simpleFoam, pimpleFoam: pipes, ducts, fans. rhoCentralFoam: fast gas. reactingFoam: combustion. icoUncoupledKinematicParcelFoam: dust
and drops carried by air that is already known; DPMFoam: when they push the air back.
For wing sections, shocks and nozzles in 2D ovflow.py is faster and more accurate.

How far to trust it: see `python ovfoam.py`, which compares it with a wind tunnel.
"""

import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HEAD = "FoamFile {{ version 2.0; format ascii; class {kind}; object {name}; }}\n"
STEADY = 0.01  # the mean of drag and lift over the last fifth may differ by this much from the fifth before


def _home():
    """Where OpenFOAM is, and where its programs are."""
    home = Path(os.environ.get("OPENVERTICAL_TOOL") or os.environ.get("WM_PROJECT_DIR") or ".")
    home = home / "env" if (home / "env").is_dir() else home
    programs = next(home.glob("platforms/*/bin"), home / "bin")
    if not list(programs.glob("simpleFoam*")):
        raise SystemExit("OpenFOAM is not in the toolbox yet.")
    return home, programs


def cores():
    """This simulation's share of the processor: its real cores, usually half of its threads, split between the flow simulations that run side by side.
    While many designs are tried at once, the service says how many each one gets."""
    if share := os.environ.get("OPENVERTICAL_CORES"):
        return max(1, int(share))
    beside = sum(bool(re.search(r"\b(ovfoam|ovflow)\b", p.read_text(encoding="utf-8", errors="replace"))) for p in Path.cwd().glob("simulate*.py"))
    return max(1, (os.cpu_count() or 2) // 2 // max(1, beside))


def run(program, case, *more, cores=1, wait=3600, watch=None):
    """One OpenFOAM program in a case folder. With more cores it runs on the parts decomposePar made, which this does first when they are missing."""
    home, programs = _home()
    env = os.environ | {"WM_PROJECT_DIR": str(home), "WM_PROJECT": "OpenFOAM", "PATH": os.pathsep.join([str(programs), os.environ.get("PATH", "")])}
    found = shutil.which(program, path=str(programs))
    if not found:
        raise ValueError(f"OpenFOAM has no program {program}.")
    case = Path(case)
    command = [found, *more]
    if cores > 1:
        if len(list(case.glob("processor[0-9]*"))) != cores:
            for old in case.glob("processor[0-9]*"):
                shutil.rmtree(old)
            write(case, "system/decomposeParDict", numberOfSubdomains=cores, method="scotch")
            run("decomposePar", case)
        command = [shutil.which("mpiexec", path=env["PATH"]) or "mpiexec", "-n", str(cores), found, "-parallel", *more]
    log, began = case / f"log.{program}", time.monotonic()
    with open(log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen(command, cwd=case, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            while proc.poll() is None:
                time.sleep(0.2)
                if watch:
                    watch()
                if time.monotonic() - began > wait:
                    raise TimeoutError(f"{program} took longer than {wait} s. {log} has what it did.")
        finally:
            if proc.poll() is None:
                proc.kill()
    said = log.read_text(encoding="utf-8", errors="replace")
    if proc.returncode or "FOAM FATAL" in said:
        at = said.find("FOAM FATAL")
        raise RuntimeError(f"{program} failed: {said[at if at >= 0 else -900:][:900]}")
    return said


def _text(value):
    if isinstance(value, dict):
        return "{ " + " ".join(f"{k} {_text(v)}" + ("" if isinstance(v, dict) else ";") for k, v in value.items()) + " }"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "( " + " ".join(map(_text, value)) + " )"
    return str(value)


def write(case, path, **entries):
    """One OpenFOAM dictionary from Python values: dicts become { }, lists ( )."""
    to = Path(case) / path
    to.parent.mkdir(parents=True, exist_ok=True)
    kind = {"U": "volVectorField"}.get(to.name, "volScalarField") if to.parent.name == "0" else "dictionary"
    to.write_text(HEAD.format(kind=kind, name=to.name) + "".join(f"{k} {_text(v)}" + ("\n" if isinstance(v, dict) else ";\n") for k, v in entries.items()), encoding="utf-8", newline="\n")


def _skin(step, to, unit, size):
    """The surface of a STEP file as STL in metres. Returns its box."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Geometry.OCCScaling", unit)
        gmsh.model.occ.importShapes(str(step))
        gmsh.model.occ.synchronize()
        box = gmsh.model.getBoundingBox(-1, -1)
        big = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
        # A small rounding must not make the flat faces beside it as fine as itself, nor one that fades out to nothing itself: that is millions of triangles.
        for option, value in {"MeshSizeMax": size or big / 40, "MeshSizeMin": big / 1500, "MeshSizeExtendFromBoundary": 0, "MeshSizeFromCurvature": 60, "StlOneSolidPerSurface": 0}.items():
            gmsh.option.setNumber("Mesh." + option, value)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(to))
        return box
    finally:
        gmsh.finalize()


def _cuda12_bins():
    """Find folders holding CUDA 12 runtime DLLs (cublas, cusparse, cusolver, cudart, nvJitLink) without requiring CUDA Toolkit."""
    required = ("cublas64_12.dll", "cusparse64_12.dll", "cusolver64_11.dll")
    candidates = []
    if val := os.environ.get("FOAMWIN_CUDA_BIN"):
        candidates.extend(Path(p.strip()) for p in val.split(";") if p.strip())
    if cuda := os.environ.get("CUDA_PATH"):
        candidates.extend([Path(cuda) / "bin", Path(cuda)])
    try:
        import importlib.metadata as md
        for dist in md.distributions():
            if (dist.metadata.get("Name") or "").lower().startswith("nvidia"):
                for f in dist.files or ():
                    if f.name.lower().endswith(".dll"):
                        candidates.append(Path(f.locate()).parent)
                        break
    except Exception:
        pass
    # Scan uv's managed archive cache (where toolbox installs nvidia-*-cu12 once for every goal)
    for cache_root in filter(None, [
        os.environ.get("UV_CACHE_DIR"),
        str(Path.home() / ".openvertical" / "uv-cache"),
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "uv" / "cache") if os.environ.get("LOCALAPPDATA") else None,
    ]):
        arch = Path(cache_root) / "archive-v0"
        if arch.is_dir():
            for pkg in ("cublas", "cuda_runtime", "cusolver", "cusparse", "nvjitlink"):
                candidates.extend(arch.glob(f"*/Lib/site-packages/nvidia/{pkg}/bin"))
                candidates.extend(arch.glob(f"*/nvidia/{pkg}/bin"))
    folders, seen_dlls = [], set()
    for folder in dict.fromkeys(candidates):
        if not folder.is_dir():
            continue
        matched = [p.name.lower() for p in folder.glob("*.dll") if re.match(r"^(cudart|cublas|cublaslt|cusparse|cusolver|nvjitlink)(64_|\d*_)", p.name, re.I)]
        if not matched:
            continue
        if any(m not in seen_dlls for m in matched):
            folders.append(str(folder.resolve()))
            seen_dlls.update(matched)
    return folders if all(req in seen_dlls for req in required) else []


def _fetch_cuda():
    """uv keeps these libraries in its cache, which people empty to win space. Without them the graphics card would stay unused."""
    root = Path(os.environ.get("OPENVERTICAL_FOAMWIN") or Path.home() / ".openvertical" / "toolbox" / "foamwin")
    uv = os.environ.get("UV") or shutil.which("uv")
    if os.name == "nt" and os.environ.get("OPENVERTICAL_NO_GPU") != "1" and uv and next(root.rglob("gpuSimpleFoam.exe"), None):
        print("ovfoam: fetching NVIDIA's libraries once, about a gigabyte", flush=True)
        more = [part for name in ("cuda-runtime", "cublas", "cusparse", "cusolver") for part in ("--with", f"nvidia-{name}-cu12")]
        subprocess.run([uv, "run", "--no-project", "--python", "3.14", *more, "python", "-c", "pass"], stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)


def _foamwin():
    """Find native Windows FoamWin GPU OpenFOAM (gpuSimpleFoam.exe, zero WSL) + CUDA 12 runtime DLLs, or None."""
    if os.name != "nt" or os.environ.get("OPENVERTICAL_NO_GPU") == "1":
        return None
    roots = [
        os.environ.get("OPENVERTICAL_FOAMWIN"),
        str(Path.home() / ".openvertical" / "toolbox" / "foamwin"),
    ]
    for root_str in filter(None, roots):
        root = Path(root_str)
        of14 = root / "OpenFOAM-14" if (root / "OpenFOAM-14").is_dir() else root
        plat = of14 / "platforms" / "linuxmingw-w64GccDPInt32Opt"
        exe = plat / "bin" / "amgx" / "gpuSimpleFoam.exe"
        if exe.is_file():
            cuda_bins = _cuda12_bins()
            if cuda_bins:
                return (root, of14, plat, exe, cuda_bins)
    return None


def _run_foamwin(case, nu, density, speed, length, area, mean, z0, z1, half, steps, wait=3600, unsteady=False, turbulence="kOmegaSST"):
    """Run native Windows FoamWin GPU solver (gpuSimpleFoam.exe or gpuPimpleFoam.exe, zero WSL) on a serial case. Returns True on success."""
    found = _foamwin()
    if not found:
        return False
    root, of14, plat, exe, cuda_bins = found
    if unsteady:
        pimple = plat / "bin" / "amgx" / "gpuPimpleFoam.exe"
        if not pimple.is_file():
            return False
        exe = pimple
    case = Path(case).resolve()
    # Preserve ESI v2606 dicts so postProcess (skin GLB + yPlus) runs cleanly afterwards
    saved = {}
    for rel in ("system/controlDict", "system/fvSchemes", "system/fvSolution"):
        p = case / rel
        if p.is_file():
            saved[rel] = p.read_bytes()
    try:
        # Strip ESI processor regex patch only from ASCII 0/* files (never corrupt binary fields written by potentialFoam)
        for name in ("U", "p", "k", "omega", "nut", "nuTilda", "epsilon"):
            p = case / "0" / name
            if p.is_file():
                raw = p.read_bytes()
                if b"format      ascii" in raw[:300] or b"format ascii" in raw[:300]:
                    txt = re.sub(r'"proc\.\*"\s*\{[^}]*\}\s*', "", raw.decode("utf-8", errors="replace"))
                    p.write_text(txt, encoding="utf-8", newline="\n")
        # Create 0/epsilon or 0/nuTilda if selected turbulence model needs it
        k_val = 1.5 * (0.005 * speed) ** 2
        omega_val = k_val / (10.0 * nu)
        eps_val = 0.09 * k_val * omega_val
        side_bc = {"type": "symmetryPlane"} if half else {"type": "slip"}
        road_zero = {"type": "slip"} if not (case / "0" / "U").read_bytes().count(b"wall") else {"type": "zeroGradient"}
        if any(tag in turbulence for tag in ("KE", "kEpsilon")) and not (case / "0" / "epsilon").is_file():
            write(case, "0/epsilon", dimensions="[0 2 -3 0 0 0 0]", internalField=f"uniform {eps_val}",
                  boundaryField={"inlet": {"type": "fixedValue", "value": f"uniform {eps_val}"},
                                 "outlet": {"type": "inletOutlet", "inletValue": f"uniform {eps_val}", "value": f"uniform {eps_val}"},
                                 "side": side_bc, "sky": {"type": "slip"}, "ground": road_zero,
                                 "body": {"type": "epsilonWallFunction", "value": f"uniform {eps_val}"}})
        if "SpalartAllmaras" in turbulence and not (case / "0" / "nuTilda").is_file():
            nut0 = 5.0 * nu
            write(case, "0/nuTilda", dimensions="[0 2 -1 0 0 0 0]", internalField=f"uniform {nut0}",
                  boundaryField={"inlet": {"type": "fixedValue", "value": f"uniform {nut0}"},
                                 "outlet": {"type": "inletOutlet", "inletValue": f"uniform {nut0}", "value": f"uniform {nut0}"},
                                 "side": side_bc, "sky": {"type": "slip"}, "ground": road_zero,
                                 "body": {"type": "fixedValue", "value": "uniform 0"}})
        write(case, "constant/physicalProperties", viscosityModel="constant", nu=f"[0 2 -1 0 0 0 0] {nu}")
        is_les = any(tag in turbulence for tag in ("DES", "WALE", "Smagorinsky"))
        if is_les:
            # gpuSimpleFoam/gpuPimpleFoam support laminar and RAS (kEpsilon, realizableKE, kOmegaSST);
            # LES/DES uses FoamWin's native Windows foamRun.exe instead.
            foamrun = plat / "bin" / "foamRun.exe"
            if not foamrun.is_file():
                return False
            exe = foamrun
            write(case, "constant/momentumTransport", simulationType="LES",
                  LES={"model": turbulence, "turbulence": "on", "printCoeffs": "off", "delta": "cubeRootVol", "cubeRootVolCoeffs": {"deltaCoeff": 1}})
        else:
            write(case, "constant/momentumTransport", simulationType="RAS", RAS={"model": turbulence, "turbulence": "on", "printCoeffs": "off"})
        # gpuSimpleFoam / gpuPimpleFoam schemes
        schemes_path = case / "system" / "fvSchemes"
        schemes_txt = schemes_path.read_text(encoding="utf-8").replace("linearUpwindV grad(U)", "linearUpwind grad(U)")
        if "div(phi,epsilon)" not in schemes_txt:
            schemes_txt = schemes_txt.replace("div(phi,omega)", "div(phi,epsilon) bounded Gauss limitedLinear 1; div(phi,nuTilda) bounded Gauss limitedLinear 1; div(phi,omega)")
        if unsteady:
            schemes_txt = schemes_txt.replace("steadyState", "Euler").replace("bounded Gauss ", "Gauss ")
        schemes_path.write_text(schemes_txt, encoding="utf-8", newline="\n")
        if unsteady:
            # Time step for CFL ~ 1-2 across fine body cells, run ~6 convective flow passages
            dt = round(0.015 * length / max(speed, 1e-3), 6)
            end_t = round(dt * steps, 6)
            write(case, "system/fvSolution",
                  solvers={
                      "p": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-6, "relTol": 0.05},
                      "pFinal": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-6, "relTol": 0},
                      '"(U|k|omega|epsilon|nuTilda)"': {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-6, "relTol": 0.1},
                      '"(U|k|omega|epsilon|nuTilda)Final"': {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-6, "relTol": 0},
                  },
                  PIMPLE={"nOuterCorrectors": 2, "nCorrectors": 2, "nNonOrthogonalCorrectors": 0},
                  relaxationFactors={"equations": {"U": 0.7, "k": 0.7, "omega": 0.7, "epsilon": 0.7, "nuTilda": 0.7, '"(U|k|omega|epsilon|nuTilda)Final"': 1.0}})
            sample_every = max(1, steps // 80)
            write(case, "system/controlDict", application="foamRun", solver="incompressibleFluid", startFrom="startTime", startTime=0, stopAt="endTime", endTime=end_t, deltaT=dt,
                  writeControl="runTime", writeInterval=end_t, purgeWrite=1, writeFormat="binary", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false",
                  functions={
                      "forces": {
                          "type": "forceCoeffs", "libs": ['"libforces.so"'], "patches": ["body"],
                          "rho": "rhoInf", "rhoInf": density, "CofR": [mean, 0, (z0 + z1) / 2],
                          "liftDir": [0, 0, 1], "dragDir": [1, 0, 0], "pitchAxis": [0, 1, 0],
                          "magUInf": speed, "lRef": length, "Aref": area / 2 if half else area,
                          "writeControl": "timeStep", "writeInterval": sample_every, "log": False,
                      },
                      "yPlus": {
                          "type": "yPlus", "libs": ['"libfieldFunctionObjects.so"'],
                          "writeControl": "runTime", "writeInterval": end_t, "log": False, "writeFields": False,
                      },
                  })
        else:
            # FoamWin gpuSimpleFoam uses standard SIMPLE: explicit pressure field under-relaxation
            # and one non-orthogonal corrector prevent pressure limit cycles on snappyHexMesh grids.
            write(case, "system/fvSolution",
                  solvers={
                      "p": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-8, "relTol": 0.05},
                      '"(U|k|omega|epsilon|nuTilda)"': {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-9, "relTol": 0.1},
                  },
                  SIMPLE={"nNonOrthogonalCorrectors": 1, "consistent": "no"},
                  relaxationFactors={
                      "fields": {"p": 0.3},
                      "equations": {"U": 0.7, "k": 0.5, "omega": 0.5, "epsilon": 0.5, "nuTilda": 0.5},
                  })
            # Sample forceCoeffs every 10 steps (or ~20 samples) to avoid copying GPU fields back to host every iteration
            sample_every = max(1, min(10, steps // 20))
            write(case, "system/controlDict", application="foamRun", solver="incompressibleFluid", startFrom="startTime", startTime=0, stopAt="endTime", endTime=steps, deltaT=1,
                  writeControl="timeStep", writeInterval=steps, purgeWrite=1, writeFormat="binary", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false",
                  functions={
                      "forces": {
                          "type": "forceCoeffs", "libs": ['"libforces.so"'], "patches": ["body"],
                          "rho": "rhoInf", "rhoInf": density, "CofR": [mean, 0, (z0 + z1) / 2],
                          "liftDir": [0, 0, 1], "dragDir": [1, 0, 0], "pitchAxis": [0, 1, 0],
                          "magUInf": speed, "lRef": length, "Aref": area / 2 if half else area,
                          "writeControl": "timeStep", "writeInterval": sample_every, "log": False,
                      },
                      "yPlus": {
                          "type": "yPlus", "libs": ['"libfieldFunctionObjects.so"'],
                          "writeControl": "timeStep", "writeInterval": steps, "log": False, "writeFields": False,
                      },
                  })
        env = os.environ | {
            "WM_PROJECT": "OpenFOAM",
            "WM_PROJECT_VERSION": "14",
            "WM_PROJECT_DIR": of14.as_posix(),
            "FOAM_ETC": (of14 / "etc").as_posix(),
            "FOAM_APPBIN": (plat / "bin").as_posix(),
            "FOAM_LIBBIN": (plat / "lib").as_posix(),
            "FOAMWIN_CUDA_BIN": ";".join(cuda_bins),
            "PATH": os.pathsep.join([
                str(plat / "bin" / "amgx"),
                str(plat / "bin"),
                str(plat / "lib"),
                str(plat / "lib" / "dummy"),
                str(root / "bin"),
                *cuda_bins,
                os.environ.get("PATH", ""),
            ]),
        }
        log = case / ("log.gpuPimpleFoam" if unsteady else "log.gpuSimpleFoam")
        with open(log, "w", encoding="utf-8") as out:
            proc = subprocess.run(
                [str(exe), "-case", case.as_posix()], env=env, stdin=subprocess.DEVNULL,
                stdout=out, stderr=subprocess.STDOUT, timeout=wait,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return proc.returncode == 0 and bool(list(case.glob("postProcessing/forces/*/*[cC]oeff*.dat")))
    except Exception:
        return False
    finally:
        for rel in ("system/controlDict", "system/fvSchemes", "system/fvSolution"):
            if rel in saved:
                (case / rel).write_bytes(saved[rel])


def _brae():
    """Find the optional `brae` CUDA OpenFOAM GPU solver (Linux native or Windows WSL2), or None."""
    if os.environ.get("OPENVERTICAL_NO_GPU") == "1":
        return None
    if os.name != "nt":
        for cand in (os.environ.get("OPENVERTICAL_BRAE"), shutil.which("brae"), str(Path.home() / "ov-gpu/brae/build/brae")):
            if cand and Path(cand).is_file():
                return ("native", cand)
        return None
    wsl = shutil.which("wsl")
    if not wsl:
        return None
    distro = os.environ.get("OPENVERTICAL_WSL_DISTRO", "Ubuntu-24.04")
    probe = subprocess.run(
        [wsl, "-d", distro, "--", "bash", "-lc", "test -x $HOME/ov-gpu/brae/build/brae && echo OK"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90,  # it may be asleep, and waking up beside a full processor takes long
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if probe.returncode == 0 and "OK" in probe.stdout:
        return ("wsl", distro)
    return None


def _run_brae(case, wait=3600):
    """Run `brae` GPU solver on a serial OpenFOAM case directory. Returns True on success, False to fall back to CPU."""
    found = _brae()
    if not found:
        return False
    mode, target = found
    case = Path(case).resolve()
    log = case / "log.brae"
    if mode == "native":
        env = dict(os.environ)
        env_root = Path(target).parents[2] / "env"
        if env_root.is_dir():
            env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(env_root / "lib"), env.get("LD_LIBRARY_PATH")]))
        chk = subprocess.run([target, "check", "-case", str(case)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        if chk.returncode not in (0, 1):
            return False
        with open(log, "w", encoding="utf-8") as out:
            proc = subprocess.run([target, "-case", str(case)], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=wait)
        return proc.returncode == 0
    # Windows WSL2 path: stage in native Linux /tmp to avoid 9p I/O overhead
    wsl = shutil.which("wsl")
    drive = case.drive.rstrip(":").lower()
    rel = case.as_posix().split(":", 1)[1]
    mnt = f"/mnt/{drive}{rel}"
    stage = f"/tmp/ovfoam_brae_{os.getpid()}_{int(time.time() * 1000) % 100000}"
    script = (
        "set -e\n"
        'export PATH="$HOME/ov-gpu/env/bin:/usr/bin:/bin:/usr/lib/wsl/lib"\n'
        'export LD_LIBRARY_PATH="$HOME/ov-gpu/env/lib:/usr/lib/wsl/lib"\n'
        f"stage='{stage}'\n"
        f"mnt='{mnt}'\n"
        'trap \'rm -rf "$stage"\' EXIT\n'
        'rm -rf "$stage" && mkdir -p "$stage"\n'
        'cp -r "$mnt/0" "$mnt/constant" "$mnt/system" "$stage/"\n'
        "set +e\n"
        '"$HOME/ov-gpu/brae/build/brae" check -case "$stage"\n'
        "rc=$?\n"
        "set -e\n"
        'if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then exit 1; fi\n'
        '"$HOME/ov-gpu/brae/build/brae" -case "$stage"\n'
        'rm -rf "$mnt/postProcessing"\n'
        'if [ -d "$stage/postProcessing" ]; then cp -r "$stage/postProcessing" "$mnt/"; fi\n'
        'for d in "$stage"/[1-9]*; do\n'
        '  if [ -d "$d" ]; then b="$(basename "$d")"; rm -rf "$mnt/$b"; cp -r "$d" "$mnt/"; fi\n'
        "done\n"
    )
    with open(log, "wb") as out:
        proc = subprocess.run(
            [wsl, "-d", target, "--", "bash", "-s"],
            input=script.encode("utf-8"), stdout=out, stderr=subprocess.STDOUT, timeout=wait,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return proc.returncode == 0


def around(step, folder, speed, area, length=None, unit=0.001, ground=None, half=False, density=1.2, viscosity=1.8e-5, fine=1.0, layers=4, steps=600,
           cores=None, picture=None, wait=3600, gpu=True, unsteady=False, turbulence="kOmegaSST", polyhedral=False, *, require_gpu=False, vector_path=None):
    """Drag and lift of a solid in a steady or unsteady DDES/URANS wind (FoamWin GPU or OpenFOAM CPU)."""
    if vector_path is not None and not picture:
        raise ValueError("Velocity vectors require the sampled flow picture")
    if gpu and not (_foamwin() or _brae()):
        _fetch_cuda()
    strict = require_gpu or os.environ.get("OV_REQUIRE_GPU") == "1"
    if strict and (not gpu or not (_foamwin() or _brae())):
        raise RuntimeError("A GPU OpenFOAM solver is required. CPU fallback disabled.")
    case, cores = Path(folder), cores or globals()["cores"]()
    if case.exists():
        shutil.rmtree(case)
    (case / "constant" / "triSurface").mkdir(parents=True)
    began = time.monotonic()
    x0, y0, z0, x1, y1, z1 = _skin(step, case / "constant" / "triSurface" / "body.stl", unit, None)
    length = length or x1 - x0
    nu, mean = viscosity / density, (x0 + x1) / 2
    big = max(x1 - x0, y1 - y0, z1 - z0)
    cell = length / 5 / fine  # far away; every level halves it
    low = z0 - 4 * big if ground is None else ground
    corner = [x0 - 3 * big, (y0 + y1) / 2 if half else y0 - 4 * big, low]
    count = [math.ceil(a / cell) for a in (x1 + 7 * big - corner[0], y1 + 4 * big - corner[1], z1 + 4 * big - low)]
    top = [c + n * cell for c, n in zip(corner, count)]
    a, b = corner, top
    points = [[x, y, z] for z in (a[2], b[2]) for y, x in ((a[1], a[0]), (a[1], b[0]), (b[1], b[0]), (b[1], a[0]))]
    wall = lambda kind, *faces: {"type": kind, "faces": faces}
    write(case, "system/blockMeshDict", vertices=points, blocks=["hex", [0, 1, 2, 3, 4, 5, 6, 7], count, "simpleGrading", [1, 1, 1]], edges=[], boundary=[
        "inlet", wall("patch", [0, 4, 7, 3]), "outlet", wall("patch", [1, 2, 6, 5]), "side", wall("symmetryPlane" if half else "patch", [0, 1, 5, 4]),
        "sky", wall("patch", [3, 7, 6, 2], [4, 5, 6, 7]), "ground", wall("patch" if ground is None else "wall", [0, 3, 2, 1])])
    # The first cell on the wall is for a wall function: y+ about 60.
    friction = speed * math.sqrt(0.5 * 0.058 * max(speed * length / nu, 1e4) ** -0.2)
    first = 2 * 60 * nu / friction
    skin = cell / 2 ** 5
    first = min(first, skin / 2)
    level = lambda n, box: {"mode": "inside", "levels": [[1e15, n]]}
    near = {name: {"type": "searchableBox", "min": [x0 - g * length, y0 - g * length, max(low - cell, z0 - g * length)], "max": [x1 + w * length, y1 + g * length, z1 + g * length]}
            for name, g, w in (("close", 0.05, 0.25), ("wake", 0.15, 0.9), ("around", 0.45, 2.0))}
    write(case, "system/surfaceFeatureExtractDict", **{"body.stl": {"extractionMethod": "extractFromSurface", "includedAngle": 150, "extractFromSurfaceCoeffs": {"includedAngle": 150}, "writeObj": "no"}})
    inside = [x0 - 2.9 * big + 0.0137 * cell, corner[1] + 1.317 * cell, low + 1.271 * cell]
    write(case, "system/snappyHexMeshDict", castellatedMesh=True, snap=True, addLayers=layers > 0,
          geometry={"body.stl": {"type": "triSurfaceMesh", "name": "body"}, **near},
          castellatedMeshControls={"maxLocalCells": 4000000, "maxGlobalCells": 12000000, "minRefinementCells": 10, "maxLoadUnbalance": 0.1, "nCellsBetweenLevels": 3,
                                   "features": [{"file": '"body.eMesh"', "level": 5}], "refinementSurfaces": {"body": {"level": [5, 6], "patchInfo": {"type": "wall"}}},
                                   "resolveFeatureAngle": 30, "refinementRegions": {"close": level(4, 0), "wake": level(3, 0), "around": level(2, 0)},
                                   "locationInMesh": inside, "allowFreeStandingZoneFaces": True},
          snapControls={"nSmoothPatch": 3, "tolerance": 2.0, "nSolveIter": 50, "nRelaxIter": 5, "nFeatureSnapIter": 10, "implicitFeatureSnap": False, "explicitFeatureSnap": True, "multiRegionFeatureSnap": False},
          addLayersControls={"relativeSizes": False, "layers": {"body": {"nSurfaceLayers": layers}}, "firstLayerThickness": first, "expansionRatio": 1.3, "minThickness": first / 4, "nGrow": 0, "featureAngle": 130,
                             "slipFeatureAngle": 30, "nRelaxIter": 5, "nSmoothSurfaceNormals": 1, "nSmoothNormals": 3, "nSmoothThickness": 10, "maxFaceThicknessRatio": 0.5,
                             "maxThicknessToMedialRatio": 0.3, "minMedialAxisAngle": 90, "nBufferCellsNoExtrude": 0, "nLayerIter": 50},
          meshQualityControls={"maxNonOrtho": 65, "maxBoundarySkewness": 20, "maxInternalSkewness": 4, "maxConcave": 80, "minVol": 1e-15, "minTetQuality": 1e-15, "minArea": -1, "minTwist": 0.02,
                               "minDeterminant": 0.001, "minFaceWeight": 0.05, "minVolRatio": 0.01, "minTriangleTwist": -1, "nSmoothScale": 4, "errorReduction": 0.75, "relaxed": {"maxNonOrtho": 75}},
          mergeTolerance=1e-6)
    k = 1.5 * (0.005 * speed) ** 2
    omega = k / (10 * nu)  # the wind carries ten times as much turbulent viscosity as air has of its own
    out = lambda value: {"type": "inletOutlet", "inletValue": f"uniform {value}", "value": f"uniform {value}"}
    fixed = lambda value: {"type": "fixedValue", "value": f"uniform {value}"}
    wind = _text([speed, 0, 0])
    side = {"type": "symmetryPlane"} if half else None
    slip = {"type": "slip"}
    road = slip if ground is None else fixed(wind)
    split = {'"proc.*"': {"type": "processor"}}
    for name, unit_, start, inlet, outlet, body, floor in (
            ("U", [0, 1, -1, 0, 0, 0, 0], wind, fixed(wind), out("( 0 0 0 )"), {"type": "noSlip"}, road),
            ("p", [0, 2, -2, 0, 0, 0, 0], 0, {"type": "zeroGradient"}, fixed(0), {"type": "zeroGradient"}, slip if ground is None else {"type": "zeroGradient"}),
            ("k", [0, 2, -2, 0, 0, 0, 0], k, fixed(k), out(k), {"type": "kqRWallFunction", "value": f"uniform {k}"}, slip if ground is None else {"type": "zeroGradient"}),
            ("omega", [0, 0, -1, 0, 0, 0, 0], omega, fixed(omega), out(omega), {"type": "omegaWallFunction", "value": f"uniform {omega}"}, slip if ground is None else {"type": "zeroGradient"}),
            ("nut", [0, 2, -1, 0, 0, 0, 0], k / omega, {"type": "calculated", "value": f"uniform {k / omega}"}, {"type": "calculated", "value": f"uniform {k / omega}"},
             {"type": "nutUSpaldingWallFunction", "value": "uniform 0"}, {"type": "calculated", "value": f"uniform {k / omega}"})):
        write(case, f"0/{name}", dimensions="[" + " ".join(map(str, unit_)) + "]", internalField=f"uniform {start}",
              boundaryField={"inlet": inlet, "outlet": outlet, "side": side or slip, "sky": slip, "ground": floor, "body": body, **split})
    is_lm = turbulence == "kOmegaSSTLM"
    if is_lm:
        # Langtry-Menter (2009) 4-equation gamma-Re_theta transition boundary fields
        tu_pct = max(100.0 * math.sqrt(2.0 * k / 3.0) / max(speed, 1e-6), 0.05)
        re_th = (1173.51 - 589.428 * tu_pct + 0.2196 / (tu_pct * tu_pct)) if tu_pct <= 1.3 else (331.50 * ((tu_pct - 0.5658) ** -0.671))
        re_th = max(20.0, min(re_th, 1800.0))
        for name, val in (("gammaInt", 1.0), ("ReThetat", round(re_th, 2))):
            write(case, f"0/{name}", dimensions="[0 0 0 0 0 0 0]", internalField=f"uniform {val}",
                  boundaryField={"inlet": fixed(val), "outlet": out(val), "side": side or slip, "sky": slip, "ground": slip if ground is None else {"type": "zeroGradient"}, "body": {"type": "zeroGradient"}, **split})
    write(case, "constant/transportProperties", transportModel="Newtonian", nu=nu)
    if "DES" in turbulence:
        write(case, "constant/turbulenceProperties", simulationType="LES", LES={"LESModel": turbulence, "turbulence": "on", "printCoeffs": "off", "delta": "cubeRootVol"})
    else:
        write(case, "constant/turbulenceProperties", simulationType="RAS", RAS={"RASModel": turbulence, "turbulence": "on", "printCoeffs": "off"})
    div_schemes = {"default": "none", "div(phi,U)": "bounded Gauss linearUpwindV grad(U)", "div(phi,k)": "bounded Gauss limitedLinear 1", "div(phi,omega)": "bounded Gauss limitedLinear 1",
                   "div((nuEff*dev2(T(grad(U)))))": "Gauss linear"}
    if is_lm:
        div_schemes["div(phi,gammaInt)"] = "bounded Gauss limitedLinear 1"
        div_schemes["div(phi,ReThetat)"] = "bounded Gauss limitedLinear 1"
    write(case, "system/fvSchemes", ddtSchemes={"default": "steadyState"}, gradSchemes={"default": "cellLimited Gauss linear 1", "grad(p)": "Gauss linear"},
          divSchemes=div_schemes,
          laplacianSchemes={"default": "Gauss linear limited 0.5"}, interpolationSchemes={"default": "linear"}, snGradSchemes={"default": "limited 0.5"}, wallDist={"method": "meshWave"})
    fast = {"solver": "smoothSolver", "smoother": "symGaussSeidel", "tolerance": 1e-9, "relTol": 0.1}
    eq_relax = {"U": 0.9, "k": 0.7, "omega": 0.7}
    if is_lm:
        eq_relax["gammaInt"] = 0.6
        eq_relax["ReThetat"] = 0.6
    write(case, "system/fvSolution", solvers={"p": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-8, "relTol": 0.05}, "Phi": {"solver": "GAMG", "smoother": "GaussSeidel", "tolerance": 1e-6, "relTol": 0.01},
                                              '"(U|k|omega|gammaInt|ReThetat)"': fast},
          SIMPLE={"nNonOrthogonalCorrectors": 0, "consistent": "yes"}, potentialFlow={"nNonOrthogonalCorrectors": 5}, relaxationFactors={"equations": eq_relax})
    every = 50
    looks = {"yPlus": {"type": "yPlus", "libs": ["fieldFunctionObjects"], "writeControl": "timeStep", "writeInterval": every, "log": False, "writeFields": False},
              "skin": {"type": "surfaces", "libs": ["sampling"], "writeControl": "timeStep", "writeInterval": every, "surfaceFormat": "vtk", "formatOptions": {"vtk": {"legacy": True, "format": "ascii"}},
                       "fields": ["p", "U"], "interpolationScheme": "cellPoint", "surfaces": {
                           "body": {"type": "patch", "patches": ["body"], "interpolate": True},
                           "air": {"type": "cuttingPlane", "planeType": "pointAndNormal", "pointAndNormalDict": {"point": [mean, (y0 + y1) / 2 + 1e-3 * length, z0], "normal": [0, 1, 0]}, "interpolate": True}}}}
    write(case, "system/controlDict", application="simpleFoam", startFrom="startTime", startTime=0, stopAt="endTime", endTime=steps, deltaT=1, writeControl="timeStep", writeInterval=steps, purgeWrite=1,
          writeFormat="binary", writePrecision=8, timeFormat="general", timePrecision=6, runTimeModifiable="false", functions={
              "forces": {"type": "forceCoeffs", "libs": ["forces"], "patches": ["body"], "rho": "rhoInf", "rhoInf": density, "CofR": [mean, 0, (z0 + z1) / 2], "liftDir": [0, 0, 1], "dragDir": [1, 0, 0],
                         "pitchAxis": [0, 1, 0], "magUInf": speed, "lRef": length, "Aref": area / 2 if half else area, "writeControl": "timeStep", "writeInterval": 1, "log": False}, **looks})
    mirror = y0 + y1 if half else None
    near = [x0 - 0.5 * length, max(low, z0 - 0.5 * length)], [x1 + 1.2 * length, z1 + 0.6 * length]
    if picture:
        shown = [None]

        def watch():
            made = _pictures(case)
            if made and made[-1] != shown[0]:
                shown[0] = made[-1]
                _draw(made[-1], picture, density, mirror, near, live=True)
    else:
        watch = None
    run("blockMesh", case)
    run("surfaceFeatureExtract", case)
    kept = case / "kept"
    (case / "0").rename(kept)  # the mesher must not see the fields: the wall they name is not there yet
    said = run("snappyHexMesh", case, "-overwrite", cores=cores, wait=wait)
    if polyhedral:
        poly_log = run("polyDualMesh", case, "75", "-overwrite", cores=1, wait=wait)
        found_cells = re.findall(r"cells:\s*(\d+)", poly_log)
        cells = int(found_cells[-1]) if found_cells else int(re.findall(r"cells:(\d+)", said)[-1])
    else:
        cells = int(re.findall(r"cells:(\d+)", said)[-1])
    meshed = time.monotonic() - began
    for part in [case, *case.glob("processor[0-9]*")]:
        shutil.rmtree(part / "0", ignore_errors=True)
        shutil.copytree(kept, part / "0")
    shutil.rmtree(kept)
    used_gpu = False
    if gpu and not is_lm and (_foamwin() or _brae()):
        if cores > 1:
            run("reconstructParMesh", case, "-constant", wait=wait)
            for proc_dir in case.glob("processor[0-9]*"):
                shutil.rmtree(proc_dir, ignore_errors=True)
        # Strip ESI processor regex patch from ASCII 0/* BEFORE potentialFoam writes binary fields
        for name in ("U", "p", "k", "omega", "nut"):
            p = case / "0" / name
            if p.is_file():
                txt = re.sub(r'"proc\.\*"\s*\{[^}]*\}\s*', "", p.read_text(encoding="utf-8", errors="replace"))
                p.write_text(txt, encoding="utf-8", newline="\n")
        if not strict:
            run("potentialFoam", case, "-initialiseUBCs", wait=wait)
        # Prefer native Windows FoamWin (zero WSL), then Linux/WSL brae
        used_gpu = _run_foamwin(case, nu, density, speed, length, area, mean, z0, z1, half, steps, wait=wait, unsteady=unsteady, turbulence=turbulence) or (not unsteady and _run_brae(case, wait=wait))
        if used_gpu:
            # By the solver itself: postProcess has no turbulence model and gives a y+ of 0. Not the forces, whose history would become one line.
            write(case, "system/looks", functions=looks)
            run("simpleFoam", case, "-postProcess", "-latestTime", "-dict", "system/looks", wait=wait)
    if not used_gpu:
        if strict:
            raise RuntimeError("GPU OpenFOAM solve unavailable or failed. CPU fallback disabled.")
        if gpu:
            print("ovfoam: no graphics card solver ran, so the processor computes this, which takes far longer. log.brae or log.gpuSimpleFoam in the case folder says why.", flush=True)
        run("potentialFoam", case, "-initialiseUBCs", cores=cores, wait=wait)
        run("simpleFoam", case, cores=cores, wait=wait, watch=watch)
    if picture and _pictures(case):
        _draw(_pictures(case)[-1], picture, density, mirror, near, live=False, vector_path=vector_path)
    rows = history(case)
    fifth = max(1, len(rows) // 5)
    mean_of = lambda some, key: sum(r[key] for r in some) / len(some)
    last, before = rows[-fifth:], rows[-2 * fifth:-fifth]
    size = abs(mean_of(last, "Cd"))
    return {"drag": mean_of(last, "Cd"), "lift": mean_of(last, "Cl"), "moment": mean_of(last, "CmPitch") if "CmPitch" in last[0] else (mean_of(last, "Cm") if "Cm" in last[0] else 0.0), "swings": max(r["Cd"] for r in last) - min(r["Cd"] for r in last),
            "settled": all(abs(mean_of(last, key) - mean_of(before, key)) < STEADY * max(size, abs(mean_of(last, key))) for key in ("Cd", "Cl")),
            "cells": cells, "y_plus": _y_plus(case), "steps": int(rows[-1]["Time"]), "mesh_seconds": round(meshed, 1), "seconds": round(time.monotonic() - began, 1), "gpu": used_gpu}


def history(case):
    """Drag (Cd), lift (Cl) and the rest at every step."""
    lines = max(Path(case).glob("postProcessing/forces/*/*[cC]oeff*.dat"), key=lambda p: p.stat().st_mtime).read_text(encoding="utf-8").splitlines()
    names = next(line for line in reversed(lines[:20]) if line.startswith("#")).lstrip("# ").split()
    return [dict(zip(names, map(float, line.split()))) for line in lines if line and not line.startswith("#")]


def _y_plus(case):
    lines = [line.split() for path in Path(case).glob("postProcessing/yPlus/*/yPlus.dat") for line in path.read_text(encoding="utf-8").splitlines()]
    return next((round(float(row[-1]), 1) for row in reversed(lines) if "body" in row), None)  # the average


def _pictures(case):
    return sorted(Path(case).glob("postProcessing/skin/*/*body*.vt*"), key=lambda p: float(p.parent.name))


def _surface(path):
    """Points, triangles, pressure and velocity of a surface OpenFOAM wrote."""
    import numpy as np

    words = path.read_text(encoding="utf-8").split()
    at = words.index("POINTS")
    n = int(words[at + 1])
    points = np.array(words[at + 3:at + 3 + 3 * n], float).reshape(-1, 3)
    at = words.index("POLYGONS")
    faces, i, end = [], at + 3, at + 3 + int(words[at + 2])
    while i < end:
        count = int(words[i])
        corners = [int(w) for w in words[i + 1:i + 1 + count]]
        faces += [(corners[0], b, c) for b, c in zip(corners[1:], corners[2:])]
        i += count + 1
    p, u = words.index("p", end) + 4, words.index("U", end) + 4
    return points, np.array(faces), np.array(words[p:p + n], float), np.array(words[u:u + 3 * n], float).reshape(n, 3)


def _draw(path, to, density, mirror, near, live, vector_path=None):
    """The pressure on the skin, whole when only half was computed, and beside it the speed of the air in a cut through the middle (..._flow.glb)."""
    import numpy as np

    import ovfield

    try:
        points, faces, p, _ = _surface(path)
        cut, around, _, u = _surface(path.with_name("air.vtk"))
    except (OSError, ValueError, IndexError):
        return  # it is being written
    note = f"step {path.parent.name}"
    if mirror is not None:
        faces, p = np.concatenate([faces, faces[:, ::-1] + len(points)]), np.concatenate([p, p])
        points = np.concatenate([points, points * [1, -1, 1] + [0, mirror, 0]])
    ovfield.save(to, points, faces, p * density, "Pressure", "Pa", metres=True, live=live, note=note)
    low, high = map(np.array, near)
    flat = cut[:, [0, 2]]
    around = around[((flat[around].max(1) > low) & (flat[around].min(1) < high)).all(1)]
    used, around = np.unique(around, return_inverse=True)
    if vector_path is not None:
        # Do not move off-screen samples to the clipped border.
        inside = used[((flat[used] >= low) & (flat[used] <= high)).all(1)]
        ovfield.arrows(vector_path, cut[inside], u[inside], "Velocity", "m/s", tool="ovfoam")
    cut[:, [0, 2]] = np.clip(flat, low, high)  # a straight edge
    ovfield.save(Path(to).with_name(Path(to).stem + "_flow.glb"), cut[used], around.reshape(-1, 3), np.linalg.norm(u[used], axis=1), "Flow speed", "m/s", metres=True, live=live, note=note)


def check():
    """The Ahmed body, a simple car with a 25 degree rear window, 40 m/s: drag 0.285 in the wind tunnel (Ahmed 1984). About two minutes."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ, (long, wide, high, gap) = gmsh.model.occ, (1044, 389, 288, 50)
        box = occ.addBox(0, -wide / 2, gap, long, wide, high)
        occ.synchronize()
        front = [edge for _, edge in gmsh.model.getEntities(1) if all(abs(gmsh.model.getBoundingBox(1, edge)[i]) < 1 for i in (0, 3))]
        occ.fillet([box], front, [100])
        a, top = math.radians(25), gap + high
        corners = [occ.addPoint(x, -wide, z) for x, z in ((long - 222 * math.cos(a), top), (long, top - 222 * math.sin(a)), (long, top))]
        window = occ.addPlaneSurface([occ.addWire([occ.addLine(corners[i], corners[(i + 1) % 3]) for i in range(3)])])
        occ.cut([(3, box)], [part for part in occ.extrude([(2, window)], 0, 2 * wide, 0) if part[0] == 3])
        occ.synchronize()
        gmsh.write("car.step")
    finally:
        gmsh.finalize()
    car = around("car.step", "air", speed=40, area=0.112, length=1.044, ground=0.0, half=True, fine=0.8, steps=200)
    return [("drag of a car body", car["drag"], 0.285, 0.1)]


if __name__ == "__main__":
    import tempfile

    here = Path(__file__).parent
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.chdir(folder)
        rows = check()
        os.chdir(here)
    for what, found, known, allowed in rows:
        print(f"{what}: {found:.4g}, known {known:.4g}, {'ok' if abs(found - known) <= allowed * abs(known) else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
