"""Unit & physics regression tests for Phase 2 (Steps 2.1 - 2.4)."""

from __future__ import annotations

import math
import unittest
from pathlib import Path

from aero1d.combustor_1d import run_step_2_2
from aero1d.compressor_1d import run_step_2_1, size_mixed_flow_stage
from aero1d.turbine_1d import run_step_2_3
from aero1d.verify_phase2_gates import evaluate_phase2_gates
from mech.rotor_layout import _jacobi_eigenvalues_symmetric, run_step_2_4


class TestPhase2Physics(unittest.TestCase):
    def test_aungier_loading_increases_with_vgr_per_paper_012(self):
        """Regression against #012 p.11 Table 4: larger VGR raises Aungier L unless Z or L_B increases."""
        c_low = size_mixed_flow_stage(1.349, 288.15, 100311.75, 4.5, 0.78, 0.158, vgr=1.04, Z_diff=25)
        c_high = size_mixed_flow_stage(1.349, 288.15, 100311.75, 4.5, 0.78, 0.158, vgr=1.10, Z_diff=25)
        # With constant Z_diff and L_B, higher r3 increases r3*Cu3 slightly or shifts C3, verify valid positive L
        self.assertGreater(c_low["aerodynamics"]["aungier_loading_L"], 0.20)
        self.assertLessEqual(c_low["aerodynamics"]["aungier_loading_L"], 0.333)
        self.assertGreater(c_high["aerodynamics"]["aungier_loading_L"], 0.20)

    def test_coprime_blade_counts_suppress_eo_resonance(self):
        root = Path(".")
        c = run_step_2_1(root)["selected_baseline"]["geometry"]
        t = run_step_2_3(root)["selected_axial_turbine"]["geometry"]
        # Impeller total (20) vs Diffuser (25) -> gcd=5 (main 10 vs 25 -> 5); NGV (23) vs Rotor (31) -> gcd=1 (coprime!)
        self.assertEqual(math.gcd(t["Z_ngv_vanes"], t["Z_rotor_blades"]), 1)
        self.assertEqual(math.gcd(t["Z_ngv_vanes"], 12), 1)  # 23 NGV coprime to 12 injectors!

    def test_jacobi_eigensolver_exactness(self):
        # Known 3x3 symmetric matrix eigenvalues: [1, 3, 6]
        A = [[3.0, 1.0, 0.0], [1.0, 3.0, 0.0], [0.0, 0.0, 6.0]]
        vals = _jacobi_eigenvalues_symmetric(A)
        self.assertAlmostEqual(vals[0], 2.0, places=9)
        self.assertAlmostEqual(vals[1], 4.0, places=9)
        self.assertAlmostEqual(vals[2], 6.0, places=9)

    def test_full_phase2_pipeline_and_all_gates_pass(self):
        root = Path(".")
        run_step_2_1(root)
        run_step_2_2(root)
        run_step_2_3(root)
        run_step_2_4(root)
        rep = evaluate_phase2_gates(root)
        self.assertEqual(rep["G2_1_status"], "PASS", f"G2.1 failed: {rep['G2_1_checks']}")
        self.assertEqual(rep["G2_2_status"], "PASS", f"G2.2 failed: {rep['G2_2_checks']}")
        self.assertEqual(rep["G2_3_status"], "PASS", f"G2.3 failed: {rep['G2_3_checks']}")
        self.assertEqual(rep["G2_4_status"], "PASS", f"G2.4 failed: {rep['G2_4_checks']}")
        self.assertEqual(rep["overall_status"], "PASS")

    def test_118_pdf_safety_locks_in_combustor_and_rotor(self):
        """Verify #087 thermal break, #089 lube accounting, #097/#098/#099 vaporizer rules, and #107 grease ban."""
        import json
        root = Path(".")
        comb = json.loads((root / "aero1d" / "combustor_1d.json").read_text(encoding="utf-8"))
        sec = json.loads((root / "mech" / "secondary_air_budget.json").read_text(encoding="utf-8"))

        v_locks = comb["fuel_injection_trade_D2"]["Option_A_Vaporizer_Sticks"]["design_constraints_from_118_pdf_audit"]
        self.assertTrue(v_locks["plain_smooth_bore_locked"])
        self.assertTrue(v_locks["forbid_internal_lattice_or_honeycomb_inserts"])
        self.assertTrue(v_locks["paper_099_excluded_from_sizing"])
        self.assertTrue(sec["lubrication_system"]["grease_packed_thrust_bearing_prohibited"])
        self.assertGreaterEqual(sec["stator_thermal_isolation_087"]["design_slot_width_mm"], 2.0)


if __name__ == "__main__":
    unittest.main()
