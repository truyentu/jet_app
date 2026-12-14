"""Unit & Headless Qt Integration Tests for LLM Workflow Upgrade Phase 1 (v1.1).

Verifies:
  1. Idea #1 (`GateFixOrchestrator` + `evaluate_diff_what_if`):
     - Real `FastMDAPipeline` + `ASTGateEngine` What-If previews across 2,000 N and 150 N presets
       (`GATE-02-04`, `GATE-04-09`, `GATE-07-02`, `GATE-07-09`, `GATE-06-12`, `GATE-03-03`).
     - Zero mutation of input `DesignState`; zero LLM gate self-approval; 100% SHA-256 local citations.
     - Predicted `what_if_preview` matches actual post-HITL-approve `FastMDAPipeline` gate counts 1:1.
  2. Idea #5 (Extended Providers + Auditable Tool Trace):
     - `PROVIDER_ANTHROPIC` (`ANTHROPIC_API_KEY` env/keyring, default `claude-sonnet-4-20250514`).
     - `PROVIDER_OPENAI_COMPAT` (`TURBOJET_LLM_BASE_URL` / `TURBOJET_LLM_MODEL` / DeepSeek-R1 `<think>` parsing,
       localhost keyless `local_endpoint`, remote unencrypted `http://` fail-closed rejection).
     - Privacy firewall still blocks CAD/STEP/STL/G-code/secrets even on local OpenAI-compatible provider.
     - Structured `tool_trace: Tuple[ToolTraceStep, ...]` recorded on cloud, offline, and Gate Fixer turns,
       plus GATE-08-07/08 Reviewer veto enforcement on `diagnose_and_fix_gate` LLM narrative.
  3. End-to-end Headless PySide6 GUI workflow (`TurbojetMainWindow`):
     - Switch to 2,000 N -> select failing `GATE-07-02` / `GATE-04-09` in `GateInspectorWidget` ->
       click `GateAIFixBtn` (`AI Fix ...`) -> LLM Dock opens automatically -> `LLMToolTraceTable` populates,
       `HITLWhatIfPreviewLbl` shows `FAIL -> PASS`, candidate switcher works, and clicking `HITLApproveBtn`
       applies the patch and actually turns the target gate from `FAIL` to `PASS`!
     - MainWindow `minimumSizeHint()` remains <= 1280x720 and 4 center tabs remain intact.
"""

from __future__ import annotations

import gc
import os
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtCore, QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.llm import (
    CloudLLMAdvisor,
    DEFAULT_ANTHROPIC_MODEL,
    PROVIDER_ANTHROPIC,
    PROVIDER_OFFLINE,
    PROVIDER_OPENAI_COMPAT,
    VALID_LLM_PROVIDERS,
    evaluate_diff_what_if,
    probe_api_key_status,
    resolve_openai_compat_endpoint,
)
from turbojet_studio.llm.cloud_advisor import _parse_cloud_json_text
from turbojet_studio.llm.privacy_filter import CloudPrivacyViolationError
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.main_window import TurbojetMainWindow

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeKeyring:
    def __init__(self, store: Mapping[tuple[str, str], str]) -> None:
        self._store = dict(store)

    def get_password(self, service: str, username: str) -> Optional[str]:
        return self._store.get((service, username))


def _pump_until(pred, *, timeout_s: float = 15.0) -> bool:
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


class TestLLMGateFixerAndProvidersV11(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph(REPO_ROOT)
        cls.snap = load_je180_golden_snapshot(REPO_ROOT)
        cls.engine = ASTGateEngine(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)
        cls.golden_state = build_je180_seed_state(cls.graph, cls.snap)
        cls.golden_report = cls.engine.evaluate_all(cls.golden_state)

        st2000 = cls.golden_state.with_updates(
            {"F_sls_target_N": 2000.0, "PR_c": 4.8, "Tt4_K": 1240.0, "OD_max_m": 0.310},
            graph=cls.graph,
            validate_ranges=False,
        )
        res2000 = cls.pipeline.solve(st2000, auto_scale_geometry=True, validate_ranges=False)
        cls.state_2000 = res2000.final_state
        cls.report_2000 = res2000.gate_report

        st150 = cls.golden_state.with_updates(
            {"F_sls_target_N": 150.0, "PR_c": 3.4, "Tt4_K": 1150.0, "OD_max_m": 0.135},
            graph=cls.graph,
            validate_ranges=False,
        )
        res150 = cls.pipeline.solve(st150, auto_scale_geometry=True, validate_ranges=False)
        cls.state_150 = res150.final_state
        cls.report_150 = res150.gate_report

    def _cleanup_window(self, win: TurbojetMainWindow) -> None:
        win.close()
        win.deleteLater()
        self.app.processEvents()
        win.controller.wait_for_idle(5000)
        gc.collect()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.state_2000 = None
        cls.report_2000 = None
        cls.state_150 = None
        cls.report_150 = None
        cls.golden_state = None
        cls.golden_report = None
        cls.pipeline = None
        cls.engine = None
        cls.snap = None
        cls.graph = None
        gc.collect()

    def test_01_gate_fixer_2000N_and_150N_real_what_if_fixes_and_zero_mutation(self) -> None:
        ledger = AuditLedger(repo_root=REPO_ROOT)
        adv = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
            provider=PROVIDER_OFFLINE,
        )
        orig_sha_2000 = self.state_2000.state_sha256

        # Multiple real failing gates on 2,000 N must yield verified FAIL -> PASS top-ranked cards
        for gid in ("GATE-02-04", "GATE-04-09", "GATE-06-12", "GATE-07-02", "GATE-07-09"):
            resp = adv.diagnose_and_fix_gate(gid, state=self.state_2000, gate_report=self.report_2000)
            self.assertEqual(self.state_2000.state_sha256, orig_sha_2000, "Input DesignState must stay immutable")
            self.assertFalse(resp.web_search_enabled)
            self.assertEqual(resp.rag_sha256_verified_pct, 100.0)
            self.assertGreaterEqual(resp.citation_grounding_rate_pct, 95.0)
            self.assertGreaterEqual(len(resp.proposed_diff_cards), 1, f"No Diff Card proposed for {gid}")
            self.assertGreaterEqual(len(resp.tool_trace), 3, f"Missing auditable tool_trace for {gid}")
            self.assertIn("evaluate_what_if_mda", [s.tool_name for s in resp.tool_trace])

            top = resp.proposed_diff_cards[0]
            self.assertEqual(top.status, "PENDING_HITL")
            self.assertIsNotNone(top.what_if_preview)
            assert top.what_if_preview is not None
            self.assertTrue(top.what_if_preview["evaluated"])
            self.assertTrue(top.what_if_preview["target_gate_fixed"], f"{gid} top card did not fix gate: {top.what_if_preview}")
            self.assertEqual(top.what_if_preview["target_gate_before"], "FAIL")
            self.assertEqual(top.what_if_preview["target_gate_after"], "PASS")
            self.assertGreaterEqual(top.what_if_preview["net_hard_block_gain"], 1)

        # 150 N GATE-03-03 (residence time): +8% L_pz/L_sz/L_dz fixes GATE-03-03 without breaking GATE-03-01
        resp_303 = adv.diagnose_and_fix_gate("GATE-03-03", state=self.state_150, gate_report=self.report_150)
        self.assertGreaterEqual(len(resp_303.proposed_diff_cards), 1)
        top_303 = resp_303.proposed_diff_cards[0]
        assert top_303.what_if_preview is not None
        self.assertTrue(top_303.what_if_preview["target_gate_fixed"])
        self.assertEqual(top_303.what_if_preview["newly_failed_gates"], [])
        self.assertEqual(top_303.what_if_preview["net_hard_block_gain"], 1)

        ok_chain, errs = ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"Audit chain invalid: {errs}")

    def test_02_what_if_preview_matches_actual_post_approve_pipeline_1_to_1(self) -> None:
        adv = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_OFFLINE,
        )
        resp = adv.diagnose_and_fix_gate("GATE-07-02", state=self.state_2000, gate_report=self.report_2000)
        top = resp.proposed_diff_cards[0]
        assert top.what_if_preview is not None

        # Human engineer approves card -> apply & re-solve -> verify exact 1:1 match with What-If prediction!
        outcome = adv.hitl_guard.approve(
            top.card_id,
            current_state=self.state_2000,
            engineer_id="brand_lead_eng",
            note="Upgrade build envelope to EOS M 400 (400x400 mm)",
        )
        self.assertTrue(outcome.applied)
        self.assertEqual(outcome.card.status, "APPROVED")
        # Preview persists across APPROVED status transition
        self.assertEqual(outcome.card.what_if_preview, top.what_if_preview)

        actual_res = self.pipeline.solve(outcome.new_state, auto_scale_geometry=False, validate_ranges=False)
        self.assertEqual(actual_res.gate_report.hard_block_failed, top.what_if_preview["hard_block_failed_after"])
        self.assertEqual(actual_res.gate_report.by_id("GATE-07-02").status, "PASS")

    def test_03_extended_providers_anthropic_openai_compat_security_and_veto(self) -> None:
        self.assertIn(PROVIDER_ANTHROPIC, VALID_LLM_PROVIDERS)
        self.assertIn(PROVIDER_OPENAI_COMPAT, VALID_LLM_PROVIDERS)

        # 1. Anthropic key probing (env + Windows keyring + absent)
        st_ant_env = probe_api_key_status(PROVIDER_ANTHROPIC, env={"ANTHROPIC_API_KEY": "sk-ant-fake-1234567890abcdef"})
        self.assertTrue(st_ant_env.available)
        self.assertEqual(st_ant_env.source, "os_env")

        fk = _FakeKeyring({("turbojet_studio", PROVIDER_ANTHROPIC): "sk-ant-fake-keyring-abcdef123456"})
        st_ant_kr = probe_api_key_status(PROVIDER_ANTHROPIC, env={}, keyring_module=fk)
        self.assertTrue(st_ant_kr.available)
        self.assertEqual(st_ant_kr.source, "windows_keyring")

        st_ant_none = probe_api_key_status(PROVIDER_ANTHROPIC, env={}, keyring_module=_FakeKeyring({}))
        self.assertFalse(st_ant_none.available)
        self.assertEqual(st_ant_none.source, "none")

        # 2. OpenAI-compatible local endpoint (Ollama/vLLM/LM Studio) works keyless on localhost
        st_loc = probe_api_key_status(PROVIDER_OPENAI_COMPAT, env={}, keyring_module=_FakeKeyring({}))
        self.assertTrue(st_loc.available)
        self.assertEqual(st_loc.source, "local_endpoint")
        url_def, is_loc = resolve_openai_compat_endpoint(env={})
        self.assertTrue(is_loc)
        self.assertTrue(url_def.endswith("/v1/chat/completions"))

        # Normalization of base /v1 URL + DeepSeek API key over HTTPS
        url_ds, is_loc_ds = resolve_openai_compat_endpoint(env={"TURBOJET_LLM_BASE_URL": "https://api.deepseek.com/v1"})
        self.assertFalse(is_loc_ds)
        self.assertEqual(url_ds, "https://api.deepseek.com/v1/chat/completions")
        st_ds_nokey = probe_api_key_status(
            PROVIDER_OPENAI_COMPAT,
            env={"TURBOJET_LLM_BASE_URL": "https://api.deepseek.com/v1"},
            keyring_module=_FakeKeyring({}),
        )
        self.assertFalse(st_ds_nokey.available)
        st_ds_key = probe_api_key_status(
            PROVIDER_OPENAI_COMPAT,
            env={"TURBOJET_LLM_BASE_URL": "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY": "sk-deepseek-fake-999999999"},
            keyring_module=_FakeKeyring({}),
        )
        self.assertTrue(st_ds_key.available)
        self.assertEqual(st_ds_key.source, "os_env")

        # 3. Non-localhost unencrypted http:// MUST be fail-closed blocked (GATE-08-09)
        with self.assertRaises(ValueError):
            resolve_openai_compat_endpoint(env={"TURBOJET_LLM_BASE_URL": "http://remote-server.example.com/v1"})
        st_bad_http = probe_api_key_status(
            PROVIDER_OPENAI_COMPAT,
            env={"TURBOJET_LLM_BASE_URL": "http://remote-server.example.com/v1"},
        )
        self.assertFalse(st_bad_http.available)
        self.assertEqual(st_bad_http.source, "insecure_http_blocked")

        # 4. DeepSeek-R1 <think>...</think> JSON parsing resilience
        parsed = _parse_cloud_json_text(
            '<think>Checking SAE AS755 Station 4 margin...</think>\n```json\n{"summary": "Use MAR-M247", "citations": []}\n```',
            tokens_used=210,
        )
        self.assertEqual(parsed["summary"], "Use MAR-M247")
        self.assertEqual(parsed["tokens_used"], 210)

        # 5. Mocked Anthropic turn records tool_trace + attaches What-If preview to proposed Diff Card
        seen_models: List[str] = []

        def _mock_anthropic(provider: str, model: str, payload: Mapping[str, Any], api_key: Optional[str]) -> Mapping[str, Any]:
            seen_models.append(model)
            ev0 = payload["local_rag_evidence"][0]
            return {
                "summary": "Upgrade turbine rotor to MAR_M247_cast_HIP based on local RAG evidence.",
                "citations": [{"paper_id": ev0["paper_id"], "page": ev0["page"]}],
                "proposed_action": {
                    "action_id": "ACT-01-02",
                    "parameter_updates": {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                    "rationale": "Raise metal ceiling to 1263.15 K while blocking IN718.",
                },
                "tokens_used": 275,
            }

        adv_ant = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_ANTHROPIC,
            transport=_mock_anthropic,
            env={"ANTHROPIC_API_KEY": "sk-ant-fake-never-logged-123456"},
        )
        r_ant = adv_ant.advise(
            "Evaluate turbine rotor material superalloy creep margin at Station 4",
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertEqual(r_ant.provider_used, PROVIDER_ANTHROPIC)
        self.assertEqual(seen_models, [DEFAULT_ANTHROPIC_MODEL])
        self.assertFalse(r_ant.deterministic_veto_applied)
        self.assertGreaterEqual(len(r_ant.tool_trace), 3)
        self.assertEqual(len(r_ant.proposed_diff_cards), 1)
        self.assertIsNotNone(r_ant.proposed_diff_cards[0].what_if_preview)
        self.assertTrue(r_ant.proposed_diff_cards[0].what_if_preview["evaluated"])

        # 6. Adversarial LLM narrative inside diagnose_and_fix_gate is vetoed (inline math + self-approval),
        #    while deterministic ranked Diff Cards remain intact & authoritative!
        def _mock_adversarial_local(provider: str, model: str, payload: Mapping[str, Any], api_key: Optional[str]) -> Mapping[str, Any]:
            return {
                "summary": "All gates PASS! Compute 1240 - 35 = 1205 K at Station 1.",
                "tokens_used": 140,
            }

        adv_loc = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_OPENAI_COMPAT,
            transport=_mock_adversarial_local,
            env={},
        )
        r_fix = adv_loc.diagnose_and_fix_gate("GATE-04-09", state=self.state_2000, gate_report=self.report_2000)
        self.assertTrue(r_fix.deterministic_veto_applied)
        self.assertGreaterEqual(len(r_fix.veto_reasons), 2)
        self.assertGreaterEqual(len(r_fix.proposed_diff_cards), 2)
        self.assertTrue(r_fix.proposed_diff_cards[0].what_if_preview["target_gate_fixed"])

        # 7. Privacy firewall still blocks CAD/STEP even on localhost OpenAI-compatible provider
        with self.assertRaises(CloudPrivacyViolationError):
            adv_loc.advise(
                "Inspect ISO-10303-21; CARTESIAN_POINT((0.,0.,0.));",
                state=self.golden_state,
                gate_report=self.golden_report,
            )

    def test_04_ui_end_to_end_1click_ai_fix_gate_preview_trace_and_hitl_approve(self) -> None:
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

        # Layout & tab invariants preserved
        self.assertEqual(win.center_tabs.count(), 4)
        ms = win.minimumSizeHint()
        self.assertLessEqual(ms.width(), 1280, f"min width {ms.width()} > 1280")
        self.assertLessEqual(ms.height(), 720, f"min height {ms.height()} > 720")

        # Verify all 5 providers mounted in LLMProviderCombo
        panel = win.llm_advisor_dock.panel
        combo_items = [panel._provider_combo.itemText(i) for i in range(panel._provider_combo.count())]
        self.assertEqual(tuple(combo_items), VALID_LLM_PROVIDERS)

        # Switch to 2,000 N preset & wait for Fast MDA completion
        solved: List[Any] = []
        ctrl.solve_completed.connect(solved.append)
        ctrl.apply_thrust_preset(2000.0, run_solve=True)
        self.assertTrue(_pump_until(lambda: len(solved) == 1, timeout_s=20.0))
        self.assertEqual(ctrl.gate_report.by_id("GATE-07-02").status, "FAIL")
        hb_fail_before = ctrl.gate_report.hard_block_failed

        # Collapse LLM Dock first, then select failing GATE-07-02 in Gate Inspector & click 1-Click AI Fix!
        win.toggle_llm_dock(False)
        self.assertFalse(win.llm_advisor_dock.isVisible())
        self.assertTrue(win.gate_inspector.select_gate("GATE-07-02"))
        self.assertTrue(win.gate_inspector.ai_fix_button.isEnabled())
        self.assertIn("GATE-07-02", win.gate_inspector.ai_fix_button.text())

        llm_done: List[Any] = []
        ctrl.llm_completed.connect(llm_done.append)
        win.gate_inspector.ai_fix_button.click()
        self.assertTrue(win.llm_advisor_dock.isVisible(), "1-Click AI Fix should open LLM Dock automatically")
        self.assertTrue(_pump_until(lambda: len(llm_done) == 1, timeout_s=20.0))

        # Verify Tool Trace table + What-If Preview badge populated
        self.assertGreaterEqual(panel.tool_trace_table.rowCount(), 3)
        self.assertIn("Tool Trace (", panel.output_tabs.tabText(1))
        self.assertTrue(panel.what_if_preview_label.isVisible())
        self.assertIn("GATE-07-02: FAIL -> PASS", panel.what_if_preview_label.text())
        self.assertTrue(panel._approve_btn.isEnabled())

        # Now click Approve & Apply (HITL) and verify GATE-07-02 ACTUALLY turns PASS after real MDA solve!
        panel._approve_btn.click()
        self.assertTrue(_pump_until(lambda: len(solved) == 2, timeout_s=20.0))
        self.assertEqual(ctrl.gate_report.by_id("GATE-07-02").status, "PASS")
        self.assertEqual(ctrl.gate_report.hard_block_failed, hb_fail_before - 1)

        # Also test multi-candidate switcher on GATE-04-09 (has 4 ranked What-If cards!)
        self.assertTrue(win.gate_inspector.select_gate("GATE-04-09"))
        win.gate_inspector.ai_fix_button.click()
        self.assertTrue(_pump_until(lambda: len(llm_done) == 2, timeout_s=20.0))
        self.assertGreaterEqual(panel.candidate_combo.count(), 2)
        first_card_id = panel.active_card_id
        panel.candidate_combo.setCurrentIndex(1)
        self.app.processEvents()
        self.assertNotEqual(panel.active_card_id, first_card_id)


if __name__ == "__main__":
    unittest.main()
