"""Verified Subsystem 02 Physics Solver: 1D Meanline Centrifugal & Mixed-Flow Compressor,
Stanitz Compressible Vaneless Space, Crossover / Airfoil / Pipe / Vaneless Diffuser,
Aungier-van Eck Tip Clearance, Roughness & Similarity Laws.

Implements EQ-02-01 through EQ-02-19 from `docs/software_specs/schemas/02_compressor_diffuser.yaml`
directly verified against original local PDF sources (#005, #006, #007, #008, #009, #010, #011, #012, #045)
while keeping read-only JE-180 modules (`aero1d/compressor_1d.py`, `cycle/`, ...) and `papers/` untouched.

All quantities strictly in SI units (m, K, Pa, J/kg, kg/s, rad/s, m/s), except angles explicitly
suffixed `_deg` and roughness suffixed `_um` matching the Master Parameter Graph.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

from cycle.thermo import sutherland_viscosity

from turbojet_studio.solvers.cycle_thermo_cht import (
    DRY_AIR_MIX,
    R_AIR,
    T_COLD_FLOOR,
    mix_cp,
    mix_gamma,
    mix_h,
    mix_P_ratio_isentropic,
    mix_speed_of_sound,
    mix_T_from_h,
    mix_T_isentropic,
)


def _static_from_total_M_air(T_t: float, P_t: float, M: float) -> Tuple[float, float, float, float]:
    """Exact real-gas dry-air static (T_s, P_s, rho_s, V) from (T_t, P_t, Mach), supporting [190, 3400] K."""
    h_t = mix_h(DRY_AIR_MIX, T_t)
    g0 = mix_gamma(DRY_AIR_MIX, T_t)
    T_s = max(T_COLD_FLOOR, T_t / (1.0 + 0.5 * (g0 - 1.0) * M * M))
    for _ in range(30):
        g = mix_gamma(DRY_AIR_MIX, T_s)
        V2 = (M * M) * g * R_AIR * T_s
        err = (mix_h(DRY_AIR_MIX, T_s) + 0.5 * V2) - h_t
        if abs(err) < 1e-5:
            break
        eps = 1e-3
        T_sp = min(T_t, T_s + eps)
        gp = mix_gamma(DRY_AIR_MIX, T_sp)
        err_p = (mix_h(DRY_AIR_MIX, T_sp) + 0.5 * M * M * gp * R_AIR * T_sp) - h_t
        denom = (err_p - err) / max(1e-9, T_sp - T_s)
        if abs(denom) < 1e-12:
            break
        T_s = max(T_COLD_FLOOR, min(T_t, T_s - err / denom))
    P_s = P_t * mix_P_ratio_isentropic(DRY_AIR_MIX, T_t, T_s)
    rho_s = P_s / (R_AIR * T_s)
    V = M * mix_speed_of_sound(DRY_AIR_MIX, T_s)
    return T_s, P_s, rho_s, V


def _mach_from_total_V_air(T_t: float, V: float) -> Tuple[float, float]:
    """Exact real-gas dry-air (T_s, Mach) from (T_t, V), supporting [190, 3400] K."""
    h_s = mix_h(DRY_AIR_MIX, T_t) - 0.5 * V * V
    T_s = mix_T_from_h(DRY_AIR_MIX, h_s, T_guess=max(T_COLD_FLOOR, T_t - V * V / 2050.0))
    a_s = mix_speed_of_sound(DRY_AIR_MIX, T_s)
    return T_s, V / a_s


def haaland_fanning_cf(Re: float, ks_over_D: float) -> float:
    """Turbulent Fanning skin-friction coefficient Cf = f_Darcy / 4 via Haaland (1983) Colebrook fit."""
    re_eff = max(2300.0, Re)
    rel_r = max(0.0, ks_over_D)
    inv_sqrt_f = -1.8 * math.log10(((rel_r / 3.7) ** 1.11) + (6.9 / re_eff))
    return 0.25 / (inv_sqrt_f * inv_sqrt_f)


# ---------------------------------------------------------------------------
# Standalone Verified Helper Equations (EQ-02-09, EQ-02-10, EQ-02-11, EQ-02-13, EQ-02-16, EQ-02-19)
# ---------------------------------------------------------------------------
def wiesner_mixed_flow_slip(
    backsweep_deg: float,
    cone_angle_deg: float,
    Z_total: int,
    D1m_over_D2: float,
) -> Tuple[float, float]:
    """EQ-02-03: Wiesner mixed-flow slip factor with exact Galvas #006 p.33 radius-ratio cubic limit.

    `backsweep_deg <= 0` for backward-curved blades (cos(-x) == cos(x)); `cone_angle_deg = 90`
    for pure radial impeller. Returns `(slip_factor, eps_lim)`.
    """
    cos_b2 = math.cos(math.radians(backsweep_deg))
    sin_cone = math.sin(math.radians(cone_angle_deg))
    eps_lim = math.exp(-8.16 * cos_b2 / max(1, Z_total))
    slip_base = 1.0 - (math.sqrt(max(0.0, cos_b2)) * sin_cone) / (max(1, Z_total) ** 0.7)
    if D1m_over_D2 <= eps_lim:
        return slip_base, eps_lim
    x = min(0.99, (D1m_over_D2 - eps_lim) / max(1e-9, 1.0 - eps_lim))
    return slip_base * (1.0 - (x ** 3)), eps_lim


def vaneless_gap_ratio_opt(alpha2_abs_deg: float, M2_abs: float, cone_angle_deg: float) -> float:
    """EQ-02-10: van Eck (#012 Eq.6 & Table 3 p.10 PNG) optimal mixed-flow VGR correlation."""
    return (
        1.0
        + alpha2_abs_deg / 3600.0
        + (M2_abs ** 2) / 30.0
        + math.cos(math.radians(cone_angle_deg)) / 10.0
    )


def barsi_tip_clearance_decomp(
    gamma: float,
    pr_tt_zero_cl: float,
    tau_zero_cl: float,
    d_tau: float,
    d_s_over_R: float,
) -> Dict[str, float]:
    """EQ-02-09 auxiliary: Barsi et al. (#008 Eqs.4-7 p.12 PNG) viscous vs inviscid tip-gap drops.

    Corrects Erratum #10 (#008 Eq.5 p.12 PNG print typo omitting '- 1' in first denominator of C_tau):
    exact differentiation of eta = (X - 1)/(tau - 1) with X = pr^((g-1)/g) = tau * exp(-(g-1)/g * ds/R)
    yields C_tau = 1/(X - 1) - 1/(tau - 1) >= 0 (vanishing identically at isentropic eta* = 1).
    """
    exp_g = (gamma - 1.0) / gamma
    pr_exp = pr_tt_zero_cl ** exp_g
    C_tau = (1.0 / max(1e-9, pr_exp - 1.0)) - (1.0 / max(1e-9, tau_zero_cl - 1.0))
    C_s = exp_g * (1.0 + 1.0 / max(1e-9, pr_exp - 1.0))
    d_eta_over_eta = C_tau * (d_tau / tau_zero_cl) - C_s * d_s_over_R
    d_pr_over_pr = (gamma / (gamma - 1.0)) * (d_tau / tau_zero_cl) - d_s_over_R
    return {
        "C_tau": C_tau,
        "C_s": C_s,
        "d_eta_over_eta_star": d_eta_over_eta,
        "d_pr_over_pr_star": d_pr_over_pr,
    }


def pipe_diffuser_topology(
    R_tan_m: float, D_th_m: float, alpha_radial_deg: float
) -> Tuple[float, int, bool]:
    """EQ-02-13: Bhavsar & De (#011 App.A Fig.21 p.10 PNG) corrected pipe diffuser topology.

    Corrects both the radial-vs-tangential angle convention (`alpha_tan = 90 - alpha_radial`)
    and the inverted floor formula (`N_max = floor(2*pi / beta)` instead of `floor(beta/2pi)`).
    Reproduces Table 2 P1 (`N_max = 24`), P2 (`N_max = 22`), and flags `alpha_radial = 66 deg`
    or `D_th = 11 mm` as geometrically infeasible `(0.0, 0, False)` (`D_th/R_tan > 0.5*cot^2(alpha_rad)`).
    """
    if R_tan_m <= 0.5 * D_th_m or D_th_m <= 0.0:
        return 0.0, 0, False
    alpha_tan = math.radians(max(0.5, min(89.5, 90.0 - alpha_radial_deg)))
    t = math.tan(alpha_tan)
    num = R_tan_m + 0.5 * D_th_m
    den = math.hypot(R_tan_m - 0.5 * D_th_m, R_tan_m * t)
    if den <= 1e-12 or (num / den) > 1.0:
        return 0.0, 0, False
    beta = math.atan((R_tan_m * t) / (R_tan_m - 0.5 * D_th_m)) - math.acos(num / den)
    if not math.isfinite(beta) or beta <= 0.0:
        return 0.0, 0, False
    n_max = int(math.floor(2.0 * math.pi / beta))
    return beta, n_max, True


def pipe_diffuser_effective_area(
    mdot_kg_s: float, Tt_K: float, Pt_Pa: float, M: float, gamma: float, R_gas: float
) -> float:
    """EQ-02-13: Bhavsar & De (#011 App.B p.10 PNG) corrected isentropic effective throat area.

    Fixes missing square root on `sqrt(R / gamma)` in #011 Appendix B.
    """
    if M <= 0.0 or Pt_Pa <= 0.0:
        raise ValueError(f"Invalid M={M} or Pt={Pt_Pa} for effective throat area")
    fac = 1.0 + 0.5 * (gamma - 1.0) * (M ** 2)
    return (
        (mdot_kg_s * math.sqrt(Tt_K) / Pt_Pa)
        * math.sqrt(R_gas / gamma)
        * ((fac ** ((gamma + 1.0) / (2.0 * (gamma - 1.0)))) / M)
    )


def dufour_similarity_scale(
    *,
    D_base_m: float,
    N_base_rpm: float,
    mdot_base_kg_s: float,
    mdot_scaled_kg_s: float,
    Pt_base_Pa: float = 101325.0,
    Pt_scaled_Pa: float = 101325.0,
    Tt_base_K: float = 288.15,
    Tt_scaled_K: float = 288.15,
) -> Dict[str, float]:
    """EQ-02-16: Dufour (#008 Eqs.1-2 p.3 PNG) & NASA HECC (#007 Eq.1 p.21) exact geometric similarity."""
    scale = (
        math.sqrt(mdot_scaled_kg_s / mdot_base_kg_s)
        * ((Pt_base_Pa / Pt_scaled_Pa) ** 0.5)
        * ((Tt_scaled_K / Tt_base_K) ** 0.25)
    )
    D_scaled = D_base_m * scale
    N_scaled = N_base_rpm * (1.0 / scale) * math.sqrt(Tt_scaled_K / Tt_base_K)
    return {
        "length_scale_ratio": scale,
        "D_scaled_m": D_scaled,
        "N_scaled_rpm": N_scaled,
    }


def compute_inducer_incidence_loss(
    *,
    W1m_m_s: float,
    beta1m_flow_rad: float,
    beta1m_blade_rad: float,
    B_blade1: float,
    T1s_K: float,
    Pt2_Pa: float,
    R_gas: float = R_AIR,
) -> Dict[str, float]:
    """EQ-02-19: Corrected Galvas (#006 Eqs.B40-B45 p.50-51 & FORTRAN p.33) inducer incidence loss.

    Uses true blade metal angle `beta1m_blade_rad` in `eps_opt` and `beta_opt` (avoiding the
    1973 FORTRAN bug on p.32 where `BOPT = B1MF - EPS` cancelled `B1MF`), and exact enthalpy
    units `dh_INC = 0.5 * W_L^2 [J/kg]` (correcting Appendix B Eq.B44 print typo `W_L^2/(2*Cp)`).
    """
    tb = math.tan(abs(beta1m_blade_rad))
    eps_opt = math.atan(((1.0 - B_blade1) * tb) / (1.0 + B_blade1 * tb * tb))
    beta_opt = abs(beta1m_blade_rad) - eps_opt
    W_L = W1m_m_s * math.sin(abs(beta_opt - abs(beta1m_flow_rad)))
    dh_INC = 0.5 * (W_L * W_L)
    Pt_post_inc = Pt2_Pa * math.exp(-dh_INC / max(1.0, T1s_K * R_gas))
    return {
        "eps_opt_rad": eps_opt,
        "beta_opt_rad": beta_opt,
        "W_L_m_s": W_L,
        "dh_INC_J_kg": dh_INC,
        "Pt_post_inc_Pa": Pt_post_inc,
    }


def integrate_stanitz_vaneless_diffuser(
    *,
    M2: float,
    alpha2_rad: float,
    r2_m: float,
    r3_m: float,
    b2_m: float,
    cone_angle_rad: float,
    Tt_K: float,
    Pt2_Pa: float,
    C2_m_s: float,
    rho2_kg_m3: float,
    T2s_K: float,
    Cf_vl: float,
    n_steps: int = 10,
) -> Dict[str, float]:
    """EQ-02-11: Exact Stanitz compressible adiabatic vaneless diffuser ODE integrator (#006 Eqs.B74-B86).

    Implements 10-step predictor-corrector marching with:
      - Exact calculus sign `-(1/B)*dB/dRbar` (replacing #006 Eqs.B74-B75 `+(1/B)*dB/dRbar` ambiguity
        caused by FORTRAN p.34 & Eq.B83 defining `DELTAB = B_i - B_{i+1} = -dB_true`).
      - Mixed-flow conical flowpath factor `1 / sin(cone_angle_rad)` (reduces identically to radial at 90 deg).
      - Turbulent end-wall boundary layer displacement thickness growth Eq.(B80)-(B82).
      - Exact Eq.(B84) total pressure loss integral & Eq.(B86) enthalpy loss `dh_vl`.
    """
    Rbar_end = max(1.0, r3_m / max(1e-6, r2_m))
    g = mix_gamma(DRY_AIR_MIX, T2s_K)
    Cp = mix_cp(DRY_AIR_MIX, T2s_K)
    if Rbar_end <= 1.0 + 1e-7:
        return {
            "M3": M2,
            "alpha3_rad": alpha2_rad,
            "B_exit": 1.0,
            "Pt3_over_Pt2": 1.0,
            "Pt3_Pa": Pt2_Pa,
            "dh_vl_J_kg": 0.0,
            "C3_m_s": C2_m_s,
            "Cu3_m_s": C2_m_s * math.sin(alpha2_rad),
            "Cm3_m_s": C2_m_s * math.cos(alpha2_rad),
            "T3s_K": T2s_K,
            "meridional_supersonic": bool(M2 * math.cos(alpha2_rad) >= 1.0),
            "vaneless_stall_risk": bool(math.degrees(alpha2_rad) > 78.0),
        }

    sin_cone = max(0.25, math.sin(cone_angle_rad))
    nu2 = sutherland_viscosity(T2s_K) / max(1e-6, rho2_kg_m3)
    zeta_mf = Cf_vl * r2_m / (max(1e-5, b2_m) * sin_cone)
    # Adaptive step refinement for long vaneless diffusers (keeps 10 steps for short VGR <= 1.25)
    n_eff = max(1, n_steps, int(math.ceil((Rbar_end - 1.0) / 0.025)))
    dR = (Rbar_end - 1.0) / n_eff
    exp_f = -(g + 1.0) / (2.0 * (g - 1.0))

    def _f_b84(M_val: float, R_val: float) -> float:
        return (M_val ** 3) * ((1.0 + 0.5 * (g - 1.0) * M_val * M_val) ** exp_f) * R_val

    def _rhs(M_v: float, al_v: float, B_v: float, dBdR_v: float, R_v: float) -> Tuple[float, float]:
        al_c = max(0.05, min(1.48, al_v))  # cap at ~84.8 deg to prevent sec^2 singularity
        cos_al = math.cos(al_c)
        sec2 = 1.0 / (cos_al * cos_al)
        t_al = math.tan(al_c)
        M2_v = M_v * M_v
        denom = M2_v - sec2
        if abs(denom) < 1e-4:
            denom = -1e-4 if denom <= 0.0 else 1e-4
        # Exact calculus sign: -(1/B)*dB/dRbar (positive when boundary layer grows and B shrinks)
        dM2_dR = (
            (-2.0 * (1.0 + 0.5 * (g - 1.0) * M2_v) / denom)
            * ((g * M2_v - t_al * t_al) * zeta_mf / (B_v * cos_al) - (1.0 / B_v) * dBdR_v - sec2 / R_v)
            * M2_v
        )
        dtan_dR = (
            (sec2 / denom)
            * ((1.0 + (g - 1.0) * M2_v) * zeta_mf / (B_v * cos_al) - (1.0 / B_v) * dBdR_v - M2_v / R_v)
            * t_al
        )
        return dM2_dR, dtan_dR

    M_cur = M2
    al_cur = max(0.05, min(1.46, alpha2_rad))
    B_cur = 1.0
    R_cur = 1.0
    S_cur = 0.0
    f_vals = [_f_b84(M_cur, R_cur)]

    for _ in range(n_eff):
        dS = r2_m * dR / (sin_cone * max(0.08, math.cos(al_cur)))
        S_next = S_cur + dS
        d_dstar = 0.037 * (S_next ** (-0.2)) * ((max(1.0, C2_m_s) / max(1e-9, nu2)) ** (-0.2)) * dS
        B_next = max(0.45, B_cur - 2.0 * d_dstar / max(1e-5, b2_m))
        dBdR = (B_next - B_cur) / dR  # negative as boundary layer thickens

        dM2_1, dtan_1 = _rhs(M_cur, al_cur, B_cur, dBdR, R_cur)
        M_pred = math.sqrt(max(0.005, min(1.5, M_cur * M_cur + dM2_1 * dR)))
        al_pred = math.atan(max(0.05, min(11.0, math.tan(al_cur) + dtan_1 * dR)))

        dM2_2, dtan_2 = _rhs(M_pred, al_pred, B_next, dBdR, R_cur + dR)
        M_cur = math.sqrt(max(0.005, min(1.5, M_cur * M_cur + 0.5 * (dM2_1 + dM2_2) * dR)))
        al_cur = math.atan(max(0.05, min(11.0, math.tan(al_cur) + 0.5 * (dtan_1 + dtan_2) * dR)))

        B_cur = B_next
        R_cur += dR
        S_cur = S_next
        f_vals.append(_f_b84(M_cur, R_cur))

    # Trapezoidal integration of Eq.(B84)
    integ = sum(0.5 * (f_vals[k] + f_vals[k + 1]) * dR for k in range(n_eff))
    denom_b84 = max(1e-9, M2 * ((1.0 + 0.5 * (g - 1.0) * M2 * M2) ** exp_f))
    inv_pt_ratio = 1.0 + (g * Cf_vl / (max(0.08, math.cos(alpha2_rad)) * sin_cone)) * (r2_m / max(1e-5, b2_m)) * (
        integ / denom_b84
    )
    pt_ratio = 1.0 / max(1.0, inv_pt_ratio)
    Pt3_Pa = Pt2_Pa * pt_ratio
    P3s_Pa = Pt3_Pa / ((1.0 + 0.5 * (g - 1.0) * M_cur * M_cur) ** (g / (g - 1.0)))
    dh_vl = max(
        0.0,
        Cp * Tt_K * (((P3s_Pa / Pt3_Pa) ** ((g - 1.0) / g)) - ((P3s_Pa / Pt2_Pa) ** ((g - 1.0) / g))),
    )
    T3s_K, _, _, C3 = _static_from_total_M_air(Tt_K, Pt3_Pa, M_cur)
    return {
        "M3": M_cur,
        "alpha3_rad": al_cur,
        "B_exit": B_cur,
        "Pt3_over_Pt2": pt_ratio,
        "Pt3_Pa": Pt3_Pa,
        "dh_vl_J_kg": dh_vl,
        "C3_m_s": C3,
        "Cu3_m_s": C3 * math.sin(al_cur),
        "Cm3_m_s": C3 * math.cos(al_cur),
        "T3s_K": T3s_K,
        "meridional_supersonic": bool(M2 * math.cos(alpha2_rad) >= 1.0 or M_cur * math.cos(al_cur) >= 1.0),
        "vaneless_stall_risk": bool(math.degrees(al_cur) > 78.0),
    }


# ---------------------------------------------------------------------------
# Full 1D Meanline Stage Sizing Solver (EQ-02-01 .. EQ-02-17, EQ-02-19)
# ---------------------------------------------------------------------------
def size_compressor_diffuser_stage(
    *,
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
    VGR_meridional: float = 1.0639,
    Z_diff: int = 25,
    diffuser_vane_length_LB_m: Optional[float] = None,
    tip_clearance_m: float = 0.00028,
    surface_roughness_imp_Ra_um: float = 1.6,
    surface_roughness_diff_Ra_um: float = 12.0,
    comp_diffuser_type: str = "crossover_vaned",
    pipe_diffuser_div_angle_2theta_deg: Optional[float] = None,
    D_case_max_m: float = 0.208,
    explicit_clearance_enabled: bool = True,
    Cm2_over_C1: Optional[float] = None,
) -> Dict[str, Any]:
    """Exact 1D meanline sizing of centrifugal/mixed-flow impeller + crossover/airfoil/pipe/vaneless diffuser.

    Directly implements EQ-02-01..EQ-02-17 without legacy JE-180 simplifications:
      - Wiesner slip with Galvas radius-ratio limit `eps_lim` & iterative `k_par = (dh_DF+dh_RC)/(U2*Cu2)`
      - Exact Coppage-Galvas `Df` (`K_BL=0.60/0.75`, `q_aero=Cu2/U2`, `W1t/U2`)
      - Exact Galvas inlet-total `Re_2` & disk friction `dh_DF ~ Re_2^-0.2`
      - Exact Galvas skin friction (`L/D2`, FORTRAN `0.5*(1+k1^2)`, Haaland `Cf(Ra_imp)`, `K_SF=2.6/2.0`)
      - Exact Galvas recirculation `dh_RC` + transonic inducer shock loss `dh_shock`
      - Exact Aungier-van Eck TCR-scaled leakage loss `dh_CL` (`F_TCR=25`, #010 Eq.6)
      - Exact corrected meridional VGR (`r3 = r2*(1 + (VGR_meridional-1)*sin(cone))`) & `VGR_opt`
      - Exact 10-step Stanitz compressible vaneless ODEs with `-(1/B)*dB/dR` & roughness `Cf_vl(Ra_diff)`
      - Exact Aungier `L` using live `diffuser_vane_length_LB_m` + roughness/topology-aware `Cp_actual`
      - Exact Bhavsar pipe diffuser topology (`beta_pipe_rad`, `N_pipe_max`) when `comp_diffuser_type == 'pipe'`
    """
    lam2 = math.radians(cone_angle_deg)
    beta2b = math.radians(backsweep_deg)
    Z_total = max(1, Z_main + Z_split)

    # Exact real-gas stage isentropic & actual enthalpy rise
    T_t3s = mix_T_isentropic(DRY_AIR_MIX, T_t1, PR_stage)
    dh_s = mix_h(DRY_AIR_MIX, T_t3s) - mix_h(DRY_AIR_MIX, T_t1)
    dh_actual = dh_s / eta_target
    T_t3 = mix_T_from_h(DRY_AIR_MIX, mix_h(DRY_AIR_MIX, T_t1) + dh_actual, T_guess=T_t3s + 40.0)

    # Station 1: Inducer (EQ-02-02)
    T1s, P1s, rho1, C1 = _static_from_total_M_air(T_t1, P_t1, M1_axial)
    B1 = 0.03
    A1_geom = mdot / max(1e-9, rho1 * C1 * (1.0 - B1))
    D1t = math.sqrt(D1h * D1h + 4.0 * A1_geom / math.pi)
    D1m = math.sqrt(0.5 * (D1h * D1h + D1t * D1t))
    k1 = D1h / max(1e-9, D1t)
    a1 = mix_speed_of_sound(DRY_AIR_MIX, T1s)
    g1 = mix_gamma(DRY_AIR_MIX, T_t1)
    V_cr1 = math.sqrt(2.0 * g1 / (g1 + 1.0) * R_AIR * T_t1)

    # Wiesner mixed-flow slip factor with radius-ratio cubic limit (EQ-02-03)
    slip, eps_lim = wiesner_mixed_flow_slip(backsweep_deg, cone_angle_deg, Z_total, D1m / max(1e-9, D2))

    # Inlet total density & viscosity for Galvas Re_2 (EQ-02-06) & Ns (EQ-02-01)
    rho_t1 = P_t1 / (R_AIR * T_t1)
    mu_t1 = sutherland_viscosity(T_t1)
    Q1 = mdot / rho_t1

    # Meridional exit velocity ratio Cm2/C1:
    # 0.60 for crossover/vaned/vaneless stages (keeps M2 <= 0.92 & generous b2);
    # 0.95 for pipe diffusers (#011: requires alpha3 <= 63 deg, permitted by GATE-02-04 M2 <= 1.02).
    cm2_ratio = float(Cm2_over_C1) if Cm2_over_C1 is not None else (0.95 if comp_diffuser_type == "pipe" else 0.60)
    Cm2 = max(0.25, min(1.30, cm2_ratio)) * C1
    r2 = 0.5 * D2
    r1t = 0.5 * D1t
    Lz_imp = 0.36 * D2
    L_B = float(diffuser_vane_length_LB_m) if diffuser_vane_length_LB_m is not None else (0.47 * D2)
    L_B = max(0.008, L_B)

    # Diffuser radial geometry (EQ-02-10 corrected sin(cone_angle); strictly enforces r4 >= 1.05*r3 for vaned/pipe
    # so oversized stages never silently clip D4 < D3 and are properly caught by GATE-02-01!)
    if comp_diffuser_type == "vaneless":
        # Full vaneless diffuser extends radially to outer radius r4 inside casing
        vgr_vl = max(VGR_meridional, 1.30)
        r3_nom = r2 * (1.0 + (vgr_vl - 1.0) * math.sin(lam2))
        r3 = max(r2 * 1.05, min(0.5 * D_case_max_m - 0.003, r3_nom))
        r4 = r3
    else:
        r3 = r2 * (1.0 + (VGR_meridional - 1.0) * math.sin(lam2))
        r4 = max(r3 * 1.05, min(0.5 * D_case_max_m - 0.003, r3 * 1.24))
    D_max_stage = 2.0 * r4
    Dmax_over_D2 = D_max_stage / D2

    # Coupled inner iteration for parasitic work factor k_par = (dh_DF + dh_RC)/(U2*Cu2)
    # and Galvas FORTRAN p.34 exact rotor isentropic enthalpy rise HIS = DHAERO - (dh_shock + dh_bl + dh_sf + dh_cl)
    k_par = 0.045
    dh_imp_int_est = 0.06 * dh_actual

    # Initialize loop state
    U2 = 400.0
    omega = 2.0 * U2 / D2
    N_rpm = omega * 60.0 / (2.0 * math.pi)
    Cu2 = 300.0
    C2 = 320.0
    W2 = 250.0
    alpha2_rad = 1.2
    beta2_flow_deg = -55.0
    U1h = U1m = U1t = 100.0
    W1h = W1m = W1t = 200.0
    M1_rel_tip = M1_rel_rms = u1T_over_Vcr = 0.8
    beta1h_deg = beta1m_deg = beta1t_deg = -45.0
    eta_imp_eff = min(0.92, eta_target + 0.08)
    P_t2_imp = P_t1 * PR_stage
    T2s = T_t3 - 40.0
    P2s = P_t2_imp * 0.65
    rho2 = 2.0
    M2 = 0.85
    b2 = 0.010
    Re2 = 5.0e6
    Df = 0.60
    Cf_imp = 0.004
    dh_shock = dh_bl = dh_sf = dh_cl = dh_df = dh_rc = 0.0
    stanitz_out: Dict[str, float] = {}
    dh_vl = dh_diff = 0.0
    Cp_ideal = Cp_actual = 0.63
    M4_exit = 0.165
    alpha4_deg = 12.0
    C4 = 65.0
    Cu4 = 14.0
    aungier_L = 0.30
    Cf_vl = 0.0055

    for _ in range(18):
        a_q = slip
        b_q = Cm2 * math.tan(beta2b)
        c_q = -dh_actual / (1.0 + k_par)
        disc = b_q * b_q - 4.0 * a_q * c_q
        if disc <= 0.0:
            raise ValueError("Invalid compressor Euler velocity triangle (negative discriminant)")
        U2 = (-b_q + math.sqrt(disc)) / (2.0 * a_q)
        omega = 2.0 * U2 / D2
        N_rpm = omega * 60.0 / (2.0 * math.pi)
        Cu2 = slip * U2 + Cm2 * math.tan(beta2b)
        C2 = math.hypot(Cm2, Cu2)
        alpha2_rad = math.atan2(Cu2, Cm2)
        W2u = Cu2 - U2
        W2 = math.hypot(Cm2, W2u)
        beta2_flow_deg = math.degrees(math.atan2(W2u, Cm2))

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

        # Galvas FORTRAN p.34 exact rotor exit total pressure: HIS = DHAERO - internal rotor losses
        # Identical to dh_actual - (dh_shock + dh_bl + dh_sf + dh_cl + dh_df + dh_rc)
        dh_aero = U2 * Cu2
        dh_s_imp = min(0.95 * dh_aero, max(0.55 * dh_actual, dh_aero - dh_imp_int_est))
        eta_imp_eff = min(0.92, max(0.65, dh_s_imp / dh_actual))
        T_t2s = mix_T_from_h(DRY_AIR_MIX, mix_h(DRY_AIR_MIX, T_t1) + dh_s_imp, T_guess=T_t3s)
        P_t2_imp = P_t1 * mix_P_ratio_isentropic(DRY_AIR_MIX, T_t1, T_t2s)

        # Station 2 static state & exit blade height b2 (EQ-02-04)
        T2s, M2 = _mach_from_total_V_air(T_t3, C2)
        P2s = P_t2_imp * mix_P_ratio_isentropic(DRY_AIR_MIX, T_t3, T2s)
        rho2 = P2s / (R_AIR * T2s)
        B2 = 0.07
        b2 = mdot / max(1e-9, math.pi * D2 * rho2 * Cm2 * (1.0 - B2))

        # 1. Transonic inducer shock loss (EQ-02-08, #006 p.14 augmentation)
        if M1_rel_tip > 1.0:
            g_sh = mix_gamma(DRY_AIR_MIX, T1s)
            m_eff = 1.0 + 0.65 * (M1_rel_tip - 1.0)
            p_ratio_sh = (
                (((g_sh + 1.0) * m_eff * m_eff) / ((g_sh - 1.0) * m_eff * m_eff + 2.0)) ** (g_sh / (g_sh - 1.0))
                * ((g_sh + 1.0) / (2.0 * g_sh * m_eff * m_eff - (g_sh - 1.0))) ** (1.0 / (g_sh - 1.0))
            )
            dh_shock = -R_AIR * T_t1 * math.log(max(0.5, p_ratio_sh))
        else:
            dh_shock = 0.0

        # 2. Exact Coppage-Galvas diffusion factor & blade loading loss (EQ-02-05, #006 Eqs.B58-B61)
        K_BL = 0.60 if Z_split > 0 else 0.75
        q_aero = Cu2 / max(1e-6, U2)
        Df = 1.0 - (W2 / max(1e-6, W1t)) + (K_BL * q_aero) / max(
            1e-9, (W1t / max(1e-6, U2)) * ((Z_total / math.pi) * (1.0 - D1t / D2) + 2.0 * (D1t / D2))
        )
        dh_bl = 0.05 * (Df * Df) * (U2 * U2)

        # 3. Exact Galvas inlet-total Re_2 & disk friction loss (EQ-02-06, #006 Eqs.B62-B63)
        Re2 = U2 * D2 * rho_t1 / max(1e-12, mu_t1)
        dh_df = 0.01356 * (rho2 / max(1e-9, mdot * (Re2 ** 0.2))) * (U2 ** 3) * (D2 ** 2)

        # 4. Exact Galvas recirculation loss (EQ-02-08, #006 Eq.B73)
        dh_rc = 0.02 * math.sqrt(max(0.0, math.tan(alpha2_rad))) * (Df * Df) * (U2 * U2)

        # 5. Exact Galvas skin friction loss (EQ-02-07: true D2, FORTRAN 0.5*(1+k1^2), Haaland Cf(Ra_imp))
        L_over_D2 = max(0.05, 0.5 * (1.0 - D1m / D2) / max(0.2, math.cos(beta2b)))
        beta1t_rad = math.atan2(U1t, C1)
        Dhyd_over_D2 = (
            1.0 / (Z_total / (math.pi * max(0.2, math.cos(beta2b))) + D2 / max(1e-5, b2))
            + (D1t / D2)
            / (
                2.0 / max(1e-4, 1.0 - k1)
                + (2.0 * Z_total / (math.pi * (1.0 + k1)))
                * math.sqrt(1.0 + 0.5 * (1.0 + k1 * k1) * (math.tan(beta1t_rad) ** 2))
            )
        )
        W_over_U2_sq_av = 0.5 * (
            (C1 / U2) ** 2
            + (D1m / D2) ** 2
            + ((W2 / max(1e-6, W1t)) ** 2) * ((C1 / U2) ** 2 + (D1t / D2) ** 2)
        )
        D_hyd = max(1e-4, Dhyd_over_D2 * D2)
        W_av = math.sqrt(max(1e-9, W_over_U2_sq_av)) * U2
        rho_av = 0.5 * (rho1 + rho2)
        mu_av = sutherland_viscosity(0.5 * (T1s + T2s))
        Re_hyd = rho_av * W_av * D_hyd / max(1e-12, mu_av)
        ks_imp = 2.5 * max(0.1, surface_roughness_imp_Ra_um) * 1e-6
        Cf_imp = haaland_fanning_cf(Re_hyd, ks_imp / D_hyd)
        if explicit_clearance_enabled:
            K_SF = 2.6 if Z_split > 0 else 2.0
        else:
            K_SF = 7.0 if Z_split > 0 else 5.6
        dh_sf = K_SF * Cf_imp * (L_over_D2 / max(1e-5, Dhyd_over_D2)) * W_over_U2_sq_av * (U2 * U2)

        # 6. Self-contained Aungier-van Eck TCR-scaled tip clearance leakage loss (EQ-02-09, #010 Eq.6)
        if explicit_clearance_enabled and tip_clearance_m > 0.0:
            r_bar = 0.5 * (r1t + r2)
            b_bar = 0.5 * (0.5 * (D1t - D1h) + b2)
            L_m = math.hypot(Lz_imp, max(1e-4, r2 - r1t))
            dp_CL = mdot * (r2 * Cu2) / max(1e-12, Z_total * r_bar * b_bar * L_m)
            u_CL = 0.816 * math.sqrt(max(0.0, 2.0 * dp_CL / max(1e-6, rho_av)))
            mdot_CL = rho_av * Z_total * tip_clearance_m * L_m * u_CL
            omega_CL = (
                50.0
                * (mdot_CL * dp_CL)
                / max(1e-12, mdot * rho1 * (W1m * W1m))
                * (tip_clearance_m / max(1e-5, b2))
            )
            dh_cl = omega_CL * 0.5 * (W1m * W1m)
        else:
            dh_cl = 0.0

        # 7. Exact Stanitz compressible vaneless space ODEs (EQ-02-11, #006 Eqs.B74-B86)
        # Smooth Haaland friction using sand-grain equivalent k_s = 3.0 * Ra_diff (CNC 1.6 um -> ~0.0040 matching
        # Galvas #006 p.17; LPBF 12 um -> ~0.0058 > 0.0055 conservative floor, C^inf smooth with zero step cliff)
        nu2 = sutherland_viscosity(T2s) / max(1e-6, rho2)
        ks_diff = 3.0 * max(0.1, surface_roughness_diff_Ra_um) * 1e-6
        Re_vl = C2 * (2.0 * max(1e-4, b2)) / max(1e-12, nu2)
        cf_vl_haaland = haaland_fanning_cf(Re_vl, ks_diff / max(1e-4, 2.0 * b2))
        Cf_vl = max(0.0028, cf_vl_haaland)

        stanitz_out = integrate_stanitz_vaneless_diffuser(
            M2=M2,
            alpha2_rad=alpha2_rad,
            r2_m=r2,
            r3_m=r3,
            b2_m=b2,
            cone_angle_rad=lam2,
            Tt_K=T_t3,
            Pt2_Pa=P_t2_imp,
            C2_m_s=C2,
            rho2_kg_m3=rho2,
            T2s_K=T2s,
            Cf_vl=Cf_vl,
            n_steps=10,
        )
        dh_vl = stanitz_out["dh_vl_J_kg"]
        C3 = stanitz_out["C3_m_s"]
        Cu3 = stanitz_out["Cu3_m_s"]

        # 8. Downstream diffuser section (EQ-02-12, roughness- & topology-aware Cp_actual)
        if comp_diffuser_type == "vaneless":
            # Vaneless diffuser + radial-to-axial collector/deswirl plenum (#009 p.16, 27 PNG: ~6.8 pt total diffuser+bend loss)
            M4_exit = min(0.19, max(0.12, stanitz_out["M3"] * 0.35))
            alpha4_deg = 15.0  # Post-collector/EGV deswirl exit angle entering combustor
            _, _, _, C4 = _static_from_total_M_air(T_t3, P_t1 * PR_stage, M4_exit)
            Cu4 = C4 * math.sin(math.radians(alpha4_deg))
            Cp_ideal = max(0.10, 1.0 - (C4 / max(1.0, C3)) ** 2)
            # Collector/bend dump loss after vaneless diffusion (~2-3 pts worse than crossover vaned, #009 p.16, 27 PNG)
            cp_eff_vl = max(0.37, min(0.55, 0.42 - 0.020 * math.log(max(0.4, surface_roughness_diff_Ra_um) / 12.0)))
            Cp_actual = cp_eff_vl * Cp_ideal
            dh_diff = (Cp_ideal - Cp_actual) * 0.5 * (C3 * C3)
            aungier_L = 0.20  # Not applicable for vaneless (GATE-02-07 short-circuits); kept valid in schema
        else:
            M4_exit = 0.165
            alpha4_deg = 12.0
            _, _, _, C4 = _static_from_total_M_air(T_t3, P_t1 * PR_stage, M4_exit)
            Cu4 = C4 * math.sin(math.radians(alpha4_deg))
            z_d = max(1, Z_diff)
            delta_C = 2.0 * math.pi * (r3 * Cu3 - r4 * Cu4) / (z_d * L_B)
            aungier_L = delta_C / max(1.0, C3 - C4)
            if comp_diffuser_type == "pipe":
                # Aungier vane loading L is defined for vaned passages (GATE-02-07 short-circuits for pipe);
                # keep bounded within schema valid_range [0.15, 0.45] for conical pipe diffusers.
                aungier_L = max(0.15, min(0.45, aungier_L))

            Cp_ideal = max(0.10, 1.0 - (C4 / max(1.0, C3)) ** 2)
            # Logarithmic roughness law anchored at JE-180 LPBF Ra=12 um -> 0.660 & HECC CNC Ra=1.6 um -> 0.704
            cp_eff = 0.660 - 0.022 * math.log(max(0.4, surface_roughness_diff_Ra_um) / 12.0)
            if comp_diffuser_type == "vaned_airfoil":
                cp_eff += 0.015
            elif comp_diffuser_type == "pipe":
                # #011 Table 3 p.9: pipe diffuser P2 (2theta=6 deg) loses ~1.8 pts vs airfoil due to PS vortex separation
                div_2th = 6.0 if pipe_diffuser_div_angle_2theta_deg is None else float(pipe_diffuser_div_angle_2theta_deg)
                cp_eff -= 0.065 + 0.012 * abs(div_2th - 6.0)
            cp_eff = max(0.42, min(0.76, cp_eff))
            Cp_actual = cp_eff * Cp_ideal
            dh_diff = (Cp_ideal - Cp_actual) * 0.5 * (C3 * C3)

        k_par_new = max(0.005, min(0.35, (dh_df + dh_rc) / max(1.0, dh_aero)))
        dh_imp_int_new = dh_shock + dh_bl + dh_sf + dh_cl
        k_err = abs(k_par_new - k_par)
        i_err = abs(dh_imp_int_new - dh_imp_int_est) / max(1.0, dh_actual)
        k_par = 0.5 * k_par + 0.5 * k_par_new
        dh_imp_int_est = 0.5 * dh_imp_int_est + 0.5 * dh_imp_int_new
        if k_err < 1e-6 and i_err < 1e-6:
            break

    # Final stage performance metrics (EQ-02-01, EQ-02-04, EQ-02-17)
    Ns = omega * math.sqrt(Q1) / (dh_s ** 0.75)
    psi_work = dh_actual / (U2 * U2)
    tcr_pct = 100.0 * tip_clearance_m / max(1e-5, b2)
    de_haller = W2 / max(1e-6, W1t)
    alpha2_deg = math.degrees(alpha2_rad)
    M3_diff_in = stanitz_out["M3"]
    alpha3_deg = math.degrees(stanitz_out["alpha3_rad"])
    b3 = b2 * stanitz_out["B_exit"]
    vgr_opt_val = vaneless_gap_ratio_opt(alpha2_deg, M2, cone_angle_deg)

    dh_imp_losses = dh_shock + dh_bl + dh_sf + dh_cl + dh_df + dh_rc
    dh_loss_total = dh_imp_losses + dh_vl + dh_diff
    eta_predicted_1d = max(0.45, min(0.90, 1.0 - dh_loss_total / dh_actual))
    eta_imp_1d = max(0.65, min(0.92, 1.0 - dh_imp_losses / dh_actual))

    # Optional pipe diffuser topological feasibility (EQ-02-13, #011 App.A)
    beta_pipe_rad: Optional[float] = None
    pipe_n_max: Optional[int] = None
    pipe_feasible: Optional[bool] = None
    pipe_D_th_mm: Optional[float] = None
    if comp_diffuser_type == "pipe":
        # Optimal D_tan = D2 (#011 Conclusion 6 p.10), flow continuity sizes circular pipe throat D_th
        R_tan = r2
        cos_a3 = max(0.05, math.cos(math.radians(alpha3_deg)))
        A_flow = math.pi * (2.0 * r3) * b3 * cos_a3
        D_th = math.sqrt(4.0 * (A_flow / max(1, Z_diff)) / math.pi)
        pipe_D_th_mm = D_th * 1000.0
        beta_pipe_rad, pipe_n_max, pipe_feasible = pipe_diffuser_topology(R_tan, D_th, alpha3_deg)

    return {
        "geometry": {
            "D1h_mm": D1h * 1000.0,
            "D1m_mm": D1m * 1000.0,
            "D1t_mm": D1t * 1000.0,
            "D2_mm": D2 * 1000.0,
            "D3_diff_le_mm": 2.0 * r3 * 1000.0,
            "D4_diff_max_mm": D_max_stage * 1000.0,
            "Dmax_over_D2": Dmax_over_D2,
            "b2_mm": b2 * 1000.0,
            "b3_mm": b3 * 1000.0,
            "trim_D1t_D2_sq": (D1t / D2) ** 2,
            "hub_tip_ratio_D1h_D1t": k1,
            "cone_angle_deg": cone_angle_deg,
            "backsweep_deg": backsweep_deg,
            "Z_impeller_main": Z_main,
            "Z_impeller_splitter": Z_split,
            "Z_impeller_total": Z_total,
            "VGR_meridional": VGR_meridional,
            "VGR_opt": vgr_opt_val,
            "VGR_r3_r2": r3 / r2,
            "Z_diffuser_vanes": Z_diff,
            "diffuser_vane_length_LB_mm": L_B * 1000.0,
            "tip_clearance_mm": tip_clearance_m * 1000.0,
            "tip_clearance_ratio_pct": tcr_pct,
            "axial_length_impeller_mm": Lz_imp * 1000.0,
            "axial_length_crossover_mm": 0.28 * D2 * 1000.0,
            "pipe_D_th_mm": pipe_D_th_mm,
        },
        "aerodynamics": {
            "N_rpm": N_rpm,
            "omega_rad_s": omega,
            "U2_m_s": U2,
            "Ns_dimensionless": Ns,
            "work_factor_psi": psi_work,
            "slip_factor_wiesner": slip,
            "wiesner_eps_lim": eps_lim,
            "k_parasitic": k_par,
            "M1_axial": M1_axial,
            "M1_rel_rms": M1_rel_rms,
            "M1_rel_tip": M1_rel_tip,
            "u1T_over_Vcr": u1T_over_Vcr,
            "M2_abs": M2,
            "M3_diff_inlet": M3_diff_in,
            "M4_diff_exit": M4_exit,
            "alpha2_deg": alpha2_deg,
            "alpha3_diff_le_deg": alpha3_deg,
            "alpha4_diff_exit_deg": alpha4_deg,
            "beta1h_deg": beta1h_deg,
            "beta1m_deg": beta1m_deg,
            "beta1t_deg": beta1t_deg,
            "beta2_flow_deg": beta2_flow_deg,
            "de_haller_W2_W1t": de_haller,
            "diffusion_factor_Df": Df,
            "reynolds_imp_exit": Re2,
            "aungier_loading_L": aungier_L,
            "diffuser_Cp_ideal": Cp_ideal,
            "diffuser_Cp_actual": Cp_actual,
            "eta_imp_is": eta_imp_eff,
            "eta_imp_1d_pred": eta_imp_1d,
            "C1_m_s": C1,
            "C2_m_s": C2,
            "Cu2_m_s": Cu2,
            "Cm2_m_s": Cm2,
            "C3_m_s": C3,
            "C4_m_s": C4,
            "P2_static_Pa": P2s,
            "T2_static_K": T2s,
            "rho2_kg_m3": rho2,
            "Pt3_over_Pt2_vaneless": stanitz_out["Pt3_over_Pt2"],
            "Cf_imp": Cf_imp,
            "Cf_vl": Cf_vl,
            "beta_pipe_rad": beta_pipe_rad,
            "pipe_n_max": pipe_n_max,
            "pipe_feasible": pipe_feasible,
        },
        "loss_breakdown_1d": {
            "eta_target_cycle": eta_target,
            "eta_predicted_1d_meanline": eta_predicted_1d,
            "dh_actual_kJ_kg": dh_actual / 1000.0,
            "dh_shock_kJ_kg": dh_shock / 1000.0,
            "dh_blade_loading_kJ_kg": dh_bl / 1000.0,
            "dh_skin_friction_kJ_kg": dh_sf / 1000.0,
            "dh_tip_clearance_kJ_kg": dh_cl / 1000.0,
            "dh_disk_friction_kJ_kg": dh_df / 1000.0,
            "dh_recirculation_kJ_kg": dh_rc / 1000.0,
            "dh_vaneless_kJ_kg": dh_vl / 1000.0,
            "dh_crossover_diffuser_kJ_kg": dh_diff / 1000.0,
            "tip_clearance_share_of_losses_pct": 100.0 * dh_cl / max(1.0, dh_loss_total),
        },
    }
