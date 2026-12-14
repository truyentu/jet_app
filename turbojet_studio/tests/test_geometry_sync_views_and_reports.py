import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from PySide6.QtWidgets import QApplication
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.geometry import GeometryBuilder, parametric_provider
from turbojet_studio.reports.dossier_exporter import export_engineering_mfg_dossier
from turbojet_studio.reports.explainer_3d_webgl import (
    build_explainer_payload, build_explainer_live_delta, EXPLAINER_STL_SPECS)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.ui.blueprint_2d import compute_blueprint_geometry
from turbojet_studio.ui.viewport_3d import Viewport3DWidget, ENGINE_STL_SPECS


class Sync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.f = DesignFactory()
        cls.g = cls.f.graph
        cls.p = FastMDAPipeline(cls.g)
        cls.input = cls.f.materialize(cls.f.from_mission(MissionSpec("sync",350),extra_inputs={"OD_max_m":.160}))
        cls.result = cls.p.solve(cls.input)
        cls.s = cls.result.final_state
        cls.alt = cls.s.with_updates({"Z_rotor_blades":cls.s["Z_rotor_blades"]+1},graph=cls.g)

    def viewport(self):
        vp = Viewport3DWidget(requested_backend="offscreen_multiview_png")
        self.addCleanup(vp.close)
        self.addCleanup(vp.shutdown)
        vp.update_from_state(self.s)
        return vp

    def test_consistency_and_dossier(self):
        a = parametric_provider.get(self.s)
        vp = self.viewport()
        web = build_explainer_payload(self.s)
        bp = compute_blueprint_geometry(self.s)
        self.assertEqual(set(vp.part_meshes),{k[0] for k in ENGINE_STL_SPECS})
        self.assertEqual([k["id"] for k in web["parts"]],[k["id"] for k in EXPLAINER_STL_SPECS])
        with TemporaryDirectory() as tmp:
            result = export_engineering_mfg_dossier(self.s,self.result.gate_report,self.g,Path(tmp))
            data = json.loads(result.json_path.read_text("utf8"))
            for sha in (vp.geometry_sha256,web["geometry_frame"]["geometry_sha256"],
                        bp.geometry_sha256,result.geometry_sha256,data["geometry"]["geometry_sha256"]):
                self.assertEqual(sha,a.geometry_sha256)
            self.assertIn(a.geometry_sha256,result.markdown_path.read_text("utf8"))
            self.assertIn("INTERFERENCE",result.blueprint_svg_path.read_text("utf8"))
            self.assertGreater(data["geometry"]["overhang_lt45_pct"],0)
            self.assertTrue(data["geometry"]["watertight_2manifold"])
            self.assertEqual([row["z_mm"] for row in web["stations"]],[st[1] for st in bp.stations])

    def test_mesh_reload(self):
        first, second = map(build_explainer_payload,(self.s,self.alt))
        sha = first["geometry_frame"]["geometry_sha256"]
        for state,expected in ((self.s,False),(self.alt,True)):
            delta = build_explainer_live_delta(state,previous_geometry_sha256=sha)
            self.assertEqual(delta["requires_mesh_reload"],expected)
        frame = second["geometry_frame"]
        self.assertEqual((frame["r_scale"],frame["z_scale"]),(1.,1.))
        self.assertNotEqual(first["parts"][-2]["mesh"],second["parts"][-2]["mesh"])
        vp = self.viewport()
        vp._webgl_view = Mock()
        vp._webgl_geometry_sha256 = sha
        vp._webgl_loaded = True
        with TemporaryDirectory() as tmp, patch.object(vp,"export_webgl_explainer",return_value=Path(tmp)/"new.html"):
            vp.update_from_state(self.alt)
            vp._webgl_view.load.assert_called_once()
        vp._webgl_view = None

    def test_no_clamp(self):
        bp = compute_blueprint_geometry(self.s)
        self.assertEqual(bp.od_max_mm,160.)
        self.assertAlmostEqual(bp.d4_mm,self.s["D4_diff_max_m"]*1000)
        self.assertGreater(bp.d4_mm,bp.d_case_in_mm)
        self.assertTrue(bp.interference_warnings)

    def test_regeneration_failure(self):
        vp = self.viewport()
        self.assertTrue(vp.part_meshes)
        with patch.object(parametric_provider,"get",side_effect=ValueError("broken")):
            vp.update_from_state(self.alt)
        self.assertFalse(vp.part_meshes)
        self.assertIn("ERROR",vp._hud_lines()[0])
        self.assertIsNone(vp.geometry_sha256)
        vp.update_from_state(self.alt)
        self.assertEqual(len(vp.part_meshes),8)

    def test_telemetry_and_no_stl(self):
        with patch("turbojet_studio.ui.viewport_3d.load_engine_stl_parts",side_effect=AssertionError), \
             patch("turbojet_studio.reports.explainer_3d_webgl._load_binary_stl_numpy",side_effect=AssertionError):
            vp = self.viewport()
            self.assertEqual(len(vp.part_meshes),8)
            self.assertEqual(vp._visual_scale_ratio,1.)
            parts = vp.part_meshes
            with patch.object(GeometryBuilder,"build",side_effect=AssertionError):
                vp.update_from_state(self.s.with_updates({"F_net_N":351.},graph=self.g))
            self.assertIs(vp.part_meshes,parts)
            self.assertEqual(len(build_explainer_payload(self.s)["parts"]),10)

    def test_legacy_switch(self):
        vp = self.viewport()
        golden = DesignState.from_master_graph_golden(self.g)
        vp.update_from_state(golden)
        self.assertTrue(all(p.stl_path.is_file() for p in vp.part_meshes.values()))
        self.assertEqual(len(vp.part_meshes),8)
        self.assertEqual(len(build_explainer_payload(golden)["parts"]),10)

    def test_solver_sla(self):
        with patch.object(GeometryBuilder,"build",side_effect=AssertionError):
            t = time.perf_counter()
            result = self.p.solve(self.input)
            elapsed = time.perf_counter()-t
        print(f"M3_TIME Fast MDA {elapsed:.3f}s / internal {result.elapsed_s:.3f}s")
        self.assertLess(elapsed,2.)
