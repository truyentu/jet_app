import numpy as np
from .mesh import grid, loft


def radial_stage(s, layout, flow, level):
    z, r = layout.z_mm, layout.r_mm
    mixed = s["turbine_arch_type"] == "mixed_flow_1stage"
    inclination = np.radians(55 if mixed else 90)
    t, inlet, outlet = grid(flow.ngv, (7 if mixed else 5)*level)
    ri, ro = (inlet[0]+inlet[-1])/2, (outlet[0]+outlet[-1])/2
    dh = (inlet-ri)*(1-t)+(outlet-ro)*t
    ngv = loft(flow.ngv, ri+(ro-ri)*t+np.cos(inclination)*dh,
               z["ngv_start"]+(z["ngv_end"]-z["ngv_start"])*t+np.sin(inclination)*dh,
               s["Z_ngv_vanes"])
    t, inlet, outlet = grid(flow.rotor, (12 if mixed else 10)*level)
    dh = inlet-r["turb_in"]
    # Quadratic bend from the inclined inlet annulus to the axial exducer.
    r0 = r["turb_in"] + dh*np.cos(inclination)
    radius = outlet + (r0-outlet)*(1-t)**2
    z0 = z["rotor_start"] + dh*np.sin(inclination)
    axial = z0 + (z["turb_end"]-z0)*(.35*t+.65*t*t if mixed else t*t)
    cut = (1-s["rad_backface_scallop_ratio"])*(z["turb_end"]-z["rotor_start"])
    rotor = loft(flow.rotor, radius, axial, s["Z_rotor_blades"], bore=r["journal"]*1.01,
                 scallop=cut)
    tip = list(zip(axial[:, -1], radius[:, -1]))
    return {"inflow_ngv": ngv}, {"mixed_blisk" if mixed else "radial_blisk": rotor}, tip
