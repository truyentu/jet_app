import math
import unittest
from dataclasses import FrozenInstanceError

from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.throughflow import solve_engine_throughflow


class ThroughflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = DesignFactory()
        cls.g = cls.f.graph
        cls.p = FastMDAPipeline(cls.g)
        cls.state = cls.run_arch("axial_1stage")
        cls.flow = solve_engine_throughflow(cls.state,cls.g)

    @classmethod
    def run_arch(cls,arch):
        draft = cls.f.from_mission(MissionSpec("stage",300),extra_inputs={"turbine_arch_type":arch})
        return cls.p.solve(cls.f.materialize(draft)).final_state

    def test_flux_and_work(self):
        a = self.flow
        self.assertTrue(a.valid_for_cad,a.blocking_reasons)
        for i,d in enumerate(a.stations):
            flux = [2*math.pi*x.r*x.rho*x.C_m*x.blockage for x in d.points]
            mass = sum((b-a)*(p+q)/2 for a,b,p,q in zip(
                [x.r for x in d.points],[x.r for x in d.points[1:]],flux,flux[1:]))
            self.assertAlmostEqual(mass,self.state["mdot_air_kg_s" if i<4 else "mdot_turb_kg_s"],8)
        self.assertAlmostEqual(a.stations[1].power_W-a.stations[0].power_W,self.state["W_c_W"],5)
        self.assertAlmostEqual(a.stations[6].power_W-a.stations[7].power_W,self.state["W_t_W"],5)

    def test_sections_and_memory(self):
        a = self.flow
        self.assertNotEqual(a.impeller[0],a.rotor[0])
        for row in (a.impeller,a.diffuser,a.ngv,a.rotor):
            self.assertEqual(len(row),7)
            self.assertGreater(row[2].chord_m,row[2].thickness_m)
            self.assertNotEqual(row[0].wrap_angle_deg,row[-1].wrap_angle_deg)
        with self.assertRaises(FrozenInstanceError):
            a.rotor[0].reaction = 1.
        summary = self.state.auxiliary_context["throughflow_summary"]
        self.assertNotIn("stations",summary)
        self.assertEqual(summary,a.summary())

    def test_span_and_equilibrium(self):
        a = self.flow
        self.assertNotEqual(a.rotor[0].reaction,a.rotor[-1].reaction)
        self.assertNotEqual(a.rotor[0].beta_blade_in_deg,a.rotor[-1].beta_blade_in_deg)
        pts = a.stations[6].points
        for x,y in zip(pts,pts[1:]):
            self.assertAlmostEqual(x.r*x.C_theta,y.r*y.C_theta)
            rhs = .5*(x.rho*x.C_theta**2/x.r+y.rho*y.C_theta**2/y.r)
            self.assertAlmostEqual((y.P_Pa-x.P_Pa)/(y.r-x.r)/rhs,1.,delta=.005)

    def test_resolution(self):
        coarse,fine,finer = [solve_engine_throughflow(self.state,self.g,n_span=n) for n in (5,11,21)]
        self.assertEqual(len(finer.impeller),21)
        self.assertNotEqual(coarse.min_hub_reaction,fine.min_hub_reaction)
        self.assertLess(abs(finer.min_hub_reaction-fine.min_hub_reaction),
                        abs(finer.min_hub_reaction-coarse.min_hub_reaction))

    def test_controlled_blockage(self):
        a = solve_engine_throughflow(self.state,self.g,vortex="controlled",blockage=.94)
        self.assertTrue(a.converged)
        self.assertLess(a.energy_error_pct,.001)
        self.assertNotEqual(a.rotor[0].inlet.C_m,a.rotor[-1].inlet.C_m)
        self.assertGreater(a.impeller[0].inlet.C_m,self.flow.impeller[0].inlet.C_m)

    def test_architectures(self):
        angles = set()
        for arch in ("axial_1stage","radial_inflow_1stage","mixed_flow_1stage"):
            a = solve_engine_throughflow(self.run_arch(arch),self.g)
            self.assertTrue(a.valid_for_cad,a.blocking_reasons)
            angles.add(a.stations[6].station.inclination_deg)
        self.assertEqual(len(angles),3)

    def test_block_cad(self):
        for changes,opts,reason in (({"D1h_imp_m":.09},{},"nonpositive_annulus"),
                                    ({"W_t_W":2*self.state["W_t_W"]},{},"nonpositive_hub_reaction"),
                                    ({},{"max_iter":1},"throughflow_not_converged"),
                                    ({"coupled_mda_converged":False},{},"mda_not_converged")):
            a = solve_engine_throughflow(dict(self.state.values,**changes),self.g,**opts)
            self.assertFalse(a.valid_for_cad)
            self.assertIn(reason,a.blocking_reasons)
