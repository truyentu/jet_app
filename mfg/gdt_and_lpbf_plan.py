"""Phase 6 - Steps 6.1 & 6.2: Deterministic GD&T Stack-Up, Hybrid LPBF+CNC Process Plan & QA.

Grounded in verified PDFs:
  - NASA CR-2014-218114 (#007 p.75, 81): Blade ping-test modal calibration & forged Ti-6Al-4V ultrasonic NDT
  - NASA TN D-7625 (#018 p.3): NGV throat area <= +/-1.5% verified by cold-flow bench check
  - NASA TM-X-71782 (#038 p.6): Integral cast turbine + selective CNC finishing to control cost
  - Boretti 2026 (#045 p.9, 11): IN718 LPBF 60-120 J/mm^3 energy density, density > 99.5%, selective machining
  - MeltpoolNet (#081 p.36 Table A.10): Verified IN718 / IN738LC / Ti-6Al-4V thermophysical benchmark
  - AgentAM (#073 p.6): Geometric meltpool defect criteria (Keyhole D/W>1.25 from Scime & Beuth IN718,
    LoF D/t<1, Balling 2.35<L/W<3.7) — STRICTLY NOT extrapolating SS316L t=137 um polynomials!
  - LLM-ADAM (#079 p.6): 3-tier Extractor -> Deterministic Diff -> Judge pre-print build file verification

HONEST VERIFICATION BOUNDARY:
  - GD&T tolerance stack-ups (Worst-Case & 3-sigma RSS) are exact deterministic calculations.
  - Inherent-strain distortion numbers are analytical thin-shell thermal-shrinkage estimates;
    full 3D CalculiX inherent-strain FEA and physical IN718 coupon printing remain required before MRR Freeze.

Generates:
  - mfg/gdt_stackup_report.json
  - mfg/process_plan_lpbf_cnc.json
  - mfg/lpbf_process_window.json
  - mfg/distortion_report.json
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List

import yaml


def _eval_chain(name: str, nominal_mm: float, items: List[Dict[str, object]], target_note: str) -> Dict[str, object]:
    """Compute exact Worst-Case (WC) and 3-sigma Root-Sum-Square (RSS) tolerance stack-up."""
    wc_half = sum(abs(float(it["effective_tol_mm"])) for it in items)
    rss_half = math.sqrt(sum(float(it["effective_tol_mm"]) ** 2 for it in items))
    return {
        "chain_name": name,
        "nominal_mm": round(nominal_mm, 4),
        "worst_case_half_tol_mm": round(wc_half, 4),
        "rss_3sigma_half_tol_mm": round(rss_half, 4),
        "worst_case_range_mm": [round(nominal_mm - wc_half, 4), round(nominal_mm + wc_half, 4)],
        "rss_3sigma_range_mm": [round(nominal_mm - rss_half, 4), round(nominal_mm + rss_half, 4)],
        "target_criterion": target_note,
        "contributors": items,
    }


def run_phase_6_mfg(root: Path = Path(".")) -> Dict[str, object]:
    mat_cfg = yaml.safe_load((root / "configs" / "materials.yaml").read_text(encoding="utf-8"))
    comp = json.loads((root / "aero1d" / "compressor_1d.json").read_text(encoding="utf-8"))["selected_baseline"]
    turb = json.loads((root / "aero1d" / "turbine_1d.json").read_text(encoding="utf-8"))["selected_axial_turbine"]
    cnc_map = json.loads((root / "dfam" / "cnc_allowance_map.json").read_text(encoding="utf-8"))
    clear_doc = json.loads((root / "fea" / "cold_to_hot_clearance.json").read_text(encoding="utf-8"))
    struct_doc = json.loads((root / "fea" / "structural_prelim_report.json").read_text(encoding="utf-8"))

    cone_rad = math.radians(float(comp["geometry"]["cone_angle_deg"]))  # 70 deg
    cos_c = math.cos(cone_rad)
    sin_c = math.sin(cone_rad)

    # Dynamic half-peak-to-peak radial orbit from ISO 1940 G2.5 (fea/structural_prelim_report.json)
    orbit_op_rad_mm = 0.5 * float(struct_doc["rotordynamics_3d_mass_and_iso1940"]["max_operating_70_107pct_pp_G2_5_um"]) / 1000.0

    # =========================================================================
    # 1. Five Critical GD&T Tolerance Stack-Up Chains (Step 6.1)
    # =========================================================================
    c_comp_hot_sls = float(clear_doc["compressor_mixed_flow"]["operating_states"]["CP1_SLS_Steady_100pct"]["hot_exit_normal_clearance_mm"])
    c_comp_cold = float(clear_doc["compressor_mixed_flow"]["target_cold_build_exit_normal_clearance_mm"])

    chain1_items = [
        {"feature": "M1 CNC shroud profile contour (Datum A)", "raw_tol_mm": 0.030, "sensitivity": 1.0, "effective_tol_mm": 0.030},
        {"feature": "M1 front bearing bore concentricity to shroud", "raw_tol_mm": 0.015, "sensitivity": round(cos_c, 3), "effective_tol_mm": round(0.015 * cos_c, 4)},
        {"feature": "Front 7004C P4/ABEC-7 bearing radial runout", "raw_tol_mm": 0.004, "sensitivity": round(cos_c, 3), "effective_tol_mm": round(0.004 * cos_c, 4)},
        {"feature": "Front bearing axial shim & housing shoulder datum", "raw_tol_mm": 0.025, "sensitivity": round(sin_c, 3), "effective_tol_mm": round(0.025 * sin_c, 4)},
        {"feature": "Shaft front journal & impeller seat face runout (<=0.01 mm)", "raw_tol_mm": 0.010, "sensitivity": 1.0, "effective_tol_mm": 0.010},
        {"feature": "Ti-6Al-4V 5-axis CNC impeller blade tip profile", "raw_tol_mm": 0.025, "sensitivity": 1.0, "effective_tol_mm": 0.025},
        {"feature": "ISO 1940 G2.5 dynamic synchronous orbit (70-107% N)", "raw_tol_mm": round(orbit_op_rad_mm, 4), "sensitivity": round(cos_c, 3), "effective_tol_mm": round(orbit_op_rad_mm * cos_c, 4)},
    ]
    chain1 = _eval_chain(
        "C1_Compressor_Exit_Normal_Tip_Clearance_SLS_Hot",
        c_comp_hot_sls,
        chain1_items,
        "Zero-rub WC_min >= 0.12 mm AND WC_max <= 0.40 mm (Gate G6.1 coupling)",
    )
    chain1["cold_build_nominal_mm"] = c_comp_cold
    chain1["pass"] = bool(chain1["worst_case_range_mm"][0] >= 0.12 and chain1["worst_case_range_mm"][1] <= 0.40)

    c_ind_hot_sls = float(clear_doc["compressor_mixed_flow"]["operating_states"]["CP1_SLS_Steady_100pct"]["hot_inducer_radial_clearance_mm"])
    chain2_items = [
        {"feature": "M1 CNC inducer shroud bore diameter/2", "raw_tol_mm": 0.025, "sensitivity": 1.0, "effective_tol_mm": 0.025},
        {"feature": "M1 front bearing bore concentricity", "raw_tol_mm": 0.015, "sensitivity": 1.0, "effective_tol_mm": 0.015},
        {"feature": "Front 7004C P4 radial runout", "raw_tol_mm": 0.004, "sensitivity": 1.0, "effective_tol_mm": 0.004},
        {"feature": "Shaft journal runout (<=0.01 mm)", "raw_tol_mm": 0.010, "sensitivity": 1.0, "effective_tol_mm": 0.010},
        {"feature": "Ti-6Al-4V inducer blade tip OD/2", "raw_tol_mm": 0.020, "sensitivity": 1.0, "effective_tol_mm": 0.020},
    ]
    chain2 = _eval_chain(
        "C2_Compressor_Inducer_Radial_Tip_Clearance_SLS_Hot",
        c_ind_hot_sls,
        chain2_items,
        "Zero-rub WC_min >= 0.15 mm AND RSS_max <= 0.40 mm",
    )
    chain2["pass"] = bool(chain2["worst_case_range_mm"][0] >= 0.15 and chain2["rss_3sigma_range_mm"][1] <= 0.40)

    c_turb_hot_sls = float(clear_doc["turbine_axial_1stage_IN713C"]["operating_states"]["CP1_SLS_Steady_100pct"]["hot_radial_tip_clearance_mm"])
    c_turb_pinch = float(clear_doc["turbine_axial_1stage_IN713C"]["operating_states"]["Transient_Pinch_SnapAccel_HotBlade_CoolShroud"]["hot_radial_tip_clearance_mm"])
    chain3_items = [
        {"feature": "M3 CNC turbine shroud ring bore radius", "raw_tol_mm": 0.022, "sensitivity": 1.0, "effective_tol_mm": 0.022},
        {"feature": "M2-M3 spigot pilot coaxiality (H7/g6)", "raw_tol_mm": 0.018, "sensitivity": 1.0, "effective_tol_mm": 0.018},
        {"feature": "M2 rear bearing bore coaxiality to M2-M3 pilot", "raw_tol_mm": 0.015, "sensitivity": 1.0, "effective_tol_mm": 0.015},
        {"feature": "Rear 7004C P4 radial runout", "raw_tol_mm": 0.004, "sensitivity": 1.0, "effective_tol_mm": 0.004},
        {"feature": "Rear stub-shaft Hirth/pilot runout (<=0.01 mm)", "raw_tol_mm": 0.010, "sensitivity": 1.0, "effective_tol_mm": 0.010},
        {"feature": "Turbine blisk post-HIP CNC tip grind OD/2", "raw_tol_mm": 0.018, "sensitivity": 1.0, "effective_tol_mm": 0.018},
        {"feature": "ISO 1940 G2.5 dynamic synchronous orbit", "raw_tol_mm": round(orbit_op_rad_mm, 4), "sensitivity": 1.0, "effective_tol_mm": round(orbit_op_rad_mm, 4)},
    ]
    chain3 = _eval_chain(
        "C3_Turbine_Axial_Radial_Tip_Clearance_SLS_Hot",
        c_turb_hot_sls,
        chain3_items,
        "Zero-rub at Snap Pinch WC_min >= 0.10 mm AND SLS hot WC_max <= 0.40 mm",
    )
    chain3["cold_build_nominal_mm"] = float(clear_doc["turbine_axial_1stage_IN713C"]["target_cold_build_radial_clearance_mm"])
    chain3["snap_pinch_worst_case_min_mm"] = round(c_turb_pinch - chain3["worst_case_half_tol_mm"], 4)
    chain3["snap_pinch_rss_min_mm"] = round(c_turb_pinch - chain3["rss_3sigma_half_tol_mm"], 4)
    chain3["pass"] = bool(chain3["snap_pinch_worst_case_min_mm"] >= 0.10 and chain3["worst_case_range_mm"][1] <= 0.40)

    # Chain 4: NGV Geometric Throat Area (29.59 cm^2 +/- 1.5%, #018 p.3)
    A4_nom_cm2 = float(turb["geometry"]["ngv_throat_area_cm2"])  # 29.59 cm^2
    Z_ngv = int(turb["geometry"]["Z_ngv_vanes"])                 # 23
    h_ngv_mm = 0.5 * (float(turb["geometry"]["blade_height_h4_mm"]) + float(turb["geometry"]["blade_height_h5_mm"]))  # ~13.64 mm
    o_ngv_mm = (A4_nom_cm2 * 100.0) / (Z_ngv * h_ngv_mm)         # ~9.43 mm throat opening per passage

    # Compare As-Printed LPBF (+/-0.15 mm width, +/-0.12 mm height) vs CNC/AFM + Cold-Flow Calibrated (+/-0.06 mm, +/-0.05 mm)
    err_as_printed_pct = 100.0 * (0.15 / o_ngv_mm + 0.12 / h_ngv_mm)
    err_calibrated_wc_pct = 100.0 * (0.06 / o_ngv_mm + 0.05 / h_ngv_mm)
    err_calibrated_rss_pct = 100.0 * math.hypot(0.06 / o_ngv_mm, 0.05 / h_ngv_mm)
    chain4 = {
        "chain_name": "C4_NGV_Throat_Area_Tolerance_NASA_018",
        "nominal_throat_area_cm2": A4_nom_cm2,
        "Z_ngv_vanes": Z_ngv,
        "mean_passage_height_mm": round(h_ngv_mm, 2),
        "mean_throat_opening_o_mm": round(o_ngv_mm, 2),
        "as_printed_LPBF_wc_err_pct": round(err_as_printed_pct, 2),
        "as_printed_exceeds_1_5pct_proving_calibration_needed": bool(err_as_printed_pct > 1.5),
        "cnc_afm_calibrated_wc_err_pct": round(err_calibrated_wc_pct, 2),
        "cnc_afm_calibrated_rss_err_pct": round(err_calibrated_rss_pct, 2),
        "contract_tol_pct": 1.5,
        "pass": bool(err_calibrated_wc_pct <= 1.5),
    }

    # Chain 5: Central Tie-Bolt / Rotor Clamping Preload Retention (Cold -> Hot Soak)
    # M12 x 1.25 A286 / IN718 central tie-bolt (L_clamp = 240 mm, As = 92.1 mm^2, Sy_hot = 720 MPa)
    # Target assembly preload = 0.65 * Sy * As = 43.1 kN; check hot differential expansion loss
    L_clamp_mm = 240.0
    As_mm2 = 92.1
    E_bolt_MPa = 185000.0
    F_preload_cold_kN = 0.65 * 720.0 * As_mm2 / 1000.0  # 43.1 kN
    bolt_stretch_mm = (F_preload_cold_kN * 1000.0 * L_clamp_mm) / (As_mm2 * E_bolt_MPa)
    # Differential thermal expansion: bolt IN718 (13.2e-6 at 220 C) vs Ti impeller (56 mm, 9.0e-6 at 180 C) + 4340 drum (184 mm, 12.2e-6 at 200 C)
    dL_bolt_mm = L_clamp_mm * 13.2e-6 * 200.0
    dL_stack_mm = 56.0 * 9.0e-6 * 160.0 + 184.0 * 12.2e-6 * 180.0
    dL_loss_mm = max(0.0, dL_bolt_mm - dL_stack_mm)
    F_preload_hot_kN = F_preload_cold_kN * max(0.0, (bolt_stretch_mm - dL_loss_mm) / bolt_stretch_mm)
    # Required clamp force against max forward axial thrust (531 N) + torque slip (T_max = 45 N*m at r=18 mm, mu=0.15 -> 16.7 kN)
    F_req_min_kN = 18.0
    chain5 = {
        "chain_name": "C5_Rotor_TieBolt_Preload_Retention_Cold_to_Hot",
        "bolt_spec": "M12x1.25 IN718 / A286 High-Temp Tie-Bolt (L_clamp=240 mm, As=92.1 mm2)",
        "cold_preload_kN": round(F_preload_cold_kN, 2),
        "cold_elastic_stretch_mm": round(bolt_stretch_mm, 3),
        "hot_differential_relaxation_mm": round(dL_loss_mm, 3),
        "hot_retained_preload_kN": round(F_preload_hot_kN, 2),
        "preload_retention_pct": round(100.0 * F_preload_hot_kN / F_preload_cold_kN, 1),
        "min_required_clamp_kN": F_req_min_kN,
        "pass": bool(F_preload_hot_kN >= F_req_min_kN),
    }

    gdt_report = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 6 - Step 6.1 (Deterministic GD&T Tolerance Stack-Up Verification)",
            "verification_level": "EXACT_DETERMINISTIC_STACKUP",
            "evidence_refs": [
                "#018 p.3 (NGV throat <= +/-1.5% cold-flow verified)",
                "#007 p.75, 81 (ping-test modal calibration & Ti-6Al-4V ultrasonic NDT)",
                "#038 p.6 & #045 p.11 (selective CNC finishing of functional datums only)",
            ],
        },
        "chains": {
            "C1_compressor_exit_tip": chain1,
            "C2_compressor_inducer_tip": chain2,
            "C3_turbine_radial_tip": chain3,
            "C4_ngv_throat_area": chain4,
            "C5_rotor_tiebolt_preload": chain5,
        },
        "all_chains_pass": all(ch["pass"] for ch in (chain1, chain2, chain3, chain4, chain5)),
    }

    # =========================================================================
    # 2. Hybrid LPBF + CNC Process Plan (Step 6.1)
    # =========================================================================
    process_plan = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 6 - Step 6.1 (Hybrid LPBF + CNC Process Plan & QA Protocol)",
            "cost_strategy": "Machine only 8 locked functional datums (from dfam/cnc_allowance_map.json); keep casing barrels, combustor liners, vaporizers, and exhaust nozzle as-printed/deburred (#038 p.6, #045 p.11).",
        },
        "monoliths_lpbf_in718": {
            "parts": ["JE180-M1 (Front Shroud + 25 Crossover Vanes)", "JE180-M2 (Casing + Combustor + 12 Vaporizers + 23 NGV)", "JE180-M3 (Turbine Shroud + Convergent Nozzle)"],
            "operations": [
                {"op": "OP10", "process": "Pre-Print Build File Audit (LLM-ADAM 3-tier deterministic diff, #079 p.6)", "spec": "Verify +Z vertical orientation, 0.6-1.5 mm CNC stock on 8 datums, 0 internal supports, IN718 laser parameter set from qualified coupon window."},
                {"op": "OP20", "process": "LPBF Metal Printing (IN718, 30-40 um layer, Ar/N2 inert O2 < 100 ppm)", "spec": "VED = 60-120 J/mm^3 (#045 p.11), preheated plate 80-150 C, rotated 67 deg stripe scan, witness density & tensile coupons co-built on same plate."},
                {"op": "OP30", "process": "Depowdering & Stress Relief (ON BUILD PLATE)", "spec": "Vibration + dry-air purge of 12 vaporizers and diffuser passages; vacuum stress relief 1065 C +/- 15 C for 1.5 h prior to cutoff to prevent springback."},
                {"op": "OP40", "process": "Wire-EDM Base Cutoff & HIP + AMS 5664 Heat Treatment", "spec": "Wire-EDM separation from plate; HIP 1160 C / 100 MPa / 4 h (close internal pores & dissolve Laves phase); solution 1065 C + double age 718 C / 8 h -> 621 C / 8 h."},
                {"op": "OP50", "process": "Non-Destructive Inspection (CT / X-Ray + Borescope) & Mandatory Witness Metallography/Hot-Tensile (#100, #117)", "spec": "Confirm witness density > 99.5% (#045 p.11) PLUS SEM/OM metallography proving 0 continuous Laves/delta chains & 0 LoF clusters (density alone is insufficient per #100 p.10, 13), room-temp ASTM E8 + 650 C ASTM E21 hot tensile (YS>=780 MPa, El>=10%), 0 thermal cracks, 0 trapped powder."},
                {"op": "OP60", "process": "5-Axis CNC Finish Machining (8 Functional Datums + M1-M2 Thermal Break)", "spec": "Probe best-fit datum; finish turn/mill bearing bores (H6, Ra 0.8 um), M1-M2/M2-M3 spigot pilots (H7/g6) including >=2.0 mm circumferential thermal break relief groove (#087 p.6), impeller shroud contour (+/-0.03 mm), turbine shroud ring (+/-0.022 mm)."},
                {"op": "OP70", "process": "NGV Throat Calibration & Cold-Flow Acceptance Test (JE180-M2)", "spec": "Abrasive Flow Machining (AFM) / local touch-up to Ra <= 3.2 um; verify effective geometric throat A4 = 29.59 cm^2 +/- 1.5% on calibrated cold-air flow bench (#018 p.3)."},
                {"op": "OP80", "process": "Open-Atmosphere Jet-A Combustor Light-Off & Pattern-Factor Rig Check (JE180-M2, #108 p.12)", "spec": "Standalone atmospheric Jet-A ignition & steady burn check of the 12 plain smooth-bore vaporizers before full-engine hot-fire assembly (#108 p.12, #086 p.7)."},
            ],
        },
        "compressor_impeller_ti64": {
            "part": "JE180-R1 (Ti-6Al-4V Forged Mixed-Flow Impeller, 10+10 Splitter Blades)",
            "operations": [
                {"op": "OP10", "process": "Forged Billet Ultrasonic NDT (AMS 4928 STA)", "spec": "100% ultrasonic inspection of Ti-6Al-4V billet per #007 p.81 before cutting chips (zero subsurface alpha-case/voids)."},
                {"op": "OP20", "process": "5-Axis CNC Roughing + Intermediate Stress Relief", "spec": "Leave 0.8 mm semi-finish stock on blades; stress-relieve 540 C / 2 h vacuum to eliminate machining distortion."},
                {"op": "OP30", "process": "5-Axis CNC Finish Milling & Precision Bore/Face Grind", "spec": "Blade tip profile +/-0.025 mm, TE >= 0.70 mm, root fillet R = 1.5 mm (Kt <= 1.35, #007 p.79), bore H6 coaxial <= 0.008 mm, Ra <= 0.8 um."},
                {"op": "OP40", "process": "FPI + CMM + Blade Ping-Test Modal Calibration (#007 p.75)", "spec": "Fluorescent penetrant inspection (0 indications); tap-test / laser vibrometer ping-test all 10 main & 10 splitter blades to verify Campbell EO margin >= 15%."},
                {"op": "OP50", "process": "Component Dynamic Balance", "spec": "Two-plane balance to ISO 1940 G1.0 (e_per <= 0.149 um, U_imp <= 0.252 g*mm)."},
            ],
        },
        "turbine_blisk_superalloy": {
            "part": "JE180-R2 (1-Stage Axial Solid-Cob Blisk, Z=31 — IN718 STRICTLY PROHIBITED)",
            "approved_routes": [
                "Primary: Vacuum Investment Casting (IN713C or MAR-M247) + HIP (#038 p.6)",
                "Additive Alternative: LPBF (ABD-900AM or IN738LC) + HIP + Solution/Age (#045 p.9)",
            ],
            "operations": [
                {"op": "OP10", "process": "Casting or LPBF Fabrication + HIP + Heat Treatment", "spec": "Mandatory HIP cycle; zero-porosity witness bar verification."},
                {"op": "OP20", "process": "100% X-Ray / Micro-CT + FPI NDT", "spec": "Inspect solid center cob, blade roots (R=1.5 mm fillet), and thin TE (>= 0.65 mm)."},
                {"op": "OP30", "process": "CNC Finish Stub-Shaft Hirth/Pilot Interface & Blade Tip OD Grind", "spec": "Coaxial runout <= 0.010 mm, tip OD +/-0.036 mm (+/-0.018 mm radial), face flatness 0.010 mm."},
                {"op": "OP40", "process": "Blade Ping-Test Modal Verification (#007 p.75) + Dynamic Balance", "spec": "Verify 1F/1T/2F natural frequencies vs 23EO (NGV) & 12EO (vaporizer) excitation; balance to ISO 1940 G1.0 (U_turb <= 0.173 g*mm)."},
            ],
        },
        "final_rotor_assembly_qa": {
            "steps": [
                "Assemble hollow drum shaft (runout <= 0.01 mm) + Ti-6Al-4V impeller + 7004C/HQ1 Si3N4 bearings + solid-cob turbine blisk with M12x1.25 IN718 tie-bolt torqued to 43.1 kN preload (stretch verified via ultrasonic bolt gauge or micrometer: 0.607 +/- 0.020 mm).",
                "Full rotating group two-plane trim balance to ISO 1940 G1.0 (acceptance ceiling G2.5: operating orbit <= 0.71 um p-p << 15 um limit).",
                "Cold dry-build feeler/wax/optical tip clearance verification: Compressor exit = 0.38 +/- 0.05 mm, Inducer = 0.36 +/- 0.05 mm, Turbine radial = 0.37 +/- 0.05 mm.",
                "Cold spin motoring test (0 -> 20,000 rpm on BLDC starter) verifying smooth passage of rigid bounce/conical modes (~17k/20k rpm, peak < 7 um p-p) before first hot-fire.",
            ],
        },
    }

    # =========================================================================
    # 3. LPBF Process Window & Preliminary Inherent-Strain Distortion (Step 6.2)
    # =========================================================================
    lpbf_window = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 6 - Step 6.2 (IN718 LPBF Process Window & Pre-Print QA Spec)",
            "alloy": "Inconel 718 (static monoliths M1, M2, M3)",
            "evidence_refs": [
                "#045 p.11 (IN718 VED 60-120 J/mm^3 minimizes Laves phase, density > 99.5%)",
                "#081 p.36 Table A.10 (MeltpoolNet benchmark: IN718 rho=8190, cp=435, k=11.2, Tm=1673 K)",
                "#073 p.6 (Geometric criteria: Keyhole D/W>1.25 Scime & Beuth IN718, LoF D/t<1, Balling 2.35<L/W<3.7)",
                "#100 p.10, 13 (SEBM!=LPBF boundary; proves density >99.5% & same VED still suffers Laves/delta elongation drop 34%->7.6% -> SEM + hot tensile mandatory)",
                "#117 p.8, 23-24 (89-paper LPBF ML review incl. IN718: small-sample overfitting & non-transferability across LPBF machines)",
                "#118 p.1, 13 (MEX/FDM polymer!=LPBF metal; retain hard G-code write lock & shutdown guardrails)",
            ],
            "strict_extrapolation_warnings": [
                "DO NOT apply AgentAM (#073 p.6, 26) SS316L t=137 um polynomial (P,V) surrogates to IN718 at 30-40 um!",
                "DO NOT apply PPB-DT (#082 p.6, 32) IN625 coefficients without physical IN718 recalibration!",
                "DO NOT transfer SEBM (#100 p.3, 10: vacuum, 900 C bed, 50 um layer, room-temp as-built) process parameters to LPBF!",
                "DO NOT transfer MEX/FDM polymer monitoring/control (#118 p.1, 6) to metal LPBF closed-loop meltpool control!",
                "DO NOT transfer LPBF process windows across different machines without re-running Build Plate #0 (#117 p.23-24)!",
                "DO NOT print full JE-180 monoliths before completing physical IN718 coupon qualification (mfg/coupon_test_plan.md)!",
            ],
        },
        "nominal_starting_window_in718": {
            "layer_thickness_t_um": [30.0, 40.0],
            "nominal_t_um": 40.0,
            "laser_power_P_W": [240.0, 300.0],
            "scan_speed_v_mm_s": [850.0, 1100.0],
            "hatch_spacing_h_um": [90.0, 110.0],
            "volumetric_energy_density_VED_J_mm3": {
                "formula": "VED = P / (v * h * t)",
                "target_band": [60.0, 120.0],
                "nominal_center": round(285.0 / (960.0 * 0.100 * 0.040), 1),  # 74.2 J/mm^3
            },
            "baseplate_preheat_C": [100.0, 150.0],
            "scan_strategy": "67 deg layer rotation, 5 mm stripes, skywriting enabled, 2 contour passes",
        },
        "meltpool_defect_avoidance_criteria": {
            "keyhole_avoidance": "Depth/Width (D/W) <= 1.25 (target conduction-transition 0.60-1.05; Scime & Beuth IN718 via #073 p.6)",
            "lack_of_fusion_avoidance": "Meltpool Depth / Layer Thickness (D/t) >= 1.5 (strict minimum > 1.0, overlap >= 25%)",
            "balling_avoidance": "Length/Width (L/W) <= 2.35 (avoid Plateau-Rayleigh breakup band 2.35-3.7)",
            "coupon_acceptance_density_pct": 99.5,
            "mandatory_metallography_and_hot_tensile_gate_100": {
                "density_alone_sufficient": False,
                "metallography_requirement": "SEM/OM XY & Z cross-sections after HIP + AMS 5664: 0 continuous grain-boundary Laves/delta chains, 0 lack-of-fusion clusters (#100 p.10, 13)",
                "elevated_temp_tensile_ASTM_E21_650C": "Required (2 XY + 2 Z bars): YS >= 780 MPa, UTS >= 920 MPa, elongation >= 10%",
                "machine_specific_qualification_required": True,
            },
        },
    }

    # Preliminary Analytical Inherent-Strain Distortion Check (Gate G6.2: distortion < 50% of CNC stock!)
    # Effective post-stress-relief residual inherent strain for preheated/stress-relieved IN718 LPBF:
    # eps_res ~ 0.0018 - 0.0025 on thin-wall cylinders (radius R ~ 75-110 mm) -> radial/ovality distortion ~ 0.16-0.28 mm
    distortion_items = []
    all_dist_lt_50pct = True
    for feat in cnc_map["machined_surfaces"]:
        if not feat["part_id"].startswith("JE180-M"):
            continue
        stock = float(feat["cnc_stock_mm"])
        # Assign representative characteristic radius for radial/flatness distortion scaling
        if "Bearing" in feat["feature"]:
            r_char_mm = 21.0
            k_geom = 0.0035  # stiff inner hub ring
        elif "NGV" in feat["feature"]:
            r_char_mm = 64.0
            k_geom = 0.0032  # braced by 23 vanes between concentric rings
        elif "Impeller Shroud" in feat["feature"] or "Turbine Tip" in feat["feature"]:
            r_char_mm = 79.0
            k_geom = 0.0030
        else:
            r_char_mm = 108.0  # outer mating flange
            k_geom = 0.0028
        est_dist_mm = round(r_char_mm * k_geom, 3)
        ratio_pct = round(100.0 * est_dist_mm / stock, 1)
        ok = ratio_pct < 50.0
        all_dist_lt_50pct = all_dist_lt_50pct and ok
        distortion_items.append({
            "part_id": feat["part_id"],
            "feature": feat["feature"],
            "cnc_allowance_mm": stock,
            "est_post_stress_relief_distortion_mm": est_dist_mm,
            "distortion_pct_of_cnc_stock": ratio_pct,
            "pass_lt_50pct_stock": ok,
        })

    distortion_report = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 6 - Step 6.2 (Preliminary Inherent-Strain Distortion vs CNC Stock Audit)",
            "verification_level": "ANALYTICAL_PRELIMINARY (requires 3D CalculiX inherent-strain FEA on WSL2 + coupon witness check)",
            "gate_G6_2_criterion": "Predicted distortion < 50% of CNC machining stock on all functional datums",
        },
        "monolith_datum_checks": distortion_items,
        "max_distortion_pct_of_stock": max(d["distortion_pct_of_cnc_stock"] for d in distortion_items),
        "all_datums_lt_50pct_stock": all_dist_lt_50pct,
        "pre_distortion_compensation_required": not all_dist_lt_50pct,
    }

    mfg_dir = root / "mfg"
    mfg_dir.mkdir(parents=True, exist_ok=True)
    (mfg_dir / "gdt_stackup_report.json").write_text(json.dumps(gdt_report, indent=2, ensure_ascii=False), encoding="utf-8")
    (mfg_dir / "process_plan_lpbf_cnc.json").write_text(json.dumps(process_plan, indent=2, ensure_ascii=False), encoding="utf-8")
    (mfg_dir / "lpbf_process_window.json").write_text(json.dumps(lpbf_window, indent=2, ensure_ascii=False), encoding="utf-8")
    (mfg_dir / "distortion_report.json").write_text(json.dumps(distortion_report, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "gdt": gdt_report,
        "process_plan": process_plan,
        "lpbf_window": lpbf_window,
        "distortion": distortion_report,
    }


if __name__ == "__main__":
    res = run_phase_6_mfg()
    g = res["gdt"]
    d = res["distortion"]
    print(f"=== JE-180 Phase 6.1-6.2 GD&T Stack-Up & LPBF Distortion Audit ===")
    print(f"  GD&T All 5 Critical Chains PASS = {g['all_chains_pass']}:")
    for k, ch in g["chains"].items():
        if "worst_case_range_mm" in ch:
            extra = f" (snap pinch WC min={ch['snap_pinch_worst_case_min_mm']} mm)" if "snap_pinch_worst_case_min_mm" in ch else ""
            print(f"    {k:28s}: nom={ch['nominal_mm']} mm, WC={ch['worst_case_range_mm']}, RSS={ch['rss_3sigma_range_mm']}{extra} -> PASS={ch['pass']}")
        elif "cnc_afm_calibrated_wc_err_pct" in ch:
            print(f"    {k:28s}: as-printed={ch['as_printed_LPBF_wc_err_pct']}% (>1.5%!) -> CNC/AFM calibrated={ch['cnc_afm_calibrated_wc_err_pct']}% (<=1.5%) -> PASS={ch['pass']}")
        else:
            print(f"    {k:28s}: cold={ch['cold_preload_kN']} kN -> hot={ch['hot_retained_preload_kN']} kN ({ch['preload_retention_pct']}% >= {ch['min_required_clamp_kN']} kN) -> PASS={ch['pass']}")
    print(f"  Preliminary Inherent-Strain Distortion (max={d['max_distortion_pct_of_stock']}% < 50% CNC stock, PASS={d['all_datums_lt_50pct_stock']})")
