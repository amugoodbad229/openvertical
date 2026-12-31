import numpy as np

import ball
import ovdual
import ovmesh3d
import ovrans

CASE = ovrans.Case(mach=0.3, alpha=0.0, reynolds=1e6, area=np.pi * ball.R**2 / 4, model="euler")


def test_false_drag_of_a_ball_falls_with_the_mesh(tmp_path):
    """second order: half the spacing, about a quarter of the error (0.034 and 0.009 measured; 0.056 and 0.014 before the limiter fix)"""
    drag = []
    for h in (0.06, 0.03):
        m = ovmesh3d.prepare(*ball.mesh(h), **ball.SIDES)
        r = ovrans.solve(m, CASE, tmp_path / str(h), steps=800)
        drag.append(np.mean([x["CA"] for x in r["history"][-10:]]))
    print(drag)
    assert abs(drag[0]) < 0.04 and abs(drag[1]) < 0.010 and abs(drag[1]) < 0.4 * abs(drag[0])


def test_a_flow_that_does_not_move_is_not_converged():
    row = dict(CA=0.1, CN=0.2, residual=1e-3, turbulence=[1e-3, 1e-3], mass_imbalance=1e-6, limited_updates=0)
    frozen = ovrans.assess([row] * 60)
    assert not frozen["converged"] and not frozen["settled"]
    assert ovrans.assess([dict(row, residual=1.0)] * 20 + [row] * 40)["settled"]


def test_polyhedra_from_any_mesh_are_solved_too(tmp_path):
    m = ovdual.dual(*ball.mesh(0.06), **ball.SIDES)
    r = ovrans.solve(m, CASE, tmp_path / "dual", steps=500)
    drag = np.mean([x["CA"] for x in r["history"][-10:]])
    print(drag)
    assert abs(drag) < 0.05


def test_a_bad_cell_does_not_end_the_run(tmp_path, monkeypatch):
    """a state that turns impossible is taken back and the run goes on with smaller steps"""
    m = ovmesh3d.prepare(*ball.mesh(0.12), **ball.SIDES)
    step, seen = ovrans.GPU.step, []

    def spoiled(self):
        step(self)
        seen.append(self.cfl_now)
        if len(seen) == 73:
            q = np.empty((self.n, 8))
            self.copy(q, self.q)
            q[5, 0] = np.nan
            self.copy(self.q, q)

    monkeypatch.setattr(ovrans.GPU, "step", spoiled)
    r = ovrans.solve(m, CASE, tmp_path / "spoiled", steps=200, checkpoint=200)
    assert [x["back_to"] for x in r["recoveries"]] == [50] and r["recoveries"][0]["iteration"] == 80
    assert [h["iteration"] for h in r["history"]] == list(range(10, 201, 10))
    assert seen[80] < seen[72] and np.isfinite(r["history"][-1]["CA"])
