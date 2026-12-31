"""Reproducible turned sleeve screening example. See envs/fem/pyproject.toml."""
import argparse
import json
from pathlib import Path

import gmsh
import numpy as np
from skfem import MeshTet
from backend.agent_kit import ovsolid

# Hypothetical stock, mating parts and process limits, never supplier allowables.
STOCK = ovsolid.Material(190e9, .3, 16., 16e-6, 200e6, 80.)
RI, RO, LENGTH = .010, .018, .012
T0, H, HEATING, PRESSURE = 20., 500., 20000., 20e6


def cad(path):
    """Millimetre STEP, full part. Check the volume after reading it back."""
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        outer, inner = (occ.addCylinder(0, 0, -LENGTH*500, 0, 0, LENGTH*1000, r*1000)
                        for r in (RO, RI))
        occ.cut([(3, outer)], [(3, inner)])
        occ.synchronize()
        gmsh.write(str(path))
        gmsh.clear()
        bodies = occ.importShapes(str(path))
        occ.synchronize()
        if len(bodies) != 1 or bodies[0][0] != 3:
            raise ValueError("Expected a single STEP solid")
        volume = occ.getMass(*bodies[0]) * 1e-9
        if not np.isclose(volume, np.pi*(RO**2-RI**2)*LENGTH, rtol=1e-7, atol=0):
            raise ValueError("STEP volume mismatch")
        return volume
    finally:
        gmsh.finalize()


def case(n, gpu="force"):
    # Two radial symmetry planes and the axial midplane give one eighth of the part.
    grid = MeshTet.init_tensor(np.linspace(RI, RO, n+1), np.linspace(0, np.pi/2, 3*n+1),
                               np.linspace(0, LENGTH/2, n+1))
    r, theta, z = grid.p
    m = MeshTet(np.array([r*np.cos(theta), r*np.sin(theta), z]), grid.t)
    def nodes(a, value):
        return np.flatnonzero(np.isclose(a, value, atol=1e-12, rtol=0))

    def facets(ids):
        return np.flatnonzero(np.all(np.isin(m.facets, ids), axis=0))

    bore, outer = nodes(r, RI), nodes(r, RO)
    run = ovsolid.solve(m, STOCK, reference_C=T0, safety_factor=2., max_movement_m=.000025,
                        supports=[(nodes(theta, 0), "y"), (nodes(theta, np.pi/2), "x"),
                                  (nodes(z, 0), "z")],
                        convection=[(facets(outer), H, T0)], heat_flux=[(facets(bore), HEATING)],
                        tractions=[(facets(nodes(z, LENGTH/2)), (0., 0., -PRESSURE))], gpu=gpu)
    exact = T0 + HEATING * RI * (1/(RO*H) + np.log(RO/r)/STOCK.conductivity_W_mK)
    radial_delta = np.linalg.norm((m.p.T + run.displacement)[:, :2], axis=1) - r
    run.report.update(
        radial_temperature_error_K=float(abs(run.temperature-exact).max()),
        bore_motion_min_mm=float(1000*radial_delta[bore].min()),
        outer_motion_max_mm=float(1000*radial_delta[outer].max()),
        force_error_fraction=float(abs(run.report["structural"]["reaction_N"][2] /
                                      (PRESSURE*np.pi*(RO**2-RI**2)/4)-1.)),
        full_volume_estimate_m3=8*run.report["volume_m3"])
    return run


def fit(bore_mm, od_mm, length_mm, inner_motion, outer_motion, *, housing_min=36.08):
    return ovsolid.sleeve_fit(
        bore_mm, od_mm, length_mm, inner_motion, outer_motion, diameter_tol=.02,
        shaft_max=19.95, housing_min=housing_min, minimum_gap=.01, minimum_wall=2.,
        tool_diam=12., max_reach_diameters=3.)


def main(root):
    root.mkdir(parents=True, exist_ok=False)
    volume = cad(root / "sleeve.step")
    rows = []
    for n in [3, 6, 12]:
        run = case(n)
        run.save(root / f"grid_{n}")
        rows.append(run.report)
        print(n, {k: run.report[k] for k in ("cells","peak_C","peak_vm_Pa","balance","movement_m")}, flush=True)
    result = ovsolid.review(rows)
    # Bound outer radial motion by total movement and add the fine-grid uncertainty.
    gci = result["grids"]["movement_m"]["gci_fine_pct"]
    motion = 1000*max(r["movement_m"] for r in rows)*(1 + (gci or 0)/100)
    dims = (RI*2000, RO*2000, LENGTH*1000)
    bore_change = min(r["bore_motion_min_mm"] for r in rows)
    limits = fit(*dims, bore_change, motion)
    tight = fit(*dims, bore_change, motion, housing_min=36.05)
    exact_checks = dict(temperature=rows[-1]["radial_temperature_error_K"] <= .1,
                        axial_reaction=rows[-1]["force_error_fraction"] <= .001,
                        mesh_volume=abs(rows[-1]["full_volume_estimate_m3"]/volume-1) <= .001)
    result.update(scope="Illustrative turned sleeve, constant properties, symmetric steady loading. "
                        "Fields cover one eighth. No process qualification or supplier data.",
                  dimensions_mm=dict(bore=RI*2000, outside=RO*2000, length=LENGTH*1000),
                  loading=dict(ambient_C=T0, stress_free_C=T0, convection_W_m2K=H,
                               bore_flux_W_m2=HEATING, axial_compression_Pa=PRESSURE),
                  cad_volume_m3=volume, fit=limits, tight_housing_control=tight,
                  outer_motion_allowance_mm=motion, reference_checks=exact_checks, runs=rows,
                  screening_passed=result["numerical_screen_passed"] and limits["passed"] and all(exact_checks.values()))
    (root/"review.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print("Screening passed", result["screening_passed"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    main(parser.parse_args().output)
