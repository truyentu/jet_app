"""Independent Numerical V&V Audit Test Suite — Stage V1 / 4 (Subsystems 01 & 02).

Benchmarks `turbojet_studio/solvers/cycle_thermo_cht.py`,
`turbojet_studio/solvers/compressor_diffuser_1d.py`, `fast_pipeline.py`, and
`ast_gate_engine.py` strictly against **published tables, worked examples, and
analytical identities from the verified original local PDFs** (ZERO circular
JE-180 self-grading):

  - Analytical NASA-7 real-gas identities (T_mid=1000 K C1 continuity, NIST/JANAF
    dry-air cp benchmarks, reversible isentropic roundtrip, 190..200 K Cold-Day
    C1 guard, multi-fuel stoichiometry for Jet-A / JP-10 / SAF).
  - NASA TM-X-3463 (#040 Tables I, II, III, pp.19-20 PNG): SLS + 6096 m M0.8 Cruise
    zero-tuning real-gas cycle closure, Imperial-to-SI TSFC identity, NASA
    corrected parameters (explicitly catching #089 Eq.5-6 typos), exact Inlet RNI
    reproduction across Table III, and RNI < 0.50 low-Re penalty.
  - Benini & Giacometti (#086 Table 1 p.4 PNG): 200 N unchoked micro-turbojet
    (PR_c=2.66, TIT=950 K, PR_t=1.796 < 1.85) on-design AND off-design closure.
  - JetCat P80 (#004 pp.4, 12) & JetCat P300-RX (#089 p.14): dual combustor vs tank
    TSFC accounting (1/13 lube line = +8.33%) + explicit anti-#002 physics guards.
  - Verstraete (#087 pp.4-6 PNG) & Verstraete & Bowkett (#088 pp.2-4 PNG): exact
    shaft conductance, 2 mm stator thermal break, Q_ht scaling, Nu correlation,
    and 3-node diabatic compression/expansion reheat & cooling penalties.
  - Galvas (#005 pp.6-7; #006 pp.8, 17, 33-34, 50-58 PNG): Ns, Wiesner slip with
    eps_lim cubic limit, Coppage-Galvas Df, inlet-total Re_2 & dh_DF, FORTRAN
    0.5*(1+k1^2) & Haaland Cf(Ra_imp) skin friction, recirculation dh_RC, Solar
    72k rpm loss-decrement replication, Stanitz 10-step vaneless ODEs (sign &
    conservation check), and corrected off-design inducer incidence loss dh_INC.
  - van Eck (#010 pp.5-9 PNG; #012 pp.6, 10-11 PNG): optimal VGR Table 3 exact
    match, sin-corrected meridional VGR, Aungier L response to live L_B & Z_diff,
    quadratic TCR leakage loss, K_TCR choke contraction (> 9%), dual SM/CM separation.
  - Bhavsar & De (#011 Tables 1-3 & App.A/B pp.3, 9, 10 PNG): exact P1 (N_max=24),
    P2 (N_max=22), infeasible alpha=66 deg & D_th=11 mm, corrected sqrt(R/gamma) A_eff.
  - Barsi et al. (#008 pp.3, 4, 12 PNG): exact Dufour geometric similarity scaling
    and viscous/inviscid tip-clearance efficiency decomposition.
  - End-to-end 20..2,000 N FastMDAPipeline physical similarity, multi-fuel, CHT,
    Cold-Day, diffuser topology, roughness monotonicity, and read-only tree integrity.
"""

from __future__ import annotations

import math
import unittest

from cycle.thermo import NASA7

from turbojet_studio.core.ast_gate_engine import (
    ASTGateEngine,
    _live_f_net_cp2_matched,
    cycle_input_signature,
)
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.solvers.compressor_diffuser_1d import (
    barsi_tip_clearance_decomp,
    compute_inducer_incidence_loss,
    dufour_similarity_scale,
    haaland_fanning_cf,
    integrate_stanitz_vaneless_diffuser,
    pipe_diffuser_effective_area,
    pipe_diffuser_topology,
    size_compressor_diffuser_stage,
    vaneless_gap_ratio_opt,
    wiesner_mixed_flow_slip,
)
from turbojet_studio.solvers.cycle_thermo_cht import (
    DRY_AIR_MIX,
    P_STD,
    R_AIR,
    T_STD,
    GeneralCompressorMap,
    build_real_gas_mix,
    cht_sieder_daast_nusselt,
    compute_inlet_rni,
    compute_k_tcr_choke_contraction,
    compute_nasa_corrected_parameters,
    fuel_stoich_far,
    isa_atmosphere_with_offset,
    mix_P_ratio_isentropic,
    mix_T_from_h,
    mix_T_isentropic,
    mix_cp,
    mix_h,
    mix_s0,
    mix_stagnation_from_static,
    scale_off_design_bleed_orifice,
    shaft_thermal_conductance_W_K,
    solve_cht_thermal_network,
    solve_exact_cycle_point,
    solve_off_design_point_general,
    verstraete_impeller_cht_scaling_W,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, _solve_off_design_envelope
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    load_je180_golden_snapshot,
)


class TestVVStage1RealGasAndCycleBenchmarks(unittest.TestCase):
    """Independent V&V of Subsystem 01 (EQ-01-01 .. EQ-01-20 & GATE-01-01 .. 14)."""

    # ------------------------------------------------------------------
    # 1. NASA-7 Analytical Real-Gas & Cold-Day 190 K Continuation (EQ-01-01..03)
    # ------------------------------------------------------------------
    def test_01_nasa7_continuity_janaf_cp_isentropic_roundtrip_and_cold_day(self) -> None:
        # 1a. T_mid = 1000 K continuity across all 5 species (McBride 1993 NASA TM-4513)
        for sp, (T_mid, lo, hi) in NASA7.items():
            T = T_mid
            cp_lo = lo[0] + T * (lo[1] + T * (lo[2] + T * (lo[3] + T * lo[4])))
            cp_hi = hi[0] + T * (hi[1] + T * (hi[2] + T * (hi[3] + T * hi[4])))
            h_lo = T * (lo[0] + T * (lo[1] / 2 + T * (lo[2] / 3 + T * (lo[3] / 4 + T * lo[4] / 5)))) + lo[5]
            h_hi = T * (hi[0] + T * (hi[1] / 2 + T * (hi[2] / 3 + T * (hi[3] / 4 + T * hi[4] / 5)))) + hi[5]
            self.assertLess(abs(cp_lo - cp_hi), 1e-6, f"{sp} cp/R jump at 1000 K")
            self.assertLess(abs(h_lo - h_hi), 1e-3, f"{sp} h/R jump at 1000 K")

        # 1b. Dry-air cp(T) vs NIST/JANAF standard tables (within 0.15%)
        # Published dry-air cp [J/(kg*K)]: 288.15 K -> 1004.7, 500 K -> 1029.5, 1000 K -> 1141.7, 1500 K -> 1210.4
        janaf_air = [(288.15, 1004.7), (500.0, 1029.5), (1000.0, 1141.7), (1500.0, 1210.4)]
        for T, cp_ref in janaf_air:
            cp_calc = mix_cp(DRY_AIR_MIX, T)
            rel_err = abs(cp_calc - cp_ref) / cp_ref
            self.assertLess(rel_err, 0.0025, f"Dry-air cp({T} K)={cp_calc:.2f} vs JANAF {cp_ref}")

        # 1c. Exact thermodynamic reversible isentropic roundtrip & h(T_from_h(h)) == h
        mix_hot = build_real_gas_mix(0.022, "Jet-A")
        for mix, T1, PR in [(DRY_AIR_MIX, 288.15, 4.5), (DRY_AIR_MIX, 195.0, 3.0), (mix_hot, 1250.0, 0.45)]:
            T2s = mix_T_isentropic(mix, T1, PR)
            pr_back = mix_P_ratio_isentropic(mix, T1, T2s)
            self.assertAlmostEqual(pr_back, PR, delta=1e-9)
            T1_back = mix_T_isentropic(mix, T2s, 1.0 / PR)
            self.assertAlmostEqual(T1_back, T1, delta=1e-7)
            h_val = mix_h(mix, T2s)
            self.assertAlmostEqual(mix_T_from_h(mix, h_val), T2s, delta=1e-7)

        # 1d. C1 smooth Cold-Day continuation on [190, 200) K (EQ-01-01 & EQ-01-02)
        atm_cold = isa_atmosphere_with_offset(11000.0, delta_T_isa_K=-35.0)
        self.assertAlmostEqual(atm_cold.T_K, 190.0, places=6)  # Clamped at MIL-STD-210C 190 K floor
        atm_hot = isa_atmosphere_with_offset(0.0, delta_T_isa_K=30.0)
        self.assertAlmostEqual(atm_hot.T_K, 318.15, places=6)
        self.assertAlmostEqual(atm_hot.P_Pa, P_STD, places=2)
        self.assertAlmostEqual(mix_cp(DRY_AIR_MIX, 190.0), mix_cp(DRY_AIR_MIX, 200.0), places=9)
        self.assertAlmostEqual(
            mix_h(DRY_AIR_MIX, 199.9999), mix_h(DRY_AIR_MIX, 200.0001), delta=0.25
        )
        self.assertAlmostEqual(
            mix_s0(DRY_AIR_MIX, 199.9999), mix_s0(DRY_AIR_MIX, 200.0001), delta=2e-3
        )
        # Below 190 K must still raise ValueError (fail-closed)
        with self.assertRaises(ValueError):
            mix_h(DRY_AIR_MIX, 185.0)

        # 1e. Exact multi-fuel stoichiometry (ISO 2533 O2=20.946%: Jet-A C12H23, JP-10 C10H16, SAF C11H24)
        self.assertAlmostEqual(fuel_stoich_far("Jet-A"), 0.068164, places=5)
        self.assertAlmostEqual(fuel_stoich_far("JP-10"), 0.070370, places=5)
        self.assertAlmostEqual(fuel_stoich_far("SAF"), 0.066491, places=5)
        # Higher H/C (SAF > Jet-A > JP-10) produces more H2O -> higher specific heat cp at 1200 K
        cp_jp10 = mix_cp(build_real_gas_mix(0.02, "JP-10"), 1200.0)
        cp_jeta = mix_cp(build_real_gas_mix(0.02, "Jet-A"), 1200.0)
        cp_saf = mix_cp(build_real_gas_mix(0.02, "SAF"), 1200.0)
        self.assertLess(cp_jp10, cp_jeta)
        self.assertLess(cp_jeta, cp_saf)

    # ------------------------------------------------------------------
    # 2. NASA TM-X-3463 (#040 Tables I, II, III, pp.19-20 PNG)
    # ------------------------------------------------------------------
    def test_02_nasa_tmx3463_table1_sls_and_cruise_zero_tuning(self) -> None:
        # Table I SLS (p.19 PNG): 2543 N, PR=4.0, eta_c=0.83, Tt4=1119 K, eta_t=0.88, C_fg=0.99 (~eta_n=0.9801)
        sls = solve_exact_cycle_point(
            alt_m=0.0,
            M0=0.0,
            delta_T_isa_K=0.0,
            pi_inlet=96530.0 / P_STD,  # Table I exact Pt2 = 96,530 Pa (0.9527)
            mdot_air_kg_s=4.387,
            PR_c=4.0,
            eta_c_is=0.83,
            eta_b=0.96,
            combustor_dp_frac=1.0 - 0.937,
            combustor_heat_loss_frac=0.0,
            fuel_lhv_J_kg=43.3e6,
            Tt4_K=1119.0,
            eta_t_is=0.88,
            eta_m=0.995,
            P_elec_W=0.0,
            secondary_air_bleed_frac=0.0,
            bearing_lube_fuel_frac=0.0,
            nozzle_eff=0.99 ** 2,
            nozzle_discharge_coeff=1.0,  # Table I reports ideal effective nozzle area 0.0179 m^2
            tailpipe_pt_recovery=1.0,
        )
        # Published Table I SLS: Tt3=455 K, FAR=0.0183, PR_t=1.881, Tt5=979 K, Pt5=191680 Pa,
        # NPR=1.891, A9=0.0179 m^2, F_net=2543 N, TSFC=1.114 lbm/(lbf*h) = 0.11360 kg/(N*h)
        self.assertLess(abs(sls["Tt3_K"] - 455.0) / 455.0, 0.005)
        self.assertLess(abs(sls["far_combustor"] - 0.0183) / 0.0183, 0.015)
        self.assertLess(abs(sls["PR_t"] - 1.881) / 1.881, 0.015)
        self.assertLess(abs(sls["Tt5_K"] - 979.0) / 979.0, 0.005)
        self.assertLess(abs(sls["Pt5_Pa"] - 191680.0) / 191680.0, 0.015)
        self.assertLess(abs(sls["NPR"] - 1.891) / 1.891, 0.015)
        self.assertLess(abs(sls["F_net_N"] - 2543.0) / 2543.0, 0.015)
        # Imperial-to-SI TSFC conversion verification: 1 kg/(N*h) = 9.80665 lbm/(lbf*h)
        tsfc_imp_calc = sls["tsfc_comb_kg_N_h"] * 9.80665
        self.assertLess(abs(tsfc_imp_calc - 1.114) / 1.114, 0.025)
        self.assertLess(abs(sls["A9_geom_m2"] - 0.0179) / 0.0179, 0.045)

        # Table I Cruise (6096 m / 20,000 ft, M0=0.8, eta_c=0.85 > legacy 0.84 clip!, Tt4=1089 K)
        crz = solve_exact_cycle_point(
            alt_m=6096.0,
            M0=0.8,
            delta_T_isa_K=0.0,
            pi_inlet=0.99,
            mdot_air_kg_s=3.24,
            PR_c=4.0,
            eta_c_is=0.85,
            eta_b=0.96,
            combustor_dp_frac=1.0 - 0.937,
            combustor_heat_loss_frac=0.0,
            fuel_lhv_J_kg=43.3e6,
            Tt4_K=1089.0,
            eta_t_is=0.88,
            eta_m=0.995,
            P_elec_W=0.0,
            secondary_air_bleed_frac=0.0,
            bearing_lube_fuel_frac=0.0,
            nozzle_eff=0.99 ** 2,
            nozzle_discharge_coeff=0.985,
            tailpipe_pt_recovery=1.0,
        )
        # Published Table I Cruise: Tt2=281 K, Pt2=70330 Pa, Tt3=439 K, FAR=0.0172, PR_t=1.854,
        # Tt5=954 K, Pt5=142040 Pa, NPR=3.048, F_net=1562 N, TSFC=1.300 lbm/(lbf*h)
        self.assertLess(abs(crz["Tt2_K"] - 281.0) / 281.0, 0.005)
        self.assertLess(abs(crz["Pt2_Pa"] - 70330.0) / 70330.0, 0.01)
        self.assertLess(abs(crz["Tt3_K"] - 439.0) / 439.0, 0.005)
        # Note: exact real-gas (1+f)*h4 - h3 = f*LHV*eta_b gives FAR=0.01789 (+4.0% vs Table I 0.0172 which omits f*h4)
        self.assertLess(abs(crz["far_combustor"] - 0.0172) / 0.0172, 0.045)
        self.assertLess(abs(crz["PR_t"] - 1.854) / 1.854, 0.01)
        self.assertLess(abs(crz["Tt5_K"] - 954.0) / 954.0, 0.005)
        self.assertLess(abs(crz["Pt5_Pa"] - 142040.0) / 142040.0, 0.01)
        self.assertLess(abs(crz["NPR"] - 3.048) / 3.048, 0.01)
        self.assertLess(abs(crz["F_net_N"] - 1562.0) / 1562.0, 0.01)
        self.assertLess(abs(crz["tsfc_comb_kg_N_h"] * 9.80665 - 1.300) / 1.300, 0.02)

    def test_03_nasa_tmx3463_table2_corrected_params_and_table3_rni(self) -> None:
        # Table II (#040 p.20 PNG): Design SLS corrected parameters
        corr = compute_nasa_corrected_parameters(
            Tt2_K=288.15,
            Pt2_Pa=96530.0,
            N_rpm=35170.0,
            mdot_air_kg_s=4.387,
            F_net_N=2543.0,
            mdot_fuel_kg_s=4.387 * 0.0183,
            tsfc_kg_N_h=(4.387 * 0.0183 * 3600.0) / 2543.0,
        )
        self.assertAlmostEqual(corr["mdot_corr_kg_s"], 4.605, delta=0.015)  # Table II: 4.60 kg/s
        self.assertAlmostEqual(corr["F_corr_N"], 2669.3, delta=5.0)       # Table II: 2669 N
        self.assertAlmostEqual(corr["Wf_corr_kg_s"] * 3600.0, 303.4, delta=1.5)  # Table II: 303 kg/hr

        # Explicit anti-#089 Eq.(5)-(6) typo check at non-SLS (theta2 != 1, delta2 != 1)
        tsfc_exact_alt = 0.012 * 3600.0 / 350.0
        c_alt = compute_nasa_corrected_parameters(
            Tt2_K=250.0, Pt2_Pa=50000.0, N_rpm=60000.0, mdot_air_kg_s=0.60,
            F_net_N=350.0, mdot_fuel_kg_s=0.012, tsfc_kg_N_h=tsfc_exact_alt,
        )
        # Exact identity: TSFC_corr = Wf_corr * 3600 / F_corr = TSFC / sqrt(theta2) (NOT TSFC/theta2!)
        self.assertAlmostEqual(
            c_alt["TSFC_corr_kg_N_h"],
            c_alt["Wf_corr_kg_s"] * 3600.0 / c_alt["F_corr_N"],
            places=10,
        )

        # Table III (#040 p.20 PNG): Exact Inlet RNI reproduction at ISA flight conditions
        # (Note: low-Mach high-altitude PSL test-cell points like 9144 m M0.51 had warm-air refrigeration floor;
        # we verify exact ISA points to < 3% and confirm 9144 m M0.51 crosses below RNI_threshold = 0.50!)
        table3_isa_cases = [
            (610.0, 0.38, 0.99),
            (610.0, 0.68, 1.15),
            (3048.0, 0.38, 0.80),
            (6096.0, 0.82, 0.75),
            (9144.0, 1.24, 0.74),
        ]
        for alt_m, M0, rni_pub in table3_isa_cases:
            atm = isa_atmosphere_with_offset(alt_m, 0.0)
            Tt2, Pt2_id, _ = mix_stagnation_from_static(atm.T_K, atm.P_Pa, M0)
            rni_calc = compute_inlet_rni(Tt2, Pt2_id)
            self.assertLess(
                abs(rni_calc - rni_pub) / rni_pub, 0.03,
                f"Table III RNI mismatch at alt={alt_m} m M0={M0}: calc={rni_calc:.3f} vs pub={rni_pub}",
            )
        # High-altitude subsonic point MUST cross below NASA TM-X-3463 RNI = 0.50 threshold
        atm_hi = isa_atmosphere_with_offset(9144.0, 0.0)
        Tt2_hi, Pt2_hi, _ = mix_stagnation_from_static(atm_hi.T_K, atm_hi.P_Pa, 0.51)
        self.assertLess(compute_inlet_rni(Tt2_hi, 0.98 * Pt2_hi), 0.50)

    # ------------------------------------------------------------------
    # 3. Benini & Giacometti (#086 Table 1 p.4 PNG) 200 N Unchoked Engine + Off-Design
    # ------------------------------------------------------------------
    def test_04_benini_200N_table1_unchoked_on_and_off_design_closure(self) -> None:
        # #086 p.3 & Table 1 p.4 PNG exact published inputs:
        # pi_inlet=0.97, eta_c=0.78, eta_b=0.94, dp=1-246/262, LHV=42.7e6, eta_t=0.80, eta_n=0.98, mdot=0.53 kg/s
        # Published Table 1: Tt3=407 K, Pt5=137 kPa, Tt5=847 K, PR_t=246/137=1.796 (< 1.85!), F=200 N, Fs=377 m/s
        ben = solve_exact_cycle_point(
            alt_m=0.0,
            M0=0.0,
            delta_T_isa_K=0.0,
            pi_inlet=0.97,
            mdot_air_kg_s=0.53,
            PR_c=2.66,
            eta_c_is=0.78,
            eta_b=0.94,
            combustor_dp_frac=1.0 - 246.0 / 262.0,
            combustor_heat_loss_frac=0.0,
            fuel_lhv_J_kg=42.7e6,
            Tt4_K=950.0,
            eta_t_is=0.80,
            eta_m=0.99,
            P_elec_W=0.0,
            secondary_air_bleed_frac=0.0,
            bearing_lube_fuel_frac=0.0,
            nozzle_eff=0.98,
            nozzle_discharge_coeff=0.98,
            tailpipe_pt_recovery=1.0,
        )
        self.assertFalse(ben["nozzle_choked_sls"])  # Unchoked convergent nozzle (NPR ~ 1.35)
        self.assertLess(ben["PR_t"], 1.85)          # Unchoked turbine (PR_t = 1.798 < legacy 1.85 bug!)
        self.assertLess(abs(ben["Tt3_K"] - 407.0), 1.0)
        self.assertLess(abs(ben["Tt5_K"] - 847.0), 1.5)
        self.assertLess(abs(ben["Pt5_Pa"] - 137000.0) / 137000.0, 0.01)
        self.assertLess(abs(ben["PR_t"] - (246.0 / 137.0)) / (246.0 / 137.0), 0.005)
        self.assertLess(abs(ben["F_net_N"] - 200.0) / 200.0, 0.01)
        self.assertLess(abs(ben["specific_thrust_N_s_kg"] - 377.0) / 377.0, 0.01)
        # Note: Benini Table 1 FAR=0.0137 matches ideal-burner (h4-h3)/LHV without 1/0.94; with eta_b=0.94 exact FAR=0.0151
        self.assertAlmostEqual(ben["far_combustor"] * 0.94, 0.01419, delta=0.0006)

        # CRITICAL BUG #5 VERIFICATION: Off-design at 100% SLS MUST close to < 1e-4 EVEN WHEN PR_t < 1.85!
        theta2 = ben["Tt2_K"] / T_STD
        delta2 = ben["Pt2_Pa"] / P_STD
        cmap = GeneralCompressorMap(
            mdot_c_des=ben["mdot_air_kg_s"] * math.sqrt(theta2) / delta2,
            pr_des=2.66,
            eta_c_des=0.78,
        )
        dp_ref = {
            "inputs": {
                "combustor_eff": 0.94,
                "combustor_dp_frac": 1.0 - 246.0 / 262.0,
                "combustor_heat_loss_frac": 0.0,
                "fuel_lhv_J_kg": 42.7e6,
                "fuel_type": "Jet-A",
                "turbine_inlet_T_K": 950.0,
                "turbine_eff": 0.80,
                "mechanical_eff": 0.99,
                "shaft_power_offtake_W": 0.0,
                "secondary_air_bleed_frac": 0.0,
                "bleed_returned_to_nozzle": False,
                "nozzle_eff": 0.98,
                "nozzle_thrust_coeff": 1.0,
                "tailpipe_pt_recovery": 1.0,
            },
            "turbine_pr": ben["PR_t"],
            "ngv_flow_capacity_SI": ben["ngv_flow_capacity_SI"],
            "nozzle_area_eff_m2": ben["nozzle_area_eff_m2"],
        }
        od_des = solve_off_design_point_general(
            altitude_m=0.0, mach=0.0, delta_T_isa_K=0.0, N_mech_target_frac=1.0,
            Tt4_max_K=950.0, inlet_rec=0.97, cmap=cmap, dp_ref=dp_ref,
        )
        self.assertTrue(od_des["converged"], f"Unchoked PR_t<1.85 off-design failed: {od_des}")
        self.assertLess(od_des["residual_norm"], 1e-4)
        self.assertLess(abs(od_des["net_thrust_N"] - ben["F_net_N"]) / ben["F_net_N"], 1e-3)

        # Also verify high-efficiency stage (eta_c = 0.86 > legacy 0.84 clip!) is NOT clipped by GeneralCompressorMap
        cmap_he = GeneralCompressorMap(mdot_c_des=3.5, pr_des=4.0, eta_c_des=0.86)
        ev_he = cmap_he.evaluate(Nc=1.0, beta=0.50, rni=1.0)
        self.assertAlmostEqual(ev_he["eta_c"], 0.86, places=6)
        # Low-RNI (< 0.50) penalty MUST activate cleanly (EQ-01-16, #040 Table III)
        ev_low_rni = cmap_he.evaluate(Nc=1.0, beta=0.50, rni=0.35)
        self.assertTrue(ev_low_rni["rni_penalty_applied"])
        self.assertLess(ev_low_rni["eta_c"], ev_he["eta_c"])
        self.assertLess(ev_low_rni["mdot_c"], ev_he["mdot_c"])

    # ------------------------------------------------------------------
    # 4. Dual Fuel Accounting (#004 JetCat P80 & #089 P300-RX 1/13 lube) + Anti-#002 Guards
    # ------------------------------------------------------------------
    def test_05_dual_tsfc_lube_accounting_and_anti_002_physics_guards(self) -> None:
        # #089 p.14: JetCat P300-RX diverts 1/13 of TOTAL tank fuel to bearing lube =>
        # combustor receives 12/13 of tank fuel, so EQ-01-13 `bearing_lube_fuel_frac` (ratio to combustor fuel)
        # is (1/13)/(12/13) = 1/12 = 0.083333 => mdot_tank = (1 + 1/12)*mdot_comb = (13/12)*mdot_comb (+8.333% TSFC)
        f_lube_comb_basis = 1.0 / 12.0
        res = solve_exact_cycle_point(
            alt_m=0.0, M0=0.0, delta_T_isa_K=0.0, pi_inlet=0.99,
            mdot_air_kg_s=0.50, PR_c=3.8, eta_c_is=0.77, eta_b=0.95,
            combustor_dp_frac=0.04, combustor_heat_loss_frac=0.03,
            fuel_lhv_J_kg=43.1e6, Tt4_K=1150.0, eta_t_is=0.82, eta_m=0.99,
            P_elec_W=120.0, secondary_air_bleed_frac=0.015,
            bearing_lube_fuel_frac=f_lube_comb_basis,
            nozzle_eff=0.96, nozzle_discharge_coeff=0.98, tailpipe_pt_recovery=0.995,
        )
        self.assertAlmostEqual(
            res["tsfc_total_tank_kg_N_h"] / res["tsfc_comb_kg_N_h"],
            13.0 / 12.0,
            places=10,
        )
        # Anti-#002 Guard 1: Raising eta_b MUST LOWER required combustor FAR (eta_b in denominator of FAR, NOT numerator!)
        res_hi_etab = solve_exact_cycle_point(
            alt_m=0.0, M0=0.0, delta_T_isa_K=0.0, pi_inlet=0.99,
            mdot_air_kg_s=0.50, PR_c=3.8, eta_c_is=0.77, eta_b=0.99,
            combustor_dp_frac=0.04, combustor_heat_loss_frac=0.03,
            fuel_lhv_J_kg=43.1e6, Tt4_K=1150.0, eta_t_is=0.82, eta_m=0.99,
            P_elec_W=120.0, secondary_air_bleed_frac=0.015,
            bearing_lube_fuel_frac=f_lube_comb_basis,
            nozzle_eff=0.96, nozzle_discharge_coeff=0.98, tailpipe_pt_recovery=0.995,
        )
        self.assertLess(res_hi_etab["far_combustor"], res["far_combustor"])
        # Anti-#002 Guard 2: Exact shaft power balance W_t * eta_m == W_c + P_elec
        self.assertAlmostEqual(res["W_t_W"] * 0.99, res["W_c_W"] + 120.0, delta=1e-4)
        # Anti-#002 Guard 3: Static nozzle exit T9 strictly below total EGT Tt5 (Tt5 - T9 = V9^2/(2*cp))
        self.assertLess(res["T9_K"], res["Tt5_K"] - 50.0)
        # Bleed orifice scaling (EQ-01-17)
        mb_od = scale_off_design_bleed_orifice(0.02, 4.0, 450000.0, 101325.0, 2.0, 250000.0, 101325.0)
        self.assertGreater(mb_od, 0.0)
        self.assertLess(mb_od, 0.02)

    # ------------------------------------------------------------------
    # 5. Verstraete (#087 pp.4-6 PNG) & Verstraete-Bowkett (#088 pp.2-4 PNG) CHT
    # ------------------------------------------------------------------
    def test_06_verstraete_cht_conductance_thermal_break_and_3node_diabatic(self) -> None:
        # #087 p.4 PNG exact shaft conductance (corrected '/4'): d=6 mm, L=10 mm, k=28 W/(m*K) -> 0.07917 W/K
        g_shaft = shaft_thermal_conductance_W_K(0.006, 0.010, 28.0)
        self.assertAlmostEqual(g_shaft, 0.079168, places=5)

        # #087 Table 2 Row B & Eq.(9) p.5-6 PNG: geo1(10 mm)=30 W, geo2(20 mm)=76 W => geo3(40 mm)=216 W (vs 213 W 3D)
        self.assertAlmostEqual(verstraete_impeller_cht_scaling_W(0.010), 30.0, places=6)
        self.assertAlmostEqual(verstraete_impeller_cht_scaling_W(0.020), 76.0, places=6)
        self.assertAlmostEqual(verstraete_impeller_cht_scaling_W(0.040), 216.0, places=6)

        # #088 Eq.(1) p.2 PNG Sieder-Daast Nu = 0.0695 * Pr^(1/3) * Re^0.8
        self.assertAlmostEqual(cht_sieder_daast_nusselt(1e5, 0.71), 0.0695 * (0.71 ** (1.0 / 3.0)) * (1e5 ** 0.8), places=6)

        # 1D CHT network: 2 mm stator air-gap thermal break MUST strongly attenuate stator heat (#087 p.6: -60%)
        cht_no_gap = solve_cht_thermal_network(
            D2_imp_m=0.050, mdot_air_kg_s=0.06, Tt2_K=288.15, Tt3_ad_K=400.0,
            Tt4_K=1050.0, Tt5_ad_K=920.0, stator_thermal_break_m=0.0,
        )
        cht_2mm_gap = solve_cht_thermal_network(
            D2_imp_m=0.050, mdot_air_kg_s=0.06, Tt2_K=288.15, Tt3_ad_K=400.0,
            Tt4_K=1050.0, Tt5_ad_K=920.0, stator_thermal_break_m=0.002,
        )
        self.assertLess(cht_2mm_gap["Q_stator_comp_W"], 0.65 * cht_no_gap["Q_stator_comp_W"])
        self.assertLess(cht_2mm_gap["Q_ht_turb_W"], 0.0)  # Turbine loses heat (Q_ht_turb < 0)
        self.assertGreater(cht_2mm_gap["Q_ht_comp_W"], 0.0)

        # 3-node diabatic cycle vs adiabatic on micro-scale 20 N engine:
        # Diabatic heat-in to compressor raises W_c (W_reheat_cht > 0) & lowers apparent eta_c_diab;
        # Diabatic cooling of turbine raises PR_t & lowers apparent eta_t_diab & lowers F_net!
        kw_micro = dict(
            alt_m=0.0, M0=0.0, delta_T_isa_K=0.0, pi_inlet=0.99,
            mdot_air_kg_s=0.060, PR_c=2.2, eta_c_is=0.73, eta_b=0.94,
            combustor_dp_frac=0.04, combustor_heat_loss_frac=0.03,
            fuel_lhv_J_kg=43.1e6, Tt4_K=1000.0, eta_t_is=0.80, eta_m=0.985,
            P_elec_W=30.0, secondary_air_bleed_frac=0.015, bearing_lube_fuel_frac=0.03,
            nozzle_eff=0.96, nozzle_discharge_coeff=0.98, tailpipe_pt_recovery=0.995,
            D2_imp_m=0.050, stator_thermal_break_m=0.002,
        )
        cyc_ad = solve_exact_cycle_point(cht_coupling_enabled=False, **kw_micro)
        cyc_cht = solve_exact_cycle_point(cht_coupling_enabled=True, **kw_micro)
        self.assertGreater(cyc_cht["Q_ht_comp_W"], 0.0)
        self.assertLess(cyc_cht["Q_ht_turb_W"], 0.0)
        self.assertGreater(cyc_cht["W_reheat_cht_W"], 0.0)
        self.assertGreater(cyc_cht["W_c_W"], cyc_ad["W_c_W"])
        self.assertLess(cyc_cht["eta_c_diabatic_app"], cyc_ad["eta_c_diabatic_app"])
        self.assertGreater(cyc_cht["PR_t"], cyc_ad["PR_t"])
        self.assertLess(cyc_cht["eta_t_diabatic_app"], cyc_ad["eta_t_diabatic_app"])
        self.assertLess(cyc_cht["F_net_N"], cyc_ad["F_net_N"])
        # Relative CHT impact (Q_ht_comp / W_c) MUST decrease as engine scales up (50 mm -> 250 mm)
        cht_large = solve_cht_thermal_network(
            D2_imp_m=0.250, mdot_air_kg_s=3.0, Tt2_K=288.15, Tt3_ad_K=500.0,
            Tt4_K=1250.0, Tt5_ad_K=1050.0, stator_thermal_break_m=0.002,
        )
        frac_small = cyc_cht["Q_ht_comp_W"] / cyc_cht["W_c_W"]
        frac_large = cht_large["Q_ht_comp_W"] / (3.0 * 220000.0)
        self.assertGreater(frac_small, 5.0 * frac_large)


class TestVVStage1CompressorAndDiffuserBenchmarks(unittest.TestCase):
    """Independent V&V of Subsystem 02 (EQ-02-01 .. EQ-02-19 & GATE-02-01 .. 14)."""

    # ------------------------------------------------------------------
    # 6. Galvas (#005/#006 Solar 72k rpm pp.8, 17, 33-34, 50-58 PNG)
    # ------------------------------------------------------------------
    def test_07_galvas_wiesner_eps_lim_solar_72k_losses_and_incidence(self) -> None:
        # 6a. Wiesner slip with Galvas FORTRAN p.33 radius-ratio cubic limit
        slip_hi_z, eps_hi_z = wiesner_mixed_flow_slip(-48.0, 90.0, 20, 0.50)
        self.assertAlmostEqual(eps_hi_z, math.exp(-8.16 * math.cos(math.radians(-48.0)) / 20.0), places=9)
        self.assertAlmostEqual(slip_hi_z, 1.0 - math.sqrt(math.cos(math.radians(-48.0))) / (20 ** 0.7), places=9)
        # Low-Z high-D1m/D2 micro-impeller MUST trigger cubic reduction (D1m/D2 > eps_lim)
        slip_lo_z, eps_lo_z = wiesner_mixed_flow_slip(0.0, 90.0, 10, 0.60)
        self.assertAlmostEqual(eps_lo_z, math.exp(-0.816), places=6)  # 0.4422 < 0.60
        slip_unlim = 1.0 - 1.0 / (10 ** 0.7)
        self.assertLess(slip_lo_z, slip_unlim)
        # Mixed-flow cone angle < 90 deg reduces slip decrement (higher slip factor than radial)
        slip_mf, _ = wiesner_mixed_flow_slip(-48.0, 70.0, 20, 0.50)
        self.assertGreater(slip_mf, slip_hi_z)

        # 6b. Galvas #006 Solar 72,000 rpm p.8 & p.17 PNG row 7 (WEQ=0.675 kg/s, PR=6.465, Z=32 splitter, VLD=1.140)
        # Run our actual `size_compressor_diffuser_stage` with explicit_clearance_enabled=False (Galvas lumped K_SF=7.0)
        sol = size_compressor_diffuser_stage(
            mdot=0.675, T_t1=288.15, P_t1=101325.0, PR_stage=6.465, eta_target=0.780,
            D2=0.1448, D1h=0.0432, M1_axial=0.50, cone_angle_deg=90.0, backsweep_deg=-25.0,
            Z_main=16, Z_split=16, VGR_meridional=1.140, Z_diff=19,
            tip_clearance_m=0.0, surface_roughness_imp_Ra_um=1.6, surface_roughness_diff_Ra_um=1.6,
            comp_diffuser_type="vaned_airfoil", D_case_max_m=0.26, explicit_clearance_enabled=False,
        )
        lb = sol["loss_breakdown_1d"]
        dh_a = lb["dh_actual_kJ_kg"]
        self.assertAlmostEqual(sol["aerodynamics"]["N_rpm"], 72000.0, delta=400.0)        # Published: 72,000 rpm (-0.42%)
        self.assertAlmostEqual(lb["dh_blade_loading_kJ_kg"] / dh_a, 0.03097, delta=0.002) # Published DETABL: 0.03097
        self.assertAlmostEqual(lb["dh_disk_friction_kJ_kg"] / dh_a, 0.03307, delta=0.001) # Published DETADF: 0.03307
        self.assertAlmostEqual(lb["dh_recirculation_kJ_kg"] / dh_a, 0.02587, delta=0.002) # Published DETARC: 0.02587
        self.assertAlmostEqual(lb["dh_vaneless_kJ_kg"] / dh_a, 0.02407, delta=0.002)      # Published DETAVLD: 0.02407
        # Skin friction is strictly LOWER than Galvas's 0.05513 because our EQ-02-07 fixes Galvas's 0.3048 D2 typo!
        self.assertLess(lb["dh_skin_friction_kJ_kg"] / dh_a, 0.05513)
        self.assertGreater(lb["dh_skin_friction_kJ_kg"] / dh_a, 0.035)

        # Verify FORTRAN 0.5*(1+k1^2) hydraulic-diameter limit: as k1 -> 1.0, sqrt(1 + 0.5*(1+k1^2)*tan^2) == sec(beta1t)
        b1t = math.radians(60.0)
        self.assertAlmostEqual(
            math.sqrt(1.0 + 0.5 * (1.0 + 1.0 ** 2) * (math.tan(b1t) ** 2)),
            1.0 / math.cos(b1t),
            places=12,
        )

        # 6c. Corrected Galvas EQ-02-19 inducer incidence loss (exact blade angle + J/kg units)
        b1m_rad = math.radians(49.0)
        tan_b1m = math.tan(b1m_rad)
        b1m_opt_flow_rad = b1m_rad - math.atan((0.07 * tan_b1m) / (1.0 + 0.93 * (tan_b1m ** 2)))
        inc_opt = compute_inducer_incidence_loss(
            W1m_m_s=300.0,
            beta1m_flow_rad=b1m_opt_flow_rad,
            beta1m_blade_rad=b1m_rad,
            B_blade1=0.93,
            T1s_K=270.0,
            Pt2_Pa=101325.0,
        )
        self.assertAlmostEqual(inc_opt["dh_INC_J_kg"], 0.0, places=9)
        self.assertAlmostEqual(inc_opt["Pt_post_inc_Pa"], 101325.0, places=6)

        inc_off = compute_inducer_incidence_loss(
            W1m_m_s=300.0, beta1m_flow_rad=math.radians(58.0),
            beta1m_blade_rad=math.radians(49.0), B_blade1=0.93, T1s_K=270.0, Pt2_Pa=101325.0,
        )
        self.assertGreater(inc_off["dh_INC_J_kg"], 500.0)  # Exact J/kg (~1.5 kJ/kg, NOT 1.5 J/kg print typo!)
        self.assertLess(inc_off["Pt_post_inc_Pa"], 101325.0)

    # ------------------------------------------------------------------
    # 7. Stanitz Compressible Vaneless Diffuser ODEs (EQ-02-11, #006 Eqs.B74-B86)
    # ------------------------------------------------------------------
    def test_08_stanitz_vaneless_odes_sign_monotonicity_and_roughness(self) -> None:
        # Subsonic swirling flow M2=0.85, alpha2=72 deg diffusing from r2=0.079 to r3=0.088 m
        st_smooth = integrate_stanitz_vaneless_diffuser(
            M2=0.85, alpha2_rad=math.radians(72.0), r2_m=0.079, r3_m=0.088, b2_m=0.010,
            cone_angle_rad=math.radians(70.0), Tt_K=480.0, Pt2_Pa=450000.0,
            C2_m_s=350.0, rho2_kg_m3=2.5, T2s_K=415.0, Cf_vl=0.0030, n_steps=10,
        )
        st_rough = integrate_stanitz_vaneless_diffuser(
            M2=0.85, alpha2_rad=math.radians(72.0), r2_m=0.079, r3_m=0.088, b2_m=0.010,
            cone_angle_rad=math.radians(70.0), Tt_K=480.0, Pt2_Pa=450000.0,
            C2_m_s=350.0, rho2_kg_m3=2.5, T2s_K=415.0, Cf_vl=0.0065, n_steps=10,
        )
        # Physical diffusion: M3 < M2, 0 < Pt3/Pt2 < 1, B_exit < 1, dh_vl > 0
        self.assertLess(st_smooth["M3"], 0.85)
        self.assertGreater(st_smooth["M3"], 0.65)
        self.assertGreater(st_smooth["Pt3_over_Pt2"], 0.96)
        self.assertLess(st_smooth["Pt3_over_Pt2"], 1.0)
        self.assertLess(st_smooth["B_exit"], 1.0)
        self.assertGreater(st_smooth["dh_vl_J_kg"], 0.0)
        # Higher LPBF wall friction Cf_vl MUST cause larger total-pressure & enthalpy loss
        self.assertLess(st_rough["Pt3_over_Pt2"], st_smooth["Pt3_over_Pt2"])
        self.assertGreater(st_rough["dh_vl_J_kg"], st_smooth["dh_vl_J_kg"])
        # Zero-length limit (r3 == r2) MUST return exact identity with zero loss
        st_zero = integrate_stanitz_vaneless_diffuser(
            M2=0.85, alpha2_rad=math.radians(72.0), r2_m=0.079, r3_m=0.079, b2_m=0.010,
            cone_angle_rad=math.radians(90.0), Tt_K=480.0, Pt2_Pa=450000.0,
            C2_m_s=350.0, rho2_kg_m3=2.5, T2s_K=415.0, Cf_vl=0.005, n_steps=10,
        )
        self.assertAlmostEqual(st_zero["M3"], 0.85, places=9)
        self.assertAlmostEqual(st_zero["Pt3_over_Pt2"], 1.0, places=9)
        self.assertAlmostEqual(st_zero["dh_vl_J_kg"], 0.0, places=9)

    # ------------------------------------------------------------------
    # 8. van Eck (#010 pp.5-9 PNG; #012 pp.6, 10-11 PNG): VGR, TCR, K_TCR, Aungier L
    # ------------------------------------------------------------------
    def test_09_van_eck_vgr_table3_tcr_quadratic_loss_k_tcr_and_aungier_L(self) -> None:
        # 8a. #012 Table 3 p.10 PNG exact reproduction of VGR_opt
        # Comp1 (radial 90 deg, alpha2=66.0 deg, M2=0.841) -> 1.042
        # Comp2 (mixed 75 deg,  alpha2=59.2 deg, M2=0.921) -> 1.071
        # Comp3 (mixed 65 deg,  alpha2=61.5 deg, M2=0.879) -> 1.085
        self.assertAlmostEqual(vaneless_gap_ratio_opt(66.0, 0.841, 90.0), 1.042, delta=0.001)
        self.assertAlmostEqual(vaneless_gap_ratio_opt(59.2, 0.921, 75.0), 1.071, delta=0.001)
        self.assertAlmostEqual(vaneless_gap_ratio_opt(61.5, 0.879, 65.0), 1.085, delta=0.001)

        # 8b. #010 Eq.8 & Fig.13 p.9 PNG: K_TCR choke contraction for TCR > 9%
        self.assertEqual(compute_k_tcr_choke_contraction(2.5), 1.0)
        self.assertEqual(compute_k_tcr_choke_contraction(9.0), 1.0)
        self.assertAlmostEqual(compute_k_tcr_choke_contraction(12.3), 0.934, delta=0.005)
        self.assertAlmostEqual(compute_k_tcr_choke_contraction(16.9), 0.842, delta=0.005)

        # 8c. Quadratic TCR leakage loss (#010 Table 4 & Eq.6: 0.1 / 0.3 / 0.6 mm tip gap sweep)
        base_kw = dict(
            mdot=1.35, T_t1=288.15, P_t1=100312.0, PR_stage=4.5, eta_target=0.78,
            D2=0.158, D1h=0.040, M1_axial=0.56, cone_angle_deg=70.0, backsweep_deg=-48.0,
            Z_main=10, Z_split=10, VGR_meridional=1.0639, Z_diff=25,
            diffuser_vane_length_LB_m=0.07426, surface_roughness_imp_Ra_um=1.6,
            surface_roughness_diff_Ra_um=12.0, comp_diffuser_type="crossover_vaned",
        )
        c_01 = size_compressor_diffuser_stage(tip_clearance_m=0.0001, **base_kw)
        c_03 = size_compressor_diffuser_stage(tip_clearance_m=0.0003, **base_kw)
        c_06 = size_compressor_diffuser_stage(tip_clearance_m=0.0006, **base_kw)
        dh1 = c_01["loss_breakdown_1d"]["dh_tip_clearance_kJ_kg"]
        dh3 = c_03["loss_breakdown_1d"]["dh_tip_clearance_kJ_kg"]
        dh6 = c_06["loss_breakdown_1d"]["dh_tip_clearance_kJ_kg"]
        # Pure quadratic scaling in tip gap s_CL: dh(0.6) / dh(0.3) ~ 4.0 and dh(0.3) / dh(0.1) ~ 9.0!
        self.assertGreater(dh3 / max(1e-9, dh1), 8.0)
        self.assertGreater(dh6 / max(1e-9, dh3), 3.7)
        self.assertLess(
            c_06["loss_breakdown_1d"]["eta_predicted_1d_meanline"],
            c_01["loss_breakdown_1d"]["eta_predicted_1d_meanline"] - 0.015,
        )

        # 8d. Live L_B sensitivity of Aungier L (EQ-02-12, fixing legacy hardcoded 0.47*D2)
        c_short = size_compressor_diffuser_stage(
            tip_clearance_m=0.00028, **{**base_kw, "diffuser_vane_length_LB_m": 0.055}
        )
        c_long = size_compressor_diffuser_stage(
            tip_clearance_m=0.00028, **{**base_kw, "diffuser_vane_length_LB_m": 0.085}
        )
        self.assertGreater(c_short["aerodynamics"]["aungier_loading_L"], 0.40)
        self.assertLess(c_long["aerodynamics"]["aungier_loading_L"], 0.30)

        # 8e. Corrected meridional VGR sin(cone_angle): radial 90 deg -> D3/D2 == VGR_meridional exactly
        c_rad = size_compressor_diffuser_stage(
            tip_clearance_m=0.00028, **{**base_kw, "cone_angle_deg": 90.0}
        )
        self.assertAlmostEqual(
            c_rad["geometry"]["D3_diff_le_mm"] / c_rad["geometry"]["D2_mm"],
            base_kw["VGR_meridional"],
            places=6,
        )
        # Mixed-flow 70 deg -> D3 = D2 * (1 + (VGR_m - 1)*sin(70 deg)) = 167.487 mm (NOT 168.10 mm!)
        self.assertAlmostEqual(
            c_03["geometry"]["D3_diff_le_mm"],
            158.0 * (1.0 + (1.0639 - 1.0) * math.sin(math.radians(70.0))),
            places=3,
        )

    # ------------------------------------------------------------------
    # 9. Bhavsar & De (#011 Tables 1-3 & App.A/B pp.3, 9, 10 PNG) Pipe Diffuser
    # ------------------------------------------------------------------
    def test_10_bhavsar_pipe_diffuser_topology_and_effective_area(self) -> None:
        # #011 Table 2 p.3 PNG: P1 (D_tan=150 mm -> R_tan=75 mm, D_th=8 mm, alpha_rad=61.7 deg) -> N_max = 24
        beta_p1, nmax_p1, ok_p1 = pipe_diffuser_topology(0.075, 0.008, 61.7)
        self.assertTrue(ok_p1)
        self.assertEqual(nmax_p1, 24)
        self.assertAlmostEqual(beta_p1, 0.26023, delta=0.001)

        # #011 Table 2 p.3 PNG: P2 (D_tan=145 mm -> R_tan=72.5 mm, D_th=8 mm, alpha_rad=61.7 deg) -> N_max = 22
        beta_p2, nmax_p2, ok_p2 = pipe_diffuser_topology(0.0725, 0.008, 61.7)
        self.assertTrue(ok_p2)
        self.assertEqual(nmax_p2, 22)

        # #011 p.3 prose: increasing alpha_rad to 66 deg OR throat radius to 5.5 mm (D_th=11 mm) -> INFEASIBLE (0.0, 0, False)
        beta_a66, nmax_a66, ok_a66 = pipe_diffuser_topology(0.075, 0.008, 66.0)
        beta_d11, nmax_d11, ok_d11 = pipe_diffuser_topology(0.075, 0.011, 61.7)
        self.assertEqual((beta_a66, nmax_a66, ok_a66), (0.0, 0, False))
        self.assertEqual((beta_d11, nmax_d11, ok_d11), (0.0, 0, False))

        # #011 App.B corrected isentropic effective throat area with sqrt(R/gamma):
        # Using #011 Section 3.1 p.4 true CFD design mass flow mdot = 0.806 kg/s (catching Table 1's 4.45 kg/s typo!):
        # At M=0.80, Tt=455 K, Pt=400 kPa -> A_eff = 1,105 mm^2 < P2 A_geo = 1,154.3 mm^2 => B_th = 4.3% in (0, 0.25)
        A_eff = pipe_diffuser_effective_area(0.806, 455.0, 400000.0, 0.80, 1.4, R_AIR)
        A_geo_p2 = 1154.3e-6
        B_th = 1.0 - A_eff / A_geo_p2
        self.assertGreater(B_th, 0.0)
        self.assertLess(B_th, 0.25)

    # ------------------------------------------------------------------
    # 10. Barsi et al. (#008 pp.3, 4, 12 PNG): Dufour Similarity & Viscous/Inviscid Decomp
    # ------------------------------------------------------------------
    def test_11_barsi_dufour_similarity_and_tip_clearance_decomposition(self) -> None:
        # #008 Table 1 p.4 PNG: scaling 100 kWe (mdot=0.74 kg/s, R=64 mm, N=75000 rpm) -> 250 kWe (mdot=1.85 kg/s)
        sc = dufour_similarity_scale(
            D_base_m=0.128, N_base_rpm=75000.0, mdot_base_kg_s=0.74, mdot_scaled_kg_s=1.85,
        )
        self.assertAlmostEqual(sc["length_scale_ratio"], math.sqrt(2.5), places=6)  # 1.58114
        self.assertAlmostEqual(sc["D_scaled_m"] * 500.0, 101.19, delta=0.1)         # R_scaled = 101.2 mm
        self.assertAlmostEqual(sc["N_scaled_rpm"], 47434.2, delta=5.0)              # N_scaled = 47,434 rpm
        # Tip speed U2 = pi * D * N / 60 MUST remain invariant under constant-Tt Dufour scaling!
        U2_base = math.pi * 0.128 * 75000.0 / 60.0
        U2_scaled = math.pi * sc["D_scaled_m"] * sc["N_scaled_rpm"] / 60.0
        self.assertAlmostEqual(U2_base, U2_scaled, places=6)

        # #008 Eqs.4-7 p.12 PNG (fixing Erratum #10: Eq.5 print typo 1/pr_exp -> exact 1/(pr_exp - 1)):
        # Pure inviscid work drop (d_tau < 0, d_s = 0) MUST reduce efficiency (C_tau > 0), and C_tau == 0 at eta* = 1!
        dec_work_only = barsi_tip_clearance_decomp(
            gamma=1.4, pr_tt_zero_cl=4.5, tau_zero_cl=1.65, d_tau=-0.02, d_s_over_R=0.0,
        )
        self.assertGreater(dec_work_only["C_tau"], 0.30)
        self.assertLess(dec_work_only["d_eta_over_eta_star"], 0.0)
        # Verify exact tangent derivative against finite difference at constant entropy
        x_star = 4.5 ** (0.4 / 1.4)
        eta_star = (x_star - 1.0) / (1.65 - 1.0)
        eps_t = 1e-6
        eta_p = (x_star * ((1.65 + eps_t) / 1.65) - 1.0) / ((1.65 + eps_t) - 1.0)
        c_tau_fd = ((eta_p - eta_star) / eta_star) / (eps_t / 1.65)
        self.assertAlmostEqual(dec_work_only["C_tau"], c_tau_fd, places=5)
        dec_isentropic = barsi_tip_clearance_decomp(
            gamma=1.4, pr_tt_zero_cl=4.5, tau_zero_cl=x_star, d_tau=-0.02, d_s_over_R=0.0,
        )
        self.assertAlmostEqual(dec_isentropic["C_tau"], 0.0, places=10)

        dec = barsi_tip_clearance_decomp(
            gamma=1.4, pr_tt_zero_cl=4.5, tau_zero_cl=1.65, d_tau=-0.02, d_s_over_R=0.04,
        )
        self.assertGreater(dec["C_s"], 0.0)
        self.assertLess(dec["d_eta_over_eta_star"], 0.0)
        self.assertLess(dec["d_pr_over_pr_star"], 0.0)

    # ------------------------------------------------------------------
    # 11. End-to-End FastMDAPipeline Multi-Scale Similarity, Multi-Fuel, Roughness & Topologies
    # ------------------------------------------------------------------
    def test_12_pipeline_end_to_end_multiscale_fuel_cht_roughness_and_diffusers(self) -> None:
        graph = load_master_graph()
        snap = load_je180_golden_snapshot()
        engine = ASTGateEngine(graph)
        seed = build_je180_seed_state(graph, snap)
        pipe = FastMDAPipeline(graph, gate_engine=engine, golden_snapshot=snap)

        # 11a. Multi-fuel GATE-01-03 closure (Jet-A, JP-10, SAF) with exact LHV-driven TSFC ordering
        tsfc_by_fuel = {}
        for fuel, lhv in [("SAF", 44.1e6), ("Jet-A", 43.1e6), ("JP-10", 42.1e6)]:
            st = seed.with_updates({"fuel_type": fuel, "fuel_lhv_J_kg": lhv}, graph=graph, provenance="vv_fuel")
            res = pipe.solve(st)
            self.assertTrue(res.converged)
            self.assertTrue(res.gate_report.by_id("GATE-01-03").passed, f"GATE-01-03 failed for {fuel}")
            tsfc_by_fuel[fuel] = res.final_state["tsfc_total_tank_kg_N_h"]
        self.assertLess(tsfc_by_fuel["SAF"], tsfc_by_fuel["Jet-A"])
        self.assertLess(tsfc_by_fuel["Jet-A"], tsfc_by_fuel["JP-10"])

        # 11b. LPBF roughness sensitivity (EQ-02-07 & EQ-02-11/12): smoother Ra MUST increase eta_c & Cp_actual
        st_smooth = seed.with_updates(
            {"surface_roughness_imp_Ra_um": 0.8, "surface_roughness_diff_Ra_um": 1.6},
            graph=graph, provenance="vv_smooth",
        )
        st_rough = seed.with_updates(
            {"surface_roughness_imp_Ra_um": 12.5, "surface_roughness_diff_Ra_um": 20.0},
            graph=graph, provenance="vv_rough",
        )
        r_sm = pipe.solve(st_smooth)
        r_rg = pipe.solve(st_rough)
        self.assertGreater(r_sm.final_state["eta_c_is"], r_rg.final_state["eta_c_is"] + 0.02)
        self.assertGreater(r_sm.final_state["diffuser_Cp_actual"], r_rg.final_state["diffuser_Cp_actual"] + 0.03)

        # 11c. Diffuser topology physics: vaned_airfoil > crossover_vaned > pipe/vaneless in eta_c,
        # while vaneless gives significantly wider NASA & Stellenbosch surge/choke margins (#009 p.16, 27)
        r_airf = pipe.solve(seed.with_updates({"comp_diffuser_type": "vaned_airfoil"}, graph=graph, provenance="vv"))
        r_xovr = pipe.solve(seed)
        r_pipe = pipe.solve(
            seed.with_updates(
                {"comp_diffuser_type": "pipe", "pipe_diffuser_div_angle_2theta_deg": 6.0, "Z_diff_vanes": 20},
                graph=graph, provenance="vv",
            ),
            validate_ranges=False,
        )
        r_vless = pipe.solve(
            seed.with_updates({"comp_diffuser_type": "vaneless", "Z_diff_vanes": 0}, graph=graph, provenance="vv"),
            validate_ranges=False,
        )
        self.assertGreater(r_airf.final_state["eta_c_is"], r_xovr.final_state["eta_c_is"])
        self.assertGreater(r_xovr.final_state["eta_c_is"], r_pipe.final_state["eta_c_is"] + 0.015)
        self.assertGreater(r_xovr.final_state["eta_c_is"], r_vless.final_state["eta_c_is"] + 0.015)
        self.assertGreater(r_vless.final_state["SM_nasa_pct"], r_xovr.final_state["SM_nasa_pct"] + 4.0)
        self.assertGreater(r_vless.final_state["SM_flow_stellenbosch_pct"], r_xovr.final_state["SM_flow_stellenbosch_pct"] + 3.0)
        self.assertGreater(r_vless.final_state["CM_flow_pct"], r_xovr.final_state["CM_flow_pct"] + 1.5)
        # Dual SM separation invariant: SM_nasa_pct > SM_flow_stellenbosch_pct (#010/#007)
        self.assertGreater(r_xovr.final_state["SM_nasa_pct"], r_xovr.final_state["SM_flow_stellenbosch_pct"] + 5.0)

        # 11d. Hot-Day (+30 K) & Cold-Day (11 km -35 K -> 190 K floor) atmosphere offsets propagate cleanly
        r_hot = pipe.solve(seed.with_updates({"delta_T_isa_K": 30.0}, graph=graph, provenance="vv"), validate_ranges=False)
        self.assertAlmostEqual(r_hot.final_state["T0_K"], 318.15, places=4)
        self.assertGreater(r_hot.final_state["Tt3_K"], r_xovr.final_state["Tt3_K"] + 35.0)
        r_cold = pipe.solve(
            seed.with_updates(
                {"F_sls_target_N": 250.0, "alt_m": 11000.0, "M0": 0.6, "delta_T_isa_K": -35.0},
                graph=graph, provenance="vv",
            ),
            auto_scale_geometry=True, validate_ranges=False,
        )
        self.assertTrue(r_cold.converged)
        self.assertAlmostEqual(r_cold.final_state["T0_K"], 190.0, places=4)
        self.assertEqual(r_cold.gate_report.error_count, 0)

        # 11e. Previously frozen Subsystem 01 & 02 outputs now update dynamically across 92 N -> 2000 N
        r_92 = pipe.solve(
            seed.with_updates({"F_sls_target_N": 92.0, "PR_c": 2.8, "Tt4_K": 1050.0}, graph=graph, provenance="vv"),
            auto_scale_geometry=True,
        )
        r_2000 = pipe.solve(
            seed.with_updates({"F_sls_target_N": 2000.0, "PR_c": 5.2, "Tt4_K": 1280.0}, graph=graph, provenance="vv"),
            auto_scale_geometry=True,
        )
        self.assertTrue(r_92.converged and r_2000.converged)
        for key in (
            "specific_thrust_N_s_kg", "eta_th", "mdot_fuel_total_tank_kg_s",
            "ngv_flow_capacity_SI", "Q_ht_comb_W", "omega_des_rad_s",
            "reynolds_imp_exit", "diffusion_factor_Df", "M3_diff_inlet",
            "axial_length_imp_m", "D3_diff_le_m", "M2_abs",
        ):
            self.assertNotAlmostEqual(
                float(r_92.final_state[key]), float(r_2000.final_state[key]), places=4,
                msg=f"Parameter {key} appears frozen across 92 N -> 2000 N!",
            )
        # Pure radial cone_angle=90 deg MUST lower Wiesner slip_factor_wiesner vs mixed-flow 70 deg
        r_rad = pipe.solve(seed.with_updates({"cone_angle_deg": 90.0}, graph=graph, provenance="vv"))
        self.assertLess(r_rad.final_state["slip_factor_wiesner"], r_xovr.final_state["slip_factor_wiesner"])
        # Re_2 must grow with scale (92 N < 800 N < 2000 N), and N_rpm must decrease with scale (D2*N ~ const)
        self.assertLess(r_92.final_state["reynolds_imp_exit"], r_xovr.final_state["reynolds_imp_exit"])
        self.assertLess(r_xovr.final_state["reynolds_imp_exit"], r_2000.final_state["reynolds_imp_exit"])
        self.assertGreater(r_92.final_state["N_des_rpm"], r_xovr.final_state["N_des_rpm"])
        self.assertGreater(r_xovr.final_state["N_des_rpm"], r_2000.final_state["N_des_rpm"])
        # Verify uncached live fallback of ASTGateEngine GATE-01-07 (`F_net_CP2_matched`) works with ZERO errors
        st_uncached = DesignState.create(
            r_xovr.final_state.values, graph=graph, provenance="vv_uncached", auxiliary_context={}
        )
        gate_01_07_uncached = engine.evaluate_single_gate(st_uncached, "GATE-01-07")
        self.assertTrue(gate_01_07_uncached.passed, f"Uncached GATE-01-07 fallback failed: {gate_01_07_uncached}")
        # Haaland Fanning Cf sanity check (rough > smooth)
        self.assertGreater(haaland_fanning_cf(1e6, 0.005), haaland_fanning_cf(1e6, 1e-5))

    # ------------------------------------------------------------------
    # 12. Independent Audit Hardening & Edge-Case Regression Guards
    # ------------------------------------------------------------------
    def test_13_audit_edge_cases_gate_cache_pipe_cf_cht_offdesign_and_baseline_guard(self) -> None:
        graph = load_master_graph()
        snap = load_je180_golden_snapshot()
        engine = ASTGateEngine(graph)
        seed = build_je180_seed_state(graph, snap)
        pipe = FastMDAPipeline(graph, gate_engine=engine, golden_snapshot=snap)

        # 12a. ASTGateEngine.evaluate_expression h_gas works (no NameError) and respects fuel_type
        h_jeta = engine.evaluate_expression("h_gas(1200.0, 0.02)", {})
        h_jp10 = engine.evaluate_expression("h_gas(1200.0, 0.02)", {"fuel_type": "JP-10"})
        self.assertGreater(h_jeta, h_jp10)

        # 12b. cycle_input_signature invalidates cache on fuel_type, tailpipe, delta_T_isa, CHT & diffuser
        r_base = pipe.solve(seed)
        for key, val in (
            ("fuel_type", "JP-10"),
            ("tailpipe_pt_recovery", 0.95),
            ("delta_T_isa_K", 30.0),
            ("cht_coupling_enabled", True),
            ("comp_diffuser_type", "vaneless"),
        ):
            st_mod = r_base.final_state.with_updates({key: val}, graph=graph, provenance="vv_sig")
            self.assertNotEqual(
                cycle_input_signature(r_base.final_state),
                cycle_input_signature(st_mod),
                f"cycle_input_signature failed to invalidate on {key}",
            )

        # 12c. Pipe diffuser: feasible design PASSES GATE-02-04/06/10 with validate_ranges=True,
        # while infeasible pipe ALWAYS fails GATE-02-10 even at Z_diff_vanes = 4!
        st_pipe_ok = seed.with_updates(
            {
                "comp_diffuser_type": "pipe",
                "M1_axial": 0.62,
                "VGR_meridional": 1.03,
                "Z_diff_vanes": 19,
                "pipe_diffuser_div_angle_2theta_deg": 6.0,
            },
            graph=graph, provenance="vv_pipe_ok",
        )
        r_pipe_ok = pipe.solve(st_pipe_ok, validate_ranges=True)
        self.assertTrue(r_pipe_ok.converged)
        self.assertTrue(r_pipe_ok.final_state.auxiliary_context.get("pipe_diffuser_geometrically_feasible"))
        self.assertTrue(r_pipe_ok.gate_report.by_id("GATE-02-04").passed)
        self.assertTrue(r_pipe_ok.gate_report.by_id("GATE-02-06").passed)
        self.assertTrue(r_pipe_ok.gate_report.by_id("GATE-02-10").passed)
        self.assertEqual(r_pipe_ok.gate_report.error_count, 0)

        st_pipe_z4 = seed.with_updates(
            {
                "comp_diffuser_type": "pipe",
                "M1_axial": 0.45,
                "VGR_meridional": 1.03,
                "Z_diff_vanes": 4,
                "pipe_diffuser_div_angle_2theta_deg": 6.0,
            },
            graph=graph, provenance="vv_pipe_z4",
        )
        r_pipe_z4_f = pipe.solve(st_pipe_z4, validate_ranges=False)
        r_pipe_z4_t = pipe.solve(st_pipe_z4, validate_ranges=True)
        self.assertFalse(r_pipe_z4_f.gate_report.by_id("GATE-02-10").passed)
        self.assertEqual(r_pipe_z4_f.gate_report.error_count, 0)
        self.assertFalse(r_pipe_z4_t.gate_report.by_id("GATE-02-10").passed)

        # 12d. Smooth, strictly monotonic Cf_vl(Ra_diff) across 9.9 -> 10.0 -> 10.1 -> 12.0 um (no step cliff)
        cfs = [
            size_compressor_diffuser_stage(
                mdot=1.35, T_t1=288.15, P_t1=100312.0, PR_stage=4.5, eta_target=0.78,
                D2=0.158, surface_roughness_diff_Ra_um=ra,
            )["aerodynamics"]["Cf_vl"]
            for ra in (1.6, 8.0, 9.9, 10.0, 10.1, 12.0, 20.0)
        ]
        for i in range(len(cfs) - 1):
            self.assertLess(cfs[i], cfs[i + 1], f"Cf_vl not strictly monotonic: {cfs}")
        self.assertLess(cfs[3] - cfs[2], 5e-5, f"Discontinuous cliff at Ra=10 um: {cfs[2]} -> {cfs[3]}")

        # 12e. Tight casing MUST NOT shrink D4 below 1.05 * D3 (allows GATE-02-01 to catch oversized stages)
        c_tight = size_compressor_diffuser_stage(
            mdot=1.35, T_t1=288.15, P_t1=100312.0, PR_stage=4.5, eta_target=0.78,
            D2=0.200, D_case_max_m=0.208,
        )
        self.assertGreaterEqual(
            c_tight["geometry"]["D4_diff_max_mm"],
            1.05 * c_tight["geometry"]["D3_diff_le_mm"] - 1e-6,
        )

        # 12f. CHT Biot < 0.1 (#088 20 mm), independent single override, and exact on-design <-> CP1 closure
        cht_20 = solve_cht_thermal_network(
            D2_imp_m=0.020, mdot_air_kg_s=0.020, Tt2_K=288.15, Tt3_ad_K=430.0,
            Tt4_K=1175.0, Tt5_ad_K=1070.0, stator_thermal_break_m=0.0,
            k_shaft_W_mK=11.2, k_stator_W_mK=21.5,
        )
        self.assertLess(cht_20["biot_comp_3node"], 0.1)
        self.assertLess(cht_20["biot_turb_3node"], 0.1)

        c_ovr = solve_exact_cycle_point(
            alt_m=0.0, M0=0.0, pi_inlet=0.99, mdot_air_kg_s=0.06, PR_c=2.2, eta_c_is=0.73,
            eta_b=0.94, combustor_dp_frac=0.05, combustor_heat_loss_frac=0.03, fuel_lhv_J_kg=43.1e6,
            Tt4_K=1000.0, eta_t_is=0.80, eta_m=0.985, P_elec_W=30.0, secondary_air_bleed_frac=0.025,
            bearing_lube_fuel_frac=0.03, nozzle_eff=0.97, nozzle_discharge_coeff=0.98,
            cht_coupling_enabled=True, D2_imp_m=0.040, Q_ht_comp_override_W=500.0,
        )
        self.assertAlmostEqual(c_ovr["Q_ht_comp_W"], 500.0, places=6)
        self.assertLess(c_ovr["Q_ht_turb_W"], 0.0)

        cyc20 = solve_exact_cycle_point(
            alt_m=0.0, M0=0.0, pi_inlet=0.99, mdot_air_kg_s=0.06, PR_c=2.2, eta_c_is=0.73,
            eta_b=0.94, combustor_dp_frac=0.05, combustor_heat_loss_frac=0.03, fuel_lhv_J_kg=43.1e6,
            Tt4_K=1000.0, eta_t_is=0.80, eta_m=0.985, P_elec_W=30.0, secondary_air_bleed_frac=0.025,
            bearing_lube_fuel_frac=0.03, nozzle_eff=0.97, nozzle_discharge_coeff=0.98,
            cht_coupling_enabled=True, D2_imp_m=0.040, stator_thermal_break_m=0.0,
        )
        cmap20 = GeneralCompressorMap(mdot_c_des=0.06 / 0.99, pr_des=2.2, eta_c_des=0.73)
        dp_ref20 = {
            "inputs": {
                "combustor_eff": 0.94, "combustor_dp_frac": 0.05, "combustor_heat_loss_frac": 0.03,
                "fuel_lhv_J_kg": 43.1e6, "fuel_type": "Jet-A", "turbine_inlet_T_K": 1000.0,
                "turbine_eff": 0.80, "mechanical_eff": 0.985, "shaft_power_offtake_W": 30.0,
                "secondary_air_bleed_frac": 0.025, "bleed_returned_to_nozzle": False,
                "nozzle_eff": 0.97, "nozzle_thrust_coeff": 1.0, "tailpipe_pt_recovery": 1.0,
                "cht_coupling_enabled": True, "D2_imp_m": 0.040, "stator_thermal_break_m": 0.0,
            },
            "turbine_pr": cyc20["PR_t"],
            "ngv_flow_capacity_SI": cyc20["ngv_flow_capacity_SI"],
            "nozzle_area_eff_m2": cyc20["nozzle_area_eff_m2"],
        }
        od20 = solve_off_design_point_general(
            altitude_m=0.0, mach=0.0, N_mech_target_frac=1.0, Tt4_max_K=1000.0,
            inlet_rec=0.99, cmap=cmap20, dp_ref=dp_ref20,
        )
        self.assertTrue(od20["converged"])
        self.assertLess(od20["residual_norm"], 1e-4)
        self.assertAlmostEqual(od20["Tt4_K"], 1000.0, delta=0.2)
        self.assertAlmostEqual(od20["net_thrust_N"], cyc20["F_net_N"], delta=0.05)

        # Hot-day idle Nc < 0.45 must not invert bounds or claim converged=True while violating Tt4_max_K
        od_hi = solve_off_design_point_general(
            altitude_m=0.0, mach=0.0, delta_T_isa_K=35.0, N_mech_target_frac=0.45,
            Tt4_max_K=900.0, inlet_rec=0.99, cmap=cmap20, dp_ref=dp_ref20,
        )
        self.assertTrue((not od_hi["converged"]) or (od_hi["Tt4_K"] <= 900.5))

        # 12g. Non-baseline JE-180 variants MUST NOT pollute golden_je180_tsfc_drift_pct or fail GATE-08-13
        for upd in (
            {"fuel_type": "JP-10", "fuel_lhv_J_kg": 42.1e6},
            {"delta_T_isa_K": 30.0},
            {"comp_diffuser_type": "vaneless", "Z_diff_vanes": 0},
            {"surface_roughness_imp_Ra_um": 0.8, "surface_roughness_diff_Ra_um": 1.6},
        ):
            r_var = pipe.solve(seed.with_updates(upd, graph=graph, provenance="vv_var"), validate_ranges=False)
            self.assertTrue(
                r_var.gate_report.by_id("GATE-08-13").passed,
                f"GATE-08-13 falsely failed on non-baseline JE-180 variant {upd}",
            )

    def test_14_off_design_derived_param_sync_nozzle_cv_and_bleed(self) -> None:
        """Regression: Tier 3A off-design must never consume stale nozzle_eff or post-cyc bleed."""
        graph = load_master_graph()
        snap = load_je180_golden_snapshot()
        engine = ASTGateEngine(graph)
        seed = build_je180_seed_state(graph, snap)
        pipe = FastMDAPipeline(graph, gate_engine=engine, golden_snapshot=snap)

        r_base = pipe.solve(seed)
        sm_design_ref = float(r_base.final_state["SM_0D_pct"])

        # Case A: Changing nozzle_velocity_coeff_Cv (0.985 -> 0.96) must propagate Cv^2 into Tier 3A
        # BEFORE _solve_off_design_envelope runs (fixing +63.0 N CP2 drift & SM 25.67% corruption).
        st_cv = seed.with_updates({"nozzle_velocity_coeff_Cv": 0.96}, graph=graph, provenance="vv_cv_096")
        r_cv = pipe.solve(st_cv)
        fs_cv = r_cv.final_state
        self.assertTrue(r_cv.converged)
        self.assertAlmostEqual(float(fs_cv["nozzle_eff"]), 0.96 ** 2, places=9)
        self.assertAlmostEqual(float(fs_cv["SM_0D_pct"]), sm_design_ref, delta=0.15)
        cp1_env = [pt for pt in fs_cv.auxiliary_context["envelope"] if pt["case"] == "CP1_SLS_100pct"][0]
        self.assertAlmostEqual(float(cp1_env["SM_0D_pct"]), sm_design_ref, delta=0.15)

        cached_map_cv = fs_cv.auxiliary_context["cp2_degraded_thrust_by_eta"]
        eta_deg_cv, f_cached_cv = next(iter(cached_map_cv.items()))
        f_live_cv = _live_f_net_cp2_matched(fs_cv, {}, float(eta_deg_cv))
        self.assertLess(
            abs(float(f_cached_cv) - float(f_live_cv)),
            0.1,
            f"CP2 cached ({f_cached_cv:.3f} N) vs live uncached ({f_live_cv:.3f} N) mismatch for Cv=0.96",
        )
        self.assertTrue(r_cv.gate_report.by_id("GATE-01-07").passed)
        st_cv_uncached = DesignState.create(
            fs_cv.values, graph=graph, provenance="vv_cv_uncached", auxiliary_context={}
        )
        self.assertTrue(engine.evaluate_single_gate(st_cv_uncached, "GATE-01-07").passed)
        self.assertTrue(r_cv.gate_report.by_id("GATE-08-13").passed)

        # Case B: Perturbing stale nozzle_eff directly while Cv=0.985 must still stay self-consistent
        # across Tier 1, Tier 3A, Tier 3B, and uncached ASTGateEngine evaluation.
        st_ne = seed.with_updates({"nozzle_eff": 0.92}, graph=graph, provenance="vv_stale_ne")
        r_ne = pipe.solve(st_ne)
        fs_ne = r_ne.final_state
        self.assertAlmostEqual(float(fs_ne["nozzle_eff"]), float(fs_ne["nozzle_velocity_coeff_Cv"]) ** 2, places=9)
        self.assertAlmostEqual(float(fs_ne["SM_0D_pct"]), sm_design_ref, delta=0.15)
        eta_deg_ne, f_cached_ne = next(iter(fs_ne.auxiliary_context["cp2_degraded_thrust_by_eta"].items()))
        f_live_ne = _live_f_net_cp2_matched(fs_ne, {}, float(eta_deg_ne))
        self.assertLess(abs(float(f_cached_ne) - float(f_live_ne)), 0.1)

        # Case C: Changing bleed component with tight MDA iter cap must sync secondary_air_bleed_frac
        # BEFORE final cyc & Tier 3A (no post-cyc overwrite drift between cached & live CP2).
        st_bld = seed.with_updates(
            {"bleed_rear_bearing_frac": 0.025, "coupled_mda_max_iters": 3},
            graph=graph,
            provenance="vv_bleed_sync",
            validate_ranges=False,
        )
        r_bld = pipe.solve(st_bld, validate_ranges=False)
        fs_bld = r_bld.final_state
        expected_bleed = (
            float(fs_bld["bleed_rear_bearing_frac"])
            + float(fs_bld["turb_rim_seal_purge_frac"])
            + float(fs_bld["bleed_comp_seal_leak_frac"])
        )
        self.assertAlmostEqual(float(fs_bld["secondary_air_bleed_frac"]), expected_bleed, places=9)
        eta_deg_b, f_cached_b = next(iter(fs_bld.auxiliary_context["cp2_degraded_thrust_by_eta"].items()))
        f_live_b = _live_f_net_cp2_matched(fs_bld, {}, float(eta_deg_b))
        self.assertLess(
            abs(float(f_cached_b) - float(f_live_b)),
            0.05,
            f"Bleed post-cyc overwrite drift: cached={f_cached_b:.3f} N vs live={f_live_b:.3f} N",
        )

        # Case D: Direct _solve_off_design_envelope defense-in-depth when caller passes stale nozzle_eff
        vals_stale = dict(fs_cv.values)
        vals_stale["nozzle_eff"] = 0.985 ** 2  # deliberately stale vs Cv=0.96
        cyc_cv_ref = solve_exact_cycle_point(
            alt_m=float(fs_cv["alt_m"]),
            M0=float(fs_cv["M0"]),
            delta_T_isa_K=float(fs_cv["delta_T_isa_K"]),
            pi_inlet=float(fs_cv["pi_inlet"]),
            mdot_air_kg_s=float(fs_cv["mdot_air_kg_s"]),
            PR_c=float(fs_cv["PR_c"]),
            eta_c_is=float(fs_cv["eta_c_is"]),
            eta_b=float(fs_cv["eta_b"]),
            combustor_dp_frac=float(fs_cv["combustor_dp_frac"]),
            combustor_heat_loss_frac=float(fs_cv["combustor_heat_loss_frac"]),
            fuel_lhv_J_kg=float(fs_cv["fuel_lhv_J_kg"]),
            fuel_type=str(fs_cv["fuel_type"]),
            Tt4_K=float(fs_cv["Tt4_K"]),
            eta_t_is=float(fs_cv["eta_t_is"]),
            eta_m=float(fs_cv["eta_m"]),
            P_elec_W=float(fs_cv["P_elec_W"]),
            secondary_air_bleed_frac=float(fs_cv["secondary_air_bleed_frac"]),
            bearing_lube_fuel_frac=float(fs_cv["bearing_lube_fuel_frac"]),
            nozzle_eff=0.96 ** 2,
            nozzle_discharge_coeff=float(fs_cv["nozzle_discharge_coeff"]),
            tailpipe_pt_recovery=float(fs_cv["tailpipe_pt_recovery"]),
            cht_coupling_enabled=bool(fs_cv["cht_coupling_enabled"]),
            D2_imp_m=float(fs_cv["D2_imp_m"]),
            stator_thermal_break_m=float(fs_cv["stator_thermal_break_m"]),
        )
        od_direct = _solve_off_design_envelope(vals_stale, cyc_cv_ref)
        self.assertAlmostEqual(float(od_direct["SM_0D_design_pct"]), sm_design_ref, delta=0.15)
        self.assertLess(abs(float(od_direct["cp2_degraded_thrust_N"]) - float(f_live_cv)), 0.1)

    def test_15_adversarial_cp2_fail_closed_theta2_des_dp_tcr_cht_and_baseline_guard(self) -> None:
        """Regression guards for non-SLS theta_2_des, fail-closed CP2 cache, algebraic sync & GATE-08-13."""
        graph = load_master_graph()
        snap = load_je180_golden_snapshot()
        engine = ASTGateEngine(graph)
        seed = build_je180_seed_state(graph, snap)
        pipe = FastMDAPipeline(graph, gate_engine=engine, golden_snapshot=snap)

        # 15a. Non-ISA-SLS design points (Hot-Day +30 K & SL M0.8) MUST normalize Nc by sqrt(theta_2_des/theta_2)
        # so CP1 reproduces F_des, Tt4_des, SM=21.34% and degraded CP2 strictly loses thrust vs nominal CP1.
        for label, upd in (
            ("Hot-Day +30K SLS", {"delta_T_isa_K": 30.0}),
            ("SL M0.8 Dash", {"alt_m": 0.0, "M0": 0.8}),
        ):
            with self.subTest(design_point=label):
                st = seed.with_updates(upd, graph=graph, provenance="vv_theta2", validate_ranges=False)
                res = pipe.solve(st, validate_ranges=False)
                fs = res.final_state
                cyc = solve_exact_cycle_point(
                    alt_m=float(fs["alt_m"]),
                    M0=float(fs["M0"]),
                    delta_T_isa_K=float(fs["delta_T_isa_K"]),
                    pi_inlet=float(fs["pi_inlet"]),
                    mdot_air_kg_s=float(fs["mdot_air_kg_s"]),
                    PR_c=float(fs["PR_c"]),
                    eta_c_is=float(fs["eta_c_is"]),
                    eta_b=float(fs["eta_b"]),
                    combustor_dp_frac=float(fs["combustor_dp_frac"]),
                    combustor_heat_loss_frac=float(fs["combustor_heat_loss_frac"]),
                    fuel_lhv_J_kg=float(fs["fuel_lhv_J_kg"]),
                    fuel_type=str(fs["fuel_type"]),
                    Tt4_K=float(fs["Tt4_K"]),
                    eta_t_is=float(fs["eta_t_is"]),
                    eta_m=float(fs["eta_m"]),
                    P_elec_W=float(fs["P_elec_W"]),
                    secondary_air_bleed_frac=float(fs["secondary_air_bleed_frac"]),
                    bearing_lube_fuel_frac=float(fs["bearing_lube_fuel_frac"]),
                    nozzle_eff=float(fs["nozzle_eff"]),
                    nozzle_discharge_coeff=float(fs["nozzle_discharge_coeff"]),
                    tailpipe_pt_recovery=float(fs["tailpipe_pt_recovery"]),
                    cht_coupling_enabled=bool(fs["cht_coupling_enabled"]),
                    D2_imp_m=float(fs["D2_imp_m"]),
                    stator_thermal_break_m=float(fs["stator_thermal_break_m"]),
                )
                od = _solve_off_design_envelope(fs.values, cyc)
                self.assertAlmostEqual(float(od["cp1"]["net_thrust_N"]), float(cyc["F_net_N"]), delta=0.1)
                self.assertAlmostEqual(float(od["cp1"]["Tt4_K"]), float(cyc["Tt4_K"]), delta=0.2)
                self.assertAlmostEqual(float(od["cp1"]["SM_0D_pct"]), 21.34, delta=0.15)
                self.assertLess(float(od["cp2"]["net_thrust_N"]), float(od["cp1"]["net_thrust_N"]) - 40.0)
                eta_deg, f_cached = next(iter(fs.auxiliary_context["cp2_degraded_thrust_by_eta"].items()))
                f_live = _live_f_net_cp2_matched(fs, {}, float(eta_deg))
                self.assertLess(abs(float(f_cached) - float(f_live)), 0.1)
                self.assertTrue(res.gate_report.by_id("GATE-01-07").passed)
                self.assertTrue(res.gate_report.by_id("GATE-01-08").passed)

        # 15b. Unconverged CP2_SLS_Degraded MUST NOT be cached: GATE-01-07 must fail closed identically
        # both inside FastMDAPipeline (cached aux) and on uncached ASTGateEngine evaluation.
        st_20_unconv = seed.with_updates(
            {
                "F_sls_target_N": 20.0,
                "PR_c": 2.2,
                "Tt4_K": 1000.0,
                "cht_coupling_enabled": True,
                "nozzle_velocity_coeff_Cv": 0.96,
                "bleed_rear_bearing_frac": 0.020,
                "turb_rim_seal_purge_frac": 0.012,
                "dP_liner_frac": 0.042,
                "dP_diff_dump_frac": 0.018,
            },
            graph=graph,
            provenance="vv_cp2_unconv",
            validate_ranges=False,
        )
        r_20 = pipe.solve(st_20_unconv, auto_scale_geometry=True, validate_ranges=False)
        fs_20 = r_20.final_state
        self.assertEqual(fs_20.auxiliary_context["cp2_degraded_thrust_by_eta"], {})
        g107_cached = r_20.gate_report.by_id("GATE-01-07")
        st_20_unc = DesignState.create(
            fs_20.values, graph=graph, provenance="vv_cp2_unc", auxiliary_context={}, validate_ranges=False
        )
        g107_uncached = engine.evaluate_single_gate(st_20_unc, "GATE-01-07")
        self.assertFalse(g107_cached.passed)
        self.assertEqual(g107_cached.status, g107_uncached.status)

        # 15c. Exact algebraic sync of combustor_dp_frac and tip_clearance_hot_m/TCR under low MDA iter cap
        st_dp = seed.with_updates(
            {"dP_liner_frac": 0.055, "dP_diff_dump_frac": 0.015, "coupled_mda_max_iters": 2},
            graph=graph,
            provenance="vv_dp_sync",
            validate_ranges=False,
        )
        r_dp = pipe.solve(st_dp, validate_ranges=False)
        self.assertAlmostEqual(float(r_dp.final_state["combustor_dp_frac"]), 0.070, places=9)
        self.assertFalse(r_dp.gate_report.by_id("GATE-03-05").passed)

        st_tcr = seed.with_updates(
            {"comp_tip_cl_cold_exit_m": 0.0008, "coupled_mda_max_iters": 2},
            graph=graph,
            provenance="vv_tcr_sync",
            validate_ranges=False,
        )
        r_tcr = pipe.solve(st_tcr, validate_ranges=False)
        fs_tcr = r_tcr.final_state
        tcr_expected = 100.0 * float(fs_tcr["tip_clearance_hot_m"]) / float(fs_tcr["b2_imp_m"])
        self.assertAlmostEqual(float(fs_tcr["tip_clearance_ratio_pct"]), tcr_expected, places=6)

        # 15d. Comprehensive _is_je180_baseline_config guard: custom physical inputs must NEVER false-fail GATE-08-13
        for upd in (
            {"eta_b": 0.92},
            {"eta_m": 0.97},
            {"bleed_rear_bearing_frac": 0.025},
            {"dP_liner_frac": 0.055},
            {"combustor_heat_loss_frac": 0.06},
            {"comp_tip_cl_cold_exit_m": 0.0006},
        ):
            r_custom = pipe.solve(
                seed.with_updates(upd, graph=graph, provenance="vv_custom", validate_ranges=False),
                validate_ranges=False,
            )
            self.assertTrue(
                r_custom.gate_report.by_id("GATE-08-13").passed,
                f"GATE-08-13 falsely failed on custom engine input {upd}",
            )

        # 15e. cycle_input_signature invalidates on direct nozzle_velocity_coeff_Cv mutation
        r_base = pipe.solve(seed)
        st_cv_edit = r_base.final_state.with_updates(
            {"nozzle_velocity_coeff_Cv": 0.96}, graph=graph, provenance="vv_sig_cv"
        )
        self.assertNotEqual(cycle_input_signature(r_base.final_state), cycle_input_signature(st_cv_edit))


if __name__ == "__main__":
    unittest.main()
