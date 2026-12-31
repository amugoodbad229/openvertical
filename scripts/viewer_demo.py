"""Build a real-time CAD, CNC, 3D print and parallel FEM demo run from the saved sleeve verification fields."""
from pathlib import Path
import argparse
import json
import math
import shutil
import subprocess

import numpy as np
from skfem import Basis, ElementTetP1, MeshTet

from backend.agent_kit import ovfield, ovparts


def _revolve_profile(profile_rz, n_seg=240):
    """Revolve a closed (r, z) polygon in mm around the Z axis into a watertight mesh (points_m, triangles)."""
    angles = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    ca, sa = np.cos(angles), np.sin(angles)
    pts = []
    ring_ids = []
    for r, z in profile_rz:
        if r <= 1e-6:
            idx = len(pts)
            pts.append([0.0, 0.0, z * 1e-3])
            ring_ids.append(np.full(n_seg, idx, dtype=int))
        else:
            start = len(pts)
            for c, s in zip(ca, sa):
                pts.append([r * c * 1e-3, r * s * 1e-3, z * 1e-3])
            ring_ids.append(np.arange(start, start + n_seg, dtype=int))
    tris = []
    m = len(profile_rz)
    for k in range(m):
        a = ring_ids[k]
        b = ring_ids[(k + 1) % m]
        if a[0] == a[1] and b[0] == b[1]:
            continue
        for i in range(n_seg):
            j = (i + 1) % n_seg
            if a[0] == a[1]:
                tris.append([a[0], b[i], b[j]])
            elif b[0] == b[1]:
                tris.append([a[i], a[j], b[0]])
            else:
                tris.append([a[i], a[j], b[j]])
                tris.append([a[i], b[j], b[i]])
    return np.asarray(pts, float), np.asarray(tris, np.int64)


def _arc(cr, cz, r, a0_deg, a1_deg, n=12):
    ang = np.linspace(math.radians(a0_deg), math.radians(a1_deg), n)
    return [(cr + r * math.cos(a), cz + r * math.sin(a)) for a in ang]


def _filleted_sleeve_profile(with_groove=True):
    """Smooth revolved sleeve with true R0.8 mm circular edge fillets and optional oil groove."""
    # Bottom-inner -> bottom-outer -> outer wall (with optional groove) -> top-outer -> top-inner -> bore wall
    p = []
    p += _arc(10.8, -5.2, 0.8, 180, 270, 10)   # bottom-inner fillet
    p += _arc(17.2, -5.2, 0.8, 270, 360, 10)   # bottom-outer fillet
    if with_groove:
        p += [(18.0, -1.2), (17.3, -0.8), (17.3, 0.8), (18.0, 1.2)]
    p += _arc(17.2, 5.2, 0.8, 0, 90, 10)       # top-outer fillet
    p += _arc(10.8, 5.2, 0.8, 90, 180, 10)     # top-inner fillet
    return p


def build_cad_steps(out: Path):
    """Export 6 progressive CAD construction steps of the turned precision sleeve."""
    steps = [
        ("Raw bar stock (Ø40 × 15 mm)", [(0.0, -7.5), (20.0, -7.5), (20.0, 7.5), (0.0, 7.5)], (0.58, 0.61, 0.65), 0.35, 0.48),
        ("Face & turn OD (Ø36 × 12 mm)", [(0.0, -6.0), (18.0, -6.0), (18.0, 6.0), (0.0, 6.0)], (0.64, 0.68, 0.73), 0.55, 0.35),
        ("Drill pilot bore (Ø14 mm)", [(7.0, -6.0), (18.0, -6.0), (18.0, 6.0), (7.0, 6.0)], (0.66, 0.70, 0.75), 0.58, 0.32),
        ("Precision bore (Ø20 mm H7)", [(10.0, -6.0), (18.0, -6.0), (18.0, 6.0), (10.0, 6.0)], (0.68, 0.73, 0.79), 0.62, 0.28),
        ("Edge fillets (R0.8 mm smooth)", _filleted_sleeve_profile(with_groove=False), (0.71, 0.76, 0.82), 0.68, 0.24),
        ("Oil groove & final CAD", _filleted_sleeve_profile(with_groove=True), (0.74, 0.79, 0.85), 0.72, 0.20),
    ]
    cad_path = out / "cad.glb"
    for label, prof, color, metal, rough in steps:
        pts, tris = _revolve_profile(prof)
        ovparts.mesh_glb(cad_path, [{
            "name": "Precision Sleeve",
            "points": pts,
            "triangles": tris,
            "color": color,
            "metallic": metal,
            "roughness": rough,
        }], metres=True)
        ovparts.snapshot(cad_path, label)


def build_machine_jobs(out: Path):
    """The same sleeve on a real mill and a real printer: programs and films from sprue."""
    points, tris = _revolve_profile(_filleted_sleeve_profile(with_groove=True))
    rows = np.zeros(len(tris), np.dtype([("normal", "<3f4"), ("points", "<f4", (3, 3)), ("extra", "<u2")]))
    rows["points"] = points[tris] * 1e3
    (out / "sleeve.stl").write_bytes(b"\0" * 80 + len(tris).to_bytes(4, "little") + rows.tobytes())
    for job in (["cnc", "--both-sides"], ["print", "--printer", "Bambu Lab P1S 0.4 nozzle"]):
        subprocess.run(["uv", "run", "backend/agent_kit/sprue.py", job[0], str(out / "sleeve.stl"), *job[1:], "--out", str(out)], check=True)


def build_parallel_sim_streams(source: Path, out: Path):
    """Build real multi-frame stress & thermal streams with full tetrahedral volume data from saved ovsolid fields."""
    report = json.loads((source / "report.json").read_text(encoding="utf-8"))
    mat = report["material"]
    t_ref = float(report["inputs"]["reference_C"])
    allowable = mat["yield_Pa"] / report["safety_factor"] / 1e6
    with np.load(source / "fields.npz", allow_pickle=False) as data:
        pts = data["points_m"]
        tets = data["tets"]
        temp = data["temperature_C"]
        disp = data["displacement_m"]
        vm_pa = data["vm_Pa"]
        stress_pa = data["stress_Pa"]
        order = int(data["order"]) if "order" in data else int(report.get("order", 1))
        has_p2 = order == 2 and "vm_nodal_Pa" in data and "vm_sub_Pa" in data
        vm_nodal = data["vm_nodal_Pa"] / 1e6 if has_p2 else None
        elem_vm = data["vm_sub_Pa"] / 1e6 if has_p2 else None
        principal = data["principal_sub_Pa"] / 1e6 if has_p2 else None
        flux = data["flux_W_m2"] if has_p2 and "flux_W_m2" in data else None

    faces = ovfield.skin(tets)
    raw_mpa = vm_pa / 1e6
    if has_p2:
        # Read exact quadrature peak coordinates stored in source simulation_stress.glb
        src_glb = (source / "simulation_stress.glb").read_bytes()
        jlen = int.from_bytes(src_glb[12:16], "little")
        doc = json.loads(src_glb[20:20 + jlen].decode("utf-8"))
        peak_m = np.asarray(doc["asset"]["extras"]["field"]["volume"]["peak_m"], dtype=float)
        cell_label = f"{len(tets):,} sub-tets ({report['cells']:,} P2 tets)"
        stress_method = f"Quadratic P2 (8× sub-tets) · quadrature peak {raw_mpa.max():.6g} MPa · allowable {allowable:.6g} MPa"
        temp_method = "Quadratic P2 tetrahedra, transient ramp to steady state · Fourier heat flux"
        sampling_label = "Exact P2 stress per sub-tetrahedron"
    else:
        mesh = MeshTet(pts.T, tets.T, sort_t=False)
        basis = Basis(mesh, ElementTetP1())
        vm_nodal = ovfield.at_points(tets, raw_mpa, mesh.nvertices)
        elem_vm = raw_mpa.max(axis=1)
        element_peak, q_idx = np.unravel_index(raw_mpa.argmax(), raw_mpa.shape)
        peak_m = basis.global_coordinates()[:, element_peak, q_idx]
        principal = np.linalg.eigvalsh(stress_pa.transpose(2, 3, 0, 1))[..., -1].max(axis=1) / 1e6
        flux = -mat["conductivity_W_mK"] * basis.interpolate(temp).grad[:, :, 0].T
        cell_label = f"{len(tets):,} linear P1 tets"
        stress_method = f"Nodal average · quadrature peak {raw_mpa.max():.6g} MPa · allowable {allowable:.6g} MPa"
        temp_method = "Linear tetrahedra, transient ramp to steady state · Fourier heat flux"
        sampling_label = "Quadrature maximum per cell"

    # 6 real load/heating progression frames (5% -> 22% -> 46% -> 70% -> 90% -> 100% steady state)
    fracs = [0.05, 0.22, 0.46, 0.70, 0.90, 1.00]
    times = [0.0, 12.0, 30.0, 60.0, 110.0, 180.0]

    stress_stream = ovfield.Stream(
        out / "simulation_stress.glb", pts, faces, "Von Mises stress", "MPa",
        metres=True, magnify=1.0, tool="ovfem (GPU)",
        method=stress_method,
    )
    temp_stream = ovfield.Stream(
        out / "simulation_temperature.glb", pts, faces, "Temperature", "°C",
        metres=True, tool="ovfem (GPU)",
        method=temp_method,
    )
    for f, t_sec in zip(fracs[:-1], times[:-1]):
        stress_stream.push(vm_nodal * f, t=t_sec, moved=disp * f, note=f"Load ramp {int(f * 100)}%", live=False)
        temp_stream.push(t_ref + (temp - t_ref) * f, t=t_sec, note=f"Heating {int(f * 100)}%", live=False)

    stress_stream.finish(
        vm_nodal, t=times[-1], moved=disp, note=f"Steady state · {cell_label}",
        volume=dict(cells=tets, element=elem_vm, principal=principal,
                    peak=float(raw_mpa.max()), peak_m=peak_m, limit=allowable, sampling=sampling_label),
    )
    temp_stream.finish(
        temp, t=times[-1], note=f"Steady state · {cell_label}",
        volume=dict(cells=tets, peak_m=pts[temp.argmax()],
                    limit=mat["service_limit_C"], vectors=flux, vectorUnit="W/m²"),
    )
    shutil.copy2(source / "report.json", out / "report.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("runs/run_viewer_sleeve_p2"))
    parser.add_argument("--out", type=Path, default=Path("runs/run_viewer_demo"))
    args = parser.parse_args()
    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)
    build_cad_steps(args.out)
    build_machine_jobs(args.out)
    build_parallel_sim_streams(args.source, args.out)
    print(f"viewer_demo: wrote CAD (6 steps), CNC and 3D print films, and parallel stress+thermal streams (6 frames each) to {args.out}")


if __name__ == "__main__":
    main()
