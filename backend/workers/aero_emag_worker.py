"""OpenVertical Phase 4 aero + electromagnetics + RF worker.

Runs inside envs/aero-emag (aerosandbox, neuralfoil, magpylib, scikit-rf, numpy).
Reads a JSON job payload from stdin and writes results to payload["summary_path"].

Couplings produced per run:
  * Magpylib: Lorentz force integration over a stator voice coil in a radial
    magnetic circuit -> emag_to_structural_force_n (feeds Warp structural FEA).
  * Aerosandbox + NeuralFoil: blade-section aero + duct pressure drop
    -> cfd_to_shell_pressure_pa (feeds Warp shell stress + metrics).
  * scikit-rf: microstrip Z0 / series-RL S11 return loss of routed traces.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict

import aerosandbox as asb
import magpylib as magpy
import neuralfoil as nf
import numpy as np
import skrf as rf


# ---------------------------------------------------------------------------
# Electromagnetics: Magpylib Lorentz force on the stator voice coil
# ---------------------------------------------------------------------------

EMAG_GEOMETRY = {
    "inner_pole_radius_m": 0.014,
    "radial_gap_m": 0.0015,
    "outer_magnet_radius_m": 0.034,
    "magnet_height_m": 0.028,
    "remanence_t": 1.40,
    "coil_z_fraction": 0.472,
    "azimuthal_samples": 96,
}


def compute_lorentz_force(params: Dict[str, float]) -> Dict[str, Any]:
    turns = float(params["stator_coil_turns"])
    current = float(params["coil_current_a"])
    g = EMAG_GEOMETRY
    r_pole = g["inner_pole_radius_m"]
    gap = g["radial_gap_m"]
    r_out = g["outer_magnet_radius_m"]
    h = g["magnet_height_m"]
    br = g["remanence_t"]
    z_coil = g["coil_z_fraction"] * h
    r_coil = r_pole + gap / 2.0

    # Magnetic circuit: inner N pole + outer S ring create a radial field in the gap.
    inner = magpy.magnet.Cylinder(
        polarization=(0.0, 0.0, br),
        dimension=(2.0 * r_pole, h),
    )
    outer = magpy.magnet.CylinderSegment(
        dimension=(r_pole + gap, r_out, h, 0.0, 360.0),
        polarization=(0.0, 0.0, -br),
    )
    circuit = magpy.Collection(inner, outer)

    npts = int(g["azimuthal_samples"])
    thetas = np.linspace(0.0, 2.0 * math.pi, npts, endpoint=False)
    pts = np.array([[r_coil * math.cos(a), r_coil * math.sin(a), z_coil] for a in thetas])
    b_field = np.asarray(magpy.getB(circuit, pts), dtype=float)  # tesla, shape (npts, 3)

    dtheta = 2.0 * math.pi / npts
    dl = np.array(
        [[-math.sin(a) * r_coil * dtheta, math.cos(a) * r_coil * dtheta, 0.0] for a in thetas]
    )
    # F = I * integral(dl x B) summed over all N turns.
    force_vec = current * turns * np.cross(dl, b_field).sum(axis=0)
    force_mag = float(np.linalg.norm(force_vec))
    ur = pts[:, :2] / np.linalg.norm(pts[:, :2], axis=1, keepdims=True)
    radial_b = float((b_field[:, 0] * ur[:, 0] + b_field[:, 1] * ur[:, 1]).mean())

    return {
        "emag_force_n": round(force_mag, 3),
        "emag_force_vector_n": [round(float(v), 4) for v in force_vec],
        "mean_radial_b_t": round(radial_b, 4),
        "mean_b_magnitude_t": round(float(np.linalg.norm(b_field, axis=1).mean()), 4),
        "coil_radius_mm": round(r_coil * 1000.0, 3),
        "coil_z_mm": round(z_coil * 1000.0, 3),
        "turns": turns,
        "current_a": current,
        "geometry": g,
        "magpylib_version": getattr(magpy, "__version__", "unknown"),
    }


# ---------------------------------------------------------------------------
# Aero: Aerossandbox atmosphere + NeuralFoil blade section + duct pressure drop
# ---------------------------------------------------------------------------


def compute_aero(params: Dict[str, float]) -> Dict[str, Any]:
    atm = asb.Atmosphere(altitude=0.0)
    rho = float(atm.density())
    mu = float(atm.dynamic_viscosity())
    a_sound = float(atm.speed_of_sound())

    # Small 7-blade cooling fan inside the duct (blade section at mean radius).
    blade_count = 7
    mean_radius_m = 0.012
    chord_m = 0.012
    rotor_speed_rad_s = 1800.0
    axial_velocity = float(params.get("airflow_velocity_m_s", 3.0))
    alpha_deg = 10.0

    blade_speed = rotor_speed_rad_s * mean_radius_m
    relative_velocity = math.hypot(blade_speed, axial_velocity)
    reynolds = rho * relative_velocity * chord_m / mu
    mach = relative_velocity / a_sound

    airfoil = asb.Airfoil("naca4412")
    aero = nf.get_aero_from_airfoil(
        airfoil=airfoil,
        alpha=alpha_deg,
        Re=reynolds,
        model_size="large",
    )
    cl = float(np.asarray(aero["CL"]).ravel()[0])
    cd = float(np.asarray(aero["CD"]).ravel()[0])
    cm = float(np.asarray(aero["CM"]).ravel()[0])
    confidence = float(np.asarray(aero["analysis_confidence"]).ravel()[0])

    solidity = blade_count * chord_m / (2.0 * math.pi * mean_radius_m)
    dynamic_pressure = 0.5 * rho * relative_velocity**2
    fan_pressure_rise = dynamic_pressure * solidity * cl * math.cos(math.radians(alpha_deg))

    # Hydraulic pressure drop through the rectangular cooling duct.
    W_i = (float(params["pcb_width_mm"]) + 2.0 * float(params["duct_clearance_mm"])) * 1e-3
    H_i = float(params["inner_channel_height_mm"]) * 1e-3
    L = float(params["duct_length_mm"]) * 1e-3
    d_h = 2.0 * W_i * H_i / (W_i + H_i)
    re_duct = rho * axial_velocity * d_h / mu
    friction = 64.0 / re_duct if re_duct < 2300.0 else 0.316 * re_duct ** -0.25
    k_minor = 20.7  # inlet/outlet contraction + PCB/fin blockage
    pressure_drop = (friction * L / d_h + k_minor) * 0.5 * rho * axial_velocity**2

    return {
        "pressure_drop_pa": round(pressure_drop, 2),
        "fan_pressure_rise_pa": round(fan_pressure_rise, 2),
        "fan_margin_pa": round(fan_pressure_rise - pressure_drop, 2),
        "cl": round(cl, 4),
        "cd": round(cd, 4),
        "cm": round(cm, 4),
        "ld_ratio": round(cl / max(cd, 1e-6), 3),
        "analysis_confidence": round(confidence, 4),
        "reynolds": round(reynolds, 1),
        "mach": round(mach, 4),
        "air_density_kg_m3": round(rho, 4),
        "airfoil": "naca4412",
        "alpha_deg": alpha_deg,
        "rotor_speed_rad_s": rotor_speed_rad_s,
        "blade_count": blade_count,
        "duct_reynolds": round(re_duct, 1),
        "duct_friction_factor": round(friction, 5),
        "aerosandbox_version": getattr(asb, "__version__", "unknown"),
        "neuralfoil_version": str(getattr(nf, "__version__", "0.3.3")),
    }


# ---------------------------------------------------------------------------
# RF / SI: microstrip impedance + scikit-rf S-parameters
# ---------------------------------------------------------------------------


def microstrip_z0(w_mm: float, h_mm: float = 1.6, er: float = 4.3, t_mm: float = 0.07):
    """Hammerstad-Jensen microstrip characteristic impedance (50 ohm reference)."""
    w, h, t = w_mm * 1e-3, h_mm * 1e-3, t_mm * 1e-3
    u = w / h
    du1 = (t / (math.pi * h)) * math.log(
        1.0 + 4.0 * math.e / ((t / h) * (1.0 / math.tanh(math.sqrt(6.517 * u))) ** 2)
    )
    dur = 0.5 * du1 * (1.0 + 1.0 / math.cosh(math.sqrt(er - 1.0)))
    u1 = u + dur
    a = 1.0 + (1.0 / 49.0) * math.log((u1**4 + (u1 / 52.0) ** 2) / (u1**4 + 0.432)) + (1.0 / 18.7) * math.log(
        1.0 + (u1 / 18.1) ** 3
    )
    b = 0.564 * ((er - 0.9) / (er + 3.0)) ** 0.053
    eeff = (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * (1.0 + 10.0 / u1) ** (-a * b)
    f = 6.0 + (2.0 * math.pi - 6.0) * math.exp(-((30.666 / u1) ** 0.7528))
    z0 = (60.0 / math.sqrt(eeff)) * math.log(f / u1 + math.sqrt(1.0 + (2.0 / u1) ** 2))
    return z0, eeff


def _rf_line(width: float, length_mm: float) -> Dict[str, Any]:
    rho_cu = 1.72e-8
    t_cu = 70e-6  # 2 oz copper
    z0, eeff = microstrip_z0(width)
    l_per_m = z0 * math.sqrt(eeff) / 3.0e8
    inductance_h = l_per_m * (length_mm * 1e-3)
    resistance_ohm = rho_cu * (length_mm * 1e-3) / ((width * 1e-3) * t_cu)

    freq = rf.Frequency(1, 100, 21, unit="MHz")
    f = freq.f
    z_series = resistance_ohm + 1j * 2.0 * math.pi * f * inductance_h
    z_ref = 50.0
    s = np.zeros((len(f), 2, 2), dtype=complex)
    s[:, 0, 0] = z_series / (z_series + 2.0 * z_ref)
    s[:, 0, 1] = 2.0 * z_ref / (z_series + 2.0 * z_ref)
    s[:, 1, 0] = s[:, 0, 1]
    s[:, 1, 1] = s[:, 0, 0]
    net = rf.Network(frequency=freq, s=s, name="openvertical_trace")
    s11_db = net.s_db[:, 0, 0]
    idx_10mhz = int(np.argmin(np.abs(f - 10.0e6)))

    return {
        "trace_width_mm": width,
        "trace_length_mm": round(length_mm, 3),
        "z0_ohm": round(float(z0), 2),
        "effective_er": round(float(eeff), 3),
        "trace_inductance_nh": round(float(inductance_h * 1e9), 3),
        "trace_resistance_ohm": round(float(resistance_ohm), 5),
        "s11_worst_db": round(float(s11_db.max()), 3),
        "s11_10mhz_db": round(float(s11_db[idx_10mhz]), 3),
        "return_loss_ok": bool(float(s11_db.max()) < -15.0),
    }


def compute_rf(params: Dict[str, float], trace_length_mm: float) -> Dict[str, Any]:
    signal_w = float(params["trace_width_mm"])
    power_w = round(max(1.2, 3.0 * signal_w), 2)
    power_line = _rf_line(power_w, trace_length_mm)
    gate_line = _rf_line(signal_w, 5.0)
    worst = max(power_line["s11_worst_db"], gate_line["s11_worst_db"])
    at_10mhz = max(power_line["s11_10mhz_db"], gate_line["s11_10mhz_db"])
    return {
        "power_trace": power_line,
        "gate_trace": gate_line,
        "z0_ohm": power_line["z0_ohm"],
        "effective_er": power_line["effective_er"],
        "trace_inductance_nh": power_line["trace_inductance_nh"],
        "trace_resistance_ohm": power_line["trace_resistance_ohm"],
        "s11_worst_db": round(float(worst), 3),
        "s11_10mhz_db": round(float(at_10mhz), 3),
        "return_loss_ok": bool(worst < -15.0),
        "skrf_version": getattr(rf, "__version__", "unknown"),
    }


def run_job(job: Dict[str, Any]) -> Dict[str, Any]:
    params = {k: float(v) for k, v in job["params"].items()}
    emag = compute_lorentz_force(params)
    aero = compute_aero(params)
    trace_length_mm = float(job.get("trace_length_mm", 55.3))
    rf_result = compute_rf(params, trace_length_mm)
    return {
        "run_id": job["run_id"],
        "emag": emag,
        "aero": aero,
        "rf": rf_result,
    }


def main() -> None:
    payload = json.loads(sys.stdin.read())
    results = [run_job(job) for job in payload["jobs"]]
    Path(payload["summary_path"]).write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
