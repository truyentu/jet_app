"""Offscreen interactions. All CAE, bench and build records here are synthetic fixtures."""
import json
import os
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtWidgets as W
from PySide6.QtTest import QTest

from ..core.design_draft import DesignMode
from ..core.design_factory import DesignFactory
from ..core.master_graph_loader import CANONICAL_BUS_VARS
from ..core.mission_spec import MissionSpec, OperatingPoint
from ..core.parameter_provenance import get_parameter_origin, ParameterSource
from ..core.project_io import ProjectIntegrityError, save_project
from ..geometry import parametric_provider
from ..manufacturing import build_geometry_chain, ReleaseBlockedError
from ..manufacturing.inspection_plan import BUILD_KEYS
from ..remote.contract_profiles import MissionContractProfile
from ..remote.result_manifest_v2 import pack_results_bundle_v2, REPORT_PATHS
from ..solvers.fast_pipeline import FastMDAPipeline
from ..ui.controller import StudioController
from ..ui.main_window import TurbojetMainWindow
from ..ui.mission_editor_dialog import MissionEditorDialog
from ..ui.architecture_and_sizing_dialogs import ArchitectureDialog, SizingReviewDialog
from ..ui.guided_workflow_dialog import GuidedWorkflowDialog
from ..ui.geometry_issues_dialog import GeometryIssuesDialog
from ..ui.release_dialogs import QualificationEvidenceDialog, ReleaseReviewDialog, JobHistoryDialog
from .cae_fixtures import cfd
from .test_guided_workflow_and_end_to_end_release import fixture_catalog, synthetic_reports
from .test_remote_m4 import _valid_qa_hil_evidence


class SprintOne(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        cls.factory = DesignFactory()
        cls.graph = cls.factory.graph

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def controller(self, mission=None, **kwargs):
        c = StudioController(graph=self.graph, design_mode=DesignMode.BLANK_SHEET,
                             mission_spec=mission or MissionSpec("test", 300), **kwargs)
        self.addCleanup(c.cleanup_session_staging)
        return c

    def window(self, controller=None):
        win = TurbojetMainWindow(controller=controller, requested_backend="offscreen_multiview_png")
        self.addCleanup(win.close)
        win.resize(1280, 690)
        win.show()
        self.app.processEvents()
        return win

    def finish(self, c):
        self.assertTrue(c.wait_for_idle(20000))
        self.app.processEvents()
        self.assertFalse(c.is_solving)
        self.assertIsNotNone(c.latest_result)

    def dispatch(self, c):
        errors = []
        c.validation_error.connect(errors.append)
        job = c.export_remote_job_bundle(self.root/"dispatch.zip", engineer_id="TestEngineer", hitl_approved=True)
        self.assertIsNotNone(job, errors)
        return job

    def test_mission_bus_and_explicit_sizing_target(self):
        dlg = MissionEditorDialog()
        dlg.project_name.setText("Multipoint")
        dlg.thrust.setValue(299)
        for key, value in (("dry_mass_max_kg", "7"), ("od_max_m", "0.17")):
            check, field = dlg.constraints[key]
            check.setChecked(True)
            field.setText(value)
        dlg.add_point(OperatingPoint("design", required_thrust_N=299))
        dlg.add_point(OperatingPoint("cruise", 500, .2, role="cruise"))
        mission = dlg.mission_spec()
        self.assertEqual((mission.od_max_m, mission.dry_mass_max_kg), (.17, 7))
        self.assertEqual(len(mission.operating_points), 2)
        c = self.controller(mission, extra_inputs={"D_case_in_m": .134})
        win = self.window(c)
        editor = MissionEditorDialog(c.mission_spec)
        editor.notes.setPlainText("Updated")
        c.update_mission_spec(editor.mission_spec(), run_solve=False)
        win.spec_editor.set_auto_scale_geometry(False)
        win.spec_editor.set_bus_value("F_sls_target_N", 300)
        win.spec_editor._solve_btn.click()
        self.finish(c)
        self.assertEqual(c.mission_spec.sizing_point.required_thrust_N, 300)
        self.assertEqual(c.mission_spec.notes, "Updated")
        self.assertEqual(MissionSpec.from_dict(c.state.auxiliary_context["mission_spec"]), c.mission_spec)
        self.assertEqual(self.dispatch(c).contract, MissionContractProfile(c.state, c.mission_spec).to_dict())
        c.apply_thrust_preset(150, run_solve=False)
        self.assertEqual(c.mission_spec.sizing_point.required_thrust_N, 150)
        win.spec_editor.set_bus_value("OD_max_m", .165)
        win.spec_editor._fuel.setCurrentText("SAF")
        win.spec_editor._solve_btn.click()
        self.finish(c)
        self.assertEqual((c.mission_spec.od_max_m, c.mission_spec.fuel_type), (.165, "SAF"))
        c.save_project_file(self.root/"mission.json")

    def test_new_and_edit_actions_use_mission_editor(self):
        win = self.window()
        opened = []
        def inspect():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, MissionEditorDialog):
                opened.append(dialog.tabs.count())
            dialog.reject()
        for action in (win._act_new_blank.trigger, win._act_edit_mission.trigger, win.spec_editor.mission_button.click):
            QtCore.QTimer.singleShot(10, inspect)
            action()
        self.assertEqual(opened, [3, 3, 3])
        self.assertEqual(win.controller.design_mode, DesignMode.LEGACY_JE180)

    def test_architecture_and_sizing(self):
        c = self.controller()
        dlg = ArchitectureDialog(c)
        updates = {"turbine_arch_type": "radial_inflow_1stage", "comp_diffuser_type": "pipe"}
        for k, v in updates.items():
            dlg.combos[k].setCurrentText(v)
        dlg.accept()
        self.finish(c)
        review = SizingReviewDialog(c)
        self.assertIn("Catalog", review.details.toPlainText())
        self.assertGreater(review.table.rowCount(), 32)
        for k, v in updates.items():
            self.assertEqual(c.state[k], v)
            self.assertEqual(get_parameter_origin(c.state, k).source, ParameterSource.USER)
        self.assertIn("APPLY_ARCHITECTURE_UPDATES", [e.event_type for e in c.ledger.entries])
        with self.assertRaises(ValueError):
            c.apply_architecture_updates({"turbine_rotor_material": "IN718_PROHIBITED_HOT_ROTOR"})

    def test_bus_context_provenance(self):
        c = self.controller()
        win = self.window(c)
        ed = win.spec_editor
        self.assertEqual((ed.bus_row_count, ed._table.columnCount()), (32, 3))
        self.assertEqual(ed.bus_variable_names, CANONICAL_BUS_VARS)
        row = ed._row_index["PR_c"]
        item = ed._table.item(row, 0)
        for value in (True, False):
            def choose_toggle():
                menu = self.app.activePopupWidget()
                menu.setActiveAction(menu.actions()[0])
                QTest.keyClick(menu, QtCore.Qt.Key_Return)
            QtCore.QTimer.singleShot(20, choose_toggle)
            ed._table.customContextMenuRequested.emit(ed._table.visualItemRect(item).center())
            self.assertEqual(get_parameter_origin(c.state, "PR_c").locked, value)
            self.assertFalse(item.icon().isNull())
            for text in ("Source:", "Writer:", "Revision:", f"Locked: {value}"):
                self.assertIn(text, item.toolTip())
            self.assertEqual(ed.collect_edited_updates(), {})
        with self.assertRaisesRegex(ValueError, "Edit Mission"):
            c.set_parameter_locks(unlock_keys=["F_sls_target_N"])
        self.assertEqual(c.ledger.entries[-1].event_type, "SET_PARAMETER_LOCKS")

    def test_stage_navigation_and_actions(self):
        c = self.controller()
        win = self.window(c)
        stages = c.workflow_stages()
        for stage in stages:
            dialog = GuidedWorkflowDialog(stage, win)
            self.assertTrue(dialog.buttons)
            self.assertEqual(dialog.inputs.rowCount(), len(stage.required_inputs))
        failed = next(s for s in stages if s.errors)
        dialog = GuidedWorkflowDialog(failed, win)
        dialog.show()
        self.app.processEvents()
        rect = dialog.issues.visualItemRect(dialog.issues.item(0))
        QTest.mouseClick(dialog.issues.viewport(), QtCore.Qt.LeftButton, pos=rect.center())
        self.assertEqual(win.gate_inspector._table.currentRow(),
                         win.gate_inspector._row_by_gate_id[failed.errors[0].split()[0]])
        GuidedWorkflowDialog(stages[4], win).buttons["Open Component Spec"].click()
        self.assertIs(win.center_tabs.currentWidget(), win.component_spec)
        GuidedWorkflowDialog(stages[5], win).buttons["Open Mechanical/Thermal Gates"].click()
        self.assertTrue(all(k.startswith("GATE-05") for k in win.gate_inspector.visible_gate_ids()))

    def test_envelope_preview_and_reset(self):
        c = self.controller(MissionSpec("Check", 300, operating_points=(
            OperatingPoint("flight", 1500, .4, required_thrust_N=120, role="cruise"),)))
        win = self.window(c)
        backend = win.viewport_3d._fallback_lbl.text()
        c.request_fast_mda_solve({"D_case_in_m": .10})
        self.finish(c)
        win._show_plots(True)
        plots = win.pareto_plots
        table = plots._envelope_table
        ids = [table.item(i, 0).text() for i in range(table.rowCount())]
        self.assertEqual(ids.count("flight"), 1)
        self.assertIn("CP1_SLS_100pct", ids)
        self.assertEqual(table.item(ids.index("flight"), 1).text(), "1500")
        self.assertEqual(plots.station_table_row_count, 6)
        assembly = parametric_provider.get(c.state)
        self.assertTrue(assembly.validation.interference_warnings)
        dialog = GeometryIssuesDialog(c.state)
        report = dialog.details.toPlainText()
        for text in (*assembly.validation.blocking_reasons, *assembly.validation.interference_warnings,
                     assembly.geometry_sha256, "2-manifold"):
            self.assertIn(text, report)
        self.assertEqual(win.viewport_3d._fallback_lbl.text(), backend)
        for widget in (win.viewport_3d, win.blueprint_2d):
            self.assertIn("INTERFERENCE", widget._geometry_badge.text())
        for reset in (lambda: c.new_blank_sheet_project(MissionSpec("other", 60), run_solve=False),
                      c.load_golden_je180):
            plots._pareto_canvas.set_pareto_candidates([object()])
            reset()
            self.assertFalse(plots._pareto_canvas._pareto_candidates)
            self.assertFalse(plots.convergence_records)
            self.assertFalse(c.history)

    def test_workspace_receipts_and_fresh_controller(self):
        win = self.window()
        self.assertIn("v1.0", win._act_export_bundle.text())
        c = win.controller
        c.new_blank_sheet_project(MissionSpec("Dispatch", 300), run_solve=False, extra_inputs={"D_case_in_m": .130})
        c.request_fast_mda_solve()
        self.finish(c)
        self.assertIn("v2.0", win._act_export_bundle.text())
        self.assertIn("MissionContractProfile", win.export_bundle_button.toolTip())
        job = self.dispatch(c)
        folder = self.root/"project"
        c.save_project_folder(folder)
        win.close()
        restored = self.controller()
        restored.open_project_folder(folder)
        self.assertEqual(restored._v2_jobs[job.identity.job_id], job)
        history = JobHistoryDialog(restored)
        self.assertEqual(history.table.item(0, 0).text(), "LIVE")
        zip_path = self.root/"results.zip"
        pack_results_bundle_v2(zip_path, job.identity, {REPORT_PATHS[-1]: cfd(job)})
        result = restored.import_remote_3d_results(zip_path)
        self.assertEqual(result.audit_report.passed_count, 1)
        restored.set_parameter_locks(lock_keys=["PR_c"])
        history = JobHistoryDialog(restored)
        self.assertEqual(history.table.item(0, 0).text(), "STALE")
        self.assertIsNone(restored.import_remote_3d_results(zip_path))
        restored.save_project_folder(folder)
        (folder/"analyses/v2_job_receipts.json").write_text("[]")
        with self.assertRaises(ProjectIntegrityError):
            restored.open_project_folder(folder)

    def test_release_requires_verified_build_and_signed_bench(self):
        # Start with unrelated prerequisite inspections from the existing S7 protocol.
        # No preprint, qualification, remote result, or freeze flag is seeded.
        cat = fixture_catalog()
        mission = MissionSpec("Test only", 300, operating_points=(OperatingPoint("cold", delta_isa_K=-32),))
        draft = self.factory.from_mission(mission, extra_inputs=dict(
            turbine_arch_type="axial_1stage", shaft_bearing_span_m=.147, bleed_comp_seal_leak_frac=.0075,
            comp_tip_cl_cold_inducer_m=.00027, turb_tip_cl_cold_radial_m=.00029, D_case_in_m=.128,
            bearing_lube_fuel_frac=.08, vaporizer_tube_id_m=.006))
        pipeline = FastMDAPipeline(self.graph, catalog_repository=cat)
        seed = self.factory.materialize(draft, pipeline=pipeline)
        solved = pipeline.solve(seed).final_state
        screened = solved.with_updates(dict(campbell_2x_strut_checked=True, rpm_emi_shielding_verified=True,
            dfam_overhang_lt45_area_pct=.2, dfam_sealed_powder_cavities_count=0,
            dfam_vaporizer_powder_escape_verified=True, master_graph_pdf_coverage_pct=100.,
            llm_citation_grounding_rate_pct=100., llm_rag_sha256_verified_pct=100.,
            golden_je180_tests_passed_count=27), graph=self.graph, provenance="SYNTHETIC TEST")
        save_project(self.root/"fixture.json", current_state=screened, draft=draft)
        c = self.controller(catalog_repository=cat)
        c.load_project_file(self.root/"fixture.json")
        win = self.window(c)
        job = self.dispatch(c)
        remote = self.root/"remote.zip"
        pack_results_bundle_v2(remote, job.identity, synthetic_reports(job))
        self.assertEqual(c.import_remote_3d_results(remote).audit_report.passed_count, 7)
        blocked = ReleaseReviewDialog(c)
        self.assertTrue(blocked.blockers)
        self.assertFalse(blocked.release.isEnabled())
        self.assertIn("qa_ngv_coldflow_bench_verified", blocked.details.toPlainText())
        evidence = self.root/"bench.json"
        records = {k: dict(passed=True, reference="TEST-"+k) for k in (
            "inherent_strain_cantilever_calibrated", "qa_ngv_coldflow_bench_verified",
            "qa_open_combustor_lightoff_verified")}
        evidence.write_text(json.dumps(records))
        bench = QualificationEvidenceDialog(c)
        bench.engineer.setText("TestEngineer")
        bench.path.setText(str(evidence))
        bench.request.setChecked(True)
        with patch.object(W.QMessageBox, "warning") as warning:
            bench.accept()
            warning.assert_called_once()
        self.assertFalse(c.state["mrr_freeze_requested"])
        bench.signed.setChecked(True)
        bench.accept()
        self.assertTrue(c.state["mrr_freeze_requested"])
        chain = build_geometry_chain(c.state, graph=c.graph, catalog_repository=cat)
        report, source = self.root/"report.json", self.root/"test.bin"
        source.write_bytes(b"synthetic test only")
        params = {k: c.state[k] for k in BUILD_KEYS}
        build = dict(build_file_sha256=sha256(source.read_bytes()).hexdigest(),
                     geometry_sha256=chain.manufacturing.geometry_sha256,
                     extracted_build_params=params, gcode_runtime_write_locked=True)
        invalid = dict(build, extracted_build_params=dict(params, lpbf_laser_power_W=-1))
        self.assertIsNone(c.request_fast_mda_solve({"qa_preprint_buildfile_audit_passed": True}))
        report.write_text(json.dumps(invalid))
        with self.assertRaisesRegex(ValueError, "diff failed"):
            c.review_build_file(report, source, engineer_id="TestEngineer")
        self.assertFalse(c.state["qa_preprint_buildfile_audit_passed"])
        self.assertFalse(any(e.event_type == "MRR_BUILD_REVIEW" for e in c.ledger.entries))
        with self.assertRaises(ReleaseBlockedError):
            c.export_manufacturing_package(self.root/"blocked", draft=False)
        report.write_text(json.dumps(build))
        with (patch.object(W.QFileDialog, "getOpenFileName", side_effect=[(str(report), ""), (str(source), "")]),
              patch.object(W.QInputDialog, "getText", return_value=("TestEngineer", True)),
              patch.object(W.QMessageBox, "warning") as warning):
            win._review_build_file()
            warning.assert_not_called()
        self.assertTrue(c.state["qa_preprint_buildfile_audit_passed"])
        self.assertTrue(c.state["lpbf_gcode_runtime_write_locked"])
        gates = c.sign_design_freeze_hitl(engineer_id="TestEngineer", qa_hil_evidence=_valid_qa_hil_evidence())
        self.assertEqual(gates.overall_verdict, "ACCEPT", c.design_freeze_readiness().summary)
        self.assertEqual(c.ledger.entries[-1].event_type, "MRR_BUILD_REVIEW")
        review = ReleaseReviewDialog(c)
        self.assertFalse(review.blockers, review.blockers)
        self.assertTrue(review.release.isEnabled())
        review.release.click()
        self.assertEqual(review.mode, "release")
        package = c.export_manufacturing_package(self.root/"released", draft=False)
        self.assertTrue(package.verify())
        self.assertEqual(package.status, "RELEASED_FOR_MANUFACTURING")

    def test_layout(self):
        win = self.window(self.controller())
        for width, height in ((1280, 690), (1280, 720), (1366, 768)):
            win.resize(width, height)
            for index in range(4):
                win.center_tabs.setCurrentIndex(index)
                self.app.processEvents()
                self.assertLessEqual(win.height(), height)
                self.assertLessEqual(win.width(), width)
                self.assertLess(win.statusBar().geometry().bottom(), height)
                self.assertTrue(win.statusBar().isVisible())
            self.assertEqual([win.center_tabs.tabText(i) for i in range(win.center_tabs.count())],
                             ["3D Viewport", "MDA && Stations", "2D Blueprint", "Specs && Mfg (690)"])
            self.assertFalse(win.center_tabs.tabBar().usesScrollButtons())
            self.assertLessEqual(win._workflow_bar.height(), 28)
            self.assertEqual(win.data_gap_bar.badge_count, 20)
            self.assertEqual(win.component_spec.total_parameter_rows, 690)
            self.assertGreaterEqual(win.component_spec._search_edit.width(), 135)
