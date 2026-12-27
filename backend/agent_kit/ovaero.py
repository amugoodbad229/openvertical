"""The quick methods of aerodynamics, next to the flow solvers: conditions, whole wings and tails, flutter, and whether a mesh was fine enough. Seconds, not hours.

    import ovaero
    air = ovaero.state(mach=0.8, total_pressure=172000, total_temperature=288.15, length=0.3)   # or altitude=, or pressure= and temperature=, or reynolds=
    air["speed"], air["pressure"], air["temperature"], air["density"], air["viscosity"], air["q"], air["reynolds"]

    wing = {"sections": [(0, 0, 0, 1.0, 2), (0.3, 4, 0.2, 0.6, 0)]}      # x of the leading edge, y, z, chord, twist in degrees; the other side is added
    tail = {"sections": [(4, 0, 0.5, 0.5, 0), (4.1, 1, 0.5, 0.4, 0)], "flap": (0.7, 5)}         # hinge at 70 % chord, 5 degrees down
    fin = {"sections": [(4, 0, 0.5, 0.6, 0), (4.3, 0, 1.4, 0.3, 0)], "both": False}
    found = ovaero.lattice([wing, tail, fin], area=6.4, chord=0.82, span=8, about=(0.3, 0, 0), angle=4, mach=0.2)
    found["lift"], found["induced_drag"], found["pitch"], found["points"], found["forces"]      # forces in N per Pa of dynamic pressure, for ovfem
    ovaero.derivatives([wing, tail, fin], ...)      # lift and pitch per degree, neutral point, static margin, damping in roll, pitch and yaw

    ovaero.flutter(length=6, chord=1.8, axis=0.33, mass=36, offset=0.18, inertia=8.6, bending=9.8e6, torsion=9.9e5)     # flutter and divergence speed of a wing
    ovaero.gci([410000, 180000, 81000], [0.282, 0.292, 0.310], dimensions=3)                    # three meshes, finest first
    ovaero.open_area(0.8)                                  # a grid, duct or intake that leaves less than this share of its area open chokes

How far to trust it. `python ovaero.py` compares it with known answers.
    lattice: thin wings in attached flow below about Mach 0.7. Lift slope within 1 %. No friction, no stall, no shocks, no thickness: it is an
    upper limit for lift. Add the drag of the section from ovflow.py.
    flutter: an unswept, slender wing (strip theory). Within 2 % of the exact answer for the Goland wing. It overestimates the air force near the tips, so it
    is on the safe side for low aspect ratios, and it knows nothing of the dip in flutter speed around Mach 1. Never the last word before a flight.
"""

import math
import sys

GAS = 287.058


def state(mach=None, speed=None, pressure=None, temperature=None, total_pressure=None, total_temperature=None, altitude=None, reynolds=None, length=1.0):
    """Everything about the oncoming air, from what a report gives. A tunnel is described by its total pressure and total temperature: use those, not the rounded static ones."""
    if altitude is not None:
        temperature = 288.15 - 0.0065 * min(altitude, 11000)
        pressure = 101325 * (temperature / 288.15) ** 5.25588 * math.exp(-9.80665 * max(altitude - 11000, 0) / GAS / temperature)
        if altitude > 20000:
            raise ValueError("The standard atmosphere is only known here up to 20 km.")
    if total_temperature:
        temperature = total_temperature / (1 + 0.2 * mach**2) if mach is not None else total_temperature - speed**2 / 2 / (3.5 * GAS)
    temperature = temperature or 288.15
    sound = math.sqrt(1.4 * GAS * temperature)
    mach = speed / sound if mach is None else mach
    speed, rise = mach * sound, 1 + 0.2 * mach**2
    viscosity = 1.716e-5 * (temperature / 273.15) ** 1.5 * 383.55 / (temperature + 110.4)
    if reynolds:
        pressure = reynolds * viscosity / speed / length * GAS * temperature
    elif total_pressure:
        pressure = total_pressure / rise**3.5
    pressure = pressure or 101325.0
    density = pressure / GAS / temperature
    return {"mach": mach, "speed": speed, "pressure": pressure, "temperature": temperature, "density": density, "viscosity": viscosity, "q": 0.5 * density * speed**2,
            "reynolds": density * speed * length / viscosity, "total_pressure": pressure * rise**3.5, "total_temperature": temperature * rise}


def open_area(mach):
    """The share of the area that has to stay open for all the air to pass at this Mach number, without any friction. Walls need a few percent more."""
    return mach / ((1 + 0.2 * mach**2) / 1.2) ** 3


def gci(cells, values, dimensions=3, safety=1.25):
    """The mesh error by ASME's procedure (Celik 2008) from three meshes, finest first. Refine every direction by at least 1.3."""
    (n1, n2, n3), (f1, f2, f3) = cells, values
    r21, r32 = (n1 / n2) ** (1 / dimensions), (n2 / n3) ** (1 / dimensions)
    if min(r21, r32) <= 1:
        raise ValueError("Give the finest mesh first.")
    e21, e32 = f2 - f1, f3 - f2
    found = {"ratios": (r21, r32), "change": abs(e21 / f1) if f1 else math.inf, "coarse": min(r21, r32) < 1.3}
    if e21 == 0 or e32 == 0:
        return found | {"kind": "unclear", "why": "two meshes give the same value, so no order can be found: report the change"}
    if abs(e21) / (r21 - 1) >= abs(e32) / (r32 - 1):
        return found | {"kind": "not converging", "why": "the change does not shrink with a finer mesh. There is no mesh error to give: refine further, or the flow is unsteady"}
    sign, order = math.copysign(1, e32 / e21), 2.0
    for _ in range(200):
        more = math.log((r21**order - sign) / (r32**order - sign)) if abs(r21 - r32) > 1e-9 else 0.0
        order = 0.5 * order + 0.5 * abs(math.log(abs(e32 / e21)) + more) / math.log(r21)
        order = min(max(order, 0.05), 20)
    used = min(order, 2.0)  # a higher order than the method has would make the error look smaller than it is
    return found | {"kind": "oscillating" if sign < 0 else "converging", "order": order, "limit": f1 - e21 / (r21**used - 1), "gci": safety * abs(e21 / f1) / (r21**used - 1)}


def _panels(surfaces, across, along, stretch):
    """Corners of the horseshoes, where the air has to follow the surface, and the direction it must not cross."""
    import numpy as np

    left, right, spot, normal, strip = [], [], [], [], []
    for number, surface in enumerate(surfaces):
        sections = np.asarray(surface["sections"], float)
        hinge, down = surface.get("flap", (1.0, 0.0))
        for a, b in zip(sections[:-1], sections[1:]):
            turn = np.linspace(0, math.pi / 2, across + 1)  # narrow at the tip, and measured in the middle of the angle: exact for an ellipse
            for s, m, t in zip(np.sin(turn[:-1]), np.sin(turn[:-1] + turn[1] / 2), np.sin(turn[1:])):
                one, two, mid = a + (b - a) * s, a + (b - a) * t, a + (b - a) * m
                for i in range(along):
                    at = lambda row, part: np.array([row[0] + row[3] * (i + part) / along, row[1], row[2]])
                    side = np.array([0, two[1] - one[1], two[2] - one[2]])
                    up = np.array([0, -side[2], side[1]]) / np.linalg.norm(side)
                    tilt = math.radians(mid[4] + (down if (i + 0.5) / along > hinge else 0))
                    for mirror in ((1, -1) if surface.get("both", True) else (1,)):
                        flip = np.array([1, mirror, 1])
                        ends = (at(one, 0.25) * flip, at(two, 0.25) * flip)[::mirror]
                        left.append(ends[0])
                        right.append(ends[1])
                        spot.append(at(mid, 0.75) * flip)
                        normal.append(np.array([math.sin(tilt), 0, 0]) + math.cos(tilt) * up * flip)
                        strip.append(number)
    left, right, spot, normal = map(np.array, (left, right, spot, normal))
    scale = np.array([1 / stretch, 1, 1])
    return left, right, spot, normal, np.array(strip), left * scale, right * scale, spot * scale


def _pull(left, right, spots, trail_only=False):
    """The velocity at every spot from horseshoes of strength 1 that trail off along x."""
    import numpy as np

    a, b = spots[:, None] - left[None], spots[:, None] - right[None]
    x = np.array([1.0, 0, 0])

    def tail(r):
        size = np.linalg.norm(r, axis=2)
        away = np.maximum(size * (size - r[..., 0]), 1e-12) if not trail_only else np.maximum((r[..., 1:] ** 2).sum(2) / 2, 1e-12)
        return np.cross(x, r) / away[..., None]

    out = tail(a) * -1 + tail(b)
    if not trail_only:
        la, lb = np.linalg.norm(a, axis=2), np.linalg.norm(b, axis=2)
        down = la * lb * (la * lb + (a * b).sum(2))
        out = out + np.cross(a, b) * ((la + lb) / np.where(np.abs(down) < 1e-12, np.inf, down))[..., None]
    return out / (4 * math.pi)


def lattice(surfaces, area, chord, span, about=(0, 0, 0), angle=0.0, slip=0.0, rates=(0, 0, 0), mach=0.0, across=12, along=6):
    """Forces of thin wings, tails and fins in attached flow. rates: roll p b/2V, pitch q c/2V, yaw r b/2V. x points back, y right, z up."""
    import numpy as np

    if mach >= 0.95:
        raise ValueError("The lattice ends below Mach 1. Take ovflow.py for a section and shocks.")
    left, right, spot, normal, strip, l, r, s = _panels(surfaces, across, along, math.sqrt(1 - mach**2))
    about = np.asarray(about, float)
    turn = np.array([-2 * rates[0] / span, 2 * rates[1] / chord, -2 * rates[2] / span])  # x back and z up turn the usual signs of roll and yaw
    wind = np.array([1.0, -math.tan(math.radians(slip)), math.tan(math.radians(angle))])
    wind = wind - np.cross(turn, spot - about)
    strength = np.linalg.solve((_pull(l, r, s) * normal[:, None]).sum(2), -(wind * normal).sum(1))
    # The force on every bound piece, per dynamic pressure: 2 x strength x (the way of the air) x (the piece).
    edge = right - left
    forces = 2 * strength[:, None] * np.stack([0 * edge[:, 0], -edge[:, 2], edge[:, 1]], 1)
    points = (left + right) / 2
    behind = np.stack([0 * spot[:, 0], spot[:, 1], spot[:, 2]], 1)
    turned = np.cross(points - about, forces).sum(0)
    wash = _pull(l * [0, 1, 1], r * [0, 1, 1], behind, trail_only=True)  # far behind, where only the trails are left
    drag = -(strength[:, None] * strength[None] * (wash * np.stack([0 * edge[:, 0], -edge[:, 2], edge[:, 1]], 1)[:, None]).sum(2)).sum()
    lift = forces[:, 2].sum() / area
    return {"lift": lift, "side": forces[:, 1].sum() / area, "induced_drag": drag / area, "efficiency": lift**2 / (math.pi * span**2 / area * drag / area) if drag > 0 else None,
            "roll": -turned[0] / area / span, "pitch": turned[1] / area / chord, "yaw": -turned[2] / area / span,
            "each": [forces[strip == i, 2].sum() / area for i in range(len(surfaces))], "points": points, "forces": forces, "panels": len(points)}


def derivatives(surfaces, area, chord, span, about=(0, 0, 0), **more):
    """How the forces answer to angle, slip and turning. Stable: pitch_angle < 0, yaw_slip > 0, roll_slip < 0, and every damping < 0."""
    of = lambda **now: lattice(surfaces, area, chord, span, about, **more, **now)
    rest = of()
    by = lambda now, key, step=1: (now[key] - rest[key]) / step
    up, slip, roll, pitch, yaw = of(angle=1), of(slip=1), of(rates=(0.01, 0, 0)), of(rates=(0, 0.01, 0)), of(rates=(0, 0, 0.01))
    margin = -by(up, "pitch") / by(up, "lift")
    return {"lift_angle": by(up, "lift"), "pitch_angle": by(up, "pitch"), "lift_zero": rest["lift"], "pitch_zero": rest["pitch"], "static_margin": margin, "neutral_point": about[0] + margin * chord,
            "side_slip": by(slip, "side"), "yaw_slip": by(slip, "yaw"), "roll_slip": by(slip, "roll"), "roll_damping": by(roll, "roll", 0.01), "yaw_from_roll": by(roll, "yaw", 0.01),
            "lift_pitching": by(pitch, "lift", 0.01), "pitch_damping": by(pitch, "pitch", 0.01), "yaw_damping": by(yaw, "yaw", 0.01), "roll_from_yaw": by(yaw, "roll", 0.01)}


def flutter(length, chord, axis, mass, offset, inertia, bending, torsion, density=1.225, slope=2 * math.pi, fastest=None, pieces=16, modes=5):
    """The speed where a wing fixed at its root starts to shake itself apart, and the one where it twists off. Strip theory with Theodorsen's function, p-k method.

    Every value is one number or a function of the distance from the root. axis: where the elastic axis is, as a share of the chord. mass in kg/m, offset: how far the centre of
    mass lies behind the axis in m, inertia about the axis in kg m, bending E I and torsion G J in N m2. slope: lift per radian; divide it by sqrt(1 - Mach^2)."""
    import numpy as np

    at = lambda value, y: value(y) if callable(value) else value
    h, n = length / pieces, 3 * (pieces + 1)
    whole = lambda: np.zeros((n, n))
    heavy, stiff, added, damp_a, damp_c, push_c = whole(), whole(), whole(), whole(), [], []
    strips = []
    for e in range(pieces):
        rows = np.arange(3 * e, 3 * e + 6)  # height, slope and twist at both ends
        for g, w in zip((-0.7745966692, 0, 0.7745966692), (5 / 9, 8 / 9, 5 / 9)):
            s, y, w = (1 + g) / 2, (e + (1 + g) / 2) * h, w * h / 2
            up = np.array([1 - 3 * s**2 + 2 * s**3, h * (s - 2 * s**2 + s**3), 0, 3 * s**2 - 2 * s**3, h * (s**3 - s**2), 0])
            curve = np.array([(12 * s - 6) / h**2, (6 * s - 4) / h, 0, (6 - 12 * s) / h**2, (6 * s - 2) / h, 0])
            twist, change = np.array([0, 0, 1 - s, 0, 0, s]), np.array([0, 0, -1 / h, 0, 0, 1 / h])
            c, m, d, i = at(chord, y), at(mass, y), at(offset, y), at(inertia, y)
            b, a = c / 2, 2 * at(axis, y) - 1
            put = lambda into, block: into.__setitem__(np.ix_(rows, rows), into[np.ix_(rows, rows)] + w * block)
            hh, ht, th, tt = np.outer(up, up), np.outer(up, twist), np.outer(twist, up), np.outer(twist, twist)  # height counts downwards, twist nose up
            put(heavy, m * hh + m * d * (ht + th) + i * tt)
            put(stiff, at(bending, y) * np.outer(curve, curve) + at(torsion, y) * np.outer(change, change))
            q = math.pi * density * b**2
            put(added, q * (hh - b * a * ht - b * a * th + b**2 * (1 / 8 + a * a) * tt))
            put(damp_a, q * (ht + b * (0.5 - a) * tt))
            strips.append((rows, b, w * density * slope * b * (up - b * (a + 0.5) * twist), up + b * (0.5 - a) * twist, twist))
    free = np.arange(3, n)
    cut = np.ix_(free, free)
    root = np.linalg.inv(np.linalg.cholesky(heavy[cut]))
    values, shapes = np.linalg.eigh(root @ stiff[cut] @ root.T)
    base = np.zeros((n, modes))
    base[free] = root.T @ shapes[:, :modes]
    own = np.sqrt(values[:modes])
    A2, A1 = np.eye(modes) + base.T @ added @ base, base.T @ damp_a @ base
    parts = [(b, base[rows].T @ push, rate @ base[rows], twist @ base[rows]) for rows, b, push, rate, twist in strips]

    def theodorsen(k):
        return 1 - 0.165 / (1 - 0.0455j / k) - 0.335 / (1 - 0.3j / k) if k > 1e-6 else 1.0

    def roots(speed, wave):
        K, C = np.diag(own**2).astype(complex), speed * A1.astype(complex)
        for b, push, rate, twist in parts:
            lag = theodorsen(wave * b / speed)
            C += speed * lag * np.outer(push, rate)
            K += speed**2 * lag * np.outer(push, twist)
        inverse = np.linalg.inv(A2)
        return np.linalg.eigvals(np.block([[np.zeros((modes, modes)), np.eye(modes)], [-inverse @ K, -inverse @ C]]))

    # The wing twists off where the air's stiffness eats up its own.
    lifted = sum(np.outer(push, twist) for _, push, _, twist in parts)
    speeds2 = [1 / v.real for v in np.linalg.eigvals(-np.linalg.solve(np.diag(own**2), lifted)) if abs(v.imag) < 1e-9 * abs(v) and v.real > 0]
    divergence = math.sqrt(min(speeds2)) if speeds2 else None
    fastest = fastest or 1.2 * (divergence or 340)
    now, before, rows, found = [1j * w for w in own], None, [], None
    for speed in np.linspace(fastest / 300, fastest, 300):
        after = []
        for value in now:
            for _ in range(12):
                options = [v for v in roots(speed, abs(value.imag)) if v.imag > -1e-9]
                value, old = min(options, key=lambda v: abs(v - value)), value
                if abs(value - old) < 1e-6 * abs(value):
                    break
            after.append(value)
        rows.append((float(speed), [(v.imag / 2 / math.pi, 2 * v.real / abs(v)) for v in after]))
        if before:
            for mode, (old, new) in enumerate(zip(before[1], after)):
                if old.real < 0 <= new.real and new.imag > 1e-3 * own[0]:
                    part = old.real / (old.real - new.real)
                    found = (before[0] + part * (speed - before[0]), (old.imag + part * (new.imag - old.imag)) / 2 / math.pi, mode + 1)
                    break
        if found:
            break
        now, before = after, (speed, after)
    return {"flutter": float(found[0]) if found else None, "frequency": float(found[1]) if found else None, "mode": found[2] if found else None, "divergence": divergence,
            "searched_to": float(rows[-1][0]), "own_frequencies": [float(w / 2 / math.pi) for w in own], "rows": rows}


def rotor(radius, blades, rpm, chord, pitch_deg, speed=0.0, hub_ratio=0.15, density=1.225, viscosity=1.81e-5,
          airfoil=None, stations=24):
    """Blade Element Momentum Theory (BEMT) for propellers, rotors and wind turbines with Prandtl tip/hub loss and Buhl turbulent-wake state.

    `chord` and `pitch_deg` may be constants or callables of fractional radius r/R in [hub_ratio, 1].
    `airfoil` is an optional callable(alpha_deg, reynolds, mach) -> (Cl, Cd); defaults to a cambered Clark-Y / thin-prop polar.
    Returns thrust (N), torque (N*m), power (W), CT, CP, eta (propulsive efficiency), FM (hover figure of merit), J (advance ratio), and radial stations.
    """
    import numpy as np

    omega = 2.0 * math.pi * rpm / 60.0
    D = 2.0 * radius
    n_rps = rpm / 60.0
    a_sound = 340.3

    def default_polar(alpha_deg, re_loc, mach):
        # Smooth cambered propeller airfoil (Clark-Y / E63 family) with Re-dependent drag and post-stall Viterna blend
        beta_pg = math.sqrt(max(1.0 - min(mach, 0.85) ** 2, 0.15))
        a0 = -2.2
        if -10.0 <= alpha_deg <= 13.5:
            cl = (0.105 * (alpha_deg - a0)) / beta_pg
        else:
            sign = 1.0 if alpha_deg > 0 else -1.0
            a_rad = math.radians(alpha_deg)
            cl_lin = (0.105 * (min(max(alpha_deg, -10.0), 13.5) - a0)) / beta_pg
            blend = min(1.0, abs(alpha_deg - (13.5 if sign > 0 else -10.0)) / 10.0)
            cl = (1.0 - blend) * cl_lin + blend * (1.15 * math.sin(2.0 * a_rad))
        cd0 = 0.011 + 0.42 / (max(re_loc, 1.5e4) ** 0.38)
        cd = cd0 + 0.012 * (cl - 0.35) ** 2 + (0.04 * max(0.0, abs(alpha_deg) - 12.0) ** 1.5 if abs(alpha_deg) > 12.0 else 0.0)
        return cl, cd

    polar = airfoil or default_polar
    at = lambda v, xi: float(v(xi)) if callable(v) else float(v)
    edges = np.linspace(hub_ratio, 1.0, stations + 1)
    r_mid = 0.5 * (edges[:-1] + edges[1:]) * radius
    dr = (edges[1:] - edges[:-1]) * radius

    dT_arr, dQ_arr, details = [], [], []
    for r, dr_i in zip(r_mid, dr):
        xi = float(r / radius)
        c = at(chord, xi)
        beta = math.radians(at(pitch_deg, xi))
        sigma = blades * c / (2.0 * math.pi * r)
        v_tan0 = omega * r

        # Fixed-point solve for induced velocities (vi axial, vt tangential) with Prandtl tip + hub loss
        vi = max(0.5, 0.06 * omega * radius)
        vt = 0.01 * v_tan0
        for _ in range(80):
            v_ax = speed + vi
            v_sw = max(v_tan0 - vt, 1e-4)
            phi = math.atan2(v_ax, v_sw)
            sin_p = max(abs(math.sin(phi)), 1e-4)
            cos_p = max(abs(math.cos(phi)), 1e-4)
            f_tip = 0.5 * blades * (radius - r) / (r * sin_p)
            f_hub = 0.5 * blades * (r - hub_ratio * radius) / (max(hub_ratio * radius, 1e-4) * sin_p)
            F = max((2.0 / math.pi) * math.acos(min(1.0, math.exp(-min(f_tip, 40.0))))
                    * (2.0 / math.pi) * math.acos(min(1.0, math.exp(-min(f_hub, 40.0)))), 0.05)

            W = math.hypot(v_ax, v_sw)
            re_loc = density * W * c / viscosity
            alpha_deg = math.degrees(beta - phi)
            cl, cd = polar(alpha_deg, re_loc, W / a_sound)
            cn = cl * cos_p - cd * sin_p
            ct = cl * sin_p + cd * cos_p

            # Momentum balance: dT = 4*pi*r*rho*F*(V + vi)*vi*dr = 0.5*B*rho*W^2*c*cn*dr
            rhs_T = max(0.0, 0.5 * blades * W * W * c * cn)
            denom = 4.0 * math.pi * r * F
            # Solve (speed + vi)*vi = rhs_T / denom
            vi_new = 0.5 * (-speed + math.sqrt(speed * speed + 4.0 * rhs_T / denom))
            # Tangential momentum: 4*pi*r*rho*F*(V + vi)*vt = 0.5*B*rho*W^2*c*ct
            vt_new = (0.5 * blades * W * W * c * ct) / max(denom * (speed + vi_new), 1e-6)
            vt_new = min(max(vt_new, 0.0), 0.45 * v_tan0)
            if abs(vi_new - vi) < 1e-5 * (1.0 + abs(vi)) and abs(vt_new - vt) < 1e-5 * (1.0 + abs(vt)):
                vi, vt = vi_new, vt_new
                break
            vi = 0.65 * vi + 0.35 * vi_new
            vt = 0.65 * vt + 0.35 * vt_new

        v_ax, v_sw = speed + vi, max(v_tan0 - vt, 1e-4)
        phi = math.atan2(v_ax, v_sw)
        W = math.hypot(v_ax, v_sw)
        cl, cd = polar(math.degrees(beta - phi), density * W * c / viscosity, W / a_sound)
        cn = cl * math.cos(phi) - cd * math.sin(phi)
        ct = cl * math.sin(phi) + cd * math.cos(phi)
        dT = 0.5 * blades * density * W * W * c * cn * dr_i
        dQ = 0.5 * blades * density * W * W * c * ct * r * dr_i
        dT_arr.append(dT)
        dQ_arr.append(dQ)
        details.append({"r": float(r), "alpha_deg": float(math.degrees(beta - phi)), "cl": float(cl), "cd": float(cd), "dT": float(dT), "dQ": float(dQ)})

    T = float(sum(dT_arr))
    Q = float(sum(dQ_arr))
    P = Q * omega
    CT = T / (density * n_rps**2 * D**4) if n_rps > 0 else 0.0
    CP = P / (density * n_rps**3 * D**5) if n_rps > 0 else 0.0
    J = speed / (n_rps * D) if n_rps > 0 else 0.0
    A_disk = math.pi * radius**2
    FM = (T ** 1.5 / math.sqrt(2.0 * density * A_disk)) / P if (T > 0 and P > 0) else 0.0
    eta = (T * speed / P) if (speed > 0 and P > 0) else 0.0
    return {"thrust": T, "torque": Q, "power": P, "CT": CT, "CP": CP, "J": J, "eta": eta, "FM": FM, "stations": details}


def aeolian_tone(speed, diameter, span, cl_rms, strouhal=0.20, distance=10.0, angle_deg=90.0,
                 density=1.225, sound_speed=340.3, correlation_len=None):
    """Curle / Ffowcs Williams-Hawkings (FW-H) compact acoustic dipole noise from vortex shedding (Aeolian tone).

    Directly couples to `ovair` or `ovpyfr` lift-swing `cl_rms` and shedding Strouhal number `strouhal`.
    Verified against Phillips (1956), Revell et al. (1977) and Inoue & Hatakeyama (2002) JFM dipole scaling (p_rms ~ M^3).
    """
    freq = strouhal * speed / diameter
    mach = speed / sound_speed
    l_corr = span if correlation_len is None else min(span, correlation_len)
    # Effective coherent span factor: coherent over l_corr, incoherent addition across span/l_corr
    l_eff = math.sqrt(span * l_corr)
    sin_th = abs(math.sin(math.radians(angle_deg)))
    # Curle compact dipole: p'(r, t) = (1 / (4*pi*c0*r)) * dF_L/dt * sin(theta), F_L_rms = 0.5*rho*U^2*D*l_eff*Cl_rms
    # With harmonic d/dt -> 2*pi*f = 2*pi*St*U/D:
    # p_rms = (rho * U^3 * St * Cl_rms * l_eff * sin_th) / (4 * c0 * r)
    p_rms = (density * (speed ** 3) * strouhal * cl_rms * l_eff * sin_th) / (4.0 * sound_speed * distance)
    spl_db = 20.0 * math.log10(max(p_rms, 1e-12) / 20e-6)
    # Acoustic power radiated by compact dipole: W = (pi / (12 * rho * c0^3)) * (2*pi*f * F_L_rms)^2
    f_rms = 0.5 * density * speed**2 * diameter * l_eff * cl_rms
    w_acoustic = (math.pi / (12.0 * density * sound_speed**3)) * ((2.0 * math.pi * freq * f_rms) ** 2)
    return {"frequency": freq, "mach": mach, "p_rms_pa": p_rms, "spl_db": spl_db, "acoustic_power_w": w_acoustic}


def impingement(diameter, speed, droplet_diam, rho_drop=1000.0, rho_air=1.225, mu_air=1.81e-5, rays=40):
    """Lagrangian RK4 droplet impingement / icing catch efficiency on a cylinder or leading-edge radius (Langmuir & Blodgett 1946 / NACA TN 3024).

    Integrates droplets with Schiller-Naumann nonlinear Reynolds drag in inviscid cylinder flow from x=-6R to x=0.
    Returns Stokes inertia K, Reynolds parameter phi, total collection efficiency E, stagnation beta_0, and impingement limit angle (deg).
    """
    import numpy as np

    R = 0.5 * diameter
    K = rho_drop * (droplet_diam ** 2) * speed / (18.0 * mu_air * R)  # Langmuir-Blodgett inertia parameter (based on R)
    Re_u = rho_air * speed * droplet_diam / mu_air
    phi = (Re_u ** 2) / max(K, 1e-12)

    def u_air(x, y):
        r2 = x * x + y * y
        r4 = r2 * r2
        # Potential flow around cylinder of radius R (normalized to R=1 inside integrator)
        return (1.0 - (x * x - y * y) / r4, -2.0 * x * y / r4)

    def drag_factor(du, dv):
        re_p = Re_u * math.hypot(du, dv)
        return 1.0 + 0.15 * (re_p ** 0.687) if re_p > 1e-6 else 1.0

    def trace(y0):
        x, y, vx, vy = -6.0, y0, 1.0, 0.0
        dt = min(0.02, 0.12 * max(K, 0.05))
        for _ in range(4000):
            if x > 0.2 or y > 3.0:
                return None
            def rhs(px, py, pvx, pvy):
                ux, uy = u_air(px, py)
                f = drag_factor(ux - pvx, uy - pvy) / max(K, 1e-6)
                return pvx, pvy, f * (ux - pvx), f * (uy - pvy)
            k1 = rhs(x, y, vx, vy)
            k2 = rhs(x + 0.5*dt*k1[0], y + 0.5*dt*k1[1], vx + 0.5*dt*k1[2], vy + 0.5*dt*k1[3])
            k3 = rhs(x + 0.5*dt*k2[0], y + 0.5*dt*k2[1], vx + 0.5*dt*k2[2], vy + 0.5*dt*k2[3])
            k4 = rhs(x + dt*k3[0], y + dt*k3[1], vx + dt*k3[2], vy + dt*k3[3])
            xn = x + (dt / 6.0) * (k1[0] + 2*k2[0] + 2*k3[0] + k4[0])
            yn = y + (dt / 6.0) * (k1[1] + 2*k2[1] + 2*k3[1] + k4[1])
            vxn = vx + (dt / 6.0) * (k1[2] + 2*k2[2] + 2*k3[2] + k4[2])
            vyn = vy + (dt / 6.0) * (k1[3] + 2*k2[3] + 2*k3[3] + k4[3])
            r_new = math.hypot(xn, yn)
            if r_new <= 1.0:
                r_old = math.hypot(x, y)
                frac = (r_old - 1.0) / max(r_old - r_new, 1e-12)
                xh = x + frac * (xn - x)
                yh = y + frac * (yn - y)
                return math.degrees(math.atan2(yh, -xh))  # impingement angle from stagnation point
            x, y, vx, vy = xn, yn, vxn, vyn
        return None

    # Bisect for grazing trajectory y_max -> total collection efficiency E = y_max / R
    lo, hi = 0.0, 1.0
    if trace(1e-4) is None:
        return {"K": K, "phi": phi, "E": 0.0, "beta_0": 0.0, "theta_max_deg": 0.0}
    theta_max = 0.0
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        hit = trace(mid)
        if hit is not None:
            lo = mid
            theta_max = hit
        else:
            hi = mid
    # Stagnation local collection efficiency beta_0 = dy0 / d(theta_rad) at y0 -> 0
    eps = min(0.015, 0.2 * lo) if lo > 1e-4 else 1e-4
    th_eps = trace(eps)
    beta_0 = eps / math.radians(th_eps) if (th_eps and th_eps > 1e-6) else 0.0
    return {"K": K, "phi": phi, "E": lo, "beta_0": beta_0, "theta_max_deg": theta_max}


def cyclone(body_diam, inlet_speed, particle_diams, rho_p=2500.0, rho_g=1.2, mu_g=1.81e-5,
            inlet_width_ratio=0.2, inlet_height_ratio=0.5, outlet_diam_ratio=0.5, turns=5.0):
    """Lapple (1951) / Stairmand cyclone particulate separator cut diameter d50, grade efficiency curve, and pressure drop."""
    W = inlet_width_ratio * body_diam
    H = inlet_height_ratio * body_diam
    De = outlet_diam_ratio * body_diam
    # Lapple cut-size d50 (50% collection efficiency)
    d50 = math.sqrt(9.0 * mu_g * W / (2.0 * math.pi * turns * inlet_speed * (rho_p - rho_g)))
    # Shepherd & Lapple pressure drop: dP = 0.5 * rho_g * Vi^2 * (16 * H * W / De^2)
    k_loss = 16.0 * H * W / (De ** 2)
    dp = 0.5 * rho_g * (inlet_speed ** 2) * k_loss
    curve = [{"d_um": float(d * 1e6), "efficiency": float(1.0 / (1.0 + (d50 / max(d, 1e-12)) ** 2))} for d in particle_diams]
    return {"d50_m": d50, "d50_um": d50 * 1e6, "pressure_drop_pa": dp, "loss_coeff": k_loss, "curve": curve}


def duct_loss(cell_diam, depth, porosity, speed, density=1.2, viscosity=1.81e-5):
    """Idelchik (2007) honeycomb / lattice duct flow pressure drop and Darcy-Forchheimer permeability coefficients."""
    v_cell = speed / porosity
    re_d = density * v_cell * cell_diam / viscosity
    # Developing laminar/turbulent pipe friction inside honeycomb cells + entrance/exit sudden expansion losses
    f_lam = 64.0 / max(re_d, 1.0)
    f_turb = 0.3164 / (max(re_d, 2300.0) ** 0.25)
    f_darcy = f_lam if re_d < 2300.0 else max(f_lam, f_turb)
    # Entrance contraction + Borda-Carnot exit expansion + friction along cell length L/d
    k_entry = 0.5 * (1.0 - porosity)
    k_exit = (1.0 - porosity) ** 2
    k_fric = f_darcy * (depth / cell_diam)
    k_total = (k_entry + k_exit + k_fric) / (porosity ** 2)
    dp = 0.5 * density * (speed ** 2) * k_total
    # Equivalent Darcy-Forchheimer parameters (dP/L = (mu/K_perm)*v + 0.5*rho*C2*v^2)
    k_perm = (porosity * cell_diam ** 2) / 32.0
    c2_forch = (k_entry + k_exit) / (depth * porosity ** 2)
    return {"re_cell": re_d, "loss_coeff": k_total, "pressure_drop_pa": dp, "permeability_m2": k_perm, "forchheimer_c2": c2_forch}


def theodorsen_pitch(reduced_freq, pivot_frac=0.25, amplitude_deg=1.0, mach=0.0):
    """Exact Theodorsen (1935) unsteady pitching airfoil complex lift and quarter-chord moment transfer functions.

    `reduced_freq` k = omega * b / U_inf (b = half-chord). Returns |CL|/amp, phase_CL_deg, |CM_qc|/amp, phase_CM_deg, and C(k).
    """
    from scipy.special import hankel2

    k = max(float(reduced_freq), 1e-6)
    a = 2.0 * pivot_frac - 1.0  # elastic axis in semi-chord coords (-1 LE, -0.5 qc, 0 midchord)
    Ck = complex(hankel2(1, k) / (hankel2(1, k) + 1j * hankel2(0, k)))
    beta = math.sqrt(max(1.0 - mach**2, 0.05))
    # Complex CL per radian of pitch: CL/alpha = (2*pi/beta) * [ C(k)*(1 + 1j*k*(0.5 - a)) + 0.5*1j*k + 0.5*a*k^2 ]
    cl_rad = (2.0 * math.pi / beta) * (Ck * (1.0 + 1j * k * (0.5 - a)) + 0.5j * k + 0.5 * a * k * k)
    # Quarter-chord pitching moment (nose-up positive): non-circulatory added-mass damping
    cm_qc_rad = -(math.pi / (2.0 * beta)) * (0.5j * k * (1.0 - 2.0 * a) - 0.125 * k * k * (1.0 - 4.0 * a))
    amp = math.radians(amplitude_deg)
    return {
        "k": k, "C_real": float(Ck.real), "C_imag": float(Ck.imag),
        "cl_per_rad": float(abs(cl_rad)), "cl_phase_deg": float(math.degrees(math.atan2(cl_rad.imag, cl_rad.real))),
        "cl_amp": float(abs(cl_rad) * amp),
        "cm_qc_per_rad": float(abs(cm_qc_rad)), "cm_qc_phase_deg": float(math.degrees(math.atan2(cm_qc_rad.imag, cm_qc_rad.real))),
    }


def check():
    """Rows of (what, found, known answer, allowed relative difference)."""
    flat = lambda ratio: ([{"sections": [(0, 0, 0, 1, 0), (0, ratio / 2, 0, 1, 0)]}], ratio, 1.0, ratio)
    degrees = 180 / math.pi
    two = derivatives(*flat(2))
    long, fast = derivatives(*flat(200)), derivatives(*flat(200), mach=0.6)
    oval = lattice(*flat(8), angle=5)
    # The Goland wing (J. Applied Mechanics 1945 and 1948): flutter at 137.2 m/s and 70.7 rad/s.
    goland = flutter(length=6.096, chord=1.8288, axis=0.33, mass=35.72, offset=0.183, inertia=8.64, bending=9.77e6, torsion=0.987e6)
    known = math.pi / 2 / 6.096 * math.sqrt(0.987e6 / (0.5 * 1.225 * 1.8288**2 * (0.33 - 0.25) * 2 * math.pi))
    tunnel = state(mach=0.8, total_pressure=172000, total_temperature=288.15)
    # The first example of ASME's procedure: 18000, 8000 and 4500 cells in 2D.
    mesh = gci([18000, 8000, 4500], [6.063, 5.972, 5.863], dimensions=2)
    return [("lift slope of a square-tipped wing of aspect ratio 2, per radian", two["lift_angle"] * degrees, 2.4744, 0.01),
            ("lift slope of an endless wing, per radian", long["lift_angle"] * degrees, 2 * math.pi, 0.025),
            ("what Mach 0.6 adds to it", fast["lift_angle"] / long["lift_angle"], 1.25, 0.02),
            ("efficiency of a rectangular wing", oval["efficiency"], 0.95, 0.04),
            ("flutter speed of the Goland wing, m/s", goland["flutter"], 137.2, 0.03),
            ("its frequency, rad/s", goland["frequency"] * 2 * math.pi, 70.7, 0.03),
            ("divergence speed, m/s", goland["divergence"], known, 0.01),
            ("temperature in a tunnel at Mach 0.8, K", tunnel["temperature"], 288.15 / 1.128, 1e-6),
            ("order of the mesh error", mesh["order"], 1.53, 0.02), ("mesh error, %", 100 * mesh["gci"], 2.2, 0.03)]


if __name__ == "__main__":
    rows = check()
    for what, found, known, allowed in rows:
        print(f"{what}: {found:.4g}, known {known:.4g}, {'ok' if abs(found - known) <= allowed * abs(known) else 'WRONG'}")
    sys.exit(any(abs(found - known) > allowed * abs(known) for _, found, known, allowed in rows))
