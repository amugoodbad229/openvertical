"""What the app shows in 3D and in its board steps. No dependencies.

    uv run ovparts.py board NAME.kicad_pro      pcb.glb, and view/pcb/ with the schematic, both sides of the layout,
                                                the rule checks and the parts list. Run it after every step of the
                                                board: people watch the board grow, and what is missing is skipped.

    import ovparts
    ovparts.assembly("assembly.glb", [
        {"file": "cad.glb"},                                        what the CAD script wrote, in its own frame
        {"file": "pcb.glb", "at": (0, 0, 6.8), "turn": (0, 0, 90)}, middle of the board, mm and degrees, z up
        {"file": "touch.glb", "at": (0, 20, 12)},
    ])

It joins GLB files into one and keeps every part, name, colour and picture. "turn" rotates about x, then y, then z, before
"at" moves. GLB is metres with y up; for a file written in mm or with z up, say "unit": "mm" or "up": "z". "names" renames
parts: {"old": "new"}. It returns the size of each file in mm where it now stands: compare that with the design.
"""

import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys


def _run(*command, timeout=120):
    try:
        done = subprocess.run([shutil.which("kelvin") or "kelvin", *map(str, command)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, (done.stdout + done.stderr).strip()


def export_board(board, out):
    """One KiCad board as GLB with every part named. The middle of the board is the origin."""
    _run("pcb", "models", "--fetch", board)  # the makers' shapes of the parts; without internet, simple shapes from the footprints
    code, said = _run("pcb", "export", "glb", "--studio", "-f", "-o", out, board)
    if code or not Path(out).is_file():
        raise RuntimeError(f"The board could not be drawn: {said[-600:]}")
    return Path(out)


def _crop(drawing):
    """A sheet is A4 whatever is on it; show the part that is drawn on."""
    text = drawing.read_text(encoding="utf-8")
    spots = [(float(x), float(y)) for x, y in re.findall(r"[ML]\s*(-?[\d.]+)[ ,](-?[\d.]+)", text)]
    if spots:
        (left, top), (right, low) = (tuple(pick(p[i] for p in spots) for i in (0, 1)) for pick in (min, max))
        left, top, wide, high = left - 5, top - 5, right - left + 10, low - top + 10
        text = re.sub(r'(<svg[^>]*?)width="[^"]*"\s+height="[^"]*"\s+viewBox="[^"]*"', rf'\1width="{wide:.2f}mm" height="{high:.2f}mm" viewBox="{left:.2f} {top:.2f} {wide:.2f} {high:.2f}"', text, count=1)
        drawing.write_text(text, encoding="utf-8")


def _findings(report):
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rows = [v | {"check": key} for key in ("violations", "unconnected_items", "schematic_parity") for v in data.get(key, [])]
    rows += [v | {"check": "schematic"} for sheet in data.get("sheets", []) for v in sheet.get("violations", [])]
    # Not about the design: this computer has no global KiCad library tables, and the board carries its own copies.
    return [r for r in rows if r.get("type") not in ("lib_footprint_issues", "lib_symbol_issues", "footprint_link_issues")]


def board(project, glb="pcb.glb"):
    """Everything the app's board view shows, made again from the saved files."""
    project = Path(project)
    sheet, copper = project.with_suffix(".kicad_sch"), project.with_suffix(".kicad_pcb")
    view = Path("view") / Path(glb).stem
    shutil.rmtree(view, ignore_errors=True)
    view.mkdir(parents=True)
    review, said = {}, []

    def drawing(name, *command):
        temp = view / f".{name}"
        code, text = _run(*command[:-1], "-o", temp, command[-1])
        made = temp if temp.is_file() else next(iter(sorted(temp.glob("*.svg"))), None)
        if made:
            made.replace(view / f"{name}.svg")
            said.append(name)
        else:
            said.append(f"no {name}: {text[-200:]}")
        shutil.rmtree(temp, ignore_errors=True)

    if sheet.is_file() and "(symbol" in sheet.read_text(encoding="utf-8", errors="replace"):
        drawing("schematic", "sch", "export", "svg", "--no-background-color", "--exclude-drawing-sheet", sheet)
        if (view / "schematic.svg").is_file():
            _crop(view / "schematic.svg")
        _run("sch", "erc", "--format", "json", "-o", view / "erc.json", sheet)
        review["schematic"] = _findings(view / "erc.json")
        _run("sch", "export", "bom", "-o", view / "parts.csv", sheet)
    if copper.is_file() and "(footprint" in copper.read_text(encoding="utf-8", errors="replace"):
        for name, layers in (("layout", "B.Cu,F.Cu,F.Mask,F.SilkS,Edge.Cuts"), ("layout-back", "F.Cu,B.Cu,B.Mask,B.SilkS,Edge.Cuts")):
            mirror = ["--mirror"] if name.endswith("back") else []
            drawing(name, "pcb", "export", "svg", "--mode-single", "--page-size-mode", "2", "--exclude-drawing-sheet", *mirror, "--layers", layers, copper)
        _run("pcb", "drc", "--format", "json", "-o", view / "drc.json", copper)
        review["board"] = _findings(view / "drc.json")
        export_board(copper, glb)
        said.append(glb)
    for name in ("erc.json", "drc.json"):
        (view / name).unlink(missing_ok=True)
    (view / "review.json").write_text(json.dumps(review, indent=1), encoding="utf-8")
    return said


# --- joining GLB files -------------------------------------------------------------------------------------------------

def _read(path):
    data = Path(path).read_bytes()
    if data[:4] != b"glTF":
        raise ValueError(f"{path} is not a GLB file.")
    size = struct.unpack("<I", data[12:16])[0]
    tree, rest = json.loads(data[20:20 + size]), data[20 + size:]
    if any("draco" in e or "meshopt" in e for e in tree.get("extensionsRequired", ())):
        raise ValueError(f"{path} is compressed. Export it again without compression.")
    return tree, rest[8:8 + struct.unpack("<I", rest[:4])[0]] if rest else b""


def _times(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def _moved(at=(0, 0, 0), turn=(0, 0, 0), scale=1.0):
    out = [[scale, 0, 0, 0], [0, scale, 0, 0], [0, 0, scale, 0], [0, 0, 0, 1]]
    for axis, angle in enumerate(turn):
        c, s, (i, j) = math.cos(math.radians(angle)), math.sin(math.radians(angle)), ((1, 2), (2, 0), (0, 1))[axis]
        step = [[float(r == k) for k in range(4)] for r in range(4)]
        step[i][i], step[i][j], step[j][i], step[j][j] = c, -s, s, c
        out = _times(step, out)
    for i in range(3):
        out[i][3] += at[i]
    return out


UP = [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]  # z up -> y up, as glTF wants it
DOWN = [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]


def _own(node):
    if "matrix" in node:
        return [[node["matrix"][4 * c + r] for c in range(4)] for r in range(4)]
    (x, y, z, w), s, t = node.get("rotation", (0, 0, 0, 1)), node.get("scale", (1, 1, 1)), node.get("translation", (0, 0, 0))
    turn = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[turn[r][c] * s[c] for c in range(3)] + [t[r]] for r in range(3)] + [[0, 0, 0, 1]]


def _box(tree, roots, place):
    """Lowest and highest corner in mm, z up."""
    corners, todo = [], [(r, place) for r in roots]
    while todo:
        index, over = todo.pop()
        node = tree["nodes"][index]
        here = _times(over, _own(node))
        todo += [(c, here) for c in node.get("children", ())]
        for part in tree["meshes"][node["mesh"]]["primitives"] if "mesh" in node else ():
            low, high = (tree["accessors"][part["attributes"]["POSITION"]][k] for k in ("min", "max"))
            for corner in range(8):
                p = [(high if corner >> i & 1 else low)[i] for i in range(3)] + [1]
                x, y, z = (sum(here[r][c] * p[c] for c in range(4)) * 1000 for r in range(3))
                corners.append((x, -z, y))
    return [[round(pick(c[i] for c in corners), 3) for i in range(3)] for pick in (min, max)] if corners else None


def _shift(value, add):
    """Move every reference to a texture, wherever a material or one of its extensions keeps it."""
    if isinstance(value, dict):
        return {k: v + add if k == "index" and isinstance(v, int) else _shift(v, add) for k, v in value.items()}
    return [_shift(v, add) for v in value] if isinstance(value, list) else value


def assembly(out, files):
    kinds = ("accessors", "bufferViews", "images", "samplers", "textures", "materials", "meshes", "nodes")
    whole, blob, tops, sizes, used, taken = {k: [] for k in kinds}, bytearray(), [], {}, set(), set()
    for item in files:
        tree, data = _read(item["file"])
        start = {k: len(whole[k]) for k in kinds}
        names, label = item.get("names", {}), item.get("name") or Path(item["file"]).stem
        for view in tree.get("bufferViews", ()):
            whole["bufferViews"].append(view | {"buffer": 0, "byteOffset": view.get("byteOffset", 0) + len(blob)})
        for row in tree.get("accessors", ()):
            row = dict(row)
            if "bufferView" in row:
                row["bufferView"] += start["bufferViews"]
            if "sparse" in row:
                row["sparse"] = {k: v | {"bufferView": v["bufferView"] + start["bufferViews"]} if isinstance(v, dict) else v for k, v in row["sparse"].items()}
            whole["accessors"].append(row)
        whole["images"] += [i | {"bufferView": i["bufferView"] + start["bufferViews"]} if "bufferView" in i else i for i in tree.get("images", ())]
        whole["samplers"] += tree.get("samplers", ())
        whole["textures"] += [t | {k: t[k] + start[k + "s" if k == "sampler" else "images"] for k in ("sampler", "source") if k in t} for t in tree.get("textures", ())]
        whole["materials"] += [_shift(m, start["textures"]) for m in tree.get("materials", ())]
        for mesh in tree.get("meshes", ()):
            parts = []
            for part in mesh["primitives"]:
                part = part | {"attributes": {k: v + start["accessors"] for k, v in part["attributes"].items()}}
                part.pop("targets", None)
                for key, kind in (("indices", "accessors"), ("material", "materials")):
                    if key in part:
                        part[key] += start[kind]
                parts.append(part)
            whole["meshes"].append({k: v for k, v in mesh.items() if k != "weights"} | {"primitives": parts})
        for node in tree["nodes"]:
            node = {k: v for k, v in node.items() if k not in ("camera", "skin", "weights")}
            if "mesh" in node:
                node["mesh"] += start["meshes"]
                name = names.get(node.get("name"), node.get("name") or label)
                node["name"] = name if name not in taken else next(n for i in range(2, 9999) if (n := f"{name} ({i})") not in taken)
                taken.add(node["name"])
            if "children" in node:
                node["children"] = [c + start["nodes"] for c in node["children"]]
            whole["nodes"].append(node)
        roots = tree["scenes"][tree.get("scene", 0)]["nodes"]
        metres = 0.001 if item.get("unit") == "mm" else 1.0
        place = _times(_moved([v / 1000 for v in item.get("at", (0, 0, 0))], item.get("turn", (0, 0, 0)), metres), [[float(r == c) for c in range(4)] for r in range(4)] if item.get("up") == "z" else DOWN)
        place = _times(UP, place)
        sizes[str(item["file"])] = _box(tree, roots, place)
        tops.append(len(whole["nodes"]))
        whole["nodes"].append({"name": label, "extras": {"file": Path(item["file"]).name}, "children": [r + start["nodes"] for r in roots],
                               "matrix": [place[r][c] for c in range(4) for r in range(4)]})
        used |= set(tree.get("extensionsUsed", ()))
        blob += data + b"\0" * (-len(data) % 4)
    body = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": tops}], "buffers": [{"byteLength": len(blob)}]} | {k: v for k, v in whole.items() if v}
    if used:
        body["extensionsUsed"] = sorted(used)
    text = json.dumps(body, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    temp = Path(out).with_suffix(".part")
    temp.write_bytes(b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(blob)) + struct.pack("<I", len(text)) + b"JSON" + text
                     + struct.pack("<I", len(blob)) + b"BIN\0" + blob)
    temp.replace(out)
    return sizes


def snapshot(path, label="", *, history_dir="history", max_frames=60):
    """Archive a timestamped CAD/CAM/assembly build frame for real-time replay and paper snapshots."""
    import hashlib
    import time

    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"Cannot snapshot missing model {source}")
    data = source.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError(f"{source} is not a valid GLB file")
    digest = hashlib.sha256(data).hexdigest()
    stem = source.stem
    folder = source.parent / history_dir / stem
    folder.mkdir(parents=True, exist_ok=True)
    index_path = folder / "index.json"
    entries = []
    if index_path.is_file():
        try:
            entries = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = []
    if entries and entries[-1].get("sha256") == digest:
        if label and entries[-1].get("label") != label:
            entries[-1]["label"] = str(label)[:80]
            tmp = index_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
            tmp.replace(index_path)
        return entries[-1]
    seq = len(entries) + 1
    at = int(time.time() * 1000)
    frame_name = f"{seq:04d}.glb"
    frame_path = folder / frame_name
    tmp = frame_path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(frame_path)
    entry = {
        "file": f"{history_dir}/{stem}/{frame_name}",
        "label": str(label or f"Step {seq}")[:80],
        "at": at,
        "sha256": digest,
    }
    entries.append(entry)
    while len(entries) > max_frames:
        # Preserve frame 0 (initial stock/base) and drop oldest interior frame.
        dropped = entries.pop(1)
        old = source.parent / dropped["file"]
        if old.is_file():
            old.unlink(missing_ok=True)
    tmp_idx = index_path.with_suffix(".tmp")
    tmp_idx.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    tmp_idx.replace(index_path)
    return entry


def _smooth_normals(pts, tris, crease_deg=32.0):
    """Crease-aware area-weighted smooth vertex normals per triangle corner.

    Curved cylinders, fillets, chamfers, bores, and tubes shade smoothly with zero
    polygonal specular bands, while sharp edges (> crease_deg) stay crisp.
    """
    import numpy as np

    a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
    area_n = np.cross(b - a, c - a)
    area_len = np.linalg.norm(area_n, axis=1, keepdims=True)
    unit_n = area_n / np.maximum(area_len, 1e-30)

    diag = max(float(np.linalg.norm(np.ptp(pts, axis=0))), 1e-6)
    keys = np.round(pts / (1e-6 * diag)).astype(np.int64)
    _, vid = np.unique(keys, axis=0, return_inverse=True)

    corner_v = vid[tris.ravel()]
    corner_f = np.repeat(np.arange(len(tris)), 3)
    order = np.argsort(corner_v, kind="stable")
    counts = np.bincount(corner_v, minlength=int(vid.max()) + 1)
    starts = np.cumsum(counts) - counts

    each = counts[corner_v]
    mine = np.repeat(np.arange(len(corner_v)), each)
    other = corner_f[order[np.repeat(starts[corner_v], each) + np.arange(each.sum()) - np.repeat(np.cumsum(each) - each, each)]]
    cos_thresh = math.cos(math.radians(crease_deg))
    smooth = (unit_n[corner_f[mine]] * unit_n[other]).sum(axis=1) >= cos_thresh
    nrm = np.stack([np.bincount(mine[smooth], area_n[other[smooth], k], minlength=len(corner_v)) for k in range(3)], axis=1)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-30)
    return nrm


def mesh_glb(path, parts, *, metres=True, crease_deg=32.0):
    """Write a multi-part coloured GLB (e.g. CAD stages or CAM stock + toolpaths).

    Each item in `parts` is a dict: {"name": str, "points": (n,3), "triangles": (m,3),
    "color": (r,g,b), "metallic": 0..1, "roughness": 0..1, "alpha": 0..1}.
    Positions are Z-up (CAD convention); metres=False treats input as mm.
    """
    import numpy as np

    scale = 1.0 if metres else 0.001
    upright = lambda p: (np.stack([p[:, 0], p[:, 2], -p[:, 1]], -1) * scale).astype("<f4")
    body, views, accessors, meshes, nodes, materials = bytearray(), [], [], [], [], []

    def add(data, kind, target):
        body.extend(b"\0" * (-len(body) % 4))
        views.append({"buffer": 0, "byteOffset": len(body), "byteLength": data.nbytes, "target": target})
        accessors.append({
            "bufferView": len(views) - 1,
            "componentType": 5125 if data.dtype.kind == "u" else 5126,
            "count": len(data) if kind != "SCALAR" else data.size,
            "type": kind,
        })
        body.extend(data.tobytes())
        return len(accessors) - 1

    for idx, part in enumerate(parts):
        pts = np.asarray(part["points"], float)
        tris = np.asarray(part["triangles"], np.int64)
        if not len(pts) or not len(tris):
            continue
        # Crease-aware smooth vertex normals: silky curved fillets/cylinders, crisp sharp edges.
        corner_nrm = _smooth_normals(pts, tris, crease_deg=float(part.get("crease_deg", crease_deg)))
        flat_pts = upright(pts[tris.ravel()])
        flat_nrm = upright(corner_nrm) / scale
        order = np.arange(len(flat_pts), dtype="<u4")
        pos_acc = add(flat_pts, "VEC3", 34962)
        accessors[pos_acc] |= {"min": flat_pts.min(0).tolist(), "max": flat_pts.max(0).tolist()}
        nrm_acc = add(flat_nrm.astype("<f4"), "VEC3", 34962)
        idx_acc = add(order, "SCALAR", 34963)
        rgb = [float(x) for x in part.get("color", (0.62, 0.66, 0.72))]
        alpha = float(part.get("alpha", 1.0))
        mat = {
            "doubleSided": True,
            "pbrMetallicRoughness": {
                "baseColorFactor": [*rgb[:3], alpha],
                "metallicFactor": float(part.get("metallic", 0.15)),
                "roughnessFactor": float(part.get("roughness", 0.45)),
            },
        }
        if alpha < 0.999:
            mat["alphaMode"] = "BLEND"
        materials.append(mat)
        meshes.append({"primitives": [{"attributes": {"POSITION": pos_acc, "NORMAL": nrm_acc}, "indices": idx_acc, "material": len(materials) - 1}]})
        nodes.append({"mesh": len(meshes) - 1, "name": str(part.get("name") or f"Part {idx + 1}")})

    if not nodes:
        raise ValueError("mesh_glb requires at least one non-empty part")
    doc = {
        "asset": {"version": "2.0", "generator": "ovparts"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(body)}],
    }
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(".part")
    temp.write_bytes(
        b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(body))
        + struct.pack("<I", len(text)) + b"JSON" + text
        + struct.pack("<I", len(body)) + b"BIN\0" + body
    )
    temp.replace(out)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "board":
        sys.exit(__doc__)
    print("\n".join(board(*sys.argv[2:4])))
