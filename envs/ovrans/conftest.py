"""OV_TEST_CPU=1 runs these tests on the processor, for machines without a graphics card. The solver itself never does that."""
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "agent_kit"))


def processor(cl, fp64=False):
    for platform in cl.get_platforms():
        try:
            return platform.get_devices(cl.device_type.CPU)[0]
        except (cl.Error, IndexError):  # a Mac in a virtual machine has an OpenCL without any device
            continue
    raise RuntimeError("OpenCL finds no processor here.")


@pytest.fixture(autouse=True)
def _processor(monkeypatch):
    if os.environ.get("OV_TEST_CPU"):
        import ovrans
        monkeypatch.setattr(ovrans, "select_device", processor)
