"""Single bearing screening. Oil-air speed is an upper bound pending rig validation.

SKF 10112/6 EN pp.34-38 (CE/HCP4A) and GMN HY S 619/6 C TA.
Preload bands are preliminary design assumptions, not vendor preload classes.
"""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True, slots=True)
class Bearing:
    code: str
    bore_d_m: float
    outer_D_m: float
    width_B_m: float
    C_dyn_N: float | None
    C_static_N: float | None
    dmN_max: float
    preload_range_N: tuple[float,float]
    mass_kg: float | None
    kind: str = "Si3N4"


@dataclass(frozen=True, slots=True)
class Selection:
    component: Bearing | None
    rejection_reasons: dict[str,tuple[str,...]]
    L10_h: float | None = None

    @property
    def status(self):
        return "SELECTED" if self.component else "NO_FEASIBLE_COMPONENT"


# d, D, B [mm], C, C0 [N], oil-air [krpm], mass [g].
_ROWS = (
    ("HY S 619/6 C TA",6,15,5,1320,495,205,3),
    ("71900",10,22,6,2030,820,185,8), ("71901",12,24,6,2120,920,165,9),
    ("71902",15,28,7,3190,1400,140,13), ("7002",15,32,9,4420,1930,127,25),
    ("71903",17,30,7,3320,1560,127,14), ("7003",17,35,10,5850,2550,115,30),
    ("71904",20,37,9,4880,2400,106,32), ("7004",20,42,12,7410,3350,100,56),
    ("71905",25,42,9,5270,2850,90,36), ("7005",25,47,12,8320,4150,85,65),
    ("71906",30,47,9,5590,3250,75,45), ("7006",30,55,13,9360,5200,73,100),
    ("71907",35,55,10,7610,4750,65,67), ("7007",35,62,14,11400,6550,63,130),
    ("71908",40,62,12,9750,6100,58,88), ("71909",45,68,12,10100,6950,52,120),
)
HYBRID = tuple(Bearing(code+" CE/HCP4A" if code.isdigit() else code,d/1000,D/1000,B/1000,
                       C,C0,500*(d+D)*rpm,(max(10.,.006*C),.022*C),mass/1000)
               for code,d,D,B,C,C0,rpm,mass in _ROWS)
# Foil layout envelopes only. ISO 281 and static race ratings do not apply.
FOIL = tuple(Bearing(f"FOIL-REF-{d}",d/1000,2.4*d/1000,d/1000,None,None,
                     3e6,(0.,0.),None,"foil") for d in (6,10,15,20,25,30,35,40,45))
BEARINGS = HYBRID+FOIL


def select_bearing(min_bore, max_od, N_overspeed_rpm, F_axial_N, F_radial_N, min_L10_h,
                   *, bearings=BEARINGS, kind="Si3N4", locked=None):
    from ..solvers.structural_rotordyn_1d import (foil_journal_load_capacity_N,
        foil_thrust_load_capacity_N, iso281_ball_bearing_L10_h)
    if not all(map(isfinite,(min_bore,max_od,N_overspeed_rpm,F_axial_N,F_radial_N,min_L10_h))) or (
            min(min_bore,min_L10_h)<0 or min(N_overspeed_rpm,max_od)<=0):
        raise ValueError("invalid bearing requirements")
    locked = locked or {}
    rejected, feasible = {}, []
    for b in bearings:
        reasons = []
        if b.kind != kind:
            reasons.append("architecture")
        if b.bore_d_m < min_bore:
            reasons.append("bore")
        if b.outer_D_m > max_od:
            reasons.append("OD")
        if 500*(b.bore_d_m+b.outer_D_m)*N_overspeed_rpm > b.dmN_max:
            reasons.append("dmN")
        if any(k in locked and locked[k] != value for k,value in
               (("bearing_bore_d_m",b.bore_d_m),("bearing_outer_D_m",b.outer_D_m),
                ("bearing_dynamic_C_N",b.C_dyn_N))):
            reasons.append("locked_geometry_or_rating")
        low,high = b.preload_range_N
        preload = locked.get("bearing_preload_wave_spring_N",low)
        if not low <= preload <= high:
            reasons.append("preload")
        life = None
        if b.kind=="foil":
            if min_L10_h:
                reasons.append("ISO281_not_applicable")
            if abs(F_radial_N)>foil_journal_load_capacity_N(b.bore_d_m,b.width_B_m,N_overspeed_rpm):
                reasons.append("journal_capacity")
            if abs(F_axial_N)>foil_thrust_load_capacity_N(b.outer_D_m,b.bore_d_m,N_overspeed_rpm):
                reasons.append("thrust_capacity")
        else:
            axial = max(abs(F_axial_N),preload)
            if max(abs(F_radial_N),.44*abs(F_radial_N)+1.45*axial)>b.C_static_N:
                reasons.append("static_load")
            life = iso281_ball_bearing_L10_h(b.C_dyn_N,F_radial_N,axial,N_overspeed_rpm,Y_factor=1.45)
            if life < min_L10_h:
                reasons.append("L10")
        if reasons:
            rejected[b.code] = tuple(reasons)
        else:
            feasible.append((b,life))
    b,life = min(feasible,key=lambda row:(row[0].bore_d_m,row[0].outer_D_m),default=(None,None))
    return Selection(b,rejected,life)
