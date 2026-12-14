import numpy as np
from .mesh import grid, loft, revolve


def impeller(s, layout, flow, level):
    z, r = layout.z_mm, layout.r_mm
    t, eye, exit_r = grid(flow.impeller, 10*level)
    cone = np.radians(s["cone_angle_deg"])
    offset = exit_r-r["imp"]
    # Project the equivalent annulus onto a plane normal to the exit streamline.
    radial = eye + t**2*(r["imp"] + np.cos(cone)*offset - eye)
    axial = z["imp_start"] + (z["imp_end"]-z["imp_start"])*t - np.sin(cone)*offset*t**2
    wheel = loft(flow.impeller, radial, axial, s["Z_imp_main"],
                 sweep=s["backsweep_deg"], splitters=s["Z_imp_splitter"],
                 bore=r["journal"]*1.01)
    clear = 1000*((1-t)*s["comp_tip_cl_cold_inducer_m"] + t*s["comp_tip_cl_cold_exit_m"])
    profile = list(zip(axial[:, -1], radial[:, -1]+clear[:, 0]))
    wall = 1000*s["dfam_min_wall_thickness_m"]
    shroud = revolve(profile + [(x, y+wall) for x, y in reversed(profile)], 64*level)
    return {"hub_and_blades": wheel}, shroud
