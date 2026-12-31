import unittest
from unittest.mock import patch

from backend import agents, gpu_dispatcher, hardware


class HardwareTests(unittest.TestCase):
    def test_short_names_cover_all_vendors(self):
        self.assertEqual(hardware.short_cpu("AMD Ryzen 5 5600H with Radeon Graphics"), "Ryzen 5 5600H")
        self.assertEqual(hardware.short_cpu("12th Gen Intel(R) Core(TM) i7-12700H"), "i7-12700H")
        self.assertEqual(hardware.short_cpu("AMD Ryzen 9 7950X 16-Core Processor"), "Ryzen 9 7950X")
        self.assertEqual(hardware.short_cpu("Apple M3 Max"), "Apple M3 Max")

        self.assertEqual(hardware.short_gpu("NVIDIA GeForce RTX 3060 Laptop GPU"), "RTX 3060")
        self.assertEqual(hardware.short_gpu("AMD Radeon(TM) RX 7900 XTX"), "RX 7900 XTX")
        self.assertEqual(hardware.short_gpu("Intel(R) Arc(TM) A770 Graphics"), "Arc A770")
        self.assertEqual(hardware.short_gpu("Apple M3 Max"), "Apple M3 Max")

    def test_moore_threads_is_a_graphics_card(self):
        for text in ("Moore Threads MTT S180", "MTT S80", "0x1ed5", r"PCI\VEN_1ED5&DEV_0200"):
            self.assertEqual(hardware._vendor_from_text(text), "moore")
        with patch("backend.hardware.sys.platform", "win32"):
            self.assertEqual(hardware._backend_for("moore"), "Vulkan / OpenCL")

    def test_primary_gpu_prefers_discrete_amd_or_nvidia_over_igpu(self):
        mixed = [
            {"vendor": "amd", "model": "AMD Radeon(TM) Graphics", "short": "Radeon", "vram_gb": 0.5, "vram_free_gb": 0.4, "discrete": False, "backend": "Vulkan / OpenCL"},
            {"vendor": "nvidia", "model": "NVIDIA GeForce RTX 3060 Laptop GPU", "short": "RTX 3060", "vram_gb": 6.0, "vram_free_gb": 5.5, "discrete": True, "backend": "Vulkan / CUDA"},
        ]
        self.assertEqual(hardware.pick_primary_gpu(mixed)["short"], "RTX 3060")
        amd_only = [
            {"vendor": "amd", "model": "AMD Radeon RX 7900 XTX", "short": "RX 7900 XTX", "vram_gb": 24.0, "vram_free_gb": 22.0, "discrete": True, "backend": "Vulkan / OpenCL"},
        ]
        self.assertEqual(hardware.pick_primary_gpu(amd_only)["short"], "RX 7900 XTX")

    def test_bench_and_gpu_dispatcher_work_for_amd_gpus(self):
        fake = {
            "os": {"system": "win32-x64", "arch": "x64", "name": "Windows 11", "version": "24H2 (26100)", "short": "Windows 11 x64"},
            "cpu": {"model": "AMD Ryzen 9 7950X", "short": "Ryzen 9 7950X", "cores": 16, "threads": 32, "summary": "Ryzen 9 7950X 16c/32t"},
            "gpu": {"vendor": "amd", "model": "AMD Radeon RX 7900 XTX", "short": "RX 7900 XTX", "vram_gb": 24.0, "vram_free_gb": 21.0,
                    "discrete": True, "backend": "Vulkan / OpenCL", "summary": "RX 7900 XTX 24 GB", "found": True},
            "gpus": [],
            "ram": {"bytes": 68_719_476_736, "gib": 64.0, "gb": 64, "short": "64 GB RAM"},
        }
        with patch.object(hardware, "detect", return_value=fake):
            rows = {r["id"]: r for r in agents.bench()}
            self.assertEqual(rows["os"]["detail"], "Windows 11 x64")
            self.assertEqual(rows["cpu"]["detail"], "Ryzen 9 7950X 16c/32t")
            self.assertEqual(rows["gpu"]["detail"], "RX 7900 XTX 24 GB")
            self.assertEqual(rows["ram"]["detail"], "64 GB RAM")
            self.assertIn("AMD Radeon RX 7900 XTX", agents.machine())
            self.assertNotIn("runs on the processor", agents.machine())
            sys_info = gpu_dispatcher.detect_gpu_hardware()
            self.assertEqual(sys_info["gpu_vendor"], "amd")
            self.assertEqual(sys_info["vram_total_gb"], 24.0)
            self.assertEqual(sys_info["precision"], "fp32")

    def test_rounded_ram_handles_igpu_reserved_memory(self):
        self.assertEqual(hardware._rounded_ram_gb(16_487_870_464), 16)
        self.assertEqual(hardware._rounded_ram_gb(17_179_869_184), 16)
        self.assertEqual(hardware._rounded_ram_gb(33_700_000_000), 32)


if __name__ == "__main__":
    unittest.main()
