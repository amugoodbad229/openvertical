"""The pictures of the simulations, which the app shows side by side: a surface coloured by what was computed on it.

    ovfield.save("simulation_stress.glb", points, triangles, values, "Von Mises stress", "MPa")

`points` (n, 3) are where the CAD has them: millimetres, Z up; pass metres=True for metres. A flat result may have (n, 2).
`values` (n,) has one number per point. Several moments are (moments, n) with `times` in seconds: the app plays them.
`moved` (n, 3), or (moments, n, 3), is how far each point went, in the unit of the points. It is drawn enlarged, and the
app says by how much. `note` is one short line, such as "120,000 elements" or "step 400, residual 2e-5".

Call it again whenever a solver has a new state worth seeing: the app shows the newest one while the solver still runs.
Pass live=True there and it writes at most every two seconds. End with a call without it.

    ovfield.skin(cells)            the outside triangles of tetrahedra or hexahedra
    ovfield.at_points(cells, v, n) values of elements, averaged onto the n points
    ovfield.sheet(x, y, z)         points and triangles of a grid: a slice through a flow, a plate, a map. One of the three is a number
    ovfield.tubes(lines, radius)   streamlines as thin tubes; returns points, triangles and which line point each came from
    ovfield.shapes(path, ...)      a still body with surfaces around it that have another shape in every moment: a free surface,
                                   a flame
    ovfield.film(path, ...)        pictures a solver has drawn itself, played like the others. ovair.py films its vortices with it

Needs numpy only.
"""

import json
import os
from pathlib import Path
import struct
import time

import numpy as np

_LAST = {}
MOMENTS = 48  # more than that is not seen, but makes the file slow


def skin(cells):
    """Triangles on the outside of tetrahedra (4 or 10 nodes) or hexahedra (8, in the order of VTK and gmsh)."""
    cells = np.asarray(cells, int)
    if cells.shape[1] in (8, 20, 27):
        sides = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    else:
        sides = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
    faces = np.concatenate([cells[:, s] for s in sides])
    _, first, count = np.unique(np.sort(faces, 1), axis=0, return_index=True, return_counts=True)
    out = faces[first[count == 1]]
    return out if out.shape[1] == 3 else np.concatenate([out[:, [0, 1, 2]], out[:, [0, 2, 3]]])


def at_points(cells, values, count):
    cells, values = np.asarray(cells, int), np.asarray(values, float)
    if values.ndim == 2:  # several quadrature points in an element
        values = values.mean(1)
    near = np.bincount(cells.ravel(), minlength=count)
    return np.bincount(cells.ravel(), np.repeat(values, cells.shape[1]), count) / np.maximum(near, 1)


def sheet(x, y, z):
    """The values that belong to it are v.ravel(), with v[i, j] at the i-th place of the first axis and the j-th of the second."""
    axes = [np.atleast_1d(np.asarray(a, float)) for a in (x, y, z)]
    long = [i for i in range(3) if len(axes[i]) > 1]
    if len(long) != 2:
        raise ValueError("Two of x, y and z are lists, and the third is one number.")
    n, m = (len(axes[i]) for i in long)
    points = np.zeros((n * m, 3))
    for i in range(3):
        points[:, i] = axes[i][0]
    points[:, long[0]], points[:, long[1]] = np.repeat(axes[long[0]], m), np.tile(axes[long[1]], n)
    a = (np.arange(n - 1)[:, None] * m + np.arange(m - 1)).ravel()
    return points, np.concatenate([np.stack([a, a + m, a + m + 1], 1), np.stack([a, a + m + 1, a + 1], 1)])


def tubes(lines, radius, sides=6):
    points, triangles, source, count, seen = [], [], [], 0, 0
    turn = np.arange(sides) * 2 * np.pi / sides
    for line in lines:
        line = np.asarray(line, float)
        if len(line) > 1:
            along = np.gradient(line, axis=0)
            along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
            side = np.cross(along, np.eye(3)[np.abs(along).min(0).argmin()])
            side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-30)
            up = np.cross(along, side)
            points.append((line[:, None] + radius * (np.cos(turn)[None, :, None] * side[:, None] + np.sin(turn)[None, :, None] * up[:, None])).reshape(-1, 3))
            a = count + np.arange(len(line) - 1)[:, None] * sides + np.arange(sides)
            b = count + np.arange(len(line) - 1)[:, None] * sides + (np.arange(sides) + 1) % sides
            triangles += [np.stack([a, b, b + sides], -1).reshape(-1, 3), np.stack([a, b + sides, a + sides], -1).reshape(-1, 3)]
            source.append(np.repeat(np.arange(len(line)) + seen, sides))
            count += len(line) * sides
        seen += len(line)
    return np.concatenate(points), np.concatenate(triangles), np.concatenate(source)


def _rounded(points, triangles, crease=0.8):
    """Normals that are smooth over a curve and sharp at an edge. A point on an edge becomes one for each side of it."""
    a, b, c = points[triangles.T]
    flat = np.cross(b - a, c - a)
    way = flat / np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-30)
    corner, face = triangles.ravel(), np.repeat(np.arange(len(triangles)), 3)
    order = np.argsort(corner, kind="stable")
    many = np.bincount(corner, minlength=len(points))
    start = np.cumsum(many) - many
    # Every corner beside every other triangle at its point.
    each = many[corner]
    mine = np.repeat(np.arange(len(corner)), each)
    other = face[order[np.repeat(start[corner], each) + np.arange(each.sum()) - np.repeat(np.cumsum(each) - each, each)]]
    near = (way[face[mine]] * way[other]).sum(1) > crease
    normal = np.stack([np.bincount(mine[near], flat[other[near], i], len(corner)) for i in range(3)], 1)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-30)
    _, first, place = np.unique(np.column_stack([corner, (normal * 50).round()]).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    return corner[first], normal[first], place.reshape(-1, 3)


def save(path, points, triangles, values, name, unit="", *, times=None, moved=None, magnify=None, note="", tool="", method="", metres=False, live=False):
    path = Path(path)
    if live and time.monotonic() - _LAST.get(path, -9e9) < 2:
        return
    points, triangles, values = np.asarray(points, float), np.asarray(triangles, np.int64), np.asarray(values, float)
    if points.shape[1] == 2:
        points = np.column_stack([points, np.zeros(len(points))])
    values = values[None] if values.ndim == 1 else values
    moments = len(values)
    if values.shape[1] != len(points) or triangles.min() < 0 or triangles.max() >= len(points):
        raise ValueError(f"{len(points)} points, {values.shape[1]} values and triangles up to point {triangles.max()} do not fit together.")
    if times is None:
        times = np.arange(moments, dtype=float)
    times = np.asarray(times, float)
    if len(times) != moments:
        raise ValueError(f"{moments} moments but {len(times)} times.")
    if moved is not None:
        moved = np.asarray(moved, float)
        moved = np.broadcast_to(moved, (moments, *moved.shape[-2:]))
        if moved.shape[2] == 2:
            moved = np.concatenate([moved, np.zeros((*moved.shape[:2], 1))], 2)
        if moved.shape[1] != len(points):
            raise ValueError(f"{len(points)} points, but {moved.shape[1]} of them moved.")
    # Only the points on a triangle: a solid mesh has many more inside.
    used, place = np.unique(triangles, return_inverse=True)
    split, normals, triangles = _rounded(points[used], place.reshape(-1, 3))
    used = used[split]
    points, values = points[used], values[:, used]
    pick = np.unique(np.linspace(0, moments - 1, min(moments, MOMENTS)).round().astype(int))
    values, times = values[pick], times[pick]
    if not np.isfinite(values).any():
        raise ValueError("There is not one finite value to show.")
    size, scale = np.linalg.norm(np.ptp(points, axis=0)), 1.0 if metres else 0.001
    if moved is not None:
        moved = moved[pick][:, used]
        most = np.linalg.norm(moved, axis=2).max()
        if magnify is None:  # the largest way is drawn as a twentieth of the part, never smaller than it is
            magnify = float(f"{max(1.0, 0.05 * size / most):.1g}") if most > 0 else 1.0
        moved = moved * magnify
    upright = lambda p: (np.stack([p[..., 0], p[..., 2], -p[..., 1]], -1) * scale).astype("<f4")

    body, views, accessors = bytearray(), [], []

    def add(data, kind, target):
        views.append({"buffer": 0, "byteOffset": len(body), "byteLength": data.nbytes, "target": target})
        accessors.append({"bufferView": len(views) - 1, "componentType": 5125 if data.dtype.kind == "u" else 5126, "count": len(data) if kind != "SCALAR" else data.size, "type": kind})
        body.extend(data.tobytes())
        return len(accessors) - 1

    first = upright(points)
    attributes = {"POSITION": add(first, "VEC3", 34962), "NORMAL": add((upright(normals) / scale).astype("<f4"), "VEC3", 34962)}
    accessors[0] |= {"min": first.min(0).tolist(), "max": first.max(0).tolist()}
    for i, row in enumerate(values):
        attributes[f"_FIELD_{i}"] = add(np.where(np.isfinite(row), row, np.nanmin(values)).astype("<f4"), "SCALAR", 34962)
        if moved is not None:
            attributes[f"_MOVE_{i}"] = add(upright(moved[i]), "VEC3", 34962)
    order = add(triangles.astype("<u4").ravel(), "SCALAR", 34963)
    fact = {"name": str(name), "unit": str(unit), "low": float(np.nanmin(values)), "high": float(np.nanmax(values)), "times": times.tolist(), "note": str(note)[:120]}
    if tool:
        fact["tool"] = str(tool)[:80]
    if method:
        fact["method"] = str(method)[:180]
    if moved is not None:
        fact["magnify"] = magnify
    doc = {"asset": {"version": "2.0", "generator": "ovfield", "extras": {"field": fact}}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": str(name)}],
           "materials": [{"doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [0.6, 0.65, 0.7, 1], "metallicFactor": 0}}],
           "meshes": [{"primitives": [{"attributes": attributes, "indices": order, "material": 0}]}], "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(body)}]}
    _write(path, doc, body, live)


def shapes(path, points, triangles, moments, name, unit="", *, times=None, note="", tool="", method="", live=False):
    """`points` in metres, Z up, and `triangles` of the body, which is drawn grey. `moments` is a list of (points, normals, values, triangles),
    and if known also how much every point is shaded, 0 to 1, and its velocity in metres per second: with it a picture moves smoothly from one moment to the next."""
    path = Path(path)
    if live and time.monotonic() - _LAST.get(path, -9e9) < 2:
        return
    upright = lambda p: np.stack([p[:, 0], p[:, 2], -p[:, 1]], -1)
    points, triangles = np.asarray(points, float), np.asarray(triangles, np.int64)
    used, normals, triangles = _rounded(points, triangles)
    moments = [m for m in moments if len(m[0])] or [(points[:1], np.zeros((1, 3)), np.zeros(1), np.zeros((1, 3), int))]
    times = np.arange(len(moments), dtype=float) if times is None or len(times) != len(moments) else np.asarray(times, float)
    low, high = (float(v) for v in np.percentile(np.concatenate([m[2] for m in moments]), (0.5, 99.5)))
    high = high if high > low else low + 1
    body, views, accessors, meshes = bytearray(), [], [], []

    def add(data, kind, target, **more):
        body.extend(b"\0" * (-len(body) % 4))
        views.append({"buffer": 0, "byteOffset": len(body), "byteLength": data.nbytes, "target": target} | ({"byteStride": data.strides[0]} if data.dtype.names else {}))
        body.extend(data.tobytes())
        accessors.append({"bufferView": len(views) - 1, "type": kind, **more})
        return len(accessors) - 1

    still = upright(points[used]).astype("<f4")
    meshes.append({"primitives": [{"indices": add(triangles.astype("<u4").ravel(), "SCALAR", 34963, componentType=5125, count=triangles.size), "material": 0, "attributes": {
        "POSITION": add(still, "VEC3", 34962, componentType=5126, count=len(still), min=still.min(0).tolist(), max=still.max(0).tolist()),
        "NORMAL": add(upright(normals).astype("<f4"), "VEC3", 34962, componentType=5126, count=len(still))}}]})
    nodes = [{"mesh": 0, "name": "Body"}]
    # Sixteen bytes for a point instead of 44: a wake has a hundred thousand of them in every moment. The fourth byte of the normal is the shade.
    corner = np.dtype([("place", "<u2", 3), ("value", "<u2"), ("normal", "i1", 4), ("move", "i1", 4)])
    fastest = max([float(np.abs(m[5]).max()) for m in moments if len(m) > 5 and len(m[5])] or [0]) or 1.0
    for spots, ways, values, order, *more in moments:
        spots = upright(np.asarray(spots, float))
        start = spots.min(0)
        size = np.maximum(np.ptp(spots, axis=0), 1e-12)
        data = np.zeros(len(spots), corner)
        data["place"] = np.round((spots - start) / size * 65535)
        data["value"] = np.round(np.clip((np.asarray(values, float) - low) / (high - low), 0, 1) * 65535)
        ways = upright(np.asarray(ways, float))
        data["normal"][:, :3] = np.round(ways / np.maximum(np.linalg.norm(ways, axis=1, keepdims=True), 1e-30) * 127)
        if more:
            data["normal"][:, 3] = np.round(np.clip(more[0], 0, 1) * 127)
            data["move"][:, :3] = np.round(upright(np.asarray(more[1], float)) / fastest * 127)
        # The same normals in the stretched space of the node; a viewer that follows the format turns them back.
        place = add(data, "VEC3", 34962, componentType=5123, count=len(data), normalized=True, min=data["place"].min(0).tolist(), max=data["place"].max(0).tolist())
        for kind, kind_of, at in (("SCALAR", 5123, 6), ("VEC3", 5120, 8), ("VEC3", 5120, 12)):
            accessors.append({"bufferView": len(views) - 1, "byteOffset": at, "type": kind, "componentType": kind_of, "count": len(data), "normalized": True})
        order = np.asarray(order)
        meshes.append({"primitives": [{"attributes": {"POSITION": place, "_FIELD_0": place + 1, "NORMAL": place + 2, "_MOVE_0": place + 3}, "material": 1,
                                       "indices": add(order.astype("<u4").ravel(), "SCALAR", 34963, componentType=5125, count=order.size)}]})
        nodes.append({"mesh": len(meshes) - 1, "name": f"{name} {len(meshes) - 1}", "translation": start.tolist(), "scale": size.tolist()})
    fact = {"name": str(name), "unit": str(unit), "low": low, "high": high, "times": times.tolist(), "note": str(note)[:120], "shapes": True, "fastest": fastest}
    if tool:
        fact["tool"] = str(tool)[:80]
    if method:
        fact["method"] = str(method)[:180]
    _write(path, {"asset": {"version": "2.0", "generator": "ovfield", "extras": {"field": fact}}, "extensionsUsed": ["KHR_mesh_quantization"], "extensionsRequired": ["KHR_mesh_quantization"],
                  "scene": 0, "scenes": [{"nodes": [0, len(nodes) - 1]}], "nodes": nodes, "meshes": meshes, "accessors": accessors, "bufferViews": views,
                  "materials": [{"doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": c, "metallicFactor": 0}} for c in ([0.6, 0.65, 0.7, 1], [0.15, 0.65, 0.55, 1])],
                  "buffers": [{"byteLength": len(body)}]}, body, live)


def film(path, points, triangles, frames, name, unit, low, high, colors, *, times, around=None, note="", tool="", method="", live=False):
    """Pictures the solver has drawn itself, as JPEG files: one for every time, all from the same side, then the last moment from all round. `around` is how many of
    those there are in a turn, and the angles above the horizon of its rows. `colors` go from `low` to `high`. The body travels along for other viewers."""
    path = Path(path)
    if live and time.monotonic() - _LAST.get(path, -9e9) < 2:
        return
    assert len(frames) == len(times) + (around[0] * len(around[1:]) if around else 0)
    used, normals, triangles = _rounded(np.asarray(points, float), np.asarray(triangles, np.int64))
    turned = lambda p: np.stack([p[:, 0], p[:, 2], -p[:, 1]], -1).astype("<f4")
    place, body, views = turned(np.asarray(points, float)[used]), bytearray(), []
    for data in (place.tobytes(), turned(normals).tobytes(), triangles.astype("<u4").tobytes(), *frames):
        body.extend(b"\0" * (-len(body) % 4))
        views.append({"buffer": 0, "byteOffset": len(body), "byteLength": len(data)})
        body.extend(data)
    body.extend(b"\0" * (-len(body) % 4))
    fact = {"name": str(name), "unit": str(unit), "low": float(low), "high": float(high), "colors": list(colors), "times": [float(t) for t in times], "around": around, "note": str(note)[:120]}
    if tool:
        fact["tool"] = str(tool)[:80]
    if method:
        fact["method"] = str(method)[:180]
    _write(path, {"asset": {"version": "2.0", "generator": "ovfield", "extras": {"field": fact}}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "Body"}],
                  "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0}]}],
                  "accessors": [{"bufferView": 0, "type": "VEC3", "componentType": 5126, "count": len(place), "min": place.min(0).tolist(), "max": place.max(0).tolist()},
                                {"bufferView": 1, "type": "VEC3", "componentType": 5126, "count": len(place)}, {"bufferView": 2, "type": "SCALAR", "componentType": 5125, "count": triangles.size}],
                  "materials": [{"doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [0.6, 0.65, 0.7, 1], "metallicFactor": 0}}],
                  "images": [{"bufferView": i, "mimeType": "image/jpeg"} for i in range(3, len(views))], "bufferViews": views, "buffers": [{"byteLength": len(body)}]}, body, live)


def _write(path, doc, body, live):
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    whole = struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(body)) + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(body), b"BIN\0") + body
    # Beside it first, so that nobody ever reads half a file.
    spare = path.with_name(f".{path.name}.{os.getpid()}")
    spare.write_bytes(whole)
    for wait in (0.05, 0.1, 0.2, 0.4, None):
        try:
            spare.replace(path)
            break
        except PermissionError:  # Windows, while the app is reading the last one
            if wait is None:
                spare.unlink()
                if not live:
                    raise
                return
            time.sleep(wait)
    _LAST[path] = time.monotonic()


if __name__ == "__main__":
    import tempfile

    cube = np.array([[0, 1, 2, 3, 4, 5, 6, 7]])
    corners = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0], [0, 0, 10], [10, 0, 10], [10, 10, 10], [0, 10, 10]], float)
    faces = skin(cube)
    assert len(faces) == 12
    area = np.cross(corners[faces[:, 1]] - corners[faces[:, 0]], corners[faces[:, 2]] - corners[faces[:, 0]])
    assert abs((area * corners[faces[:, 0]]).sum() / 6 - 1000) < 1e-9  # every triangle looks outwards
    where, flat = sheet([0, 1, 2], [0, 1], 5)
    assert where.shape == (6, 3) and len(flat) == 4 and (where[:, 2] == 5).all()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "a.glb"
        assert len(_rounded(corners, faces)[0]) == 24  # three sides meet at each corner of a cube
        save(file, corners, faces, np.arange(16.0).reshape(2, 8), "Test", "K", times=[0, 1], moved=corners * 1e-4)
        data = file.read_bytes()
        told = json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])
        assert struct.unpack("<I", data[8:12])[0] == len(data) and told["asset"]["extras"]["field"]["high"] == 15 and abs(told["accessors"][0]["max"][1] - 0.01) < 1e-8
        film(file, corners, faces, [bytes([i]) * (i + 1) for i in range(8)], "Test", "m/s", 0, 9, ["#000000", "#ffffff"], times=[0, 1], around=[3, 0.1, 0.5])
        data = file.read_bytes()
        size = struct.unpack("<I", data[12:16])[0]
        told = json.loads(data[20:20 + size])
        last = told["bufferViews"][told["images"][-1]["bufferView"]]
        assert data[28 + size + last["byteOffset"]:][:last["byteLength"]] == b"\7" * 8 and len(told["images"]) == 8 and struct.unpack("<I", data[8:12])[0] == len(data)
        shapes(file, corners, faces, [(corners + i, corners - 5, np.arange(8.0), faces, np.ones(8), np.full((8, 3), [2.0, 0, 1])) for i in range(3)], "Test", "m/s", times=[0, 1, 2])
        data = file.read_bytes()
        told = json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])
        node, spot = told["nodes"][2], told["accessors"][told["meshes"][2]["primitives"][0]["attributes"]["POSITION"]]
        assert len(told["meshes"]) == 4 and np.allclose(np.array(spot["max"]) / 65535 * node["scale"] + node["translation"], [11, 11, -1]) and struct.unpack("<I", data[8:12])[0] == len(data)
        view = told["bufferViews"][spot["bufferView"]]
        first = data[len(data) - told["buffers"][0]["byteLength"] + view["byteOffset"]:][:16]
        assert view["byteStride"] == 16 and first[11] == 127 and list(first[12:15]) == [127, 64, 0]  # 2 m/s along x, 1 upwards
    print("ovfield: ok")
