"""Blank-sheet calculations must remain invariant even on a poisoned graph."""
from dataclasses import replace
from math import gcd
import unittest

from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.core.parameter_policy import SolvePolicy
from turbojet_studio.solvers.calibration_models import Analytical3DMarginCalibration, LegacyJE180Calibration
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import load_je180_golden_snapshot
from turbojet_studio.solvers.preliminary_sizing import PreliminarySizingEngine


class SizingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.factory = DesignFactory()
        cls.graph = cls.factory.graph
        cls.pipeline = FastMDAPipeline(cls.graph)

    def test_four_sizes(self):
        diameters = []
        for thrust in (60, 300, 800, 1500):
            with self.subTest(thrust=thrust):
                draft = self.factory.from_mission(MissionSpec("screen", thrust))
                seed = PreliminarySizingEngine(self.graph).size(draft)
                self.assertGreater(seed["Pt3_Pa"], seed["Pt2_Pa"])
                self.assertGreater(seed["Tt4_K"], seed["Tt5_K"])
                self.assertGreater(seed["W_t_W"], seed["W_c_W"])
                diameters.append(seed["D2_imp_m"])
                state = self.factory.materialize(draft, run_initial_mda=True)
                self.assertTrue(state["coupled_mda_converged"])
                self.assertAlmostEqual(state["F_net_N"], thrust, places=5)
                meta = state.auxiliary_context["calibration_metadata"]
                self.assertEqual(meta["source"], "analytical_correlation")
                self.assertFalse(meta["experimentally_calibrated"])
                self.assertGreater(meta["uncertainty_eta_pts"], 0)
                for other in ("Z_ngv_vanes", "n_exhaust_struts"):
                    self.assertEqual(gcd(int(state["Z_rotor_blades"]), int(state[other])), 1)
        self.assertEqual(diameters, sorted(set(diameters)))
        self.assertNotEqual(diameters[2], 0.158)

    def test_poison_golden_including_outputs(self):
        graph = replace(self.graph, parameters={
            k: replace(spec, je180_golden_value=-12345.) if spec.is_numeric else spec
            for k,spec in self.graph.parameters.items()})
        draft = self.factory.from_mission(MissionSpec("poison", 800))
        for factory in (self.factory, DesignFactory(graph)):
            pipeline = FastMDAPipeline(factory.graph)
            seed = factory.materialize(draft, pipeline=pipeline)
            result = pipeline.solve(seed)
            # Only wall time and process memory are intentionally nondeterministic.
            physics = {k:v for k,v in result.final_state.values.items()
                       if k not in ("local_fast_pipeline_time_s", "local_app_ram_usage_pct")}
            data = (seed.values, physics, result.iterations, result.final_state.auxiliary_context["envelope"])
            if factory is self.factory:
                expected = data
            else:
                self.assertEqual(expected, data)
                self.assertIsNone(pipeline._legacy_calibration)

    def test_locked_interference(self):
        draft = self.factory.from_mission(MissionSpec("small", 800, od_max_m=0.08))
        r = self.pipeline.solve(self.factory.materialize(draft), auto_scale_geometry=True)
        self.assertEqual(r.final_state["OD_max_m"], 0.08)
        self.assertGreater(r.final_state["D_case_in_m"], 0.08)
        self.assertIn("OD_max_m", r.final_state.auxiliary_context["sizing_warnings"][0])
        self.assertEqual(r.gate_report.by_id("GATE-03-01").status, "FAIL")

    def test_protected_dimensions(self):
        st = self.factory.materialize(self.factory.from_mission(MissionSpec("locks", 300)))
        policy = SolvePolicy({"D2_imp_m"}, {"D1h_imp_m", "M5_abs_exit", "OD_max_m"})
        self.assertFalse(self.pipeline.propose_geometry_seed(st, policy).keys() & policy.protected_keys)
        self.assertEqual(self.pipeline.propose_geometry_seed(st, SolvePolicy(allow_auto_sizing=False)), {})

    def test_domain_and_uncertainty(self):
        st = self.factory.materialize(self.factory.from_mission(MissionSpec("domain", 300)))
        model = Analytical3DMarginCalibration()
        a = model.evaluate(st.values)
        b = model.evaluate(dict(st.values, PR_c=6.))
        self.assertTrue(a.in_applicability_domain)
        self.assertFalse(b.in_applicability_domain)
        self.assertLess(a.uncertainty_eta_pts, b.uncertainty_eta_pts)

    def test_mixed_flow(self):
        d = self.factory.from_mission(MissionSpec("mixed",60),
                                      extra_inputs={"turbine_arch_type":"mixed_flow_1stage"})
        s = self.factory.materialize(d, run_initial_mda=True)
        self.assertTrue(s["coupled_mda_converged"])
        self.assertGreater(s["rad_D4_tip_m"], 0)
        self.assertEqual(s["rad_U4_over_C0"], 0.64)

    def test_legacy_regression(self):
        snap = load_je180_golden_snapshot()
        state = self.factory.from_je180(snap)
        r = FastMDAPipeline(self.graph, golden_snapshot=snap).solve(state)
        cal = LegacyJE180Calibration(self.graph)
        self.assertEqual(r.final_state.auxiliary_context["calibration_metadata"], cal.evaluate(state).metadata())
        self.assertEqual(cal._eta_t_cal_offset_radial, 0.005)
        self.assertTrue(r.golden_regression.passes_drift_gate)
        self.assertLess(r.golden_regression.thrust_drift_pct, 1e-8)
        self.assertAlmostEqual(r.golden_regression.tsfc_total_drift_pct, 0.00729962267741, places=8)
        self.assertEqual(r.gate_report.hard_block_failed, 0)
