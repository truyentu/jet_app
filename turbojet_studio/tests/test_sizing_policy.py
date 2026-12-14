"""Protected geometry, manual ownership and mission approval through the Qt worker."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import (
    ParameterSource, get_locked_parameters, get_parameter_origin,
)
from turbojet_studio.llm.mission_brief_and_narrator import MissionBriefTranslator
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, run_fast_mda
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.spec_editor import SpecEditorWidget


class TestSizingPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.graph = load_master_graph()
        cls.seed = build_je180_seed_state(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph)

    def locked_solve(self, **updates):
        state = apply_parameter_updates(
            self.seed, updates, graph=self.graph, source=ParameterSource.USER,
            writer="editor", lock_keys=updates,
        )
        result = self.pipeline.solve(state, auto_scale_geometry=True)
        for k, v in updates.items():
            self.assertEqual(result.final_state[k], v)
            self.assertEqual(get_parameter_origin(result.final_state, k), get_parameter_origin(state, k))
        return result

    def test_auto_scale_preserves_locked_od(self):
        state = self.locked_solve(OD_max_m=0.235).final_state
        self.assertEqual(get_parameter_origin(state, "D2_imp_m").source, ParameterSource.AUTO_SIZING)
        self.assertEqual(get_parameter_origin(state, "F_net_N").source, ParameterSource.MDA)

    def test_auto_scale_preserves_locked_d2(self):
        state = self.locked_solve(D2_imp_m=0.155).final_state
        self.assertEqual(state["diffuser_vane_length_LB_m"], 0.47 * 0.155)

    def test_auto_scale_preserves_locked_turb_diameter(self):
        self.locked_solve(D_turb_mean_m=0.129)

    def test_infeasible_od_not_silently_expanded(self):
        result = self.locked_solve(OD_max_m=0.055)
        self.assertGreater(result.final_state["D_case_in_m"], result.final_state["OD_max_m"])
        statuses = {r.gate_id: r.status for r in result.gate_report.results}
        self.assertEqual(statuses["GATE-03-01"], "FAIL")

    def test_disable_sizing_and_protect_iterative_and_bulk_writes(self):
        seed = self.seed.with_updates({"F_sls_target_N": 350.0}, graph=self.graph)
        keys = frozenset({"pi_inlet", "mdot_air_kg_s", "eta_c_is"})
        result = run_fast_mda(
            seed, self.graph, policy=SolvePolicy(optimizer_keys=keys, allow_auto_sizing=False),
            auto_scale_geometry=True, validate_ranges=False,
        )
        for name in keys | {"D2_imp_m", "OD_max_m"}:
            self.assertEqual(result.final_state[name], seed[name])

    def test_spec_editor_locks_only_dirty_inputs_and_preset_resets(self):
        controller = StudioController(graph=self.graph)
        editor = SpecEditorWidget(self.graph)
        editor.set_state(controller.state)
        editor.set_auto_scale_geometry(True)
        editor.set_bus_value("F_sls_target_N", 350.0)
        controller.request_fast_mda_solve(editor.collect_edited_updates(), auto_scale_geometry=True)
        self.assertTrue(controller.wait_for_idle())
        self.app.processEvents()
        self.assertIsNotNone(controller.latest_result)
        self.assertEqual(get_locked_parameters(controller.state), {"F_sls_target_N"})
        self.assertNotEqual(controller.state["OD_max_m"], self.seed["OD_max_m"])
        editor.set_state(controller.state)
        editor.set_bus_value("D_turb_mean_m", 0.092)
        editor.set_bus_value("OD_max_m", 0.16)
        controller.request_fast_mda_solve(editor.collect_edited_updates(), auto_scale_geometry=True)
        self.assertTrue(controller.wait_for_idle())
        self.app.processEvents()
        self.assertEqual(controller.state["D_turb_mean_m"], 0.092)
        self.assertEqual(controller.state["OD_max_m"], 0.16)
        self.assertEqual(get_parameter_origin(controller.state, "OD_max_m").source, ParameterSource.USER)
        self.assertIn("D_turb_mean_m", get_locked_parameters(controller.state))
        preset = controller.apply_thrust_preset(150.0, run_solve=False)
        self.assertFalse(get_locked_parameters(preset))
        self.assertEqual(get_parameter_origin(preset, "F_sls_target_N").source, ParameterSource.PRESET)
        editor.close()

    def test_sprint_1_acceptance_demo(self):
        controller = StudioController(graph=self.graph)
        translator = MissionBriefTranslator(
            self.graph, pipeline=FastMDAPipeline(self.graph, golden_snapshot=controller.golden_snapshot),
            gate_engine=controller.gate_engine, local_rag=controller.rag_engine, hitl_guard=controller.hitl_guard,
        )
        _, parsed, cards, *_ = translator.translate_and_preview(
            "Thiết kế turbojet 350 N, OD tối đa 160 mm, độ cao 2 km, Mach 0,5, hệ phun slinger, vật liệu MAR-M247",
            state=controller.state,
        )
        self.assertEqual(parsed.explicit_user_keys, {
            "F_sls_target_N", "OD_max_m", "alt_m", "M0", "fuel_injection_type", "turbine_rotor_material",
        })
        card, = cards
        preview = card.what_if_preview
        self.assertTrue(preview["evaluated"], preview["error_detail"])
        self.assertTrue(card.auto_scale_geometry)
        self.assertEqual(card.parameter_updates_dict()["fuel_injection_type"], "rotary_slinger")
        approved = controller.approve_hitl_card(card.card_id)
        self.assertEqual(approved.solve_policy, card.solve_policy)
        self.assertTrue(controller.wait_for_idle(15000))
        self.app.processEvents()
        result = controller.latest_result
        self.assertIsNotNone(result)
        state = result.final_state
        self.assertEqual(get_locked_parameters(state), parsed.explicit_user_keys)
        for key, value in {
            "OD_max_m": 0.160, "fuel_injection_type": "rotary_slinger", "F_sls_target_N": 350.0,
            "alt_m": 2000.0, "M0": 0.5, "turbine_rotor_material": "MAR_M247_cast_HIP",
        }.items():
            self.assertEqual(state[key], value)
            origin = get_parameter_origin(state, key)
            self.assertEqual(origin.source, ParameterSource.MISSION)
            self.assertTrue(origin.locked)
        self.assertEqual(preview["converged"], result.converged)
        self.assertEqual(preview["hard_block_failed_after"], result.gate_report.hard_block_failed)
        self.assertEqual(preview["verdict_after"], result.gate_report.overall_verdict)
        self.assertEqual(preview["F_net_after_N"], round(state["F_net_N"], 1))
        self.assertEqual(preview["tsfc_after"], round(state["tsfc_total_tank_kg_N_h"], 5))
        self.assertEqual(preview["dry_mass_after_kg"], round(state["engine_dry_mass_total_kg"], 2))
        self.assertEqual(preview["sm_after_pct"], round(state["SM_0D_pct"], 2))
