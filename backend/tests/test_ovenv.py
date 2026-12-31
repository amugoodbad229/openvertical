"""Unit tests for backend.agent_kit.ovenv universal physical environment and regime router."""
from __future__ import annotations

import math
import unittest

from backend.agent_kit import ovenv


class OvEnvTests(unittest.TestCase):
    def test_earth_standard_atmosphere_sea_level_and_altitude(self):
        sl = ovenv.earth_sea_level()
        self.assertAlmostEqual(sl.density, 1.2250, places=3)
        self.assertAlmostEqual(sl.speed_of_sound, 340.294, places=2)
        self.assertAlmostEqual(sl.dynamic_viscosity, 1.789e-5, places=7)
        self.assertLess(sl.knudsen(1.0), 1e-6)

        # 11 km tropopause (1976 US Standard Atmosphere: T=216.65 K, p~22632 Pa, rho~0.3639 kg/m^3)
        trop = ovenv.earth_altitude(11000.0)
        self.assertAlmostEqual(trop.temperature, 216.65, delta=0.5)
        self.assertAlmostEqual(trop.pressure, 22632.0, delta=350.0)
        self.assertAlmostEqual(trop.density, 0.3639, delta=0.01)

        # 80 km mesosphere transitions into slip/transitional regime for a 10 cm body
        meso = ovenv.earth_altitude(80000.0)
        self.assertLess(meso.pressure, 5.0)
        reg = meso.assess_regime(length_m=0.1, speed_m_s=1500.0)
        self.assertFalse(reg.continuum_valid)
        self.assertIn(reg.knudsen_regime, ("slip", "transitional", "free_molecular"))

    def test_mars_co2_properties_and_ovrans_case(self):
        mars = ovenv.mars_surface()
        self.assertAlmostEqual(mars.gravity, 3.72076, places=4)
        self.assertAlmostEqual(mars.density, 0.01538, places=4)
        self.assertAlmostEqual(mars.speed_of_sound, 226.2, delta=1.5)
        # On Mars surface, mean free path is ~10 microns -> continuum for 5 cm fin, slip for 0.5 mm sensor
        self.assertTrue(mars.assess_regime(length_m=0.05, speed_m_s=450.0).continuum_valid)
        micro_reg = mars.assess_regime(length_m=5e-4, speed_m_s=10.0)
        self.assertEqual(micro_reg.knudsen_regime, "slip")
        self.assertFalse(micro_reg.continuum_valid)

        case = mars.to_ovrans_case(speed_m_s=450.0, length_m=0.05, area=0.0025, alpha=10.0)
        self.assertAlmostEqual(case.gamma, 1.29, places=6)
        self.assertAlmostEqual(case.prandtl, 0.77, places=6)
        self.assertAlmostEqual(case.sutherland, 222.0, places=6)
        self.assertAlmostEqual(case.temperature, 210.0, places=6)
        self.assertAlmostEqual(case.mach, 450.0 / mars.speed_of_sound, places=6)
        self.assertGreater(case.reynolds, 20000.0)

        # Slip regime rejected unless allow_slip=True
        with self.assertRaisesRegex(ValueError, "SPARTA DSMC"):
            mars.to_ovrans_case(speed_m_s=200.0, length_m=5e-4, area=1e-6)
        slip_case = mars.to_ovrans_case(speed_m_s=200.0, length_m=5e-4, area=1e-6, allow_slip=True)
        self.assertEqual(slip_case.gamma, 1.29)

    def test_moon_and_vacuum_reject_continuum_cfd(self):
        moon = ovenv.moon_surface(sunlit=True)
        self.assertEqual(moon.density, 0.0)
        self.assertEqual(moon.speed_of_sound, 0.0)
        self.assertTrue(math.isinf(moon.knudsen(1.0)))
        reg = moon.assess_regime(length_m=1.0, speed_m_s=100.0)
        self.assertEqual(reg.knudsen_regime, "vacuum")
        self.assertFalse(reg.continuum_valid)
        self.assertTrue(any("SPARTA DSMC" in w for w in reg.warnings))

        with self.assertRaisesRegex(ValueError, "SPARTA DSMC"):
            moon.to_ovrans_case(speed_m_s=100.0, length_m=1.0, area=1.0)

        space = ovenv.deep_space_vacuum()
        self.assertEqual(space.gravity, 0.0)
        self.assertEqual(space.radiation_sink_temp, 2.725)

    def test_titan_and_liquid_water_presets(self):
        titan = ovenv.titan_surface()
        self.assertGreater(titan.density, 5.0)  # ~5.4 kg/m^3 dense cryogenic atmosphere
        self.assertTrue(titan.assess_regime(length_m=0.5, speed_m_s=10.0).continuum_valid)

        sea = ovenv.water(temperature=293.15, depth_m=100.0, salinity_ppt=35.0)
        self.assertAlmostEqual(sea.density, 1024.0, delta=3.0)
        self.assertGreater(sea.pressure, 1.0e6)  # ~1.1 MPa at 100 m depth
        self.assertTrue(sea.assess_regime(length_m=1.0, speed_m_s=5.0).continuum_valid)
        with self.assertRaisesRegex(ValueError, "incompressible liquids"):
            sea.to_ovrans_case(speed_m_s=5.0, length_m=1.0, area=1.0)

    def test_multiphysics_solver_routing_across_environments_and_gpu_vendors(self):
        # Lunar rover mission on AMD GPU: no continuum aero, vacuum thermal radiation, Chrono DEM-Engine ROCm, Genesis Quadrants
        moon_amd = ovenv.recommend_solvers(
            ovenv.moon_surface(sunlit=True),
            ["aero", "thermal", "granular", "robotics", "fsi"],
            length_m=2.0,
            speed_m_s=2.0,
            gpu_vendor="amd",
        )
        self.assertEqual(moon_amd["recommendations"]["aero"]["available_now"], [])
        self.assertTrue(any("SPARTA" in s for s in moon_amd["recommendations"]["aero"]["recommended_oss"]))
        self.assertTrue(any("Elmer" in s for s in moon_amd["recommendations"]["thermal"]["recommended_oss"]))
        self.assertTrue(any("Chrono DEM-Engine" in s for s in moon_amd["recommendations"]["granular"]["recommended_oss"]))
        self.assertTrue(any("Genesis World" in s for s in moon_amd["recommendations"]["robotics"]["recommended_oss"]))
        self.assertFalse(any("Newton" in s for s in moon_amd["recommendations"]["robotics"]["recommended_oss"]))
        self.assertTrue(any("DSMC-preCICE" in s for s in moon_amd["recommendations"]["fsi"]["recommended_oss"]))

        # Earth incompressible vehicle + EM on NVIDIA GPU includes FoamWin, XLB, Newton, Palace
        earth_nv = ovenv.recommend_solvers(
            ovenv.earth_sea_level(),
            ["aero", "robotics", "em", "circuit"],
            length_m=1.0,
            speed_m_s=40.0,
            gpu_vendor="nvidia",
        )
        self.assertTrue(any("ovfoam" in s for s in earth_nv["recommendations"]["aero"]["available_now"]))
        self.assertTrue(any("ovxlb" in s for s in earth_nv["recommendations"]["aero"]["available_now"]))
        self.assertTrue(any("Newton" in s for s in earth_nv["recommendations"]["robotics"]["recommended_oss"]))
        self.assertTrue(any("Palace" in s for s in earth_nv["recommendations"]["em"]["recommended_oss"]))
        self.assertTrue(any("kelvin" in s for s in earth_nv["recommendations"]["circuit"]["available_now"]))

        # Hypersonic reentry triggers real-gas warning + PeleC/SPARTA
        hyp = ovenv.recommend_solvers(
            ovenv.earth_altitude(35000.0),
            ["aero"],
            length_m=2.0,
            speed_m_s=2200.0,
            gpu_vendor="nvidia",
        )
        self.assertEqual(hyp["regime"]["compressibility_regime"], "hypersonic")
        self.assertTrue(any("hypersonic" in w.lower() for w in hyp["regime"]["warnings"]))
        self.assertTrue(any("PeleC" in s for s in hyp["recommendations"]["aero"]["recommended_oss"]))


if __name__ == "__main__":
    unittest.main()
