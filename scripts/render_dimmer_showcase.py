"""Render top-class Bob GPU studio views (Assembled, Exploded, Knolling, PCB) of OpenVertical's real Desk Press Dimmer."""
from __future__ import annotations

import argparse
import math
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend" / "agent_kit")]
import ovbob  # noqa: E402

DEFAULT_RUN = Path.home() / ".openvertical" / "runs" / "cc900d9707d8499883cc26573b1e4595"


def _same_key(name: str) -> str:
    return re.sub(r"\s+\d+$", "", name).strip()


def _collect_units(scene: trimesh.Scene):
    """Group GLB geometry nodes into the 26 physical assemblies/parts matching OpenVertical's viewer."""
    units = []
    # Top-level boards stay intact as one unit each; Case and pad expands to its 24 physical parts.
    unit_roots: list[tuple[str, str]] = []
    for top in scene.graph.transforms.children.get(scene.graph.base_frame, []):
        if top == "Case and pad":
            for wrapper in scene.graph.transforms.children.get(top, []):
                for part in scene.graph.transforms.children.get(wrapper, []):
                    unit_roots.append((part, part))
        else:
            unit_roots.append((top, top))

    def descendants(node: str) -> list[str]:
        out = [node]
        for child in scene.graph.transforms.children.get(node, []):
            out.extend(descendants(child))
        return out

    geom_nodes = set(scene.graph.nodes_geometry)
    for key, label in unit_roots:
        nodes = [n for n in descendants(key) if n in geom_nodes]
        if not nodes:
            continue
        mins, maxs = [], []
        for n in nodes:
            T, gname = scene.graph[n]
            g = scene.geometry[gname]
            verts = trimesh.transformations.transform_points(g.vertices, T)
            mins.append(verts.min(axis=0))
            maxs.append(verts.max(axis=0))
        bmin = np.min(mins, axis=0)
        bmax = np.max(maxs, axis=0)
        units.append(
            {
                "key": key,
                "label": label,
                "same": _same_key(label),
                "nodes": nodes,
                "min": bmin.tolist(),
                "max": bmax.tolist(),
            }
        )
    return units


def _size(u):
    return [u["max"][i] - u["min"][i] for i in range(3)]


def _middle(u):
    return [(u["min"][i] + u["max"][i]) / 2.0 for i in range(3)]


STILL = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def teardown_apart(units, gap_scale: float = 1.0):
    """Mechanically ordered vertical disassembly (Y-up GLB) preserving real fastener/sub-assembly hierarchy."""
    if not units:
        return []
    # Explicit physical assembly order for the Desk Press Dimmer so every sub-assembly & fastener
    # sits on the exact side it assembles from (feet below base, inserts in base bosses, foam/plate
    # above pad board, board screws above main PCB, lid above everything, lid screws on top).
    dimmer_shifts_mm = {
        "Rubber foot": -14.0,
        "Case base (PETG)": 0.0,
        "Threaded insert M3": 11.0,
        "Pad cable, 4 wires": 25.0,
        "Main board": 40.0,
        "Pad board": 42.0,
        "Board screw M2.5x6": 62.0,
        "Silicone foam": 52.0,
        "Pad plate (nickel-plated brass)": 68.0,
        "Case lid (PETG)": 88.0,
        "Lid screw M3x8": 110.0,
    }
    if all(u["same"] in dimmer_shifts_mm for u in units):
        out = []
        for u in units:
            dy = (dimmer_shifts_mm[u["same"]] / 1000.0) * gap_scale
            m = _middle(u)
            out.append({"at": [m[0], m[1] + dy, m[2]], "turn": STILL})
        return out

    # Generic fallback matching ui/src/lib/teardown.ts `apart()`
    area = lambda u: _size(u)[0] * _size(u)[2]
    most = max(area(u) for u in units)
    low = [u["min"][1] for u in units]
    high = [u["max"][1] for u in units]
    across = max(max(_size(u)[0], _size(u)[2]) for u in units)
    tall = max(high) - min(low)
    gap = max(across * 0.12, tall * 0.18) * gap_scale
    near = tall * 0.02
    wide = [area(u) > most * 0.35 for u in units]
    order = sorted(range(len(units)), key=lambda i: (low[i] if wide[i] else high[i], -1 if wide[i] else 1))
    base = next((i for i in order if wide[i]), order[0])
    shift = [0.0] * len(units)
    over = lambda a, b: all(units[a]["min"][k] < units[b]["max"][k] and units[b]["min"][k] < units[a]["max"][k] for k in (0, 2))
    done = [base]
    below = sorted([i for i in range(len(units)) if i != base and high[i] <= low[base] + near], key=lambda i: -high[i])
    for i in below:
        cands = [low[d] + shift[d] - gap - high[i] for d in done if d == base or over(i, d)]
        shift[i] = min([0.0, *cands])
        done.append(i)
    for i in order:
        if i in done:
            continue
        alike = [j for j in order if j not in done and units[j]["same"] == units[i]["same"] and abs(low[j] - low[i]) < near]
        cands = [
            high[d] + shift[d] + gap - low[j]
            for j in alike
            for d in done
            if d not in below and (d == base or over(j, d))
        ]
        rise = max([0.0, *cands])
        for j in alike:
            shift[j] = rise
            done.append(j)
    return [{"at": [_middle(u)[0], _middle(u)[1] + shift[i], _middle(u)[2]], "turn": STILL} for i, u in enumerate(units)]


def teardown_flat(units, wide_aspect: float = 1.65):
    """Exact port of ui/src/lib/teardown.ts `flat()` (knolling / laid-out bench view)."""
    lying = []
    for i, u in enumerate(units):
        s = _size(u)
        up = int(np.argmin(s))
        if up == 0:
            turn = [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
            w, h, d = s[1], s[0], s[2]
        elif up == 2:
            turn = [[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]]
            w, h, d = s[0], s[2], s[1]
        else:
            turn = [row[:] for row in STILL]
            w, h, d = s[0], s[1], s[2]
        if up != 1 and w > d * 1.02:
            turn = [[col[2], col[1], -col[0]] for col in turn]
            w, d = d, w
        lying.append({"i": i, "w": w, "h": h, "d": d, "turn": turn})

    across = math.sqrt(sum(l["w"] * l["d"] for l in lying))
    gap = across * 0.085
    groups: dict[str, list] = {}
    for l in lying:
        groups.setdefault(units[l["i"]]["same"], []).append(l)

    blocks = []
    for parts in groups.values():
        w = max(p["w"] for p in parts)
        d = max(p["d"] for p in parts)
        between = gap * 0.45
        columns = 2 if len(parts) == 4 else max(1, min(len(parts), round(math.sqrt((len(parts) * d) / max(w, 1e-9)))))
        rows_n = math.ceil(len(parts) / columns)
        blocks.append(
            {
                "parts": parts,
                "w": w,
                "d": d,
                "between": between,
                "columns": columns,
                "wide": columns * w + (columns - 1) * between,
                "deep": rows_n * d + (rows_n - 1) * between,
            }
        )
    blocks.sort(key=lambda b: (-b["deep"], -b["wide"]))
    total = sum((b["wide"] + gap) * (b["deep"] + gap) for b in blocks)
    line = max(blocks[0]["wide"] if blocks else 0.0, math.sqrt(total * wide_aspect) * 1.05)

    rows = []
    left = list(blocks)
    while left:
        row = {"deep": left[0]["deep"], "wide": -gap, "columns": []}
        n = 0
        while n < len(left):
            if row["columns"] and row["wide"] + gap + left[n]["wide"] > line:
                n += 1
                continue
            first = left.pop(n)
            col = {"wide": first["wide"], "deep": first["deep"], "blocks": [first]}
            m = n
            while m < len(left):
                cand = left[m]
                if (
                    col["deep"] + gap + cand["deep"] <= row["deep"] * 1.001
                    and cand["wide"] <= col["wide"] * 1.25 + gap
                    and row["wide"] + gap + max(col["wide"], cand["wide"]) <= line
                ):
                    nxt = left.pop(m)
                    col["deep"] += gap + nxt["deep"]
                    col["wide"] = max(col["wide"], nxt["wide"])
                    col["blocks"].append(nxt)
                else:
                    m += 1
            row["columns"].append(col)
            row["wide"] += gap + col["wide"]
        rows.append(row)

    out = [None] * len(units)
    deep_total = sum(r["deep"] + gap for r in rows) - gap
    z = -deep_total / 2.0
    for row in rows:
        x = -row["wide"] / 2.0
        for col in row["columns"]:
            top = z + (row["deep"] - col["deep"]) / 2.0
            for b in col["blocks"]:
                inner = b["columns"] * (b["w"] + b["between"]) - b["between"]
                for idx, p in enumerate(b["parts"]):
                    c = idx % b["columns"]
                    r = idx // b["columns"]
                    out[p["i"]] = {
                        "at": [
                            x + (col["wide"] - inner) / 2.0 + c * (b["w"] + b["between"]) + b["w"] / 2.0,
                            p["h"] / 2.0,
                            top + r * (b["d"] + b["between"]) + b["d"] / 2.0,
                        ],
                        "turn": p["turn"],
                    }
                top += b["deep"] + gap
            x += col["wide"] + gap
        z += row["deep"] + gap
    return out


def _pose_matrix(u, pose):
    """Build 4x4 homogeneous world delta matrix moving unit from original center to pose."""
    c = np.array(_middle(u), dtype=float)
    at = np.array(pose["at"], dtype=float)
    # In teardown.ts, turn holds the COLUMNS of the rotation matrix.
    R = np.array(pose["turn"], dtype=float).T
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = at - R @ c
    return M


def _export_posed_glb(src_scene: trimesh.Scene, units, poses, out_glb: Path):
    """Export a clean GLB with every unit transformed by its teardown pose, preserving materials."""
    out = trimesh.Scene()
    for u, pose in zip(units, poses):
        M_delta = _pose_matrix(u, pose)
        for n in u["nodes"]:
            T_orig, gname = src_scene.graph[n]
            g = src_scene.geometry[gname]
            out.add_geometry(g, node_name=n, geom_name=f"{gname}__{n}", transform=M_delta @ T_orig)
    out.export(str(out_glb))


def _render_bob_studio(
    glb_path: Path,
    out_png: Path,
    *,
    size=(1920, 1080),
    spp=128,
    elevation_deg=28.0,
    azimuth_deg=-38.0,
    fov=30.0,
    zoom=1.0,
    look_z_bias=0.0,
    ground_color=(0.19, 0.20, 0.22),
    ground_roughness=0.45,
    ortho=False,
):
    info = ovbob.inspect(glb_path)
    lo, hi = ovbob._overall_bbox(info)
    cx = 0.5 * (lo[0] + hi[0])
    cy = 0.5 * (lo[1] + hi[1])
    cz = 0.5 * (lo[2] + hi[2]) + look_z_bias * (hi[2] - lo[2])
    dx, dy, dz = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    aspect = size[0] / size[1]
    elev = math.radians(elevation_deg)
    az = math.radians(azimuth_deg)

    # Project bounding box extents onto camera screen axes for tight, balanced framing.
    cam_dir = np.array([math.cos(elev) * math.cos(az), math.cos(elev) * math.sin(az), math.sin(elev)])
    up_world = np.array([0.0, 0.0, 1.0])
    if abs(np.dot(cam_dir, up_world)) > 0.995:
        up_world = np.array([0.0, 1.0, 0.0])
    right = np.cross(up_world, cam_dir)
    right /= np.linalg.norm(right)
    up_cam = np.cross(cam_dir, right)
    ext = np.array([dx, dy, dz])
    proj_w = float(np.sum(np.abs(right) * ext))
    proj_h = float(np.sum(np.abs(up_cam) * ext))
    proj_d = float(np.sum(np.abs(cam_dir) * ext))

    half_vfov = math.radians(fov * 0.5)
    half_hfov = math.atan(math.tan(half_vfov) * aspect)
    dist_h = (0.5 * proj_h / 0.78) / math.tan(half_vfov)
    dist_w = (0.5 * proj_w / 0.80) / math.tan(half_hfov)
    dist = (max(dist_h, dist_w) + 0.35 * proj_d) / zoom

    cam_x = cx + dist * cam_dir[0]
    cam_y = cy + dist * cam_dir[1]
    cam_z = cz + dist * cam_dir[2]
    span = max(dx, dy, dz, 1e-4)

    # Clean 3-point industrial-design lighting on dark graphite matte studio sweep.
    key_x = cx + dist * 1.15 * math.cos(az + 0.72)
    key_y = cy + dist * 1.15 * math.sin(az + 0.72)
    key_z = cz + dist * 1.15
    fill_x = cx + dist * 1.35 * math.cos(az - 0.95)
    fill_y = cy + dist * 1.35 * math.sin(az - 0.95)
    fill_z = cz + dist * 0.65
    rim_x = cx - dist * 1.10 * math.cos(az)
    rim_y = cy - dist * 1.10 * math.sin(az)
    rim_z = cz + dist * 0.95

    script = "\n".join(
        [
            f'load("{ovbob._pipe_path(glb_path)}", parts=true)',
            f"ground(color=({ground_color[0]:.4f}, {ground_color[1]:.4f}, {ground_color[2]:.4f}), roughness={ground_roughness:.2f})",
            'world(top=(0.19, 0.21, 0.25), horizon=(0.12, 0.13, 0.15), bottom=(0.06, 0.065, 0.075), strength=1.10)',
            f'light("area", at=({key_x:.6g}, {key_y:.6g}, {key_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={20.0 * dist * dist:.6g}, size={span * 1.55:.6g}, color=(1.0, 0.985, 0.96))',
            f'light("area", at=({fill_x:.6g}, {fill_y:.6g}, {fill_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={17.5 * dist * dist:.6g}, size={span * 2.1:.6g}, color=(0.88, 0.93, 1.0))',
            f'light("area", at=({rim_x:.6g}, {rim_y:.6g}, {rim_z:.6g}), look=({cx:.6g}, {cy:.6g}, {cz:.6g}), power={16.0 * dist * dist:.6g}, size={span * 1.3:.6g}, color=(0.94, 0.96, 1.0))',
            f"camera(({cam_x:.6g}, {cam_y:.6g}, {cam_z:.6g}), ({cx:.6g}, {cy:.6g}, {cz:.6g}), fov={fov:.1f}{', ortho=true' if ortho else ''})",
            f'render(size=({size[0]}, {size[1]}), spp={spp}, bounces=8, denoise=true, tonemap="agx", ground=true, exposure=0.14)',
        ]
    ) + "\n"

    out_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ovbob_studio_") as td:
        pipe = Path(td) / "studio.pipe"
        pipe.write_text(script, encoding="utf-8")
        ovbob._run(["render", "--out", str(out_png.resolve()), str(pipe)], prefer_gpu=True)
    print(f"RENDERED {out_png} ({out_png.stat().st_size:,} B)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "media" / "readme")
    parser.add_argument("--spp", type=int, default=128)
    parser.add_argument("--explode-frames", type=int, default=0, help="Optional animated explode frames for launch film")
    parser.add_argument("--explode-dir", type=Path, default=None)
    args = parser.parse_args()

    asm_path = args.run / "assembly.glb"
    pcb_path = args.run / "pcb.glb"
    scene = trimesh.load(str(asm_path))
    units = _collect_units(scene)
    print(f"Loaded {len(units)} physical parts from {asm_path}")

    p_together = [{"at": _middle(u), "turn": STILL} for u in units]
    p_apart = teardown_apart(units, gap_scale=1.0)
    p_flat = teardown_flat(units, wide_aspect=2.75)

    with tempfile.TemporaryDirectory(prefix="dimmer_glbs_") as td:
        tdir = Path(td)
        if args.explode_frames > 0 and args.explode_dir is not None:
            args.explode_dir.mkdir(parents=True, exist_ok=True)
            # Precompute exact start (assembled) and end (exploded) bounding boxes for a jitter-free cinema crane move
            glb_start = tdir / "_start.glb"
            glb_end = tdir / "_end.glb"
            _export_posed_glb(scene, units, p_together, glb_start)
            _export_posed_glb(scene, units, p_apart, glb_end)
            lo0, hi0 = ovbob._overall_bbox(ovbob.inspect(glb_start))
            lo1, hi1 = ovbob._overall_bbox(ovbob.inspect(glb_end))
            c0 = np.array([(lo0[k] + hi0[k]) * 0.5 for k in range(3)])
            c1 = np.array([(lo1[k] + hi1[k]) * 0.5 for k in range(3)])
            # Bias exploded target slightly downward in world Z so stack sits cleanly ABOVE bottom video captions
            c1[2] -= 0.012
            span0 = max(hi0[0] - lo0[0], hi0[1] - lo0[1], hi0[2] - lo0[2])
            span1 = max(hi1[0] - lo1[0], hi1[1] - lo1[1], hi1[2] - lo1[2])
            d0 = 0.175  # hero framing on assembled dimmer with clean breathing room
            d1 = 0.415  # full unclipped framing on 26-part exploded stack + bottom caption headroom
            for idx in range(args.explode_frames):
                u_t = idx / max(args.explode_frames - 1, 1)
                e = u_t * u_t * u_t * (u_t * (6 * u_t - 15) + 10)
                poses = [
                    {
                        "at": [
                            p_together[i]["at"][k] + (p_apart[i]["at"][k] - p_together[i]["at"][k]) * e
                            for k in range(3)
                        ],
                        "turn": STILL,
                    }
                    for i in range(len(units))
                ]
                glb_f = tdir / f"exp_{idx:03d}.glb"
                _export_posed_glb(scene, units, poses, glb_f)
                c = c0 + (c1 - c0) * e
                dist = d0 + (d1 - d0) * e
                span = span0 + (span1 - span0) * e
                az = math.radians(-38.0 + 10.0 * e)
                el = math.radians(27.0 - 7.0 * e)
                cam_x = c[0] + dist * math.cos(el) * math.cos(az)
                cam_y = c[1] + dist * math.cos(el) * math.sin(az)
                cam_z = c[2] + dist * math.sin(el)
                key_x = c[0] + dist * 1.15 * math.cos(az + 0.72)
                key_y = c[1] + dist * 1.15 * math.sin(az + 0.72)
                key_z = c[2] + dist * 1.15
                fill_x = c[0] + dist * 1.35 * math.cos(az - 0.95)
                fill_y = c[1] + dist * 1.35 * math.sin(az - 0.95)
                fill_z = c[2] + dist * 0.65
                rim_x = c[0] - dist * 1.10 * math.cos(az)
                rim_y = c[1] - dist * 1.10 * math.sin(az)
                rim_z = c[2] + dist * 0.95
                script = "\n".join(
                    [
                        f'load("{ovbob._pipe_path(glb_f)}", parts=true)',
                        "ground(color=(0.155, 0.165, 0.185), roughness=0.45)",
                        "world(top=(0.18, 0.20, 0.24), horizon=(0.11, 0.12, 0.14), bottom=(0.055, 0.06, 0.07), strength=1.05)",
                        f'light("area", at=({key_x:.6g}, {key_y:.6g}, {key_z:.6g}), look=({c[0]:.6g}, {c[1]:.6g}, {c[2]:.6g}), power={20.0 * dist * dist:.6g}, size={span * 1.55:.6g}, color=(1.0, 0.985, 0.96))',
                        f'light("area", at=({fill_x:.6g}, {fill_y:.6g}, {fill_z:.6g}), look=({c[0]:.6g}, {c[1]:.6g}, {c[2]:.6g}), power={17.5 * dist * dist:.6g}, size={span * 2.1:.6g}, color=(0.88, 0.93, 1.0))',
                        f'light("area", at=({rim_x:.6g}, {rim_y:.6g}, {rim_z:.6g}), look=({c[0]:.6g}, {c[1]:.6g}, {c[2]:.6g}), power={16.0 * dist * dist:.6g}, size={span * 1.3:.6g}, color=(0.94, 0.96, 1.0))',
                        f"camera(({cam_x:.6g}, {cam_y:.6g}, {cam_z:.6g}), ({c[0]:.6g}, {c[1]:.6g}, {c[2]:.6g}), fov=28.0)",
                        f'render(size=(1920, 1080), spp={args.spp}, bounces=8, denoise=true, tonemap="agx", ground=true, exposure=0.14, seed=42)',
                    ]
                ) + "\n"
                pipe = tdir / f"exp_{idx:03d}.pipe"
                pipe.write_text(script, encoding="utf-8")
                out_f = args.explode_dir / f"frame_{idx:03d}.png"
                ovbob._run(["render", "--out", str(out_f.resolve()), str(pipe)], prefer_gpu=True)
                if (idx + 1) % 10 == 0 or idx == args.explode_frames - 1:
                    print(f"EXPLODE FRAME {idx + 1}/{args.explode_frames}", flush=True)
            return

        glb_asm = tdir / "assembled.glb"
        glb_exp = tdir / "exploded.glb"
        glb_knl = tdir / "knolling.glb"
        _export_posed_glb(scene, units, p_together, glb_asm)
        _export_posed_glb(scene, units, p_apart, glb_exp)
        _export_posed_glb(scene, units, p_flat, glb_knl)

        _render_bob_studio(
            glb_asm, args.out_dir / "dimmer-assembly.png",
            size=(1920, 1080), spp=args.spp, elevation_deg=26.0, azimuth_deg=44.0, fov=28.0, zoom=1.08,
        )
        _render_bob_studio(
            glb_exp, args.out_dir / "dimmer-exploded.png",
            size=(1920, 1080), spp=args.spp, elevation_deg=20.0, azimuth_deg=-24.0, fov=26.0, zoom=1.10,
        )
        _render_bob_studio(
            glb_knl, args.out_dir / "dimmer-knolling.png",
            size=(1920, 1080), spp=args.spp, elevation_deg=77.0, azimuth_deg=-90.0, fov=24.0, zoom=1.10,
        )
        _render_bob_studio(
            pcb_path, args.out_dir / "dimmer-pcb.png",
            size=(1920, 1080), spp=args.spp, elevation_deg=35.0, azimuth_deg=138.0, fov=28.0, zoom=1.08,
        )


if __name__ == "__main__":
    main()
