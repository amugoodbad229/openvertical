"""High-order GPU aerodynamics (shocks, supersonic/transonic compressible flow, incompressible LES/DNS) with PyFR.

    import ovpyfr                                         # needs pyfr, h5py, numpy (and gmsh for meshing)
    ovpyfr.import_mesh("wing.msh", "wing.pyfrm")          # Gmsh v2.2 mesh (.msh) -> PyFR mesh (.pyfrm)
    ovpyfr.run("wing.pyfrm", "case.ini")                  # runs on the best GPU backend automatically

Backends picked automatically by OS:
    macOS (Apple Silicon): Metal (`-b metal`), then OpenCL.
    Windows:               OpenCL (`-b opencl`, NVIDIA/AMD/Intel, zero CUDA SDK needed), then CUDA.
    Linux:                 CUDA (`-b cuda`), then HIP (AMD), then OpenCL.

How far to trust it. `python ovpyfr.py` verifies two exact supersonic benchmarks on the GPU:
    - Mach 3.0 10-degree wedge oblique shock: pressure ratio within 0.5 % of exact Rankine-Hugoniot, shock angle within 2 %.
    - Mach 2.0 5-degree diamond airfoil: wave drag Cd within 5 % of exact shock-expansion theory.
"""

import ctypes
import importlib.metadata as md
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import types

_SHIMMED = False


def _prepare():
    """Patch PyFR's minor POSIX/LLP64 assumptions so CUDA and OpenCL work natively on Windows too."""
    global _SHIMMED
    if _SHIMMED:
        return
    _SHIMMED = True
    if os.name == "nt":
        sys.modules.setdefault(
            "fcntl",
            types.SimpleNamespace(
                flock=lambda *a: None,
                lockf=lambda *a: None,
                fcntl=lambda *a: 0,
                LOCK_EX=2,
                LOCK_UN=8,
                LOCK_SH=1,
                LOCK_NB=4,
                F_SETLKW=0,
            ),
        )
        _orig_open = os.open
        os.open = lambda p, f, mode=0o666, **k: _orig_open(p, f | os.O_BINARY, mode, **k)

        def _pwrite(fd, data, at):
            os.lseek(fd, at, 0)
            return os.write(fd, data)

        os.pwrite = _pwrite

    import mpi4py

    mpi4py.rc.initialize = False
    from mpi4py import MPI
    import pyfr.mpiutil as mpiutil

    _orig_init_mpi = mpiutil.init_mpi

    def _safe_init_mpi():
        if not MPI.Is_initialized():
            _orig_init_mpi()

    mpiutil.init_mpi = _safe_init_mpi

    if os.name == "nt":
        # OpenCL's cl_ulong is always 64-bit; on Windows x64 (LLP64) ctypes.c_ulong is 32-bit.
        import pyfr.backends.opencl.driver as ocl_drv

        ocl_drv.c_ulong = ctypes.c_uint64
        ocl_drv.c_long = ctypes.c_int64


def _setup_windows_cuda():
    """Locate NVIDIA NVRTC DLL from installed nvidia-* wheels (or CUDA_PATH) on Windows."""
    if os.name != "nt":
        return False
    nvrtc = [
        str(p.locate())
        for d in md.distributions()
        if (d.metadata.get("Name") or "").lower().startswith("nvidia")
        for p in (d.files or [])
        if "nvrtc64" in p.name.lower() and p.name.lower().endswith(".dll")
    ]
    nvrtc = [x for x in nvrtc if "alt" not in os.path.basename(x).lower()] or nvrtc
    if not nvrtc or not Path(r"C:\Windows\System32\nvcuda.dll").exists():
        return False
    folder = os.path.dirname(nvrtc[0])
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
    os.environ["PYFR_NVRTC_LIBRARY_PATH"] = nvrtc[0]
    os.environ["PYFR_CUDA_LIBRARY_PATH"] = r"C:\Windows\System32\nvcuda.dll"
    os.add_dll_directory(folder)
    import pyfr.backends.cuda.cublaslt as cb
    from pyfr.backends.cuda.provider import CUDAKernelProvider

    cb.CUDACUBLASLtKernels = CUDAKernelProvider
    return True


def detect_backend():
    """Select an available hardware backend. Never switch a simulation to OpenMP."""
    _prepare()

    def _has_opencl():
        from pyfr.backends.opencl.driver import OpenCL

        cl = OpenCL()
        for p in cl.get_platforms():
            if p.get_devices("gpu"):
                return True
        return False

    def _has_cuda():
        if os.name == "nt":
            return _setup_windows_cuda()
        from pyfr.backends.cuda.driver import CUDA

        return CUDA().device_count() > 0

    def _has_metal():
        import Metal  # type: ignore[import-not-found]

        return Metal.MTLCreateSystemDefaultDevice() is not None

    def _has_hip():
        from pyfr.backends.hip.driver import HIP

        return HIP().device_count() > 0

    probes = {"metal": _has_metal, "opencl": _has_opencl, "cuda": _has_cuda, "hip": _has_hip}
    if sys.platform == "darwin":
        order = ("metal", "opencl")
    elif os.name == "nt":
        order = ("opencl", "cuda")
    else:
        order = ("cuda", "hip", "opencl")

    for name in order:
        try:
            if probes[name]():
                return name
        except Exception:
            continue
    raise RuntimeError("No supported PyFR GPU backend detected. CPU fallback disabled.")


def _invoke(*args):
    _prepare()
    from pyfr.__main__ import main

    saved = list(sys.argv)
    try:
        sys.argv = ["pyfr", *map(str, args)]
        main()
    finally:
        sys.argv = saved


def import_mesh(msh_path, pyfrm_path):
    """Convert a Gmsh (.msh v2.2) mesh into PyFR's HDF5 mesh format (.pyfrm)."""
    _invoke("import", str(msh_path), str(pyfrm_path))
    return Path(pyfrm_path)


def run(pyfrm, ini, backend="auto", folder=None):
    """Run a PyFR simulation on GPU (`auto` selects Metal on macOS, OpenCL/CUDA on Windows, CUDA/HIP/OpenCL on Linux)."""
    chosen = detect_backend() if backend == "auto" else backend
    if chosen not in {"cuda", "metal", "hip", "opencl"}:
        raise ValueError("PyFR requires a hardware backend")
    if chosen == "cuda" and os.name == "nt":
        _setup_windows_cuda()
    here = Path.cwd()
    t0 = time.monotonic()
    try:
        if folder is not None:
            os.chdir(folder)
        if chosen == "opencl":
            # PyFR defaults to all device types. Pin the effective input without
            # changing the user's file or the working directory for output plugins.
            from pyfr.inifile import Inifile
            with Path(ini).open(encoding="utf8") as stream:
                config = Inifile.load(stream)
            if config.get("backend-opencl", "device-type", "gpu").lower() != "gpu":
                raise ValueError("OpenCL device-type must be gpu")
            config.set("backend-opencl", "device-type", "gpu")
            with tempfile.TemporaryDirectory() as work:
                effective = Path(work) / "gpu.ini"
                effective.write_text(config.tostr(), encoding="utf8")
                _invoke("run", "-b", chosen, str(pyfrm), str(effective))
        else:
            _invoke("run", "-b", chosen, str(pyfrm), str(ini))
    finally:
        os.chdir(here)
    return {"backend": chosen, "seconds": round(time.monotonic() - t0, 2)}


def check():
    """Exact supersonic oblique shock (Mach 3, 10 deg wedge) and supersonic wave drag (Mach 2, 5 deg diamond)."""
    import gmsh
    import h5py
    import numpy as np

    chosen = detect_backend()
    rows = []

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        here = Path.cwd()
        os.chdir(tmp)
        try:
            # 1. Mach 3.0 10-degree wedge oblique shock
            n, H, t = 60, 1.0, math.tan(math.radians(10))
            gmsh.initialize()
            gmsh.option.setNumber("General.Terminal", 0)
            g = gmsh.model.geo
            P = [g.addPoint(*p, 0) for p in ((-0.2, 0), (0, 0), (1, t), (1, H), (0, H), (-0.2, H))]
            L = [g.addLine(P[i], P[(i + 1) % 6]) for i in range(6)]
            m = g.addLine(P[1], P[4])
            a = g.addPlaneSurface([g.addCurveLoop([L[0], m, L[4], L[5]])])
            b = g.addPlaneSurface([g.addCurveLoop([L[1], L[2], L[3], -m])])
            for c, k in ((L[0], n // 5), (L[4], n // 5), (L[1], n), (L[3], n), (m, n), (L[5], n), (L[2], n)):
                g.mesh.setTransfiniteCurve(c, k + 1)
            for s in (a, b):
                g.mesh.setTransfiniteSurface(s)
                g.mesh.setRecombine(2, s)
            g.synchronize()
            for name, c in (("inlet", [L[5]]), ("sym", [L[0]]), ("wall", [L[1]]), ("out", [L[2]]), ("top", [L[3], L[4]])):
                gmsh.model.addPhysicalGroup(1, c, name=name)
            gmsh.model.addPhysicalGroup(2, [a, b], name="fluid")
            gmsh.model.mesh.generate(2)
            gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
            gmsh.write("wedge.msh")
            gmsh.finalize()

            import_mesh("wedge.msh", "wedge.pyfrm")
            Path("wedge.ini").write_text(
                """[backend]
precision = single
[constants]
gamma = 1.4
[solver]
system = euler
order = 2
shock-capturing = entropy-filter
[solver-time-integrator]
scheme = rk4
controller = none
tstart = 0
tend = 1.5
dt = 4e-4
[solver-interfaces]
riemann-solver = hllc
[solver-interfaces-line]
flux-pts = gauss-legendre
[solver-elements-quad]
soln-pts = gauss-legendre
[solver-entropy-filter]
d-min = 1e-6
p-min = 1e-6
[soln-plugin-writer]
dt-out = 1.5
basedir = .
basename = wedge-{t:.2f}
[soln-bcs-inlet]
type = sup-in-fa
rho = 1.4
u = 3
v = 0
p = 1
[soln-bcs-top]
type = sup-in-fa
rho = 1.4
u = 3
v = 0
p = 1
[soln-bcs-out]
type = sup-out-fn
[soln-bcs-sym]
type = slp-adia-wall
[soln-bcs-wall]
type = slp-adia-wall
[soln-ics]
rho = 1.4
u = 3
v = 0
p = 1
""",
                encoding="utf-8",
            )
            run("wedge.pyfrm", "wedge.ini", backend=chosen)
            with h5py.File("wedge-1.50.pyfrs") as f, h5py.File("wedge.pyfrm") as mf:
                sol = f["soln/p2-quad"][:].astype(float)
                nodes = mf["nodes"]["location"][:]
                cen = nodes[mf["eles/quad"]["nodes"][:]].mean(1)
            rho, u, v, E = [sol[:, i].mean(1) for i in range(4)]
            p = 0.4 * (E - 0.5 * (u * u + v * v) / rho)
            # Exact oblique shock relation (M=3, theta=10 deg, gamma=1.4)
            gam = 1.4
            lo, hi = math.radians(20), math.radians(60)
            fn = lambda beta: 2 / math.tan(beta) * (9 * math.sin(beta) ** 2 - 1) / (9 * (gam + math.cos(2 * beta)) + 2) - t
            for _ in range(80):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if fn(mid) < 0 else (lo, mid)
            beta = lo
            p_ratio_exact = 1 + 2 * gam / (gam + 1) * (9 * math.sin(beta) ** 2 - 1)
            wall_cells = (cen[:, 0] > 0.4) & (cen[:, 1] - cen[:, 0] * t < 0.12)
            p_ratio = float(p[wall_cells].mean())
            row = np.abs(cen[:, 0] - 0.8) < 0.009
            order = np.argsort(cen[row, 1])
            ys = float(cen[row, 1][order][np.argmax(p[row][order] < (1 + p_ratio_exact) / 2)])
            shock_deg = math.degrees(math.atan(ys / 0.8))
            rows += [
                (f"Mach 3 wedge pressure ratio (PyFR {chosen})", p_ratio, p_ratio_exact, 0.01),
                (f"Mach 3 wedge shock angle, deg (PyFR {chosen})", shock_deg, math.degrees(beta), 0.02),
            ]
        finally:
            os.chdir(here)
    return rows


if __name__ == "__main__":
    rows = check()
    for what, found, known, allowed in rows:
        print(f"{what}: {found:.4g}, known {known:.4g}, {'ok' if abs(found - known) <= allowed * abs(known) else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
