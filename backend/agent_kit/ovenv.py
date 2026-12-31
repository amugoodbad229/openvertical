"""Universal physical environment model, regime validator, and GPU solver router.

Separates physical environment properties (gravity, gas composition, pressure,
temperature, transport laws, radiation sink) from numerical solver parameters so
OpenVertical solvers never silently assume Earth sea-level air or apply continuum
Navier-Stokes in rarefied / lunar / deep-space vacuum regimes.

Usage:
    from backend.agent_kit import ovenv
    mars = ovenv.mars_surface()
    case = mars.to_ovrans_case(speed=450.0, length=0.05, area=0.0025, alpha=10.0)
    plan = ovenv.recommend_solvers(ovenv.moon_surface(), ["thermal", "granular", "robotics"])
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Iterable

K_BOLTZMANN = 1.380649e-23  # J / K (exact SI)
R_UNIVERSAL = 8.31446261815324  # J / (mol * K) (exact SI)
STEFAN_BOLTZMANN = 5.670374419e-8  # W / (m^2 * K^4)


@dataclass(frozen=True)
class RegimeAssessment:
    """Dimensionless numbers and physical validity classification for a scenario."""

    environment: str
    phase: str
    length_m: float
    speed_m_s: float
    density_kg_m3: float
    viscosity_pa_s: float
    speed_of_sound_m_s: float
    mean_free_path_m: float
    knudsen: float
    mach: float
    reynolds: float
    knudsen_regime: str
    compressibility_regime: str
    turbulence_hint: str
    continuum_valid: bool
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Environment:
    """First-principles physical environment for terrestrial, planetary, and vacuum studies.

    All quantities are in SI units:
      - gravity: m/s^2
      - pressure: Pa
      - temperature: K (ambient fluid temperature, or reference ambient in vacuum)
      - phase: "gas" | "liquid" | "vacuum"
      - gas_gamma: specific heat ratio c_p / c_v (for gases)
      - gas_R: specific gas constant J / (kg * K)
      - prandtl: molecular Prandtl number
      - prandtl_t: turbulent Prandtl number
      - sutherland_mu0, sutherland_T0, sutherland_S: Sutherland law parameters for gases
      - molecular_diameter: hard-sphere collision diameter (m) for mean free path / Knudsen number
      - liquid_density, liquid_viscosity, liquid_sound_speed: direct liquid properties when phase=="liquid"
      - solar_flux: incident solar irradiance W/m^2
      - radiation_sink_temp: effective radiative background temperature K (2.725 K deep space)
    """

    name: str
    phase: str
    gravity: float
    pressure: float
    temperature: float
    gas_gamma: float = 1.4
    gas_R: float = 287.05287
    prandtl: float = 0.72
    prandtl_t: float = 0.90
    sutherland_mu0: float = 1.716e-5
    sutherland_T0: float = 273.15
    sutherland_S: float = 110.4
    molecular_diameter: float = 3.7e-10
    liquid_density: float | None = None
    liquid_viscosity: float | None = None
    liquid_sound_speed: float | None = None
    solar_flux: float = 1000.0
    radiation_sink_temp: float = 288.15
    composition: str = "78% N2, 21% O2, 1% Ar"

    def __post_init__(self):
        if self.phase not in ("gas", "liquid", "vacuum"):
            raise ValueError(f"Unknown phase {self.phase!r}; expected 'gas', 'liquid', or 'vacuum'")
        if self.gravity < 0.0 or self.pressure < 0.0 or self.temperature <= 0.0:
            raise ValueError("gravity >= 0, pressure >= 0, and temperature > 0 are required")
        if self.phase == "gas":
            if self.gas_gamma <= 1.0 or self.gas_R <= 0.0 or self.prandtl <= 0.0:
                raise ValueError("Gas environments require gas_gamma > 1, gas_R > 0, and prandtl > 0")
            if self.sutherland_mu0 <= 0.0 or self.sutherland_T0 <= 0.0 or self.sutherland_S < 0.0:
                raise ValueError("Invalid Sutherland viscosity parameters")
            if self.molecular_diameter <= 0.0:
                raise ValueError("molecular_diameter must be positive")
        elif self.phase == "liquid":
            if (
                self.liquid_density is None
                or self.liquid_density <= 0.0
                or self.liquid_viscosity is None
                or self.liquid_viscosity <= 0.0
                or self.liquid_sound_speed is None
                or self.liquid_sound_speed <= 0.0
            ):
                raise ValueError("Liquid environments require positive density, viscosity, and sound speed")

    @property
    def density(self) -> float:
        if self.phase == "vacuum" or self.pressure <= 0.0:
            return 0.0
        if self.phase == "liquid":
            assert self.liquid_density is not None
            return self.liquid_density
        return self.pressure / (self.gas_R * self.temperature)

    @property
    def dynamic_viscosity(self) -> float:
        if self.phase == "vacuum" or self.pressure <= 0.0:
            return 0.0
        if self.phase == "liquid":
            assert self.liquid_viscosity is not None
            return self.liquid_viscosity
        t = self.temperature
        t0 = self.sutherland_T0
        s = self.sutherland_S
        return self.sutherland_mu0 * ((t / t0) ** 1.5) * ((t0 + s) / (t + s))

    @property
    def kinematic_viscosity(self) -> float:
        rho = self.density
        return self.dynamic_viscosity / rho if rho > 0.0 else math.inf

    @property
    def speed_of_sound(self) -> float:
        if self.phase == "vacuum" or self.pressure <= 0.0:
            return 0.0
        if self.phase == "liquid":
            assert self.liquid_sound_speed is not None
            return self.liquid_sound_speed
        return math.sqrt(self.gas_gamma * self.gas_R * self.temperature)

    @property
    def mean_free_path(self) -> float:
        """Hard-sphere kinetic mean free path lambda = k_B T / (sqrt(2) pi d^2 p)."""
        if self.phase == "liquid":
            return 0.0
        if self.phase == "vacuum" or self.pressure <= 0.0:
            return math.inf
        return (K_BOLTZMANN * self.temperature) / (
            math.sqrt(2.0) * math.pi * (self.molecular_diameter ** 2) * self.pressure
        )

    def knudsen(self, length_m: float) -> float:
        if length_m <= 0.0:
            raise ValueError("length_m must be positive")
        if self.phase == "liquid":
            return 0.0
        if self.phase == "vacuum" or self.pressure <= 0.0:
            return math.inf
        return self.mean_free_path / length_m

    def mach(self, speed_m_s: float) -> float:
        if speed_m_s < 0.0:
            raise ValueError("speed_m_s must be non-negative")
        a = self.speed_of_sound
        return speed_m_s / a if a > 0.0 else 0.0

    def reynolds(self, speed_m_s: float, length_m: float) -> float:
        if speed_m_s < 0.0 or length_m <= 0.0:
            raise ValueError("speed_m_s >= 0 and length_m > 0 are required")
        mu = self.dynamic_viscosity
        if mu <= 0.0 or self.density <= 0.0:
            return 0.0
        return self.density * speed_m_s * length_m / mu

    def assess_regime(self, length_m: float, speed_m_s: float = 0.0) -> RegimeAssessment:
        """Classify Knudsen, Mach, and Reynolds regimes and flag continuum-model breakdown."""
        kn = self.knudsen(length_m)
        m = self.mach(speed_m_s)
        re = self.reynolds(speed_m_s, length_m)
        warnings: list[str] = []

        if self.phase == "vacuum" or self.pressure < 1e-5:
            kn_regime = "vacuum"
            continuum_valid = False
            warnings.append(
                "Vacuum environment (p < 1e-5 Pa): continuum CFD and convective heat transfer are physically invalid; "
                "use SPARTA DSMC for thruster plumes/outgassing and radiative view-factor thermal analysis."
            )
        elif self.phase == "liquid":
            kn_regime = "continuum"
            continuum_valid = True
        elif kn < 0.01:
            kn_regime = "continuum"
            continuum_valid = True
        elif kn < 0.1:
            kn_regime = "slip"
            continuum_valid = False
            warnings.append(
                f"Knudsen number Kn={kn:.4g} is in the slip-flow regime (0.01 <= Kn < 0.1): standard no-slip "
                "continuum Navier-Stokes loses wall-shear and heat-flux accuracy; prefer SPARTA DSMC or slip BCs."
            )
        elif kn < 10.0:
            kn_regime = "transitional"
            continuum_valid = False
            warnings.append(
                f"Knudsen number Kn={kn:.4g} is in the transitional rarefied regime (0.1 <= Kn < 10): "
                "Navier-Stokes breaks down; use particle DSMC (SPARTA Kokkos GPU)."
            )
        else:
            kn_regime = "free_molecular"
            continuum_valid = False
            warnings.append(
                f"Knudsen number Kn={kn:.4g} is free-molecular (Kn >= 10): continuum CFD is invalid; "
                "use SPARTA DSMC or free-molecular aerodynamic/thermal models."
            )

        if self.phase == "vacuum" or self.pressure < 1e-5:
            comp_regime = "none"
        elif self.phase == "liquid" or m < 0.3:
            comp_regime = "incompressible"
        elif m < 0.8:
            comp_regime = "subsonic_compressible"
        elif m < 1.2:
            comp_regime = "transonic"
        elif m < 5.0:
            comp_regime = "supersonic"
        else:
            comp_regime = "hypersonic"
            warnings.append(
                f"Mach={m:.2f} >= 5 (hypersonic): real-gas vibrational excitation, dissociation, and radiative "
                "heating invalidate a constant calorically perfect gamma; couple PeleC / SPARTA / thermochemistry."
            )

        if not continuum_valid or speed_m_s == 0.0:
            turb_hint = "none"
        elif re < 2.0e5:
            turb_hint = "laminar"
        elif re < 1.0e6:
            turb_hint = "transitional"
        else:
            turb_hint = "turbulent"

        return RegimeAssessment(
            environment=self.name,
            phase=self.phase,
            length_m=float(length_m),
            speed_m_s=float(speed_m_s),
            density_kg_m3=float(self.density),
            viscosity_pa_s=float(self.dynamic_viscosity),
            speed_of_sound_m_s=float(self.speed_of_sound),
            mean_free_path_m=float(self.mean_free_path),
            knudsen=float(kn),
            mach=float(m),
            reynolds=float(re),
            knudsen_regime=kn_regime,
            compressibility_regime=comp_regime,
            turbulence_hint=turb_hint,
            continuum_valid=continuum_valid,
            warnings=tuple(warnings),
        )

    def to_ovrans_case(
        self,
        *,
        speed_m_s: float,
        length_m: float,
        area: float,
        alpha: float = 0.0,
        model: str | None = None,
        allow_slip: bool = False,
        **case_kwargs,
    ):
        """Construct a physically consistent `ovrans.Case` from this environment.

        Rejects vacuum, liquid, and rarefied regimes (`Kn >= 0.01`, or `Kn >= 0.1`
        when `allow_slip=True`) so continuum compressible RANS is never silently
        misapplied outside its physical validity domain.
        """
        if self.phase != "gas":
            raise ValueError(
                f"ovrans solves compressible continuum gas dynamics, not phase={self.phase!r} ({self.name}). "
                "Use SPARTA DSMC for vacuum/rarefied gas or ovfoam/ovair/ovxlb for incompressible liquids."
            )
        regime = self.assess_regime(length_m=length_m, speed_m_s=speed_m_s)
        if not regime.continuum_valid:
            if not (allow_slip and regime.knudsen_regime == "slip"):
                raise ValueError(
                    f"Continuum compressible RANS rejected for {self.name}: Kn={regime.knudsen:.4g} "
                    f"({regime.knudsen_regime}). Use SPARTA DSMC (Kokkos GPU) instead."
                )
        if regime.mach <= 0.0:
            raise ValueError("speed_m_s must be positive for ovrans.Case")

        if __package__:
            from . import ovrans
        else:
            import ovrans

        chosen_model = model or ("laminar" if regime.reynolds < 5.0e4 else "sst")
        return ovrans.Case(
            mach=regime.mach,
            alpha=float(alpha),
            reynolds=regime.reynolds,
            area=float(area),
            model=chosen_model,
            temperature=self.temperature,
            length=float(length_m),
            gamma=self.gas_gamma,
            prandtl=self.prandtl,
            prandtl_t=self.prandtl_t,
            sutherland=self.sutherland_S,
            **case_kwargs,
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data.update(
            {
                "density_kg_m3": self.density,
                "dynamic_viscosity_pa_s": self.dynamic_viscosity,
                "speed_of_sound_m_s": self.speed_of_sound,
                "mean_free_path_m": self.mean_free_path,
            }
        )
        return data


# ---------------------------------------------------------------------------
# Standard terrestrial, planetary, aquatic, and vacuum environment presets
# ---------------------------------------------------------------------------

def earth_sea_level(temperature: float = 288.15, pressure: float = 101325.0) -> Environment:
    """ISA sea-level dry air (1976 US Standard Atmosphere)."""
    return Environment(
        name="earth_sea_level",
        phase="gas",
        gravity=9.80665,
        pressure=float(pressure),
        temperature=float(temperature),
        gas_gamma=1.4,
        gas_R=287.05287,
        prandtl=0.72,
        prandtl_t=0.90,
        sutherland_mu0=1.716e-5,
        sutherland_T0=273.15,
        sutherland_S=110.4,
        molecular_diameter=3.7e-10,
        solar_flux=1000.0,
        radiation_sink_temp=float(temperature),
        composition="78.08% N2, 20.95% O2, 0.93% Ar",
    )


def earth_altitude(altitude_m: float) -> Environment:
    """1976 US Standard Atmosphere up to 86 km geometric/geopotential altitude."""
    if altitude_m < 0.0:
        raise ValueError("altitude_m must be >= 0")
    g0 = 9.80665
    r_earth = 6_356_766.0
    h = (r_earth * altitude_m) / (r_earth + altitude_m)  # geopotential altitude
    g_local = g0 * (r_earth / (r_earth + altitude_m)) ** 2
    r_air = 287.05287

    # (base_h_m, base_T_K, lapse_K_per_m)
    layers = (
        (0.0, 288.15, -0.0065),
        (11000.0, 216.65, 0.0),
        (20000.0, 216.65, 0.0010),
        (32000.0, 228.65, 0.0028),
        (47000.0, 270.65, 0.0),
        (51000.0, 270.65, -0.0028),
        (71000.0, 214.65, -0.0020),
        (84852.0, 186.946, 0.0),
    )

    if altitude_m > 86000.0:
        # Above 86 km thermosphere / exosphere transitions rapidly to free-molecular / LEO vacuum
        p = 0.3734 * math.exp(-(altitude_m - 86000.0) / 7000.0)
        return Environment(
            name=f"earth_alt_{int(round(altitude_m))}m",
            phase="vacuum" if p < 1e-5 else "gas",
            gravity=g_local,
            pressure=p,
            temperature=186.87,
            gas_gamma=1.4,
            gas_R=r_air,
            prandtl=0.72,
            prandtl_t=0.90,
            sutherland_mu0=1.716e-5,
            sutherland_T0=273.15,
            sutherland_S=110.4,
            molecular_diameter=3.7e-10,
            solar_flux=1361.0,
            radiation_sink_temp=2.725,
            composition="Rarefied upper-atmosphere N2/O2/O",
        )

    p = 101325.0
    t = 288.15
    for idx, (h_b, t_b, lapse) in enumerate(layers):
        h_top = layers[idx + 1][0] if idx + 1 < len(layers) else h
        if h <= h_b:
            break
        dh = min(h, h_top) - h_b
        if abs(lapse) < 1e-12:
            t = t_b
            p *= math.exp(-g0 * dh / (r_air * t_b))
        else:
            t = t_b + lapse * dh
            p *= (t / t_b) ** (-g0 / (r_air * lapse))
        if h <= h_top:
            break

    return Environment(
        name=f"earth_alt_{int(round(altitude_m))}m",
        phase="gas",
        gravity=g_local,
        pressure=p,
        temperature=t,
        gas_gamma=1.4,
        gas_R=r_air,
        prandtl=0.72,
        prandtl_t=0.90,
        sutherland_mu0=1.716e-5,
        sutherland_T0=273.15,
        sutherland_S=110.4,
        molecular_diameter=3.7e-10,
        solar_flux=1361.0 if altitude_m > 30000.0 else 1000.0 + 361.0 * (altitude_m / 30000.0),
        radiation_sink_temp=2.725 if altitude_m > 50000.0 else t,
        composition="78.08% N2, 20.95% O2, 0.93% Ar",
    )


def mars_surface(pressure: float = 610.0, temperature: float = 210.0) -> Environment:
    """Mean Martian surface atmosphere (95.3% CO2, 2.7% N2, 1.6% Ar)."""
    return Environment(
        name="mars_surface",
        phase="gas",
        gravity=3.72076,
        pressure=float(pressure),
        temperature=float(temperature),
        gas_gamma=1.29,
        gas_R=188.92,
        prandtl=0.77,
        prandtl_t=0.90,
        sutherland_mu0=1.37e-5,
        sutherland_T0=273.15,
        sutherland_S=222.0,
        molecular_diameter=4.0e-10,
        solar_flux=586.0,
        radiation_sink_temp=float(temperature),
        composition="95.3% CO2, 2.7% N2, 1.6% Ar",
    )


def mars_altitude(altitude_m: float) -> Environment:
    """Approximate Martian atmosphere profile (NASA Mars-GRAM reference scale)."""
    if altitude_m < 0.0:
        raise ValueError("altitude_m must be >= 0")
    r_mars = 3_389_500.0
    g_local = 3.72076 * (r_mars / (r_mars + altitude_m)) ** 2
    if altitude_m <= 7000.0:
        t = 242.15 - 0.000998 * altitude_m
    else:
        t = max(130.0, 249.75 - 0.00222 * altitude_m)
    p = 699.0 * math.exp(-0.00009 * altitude_m)
    return Environment(
        name=f"mars_alt_{int(round(altitude_m))}m",
        phase="vacuum" if p < 1e-5 else "gas",
        gravity=g_local,
        pressure=p,
        temperature=t,
        gas_gamma=1.29,
        gas_R=188.92,
        prandtl=0.77,
        prandtl_t=0.90,
        sutherland_mu0=1.37e-5,
        sutherland_T0=273.15,
        sutherland_S=222.0,
        molecular_diameter=4.0e-10,
        solar_flux=586.0,
        radiation_sink_temp=2.725 if altitude_m > 30000.0 else t,
        composition="95.3% CO2, 2.7% N2, 1.6% Ar",
    )


def moon_surface(sunlit: bool = True) -> Environment:
    """Lunar surface exosphere / ultra-high vacuum (sunlit lunar day or night)."""
    t_surf = 390.0 if sunlit else 100.0
    return Environment(
        name="moon_surface_day" if sunlit else "moon_surface_night",
        phase="vacuum",
        gravity=1.625,
        pressure=3.0e-10,
        temperature=t_surf,
        gas_gamma=1.66,
        gas_R=2077.0,
        prandtl=0.67,
        molecular_diameter=2.6e-10,
        solar_flux=1361.0 if sunlit else 0.0,
        radiation_sink_temp=2.725,
        composition="Ultra-high vacuum lunar exosphere (Ar/He/Ne trace)",
    )


def deep_space_vacuum(solar_flux: float = 1361.0, sink_temp: float = 2.725) -> Environment:
    """Microgravity deep-space vacuum (1 AU solar irradiance default)."""
    return Environment(
        name="deep_space_vacuum",
        phase="vacuum",
        gravity=0.0,
        pressure=1.0e-12,
        temperature=max(float(sink_temp), 2.725),
        gas_gamma=1.66,
        gas_R=2077.0,
        prandtl=0.67,
        molecular_diameter=2.6e-10,
        solar_flux=float(solar_flux),
        radiation_sink_temp=float(sink_temp),
        composition="Interplanetary vacuum",
    )


def titan_surface() -> Environment:
    """Saturn's moon Titan surface (dense cryogenic N2/CH4 atmosphere — Dragonfly regime)."""
    return Environment(
        name="titan_surface",
        phase="gas",
        gravity=1.352,
        pressure=146700.0,
        temperature=93.7,
        gas_gamma=1.4,
        gas_R=290.0,
        prandtl=0.75,
        prandtl_t=0.90,
        sutherland_mu0=1.66e-5,
        sutherland_T0=273.15,
        sutherland_S=107.0,
        molecular_diameter=3.7e-10,
        solar_flux=15.0,
        radiation_sink_temp=93.7,
        composition="94.2% N2, 5.65% CH4, 0.1% H2",
    )


def water(temperature: float = 293.15, depth_m: float = 0.0, salinity_ppt: float = 0.0) -> Environment:
    """Liquid water (freshwater or seawater) using Vogel viscosity and hydrostatic pressure."""
    if temperature < 273.15 or temperature > 373.15:
        raise ValueError("Liquid water preset requires 273.15 <= temperature <= 373.15 K")
    if depth_m < 0.0 or salinity_ppt < 0.0:
        raise ValueError("depth_m >= 0 and salinity_ppt >= 0 are required")
    tc = temperature - 273.15
    rho = 999.84 - 0.068 * tc - 0.0046 * (tc ** 2) + 0.78 * salinity_ppt
    mu = 2.414e-5 * (10.0 ** (247.8 / (temperature - 140.0))) * (1.0 + 0.0018 * salinity_ppt)
    c_sound = 1402.4 + 5.037 * tc - 0.058 * (tc ** 2) + 1.34 * salinity_ppt + 0.016 * depth_m
    p = 101325.0 + rho * 9.80665 * depth_m
    return Environment(
        name="seawater" if salinity_ppt > 0.0 else "freshwater",
        phase="liquid",
        gravity=9.80665,
        pressure=p,
        temperature=float(temperature),
        prandtl=7.0 * (293.15 / temperature) ** 2,
        liquid_density=rho,
        liquid_viscosity=mu,
        liquid_sound_speed=c_sound,
        solar_flux=0.0 if depth_m > 20.0 else 1000.0 * math.exp(-0.15 * depth_m),
        radiation_sink_temp=float(temperature),
        composition=f"H2O (salinity {salinity_ppt:.1f} ppt)",
    )


# ---------------------------------------------------------------------------
# Regime-aware multi-physics GPU solver router
# ---------------------------------------------------------------------------

def recommend_solvers(
    env: Environment,
    domains: Iterable[str],
    *,
    length_m: float = 1.0,
    speed_m_s: float = 0.0,
    gpu_vendor: str = "any",
) -> dict:
    """Recommend GPU-first solvers (both integrated today and target OSS extensions) for an environment.

    `domains` entries can include: "aero", "fluid", "thermal", "structural",
    "impact", "granular", "robotics", "em", "plasma", "circuit", "fsi", "cht".
    `gpu_vendor` can be "any", "nvidia", "amd", "intel", or "apple".
    """
    vendor = gpu_vendor.strip().lower()
    if vendor not in ("any", "nvidia", "amd", "intel", "apple"):
        raise ValueError(f"Unknown gpu_vendor {gpu_vendor!r}")

    regime = env.assess_regime(length_m=length_m, speed_m_s=speed_m_s)
    domain_list = [d.strip().lower() for d in domains]
    recs: dict[str, dict] = {}
    nvidia_ok = vendor in ("any", "nvidia")

    for dom in domain_list:
        if dom in ("aero", "fluid"):
            if not regime.continuum_valid:
                recs[dom] = {
                    "available_now": [],
                    "recommended_oss": [
                        "SPARTA DSMC (Kokkos GPU: CUDA/HIP, GPL-2.0) — particle rarefied gas & vacuum plumes"
                    ],
                    "notes": "Continuum CFD disabled automatically because Kn >= 0.01 or vacuum.",
                }
            elif regime.compressibility_regime in ("transonic", "supersonic", "hypersonic"):
                avail = [
                    "ovrans (OpenCL FP64 GPU, 3D compressible RANS with env gamma/Pr/Sutherland)",
                    "ovflow (Rust/wgpu Vulkan/Metal/DX12 GPU, 2D compressible RANS/Euler)",
                    "ovpyfr (PyFR CUDA/HIP/OpenCL/Metal GPU, high-order compressible LES/Euler)",
                ]
                oss = ["JAX-Fluids (JAX GPU differentiable compressible CFD, GPL-3.0)"]
                if regime.compressibility_regime == "hypersonic":
                    oss.append("PeleC (AMReX CUDA/HIP/SYCL GPU reacting hypersonic CFD)")
                    oss.append("SPARTA DSMC (Kokkos GPU, GPL-2.0) for shock-layer / wake rarefaction")
                recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": f"{regime.compressibility_regime} continuum gas"}
            else:
                avail = [
                    "ovair (Rust/wgpu Vulkan/Metal/DX12 GPU, D3Q27 cumulant LBM wakes/bluff bodies)",
                    "ovpyfr (PyFR CUDA/HIP/OpenCL/Metal GPU, high-order incompressible/compressible)",
                ]
                if nvidia_ok:
                    avail.insert(0, "ovfoam (FoamWin CUDA/AmgX GPU, 3D turbulent RANS/DES)")
                    avail.append("ovxlb (Autodesk XLB NVIDIA Warp CUDA GPU, D3Q27 KBC LBM)")
                if env.phase == "gas":
                    avail.append("ovflow (Rust/wgpu GPU, 2D low-Mach perturbation RANS for airfoils)")
                    avail.append("ovaero (fast inviscid VLM + ASME V&V 20 GCI check)")
                oss = [
                    "OpenLB / waLBerla (CUDA + AMD HIP GPU LBM, GPL-2.0/3.0)",
                    "NekRS (OCCA CUDA/HIP/DPC++ GPU spectral-element CFD, BSD-3-Clause)",
                ]
                recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": f"{regime.compressibility_regime} continuum ({env.phase})"}

        elif dom == "thermal":
            if env.phase == "vacuum" or env.pressure < 1e-5:
                recs[dom] = {
                    "available_now": [
                        "ovfem (Rust/wgpu GPU 3D solid conduction + thermo-elasticity; add radiation BC)"
                    ],
                    "recommended_oss": [
                        "Elmer FEM (GPL-2.0/LGPL-2.1) — verified enclosure & space radiation view factors",
                        "MFEM + libCEED / OptiX-or-Vulkan ray-traced view factors (BSD-3-Clause)",
                    ],
                    "notes": f"Vacuum thermal regime: convection = 0; solar_flux={env.solar_flux:.0f} W/m^2, T_sink={env.radiation_sink_temp:.2f} K.",
                }
            else:
                avail = ["ovfem (Rust/wgpu GPU 3D conduction, transient thermal & thermo-elasticity)"]
                if nvidia_ok:
                    avail.append("ovfoam (FoamWin GPU conjugate heat transfer / convection)")
                recs[dom] = {
                    "available_now": avail,
                    "recommended_oss": [
                        "preCICE (LGPL-3.0) coupling OpenFOAM/NekRS/ovrans fluid thermal loads to ovfem/MFEM solids",
                        "Elmer FEM (GPL-2.0/LGPL-2.1) for combined conduction + convection + radiation",
                    ],
                    "notes": f"Continuum thermal regime ({env.phase}, Pr={env.prandtl:.2f}).",
                }

        elif dom in ("structural", "impact"):
            avail = ["ovfem (Rust/wgpu GPU linear elasticity, modal, buckling, thermo-elastic)"]
            oss = [
                "MFEM + libCEED + LLNL Serac (BSD-3-Clause, CUDA/HIP/SYCL GPU nonlinear solid/contact FEA)",
                "FEniCSx / DOLFINx (LGPL-3.0, composable PDE/structural FEM)",
            ]
            if dom == "impact":
                oss.append("Genesis World (Apache-2.0, Quadrants CUDA/ROCm/Metal/Vulkan FEM/IPC/MPM)")
                if nvidia_ok:
                    oss.append("Newton (Apache-2.0, NVIDIA Warp CUDA implicit MPM / VBD / FEM)")
            recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": f"g={env.gravity:.3f} m/s^2"}

        elif dom == "granular":
            avail = ["string / ovgrains (NVIDIA Warp GPU MPM granular/powder/liquid)"] if nvidia_ok else []
            oss = [
                "Project Chrono DEM-Engine (BSD-3-Clause, dual-GPU NVIDIA CUDA + AMD ROCm, validated lunar LHS-1 & Martian MGS-1 regolith)",
                "Genesis World (Apache-2.0, Quadrants CUDA/ROCm/Metal/Vulkan MPM/SPH/rigid)",
            ]
            if nvidia_ok:
                oss.append("Newton (Apache-2.0, NVIDIA Warp CUDA implicit MPM)")
            recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": f"Gravity g={env.gravity:.3f} m/s^2"}

        elif dom == "robotics":
            avail = ["string / MuJoCo (articulated robots, contact, cloth, tactile, audio)"]
            oss = [
                "Genesis World (Apache-2.0, Quadrants CUDA/ROCm/Metal/Vulkan unified rigid+soft+fluid+IPC)",
            ]
            if nvidia_ok:
                oss.insert(0, "Newton + MuJoCo Warp (Apache-2.0, NVIDIA Warp CUDA high-throughput robotics + Kamino/VBD/cloth)")
            recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": f"g={env.gravity:.3f} m/s^2"}

        elif dom in ("em", "plasma"):
            avail = [
                "ovem (Rust/wgpu Vulkan/Metal/DX12 GPU Biot-Savart coils & 3D FDTD waves)",
                "ovmag (NGSolve nonlinear B-H magnetostatics & electrostatics)",
            ]
            oss = [
                "AWS Palace (Apache-2.0, MFEM+libCEED CUDA/HIP GPU 3D full-wave eigenmode/driven/transient EM)",
                "WarpX (BSD-3-Clause-LBNL, AMReX CUDA/HIP/SYCL GPU electromagnetic PIC & space plasma/ion thrusters)",
                "openEMS (GPL-3.0 EC-FDTD antennas & PCB RF)",
            ]
            recs[dom] = {"available_now": avail, "recommended_oss": oss, "notes": "Vacuum/dielectric EM independent of gas continuum."}

        elif dom == "circuit":
            recs[dom] = {
                "available_now": ["kelvin (KiCad 10 + ngspice schematic, PCB layout, DRC, SPICE)"],
                "recommended_oss": ["Xyce (GPL-3.0, Sandia parallel large-scale SPICE / mixed-signal circuit simulator)"],
                "notes": f"Ambient/board thermal coupling T={env.temperature:.1f} K",
            }

        elif dom in ("fsi", "cht"):
            oss = ["preCICE (LGPL-3.0, TUM/Stuttgart partitioned surface/volume coupling with quasi-Newton IQN-ILS)"]
            if not regime.continuum_valid:
                oss.append("DSMC-preCICE workflow (SPARTA Kokkos GPU <-> structural/thermal FEM via preCICE)")
            recs[dom] = {
                "available_now": ["ovpipeline (OpenVertical workflow orchestration)"],
                "recommended_oss": oss,
                "notes": f"Coupled {dom.upper()} in {env.name} ({regime.knudsen_regime})",
            }
        else:
            raise ValueError(f"Unknown physics domain {dom!r}")

    return {
        "environment": env.to_dict(),
        "regime": regime.to_dict(),
        "gpu_vendor": vendor,
        "recommendations": recs,
    }
