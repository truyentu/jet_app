"""Unit and physics regression tests for Phase 1 0D real-gas turbojet solver."""

from __future__ import annotations

import math
import unittest
from pathlib import Path

from cycle.off_design import run_step_1_2
from cycle.on_design import EngineDesignInput, run_step_1_1, solve_on_design
from cycle.thermo import (
    P_STD,
    T_STD,
    T_from_h,
    T_isentropic,
    gas_R,
    gas_cp,
    gas_gamma,
    gas_h,
    isa_atmosphere,
    P_ratio_isentropic,
    reynolds_number_index,
)
from cycle.validation import run_validation
from cycle.verify_gates import evaluate_gates


class TestThermoPhysics(unittest.TestCase):
    def test_dry_air_std_properties(self):
        self.assertAlmostEqual(gas_R(0.0), 287.05, delta=0.15)
        self.assertAlmostEqual(gas_cp(288.15, 0.0), 1004.7, delta=1.5)
        self.assertAlmostEqual(gas_gamma(288.15, 0.0), 1.400, delta=0.002)

    def test_polynomial_continuity_at_1000K(self):
        for far in (0.0, 0.02):
            h_below = gas_h(999.999, far)
            h_above = gas_h(1000.001, far)
            self.assertAlmostEqual(h_below, h_above, delta=5.0)
            cp_below = gas_cp(999.999, far)
            cp_above = gas_cp(1000.001, far)
            self.assertAlmostEqual(cp_below, cp_above, delta=1.0)

    def test_enthalpy_and_isentropic_roundtrips(self):
        for far in (0.0, 0.018):
            for T in (300.0, 750.0, 1200.0, 1600.0):
                T_rec = T_from_h(gas_h(T, far), far)
                self.assertAlmostEqual(T_rec, T, delta=1e-6)
            T2 = T_isentropic(300.0, 4.5, far)
            pr_back = P_ratio_isentropic(300.0, T2, far)
            self.assertAlmostEqual(pr_back, 4.5, delta=1e-8)

    def test_isa_and_rni(self):
        sl = isa_atmosphere(0.0)
        self.assertAlmostEqual(sl.T_K, 288.15, delta=1e-6)
        self.assertAlmostEqual(sl.P_Pa, 101325.0, delta=1e-3)
        self.assertAlmostEqual(reynolds_number_index(T_STD, P_STD), 1.0, delta=1e-9)
        cr = isa_atmosphere(6096.0)
        self.assertAlmostEqual(cr.T_K, 248.53, delta=0.2)
        self.assertAlmostEqual(cr.P_Pa, 46563.0, delta=100.0)


class TestCycleNoPaper002Bugs(unittest.TestCase):
    def test_eta_b_is_in_numerator_not_denominator(self):
        """Regression against #002 Eq.(8) bug: higher eta_b must reduce fuel flow."""
        r_low = solve_on_design(EngineDesignInput(combustor_eff=0.90))
        r_high = solve_on_design(EngineDesignInput(combustor_eff=0.98))
        self.assertLess(r_high.mdot_fuel_kg_s, r_low.mdot_fuel_kg_s)

    def test_exact_shaft_balance_no_bwr_bug(self):
        """Regression against #002 Eq.(12) bug: Wt*eta_m == Wc + P_elec."""
        r = solve_on_design(EngineDesignInput(shaft_power_offtake_W=1500.0, mechanical_eff=0.985))
        self.assertLess(r.shaft_balance_rel_err, 1e-10)
        self.assertAlmostEqual(r.turbine_work_W * 0.985, r.compressor_work_W + 1500.0, delta=0.05)

    def test_egt_is_total_Tt5_not_static_T9(self):
        """Regression against #002 Eq.(27) bug: EGT = Tt5 > static T9 by >100 K when choked."""
        r = solve_on_design(EngineDesignInput())
        self.assertTrue(r.nozzle_choked)
        self.assertGreater(r.egt_Tt5_K - r.nozzle_static_T9_K, 100.0)
        self.assertAlmostEqual(r.egt_Tt5_K, float(r.stations["5"]["T_t_K"]), delta=1e-3)

    def test_bearing_lube_fuel_oil_accounting_per_paper_089(self):
        """Regression for #089 p.3, 16: total-loss fuel-oil lube tap increases tank TSFC proportionally."""
        r0 = solve_on_design(EngineDesignInput(bearing_lube_fuel_frac=0.0))
        r3 = solve_on_design(EngineDesignInput(bearing_lube_fuel_frac=0.03))
        self.assertAlmostEqual(r3.tsfc_kg_N_h / r0.tsfc_kg_N_h, 1.03, delta=1e-4)
        self.assertAlmostEqual(r3.net_thrust_N, r0.net_thrust_N, delta=1e-6)


class TestPhase1GatesEndToEnd(unittest.TestCase):
    def test_full_phase1_pipeline_and_gates_pass(self):
        root = Path(".")
        run_step_1_1(root)
        run_validation(root)
        run_step_1_2(root)
        rep = evaluate_gates(root)
        self.assertEqual(rep["G1_1_status"], "PASS", f"G1.1 failed: {rep['G1_1_checks']}")
        self.assertEqual(rep["G1_2_status"], "PASS", f"G1.2 failed: {rep['G1_2_checks']}")
        self.assertEqual(rep["overall_status"], "PASS")


if __name__ == "__main__":
    unittest.main()
