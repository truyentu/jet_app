"""Exact real-gas thermodynamics using NASA Glenn 7-coefficient polynomials.

Computes temperature- and fuel-air-ratio-dependent cp(T, f), h(T, f), s0(T, f),
R(f), and gamma(T, f) for dry air and complete lean combustion products of
Jet-A (C12H23). Uses exact analytic integration of cp(T) and cp(T)/T with
Newton-Raphson inversion for isentropic compression/expansion and nozzle choking.

All quantities strictly in SI units (K, Pa, J/kg, J/(kg*K), kg/m^3, m/s).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Tuple

R_UNIVERSAL = 8.31446261815324  # J/(mol*K)
T_REF = 298.15                  # K
P_STD = 101325.0                # Pa
T_STD = 288.15                  # K
G0 = 9.80665                    # m/s^2

# Molar masses [kg/mol] (IUPAC)
MOLAR_MASS: Dict[str, float] = {
    "N2": 0.0280134,
    "O2": 0.0319988,
    "Ar": 0.0399480,
    "CO2": 0.0440095,
    "H2O": 0.01801528,
}

# Dry air mole fractions (ISO 2533 / NASA standard dry air)
DRY_AIR_MOLE_FRAC: Dict[str, float] = {
    "N2": 0.78084,
    "O2": 0.20946,
    "Ar": 0.00934,
    "CO2": 0.00036,
    "H2O": 0.0,
}

# Jet-A surrogate fuel: C12H23 (H/C molar ratio = 1.9167)
FUEL_C = 12.0
FUEL_H = 23.0
FUEL_MOLAR_MASS = FUEL_C * 0.012011 + FUEL_H * 0.00100794  # 0.1673146 kg/mol

# NASA 7-coefficient polynomials (GRI-Mech 3.0 / NASA Glenn)
# Format: (T_mid, low_coeffs[a1..a7], high_coeffs[a1..a7])
# cp/R = a1 + a2*T + a3*T^2 + a4*T^3 + a5*T^4
# h/(R*T) = a1 + a2*T/2 + a3*T^2/3 + a4*T^3/4 + a5*T^4/5 + a6/T
# s0/R = a1*ln(T) + a2*T + a3*T^2/2 + a4*T^3/3 + a5*T^4/4 + a7
NASA7: Dict[str, Tuple[float, Tuple[float, ...], Tuple[float, ...]]] = {
    "N2": (
        1000.0,
        (3.53100528e+00, -1.23660988e-04, -5.02999433e-07, 2.43530612e-09, -1.40881235e-12, -1.04697628e+03, 2.96747039e+00),
        (2.95257637e+00,  1.39690040e-03, -4.92631603e-07, 7.86010195e-11, -4.60755204e-15, -9.23948688e+02, 5.87188762e+00),
    ),
    "O2": (
        1000.0,
        (3.78245636e+00, -2.99673416e-03, 9.84730201e-06, -9.68129509e-09, 3.24372837e-12, -1.06394356e+03, 3.65767573e+00),
        (3.28253784e+00, 1.48308754e-03, -7.57966669e-07, 2.09470555e-10, -2.16717794e-14, -1.08845772e+03, 5.45323129e+00),
    ),
    "Ar": (
        1000.0,
        (2.50000000e+00, 0.0, 0.0, 0.0, 0.0, -7.45375000e+02, 4.37967491e+00),
        (2.50000000e+00, 0.0, 0.0, 0.0, 0.0, -7.45375000e+02, 4.37967491e+00),
    ),
    "CO2": (
        1000.0,
        (2.35677352e+00, 8.98459677e-03, -7.12356269e-06, 2.45919022e-09, -1.43699548e-13, -4.83719697e+04, 9.90105222e+00),
        (3.85746029e+00, 4.41437026e-03, -2.21481404e-06, 5.23490188e-10, -4.72084164e-14, -4.87591660e+04, 2.27163806e+00),
    ),
    "H2O": (
        1000.0,
        (4.19864056e+00, -2.03643410e-03, 6.52040211e-06, -5.48797062e-09, 1.77197817e-12, -3.02937267e+04, -8.49032208e-01),
        (3.03399249e+00, 2.17691804e-03, -1.64072518e-07, -9.70419870e-11, 1.68200992e-14, -3.00042971e+04, 4.96677010e+00),
    ),
}

M_AIR = sum(DRY_AIR_MOLE_FRAC[s] * MOLAR_MASS[s] for s in DRY_AIR_MOLE_FRAC)
O2_STOICH_PER_MOL_FUEL = FUEL_C + FUEL_H / 4.0  # 17.75 mol O2 / mol C12H23
AIR_MOLES_STOICH_PER_MOL_FUEL = O2_STOICH_PER_MOL_FUEL / DRY_AIR_MOLE_FRAC["O2"]
FAR_STOICH = FUEL_MOLAR_MASS / (AIR_MOLES_STOICH_PER_MOL_FUEL * M_AIR)  # ~0.06808


def _species_coeffs(species: str, T: float) -> Tuple[float, ...]:
    t_mid, low, high = NASA7[species]
    return low if T <= t_mid else high


def _species_cp_over_R(species: str, T: float) -> float:
    a1, a2, a3, a4, a5, _, _ = _species_coeffs(species, T)
    return a1 + T * (a2 + T * (a3 + T * (a4 + T * a5)))


def _species_h_molar(species: str, T: float) -> float:
    """Absolute molar enthalpy h(T) [J/mol] including formation enthalpy."""
    a1, a2, a3, a4, a5, a6, _ = _species_coeffs(species, T)
    return R_UNIVERSAL * T * (
        a1
        + a2 * T / 2.0
        + a3 * (T ** 2) / 3.0
        + a4 * (T ** 3) / 4.0
        + a5 * (T ** 4) / 5.0
        + a6 / T
    )


def _species_h_sensible_molar(species: str, T: float) -> float:
    """Sensible molar enthalpy h(T) - h(T_REF) [J/mol]."""
    return _species_h_molar(species, T) - _species_h_molar(species, T_REF)


def _species_s0_molar(species: str, T: float) -> float:
    """Standard-state molar entropy s0(T) [J/(mol*K)]."""
    a1, a2, a3, a4, a5, _, a7 = _species_coeffs(species, T)
    return R_UNIVERSAL * (
        a1 * math.log(T)
        + a2 * T
        + a3 * (T ** 2) / 2.0
        + a4 * (T ** 3) / 3.0
        + a5 * (T ** 4) / 4.0
        + a7
    )


def product_mole_fractions(far: float) -> Tuple[Dict[str, float], float]:
    """Return (mole_fractions, mixture_molar_mass_kg_per_mol) for lean Jet-A products.

    far: fuel-to-air mass ratio mf / ma >= 0.
    """
    if far < 0.0:
        raise ValueError(f"Fuel-air ratio must be >= 0, got {far}")
    if far > FAR_STOICH * 0.999:
        raise ValueError(
            f"Fuel-air ratio {far:.5f} exceeds lean complete-combustion limit ({FAR_STOICH:.5f})"
        )
    if far == 0.0:
        return dict(DRY_AIR_MOLE_FRAC), M_AIR

    # Basis: 1 mol dry air (mass = M_AIR kg), fuel mass = far * M_AIR kg
    n_fuel = (far * M_AIR) / FUEL_MOLAR_MASS
    n_species = {
        "N2": DRY_AIR_MOLE_FRAC["N2"],
        "O2": DRY_AIR_MOLE_FRAC["O2"] - n_fuel * O2_STOICH_PER_MOL_FUEL,
        "Ar": DRY_AIR_MOLE_FRAC["Ar"],
        "CO2": DRY_AIR_MOLE_FRAC["CO2"] + n_fuel * FUEL_C,
        "H2O": n_fuel * (FUEL_H / 2.0),
    }
    n_total = sum(n_species.values())
    y = {s: n / n_total for s, n in n_species.items()}
    m_mix = sum(y[s] * MOLAR_MASS[s] for s in y)
    return y, m_mix


def gas_R(far: float = 0.0) -> float:
    """Specific gas constant R [J/(kg*K)]."""
    _, m_mix = product_mole_fractions(far)
    return R_UNIVERSAL / m_mix


def gas_cp(T: float, far: float = 0.0) -> float:
    """Specific heat at constant pressure cp(T, far) [J/(kg*K)]."""
    y, m_mix = product_mole_fractions(far)
    cp_molar = R_UNIVERSAL * sum(y[s] * _species_cp_over_R(s, T) for s in y if y[s] > 0.0)
    return cp_molar / m_mix


def gas_gamma(T: float, far: float = 0.0) -> float:
    """Specific heat ratio gamma(T, far) = cp / (cp - R)."""
    cp = gas_cp(T, far)
    r = gas_R(far)
    return cp / (cp - r)


def gas_h(T: float, far: float = 0.0) -> float:
    """Specific sensible enthalpy h(T, far) referenced to T_REF=298.15 K [J/kg]."""
    y, m_mix = product_mole_fractions(far)
    h_molar = sum(y[s] * _species_h_sensible_molar(s, T) for s in y if y[s] > 0.0)
    return h_molar / m_mix


def gas_s0(T: float, far: float = 0.0) -> float:
    """Temperature-dependent part of specific entropy s0(T, far) [J/(kg*K)]."""
    y, m_mix = product_mole_fractions(far)
    s0_molar = sum(y[s] * _species_s0_molar(s, T) for s in y if y[s] > 0.0)
    return s0_molar / m_mix


def T_from_h(h_target: float, far: float = 0.0, T_guess: float = 800.0) -> float:
    """Invert h(T, far) = h_target using Newton-Raphson to < 1e-9 K."""
    T = max(200.0, min(3200.0, T_guess))
    for _ in range(40):
        err = gas_h(T, far) - h_target
        if abs(err) < 1e-7:
            return T
        dT = err / gas_cp(T, far)
        T = max(200.0, min(3400.0, T - dT))
        if abs(dT) < 1e-9:
            return T
    raise RuntimeError(f"T_from_h did not converge for h={h_target}, far={far}")


def T_isentropic(T1: float, P_ratio: float, far: float = 0.0) -> float:
    """Exact real-gas isentropic final temperature for P2/P1 = P_ratio.

    Solves s0(T2, far) - s0(T1, far) = R(far) * ln(P_ratio).
    """
    r = gas_R(far)
    s0_target = gas_s0(T1, far) + r * math.log(P_ratio)
    g1 = gas_gamma(T1, far)
    T = max(200.0, min(3200.0, T1 * (P_ratio ** ((g1 - 1.0) / g1))))
    for _ in range(40):
        err = gas_s0(T, far) - s0_target
        if abs(err) < 1e-10:
            return T
        ds_dT = gas_cp(T, far) / T
        dT = err / ds_dT
        T = max(200.0, min(3400.0, T - dT))
        if abs(dT) < 1e-9:
            return T
    raise RuntimeError(f"T_isentropic did not converge for T1={T1}, PR={P_ratio}")


def P_ratio_isentropic(T1: float, T2: float, far: float = 0.0) -> float:
    """Exact real-gas isentropic pressure ratio P2/P1 from T1 to T2."""
    r = gas_R(far)
    return math.exp((gas_s0(T2, far) - gas_s0(T1, far)) / r)


def speed_of_sound(T: float, far: float = 0.0) -> float:
    """Real-gas acoustic velocity a = sqrt(gamma(T, far) * R(far) * T) [m/s]."""
    return math.sqrt(gas_gamma(T, far) * gas_R(far) * T)


def stagnation_from_static(T_s: float, P_s: float, mach: float, far: float = 0.0) -> Tuple[float, float, float]:
    """Return (T_t, P_t, V) from static (T_s, P_s, mach) using exact real-gas relations."""
    if mach <= 0.0:
        return T_s, P_s, 0.0
    a = speed_of_sound(T_s, far)
    V = mach * a
    h_t = gas_h(T_s, far) + 0.5 * V * V
    T_t = T_from_h(h_t, far, T_guess=T_s * (1.0 + 0.2 * mach * mach))
    P_t = P_s * P_ratio_isentropic(T_s, T_t, far)
    return T_t, P_t, V


def sonic_throat_state(
    T_t: float,
    P_t: float,
    far: float = 0.0,
    nozzle_eff: float = 1.0,
) -> Tuple[float, float, float, float]:
    """Exact real-gas sonic (M=1) throat state for given (T_t, P_t, far, eta_n).

    Solves h(T_t) - h(T_s) = 0.5 * gamma(T_s) * R * T_s, then computes P_crit
    accounting for nozzle adiabatic efficiency eta_n = (h_t - h_s)/(h_t - h_ss).
    Returns (T_star, P_crit, V_star, NPR_crit).
    """
    h_t = gas_h(T_t, far)
    r = gas_R(far)
    g0 = gas_gamma(T_t, far)
    T_s = T_t * (2.0 / (g0 + 1.0))

    for _ in range(40):
        g = gas_gamma(T_s, far)
        f_val = (h_t - gas_h(T_s, far)) - 0.5 * g * r * T_s
        if abs(f_val) < 1e-6:
            break
        # Finite-difference derivative (smooth and exact)
        eps = 1e-4
        g_p = gas_gamma(T_s + eps, far)
        f_p = (h_t - gas_h(T_s + eps, far)) - 0.5 * g_p * r * (T_s + eps)
        df = (f_p - f_val) / eps
        dT = f_val / df
        T_s = max(200.0, min(T_t - 1.0, T_s - dT))
        if abs(dT) < 1e-9:
            break

    h_s = gas_h(T_s, far)
    V_star = math.sqrt(max(0.0, 2.0 * (h_t - h_s)))
    h_ss = h_t - (h_t - h_s) / nozzle_eff
    T_ss = T_from_h(h_ss, far, T_guess=T_s)
    P_crit = P_t * P_ratio_isentropic(T_t, T_ss, far)
    npr_crit = P_t / P_crit
    return T_s, P_crit, V_star, npr_crit


def sutherland_viscosity(T: float) -> float:
    """Dynamic viscosity of air via Sutherland's law [Pa*s]."""
    mu_ref = 1.716e-5
    T_0 = 273.15
    S = 110.4
    return mu_ref * ((T / T_0) ** 1.5) * (T_0 + S) / (T + S)


@dataclass(frozen=True)
class AtmosphereState:
    altitude_m: float
    T_K: float
    P_Pa: float
    rho_kg_m3: float
    a_m_s: float
    mu_Pa_s: float


def isa_atmosphere(altitude_m: float) -> AtmosphereState:
    """International Standard Atmosphere (ISA 1975) from 0 to 20,000 m."""
    if altitude_m < -500.0 or altitude_m > 20000.0:
        raise ValueError(f"Altitude {altitude_m} m outside supported range [-500, 20000] m")
    R_air = gas_R(0.0)
    L = 0.0065  # K/m troposphere lapse rate
    if altitude_m <= 11000.0:
        T = T_STD - L * altitude_m
        P = P_STD * ((T / T_STD) ** (G0 / (R_air * L)))
    else:
        T_11 = T_STD - L * 11000.0
        P_11 = P_STD * ((T_11 / T_STD) ** (G0 / (R_air * L)))
        T = T_11
        P = P_11 * math.exp(-G0 * (altitude_m - 11000.0) / (R_air * T_11))
    rho = P / (R_air * T)
    a = speed_of_sound(T, 0.0)
    mu = sutherland_viscosity(T)
    return AtmosphereState(altitude_m=altitude_m, T_K=T, P_Pa=P, rho_kg_m3=rho, a_m_s=a, mu_Pa_s=mu)


def reynolds_number_index(T_t2: float, P_t2: float) -> float:
    """Inlet Reynolds Number Index (RNI) per NASA TM-X-3463 (#040 Table III p.20).

    RNI = delta_2 / (phi_2 * sqrt(theta_2)), where phi_2 = mu(T_t2) / mu(288.15 K).
    """
    delta_2 = P_t2 / P_STD
    theta_2 = T_t2 / T_STD
    phi_2 = sutherland_viscosity(T_t2) / sutherland_viscosity(T_STD)
    return delta_2 / (phi_2 * math.sqrt(theta_2))
