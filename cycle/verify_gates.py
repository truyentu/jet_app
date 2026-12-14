"""Deterministic Verification Gate Evaluator for Phase 1 (Gates G1.1 & G1.2).

Enforces the AI Governance Contract in configs/solver_contracts.yaml (#060 p.3):
ALL Pass/Fail gate verdicts are computed strictly by deterministic numerical checks
on generated Phase 1 artifacts, never by LLM narration.

Writes: cycle/gate_g1_report.json
Exit code: 0 if ALL gates pass, 1 otherwise.
"""

from __future__ import annotations

import csv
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


def evaluate_gates(root: Path = Path(".")) -> Dict[str, object]:
    contracts = yaml.safe_load((root / "configs" / "solver_contracts.yaml").read_text(encoding="utf-8"))
    g11_cfg = contracts["gates"]["G1_1_on_design_0d"]
    g12_cfg = contracts["gates"]["G1_2_off_design_envelope"]

    dp_doc = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))
    val_doc = json.loads((root / "cycle" / "validation_report.json").read_text(encoding="utf-8"))
    corner_doc = json.loads((root / "cycle" / "corner_loads.json").read_text(encoding="utf-8"))
    with (root / "cycle" / "flight_envelope.csv").open(encoding="utf-8") as fh:
        env_rows = list(csv.DictReader(fh))

    dp = dp_doc["nominal_design_point"]
    sens_074 = next(s for s in dp_doc["sensitivity_compressor_eff"] if abs(s["compressor_eff"] - 0.74) < 1e-6)
    bm = val_doc["benchmarks"]

    # ---------------- Gate G1.1 checks ----------------
    g11_checks: List[Dict[str, object]] = []
    g11_checks.append(_check(
        "shaft_work_balance_rel_err",
        dp["shaft_balance_rel_err"] < g11_cfg["shaft_work_balance_rel_err_max"],
        dp["shaft_balance_rel_err"],
        f"< {g11_cfg['shaft_work_balance_rel_err_max']}",
        "Exact Wt*eta_m = Wc + P_elec (no #002 BWR bug)",
    ))
    g11_checks.append(_check(
        "mass_conservation_rel_err",
        dp["mass_balance_rel_err"] < g11_cfg["mass_conservation_rel_err_max"],
        dp["mass_balance_rel_err"],
        f"< {g11_cfg['mass_conservation_rel_err_max']}",
    ))
    g11_checks.append(_check(
        "je180_sls_thrust_in_range",
        g11_cfg["je180_sls_thrust_range_N"][0] <= dp["net_thrust_N"] <= g11_cfg["je180_sls_thrust_range_N"][1],
        dp["net_thrust_N"],
        g11_cfg["je180_sls_thrust_range_N"],
    ))
    g11_checks.append(_check(
        "je180_sls_egt_total_limit",
        dp["egt_Tt5_C"] <= g11_cfg["je180_sls_egt_max_C"],
        dp["egt_Tt5_C"],
        f"<= {g11_cfg['je180_sls_egt_max_C']} C",
        f"Total Tt5={dp['egt_Tt5_C']} C (static T9={dp['nozzle_static_T9_C']} C)",
    ))
    g11_checks.append(_check(
        "je180_degraded_eta_c_074_thrust",
        sens_074["net_thrust_N"] >= g11_cfg["je180_degraded_eta_c_074_thrust_min_N"],
        sens_074["net_thrust_N"],
        f">= {g11_cfg['je180_degraded_eta_c_074_thrust_min_N']} N",
        "Sensitivity to #040 p.11-12 compressor efficiency shortfall",
    ))

    # Validation checks against #040 & #004
    t1_sls = bm["nasa_table_i_sls"]["rel_error_pct"]
    t1_cr = bm["nasa_table_i_cruise"]["rel_error_pct"]
    t2_100 = bm["nasa_table_ii_hotfire"]["cases"]["100%_rated_hotfire"]["direct_station6_check"]
    t2_107 = bm["nasa_table_ii_hotfire"]["cases"]["107%_overspeed_hotfire"]["direct_station6_check"]
    jc = bm["jetcat_p80_hotfire"]["rel_error_pct"]

    g11_checks.append(_check(
        "nasa_#040_table1_sls_thrust_and_sfc_err",
        abs(t1_sls["net_thrust_N"]) <= g11_cfg["nasa_tm_x_3463_design_thrust_err_max_pct"]
        and abs(t1_sls["tsfc_lbm_lbf_h"]) <= g11_cfg["nasa_tm_x_3463_design_sfc_err_max_pct"],
        {"F_err_pct": t1_sls["net_thrust_N"], "SFC_err_pct": t1_sls["tsfc_lbm_lbf_h"]},
        f"<= +/-{g11_cfg['nasa_tm_x_3463_design_thrust_err_max_pct']}%",
        "Zero-tuning NASA #040 Table I SLS full-cycle match",
    ))
    g11_checks.append(_check(
        "nasa_#040_table1_cruise_thrust_and_sfc_err",
        abs(t1_cr["net_thrust_N"]) <= g11_cfg["nasa_tm_x_3463_design_thrust_err_max_pct"]
        and abs(t1_cr["tsfc_lbm_lbf_h"]) <= g11_cfg["nasa_tm_x_3463_design_sfc_err_max_pct"],
        {"F_err_pct": t1_cr["net_thrust_N"], "SFC_err_pct": t1_cr["tsfc_lbm_lbf_h"]},
        f"<= +/-{g11_cfg['nasa_tm_x_3463_design_thrust_err_max_pct']}%",
        "Zero-tuning NASA #040 Table I Cruise 6096 m M=0.8 match",
    ))
    g11_checks.append(_check(
        "nasa_#040_table2_hotfire_100pct_and_107pct_err",
        abs(t2_100["thrust_err_pct"]) <= g11_cfg["nasa_tm_x_3463_hotfire_thrust_err_max_pct"]
        and abs(t2_100["tsfc_err_pct"]) <= g11_cfg["nasa_tm_x_3463_hotfire_sfc_err_max_pct"]
        and abs(t2_107["thrust_err_pct"]) <= g11_cfg["nasa_tm_x_3463_hotfire_thrust_err_max_pct"]
        and abs(t2_107["tsfc_err_pct"]) <= g11_cfg["nasa_tm_x_3463_hotfire_sfc_err_max_pct"],
        {
            "100pct_F_err": t2_100["thrust_err_pct"],
            "100pct_TSFC_err": t2_100["tsfc_err_pct"],
            "107pct_F_err": t2_107["thrust_err_pct"],
            "107pct_TSFC_err": t2_107["tsfc_err_pct"],
        },
        f"<= +/-{g11_cfg['nasa_tm_x_3463_hotfire_thrust_err_max_pct']}%",
        "Direct Station-6 ENGINE HOT-FIRE match (#040 Table II p.20)",
    ))
    g11_checks.append(_check(
        "jetcat_p80_#004_hotfire_consistency_err",
        abs(jc["net_thrust_N"]) <= g11_cfg["jetcat_p80_hotfire_sfc_err_max_pct"]
        and abs(jc["tsfc_direct_kg_N_h"]) <= g11_cfg["jetcat_p80_hotfire_sfc_err_max_pct"],
        {"F_err_pct": jc["net_thrust_N"], "TSFC_direct_err_pct": jc["tsfc_direct_kg_N_h"]},
        f"<= +/-{g11_cfg['jetcat_p80_hotfire_sfc_err_max_pct']}%",
        "Micro-turbojet ENGINE HOT-FIRE consistency check (#004 Table 8)",
    ))

    # ---------------- Gate G1.2 checks ----------------
    g12_checks: List[Dict[str, object]] = []
    cs = corner_doc["metadata"]["convergence_summary"]
    cc = corner_doc["corner_cases"]

    g12_checks.append(_check(
        "envelope_convergence_100pct",
        cs["convergence_rate"] >= g12_cfg["convergence_rate_min"],
        f"{cs['converged_points']}/{cs['total_points']} ({cs['convergence_rate']*100:.1f}%)",
        f">= {g12_cfg['convergence_rate_min']*100:.1f}%",
    ))
    g12_checks.append(_check(
        "sl_m08_dash_confirms_ti64_compressor",
        cc["CP4_SL_M08_Hot_Dash_100pct"]["Tt3_C"] > g12_cfg["sl_m08_requires_ti64_Tt3_threshold_C"],
        {
            "Tt3_100pct_C": cc["CP4_SL_M08_Hot_Dash_100pct"]["Tt3_C"],
            "Tt3_FADEC1200K_C": cc["CP4b_SL_M08_FADEC_1200K"]["Tt3_C"],
            "Pt3_bar": cc["CP4_SL_M08_Hot_Dash_100pct"]["Pt3_bar"],
            "mdot_kg_s": cc["CP4_SL_M08_Hot_Dash_100pct"]["mdot_air_kg_s"],
        },
        f"Tt3 > {g12_cfg['sl_m08_requires_ti64_Tt3_threshold_C']} C",
        "Confirms Decision D1 (Ti-6Al-4V compressor required)",
    ))

    flight_100 = [r for r in env_rows if r["sweep_type"] == "flight_envelope_100pct"]
    all_flight_choked = all(r["nozzle_choked"] == "True" for r in flight_100)
    idle_unchoked = not cc["CP7_SLS_Idle_50pct_Unchoked"]["nozzle_choked"]
    g12_checks.append(_check(
        "choked_full_power_vs_unchoked_idle",
        all_flight_choked and idle_unchoked,
        {"all_20_flight_pts_choked": all_flight_choked, "idle_50pct_unchoked": idle_unchoked, "idle_NPR": cc["CP7_SLS_Idle_50pct_Unchoked"]["NPR"]},
        "Full-power choked AND idle unchoked",
    ))

    g12_checks.append(_check(
        "surge_margin_0d_min",
        cs["min_SM_all_points_pct"] >= g12_cfg["surge_margin_0d_min_pct"],
        cs["min_SM_all_points_pct"],
        f">= {g12_cfg['surge_margin_0d_min_pct']}%",
    ))

    rni_low_pts = [r for r in flight_100 if float(r["inlet_RNI"]) < g12_cfg["rni_reynolds_threshold"]]
    rni_pen_ok = len(rni_low_pts) > 0 and all(r["rni_penalty_applied"] == "True" for r in rni_low_pts)
    g12_checks.append(_check(
        "rni_low_reynolds_penalty_active",
        rni_pen_ok,
        {"low_rni_points_count": len(rni_low_pts), "min_RNI": min(float(r["inlet_RNI"]) for r in flight_100)},
        f"Applied whenever RNI < {g12_cfg['rni_reynolds_threshold']}",
        "Per NASA #040 p.16-17",
    ))

    g11_pass = all(c["passed"] for c in g11_checks)
    g12_pass = all(c["passed"] for c in g12_checks)
    report = {
        "overall_status": "PASS" if (g11_pass and g12_pass) else "FAIL",
        "G1_1_status": "PASS" if g11_pass else "FAIL",
        "G1_2_status": "PASS" if g12_pass else "FAIL",
        "G1_1_checks": g11_checks,
        "G1_2_checks": g12_checks,
    }
    out_path = root / "cycle" / "gate_g1_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = evaluate_gates()
    print(f"=== PHASE 1 DETERMINISTIC GATE VERDICT: {rep['overall_status']} ===")
    print(f"  Gate G1.1 (0D On-Design & Validation): {rep['G1_1_status']}")
    for c in rep["G1_1_checks"]:
        print(f"    [{'PASS' if c['passed'] else 'FAIL'}] {c['check']}: {c['value']} (req: {c['threshold']})")
    print(f"  Gate G1.2 (0D Off-Design Envelope):    {rep['G1_2_status']}")
    for c in rep["G1_2_checks"]:
        print(f"    [{'PASS' if c['passed'] else 'FAIL'}] {c['check']}: {c['value']} (req: {c['threshold']})")
    sys.exit(0 if rep["overall_status"] == "PASS" else 1)
