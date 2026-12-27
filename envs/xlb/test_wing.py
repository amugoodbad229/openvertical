"""Small analytic and fault-injection tests for the wing diagnostics."""

import unittest

import numpy as np
import wing


class FlowChecks(unittest.TestCase):
    def setUp(self):
        self.rho = np.ones((20, 20, 20))
        self.u = np.zeros((3, *self.rho.shape))
        self.u[0] = wing.U
        self.fluid = np.ones_like(self.rho, dtype=bool)
        self.fluid[[0, -1]] = False

    def test_uniform_stream(self):
        row = wing.measure(self.rho, self.u, self.fluid)
        self.assertAlmostEqual(row["inlet_m_s"], wing.SPEED)
        self.assertAlmostEqual(row["flux_in"], row["flux_out"])

    def test_failed_flows_are_rejected(self):
        for index, value in [
            ((0, 0), 0.0),
            ((0, 0), np.nan),
            ((2, 8, 5, 2), np.nan),
            ((1, 2, 2, 2), 0.3),
            ((0, -4), -wing.U),
        ]:
            with self.subTest(index=index, value=value):
                u = self.u.copy()
                u[index] = value
                with self.assertRaises(ValueError):
                    wing.measure(self.rho, u, self.fluid)

    def test_solid_body_rotation(self):
        # u = (-omega*y, omega*x, 0) gives Q = omega^2 everywhere.
        x, y, _ = np.indices(self.rho.shape)
        omega = 0.002
        self.u[0], self.u[1] = -omega * y, omega * x
        q = np.zeros_like(self.rho)
        q[1:-1, 1:-1, 1:-1] = omega**2
        mask = np.zeros_like(q, dtype=np.uint8)
        self.assertLess(wing.check_q(self.u, q, mask), 1e-16)
        with self.assertRaises(AssertionError):
            wing.check_q(self.u, 2 * q, mask)


if __name__ == "__main__":
    unittest.main()
