"""Independent inspections of exported surfaces, coupons and extracted build data."""
from inspect import signature
from ..solvers.dfam_gdt_mfg_1d import (evaluate_lpbf_qa_coupon_dual_gate,
    run_preprint_buildfile_deterministic_diff, verify_watertight_2manifold_triangles)

BUILD_KEYS = ("lpbf_laser_power_W","lpbf_scan_speed_m_s","lpbf_hatch_spacing_um","lpbf_layer_thickness_um",
              "lpbf_baseplate_preheat_C","lpbf_chamber_o2_max_pct","lpbf_ved_J_mm3")


def inspection_plan(state, chain, build):
    args = {name:state["qa_"+name] for name in signature(evaluate_lpbf_qa_coupon_dual_gate).parameters
            if "qa_"+name in state}
    coupon = evaluate_lpbf_qa_coupon_dual_gate(relative_density_pct=state["lpbf_relative_density_pct"],**args)
    blocks = ["Build Plate #0: "+k for k in coupon["failed_checks"]]
    if not state["qa_build_plate_zero_qualified"]:
        blocks.append("Build Plate #0 qualification")
    if not state["qa_preprint_buildfile_audit_passed"]:
        blocks.append("Preprint audit")
    if build.get("geometry_sha256") != chain.manufacturing.geometry_sha256:
        blocks.append("Missing or STALE build file geometry_sha256")
    params = build.get("extracted_build_params",{})
    if build:
        import re
        if not re.fullmatch("[a-f0-9]{64}",build.get("build_file_sha256","")):
            blocks.append("Missing build file SHA-256")
    diff = run_preprint_buildfile_deterministic_diff(extracted_build_params=params,
        gcode_runtime_write_locked=state["lpbf_gcode_runtime_write_locked"] and build.get("gcode_runtime_write_locked") is True)
    blocks.extend("G-code lock / diff: "+d["param"] for d in diff["deviations"])
    blocks.extend("Build file differs: "+k for k in BUILD_KEYS if params.get(k)!=state[k])
    audits = {}
    for rev in (chain.cold,chain.manufacturing):
        checks = audits[rev.geometry_sha256] = {}
        for key,p in rev.assembly.parts.items():
            checks[key] = verify_watertight_2manifold_triangles(p.triangles_mm.tolist())
            if not checks[key]["is_watertight_2manifold"]:
                blocks.append("Nonmanifold "+rev.assembly.geometry_source+" "+key)
    return dict(coupon=coupon,build_file=build,diff=diff,meshes=audits), blocks
