"""Surface references are STL facet intervals. Fluid caps and periodic cuts require meshing."""
def boundary_registry(assembly):
    if assembly.fidelity.value != "analysis" or assembly.is_preview_only:
        raise ValueError("CFD requires ANALYSIS")
    z = assembly.station_layout.z_mm
    domains = {}
    for name, start, end, hub, shroud, blades in (
        ("compressor", "imp_start", "diff_end", "impeller_mixed_flow",
         "static_monolith_1_front_diffuser", ["impeller_mixed_flow", "crossover_diffuser_vanes"]),
        ("combustor", "comb_start", "comb_end", "static_monolith_2_combustor_ngv",
         "static_monolith_2_combustor_ngv", []),
        ("turbine", "ngv_start", "turb_end", "turbine_rotor_blisk",
         "static_monolith_3_exhaust_nozzle", ["turbine_ngv", "turbine_rotor_blisk"]),
        ("inlet", "nose", "imp_start", "pmg_nose_rotor", "static_monolith_1_front_diffuser", []),
        ("nozzle", "turb_end", "nozzle_end", "static_monolith_3_exhaust_nozzle",
         "static_monolith_3_exhaust_nozzle", []),
    ):
        parts = sorted(set([hub, shroud]+blades))
        domains[name] = dict(inlet=dict(z_mm=z[start]), outlet=dict(z_mm=z[end]),
                             hub=hub, shroud=shroud, blade_walls=blades,
                             periodic=dict(axis="z", pair=["minus","plus"], full_annulus=True),
                             cht_interface=parts,
                             surfaces={k:dict(assembly.parts[k].named_surfaces) for k in parts})
    return dict(geometry_sha256=assembly.geometry_sha256, units="mm", domains=domains)
