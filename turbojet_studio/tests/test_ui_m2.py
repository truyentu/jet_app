"""Headless Qt (`QT_QPA_PLATFORM=offscreen`) Milestone M2 verification suite.

Verifies:
  1. GUI package probe (`PySide6`, `pyvista`, `pyvistaqt`, `vtk`, `Qt3D`) & automatic RAM > 65%
     fallback cascade (`pyvista_vtk_embedded_qt` -> `qt3d_lightweight_fallback` / `offscreen_multiview_png`)
     with zero eager VTK/PyVista import overhead.
  2. Non-blocking startup & asynchronous `QThreadPool` Fast MDA execution on Golden JE-180
     (proving solver executes off the Qt GUI thread while UI heartbeat ticks cleanly).
  3. `SpecEditorWidget` (exact 32 Canonical Bus vars, 20-2000 N envelope, Golden JE-180 reload).
  4. `GateInspectorWidget` (exact 124 gates = 102 HARD_BLOCK + 22 WARNING, all filter modes
     `ALL / PASS / FAIL / WARNING / PENDING_3D_SOLVE`, 7 remote 3D pending gates, negative FAIL trip).
  5. `DataGapBarWidget` (exact 20 immutable `DATA_GAP_P0` badges matching `MasterGraph`).
  6. `Viewport3DWidget` (8 read-only STL blocks, 4 section modes, DfAM overhang <45 deg overlay,
     valid multi-view PNG rendering, `qt3d_lightweight_fallback`, and isolated `pyvista_vtk_embedded_qt` test).
  7. `ParetoPlotsWidget` (MDA convergence plot & SAE AS755 Stations 0-2-3-4-5-9 summary).
  8. Real measured RSS RAM telemetry & 100% read-only preservation of JE-180, papers/, docs/software_specs/.
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, List, Optional

# Enforce headless offscreen Qt platform before importing PySide6
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtCore, QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger, AuditLedgerError
from turbojet_studio.core.master_graph_loader import CANONICAL_BUS_VARS, load_master_graph
from turbojet_studio.solvers.je180_golden_adapter import (
    compute_protected_tree_manifest,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.env_probe import (
    BACKEND_OFFSCREEN_PNG,
    BACKEND_PYVISTA_VTK,
    BACKEND_QT3D_LIGHTWEIGHT,
    GUIEnvironmentReport,
    MemorySnapshot,
    PackageStatus,
    measure_memory,
    probe_gui_environment,
    select_viewport_backend,
)
from turbojet_studio.ui.main_window import TurbojetMainWindow
from turbojet_studio.ui.pareto_plots import SAE_AS755_STATIONS
from turbojet_studio.ui.viewport_3d import ENGINE_STL_SPECS


def _pump_until(predicate, timeout_s: float = 15.0, step_ms: int = 10) -> bool:
    """Process Qt events cleanly until `predicate()` becomes True or timeout expires."""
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


class TestTurbojetStudioUIM2(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot()
        cls.engine = ASTGateEngine(cls.graph)
        cls.protected_before = compute_protected_tree_manifest(
            cls.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )

    def _create_window(
        self,
        *,
        requested_backend: str = "auto",
        ram_usage_pct_override: Optional[float] = 72.0,
    ) -> TurbojetMainWindow:
        ctrl = StudioController(
            graph=self.graph,
            golden_snapshot=self.snap,
            gate_engine=self.engine,
        )
        win = TurbojetMainWindow(
            controller=ctrl,
            repo_root=self.graph.repo_root,
            requested_backend=requested_backend,
            ram_limit_pct=65.0,
            ram_usage_pct_override=ram_usage_pct_override,
        )
        win.show()
        self.app.processEvents()
        self.addCleanup(self._cleanup_window, win)
        return win

    def _cleanup_window(self, win: TurbojetMainWindow) -> None:
        win.close()
        win.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        gc.collect()

    def test_01_gui_env_probe_and_automatic_ram_fallback_policy(self) -> None:
        env = probe_gui_environment()
        # Verify all 4 target packages exist on Python 3.11.5 without eagerly loading VTK/PyVista
        self.assertTrue(env.pyside6.available)
        self.assertTrue(env.qt3d.available)
        self.assertTrue(env.pyvista.available)
        self.assertTrue(env.pyvistaqt.available)
        self.assertTrue(env.vtk.available)
        self.assertNotIn("vtk", sys.modules, "probe_gui_environment must NOT eagerly import vtk")
        self.assertNotIn("pyvista", sys.modules, "probe_gui_environment must NOT eagerly import pyvista")

        def _fake_env(
            *,
            qpa: str = "windows",
            offscreen: bool = False,
            has_pv: bool = True,
            has_qt3d: bool = True,
            ram_pct: float = 45.0,
        ) -> GUIEnvironmentReport:
            return GUIEnvironmentReport(
                pyside6=PackageStatus("PySide6", True, "6.12.1"),
                qt3d=PackageStatus("PySide6.Qt3DExtras", has_qt3d, "6.12.1" if has_qt3d else None),
                pyvista=PackageStatus("pyvista", has_pv, "0.49.3" if has_pv else None),
                pyvistaqt=PackageStatus("pyvistaqt", has_pv, "0.14.1" if has_pv else None),
                vtk=PackageStatus("vtk", has_pv, "9.7.2" if has_pv else None),
                qpa_platform=qpa,
                is_offscreen_platform=offscreen,
                memory=MemorySnapshot(55.0, 0.7, ram_pct, 8.0, 8.0 * (1.0 - ram_pct / 100.0)),
            )

        # Case A: Nominal RAM <= 65% on Windows desktop -> pyvista_vtk_embedded_qt
        d_low = select_viewport_backend("auto", ram_limit_pct=65.0, env_report=_fake_env(ram_pct=48.0))
        self.assertEqual(d_low.selected_backend, BACKEND_PYVISTA_VTK)
        self.assertFalse(d_low.fallback_triggered)
        self.assertEqual(d_low.decimation_stride, 1)

        # Case B: Host RAM > 65% (72%) on Windows desktop -> qt3d_lightweight_fallback
        d_ram_qt3d = select_viewport_backend("auto", ram_limit_pct=65.0, env_report=_fake_env(ram_pct=72.0))
        self.assertEqual(d_ram_qt3d.selected_backend, BACKEND_QT3D_LIGHTWEIGHT)
        self.assertTrue(d_ram_qt3d.fallback_triggered)
        self.assertEqual(d_ram_qt3d.decimation_stride, 2)

        # Case C: Host RAM > 65% under headless offscreen -> offscreen_multiview_png
        d_ram_off = select_viewport_backend(
            "auto", ram_limit_pct=65.0, env_report=_fake_env(qpa="offscreen", offscreen=True, ram_pct=72.0)
        )
        self.assertEqual(d_ram_off.selected_backend, BACKEND_OFFSCREEN_PNG)
        self.assertTrue(d_ram_off.fallback_triggered)

        # Case D: Severe RAM > 82% even on desktop -> offscreen_multiview_png with 4x decimation
        d_sev = select_viewport_backend("auto", ram_limit_pct=65.0, env_report=_fake_env(ram_pct=88.0))
        self.assertEqual(d_sev.selected_backend, BACKEND_OFFSCREEN_PNG)
        self.assertTrue(d_sev.fallback_triggered)
        self.assertEqual(d_sev.decimation_stride, 4)

        # Case E: Missing PyVista/VTK at low RAM -> cascades Qt3D -> offscreen PNG
        d_no_pv = select_viewport_backend("auto", env_report=_fake_env(has_pv=False, has_qt3d=True, ram_pct=40.0))
        self.assertEqual(d_no_pv.selected_backend, BACKEND_QT3D_LIGHTWEIGHT)
        self.assertTrue(d_no_pv.fallback_triggered)

        d_no_3d = select_viewport_backend("auto", env_report=_fake_env(has_pv=False, has_qt3d=False, ram_pct=40.0))
        self.assertEqual(d_no_3d.selected_backend, BACKEND_OFFSCREEN_PNG)
        self.assertTrue(d_no_3d.fallback_triggered)

    def test_02_nonblocking_startup_and_async_qthreadpool_fast_mda_je180(self) -> None:
        t0 = time.perf_counter()
        win = self._create_window(requested_backend="auto", ram_usage_pct_override=72.0)
        startup_s = time.perf_counter() - t0
        self.assertLess(startup_s, 5.0, f"MainWindow startup took too long: {startup_s:.2f} s")

        # Verify RAM > 65% fallback stayed active without eagerly importing VTK/PyVista
        self.assertEqual(win.viewport_3d.active_backend, BACKEND_OFFSCREEN_PNG)
        self.assertEqual(win.controller.state["viewport_3d_backend"], BACKEND_OFFSCREEN_PNG)
        self.assertNotIn("vtk", sys.modules)
        self.assertNotIn("pyvista", sys.modules)

        # Measure main-thread UI responsiveness while Fast MDA executes on QThreadPool
        completed_results: List[Any] = []
        win.controller.solve_completed.connect(completed_results.append)

        heartbeat_ticks = 0

        def _tick() -> None:
            nonlocal heartbeat_ticks
            heartbeat_ticks += 1

        hb_timer = QtCore.QTimer()
        hb_timer.setInterval(10)
        hb_timer.timeout.connect(_tick)
        hb_timer.start()

        # Click Run Fast MDA (<2 s) button on Golden JE-180
        win.spec_editor._solve_btn.click()
        self.assertTrue(win.controller.is_solving)
        self.assertFalse(win.spec_editor._solve_btn.isEnabled())

        done = _pump_until(lambda: len(completed_results) == 1, timeout_s=15.0)
        hb_timer.stop()

        self.assertTrue(done, "Async Fast MDA on QThreadPool timed out")
        self.assertFalse(win.controller.is_solving)
        self.assertTrue(win.spec_editor._solve_btn.isEnabled())
        self.assertGreaterEqual(heartbeat_ticks, 2, "UI event loop appeared blocked during Fast MDA solve")
        self.assertIsNotNone(win.controller.last_worker_thread_ident)
        self.assertNotEqual(
            win.controller.last_worker_thread_ident,
            win.controller.main_thread_ident,
            "Fast MDA worker must run OFF the Qt GUI main thread!",
        )

        res = completed_results[0]
        self.assertTrue(res.converged)
        self.assertLess(res.elapsed_s, 2.0, f"Fast MDA exceeded 2.0 s SLA: {res.elapsed_s:.3f} s")
        self.assertIsNotNone(res.golden_regression)
        assert res.golden_regression is not None
        self.assertTrue(res.golden_regression.passes_drift_gate)
        self.assertLessEqual(res.golden_regression.thrust_drift_pct, 0.5)
        self.assertLessEqual(res.golden_regression.tsfc_total_drift_pct, 0.5)

        # Gate verdict & SHA-256 Audit Ledger check
        self.assertEqual(res.gate_report.total_gates, 124)
        self.assertEqual(res.gate_report.hard_block_passed, 102)
        self.assertEqual(res.gate_report.hard_block_failed, 0)
        self.assertEqual(res.gate_report.warning_triggered, 9)
        self.assertEqual(res.gate_report.overall_verdict, "PENDING_3D_SOLVE")

        ok_chain, errs = win.controller.ledger.verify_chain(reload_from_disk=False)
        self.assertTrue(ok_chain, f"Ledger chain failed: {errs}")
        self.assertGreaterEqual(len(win.controller.ledger), 3)

    def test_03_spec_editor_32_bus_vars_20_to_2000N_and_golden_reload(self) -> None:
        win = self._create_window()
        ed = win.spec_editor

        # Exact 32 Canonical Bus variables present and in canonical order
        self.assertEqual(ed.bus_row_count, 32)
        self.assertEqual(ed.bus_variable_names, CANONICAL_BUS_VARS)
        self.assertEqual(ed.collect_edited_updates(), {}, "No dirty edits expected immediately after set_state")

        # Verify 20-2000 N range clamping on mission thrust controls
        ed.set_bus_value("F_sls_target_N", 5.0)
        self.assertEqual(ed.get_bus_value("F_sls_target_N"), 20.0)
        ed.set_bus_value("F_sls_target_N", 5000.0)
        self.assertEqual(ed.get_bus_value("F_sls_target_N"), 2000.0)
        ed.set_bus_value("F_sls_target_N", 800.0)
        self.assertEqual(ed.get_bus_value("F_sls_target_N"), 800.0)

        # Invalid out-of-range programmatic edit must emit validation_error without crashing
        val_errors: List[str] = []
        win.controller.validation_error.connect(val_errors.append)
        bad_id = win.controller.request_fast_mda_solve({"PR_c": 99.0})
        self.assertIsNone(bad_id)
        self.assertEqual(len(val_errors), 1)
        self.assertTrue(win._alert_banner.isVisible())

        # Explore 150 N and 2000 N presets asynchronously, then reload Golden JE-180
        completed: List[Any] = []
        win.controller.solve_completed.connect(completed.append)

        win.controller.apply_thrust_preset(150.0, run_solve=True)
        self.assertTrue(_pump_until(lambda: len(completed) == 1, timeout_s=15.0))
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 150.0, delta=1.0)
        mdot_150 = float(win.controller.state["mdot_air_kg_s"])

        win.controller.apply_thrust_preset(2000.0, run_solve=True)
        self.assertTrue(_pump_until(lambda: len(completed) == 2, timeout_s=15.0))
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 2000.0, delta=10.0)
        self.assertGreater(float(win.controller.state["mdot_air_kg_s"]), mdot_150 * 8.0)

        # Reload Golden JE-180 via button and re-solve
        ed._golden_btn.click()
        self.assertAlmostEqual(ed.get_bus_value("F_sls_target_N"), 800.0, places=3)
        self.assertAlmostEqual(ed.get_bus_value("PR_c"), 4.5, places=3)
        self.assertAlmostEqual(ed.get_bus_value("Tt4_K"), 1200.0, places=3)

        ed.set_auto_scale_geometry(False)
        ed._solve_btn.click()
        self.assertTrue(_pump_until(lambda: len(completed) == 3, timeout_s=15.0))
        self.assertEqual(completed[-1].gate_report.hard_block_passed, 102)
        self.assertLessEqual(completed[-1].golden_regression.thrust_drift_pct, 0.5)

        # Extreme off-design flight boundary edited via UI (alt=12000 m, M0=0.8):
        # must complete cleanly off GUI thread and fail closed via AST gates (REJECT), zero crash!
        failed_msgs: List[str] = []
        win.controller.solve_failed.connect(failed_msgs.append)
        ed.set_bus_value("alt_m", 12000.0)
        ed.set_bus_value("M0", 0.8)
        ed._solve_btn.click()
        self.assertTrue(_pump_until(lambda: len(completed) == 4, timeout_s=15.0))
        self.assertEqual(failed_msgs, [])
        self.assertEqual(completed[-1].gate_report.overall_verdict, "REJECT")
        self.assertGreater(completed[-1].gate_report.hard_block_failed, 0)

    def test_04_gate_inspector_124_gates_filters_and_negative_fail_trip(self) -> None:
        win = self._create_window()
        gi = win.gate_inspector

        # Run Fast MDA on Golden JE-180 first so all 124 gates reflect live solved state
        done_flag: List[Any] = []
        win.controller.solve_completed.connect(done_flag.append)
        win.controller.request_fast_mda_solve()
        self.assertTrue(_pump_until(lambda: len(done_flag) == 1, timeout_s=15.0))

        # Exact 124 schema gates (102 HARD_BLOCK + 22 WARNING) + 7 remote 3D contract gates
        self.assertEqual(gi.total_gate_rows, 124)
        self.assertEqual(gi.remote_3d_gate_count, 7)
        self.assertEqual(gi.remote_3d_pending_count, 7)

        gi.set_status_filter("ALL")
        self.assertEqual(len(gi.visible_gate_ids()), 124)

        gi.set_severity_filter("HARD_BLOCK")
        self.assertEqual(len(gi.visible_gate_ids()), 102)
        gi.set_severity_filter("WARNING")
        self.assertEqual(len(gi.visible_gate_ids()), 22)
        gi.set_severity_filter("ALL")

        gi.set_status_filter("PASS")
        self.assertEqual(len(gi.visible_gate_ids()), 115)  # 102 HB + 13 passing W

        gi.set_status_filter("FAIL")
        self.assertEqual(len(gi.visible_gate_ids()), 0)

        gi.set_status_filter("WARNING")
        self.assertEqual(len(gi.visible_gate_ids()), 9)

        gi.set_status_filter("PENDING_3D_SOLVE")
        pending_ids = set(gi.visible_gate_ids())
        self.assertGreaterEqual(len(pending_ids), 7)
        for must_be_pending in ("GATE-08-15", "GATE-08-14", "GATE-08-11", "GATE-05-12", "GATE-07-16"):
            self.assertIn(must_be_pending, pending_ids)

        # Subsystem filter + search
        gi.set_status_filter("ALL")
        gi.set_subsystem_filter("08_software_arch_llm_mdo")
        self.assertEqual(len(gi.visible_gate_ids()), 17)
        gi.set_subsystem_filter("ALL")
        gi.set_search_text("IN718")
        self.assertGreaterEqual(len(gi.visible_gate_ids()), 3)
        gi.set_search_text("")

        # Negative safety trip: breach IN718 hot-rotor lock and verify FAIL filter catches it
        bad_state = win.controller.state.with_updates(
            {"in718_rotor_allowed": True},
            graph=self.graph,
            validate_ranges=False,
            provenance="ui_neg_trip_in718",
        )
        bad_rep = win.controller.gate_engine.evaluate_all(bad_state)
        gi.update_report(bad_rep, bad_state)
        gi.set_status_filter("FAIL")
        failed_visible = set(gi.visible_gate_ids())
        self.assertEqual(bad_rep.overall_verdict, "REJECT")
        for expected_gid in ("GATE-04-09", "GATE-05-12", "GATE-07-05", "GATE-08-04", "GATE-08-03"):
            self.assertIn(expected_gid, failed_visible)

        # Full 3D signoff clears PENDING_3D_SOLVE to 0
        signed_state = win.controller.state.with_updates(
            {
                "remote_3d_gates_passed_count": 7,
                "remote_3d_gates_pending_count": 0,
                "remote_cfd_mass_balance_err_max_pct": 0.12,
                "remote_cfd_yplus_max": 1.8,
                "remote_ross_completed": True,
                "calculix_3d_inherent_strain_verified": True,
                "hil_verification_completed": True,
                "qa_build_plate_zero_qualified": True,
            },
            graph=self.graph,
            validate_ranges=False,
            provenance="ui_signoff_pending_clear",
        )
        signed_rep = win.controller.gate_engine.evaluate_all(signed_state)
        gi.update_report(signed_rep, signed_state)
        gi.set_status_filter("PENDING_3D_SOLVE")
        self.assertEqual(len(gi.visible_gate_ids()), 0)
        self.assertEqual(gi.remote_3d_pending_count, 0)

    def test_05_immutable_20_data_gap_p0_badges(self) -> None:
        win = self._create_window()
        bar = win.data_gap_bar

        self.assertTrue(bar.isVisible())
        self.assertFalse(bar.dismiss_allowed)
        self.assertEqual(bar.badge_count, 20)

        expected_ids = tuple(g.gap_id for g in self.graph.unique_data_gaps_p0)
        self.assertEqual(bar.gap_ids, expected_ids)
        for must_have in (
            "GAP-P0-OEM12",
            "GAP-P0-MICRO-TURBOJET-SURROGATE-DATASET",
            "GAP-P0-LLM-MULTISUBSYSTEM-MDO-BENCHMARK",
            "GAP-P0-REMOTE-3D-JE180-LIVE-SIGNOFF",
        ):
            self.assertIn(must_have, bar.gap_ids)
            self.assertTrue(bar.badge_button(must_have).isEnabled())

        # Non-modal inspection of read-only disclosure dialog
        dlg = bar.create_detail_dialog("GAP-P0-REMOTE-3D-JE180-LIVE-SIGNOFF")
        self.assertIn("GAP-P0-REMOTE-3D-JE180-LIVE-SIGNOFF", dlg.windowTitle())
        dlg.close()

    def test_06_viewport_3d_8_stl_blocks_sections_png_qt3d_and_pyvista_subprocess(self) -> None:
        win = self._create_window(requested_backend="auto", ram_usage_pct_override=72.0)
        vp = win.viewport_3d

        # All 8 watertight STL solids loaded read-only
        expected_parts = tuple(spec[0] for spec in ENGINE_STL_SPECS)
        self.assertEqual(len(vp.loaded_part_names), 8)
        self.assertEqual(set(vp.loaded_part_names), set(expected_parts))
        for pid in expected_parts:
            mesh = vp.part_meshes[pid]
            self.assertGreater(mesh.triangle_count, 100)
            self.assertGreaterEqual(mesh.overhang_lt45_pct, 0.0)

        # Render PNG across section cuts and overhang overlay; verify pixels actually respond to cuts
        vp.set_section_mode("quarter_cutaway")
        png_quarter = vp.render_multiview_png(640, 360)
        self.assertTrue(png_quarter.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(png_quarter), 5_000)

        vp.set_section_mode("meridional_xz")
        png_merid = vp.render_multiview_png(640, 360)
        self.assertTrue(png_merid.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertNotEqual(png_quarter, png_merid, "Meridional section must change rendered output")

        vp.set_axial_slice_mm(180.0)
        self.assertEqual(vp.section_mode, "axial_z_slice")
        png_axial = vp.render_multiview_png(640, 360)
        self.assertTrue(png_axial.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertNotEqual(png_merid, png_axial, "Axial Z-slice must change rendered output")

        vp.set_section_mode("full_3d")
        vp.set_overhang_highlight(True)
        self.assertTrue(vp.overhang_highlight_enabled)
        vp.set_part_visible("static_monolith_1_front_diffuser", False)
        png_ov = vp.render_multiview_png(640, 360)
        self.assertTrue(png_ov.startswith(b"\x89PNG\r\n\x1a\n"))

        # Empty/missing STL directory resilience edge case (zero crash, valid fallback PNG)
        with tempfile.TemporaryDirectory() as empty_dir:
            from turbojet_studio.ui.viewport_3d import Viewport3DWidget

            empty_vp = Viewport3DWidget(
                repo_root=Path(empty_dir),
                requested_backend=BACKEND_OFFSCREEN_PNG,
            )
            self.assertEqual(len(empty_vp.loaded_part_names), 0)
            empty_png = empty_vp.render_multiview_png(480, 270)
            self.assertTrue(empty_png.startswith(b"\x89PNG\r\n\x1a\n"))
            empty_vp.shutdown()
            empty_vp.close()
            empty_vp.deleteLater()

        # Test Qt3D lightweight fallback live (still zero vtk/pyvista import!)
        dec_qt3d = vp.set_backend(BACKEND_QT3D_LIGHTWEIGHT)
        self.assertEqual(dec_qt3d.selected_backend, BACKEND_QT3D_LIGHTWEIGHT)
        self.assertEqual(len(vp._qt3d_entities), 8)
        vp.set_section_mode("meridional_xz")
        self.app.processEvents()
        self.assertNotIn("vtk", sys.modules)
        self.assertNotIn("pyvista", sys.modules)
        vp.set_backend(BACKEND_OFFSCREEN_PNG)

        # Test real embedded PyVista/VTK QtInteractor in an isolated subprocess so parent RSS stays lean
        probe_code = (
            "import os, psutil; os.environ['QT_QPA_PLATFORM']='offscreen'; os.environ['QT_API']='pyside6'; "
            "from PySide6 import QtWidgets; "
            "from turbojet_studio.ui.viewport_3d import Viewport3DWidget; "
            "app = QtWidgets.QApplication([]); "
            "vp = Viewport3DWidget(requested_backend='pyvista_vtk_embedded_qt', ram_usage_pct_override=40.0); "
            "assert vp.active_backend == 'pyvista_vtk_embedded_qt', vp.active_backend; "
            "assert len(vp.loaded_part_names) == 8; "
            "vp.set_section_mode('meridional_xz'); "
            "vp.set_overhang_highlight(True); "
            "rss_mb = psutil.Process().memory_info().rss / 1048576.0; "
            "print(f'PYVISTA_LIVE_OK RSS_MB={rss_mb:.1f}'); "
            "vp.shutdown(); vp.close()"
        )
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", probe_code],
            cwd=str(self.graph.repo_root),
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Isolated PyVista/VTK embedded test failed (rc={proc.returncode}):\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}",
        )
        self.assertIn("PYVISTA_LIVE_OK", proc.stdout)

    def test_07_pareto_plots_convergence_and_sae_stations_0_2_3_4_5_9(self) -> None:
        win = self._create_window()
        done: List[Any] = []
        win.controller.solve_completed.connect(done.append)
        win.controller.request_fast_mda_solve()
        self.assertTrue(_pump_until(lambda: len(done) == 1, timeout_s=15.0))

        plots = win.pareto_plots
        win.center_tabs.setCurrentWidget(plots)
        self.app.processEvents()

        # Strict SAE AS755 station order 0-2-3-4-5-9
        self.assertEqual(plots.station_ids, SAE_AS755_STATIONS)
        self.assertEqual(plots.station_table_row_count, 6)
        self.assertGreaterEqual(len(plots.convergence_records), 2)
        self.assertLessEqual(plots.convergence_records[-1].residual_rel, 0.002)
        self.assertEqual(len(plots.history_points), 1)

        st = win.controller.state
        by_st = {r["station"]: r for r in plots.station_rows}
        self.assertAlmostEqual(by_st["0"]["T_K"], float(st["T0_K"]), places=2)
        self.assertAlmostEqual(by_st["2"]["T_K"], float(st["Tt2_K"]), places=2)
        self.assertAlmostEqual(by_st["3"]["T_K"], float(st["Tt3_K"]), places=2)
        self.assertAlmostEqual(by_st["4"]["T_K"], float(st["Tt4_K"]), places=2)
        self.assertAlmostEqual(by_st["5"]["T_K"], float(st["Tt5_K"]), places=2)
        self.assertAlmostEqual(by_st["9"]["T_K"], float(st["T9_K"]), places=2)
        self.assertAlmostEqual(by_st["3"]["P_kPa"], float(st["Pt3_Pa"]) / 1000.0, places=2)
        self.assertAlmostEqual(by_st["4"]["P_kPa"], float(st["Pt4_Pa"]) / 1000.0, places=2)
        self.assertAlmostEqual(by_st["5"]["P_kPa"], float(st["Pt5_Pa"]) / 1000.0, places=2)

        # Exercise paintEvent on all 3 QPainter charts under offscreen Qt
        for canvas in (plots._conv_canvas, plots._station_canvas, plots._pareto_canvas):
            pix = canvas.grab()
            self.assertFalse(pix.isNull())
            self.assertGreater(pix.width(), 100)
            self.assertGreater(pix.height(), 100)

    def test_08_rapid_concurrent_solves_real_rss_and_100pct_readonly_preservation(self) -> None:
        win = self._create_window(requested_backend="auto", ram_usage_pct_override=72.0)

        # Fire two rapid back-to-back async solves; stale first solve must not overwrite latest
        completed: List[Any] = []
        win.controller.solve_completed.connect(completed.append)

        win.controller.apply_thrust_preset(150.0, run_solve=True)
        win.controller.apply_thrust_preset(800.0, run_solve=True)
        self.assertTrue(_pump_until(lambda: not win.controller.is_solving and len(completed) >= 1, timeout_s=20.0))
        self.assertTrue(win.controller.wait_for_idle(5000))
        self.app.processEvents()

        # Final state MUST correspond to the latest dispatched run (800 N Golden JE-180)
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 800.0, delta=4.0)
        self.assertEqual(win.controller.gate_report.hard_block_passed, 102)

        # Real live RSS measurement in lightweight fallback mode (zero VTK/PyVista bloat)
        gc.collect()
        mem = measure_memory()
        self.assertNotIn("vtk", sys.modules)
        self.assertNotIn("pyvista", sys.modules)
        self.assertGreater(mem.process_rss_mb, 20.0)
        # When M3 (scipy + sqlite3), v1.0.1/v1.0.2 (QtSvg + QPdfWriter), or v1.1 (QtWebEngineWidgets)
        # run in the same unittest runner process prior to test_ui_m2, allow extra DLL overhead for
        # those non-M2 shared libraries while locking cold-start standalone TurbojetMainWindow RSS < 150 MB below!
        if "PySide6.QtWebEngineWidgets" in sys.modules:
            suite_rss_budget_mb = 285.0
        elif "scipy" in sys.modules or "PySide6.QtSvg" in sys.modules:
            suite_rss_budget_mb = 255.0
        else:
            suite_rss_budget_mb = 220.0
        self.assertLess(
            mem.process_rss_mb,
            suite_rss_budget_mb,
            f"Lightweight fallback mode RSS exceeded {suite_rss_budget_mb:.0f} MB budget: {mem.process_rss_mb:.1f} MB",
        )

        # Also measure genuine cold-start standalone TurbojetMainWindow RSS in an isolated process (< 150 MB!)
        cold_code = (
            "import os, sys, psutil; os.environ['QT_QPA_PLATFORM']='offscreen'; os.environ['QT_API']='pyside6'; "
            "from PySide6 import QtWidgets; "
            "from turbojet_studio.ui.main_window import TurbojetMainWindow; "
            "app = QtWidgets.QApplication([]); "
            "win = TurbojetMainWindow(requested_backend='auto', ram_usage_pct_override=72.0); "
            "win.show(); app.processEvents(); "
            "win.controller.request_fast_mda_solve(); "
            "win.controller.wait_for_idle(10000); app.processEvents(); "
            "assert 'vtk' not in sys.modules and 'pyvista' not in sys.modules; "
            "rss = psutil.Process().memory_info().rss / 1048576.0; "
            "assert rss < 150.0, f'Standalone cold-start RSS {rss:.1f} MB >= 150 MB'; "
            "print(f'COLD_FALLBACK_OK BACKEND={win.viewport_3d.active_backend} RSS_MB={rss:.1f}'); "
            "win.close()"
        )
        cold_proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", cold_code],
            cwd=str(self.graph.repo_root),
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        self.assertEqual(
            cold_proc.returncode,
            0,
            f"Cold-start RSS probe failed:\nSTDOUT:{cold_proc.stdout}\nSTDERR:{cold_proc.stderr}",
        )
        self.assertIn("COLD_FALLBACK_OK", cold_proc.stdout)
        print(
            f"\n[M2 TELEMETRY] Suite Process RSS={mem.process_rss_mb:.1f} MB ({mem.process_ram_pct:.2f}%) | "
            f"Host RAM={mem.host_ram_pct:.1f}% ({mem.host_available_gb:.2f}/{mem.host_total_gb:.2f} GB) | "
            f"{cold_proc.stdout.strip()}"
        )

        # 100% read-only preservation across JE-180, papers/, and docs/software_specs/
        protected_after = compute_protected_tree_manifest(
            self.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )
        self.assertEqual(
            self.protected_before,
            protected_after,
            "Read-only protected file under JE-180, papers/, or docs/software_specs/ was modified during M2 UI execution!",
        )

    def test_09_regression_extreme_edit_recovery_async_cancel_and_backend_reconcile(self) -> None:
        win = self._create_window(requested_backend="auto", ram_usage_pct_override=72.0)
        completed: List[Any] = []
        val_errors: List[str] = []
        win.controller.solve_completed.connect(completed.append)
        win.controller.validation_error.connect(val_errors.append)

        # 1. Extreme no-autoscale 20 N solve produces out-of-range computed parameters & REJECT
        rid1 = win.controller.request_fast_mda_solve({"F_sls_target_N": 20.0}, auto_scale_geometry=False)
        self.assertIsNotNone(rid1)
        self.assertTrue(_pump_until(lambda: len(completed) == 1, timeout_s=15.0))
        self.assertEqual(completed[-1].gate_report.overall_verdict, "REJECT")

        # Valid user recovery edit MUST succeed instead of being locked out by stale out-of-range outputs
        rid2 = win.controller.request_fast_mda_solve({"F_sls_target_N": 800.0}, auto_scale_geometry=False)
        self.assertIsNotNone(rid2)
        self.assertTrue(_pump_until(lambda: len(completed) == 2, timeout_s=15.0))
        self.assertEqual(val_errors, [])
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 800.0, delta=2.0)

        # Out-of-range and non-finite user edits MUST still be rejected strictly
        self.assertIsNone(win.controller.request_fast_mda_solve({"PR_c": 99.0}))
        self.assertIsNone(win.controller.request_fast_mda_solve({"PR_c": float("nan")}))
        self.assertEqual(len(val_errors), 2)

        # 2. Load Golden JE-180 mid-solve MUST cancel/discard stale in-flight 150 N worker
        completed.clear()
        win.spec_editor.set_auto_scale_geometry(True)
        win.controller.apply_thrust_preset(150.0, run_solve=True)
        self.assertTrue(win.controller.is_solving)
        self.assertFalse(win._act_solve.isEnabled())
        self.assertFalse(win._act_golden.isEnabled())

        win.controller.load_golden_je180(run_solve=False)
        self.assertFalse(win.controller.is_solving)
        self.assertTrue(win.spec_editor._solve_btn.isEnabled())
        self.assertTrue(win._act_solve.isEnabled())
        self.assertFalse(win.spec_editor.auto_scale_geometry)
        self.assertEqual(len(win.pareto_plots.convergence_records), 0)

        self.assertTrue(win.controller.wait_for_idle(10_000))
        self.app.processEvents()
        time.sleep(0.05)
        self.app.processEvents()
        self.assertEqual(len(completed), 0, "Stale cancelled worker must not emit solve_completed")
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 800.0, delta=1.0)

        # 3. Switching 3D backend while a solve is in flight MUST reconcile cleanly on completion
        win.viewport_3d.set_backend(BACKEND_OFFSCREEN_PNG)
        self.app.processEvents()
        win.controller.request_fast_mda_solve()
        win.viewport_3d.set_backend(BACKEND_QT3D_LIGHTWEIGHT)
        self.assertTrue(_pump_until(lambda: len(completed) == 1, timeout_s=15.0))
        self.assertEqual(win.viewport_3d.active_backend, BACKEND_QT3D_LIGHTWEIGHT)
        self.assertEqual(win.controller.state["viewport_3d_backend"], BACKEND_QT3D_LIGHTWEIGHT)
        self.assertIn(BACKEND_QT3D_LIGHTWEIGHT, win._kpi_labels["backend"].text())
        win.viewport_3d.set_backend(BACKEND_OFFSCREEN_PNG)

    def test_10_regression_1280x720_fit_partial_3d_gates_qt3d_features_and_ledger_disk(self) -> None:
        win = self._create_window(requested_backend="auto", ram_usage_pct_override=72.0)

        # 1. MainWindow MUST fit comfortably within standard 1280x720 display bounds
        ms = win.minimumSizeHint()
        self.assertLessEqual(ms.width(), 1280, f"MainWindow min width {ms.width()} exceeds 1280 px")
        self.assertLessEqual(ms.height(), 720, f"MainWindow min height {ms.height()} exceeds 720 px")
        win.resize(1280, 720)
        self.app.processEvents()
        self.assertLessEqual(win.width(), 1280)
        self.assertLessEqual(win.height(), 720)

        # 2. 20 N preset executes cleanly off GUI thread
        done: List[Any] = []
        win.controller.solve_completed.connect(done.append)
        win.spec_editor._preset_buttons[20.0].click()
        self.assertTrue(_pump_until(lambda: len(done) == 1, timeout_s=15.0))
        self.assertAlmostEqual(float(win.controller.state["F_net_N"]), 20.0, delta=1.0)

        # Clicking Load Golden JE-180 resets auto_scale_geometry=False and clears stale convergence curve
        win.spec_editor._golden_btn.click()
        self.app.processEvents()
        self.assertFalse(win.spec_editor.auto_scale_geometry)
        self.assertEqual(len(win.pareto_plots.convergence_records), 0)

        # 3. Complete PENDING_3D_SOLVE coverage (including 02/03/04 CFD gates) + honest partial ROSS mapping
        gi = win.gate_inspector
        gi.set_status_filter("PENDING_3D_SOLVE")
        pending_ids = set(gi.visible_gate_ids())
        for must_pending in ("GATE-02-12", "GATE-03-12", "GATE-04-11", "GATE-05-12", "GATE-08-11", "GATE-08-14", "GATE-08-15"):
            self.assertIn(must_pending, pending_ids)

        partial_ross = win.controller.state.with_updates(
            {
                "remote_3d_gates_passed_count": 1,
                "remote_3d_gates_pending_count": 6,
                "remote_ross_completed": True,
            },
            graph=self.graph,
            validate_ranges=False,
        )
        partial_rep = win.controller.gate_engine.evaluate_all(partial_ross)
        gi.update_report(partial_rep, partial_ross)
        self.assertEqual(gi.remote_gate_status("G4_5_ross_timoshenko"), "PASS")
        self.assertEqual(gi.remote_gate_status("G3_1_step_brep_check"), "PENDING_3D_SOLVE")
        self.assertEqual(gi.remote_3d_pending_count, 6)

        # 4. Qt3D fallback: lights, camera presets, and 3D DfAM <45 deg overhang overlay entity
        vp = win.viewport_3d
        vp.set_backend(BACKEND_QT3D_LIGHTWEIGHT)
        from PySide6 import Qt3DRender

        lights = vp._qt3d_root_entity.findChildren(Qt3DRender.Qt3DRender.QAbstractLight)
        self.assertGreaterEqual(len(lights), 2)
        vp._apply_camera_preset("front")
        self.assertGreater(vp._qt3d_window.camera().position().z(), 400.0)
        vp._apply_camera_preset("meridional")
        self.assertGreater(vp._qt3d_window.camera().position().y(), 400.0)
        vp.set_overhang_highlight(True)
        self.assertIsNotNone(vp._qt3d_overhang_entity)
        self.assertTrue(vp._qt3d_overhang_entity.isEnabled())
        self.assertGreater(vp._qt3d_overhang_renderer[3].vertexCount(), 0)
        vp.set_overhang_highlight(False)
        self.assertFalse(vp._qt3d_overhang_entity.isEnabled())
        vp.set_backend(BACKEND_OFFSCREEN_PNG)

        # 5. File-backed JSONL AuditLedger persistence across sessions & read-only protected directory guard
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger_file = Path(tmpdir) / "studio_session_audit.jsonl"
            w1 = TurbojetMainWindow(
                repo_root=self.graph.repo_root,
                ledger_path=ledger_file,
                requested_backend=BACKEND_OFFSCREEN_PNG,
            )
            w1.controller.load_golden_je180(run_solve=False)
            n1 = len(w1.controller.ledger)
            self.assertGreaterEqual(n1, 2)
            w1.close()
            w1.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            self.app.processEvents()

            # Second session reloads existing JSONL chain and appends cleanly
            w2 = TurbojetMainWindow(
                repo_root=self.graph.repo_root,
                ledger_path=ledger_file,
                requested_backend=BACKEND_OFFSCREEN_PNG,
            )
            self.assertGreater(len(w2.controller.ledger), n1)
            ok, errs = AuditLedger(ledger_path=ledger_file, repo_root=self.graph.repo_root).verify_chain(
                reload_from_disk=True
            )
            self.assertTrue(ok, f"Persisted multi-session ledger chain failed: {errs}")

            # Exported JSONL outside protected tree succeeds, while protected tree refuses write
            exported = w2.controller.export_audit_ledger(Path(tmpdir) / "exported.jsonl")
            self.assertTrue(exported.is_file())
            ok_exp, exp_errs = AuditLedger(ledger_path=exported, repo_root=self.graph.repo_root).verify_chain(
                reload_from_disk=True
            )
            self.assertTrue(ok_exp, f"Exported ledger chain failed: {exp_errs}")
            with self.assertRaises(AuditLedgerError):
                w2.controller.export_audit_ledger(self.graph.repo_root / "cad" / "illegal_ledger.jsonl")
            w2.close()
            w2.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            self.app.processEvents()

        # Re-verify 100% read-only preservation across entire protected tree after all tests
        protected_after = compute_protected_tree_manifest(
            self.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )
        self.assertEqual(self.protected_before, protected_after)


if __name__ == "__main__":
    unittest.main()
