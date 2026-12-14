import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from turbojet_studio.core.audit_ledger import AuditLedgerError
from turbojet_studio.core.ast_gate_engine import compute_design_physics_sha256
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.geometry import GeometryBuilder, ParametricGeometryProvider
from turbojet_studio.geometry.geometry_validation import edge_defects
from turbojet_studio.geometry.mesh import profile_crosses
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.throughflow import solve_engine_throughflow


class Kernel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = DesignFactory()
        cls.p = FastMDAPipeline(cls.f.graph)
        cls.state = cls.solve(300)
        cls.a = GeometryBuilder.build(cls.state)

    @classmethod
    def solve(cls, n, **kwargs):
        draft = cls.f.from_mission(MissionSpec("M3", n), extra_inputs=kwargs)
        return cls.p.solve(cls.f.materialize(draft)).final_state

    def change(self, **kwargs):
        return self.state.with_updates(kwargs, graph=self.f.graph)

    def test_topology(self):
        for key, part in [("Z_imp_main","impeller_mixed_flow"), ("Z_imp_splitter","impeller_mixed_flow"),
                          ("Z_rotor_blades","turbine_rotor_blisk"), ("Z_ngv_vanes","turbine_ngv"),
                          ("Z_diff_vanes","crossover_diffuser_vanes")]:
            other = GeometryBuilder.build(self.change(**{key:self.state[key]+1}))
            self.assertNotEqual(other.geometry_sha256, self.a.geometry_sha256)
            self.assertNotEqual(other.parts[part].triangle_count, self.a.parts[part].triangle_count)
            self.assertTrue(other.parts[part].watertight_2manifold)

    def test_diffusers(self):
        sizes = set()
        for kind in ("vaneless","pipe","vaned_airfoil","crossover_vaned"):
            a = GeometryBuilder.build(self.change(comp_diffuser_type=kind))
            part = a.parts["crossover_diffuser_vanes"]
            self.assertEqual("smooth_annulus" in part.named_surfaces, kind=="vaneless")
            self.assertTrue(part.watertight_2manifold)
            sizes.add(part.triangle_count)
        self.assertEqual(len(sizes),4)

    def test_wrap(self):
        p = self.a.parts["impeller_mixed_flow"]
        self.assertRaises(ValueError, p.triangles_mm.setflags, write=True)
        other = GeometryBuilder.build(self.change(backsweep_deg=-36.))
        self.assertFalse(np.array_equal(p.triangles_mm, other.parts[p.part_id].triangles_mm))

    def test_rotor_architectures(self):
        variants = [self.a]+[GeometryBuilder.build(self.solve(300,turbine_arch_type=k))
                             for k in ("radial_inflow_1stage","mixed_flow_1stage")]
        self.assertEqual(len({a.geometry_sha256 for a in variants}),3)
        self.assertEqual(len({a.parts["turbine_rotor_blisk"].triangle_count for a in variants}),3)
        for a in variants:
            self.assertTrue(a.validation.watertight_2manifold)
            self.assertFalse(a.validation.local_intersections)

    def test_manifold_four_sizes(self):
        for size in (60,300,800,1500):
            a = self.a if size==300 else GeometryBuilder.build(self.solve(size))
            self.assertEqual((len(a.viewport_parts()),len(a.explainer_parts())),(8,10))
            for part in a.parts.values():
                self.assertTrue(part.watertight_2manifold, (size, part.part_id))
                self.assertEqual(part.boundary_edges+part.nonmanifold_edges+part.degenerate_triangles,0)
                x,y,z = part.triangles_mm.astype(float).transpose(1,0,2)
                cross = np.cross(y-x,z-x)
                self.assertGreater(np.sum(x*cross),0)
                self.assertTrue(np.all(np.sum(cross*part.normals,axis=1)>0))
                self.assertAlmostEqual(part.volume_mm3,np.sum(x*cross)/6,places=5)

    def test_negative_controls(self):
        t = self.a.parts["pmg_nose_rotor"].triangles_mm.copy()
        self.assertEqual(edge_defects(t[1:])[0],3)
        t[0] = t[0,::-1]
        self.assertEqual(edge_defects(t)[1],3)
        # Closed tetrahedra with one shared vertex violate the vertex link test.
        tetra = np.eye(4,3)[[[0,1,2],[0,3,1],[1,3,2],[2,3,0]]]
        self.assertEqual(edge_defects(np.concatenate((tetra,-tetra))),(0,1))
        self.assertTrue(profile_crosses([(0,0),(1,1),(0,1),(1,0)]))
        self.assertTrue(GeometryBuilder.build(self.change(OD_max_m=.10)).validation.interference_warnings)

    def test_gate_including_cache_hit(self):
        flow = solve_engine_throughflow(self.state,self.f.graph)
        bad = replace(flow, valid_for_cad=False)
        provider = ParametricGeometryProvider()
        provider.get(self.state)
        self.assertTrue(provider.get(self.state,throughflow=bad).is_preview_only)
        for level in ("analysis","manufacturing"):
            with self.assertRaises(ValueError):
                GeometryBuilder.build(self.state,throughflow=bad,fidelity=level)
            with self.assertRaises(ValueError):
                GeometryBuilder.build(self.change(coupled_mda_converged=False),fidelity=level)

    def test_no_legacy_io_and_lru(self):
        provider = ParametricGeometryProvider(2)
        with patch.object(Path,"open",side_effect=AssertionError("unexpected file read")):
            a = provider.get(self.state)
            self.assertEqual(a.geometry_sha256,self.a.geometry_sha256)
        for deg in (-45.,-44.):
            provider.get(self.change(backsweep_deg=deg))
        self.assertEqual(len(provider._cache),2)

    def test_physics_and_telemetry(self):
        provider = ParametricGeometryProvider()
        a = provider.get(self.state, graph=self.f.graph)
        state = self.change(F_net_N=301.)
        b = provider.get(state, graph=self.f.graph)
        self.assertIs(a.parts,b.parts)
        self.assertNotEqual(a.physics_sha256,b.physics_sha256)
        self.assertEqual(b.physics_sha256,compute_design_physics_sha256(state,self.f.graph))

    def test_fidelity_refinement(self):
        state = self.solve(60)
        counts = []
        for level in ("preview","analysis","manufacturing"):
            a = GeometryBuilder.build(state,graph=self.f.graph,fidelity=level)
            self.assertTrue(a.validation.watertight_2manifold)
            counts.append(sum(p.triangle_count for p in a.parts.values()))
        self.assertTrue(counts[0]<counts[1]<counts[2])
        provider = ParametricGeometryProvider()
        provider.get(state,graph=self.f.graph,fidelity="analysis")
        invalid = replace(solve_engine_throughflow(state,self.f.graph), valid_for_cad=False)
        with self.assertRaises(ValueError):
            provider.get(state,graph=self.f.graph,throughflow=invalid,fidelity="analysis")

    def test_fuel_architectures(self):
        for kind in ("vaporizer_plain_bore","swirler_simplex","swirler_dual_orifice","rotary_slinger"):
            a = GeometryBuilder.build(self.change(fuel_injection_type=kind))
            part = a.parts["static_monolith_2_combustor_ngv"]
            self.assertIn(kind,part.named_surfaces)
            self.assertTrue(part.watertight_2manifold)

    def test_binary_export(self):
        with self.assertRaises(AuditLedgerError):
            self.a.export_binary_stls("cad/mesh")
        with TemporaryDirectory() as tmp:
            files = self.a.export_binary_stls(tmp)
            self.assertEqual(len(files),10)
            for k, path in files.items():
                self.assertEqual(path.stat().st_size,84+50*self.a.parts[k].triangle_count)
