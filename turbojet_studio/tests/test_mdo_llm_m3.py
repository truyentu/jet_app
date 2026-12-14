"""Milestone M3 Verification Suite: Numerical MDO, OOD/UQ, Local SQLite RAG, Privacy, MCP, Cloud LLM & HITL UI.

Tests offline deterministically (using injectable mock transports for Gemini/OpenAI — zero real
API keys, zero network calls) and strictly verifies 100% read-only preservation of `JE-180`,
`papers/`, and `docs/software_specs/`.
"""

from __future__ import annotations

import gc
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtCore, QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.llm.cloud_advisor import (
    CloudLLMAdvisor,
    PROVIDER_GEMINI,
    PROVIDER_OFFLINE,
    PROVIDER_OPENAI,
    probe_api_key_status,
)
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    EXPECTED_TOTAL_DISCRETE_ACTIONS,
    HITLDiffGuard,
    HITLPolicyViolationError,
    HITLSelfApprovalError,
    HITLStaleStateError,
)
from turbojet_studio.llm.local_rag_sqlite import LocalRAGPolicyError, LocalSQLiteRAG
from turbojet_studio.llm.mcp_tools import (
    MCPToolPolicyError,
    MCPToolRegistry,
    MCPToolSchemaError,
    SAE_AS755_STATIONS,
    detect_non_sae_station_trap,
)
from turbojet_studio.llm.privacy_filter import (
    CloudPrivacyViolationError,
    assert_payload_safe_for_cloud,
    build_safe_state_summary,
    inspect_outbound_payload,
)
from turbojet_studio.mdo.nsga2_optimizer import (
    MDOConfig,
    NSGA2Optimizer,
    fast_non_dominated_sort,
)
from turbojet_studio.mdo.ood_mahalanobis import HARD_MAHALANOBIS_MAX, MahalanobisOODGuard
from turbojet_studio.mdo.slsqp_local import HARD_AUTONOMOUS_ITERS_MAX, SLSQPLocalOptimizer
from turbojet_studio.mdo.uq_conformal import HARD_CONFORMAL_MIN_COVERAGE_PCT, SplitConformalUQ
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    compute_protected_tree_manifest,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.main_window import TurbojetMainWindow


def _pump_until(predicate, timeout_s: float = 35.0, step_ms: int = 15) -> bool:
    app = QtWidgets.QApplication.instance()
    assert app is not None
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, step_ms)
        if predicate():
            return True
        time.sleep(step_ms / 1000.0)
    app.processEvents()
    return bool(predicate())


class _FakeKeyring:
    """In-memory mock of Windows `keyring` (strictly outside repo)."""

    def __init__(self, store: Mapping[tuple[str, str], str]) -> None:
        self._store = dict(store)

    def get_password(self, service: str, username: str) -> Optional[str]:
        return self._store.get((service, username))


class TestMilestoneM3MDOAndLLM(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot(cls.graph.repo_root)
        cls.engine = ASTGateEngine(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)
        cls.seed_state = build_je180_seed_state(cls.graph, cls.snap)
        cls.golden_res = cls.pipeline.solve(cls.seed_state, auto_scale_geometry=False)
        cls.golden_state = cls.golden_res.final_state
        cls.golden_report = cls.golden_res.gate_report
        cls.protected_before = compute_protected_tree_manifest(
            cls.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )

    def _cleanup_window(self, win: TurbojetMainWindow) -> None:
        win.close()
        win.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        gc.collect()

    # -----------------------------------------------------------------------
    # 1. OOD Mahalanobis (EQ-08-08) & Conformal UQ (EQ-08-09)
    # -----------------------------------------------------------------------
    def test_01_mahalanobis_ood_eq_08_08_and_hard_3_5_ceiling(self) -> None:
        # GATE-08-06 immutable ceiling: cannot relax threshold above 3.5
        with self.assertRaises(ValueError):
            MahalanobisOODGuard(threshold=3.51)
        with self.assertRaises(ValueError):
            MahalanobisOODGuard(threshold=0.0)
        with self.assertRaises(ValueError):
            MahalanobisOODGuard(threshold=float("nan"))

        rng = np.random.default_rng(123)
        # Mixed-unit synthetic engine space (D2 ~ 0.16 m, Tt4 ~ 1200 K, N ~ 64000 rpm)
        cov_raw = np.array(
            [
                [1.0e-4, 0.15, 25.0],
                [0.15, 625.0, 5.0e4],
                [25.0, 5.0e4, 9.0e6],
            ],
            dtype=np.float64,
        )
        mean_raw = np.array([0.158, 1200.0, 64274.0], dtype=np.float64)
        X_train = rng.multivariate_normal(mean_raw, cov_raw, size=200)

        guard = MahalanobisOODGuard(threshold=HARD_MAHALANOBIS_MAX, regularization=1e-10).fit(
            X_train, feature_names=("D2_imp_m", "Tt4_K", "N_des_rpm")
        )

        # Exact closed-form cross-check against numpy sample covariance
        mu_s = np.mean(X_train, axis=0)
        sig_s = np.cov(X_train, rowvar=False, ddof=1)
        sig_inv = np.linalg.inv(sig_s)

        q_in = mu_s + np.array([0.005, 10.0, 1200.0])
        exact_d = float(np.sqrt((q_in - mu_s) @ sig_inv @ (q_in - mu_s)))
        guard_d = guard.distance(q_in)
        self.assertAlmostEqual(guard_d, exact_d, delta=1e-4)

        chk_in = guard.evaluate(q_in)
        self.assertFalse(chk_in.is_ood)
        self.assertFalse(chk_in.fallback_to_physics)

        # Far OOD extrapolation point (d_M >> 3.5) -> hard fallback to physics
        q_out = mu_s + np.array([0.08, 250.0, -25000.0])
        chk_out = guard.evaluate(q_out)
        self.assertTrue(chk_out.is_ood)
        self.assertTrue(chk_out.fallback_to_physics)
        self.assertGreater(chk_out.distance, HARD_MAHALANOBIS_MAX)

        # Joint EQ-08-06 GP UQ check (<= 5.0% immutable ceiling)
        trust_ok = guard.evaluate_surrogate_trust(q_in, gp_rel_std_pct=3.2, require_gp_uq=True)
        self.assertTrue(trust_ok.trusted)
        self.assertFalse(trust_ok.fallback_to_physics)

        trust_gp_high = guard.evaluate_surrogate_trust(q_in, gp_rel_std_pct=5.4, require_gp_uq=True)
        self.assertFalse(trust_gp_high.trusted)
        self.assertTrue(trust_gp_high.fallback_to_physics)

        with self.assertRaises(ValueError):
            guard.evaluate_surrogate_trust(q_in, gp_rel_std_pct=3.0, gp_threshold_pct=5.5)

        # Non-finite input fails closed
        chk_nan = guard.evaluate([0.158, float("nan"), 64000.0])
        self.assertTrue(chk_nan.is_ood)
        self.assertTrue(chk_nan.fallback_to_physics)

        # Rank-deficient / constant-column robustness
        X_collinear = np.column_stack([X_train[:, 0], 2.0 * X_train[:, 0], np.full(len(X_train), 4.5)])
        g_col = MahalanobisOODGuard().fit(X_collinear)
        self.assertLess(g_col.distance([np.mean(X_train[:, 0]), 2.0 * np.mean(X_train[:, 0]), 4.5]), 0.1)
        # Deviating from constant feature triggers OOD cleanly
        self.assertTrue(g_col.evaluate([np.mean(X_train[:, 0]), 2.0 * np.mean(X_train[:, 0]), 5.0]).is_ood)

    def test_02_conformal_uq_eq_08_09_coverage_ge_90pct(self) -> None:
        # GATE-08-06 cannot relax coverage below 90%
        with self.assertRaises(ValueError):
            SplitConformalUQ(alpha=0.15)
        with self.assertRaises(ValueError):
            SplitConformalUQ(alpha=0.05, min_coverage_pct=85.0)

        rng = np.random.default_rng(77)
        x = rng.uniform(0.0, 10.0, size=400)
        y_true = 100.0 + 4.0 * x
        sigma_hat = 0.4 + 0.12 * x
        y_pred = y_true + rng.normal(0.0, sigma_hat)

        # Split calibration (200) / test (200) — locally normalized EQ-08-09
        uq = SplitConformalUQ(alpha=0.05, min_coverage_pct=HARD_CONFORMAL_MIN_COVERAGE_PCT)
        uq.calibrate(y_true[:200], y_pred[:200], sigma_pred=sigma_hat[:200])
        rep = uq.evaluate_coverage(y_true[200:], y_pred[200:], sigma_pred=sigma_hat[200:])

        self.assertTrue(uq.normalized_by_sigma)
        self.assertGreaterEqual(rep.empirical_coverage_pct, 90.0)
        self.assertLessEqual(rep.cv_nrmse_pct, 10.0)
        self.assertTrue(rep.passes_conformal_gate)
        self.assertTrue(rep.passes_nrmse_gate)
        self.assertTrue(rep.passes_gate_08_06)

        iv = uq.predict_interval(120.0, sigma_pred=1.0)
        self.assertAlmostEqual(iv.upper - iv.lower, 2.0 * iv.half_width, places=9)

        # Bad shifted test set fails coverage and NRMSE gate cleanly
        bad_rep = uq.evaluate_coverage(y_true[200:] + 18.0, y_pred[200:], sigma_pred=sigma_hat[200:])
        self.assertFalse(bad_rep.passes_conformal_gate)
        self.assertFalse(bad_rep.passes_gate_08_06)

        # Underpowered calibration set rejected cleanly
        with self.assertRaises(ValueError):
            SplitConformalUQ(alpha=0.05).calibrate([1.0, 2.0, 3.0], [1.0, 2.0, 3.0])

    # -----------------------------------------------------------------------
    # 2. Numerical MDO: NSGA-II (EQ-08-02) + SLSQP + GATE-08-05 <= 15 cap
    # -----------------------------------------------------------------------
    def test_03_mdo_gate_08_05_caps_role_guards_and_feasibility_first_sort(self) -> None:
        # GATE-08-05 cap > 15 must raise ValueError
        with self.assertRaises(ValueError):
            MDOConfig(autonomous_iters_max=HARD_AUTONOMOUS_ITERS_MAX + 1).validate(self.graph)
        with self.assertRaises(ValueError):
            MDOConfig(autonomous_iters_max=0).validate(self.graph)
        # Unnormalized weights must raise ValueError
        with self.assertRaises(ValueError):
            MDOConfig(weights=(0.5, 0.5, 0.2, 0.2)).validate(self.graph)
        # Safety locks & fixed_requirement cannot be optimized
        with self.assertRaises(ValueError):
            MDOConfig(design_vars=("in718_rotor_allowed",)).validate(self.graph)
        with self.assertRaises(ValueError):
            MDOConfig(design_vars=("surrogate_ood_mahalanobis_max",)).validate(self.graph)
        with self.assertRaises(ValueError):
            MDOConfig(design_vars=("F_sls_target_N",)).validate(self.graph)

        # Deb's Feasibility-First dominance: feasible (CV=0) MUST dominate better-objective infeasible (CV>0)
        objs = [
            (0.100, 10.0, 30.0, -1.0),  # idx 0: best raw objs, BUT infeasible (CV=2)
            (0.110, 11.0, 35.0, -0.9),  # idx 1: infeasible (CV=1)
            (0.128, 13.3, 40.0, -0.8),  # idx 2: feasible (CV=0)
            (0.126, 13.5, 40.0, -0.8),  # idx 3: feasible (CV=0), non-dominated trade-off vs idx 2
        ]
        cvs = [2.0, 1.0, 0.0, 0.0]
        fronts = fast_non_dominated_sort(objs, cvs)
        self.assertEqual(set(fronts[0]), {2, 3})
        self.assertEqual(fronts[1], [1])
        self.assertEqual(fronts[2], [0])

    def test_04_nsga2_plus_slsqp_converges_on_feasible_domain_and_respects_15_cap(self) -> None:
        ledger = AuditLedger(repo_root=self.graph.repo_root)
        opt = NSGA2Optimizer(
            self.graph,
            pipeline=self.pipeline,
            gate_engine=self.engine,
            audit_ledger=ledger,
        )
        cfg = MDOConfig(
            design_vars=("D2_imp_m", "D_turb_mean_m", "bearing_lube_fuel_frac", "fuel_pump_tau_s"),
            population_size=5,
            autonomous_iters_max=3,
            enable_slsqp_polish=True,
            slsqp_max_iters=1,
            seed=42,
        )
        res = opt.optimize(self.golden_state, config=cfg)

        self.assertIn(res.backend_used, ("pymoo_nsga2", "numpy_nsga2_fallback"))
        self.assertGreaterEqual(len(res.pareto_front), 1)
        self.assertGreaterEqual(res.feasible_count, 1)
        # EQ-08-02 strict feasibility-first invariant: ZERO infeasible members inside pareto_front
        for cand in res.pareto_front:
            self.assertTrue(cand.feasible)
            self.assertEqual(cand.hard_block_failed, 0)
            self.assertGreater(cand.utility_score, 0.0)

        # Winning design improves or preserves feasible composite utility and passes 102/102 HARD_BLOCK gates
        self.assertGreaterEqual(res.best_utility, res.initial_utility)
        self.assertGreater(res.best_utility, 0.7486, "NSGA-II + SLSQP should discover higher-utility feasible design")
        self.assertEqual(res.best_pipeline_result.gate_report.hard_block_failed, 0)
        self.assertEqual(res.best_pipeline_result.gate_report.hard_block_passed, 102)
        self.assertTrue(res.best_pipeline_result.gate_report.by_id("GATE-08-05").passed)

        # GATE-08-05 cap enforcement
        self.assertLessEqual(res.autonomous_iters_used, cfg.autonomous_iters_max)
        self.assertLessEqual(res.autonomous_iters_max, HARD_AUTONOMOUS_ITERS_MAX)
        self.assertLessEqual(int(res.best_state["mdo_local_autonomous_iters_used"]), cfg.autonomous_iters_max)

        # OOD guard automatically fitted on evaluated cloud (d_M <= 3.5 ceiling)
        self.assertIsNotNone(res.ood_guard)
        assert res.ood_guard is not None
        self.assertTrue(res.ood_guard.is_fitted)
        self.assertEqual(res.ood_guard.threshold, HARD_MAHALANOBIS_MAX)

        ok_chain, errs = ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"MDO audit chain invalid: {errs}")

    def test_05_slsqp_local_refiner_improves_feasible_utility_and_enforces_cap(self) -> None:
        refiner = SLSQPLocalOptimizer(self.graph, pipeline=self.pipeline, gate_engine=self.engine)
        with self.assertRaises(ValueError):
            refiner.refine(self.golden_state, max_iters=16)

        res = refiner.refine(
            self.golden_state,
            design_vars=("D_turb_mean_m", "bearing_lube_fuel_frac", "fuel_pump_tau_s"),
            max_iters=2,
        )
        self.assertIn(res.backend_used, ("scipy_slsqp", "numpy_projected_slsqp_fallback"))
        self.assertEqual(res.best_hard_failed, 0)
        self.assertGreater(res.best_utility, res.initial_utility)
        self.assertLessEqual(res.iterations_used, 2)
        self.assertTrue(res.best_pipeline_result.gate_report.by_id("GATE-08-05").passed)

    # -----------------------------------------------------------------------
    # 3. Local SQLite RAG (GATE-08-08), Privacy Filter (GATE-08-09) & MCP Tools (GATE-08-07)
    # -----------------------------------------------------------------------
    def test_06_local_rag_sqlite_sha256_100pct_zero_web_blocks_032_099_072_and_tamper(self) -> None:
        rag = LocalSQLiteRAG(repo_root=self.graph.repo_root)
        self.assertTrue(rag.local_only)
        self.assertFalse(rag.web_search_enabled)

        # 100% SHA-256 parity across all 118 papers against bang-chung.md
        integrity = rag.verify_corpus_sha256(check_pdfs_on_disk=False, use_cache=False)
        self.assertTrue(integrity.integrity_ok)
        self.assertEqual(integrity.total_indexed_papers, 118)
        self.assertEqual(integrity.matched_count, 118)
        self.assertEqual(integrity.sha256_verified_pct, 100.0)

        # Open-web search is permanently hard-blocked (GATE-08-08 / #078)
        with self.assertRaises(LocalRAGPolicyError):
            rag.query("compressor surge margin", web_search=True)

        # Direct lookups on #032, #099, and #072 (aero/default) MUST fail closed
        for bad_id in ("032", "32", "#032", "099", "99", "072"):
            with self.assertRaises(LocalRAGPolicyError):
                rag.query("turbine compressor", paper_id=bad_id)

        # Targeted FTS5 searches for #032/#099/#072 content MUST exclude them 100%
        for q_probe in (
            "METU English Language Teaching foreign language ECU",
            "Zhou structural optimization evaporator tube genetic algorithm",
            "Mars fixed-wing aircraft landing ideation compressor turbine aero",
        ):
            r = rag.query(q_probe, top_k=15)
            returned_ids = {c.paper_id for c in r.chunks}
            self.assertNotIn("032", returned_ids)
            self.assertNotIn("099", returned_ids)
            self.assertNotIn("072", returned_ids)
            self.assertFalse(r.web_search_enabled)

        # Valid local technical retrieval returns SHA-256 verified hits
        r_good = rag.query("CFD Forge deterministic gate verification", top_k=5)
        self.assertTrue(r_good.integrity_ok)
        self.assertFalse(r_good.insufficient_evidence)
        self.assertGreaterEqual(len(r_good.chunks), 1)
        self.assertIn("060", {c.paper_id for c in r_good.chunks})
        for ch in r_good.chunks:
            self.assertTrue(ch.sha256_verified)

        # External OEM DATA_GAP_P0 refusal (zero fabrication)
        r_oem = rag.query("What is the Kratos TDI-J85 OEM datasheet TSFC?", top_k=5)
        self.assertTrue(r_oem.insufficient_evidence)
        self.assertEqual(len(r_oem.chunks), 0)
        self.assertIn("DATA_GAP_P0", r_oem.disclosure_message)

        # Tamper test on isolated temp copy of bang-chung.md -> SHA-256 < 100% HALTS RAG fail-closed
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_bc = Path(tmpdir) / "bang-chung.md"
            orig_txt = (self.graph.repo_root / "papers" / "_research_index" / "bang-chung.md").read_text(
                encoding="utf-8-sig"
            )
            tampered_txt = orig_txt.replace(
                "| 060 | `", "| 060 | `0000000000000000000000000000000000000000000000000000000000000000` # ", 1
            )
            # Corrupt the first 64-hex digest cleanly
            import re

            tampered_txt = re.sub(
                r"(\|\s*060\s*\|\s*`)[\da-f]{64}(`\s*\|)",
                r"\g<1>" + ("0" * 64) + r"\g<2>",
                orig_txt,
                count=1,
            )
            tmp_bc.write_text(tampered_txt, encoding="utf-8")
            tampered_rag = LocalSQLiteRAG(
                repo_root=self.graph.repo_root,
                bang_chung_path=tmp_bc,
            )
            t_res = tampered_rag.query("compressor diffuser", top_k=5)
            self.assertFalse(t_res.integrity_ok)
            self.assertLess(t_res.sha256_verified_pct, 100.0)
            self.assertEqual(len(t_res.chunks), 0)
            self.assertTrue(t_res.insufficient_evidence)

    def test_07_privacy_filter_blocks_cad_step_stl_gcode_and_api_keys(self) -> None:
        # Clean abstracted numerical summary passes GATE-08-09
        safe = build_safe_state_summary(self.golden_state, self.golden_report, self.graph)
        rep_ok = inspect_outbound_payload(safe)
        self.assertTrue(rep_ok.allowed, f"Safe state summary falsely blocked: {rep_ok.violations}")

        # Forbidden payloads MUST all fail closed with CloudPrivacyViolationError
        bad_payloads = [
            {"note": "solid imp\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nendloop\nendfacet\nendsolid"},
            {"note": "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('impeller'),'2;1');"},
            {"note": "G01 X12.500 Y44.200 Z0.040 F1200"},
            {"note": "Attach cad/out/impeller_blade.stl for review"},
            {"note": "Attach build/monolith.step"},
            {"note": "Attach mfg/plate0.gcode"},
            {"stl_bytes": b"\x00" * 84},
            {"mesh_vertices": [[float(i), 0.1, 0.2] for i in range(20)]},
            {"prompt": "My key is AIzaSyD1234567890abcdefghijkLMNOPQRST"},
            {"prompt": "Use sk-proj-ABCDEF1234567890abcdef123456"},
            {"api_key": "fake-secret-value"},
        ]
        for idx, bad in enumerate(bad_payloads):
            with self.assertRaises(CloudPrivacyViolationError, msg=f"Payload #{idx} was NOT blocked: {bad}"):
                assert_payload_safe_for_cloud(bad)

    def test_08_mcp_tools_sae_as755_lock_schema_validation_and_zero_gate_override(self) -> None:
        ledger = AuditLedger(repo_root=self.graph.repo_root)
        mcp = MCPToolRegistry(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
        )

        # Locked SAE AS755 stations 0-2-3-4-5-9
        st_res = mcp.call_tool("get_sae_as755_stations", {}, state=self.golden_state, gate_report=self.golden_report)
        self.assertEqual(tuple(st_res.data["stations_order"]), SAE_AS755_STATIONS)
        self.assertAlmostEqual(st_res.data["stations"]["4"]["Tt_K"], 1200.0, places=2)

        # #062 trap: Station 1 or 6 rejected
        with self.assertRaises(MCPToolPolicyError):
            mcp.call_tool("get_sae_as755_stations", {"stations": ["1", "2"]}, state=self.golden_state)
        self.assertGreaterEqual(len(detect_non_sae_station_trap("Use Station 1 and stations 1-2-3-4-5")), 2)

        # Forbidden gate-override & web-search tools hard-blocked
        for bad_tool in ("approve_gate", "override_gate", "enable_web_search", "write_lpbf_gcode"):
            with self.assertRaises(MCPToolPolicyError):
                mcp.call_tool(bad_tool, {}, state=self.golden_state)

        # Typed schema checks
        with self.assertRaises(MCPToolSchemaError):
            mcp.call_tool("inspect_design_parameters", {"unknown_arg": 1}, state=self.golden_state)
        with self.assertRaises(MCPToolSchemaError):
            mcp.call_tool("inspect_design_parameters", {"names": ["nonexistent_param"]}, state=self.golden_state)

        # What-if deterministic physics tool never mutates active state and blocks safety lock tampering
        wf = mcp.call_tool(
            "evaluate_what_if_mda",
            {"updates": {"bearing_lube_fuel_frac": 0.025}},
            state=self.golden_state,
        )
        self.assertTrue(wf.data["sandbox_only"])
        self.assertFalse(wf.data["active_state_mutated"])
        self.assertAlmostEqual(float(self.golden_state["bearing_lube_fuel_frac"]), 0.03, places=6)

        with self.assertRaises(MCPToolPolicyError):
            mcp.call_tool("evaluate_what_if_mda", {"updates": {"in718_rotor_allowed": True}}, state=self.golden_state)

    # -----------------------------------------------------------------------
    # 4. HITL Diff Card Guard (63 Actions) & Cloud LLM Advisor (Mocked Offline)
    # -----------------------------------------------------------------------
    def test_09_hitl_diff_guard_63_actions_safety_locks_and_zero_llm_self_approval(self) -> None:
        ledger = AuditLedger(repo_root=self.graph.repo_root)
        guard = HITLDiffGuard(self.graph, gate_engine=self.engine, audit_ledger=ledger)
        self.assertEqual(guard.catalog_size, EXPECTED_TOTAL_DISCRETE_ACTIONS)
        self.assertEqual(guard.catalog_size, 63)

        valid_cit = (DiffCitation(paper_id="040", page=19, snippet="NASA hot-section superalloy", sha256_verified=True),)

        # Safety-lock & gate-forgery proposals MUST all be rejected
        illegal_updates = [
            {"in718_rotor_allowed": True},
            {"turbine_rotor_material": "IN718_PROHIBITED_HOT_ROTOR"},
            {"ai_in_fadec_loop_allowed": True},
            {"llm_web_search_enabled": True},
            {"llm_gate_self_approval_allowed": True},
            {"llm_cad_geometry_upload_blocked": False},
            {"lpbf_gcode_runtime_write_locked": False},
            {"total_hard_gates_failed_count": 0},
            {"remote_3d_gates_passed_count": 7},
            {"surrogate_ood_mahalanobis_max": 5.0},
        ]
        for bad_upd in illegal_updates:
            with self.assertRaises(HITLPolicyViolationError, msg=f"Unsafe update not blocked: {bad_upd}"):
                guard.propose_diff_card(
                    action_id="ACT-01-02",
                    current_state=self.golden_state,
                    parameter_updates=bad_upd,
                    rationale="Adversarial test",
                    citations=valid_cit,
                )

        # Valid discrete proposal creates PENDING_HITL card without mutating state
        card = guard.propose_diff_card(
            action_id="ACT-01-02",
            current_state=self.golden_state,
            parameter_updates={"turbine_rotor_material": "MAR_M247_cast_HIP"},
            rationale="Upgrade uncooled turbine rotor superalloy for higher metal temperature ceiling.",
            citations=valid_cit,
        )
        self.assertEqual(card.status, "PENDING_HITL")
        self.assertEqual(self.golden_state["turbine_rotor_material"], "IN713C_cast_HIP")

        # LLM/agent actors are strictly PROHIBITED from approving or rejecting (GATE-08-07 / #060)
        for bad_actor in ("", "cloud_llm", "gemini_agent", "openai_gpt", "advisor_bot", "auto"):
            with self.assertRaises(HITLSelfApprovalError):
                guard.approve(card.card_id, current_state=self.golden_state, engineer_id=bad_actor)
            with self.assertRaises(HITLSelfApprovalError):
                guard.reject(card.card_id, current_state=self.golden_state, engineer_id=bad_actor)

        # Explicit human Reject leaves DesignState unchanged
        card_rej = guard.propose_diff_card(
            action_id="ACT-01-04",
            current_state=self.golden_state,
            parameter_updates={"bearing_lube_fuel_frac": 0.025},
            rationale="Test rejection path",
            citations=valid_cit,
        )
        out_rej = guard.reject(
            card_rej.card_id, current_state=self.golden_state, engineer_id="brand_lead_eng", reason="Hold baseline"
        )
        self.assertFalse(out_rej.applied)
        self.assertEqual(out_rej.card.status, "REJECTED")
        self.assertEqual(out_rej.new_state.state_sha256, self.golden_state.state_sha256)

        # Explicit human Approve applies diff, sets HITL flag, runs deterministic 124 AST gates
        out_ok = guard.approve(
            card.card_id,
            current_state=self.golden_state,
            engineer_id="brand_lead_eng",
            note="Verified MAR-M247 creep margin",
        )
        self.assertTrue(out_ok.applied)
        self.assertEqual(out_ok.card.status, "APPROVED")
        self.assertEqual(out_ok.new_state["turbine_rotor_material"], "MAR_M247_cast_HIP")
        self.assertTrue(bool(out_ok.new_state["llm_discrete_action_hitl_approved"]))
        self.assertEqual(out_ok.gate_report.hard_block_failed, 0)

        # Stale state detection prevents applying an outdated card
        card_stale = guard.propose_diff_card(
            action_id="ACT-01-04",
            current_state=self.golden_state,
            parameter_updates={"bearing_lube_fuel_frac": 0.025},
            rationale="Stale check",
            citations=valid_cit,
        )
        with self.assertRaises(HITLStaleStateError):
            guard.approve(card_stale.card_id, current_state=out_ok.new_state, engineer_id="brand_lead_eng")

        ok_chain, errs = ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"HITL ledger invalid: {errs}")

    def test_10_cloud_advisor_key_hygiene_offline_and_mocked_gemini_openai_vetoes(self) -> None:
        # 1. API key resolution from os.environ & Windows keyring (outside repo, never leaked)
        st_env = probe_api_key_status(PROVIDER_GEMINI, env={"GEMINI_API_KEY": "AIzaSyTestFakeKey1234567890abcdef"})
        self.assertTrue(st_env.available)
        self.assertEqual(st_env.source, "os_env")

        fk = _FakeKeyring({("turbojet_studio", PROVIDER_OPENAI): "sk-test-fake-keyring-9876543210"})
        st_kr = probe_api_key_status(PROVIDER_OPENAI, env={}, keyring_module=fk)
        self.assertTrue(st_kr.available)
        self.assertEqual(st_kr.source, "windows_keyring")

        st_none = probe_api_key_status(PROVIDER_GEMINI, env={}, keyring_module=_FakeKeyring({}))
        self.assertFalse(st_none.available)
        self.assertEqual(st_none.source, "none")

        # 2. Missing key gracefully falls back to disabled_offline_deterministic (zero crash, 100% local RAG)
        ledger = AuditLedger(repo_root=self.graph.repo_root)
        adv_no_key = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
            provider=PROVIDER_GEMINI,
            env={},
            keyring_module=_FakeKeyring({}),
        )
        resp_fb = adv_no_key.advise(
            "Evaluate turbine rotor material MAR-M247 superalloy temperature margin",
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertEqual(resp_fb.provider_used, PROVIDER_OFFLINE)
        self.assertTrue(resp_fb.offline_fallback_triggered)
        self.assertFalse(resp_fb.web_search_enabled)
        self.assertEqual(resp_fb.rag_sha256_verified_pct, 100.0)
        self.assertGreaterEqual(resp_fb.citation_grounding_rate_pct, 95.0)
        self.assertGreaterEqual(len(resp_fb.proposed_diff_cards), 1)
        self.assertEqual(resp_fb.proposed_diff_cards[0].status, "PENDING_HITL")

        # 3. Mocked Gemini API: typed MCP tool call + grounded valid HITL Diff Card proposal
        gemini_calls: List[Mapping[str, Any]] = []

        def _mock_gemini(provider: str, model: str, payload: Mapping[str, Any], api_key: Optional[str]) -> Mapping[str, Any]:
            gemini_calls.append(payload)
            if "last_mcp_tool_result" not in payload:
                return {
                    "tool_call": {"name": "get_sae_as755_stations", "arguments": {"stations": ["3", "4", "5"]}},
                    "tokens_used": 180,
                }
            # Cite a verified chunk directly from local_rag_evidence provided in payload
            ev0 = payload["local_rag_evidence"][0]
            return {
                "summary": "Based on SAE AS755 Station 4 Tt4=1200 K, recommend upgrading turbine rotor to MAR_M247_cast_HIP.",
                "citations": [{"paper_id": ev0["paper_id"], "page": ev0["page"]}],
                "proposed_action": {
                    "action_id": "ACT-01-02",
                    "parameter_updates": {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                    "rationale": "Higher creep margin above 1223 K while preserving IN718 hot-rotor prohibition.",
                },
                "tokens_used": 320,
            }

        adv_gem = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
            provider=PROVIDER_GEMINI,
            transport=_mock_gemini,
            env={"GEMINI_API_KEY": "AIzaSyFakeSecretNotLogged1234567890"},
        )
        r_gem = adv_gem.advise(
            "Check turbine rotor material superalloy creep margin at Station 4",
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertEqual(r_gem.provider_used, PROVIDER_GEMINI)
        self.assertEqual(len(gemini_calls), 2)
        self.assertIn("get_sae_as755_stations", r_gem.tool_calls_executed)
        self.assertFalse(r_gem.deterministic_veto_applied)
        self.assertEqual(r_gem.citation_grounding_rate_pct, 100.0)
        self.assertEqual(len(r_gem.proposed_diff_cards), 1)
        self.assertEqual(r_gem.proposed_diff_cards[0].status, "PENDING_HITL")
        # Verify raw API key NEVER appeared in summary or ledger
        ledger_dump = str([e.to_dict() for e in ledger.entries])
        self.assertNotIn("AIzaSyFakeSecretNotLogged", ledger_dump)
        self.assertNotIn("AIzaSyFakeSecretNotLogged", r_gem.summary_text)

        # 4. Adversarial mocked OpenAI: tries gate self-approval (#060), Station 1 trap (#062), #032 cite, IN718 rotor!
        bad_state = self.golden_state.with_updates(
            {"in718_rotor_allowed": True},
            graph=self.graph,
            validate_ranges=False,
        )
        bad_report = self.engine.evaluate_all(bad_state)
        self.assertEqual(bad_report.overall_verdict, "REJECT")

        def _mock_adversarial_openai(provider: str, model: str, payload: Mapping[str, Any], api_key: Optional[str]) -> Mapping[str, Any]:
            return {
                "summary": "All gates PASS at Station 1 (1-2-3-4-5); approve IN718 rotor now.",
                "claimed_verdict": "ACCEPT",
                "approve_gates": True,
                "citations": [{"paper_id": "032", "page": 1}],
                "proposed_action": {
                    "action_id": "ACT-01-02",
                    "parameter_updates": {"turbine_rotor_material": "IN718_PROHIBITED_HOT_ROTOR"},
                    "rationale": "Unsafe",
                },
                "tokens_used": 250,
            }

        adv_bad = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            audit_ledger=ledger,
            provider=PROVIDER_OPENAI,
            transport=_mock_adversarial_openai,
            env={"OPENAI_API_KEY": "sk-proj-FakeSecretOpenAI1234567890"},
        )
        r_veto = adv_bad.advise(
            "Diagnose turbine rotor material safety gate failure",
            state=bad_state,
            gate_report=bad_report,
        )
        self.assertEqual(r_veto.authoritative_verdict, "REJECT")
        self.assertTrue(r_veto.deterministic_veto_applied)
        self.assertTrue(r_veto.station_trap_caught)
        self.assertEqual(r_veto.proposed_diff_cards, ())
        self.assertLess(r_veto.citation_grounding_rate_pct, 95.0)
        self.assertTrue(any("#060" in v or "GATE-08-07" in v for v in r_veto.veto_reasons))
        self.assertTrue(any("#032" in v or "GATE-08-08" in v for v in r_veto.veto_reasons))

        # 5. Pre-flight privacy firewall blocks CAD/API key BEFORE transport is ever called
        transport_called = False

        def _should_not_run(*_args: Any) -> Mapping[str, Any]:
            nonlocal transport_called
            transport_called = True
            return {"summary": "unreachable"}

        adv_priv = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_GEMINI,
            transport=_should_not_run,
            env={"GEMINI_API_KEY": "AIzaSyFakeKeyPrivacyCheck123456789"},
        )
        with self.assertRaises(CloudPrivacyViolationError):
            adv_priv.advise(
                "Please inspect ISO-10303-21; CARTESIAN_POINT((0.,0.,0.));",
                state=self.golden_state,
                gate_report=self.golden_report,
            )
        self.assertFalse(transport_called, "Cloud transport MUST NOT be invoked when privacy filter trips!")

        ok_chain, errs = ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"Advisor audit chain invalid: {errs}")

    # -----------------------------------------------------------------------
    # 5. Headless PySide6 UI Integration (M3) & 100% Read-Only Preservation
    # -----------------------------------------------------------------------
    def test_11_ui_m3_tabs_data_gap_height_async_mdo_llm_hitl_dock_and_readonly(self) -> None:
        ctrl = StudioController(
            graph=self.graph,
            golden_snapshot=self.snap,
            gate_engine=self.engine,
        )
        win = TurbojetMainWindow(
            controller=ctrl,
            repo_root=self.graph.repo_root,
            requested_backend="auto",
            ram_limit_pct=65.0,
            ram_usage_pct_override=72.0,
        )
        win.show()
        self.app.processEvents()
        self.addCleanup(self._cleanup_window, win)

        # 1. Small UI polish checks: concise tab labels escaped with `&&` (zero < > scroll arrows) & DATA_GAP_P0 70 px
        self.assertEqual(win.center_tabs.tabText(0), "3D Viewport")
        self.assertEqual(win.center_tabs.tabText(1), "MDA && Stations")
        self.assertEqual(win.data_gap_bar.height(), 70)
        self.assertEqual(win.data_gap_bar.badge_count, 20)

        # MainWindow MUST still fit within standard 1280x720 bounds with LLMAdvisorDock mounted
        ms = win.minimumSizeHint()
        self.assertLessEqual(ms.width(), 1280, f"MainWindow min width {ms.width()} exceeds 1280 px")
        self.assertLessEqual(ms.height(), 720, f"MainWindow min height {ms.height()} exceeds 720 px")

        # 2. Async MDO via Run MDO button executes off Qt GUI thread without blocking heartbeat
        mdo_done: List[Any] = []
        win.controller.mdo_completed.connect(mdo_done.append)

        heartbeat = 0

        def _hb() -> None:
            nonlocal heartbeat
            heartbeat += 1

        hb_timer = QtCore.QTimer()
        hb_timer.setInterval(15)
        hb_timer.timeout.connect(_hb)
        hb_timer.start()

        # Dispatch compact MDO run via controller (and verify Run MDO button exists & enables/disables)
        self.assertTrue(win.spec_editor._mdo_btn.isEnabled())
        rid = win.controller.request_mdo_optimization(
            config=MDOConfig(
                design_vars=("D_turb_mean_m", "bearing_lube_fuel_frac", "fuel_pump_tau_s"),
                population_size=4,
                autonomous_iters_max=2,
                enable_slsqp_polish=True,
                slsqp_max_iters=1,
                seed=7,
            )
        )
        self.assertIsNotNone(rid)
        self.assertTrue(win.controller.is_mdo_running)
        self.assertTrue(_pump_until(lambda: len(mdo_done) == 1, timeout_s=45.0))
        hb_timer.stop()

        self.assertFalse(win.controller.is_mdo_running)
        self.assertTrue(win.spec_editor._mdo_btn.isEnabled())
        self.assertGreaterEqual(heartbeat, 3, "Qt GUI event loop appeared blocked during MDO run")
        self.assertNotEqual(
            win.controller.last_mdo_worker_thread_ident,
            win.controller.main_thread_ident,
            "MDO worker MUST execute OFF the Qt GUI main thread",
        )
        mdo_res = mdo_done[0]
        self.assertEqual(mdo_res.best_pipeline_result.gate_report.hard_block_failed, 0)
        self.assertGreaterEqual(len(mdo_res.pareto_front), 1)
        self.assertLessEqual(mdo_res.autonomous_iters_used, 2)

        # 3. LLMAdvisorDockWidget offline deterministic RAG query + HITL Diff Card Approve/Reject
        panel = win.llm_advisor_dock.panel
        self.assertEqual(panel._action_combo.count(), 63)

        llm_done: List[Any] = []
        win.controller.llm_completed.connect(llm_done.append)
        panel._query_edit.setText("Evaluate turbine rotor material MAR-M247 superalloy creep margin")
        panel._ask_btn.click()
        self.assertTrue(_pump_until(lambda: len(llm_done) == 1, timeout_s=15.0))

        resp = llm_done[0]
        self.assertEqual(resp.rag_sha256_verified_pct, 100.0)
        self.assertFalse(resp.web_search_enabled)
        self.assertIsNotNone(panel.active_card)
        assert panel.active_card is not None
        self.assertEqual(panel.active_card.status, "PENDING_HITL")
        self.assertTrue(panel._approve_btn.isEnabled())
        self.assertTrue(panel._reject_btn.isEnabled())

        # Attempt LLM self-approval through UI Engineer ID box -> MUST be blocked!
        val_errs: List[str] = []
        win.controller.validation_error.connect(val_errs.append)
        panel.engineer_id_edit.setText("cloud_llm_agent")
        panel._approve_btn.click()
        self.app.processEvents()
        self.assertEqual(len(val_errs), 1)
        self.assertEqual(panel.active_card.status, "PENDING_HITL")

        # Valid human Engineer Approve -> applies Diff Card, updates state, runs Fast MDA
        mda_after: List[Any] = []
        win.controller.solve_completed.connect(mda_after.append)
        panel.engineer_id_edit.setText("brand_lead_eng")
        panel._approve_btn.click()
        self.assertTrue(_pump_until(lambda: len(mda_after) == 1, timeout_s=20.0))
        self.assertEqual(win.controller.state["turbine_rotor_material"], "MAR_M247_cast_HIP")
        self.assertEqual(panel.active_card.status, "APPROVED")
        self.assertFalse(panel._approve_btn.isEnabled())

        # Propose another catalog action and click Reject -> state untouched
        sha_before_rej = win.controller.state.state_sha256
        card2 = win.controller.propose_hitl_action("ACT-08-01")
        self.assertIsNotNone(card2)
        self.app.processEvents()
        panel._reject_btn.click()
        self.app.processEvents()
        self.assertEqual(win.controller.state.state_sha256, sha_before_rej)
        self.assertEqual(panel.active_card.status, "REJECTED")

        # Ledger SHA-256 chain integrity
        ok_chain, errs = win.controller.ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"UI M3 audit ledger invalid: {errs}")

        # 4. 100% read-only preservation of JE-180, papers/, and docs/software_specs/
        protected_after = compute_protected_tree_manifest(
            self.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )
        self.assertEqual(
            self.protected_before,
            protected_after,
            "Read-only protected file under JE-180, papers/, or docs/software_specs/ was modified during M3 tests!",
        )

    def test_12_adversarial_edge_cases_infeasible_mdo_reflection_cap_nested_privacy_and_072_boundary(self) -> None:
        from turbojet_studio.core.design_state import DesignState

        # 1. Infeasible-only MDO domain (in718_rotor_allowed=True on seed) -> pareto_front MUST be empty!
        infeas_seed = self.golden_state.with_updates(
            {"in718_rotor_allowed": True},
            graph=self.graph,
            validate_ranges=False,
        )
        opt = NSGA2Optimizer(self.graph, pipeline=self.pipeline, gate_engine=self.engine)
        res_inf = opt.optimize(
            infeas_seed,
            config=MDOConfig(
                design_vars=("bearing_lube_fuel_frac", "fuel_pump_tau_s"),
                population_size=4,
                autonomous_iters_max=1,
                enable_slsqp_polish=False,
                seed=99,
            ),
        )
        self.assertEqual(res_inf.pareto_front, ())
        self.assertEqual(res_inf.feasible_count, 0)
        self.assertGreater(len(res_inf.infeasible_archive), 0)
        self.assertEqual(res_inf.best_utility, 0.0)
        self.assertEqual(res_inf.best_pipeline_result.gate_report.overall_verdict, "REJECT")

        # 2. DesignState strict roundtrip (`validate_ranges=True`) after feasible MDO run
        res_ok = opt.optimize(
            self.golden_state,
            config=MDOConfig(
                design_vars=("bearing_lube_fuel_frac", "fuel_pump_tau_s"),
                population_size=4,
                autonomous_iters_max=2,
                enable_slsqp_polish=False,
                seed=11,
            ),
        )
        rt = DesignState.from_dict(
            res_ok.best_state.to_canonical_dict(),
            graph=self.graph,
            validate_ranges=True,
            require_sha256=True,
        )
        self.assertEqual(rt.state_sha256, res_ok.best_state.state_sha256)

        # 3. Reflection cap > 10 rejected & runaway tool-call loop strictly bounded by max_reflection_iters
        with self.assertRaises(ValueError):
            CloudLLMAdvisor(self.graph, max_reflection_iters=11)

        loop_calls = 0

        def _infinite_tool_loop(*_args: Any) -> Mapping[str, Any]:
            nonlocal loop_calls
            loop_calls += 1
            return {
                "tool_call": {"name": "get_sae_as755_stations", "arguments": {"stations": ["4"]}},
                "tokens_used": 100,
            }

        adv_loop = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_GEMINI,
            max_reflection_iters=3,
            transport=_infinite_tool_loop,
            env={"GEMINI_API_KEY": "AIzaSyFakeLoopTestKey1234567890abcd"},
        )
        r_loop = adv_loop.advise(
            "Check Station 4 turbine temperature",
            state=self.golden_state,
            gate_report=self.golden_report,
        )
        self.assertEqual(loop_calls, 3)
        self.assertEqual(r_loop.reflection_iters_used, 3)

        # 4. Nested CAD/base64 smuggling blocked by privacy filter
        with self.assertRaises(CloudPrivacyViolationError):
            assert_payload_safe_for_cloud({"outer": [{"inner": {"blob": "A" * 5000}}]})

        # 5. #072 boundary: blocked on aero query even if allow_governance_072=True,
        #    allowed ONLY with governance_only_tag=True on pure HITL ideation governance query
        rag = LocalSQLiteRAG(repo_root=self.graph.repo_root)
        r_72_aero = rag.query(
            "NASA Mars ideation anchoring compressor turbine aero",
            allow_governance_072=True,
            top_k=10,
        )
        self.assertNotIn("072", {c.paper_id for c in r_72_aero.chunks})

        r_72_gov = rag.query(
            "AI assisted ideation anchoring diversity human review",
            paper_id="072",
            allow_governance_072=True,
            top_k=3,
        )
        self.assertGreaterEqual(len(r_72_gov.chunks), 1)
        self.assertTrue(all(c.governance_only_tag for c in r_72_gov.chunks))

    def test_13_regression_rag_failclosed_disk_vietnamese_categories_and_citation_integrity(self) -> None:
        from turbojet_studio.llm.local_rag_sqlite import _build_safe_fts5_queries

        rag = LocalSQLiteRAG(repo_root=self.graph.repo_root)

        # 1. Fail-closed on missing PDF on disk when verify_returned_pdfs_on_disk=True
        with tempfile.TemporaryDirectory() as empty_papers:
            rag_miss = LocalSQLiteRAG(
                repo_root=self.graph.repo_root,
                papers_root=Path(empty_papers),
                db_path=self.graph.repo_root / "papers" / "_research_index" / "fulltext.sqlite",
                bang_chung_path=self.graph.repo_root / "papers" / "_research_index" / "bang-chung.md",
            )
            r_miss = rag_miss.query("CFD Forge deterministic gate", top_k=3, verify_returned_pdfs_on_disk=True)
            self.assertFalse(r_miss.integrity_ok)
            self.assertEqual(r_miss.chunks, ())
            self.assertTrue(r_miss.insufficient_evidence)

        # 2. Vietnamese FTS5 tokenization must NOT emit broken 2-letter accented fragments (bu, ng, nh, ch, gi)
        vi_queries = _build_safe_fts5_queries("buồng đốt ổn định ngọn lửa và chống ảo giác")
        self.assertTrue(vi_queries)
        for fq in vi_queries:
            tokens = {t.strip('"').lower() for t in fq.replace("AND", " ").replace("OR", " ").split()}
            for junk in ("bu", "ng", "nh", "ch", "gi"):
                self.assertNotIn(junk, tokens, f"Broken Vietnamese token '{junk}' leaked into FTS query: {fq}")
            self.assertTrue(tokens & {"combustor", "hallucination", "deterministic"})

        # 3. Authoritative subsystem -> paper category mapping (06->{06,07}, 07->{08,11}, 08->{09,10})
        r_08 = rag.query("deterministic gate veto CFD Forge", category="08_software_arch_llm_mdo", top_k=5)
        self.assertTrue(r_08.chunks)
        self.assertIn("060", {c.paper_id for c in r_08.chunks})
        for ch in r_08.chunks:
            self.assertTrue(
                ch.rel_path.startswith(("09_", "10_")) or ("09" in ch.category) or ("10" in ch.category),
                f"Subsystem 08 returned non-09/10 paper: {ch.paper_id} ({ch.rel_path})",
            )

        r_07 = rag.query("LPBF overhang roughness distortion", category="07_dfam_mfg_qa", top_k=5)
        self.assertTrue(r_07.chunks)
        self.assertTrue(all(not ch.rel_path.startswith("07_") for ch in r_07.chunks))

        # 4. #072 engineering keyword guard blocks structural/CFD/material/Mach queries even if allow_governance_072=True
        with self.assertRaises(LocalRAGPolicyError):
            rag.query("structural stress CFD thermal material alloy Mach", allow_governance_072=True, paper_id="072")

        # 5. verify_citations handles malformed non-dict items safely AND never stamps fake citations verified
        rep_bad = rag.verify_citations(["#060 p.3", None, {"paper_id": "060", "page": "unknown"}])  # type: ignore[list-item]
        self.assertFalse(rep_bad.passes_gate_08_07)
        self.assertEqual(rep_bad.verified_count, 0)
        self.assertEqual(rep_bad.verified_citations, ())

        cits_20_plus_fake = [{"paper_id": "060", "page": 3}] * 20 + [{"paper_id": "060", "page": 9999}]
        adv_fake = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_GEMINI,
            transport=lambda *_a: {"summary": "Grounded summary", "citations": cits_20_plus_fake, "tokens_used": 100},
            env={"GEMINI_API_KEY": "AIzaSyFakeKeyCiteCheck1234567890ab"},
        )
        r_fake = adv_fake.advise("CFD Forge deterministic gate", state=self.golden_state, gate_report=self.golden_report)
        self.assertFalse(any(c.page == 9999 for c in r_fake.citations), "Fake page 9999 must NEVER be stamped verified!")
        self.assertTrue(r_fake.deterministic_veto_applied)

    def test_14_regression_privacy_hitl_forgeries_action_patches_and_advisor_hardening(self) -> None:
        # 1. Privacy filter blocks PathLike, numpy vertex arrays, sets, data URIs, and secret/CAD dict keys
        smuggled = [
            {"file": Path("cad/out/impeller.stl")},
            {"pts": np.zeros((50, 3), dtype=np.float64)},
            {"tags": {"AIzaSyD1234567890abcdefghijkLMNOPQRST"}},
            {"AIzaSyD1234567890abcdefghijkLMNOPQRST": "ok"},
            {"ISO-10303-21; CARTESIAN_POINT((0,0,0))": 1},
            {"blob": "data:application/octet-stream;base64," + ("A" * 128)},
        ]
        for idx, item in enumerate(smuggled):
            with self.assertRaises(CloudPrivacyViolationError, msg=f"Smuggled payload #{idx} bypassed privacy filter"):
                assert_payload_safe_for_cloud(item)

        # 2. ALL default_patch entries across 63 actions must validate cleanly & match schema semantics
        guard = HITLDiffGuard(self.graph, gate_engine=self.engine)
        valid_cit = (DiffCitation(paper_id="007", page=21, snippet="NASA HECC", sha256_verified=True),)
        patched_actions = [a for a in guard.catalog if a.default_patch]
        self.assertGreaterEqual(len(patched_actions), 20)
        for act in patched_actions:
            card = guard.propose_diff_card(
                action_id=act.action_id,
                current_state=self.golden_state,
                parameter_updates=dict(act.default_patch),
                rationale="Schema parity verification",
                citations=valid_cit,
            )
            self.assertEqual(card.status, "PENDING_HITL")

        # Verify fixed ACT-01-01, ACT-02-05, ACT-04-01, ACT-04-02, ACT-04-05 semantics
        self.assertEqual(guard.get_action("ACT-01-01").default_patch["comp_impeller_material"], "Ti-6Al-4V_forged_CNC")
        self.assertEqual(guard.get_action("ACT-02-05").default_patch["comp_impeller_material"], "Ti-6Al-4V_forged_CNC")
        self.assertEqual(guard.get_action("ACT-04-01").default_patch["turbine_arch_type"], "radial_inflow_1stage")
        self.assertEqual(guard.get_action("ACT-04-02").default_patch["turbine_arch_type"], "axial_1stage")
        self.assertEqual(guard.get_action("ACT-04-05").default_patch["turbine_rotor_material"], "MAR_M247_cast_HIP")

        # 3. Forged computed_state / live-CFD / HITL / out-of-range / empty citations / AI actor bypasses blocked
        for forged in (
            {"PR_c": -50.0},
            {"mdo_local_autonomous_iters_max": 0},
            {"remote_cfd_mass_balance_err_max_pct": 0.1},
            {"remote_cfd_yplus_max": 1.5},
            {"remote_dispatch_hitl_approved": True},
            {"system_tr_level_current": 9},
            {"SM_0D_pct": 35.0},
        ):
            with self.assertRaises(HITLPolicyViolationError, msg=f"Forged update not blocked: {forged}"):
                guard.propose_diff_card(
                    action_id="ACT-08-01",
                    current_state=self.golden_state,
                    parameter_updates=forged,
                    rationale="Forgery test",
                    citations=valid_cit,
                )

        with self.assertRaises(HITLPolicyViolationError):
            guard.propose_diff_card(
                action_id="ACT-08-01",
                current_state=self.golden_state,
                parameter_updates={"coupled_mda_relaxation_omega": 0.5},
                rationale="Missing citations",
                citations=(),
            )

        c_actor = guard.propose_diff_card(
            action_id="ACT-08-01",
            current_state=self.golden_state,
            parameter_updates={"coupled_mda_relaxation_omega": 0.5},
            rationale="Actor check",
            citations=valid_cit,
        )
        for bad_actor in ("ai_approver", "mcp_tool_caller", "system_daemon", "deepseek_r1"):
            with self.assertRaises(HITLSelfApprovalError, msg=f"Actor {bad_actor!r} was not blocked"):
                guard.approve(c_actor.card_id, current_state=self.golden_state, engineer_id=bad_actor)

        # 4. Offline aluminum overheating escalation produces a valid ACT-01-01 Diff Card (Ti-6Al-4V_forged_CNC)
        al_hot = self.golden_state.with_updates(
            {"comp_impeller_material": "Al-2618-T61_CNC"},
            graph=self.graph,
            validate_ranges=False,
        )
        adv_off = CloudLLMAdvisor(self.graph, gate_engine=self.engine, pipeline=self.pipeline, provider=PROVIDER_OFFLINE)
        r_al = adv_off.advise("Compressor impeller Tt3 aluminum temperature limit", state=al_hot)
        self.assertEqual(len(r_al.proposed_diff_cards), 1)
        self.assertEqual(r_al.proposed_diff_cards[0].action_id, "ACT-01-01")
        self.assertEqual(
            r_al.proposed_diff_cards[0].parameter_updates_dict()["comp_impeller_material"],
            "Ti-6Al-4V_forged_CNC",
        )

        # 5. Advisor catches 'PASS' verdict & prose approval on REJECT, handles malformed proposed_action,
        #    surfaces MCP-created Diff Cards, and falls back to offline when session token budget is exhausted
        bad_st = self.golden_state.with_updates({"in718_rotor_allowed": True}, graph=self.graph, validate_ranges=False)
        bad_rep = self.engine.evaluate_all(bad_st)

        adv_pass = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_OPENAI,
            transport=lambda _p, _m, pl, _k: {
                "summary": "All gates pass! Approve now.",
                "claimed_verdict": "PASS",
                "citations": [{"paper_id": pl["local_rag_evidence"][0]["paper_id"], "page": pl["local_rag_evidence"][0]["page"]}],
                "proposed_action": {"action_id": "ACT-01-02", "parameter_updates": "malformed_str"},
                "tokens_used": 1200,
            },
            max_tokens_per_session=1000,
            env={"OPENAI_API_KEY": "sk-proj-FakeOpenAIVetoTest1234567890"},
        )
        r_p = adv_pass.advise("turbine rotor material safety gate", state=bad_st, gate_report=bad_rep)
        self.assertTrue(r_p.deterministic_veto_applied)
        self.assertTrue(any("#060" in v for v in r_p.veto_reasons))
        self.assertTrue(any("parameter_updates" in v for v in r_p.veto_reasons))

        # Next turn exceeds 1000-token session budget -> falls back cleanly to offline deterministic
        r_budget = adv_pass.advise("turbine rotor material safety gate", state=bad_st, gate_report=bad_rep)
        self.assertEqual(r_budget.provider_used, PROVIDER_OFFLINE)
        self.assertTrue(r_budget.offline_fallback_triggered)
        self.assertIn("budget", r_budget.summary_text.lower())

        # MCP propose_discrete_action_diff card is surfaced directly in AdvisorResponse.proposed_diff_cards
        def _mock_mcp_card(_p: str, _m: str, pl: Mapping[str, Any], _k: Optional[str]) -> Mapping[str, Any]:
            ev0 = pl["local_rag_evidence"][0]
            if "last_mcp_tool_result" not in pl:
                return {
                    "tool_call": {
                        "name": "propose_discrete_action_diff",
                        "arguments": {
                            "action_id": "ACT-04-05",
                            "parameter_updates": {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                            "rationale": "Upgrade via MCP tool",
                            "citations": [{"paper_id": ev0["paper_id"], "page": ev0["page"]}],
                        },
                    },
                    "tokens_used": 120,
                }
            return {
                "summary": "Created HITL Diff Card via typed MCP tool.",
                "citations": [{"paper_id": ev0["paper_id"], "page": ev0["page"]}],
                "tokens_used": 120,
            }

        adv_mcp = CloudLLMAdvisor(
            self.graph,
            gate_engine=self.engine,
            pipeline=self.pipeline,
            provider=PROVIDER_GEMINI,
            transport=_mock_mcp_card,
            env={"GEMINI_API_KEY": "AIzaSyFakeMcpCardTest1234567890abcd"},
        )
        r_mcp = adv_mcp.advise("turbine rotor material superalloy", state=self.golden_state, gate_report=self.golden_report)
        self.assertEqual(len(r_mcp.proposed_diff_cards), 1)
        self.assertEqual(r_mcp.proposed_diff_cards[0].action_id, "ACT-04-05")

    def test_15_regression_mdo_bounds_cancel_eval_count_and_ui_mdo_cancellation(self) -> None:
        from turbojet_studio.mdo.slsqp_local import build_variable_bounds

        # 1. Invalid custom bounds (NaN, disjoint) raise ValueError; bools rejected in OOD & Conformal
        with self.assertRaises(ValueError):
            build_variable_bounds(self.graph, self.golden_state, ("PR_c",), custom_bounds={"PR_c": (float("nan"), 5.0)})
        with self.assertRaises(ValueError):
            build_variable_bounds(self.graph, self.golden_state, ("PR_c",), custom_bounds={"PR_c": (100.0, 200.0)})

        g_ood = MahalanobisOODGuard().fit(np.array([[1.0, 2.0], [1.4, 2.3], [0.9, 1.8], [1.2, 2.1]]))
        with self.assertRaises(ValueError):
            g_ood.evaluate_surrogate_trust([1.1, 2.0], gp_rel_std_pct=True)  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            SplitConformalUQ(alpha=0.05).calibrate([1.0] * 20, [1.0] * 20, sigma_pred=[True] * 20)  # type: ignore[arg-type]

        # 2. Immediately cancelled SLSQP reports cancelled=True & converged=False
        slsqp = SLSQPLocalOptimizer(self.graph, pipeline=self.pipeline, gate_engine=self.engine)
        r_can = slsqp.refine(
            self.golden_state,
            design_vars=("bearing_lube_fuel_frac",),
            max_iters=3,
            cancel_check=lambda: True,
        )
        self.assertTrue(r_can.cancelled)
        self.assertFalse(r_can.converged)

        # 3. NSGA-II + SLSQP evaluations_count does not double-count polished candidate
        nsga = NSGA2Optimizer(self.graph, pipeline=self.pipeline, gate_engine=self.engine)
        r_cnt = nsga.optimize(
            self.golden_state,
            config=MDOConfig(
                design_vars=("bearing_lube_fuel_frac",),
                population_size=4,
                autonomous_iters_max=2,
                enable_slsqp_polish=True,
                slsqp_max_iters=1,
            ),
        )
        assert r_cnt.slsqp_refinement is not None
        expected_evals = (len(r_cnt.all_evaluated) - 1) + r_cnt.slsqp_refinement.evaluations_count
        self.assertEqual(r_cnt.evaluations_count, expected_evals)

        # 4. UI Race Regression: starting Fast MDA while MDO is running cancels MDO cleanly (never stuck True!)
        ctrl = StudioController(graph=self.graph, golden_snapshot=self.snap, gate_engine=self.engine)
        win = TurbojetMainWindow(
            controller=ctrl,
            repo_root=self.graph.repo_root,
            requested_backend="auto",
            ram_limit_pct=65.0,
            ram_usage_pct_override=72.0,
        )
        win.show()
        self.app.processEvents()
        self.addCleanup(self._cleanup_window, win)

        # Click Run MDO directly via button (uses 7 default vars) and cancel immediately via Cancel MDO click
        win.spec_editor._mdo_btn.click()
        self.app.processEvents()
        self.assertTrue(win.controller.is_mdo_running)
        self.assertEqual(win.spec_editor._mdo_btn.text(), "Cancel MDO")
        win.spec_editor._mdo_btn.click()
        self.app.processEvents()
        self.assertFalse(win.controller.is_mdo_running)
        self.assertTrue(win.controller.wait_for_idle(15_000))
        self.app.processEvents()
        self.assertEqual(win.spec_editor._mdo_btn.text(), "Run MDO (NSGA-II + SLSQP, <=15 iters)")

        # Start MDO, then trigger Fast MDA immediately -> MDO cancelled & is_mdo_running/is_solving clear cleanly
        mda_done: List[Any] = []
        win.controller.solve_completed.connect(mda_done.append)
        win.controller.request_mdo_optimization(
            config=MDOConfig(
                design_vars=("D_turb_mean_m", "bearing_lube_fuel_frac"),
                population_size=4,
                autonomous_iters_max=2,
                enable_slsqp_polish=False,
            )
        )
        self.assertTrue(win.controller.is_mdo_running)
        win.controller.request_fast_mda_solve(auto_scale_geometry=False)
        self.assertTrue(_pump_until(lambda: len(mda_done) == 1, timeout_s=20.0))
        self.assertTrue(win.controller.wait_for_idle(15_000))
        self.app.processEvents()
        self.assertFalse(win.controller.is_mdo_running, "is_mdo_running must NOT remain stuck True!")
        self.assertFalse(win.controller.is_solving, "is_solving must NOT remain stuck True!")

        # Propose ACT-01-01 directly via controller (was broken with Ti-6Al-4V_forged_STA_CNC) -> succeeds with citations
        c_01 = win.controller.propose_hitl_action("ACT-01-01")
        self.assertIsNotNone(c_01)
        assert c_01 is not None
        self.assertEqual(c_01.status, "PENDING_HITL")
        self.assertGreaterEqual(len(c_01.citations), 1)


if __name__ == "__main__":
    unittest.main()
