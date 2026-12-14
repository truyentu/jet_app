"""Single axial datum at the spinner tip. All dimensions below are in mm."""
from math import pi, radians, sqrt, tan
from types import MappingProxyType
from .geometry_model import StationLayout


def make_layout(s):
    def mm(key):
        return 1000. * s[key]

    r = {name: mm(key)/2 for name, key in dict(
        case="OD_max_m", case_in="D_case_in_m", eye="D1t_imp_m", hub="D1h_imp_m",
        imp="D2_imp_m", diff_le="D3_diff_le_m", diff="D4_diff_max_m",
        liner_in="D_liner_in_m", liner_out="D_liner_out_m", tunnel="D_shaft_tunnel_m",
        bore="bearing_bore_d_m", bearing="bearing_outer_D_m", shaft="shaft_hollow_od_m",
        shroud="D_turb_shroud_od_m").items()}
    r["exit"] = 1000 * sqrt(s["A9_geom_m2"]/pi)
    r["journal"] = r["shaft"] if s["shaft_architecture"].startswith("solid") else r["bore"]
    stage = mm("L_turb_stage_m")
    if s["turbine_arch_type"] == "axial_1stage":
        r.update(turb_in=mm("D4_turb_tip_m")/2, turb_hub=mm("D4_turb_hub_m")/2,
                 turb_tip=mm("D5_turb_tip_m")/2, exit_hub=mm("D5_turb_hub_m")/2)
        ngv, rotor, lead = mm("cx_ngv_m"), stage-mm("cx_rotor_m"), 0.
    else:
        mixed = s["turbine_arch_type"] == "mixed_flow_1stage"
        d = mm("rad_D4_tip_m")/2
        tip = d*s["rad_D5_exducer_tip_over_D4"]
        r.update(turb_in=d, turb_hub=d, turb_tip=tip, exit_hub=tip*s["rad_D5_hub_over_tip"])
        lead = .75*mm("rad_b4_inlet_m")
        ngv, rotor = (.26*stage, .32*stage) if mixed else (0., 0.)
    # Preliminary packaging allowances for lengths absent from the 1D model.
    front = .46*r["imp"] + .3*r["bearing"]
    start = front + .65*r["bearing"]
    end = start + mm("axial_length_imp_m")
    diff = end + 3*mm("b2_imp_m")
    comb = diff + mm("stator_thermal_break_m")
    pz = comb + mm("L_pz_m")
    sz = pz + mm("L_sz_m")
    dz = sz + mm("L_dz_m")
    datum = dz + lead
    turb = datum + stage
    nozzle = turb + abs(r["turb_tip"] + mm("turb_tip_cl_cold_radial_m") - r["exit"])/tan(
        radians(s["nozzle_conv_half_angle_deg"]))
    z = dict(nose=0., ambient=-.25*r["imp"], brg_front=front,
             brg_rear=front+mm("shaft_bearing_span_m"), imp_start=start, imp_end=end,
             diff_end=diff, comb_start=comb, pz_end=pz, sz_end=sz, comb_end=dz,
             ngv_start=datum, ngv_end=datum+ngv, rotor_start=datum+rotor, turb_end=turb,
             nozzle_end=nozzle)
    return StationLayout(MappingProxyType(z), MappingProxyType(r))
