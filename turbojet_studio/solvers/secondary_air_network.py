"""Preliminary secondary circuit. Only signed compressor extractions enter the cycle."""
from dataclasses import dataclass
from math import pi, sqrt
import numpy as np
from .seal_cavity_network import disk_pressure, labyrinth_leakage


@dataclass(frozen=True, slots=True)
class SecondaryAirResult:
    converged: bool
    cavity_pressures: dict
    temperatures_K: dict
    branch_flows_kg_s: dict
    mass_residuals_kg_s: dict
    enthalpy_residuals_W: dict
    bleed_kg_s: float
    bearing_flow_kg_s: float
    hot_gas_ingestion_detected: bool
    iterations: int

    @property
    def mass_balance_residual_kg_s(self):
        return max(map(abs,self.mass_residuals_kg_s.values()))

    def summary(self):
        return dict(fidelity="preliminary", converged=self.converged, cavity_pressures=self.cavity_pressures,
                    temperatures_K=self.temperatures_K, branch_flows_kg_s=self.branch_flows_kg_s,
                    mass_residuals_kg_s=self.mass_residuals_kg_s, enthalpy_residuals_W=self.enthalpy_residuals_W,
                    mass_balance_residual_kg_s=self.mass_balance_residual_kg_s,
                    enthalpy_residual_W=max(map(abs,self.enthalpy_residuals_W.values())),
                    bleed_kg_s=self.bleed_kg_s, bearing_flow_kg_s=self.bearing_flow_kg_s,
                    hot_gas_ingestion_detected=self.hot_gas_ingestion_detected, iterations=self.iterations)


def solve_secondary_air_network(v, *, hot_gap_m=None, teeth=5, rim_gap_m=None,
                                P4s=None, P5s=None, max_iter=30, swirl=.43):
    p2,p3,t3 = v["Pt2_Pa"],v["Pt3_Pa"],v["Tt3_K"]
    omega = v["N_des_rpm"]*pi/30
    r2 = v["D2_imp_m"]/2
    shaft = min(.5*v["bearing_bore_d_m"], .375*v["D1h_imp_m"])
    rc = max(shaft+.001,min(r2-.002,v["comp_balance_seal_radius_m"]))
    axial = v["turbine_arch_type"] == "axial_1stage"
    disk = .5*(v["D5_turb_hub_m"] if axial else v["rad_D4_tip_m"])
    rt = max(shaft+.001,min(disk-.001,v["turb_rim_seal_radius_m"]))
    if hot_gap_m is None:
        hot_gap_m = .55*v["tip_clearance_hot_m"]
    if rim_gap_m is None:
        rim_gap_m = .65*v["turb_tip_clearance_hot_m"]
    if min(hot_gap_m,rim_gap_m) <= 0:
        raise ValueError("nonpositive hot seal gap")
    # Convert total pressure to a local static boundary using the live 1D Mach.
    def static(pt,m):
        return pt/(1+.165*m*m)**(1.33/.33)
    p4 = static(v["Pt4_Pa"],v["M4_ngv_exit"] if axial else .8) if P4s is None else P4s
    p5 = static(v["Pt5_Pa"],v["M5_abs_exit"]) if P5s is None else P5s
    # Size metering areas with nominal choked flux. The fractions are design
    # requests, never additive losses on top of the solved source flows.
    scale = v["mdot_air_kg_s"]*sqrt(287*t3)/(.68*p3)
    ac = scale*v["bleed_comp_seal_leak_frac"]
    ab = scale*v["bleed_rear_bearing_frac"]
    at = scale*v["turb_rim_seal_purge_frac"]
    nodes = ("back","bearing","disk")
    boundaries = {"supply":(p3,t3),"diffuser":(p3/(1+.2*v["M4_diff_exit"]**2)**3.5,t3),
                  "eye":(p2,v["Tt2_K"]),"rim":(p4,v["Tt4_K"]),"exhaust":(p5,v["Tt5_K"])}
    # A wider feed annulus supplies the restrictive multi-tooth back seal.
    links = (("diffuser","back","back_feed",2.5*ac), ("back","bearing","labyrinth",0.),
             ("supply","bearing","bearing_feed",ab), ("bearing","eye","vent",3*(ab+ac)),
             ("supply","disk","purge_feed",at), ("disk","rim","rim_purge",1.3*pi*rt*rim_gap_m),
             ("disk","exhaust","aft_leak",.18*at), ("disk","bearing","inner_leak",.09*at))

    def balance(x):
        P = {k:b[0] for k,b in boundaries.items()}
        T = {k:b[1] for k,b in boundaries.items()}
        P.update(zip(nodes,(x[:3]*p3).tolist()))
        T.update(zip(nodes,(x[3:]*t3).tolist()))
        pb,back = disk_pressure(P["back"],T["back"],omega,rc,r2,swirl)
        pi_b,inner = disk_pressure(P["bearing"],T["bearing"],omega,shaft,rc,.25)
        pr,rim = disk_pressure(P["disk"],T["disk"],omega,rt,disk,swirl)
        pressures = dict(comp_outer_Pa=back,comp_inner_Pa=inner,turb_outer_Pa=rim,
                         P4s_Pa=p4,P5s_Pa=p5,
                         back_edge_Pa=pb,rim_edge_Pa=pr,**{k+"_Pa":P[k] for k in nodes})
        mass = dict.fromkeys(P,0.)
        heat = dict.fromkeys(P,0.)
        flows = {}
        for i,j,key,area in links:
            a = pr if key=="rim_purge" else P[i]
            b = pb if key=="back_feed" else pi_b if key=="labyrinth" else P[j]
            temp = T[i] if a >= b else T[j]
            if key=="labyrinth":
                flow = labyrinth_leakage(a,b,temp,rc,hot_gap_m,teeth)
            else:
                high = max(a,b)
                ratio = max(.52828,min(a,b)/high)
                flux = high*sqrt(max(0.,7*(ratio**(2/1.4)-ratio**(2.4/1.4)))/(287*temp))
                flow = area*flux*(1 if a>=b else -1)
            flows[key] = flow
            mass[i] -= flow
            mass[j] += flow
            heat[i] -= flow*1005*temp
            heat[j] += flow*1005*temp
        # Advective heat residual, preconditioned by the continuity equations.
        residual = np.array([mass[k] for k in nodes]+
                            [(heat[k]/1005-mass[k]*T[k])/t3 for k in nodes])
        return residual, pressures, {k:T[k] for k in nodes}, flows, {k:mass[k] for k in nodes}, {k:heat[k] for k in nodes}

    x = np.array([.74, .65*p2/p3+.35, .5*(1+p4/p3), 1., 1., 1.])
    converged = False
    for iteration in range(max_iter+1):
        residual,pressures,temps,flows,mass,heat = balance(x)
        norm = max(abs(residual))
        if norm < 1e-10 and max(map(abs,heat.values())) < .0002:
            converged = True
            break
        if iteration == max_iter:
            break
        jac = np.column_stack([(balance(x+dx)[0]-residual)*1e6 for dx in np.eye(6)*1e-6])
        try:
            step = np.linalg.solve(jac,residual)
        except np.linalg.LinAlgError:
            break
        for j in range(16):
            trial = x-step*(.5**j)
            if min(trial) > .01 and max(abs(balance(trial)[0])) < norm:
                x = trial
                break
        else:
            break
    bleed = sum(flows[k] for k in ("back_feed","bearing_feed","purge_feed"))
    return SecondaryAirResult(converged,pressures,temps,flows,mass,heat,bleed,max(0.,flows["vent"]),
                              flows["rim_purge"]<0 or flows["aft_leak"]<0,iteration)
