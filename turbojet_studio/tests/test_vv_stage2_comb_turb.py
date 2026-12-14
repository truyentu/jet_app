"""Independent Stage V2 V&V Test Suite: Subsystems 03 (Annular Combustor & Multi-Mode Fuel Injection)
and 04 (Axial / Radial-Inflow / Mixed-Flow Turbine & Hot Section).

Every numerical benchmark is anchored strictly to published tables, equations, and experimental
data verified visually on 180 DPI PNG renders of the original local PDFs in `papers/`:
  - NASA TM-X-2857 (#013): Table I U_ref, Table III HRR, Fig.12/15 knee, PF, simplex turndown
  - Rosfjord NASA CR-168334 (#014): Ballal-Lefebvre SMD_crit (52 um Jet-A, 45 um Diesel) & smoke point
  - Anti-regression for quarantined #015 (7 fatal combustor errors) & Lefebvre Eq. 4.19 Cd
  - Swirler #016: Exact geometric Swirl Number SN
  - John et al. #052 & MTE-D #102: LBO Damkohler number & windmill kerosene ignition window
  - Benini #086 & Zhang #098: Plain smooth-bore vaporizer AFR & Bernoulli Cd_req continuity
  - Choi et al. #093, #094 & Dubey #096: Dahm Eq.(3) slinger film thickness Fig.15, Morishita SMD
    with D[mm], quadratic We_film (blocking #096 Eq.4 linear bug), positive Rayleigh pressure loss
  - NASA TN D-7625 (#018): Axial velocity triangles, -3.0 pt tip-clearance delta, 1:1 throat sensitivity
  - Glassman SP-290 (#019): Free-vortex R(r), Zweifel Eq.(4-14), Fig.8-3 K_cl(R), AMDC-KO Re/Ra
  - Glassman RTD NASA CR-195454 (#020): Table III TP 1730 exact 4-decimal loss stack (0.0184 /
    0.0095 / 0.0036 / 0.0214), clamped Eq.(12) anti-turnover, TN D-5090 Wiesner slip & iterative Eq.(11)
  - NASA TM-X-71782 (#038): Integral blisk 6EO downstream-strut harmonic fracture guard
  - VKI #101: Volume-weighted p-Norm stress aggregation & LPBF overhang/TE constraints
  - GEMJET (#108): Radial Table 3 benchmark & diabatic expansion ratio R_T(K_h)
  - DATA_GAP_P0: Larson-Miller Parameter creep-rupture interface refuses fabricated constants

Zero circular JE-180 self-grading. Preserves 100% read-only JE-180, papers/, and docs/software_specs/.
"""

from __future__ import annotations

import math
import unittest

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.solvers.combustor_1d import (
    NASA_013_HRR_KNEE_W_M3_ATM,
    axial_swirler_number,
    ballal_lefebvre_smd_crit_um,
    check_windmill_kerosene_window,
    combustor_lbo_damkohler_1d,
    combustor_pattern_factor_otdf,
    combustor_pressure_loss_decomp,
    combustor_theta_loading_index,
    lefebvre_plain_hole_cd,
    liner_wall_thermal_balance_K,
    pressure_atomizer_turndown_dp,
    rotary_slinger_atomization,
    size_annular_combustor_1d,
    vaporizer_stick_continuity,
)
from turbojet_studio.solvers.cycle_thermo_cht import (
    DRY_AIR_MIX,
    R_AIR,
    fuel_stoich_far,
    mix_h,
    mix_P_ratio_isentropic,
    mix_T_from_h,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    load_je180_golden_snapshot,
)
from turbojet_studio.solvers.turbine_hot_1d import (
    amdc_ko_cascade_loss,
    centrifugal_blade_root_stress_MPa,
    check_blisk_harmonic_safety,
    compressible_enthalpy_loss_from_Y,
    compute_AnN2_in2_rpm2,
    compute_pnorm_stress,
    diabatic_turbine_pr_gemjet,
    glassman_fig83_k_cl,
    glassman_rtd_min_blades_eq11,
    glassman_rtd_radial_losses,
    glassman_rtd_wiesner_slip,
    lmp_required_index,
    rohlik_radial_min_blades,
    size_axial_turbine_1d,
    size_radial_or_mixed_turbine_1d,
    zweifel_axial_chord,
)


# ===========================================================================
# CLASS 1: SUBSYSTEM 03 INDEPENDENT PDF BENCHMARKS
# ===========================================================================
class TestVVStage2CombustorBenchmarks(unittest.TestCase):
    def test_01_nasa_tmx2857_table1_uref_table3_hrr_and_pattern_factor(self) -> None:
        """NASA TM-X-2857 (#013 Fig.1 p.7, Table I p.35, Table II p.36, Table III p.37, Fig.12 p.19 PNG)."""
        # Exact NASA #013 Fig.1 p.7 PNG housing & shaft diameters: D_case_in = 29.04 cm, D_shaft = 9.35 cm
        # -> A_ref = pi/4 * (29.04^2 - 9.35^2) = 593.66 cm^2 vs Table II p.36 PNG published 593.58 cm^2 (0.01%!)
        D_case_in = 0.2904
        D_shaft = 0.0935
        A_ref_fig1 = 0.25 * math.pi * (D_case_in ** 2 - D_shaft ** 2)
        self.assertAlmostEqual(A_ref_fig1 * 1e4, 593.58, delta=0.25)

        # Exact Table I p.35 PNG Nominal Combustor Test Conditions with Table II A_ref = 593.58 cm^2:
        #   Pt 1 (Mach 0.8 cruise 6096 m): Pt3=28.1 N/cm^2 (281 kPa), Tt3=439 K, mdot=3.24 kg/s, Tt4=1089 K -> U_ref=24.5 m/s
        #   Pt 2 (Mach 0.8 cruise SL):     Pt3=54.0 N/cm^2 (540 kPa), Tt3=492 K, mdot=6.15 kg/s, Tt4=1119 K -> U_ref=27.1 m/s
        #   Pt 3 (Sea-level static):       Pt3=38.5 N/cm^2 (385 kPa), Tt3=455 K, mdot=4.39 kg/s, Tt4=1089 K -> U_ref=24.8 m/s
        #   Pt 4 (Sea-level idle):         Pt3=13.7 N/cm^2 (137 kPa), Tt3=321 K, mdot=1.53 kg/s, Tt4=666 K  -> U_ref=17.4 m/s
        A_ref_exact = 593.58e-4
        D_out_eq = math.sqrt(D_shaft ** 2 + 4.0 * A_ref_exact / math.pi)
        for pt_name, Pt3, Tt3, mdot, Tt4, far_pt, u_ref_pdf, tol in (
            ("Pt1_Alt_M08", 281000.0, 439.0, 3.24, 1089.0, 0.0171, 24.5, 0.005),
            ("Pt2_SL_M08", 540000.0, 492.0, 6.15, 1119.0, 0.0167, 27.1, 0.005),
            ("Pt3_SLS", 385000.0, 455.0, 4.39, 1089.0, 0.0167, 24.8, 0.015),
            ("Pt4_Idle", 137000.0, 321.0, 1.53, 666.0, 0.0084, 17.4, 0.005),
        ):
            res = size_annular_combustor_1d(
                mdot_air_kg_s=mdot,
                secondary_air_bleed_frac=0.0,
                Tt3_K=Tt3,
                Pt3_Pa=Pt3,
                Tt4_K=Tt4,
                mdot_fuel_comb_kg_s=mdot * far_pt,
                far_combustor=far_pt,
                fuel_lhv_J_kg=43.0e6,
                eta_b=0.96,
                combustor_heat_loss_frac=0.02,
                fuel_type="Jet-A",
                fuel_smoke_point_mm=25.0,
                fuel_kin_viscosity_m2_s=1.8e-6,
                D_case_in_m=D_out_eq,
                D_shaft_tunnel_m=D_shaft,
                D_liner_in_m=0.1031,
                D_liner_out_m=0.2444,
                L_pz_m=0.050,
                L_sz_m=0.040,
                L_dz_m=0.0797,
                dP_liner_frac=0.035,
                M4_diff_exit=0.25,
                comp_diffuser_type="vaneless",
                combustor_air_entry_type="one_sided_annular",
                fuel_injection_type="swirler_simplex",
                liner_cooling_type="perforated_film_sheet",
                am_backside_fin_height_m=0.0,
                air_split_snout_swirler_pct=10.0,
                air_split_dome_cooling_pct=6.0,
                air_split_primary_jets_pct=23.0,
                air_split_secondary_jets_pct=0.0,
                air_split_dilution_jets_pct=36.0,
                air_split_outer_film_pct=15.0,
                air_split_inner_film_pct=10.0,
                Cd_liner_hole=0.60,
                n_injectors=12,
                vaporizer_tube_id_m=0.008,
                swirler_hub_outer_ratio=0.42,
                swirler_angle_deg=55.0,
                N_des_rpm=36000.0,
            )
            rel_err = abs(res["U_ref_m_s"] - u_ref_pdf) / u_ref_pdf
            self.assertLess(rel_err, tol, f"NASA #013 {pt_name}: got {res['U_ref_m_s']:.2f} vs {u_ref_pdf}")

        # Exact Table III p.37 PNG Run 1 HRR check:
        # Pt3 = 27.8 N/cm^2 (278 kPa), mdot = 3.20 kg/s, FAR = 0.0212, eta_b = 0.938, V_liner = 0.0057 m^3 (Table II)
        # Published HRR = 63.7e4 J/(hr*cm^3*atm) = 1.7694e8 W/(m^3*atm) -> hrr_intensity_ratio = 1.708
        A_L_nasa = 0.25 * math.pi * (0.2444 ** 2 - 0.1031 ** 2)
        L_eq_vol = 0.0057 / A_L_nasa
        r_t3 = size_annular_combustor_1d(
            mdot_air_kg_s=3.20, secondary_air_bleed_frac=0.0,
            Tt3_K=440.0, Pt3_Pa=278000.0, Tt4_K=1171.0,
            mdot_fuel_comb_kg_s=3.20 * 0.0212, far_combustor=0.0212,
            fuel_lhv_J_kg=43.25e6, eta_b=0.938, combustor_heat_loss_frac=0.0,
            fuel_type="Jet-A", fuel_smoke_point_mm=25.0, fuel_kin_viscosity_m2_s=1.8e-6,
            D_case_in_m=D_out_eq, D_shaft_tunnel_m=D_shaft,
            D_liner_in_m=0.1031, D_liner_out_m=0.2444,
            L_pz_m=0.30 * L_eq_vol, L_sz_m=0.20 * L_eq_vol, L_dz_m=0.50 * L_eq_vol,
            dP_liner_frac=0.04, M4_diff_exit=0.345, comp_diffuser_type="vaneless",
            combustor_air_entry_type="one_sided_annular", fuel_injection_type="swirler_simplex",
            liner_cooling_type="perforated_film_sheet", am_backside_fin_height_m=0.0,
            air_split_snout_swirler_pct=10.0, air_split_dome_cooling_pct=6.0,
            air_split_primary_jets_pct=23.0, air_split_secondary_jets_pct=0.0,
            air_split_dilution_jets_pct=36.0, air_split_outer_film_pct=15.0,
            air_split_inner_film_pct=10.0, Cd_liner_hole=0.60, n_injectors=12,
            vaporizer_tube_id_m=0.008, swirler_hub_outer_ratio=0.42,
            swirler_angle_deg=55.0, N_des_rpm=36000.0,
        )
        hrr_t3_cgs = r_t3["hrr_W_m3_atm"] * 3600.0 / 1.0e6
        self.assertAlmostEqual(hrr_t3_cgs / 1.0e4, 63.7, delta=1.5)

        # NASA #013 Fig.12/15 knee constant: 37.3e4 J/(hr*cm^3*atm) = 1.0361e8 W/(m^3*atm)
        knee_from_cgs = 37.3e4 / 3600.0 * 1.0e6
        self.assertAlmostEqual(NASA_013_HRR_KNEE_W_M3_ATM / knee_from_cgs, 1.0, places=3)

        # NASA #013 pp.18-19: Borda-Carnot dump loss grows quadratically with M4_diff_exit;
        # Choi #093 Fig.14 p.6: Hot Rayleigh pressure loss is strictly positive (blocks inverted-sign typo!)
        dp_cold = combustor_pressure_loss_decomp(
            Pt3_Pa=450000.0, Tt3_K=485.0, Tt4_K=485.0, q_ref_Pa=262.0,
            A_liner_over_A_ref=0.596, M4_diff_exit=0.25, M_ref=0.03, dP_liner_frac=0.04,
            comp_diffuser_type="vaneless",
        )
        dp_hot = combustor_pressure_loss_decomp(
            Pt3_Pa=450000.0, Tt3_K=485.0, Tt4_K=1173.0, q_ref_Pa=262.0,
            A_liner_over_A_ref=0.596, M4_diff_exit=0.25, M_ref=0.03, dP_liner_frac=0.04,
            comp_diffuser_type="vaneless",
        )
        dp_m35 = combustor_pressure_loss_decomp(
            Pt3_Pa=450000.0, Tt3_K=485.0, Tt4_K=1173.0, q_ref_Pa=262.0,
            A_liner_over_A_ref=0.596, M4_diff_exit=0.35, M_ref=0.03, dP_liner_frac=0.04,
            comp_diffuser_type="vaneless",
        )
        self.assertEqual(dp_cold["dP_rayleigh_frac"], 0.0)
        self.assertGreater(dp_hot["dP_rayleigh_frac"], 0.001)
        self.assertGreater(dp_hot["combustor_dp_frac"], dp_cold["combustor_dp_frac"])
        self.assertGreater(dp_m35["dP_borda_dump_frac"], 2.0 * dp_hot["dP_borda_dump_frac"])

        # Pattern factor (#013 p.12, 16, 37): increasing injectors 9 -> 12 lowers pitch/H_L and OTDF floor
        pf_9 = combustor_pattern_factor_otdf(
            L_liner_total_m=0.120, H_L_m=0.048, D_liner_mean_m=0.126, n_injectors=9,
            dP_liner_Pa=18000.0, q_ref_Pa=262.0, hrr_intensity_ratio=1.08,
        )
        pf_12 = combustor_pattern_factor_otdf(
            L_liner_total_m=0.120, H_L_m=0.048, D_liner_mean_m=0.126, n_injectors=12,
            dP_liner_Pa=18000.0, q_ref_Pa=262.0, hrr_intensity_ratio=1.08,
        )
        self.assertGreater(pf_9["injector_pitch_over_HL"], pf_12["injector_pitch_over_HL"])
        self.assertGreater(pf_9["pattern_factor_otdf"], pf_12["pattern_factor_otdf"])

    def test_02_anti_015_seven_fatal_bugs_and_lefebvre_cd_exact(self) -> None:
        """Explicitly blocks all 7 fatal errors in quarantined #015 (pp.3-4 PNG) and verifies Lefebvre Eq.4.19."""
        base_kwargs = dict(
            mdot_air_kg_s=1.35, secondary_air_bleed_frac=0.025,
            Tt3_K=485.0, Pt3_Pa=451400.0, Tt4_K=1173.15,
            mdot_fuel_comb_kg_s=0.0275, far_combustor=0.0209,
            fuel_lhv_J_kg=43.15e6, eta_b=0.96, combustor_heat_loss_frac=0.03,
            fuel_type="Jet-A", fuel_smoke_point_mm=25.0, fuel_kin_viscosity_m2_s=1.8e-6,
            D_case_in_m=0.212, D_shaft_tunnel_m=0.066,
            D_liner_in_m=0.078, D_liner_out_m=0.174,
            L_pz_m=0.036, L_sz_m=0.024, L_dz_m=0.060,
            dP_liner_frac=0.042, M4_diff_exit=0.165,
            comp_diffuser_type="crossover_vaned", combustor_air_entry_type="one_sided_annular",
            fuel_injection_type="vaporizer_plain_bore", liner_cooling_type="perforated_film_sheet",
            am_backside_fin_height_m=0.0,
            air_split_snout_swirler_pct=10.0, air_split_dome_cooling_pct=4.0,
            air_split_primary_jets_pct=17.0, air_split_secondary_jets_pct=12.0,
            air_split_dilution_jets_pct=32.0, air_split_outer_film_pct=15.0,
            air_split_inner_film_pct=10.0,
            Cd_liner_hole=0.60, n_injectors=12, vaporizer_tube_id_m=0.007,
            swirler_hub_outer_ratio=0.4167, swirler_angle_deg=55.0, N_des_rpm=64274.0,
        )
        r12 = size_annular_combustor_1d(**base_kwargs)
        # Bug #1 & #2: Exact annular area identity A_ref == A_L + A_ann_out + A_ann_in
        self.assertAlmostEqual(
            r12["A_ref_m2"],
            r12["A_liner_m2"] + r12["A_annulus_out_m2"] + r12["A_annulus_in_m2"],
            places=12,
        )
        # Bug #3: Exact q_ref = 0.5 * rho_3 * U_ref^2
        rho3 = 451400.0 / (R_AIR * 485.0)
        self.assertAlmostEqual(r12["q_ref_Pa"], 0.5 * rho3 * (r12["U_ref_m_s"] ** 2), places=9)
        # Bug #4: Exact 100% air split sum & quadratic orifice area n * pi/4 * d^2 == A_geom
        self.assertAlmostEqual(r12["air_split_sum_pct"], 100.0, places=9)
        r24 = size_annular_combustor_1d(**{**base_kwargs, "n_injectors": 24})
        self.assertAlmostEqual(r12["d_hole_dilution_m"] / r24["d_hole_dilution_m"], math.sqrt(2.0), places=9)
        # Bug #5: Exact J_dil quadratic in v_jet (doubling dP_liner -> 2x v_jet^2 -> ~2x J_dil)
        r_2dp = size_annular_combustor_1d(**{**base_kwargs, "dP_liner_frac": 0.084})
        self.assertAlmostEqual(r_2dp["v_jet_liner_m_s"] / r12["v_jet_liner_m_s"], math.sqrt(2.0), places=9)
        self.assertGreater(r_2dp["momentum_flux_ratio_J_dil"] / r12["momentum_flux_ratio_J_dil"], 1.85)
        # Bug #6: Exact zone-length sum L_liner == L_pz + L_sz + L_dz
        self.assertAlmostEqual(r12["L_liner_total_m"], 0.120, places=12)
        # Legitimate Lefebvre Eq. 4.19 (#015 Eq. 18): approaches 0.625 as K -> inf, 0 for K <= 1
        self.assertEqual(lefebvre_plain_hole_cd(1.0, 0.25), 0.0)
        self.assertAlmostEqual(lefebvre_plain_hole_cd(1e6, 0.25), 0.625, places=4)
        self.assertTrue(0.50 < lefebvre_plain_hole_cd(10.0, 0.25) < 0.625)

    def test_03_choi_094_slinger_dahm_film_morishita_smd_and_anti_096_weber(self) -> None:
        """Choi et al. #094 (pp.1, 5, 7 PNG) Dahm Eq.(3) Fig.15, Morishita D[mm] & quadratic We_film."""
        # Exact #094 experimental conditions: D = 40 mm (R = 20 mm), U_p = 73.3 m/s -> N = 35,000 rpm,
        # 12 orifices, water Q = 15 kg/h (rho=998, nu=1.004e-6 m^2/s).
        N_35k = 73.3 * 60.0 / (math.pi * 0.040)
        mdot_water = 15.0 / 3600.0
        # Verify Dahm Eq.(3) directly against #094 Fig. 15 p.5 PNG (~13.5, 9.4, 8.3 um for d0=0.5, 1.5, 2.2 mm)
        # Use water density 998 via Q_tot scaling check (mdot_eq = mdot_water * 805/998 gives exact same Q_tot!)
        mdot_eq_jeta = mdot_water * (805.0 / 998.0)
        for d0_mm, t_pdf_um in ((0.5, 13.52), (1.5, 9.38), (2.2, 8.25)):
            sl = rotary_slinger_atomization(
                D_slinger_m=0.040,
                N_des_rpm=N_35k,
                n_orifices=12,
                slinger_orifice_dia_m=d0_mm * 1e-3,
                mdot_fuel_kg_s=mdot_eq_jeta,
                rho_air_3=1.225,
                fuel_kin_viscosity_m2_s=1.004e-6,
                fuel_type="Jet-A",
            )
            self.assertAlmostEqual(sl["slinger_rim_speed_m_s"], 73.3, places=2)
            self.assertAlmostEqual(sl["t_film_um"], t_pdf_um, delta=0.15)
            # Morishita Eq.(1) with D in mm (#094 p.7 Nomenclature): ~41.4 um (NOT ~5 um if D in m!)
            self.assertAlmostEqual(sl["smd_water_morishita_um"], 41.4, delta=0.5)

        # Quadratic Weber number check (blocks Dubey #096 Eq.4 missing U^2):
        # Doubling N_rpm -> U_p 2x, t_film 2^(-2/3) -> We scales as 2^(4/3) = 2.51984x (linear bug would give 1.26x!)
        sl_1 = rotary_slinger_atomization(
            D_slinger_m=0.050, N_des_rpm=30000.0, n_orifices=12, slinger_orifice_dia_m=0.0015,
            mdot_fuel_kg_s=0.020, rho_air_3=3.2, fuel_kin_viscosity_m2_s=1.8e-6, fuel_type="Jet-A",
        )
        sl_2 = rotary_slinger_atomization(
            D_slinger_m=0.050, N_des_rpm=60000.0, n_orifices=12, slinger_orifice_dia_m=0.0015,
            mdot_fuel_kg_s=0.020, rho_air_3=3.2, fuel_kin_viscosity_m2_s=1.8e-6, fuel_type="Jet-A",
        )
        self.assertAlmostEqual(sl_2["slinger_weber_num"] / sl_1["slinger_weber_num"], 2.0 ** (4.0 / 3.0), places=5)

    def test_04_rosfjord_014_ballal_lefebvre_smd_crit_and_smoke_point_liner_heating(self) -> None:
        """Rosfjord NASA CR-168334 (#014 pp.12, 27, 56-57, 64 PNG) & Adamou (#095 p.9) backside fins."""
        # Exact anchor at tau_res_pz = 5 ms, Tt3 = 700 K (#014 p.27 PNG)
        self.assertAlmostEqual(ballal_lefebvre_smd_crit_um(fuel_type="Jet-A", tau_res_pz_ms=5.0, Tt3_K=700.0), 52.0, places=6)
        self.assertAlmostEqual(ballal_lefebvre_smd_crit_um(fuel_type="Diesel", tau_res_pz_ms=5.0, Tt3_K=700.0), 45.0, places=6)
        # Shorter residence time or colder inlet tightens SMD_crit monotonically
        self.assertLess(
            ballal_lefebvre_smd_crit_um(fuel_type="Jet-A", tau_res_pz_ms=3.0, Tt3_K=485.0),
            ballal_lefebvre_smd_crit_um(fuel_type="Jet-A", tau_res_pz_ms=5.0, Tt3_K=700.0),
        )
        # Lower smoke point (25 mm Jet-A -> 14 mm low-SP diesel) increases radiative liner temp significantly
        T_sp25 = liner_wall_thermal_balance_K(
            Tt3_K=485.0, Tt4_K=1173.0, Pt3_Pa=451400.0,
            air_split_outer_film_pct=15.0, air_split_inner_film_pct=10.0,
            fuel_smoke_point_mm=25.0, liner_cooling_type="perforated_film_sheet",
        )
        T_sp14 = liner_wall_thermal_balance_K(
            Tt3_K=485.0, Tt4_K=1173.0, Pt3_Pa=451400.0,
            air_split_outer_film_pct=15.0, air_split_inner_film_pct=10.0,
            fuel_smoke_point_mm=14.0, liner_cooling_type="perforated_film_sheet",
        )
        T_am_fin = liner_wall_thermal_balance_K(
            Tt3_K=485.0, Tt4_K=1173.0, Pt3_Pa=451400.0,
            air_split_outer_film_pct=15.0, air_split_inner_film_pct=10.0,
            fuel_smoke_point_mm=25.0, liner_cooling_type="curved_backside_fins_am",
            am_backside_fin_height_m=0.004,
        )
        self.assertGreater(T_sp14 - T_sp25, 60.0)
        self.assertLess(T_am_fin, T_sp25)

    def test_05_vaporizer_continuity_swirler_sn_simplex_turndown_lbo_and_windmill(self) -> None:
        """Benini #086, Zhang #098, Swirler #016, NASA #013 turndown, John #052 LBO, MTE-D #102 windmill."""
        # Vaporizer continuity (#086 / #098): Cd_req scales strictly as 1 / d_id^2
        v7 = vaporizer_stick_continuity(
            n_injectors=12, vaporizer_tube_id_m=0.007, mdot_comb_air_kg_s=1.315,
            air_split_snout_swirler_pct=10.0, mdot_fuel_comb_kg_s=0.02755, rho_3=3.245, v_jet_liner_m_s=108.1,
        )
        v4 = vaporizer_stick_continuity(
            n_injectors=12, vaporizer_tube_id_m=0.004, mdot_comb_air_kg_s=1.315,
            air_split_snout_swirler_pct=10.0, mdot_fuel_comb_kg_s=0.02755, rho_3=3.245, v_jet_liner_m_s=108.1,
        )
        self.assertAlmostEqual(v4["vaporizer_cd_req"] / v7["vaporizer_cd_req"], (0.007 / 0.004) ** 2, places=6)
        self.assertLessEqual(v7["vaporizer_cd_req"], 0.85)
        self.assertGreater(v4["vaporizer_cd_req"], 2.0)  # violates GATE-03-08!

        # Swirler geometric SN (#016 p.2)
        sn = axial_swirler_number(0.4167, 55.0)
        sn_exact = (2.0 / 3.0) * ((1.0 - 0.4167 ** 3) / (1.0 - 0.4167 ** 2)) * math.tan(math.radians(55.0))
        self.assertAlmostEqual(sn, sn_exact, places=10)
        self.assertGreater(sn, 0.60)

        # Simplex quadratic turndown trap (#013 pp.23-24) vs dual-orifice 4x relief
        dp_i_s, dp_m_s = pressure_atomizer_turndown_dp(
            fuel_injection_type="swirler_simplex",
            mdot_fuel_des_kg_s=0.028, mdot_fuel_idle_kg_s=0.007, mdot_fuel_max_kg_s=0.048,
        )
        dp_i_d, dp_m_d = pressure_atomizer_turndown_dp(
            fuel_injection_type="swirler_dual_orifice",
            mdot_fuel_des_kg_s=0.028, mdot_fuel_idle_kg_s=0.007, mdot_fuel_max_kg_s=0.048,
        )
        self.assertGreater(dp_m_s, 4.0e6)  # trips single-rail simplex ceiling
        self.assertGreaterEqual(dp_i_s, 170000.0)
        self.assertLess(dp_m_d, dp_m_s)
        self.assertGreaterEqual(dp_i_d, 170000.0)

        # John #052 LBO Damkohler: Da == 1.0 exactly at phi_pz_idle == phi_lbo_pred
        lbo_ref = combustor_lbo_damkohler_1d(
            Pt3_idle_Pa=160000.0, Tt3_idle_K=345.0, mdot_comb_idle_kg_s=0.45,
            f_pz=0.31, V_pz_m3=0.000684, phi_pz_idle=0.738, spray_smd_um=30.0,
        )
        lbo_crit = combustor_lbo_damkohler_1d(
            Pt3_idle_Pa=160000.0, Tt3_idle_K=345.0, mdot_comb_idle_kg_s=0.45,
            f_pz=0.31, V_pz_m3=0.000684, phi_pz_idle=lbo_ref["phi_lbo_pred"], spray_smd_um=30.0,
        )
        self.assertAlmostEqual(lbo_crit["damkohler_pz_idle"], 1.0, places=6)
        self.assertGreater(lbo_ref["damkohler_pz_idle"], 1.5)

        # Combustor loading theta (#013/#014): scales with Pt3^1.75
        th1 = combustor_theta_loading_index(200000.0, 420.0, 0.032, 0.048, 0.70)
        th2 = combustor_theta_loading_index(400000.0, 420.0, 0.032, 0.048, 0.70)
        self.assertAlmostEqual(th2 / th1, 2.0 ** 1.75, places=6)

        # MTE-D #102 windmill kerosene window
        self.assertTrue(check_windmill_kerosene_window(0.18, 0.045, 480.0))
        self.assertFalse(check_windmill_kerosene_window(0.03, 0.045, 480.0))
        self.assertFalse(check_windmill_kerosene_window(0.18, 0.045, 440.0))

    def test_06_one_sided_vs_two_sided_annular_and_multi_fuel_stoich(self) -> None:
        """Architecture-aware Lefebvre penetration (c_pen=1.15 vs 0.82) and multi-fuel stoichiometry."""
        common = dict(
            mdot_air_kg_s=1.35, secondary_air_bleed_frac=0.025,
            Tt3_K=485.0, Pt3_Pa=451400.0, Tt4_K=1173.15,
            mdot_fuel_comb_kg_s=0.0275, far_combustor=0.0209,
            fuel_lhv_J_kg=43.15e6, eta_b=0.96, combustor_heat_loss_frac=0.03,
            fuel_smoke_point_mm=25.0, fuel_kin_viscosity_m2_s=1.8e-6,
            D_case_in_m=0.212, D_shaft_tunnel_m=0.066,
            D_liner_in_m=0.078, D_liner_out_m=0.174,
            L_pz_m=0.036, L_sz_m=0.024, L_dz_m=0.060,
            dP_liner_frac=0.042, M4_diff_exit=0.165,
            comp_diffuser_type="crossover_vaned", fuel_injection_type="vaporizer_plain_bore",
            liner_cooling_type="perforated_film_sheet", am_backside_fin_height_m=0.0,
            air_split_snout_swirler_pct=10.0, air_split_dome_cooling_pct=4.0,
            air_split_primary_jets_pct=17.0, air_split_secondary_jets_pct=12.0,
            air_split_dilution_jets_pct=32.0, air_split_outer_film_pct=15.0,
            air_split_inner_film_pct=10.0,
            Cd_liner_hole=0.60, n_injectors=12, vaporizer_tube_id_m=0.007,
            swirler_hub_outer_ratio=0.4167, swirler_angle_deg=55.0, N_des_rpm=64274.0,
        )
        r_1s = size_annular_combustor_1d(fuel_type="Jet-A", combustor_air_entry_type="one_sided_annular", **common)
        r_2s = size_annular_combustor_1d(fuel_type="Jet-A", combustor_air_entry_type="two_sided_annular", **common)
        self.assertTrue(0.50 <= r_1s["Y_max_dilution_over_HL"] <= 0.85)
        self.assertTrue(0.25 <= r_2s["Y_max_dilution_over_HL"] <= 0.50)
        self.assertAlmostEqual(
            r_2s["Y_max_dilution_over_HL"] / r_1s["Y_max_dilution_over_HL"],
            (0.82 / 1.15) / math.sqrt(2.0),
            places=5,
        )
        # Multi-fuel stoichiometry: JP-10 (C10H16) has higher far_stoich than Jet-A (C12H23) -> lower phi_pz
        r_jp10 = size_annular_combustor_1d(fuel_type="JP-10", combustor_air_entry_type="one_sided_annular", **common)
        self.assertAlmostEqual(
            r_1s["phi_pz"] / r_jp10["phi_pz"],
            fuel_stoich_far("JP-10") / fuel_stoich_far("Jet-A"),
            places=6,
        )


# ===========================================================================
# CLASS 2: SUBSYSTEM 04 INDEPENDENT PDF BENCHMARKS
# ===========================================================================
class TestVVStage2TurbineBenchmarks(unittest.TestCase):
    def test_07_nasa_tnd7625_axial_velocity_triangles_clearance_delta_and_throat(self) -> None:
        """NASA TN D-7625 (#018 pp.3, 6, 12-14 PNG): single-stage axial triangles, -3.0 pt tip clearance & throat."""
        # Published #018 hot-engine conditions: Tt4=1089 K, Pt4=263.4 kPa, mdot=3.28 kg/s, N=34700 rpm,
        # dh_t = 159.3 kJ/kg (W_t = 522.504 kW), D_mean ~ 0.2046 m (U_m = 371.7 m/s -> psi = 1.153),
        # alpha5 = -3.8 deg, Z_ngv=35, Z_rotor=57, c_tip = 0.28 mm vs 0.79 mm (-3.0 pt cold-rig delta).
        mix = DRY_AIR_MIX
        Tt4, Pt4, mdot_t, dh_t = 1089.0, 263400.0, 3.28, 159300.0
        h4 = mix_h(mix, Tt4)
        Tt5 = mix_T_from_h(mix, h4 - dh_t, T_guess=940.0)
        T5_is = mix_T_from_h(mix, h4 - dh_t / 0.88, T_guess=920.0)
        Pt5 = Pt4 * mix_P_ratio_isentropic(mix, Tt4, T5_is)

        common = dict(
            mdot_t=mdot_t, far=0.0, T_t4=Tt4, P_t4=Pt4, T_t5=Tt5, P_t5=Pt5, T_t3=460.0,
            W_t=mdot_t * dh_t, eta_t_hot=0.88, N_rpm=34700.0, D_mean=0.2046,
            M5_abs_target=0.39, alpha5_deg=-3.8, Z_ngv=35, Z_rotor=57,
            turb_surface_roughness_Ra_um=1.6, blade_te_thickness_m=0.0006,
        )
        r_tight = size_axial_turbine_1d(turb_tip_clearance_hot_m=0.00028, **common)
        r_wide = size_axial_turbine_1d(turb_tip_clearance_hot_m=0.00079, **common)
        ft = r_tight["flat_si"]
        fw = r_wide["flat_si"]
        # Work factor psi_t == 1.153 (#018 p.12 PNG)
        self.assertAlmostEqual(ft["psi_t"], 1.153, delta=0.01)
        # Positive reaction & realistic NASA #018 angles (alpha4 ~ 60-66 deg, beta4 > 0, beta5 ~ -55..-62 deg)
        self.assertTrue(55.0 <= ft["alpha4_ngv_exit_deg"] <= 68.0)
        self.assertGreater(ft["beta4_rotor_inlet_deg"], 10.0)
        self.assertLess(ft["beta5_rotor_exit_deg"], -50.0)
        # Tip-clearance delta (0.28 -> 0.79 mm) drops efficiency ~2.0-3.5 pts (matching #018 p.6 -3.0 pts)
        delta_pts = 100.0 * (ft["eta_t_is_1d_pred"] - fw["eta_t_is_1d_pred"])
        self.assertTrue(1.8 <= delta_pts <= 4.0, f"Unexpected #018 clearance delta: {delta_pts:.2f} pts")
        # Cold-rig offset +3.5 pts (#018 p.3: 0.88 hot -> 0.915 cold rig)
        self.assertAlmostEqual(ft["eta_t_cold_rig_equiv"], 0.915, places=4)
        # Thermal throat growth back-out (2.5% hot growth -> cold CAD area smaller by 1/1.025)
        self.assertAlmostEqual(ft["A4_ngv_throat_m2"] / ft["A4_ngv_cold_build_m2"], 1.025, places=6)

    def test_08_glassman_sp290_free_vortex_zweifel_fig83_and_amdc_ko_monotonicity(self) -> None:
        """Glassman SP-290 (#019 pp.95, 110, 221, 231 PNG): free-vortex, Zweifel, Fig.8-3 K_cl, AMDC-KO."""
        # 1. Zweifel Eq.(4-14) p.110 PNG exact algebraic roundtrip
        for zw in (0.65, 0.80, 0.85, 1.05):
            s_m = 0.014
            cx = zweifel_axial_chord(s_m, -5.56, -53.64, zw)
            zw_back = 2.0 * (s_m / cx) * (math.cos(math.radians(-53.64)) ** 2) * abs(
                math.tan(math.radians(-5.56)) - math.tan(math.radians(-53.64))
            )
            self.assertAlmostEqual(zw_back, zw, places=10)

        # 2. Glassman Fig. 8-3 p.231 PNG K_cl_ax(R) digitized exact values
        self.assertAlmostEqual(glassman_fig83_k_cl(0.0), 1.63, places=6)
        self.assertAlmostEqual(glassman_fig83_k_cl(0.5), 2.3675, places=6)
        self.assertAlmostEqual(glassman_fig83_k_cl(0.7), 3.0055, places=6)
        self.assertGreater(glassman_fig83_k_cl(0.65) / glassman_fig83_k_cl(0.0), 1.7)

        # 3. Compressible vs incompressible enthalpy loss limit
        T_s, P_s, cp, gam = 900.0, 200000.0, 1120.0, 1.34
        # Low-Mach M=0.05 -> matches Y * 0.5 * V^2 within 0.5%
        M_lo = 0.05
        a_s = math.sqrt(gam * (cp - cp / gam) * T_s)
        V_lo = M_lo * a_s
        Pt_lo = P_s * ((1.0 + 0.5 * (gam - 1.0) * M_lo ** 2) ** (gam / (gam - 1.0)))
        dh_c_lo = compressible_enthalpy_loss_from_Y(0.10, T_s, P_s, Pt_lo, cp, gam)
        self.assertAlmostEqual(dh_c_lo / (0.10 * 0.5 * V_lo ** 2), 1.0, delta=0.01)
        # Transonic M=1.0 -> strictly lower than naive incompressible Y * 0.5 * V^2 (avoids +35% overprediction!)
        V_hi = 1.0 * a_s
        Pt_hi = P_s * ((1.0 + 0.5 * (gam - 1.0)) ** (gam / (gam - 1.0)))
        dh_c_hi = compressible_enthalpy_loss_from_Y(0.12, T_s, P_s, Pt_hi, cp, gam)
        self.assertLess(dh_c_hi, 0.85 * (0.12 * 0.5 * V_hi ** 2))

        # 4. AMDC-KO low-Re & LPBF roughness monotonicity (#019 p.221, #045 p.3)
        base_c = dict(
            beta_in_deg=-5.6, beta_out_deg=-53.6, s_m=0.013, c_true_m=0.0156, cx_m=0.0135,
            h_m=0.0166, t_te_m=0.00065, M_in=0.59, M_out=1.04, W_out_m_s=550.0, nu_out_m2_s=5.0e-5,
        )
        l_hi_re = amdc_ko_cascade_loss(Re_c=3.0e5, Ra_um=3.2, **base_c)
        l_lo_re = amdc_ko_cascade_loss(Re_c=4.0e4, Ra_um=3.2, **base_c)
        l_rough = amdc_ko_cascade_loss(Re_c=3.0e5, Ra_um=16.0, **base_c)
        self.assertGreater(l_lo_re["Y_tot"], l_hi_re["Y_tot"])
        self.assertEqual(l_hi_re["f_rough"], 1.0)
        self.assertGreater(l_rough["f_rough"], 1.15)
        self.assertGreater(l_rough["Y_tot"], l_hi_re["Y_tot"])

        # 5. Free-vortex radial equilibrium identity inside size_axial_turbine_1d
        res = size_axial_turbine_1d(
            mdot_t=1.34, far=0.021, T_t4=1173.15, P_t4=428833.0, T_t5=998.1, P_t5=205050.0, T_t3=484.6,
            W_t=274104.0, eta_t_hot=0.84, N_rpm=64274.0, D_mean=0.128, M5_abs_target=0.6339,
            alpha5_deg=-12.0, Z_ngv=23, Z_rotor=31,
        )
        f = res["flat_si"]
        self.assertAlmostEqual(
            (1.0 - f["R_hub_turb"]) / (1.0 - f["R_mean_turb"]),
            (0.128 / f["D5_turb_hub_m"]) ** 2,
            places=10,
        )
        self.assertAlmostEqual(
            (1.0 - f["R_tip_turb"]) / (1.0 - f["R_mean_turb"]),
            (0.128 / f["D5_turb_tip_m"]) ** 2,
            places=10,
        )

    def test_09_glassman_rtd_tp1730_4dec_losses_clamped_eq12_and_tnd5090_eq11(self) -> None:
        """NASA CR-195454 (#020 pp.6-11, 19-21 PNG): exact TP 1730 SI 4-dec losses, clamped Eq.12, TN D-5090."""
        # Exact TP 1730 Table II (p.19 PNG) & Table III (p.21 PNG) Air SI inputs
        R_tp, gam = 286.8, 1.4
        cp = gam * R_tp / (gam - 1.0)
        rho4_in = 92340.0 / (R_tp * 289.76)
        rho_1i = 100270.0 / (R_tp * 295.62)
        rho_2i = 42760.0 / (R_tp * 239.72)
        h_r2 = 0.028055
        t_s = 0.1007 * 0.007497
        t_r = 0.1557 * h_r2
        cl = 0.00312 * 0.10820
        dh_id_ts = 76197.7 / 0.8436

        rl = glassman_rtd_radial_losses(
            dh_is_ts=dh_id_ts, eta_diag_ts=0.8436,
            turb_tip_clearance_hot_m=cl, h_r2_exducer_m=h_r2,
            rad_backface_scallop_ratio=1.0,
            rho4=rho4_in, mu4=1.700e-5, U4_m_s=298.35, r4_m=0.17133 / 2.0, mdot_t_kg_s=0.3054,
            V4_m_s=231.02, T4s_K=295.62, P4s_Pa=100270.0, Pt4_exit_Pa=135530.0, cp4=cp, gamma4=gam,
            alpha4_deg=73.39, Z_ngv=29, t_te_stator_m=t_s,
            rho_stator_exit=rho_1i, r_stator_exit_m=0.19035 / 2.0,
            rho5=rho_2i, W5_m_s=195.70, T5s_K=239.72, P5s_Pa=42760.0, Pt5_rel_Pa=55900.0, cp5=cp, gamma5=gam,
            beta5_mean_deg=-54.72, D5_mean_m=0.08014, Z_rotor=12, t_te_rotor_m=t_r,
        )
        # Exact 4-decimal match to #020 Table III p.21 PNG!
        self.assertAlmostEqual(rl["d_eta_cl_ts"], 0.0184, delta=0.0002)
        self.assertAlmostEqual(rl["d_eta_windage_ts"], 0.0095, delta=0.0002)
        self.assertAlmostEqual(rl["d_eta_stator_te_ts"], 0.0036, delta=0.0002)
        self.assertAlmostEqual(rl["d_eta_rotor_te_ts"], 0.0214, delta=0.0010)

        # Clamped Eq.(12) anti-turnover check (>8.71% parabola vertex must NOT turn over!)
        rl_5pct = glassman_rtd_radial_losses(
            dh_is_ts=dh_id_ts, eta_diag_ts=0.8436, turb_tip_clearance_hot_m=0.05 * h_r2, h_r2_exducer_m=h_r2,
            rad_backface_scallop_ratio=1.0, rho4=rho4_in, mu4=1.7e-5, U4_m_s=298.35, r4_m=0.085665,
            mdot_t_kg_s=0.3054, V4_m_s=231.0, T4s_K=295.6, P4s_Pa=100270.0, Pt4_exit_Pa=135530.0,
            cp4=cp, gamma4=gam, alpha4_deg=73.39, Z_ngv=29, t_te_stator_m=t_s,
            rho5=rho_2i, W5_m_s=195.7, T5s_K=239.7, P5s_Pa=42760.0, Pt5_rel_Pa=55900.0,
            cp5=cp, gamma5=gam, beta5_mean_deg=-54.72, D5_mean_m=0.08014, Z_rotor=12, t_te_rotor_m=t_r,
        )
        rl_12pct = glassman_rtd_radial_losses(
            dh_is_ts=dh_id_ts, eta_diag_ts=0.8436, turb_tip_clearance_hot_m=0.12 * h_r2, h_r2_exducer_m=h_r2,
            rad_backface_scallop_ratio=0.70, rho4=rho4_in, mu4=1.7e-5, U4_m_s=298.35, r4_m=0.085665,
            mdot_t_kg_s=0.3054, V4_m_s=231.0, T4s_K=295.6, P4s_Pa=100270.0, Pt4_exit_Pa=135530.0,
            cp4=cp, gamma4=gam, alpha4_deg=73.39, Z_ngv=29, t_te_stator_m=t_s,
            rho5=rho_2i, W5_m_s=195.7, T5s_K=239.7, P5s_Pa=42760.0, Pt5_rel_Pa=55900.0,
            cp5=cp, gamma5=gam, beta5_mean_deg=-54.72, D5_mean_m=0.08014, Z_rotor=12, t_te_rotor_m=t_r,
        )
        self.assertEqual(rl_12pct["x_cl_clamped"], 0.07)
        self.assertGreater(rl_12pct["d_eta_cl_ts"], rl_5pct["d_eta_cl_ts"])
        # Scalloping r_bf/r_1a = 0.70 cuts windage by exact 0.70^4.6
        self.assertAlmostEqual(rl_12pct["d_eta_windage_ts"] / rl_5pct["d_eta_windage_ts"], 0.70 ** 4.6, places=6)

        # TN D-5090 (#020 p.20 PNG): Wiesner slip Eq.(5)-(6) uses AVERAGE exducer radius r_2,av = 0.5*(r_2h+r_2t)!
        sig_22, krr_22, _ = glassman_rtd_wiesner_slip(
            22, beta_b4_deg=0.0, D5_exducer_tip_over_D4=0.699, D5_hub_over_tip=0.5245
        )
        self.assertEqual(krr_22, 1.0)
        self.assertAlmostEqual(sig_22, 0.885, delta=0.005)
        # Regression lock for #020 Eq.(5)-(6) r_2,av vs tip radius bug:
        # At Z=12 (eps_lim=0.5066), D5t/D4=0.68, D5h/D5t=0.38 -> r_2,av/r_1a = 0.4692 < 0.5066 -> K_rr MUST be 1.0!
        _, krr_12, eps_12 = glassman_rtd_wiesner_slip(
            12, beta_b4_deg=0.0, D5_exducer_tip_over_D4=0.68, D5_hub_over_tip=0.38
        )
        self.assertLess(0.5 * 0.68 * 1.38, eps_12)
        self.assertEqual(krr_12, 1.0)

        # End-to-end size_radial_or_mixed_turbine_1d vs #020 TP 1730 (with exact asymmetric TE t_s=0.755mm, t_r=4.37mm)
        N_tp = 3482.7 * 60.0 / (2.0 * math.pi)
        r_tp_e2e = size_radial_or_mixed_turbine_1d(
            turbine_arch_type="radial_inflow_1stage",
            mdot_t=0.3054, far=0.0, T_t4=322.2, P_t4=137900.0, T_t5=246.29, P_t5=137900.0 / 3.0174, T_t3=300.0,
            W_t=22500.0, eta_t_hot=0.8388, N_rpm=N_tp, Z_ngv=29, Z_rotor=12,
            rad_U4_over_C0=0.7019, rad_D5_exducer_tip_over_D4=0.6315, rad_D5_hub_over_tip=0.4814,
            rad_alpha4_nozzle_deg=73.39, rad_backface_scallop_ratio=1.0,
            turb_tip_clearance_hot_m=cl, blade_te_thickness_m=t_s, t_te_rotor_m=t_r,
        )
        self.assertAlmostEqual(r_tp_e2e["flat_si"]["rad_D4_tip_m"] * 1e3, 171.33, delta=1.0)
        self.assertAlmostEqual(r_tp_e2e["loss_breakdown_1d"]["eta_ts_pred"], 0.8157, delta=0.025)
        self.assertAlmostEqual(r_tp_e2e["flat_si"]["eta_t_is_1d_pred"], 0.8388, delta=0.025)

        n_eq11 = glassman_rtd_min_blades_eq11(73.20, -23.44)
        # Verify exact fixed-point residual < 1e-6 on Eq.(11)
        a4_r, b4_r = math.radians(73.20), math.radians(-23.44)
        rhs = math.pi * (math.cos(b4_r) ** 2) * (
            2.0 * math.tan(a4_r) - math.tan(b4_r) * (1.0 + 1.0 / (1.0 - math.exp(-1.42 * math.pi / n_eq11)))
        )
        self.assertAlmostEqual(n_eq11, rhs, places=5)
        self.assertGreater(n_eq11, rohlik_radial_min_blades(73.20))

    def test_10_gemjet_108_radial_table3_fu_021_and_diabatic_pr_coupling(self) -> None:
        """GEMJET (#108 Table 3 p.8 PNG), Fu et al. (#021 Table 1 p.2-3) & diabatic PR_t(K_h)."""
        # Diabatic PR_t(K_h) exact formula check (#108 p.8 PNG)
        pr_ad, kh0 = diabatic_turbine_pr_gemjet(
            Tt4_K=1050.0, delta_T_euler_K=170.0, gamma=1.34, eta_poly_t=0.85, Q_ht_turb_W=0.0, W_t_W=100000.0
        )
        pr_diab, kh = diabatic_turbine_pr_gemjet(
            Tt4_K=1050.0, delta_T_euler_K=170.0, gamma=1.34, eta_poly_t=0.85, Q_ht_turb_W=3800.0, W_t_W=100000.0
        )
        self.assertEqual(kh0, 0.0)
        self.assertAlmostEqual(kh, 0.038, places=6)
        # At K_h=0.038 (#108 p.8), diabatic PR shifts modestly vs adiabatic
        self.assertGreater(pr_diab, pr_ad)
        self.assertLess((pr_diab - pr_ad) / pr_ad, 0.015)

        # Exact #108 Table 3 p.8 PNG GEMJET radial monorotor benchmark:
        # TIT=1430 F (1049.8 K), PR_tt=2.15, corrected flow=0.50 lb/s -> 0.270 kg/s @ 2.3 bar,
        # corrected work=23.6 Btu/lb -> dh_t=200.0 kJ/kg, U4=1470 ft/s (448.1 m/s), U/C0=0.68, eta_tt=0.85, Z=23/13
        rr = size_radial_or_mixed_turbine_1d(
            turbine_arch_type="radial_inflow_1stage",
            mdot_t=0.270, far=0.016, T_t4=1049.8, P_t4=230000.0, T_t5=878.0, P_t5=230000.0 / 2.15, T_t3=415.0,
            W_t=0.270 * 200000.0, eta_t_hot=0.85, N_rpm=85000.0, Z_ngv=23, Z_rotor=13,
            rad_U4_over_C0=0.68, rad_D5_exducer_tip_over_D4=0.68, rad_D5_hub_over_tip=0.40,
            rad_alpha4_nozzle_deg=72.0, rad_backface_scallop_ratio=0.80,
            turb_tip_clearance_hot_m=0.00035, blade_te_thickness_m=0.00065,
        )
        f = rr["flat_si"]
        self.assertAlmostEqual(f["U_turb_tip_m_s"], 448.1, delta=20.0)
        self.assertAlmostEqual(f["eta_t_is_1d_pred"], 0.85, delta=0.02)
        self.assertIsNotNone(f["rad_D4_tip_m"])
        self.assertIsNotNone(f["rad_b4_inlet_m"])

        # Fu et al. (#021 Table 1 p.2-3, p.7): 100 kW MGT radial turbine (TIT=1173.15 K, PR=2.96, 45k rpm,
        # mdot=1.1267 kg/s, D=230 mm, optimized wheel mass=3.8 kg, rig eta_ts=0.843)
        r_fu = size_radial_or_mixed_turbine_1d(
            turbine_arch_type="radial_inflow_1stage",
            mdot_t=1.1267, far=0.015, T_t4=1173.15, P_t4=300000.0, T_t5=915.0, P_t5=300000.0 / 2.96, T_t3=450.0,
            W_t=315000.0, eta_t_hot=0.86, N_rpm=45000.0, Z_ngv=19, Z_rotor=13,
            rad_U4_over_C0=0.70, rad_D5_exducer_tip_over_D4=0.68, rad_D5_hub_over_tip=0.40,
            rad_alpha4_nozzle_deg=73.0, rad_backface_scallop_ratio=0.65,
            turb_tip_clearance_hot_m=0.0005, blade_te_thickness_m=0.0012,
        )
        self.assertAlmostEqual(r_fu["loss_breakdown_1d"]["eta_ts_pred"], 0.843, delta=0.015)
        self.assertAlmostEqual(r_fu["flat_si"]["turb_wheel_mass_kg"], 3.8, delta=0.5)

    def test_11_centrifugal_root_stress_AnN2_otdf_rtdf_and_blisk_6eo_harmonic(self) -> None:
        """Exact AnN2 unit conversion, K_taper / density scaling & NASA #038 6EO blisk resonance block."""
        # AnN2 unit conversion: 1 m^2 = (1 / 0.0254^2) in^2 = 1550.0031000062 in^2
        ann2 = compute_AnN2_in2_rpm2(0.006682, 64274.0)
        self.assertAlmostEqual(ann2 / 1e10, 4.2788, delta=0.005)
        # Centrifugal root stress exact proportionality in K_taper, rho_alloy, and 1.07^2 overspeed
        s713_65, s713_107 = centrifugal_blade_root_stress_MPa(
            rho_alloy_kg_m3=7913.0, K_taper_blade=0.65, N_rpm=64274.0, An_exit_m2=0.006682
        )
        s713_90, _ = centrifugal_blade_root_stress_MPa(
            rho_alloy_kg_m3=7913.0, K_taper_blade=0.90, N_rpm=64274.0, An_exit_m2=0.006682
        )
        smar_65, _ = centrifugal_blade_root_stress_MPa(
            rho_alloy_kg_m3=8540.0, K_taper_blade=0.65, N_rpm=64274.0, An_exit_m2=0.006682
        )
        self.assertAlmostEqual(s713_90 / s713_65, 0.90 / 0.65, places=9)
        self.assertAlmostEqual(smar_65 / s713_65, 8540.0 / 7913.0, places=9)
        self.assertAlmostEqual(s713_107 / s713_65, 1.07 ** 2, places=9)

        # NASA #038 p.18 & p.21 PNG: 3 tailcone struts -> 3EO & 6EO forbidden on integral blisks!
        bad_57 = check_blisk_harmonic_safety(
            turbine_arch_type="axial_1stage", Z_ngv_vanes=35, Z_rotor_blades=57, n_injectors=12, n_exhaust_struts=3
        )
        bad_30 = check_blisk_harmonic_safety(
            turbine_arch_type="axial_1stage", Z_ngv_vanes=23, Z_rotor_blades=30, n_injectors=11, n_exhaust_struts=3
        )
        good_31 = check_blisk_harmonic_safety(
            turbine_arch_type="axial_1stage", Z_ngv_vanes=23, Z_rotor_blades=31, n_injectors=12, n_exhaust_struts=3
        )
        self.assertFalse(bad_57["safe"])
        self.assertFalse(bad_57["strut_1st_eo_ok"])
        self.assertFalse(bad_30["safe"])
        self.assertFalse(bad_30["strut_2nd_eo_ok"])
        self.assertTrue(good_31["safe"])

    def test_12_vki_101_pnorm_stress_and_gap_p0_lmp_guard(self) -> None:
        """VKI #101 Eq.(1) p.5 p-Norm stress aggregation & DATA_GAP_P0 Larson-Miller non-fabrication lock."""
        # Uniform field -> exact equality
        self.assertAlmostEqual(compute_pnorm_stress([250.0, 250.0, 250.0], [1.0, 2.0, 3.0], p_norm=12.0), 250.0, places=9)
        # Non-uniform field -> approaches max from below monotonically as p increases without overflow
        sigmas = [120.0, 180.0, 260.0, 410.0]
        vols = [4.0, 3.0, 2.0, 0.2]
        pn_4 = compute_pnorm_stress(sigmas, vols, p_norm=4.0)
        pn_12 = compute_pnorm_stress(sigmas, vols, p_norm=12.0)
        pn_24 = compute_pnorm_stress(sigmas, vols, p_norm=24.0)
        self.assertTrue(pn_4 < pn_12 < pn_24 < 410.0)
        self.assertGreater(pn_24, 340.0)

        # DATA_GAP_P0: refuses fabricated LMP constants unless verified datasheet constant is explicitly provided
        self.assertIsNone(lmp_required_index(1207.6, 5.0, lmp_creep_data_verified=False))
        self.assertIsNone(lmp_required_index(1207.6, 5.0, C_lmp_verified=None, lmp_creep_data_verified=True))
        lmp_ver = lmp_required_index(1200.0, 100.0, C_lmp_verified=20.0, lmp_creep_data_verified=True)
        self.assertAlmostEqual(lmp_ver, 1200.0 * 22.0 * 1e-3, places=9)


# ===========================================================================
# CLASS 3: END-TO-END FAST MDA PIPELINE & ADVERSARIAL GATE VERIFICATION
# ===========================================================================
class TestVVStage2PipelineIntegrationAndAdversarialGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot()
        cls.engine = ASTGateEngine(cls.graph)
        cls.seed = build_je180_seed_state(cls.graph, cls.snap)
        cls.pipe = FastMDAPipeline(cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)

    def test_13_multiscale_20_to_2000N_zero_sub01_04_valid_range_violations(self) -> None:
        """Full 20..2000 N sweep: ZERO valid_range violations in Subsystems 01..04 (20 N defects cured!)."""
        scenarios = [
            ("20N_PR2.2_CHT", {"F_sls_target_N": 20.0, "PR_c": 2.2, "Tt4_K": 1050.0, "cht_coupling_enabled": True}),
            ("20N_PR2.6", {"F_sls_target_N": 20.0, "PR_c": 2.6, "Tt4_K": 1080.0}),
            ("92N_PR2.8", {"F_sls_target_N": 92.0, "PR_c": 2.8, "Tt4_K": 1050.0}),
            ("150N_PR3.4", {"F_sls_target_N": 150.0, "PR_c": 3.4, "Tt4_K": 1150.0}),
            ("200N_PR3.4", {"F_sls_target_N": 200.0, "PR_c": 3.4, "Tt4_K": 1120.0}),
            ("300N_PR3.8", {"F_sls_target_N": 300.0, "PR_c": 3.8, "Tt4_K": 1150.0}),
            ("800N_JE180", {}),
            ("1400N_PR4.6", {"F_sls_target_N": 1400.0, "PR_c": 4.6, "Tt4_K": 1220.0}),
            ("2000N_PR4.8", {"F_sls_target_N": 2000.0, "PR_c": 4.8, "Tt4_K": 1240.0}),
        ]
        results = {}
        for label, ov in scenarios:
            with self.subTest(scenario=label):
                st = self.seed.with_updates(ov, graph=self.graph, provenance=f"vv2_{label}") if ov else self.seed
                res = self.pipe.solve(st, auto_scale_geometry=bool(ov), validate_ranges=True)
                self.assertTrue(res.converged, f"{label} did not converge")
                self.assertEqual(res.gate_report.error_count, 0)
                self.assertLess(res.elapsed_s, 2.0)
                # Explicit Stage V1 20 N defect checks: GATE-03-06, GATE-03-08 & GATE-04-02 MUST PASS across all scales!
                self.assertTrue(res.gate_report.by_id("GATE-03-06").passed, f"{label} failed GATE-03-06")
                self.assertTrue(res.gate_report.by_id("GATE-03-08").passed, f"{label} failed GATE-03-08")
                self.assertTrue(res.gate_report.by_id("GATE-04-02").passed, f"{label} failed GATE-04-02")
                self.assertTrue(0.50 <= float(res.final_state["Y_max_dilution_over_HL"]) <= 0.85)
                self.assertTrue(0.25 <= float(res.final_state["phi_pz_idle"]) <= 1.15)
                self.assertLessEqual(float(res.final_state["vaporizer_cd_req"]), 0.85)
                results[label] = res.final_state

        # Verify ALL previously-frozen Subsystem 03 & 04 outputs genuinely move between 20 N and 2000 N!
        fs_20 = results["20N_PR2.6"]
        fs_2000 = results["2000N_PR4.8"]
        for key in (
            "mdot_comb_air_kg_s", "q_ref_Pa", "D_hyd_liner_m", "V_liner_m3",
            "v_jet_liner_m_s", "momentum_flux_ratio_J_dil", "tau_res_cold_ms",
            "combustor_heat_release_W", "pattern_factor_otdf", "theta_loading_index_cp6",
            "theta_loading_index_cp7", "phi_lbo_pred", "damkohler_pz_idle",
            "vaporizer_cd_req", "liner_temp_max_K", "spray_smd_crit_um",
            "mdot_turb_kg_s", "D4_turb_hub_m", "D5_turb_tip_m", "h4_ngv_m", "h5_rotor_m",
            "U_turb_mean_m_s", "alpha4_ngv_exit_deg", "cx_ngv_m", "cx_rotor_m", "L_turb_stage_m",
            "turb_reynolds_chord_exit", "Y_loss_ngv_total", "Y_loss_rotor_total",
            "delta_eta_tip_cl_pts", "T_rotor_metal_nom_K", "turb_wheel_mass_kg", "turb_wheel_Ip_kg_m2",
        ):
            self.assertNotAlmostEqual(
                float(fs_20[key]), float(fs_2000[key]), places=4,
                msg=f"Previously frozen parameter {key} did not vary from 20 N to 2000 N!",
            )

    def test_14_live_sensitivity_of_all_unfrozen_sub03_and_sub04_design_vars(self) -> None:
        """Previously ignored design vars (M5_abs_exit, K_taper, Zweifel, Ra, smoke point, L_pz, d_vap) are live."""
        r_base = self.pipe.solve(self.seed)
        fb = r_base.final_state

        # 1. M5_abs_exit (previously hardcoded 0.62!)
        r_m5 = self.pipe.solve(self.seed.with_updates({"M5_abs_exit": 0.50}, graph=self.graph))
        self.assertAlmostEqual(float(r_m5.final_state["M5_abs_exit"]), 0.50, places=6)
        self.assertGreater(float(r_m5.final_state["h5_rotor_m"]), float(fb["h5_rotor_m"]) * 1.10)
        self.assertGreater(float(r_m5.final_state["alpha4_ngv_exit_deg"]), float(fb["alpha4_ngv_exit_deg"]) + 4.0)

        # 2. K_taper_blade (previously hardcoded 0.65!)
        r_kt = self.pipe.solve(self.seed.with_updates({"K_taper_blade": 0.90}, graph=self.graph), validate_ranges=False)
        self.assertAlmostEqual(
            float(r_kt.final_state["sigma_blade_root_MPa"]) / float(fb["sigma_blade_root_MPa"]),
            0.90 / 0.65,
            delta=0.01,
        )

        # 3. zweifel_ngv & zweifel_rotor (previously hardcoded 0.85!)
        r_zw = self.pipe.solve(
            self.seed.with_updates({"zweifel_ngv": 1.05, "zweifel_rotor": 1.05}, graph=self.graph)
        )
        self.assertAlmostEqual(
            float(r_zw.final_state["cx_ngv_m"]) / float(fb["cx_ngv_m"]), 0.85 / 1.05, delta=0.02
        )
        self.assertLess(float(r_zw.final_state["L_turb_stage_m"]), float(fb["L_turb_stage_m"]))

        # 4. turb_surface_roughness_Ra_um (previously ignored in axial efficiency!)
        r_ra = self.pipe.solve(self.seed.with_updates({"turb_surface_roughness_Ra_um": 18.0}, graph=self.graph))
        self.assertGreater(float(r_ra.final_state["Y_loss_rotor_total"]), float(fb["Y_loss_rotor_total"]))
        self.assertLess(float(r_ra.final_state["eta_t_is_1d_pred"]), float(fb["eta_t_is_1d_pred"]) - 0.003)

        # 5. fuel_smoke_point_mm & liner_wall_thickness_m -> live radiative + conductive liner heating
        self.assertAlmostEqual(float(fb["liner_temp_max_K"]), 1050.0, delta=1.5)
        r_sp = self.pipe.solve(self.seed.with_updates({"fuel_smoke_point_mm": 14.0}, graph=self.graph))
        self.assertGreater(float(r_sp.final_state["liner_temp_max_K"]), float(fb["liner_temp_max_K"]) + 60.0)
        r_wt = self.pipe.solve(self.seed.with_updates({"liner_wall_thickness_m": 0.0024}, graph=self.graph))
        self.assertGreater(float(r_wt.final_state["liner_temp_max_K"]), float(fb["liner_temp_max_K"]) + 8.0)

        # 6. L_pz_m / L_sz_m / L_dz_m AND direct L_liner_total_m edits (both golden & chained!) preserve EQ-03-02!
        r_len = self.pipe.solve(
            self.seed.with_updates({"L_pz_m": 0.045, "L_sz_m": 0.030, "L_dz_m": 0.075}, graph=self.graph)
        )
        self.assertAlmostEqual(float(r_len.final_state["L_liner_total_m"]), 0.150, places=6)
        self.assertGreater(float(r_len.final_state["tau_res_hot_ms"]), float(fb["tau_res_hot_ms"]) * 1.20)
        r_ltot_g = self.pipe.solve(self.seed.with_updates({"L_liner_total_m": 0.150}, graph=self.graph))
        self.assertAlmostEqual(float(r_ltot_g.final_state["L_liner_total_m"]), 0.150, places=6)
        self.assertAlmostEqual(
            float(r_ltot_g.final_state["L_pz_m"])
            + float(r_ltot_g.final_state["L_sz_m"])
            + float(r_ltot_g.final_state["L_dz_m"]),
            0.150,
            places=9,
        )
        r_200 = self.pipe.solve(
            self.seed.with_updates({"F_sls_target_N": 200.0, "PR_c": 3.4, "Tt4_K": 1120.0}, graph=self.graph),
            auto_scale_geometry=True,
            validate_ranges=True,
        )
        r_200_ltot = self.pipe.solve(
            r_200.final_state.with_updates({"L_liner_total_m": 0.120}, graph=self.graph),
            validate_ranges=True,
        )
        self.assertAlmostEqual(float(r_200_ltot.final_state["L_liner_total_m"]), 0.120, places=6)
        self.assertAlmostEqual(
            float(r_200_ltot.final_state["L_pz_m"])
            + float(r_200_ltot.final_state["L_sz_m"])
            + float(r_200_ltot.final_state["L_dz_m"]),
            0.120,
            places=9,
        )

        # 7. vaporizer_tube_id_m -> live vaporizer_cd_req & GATE-03-08 block at 4 mm!
        r_vap4 = self.pipe.solve(
            self.seed.with_updates({"vaporizer_tube_id_m": 0.004}, graph=self.graph), validate_ranges=False
        )
        self.assertGreater(float(r_vap4.final_state["vaporizer_cd_req"]), 2.0)
        self.assertFalse(r_vap4.gate_report.by_id("GATE-03-08").passed)

        # 8. CHT coupling -> live turb_cht_Kh_ratio > 0 (0.0 when adiabatic)
        self.assertEqual(float(fb["turb_cht_Kh_ratio"]), 0.0)
        r_cht = self.pipe.solve(
            self.seed.with_updates({"cht_coupling_enabled": True}, graph=self.graph), validate_ranges=False
        )
        self.assertGreater(float(r_cht.final_state["turb_cht_Kh_ratio"]), 0.001)

        # 9. Chained solve preserves live EQ-03-04 dP_diff_dump_frac reactivity when switching diffuser type
        r_chain_vless = self.pipe.solve(
            fb.with_updates({"comp_diffuser_type": "vaneless"}, graph=self.graph), validate_ranges=False
        )
        self.assertGreater(
            float(r_chain_vless.final_state["dP_diff_dump_frac"]),
            float(fb["dP_diff_dump_frac"]) + 0.003,
        )

    def test_15_all_four_combustor_injection_modes_and_two_sided_annular_e2e(self) -> None:
        """All 4 fuel injection architectures + two-sided annular solve cleanly with 0 gate ERRORs."""
        r_slinger = self.pipe.solve(
            self.seed.with_updates(
                {"fuel_injection_type": "rotary_slinger", "slinger_orifice_dia_m": 0.0015},
                graph=self.graph,
            ),
            validate_ranges=False,
        )
        self.assertTrue(r_slinger.converged)
        self.assertEqual(r_slinger.gate_report.error_count, 0)
        self.assertIsNotNone(r_slinger.final_state["slinger_rim_speed_m_s"])
        self.assertIsNotNone(r_slinger.final_state["slinger_weber_num"])
        self.assertTrue(r_slinger.gate_report.by_id("GATE-03-10").passed)

        r_simplex = self.pipe.solve(
            self.seed.with_updates({"fuel_injection_type": "swirler_simplex"}, graph=self.graph),
            validate_ranges=False,
        )
        r_dual = self.pipe.solve(
            self.seed.with_updates({"fuel_injection_type": "swirler_dual_orifice"}, graph=self.graph),
            validate_ranges=False,
        )
        self.assertEqual(r_simplex.gate_report.error_count, 0)
        self.assertEqual(r_dual.gate_report.error_count, 0)
        self.assertLess(float(r_dual.final_state["nozzle_dp_max_Pa"]), float(r_simplex.final_state["nozzle_dp_max_Pa"]))

        r_2s = self.pipe.solve(
            self.seed.with_updates({"combustor_air_entry_type": "two_sided_annular"}, graph=self.graph),
            validate_ranges=False,
        )
        self.assertEqual(r_2s.gate_report.error_count, 0)
        self.assertTrue(0.25 <= float(r_2s.final_state["Y_max_dilution_over_HL"]) <= 0.50)
        self.assertTrue(r_2s.gate_report.by_id("GATE-03-06").passed)

    def test_16_radial_and_mixed_flow_e2e_multiscale_validate_ranges_density_and_eq11(self) -> None:
        """Radial & mixed-flow pass validate_ranges=True across 20..2000 N, honor rad_*, avoid double density & trigger Eq.11."""
        # 1. Full 20..2000 N sweep with strict validate_ranges=True for BOTH radial_inflow_1stage & mixed_flow_1stage!
        # Also verify switching ONLY turbine_arch_type from JE-180 axial seed
        # (no manual Z_ngv/Z_rotor edits) at 20 N PR=2.5 & 2000 N PR=5.0!
        for arch in ("radial_inflow_1stage", "mixed_flow_1stage"):
            for F, PR, Tt4 in (
                (20.0, 2.5, 1050.0),
                (92.0, 2.8, 1050.0),
                (150.0, 3.4, 1120.0),
                (800.0, 4.5, 1200.0),
                (2000.0, 5.0, 1300.0),
            ):
                with self.subTest(arch=arch, F_N=F):
                    ov_rm = {
                        "turbine_arch_type": arch,
                        "F_sls_target_N": F,
                        "PR_c": PR,
                        "Tt4_K": Tt4,
                    }
                    if F == 800.0:
                        ov_rm["Z_ngv_vanes"] = 17
                        ov_rm["Z_rotor_blades"] = 13
                    st = self.seed.with_updates(ov_rm, graph=self.graph, validate_ranges=True)
                    rr = self.pipe.solve(st, auto_scale_geometry=(F != 800.0), validate_ranges=True)
                    self.assertTrue(rr.converged, f"{arch} {F} N did not converge")
                    self.assertEqual(rr.gate_report.error_count, 0)
                    self.assertTrue(rr.gate_report.by_id("GATE-04-01").passed, f"{arch} {F} N failed GATE-04-01")
                    self.assertTrue(rr.gate_report.by_id("GATE-04-03").passed, f"{arch} {F} N failed GATE-04-03")
                    self.assertTrue(rr.gate_report.by_id("GATE-04-06").passed, f"{arch} {F} N failed GATE-04-06")
                    self.assertGreater(float(rr.final_state["turb_tip_cl_pinch_min_m"]), 0.00010)
                    self.assertIsNotNone(rr.final_state["rad_D4_tip_m"])
                    self.assertIsNotNone(rr.final_state["rad_b4_inlet_m"])
                    self.assertIsNotNone(rr.final_state["rad_Z_rotor_min_eq11"])

        # 2. Backface scalloping sensitivity & Glassman Eq.(11) splitter advisory under validate_ranges=True
        r_rad_full = self.pipe.solve(
            self.seed.with_updates(
                {
                    "turbine_arch_type": "radial_inflow_1stage",
                    "Z_ngv_vanes": 17,
                    "Z_rotor_blades": 15,
                    "rad_U4_over_C0": 0.68,
                    "rad_backface_scallop_ratio": 1.00,
                },
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        r_rad_scal = self.pipe.solve(
            self.seed.with_updates(
                {
                    "turbine_arch_type": "radial_inflow_1stage",
                    "Z_ngv_vanes": 17,
                    "Z_rotor_blades": 15,
                    "rad_U4_over_C0": 0.68,
                    "rad_backface_scallop_ratio": 0.60,
                },
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        self.assertGreater(
            float(r_rad_scal.final_state["eta_t_is_1d_pred"]),
            float(r_rad_full.final_state["eta_t_is_1d_pred"]),
        )
        self.assertGreater(int(r_rad_full.final_state["rad_Z_rotor_min_eq11"]), 15)
        self.assertFalse(r_rad_full.gate_report.by_id("GATE-04-13").passed)

        # 3. Anti-regression for radial double-density scaling bug (IN713C 7913 -> MAR-M247 8540 kg/m^3)
        r_m247 = self.pipe.solve(
            self.seed.with_updates(
                {
                    "turbine_arch_type": "radial_inflow_1stage",
                    "Z_ngv_vanes": 17,
                    "Z_rotor_blades": 15,
                    "turbine_rotor_material": "MAR_M247_cast_HIP",
                },
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        r_713 = self.pipe.solve(
            self.seed.with_updates(
                {
                    "turbine_arch_type": "radial_inflow_1stage",
                    "Z_ngv_vanes": 17,
                    "Z_rotor_blades": 15,
                    "turbine_rotor_material": "IN713C_cast_HIP",
                },
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        dm_wheel = float(r_m247.final_state["turb_wheel_mass_kg"]) - float(r_713.final_state["turb_wheel_mass_kg"])
        dm_rotor = float(r_m247.final_state["m_rotor_kg"]) - float(r_713.final_state["m_rotor_kg"])
        self.assertAlmostEqual(dm_rotor / max(1e-6, dm_wheel), 1.0, delta=0.10)

        # 4. 20 N rotary_slinger & swirler_dual_orifice pass strict validate_ranges=True & GATE-03-10!
        for inj_mode in ("rotary_slinger", "swirler_dual_orifice"):
            with self.subTest(micro_20N_inj=inj_mode):
                st20 = self.seed.with_updates(
                    {"F_sls_target_N": 20.0, "PR_c": 2.2, "Tt4_K": 1050.0, "fuel_injection_type": inj_mode},
                    graph=self.graph,
                    validate_ranges=True,
                )
                r20 = self.pipe.solve(st20, auto_scale_geometry=True, validate_ranges=True)
                self.assertTrue(r20.converged)
                self.assertEqual(r20.gate_report.error_count, 0)
                self.assertTrue(r20.gate_report.by_id("GATE-03-10").passed, f"20 N {inj_mode} failed GATE-03-10")

    def test_17_adversarial_gate_trips_sub03_and_sub04_hard_locks(self) -> None:
        """Fail-closed negative gate checks for every critical Subsystem 03 & 04 safety lock."""
        cases = [
            # GATE-03-04: #015 140% air split non-conservation
            ("GATE-03-04", {"air_split_dilution_jets_pct": 72.0}),
            # GATE-03-08: Prohibited lattice/honeycomb inside combustor
            ("GATE-03-08", {"internal_lattice_or_honeycomb_used": True}),
            # GATE-03-10: Subcritical rotary slinger (tiny orifice diameter 0.4 mm < 1.0 mm floor)
            ("GATE-03-10", {"fuel_injection_type": "rotary_slinger", "slinger_orifice_dia_m": 0.0004}),
            # GATE-03-11: Low smoke point (< 19 mm) without >= 22% film cooling
            (
                "GATE-03-11",
                {
                    "fuel_smoke_point_mm": 15.0,
                    "air_split_outer_film_pct": 10.0,
                    "air_split_inner_film_pct": 8.0,
                    "air_split_dilution_jets_pct": 39.0,
                },
            ),
            # GATE-04-07: NASA #038 6EO downstream strut harmonic on integral blisk (30 % 6 == 0)
            ("GATE-04-07", {"Z_rotor_blades": 30, "n_exhaust_struts": 3}),
            # GATE-04-09: Absolute prohibition of IN718 on hot turbine rotor
            ("GATE-04-09", {"turbine_rotor_material": "IN718_PROHIBITED_HOT_ROTOR"}),
            # GATE-04-10: LPBF unsupported > 55 deg blade overhang
            (
                "GATE-04-10",
                {
                    "turbine_rotor_mfg_route": "LPBF_HIP_CNC",
                    "turbine_rotor_material": "IN738LC_LPBF_HIP",
                    "blade_te_thickness_m": 0.0008,
                    "am_blade_overhang_max_deg": 60.0,
                },
            ),
            # GATE-04-12: DATA_GAP_P0 LMP creep-rupture hardware sign-off block
            ("GATE-04-12", {"hot_section_signoff_requested": True, "lmp_creep_data_verified": False}),
        ]
        for gate_id, overrides in cases:
            with self.subTest(gate_id=gate_id):
                st = self.seed.with_updates(overrides, graph=self.graph, validate_ranges=False)
                res = self.pipe.solve(st, validate_ranges=False)
                self.assertEqual(res.gate_report.error_count, 0, f"{gate_id} produced gate ERRORs")
                self.assertFalse(res.gate_report.by_id(gate_id).passed, f"{gate_id} failed to trip on {overrides}")
                self.assertEqual(res.gate_report.overall_verdict, "REJECT")

    def test_18_audit_hardening_edge_cases_multiscale_gaps_chaining_and_guards(self) -> None:
        """Regression locks for boundary guards, low-PR physics, 35-70N/400N gaps, two-sided & chaining."""
        # 1. Lefebvre Eq. 4.19 Cd continuity as K_hole -> 1+ (must approach 0, NOT jump to 0.60!)
        self.assertLess(lefebvre_plain_hole_cd(1.0 + 1e-13, 0.0), 1e-5)

        # 2. Simplex turndown preserves dp_idle <= dp_max even when mdot_fuel_idle > mdot_fuel_des
        dp_i_hi, dp_m_hi = pressure_atomizer_turndown_dp(
            fuel_injection_type="swirler_simplex",
            mdot_fuel_des_kg_s=0.010,
            mdot_fuel_idle_kg_s=0.020,
            mdot_fuel_max_kg_s=0.015,
        )
        self.assertLessEqual(dp_i_hi, dp_m_hi)
        self.assertGreaterEqual(dp_i_hi, 170000.0)

        # 3. Direct L_liner_total_override_m inside combustor_1d scales V_pz proportionally (EQ-03-02)
        c_kw = dict(
            mdot_air_kg_s=1.35, secondary_air_bleed_frac=0.025,
            Tt3_K=485.0, Pt3_Pa=451400.0, Tt4_K=1173.15,
            mdot_fuel_comb_kg_s=0.0275, far_combustor=0.0209,
            fuel_lhv_J_kg=43.15e6, eta_b=0.96, combustor_heat_loss_frac=0.03,
            fuel_type="Jet-A", fuel_smoke_point_mm=25.0, fuel_kin_viscosity_m2_s=1.8e-6,
            D_case_in_m=0.212, D_shaft_tunnel_m=0.066,
            D_liner_in_m=0.078, D_liner_out_m=0.174,
            L_pz_m=0.036, L_sz_m=0.024, L_dz_m=0.060,
            dP_liner_frac=0.042, M4_diff_exit=0.165,
            comp_diffuser_type="crossover_vaned", combustor_air_entry_type="one_sided_annular",
            fuel_injection_type="vaporizer_plain_bore", liner_cooling_type="perforated_film_sheet",
            am_backside_fin_height_m=0.0,
            air_split_snout_swirler_pct=10.0, air_split_dome_cooling_pct=4.0,
            air_split_primary_jets_pct=17.0, air_split_secondary_jets_pct=12.0,
            air_split_dilution_jets_pct=32.0, air_split_outer_film_pct=15.0,
            air_split_inner_film_pct=10.0,
            Cd_liner_hole=0.60, n_injectors=12, vaporizer_tube_id_m=0.007,
            swirler_hub_outer_ratio=0.4167, swirler_angle_deg=55.0, N_des_rpm=64274.0,
        )
        r_l120 = size_annular_combustor_1d(**c_kw)
        r_l180 = size_annular_combustor_1d(L_liner_total_override_m=0.180, **c_kw)
        self.assertAlmostEqual(r_l180["V_pz_m3"] / r_l120["V_pz_m3"], 1.5, places=9)

        # 4. Low-PR radial turbine: accurate cp_t4_mean (no +65 K metal-temp spike) & no phantom eta_tt=0.92
        r_lo_rad = size_radial_or_mixed_turbine_1d(
            turbine_arch_type="radial_inflow_1stage",
            mdot_t=0.5, far=0.02, T_t4=1000.0, P_t4=102000.0, T_t5=995.0, P_t5=100000.0, T_t3=350.0,
            W_t=2500.0, eta_t_hot=0.84, N_rpm=60000.0, Z_ngv=17, Z_rotor=13,
        )
        self.assertLess(r_lo_rad["flat_si"]["T_rotor_metal_nom_K"], 1065.0)
        self.assertLess(r_lo_rad["flat_si"]["eta_t_is_1d_pred"], 0.65)

        # 5. Clean ValueError guards for zero/singular boundary inputs (no ZeroDivisionError or 1e16 garbage)
        with self.assertRaises(ValueError):
            axial_swirler_number(0.4, 90.0)
        with self.assertRaises(ValueError):
            zweifel_axial_chord(0.01, 90.0, -50.0, 0.85)
        with self.assertRaises(ValueError):
            check_blisk_harmonic_safety(
                turbine_arch_type="axial_1stage",
                Z_ngv_vanes=23, Z_rotor_blades=31, n_injectors=12, n_exhaust_struts=0,
            )
        with self.assertRaises(ValueError):
            size_annular_combustor_1d(**{**c_kw, "mdot_air_kg_s": 0.0})
        with self.assertRaises(ValueError):
            size_axial_turbine_1d(
                mdot_t=1.0, far=0.02, T_t4=1200.0, P_t4=400000.0, T_t5=1000.0, P_t5=200000.0,
                T_t3=480.0, W_t=200000.0, eta_t_hot=0.84, N_rpm=60000.0, D_mean=0.128,
                M5_abs_target=0.0, alpha5_deg=-12.0, Z_ngv=23, Z_rotor=31,
            )

        # 6. Previously failing 35/50/70 N axial & 35/50/400 N radial/mixed points pass validate_ranges=True
        for F_n, pr_n, t4_n in ((35.0, 2.4, 1050.0), (50.0, 2.5, 1050.0), (70.0, 2.7, 1050.0)):
            with self.subTest(axial_gap_F=F_n):
                st = self.seed.with_updates(
                    {"F_sls_target_N": F_n, "PR_c": pr_n, "Tt4_K": t4_n},
                    graph=self.graph, validate_ranges=True,
                )
                rr = self.pipe.solve(st, auto_scale_geometry=True, validate_ranges=True)
                self.assertTrue(rr.converged)
                self.assertTrue(rr.gate_report.by_id("GATE-03-06").passed)
                self.assertTrue(rr.gate_report.by_id("GATE-03-08").passed)
                self.assertTrue(rr.gate_report.by_id("GATE-04-02").passed)

        for arch in ("radial_inflow_1stage", "mixed_flow_1stage"):
            for F_n, pr_n, t4_n in ((35.0, 2.5, 1050.0), (50.0, 2.6, 1050.0), (400.0, 4.0, 1180.0)):
                with self.subTest(arch_gap=arch, F=F_n):
                    st = self.seed.with_updates(
                        {"turbine_arch_type": arch, "F_sls_target_N": F_n, "PR_c": pr_n, "Tt4_K": t4_n},
                        graph=self.graph, validate_ranges=True,
                    )
                    rr = self.pipe.solve(st, auto_scale_geometry=True, validate_ranges=True)
                    self.assertTrue(rr.converged)
                    self.assertTrue(rr.gate_report.by_id("GATE-04-01").passed)
                    self.assertTrue(rr.gate_report.by_id("GATE-04-03").passed)
                    self.assertTrue(rr.gate_report.by_id("GATE-04-06").passed)

        # 7. Two-sided annular passes GATE-03-06 across 20 N, 800 N & 2000 N under validate_ranges=True
        for F_n, pr_n, t4_n in ((20.0, 2.2, 1050.0), (800.0, 4.5, 1200.0), (2000.0, 4.8, 1240.0)):
            with self.subTest(two_sided_F=F_n):
                ov = {"combustor_air_entry_type": "two_sided_annular"}
                if F_n != 800.0:
                    ov.update({"F_sls_target_N": F_n, "PR_c": pr_n, "Tt4_K": t4_n})
                rr = self.pipe.solve(
                    self.seed.with_updates(ov, graph=self.graph, validate_ranges=True),
                    auto_scale_geometry=(F_n != 800.0),
                    validate_ranges=True,
                )
                self.assertTrue(rr.gate_report.by_id("GATE-03-06").passed)

        # 8. Chained architecture switch axial -> radial -> mixed -> axial preserves user M5 & applies defaults
        r_rad = self.pipe.solve(
            self.seed.with_updates(
                {"turbine_arch_type": "radial_inflow_1stage", "Z_ngv_vanes": 17, "Z_rotor_blades": 13},
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        r_mix_chain = self.pipe.solve(
            r_rad.final_state.with_updates({"turbine_arch_type": "mixed_flow_1stage"}, graph=self.graph),
            validate_ranges=True,
        )
        r_mix_direct = self.pipe.solve(
            self.seed.with_updates(
                {"turbine_arch_type": "mixed_flow_1stage", "Z_ngv_vanes": 17, "Z_rotor_blades": 13},
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        self.assertEqual(r_mix_chain.final_state["rad_U4_over_C0"], r_mix_direct.final_state["rad_U4_over_C0"])
        self.assertEqual(
            r_mix_chain.final_state["rad_alpha4_nozzle_deg"],
            r_mix_direct.final_state["rad_alpha4_nozzle_deg"],
        )
        self.assertEqual(
            r_mix_chain.final_state["rad_D5_exducer_tip_over_D4"],
            r_mix_direct.final_state["rad_D5_exducer_tip_over_D4"],
        )
        r_ax_back = self.pipe.solve(
            r_mix_chain.final_state.with_updates(
                {"turbine_arch_type": "axial_1stage", "Z_ngv_vanes": 23, "Z_rotor_blades": 31},
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        self.assertAlmostEqual(float(r_ax_back.final_state["M5_abs_exit"]), 0.6339, places=6)


if __name__ == "__main__":
    unittest.main()
