"""Resolve each route against the exact catalog used by sizing and dispatch."""
from math import isfinite
from ..catalogs.materials import Process, get_material
from ..solvers.structural_rotordyn_1d import impeller_alloy_properties, turbine_alloy_properties, shaft_alloy_properties
from ..solvers.dfam_gdt_mfg_1d import MELTPOOLNET_ALLOY_DB

IMP = "impeller_mixed_flow"
TURB = "turbine_rotor_blisk"
SHAFT = "shaft_hollow_drum"
NOSE = "pmg_nose_rotor"


def process_plan(s, assembly, catalog):
    temps = s.auxiliary_context.get("thermal_summary", {}).get("temperatures_K", {})
    t3, t2, blade = s["Tt3_K"], s["Tt2_K"], max(650., s["T_rotor_metal_nom_K"])
    imp = impeller_alloy_properties(s["comp_impeller_material"], max(340., t3+18))
    turb = turbine_alloy_properties(s["turbine_rotor_material"])
    metal = .375*t3 + .625*blade
    hub = max(.004, s["D5_turb_tip_m"]/2-s["h5_rotor_m"])
    rotor_temp = (metal*hub+blade*s["h5_rotor_m"])/(hub+s["h5_rotor_m"])
    blocks, routes = [], {}
    if s.auxiliary_context.get("catalog_sha256") != catalog.catalog_sha256:
        blocks.append("STALE or missing catalog_sha256")
    if not s.auxiliary_context.get("thermal_summary", {}).get("converged"):
        blocks.append("Thermal network incomplete")
    for key in assembly.parts:
        if key.startswith("bearings_"):  # reference envelope, purchased as a pair
            continue
        process = Process.FORGED_CNC
        if key == IMP:
            alloy = s["comp_impeller_material"].removesuffix("_forged_CNC")
            temp, alpha, rho = t2+.815*max(40., t3-t2), imp["alpha"], imp["rho"]
        elif key == TURB:
            alloy = s["turbine_rotor_material"].split("_")[0]
            process = {"investment_cast_HIP_CNC": Process.INVESTMENT_CAST_HIP,
                       "forged_CNC": Process.FORGED_CNC, "LPBF_HIP_Z": Process.LPBF_HIP_Z,
                       "LPBF_HIP_XY": Process.LPBF_HIP_XY}.get(s["turbine_rotor_mfg_route"])
            temp, alpha, rho = rotor_temp, turb[-1], turb[0]
        elif key in (SHAFT, NOSE):
            alloy = s["shaft_material"].removesuffix("_CNC_ground")
            if "_or_" in alloy:
                alternatives = [name for name in alloy.split("_or_") if any(
                    m.alloy==name and m.process==process for m in catalog.materials)]
                if len(alternatives)==1:
                    alloy = alternatives[0]
                else:
                    blocks.append(f"Select one shaft alloy for {key}")
            temp = temps.get("front" if key == NOSE else "rear", s["bearing_temp_rear_K"])
            alpha, rho = 12.2e-6, shaft_alloy_properties(s["shaft_material"])["rho"]
        else:
            front = key.startswith(("static_monolith_1", "crossover"))
            alloy = "IN718" if front else s["ngv_material" if key=="turbine_ngv" else "combustor_material"].split("_")[0]
            process = Process.LPBF_HIP_Z if s["lpbf_build_axis_orientation"]=="plus_Z_vertical_axial" else None
            temp = t2+.738*max(40., t3-t2) if front else .265*t3+.735*blade
            spec = MELTPOOLNET_ALLOY_DB.get(alloy)
            alpha, rho = (13e-6 if front else 14.5e-6), spec.density_kg_m3 if spec else None
            if alloy!="IN718" or (front and not s["comp_diffuser_mfg_route"].startswith("LPBF_IN718")):
                blocks.append(f"Unsupported LPBF inspection route: {key}")
        record = None
        try:
            record = get_material(alloy, process, materials=catalog.materials)
            a = record.at(temp)["alpha_per_K"]
            if not a or not isfinite(a) or a <= 0 or not record.source or not record.heat_treatment:
                raise ValueError
            if key == TURB:
                record.at(s["T_rotor_metal_max_K"])
                if not record.creep_data_verified or not record.creep:
                    blocks.append("Process-specific creep data")
            alpha = a
        except (KeyError, ValueError, IndexError):
            blocks.append(f"Material / process / alpha(T): {key} {alloy} {process} @ {temp:.2f} K")
        routes[key] = dict(alloy=alloy, process=process, heat_treatment=record.heat_treatment if record else None,
                           source=record.source if record else "screening estimate", temperature_K=temp,
                           alpha_per_K=alpha, density_kg_m3=rho,
                           lpbf=process in (Process.LPBF_HIP_XY, Process.LPBF_HIP_Z))
    return routes, blocks
