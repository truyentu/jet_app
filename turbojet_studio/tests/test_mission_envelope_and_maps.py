"""Map interpolation, matching, cache identity and mission coverage."""
import json
import unittest
from unittest.mock import patch

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, cycle_input_signature, _live_f_net_cp2_matched
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec, OperatingPoint
from turbojet_studio.solvers.cycle_thermo_cht import solve_off_design_point_general
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.maps import (
    AnalyticalCompressorMap, AnalyticalTurbineMap, MapSource, MapRepository,
    TabularCompressorMap, TabularTurbineMap,
)


class EnvelopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = DesignFactory()
        cls.p = FastMDAPipeline(cls.f.graph)
        cls.cm = TabularCompressorMap(
            (.98, 1.02), (0., .5, 1.), ((1.4,1.3,1.2),(1.5,1.4,1.3)),
            ((3.,4.2,4.6),(3.2,4.4,4.7)), ((.77,.78,.76),(.78,.79,.77)), MapSource.CFD)
        cls.tm = TabularTurbineMap((.95,1.05), (1.,2.,3.), ((.1,1.,1.),(.2,1.,1.)),
                                   ((.80,.82,.83),(.84,.85,.86)), MapSource.RIG_TEST)

    def seed(self, points=()):
        return self.f.materialize(self.f.from_mission(MissionSpec("flight",800,operating_points=points)))

    def test_sls_independent_of_checks(self):
        for n in (0,3,8,12):
            points = tuple(OperatingPoint(f"p{i}", 500*i, .2+i/30, i-5, 120., "cruise")
                           for i in range(n))
            r = self.p.solve(self.seed(points), auto_scale_geometry=True)
            state = r.final_state
            aux = state.auxiliary_context
            hardware = tuple(state[k] for k in ("D2_imp_m", "A4_ngv_throat_m2", "nozzle_area_eff_m2", "F_net_N"))
            if n == 0:
                baseline = hardware
            self.assertEqual(hardware, baseline)
            self.assertEqual((state["alt_m"],state["M0"],state["delta_T_isa_K"]), (0.,0.,0.))
            self.assertEqual(aux["total_points"], 9+n)
            self.assertEqual(len(aux["envelope"]), 9+n)
            self.assertEqual(set(aux["mission_points_results"]), {p.point_id for p in points})
            self.assertEqual(r.gate_report.by_id("GATE-01-08").status, "PASS")
            for p in points:
                row = aux["mission_points_results"][p.point_id]
                self.assertTrue(row["converged"] and row["thrust_met"])
                self.assertFalse(row["out_of_domain"])
                self.assertLess(row["residual_norm"], 1e-4)
                self.assertIn(row, aux["envelope"])

    def test_explicit_sizing_target(self):
        points = (OperatingPoint("check", role="climb"), OperatingPoint("design",500,.2,4,350.))
        state = self.p.solve(self.seed(points)).final_state
        self.assertAlmostEqual(state["F_net_N"],350.,places=5)
        self.assertEqual(state["alt_m"],500)
        self.assertEqual(set(state.auxiliary_context["mission_points_results"]), {"check"})
        self.assertEqual(state.auxiliary_context["mission_spec"]["sls_thrust_target_N"],800)

    def test_compressor_grid(self):
        for i,n in enumerate(self.cm.Nc):
            for j,b in enumerate(self.cm.beta):
                row = self.cm.evaluate(n,b)
                self.assertFalse(row["out_of_domain"])
                for field in ("mdot_c","PR_c","eta_c"):
                    self.assertEqual(row[field], getattr(self.cm,field)[i][j])
        self.assertAlmostEqual(self.cm.evaluate(1.,.25)["mdot_c"],1.4)
        self.assertEqual(self.cm.evaluate(.98,1.)["SM_nasa_pct"],0.)
        self.assertEqual(self.cm.evaluate(1.,0.)["CM_flow_pct"],0.)
        for n,b in ((1.03,.5),(.97,.7),(1.,-.1),(1.,1.01)):
            self.assertTrue(self.cm.evaluate(n,b)["out_of_domain"])

    def test_turbine_grid(self):
        for i,n in enumerate(self.tm.Nt_corr):
            for j,pr in enumerate(self.tm.PR_t):
                row = self.tm.evaluate(n,pr)
                self.assertEqual(row["eta_t"],self.tm.eta_t[i][j])
                self.assertEqual(row["flow_factor"],self.tm.flow_factor[i][j])
                self.assertFalse(row["out_of_domain"])
        self.assertAlmostEqual(self.tm.evaluate(1.,1.5)["flow_factor"],.575)
        self.assertTrue(self.tm.evaluate(1.,2.5)["choked"])
        self.assertTrue(self.tm.evaluate(.7,2.)["out_of_domain"])
        self.assertTrue(self.tm.evaluate(1.,3.1)["out_of_domain"])

    def test_analytical_and_invalid_inputs(self):
        self.assertTrue(AnalyticalCompressorMap(1.,4.,.8).evaluate(1.4,.5)["out_of_domain"])
        self.assertTrue(AnalyticalTurbineMap(2.,.8).evaluate(.1,1.8)["out_of_domain"])
        with self.assertRaises(ValueError):
            TabularTurbineMap((1.,1.), (1.,2.), (), ())
        with self.assertRaises(ValueError):
            self.cm.evaluate(float("nan"),.5)

    def test_repository_hash_and_gate_recompute(self):
        repo = MapRepository(self.cm, self.tm)
        restored = MapRepository.from_dict(json.loads(json.dumps(repo.to_dict())))
        self.assertEqual(repo.map_sha256, restored.map_sha256)
        self.assertEqual(repo.compressor.map_sha256, restored.compressor.map_sha256)
        st = self.p.solve(self.seed()).final_state
        original = cycle_input_signature(st)
        changed = st.with_updates({},graph=self.f.graph,aux_updates={"mission_envelope":{"verification_points":[]}})
        self.assertNotEqual(original,cycle_input_signature(changed))
        repo.register(turbine=AnalyticalTurbineMap(1.95,.79))
        self.assertNotEqual(repo.turbine.map_sha256,restored.turbine.map_sha256)
        # Simulate a stale CP2 cache carried forward during a manual map replacement.
        changed = st.with_updates({},graph=self.f.graph,aux_updates={
            "component_maps": MapRepository(turbine=repo.turbine).to_dict()})
        self.assertNotEqual(original,cycle_input_signature(changed))
        eta = st["eta_c_is"]-.04
        with patch("turbojet_studio.solvers.cycle_thermo_cht.solve_off_design_point_general",
                   wraps=solve_off_design_point_general) as matching:
            _live_f_net_cp2_matched(st,st.auxiliary_context,eta)
            matching.assert_not_called()
            _live_f_net_cp2_matched(changed,changed.auxiliary_context,eta)
            matching.assert_called_once()
            self.assertEqual(matching.call_args.kwargs["tmap"].map_sha256,repo.turbine.map_sha256)
        self.assertFalse(ASTGateEngine(self.f.graph).evaluate_all(changed).by_id("GATE-01-08").passed)

    def test_matching_rejects_out_of_domain(self):
        seed = self.seed((OperatingPoint("high",11000,.6,role="check"),))
        repo = MapRepository(self.cm,self.tm)
        state = repo.attach(seed, graph=self.f.graph)
        res = self.p.solve(state)
        aux = res.final_state.auxiliary_context
        self.assertEqual(len(aux["envelope"]),10)
        self.assertTrue(any(p["out_of_domain"] for p in aux["envelope"]))
        self.assertLess(aux["converged_points"],aux["total_points"])
        self.assertFalse(res.gate_report.by_id("GATE-01-08").passed)
        direct = FastMDAPipeline(self.f.graph,map_repository=repo).solve(seed)
        self.assertEqual(aux["envelope"],direct.final_state.auxiliary_context["envelope"])
        self.assertEqual(aux["map_sha256"]["turbine"], self.tm.map_sha256)
