"""The solver on the graphics card, against exact answers. Build it first: cargo build --release in solvers/ovfem."""
import unittest

import numpy as np
from scipy.sparse import diags, eye, kron

from backend.agent_kit import ovfem


@unittest.skipUnless(ovfem._gpu_program(), "solvers/ovfem is not built")
class CardTests(unittest.TestCase):
    def test_equations_are_solved_to_double_precision(self):
        n = 24
        line, one = diags([-1.0, 2.0, -1.0], [-1, 0, 1], shape=(n, n)), eye(n)
        matrix = (kron(kron(line, one), one) + kron(kron(one, line), one) + kron(kron(one, one), line)).tocsr()
        known = np.random.default_rng(1).normal(size=n**3)
        got, _ = ovfem.solve_gpu_csr(matrix, matrix @ known)
        self.assertLess(np.abs(got - known).max(), 1e-6)

    def test_heat_through_a_wall_falls_in_a_straight_line(self):
        shape = (8, 8, 33)
        kind, held = np.zeros(shape, np.uint32), np.zeros(shape)
        kind[..., [0, -1]], held[..., -1] = 1, 100
        warm, _ = ovfem.heat3d_gpu(200.0, 2.4e6, 0.0, kind, held, held, 1e-3, 1.0, 3000, steady=True)
        self.assertLess(np.abs(warm - np.arange(33) * 100 / 32).max(), 0.05)
