"""Phase 4 & 5.1 Deterministic CFD / CHT / FEA / ROSS Contract Validator (CFD Forge Gatekeeper).

Implements the deterministic verification contract architecture recommended by:
  - CFD Forge (#060 p.3): LLMs falsely accepted 12/13 CFD faults -> ALL Pass/Fail decisions
    MUST be evaluated by deterministic Python scripts reading configs/solver_contracts.yaml.
  - ChatCFD (#055 p.1): Physical fidelity only 68.12% without deterministic mass/y+/grid guards.

Performs TWO strictly separated audits:
  1. TEMPLATE_INTEGRITY_AUDIT (runs now on Windows): Verifies all Phase 4-5.1 turnkey templates
     match locked Phase 1-3 boundary conditions, speeds, gas properties, and material locks
     (specifically blocking IN718 on the turbine rotor!).
  2. SOLVER_OUTPUT_GATE_AUDIT (runs automatically once WSL2 solvers write outputs):
     Checks actual SU2 / OpenFOAM / CalculiX / ROSS outputs against configs/solver_contracts.yaml.
     STRICT HONESTY: If actual 3D solver outputs do not yet exist, gates G4.1-G4.4 and G5.1
     MUST report `PENDING_3D_SOLVE` (NEVER `PASS`).

Generates:
  - cfd/solver_contract_status.json
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Dict, List

import yaml


def _extract_float(text: str, pattern: str) -> float | None:
    m = re.search(pattern, text)
    return float(m.group(1)) if m else None


def validate_templates_and_gates(root: Path = Path(".")) -> Dict[str, object]:
    contracts = yaml.safe_load((root / "configs" / "solver_contracts.yaml").read_text(encoding="utf-8"))
    dp = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))["nominal_design_point"]
    comp = json.loads((root / "aero1d" / "compressor_1d.json").read_text(encoding="utf-8"))["selected_baseline"]

    omega_ref = float(comp["aerodynamics"]["omega_rad_s"])
    pt2_ref = float(dp["stations"]["2"]["P_t_Pa"])
    pt4_ref = float(dp["stations"]["4"]["P_t_Pa"])
    tt4_ref = float(dp["stations"]["4"]["T_t_K"])

    # -------------------------------------------------------------------------
    # 1. Template Integrity Audit (Zero Drift + Material Locks + Monitors)
    # -------------------------------------------------------------------------
    template_checks: Dict[str, Dict[str, object]] = {}

    p_su2_c = root / "cfd" / "su2" / "compressor_rans.cfg"
    if p_su2_c.exists():
        txt = p_su2_c.read_text(encoding="utf-8")
        w_cfg = _extract_float(txt, r"ROTATION_RATE=\s*0\.0\s+0\.0\s+([0-9.]+)")
        pt2_cfg = _extract_float(txt, r"TOTAL_CONDITIONS_PT,\s*([0-9.]+)")
        ok = (
            w_cfg is not None and abs(w_cfg - omega_ref) / omega_ref < 1e-3
            and pt2_cfg is not None and abs(pt2_cfg - pt2_ref) / pt2_ref < 1e-3
            and "KIND_TURB_MODEL= SST" in txt
            and "DUAL_TIME_STEPPING" in txt
            and "MASSFLOW" in txt
        )
        template_checks["SU2_Step4_1_Compressor"] = {
            "exists": True, "omega_match": w_cfg, "Pt2_match_Pa": pt2_cfg, "status": "TEMPLATE_READY" if ok else "TEMPLATE_DRIFT"
        }
    else:
        template_checks["SU2_Step4_1_Compressor"] = {"exists": False, "status": "MISSING"}

    p_su2_t = root / "cfd" / "su2" / "turbine_rans.cfg"
    if p_su2_t.exists():
        txt = p_su2_t.read_text(encoding="utf-8")
        pt4_cfg = _extract_float(txt, r"TOTAL_CONDITIONS_PT,\s*([0-9.]+)")
        tt4_cfg = _extract_float(txt, r"TOTAL_CONDITIONS_PT,\s*[0-9.]+,\s*([0-9.]+)")
        ok = (
            pt4_cfg is not None and abs(pt4_cfg - pt4_ref) / pt4_ref < 1e-3
            and tt4_cfg is not None and abs(tt4_cfg - tt4_ref) / tt4_ref < 1e-3
            and "TURBOMACHINERY_KIND= AXIAL" in txt
        )
        template_checks["SU2_Step4_3_Turbine"] = {
            "exists": True, "Pt4_match_Pa": pt4_cfg, "Tt4_match_K": tt4_cfg, "status": "TEMPLATE_READY" if ok else "TEMPLATE_DRIFT"
        }
    else:
        template_checks["SU2_Step4_3_Turbine"] = {"exists": False, "status": "MISSING"}

    p_of_comb = root / "cfd" / "openfoam" / "combustor_reacting" / "system" / "controlDict"
    if p_of_comb.exists():
        txt = p_of_comb.read_text(encoding="utf-8")
        ok = "reactingFoam" in txt and "yPlus" in txt and "outletPatternFactor" in txt and "inletMassFlow" in txt
        template_checks["OpenFOAM_Step4_2_Combustor"] = {"exists": True, "status": "TEMPLATE_READY" if ok else "TEMPLATE_INCOMPLETE"}
    else:
        template_checks["OpenFOAM_Step4_2_Combustor"] = {"exists": False, "status": "MISSING"}

    p_of_noz = root / "cfd" / "openfoam" / "nozzle_and_sduct" / "system" / "controlDict"
    if p_of_noz.exists():
        txt = p_of_noz.read_text(encoding="utf-8")
        ok = "rhoSimpleFoam" in txt and "yPlus" in txt and "nozzleThrustForce" in txt and "Wellborn" in txt
        template_checks["OpenFOAM_Step5_1_Nozzle_SDuct"] = {"exists": True, "status": "TEMPLATE_READY" if ok else "TEMPLATE_INCOMPLETE"}
    else:
        template_checks["OpenFOAM_Step5_1_Nozzle_SDuct"] = {"exists": False, "status": "MISSING"}

    p_ccx_imp = root / "fea" / "calculix" / "impeller_cyclic.inp"
    p_ccx_turb = root / "fea" / "calculix" / "turbine_rotor_cyclic.inp"
    if p_ccx_imp.exists() and p_ccx_turb.exists():
        ti_txt = p_ccx_imp.read_text(encoding="utf-8")
        tu_txt = p_ccx_turb.read_text(encoding="utf-8")
        # Enforce strict material safety lock: turbine rotor .inp MUST NOT assign IN718 material!
        in718_assigned = bool(re.search(r"\*MATERIAL,\s*NAME=.*718", tu_txt, re.IGNORECASE))
        ok = (
            "*CYCLIC SYMMETRY MODEL, N=10" in ti_txt
            and "TI6AL4V" in ti_txt
            and "*FREQUENCY" in ti_txt
            and "*CYCLIC SYMMETRY MODEL, N=31" in tu_txt
            and "IN713C" in tu_txt
            and not in718_assigned
            and "*FREQUENCY" in tu_txt
        )
        template_checks["CalculiX_Step4_4_Cyclic_FEA"] = {
            "exists": True,
            "in718_prohibition_verified": not in718_assigned,
            "status": "TEMPLATE_READY" if ok else "TEMPLATE_VIOLATION",
        }
    else:
        template_checks["CalculiX_Step4_4_Cyclic_FEA"] = {"exists": False, "status": "MISSING"}

    p_ross = root / "fea" / "ross" / "run_je180_ross.py"
    p_wsl = root / "scripts" / "setup_wsl2_stack.sh"
    template_checks["ROSS_Step4_5_Script"] = {"exists": p_ross.exists(), "status": "TEMPLATE_READY" if p_ross.exists() else "MISSING"}
    template_checks["WSL2_Setup_Script"] = {"exists": p_wsl.exists(), "status": "TEMPLATE_READY" if p_wsl.exists() else "MISSING"}

    all_templates_ready = all(v["status"] == "TEMPLATE_READY" for v in template_checks.values())

    # -------------------------------------------------------------------------
    # 2. Live 3D Solver Output Gate Audit (Strict Honesty: PENDING_3D_SOLVE if absent!)
    # -------------------------------------------------------------------------
    g41_cfg = contracts["gates"]["G4_1_compressor_cfd"]
    g44_cfg = contracts["gates"]["G4_4_structural_fea"]

    def _audit_g41() -> Dict[str, object]:
        p = root / "cfd" / "compressor_map.csv"
        if not p.exists():
            return {"status": "PENDING_3D_SOLVE", "expected_artifact": "cfd/compressor_map.csv (SU2 RANS+URANS on WSL2)"}
        rows = list(csv.DictReader(p.open(encoding="utf-8")))
        des = [r for r in rows if abs(float(r.get("N_pct", 0)) - 100.0) < 0.5]
        if not des:
            return {"status": "FAIL", "reason": "No 100% N speedline found"}
        best = max(des, key=lambda r: float(r.get("eta_is_tt", 0)))
        checks = {
            "y_plus_ok": float(best.get("y_plus_max", 99)) <= float(g41_cfg["y_plus_max"]),
            "mass_bal_ok": float(best.get("mass_balance_err_pct", 99)) <= float(g41_cfg["mass_balance_err_max_pct"]),
            "PR_ok": float(best.get("PR_tt", 0)) >= float(g41_cfg["PR_tt_min"]),
            "eta_ok": float(best.get("eta_is_tt", 0)) >= float(g41_cfg["eta_is_tt_min"]),
            "SM_cfd_ok": float(best.get("SM_cfd_pct", 0)) >= float(g41_cfg["SM_cfd_min_pct"]),
            "M_exit_ok": float(best.get("M_exit", 99)) <= float(g41_cfg["M_exit_max"]),
            "alpha_exit_ok": float(best.get("alpha_exit_deg", 99)) <= float(g41_cfg["alpha_exit_max_deg"]),
        }
        return {"status": "PASS" if all(checks.values()) else "FAIL", "checks": checks}

    def _audit_json_gate(rel_path: str, expected_desc: str, required_true_keys: List[str]) -> Dict[str, object]:
        p = root / rel_path
        if not p.exists():
            return {"status": "PENDING_3D_SOLVE", "expected_artifact": f"{rel_path} ({expected_desc})"}
        data = json.loads(p.read_text(encoding="utf-8"))
        checks = {k: bool(data.get(k, False)) for k in required_true_keys}
        return {"status": "PASS" if all(checks.values()) else "FAIL", "checks": checks}

    live_3d_gates = {
        "G3_1_step_brep_check": _audit_json_gate(
            "cad/step/step_brep_check.json", "CadQuery OpenCascade STEP BRepCheck on Colab/Cloud",
            ["all_brep_valid"],
        ),
        "G4_1_compressor_3d_cfd": _audit_g41(),
        "G4_2_combustor_3d_reacting_cfd": _audit_json_gate(
            "cfd/combustor_report.json", "OpenFOAM reactingFoam + P1 on Cloud VM",
            ["mass_energy_balance_pass", "dP_le_6pct", "eta_b_ge_96pct", "pattern_factor_le_035", "zero_flashback", "lbo_corners_stable"],
        ),
        "G4_3_turbine_3d_cfd_cht": _audit_json_gate(
            "cfd/turbine_cht_report.json", "SU2 + OpenFOAM chtMultiRegionFoam on Cloud VM",
            ["ngv_flow_match_lt_1pct", "shaft_power_positive_all_corners", "eta_t_hot_ge_083", "rear_bearing_temp_lt_200C"],
        ),
        "G4_4_3d_fea_campbell_creep": _audit_json_gate(
            "fea/structural_signoff.json", "CalculiX 3D cyclic FEA + P0 LMP creep on Colab/Cloud",
            ["burst_ratio_ge_1_20", "goodman_hcf_ge_68_95_MPa", "campbell_eo_margin_ge_15pct", "creep_lmp_ge_15h", "zero_rub_107pct"],
        ),
        "G4_5_ross_timoshenko": _audit_json_gate(
            "fea/rotor_campbell_ross.json", "Python ROSS Timoshenko on Colab/Cloud",
            ["bending_margin_ge_20pct", "rigid_margin_ge_20pct", "log_dec_gt_0_1", "iso1940_g25_pp_le_15um", "gate_G4_5_pass"],
        ),
        "G5_1_inlet_nozzle_3d_cfd": _audit_json_gate(
            "cfd/inlet_nozzle_report.json", "OpenFOAM Wellborn S-duct + Convergent Nozzle on Cloud VM",
            ["wellborn_benchmark_validated", "pi_d_pass", "nozzle_Cj_ge_096", "sls_thrust_in_670_890N"],
        ),
    }

    report = {
        "metadata": {
            "engine_code": "JE-180",
            "validator": "Deterministic Solver Contract Gatekeeper (CFD Forge #060 p.3)",
            "honesty_policy": "NEVER mark 3D CFD/FEA gates PASS from templates or 1D models; keep PENDING_3D_SOLVE until WSL2 solver outputs pass.",
        },
        "template_integrity_audit": {
            "all_templates_ready": all_templates_ready,
            "details": template_checks,
        },
        "live_3d_solver_gates": live_3d_gates,
        "pending_3d_gate_count": sum(1 for v in live_3d_gates.values() if v["status"] == "PENDING_3D_SOLVE"),
        "passed_3d_gate_count": sum(1 for v in live_3d_gates.values() if v["status"] == "PASS"),
    }

    out_path = root / "cfd" / "solver_contract_status.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = validate_templates_and_gates()
    print("=== JE-180 Phase 4 & 5.1 Deterministic Solver Contract Audit ===")
    print(f"  Turnkey WSL2 Templates Ready: {rep['template_integrity_audit']['all_templates_ready']}")
    for k, v in rep["template_integrity_audit"]["details"].items():
        print(f"    {k:32s}: {v['status']}")
    print(f"  Live 3D Solver Gates (PASSED={rep['passed_3d_gate_count']}, PENDING_3D_SOLVE={rep['pending_3d_gate_count']}):")
    for gk, gv in rep["live_3d_solver_gates"].items():
        print(f"    {gk:32s}: {gv['status']}")
