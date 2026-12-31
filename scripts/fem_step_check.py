"""Independent mesh check for the sleeve example. Uses the full exported solid."""
import argparse
import json
from pathlib import Path

import numpy as np
from backend.agent_kit import ovfem, ovsolid
from scripts.fem_sleeve import STOCK, RI, RO, LENGTH, T0, H, HEATING, PRESSURE


def check(root):
    review = json.loads((root / "review.json").read_text())
    m = ovfem.mesh(root / "sleeve.step", size=3.).scaled(.001)
    r = np.linalg.norm(m.p[:2], axis=0)
    z = m.p[2]

    def faces(values, target):
        return np.flatnonzero(np.all(np.abs(values[m.facets] - target) < 1e-8, axis=0))

    bottom = faces(z, -LENGTH/2)
    top = faces(z, LENGTH/2)
    if sum(len(f) for f in [bottom, top, faces(r, RI), faces(r, RO)]) != len(m.boundary_facets()):
        raise ValueError("Unclassified STEP surfaces")
    # Six independent constraints remove only rigid motion under balanced end loads.
    ids = np.unique(m.facets[:, bottom])
    a, b, c = (ids[np.argmin(np.linalg.norm(m.p[:2, ids].T - p, axis=1))]
               for p in ((RO, 0), (-RO, 0), (0, RO)))
    res = ovsolid.solve(m, STOCK, reference_C=T0, safety_factor=2., max_movement_m=.000025,
                        supports=[([a], "xyz"), ([b], "yz"), ([c], "z")],
                        convection=[(faces(r, RO), H, T0)], heat_flux=[(faces(r, RI), HEATING)],
                        tractions=[(top, (0., 0., -PRESSURE)), (bottom, (0., 0., PRESSURE))])
    row = res.report
    exact = T0 + HEATING * RI * (1/(RO*H) + np.log(RO/r)/STOCK.conductivity_W_mK)
    fine = review["runs"][-1]
    errors = dict(volume_fraction=abs(row["volume_m3"]/review["cad_volume_m3"]-1),
                  radial_temperature_K=float(abs(res.temperature-exact).max()),
                  peak_stress_fraction=abs(row["peak_vm_Pa"]/fine["peak_vm_Pa"]-1),
                  heat_input_fraction=abs(row["thermal"]["supplied_W"]/(2*np.pi*RI*LENGTH*HEATING)-1))
    passed = (errors["volume_fraction"] < .001 and errors["heat_input_fraction"] < .001
              and errors["radial_temperature_K"] < .1 and errors["peak_stress_fraction"] < .025
              and all(row["balance"].values()))
    row.update(scope="Full STEP remesh, balanced pressure on both ends. Different displacement datum.",
               differences=errors, independent_mesh_passed=passed)
    res.save(root / "step_check")
    print(errors, row["balance"], row["structural"])
    if not passed:
        raise RuntimeError("Independent STEP mesh check failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    check(parser.parse_args().folder)
