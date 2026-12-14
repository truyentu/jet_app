"""Independent Stage V3 / 4 Numerical V&V Test Suite (Subsystems 05 & 06).

Every physics benchmark in Parts A & B is anchored strictly to published equations,
tables, or analytical continuum mechanics solutions from original local PDFs in `papers/`
(visually audited on 180 DPI PNG renders — ZERO circular JE-180 self-grading!).
Part C verifies end-to-end MDA integration, unfrozen variable sensitivity, 20-2,000 N
multi-scale validity, and adversarial fail-closed gate trips across GATE-05-01..16
and GATE-06-01..16.
"""

from __future__ import annotations

import math
import unittest

import numpy as np

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.inlet_nozzle_control_1d import (
    bldc_pump_fozo_gain_L_min_per_us,
    bldc_pump_fozo_static_flow_kg_s,
    bldc_pump_fozo_static_flow_L_min,
    compute_tpr,
    corrected_speed_and_wf_ratio,
    derbel_subsonic_intake_recovery,
    evaluate_convergent_nozzle_diagnostics,
    evaluate_inlet_aerodynamics_and_distortion,
    evaluate_windmill_envelope,
    lobed_ejector_thrust_augmentation,
    naca_choked_thrustmeter_N,
    offline_digital_twin_kde_deviation,
    simulate_transient_fadec_1d,
    test_stand_gross_thrust_tare_balance,
    wellborn_sduct_geometry,
)
from turbojet_studio.solvers.structural_rotordyn_1d import (
    _timoshenko_element_matrices,
    campbell_frequency_margin_pct,
    cyclic_nodal_diameter_alias,
    evaluate_axial_thrust_balance,
    evaluate_cold_to_hot_clearances,
    foil_journal_load_capacity_N,
    foil_thrust_load_capacity_N,
    impeller_alloy_properties,
    iso1940_permissible_unbalance_um,
    iso281_ball_bearing_L10_h,
    meridional_area_weighted_hoop_stress_3d,
    modified_goodman_hcf_allowable,
    robinson_burst_speed_ratio,
    shaft_axial_thermal_conductance_W_K,
    solve_axisymmetric_disk_fem,
    solve_timoshenko_rotordynamics,
    stator_thermal_break_heat_factor,
    zaretsky_hybrid_modulus_life_factor,
)


# ===========================================================================
# Part A: Subsystem 05 Independent Analytical & PDF Benchmarks (8 Tests)
# ===========================================================================
class TestVVStage3StructuralRotordynamicsBenchmarks(unittest.TestCase):
    """Independent continuum-mechanics and local PDF V&V tests for EQ-05-01 .. EQ-05-18."""

    def test_01_timoshenko_analytical_solid_and_hollow_disk_fem_exact_scf(self) -> None:
        """EQ-05-01: 1D axisymmetric disk FEM matches Timoshenko exact solid/hollow disk (<0.5%) & 2.0x bore SCF."""
        rho = 7913.0
        E = 180.0e9
        nu = 0.30
        alpha = 14.0e-6
        omega = 6000.0
        b = 0.060

        # 1. Solid uniform disk (a = 0, h = 0.010 m)
        r_sol = np.linspace(0.0, b, 61)
        h_sol = np.full_like(r_sol, 0.010)
        T_iso = np.full_like(r_sol, 293.15)
        res_sol = solve_axisymmetric_disk_fem(
            r_sol, h_sol, T_iso, 293.15, omega, rho, E, nu, alpha, sigma_rim_Pa=0.0, solid_center=True
        )
        # Exact Timoshenko analytical solid disk:
        # sigma_r(r) = (3+nu)/8 * rho * w^2 * (b^2 - r^2)
        # sigma_t(r) = (3+nu)/8 * rho * w^2 * b^2 - (1+3*nu)/8 * rho * w^2 * r^2
        rm = res_sol["r_mid_m"]
        sig_r_ex = ((3.0 + nu) / 8.0) * rho * (omega ** 2) * (b * b - rm * rm)
        sig_t_ex = ((3.0 + nu) / 8.0) * rho * (omega ** 2) * (b * b) - ((1.0 + 3.0 * nu) / 8.0) * rho * (omega ** 2) * (rm * rm)
        sig_center_ex_MPa = ((3.0 + nu) / 8.0) * rho * (omega ** 2) * (b * b) / 1.0e6
        # Exact average hoop stress over [0, b]: (1/b) * int_0^b sigma_t dr = (1/3) * rho * w^2 * b^2
        sig_avg_ex_MPa = (1.0 / 3.0) * rho * (omega ** 2) * (b * b) / 1.0e6

        max_rel_t = float(np.max(np.abs(res_sol["sigma_theta_Pa"] - sig_t_ex)) / np.max(sig_t_ex))
        max_rel_r = float(np.max(np.abs(res_sol["sigma_r_Pa"] - sig_r_ex)) / np.max(sig_r_ex))
        self.assertLess(max_rel_t, 0.005, f"Solid disk hoop error {max_rel_t:.4%}")
        self.assertLess(max_rel_r, 0.005, f"Solid disk radial error {max_rel_r:.4%}")
        self.assertAlmostEqual(res_sol["sigma_vm_max_MPa"], sig_center_ex_MPa, delta=0.005 * sig_center_ex_MPa)
        self.assertAlmostEqual(res_sol["sigma_avg_hoop_MPa"], sig_avg_ex_MPa, delta=0.005 * sig_avg_ex_MPa)

        # 2. Hollow annular disk (a = 0.015 m, b = 0.060 m): exact Timoshenko bore hoop stress
        # Verify BOTH uniform mesh AND strongly graded non-uniform mesh (Lagrange 3-point bore derivative!)
        a = 0.015
        r_hol = np.linspace(a, b, 61)
        h_hol = np.full_like(r_hol, 0.010)
        res_hol = solve_axisymmetric_disk_fem(
            r_hol, h_hol, T_iso, 293.15, omega, rho, E, nu, alpha, sigma_rim_Pa=0.0, solid_center=False
        )
        sig_bore_ex_MPa = ((3.0 + nu) / 4.0) * rho * (omega ** 2) * (b * b + ((1.0 - nu) / (3.0 + nu)) * a * a) / 1.0e6
        self.assertAlmostEqual(res_hol["sigma_t_bore_MPa"], sig_bore_ex_MPa, delta=0.005 * sig_bore_ex_MPa)

        r_grad = a + (b - a) * (np.linspace(0.0, 1.0, 41) ** 2.5)
        res_grad = solve_axisymmetric_disk_fem(
            r_grad, np.full_like(r_grad, 0.010), np.full_like(r_grad, 293.15), 293.15,
            omega, rho, E, nu, alpha, sigma_rim_Pa=0.0, solid_center=False,
        )
        self.assertAlmostEqual(res_grad["sigma_t_bore_MPa"], sig_bore_ex_MPa, delta=0.005 * sig_bore_ex_MPa)

        # 3. Tiny pinhole limit (a/b = 0.01) -> classic exact 2.0x stress concentration factor vs solid cob!
        a_pin = 0.0006
        r_pin = a_pin * ((b / a_pin) ** np.linspace(0.0, 1.0, 90))  # graded mesh resolving pinhole gradient
        res_pin = solve_axisymmetric_disk_fem(
            r_pin, np.full_like(r_pin, 0.010), np.full_like(r_pin, 293.15), 293.15, omega, rho, E, nu, alpha, 0.0, False
        )
        scf_pin = res_pin["sigma_t_bore_MPa"] / sig_center_ex_MPa
        self.assertAlmostEqual(scf_pin, 2.0, delta=0.025)

        # 4. Uniform thermal soak (omega=0, uniform dT=+500 K) -> zero free thermal stress!
        res_th = solve_axisymmetric_disk_fem(
            r_sol, h_sol, np.full_like(r_sol, 793.15), 293.15, 0.0, rho, E, nu, alpha, 0.0, True
        )
        self.assertLess(res_th["sigma_vm_max_MPa"], 1.0e-6)
        self.assertAlmostEqual(res_th["u_rim_m"], b * alpha * 500.0, delta=1.0e-9)

    def test_02_nasa_hecc_007_fig74_goodman_table_fig72_burst_and_fig75_campbell(self) -> None:
        """EQ-05-02/03/04: NASA #007 Fig.74 Goodman Table (Locations A-E), Fig.72 burst & Fig.75 ND aliasing."""
        # NASA CR-2014-218114/REV1 (#007 Fig. 74 p.79 PNG): Ti-6Al-4V STA 200 F -3sigma (3e7 cycles)
        # UTS = 120 ksi, Se(Kt=1) = 29.70 ksi
        uts_ksi = 120.0
        se_ksi = 29.70

        # Locations D & E (Kt = 1.35): paper table lists 13.12 ksi & 13.85 ksi
        allow_D = modified_goodman_hcf_allowable(48.44, se_ksi, uts_ksi, kt=1.35)
        allow_E = modified_goodman_hcf_allowable(44.44, se_ksi, uts_ksi, kt=1.35)
        self.assertAlmostEqual(allow_D, 13.12, delta=0.01)
        self.assertAlmostEqual(allow_E, 13.85, delta=0.01)

        # Locations A, B, C (Kt = 3.0): paper uses notch-sensitivity Kf = 1.747 < Kt = 3.0
        # Direct division by Kt=3.0 must be strictly conservative (allowable < paper's 16.36/16.34/15.30 ksi)
        for mean_ksi, paper_allow_ksi in ((4.49, 16.36), (4.66, 16.34), (12.03, 15.30)):
            our_allow = modified_goodman_hcf_allowable(mean_ksi, se_ksi, uts_ksi, kt=3.0)
            kf_allow = modified_goodman_hcf_allowable(mean_ksi, se_ksi, uts_ksi, kt=1.747)
            self.assertLess(our_allow, paper_allow_ksi)
            self.assertAlmostEqual(kf_allow, paper_allow_ksi, delta=0.03)

        # Robinson burst ratio (#007 Fig. 72 p.77 PNG): BR = sqrt(MUF * UTS / sigma_avg_hoop)
        br = robinson_burst_speed_ratio(sigma_avg_hoop_MPa=169.3, uts_MPa=827.4, muf=0.85)
        self.assertAlmostEqual(br, 2.038, delta=0.01)  # matches HECC Fig.72 Tangential BR = 2.04!

        # Cyclic symmetry aliasing (#007 Fig. 75 p.80 PNG): 15 main + 15 splitter, 20 diffuser vanes (20EO)
        self.assertEqual(cyclic_nodal_diameter_alias(20, 15), 5)   # 5ND relative to 15 main blades
        self.assertEqual(cyclic_nodal_diameter_alias(20, 30), 10)  # 10ND relative to 30 total blades
        self.assertEqual(cyclic_nodal_diameter_alias(23, 31), 8)   # 8ND for 23 NGV vs 31 rotor blades
        self.assertAlmostEqual(campbell_frequency_margin_pct(1.199 * 10000.0, 10000.0), 19.9, delta=0.05)

    def test_03_nasa_zaretsky_022_table2_hybrid_modulus_and_conservative_iso281_l10(self) -> None:
        """EQ-05-11: NASA TM-100288 (#022 Table II p.11 & Eqs.10/16/20) disproves blanket a_ceramic=2.5."""
        # AISI M-50 steel (28e6 psi = 193.05 GPa, nu=0.28) vs Si3N4 ceramic (45e6 psi = 310.26 GPa, nu=0.26) (#022 Table II)
        z = zaretsky_hybrid_modulus_life_factor(193.05e9, 0.28, 310.26e9, 0.26)
        self.assertAlmostEqual(z["E_r"], 0.81475, delta=0.001)
        self.assertAlmostEqual(z["life_ratio_eq10_classic"], 0.2925, delta=0.005)  # Table II: 0.29
        self.assertAlmostEqual(z["life_ratio_eq16_line"], 0.2403, delta=0.005)     # Table II: 0.24
        self.assertAlmostEqual(z["life_ratio_eq20_point"], 0.2752, delta=0.005)    # Table II: 0.28

        # 57-mm rig verification (#022 p.11): all-steel baseline 194.5 h -> hybrid line=46.7 h, point=53.5 h (measured 48 h!)
        self.assertAlmostEqual(194.5 * z["life_ratio_eq16_line"], 46.7, delta=0.6)
        self.assertAlmostEqual(194.5 * z["life_ratio_eq20_point"], 53.5, delta=0.6)
        self.assertLess(z["life_ratio_eq20_point"], 1.0)  # strictly < 1.0 -> proves a_ISO = 1.0 conservative lock!

        # ISO 281 exact scaling: doubling load cuts L10 by 8x; doubling RPM cuts L10 by 2x
        l10_a = iso281_ball_bearing_L10_h(10000.0, 0.0, 500.0, 60000.0, a_iso=1.0, X_factor=0.44, Y_factor=1.0)
        l10_b = iso281_ball_bearing_L10_h(10000.0, 0.0, 1000.0, 60000.0, a_iso=1.0, X_factor=0.44, Y_factor=1.0)
        l10_c = iso281_ball_bearing_L10_h(10000.0, 0.0, 500.0, 120000.0, a_iso=1.0, X_factor=0.44, Y_factor=1.0)
        self.assertAlmostEqual(l10_a, (1.0e6 / (60.0 * 60000.0)) * (20.0 ** 3), delta=0.01)
        self.assertAlmostEqual(l10_a / l10_b, 8.0, delta=1.0e-6)
        self.assertAlmostEqual(l10_a / l10_c, 2.0, delta=1.0e-6)

    def test_04_dellacorte_023_foil_journal_bruckner_025_thrust_w_and_alt_024(self) -> None:
        """EQ-05-12: DellaCorte #023 journal, Bruckner #025 thrust (w = Do - Di!) & NASA #024 altitude derating."""
        # Bruckner NASA/TM-2008-215062 (#025 pp.9, 12-14 PNG): prototype thrust foil bearing
        # Fig. 5: Ri = 25.4 mm (Di = 50.8 mm), Ro = 50.8 mm (Do = 101.6 mm), w = Do - Di = 50.8 mm, Dm = 76.2 mm.
        # Exact p.13 formula at Dt = 0.024 & N = 23 krpm gives 138.85 N (while p.12 measured 125 N back-calculates
        # to Dt = 0.0216 — a ~10% internal rounding/pad-OD discrepancy in #025 p.14 documented in the V&V report!).
        w_proto = foil_thrust_load_capacity_N(
            D_outer_m=0.1016, D_inner_m=0.0508, N_rpm=23000.0, Dt_coeff_lbf_in3_krpm=0.024, P_amb_Pa=101325.0
        )
        self.assertAlmostEqual(w_proto, 138.85, delta=0.15)
        w_meas_dt = foil_thrust_load_capacity_N(
            D_outer_m=0.1016, D_inner_m=0.0508, N_rpm=23000.0, Dt_coeff_lbf_in3_krpm=0.02161, P_amb_Pa=101325.0
        )
        self.assertAlmostEqual(w_meas_dt, 125.0, delta=0.2)

        # Commercial thrust foil range (#025 p.14): Dt = 0.125 is 5.21x stronger than 0.024 prototype
        w_comm = foil_thrust_load_capacity_N(0.1016, 0.0508, 23000.0, Dt_coeff_lbf_in3_krpm=0.125)
        self.assertAlmostEqual(w_comm / w_proto, 0.125 / 0.024, delta=1.0e-6)

        # DellaCorte & Valco (#023 Eq. 1 p.7): 35 mm x 35 mm Gen III (D=1.0) at 60 krpm
        # Exact: 2.71447e-4 * 1.0 * (35*35) * (35*60) = 698.3 N
        w_jrn = foil_journal_load_capacity_N(0.035, 0.035, 60000.0, D_coeff_lbf_in3_krpm=1.0, P_amb_Pa=101325.0)
        self.assertAlmostEqual(w_jrn, 698.3, delta=0.5)

        # NASA #024 p.12 linear ambient-pressure altitude derating (half pressure -> exactly half load capacity!)
        w_alt = foil_thrust_load_capacity_N(0.1016, 0.0508, 23000.0, 0.024, P_amb_Pa=50662.5)
        self.assertAlmostEqual(w_alt / w_proto, 0.50, delta=1.0e-6)

    def test_05_timoshenko_beam_analytical_complex_vs_real_epstein_085_and_iso1940(self) -> None:
        """EQ-05-07/08: Timoshenko simply-supported analytical mode, complex==real 4N-DOF, #039 K_mount & #085 2*e_per."""
        # 1. Analytical simply-supported slender beam 1st bending frequency: f1 = (pi/2) * sqrt(E*I / (rho*A*L^4))
        L_tot = 0.240
        od, id_ = 0.024, 0.016
        E, nu, rho = 205.0e9, 0.29, 7850.0
        G_sh = E / (2.0 * (1.0 + nu))
        n_el = 12
        Le = L_tot / n_el
        n_dof = 2 * (n_el + 1)
        K = np.zeros((n_dof, n_dof))
        M = np.zeros((n_dof, n_dof))
        Gp = np.zeros((n_dof, n_dof))
        for e in range(n_el):
            Ke, Me, Ge = _timoshenko_element_matrices(Le, E, G_sh, rho, od, id_, nu)
            i0 = 2 * e
            K[i0 : i0 + 4, i0 : i0 + 4] += Ke
            M[i0 : i0 + 4, i0 : i0 + 4] += Me
            Gp[i0 : i0 + 4, i0 : i0 + 4] += Ge
        # Pin ends: remove v_0 (dof 0) and v_end (dof 2*n_el)
        keep = [i for i in range(n_dof) if i not in (0, 2 * n_el)]
        Kr = K[np.ix_(keep, keep)]
        Mr = M[np.ix_(keep, keep)]
        evals = np.sort(np.real(np.linalg.eigvals(np.linalg.solve(Mr, Kr))))
        f1_fem = math.sqrt(evals[0]) / (2.0 * math.pi)
        ro, ri = 0.5 * od, 0.5 * id_
        A = math.pi * (ro * ro - ri * ri)
        I = 0.25 * math.pi * (ro ** 4 - ri ** 4)
        f1_eb = (math.pi / 2.0) * math.sqrt(E * I / (rho * A * (L_tot ** 4)))
        # Timoshenko shear + rotary inertia lowers f1 by ~2-4% below Euler-Bernoulli on L/D=10 beam!
        self.assertLess(f1_fem, f1_eb)
        self.assertGreater(f1_fem, 0.94 * f1_eb)

        # 2. Exact algebraic equivalence: complex-coordinate gyroscopic system == full 2-plane real 4N-DOF system!
        Omega = 7000.0
        C_sys = np.zeros((n_dof, n_dof))
        K_sys = K.copy()
        for nd in (0, n_el):
            K_sys[2 * nd, 2 * nd] += 6.0e6
            C_sys[2 * nd, 2 * nd] += 300.0
        f_c = np.zeros(n_dof, dtype=complex)
        f_c[2 * (n_el // 2)] = 1.0 + 0.0j
        q_c = np.linalg.solve(K_sys - (Omega ** 2) * (M - Gp) + 1j * Omega * C_sys, f_c)
        # Build real 2*n_dof [X, Y] harmonic matrix:
        # (-w^2 M + i*w*C + K) q_x + (i*w * Omega * Gp) q_y = f_x  (with q_y = -i*q_x for forward whirl exp(i*w*t))
        Z_real = np.block([
            [K_sys - (Omega ** 2) * M + 1j * Omega * C_sys, 1j * (Omega ** 2) * Gp],
            [-1j * (Omega ** 2) * Gp, K_sys - (Omega ** 2) * M + 1j * Omega * C_sys],
        ])
        rhs_real = np.concatenate([f_c, -1j * f_c])
        q_xy = np.linalg.solve(Z_real, rhs_real)
        self.assertLess(float(np.max(np.abs(q_xy[:n_dof] - q_c))), 1.0e-10)

        # 3. ISO 1940 (#021 p.5) & Epstein #085 Fig. 20 supercritical 2*e_per asymptote + #039 K_mount sweep
        e_g25 = iso1940_permissible_unbalance_um(2.5, 64274.5)
        e_g10 = iso1940_permissible_unbalance_um(1.0, 64274.5)
        self.assertAlmostEqual(e_g25, 0.3714, delta=0.002)
        self.assertAlmostEqual(e_g10, 0.1486, delta=0.002)

        nodes_z = [0.0, 0.020, 0.066, 0.123, 0.183, 0.242, 0.270]
        rot = solve_timoshenko_rotordynamics(
            nodes_z_m=nodes_z,
            seg_od_m=[0.020, 0.040, 0.048, 0.048, 0.048, 0.036],
            seg_id_m=[0.008, 0.016, 0.040, 0.040, 0.040, 0.014],
            shaft_E_Pa=205.0e9, shaft_nu=0.29, shaft_rho_kg_m3=7850.0,
            disks=[
                {"node": 2, "m_kg": 1.695, "Ip_kg_m2": 0.00285, "Id_kg_m2": 0.00148},
                {"node": 6, "m_kg": 1.003, "Ip_kg_m2": 0.00251, "Id_kg_m2": 0.00131},
            ],
            bearing_nodes=[1, 5],
            K_mount_nom_N_m=8.0e6, C_mount_nom_Ns_m=450.0,
            N_des_rpm=64274.5, N_idle_pct=70.0, N_overspeed_pct=107.0,
            iso1940_G_mm_s=2.5,
        )
        # Worst rigid margin must occur at 2.0x K_mount (stiffer mount raises rigid modes toward operating band!)
        sw = rot["sweep_results"]
        self.assertLess(sw[2.0]["rigid_margin_pct"], sw[1.0]["rigid_margin_pct"])
        self.assertLess(sw[1.0]["rigid_margin_pct"], sw[0.5]["rigid_margin_pct"])
        self.assertAlmostEqual(rot["margin_rigid_below_idle_pct"], sw[2.0]["rigid_margin_pct"], delta=1.0e-6)
        # Supercritical flexible-rotor excursion approaches ~2*e_per (0.74 um) with modest bending-mode
        # dynamic amplification (~1.6x near 107% N / 94 krpm -> ~1.2 um << 15 um gate & far below critical crossing!)
        self.assertLess(rot["op_disp_pp_G25_um"], 3.5 * e_g25)
        self.assertGreater(rot["crit_disp_pp_G25_um"], 2.0 * rot["op_disp_pp_G25_um"])

    def test_06_verstraete_087_shaft_conductance_div4_erratum_and_thermal_break(self) -> None:
        """EQ-05-15: Exact (pi/4) shaft conductance fixes #087 p.4 typo (Table 1 geo2) & 2 mm slot cuts heat ~60%."""
        # Verstraete #087 Table 1 p.2 & p.4 PNG: geo2 Kersit ceramic shaft d = 6 mm, l = 10 mm, k = 28 W/(m*K)
        # Exact (pi/4)*d^2*k/l = 0.07917 W/K (matches #087 p.4 printed 0.079 W/K; Q = 25.0 W across dT = 316 K).
        # Misprinted #087 p.4 formula pi*d^2*lambda/l omits /4 and is 4x too large (0.3167 W/K)!
        D_od, D_id, L, k = 0.006, 0.0, 0.010, 28.0
        G_exact = shaft_axial_thermal_conductance_W_K(D_od, D_id, L, k)
        G_wrong_no_div4 = math.pi * (D_od ** 2) * k / L
        self.assertAlmostEqual(G_wrong_no_div4 / G_exact, 4.0, delta=1.0e-9)
        self.assertAlmostEqual(G_exact, 0.079168, delta=0.0005)
        self.assertAlmostEqual(G_exact * 316.0, 25.02, delta=0.1)

        # Stator thermal break slot (#087 p.6: 0 mm -> 1.00 (140 W), 2.0 mm -> ~0.40 (56 W, -60% cut))
        f0 = stator_thermal_break_heat_factor(0.0)
        f2 = stator_thermal_break_heat_factor(0.002)
        self.assertAlmostEqual(f0, 1.0, delta=1.0e-6)
        self.assertAlmostEqual(f2, 0.395, delta=0.02)

    def test_07_axial_thrust_balance_eq0510_and_area_weighted_hoop_eq0517(self) -> None:
        """EQ-05-10 & EQ-05-17: Seal-radius thrust control, Newton 3rd law & area-weighted 3D hoop bias cure."""
        # Expanding compressor balance seal radius r_seal_c reduces high-pressure backface area -> reduces forward thrust!
        base_kw = dict(
            Pt2_Pa=100311.75, Pt3_Pa=451400.0, Pt4_Pa=430000.0, Pt5_Pa=202000.0, P0_Pa=101325.0,
            mdot_air_kg_s=1.35, mdot_turb_kg_s=1.34, D1h_imp_m=0.040, D1t_imp_m=0.104, D2_imp_m=0.158,
            r_seal_t_m=0.040, D5_turb_hub_m=0.1114, D5_turb_tip_m=0.1446, r_shaft_m=0.010,
        )
        ax_small_seal = evaluate_axial_thrust_balance(r_seal_c_m=0.028, **base_kw)
        ax_nom_seal = evaluate_axial_thrust_balance(r_seal_c_m=0.036, **base_kw)
        ax_large_seal = evaluate_axial_thrust_balance(r_seal_c_m=0.055, **base_kw)
        self.assertGreater(ax_small_seal["F_axial_net_N"], ax_nom_seal["F_axial_net_N"])
        self.assertGreater(ax_nom_seal["F_axial_net_N"], ax_large_seal["F_axial_net_N"])
        # At r_seal_c = 55 mm, net thrust must flip negative (aft reversal!)
        self.assertLess(ax_large_seal["F_axial_net_N"], 0.0)

        # EQ-05-17: 90 fine high-stress bore triangles (area=1 mm^2, 500 MPa) + 10 coarse rim triangles (area=91 mm^2, 200 MPa)
        # True area-weighted average = (90*1*500 + 10*91*200) / (90 + 910) = 227.0 MPa;
        # Unweighted naive average = (90*500 + 10*200) / 100 = 470.0 MPa (+107% bias!!).
        sig_tri = np.array([500.0] * 90 + [200.0] * 10)
        area_tri = np.array([1.0e-6] * 90 + [91.0e-6] * 10)
        sig_aw = meridional_area_weighted_hoop_stress_3d(sig_tri, area_tri)
        self.assertAlmostEqual(sig_aw, 227.0, delta=1.0e-6)
        self.assertLess(sig_aw, 0.5 * float(np.mean(sig_tri)))

    def test_08_cold_to_hot_clearance_live_temperature_and_transient_pinch(self) -> None:
        """EQ-05-05/06: Tip clearances respond live to Tt3 & T_rotor_metal_nom_K and pinch tighter than steady SLS."""
        cl_cool = evaluate_cold_to_hot_clearances(
            D2_imp_m=0.158, D1t_imp_m=0.104, b2_imp_m=0.0085, imp_dr_cent_100_m=0.000175,
            D5_turb_tip_m=0.1446, h5_turb_m=0.0166, turb_dr_cent_100_m=0.000076,
            Tt2_K=288.15, Tt3_K=450.0, Tt4_K=1100.0, T_rotor_metal_nom_K=1050.0,
            Pt3_Pa=350000.0, Pt4_Pa=335000.0, P0_Pa=101325.0, F_axial_sls_N=350.0, F_axial_max_N=480.0,
            imp_rho=4430.0, imp_E_Pa=105.0e9, omega_100_rad_s=6730.0, imp_alpha=9.0e-6, turb_alpha=14.8e-6,
            comp_cone_angle_deg=70.0, comp_cl_cold_inducer_m=0.00036, comp_cl_cold_exit_m=0.00038,
            turb_cl_cold_radial_m=0.00037, zero_rub_min_cl_m=0.00012,
        )
        cl_hot = evaluate_cold_to_hot_clearances(
            D2_imp_m=0.158, D1t_imp_m=0.104, b2_imp_m=0.0085, imp_dr_cent_100_m=0.000175,
            D5_turb_tip_m=0.1446, h5_turb_m=0.0166, turb_dr_cent_100_m=0.000076,
            Tt2_K=288.15, Tt3_K=560.0, Tt4_K=1300.0, T_rotor_metal_nom_K=1220.0,
            Pt3_Pa=550000.0, Pt4_Pa=525000.0, P0_Pa=101325.0, F_axial_sls_N=350.0, F_axial_max_N=480.0,
            imp_rho=4430.0, imp_E_Pa=105.0e9, omega_100_rad_s=6730.0, imp_alpha=9.0e-6, turb_alpha=14.8e-6,
            comp_cone_angle_deg=70.0, comp_cl_cold_inducer_m=0.00036, comp_cl_cold_exit_m=0.00038,
            turb_cl_cold_radial_m=0.00037, zero_rub_min_cl_m=0.00012,
        )
        # Live temperature coupling: different Tt3 & T_rotor_metal MUST change hot & pinch clearances!
        self.assertNotAlmostEqual(cl_cool["comp_cl_hot_100_m"], cl_hot["comp_cl_hot_100_m"], places=5)
        self.assertNotAlmostEqual(cl_cool["turb_cl_pinch_m"], cl_hot["turb_cl_pinch_m"], places=5)
        self.assertGreater(abs(cl_cool["turb_cl_pinch_m"] - cl_hot["turb_cl_pinch_m"]), 1.0e-5)
        # Transient pinch must be strictly tighter than steady 100% SLS clearance for both compressor & turbine!
        self.assertLess(cl_hot["comp_cl_pinch_m"], cl_hot["comp_cl_hot_100_m"])
        self.assertLess(cl_hot["turb_cl_pinch_m"], cl_hot["turb_cl_hot_100_m"])


# ===========================================================================
# Part B: Subsystem 06 Independent Analytical & PDF Benchmarks (6 Tests)
# ===========================================================================
class TestVVStage3InletNozzleControlBenchmarks(unittest.TestCase):
    """Independent local PDF benchmarks for EQ-06-01 .. EQ-06-18."""

    def test_09_derbel_031_tpr_intake_recovery_and_anti_typo_corrected_speed(self) -> None:
        """EQ-06-01/10/17: Derbel #031 Eq.(1) TPR, Eq.(4) intake recovery & anti-typo corrected speed Nc."""
        # Eq.(4): sigma = 0.97 - 0.03 * |0.6 - M0|^1.35 -> peaks at 0.970 at M0 = 0.60
        self.assertAlmostEqual(derbel_subsonic_intake_recovery(0.60), 0.970, delta=1.0e-9)
        self.assertAlmostEqual(derbel_subsonic_intake_recovery(0.0), 0.97 - 0.03 * (0.6 ** 1.35), delta=1.0e-9)
        self.assertAlmostEqual(derbel_subsonic_intake_recovery(0.0), derbel_subsonic_intake_recovery(1.2), delta=1.0e-9)

        # Eq.(1): TPR = (Pt3/Pt2) * sqrt(Tt5/Tt2)
        self.assertAlmostEqual(compute_tpr(100000.0, 450000.0, 288.15, 1152.6), 4.5 * 2.0, delta=1.0e-6)

        # Anti-typo lock on #031 Eqs.(5)-(6): hot day (Tt2 = 320 K > 288.15 K) MUST REDUCE Nc = N / sqrt(theta2)!
        c_hot = corrected_speed_and_wf_ratio(60000.0, 0.025, 450000.0, 320.0)
        c_std = corrected_speed_and_wf_ratio(60000.0, 0.025, 450000.0, 288.15)
        self.assertLess(c_hot["N_corr_rpm"], c_std["N_corr_rpm"])
        self.assertAlmostEqual(c_hot["N_corr_rpm"], 60000.0 / math.sqrt(320.0 / 288.15), delta=1.0e-6)

    def test_10_wellborn_035_036_sduct_geometry_j402_107_kd2_knee_and_vg(self) -> None:
        """EQ-06-02/03: Wellborn #035/#036 exact S-duct geometry, VG distortion cut & J402 #107 Fig.13 KD2 knee."""
        # Wellborn AIAA-92-3622 (#035 p.4 PNG) & NASA TM-106411 (#036 p.22 PNG) baseline S-duct:
        # r1 = 10.21 cm, r2 = 12.57 cm, R = 102.1 cm (5*d1), theta_max/2 = 30 deg
        geo = wellborn_sduct_geometry(r1_m=0.1021, r2_m=0.1257, R_centerline_m=1.021, theta_max_half_deg=30.0, x_frac=0.5)
        self.assertAlmostEqual(geo["A2_over_A1"], 1.5156, delta=0.002)  # paper: 1.52
        self.assertAlmostEqual(geo["L_over_d1"], 5.0000, delta=0.002)   # paper: 5.00
        self.assertAlmostEqual(geo["dz_over_d1"], 1.3397, delta=0.002)  # paper: 1.34
        self.assertAlmostEqual(geo["s_over_d1"], 5.2360, delta=0.002)   # paper: 5.236
        self.assertAlmostEqual(geo["r_at_x_m"], 0.5 * (0.1021 + 0.1257), delta=1.0e-9)

        # Bare Wellborn S-duct vs Vortex Generators enabled (#035/#036): VGs cut distortion ~48% & boost pi_inlet
        s_bare = evaluate_inlet_aerodynamics_and_distortion(
            "s_duct_submerged", 0.60, 288.15, 101325.0, 1.35, 0.104, 0.040, 1.25, 1.52, 5.0, 1.34, False, 22.0
        )
        s_vg = evaluate_inlet_aerodynamics_and_distortion(
            "s_duct_submerged", 0.60, 288.15, 101325.0, 1.35, 0.104, 0.040, 1.25, 1.52, 5.0, 1.34, True, 22.0
        )
        self.assertGreater(s_vg["pi_inlet"], s_bare["pi_inlet"])
        self.assertLess(abs(s_vg["inlet_dc60_index"]), 0.60 * abs(s_bare["inlet_dc60_index"]))
        self.assertLess(s_vg["inlet_kd2_index"], 0.60 * s_bare["inlet_kd2_index"])
        # J402 #107 Fig. 13 knee: KD2 <= 600 -> 0% thrust loss; KD2 > 600 -> positive linear ramp up to ~4% at 1600
        self.assertAlmostEqual(s_vg["inlet_thrust_loss_distortion_pct"], 0.0, delta=1.0e-9)
        self.assertGreater(s_bare["inlet_thrust_loss_distortion_pct"], 0.5)
        self.assertLessEqual(s_bare["inlet_egt_rise_distortion_pct"], 1.5)

    def test_11_naca_033_thrustmeter_nasa_034_tare_and_schmidt_037_ejector_lobe_cap(self) -> None:
        """EQ-06-05/06/07: NACA #033 Eq.6 Engine B, NASA #034 Eq.2 tare balance & Schmidt #037 10-lobe saturation."""
        # NACA RM E53J15 (#033 Eq. 6 p.4 & Fig. 3b p.15 PNG): Engine B An = 2.93 ft^2 = 0.272206 m^2, Cj = 0.97
        # Paper notes K_gamma = 1.24 (gamma=1.25) to 1.265 (gamma=1.34), averaging 1.25 (exact at gamma=1.26: 1.2500)
        An_m2 = 2.93 * (0.3048 ** 2)
        F_tm_126 = naca_choked_thrustmeter_N(Pt9_Pa=2.5 * 101325.0, P0_Pa=101325.0, An_m2=An_m2, Cj=0.97, gamma=1.26)
        F_tm_130 = naca_choked_thrustmeter_N(Pt9_Pa=2.5 * 101325.0, P0_Pa=101325.0, An_m2=An_m2, Cj=0.97, gamma=1.30)
        F_paper_125 = 0.97 * An_m2 * (1.25 * 2.5 * 101325.0 - 101325.0)
        self.assertAlmostEqual(F_tm_126, F_paper_125, delta=0.001 * F_paper_125)
        self.assertAlmostEqual(F_tm_130, F_paper_125, delta=0.007 * F_paper_125)

        # NASA TP-2171 (#034 Eq. 2 p.10 PNG): exact 6-term gross thrust tare balance
        self.assertAlmostEqual(
            test_stand_gross_thrust_tare_balance(780.0, 12.5, 3.2, -1.8, 4.1, 2.0), 800.0, delta=1.0e-9
        )

        # Schmidt & Hupfer (#037 pp.16-17 PNG): static augmentation rises 6->8->10 (<=1.09), 12 lobes degrades ~1%!
        aug_0 = lobed_ejector_thrust_augmentation("fixed_convergent_conical", 0, 0.0)
        aug_6 = lobed_ejector_thrust_augmentation("lobed_ejector_static_ir", 6, 0.0)
        aug_8 = lobed_ejector_thrust_augmentation("lobed_ejector_static_ir", 8, 0.0)
        aug_10 = lobed_ejector_thrust_augmentation("lobed_ejector_static_ir", 10, 0.0)
        aug_12 = lobed_ejector_thrust_augmentation("lobed_ejector_static_ir", 12, 0.0)
        aug_10_cruise = lobed_ejector_thrust_augmentation("lobed_ejector_static_ir", 10, 0.50)
        self.assertEqual(aug_0, 1.0)
        self.assertLess(aug_6, aug_8)
        self.assertLess(aug_8, aug_10)
        self.assertLessEqual(aug_10, 1.091)
        self.assertLess(aug_12, aug_10 - 0.008)  # 12-lobe saturation drop (~1.1%)
        self.assertLess(aug_10_cruise, 1.0)      # cruise ram drag penalty at M0=0.50

        # EQ-06-04: Exact swirl thrust loss (1 - cos(alpha5))*100 (NO undocumented 1.15x magic multiplier!)
        noz_sw = evaluate_convergent_nozzle_diagnostics(
            nozzle_arch_type="fixed_convergent_conical", nozzle_velocity_coeff_Cv=0.985,
            nozzle_discharge_coeff=0.975, nozzle_conv_half_angle_deg=15.0,
            tailpipe_pt_recovery=0.99, ejector_lobe_count=0,
            Pt5_Pa=198000.0, Tt5_K=1030.0, P0_Pa=101325.0, A9_geom_m2=0.0065,
            mdot_turb_kg_s=1.35, V9_m_s=590.0, F_gross_N=800.0, M0=0.0, alpha5_exit_swirl_deg=12.0,
        )
        self.assertAlmostEqual(
            noz_sw["nozzle_swirl_thrust_loss_pct"], (1.0 - math.cos(math.radians(12.0))) * 100.0, delta=1.0e-9
        )

    def test_12_fozo_104_bldc_pump_polynomial_lag_deadtime_and_seldner_027_ode(self) -> None:
        """EQ-06-08/09/11: Fozo #104 Eqs.(2)&(4) K_FF/FF & pump lag sweep (passes <=0.05/0.025, fails >=0.10/0.10 & 0.30/0.60)."""
        # Fozo et al. (#104 Eqs. 2 & 4 p.6 PNG):
        # K_FF(PWM) = -2.013e-9*PWM^2 + 5.968e-6*PWM - 0.003119 [L/(min*us)] -> concave gain!
        # Steady flow FF(PWM) = K_FF(PWM) * PWM [L/min] -> 0.836 L/min @ 1000 us, 1.956 L/min @ 1500 us
        # Mass flow = FF * rho_fuel / 60000 [kg/s] -> 0.01115 kg/s @ 1000 us, 0.02608 kg/s @ 1500 us (rho=800 kg/m^3)
        k_1000 = bldc_pump_fozo_gain_L_min_per_us(1000.0)
        k_1500 = bldc_pump_fozo_gain_L_min_per_us(1500.0)
        q_1000 = bldc_pump_fozo_static_flow_L_min(1000.0)
        q_1500 = bldc_pump_fozo_static_flow_L_min(1500.0)
        m_700 = bldc_pump_fozo_static_flow_kg_s(700.0, rho_fuel_kg_m3=800.0)
        m_1000 = bldc_pump_fozo_static_flow_kg_s(1000.0, rho_fuel_kg_m3=800.0)
        m_1500 = bldc_pump_fozo_static_flow_kg_s(1500.0, rho_fuel_kg_m3=800.0)
        self.assertAlmostEqual(k_1000, 0.000836, delta=1.0e-6)
        self.assertAlmostEqual(k_1500, 0.00130375, delta=1.0e-6)
        self.assertAlmostEqual(q_1000, 0.836, delta=0.002)
        self.assertAlmostEqual(q_1500, 1.9556, delta=0.002)
        self.assertAlmostEqual(m_1000, 0.836 * 800.0 / 60000.0, delta=1.0e-5)
        self.assertAlmostEqual(m_1500, 1.955625 * 800.0 / 60000.0, delta=1.0e-5)
        self.assertGreater(m_700, 0.0)
        self.assertGreater(m_1000, m_700)
        self.assertGreater(m_1500, m_1000)
        # Concavity of gain K_FF(PWM) across [700, 1100, 1500] us
        k_700 = bldc_pump_fozo_gain_L_min_per_us(700.0)
        k_1100 = bldc_pump_fozo_gain_L_min_per_us(1100.0)
        self.assertLess(k_1500 - k_1100, k_1100 - k_700)

        # Closed-loop nonlinear shaft ODE + BLDC pump sweep
        base_ode = dict(
            N_des_rpm=64274.5, J_rotor_kg_m2=0.005894, PR_c_des=4.5, Tt2_K=288.15, Pt2_Pa=100311.75, P0_Pa=101325.0,
            Tt3_des_K=478.2, Tt4_des_K=1200.0, Tt5_des_K=1030.0, mdot_air_des_kg_s=1.3488, mdot_fuel_des_kg_s=0.02755,
            W_c_des_W=268560.0, W_t_des_W=274180.0, PR_t_des=2.166, eta_m=0.985, P_elec_W=1500.0, SM_nasa_pct=21.34,
            inlet_sm_loss_distortion_pct=0.3, secondary_air_bleed_frac=0.025, combustor_dp_frac=0.04, eta_b_des=0.98,
            fuel_lhv_J_kg=43.15e6, N_idle_pct=50.0, fadec_loop_dt_ms=5.0, fuel_pump_tau_s=0.035, fuel_pump_dead_time_s=0.0,
            egt_thermocouple_tau_s=0.30, egt_transient_limit_C=865.0, pmg_regen_brake_power_W=3500.0,
            fail_operational_enabled=True, fail_op_rate_limit_onset_pct=96.0, fail_op_ramp_96_to_100_s=0.667,
            starter_bldc_peak_power_W=3600.0, starter_max_torque_Nm=3.8, start_lightoff_N_pct=15.0,
            start_starter_cutoff_N_pct=38.0, comp_impeller_material="Ti-6Al-4V_forged_CNC", N_hard_fuel_cut_pct=108.5,
        )
        tr_nom = simulate_transient_fadec_1d(run_extra_pump_audit=True, **base_ode)
        pa = tr_nom["extra_pump_audit"]
        self.assertLess(tr_nom["t_snap_decel_100_50_s"], 4.0)      # (0.035, 0.000) PASS < 4.0 s
        self.assertLess(pa["spec_050_025"], 4.0)                   # (0.050, 0.025) PASS < 4.0 s
        self.assertGreater(pa["med_100_100"], 4.0)                 # (0.100, 0.100) FAIL > 4.0 s
        self.assertGreater(pa["fozo_300_600"], 5.0)                # (0.300, 0.600) HARD FAIL (#104)!
        self.assertLess(tr_nom["t_snap_decel_100_50_s"], pa["spec_050_025"])
        self.assertLess(pa["spec_050_025"], pa["med_100_100"])
        self.assertLess(pa["med_100_100"], pa["fozo_300_600"])

        # Seldner #027 Eq.(44)-(47) inertia scaling: 2x J_rotor -> 2x tau_mech & longer accel/decel!
        tr_heavy = simulate_transient_fadec_1d(**{**base_ode, "J_rotor_kg_m2": 2.0 * 0.005894})
        self.assertAlmostEqual(tr_heavy["rotor_mech_time_const_s"] / tr_nom["rotor_mech_time_const_s"], 2.0, delta=1.0e-6)
        self.assertGreater(tr_heavy["t_snap_accel_75_100_s"], 1.7 * tr_nom["t_snap_accel_75_100_s"])
        self.assertGreater(tr_heavy["t_snap_decel_100_50_s"], 1.7 * tr_nom["t_snap_decel_100_50_s"])

    def test_13_wallhagen_029_fail_op_xia_102_windmill_and_hu_105_digital_twin_kde(self) -> None:
        """EQ-06-14/16/18: Wallhagen #029 fail-op recovery, Xia #102 windmill & Hu #105 Table 13 KDE thresholds."""
        # Xia #102 p.7/9 PNG: unassisted kerosene windmill closes near Ma0=0.16, torch extends to 0.315, T_preheat >= 465 K
        wm_ker = evaluate_windmill_envelope("windmill_air_launch_primary", "glow_plug", "vaporizer_plain_bore", 64000.0, 1500.0)
        wm_torch = evaluate_windmill_envelope("windmill_air_launch_primary", "torch_starter_rail", "vaporizer_plain_bore", 64000.0, 3500.0)
        self.assertAlmostEqual(wm_ker["windmill_M0_max"], 0.160, delta=0.005)
        self.assertAlmostEqual(wm_torch["windmill_M0_max"], 0.315, delta=0.005)
        self.assertGreaterEqual(wm_ker["windmill_preheat_T_comb_K"], 465.0)
        self.assertGreaterEqual(wm_ker["windmill_lightoff_N_rpm"], 6000.0)

        # Hu #105 Eq.(12) p.6 & Table 13 p.18 PNG: r = |Pm - Ps| / ((Pmax - Pmin)/2) * 100%
        # Exact arithmetic: half_span = (1200 - 400)/2 = 400; |950 - 800|/400 * 100 = 37.5% -> trips T5 (30.2%) & T4 (35.9%), NOT P4 (48.3%)!
        r_t5 = offline_digital_twin_kde_deviation(950.0, 800.0, 400.0, 1200.0, "T5")
        r_p4 = offline_digital_twin_kde_deviation(950.0, 800.0, 400.0, 1200.0, "P4")
        self.assertAlmostEqual(r_t5["rel_err_pct"], 37.5, delta=1.0e-6)
        self.assertTrue(r_t5["kde_alarm_active"])
        self.assertFalse(r_p4["kde_alarm_active"])

    def test_14_no_safety_masking_clamps_distortion_wipes_sm_and_starter_sizing(self) -> None:
        """Zero fake max(5.0, SM) clamp: severe inlet distortion genuinely drives SM_trans < 5%; live PMG & starter ODE."""
        base_ode = dict(
            N_des_rpm=64274.5, J_rotor_kg_m2=0.005894, PR_c_des=4.5, Tt2_K=288.15, Pt2_Pa=100311.75, P0_Pa=101325.0,
            Tt3_des_K=478.2, Tt4_des_K=1200.0, Tt5_des_K=1030.0, mdot_air_des_kg_s=1.3488, mdot_fuel_des_kg_s=0.02755,
            W_c_des_W=268560.0, W_t_des_W=274180.0, PR_t_des=2.166, eta_m=0.985, P_elec_W=1500.0, SM_nasa_pct=21.34,
            inlet_sm_loss_distortion_pct=0.3, secondary_air_bleed_frac=0.025, combustor_dp_frac=0.04, eta_b_des=0.98,
            fuel_lhv_J_kg=43.15e6, N_idle_pct=50.0, fadec_loop_dt_ms=5.0, fuel_pump_tau_s=0.035, fuel_pump_dead_time_s=0.0,
            egt_thermocouple_tau_s=0.30, egt_transient_limit_C=865.0, pmg_regen_brake_power_W=3500.0,
            fail_operational_enabled=True, fail_op_rate_limit_onset_pct=96.0, fail_op_ramp_96_to_100_s=0.667,
            starter_bldc_peak_power_W=3600.0, starter_max_torque_Nm=3.8, start_lightoff_N_pct=15.0,
            start_starter_cutoff_N_pct=38.0, comp_impeller_material="Ti-6Al-4V_forged_CNC", N_hard_fuel_cut_pct=108.5,
        )
        tr_clean = simulate_transient_fadec_1d(**base_ode)
        tr_dist = simulate_transient_fadec_1d(**{**base_ode, "inlet_sm_loss_distortion_pct": 12.0})
        self.assertGreater(tr_clean["sm_transient_min_pct"], 8.5)
        self.assertLess(tr_dist["sm_transient_min_pct"], 3.0)  # PROVES zero fake max(5.0, SM) clamp!

        # Removing PMG regen braking slows snap deceleration
        tr_nobrk = simulate_transient_fadec_1d(**{**base_ode, "pmg_regen_brake_power_W": 0.0})
        self.assertGreater(tr_nobrk["t_snap_decel_100_50_s"], tr_clean["t_snap_decel_100_50_s"] + 0.15)

        # Halving coaxial starter torque/power lengthens ground start time past 7 s
        tr_weak = simulate_transient_fadec_1d(**{**base_ode, "starter_bldc_peak_power_W": 1200.0, "starter_max_torque_Nm": 1.2})
        self.assertGreater(tr_weak["t_ground_start_idle_s"], 7.0)


# ===========================================================================
# Part C: End-to-End Pipeline Integration, Unfrozen Vars & Adversarial Gates (4 Tests)
# ===========================================================================
class TestVVStage3PipelineIntegrationAndAdversarialGates(unittest.TestCase):
    """End-to-end MDA verification of Subsystems 05 & 06 across 20..2,000 N and negative safety locks."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.engine = ASTGateEngine(cls.graph)
        cls.pipe = FastMDAPipeline(cls.graph, gate_engine=cls.engine)
        cls.base = DesignState.from_master_graph_golden(cls.graph)

    def test_15_multiscale_20_to_2000N_zero_sub05_06_range_violations_and_92N_pr24_fix(self) -> None:
        """Full 20..2,000 N sweep with validate_ranges=True: 0 range violations, 0 gate ERRORs, 92 N PR=2.4 closed!"""
        sweep = [
            ("20N_PR2.4",   {"F_sls_target_N": 20.0,   "PR_c": 2.4, "Tt4_K": 1080.0}, True,  True),
            ("50N_PR2.6",   {"F_sls_target_N": 50.0,   "PR_c": 2.6, "Tt4_K": 1100.0}, True,  True),
            ("92N_PR2.4",   {"F_sls_target_N": 92.0,   "PR_c": 2.4, "Tt4_K": 1100.0}, True,  True),
            ("150N_PR3.0",  {"F_sls_target_N": 150.0,  "PR_c": 3.0, "Tt4_K": 1140.0}, True,  True),
            ("300N_PR3.6",  {"F_sls_target_N": 300.0,  "PR_c": 3.6, "Tt4_K": 1160.0}, True,  True),
            ("500N_PR4.0",  {"F_sls_target_N": 500.0,  "PR_c": 4.0, "Tt4_K": 1180.0}, True,  True),
            ("800N_JE180",  {},                                                       False, True),
            ("1400N_PR4.5", {"F_sls_target_N": 1400.0, "PR_c": 4.5, "Tt4_K": 1220.0}, True,  False),
            ("2000N_PR5.2", {"F_sls_target_N": 2000.0, "PR_c": 5.2, "Tt4_K": 1260.0}, True,  False),
        ]
        for label, ov, asc, expect_all_05_06_pass in sweep:
            with self.subTest(case=label):
                st = self.base.with_updates(ov, graph=self.graph, validate_ranges=False) if ov else self.base
                res = self.pipe.solve(st, auto_scale_geometry=asc, validate_ranges=True)
                self.assertTrue(res.converged, f"{label} did not converge")
                self.assertLess(res.elapsed_s, 2.0, f"{label} exceeded 2 s SLA: {res.elapsed_s:.3f} s")
                errs = [g.gate_id for g in res.gate_report.results if g.status == "ERROR"]
                self.assertEqual(errs, [], f"{label} gate ERRORs: {errs}")
                if expect_all_05_06_pass:
                    f0506 = [
                        g.gate_id for g in res.gate_report.results
                        if g.status == "FAIL" and g.severity == "HARD_BLOCK"
                        and (g.gate_id.startswith("GATE-05") or g.gate_id.startswith("GATE-06"))
                    ]
                    self.assertEqual(f0506, [], f"{label} unexpected Sub05/06 HARD_BLOCK fails: {f0506}")
                # Check raw uncapped yield SF telemetry is logged honestly
                self.assertIn("raw_turb_disk_yield_sf_cent", res.final_state.auxiliary_context)
                self.assertGreater(res.final_state.auxiliary_context["raw_turb_disk_yield_sf_cent"], 1.25)

    def test_16_live_sensitivity_of_all_unfrozen_sub05_and_sub06_variables(self) -> None:
        """Every previously frozen Sub05 & Sub06 parameter responds live end-to-end in FastMDAPipeline."""
        r0 = self.pipe.solve(self.base, validate_ranges=True)
        s0 = r0.final_state

        # 1. Sub05: bearing_dynamic_C_N -> bearing_L10_base_iso281_h (formerly frozen at 887.6 h!)
        r_c = self.pipe.solve(self.base.with_updates({"bearing_dynamic_C_N": 14000.0}, graph=self.graph), validate_ranges=True)
        self.assertGreater(r_c.final_state["bearing_L10_base_iso281_h"], 2.0 * s0["bearing_L10_base_iso281_h"])

        # 2. Sub05: comp_balance_seal_radius_m -> F_axial_net_sls_N (formerly ignored!)
        r_seal = self.pipe.solve(self.base.with_updates({"comp_balance_seal_radius_m": 0.030}, graph=self.graph), validate_ranges=True)
        self.assertGreater(r_seal.final_state["F_axial_net_sls_N"], s0["F_axial_net_sls_N"] + 150.0)

        # 3. Sub05: stator_thermal_break_m -> bearing_temp_rear_K (formerly frozen at 455.15 K!)
        r_nb = self.pipe.solve(self.base.with_updates({"stator_thermal_break_m": 0.0}, graph=self.graph), validate_ranges=False)
        self.assertGreater(r_nb.final_state["bearing_temp_rear_K"], s0["bearing_temp_rear_K"] + 30.0)

        # 4. Sub05: mount_stiffness_radial_N_m -> rotor_mode1_bounce_rpm & rotor_margin_rigid_below_idle_pct
        r_stiff = self.pipe.solve(self.base.with_updates({"mount_stiffness_radial_N_m": 16.0e6}, graph=self.graph), validate_ranges=True)
        self.assertGreater(r_stiff.final_state["rotor_mode1_bounce_rpm"], s0["rotor_mode1_bounce_rpm"] + 4000.0)
        self.assertLess(r_stiff.final_state["rotor_margin_rigid_below_idle_pct"], s0["rotor_margin_rigid_below_idle_pct"] - 10.0)

        # 5. Sub05: disk_burst_muf_factor & goodman_kt_fillet (formerly hardcoded 0.85 & 1.35!)
        r_muf = self.pipe.solve(
            self.base.with_updates({"disk_burst_muf_factor": 0.90, "goodman_kt_fillet": 1.60}, graph=self.graph),
            validate_ranges=True,
        )
        self.assertGreater(r_muf.final_state["imp_disk_burst_ratio_100pct"], s0["imp_disk_burst_ratio_100pct"])
        self.assertLess(r_muf.final_state["imp_goodman_allow_vib_fillet_MPa"], s0["imp_goodman_allow_vib_fillet_MPa"])

        # 6. Sub06: S-duct submerged inlet updates pi_inlet (Loop L5!), DC60, KD2, sm_effective_installed_pct
        r_sd = self.pipe.solve(
            self.base.with_updates(
                {
                    "inlet_arch_type": "s_duct_submerged",
                    "s_duct_area_ratio_A2_A1": 1.52,
                    "s_duct_length_to_d1_ratio": 5.0,
                    "s_duct_offset_to_d1_ratio": 1.34,
                    "s_duct_vortex_generators_enabled": True,
                },
                graph=self.graph,
            ),
            validate_ranges=True,
        )
        self.assertLess(r_sd.final_state["pi_inlet"], s0["pi_inlet"] - 0.02)
        self.assertLess(r_sd.final_state["inlet_dc60_index"], -0.15)
        self.assertGreater(r_sd.final_state["inlet_kd2_index"], 250.0)
        self.assertLess(r_sd.final_state["sm_effective_installed_pct"], s0["sm_effective_installed_pct"] - 1.0)

        # 7. Sub06: Lobed ejector updates ejector_thrust_aug_ratio (> 1.0 static!)
        r_ej = self.pipe.solve(
            self.base.with_updates({"nozzle_arch_type": "lobed_ejector_static_ir", "ejector_lobe_count": 8}, graph=self.graph),
            validate_ranges=True,
        )
        self.assertGreater(r_ej.final_state["ejector_thrust_aug_ratio"], 1.06)

        # 8. Sub06: Al-2618-T61_CNC impeller activates Block-1 90% speed cap
        r_al = self.pipe.solve(
            self.base.with_updates({"comp_impeller_material": "Al-2618-T61_CNC", "N_hard_fuel_cut_pct": 94.0}, graph=self.graph),
            validate_ranges=False,
        )
        self.assertEqual(r_al.final_state["block1_al_cap_pct"], 90.0)

        # 9. Sub06: PMG regen braking & starter peak power live in transient & start ODEs
        r_nobrk = self.pipe.solve(self.base.with_updates({"pmg_regen_brake_power_W": 0.0}, graph=self.graph), validate_ranges=True)
        self.assertGreater(r_nobrk.final_state["t_snap_decel_100_50_s"], s0["t_snap_decel_100_50_s"] + 0.15)
        r_st = self.pipe.solve(
            self.base.with_updates({"starter_bldc_peak_power_W": 1500.0, "starter_max_torque_Nm": 1.6}, graph=self.graph),
            validate_ranges=True,
        )
        self.assertGreater(r_st.final_state["t_ground_start_idle_s"], s0["t_ground_start_idle_s"] + 1.5)

    def test_17_adversarial_negative_gate_trips_sub05_and_sub06(self) -> None:
        """Fail-closed adversarial verification of critical Sub05 & Sub06 HARD_BLOCK gates (0 gate ERRORs)."""
        adversarial = [
            ("GATE-05-06", {"mount_stiffness_radial_N_m": 25.0e6}),
            ("GATE-05-08", {"comp_balance_seal_radius_m": 0.060}),
            ("GATE-05-09", {"bearing_arch_type": "all_steel_angular_contact_low_dn"}),
            ("GATE-05-10", {"bearing_lube_system": "grease_packed_PROHIBITED"}),
            ("GATE-05-10", {"bearing_mount_rear_type": "viton_oring_PROHIBITED_HOT"}),
            ("GATE-05-11", {"stator_thermal_break_m": 0.0010}),
            ("GATE-06-02", {"inlet_arch_type": "s_duct_submerged", "s_duct_area_ratio_A2_A1": 1.65, "s_duct_length_to_d1_ratio": 2.6, "s_duct_offset_to_d1_ratio": 2.0}),
            ("GATE-06-03", {"nozzle_arch_type": "lobed_ejector_static_ir", "ejector_lobe_count": 12}),
            ("GATE-06-05", {"ai_in_fadec_loop_allowed": True}),
            ("GATE-06-06", {"fuel_pump_tau_s": 0.30, "fuel_pump_dead_time_s": 0.60}),
            ("GATE-06-09", {"comp_impeller_material": "Al-2618-T61_CNC", "N_hard_fuel_cut_pct": 108.5}),
            ("GATE-06-10", {"egt_probe_count": 1}),
            ("GATE-06-12", {"starter_bldc_peak_power_W": 800.0, "starter_max_torque_Nm": 0.8}),
        ]
        for expected_gate, ov in adversarial:
            with self.subTest(expected_gate=expected_gate, ov=ov):
                st = self.base.with_updates(ov, graph=self.graph, validate_ranges=False)
                rr = self.pipe.solve(st, validate_ranges=False)
                errs = [g.gate_id for g in rr.gate_report.results if g.status == "ERROR"]
                self.assertEqual(errs, [], f"{expected_gate} caused gate ERRORs: {errs}")
                failed_ids = {g.gate_id for g in rr.gate_report.results if g.status == "FAIL"}
                self.assertIn(expected_gate, failed_ids, f"{expected_gate} failed to trip on {ov}; failed={sorted(failed_ids)}")

    def test_18_explicit_pi_inlet_override_vs_loop_l5_and_je180_exact_9_warnings(self) -> None:
        """Loop L5 respects explicit caller pi_inlet override; JE-180 golden locks 102/102 HB PASS & exact 9 WARNINGs."""
        # Explicit caller override of pi_inlet=0.94 must NOT be overwritten by pitot default 0.99!
        st_ov = self.base.with_updates({"pi_inlet": 0.94}, graph=self.graph)
        r_ov = self.pipe.solve(st_ov, validate_ranges=True)
        self.assertAlmostEqual(r_ov.final_state["pi_inlet"], 0.94, delta=1.0e-6)

        # JE-180 golden exact contract: 102/102 HARD_BLOCK PASS, exact 9 WARNINGs, 0 ERROR, < 2.0 s SLA
        r_gold = self.pipe.solve(self.base, validate_ranges=True)
        rep = r_gold.gate_report
        self.assertTrue(r_gold.converged)
        self.assertLess(r_gold.elapsed_s, 2.0)
        self.assertEqual(rep.hard_block_failed, 0)
        self.assertEqual(rep.hard_block_passed, 102)
        self.assertEqual(rep.error_count, 0)
        expected_warns = {
            "GATE-01-12", "GATE-03-14", "GATE-04-14",
            "GATE-07-15", "GATE-07-16", "GATE-07-17",
            "GATE-08-15", "GATE-08-16", "GATE-08-17",
        }
        actual_warns = {g.gate_id for g in rep.results if g.status == "WARNING"}
        self.assertEqual(actual_warns, expected_warns)

    def test_19_unmasked_safety_clamps_solid_cob_bore_and_cp8_continuous_l10(self) -> None:
        """Independent audit fixes: zero safety-masking clamps on start EGT/foil temp, bore logic, CP8 & L10."""
        r_gold = self.pipe.solve(self.base, validate_ranges=True)
        s0 = r_gold.final_state

        # 1. Start EGT is unmasked: lowering egt_transient_limit_C below physical flameout floor (600 C)
        # genuinely drives start_egt_peak_C > 600 C and trips GATE-06-09!
        r_lo = self.pipe.solve(
            self.base.with_updates({"egt_transient_limit_C": 600.0}, graph=self.graph, validate_ranges=False),
            validate_ranges=False,
        )
        self.assertGreater(r_lo.final_state["start_egt_peak_C"], 600.0)
        self.assertFalse(r_lo.gate_report.by_id("GATE-06-09").passed)

        # 2. Gas foil bearing thermal ceiling is unmasked: extreme heat soak genuinely exceeds 698.15 K -> trips GATE-05-09!
        r_fhot = self.pipe.solve(
            self.base.with_updates(
                {
                    "bearing_arch_type": "gas_foil_oil_free_low_alt",
                    "bearing_lube_system": "air_foil_oil_free",
                    "bearing_lube_fuel_frac": 0.0,
                    "bearing_mount_front_type": "metal_4land_spring_collar",
                    "Tt4_K": 1450.0,
                    "stator_thermal_break_m": 0.0,
                    "bleed_rear_bearing_frac": 0.002,
                },
                graph=self.graph,
                validate_ranges=False,
            ),
            validate_ranges=False,
        )
        self.assertGreater(r_fhot.final_state["bearing_temp_rear_K"], 698.15)
        self.assertFalse(r_fhot.gate_report.by_id("GATE-05-09").passed)

        # 3. Hub/bore mismatch never masks bore stress: solid_cob + 15 mm bore AND through_bore + 0 mm bore
        # both evaluate as hollow disks (~2x bore SCF) and trip GATE-05-02!
        r_sc15 = self.pipe.solve(
            self.base.with_updates(
                {"turbine_disk_hub_type": "solid_cob_bolted_stub", "turb_disk_bore_radius_m": 0.015},
                graph=self.graph,
                validate_ranges=False,
            ),
            validate_ranges=False,
        )
        r_tb0 = self.pipe.solve(
            self.base.with_updates(
                {"turbine_disk_hub_type": "through_bore_low_speed", "turb_disk_bore_radius_m": 0.0},
                graph=self.graph,
                validate_ranges=False,
            ),
            validate_ranges=False,
        )
        self.assertLess(r_sc15.final_state["turb_disk_yield_sf_cent"], s0["turb_disk_yield_sf_cent"] - 0.35)
        self.assertLess(r_tb0.final_state["turb_disk_yield_sf_cent"], s0["turb_disk_yield_sf_cent"] - 0.35)
        self.assertFalse(r_sc15.gate_report.by_id("GATE-05-02").passed)
        self.assertFalse(r_tb0.gate_report.by_id("GATE-05-02").passed)

        # 4. Axial thrust max corner uses abs(), includes CP8 107% peak (> SLS), and L10 reflects CP4 continuous load!
        self.assertGreater(s0["F_axial_net_max_corner_N"], s0["F_axial_net_sls_N"] + 80.0)
        self.assertLess(s0["bearing_L10_base_iso281_h"], 1000.0)  # CP4 continuous load (~928 h), NOT SLS (~1215 h)!
        r_rev = self.pipe.solve(
            self.base.with_updates({"comp_balance_seal_radius_m": 0.060}, graph=self.graph, validate_ranges=False),
            validate_ranges=False,
        )
        self.assertLess(r_rev.final_state["F_axial_net_min_corner_N"], 0.0)
        self.assertGreater(r_rev.final_state["F_axial_net_max_corner_N"], 0.0)  # max(abs(f)) is strictly >= 0!

        # 5. Ti-6Al-4V no double-softening check: at 175 C (448.15 K), E ~ 105 GPa and Se ~ 420 MPa
        p_ti = impeller_alloy_properties("Ti-6Al-4V_forged_CNC", 448.15)
        self.assertAlmostEqual(p_ti["E_Pa"], 105.0e9, delta=1.5e9)
        self.assertAlmostEqual(p_ti["se_MPa"], 420.0, delta=5.0)

    def test_20_chained_pi_inlet_override_foil_altitude_and_92N_all_turbine_archs(self) -> None:
        """Chained pi_inlet override vs arch switch, foil bearing 0..8 km derating & 92 N radial/mixed PASS."""
        # 1. Explicit pi_inlet override persists across unrelated Tt4 edit, then clears when switching inlet_arch_type
        r_a = self.pipe.solve(self.base.with_updates({"pi_inlet": 0.94}, graph=self.graph), validate_ranges=True)
        r_b = self.pipe.solve(r_a.final_state.with_updates({"Tt4_K": 1240.0}, graph=self.graph), validate_ranges=False)
        r_c = self.pipe.solve(
            r_b.final_state.with_updates(
                {
                    "inlet_arch_type": "s_duct_submerged",
                    "s_duct_area_ratio_A2_A1": 1.52,
                    "s_duct_length_to_d1_ratio": 5.0,
                    "s_duct_offset_to_d1_ratio": 1.34,
                    "s_duct_vortex_generators_enabled": True,
                },
                graph=self.graph,
                validate_ranges=False,
            ),
            validate_ranges=False,
        )
        r_d = self.pipe.solve(
            r_c.final_state.with_updates(
                {"inlet_arch_type": "bellmouth_test_stand", "s_duct_offset_to_d1_ratio": 0.0},
                graph=self.graph,
                validate_ranges=False,
            ),
            validate_ranges=False,
        )
        self.assertAlmostEqual(r_a.final_state["pi_inlet"], 0.94, delta=1.0e-6)
        self.assertAlmostEqual(r_b.final_state["pi_inlet"], 0.94, delta=1.0e-6)
        self.assertNotAlmostEqual(r_c.final_state["pi_inlet"], 0.94, places=3)
        self.assertAlmostEqual(r_d.final_state["pi_inlet"], 0.99, delta=0.005)

        # 2. Gas foil bearing altitude derating matrix across 0 / 2500 / 8000 m at 20 N & 150 N
        for F_t in (20.0, 150.0):
            caps = []
            for alt in (0.0, 2500.0, 8000.0):
                st_f = self.base.with_updates(
                    {
                        "F_sls_target_N": F_t, "PR_c": 2.6, "Tt4_K": 1100.0, "alt_m": alt,
                        "bearing_arch_type": "gas_foil_oil_free_low_alt",
                        "bearing_lube_system": "air_foil_oil_free",
                        "bearing_lube_fuel_frac": 0.0,
                        "bearing_mount_front_type": "metal_4land_spring_collar",
                    },
                    graph=self.graph,
                    validate_ranges=False,
                )
                rf = self.pipe.solve(st_f, auto_scale_geometry=True, validate_ranges=False)
                self.assertEqual(rf.gate_report.error_count, 0)
                self.assertGreater(rf.final_state["F_axial_net_max_corner_N"], 0.0)
                if alt > 3000.0:
                    self.assertFalse(rf.gate_report.by_id("GATE-05-10").passed)
                caps.append(rf.final_state["foil_thrust_load_cap_N"])
            self.assertGreater(caps[0], caps[1])
            self.assertLess(caps[2], 0.50 * caps[0])

        # 3. 92 N PR=2.4 passes ALL Sub05/06 HARD_BLOCK gates across axial, radial & mixed-flow turbines!
        for arch in ("axial_1stage", "radial_inflow_1stage", "mixed_flow_1stage"):
            with self.subTest(arch=arch):
                st_92 = self.base.with_updates(
                    {"F_sls_target_N": 92.0, "PR_c": 2.4, "Tt4_K": 1100.0, "turbine_arch_type": arch},
                    graph=self.graph,
                    validate_ranges=False,
                )
                r92 = self.pipe.solve(st_92, auto_scale_geometry=True, validate_ranges=False)
                self.assertTrue(r92.converged)
                self.assertEqual(r92.gate_report.error_count, 0)
                f0506 = [
                    g.gate_id for g in r92.gate_report.results
                    if g.status == "FAIL" and g.severity == "HARD_BLOCK"
                    and (g.gate_id.startswith("GATE-05") or g.gate_id.startswith("GATE-06"))
                ]
                self.assertEqual(f0506, [], f"92N {arch} unexpected Sub05/06 fails: {f0506}")
                self.assertLessEqual(r92.final_state.auxiliary_context["raw_turb_disk_yield_sf_cent"], 3.0)


if __name__ == "__main__":
    unittest.main()
