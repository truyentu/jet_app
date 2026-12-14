"""Verified Subsystem 01 Physics Solver: 0D Real-Gas Brayton Cycle (NASA-7),
Off-Design Component Matching, 1D Lumped-Capacitance CHT Network & Similarity Laws.

Implements EQ-01-01 through EQ-01-20 from `docs/software_specs/schemas/01_cycle_thermo_cht.yaml`
directly verified against original local PDF sources (#004, #007, #040, #085, #086, #087, #088, #089)
while keeping read-only JE-180 modules (`cycle/`, `aero1d/`, ...) and `papers/` 100% untouched.

All quantities strictly in SI units (K, Pa, J/kg, J/(kg*K), W, kg/s, m, m/s).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .maps import CompressorMapProtocol, TurbineMapProtocol
from cycle.off_design import _solve_2d_newton, _turbine_eff_off_design, _turbine_flow_factor
from cycle.thermo import (
    DRY_AIR_MOLE_FRAC,
    FAR_STOICH,
    G0,
    M_AIR,
    MOLAR_MASS,
    NASA7,
    P_STD,
    R_UNIVERSAL,
    T_REF,
    T_STD,
    sutherland_viscosity,
)

# ---------------------------------------------------------------------------
# EQ-01-02: Multi-Fuel Stoichiometry Table (Jet-A exact bit-for-bit with cycle/thermo.py)
# ---------------------------------------------------------------------------
# Format: fuel_type -> (C_atoms, H_atoms) for CnHm surrogate
FUEL_FORMULAS: Mapping[str, Tuple[float, float]] = {
    "Jet-A": (12.0, 23.0),
    "Jet-A1": (12.0, 23.0),
    "JP-8": (12.0, 23.0),
    "JP-10": (10.0, 16.0),
    "Diesel": (12.0, 26.0),
    "SAF": (11.0, 24.0),
}

_SPECIES: Tuple[str, ...] = ("N2", "O2", "Ar", "CO2", "H2O")
_LOW_COEFFS: Tuple[Tuple[float, ...], ...] = tuple(NASA7[s][1] for s in _SPECIES)
_HIGH_COEFFS: Tuple[Tuple[float, ...], ...] = tuple(NASA7[s][2] for s in _SPECIES)
_SP_MOLAR_MASS: Tuple[float, ...] = tuple(MOLAR_MASS[s] for s in _SPECIES)
_Y_AIR: Tuple[float, ...] = tuple(DRY_AIR_MOLE_FRAC[s] for s in _SPECIES)
_H_REF_MOLAR: Tuple[float, ...] = tuple(
    R_UNIVERSAL
    * T_REF
    * (
        c[0]
        + c[1] * T_REF * 0.5
        + c[2] * (T_REF ** 2) / 3.0
        + c[3] * (T_REF ** 3) * 0.25
        + c[4] * (T_REF ** 4) * 0.2
        + c[5] / T_REF
    )
    for c in _LOW_COEFFS
)

T_NASA_MIN = 200.0
T_COLD_FLOOR = 190.0
T_NASA_MAX = 3400.0

# Precomputed mixture tuple: (R_mix, low_7, high_7, h_ref_J_kg, cp_200, h_200, s0_200)
# Tuple layout: (R_mix, low_7, high_7, h_ref, cp_200, h_200, s0_200, h_lo_190, h_hi_3400, s0_lo_190, s0_hi_3400)
MixCoeffs = Tuple[float, Tuple[float, ...], Tuple[float, ...], float, float, float, float, float, float, float, float]


def fuel_stoich_far(fuel_type: str = "Jet-A") -> float:
    """Return stoichiometric fuel-to-air mass ratio for selected aviation/alternative fuel."""
    c_atoms, h_atoms = FUEL_FORMULAS.get(fuel_type, FUEL_FORMULAS["Jet-A"])
    m_fuel = c_atoms * 0.012011 + h_atoms * 0.00100794
    o2_stoich = c_atoms + 0.25 * h_atoms
    n_air_stoich = o2_stoich / DRY_AIR_MOLE_FRAC["O2"]
    return m_fuel / (n_air_stoich * M_AIR)


def build_real_gas_mix(far: float = 0.0, fuel_type: str = "Jet-A") -> MixCoeffs:
    """Build exact NASA-7 real-gas mixture coefficients with C1 continuation below 200 K (EQ-01-02)."""
    far_st = FAR_STOICH if fuel_type in ("Jet-A", "Jet-A1", "JP-8") else fuel_stoich_far(fuel_type)
    if far < 0.0:
        raise ValueError(f"Fuel-air ratio must be >= 0, got {far}")
    if far > far_st * 0.999:
        raise ValueError(
            f"Fuel-air ratio {far:.5f} exceeds lean complete-combustion limit ({far_st:.5f}) for {fuel_type}"
        )
    if far == 0.0:
        y0, y1, y2, y3, y4 = _Y_AIR
        m_mix = M_AIR
    else:
        c_atoms, h_atoms = FUEL_FORMULAS.get(fuel_type, FUEL_FORMULAS["Jet-A"])
        m_fuel = c_atoms * 0.012011 + h_atoms * 0.00100794
        o2_stoich = c_atoms + 0.25 * h_atoms
        nf = (far * M_AIR) / m_fuel
        n0 = _Y_AIR[0]
        n1 = _Y_AIR[1] - nf * o2_stoich
        n2 = _Y_AIR[2]
        n3 = _Y_AIR[3] + nf * c_atoms
        n4 = nf * (0.5 * h_atoms)
        inv_nt = 1.0 / (n0 + n1 + n2 + n3 + n4)
        y0, y1, y2, y3, y4 = n0 * inv_nt, n1 * inv_nt, n2 * inv_nt, n3 * inv_nt, n4 * inv_nt
        m_mix = (
            y0 * _SP_MOLAR_MASS[0]
            + y1 * _SP_MOLAR_MASS[1]
            + y2 * _SP_MOLAR_MASS[2]
            + y3 * _SP_MOLAR_MASS[3]
            + y4 * _SP_MOLAR_MASS[4]
        )

    r_mix = R_UNIVERSAL / m_mix
    l0, l1, l2, l3, l4 = _LOW_COEFFS
    h0, h1, h2, h3, h4 = _HIGH_COEFFS
    low = (
        y0 * l0[0] + y1 * l1[0] + y2 * l2[0] + y3 * l3[0] + y4 * l4[0],
        y0 * l0[1] + y1 * l1[1] + y2 * l2[1] + y3 * l3[1] + y4 * l4[1],
        y0 * l0[2] + y1 * l1[2] + y2 * l2[2] + y3 * l3[2] + y4 * l4[2],
        y0 * l0[3] + y1 * l1[3] + y2 * l2[3] + y3 * l3[3] + y4 * l4[3],
        y0 * l0[4] + y1 * l1[4] + y2 * l2[4] + y3 * l3[4] + y4 * l4[4],
        y0 * l0[5] + y1 * l1[5] + y2 * l2[5] + y3 * l3[5] + y4 * l4[5],
        y0 * l0[6] + y1 * l1[6] + y2 * l2[6] + y3 * l3[6] + y4 * l4[6],
    )
    high = (
        y0 * h0[0] + y1 * h1[0] + y2 * h2[0] + y3 * h3[0] + y4 * h4[0],
        y0 * h0[1] + y1 * h1[1] + y2 * h2[1] + y3 * h3[1] + y4 * h4[1],
        y0 * h0[2] + y1 * h1[2] + y2 * h2[2] + y3 * h3[2] + y4 * h4[2],
        y0 * h0[3] + y1 * h1[3] + y2 * h2[3] + y3 * h3[3] + y4 * h4[3],
        y0 * h0[4] + y1 * h1[4] + y2 * h2[4] + y3 * h3[4] + y4 * h4[4],
        y0 * h0[5] + y1 * h1[5] + y2 * h2[5] + y3 * h3[5] + y4 * h4[5],
        y0 * h0[6] + y1 * h1[6] + y2 * h2[6] + y3 * h3[6] + y4 * h4[6],
    )
    h_ref = (
        y0 * _H_REF_MOLAR[0]
        + y1 * _H_REF_MOLAR[1]
        + y2 * _H_REF_MOLAR[2]
        + y3 * _H_REF_MOLAR[3]
        + y4 * _H_REF_MOLAR[4]
    ) / m_mix

    # Anchor C1 frozen continuation values at T = 200.0 K for Cold-Day 190..200 K guard (EQ-01-02)
    T = T_NASA_MIN
    a1, a2, a3, a4, a5, a6, a7 = low
    cp_200 = r_mix * (a1 + T * (a2 + T * (a3 + T * (a4 + T * a5))))
    h_200 = r_mix * (T * (a1 + T * (a2 * 0.5 + T * (a3 / 3.0 + T * (a4 * 0.25 + T * (a5 * 0.2))))) + a6) - h_ref
    s0_200 = r_mix * (a1 * math.log(T) + T * (a2 + T * (a3 * 0.5 + T * (a4 / 3.0 + T * (a5 * 0.25)))) + a7)
    # Pre-cache domain boundary enthalpies & entropies so Newton loops avoid redundant calls
    h_lo_190 = h_200 + cp_200 * (T_COLD_FLOOR - T_NASA_MIN)
    s0_lo_190 = s0_200 + cp_200 * math.log(T_COLD_FLOOR / T_NASA_MIN)
    Th = T_NASA_MAX
    b1, b2, b3, b4, b5, b6, b7 = high
    h_hi_3400 = r_mix * (Th * (b1 + Th * (b2 * 0.5 + Th * (b3 / 3.0 + Th * (b4 * 0.25 + Th * (b5 * 0.2))))) + b6) - h_ref
    s0_hi_3400 = r_mix * (b1 * math.log(Th) + Th * (b2 + Th * (b3 * 0.5 + Th * (b4 / 3.0 + Th * (b5 * 0.25)))) + b7)
    return (r_mix, low, high, h_ref, cp_200, h_200, s0_200, h_lo_190, h_hi_3400, s0_lo_190, s0_hi_3400)


DRY_AIR_MIX: MixCoeffs = build_real_gas_mix(0.0, "Jet-A")
R_AIR: float = DRY_AIR_MIX[0]


def mix_cp(mix: MixCoeffs, T: float) -> float:
    """Specific heat cp(T) [J/(kg*K)] with EQ-01-02 frozen continuation for 190 <= T < 200 K."""
    if T < T_COLD_FLOOR - 1e-6 or T > T_NASA_MAX + 1e-6:
        raise ValueError(f"Temperature T={T:.3f} K outside supported real-gas domain [190, 3400] K")
    if T < T_NASA_MIN:
        return mix[4]
    a1, a2, a3, a4, a5, _, _ = mix[1] if T <= 1000.0 else mix[2]
    return mix[0] * (a1 + T * (a2 + T * (a3 + T * (a4 + T * a5))))


def mix_gamma(mix: MixCoeffs, T: float) -> float:
    """Specific heat ratio gamma(T) = cp(T) / (cp(T) - R)."""
    cp = mix_cp(mix, T)
    return cp / (cp - mix[0])


def mix_h(mix: MixCoeffs, T: float) -> float:
    """Specific sensible enthalpy h(T) [J/kg] ref T_REF=298.15 K with 190..200 K C1 continuation."""
    if T < T_COLD_FLOOR - 1e-6 or T > T_NASA_MAX + 1e-6:
        raise ValueError(f"Temperature T={T:.3f} K outside supported real-gas domain [190, 3400] K")
    if T < T_NASA_MIN:
        return mix[5] + mix[4] * (T - T_NASA_MIN)
    a1, a2, a3, a4, a5, a6, _ = mix[1] if T <= 1000.0 else mix[2]
    return mix[0] * (T * (a1 + T * (a2 * 0.5 + T * (a3 / 3.0 + T * (a4 * 0.25 + T * (a5 * 0.2))))) + a6) - mix[3]


def mix_s0(mix: MixCoeffs, T: float) -> float:
    """Standard-state specific entropy s0(T) [J/(kg*K)] with 190..200 K C1 continuation."""
    if T < T_COLD_FLOOR - 1e-6 or T > T_NASA_MAX + 1e-6:
        raise ValueError(f"Temperature T={T:.3f} K outside supported real-gas domain [190, 3400] K")
    if T < T_NASA_MIN:
        return mix[6] + mix[4] * math.log(T / T_NASA_MIN)
    a1, a2, a3, a4, a5, _, a7 = mix[1] if T <= 1000.0 else mix[2]
    return mix[0] * (a1 * math.log(T) + T * (a2 + T * (a3 * 0.5 + T * (a4 / 3.0 + T * (a5 * 0.25)))) + a7)


def mix_speed_of_sound(mix: MixCoeffs, T: float) -> float:
    """Real-gas speed of sound a(T) = sqrt(gamma(T) * R * T) [m/s]."""
    return math.sqrt(mix_gamma(mix, T) * mix[0] * T)


def mix_T_from_h(mix: MixCoeffs, h_target: float, T_guess: float = 800.0) -> float:
    """Invert h(T) = h_target via inlined Newton-Raphson across [190, 3400] K to < 1e-9 K."""
    if h_target < mix[7] or h_target > mix[8]:
        raise ValueError(f"mix_T_from_h target enthalpy h={h_target:.2f} J/kg outside [190, 3400] K domain")
    if h_target <= mix[5]:
        return max(T_COLD_FLOOR, T_NASA_MIN + (h_target - mix[5]) / mix[4])
    r_mix = mix[0]
    low = mix[1]
    high = mix[2]
    h_ref = mix[3]
    cp_200 = mix[4]
    h_200 = mix[5]
    T = T_COLD_FLOOR if T_guess < T_COLD_FLOOR else (3200.0 if T_guess > 3200.0 else T_guess)
    for _ in range(40):
        if T < T_NASA_MIN:
            err = (h_200 + cp_200 * (T - T_NASA_MIN)) - h_target
            if -1e-7 < err < 1e-7:
                return T
            dT = err / cp_200
        else:
            a1, a2, a3, a4, a5, a6, _ = low if T <= 1000.0 else high
            h_val = r_mix * (T * (a1 + T * (a2 * 0.5 + T * (a3 / 3.0 + T * (a4 * 0.25 + T * (a5 * 0.2))))) + a6) - h_ref
            err = h_val - h_target
            if -1e-7 < err < 1e-7:
                return T
            cp_val = r_mix * (a1 + T * (a2 + T * (a3 + T * (a4 + T * a5))))
            dT = err / cp_val
        T_new = T - dT
        T = T_COLD_FLOOR if T_new < T_COLD_FLOOR else (T_NASA_MAX if T_new > T_NASA_MAX else T_new)
        if -1e-9 < dT < 1e-9:
            return T
    raise ValueError(f"mix_T_from_h did not converge for h={h_target}")


def mix_T_isentropic(mix: MixCoeffs, T1: float, P_ratio: float, s0_1: Optional[float] = None) -> float:
    """Exact real-gas isentropic temperature T2 solving s0(T2) - s0(T1) = R * ln(P2/P1)."""
    if P_ratio <= 0.0:
        raise ValueError(f"mix_T_isentropic requires P_ratio > 0, got {P_ratio}")
    r_mix = mix[0]
    s0_t1 = mix_s0(mix, T1) if s0_1 is None else s0_1
    s0_target = s0_t1 + r_mix * math.log(P_ratio)
    if s0_target < mix[9] or s0_target > mix[10]:
        raise ValueError(f"mix_T_isentropic entropy target outside [190, 3400] K domain (T1={T1}, PR={P_ratio})")
    if s0_target <= mix[6]:
        return max(T_COLD_FLOOR, T_NASA_MIN * math.exp((s0_target - mix[6]) / mix[4]))
    g1 = mix_gamma(mix, T1)
    T_init = T1 * (P_ratio ** ((g1 - 1.0) / g1))
    T = T_COLD_FLOOR if T_init < T_COLD_FLOOR else (3200.0 if T_init > 3200.0 else T_init)
    low = mix[1]
    high = mix[2]
    cp_200 = mix[4]
    s0_200 = mix[6]
    _log = math.log
    for _ in range(40):
        if T < T_NASA_MIN:
            err = (s0_200 + cp_200 * _log(T / T_NASA_MIN)) - s0_target
            if -1e-10 < err < 1e-10:
                return T
            dT = err * T / cp_200
        else:
            a1, a2, a3, a4, a5, _, a7 = low if T <= 1000.0 else high
            s0_val = r_mix * (a1 * _log(T) + T * (a2 + T * (a3 * 0.5 + T * (a4 / 3.0 + T * (a5 * 0.25)))) + a7)
            err = s0_val - s0_target
            if -1e-10 < err < 1e-10:
                return T
            cp_val = r_mix * (a1 + T * (a2 + T * (a3 + T * (a4 + T * a5))))
            dT = err * T / cp_val
        T_new = T - dT
        T = T_COLD_FLOOR if T_new < T_COLD_FLOOR else (T_NASA_MAX if T_new > T_NASA_MAX else T_new)
        if -1e-9 < dT < 1e-9:
            return T
    raise ValueError(f"mix_T_isentropic did not converge for T1={T1}, PR={P_ratio}")


def mix_P_ratio_isentropic(mix: MixCoeffs, T1: float, T2: float, s0_1: Optional[float] = None) -> float:
    """Exact real-gas isentropic pressure ratio P2/P1 = exp((s0(T2) - s0(T1)) / R)."""
    s0_t1 = mix_s0(mix, T1) if s0_1 is None else s0_1
    return math.exp((mix_s0(mix, T2) - s0_t1) / mix[0])


def mix_stagnation_from_static(
    T_s: float, P_s: float, mach: float, mix: MixCoeffs = DRY_AIR_MIX
) -> Tuple[float, float, float]:
    """EQ-01-03: Real-gas stagnation (Tt, Pt_ideal, V) from static (Ts, Ps, M0) supporting [190, 3400] K."""
    if mach <= 0.0:
        return T_s, P_s, 0.0
    a = mix_speed_of_sound(mix, T_s)
    V = mach * a
    h_t = mix_h(mix, T_s) + 0.5 * V * V
    T_t = mix_T_from_h(mix, h_t, T_guess=T_s * (1.0 + 0.2 * mach * mach))
    P_t = P_s * mix_P_ratio_isentropic(mix, T_s, T_t)
    return T_t, P_t, V


def mix_sonic_throat_state(
    mix: MixCoeffs,
    T_t: float,
    P_t: float,
    h_t: float,
    nozzle_eff: float,
) -> Tuple[float, float, float, float]:
    """EQ-01-11: Exact real-gas sonic (M=1) nozzle throat state (T_star, P_crit, V_star, NPR_crit)."""
    if nozzle_eff <= 0.0:
        raise ValueError(f"nozzle_eff must be positive, got {nozzle_eff}")
    r_mix = mix[0]
    g0 = mix_gamma(mix, T_t)
    T_s = max(T_COLD_FLOOR, T_t * (2.0 / (g0 + 1.0)))

    for _ in range(40):
        g = mix_gamma(mix, T_s)
        f_val = (h_t - mix_h(mix, T_s)) - 0.5 * g * r_mix * T_s
        if abs(f_val) < 1e-6:
            break
        eps = 1e-4
        T_sp = min(T_t - 1e-4, T_s + eps)
        g_p = mix_gamma(mix, T_sp)
        f_p = (h_t - mix_h(mix, T_sp)) - 0.5 * g_p * r_mix * T_sp
        denom = f_p - f_val
        if abs(denom) < 1e-14:
            break
        dT = f_val * (T_sp - T_s) / denom
        T_s = max(T_COLD_FLOOR, min(T_t - 0.5, T_s - dT))
        if abs(dT) < 1e-9:
            break

    h_s = mix_h(mix, T_s)
    V_star = math.sqrt(max(0.0, 2.0 * (h_t - h_s)))
    h_ss = h_t - (h_t - h_s) / nozzle_eff
    T_ss = mix_T_from_h(mix, h_ss, T_guess=T_s)
    P_crit = P_t * mix_P_ratio_isentropic(mix, T_t, T_ss)
    return T_s, P_crit, V_star, P_t / P_crit


def solve_combustor_far_real_gas(
    h3: float,
    T_t3: float,
    T_t4: float,
    eff_lhv: float,
    fuel_type: str = "Jet-A",
) -> Tuple[float, MixCoeffs, float]:
    """EQ-01-08: Exact real-gas combustor energy balance for FAR (eta_b strictly in numerator)."""
    if T_t4 <= T_t3:
        raise ValueError(f"T_t4 ({T_t4:.2f} K) must exceed T_t3 ({T_t3:.2f} K)")
    far_st = FAR_STOICH if fuel_type in ("Jet-A", "Jet-A1", "JP-8") else fuel_stoich_far(fuel_type)
    h4_init = mix_h(build_real_gas_mix(0.018, fuel_type), T_t4)
    f = (h4_init - h3) / max(1.0, eff_lhv - h4_init)
    f = max(1e-6, min(far_st * 0.95, f))
    for _ in range(30):
        mix = build_real_gas_mix(f, fuel_type)
        h4 = mix_h(mix, T_t4)
        f_new = (h4 - h3) / (eff_lhv - h4)
        if f_new <= 0.0 or f_new >= far_st * 0.99:
            raise ValueError(f"Unphysical combustor FAR={f_new:.5f} at T_t4={T_t4:.1f} K")
        if abs(f_new - f) < 1e-12:
            mix_f = build_real_gas_mix(f_new, fuel_type)
            return f_new, mix_f, mix_h(mix_f, T_t4)
        f = f_new
    raise ValueError("Combustor FAR solver did not converge")


# ---------------------------------------------------------------------------
# EQ-01-01 & EQ-01-04: ISA 1975 Atmosphere with Hot/Cold Day Offset & NASA RNI
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class AtmosphereOffsetState:
    altitude_m: float
    delta_T_isa_K: float
    T_isa_K: float
    T_K: float
    P_Pa: float
    rho_kg_m3: float
    a_m_s: float
    mu_Pa_s: float


def isa_atmosphere_with_offset(altitude_m: float, delta_T_isa_K: float = 0.0) -> AtmosphereOffsetState:
    """EQ-01-01: ISA 1975 atmosphere with Hot/Cold-Day offset and 190 K MIL-STD-210C cold floor."""
    if altitude_m < -500.0 or altitude_m > 20000.0:
        raise ValueError(f"Altitude {altitude_m} m outside supported range [-500, 20000] m")
    lapse = 0.0065  # K/m troposphere lapse rate
    if altitude_m <= 11000.0:
        T_isa = T_STD - lapse * altitude_m
        P = P_STD * ((T_isa / T_STD) ** (G0 / (R_AIR * lapse)))
    else:
        T_11 = T_STD - lapse * 11000.0
        P_11 = P_STD * ((T_11 / T_STD) ** (G0 / (R_AIR * lapse)))
        T_isa = T_11
        P = P_11 * math.exp(-G0 * (altitude_m - 11000.0) / (R_AIR * T_11))
    T = max(T_COLD_FLOOR, T_isa + delta_T_isa_K)
    rho = P / (R_AIR * T)
    a = mix_speed_of_sound(DRY_AIR_MIX, T)
    mu = sutherland_viscosity(T)
    return AtmosphereOffsetState(
        altitude_m=altitude_m,
        delta_T_isa_K=delta_T_isa_K,
        T_isa_K=T_isa,
        T_K=T,
        P_Pa=P,
        rho_kg_m3=rho,
        a_m_s=a,
        mu_Pa_s=mu,
    )


def compute_inlet_rni(Tt2_K: float, Pt2_Pa: float) -> float:
    """EQ-01-04: NASA TM-X-3463 (#040 Table III p.20) Inlet Reynolds Number Index."""
    delta_2 = Pt2_Pa / P_STD
    theta_2 = Tt2_K / T_STD
    phi_2 = sutherland_viscosity(Tt2_K) / sutherland_viscosity(T_STD)
    return delta_2 / (phi_2 * math.sqrt(theta_2))


def compute_nasa_corrected_parameters(
    *,
    Tt2_K: float,
    Pt2_Pa: float,
    N_rpm: float,
    mdot_air_kg_s: float,
    F_net_N: float,
    mdot_fuel_kg_s: float,
    tsfc_kg_N_h: float,
) -> Dict[str, float]:
    """EQ-01-14: NASA TM-X-3463 Table II (#040 p.20) exact standard corrected parameters.

    Strictly avoids print typos in #089 Eq.(5) Wf*sqrt(delta)/theta and Eq.(6) TSFC/theta.
    """
    theta_2 = Tt2_K / T_STD
    delta_2 = Pt2_Pa / P_STD
    sq_th = math.sqrt(theta_2)
    return {
        "theta_2": theta_2,
        "delta_2": delta_2,
        "N_corr_rpm": N_rpm / sq_th,
        "mdot_corr_kg_s": mdot_air_kg_s * sq_th / delta_2,
        "F_corr_N": F_net_N / delta_2,
        "Wf_corr_kg_s": mdot_fuel_kg_s / (delta_2 * sq_th),
        "TSFC_corr_kg_N_h": tsfc_kg_N_h / sq_th,
    }


def scale_off_design_bleed_orifice(
    mdot_bleed_des: float,
    rho3_des: float,
    Pt3_des: float,
    P_sink_des: float,
    rho3: float,
    Pt3: float,
    P_sink: float,
) -> float:
    """EQ-01-07 optional off-design orifice bleed scaling (#089 p.15-16)."""
    dp_des = max(1.0, Pt3_des - P_sink_des)
    dp_cur = max(0.0, Pt3 - P_sink)
    if dp_cur <= 0.0:
        return 0.0
    return mdot_bleed_des * math.sqrt((rho3 * dp_cur) / (rho3_des * dp_des))


# ---------------------------------------------------------------------------
# EQ-01-18 & EQ-01-19: 1D Lumped-Capacitance CHT Thermal Network (#087, #088)
# ---------------------------------------------------------------------------
def shaft_thermal_conductance_W_K(d_shaft_m: float, L_shaft_m: float, k_shaft_W_mK: float) -> float:
    """EQ-01-18: Exact solid shaft conductance pi*d^2*k/(4*L) [W/K] (#087 p.4 corrected '/4')."""
    if L_shaft_m <= 0.0:
        raise ValueError(f"Shaft length must be positive, got {L_shaft_m}")
    return math.pi * (d_shaft_m ** 2) * k_shaft_W_mK / (4.0 * L_shaft_m)


def cht_sieder_daast_nusselt(Re: float, Pr: float = 0.71) -> float:
    """EQ-01-19: Verstraete & Bowkett (#088 Eq.1 p.2 PNG) turbulent forced convection correlation."""
    return 0.0695 * (Pr ** (1.0 / 3.0)) * (max(100.0, Re) ** 0.8)


def verstraete_impeller_cht_scaling_W(
    D2_imp_m: float, C1_W_m: float = 2200.0, C2_W_m2: float = 80000.0
) -> float:
    """EQ-01-18: Verstraete et al. (#087 Eq.9 p.5 PNG) Q = C1*D2 + C2*D2^2 geometric CHT scaling.

    Default (C1=2200 W/m, C2=80000 W/m^2) fits #087 Table 2 Row B geo1 (10 mm: 30 W) and
    geo2 (20 mm: 76 W) identically and predicts geo3 (40 mm: 216 W vs 213 W 3D CHT).
    """
    return C1_W_m * D2_imp_m + C2_W_m2 * (D2_imp_m ** 2)


def solve_cht_thermal_network(
    *,
    D2_imp_m: float,
    mdot_air_kg_s: float,
    Tt2_K: float,
    Tt3_ad_K: float,
    Tt4_K: float,
    Tt5_ad_K: float,
    stator_thermal_break_m: float = 0.0025,
    k_shaft_W_mK: float = 16.0,
    k_stator_W_mK: float = 18.0,
) -> Dict[str, float]:
    """3-node lumped-capacitance internal CHT thermal network (EQ-01-18, EQ-01-19, #087/#088).

    Models the three physical heat-transfer paths in a single-shaft micro/small turbojet
    (combustor mounted between compressor and turbine, #088 Fig.5 & #087 Fig.4/Table 2):
      1. Shaft conduction from turbine hub to compressor hub: G_shaft = pi*d_s^2*k/(4*L_s) (~D2)
      2. Stator diffuser-to-NGV conduction attenuated by thermal-break gap (#087 Table 2:
         2 mm gap cuts diffuser heat inflow 60%: 140 -> 56 W)
      3. Turbulent cavity/rotor convection via Nu = 0.0695 * Pr^(1/3) * Re^(4/5) (#088 Eq.1)
         with Biot < 0.1 enforced via 3 axial/radial nodes per rotor.

    Returns net compressor heat inflow `Q_ht_comp_W >= 0` and net turbine heat transfer
    `Q_ht_turb_W <= 0` (negative = heat lost from turbine hot gas to rotor/housing).
    """
    D2 = max(0.010, D2_imp_m)
    s_ref = D2 / 0.020  # Scale relative to #087/#088 20 mm reference micro-turbine

    # Geometric shaft dimensions scaling with D2 (micro-turbojet layout: L_shaft ~ 1.4*D2, d_shaft ~ 0.28*D2)
    d_shaft = 0.28 * D2
    L_shaft = 1.40 * D2
    G_shaft = shaft_thermal_conductance_W_K(d_shaft, L_shaft, k_shaft_W_mK)

    # Fluid properties & Sieder-Daast forced convection (#088 Eq.1)
    T_c_avg = 0.5 * (Tt2_K + Tt3_ad_K)
    T_t_avg = 0.5 * (Tt4_K + Tt5_ad_K)
    mu_c = sutherland_viscosity(T_c_avg)
    mu_t = sutherland_viscosity(T_t_avg)
    Pr = 0.71
    cp_c = mix_cp(DRY_AIR_MIX, T_c_avg)
    k_air_c = cp_c * mu_c / Pr
    k_gas_t = 1150.0 * mu_t / Pr

    # Characteristic flowpath length & Reynolds number (A_flow ~ 0.18*D2^2)
    A_char = max(1e-6, 0.18 * (D2 ** 2))
    Re_c = max(500.0, (mdot_air_kg_s / A_char) * D2 / max(1e-9, mu_c))
    Re_t = max(500.0, (mdot_air_kg_s / A_char) * D2 / max(1e-9, mu_t))
    Nu_c = cht_sieder_daast_nusselt(Re_c, Pr)
    Nu_t = cht_sieder_daast_nusselt(Re_t, Pr)
    h_c = Nu_c * k_air_c / D2
    h_t = Nu_t * k_gas_t / D2

    # Wetted convective areas (~2.2*D2^2 per rotor + diffuser/shroud)
    A_wet_c = 2.2 * (D2 ** 2)
    A_wet_t = 2.0 * (D2 ** 2)
    G_conv_c = h_c * A_wet_c
    G_conv_t = h_t * A_wet_t

    # Stator thermal break attenuation (#087 Table 2: 2 mm gap cuts diffuser inflow 140->56 W = 0.40)
    gap_atten = 1.0 / (1.0 + 1.5 * (max(0.0, stator_thermal_break_m) / 0.002))
    G_stator_base = 0.25 * k_stator_W_mK * D2  # ~0.09 W/K at D2=20 mm, scales ~D2
    G_stator = G_stator_base * gap_atten

    # Rotor-to-rotor heat path (compressor <-> turbine across shaft & stator in series with convection)
    dT_tc = max(0.0, T_t_avg - T_c_avg)
    R_shaft_path = (1.0 / max(1e-6, G_conv_c)) + (1.0 / max(1e-6, G_shaft)) + (1.0 / max(1e-6, G_conv_t))
    Q_shaft = dT_tc / R_shaft_path

    # Stator/diffuser heat inflow from hot combustor/NGV side into compressor diffuser
    dT_stat = max(0.0, 0.85 * Tt4_K - Tt3_ad_K)
    R_stat_path = (1.0 / max(1e-6, 0.6 * G_conv_c)) + (1.0 / max(1e-6, G_stator))
    Q_stator_comp = dT_stat / R_stat_path

    # External turbine housing radiation + natural convection heat loss (#088 Fig.5: dominant in turbojet layout!)
    A_ext_t = 3.2 * (D2 ** 2)  # Turbine scroll/nozzle/shroud exterior area
    T_wall_t = 0.82 * T_t_avg + 0.18 * T_STD
    eps_metal = 0.65
    sigma_sb = 5.670374419e-8
    h_nat = 12.0 * (s_ref ** -0.25)
    Q_ext_turb = A_ext_t * (eps_metal * sigma_sb * (T_wall_t ** 4 - T_STD ** 4) + h_nat * max(0.0, T_wall_t - T_STD))
    # Limited by internal hot-gas convection conductance into turbine wall
    Q_turb_loss = min(Q_ext_turb + Q_shaft + Q_stator_comp, 0.45 * G_conv_t * max(0.0, T_t_avg - T_STD))

    Q_ht_comp_W = min(20000.0, max(0.0, Q_shaft + Q_stator_comp))
    Q_ht_turb_W = -min(35000.0, max(0.0, Q_turb_loss))

    # Effective Biot number check with 3-node thin rotor wall/blade split (L_c = V/A ~ 0.015 * D2 per #088 p.2)
    L_c_node = 0.015 * D2
    biot_comp_3node = h_c * L_c_node / max(1.0, k_shaft_W_mK)
    biot_turb_3node = h_t * L_c_node / max(1.0, k_shaft_W_mK)

    return {
        "Q_ht_comp_W": Q_ht_comp_W,
        "Q_ht_turb_W": Q_ht_turb_W,
        "Q_shaft_W": Q_shaft,
        "Q_stator_comp_W": Q_stator_comp,
        "Q_ext_turb_W": Q_ext_turb,
        "G_shaft_W_K": G_shaft,
        "Nu_comp": Nu_c,
        "Nu_turb": Nu_t,
        "gap_attenuation": gap_atten,
        "biot_comp_3node": biot_comp_3node,
        "biot_turb_3node": biot_turb_3node,
    }


def _compress_3node_diabatic(
    Tt2_K: float,
    PR_c: float,
    eta_c_is: float,
    mdot_air_kg_s: float,
    Q_ht_comp_W: float,
) -> Tuple[float, float, float, float, float]:
    """EQ-01-05 & EQ-01-06: 3-node sub-stage diabatic compression capturing reheat work W_reheat_cht.

    Returns (Tt3_K, ht3, W_c_W, W_reheat_cht_W, eta_c_diabatic_app).
    When Q_ht_comp_W <= 0, reduces bit-for-bit to exact single-stage adiabatic compression.
    """
    ht2 = mix_h(DRY_AIR_MIX, Tt2_K)
    Tt3s = mix_T_isentropic(DRY_AIR_MIX, Tt2_K, PR_c)
    ht3s = mix_h(DRY_AIR_MIX, Tt3s)
    dh_ad = (ht3s - ht2) / eta_c_is
    W_c_ad = mdot_air_kg_s * dh_ad

    if Q_ht_comp_W <= 1e-12:
        ht3 = ht2 + dh_ad
        Tt3 = mix_T_from_h(DRY_AIR_MIX, ht3, T_guess=Tt3s + 40.0)
        return Tt3, ht3, W_c_ad, 0.0, eta_c_is

    # 3 equal-PR sub-stages (Biot < 0.1, #088 p.2): heat enters fluid ahead of each sub-stage node
    # Convert stage isentropic efficiency to equivalent sub-stage isentropic efficiency matching W_c_ad at Q=0
    pr_sub = PR_c ** (1.0 / 3.0)
    # Node 0 adiabatic isentropic rise is invariant across eta_sub iterations
    T_0s = mix_T_isentropic(DRY_AIR_MIX, Tt2_K, pr_sub)
    dh_0s = mix_h(DRY_AIR_MIX, T_0s) - ht2
    # Solve exact sub-stage efficiency so Q=0 reproduces W_c_ad identically
    eta_sub = eta_c_is
    for _ in range(12):
        dh_0 = dh_0s / eta_sub
        h_1 = ht2 + dh_0
        T_1 = mix_T_from_h(DRY_AIR_MIX, h_1, T_guess=T_0s + 15.0)
        T_1s = mix_T_isentropic(DRY_AIR_MIX, T_1, pr_sub)
        dh_1 = (mix_h(DRY_AIR_MIX, T_1s) - h_1) / eta_sub
        h_2 = h_1 + dh_1
        T_2 = mix_T_from_h(DRY_AIR_MIX, h_2, T_guess=T_1s + 15.0)
        T_2s = mix_T_isentropic(DRY_AIR_MIX, T_2, pr_sub)
        dh_2 = (mix_h(DRY_AIR_MIX, T_2s) - h_2) / eta_sub
        w_sum = dh_0 + dh_1 + dh_2
        if abs(w_sum - dh_ad) < 1e-6:
            break
        eta_sub *= w_sum / dh_ad

    q_sub = (Q_ht_comp_W / 3.0) / max(1e-9, mdot_air_kg_s)
    h_k = ht2
    T_guess_k = Tt2_K
    dh_work_total = 0.0
    for node in range(3):
        # Heat added before sub-stage compression raises local T (exact reheat work mechanism, #088 p.2)
        h_pre = h_k + q_sub
        T_pre = mix_T_from_h(DRY_AIR_MIX, h_pre, T_guess=T_guess_k + 5.0)
        T_ks = mix_T_isentropic(DRY_AIR_MIX, T_pre, pr_sub)
        dh_k = (mix_h(DRY_AIR_MIX, T_ks) - h_pre) / eta_sub
        dh_work_total += dh_k
        h_k = h_pre + dh_k
        if node < 2:
            T_guess_k = T_ks + 15.0

    W_c_diab = mdot_air_kg_s * dh_work_total
    W_reheat = max(0.0, W_c_diab - W_c_ad)
    ht3 = ht2 + (W_c_diab + Q_ht_comp_W) / mdot_air_kg_s
    Tt3 = mix_T_from_h(DRY_AIR_MIX, ht3, T_guess=T_guess_k)
    eta_c_app = (ht3s - ht2) / max(1e-9, ht3 - ht2)
    return Tt3, ht3, W_c_diab, W_reheat, eta_c_app


def _expand_3node_diabatic(
    *,
    mix_hot: MixCoeffs,
    Tt4_K: float,
    Pt4_Pa: float,
    W_t_W: float,
    mdot_t: float,
    eta_t_is: float,
    Q_ht_turb_W: float,
) -> Tuple[float, float, float, float, float, float]:
    """EQ-01-10: 3-node sub-stage diabatic turbine expansion capturing CHT pressure-drop penalty.

    Returns (Tt5_K, ht5, Pt5_Pa, PR_t, W_cool_pen_cht_W, eta_t_diabatic_app).
    When Q_ht_turb_W == 0, reduces bit-for-bit to exact single-stage adiabatic expansion.
    """
    ht4 = mix_h(mix_hot, Tt4_K)
    h_floor = mix_h(mix_hot, 250.0)
    h_floor_s = mix_h(mix_hot, 205.0)

    if abs(Q_ht_turb_W) <= 1e-12:
        ht5 = ht4 - W_t_W / mdot_t
        if ht5 <= h_floor:
            raise ValueError("Insufficient turbine enthalpy to drive compressor and electrical load")
        Tt5 = mix_T_from_h(mix_hot, ht5, T_guess=Tt4_K - 180.0)
        ht5s = ht4 - (ht4 - ht5) / eta_t_is
        if ht5s <= h_floor_s:
            raise ValueError("Insufficient turbine isentropic enthalpy to drive compressor and electrical load")
        Tt5s = mix_T_from_h(mix_hot, ht5s, T_guess=Tt5 - 30.0)
        Pt5 = Pt4_Pa * mix_P_ratio_isentropic(mix_hot, Tt4_K, Tt5s)
        return Tt5, ht5, Pt5, Pt4_Pa / Pt5, 0.0, eta_t_is

    # Q_ht_turb_W <= 0: First Law total exit enthalpy (EQ-01-10)
    ht5 = ht4 - (W_t_W - Q_ht_turb_W) / mdot_t
    if ht5 <= h_floor:
        raise ValueError("Insufficient turbine enthalpy under CHT heat loss")
    Tt5 = mix_T_from_h(mix_hot, ht5, T_guess=Tt4_K - 180.0)

    # 3 sub-stages: cooling before each expansion step shrinks available isentropic enthalpy drop,
    # requiring higher PR_t (lower Pt5) to deliver the same shaft work W_t_W (#087 p.6, #088 p.3-4).
    w_sub = (W_t_W / 3.0) / mdot_t
    q_sub = (Q_ht_turb_W / 3.0) / mdot_t  # negative (heat leaves gas)
    # Calibrate sub-stage efficiency so Q=0 reproduces exact single-stage Pt5
    ht5s_ad = ht4 - (W_t_W / mdot_t) / eta_t_is
    if ht5s_ad <= h_floor_s:
        raise ValueError("Insufficient turbine isentropic enthalpy to drive compressor and electrical load")
    Tt5s_ad = mix_T_from_h(mix_hot, ht5s_ad, T_guess=Tt5 - 30.0)
    s0_t4 = mix_s0(mix_hot, Tt4_K)
    pr_t_ad = 1.0 / mix_P_ratio_isentropic(mix_hot, Tt4_K, Tt5s_ad, s0_1=s0_t4)

    # All 3 Q=0 adiabatic node enthalpies, temperatures & entropies are invariant across eta_sub iterations!
    h_n0 = ht4
    h_n1 = ht4 - w_sub
    h_n2 = h_n1 - w_sub
    T_n0 = Tt4_K
    T_n1 = mix_T_from_h(mix_hot, h_n1, T_guess=Tt4_K - 60.0)
    T_n2 = mix_T_from_h(mix_hot, h_n2, T_guess=T_n1 - 60.0)
    s0_sum_nodes = s0_t4 + mix_s0(mix_hot, T_n1) + mix_s0(mix_hot, T_n2)
    inv_r_hot = 1.0 / mix_hot[0]
    ln_pr_t_ad = math.log(pr_t_ad)

    eta_sub = eta_t_is
    for _ in range(10):
        dh_s = w_sub / eta_sub
        h_0s = h_n0 - dh_s
        h_1s = h_n1 - dh_s
        h_2s = h_n2 - dh_s
        if h_0s <= h_floor_s or h_1s <= h_floor_s or h_2s <= h_floor_s:
            raise ValueError("Insufficient sub-stage turbine enthalpy")
        T_0s = mix_T_from_h(mix_hot, h_0s, T_guess=T_n0 - 60.0)
        T_1s = mix_T_from_h(mix_hot, h_1s, T_guess=T_n1 - 60.0)
        T_2s = mix_T_from_h(mix_hot, h_2s, T_guess=T_n2 - 60.0)
        ds_tot = s0_sum_nodes - (mix_s0(mix_hot, T_0s) + mix_s0(mix_hot, T_1s) + mix_s0(mix_hot, T_2s))
        ln_pr_k = ds_tot * inv_r_hot
        pr_k = math.exp(ln_pr_k)
        if abs(pr_k - pr_t_ad) / pr_t_ad < 1e-6:
            break
        # Exact proportional Newton-like update on ln(PR) ~ 1/eta_sub converges in 2-3 iterations
        eta_sub *= ln_pr_k / max(1e-9, ln_pr_t_ad)

    # Now march 3 sub-stages with pre-node cooling q_sub < 0 (exact enthalpy tracking, zero redundant mix_h)
    h_k = ht4
    T_guess_k = Tt4_K
    ds_diab = 0.0
    dh_s_final = w_sub / eta_sub
    for _node in range(3):
        h_cooled = h_k + q_sub
        if h_cooled <= h_floor:
            raise ValueError("Turbine gas overcooled in 3-node CHT expansion")
        T_cooled = mix_T_from_h(mix_hot, h_cooled, T_guess=T_guess_k - 10.0)
        h_ks = h_cooled - dh_s_final
        if h_ks <= h_floor_s:
            raise ValueError("Insufficient turbine isentropic enthalpy under CHT cooling")
        T_ks = mix_T_from_h(mix_hot, h_ks, T_guess=T_cooled - 60.0)
        ds_diab += mix_s0(mix_hot, T_ks) - mix_s0(mix_hot, T_cooled)
        h_k = h_cooled - w_sub
        T_guess_k = T_ks + 10.0

    Pt5 = Pt4_Pa * math.exp(ds_diab * inv_r_hot)
    PR_t = Pt4_Pa / Pt5
    Tt5s_eq = mix_T_isentropic(mix_hot, Tt4_K, Pt5 / Pt4_Pa, s0_1=s0_t4)
    ht5s_eq = mix_h(mix_hot, Tt5s_eq)
    eta_t_diab_app = W_t_W / max(1e-9, mdot_t * (ht4 - ht5s_eq))
    W_cool_pen_cht = max(0.0, eta_t_is * mdot_t * (ht4 - ht5s_eq) - W_t_W)
    return Tt5, ht5, Pt5, PR_t, W_cool_pen_cht, eta_t_diab_app


# ---------------------------------------------------------------------------
# Exact Float64 0D Real-Gas Cycle Solver (EQ-01-01..EQ-01-13, EQ-01-18..19)
# ---------------------------------------------------------------------------
def solve_exact_cycle_point(
    *,
    alt_m: float,
    M0: float,
    delta_T_isa_K: float = 0.0,
    pi_inlet: float,
    mdot_air_kg_s: float,
    PR_c: float,
    eta_c_is: float,
    eta_b: float,
    combustor_dp_frac: float,
    combustor_heat_loss_frac: float,
    fuel_lhv_J_kg: float,
    Tt4_K: float,
    eta_t_is: float,
    eta_m: float,
    P_elec_W: float,
    secondary_air_bleed_frac: float,
    bearing_lube_fuel_frac: float,
    nozzle_eff: float,
    nozzle_discharge_coeff: float,
    tailpipe_pt_recovery: float = 1.0,
    nozzle_thrust_coeff: float = 1.0,
    fuel_type: str = "Jet-A",
    cht_coupling_enabled: bool = False,
    D2_imp_m: float = 0.158,
    stator_thermal_break_m: float = 0.0025,
    Q_ht_comp_override_W: Optional[float] = None,
    Q_ht_turb_override_W: Optional[float] = None,
) -> Dict[str, Any]:
    """Exact IEEE-754 float64 0D real-gas single-shaft Brayton cycle with optional CHT coupling."""
    atm = isa_atmosphere_with_offset(alt_m, delta_T_isa_K)
    T0, P0 = atm.T_K, atm.P_Pa

    Tt2, Pt2_ideal, V0 = mix_stagnation_from_static(T0, P0, M0, DRY_AIR_MIX)
    Pt2 = Pt2_ideal * pi_inlet
    rni = compute_inlet_rni(Tt2, Pt2)

    # First estimate adiabatic compressor & turbine exit temperatures to evaluate CHT network if enabled
    Pt3 = Pt2 * PR_c
    Tt3s = mix_T_isentropic(DRY_AIR_MIX, Tt2, PR_c)
    ht2 = mix_h(DRY_AIR_MIX, Tt2)
    ht3s = mix_h(DRY_AIR_MIX, Tt3s)
    ht3_ad = ht2 + (ht3s - ht2) / eta_c_is
    Tt3_ad = mix_T_from_h(DRY_AIR_MIX, ht3_ad, T_guess=Tt3s + 40.0)

    if cht_coupling_enabled:
        if Q_ht_comp_override_W is not None and Q_ht_turb_override_W is not None:
            Q_ht_comp = max(0.0, float(Q_ht_comp_override_W))
            Q_ht_turb = min(0.0, float(Q_ht_turb_override_W))
        else:
            # First estimate Tt5_ad from adiabatic shaft balance, then refine once with actual Tt5_ad
            Tt5_est = max(Tt3_ad + 100.0, Tt4_K - (Tt3_ad - Tt2) / max(0.5, eta_m))
            cht = solve_cht_thermal_network(
                D2_imp_m=D2_imp_m,
                mdot_air_kg_s=mdot_air_kg_s,
                Tt2_K=Tt2,
                Tt3_ad_K=Tt3_ad,
                Tt4_K=Tt4_K,
                Tt5_ad_K=Tt5_est,
                stator_thermal_break_m=stator_thermal_break_m,
            )
            Q_ht_comp = max(0.0, float(Q_ht_comp_override_W)) if Q_ht_comp_override_W is not None else cht["Q_ht_comp_W"]
            Q_ht_turb = min(0.0, float(Q_ht_turb_override_W)) if Q_ht_turb_override_W is not None else cht["Q_ht_turb_W"]
            # One coupled Tt5 refinement pass so thermal network sees accurate turbine exit temperature
            Tt3_tmp, ht3_tmp, W_c_tmp, _, _ = _compress_3node_diabatic(Tt2, PR_c, eta_c_is, mdot_air_kg_s, Q_ht_comp)
            mdot_comb_tmp = mdot_air_kg_s * (1.0 - secondary_air_bleed_frac)
            eff_lhv_tmp = fuel_lhv_J_kg * eta_b * (1.0 - combustor_heat_loss_frac)
            far_tmp, mix_tmp, ht4_tmp = solve_combustor_far_real_gas(ht3_tmp, Tt3_tmp, Tt4_K, eff_lhv_tmp, fuel_type=fuel_type)
            mdot_t_tmp = mdot_comb_tmp * (1.0 + far_tmp)
            W_t_tmp = (W_c_tmp + P_elec_W) / eta_m
            ht5_ad_tmp = ht4_tmp - W_t_tmp / mdot_t_tmp
            if ht5_ad_tmp > mix_h(mix_tmp, 250.0):
                Tt5_ref = mix_T_from_h(mix_tmp, ht5_ad_tmp, T_guess=Tt5_est)
                cht = solve_cht_thermal_network(
                    D2_imp_m=D2_imp_m,
                    mdot_air_kg_s=mdot_air_kg_s,
                    Tt2_K=Tt2,
                    Tt3_ad_K=Tt3_ad,
                    Tt4_K=Tt4_K,
                    Tt5_ad_K=Tt5_ref,
                    stator_thermal_break_m=stator_thermal_break_m,
                )
                if Q_ht_comp_override_W is None:
                    Q_ht_comp = cht["Q_ht_comp_W"]
                if Q_ht_turb_override_W is None:
                    Q_ht_turb = cht["Q_ht_turb_W"]
    else:
        Q_ht_comp = 0.0
        Q_ht_turb = 0.0

    # Station 2 -> 3: Compressor (EQ-01-05, EQ-01-06)
    Tt3, ht3, W_c, W_reheat_cht, eta_c_diab_app = _compress_3node_diabatic(
        Tt2, PR_c, eta_c_is, mdot_air_kg_s, Q_ht_comp
    )

    # Bleed split (EQ-01-07)
    mdot_bleed = mdot_air_kg_s * secondary_air_bleed_frac
    mdot_comb_air = mdot_air_kg_s - mdot_bleed

    # Station 3 -> 4: Combustor (EQ-01-08)
    Pt4 = Pt3 * (1.0 - combustor_dp_frac)
    eff_lhv = fuel_lhv_J_kg * eta_b * (1.0 - combustor_heat_loss_frac)
    far_comb, mix_hot, ht4 = solve_combustor_far_real_gas(ht3, Tt3, Tt4_K, eff_lhv, fuel_type=fuel_type)
    mdot_fuel = far_comb * mdot_comb_air
    mdot_fuel_total_tank = mdot_fuel * (1.0 + max(0.0, bearing_lube_fuel_frac))
    Q_ht_comb_W = combustor_heat_loss_frac * eta_b * mdot_fuel * fuel_lhv_J_kg
    mdot_t = mdot_comb_air + mdot_fuel

    # Station 4 -> 5: Turbine (EQ-01-09, EQ-01-10)
    W_t = (W_c + P_elec_W) / eta_m
    Tt5, ht5, Pt5, PR_t, W_cool_pen_cht, eta_t_diab_app = _expand_3node_diabatic(
        mix_hot=mix_hot,
        Tt4_K=Tt4_K,
        Pt4_Pa=Pt4,
        W_t_W=W_t,
        mdot_t=mdot_t,
        eta_t_is=eta_t_is,
        Q_ht_turb_W=Q_ht_turb,
    )

    # Station 5 -> 9: Fixed Convergent Nozzle (EQ-01-11)
    Pt9 = Pt5 * tailpipe_pt_recovery
    npr = Pt9 / P0
    T_star, P_crit, V_star, npr_crit = mix_sonic_throat_state(mix_hot, Tt5, Pt9, ht5, nozzle_eff)
    R_noz = mix_hot[0]
    if npr >= npr_crit:
        choked = True
        T9, P9, V9, M9 = T_star, P_crit, V_star, 1.0
    else:
        choked = False
        P9 = P0
        if Pt9 <= P0:
            T9, V9, M9 = Tt5, 0.0, 0.0
        else:
            T9s = mix_T_isentropic(mix_hot, Tt5, P0 / Pt9)
            h9 = ht5 - nozzle_eff * (ht5 - mix_h(mix_hot, T9s))
            T9 = mix_T_from_h(mix_hot, h9, T_guess=T9s)
            V9 = math.sqrt(max(0.0, 2.0 * (ht5 - h9)))
            M9 = V9 / mix_speed_of_sound(mix_hot, T9)

    rho9 = P9 / (R_noz * T9)
    A9_eff = mdot_t / (rho9 * V9) if V9 > 1e-6 else 0.0
    A9_geom = A9_eff / nozzle_discharge_coeff if A9_eff > 0.0 else 0.0

    # Thrust, specific thrust, thermal efficiency, dual TSFC (EQ-01-12, EQ-01-13)
    F_gross = nozzle_thrust_coeff * (mdot_t * V9 + (P9 - P0) * A9_eff)
    F_ram = mdot_air_kg_s * V0
    F_net = F_gross - F_ram
    specific_thrust = F_net / max(1e-9, mdot_air_kg_s)
    fuel_power = mdot_fuel * fuel_lhv_J_kg
    ke_gain = 0.5 * (mdot_t * V9 * V9 - mdot_air_kg_s * V0 * V0)
    eta_th = ke_gain / fuel_power if fuel_power > 0.0 else 0.0

    tsfc_comb = (mdot_fuel * 3600.0) / F_net if F_net > 0.0 else float("inf")
    tsfc_total = tsfc_comb * (1.0 + max(0.0, bearing_lube_fuel_frac))
    ngv_flow_cap = mdot_t * math.sqrt(Tt4_K) / Pt4

    return {
        "T0_K": T0,
        "P0_Pa": P0,
        "V0_m_s": V0,
        "Tt2_K": Tt2,
        "Pt2_Pa": Pt2,
        "Tt3_K": Tt3,
        "Pt3_Pa": Pt3,
        "Tt4_K": Tt4_K,
        "Pt4_Pa": Pt4,
        "Tt5_K": Tt5,
        "Pt5_Pa": Pt5,
        "T9_K": T9,
        "P9_Pa": P9,
        "V9_m_s": V9,
        "M9": M9,
        "NPR": npr,
        "nozzle_npr_crit": npr_crit,
        "nozzle_choked_sls": choked,
        "nozzle_area_eff_m2": A9_eff,
        "A9_geom_m2": A9_geom,
        "mdot_air_kg_s": mdot_air_kg_s,
        "mdot_bleed": mdot_bleed,
        "mdot_comb_air": mdot_comb_air,
        "mdot_fuel_comb_kg_s": mdot_fuel,
        "mdot_fuel_total_tank_kg_s": mdot_fuel_total_tank,
        "mdot_t": mdot_t,
        "far_combustor": far_comb,
        "combustor_dp_frac": combustor_dp_frac,
        "W_c_W": W_c,
        "W_t_W": W_t,
        "PR_t": PR_t,
        "F_net_N": F_net,
        "specific_thrust_N_s_kg": specific_thrust,
        "eta_th": eta_th,
        "tsfc_comb_kg_N_h": tsfc_comb,
        "tsfc_total_tank_kg_N_h": tsfc_total,
        "rni_inlet": rni,
        "ngv_flow_capacity_SI": ngv_flow_cap,
        "Q_ht_comp_W": Q_ht_comp,
        "Q_ht_turb_W": Q_ht_turb,
        "Q_ht_comb_W": Q_ht_comb_W,
        "W_reheat_cht_W": W_reheat_cht,
        "W_cool_pen_cht_W": W_cool_pen_cht,
        "eta_c_diabatic_app": eta_c_diab_app,
        "eta_t_diabatic_app": eta_t_diab_app,
    }


def size_cycle_for_target_thrust(
    *,
    target_thrust_N: float,
    mdot_guess: float,
    cycle_kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    """Exact secant + bracketed bisection solver for mdot_air_kg_s across 20..2000 N."""
    m0 = max(0.008, min(12.0, mdot_guess))
    c0 = solve_exact_cycle_point(mdot_air_kg_s=m0, **cycle_kwargs)
    if abs(c0["F_net_N"] - target_thrust_N) / max(1.0, target_thrust_N) < 1e-9:
        return c0

    spec_f = max(50.0, c0["F_net_N"] / m0)
    m1 = max(0.008, min(12.0, target_thrust_N / spec_f))
    if abs(m1 - m0) < 1e-6:
        m1 = m0 * 1.01
    c1 = solve_exact_cycle_point(mdot_air_kg_s=m1, **cycle_kwargs)

    for _ in range(18):
        err1 = c1["F_net_N"] - target_thrust_N
        if abs(err1) / max(1.0, target_thrust_N) < 1e-9:
            return c1
        denom = c1["F_net_N"] - c0["F_net_N"]
        if abs(denom) < 1e-12:
            break
        m_next = max(0.008, min(12.0, m1 - err1 * (m1 - m0) / denom))
        if abs(m_next - m1) < 1e-11:
            return c1
        c0, m0 = c1, m1
        m1 = m_next
        c1 = solve_exact_cycle_point(mdot_air_kg_s=m1, **cycle_kwargs)

    lo, hi = 0.008, 12.0
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        cm = solve_exact_cycle_point(mdot_air_kg_s=mid, **cycle_kwargs)
        if abs(cm["F_net_N"] - target_thrust_N) / max(1.0, target_thrust_N) < 1e-9:
            return cm
        if cm["F_net_N"] < target_thrust_N:
            lo = mid
        else:
            hi = mid
    return solve_exact_cycle_point(mdot_air_kg_s=0.5 * (lo + hi), **cycle_kwargs)


# ---------------------------------------------------------------------------
# EQ-01-15, EQ-01-16, EQ-01-17, EQ-02-14, EQ-02-15: General Compressor Map & Off-Design
# ---------------------------------------------------------------------------
def compute_k_tcr_choke_contraction(tip_clearance_ratio_pct: float) -> float:
    """EQ-02-14: van Eck (#010 Eq.8 & Fig.13 p.9 PNG) choke contraction ratio for TCR > 9%."""
    if tip_clearance_ratio_pct <= 9.0:
        return 1.0
    return max(0.75, 1.0 - 0.020 * (tip_clearance_ratio_pct - 9.0))


@dataclass
class GeneralCompressorMap:
    """General analytical compressor map anchored to arbitrary 20..2000 N design points.

    Eliminates legacy `cycle/off_design.py:CompressorMapAnchor` limitations:
      - Removes 0.84 efficiency ceiling clip (allows 0.85-0.88 high-efficiency stages).
      - Exposes both NASA SM (`SM_nasa_pct`) and Stellenbosch flow-only SM/CM (`EQ-02-15`).
      - Applies van Eck `K_TCR` choke contraction when `tip_clearance_ratio_pct > 9%` (`EQ-02-14`).
      - Adjusts speedline range smoothly for `vaneless` diffuser (#009 p.16, 27 PNG) and
        backsweep slope while reproducing JE-180 bit-for-bit at baseline (`crossover_vaned`,
        `backsweep=-48 deg`, `TCR <= 9%`).
    """

    mdot_c_des: float
    pr_des: float
    eta_c_des: float
    beta_des: float = 0.50
    rni_threshold: float = 0.50
    diffuser_type: str = "crossover_vaned"
    backsweep_deg: float = -48.0
    tip_clearance_ratio_pct: float = 2.54

    def evaluate(self, Nc: float, beta: float, rni: float = 1.0) -> Dict[str, Any]:
        Nc_c = max(0.35, min(1.25, Nc))
        b = max(-0.20, min(1.20, beta))

        pr_ref = 1.0 + (self.pr_des - 1.0) * (Nc_c ** 2.15)
        mdot_ref = self.mdot_c_des * (Nc_c ** 1.35)

        # Base speedline width anchored to JE-180 (-48 deg backsweep, crossover_vaned)
        # Vaneless diffuser widens stable range (#009 p.16, 27 PNG); steeper backsweep widens surge margin
        bs_factor = max(0.70, min(1.15, 1.0 + 0.006 * (abs(self.backsweep_deg) - 48.0)))
        diff_surge_mult = 1.35 if self.diffuser_type == "vaneless" else 1.0
        diff_choke_mult = 1.30 if self.diffuser_type == "vaneless" else 1.0
        k_tcr = compute_k_tcr_choke_contraction(self.tip_clearance_ratio_pct)

        # Choke span contracts when TCR > 9% (#010 Eq.8 & Table 5)
        choke_span_raw = (0.065 * diff_choke_mult) / (Nc_c ** 0.40)
        mdot_choke = mdot_ref * (1.0 + choke_span_raw) * k_tcr
        # Guard so mdot_choke stays physically above mdot_ref * 1.005 even at extreme TCR
        mdot_choke = max(mdot_ref * 1.005, mdot_choke)
        surge_span = (0.115 * bs_factor * diff_surge_mult) / (Nc_c ** 0.20)
        mdot_surge = mdot_ref * max(0.55, 1.0 - surge_span)

        mdot_map = (
            mdot_choke * (1.0 - b) * (1.0 - 2.0 * b)
            + mdot_ref * 4.0 * b * (1.0 - b)
            + mdot_surge * b * (2.0 * b - 1.0)
        )

        # Pressure ratio rise from design to surge depends gently on backsweep (more backsweep -> steeper negative slope)
        pr_surge_slope = 0.095 * bs_factor
        pr_surge = 1.0 + (pr_ref - 1.0) * (1.0 + pr_surge_slope)
        pr_choke = 1.0 + (pr_ref - 1.0) * 0.65
        pr_map = (
            pr_choke * (1.0 - b) * (1.0 - 2.0 * b)
            + pr_ref * 4.0 * b * (1.0 - b)
            + pr_surge * b * (2.0 * b - 1.0)
        )
        pr_map = max(1.05, pr_map)

        eta_ceil = max(0.88, self.eta_c_des + 0.01)
        eta_speed = self.eta_c_des - 0.30 * ((Nc_c - 1.0) ** 2) - 0.04 * max(0.0, 1.0 - Nc_c)
        eta_beta_pen = 0.14 * ((b - 0.50) ** 2) + 0.06 * max(0.0, 0.25 - b) ** 2
        eta_map = max(0.48, min(eta_ceil, eta_speed - eta_beta_pen))

        # EQ-01-16: NASA #040 (p.16-17, Fig.14) low-RNI altitude Reynolds degradation
        rni_penalty = False
        if rni < self.rni_threshold:
            rni_penalty = True
            ratio = max(0.15, rni) / self.rni_threshold
            flow_scale = ratio ** 0.08
            mdot_eff = mdot_map * flow_scale
            mdot_surge_eff = mdot_surge * flow_scale
            mdot_choke_eff = mdot_choke * flow_scale
            eta_eff = max(0.45, 1.0 - (1.0 - eta_map) * ((1.0 / ratio) ** 0.16))
        else:
            mdot_eff = mdot_map
            mdot_surge_eff = mdot_surge
            mdot_choke_eff = mdot_choke
            eta_eff = eta_map

        # EQ-01-17 & EQ-02-15: Dual surge & choke margins (strictly distinct NASA vs Stellenbosch!)
        sm_nasa_pct = (((pr_surge / mdot_surge_eff) / (pr_map / mdot_eff)) - 1.0) * 100.0
        sm_flow_pct = ((mdot_eff - mdot_surge_eff) / max(1e-9, mdot_eff)) * 100.0
        cm_flow_pct = ((mdot_choke_eff - mdot_eff) / max(1e-9, mdot_eff)) * 100.0

        return {
            "mdot_c": mdot_eff,
            "PR_c": pr_map,
            "eta_c": eta_eff,
            "PR_surge": pr_surge,
            "mdot_c_surge": mdot_surge_eff,
            "mdot_c_choke": mdot_choke_eff,
            "SM_nasa_pct": sm_nasa_pct,
            "SM_flow_stellenbosch_pct": sm_flow_pct,
            "CM_flow_pct": cm_flow_pct,
            "ORM_pct": sm_flow_pct + cm_flow_pct,
            "K_TCR": k_tcr,
            "rni_penalty_applied": rni_penalty,
        }


def solve_off_design_point_general(
    *,
    altitude_m: float,
    mach: float,
    delta_T_isa_K: float = 0.0,
    N_mech_target_frac: float,
    Tt4_max_K: float,
    inlet_rec: float,
    cmap: CompressorMapProtocol,
    dp_ref: Mapping[str, Any],
    eta_c_override: Optional[float] = None,
    enforce_Tt4_limit: bool = True,
    tmap: TurbineMapProtocol | None = None,
) -> Dict[str, Any]:
    """EQ-01-15: Exact float64 2x2 damped Newton off-design matcher across 20..2000 N & Cold/Hot days.

    Fixes 5 legacy bugs from `cycle/off_design.py` & old `fast_pipeline.py`:
      1. Supports `delta_T_isa_K` & 190 K Cold-Day stratosphere continuation (`EQ-01-01/02`).
      2. Normalizes NGV choked capacity `k_ngv_choked = k_ngv_des / _turbine_flow_factor(pr_t_des)`
         so low-PR micro-turbojets (`PR_t_des < 1.85`) match design point with 0.000% residual!
      3. Scales idle combustor low-pressure threshold `min(2.2, 0.85 * pr_des)` so low-PR 20 N
         engines aren't falsely penalized at 100% design speed.
      4. Uses `Tt4_des` (not hardcoded `1200.0 K`) for Newton initialization.
      5. Respects `tailpipe_pt_recovery` and `fuel_type` consistently with on-design.
    """
    atm = isa_atmosphere_with_offset(altitude_m, delta_T_isa_K)
    T0, P0 = atm.T_K, atm.P_Pa
    T_t2, P_t2_ideal, V0 = mix_stagnation_from_static(T0, P0, mach, DRY_AIR_MIX)
    P_t2 = P_t2_ideal * inlet_rec
    delta_2 = P_t2 / P_STD
    theta_2 = T_t2 / T_STD
    sqrt_theta_2 = math.sqrt(theta_2)
    mdot_scale = delta_2 / sqrt_theta_2
    rni = compute_inlet_rni(T_t2, P_t2)

    h_t2 = mix_h(DRY_AIR_MIX, T_t2)
    s0_t2 = mix_s0(DRY_AIR_MIX, T_t2)

    base_inputs = dp_ref["inputs"]
    eta_b_base = float(base_inputs["combustor_eff"])
    dp_comb = float(base_inputs["combustor_dp_frac"])
    one_minus_dp = 1.0 - dp_comb
    q_loss = float(base_inputs["combustor_heat_loss_frac"])
    lhv = float(base_inputs["fuel_lhv_J_kg"])
    fuel_type = str(base_inputs.get("fuel_type", "Jet-A"))
    Tt4_des = float(base_inputs.get("turbine_inlet_T_K", 1200.0))
    eta_t_des = float(base_inputs["turbine_eff"])
    pr_t_des = float(dp_ref["turbine_pr"])
    eta_m = float(base_inputs["mechanical_eff"])
    p_elec = float(base_inputs["shaft_power_offtake_W"])
    bleed_frac = float(base_inputs["secondary_air_bleed_frac"])
    bleed_returned = bool(base_inputs.get("bleed_returned_to_nozzle", False))
    one_minus_bleed = 1.0 - bleed_frac
    nozzle_eff = float(base_inputs["nozzle_eff"])
    nozzle_thrust_coeff = float(base_inputs.get("nozzle_thrust_coeff", 1.0))
    tailpipe_pt_recovery = float(base_inputs.get("tailpipe_pt_recovery", 1.0))
    cht_enabled = bool(base_inputs.get("cht_coupling_enabled", False))
    D2_imp_m = float(base_inputs.get("D2_imp_m", 0.158))
    stator_thermal_break_m = float(base_inputs.get("stator_thermal_break_m", 0.0025))
    k_ngv_des = float(dp_ref["ngv_flow_capacity_SI"])
    # Normalize choked NGV capacity so unchoked micro-turbojet design points (PR_t_des < 1.85) close cleanly!
    anchor = tmap.evaluate(1., pr_t_des) if tmap is not None else None
    factor = anchor["flow_factor"] if anchor else _turbine_flow_factor(pr_t_des)
    k_ngv_choked = k_ngv_des / max(1e-12 if anchor else 0.05, factor)
    A9_eff_des = float(dp_ref["nozzle_area_eff_m2"])
    theta_2_des = float(dp_ref.get("theta_2_des", 1.0))
    sqrt_theta_ratio = math.sqrt(max(1e-6, theta_2_des) / max(1e-6, theta_2))
    pr_idle_thresh = min(2.2, 0.85 * cmap.pr_des)

    def _eval_res(Nc: float, beta: float, Tt4: float) -> Tuple[float, float, Dict[str, Any]]:
        m_out = cmap.evaluate(Nc, beta, rni=rni)
        nt = Nc / sqrt_theta_ratio * math.sqrt(Tt4_des / Tt4)
        mdot_air = m_out["mdot_c"] * mdot_scale
        pr_c = m_out["PR_c"]
        eta_c_used = m_out["eta_c"] if eta_c_override is None else eta_c_override
        eta_b_used = eta_b_base
        if pr_c < pr_idle_thresh:
            eta_b_used = max(0.85, eta_b_base - 0.08 * ((pr_idle_thresh - pr_c) / max(0.5, pr_idle_thresh - 1.0)) ** 2)

        # Station 2 -> 3 (exact adiabatic or 3-node diabatic CHT consistent with on-design)
        P_t3 = P_t2 * pr_c
        T_t3s = mix_T_isentropic(DRY_AIR_MIX, T_t2, pr_c, s0_1=s0_t2)
        h_t3s = mix_h(DRY_AIR_MIX, T_t3s)
        h_t3_ad = h_t2 + (h_t3s - h_t2) / eta_c_used
        T_t3_ad = mix_T_from_h(DRY_AIR_MIX, h_t3_ad, T_guess=T_t3s + 40.0)

        if cht_enabled:
            Tt5_est = max(T_t3_ad + 80.0, Tt4 - (T_t3_ad - T_t2) / max(0.5, eta_m))
            cht_od = solve_cht_thermal_network(
                D2_imp_m=D2_imp_m,
                mdot_air_kg_s=mdot_air,
                Tt2_K=T_t2,
                Tt3_ad_K=T_t3_ad,
                Tt4_K=Tt4,
                Tt5_ad_K=Tt5_est,
                stator_thermal_break_m=stator_thermal_break_m,
            )
            Q_ht_comp_od = cht_od["Q_ht_comp_W"]
            Q_ht_turb_od = cht_od["Q_ht_turb_W"]
            T_t3, h_t3, W_c, _, _ = _compress_3node_diabatic(T_t2, pr_c, eta_c_used, mdot_air, Q_ht_comp_od)
        else:
            Q_ht_comp_od = 0.0
            Q_ht_turb_od = 0.0
            T_t3, h_t3 = T_t3_ad, h_t3_ad
            W_c = mdot_air * (h_t3 - h_t2)

        # Station 3 -> 4
        mdot_bleed = mdot_air * bleed_frac
        mdot_comb_air = mdot_air * one_minus_bleed
        P_t4 = P_t3 * one_minus_dp
        eff_lhv = lhv * eta_b_used * (1.0 - q_loss)
        far_comb, mix_hot, h_t4 = solve_combustor_far_real_gas(h_t3, T_t3, Tt4, eff_lhv, fuel_type=fuel_type)
        mdot_fuel = far_comb * mdot_comb_air
        mdot_t = mdot_comb_air + mdot_fuel

        # Station 4 -> 5
        W_t = (W_c + p_elec) / eta_m
        if cht_enabled:
            # Refine CHT Tt5_ad once and update BOTH Q_ht_comp_od and Q_ht_turb_od
            # so off-design CP1 matches on-design solve_exact_cycle_point identically!
            h_t5_ad_od = h_t4 - W_t / mdot_t
            if h_t5_ad_od > mix_h(mix_hot, 250.0):
                Tt5_ref_od = mix_T_from_h(mix_hot, h_t5_ad_od, T_guess=Tt4 - 180.0)
                cht_od = solve_cht_thermal_network(
                    D2_imp_m=D2_imp_m,
                    mdot_air_kg_s=mdot_air,
                    Tt2_K=T_t2,
                    Tt3_ad_K=T_t3_ad,
                    Tt4_K=Tt4,
                    Tt5_ad_K=Tt5_ref_od,
                    stator_thermal_break_m=stator_thermal_break_m,
                )
                Q_ht_comp_new = cht_od["Q_ht_comp_W"]
                Q_ht_turb_od = cht_od["Q_ht_turb_W"]
                if abs(Q_ht_comp_new - Q_ht_comp_od) > 1e-6:
                    Q_ht_comp_od = Q_ht_comp_new
                    T_t3, h_t3, W_c, _, _ = _compress_3node_diabatic(
                        T_t2, pr_c, eta_c_used, mdot_air, Q_ht_comp_od
                    )
                    far_comb, mix_hot, h_t4 = solve_combustor_far_real_gas(
                        h_t3, T_t3, Tt4, eff_lhv, fuel_type=fuel_type
                    )
                    mdot_fuel = far_comb * mdot_comb_air
                    mdot_t = mdot_comb_air + mdot_fuel
                    W_t = (W_c + p_elec) / eta_m
            eta_t_used = eta_t_des
            T_t5, h_t5, P_t5, pr_t = Tt4 - 150.0, h_t4, P_t4, 1.0
            for _ in range(2):
                T_t5, h_t5, P_t5, pr_t, _, _ = _expand_3node_diabatic(
                    mix_hot=mix_hot,
                    Tt4_K=Tt4,
                    Pt4_Pa=P_t4,
                    W_t_W=W_t,
                    mdot_t=mdot_t,
                    eta_t_is=eta_t_used,
                    Q_ht_turb_W=Q_ht_turb_od,
                )
                eta_t_used = (tmap.evaluate(nt, pr_t)["eta_t"] if tmap is not None
                              else _turbine_eff_off_design(pr_t, pr_t_des, eta_t_des))
        else:
            h_t5 = h_t4 - W_t / mdot_t
            if h_t5 <= mix_h(mix_hot, 250.0):
                raise ValueError("Insufficient turbine enthalpy to drive compressor and PMG")
            T_t5 = mix_T_from_h(mix_hot, h_t5, T_guess=Tt4 - 180.0)
            s0_t4 = mix_s0(mix_hot, Tt4)
            h_min_205 = mix_h(mix_hot, 205.0)

            dh_t = h_t4 - h_t5
            eta_t_used = eta_t_des
            P_t5 = P_t4
            pr_t = 1.0
            for _ in range(2):
                h_t5s = h_t4 - dh_t / eta_t_used
                if h_t5s <= h_min_205:
                    raise ValueError("Insufficient turbine isentropic enthalpy to drive compressor and PMG")
                T_t5s = mix_T_from_h(mix_hot, h_t5s, T_guess=T_t5 - 30.0)
                P_t5 = P_t4 * mix_P_ratio_isentropic(mix_hot, Tt4, T_t5s, s0_1=s0_t4)
                pr_t = P_t4 / P_t5
                eta_t_used = (tmap.evaluate(nt, pr_t)["eta_t"] if tmap is not None
                              else _turbine_eff_off_design(pr_t, pr_t_des, eta_t_des))

        # Residual 1: NGV flow capacity
        ngv_flow_cap = mdot_t * math.sqrt(Tt4) / P_t4
        turbine = tmap.evaluate(nt, pr_t) if tmap is not None else None
        k_ngv_avail = k_ngv_choked * (turbine["flow_factor"] if turbine else _turbine_flow_factor(pr_t))
        # Only the accepted residual state determines validity, never rejected Newton probes.
        outside = bool(m_out.get("out_of_domain") or (turbine and
                       (turbine["out_of_domain"] or anchor["out_of_domain"] or factor <= 0)))
        r_ngv = (ngv_flow_cap - k_ngv_avail) / k_ngv_des

        if bleed_returned and mdot_bleed > 0.0:
            mdot_nozzle = mdot_t + mdot_bleed
            far_nozzle = mdot_fuel / mdot_air
            mix_noz = build_real_gas_mix(far_nozzle, fuel_type)
            h_t5_noz = (mdot_t * h_t5 + mdot_bleed * h_t3) / mdot_nozzle
            T_t5_noz = mix_T_from_h(mix_noz, h_t5_noz, T_guess=T_t5)
        else:
            mdot_nozzle = mdot_t
            mix_noz = mix_hot
            h_t5_noz = h_t5
            T_t5_noz = T_t5

        # Residual 2: Fixed convergent nozzle mass flow match
        P_t9 = P_t5 * tailpipe_pt_recovery
        npr = P_t9 / P0
        if P_t9 <= P0:
            mdot_noz_avail = 0.0
            T9, P9, V9, rho9 = T_t5_noz, P0, 0.0, P0 / (mix_noz[0] * T_t5_noz)
        else:
            T_star, P_crit, V_star, npr_crit = mix_sonic_throat_state(
                mix_noz, T_t5_noz, P_t9, h_t5_noz, nozzle_eff
            )
            if npr >= npr_crit:
                T9, P9, V9 = T_star, P_crit, V_star
            else:
                P9 = P0
                T9s = mix_T_isentropic(mix_noz, T_t5_noz, P0 / P_t9)
                h9 = h_t5_noz - nozzle_eff * (h_t5_noz - mix_h(mix_noz, T9s))
                V9 = math.sqrt(max(0.0, 2.0 * (h_t5_noz - h9)))
                T9 = mix_T_from_h(mix_noz, h9, T_guess=T9s)
            rho9 = P9 / (mix_noz[0] * T9)
            mdot_noz_avail = 0.0 if P_t9 <= P0 * 1.0005 else (rho9 * V9 * A9_eff_des)

        r_noz = (mdot_noz_avail - mdot_nozzle) / max(1e-6, mdot_nozzle)
        st = {
            "map": m_out,
            "out_of_domain": outside,
            "Nt_corr": nt, "eta_t": eta_t_used,
            "flow_factor": turbine["flow_factor"] if turbine else _turbine_flow_factor(pr_t),
            "compressor_ood": bool(m_out.get("out_of_domain")),
            "turbine_ood": bool(turbine and (turbine["out_of_domain"] or anchor["out_of_domain"] or factor <= 0)),
            "Nc": Nc,
            "beta": beta,
            "Tt4_K": Tt4,
            "Tt3_K": T_t3,
            "Pt3_Pa": P_t3,
            "Pt4_Pa": P_t4,
            "Pt5_Pa": P_t5,
            "PR_t": pr_t,
            "Tt5_K": T_t5,
            "far_combustor": far_comb,
            "mdot_air_kg_s": mdot_air,
            "mdot_t_kg_s": mdot_t,
            "mdot_fuel_comb_kg_s": mdot_fuel,
            "mdot_nozzle": mdot_nozzle,
            "nozzle_npr": npr,
            "P9": P9,
            "V9": V9,
            "rho9": rho9,
            "r_ngv": r_ngv,
            "r_noz": r_noz,
        }
        return r_ngv, r_noz, st

    # Design-normalized map corrected speed: Nc_norm = (N/sqrt(theta_2)) / (N_des/sqrt(theta_2_des))
    # Reduces identically to N_mech_target_frac / sqrt(theta_2) at ISA SLS (theta_2_des == 1.0),
    # and guarantees Nc_norm == 1.0 at arbitrary Hot-Day / Cold-Day / Mach design points!
    Nc_from_Nmech = N_mech_target_frac * sqrt_theta_ratio
    Nc_try = min(1.08, Nc_from_Nmech)

    tt4_guess = max(720.0, min(Tt4_max_K, Tt4_des * (Nc_try ** 0.75) / max(1e-6, sqrt_theta_ratio)))
    for _ in range(12):
        try:
            _, _, st_init = _eval_res(Nc_try, 0.50, tt4_guess)
            if st_init["nozzle_npr"] > 1.06:
                break
        except ValueError:
            pass
        tt4_guess = min(1350.0, tt4_guess + 60.0)

    def _eval_fixed_Nc(beta: float, tt4: float):
        return _eval_res(Nc_try, beta, tt4)

    ok, (b_sol, tt4_sol), st = _solve_2d_newton(
        x0=(0.50, tt4_guess),
        bounds=((-0.10, 1.08), (580.0, 1500.0)),
        eval_fn=_eval_fixed_Nc,
    )

    if enforce_Tt4_limit and tt4_sol > Tt4_max_K + 0.5:
        def _eval_fixed_Tt4(beta: float, Nc_val: float):
            return _eval_res(Nc_val, beta, Tt4_max_K)

        nc_lo = min(0.35, max(0.25, 0.50 * Nc_try))
        nc_hi = max(nc_lo + 0.02, Nc_try)
        nc_init = max(nc_lo + 0.01, min(nc_hi, min(Nc_try, 0.98 * Nc_try)))
        ok2, (_b2, _nc2), st2 = _solve_2d_newton(
            x0=(max(-0.05, min(1.05, b_sol)), nc_init),
            bounds=((-0.05, 1.05), (nc_lo, nc_hi)),
            eval_fn=_eval_fixed_Tt4,
        )
        if not ok2:
            # Retry from neutral mid-map operating point before failing closed
            ok2_alt, (_b3, _nc3), st2_alt = _solve_2d_newton(
                x0=(0.50, max(nc_lo + 0.01, min(nc_hi, 0.85 * Nc_try))),
                bounds=((-0.05, 1.05), (nc_lo, nc_hi)),
                eval_fn=_eval_fixed_Tt4,
            )
            if ok2_alt or math.hypot(st2_alt["r_ngv"], st2_alt["r_noz"]) < math.hypot(st2["r_ngv"], st2["r_noz"]):
                ok2, st2 = ok2_alt, st2_alt
        # Fail-closed: NEVER report converged=True with Tt4 violating Tt4_max_K!
        ok, st = ok2, st2

    m = st["map"]
    res_norm = math.hypot(st["r_ngv"], st["r_noz"])
    V9 = float(st["V9"])
    P9 = float(st["P9"])
    rho9 = float(st["rho9"])
    mdot_nozzle = float(st["mdot_nozzle"])
    mdot_air = float(st["mdot_air_kg_s"])
    A9_eff_pt = mdot_nozzle / (rho9 * V9) if V9 > 1e-6 else 0.0
    net_thrust = nozzle_thrust_coeff * (mdot_nozzle * V9 + (P9 - P0) * A9_eff_pt) - mdot_air * V0

    return {
        **{k: st[k] for k in ("Nc", "beta", "Nt_corr", "eta_t", "flow_factor", "compressor_ood", "turbine_ood")},
        "mdot_c": float(m["mdot_c"]), "PR_c": float(m["PR_c"]), "rni_exact": float(rni),
        "solver_converged": bool(ok and res_norm < 1e-4),
        "converged": bool(ok and res_norm < 1e-4 and not st["out_of_domain"]),
        "out_of_domain": st["out_of_domain"],
        "residual_norm": round(res_norm, 8),
        "inlet_RNI": round(rni, 4),
        "rni_penalty_applied": bool(m["rni_penalty_applied"]),
        "SM_0D_pct": round(float(m["SM_nasa_pct"]), 2),
        "SM_flow_stellenbosch_pct": round(float(m["SM_flow_stellenbosch_pct"]), 2),
        "CM_flow_pct": round(float(m["CM_flow_pct"]), 2),
        "T0_K": float(T0),
        "P0_Pa": float(P0),
        "Tt2_K": float(T_t2),
        "Pt2_Pa": float(P_t2),
        "Tt3_C": round(float(st["Tt3_K"]) - 273.15, 2),
        "Tt3_K": float(st["Tt3_K"]),
        "Pt3_Pa": float(st["Pt3_Pa"]),
        "Pt4_Pa": float(st["Pt4_Pa"]),
        "Pt5_Pa": float(st["Pt5_Pa"]),
        "PR_t": float(st["PR_t"]),
        "Tt4_K": round(float(st["Tt4_K"]), 2),
        "Tt5_K": round(float(st["Tt5_K"]), 2),
        "mdot_air_kg_s": float(st["mdot_air_kg_s"]),
        "mdot_t_kg_s": float(st["mdot_t_kg_s"]),
        "mdot_fuel_comb_kg_s": float(st["mdot_fuel_comb_kg_s"]),
        "far_combustor": round(float(st["far_combustor"]), 6),
        "net_thrust_N": round(net_thrust, 3),
    }
