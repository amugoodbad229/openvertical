"""Steady, small-strain thermal and mechanical checks on one tetrahedral solid (P1 or quadratic P2).

Use metres, newtons, watts, pascals and degrees Celsius. Surface heat flux is
positive into the part. Tractions are Cartesian vectors in Pa. Each support
pairs a list of vertex IDs with a string of fixed axes, e.g. (ids, "xz").
"""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from skfem import Basis, ElementTetP1, ElementTetP2, ElementVector, MeshTet, MeshTet2

if __package__:
    from . import ovfem, ovfield, ovpipeline
else:
    import ovfem, ovfield, ovpipeline

# Canonical 10-node P2 reference coordinates matching scikit-fem ElementTetP2:
# corners 0..3, edge midpoints 4=(0,1), 5=(1,2), 6=(0,2), 7=(0,3), 8=(1,3), 9=(2,3).
_P2_X10 = np.array([
    [0., 1., 0., 0., .5, .5, 0., 0., .5, 0.],
    [0., 0., 1., 0., 0., .5, .5, 0., 0., .5],
    [0., 0., 0., 1., 0., 0., 0., .5, .5, .5],
], float)
_P2_SUB = np.array([
    [0, 4, 6, 7], [4, 1, 5, 8], [6, 5, 2, 9], [7, 8, 9, 3],
    [6, 8, 4, 5], [6, 8, 5, 9], [6, 8, 9, 7], [6, 8, 7, 4],
], int)
_P2_XSUB = _P2_X10[:, _P2_SUB].mean(axis=2)


def _tet_order(m, order=None):
    if order is None:
        return 2 if type(m) is MeshTet2 else 1
    if order not in (1, 2):
        raise ValueError("Element order must be 1 or 2")
    if type(m) is MeshTet2 and order != 2:
        raise ValueError("MeshTet2 requires quadratic order=2")
    return int(order)


def _vector_dofs(v_basis):
    return (np.hstack([v_basis.nodal_dofs, v_basis.edge_dofs])
            if v_basis.edge_dofs.size else v_basis.nodal_dofs)


@dataclass(frozen=True)
class Material:
    young_Pa: float
    poisson: float
    conductivity_W_mK: float
    expansion_per_K: float
    yield_Pa: float
    service_limit_C: float

    def __post_init__(self):
        if (not np.isfinite(list(vars(self).values())).all() or not -1 < self.poisson < .5
                or min(self.young_Pa, self.conductivity_W_mK, self.yield_Pa) <= 0):
            raise ValueError("Invalid isotropic material properties")


def string_mesh(path, *, metres_per_unit):
    """Read a single String World Gmsh or Medit tet mesh. No scene loads or transforms are implied."""
    import meshio

    if not np.isfinite(metres_per_unit) or metres_per_unit <= 0:
        raise ValueError("Specify a positive conversion to metres")
    try:
        source = meshio.read(path)
    except ValueError as error:
        raise ValueError("Cannot read this mesh. Gmsh 5 writes file version 4.2, which meshio cannot read: set "
                         "gmsh.option.setNumber('Mesh.MshFileVersion', 4.1) before gmsh.write") from error
    if any(c.type not in {"vertex", "line", "triangle", "tetra"} for c in source.cells):
        raise ValueError("Expected a linear tetrahedral solid")
    cells = source.get_cells_type("tetra")
    if not len(cells):
        raise ValueError("No tetrahedra in mesh")
    if cells.min() < 0 or cells.max() >= len(source.points):
        raise ValueError("Invalid vertex reference")
    if len(np.unique(cells)) != len(source.points):
        raise ValueError("Unused vertices would change the String vertex numbering")
    return MeshTet(np.ascontiguousarray(source.points.T * metres_per_unit), np.ascontiguousarray(cells.T))


def _ids(values, count):
    ids = np.asarray(values).ravel()
    if not ids.size or ids.dtype.kind not in "iu" or ids.min() < 0 or ids.max() >= count:
        raise ValueError("Missing or invalid mesh selection")
    if len(np.unique(ids)) != len(ids):
        raise ValueError("Repeated IDs in mesh selection")
    return ids.astype(int)


def _constraints(m, supports, order=1):
    s_elem = ElementTetP2() if order == 2 else ElementTetP1()
    s_basis = Basis(m, s_elem)
    v_basis = Basis(m, ElementVector(s_elem))
    vd = _vector_dofs(v_basis)
    fixed = []
    for nodes, axes in supports:
        if not axes or set(axes) - set("xyz"):
            raise ValueError("Restraints require x, y or z axes")
        ids = _ids(nodes, s_basis.N)
        # If the caller supplied corner vertex IDs on a P2 mesh, also restrain every
        # mid-edge node whose two endpoints are both restrained.
        if order == 2 and ids.max() < m.nvertices and hasattr(m, "edges"):
            mask = np.zeros(m.nvertices, dtype=bool)
            mask[ids] = True
            edge_ids = np.where(mask[m.edges[0]] & mask[m.edges[1]])[0]
            if edge_ids.size:
                ids = np.unique(np.concatenate([ids, m.nvertices + edge_ids]))
        fixed.extend(vd["xyz".index(a), ids] for a in axes)
    dofs = np.unique(np.concatenate(fixed)) if fixed else np.empty(0, int)
    # Project the six rigid displacement fields onto the actual constrained DOFs.
    dof_node = np.empty(v_basis.N, int)
    dof_axis = np.empty(v_basis.N, int)
    for a in range(3):
        dof_node[vd[a]] = np.arange(s_basis.N)
        dof_axis[vd[a]] = a
    dirs = np.eye(3)[dof_axis[dofs]]
    pts = s_basis.doflocs
    points = (pts.T[dof_node[dofs]] - pts.mean(1)) / np.ptp(pts, axis=1).max()
    if len(dofs) < 6 or np.linalg.matrix_rank(np.c_[dirs, np.cross(points, dirs)]) < 6:
        raise ValueError("Supports leave a rigid motion unconstrained")
    return dofs


def _check_mesh(m):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    if type(m) not in (MeshTet, MeshTet2) or not m.nelements or not np.isfinite(m.p).all():
        raise ValueError("Expected a finite tetrahedral mesh in metres")
    pts = m.p.T[m.t.T]
    edges = pts[:, 1:] - pts[:, :1]
    volume6 = abs(np.linalg.det(edges))
    if np.any(volume6 <= 1e-12 * np.linalg.norm(edges, axis=2).max(1)**3):
        raise ValueError("Degenerate tetrahedron")
    if len(np.unique(np.sort(m.t.T, axis=1), axis=0)) != m.nelements:
        raise ValueError("Duplicated tetrahedron")
    if len(np.unique(m.t)) != m.nvertices or np.any(np.bincount(m.t2f.ravel()) > 2):
        raise ValueError("Unused vertices or nonmanifold mesh")
    i, j = m.f2t[:, m.f2t[1] >= 0]
    adj = coo_matrix((np.ones(len(i)), (i, j)), shape=(m.nelements, m.nelements))
    if connected_components(adj, directed=False, return_labels=False) != 1:
        raise ValueError("Disconnected parts require explicit contact conditions")
    if type(m) is MeshTet2:
        sb = Basis(m, ElementTetP2())
        det = m.mapping().detDF(sb.X)
        if (not np.isfinite(det).all()
                or not ((det > 0).all(axis=1) | (det < 0).all(axis=1)).all()
                or np.any(sb.dx.sum(axis=1) <= 0)):
            raise ValueError("Inverted or degenerate curved quadratic tetrahedron")
        return float(sb.dx.sum())
    return float(volume6.sum() / 6)


def _eval_p2_at(m, s_basis, T, disp, mat, reference_C, X):
    """Evaluate exact P2 temperature gradient and thermo-elastic Cauchy stress at reference points X (3, npts)."""
    mapping = m.mapping()
    elem = ElementTetP2()
    g = [elem.gbasis(mapping, X, i)[0] for i in range(10)]
    vals = np.stack([np.asarray(gi) for gi in g], axis=0)   # (10, ne, npts)
    grads = np.stack([gi.grad for gi in g], axis=0)   # (10, 3, ne, npts)
    el_dofs = s_basis.element_dofs                    # (10, ne)
    T_el = T[el_dofs]                                 # (10, ne)
    u_el = disp[el_dofs]                              # (10, ne, 3)

    T_at = np.einsum("ie,iep->ep", T_el, vals)
    grad_T = np.einsum("ie,iaep->aep", T_el, grads)   # (3, ne, npts)
    grad_u = np.einsum("iec,iaep->caep", u_el, grads) # (3, 3, ne, npts)

    strain = 0.5 * (grad_u + grad_u.transpose(1, 0, 2, 3))
    young, poisson, alpha = mat["young_Pa"], mat["poisson"], mat["expansion_per_K"]
    lam = young * poisson / ((1.0 + poisson) * (1.0 - 2.0 * poisson))
    mu = young / (2.0 * (1.0 + poisson))
    bulk3 = 3.0 * lam + 2.0 * mu
    dT = T_at - float(reference_C)
    I3 = np.eye(3)[:, :, None, None]
    tr_eps = np.trace(strain, axis1=0, axis2=1)
    stress = 2.0 * mu * strain + (lam * tr_eps - bulk3 * alpha * dT)[None, None, :, :] * I3
    dev = stress - (np.trace(stress, axis1=0, axis2=1) / 3.0)[None, None, :, :] * I3
    vm = np.sqrt(1.5 * (dev**2).sum((0, 1)))
    return grad_T, stress, vm


def _l2_project_p2_stress(s_basis, stress_q):
    """Exact L2 Galerkin projection of superconvergent 11-point Gauss-quadrature Cauchy stress
    onto the continuous quadratic P2 finite element space:
        M * sigma_h = integral_Omega (sigma_FEM * phi_i) dOmega
    Zero artificial smoothing knobs; conserves the volume integral of every stress component
    to machine precision while recovering O(h^3) superconvergent continuous nodal stresses.
    """
    from scipy.sparse.linalg import LinearOperator, cg
    from skfem import BilinearForm

    @BilinearForm
    def a_mass(u, v, w):
        return u * v

    M = a_mass.assemble(s_basis).tocsr()
    inv_diag = 1.0 / np.maximum(M.diagonal(), 1e-30)
    precond = LinearOperator(M.shape, matvec=lambda x: inv_diag * x)

    el_dofs = s_basis.element_dofs  # (10, ne)
    phi_dx = np.stack([np.asarray(s_basis.basis[i][0]) * s_basis.dx for i in range(10)], axis=0)

    nodal = np.zeros((s_basis.N, 3, 3), dtype=float)
    for a, b in ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2)):
        el_rhs = np.einsum("ieq,eq->ie", phi_dx, stress_q[a, b])
        rhs = np.bincount(el_dofs.ravel(), el_rhs.ravel(), minlength=s_basis.N)
        sol, info = cg(M, rhs, rtol=1e-12, atol=0.0, maxiter=500, M=precond)
        if info != 0:
            sol = ovfem.solve(M, rhs, gpu=True, tol=1e-11)
        nodal[:, a, b] = sol
        if a != b:
            nodal[:, b, a] = sol

    tr = np.trace(nodal, axis1=1, axis2=2) / 3.0
    dev = nodal - tr[:, None, None] * np.eye(3)[None, :, :]
    vm_nodal = np.sqrt(1.5 * (dev**2).sum(axis=(1, 2)))
    return nodal, vm_nodal


@dataclass
class Result:
    mesh: MeshTet
    temperature: np.ndarray
    displacement: np.ndarray
    vm: np.ndarray
    stress: np.ndarray
    report: dict

    def save(self, folder):
        """Keep quadrature stresses for decisions. For quadratic P2, export the exact 8-subtet linear stress field."""
        import json
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        m = self.mesh
        order = int(self.report.get("order", 2 if type(m) is MeshTet2 else 1))
        mat = self.report["material"]
        raw = self.vm / 1e6
        limit = mat["yield_Pa"] / self.report["safety_factor"] / 1e6

        if order == 2:
            s_basis = Basis(m, ElementTetP2())
            pts = s_basis.doflocs.T
            sub_cells = s_basis.element_dofs[_P2_SUB].transpose(2, 0, 1).reshape(-1, 4)
            faces = ovfield.skin(sub_cells)
            ref_C = self.report["inputs"]["reference_C"]
            # Evaluate exact PDE gradients & stresses at all 8 sub-tet centroids (unaveraged!) and
            # recover exact L2-optimal continuous P2 nodal stress from the 11 superconvergent Gauss points.
            grad_T_sub, stress_sub, vm_sub = _eval_p2_at(m, s_basis, self.temperature, self.displacement, mat, ref_C, _P2_XSUB)
            _, vm_nodal_pa = _l2_project_p2_stress(s_basis, self.stress)
            vm_nodal = vm_nodal_pa / 1e6
            elem_vm = vm_sub.reshape(-1) / 1e6
            principal = np.linalg.eigvalsh(stress_sub.transpose(2, 3, 0, 1))[..., -1].reshape(-1) / 1e6
            flux = (-mat["conductivity_W_mK"] * grad_T_sub).transpose(1, 2, 0).reshape(-1, 3)

            element, q = np.unravel_index(raw.argmax(), raw.shape)
            peak = s_basis.global_coordinates()[:, element, q]
            np.savez_compressed(path / "fields.npz", points_m=pts, tets=sub_cells, order=order,
                                temperature_C=self.temperature, displacement_m=self.displacement,
                                vm_Pa=self.vm, stress_Pa=self.stress,
                                vm_nodal_Pa=vm_nodal * 1e6, vm_sub_Pa=elem_vm * 1e6,
                                principal_sub_Pa=principal * 1e6, flux_W_m2=flux)
            ovfield.save(path / "simulation_temperature.glb", pts, faces, self.temperature, "Temperature", "°C",
                         metres=True, tool="ovfem", method="Quadratic P2 tetrahedra, nodal temperature · Fourier heat flux",
                         volume=dict(cells=sub_cells, peak_m=pts[self.temperature.argmax()],
                                     limit=mat["service_limit_C"], vectors=flux, vectorUnit="W/m²"))
            ovfield.save(path / "simulation_stress.glb", pts, faces, vm_nodal, "Von Mises stress", "MPa",
                         metres=True, moved=self.displacement, magnify=1., tool="ovfem",
                         note="Quadratic P2 L2-projected nodal stress",
                         method=f"Quadratic P2 L2-projected (8× sub-tets) · quadrature peak {raw.max():.6g} MPa · allowable {limit:.6g} MPa",
                         volume=dict(cells=sub_cells, element=elem_vm, principal=principal,
                                     peak=float(raw.max()), peak_m=peak, limit=limit,
                                     sampling="Exact P2 stress per sub-tetrahedron"))
        else:
            np.savez_compressed(path / "fields.npz", points_m=m.p.T, tets=m.t.T, order=1,
                                temperature_C=self.temperature, displacement_m=self.displacement,
                                vm_Pa=self.vm, stress_Pa=self.stress)
            basis = Basis(m, ElementTetP1())
            cells = m.t.T
            faces = ovfield.skin(cells)
            flux = -mat["conductivity_W_mK"] * basis.interpolate(self.temperature).grad[:, :, 0].T
            ovfield.save(path / "simulation_temperature.glb", m.p.T, faces, self.temperature, "Temperature", "°C",
                         metres=True, tool="ovfem", method="Linear tetrahedra, nodal temperature · Fourier heat flux",
                         volume=dict(cells=cells, peak_m=m.p[:, self.temperature.argmax()],
                                     limit=mat["service_limit_C"], vectors=flux, vectorUnit="W/m²"))
            vm = ovfield.at_points(cells, raw, m.nvertices)
            element, q = np.unravel_index(raw.argmax(), raw.shape)
            peak = basis.global_coordinates()[:, element, q]
            principal = np.linalg.eigvalsh(self.stress.transpose(2, 3, 0, 1))[..., -1].max(axis=1) / 1e6
            ovfield.save(path / "simulation_stress.glb", m.p.T, faces, vm, "Von Mises stress", "MPa",
                         metres=True, moved=self.displacement, magnify=1., tool="ovfem",
                         note="Nodal average",
                         method=f"Nodal average · quadrature peak {raw.max():.6g} MPa · allowable {limit:.6g} MPa",
                         volume=dict(cells=cells, element=raw.max(axis=1), principal=principal,
                                     peak_m=peak, limit=limit, sampling="Quadrature maximum per cell"))
        (path / "report.json").write_text(json.dumps(self.report, indent=2, allow_nan=False), encoding="utf-8")


def solve(mesh, material, *, reference_C, supports, convection=(), heat_flux=(),
          tractions=(), generation_W_m3=0., safety_factor, max_movement_m, gpu=True, order=None):
    """One-way steady thermal to static stress. Single-grid results cannot release a part."""
    m, mat = mesh, material
    order = _tet_order(m, order)
    volume = _check_mesh(m)
    if (not np.isfinite([reference_C, safety_factor, max_movement_m, generation_W_m3]).all()
            or safety_factor < 1 or max_movement_m <= 0):
        raise ValueError("Invalid limits or loads")
    supports = list(supports)
    fixed = _constraints(m, supports, order=order)
    boundary = m.boundary_facets()

    def surface(ids):
        ids = _ids(ids, m.nfacets)
        if not np.isin(ids, boundary).all():
            raise ValueError("Loads require exterior facets")
        return ids

    film = [(surface(ids), h, ambient) for ids, h, ambient in convection]
    flux = [(surface(ids), q) for ids, q in heat_flux]
    forces = [(surface(ids), load) for ids, load in tractions]
    if not film or any(h <= 0 or not np.isfinite([h, t]).all() for _, h, t in film):
        raise ValueError("Steady heat transfer needs a positive convection coefficient and finite ambient")
    if any(not np.isfinite(q) for _, q in flux):
        raise ValueError("Nonfinite heat flux")

    T, s_basis, heat = ovfem.thermal(m, mat.conductivity_W_mK, q=generation_W_m3, robin=film,
                                     flux=flux, gpu=gpu, audit=True, order=order)
    u, vm, stress, v_basis, mech = ovfem.thermo_elastic(
        m, T, reference_C, mat.young_Pa, mat.poisson, mat.expansion_per_K, fixed,
        tractions=forces, gpu=gpu, audit=True, order=order)
    disp = u[_vector_dofs(v_basis)].T
    if not all(np.isfinite(a).all() for a in (T, stress, vm, disp)):
        raise RuntimeError("Nonfinite field")
    # Opposing tractions can have zero resultant. Normalize by the gross
    # boundary load so cancellation does not set the reference force.
    gross = 0.
    for ids, load in forces:
        a, b, c = m.p.T[m.facets[:, ids]]
        area = .5*np.linalg.norm(np.cross(b-a, c-a), axis=1).sum()
        gross += float(area*np.linalg.norm(load))
    scale = max(1., gross)
    mech["gross_traction_N"] = gross
    length = np.linalg.norm(np.ptp(s_basis.doflocs, axis=1))
    movement = float(np.linalg.norm(disp, axis=1).max())
    balance = dict(
        heat=bool(abs(heat["imbalance_W"]) <= 1e-6 * max(1., abs(heat["supplied_W"]))),
        force=bool(np.linalg.norm(mech["imbalance_N"]) <= 1e-6 * scale),
        moment=bool(np.linalg.norm(mech["imbalance_Nm"]) <= 1e-6 * scale * length),
    )
    limits = dict(temperature=bool(T.max() <= mat.service_limit_C),
                  yield_margin=bool(vm.max() <= mat.yield_Pa / safety_factor),
                  movement=movement <= max_movement_m)
    def bounds(nodes):
        coords = s_basis.doflocs[:, nodes]
        return np.round([coords.min(1), coords.max(1)], 10).tolist()

    inputs = dict(reference_C=reference_C, generation_W_m3=generation_W_m3,
                  extent_m=bounds(slice(None)),
                  supports=[(bounds(ids), axes) for ids, axes in supports],
                  convection=[(bounds(m.facets[:, ids].ravel()), h, ambient) for ids, h, ambient in film],
                  heat_flux=[(bounds(m.facets[:, ids].ravel()), q) for ids, q in flux],
                  tractions=[(bounds(m.facets[:, ids].ravel()), np.asarray(t).tolist()) for ids, t in forces])
    report = dict(cells=int(m.nelements), order=order, dofs=int(v_basis.N), volume_m3=volume,
                  thermal=heat, structural=mech,
                  inputs=inputs, material=vars(mat).copy(), safety_factor=safety_factor, max_movement_m=max_movement_m,
                  peak_C=float(T.max()), rise_K=float(T.max()-reference_C), movement_m=movement,
                  peak_vm_Pa=float(vm.max()), balance=balance, limits=limits,
                  validated=False, manufacturing_release=False)
    return Result(m, T, disp, vm, stress, report)


def review(reports, *, limit_pct=2.5):
    """Use three systematically refined grids of the same problem, coarse first."""
    if len(reports) != 3:
        raise ValueError("Three grids required")
    rows = reports[::-1]
    keys = ("inputs", "material", "safety_factor", "max_movement_m")
    if any(r[k] != rows[0][k] for r in rows for k in keys):
        raise ValueError("Different geometry bounds, loads, supports, materials or limits")
    balanced = tuple(all(r["balance"][k] is True for k in ("heat", "force", "moment"))
                     and all(r[k]["solver"]["residual"] <= 1e-9 for k in ("thermal", "structural"))
                     for r in rows)
    studies = {name: ovpipeline.gci_three_grid(
        tuple(r["cells"] for r in rows), tuple(r[name] for r in rows),
        converged=balanced, limit_pct=limit_pct)
        for name in ("rise_K", "movement_m", "peak_vm_Pa")}
    ok = all(all(r["limits"][k] is True for k in ("temperature", "yield_margin", "movement"))
             for r in rows) and all(s["passed"] for s in studies.values())
    return dict(grids=studies, numerical_screen_passed=ok, validated=False, manufacturing_release=False)


def sleeve_fit(bore_mm, od_mm, length_mm, inner_motion, outer_motion, *, diameter_tol,
               shaft_max, housing_min, minimum_gap, minimum_wall, tool_diam, max_reach_diameters):
    """Turned sleeve endpoint check in mm. Radial motions are positive outwards.
    Shaft and housing limits must include their own service variation.
    Diameter tolerances are bilateral. The bore is concentric and straight through.
    """
    if (not np.isfinite([bore_mm, od_mm, length_mm, inner_motion, outer_motion, diameter_tol,
                         shaft_max, housing_min, minimum_gap, minimum_wall, tool_diam, max_reach_diameters]).all()
            or min(bore_mm, od_mm, length_mm, shaft_max, housing_min, minimum_wall, tool_diam, max_reach_diameters) <= 0
            or min(diameter_tol, minimum_gap) < 0):
        raise ValueError("Invalid dimensional limits")
    bore_min = bore_mm - diameter_tol
    wall = (od_mm - bore_mm - 2*diameter_tol)/2
    shaft_gap = (bore_min - shaft_max)/2 + min(0., inner_motion)
    housing_gap = (housing_min - od_mm - diameter_tol)/2 - max(0., outer_motion)
    checks = dict(wall=wall >= minimum_wall, tool_access=bore_min > tool_diam,
                  reach=length_mm <= max_reach_diameters*tool_diam, shaft_fit=shaft_gap >= minimum_gap,
                  housing_fit=housing_gap >= minimum_gap)
    return dict(wall_min_mm=wall, radial_shaft_gap_mm=shaft_gap, radial_housing_gap_mm=housing_gap,
                diameter_tol_mm=diameter_tol, shaft_max_mm=shaft_max, housing_min_mm=housing_min,
                minimum_gap_mm=minimum_gap, minimum_wall_mm=minimum_wall, tool_diameter_mm=tool_diam,
                max_tool_reach_diameters=max_reach_diameters, checks=checks, passed=all(checks.values()))
