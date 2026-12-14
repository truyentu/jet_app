"""End-to-end Milestone M1 tests: Fast MDA (<2 s SLA), Golden JE-180 drift (<=0.5%),
20-2000 N multi-scale physics generality, and 100% read-only preservation of JE-180 / papers / specs.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, run_fast_mda
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    compute_protected_tree_manifest,
    load_je180_golden_snapshot,
)


class TestFastMDAPipelineAndJE180Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot()
        cls.engine = ASTGateEngine(cls.graph)

    def test_golden_je180_mda_convergence_sla_and_drift_le_0_5pct(self) -> None:
        seed = build_je180_seed_state(self.graph, self.snap)
        with tempfile.TemporaryDirectory() as td:
            ledger = AuditLedger(Path(td) / "golden_run.jsonl", repo_root=self.graph.repo_root)
            res = run_fast_mda(
                seed,
                self.graph,
                gate_engine=self.engine,
                golden_snapshot=self.snap,
                audit_ledger=ledger,
            )

            # 1. MDA convergence & < 2.0 s SLA on this Windows machine
            self.assertTrue(res.converged, f"MDA failed to converge: res={res.final_residual_rel}")
            self.assertLessEqual(res.final_residual_rel, 0.002)
            self.assertLess(
                res.elapsed_s,
                2.0,
                f"Fast MDA exceeded 2.0 s SLA: {res.elapsed_s:.3f} s (stages={res.stage_timings_s})",
            )

            # 2. GATE-08-13 Golden JE-180 drift <= 0.5% on thrust & TSFC
            self.assertIsNotNone(res.golden_regression)
            reg = res.golden_regression
            assert reg is not None
            self.assertTrue(reg.passes_drift_gate)
            self.assertLessEqual(reg.thrust_drift_pct, 0.5)
            self.assertLessEqual(reg.tsfc_comb_drift_pct, 0.5)
            self.assertLessEqual(reg.tsfc_total_drift_pct, 0.5)

            # 3. Tight physical agreement across core bus variables
            for bus_key in ("mdot_air_kg_s", "Tt3_K", "Pt3_Pa", "Tt5_K", "Pt5_Pa", "N_des_rpm", "A4_ngv_throat_m2", "A9_geom_m2"):
                self.assertLess(
                    reg.bus_drifts_pct[bus_key],
                    1.0,
                    f"Excessive bus drift on {bus_key}: {reg.bus_drifts_pct[bus_key]}%",
                )

            # 4. All 124 gates evaluated cleanly with 102/102 HARD_BLOCK PASS
            self.assertEqual(res.gate_report.total_gates, 124)
            self.assertEqual(res.gate_report.hard_block_passed, 102)
            self.assertEqual(res.gate_report.hard_block_failed, 0)
            self.assertEqual(res.gate_report.error_count, 0)

            # 5. Audit ledger integrity
            ok, errs = ledger.verify_chain(reload_from_disk=True)
            self.assertTrue(ok, f"Audit ledger verification failed: {errs}")
            self.assertEqual(len(ledger), 2)

    def test_perturbed_initial_state_contracts_to_golden_fixed_point(self) -> None:
        seed = build_je180_seed_state(self.graph, self.snap)
        perturbed = seed.with_updates(
            {
                "mdot_air_kg_s": 1.12,
                "eta_c_is": 0.65,
                "eta_t_is": 0.72,
                "N_des_rpm": 56000.0,
                "tip_clearance_hot_m": 0.00040,
                "turb_tip_clearance_hot_m": 0.00045,
                "A4_ngv_throat_m2": 0.00240,
            },
            graph=self.graph,
            provenance="perturbed_start_test",
        )
        res = run_fast_mda(perturbed, self.graph, gate_engine=self.engine, golden_snapshot=self.snap)
        self.assertTrue(res.converged)
        self.assertGreaterEqual(len(res.iterations), 3)
        self.assertLess(res.iterations[-1].residual_rel, res.iterations[0].residual_rel)
        self.assertLessEqual(res.final_residual_rel, 0.002)
        self.assertLess(res.elapsed_s, 2.0)
        self.assertEqual(res.gate_report.hard_block_passed, 102)
        self.assertEqual(res.final_state["total_hard_gates_failed_count"], res.gate_report.hard_block_failed)
        assert res.golden_regression is not None
        self.assertLessEqual(res.golden_regression.thrust_drift_pct, 0.5)
        self.assertLessEqual(res.golden_regression.tsfc_total_drift_pct, 0.5)

    def test_discrete_architectures_and_extreme_boundary_resilience(self) -> None:
        seed = build_je180_seed_state(self.graph, self.snap)

        # Radial & mixed-flow turbines populate all rad_* schema params cleanly (GATE-04-01 & GATE-04-03 PASS)
        for arch, z_rot in (("radial_inflow_1stage", 15), ("mixed_flow_1stage", 12)):
            with self.subTest(turbine_arch=arch):
                st = seed.with_updates(
                    {"turbine_arch_type": arch, "Z_rotor_blades": z_rot, "Z_ngv_vanes": 17},
                    graph=self.graph,
                )
                rr = run_fast_mda(st, self.graph, gate_engine=self.engine, validate_ranges=False)
                self.assertTrue(rr.converged)
                self.assertEqual(rr.gate_report.error_count, 0)
                self.assertTrue(rr.gate_report.by_id("GATE-04-01").passed)
                self.assertTrue(rr.gate_report.by_id("GATE-04-03").passed)
                self.assertIsNotNone(rr.final_state["rad_U4_over_C0"])
                self.assertIsNotNone(rr.final_state["rad_OD_casing_m"])

        # Pipe diffuser computes EQ-02-13 beta_pipe_rad cleanly (zero ERRORs); vaneless, gas foil, swirler PASS 102/102
        st_pipe = seed.with_updates({"comp_diffuser_type": "pipe", "VGR_meridional": 1.03}, graph=self.graph)
        rr_pipe = run_fast_mda(st_pipe, self.graph, gate_engine=self.engine, validate_ranges=False)
        self.assertEqual(rr_pipe.gate_report.error_count, 0)
        self.assertIsNotNone(rr_pipe.final_state["beta_pipe_rad"])

        # Gas foil thrust bearing (EQ-05-12, #025 Dt_imp=0.125):
        # At 800 N (high axial thrust ~530 N), foil capacity (~350 N) honestly FAILS GATE-05-10 with zero errors;
        # at micro scale (150 N, low axial load), foil capacity >= 1.5*F_axial_max and GATE-05-10 PASSES!
        st_foil_800 = seed.with_updates(
            {
                "bearing_arch_type": "gas_foil_oil_free_low_alt",
                "bearing_lube_system": "air_foil_oil_free",
                "bearing_lube_fuel_frac": 0.0,
                "bearing_mount_front_type": "metal_4land_spring_collar",
            },
            graph=self.graph,
        )
        rr_foil_800 = run_fast_mda(st_foil_800, self.graph, gate_engine=self.engine)
        self.assertEqual(rr_foil_800.gate_report.error_count, 0)
        self.assertIsNotNone(rr_foil_800.final_state["foil_thrust_load_cap_N"])
        self.assertFalse(rr_foil_800.gate_report.by_id("GATE-05-10").passed)

        st_foil_150 = st_foil_800.with_updates(
            {"F_sls_target_N": 150.0, "PR_c": 2.4, "Tt4_K": 1120.0},
            graph=self.graph,
        )
        rr_foil_scaled = run_fast_mda(
            st_foil_150, self.graph, gate_engine=self.engine, auto_scale_geometry=True, validate_ranges=False
        )
        # Dedicated oil-free thrust-runner housing (D_shaft_tunnel=46 mm) raises foil capacity >= 1.5*F_axial_max
        st_foil_runner = rr_foil_scaled.final_state.with_updates(
            {"D_shaft_tunnel_m": 0.046}, graph=self.graph, validate_ranges=False
        )
        rr_foil_150 = run_fast_mda(st_foil_runner, self.graph, gate_engine=self.engine, validate_ranges=False)
        self.assertEqual(rr_foil_150.gate_report.error_count, 0)
        self.assertTrue(rr_foil_150.gate_report.by_id("GATE-05-10").passed)

        # Extreme/infeasible flight & cycle states fail closed WITHOUT unhandled crashes, keeping state/report synced
        for label, upd in (
            ("high_alt_infeasible_D1t", {"alt_m": 12000.0, "M0": 0.8}),
            ("low_Tt4_high_PR", {"PR_c": 5.8, "Tt4_K": 750.0}),
            ("max_iters_1", {"coupled_mda_max_iters": 1}),
            ("premature_design_freeze", {"design_freeze_hitl_signoff_requested": True}),
        ):
            with self.subTest(boundary=label):
                st = seed.with_updates(upd, graph=self.graph, validate_ranges=False)
                rr = run_fast_mda(st, self.graph, gate_engine=self.engine, validate_ranges=False)
                self.assertEqual(rr.gate_report.overall_verdict, "REJECT")
                self.assertEqual(
                    rr.final_state["total_hard_gates_failed_count"],
                    rr.gate_report.hard_block_failed,
                )
                self.assertEqual(rr.final_state.state_sha256, rr.gate_report.state_sha256)

        # Non-JE-180 engine at F=800 N (PR_c=3.5) with golden_snapshot does not corrupt GATE-08-13
        st_diff = seed.with_updates({"PR_c": 3.5}, graph=self.graph)
        rr_diff = run_fast_mda(st_diff, self.graph, gate_engine=self.engine, golden_snapshot=self.snap, validate_ranges=False)
        self.assertTrue(rr_diff.gate_report.by_id("GATE-08-13").passed)

    def test_multiscale_20_to_2000_N_convergence_and_physical_scaling(self) -> None:
        seed = build_je180_seed_state(self.graph, self.snap)
        pipeline = FastMDAPipeline(self.graph, gate_engine=self.engine)

        prev_mdot = 0.0
        prev_d2 = 0.0
        prev_rpm = float("inf")

        scenarios = [
            (20.0, {"F_sls_target_N": 20.0, "PR_c": 2.6, "Tt4_K": 1080.0}),
            (150.0, {"F_sls_target_N": 150.0, "PR_c": 3.4, "Tt4_K": 1150.0}),
            (800.0, {"F_sls_target_N": 800.0, "PR_c": 4.5, "Tt4_K": 1200.0}),
            (2000.0, {"F_sls_target_N": 2000.0, "PR_c": 4.8, "Tt4_K": 1240.0}),
        ]
        for F_target, overrides in scenarios:
            with self.subTest(F_target_N=F_target):
                st = seed.with_updates(overrides, graph=self.graph, provenance=f"scale_{F_target}N")
                res = pipeline.solve(st, auto_scale_geometry=True, validate_ranges=False)
                self.assertTrue(res.converged, f"Failed to converge at {F_target} N")
                self.assertLess(res.elapsed_s, 2.0, f"Exceeded 2 s SLA at {F_target} N: {res.elapsed_s:.3f} s")
                self.assertEqual(res.gate_report.error_count, 0)
                fs = res.final_state
                rel_f_err = abs(float(fs["F_net_N"]) - F_target) / F_target
                self.assertLess(rel_f_err, 0.005)
                # Monotonic physical scaling across 20 -> 2000 N
                self.assertGreater(float(fs["mdot_air_kg_s"]), prev_mdot)
                self.assertGreater(float(fs["D2_imp_m"]), prev_d2)
                self.assertLess(float(fs["N_des_rpm"]), prev_rpm)
                prev_mdot = float(fs["mdot_air_kg_s"])
                prev_d2 = float(fs["D2_imp_m"])
                prev_rpm = float(fs["N_des_rpm"])

    def test_100pct_readonly_preservation_of_je180_papers_and_specs(self) -> None:
        before = compute_protected_tree_manifest(
            self.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )
        # Must cover all JE-180 files (including .html & OpenFOAM controlDict), docs/software_specs, and all 118+ PDFs
        self.assertGreater(len(before), 240)
        self.assertIn("cad/je180_3d_viewer.html", before)
        self.assertIn("cfd/openfoam/combustor_reacting/system/controlDict", before)

        # Execute full M1 workflow
        g = load_master_graph(self.graph.repo_root)
        snap = load_je180_golden_snapshot(self.graph.repo_root)
        seed = build_je180_seed_state(g, snap)
        eng = ASTGateEngine(g)
        with tempfile.TemporaryDirectory() as td:
            ledger = AuditLedger(Path(td) / "ro_check.jsonl", repo_root=g.repo_root)
            res = run_fast_mda(seed, g, gate_engine=eng, golden_snapshot=snap, audit_ledger=ledger)
            self.assertTrue(res.converged)

        after = compute_protected_tree_manifest(
            self.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )
        self.assertEqual(
            before,
            after,
            "Read-only protected file under JE-180, papers/, or docs/software_specs/ was modified!",
        )


if __name__ == "__main__":
    unittest.main()
