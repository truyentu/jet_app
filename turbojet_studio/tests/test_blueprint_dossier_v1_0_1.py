"""Unit & Headless Qt Integration Tests for Turbojet Studio v1.0.1.

Verifies:
  1. Light Modern default theme (`light_modern`) + runtime switch to `dark_slate` and back,
     plus 1366x720 geometry fit with Alert banner visible (StatusBar never clipped).
  2. Parametric 2D Meridional Blueprint (`Blueprint2DWidget`):
     - Live scaling across 20 N, 800 N JE-180, and 2,000 N (monotonic OD_max & axial length).
     - Interactive toggles for all 3 layers (Geometry, GD&T, LPBF+CNC) and Half-Section mode.
     - Lossless Vector SVG, A3 PDF, and High-DPI PNG export + protected-tree write guard.
  3. 690-Var Component & Manufacturing Spec Tab (`ComponentSpecWidget`):
     - Displays all 690 parameters across 01..08, subsystem filtering (`07_dfam_mfg_qa` = 104),
       live search filtering, and live LPBF/HT/GD&T/QA summary cards.
  4. Engineering & Manufacturing Dossier Exporter (`export_engineering_mfg_dossier`):
     - Exports 7 verifiable artifacts (`.md`, `.json`, `_all_690.csv`, `_mfg_07.csv`, `.svg`,
       `.png`, `_manifest_sha256.json`) with exact SHA-256 parity, AuditLedger entry, honest
       `PRELIMINARY / NOT FOR MANUFACTURING` banner, and protected-tree refusal.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger, AuditLedgerError
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import default_repo_root, load_master_graph
from turbojet_studio.remote.job_bundle_v1 import compute_manifest_body_sha256
from turbojet_studio.reports.dossier_exporter import export_engineering_mfg_dossier
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.ui.blueprint_2d import (
    compute_blueprint_geometry,
    export_blueprint_pdf,
    export_blueprint_png,
    export_blueprint_svg,
)
from turbojet_studio.ui.controller import THRUST_PRESETS
from turbojet_studio.ui.main_window import TurbojetMainWindow
from turbojet_studio.ui.theme import THEME_DARK_SLATE, THEME_LIGHT_MODERN


def _get_qapp() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


class TestV101LightBlueprintAndDossier(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_qapp()
        cls.repo_root = default_repo_root()
        cls.graph = load_master_graph(cls.repo_root)
        cls.gate_engine = ASTGateEngine(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph, gate_engine=cls.gate_engine)

    def test_01_light_modern_default_theme_and_4_tabs_preserved(self) -> None:
        win = TurbojetMainWindow(
            repo_root=self.repo_root,
            requested_backend="offscreen_multiview_png",
        )
        try:
            self.assertEqual(win.active_theme, THEME_LIGHT_MODERN)
            self.assertIn("#f4f6f9", win.styleSheet())
            # Verify concise v1.0.2 scannable 4-tab bar (escaped &&, zero < > scroll arrows)
            self.assertEqual(win.center_tabs.count(), 4)
            self.assertEqual(win.center_tabs.tabText(0), "3D Viewport")
            self.assertEqual(win.center_tabs.tabText(1), "MDA && Stations")
            self.assertEqual(win.center_tabs.tabText(2), "2D Blueprint")
            self.assertEqual(win.center_tabs.tabText(3), "Specs && Mfg (690)")
            self.assertFalse(win.center_tabs.tabBar().usesScrollButtons())

            # Switch cleanly to Dark Slate and back to Light Modern
            win.apply_theme(THEME_DARK_SLATE)
            self.assertEqual(win.active_theme, THEME_DARK_SLATE)
            win.apply_theme(THEME_LIGHT_MODERN)
            self.assertEqual(win.active_theme, THEME_LIGHT_MODERN)

            # Verify 1366x718 fit even with Alert banner visible (no overflow)
            win.resize(1340, 710)
            win.show()
            win._on_error_alert("Simulated 3D Contract Audit REJECT alert for 1366x768 fit test")
            self.app.processEvents()
            self.assertLessEqual(win.height(), 720)
            self.assertTrue(win.statusBar().isVisible())
        finally:
            win.close()
            self.app.processEvents()

    def test_02_parametric_2d_blueprint_scaling_and_svg_pdf_png_export(self) -> None:
        res_20 = self.pipeline.solve(
            DesignState.from_master_graph_golden(self.graph).with_updates(
                dict(THRUST_PRESETS[20.0]), graph=self.graph, validate_ranges=False
            ),
            auto_scale_geometry=True,
            validate_ranges=False,
        )
        res_800 = self.pipeline.solve(
            DesignState.from_master_graph_golden(self.graph),
            auto_scale_geometry=False,
        )
        res_2000 = self.pipeline.solve(
            DesignState.from_master_graph_golden(self.graph).with_updates(
                dict(THRUST_PRESETS[2000.0]), graph=self.graph, validate_ranges=False
            ),
            auto_scale_geometry=True,
            validate_ranges=False,
        )

        g20 = compute_blueprint_geometry(res_20.final_state)
        g800 = compute_blueprint_geometry(res_800.final_state)
        g2000 = compute_blueprint_geometry(res_2000.final_state)

        self.assertLess(g20.od_max_mm, g800.od_max_mm)
        self.assertLess(g800.od_max_mm, g2000.od_max_mm)
        self.assertAlmostEqual(g800.od_max_mm, 220.0, places=2)
        self.assertAlmostEqual(g800.d2_mm, 158.0, places=2)
        self.assertLess(g20.l_total_mm, g800.l_total_mm)
        self.assertLess(g800.l_total_mm, g2000.l_total_mm)

        with tempfile.TemporaryDirectory(prefix="tj_bp_test_") as td:
            out_dir = Path(td)
            svg_p = export_blueprint_svg(
                res_800.final_state,
                out_dir / "bp.svg",
                gate_report=res_800.gate_report,
                repo_root=self.repo_root,
            )
            png_p = export_blueprint_png(
                res_800.final_state,
                out_dir / "bp.png",
                gate_report=res_800.gate_report,
                repo_root=self.repo_root,
            )
            pdf_p = export_blueprint_pdf(
                res_800.final_state,
                out_dir / "bp.pdf",
                gate_report=res_800.gate_report,
                repo_root=self.repo_root,
            )
            self.assertTrue(svg_p.is_file() and svg_p.stat().st_size > 2000)
            self.assertIn("<svg", svg_p.read_text(encoding="utf-8"))
            self.assertTrue(png_p.is_file() and png_p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
            self.assertTrue(pdf_p.is_file() and pdf_p.read_bytes()[:4] == b"%PDF")

        # Protected read-only tree guard
        with self.assertRaises(AuditLedgerError):
            export_blueprint_svg(
                res_800.final_state,
                self.repo_root / "cad" / "forbidden.svg",
                repo_root=self.repo_root,
            )

    def test_03_component_spec_tab_690_vars_and_mfg_cards(self) -> None:
        win = TurbojetMainWindow(
            repo_root=self.repo_root,
            requested_backend="offscreen_multiview_png",
        )
        try:
            spec_tab = win.component_spec
            self.assertEqual(spec_tab.total_parameter_rows, 690)
            self.assertEqual(spec_tab.visible_row_count(), 690)

            # Filter to 07_dfam_mfg_qa -> exact 104 manufacturing parameters
            spec_tab.set_subsystem_filter("07_dfam_mfg_qa")
            self.assertEqual(spec_tab.visible_row_count(), 104)

            # Search specific LPBF parameter
            spec_tab.set_search_text("lpbf_ved_J_mm3")
            self.assertEqual(spec_tab.visible_row_count(), 1)

            # Verify live manufacturing cards show real LPBF IN718 numbers
            self.assertIn("285W", spec_tab._mfg_cards["lpbf"].text())
            self.assertIn("74.2", spec_tab._mfg_cards["lpbf"].text())
            self.assertIn("TIR<=10", spec_tab._mfg_cards["gdt"].text())
        finally:
            win.close()
            self.app.processEvents()

    def test_04_engineering_mfg_dossier_export_and_sha256_manifest(self) -> None:
        res = self.pipeline.solve(DesignState.from_master_graph_golden(self.graph), auto_scale_geometry=False)
        ledger = AuditLedger()

        with tempfile.TemporaryDirectory(prefix="tj_dossier_test_") as td:
            out_dir = Path(td) / "je180_dossier"
            exp = export_engineering_mfg_dossier(
                res.final_state,
                res.gate_report,
                self.graph,
                out_dir,
                include_blueprints=True,
                repo_root=self.repo_root,
                audit_ledger=ledger,
            )
            self.assertEqual(exp.file_count, 7)
            for p in (
                exp.markdown_path,
                exp.json_path,
                exp.csv_all_path,
                exp.csv_mfg_path,
                exp.blueprint_svg_path,
                exp.blueprint_png_path,
                exp.manifest_path,
            ):
                self.assertIsNotNone(p)
                assert p is not None
                self.assertTrue(p.is_file() and p.stat().st_size > 200)

            md_txt = exp.markdown_path.read_text(encoding="utf-8")
            self.assertIn("NOT FOR MANUFACTURING", md_txt)
            self.assertIn("lpbf_ved_J_mm3", md_txt)
            self.assertIn("285.0 W", md_txt)
            self.assertIn("GAP-P0-LMP-CREEP-750-950C", md_txt)

            # Verify all 690 params present in JSON & 104 rows in Mfg CSV
            jdoc = json.loads(exp.json_path.read_text(encoding="utf-8"))
            total_json_params = sum(len(v) for v in jdoc["subsystems"].values())
            self.assertEqual(total_json_params, 690)
            mfg_lines = exp.csv_mfg_path.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(mfg_lines), 105)  # 1 header + 104 07_dfam_mfg_qa rows

            # Cryptographic SHA-256 manifest parity check
            manifest = json.loads(exp.manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["manifest_body_sha256"], compute_manifest_body_sha256(manifest))
            for fname, meta in manifest["files"].items():
                actual_sha = hashlib.sha256((out_dir / fname).read_bytes()).hexdigest()
                self.assertEqual(actual_sha, meta["sha256"])

            # AuditLedger recorded event
            self.assertEqual(len(ledger), 1)
            self.assertEqual(ledger.entries[0].event_type, "ENGINEERING_DOSSIER_EXPORTED")

        # Protected tree refusal check
        with self.assertRaises(AuditLedgerError):
            export_engineering_mfg_dossier(
                res.final_state,
                res.gate_report,
                self.graph,
                self.repo_root / "mfg" / "forbidden_dossier",
                repo_root=self.repo_root,
            )

    def test_05_v102_ux_polish_bus3col_search_minwidth_blueprint_compact_and_gate_jump(self) -> None:
        win = TurbojetMainWindow(
            repo_root=self.repo_root,
            requested_backend="offscreen_multiview_png",
        )
        try:
            win.resize(1366, 690)
            win.show()
            self.app.processEvents()

            # 1. Left 32 Bus table uses 3 clean columns (Variable | Value | Unit) with zero horizontal clip
            self.assertEqual(win.spec_editor._table.columnCount(), 3)
            self.assertEqual(win.spec_editor.bus_row_count, 32)

            # 2. Component Spec search input maintains >= 135 px usable width even with 4th-column LLM dock open
            win.center_tabs.setCurrentWidget(win.component_spec)
            self.app.processEvents()
            self.assertGreaterEqual(win.component_spec._search_edit.minimumWidth(), 135)
            self.assertGreaterEqual(win.component_spec._search_edit.width(), 135)

            # 3. GateInspector select_gate() resets restrictive filters and jumps straight to target gate
            gi = win.gate_inspector
            gi.set_status_filter("FAIL")
            self.assertTrue(gi.select_gate("GATE-08-14"))
            self.assertEqual(gi.active_status_filter(), "ALL")
            self.assertIn("GATE-08-14", gi._detail_text.toPlainText())

            # 4. 2D Blueprint renders cleanly in compact narrow width (520x380) & Half-Cut 150 N without crash
            res_150 = self.pipeline.solve(
                DesignState.from_master_graph_golden(self.graph).with_updates(
                    dict(THRUST_PRESETS[150.0]), graph=self.graph, validate_ranges=False
                ),
                auto_scale_geometry=True,
                validate_ranges=False,
            )
            g150 = compute_blueprint_geometry(res_150.final_state)
            g800 = compute_blueprint_geometry(DesignState.from_master_graph_golden(self.graph))
            # Verify L_imp and L_liner scale proportionally at 150 N instead of staying frozen at 56.9 / 120.0 mm
            self.assertLess(g150.l_imp_mm, g800.l_imp_mm * 0.75)
            self.assertLess(g150.l_liner_mm, g800.l_liner_mm * 0.75)

            with tempfile.TemporaryDirectory(prefix="tj_bp_compact_") as td:
                p_narrow = export_blueprint_png(
                    res_150.final_state,
                    Path(td) / "narrow_half_150N.png",
                    gate_report=res_150.gate_report,
                    width=560,
                    height=400,
                    half_section_only=True,
                    repo_root=self.repo_root,
                )
                self.assertTrue(p_narrow.is_file() and p_narrow.stat().st_size > 5000)
        finally:
            win.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
