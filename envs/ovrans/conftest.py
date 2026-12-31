"""OV_TEST_CPU=1 runs these tests on the processor, for machines without a graphics card. The solver itself never does that."""
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "agent_kit"))


@pytest.fixture(autouse=True)
def _processor(monkeypatch):
    if os.environ.get("OV_TEST_CPU"):
        import ovrans
        monkeypatch.setattr(ovrans, "select_device", lambda cl, fp64=False: next(d for p in cl.get_platforms() for d in p.get_devices(cl.device_type.CPU)))
