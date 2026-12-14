"""Step 1.1: 0D Real-Gas On-Design Brayton Cycle Solver & Parametric Trade Study.

Implements exact real-gas thermodynamics (NASA Glenn 7-coeff via cycle/thermo.py),
strictly avoiding the three errors documented in #002 (Aksoy 2026):
  1. Combustor efficiency eta_b is strictly in the numerator of heat addition.
  2. Shaft power balance is exact: Wt * eta_m = Wc + P_elec (no power-cycle BWR).
  3. EGT is defined as turbine exit total temperature T_t5 (not static T_9).

Generates:
  - cycle/design_point.json
  - cycle/trade_pareto.csv
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from cycle.thermo import (
    FAR_STOICH,
    P_STD,
    T_STD,
    gas_R,
    gas_cp,
    gas_gamma,
    gas_h,
    isa_atmosphere,
    P_ratio_isentropic,
    reynolds_number_index,
    sonic_throat_state,
    stagnation_from_static,
    T_from_h,
    T_isentropic,
)


@dataclass
class EngineDesignInput:
    """All inputs strictly in SI units."""
    altitude_m: float = 0.0
    mach: float = 0.0
    ambient_T_K: Optional[float] = None
    ambient_P_Pa: Optional[float] = None
    inlet_pressure_recovery: float = 0.990
    mdot_air_kg_s: float = 1.30
    compressor_pr: float = 4.50
    compressor_eff: float = 0.78
    combustor_eff: float = 0.96
    combustor_dp_frac: float = 0.050
    combustor_heat_loss_frac: float = 0.030
    fuel_lhv_J_kg: float = 43100000.0
    turbine_inlet_T_K: Optional[float] = 1200.0
    fuel_flow_kg_s: Optional[float] = None  # Alternative to specifying Tt4
    turbine_eff: float = 0.84
    mechanical_eff: float = 0.985
    shaft_power_offtake_W: float = 1500.0
    secondary_air_bleed_frac: float = 0.025
    bleed_returned_to_nozzle: bool = False  # Conservative: cooling bleed lost / low momentum
    bearing_lube_fuel_frac: float = 0.0     # Optional total-loss fuel-oil tap fraction of combustor fuel (#089 p.3, 16)
    nozzle_eff: float = 0.97                 # Adiabatic nozzle efficiency (C_v ~= sqrt(eta_n))
    nozzle_thrust_coeff: float = 1.0         # Gross thrust coeff C_fg (NASA Table I uses 0.99 with eta_n=1.0)
    nozzle_discharge_coeff: float = 0.98


@dataclass
class StationState:
    station: str
    description: str
    T_t_K: float
    P_t_Pa: float
    mdot_kg_s: float
    far: float
    cp_J_kgK: float
    gamma: float
    h_J_kg: float


@dataclass
class CycleResult:
    inputs: Dict[str, object]
    stations: Dict[str, Dict[str, object]]
    ambient_T_K: float
    ambient_P_Pa: float
    flight_V0_m_s: float
    inlet_RNI: float
    mdot_air_kg_s: float
    mdot_comb_air_kg_s: float
    mdot_bleed_kg_s: float
    mdot_fuel_kg_s: float
    mdot_turbine_kg_s: float
    mdot_nozzle_kg_s: float
    far_combustor: float
    far_overall: float
    compressor_work_W: float
    turbine_work_W: float
    turbine_pr: float
    shaft_balance_rel_err: float
    mass_balance_rel_err: float
    Tt3_C: float
    Tt4_C: float
    egt_Tt5_K: float
    egt_Tt5_C: float
    nozzle_static_T9_K: float
    nozzle_static_T9_C: float
    nozzle_static_P9_Pa: float
    nozzle_exit_V9_m_s: float
    nozzle_exit_M9: float
    nozzle_npr: float
    nozzle_npr_crit: float
    nozzle_choked: bool
    nozzle_area_eff_m2: float
    nozzle_area_geom_m2: float
    ngv_flow_capacity_SI: float  # mdot_t * sqrt(Tt4) / Pt4 [kg*sqrt(K)/(s*Pa)]
    gross_thrust_N: float
    ram_drag_N: float
    net_thrust_N: float
    specific_thrust_N_s_kg: float
    tsfc_kg_N_h: float
    tsfc_lbm_lbf_h: float
    thermal_eff: float
    propulsive_eff: float
    overall_eff: float


def _solve_combustor_far_for_Tt4(
    T_t3: float,
    T_t4: float,
    eta_b: float,
    heat_loss_frac: float,
    lhv: float,
) -> float:
    """Solve exact real-gas combustor energy balance for fuel-air ratio f = mf / ma_comb.

    h_air(T_t3) + f * LHV * eta_b * (1 - q_loss) = (1 + f) * h_gas(T_t4, f)
    """
    h3 = gas_h(T_t3, 0.0)
    eff_lhv = lhv * eta_b * (1.0 - heat_loss_frac)
    if T_t4 <= T_t3:
        raise ValueError(f"T_t4 ({T_t4:.2f} K) must exceed T_t3 ({T_t3:.2f} K)")

    # Fixed-point / secant iteration (converges in ~5 iterations to < 1e-12)
    f = (gas_h(T_t4, 0.018) - h3) / max(1.0, eff_lhv - gas_h(T_t4, 0.018))
    f = max(1e-6, min(FAR_STOICH * 0.95, f))
    for _ in range(30):
        h4 = gas_h(T_t4, f)
        f_new = (h4 - h3) / (eff_lhv - h4)
        if f_new <= 0.0 or f_new >= FAR_STOICH * 0.99:
            raise ValueError(f"Unphysical combustor FAR={f_new:.5f} at T_t4={T_t4:.1f} K")
        if abs(f_new - f) < 1e-12:
            return f_new
        f = f_new
    raise RuntimeError("Combustor FAR solver did not converge")


def _solve_combustor_Tt4_for_far(
    T_t3: float,
    far_comb: float,
    eta_b: float,
    heat_loss_frac: float,
    lhv: float,
) -> float:
    """Given combustor fuel-air ratio f = mf / ma_comb, solve exact real-gas T_t4."""
    h3 = gas_h(T_t3, 0.0)
    eff_lhv = lhv * eta_b * (1.0 - heat_loss_frac)
    h4_target = (h3 + far_comb * eff_lhv) / (1.0 + far_comb)
    return T_from_h(h4_target, far_comb, T_guess=T_t3 + 700.0)


def solve_on_design(inp: EngineDesignInput) -> CycleResult:
    """Solve single-shaft turbojet 0D Brayton cycle with exact real-gas thermo."""
    atm = isa_atmosphere(inp.altitude_m)
    T0 = atm.T_K if inp.ambient_T_K is None else inp.ambient_T_K
    P0 = atm.P_Pa if inp.ambient_P_Pa is None else inp.ambient_P_Pa

    # Station 0 -> 2: Inlet
    T_t2, P_t2_ideal, V0 = stagnation_from_static(T0, P0, inp.mach, far=0.0)
    P_t2 = P_t2_ideal * inp.inlet_pressure_recovery
    rni = reynolds_number_index(T_t2, P_t2)

    # Station 2 -> 3: Compressor
    P_t3 = P_t2 * inp.compressor_pr
    T_t3s = T_isentropic(T_t2, inp.compressor_pr, far=0.0)
    h_t2 = gas_h(T_t2, 0.0)
    h_t3s = gas_h(T_t3s, 0.0)
    h_t3 = h_t2 + (h_t3s - h_t2) / inp.compressor_eff
    T_t3 = T_from_h(h_t3, 0.0, T_guess=T_t3s + 40.0)
    W_c = inp.mdot_air_kg_s * (h_t3 - h_t2)

    # Bleed split at compressor exit
    mdot_bleed = inp.mdot_air_kg_s * inp.secondary_air_bleed_frac
    mdot_comb_air = inp.mdot_air_kg_s - mdot_bleed

    # Station 3 -> 4: Combustor
    P_t4 = P_t3 * (1.0 - inp.combustor_dp_frac)
    if inp.fuel_flow_kg_s is not None:
        mdot_f = inp.fuel_flow_kg_s
        far_comb = mdot_f / mdot_comb_air
        T_t4 = _solve_combustor_Tt4_for_far(
            T_t3, far_comb, inp.combustor_eff, inp.combustor_heat_loss_frac, inp.fuel_lhv_J_kg
        )
    elif inp.turbine_inlet_T_K is not None:
        T_t4 = inp.turbine_inlet_T_K
        far_comb = _solve_combustor_far_for_Tt4(
            T_t3, T_t4, inp.combustor_eff, inp.combustor_heat_loss_frac, inp.fuel_lhv_J_kg
        )
        mdot_f = far_comb * mdot_comb_air
    else:
        raise ValueError("Must specify either turbine_inlet_T_K or fuel_flow_kg_s")

    far_overall = mdot_f / inp.mdot_air_kg_s
    mdot_t = mdot_comb_air + mdot_f
    h_t4 = gas_h(T_t4, far_comb)

    # Station 4 -> 5: Turbine (Exact shaft work balance: Wt * eta_m = Wc + Pelec)
    W_t = (W_c + inp.shaft_power_offtake_W) / inp.mechanical_eff
    h_t5 = h_t4 - W_t / mdot_t
    if h_t5 <= gas_h(250.0, far_comb):
        raise ValueError("Insufficient turbine enthalpy to drive compressor and PMG")
    T_t5 = T_from_h(h_t5, far_comb, T_guess=T_t4 - 180.0)
    h_t5s = h_t4 - (h_t4 - h_t5) / inp.turbine_eff
    T_t5s = T_from_h(h_t5s, far_comb, T_guess=T_t5 - 30.0)
    P_t5 = P_t4 * P_ratio_isentropic(T_t4, T_t5s, far_comb)
    turbine_pr = P_t4 / P_t5

    # Shaft work & mass conservation checks
    shaft_balance_rel_err = abs(W_t * inp.mechanical_eff - (W_c + inp.shaft_power_offtake_W)) / max(1.0, W_c)
    mdot_nozzle = mdot_t + (mdot_bleed if inp.bleed_returned_to_nozzle else 0.0)
    far_nozzle = far_overall if inp.bleed_returned_to_nozzle else far_comb
    mass_balance_rel_err = abs((mdot_comb_air + mdot_bleed + mdot_f) - (inp.mdot_air_kg_s + mdot_f)) / inp.mdot_air_kg_s

    # If bleed returns downstream of turbine, enthalpy-mix it before nozzle
    if inp.bleed_returned_to_nozzle and mdot_bleed > 0.0:
        h_mix = (mdot_t * h_t5 + mdot_bleed * h_t3) / mdot_nozzle
        T_t5_noz = T_from_h(h_mix, far_nozzle, T_guess=T_t5)
    else:
        T_t5_noz = T_t5
    h_t5_noz = gas_h(T_t5_noz, far_nozzle)

    # Station 5 -> 9: Fixed Convergent Nozzle
    npr = P_t5 / P0
    T_star, P_crit, V_star, npr_crit = sonic_throat_state(
        T_t5_noz, P_t5, far=far_nozzle, nozzle_eff=inp.nozzle_eff
    )
    R_noz = gas_R(far_nozzle)

    if npr >= npr_crit:
        choked = True
        T9 = T_star
        P9 = P_crit
        V9 = V_star
        M9 = 1.0
    else:
        choked = False
        P9 = P0
        if P_t5 <= P0:
            T9 = T_t5_noz
            V9 = 0.0
            M9 = 0.0
        else:
            T9s = T_isentropic(T_t5_noz, P0 / P_t5, far=far_nozzle)
            h9s = gas_h(T9s, far_nozzle)
            h9 = h_t5_noz - inp.nozzle_eff * (h_t5_noz - h9s)
            T9 = T_from_h(h9, far_nozzle, T_guess=T9s)
            V9 = math.sqrt(max(0.0, 2.0 * (h_t5_noz - h9)))
            M9 = V9 / math.sqrt(gas_gamma(T9, far_nozzle) * R_noz * T9)

    rho9 = P9 / (R_noz * T9)
    A9_eff = mdot_nozzle / (rho9 * V9) if V9 > 1e-6 else 0.0
    A9_geom = A9_eff / inp.nozzle_discharge_coeff if A9_eff > 0.0 else 0.0

    # Thrust & performance metrics
    gross_thrust = inp.nozzle_thrust_coeff * (mdot_nozzle * V9 + (P9 - P0) * A9_eff)
    ram_drag = inp.mdot_air_kg_s * V0
    net_thrust = gross_thrust - ram_drag
    specific_thrust = net_thrust / inp.mdot_air_kg_s
    mdot_f_total_tank = mdot_f * (1.0 + max(0.0, inp.bearing_lube_fuel_frac))
    tsfc_kg_N_h = (mdot_f_total_tank * 3600.0) / net_thrust if net_thrust > 0.0 else float("inf")
    # 1 kg/(N*h) = 9.80665 (lbm/h)/lbf
    tsfc_lbm_lbf_h = tsfc_kg_N_h * 9.80665

    # Efficiencies
    fuel_power = mdot_f * inp.fuel_lhv_J_kg
    ke_gain = 0.5 * (mdot_nozzle * V9 * V9 - inp.mdot_air_kg_s * V0 * V0)
    thermal_eff = ke_gain / fuel_power if fuel_power > 0.0 else 0.0
    if V0 > 0.0 and net_thrust > 0.0:
        propulsive_eff = (net_thrust * V0) / max(1e-9, ke_gain)
        overall_eff = (net_thrust * V0) / fuel_power
    else:
        propulsive_eff = 0.0
        overall_eff = 0.0

    ngv_flow_cap = mdot_t * math.sqrt(T_t4) / P_t4

    def _mk_station(st: str, desc: str, Tt: float, Pt: float, mdot: float, f: float) -> Dict[str, object]:
        return asdict(
            StationState(
                station=st,
                description=desc,
                T_t_K=round(Tt, 3),
                P_t_Pa=round(Pt, 2),
                mdot_kg_s=round(mdot, 6),
                far=round(f, 6),
                cp_J_kgK=round(gas_cp(Tt, f), 2),
                gamma=round(gas_gamma(Tt, f), 5),
                h_J_kg=round(gas_h(Tt, f), 1),
            )
        )

    stations = {
        "0": _mk_station("0", "Ambient static", T0, P0, inp.mdot_air_kg_s, 0.0),
        "2": _mk_station("2", "Compressor inlet", T_t2, P_t2, inp.mdot_air_kg_s, 0.0),
        "3": _mk_station("3", "Compressor exit / Diffuser exit", T_t3, P_t3, inp.mdot_air_kg_s, 0.0),
        "4": _mk_station("4", "Combustor exit / Turbine inlet (NGV)", T_t4, P_t4, mdot_t, far_comb),
        "5": _mk_station("5", "Turbine exit (EGT station)", T_t5, P_t5, mdot_t, far_comb),
        "9": _mk_station("9", "Nozzle exit (static T9/P9 in summary)", T_t5_noz, P_t5, mdot_nozzle, far_nozzle),
    }

    return CycleResult(
        inputs=asdict(inp),
        stations=stations,
        ambient_T_K=round(T0, 3),
        ambient_P_Pa=round(P0, 2),
        flight_V0_m_s=round(V0, 3),
        inlet_RNI=round(rni, 5),
        mdot_air_kg_s=round(inp.mdot_air_kg_s, 6),
        mdot_comb_air_kg_s=round(mdot_comb_air, 6),
        mdot_bleed_kg_s=round(mdot_bleed, 6),
        mdot_fuel_kg_s=round(mdot_f, 6),
        mdot_turbine_kg_s=round(mdot_t, 6),
        mdot_nozzle_kg_s=round(mdot_nozzle, 6),
        far_combustor=round(far_comb, 6),
        far_overall=round(far_overall, 6),
        compressor_work_W=round(W_c, 2),
        turbine_work_W=round(W_t, 2),
        turbine_pr=round(turbine_pr, 5),
        shaft_balance_rel_err=shaft_balance_rel_err,
        mass_balance_rel_err=mass_balance_rel_err,
        Tt3_C=round(T_t3 - 273.15, 2),
        Tt4_C=round(T_t4 - 273.15, 2),
        egt_Tt5_K=round(T_t5, 3),
        egt_Tt5_C=round(T_t5 - 273.15, 2),
        nozzle_static_T9_K=round(T9, 3),
        nozzle_static_T9_C=round(T9 - 273.15, 2),
        nozzle_static_P9_Pa=round(P9, 2),
        nozzle_exit_V9_m_s=round(V9, 3),
        nozzle_exit_M9=round(M9, 5),
        nozzle_npr=round(npr, 5),
        nozzle_npr_crit=round(npr_crit, 5),
        nozzle_choked=choked,
        nozzle_area_eff_m2=round(A9_eff, 7),
        nozzle_area_geom_m2=round(A9_geom, 7),
        ngv_flow_capacity_SI=ngv_flow_cap,
        gross_thrust_N=round(gross_thrust, 3),
        ram_drag_N=round(ram_drag, 3),
        net_thrust_N=round(net_thrust, 3),
        specific_thrust_N_s_kg=round(specific_thrust, 3),
        tsfc_kg_N_h=round(tsfc_kg_N_h, 6),
        tsfc_lbm_lbf_h=round(tsfc_lbm_lbf_h, 5),
        thermal_eff=round(thermal_eff, 5),
        propulsive_eff=round(propulsive_eff, 5),
        overall_eff=round(overall_eff, 5),
    )


def size_mdot_for_target_thrust(base_inp: EngineDesignInput, target_thrust_N: float) -> CycleResult:
    """Solve exact inlet air mass flow mdot_air_kg_s to hit target_thrust_N."""
    lo, hi = 0.05, 10.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        trial = EngineDesignInput(**{**asdict(base_inp), "mdot_air_kg_s": mid})
        res = solve_on_design(trial)
        if abs(res.net_thrust_N - target_thrust_N) < 1e-6:
            return res
        if res.net_thrust_N < target_thrust_N:
            lo = mid
        else:
            hi = mid
    trial = EngineDesignInput(**{**asdict(base_inp), "mdot_air_kg_s": 0.5 * (lo + hi)})
    return solve_on_design(trial)


def build_je180_design_input(req_path: Path) -> Tuple[EngineDesignInput, Dict[str, object]]:
    """Construct JE-180 baseline EngineDesignInput from configs/requirements.yaml."""
    cfg = yaml.safe_load(req_path.read_text(encoding="utf-8"))
    dp = cfg["design_point_baseline"]
    inp = EngineDesignInput(
        altitude_m=float(dp["altitude_m"]),
        mach=float(dp["mach"]),
        ambient_T_K=float(dp["ambient_T_K"]),
        ambient_P_Pa=float(dp["ambient_P_Pa"]),
        inlet_pressure_recovery=float(dp["inlet_pressure_recovery_static"]),
        mdot_air_kg_s=1.30,  # Will be sized to 800 N
        compressor_pr=float(dp["compressor_pressure_ratio"]),
        compressor_eff=float(dp["compressor_isentropic_eff"]),
        combustor_eff=float(dp["combustor_eff"]),
        combustor_dp_frac=float(dp["combustor_dp_frac"]),
        combustor_heat_loss_frac=float(dp["combustor_heat_loss_frac"]),
        fuel_lhv_J_kg=float(dp["fuel"]["lhv_J_per_kg"]),
        turbine_inlet_T_K=float(dp["turbine_inlet_T_K"]),
        turbine_eff=float(dp["turbine_isentropic_eff_hot"]),
        mechanical_eff=float(dp["mechanical_eff"]),
        shaft_power_offtake_W=float(dp["shaft_power_offtake_W"]),
        secondary_air_bleed_frac=float(dp["secondary_air_bleed_frac"]),
        bleed_returned_to_nozzle=False,
        nozzle_eff=float(dp["nozzle_velocity_coeff"]) ** 2,
        nozzle_thrust_coeff=1.0,
        nozzle_discharge_coeff=float(dp["nozzle_discharge_coeff"]),
    )
    return inp, cfg


def run_step_1_1(root: Path = Path(".")) -> Dict[str, object]:
    """Execute Step 1.1: size JE-180 baseline, run sensitivity & Pareto trade study."""
    req_path = root / "configs" / "requirements.yaml"
    base_inp, cfg = build_je180_design_input(req_path)
    target_F = float(cfg["mission"]["thrust_sls_nominal_N"])

    # 1. Size nominal JE-180 baseline at 800 N SLS
    nom = size_mdot_for_target_thrust(base_inp, target_F)

    # 2. Sensitivity sweep on compressor efficiency & casing heat loss (holding mdot fixed)
    eta_c_sensitivity = []
    for eta_c in (0.72, 0.74, 0.76, 0.78, 0.80, 0.82):
        trial = EngineDesignInput(**{**asdict(base_inp), "mdot_air_kg_s": nom.mdot_air_kg_s, "compressor_eff": eta_c})
        r = solve_on_design(trial)
        eta_c_sensitivity.append({
            "compressor_eff": eta_c,
            "net_thrust_N": r.net_thrust_N,
            "tsfc_kg_N_h": r.tsfc_kg_N_h,
            "Tt3_C": r.Tt3_C,
            "egt_Tt5_C": r.egt_Tt5_C,
            "nozzle_npr": r.nozzle_npr,
            "nozzle_choked": r.nozzle_choked,
        })

    heat_loss_sensitivity = []
    for qloss in (0.00, 0.03, 0.06, 0.10):
        trial = EngineDesignInput(**{**asdict(base_inp), "mdot_air_kg_s": nom.mdot_air_kg_s, "combustor_heat_loss_frac": qloss})
        r = solve_on_design(trial)
        heat_loss_sensitivity.append({
            "combustor_heat_loss_frac": qloss,
            "net_thrust_N": r.net_thrust_N,
            "tsfc_kg_N_h": r.tsfc_kg_N_h,
            "far_combustor": r.far_combustor,
            "mdot_fuel_kg_s": r.mdot_fuel_kg_s,
        })

    # Explicit total-loss fuel-oil bearing lubrication TSFC accounting (#089 p.3, 16:
    # excluding bearing lubrication flow in JetCat P300-RX caused >5% fuel/TSFC bias).
    lube_tsfc_budget = []
    tsfc_target_hi = float(cfg["preliminary_mechanical_bounds"]["tsfc_sls_target_range_kg_per_N_h"][1])
    for label, lube_frac in (
        ("combustor_only_0pct_baseline", 0.0),
        ("JE180_nominal_3pct_total_loss_tap", 0.030),
        ("JE180_high_lube_5pct_tap", 0.050),
        ("JetCat_P300RX_1of13_analog_8_33pct_comb", 1.0 / 12.0),
    ):
        trial = EngineDesignInput(**{
            **asdict(base_inp),
            "mdot_air_kg_s": nom.mdot_air_kg_s,
            "bearing_lube_fuel_frac": lube_frac,
        })
        r = solve_on_design(trial)
        mdot_lube_g_s = nom.mdot_fuel_kg_s * lube_frac * 1000.0
        mdot_tank_g_s = nom.mdot_fuel_kg_s * (1.0 + lube_frac) * 1000.0
        lube_tsfc_budget.append({
            "case": label,
            "lube_tap_pct_of_combustor_fuel": round(lube_frac * 100.0, 2),
            "lube_tap_pct_of_total_tank_flow": round((lube_frac / (1.0 + lube_frac)) * 100.0, 2),
            "mdot_combustor_fuel_g_s": round(nom.mdot_fuel_kg_s * 1000.0, 3),
            "mdot_bearing_lube_g_s": round(mdot_lube_g_s, 3),
            "mdot_total_tank_fuel_g_s": round(mdot_tank_g_s, 3),
            "tsfc_total_tank_kg_N_h": r.tsfc_kg_N_h,
            "tsfc_penalty_pct": round(lube_frac * 100.0, 2),
            "within_JE180_tsfc_ceiling_0_132": bool(r.tsfc_kg_N_h <= tsfc_target_hi),
        })

    # Fallback PR=4.2 check (sized to 800 N)
    fallback_inp = EngineDesignInput(**{**asdict(base_inp), "compressor_pr": 4.20})
    fallback_res = size_mdot_for_target_thrust(fallback_inp, target_F)

    # 3. Parametric trade study & non-dominated Pareto front (minimize TSFC, maximize F_s)
    trade_rows: List[Dict[str, object]] = []
    pr_grid = [round(3.6 + 0.1 * i, 2) for i in range(17)]        # 3.6 .. 5.2
    tt4_grid = [1120.0 + 20.0 * j for j in range(8)]               # 1120 .. 1260 K
    egt_limit_C = float(cfg["preliminary_mechanical_bounds"]["egt_total_max_C"])

    for pr in pr_grid:
        for tt4 in tt4_grid:
            trial = EngineDesignInput(**{**asdict(base_inp), "compressor_pr": pr, "turbine_inlet_T_K": tt4})
            r = size_mdot_for_target_thrust(trial, target_F)
            # Check SL M=0.8 Tt3 at same PR for Ti-6Al-4V thermal bound
            sl_m08_inp = EngineDesignInput(**{
                **asdict(base_inp),
                "mach": 0.8,
                "inlet_pressure_recovery": float(cfg["design_point_baseline"]["inlet_pressure_recovery_flight"]),
                "mdot_air_kg_s": r.mdot_air_kg_s * 1.4,
                "compressor_pr": pr,
                "turbine_inlet_T_K": tt4,
            })
            r_dash = solve_on_design(sl_m08_inp)
            feasible = (
                4.2 <= pr <= 4.6
                and r.egt_Tt5_C <= egt_limit_C
                and r_dash.Tt3_C <= 300.0
                and r.nozzle_choked
            )
            trade_rows.append({
                "PR_c": pr,
                "Tt4_K": tt4,
                "mdot_air_800N_kg_s": r.mdot_air_kg_s,
                "specific_thrust_N_s_kg": r.specific_thrust_N_s_kg,
                "tsfc_kg_N_h": r.tsfc_kg_N_h,
                "tsfc_lbm_lbf_h": r.tsfc_lbm_lbf_h,
                "Tt3_SLS_C": r.Tt3_C,
                "Tt3_SL_M08_C": r_dash.Tt3_C,
                "EGT_Tt5_C": r.egt_Tt5_C,
                "NPR_SLS": r.nozzle_npr,
                "choked_SLS": r.nozzle_choked,
                "A9_geom_cm2": round(r.nozzle_area_geom_m2 * 1e4, 3),
                "feasible_JE180": feasible,
                "pareto_front": False,
            })

    # Compute non-dominated Pareto front among feasible JE-180 designs
    # Objectives: minimize tsfc_kg_N_h, maximize specific_thrust_N_s_kg
    feas_idx = [i for i, row in enumerate(trade_rows) if row["feasible_JE180"]]
    for i in feas_idx:
        dominated = False
        ti, fsi = trade_rows[i]["tsfc_kg_N_h"], trade_rows[i]["specific_thrust_N_s_kg"]
        for j in feas_idx:
            if i == j:
                continue
            tj, fsj = trade_rows[j]["tsfc_kg_N_h"], trade_rows[j]["specific_thrust_N_s_kg"]
            if tj <= ti and fsj >= fsi and (tj < ti or fsj > fsi):
                dominated = True
                break
        trade_rows[i]["pareto_front"] = not dominated

    # Write cycle/trade_pareto.csv
    cycle_dir = root / "cycle"
    cycle_dir.mkdir(parents=True, exist_ok=True)
    csv_path = cycle_dir / "trade_pareto.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(trade_rows[0].keys()))
        writer.writeheader()
        writer.writerows(trade_rows)

    # Write cycle/design_point.json
    output = {
        "metadata": {
            "engine_code": cfg["metadata"]["engine_code"],
            "step": "Phase 1 - Step 1.1 (0D On-Design Real-Gas Cycle)",
            "thermo_model": "NASA Glenn 7-coefficient polynomials (dry air + lean C12H23 Jet-A combustion products)",
            "evidence_notes": (
                "Avoids #002 equations (eta_b, BWR, static EGT bugs); sized for 800 N SLS with 2.5% rear-bearing bleed, "
                "1.5 kW PMG, 3.0% casing heat loss (#087/#088 CHT boundary), plus explicit total-loss bearing fuel-oil "
                "TSFC accounting (#089 p.3, 16)."
            ),
        },
        "nominal_design_point": asdict(nom),
        "fallback_PR42_design_point": {
            "compressor_pr": 4.2,
            "mdot_air_kg_s": fallback_res.mdot_air_kg_s,
            "net_thrust_N": fallback_res.net_thrust_N,
            "tsfc_kg_N_h": fallback_res.tsfc_kg_N_h,
            "egt_Tt5_C": fallback_res.egt_Tt5_C,
            "nozzle_npr": fallback_res.nozzle_npr,
            "nozzle_choked": fallback_res.nozzle_choked,
        },
        "sensitivity_compressor_eff": eta_c_sensitivity,
        "sensitivity_casing_heat_loss": heat_loss_sensitivity,
        "fuel_oil_lubrication_tsfc_budget_089": lube_tsfc_budget,
        "pareto_summary": {
            "total_grid_points": len(trade_rows),
            "feasible_points": len(feas_idx),
            "pareto_optimal_points": sum(1 for row in trade_rows if row["pareto_front"]),
        },
    }
    json_path = cycle_dir / "design_point.json"
    json_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    return output


if __name__ == "__main__":
    res = run_step_1_1()
    dp = res["nominal_design_point"]
    print(f"JE-180 SLS Design Point: F={dp['net_thrust_N']:.2f} N, mdot={dp['mdot_air_kg_s']:.4f} kg/s, "
          f"TSFC={dp['tsfc_kg_N_h']:.5f} kg/(N*h) ({dp['tsfc_lbm_lbf_h']:.3f} lb/(lbf*h)), "
          f"Tt3={dp['Tt3_C']:.1f} C, EGT(Tt5)={dp['egt_Tt5_C']:.1f} C, T9_static={dp['nozzle_static_T9_C']:.1f} C, "
          f"NPR={dp['nozzle_npr']:.3f} (crit {dp['nozzle_npr_crit']:.3f}, choked={dp['nozzle_choked']}), "
          f"A9_geom={dp['nozzle_area_geom_m2']*1e4:.2f} cm2")
    for s in res["sensitivity_compressor_eff"]:
        print(f"  eta_c={s['compressor_eff']:.2f}: F={s['net_thrust_N']:.1f} N, TSFC={s['tsfc_kg_N_h']:.5f}, EGT={s['egt_Tt5_C']:.1f} C, NPR={s['nozzle_npr']:.3f}")
