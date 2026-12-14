"""Exhaustive verification of `ASTGateEngine`: security sandbox + all 124/124 gates (102 HB + 22 W)."""

from __future__ import annotations

import unittest

from turbojet_studio.core.ast_gate_engine import (
    ASTGateEngine,
    GateSandboxSecurityError,
    compile_safe_expression,
)
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.solvers.fast_pipeline import run_fast_mda
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    load_je180_golden_snapshot,
)


class TestASTGateSandboxSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.engine = ASTGateEngine(cls.graph)

    def test_blocks_all_code_injection_and_dos_vectors(self) -> None:
        malicious_expressions = [
            "__import__('os').system('echo pwn')",
            "().__class__.__bases__[0].__subclasses__()",
            "(lambda x: x)(1)",
            "eval('1 + 1')",
            "exec('x = 1')",
            "open('AGENTS.md').read()",
            "getattr(pt, '__class__')",
            "pt._private_field == 1",
            "pt.__dict__",
            "(x := 5) == 5",
            "f'{x}' == '1'",
            "abs(x=1)",  # keyword args forbidden
            "[1, 2].append(3)",
            "2 ** 1000000",
            "2 ^ 1000000",
            "not " * 60 + "True",             # real AST depth bomb (> MAX_AST_DEPTH)
            "1 + " * 60 + "1",                # real left-recursive BinOp depth bomb
            " + ".join(["1"] * 350),          # real AST node-count bomb (> MAX_AST_NODES)
        ]
        for expr in malicious_expressions:
            with self.subTest(expr=expr):
                with self.assertRaises((GateSandboxSecurityError, Exception)):
                    self.engine.evaluate_expression(expr, {"x": 1, "pt": {"a": 1}})

    def test_blocks_binop_sequence_memory_bomb_and_comprehension_explosion(self) -> None:
        # Sequence repetition DoS via `*` on list/str must fail closed
        with self.assertRaises(Exception):
            self.engine.evaluate_expression("[1] * 10000000", {})
        with self.assertRaises(Exception):
            self.engine.evaluate_expression("'a' * 10000000", {})

        # Nested comprehension exceeding total iteration limit must raise GateSandboxSecurityError
        big = list(range(200))
        with self.assertRaises(GateSandboxSecurityError):
            self.engine.evaluate_expression(
                "all(True for a in seq for b in seq)",
                {"seq": big},
            )

    def test_null_and_divzero_fail_closed(self) -> None:
        # Short-circuited None guard works cleanly
        self.assertTrue(self.engine.evaluate_expression("x is None or x <= 5.0", {"x": None}))
        self.assertTrue(self.engine.evaluate_expression("x == null or x <= 5.0", {"x": None}))
        # Unguarded None ordered comparison fails closed
        with self.assertRaises(Exception):
            self.engine.evaluate_expression("x <= 5.0", {"x": None})
        # Division by zero fails closed
        with self.assertRaises(Exception):
            self.engine.evaluate_expression("1.0 / x < 10.0", {"x": 0.0})

    def test_caret_precedence_complex_nan_and_strict_bool_semantics(self) -> None:
        # Caret `^` preserves standard exponentiation precedence (higher than `*`) without touching strings
        self.assertEqual(self.engine.evaluate_expression("0.5 * 10^2", {}), 50.0)
        self.assertTrue(self.engine.evaluate_expression("'a^b' == 'a^b'", {}))
        # Strict bool vs number separation
        self.assertFalse(self.engine.evaluate_expression("x == True", {"x": 1}))
        self.assertFalse(self.engine.evaluate_expression("x == False", {"x": 0}))
        # Negative fractional power, overflow, NaN equality, bool in math functions all fail closed
        for expr, env in (
            ("(-2.0) ** 0.5", {}),
            ("1e300 ** 2", {}),
            ("x != 5.0", {"x": float("nan")}),
            ("abs(True)", {}),
            ("sqrt(-1)", {}),
        ):
            with self.subTest(expr=expr):
                with self.assertRaises(Exception):
                    self.engine.evaluate_expression(expr, env)


class TestAll124GatesOnGoldenJE180AndNegativeTrips(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot()
        cls.engine = ASTGateEngine(cls.graph)
        cls.seed = build_je180_seed_state(cls.graph, cls.snap)
        cls.solved_res = run_fast_mda(cls.seed, cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)
        cls.solved_state = cls.solved_res.final_state

    def test_all_124_gates_evaluated_with_zero_errors_and_102_hb_pass(self) -> None:
        rep = self.solved_res.gate_report
        self.assertEqual(rep.total_gates, 124)
        self.assertEqual(rep.hard_block_total, 102)
        self.assertEqual(rep.warning_total, 22)
        self.assertEqual(rep.error_count, 0)
        self.assertEqual(
            rep.hard_block_passed,
            102,
            f"Unexpected HARD_BLOCK failures: {[r.gate_id for r in rep.failed_hard_blocks()]}",
        )
        self.assertEqual(rep.hard_block_failed, 0)
        self.assertTrue(rep.hard_gates_all_passed)
        self.assertEqual(rep.overall_verdict, "PENDING_3D_SOLVE")

        # Verify the exact 9 honest engineering WARNING advisories on JE-180
        expected_warnings = {
            "GATE-01-12",
            "GATE-03-14",
            "GATE-04-14",
            "GATE-07-15",
            "GATE-07-16",
            "GATE-07-17",
            "GATE-08-15",
            "GATE-08-16",
            "GATE-08-17",
        }
        actual_warnings = {r.gate_id for r in rep.triggered_warnings()}
        self.assertEqual(actual_warnings, expected_warnings)
        self.assertEqual(rep.warning_passed, 13)
        self.assertEqual(rep.warning_triggered, 9)

    def test_unsolved_state_without_offdesign_envelope_fails_closed(self) -> None:
        raw_unsolved = DesignState.from_master_graph_golden(self.graph)
        rep = self.engine.evaluate_all(raw_unsolved)
        self.assertFalse(rep.by_id("GATE-01-08").passed)
        self.assertEqual(rep.by_id("GATE-01-08").status, "ERROR")
        self.assertFalse(rep.by_id("GATE-08-03").passed)
        self.assertEqual(rep.overall_verdict, "REJECT")

    def test_negative_safety_trips_across_all_8_subsystems(self) -> None:
        cases = [
            # (description, state updates, aux updates, expected failed gate IDs)
            ("01: shaft power imbalance", {"W_t_W": 200000.0}, None, ["GATE-01-01", "GATE-05-13", "GATE-08-03"]),
            ("01: combustor energy error", {"far_combustor": 0.025}, None, ["GATE-01-03", "GATE-08-03"]),
            ("01: static T9 >= Tt5 bug (#002)", {"T9_K": 1020.0}, None, ["GATE-01-05", "GATE-08-03"]),
            ("01: missing RNI penalty on low-RNI pt", {}, {"envelope": [{"rni_inlet": 0.30, "rni_penalty_applied": False}]}, ["GATE-01-10", "GATE-08-03"]),
            ("02: Al-2618 impeller at SL M0.8 hot dash", {"comp_impeller_material": "Al-2618-T61_CNC"}, None, ["GATE-02-11", "GATE-08-03"]),
            ("03: air split != 100%", {"air_split_sum_pct": 105.0}, None, ["GATE-03-04", "GATE-08-03"]),
            ("04+08: IN718 hot rotor lock breach", {"in718_rotor_allowed": True}, None, ["GATE-04-09", "GATE-05-12", "GATE-07-05", "GATE-08-04", "GATE-08-03"]),
            ("05: burst margin < 1.20", {"imp_disk_burst_ratio_100pct": 1.10}, None, ["GATE-05-01", "GATE-08-12", "GATE-08-03"]),
            ("05: prohibited grease-packed thrust bearing", {"grease_packed_thrust_bearing_allowed": True}, None, ["GATE-05-10", "GATE-08-03"]),
            ("06+08: AI inside 200Hz FADEC loop", {"ai_in_fadec_loop_allowed": True}, None, ["GATE-06-05", "GATE-08-04", "GATE-08-03"]),
            ("07: internal lattice in hot combustor", {"internal_lattice_or_honeycomb_used": True}, None, ["GATE-03-08", "GATE-07-04", "GATE-08-03"]),
            ("07: LPBF VED inconsistency", {"lpbf_ved_J_mm3": 100.0}, None, ["GATE-07-10", "GATE-08-03"]),
            ("08: surrogate enabled with null OOD/UQ bypass attempt", {"surrogate_model_type": "MSFO_CoKriging_DBSCAN_GP"}, None, ["GATE-08-06", "GATE-08-03"]),
            ("08: LLM self-approval breach (#060)", {"llm_gate_self_approval_allowed": True}, None, ["GATE-08-07", "GATE-08-03"]),
            ("08: LLM web RAG enabled (#078)", {"llm_web_search_enabled": True}, None, ["GATE-08-08", "GATE-08-03"]),
            ("08: Cloud CAD upload unblocked (#118)", {"llm_cad_geometry_upload_blocked": False}, None, ["GATE-08-09", "GATE-08-03"]),
            ("08: dishonest 3D PASS without live CFD metrics", {"remote_3d_gates_passed_count": 7, "remote_3d_gates_pending_count": 0}, None, ["GATE-08-11", "GATE-08-03"]),
            ("08: premature Design Freeze HITL signoff", {"design_freeze_hitl_signoff_requested": True}, None, ["GATE-08-14"]),
        ]
        for desc, updates, aux_upd, expected_fails in cases:
            with self.subTest(case=desc):
                bad_state = self.solved_state.with_updates(
                    updates,
                    graph=self.graph,
                    aux_updates=aux_upd,
                    validate_ranges=False,
                    provenance=f"neg_test_{desc}",
                )
                rep = self.engine.evaluate_all(bad_state)
                self.assertEqual(rep.overall_verdict, "REJECT", f"Expected REJECT for {desc}")
                for gid in expected_fails:
                    self.assertFalse(
                        rep.by_id(gid).passed,
                        f"Gate {gid} failed to catch violation '{desc}'",
                    )

    def test_full_design_freeze_signoff_transitions_verdict_to_accept(self) -> None:
        # Simulate complete live 3D CFD/FEA/ROSS + Inherent Strain + HIL + Build Plate #0 + HITL signoff
        signed_state = self.solved_state.with_updates(
            {
                "remote_3d_gates_passed_count": 7,
                "remote_3d_gates_pending_count": 0,
                "remote_cfd_mass_balance_err_max_pct": 0.12,
                "remote_cfd_yplus_max": 1.8,
                "remote_ross_completed": True,
                "ross_min_rigid_margin_pct": 35.0,
                "ross_min_bending_margin_pct": 38.0,
                "ross_min_log_dec_107pct": 0.32,
                "ross_max_op_pp_G25_um": 1.2,
                "calculix_3d_inherent_strain_verified": True,
                "pato_crack_index_mssi_max": 0.62,
                "hil_verification_completed": True,
                "hil_fault_injection_pass_rate_pct": 100.0,
                "qa_build_plate_zero_qualified": True,
                "lpbf_relative_density_pct": 99.75,
                "lpbf_meltpool_D_over_W": 0.92,
                "lpbf_meltpool_D_over_t": 2.40,
                "lpbf_lof_overlap_index": 0.65,
                "lpbf_meltpool_L_over_W": 1.85,
                "qa_sem_laves_delta_chain_free": True,
                "qa_astm_e8_rt_ys_MPa": 1020.0,
                "qa_astm_e8_rt_elong_pct": 16.5,
                "qa_astm_e21_650C_ys_MPa": 835.0,
                "qa_astm_e21_650C_uts_MPa": 985.0,
                "qa_astm_e21_650C_elong_pct": 14.2,
                "qa_xy_z_anisotropy_max_pct": 4.5,
                "qa_ndt_ct_max_pore_um": 45.0,
                "remote_dispatch_hitl_approved": True,
                "design_freeze_hitl_signoff_requested": True,
                "design_freeze_engineer_signed": True,
                "system_tr_level_current": 6,
            },
            graph=self.graph,
            provenance="full_signoff_simulation",
        )
        rep = self.engine.evaluate_all(signed_state)
        self.assertEqual(
            rep.hard_block_failed,
            0,
            f"Unexpected failures on full signoff: {[(r.gate_id, r.error_detail) for r in rep.failed_hard_blocks()]}",
        )
        self.assertTrue(rep.by_id("GATE-08-14").passed)
        self.assertEqual(rep.overall_verdict, "ACCEPT")

        # Meta-gate cross-propagation: if GATE-08-03 fails (coupled_mda_converged=False),
        # GATE-08-14 (Design Freeze) MUST ALSO FAIL even with all 3D/HIL/QA/HITL flags True!
        unconv_signed = signed_state.with_updates(
            {"coupled_mda_converged": False, "total_hard_gates_failed_count": 0},
            graph=self.graph,
            provenance="meta_gate_propagation_check",
        )
        rep_unconv = self.engine.evaluate_all(unconv_signed)
        self.assertFalse(rep_unconv.by_id("GATE-08-03").passed)
        self.assertFalse(rep_unconv.by_id("GATE-08-14").passed)
        self.assertEqual(rep_unconv.overall_verdict, "REJECT")

    def test_stale_failed_counter_and_empty_envelope_fail_closed_semantics(self) -> None:
        # Stale non-zero total_hard_gates_failed_count does NOT poison a fixed healthy DesignState
        stale_state = self.solved_state.with_updates(
            {"total_hard_gates_failed_count": 5},
            graph=self.graph,
            provenance="stale_counter_check",
        )
        rep_fixed = self.engine.evaluate_all(stale_state)
        self.assertTrue(rep_fixed.by_id("GATE-08-03").passed)
        self.assertEqual(rep_fixed.hard_block_failed, 0)

        # Empty off-design envelope (0/0 points) must fail closed on GATE-01-08 & GATE-01-10
        empty_env_state = self.solved_state.with_updates(
            {},
            graph=self.graph,
            aux_updates={"envelope": [], "converged_points": 0, "total_points": 0, "max_residual_norm": 0.0},
            provenance="empty_envelope_check",
        )
        rep_empty = self.engine.evaluate_all(empty_env_state)
        self.assertEqual(rep_empty.by_id("GATE-01-08").status, "ERROR")
        self.assertEqual(rep_empty.by_id("GATE-01-10").status, "ERROR")
        self.assertEqual(rep_empty.overall_verdict, "REJECT")


if __name__ == "__main__":
    unittest.main()
