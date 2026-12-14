"""Preliminary steady nodal heat balance and passive transient after fuel cutoff."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True, slots=True)
class ThermalResult:
    temperatures_K: dict
    energy_residuals_W: dict
    post_shutdown_heat_soak_K: float
    converged: bool
    heat_soak_history: tuple = ()
    bearing_loss_W: float = 0.0
    shaft_conductance_W_K: float = 0.0

    def summary(self):
        return dict(temperatures_K=self.temperatures_K,energy_residuals_W=self.energy_residuals_W,
                    post_shutdown_heat_soak_K=self.post_shutdown_heat_soak_K,
                    heat_soak_history=self.heat_soak_history,
                    converged=self.converged,fidelity="preliminary",
                    bearing_loss_W=self.bearing_loss_W,
                    shaft_conductance_W_K=self.shaft_conductance_W_K)


def solve_thermal_network(v, air, bearing_loss_W, shaft_conductance_W_K):
    # Preliminary conductances scale with wetted area. The shaft and housing
    # form parallel paths, with the thermal break in series on the housing.
    names = ("back","front","rear","housing","disk")
    scale = (v["D2_imp_m"]/.1)**2
    g = shaft_conductance_W_K
    A = np.zeros((5,5))
    Q = np.zeros(5)
    def link(i,j,k):
        A[i,i] += k
        A[j,j] += k
        A[i,j] -= k
        A[j,i] -= k

    def sink(i,k,t):
        A[i,i] += k
        Q[i] += k*t

    link(0,1,3*g)
    link(1,2,g)
    link(2,4,3*g)
    link(1,3,2*scale)
    link(2,3,3*scale)
    link(3,4,scale/(.6+v["stator_thermal_break_m"]/.001))
    # Natural convection continues after the forced stream stops.
    sink(3,.2*scale,v["Tt2_K"])
    sink(0,.06*scale,v["Tt2_K"])
    sink(4,.035*scale,v["Tt2_K"])
    passive, ambient = A.copy(), Q.copy()
    sink(3,1.8*scale,v["Tt2_K"])
    sink(0,.54*scale,v["Tt2_K"])
    sink(4,.315*scale,v["Tt2_K"])
    sink(0,7*scale,air.temperatures_K["back"])
    sink(4,6*scale,v["T_rotor_metal_nom_K"])
    sink(4,1005*max(0.,air.branch_flows_kg_s["purge_feed"]),air.temperatures_K["disk"])
    mist = 0 if v["bearing_lube_system"]=="air_foil_oil_free" else v["bearing_lube_fuel_frac"]*v["mdot_fuel_comb_kg_s"]
    for i,f in ((1,.42),(2,.58)):
        sink(i,f*air.bearing_flow_kg_s*1005,air.temperatures_K["bearing"])
        sink(i,f*mist*2050,v["Tt2_K"])
        Q[i] += f*bearing_loss_W
    steady = np.linalg.solve(A,Q)
    residual = A@steady-Q
    # Backward Euler with finite metal heat capacities, zero bleed and friction.
    capacity = np.array([140.,40.,50.,280.,210.])*scale**1.5
    dt = 10.
    storage = capacity/dt
    operator = np.linalg.inv(passive+np.diag(storage))
    transient = steady
    soak = 0.
    history = [(0.0, float(steady[1]), float(steady[2]), float(steady[3]), float(steady[4]), float(steady[0]))]
    for step in range(1, 91):
        transient = operator@(ambient+storage*transient)
        soak = max(soak,*(transient[1:3]-steady[1:3]))
        history.append((step*dt, float(transient[1]), float(transient[2]),
                        float(transient[3]), float(transient[4]), float(transient[0])))
    return ThermalResult(dict(zip(names,steady.tolist())),dict(zip(names,residual.tolist())),
                         float(soak),bool(max(abs(residual)) < 1e-6),
                         tuple(history),float(bearing_loss_W),float(shaft_conductance_W_K))


def evaluate_air_and_thermal_transient(state, *, catalog_repository=None):
    """On-demand secondary-air + steady/900 s heat-soak transient evaluation for UI plots."""
    from .secondary_air_network import solve_secondary_air_network
    from .structural_rotordyn_1d import evaluate_bearing_thermal_and_eta_m, shaft_alloy_properties

    v = state.values if hasattr(state, "auxiliary_context") else state
    aux = getattr(state, "auxiliary_context", {}) or {}
    # Replay the exact coupled solve, including its boundary conditions and residuals.
    # A partial/failed snapshot must never be replaced by a successful default solve.
    if aux.get("secondary_air_summary") is not None or aux.get("thermal_summary") is not None:
        from dataclasses import fields
        from .secondary_air_network import SecondaryAirResult
        air_data = aux.get("secondary_air_summary") or {}
        thermal_data = aux.get("thermal_summary") or {}
        if not air_data.get("converged") or not thermal_data.get("converged"):
            raise ValueError(aux.get("mda_failure_reason") or "FAILED coupled network")
        try:
            air = SecondaryAirResult(**{f.name: air_data[f.name] for f in fields(SecondaryAirResult)})
            thermal = ThermalResult(**{f.name: thermal_data[f.name] for f in fields(ThermalResult)})
        except KeyError as exc:
            raise ValueError(f"Incomplete network snapshot ({exc}). Re-solve MDA.") from exc
        if tuple(row[0] for row in thermal.heat_soak_history) != tuple(range(0, 901, 10)):
            raise ValueError("Incomplete transient. Re-solve MDA.")
        return air, thermal
    seal = None
    if catalog_repository is not None:
        radius = max(float(v["comp_balance_seal_radius_m"]), float(v["turb_rim_seal_radius_m"]))
        seal = min((s for s in catalog_repository.seals if s.max_radius_m >= radius),
                   key=lambda s: s.max_radius_m, default=None)
    air_kwargs = {}
    if seal is not None:
        air_kwargs.update(
            teeth=seal.teeth,
            hot_gap_m=seal.gap_factor * float(v["tip_clearance_hot_m"]),
            rim_gap_m=seal.rim_factor * float(v["turb_tip_clearance_hot_m"]),
        )
    air = solve_secondary_air_network(v, **air_kwargs)
    th_sum = aux.get("thermal_summary") or {}
    p_loss = th_sum.get("bearing_loss_W")
    g_shaft = th_sum.get("shaft_conductance_W_K")
    if p_loss is None or g_shaft is None or (float(p_loss) <= 0.0 and float(g_shaft) <= 0.0):
        sh_mat = shaft_alloy_properties(str(v["shaft_material"]))
        dm_mm = 500.0 * (float(v["bearing_bore_d_m"]) + float(v["bearing_outer_D_m"]))
        brg = evaluate_bearing_thermal_and_eta_m(
            bearing_arch_type=str(v["bearing_arch_type"]),
            bearing_lube_system=str(v["bearing_lube_system"]),
            dm_mm=dm_mm,
            N_des_rpm=float(v["N_des_rpm"]),
            F_axial_N=float(v["F_axial_net_sls_N"]),
            Tt2_K=float(v["Tt2_K"]),
            Tt3_K=float(v["Tt3_K"]),
            Tt4_K=float(v["Tt4_K"]),
            bleed_rear_frac=float(v["bleed_rear_bearing_frac"]),
            mdot_air_kg_s=float(v["mdot_air_kg_s"]),
            mdot_fuel_comb_kg_s=float(v["mdot_fuel_comb_kg_s"]),
            lube_fuel_frac=float(v["bearing_lube_fuel_frac"]),
            stator_thermal_break_m=float(v["stator_thermal_break_m"]),
            shaft_od_m=float(v["shaft_hollow_od_m"]),
            shaft_id_m=float(v["shaft_hollow_id_m"]),
            shaft_span_m=float(v["shaft_bearing_span_m"]),
            shaft_k_W_mK=float(sh_mat["k_W_mK"]),
            W_t_W=float(v["W_t_W"]),
        )
        p_loss = float(brg["P_bearing_loss_W"])
        g_shaft = float(brg["G_shaft_W_K"])
    thermal = solve_thermal_network(v, air, float(p_loss), float(g_shaft))
    return air, thermal
