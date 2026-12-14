"""UI Sprint 2 (UI-08..UI-15) headless PySide6 verification suite.

Covers:
  - Lazy-loading guarantees & strict layout invariants (4 tabs, 32x3 bus, 690 rows,
    1280x690 & 1366x768 StatusBar visibility)
  - UI-08: COTS Catalog & Process-Specific Material Browser (`NO_FEASIBLE_COMPONENT`,
    rejection reasons, `PENDING_VERIFICATION`, IN718 lock, temperature domain)
  - UI-09: Component Maps Viewer & Tabular JSON Importer + Reset Analytical
  - UI-10: Quasi-3D Throughflow & Air/Thermal Network with 0-900 s Heat-Soak Curve
  - UI-11: Detailed 7-Gate CAE Evidence Viewer (V2 JobIdentity, Campbell, ROSS, CFD)
  - UI-12/13: Dynamic BOM, Hot->Cold->Mfg Chain, Viewport3D Stage Selector & As-Built CMM
  - UI-14: MDO Settings, Pareto Candidate Selection, Calibration Manager (Apply/Rollback),
    and Workspace Revision Compare Dialog
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import patch
from ..core.parameter_provenance import (get_locked_parameters, get_parameter_origin,
                                         compute_input_contract_sha256, ParameterSource)
from ..solvers.fast_pipeline import FastMDAPipeline
from PySide6 import QtCore, QtWidgets as W

from ..core.design_draft import DesignMode
from ..core.design_factory import DesignFactory
from ..core.master_graph_loader import CANONICAL_BUS_VARS
from ..core.mission_spec import MissionSpec, OperatingPoint
from ..remote.result_manifest_v2 import REPORT_PATHS, pack_results_bundle_v2
from ..solvers.maps import MapRepository, MapSource, TabularCompressorMap, TabularTurbineMap
from ..ui.controller import StudioController
from ..ui.main_window import TurbojetMainWindow
from .cae_fixtures import cfd
from .test_guided_workflow_and_end_to_end_release import fixture_catalog, synthetic_reports


_LAZY_SPRINT2_MODULES = (
    "turbojet_studio.ui.catalog_material_panel",
    "turbojet_studio.ui.component_maps_panel",
    "turbojet_studio.ui.physics_networks_panel",
    "turbojet_studio.ui.cae_evidence_dialog",
    "turbojet_studio.ui.manufacturing_panels",
    "turbojet_studio.ui.advanced_tools_dialogs",
)


class UISprint2TechnicalScreensTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = W.QApplication.instance() or W.QApplication([])
        cls.factory = DesignFactory()
        cls.graph = cls.factory.graph

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _blank_controller(self, mission: MissionSpec | None = None, **kwargs) -> StudioController:
        c = StudioController(
            graph=self.graph,
            design_mode=DesignMode.BLANK_SHEET,
            mission_spec=mission or MissionSpec("Sprint2Test", 300.0),
            **kwargs,
        )
        self.addCleanup(c.cleanup_session_staging)
        return c

    def _window(self, controller: StudioController | None = None) -> TurbojetMainWindow:
        win = TurbojetMainWindow(controller=controller, requested_backend="offscreen_multiview_png")
        self.addCleanup(win.close)
        win.resize(1280, 690)
        win.show()
        self.app.processEvents()
        return win

    def _finish_solve(self, c: StudioController, timeout_ms: int = 20_000) -> None:
        self.assertTrue(c.wait_for_idle(timeout_ms))
        self.app.processEvents()
        self.assertFalse(c.is_solving)

    def test_01_lazy_loading_and_layout_invariants(self) -> None:
        win = self._window()
        # Verify UI Sprint 2 heavy widgets are strictly lazy (not instantiated on cold start)
        self.assertIsNone(win.pareto_plots.component_maps_widget)
        self.assertIsNone(win.pareto_plots.throughflow_widget)
        self.assertIsNone(win.pareto_plots.air_thermal_widget)
        self.assertIsNone(win.component_spec.catalog_browser_widget)
        self.assertIsNone(win.component_spec.bom_chain_widget)
        for mod_name in _LAZY_SPRINT2_MODULES:
            self.assertNotIn(mod_name, sys.modules, f"Module {mod_name} should remain lazily unloaded at startup")

        # Core invariants: 4 center tabs, no scroll buttons, 32x3 bus, 690 rows, 104 in sub 07, search >= 135px
        self.assertEqual(win.center_tabs.count(), 4)
        self.assertFalse(win.center_tabs.tabBar().usesScrollButtons())
        self.assertEqual(
            [win.center_tabs.tabText(i) for i in range(4)],
            ["3D Viewport", "MDA && Stations", "2D Blueprint", "Specs && Mfg (690)"],
        )
        self.assertEqual(win.spec_editor.bus_row_count, 32)
        self.assertEqual(win.spec_editor.bus_variable_names, CANONICAL_BUS_VARS)
        self.assertEqual(win.spec_editor.collect_edited_updates(), {})
        self.assertEqual(win.component_spec.total_parameter_rows, 690)
        win.component_spec.set_subsystem_filter("07_dfam_mfg_qa")
        self.assertEqual(win.component_spec.visible_row_count(), 104)
        win.component_spec.set_subsystem_filter("ALL")
        search = win.component_spec.findChild(W.QLineEdit, "ComponentSpecSearchEdit")
        self.assertIsNotNone(search)
        self.assertGreaterEqual(search.minimumWidth(), 135)
        self.assertEqual(len(win.data_gap_bar._gaps), 20)
        self.assertEqual(len(win._workflow_bar.buttons), 12)
        self.assertLessEqual(win._workflow_bar.height(), 28)

        # Verify StatusBar unclipped at both 1280x690 and 1366x768
        for w_px, h_px in ((1280, 690), (1280, 720), (1366, 768)):
            win.resize(w_px, h_px)
            self.app.processEvents()
            self.assertEqual((win.width(), win.height()), (w_px, h_px))
            sb_geom = win.statusBar().geometry()
            self.assertGreater(sb_geom.height(), 0)
            self.assertLessEqual(sb_geom.bottom(), win.height())

        # Verify &Tools menu exists
        menu_titles = [a.text() for a in win.menuBar().actions()]
        self.assertIn("&Tools", menu_titles)

    def test_02_ui08_catalog_and_process_material_browser(self) -> None:
        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        win = self._window(c)

        win._show_spec_subview("catalogs")
        self.app.processEvents()
        browser = win.component_spec.catalog_browser_widget
        self.assertIsNotNone(browser)
        self.assertGreater(browser.cots_table.rowCount(), 15)

        statuses = [browser.cots_table.item(r, 2).text() for r in range(browser.cots_table.rowCount())]
        self.assertIn("SELECTED", statuses)
        self.assertIn("REJECTED", statuses)
        reasons = [browser.cots_table.item(r, 5).text() for r in range(browser.cots_table.rowCount())]
        self.assertTrue(any(txt != "—" for txt in reasons))

        # Process Materials table checks
        mt = browser.materials_table
        self.assertEqual(mt.rowCount(), len(c.catalog_repository.materials))
        processes = {mt.item(r, 1).text() for r in range(mt.rowCount())}
        self.assertEqual(processes, {"FORGED_CNC", "INVESTMENT_CAST_HIP", "LPBF_HIP_XY", "LPBF_HIP_Z"})
        fat_statuses = {mt.item(r, 6).text() for r in range(mt.rowCount())}
        self.assertIn("PENDING_VERIFICATION", fat_statuses)
        rotor_locks = [mt.item(r, 7).text() for r in range(mt.rowCount()) if mt.item(r, 0).text() == "IN718"]
        self.assertTrue(all("PROHIBITED" in s for s in rotor_locks))

        self.assertEqual(browser._probe_temp.value(), 293.15)
        single = next(i for i, m in enumerate(c.catalog_repository.materials)
                      if m.valid_temperature_K == (293.15, 293.15))
        mt.selectRow(single)
        browser._probe_temp.setValue(900.)
        browser._record_temp.click()
        self.assertEqual(browser._probe_temp.value(), 293.15)
        self.assertNotIn("OUT OF DOMAIN", mt.item(single, 4).text())
        self.assertIn("Selected by pipeline", browser._selection_lbl.text())
        preview = c.state.with_updates({}, graph=self.graph, aux_updates={"catalog_summary": {}})
        with patch.object(type(c.catalog_repository), "resolve", side_effect=ValueError("failed screen")):
            browser.update_from_state(preview)
        self.assertEqual({browser.cots_table.item(i, 2).text() for i in range(browser.cots_table.rowCount())},
                         {"Not evaluated"})
        browser.update_from_state(preview)
        self.assertIn("Preview screening", browser._selection_lbl.text())
        browser.update_from_state(c.state)
        # Out-of-domain temperature probe
        browser._probe_temp.setValue(1400.0)
        self.app.processEvents()
        prop_cells = [mt.item(r, 4).text() for r in range(mt.rowCount())]
        self.assertTrue(all("OUT OF DOMAIN" in txt for txt in prop_cells))

        # Verify NO_FEASIBLE_COMPONENT alert surfaces clearly
        no_feas_state = c.state.with_updates(
            {},
            graph=self.graph,
            aux_updates={
                "catalog_summary": {
                    "version": "4.0",
                    "status": "NO_FEASIBLE_COMPONENT",
                    "components": {},
                    "missing": ["bearing"],
                    "rejection_reasons": {"7004 CE/HCP4A": ("OD", "L10")},
                }
            },
            validate_ranges=False,
        )
        browser.update_from_state(no_feas_state)
        self.assertIn("NO_FEASIBLE_COMPONENT", browser.status_banner.text())

    def test_03_ui09_component_maps_viewer_and_tabular_import(self) -> None:
        c = self._blank_controller(
            MissionSpec(
                "MapsTest",
                300.0,
                operating_points=(OperatingPoint("cruise", 2000.0, 0.3, required_thrust_N=120.0, role="cruise"),),
            ),
            extra_inputs={"D_case_in_m": 0.132},
        )
        c.request_fast_mda_solve()
        self._finish_solve(c)
        win = self._window(c)

        win._show_mda_mode("maps")
        self.app.processEvents()
        maps_w = win.pareto_plots.component_maps_widget
        self.assertIsNotNone(maps_w)
        self.assertEqual(maps_w.metadata_table.rowCount(), 2)
        self.assertEqual(maps_w.metadata_table.item(0, 1).text(), "analytical")
        # Ensure QPainter canvases render cleanly without errors
        self.assertFalse(maps_w.grab().isNull())

        rows = [r for r in c.state.auxiliary_context["envelope"] if r["solver_converged"]]
        self.assertGreater(len({r["beta"] for r in rows}), 2)
        self.assertEqual(maps_w._comp_canvas._env_points,
                         [(r["case"], r["mdot_c"], r["PR_c"], r["compressor_ood"]) for r in rows])
        self.assertEqual(maps_w._turb_canvas._env_points,
                         [(r["case"], r["PR_t"], r["flow_factor"], r["eta_t"], r["turbine_ood"]) for r in rows])
        for row in rows:
            ev = maps_w._comp_canvas._cmap.evaluate(row["Nc"], row["beta"], row["rni_exact"])
            self.assertAlmostEqual(row["mdot_c"], ev["mdot_c"], places=8)
            self.assertAlmostEqual(row["PR_c"], ev["PR_c"], places=8)
        self.assertEqual(maps_w._splitter.orientation(), QtCore.Qt.Orientation.Vertical)
        self.assertLessEqual(maps_w._splitter.minimumSizeHint().width(), maps_w.width())
        for value in ("bad", True, None, -1, float("nan")):
            file = self.root / "invalid.json"
            payload = {"compressor": dict(kind="analytical_compressor_v1", mdot_c_des=value, pr_des=3., eta_c_des=.8)}
            file.write_text(json.dumps(payload), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "INVALID MAP PAYLOAD"):
                maps_w.import_maps_from_file(file)
            maps_w.update_from_state(c.state.with_updates({}, graph=self.graph, aux_updates={"component_maps": payload}))
            self.assertIn("INVALID MAP PAYLOAD", maps_w._ood_banner.text())
            self.assertIsNone(maps_w._comp_canvas._cmap)
        maps_w.update_from_state(c.state)
        # Create valid Tabular Compressor + Turbine maps JSON and import via widget
        pr_des = float(c.state["PR_c"])
        mdot_des = float(c.state["mdot_air_kg_s"])
        pr_t = max(1.5, float(c.state["PR_t"]))
        cmap = TabularCompressorMap(
            Nc=(0.50, 0.80, 1.00, 1.07),
            beta=(0.0, 0.5, 1.0),
            mdot_c=(
                (0.55 * mdot_des, 0.45 * mdot_des, 0.35 * mdot_des),
                (0.90 * mdot_des, 0.80 * mdot_des, 0.65 * mdot_des),
                (1.12 * mdot_des, 1.00 * mdot_des, 0.80 * mdot_des),
                (1.22 * mdot_des, 1.08 * mdot_des, 0.88 * mdot_des),
            ),
            PR_c=(
                (1.30, 1.65, 1.90),
                (2.10, 2.80, 3.20),
                (max(1.2, pr_des * 0.72), pr_des, pr_des * 1.18),
                (max(1.3, pr_des * 0.82), pr_des * 1.12, pr_des * 1.28),
            ),
            eta_c=(
                (0.68, 0.74, 0.70),
                (0.72, 0.78, 0.73),
                (0.74, 0.79, 0.74),
                (0.72, 0.77, 0.71),
            ),
            map_source=MapSource.CFD,
        )
        tmap = TabularTurbineMap(
            Nt_corr=(0.5, 1.0, 1.2),
            PR_t=(1.1, pr_t, pr_t * 1.4),
            flow_factor=((0.55, 0.99, 1.0), (0.58, 1.0, 1.0), (0.58, 1.0, 1.0)),
            eta_t=((0.74, 0.81, 0.80), (0.76, 0.83, 0.81), (0.75, 0.82, 0.80)),
            map_source=MapSource.CFD,
        )
        repo = MapRepository(compressor=cmap, turbine=tmap)
        map_file = self.root / "tabular_maps.json"
        map_file.write_text(json.dumps(repo.to_dict(), indent=2), encoding="utf-8")

        maps_w.import_maps_from_file(map_file)
        self._finish_solve(c)
        self.assertIn("ATTACH_COMPONENT_MAPS", [e.event_type for e in c.ledger.entries])
        self.assertEqual(maps_w.metadata_table.item(0, 1).text(), "cfd")
        self.assertIn("Tabular", maps_w.metadata_table.item(0, 6).text())
        attached = c.state
        self.assertIs(c.attach_component_maps(repo, run_solve=False), attached)
        self.assertTrue(any(row["compressor_ood"] or row["turbine_ood"]
                            for row in attached.auxiliary_context["envelope"]))
        self.assertTrue(maps_w._ood_banner.isVisible())
        self.assertFalse(maps_w._comp_canvas._op_point[2])
        self.assertAlmostEqual(maps_w._turb_canvas._op_eta, attached["eta_t_is"])
        self.assertFalse(maps_w.grab().isNull())
        self.assertEqual(win.height(), 690)
        self.assertLess(win.statusBar().geometry().bottom(), 690)
        plateau = TabularTurbineMap((.8, 1.), (1.1, 1.7, 2.1), ((.4, .7, .7), (.4, .8, .8)),
                                     ((.6, .7, .8), (.6, .7, .8)))
        maps_w._turb_canvas.set_map_data(plateau, op_pr=1.7, op_eta=.83)
        maps_w._turb_canvas.grab()
        self.assertEqual(maps_w._turb_canvas._choke_pr, 1.7)
        self.assertAlmostEqual(plateau.evaluate(1., 1.7)["eta_t"], .7)
        self.assertNotEqual(maps_w._turb_canvas._op_eta, plateau.evaluate(1., 1.7)["eta_t"])
        high = TabularTurbineMap((.8, 1.), (1.1, 2.), ((.4, 1.3), (.5, 1.4)), ((.6, .7), (.6, .8)))
        maps_w._turb_canvas.set_map_data(high)
        maps_w._turb_canvas.grab()
        self.assertGreater(maps_w._turb_canvas._y_max, 1.4)

        # Reset back to analytical
        maps_w.reset_button.click()
        self._finish_solve(c)
        self.assertIn("RESET_COMPONENT_MAPS", [e.event_type for e in c.ledger.entries])
        self.assertEqual(maps_w.metadata_table.item(0, 1).text(), "analytical")

    def test_04_ui10_throughflow_and_air_thermal_900s_heat_soak(self) -> None:
        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        win = self._window(c)

        # Quasi-3D Throughflow
        win._show_mda_mode("throughflow")
        self.app.processEvents()
        tf_w = win.pareto_plots.throughflow_widget
        self.assertIsNotNone(tf_w)
        self.assertIsNotNone(tf_w.latest_result)
        self.assertEqual(tf_w.span_table.rowCount(), 7)
        tf_w.row_combo.setCurrentIndex(3)  # Turbine Rotor
        self.app.processEvents()
        self.assertEqual(tf_w.span_table.rowCount(), 7)
        self.assertFalse(tf_w.grab().isNull())

        # Air & Thermal Networks + 0..900 s Heat-Soak curve
        win._show_mda_mode("networks")
        self.app.processEvents()
        net_w = win.pareto_plots.air_thermal_widget
        self.assertIsNotNone(net_w)
        self.assertIsNotNone(net_w.latest_air_result)
        self.assertIsNotNone(net_w.latest_thermal_result)
        self.assertTrue(net_w.latest_air_result.converged)
        self.assertTrue(net_w.latest_thermal_result.converged)
        hist = net_w.latest_thermal_result.heat_soak_history
        self.assertEqual(len(hist), 91)
        self.assertAlmostEqual(hist[0][0], 0.0, places=6)
        self.assertAlmostEqual(hist[-1][0], 900.0, places=6)
        self.assertGreater(net_w.latest_thermal_result.post_shutdown_heat_soak_K, 0.0)
        self.assertGreater(net_w.air_table.rowCount(), 10)
        self.assertEqual(net_w.thermal_table.rowCount(), 5)
        self.assertFalse(net_w.grab().isNull())

        self.assertEqual(hist, c.state.auxiliary_context["thermal_summary"]["heat_soak_history"])
        self.assertEqual(hist[0][5], net_w.latest_thermal_result.temperatures_K["back"])
        self.assertEqual(net_w._soak_canvas._limits, (("Front", 403.15), ("Rear", 473.15)))
        original = c.state
        blocked = original.with_updates({}, graph=self.graph,
            aux_updates={"catalog_summary": {"status": "NO_FEASIBLE_COMPONENT"}})
        self.assertEqual(blocked.state_sha256, original.state_sha256)
        tf_w.update_from_state(blocked)
        self.assertIn("NO_FEASIBLE_COMPONENT", tf_w.latest_result.blocking_reasons)
        for options in ({"hot_gap_m": .00013}, {"P4s": 1.15*original["Pt3_Pa"]}, {"max_iter": 0}):
            state = FastMDAPipeline(self.graph, network_options=options).solve(original).final_state
            net_w.update_from_state(state)
            if "max_iter" in options:
                self.assertIn("FAILED", net_w._summary_lbl.text())
                self.assertEqual(net_w.air_table.rowCount(), 0)
                self.assertFalse(net_w._soak_canvas._history)
                self.assertNotIn("No Hot", net_w._ingestion_banner.text())
            else:
                self.assertEqual(net_w.latest_air_result.bleed_kg_s, state.auxiliary_context["secondary_air_summary"]["bleed_kg_s"])
                if "P4s" in options:
                    self.assertTrue(net_w.latest_air_result.hot_gas_ingestion_detected)
                    self.assertIn("HOT GAS INGESTION", net_w._ingestion_banner.text())
        net_w.update_from_state(original)
        self.assertEqual(net_w.latest_thermal_result.heat_soak_history, hist)
        foil = original.with_updates({"bearing_arch_type": "gas_foil_oil_free_low_alt",
            "bearing_lube_system": "air_foil_oil_free"}, graph=self.graph, validate_ranges=False)
        result = FastMDAPipeline(self.graph).solve(foil, validate_ranges=False)
        self.assertTrue(result.converged)
        net_w.update_from_state(result.final_state)
        self.assertEqual(net_w._soak_canvas._limits, (("Foil", 698.15),))
        self.assertEqual(net_w.latest_thermal_result.heat_soak_history,
                         result.final_state.auxiliary_context["thermal_summary"]["heat_soak_history"])
        net_w.update_from_state(StudioController(graph=self.graph).state)
        self.assertIn("STANDALONE PREVIEW", net_w._summary_lbl.text())

    def test_05_ui11_detailed_cae_evidence_viewer_v2(self) -> None:
        from ..ui.cae_evidence_dialog import CAEEvidenceDialog

        c = self._blank_controller(
            extra_inputs={"D_case_in_m": 0.132},
            catalog_repository=fixture_catalog(),
        )
        c.request_fast_mda_solve()
        self._finish_solve(c)
        win = self._window(c)

        # Verify GateInspector button opens CAEEvidenceDialog end-to-end
        opened = []
        def _close_modal() -> None:
            dlg_active = self.app.activeModalWidget()
            if isinstance(dlg_active, CAEEvidenceDialog):
                opened.append(dlg_active.gate_table.rowCount())
                dlg_active.reject()
        cae_btn = win.gate_inspector.findChild(W.QPushButton, "GateCaeDetailsBtn")
        self.assertIsNotNone(cae_btn)
        QtCore.QTimer.singleShot(15, _close_modal)
        cae_btn.click()
        self.assertEqual(opened, [7])

        job = c.export_remote_job_bundle(self.root / "dispatch_v2.zip", engineer_id="LeadEng", hitl_approved=True)
        self.assertIsNotNone(job)
        reports = synthetic_reports(job)
        zip_path = self.root / "results_v2.zip"
        pack_results_bundle_v2(
            zip_path,
            job.identity,
            {
                REPORT_PATHS[1]: reports[REPORT_PATHS[1]],
                REPORT_PATHS[4]: reports[REPORT_PATHS[4]],
                REPORT_PATHS[5]: reports[REPORT_PATHS[5]],
            },
        )
        imp = c.import_remote_3d_results(zip_path)
        self.assertIsNotNone(imp)
        self.assertEqual(imp.audit_report.passed_count, 3)

        dlg = CAEEvidenceDialog(c, win)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.gate_table.rowCount(), 7)
        self.assertIn(job.identity.job_id, dlg.identity_text.toPlainText())
        self.assertIn(job.identity.contract_sha256, dlg.identity_text.toPlainText())

        # Inspect G4.4 FEA/Campbell detail row (index 4) and G4.5 ROSS (index 5)
        dlg.gate_table.selectRow(4)
        self.app.processEvents()
        fea_txt = dlg.detail_text.toPlainText()
        self.assertIn("impeller_mixed_flow", fea_txt)
        self.assertIn("clearance_107pct_mm", fea_txt)

        dlg.gate_table.selectRow(5)
        self.app.processEvents()
        ross_txt = dlg.detail_text.toPlainText()
        self.assertIn("ross_min_rigid_margin_pct", ross_txt)
        metrics = imp.audit_report.gates["G4_1_compressor_3d_cfd"].live_metrics
        for key in ("energy_err_pct", "gci_pct", "mass_err_pct", "y_plus_max"):
            self.assertEqual(metrics[key], reports[REPORT_PATHS[1]][key])
        self.assertIn("ND=", fea_txt)
        self.assertIn("EO=", fea_txt)
        data = json.loads(fea_txt.split("Full Metrics JSON:")[-1])
        crossing = data["impeller_mixed_flow"]["crossings"][0]
        self.assertAlmostEqual(crossing["margin_pct"], 40., places=8)
        self.assertEqual(crossing["nd"], job.contract["fea"]["rotors"]["impeller_mixed_flow"][0]["nd"])
        old_state, applied = c.state, c.last_applied_audit
        bad = reports[REPORT_PATHS[4]]
        bad["rotors"]["impeller_mixed_flow"]["modes"] = []
        path = self.root / "bad.zip"
        pack_results_bundle_v2(path, job.identity, {REPORT_PATHS[4]: bad})
        self.assertIsNone(c.import_remote_3d_results(path, extract_root=self.root / "rejected"))
        self.assertIs(c.state, old_state)
        self.assertIs(c.last_applied_audit, applied)
        self.assertEqual(c.last_attempted_audit.rejected_count, 1)
        dlg.refresh()
        dlg.gate_table.selectRow(4)
        self.assertIn("REJECTED — NOT APPLIED", dlg._headline_lbl.text())
        self.assertIn("MISSING_MODE missing_nd=", dlg.detail_text.toPlainText())
        from ..solvers.maps.turbine_map import AnalyticalTurbineMap
        before = compute_input_contract_sha256(c.state)
        repo = MapRepository(turbine=AnalyticalTurbineMap(2., .8))
        from ..remote.contract_auditor import apply_contract_audit_to_state, ContractAuditError
        aux_only = old_state.with_updates({}, graph=self.graph, aux_updates={"component_maps": repo.to_dict()})
        self.assertEqual(aux_only.state_sha256, old_state.state_sha256)
        with self.assertRaisesRegex(ValueError, "STALE"):
            job.check_live(aux_only, self.graph, c.mission_spec)
        with self.assertRaisesRegex(ContractAuditError, "STALE"):
            apply_contract_audit_to_state(aux_only, applied, graph=self.graph)
        c.attach_component_maps(repo, run_solve=False)
        self.assertNotEqual(before, compute_input_contract_sha256(c.state))
        self.assertFalse(c.state["coupled_mda_converged"])
        self.assertIsNone(c.latest_result)
        self.assertEqual(c.verification_summary.verified_3d_gates_count, 0)
        self.assertIsNone(c.last_applied_audit)
        with self.assertRaisesRegex(ValueError, "STALE"):
            job.check_live(c.state, self.graph, c.mission_spec)
        c.reset_component_maps(run_solve=False)
        self.assertEqual(before, compute_input_contract_sha256(c.state))


    def test_06_ui12_dynamic_bom_geometry_chain_and_viewport_stage(self) -> None:
        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        win = self._window(c)

        # Dynamic BOM, Hot->Cold->Mfg Chain & GD&T C1-C5
        win._show_spec_subview("bom")
        self.app.processEvents()
        bom_w = win.component_spec.bom_chain_widget
        self.assertIsNotNone(bom_w)
        self.assertIsNotNone(bom_w.latest_chain)
        self.assertGreater(bom_w.bom_table.rowCount(), 8)
        make_buy = {bom_w.bom_table.item(r, 2).text() for r in range(bom_w.bom_table.rowCount())}
        self.assertEqual(make_buy, {"MAKE", "BUY"})
        self.assertGreater(bom_w.chain_table.rowCount(), 4)
        self.assertEqual(bom_w.gdt_table.rowCount(), 5)
        self.assertEqual(bom_w._blocker_details.toPlainText().splitlines(), list(bom_w.latest_chain.blockers))
        self.assertIn("Known mass subtotal", bom_w._bom_totals_lbl.text())
        self.assertIn("10% hot", bom_w.gdt_table.item(0, 3).text())
        self.assertIn("1.5%", bom_w.gdt_table.item(3, 3).text())
        with patch("turbojet_studio.ui.manufacturing_panels.build_geometry_chain", side_effect=ValueError("bad chain")):
            bom_w.update_from_state(c.state.with_updates({}, graph=self.graph))
            self.assertEqual(bom_w.bom_table.rowCount(), 0)
            self.assertFalse(bom_w._bom_totals_lbl.text())
            n = len(win.findChildren(W.QDialog))
            for _ in range(3):
                win._open_as_built_cmm()
            self.assertEqual(len(win.findChildren(W.QDialog)), n)
        bom_w.update_from_state(c.state)
        self.assertGreater(bom_w.bom_table.rowCount(), 8)

        # Viewport3D Hot -> Cold -> Mfg -> Hot geometry stage selector
        vp = win.viewport_3d
        win.center_tabs.setCurrentWidget(vp)
        self.app.processEvents()
        self.assertTrue(vp.geometry_stage_combo.isVisible())
        sha_hot = vp.geometry_sha256
        self.assertIsNotNone(sha_hot)
        with patch("turbojet_studio.manufacturing.hot_cold_geometry.build_geometry_chain",
                   side_effect=ValueError("stage failure")):
            vp.geometry_stage_combo.setCurrentIndex(1)
            self.assertEqual(vp.geometry_stage_combo.currentData(), "hot")
            self.assertEqual(vp.geometry_sha256, sha_hot)
        vp.set_geometry_stage("cold")
        sha_cold = vp.geometry_sha256
        self.assertNotEqual(sha_cold, sha_hot)
        vp.set_geometry_stage("manufacturing")
        sha_mfg = vp.geometry_sha256
        self.assertNotEqual(sha_mfg, sha_cold)
        self.assertNotEqual(sha_mfg, sha_hot)
        vp.set_geometry_stage("hot")
        self.assertEqual(vp.geometry_sha256, sha_hot)

    def test_07_ui13_as_built_cmm_and_ping_test_dialog(self) -> None:
        from ..ui.manufacturing_panels import AsBuiltCmmDialog

        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)

        dlg = AsBuiltCmmDialog(c.state, self.graph, catalog_repository=c.catalog_repository)
        self.addCleanup(dlg.deleteLater)
        self.assertIsNone(dlg.last_measured)
        self.assertIn("AWAITING MEASUREMENTS", dlg._result_lbl.text())
        self.assertEqual(dlg.output_table.rowCount(), 0)
        self.assertTrue(all(sp.value() == 0 for sp in dlg._inputs))
        dlg._confirm.setChecked(True)
        self.assertIsNone(dlg.evaluate())
        for k, sp in dlg._cmm_spins.items():
            sp.setValue(dlg._chain.cold.radius_mm(k))
        for k, sp in dlg._fit_spins.items():
            sp.setValue(c.state[k]*1000)
        dlg._f_meas_spin.setValue(3210.)
        dlg._f_fea_spin.setValue(3200.)
        self.assertIsNone(dlg.evaluate())
        dlg._confirm.setChecked(True)
        dlg._eval_btn.click()
        self.assertAlmostEqual(dlg.last_measured.modal_error_pct, .3125)
        self.assertIsNotNone(dlg.last_measured)
        self.assertTrue(dlg.last_measured.stackup["modal_pass"])
        self.assertEqual(dlg.output_table.rowCount(), 6)
        self.assertEqual(dlg.output_table.item(0, 1).text(), "PASS")

        # Induce large modal ping-test error (> 3%) and re-evaluate
        dlg._f_meas_spin.setValue(3650.0)
        dlg._f_fea_spin.setValue(3200.0)
        self.assertIsNone(dlg.last_measured)
        self.assertEqual(dlg.output_table.rowCount(), 0)
        self.assertNotIn("SHA", dlg._result_lbl.text())
        self.assertFalse(dlg._confirm.isChecked())
        dlg._confirm.setChecked(True)
        res = dlg.evaluate()
        self.assertIsNotNone(res)
        self.assertFalse(res.stackup["modal_pass"])
        self.assertEqual(dlg.output_table.item(0, 1).text(), "FAIL")

    def test_08_ui14_mdo_settings_and_pareto_candidate_selection(self) -> None:
        from ..ui.advanced_tools_dialogs import MDOSettingsDialog

        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        c.set_parameter_locks(lock_keys=["PR_c"])
        win = self._window(c)

        dlg = MDOSettingsDialog(c.state, self.graph, parent=win)
        self.addCleanup(dlg.deleteLater)
        var_status = {
            dlg.vars_table.item(r, 1).text(): dlg.vars_table.item(r, 2).text()
            for r in range(dlg.vars_table.rowCount())
        }
        self.assertIn("LOCKED", var_status["PR_c"])
        self.assertIn("INACTIVE", var_status["rad_U4_over_C0"])
        self.assertEqual(var_status["Tt4_K"], "ACTIVE")

        dlg._pop_spin.setValue(4)
        dlg._gen_spin.setValue(1)
        dlg._slsqp_chk.setChecked(False)
        cfg = dlg.mdo_config()
        self.assertEqual(cfg.population_size, 4)
        self.assertEqual(cfg.autonomous_iters_max, 1)
        self.assertNotIn("PR_c", cfg.design_vars)

        c.request_mdo_optimization(config=cfg)
        self._finish_solve(c, timeout_ms=30_000)
        self.assertIsNotNone(c.last_mdo_result)
        legacy = StudioController(graph=self.graph)
        legacy.request_fast_mda_solve()
        self._finish_solve(legacy)
        legacy.set_parameter_locks(lock_keys=["PR_c"])
        window = self._window(legacy)
        run = legacy.request_mdo_optimization(population_size=4, autonomous_iters_max=1, enable_slsqp_polish=False)
        self._finish_solve(legacy, timeout_ms=30000)
        self.assertTrue(legacy.last_mdo_result.pareto_front)
        cand = legacy.last_mdo_result.pareto_front[0]
        window._show_plots(False)
        self.app.processEvents()
        self.assertTrue(window.pareto_plots.pareto_candidate_combo.isVisible())
        before = legacy.state
        completed = []
        legacy.solve_completed.connect(completed.append)
        from dataclasses import replace
        rejected = replace(legacy.latest_result, converged=False)
        with patch.object(FastMDAPipeline, "solve", return_value=rejected):
            with self.assertRaisesRegex(ValueError, "infeasible"):
                legacy.apply_pareto_candidate(cand.candidate_id)
        self.assertIs(legacy.state, before)
        self.assertFalse(completed)
        new = legacy.apply_pareto_candidate(cand.candidate_id)
        self.assertIs(legacy.latest_result.final_state, new)
        self.assertIs(completed[-1], legacy.latest_result)
        self.assertGreater(new.revision, before.revision)
        self.assertEqual(get_locked_parameters(new), get_locked_parameters(before))
        self.assertEqual(new.auxiliary_context["mdo_actual_population_size"], 4)
        for name, x in cand.x_values.items():
            self.assertEqual(new[name], x)
            self.assertEqual(get_parameter_origin(new, name).source, ParameterSource.MDO)
        entry = next(e for e in legacy.ledger.entries if e.event_type == "APPLY_PARETO_CANDIDATE")
        self.assertEqual(entry.payload["previous_state_sha256"], before.state_sha256)
        self.assertEqual(entry.payload["mdo_run_id"], run)
        self.assertGreater(entry.payload["run_id"], run)
        self.assertEqual(window.spec_editor.collect_edited_updates(), {})
        self.assertEqual(window.pareto_plots.convergence_records, legacy.latest_result.iterations)
        self.assertEqual(window.viewport_3d._current_state, new)
        legacy.set_parameter_locks(lock_keys=["Tt4_K"])
        self.assertIsNone(legacy.last_mdo_result)
        self.assertFalse(window.pareto_plots.pareto_candidate_combo.isVisible())
        with self.assertRaises(ValueError):
            legacy.apply_pareto_candidate(cand.candidate_id)
        next_id = legacy.request_fast_mda_solve()
        self._finish_solve(legacy)
        self.assertGreater(next_id, entry.payload["run_id"])
        with self.assertRaises(ValueError):
            c.apply_pareto_candidate(999_999)

    def test_09_ui14_calibration_manager_apply_and_rollback(self) -> None:
        from ..ui.advanced_tools_dialogs import CalibrationManagerDialog

        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        pr0 = float(c.state["PR_c"])
        t40 = float(c.state["Tt4_K"])
        d20 = float(c.state["D2_imp_m"])

        cal_samples = [
            {
                "sample_id": f"cal_{i:02d}",
                "features": [
                    pr0 + ((i % 6) - 2.5) * 0.08,
                    t40 + (((i // 6) % 4) - 1.5) * 18.0,
                    d20 + (((i * 5) % 7) - 3.0) * 0.0018,
                ],
                "delta_eta_c_offset": 0.012,
                "delta_eta_t_offset": 0.008,
            }
            for i in range(24)
        ]
        holdout_samples = [
            {
                "sample_id": f"hold_{j:02d}",
                "features": [
                    pr0 + (j - 1) * 0.035,
                    t40 + (j - 1) * 9.0,
                    d20 + (j - 1) * 0.0009,
                ],
                "delta_eta_c_offset": 0.012,
                "delta_eta_t_offset": 0.008,
            }
            for j in range(3)
        ]
        cal_json = self.root / "calibration_v1.json"
        cal_json.write_text(
            json.dumps(
                {
                    "version": "cal_v1",
                    "feature_names": ["PR_c", "Tt4_K", "D2_imp_m"],
                    "calibration_set": cal_samples,
                    "holdout_validation_set": holdout_samples,
                }
            ),
            encoding="utf-8",
        )

        dlg = CalibrationManagerDialog(c)
        self.addCleanup(dlg.deleteLater)
        dlg.register_from_file(cal_json)
        self.assertEqual(dlg.versions_table.rowCount(), 1)
        self.assertEqual(dlg.versions_table.item(0, 0).text(), "cal_v1")

        self.assertEqual(c.calibration_store.records[0].version, "cal_v1")
        for bad in (True, None, "4.2", [4.]):
            raw = json.loads(cal_json.read_text(encoding="utf8"))
            raw["version"] = "invalid"
            raw["calibration_set"][0]["features"][0] = bad
            file = self.root / "invalid_cal.json"
            file.write_text(json.dumps(raw), encoding="utf8")
            with self.assertRaises(ValueError):
                dlg.register_from_file(file)
        raw["feature_names"] = ["Tt4_K", "PR_c", "D2_imp_m"]
        file.write_text(json.dumps(raw), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "feature order"):
            dlg.register_from_file(file)
        raw = json.loads(cal_json.read_text(encoding="utf8"))
        raw.pop("feature_names")
        file.write_text(json.dumps(raw), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "feature order"):
            dlg.register_from_file(file)
        prior = c.state
        with patch.object(FastMDAPipeline, "solve", side_effect=RuntimeError("bad solve")):
            c.apply_calibration_version("cal_v1")
            self.assertFalse(dlg._apply_btn.isEnabled())
            self._finish_solve(c)
        self.assertIsNone(c.calibration_store.active_version)
        self.assertIs(c.state, prior)
        self.assertEqual(c.calibration_store.benchmarks, ())
        rmse_apply = c.apply_calibration_version("cal_v1", run_solve=True)
        self._finish_solve(c)
        self.assertGreaterEqual(rmse_apply, 0.0)
        self.assertEqual(dlg.versions_table.item(0, 1).text(), "ACTIVE")
        self.assertGreaterEqual(dlg.benchmarks_table.rowCount(), 1)
        cm = c.state.auxiliary_context["calibration_metadata"]
        self.assertEqual(cm["source"], "cfd_calibrated")
        self.assertTrue(cm["in_applicability_domain"])
        # Calibration MUST NEVER fabricate 3D CFD or experimental flags
        self.assertEqual(int(c.state["remote_3d_gates_passed_count"] or 0), 0)
        self.assertFalse(bool(cm.get("experimentally_calibrated")))
        saved = c.save_project_file(self.root / "calibrated.json")
        restored = StudioController(graph=self.graph)
        restored.load_project_file(saved)
        self.assertEqual(restored.state.auxiliary_context["calibration_status"], "CALIBRATION_UNAVAILABLE")
        self.assertEqual(restored.state.auxiliary_context["calibration_identity"], c.calibration_store.identity)
        with self.assertRaisesRegex(ValueError, "CALIBRATION_UNAVAILABLE"):
            restored.request_fast_mda_solve()
        c.request_fast_mda_solve({"PR_c": pr0 + .65})
        self._finish_solve(c)
        self.assertFalse(c.state.auxiliary_context["calibration_metadata"]["in_applicability_domain"])
        self.assertIn("OOD", dlg._active_lbl.text())
        self.assertIn("analytical fallback", dlg._active_lbl.text())
        c.rollback_calibration(run_solve=True)
        self._finish_solve(c)
        self.assertIsNone(c.calibration_store.active_version)
        self.assertEqual(c.state.auxiliary_context["calibration_metadata"]["source"], "analytical_correlation")
        events = [e.event_type for e in c.ledger.entries]
        self.assertIn("CALIBRATION_REGISTERED", events)
        self.assertIn("CALIBRATION_APPLIED", events)
        self.assertIn("CALIBRATION_ROLLED_BACK", events)
        c.load_golden_je180()
        for call in (lambda: c.apply_calibration_version("cal_v1"), c.rollback_calibration):
            with self.assertRaisesRegex(ValueError, "BLANK_SHEET"):
                call()
        self.assertFalse(dlg._apply_btn.isEnabled())

    def test_10_ui14_revision_compare_dialog(self) -> None:
        from ..ui.advanced_tools_dialogs import RevisionCompareDialog

        c = self._blank_controller(extra_inputs={"D_case_in_m": 0.132})
        c.request_fast_mda_solve()
        self._finish_solve(c)
        ws_dir = self.root / "rev_workspace"
        c.save_project_folder(ws_dir)

        c.set_parameter_locks(lock_keys=["Tt4_K"])
        c.request_fast_mda_solve({"PR_c": float(c.state["PR_c"]) + 0.15})
        self._finish_solve(c)
        c.save_project_folder(ws_dir)

        dlg = RevisionCompareDialog(c)
        self.addCleanup(dlg.deleteLater)
        revs = sorted((ws_dir / "revisions").glob("*.json"))
        self.assertEqual(len(revs), 2)
        dlg.compare_files(revs[0], revs[1])

        diff_names = {dlg.param_diff_table.item(r, 0).text() for r in range(dlg.param_diff_table.rowCount())}
        self.assertIn("PR_c", diff_names)
        self.assertIn("Tt4_K", diff_names)
        self.assertGreaterEqual(dlg.gate_diff_table.rowCount(), 2)
        latest = [e for e in c.workspace.ledger.entries if e.event_type == "WORKSPACE_SAVE"][-1]
        self.assertEqual(dlg._combo_a.currentData().stem, latest.payload["bundle_sha256"])
        dlg.compare_states(c.state, StudioController(graph=self.graph).state)
        for text in ("LEGACY_JE180", "BLANK_SHEET", "Values", "Sources", "Locks"):
            self.assertIn(text, dlg._summary_lbl.text())
        from ..core.project_io import ProjectBundle, save_project
        draft = self.root / "draft.json"
        save_project(draft, ProjectBundle("test", c.design_mode, c.mission_spec, c._draft))
        with self.assertRaisesRegex(ValueError, "DRAFT_ONLY"):
            dlg.compare_files(draft, revs[0])
        self.assertEqual(dlg.gate_diff_table.rowCount(), 0)
        dlg._only_changed_chk.setChecked(False)
        self.assertEqual(dlg.param_diff_table.rowCount(), 0)

    def test_11_legacy_audit_and_unknown_mass(self):
        from .test_remote_m4 import _write_passing_remaining_5_gates, _write_passing_g31_and_g45
        from ..remote.contract_auditor import audit_3d_contracts, apply_contract_audit_to_state
        from ..ui.cae_evidence_dialog import CAEEvidenceDialog
        from ..ui.gate_inspector import _resolve_remote_3d_gate_statuses
        from ..ui.manufacturing_panels import ManufacturingBomChainWidget
        c = StudioController(graph=self.graph)
        _write_passing_remaining_5_gates(self.root)
        _write_passing_g31_and_g45(self.root)
        report = audit_3d_contracts(self.root, repo_root=self.graph.repo_root)
        self.assertEqual(report.passed_count, 7)
        c._state = apply_contract_audit_to_state(c.state, report, graph=self.graph)
        c._gate_report = c.gate_engine.evaluate_all(c.state)
        dlg = CAEEvidenceDialog(c)
        self.addCleanup(dlg.deleteLater)
        self.assertNotIn("No remote", dlg.identity_text.toPlainText())
        for row, text in ((1, "mass_balance_err_pct=0.14"), (2, "comb_cfd_energy_err_pct=0.42"),
                          (4, "campbell_imp_eo_margin_pct=22.5"), (4, "pato_crack_index_mssi_max=0.62")):
            self.assertIn(text, dlg.gate_table.item(row, 4).text())
        flags = StudioController(graph=self.graph).state.with_updates(
            {"remote_3d_gates_passed_count": 7, "remote_3d_gates_pending_count": 0}, graph=self.graph)
        self.assertNotIn("PASS", _resolve_remote_3d_gate_statuses(tuple(report.gates), flags).values())
        c._state = c.state.with_updates({"PR_c": 4.7}, graph=self.graph)
        c._gate_report = c.gate_engine.evaluate_all(c.state)
        dlg.refresh()
        self.assertEqual(dlg.gate_table.item(1, 1).text(), "STALE")
        bom = ManufacturingBomChainWidget(self.graph)
        self.addCleanup(bom.deleteLater)
        bom.update_from_state(c.state)
        unknown = sum(r.mass_kg is None for r in bom._bom)
        self.assertGreater(unknown, 0)
        self.assertIn(f"Unknown mass {unknown}/", bom._bom_totals_lbl.text())

    def test_12_qt_repeated_lifecycle(self):
        import gc
        import psutil
        from unittest.mock import Mock
        c = self._blank_controller(extra_inputs={"D_case_in_m": .132}, catalog_repository=fixture_catalog())
        c.request_fast_mda_solve()
        win = self._window(c)
        self._finish_solve(c)
        win._show_mda_mode("maps")
        win._show_spec_subview("bom")
        win._set_solving_ui(True)
        self.assertFalse(win._workflow_bar.isEnabled())
        self.assertFalse(win.pareto_plots.component_maps_widget.import_button.isEnabled())
        self.assertFalse(win.component_spec.bom_chain_widget._cmm_btn.isEnabled())
        win._set_solving_ui(False)
        spin = win.spec_editor._spinboxes["PR_c"]
        spin.setValue(spin.value()+.1)
        dirty = win.spec_editor.collect_edited_updates()
        self.assertIn("PR_c", dirty)
        win.apply_theme("dark_slate")
        self.assertEqual(win.spec_editor.collect_edited_updates(), dirty)
        self.assertTrue(win._physics_action_blocked())
        win.spec_editor.set_state(c.state)
        vp = win.viewport_3d
        vp._webgl_view = Mock()
        vp._webgl_loaded = True
        vp.set_geometry_stage("cold")
        self.assertIsNone(vp._webgl_view)
        vp._on_webgl_load_finished(True)
        self.assertFalse(vp.is_webgl_loaded)
        self.assertEqual(vp.geometry_sha256, win.component_spec.bom_chain_widget.latest_chain.cold.geometry_sha256)
        process = psutil.Process()
        def cycle():
            for stage in ("manufacturing", "hot", "cold"):
                vp.set_geometry_stage(stage)
            for mode in ("maps", "networks", "throughflow"):
                win._show_mda_mode(mode)
            for view in ("catalogs", "bom"):
                win._show_spec_subview(view)
            for theme in ("light_modern", "dark_slate"):
                win.apply_theme(theme)
            self.app.processEvents()
            self.assertEqual((win.width(), win.height()), (1280, 690))
            for launch in (win._open_as_built_cmm, win._open_cae_evidence,
                           win._open_calibration_manager, win._open_revision_compare, win._open_mdo_settings):
                QtCore.QTimer.singleShot(0, lambda: self.app.activeModalWidget().reject())
                launch()
            self.app.processEvents()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            gc.collect()
            return len(win.findChildren(W.QDialog)), len(win.findChildren(W.QWidget)), process.memory_info().rss
        baseline = cycle()
        for _ in range(4):
            dialogs, widgets, rss = cycle()
            self.assertEqual(dialogs, baseline[0])
            self.assertEqual(widgets, baseline[1])
            self.assertLess(rss - baseline[2], 32*1024**2)
        print(f"Sprint2 soak {widgets} widgets, {dialogs} dialogs, RSS delta {(rss-baseline[2])/1024**2:.1f} MiB")


if __name__ == "__main__":
    unittest.main()
