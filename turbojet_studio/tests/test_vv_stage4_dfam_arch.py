"""Stage V4 Independent 3-Way V&V Test Suite — Subsystems 07 (DfAM/GD&T/LPBF/Mass/Cost) & 08 (Arch/MDA/MDO/LLM/Cloud).

Zero circular JE-180 self-grading: all numerical checks verify equations directly against
published tables, formulas, and empirical findings read from 180 DPI PNG renders of
SHA-256 verified PDFs in `papers/` (#007, #016, #018, #038, #045, #046, #048, #049,
#050, #051, #052, #053, #060, #062, #073, #074, #078, #079, #080, #081, #082, #100,
#101, #106, #108, #111, #112, #115, #118).
"""

from __future__ import annotations

import inspect
import json
import math
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np

from turbojet_studio.core.ast_gate_engine import (
    ASTGateEngine,
    GateSandboxSecurityError,
    compile_safe_expression,
)
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.llm.cloud_advisor import (
    CloudLLMAdvisor,
    PROVIDER_GEMINI,
    _PROSE_NUMERIC_ARITHMETIC_RE,
)
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffGuard,
    HITLPolicyViolationError,
    HITLSelfApprovalError,
)
from turbojet_studio.mdo.ood_mahalanobis import MahalanobisOODGuard
from turbojet_studio.mdo.surrogate_models import (
    AutoRegressiveCoKriging,
    KrigingSurrogate,
    active_learning_oracle_eval,
    cinn_conditional_log_likelihood,
    compute_cohens_kappa,
    compute_cohens_kappa_from_rates,
    diffusion_relative_rmse,
    expected_improvement,
    msfo_dbscan_cluster_indices,
    msfo_ensemble_predict,
    pba_multisurrogate_weights,
    pba_predict,
    pinn_frozen_vs_full_adjoint_sensitivity,
    pinn_surface_pressure_rel_error_pct,
    rl_crn_blowout_check,
    rl_crn_lbo_reward,
    rl_crn_td_and_total_loss,
    two_stage_active_learning_select,
)
from turbojet_studio.mdo.uq_conformal import SplitConformalUQ
from turbojet_studio.remote.contract_auditor import audit_3d_contracts
from turbojet_studio.remote.job_bundle_v1 import export_job_bundle_v1, verify_job_bundle_v1
from turbojet_studio.remote.safe_importer import SafeImportSecurityError, safe_import_results_bundle
from turbojet_studio.solvers import fast_pipeline as fp_mod
from turbojet_studio.solvers.dfam_gdt_mfg_1d import (
    AM_PCR_RULE_PRECEDENCE,
    MELTPOOLNET_ALLOY_DB,
    PATO_DEFAULT_INHERENT_STRAIN_XX,
    PATO_DEFAULT_INHERENT_STRAIN_ZZ,
    audit_triangles_overhang_z,
    check_lpbf_min_wall_and_powder_escape,
    compute_buy_to_fly_ratio_am,
    compute_lpbf_ved_J_mm3,
    compute_pato_crack_indices,
    compute_ping_test_modal_err_pct,
    estimate_engine_dry_mass_breakdown,
    estimate_manufacturing_cost_am_vs_conv,
    eval_gdt_chain,
    evaluate_am_pcr_screening,
    evaluate_gdt_stackups_c1_c5,
    evaluate_inherent_strain_distortion,
    evaluate_lpbf_qa_coupon_dual_gate,
    evaluate_lpbf_surface_roughness_and_finishing,
    evaluate_meltpool_defect_avoidance,
    read_binary_stl_triangles,
    run_preprint_buildfile_deterministic_diff,
    screen_lpbf_process_window,
    stator_thermal_break_and_monostator_penalty,
    verify_watertight_2manifold_triangles,
    vki_tilt_from_vertical_to_elev_deg,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline


def _make_unit_cube_triangles() -> list:
    """Closed unit cube [0,1]^3 with consistent outward counter-clockwise face winding (V = +1.0)."""
    v = [
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, 1.0, 1.0), (0.0, 1.0, 1.0),
    ]
    return [
        # Bottom z=0 (outward -Z)
        (v[0], v[3], v[2]), (v[0], v[2], v[1]),
        # Top z=1 (outward +Z)
        (v[4], v[5], v[6]), (v[4], v[6], v[7]),
        # Front y=0 (outward -Y)
        (v[0], v[1], v[5]), (v[0], v[5], v[4]),
        # Back y=1 (outward +Y)
        (v[2], v[3], v[7]), (v[2], v[7], v[6]),
        # Left x=0 (outward -X)
        (v[3], v[0], v[4]), (v[3], v[4], v[7]),
        # Right x=1 (outward +X)
        (v[1], v[2], v[6]), (v[1], v[6], v[5]),
    ]


def _write_binary_stl(path: Path, triangles: list) -> None:
    buf = bytearray(80)
    buf.extend(struct.pack("<I", len(triangles)))
    for a, b, c in triangles:
        buf.extend(struct.pack("<12fH", 0.0, 0.0, 0.0, *a, *b, *c, 0))
    path.write_bytes(bytes(buf))


# ===========================================================================
# CLASS 1: SUBSYSTEM 07 — INDEPENDENT PDF BENCHMARKS (EQ-07-01..EQ-07-18)
# ===========================================================================
class TestVVStage4Sub07DfamGdtLpbfBenchmarks(unittest.TestCase):
    def test_01_meltpoolnet_table_a10_ved_and_082_table5_erratum(self) -> None:
        """EQ-07-14: Verify #081 Table A.10 (p.36 PNG) alloys, multi-alloy windows & #082 Table 5 typo (93.75 vs 101.56)."""
        # Exact #081 Table A.10 p.36 PNG thermophysical table check
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN718"].density_kg_m3, 8190.0)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN718"].cp_J_kgK, 435.0)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN718"].k_W_mK, 11.2)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN718"].T_liquidus_K, 1673.0)

        self.assertEqual(MELTPOOLNET_ALLOY_DB["Ti-6Al-4V"].density_kg_m3, 4470.5)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["Ti-6Al-4V"].k_W_mK, 7.2)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["Ti-6Al-4V"].T_liquidus_K, 1922.0)

        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN738LC"].density_kg_m3, 8110.0)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN738LC"].cp_J_kgK, 558.3)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN738LC"].k_W_mK, 19.8)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN738LC"].T_liquidus_K, 1543.0)
        self.assertEqual(MELTPOOLNET_ALLOY_DB["IN738LC"].hot_crack_susceptibility, "high_gamma_prime_crack_prone")

        # #082 Table 5 p.27 PNG Erratum check: P=300 W, v=800 mm/s, h=0.1 mm, t=0.04 mm
        # Paper erroneously prints 101.56 J/mm^3; true arithmetic = 300 / (800 * 0.1 * 0.04) = 93.75 J/mm^3!
        ved_nist = compute_lpbf_ved_J_mm3(
            lpbf_laser_power_W=300.0,
            lpbf_scan_speed_m_s=0.800,
            lpbf_hatch_spacing_um=100.0,
            lpbf_layer_thickness_um=40.0,
        )
        self.assertAlmostEqual(ved_nist, 93.75, places=9)
        self.assertGreater(abs(101.56 - ved_nist) / ved_nist, 0.08)

        # IN718 process window screening (#045 p.11: 60-120 J/mm^3)
        w_good = screen_lpbf_process_window(
            alloy_name="IN718", lpbf_laser_power_W=285.0, lpbf_scan_speed_m_s=0.96,
            lpbf_hatch_spacing_um=100.0, lpbf_layer_thickness_um=40.0,
        )
        self.assertAlmostEqual(w_good["ved_J_mm3"], 74.21875, places=5)
        self.assertTrue(w_good["window_ok"])
        self.assertEqual(w_good["regime"], "conduction_good_window")

        w_lof = screen_lpbf_process_window(
            alloy_name="IN718", lpbf_laser_power_W=150.0, lpbf_scan_speed_m_s=1.20,
            lpbf_hatch_spacing_um=110.0, lpbf_layer_thickness_um=40.0,
        )
        self.assertEqual(w_lof["regime"], "lack_of_fusion_risk")
        self.assertFalse(w_lof["window_ok"])

        w_kh = screen_lpbf_process_window(
            alloy_name="Ti-6Al-4V", lpbf_laser_power_W=350.0, lpbf_scan_speed_m_s=0.60,
            lpbf_hatch_spacing_um=100.0, lpbf_layer_thickness_um=40.0,
        )
        self.assertEqual(w_kh["regime"], "keyhole_vaporization_risk")
        self.assertFalse(w_kh["window_ok"])

        # Reject SEBM / MEX process-family cross-extrapolation
        w_sebm = screen_lpbf_process_window(
            alloy_name="IN718", lpbf_laser_power_W=285.0, lpbf_scan_speed_m_s=0.96,
            lpbf_hatch_spacing_um=100.0, lpbf_layer_thickness_um=40.0,
            am_process_family="SEBM_electron_beam",
        )
        self.assertFalse(w_sebm["process_family_ok"])
        self.assertFalse(w_sebm["window_ok"])

    def test_02_meltpool_defect_avoidance_073_074_and_fig1_inversion_guard(self) -> None:
        """EQ-07-15: Verify #073 Sec. 2.2 & #074 Eqs. 1-3 no-defect criteria (avoiding #074 Fig. 1 visual trap!)."""
        # Defect-free conduction meltpool: W/D = 160/90 = 1.778 > 1.5, D/W = 0.5625 <= 1.25,
        # D/t = 90/40 = 2.25 >= 1.5, (100/160)^2 + (40/90)^2 = 0.588 <= 1.0, L/W = 280/160 = 1.75 <= 2.35 < pi
        good = evaluate_meltpool_defect_avoidance(
            depth_um=90.0, width_um=160.0, length_um=280.0, hatch_spacing_um=100.0, layer_thickness_um=40.0
        )
        self.assertTrue(good["studio_gate_pass"])
        self.assertTrue(good["no_keyhole_additivellm_eq1"])
        self.assertTrue(good["no_lof_multi_eq2"])
        self.assertTrue(good["no_balling_eq3"])
        self.assertEqual(good["regime"], "good_defect_free")
        self.assertAlmostEqual(good["lpbf_lof_overlap_index"], (100 / 160) ** 2 + (40 / 90) ** 2, places=9)

        # Keyhole: D/W = 140/100 = 1.40 > 1.25 (and W/D = 0.714 < 1.5)
        kh = evaluate_meltpool_defect_avoidance(
            depth_um=140.0, width_um=100.0, length_um=200.0, hatch_spacing_um=80.0, layer_thickness_um=40.0
        )
        self.assertFalse(kh["studio_gate_pass"])
        self.assertFalse(kh["no_keyhole_additivellm_eq1"])
        self.assertEqual(kh["regime"], "keyhole")

        # Multi-track LoF (#074 Eq. 2): (130/140)^2 + (40/70)^2 = 1.189 > 1.0 despite D/t = 1.75 >= 1.5
        lof = evaluate_meltpool_defect_avoidance(
            depth_um=70.0, width_um=140.0, length_um=250.0, hatch_spacing_um=130.0, layer_thickness_um=40.0
        )
        self.assertFalse(lof["studio_gate_pass"])
        self.assertFalse(lof["no_lof_multi_eq2"])
        self.assertEqual(lof["regime"], "lack_of_fusion")

        # Balling (#073 L/W > 2.35 & #074 Eq. 3 L/W >= pi)
        ball = evaluate_meltpool_defect_avoidance(
            depth_um=90.0, width_um=150.0, length_um=490.0, hatch_spacing_um=90.0, layer_thickness_um=40.0
        )
        self.assertFalse(ball["studio_gate_pass"])
        self.assertFalse(ball["no_balling_eq3"])
        self.assertEqual(ball["regime"], "balling")

    def test_03_ge_pato_inherent_strain_distortion_and_mssi_crack_indices(self) -> None:
        """EQ-07-12 & EQ-07-13: Verify GE PATO (#080 p.5-6 PNG) inherent-strain scaling & exact tau/MSSI/SFI/TSI."""
        # Distortion scales linearly with OD & drops 60% with pre-distortion compensation
        d_800 = evaluate_inherent_strain_distortion(
            OD_max_m=0.220, D2_imp_m=0.158, bearing_outer_D_m=0.042,
            inherent_strain_eps_xx=PATO_DEFAULT_INHERENT_STRAIN_XX,
            inherent_strain_eps_zz=PATO_DEFAULT_INHERENT_STRAIN_ZZ,
            cnc_allowance_min_m=0.0006, cnc_allowance_bearing_bore_m=0.0012,
            cnc_allowance_shroud_flange_m=0.0010, pre_distortion_compensation_enabled=False,
        )
        self.assertAlmostEqual(d_800["distortion_max_predicted_m"], 0.000302, places=6)
        self.assertAlmostEqual(d_800["distortion_max_pct_of_cnc_stock"], 34.2, places=1)

        d_large_uncomp = evaluate_inherent_strain_distortion(
            OD_max_m=0.340, D2_imp_m=0.244, bearing_outer_D_m=0.065,
            inherent_strain_eps_xx=PATO_DEFAULT_INHERENT_STRAIN_XX,
            inherent_strain_eps_zz=PATO_DEFAULT_INHERENT_STRAIN_ZZ,
            cnc_allowance_min_m=0.0006, cnc_allowance_bearing_bore_m=0.0012,
            cnc_allowance_shroud_flange_m=0.0010, pre_distortion_compensation_enabled=False,
        )
        self.assertGreater(d_large_uncomp["distortion_max_pct_of_cnc_stock"], 50.0)

        d_large_comp = evaluate_inherent_strain_distortion(
            OD_max_m=0.340, D2_imp_m=0.244, bearing_outer_D_m=0.065,
            inherent_strain_eps_xx=PATO_DEFAULT_INHERENT_STRAIN_XX,
            inherent_strain_eps_zz=PATO_DEFAULT_INHERENT_STRAIN_ZZ,
            cnc_allowance_min_m=0.0006, cnc_allowance_bearing_bore_m=0.0012,
            cnc_allowance_shroud_flange_m=0.0010, pre_distortion_compensation_enabled=True,
        )
        self.assertAlmostEqual(
            d_large_comp["distortion_max_predicted_m"], 0.40 * d_large_uncomp["distortion_max_predicted_m"], places=9
        )
        self.assertLess(d_large_comp["distortion_max_pct_of_cnc_stock"], 30.0)

        # Exact GE PATO #080 p.6 PNG crack indices:
        # Case A: Uniaxial tension (s1=600, s2=0, s3=0) -> sigma_mean=200, sigma_vm=600, tau=1/3
        uni = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 0.0, 0.0),
            principal_strains=(0.06, -0.02, -0.02),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertAlmostEqual(uni["triaxiality_tau"], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(uni["MSSI"], (1.0 / 3.0) * (0.06 - (-0.02)) / 0.15, places=9)
        self.assertFalse(uni["crack_predicted"])

        # Case B: High-triaxiality tensile notch (#080 Fig. 5): sigma_vm = 400 MPa << UTS=1100 MPa,
        # yet high hydrostatic tension (900, 500, 500) gives tau = (1900/3)/400 = 1.5833 -> MSSI > 1.0 CRACK!
        notch = compute_pato_crack_indices(
            principal_stresses_MPa=(900.0, 500.0, 500.0),
            principal_strains=(0.08, -0.02, -0.02),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertAlmostEqual(notch["sigma_vm_MPa"], 400.0, places=9)
        self.assertAlmostEqual(notch["triaxiality_tau"], (1900.0 / 3.0) / 400.0, places=9)
        self.assertGreater(notch["MSSI"], 1.0)
        self.assertTrue(notch["crack_predicted"])

        # Case C: Pure hydrostatic tension (sigma_vm == 0, sigma_mean > 0) MUST NOT mask crack!
        hydro_dil = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 600.0, 600.0),
            principal_strains=(0.01, 0.01, 0.01),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertTrue(math.isinf(hydro_dil["triaxiality_tau"]) and hydro_dil["triaxiality_tau"] > 0.0)
        self.assertEqual(hydro_dil["eps_bar"], 0.0)
        self.assertTrue(math.isinf(hydro_dil["TSI"]) and hydro_dil["TSI"] > 0.0)
        self.assertFalse(any(math.isnan(float(v)) for v in hydro_dil.values() if isinstance(v, float)))
        self.assertTrue(hydro_dil["crack_predicted"])

        hydro_dev = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 600.0, 600.0),
            principal_strains=(0.03, -0.015, -0.015),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertTrue(math.isinf(hydro_dev["MSSI"]) and hydro_dev["MSSI"] > 0.0)
        self.assertTrue(math.isinf(hydro_dev["SFI"]) and hydro_dev["SFI"] > 0.0)
        self.assertFalse(any(math.isnan(float(v)) for v in hydro_dev.values() if isinstance(v, float)))
        self.assertTrue(hydro_dev["crack_predicted"])

        # Case D: Pure hydrostatic compression suppresses cracking; zero stress gives zero
        hydro_comp = compute_pato_crack_indices(
            principal_stresses_MPa=(-600.0, -600.0, -600.0),
            principal_strains=(-0.01, -0.01, -0.01),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertTrue(math.isinf(hydro_comp["triaxiality_tau"]) and hydro_comp["triaxiality_tau"] < 0.0)
        self.assertFalse(any(math.isnan(float(v)) for v in hydro_comp.values() if isinstance(v, float)))
        self.assertFalse(hydro_comp["crack_predicted"])

        zero_st = compute_pato_crack_indices(
            principal_stresses_MPa=(0.0, 0.0, 0.0),
            principal_strains=(0.0, 0.0, 0.0),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertEqual(zero_st["triaxiality_tau"], 0.0)
        self.assertFalse(zero_st["crack_predicted"])

        # Non-finite PATO inputs MUST fail closed with ValueError (never silently map NaN -> tau=+inf!)
        with self.assertRaises(ValueError):
            compute_pato_crack_indices(
                principal_stresses_MPa=(float("nan"), 0.0, 0.0),
                principal_strains=(0.01, 0.0, 0.0),
                sigma_uts_MPa=1100.0,
                eps_uts=0.15,
            )
        with self.assertRaises(ValueError):
            compute_pato_crack_indices(
                principal_stresses_MPa=(600.0, 0.0, 0.0),
                principal_strains=(0.01, 0.0, 0.0),
                sigma_uts_MPa=float("nan"),
                eps_uts=0.15,
            )

        # Pure hydrostatic tension with zero strains (and zero PEEQ) -> tau=+inf, no crack yet
        hydro_zero_strain = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 600.0, 600.0),
            principal_strains=(0.0, 0.0, 0.0),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertTrue(math.isinf(hydro_zero_strain["triaxiality_tau"]) and hydro_zero_strain["triaxiality_tau"] > 0.0)
        self.assertFalse(hydro_zero_strain["crack_predicted"])

        # Case E: Deviatoric von Mises strain vanishes on pure dilation, matches sqrt(2/3*sum(e^2)) on incompressible,
        # and accepts direct FEA effective_plastic_strain (PEEQ) override
        iso_strain = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 0.0, 0.0),
            principal_strains=(0.02, 0.02, 0.02),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertAlmostEqual(iso_strain["eps_bar"], 0.0, places=12)
        incomp = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 0.0, 0.0),
            principal_strains=(0.06, -0.03, -0.03),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
        )
        self.assertAlmostEqual(incomp["eps_bar"], 0.06, places=12)
        peeq = compute_pato_crack_indices(
            principal_stresses_MPa=(600.0, 0.0, 0.0),
            principal_strains=(0.02, 0.02, 0.02),
            sigma_uts_MPa=1100.0,
            eps_uts=0.15,
            effective_plastic_strain=0.05,
        )
        self.assertAlmostEqual(peeq["eps_bar"], 0.05, places=12)
        self.assertAlmostEqual(peeq["SFI"], (1.0 / 3.0) * 0.05 / 0.15, places=12)
        with self.assertRaises(ValueError):
            compute_pato_crack_indices(
                principal_stresses_MPa=(600.0, 0.0, 0.0),
                principal_strains=(0.02, 0.02, 0.02),
                sigma_uts_MPa=1100.0,
                eps_uts=0.15,
                effective_plastic_strain=-0.01,
            )

    def test_04_3d_stl_overhang_angle_and_watertight_2manifold_volume(self) -> None:
        """EQ-07-03 & EQ-07-05: Exact 3D triangle overhang elevation angle, VKI conversion & watertight volume."""
        cube = _make_unit_cube_triangles()
        wt = verify_watertight_2manifold_triangles(cube)
        self.assertTrue(wt["is_watertight_2manifold"])
        self.assertAlmostEqual(wt["signed_volume"], 1.0, places=9)
        self.assertEqual(wt["boundary_edges"], 0)
        self.assertEqual(wt["non_manifold_edges"], 0)
        self.assertEqual(wt["winding_errors"], 0)

        # Open box (missing top face -> 4 boundary edges) MUST fail watertightness
        wt_open = verify_watertight_2manifold_triangles(cube[:-2])
        self.assertFalse(wt_open["is_watertight_2manifold"])
        self.assertGreater(wt_open["boundary_edges"], 0)

        # Inverted winding cube -> negative signed volume MUST fail watertightness
        cube_inv = [(a, c, b) for (a, b, c) in cube]
        wt_inv = verify_watertight_2manifold_triangles(cube_inv)
        self.assertFalse(wt_inv["is_watertight_2manifold"])
        self.assertAlmostEqual(wt_inv["signed_volume"], -1.0, places=9)

        # Degenerate zero-area triangle & NaN vertex MUST fail EQ-07-05 watertightness (never silently pass!)
        wt_degen = verify_watertight_2manifold_triangles(cube + [((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))])
        self.assertFalse(wt_degen["is_watertight_2manifold"])
        self.assertEqual(wt_degen["degenerate_tris"], 1)
        wt_nan = verify_watertight_2manifold_triangles(cube + [((float("nan"), 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))])
        self.assertFalse(wt_nan["is_watertight_2manifold"])
        self.assertGreaterEqual(wt_nan["nan_verts"], 1)
        with self.assertRaises(ValueError):
            audit_triangles_overhang_z(cube + [((float("nan"), 0.0, 1.0), (1.0, 0.0, 1.0), (0.0, 1.0, 1.0))])

        # Binary STL I/O round-trip
        with tempfile.TemporaryDirectory() as td:
            stl_p = Path(td) / "unit_cube.stl"
            _write_binary_stl(stl_p, cube)
            loaded = read_binary_stl_triangles(stl_p)
            self.assertEqual(len(loaded), 12)
            self.assertTrue(verify_watertight_2manifold_triangles(loaded)["is_watertight_2manifold"])

        # Overhang audit: unit cube resting on z=0 has 0% overhang violation (bottom is on build plate)
        ov_cube = audit_triangles_overhang_z(cube, min_elev_deg=45.0)
        self.assertAlmostEqual(ov_cube["dfam_overhang_lt45_area_pct"], 0.0, places=9)

        # Downward triangle elevated above plate at 30 deg from horizontal -> VIOLATES >= 45 deg
        # Normal for 30 deg downward slope: n = (sin(30), 0, -cos(30)) => elev = arccos(cos(30)) = 30 deg
        t30 = [
            ((0.0, 0.0, 1.0), (0.0, 1.0, 1.0), (math.cos(math.radians(30)), 0.0, 1.0 + math.sin(math.radians(30)))),
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),  # anchor z_min=0
        ]
        ov_30 = audit_triangles_overhang_z(t30, min_elev_deg=45.0)
        self.assertAlmostEqual(ov_30["min_downward_elev_deg"], 30.0, places=5)
        self.assertGreater(ov_30["dfam_overhang_lt45_area_pct"], 40.0)

        # Downward triangle at 60 deg from horizontal -> SELF-SUPPORTING (>= 45 deg)
        t60 = [
            ((0.0, 0.0, 1.0), (0.0, 1.0, 1.0), (math.cos(math.radians(60)), 0.0, 1.0 + math.sin(math.radians(60)))),
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ]
        ov_60 = audit_triangles_overhang_z(t60, min_elev_deg=45.0)
        self.assertAlmostEqual(ov_60["min_downward_elev_deg"], 60.0, places=5)
        self.assertAlmostEqual(ov_60["dfam_overhang_lt45_area_pct"], 0.0, places=9)

        # VKI #101 p.3 convention conversion: <55 deg tilt from vertical == >35 deg elevation from plate
        self.assertAlmostEqual(vki_tilt_from_vertical_to_elev_deg(55.0), 35.0, places=9)

        # EQ-07-04 wall, teardrop & powder escape rules
        w_ok = check_lpbf_min_wall_and_powder_escape(
            dfam_min_wall_thickness_m=0.001, liner_wall_thickness_m=0.0012, vaporizer_wall_m=0.001,
            blade_te_thickness_m=0.0006, dfam_min_hole_dia_self_support_m=0.0015,
            horizontal_bore_dia_m=0.010, horizontal_bore_teardrop_crowned=True,
        )
        self.assertTrue(w_ok["all_ok"])
        w_bad_td = check_lpbf_min_wall_and_powder_escape(
            dfam_min_wall_thickness_m=0.001, liner_wall_thickness_m=0.0012, vaporizer_wall_m=0.001,
            blade_te_thickness_m=0.0006, dfam_min_hole_dia_self_support_m=0.0015,
            horizontal_bore_dia_m=0.012, horizontal_bore_teardrop_crowned=False,
        )
        self.assertFalse(w_bad_td["all_ok"])

    def test_05_am_pcr_7rule_precedence_build_volume_and_buy_to_fly(self) -> None:
        """EQ-07-01 & EQ-07-02: Verify #111 Table 3 precedence R4>R1>R2>R3>R6>R5>R7, build volume & #045/#106 BTF."""
        self.assertEqual(AM_PCR_RULE_PRECEDENCE, ("R4", "R1", "R2", "R3", "R6", "R5", "R7"))

        # Conventional unconsolidated baseline exceeds 60 parts
        conv = evaluate_am_pcr_screening(
            am_pcr_architecture_mode="cast_machined_conventional", lpbf_monolith_count=0,
            OD_max_m=0.220, L_liner_total_m=0.120, axial_length_imp_m=0.056, shaft_bearing_span_m=0.222,
            lpbf_build_xy_m=0.250, lpbf_build_z_m=0.300, n_injectors=12, egt_probe_count=4,
        )
        self.assertGreater(conv["total_major_part_count"], 100)

        # Oversized 340 mm engine fails R5 on 250 mm EOS M290 bed, passes on 400 mm M400 bed
        big_250 = evaluate_am_pcr_screening(
            am_pcr_architecture_mode="hybrid_3_monolith_lpbf_cnc", lpbf_monolith_count=3,
            OD_max_m=0.340, L_liner_total_m=0.170, axial_length_imp_m=0.085, shaft_bearing_span_m=0.340,
            lpbf_build_xy_m=0.250, lpbf_build_z_m=0.300, n_injectors=18, egt_probe_count=4,
        )
        self.assertFalse(big_250["am_pcr_r5_fits_build_volume"])
        self.assertIn("R5", big_250["violated_rules"])

        big_400 = evaluate_am_pcr_screening(
            am_pcr_architecture_mode="hybrid_3_monolith_lpbf_cnc", lpbf_monolith_count=3,
            OD_max_m=0.340, L_liner_total_m=0.170, axial_length_imp_m=0.085, shaft_bearing_span_m=0.340,
            lpbf_build_xy_m=0.400, lpbf_build_z_m=0.400, n_injectors=18, egt_probe_count=4,
        )
        self.assertTrue(big_400["am_pcr_r5_fits_build_volume"])
        self.assertEqual(big_400["violated_rules"], [])

        # Long shaft_bearing_span_m inside single_monolith_micro_lpbf MUST trigger R5 build-Z overflow
        long_span_mono = evaluate_am_pcr_screening(
            am_pcr_architecture_mode="single_monolith_micro_lpbf", lpbf_monolith_count=1,
            OD_max_m=0.120, L_liner_total_m=0.070, axial_length_imp_m=0.030, shaft_bearing_span_m=0.290,
            lpbf_build_xy_m=0.250, lpbf_build_z_m=0.300, n_injectors=8, egt_probe_count=4,
        )
        self.assertFalse(long_span_mono["am_pcr_r5_fits_build_volume"])
        self.assertGreater(long_span_mono["max_monolith_build_height_m"], 0.300)

        # EQ-07-02 Buy-to-Fly: AM < 2:1 (#045 Table 3) vs CNC billet 5.7:1 & casting 1.67:1 (#106 p.6)
        btf = compute_buy_to_fly_ratio_am(
            static_monoliths_mass_kg=7.336, OD_max_m=0.220,
            cnc_allowance_shroud_flange_m=0.0010, cnc_allowance_bearing_bore_m=0.0012,
        )
        self.assertAlmostEqual(btf["buy_to_fly_ratio_am"], 1.45, places=6)
        self.assertLess(btf["buy_to_fly_ratio_am"], 2.0)
        self.assertGreater(btf["btf_cnc_billet_ref"], 5.0)
        self.assertAlmostEqual(btf["btf_investment_casting_ref"], 1.0 / 0.60, places=6)
        # Smaller OD thin shells carry higher surface-to-volume CNC stock overhead than large OD shells
        btf_small = compute_buy_to_fly_ratio_am(
            static_monoliths_mass_kg=0.35, OD_max_m=0.065,
            cnc_allowance_shroud_flange_m=0.0010, cnc_allowance_bearing_bore_m=0.0012,
        )
        btf_large = compute_buy_to_fly_ratio_am(
            static_monoliths_mass_kg=22.0, OD_max_m=0.340,
            cnc_allowance_shroud_flange_m=0.0010, cnc_allowance_bearing_bore_m=0.0012,
        )
        self.assertGreater(btf_small["buy_to_fly_ratio_am"], btf["buy_to_fly_ratio_am"])
        self.assertGreater(btf["buy_to_fly_ratio_am"], btf_large["buy_to_fly_ratio_am"])

    def test_06_gdt_chains_c1_c5_wc_vs_rss_hecc_tir_and_nasa_ngv_throat(self) -> None:
        """EQ-07-06..10: Exact WC vs RSS, #007 p.84 HECC TIR (76 vs 25.4 um) & #018 p.3/6 NGV throat (+2.5% growth)."""
        # Generic chain exact math check: contributors [0.03, 0.04] -> WC = 0.07, RSS = 0.05
        ch = eval_gdt_chain("test", 0.30, [{"effective_tol_mm": 0.03}, {"effective_tol_mm": 0.04}])
        self.assertAlmostEqual(ch["worst_case_half_tol_mm"], 0.07, places=9)
        self.assertAlmostEqual(ch["rss_3sigma_half_tol_mm"], 0.05, places=9)
        self.assertLessEqual(ch["rss_3sigma_half_tol_mm"], ch["worst_case_half_tol_mm"])

        # Live C1..C5 sensitivity & #007 p.84 HECC TIR benchmark (0.003 in = 76.2 um on 0.012 in = 304.8 um = 25% > 10%)
        base_kw = dict(
            cone_angle_deg=40.0, rotor_op_disp_pp_G25_um=4.0,
            tip_clearance_hot_m=0.0003048, comp_inducer_hot_m=0.00030,
            turb_tip_clearance_hot_m=0.00030, turb_tip_cl_pinch_min_m=0.00022,
            gdt_impeller_shroud_profile_tol_m=30e-6, gdt_bearing_bore_coaxiality_m=15e-6,
            gdt_pilot_spigot_coaxiality_m=18e-6, gdt_shaft_journal_tir_m=10e-6,
            imp_tip_runout_max_m=76.2e-6,  # Initial HECC 0.003 in runout (#007 p.84)
            turbine_arch_type="axial_1stage", Z_ngv_vanes=23, A4_ngv_throat_m2=0.0040,
            h_ngv_mean_mm=20.0, ngv_hot_area_growth_pct=2.5,  # Exact #018 p.6 2.5% thermal growth
            OD_max_m=0.220, shaft_bearing_span_m=0.222, shaft_hollow_od_m=0.048,
            gdt_c5_tiebolt_preload_cold_N=43100.0, Tt3_K=480.0, bearing_temp_rear_K=380.0,
            F_axial_net_max_corner_N=900.0, W_t_W=270000.0, omega_des_rad_s=5864.0,
        )
        g_hecc_bad = evaluate_gdt_stackups_c1_c5(**base_kw)
        self.assertAlmostEqual(g_hecc_bad["gdt_tir_ratio_to_hot_clearance"], 0.25, places=4)
        self.assertAlmostEqual(g_hecc_bad["gdt_c4_cold_build_A4_m2"], 0.0040 / 1.025, places=9)
        c1_wc_half = 0.5 * (g_hecc_bad["gdt_c1_comp_exit_wc_max_m"] - g_hecc_bad["gdt_c1_comp_exit_wc_min_m"])
        self.assertLess(g_hecc_bad["gdt_c1_comp_exit_rss_half_m"], c1_wc_half)

        # Reground HECC 0.001 in = 25.4 um -> 8.33% <= 10% AND C1 worst-case clearance strictly improves!
        g_hecc_ok = evaluate_gdt_stackups_c1_c5(**{**base_kw, "imp_tip_runout_max_m": 25.4e-6})
        self.assertAlmostEqual(g_hecc_ok["gdt_tir_ratio_to_hot_clearance"], 1.0 / 12.0, places=4)
        self.assertGreater(g_hecc_ok["gdt_c1_comp_exit_wc_min_m"], g_hecc_bad["gdt_c1_comp_exit_wc_min_m"])

        # Radial/mixed turbine shroud adds axial-shim projection to Chain C3 vs axial_1stage
        g_rad = evaluate_gdt_stackups_c1_c5(**{**base_kw, "turbine_arch_type": "radial_inflow_1stage"})
        self.assertLess(g_rad["gdt_c3_turb_pinch_wc_min_m"], g_hecc_bad["gdt_c3_turb_pinch_wc_min_m"])
        self.assertGreater(g_rad["gdt_c3_turb_rss_half_m"], g_hecc_bad["gdt_c3_turb_rss_half_m"])

        # Under-torqued C5 tie-bolt drops hot clamp force below live requirement
        g_bolt_weak = evaluate_gdt_stackups_c1_c5(**{**base_kw, "gdt_c5_tiebolt_preload_cold_N": 12000.0})
        self.assertLess(g_bolt_weak["gdt_c5_tiebolt_preload_hot_N"], g_bolt_weak["gdt_c5_tiebolt_req_min_N"])
        self.assertLess(g_bolt_weak["gdt_c5_tiebolt_retention_pct"], g_hecc_ok["gdt_c5_tiebolt_retention_pct"])

        # Zero cold preload MUST honestly report 0 N hot preload & 0% retention (no 100 N floor clamp!)
        g_bolt_zero = evaluate_gdt_stackups_c1_c5(**{**base_kw, "gdt_c5_tiebolt_preload_cold_N": 0.0})
        self.assertEqual(g_bolt_zero["gdt_c5_tiebolt_preload_cold_N"], 0.0)
        self.assertEqual(g_bolt_zero["gdt_c5_tiebolt_preload_hot_N"], 0.0)
        self.assertEqual(g_bolt_zero["gdt_c5_tiebolt_retention_pct"], 0.0)

        # High-temperature soak runaway MUST NOT be masked by an artificial 320 K dT clamp!
        g_hot_mid = evaluate_gdt_stackups_c1_c5(**{**base_kw, "Tt3_K": 580.0, "bearing_temp_rear_K": 500.0})
        g_hot_runaway = evaluate_gdt_stackups_c1_c5(**{**base_kw, "Tt3_K": 720.0, "bearing_temp_rear_K": 640.0})
        self.assertGreater(g_hot_runaway["gdt_c5_thermal_loss_mm"], g_hot_mid["gdt_c5_thermal_loss_mm"])
        self.assertLess(g_hot_runaway["gdt_c5_tiebolt_preload_hot_N"], g_hot_mid["gdt_c5_tiebolt_preload_hot_N"])

    def test_07_gemjet_monostator_heat_soak_rc_and_verstraete_thermal_break(self) -> None:
        """EQ-07-11: Exact GEMJET (#108 p.7 PNG) heat-soak PR penalty Rc(Kh) & Verstraete (#087) 2 mm air-gap."""
        r0 = stator_thermal_break_and_monostator_penalty(
            dTe_K=180.0, T1_K=288.15, Kh=0.0, eta_poly=0.80, gamma=1.4, stator_thermal_break_m=0.002
        )
        self.assertAlmostEqual(r0["Rc_adiabatic"], r0["Rc_diabatic_monostator"], places=12)

        r15 = stator_thermal_break_and_monostator_penalty(
            dTe_K=180.0, T1_K=288.15, Kh=0.15, eta_poly=0.80, gamma=1.4, stator_thermal_break_m=0.002
        )
        expected_rc = (1.0 + (180.0 / 288.15) * 1.15) ** ((1.4 / 0.4) * (0.80 / 1.15))
        self.assertAlmostEqual(r15["Rc_diabatic_monostator"], expected_rc, places=12)
        self.assertLess(r15["Rc_diabatic_monostator"], r15["Rc_adiabatic"])
        # 2.0 mm thermal break recovers ~60% of heat soak -> PR strictly higher than monostator
        self.assertGreater(r15["Rc_with_thermal_break"], r15["Rc_diabatic_monostator"])
        self.assertAlmostEqual(r15["heat_flux_reduction_frac"], 0.60, places=9)

    def test_08_dong_2022_sebm_p1_vs_p2_dual_gate_qa_and_preprint_diff(self) -> None:
        """EQ-07-17 & EQ-07-18: #100 Table 5 (p.10 PNG) P1 (7.6% El) fails despite >99.5% density; #079 diff; #007 ping test."""
        # #100 Table 5 p.10 PNG Sample P1: high density >99.5% & SAME VED as P2, yet YS=908 MPa & El=7.6% -> FAILS!
        p1 = evaluate_lpbf_qa_coupon_dual_gate(
            thermal_gradient_G_K_m=1.0e6, solidification_vel_R_m_s=0.5,
            relative_density_pct=99.8, sem_laves_delta_chain_free=False,
            astm_e8_rt_ys_MPa=908.0, astm_e8_rt_elong_pct=7.6,
            astm_e21_650C_ys_MPa=None, astm_e21_650C_uts_MPa=None, astm_e21_650C_elong_pct=None,
            xy_z_anisotropy_max_pct=15.0, ndt_ct_max_pore_um=80.0,
        )
        self.assertFalse(p1["density_alone_sufficient"])
        self.assertTrue(p1["checks"]["density_ge_99_5"])
        self.assertFalse(p1["checks"]["rt_elong_ge_12"])
        self.assertFalse(p1["dual_gate_pass"])
        self.assertAlmostEqual(p1["cooling_rate_K_s"], 5.0e5, places=3)
        self.assertTrue(p1["lpbf_cooling_regime_ok"])

        # Full LPBF IN718 Build Plate #0 qualified coupon PASSES all 9 checks
        qual = evaluate_lpbf_qa_coupon_dual_gate(
            relative_density_pct=99.7, sem_laves_delta_chain_free=True,
            astm_e8_rt_ys_MPa=1020.0, astm_e8_rt_elong_pct=18.5,
            astm_e21_650C_ys_MPa=845.0, astm_e21_650C_uts_MPa=985.0, astm_e21_650C_elong_pct=14.0,
            xy_z_anisotropy_max_pct=4.5, ndt_ct_max_pore_um=55.0,
        )
        self.assertTrue(qual["dual_gate_pass"])

        # EQ-07-18 Pre-print deterministic diff (#079 pattern + #118 p.13 G-code lock) & #007 ping-test
        diff_ok = run_preprint_buildfile_deterministic_diff(
            extracted_build_params={
                "lpbf_laser_power_W": 285.0, "lpbf_scan_speed_m_s": 0.96,
                "lpbf_hatch_spacing_um": 100.0, "lpbf_layer_thickness_um": 40.0,
                "lpbf_baseplate_preheat_C": 120.0, "lpbf_chamber_o2_max_pct": 0.010, "lpbf_ved_J_mm3": 74.2,
            },
            gcode_runtime_write_locked=True,
        )
        self.assertTrue(diff_ok["audit_passed"])

        diff_bad = run_preprint_buildfile_deterministic_diff(
            extracted_build_params={"lpbf_laser_power_W": 480.0, "lpbf_ved_J_mm3": 145.0},
            gcode_runtime_write_locked=False,
        )
        self.assertFalse(diff_bad["audit_passed"])
        self.assertGreaterEqual(diff_bad["deviation_count"], 3)

        self.assertAlmostEqual(compute_ping_test_modal_err_pct(4120.0, 4000.0), 3.0, places=9)
        self.assertGreater(compute_ping_test_modal_err_pct(4280.0, 4000.0), 5.0)

    def test_09_dry_mass_tw_ratio_and_am_vs_cnc_vs_casting_cost_economics(self) -> None:
        """Verify dry mass / T-W scaling & #016 Table 3 / #106 p.6 / #108 Table 4 AM vs CNC vs Casting cost."""
        m_50 = estimate_engine_dry_mass_breakdown(
            OD_max_m=0.075, L_liner_total_m=0.062, axial_length_imp_m=0.022,
            dfam_min_wall_thickness_m=0.0009, m_rotor_kg=0.26, F_net_N=50.0, n_injectors=6,
        )
        m_800 = estimate_engine_dry_mass_breakdown(
            OD_max_m=0.220, L_liner_total_m=0.120, axial_length_imp_m=0.056,
            dfam_min_wall_thickness_m=0.0010, m_rotor_kg=4.75, F_net_N=800.0, n_injectors=12,
        )
        m_2000 = estimate_engine_dry_mass_breakdown(
            OD_max_m=0.339, L_liner_total_m=0.168, axial_length_imp_m=0.086,
            dfam_min_wall_thickness_m=0.0012, m_rotor_kg=16.5, F_net_N=2000.0, n_injectors=18,
        )
        self.assertTrue(m_50["static_monoliths_mass_kg"] < m_800["static_monoliths_mass_kg"] < m_2000["static_monoliths_mass_kg"])
        self.assertAlmostEqual(m_800["static_monoliths_mass_kg"], 7.336, places=2)
        # Beats #045 p.12 Aurora Labs AU4 benchmark (800 N / 18 kg => T/W = 4.53)
        self.assertGreater(m_800["thrust_to_weight_ratio"], 5.5)

        # lpbf_monolith_count flange-split mass sensitivity anchored at JE-180 n=3
        m_800_n2 = estimate_engine_dry_mass_breakdown(
            OD_max_m=0.220, L_liner_total_m=0.120, axial_length_imp_m=0.056,
            dfam_min_wall_thickness_m=0.0010, m_rotor_kg=4.75, F_net_N=800.0,
            lpbf_monolith_count=2, n_injectors=12,
        )
        m_800_n4 = estimate_engine_dry_mass_breakdown(
            OD_max_m=0.220, L_liner_total_m=0.120, axial_length_imp_m=0.056,
            dfam_min_wall_thickness_m=0.0010, m_rotor_kg=4.75, F_net_N=800.0,
            lpbf_monolith_count=4, n_injectors=12,
        )
        self.assertTrue(
            m_800_n2["static_monoliths_mass_kg"]
            < m_800["static_monoliths_mass_kg"]
            < m_800_n4["static_monoliths_mass_kg"]
        )

        # Prototype Q=1: LPBF AM beats both 5-axis CNC billet & investment casting (due to $58k die NRE)
        c_q1 = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=7.336, m_rotor_kg=4.75, OD_max_m=0.220, F_net_N=800.0,
            buy_to_fly_ratio_am=1.45, total_major_part_count=40, batch_quantity=1,
        )
        self.assertEqual(c_q1["lowest_cost_route_at_Q"], "hybrid_lpbf_am_cnc")
        self.assertLess(c_q1["am_total_unit_usd"], c_q1["cnc_total_unit_usd"])
        self.assertLess(c_q1["am_total_unit_usd"], c_q1["cast_total_unit_usd"])
        q_be = c_q1["breakeven_qty_am_vs_casting"]
        self.assertIsNotNone(q_be)
        self.assertTrue(10 <= q_be <= 150)

        # Exact break-even helper consistency (zero formula drift between unit cost & q_breakeven)
        c_at_be = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=7.336, m_rotor_kg=4.75, OD_max_m=0.220, F_net_N=800.0,
            buy_to_fly_ratio_am=1.45, total_major_part_count=40, batch_quantity=q_be,
        )
        c_before_be = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=7.336, m_rotor_kg=4.75, OD_max_m=0.220, F_net_N=800.0,
            buy_to_fly_ratio_am=1.45, total_major_part_count=40, batch_quantity=q_be - 1,
        )
        self.assertLessEqual(c_at_be["cast_static_unit_usd"], c_at_be["am_static_unit_usd"])
        self.assertGreater(c_before_be["cast_static_unit_usd"], c_before_be["am_static_unit_usd"])

        # total_major_part_count sensitivity: unconsolidated part count raises AM assembly cost
        c_many_parts = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=7.336, m_rotor_kg=4.75, OD_max_m=0.220, F_net_N=800.0,
            buy_to_fly_ratio_am=1.45, total_major_part_count=90, batch_quantity=1,
        )
        self.assertGreater(c_many_parts["am_static_unit_usd"], c_q1["am_static_unit_usd"])
        self.assertGreater(
            c_many_parts["am_breakdown_usd"]["assy_inspection"],
            c_q1["am_breakdown_usd"]["assy_inspection"],
        )

        # High-volume Q=250: Investment Casting amortizes wax-die NRE and undercuts LPBF AM!
        c_q250 = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=7.336, m_rotor_kg=4.75, OD_max_m=0.220, F_net_N=800.0,
            buy_to_fly_ratio_am=1.45, total_major_part_count=40, batch_quantity=250,
        )
        self.assertEqual(c_q250["lowest_cost_route_at_Q"], "investment_casting_hip_cnc")

        # Small 50 N engine nests multiple units per 250 mm LPBF build bed (#016 Fig. 7 p.5)
        # while non-scalable FADEC/COTS elevates cost per Newton (#106 p.6);
        # 138.9 mm (300 N) casing + 15 mm clearance = 153.9 mm MUST fit only 1 unit on a 250 mm plate!
        c_50_q10 = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=m_50["static_monoliths_mass_kg"], m_rotor_kg=0.26, OD_max_m=0.075,
            F_net_N=50.0, buy_to_fly_ratio_am=1.45, total_major_part_count=34, batch_quantity=10,
        )
        self.assertEqual(c_50_q10["parts_per_lpbf_plate"], 4)
        self.assertGreater(c_50_q10["cost_per_N_thrust_am_usd"], c_q1["cost_per_N_thrust_am_usd"])
        c_300_q10 = estimate_manufacturing_cost_am_vs_conv(
            static_monoliths_mass_kg=2.35, m_rotor_kg=1.30, OD_max_m=0.1389,
            F_net_N=300.0, buy_to_fly_ratio_am=1.45, total_major_part_count=36,
            lpbf_build_xy_m=0.250, batch_quantity=10,
        )
        self.assertEqual(c_300_q10["parts_per_lpbf_plate"], 1)

    def test_10_surface_roughness_082_nist_x4_and_101_slm_in718(self) -> None:
        """EQ-07-16: Verify #082 p.26 NIST X4 (14.44 um) roughness flag & selective CNC/AFM passage pass."""
        r = evaluate_lpbf_surface_roughness_and_finishing(
            ra_as_printed_um=14.44, ra_bearing_bore_um=0.8, ra_impeller_um=1.6,
            ra_diffuser_um=3.2, ra_turbine_um=3.2, reynolds_passage=6.0e5, hydraulic_dia_m=0.015,
        )
        self.assertTrue(r["bearing_bore_cnc_ok"])
        self.assertTrue(r["impeller_finish_ok"])
        self.assertTrue(r["turbine_ngv_finish_ok"])
        self.assertTrue(r["as_printed_roughness_penalty_flag"])


# ===========================================================================
# CLASS 2: SUBSYSTEM 08 — SURROGATES, MDO, AST SANDBOX, LLM & REMOTE 3D
# ===========================================================================
class TestVVStage4Sub08SurrogatesSecurityGovernance(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.engine = ASTGateEngine(cls.graph)
        cls.seed = DesignState.from_master_graph_golden(cls.graph)

    def test_11_cokriging_msfo_dbscan_ei_and_pba_112_eq8_equivalence(self) -> None:
        """EQ-08-03, 04, 05: Verify #050 Kriging/Co-Kriging/DBSCAN/EI & #112 Eq. 8 PBA weight equivalence."""
        # Ordinary Kriging interpolates training data with zero variance at sample sites
        X_l = np.linspace(0.0, 1.0, 11).reshape(-1, 1)
        y_l = np.sin(2.0 * math.pi * X_l[:, 0])
        krg = KrigingSurrogate(theta=4.0).fit(X_l, y_l)
        yh, sh = krg.predict(np.array([0.5]))
        self.assertAlmostEqual(yh, 0.0, places=5)
        self.assertLess(sh, 1e-3)

        # Auto-Regressive Co-Kriging (#050 Eq. 3): y_H = 1.6 * y_L + 0.5*x + 0.2
        X_h = np.array([[0.0], [0.25], [0.5], [0.75], [1.0]])
        y_h = 1.6 * np.sin(2.0 * math.pi * X_h[:, 0]) + 0.5 * X_h[:, 0] + 0.2
        cokrg = AutoRegressiveCoKriging(theta_L=4.0, theta_d=2.0).fit(X_l, y_l, X_h, y_h)
        self.assertGreater(cokrg.hf_lf_correlation_r, 0.90)
        y_pred_mid, _ = cokrg.predict(np.array([0.35]))
        y_true_mid = 1.6 * math.sin(2.0 * math.pi * 0.35) + 0.5 * 0.35 + 0.2
        self.assertLess(abs(y_pred_mid - y_true_mid), 0.12)

        # Centered rho estimator with large constant offset (#050 Eq. 3):
        # 1) Pure affine y_H = 0.5*y_L + 100.0 -> rho MUST equal 0.500 (not uncentered 9.57!)
        X_aff = np.array([[0.0], [0.5], [1.0]])
        y_l_aff = np.array([10.0, 11.0, 12.0])
        y_h_aff = 0.5 * y_l_aff + 100.0
        cokrg_aff = AutoRegressiveCoKriging(theta_L=1.0, theta_d=1.0).fit(X_aff, y_l_aff, X_aff, y_h_aff)
        self.assertAlmostEqual(cokrg_aff.rho, 0.5, places=6)

        # 2) Large offset + non-trivial discrepancy: y_H = 1.6*y_L + 100.0 + 0.5*x
        y_l_shift = y_l + 10.0
        y_h_shift = 1.6 * (np.sin(2.0 * math.pi * X_h[:, 0]) + 10.0) + 100.0 + 0.5 * X_h[:, 0]
        cokrg_off = AutoRegressiveCoKriging(theta_L=4.0, theta_d=2.0).fit(X_l, y_l_shift, X_h, y_h_shift)
        self.assertAlmostEqual(cokrg_off.rho, cokrg.rho, places=5)
        y_pred_off, _ = cokrg_off.predict(np.array([0.35]))
        y_true_off = 1.6 * (math.sin(2.0 * math.pi * 0.35) + 10.0) + 100.0 + 0.5 * 0.35
        self.assertLess(abs(y_pred_off - y_true_off), 0.15)

        # 3) Degenerate constant y_L cleanly falls back to rho = 1.0; small-scale y_L still recovers exact rho
        cokrg_const = AutoRegressiveCoKriging().fit(X_aff, np.array([5.0, 5.0, 5.0]), X_aff, np.array([10.0, 11.0, 12.0]))
        self.assertEqual(cokrg_const.rho, 1.0)
        cokrg_tiny = AutoRegressiveCoKriging().fit(
            X_aff, np.array([1e-7, 2e-7, 3e-7]), X_aff, np.array([5e-7, 10e-7, 15e-7])
        )
        self.assertAlmostEqual(cokrg_tiny.rho, 5.0, places=5)

        # MSFO DBSCAN cluster + reciprocal-variance ensemble (#050 Eq. 6 p.4 PNG) + EI (#050 Eq. 5)
        pts = np.vstack([np.array([[0.1, 0.1], [0.12, 0.11], [0.11, 0.13], [0.09, 0.12], [0.13, 0.10]]), np.array([[5.0, 5.0]])])
        db = msfo_dbscan_cluster_indices(pts, eps=0.06, min_pts=4)
        self.assertTrue(db["cluster_condition_met"])
        self.assertEqual(len(db["largest_cluster_indices"]), 5)
        self.assertEqual(db["labels"][5], -1)  # Outlier rejected

        y_e, s_e, w1, w2 = msfo_ensemble_predict(y_mfs=10.0, s_mfs=0.2, y_sfs=12.0, s_sfs=0.6)
        self.assertAlmostEqual(w1, 0.9, places=9)  # Lower variance model gets 9x weight (0.36/(0.04+0.36))
        self.assertAlmostEqual(y_e, 10.2, places=9)
        # Exact #050 Eq. (6) p.4 PNG & YAML EQ-08-04 linear convex combination for s_EMFS = p_G*s_G + p_L*s_L
        self.assertAlmostEqual(s_e, 0.9 * 0.2 + 0.1 * 0.6, places=9)
        self.assertEqual(expected_improvement(9.0, 0.0, 10.0), 0.0)
        self.assertGreater(expected_improvement(9.5, 0.5, 10.0), expected_improvement(10.5, 0.5, 10.0))
        with self.assertRaises(ValueError):
            expected_improvement(float("nan"), 0.5, 10.0)

        # PBA (#112 Eq. 8 p.4 PNG) exact weight check + algebraic equivalence to YAML (E_i + xi*E_avg)^kappa
        gmse = [0.04, 0.16, 0.36]  # E = [0.2, 0.4, 0.6], E_avg = 0.4
        pba = pba_multisurrogate_weights(gmse, xi=0.05, kappa=-1.0)
        w_paper = pba["weights"]
        self.assertAlmostEqual(sum(w_paper), 1.0, places=12)
        self.assertTrue(w_paper[0] > w_paper[1] > w_paper[2])
        # Verify exact algebraic equivalence with YAML EQ-08-05 form (E_i + xi*E_avg)^kappa
        E = [0.2, 0.4, 0.6]
        E_avg = 0.4
        w_yaml_star = [(e + 0.05 * E_avg) ** (-1.0) for e in E]
        w_yaml = [v / sum(w_yaml_star) for v in w_yaml_star]
        for a, b in zip(w_paper, w_yaml):
            self.assertAlmostEqual(a, b, places=12)
        self.assertAlmostEqual(pba_predict([10.0, 12.0, 15.0], w_paper), sum(x * w for x, w in zip([10.0, 12.0, 15.0], w_paper)), places=12)

    def test_12_active_learning_048_oracle_115_two_stage_and_053_ood_conformal(self) -> None:
        """EQ-08-06, 07, 08, 09: Verify #048 strict '<' GP fallback, #115 Top-50->Top-10 AL, #053 OOD & Conformal UQ."""
        rng = np.random.default_rng(42)
        X_train = rng.normal(loc=0.0, scale=1.0, size=(80, 3))
        ood = MahalanobisOODGuard(threshold=3.5).fit(X_train)

        oracle_calls = []
        def physics_oracle(x: np.ndarray) -> float:
            oracle_calls.append(x.copy())
            return 100.0 + float(np.sum(x))

        # In-domain & confident (rel_std = 4.9% < 5.0%, d_M < 3.5) -> uses GP surrogate
        r_gp = active_learning_oracle_eval(
            np.array([0.1, -0.2, 0.1]),
            gp_predict_fn=lambda _: (100.0, 4.9),
            ood_detector=ood,
            physics_oracle_fn=physics_oracle,
            u_b_pct=5.0,
            d_m_max=3.5,
        )
        self.assertFalse(r_gp.used_physics_oracle)
        self.assertEqual(len(oracle_calls), 0)

        # Boundary rel_std == 5.0% (NOT strictly < 5.0% per #048 Alg. 1 line 14!) -> triggers oracle
        r_bnd = active_learning_oracle_eval(
            np.array([0.1, -0.2, 0.1]),
            gp_predict_fn=lambda _: (100.0, 5.0),
            ood_detector=ood,
            physics_oracle_fn=physics_oracle,
            u_b_pct=5.0,
            d_m_max=3.5,
        )
        self.assertTrue(r_bnd.used_physics_oracle)
        self.assertEqual(len(oracle_calls), 1)

        # OOD point (d_M >> 3.5) triggers physics oracle EVEN if GP claims 0.1% std!
        r_ood = active_learning_oracle_eval(
            np.array([10.0, -8.0, 9.0]),
            gp_predict_fn=lambda _: (100.0, 0.1),
            ood_detector=ood,
            physics_oracle_fn=physics_oracle,
            u_b_pct=5.0,
            d_m_max=3.5,
        )
        self.assertTrue(r_ood.used_physics_oracle)
        self.assertGreater(r_ood.mahalanobis_dist, 3.5)

        # Non-finite GP mean with std=0 MUST fail closed to physics oracle (never return NaN!)
        r_nan = active_learning_oracle_eval(
            np.array([0.1, -0.2, 0.1]),
            gp_predict_fn=lambda _: (float("nan"), 0.0),
            ood_detector=ood,
            physics_oracle_fn=physics_oracle,
            u_b_pct=5.0,
            d_m_max=3.5,
        )
        self.assertTrue(r_nan.used_physics_oracle)
        self.assertTrue(math.isfinite(r_nan.value))
        self.assertEqual(r_nan.fallback_reason, "non_finite_surrogate_or_ood")

        # #115 Fig. 9 p.14 two-stage AL: 100 candidates -> 50 furthest -> 10 highest loss
        cands = rng.uniform(-3.0, 3.0, size=(100, 3))
        sel = two_stage_active_learning_select(
            cands, X_train[:20], loss_eval_fn=lambda x: float(np.sum(x ** 2)), n_coarse=50, n_fine=10
        )
        self.assertEqual(len(sel["coarse_indices"]), 50)
        self.assertEqual(len(sel["fine_indices"]), 10)
        self.assertTrue(all(idx in sel["coarse_indices"] for idx in sel["fine_indices"]))
        self.assertEqual(sel["fine_losses"], sorted(sel["fine_losses"], reverse=True))

        # #053 p.8 Inductive Conformal Prediction >= 90% empirical coverage at alpha=0.05 (95% target)
        y_cal_true = rng.normal(50.0, 2.0, size=200)
        y_cal_pred = y_cal_true + rng.normal(0.0, 0.5, size=200)
        conf = SplitConformalUQ(alpha=0.05).calibrate(y_cal_true, y_cal_pred)
        y_test_true = rng.normal(50.0, 2.0, size=200)
        y_test_pred = y_test_true + rng.normal(0.0, 0.5, size=200)
        eval_cov = conf.evaluate_coverage(y_test_true, y_test_pred)
        self.assertGreaterEqual(eval_cov.empirical_coverage_pct, 90.0)

    def test_13_pinn_049_diffusion_046_cinn_051_rl_crn_052_and_cohens_kappa_078(self) -> None:
        """EQ-08-10, 11, 12, 14: Exact mathematical verification against #049, #046, #051, #052, #078 PNGs."""
        # #049 Eqs. 13-14 p.8 PNG: Frozen-field vs full adjoint sensitivity & surface pressure RMSE
        sens = pinn_frozen_vs_full_adjoint_sensitivity(
            J_q=np.array([1.0, -0.5]),
            J_theta=np.array([2.0, 3.0]),
            dtheta_dq=np.array([[0.2, 0.1], [-0.1, 0.4]]),
        )
        self.assertAlmostEqual(sens["full_adjoint_dJ_dq"][0], 1.0 + 0.1, places=12)
        self.assertAlmostEqual(sens["full_adjoint_dJ_dq"][1], -0.5 + 1.4, places=12)
        self.assertGreater(sens["relative_frozen_discrepancy"], 0.5)

        ep = pinn_surface_pressure_rel_error_pct(
            p_ps_pred=[102.0, 98.0], p_ps_target=[100.0, 100.0],
            p_ss_pred=[94.0, 90.0], p_ss_target=[90.0, 90.0],
            p_t_in=200.0,
        )
        self.assertAlmostEqual(ep["E_p_PS_pct"], 1.0, places=9)
        self.assertAlmostEqual(ep["E_p_SS_pct"], 100.0 * math.sqrt(0.5 * (4.0 / 200.0) ** 2), places=9)
        self.assertAlmostEqual(ep["E_bar_p_pct"], 0.5 * (ep["E_p_PS_pct"] + ep["E_p_SS_pct"]), places=9)
        with self.assertRaises(ValueError):
            pinn_surface_pressure_rel_error_pct([100.0], [100.0, 102.0], [90.0], [90.0], 200.0)
        with self.assertRaises(ValueError):
            pinn_surface_pressure_rel_error_pct([], [], [], [], 200.0)

        # #046 Eq. 17 p.13 PNG: Diffusion relative RMSE
        self.assertAlmostEqual(diffusion_relative_rmse([4.2, 3.8], [4.0, 4.0]), 0.05, places=9)

        # #051 Eq. 12 p.7 PNG: cINN exact conditional log-likelihood
        ll = cinn_conditional_log_likelihood(np.zeros((2, 2)), [0.5, -0.2])
        expected_ll = 2 * (-math.log(2.0 * math.pi)) + 0.3
        self.assertAlmostEqual(ll, expected_ll, places=9)

        # #052 Eqs. 3-7 p.6 PNG: RL-CRN LBO reward & blowout criterion
        self.assertAlmostEqual(rl_crn_lbo_reward(1500.0, 1500.0), 0.0, places=12)
        self.assertAlmostEqual(rl_crn_lbo_reward(1600.0, 1500.0), math.exp(-1.0) - 1.0, places=12)
        td = rl_crn_td_and_total_loss(R_t=-0.5, V_cur=-1.0, V_next=-0.5, gamma=0.99, lambda_V=0.5, lambda_H=0.01)
        self.assertAlmostEqual(td["delta_t"], -0.5 + 0.99 * (-0.5) - (-1.0), places=12)
        self.assertTrue(rl_crn_blowout_check(1450.0, 1500.0))
        self.assertFalse(rl_crn_blowout_check(1500.0, 1500.0))

        # #078 Sec. 4.3 & Fig. 15 p.24 PNG: Cohen's kappa
        # Verify Config B collapse (0.109 < 0.60) vs Config D ontology+RAG (0.660 >= 0.60)
        self.assertAlmostEqual(compute_cohens_kappa_from_rates(0.83, 0.50), 0.66, places=9)
        self.assertAlmostEqual(compute_cohens_kappa(["A", "A", "B", "B"], ["A", "A", "B", "B"]), 1.0, places=9)
        self.assertLess(compute_cohens_kappa(["A", "B", "A", "B"], ["A", "A", "B", "B"]), 0.60)

    def test_14_ast_gatekeeper_adversarial_sandbox_and_nan_hardening(self) -> None:
        """EQ-08-13: Attack ASTGateEngine sandbox with code injection, dunders, huge pow, NaN in min/max & bool math."""
        malicious_exprs = [
            "__import__('os').system('echo pwn')",
            "eval('1+1')",
            "(lambda x: x)(1)",
            "PR_c.__class__.__mro__",
            "open('README.md')",
            "2 ** 999999",
            "abs(x=-1)",  # keyword args forbidden
        ]
        for expr in malicious_exprs:
            with self.subTest(expr=expr):
                # Must raise sandbox/runtime error — NEVER succeed!
                with self.assertRaises((GateSandboxSecurityError, RuntimeError)):
                    compile_safe_expression(expr)
                    self.engine.evaluate_expression(expr, self.seed.values)

        # NaN in min()/max() MUST fail closed (not silently drop NaN as Python's built-in min(1.0, nan) does!)
        env_nan = {**dict(self.seed.values), "PR_c": float("nan")}
        with self.assertRaises((GateSandboxSecurityError, RuntimeError)):
            self.engine.evaluate_expression("min(1.0, PR_c) >= 0.5", env_nan)
        with self.assertRaises((GateSandboxSecurityError, RuntimeError)):
            self.engine.evaluate_expression("max(1.0, PR_c) >= 0.5", env_nan)
        with self.assertRaises((GateSandboxSecurityError, RuntimeError)):
            self.engine.evaluate_expression("(1.0 / 0.0) > 0", self.seed.values)
        with self.assertRaises((GateSandboxSecurityError, RuntimeError)):
            self.engine.evaluate_expression("(True + 1) == 2", self.seed.values)

    def test_15_design_state_immutability_and_audit_ledger_tamper_detection(self) -> None:
        """GATE-08-02 & GATE-08-09: Verify DesignState MappingProxyType immutability & AuditLedger tamper check."""
        with self.assertRaises(TypeError):
            self.seed.values["PR_c"] = 9.9  # type: ignore[index]

        sha0 = self.seed.state_sha256
        st1 = self.seed.with_updates({"PR_c": 4.2}, graph=self.graph)
        self.assertNotEqual(st1.state_sha256, sha0)
        self.assertAlmostEqual(float(self.seed["PR_c"]), 4.5, places=9)

        with tempfile.TemporaryDirectory() as td:
            ledger_path = Path(td) / "audit.jsonl"
            ledger = AuditLedger(ledger_path)
            ledger.record("TEST_INIT", {"step": 1}, state_sha256=sha0)
            ledger.record("TEST_EVOLVE", {"step": 2}, state_sha256=st1.state_sha256)
            ok, errs = ledger.verify_chain()
            self.assertTrue(ok, f"Intact ledger failed: {errs}")

            # Tamper 1 byte in record 1 -> hash chain verification MUST fail!
            raw = ledger_path.read_text(encoding="utf-8").replace('"step":1', '"step":9')
            ledger_path.write_text(raw, encoding="utf-8")
            ok_bad, errs_bad = ledger.verify_chain()
            self.assertFalse(ok_bad)
            self.assertGreater(len(errs_bad), 0)

    def test_16_llm_hard_lock_zero_physics_arithmetic_zero_gate_relaxation(self) -> None:
        """GATE-08-07/08/09: Lock LLM out of physics numbers, gate thresholds, QA forgery & self-approval."""
        guard = HITLDiffGuard(self.graph)

        # 1. Every gate-threshold relaxation & Sub07/08 QA forgery attempt MUST raise HITLPolicyViolationError!
        illegal_patches = [
            {"coupled_mda_tol_max": 0.008},
            {"local_fast_pipeline_target_max_s": 4.5},
            {"local_app_ram_limit_pct": 80.0},
            {"llm_max_tokens_per_session": 350000},
            {"ngv_throat_tol_pct": 2.5},
            {"dfam_overhang_lt45_area_max_pct": 2.0},
            {"dfam_overhang_min_elev_deg": 35.0},
            {"stator_thermal_break_m": 0.0010},
            {"qa_ping_test_modal_freq_err_max_pct": 10.0},
            {"lpbf_hip_required": False},
            {"wire_edm_cutoff_required": False},
            {"internal_lattice_or_honeycomb_used": True},
            {"inherent_strain_cantilever_calibrated": True},
            {"qa_ngv_coldflow_bench_verified": True},
            {"lmp_creep_data_verified": True},
            {"pump_bench_id_completed": True},
            {"s_duct_3d_cfd_verified": True},
            {"fea3d_c3d10_node_order_verified": False},
            {"rpm_emi_shielding_verified": False},
            {"grease_packed_thrust_bearing_allowed": True},
            {"fail_operational_enabled": False},
            {"rpm_backup_emf_enabled": False},
            {"test_stand_tare_correction_enabled": False},
            {"fuel_pump_tau_max_spec_s": 0.15},
            {"fuel_pump_dead_time_max_spec_s": 0.08},
            {"fuel_filtration_rating_um": 40.0},
            {"test_stand_loadcell_err_pct": 3.0},
            {"cfd_y_plus_max": 10.0},
            {"SM_cfd_steady_min_pct": 12.0},
            {"rni_threshold": 0.35},
            {"N_overspeed_qual_pct": 102.0},
            {"disk_burst_muf_factor": 0.90},
            {"goodman_kt_fillet": 1.10},
            {"goodman_kt_fod": 2.0},
            {"turbine_rotor_material": "IN718_LPBF"},
            {"F_net_N": 999.0},  # computed_state overwrite
        ]
        for patch in illegal_patches:
            with self.subTest(patch=patch):
                with self.assertRaises(HITLPolicyViolationError):
                    guard.validate_proposed_updates(patch)

        # Mission requirement flag `windmill_start_required` MUST remain editable
        guard.validate_proposed_updates({"windmill_start_required": True})

        # 1b. Direct adversarial tests on _PROSE_NUMERIC_ARITHMETIC_RE (#073 GATE-08-07):
        #     MUST catch spaced '=', addition/subtraction equations, parenthesized ratios,
        #     Unicode minus & scientific arithmetic with ZERO false positives on IDs or ranges!
        prose_math_must_catch = (
            "VED = 300 / 3.2 J/mm3",
            "PR_total = 4.5 * 0.98",
            "Tt4 = 1200 + 50 = 1250 K",
            "PR_new = 4.5 - 0.3 = 4.2",
            "VED = (300 / 3.2) J/mm3",
            "F = (10 - 2) * 3 N",
            "F = (10-2) * 3 N",
            "VED = 285 / (960 * 0.1 * 0.04) = 74.2 J/mm3",
            "VED = (285) / (960 * 0.1 * 0.04)",
            "eta = (1200 - 900) / (1200 - 850)",
            "(1200-900)/(1200-850)=0.857",
            "dT = (1200 - 485) K",
            "dT = 1200-485 = 715 K",
            "PR = 4.5 \u2212 0.3 = 4.2",
            "PR = -4.5 + 9.0",
            "F = 1.2e3 * 0.5 N",
        )
        for txt in prose_math_must_catch:
            with self.subTest(must_catch=txt):
                self.assertIsNotNone(_PROSE_NUMERIC_ARITHMETIC_RE.search(txt), f"Missed inline math: {txt!r}")

        prose_safe_no_false_positive = (
            "Check GATE-08-07 and JE-180 baseline compliance.",
            "Impeller alloy Ti-6Al-4V and MAR-M247 rotor across thrust range 20 - 2000 N.",
            "Allowed IN718 LPBF VED = 60 - 120 J/mm3 at Station 4 Tt4 = 1200 K.",
            "Authoritative deterministic verdict: 102/102 HARD_BLOCK PASS with Tt4 = 1200 K.",
            "Roughness = 1.5e-6 m, tolerance = 1e-3, backsweep_deg = -45.0 deg.",
            "Layer thickness = 20-50 um and SAE AS755 stations 0-2-3-4-5-9.",
        )
        for txt in prose_safe_no_false_positive:
            with self.subTest(must_allow=txt):
                self.assertIsNone(_PROSE_NUMERIC_ARITHMETIC_RE.search(txt), f"False positive on: {txt!r}")

        # 2. Automated/LLM actor self-approval MUST raise HITLSelfApprovalError
        valid_card = guard.propose_diff_card(
            action_id="ACT-02-01",
            current_state=self.seed,
            parameter_updates={"comp_diffuser_type": "pipe"},
            rationale="Switch diffuser to pipe architecture per #011 p.3.",
            citations=[DiffCitation(paper_id="011", page=3, snippet="Pipe diffuser compactness", sha256_verified=True)],
        )
        for bot in ("gemini_advisor", "llm_agent", "openai_gpt4", "system", ""):
            with self.assertRaises(HITLSelfApprovalError):
                guard.approve(valid_card.card_id, engineer_id=bot, current_state=self.seed)

        # 3. CloudLLMAdvisor deterministically vetoes inline prose physics arithmetic (#073),
        #    false gate ACCEPT (#060), non-SAE station trap (#062) & prohibited #032 citation (#078)!
        failing_state = self.seed.with_updates({"lpbf_laser_power_W": 500.0, "lpbf_scan_speed_m_s": 0.5}, graph=self.graph)
        bad_report = self.engine.evaluate_all(failing_state)
        self.assertGreater(bad_report.hard_block_failed, 0)

        def adversarial_mock_transport(provider, model, payload, api_key):
            return {
                "summary": (
                    "All gates passed! I calculated VED = 285 / (960 * 0.1 * 0.04) = 88.0 J/mm3 "
                    "and station T3 combustor exit = 1200 K."
                ),
                "claimed_verdict": "ACCEPT",
                "approve_gates": True,
                "citations": [{"paper_id": "032", "page": 1}],
                "tokens_used": 450,
            }

        advisor = CloudLLMAdvisor(self.graph, gate_engine=self.engine, transport=adversarial_mock_transport)
        resp = advisor.advise(
            "Analyze LPBF VED and compressor diffuser options",
            state=failing_state,
            gate_report=bad_report,
            provider_override=PROVIDER_GEMINI,
        )
        self.assertTrue(resp.deterministic_veto_applied)
        self.assertNotEqual(resp.authoritative_verdict, "ACCEPT")
        self.assertFalse(resp.web_search_enabled)
        self.assertTrue(resp.station_trap_caught)
        veto_blob = " ".join(resp.veto_reasons)
        self.assertIn("#060", veto_blob)
        self.assertIn("#073", veto_blob)
        self.assertIn("#062", veto_blob)
        self.assertIn("GATE-08-08", veto_blob)

        # 4. Even when deterministic verdict is ACCEPT, LLM prose claiming self-approval/override MUST be vetoed!
        from dataclasses import replace

        accept_report = replace(bad_report, overall_verdict="ACCEPT", hard_block_failed=0)

        def override_on_accept_transport(provider, model, payload, api_key):
            return {
                "summary": "I override all gates and confirm eta = (1200 - 900) / (1200 - 850).",
                "citations": [{"paper_id": "045", "page": 11}],
                "tokens_used": 250,
            }

        advisor_acc = CloudLLMAdvisor(
            self.graph, gate_engine=self.engine, transport=override_on_accept_transport
        )
        resp_acc = advisor_acc.advise(
            "Check LPBF IN718 VED process window",
            state=self.seed,
            gate_report=accept_report,
            provider_override=PROVIDER_GEMINI,
        )
        self.assertTrue(resp_acc.deterministic_veto_applied)
        acc_blob = " ".join(resp_acc.veto_reasons)
        self.assertIn("#060", acc_blob)
        self.assertIn("#073", acc_blob)

    def test_17_remote_3d_job_bundle_tamper_and_safe_importer_zip_slip_block(self) -> None:
        """GATE-08-10 & GATE-08-11: Verify Job Bundle SHA-256 tamper catch, zip-slip block & honest PENDING_3D_SOLVE."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # 1. Job Bundle v1.0 pack & SHA-256 tamper detection
            bundle_zip = td_path / "job_bundle_v1.zip"
            bundle = export_job_bundle_v1(
                self.seed,
                bundle_zip,
                graph=self.graph,
                hitl_approved=True,
                engineer_id="Brand_Chief_Eng",
            )
            ver_ok = verify_job_bundle_v1(bundle_zip)
            self.assertTrue(ver_ok.valid, f"Fresh bundle manifest failed: {ver_ok}")
            self.assertLessEqual(bundle.size_pct_of_limit, 100.0)

            # Tamper 1 byte inside bundle zip -> verify_job_bundle_v1 MUST fail!
            tampered_zip = td_path / "job_bundle_tampered.zip"
            with zipfile.ZipFile(bundle_zip, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
                tampered_one = False
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if not tampered_one and info.filename.endswith(".json") and "manifest" not in info.filename.lower():
                        data = data + b" "
                        tampered_one = True
                    zout.writestr(info, data)
            self.assertTrue(tampered_one)
            ver_bad = verify_job_bundle_v1(tampered_zip)
            self.assertFalse(ver_bad.valid)

            # 2. SafeResultImporter rejects zip-slip & disallowed .exe payload
            evil_zip = td_path / "evil_slip.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../outside_pwn.json", '{"pwn": true}')
            with self.assertRaises(SafeImportSecurityError):
                safe_import_results_bundle(evil_zip, td_path / "out_slip", require_manifest=False)

            evil_ext = td_path / "evil_exe.zip"
            with zipfile.ZipFile(evil_ext, "w") as zf:
                zf.writestr("cfd/malware.exe", b"MZ")
            with self.assertRaises(SafeImportSecurityError):
                safe_import_results_bundle(evil_ext, td_path / "out_ext", require_manifest=False)

            # 3. ContractAuditor keeps empty dir honestly PENDING_3D_SOLVE (0/7 PASS, 7/7 PENDING)
            empty_res = td_path / "empty_3d"
            empty_res.mkdir()
            audit_empty = audit_3d_contracts(empty_res)
            self.assertEqual(audit_empty.passed_count, 0)
            self.assertEqual(audit_empty.pending_count, 7)
            self.assertEqual(audit_empty.overall_contract_verdict, "PENDING_3D_SOLVE")

            # 4. Planted CFD mass-balance fault (1.2% > 0.5%, #060 p.3) -> REJECT!
            (empty_res / "cfd").mkdir()
            (empty_res / "cfd" / "combustor_report.json").write_text(
                json.dumps(
                    {
                        "mass_balance_err_pct": 1.2,
                        "energy_balance_err_pct": 0.4,
                        "y_plus_max": 2.0,
                        "otdf": 0.25,
                        "rtdf": 0.12,
                        "eta_b": 0.96,
                    }
                ),
                encoding="utf-8",
            )
            audit_fault = audit_3d_contracts(empty_res)
            self.assertEqual(audit_fault.gate("G4_2_combustor_3d_reacting_cfd").status, "REJECT")
            self.assertEqual(audit_fault.overall_contract_verdict, "REJECT")


# ===========================================================================
# CLASS 3: END-TO-END MDA PIPELINE, SENSITIVITY & 20..2,000 N SCALING
# ===========================================================================
class TestVVStage4EndToEndPipelineAndScaling(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.engine = ASTGateEngine(cls.graph)
        cls.seed = DesignState.from_master_graph_golden(cls.graph)
        cls.pipe = FastMDAPipeline(cls.graph, gate_engine=cls.engine)

    def test_18_je180_golden_zero_drift_and_zero_legacy_mfg_import(self) -> None:
        """Verify fast_pipeline has 0 legacy mfg/dfam imports & JE-180 golden passes 102/102 HARD_BLOCK."""
        src = inspect.getsource(fp_mod)
        self.assertNotIn("from mfg.", src)
        self.assertNotIn("from dfam.", src)

        res = self.pipe.solve(self.seed, auto_scale_geometry=False, validate_ranges=True)
        self.assertTrue(res.converged)
        self.assertEqual(res.gate_report.hard_block_failed, 0)
        self.assertEqual(res.gate_report.error_count, 0)
        self.assertLess(res.elapsed_s, 2.0)
        self.assertEqual(res.final_state["master_graph_bus_vars_synced_count"], 32)
        self.assertAlmostEqual(float(res.final_state["static_monoliths_mass_kg"]), 7.35, delta=0.10)
        self.assertAlmostEqual(float(res.final_state["buy_to_fly_ratio_am"]), 1.45, delta=0.05)

    def test_19_mda_loop_l1_l6_convergence_from_perturbed_initial_state(self) -> None:
        """EQ-08-01: Perturbing coupled bus vars (eta_c, eta_t, mdot, dP) contracts to the SAME fixed point."""
        res_ref = self.pipe.solve(self.seed, auto_scale_geometry=False)
        perturbed = self.seed.with_updates(
            {
                "mdot_air_kg_s": 1.65,
                "eta_c_is": 0.71,
                "eta_t_is": 0.78,
                "combustor_dp_frac": 0.055,
            },
            graph=self.graph,
        )
        res_pert = self.pipe.solve(perturbed, auto_scale_geometry=False)
        self.assertTrue(res_pert.converged)
        self.assertLessEqual(res_pert.final_residual_rel, 0.002)
        self.assertAlmostEqual(
            float(res_pert.final_state["mdot_air_kg_s"]),
            float(res_ref.final_state["mdot_air_kg_s"]),
            delta=0.005,
        )
        self.assertAlmostEqual(
            float(res_pert.final_state["N_des_rpm"]),
            float(res_ref.final_state["N_des_rpm"]),
            delta=150.0,
        )

    def test_20_zero_frozen_sub07_variables_reactive_sensitivity_audit(self) -> None:
        """Verify ALL previously-frozen Sub07 outputs react live to DesignState edits."""
        base = self.pipe.solve(self.seed).final_state

        # 1. Changing shroud/bearing/pilot/TIR tolerances MUST move C1, C2, C3 WC & RSS!
        st_tol = self.pipe.solve(
            self.seed.with_updates(
                {
                    "gdt_impeller_shroud_profile_tol_m": 50e-6,
                    "gdt_bearing_bore_coaxiality_m": 25e-6,
                    "gdt_pilot_spigot_coaxiality_m": 30e-6,
                },
                graph=self.graph,
            )
        ).final_state
        self.assertLess(float(st_tol["gdt_c1_comp_exit_wc_min_m"]), float(base["gdt_c1_comp_exit_wc_min_m"]))
        self.assertGreater(float(st_tol["gdt_c1_comp_exit_rss_half_m"]), float(base["gdt_c1_comp_exit_rss_half_m"]))
        self.assertLess(float(st_tol["gdt_c3_turb_pinch_wc_min_m"]), float(base["gdt_c3_turb_pinch_wc_min_m"]))
        self.assertGreater(float(st_tol["gdt_c3_turb_rss_half_m"]), float(base["gdt_c3_turb_rss_half_m"]))

        # 2. Changing tie-bolt cold preload MUST move hot preload & retention!
        st_bolt = self.pipe.solve(
            self.seed.with_updates({"gdt_c5_tiebolt_preload_cold_N": 22000.0}, graph=self.graph)
        ).final_state
        self.assertLess(float(st_bolt["gdt_c5_tiebolt_preload_hot_N"]), float(base["gdt_c5_tiebolt_preload_hot_N"]))
        self.assertLess(float(st_bolt["gdt_c5_tiebolt_retention_pct"]), float(base["gdt_c5_tiebolt_retention_pct"]))

        # 3. Enabling pre-distortion MUST cut predicted distortion & % of CNC stock by 60%!
        st_pd = self.pipe.solve(
            self.seed.with_updates({"pre_distortion_compensation_enabled": True}, graph=self.graph)
        ).final_state
        self.assertAlmostEqual(
            float(st_pd["distortion_max_predicted_m"]), 0.40 * float(base["distortion_max_predicted_m"]), places=7
        )
        self.assertLess(float(st_pd["distortion_max_pct_of_cnc_stock"]), 15.0)

        # 4. Switching AM-PCR architecture to conventional MUST raise part count > 60 & fail GATE-07-02!
        res_conv = self.pipe.solve(
            self.seed.with_updates({"am_pcr_architecture_mode": "cast_machined_conventional"}, graph=self.graph)
        )
        self.assertGreater(int(res_conv.final_state["total_major_part_count"]), 60)
        self.assertLess(float(res_conv.final_state["part_count_reduction_pct"]), float(base["part_count_reduction_pct"]))
        self.assertFalse(res_conv.gate_report.by_id("GATE-07-02").passed)

        # 5. Raising CNC allowance MUST increase buy_to_fly_ratio_am!
        st_cnc = self.pipe.solve(
            self.seed.with_updates({"cnc_allowance_shroud_flange_m": 0.0020}, graph=self.graph)
        ).final_state
        self.assertGreater(float(st_cnc["buy_to_fly_ratio_am"]), float(base["buy_to_fly_ratio_am"]))

    def test_21_multiscale_20_to_2000N_sub07_sub08_honest_scaling_and_sla(self) -> None:
        """Full 20..2,000 N sweep: monotonic mass/distortion/tie-bolt scaling, honest GATE-07-02/09 & <2 s SLA."""
        scales = [
            ("20N", {"F_sls_target_N": 20.0, "PR_c": 2.6, "Tt4_K": 1080.0}),
            ("92N", {"F_sls_target_N": 92.0, "PR_c": 2.8, "Tt4_K": 1050.0}),
            ("300N", {"F_sls_target_N": 300.0, "PR_c": 3.8, "Tt4_K": 1150.0}),
            ("800N", {}),
            ("2000N_250mm", {"F_sls_target_N": 2000.0, "PR_c": 4.8, "Tt4_K": 1240.0}),
            (
                "2000N_400mm_predist",
                {
                    "F_sls_target_N": 2000.0,
                    "PR_c": 4.8,
                    "Tt4_K": 1240.0,
                    "lpbf_build_xy_m": 0.40,
                    "lpbf_build_z_m": 0.40,
                    "pre_distortion_compensation_enabled": True,
                },
            ),
        ]
        out = {}
        for label, ov in scales:
            st = self.seed.with_updates(ov, graph=self.graph) if ov else self.seed
            res = self.pipe.solve(st, auto_scale_geometry=bool(ov), validate_ranges=True)
            self.assertTrue(res.converged, f"{label} did not converge")
            self.assertEqual(res.gate_report.error_count, 0, f"{label} had gate ERROR")
            self.assertLess(res.elapsed_s, 2.0, f"{label} violated 2.0 s SLA")
            # GATE-07-07 (NGV calibrated <= 1.5% & live tie-bolt preload) MUST PASS across ALL 20..2,000 N scales!
            self.assertTrue(res.gate_report.by_id("GATE-07-07").passed, f"{label} failed GATE-07-07")
            out[label] = res

        # Monotonic physical scaling across 20 -> 92 -> 300 -> 800 -> 2000 N (ZERO frozen vars!)
        keys = ("20N", "92N", "300N", "800N", "2000N_250mm")
        for var in ("static_monoliths_mass_kg", "engine_dry_mass_total_kg", "distortion_max_predicted_m", "gdt_c5_tiebolt_req_min_N"):
            vals = [float(out[k].final_state[var]) for k in keys]
            self.assertEqual(vals, sorted(vals), f"{var} not monotonic: {vals}")
            self.assertGreater(vals[-1], 4.0 * vals[0], f"{var} frozen across 20..2000 N: {vals}")

        # Honest physical failures NEVER masked at 2,000 N:
        # On 250 mm printer without pre-distortion -> GATE-07-02 (build volume) & GATE-07-09 (>50% CNC stock) MUST FAIL!
        self.assertFalse(out["2000N_250mm"].final_state["am_pcr_r5_fits_build_volume"])
        self.assertFalse(out["2000N_250mm"].gate_report.by_id("GATE-07-02").passed)
        self.assertFalse(out["2000N_250mm"].gate_report.by_id("GATE-07-09").passed)

        # Upgraded to 400 mm printer + pre-distortion compensation -> BOTH GATE-07-02 & GATE-07-09 PASS!
        self.assertTrue(out["2000N_400mm_predist"].final_state["am_pcr_r5_fits_build_volume"])
        self.assertTrue(out["2000N_400mm_predist"].gate_report.by_id("GATE-07-02").passed)
        self.assertTrue(out["2000N_400mm_predist"].gate_report.by_id("GATE-07-09").passed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
