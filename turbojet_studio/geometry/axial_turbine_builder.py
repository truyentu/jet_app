import numpy as np
from .mesh import linear_row, grid, loft


def axial_stage(s, layout, flow, level):
    z, r = layout.z_mm, layout.r_mm
    ngv = linear_row(flow.ngv, s["Z_ngv_vanes"], z["ngv_start"], z["ngv_end"], 5*level)
    t, inlet, outlet = grid(flow.rotor, 6*level)
    radius = inlet + (outlet-inlet)*t
    axial = np.broadcast_to(z["rotor_start"]+(z["turb_end"]-z["rotor_start"])*t, radius.shape)
    rotor = loft(flow.rotor, radius, axial, s["Z_rotor_blades"], bore=r["journal"]*1.01)
    return {"axial_ngv": ngv}, {"axial_blisk": rotor}, list(zip(axial[:, -1], radius[:, -1]))
