import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
sys.path.insert(0, str(ROOT / "scripts"))
import ovmesh3d
import ovrans
import ovrans_profiles
import ovrans_shear
from ovrans_ramp import failures, ramp


def test_uniform_prisms():
    ovrans.check()


def test_laminar_traction_under_refinement():
    result = ovrans_shear.check()
    assert result["passed"], result


def test_pressure_dissipation_transports_shear_with_mass(monkeypatch):
    # Use the production OpenCL function on an oblique face. Both owners
    # must agree even with different tangential velocities and turbulence.
    probe = """
    kernel void face_probe(global State *inputs, global State *output){
        int i=get_global_id(0); if(i>=8) return;
        double3 n=(double3)(0.6,0.8,0.);
        State l=inputs[2*(i/2)],r=inputs[2*(i/2)+1];
        output[i]=(i%2)?normal_llf(r,l,-n,3.):normal_llf(l,r,n,3.);
    }
    """
    monkeypatch.setattr(ovrans, "SOURCE", ovrans.SOURCE + probe)
    m = ovrans_shear.column(8)
    normal = np.array([0.6, 0.8, 0])
    q = np.array([
        [1, 0, 0, 1.5, 1.2, 0.1, 1, 0],
        [1, 0, 0, -1.5, 0.6, 0.8, 90, 0],
        [1.2, 0.6, 0.8, 0.5, 1.0, 0.5, 3, 0],
        [0.8, -0.2, 0.3, -0.1, 0.4, 0.2, 12, 0],
        [0.8, 0.2, -0.3, 0.1, 0.4, 0.2, 12, 0],
        [1.2, -0.6, -0.8, -0.5, 1.0, 0.5, 3, 0],
        [1, 0.4, 0.3, 0.2, 1.1, 0.6, 4, 0],
        [1, 0.4, 0.3, 0.2, 1.1, 0.6, 4, 0],
    ], dtype=np.float64)
    gpu = ovrans.GPU(m, ovrans.Case(2, 0, 1e5, 1, "sst", precision="double"), q)
    gpu._run("face_probe", gpu.q, gpu.mon)
    flux = np.empty_like(q)
    gpu.copy(flux, gpu.mon)
    np.testing.assert_allclose(flux[::2], -flux[1::2], atol=1e-13, rtol=1e-13)
    for f, l, r in zip(flux[::2], q[::2], q[1::2]):
        ul, ur = l[1:4] @ normal, r[1:4] @ normal
        mass = (l[0] * ul + r[0] * ur - 3 * (r[0] - l[0])) / 2
        momentum = (l[0] * ul**2 + l[4] + r[0] * ur**2 + r[4]
                    - 3 * (r[0] * ur - l[0] * ul)) / 2 - 1 / 1.4        # fluxes count pressure above the free stream
        donor = l if mass >= 0 else r
        tangent = donor[1:4] - (donor[1:4] @ normal) * normal
        hl = 3.5 * l[4] + 0.5 * l[0] * (l[1:4] @ l[1:4])      # each side carries its own total enthalpy
        hr = 3.5 * r[4] + 0.5 * r[0] * (r[1:4] @ r[1:4])
        energy = (hl * (ul + 3) + hr * (ur - 3)) / 2
        assert f[0] == pytest.approx(mass)
        np.testing.assert_allclose(f[1:4], momentum * normal + mass * tangent, atol=1e-13)
        assert f[4] == pytest.approx(energy)
        np.testing.assert_allclose(f[5:7], mass * donor[5:7], atol=1e-13)


def test_ramp_rejects_pressure_only_success():
    row = dict(n=65, error_pct=0.037, limited=0, converged=True, pressure_review=False)
    assert failures([row]) == []
    assert failures([row | {"limited": 4}, row])
    assert failures([row | {"converged": False, "failed_checks": ["residual"]}])
    assert failures([row | {"pressure_review": True}])
    assert failures([row | {"error_pct": -3}])


def test_viscous_gradient_storage():
    # Compare all three velocity components against a separate face sum.
    m = ramp(5)
    c = ovrans.Case(2, 0, 1e5, 1, "sst")
    q = np.tile(c.free(), (len(m["vol"]), 1))
    x, y, _ = m["x"].T
    q[:, 1:4] = np.column_stack((1 + x**2, y**2, x * y))
    q[:, 4] = 2.5 / 1.4 + 0.5 * np.sum(q[:, 1:4] ** 2, axis=1)
    gpu = ovrans.GPU(m, c, q)
    gpu.evaluate()
    grad = np.empty((len(q), 8, 4), np.float32)
    gpu.copy(grad, gpu.grad)
    i = 12
    faces = slice(*m["ptr"][i : i + 2])
    nb = m["nb"][faces]
    normals = m["normal"][faces]
    delta = q[nb, 1:4] - q[i, 1:4]
    # Both z caps reflect the normal component at a symmetry boundary.
    assert np.all(nb[nb < 0] == -4)
    delta[nb < 0] = [0, 0, -2 * q[i, 3]]
    expected = delta.T @ (normals[:, :3] * normals[:, 3:]) / (2 * m["vol"][i])
    actual = np.vstack((grad[i, 4:6, :3], grad[i, :3, 3]))
    np.testing.assert_allclose(actual, expected, rtol=1e-6, atol=1e-7)
    restored = np.empty_like(q)
    gpu.copy(restored, gpu.q)
    np.testing.assert_allclose(restored, q, rtol=1e-14, atol=0)  # FP32 pairs keep 48 of the 53 bits


def test_card_without_fp64_gives_the_same_flow(monkeypatch, tmp_path):
    m, found = ramp(9), {}
    for fp64 in "10":
        monkeypatch.setenv("OV_FP64", fp64)
        found[fp64] = ovrans.solve(m, ovrans.Case(2.0, 0.0, 165000.0, 1.0, "sst"), tmp_path / fp64, steps=100)
    a, b = found["1"], found["0"]
    assert b["state"] == "FP32 pairs"
    for name in ("CA", "CA_viscous", "residual"):
        assert b["history"][-1][name] == pytest.approx(a["history"][-1][name], rel=1e-3)


@pytest.mark.parametrize("model", ["sst", "sa", "euler", "laminar"])
def test_restart(model, tmp_path):
    m = ramp(5)
    cfg = ovrans.Case(2.0, 0.0, 165000.0, 1.0, model)
    a, b = tmp_path / "full", tmp_path / "split"
    full = ovrans.solve(m, cfg, a, steps=40)
    ovrans.solve(m, cfg, b, steps=20)
    split = ovrans.solve(m, cfg, b, steps=40, resume=True)
    with np.load(a / "state.npz") as x, np.load(b / "state.npz") as y:
        np.testing.assert_array_equal(x["state"], y["state"])
        assert np.ptp(x["state"][:, 0]) > 0.01
    assert full["history"] == split["history"]
    assert not split["assessment"]["converged"]
    with pytest.raises(ValueError, match="inputs changed"):
        ovrans.solve(m, replace(cfg, alpha=2), b, steps=60, resume=True)
    with pytest.raises(FileExistsError):
        ovrans.solve(m, cfg, b, steps=60)


def test_settled_run_is_kept_small_and_can_go_on(tmp_path, monkeypatch):
    m, cfg = ramp(5), ovrans.Case(2.0, 0.0, 165000.0, 1.0, "sa")
    ovrans.solve(m, cfg, tmp_path / "a", steps=20)
    full, whole = np.load(tmp_path / "a/state.npz")["state"], (tmp_path / "a/state.npz").stat().st_size
    with monkeypatch.context() as patch:
        patch.setattr(ovrans, "assess", lambda history: {"converged": False, "settled": True})
        ovrans.solve(m, cfg, tmp_path / "b", steps=20)
    small = np.load(tmp_path / "b/state.npz")["state"]
    assert small.dtype == np.float32 and (tmp_path / "b/state.npz").stat().st_size < whole / 2
    np.testing.assert_allclose(small, full, rtol=1e-7, atol=1e-7)
    a, b = (ovrans.solve(m, cfg, tmp_path / k, steps=40, resume=True)["history"][-1] for k in "ab")
    assert abs(a["CA"] - b["CA"]) < 1e-6 and abs(a["CN"] - b["CN"]) < 1e-6


def test_layers_and_bad_mesh():
    t = np.array([[0, 1, 2]])
    x, e = ovmesh3d.prism_stack([[0, 0], [1, 0], [0, 1]], t, 0.1, 2.0, 2)
    np.testing.assert_allclose(x[::3, 2], [0, 0.1, 0.3])
    with pytest.raises(ValueError, match="face"):
        ovmesh3d.prepare(x, [("wedge", e)], {"far": [t]}, [], [])


def test_prism_interior_fold_with_valid_end_triangles():
    lower = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]])
    upper = lower + [0, 0, 1]
    assert not ovmesh3d._bad_wedges(lower, upper).any()
    # A half-turn leaves both end normals unchanged but collapses mid-height.
    upper[:, :, :2] *= -1
    assert ovmesh3d._bad_wedges(lower, upper).all()


def test_local_layer_growth_preserves_first_layer_and_rejects_impossible_gap():
    from itertools import combinations

    wall = np.array([[1., 1., 1.], [1., -1., -1.], [-1., 1., -1.], [-1., -1., 1.]])
    points = np.vstack([wall, 1.25 * wall])
    original = points.copy()
    tri = np.array(list(combinations(range(4), 3)), np.int32)
    tet = []
    for a, b, c in tri:
        tet.extend([[a, b, c, c+4], [a, b, b+4, c+4], [a, a+4, b+4, c+4]])
    args = (points, [("tetra", np.array(tet))], {"wall": [tri], "far": [tri+4]}, "wall")
    with pytest.raises(ValueError, match="collides"):
        ovmesh3d.inflate(*args, first=0.03, growth=2, layers=3)
    info = {}
    data = ovmesh3d.inflate(*args, first=0.03, growth=2, layers=3,
                            adapt_layers=True, diagnostics=info)
    np.testing.assert_array_equal(points, original)
    np.testing.assert_array_equal(data[0][4:8], original[4:8])
    np.testing.assert_array_equal(data[0][8:12], wall)
    np.testing.assert_allclose(data[0][12:16], wall * (1 + np.sqrt(3) * 0.03))
    assert info["min_core_volume_ratio"] > 0.1
    assert info["adjusted_vertices"] == 4
    assert 1 <= info["min_growth"] <= info["max_growth"] < 2
    mesh = ovmesh3d.prepare(*data, walls=["wall"], monitor=["wall"])
    assert len(mesh["vol"]) == 24
    with pytest.raises(ValueError, match="collides"):
        ovmesh3d.inflate(*args, first=0.1, growth=2, layers=3, adapt_layers=True)


def test_core_relaxation_pins_all_boundaries():
    tet = np.array([[0, 1, 2, 3]])
    p = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
    original = ovmesh3d._tet_jacobian(p, tet)
    p[3, 2] = -0.02
    fixed = p[:3].copy()
    ovmesh3d._relax_core(p, tet, original, {"wall": [np.array([[0, 1, 2]])]})
    np.testing.assert_array_equal(p[:3], fixed)
    assert p[3, 2] == pytest.approx(0.2)


def test_wall_profile_follows_inverted_face_order_and_removes_normal_velocity():
    mesh = {
        "ptr": np.array([0, 2, 4, 5]),
        "nb": np.array([1, -3, 0, 2, 1]),
        "normal": np.tile([0., -1., 0., 1.], (5, 1)),
        "delta": np.tile([0., -0.5, 0., 0.5], (5, 1)),
        "x": np.array([[0., 0.5, 0.], [0., 1.5, 0.], [3., 5., 0.]]),
        "corners": np.array([6, 6, 4]),
    }
    q = np.zeros((3, 8))
    q[:, 0] = [1, 2, 3]
    q[:, 1] = q[:, 0] * [0.2, 0.4, 1.8]
    q[:, 2] = [4, 100, -10]
    profile = ovrans_profiles.profiles(mesh, q, 2, 2)
    assert profile["wall_faces"] == 1
    assert profile["interface_majority_of_change_area_pct"] == pytest.approx(100)
    assert profile["interface_lateral_offset_chords"]["median"] == pytest.approx(3)
    stations = profile["stations"]
    assert stations[-1]["tangential_change_over_freestream"]["median"] == pytest.approx(0.7)
    assert stations[0]["normal_distance_chords"]["median"] == pytest.approx(0.5)
    with pytest.raises(ValueError, match="tetrahedron"):
        ovrans_profiles.profiles(mesh, q, 2, 1)


def test_mesh_transition_and_disconnected_groups():
    m = {
        "ptr": np.array([0, 2, 4, 5]),
        "nb": np.array([-3, 1, 0, 2, 1]),
        "corners": np.array([6, 4, 4]),
        "vol": np.array([0.1, 100.0, 1.0]),
        "group": np.array([0, 1, 1]),
    }
    summary = ovmesh3d.quality(m)
    assert summary["wedge_to_tet_faces"] == summary["interface_tetrahedra"] == 1
    assert summary["largest_jump_cells"] == [0, 1]
    assert summary["tet_to_wedge_volume_ratio"]["median"] == pytest.approx(1000)
    assert summary["cells_without_face_neighbor_in_group"] == 1


def test_pressure_screen_locates_wall_and_rejects_invalid_state():
    m = ramp(5)
    case = ovrans.Case(2, 0, 1e5, 1, "euler")
    q = np.tile(case.free(), (len(m["vol"]), 1))
    q[:, 4] = 2.5 / 1.4 + 0.5 * case.mach**2
    free = ovrans.pressure_screen(m, case, q)
    assert not free["requires_review"]
    assert free["max_total_temperature_over_inlet"] == pytest.approx(1)
    face = np.flatnonzero(m["nb"] == -3)[0]
    i = np.searchsorted(m["ptr"], face, side="right") - 1
    q[i, 4] += 20.0
    original = q.copy()
    screen = ovrans.pressure_screen(m, case, q)
    np.testing.assert_array_equal(q, original)
    assert screen["requires_review"]
    assert screen["peak_wall_cell"] == screen["peak_cell"] == i
    assert screen["cells_above_inlet_total"] == screen["wall_faces_above_inlet_total"] == 1
    assert 0 < screen["high_pressure_wall_area_pct"] < 100
    monitor = np.zeros_like(q)
    monitor[i, 0] = 1
    monitor[i + 1, 0] = -3
    signed = ovrans.pressure_screen(m, case, q, monitor)
    assert signed["high_pressure_signed_CA_share_pct"] == pytest.approx(-50)
    assert signed["high_pressure_signed_CN_share_pct"] is None
    q[i, 4] = 0
    with pytest.raises(FloatingPointError, match="pressure"):
        ovrans.pressure_screen(m, case, q)
    q[i, 0] = -1
    with pytest.raises(FloatingPointError, match="density"):
        ovrans.pressure_screen(m, case, q)


def test_residual_share_uses_squared_imbalance():
    rhs = np.zeros((3, 8))
    rhs[:, 5] = [0, -4, 3]
    screen = ovrans.residual_screen(rhs, np.array([1]))
    assert screen["turbulence_1"]["peak_cell"] == 1
    assert screen["turbulence_1"]["interface_share_pct"] == pytest.approx(64)
    assert screen["turbulence_1"]["rms"] == pytest.approx(5 / np.sqrt(3))
    assert screen["energy"]["interface_share_pct"] is None


def test_drift_gate():
    h = [
        {
            "CA": 0.13,
            "CN": 0.7,
            "mass_imbalance": 0.0,
            "limited_updates": 0,
            "residual": 1.0 if i == 0 else 1e-8,
            "turbulence": [0.0, 0.0],
        }
        for i in range(40)
    ]
    assert ovrans.assess(h)["converged"]
    for row in h[20:]:
        row["CA"] *= 1.01
    assert not ovrans.assess(h)["gates"]["force_drift"]
    assert ovrans.assess(h)["drift_pct_per_100"]["CA"] == pytest.approx(50 / 101)


def test_validation_is_scoped():
    ref = {
        "source": "synthetic fixture",
        "family": "fixture",
        "mach": 2,
        "alpha": 10,
        "reynolds": 1e5,
        "area": 1,
        "CN": (0.7, 0.01),
    }
    reports = [
        {
            "cells": 1000 * 8**i,
            "case": {"mach": 2, "alpha": 10, "reynolds": 1e5, "area": 1},
            "family": "fixture",
            "scope": "installed",
            "signature": f"mesh-{i}",
            "wall_yplus_ok": True,
            "wall_resolved": None,
            "post_update_pressure": {"requires_review": False},
            "assessment": {
                "converged": True,
                "means": {"CN": 0.7 + 0.01 / 2**i, "CA": 0.12 + 0.002 / 2**i},
            },
        }
        for i in range(3)
    ]
    reviews = {r["signature"]: f"profile-{r['cells']}.csv" for r in reports}
    assert not ovrans.verify(reports, ref)["matching_at_this_condition"]
    ok = ovrans.verify(reports, ref, wall_reviews=reviews)
    assert ok["result_scope"] == "single_condition"
    assert ok["validated"] is False
    assert ok["accepted_coefficients"] == []
    assert ok["matching_at_this_condition"] == ["CN"]
    assert ok["comparison"]["CN"]["within_tolerance"]
    assert ok["blockers"] == ["single operating condition cannot establish experimental validation"]
    assert ok["wall_reviews"] == reviews
    both = ovrans.verify(reports, ref | {"CA": (0.12, 0.01)}, wall_reviews=reviews)
    assert both["matching_at_this_condition"] == ["CN", "CA"]
    assert not both["accepted_coefficients"] and not both["validated"]
    miss = ovrans.verify(reports, ref | {"CN": (0.2, 0.01)}, wall_reviews=reviews)
    assert not miss["comparison"]["CN"]["within_tolerance"]
    assert np.isclose(miss["comparison"]["CN"]["tolerance_pct"], 5)                                 # 0.01 of 0.2
    assert not miss["matching_at_this_condition"]
    unreferenced = ovrans.verify(reports, wall_reviews=reviews)
    assert unreferenced["blockers"] == ["no experimental reference"]
    assert not unreferenced["matching_at_this_condition"] and not unreferenced["validated"]
    with pytest.raises(ValueError, match="source"):
        ovrans.verify(reports, ref | {"source": " "}, wall_reviews=reviews)
    two_grids = ovrans.verify(reports[:2], ref, wall_reviews=reviews)
    assert not two_grids["matching_at_this_condition"]
    assert "three distinct grids required" in two_grids["blockers"]
    for change in (
        {"post_update_pressure": {"requires_review": True}},
        {"post_update_pressure": {}},
        {"wall_yplus_ok": False, "wall_resolved": True},
        {"signature": "mesh-1"},
        {"signature": ""},
    ):
        trial = [reports[0] | change, *reports[1:]]
        result = ovrans.verify(trial, ref, wall_reviews=reviews)
        assert result["comparison"]["CN"]["within_tolerance"]
        assert not result["matching_at_this_condition"]
    empty = reviews | {"mesh-0": "   "}
    assert not ovrans.verify(reports, ref, wall_reviews=empty)["matching_at_this_condition"]
    reports[0]["assessment"]["converged"] = False
    assert not ovrans.verify(reports, ref, wall_reviews=reviews)["matching_at_this_condition"]
    for row in reports:
        row["scope"] = "isolated"
    with pytest.raises(ValueError, match="mismatch"):
        ovrans.verify(reports, ref)


def test_commit_retries_sharing_violation(tmp_path, monkeypatch):
    src, dst = tmp_path / "pending", tmp_path / "report"
    src.write_text("new")
    dst.write_text("old")
    replace_file = ovrans.os.replace
    tries = []

    def busy(a, b):
        tries.append(a)
        if len(tries) == 1:
            raise PermissionError("temporary sharing violation")
        replace_file(a, b)

    monkeypatch.setattr(ovrans.os, "replace", busy)
    ovrans._commit(src, dst)
    assert dst.read_text() == "new" and len(tries) == 2
