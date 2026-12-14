import numpy as np
from .mesh import grid, loft, tube


def diffuser(s, layout, flow, level):
    z, r = layout.z_mm, layout.r_mm
    kind = s["comp_diffuser_type"]
    width = 1000*s["b2_imp_m"]
    start = z["imp_end"]
    if kind == "vaneless" or not s["Z_diff_vanes"]:
        return {"smooth_annulus": tube(start+width*.55, start+width*.75,
                                       r["diff_le"], r["diff"], 48*level)}
    pipe = kind == "pipe"
    crossover = kind == "crossover_vaned"
    t, inlet, outlet = grid(flow.diffuser, (4 if pipe else 9 if crossover else 6)*level)
    dh = (inlet-r["diff_le"])*(1-t) + (outlet-r["diff"])*t
    turn = np.pi/2*t**2 if crossover else np.zeros_like(t)
    radius = r["diff_le"] + (r["diff"]-r["diff_le"])*(2*t-t*t if crossover else t)
    axial = start + (1.9*width*t**3 if crossover else 0.)
    # D4 is the maximum diameter. During the crossover the annulus
    # turns axial, so its outer streamline follows the specified envelope.
    radial = radius + (dh-dh[:, -1:])*np.sin(turn)
    vanes = loft(flow.diffuser, radial, axial - dh*np.cos(turn),
                 s["Z_diff_vanes"], wedge=pipe)
    return {kind: vanes}
