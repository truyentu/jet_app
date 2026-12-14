"""Mission and project lifecycle, with legacy file access trapped at the boundary."""
from contextlib import ExitStack, contextmanager
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtWidgets

from turbojet_studio.core.design_draft import DesignDraft, DesignMode
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.core.mission_spec import MissionSpec, OperatingPoint
from turbojet_studio.core.parameter_provenance import ParameterSource, get_locked_parameters, get_parameter_origin
from turbojet_studio.core.project_io import ProjectIntegrityError, load_project, save_project
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state
from turbojet_studio.ui.controller import StudioController


@contextmanager
def forbid_legacy():
    original = Path.open

    def checked(path, *args, **kwargs):
        if path.suffix == ".json" and {"cycle", "aero1d"}.intersection(path.parts):
            raise AssertionError("Unexpected legacy JSON read")
        return original(path, *args, **kwargs)

    with ExitStack() as stack:
        stack.enter_context(patch.object(Path, "open", checked))
        for module in ("solvers.je180_golden_adapter", "ui.controller"):
            for fn in ("load_je180_golden_snapshot", "build_je180_seed_state"):
                stack.enter_context(patch(f"turbojet_studio.{module}.{fn}", side_effect=AssertionError(fn)))
        yield


class ProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph()
        cls.factory = DesignFactory(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph)
        cls.mission = MissionSpec("Dự án mới", 800, 0.24, 0.75, 17.0,
                                  operating_points=(OperatingPoint("ground"),), notes="unit test")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "project.json"

    def test_mission_validation_and_roundtrip(self):
        self.assertEqual(MissionSpec.from_dict(self.mission.to_dict()), self.mission)
        for value in (True, 19.9, math.nan, math.inf, 2001, "300"):
            with self.assertRaises(ValueError):
                MissionSpec("test", value)
        for updates in (dict(project_name=" "), dict(od_max_m=0), dict(dry_mass_max_kg=-1),
                        dict(length_max_m=math.inf), dict(operating_points=(OperatingPoint("a"),) * 2),
                        dict(fuel_type="bad"), dict(operating_points=(None,))):
            with self.assertRaises(ValueError):
                replace(self.mission, **updates)
        with self.assertRaises(ValueError):
            OperatingPoint("x", mach=-1)

    def test_sparse_immutable_inputs_and_missing_requirements(self):
        draft = self.factory.from_mission(self.mission)
        self.assertEqual(draft.unresolved, self.graph.parameters.keys() - draft.inputs.keys())
        self.assertIn("F_net_N", draft.unresolved)
        self.assertNotIn("F_net_N", draft.inputs)
        with self.assertRaises(TypeError):
            draft.inputs["F_net_N"] = 0
        changed = draft.with_inputs({"PR_c": 4.0}, lock_keys=["PR_c"])
        self.assertEqual(changed.unresolved, draft.unresolved - {"PR_c"})
        self.assertEqual(DesignDraft.from_dict(changed.to_dict(), graph=self.graph), changed)
        for bad in (replace(draft, mission=None), DesignDraft(self.mission, inputs={"fuel_type": "Jet-A1"})):
            with self.assertRaisesRegex(ValueError, "Missing mandatory"):
                self.factory.materialize(bad)

    def test_clean_state_and_normalized_user_input(self):
        draft = self.factory.from_mission(self.mission, extra_inputs={"fuel_injection_type": "slinger_rotary"})
        state = self.factory.materialize(draft)
        self.assertEqual(state["fuel_injection_type"], "rotary_slinger")
        self.assertEqual(get_parameter_origin(state, "fuel_injection_type").source, ParameterSource.USER)
        self.assertEqual(get_parameter_origin(state, "OD_max_m").source, ParameterSource.MISSION)
        self.assertEqual(state["remote_3d_gates_pending_count"], 7)
        self.assertEqual(state["remote_3d_gates_passed_count"], 0)
        self.assertIsNone(state["turb_cfd_ngv_throat_err_pct"])
        self.assertTrue(state["design_state_immutable_ssot"] and state["llm_cad_geometry_upload_blocked"])
        for k in ("coupled_mda_converged", "cfd_run_completed", "remote_3d_fea_completed", "remote_ross_completed",
                  "hil_verification_completed", "qa_build_plate_zero_qualified", "ai_in_fadec_loop_allowed",
                  "in718_rotor_allowed", "llm_gate_self_approval_allowed", "llm_web_search_enabled"):
            self.assertIs(state[k], False, k)
        for unsafe in ({"in718_rotor_allowed": True}, {"cfd_run_completed": True}, {"OD_max_m": 0.22}):
            with self.assertRaises(ValueError):
                self.factory.from_mission(self.mission, extra_inputs=unsafe)

    def test_four_sizes_without_snapshot(self):
        with forbid_legacy():
            for thrust in (60, 300, 800, 1500):
                with self.subTest(thrust=thrust):
                    mission = self.mission if thrust == 800 else MissionSpec(str(thrust), thrust)
                    draft = self.factory.from_mission(mission)
                    s = self.factory.materialize(draft, pipeline=self.pipeline, run_initial_mda=True)
                    self.assertEqual(len(s), 690)
                    self.assertEqual(s.auxiliary_context["design_mode"], "blank_sheet")
                    self.assertEqual(s["turbine_arch_type"], "radial_inflow_1stage" if thrust == 60 else "axial_1stage")
                    self.assertTrue(s["coupled_mda_converged"])
                    self.assertAlmostEqual(s["F_net_N"], thrust, places=5)
                    self.assertEqual(get_locked_parameters(s), draft.locks)
                    self.assertEqual(s["remote_3d_gates_passed_count"], 0)
                    self.assertTrue(all(get_parameter_origin(s, k).source != ParameterSource.GOLDEN for k in s.values))
                    for k in draft.locks:
                        self.assertEqual(s[k], draft.inputs[k])
                        self.assertEqual(get_parameter_origin(s, k).source, ParameterSource.MISSION)

    def test_operating_point_and_geometry_lock(self):
        mission = replace(self.mission, operating_points=(OperatingPoint("cruise", role="check"),
                          OperatingPoint("main", 200, 0.1, 5)))
        draft = self.factory.from_mission(mission).with_inputs({"D2_imp_m": 0.155}, lock_keys={"D2_imp_m"})
        state = self.factory.materialize(draft, pipeline=self.pipeline, run_initial_mda=True)
        self.assertEqual([state[k] for k in ("alt_m", "M0", "delta_T_isa_K", "D2_imp_m")], [200, 0.1, 5, 0.155])

    def test_core_roundtrip_draft_then_solved(self):
        draft = self.factory.from_mission(self.mission)
        save_project(self.path, draft=draft)
        b = load_project(self.path, graph=self.graph)
        self.assertEqual(b.draft, draft)
        self.assertIsNone(b.current_state)
        solved = self.factory.materialize(draft, pipeline=self.pipeline, run_initial_mda=True)
        saved = save_project(self.path, current_state=solved, draft=draft)
        loaded = load_project(self.path, graph=self.graph)
        self.assertEqual(loaded, saved)
        self.assertEqual(loaded.current_state, solved)
        self.assertEqual(get_locked_parameters(loaded.current_state), draft.locks)
        self.assertEqual(loaded.current_state.to_canonical_dict(), solved.to_canonical_dict())

    def test_legacy_and_raw_state(self):
        state = self.factory.from_je180()
        self.assertEqual(state.state_sha256, build_je180_seed_state(self.graph).state_sha256)
        self.path.write_text(state.to_json(), encoding="utf-8")
        b = load_project(self.path, graph=self.graph)
        self.assertEqual(b.design_mode, DesignMode.LEGACY_JE180)
        self.assertEqual(b.current_state, state)
        save_project(self.path, b)
        self.assertEqual(load_project(self.path, graph=self.graph), b)

    def test_tamper_both_layers(self):
        state = self.factory.materialize(self.factory.from_mission(self.mission))
        save_project(self.path, current_state=state)
        raw = self.path.read_bytes()
        self.assertIn(b"unit test", raw)
        self.path.write_bytes(raw.replace(b"unit test", b"unit Test", 1))
        with self.assertRaisesRegex(ProjectIntegrityError, "bundle_sha256"):
            load_project(self.path, graph=self.graph)
        data = json.loads(raw)
        del data["bundle_sha256"]
        data["current_state"]["values"]["PR_c"] = 3.99
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        data["bundle_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
        for invalid in (data, data["current_state"]):
            self.path.write_text(json.dumps(invalid), encoding="utf-8")
            with self.assertRaisesRegex(ProjectIntegrityError, "state_sha256"):
                load_project(self.path, graph=self.graph)

    def test_session_actions_and_failed_open_preserves_active_state(self):
        from turbojet_studio.ui.main_window import TurbojetMainWindow

        with forbid_legacy():
            ctrl = StudioController(graph=self.graph, design_mode=DesignMode.BLANK_SHEET, mission_spec=self.mission)
            win = TurbojetMainWindow(controller=ctrl, requested_backend="offscreen_multiview_png")
            self.addCleanup(win.close)
            win.resize(1280, 690)
            win.show()
            self.app.processEvents()
            with (patch.object(QtWidgets.QInputDialog, "getText", return_value=("Small project", True)),
                  patch.object(QtWidgets.QInputDialog, "getDouble", return_value=(60.0, True))):
                win._act_new_blank.trigger()
            self.assertTrue(ctrl.wait_for_idle())
            self.app.processEvents()
            original = ctrl.state
            self.assertAlmostEqual(original["F_net_N"], 60)
            self.assertIn("Design Freeze: BLOCKED", win._kpi_labels["verdict"].text())
            with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
                win._act_save_project.trigger()
            ctrl.new_blank_sheet_project(self.mission, run_solve=False)
            with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
                win._act_open_project.trigger()
            self.assertEqual(ctrl.state, original)
            self.assertEqual(ctrl.mission_spec.project_name, "Small project")
            self.assertEqual(win.gate_inspector.verification_summary, ctrl.verification_summary)
            self.path.write_bytes(b"{}")
            with self.assertRaises(ProjectIntegrityError):
                ctrl.load_project_file(self.path)
            self.assertEqual(ctrl.state, original)

    def test_controller_new_800_and_reopen(self):
        legacy = StudioController(graph=self.graph)
        self.assertEqual(legacy.design_mode, DesignMode.LEGACY_JE180)
        self.assertNotEqual(legacy.state["OD_max_m"], self.mission.od_max_m)
        with forbid_legacy():
            ctrl = StudioController(graph=self.graph, design_mode=DesignMode.BLANK_SHEET, mission_spec=self.mission)
            self.assertIsNone(ctrl.golden_snapshot)
            ctrl.apply_thrust_preset(800)
            self.assertTrue(ctrl.wait_for_idle())
            self.app.processEvents()
            self.assertTrue(ctrl.state["coupled_mda_converged"])
            self.assertEqual(ctrl.state["OD_max_m"], self.mission.od_max_m)
            ctrl.save_project_file(self.path)
            legacy.load_project_file(self.path)
            self.assertEqual(legacy.state, ctrl.state)
            self.assertEqual(legacy.design_mode, DesignMode.BLANK_SHEET)
            self.assertEqual(legacy.mission_spec, self.mission)
            self.assertEqual(get_locked_parameters(legacy.state), get_locked_parameters(ctrl.state))
            self.assertEqual(ctrl.ledger.entries[-1].event_type, "SAVE_PROJECT")
            self.assertEqual(legacy.ledger.entries[-1].event_type, "LOAD_PROJECT")
            legacy.new_blank_sheet_project(MissionSpec("next", 300), run_solve=False)
            legacy.apply_thrust_preset(800, run_solve=False)
            self.assertEqual(legacy.design_mode, DesignMode.BLANK_SHEET)
            self.assertEqual(legacy.state["F_sls_target_N"], 800)
