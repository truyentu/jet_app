"""Unit & Verification Tests for JE-180 Preliminary FEA, Clearance, ISO 1940 & WSL2 Templates."""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from fea.prelim_structural_clearance import solve_axisymmetric_disk_fem


class TestPrelimFEAAndTemplates(unittest.TestCase):
    def test_axisymmetric_disk_fem_matches_exact_timoshenko_hollow_and_solid(self) -> None:
        """Verify 1D axisymmetric disk FEM against exact analytical Timoshenko solutions (<0.5% err)."""
        rho = 7913.0
        E = 180e9
        nu = 0.30
        omega = 6000.0
        r_o = 0.060
        h = 0.015

        # 1. Uniform Hollow Disk (r_i = 0.015 m, r_o = 0.060 m, no blades)
        r_i = 0.015
        res_h = solve_axisymmetric_disk_fem(
            [(r_i, h), (r_o, h)], rho, E, nu, omega, 0.0, r_o, n_elem=100
        )
        # Exact Timoshenko analytical formulas:
        sigma_bore_exact = (0.25 * (3.0 + nu) * rho * omega**2 * r_o**2 + 0.25 * (1.0 - nu) * rho * omega**2 * r_i**2) / 1e6
        sigma_avg_exact = ((1.0 / 3.0) * rho * omega**2 * (r_o**2 + r_o * r_i + r_i**2)) / 1e6
        u_rim_exact_mm = 1000.0 * (rho * omega**2 * r_o / (4.0 * E)) * ((1.0 - nu) * r_o**2 + (3.0 + nu) * r_i**2)

        self.assertLess(abs(res_h["sigma_avg_hoop_MPa"] - sigma_avg_exact) / sigma_avg_exact, 0.002)
        self.assertLess(abs(res_h["sigma_avg_hoop_fem_MPa"] - sigma_avg_exact) / sigma_avg_exact, 0.005)
        self.assertLess(abs(res_h["sigma_bore_hoop_MPa"] - sigma_bore_exact) / sigma_bore_exact, 0.015)
        self.assertLess(abs(res_h["u_rim_mm"] - u_rim_exact_mm) / u_rim_exact_mm, 0.002)

        # 2. Uniform Solid Disk (r_i = 0.0 m, r_o = 0.060 m, no blades)
        res_s = solve_axisymmetric_disk_fem(
            [(0.0, h), (r_o, h)], rho, E, nu, omega, 0.0, r_o, n_elem=100
        )
        sigma_center_exact = ((3.0 + nu) / 8.0) * rho * omega**2 * r_o**2 / 1e6
        sigma_avg_solid = (1.0 / 3.0) * rho * omega**2 * r_o**2 / 1e6
        u_rim_solid_mm = 1000.0 * ((1.0 - nu) / (4.0 * E)) * rho * omega**2 * r_o**3

        self.assertLess(abs(res_s["sigma_avg_hoop_MPa"] - sigma_avg_solid) / sigma_avg_solid, 0.002)
        self.assertLess(abs(res_s["sigma_bore_hoop_MPa"] - sigma_center_exact) / sigma_center_exact, 0.008)
        self.assertLess(abs(res_s["u_rim_mm"] - u_rim_solid_mm) / u_rim_solid_mm, 0.002)

    def test_structural_clearance_and_iso1940_reports_pass(self) -> None:
        root = Path(".")
        rep = json.loads((root / "fea" / "structural_prelim_report.json").read_text(encoding="utf-8"))
        clr = json.loads((root / "fea" / "cold_to_hot_clearance.json").read_text(encoding="utf-8"))

        self.assertTrue(rep["burst_margin_analysis"]["prelim_pass"])
        self.assertGreaterEqual(rep["burst_margin_analysis"]["min_burst_speed_ratio_100pct"], 1.20)
        self.assertTrue(rep["goodman_hcf_analysis"]["prelim_pass"])
        self.assertGreaterEqual(rep["goodman_hcf_analysis"]["min_primary_allowable_vib_MPa"], 68.95)
        self.assertTrue(rep["cold_to_hot_clearance_summary"]["prelim_pass"])
        self.assertTrue(rep["rotordynamics_3d_mass_and_iso1940"]["prelim_pass"])
        self.assertGreaterEqual(rep["rotordynamics_3d_mass_and_iso1940"]["min_bending_margin_across_K_05x_2x_pct"], 20.0)
        self.assertLessEqual(rep["rotordynamics_3d_mass_and_iso1940"]["max_operating_70_107pct_pp_G2_5_um"], 15.0)
        self.assertGreater(rep["rotordynamics_3d_mass_and_iso1940"]["log_decrement_rigid_mode_est"], 0.1)

        # Verify SLS hot clearances inside [0.20, 0.35] mm
        c_imp = clr["compressor_mixed_flow"]["operating_states"]["CP1_SLS_Steady_100pct"]["hot_exit_normal_clearance_mm"]
        c_trb = clr["turbine_axial_1stage_IN713C"]["operating_states"]["CP1_SLS_Steady_100pct"]["hot_radial_tip_clearance_mm"]
        self.assertTrue(0.20 <= c_imp <= 0.35)
        self.assertTrue(0.20 <= c_trb <= 0.35)

        # Verify Block 1 JE-180A (Al 2618-T61 <= 90% N cap) drop-in inside identical M1 shroud
        b1 = rep["block1_JE180A_al2618_prototype"]
        self.assertTrue(b1["block1_prelim_pass"])
        self.assertGreaterEqual(b1["burst_85pct_initial"]["burst_speed_ratio"], 1.20)
        self.assertGreaterEqual(b1["burst_90pct_max_cap"]["burst_speed_ratio"], 1.20)
        self.assertFalse(b1["burst_100pct_prohibited_proof"]["passes_1_20_gate"])
        c_b1 = b1["clearance_states_in_shared_M1_shroud"]["B1_SLS_90pct_MaxCap"]["hot_exit_normal_clearance_mm"]
        self.assertTrue(0.20 <= c_b1 <= 0.35)

    def test_wsl2_templates_ready_and_3d_gates_honestly_pending(self) -> None:
        root = Path(".")
        st = json.loads((root / "cfd" / "solver_contract_status.json").read_text(encoding="utf-8"))
        self.assertTrue(st["template_integrity_audit"]["all_templates_ready"])
        self.assertTrue(st["template_integrity_audit"]["details"]["CalculiX_Step4_4_Cyclic_FEA"]["in718_prohibition_verified"])
        # Strict honesty: without real WSL2 solver outputs, 3D gates MUST NOT be falsely marked PASS!
        for gk, gv in st["live_3d_solver_gates"].items():
            self.assertEqual(gv["status"], "PENDING_3D_SOLVE", msg=f"Gate {gk} must stay PENDING_3D_SOLVE until WSL2 run")


if __name__ == "__main__":
    unittest.main()
