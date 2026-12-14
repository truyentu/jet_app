"""Equivalent annuli normal to the streamlines. Radial ports preserve 2*pi*r*b."""
from dataclasses import dataclass
from math import pi, sqrt

@dataclass(frozen=True, slots=True)
class Station:
    name: str
    z: float
    r_hub: float
    r_shroud: float
    inclination_deg: float = 0.

    @property
    def mean(self):
        return (self.r_hub + self.r_shroud) / 2


def meridional_geometry(v):
    length, d, b = v["axial_length_imp_m"], v["D2_imp_m"], v["b2_imp_m"]
    def port(name, z, diameter, width, angle):
        return Station(name, z, (diameter-width)/2, (diameter+width)/2, angle)

    # Equivalent diffuser discharge area from discharge Mach and mass flux.
    m = v["M4_diff_exit"]
    t = v["Tt3_K"] / (1 + .2*m*m)
    flux = v["Pt3_Pa"]*(t/v["Tt3_K"])**3.5 / (287*t)*m*sqrt(1.4*287*t)
    dd = v["D4_diff_max_m"]
    comp = (Station("inducer", 0., v["D1h_imp_m"]/2, v["D1t_imp_m"]/2),
            port("impeller_exit", length, d, b, v["cone_angle_deg"]),
            port("diffuser_inlet", length, v["D3_diff_le_m"], b, 90.),
            port("diffuser_exit", length, dd, v["mdot_air_kg_s"]/(pi*dd*flux), 90.))

    arch = v["turbine_arch_type"]
    stage = v["L_turb_stage_m"]
    if arch == "axial_1stage":
        d4 = (v["D4_turb_tip_m"] + v["D4_turb_hub_m"])/2
        b4 = (v["D4_turb_tip_m"] - v["D4_turb_hub_m"])/2
        h, s = v["D5_turb_hub_m"]/2, v["D5_turb_tip_m"]/2
        angle, inlet, exit_d = 0., d4, d4
        z1, z2 = v["cx_ngv_m"], stage-v["cx_rotor_m"]
    else:
        mixed = arch == "mixed_flow_1stage"
        angle = -55. if mixed else -90.
        d4, b4 = v["rad_D4_tip_m"], v["rad_b4_inlet_m"]
        inlet = v["rad_OD_casing_m"]
        exit_d = d4 + .12*(inlet-d4)
        s = d4*v["rad_D5_exducer_tip_over_D4"]/2
        h = s*v["rad_D5_hub_over_tip"]
        z1, z2 = (.26*stage, .32*stage) if mixed else (0., 0.)
    turb = (port("ngv_inlet", 0., inlet, b4*1.25, angle),
            port("ngv_exit", z1, exit_d, b4, angle),
            port("rotor_inlet", z2, d4, b4, angle),
            Station("rotor_exit", stage, h, s))
    if any(p.r_shroud <= p.r_hub or p.r_hub <= 0 for p in comp+turb):
        raise ValueError("nonpositive_annulus")
    return comp+turb
