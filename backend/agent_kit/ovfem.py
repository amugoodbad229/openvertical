"""Finite-element structural, thermal, thermo-mechanical, modal, buckling, and nonlinear mechanics — accelerated on GPU (Rust/wgpu Vulkan/Metal/DX12).

    mesh = ovfem.mesh("part.step", size=3)                                  tetrahedra; size in the units of the file
    u = ovfem.solve(K, f, fixed=dofs, values=start, basis=basis, gpu=True)  auto GPU mixed-precision PCG or direct/AMG
    hertz, shapes = ovfem.modes(K, M, 6, fixed=dofs)                        lowest natural frequencies, SI units
    factors, shapes = ovfem.buckling(K, K_G, 4, fixed=dofs)                 Euler / plate linear buckling load multipliers
    ovfem.von_mises(basis, u, young, poisson)                               element von Mises stress
    T, basis = ovfem.thermal(mesh, k=205.0, q=..., fixed_dofs=..., robin=...)
    T_hist = ovfem.thermal_transient(mesh, k, rho_cp, dt, steps, ...)       3D transient heat transfer (Backward Euler)
    u, vm, stress, basis = ovfem.thermo_elastic(mesh, T, T_ref, E, nu, alpha, fixed_dofs=...)
    T3d = ovfem.heat3d_gpu(k, rho_cp, q, kind, bc_val, t0, dx, dt, steps)   GPU 3D voxel thermal solver (millions of cells)
    ccx = ovfem.calculix(inp_text)                                          CalculiX 2.24 nonlinear plasticity, contact, NLGEOM

Needs scikit-fem, scipy, pyamg, numpy and, for mesh(), gmsh. Native GPU binary: solvers/ovfem (`ovfem.exe`/`ovfem`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np


def _gpu_program() -> str | None:
    if os.environ.get("OPENVERTICAL_NO_GPU") == "1":
        return None
    name = "ovfem.exe" if os.name == "nt" else "ovfem"
    candidates = [
        os.environ.get("OPENVERTICAL_OVFEM"),
        shutil.which("ovfem"),
        Path(__file__).resolve().parents[2] / "solvers" / "ovfem" / "target" / "release" / name,
        Path(__file__).resolve().parents[2] / "bin" / name,
        Path.home() / ".openvertical" / "toolbox" / "ovfem" / name,
        Path(__file__).resolve().with_name(name),
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    return None


def mesh(step, size, refine=(), order=1, auto_control=True, curvature_pts=24):
    """Mesh a STEP solid with automatic CAD feature-aware mesh control.

    - `auto_control=True` (default): automatically detects curved fillets, bolt holes,
      cylinders, tori, and small edges from the STEP B-rep topology and applies smooth
      local Distance/Threshold refinement + curvature sizing + Netgen quality optimization.
    - `refine`: optional extra list of (x, y, z, radius, size) local refinement balls.
    """
    import gmsh
    from skfem import MeshTet, MeshTet2

    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.importShapes(str(step))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.ElementOrder", order)
        gmsh.option.setNumber("Mesh.Optimize", 1)

        field_ids = []
        if auto_control:
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature_pts)
            gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)
            # Detect curved fillets, holes, cylinders, tori, and small edges automatically
            feature_curves = []
            for dim, tag in gmsh.model.getEntities(1):
                ctype = gmsh.model.getType(dim, tag).lower()
                bb = gmsh.model.getBoundingBox(dim, tag)
                diag = float(np.linalg.norm([bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]))
                if ctype != "line" or diag < 2.0 * size:
                    feature_curves.append(tag)
            feature_surfs = []
            for dim, tag in gmsh.model.getEntities(2):
                stype = gmsh.model.getType(dim, tag).lower()
                if stype not in ("plane", ""):
                    feature_surfs.append(tag)

            if feature_curves or feature_surfs:
                fine_local = max(size * 0.28, 1e-6)
                gmsh.option.setNumber("Mesh.MeshSizeMin", min([fine_local] + [r[4] for r in refine]))
                dist_f = gmsh.model.mesh.field.add("Distance")
                if feature_curves:
                    gmsh.model.mesh.field.setNumbers(dist_f, "CurvesList", feature_curves)
                    gmsh.model.mesh.field.setNumber(dist_f, "Sampling", 30)
                if feature_surfs:
                    gmsh.model.mesh.field.setNumbers(dist_f, "SurfacesList", feature_surfs)
                thr = gmsh.model.mesh.field.add("Threshold")
                gmsh.model.mesh.field.setNumber(thr, "InField", dist_f)
                gmsh.model.mesh.field.setNumber(thr, "SizeMin", fine_local)
                gmsh.model.mesh.field.setNumber(thr, "SizeMax", size)
                gmsh.model.mesh.field.setNumber(thr, "DistMin", 0.30 * size)
                gmsh.model.mesh.field.setNumber(thr, "DistMax", 2.0 * size)
                field_ids.append(thr)

        for x, y, z, radius, fine in refine:
            ball = gmsh.model.mesh.field.add("Ball")
            for name, value in dict(XCenter=x, YCenter=y, ZCenter=z, Radius=radius, Thickness=2 * radius, VIn=fine, VOut=size).items():
                gmsh.model.mesh.field.setNumber(ball, name, value)
            field_ids.append(ball)

        if field_ids:
            least = gmsh.model.mesh.field.add("Min")
            gmsh.model.mesh.field.setNumbers(least, "FieldsList", field_ids)
            gmsh.model.mesh.field.setAsBackgroundMesh(least)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        cells = gmsh.model.mesh.getElementsByType(11 if order == 2 else 4)[1].astype(int)
    finally:
        gmsh.finalize()
    if not len(cells):
        raise ValueError(f"{step} has no solid to mesh.")
    place = np.zeros(int(tags.max()) + 1, int)
    place[tags.astype(int)] = np.arange(len(tags))
    used, cells = np.unique(place[cells], return_inverse=True)
    cells = cells.reshape(-1, 10 if order == 2 else 4)
    points = xyz.reshape(-1, 3)[used].T
    return MeshTet2(points, cells[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]].T) if order == 2 else MeshTet(points, cells.T)


def _split(matrix, fixed):
    if isinstance(fixed, np.ndarray):
        idx = fixed.ravel()
    elif hasattr(fixed, "all") and not isinstance(fixed, (list, tuple, set)):
        idx = np.asarray(fixed.all()).ravel()
    else:
        idx = np.asarray(list(fixed) if isinstance(fixed, set) else fixed).ravel()
    free = np.setdiff1d(np.arange(matrix.shape[0]), idx.astype(int) if len(idx) else np.array([], int))
    return free, matrix.tocsr()[free][:, free]


def _factor(matrix):
    from scipy.sparse.linalg import splu

    return splu(matrix.tocsc(), permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True})


def solve_gpu_csr(a_csr, rhs, tol=1e-9, max_iter=6000, max_outer=6):
    """Solve symmetric positive-definite CSR system on ANY GPU (Vulkan/Metal/DX12) with mixed-precision f32 GPU + f64 refinement."""
    exe = _gpu_program()
    if not exe:
        raise FileNotFoundError("Native GPU ovfem binary not found.")
    a = a_csr.tocsr()
    a.sort_indices()
    n = a.shape[0]
    nnz = int(a.nnz)
    b = np.asarray(rhs, dtype=np.float64).reshape(n)
    with tempfile.TemporaryDirectory(prefix="ovfem_cg_") as td:
        td_p = Path(td)
        (td_p / "meta.json").write_text(json.dumps({
            "n": n, "nnz": nnz, "tol": float(tol), "max_iter": int(max_iter), "max_outer": int(max_outer),
        }), encoding="utf-8")
        a.indptr.astype(np.uint32).tofile(td_p / "row_ptr.bin")
        a.indices.astype(np.uint32).tofile(td_p / "col_idx.bin")
        a.data.astype(np.float64).tofile(td_p / "vals.bin")
        b.tofile(td_p / "rhs.bin")
        proc = subprocess.run(
            [exe, "cg", str(td_p)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ovfem GPU cg failed: {(proc.stderr or proc.stdout).strip()[-400:]}")
        stats = json.loads(proc.stdout.strip().splitlines()[-1])
        sol = np.fromfile(td_p / "sol.bin", dtype=np.float64)
        return sol, stats


def solve(matrix, load, fixed=(), values=None, basis=None, gpu=True, tol=1e-9, return_stats=False):
    """Symmetric positive systems: directly when small, otherwise with `basis` of a solid by multigrid that knows its rigid motions, or on the GPU by plain CG.

    Measured on a slender beam, 112,000 unknowns: multigrid 7 s in 31 rounds, plain CG on the GPU 112 s in thousands. `gpu="force"` takes the GPU anyway."""
    free, a = _split(matrix, fixed)
    x = np.zeros(matrix.shape[0]) if values is None else np.array(values, float)
    x[free] = 0
    b = (load - matrix @ x)[free]
    stats = {"backend": "cpu"}
    n = len(free)

    rigid = _rigid(basis) if basis is not None and basis.elem.dim > 1 and basis.doflocs.shape[1] == matrix.shape[0] else None
    near = None if rigid is None else rigid[free]
    # Unknowns that come as whole points, three each, are solved point by point.
    whole = near is not None and basis.elem.dim == 3 and n % 3 == 0 and bool((free[1::3] == free[::3] + 1).all() and (free[2::3] == free[::3] + 2).all())
    want_gpu = (gpu == "force") or (bool(gpu) and n >= 8000 and not whole and _gpu_program() is not None)
    if n == 0:
        return (x, {"backend": "prescribed", "residual": 0.0}) if return_stats else x
    if gpu == "force" and not _gpu_program():
        raise RuntimeError("Native ovfem is unavailable. CPU fallback disabled.")
    solved = False
    if want_gpu and _gpu_program() is not None:
        try:
            sol_g, gstats = solve_gpu_csr(a, b, tol=tol, max_iter=max(12000, n // 2), max_outer=10)
            left_g = np.linalg.norm(b - a @ sol_g) / (np.linalg.norm(b) or 1.0)
            if left_g <= tol and gstats.get("ok", False):
                x[free] = sol_g
                stats = gstats | {"api": gstats.get("backend"), "backend": "gpu"}
                solved = True
            elif gpu == "force":
                raise RuntimeError(f"GPU residual {left_g:.3g} failed tolerance {tol:.3g}. CPU fallback disabled.")
        except Exception:
            if gpu == "force":
                raise

    if not solved:
        if n <= 15000:
            x[free] = _factor(a).solve(b)
            stats = {"backend": "cpu_splu", "n": n}
        else:
            import pyamg

            smooth = ("block_gauss_seidel", {"sweep": "symmetric"})
            how = {"strength": ("symmetric", {"theta": 0.05}), "presmoother": smooth, "postsmoother": smooth} if whole else {}
            solver = pyamg.smoothed_aggregation_solver(a.tobsr((3, 3)) if whole else a, B=near, max_coarse=300, **how)
            x[free] = solver.solve(b, tol=1e-9, maxiter=400, accel="cg")
            stats = {"backend": "cpu_pyamg", "n": n}

    left = np.linalg.norm(b - a @ x[free]) / (np.linalg.norm(b) or 1)
    if not left < 1e-7:
        raise RuntimeError(f"The solver did not converge (residual {left:.1e}). Is the part held against every motion?")
    stats["residual"] = float(left)
    return (x, stats) if return_stats else x


def _rigid(basis):
    """Three shifts and three turns, which cost no energy."""
    where, dim = basis.doflocs, basis.doflocs.shape[0]
    way = np.zeros((dim, basis.N))
    for axis in range(dim):
        way[axis, basis.get_dofs(elements=True).all(f"u^{axis + 1}")] = 1
    if not way.sum():
        return None
    middle = where - where.mean(1, keepdims=True)
    turns = [way[j] * middle[i] - way[i] * middle[j] for i in range(dim) for j in range(i + 1, dim)]
    return np.array([*way, *turns]).T


def modes(stiffness, mass, count=6, fixed=()):
    from scipy.sparse.linalg import LinearOperator, eigsh

    free, k = _split(stiffness, fixed)
    m = mass.tocsr()[free][:, free]
    shift = -1e-6 * k.diagonal().sum() / m.diagonal().sum()
    solver = _factor(k - shift * m)
    square, found = eigsh(k, count, m.tocsc(), sigma=shift, OPinv=LinearOperator(k.shape, solver.solve))
    shapes = np.zeros((stiffness.shape[0], count))
    shapes[free] = found
    return np.sqrt(np.maximum(square, 0)) / (2 * np.pi), shapes


def buckling(stiffness, geom_stiffness, count=4, fixed=()):
    """Linear buckling eigenvalues lambda where (K + lambda * K_G) phi = 0. Returns smallest positive load multipliers and mode shapes."""
    from scipy.sparse.linalg import LinearOperator, eigsh

    free, k = _split(stiffness, fixed)
    kg = (-geom_stiffness).tocsr()[free][:, free]
    solver = _factor(k)
    # Solve (-K_G) phi = mu * K phi -> lambda = 1 / mu (largest mu gives smallest positive buckling load!)
    mu, found = eigsh(kg.tocsc(), count, M=k.tocsc(), which="LA", Minv=LinearOperator(k.shape, solver.solve))
    order = np.argsort(1.0 / np.maximum(mu, 1e-30))
    lam = 1.0 / mu[order]
    shapes = np.zeros((stiffness.shape[0], count))
    shapes[free] = found[:, order]
    return lam, shapes


def von_mises(basis, u, young, poisson):
    grad = basis.interpolate(u).grad
    strain = (grad + grad.transpose(1, 0, 2, 3)) / 2
    lam, mu = young * poisson / (1 + poisson) / (1 - 2 * poisson), young / 2 / (1 + poisson)
    stress = 2 * mu * strain + lam * np.eye(3)[:, :, None, None] * np.trace(strain)
    apart = stress - np.eye(3)[:, :, None, None] * np.trace(stress) / 3
    return np.sqrt(1.5 * (apart**2).sum((0, 1)))


def thermal(msh, k, q=0.0, fixed_dofs=(), fixed_values=None, robin=(), flux=(), gpu=True, *, audit=False, order=None):
    """3D/2D steady FEM heat conduction: -div(k grad T) = q with Dirichlet, Robin convection (facets, h, T_inf), and Neumann flux (facets, q_n)."""
    from skfem import Basis, BilinearForm, FacetBasis, LinearForm, ElementTetP1, ElementTetP2, ElementTriP1, ElementHex1
    from skfem.helpers import dot, grad

    name = type(msh).__name__
    if order == 2 or name == "MeshTet2":
        elem = ElementTetP2()
    else:
        elem = {"MeshTet1": ElementTetP1(), "MeshTri1": ElementTriP1(), "MeshHex1": ElementHex1()}.get(name, ElementTetP1())
    basis = Basis(msh, elem)

    @BilinearForm
    def a_cond(u, v, w):
        kv = k(w.x) if callable(k) else k
        return kv * dot(grad(u), grad(v))

    @LinearForm
    def l_src(v, w):
        qv = q(w.x) if callable(q) else q
        return qv * v

    K = a_cond.assemble(basis)
    f = l_src.assemble(basis)

    supplied = float(f.sum())
    convection = []
    for facets, h_conv, t_inf in robin:
        fb = FacetBasis(msh, elem, facets=facets)
        @BilinearForm
        def a_rob(u, v, w):
            return h_conv * u * v
        @LinearForm
        def l_rob(v, w):
            return h_conv * t_inf * v
        film = a_rob.assemble(fb)
        K = K + film
        f = f + l_rob.assemble(fb)
        if audit:
            convection.append((np.asarray(film.sum(axis=0)).ravel(), t_inf))

    for facets, q_n in flux:
        fb = FacetBasis(msh, elem, facets=facets)
        @LinearForm
        def l_flx(v, w):
            return q_n * v
        inflow = l_flx.assemble(fb)
        supplied += float(inflow.sum())
        f = f + inflow

    T, stats = solve(K, f, fixed=fixed_dofs, values=fixed_values, gpu=gpu, return_stats=True)
    if audit:
        free, _ = _split(K, fixed_dofs)
        residual = K @ T - f
        residual[free] = 0.
        removed = float(sum(weights @ (T - ambient) for weights, ambient in convection))
        boundary = float(residual.sum())
        return T, basis, dict(solver=stats, supplied_W=supplied, convection_W=removed,
                              prescribed_in_W=boundary, imbalance_W=supplied + boundary - removed)
    return T, basis


def thermal_transient(msh, k, rho_cp, dt, steps, t0, fixed_dofs=(), fixed_values=None, q=0.0, robin=(), *, gpu=False, order=None):
    """Backward Euler. Returns times, nodal temperatures and basis. gpu="force" requires native PCG at each step."""
    from skfem import Basis, BilinearForm, FacetBasis, LinearForm, ElementTetP1, ElementTetP2, ElementTriP1, ElementHex1
    from skfem.helpers import dot, grad

    name = type(msh).__name__
    if order == 2 or name == "MeshTet2":
        elem = ElementTetP2()
    else:
        elem = {"MeshTet1": ElementTetP1(), "MeshTri1": ElementTriP1(), "MeshHex1": ElementHex1()}.get(name, ElementTetP1())
    basis = Basis(msh, elem)

    @BilinearForm
    def a_cond(u, v, w):
        return (k(w.x) if callable(k) else k) * dot(grad(u), grad(v))

    @BilinearForm
    def a_mass(u, v, w):
        return (rho_cp(w.x) if callable(rho_cp) else rho_cp) * u * v

    @LinearForm
    def l_src(v, w):
        return (q(w.x) if callable(q) else q) * v

    K = a_cond.assemble(basis)
    M = a_mass.assemble(basis)
    f_base = l_src.assemble(basis)
    for facets, h_conv, t_inf in robin:
        fb = FacetBasis(msh, elem, facets=facets)
        @BilinearForm
        def a_rob(u, v, w):
            return h_conv * u * v
        @LinearForm
        def l_rob(v, w):
            return h_conv * t_inf * v
        K = K + a_rob.assemble(fb)
        f_base = f_base + l_rob.assemble(fb)

    A = M + dt * K
    free, a_free = _split(A, fixed_dofs)
    if not np.isfinite(dt) or dt <= 0 or not isinstance(steps, (int, np.integer)) or steps < 1:
        raise ValueError("Use a positive time increment and step count")
    fac = _factor(a_free) if not gpu and len(free) else None
    T = np.full(basis.N, float(t0)) if np.isscalar(t0) else np.array(t0, float)
    val_vec = np.zeros(basis.N) if fixed_values is None else np.array(fixed_values, float)
    val_vec[free] = 0.0

    hist = [T.copy()]
    times = [0.0]
    for s in range(1, steps + 1):
        rhs = M @ T + dt * f_base
        b = (rhs - A @ val_vec)[free]
        T_next = val_vec.copy()
        if len(free):
            T_next[free] = solve(a_free, b, gpu=gpu) if gpu else fac.solve(b)
        T = T_next
        hist.append(T.copy())
        times.append(s * dt)
    return np.array(times), np.array(hist), basis


def thermo_elastic(msh, T, T_ref, young, poisson, alpha, fixed_dofs=(), body_force=None, gpu=True,
                   *, tractions=(), audit=False, order=None):
    """Coupled 3D linear thermo-elasticity: solves elasticity with thermal strain eps_th = alpha * (T - T_ref) * I.
    Returns displacement u, element von Mises stress (Pa), and Cauchy stress tensor at quadrature points.
    """
    from skfem import Basis, BilinearForm, ElementTetP1, ElementTetP2, ElementVector, LinearForm
    from skfem.helpers import ddot, eye, sym_grad, trace

    lam = young * poisson / ((1.0 + poisson) * (1.0 - 2.0 * poisson))
    mu = young / (2.0 * (1.0 + poisson))
    bulk3 = 3.0 * lam + 2.0 * mu  # E / (1 - 2*nu)

    s_elem = ElementTetP2() if (order == 2 or type(msh).__name__ == "MeshTet2") else ElementTetP1()
    s_basis = Basis(msh, s_elem)
    v_basis = Basis(msh, ElementVector(s_elem))
    dT = np.full(s_basis.N, float(T - T_ref)) if np.isscalar(T) else np.asarray(T, float) - float(T_ref)
    dT_field = s_basis.interpolate(dT)

    @BilinearForm
    def a_elast(u, v, w):
        eu, ev = sym_grad(u), sym_grad(v)
        return 2.0 * mu * ddot(eu, ev) + lam * trace(eu) * trace(ev)

    @LinearForm
    def l_th(v, w):
        ev = sym_grad(v)
        th_term = bulk3 * alpha * w["dT"] * trace(ev)
        if body_force is not None:
            bf = np.asarray(body_force, float)
            return th_term + bf[0] * v[0] + bf[1] * v[1] + bf[2] * v[2]
        return th_term

    K = a_elast.assemble(v_basis)
    f = l_th.assemble(v_basis, dT=dT_field)
    from skfem import FacetBasis
    for facets, traction in tractions:
        load = np.asarray(traction, float)
        if load.shape != (3,) or not np.isfinite(load).all():
            raise ValueError("Traction must contain three finite components in Pa")
        @LinearForm
        def surface(v, w):
            return sum(load[j] * v[j] for j in range(3))
        f += surface.assemble(FacetBasis(msh, v_basis.elem, facets=facets))
    u, stats = solve(K, f, fixed=fixed_dofs, basis=v_basis, gpu=gpu, return_stats=True)

    # True mechanical stress: sigma = C:(eps - eps_th)
    grad_u = v_basis.interpolate(u).grad
    strain = 0.5 * (grad_u + grad_u.transpose(1, 0, 2, 3))
    dT_q = np.asarray(dT_field)
    I3 = np.eye(3)[:, :, None, None]
    stress = 2.0 * mu * strain + (lam * np.trace(strain) - bulk3 * alpha * dT_q)[None, None, :, :] * I3
    dev = stress - (np.trace(stress) / 3.0)[None, None, :, :] * I3
    vm = np.sqrt(1.5 * (dev**2).sum((0, 1)))
    if audit:
        dofs = (np.hstack([v_basis.nodal_dofs, v_basis.edge_dofs])
                if v_basis.edge_dofs.size else v_basis.nodal_dofs)
        free, _ = _split(K, fixed_dofs)
        reactions = K @ u - f
        reactions[free] = 0.
        resultant = f[dofs].sum(axis=1)
        support = reactions[dofs].sum(axis=1)
        net_moment = np.cross(v_basis.doflocs[:, dofs[0]].T, (f + reactions)[dofs].T).sum(axis=0)
        return u, vm, stress, v_basis, dict(
            solver=stats, applied_N=resultant.tolist(), reaction_N=support.tolist(),
            imbalance_N=(resultant + support).tolist(), imbalance_Nm=net_moment.tolist())
    return u, vm, stress, v_basis


def heat3d_gpu(k, rho_cp, q, kind, bc_val, t0, dx, dt, steps, steady=False, omega=1.75, t_amb=25.0):
    """Run native Rust/wgpu GPU 3D heterogeneous thermal solver (`ovfem heat3d`) on (nz, ny, nx) grids."""
    exe = _gpu_program()
    if not exe:
        raise FileNotFoundError("Native GPU ovfem binary not found.")
    t0 = np.asarray(t0, dtype=np.float32)
    nz, ny, nx = t0.shape
    props = np.stack([
        np.broadcast_to(np.asarray(k, np.float32), (nz, ny, nx)),
        np.broadcast_to(np.asarray(rho_cp, np.float32), (nz, ny, nx)),
        np.broadcast_to(np.asarray(q, np.float32), (nz, ny, nx)),
        np.broadcast_to(np.asarray(bc_val, np.float32), (nz, ny, nx)),
    ], axis=-1).astype(np.float32)
    kind_u32 = np.broadcast_to(np.asarray(kind, np.uint32), (nz, ny, nx)).astype(np.uint32)

    with tempfile.TemporaryDirectory(prefix="ovfem_heat_") as td:
        td_p = Path(td)
        (td_p / "meta.json").write_text(json.dumps({
            "nx": int(nx), "ny": int(ny), "nz": int(nz), "dx": float(dx), "dt": float(dt),
            "steps": int(steps), "steady": bool(steady), "omega": float(omega), "t_amb": float(t_amb),
        }), encoding="utf-8")
        props.tofile(td_p / "props.bin")
        kind_u32.tofile(td_p / "kind.bin")
        t0.tofile(td_p / "t0.bin")
        proc = subprocess.run(
            [exe, "heat3d", str(td_p)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ovfem heat3d failed: {(proc.stderr or proc.stdout).strip()[-400:]}")
        stats = json.loads(proc.stdout.strip().splitlines()[-1])
        T = np.fromfile(td_p / "T.bin", dtype=np.float32).reshape(nz, ny, nx)
        return T, stats


def calculix(inp_text: str, timeout: int = 180) -> dict:
    """Run CalculiX 2.24 (`ccx`) on an Abaqus `.inp` deck for nonlinear plasticity, contact, large deflection, or buckling."""
    candidates = [
        os.environ.get("CCX"),
        shutil.which("ccx"),
        str(Path.home() / ".openvertical" / "toolbox" / "calculix" / "env" / "Library" / "bin" / "ccx.exe"),
        str(Path.home() / ".openvertical" / "toolbox" / "calculix" / "env" / "bin" / "ccx"),
    ]
    exe = next((c for c in candidates if c and Path(c).is_file()), None)
    if not exe:
        raise FileNotFoundError("CalculiX (ccx) binary not found.")
    with tempfile.TemporaryDirectory(prefix="ovccx_") as td:
        td_p = Path(td)
        (td_p / "job.inp").write_text(inp_text, encoding="utf-8", newline="\n")
        env = dict(os.environ)
        env["OMP_NUM_THREADS"] = str(max(1, (os.cpu_count() or 4) // 2))
        proc = subprocess.run(
            [exe, "-i", "job"], cwd=td_p, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        dat = (td_p / "job.dat").read_text(encoding="utf-8", errors="replace") if (td_p / "job.dat").is_file() else ""
        frd = (td_p / "job.frd").read_text(encoding="utf-8", errors="replace") if (td_p / "job.frd").is_file() else ""
        if proc.returncode != 0 or "*ERROR" in (proc.stdout + proc.stderr):
            raise RuntimeError(f"CalculiX failed ({proc.returncode}): {(proc.stdout + proc.stderr)[-600:]}")
        return {"stdout": proc.stdout, "dat": dat, "frd": frd}


def save_stress_field(path, msh, basis, u, vm_pa, frames: int = 24, note: str = ""):
    """Write an animated 3D deformed von Mises stress field (MPa) to `.glb` for OpenVertical's WebGPU Simulation Wall."""
    import ovfield

    tets = msh.t[:4].T
    n_verts = basis.nodal_dofs.shape[1]
    pts = msh.p[:, :n_verts].T  # (n_verts, 3) in metres
    tris = ovfield.skin(tets)
    vm_pts_mpa = ovfield.at_points(tets, np.asarray(vm_pa, float) / 1e6, n_verts)
    disp = np.column_stack([u[basis.nodal_dofs[i]] for i in range(3)])
    ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, 2.0 * np.pi, frames, endpoint=False)))
    vals = ramp[:, None] * vm_pts_mpa[None, :]
    moved = ramp[:, None, None] * disp[None, :, :]
    ovfield.save(path, pts, tris, vals, "Von Mises stress", "MPa",
                 times=np.linspace(0.0, 1.0, frames), moved=moved, metres=True,
                 note=note or f"P2 FEM ({basis.N:,} DOFs)")


def save_mode_field(path, msh, basis, shape, freq_hz: float, frames: int = 32, note: str = ""):
    """Write a 32-frame harmonic vibrating 3D modal shape to `.glb` for OpenVertical's WebGPU Simulation Wall."""
    import ovfield

    tets = msh.t[:4].T
    n_verts = basis.nodal_dofs.shape[1]
    pts = msh.p[:, :n_verts].T
    tris = ovfield.skin(tets)
    disp = np.column_stack([shape[basis.nodal_dofs[i]] for i in range(3)])
    dmag = np.linalg.norm(disp, axis=1)
    dmax = float(dmag.max()) or 1.0
    dmag_norm = dmag / dmax
    span = float(np.linalg.norm(pts.max(0) - pts.min(0))) or 1.0
    disp_vis = disp * (0.065 * span / dmax)
    phases = -np.cos(np.linspace(0.0, 2.0 * np.pi, frames, endpoint=False))
    vals = np.abs(phases)[:, None] * dmag_norm[None, :]
    moved = phases[:, None, None] * disp_vis[None, :, :]
    ovfield.save(path, pts, tris, vals, f"Mode shape ({freq_hz:.1f} Hz)", "norm",
                 times=np.linspace(0.0, 1.0 / max(freq_hz, 1e-3), frames), moved=moved, magnify=1.0, metres=True,
                 note=note or f"f = {freq_hz:.2f} Hz ({basis.N:,} DOFs)")


def save_heat3d_field(path, T_frames, dx: float, times=None, note: str = ""):
    """Write an animated 3D octant-cutaway solid temperature block (°C) from `heat3d_gpu` to `.glb` for OpenVertical's WebGPU Wall."""
    import ovfield

    arr = np.asarray(T_frames, dtype=float)
    if arr.ndim == 3:
        arr = arr[None, ...]
    nf, nz, ny, nx = arr.shape
    xs, ys, zs = np.arange(nx) * dx, np.arange(ny) * dx, np.arange(nz) * dx
    cx, cy, cz = nx // 2, ny // 2, max(2, nz // 8)

    # Cut out the FRONT-RIGHT octant (x >= cx, y <= cy, z >= cz) — in glTF Y-up (-y -> +Z front camera!),
    # this opens the cutaway STRAIGHT TOWARD the default camera, exposing the glowing hot CPU die core!
    faces_spec = [
        # Full exterior back (y=max), left (x=0), bottom (z=0)
        (ovfield.sheet(xs, ys[-1], zs), lambda f: arr[f, :, -1, :].T.ravel()),
        (ovfield.sheet(xs[0], ys, zs), lambda f: arr[f, :, :, 0].T.ravel()),
        (ovfield.sheet(xs, ys, zs[0]), lambda f: arr[f, 0, :, :].T.ravel()),
        # Partial exterior front (y=0) and right (x=max) around the open cutaway
        (ovfield.sheet(xs[:cx + 1], ys[0], zs), lambda f: arr[f, :, 0, :cx + 1].T.ravel()),
        (ovfield.sheet(xs[-1], ys[cy:], zs), lambda f: arr[f, :, cy:, -1].T.ravel()),
        (ovfield.sheet(xs[cx:], ys[0], zs[:cz + 1]), lambda f: arr[f, :cz + 1, 0, cx:].T.ravel()),
        (ovfield.sheet(xs[-1], ys[:cy + 1], zs[:cz + 1]), lambda f: arr[f, :cz + 1, :cy + 1, -1].T.ravel()),
        # L-shaped top face (z=max)
        (ovfield.sheet(xs[:cx + 1], ys, zs[-1]), lambda f: arr[f, -1, :, :cx + 1].T.ravel()),
        (ovfield.sheet(xs[cx:], ys[cy:], zs[-1]), lambda f: arr[f, -1, cy:, cx:].T.ravel()),
        # Interior cutaway faces facing straight toward the camera (+X, -Y, +Z), exposing the hot yellow core!
        (ovfield.sheet(xs[cx], ys[:cy + 1], zs[cz:]), lambda f: arr[f, cz:, :cy + 1, cx].T.ravel()),
        (ovfield.sheet(xs[cx:], ys[cy], zs[cz:]), lambda f: arr[f, cz:, cy, cx:].T.ravel()),
        (ovfield.sheet(xs[cx:], ys[:cy + 1], zs[cz]), lambda f: arr[f, cz, :cy + 1, cx:].T.ravel()),
    ]
    pts_list, tris_list = [], []
    offset = 0
    for (p, t), _ in faces_spec:
        pts_list.append(p)
        tris_list.append(t + offset)
        offset += len(p)
    pts = np.vstack(pts_list)
    tris = np.vstack(tris_list)
    vals = np.empty((nf, len(pts)), dtype=float)
    for f in range(nf):
        vals[f] = np.concatenate([fn(f) for _, fn in faces_spec])
    t_arr = np.arange(nf, dtype=float) if times is None else np.asarray(times, float)
    ovfield.save(path, pts, tris, vals, "Temperature", "°C",
                 times=t_arr, metres=True,
                 note=note or f"{nx}×{ny}×{nz} GPU 3D heat ({arr.min():.1f}–{arr.max():.1f} °C)")
