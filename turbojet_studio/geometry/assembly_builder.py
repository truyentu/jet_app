import numpy as np
from .mesh import revolve, tube, Shell, quads, xyz
from .impeller_builder import impeller
from .diffuser_builder import diffuser
from .combustor_builder import combustor
from .shaft_builder import shaft_group
from .axial_turbine_builder import axial_stage
from .radial_turbine_builder import radial_stage
from .geometry_validation import make_part

SPECS = (
    ("impeller_mixed_flow", "Impeller", "#2563eb"),
    ("turbine_rotor_blisk", "Turbine blisk", "#dc2626"),
    ("shaft_hollow_drum", "Shaft", "#94a3b8"),
    ("pmg_nose_rotor", "PMG spinner", "#0ea5e9"),
    ("bearings_7004_pair", "Bearing pair", "#10b981"),
    ("static_monolith_1_front_diffuser", "M1 · Inlet and diffuser", "#d97706"),
    ("static_monolith_2_combustor_ngv", "M2 · Combustor and NGV", "#f97316"),
    ("static_monolith_3_exhaust_nozzle", "M3 · Exhaust", "#64748b"),
    ("crossover_diffuser_vanes", "Diffuser", "#f59e0b"),
    ("turbine_ngv", "NGV", "#fb923c"),
)


def exhaust(s, layout, level, rotor_tip):
    z, r = layout.z_mm, layout.r_mm
    a, b, c = z["ngv_end"], z["turb_end"], z["nozzle_end"]
    wall = 1000*s["dfam_min_wall_thickness_m"]
    clear = 1000*s["turb_tip_cl_cold_radial_m"]
    inlet = rotor_tip[0][1]+clear
    tip = r["turb_tip"]+clear
    exit_r = r["exit"]
    n = 64*level
    contour = [(x,y+clear) for x,y in reversed(rotor_tip)]
    shroud = revolve([(a, inlet), (a, r["shroud"]), (b, r["shroud"]),
                       (c, exit_r+wall), (c, exit_r)] + contour, n)
    cone = revolve([(b, 0.), (b, .85*r["exit_hub"]), (b+.8*(c-b), 0.)], n)
    count = s["n_exhaust_struts"]
    parts = {"shroud_nozzle": shroud, "tailcone": cone}
    if count:
        phase = np.arange(count)*2*np.pi/count
        v = np.array([xyz(rad, phase+angle, b+dz*(c-b))
                      for dz in (.08, .2)
                      for rad in (.85*r["exit_hub"]*(1-dz/.8), tip+(exit_r-tip)*dz)
                      for angle in (-.025, .025)])
        faces = [(0,1,3,2), (4,6,7,5), (0,4,5,1), (2,3,7,6), (0,2,6,4), (1,5,7,3)]
        parts["struts"] = Shell(np.concatenate([quads(*v[list(ids)]) for ids in faces]))
    return parts


def build_parts(s, layout, flow, level):
    wheel, intake = impeller(s, layout, flow, level)
    shaft, nose, bearings = shaft_group(s, layout, level)
    stage = axial_stage if s["turbine_arch_type"] == "axial_1stage" else radial_stage
    ngv, rotor, rotor_tip = stage(s, layout, flow, level)
    z, r = layout.z_mm, layout.r_mm
    front = {"intake": intake, "diffuser_case": tube(z["imp_end"]-500*s["b2_imp_m"],
             z["diff_end"], r["case_in"], r["case"], 64*level)}
    groups = (wheel, rotor, shaft, nose, bearings, front, combustor(s, layout, level),
              exhaust(s, layout, level, rotor_tip), diffuser(s, layout, flow, level), ngv)
    return {spec[0]: make_part(spec, group) for spec, group in zip(SPECS, groups, strict=True)}
