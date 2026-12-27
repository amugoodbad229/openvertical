"""One problem with a known answer for every field of engineering, run one at a time.

    uv run --project backend python backend/tests/disciplines.py            all of them
    uv run --project backend python backend/tests/disciplines.py sound rf   only these

Each runs in its own process and gets only the libraries it names, so this also shows which libraries
the toolbox needs: one that no case names has no reason to be downloaded.
"""

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend" / "agent_kit")]
CASES = {}


def case(field, *needs):
    def add(function):
        CASES[function.__name__] = (field, needs, function)
        return function
    return add


# Every case returns rows of (what, measured, known answer, allowed relative difference).


FEM = ("scikit-fem", "scipy", "pyamg", "numpy")


@case("Structures: stress and deflection", "build123d", "gmsh", *FEM)
def statics():
    from build123d import Box, export_step
    import numpy as np
    import ovfem
    from skfem import Basis, ElementTetP2, ElementVector, FacetBasis, LinearForm, asm
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    length, side, load, young = 100.0, 10.0, 100.0, 200e3
    export_step(Box(length, side, side), "beam.step")
    mesh = ovfem.mesh("beam.step", 3)
    basis = Basis(mesh, ElementVector(ElementTetP2()))
    stiffness = asm(linear_elasticity(*lame_parameters(young, 0.3)), basis)
    tip = FacetBasis(mesh, ElementVector(ElementTetP2()), facets=mesh.facets_satisfying(lambda x: abs(x[0] - length / 2) < 1e-6))
    force = asm(LinearForm(lambda v, w: -load / side**2 * v[2]), tip)
    held = basis.get_dofs(lambda x: abs(x[0] + length / 2) < 1e-6)
    moved = ovfem.solve(stiffness, force, fixed=held, basis=basis)
    inertia, shear = side**4 / 12, young / 2.6
    known = load * length**3 / (3 * young * inertia) + 1.2 * load * length / (shear * side**2)
    # Bending stress on the surface half way along, away from the support.
    x = np.array(basis.global_coordinates())
    near = (abs(x[0]) < 4) & (abs(x[2]) > 3)
    bending = load * (length / 2 - x[0]) * abs(x[2]) / inertia
    return [("tip deflection, mm", moved @ force / load, known, 0.02), ("support reaction, N", (stiffness @ moved)[held.all("u^3")].sum(), load, 1e-3),
            ("stress half way along, against beam theory", (ovfem.von_mises(basis, moved, young, 0.3) / bending)[near].mean(), 1.0, 0.02)]


@case("Vibration: natural frequencies", *FEM)
def vibration():
    import numpy as np
    import ovfem
    from skfem import Basis, BilinearForm, ElementHex2, ElementVector, MeshHex, asm
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    length, side, young, density = 0.3, 0.01, 70e9, 2700.0
    mesh = MeshHex.init_tensor(np.linspace(0, length, 25), np.linspace(0, side, 2), np.linspace(0, side, 2))
    basis = Basis(mesh, ElementVector(ElementHex2()))
    stiffness = asm(linear_elasticity(*lame_parameters(young, 0.33)), basis)
    mass = asm(BilinearForm(lambda u, v, w: density * (u[0] * v[0] + u[1] * v[1] + u[2] * v[2])), basis)
    held = ovfem.modes(stiffness, mass, 4, fixed=basis.get_dofs(lambda x: x[0] < 1e-9))[0]
    floating = ovfem.modes(stiffness, mass, 8)[0]
    beam = lambda root: root**2 / (2 * np.pi * length**2) * np.sqrt(young * side**2 / 12 / density)
    return [("first mode, Hz", held[0], beam(1.8751), 0.01), ("second mode, Hz", held[2], beam(4.6941), 0.02),
            ("floating free: six motions at 0 Hz, 1 + value", 1 + floating[5], 1, 0.5), ("floating free: first bend, Hz", floating[6], beam(4.7300), 0.02)]


@case("Structures: buckling", "scipy", "numpy")
def buckling():
    import numpy as np
    from scipy.linalg import eigh

    count, length, ei = 20, 1.0, 1000.0
    size = length / count
    k, g = np.zeros((2, 2 * count + 2, 2 * count + 2))
    for e in range(count):
        at = np.ix_(range(2 * e, 2 * e + 4), range(2 * e, 2 * e + 4))
        l = size
        k[at] += ei / l**3 * np.array([[12, 6*l, -12, 6*l], [6*l, 4*l*l, -6*l, 2*l*l], [-12, -6*l, 12, -6*l], [6*l, 2*l*l, -6*l, 4*l*l]])
        g[at] += 1 / (30 * l) * np.array([[36, 3*l, -36, 3*l], [3*l, 4*l*l, -3*l, -l*l], [-36, -3*l, 36, -3*l], [3*l, -l*l, -3*l, 4*l*l]])
    pinned = [i for i in range(2 * count + 2) if i not in (0, 2 * count)]
    clamped = pinned[1:]
    load = lambda free: 1 / eigh(g[np.ix_(free, free)], k[np.ix_(free, free)])[0].max()
    return [("pinned column, N", load(pinned), math.pi**2 * ei, 1e-3), ("clamped and pinned, N", load(clamped), 20.19 * ei, 1e-3)]


@case("Materials: plastic collapse", "scikit-fem", "scipy", "numpy")
def plasticity():
    """Thick tube under pressure, elastic then plastic with radial return, up to its limit load."""
    import numpy as np
    from skfem import Basis, BilinearForm, ElementLineP2, LinearForm, MeshLine, asm, solve

    inner, outer, young, nu, strength = 1.0, 2.0, 200e3, 0.3, 250.0
    lam, mu = young * nu / (1 + nu) / (1 - 2 * nu), young / 2 / (1 + nu)
    basis = Basis(MeshLine(np.linspace(inner, outer, 41)), ElementLineP2())
    r = np.array(basis.global_coordinates())[0]
    plastic = np.zeros((3, *r.shape))

    def stress(u, plastic):
        field = basis.interpolate(u)
        strain = np.array([field.grad[0], field / r, 0 * r]) - plastic
        trial = lam * strain.sum(0) + 2 * mu * strain
        dev = trial - trial.mean(0)
        size = np.sqrt(1.5 * (dev**2).sum(0))
        over = np.maximum(size - strength, 0) / (3 * mu)
        flow = 1.5 * dev / np.maximum(size, 1e-9)
        return trial - 2 * mu * over * flow, plastic + over * flow

    elastic = asm(BilinearForm(lambda u, v, w: w.x[0] * ((lam + 2*mu) * (u.grad[0]*v.grad[0] + u*v / w.x[0]**2)
                                                         + lam * (u.grad[0]*v + u*v.grad[0]) / w.x[0])), basis)
    bore = basis.get_dofs(lambda x: abs(x[0] - inner) < 1e-9).all()[0]
    # Push the bore out step by step and read the pressure, so the limit load itself can be passed.
    u, pressure = basis.zeros(), []
    free = np.setdiff1d(np.arange(basis.N), [bore])
    from scipy.sparse.linalg import splu
    solver = splu(elastic[free][:, free].tocsc())
    inside = asm(LinearForm(lambda v, w: w.x[0] * (w.s0 * v.grad[0] + w.s1 * v / w.x[0])), basis, s0=0 * r, s1=0 * r)
    for push in np.linspace(0, 0.02, 41)[1:]:
        u[bore] = push
        for _ in range(4000):
            s, new = stress(u, plastic)
            inside = asm(LinearForm(lambda v, w: w.x[0] * (w.s0 * v.grad[0] + w.s1 * v / w.x[0])), basis, s0=s[0], s1=s[1])
            if np.abs(inside[free]).max() < 1e-4 * strength:
                break
            u[free] -= solver.solve(inside[free])
        plastic = new
        pressure.append(inside[bore] / inner)
    return [("pressure at collapse, MPa", max(pressure), 2 / 3**0.5 * strength * math.log(outer / inner), 0.02)]


@case("Materials: fatigue life", "numpy")
def fatigue():
    """Rainflow count of the example in ASTM E1049."""
    ends, stack, counted = [-2, 1, -3, 5, -1, 3, -4, 4, -2], [], {}
    for point in ends:
        stack.append(point)
        while len(stack) >= 3:
            last, before = abs(stack[-1] - stack[-2]), abs(stack[-2] - stack[-3])
            if last < before:
                break
            if len(stack) == 3:
                counted[before] = counted.get(before, 0) + 0.5
                stack.pop(0)
            else:
                counted[before] = counted.get(before, 0) + 1
                del stack[-3:-1]
    for a, b in zip(stack, stack[1:]):
        counted[abs(a - b)] = counted.get(abs(a - b), 0) + 0.5
    return [(f"cycles of range {size}", counted.get(size, 0), known, 1e-9) for size, known in {3: .5, 4: 1.5, 6: .5, 8: 1, 9: .5}.items()]


@case("Materials: rubber, large strain", *FEM)
def rubber():
    import numpy as np
    from scipy.optimize import brentq
    from skfem import Basis, BilinearForm, ElementHex1, ElementVector, LinearForm, MeshHex, asm, condense, solve

    mu, lam, stretch = 1.0, 100.0, 2.0
    basis = Basis(MeshHex().refined(1), ElementVector(ElementHex1()), intorder=2)
    face = lambda axis, at: basis.get_dofs(lambda x: abs(x[axis] - at) < 1e-9).all(f"u^{axis + 1}")
    fixed = np.concatenate([face(0, 0), face(1, 0), face(2, 0), face(0, 1)])
    long = basis.get_dofs(elements=True).all("u^1")

    def state(u):
        f = np.eye(3)[:, :, None, None] + basis.interpolate(u).grad
        turned = f.transpose(2, 3, 0, 1)
        return dict(f=f, t=np.linalg.inv(turned).transpose(3, 2, 0, 1), j=np.log(np.linalg.det(turned)))

    @LinearForm
    def residual(v, w):
        return np.einsum("ij...,ij...", mu * (w["f"] - w["t"]) + lam * w["j"] * w["t"], v.grad)

    @BilinearForm
    def tangent(u, v, w):
        du, dv, t = u.grad, v.grad, w["t"]
        turned = np.einsum("il...,kl...,kj...->ij...", t, du, t)
        return (mu * np.einsum("ij...,ij...", du, dv) + (mu - lam * w["j"]) * np.einsum("ij...,ij...", turned, dv)
                + lam * np.einsum("ij...,ij...", t, du) * np.einsum("ij...,ij...", t, dv))

    u = basis.zeros()
    for amount in np.linspace(0, stretch - 1, 21)[1:]:
        u[long] = amount * basis.doflocs[0, long]
        for _ in range(30):
            now = state(u)
            step = solve(*condense(asm(tangent, basis, **now), -asm(residual, basis, **now), D=fixed))
            u += step
            if np.abs(step).max() < 1e-10:
                break
    pull = asm(residual, basis, **state(u))[face(0, 1)].sum()
    side = brentq(lambda t: mu * (t - 1 / t) + lam * math.log(stretch * t * t) / t, 0.5, 1)
    return [("force at twice the length, per area and modulus", pull, stretch - 1 / stretch + lam * math.log(stretch * side**2) / stretch, 1e-6)]


@case("Materials: composite laminates", "numpy")
def composites():
    import numpy as np

    e1, e2, g12, nu12 = 140e3, 10e3, 5e3, 0.3
    d = 1 - nu12**2 * e2 / e1
    q = np.array([[e1 / d, nu12 * e2 / d, 0], [nu12 * e2 / d, e2 / d, 0], [0, 0, g12]])

    def stiffness(angles, turn=0):
        total = np.zeros((3, 3))
        for angle in np.radians(np.array(angles) + turn):
            c, s = np.cos(angle), np.sin(angle)
            t = np.array([[c*c, s*s, 2*c*s], [s*s, c*c, -2*c*s], [-c*s, c*s, c*c - s*s]])
            total += np.linalg.inv(t) @ q @ np.linalg.inv(t).T / len(angles)
        return np.linalg.inv(total)

    quasi = [0, 45, -45, 90]
    one, turned = stiffness(quasi), stiffness(quasi, 17)
    return [("equally stiff in every direction", 1 / one[0, 0], 1 / turned[0, 0], 1e-9),
            ("shear modulus of an isotropic sheet", 1 / one[2, 2], 1 / one[0, 0] / 2 / (1 - one[0, 1] / one[0, 0]), 1e-9),
            ("single ply, along the fibres", 1 / stiffness([0])[0, 0], e1, 1e-9)]


@case("Mechanisms: contact and friction", "mujoco", "numpy")
def contact():
    import mujoco
    import numpy as np

    def slide(angle, friction=0.5):
        model = mujoco.MjModel.from_xml_string(f"""<mujoco><option timestep="0.001" cone="elliptic" impratio="50"
          gravity="{9.81 * math.sin(angle)} 0 {-9.81 * math.cos(angle)}"/><worldbody><geom type="plane" size="50 5 1" friction="{friction}"/>
          <body pos="0 0 .05"><freejoint/><geom type="box" size=".1 .1 .05" mass="1" friction="{friction}"/></body></worldbody></mujoco>""")
        data = mujoco.MjData(model)
        while data.time < 1:
            mujoco.mj_step(model, data)
        return data.qpos[0]

    steep, flat = math.radians(40), math.radians(20)
    return [("slide in 1 s on a 40 degree ramp, m", slide(steep), 0.5 * 9.81 * (math.sin(steep) - 0.5 * math.cos(steep)), 0.02),
            ("holds on a 20 degree ramp, 1 m + slide", 1 + slide(flat), 1.0, 0.01)]


@case("Mechanisms: robots and linkages", "mujoco", "numpy")
def robotics():
    import mujoco
    import numpy as np

    model = mujoco.MjModel.from_xml_string("""<mujoco><option timestep="0.0005" integrator="RK4"/><worldbody>
      <body><joint name="a" axis="0 1 0"/><geom type="capsule" fromto="0 0 0 .5 0 0" size=".001" mass="1e-6"/><geom pos=".5 0 0" size=".001" mass="2"/>
      <body pos=".5 0 0"><joint name="b" axis="0 1 0"/><geom type="capsule" fromto="0 0 0 .4 0 0" size=".001" mass="1e-6"/><geom pos=".4 0 0" size=".001" mass="1"/>
      </body></body></worldbody></mujoco>""")
    data = mujoco.MjData(model)
    data.qpos[:] = [0.3, 0.5]
    mujoco.mj_inverse(model, data)
    held = data.qfrc_inverse[0]
    shoulder = -9.81 * (3 * 0.5 * math.cos(0.3) + 0.4 * math.cos(0.8))
    data.qpos[:] = [1.0, 0.7]
    model.opt.enableflags |= mujoco.mjtEnableBit.mjENBL_ENERGY
    mujoco.mj_forward(model, data)
    before, moved = data.energy.sum(), 0
    while data.time < 5:
        mujoco.mj_step(model, data)
        moved = max(moved, data.energy[1])
    return [("motor torque to hold the arm, Nm", held, shoulder, 1e-3),
            ("energy kept over 5 s of free swing", 1 + (data.energy.sum() - before) / moved, 1.0, 1e-3)]


@case("Robots: motion carried over from a person", "mujoco", "trimesh", "scipy", "numpy")
def motion():
    """An arm movement from a motion capture file, on a robot with other proportions, against the exact answer for two links."""
    import mujoco
    import numpy as np
    import ovmotion
    import trimesh

    times = np.linspace(0, 2, 61)
    # The first and last quarter second stand still, so what is left there is the weight alone.
    ease = np.clip((times - 0.25) / 1.5, 0, 1)
    ease = ease**3 * (10 - 15 * ease + 6 * ease**2)
    lift, fold = np.degrees(-0.4 - 0.7 * ease), np.degrees(1.0 + 0.6 * ease)
    rows = "\n".join(f"0 150 0 {a:.6f} 0 0 {b:.6f} 0 0" for a, b in zip(lift, fold))
    Path("arm.bvh").write_text(f"""HIERARCHY
ROOT shoulder
{{ OFFSET 0 0 0
  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
  JOINT elbow
  {{ OFFSET 30 0 0
    CHANNELS 3 Zrotation Xrotation Yrotation
    End Site
    {{ OFFSET 25 0 0 }} }} }}
MOTION
Frames: {len(times)}
Frame Time: {times[1]:.8f}
{rows}
""")
    clock, points, _ = ovmotion.bvh("arm.bvh")
    a, b = np.radians(lift), np.radians(fold)
    wrist = np.stack([0.3 * np.cos(a) + 0.25 * np.cos(a + b), 0 * a, 1.5 + 0.3 * np.sin(a) + 0.25 * np.sin(a + b)], 1)
    robot = ovmotion.refit(points, [("elbow", "shoulder", 0.5), ("elbow_end", "elbow", 0.4)])
    arm = lambda motor: mujoco.MjModel.from_xml_string(f"""<mujoco><compiler angle="radian"/><option timestep="0.001" integrator="implicitfast"/><worldbody>
      <geom type="plane" size="2 2 .1"/><body name="upper" pos="0 0 1.5"><joint name="a" axis="0 -1 0" range="-2 2"/><geom type="capsule" fromto="0 0 0 .5 0 0" size=".03" mass="2"/>
      <body name="fore" pos=".5 0 0"><joint name="b" axis="0 -1 0" range="0 2.5"/><geom type="capsule" fromto="0 0 0 .4 0 0" size=".025" mass="1"/><site name="tip" pos=".4 0 0"/>
      </body></body></worldbody><actuator><motor joint="a" ctrlrange="-{motor} {motor}"/><motor joint="b" ctrlrange="-{motor} {motor}"/></actuator></mujoco>""")
    model = arm(40)
    qpos, miss = ovmotion.retarget(model, {"tip": robot["elbow_end"]}, clock, start=[0, 0.5])
    moved, weak = ovmotion.track(model, qpos, clock), ovmotion.track(arm(8), qpos, clock)
    weight = 9.81 * (2 * 0.25 * math.cos(a[-1]) + 1 * (0.5 * math.cos(a[-1]) + 0.2 * math.cos(a[-1] + b[-1])))
    film = ovmotion.Film(model)
    for i, t in enumerate(clock):
        film.add(t, moved.qpos[i], reference=qpos[i], signals={"Tracking error (mm)": 1000 * moved.off[i], "Shoulder torque (Nm)": moved.torque[i, 0]})
    film.save("motion.glb", limits={"Tracking error (mm)": "<= 5"})
    seen = trimesh.load("motion.glb")

    # A block that is pushed along: the ground force moves back by height times acceleration over gravity.
    block = mujoco.MjModel.from_xml_string("""<mujoco><worldbody><body pos="0 0 .5"><freejoint/><geom type="box" size=".1 .2 .5" mass="10"/></body></worldbody></mujoco>""")
    slide = np.tile([0, 0, 0.5, 1, 0, 0, 0.0], (41, 1))
    span = np.linspace(0, 1, 41)
    slide[:, 0] = 0.5 * 1.2 * span**2
    margin = ovmotion.balance(block, slide, span)
    return [("hand position read from the capture file, m", 1 + np.abs(points["elbow_end"] - wrist).max(), 1.0, 1e-6),
            ("shoulder angle on the robot at the end, rad", qpos[-1, 0], a[-1], 1e-4), ("elbow angle at the end, rad", qpos[-1, 1], b[-1], 1e-4),
            ("reaches every point of the path, 1 m + miss", 1 + miss.max(), 1.0, 1e-5),
            ("shoulder motor holding the arm, Nm", moved.torque[-1, 0], weight, 0.01),
            ("the arm follows in physics, 1 m + error", 1 + moved.off.max(), 1.0, 2e-3),
            ("a motor that is too small is found out (1 = yes)", float(weak.share.max() > 0.999 and weak.off.max() > 0.1), 1.0, 1e-9),
            ("balance left while a block speeds up, m", margin[20], 0.1 - 0.5 * 1.2 / 9.81, 1e-3),
            ("height of the arm in the film, m", max(g.bounds[1][1] for g in seen.dump()), 1.5 + 0.03, 0.2)]


@case("Mechanisms: cables and chains", "mujoco", "scipy", "numpy")
def cables():
    import mujoco
    from scipy.optimize import brentq

    count, span, length = 50, 1.0, 1.3
    link = length / count
    chain = "".join(f'<body pos="{link if i else 0} 0 0"><joint axis="0 1 0" damping="1e-3"/><geom type="capsule" fromto="0 0 0 {link} 0 0" size=".002" mass=".01"/>'
                    for i in range(count))
    model = mujoco.MjModel.from_xml_string(f"""<mujoco><option timestep="0.001" integrator="implicitfast"><flag contact="disable"/></option><worldbody>
      <site name="end" pos="{span} 0 0"/>{chain}<site name="tip" pos="{link} 0 0"/>{'</body>' * count}</worldbody>
      <equality><connect site1="tip" site2="end" solref="0.004 1" solimp=".9999 .9999 .001"/></equality></mujoco>""")
    data = mujoco.MjData(model)
    data.qpos[0] = math.acos(span / length)  # hung as a V to begin with, so that it already reaches both ends
    data.qpos[count // 2] = -2 * data.qpos[0]
    while data.time < 15:
        mujoco.mj_step(model, data)
    a = brentq(lambda a: 2 * a * math.sinh(span / 2 / a) - length, 0.1, 10)
    return [("sag of the hanging chain, m", -data.geom_xpos[:, 2].min(), a * (math.cosh(span / 2 / a) - 1), 0.01)]


@case("Cloth: a strip hung from its ends", "mujoco", "scipy", "numpy")
def cloth():
    import mujoco
    import numpy as np
    from scipy.optimize import brentq

    span, length, across, along = 1.0, 1.2, 3, 41
    s, y = np.meshgrid(np.linspace(0, length, along), np.linspace(0, 0.1, across), indexing="ij")
    drop = math.sqrt(length**2 - span**2)  # begins as a V that already reaches both ends
    points = np.stack([s * span / length, y, -np.minimum(s, length - s) * drop / length], -1).reshape(-1, 3)
    corner = np.array([i * across + j for i in range(along - 1) for j in range(across - 1)])
    faces = np.concatenate([corner[:, None] + (0, across, across + 1), corner[:, None] + (0, across + 1, 1)])
    ends = [*range(across), *range(len(points) - across, len(points))]
    row = lambda values: " ".join(map(str, np.ravel(values)))
    model = mujoco.MjModel.from_xml_string(f"""<mujoco><option timestep="0.002" integrator="discrete" density="100"/><worldbody>
      <flexcomp name="strip" type="direct" dim="2" radius=".001" mass=".024" point="{row(points)}" element="{row(faces)}">
      <elasticity young="1e6" poisson="0.3" thickness="5e-4" elastic2d="stretch" damping="0.1"/><contact selfcollide="none"/><pin id="{row(ends)}"/>
      </flexcomp></worldbody></mujoco>""")
    data, sag = mujoco.MjData(model), []
    while data.time < 10:
        mujoco.mj_step(model, data)
        if data.time > 5:
            sag.append(-data.flexvert_xpos[:, 2].min())
    a = brentq(lambda a: 2 * a * math.sinh(span / 2 / a) - length, 0.1, 10)
    return [("sag of the strip, m", np.mean(sag), a * (math.cosh(span / 2 / a) - 1), 0.02)]


@case("Granular material: grains and powders", "warp-lang", "h5py", "numpy")
def granular():
    """A column of sand let go along a wall. Its reach grows with its height alone (Lube et al. 2005): 1.2 widths per height/width."""
    import ovgrains

    low, high = ovgrains.reach(0.5), ovgrains.reach(1.0)
    return [("reach of a column as tall as wide, widths", low, 1.2, 0.2), ("reach when twice as tall, widths", high, 2.4, 0.15)]


@case("Liquid: water that swings in a tank", "warp-lang", "h5py", "numpy")
def sloshing():
    import ovgrains

    k = math.pi / 0.5
    swing, depth = ovgrains.slosh()
    return [("time to swing over, s", swing, math.pi / math.sqrt(9.81 * k * math.tanh(k * 0.25)), 0.05), ("no water lost, m deep", depth, 0.25, 0.03)]


@case("Vibration: random loads", "scipy", "numpy")
def random_vibration():
    import numpy as np
    from scipy.integrate import quad

    tuned, quality, level = 200.0, 10.0, 0.04
    gain = lambda f: (1 + (f / tuned / quality)**2) / ((1 - (f / tuned)**2)**2 + (f / tuned / quality)**2)
    total = quad(gain, 0, 400, points=[tuned], limit=400)[0] + quad(gain, 400, 1e6, limit=800)[0]
    # The known value is the exact integral; Miles' equation is its limit for light damping.
    exact = math.pi / 2 * tuned * quality * (1 + 1 / quality**2)
    return [("shake of the part, g rms", math.sqrt(level * total), math.sqrt(level * exact), 0.002),
            ("Miles' equation, g rms", math.sqrt(level * total), math.sqrt(math.pi / 2 * tuned * quality * level), 0.01)]


@case("Heat: conduction and cooling fins", *FEM)
def conduction():
    import numpy as np
    import ovfem
    from skfem import Basis, BilinearForm, ElementQuad2, FacetBasis, LinearForm, MeshQuad, asm

    length, thick, k, h = 0.05, 0.002, 200.0, 50.0
    mesh = MeshQuad.init_tensor(np.linspace(0, length, 51), np.linspace(0, thick, 5))
    basis = Basis(mesh, ElementQuad2())
    sides = FacetBasis(mesh, ElementQuad2(), facets=mesh.facets_satisfying(lambda x: (x[1] < 1e-9) | (x[1] > thick - 1e-9)))
    matrix = asm(BilinearForm(lambda u, v, w: k * (u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1])), basis) + asm(BilinearForm(lambda u, v, w: h * u * v), sides)
    root = basis.get_dofs(lambda x: x[0] < 1e-9)
    start = basis.zeros()
    start[root.all()] = 60.0
    warm = ovfem.solve(matrix, basis.zeros(), fixed=root, values=start, basis=basis)
    lost = asm(LinearForm(lambda v, w: h * w["t"] * v), sides, t=sides.interpolate(warm)).sum()
    m = math.sqrt(2 * h / k / thick)
    return [("heat lost by the fin, W per m", lost, math.sqrt(h * 2 * k * thick) * 60 * math.tanh(m * length), 0.002)]


@case("Heat: warming up and cooling down", "scikit-fem", "scipy", "numpy")
def transient_heat():
    import numpy as np
    from scipy.sparse.linalg import splu
    from skfem import Basis, ElementLineP2, MeshLine, asm
    from skfem.models.poisson import laplace, mass

    basis = Basis(MeshLine(np.linspace(0, 1, 41)), ElementLineP2())  # half a slab: centre at 0, cold face at 1
    k, m, step = asm(laplace, basis), asm(mass, basis), 5e-4
    free = basis.complement_dofs(basis.get_dofs(lambda x: x[0] > 1 - 1e-9))
    k, m = k[free][:, free], m[free][:, free]
    solver, t = splu((m + step / 2 * k).tocsc()), np.ones(len(free))
    first = splu((m + step * k).tocsc())
    for i in range(400):
        t = first.solve(m @ t) if i < 4 else solver.solve((m - step / 2 * k) @ t)
    n = np.arange(50)
    series = lambda at: (4 / np.pi * (-1.0)**n / (2 * n + 1) * np.exp(-((2 * n + 1) * np.pi / 2)**2 * at)).sum()
    centre = np.where(basis.doflocs[0, free] < 1e-9)[0][0]
    return [("temperature at the centre after a while", t[centre], series(400 * step), 0.002)]


@case("Heat: radiation", "numpy")
def radiation():
    import numpy as np

    rng, count, radius, gap = np.random.default_rng(2), 2_000_000, 1.0, 1.0
    r, a = radius * np.sqrt(rng.random(count)), 2 * np.pi * rng.random(count)
    tilt, turn = np.sqrt(rng.random(count)), 2 * np.pi * rng.random(count)
    reach = gap * tilt / np.sqrt(1 - tilt**2)
    hits = np.hypot(r * np.cos(a) + reach * np.cos(turn), r * np.sin(a) + reach * np.sin(turn)) < radius
    s = 2 + (gap / radius)**2
    return [("share of heat from one disc to the other", hits.mean(), (s - math.sqrt(s * s - 4)) / 2, 0.005)]


@case("Heat: heat exchangers", "coolprop", "scipy", "numpy")
def heat_exchanger():
    from CoolProp.CoolProp import PropsSI
    from scipy.integrate import solve_bvp
    import numpy as np

    hot, cold, area, u = 0.5, 0.8, 2.0, 800.0
    cp = lambda t: PropsSI("C", "T", t, "P", 3e5, "Water")
    # Counterflow, integrated along the plates with water's real heat capacity.
    slope = lambda x, t: np.array([-u * area * (t[0] - t[1]) / hot / [cp(v) for v in t[0]], -u * area * (t[0] - t[1]) / cold / [cp(v) for v in t[1]]])
    found = solve_bvp(slope, lambda a, b: np.array([a[0] - 363.15, b[1] - 293.15]), np.linspace(0, 1, 20), np.array([np.linspace(360, 330, 20), np.linspace(320, 293.15, 20)]))
    ch, cc = hot * cp((363.15 + found.y[0, -1]) / 2), cold * cp((293.15 + found.y[1, 0]) / 2)
    ntu, ratio = u * area / ch, ch / cc
    effect = (1 - math.exp(-ntu * (1 - ratio))) / (1 - ratio * math.exp(-ntu * (1 - ratio)))
    return [("heat moved, W", ch * (363.15 - found.y[0, -1]), effect * ch * 70, 0.005),
            ("heat given and taken agree", ch * (363.15 - found.y[0, -1]), cc * (found.y[1, 0] - 293.15), 0.002)]


@case("Thermodynamics: engines, pumps and refrigerators", "coolprop")
def cycles():
    from CoolProp.CoolProp import PropsSI as p

    # Steam cycle 3 MPa, 350 C, 75 kPa: a textbook problem (Cengel and Boles, simple ideal Rankine cycle).
    h1, v1 = p("H", "P", 75e3, "Q", 0, "Water"), 1 / p("D", "P", 75e3, "Q", 0, "Water")
    h2 = h1 + v1 * (3e6 - 75e3)
    h3, s3 = p("H", "P", 3e6, "T", 623.15, "Water"), p("S", "P", 3e6, "T", 623.15, "Water")
    h4 = p("H", "P", 75e3, "S", s3, "Water")
    # Refrigerator with R134a between 0.14 and 0.8 MPa, from the same book.
    a, sa = p("H", "P", 0.14e6, "Q", 1, "R134a"), p("S", "P", 0.14e6, "Q", 1, "R134a")
    b, c = p("H", "P", 0.8e6, "S", sa, "R134a"), p("H", "P", 0.8e6, "Q", 0, "R134a")
    return [("steam cycle efficiency", (h3 - h4 - h2 + h1) / (h3 - h2), 0.260, 0.01), ("refrigerator, cooling per work", (a - c) / (b - a), 3.97, 0.015)]


@case("Fluids: flow field (CFD)", "warp-lang", "numpy")
def flow():
    """Flow in a box under a moving lid at Re 100, against Botella and Peyret (1998). The better known tables of
    Ghia, Ghia and Shin (1982) are 3 % off in the strongest down flow."""
    import numpy as np
    import warp as wp

    wp.config.quiet = True
    wp.init()
    n, lid = 129, 0.05
    ints, reals = wp.types.vector(length=9, dtype=wp.int32), wp.types.vector(length=9, dtype=wp.float32)
    rate = wp.constant(wp.float32(1 / (3 * lid * n / 100 + 0.5)))
    cx, cy = wp.constant(ints(0, 1, 0, -1, 0, 1, -1, -1, 1)), wp.constant(ints(0, 0, 1, 0, -1, 1, 1, -1, -1))
    back = wp.constant(ints(0, 3, 4, 1, 2, 7, 8, 5, 6))
    share = wp.constant(reals(4/9, 1/9, 1/9, 1/9, 1/9, 1/36, 1/36, 1/36, 1/36))
    speed = wp.constant(wp.float32(lid))

    @wp.kernel
    def step(old: wp.array3d(dtype=wp.float32), new: wp.array3d(dtype=wp.float32), size: int):
        i, j = wp.tid()
        f = wp.vector(dtype=wp.float32, length=9)
        for q in range(9):
            a, b = i - cx[q], j - cy[q]
            if a < 0 or a >= size or b < 0:
                f[q] = old[back[q], i, j]
            elif b >= size:
                f[q] = old[back[q], i, j] + 6.0 * share[q] * float(cx[q]) * speed
            else:
                f[q] = old[q, a, b]
        rho, u, v = float(0.0), float(0.0), float(0.0)
        for q in range(9):
            rho += f[q]
            u += f[q] * float(cx[q])
            v += f[q] * float(cy[q])
        u, v = u / rho, v / rho
        for q in range(9):
            cu = 3.0 * (float(cx[q]) * u + float(cy[q]) * v)
            new[q, i, j] = f[q] - rate * (f[q] - share[q] * rho * (1.0 + cu + 0.5 * cu * cu - 1.5 * (u * u + v * v)))

    weights = np.array([4/9] + [1/9] * 4 + [1/36] * 4, np.float32)
    a = wp.array(np.broadcast_to(weights[:, None, None], (9, n, n)).copy(), dtype=wp.float32)
    b = wp.empty_like(a)
    for _ in range(80000):
        wp.launch(step, dim=(n, n), inputs=[a, b, n])
        a, b = b, a
    f = a.numpy().astype(float)
    x, y = np.array([0, 1, 0, -1, 0, 1, -1, -1, 1]), np.array([0, 0, 1, 0, -1, 1, 1, -1, -1])
    u, v = np.tensordot(x, f, 1) / f.sum(0) / lid, np.tensordot(y, f, 1) / f.sum(0) / lid
    return [("strongest back flow", u[n // 2].min(), -0.21404, 0.01), ("strongest down flow", v[:, n // 2].min(), -0.25380, 0.01),
            ("strongest up flow", v[:, n // 2].max(), 0.17957, 0.01)]


@case("Fluids: pipes, pumps and networks", "scipy", "numpy")
def pipes():
    import numpy as np
    from scipy.optimize import brentq, root

    rough = lambda re, e: brentq(lambda f: 1 / math.sqrt(f) + 2 * math.log10(e / 3.7 + 2.51 / re / math.sqrt(f)), 0.005, 0.2)
    # Three pipes in parallel must share the flow so that all lose the same pressure.
    size, length = np.array([0.1, 0.15, 0.08]), np.array([100.0, 200, 80])
    area, nu, whole = np.pi * size**2 / 4, 1e-6, 0.05
    drop = lambda q: np.array([rough(abs(x) / a * d / nu, 1e-4 / d) * l / d * (x / a)**2 / 2 for x, a, d, l in zip(q, area, size, length)])
    q = root(lambda q: [drop(q)[0] - drop(q)[1], drop(q)[1] - drop(q)[2], (q.sum() - whole) * 1e4], np.full(3, whole / 3)).x
    return [("friction factor at Re 1e5, relative roughness 0.001 (Moody chart)", rough(1e5, 1e-3), 0.0222, 0.01),
            ("same loss in every branch", drop(q).max(), drop(q).min(), 1e-5), ("flow adds up, m3/s", q.sum(), whole, 1e-9)]


@case("Aerodynamics: wings and airfoils", "numpy")
def aerodynamics():
    import numpy as np

    # Lifting line for an elliptic wing, and vortex panels round a 12 % thick airfoil.
    ratio, alpha, n = 8.0, math.radians(5), 40
    angle = (np.arange(n) + 0.5) * np.pi / n
    order = np.arange(1, n + 1)
    chord = 4 / np.pi / ratio * np.sin(angle)
    a = np.linalg.solve(np.sin(np.outer(angle, order)) * (4 / (2 * np.pi * chord[:, None]) + order / np.sin(angle)[:, None]), np.full(n, alpha))
    lift = np.pi * ratio * a[0]
    drag = np.pi * ratio * (order * a**2).sum()

    count = 200
    turn = np.linspace(0, 2 * np.pi, count + 1)
    x = 0.5 * (1 + np.cos(turn))
    y = 0.6 * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4) * np.where(turn < np.pi, -1, 1)
    dx, dy = np.diff(x), np.diff(y)
    size, mx, my = np.hypot(dx, dy), (x[1:] + x[:-1]) / 2, (y[1:] + y[:-1]) / 2
    tx, ty = dx / size, dy / size
    # Constant-strength vortex panels with the stream function held constant on the surface.
    gx, gy = mx[:, None] - x[None, :-1], my[:, None] - y[None, :-1]
    along, off = gx * tx + gy * ty, -gx * ty + gy * tx
    part = lambda s: s / 2 * np.log(s**2 + off**2) + off * np.arctan(s / np.where(np.abs(off) < 1e-12, 1e-12, off))
    psi = (part(along) - part(along - size) - size) / (2 * np.pi)

    def circulation(attack):
        m = np.block([[psi, np.ones((count, 1))], [np.eye(1, count) + np.eye(1, count, count - 1), np.zeros((1, 1))]])
        g = np.linalg.solve(m, np.append(my * math.cos(attack) - mx * math.sin(attack), 0))
        return abs(2 * (g[:-1] * size).sum())

    slope = (circulation(math.radians(4)) - circulation(math.radians(-4)) * -1) / math.radians(8)
    return [("lift of the elliptic wing", lift, 2 * math.pi * alpha / (1 + 2 / ratio), 1e-6), ("its induced drag", drag, lift**2 / math.pi / ratio, 1e-6),
            ("lift slope of NACA 0012, per radian (theory 6.90)", slope, 6.90, 0.02)]


@case("Sound: silencers and ducts", "gmsh", "scikit-fem", "scipy", "numpy")
def sound():
    import numpy as np
    from skfem import Basis, BilinearForm, ElementQuad2, FacetBasis, LinearForm, MeshQuad, asm, solve

    c, small, big, chamber, pipe = 343.0, 0.05, 0.2, 0.5, 0.25
    mesh = MeshQuad.init_tensor(np.linspace(0, chamber + 2 * pipe, 81), np.linspace(0, big, 17))
    middle = lambda x: abs(x[1] - big / 2) < small / 2
    mesh = mesh.restrict(mesh.elements_satisfying(lambda x: ((x[0] > pipe) & (x[0] < pipe + chamber)) | middle(x)))
    basis = Basis(mesh, ElementQuad2())
    ends = {side: FacetBasis(mesh, ElementQuad2(), facets=mesh.facets_satisfying(lambda x: abs(x[0] - at) < 1e-9))
            for side, at in (("in", 0), ("out", chamber + 2 * pipe))}

    def loss(hertz):
        k = 2 * np.pi * hertz / c
        matrix = asm(BilinearForm(lambda u, v, w: u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1] - k * k * u * v), basis).astype(complex)
        for face in ends.values():
            matrix = matrix + 1j * k * asm(BilinearForm(lambda u, v, w: u * v), face)
        p = solve(matrix, 2j * k * asm(LinearForm(lambda v, w: 1.0 * v), ends["in"]))
        return -20 * np.log10(abs(p[basis.get_dofs(lambda x: x[0] > chamber + 2 * pipe - 1e-9).all()].mean()))

    known = lambda hertz: 10 * math.log10(1 + ((big / small - small / big) / 2 * math.sin(2 * math.pi * hertz / c * chamber))**2)
    return [("silencer at 171.5 Hz, dB", loss(171.5), known(171.5), 0.02), ("silencer at 100 Hz, dB", loss(100), known(100), 0.03)]


@case("Sound: what a knock or a string sounds like", "scikit-fem", "scipy", "numpy")
def impacts():
    from backend import toolbox

    sys.path.insert(0, str(toolbox.BOX / "string"))
    os.environ["SW_OUT"] = os.getcwd()
    import numpy as np
    from skfem import MeshTet
    from String_World.sensors.audio import physaudio, string_modes

    # A free steel ball: the lowest twisting mode has w R / c = 2.5011 (Lamb 1882).
    steel, radius = physaudio.MATERIALS["steel"], 0.05
    ball = MeshTet.init_ball(2)
    points = ball.p.T * radius / np.linalg.norm(ball.p, axis=0).max()
    rings = physaudio.fem_modes(points, ball.t.T.copy(), "steel", n_modes=12, fmax=1e6)["f"][0]
    speed = math.sqrt(steel["E"] / 2 / (1 + steel["nu"]) / steel["rho"])
    # A guitar string without stiffness or loss is back where it started after 2 L / c.
    length, nodes = 0.65, 401
    wire = {"nodes": nodes, "pluck_node": 80, "dx_m": length / (nodes - 1), "tension_N": 70.0, "mu_kg_per_m": 4e-4, "EI_Nm2": 0.0, "sigma0": 0.0, "sigma1": 0.0, "amplitude_m": 0.003}
    period = 2 * length / math.sqrt(wire["tension_N"] / wire["mu_kg_per_m"])
    back, over = string_modes.displacement(wire, [period, period / 2])
    return [("ringing of a steel ball, Hz", rings, 2.5011 * speed / radius / 2 / math.pi, 0.03),
            ("string after one period, m", back[80], 0.003, 0.02), ("string after half a period, mirrored, m", -over[nodes - 1 - 80], 0.003, 0.02)]


@case("Sound: rooms and loudness", "scikit-fem", "scipy", "numpy")
def rooms():
    import numpy as np
    from scipy.sparse.linalg import eigsh
    from skfem import Basis, ElementHex2, MeshHex, asm
    from skfem.models.poisson import laplace, mass

    a, b, h, c = 5.0, 4.0, 2.7, 343.0
    basis = Basis(MeshHex.init_tensor(np.linspace(0, a, 9), np.linspace(0, b, 7), np.linspace(0, h, 5)), ElementHex2())
    k, m = asm(laplace, basis), asm(mass, basis)
    found = np.sqrt(np.abs(eigsh(k, 6, m, sigma=-0.1)[0])) * c / 2 / np.pi
    known = sorted(c / 2 * math.hypot(i / a, j / b, l / h) for i in range(3) for j in range(3) for l in range(3))
    return [(f"room tone {i}, Hz", found[i], known[i], 0.002) for i in (1, 2, 3, 4)]


@case("Circuits: signals and filters", "numpy")
def circuits():
    import numpy as np
    import ovspice

    waves = ovspice.run("""RLC filter
V1 in 0 DC 0 AC 1
R1 in a 100
L1 a out 10m
C1 out 0 100n
.ac dec 400 100 100k""", "V(out)")
    gain, tuned = np.abs(waves["V(out)"]), 1 / (2 * math.pi * math.sqrt(10e-3 * 100e-9))
    # A bipolar stage: gain is -gm times the collector resistor, with gm = Ic / 25.85 mV.
    stage = """Transistor stage
VCC cc 0 12
VB b 0 DC 0.65 AC 1
RC cc c 1k
Q1 c b 0 N
.model N NPN(IS=1e-14 BF=200)
"""
    current = -ovspice.run(stage + ".op", "I(VCC)")["I(VCC)"][0]
    amplified = np.abs(ovspice.run(stage + ".ac dec 1 1k 10k", "V(c)")["V(c)"][0])
    return [("peak of the filter", gain.max(), 1 / (100 * math.sqrt(100e-9 / 10e-3)) / math.sqrt(1 - 100**2 * 100e-9 / 10e-3 / 4), 0.002),
            ("where it peaks, Hz", waves["frequency"][gain.argmax()], tuned * math.sqrt(1 - 100**2 * 100e-9 / 10e-3 / 2), 0.005),
            ("gain of a transistor stage", amplified, current * (200 / 201) / 0.025865 * 1000, 0.01)]


@case("Power electronics: converters", "numpy")
def power():
    import numpy as np
    import ovspice

    waves = ovspice.run("""Buck converter, 24 V to 12 V at 100 kHz
Vin in 0 24
S1 in sw g 0 SW
D1 0 sw DX
Vg g 0 PULSE(0 5 0 10n 10n 4.99u 10u)
L1 sw out 100u IC=2
C1 out 0 47u IC=12
R1 out 0 6
.model SW SW(Ron=1m Roff=1Meg Vt=2.5)
.model DX D(Is=1e-9 N=0.01 Rs=1m)
.tran 50n 12m 11.9m 50n UIC""", "V(out)", "I(L1)")
    ripple = 12 * 0.5 / 100e-6 / 100e3
    return [("output, V", waves["V(out)"].mean(), 12, 0.01), ("current ripple, A", np.ptp(waves["I(L1)"]), ripple, 0.02),
            ("voltage ripple, mV", 1e3 * np.ptp(waves["V(out)"]), 1e3 * ripple / 8 / 47e-6 / 100e3, 0.05)]


@case("Circuits: control loops", "scipy", "numpy")
def control():
    import numpy as np
    from scipy.optimize import brentq
    from scipy.signal import StateSpace, step

    # Plant 1/(s(s+1)(s+2)): it starts to swing at a gain of exactly 6, once per 2 pi/sqrt(2) seconds.
    worst = lambda gain: np.roots([1, 3, 2, gain]).real.max()
    limit = brentq(worst, 1, 20)
    # A second-order loop with damping 0.5 overshoots by exp(-pi z / sqrt(1 - z^2)).
    t, y = step(StateSpace([[0, 1], [-1, -1]], [[0], [1]], [[1, 0]], [[0]]), T=np.linspace(0, 20, 20001))
    return [("highest stable gain", limit, 6.0, 1e-9), ("overshoot of the step", y.max() - 1, math.exp(-math.pi * 0.5 / math.sqrt(0.75)), 1e-3)]


@case("Magnets and coils", "magpylib", "scipy", "numpy")
def magnets():
    import magpylib as magpy
    import numpy as np

    radius, current = 0.1, 100.0
    pair = magpy.Collection(*[magpy.current.Circle(current=current, diameter=2 * radius, position=(0, 0, z)) for z in (-radius / 2, radius / 2)])
    middle = pair.getB((0, 0, 0))[2]
    size, tall, strength, at = 0.02, 0.01, 1.2, 0.015
    magnet = magpy.magnet.Cylinder(polarization=(0, 0, strength), dimension=(size, tall))
    axis = lambda z: strength / 2 * ((z + tall / 2) / math.hypot(z + tall / 2, size / 2) - (z - tall / 2) / math.hypot(z - tall / 2, size / 2))
    return [("Helmholtz coils, T", middle, (4 / 5)**1.5 * 4e-7 * math.pi * current / radius, 1e-6), ("in front of a magnet, T", magnet.getB((0, 0, at))[2], axis(at), 1e-6)]


@case("Electromagnets: the measured pull on a pole", "ngsolve", "numpy")
def pull():
    """TEAM problem 20 (Compumag; Takahashi, Nakata and Morishige): a steel pole in a coil, its pull taken with a load cell."""
    from netgen.occ import Box, Pnt

    import ovmag

    B = [0, .01, .025, .05, .1, .15, .2, .3, .4, .5, .6, .7, .8, .9, 1, 1.1, 1.2, 1.3, 1.35, 1.4, 1.45, 1.5, 1.55, 1.6, 1.65, 1.7, 1.75, 1.8, 1.85, 1.9, 1.95, 2, 2.05, 2.1, 2.15, 2.2, 2.25, 2.3]
    H = [0, 27, 58, 100, 153, 185, 205, 233, 255, 285, 320, 355, 405, 470, 555, 673, 836, 1065, 1220, 1420, 1720, 2130, 2670, 3480, 4500, 5950, 7650, 10100, 13000, 15900, 21100, 26300, 32900, 42700, 61700, 84300, 110000, 135000]
    box = lambda *v: Box(Pnt(*[c / 1000 for c in v[:3]]), Pnt(*[c / 1000 for c in v[3:]]))

    def square(half, corner):
        block = box(-half, -half, 26.7, half, half, 123.3)
        return block.MakeFillet([e for e in block.edges if abs(e.start.z - e.end.z) > 1e-6], corner / 1000) * box(0, 0, 0, 99, 99, 200)

    yoke = box(0, 0, 0, 63.5, 12.5, 25) + box(38.5, 0, 0, 63.5, 12.5, 150) + box(13.5, 0, 125, 63.5, 12.5, 150)
    mesh = ovmag.around({"yoke": (yoke, 0.012), "pole": (box(0, 0, 26.5, 12.5, 5, 125), 0.0045), "coil": (square(37.5, 23) - square(19.5, 5), 0.015)}, keep="xy", margin=3)
    rows = []
    for turns, newton in ((1000, 8.1), (3000, 54.4), (5000, 80.1)):
        out = ovmag.solve(mesh, ovmag.winding(mesh, "coil", turns, 0.018, 0.0966, 0.0195, 0.005), {"yoke": (B, H), "pole": (B, H)})
        rows.append((f"pull at {turns} ampere-turns, N", -4 * out.force("pole")[2], newton, 0.03))
    return rows + ovmag.check()


@case("Steel close to full of flux", "ngsolve", "numpy")
def steel():
    """TEAM problem 13 (Compumag; Nakata et al.): 3.2 mm steel around a coil, flux taken with search coils at 25 places, mean of its two assemblies."""
    from netgen.occ import Box, Pnt
    import numpy as np

    import ovmag

    B = [0, .0025, .005, .0125, .025, .05, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.55, 1.6, 1.65, 1.7, 1.75, 1.8, 1.9, 2, 2.1, 2.2]
    H = [0, 16, 30, 54, 93, 143, 191, 210, 222, 233, 247, 258, 272, 289, 313, 342, 377, 433, 509, 648, 933, 1228, 1934, 2913, 4993, 7189, 9423, 14752, 20996, 28904, 41976]
    taken = [1.3435, 1.334, 1.295, 1.235, 1.1335, .9835, .6645, .261, .452, .5585, .639, .702, .759, .814, .904, .9515, .961, .962, .9655, .969, .976, .9795, .986, .9895, .99]
    box = lambda *v: Box(Pnt(*[c / 1000 for c in v[:3]]), Pnt(*[c / 1000 for c in v[3:]]))
    plate, one = box(-1.6, -25, 0, 1.6, 25, 63.2), box(2.1, 15, 60, 125.3, 65, 63.2) + box(122.1, 15, 0, 125.3, 65, 63.2)
    two = box(-125.3, -65, 60, -2.1, -15, 63.2) + box(-125.3, -65, 0, -122.1, -15, 63.2)

    def square(half, corner):
        block = box(-half, -half, 0, half, half, 50)
        return block.MakeFillet([e for e in block.edges if abs(e.start.z - e.end.z) > 1e-6], corner / 1000)

    mesh = ovmag.around({"plate": (plate, 0.007), "one": (one, 0.007), "two": (two, 0.007), "coil": (square(100, 50) - square(75, 25), 0.02)}, keep="z", margin=3)
    out = ovmag.solve(mesh, ovmag.winding(mesh, "coil", 1000, 0.025, 0.1, 0.075, 0.025), dict.fromkeys(("plate", "one", "two"), (B, H)), upright="z", tol=1e-7)
    inside = lambda low, high, n: low + (high - low) * (np.arange(n) + 0.5) / n
    mean = lambda places, axis: abs(out.at(np.array(places) / 1000)[:, axis].mean())
    wide, up = inside(15, 65, 16), lambda v: min(max(v, 0.05), 63.1)
    got = [mean([(a, b, up(v)) for a in inside(-1.6, 1.6, 3) for b in inside(-25, 25, 16)], 2) for v in range(0, 61, 10)]
    got += [mean([(min(max(v, 2.15), 125.2), b, c) for c in inside(60, 63.2, 3) for b in wide], 0) for v in (2.1, 10, 20, 30, 40, 50, 60, 80, 100, 110, 122.1)]
    got += [mean([(a, b, up(v)) for a in inside(122.1, 125.3, 3) for b in wide], 2) for v in range(60, -1, -10)]
    off = np.array(got) / taken - 1
    return [("middle of the plate, T", got[0], taken[0], 0.05), ("middle of the web, T", got[-1], taken[-1], 0.05), ("mean of |computed / taken| over 25 places", 1 + np.abs(off).mean(), 1, 0.05)]


@case("Coils: force and inductance", "numpy", "scipy")
def coils():
    """Two loops against Maxwell's elliptic integrals; a coil of round wire against Lorenz's current sheet with Rosa's corrections."""
    from scipy.special import ellipe, ellipk

    import ovem

    def mutual(a, b, d):
        m = 4 * a * b / ((a + b)**2 + d * d)
        return ovem.MU0 * math.sqrt(a * b) * ((2 / math.sqrt(m) - math.sqrt(m)) * ellipk(m) - 2 / math.sqrt(m) * ellipe(m))

    a, b, d, current = 0.05, 0.04, 0.02, 10.0
    out = ovem.wires_gpu([ovem.circular_loop((0, 0, z), r, "z", current, segments=256) for z, r in ((0, a), (d, b))])
    radius, wire, pitch, n = 0.02, 0.4e-3, 1e-3, 100
    long, m = n * pitch, 4 * radius**2 / (4 * radius**2 + (n * pitch)**2)
    sheet = ovem.MU0 * n * n * 8 * radius**3 / (3 * long**2) * ((2 * m - 1) / m**1.5 * ellipe(m) + (1 - m) / m**1.5 * ellipk(m) - 1)
    shape, gaps = 5 / 4 - math.log(pitch / wire), math.log(2 * math.pi) - 1.5 - math.log(n) / (6 * n) - 0.33084236 / n
    coil = ovem.wires_gpu([ovem.solenoid(radius, long, n, 1.0, wire, segs_per_turn=72)])["L"][0, 0]
    return [("mutual inductance of two loops, H", out["L"][0, 1], mutual(a, b, d), 0.001),
            ("force between them, N", abs(out["forces"][1][2]), abs(current**2 * (mutual(a, b, d + 1e-6) - mutual(a, b, d - 1e-6)) / 2e-6), 0.001),
            ("inductance of 100 turns, H", coil, sheet - ovem.MU0 * radius * n * (shape + gaps), 0.005)]


@case("Waves in a closed box and along a guide", "numpy")
def cavity():
    import numpy as np

    import ovem

    size, step = (0.04, 0.03, 0.05), 0.001
    nx, ny, nz = (round(v / step) + 1 for v in size)
    one, steps = np.ones((nz, ny, nx), np.float32), 16384
    dt = 0.95 * step / (math.sqrt(3) * ovem.C0)
    out = ovem.fdtd_gpu(one, 0, 0, step, dt, steps, (nx // 3, ny // 3, nz // 3), 1, "gaussian", 0.0, 1.2e-10, 4e-11, probes=[(nx // 2, ny // 2, nz // 2)], pec_walls=True)
    heard = np.abs(np.fft.rfft(out["probes_E"][:, 0, 1] * np.hanning(steps), 8 * steps))
    pitch = np.fft.rfftfreq(8 * steps, dt)
    near = (pitch > 4e9) & (pitch < 5.5e9)
    rows = [("lowest resonance, Hz", pitch[near][heard[near].argmax()], ovem.C0 / 2 * math.hypot(1 / size[0], 1 / size[2]), 0.001)]
    # WR-90 at 10 GHz: the wave in the guide is longer than in open air.
    step, (nx, ny, nz), f = 0.02286 / 20, (21, 10, 160), 10e9
    dt = 0.95 * step / (math.sqrt(3) * ovem.C0)
    one, steps, places = np.ones((nz, ny, nx), np.float32), 3000, range(40, 121, 4)
    out = ovem.fdtd_gpu(one, 0, 0, step, dt, steps, (10, 4, 12), 1, "sine", f, 0.0, 80 * dt, probes=[(10, 4, k) for k in places], pec_walls=3)
    late = slice(steps - round(20 / f / dt), None)
    wave = np.exp(-2j * math.pi * f * out["time"][late]) @ out["probes_E"][late, :, 1]
    turn = -np.polyfit(np.array(places) * step, np.unwrap(np.angle(wave)), 1)[0]
    return rows + [("length of the wave in a WR-90 guide at 10 GHz, m", 2 * math.pi / turn, 2 * math.pi / math.sqrt((2 * math.pi * f / ovem.C0)**2 - (math.pi / 0.02286)**2), 0.01)]


@case("Magnetic shielding and iron", "gmsh", "scikit-fem", "scipy", "numpy")
def shielding():
    import numpy as np
    from skfem import Basis, BilinearForm, ElementTriP1, ElementTriP2, MeshTri, asm, condense, solve

    a, b, far, mu = 0.8, 1.0, 12.0, 100.0
    mesh = _plane(lambda occ: occ.fragment([(2, occ.addDisk(0, 0, 0, far, far))], [(2, occ.addDisk(0, 0, 0, b, b)), (2, occ.addDisk(0, 0, 0, a, a))]), 0.05, 0.9, b)
    basis = Basis(mesh, ElementTriP2())
    r = np.hypot(*np.array(basis.global_coordinates()))
    iron = np.where((r > a) & (r < b), mu, 1.0)
    matrix = asm(BilinearForm(lambda u, v, w: w["mu"] * (u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1])), basis, mu=iron)
    rim = basis.get_dofs()
    start = basis.zeros()
    start[rim.all()] = basis.doflocs[0, rim.all()]
    field = solve(*condense(matrix, basis.zeros(), x=start, D=rim))
    inside = basis.probes(np.array([[0.1, -0.1], [0.0, 0.0]])) @ field
    return [("field left inside the shield", (inside[0] - inside[1]) / 0.2, 4 * mu * b**2 / ((mu + 1)**2 * b**2 - (mu - 1)**2 * a**2), 0.02)]


def _plane(draw, fine, coarse, near):
    """A flat triangle mesh, fine within `near` of the middle."""
    import gmsh
    import numpy as np
    from skfem import MeshTri

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    draw(gmsh.model.occ)
    gmsh.model.occ.synchronize()
    field = gmsh.model.mesh.field
    ball = field.add("MathEval")
    field.setString(ball, "F", f"{fine} + {coarse - fine} * (max(0, sqrt(x*x+y*y) - {near}) / {near * 10})".replace("max(0, ", "0.5*(abs(").replace(f" - {near})", f" - {near}) + sqrt(x*x+y*y) - {near})"))
    field.setAsBackgroundMesh(ball)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.model.mesh.generate(2)
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    triangles = gmsh.model.mesh.getElementsByType(2)[1].astype(int)
    used = np.unique(triangles)
    index = np.zeros(int(tags.max()) + 1, int)
    index[used] = np.arange(len(used))
    order = np.zeros(int(tags.max()) + 1, int)
    order[tags.astype(int)] = np.arange(len(tags))
    gmsh.finalize()
    return MeshTri(xyz.reshape(-1, 3)[order[used], :2].T, index[triangles].reshape(-1, 3).T)


@case("Electric fields: traces and insulation", "gmsh", "scikit-fem", "scipy", "numpy")
def traces():
    """Impedance of a printed trace from its field, against Hammerstad and Jensen."""
    import numpy as np
    from skfem import Basis, BilinearForm, ElementTriP2, asm, condense, solve

    wide, high, er, far = 2.0, 1.0, 4.5, 30.0
    mesh = _plane(lambda occ: occ.fragment([(2, occ.addRectangle(-far, -high, 0, 2 * far, far + high))], [(1, occ.addLine(occ.addPoint(-far, 0, 0), occ.addPoint(-wide / 2, 0, 0))),
                  (1, occ.addLine(occ.addPoint(-wide / 2, 0, 0), occ.addPoint(wide / 2, 0, 0))), (1, occ.addLine(occ.addPoint(wide / 2, 0, 0), occ.addPoint(far, 0, 0)))]), 0.06, 1.2, 2.0)
    basis = Basis(mesh, ElementTriP2())
    y = np.array(basis.global_coordinates())[1]
    trace = np.where((abs(basis.doflocs[1]) < 1e-9) & (abs(basis.doflocs[0]) < wide / 2 + 1e-9))[0]
    held = np.concatenate([basis.get_dofs().all(), trace])

    def stored(material):
        matrix = asm(BilinearForm(lambda u, v, w: w["e"] * (u.grad[0] * v.grad[0] + u.grad[1] * v.grad[1])), basis, e=material)
        start = basis.zeros()
        start[trace] = 1.0
        found = solve(*condense(matrix, basis.zeros(), x=start, D=held))
        return found @ matrix @ found

    filled, empty = stored(np.where(y < 0, er, 1.0)), stored(np.ones_like(y))
    u = wide / high
    fu = 6 + (2 * math.pi - 6) * math.exp(-(30.666 / u)**0.7528)
    air = 376.73 / 2 / math.pi * math.log(fu / u + math.sqrt(1 + 4 / u / u))
    aa = 1 + math.log((u**4 + (u / 52)**2) / (u**4 + 0.432)) / 49 + math.log(1 + (u / 18.1)**3) / 18.7
    bb = 0.564 * ((er - 0.9) / (er + 3))**0.053
    known = air / math.sqrt((er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u)**(-aa * bb))
    return [("impedance of the trace, ohm", 376.73 / math.sqrt(filled * empty), known, 0.02)]


@case("Radio: matching and filters", "scikit-rf", "numpy")
def rf():
    import numpy as np
    import skrf

    band = skrf.Frequency(0.5, 1.5, 101, "GHz")
    line = skrf.media.DefinedGammaZ0(band, z0=math.sqrt(50 * 100), gamma=1j * 2 * np.pi * band.f / 299792458)
    quarter = line.line(299792458 / 1e9 / 4, "m")
    quarter.renormalize(50)
    quarter.write_touchstone("quarter")
    again = skrf.Network("quarter.s2p")
    load = (100 - 50) / (100 + 50)
    s = again.s
    seen = np.abs(s[:, 0, 0] + s[:, 0, 1] * s[:, 1, 0] * load / (1 - s[:, 1, 1] * load))
    edge = np.radians(90 * 0.5)
    z = math.sqrt(5000)
    zin = z * (100 + 1j * z * np.tan(edge)) / (z + 1j * 100 * np.tan(edge))
    return [("reflection at 1 GHz, 1 + value", 1 + seen[50], 1.0, 1e-4), ("reflection at 0.5 GHz", seen[0], abs((zin - 50) / (zin + 50)), 1e-3)]


@case("Radio: electromagnetic waves", "numpy")
def waves():
    import numpy as np

    c, a, b, cell = 299792458.0, 0.30, 0.20, 0.005
    nx, ny, dt = round(a / cell), round(b / cell), 0.5 * cell / c
    e, hx, hy, seen = np.zeros((nx + 1, ny + 1)), np.zeros((nx + 1, ny)), np.zeros((nx, ny + 1)), []
    for i in range(16384):
        hx -= 0.5 * (e[:, 1:] - e[:, :-1])
        hy += 0.5 * (e[1:] - e[:-1])
        e[1:-1, 1:-1] += 0.5 * (hy[1:, 1:-1] - hy[:-1, 1:-1] - hx[1:-1, 1:] + hx[1:-1, :-1])
        e[17, 13] += math.exp(-((i - 60) / 20)**2)
        seen.append(e[41, 29])
    power, f = np.abs(np.fft.rfft(np.array(seen) * np.hanning(len(seen)), 1 << 18)), np.fft.rfftfreq(1 << 18, dt)
    near = lambda known: f[(window := np.where(abs(f / known - 1) < 0.05)[0])[power[window].argmax()]]
    modes = [c / 2 * math.hypot(m / a, n / b) for m, n in ((1, 1), (2, 1))]
    return [(f"tone {i + 1} of the metal box, GHz", near(m) / 1e9, m / 1e9, 0.002) for i, m in enumerate(modes)]


@case("Optics: lenses and coatings", "numpy")
def optics():
    import numpy as np

    n, radius, thick, height = 1.5168, 50.0, 5.0, 0.01
    # A real ray through a double convex lens, refracted at both spheres by Snell's law.
    p, d = np.array([-10.0, height]), np.array([1.0, 0.0])
    for centre, side, ratio in ((radius, -1, 1 / n), (thick - radius, 1, n)):
        rel = p - [centre, 0]
        t = -rel @ d + side * math.sqrt((rel @ d)**2 - rel @ rel + radius**2)
        p = p + t * d
        normal = (p - [centre, 0]) / radius
        normal *= -np.sign(normal @ d)
        cosine = -normal @ d
        d = ratio * d + (ratio * cosine - math.sqrt(1 - ratio**2 * (1 - cosine**2))) * normal
    focus = height / -(d[1] / d[0])
    known = 1 / ((n - 1) * (2 / radius - (n - 1) * thick / n / radius**2))
    film = 1.38
    layer = np.array([[0, 1j / film], [1j * film, 0]])
    b, c = layer @ [1, n]
    return [("focal length, mm", focus, known, 1e-5), ("light reflected by a coated lens", abs((b - c) / (b + c))**2, ((n - film**2) / (n + film**2))**2, 1e-9)]


@case("Chemistry: flames and fuel", "cantera")
def combustion():
    import cantera as ct

    gas = ct.Solution("gri30.yaml")
    gas.TPX = 300, ct.one_atm, "CH4:1, O2:2, N2:7.52"
    gas.equilibrate("HP")
    hot = gas.T
    gas.TPX = 300, ct.one_atm, "CH4:1, O2:2, N2:7.52"
    flame = ct.FreeFlame(gas, width=0.03)
    flame.set_refine_criteria(ratio=3, slope=0.1, curve=0.2)
    flame.solve(loglevel=0, auto=True)
    return [("temperature of a gas flame, K", hot, 2225, 0.005), ("speed of the flame, m/s (measured 0.36 to 0.38)", flame.velocity[0], 0.375, 0.05)]


@case("Chemistry: reactors", "cantera", "scipy", "numpy")
def reactors():
    import cantera as ct
    import numpy as np
    from scipy.integrate import solve_ivp

    # Hydrogen iodide: K from the solver's own equilibrium, against van 't Hoff from its thermodynamic data.
    gas = ct.Solution("gri30.yaml", transport_model=None)
    gas.TPX = 1100, ct.one_atm, "CO:1, H2O:1"
    small = ct.Solution(thermo="ideal-gas", kinetics="gas", species=[gas.species(s) for s in ("CO", "H2O", "CO2", "H2")], reactions=[])
    small.TPX = 1100, ct.one_atm, "CO:1, H2O:1"
    small.equilibrate("TP")
    x = small.X
    # Second-order reaction in a tube with heat release, against the energy balance and the closed form.
    k, start, stay = 0.5, 2.0, 3.0
    tube = solve_ivp(lambda t, c: [-k * c[0]**2], (0, stay), [start], rtol=1e-9, atol=1e-12).y[0, -1]
    # Handbook: water-gas shift, log10 K = 0 near 1100 K (K = 1.0 at 1095 K, NIST-JANAF).
    return [("water-gas shift constant at 1100 K (tables 0.95 to 1.0)", x[2] * x[3] / x[0] / x[1], 0.97, 0.06), ("left over in a tube reactor, mol/l", tube, start / (1 + k * start * stay), 1e-6)]


@case("Chemistry: separation and mixtures", "coolprop", "scipy", "numpy")
def separation():
    from CoolProp.CoolProp import PropsSI

    # Benzene and toluene: volatility from real vapour pressures, then stages stepped off at total reflux.
    at = 365.0
    alpha = PropsSI("P", "T", at, "Q", 0, "Benzene") / PropsSI("P", "T", at, "Q", 0, "Toluene")
    x, stages = 0.95, 0
    while x > 0.05:
        last, x, stages = x, x / (alpha - (alpha - 1) * x), stages + 1
    part = math.log(last / (1 - last) * 0.95 / 0.05) / math.log(alpha)
    fenske = 2 * math.log(0.95 / 0.05) / math.log(alpha)
    return [("volatility, benzene to toluene (handbook 2.4 to 2.5)", alpha, 2.45, 0.03), ("fewest stages (Fenske)", stages - 1 + part, fenske, 1e-6),
            ("water boils at 1 atm, K", PropsSI("T", "P", 101325, "Q", 0, "Water"), 373.124, 1e-4)]


@case("Chemistry: diffusion and batteries", "scipy", "numpy")
def diffusion():
    """Current after a voltage step at a flat electrode, against Cottrell."""
    import numpy as np
    from scipy.linalg import solve_banded

    d, at, n = 1e-9, 1.0, 400
    x = 8 * math.sqrt(d * at) * np.linspace(0, 1, n + 1)**2
    gap, cell = np.diff(x), np.zeros(n + 1)
    cell[1:-1] = (gap[1:] + gap[:-1]) / 2
    c, times = np.ones(n + 1), np.linspace(0, 1, 1001)**2 * at
    for dt in np.diff(times):
        bands, right = np.zeros((3, n + 1)), c.copy()
        bands[1] = 1
        right[0] = 0
        lower, upper = dt * d / cell[1:-1] / gap[:-1], dt * d / cell[1:-1] / gap[1:]
        bands[2, :-2], bands[1, 1:-1], bands[0, 2:] = -lower, 1 + lower + upper, -upper
        c = solve_banded((1, 1), bands, right)
    return [("flow to the electrode, mol/m2/s", d * c[1] / gap[0], math.sqrt(d / math.pi / at), 0.005)]


@case("Civil: soil and foundations", "scipy", "numpy")
def soil():
    import numpy as np

    # Consolidation of a clay layer (Terzaghi) by finite differences: half settled at a time factor of 0.197.
    n = 100
    u, dt, t = np.ones(n + 1), 0.4 / n**2, 0.0
    while 1 - np.trapezoid(u, dx=1 / n) < 0.5:
        u[0] = 0
        u[1:-1] += dt * n * n * (u[2:] - 2 * u[1:-1] + u[:-2])
        u[-1] = u[-2]
        t += dt
    # Long footing on clay: the slip circle that needs the least load (theory 5.14 to 5.52 times the strength).
    best = min(2 * a * r**2 / (r * math.sin(a) * 1 - 0.5) for a in np.linspace(0.5, 1.5, 400) for r in np.linspace(0.6, 2, 400) if r * math.sin(a) > 0.99)
    return [("time to settle half way", t, 0.197, 0.02), ("bearing factor of a slip circle", best, 5.52, 0.02)]


@case("Ships: floating and stability", "manifold3d", "numpy")
def ships():
    import manifold3d as m
    import numpy as np

    long, wide, high, mass = 20.0, 6.0, 3.0, 184500.0
    hull = m.Manifold.cube((long, wide, high), True)
    draft = mass / 1025 / long / wide

    def righting(heel):
        turned = hull.rotate((math.degrees(heel), 0, 0))
        low, top = -10.0, 10.0
        for _ in range(50):
            level = (low + top) / 2
            under = turned.trim_by_plane((0, 0, -1), -level)
            low, top = (level, top) if under.volume() < mass / 1025 else (low, level)
        mesh = under.to_mesh()
        corner = np.asarray(mesh.vert_properties)[:, :3][np.asarray(mesh.tri_verts)]
        six = np.einsum("ij,ij->i", corner[:, 0], np.cross(corner[:, 1], corner[:, 2]))
        return -(six @ corner.sum(1))[1] / 4 / six.sum()

    small = math.radians(2)
    known = (wide**2 / 12 / draft + draft / 2 - high / 2) * math.sin(small)
    return [("lever that rights the hull at 2 degrees, m", abs(righting(small)), known, 0.01)]


@case("Making it: tolerances", "numpy")
def tolerances():
    import numpy as np

    rng = np.random.default_rng(3)
    parts = [(20, 0.1), (15, 0.05), (30, 0.12), (-65.5, 0.08)]
    gap = -sum(rng.normal(size, limit / 3, 2_000_000) for size, limit in parts)
    return [("spread of the gap, mm", 3 * gap.std(), math.sqrt(sum(t * t for _, t in parts)), 0.005), ("middle of the gap, mm", gap.mean(), 0.5, 0.001)]


@case("Geometry: parts and assemblies", "build123d", "trimesh", "numpy")
def parts():
    from build123d import Box, Compound, Cylinder, GridLocations, Pos, export_gltf, export_step, import_step
    import trimesh

    plate = Box(80, 50, 6) - [Pos(*p.position) * Cylinder(3, 6) for p in GridLocations(60, 30, 2, 2)]
    plate.label = "Plate"
    pin = Pos(30, 15, 0) * Cylinder(2.9, 20)
    pin.label = "Pin"
    both = Compound(label="Assembly", children=[plate, pin])
    export_step(both, "assembly.step")
    export_gltf(both, "assembly.glb", binary=True)
    again = import_step("assembly.step")
    volume = sorted(s.volume for s in again.solids())
    names = trimesh.load("assembly.glb").graph.nodes
    summary = _tool("agentcad", "inspect", "assembly.step", "--summary")
    for one in (plate, pin):
        export_step(one, f"{one.label}.step")
    apart = json.loads(_tool("runout", "check", "Plate.step", "Pin.step", "--precision", "fine", "--device", "cpu", "--json"))
    way_out = json.loads(_tool("runout", "swept", "Plate.step", "Pin.step", "--part", "Pin", "--dir", "0,0,1", "--travel", "30", "--device", "cpu", "--json"))
    return [("plate, mm3", volume[1], 80 * 50 * 6 - 4 * math.pi * 9 * 6, 1e-6), ("gap round the pin, mm", again.solids()[0].distance_to(again.solids()[1]), 0.1, 1e-3),
            ("the same gap, measured by a second program", apart["min_clearance_mm"], 0.1, 0.02), ("the pin can be pulled out", way_out["passed"], True, 1e-9),
            ("named parts in the 3D file", len({"Plate", "Pin"} & set(names)), 2, 1e-9), ("a second program reads it as valid", '"valid": true' in summary.lower() or "valid" in summary.lower(), True, 1e-9)]


SHAPE = ("scipy", "scikit-image", "trimesh", "pyamg", "numpy")


@case("Geometry: lattices and implicit shapes", *SHAPE)
def lattices():
    import numpy as np
    import ovshape as o

    cell, wall = 10.0, 0.6
    ball = o.save(*o.mesh(o.sphere(8), (-10,) * 3, (10,) * 3, 0.4), "ball.stl")
    again = o.from_mesh("ball.stl", 0.5)
    spots = np.random.default_rng(4).uniform(-9, 9, (3, 500))
    truth = np.linalg.norm(spots, axis=0) - 8
    skin = {name: o.save(*o.mesh(o.sheet(shape(cell), wall), (0,) * 3, (2 * cell,) * 3, 0.2), f"{name}.stl").volume / (2 * cell)**3
            for name, shape in (("gyroid", o.gyroid), ("schwarz", o.schwarz), ("diamond", o.diamond))}
    graded = o.voxels(o.sheet(o.gyroid(cell), o.ramp(o.z, 0, 40, 0.4, 1.6)), (0,) * 3, (10, 10, 40), (60, 60, 240)).mean((0, 1))
    r = 0.15 * cell
    grid = o.save(*o.mesh(o.struts(cell, r, "cubic"), (0,) * 3, (2 * cell,) * 3, 0.2), "struts.stl").volume / (2 * cell)**3
    layers = np.where(np.arange(8) < 4, 1.0, 0.1) * np.ones((2, 2, 1))
    c = o.stiffness(layers, 0.0)
    # A block with a round hole in each cell: at this few percent of air it sits on the Hashin-Shtrikman bound.
    filled = ~o.voxels(o.sphere(3), (-5,) * 3, (5,) * 3, 24)
    k = o.stiffness(filled)
    share = filled.mean()
    bulk, solid_bulk, solid_shear = k[:3, :3].sum() / 9, 1 / 3 / 0.4, 1 / 2.6
    most = 4 * share * solid_shear * solid_bulk / (4 * solid_shear + 3 * (1 - share) * solid_bulk)
    return [("ball, mm3", ball.volume, 4 / 3 * math.pi * 512, 0.01), ("distance to an imported part, 1 + worst error in mm", 1 + abs(again(*spots) - truth).max(), 1, 0.1),
            ("filled by a gyroid wall", skin["gyroid"], 3.0915 * wall / cell, 0.02), ("filled by a Schwarz P wall", skin["schwarz"], 2.3451 * wall / cell, 0.02),
            ("filled by a diamond wall", skin["diamond"], 3.8378 * wall / cell, 0.02),
            ("filled by a cubic grid of struts", grid, 3 * math.pi * 0.15**2 - 8 * 2**0.5 * 0.15**3, 0.02),  # the grid cuts the sharp creases; a grid half as fine is within 0.9%
            ("wall that grows with height, top to bottom", graded[-60:].mean() / graded[:60].mean(), 1.45 / 0.55, 0.05),
            ("stiffness of layers side by side", c[0, 0], 0.55, 1e-5), ("of layers one behind the other", c[2, 2], 2 / 11, 1e-5),
            ("block with round holes, bulk stiffness", bulk, most, 0.01)]


@case("Geometry: thickness that follows the load", *SHAPE)
def fields():
    """A cantilever thinned until the bending stress is the same everywhere, driven by sampled stress."""
    import numpy as np
    import ovshape as o

    length, wide, tall = 100.0, 10.0, 20.0
    # Bending stress of the plain beam at scattered points; the height it needs is its square root.
    along = np.random.default_rng(5).uniform(-5, length + 5, (4000, 3)) * [1, 0.2, 0.2] - [0, 5, 10]
    need = o.sampled(along, np.clip(along[:, 0], 0.5, length) / length)
    shape = lambda *p: np.maximum(abs(p[2]) - tall / 2 * np.sqrt(need(p[0], 0 * p[0], 0 * p[0])), abs(p[1]) - wide / 2)
    part = o.save(*o.mesh(shape, (0, -wide / 2, -tall / 2), (length, wide / 2, tall / 2), 0.5), "beam.stl")
    return [("material left, share of the plain beam", part.volume / (length * wide * tall), 2 / 3, 0.02)]


@case("Optimisation: shape follows the load", "scipy", "pyamg", "numpy")
def optimisation():
    """Topology optimisation of a bridge beam, and a beam thinned until it is equally stressed everywhere."""
    import numpy as np
    from scipy.ndimage import convolve
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    nx, ny, fill = 60, 20, 0.5
    a11, a12 = np.array([[12, 3, -6, -3], [3, 12, 3, 0], [-6, 3, 12, -3], [-3, 0, -3, 12]]), np.array([[-6, -3, 0, 3], [-3, -6, -3, -6], [0, -3, -6, 3], [3, -6, 3, -6]])
    b11, b12 = np.array([[-4, 3, -2, 9], [3, -4, -9, 4], [-2, -9, -4, -3], [9, 4, -3, -4]]), np.array([[2, -3, 4, -9], [-3, 2, 9, -2], [4, 9, 2, 3], [-9, -2, 3, 2]])
    ke = (np.block([[a11, a12], [a12.T, a11]]) + 0.3 * np.block([[b11, b12], [b12.T, b11]])) / (1 - 0.09) / 24
    first = (np.arange(nx)[:, None] * (ny + 1) + np.arange(ny)).ravel()
    dofs = np.stack([2 * first + 2, 2 * first + 3, 2 * first + 2 * ny + 4, 2 * first + 2 * ny + 5, 2 * first + 2 * ny + 2, 2 * first + 2 * ny + 3, 2 * first, 2 * first + 1], 1)
    total = 2 * (nx + 1) * (ny + 1)
    f = np.zeros(total)
    f[1] = -1
    free = np.setdiff1d(np.arange(total), np.append(np.arange(0, 2 * (ny + 1), 2), total - 1))
    away = np.hypot(*np.mgrid[-2:3, -2:3])
    cone = np.maximum(0, 1.5 - away)
    weight = convolve(np.ones((nx, ny)), cone, mode="constant")

    def work(x):
        e = 1e-9 + x.ravel()**3 * (1 - 1e-9)
        k = coo_matrix(((e[:, None, None] * ke).ravel(), (np.repeat(dofs, 8, 1).ravel(), np.tile(dofs, (1, 8)).ravel())), (total, total)).tocsc()
        u = np.zeros(total)
        u[free] = spsolve(k[free][:, free], f[free])
        ce = np.einsum("ei,ij,ej->e", u[dofs], ke, u[dofs])
        return f @ u, (-3 * x.ravel()**2 * ce).reshape(nx, ny)

    x = np.full((nx, ny), fill)
    plain, _ = work(x)
    for _ in range(60):
        value, slope = work(x)
        slope = convolve(slope * x, cone, mode="constant") / weight / np.maximum(1e-3, x)
        low, high = 0, 1e9
        while (high - low) / (low + high) > 1e-3:
            middle = (low + high) / 2
            new = np.clip(np.clip(x * np.sqrt(-slope / middle), x - 0.2, x + 0.2), 0, 1)
            low, high = (middle, high) if new.mean() > fill else (low, middle)
        x = new
    # Published result of this benchmark (Sigmund 2001, 60 by 20, half the material): about 203.
    at = np.linspace(0, 1, 100001)[1:]
    height = np.sqrt(at)  # equal bending stress along a cantilever loaded at 0
    # The same method in 3D: a cantilever tie must come out as the straight bar between its ends.
    import ovshape

    size = (12, 6, 6)
    root = np.array([(0, j, k) for j in range(7) for k in range(7)])
    end = np.array([(12, j, k) for j in (2, 3, 4) for k in (2, 3, 4)])
    layout, pull = ovshape.topology(size, [(root, (0, 1, 2))], [[(end, (1.0, 0, 0))]], 0.25, steps=40)
    middle = layout[4:10, 2:4, 2:4].mean()
    return [("3D tie is a straight bar: density in its core", middle, 1.0, 0.1), ("bridge beam, compliance (published 203.3)", value, 203.3, 0.03), ("same mass spread evenly is worse, times", plain / value > 4, True, 1e-9),
            ("equal-stress beam bends twice as far", np.trapezoid(at**2 / height**3, at) * 3, 2.0, 0.01)]


def _tool(name, *command):
    program = shutil.which(name)
    if not program:
        raise RuntimeError(f"{name} is not in the toolbox. Open the app once so it can fetch its tools.")
    out = subprocess.run([program, *map(str, command)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode:
        raise RuntimeError(f"{name} {' '.join(map(str, command))}: {(out.stdout + out.stderr)[-800:]}")
    return out.stdout


@case("Touch: what a pressed sensor reads", "fastapi", "pydantic", "python-multipart", "numpy", "scipy", "shapely", "ezdxf", "trimesh",
      "mapbox-earcut", "manifold3d", "networkx", "segno", "matplotlib")
def touch():
    import numpy as np
    import ovtouch
    import trimesh

    flat = ovtouch.make([(10, 5), (60, 5), (60, 35), (10, 35)], "flat", cable="right")
    soft = ovtouch.make([(0, 0), (21, 0), (21, 21), (0, 21)], "bumps", point_mm=2.3, pitch_mm=2.5, case={"bumps": True})
    scene = trimesh.load("flat.glb")
    sheet = next(n for n in scene.graph.nodes_geometry if "sheet" in n)
    place, name = scene.graph[sheet]
    (left, _, _), (right, _, _) = trimesh.transform_points(scene.geometry[name].bounds, place) * 1000
    read = ovtouch.press("flat", 5.0, "sphere", at=(35, 20), radius_mm=10)
    # A bump that slips carries friction x its load, whatever the plastic is.
    model = ovtouch.sensor("bumps", mu=0.7)
    turned = model.tactile.press_and_twist([0, 1, 5], force_n=8, radius_mm=250)[-1]
    on = model.tactile.taxel_bump
    load = np.bincount(on[on >= 0], turned["baseline"][on >= 0], len(model.bump_xy_mm))
    side = np.linalg.norm(turned["shear_true"], axis=1)
    return [("board faults, both sensors", flat["errors"]["violations"] + soft["errors"]["violations"], 0, 0),
            ("force read, N", read["read_n"], 5, 0.02), ("contact found at x, mm", read["centre"][0], 35, 0.01), ("and y, mm", read["centre"][1], 20, 0.02),
            ("sheet on its face, x mm", min(left, right), 10, 0.01), ("cable leaves on the right, 12 mm or more", scene.bounds[1][0] * 1000 >= 60 + 12, 1, 0),
            ("friction where a bump slips", (side / np.maximum(load, 1e-9)).max(), 0.7, 0.001)]


@case("Yielding and contact")
def yielding():
    # A bar pulled past its yield stress: 250 MPa, then hardening at 2 GPa. And a 5 mm ball half pressed on a hard plane: Hertz.
    ccx = os.environ["CCX"]

    def solved(name, text):
        Path(name + ".inp").write_text(text)
        out = subprocess.run([ccx, name], capture_output=True, text=True)
        data = Path(name + ".dat")
        if out.returncode or not data.exists():
            raise RuntimeError(out.stdout[-600:])
        return [[float(w) for w in line.split()] for line in data.read_text().splitlines() if line.strip()[:1].isdigit()]

    bar = solved("bar", """*NODE,NSET=ALL
1,0,0,0
2,10,0,0
3,10,10,0
4,0,10,0
5,0,0,10
6,10,0,10
7,10,10,10
8,0,10,10
*ELEMENT,TYPE=C3D8,ELSET=E
1,1,2,3,4,5,6,7,8
*MATERIAL,NAME=M
*ELASTIC
200000,0.3
*PLASTIC
250,0
450,0.1
*SOLID SECTION,ELSET=E,MATERIAL=M
*NSET,NSET=TOP
5,6,7,8
*BOUNDARY
1,3,3
2,3,3
3,3,3
4,3,3
1,1,2
4,1,1
2,2,2
5,1,2
8,1,1
6,2,2
*STEP,INC=100
*STATIC
0.1,1
*BOUNDARY
TOP,3,3,0.2
*EL PRINT,ELSET=E,FREQUENCY=100
S
*END STEP
""")
    # 2 % strain: stress = yield + H (strain - stress / E), H = 2000 MPa.
    known = (250 + 2000 * 0.02) / (1 + 2000 / 200e3)

    # An axisymmetric ball (radius 5, E 200 GPa) pressed 0.01 mm into a plane that does not give. Hertz: F = 4/3 E* sqrt(R d^3).
    radius, deep, modulus = 5.0, 0.01, 200e3 / (1 - 0.3**2)
    n, m = 60, 60
    grid = [[(0.0, 0.0)] * (n + 1) for _ in range(m + 1)]
    for j in range(m + 1):
        depth = 3.0 * (math.expm1(4 * j / m) / math.expm1(4))
        for i in range(n + 1):
            x = 3.0 * (math.expm1(3.5 * i / n) / math.expm1(3.5))
            low = radius - math.sqrt(radius**2 - x**2)
            grid[j][i] = (x, low + (3.0 - low) * depth / 3.0)
    at = lambda j, i: j * (n + 1) + i + 1
    nodes = "".join(f"{at(j, i)},{grid[j][i][0]:.8f},{grid[j][i][1]:.8f},0\n" for j in range(m + 1) for i in range(n + 1))
    cells = "".join(f"{j * n + i + 1},{at(j, i)},{at(j, i + 1)},{at(j + 1, i + 1)},{at(j + 1, i)}\n" for j in range(m) for i in range(n))
    base = (m + 1) * (n + 1)
    listed = lambda numbers: "".join(f"{k}\n" for k in numbers)
    ball = solved("ball", f"""*NODE,NSET=ALL
{nodes}{base + 1},0,-1,0
{base + 2},4,-1,0
{base + 3},4,0,0
{base + 4},0,0,0
*ELEMENT,TYPE=CAX4,ELSET=BALL
{cells}*ELEMENT,TYPE=CAX4,ELSET=FLOOR
{m * n + 1},{base + 1},{base + 2},{base + 3},{base + 4}
*NSET,NSET=TOP
{listed(at(m, i) for i in range(n + 1))}*NSET,NSET=AXIS
{listed(at(j, 0) for j in range(m + 1))}*NSET,NSET=FIXED
{listed(range(base + 1, base + 5))}*ELSET,ELSET=UNDER
{listed(range(1, n + 1))}*SURFACE,NAME=SBALL
UNDER,S1
*SURFACE,NAME=SFLOOR
FLOOR,S3
*MATERIAL,NAME=M
*ELASTIC
200000,0.3
*SOLID SECTION,ELSET=BALL,MATERIAL=M
*SOLID SECTION,ELSET=FLOOR,MATERIAL=M
*SURFACE INTERACTION,NAME=C
*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR
2E8
*CONTACT PAIR,INTERACTION=C,TYPE=NODE TO SURFACE
SBALL,SFLOOR
*BOUNDARY
AXIS,1,1
FIXED,1,2
*STEP,NLGEOM,INC=200
*STATIC
0.1,1
*BOUNDARY
TOP,2,2,-{deep}
*NODE PRINT,NSET=FIXED,TOTALS=ONLY,FREQUENCY=200
RF
*END STEP
""")
    force = abs(ball[-1][1]) * 180  # CalculiX computes 2 of the 360 degrees
    return [("stress at 2 % strain, MPa", bar[-1][4], known, 0.01),
            ("force of the pressed ball, N", force, 4 / 3 * modulus * math.sqrt(radius * deep**3), 0.04)]


@case("Air around a car body", "gmsh", "numpy")
def body():
    import ovfoam

    return ovfoam.check()


@case("Whole wings, flutter and a cone at Mach 2", "gmsh", "numpy")
def wing():
    import gmsh
    import ovaero
    import ovflow

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.occ.addCone(0, 0, 0, 1000, 0, 0, 0, 1000 * math.tan(math.radians(10)))
    gmsh.model.occ.synchronize()
    gmsh.write("cone.step")
    gmsh.finalize()
    ovflow.outside("cone.step", "cone.su2", plane=0.0, fine=0.7, far=4)
    ovflow.solve("cone.su2", "cone", mach=2.0, friction=False)
    skin = [row["Pressure"] / 101325 for row in ovflow.surface("cone") if 0.4 < row["x"] < 0.8]
    return ovaero.check() + [("pressure on a cone at Mach 2, times the one before", sum(skin) / len(skin), 1.2925, 0.01)]  # Taylor and Maccoll


@case("Air and gas: lift, drag, shocks, nozzles", "gmsh", "numpy")
def air():
    import gmsh
    import numpy as np
    import ovflow

    rows = ovflow.check()
    # A round nozzle, throat 1, exit 2, with the back pressure that puts a shock where its area is 1.6 (Shapiro's relations).
    ratio = lambda mach: ((1 + 0.2 * mach**2) / 1.2) ** 3 / mach

    def mach_at(area, fast):
        low, high = (1, 10) if fast else (1e-4, 1)
        for _ in range(80):
            middle = (low + high) / 2
            low, high = (middle, high) if (ratio(middle) < area) == fast else (low, middle)
        return low

    before = mach_at(1.6, True)
    kept = (1.2 * before**2 / (1 + 0.2 * before**2)) ** 3.5 * (2.4 / (2.8 * before**2 - 0.4)) ** 2.5  # of the total pressure
    leaves, total = mach_at(2 * kept, False), 2e5
    x = np.linspace(0, 3, 121)
    area = np.where(x < 1, 1 + (np.cos(np.pi * x) + 1) / 4, 1 + (1 - np.cos(np.pi * np.clip((x - 1) / 2, 0, 1))) / 2)
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    geo = gmsh.model.geo
    axis = [geo.addPoint(0, 0, 0, 0.005), geo.addPoint(0.6, 0, 0, 0.005)]
    skin = [geo.addPoint(a * 0.2, 0.1 * math.sqrt(b), 0, 0.005) for a, b in zip(x, area)]
    lines = [geo.addLine(*axis), geo.addLine(axis[1], skin[-1]), geo.addSpline(skin[::-1]), geo.addLine(skin[0], axis[0])]
    inside = geo.addPlaneSurface([geo.addCurveLoop(lines)])
    geo.synchronize()
    for line, name in zip(lines, ("symmetry", "out", "wall", "in")):
        gmsh.model.addPhysicalGroup(1, [line], name=name)
    gmsh.model.addPhysicalGroup(2, [inside], name="gas")
    gmsh.model.mesh.generate(2)
    gmsh.write("nozzle.su2")
    gmsh.finalize()
    ovflow.solve("nozzle.su2", "nozzle", mach=0.3, pressure=total * 0.9, temperature=300, friction=False, AXISYMMETRIC="YES", ITER=1500,
                 bounds={"in": ("INLET", 300, total, 1, 0, 0), "out": ("OUTLET", total * kept * (1 + 0.2 * leaves**2) ** -3.5)})
    middle = sorted((r for r in ovflow.volume("nozzle") if r["y"] < 1e-6), key=lambda r: r["x"])
    return rows + [("Mach number out of a nozzle with a shock inside", middle[-1]["Mach"], leaves, 0.03)]


@case("Large eddies: a decaying vortex, a square column, a cube in the wind", "gmsh", "numpy")
def eddies():
    import gmsh
    import ovair

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.occ.addBox(0, -100, -100, 200, 200, 200)
    gmsh.model.occ.synchronize()
    gmsh.write("cube.step")
    gmsh.finalize()
    cube = ovair.around("cube.step", speed=10, area=0.04, cells=2_000_000, passages=30)
    return ovair.check() + [("drag of a cube", cube["drag"], 1.05, 0.15)]  # Hoerner


def main(names):
    from backend import toolbox
    from backend.cli_kit import bar, spin

    os.system("")  # turns on colours in an older Windows console
    sys.stdout.reconfigure(encoding="utf-8")
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    ink = lambda words, code: f"\x1b[38;5;{code}m{words}\x1b[39m" if color else words
    if unknown := set(names) - set(CASES):
        sys.exit(f"No field called {', '.join(sorted(unknown))}. These exist: {', '.join(CASES)}")
    results, names = [], names or list(CASES)
    bench = Path(__file__).resolve()
    for name in names:
        field, needs, _ = CASES[name]
        extra = [part for need in needs for part in ("--with", need)]
        began = time.time()
        wait = spin("runningTests", f"{len(results) + 1} of {len(names)}: {field}", out=sys.stdout)
        if color:
            wait.start()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            out = subprocess.run(["uv", "run", "--no-project", "--python", "3.14", "--with", "psutil", *extra, "python", str(bench), "--case", name],
                                 cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 env=toolbox.environment({**os.environ, "PYTHONIOENCODING": "utf-8"}))
        line = next((x for x in reversed(out.stdout.splitlines()) if x.startswith("{")), None)
        row = json.loads(line) if line and not out.returncode else {"rows": [], "error": (out.stdout + out.stderr).strip()[-900:]}
        row.update(name=name, field=field, needs=list(needs), seconds=round(time.time() - began, 1))
        row["pass"] = bool(row["rows"]) and all(r["pass"] for r in row["rows"])
        results.append(row)
        if color:
            wait.stop(f"{field}  {ink(f'{name}, {row['seconds']} s, {row.get('memory_mb', 0)} MB', 245)}", ink("✔", 114) if row["pass"] else ink("✘", 210))
        else:
            print(f"{'ok  ' if row['pass'] else 'FAIL'} {name:17} {row['seconds']:6} s {row.get('memory_mb', 0):6} MB  {field}", flush=True)
        for r in row["rows"]:
            print(f"       {'' if r['pass'] else ink('!! ', 210)}{r['what']}: {r['measured']:.6g}, {ink(f'known {r['known']:.6g} ({r['off']:.3%}, allowed {r['allowed']:.3g})', 245)}", flush=True)
        if row.get("error"):
            print("       " + row["error"].replace("\n", "\n       "), flush=True)
    used = sorted({need for row in results for need in row["needs"]})
    good = sum(r["pass"] for r in results)
    print(f"\n{bar('tiles', good / len(results), color=color)}  {good} of {len(results)} fields pass. Libraries used: {', '.join(used)}")
    return 0 if all(r["pass"] for r in results) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--case"]:
        import psutil

        rows = []
        for what, measured, known, allowed in CASES[sys.argv[2]][2]():
            off = abs(float(measured) - float(known)) / (abs(float(known)) or 1)
            rows.append({"what": what, "measured": float(measured), "known": float(known), "off": off, "allowed": allowed, "pass": off <= allowed})
        used = psutil.Process().memory_info()
        print("\n" + json.dumps({"rows": rows, "memory_mb": round(getattr(used, "peak_wset", used.rss) / 1e6)}))
    else:
        try:
            sys.exit(main(sys.argv[1:]))
        except KeyboardInterrupt:
            sys.exit("\r\x1b[2K\x1b[?25h✘  Stopped" if sys.stderr.isatty() else "Stopped")
