"""Real optimizer probes, including independent replay and mission-only failures."""
import unittest

from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec, OperatingPoint
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource
from turbojet_studio.mdo.candidate_evaluation import CandidateEvaluation, filter_active_architecture_vars
from turbojet_studio.mdo.nsga2_optimizer import MDOConfig, NSGA2Optimizer
from turbojet_studio.mdo.slsqp_local import SLSQPLocalOptimizer
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline


class ArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = DesignFactory()
        cls.p = FastMDAPipeline(cls.f.graph)
        cls.ax = cls.f.materialize(cls.f.from_mission(MissionSpec("axial",800)))
        cls.rad = cls.f.materialize(cls.f.from_mission(MissionSpec("radial",60)))

    def optimize(self, state, names, auto=True):
        config = MDOConfig(design_vars=names, population_size=4, autonomous_iters_max=1,
                           auto_scale_geometry=auto, enable_slsqp_polish=False, use_pymoo_if_available=False)
        return NSGA2Optimizer(self.f.graph, pipeline=self.p).optimize(state,config=config)

    def test_turbines(self):
        axial = ("D_turb_mean_m","zweifel_ngv","zweifel_rotor","K_taper_blade","M5_abs_exit")
        radial = ("rad_U4_over_C0","rad_D5_hub_over_tip","rad_D5_exducer_tip_over_D4",
                  "rad_alpha4_nozzle_deg","rad_backface_scallop_ratio")
        common = ("D2_imp_m","alpha5_exit_swirl_deg")
        names = axial + radial + common
        self.assertEqual(filter_active_architecture_vars(self.ax,names),axial+common)
        for arch in ("radial_inflow_1stage","mixed_flow_1stage"):
            state = self.rad.with_updates({"turbine_arch_type":arch},graph=self.f.graph)
            self.assertEqual(filter_active_architecture_vars(state,names),radial+common)

    def test_duct_diffuser_and_shaft(self):
        names = ("pipe_diffuser_div_angle_2theta_deg","s_duct_area_ratio_A2_A1","shaft_hollow_id_m")
        self.assertEqual(filter_active_architecture_vars(self.rad,names),())
        self.assertEqual(filter_active_architecture_vars(self.ax,names),names[-1:])
        pipe = self.ax.with_updates({"comp_diffuser_type":"pipe","inlet_arch_type":"s_duct_submerged"},
                                    graph=self.f.graph)
        self.assertEqual(filter_active_architecture_vars(pipe,names),names)

    def test_nsga_pressure_and_geometry_replay(self):
        result = self.optimize(self.ax,("D2_imp_m","rad_U4_over_C0","PR_c"))
        self.assertEqual(result.design_vars,("D2_imp_m","PR_c"))
        for candidate in result.all_evaluated:
            for k,v in candidate.requested_values.items():
                self.assertLessEqual(abs(candidate.state[k]-v),1e-12)
        c = result.all_evaluated[-1]
        replay = apply_parameter_updates(self.ax,c.requested_values,graph=self.f.graph,
                                         writer="replay",source=ParameterSource.MDO)
        r = FastMDAPipeline(self.f.graph).solve(replay,auto_scale_geometry=True,validate_ranges=False,
                                               policy=SolvePolicy(optimizer_keys=set(c.active_design_vars)))
        for k in ("F_net_N","D2_imp_m","tsfc_total_tank_kg_N_h","engine_dry_mass_total_kg","SM_0D_pct"):
            self.assertEqual(c.state[k],r.final_state[k])
        self.assertEqual(c.constraint_violation,CandidateEvaluation(c.requested_values,r).constraint_violation)
        with self.assertRaises(ValueError):
            CandidateEvaluation({"D2_imp_m":0.12345},r)

    def test_slsqp_radial_exact_probes(self):
        d = self.f.from_mission(MissionSpec("small",60,dry_mass_max_kg=.001))
        st = self.f.materialize(d)
        result = SLSQPLocalOptimizer(self.f.graph,pipeline=self.p,use_scipy_if_available=False).refine(
            st,design_vars=("rad_U4_over_C0","D_turb_mean_m","D2_imp_m","shaft_hollow_id_m"),
            max_iters=1,auto_scale_geometry=True)
        self.assertEqual(result.design_vars,("rad_U4_over_C0","D2_imp_m"))
        self.assertGreater(len(result.all_evaluated),1)
        self.assertFalse(result.feasible)
        self.assertGreater(result.constraint_violation,0)
        for e in result.all_evaluated:
            self.assertIn("dry_mass_max_kg",e.mission_violations)
            for k,v in e.requested_values.items():
                self.assertLessEqual(abs(e.result.final_state[k]-v),1e-12)

    def test_cruise_required_thrust(self):
        mission = MissionSpec("climb",300,operating_points=(OperatingPoint("c",4000,.4,0,900,"cruise"),))
        st = self.f.materialize(self.f.from_mission(mission))
        result = self.optimize(st,("D2_imp_m","Tt4_K"))
        self.assertFalse(result.pareto_front)
        for c in result.all_evaluated:
            self.assertFalse(c.feasible)
            self.assertGreater(c.constraint_violation,c.hard_block_failed)
            self.assertIn("thrust:c",c.evaluation.mission_violations)

    def test_mass_and_od_alone_exclude_otherwise_passing_design(self):
        # Use a real gate-clean legacy seed to isolate the added mission constraints.
        seed = self.f.from_je180()
        spec = MissionSpec("tight",800,dry_mass_max_kg=.1,od_max_m=.1)
        st = seed.with_updates({},graph=self.f.graph,aux_updates={"mission_spec":spec.to_dict()})
        result = self.optimize(st,("bearing_lube_fuel_frac","fuel_pump_tau_s"),auto=False)
        self.assertFalse(result.pareto_front)
        control = result.all_evaluated[0]
        self.assertTrue(control.converged)
        self.assertEqual(control.hard_block_failed,0)
        self.assertEqual(set(control.evaluation.mission_violations),{"od_max_m","dry_mass_max_kg"})
        self.assertGreater(control.constraint_violation,0)
        self.assertFalse(control.feasible)
