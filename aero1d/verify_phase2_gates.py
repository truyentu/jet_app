"""Deterministic Verification Gate Evaluator for Phase 2 (Gates G2.1, G2.2, G2.3, G2.4).

Reads configs/solver_contracts.yaml and verifies all Phase 2 deliverables and
cross-subsystem coupling loops (Loop L1 bleed match, Loop L2 N/AnN2/dmN match,
Loop L3 combustor length vs shaft critical-speed margin).

Writes: aero1d/gate_g2_report.json
Exit code: 0 if ALL four gates PASS, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

import yaml


def _check(name: str, passed: bool, value: object, threshold: object, detail: str = "") -> Dict[str, object]:
    return {
        "check": name,
        "passed": bool(passed),
        "value": value,
        "threshold": threshold,
        "detail": detail,
    }


def evaluate_phase2_gates(root: Path = Path(".")) -> Dict[str, object]:
    contracts = yaml.safe_load((root / "configs" / "solver_contracts.yaml").read_text(encoding="utf-8"))
    g21_cfg = contracts["gates"]["G2_1_compressor_1d"]
    g22_cfg = contracts["gates"]["G2_2_combustor_1d"]
    g23_cfg = contracts["gates"]["G2_3_turbine_1d"]
    g24_cfg = contracts["gates"]["G2_4_rotor_bearings"]

    comp_doc = json.loads((root / "aero1d" / "compressor_1d.json").read_text(encoding="utf-8"))
    comb_doc = json.loads((root / "aero1d" / "combustor_1d.json").read_text(encoding="utf-8"))
    turb_doc = json.loads((root / "aero1d" / "turbine_1d.json").read_text(encoding="utf-8"))
    axial_doc = json.loads((root / "mech" / "axial_thrust_balance.json").read_text(encoding="utf-8"))
    sec_doc = json.loads((root / "mech" / "secondary_air_budget.json").read_text(encoding="utf-8"))
    modes_doc = json.loads((root / "mech" / "prelim_rotor_modes.json").read_text(encoding="utf-8"))
    svg_exists = (root / "mech" / "engine_layout_2d.svg").exists()

    # ---------------- Gate G2.1: Compressor + Crossover Diffuser ----------------
    cg = comp_doc["selected_baseline"]["geometry"]
    ca = comp_doc["selected_baseline"]["aerodynamics"]
    g21_checks: List[Dict[str, object]] = [
        _check("D2_in_range", g21_cfg["D2_range_m"][0] <= cg["D2_mm"] / 1000.0 <= g21_cfg["D2_range_m"][1], cg["D2_mm"], [x * 1000 for x in g21_cfg["D2_range_m"]]),
        _check("N_rpm_in_range", g21_cfg["N_range_rpm"][0] <= ca["N_rpm"] <= g21_cfg["N_range_rpm"][1], ca["N_rpm"], g21_cfg["N_range_rpm"]),
        _check("Ns_in_balje_band", g21_cfg["Ns_range"][0] <= ca["Ns_dimensionless"] <= g21_cfg["Ns_range"][1], ca["Ns_dimensionless"], g21_cfg["Ns_range"]),
        _check("M1_rel_tip_bound", ca["M1_rel_tip"] <= g21_cfg["M1_rel_tip_max"], ca["M1_rel_tip"], f"<= {g21_cfg['M1_rel_tip_max']}"),
        _check("M2_abs_bound", ca["M2_abs"] <= g21_cfg["M2_max"], ca["M2_abs"], f"<= {g21_cfg['M2_max']} (#010 p.3)"),
        _check("Dmax_over_D2_fit", cg["Dmax_over_D2"] <= g21_cfg["Dmax_over_D2_max"], cg["Dmax_over_D2"], f"<= {g21_cfg['Dmax_over_D2_max']}"),
        _check("aungier_diffuser_loading_L", ca["aungier_loading_L"] <= g21_cfg["aungier_loading_L_max"], ca["aungier_loading_L"], f"<= {g21_cfg['aungier_loading_L_max']} (#012 p.11)"),
        _check("b2_blade_height_min", cg["b2_mm"] / 1000.0 >= g21_cfg["b2_min_m"], cg["b2_mm"], f">= {g21_cfg['b2_min_m']*1000} mm"),
    ]

    # ---------------- Gate G2.2: Annular Combustor ----------------
    ba = comb_doc["aerothermodynamics_sls"]
    g22_checks: List[Dict[str, object]] = [
        _check("U_ref_upper_bound", ba["U_ref_m_s"] <= g22_cfg["U_ref_max_m_s"], ba["U_ref_m_s"], f"<= {g22_cfg['U_ref_max_m_s']} m/s"),
        _check("M_ref_upper_bound", ba["M_ref"] <= g22_cfg["M_ref_max"], ba["M_ref"], f"<= {g22_cfg['M_ref_max']}"),
        _check("tau_res_hot_min", ba["tau_res_hot_ms"] >= g22_cfg["residence_time_min_ms"], ba["tau_res_hot_ms"], f">= {g22_cfg['residence_time_min_ms']} ms"),
        _check("dPb_over_Pt3_max", ba["dP_total_over_Pt3"] <= g22_cfg["dPb_over_Pt3_max"], ba["dP_total_over_Pt3"], f"<= {g22_cfg['dPb_over_Pt3_max']}"),
        _check("air_split_exact_100pct", abs(comb_doc["air_split_100pct"]["sum_pct"] - 100.0) < 1e-6, comb_doc["air_split_100pct"]["sum_pct"], "== 100.0% (no #015 140% bug)"),
        _check("phi_primary_zone_band", 0.90 <= ba["phi_primary_zone"] <= 1.10, ba["phi_primary_zone"], "[0.90, 1.10]"),
        _check("idle_far_above_0014_blowout", comb_doc["corner_point_checks"]["CP7_SLS_Idle_50pct_Unchoked"]["far_combustor"] >= g22_cfg["idle_blowout_far_warning"], comb_doc["corner_point_checks"]["CP7_SLS_Idle_50pct_Unchoked"]["far_combustor"], f">= {g22_cfg['idle_blowout_far_warning']} (#013 p.18)"),
    ]

    # ---------------- Gate G2.3: Turbine Axial Selection & AnN2 ----------------
    ta = turb_doc["selected_axial_turbine"]["aerodynamics"]
    tg = turb_doc["selected_axial_turbine"]["geometry"]
    tm = turb_doc["selected_axial_turbine"]["mechanics_and_stress"]
    g23_checks: List[Dict[str, object]] = [
        _check("decision_D3_locked", turb_doc["metadata"]["decision_D3_verdict"] == "SELECT_AXIAL_1STAGE", turb_doc["metadata"]["decision_D3_verdict"], "SELECT_AXIAL_1STAGE"),
        _check("loop_L2_speed_match", abs(ta["N_rpm"] - ca["N_rpm"]) < 0.5, {"turb_N": ta["N_rpm"], "comp_N": ca["N_rpm"]}, "Exact match"),
        _check("psi_t_loading_max", ta["work_coeff_psi_t"] <= g23_cfg["psi_t_max"], ta["work_coeff_psi_t"], f"<= {g23_cfg['psi_t_max']}"),
        _check("R_hub_positive_margin", ta["R_hub_free_vortex"] > g23_cfg["R_hub_min"], ta["R_hub_free_vortex"], f"> {g23_cfg['R_hub_min']}"),
        _check("abs_alpha5_exit_swirl", abs(ta["alpha5_exit_swirl_deg"]) <= g23_cfg["abs_alpha5_max_deg"], ta["alpha5_exit_swirl_deg"], f"|alpha5| <= {g23_cfg['abs_alpha5_max_deg']} deg"),
        _check("AnN2_centrifugal_limit", float(tm["AnN2_in2_rpm2"]) <= float(g23_cfg["AnN2_max_in2_rpm2"]), float(tm["AnN2_in2_rpm2"]), f"<= {float(g23_cfg['AnN2_max_in2_rpm2']):.2e} in2*rpm2"),
        _check("in718_rotor_prohibited", tm["in718_rotor_allowed"] is False, tm["in718_rotor_allowed"], "False (hard material safety lock)"),
        _check("ngv_throat_tolerance_spec", tg["ngv_throat_tolerance_pct"] <= g23_cfg["ngv_throat_tol_pct"], tg["ngv_throat_tolerance_pct"], f"<= +/-{g23_cfg['ngv_throat_tol_pct']}% (#018 p.3)"),
    ]

    # ---------------- Gate G2.4: Rotor, Bearings, Axial Thrust & Layout ----------------
    b = axial_doc["bearing_spec"]
    rm = modes_doc["rotordynamics_1d_fem"]
    g24_checks: List[Dict[str, object]] = [
        _check("bearing_dmN_design_and_107pct", float(b["dmN_overspeed_107pct_mm_rpm"]) <= float(g24_cfg["dmN_max_mm_rpm"]), {"des": b["dmN_design_mm_rpm"], "107pct": b["dmN_overspeed_107pct_mm_rpm"]}, f"<= {float(g24_cfg['dmN_max_mm_rpm']):.2e} mm*rpm"),
        _check("axial_thrust_unidirectional", axial_doc["unidirectional_all_corners"] is True, axial_doc["unidirectional_all_corners"], "True across all 4 corner points"),
        _check("bearing_L10_life_min", min(b["L10_SLS_hours"], b["L10_SL_M08_dash_hours"]) >= g24_cfg["bearing_l10_min_h"], {"SLS_h": b["L10_SLS_hours"], "Dash_h": b["L10_SL_M08_dash_hours"]}, f">= {g24_cfg['bearing_l10_min_h']} h"),
        _check("critical_speed_margin_below_70pct", rm["margin_rigid_below_70pct_N_pct"] >= g24_cfg["critical_speed_margin_min_pct"], rm["margin_rigid_below_70pct_N_pct"], f">= {g24_cfg['critical_speed_margin_min_pct']}%"),
        _check("critical_speed_margin_above_107pct_conservative", rm["margin_bending_above_107pct_N_pct"] >= g24_cfg["critical_speed_margin_min_pct"], rm["margin_bending_above_107pct_N_pct"], f">= {g24_cfg['critical_speed_margin_min_pct']}%"),
        _check("rear_bearing_temp_target", sec_doc["lubrication_system"]["estimated_rear_bearing_temp_C"] < g24_cfg["rear_bearing_temp_max_C"], sec_doc["lubrication_system"]["estimated_rear_bearing_temp_C"], f"< {g24_cfg['rear_bearing_temp_max_C']} C"),
        _check("loop_L1_secondary_bleed_match", sec_doc["phase1_cycle_bleed_match_err_pct"] == 0.0, sec_doc["total_bleed_pct_of_mdot_air"], "== 2.5% Phase 1 bleed"),
        _check("envelope_OD_and_2D_svg", modes_doc["outer_diameter_mm"] <= 220.0 and svg_exists, {"OD_mm": modes_doc["outer_diameter_mm"], "L_mm": modes_doc["total_engine_length_mm"], "svg": svg_exists}, "OD <= 220 mm & SVG generated"),
    ]

    s21 = all(c["passed"] for c in g21_checks)
    s22 = all(c["passed"] for c in g22_checks)
    s23 = all(c["passed"] for c in g23_checks)
    s24 = all(c["passed"] for c in g24_checks)
    overall = s21 and s22 and s23 and s24

    report = {
        "overall_status": "PASS" if overall else "FAIL",
        "G2_1_status": "PASS" if s21 else "FAIL",
        "G2_2_status": "PASS" if s22 else "FAIL",
        "G2_3_status": "PASS" if s23 else "FAIL",
        "G2_4_status": "PASS" if s24 else "FAIL",
        "G2_1_checks": g21_checks,
        "G2_2_checks": g22_checks,
        "G2_3_checks": g23_checks,
        "G2_4_checks": g24_checks,
    }
    (root / "aero1d" / "gate_g2_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = evaluate_phase2_gates()
    print(f"=== PHASE 2 DETERMINISTIC GATE VERDICT: {rep['overall_status']} ===")
    for gk, label in (
        ("G2_1", "Gate G2.1 (Mixed-Flow Compressor + Crossover Diffuser)"),
        ("G2_2", "Gate G2.2 (Annular Combustor + Fuel Injection)"),
        ("G2_3", "Gate G2.3 (1-Stage Axial Turbine + AnN2 Stress)"),
        ("G2_4", "Gate G2.4 (Rotor, Bearings, Axial Thrust & Layout)"),
    ):
        print(f"  {label}: {rep[gk + '_status']}")
        for c in rep[gk + "_checks"]:
            print(f"    [{'PASS' if c['passed'] else 'FAIL'}] {c['check']}: {c['value']} (req: {c['threshold']})")
    sys.exit(0 if rep["overall_status"] == "PASS" else 1)
