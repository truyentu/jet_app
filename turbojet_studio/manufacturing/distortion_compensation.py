"""Inherent strain screening, with explicit calibration and FEA interlocks."""
from inspect import signature
from ..solvers.dfam_gdt_mfg_1d import evaluate_inherent_strain_distortion


def distortion_budget(state):
    inputs = {k: state[k] for k in signature(evaluate_inherent_strain_distortion).parameters}
    missing = [k for k in ("inherent_strain_cantilever_calibrated", "calculix_3d_inherent_strain_verified")
               if state[k] is not True]
    if missing:
        inputs["pre_distortion_compensation_enabled"] = False
    result = evaluate_inherent_strain_distortion(**inputs)
    result["compensation_enabled"] = inputs["pre_distortion_compensation_enabled"]
    if result["distortion_max_pct_of_cnc_stock"] >= 50:
        missing.append("Residual distortion >= 50% CNC stock")
    return result, missing
