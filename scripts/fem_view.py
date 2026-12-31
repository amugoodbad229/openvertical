"""Republish a saved ovsolid study for Viewer without modifying its evidence or rerunning FEM."""
from pathlib import Path
import argparse
import json

import numpy as np
from skfem import MeshTet
from backend.agent_kit.ovsolid import Result


def publish(source, output):
    report = json.loads((source / "report.json").read_text(encoding="utf-8"))
    with np.load(source / "fields.npz", allow_pickle=False) as data:
        mesh = MeshTet(data["points_m"].T, data["tets"].T, sort_t=False)
        result = Result(mesh, data["temperature_C"], data["displacement_m"],
                        data["vm_Pa"], data["stress_Pa"], report)
        if (mesh.nelements != report["cells"]
                or not np.isclose(result.vm.max(), report["peak_vm_Pa"], rtol=1e-10)
                or not np.isclose(result.temperature.max(), report["peak_C"], rtol=1e-10)):
            raise ValueError("Report and fields disagree")
        output.mkdir(parents=True, exist_ok=False)
        result.save(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    publish(args.source, args.output)
