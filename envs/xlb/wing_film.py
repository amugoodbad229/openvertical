"""Warp renderer for XLB's Q and velocity fields, with OpenVertical film export."""

import math
from io import BytesIO
from itertools import product

import numpy as np
import ovfield
import warp as wp
from PIL import Image

# Same camera convention as the native ovair films. The color ramp is linear
# between these samples, both in the shader and on the viewer's speed scale.
TILTS = (0.05, 0.4, 1.0)
SIDES = 36
COLORS = ["#102157", "#1447ad", "#007bdc", "#00bfe9", "#28efc3", "#acf56a", "#fff094"]
LEVEL = 72.0  # Q (chord / free stream speed)^2


@wp.func
def sample(v: wp.array3d(dtype=wp.float32), p: wp.vec3):
    x = wp.clamp(p[0], 0.0, float(v.shape[0]) - 1.001)
    y = wp.clamp(p[1], 0.0, float(v.shape[1]) - 1.001)
    z = wp.clamp(p[2], 0.0, float(v.shape[2]) - 1.001)
    i, j, k = int(x), int(y), int(z)
    a, b, c = x - float(i), y - float(j), z - float(k)
    low = wp.lerp(wp.lerp(v[i, j, k], v[i + 1, j, k], a), wp.lerp(v[i, j + 1, k], v[i + 1, j + 1, k], a), b)
    high = wp.lerp(
        wp.lerp(v[i, j, k + 1], v[i + 1, j, k + 1], a),
        wp.lerp(v[i, j + 1, k + 1], v[i + 1, j + 1, k + 1], a),
        b,
    )
    return wp.lerp(low, high, c)


@wp.func
def shade(v: wp.array3d(dtype=wp.float32), p: wp.vec3, ray: wp.vec3):
    x, y, z = wp.vec3(0.7, 0.0, 0.0), wp.vec3(0.0, 0.7, 0.0), wp.vec3(0.0, 0.0, 0.7)
    grad = wp.vec3(
        sample(v, p + x) - sample(v, p - x),
        sample(v, p + y) - sample(v, p - y),
        sample(v, p + z) - sample(v, p - z),
    )
    return wp.abs(wp.dot(wp.normalize(grad), ray))


@wp.kernel(enable_backward=False)
def magnitude(
    u: wp.array4d(dtype=wp.float32),
    speed: wp.array3d(dtype=wp.float32),
    shape: wp.array3d(dtype=wp.float32),
    q: wp.array3d(dtype=wp.float32),
    invalid: wp.array(dtype=wp.int32),
):
    i, j, k = wp.tid()
    if shape[i, j, k] >= 0.0:
        return
    v = wp.length(wp.vec3(u[0, i, j, k], u[1, i, j, k], u[2, i, j, k]))
    if not wp.isfinite(v) or not wp.isfinite(q[i, j, k]) or v * 1.7320508 >= 0.3:
        wp.atomic_add(invalid, 0, 1)
    speed[i, j, k] = v


@wp.kernel(enable_backward=False)
def trace(
    q: wp.array3d(dtype=wp.float32),
    shape: wp.array3d(dtype=wp.float32),
    speed: wp.array3d(dtype=wp.float32),
    colors: wp.array(dtype=wp.vec3),
    eye: wp.vec3,
    forward: wp.vec3,
    right: wp.vec3,
    up: wp.vec3,
    level: float,
    fastest: float,
    image: wp.array2d(dtype=wp.vec3),
):
    # As in PhantomGaze's contour renderer, locate the first threshold
    # crossing along each ray, then light the surface using its field gradient.
    r, c = wp.tid()
    h, w = float(image.shape[0]), float(image.shape[1])
    d = wp.normalize(
        forward + right * ((2.0 * float(c) + 1.0 - w) / h) + up * (1.0 - (2.0 * float(r) + 1.0) / h)
    )
    # Warp requires explicitly mutable variables for values updated in dynamic loops.
    t, end = float(0.0), float(1.0e9)  # noqa: UP018
    # Keep the wall layers of the rectangular tunnel out of the wing view.
    for axis in range(3):
        if wp.abs(d[axis]) > 1.0e-7:
            a = (6.0 - eye[axis]) / d[axis]
            b = (float(q.shape[axis]) - 7.0 - eye[axis]) / d[axis]
            t = wp.max(t, wp.min(a, b))
            end = wp.min(end, wp.max(a, b))
        elif eye[axis] < 6.0 or eye[axis] > float(q.shape[axis]) - 7.0:
            return
    step = 0.55
    prev, solid = float(0.0), float(-1.0)  # noqa: UP018
    while t < end:
        p = eye + d * t
        body = sample(shape, p)
        if body > 0.0:
            hit = p - d * step * body / (body - solid)
            light = shade(shape, hit, d)
            image[r, c] = wp.vec3(0.91, 0.95, 1.0) * (0.25 + 0.75 * light)
            return
        val = sample(q, p)
        if val > level:
            hit = p - d * step * (val - level) / (val - prev)
            k = wp.clamp(sample(speed, hit) / fastest, 0.0, 1.0) * float(colors.shape[0] - 1)
            index = wp.min(int(k), colors.shape[0] - 2)
            hue = wp.lerp(colors[index], colors[index + 1], k - float(index))
            image[r, c] = hue * (0.16 + 0.84 * shade(q, hit, d))
            return
        prev, solid = val, body
        t += step


def surface(chord_m, angle, thickness):
    """A closed, unvoxelized reference mesh for ordinary GLB viewers."""
    t = (1 - np.cos(np.linspace(0, np.pi, 129))) / 2
    x = np.r_[t, t[-2:0:-1]]
    h = thickness(t)
    z = np.r_[h, -h[-2:0:-1]]
    c, s = math.cos(angle), math.sin(angle)
    ring = np.stack([c * x + s * z, np.zeros_like(x), c * z - s * x], axis=1)
    n = len(ring)
    points = np.vstack([ring - [0, 0.375, 0], ring + [0, 0.375, 0]])
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.extend([[i, i + n, j], [j, i + n, j + n]])
    for i in range(1, n - 1):
        faces.extend([[0, i, i + 1], [n, n + i + 1, n + i]])
    return points * chord_m, np.array(faces)[:, ::-1]


class Film:
    def __init__(self, shape, chord, chord_m, angle, thickness, lattice_speed, speed, frames):
        self.count = frames
        self.shape = wp.array(shape, dtype=wp.float32)
        self.mesh = surface(chord_m, angle, thickness)
        self.speed = wp.zeros(shape.shape, dtype=wp.float32)
        self.level = LEVEL * (lattice_speed / chord) ** 2
        self.fastest = 2 * lattice_speed
        self.limit = 2 * speed
        self.isovalue = LEVEL * (speed / chord_m) ** 2
        self.colors = wp.array(np.array([list(bytes.fromhex(c[1:])) for c in COLORS]) / 255, dtype=wp.vec3)
        self.times, self.frames, self.orbit = [], [], []
        self.invalid = wp.zeros(1, dtype=wp.int32)
        self.view = wp.zeros((1440, 2560), dtype=wp.vec3)

    def draw(self, turn, tilt):
        f = np.array([-math.sin(turn) * math.cos(tilt), math.cos(turn) * math.cos(tilt), -math.sin(tilt)])
        right = np.array([math.cos(turn), math.sin(turn), 0.0])
        up = np.cross(right, f)
        grid = np.array(self.shape.shape)
        half = math.tan(math.radians(12))
        # Fit the wing and downstream tunnel in perspective, including the
        # near corners when the camera looks upstream.
        corners = np.array(list(product((0.16 * grid[0], grid[0] - 6), (6, grid[1] - 6), (6, grid[2] - 6))))
        axes = np.array([right, up])
        extent = half * np.array([16 / 9, 1]) * 0.94
        projected = corners @ axes.T / extent
        depth = (corners @ f)[:, None]
        hi = (projected - depth).max(axis=0)
        lo = (-projected - depth).max(axis=0)
        eye = (0.5 * (hi - lo) * extent) @ axes - 0.5 * (hi + lo).max() * f
        self.view.zero_()
        wp.launch(
            trace,
            self.view.shape,
            inputs=[
                self.q,
                self.shape,
                self.speed,
                self.colors,
                wp.vec3(*eye),
                wp.vec3(*f),
                wp.vec3(*(half * right)),
                wp.vec3(*(half * up)),
                self.level,
                self.fastest,
                self.view,
            ],
        )
        # Four subpixel samples per output pixel. No temporal interpolation.
        rgb = self.view.numpy().reshape(720, 2, 1280, 2, 3).mean((1, 3))
        buf = BytesIO()
        Image.fromarray((rgb * 255).round().astype(np.uint8)).save(buf, "JPEG", quality=94, subsampling=0)
        return buf.getvalue()

    def add(self, q, u, time_s):
        self.q = q
        wp.launch(magnitude, self.speed.shape, inputs=[u, self.speed, self.shape, q, self.invalid])
        if self.invalid.numpy()[0]:
            raise ValueError(f"Invalid XLB flow at t = {time_s} s")
        # The exported movie moves the camera as the fluid advances. The
        # viewer keeps its camera fixed so measurements line up across time.
        phase = len(self.times) / (self.count - 1)
        turn = -0.6 + math.pi * (0.5 - 0.5 * math.cos(math.pi * phase))
        self.orbit.append(self.draw(turn, 0.4 - 0.12 * math.sin(math.pi * phase)))
        self.times.append(time_s)
        self.frames.append(self.draw(-0.6, 0.4))

    def save(self, dest):
        if len(self.times) != self.count or len(self.orbit) != self.count:
            raise ValueError("Incomplete time sequence")
        movie = dest / "orbit"
        movie.mkdir(exist_ok=True)
        for i, frame in enumerate(self.orbit):
            (movie / f"{i:04}.jpg").write_bytes(frame)
        for tilt in TILTS:
            for i in range(SIDES):
                self.frames.append(self.draw(-0.6 + math.tau * i / SIDES, tilt))
        ovfield.film(
            dest / "simulation_wing.glb",
            *self.mesh,
            self.frames,
            "Flow speed",
            "m/s",
            0,
            self.limit,
            COLORS,
            times=self.times,
            around=[SIDES, *TILTS],
            note=f"XLB · NACA 0018 · Q = {self.isovalue:.0f} s⁻²",
        )
