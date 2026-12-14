from dataclasses import replace
import time
import unittest

from turbojet_studio.catalogs import DEFAULT_CATALOG, get_material, Process, select_bearing
from turbojet_studio.catalogs.fuel_system import select_fuel_system
from turbojet_studio.catalogs.starter_generator import select_starter_generator
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.core.parameter_policy import SolvePolicy
from turbojet_studio.core.parameter_provenance import ParameterSource,get_parameter_origin,compute_input_contract_sha256
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = DesignFactory()
        cls.g = cls.f.graph
        cls.p = FastMDAPipeline(cls.g)
        cls.seed = cls.f.materialize(cls.f.from_mission(MissionSpec("seed",300)))

    def test_sizes(self):
        codes = set()
        times = []
        for n in (60,300,800,1500):
            seed = self.f.materialize(self.f.from_mission(MissionSpec(str(n),n)))
            start = time.perf_counter()
            a = self.p.solve(seed)
            times.append(time.perf_counter()-start)
            self.assertTrue(a.converged)
            s = a.final_state
            summary = s.auxiliary_context["catalog_summary"]
            self.assertEqual(summary["status"],"SELECTED",summary)
            codes.add(summary["components"]["bearing"])
            for state in (seed,s):
                for key in ("bearing_bore_d_m","bearing_dynamic_C_N","fuel_pump_max_dp_Pa","starter_max_torque_Nm"):
                    self.assertEqual(get_parameter_origin(state,key).source,ParameterSource.CATALOG)
            self.assertNotEqual(s["bearing_dynamic_C_N"],10400.)
        print("BLANK_SHEET solve wall seconds 60/300/800/1500",times)
        self.assertLess(max(times),2.)
        self.assertEqual(len(codes),4)

    def test_catalog_change(self):
        repo = DEFAULT_CATALOG
        alt = replace(repo,bearings=tuple(replace(b,C_dyn_N=b.C_dyn_N*1.1) if b.C_dyn_N else b
                                         for b in repo.bearings))
        a = self.p.solve(self.seed).final_state
        b = FastMDAPipeline(self.g,catalog_repository=alt).solve(self.seed).final_state
        self.assertNotEqual(repo.catalog_sha256,alt.catalog_sha256)
        self.assertNotEqual(compute_input_contract_sha256(a),compute_input_contract_sha256(b))
        self.assertAlmostEqual(b["bearing_dynamic_C_N"],1.1*a["bearing_dynamic_C_N"])
        self.assertGreater(b["bearing_L10_base_iso281_h"],a["bearing_L10_base_iso281_h"])

    def test_rejections(self):
        for rpm,force in ((500000,10),(10000,1e6)):
            result = select_bearing(.006,.1,rpm,force,20,5)
            self.assertEqual(result.status,"NO_FEASIBLE_COMPONENT")
            self.assertIsNone(result.component)
            self.assertEqual(len(result.rejection_reasons),len(DEFAULT_CATALOG.bearings))
            self.assertTrue(all(result.rejection_reasons.values()))

    def test_infeasible_locked(self):
        s = self.seed.with_updates({"bearing_bore_d_m":.014},graph=self.g)
        out = self.p.solve(s,policy=SolvePolicy({"bearing_bore_d_m"})).final_state
        self.assertEqual(out["bearing_bore_d_m"],.014)
        self.assertEqual(out.auxiliary_context["catalog_summary"]["status"],"NO_FEASIBLE_COMPONENT")
        self.assertFalse(out.auxiliary_context["throughflow_summary"]["valid_for_cad"])

    def test_accessories(self):
        pump,valve = select_fuel_system(.01,1e6)
        self.assertNotEqual(pump.code,valve.code)
        self.assertEqual(select_fuel_system(1.,1e6),(None,None))
        self.assertIsNone(select_starter_generator(1.,1.,1e6,1.))
        self.assertIsNotNone(select_starter_generator(200.,.1,100000.,100.))
        foil = select_bearing(.02,.06,50000,1,1,0,kind="foil")
        self.assertIsNone(foil.L10_h)
        self.assertEqual(foil.component.kind,"foil")

    def test_process_and_pending(self):
        xy,z = [get_material("IN718",d) for d in (Process.LPBF_HIP_XY,Process.LPBF_HIP_Z)]
        self.assertNotEqual(xy.at(293.15)["sigma_y_Pa"],z.at(293.15)["sigma_y_Pa"])
        for m in (xy,z):
            self.assertFalse(m.uncooled_rotor_allowed)
            self.assertFalse(m.lpbf_spec.lpbf_uncooled_rotor_allowed)
            self.assertFalse(m.creep_data_verified or m.LCF or m.creep)
            self.assertEqual(m.fatigue_status,"PENDING_VERIFICATION")
            with self.assertRaises(ValueError):
                m.at(950.)

    def test_forged_and_cast(self):
        cast = get_material("IN713C","INVESTMENT_CAST_HIP")
        forged = get_material("IN718","FORGED_CNC")
        self.assertNotEqual(cast.heat_treatment,forged.heat_treatment)
        for key in forged.at(500):
            self.assertNotEqual(forged.at(500)[key],forged.at(800)[key])
        with self.assertRaises(KeyError):
            get_material("IN718","INVESTMENT_CAST_HIP")
