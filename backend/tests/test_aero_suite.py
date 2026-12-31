"""Unit tests for the standalone `aero` aerodynamic solver facade and CLI."""
from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest.mock import patch

import aero
from aero.suite import REPO_ROOT, SKILLS_DIR, SOLVERS, doctor, solver_env, uv_command


class AeroSuiteTests(unittest.TestCase):
    def test_every_solver_points_to_real_source_env_and_skills(self):
        self.assertGreaterEqual(len(SOLVERS), 9)
        for name, spec in SOLVERS.items():
            self.assertEqual(name, spec.id)
            self.assertTrue(spec.source_path.is_file(), f"Missing source for {name}: {spec.source_path}")
            if spec.project is not None:
                self.assertTrue(
                    (REPO_ROOT / spec.project / "pyproject.toml").is_file(),
                    f"Missing uv project for {name}: {spec.project}",
                )
            for skill in spec.skills:
                self.assertTrue(
                    (SKILLS_DIR / skill / "SKILL.md").is_file(),
                    f"Missing skill {skill} for {name}",
                )

    def test_doctor_and_uv_command_structure(self):
        rep = doctor()
        self.assertEqual(rep["total_count"], len(SOLVERS))
        self.assertGreaterEqual(rep["ready_count"], 4 if rep["solvers"]["ovflow"]["binary_ok"] else 3)  # a fresh checkout has built none yet
        self.assertIn("ovrans", rep["solvers"])
        self.assertIn("ovflow", rep["solvers"])
        self.assertIn("su2", rep["solvers"])
        self.assertNotIn("ovflow_gpu", rep["solvers"])
        self.assertEqual(rep["aliases"]["ovflow_gpu"], "ovflow")
        self.assertIn("ovaero", rep["solvers"])
        # Serializes cleanly to JSON for agent consumption
        json.dumps(rep)

        cmd_ovrans = uv_command("ovrans", ["trial.py"])
        self.assertEqual(cmd_ovrans[:3], ["uv", "run", "--project"])
        self.assertTrue(cmd_ovrans[3].endswith(str(Path("envs") / "ovrans")))
        self.assertEqual(cmd_ovrans[-2:], ["python", "trial.py"])

        env = solver_env("ovflow_gpu")
        self.assertIn("backend", env["PYTHONPATH"])
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(solver_env("ovfoam")["OV_REQUIRE_GPU"], "1")

    def test_native_name_and_legacy_imports(self):
        import importlib
        self.assertIs(aero.ovflow, aero.load("ovflow_gpu"))
        self.assertIs(aero.ovflow.solve_airfoil, aero.ovflow.solve_airfoil_gpu)
        self.assertIs(aero.ovflow.solve_ramp, aero.ovflow.solve_ramp_gpu)
        self.assertIsNot(aero.ovflow, aero.su2)
        self.assertEqual(Path(importlib.import_module("ovflow").__file__), SOLVERS["su2"].source_path)
        self.assertEqual(uv_command("ovflow_gpu", []), uv_command("ovflow", []))

    def test_device_selection_without_hardware(self):
        from types import SimpleNamespace as NS
        from backend.agent_kit.ovrans import select_device
        def device(vendor, memory, fp64=True, kind=4):
            return NS(name=vendor, vendor=vendor, type=kind, double_fp_config=fp64, global_mem_size=memory,
                      host_unified_memory=vendor == "Intel")
        devices = [device("Intel", 32, False), device("CPU", 100, kind=2),
                   device("AMD", 12), device("NVIDIA", 6)]
        cl = NS(device_type=NS(GPU=4), Error=RuntimeError, get_platforms=lambda: [
            NS(get_devices=lambda kind: devices)])
        with patch.dict("os.environ", OV_DEVICE=""):
            self.assertEqual(select_device(cl).name, "NVIDIA")
        with patch.dict("os.environ", OV_DEVICE="amd"):
            self.assertEqual(select_device(cl).name, "AMD")
        with patch.dict("os.environ", OV_DEVICE="Intel"):  # no FP64: good for every run but a double one
            self.assertEqual(select_device(cl).name, "Intel")
            with self.assertRaisesRegex(RuntimeError, "any GPU"):
                select_device(cl, fp64=True)
        for missing in ("cpu", "unknown"):
            with patch.dict("os.environ", OV_DEVICE=missing), self.assertRaises(RuntimeError):
                select_device(cl)
        devices.pop()
        with patch.dict("os.environ", OV_DEVICE=""):  # the graphics in a processor count the RAM as theirs
            self.assertEqual(select_device(cl).name, "AMD")

    def test_no_cpu_fallback(self):
        from backend.agent_kit import ovpyfr
        with self.assertRaisesRegex(ValueError, "hardware"):
            ovpyfr.run("unused", "unused", backend="openmp")
        self.assertEqual(solver_env("ovfoam", {"OV_REQUIRE_GPU": "0"})["OV_REQUIRE_GPU"], "1")
        with patch.dict("os.environ", OV_REQUIRE_GPU="0"):
            with self.assertRaisesRegex(RuntimeError, "CPU fallback disabled"):
                aero.ovfoam.around("unused", "unused", speed=1., area=1., gpu=False, require_gpu=False)

    def test_lazy_load_ovaero_and_examples_exist(self):
        mod = aero.load("ovaero")
        air = mod.state(mach=2.0, total_pressure=256000.0, total_temperature=288.15, length=0.005)
        self.assertAlmostEqual(air["temperature"], 160.083333, places=3)
        examples_dir = REPO_ROOT / "aero" / "examples"
        for filename in ("wing_vlm_gci.py", "airfoil.py", "airfoil_gpu.py", "mesh3d_ovrans.py"):
            self.assertTrue((examples_dir / filename).is_file(), filename)


if __name__ == "__main__":
    unittest.main()
