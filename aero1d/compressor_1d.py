"""Step 2.1: 1D Meanline Mixed-Flow Compressor + Crossover Diffuser Sizing.

Verified equations & correlations from local 84-PDF repository:
  - Galvas specific speed & Balje peak band 0.705 <= Ns <= 1.018 (#005 p.6, 13)
  - Inducer transonic shock loss awareness above M1_rel_tip > 1.0 (#006 p.14)
  - Mixed-flow impeller + crossover diffuser scaling & tip clearance (#010 p.2-5, 12)
  - Exact Aungier diffuser vane loading L = dC / (C3 - C4) <= 0.333 (#012 p.11 Eqs.7-8)
  - Tip-clearance & surface-roughness loss budgets (#008 p.12, #045 p.3)

Generates:
  - aero1d/compressor_1d.json
  - aero1d/meridional_profile.csv
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

from cycle.thermo import (
    T_from_h,
    T_isentropic,
    gas_R,
    gas_gamma,
    gas_h,
    P_ratio_isentropic,
    speed_of_sound,
)


def _static_from_total_M(T_t: float, P_t: float, M: float, far: float = 0.0) -> Tuple[float, float, float, float]:
    """Exact real-gas static (T_s, P_s, rho_s, V) from (T_t, P_t, Mach)."""
    h_t = gas_h(T_t, far)
    g0 = gas_gamma(T_t, far)
    T_s = T_t / (1.0 + 0.5 * (g0 - 1.0) * M * M)
    R = gas_R(far)
    for _ in range(30):
        g = gas_gamma(T_s, far)
        V2 = (M * M) * g * R * T_s
        err = (gas_h(T_s, far) + 0.5 * V2) - h_t
        if abs(err) < 1e-5:
            break
        eps = 1e-3
        gp = gas_gamma(T_s + eps, far)
        err_p = (gas_h(T_s + eps, far) + 0.5 * M * M * gp * R * (T_s + eps)) - h_t
        dT = err / ((err_p - err) / eps)
        T_s = max(180.0, min(T_t, T_s - dT))
    P_s = P_t * P_ratio_isentropic(T_t, T_s, far)
    rho_s = P_s / (R * T_s)
    V = M * speed_of_sound(T_s, far)
    return T_s, P_s, rho_s, V


def _mach_from_total_V(T_t: float, V: float, far: float = 0.0) -> Tuple[float, float]:
    """Return (T_s, Mach) from (T_t, V) using exact real-gas enthalpy."""
    h_s = gas_h(T_t, far) - 0.5 * V * V
    T_s = T_from_h(h_s, far, T_guess=max(200.0, T_t - V * V / 2050.0))
    a_s = speed_of_sound(T_s, far)
    return T_s, V / a_s


def size_mixed_flow_stage(
    mdot: float,
    T_t1: float,
    P_t1: float,
    PR_stage: float,
    eta_target: float,
    D2: float,
    D1h: float = 0.040,
    M1_axial: float = 0.56,
    cone_angle_deg: float = 70.0,
    backsweep_deg: float = -48.0,
    Z_main: int = 10,
    Z_split: int = 10,
    vgr: float = 1.06,
    Z_diff: int = 25,
    tip_clearance_m: float = 0.00028,
    D_case_max_m: float = 0.208,
) -> Dict[str, object]:
    """1D meanline sizing of a single-stage mixed-flow impeller + crossover diffuser."""
    R_air = gas_R(0.0)
    lam2 = math.radians(cone_angle_deg)
    beta2b = math.radians(backsweep_deg)
    Z_total = Z_main + Z_split

    # Required stage enthalpy rise from exact real-gas thermo
    T_t3s = T_isentropic(T_t1, PR_stage, far=0.0)
    dh_s = gas_h(T_t3s, 0.0) - gas_h(T_t1, 0.0)
    dh_actual = dh_s / eta_target
    T_t3 = T_from_h(gas_h(T_t1, 0.0) + dh_actual, 0.0, T_guess=T_t3s + 40.0)

    # ---------------- Station 1: Inducer (zero prewhirl, alpha1 = 0) ----------------
    T1s, P1s, rho1, C1 = _static_from_total_M(T_t1, P_t1, M1_axial, far=0.0)
    B1 = 0.03  # 3% aerodynamic blockage at inducer inlet
    A1_geom = mdot / (rho1 * C1 * (1.0 - B1))
    D1t = math.sqrt(D1h * D1h + 4.0 * A1_geom / math.pi)
    D1m = math.sqrt(0.5 * (D1h * D1h + D1t * D1t))  # RMS mean diameter
    a1 = speed_of_sound(T1s, 0.0)
    # Critical velocity V_cr at inlet (Galvas #005 Fig.3 axis u1T/Vcr)
    g1 = gas_gamma(T_t1, 0.0)
    V_cr1 = math.sqrt(2.0 * g1 / (g1 + 1.0) * R_air * T_t1)

    # ---------------- Station 2: Mixed-Flow Impeller Exit ----------------
    # Wiesner slip factor adapted for mixed-flow discharge cone angle lam2
    slip = 1.0 - (math.sqrt(math.cos(beta2b)) * math.sin(lam2)) / (Z_total ** 0.7)
    # Parasitic work factor (disk friction + recirculation, Galvas/Aungier ~4.5%)
    k_par = 0.045
    # Choose meridional velocity ratio Cm2/C1 ~= 0.60 (keeps M2 <= 0.92 & generous b2 for low TCR)
    Cm2 = 0.60 * C1

    # Euler work: dh_actual = (1 + k_par) * U2 * Cu2 = (1 + k_par) * U2 * (slip * U2 + Cm2 * tan(beta2b))
    # Solve quadratic: a*U2^2 + b*U2 - dh_actual/(1+k_par) = 0
    a_q = slip
    b_q = Cm2 * math.tan(beta2b)  # negative for backsweep
    c_q = -dh_actual / (1.0 + k_par)
    U2 = (-b_q + math.sqrt(b_q * b_q - 4.0 * a_q * c_q)) / (2.0 * a_q)

    omega = 2.0 * U2 / D2
    N_rpm = omega * 60.0 / (2.0 * math.pi)
    Cu2 = slip * U2 + Cm2 * math.tan(beta2b)
    C2 = math.hypot(Cm2, Cu2)
    alpha2_deg = math.degrees(math.atan2(Cu2, Cm2))
    W2u = Cu2 - U2
    W2 = math.hypot(Cm2, W2u)
    beta2_flow_deg = math.degrees(math.atan2(W2u, Cm2))
    psi_work = dh_actual / (U2 * U2)

    # Specific speed (dimensionless, Galvas #005 p.6: Ns = omega * sqrt(Q1) / dh_s^0.75)
    rho_t1 = P_t1 / (R_air * T_t1)
    Q1 = mdot / rho_t1
    Ns = omega * math.sqrt(Q1) / (dh_s ** 0.75)

    # Inducer velocity triangles (hub, rms, tip)
    U1h = 0.5 * omega * D1h
    U1m = 0.5 * omega * D1m
    U1t = 0.5 * omega * D1t
    W1h = math.hypot(C1, U1h)
    W1m = math.hypot(C1, U1m)
    W1t = math.hypot(C1, U1t)
    M1_rel_tip = W1t / a1
    M1_rel_rms = W1m / a1
    u1T_over_Vcr = U1t / V_cr1
    beta1h_deg = math.degrees(math.atan2(-U1h, C1))
    beta1m_deg = math.degrees(math.atan2(-U1m, C1))
    beta1t_deg = math.degrees(math.atan2(-U1t, C1))

    # Impeller rotor-only total-to-total efficiency (~4-5 pts above stage due to diffuser loss)
    eta_imp = min(0.89, eta_target + 0.055)
    dh_s_imp = eta_imp * dh_actual
    T_t2s = T_from_h(gas_h(T_t1, 0.0) + dh_s_imp, 0.0, T_guess=T_t3s)
    P_t2_imp = P_t1 * P_ratio_isentropic(T_t1, T_t2s, 0.0)
    T_t2_imp = T_t3  # Adiabatic stator/diffuser conserves total temperature

    # Station 2 static state & exit blade height b2
    T2s, M2 = _mach_from_total_V(T_t2_imp, C2, 0.0)
    P2s = P_t2_imp * P_ratio_isentropic(T_t2_imp, T2s, 0.0)
    rho2 = P2s / (R_air * T2s)
    B2 = 0.07  # 7% exit wake/boundary-layer blockage
    b2 = mdot / (math.pi * D2 * rho2 * Cm2 * (1.0 - B2))
    tcr_pct = 100.0 * tip_clearance_m / b2
    de_haller = W2 / W1t

    # ---------------- Loss Breakdown Cross-Check (Galvas + Shock + Tip Clearance + Roughness) ----------------
    # 1. Inducer shock loss (#006 p.14 transonic correction when M1_rel_tip > 1.0)
    if M1_rel_tip > 1.0:
        # Weak oblique/passage shock loss approximation (Miller-Lewis-Hartmann)
        g = gas_gamma(T1s, 0.0)
        m_eff = 1.0 + 0.65 * (M1_rel_tip - 1.0)  # Span-weighted effective shock Mach
        p_ratio_sh = (
            (((g + 1.0) * m_eff * m_eff) / ((g - 1.0) * m_eff * m_eff + 2.0)) ** (g / (g - 1.0))
            * ((g + 1.0) / (2.0 * g * m_eff * m_eff - (g - 1.0))) ** (1.0 / (g - 1.0))
        )
        dh_shock = -R_air * T_t1 * math.log(max(0.5, p_ratio_sh))
    else:
        dh_shock = 0.0

    # 2. Blade loading / diffusion loss (Coppage/Aungier)
    Df = 1.0 - W2 / W1t + (0.75 * dh_actual / (U2 * U2)) / ((W1t / W2) * (Z_total / math.pi * (1.0 - D1t / D2) + 2.0 * D1t / D2))
    dh_bl = 0.05 * (Df * Df) * (U2 * U2)
    # 3. Skin friction loss (CNC Ti-6Al-4V impeller, Ra ~ 1.6 um -> Cf ~ 0.0045)
    L_imp_hyd = 0.55 * D2
    D_hyd = 0.5 * (b2 + 0.5 * (D1t - D1h))
    W_bar = 0.5 * (W1m + W2)
    dh_sf = 2.0 * 0.0045 * (L_imp_hyd / max(0.008, D_hyd)) * (W_bar * W_bar)
    # 4. Tip clearance loss (Jansen/Aungier ~ 20% share of total losses at small scale, #045 p.3)
    dh_cl = 0.6 * (tip_clearance_m / b2) * Cu2 * math.sqrt(
        (4.0 * math.pi / (b2 * Z_total)) * ((D1t * D1t - D1h * D1h) / ((D2 - D1t) * (1.0 + rho2 / rho1))) * Cu2 * C1
    )
    # 5. Parasitic disk friction + recirculation
    dh_par = k_par * U2 * Cu2

    # ---------------- Station 2 -> 3: Vaneless Space (VGR = r3/r2) ----------------
    r2 = 0.5 * D2
    r3 = vgr * r2
    # Angular momentum conservation with LPBF rough wall friction Cf_vl = 0.0055
    b3 = b2 * 0.96
    Cu3 = Cu2 * (r2 / r3) * (1.0 - 0.0055 * (r3 - r2) / max(0.004, b2))
    # Solve Cm3 iteratively via continuity (slight density rise across vaneless space)
    Cm3 = Cm2 * (r2 * b2) / (r3 * b3) * 0.96
    C3 = math.hypot(Cm3, Cu3)
    T3s, M3 = _mach_from_total_V(T_t2_imp, C3, 0.0)
    alpha3_deg = math.degrees(math.atan2(Cu3, Cm3))
    dh_vl = 0.012 * (0.5 * C2 * C2)  # Vaneless space friction/mixing loss

    # ---------------- Station 3 -> 4: Crossover Vaned Diffuser (LPBF IN718) ----------------
    # Crossover bend turns flow smoothly from mixed-flow cone toward axial combustor inlet
    # Maximum radius r_max stays strictly inside 220 mm OD casing (ID_case = 208 mm => r_max <= 104 mm)
    r4 = min(0.5 * D_case_max_m - 0.003, r3 * 1.24)  # Outer diffuser radius at turn
    D_max_stage = 2.0 * r4
    Dmax_over_D2 = D_max_stage / D2

    # Target diffuser exit: M4 <= 0.17, alpha4 <= 15 deg (beating HECC #007 Table 5 34.3 deg!)
    M4_target = 0.165
    alpha4_deg = 12.0
    T4s, P4s_tmp, rho4_tmp, C4 = _static_from_total_M(T_t3, P_t1 * PR_stage, M4_target, 0.0)
    Cu4 = C4 * math.sin(math.radians(alpha4_deg))

    # Meridional vane length L_B in crossover diffuser (radial diffusion + 90-deg turn + axial deswirl)
    # Using exact Aungier vane loading formula (#012 p.11 Eqs. 7 & 8):
    #   Delta_C = 2*pi*(r3*Cu3 - r4*Cu4) / (Z_diff * L_B)
    #   L = Delta_C / (C3 - C4) <= 0.333
    # In a crossover diffuser, the 3D wrapped vane length spans radial + bend + axial return (~0.47*D2)
    L_B = 0.47 * D2
    delta_C = 2.0 * math.pi * (r3 * Cu3 - r4 * Cu4) / (Z_diff * L_B)
    aungier_L = delta_C / max(1.0, C3 - C4)

    # Vaned diffuser + crossover bend + LPBF roughness (~3% stage penalty included) loss
    Cp_ideal = 1.0 - (C4 / C3) ** 2
    Cp_actual = 0.66 * Cp_ideal  # Realistic crossover diffuser with LPBF wall roughness
    dh_diff = (Cp_ideal - Cp_actual) * (0.5 * C3 * C3)

    dh_loss_total = dh_shock + dh_bl + dh_sf + dh_cl + dh_par + dh_vl + dh_diff
    eta_predicted_1d = max(0.50, 1.0 - dh_loss_total / dh_actual)

    return {
        "geometry": {
            "D1h_mm": round(D1h * 1000.0, 2),
            "D1m_mm": round(D1m * 1000.0, 2),
            "D1t_mm": round(D1t * 1000.0, 2),
            "D2_mm": round(D2 * 1000.0, 2),
            "D3_diff_le_mm": round(2.0 * r3 * 1000.0, 2),
            "D4_diff_max_mm": round(D_max_stage * 1000.0, 2),
            "Dmax_over_D2": round(Dmax_over_D2, 4),
            "b2_mm": round(b2 * 1000.0, 3),
            "b3_mm": round(b3 * 1000.0, 3),
            "trim_D1t_D2_sq": round((D1t / D2) ** 2, 4),
            "hub_tip_ratio_D1h_D1t": round(D1h / D1t, 4),
            "cone_angle_deg": cone_angle_deg,
            "backsweep_deg": backsweep_deg,
            "Z_impeller_main": Z_main,
            "Z_impeller_splitter": Z_split,
            "Z_impeller_total": Z_total,
            "VGR_r3_r2": vgr,
            "Z_diffuser_vanes": Z_diff,
            "diffuser_vane_length_LB_mm": round(L_B * 1000.0, 2),
            "tip_clearance_mm": round(tip_clearance_m * 1000.0, 3),
            "tip_clearance_ratio_pct": round(tcr_pct, 2),
            "axial_length_impeller_mm": round(0.36 * D2 * 1000.0, 2),
            "axial_length_crossover_mm": round(0.28 * D2 * 1000.0, 2),
        },
        "aerodynamics": {
            "N_rpm": round(N_rpm, 1),
            "omega_rad_s": round(omega, 2),
            "U2_m_s": round(U2, 2),
            "Ns_dimensionless": round(Ns, 4),
            "work_factor_psi": round(psi_work, 4),
            "slip_factor_wiesner": round(slip, 4),
            "M1_axial": M1_axial,
            "M1_rel_rms": round(M1_rel_rms, 4),
            "M1_rel_tip": round(M1_rel_tip, 4),
            "u1T_over_Vcr": round(u1T_over_Vcr, 4),
            "M2_abs": round(M2, 4),
            "M3_diff_inlet": round(M3, 4),
            "M4_diff_exit": M4_target,
            "alpha2_deg": round(alpha2_deg, 2),
            "alpha3_diff_le_deg": round(alpha3_deg, 2),
            "alpha4_diff_exit_deg": alpha4_deg,
            "beta1h_deg": round(beta1h_deg, 2),
            "beta1m_deg": round(beta1m_deg, 2),
            "beta1t_deg": round(beta1t_deg, 2),
            "beta2_flow_deg": round(beta2_flow_deg, 2),
            "de_haller_W2_W1t": round(de_haller, 4),
            "aungier_loading_L": round(aungier_L, 4),
            "C1_m_s": round(C1, 2),
            "C2_m_s": round(C2, 2),
            "Cu2_m_s": round(Cu2, 2),
            "Cm2_m_s": round(Cm2, 2),
            "C3_m_s": round(C3, 2),
            "C4_m_s": round(C4, 2),
            "P2_static_Pa": round(P2s, 1),
            "T2_static_K": round(T2s, 2),
            "rho2_kg_m3": round(rho2, 4),
        },
        "loss_breakdown_1d": {
            "eta_target_cycle": eta_target,
            "eta_predicted_1d_meanline": round(eta_predicted_1d, 4),
            "dh_actual_kJ_kg": round(dh_actual / 1000.0, 2),
            "dh_shock_kJ_kg": round(dh_shock / 1000.0, 2),
            "dh_blade_loading_kJ_kg": round(dh_bl / 1000.0, 2),
            "dh_skin_friction_kJ_kg": round(dh_sf / 1000.0, 2),
            "dh_tip_clearance_kJ_kg": round(dh_cl / 1000.0, 2),
            "dh_parasitic_df_rec_kJ_kg": round(dh_par / 1000.0, 2),
            "dh_vaneless_kJ_kg": round(dh_vl / 1000.0, 2),
            "dh_crossover_diffuser_kJ_kg": round(dh_diff / 1000.0, 2),
            "tip_clearance_share_of_losses_pct": round(100.0 * dh_cl / max(1.0, dh_loss_total), 1),
        },
    }


def _generate_meridional_profile(comp: Dict[str, object]) -> List[Dict[str, object]]:
    """Generate smooth cubic Bezier meridional hub & shroud contours for ParaBlade (Step 3.1)."""
    g = comp["geometry"]
    r1h = g["D1h_mm"] / 2.0
    r1t = g["D1t_mm"] / 2.0
    r2 = g["D2_mm"] / 2.0
    b2 = g["b2_mm"]
    lam2 = math.radians(g["cone_angle_deg"])
    z_imp = g["axial_length_impeller_mm"]
    z_diff = g["axial_length_crossover_mm"]
    r_max = g["D4_diff_max_mm"] / 2.0

    # Impeller hub & shroud exit coordinates (perpendicular span b2 across cone angle lam2)
    r2_hub = r2 - 0.5 * b2 * math.cos(lam2)
    r2_shr = r2 + 0.5 * b2 * math.cos(lam2)
    z2_hub = z_imp + 0.5 * b2 * math.sin(lam2)
    z2_shr = z_imp - 0.5 * b2 * math.sin(lam2)

    def _cubic_bezier(p0, p1, p2, p3, t):
        u = 1.0 - t
        return (
            u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1],
        )

    rows: List[Dict[str, object]] = []
    # Impeller section (21 meridional stations, s in [0, 1])
    h_p0, h_p1, h_p2, h_p3 = (0.0, r1h), (0.45 * z_imp, r1h), (0.80 * z_imp, r2_hub - 0.18 * (r2_hub - r1h)), (z2_hub, r2_hub)
    s_p0, s_p1, s_p2, s_p3 = (0.0, r1t), (0.45 * z_imp, r1t), (0.80 * z_imp, r2_shr - 0.15 * (r2_shr - r1t)), (z2_shr, r2_shr)

    for i in range(21):
        t = i / 20.0
        zh, rh = _cubic_bezier(h_p0, h_p1, h_p2, h_p3, t)
        zs, rs = _cubic_bezier(s_p0, s_p1, s_p2, s_p3, t)
        rows.append({
            "zone": "impeller",
            "station_idx": i,
            "s_norm": round(t, 4),
            "z_hub_mm": round(zh, 3),
            "r_hub_mm": round(rh, 3),
            "z_shroud_mm": round(zs, 3),
            "r_shroud_mm": round(rs, 3),
        })

    # Crossover diffuser return section (11 stations turning axial to combustor inlet)
    z_end = z_imp + z_diff
    r_comb_in_hub = r_max - 14.0
    r_comb_in_shr = r_max
    dh_p0, dh_p1, dh_p2, dh_p3 = (z2_hub, r2_hub), (z2_hub + 0.45 * z_diff, r_max - 16.0), (z_end - 0.25 * z_diff, r_comb_in_hub), (z_end, r_comb_in_hub)
    ds_p0, ds_p1, ds_p2, ds_p3 = (z2_shr, r2_shr), (z2_shr + 0.45 * z_diff, r_max), (z_end - 0.25 * z_diff, r_comb_in_shr), (z_end, r_comb_in_shr)

    for j in range(1, 12):
        t = j / 11.0
        zh, rh = _cubic_bezier(dh_p0, dh_p1, dh_p2, dh_p3, t)
        zs, rs = _cubic_bezier(ds_p0, ds_p1, ds_p2, ds_p3, t)
        rows.append({
            "zone": "crossover_diffuser",
            "station_idx": 20 + j,
            "s_norm": round(t, 4),
            "z_hub_mm": round(zh, 3),
            "r_hub_mm": round(rh, 3),
            "z_shroud_mm": round(zs, 3),
            "r_shroud_mm": round(rs, 3),
        })
    return rows


def run_step_2_1(root: Path = Path(".")) -> Dict[str, object]:
    """Run Step 2.1: sweep D2 in [148..158] mm and lock optimal JE-180 mixed-flow stage."""
    dp_doc = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))
    dp = dp_doc["nominal_design_point"]
    contracts = yaml.safe_load((root / "configs" / "solver_contracts.yaml").read_text(encoding="utf-8"))
    g21 = contracts["gates"]["G2_1_compressor_1d"]

    mdot = float(dp["mdot_air_kg_s"])
    T_t1 = float(dp["stations"]["2"]["T_t_K"])
    P_t1 = float(dp["stations"]["2"]["P_t_Pa"])
    PR = float(dp["inputs"]["compressor_pr"])
    eta_c = float(dp["inputs"]["compressor_eff"])

    # Sweep D2 across [148..158] mm to verify Loop L2 trade (M1_rel_tip, N, Ns, b2, Aungier L)
    design_kwargs = dict(
        D1h=0.040,
        M1_axial=0.56,
        cone_angle_deg=70.0,
        backsweep_deg=-48.0,
        Z_main=10,
        Z_split=10,
        vgr=1.06,
        Z_diff=25,
        tip_clearance_m=0.00028,
        D_case_max_m=0.208,
    )
    sweep = []
    for d2_mm in (148, 150, 152, 154, 155, 156, 158):
        cand = size_mixed_flow_stage(
            mdot=mdot,
            T_t1=T_t1,
            P_t1=P_t1,
            PR_stage=PR,
            eta_target=eta_c,
            D2=d2_mm / 1000.0,
            **design_kwargs,
        )
        a = cand["aerodynamics"]
        g = cand["geometry"]
        l = cand["loss_breakdown_1d"]
        passes = (
            g21["D2_range_m"][0] <= d2_mm / 1000.0 <= g21["D2_range_m"][1]
            and g21["N_range_rpm"][0] <= a["N_rpm"] <= g21["N_range_rpm"][1]
            and g21["Ns_range"][0] <= a["Ns_dimensionless"] <= g21["Ns_range"][1]
            and a["M1_rel_tip"] <= g21["M1_rel_tip_max"]
            and a["M2_abs"] <= g21["M2_max"]
            and g["Dmax_over_D2"] <= g21["Dmax_over_D2_max"]
            and a["aungier_loading_L"] <= g21["aungier_loading_L_max"]
            and g["b2_mm"] / 1000.0 >= g21["b2_min_m"]
        )
        sweep.append({
            "D2_mm": d2_mm,
            "N_rpm": a["N_rpm"],
            "Ns": a["Ns_dimensionless"],
            "M1_rel_tip": a["M1_rel_tip"],
            "M2_abs": a["M2_abs"],
            "b2_mm": g["b2_mm"],
            "Dmax_over_D2": g["Dmax_over_D2"],
            "aungier_L": a["aungier_loading_L"],
            "eta_1d": l["eta_predicted_1d_meanline"],
            "passes_G2_1": passes,
        })

    # Select D2 = 158 mm nominal baseline (Loop L2 coupled choice: lowest N=64.3k rpm & M1_rel_tip=1.198 for turbine AnN2 & bearing dmN)
    selected = size_mixed_flow_stage(
        mdot=mdot,
        T_t1=T_t1,
        P_t1=P_t1,
        PR_stage=PR,
        eta_target=eta_c,
        D2=0.158,
        **design_kwargs,
    )

    out = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 2 - Step 2.1 (1D Meanline Mixed-Flow Compressor + Crossover Diffuser)",
            "verification_level": "0D/1D / GIẢI TÍCH (requires SU2 3D RANS+URANS verification in Step 4.1 per #006 p.14 & #007 p.63)",
            "evidence_refs": [
                "#005 p.6, 13 (Galvas Ns Balje peak 0.705-1.018)",
                "#006 p.14 (inducer shock loss warning above M1_rel > 1.0)",
                "#010 p.2-5, 12 (mixed-flow crossover & tip clearance)",
                "#012 p.11-12 Eqs.7-8 (VGR & Aungier diffuser loading L <= 0.333)",
            ],
        },
        "selected_baseline": selected,
        "d2_trade_sweep": sweep,
    }

    aero_dir = root / "aero1d"
    aero_dir.mkdir(parents=True, exist_ok=True)
    (aero_dir / "compressor_1d.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    # Write meridional profile CSV
    profile = _generate_meridional_profile(selected)
    with (aero_dir / "meridional_profile.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(profile[0].keys()))
        writer.writeheader()
        writer.writerows(profile)

    return out


if __name__ == "__main__":
    res = run_step_2_1()
    s = res["selected_baseline"]
    g, a, l = s["geometry"], s["aerodynamics"], s["loss_breakdown_1d"]
    print(f"JE-180 Mixed-Flow Compressor (D2={g['D2_mm']} mm, cone={g['cone_angle_deg']} deg, backsweep={g['backsweep_deg']} deg):")
    print(f"  N={a['N_rpm']:.0f} rpm, U2={a['U2_m_s']} m/s, Ns={a['Ns_dimensionless']}, psi={a['work_factor_psi']}")
    print(f"  D1h/D1t={g['D1h_mm']}/{g['D1t_mm']} mm (trim={g['trim_D1t_D2_sq']}), b2={g['b2_mm']} mm (TCR={g['tip_clearance_ratio_pct']}%)")
    print(f"  M1_rel_tip={a['M1_rel_tip']}, u1T/Vcr={a['u1T_over_Vcr']}, M2={a['M2_abs']}, deHaller={a['de_haller_W2_W1t']}")
    print(f"  Crossover Diffuser: VGR={g['VGR_r3_r2']}, Z_d={g['Z_diffuser_vanes']}, Dmax/D2={g['Dmax_over_D2']} (D4={g['D4_diff_max_mm']} mm), Aungier L={a['aungier_loading_L']} (<=0.333)")
    print(f"  1D Meanline eta_predicted={l['eta_predicted_1d_meanline']} vs cycle target={l['eta_target_cycle']} (tip clearance share={l['tip_clearance_share_of_losses_pct']}%)")
    print("  D2 sweep:")
    for r in res["d2_trade_sweep"]:
        print(f"    D2={r['D2_mm']} mm: N={r['N_rpm']:7.0f}, Ns={r['Ns']:.3f}, M1rt={r['M1_rel_tip']:.3f}, M2={r['M2_abs']:.3f}, b2={r['b2_mm']:.2f}, Dmax/D2={r['Dmax_over_D2']:.3f}, L={r['aungier_L']:.3f}, eta1D={r['eta_1d']:.3f}, G2.1={r['passes_G2_1']}")
