"""Step 1.2: 0D Off-Design Component-Map Matching, Flight Envelope & Corner Loads.

Implements physics-based single-shaft turbojet off-design matching (replacing
naive density scaling in #002):
  - Analytical mixed-flow compressor map anchored at JE-180 design point
    (to be swapped with SU2 3D CFD map in Phase 4.1 via Loop L1).
  - NASA #040 (p.16-17) Reynolds Number Index (RNI < 0.50) degradation model.
  - Fixed turbine NGV throat flow capacity (choked + smooth low-speed unchoked).
  - Fixed convergent nozzle exit area A9_eff (handles both choked & unchoked).
  - Real FADEC governor: limits mechanical speed N_mech and turbine inlet T_t4.

Generates:
  - cycle/flight_envelope.csv
  - cycle/corner_loads.json
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

from cycle.on_design import EngineDesignInput, solve_on_design
from cycle.thermo import (
    P_STD,
    T_STD,
    T_isentropic,
    gas_R,
    gas_h,
    isa_atmosphere,
    reynolds_number_index,
    sonic_throat_state,
    stagnation_from_static,
)


@dataclass
class CompressorMapAnchor:
    """Analytical mixed-flow compressor map anchored strictly to JE-180 design point."""
    mdot_c_des: float        # Design corrected air mass flow [kg/s]
    pr_des: float            # Design pressure ratio (4.5)
    eta_c_des: float         # Design isentropic efficiency (0.78)
    beta_des: float = 0.50   # Operating beta at design point (0=choke, 1=surge)
    rni_threshold: float = 0.50  # NASA #040 p.16-17 generalization threshold

    def evaluate(self, Nc: float, beta: float, rni: float = 1.0) -> Dict[str, float]:
        """Evaluate (mdot_c, PR, eta_c, SM_nasa_pct, rni_penalty) at (Nc, beta, RNI)."""
        Nc_c = max(0.35, min(1.25, Nc))
        b = max(-0.20, min(1.20, beta))

        # Reference (design-like beta=0.50) speedline anchors
        # Mixed-flow / centrifugal tip-speed work scaling: PR - 1 ~ Nc^2.15, mdot_c ~ Nc^1.35
        pr_ref = 1.0 + (self.pr_des - 1.0) * (Nc_c ** 2.15)
        mdot_ref = self.mdot_c_des * (Nc_c ** 1.35)

        # Speedline width narrows slightly at high Nc (transonic inducer choking)
        choke_span = 0.065 / (Nc_c ** 0.40)     # (mdot_choke - mdot_ref)/mdot_ref
        surge_span = 0.115 / (Nc_c ** 0.20)     # (mdot_ref - mdot_surge)/mdot_ref

        mdot_choke = mdot_ref * (1.0 + choke_span)
        mdot_surge = mdot_ref * (1.0 - surge_span)

        # Smooth monotonic mdot_c(beta): beta=0 -> choke, beta=0.5 -> mdot_ref, beta=1 -> surge
        # Quadratic fit passing cleanly through (0, mdot_choke), (0.5, mdot_ref), (1, mdot_surge)
        # Note: m(b) = m_choke*(1-b)*(1-2b) + m_ref*4*b*(1-b) + m_surge*b*(2b-1)
        mdot_map = (
            mdot_choke * (1.0 - b) * (1.0 - 2.0 * b)
            + mdot_ref * 4.0 * b * (1.0 - b)
            + mdot_surge * b * (2.0 * b - 1.0)
        )

        # Pressure ratio increases smoothly from choke to surge
        pr_surge = 1.0 + (pr_ref - 1.0) * 1.095
        pr_choke = 1.0 + (pr_ref - 1.0) * 0.65
        pr_map = (
            pr_choke * (1.0 - b) * (1.0 - 2.0 * b)
            + pr_ref * 4.0 * b * (1.0 - b)
            + pr_surge * b * (2.0 * b - 1.0)
        )
        pr_map = max(1.05, pr_map)

        # Efficiency island peaking near (Nc=0.98, beta=0.52), degrading at idle/choke/surge
        eta_speed = self.eta_c_des - 0.30 * ((Nc_c - 1.0) ** 2) - 0.04 * max(0.0, 1.0 - Nc_c)
        eta_beta_pen = 0.14 * ((b - 0.50) ** 2) + 0.06 * max(0.0, 0.25 - b) ** 2
        eta_map = max(0.50, min(0.84, eta_speed - eta_beta_pen))

        # Apply NASA #040 (p.16-17) low-Reynolds degradation when RNI < 0.50
        rni_penalty = False
        if rni < self.rni_threshold:
            rni_penalty = True
            ratio = max(0.15, rni) / self.rni_threshold
            mdot_eff = mdot_map * (ratio ** 0.08)
            eta_eff = 1.0 - (1.0 - eta_map) * ((1.0 / ratio) ** 0.16)
            eta_eff = max(0.45, eta_eff)
        else:
            mdot_eff = mdot_map
            eta_eff = eta_map

        # NASA Surge Margin at constant corrected speed:
        # SM = ((PR_surge / mdot_surge) / (PR / mdot_map) - 1) * 100%
        sm_nasa_pct = (((pr_surge / mdot_surge) / (pr_map / mdot_map)) - 1.0) * 100.0

        return {
            "mdot_c": mdot_eff,
            "PR_c": pr_map,
            "eta_c": eta_eff,
            "PR_surge": pr_surge,
            "mdot_c_surge": mdot_surge,
            "SM_nasa_pct": sm_nasa_pct,
            "rni_penalty_applied": rni_penalty,
        }


def _turbine_flow_factor(pr_t: float, pr_t_choke: float = 1.85) -> float:
    """Smooth NGV flow capacity factor (1.0 when choked, elliptical drop when unchoked)."""
    if pr_t >= pr_t_choke:
        return 1.0
    if pr_t <= 1.001:
        return 0.01
    x = (1.0 / pr_t - 1.0 / pr_t_choke) / (1.0 - 1.0 / pr_t_choke)
    x = max(0.0, min(0.9999, x))
    return math.sqrt(1.0 - x * x)


def _turbine_eff_off_design(pr_t: float, pr_t_des: float, eta_t_des: float) -> float:
    """Smooth off-design turbine efficiency variation around design expansion ratio."""
    rel = (pr_t - pr_t_des) / max(0.2, pr_t_des)
    return max(0.68, min(eta_t_des + 0.01, eta_t_des - 0.12 * (rel ** 2)))


def _nozzle_flow_capacity_kg_s(
    T_t5: float,
    P_t5: float,
    P0: float,
    far: float,
    nozzle_eff: float,
    A9_eff: float,
) -> float:
    """Exact real-gas mass flow rate that fixed convergent nozzle A9_eff passes at (T_t5, P_t5, P0)."""
    if P_t5 <= P0 * 1.0005:
        return 0.0
    npr = P_t5 / P0
    T_star, P_crit, V_star, npr_crit = sonic_throat_state(T_t5, P_t5, far=far, nozzle_eff=nozzle_eff)
    R_noz = gas_R(far)
    if npr >= npr_crit:
        T9, P9, V9 = T_star, P_crit, V_star
    else:
        P9 = P0
        T9s = T_isentropic(T_t5, P0 / P_t5, far=far)
        h_t5 = gas_h(T_t5, far)
        h9 = h_t5 - nozzle_eff * (h_t5 - gas_h(T9s, far))
        # Use exact speed
        V9 = math.sqrt(max(0.0, 2.0 * (h_t5 - h9)))
        # Approximate T9 accurately from h9 via T9s + loss/cp
        from cycle.thermo import T_from_h
        T9 = T_from_h(h9, far, T_guess=T9s)
    rho9 = P9 / (R_noz * T9)
    return rho9 * V9 * A9_eff


def _eval_residuals(
    Nc: float,
    beta: float,
    Tt4: float,
    altitude_m: float,
    mach: float,
    inlet_rec: float,
    cmap: CompressorMapAnchor,
    dp_ref: Dict[str, object],
    eta_c_override: float | None = None,
) -> Tuple[float, float, Dict[str, object]]:
    """Evaluate (R_ngv, R_nozzle, state_dict) for off-design point (Nc, beta, Tt4)."""
    atm = isa_atmosphere(altitude_m)
    T_t2, P_t2_ideal, _ = stagnation_from_static(atm.T_K, atm.P_Pa, mach, far=0.0)
    P_t2 = P_t2_ideal * inlet_rec
    delta_2 = P_t2 / P_STD
    theta_2 = T_t2 / T_STD
    rni = reynolds_number_index(T_t2, P_t2)

    m_out = cmap.evaluate(Nc, beta, rni=rni)
    mdot_air = m_out["mdot_c"] * delta_2 / math.sqrt(theta_2)
    eta_c_used = m_out["eta_c"] if eta_c_override is None else eta_c_override

    base_inputs = dp_ref["inputs"]
    # Combustor efficiency degrades slightly at very low idle pressure/FAR
    eta_b_used = float(base_inputs["combustor_eff"])
    if m_out["PR_c"] < 2.2:
        eta_b_used = max(0.85, eta_b_used - 0.08 * ((2.2 - m_out["PR_c"]) / 1.2) ** 2)

    # First pass with design eta_t to obtain PR_t, then refine turbine eff once
    eta_t_des = float(base_inputs["turbine_eff"])
    pr_t_des = float(dp_ref["turbine_pr"])
    eta_t_used = eta_t_des

    for _ in range(2):
        inp = EngineDesignInput(
            altitude_m=altitude_m,
            mach=mach,
            ambient_T_K=atm.T_K,
            ambient_P_Pa=atm.P_Pa,
            inlet_pressure_recovery=inlet_rec,
            mdot_air_kg_s=mdot_air,
            compressor_pr=m_out["PR_c"],
            compressor_eff=eta_c_used,
            combustor_eff=eta_b_used,
            combustor_dp_frac=float(base_inputs["combustor_dp_frac"]),
            combustor_heat_loss_frac=float(base_inputs["combustor_heat_loss_frac"]),
            fuel_lhv_J_kg=float(base_inputs["fuel_lhv_J_kg"]),
            turbine_inlet_T_K=Tt4,
            turbine_eff=eta_t_used,
            mechanical_eff=float(base_inputs["mechanical_eff"]),
            shaft_power_offtake_W=float(base_inputs["shaft_power_offtake_W"]),
            secondary_air_bleed_frac=float(base_inputs["secondary_air_bleed_frac"]),
            bleed_returned_to_nozzle=bool(base_inputs["bleed_returned_to_nozzle"]),
            nozzle_eff=float(base_inputs["nozzle_eff"]),
            nozzle_thrust_coeff=float(base_inputs["nozzle_thrust_coeff"]),
            nozzle_discharge_coeff=float(base_inputs["nozzle_discharge_coeff"]),
        )
        res = solve_on_design(inp)
        eta_t_used = _turbine_eff_off_design(res.turbine_pr, pr_t_des, eta_t_des)

    # Residual 1: NGV flow capacity match
    k_ngv_des = float(dp_ref["ngv_flow_capacity_SI"])
    k_ngv_avail = k_ngv_des * _turbine_flow_factor(res.turbine_pr)
    r_ngv = (res.ngv_flow_capacity_SI - k_ngv_avail) / k_ngv_des

    # Residual 2: Fixed convergent nozzle mass flow match
    A9_eff_des = float(dp_ref["nozzle_area_eff_m2"])
    Pt5 = float(res.stations["5"]["P_t_Pa"])
    mdot_noz_avail = _nozzle_flow_capacity_kg_s(
        res.egt_Tt5_K, Pt5, atm.P_Pa, res.far_combustor, float(base_inputs["nozzle_eff"]), A9_eff_des
    )
    r_noz = (mdot_noz_avail - res.mdot_nozzle_kg_s) / max(1e-6, res.mdot_nozzle_kg_s)

    state = {
        "cycle": res,
        "map": m_out,
        "Nc": Nc,
        "N_mech_frac": Nc * math.sqrt(theta_2),
        "beta": beta,
        "Tt4_K": Tt4,
        "r_ngv": r_ngv,
        "r_noz": r_noz,
        "rni": rni,
        "theta_2": theta_2,
        "delta_2": delta_2,
    }
    return r_ngv, r_noz, state


def _solve_2d_newton(
    x0: Tuple[float, float],
    bounds: Tuple[Tuple[float, float], Tuple[float, float]],
    eval_fn,
    max_iter: int = 40,
    tol: float = 1e-6,
) -> Tuple[bool, Tuple[float, float], Dict[str, object]]:
    """Damped 2x2 Newton-Raphson solver with line search and finite-difference Jacobian."""
    x1, x2 = x0
    (lo1, hi1), (lo2, hi2) = bounds

    def _clamp(a: float, b: float) -> Tuple[float, float]:
        return max(lo1, min(hi1, a)), max(lo2, min(hi2, b))

    x1, x2 = _clamp(x1, x2)
    r1, r2, st = eval_fn(x1, x2)
    norm = math.hypot(r1, r2)

    for _ in range(max_iter):
        if norm < tol:
            return True, (x1, x2), st
        h1 = max(1e-5, abs(x1) * 1e-4)
        h2 = max(1e-4, abs(x2) * 1e-4)
        x1p = min(hi1, x1 + h1) if x1 + h1 <= hi1 else x1 - h1
        x2p = min(hi2, x2 + h2) if x2 + h2 <= hi2 else x2 - h2
        dh1 = x1p - x1
        dh2 = x2p - x2

        r1_1, r2_1, _ = eval_fn(x1p, x2)
        r1_2, r2_2, _ = eval_fn(x1, x2p)
        j11 = (r1_1 - r1) / dh1
        j21 = (r2_1 - r2) / dh1
        j12 = (r1_2 - r1) / dh2
        j22 = (r2_2 - r2) / dh2

        det = j11 * j22 - j12 * j21
        if abs(det) < 1e-14:
            break
        dx1 = -(j22 * r1 - j12 * r2) / det
        dx2 = -(-j21 * r1 + j11 * r2) / det

        # Limit max step size for robustness
        max_d1 = 0.20 * (hi1 - lo1)
        max_d2 = 0.20 * (hi2 - lo2)
        scale = min(1.0, max_d1 / max(1e-12, abs(dx1)), max_d2 / max(1e-12, abs(dx2)))
        dx1 *= scale
        dx2 *= scale

        accepted = False
        alpha = 1.0
        for _ in range(10):
            nx1, nx2 = _clamp(x1 + alpha * dx1, x2 + alpha * dx2)
            try:
                nr1, nr2, nst = eval_fn(nx1, nx2)
                nnorm = math.hypot(nr1, nr2)
                if nnorm < norm:
                    x1, x2, r1, r2, st, norm = nx1, nx2, nr1, nr2, nst, nnorm
                    accepted = True
                    break
            except ValueError:
                pass
            alpha *= 0.5

        if not accepted:
            break

    return (norm < 1e-4), (x1, x2), st


def solve_off_design_point(
    altitude_m: float,
    mach: float,
    N_mech_target_frac: float,
    Tt4_max_K: float,
    inlet_rec: float,
    cmap: CompressorMapAnchor,
    dp_ref: Dict[str, object],
    eta_c_override: float | None = None,
    enforce_Tt4_limit: bool = True,
) -> Dict[str, object]:
    """Solve matched off-design point with FADEC N_mech & T_t4 governor."""
    atm = isa_atmosphere(altitude_m)
    T_t2, _, _ = stagnation_from_static(atm.T_K, atm.P_Pa, mach, far=0.0)
    theta_2 = T_t2 / T_STD
    Nc_from_Nmech = N_mech_target_frac / math.sqrt(theta_2)
    # Also cap Nc at 1.08 (aerodynamic overspeed limit)
    Nc_try = min(1.08, Nc_from_Nmech)

    # First attempt: fixed Nc = Nc_try, solve (beta, Tt4)
    # Ensure initial Tt4 starts strictly in the active-nozzle domain (NPR > 1.05)
    # so Newton never starts on the flat zero-flow region (Pt5 <= P0) at idle.
    tt4_guess = max(860.0, min(Tt4_max_K, 1200.0 * (Nc_try ** 0.75) * math.sqrt(theta_2)))
    for _ in range(12):
        try:
            _, _, st_init = _eval_residuals(
                Nc_try, 0.50, tt4_guess, altitude_m, mach, inlet_rec, cmap, dp_ref, eta_c_override
            )
            if st_init["cycle"].nozzle_npr > 1.06:
                break
        except ValueError:
            pass
        tt4_guess = min(1350.0, tt4_guess + 60.0)

    def _eval_fixed_Nc(beta: float, tt4: float):
        return _eval_residuals(Nc_try, beta, tt4, altitude_m, mach, inlet_rec, cmap, dp_ref, eta_c_override)

    ok, (b_sol, tt4_sol), st = _solve_2d_newton(
        x0=(0.50, tt4_guess),
        bounds=((-0.10, 1.08), (620.0, 1500.0)),
        eval_fn=_eval_fixed_Nc,
    )
    governor_mode = "N_mech_governed" if Nc_try == Nc_from_Nmech else "N_corr_limit_108pct"

    # If Tt4 exceeds FADEC ceiling Tt4_max_K, switch to Tt4-governed mode: solve (beta, Nc) at Tt4 = Tt4_max_K
    if enforce_Tt4_limit and ok and tt4_sol > Tt4_max_K + 0.5:
        def _eval_fixed_Tt4(beta: float, Nc_val: float):
            return _eval_residuals(Nc_val, beta, Tt4_max_K, altitude_m, mach, inlet_rec, cmap, dp_ref, eta_c_override)

        ok2, (b2, nc2), st2 = _solve_2d_newton(
            x0=(b_sol, min(Nc_try, 0.98)),
            bounds=((-0.05, 1.05), (0.45, Nc_try)),
            eval_fn=_eval_fixed_Tt4,
        )
        if ok2:
            ok, st = ok2, st2
            governor_mode = f"Tt4_governed_{int(round(Tt4_max_K))}K"

    c = st["cycle"]
    m = st["map"]
    res_norm = math.hypot(st["r_ngv"], st["r_noz"])
    return {
        "converged": bool(ok and res_norm < 1e-4),
        "governor_mode": governor_mode,
        "residual_norm": round(res_norm, 8),
        "altitude_m": altitude_m,
        "mach": mach,
        "ambient_T_K": c.ambient_T_K,
        "ambient_P_Pa": c.ambient_P_Pa,
        "inlet_RNI": round(st["rni"], 4),
        "rni_penalty_applied": m["rni_penalty_applied"],
        "N_mech_pct": round(st["N_mech_frac"] * 100.0, 2),
        "N_corr_pct": round(st["Nc"] * 100.0, 2),
        "beta_comp": round(st["beta"], 4),
        "PR_c": round(m["PR_c"], 4),
        "eta_c": round(m["eta_c"] if eta_c_override is None else eta_c_override, 4),
        "SM_0D_pct": round(m["SM_nasa_pct"], 2),
        "mdot_air_kg_s": c.mdot_air_kg_s,
        "Pt3_bar": round(float(c.stations["3"]["P_t_Pa"]) / 1e5, 4),
        "Tt3_C": c.Tt3_C,
        "Tt4_K": round(st["Tt4_K"], 2),
        "EGT_Tt5_C": c.egt_Tt5_C,
        "T9_static_C": c.nozzle_static_T9_C,
        "NPR": c.nozzle_npr,
        "NPR_crit": c.nozzle_npr_crit,
        "nozzle_choked": c.nozzle_choked,
        "net_thrust_N": c.net_thrust_N,
        "tsfc_kg_N_h": c.tsfc_kg_N_h,
        "tsfc_lbm_lbf_h": c.tsfc_lbm_lbf_h,
        "far_combustor": c.far_combustor,
        "idle_lbo_warning_far_lt_0014": bool(c.far_combustor < 0.014),
        "compressor_power_kW": round(c.compressor_work_W / 1000.0, 2),
        "turbine_power_kW": round(c.turbine_work_W / 1000.0, 2),
        "shaft_balance_rel_err": c.shaft_balance_rel_err,
    }


def run_step_1_2(root: Path = Path(".")) -> Dict[str, object]:
    """Run full off-design flight envelope, throttle line, and corner load cases."""
    req = yaml.safe_load((root / "configs" / "requirements.yaml").read_text(encoding="utf-8"))
    dp_doc = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))
    dp_ref = dp_doc["nominal_design_point"]

    inlet_static = float(req["design_point_baseline"]["inlet_pressure_recovery_static"])
    inlet_flight = float(req["design_point_baseline"]["inlet_pressure_recovery_flight"])
    Tt4_max = float(req["design_point_baseline"]["turbine_inlet_T_K"])

    # Anchor compressor map to exact SLS design point corrected airflow
    delta_2_des = float(dp_ref["stations"]["2"]["P_t_Pa"]) / P_STD
    theta_2_des = float(dp_ref["stations"]["2"]["T_t_K"]) / T_STD
    mdot_c_des = float(dp_ref["mdot_air_kg_s"]) * math.sqrt(theta_2_des) / delta_2_des

    cmap = CompressorMapAnchor(
        mdot_c_des=mdot_c_des,
        pr_des=float(dp_ref["inputs"]["compressor_pr"]),
        eta_c_des=float(dp_ref["inputs"]["compressor_eff"]),
        beta_des=0.50,
        rni_threshold=0.50,
    )

    envelope_rows: List[Dict[str, object]] = []

    # 1. Flight Envelope Grid: Altitude [0, 3000, 6096, 9144] m x Mach [0.0, 0.2, 0.4, 0.6, 0.8]
    for alt in (0.0, 3000.0, 6096.0, 9144.0):
        for mach in (0.0, 0.2, 0.4, 0.6, 0.8):
            inlet_rec = inlet_static if mach == 0.0 else inlet_flight
            pt = solve_off_design_point(
                altitude_m=alt,
                mach=mach,
                N_mech_target_frac=1.00,
                Tt4_max_K=Tt4_max,
                inlet_rec=inlet_rec,
                cmap=cmap,
                dp_ref=dp_ref,
                enforce_Tt4_limit=True,
            )
            pt["sweep_type"] = "flight_envelope_100pct"
            envelope_rows.append(pt)

    # 2. Sea-Level Static Throttle Curve: 50% .. 107% mechanical speed
    for n_frac in (0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 1.00, 1.07):
        pt = solve_off_design_point(
            altitude_m=0.0,
            mach=0.0,
            N_mech_target_frac=n_frac,
            Tt4_max_K=1280.0 if n_frac > 1.0 else Tt4_max,
            inlet_rec=inlet_static,
            cmap=cmap,
            dp_ref=dp_ref,
            enforce_Tt4_limit=(n_frac <= 1.0),
        )
        pt["sweep_type"] = "sls_throttle_curve"
        envelope_rows.append(pt)

    # Write cycle/flight_envelope.csv
    csv_path = root / "cycle" / "flight_envelope.csv"
    fieldnames = ["sweep_type"] + [k for k in envelope_rows[0].keys() if k != "sweep_type"]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(envelope_rows)

    # 3. Dedicated Corner Load Cases (CP-1 .. CP-8) for downstream Phases 2-5
    # Note: CP-4 (SL M=0.8 Hot Dash) evaluates BOTH Tt4-governed 1200 K (actual FADEC limit)
    # and full 100% N_mech thermal envelope so Ti-6Al-4V structural/thermal margin is bounded.
    corner_cases = {
        "CP1_SLS_Design_100pct": solve_off_design_point(0.0, 0.0, 1.00, Tt4_max, inlet_static, cmap, dp_ref),
        "CP2_SLS_Degraded_eta_c_074": solve_off_design_point(
            0.0, 0.0, 1.00, Tt4_max, inlet_static, cmap, dp_ref, eta_c_override=0.74
        ),
        "CP3_SL_M04_Subsonic_Dip": solve_off_design_point(0.0, 0.4, 1.00, Tt4_max, inlet_flight, cmap, dp_ref),
        "CP4_SL_M08_Hot_Dash_100pct": solve_off_design_point(
            0.0, 0.8, 1.00, 1300.0, inlet_flight, cmap, dp_ref, enforce_Tt4_limit=False
        ),
        "CP4b_SL_M08_FADEC_1200K": solve_off_design_point(
            0.0, 0.8, 1.00, Tt4_max, inlet_flight, cmap, dp_ref, enforce_Tt4_limit=True
        ),
        "CP5_Cruise_6096m_M08": solve_off_design_point(6096.0, 0.8, 1.00, Tt4_max, inlet_flight, cmap, dp_ref),
        "CP6_HighAlt_9144m_M08_LowRNI": solve_off_design_point(9144.0, 0.8, 1.00, Tt4_max, inlet_flight, cmap, dp_ref),
        "CP7_SLS_Idle_50pct_Unchoked": solve_off_design_point(0.0, 0.0, 0.50, Tt4_max, inlet_static, cmap, dp_ref),
        "CP8_SLS_Overspeed_107pct_Qual": solve_off_design_point(
            0.0, 0.0, 1.07, 1350.0, inlet_static, cmap, dp_ref, enforce_Tt4_limit=False
        ),
    }

    total_pts = len(envelope_rows) + len(corner_cases)
    conv_pts = sum(1 for r in envelope_rows if r["converged"]) + sum(
        1 for v in corner_cases.values() if v["converged"]
    )
    min_sm_flight = min(r["SM_0D_pct"] for r in envelope_rows if r["sweep_type"] == "flight_envelope_100pct")
    min_sm_all = min(r["SM_0D_pct"] for r in envelope_rows)

    corner_doc = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 1 - Step 1.2 (0D Off-Design Flight Envelope & Corner Load Cases)",
            "map_status": "Preliminary analytical mixed-flow map anchored to JE-180 design point (to be replaced by SU2 CFD map in Phase 4.1 via Loop L1)",
            "rni_model": "NASA TM-X-3463 (#040 p.16-17): generalized for RNI >= 0.50, Wassell Reynolds penalty for RNI < 0.50",
            "convergence_summary": {
                "total_points": total_pts,
                "converged_points": conv_pts,
                "convergence_rate": round(conv_pts / total_pts, 6),
                "min_SM_flight_envelope_pct": min_sm_flight,
                "min_SM_all_points_pct": min_sm_all,
            },
        },
        "corner_cases": corner_cases,
    }
    json_path = root / "cycle" / "corner_loads.json"
    json_path.write_text(json.dumps(corner_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return corner_doc


if __name__ == "__main__":
    doc = run_step_1_2()
    cs = doc["metadata"]["convergence_summary"]
    print(f"Off-design converged: {cs['converged_points']}/{cs['total_points']} ({cs['convergence_rate']*100:.1f}%), "
          f"min SM (flight)={cs['min_SM_flight_envelope_pct']:.2f}%, min SM (all)={cs['min_SM_all_points_pct']:.2f}%")
    for name, c in doc["corner_cases"].items():
        print(f"  {name:30s}: ok={c['converged']} | N={c['N_mech_pct']:5.1f}% (Nc={c['N_corr_pct']:5.1f}%) | "
              f"PR={c['PR_c']:.2f} | mdot={c['mdot_air_kg_s']:.3f} | Pt3={c['Pt3_bar']:.2f} bar | "
              f"Tt3={c['Tt3_C']:5.1f} C | Tt4={c['Tt4_K']:6.1f} K | EGT={c['EGT_Tt5_C']:5.1f} C | "
              f"F={c['net_thrust_N']:6.1f} N | TSFC={c['tsfc_kg_N_h']:.4f} | NPR={c['NPR']:.2f} ({'CHK' if c['nozzle_choked'] else 'SUB'}) | "
              f"SM={c['SM_0D_pct']:.1f}% | RNI={c['inlet_RNI']:.2f}{'*' if c['rni_penalty_applied'] else ''}")
