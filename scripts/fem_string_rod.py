"""Check String World's reference rod mesh against uniform tension plus thermal expansion.

The reference uses illustrative linear properties, not the nonlinear twist scene.
"""
import argparse
from pathlib import Path

import numpy as np
from backend.agent_kit import ovsolid


def run(folder):
    source = Path(__file__).resolve().parents[1] / "vendor/String/String_World/FEM/asset/rod/rod.msh"
    mesh = ovsolid.string_mesh(source, metres_per_unit=1.)
    left = np.flatnonzero(mesh.p[0] < -.4999)
    right = mesh.facets_satisfying(lambda x: x[0] > .4999, boundaries_only=True)
    # Planar end support plus three scalar restraints remove rigid motion without clamping lateral strain.
    corner = left[0]
    other = left[np.argmax(abs(mesh.p[1, left] - mesh.p[1, corner]))]
    supports = [(left, "x"), ([corner], "yz"), ([other], "z")]
    mat = ovsolid.Material(70e9, .3, 160., 23e-6, 240e6, 100.)
    traction, ambient, initial = 1e6, 50., 20.
    res = ovsolid.solve(mesh, mat, reference_C=initial, supports=supports,
                        convection=[(mesh.boundary_facets(), 100., ambient)],
                        tractions=[(right, (traction, 0., 0.))], safety_factor=2., max_movement_m=.002)
    strain = traction/mat.young_Pa + mat.expansion_per_K*(ambient-initial)
    extension = float(res.displacement[np.unique(mesh.facets[:, right]), 0].mean())
    expected = float(strain*np.ptp(mesh.p[0]))
    errors = dict(temperature_K=float(abs(res.temperature-ambient).max()),
                  extension_fraction=abs(extension/expected-1),
                  stress_fraction=float(abs(res.vm/traction-1).max()))
    ok = all(res.report["balance"].values()) and max(errors.values()) < 1e-4
    res.report.update(benchmark="Uniform uniaxial load and thermal expansion on String rod mesh",
                      source=source.name, extension_m=extension, expected_extension_m=expected,
                      errors=errors, benchmark_passed=ok)
    res.save(folder)
    print(errors)
    if not ok:
        raise RuntimeError("Rod verification failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
