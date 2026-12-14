"""Replay the structural clearance model with nominal or measured cold fits."""
from inspect import signature
from ..solvers.structural_rotordyn_1d import evaluate_cold_to_hot_clearances, impeller_alloy_properties
from ..solvers.dfam_gdt_mfg_1d import evaluate_gdt_stackups_c1_c5
from .process_plan import IMP, TURB

FITS = ("comp_tip_cl_cold_inducer_m", "comp_tip_cl_cold_exit_m", "turb_tip_cl_cold_radial_m")


def clearances(s, routes, measured=None):
    imp = impeller_alloy_properties(s["comp_impeller_material"], max(340., s["Tt3_K"]+18))
    fits = {k: (measured or {}).get(k,s[k]) for k in FITS}
    args = {k:s[k] for k in signature(evaluate_cold_to_hot_clearances).parameters if k in s}
    args.update(imp_dr_cent_100_m=s["imp_rim_centrifugal_dr_m"], h5_turb_m=s["h5_rotor_m"],
                turb_dr_cent_100_m=s["turb_rotor_centrifugal_dr_m"], F_axial_sls_N=s["F_axial_net_sls_N"],
                F_axial_max_N=s["F_axial_net_max_corner_N"], imp_rho=imp["rho"], imp_E_Pa=imp["E_Pa"],
                omega_100_rad_s=s["omega_des_rad_s"], imp_alpha=routes[IMP]["alpha_per_K"],
                turb_alpha=routes[TURB]["alpha_per_K"], comp_cl_cold_inducer_m=fits[FITS[0]],
                comp_cl_cold_exit_m=fits[FITS[1]], turb_cl_cold_radial_m=fits[FITS[2]],
                zero_rub_min_cl_m=s["zero_rub_min_clearance_m"], os_fac=s["N_overspeed_qual_pct"]/100)
    return evaluate_cold_to_hot_clearances(**args)


def evaluate_stackup(s, routes, geometry_sha256, measured=None):
    cl = clearances(s, routes, measured)
    inputs = {k:s[k] for k in signature(evaluate_gdt_stackups_c1_c5).parameters if k in s}
    height = (500*(s["h4_ngv_m"]+s["h5_rotor_m"]) if s["turbine_arch_type"]=="axial_1stage"
              else max(3.5,1000*s["rad_b4_inlet_m"]))
    inputs.update(comp_inducer_hot_m=cl["comp_inducer_hot_m"], tip_clearance_hot_m=cl["comp_cl_hot_100_m"],
                  turb_tip_clearance_hot_m=cl["turb_cl_hot_100_m"], turb_tip_cl_pinch_min_m=cl["turb_cl_pinch_m"],
                  h_ngv_mean_mm=height)
    v = evaluate_gdt_stackups_c1_c5(**inputs)
    # GATE-07-06 and 07-07, split for actionable diagnostics.
    checks = dict(C1=v["gdt_c1_comp_exit_wc_min_m"]>=.00012 and v["gdt_c1_comp_exit_wc_max_m"]<=.0004
                  and s["imp_tip_runout_max_m"]<=min(.000025,.1*inputs["tip_clearance_hot_m"]),
                  C2=v["gdt_c2_inducer_wc_min_m"]>=.00015,
                  C3=v["gdt_c3_turb_pinch_wc_min_m"]>=.0001 and v["gdt_c3_turb_hot_wc_max_m"]<=.0004,
                  C4=v["gdt_c4_ngv_calibrated_wc_err_pct"]<=s["ngv_throat_tol_pct"]<=1.5,
                  C5=v["gdt_c5_tiebolt_preload_hot_N"]>=v["gdt_c5_tiebolt_req_min_N"]
                  and v["gdt_c5_tiebolt_retention_pct"]>=60.)
    return dict(geometry_sha256=geometry_sha256, checks=checks, clearances=cl, inputs=inputs, results=v)
