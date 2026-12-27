"""Read-only checkpoint diagnostic for an isolated fin with inflated prism layers."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "agent_kit"))
import ovmesh3d
import ovrans


def profiles(mesh, q, mach, layers):
    """Trace each monitored wall triangle to the core via opposite prism faces."""
    ptr, nb, x = mesh["ptr"], mesh["nb"], mesh["x"]
    wall = np.flatnonzero(nb == -3)
    if not len(wall) or layers < 1 or mach <= 0:
        raise ValueError("Need monitored wall triangles, positive Mach and prism layers")
    inward = -mesh["normal"][wall, :3]
    area = mesh["normal"][wall, 3]
    owner = np.searchsorted(ptr, wall, side="right") - 1
    origin = x[owner] + mesh["delta"][wall, :3]

    def dot(v):
        return np.einsum("ij,ij->i", v, inward)

    def stats(values):
        # Weight by original wall area, not by the number of tessellation faces.
        order = np.argsort(values)
        cumulative = np.cumsum(area[order])
        indices = np.searchsorted(cumulative, cumulative[-1] * np.array([0.5, 0.95]))
        p50, p95 = values[order[indices]]
        return {"median": float(p50), "p95": float(p95), "max": float(values.max())}

    cells = owner
    previous = np.full(len(wall), -3, dtype=np.int32)
    wall_velocity = np.zeros_like(inward)
    total_change = np.zeros(len(wall))
    rows = []
    for k in range(layers + 1):
        # ovmesh3d.prepare stores a wedge's two triangular ends first.
        if np.any(cells < 0) or np.any(mesh["corners"][cells] != (6 if k < layers else 4)):
            raise ValueError("Expected each prism column to end in a tetrahedron")
        v = q[cells, 1:4] / q[cells, 0, None] / mach
        tangent = v - inward * dot(v)[:, None]
        jump = np.linalg.norm(tangent - wall_velocity, axis=1)
        total_change += jump
        wall_velocity = tangent
        rows.append({
            "layer": k + 1 if k < layers else "first tetrahedron",
            "normal_distance_chords": stats(dot(x[cells] - origin)),
            "tangential_speed_over_freestream": stats(np.linalg.norm(tangent, axis=1)),
            "tangential_change_over_freestream": stats(jump),
        })
        if k == layers:
            break
        first = ptr[cells]
        a, b = nb[first] == previous, nb[first + 1] == previous
        if not np.all(a ^ b):
            raise ValueError("Ambiguous or disconnected prism column")
        face = first + a.astype(np.int32)
        previous, cells = cells, nb[face]

    # The core centroid may be displaced along the wall. Report that offset
    # so that a change between centres is not mistaken for a normal derivative.
    dx = x[cells] - x[previous]
    lateral = np.linalg.norm(dx - inward * dot(dx)[:, None], axis=1)
    nonzero = total_change > 1e-12
    dominant = nonzero & (jump > 0.5 * total_change)
    return {
        "wall_faces": len(wall),
        "layers": layers,
        "interface_lateral_offset_chords": stats(lateral),
        "interface_majority_of_change_area_pct": float(100 * area[dominant].sum() / area.sum()),
        "zero_change_area_pct": float(100 * area[~nonzero].sum() / area.sum()),
        "stations": rows,
    }


def inspect(archive, folder, layers, first, adaptive):
    report = json.loads((folder / "report.json").read_text())
    name = report["family"]
    if report["scope"] != "isolated" or not name or Path(name).name != name or name == "..":
        raise ValueError("Expected an isolated fin report")
    case = ovrans.Case(**report["case"])
    if case.model == "euler":
        raise ValueError("A no-slip wall is required")
    raw = ovmesh3d.read(archive / (name + "_occ") / "fin.msh")
    data = ovmesh3d.inflate(*raw, "fin", first, layers=layers, adapt_layers=adaptive)
    mesh = ovmesh3d.prepare(*data, walls=["fin"], monitor=["fin"])
    signature = ovrans.fingerprint(mesh, case) + ":" + name
    with np.load(folder / "state.npz", allow_pickle=False) as checkpoint:
        if (signature != report["signature"] or str(checkpoint["sig"]) != signature
                or str(checkpoint["scope"]) != report["scope"]
                or json.loads(str(checkpoint["history"])) != report["history"]):
            raise ValueError("Mesh, kernel, configuration or checkpoint history mismatch")
        q = checkpoint["state"]
    ovrans.pressure_screen(mesh, case, q)
    return {
        "family": name, "signature": signature, "iteration": report["history"][-1]["iteration"],
        "diagnostic_only": True, **profiles(mesh, q, case.mach, layers),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("folder", type=Path, help="Directory containing report.json and state.npz")
    parser.add_argument("--layers", type=int, required=True)
    parser.add_argument("--first", type=float, default=2e-5)
    parser.add_argument("--adapt-layers", action="store_true")
    args = parser.parse_args()
    report = inspect(args.archive, args.folder, args.layers, args.first, args.adapt_layers)
    path = args.folder / "wall_profile.json"
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(path, report["iteration"], report["interface_majority_of_change_area_pct"])
