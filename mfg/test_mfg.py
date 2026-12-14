"""Unit & Verification Tests for JE-180 Phase 6 GD&T Stack-Up, Hybrid Process Plan & LPBF QA."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


class TestPhase6Manufacturing(unittest.TestCase):
    def test_all_five_gdt_chains_pass(self) -> None:
        root = Path(".")
        gdt = json.loads((root / "mfg" / "gdt_stackup_report.json").read_text(encoding="utf-8"))
        self.assertTrue(gdt["all_chains_pass"])
        # Confirm NGV throat quantitatively proves as-printed exceeds 1.5% and calibrated passes <= 1.5%
        c4 = gdt["chains"]["C4_ngv_throat_area"]
        self.assertTrue(c4["as_printed_exceeds_1_5pct_proving_calibration_needed"])
        self.assertLessEqual(c4["cnc_afm_calibrated_wc_err_pct"], 1.5)
        # Confirm zero-rub worst-case minimum at turbine transient snap pinch
        c3 = gdt["chains"]["C3_turbine_radial_tip"]
        self.assertGreaterEqual(c3["snap_pinch_worst_case_min_mm"], 0.10)

    def test_lpbf_window_distortion_and_coupon_plan(self) -> None:
        root = Path(".")
        win = json.loads((root / "mfg" / "lpbf_process_window.json").read_text(encoding="utf-8"))
        dist = json.loads((root / "mfg" / "distortion_report.json").read_text(encoding="utf-8"))
        coupon_md = (root / "mfg" / "coupon_test_plan.md").read_text(encoding="utf-8")

        ved = win["nominal_starting_window_in718"]["volumetric_energy_density_VED_J_mm3"]["nominal_center"]
        self.assertTrue(60.0 <= ved <= 120.0)
        self.assertEqual(win["meltpool_defect_avoidance_criteria"]["coupon_acceptance_density_pct"], 99.5)
        self.assertTrue(dist["all_datums_lt_50pct_stock"])
        self.assertLess(dist["max_distortion_pct_of_stock"], 50.0)

        # Verify critical non-extrapolation, metallography/hot-tensile (#100/#117/#118), and IN718 turbine warnings
        self.assertIn("SS316L", coupon_md)
        self.assertIn("IN625", coupon_md)
        self.assertIn("SEBM", coupon_md)
        self.assertIn("ASTM E21", coupon_md)
        self.assertIn("Laves", coupon_md)
        self.assertIn("99,5", coupon_md)
        self.assertIn("IN718", coupon_md)
        self.assertFalse(win["meltpool_defect_avoidance_criteria"]["mandatory_metallography_and_hot_tensile_gate_100"]["density_alone_sufficient"])


if __name__ == "__main__":
    unittest.main()
