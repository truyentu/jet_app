"""Rebuild a standalone assembly. No library of reference meshes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.geometry import GeometryFidelity
from turbojet_studio.manufacturing import (build_geometry_chain,measure_as_built,generate_bom,
                                         release_for_manufacturing,ReleaseBlockedError)
from turbojet_studio.manufacturing.process_plan import TURB,IMP
from turbojet_studio.manufacturing.tolerance_stackup import FITS,evaluate_stackup
from turbojet_studio.manufacturing.distortion_compensation import distortion_budget
from turbojet_studio.manufacturing.inspection_plan import inspection_plan,BUILD_KEYS


class ManufacturingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = DesignFactory()
        cls.graph = f.graph
        draft = f.from_mission(MissionSpec("standalone",300),extra_inputs={"D_case_in_m":.13})
        cls.s = FastMDAPipeline(cls.graph).solve(f.materialize(draft)).final_state
        cls.c = build_geometry_chain(cls.s,graph=cls.graph)
        cls.fits = {k:cls.s[k] for k in FITS}

    def measure(self,**changes):
        return measure_as_built(self.s,self.c,cmm_radii_mm={TURB:42.},
                measured_fits_m={**self.fits,**changes},f_meas_Hz=990.,f_fea_Hz=1000.)

    def test_chain(self):
        measured = self.measure()
        stages = [self.c.hot,self.c.cold,self.c.manufacturing,measured]
        self.assertEqual(len({x.geometry_sha256 for x in stages}),4)
        self.assertEqual(stages[0].parent_geometry_sha256,stages[0].physics_sha256)
        for a,b in zip(stages,stages[1:]):
            self.assertEqual(a.geometry_sha256,b.parent_geometry_sha256)
            self.assertEqual(a.physics_sha256,b.physics_sha256)
            self.assertEqual(b.assembly.fidelity,GeometryFidelity.MANUFACTURING)
        self.assertAlmostEqual(measured.radius_mm(TURB),42.,places=4)
        self.assertEqual(measured.modal_error_pct,1.)

    def test_stock(self):
        for k in (IMP,TURB):
            cold = self.c.cold.radius_mm(k)
            self.assertLess(cold,self.c.hot.radius_mm(k))
            self.assertAlmostEqual(self.c.manufacturing.radius_mm(k)-cold,
                                   self.s["cnc_allowance_min_m"]*1000,places=4)

    def test_fits(self):
        a = self.measure()
        b = self.measure(comp_tip_cl_cold_inducer_m=.00001)
        self.assertLess(b.stackup["clearances"]["comp_inducer_hot_m"],a.stackup["clearances"]["comp_inducer_hot_m"])
        self.assertFalse(b.stackup["checks"]["C2"])
        with self.assertRaises(ValueError):
            self.measure(comp_tip_cl_cold_exit_m=float("nan"))

    def test_stackup(self):
        gd = evaluate_stackup(self.s,self.c.routes,self.c.cold.geometry_sha256)
        self.assertEqual(set(gd["checks"]),{"C1","C2","C3","C4","C5"})
        self.assertEqual(gd["geometry_sha256"],self.c.cold.geometry_sha256)
        self.assertFalse(gd["checks"]["C2"])
        self.assertAlmostEqual(gd["results"]["gdt_c1_comp_exit_wc_min_m"],self.s["gdt_c1_comp_exit_wc_min_m"],places=6)

    def test_bom(self):
        rows = generate_bom(self.s,self.c)
        make = [x for x in rows if x.make_buy=="MAKE"]
        buy = [x for x in rows if x.make_buy=="BUY"]
        self.assertEqual(len(make),len(self.c.hot.assembly.parts)-1)
        self.assertEqual({x.part_id for x in make},{k for k in self.c.hot.assembly.parts if not k.startswith("bearings_")})
        self.assertEqual({x.catalog_code for x in buy},set(self.s.auxiliary_context["catalog_summary"]["components"].values()))
        self.assertEqual(len(buy),5)
        self.assertNotIn("7004",str([x.catalog_code for x in buy]))
        for r in rows:
            self.assertEqual(r.revision,self.s.revision)
            self.assertEqual(r.state_sha256,self.s.state_sha256)
            self.assertEqual(r.mfg_geometry_sha256,self.c.manufacturing.geometry_sha256)
            self.assertEqual(r.approved_evidence,())

    def test_stale(self):
        edited = self.s.with_updates({"Tt4_K":1200.},graph=self.graph)
        with self.assertRaisesRegex(ValueError,"STALE"):
            generate_bom(edited,self.c)

    def test_strain_interlock(self):
        for key in ("inherent_strain_cantilever_calibrated","calculix_3d_inherent_strain_verified"):
            flags = dict(inherent_strain_cantilever_calibrated=True,calculix_3d_inherent_strain_verified=True,
                         pre_distortion_compensation_enabled=True)
            flags[key]=False
            result,missing = distortion_budget(self.s.with_updates(flags,graph=self.graph))
            self.assertIn(key,missing)
            self.assertFalse(result["compensation_enabled"])

    def test_diff_and_coupon(self):
        params = {k:self.s[k] for k in BUILD_KEYS}
        params["lpbf_laser_power_W"]+=1
        data,blocks = inspection_plan(self.s,self.c,dict(extracted_build_params=params,
            geometry_sha256=self.c.manufacturing.geometry_sha256,gcode_runtime_write_locked=False))
        self.assertFalse(data["coupon"]["dual_gate_pass"])
        self.assertFalse(data["diff"]["audit_passed"])
        self.assertIn("Build file differs: lpbf_laser_power_W",blocks)

    def test_release_denied(self):
        with TemporaryDirectory() as tmp:
            ledger = AuditLedger(Path(tmp)/"audit.jsonl")
            ledger.record("sample",{})
            ledger.path.write_text("bad")
            with self.assertRaises(ReleaseBlockedError) as caught:
                release_for_manufacturing(self.s,Path(tmp)/"final",graph=self.graph,ledger=ledger)
            for text in ("Material / process","GD&T C2","Build Plate #0","G-code lock","AuditLedger",
                         "inherent_strain_cantilever_calibrated","JobIdentity V2"):
                self.assertIn(text,str(caught.exception))
            self.assertFalse((Path(tmp)/"final").exists())
