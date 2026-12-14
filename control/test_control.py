"""Unit & Verification Tests for JE-180 Phase 5.2 Transient ODE & Digital FADEC."""

from __future__ import annotations

import csv
import json
import unittest
from pathlib import Path


class TestPhase5TransientAndFADEC(unittest.TestCase):
    def test_gate_g5_2_all_checks_pass(self) -> None:
        root = Path(".")
        res = json.loads((root / "control" / "transient_results.json").read_text(encoding="utf-8"))
        sched = json.loads((root / "control" / "fadec_schedules.json").read_text(encoding="utf-8"))

        self.assertEqual(res["gate_G5_2_status"], "PASS_0D_MAP_PRELIMINARY")
        self.assertTrue(all(res["gate_G5_2_checks"].values()), msg=f"Failed checks: {res['gate_G5_2_checks']}")
        # Verify zero AI/LLM inside real-time FADEC loop
        self.assertFalse(sched["metadata"]["ai_in_control_loop"])
        self.assertLessEqual(sched["metadata"]["control_loop_dt_ms"], 10.0)

        # Verify numerical gate thresholds directly
        self.assertLessEqual(res["ground_start_sequence"]["t_self_sustaining_idle_50pct_s"], 7.0)
        self.assertLess(res["maneuvers"]["SnapAccel_75_to_100pct"]["t_95pct_response_s"], 5.0)
        self.assertGreaterEqual(res["maneuvers"]["SnapAccel_75_to_100pct"]["min_SM_trans_pct"], 5.0)
        self.assertLess(res["maneuvers"]["SnapDecel_100_to_50pct"]["t_95pct_response_s"], 4.0)
        self.assertLessEqual(res["maneuvers"]["SlamAccel_50_to_100pct"]["max_EGT_C"], 865.0)
        self.assertIsNotNone(res["maneuvers"]["FailOp_P3_Dropout_75_to_100pct"]["fault_detected_time_s"])
        self.assertIsNotNone(res["maneuvers"]["FailOp_N_Tach_Dropout_75_to_100pct"]["fault_detected_time_s"])

    def test_transient_traces_csv_and_fadec_spec_exist(self) -> None:
        root = Path(".")
        csv_path = root / "control" / "transient_traces.csv"
        spec_path = root / "docs" / "spec-fadec-control.md"
        self.assertTrue(csv_path.exists())
        self.assertTrue(spec_path.exists())
        with csv_path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertGreater(len(rows), 400)
        scenarios = {r["scenario"] for r in rows}
        self.assertEqual(len(scenarios), 5)

    def test_bldc_pump_deadtime_audit_and_instrumentation_118_pdf(self) -> None:
        root = Path(".")
        res = json.loads((root / "control" / "transient_results.json").read_text(encoding="utf-8"))
        sched = json.loads((root / "control" / "fadec_schedules.json").read_text(encoding="utf-8"))

        self.assertGreaterEqual(sched["limits"]["egt_probe_count_min"], 3)
        self.assertLessEqual(sched["limits"]["fuel_pump_dead_time_max_spec_s"], 0.03)
        audit = {r["case"]: r for r in res["bldc_pump_deadtime_sensitivity_104"]}
        self.assertTrue(audit["JE180_Nominal_CloseCoupled"]["pass_combined_G5_2"])
        self.assertTrue(audit["MaxSpec_Decel4s_Boundary"]["pass_combined_G5_2"])
        self.assertFalse(audit["LongLine_Degraded_100ms"]["pass_decel_lt_4s_G5_2"])
        self.assertFalse(audit["Fozo_104_Unmitigated_iSTC21v"]["pass_decel_lt_4s_G5_2"])
        self.assertGreater(audit["Fozo_104_Unmitigated_iSTC21v"]["accel_t_95pct_s"], 3.5)


if __name__ == "__main__":
    unittest.main()
