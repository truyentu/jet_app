from dataclasses import dataclass
from math import atan2, degrees, hypot
from .radial_equilibrium import Triangle


@dataclass(frozen=True, slots=True)
class BladeSection:
    inlet: Triangle
    outlet: Triangle
    reaction: float
    beta_blade_in_deg: float
    beta_blade_out_deg: float
    wrap_angle_deg: float
    chord_m: float
    thickness_m: float


def blade_sections(a, b, rotating, te):
    """Zero incidence/deviation seed. Signed wrap integrated along each streamline."""
    rows = []
    dz = b.station.z-a.station.z
    for x,y in zip(a.points,b.points):
        tx = (x.C_theta - (x.U if rotating else 0))/x.C_m
        ty = (y.C_theta - (y.U if rotating else 0))/y.C_m
        work = y.U*y.C_theta-x.U*x.C_theta
        dke = .5*(y.C_m**2+y.C_theta**2-x.C_m**2-x.C_theta**2)
        reaction = 1-dke/work if rotating and work else 0.
        length = hypot(dz,y.r-x.r)
        wrap = .5*length*(tx/x.r+ty/y.r)
        chord = hypot(length,.5*length*(tx+ty))
        rows.append(BladeSection(x,y,reaction,degrees(atan2(tx,1)),degrees(atan2(ty,1)),
                                 degrees(wrap),chord,max(te,.065*chord)))
    return tuple(rows)
