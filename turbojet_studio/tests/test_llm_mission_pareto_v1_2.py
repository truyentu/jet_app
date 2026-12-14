"""Unit & Headless Qt Integration Tests for LLM Workflow Upgrade Phase 2 (v1.2).

Verifies:
  1. Natural-Language Mission Brief -> Structured Preset + Seed:
     - Vietnamese + English + Imperial unit conversions (kN, lbf, kgf, mm, cm, in, km, ft, C->K).
     - Strict MasterGraph clamping + explicit GATE-04-09/GATE-08-04 refusal of IN718 hot turbine rotor.
     - Pre-flight privacy firewall blocks CAD/STEP/STL/secrets pasted into Mission Brief.
     - Solver-verified FastMDAPipeline What-If preview + PENDING_HITL Diff Card (`ACT-01-05`) + `tool_trace`.
  2. MDO Pareto Trade-Off Narrator:
     - Graceful honest fallback before MDO has run (zero hallucinated Pareto points).
     - Real NSGA-II + SLSQP feasible Pareto anchor identification (Balanced Knee, Min TSFC, Min Mass, Max Margin),
       variable sensitivity spans, OOD Mahalanobis telemetry, selectable `ACT-08-08` HITL Diff Cards, and
       GATE-08-07/08 Reviewer vetoes on adversarial LLM narrative.
  3. End-to-End Headless PySide6 GUI (`TurbojetMainWindow`):
     - `SpecEditorWidget` (`MissionBriefInput` + `MissionBriefBtn`) -> LLM Dock auto-opens -> `Approve & Apply`
       triggers auto-scaled Fast MDA matching the new thrust & altitude!
     - Compact async MDO -> `ParetoPlotsWidget` (`ParetoNarrateBtn`) -> LLM Dock renders Pareto anchor trade-off
       and `Tool Trace` cleanly within `1280x720` minimum bounds.
"""

from __future__ import annotations

import gc
import os
import time
import unittest
from pathlib import Path
from typing import Any, List, Mapping, Optional

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.llm import (
    CloudLLMAdvisor,
    PROVIDER_OFFLINE,
    PROVIDER_OPENAI_COMPAT,
    parse_mission_brief_deterministic,
)
from turbojet_studio.llm.privacy_filter import CloudPrivacyViolationError
from turbojet_studio.mdo.nsga2_optimizer import MDOConfig, NSGA2Optimizer
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.main_window import TurbojetMainWindow

REPO_ROOT = Path(__file__).resolve().parents[2]


def _pump_until(pred, *, timeout_s: float = 25.0) -> bool:
    app = QtWidgets.QApplication.instance()
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        if app is not None:
            app.processEvents()
        if pred():
            return True
        time.sleep(0.015)
    if app is not None:
        app.processEvents()
    return bool(pred())


class TestLLMMissionBriefAndParetoNarratorV12(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph(REPO_ROOT)
        cls.snap = load_je180_golden_snapshot(REPO_ROOT)
        cls.engine = ASTGateEngine(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)
        cls.golden_state = build_je180_seed_state(cls.graph, cls.snap)
        cls.golden_report = cls.engine.evaluate_all(cls.golden_state)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.golden_state = None
        cls.golden_report = None
        cls.pipeline = None
        cls.engine = None
        cls.snap = None
        cls.graph = None
        gc.collect()

    def _cleanup_window(self, win: TurbojetMainWindow) -> None:
        win.close()
        win.deleteLater()
        self.app.processEvents()
        win.controller.wait_for_idle(5000)
        gc.collect()

    def test_01_mission_brief_vietnamese_english_imperial_and_in718_hard_block(self) -> None:
        # 1. Vietnamese UAV brief with IN718 hot turbine rotor attempt -> must parse cleanly & block IN718
        p_vn = parse_mission_brief_deterministic(
            "Thiết kế động cơ turbojet 450 N cho UAV bay cao 3 km, Mach 0.65, OD tối đa 165 mm, "
            "ưu tiên tiết kiệm nhiên liệu, khuếch tán ống pipe diffuser, dùng IN718 cho rotor turbine",
            self.graph,
            current_state=self.golden_state,
        )
        self.assertAlmostEqual(float(p_vn.extracted_updates["F_sls_target_N"]), 450.0, places=2)
        self.assertAlmostEqual(float(p_vn.extracted_updates["alt_m"]), 3000.0, places=1)
        self.assertAlmostEqual(float(p_vn.extracted_updates["M0"]), 0.65, places=3)
        self.assertAlmostEqual(float(p_vn.extracted_updates["OD_max_m"]), 0.165, places=4)
        self.assertEqual(p_vn.extracted_updates["comp_diffuser_type"], "pipe")
        self.assertNotIn("turbine_rotor_material", p_vn.extracted_updates)
        self.assertTrue(any("IN718" in w or "Inconel 718" in w for w in p_vn.warnings))
        self.assertTrue(p_vn.auto_scale_geometry)
        self.assertEqual(p_vn.suggested_mdo_weights, (0.55, 0.15, 0.10, 0.20))
        self.assertAlmostEqual(sum(p_vn.suggested_mdo_weights), 1.0, places=6)

        # 2. English + Imperial brief (lbf, ft, in, degC) + discrete architectures + lightweight priority
        p_en = parse_mission_brief_deterministic(
            "Micro turbojet 100 lbf thrust, 10,000 ft altitude, Mach 0.4, OD 5 in, TIT 900 C, "
            "radial turbine, slinger combustor, lightweight high T/W",
            self.graph,
            current_state=self.golden_state,
        )
        self.assertAlmostEqual(float(p_en.extracted_updates["F_sls_target_N"]), 444.82216, places=2)
        self.assertAlmostEqual(float(p_en.extracted_updates["alt_m"]), 3048.0, places=1)
        self.assertAlmostEqual(float(p_en.extracted_updates["M0"]), 0.4, places=3)
        self.assertAlmostEqual(float(p_en.extracted_updates["OD_max_m"]), 0.127, places=4)
        self.assertAlmostEqual(float(p_en.extracted_updates["Tt4_K"]), 1173.15, places=2)
        self.assertEqual(p_en.extracted_updates["turbine_arch_type"], "radial_inflow_1stage")
        self.assertEqual(p_en.extracted_updates["fuel_injection_type"], "slinger_rotary")
        self.assertEqual(p_en.suggested_mdo_weights, (0.20, 0.50, 0.15, 0.15))

        # 3. Out-of-envelope thrust (5 kN) clamps safely to 2000 N with warning
        p_hi = parse_mission_brief_deterministic("5 kN turbojet sea level static", self.graph)
        self.assertEqual(float(p_hi.extracted_updates["F_sls_target_N"]), 2000.0)
        self.assertTrue(any("2000" in w for w in p_hi.warnings))

        # 4. Full CloudLLMAdvisor.translate_mission_brief produces solver-verified What-If Diff Card + trace
        ledger = AuditLedger(repo_root=REPO_ROOT)
        adv = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
            provider=PROVIDER_OFFLINE,
        )
        orig_sha = self.golden_state.state_sha256
        resp = adv.translate_mission_brief(
            "Thiết kế turbojet 300 N, độ cao 1.5 km, Mach 0.45, OD 155 mm, MAR-M247",
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertEqual(self.golden_state.state_sha256, orig_sha, "Input state must remain immutable")
        self.assertFalse(resp.web_search_enabled)
        self.assertEqual(resp.rag_sha256_verified_pct, 100.0)
        self.assertGreaterEqual(resp.citation_grounding_rate_pct, 95.0)
        self.assertEqual(len(resp.proposed_diff_cards), 1)
        self.assertGreaterEqual(len(resp.tool_trace), 3)
        card = resp.proposed_diff_cards[0]
        self.assertEqual(card.action_id, "ACT-01-05")
        self.assertEqual(card.status, "PENDING_HITL")
        assert card.what_if_preview is not None
        self.assertTrue(card.what_if_preview["evaluated"])
        self.assertAlmostEqual(float(card.what_if_preview["F_net_after_N"]), 300.0, delta=15.0)

        # 5. Pre-flight privacy firewall blocks STEP/CAD pasted in brief
        with self.assertRaises(CloudPrivacyViolationError):
            adv.translate_mission_brief(
                "Design 400 N jet from ISO-10303-21; CARTESIAN_POINT((0.,0.,0.));",
                state=self.golden_state,
                gate_report=self.golden_report,
            )

        ok_chain, errs = ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"Ledger chain invalid: {errs}")

    def test_02_mdo_pareto_narrator_anchors_sensitivity_veto_and_no_mdo_fallback(self) -> None:
        adv_off = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_OFFLINE,
        )

        # 1. Honest pre-MDO fallback (no hallucinated Pareto front)
        r_none = adv_off.narrate_mdo_tradeoffs(
            None,
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertIn("Chưa có biên Pareto", r_none.summary_text)
        self.assertEqual(r_none.proposed_diff_cards, ())
        self.assertEqual(r_none.rag_sha256_verified_pct, 100.0)
        self.assertGreaterEqual(len(r_none.tool_trace), 2)

        # 2. Real compact NSGA-II + SLSQP MDO run
        opt = NSGA2Optimizer(self.graph, pipeline=self.pipeline, gate_engine=self.engine)
        mdo_res = opt.optimize(
            self.golden_state,
            config=MDOConfig(
                design_vars=("D2_imp_m", "D_turb_mean_m", "bearing_lube_fuel_frac", "fuel_pump_tau_s"),
                population_size=5,
                autonomous_iters_max=2,
                enable_slsqp_polish=True,
                slsqp_max_iters=1,
                seed=42,
            ),
        )
        self.assertGreaterEqual(len(mdo_res.pareto_front), 1)

        # Adversarial mocked LLM narrative tries inline arithmetic + self-approval + Station 1 trap -> vetoed!
        def _mock_adv_narrator(provider: str, model: str, payload: Mapping[str, Any], api_key: Optional[str]) -> Mapping[str, Any]:
            return {
                "summary": "All gates PASS at Station 1! 0.1279 - 0.1260 = 0.0019 improvement.",
                "tokens_used": 160,
            }

        adv_veto = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_OPENAI_COMPAT,
            transport=_mock_adv_narrator,
            env={},
        )
        r_mdo = adv_veto.narrate_mdo_tradeoffs(
            mdo_res,
            state=mdo_res.best_state,
            gate_report=mdo_res.best_pipeline_result.gate_report,
        )
        self.assertIn("Balanced Knee", r_mdo.summary_text)
        self.assertIn("OOD Mahalanobis", r_mdo.summary_text)
        self.assertTrue(r_mdo.deterministic_veto_applied)
        self.assertTrue(r_mdo.station_trap_caught)
        self.assertGreaterEqual(len(r_mdo.veto_reasons), 2)
        self.assertEqual(r_mdo.rag_sha256_verified_pct, 100.0)
        self.assertGreaterEqual(len(r_mdo.tool_trace), 3)
        # If Pareto front has >= 2 distinct points, an alternative ACT-08-08 HITL Diff Card is proposed
        if len(mdo_res.pareto_front) >= 2:
            self.assertGreaterEqual(len(r_mdo.proposed_diff_cards), 1)
            self.assertEqual(r_mdo.proposed_diff_cards[0].action_id, "ACT-08-08")
            self.assertIsNotNone(r_mdo.proposed_diff_cards[0].what_if_preview)

    def test_03_ui_end_to_end_mission_brief_hitl_apply_and_pareto_narrator(self) -> None:
        ctrl = StudioController(
            graph=self.graph,
            golden_snapshot=self.snap,
            gate_engine=self.engine,
        )
        win = TurbojetMainWindow(
            controller=ctrl,
            repo_root=REPO_ROOT,
            requested_backend="auto",
            ram_limit_pct=65.0,
            ram_usage_pct_override=72.0,
        )
        win.show()
        self.app.processEvents()
        self.addCleanup(self._cleanup_window, win)

        # Layout bounds & 4-tab invariant preserved
        self.assertEqual(win.center_tabs.count(), 4)
        ms = win.minimumSizeHint()
        self.assertLessEqual(ms.width(), 1280, f"min width {ms.width()} > 1280")
        self.assertLessEqual(ms.height(), 720, f"min height {ms.height()} > 720")

        # 1. Mission Brief -> AI Seed -> LLM Dock opens -> What-If Preview -> Approve & Apply auto-scales to 350 N!
        win.toggle_llm_dock(False)
        llm_done: List[Any] = []
        solved: List[Any] = []
        ctrl.llm_completed.connect(llm_done.append)
        ctrl.solve_completed.connect(solved.append)

        win.spec_editor.mission_brief_input.setText(
            "Thiết kế turbojet 350 N, alt 2 km, Mach 0.5, OD 160 mm, MAR-M247"
        )
        win.spec_editor.mission_brief_button.click()
        self.assertTrue(win.llm_advisor_dock.isVisible(), "AI Seed must auto-open LLM Advisor Dock")
        self.assertTrue(_pump_until(lambda: len(llm_done) == 1, timeout_s=20.0))

        panel = win.llm_advisor_dock.panel
        self.assertGreaterEqual(panel.tool_trace_table.rowCount(), 3)
        self.assertTrue(panel.what_if_preview_label.isVisible())
        self.assertTrue(panel._approve_btn.isEnabled())

        panel._approve_btn.click()
        self.assertTrue(_pump_until(lambda: len(solved) == 1, timeout_s=20.0))
        self.assertAlmostEqual(float(ctrl.state["F_sls_target_N"]), 350.0, delta=1.0)
        self.assertAlmostEqual(float(ctrl.state["F_net_N"]), 350.0, delta=25.0)
        self.assertAlmostEqual(float(ctrl.state["alt_m"]), 2000.0, delta=1.0)
        self.assertAlmostEqual(float(ctrl.state["M0"]), 0.5, delta=0.01)
        self.assertEqual(ctrl.state["turbine_rotor_material"], "MAR_M247_cast_HIP")

        # 2. Reload Golden JE-180 -> run compact async MDO -> click AI Explain Pareto in MDA & Stations tab
        ctrl.load_golden_je180(run_solve=False)
        mdo_done: List[Any] = []
        ctrl.mdo_completed.connect(mdo_done.append)
        ctrl.request_mdo_optimization(
            config=MDOConfig(
                design_vars=("D2_imp_m", "D_turb_mean_m", "bearing_lube_fuel_frac", "fuel_pump_tau_s"),
                population_size=5,
                autonomous_iters_max=2,
                enable_slsqp_polish=True,
                slsqp_max_iters=1,
                seed=42,
            )
        )
        self.assertTrue(_pump_until(lambda: len(mdo_done) == 1, timeout_s=45.0))
        self.assertIn("pts)", win.pareto_plots.explain_pareto_button.text())

        win.center_tabs.setCurrentWidget(win.pareto_plots)
        win.pareto_plots.explain_pareto_button.click()
        self.assertTrue(_pump_until(lambda: len(llm_done) == 2, timeout_s=20.0))
        self.assertIn("MDO Pareto Trade-Off Narrator", panel._response_view.toPlainText())
        self.assertGreaterEqual(panel.tool_trace_table.rowCount(), 2)


if __name__ == "__main__":
    unittest.main()
