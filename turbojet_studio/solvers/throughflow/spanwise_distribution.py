"""Close Euler work on integrated fluxes, retaining the specified residual exit swirl."""
from math import radians, sin, sqrt
from .radial_equilibrium import solve_radial_equilibrium


def spanwise_distribution(v, geometry, **options):
    eye, imp, di, de, ni, ne, ri, re = geometry
    omega = v["N_des_rpm"]*3.141592653589793/30
    air, gas = v["mdot_air_kg_s"], v["mdot_turb_kg_s"]

    def flow(st, index, mach, ct, hot=False):
        return solve_radial_equilibrium(st, gas if hot else air, omega, v[f"Tt{index}_K"],
                                        v[f"Pt{index}_Pa"], mach, ct,
                                        gamma=1.33 if hot else 1.4, **options)

    def match(st, index, mach, power, hot):
        ct = power/((gas if hot else air)*omega*st.mean)
        for _ in range(6):
            result = flow(st,index,mach,ct,hot)
            if not result.converged or abs(result.power_W-power) <= abs(power)*1e-8:
                break
            ct *= power/result.power_W
        return result

    c1 = flow(eye,2,v["M1_axial"],0.)
    c2 = match(imp,3,v["M2_abs"],v["W_c_W"]+c1.power_W,False)
    c3 = match(di,3,v["M3_diff_inlet"],c2.power_W,False)
    def tangential(m, angle, tt, g):
        return m*sqrt(g*287*tt/(1+.5*(g-1)*m*m))*sin(radians(angle))
    md = v["M4_diff_exit"]
    c4 = flow(de,3,md,tangential(md,v["alpha4_diff_exit_deg"],v["Tt3_K"],1.4))
    m5 = v["M5_abs_exit"]
    t5 = flow(re,5,m5,tangential(m5,v["alpha5_exit_swirl_deg"],v["Tt5_K"],1.33),True)
    m4 = v["M4_ngv_exit"]
    if v["turbine_arch_type"] != "axial_1stage":
        ctheta = (v["W_t_W"]+t5.power_W)/(gas*omega*ri.mean)
        speed = ctheta/sin(radians(v["rad_alpha4_nozzle_deg"]))
        m4 = speed/sqrt(1.33*287*v["Tt4_K"]-.165*speed**2)
    t4 = match(ri,4,m4,v["W_t_W"]+t5.power_W,True)
    tn = match(ne,4,m4,t4.power_W,True)
    return c1,c2,c3,c4,flow(ni,4,.25,0.,True),tn,t4,t5
