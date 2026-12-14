"""Unit & 3D geometry regression tests for Phase 3 (Steps 3.1 & 3.2)."""

from __future__ import annotations

import math
import unittest
from pathlib import Path

from cad.engine_assembly import run_step_3_1
from cad.nurbs_blades import revolve_closed_profile, run_blades_3d, verify_watertight_manifold
from dfam.dfam_audit import run_step_3_2
from dfam.verify_phase3_gates import evaluate_phase3_gates


class TestPhase3GeometryAndDfAM(unittest.TestCase):
    def test_revolved_annulus_exact_volume_and_watertight(self):
        # Cylinder r_in=40 mm, r_out=50 mm, h=100 mm -> exact V = pi*(50^2 - 40^2)*100 / 1000 = 282.743 cm3
        prof = [(0.0, 40.0), (0.0, 50.0), (100.0, 50.0), (100.0, 40.0)]
        tris = revolve_closed_profile(prof, n_theta=180)
        res = verify_watertight_manifold(tris)
        self.assertTrue(res["watertight_2manifold"])
        self.assertEqual(res["boundary_edges"], 0)
        self.assertEqual(res["non_manifold_edges"], 0)
        exact_cm3 = math.pi * (50.0**2 - 40.0**2) * 100.0 / 1000.0
        self.assertAlmostEqual(res["volume_cm3"], exact_cm3, delta=0.5)

    def test_full_phase3_pipeline_and_gates_pass(self):
        root = Path(".")
        run_blades_3d(root)
        run_step_3_1(root)
        run_step_3_2(root)
        rep = evaluate_phase3_gates(root)
        self.assertEqual(rep["G3_1_status"], "PASS", f"G3.1 failed: {rep['G3_1_checks']}")
        self.assertEqual(rep["G3_2_status"], "PASS", f"G3.2 failed: {rep['G3_2_checks']}")
        self.assertEqual(rep["overall_status"], "PASS")


if __name__ == "__main__":
    unittest.main()
