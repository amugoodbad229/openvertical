"""Manufactured tridiagonal system on two stacks of prisms, including an installed wall."""
import json
import numpy as np
import ovmesh3d
import ovrans


def installed(layers):
    # Split a unit box into six tetrahedra about its body diagonal.
    points = np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],
                       [0,0,1],[1,0,1],[1,1,1],[0,1,1]], float)
    tet = np.array([[0,1,2,6],[0,2,3,6],[0,3,7,6],
                    [0,7,4,6],[0,4,5,6],[0,5,1,6]], np.int32)
    walls = {"plate": [np.array([[0,1,2],[0,2,3]])], "far": [np.array([[4,5,6],[4,6,7]])]}
    for i in range(4):
        a, b = i, (i+1)%4
        walls[str(i)] = [np.array([[a,b,b+4],[a,b+4,a+4]] if i < 2
                                  else [[a,b,a+4],[b,b+4,a+4]])]
    slip = [str(i) for i in range(4)]
    diagnostic = {}
    filled = ovmesh3d.inflate(points, [("tetra", tet)], walls, "plate", .001,
                              growth=1.04, layers=layers, slip_patches=slip, diagnostics=diagnostic)
    mesh = ovmesh3d.prepare(*filled, ["plate"], ["plate"], symmetry=slip)
    assert diagnostic["slip_quads_added"] == 4*layers
    assert abs(mesh["vol"].sum()-1.) < 1e-12
    return mesh


def check(layers=16):
    mesh = installed(layers)
    case = ovrans.Case(.3, 0, 1e5, 1, "sst")
    n = len(mesh["vol"])
    gpu = ovrans.GPU(mesh, case, np.tile(case.free(), (n, 1)))
    links = np.empty((n, 2), np.int32)
    gpu.copy(links, gpu.line_args[0])
    assert np.count_nonzero(links[:, 0] >= 0) == 2*(layers-1)
    assert np.all(links[:6] == -1)
    # Manufacture b=A*u. The initial iterate is zero, so one relaxed
    # line solve must return 0.8*u. Distinct coefficients exercise all components.
    u = np.arange(n*8, dtype=np.float64).reshape(n, 8) / n
    u[:, 7] = 0.
    d = np.array([3.]*5 + [4., 5., 1.])
    rhs = u*d
    off = np.zeros(len(mesh["nb"]), np.float32)
    for i, pair in enumerate(links):
        for side, j in enumerate(pair):
            if j >= 0:
                weight = .75 if side else .5
                off[mesh["ptr"][i]+side] = weight
                rhs[i] -= weight * u[j] * np.array([1.]*5 + [2.,2.,0.])
    gpu.copy(gpu.diag, np.full(n, 3, np.float32))
    gpu.copy(gpu.diag_t, np.tile(np.array([4,5], np.float32), (n,1)))
    gpu.copy(gpu.off, off)
    gpu.copy(gpu.off_t, 2*off)
    gpu.copy(gpu.rhs, rhs)
    gpu.copy(gpu.dx, np.zeros_like(u, dtype=np.float32))
    gpu._run("line_smooth", gpu.ptr, gpu.nb, gpu.off, gpu.off_t, gpu.diag, gpu.diag_t,
             gpu.rhs, *gpu.line_args, gpu.dx, gpu.tmp)
    actual = np.empty_like(u, dtype=np.float32)
    gpu.copy(actual, gpu.tmp)
    np.testing.assert_allclose(actual, .8*u, rtol=1e-6, atol=1e-7)
    return dict(device=gpu.device.name, cells=n, layers=layers,
                max_error=float(np.max(np.abs(actual-.8*u))), validated=False)


if __name__ == "__main__":
    print(json.dumps([check(n) for n in (1, 4, 16, 64)], indent=2))
