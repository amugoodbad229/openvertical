# /// script
# requires-python = ">=3.10"
# dependencies = ["rerun-sdk>=0.47,<0.48", "numpy", "pillow", "trimesh", "networkx", "scipy", "av"]
# ///
"""Recordings: everything a robot, a test rig or a training run reports over time, looked at together on one time line.

    uv run ovrecord.py any.rrd              recording.glb from a recording that exists already

    import rerun as rr, ovrecord            the script's own dependencies need what the block above lists
    ovrecord.start()                        everything logged from here on shows up in the app while the script runs
    rr.log("robot/arm", rr.Mesh3D(...), static=True)
    for i in range(n):
        rr.set_time("time", duration=i * dt)
        rr.log("robot/arm", rr.Transform3D(translation=..., quaternion=...))
        rr.log("error/tracking", rr.Scalars(mm))
        rr.log("camera/wrist", rr.Image(rgb).compress())
        rr.log("events", rr.TextLog("Contact", level="WARN"))
    rr.log("error/tracking", rr.AnyValues(unit="mm", limit="<= 5"), static=True)      what it is held against

The paths are the tree on the left, so name them like the parts of the machine. Shown are transforms and named frames, meshes,
STL/OBJ/GLB files, boxes, ellipsoids, cylinders, capsules, points, lines, arrows, cameras, scalars, pictures, depth, video and
text. What else is in the file is listed under "Not shown" and is left in the .rrd. Robots: `rr.log_file_from_path("robot.urdf")`
or rerun.mjcf. The .rrd stays the full data; the film holds at most FRAMES poses, POINTS values and PICTURES pictures of a stream.
"""

import atexit
import functools
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import warnings

import numpy as np

FRAMES, POINTS, PICTURES, VERSIONS, DOTS, WIDE = 2000, 4000, 600, 60, 40_000, 960
GRAY = (0.62, 0.66, 0.72)
SKIP = re.compile(r"^(ViewCoordinates|CoordinateFrame|InstancePoses3D|SeriesLines|SeriesPoints|RecordingInfo|EntityBehavior|TransformAxes3D|Clear|AnnotationContext)$")


# ---------------------------------------------------------------- Reading

def _flat(array):
    """The numbers in an Arrow array of any nesting of fixed-size lists, and how many make up one item."""
    width = 1
    while hasattr(array.type, "list_size"):
        width *= array.type.list_size
        array = array.flatten()
    return array.to_numpy(zero_copy_only=False), width


def _one(column, width):
    """The first item of every row, as (rows, width); NaN where a row has none."""
    offsets = column.offsets.to_numpy()
    values, own = _flat(column.values)
    values, out = values.reshape(-1, own), np.full((len(column), width), np.nan)
    there = (np.diff(offsets) > 0) & column.is_valid().to_numpy(zero_copy_only=False)
    out[there] = values[offsets[:-1][there]].reshape(-1, own)[:, :width]
    return out


def _cell(spot):
    """All items of one row, given as (column, row), as (items, width), words and bytes as they are; None when there are none."""
    if spot is None or not spot[0][spot[1]].is_valid or not len(items := spot[0][spot[1]].values):
        return None
    kind = str(items.type)
    if "string" in kind or kind.startswith(("struct", "bool")):
        return items.to_pylist()
    if kind.startswith("list"):  # a picture or a file is a list of bytes, a line a list of points
        out = []
        for i in range(len(items)):
            values, width = _flat(items[i].values)
            out.append(values.reshape(-1, width) if width > 1 else values)
        return out
    values, width = _flat(items)
    return values.reshape(-1, width)


def read(path):
    """entity -> kind of data -> [(times or None, {field: column}), ...], the time line that was used, and the facts."""
    from rerun.chunk import RrdReader

    chunks, lines = [], {}
    for chunk in RrdReader(str(path)).stream():
        batch = chunk.to_record_batch()
        columns, indices = {}, {}
        for field, column in zip(batch.schema, batch.columns):
            if "RowId" in field.name or field.name == "row_id":
                continue
            if str(field.type).startswith(("duration", "timestamp", "int64")):
                kind = "step" if str(field.type) == "int64" else str(field.type).split("[")[0]
                indices[field.name] = (kind, column.cast("int64").to_numpy(zero_copy_only=False))
            elif str(field.type).startswith(("list", "large_list")):
                columns[field.name] = column
        chunks.append((chunk.entity_path, chunk.is_static, indices, columns))
        for name, (kind, values) in indices.items():
            seen = lines.setdefault(name, [kind, 0])
            seen[1] += len(values)
    # The time line the author named comes before the ones every log call gets by itself.
    rank = {"duration": 0, "timestamp": 1, "step": 2}
    line = min(lines, key=lambda n: (n in ("log_time", "log_tick"), rank[lines[n][0]], -lines[n][1]), default=None)
    out, facts = {}, {}
    for entity, static, indices, columns in chunks:
        if entity.startswith("/__"):
            for name, column in columns.items():
                if ":" not in name and (value := _cell((column, 0))) is not None:
                    value = value[0] if isinstance(value, list) else value.reshape(-1)[0].item()
                    facts[name] = value if isinstance(value, (bool, int, float)) else str(value)[:200]
            continue
        if not static and line not in indices:
            continue  # logged on another time line only
        kinds = {}
        for name, column in columns.items():
            kind, _, field = name.rpartition(":")
            kinds.setdefault(kind, {})[field] = column
        for kind, fields in kinds.items():
            out.setdefault(entity, {}).setdefault(kind, []).append((None if static else indices[line][1], fields))
    return out, (line, lines[line][0]) if line else ("time", "duration"), facts


def _order(parts):
    """The rows of one kind of data in the order of time, as (part, row); what is always there comes first."""
    at = np.concatenate([np.full(len(next(iter(fields.values()))), -(2**63)) if when is None else when for when, fields in parts])
    part = np.concatenate([np.full(len(next(iter(fields.values()))), i) for i, (_, fields) in enumerate(parts)])
    row = np.concatenate([np.arange(len(next(iter(fields.values())))) for _, fields in parts])
    order = np.argsort(at, kind="stable")
    return at[order], part[order], row[order]


def _rows(parts):
    """[(time, {field: (column, row)}), ...]: at each moment something was logged, the latest of every field. None is always."""
    if not parts:
        return []
    there = [{name: column.is_valid().to_numpy(zero_copy_only=False) for name, column in fields.items()} for _, fields in parts]
    out, now = [], {}
    for at, part, row in zip(*(v.tolist() for v in _order(parts))):
        new = {name: (column, row) for name, column in parts[part][1].items() if there[part][name][row]}
        if new:
            now = {**now, **new}
            out.append((None if at == -(2**63) else at, now))
    return out


def _thin(items, most):
    """At most `most` of them, evenly, with the first and the last."""
    return items if len(items) <= most else [items[i] for i in np.unique(np.linspace(0, len(items) - 1, most).round().astype(int))]


# ---------------------------------------------------------------- Where things are

def _turns(quaternion):
    x, y, z, w = (quaternion / np.maximum(np.linalg.norm(quaternion, axis=1, keepdims=True), 1e-12)).T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
                     2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)


def _quaternions(turn):
    from scipy.spatial.transform import Rotation
    return Rotation.from_matrix(turn).as_quat()


def _matrices(fields, rows, names=("translation", "quaternion", "rotation_axis_angle", "scale", "mat3x3")):
    """The (rows, 4, 4) placements in a set of columns, whichever way each was written."""
    out = np.tile(np.eye(4), (rows, 1, 1))
    where, turn, axis, scale, whole = (fields.get(n) for n in names)
    if turn is not None:
        out[:, :3, :3] = _turns(np.where(np.isfinite(turn), turn, [0, 0, 0, 1]))
    if axis is not None:
        way, angle = axis[:, :3], np.nan_to_num(axis[:, 3])
        way = np.nan_to_num(way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12))
        out[:, :3, :3] = out[:, :3, :3] @ _turns(np.c_[way * np.sin(angle / 2)[:, None], np.cos(angle / 2)])
    if whole is not None:  # column by column
        out[:, :3, :3] = out[:, :3, :3] @ np.where(np.isfinite(whole), whole, np.eye(3).reshape(-1)).reshape(-1, 3, 3).transpose(0, 2, 1)
    if scale is not None:
        out[:, :3, :3] = out[:, :3, :3] * np.where(np.isfinite(scale), scale, 1)[:, None, :]
    if where is not None:
        out[:, :3, 3] = np.nan_to_num(where)
    return out


def _axis(spot):
    """Axis and angle of every row, or of every item in one row, given as (column, row)."""
    column, one = spot
    items = column.values if one is None else column[one].values
    if not len(items):
        return None
    way, angle = _flat(items.field("axis"))[0].reshape(-1, 3), items.field("angle").to_numpy(zero_copy_only=False)
    both = np.c_[way, angle]
    if one is not None:
        return both
    out, offsets = np.full((len(column), 4), np.nan), column.offsets.to_numpy()
    there = np.diff(offsets) > 0
    out[there] = both[offsets[:-1][there]]
    return out


def _above(entity):
    return entity.rsplit("/", 1)[0] or "/"


class Frames:
    """Every named or implied frame, and where it stands in the world at each moment of the film."""

    def __init__(self, data, grid):
        self.grid, self.links, self.own, self.known = grid, {}, {}, {}
        for entity, kinds in data.items():
            if entity != "/":
                self.links["tf#" + entity] = ("tf#" + _above(entity), [])
            if frame := [name for _, fields in _rows(kinds.get("CoordinateFrame")) if (name := _cell(fields.get("frame")))]:
                self.own[entity] = frame[-1][0]
        for entity, kinds in data.items():
            if parts := kinds.get("Transform3D"):
                self._placed(entity, parts)

    def _placed(self, entity, parts):
        at, part, row = _order(parts)
        rows, numbers, names, any_ = len(at), {}, {}, np.zeros(len(at), bool)
        for field, width in (("translation", 3), ("quaternion", 4), ("rotation_axis_angle", 4), ("scale", 3), ("mat3x3", 9), ("relation", 1), ("child_frame", 0), ("parent_frame", 0)):
            if not any(field in fields for _, fields in parts):
                continue
            told = np.zeros(rows, bool)
            values = np.full((rows, width), np.nan) if width else np.full(rows, None, object)
            for i, (_, fields) in enumerate(parts):
                if field in fields:
                    column, here = fields[field], part == i
                    told[here] = column.is_valid().to_numpy(zero_copy_only=False)[row[here]]
                    every = _axis((column, None)) if field == "rotation_axis_angle" else _one(column, width) if width else np.array([(v or [None])[0] for v in column.to_pylist()], object)
                    values[here] = every[row[here]]
            any_ |= told
            last = np.maximum.accumulate(np.where(told, np.arange(rows), -1))  # a field that was not logged keeps its last value
            values = values[last]
            values[last < 0] = np.nan if width else None
            (numbers if width else names)[field] = values
        turned = numbers.pop("relation", np.zeros((rows, 1)))[:, 0] == 2  # written as child from parent
        placed = _matrices(numbers, rows)
        placed[turned] = np.linalg.inv(placed[turned])
        for i in np.flatnonzero(any_):
            child, parent = (names[n][i] if n in names else None for n in ("child_frame", "parent_frame"))
            child = child or "tf#" + entity
            # shortcut: a frame hangs on one other frame for the whole film, the last one named; split the film when one is handed over.
            parent = parent or (self.links[child][0] if child in self.links else "tf#" + _above(entity))
            self.links[child] = (parent, self.links.get(child, (0, []))[1])
            self.links[child][1].append((int(at[i]), placed[i]))

    def world(self, frame, depth=0):
        """(frames, 4, 4), or (1, 4, 4) for what never moves."""
        if frame in self.known:
            return self.known[frame]
        if frame not in self.links or depth > 200:
            return np.eye(4)[None]
        parent, told = self.links[frame]
        told = sorted(told, key=lambda t: t[0])
        own = np.eye(4)[None]
        if told and told[-1][0] == -(2**63):
            own = told[-1][1][None]
        elif told:
            row = np.searchsorted(np.array([t for t, _ in told]), self.grid, side="right") - 1
            own = np.concatenate([np.stack([m for _, m in told]), np.eye(4)[None]])[row]  # before the first: not moved
        self.known[frame] = self.world(parent, depth + 1) @ own
        return self.known[frame]

    def of(self, entity):
        return self.own.get(entity, "tf#" + entity)


# ---------------------------------------------------------------- Shapes

def _colors(spot, count):
    """One (r, g, b) from 0 to 1 per item."""
    found = _cell(spot)
    if found is None:
        return np.tile(GRAY, (count, 1))
    found = np.asarray(found).reshape(-1).astype(np.uint32)
    rgb = np.stack([(found >> s) & 255 for s in (24, 16, 8)], 1) / 255
    return rgb[np.minimum(np.arange(count), len(rgb) - 1)]


def _smooth(vertices, faces):
    import trimesh
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    if len(faces) < 200_000:
        mesh = trimesh.graph.smooth_shade(trimesh.Trimesh(vertices, faces), angle=np.radians(35))
    return np.asarray(mesh.vertices, np.float32), np.asarray(mesh.vertex_normals, np.float32), np.asarray(mesh.faces, np.uint32)


@functools.lru_cache(maxsize=2000)
def _asset(blob, media):
    import trimesh
    kind = {"model/stl": "stl", "model/obj": "obj", "model/gltf-binary": "glb", "model/vnd.collada+xml": "dae"}.get(media) or ("glb" if blob[:4] == b"glTF" else "stl")
    scene = trimesh.load(io.BytesIO(blob), file_type=kind, force="scene")
    pieces = []
    for mesh in scene.dump():
        color = getattr(getattr(mesh.visual, "material", None), "main_color", None)
        pieces.append((*_smooth(mesh.vertices, mesh.faces), tuple(np.asarray(color[:3]) / 255) if color is not None else None))
    return pieces


@functools.lru_cache(maxsize=2000)
def _mesh(points, corners):
    vertices = np.frombuffer(points, np.float32).reshape(-1, 3)
    faces = np.frombuffer(corners, np.uint32).reshape(-1, 3) if corners else np.arange(len(vertices), dtype=np.uint32).reshape(-1, 3)
    return _smooth(vertices, faces)


def _many(shape, places, colors):
    """One shape at many (4, 4) places, joined by colour. A cloud in countless colours gets 6 steps of each."""
    vertices, normals, faces = shape
    steps = colors if len(np.unique(colors, axis=0)) <= 64 else (colors * 5).round() / 5
    out = []
    for color in np.unique(steps, axis=0):
        some = places[(steps == color).all(1)]
        points = np.einsum("nij,vj->nvi", some[:, :3, :3], vertices) + some[:, None, :3, 3]
        turned = np.einsum("nij,vj->nvi", np.linalg.inv(some[:, :3, :3]).transpose(0, 2, 1), normals)
        turned /= np.maximum(np.linalg.norm(turned, axis=2, keepdims=True), 1e-12)
        order = (faces[None] + (np.arange(len(some)) * len(vertices))[:, None, None]).reshape(-1, 3)
        out.append((points.reshape(-1, 3).astype(np.float32), turned.reshape(-1, 3).astype(np.float32), order.astype(np.uint32), tuple(color)))
    return out


def _solid(kind):
    import trimesh.creation as make
    if kind == "dot":
        return tuple(np.asarray(v, t) for v, t in (([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], np.float32), ([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], np.float32),
                     ([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]], np.uint32)))
    mesh = {"box": lambda: make.box((2, 2, 2)), "ball": lambda: make.icosphere(2), "rod": lambda: make.cylinder(1, 1, sections=24),
            "stick": lambda: make.cylinder(1, 1, sections=5), "tip": lambda: make.cone(1, 1, sections=12)}[kind]()
    return _smooth(mesh.vertices, mesh.faces)


def _between(starts, ends, radius):
    """Places that stretch a rod of length 1 between two points each."""
    way = ends - starts
    long = np.linalg.norm(way, axis=1)
    z = way / np.maximum(long, 1e-12)[:, None]
    side = np.cross(z, np.where(np.abs(z[:, 2:]) < 0.9, [0.0, 0, 1], [1.0, 0, 0]))
    x = side / np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-12)
    out = np.tile(np.eye(4), (len(way), 1, 1))
    out[:, :3, 0], out[:, :3, 1], out[:, :3, 2], out[:, :3, 3] = x * radius[:, None], np.cross(z, x) * radius[:, None], z * np.maximum(long, 1e-9)[:, None], (starts + ends) / 2
    return out


def _sizes(spot, count, usual):
    found = _cell(spot)
    if found is None:
        return np.full(count, usual)
    found = np.asarray(found, float).reshape(-1)[np.minimum(np.arange(count), np.size(found) - 1)]
    return np.where(found > 0, found, usual)  # a negative one is in screen pixels


def _draw(kind, fields, usual, most):
    """The triangles of one row of 3D data: [(vertices, normals, faces, colour), ...]."""
    get = lambda name: _cell(fields.get(name))
    if kind == "Asset3D":
        blob = get("blob")
        media = (get("media_type") or [""])[0]
        tint = tuple(_colors(fields.get("albedo_factor"), 1)[0]) if get("albedo_factor") is not None else None
        return [] if blob is None else [(*piece[:3], tint or piece[3] or GRAY) for piece in _asset(blob[0].astype(np.uint8).tobytes(), media)]
    if kind == "Mesh3D":
        points, corners = get("vertex_positions"), get("triangle_indices")
        if points is None:
            return []
        color = fields.get("albedo_factor") if get("albedo_factor") is not None else fields.get("vertex_colors")
        # shortcut: a mesh has one colour, the mean of its corners' colours; split it by colour when someone logs heat maps on meshes.
        return [(*_mesh(points.astype(np.float32).tobytes(), corners.astype(np.uint32).tobytes() if corners is not None else b""), tuple(_colors(color, len(points)).mean(0)))]
    if kind == "Points3D":
        at = get("positions")
        if at is None:
            return []
        pick = np.unique(np.linspace(0, len(at) - 1, min(len(at), most)).astype(int))
        places = np.tile(np.eye(4), (len(pick), 1, 1))
        places[:, :3, :3] *= _sizes(fields.get("radii"), len(at), usual)[pick, None, None]
        places[:, :3, 3] = at[pick]
        return _many(_solid("ball" if len(pick) <= 200 else "dot"), places, _colors(fields.get("colors"), len(at))[pick])
    if kind == "LineStrips3D":
        strips = get("strips")
        if strips is None:
            return []
        colors, radii = _colors(fields.get("colors"), len(strips)), _sizes(fields.get("radii"), len(strips), usual * 0.6)
        starts, ends, which = [], [], []
        for i, strip in enumerate(strips):
            strip = np.asarray(_thin(list(strip), max(2, most // len(strips))))
            starts.append(strip[:-1]), ends.append(strip[1:]), which.append(np.full(len(strip) - 1, i))
        which = np.concatenate(which)
        return _many(_solid("stick"), _between(np.concatenate(starts), np.concatenate(ends), radii[which]), colors[which]) if len(which) else []
    if kind == "Arrows3D":
        way = get("vectors")
        if way is None:
            return []
        start = get("origins")
        start = np.zeros_like(way) if start is None else start[np.minimum(np.arange(len(way)), len(start) - 1)]
        colors, radii = _colors(fields.get("colors"), len(way)), _sizes(fields.get("radii"), len(way), usual * 0.6)
        neck = start + way * 0.8
        tips = _between(neck, start + way, radii * 2.5)
        tips[:, :3, 3] = neck
        return _many(_solid("stick"), _between(start, neck, radii), colors) + _many(_solid("tip"), tips, colors)
    if kind == "Pinhole":
        lens, size = get("image_from_camera"), get("resolution")
        if lens is None or size is None:
            return []
        far = float(np.asarray(get("image_plane_distance") if get("image_plane_distance") is not None else usual * 40).reshape(-1)[0])
        lens, (w, h) = lens.reshape(3, 3).T, size.reshape(-1)[:2]
        corner = np.array([[(u - lens[0, 2]) / lens[0, 0] * far, (v - lens[1, 2]) / lens[1, 1] * far, far] for u, v in ((0, 0), (w, 0), (w, h), (0, h))])
        return _many(_solid("stick"), _between(np.r_[np.zeros((4, 3)), corner], np.r_[corner, np.roll(corner, -1, 0)], np.full(8, usual * 0.5)), np.tile((0.71, 0.66, 0.98), (8, 1)))
    size, solid = {"Boxes3D": ("half_sizes", "box"), "Ellipsoids3D": ("half_sizes", "ball"), "Cylinders3D": ("lengths", "rod"), "Capsules3D": ("lengths", "rod")}[kind]
    size = get(size)
    if size is None:
        return []
    count = len(size)
    placed = {n: get(n) for n in ("centers", "translations", "quaternions")}
    placed = {n: np.asarray(v)[np.minimum(np.arange(count), len(v) - 1)] for n, v in placed.items() if v is not None}
    if "rotation_axis_angles" in fields and (axis := _axis(fields["rotation_axis_angles"])) is not None:
        placed["axis"] = axis[np.minimum(np.arange(count), len(axis) - 1)]
    places = _matrices(placed, count, ("centers" if "centers" in placed else "translations", "quaternions", "axis", "-", "-"))
    colors = _colors(fields.get("colors"), count)
    if kind in ("Boxes3D", "Ellipsoids3D"):
        places[:, :3, :3] *= size[:, None, :]
        return _many(_solid(solid), places, colors)
    radii = _sizes(fields.get("radii"), count, usual)
    rods = places.copy()
    rods[:, :3, :3] *= np.c_[radii, radii, size.reshape(-1)][:, None, :]
    if kind == "Cylinders3D":
        return _many(_solid("rod"), rods, colors)
    ends = np.concatenate([places, places])  # a capsule stands on its lower ball
    ends[:count, :3, 3], rods[:, :3, 3] = places[:, :3, 3], places[:, :3, 3] + places[:, :3, 2] * size.reshape(-1, 1) / 2
    ends[count:, :3, 3] += places[:, :3, 2] * size.reshape(-1, 1)
    ends[:, :3, :3] *= np.r_[radii, radii][:, None, None]
    return _many(_solid("rod"), rods, colors) + _many(_solid("ball"), ends, np.r_[colors, colors])


SHAPES = ("Asset3D", "Mesh3D", "Points3D", "LineStrips3D", "Arrows3D", "Pinhole", "Boxes3D", "Ellipsoids3D", "Cylinders3D", "Capsules3D")


# ---------------------------------------------------------------- Pictures

def _picture(kind, fields):
    """One row as a Pillow picture."""
    from PIL import Image
    if kind.startswith("Encoded"):
        blob = _cell(fields.get("blob"))
        if blob is None:
            return None
        picture = Image.open(io.BytesIO(blob[0].astype(np.uint8).tobytes()))
        if kind == "EncodedDepthImage":
            return _depth(np.asarray(picture, float))
        return picture.convert("RGB")
    buffer, told = _cell(fields.get("buffer")), _cell(fields.get("format"))
    if buffer is None or told is None:
        return None
    told, raw = told[0], buffer[0].astype(np.uint8)
    w, h = told["width"], told["height"]
    types = {6: np.uint8, 4: np.uint8, 7: np.int8, 5: np.uint16, 8: np.uint32, 10: np.float16, 11: np.float32, 12: np.float64}
    kinds = {1: 1, 2: 3, 3: 4, 4: 3, 5: 4}  # gray, RGB, RGBA, BGR, BGRA
    if told.get("pixel_format") is not None:
        return None  # a camera's own packed colours: log it with .compress()
    number, model = np.dtype(types.get(told.get("channel_datatype"), np.uint8)), told.get("color_model") or 1
    array = np.frombuffer(raw.tobytes(), number).reshape(h, w, -1)
    if kind in ("DepthImage", "SegmentationImage"):
        return _depth(array[..., 0].astype(float))
    if kinds.get(model) != array.shape[2]:
        return None
    if number != np.uint8:
        array = np.clip(array.astype(float) * (255 if array.dtype.kind == "f" else 255 / np.iinfo(number).max), 0, 255).astype(np.uint8)
    array = array[..., [2, 1, 0]] if model in (4, 5) else array[..., :3]
    return Image.fromarray(array[..., 0] if array.shape[2] == 1 else array).convert("RGB")


def _depth(array):
    """Near is light, far is dark, what was not measured is black."""
    from PIL import Image
    there = np.isfinite(array) & (array > 0)
    low, high = np.percentile(array[there], [1, 99]) if there.any() else (0, 1)
    return Image.fromarray(np.where(there, 255 - 215 * np.clip((array - low) / max(high - low, 1e-12), 0, 1), 0).astype(np.uint8)).convert("RGB")


def _video(kinds):
    """(time, picture) of a video that was logged whole, with the moments its frames belong to, or packet by packet."""
    import av
    if "AssetVideo" in kinds:
        blob = next((b for _, fields in _rows(kinds["AssetVideo"]) if (b := _cell(fields.get("blob"))) is not None), None)
        shown = [(when, int(np.asarray(v).reshape(-1)[0])) for when, fields in _rows(kinds.get("VideoFrameReference")) if when is not None and (v := _cell(fields.get("timestamp"))) is not None]
        if blob is None or not shown:
            return
        shown, k = _thin(shown, PICTURES), 0
        with av.open(io.BytesIO(blob[0].astype(np.uint8).tobytes())) as film:
            last = None
            for frame in film.decode(video=0):
                while k < len(shown) and last is not None and frame.time * 1e9 > shown[k][1] + 1:
                    yield shown[k][0], last.to_image()
                    k += 1
                last = frame
            for when, _ in shown[k:]:
                yield when, last.to_image()
        return
    rows = _rows(kinds["VideoStream"])
    names = {0x61766331: "h264", 0x68766331: "hevc", 0x61763031: "av1"}
    codec = next((names.get(int(np.asarray(c).reshape(-1)[0])) for _, fields in rows if (c := _cell(fields.get("codec"))) is not None), None)
    packets = [(when, _cell(fields.get("sample"))) for when, fields in rows if when is not None]
    if not codec:
        return
    reader, every = av.CodecContext.create(codec, "r"), max(1, -(-len(packets) // PICTURES))
    for i, (when, sample) in enumerate(packets):
        if sample is not None:
            for frame in reader.decode(av.Packet(sample[0].astype(np.uint8).tobytes())):
                if i % every == 0:
                    yield when, frame.to_image()


# ---------------------------------------------------------------- The film

def _lane(times, values):
    """A line of at most POINTS points that still has every peak."""
    if len(values) <= POINTS:
        return times, values
    pick = {0, len(values) - 1}
    for part in np.array_split(np.arange(len(values)), POINTS // 2):
        some = values[part]
        if np.isfinite(some).any():
            pick |= {part[np.nanargmin(some)], part[np.nanargmax(some)]}
    pick = sorted(pick)
    return times[pick], values[pick]


def _signals(entity, kinds):
    rows = [(when, _cell(fields.get("scalars"))) for when, fields in _rows(kinds["Scalars"])]
    rows = [(when, np.asarray(v, float).reshape(-1)) for when, v in rows if when is not None and v is not None]
    if not rows:
        return
    wide = max(len(v) for _, v in rows)
    table = np.full((len(rows), wide), np.nan)
    for i, (_, v) in enumerate(rows):
        table[i, :len(v)] = v
    names = next((n for _, fields in _rows(kinds.get("SeriesLines")) if (n := _cell(fields.get("names")))), [])
    told = {name: _cell(spot) for _, fields in _rows(kinds.get("")) for name, spot in fields.items() if name in ("unit", "limit")}
    told = {name: str(value[0]) for name, value in told.items() if value is not None}
    if wide > 16:
        with np.errstate(all="ignore"):
            columns = {f"{entity}/largest of {wide}": np.nanmax(table, 1), f"{entity}/mean of {wide}": np.nanmean(table, 1)}
    elif wide > 1:
        columns = {f"{entity}/{names[i] if i < len(names) else i}": table[:, i] for i in range(wide)}
    else:
        columns = {entity: table[:, 0]}
    when = np.array([w for w, _ in rows], np.int64)
    if wide > 1:
        told["of"] = entity.strip("/")
    for name, values in columns.items():
        yield name.strip("/"), *_lane(when, values), told


def convert(path, out="recording.glb"):
    """Writes the film, and its pictures to recording/ beside it. Returns one line on what is in it."""
    from PIL import Image

    data, (line, kind), facts = read(path)
    out = Path(out)
    rate = 1e9 if kind != "step" else 30.0  # a step has no length: 30 of them play in a second
    moments = [when for kinds in data.values() for parts in kinds.values() for when, _ in parts if when is not None]
    if not moments and not data:
        raise ValueError(f"{path} holds no recording yet.")
    begin, end = (min(int(m.min()) for m in moments), max(int(m.max()) for m in moments)) if moments else (0, 1)
    seconds = lambda t: round(max(0, int(t) - begin) / rate, 6)
    length = max(seconds(end), 1e-3)
    moved = [when for kinds in data.values() for when, _ in kinds.get("Transform3D", ()) if when is not None]
    grid = np.array(_thin(list(np.unique(np.concatenate([np.array([begin, end]), *moved]))), FRAMES), np.int64)
    frames = Frames(data, grid)

    # How large a dot or a line without a size is: by how far the scene reaches.
    spread = [m[:, :3, 3] for e, kinds in data.items() if set(kinds) & set(SHAPES) for m in [frames.world(frames.of(e))]]
    for kinds in data.values():
        for shape, field in (("Points3D", "positions"), ("Mesh3D", "vertex_positions")):
            for _, fields in kinds.get(shape, ())[:1]:
                if field in fields and len(fields[field]) and (v := _cell((fields[field], 0))) is not None:
                    spread.append(v[np.isfinite(v).all(1)])
    spread = np.concatenate(spread) if spread else np.zeros((1, 3))
    usual = max(float(np.linalg.norm(np.ptp(spread, axis=0))) * 0.003, 1e-5) if len(spread) else 0.003

    signals, pictures, logs, hidden, missing, solids = [], [], [], [], set(), []
    folder = out.parent / "recording"
    mark = hashlib.sha1(f"{Path(path).resolve()}{begin}{line}".encode()).hexdigest()[:8]
    for old in folder.glob("*-*") if folder.is_dir() else ():
        if old.is_dir() and re.fullmatch(r"\d+-[0-9a-f]{8}", old.name) and not old.name.endswith(mark):
            shutil.rmtree(old)  # of another recording
    for number, (entity, kinds) in enumerate(sorted(data.items())):
        name = re.sub(r"\\(.)", r"\1", entity).strip("/")  # a space is written "\ " in a path
        for shape in SHAPES:
            rows = _rows(kinds.get(shape))
            always = [r for r in rows if r[0] is None]
            rows = always[-1:] or _thin(rows, VERSIONS)
            if not rows:
                continue
            poses = _instances(kinds.get("InstancePoses3D"))
            versions = []
            for i, (when, fields) in enumerate(rows):
                pieces = _draw(shape, fields, usual, DOTS // len(rows))
                if poses is not None:
                    pieces = [p for v, n, f, c in pieces for p in _many((v, n, f), poses, np.tile(c, (len(poses), 1)))]
                versions.append((None if when is None else seconds(when), None if i + 1 == len(rows) else seconds(rows[i + 1][0]), pieces))
            if any(pieces for *_, pieces in versions):
                solids.append((name or "world", frames.of(entity), versions))
                if re.search(r"(^|/)collision", name):
                    hidden.append(name)
        if "Scalars" in kinds:
            for label, when, values, told in _signals(name, kinds):
                signals.append({"name": label, **told, "times": [seconds(t) for t in when], "values": [None if not np.isfinite(v) else float(f"{v:.7g}") for v in values]})
        for text in ("TextLog", "TextDocument"):
            told = []
            for when, fields in _rows(kinds.get(text)):
                if words := _cell(fields.get("text")):
                    level = _cell(fields.get("level"))
                    told.append((0 if when is None else seconds(when), str(level[0]).upper() if level else "", str(words[0])[:2000]))
            if told:
                told = told[-5000:]
                logs.append({"name": name or "log", "times": [t[0] for t in told], "levels": [t[1] for t in told], "texts": [t[2] for t in told]})
        shots = None
        if "AssetVideo" in kinds or "VideoStream" in kinds:
            shots = _video(kinds)
        elif image := next((k for k in ("Image", "EncodedImage", "DepthImage", "EncodedDepthImage", "SegmentationImage") if k in kinds), None):
            have = [r for r in _rows(kinds[image]) if ("blob" if image.startswith("Encoded") else "buffer") in r[1]]
            shots = ((when, functools.partial(_picture, image, fields)) for when, fields in _thin(have, PICTURES))
        if shots is not None:
            here, times, files = folder / f"{number}-{mark}", [], []
            for when, picture in shots:
                file = here / f"{when or 0}.jpg"
                if not file.is_file():  # while it is still being recorded only the new ones are made
                    picture = picture() if callable(picture) else picture
                    if picture is None:
                        missing.add(image)
                        continue
                    here.mkdir(parents=True, exist_ok=True)
                    picture.thumbnail((WIDE, WIDE), Image.Resampling.LANCZOS)
                    picture.save(file, quality=86)
                times.append(0 if when is None else seconds(when))
                files.append(f"recording/{here.name}/{file.name}")
            if files:
                pictures.append({"name": name or "picture", "times": times, "files": files})
        missing |= {k for k in kinds if k and k not in SHAPES and not SKIP.match(k) and k not in ("Transform3D", "Scalars", "TextLog", "TextDocument", "Image", "EncodedImage", "DepthImage", "EncodedDepthImage", "SegmentationImage", "AssetVideo", "VideoStream", "VideoFrameReference")}

    up = next((v for e in ("/", *sorted(data)) for _, fields in _rows(data.get(e, {}).get("ViewCoordinates")) if (v := _cell(fields.get("xyz"))) is not None), None)
    up = [int(v) for v in np.asarray(up).reshape(-1)] if up is not None else []
    told = {"times": [0, round(length, 6)], "signals": signals, "images": pictures, "logs": logs, "facts": facts, "hidden": hidden, "missing": sorted(missing),
            **({"steps": {"name": line, "rate": rate, "first": begin}} if kind == "step" else {})}
    _write(out, solids, frames, [seconds(t) for t in grid], length, up, told)
    said = f"{out.name}: {length:.2f} s, {len(solids)} shapes, {len(signals)} signals, {len(pictures)} picture streams, {sum(len(l['texts']) for l in logs)} log lines."
    return said + (f" Not shown: {', '.join(sorted(missing))}." if missing else "")


def _instances(parts):
    """The places one shape is repeated at."""
    if not parts:
        return None
    if not (rows := _rows(parts)):
        return None
    fields = rows[-1][1]
    found = {n: _cell(fields.get(n)) for n in ("translations", "quaternions", "scales", "mat3x3")}
    if "rotation_axis_angles" in fields:
        found["axis"] = _axis(fields["rotation_axis_angles"])
    found = {n: v for n, v in found.items() if v is not None}
    count = max((len(v) for v in found.values()), default=0)
    return _matrices({n: v[np.minimum(np.arange(count), len(v) - 1)] for n, v in found.items()}, count, ("translations", "quaternions", "axis", "scales", "mat3x3")) if count else None


def _write(path, solids, frames, clock, length, up, told):
    """A GLB: one node per frame that carries its movement, and under it the shapes that stand in it."""
    data, views, accessors, meshes, materials, nodes, samplers, channels = bytearray(), [], [], [], [], [], [], []
    colors, stored = {}, {}
    root = {1: [0, 0, 0, 1], 2: [1, 0, 0, 0]}[up[1]] if len(up) == 3 and up[1] in (1, 2) else [0.5**0.5, 0, 0, 0.5**0.5] if len(up) == 3 and up[2] == 2 else [-(0.5**0.5), 0, 0, 0.5**0.5]
    nodes.append({"name": "Scene", "rotation": root, "children": []})

    def put(array, kind, bounds=False):
        key = (kind, array.dtype.str, hashlib.sha1(array.tobytes()).digest())
        if key not in stored:
            views.append({"buffer": 0, "byteOffset": len(data), "byteLength": array.nbytes})
            data.extend(array.tobytes())
            accessors.append({"bufferView": len(views) - 1, "componentType": 5125 if array.dtype == np.uint32 else 5126, "count": len(array), "type": kind})
            stored[key] = len(accessors) - 1
        if bounds:
            accessors[stored[key]].update(min=np.atleast_1d(array.min(0)).tolist(), max=np.atleast_1d(array.max(0)).tolist())
        return stored[key]

    def paint(color):
        key = tuple(round(float(c) ** 2.2, 4) for c in color)  # the file wants light, not screen values
        if key not in colors:
            colors[key] = len(materials)
            materials.append({"pbrMetallicRoughness": {"baseColorFactor": [*key, 1.0], "metallicFactor": 0, "roughnessFactor": 0.85}})
        return colors[key]

    def move(node, what, times, values, kind, way="LINEAR"):
        samplers.append({"input": put(np.asarray(times, np.float32), "SCALAR", True), "output": put(np.asarray(values, np.float32), kind), "interpolation": way})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": what}})

    # Keeps the length of the film, also when nothing in it moves.
    nodes[0]["children"].append(1)
    nodes.append({"name": "Clock"})
    move(1, "translation", [0, length], np.zeros((2, 3)), "VEC3")
    stands = {}
    for name, frame, versions in solids:
        if frame not in stands:
            world = frames.world(frame)
            # shortcut: the size of a frame is that of its first moment; animate it when someone logs shapes that grow.
            size = np.maximum(np.linalg.norm(world[0, :3, :3], axis=0), 1e-9)
            turn = world[:, :3, :3] / np.maximum(np.linalg.norm(world[:, :3, :3], axis=1, keepdims=True), 1e-9)
            size = size * (np.sign(np.linalg.det(turn[0])) or 1)
            quaternion = _quaternions(turn * (np.sign(np.linalg.det(turn[0])) or 1))
            flips = np.cumprod(np.r_[1, np.where((quaternion[1:] * quaternion[:-1]).sum(1) < 0, -1, 1)])
            quaternion = quaternion * flips[:, None]
            stands[frame] = len(nodes)
            nodes[0]["children"].append(len(nodes))
            nodes.append({"name": frame.removeprefix("tf#/"), "translation": world[0, :3, 3].tolist(), "rotation": quaternion[0].tolist(), "scale": size.tolist(), "children": []})
            for what, values, kind in (("translation", world[:, :3, 3], "VEC3"), ("rotation", quaternion, "VEC4")):
                if len(values) == len(clock) and np.ptp(values, axis=0).max() > 1e-9:
                    move(stands[frame], what, clock, values, kind)
        for first, last, pieces in versions:
            if not pieces:
                continue
            meshes.append({"primitives": [{"attributes": {"POSITION": put(v, "VEC3", True), "NORMAL": put(n, "VEC3")}, "indices": put(f.reshape(-1), "SCALAR"), "material": paint(c)} for v, n, f, c in pieces]})
            nodes[stands[frame]]["children"].append(len(nodes))
            nodes.append({"name": name, "mesh": len(meshes) - 1})
            if first is None:
                continue
            # A shape that is logged again takes the place of the one before.
            turns = [(0.0, 0.0)] if first > 0 else []
            turns += [(first, 1.0)] + ([(last, 0.0)] if last is not None and last > first else [])
            if turns != [(0, 1.0)]:
                move(len(nodes) - 1, "scale", [t for t, _ in turns], [[s] * 3 for _, s in turns], "VEC3", "STEP")
    for node in nodes:
        if node.get("children") == []:
            del node["children"]
    doc = {"asset": {"version": "2.0", "generator": "OpenVertical"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(data)}],
           **({"meshes": meshes, "materials": materials} if meshes else {}), "animations": [{"name": "Recording", "samplers": samplers, "channels": channels, "extras": told}]}
    text = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
    text += b" " * (-len(text) % 4)
    data += b"\0" * (-len(data) % 4)
    fresh = Path(path).with_suffix(".tmp")
    with open(fresh, "wb") as file:
        file.write(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(data)))
        file.write(struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(data), b"BIN\0") + data)
    for wait in (0.05, 0.1, 0.2, 0.5, 1, 2, None):
        try:
            return os.replace(fresh, path)
        except PermissionError:  # Windows, while the app reads the one before
            if wait is None:
                raise
            time.sleep(wait)


# ---------------------------------------------------------------- While it is being recorded

def start(name="recording", path="recording.rrd"):
    """Logs to `path`, and keeps recording.glb up to date until this script ends."""
    import rerun as rr
    rr.init(name)
    rr.save(path)
    helper = subprocess.Popen([sys.executable, __file__, path, "--follow"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    over = threading.Event()

    def ask():
        pause, seen = 2.0, None
        while not over.wait(pause):
            if (size := os.path.getsize(path) if os.path.exists(path) else 0) in (0, seen):
                continue
            seen, begun = size, time.monotonic()
            try:
                helper.stdin.write("now\n")
                helper.stdin.flush()
                if not helper.stdout.readline():
                    return
            except (OSError, ValueError):
                return
            pause = max(2.0, 4 * (time.monotonic() - begun))  # a large one must not take the computer from the work itself
    asking = threading.Thread(target=ask, daemon=True)
    asking.start()

    def finish():
        over.set()
        rr.disconnect()
        asking.join()
        print(helper.communicate()[0].strip())
    atexit.register(finish)
    return rr


def _follow(path):
    """One update for every line it is sent, and the last one when nobody sends any more, also because the script crashed."""
    out = Path(path).with_name("recording.glb")
    warnings.filterwarnings("ignore", message=".*no footer.*")  # it is still being written
    for _ in sys.stdin:
        try:
            convert(path, out)
        except Exception:  # half-written, or nothing in it yet; the last time says so if it stays that way
            pass
        print(flush=True)
    print(convert(path, out))


def _cameras():
    """The pictures that the app hands on from the cameras of a real robot (packets of ovcamera.py, on stdin)."""
    sys.path.insert(0, str(Path(__file__).parent))
    import ovcamera
    rr, begin = start("cameras"), None
    sys.stdout.write("ready\n")
    sys.stdout.flush()
    for place, at, data in ovcamera.packets(sys.stdin.buffer):
        begin = at if begin is None else begin
        rr.set_time("time", duration=max(0.0, at - begin))
        if place:
            rr.log(f"camera/{ovcamera.PLACES[place - 1]}", rr.EncodedImage(contents=data, media_type="image/jpeg"))
        else:
            rr.log("events", rr.TextLog(**json.loads(data)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if "--follow" in sys.argv:
        _follow(sys.argv[1])
    elif sys.argv[1] == "--cameras":
        _cameras()
    else:
        print(convert(sys.argv[1]))
