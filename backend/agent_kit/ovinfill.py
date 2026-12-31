"""Infill where the load goes: a printed part, the faces it is held at and the forces on it become a map of how dense the inside has to be.

    uv run ovinfill.py FOLDER        reads part.npz and loads.json, writes zone_*.stl, infill.json, infill_stress.glb, infill_map.glb
    uv run ovinfill.py               checks itself against beams with a known answer

The part is meshed with quadratic tetrahedra (P2). Its walls are solid plastic, the rest is gyroid infill whose stiffness and strength follow
from its density. The infill gets as dense as the stress asks for, the stress is computed again, and so on until the density stays. Then the
inside is split into a few zones, each with the density its most loaded place needs.

The idea, faces and forces in and zones for the slicer out, is that of Strecs3D (Tomohiro Taniguchi, BSD-3-Clause,
https://github.com/tomohiron907/Strecs3D). Written anew; what differs is measured in `STIFF` and `STRONG` and computed over several rounds.

    ovinfill.faces(tris, labels)     the faces of a part that a person would click on, needs numpy only, like `scene`
"""

import json
from pathlib import Path
import struct
import sys
import zlib

import numpy as np

if __package__:
    from . import ovfield
else:
    import ovfield

# Stiffness and strength in MPa along the layers, from the data sheets of Bambu Lab (ISO 527 on printed bars).
PLASTICS = {"PLA": (2580, 35), "PETG": (2780, 51), "ABS": (2200, 33), "ASA": (2450, 37), "PC": (2110, 55)}
POISSON = 0.35
BOND = 0.5  # layers hold on to each other about half as well: PETG 0.49, ABS 0.55, PLA 0.23 to 0.63 (Mukras and Omar 2027)
LOW, HIGH = 0.10, 0.80  # thinner gyroid leaves the top open, denser one is weaker for its weight than walls are
ROUNDS, ZONES, TETS = 8, 4, 30000
FINE = 0.7  # edge of a tetrahedron in mean thicknesses: on a bracket 1.0 gave 14.8 % infill on average and 1.36 mm of bending, 0.7 gave 15.4 % and 1.38 mm in twice the time
STRESS = ("#1d4ed8", "#0284c7", "#10b981", "#eab308", "#ef4444")
AMOUNT = ("#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725")
HELD, PUSHED, PLAIN = "#14b8a6", "#ef4444", "#c9d1db"


def STIFF(d):
    """Share of the stiffness of solid plastic: Bean, Vel, Lopez-Anido 2025 (doi 10.1007/s40964-025-01200-7), equation 8 with the numbers for the modulus."""
    return d - (1 - d) ** 0.77 * d ** 1.2


def STRONG(d):
    """Share of the strength. Through the gyroids Netto, Sardinha, Leite broke in 2024 (9 to 40 % full) and, above 50 %, the equation of Bean 2025."""
    return d ** 2.2


# ---- What a person clicks on. numpy only: the app uses this part directly.

def _groups(n, a, b):
    """Which of n things hang together by the pairs a-b: the lowest number in the group, for each."""
    name = np.arange(n)
    while True:
        old, low = name.copy(), np.minimum(name[a], name[b])
        np.minimum.at(name, a, low)
        np.minimum.at(name, b, low)
        name = name[name]
        if (name == old).all():
            return name


def faces(tris, labels=None):
    """A number from 0 for the face each triangle belongs to. `labels` tells the faces of a CAD file apart; a file made of a bare mesh has
    none, and then a face ends where the surface bends sharply or a flat place meets a round one."""
    many = 0 if labels is None else len(np.unique(labels))
    if not 1 < many < len(tris):
        spot = np.unique(np.round(tris.reshape(-1, 3), 4), axis=0, return_inverse=True)[1].reshape(-1, 3)
        normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        area = np.linalg.norm(normal, axis=1)
        normal /= np.maximum(area, 1e-30)[:, None]
        edge = np.sort(spot[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
        long = np.linalg.norm(tris - np.roll(tris, -1, 1), axis=2).ravel()
        order = np.lexsort(edge.T)
        same = (edge[order[1:]] == edge[order[:-1]]).all(1)
        one, two = order[:-1][same], order[1:][same]
        a, b, long = one // 3, two // 3, long[one]
        bend = np.degrees(np.arccos(np.clip((normal[a] * normal[b]).sum(1), -1, 1)))
        flat = _groups(len(tris), a[bend < 0.5], b[bend < 0.5])
        # Strips of a round face are about as wide as their neighbours, a flat face beside a fillet is much wider.
        wide = np.bincount(flat, area, len(tris))
        wa, wb = wide[flat[a]] / np.maximum(long, 1e-9), wide[flat[b]] / np.maximum(long, 1e-9)
        soft = (bend < 0.5) | (bend < 35) & (np.maximum(wa, wb) < 3 * np.minimum(wa, wb))
        labels = _groups(len(tris), a[soft], b[soft])
    return np.unique(labels, return_inverse=True)[1]


def _rgb(ink):
    return tuple(int(ink[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _png(inks):
    """The colours of a scale as a picture: from the first at the left to the last at the right."""
    at = np.linspace(0, len(inks) - 1, 256)
    row = np.stack([np.interp(at, np.arange(len(inks)), [255 * _rgb(k)[i] for k in inks]) for i in range(3)], 1).round().astype(np.uint8).tobytes()
    piece = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + piece(b"IHDR", struct.pack(">IIBBBBB", 256, 2, 8, 2, 0, 0, 0)) + piece(b"IDAT", zlib.compress((b"\0" + row) * 2)) + piece(b"IEND", b"")


class Scene:
    """A GLB of parts in mm with z up. A part with `at` (0 to 1 for every point) wears the scale `inks`; one with `during` is only there in that time."""

    def __init__(self, inks=None):
        self.body, self.views, self.accessors, self.nodes, self.meshes, self.materials = bytearray(), [], [], [], [], []
        self.doc, self.once = {}, {}
        if inks:
            picture = _png(inks)
            self.views.append({"buffer": 0, "byteOffset": 0, "byteLength": len(picture)})
            self.body += picture
            self.doc = {"images": [{"mimeType": "image/png", "bufferView": 0}], "samplers": [{"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071}], "textures": [{"source": 0, "sampler": 0}]}

    def _add(self, data, kind):
        self.body += b"\0" * (-len(self.body) % 4)
        self.views.append({"buffer": 0, "byteOffset": len(self.body), "byteLength": data.nbytes})
        self.accessors.append({"bufferView": len(self.views) - 1, "componentType": 5125 if data.dtype.kind == "u" else 5126, "count": len(data), "type": kind})
        self.body += data.tobytes()
        return len(self.accessors) - 1

    def _shared(self, array, turned, kind):
        """The moments of a film have the same normals and triangles: written once. The array is kept, so that its id stays its own."""
        if id(array) not in self.once:
            self.once[id(array)] = array, self._add(turned(array), kind)
        return self.once[id(array)][1]

    def part(self, name, points, normals, triangles, ink=PLAIN, at=None, clear=1.0, during=None):
        if not len(triangles):
            return
        up = lambda p: np.stack([p[:, 0], p[:, 2], -p[:, 1]], 1).astype("<f4")
        spots = up(np.asarray(points) * 0.001)
        attributes = {"POSITION": self._add(spots, "VEC3"), "NORMAL": self._shared(normals, up, "VEC3")}
        self.accessors[attributes["POSITION"]] |= {"min": spots.min(0).tolist(), "max": spots.max(0).tolist()}
        look = {"baseColorFactor": [*((1, 1, 1) if at is not None else (((v + 0.055) / 1.055) ** 2.4 for v in _rgb(ink))), clear], "metallicFactor": 0, "roughnessFactor": 0.6}
        if at is not None:
            attributes["TEXCOORD_0"] = self._add(np.stack([(np.clip(at, 0, 1) * 255 + 0.5) / 256, np.full(len(points), 0.5)], 1).astype("<f4"), "VEC2")
            look["baseColorTexture"] = {"index": 0}
        self.materials.append({"doubleSided": True, "pbrMetallicRoughness": look} | ({"alphaMode": "BLEND"} if clear < 1 else {}))
        self.meshes.append({"primitives": [{"attributes": attributes, "indices": self._shared(triangles, lambda t: t.astype("<u4").ravel(), "SCALAR"), "material": len(self.materials) - 1}]})
        node = {"name": name, "mesh": len(self.meshes) - 1}
        if during:
            node["extras"] = {"grows": {"at": [float(t) for t in during], "count": [3 * len(triangles), 0]}}
        self.nodes.append(node)

    def write(self, path, length=None):
        doc = {"asset": {"version": "2.0", "generator": "ovinfill"}, "scene": 0, "scenes": [{"nodes": list(range(len(self.nodes)))}], "nodes": self.nodes, "meshes": self.meshes, "materials": self.materials} | self.doc
        if length:  # a film needs something that moves, if only by nothing
            times = self._add(np.array([0, length], "<f4"), "SCALAR")
            self.accessors[times] |= {"min": [0.0], "max": [float(length)]}
            doc["animations"] = [{"channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}}], "samplers": [{"input": times, "output": self._add(np.zeros((2, 3), "<f4"), "VEC3"), "interpolation": "LINEAR"}]}]
        self.body += b"\0" * (-len(self.body) % 4)
        ovfield._write(Path(path), doc | {"accessors": self.accessors, "bufferViews": self.views, "buffers": [{"byteLength": len(self.body)}]}, self.body, False)


def _arrow(tip, way, long):
    """A round arrow that ends at `tip`: points, normals, triangles."""
    way = np.asarray(way, float)
    side = np.cross(way, np.eye(3)[np.abs(way).argmin()])
    side /= np.linalg.norm(side)
    turn = np.linspace(0, 2 * np.pi, 33)[:-1]
    ring = np.cos(turn)[:, None] * side + np.sin(turn)[:, None] * np.cross(way, side)
    stops = [(-1.0, 0.0), (-1.0, 0.022), (-0.25, 0.022), (-0.25, 0.065), (0.0, 0.0)]  # along the arrow and away from it, in arrows
    points = np.concatenate([tip + long * (way * z + ring * max(r, 1e-6)) for z, r in stops])
    a = np.arange(32)
    b = (a + 1) % 32
    tris = np.concatenate([np.concatenate([np.stack([a, b, b + 32], 1), np.stack([a, b + 32, a + 32], 1)]) + 32 * k for k in range(len(stops) - 1)])
    used, normals, tris = ovfield._rounded(points, tris[:, ::-1])
    return points[used], normals, tris


def scene(path, tris, face, held, forces):
    """The part with every face as a part of its own, the held ones and the pushed ones in their colours, and an arrow for each force."""
    film = Scene()
    points, order = np.unique(np.round(tris.reshape(-1, 3), 4), axis=0, return_inverse=True)
    used, normals, order = ovfield._rounded(points, order.reshape(-1, 3))
    points, pushed = points[used], {f["face"] for f in forces}
    turn = np.argsort(face, kind="stable")
    for k, one in enumerate(np.split(turn, np.flatnonzero(np.diff(face[turn])) + 1)):
        own, short = np.unique(order[one], return_inverse=True)
        film.part(f"Face {k + 1}", points[own], normals[own], short.reshape(-1, 3), HELD if k in held else PUSHED if k in pushed else PLAIN)
    long = 0.35 * float(np.linalg.norm(np.ptp(points, axis=0)))
    for f in forces:
        way = np.array(f["way"], float)
        tip = np.array(f["at"], float)
        film.part(f"Force {f['newtons']:g} N", *_arrow(tip if f["into"] else tip + long * way, way, long), PUSHED)
    film.write(path)


# ---- The computation. From here on scipy, pyamg, pytetwild and scikit-image are needed.

EDGES = np.array([(0, 1), (1, 2), (0, 2), (0, 3), (1, 3), (2, 3)])


def _inside():
    """32 places in a tetrahedron: four in each of the eight it can be cut into, so that a thin wall across it is felt."""
    corner = np.vstack([np.eye(4), (np.eye(4)[EDGES[:, 0]] + np.eye(4)[EDGES[:, 1]]) / 2])
    small = [(0, 4, 6, 7), (4, 1, 5, 8), (6, 5, 2, 9), (7, 8, 9, 3), (6, 8, 4, 5), (6, 8, 5, 9), (6, 8, 9, 7), (6, 8, 7, 4)]
    a, b = 0.5854101966249685, 0.1381966011250105
    return np.concatenate([np.full((4, 4), b) @ corner[list(s)] + (a - b) * corner[list(s)] for s in small])


def _slopes(bary):
    """How each of the 10 shape functions changes with each of the 4 corner coordinates: (places, 10, 4)."""
    out = np.zeros((len(bary), 10, 4))
    for i in range(4):
        out[:, i, i] = 4 * bary[:, i] - 1
    for k, (a, b) in enumerate(EDGES):
        out[:, 4 + k, a], out[:, 4 + k, b] = 4 * bary[:, b], 4 * bary[:, a]
    return out


def _shape(bary):
    return np.concatenate([bary * (2 * bary - 1), 4 * bary[..., EDGES[:, 0]] * bary[..., EDGES[:, 1]]], -1)


class Body:
    """The tetrahedra, what is wall and what is infill in them, and the solver."""

    def __init__(self, tris, face, skin, tets=TETS):
        import pytetwild
        from scipy.spatial import cKDTree

        normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        area = np.linalg.norm(normal, axis=1) / 2
        volume = np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6
        long, thick = float(np.linalg.norm(np.ptp(tris, axis=(0, 1)))), 2 * volume / area.sum()
        if not volume > 0:
            raise ValueError("This part is not a closed solid.")
        self.edge = float(min(long / 25, max(FINE * thick, (8.5 * volume / tets) ** (1 / 3))))
        spots, order = np.unique(np.round(tris.reshape(-1, 3), 5), axis=0, return_inverse=True)
        x, cells = pytetwild.tetrahedralize(spots, order.reshape(-1, 3).astype(np.int32), edge_length_abs=self.edge, epsilon=float(np.clip(0.05 * thick / long, 1e-3, 2e-3)), stop_energy=20, num_opt_iter=25)
        used, cells = np.unique(cells, return_inverse=True)
        x, cells = np.asarray(x, float)[used], cells.reshape(-1, 4)
        if abs(self._volumes(x, cells).sum() / volume - 1) > 0.03:
            raise ValueError("This part could not be meshed: its surface has gaps or overlaps.")
        back = np.einsum("ij,ij->i", np.cross(x[cells[:, 1]] - x[cells[:, 0]], x[cells[:, 2]] - x[cells[:, 0]]), x[cells[:, 3]] - x[cells[:, 0]]) < 0
        cells[back] = cells[back][:, [0, 2, 1, 3]]
        self.x, self.cells, self.volumes = x, cells, self._volumes(x, cells)
        rows, place = np.unique(np.sort(cells[:, EDGES].reshape(-1, 2), 1), axis=0, return_inverse=True)
        self.nodes = np.vstack([x, x[rows].mean(1)])
        self.ten = np.hstack([cells, len(x) + place.reshape(-1, 6)])
        ones = np.ones((len(cells), 4, 4))
        ones[:, :, 1:] = x[cells]
        self.lean = np.linalg.inv(ones)[:, 1:].transpose(0, 2, 1)  # how each corner coordinate changes along x, y, z

        # Where the wall ends: distances to places on the surface, and from there to the plane of their triangle.
        n = np.maximum(1, np.ceil(area / (0.7 * skin) ** 2)).astype(int)
        n = np.maximum(1, n * min(1, 2e6 / n.sum())).astype(int)
        own = np.repeat(np.arange(len(tris)), n)
        u, v = np.random.default_rng(0).random((2, len(own)))
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        self.spots = tris[own, 0] + u[:, None] * (tris[own, 1] - tris[own, 0]) + v[:, None] * (tris[own, 2] - tris[own, 0])
        self.face = face[own]
        unit = normal[own] / np.maximum(2 * area[own], 1e-30)[:, None]
        tree = self.tree = cKDTree(self.spots)
        self.bary = _inside()
        self.at = np.einsum("qk,ekd->eqd", self.bary, x[cells])
        away, near = tree.query(self.at.reshape(-1, 3), workers=-1)
        flat = np.abs(((self.at.reshape(-1, 3) - self.spots[near]) * unit[near]).sum(1))
        away = np.where(away < 3 * skin, np.minimum(away, flat), away).reshape(len(cells), -1)
        soft = min(self.edge / 3, skin)
        self.wall = np.clip((skin - away) / soft + 0.5, 0, 1)  # how much of the material here is wall

        outside = ovfield.skin(cells)
        near = tree.query(x[outside].mean(1))[1]
        self.outside, self.outside_face = outside, self.face[near]
        self.unit, self.near = unit, near
        self.solver = None

    @staticmethod
    def _volumes(x, cells):
        a, b, c, d = x[cells.T]
        return np.abs(np.einsum("ij,ij->i", np.cross(b - a, c - a), d - a)) / 6

    def patch(self, label):
        """The outside triangles of a face, at least one."""
        found = np.flatnonzero(self.outside_face == label)
        if not len(found):
            middle = self.spots[self.face == label].mean(0)
            found = np.linalg.norm(self.x[self.outside].mean(1) - middle, axis=1).argsort()[:1]
        return found

    def _sides(self, corners):
        """The six nodes of outside triangles: the corners, then the middles of 0-1, 1-2, 2-0."""
        if not hasattr(self, "middles"):
            n = len(self.x)
            pair = np.sort(self.cells[:, EDGES].reshape(-1, 2), 1)
            key, first = np.unique(pair[:, 0] * n + pair[:, 1], return_index=True)
            self.middles = key, self.ten[:, 4:].ravel()[first]
        key, node = self.middles
        two = np.sort(corners[:, [[0, 1], [1, 2], [2, 0]]], -1)
        return np.hstack([corners, node[np.searchsorted(key, two[..., 0] * len(self.x) + two[..., 1])]])

    def held(self, labels):
        return np.unique(self._sides(self.outside[np.concatenate([self.patch(k) for k in labels])]))

    def load(self, forces):
        """The force on every node: spread evenly over a face, or round the place that was clicked."""
        out = np.zeros((len(self.nodes), 3))
        a, b = 0.445948490915965, 0.091576213509771
        bary = np.array([[1 - 2 * k if i == j else k for j in range(3)] for k in (a, b) for i in range(3)])
        weight = np.repeat([0.223381589678011, 0.109951743655322], 3)
        shape = np.hstack([bary * (2 * bary - 1), 4 * bary * np.roll(bary, -1, 1)])
        for f in forces:
            spot, around = np.array(f["at"], float), max(2 * self.edge, 0.04 * float(np.linalg.norm(np.ptp(self.x, axis=0))))
            corners = self.outside[self.patch(f["face"])]
            for own in (corners, self.outside):  # a spot between the places of a coarse triangle asks its neighbours too
                at = np.einsum("qk,fkd->fqd", bary, self.x[own])
                size = np.linalg.norm(np.cross(self.x[own[:, 1]] - self.x[own[:, 0]], self.x[own[:, 2]] - self.x[own[:, 0]]), axis=1)[:, None] * weight
                if f["spot"]:
                    size = size * np.maximum(0, 1 - ((at - spot) ** 2).sum(2) / around ** 2) ** 2
                if size.sum() > 0:
                    break
            share = (size / size.sum()) @ shape
            np.add.at(out, self._sides(own), share[..., None] * np.array(f["way"], float) * f["newtons"])
        return out

    def solve(self, density, load, held, young):
        """Displacements of the nodes in mm. density: at every place inside the tetrahedra."""
        import pyamg
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import cg

        stiff = young * (self.wall + (1 - self.wall) * STIFF(density)) * self.volumes[:, None] / len(self.bary)
        lame, shear = POISSON / (1 + POISSON) / (1 - 2 * POISSON), 0.5 / (1 + POISSON)
        slopes, n = _slopes(self.bary), 3 * len(self.nodes)
        parts = np.zeros((len(self.ten), 30, 30), np.float32)
        for some in np.array_split(np.arange(len(self.ten)), len(self.ten) // 4000 + 1):
            x = np.einsum("qik,ekd->eqid", slopes, self.lean[some]).reshape(len(some), len(self.bary), 30)
            both = np.matmul(x.transpose(0, 2, 1) * stiff[some][:, None], x).reshape(-1, 10, 3, 10, 3)
            same = np.einsum("eicjc->eij", both)
            whole = lame * both + shear * both.transpose(0, 1, 4, 3, 2)
            for d in range(3):
                whole[:, :, d, :, d] += shear * same
            parts[some] = whole.reshape(-1, 30, 30)
        place = (3 * self.ten[..., None] + np.arange(3)).reshape(-1, 30)
        whole = coo_matrix((parts.ravel().astype(float), (np.repeat(place, 30, 1).ravel(), np.tile(place, 30).ravel())), (n, n)).tocsr()
        free = np.setdiff1d(np.arange(len(self.nodes)), held)
        index = (3 * free[:, None] + np.arange(3)).ravel()
        a, b = whole[index][:, index], load.ravel()[index]
        start = None if self.solver is None else self.last
        for fresh in (self.solver is None, True):
            if fresh:
                p = self.nodes[free] - self.nodes[free].mean(0)
                rigid = np.zeros((len(free), 3, 6))
                rigid[:, :, :3] = np.eye(3)
                rigid[:, 0, 3], rigid[:, 1, 3], rigid[:, 1, 4], rigid[:, 2, 4], rigid[:, 2, 5], rigid[:, 0, 5] = -p[:, 1], p[:, 0], -p[:, 2], p[:, 1], -p[:, 0], p[:, 2]
                smooth = ("block_gauss_seidel", {"sweep": "symmetric"})
                self.solver = pyamg.smoothed_aggregation_solver(a.tobsr((3, 3)), B=rigid.reshape(-1, 6), strength=("symmetric", {"theta": 0.05}), presmoother=smooth, postsmoother=smooth, max_coarse=300).aspreconditioner()
            found, bad = cg(a, b, x0=start, rtol=1e-7, maxiter=80 if not fresh else 600, M=self.solver)
            if not bad:
                break
        if bad:
            raise ValueError("The computation did not settle. Is the part held firmly enough?")
        self.last, out = found, np.zeros(n)
        out[index] = found
        return out.reshape(-1, 3)

    def _pull(self, u, bary, plastic):
        """The stress as if the plastic were solid at places of every tetrahedron, as one number: von Mises, with the pull and shear across
        the layers counted as much more as the layers hold less."""
        young = plastic[0]
        lame, shear = young * POISSON / (1 + POISSON) / (1 - 2 * POISSON), young / 2 / (1 + POISSON)
        inner = np.einsum("qik,eid->eqkd", _slopes(bary), u[self.ten])
        grad = np.einsum("eka,eqkd->eqad", self.lean, inner)
        s = shear * (grad + grad.transpose(0, 1, 3, 2))
        s += lame * np.trace(grad, axis1=2, axis2=3)[..., None, None] * np.eye(3)
        xx, yy, zz = s[..., 0, 0], s[..., 1, 1], s[..., 2, 2]
        zz = np.where(zz > 0, zz / BOND, zz)
        return np.sqrt(((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) / 2 + 3 * (s[..., 0, 1] ** 2 + (s[..., 1, 2] ** 2 + s[..., 0, 2] ** 2) / BOND ** 2))

    def spread(self, values, share):
        """Values at the places inside, as a smooth field on the corners. It is even over 3 mm of wall and 5 mm of infill: a cell of gyroid is
        wider than that up to 25 %, and below a cell infill has no density."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import splu

        key = "wall" if share is self.wall else "infill"
        if not hasattr(self, "filters"):
            self.filters = {}
        if key not in self.filters:
            r = max(3.0, self.edge) / (2 * 3 ** 0.5) if key == "wall" else max(5.0, 1.5 * self.edge) / (2 * 3 ** 0.5)
            w = share * self.volumes[:, None] / len(self.bary) + 1e-6 * self.volumes[:, None]
            local = np.einsum("eq,qi,qj->eij", w, self.bary, self.bary) + r ** 2 * self.volumes[:, None, None] * np.matmul(self.lean, self.lean.transpose(0, 2, 1))
            row, col = np.repeat(self.cells, 4, 1).ravel(), np.tile(self.cells, 4).ravel()
            self.filters[key] = w, splu(coo_matrix((local.ravel(), (row, col)), (len(self.x),) * 2).tocsc())
        w, solver = self.filters[key]
        return solver.solve(np.bincount(self.cells.ravel(), np.einsum("eq,qi->ei", w * values, self.bary).ravel(), len(self.x)))


def levels(density, volume, many=ZONES):
    """The densities of up to `many` zones, in whole percent, that take the least plastic when every place gets at least what it needs."""
    percent = np.ceil(np.clip(density, LOW, HIGH).ravel() * 100 - 0.5).astype(int)
    low, high = int(100 * LOW), int(round(100 * HIGH))
    each = np.bincount(np.clip(percent, low, high), volume.ravel(), high + 1)[low:]
    total, n = np.r_[0, np.cumsum(each)], len(each)
    best, how = np.full((many + 1, n + 1), np.inf), np.zeros((many + 1, n + 1), int)
    best[0, 0] = 0
    for k in range(1, many + 1):
        for end in range(1, n + 1):
            cost = best[k - 1, :end] + (total[end] - total[:end]) * (low + end - 1)
            how[k, end] = cost.argmin()
            best[k, end] = cost.min()
    out, end = [], int(np.flatnonzero(each > 0).max()) + 1
    k = 1  # one zone more has to save 1 % of the plastic, or it is only more work for the printer
    while k < many and best[k + 1, end] < 0.99 * best[k, end]:
        k += 1
    for k in range(k, 0, -1):
        out.append(low + end - 1)
        end = int(how[k, end])
    return out[::-1]


class Field:
    """The density on a fine even grid, evened out over a good half of a tetrahedron: what is drawn, sliced and computed with is this one field, without the edges of the mesh in it."""

    def __init__(self, body, tris):
        from scipy.ndimage import gaussian_filter

        low, high = tris.min((0, 1)), tris.max((0, 1))
        self.step = max(1.0, float(((high - low).prod() / 3e6) ** (1 / 3)))
        size = np.ceil((high - low) / self.step).astype(int) + 7
        self.low = low - 3 * self.step
        at = np.stack(np.meshgrid(*[self.low[i] + self.step * np.arange(size[i]) for i in range(3)], indexing="ij"), -1).reshape(-1, 3)
        cell, bary, self.inside = _find(body, at)
        self.corners, self.bary, self.body, self.size = body.cells[cell[self.inside]], bary[self.inside], body, tuple(size)
        self.near = self.inside.copy()
        self.near[~self.inside] = np.isfinite(body.tree.query(at[~self.inside], distance_upper_bound=1.5 * self.step + 0.5, workers=-1)[0])
        self.blur = lambda grid: gaussian_filter(grid.reshape(self.size), 0.6 * body.edge / self.step, mode="constant")
        self.weight = self.blur(self.inside.astype(float))

    def grid(self, corners):
        value = np.zeros(len(self.inside))
        value[self.inside] = (corners[self.corners] * self.bary).sum(1)
        return self.blur(value) / np.maximum(self.weight, 1e-9)

    def at(self, grid, points):
        from scipy.ndimage import map_coordinates

        return map_coordinates(grid, ((points - self.low) / self.step).reshape(-1, 3).T, order=1, mode="nearest").reshape(points.shape[:-1])

    def round(self, grid, tops):
        """For every density but the lowest, a closed surface round all places that need at least that much."""
        from skimage.measure import marching_cubes

        value, out = np.where(self.near.reshape(self.size), grid, 0), []
        for t in tops[:-1]:
            if value.max() <= t:
                continue
            v, f, *_ = marching_cubes(value, t, spacing=(self.step,) * 3)
            tri = (v + self.low)[f]
            if np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() < 0:
                tri = tri[:, ::-1]
            out.append(tri)
        return out


def _find(body, at):
    """The tetrahedron each point is in, or the nearest one, its corner coordinates there, and whether it is inside."""
    from scipy.spatial import cKDTree

    if not hasattr(body, "middle"):
        body.middle = cKDTree(body.x[body.cells].mean(1))
    cell, bary, best = np.zeros(len(at), int), np.zeros((len(at), 4)), np.full(len(at), -np.inf)
    left = np.arange(len(at))
    reach = body.middle.query(at, k=min(24, len(body.cells)), workers=-1)[1]
    for k in range(reach.shape[1]):
        c = reach[left, k]
        b = np.einsum("nkd,nd->nk", body.lean[c], at[left] - body.x[body.cells[c]].mean(1)) + 0.25
        good = b.min(1) > best[left]
        cell[left[good]], bary[left[good]], best[left[good]] = c[good], b[good], b[good].min(1)
        left = left[best[left] < -1e-9]
        if not len(left):
            break
    return cell, bary, best >= -1e-6


def _fine(tris, long, most=120000):
    """The surface with no edge longer than `long`, without gaps: every edge is halved in both its triangles. Points and triangles."""
    points, order = np.unique(np.round(tris.reshape(-1, 3), 5), axis=0, return_inverse=True)
    order = order.reshape(-1, 3)
    while len(order) < most:
        pair = order[:, [[0, 1], [1, 2], [2, 0]]]
        size = np.linalg.norm(points[pair[..., 0]] - points[pair[..., 1]], axis=2)
        # Only the longest side of a triangle: halving all of them would leave slivers as thin as they were.
        ask = (size > long) & (size >= size.max(1, keepdims=True) * 0.999)
        if not ask.any():
            break
        key = np.sort(pair, -1) @ np.array([len(points), 1])
        cut = np.unique(key[ask])
        where = np.minimum(np.searchsorted(cut, key), len(cut) - 1)
        middle = np.where(cut[where] == key, len(points) + where, -1)
        points = np.vstack([points, (points[cut // len(points)] + points[cut % len(points)]) / 2])
        out = [order[(middle < 0).all(1)]]
        for turn in range(3):  # every case once, seen from the side it starts at
            a, b, c = np.roll(order, -turn, 1).T
            x, y, z = np.roll(middle, -turn, 1).T
            one, two = (x >= 0) & (y < 0) & (z < 0), (x >= 0) & (y >= 0) & (z < 0)
            out += [np.stack([a, x, c], 1)[one], np.stack([x, b, c], 1)[one], np.stack([x, b, y], 1)[two], np.stack([a, x, y], 1)[two], np.stack([a, y, c], 1)[two]]
        a, b, c = order.T
        x, y, z = middle.T
        all_ = (middle >= 0).all(1)
        order = np.concatenate(out + [np.stack(t, 1)[all_] for t in ((a, x, z), (x, b, y), (z, y, c), (x, y, z))])
    return points, order


def _half(points, normals, triangles, axis, level, sign):
    """What lies on one side of a plane, cut clean through the triangles."""
    side = sign * (points[:, axis] - level)
    keep = side[triangles] >= 0
    count = keep.sum(1)
    out, new, more, at = [triangles[count == 3]], [], [], len(points)
    for many in (1, 2):
        some = triangles[count == many]
        if not len(some):
            continue
        turn = (keep[count == many] == (many == 1)).argmax(1)  # the corner that is alone goes first
        a, b, c = np.take_along_axis(some, (turn[:, None] + np.arange(3)) % 3, 1).T
        ends = []
        for p, q in ((a, b), (a, c)):
            k = (side[p] / (side[p] - side[q]))[:, None]
            new.append(points[p] + k * (points[q] - points[p]))
            more.append(normals[p] + k * (normals[q] - normals[p]))
            ends.append(at + np.arange(len(p)))
            at += len(p)
        ab, ac = ends
        out += [np.stack([a, ab, ac], 1)] if many == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    points, normals, triangles = np.vstack([points, *new]), np.vstack([normals, *more]), np.concatenate(out)
    used, triangles = np.unique(triangles, return_inverse=True)
    return points[used], normals[used], triangles.reshape(-1, 3)


def _cut(body, axis, level):
    """The face a plane leaves in the tetrahedra: points and triangles."""
    side = body.x[:, axis] - level
    side = np.where(np.abs(side) < 1e-9, 1e-9, side)
    over = side[body.cells] > 0
    count = over.sum(1)
    ends = []
    for alone in (1, 3):
        c = body.cells[count == alone]
        turn = (over[count == alone] == (alone == 1)).argmax(1)
        c = np.take_along_axis(c, (turn[:, None] + np.arange(4)) % 4, 1)
        ends.append(np.stack([c[:, [0, 1]], c[:, [0, 2]], c[:, [0, 3]]], 1))
    c = np.take_along_axis(body.cells[count == 2], np.argsort(~over[count == 2], 1, kind="stable"), 1)
    ring = np.stack([c[:, [0, 2]], c[:, [0, 3]], c[:, [1, 3]], c[:, [1, 2]]], 1)
    ends += [ring[:, [0, 1, 2]], ring[:, [0, 2, 3]]]
    ends = np.concatenate(ends)
    pair, order = np.unique(np.sort(ends.reshape(-1, 2), 1), axis=0, return_inverse=True)
    k = side[pair[:, 0]] / (side[pair[:, 0]] - side[pair[:, 1]])
    return body.x[pair[:, 0]] + k[:, None] * (body.x[pair[:, 1]] - body.x[pair[:, 0]]), order.reshape(-1, 3)


def optimize(tris, face, held, forces, plastic, safety=3.0, skin=0.84, usual=0.15, tets=TETS, tell=lambda *_: None):
    """Everything there is to know about a part under its loads. forces: [{"face", "at", "spot", "way", "newtons"}], in mm and N."""
    tell("Meshing", 0.05)
    body = Body(tris, face, skin, tets)
    fixed, load, infill = body.held(held), body.load(forces), 1 - body.wall
    share = infill * body.volumes[:, None] / len(body.bary)
    strong = plastic[1]
    if not (infill > 0.5).any():
        raise ValueError("This part is so thin that it is all wall: there is no inside to optimize.")

    def look(density):
        """Displacements, on every corner how much of the load times over the infill asks for, and how many times the load infill and walls can take."""
        u = body.solve(density, load, fixed, plastic[0])
        s = body._pull(u, body.bary, plastic)
        ask = np.maximum(body.spread(s * STIFF(density) / STRONG(density), infill), 1e-9)
        wall = np.maximum(body.spread(s, body.wall), 1e-9)
        thick = body.spread(np.ones_like(s), infill) > 0.5  # corners with infill round them
        return u, ask / strong, strong / ask[thick].max() if thick.any() else np.inf, strong / wall.max()

    field = Field(body, tris)
    density, corners, history = np.full(share.shape, usual), np.full(len(body.x), usual), []
    for turn in range(ROUNDS):
        tell(f"Round {turn + 1}", 0.2 + 0.6 * turn / ROUNDS)
        ask = look(density)[1]
        # Denser infill is stronger with the power 2.2 where the force is given and 0.8 where the walls set how far it bends: 1.5 settles in both.
        corners = np.clip(corners * np.clip(safety * ask, 0.05, 8) ** (1 / 1.5), LOW, HIGH)
        grid = field.grid(corners)
        new = field.at(grid, body.at)
        change = np.quantile((np.abs(new - density) / density)[infill > 0.5], 0.95)
        history.append(grid)
        density = new
        if change < 0.03:
            break
    tell("Zones", 0.82)
    tops = levels(density, share)
    zoned = np.array(tops)[np.minimum(np.searchsorted(np.array(tops) / 100, density - 0.005), len(tops) - 1)] / 100
    mean = float((zoned * share).sum() / share.sum())
    last = look(zoned)
    tell("Comparing", 0.88)
    even = look(np.full_like(zoned, mean))  # the same plastic, spread evenly
    sag = lambda u: float((load * u).sum())
    return {
        "body": body, "field": field, "history": history, "tops": tops, "zoned": zoned, "u": last[0],
        "facts": {
            "zones": [{"infill": int(t), "share": round(float(share[np.isclose(zoned, t / 100)].sum() / share.sum()), 3)} for t in tops], "mean_infill": round(100 * mean, 1),
            "infill_holds": round(last[2], 2), "walls_hold": round(last[3], 2), "even_infill_holds": round(even[2], 2), "even_walls_hold": round(even[3], 2),
            "stiffer_percent": round(100 * (sag(even[0]) / sag(last[0]) - 1), 1), "moves_mm": round(float(np.linalg.norm(last[0], axis=1).max()), 3),
            "safety": safety, "rounds": len(history), "elements": len(body.cells), "nodes": len(body.nodes),
        },
    }


def films(folder, tris, done, strong):
    """Two films for the viewer: the load growing on the part with its stress, and the infill finding its density, seen through a cut."""
    body, field, u, history, tops = done["body"], done["field"], done["u"], done["history"], done["tops"]
    long = float(np.linalg.norm(np.ptp(tris, axis=(0, 1))))
    points, order = _fine(tris, max(long / 100, 0.4))
    # Stress on the nodes: what the tetrahedra round each one say, evened out.
    corner = np.vstack([np.eye(4), (np.eye(4)[EDGES[:, 0]] + np.eye(4)[EDGES[:, 1]]) / 2])
    each = body._pull(u, corner, (done["plastic"]))
    nodes = np.bincount(body.ten.ravel(), (each * body.volumes[:, None]).ravel(), len(body.nodes)) / np.bincount(body.ten.ravel(), np.repeat(body.volumes, 10), len(body.nodes))
    cell, bary, _ = _find(body, points)
    shape = _shape(np.clip(bary, 0, 1) / np.clip(bary, 0, 1).sum(1, keepdims=True))
    value, moved = (shape * nodes[body.ten[cell]]).sum(1), np.einsum("nk,nkd->nd", shape, u[body.ten[cell]])
    top = float(np.quantile(value, 0.999)) or 1.0
    used, normals, order = ovfield._rounded(points, order)
    points, value, moved = points[used], value[used], moved[used]
    larger = float(f"{max(1.0, 0.05 * long / max(float(np.linalg.norm(moved, axis=1).max()), 1e-12)):.1g}")
    film, steps, each_s = Scene(STRESS), 10, 0.18
    for k in range(steps + 1):
        load = k / steps
        film.part("Stress", points + larger * load * moved, normals, order, at=load * value / top, during=(k * each_s, (k + 1) * each_s if k < steps else 1e6))
    film.write(folder / "infill_stress.glb", steps * each_s + 2.5)

    # The cut goes the flat way through the place where most plastic is needed. The half in front of it is glass.
    axis = int(np.ptp(tris, axis=(0, 1)).argmin())
    weight = body.volumes * (field.at(history[-1], body.x[body.cells].mean(1)) - LOW + 1e-3)
    level = float((weight * body.x[body.cells].mean(1)[:, axis]).sum() / weight.sum())
    sign = 1 if axis == 1 else -1
    face, flat = _cut(body, axis, level)
    face, flat = _fine(face[flat], max(long / 200, 0.4), 60000)
    out = np.zeros(3)
    out[axis] = -sign
    back = np.cross(face[flat[:, 1]] - face[flat[:, 0]], face[flat[:, 2]] - face[flat[:, 0]]) @ out < 0
    flat[back] = flat[back][:, ::-1]  # all to the front, or the light would show every triangle
    straight = np.tile(out, (len(face), 1))
    film, span = Scene(AMOUNT), (tops[-1] - tops[0]) / 100 or 1.0
    film.part("Part", *_half(points, normals, order, axis, level, sign))
    ahead = _half(points, normals, order, axis, level, -sign)
    film.part("Front half", *ahead, clear=0.06)
    each_s = 0.6
    for turn, grid in enumerate(history):
        shown = field.at(grid, face)
        film.part("Infill", face, straight, flat, at=(shown - tops[0] / 100) / span, during=(turn * each_s, (turn + 1) * each_s))
    # As it is printed: every zone in one colour, cut along the line where its density begins.
    begin, end = len(history) * each_s, 1e6
    lift = np.zeros((len(face), 3))
    lift[:, :1] = shown[:, None]
    for i, t in enumerate(tops):
        # The clean cut through triangles, used on the density instead of a direction in space.
        p, q, f = face, lift, flat
        for border, way in ((tops[i - 1] / 100 + 0.005 if i else None, 1), (t / 100 + 0.005 if i < len(tops) - 1 else None, -1)):
            if border is not None and len(f):
                q, p, f = _half(q, p, f, 0, border, way)
        film.part(f"Infill {t} %", p, np.tile(out, (len(p), 1)), f, at=np.full(len(p), (t / 100 - tops[0] / 100) / span), during=(begin, end))
    film.write(folder / "infill_map.glb", begin + 3.0)
    return {
        "stress": {"low": 0, "high": round(top, 2 if top < 10 else 1), "limit": strong, "colors": STRESS, "larger": larger},
        "infill": {"low": tops[0], "high": tops[-1], "colors": AMOUNT},
    }


def run(folder, tell=lambda stage, part: print(json.dumps({"stage": stage, "part": part}), flush=True)):
    folder = Path(folder)
    with np.load(folder / "part.npz") as data:
        tris, face, moves = data["tris"].astype(float), data["face"], data["moves"]
    told = json.loads((folder / "loads.json").read_text(encoding="utf-8"))
    plastic = PLASTICS[told["material"]]
    done = optimize(tris, face, told["held"], told["forces"], plastic, told["safety"], told["skin_mm"], tell=tell) | {"plastic": plastic}
    tell("Drawing", 0.92)
    for old in folder.glob("zone_*.stl"):
        old.unlink()
    names = []
    for k, zone in enumerate(done["field"].round(done["history"][-1], [t / 100 + 0.005 for t in done["tops"]])):
        zone = np.concatenate([zone + move for move in moves])
        rows = np.zeros(len(zone), [("n", "<3f4"), ("p", "<f4", (3, 3)), ("a", "<u2")])
        rows["p"] = zone
        names.append([f"zone_{k + 1}.stl", done["tops"][k + 1]])
        (folder / names[-1][0]).write_bytes(b"\0" * 80 + struct.pack("<I", len(rows)) + rows.tobytes())
    facts = done["facts"] | {"scales": films(folder, tris, done, plastic[1]), "base": done["tops"][0], "files": names}
    (folder / "infill.json").write_text(json.dumps(facts), encoding="utf-8")
    print(json.dumps({"done": facts}), flush=True)


def _bar(size):
    x, y, z = size
    p = np.array([(a, b, c) for c in (0, z) for a, b in ((0, 0), (x, 0), (x, y), (0, y))], float)
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [t for i in range(4) for t in ((i, (i + 1) % 4, 4 + (i + 1) % 4), (i, 4 + (i + 1) % 4, 4 + i))]
    return p[np.array(f)]


def check():
    """A beam of walls round infill, held at one end: bending and shear add up as in every textbook."""
    long, wide, high, skin = 100.0, 20.0, 20.0, 1.6
    tris = _bar((long, wide, high))
    face = faces(tris)
    assert len(np.unique(face)) == 6
    middle = tris.mean(1)
    left, right = face[middle[:, 0].argmin()], face[middle[:, 0].argmax()]
    force = [{"face": right, "at": [long, 10, 10], "spot": False, "way": [0, -1, 0], "newtons": 20.0}]
    body = Body(tris, face, skin, 12000)
    young, off = 2580.0, {}
    for density in (1.0, 0.2):
        u = body.solve(np.full(body.wall.shape, density), body.load(force), body.held([left]), young)
        core = STIFF(density) if density < 1 else 1.0
        inner = (wide - 2 * skin) * (high - 2 * skin) ** 3 / 12
        bend = young * (wide * high ** 3 / 12 - (1 - core) * inner)
        shear = young / 2 / (1 + POISSON) * 5 / 6 * (wide * high - (1 - core) * (wide - 2 * skin) * (high - 2 * skin))
        told = 20 * long ** 3 / 3 / bend + 20 * long / shear
        ends = body.nodes[:, 0] > long - 1e-6
        off[density] = float(-u[ends, 1].mean() / told - 1)
    assert abs(off[1.0]) < 0.02 and abs(off[0.2]) < 0.05, off
    assert levels(np.array([0.1, 0.1, 0.3, 0.6]), np.ones(4)) == [10, 30, 60]
    print("ovinfill: ok", {k: f"{100 * v:+.1f} %" for k, v in off.items()})


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            run(sys.argv[1])
        except ValueError as problem:
            print(json.dumps({"error": str(problem)}))
    else:
        check()
