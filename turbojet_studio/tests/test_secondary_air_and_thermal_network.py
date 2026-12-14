import unittest
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.seal_cavity_network import labyrinth_leakage, disk_pressure
from turbojet_studio.solvers.secondary_air_network import solve_secondary_air_network


class AirTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = DesignFactory()
        cls.g = f.graph
        cls.seed = f.materialize(f.from_mission(MissionSpec("network",300)))
        cls.state = FastMDAPipeline(cls.g).solve(cls.seed).final_state
        cls.air = solve_secondary_air_network(cls.state)

    def test_network_closure(self):
        a = self.air
        self.assertTrue(a.converged)
        self.assertLess(a.mass_balance_residual_kg_s,1e-9)
        self.assertLess(max(map(abs,a.enthalpy_residuals_W.values())),.0002)
        q = a.branch_flows_kg_s
        self.assertAlmostEqual(a.bleed_kg_s,q["vent"]+q["rim_purge"]+q["aft_leak"],8)
        self.assertGreater(q["labyrinth"],0)

    def test_single_extraction(self):
        s = self.state
        vent = s.auxiliary_context["secondary_air_summary"]["bleed_kg_s"]
        self.assertAlmostEqual(s["mdot_air_kg_s"]-vent,s["mdot_comb_air_kg_s"],8)
        self.assertAlmostEqual(s["mdot_comb_air_kg_s"]+s["mdot_fuel_comb_kg_s"],s["mdot_turb_kg_s"],8)

    def test_seal(self):
        args = (4e5,2e5,450,.02,.0001)
        self.assertGreater(labyrinth_leakage(*args,2),labyrinth_leakage(*args,8))
        self.assertAlmostEqual(-labyrinth_leakage(*args),labyrinth_leakage(2e5,4e5,*args[2:]))
        edge,mean = disk_pressure(2e5,450,10000,.01,.04,.5)
        self.assertGreater(edge,mean)
        self.assertGreater(mean,2e5)

    def test_mda_chain(self):
        a,b = [FastMDAPipeline(self.g,network_options={"hot_gap_m":gap}).solve(self.seed).final_state
               for gap in (.00009,.00013)]
        self.assertGreater(a.auxiliary_context["secondary_air_summary"]["cavity_pressures"]["comp_outer_Pa"],
                           b.auxiliary_context["secondary_air_summary"]["cavity_pressures"]["comp_outer_Pa"])
        for k in ("F_axial_net_sls_N","bearing_L10_base_iso281_h","bearing_temp_rear_K",
                  "secondary_air_bleed_frac","eta_m"):
            self.assertNotAlmostEqual(a[k],b[k],7,k)

    def test_ingestion(self):
        self.assertFalse(self.air.hot_gas_ingestion_detected)
        a = solve_secondary_air_network(self.state,P4s=1.15*self.state["Pt3_Pa"])
        self.assertTrue(a.converged and a.hot_gas_ingestion_detected)
        self.assertLess(a.branch_flows_kg_s["rim_purge"],0)
        self.assertGreater(a.temperatures_K["disk"],self.air.temperatures_K["disk"])

    def test_nonconvergence(self):
        self.assertFalse(solve_secondary_air_network(self.state,max_iter=0).converged)
        result = FastMDAPipeline(self.g,network_options={"max_iter":0}).solve(self.state)
        self.assertFalse(result.converged)
        aux = result.final_state.auxiliary_context
        self.assertIn("secondary_air_network",aux["mda_failure_reason"])
        self.assertFalse(aux["throughflow_summary"]["valid_for_cad"])
        self.assertFalse(aux["secondary_air_summary"]["converged"])

    def test_thermal(self):
        s = self.state
        th = s.auxiliary_context["thermal_summary"]
        self.assertLess(max(map(abs,th["energy_residuals_W"].values())),1e-7)
        self.assertGreater(th["post_shutdown_heat_soak_K"],0)
        for key,val in (("stator_thermal_break_m",.008),("bearing_lube_fuel_frac",.07)):
            changed = FastMDAPipeline(self.g).solve(self.seed.with_updates({key:val},graph=self.g)).final_state
            self.assertNotAlmostEqual(changed["bearing_temp_rear_K"],s["bearing_temp_rear_K"])
