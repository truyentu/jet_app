"""Verify every evaluated point, including finite-difference probes."""
import hashlib
import json
import unittest

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import (
    ParameterSource, compute_input_contract_sha256, get_locked_parameters, get_parameter_origin,
)
from turbojet_studio.llm.hitl_diff_guard import HITLDiffGuard, HITLStaleStateError
from turbojet_studio.llm.local_rag_sqlite import LocalSQLiteRAG
from turbojet_studio.llm.mission_brief_and_narrator import MissionBriefTranslator
from turbojet_studio.mdo.nsga2_optimizer import MDOConfig, NSGA2Optimizer
from turbojet_studio.mdo.slsqp_local import SLSQPLocalOptimizer
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state, load_je180_golden_snapshot


class RecordingPipeline(FastMDAPipeline):
    def __init__(self, graph):
        super().__init__(graph)
        self.calls = []

    def solve(self, initial_state, **kwargs):
        result = super().solve(initial_state, **kwargs)
        self.calls.append((initial_state, kwargs, result.final_state))
        return result


class TestVariablePreservation(unittest.TestCase):
    dimensions = ("D2_imp_m", "D_turb_mean_m")

    @classmethod
    def setUpClass(cls):
        cls.graph = load_master_graph()
        cls.snapshot = load_je180_golden_snapshot()
        cls.seed = build_je180_seed_state(cls.graph, cls.snapshot)

    def setUp(self):
        self.pipeline = RecordingPipeline(self.graph)
        self.locked = apply_parameter_updates(
            self.seed, {"PR_c": 4.5}, graph=self.graph, source=ParameterSource.USER,
            writer="editor", lock_keys=["PR_c"],
        )

    def check_probes(self):
        self.assertGreater(len(self.pipeline.calls), 1)
        for initial, options, final in self.pipeline.calls:
            self.assertTrue(options["auto_scale_geometry"])
            self.assertEqual(options["policy"].optimizer_keys, set(self.dimensions))
            self.assertEqual(options["policy"].locked_keys, {"PR_c"})
            self.assertEqual(get_locked_parameters(final), {"PR_c"})
            self.assertEqual(final["PR_c"], 4.5)
            for name in self.dimensions:
                self.assertEqual(final[name], initial[name])
                self.assertEqual(get_parameter_origin(final, name).source, ParameterSource.MDO)
        for name in self.dimensions:
            self.assertGreater(len({initial[name] for initial, _, _ in self.pipeline.calls}), 1)

    def test_nsga2_candidate_values_preserved(self):
        config = MDOConfig(
            design_vars=self.dimensions + ("PR_c",), auto_scale_geometry=True, population_size=4,
            autonomous_iters_max=1, enable_slsqp_polish=False, use_pymoo_if_available=False,
        )
        result = NSGA2Optimizer(self.graph, pipeline=self.pipeline).optimize(self.locked, config=config)
        self.assertEqual(result.design_vars, self.dimensions)
        self.assertGreaterEqual(len(result.all_evaluated), 4)
        for candidate in result.all_evaluated:
            for name in self.dimensions:
                self.assertEqual(candidate.state[name], candidate.x_values[name])
        self.check_probes()

    def test_slsqp_candidate_values_preserved(self):
        optimizer = SLSQPLocalOptimizer(self.graph, pipeline=self.pipeline, use_scipy_if_available=False)
        result = optimizer.refine(
            self.locked, design_vars=self.dimensions + ("PR_c",), auto_scale_geometry=True, max_iters=1,
        )
        self.assertEqual(result.design_vars, self.dimensions)
        self.check_probes()

    def test_preview_and_approval_policy_parity(self):
        guard = HITLDiffGuard(self.graph)
        translator = MissionBriefTranslator(
            self.graph, pipeline=self.pipeline, gate_engine=ASTGateEngine(self.graph),
            local_rag=LocalSQLiteRAG(), hitl_guard=guard,
        )
        _, parsed, cards, *_ = translator.translate_and_preview("350 N, OD 220 mm", state=self.locked)
        card, = cards
        self.assertEqual(card.solve_policy, SolvePolicy(locked_keys=parsed.explicit_user_keys))
        outcome = guard.approve(card.card_id, current_state=self.locked, engineer_id="lead_engineer")
        approved = outcome.card
        self.pipeline.solve(outcome.new_state, policy=approved.solve_policy,
                            auto_scale_geometry=approved.auto_scale_geometry, validate_ranges=False)
        (_, preview_options, preview), (_, actual_options, actual) = self.pipeline.calls
        self.assertEqual(preview_options, actual_options)
        self.assertEqual(get_parameter_origin(actual, "Tt4_K").source, ParameterSource.AUTO_SIZING)
        contract = compute_input_contract_sha256(outcome.new_state)
        self.assertEqual(compute_input_contract_sha256(preview), contract)
        self.assertEqual(compute_input_contract_sha256(actual), contract)
        self.assertEqual(get_locked_parameters(actual), {"OD_max_m", "F_sls_target_N", "PR_c"})
        self.assertEqual(actual["OD_max_m"], self.seed["OD_max_m"])
        self.assertEqual(actual["PR_c"], self.locked["PR_c"])
        for key in ("F_net_N", "OD_max_m", "D2_imp_m", "D_turb_mean_m", "tsfc_total_tank_kg_N_h"):
            self.assertEqual(actual[key], preview[key])

    def test_lock_only_change_invalidates_pending_card(self):
        guard = HITLDiffGuard(self.graph)
        translator = MissionBriefTranslator(
            self.graph, pipeline=self.pipeline, gate_engine=ASTGateEngine(self.graph),
            local_rag=LocalSQLiteRAG(), hitl_guard=guard,
        )
        _, _, cards, *_ = translator.translate_and_preview("350 N", state=self.seed)
        self.assertEqual(self.seed.state_sha256, self.locked.state_sha256)
        with self.assertRaises(HITLStaleStateError):
            guard.approve(cards[0].card_id, current_state=self.locked, engineer_id="lead_engineer")

    def test_legacy_pipeline_unchanged_without_policy(self):
        # Captured before the refactor. Only time and RAM vary between runs.
        pipeline = FastMDAPipeline(self.graph, golden_snapshot=self.snapshot)
        result = pipeline.solve(self.seed)
        values = dict(result.final_state.values)
        for name in ("local_fast_pipeline_time_s", "local_app_ram_usage_pct"):
            values.pop(name)
        digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, "90c566a4176ff0d0944dce3404c806c12187f11cd171b8388e9c8ec5e78e36e4")
