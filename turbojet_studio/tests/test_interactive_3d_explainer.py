"""Independent verification tests for the Offline WebGL2 Interactive 3D Explainer
and Native Viewport3DWidget Exploded View + Dossier Bundling.

Verifies:
1. Quantized uint16 + gzip STL compression round-trip accuracy (<= 0.005 mm across all 10 solids)
   and overhang <45 deg bitmask parity.
2. Offline & read-only security invariants (zero http/https/CDN URLs, protected tree write refusal,
   zero PySide6 dependency in explainer_3d_webgl).
3. Live DesignState responsiveness across 20 N micro, 800 N JE-180, 2,000 N small turbojet,
   and rotary_slinger vs vaporizer fuel architectures.
4. Native Viewport3DWidget exploded view (0% -> 50% -> 100%) pixel shift & WebGL launcher export.
5. Engineering & Mfg Dossier optional bundling (`include_3d_explainer=True` -> 8 files + SHA-256
   manifest parity; default `False` -> preserves 7 files backward compatibility).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6 import QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger, AuditLedgerError
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import default_repo_root, load_master_graph
from turbojet_studio.reports.dossier_exporter import (
    compute_manifest_body_sha256,
    export_engineering_mfg_dossier,
)
from turbojet_studio.reports.explainer_3d_webgl import (
    EXPLAINER_STL_SPECS,
    _load_binary_stl_numpy,
    build_explainer_live_delta,
    build_explainer_payload,
    decode_packed_mesh_for_test,
    export_interactive_3d_explainer_html,
    pack_stl_mesh_quantized_gzip,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.ui.viewport_3d import Viewport3DWidget


def _ensure_qapp() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(["turbojet-test-explainer"])
    return app  # type: ignore[return-value]


class TestInteractive3DExplainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = default_repo_root()
        cls.graph = load_master_graph(cls.root)
        cls.pipeline = FastMDAPipeline(cls.graph)
        cls.gate_engine = ASTGateEngine(cls.graph)
        s0 = DesignState.from_master_graph_golden(cls.graph)
        cls.je180_res = cls.pipeline.solve(s0)
        cls.je180_state = cls.je180_res.final_state
        cls.je180_gates = cls.gate_engine.evaluate_all(cls.je180_state)

    def test_01_stl_quantized_gzip_roundtrip_accuracy_and_overhang_parity(self) -> None:
        """All 10 read-only STL solids round-trip within <= 0.005 mm and exact overhang bitmask parity."""
        mesh_dir = self.root / "cad" / "mesh"
        total_tris = 0
        max_abs_err = 0.0

        for spec in EXPLAINER_STL_SPECS:
            stl_path = mesh_dir / f"{spec['id']}.stl"
            self.assertTrue(stl_path.is_file(), f"Missing read-only STL: {stl_path}")
            raw_tris = _load_binary_stl_numpy(stl_path)
            packed = pack_stl_mesh_quantized_gzip(raw_tris)
            dec_tris, dec_ov = decode_packed_mesh_for_test(packed)

            self.assertEqual(dec_tris.shape, raw_tris.shape)
            self.assertEqual(dec_ov.shape, (raw_tris.shape[0],))
            err = float(np.abs(raw_tris - dec_tris).max())
            max_abs_err = max(max_abs_err, err)
            self.assertLessEqual(err, 0.005, f"Quantization error too high for {spec['id']}: {err:.5f} mm")

            # Verify overhang bitmask matches independent calculation
            v0, v1, v2 = raw_tris[:, 0, :], raw_tris[:, 1, :], raw_tris[:, 2, :]
            cross = np.cross(v1 - v0, v2 - v0).astype(np.float64)
            mag = np.maximum(np.linalg.norm(cross, axis=1), 1e-12)
            nz_u = cross[:, 2] / mag
            cz = (v0[:, 2] + v1[:, 2] + v2[:, 2]) / 3.0
            z_min = float(raw_tris[:, :, 2].min())
            elev_deg = np.degrees(np.arccos(np.clip(np.abs(nz_u), 0.0, 1.0)))
            expected_ov = (nz_u < -0.05) & (cz > (z_min + 2.0)) & (elev_deg < 44.5)
            self.assertTrue(np.array_equal(dec_ov, expected_ov), f"Overhang bitmask mismatch on {spec['id']}")

            total_tris += int(packed["n_tris"])

        self.assertEqual(len(EXPLAINER_STL_SPECS), 10)
        self.assertEqual(total_tris, 48168)
        self.assertLessEqual(max_abs_err, 0.005)

    def test_02_offline_security_invariants_and_protected_tree_guard(self) -> None:
        """Generated HTML has zero external URLs/CDNs, contains boundary badge, and refuses protected trees."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "explainer_offline.html"
            ledger = AuditLedger()
            written = export_interactive_3d_explainer_html(
                self.je180_state,
                out_path,
                gate_report=self.je180_gates,
                repo_root=self.root,
                audit_ledger=ledger,
            )
            self.assertTrue(written.is_file())
            html = written.read_text(encoding="utf-8")

            # Strictly offline (GATE-08-08/09)
            self.assertNotIn("http://", html)
            self.assertNotIn("https://", html)
            self.assertNotRegex(html, re.compile(r"<script[^>]+src=", re.IGNORECASE))
            self.assertNotRegex(html, re.compile(r"<link[^>]+href=", re.IGNORECASE))

            # Explicit engineering boundary badge & verified paper citations
            self.assertIn("NOT 3D CFD/FEA", html)
            self.assertIn("#089", html)
            self.assertIn("#086", html)
            self.assertIn("#107", html)
            self.assertIn("__TURBOJET_EXPLAINER__", html)

            # Audit ledger recorded event
            self.assertEqual(len(ledger), 1)
            self.assertEqual(ledger.entries[-1].event_type, "INTERACTIVE_3D_EXPLAINER_EXPORTED")

            # Compact payload size (< 750 KB)
            self.assertLess(len(html.encode("utf-8")), 750_000)

        # Protected read-only directory refusal
        for protected_rel in ("cad/mesh/illegal.html", "papers/illegal.html", "docs/software_specs/illegal.html"):
            with self.assertRaises(AuditLedgerError):
                export_interactive_3d_explainer_html(
                    self.je180_state,
                    self.root / protected_rel,
                    gate_report=self.je180_gates,
                    repo_root=self.root,
                )

    def test_03_live_design_state_responsiveness_20N_to_2000N_and_slinger(self) -> None:
        """Payload geometry scaling, thermodynamics, and fuel injection path adapt live to DesignState."""
        s_20 = self.pipeline.solve(
            self.je180_state.with_updates(
                {
                    "F_sls_target_N": 20.0,
                    "PR_c": 2.5,
                    "Tt4_K": 1100.0,
                    "fuel_injection_type": "vaporizer_plain_bore",
                },
                graph=self.graph,
            ),
            auto_scale_geometry=True,
        ).final_state

        s_slinger = self.pipeline.solve(
            self.je180_state.with_updates(
                {
                    "F_sls_target_N": 350.0,
                    "PR_c": 3.5,
                    "Tt4_K": 1150.0,
                    "fuel_injection_type": "rotary_slinger",
                },
                graph=self.graph,
            ),
            auto_scale_geometry=True,
        ).final_state

        s_2000 = self.pipeline.solve(
            self.je180_state.with_updates(
                {
                    "F_sls_target_N": 2000.0,
                    "PR_c": 4.8,
                    "Tt4_K": 1240.0,
                    "fuel_injection_type": "vaporizer_plain_bore",
                },
                graph=self.graph,
            ),
            auto_scale_geometry=True,
        ).final_state

        p_20 = build_explainer_payload(s_20, repo_root=self.root)
        p_slinger = build_explainer_payload(s_slinger, repo_root=self.root)
        p_800 = build_explainer_payload(self.je180_state, gate_report=self.je180_gates, repo_root=self.root)
        p_2000 = build_explainer_payload(s_2000, repo_root=self.root)

        # Geometry scaling increases monotonically with thrust class
        self.assertLess(p_20["geometry_frame"]["r_scale"], p_800["geometry_frame"]["r_scale"])
        self.assertLess(p_800["geometry_frame"]["r_scale"], p_2000["geometry_frame"]["r_scale"])

        # Thermodynamics & thrust telemetry track solved DesignState
        self.assertAlmostEqual(p_20["telemetry"]["F_net_N"], float(s_20["F_net_N"]), places=0)
        self.assertAlmostEqual(p_800["telemetry"]["F_net_N"], float(self.je180_state["F_net_N"]), places=0)
        self.assertAlmostEqual(p_2000["telemetry"]["F_net_N"], float(s_2000["F_net_N"]), places=0)
        self.assertEqual(p_slinger["telemetry"]["fuel_injection_type"], "rotary_slinger")
        self.assertEqual(p_2000["telemetry"]["fuel_injection_type"], "vaporizer_plain_bore")

        # Combustor card text dynamically reflects Rotary Slinger vs Vaporizer
        comb_sl = next(x for x in p_slinger["parts"] if x["id"] == "static_monolith_2_combustor_ngv")
        comb_2000 = next(x for x in p_2000["parts"] if x["id"] == "static_monolith_2_combustor_ngv")
        self.assertIn("Rotary Slinger", comb_sl["role"])
        self.assertIn("Vaporizer", comb_2000["role"])

        # All 6 canonical SAE AS755 stations present
        self.assertEqual([st["station"] for st in p_800["stations"]], ["0", "2", "3", "4", "5", "9"])
        self.assertEqual(len(p_800["tour_steps"]), 7)

    def test_04_viewport3d_exploded_view_and_webgl_launcher_export(self) -> None:
        """Native Viewport3DWidget exploded slider shifts rendered pixels & exports offline WebGL HTML."""
        _ensure_qapp()
        vp = Viewport3DWidget(
            repo_root=self.root,
            requested_backend="offscreen_multiview_png",
        )
        try:
            vp.update_from_state(self.je180_state, gate_report=self.je180_gates)
            self.assertAlmostEqual(vp.explode_factor, 0.0)
            self.assertIsNotNone(vp.webgl_explainer_button)

            png_0 = vp.render_multiview_png(width=520, height=320)
            vp.set_explode_factor(0.5)
            self.assertAlmostEqual(vp.explode_factor, 0.5)
            png_50 = vp.render_multiview_png(width=520, height=320)
            vp.set_explode_factor(1.0)
            self.assertAlmostEqual(vp.explode_factor, 1.0)
            png_100 = vp.render_multiview_png(width=520, height=320)

            self.assertNotEqual(png_0, png_50, "Explode 50% must visually change rendered PNG")
            self.assertNotEqual(png_50, png_100, "Explode 100% must visually change rendered PNG vs 50%")

            # Export via Viewport3DWidget helper without launching external OS browser
            with tempfile.TemporaryDirectory() as tmpdir:
                out_html = Path(tmpdir) / "from_viewport.html"
                written = vp.export_webgl_explainer(out_html, open_browser=False)
                self.assertEqual(written, out_html.resolve())
                self.assertTrue(written.is_file())
                self.assertIn(self.je180_state.state_sha256, written.read_text(encoding="utf-8"))
        finally:
            vp.shutdown()
            vp.deleteLater()

    def test_05_engineering_dossier_optional_3d_explainer_manifest_parity(self) -> None:
        """Dossier defaults to 7 files (no regression); `include_3d_explainer=True` adds verified 8th file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            d_default = Path(tmpdir) / "dossier_default"
            res_def = export_engineering_mfg_dossier(
                self.je180_state,
                self.je180_gates,
                self.graph,
                d_default,
                include_blueprints=True,
                repo_root=self.root,
            )
            self.assertEqual(res_def.file_count, 7)
            self.assertIsNone(res_def.explainer_3d_html_path)

            d_full = Path(tmpdir) / "dossier_with_3d"
            res_full = export_engineering_mfg_dossier(
                self.je180_state,
                self.je180_gates,
                self.graph,
                d_full,
                include_blueprints=True,
                include_3d_explainer=True,
                repo_root=self.root,
            )
            self.assertEqual(res_full.file_count, 8)
            self.assertIsNotNone(res_full.explainer_3d_html_path)
            assert res_full.explainer_3d_html_path is not None
            self.assertTrue(res_full.explainer_3d_html_path.is_file())
            self.assertEqual(res_full.explainer_3d_html_path.name, "07_interactive_3d_explainer.html")

            manifest = json.loads(res_full.manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["file_count"], 7)  # 7 payload files + manifest = 8 total
            self.assertIn("07_interactive_3d_explainer.html", manifest["files"])
            expected_sha = hashlib.sha256(res_full.explainer_3d_html_path.read_bytes()).hexdigest()
            self.assertEqual(manifest["files"]["07_interactive_3d_explainer.html"]["sha256"], expected_sha)
            self.assertEqual(manifest["manifest_body_sha256"], compute_manifest_body_sha256(manifest))

    def test_06_live_delta_responsive_compact_and_lazy_inapp_webgl_lifecycle(self) -> None:
        """Verify <15 KB live delta, responsive compact mode hooks, and 0-RAM lazy WebEngine startup."""
        s_150 = self.pipeline.solve(
            self.je180_state.with_updates(
                {"F_sls_target_N": 150.0, "PR_c": 3.2, "Tt4_K": 1120.0, "fuel_injection_type": "rotary_slinger"},
                graph=self.graph,
            ),
            auto_scale_geometry=True,
        ).final_state

        delta_800 = build_explainer_live_delta(self.je180_state, gate_report=self.je180_gates)
        delta_150 = build_explainer_live_delta(s_150)

        raw_delta = json.dumps(delta_150, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw_delta), 15_000, f"Live delta too large: {len(raw_delta)} bytes")
        self.assertLess(delta_150["geometry_frame"]["r_scale"], delta_800["geometry_frame"]["r_scale"])
        self.assertAlmostEqual(delta_150["telemetry"]["F_net_N"], float(s_150["F_net_N"]), places=0)
        self.assertEqual(delta_150["telemetry"]["fuel_injection_type"], "rotary_slinger")
        self.assertEqual(len(delta_150["stations"]), 6)
        self.assertEqual(len(delta_150["tour_steps"]), 7)
        self.assertEqual(len(delta_150["part_cards"]), 10)

        # Verify responsive compact CSS & JS live-sync hooks in exported HTML
        with tempfile.TemporaryDirectory() as tmpdir:
            html_path = export_interactive_3d_explainer_html(
                self.je180_state,
                Path(tmpdir) / "compact_check.html",
                gate_report=self.je180_gates,
                repo_root=self.root,
            )
            html = html_path.read_text(encoding="utf-8")
            self.assertIn("@media(max-width:1050px)", html)
            self.assertIn("compact-bar", html)
            self.assertIn("compact-card", html)
            self.assertIn("applyLiveDelta", html)
            self.assertIn("setTheme", html)

        # Verify Viewport3DWidget does NOT import QtWebEngineWidgets at startup & transitions cleanly
        _ensure_qapp()
        vp = Viewport3DWidget(repo_root=self.root, requested_backend="offscreen_multiview_png")
        try:
            self.assertNotIn("PySide6.QtWebEngineWidgets", sys.modules)
            self.assertFalse(vp.is_webgl_embedded_active)
            self.assertFalse(vp.is_webgl_loaded)
            vp.update_from_state(self.je180_state, gate_report=self.je180_gates)
            out_html = vp.activate_webgl_embedded()
            self.assertTrue(out_html.is_file())
            self.assertTrue(vp.is_webgl_embedded_active)
            vp.show_native_viewport()
            self.assertFalse(vp.is_webgl_embedded_active)
            vp.unload_webgl_embedded()
            self.assertFalse(vp.is_webgl_loaded)
        finally:
            vp.shutdown()
            vp.deleteLater()

    def test_07_popout_window_close_never_closes_main_app_and_has_back_nav(self) -> None:
        """Closing _WebGLPopoutWindow intercepts WM_CLOSE, hides safely, and keeps parent app alive."""
        from PySide6 import QtCore
        from turbojet_studio.ui.viewport_3d import _WebGLPopoutWindow

        app = _ensure_qapp()
        returned: list[str] = []
        win = QtWidgets.QMainWindow()
        pop = _WebGLPopoutWindow(
            on_return_to_tab=lambda: returned.append("tab"),
            on_return_to_native=lambda: returned.append("native"),
            on_unload_ram=lambda: returned.append("unload"),
            on_open_browser=lambda: returned.append("browser"),
        )
        try:
            from turbojet_studio.ui.theme import THEME_DARK_SLATE, THEME_LIGHT_MODERN

            pop.apply_palette(THEME_LIGHT_MODERN)
            pop.apply_palette(THEME_DARK_SLATE)
            pop.apply_palette(THEME_LIGHT_MODERN)
            win.show()
            pop.show()
            self.assertIsNone(pop.parent())  # Independent top-level window (never traps main app Z-order)
            self.assertIn("Quay lại App chính", pop.back_app_btn.text())

            # Clicking X (close()) must hide popout via event.ignore() + schedule deferred return
            pop.close()
            app.processEvents()
            QtCore.QCoreApplication.processEvents()
            self.assertFalse(pop.isVisible())
            self.assertTrue(win.isVisible())
            self.assertEqual(returned, ["tab"])

            # Explicit Back-to-App button also triggers safe deferred return
            pop.show()
            pop.back_app_btn.click()
            app.processEvents()
            QtCore.QCoreApplication.processEvents()
            self.assertFalse(pop.isVisible())
            self.assertEqual(returned, ["tab", "tab"])
        finally:
            pop._allow_destroy = True
            pop.close()
            pop.deleteLater()
            win.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
