"""Coupled Fast Local MDA Pipeline (`01 <-> 02 <-> 03 <-> 04 <-> 05 <-> 06 <-> 07 -> 08`).

Implements the 4-tier deterministic convergence schedule locked in
`docs/software_specs/08_software_arch_llm_mdo_spec.md` Section 4.2 & `EQ-08-01`:
  - Tier 1: Exact float64 0D real-gas Brayton cycle (01) <-> 1D compressor/diffuser (02)
            <-> 1D annular combustor (03) <-> 1D axial/radial turbine (04)
  - Tier 2: 1D axisymmetric variable-thickness disk FEM + Modified Goodman HCF + cold-to-hot
            tip clearances + 1D Timoshenko+gyroscopic rotor critical speeds & ISO 1940 G2.5
            harmonic sweep (05) feeding hot tip clearances, eta_m & bleed back into Tier 1 (Loops L4, L5)
  - Tier 3: Real-gas off-design flight envelope & corner loads (CP1..CP8 + low-RNI altitude),
            inlet/nozzle/FADEC transient shaft dynamics (06), 5 GD&T stack-up chains & LPBF VED (07)
  - Tier 4: Deterministic AST Gatekeeper evaluation (102 HARD_BLOCK + 22 WARNING) & SLA telemetry (08)

Target SLA: < 2.0 s wall-clock on Windows host (GATE-08-02).
Read-only guarantee: Zero imports from legacy JE-180 solver scripts; writes zero files.
"""

from __future__ import annotations

import math
import time
from collections import UserDict
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

import psutil

from turbojet_studio.core.ast_gate_engine import (
    ASTGateEngine,
    GateReport,
    VERIFICATION_EVIDENCE_EXCLUSION_KEYS,
    build_3d_invalidation_updates,
    compute_design_physics_sha256,
    cycle_input_signature,
)
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.design_state import DesignState, DesignStateValidationError
from turbojet_studio.core.parameter_policy import SolvePolicy, resolve_solve_policy
from turbojet_studio.core.parameter_provenance import ParameterOrigin, ParameterSource
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.solvers.combustor_1d import (
    combustor_lbo_damkohler_1d,
    combustor_theta_loading_index,
    pressure_atomizer_turndown_dp,
    simplex_spray_smd_um,
    size_annular_combustor_1d,
)
from ..core.mission_spec import MissionSpec
from .maps import AnalyticalCompressorMap, AnalyticalTurbineMap, MapRepository
from .calibration_models import Analytical3DMarginCalibration, LegacyJE180Calibration
from .preliminary_sizing import PreliminarySizingEngine, packaging_warnings
from .secondary_air_network import solve_secondary_air_network
from .thermal_network import solve_thermal_network
from .throughflow import solve_engine_throughflow
from ..catalogs import DEFAULT_CATALOG, NO_FEASIBLE_COMPONENT
from turbojet_studio.solvers.compressor_diffuser_1d import (
    size_compressor_diffuser_stage,
)
from turbojet_studio.solvers.cycle_thermo_cht import (
    GeneralCompressorMap,
    P_STD,
    R_AIR,
    T_STD,
    fuel_stoich_far,
    size_cycle_for_target_thrust as _size_cycle_for_target_thrust,
    solve_off_design_point_general as _solve_off_design_point_fast,
)
from turbojet_studio.solvers.dfam_gdt_mfg_1d import solve_dfam_gdt_mfg_1d
from turbojet_studio.solvers.inlet_nozzle_control_1d import (
    evaluate_inlet_aerodynamics_and_distortion,
    solve_inlet_nozzle_control_1d,
)
from turbojet_studio.solvers.structural_rotordyn_1d import (
    evaluate_axial_thrust_balance,
    iso281_ball_bearing_L10_h,
    solve_structural_rotordynamics_1d,
)
from turbojet_studio.solvers.turbine_hot_1d import (
    compute_turbine_specific_speed_ts,
    size_axial_turbine_1d,
    size_radial_or_mixed_turbine_1d,
    turbine_alloy_properties,
)
from turbojet_studio.solvers.je180_golden_adapter import (
    GoldenRegressionResult,
    JE180GoldenSnapshot,
    compare_against_golden,
)


@dataclass(frozen=True, slots=True)
class MDAIterationRecord:
    iteration: int
    residual_rel: float
    dominant_var: str
    mdot_air_kg_s: float
    eta_c_is: float
    eta_t_is: float
    N_des_rpm: float
    tip_clearance_hot_m: float
    turb_tip_clearance_hot_m: float


@dataclass(frozen=True, slots=True)
class PipelineResult:
    final_state: DesignState
    gate_report: GateReport
    iterations: Tuple[MDAIterationRecord, ...]
    converged: bool
    final_residual_rel: float
    elapsed_s: float
    stage_timings_s: Mapping[str, float]
    process_rss_mb: float
    process_ram_pct: float
    host_ram_pct: float
    golden_regression: Optional[GoldenRegressionResult] = None


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _clamp_to_spec(graph: MasterGraph, name: str, val: float) -> float:
    spec = graph.parameters[name]
    if spec.valid_range is None:
        return val
    return _clamp(val, spec.valid_range[0], spec.valid_range[1])


_MDA_COUPLED_AND_ALGEBRAIC_KEYS = frozenset(
    {
        "mdot_air_kg_s",
        "eta_c_is",
        "eta_t_is",
        "combustor_dp_frac",
        "N_des_rpm",
        "A4_ngv_throat_m2",
        "tip_clearance_hot_m",
        "turb_tip_clearance_hot_m",
        "secondary_air_bleed_frac",
        "nozzle_eff",
    }
)


def _is_je180_baseline_config(vals: Mapping[str, Any], graph: MasterGraph) -> bool:
    """Return True iff every independent physical input/design_var/constant in Subsystems 01..07 matches JE-180 golden."""
    for pname, spec in graph.parameters.items():
        if spec.owner_subsystem == "08_software_arch_llm_mdo":
            continue
        if pname in VERIFICATION_EVIDENCE_EXCLUSION_KEYS or pname in _MDA_COUPLED_AND_ALGEBRAIC_KEYS:
            continue
        if spec.kind not in ("input", "design_var", "constant"):
            continue
        cur = vals.get(pname)
        gold = spec.je180_golden_value
        if isinstance(gold, bool) or isinstance(cur, bool):
            if bool(cur) != bool(gold):
                return False
        elif isinstance(gold, (int, float)) and isinstance(cur, (int, float)):
            tol = 1e-6 * max(1.0, abs(float(gold)))
            if abs(float(cur) - float(gold)) > tol:
                return False
        elif cur != gold:
            return False
    return True


# ---------------------------------------------------------------------------
# Tier 1A: Exact Float64 0D Real-Gas Cycle Solver (delegated to cycle_thermo_cht.py)
# ---------------------------------------------------------------------------
# `_size_cycle_for_target_thrust` and `_solve_off_design_point_fast` are imported from
# `turbojet_studio.solvers.cycle_thermo_cht` (EQ-01-01..EQ-01-19).


# ---------------------------------------------------------------------------
# Tier 1C: 1D Annular Combustor Solver Adapter (EQ-03-01..EQ-03-16)
# ---------------------------------------------------------------------------
def _solve_combustor_1d(
    vals: Mapping[str, Any],
    cyc: Mapping[str, Any],
    comp_res: Optional[Mapping[str, Any]] = None,
    *,
    dP_diff_dump_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Invoke verified Subsystem 03 solver `size_annular_combustor_1d` with live coupled inputs."""
    L_pz = float(vals["L_pz_m"])
    L_sz = float(vals["L_sz_m"])
    L_dz = float(vals["L_dz_m"])

    m4_live = (
        float(comp_res["aerodynamics"]["M4_diff_exit"])
        if comp_res is not None
        else float(vals["M4_diff_exit"])
    )
    n_rpm_live = (
        float(comp_res["aerodynamics"]["N_rpm"])
        if comp_res is not None
        else float(vals["N_des_rpm"])
    )
    slinger_d0 = vals.get("slinger_orifice_dia_m")
    return size_annular_combustor_1d(
        mdot_air_kg_s=float(cyc["mdot_air_kg_s"]),
        secondary_air_bleed_frac=float(vals["secondary_air_bleed_frac"]),
        Tt3_K=float(cyc["Tt3_K"]),
        Pt3_Pa=float(cyc["Pt3_Pa"]),
        Tt4_K=float(cyc["Tt4_K"]),
        mdot_fuel_comb_kg_s=float(cyc["mdot_fuel_comb_kg_s"]),
        far_combustor=float(cyc["far_combustor"]),
        fuel_lhv_J_kg=float(vals["fuel_lhv_J_kg"]),
        eta_b=float(vals["eta_b"]),
        combustor_heat_loss_frac=float(vals["combustor_heat_loss_frac"]),
        fuel_type=str(vals["fuel_type"]),
        fuel_smoke_point_mm=float(vals["fuel_smoke_point_mm"]),
        fuel_kin_viscosity_m2_s=float(vals["fuel_kin_viscosity_m2_s"]),
        D_case_in_m=float(vals["D_case_in_m"]),
        D_shaft_tunnel_m=float(vals["D_shaft_tunnel_m"]),
        D_liner_in_m=float(vals["D_liner_in_m"]),
        D_liner_out_m=float(vals["D_liner_out_m"]),
        L_pz_m=L_pz,
        L_sz_m=L_sz,
        L_dz_m=L_dz,
        dP_liner_frac=float(vals["dP_liner_frac"]),
        M4_diff_exit=m4_live,
        comp_diffuser_type=str(vals["comp_diffuser_type"]),
        combustor_air_entry_type=str(vals["combustor_air_entry_type"]),
        fuel_injection_type=str(vals["fuel_injection_type"]),
        liner_cooling_type=str(vals["liner_cooling_type"]),
        am_backside_fin_height_m=float(vals["am_backside_fin_height_m"]),
        air_split_snout_swirler_pct=float(vals["air_split_snout_swirler_pct"]),
        air_split_dome_cooling_pct=float(vals["air_split_dome_cooling_pct"]),
        air_split_primary_jets_pct=float(vals["air_split_primary_jets_pct"]),
        air_split_secondary_jets_pct=float(vals["air_split_secondary_jets_pct"]),
        air_split_dilution_jets_pct=float(vals["air_split_dilution_jets_pct"]),
        air_split_outer_film_pct=float(vals["air_split_outer_film_pct"]),
        air_split_inner_film_pct=float(vals["air_split_inner_film_pct"]),
        Cd_liner_hole=float(vals["Cd_liner_hole"]),
        n_injectors=int(round(float(vals["n_injectors"]))),
        vaporizer_tube_id_m=float(vals["vaporizer_tube_id_m"]),
        swirler_hub_outer_ratio=float(vals["swirler_hub_outer_ratio"]),
        swirler_angle_deg=float(vals["swirler_angle_deg"]),
        N_des_rpm=n_rpm_live,
        slinger_orifice_dia_m=(None if slinger_d0 is None else float(slinger_d0)),
        dP_diff_dump_override=dP_diff_dump_override,
        liner_wall_thickness_m=float(vals["liner_wall_thickness_m"]),
    )


def _turbine_alloy_props(turb_mat: str) -> Tuple[float, float, float, float, float, float, float, float]:
    """Return `(rho, E_disk, E_bld, uts_disk, ys_disk, uts_bld, se_bld, cte)` for turbine superalloy."""
    return turbine_alloy_properties(turb_mat)


def _compute_turbine_specific_speed_ts(
    cyc: Mapping[str, Any], N_rpm: float, M5_abs: float, fuel_type: str = "Jet-A"
) -> float:
    """Compute dimensionless total-to-static turbine specific speed Ns_turb_ts (EQ-04-01)."""
    ns_ts, _, _ = compute_turbine_specific_speed_ts(
        Tt4_K=float(cyc["Tt4_K"]),
        Pt4_Pa=float(cyc["Pt4_Pa"]),
        Tt5_K=float(cyc["Tt5_K"]),
        Pt5_Pa=float(cyc["Pt5_Pa"]),
        mdot_t_kg_s=float(cyc["mdot_t"]),
        far_combustor=float(cyc["far_combustor"]),
        N_rpm=N_rpm,
        M5_abs=M5_abs,
        fuel_type=fuel_type,
    )
    return float(ns_ts)


# ---------------------------------------------------------------------------
# Tier 2: 1D Disk FEM + Cold-to-Hot Clearance + Timoshenko/Gyroscopic Rotordynamics (05)
# ---------------------------------------------------------------------------
def _solve_structural_rotordynamics(
    vals: Mapping[str, Any],
    cyc: Mapping[str, Any],
    comp_res: Mapping[str, Any],
    turb_res: Mapping[str, Any],
    corner_points: Optional[List[Dict[str, float]]] = None,
    network_options=None,
) -> Dict[str, Any]:
    """Delegate Subsystem 05 (EQ-05-01..EQ-05-18) cleanly to `structural_rotordyn_1d.py`."""
    N_rpm = float(comp_res["aerodynamics"]["N_rpm"])
    D2_m = float(comp_res["geometry"]["D2_mm"]) / 1000.0
    D1h_m = float(comp_res["geometry"]["D1h_mm"]) / 1000.0
    D1t_m = float(comp_res["geometry"]["D1t_mm"]) / 1000.0
    b2_m = float(comp_res["geometry"]["b2_mm"]) / 1000.0
    U2_m_s = float(comp_res["aerodynamics"]["U2_m_s"])
    ax_len_imp_m = float(comp_res["geometry"]["axial_length_impeller_mm"]) / 1000.0

    tflat = turb_res["flat_si"]
    turb_arch = str(vals["turbine_arch_type"])
    if turb_arch == "axial_1stage":
        D5_hub_m = float(turb_res["geometry"]["D5_hub_mm"]) / 1000.0
        D5_tip_m = float(turb_res["geometry"]["D5_tip_mm"]) / 1000.0
        h5_m = float(turb_res["geometry"]["blade_height_h5_mm"]) / 1000.0
    else:
        # Radial/mixed wheel: disk rim sits near 0.72*D4_tip while clearance is at exducer tip/height
        D5_tip_m = float(turb_res["geometry"]["D5_exducer_tip_mm"]) / 1000.0
        h5_m = max(0.0035, float(turb_res["geometry"]["h_r2_exducer_mm"]) / 1000.0)
        D4_tip_m = float(turb_res["geometry"]["D4_tip_mm"]) / 1000.0
        D5_hub_m = max(0.024, 0.72 * D4_tip_m)

    air = None
    if network_options is not None:
        live = {**vals, **cyc, **tflat, "N_des_rpm": N_rpm, "D5_turb_hub_m": D5_hub_m}
        air = _solve_air(live, network_options)
        if not air.converged:
            raise RuntimeError(f"secondary_air_network residual {air.mass_balance_residual_kg_s:.3g} kg/s")
        bleed = air.bleed_kg_s/cyc["mdot_air_kg_s"]
        if not 0 <= bleed <= .06:
            raise ValueError(f"secondary_air_bleed_frac outside graph domain: {bleed}")
    res = solve_structural_rotordynamics_1d(
        F_sls_target_N=float(vals["F_sls_target_N"]),
        OD_max_m=float(vals["OD_max_m"]),
        alt_m=float(vals["alt_m"]),
        P0_Pa=float(cyc["P0_Pa"]),
        Tt2_K=float(cyc["Tt2_K"]),
        Pt2_Pa=float(cyc["Pt2_Pa"]),
        Tt3_K=float(cyc["Tt3_K"]),
        Pt3_Pa=float(cyc["Pt3_Pa"]),
        Tt4_K=float(cyc["Tt4_K"]),
        Pt4_Pa=float(cyc["Pt4_Pa"]),
        Tt5_K=float(cyc["Tt5_K"]),
        Pt5_Pa=float(cyc["Pt5_Pa"]),
        W_c_W=float(cyc["W_c_W"]),
        W_t_W=float(cyc["W_t_W"]),
        P_elec_W=float(vals["P_elec_W"]),
        mdot_air_kg_s=float(cyc["mdot_air_kg_s"]),
        mdot_turb_kg_s=float(cyc["mdot_t"]),
        mdot_fuel_comb_kg_s=float(cyc["mdot_fuel_comb_kg_s"]),
        N_des_rpm=N_rpm,
        N_idle_pct=float(vals["N_idle_pct"]),
        N_overspeed_qual_pct=float(vals["N_overspeed_qual_pct"]),
        D1h_imp_m=D1h_m,
        D1t_imp_m=D1t_m,
        D2_imp_m=D2_m,
        b2_imp_m=b2_m,
        U2_tip_m_s=U2_m_s,
        Z_imp_main=int(round(float(vals["Z_imp_main"]))),
        Z_imp_splitter=int(round(float(vals["Z_imp_splitter"]))),
        Z_diff_vanes=int(round(float(vals["Z_diff_vanes"]))),
        axial_length_imp_m=ax_len_imp_m,
        comp_impeller_material=str(vals["comp_impeller_material"]),
        D5_turb_hub_m=D5_hub_m,
        D5_turb_tip_m=D5_tip_m,
        h5_rotor_m=h5_m,
        sigma_blade_root_MPa=float(tflat["sigma_blade_root_MPa"]),
        T_rotor_metal_nom_K=float(tflat["T_rotor_metal_nom_K"]),
        T_rotor_metal_max_K=float(tflat["T_rotor_metal_max_K"]),
        turb_wheel_mass_kg=float(tflat["turb_wheel_mass_kg"]),
        turb_wheel_Ip_kg_m2=float(tflat["turb_wheel_Ip_kg_m2"]),
        Z_ngv_vanes=int(round(float(vals["Z_ngv_vanes"]))),
        Z_rotor_blades=int(round(float(vals["Z_rotor_blades"]))),
        n_exhaust_struts=int(round(float(vals["n_exhaust_struts"]))),
        turbine_rotor_material=str(vals["turbine_rotor_material"]),
        turbine_disk_hub_type=str(vals["turbine_disk_hub_type"]),
        turbine_arch_type=turb_arch,
        turb_disk_bore_radius_m=float(vals["turb_disk_bore_radius_m"]),
        disk_burst_muf_factor=float(vals["disk_burst_muf_factor"]),
        goodman_kt_fillet=float(vals["goodman_kt_fillet"]),
        goodman_kt_fod=float(vals["goodman_kt_fod"]),
        comp_cone_angle_deg=float(vals["cone_angle_deg"]),
        comp_tip_cl_cold_inducer_m=float(vals["comp_tip_cl_cold_inducer_m"]),
        comp_tip_cl_cold_exit_m=float(vals["comp_tip_cl_cold_exit_m"]),
        turb_tip_cl_cold_radial_m=float(vals["turb_tip_cl_cold_radial_m"]),
        zero_rub_min_clearance_m=float(vals["zero_rub_min_clearance_m"]),
        D_shaft_tunnel_m=float(vals["D_shaft_tunnel_m"]),
        shaft_architecture=str(vals["shaft_architecture"]),
        shaft_material=str(vals["shaft_material"]),
        shaft_bearing_span_m=float(vals["shaft_bearing_span_m"]),
        shaft_hollow_od_m=float(vals["shaft_hollow_od_m"]),
        shaft_hollow_id_m=float(vals["shaft_hollow_id_m"]),
        turb_overhang_m=float(vals["turb_overhang_m"]),
        mount_stiffness_radial_N_m=float(vals["mount_stiffness_radial_N_m"]),
        mount_damping_radial_Ns_m=float(vals["mount_damping_radial_Ns_m"]),
        iso1940_balance_grade=str(vals["iso1940_balance_grade"]),
        bearing_arch_type=str(vals["bearing_arch_type"]),
        bearing_lube_system=str(vals["bearing_lube_system"]),
        bearing_bore_d_m=float(vals["bearing_bore_d_m"]),
        bearing_outer_D_m=float(vals["bearing_outer_D_m"]),
        bearing_dynamic_C_N=float(vals["bearing_dynamic_C_N"]),
        bearing_preload_wave_spring_N=float(vals["bearing_preload_wave_spring_N"]),
        comp_balance_seal_radius_m=float(vals["comp_balance_seal_radius_m"]),
        turb_rim_seal_radius_m=float(vals["turb_rim_seal_radius_m"]),
        bleed_rear_bearing_frac=(float(vals["bleed_rear_bearing_frac"]) if air is None else
                                 air.bearing_flow_kg_s/cyc["mdot_air_kg_s"]),
        turb_rim_seal_purge_frac=float(vals["turb_rim_seal_purge_frac"]),
        bleed_comp_seal_leak_frac=float(vals["bleed_comp_seal_leak_frac"]),
        bearing_lube_fuel_frac=float(vals["bearing_lube_fuel_frac"]),
        stator_thermal_break_m=float(vals["stator_thermal_break_m"]),
        M1_axial=float(vals["M1_axial"]),
        M5_abs_exit=float(tflat.get("M5_abs_exit", vals["M5_abs_exit"])),
        corner_points=corner_points,
        cavity_pressures=air.cavity_pressures if air else None,
    )
    if air is not None:
        thermal = solve_thermal_network(live, air, res["P_bearing_loss_W"], res["G_shaft_W_K"])
        if not thermal.converged:
            raise RuntimeError("thermal_network energy residual")
        res.update(secondary_air_bleed_frac=bleed, secondary_air_summary=air.summary(),
                   thermal_summary=thermal.summary(), bearing_temp_front_K=thermal.temperatures_K["front"],
                   bearing_temp_rear_K=thermal.temperatures_K["rear"])
    # Harmonize legacy key names expected by MDA loop & Tier 3C GD&T
    res["tip_clearance_hot_m"] = float(res["comp_tip_cl_hot_100pct_m"])
    res["turb_tip_clearance_hot_m"] = float(res["turb_tip_cl_hot_100pct_m"])
    res["comp_cone_angle_deg"] = float(vals["cone_angle_deg"])
    res["imp_disk_yield_sf_min"] = float(res["imp_disk_yield_sf_min_raw"])
    res["turb_disk_yield_sf_cent"] = float(res["turb_disk_yield_sf_cent_raw"])
    res["turb_disk_yield_sf_thermo"] = float(res["turb_disk_yield_sf_thermo_raw"])
    res["bearing_L10_base_iso281_h"] = float(res["bearing_L10_base_iso281_h_raw"])
    return res


# ---------------------------------------------------------------------------
# Tier 3A: Exact Float64 Off-Design Envelope (delegated to cycle_thermo_cht.py)
# ---------------------------------------------------------------------------
def _solve_air(live, options):
    options = dict(options)
    seal = options.pop("seal", None)
    if seal:
        options.setdefault("teeth", seal.teeth)
        options.setdefault("hot_gap_m", seal.gap_factor*live["tip_clearance_hot_m"])
        options.setdefault("rim_gap_m", seal.rim_factor*live["turb_tip_clearance_hot_m"])
    return solve_secondary_air_network(live, **options)


def _solve_off_design_envelope(vals: Mapping[str, Any], cyc: Mapping[str, Any], *,
                               mission=None, maps=None, blank=False) -> Dict[str, Any]:
    """Run real-gas off-design matching on key flight envelope corners + low-RNI altitude point."""
    dT_isa = float(vals["delta_T_isa_K"])
    alt_des = float(vals["alt_m"])
    mach_des = float(vals["M0"])
    nozzle_eff_live = (
        float(vals["nozzle_velocity_coeff_Cv"]) ** 2
        if "nozzle_velocity_coeff_Cv" in vals
        else float(vals["nozzle_eff"])
    )
    if "combustor_dp_frac" in cyc:
        comb_dp_live = float(cyc["combustor_dp_frac"])
    elif "dP_liner_frac" in vals and "dP_diff_dump_frac" in vals:
        comb_dp_live = float(vals["dP_liner_frac"]) + float(vals["dP_diff_dump_frac"])
    else:
        comb_dp_live = float(vals["combustor_dp_frac"])

    dp_inputs = {
        "altitude_m": alt_des,
        "mach": mach_des,
        "ambient_T_K": float(cyc["T0_K"]),
        "ambient_P_Pa": float(cyc["P0_Pa"]),
        "inlet_pressure_recovery": float(vals["pi_inlet"]),
        "mdot_air_kg_s": float(cyc["mdot_air_kg_s"]),
        "compressor_pr": float(vals["PR_c"]),
        "compressor_eff": float(vals["eta_c_is"]),
        "combustor_eff": float(vals["eta_b"]),
        "combustor_dp_frac": comb_dp_live,
        "combustor_heat_loss_frac": float(vals["combustor_heat_loss_frac"]),
        "fuel_lhv_J_kg": float(vals["fuel_lhv_J_kg"]),
        "fuel_type": str(vals["fuel_type"]),
        "turbine_inlet_T_K": float(vals["Tt4_K"]),
        "fuel_flow_kg_s": None,
        "turbine_eff": float(vals["eta_t_is"]),
        "mechanical_eff": float(vals["eta_m"]),
        "shaft_power_offtake_W": float(vals["P_elec_W"]),
        "secondary_air_bleed_frac": float(vals["secondary_air_bleed_frac"]),
        "bleed_returned_to_nozzle": False,
        "bearing_lube_fuel_frac": 0.0,
        "nozzle_eff": nozzle_eff_live,
        "nozzle_thrust_coeff": 1.0,
        "nozzle_discharge_coeff": float(vals["nozzle_discharge_coeff"]),
        "tailpipe_pt_recovery": float(vals["tailpipe_pt_recovery"]),
        "cht_coupling_enabled": bool(vals["cht_coupling_enabled"]),
        "D2_imp_m": float(vals["D2_imp_m"]),
        "stator_thermal_break_m": float(vals["stator_thermal_break_m"]),
    }
    # EQ-01-14: Exact design corrected mass flow & theta_2_des (valid at any altitude, Mach, Hot/Cold day!)
    delta_2_des = float(cyc["Pt2_Pa"]) / P_STD
    theta_2_des = float(cyc["Tt2_K"]) / T_STD
    mdot_c_des = float(cyc["mdot_air_kg_s"]) * math.sqrt(theta_2_des) / max(1e-6, delta_2_des)
    dp_ref = {
        "inputs": dp_inputs,
        "turbine_pr": float(cyc["PR_t"]),
        "ngv_flow_capacity_SI": float(cyc["ngv_flow_capacity_SI"]),
        "nozzle_area_eff_m2": float(cyc["nozzle_area_eff_m2"]),
        "theta_2_des": theta_2_des,
    }

    maps = maps or MapRepository()
    cmap = maps.compressor or (AnalyticalCompressorMap if blank else GeneralCompressorMap)(
        mdot_c_des=mdot_c_des,
        pr_des=float(vals["PR_c"]),
        eta_c_des=float(vals["eta_c_is"]),
        rni_threshold=float(vals["rni_threshold"]),
        diffuser_type=str(vals["comp_diffuser_type"]),
        backsweep_deg=float(vals["backsweep_deg"]),
        tip_clearance_ratio_pct=float(vals["tip_clearance_ratio_pct"]),
    )

    tmap = maps.turbine
    if blank and tmap is None:
        tmap = AnalyticalTurbineMap(float(cyc["PR_t"]), float(vals["eta_t_is"]))
    Tt4_des = float(vals["Tt4_K"])
    Tt4_dash = max(Tt4_des, 1273.15)
    Tt4_os = max(Tt4_des + 100.0, 1320.0)
    pi_in = float(vals["pi_inlet"])
    pi_flt = min(pi_in, 0.98)
    eta_deg = max(0.55, float(vals["eta_c_is"]) - 0.04)

    # 8 strategic flight & corner points exercising design/SLS, degraded CP2, SL M0.8 dash, cruise, low-RNI alt, idle, 107%
    specs = [
        ("CP1_SLS_100pct", alt_des, mach_des, dT_isa, 1.00, Tt4_des, pi_in, None),
        ("CP2_SLS_Degraded", alt_des, mach_des, dT_isa, 1.00, Tt4_des, pi_in, eta_deg),
        ("CP4_SL_M08_Dash", 0.0, 0.8, max(0.0, dT_isa), 1.00, Tt4_dash, pi_flt, None),
        ("CP5_Cruise_6096m", 6096.0, 0.8, 0.0, 1.00, Tt4_des, pi_flt, None),
        ("CP6_HighAlt_9144m", 9144.0, 0.8, 0.0, 1.00, Tt4_des, pi_flt, None),
        ("CP6b_LowRNI_11km", 11000.0, 0.6, 0.0, 1.00, Tt4_des, pi_flt, None),
        ("CP7_SLS_Idle_50pct", 0.0, 0.0, 0.0, 0.50, Tt4_des, pi_in, None),
        ("CP8_SLS_107pct", 0.0, 0.0, 0.0, 1.07, Tt4_os, pi_in, None),
    ]

    if blank:
        specs.insert(2, ("CP3_SL_M04_Subsonic_Dip", 0., 0.4, 0., 1., Tt4_des, pi_flt, None))
    checks = {}
    mission_results = {}
    if mission is not None:
        for point in mission.verification_points:
            key = "mission:" + point.point_id
            checks[key] = point
            specs.append((key, point.altitude_m, point.mach, point.delta_isa_K, 1., Tt4_des,
                          pi_flt if point.mach else pi_in, None))
    results: Dict[str, Dict[str, Any]] = {}
    env_list: List[Dict[str, Any]] = []
    converged_cnt = 0
    max_res = 0.0
    min_sm = float("inf")
    max_Tt3 = float(cyc["Tt3_K"])

    for key, alt, mach, dt_k, n_frac, t4_lim, ir, eco in specs:
        try:
            pt = _solve_off_design_point_fast(
                altitude_m=alt, mach=mach, delta_T_isa_K=dt_k, N_mech_target_frac=n_frac,
                Tt4_max_K=t4_lim, inlet_rec=ir, cmap=cmap, tmap=tmap,
                dp_ref=dp_ref, eta_c_override=eco)
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            if key not in checks:
                raise
            # Isolate a failed mission solve so every remaining point is still evaluated.
            point = checks[key]
            row = dict(point.to_dict(), case=key, converged=False, out_of_domain=True,
                       residual_norm=None, net_thrust_N=None, SM_0D_pct=None, thrust_met=False,
                       rni_inlet=0., rni_penalty_applied=False, error=str(exc))
            mission_results[point.point_id] = row
            env_list.append(row)
            max_res = max(max_res, 1.)
            continue
        # Cooperatively yield Python GIL between off-design solves so Qt GUI main thread never starves
        time.sleep(0)
        results[key] = pt
        if pt["converged"]:
            converged_cnt += 1
        max_res = max(max_res, float(pt["residual_norm"]))
        min_sm = min(min_sm, float(pt["SM_0D_pct"]))
        max_Tt3 = max(max_Tt3, float(pt["Tt3_C"]) + 273.15)
        env_list.append(
            {
                "case": key,
                **{k: pt[k] for k in ("Nc", "beta", "mdot_c", "PR_c", "Nt_corr", "PR_t", "eta_t",
                                       "flow_factor", "compressor_ood", "turbine_ood", "solver_converged",
                                       "rni_exact")},
                "net_thrust_N": pt["net_thrust_N"],
                "out_of_domain": pt["out_of_domain"],
                "altitude_m": alt,
                "mach": mach,
                "rni_inlet": float(pt["inlet_RNI"]),
                "rni_penalty_applied": bool(pt["rni_penalty_applied"]),
                "SM_0D_pct": float(pt["SM_0D_pct"]),
                "residual_norm": float(pt["residual_norm"]),
                "converged": bool(pt["converged"]),
            }
        )

        if key in checks:
            point = checks[key]
            required = point.required_thrust_N
            env_list[-1].update(point.to_dict(), thrust_met=bool(pt["converged"] and
                                (required is None or pt["net_thrust_N"] >= required)))
            mission_results[point.point_id] = env_list[-1]

    return {
        "mission_points_results": mission_results,
        "map_hashes": {k: model.map_sha256 for k,model in (("compressor",cmap),("turbine",tmap))
                       if hasattr(model, "map_sha256")},
        "cp1": results["CP1_SLS_100pct"],
        "cp2": results["CP2_SLS_Degraded"],
        "cp4": results["CP4_SL_M08_Dash"],
        "cp6": results["CP6_HighAlt_9144m"],
        "cp7": results["CP7_SLS_Idle_50pct"],
        "cp8": results["CP8_SLS_107pct"],
        "envelope": env_list,
        "converged_points": converged_cnt,
        "total_points": len(specs),
        "max_residual_norm": max_res,
        "SM_0D_design_pct": float(results["CP1_SLS_100pct"]["SM_0D_pct"]),
        "SM_flow_stellenbosch_pct": float(results["CP1_SLS_100pct"]["SM_flow_stellenbosch_pct"]),
        "CM_flow_pct": float(results["CP1_SLS_100pct"]["CM_flow_pct"]),
        "SM_0D_envelope_min_pct": min_sm,
        "corner_max_Tt3_K": max_Tt3,
        "far_combustor_idle": float(results["CP7_SLS_Idle_50pct"]["far_combustor"]),
        "cp2_degraded_thrust_N": float(results["CP2_SLS_Degraded"]["net_thrust_N"]),
        "cp2_converged": bool(results["CP2_SLS_Degraded"]["converged"]),
        "cp2_eta_c": round(eta_deg, 6),
    }


# ---------------------------------------------------------------------------
# Tier 3B: Inlet/Nozzle/Control & Nonlinear Single-Shaft FADEC ODE (Subsystem 06)
# ---------------------------------------------------------------------------
def _solve_inlet_nozzle_control(
    vals: Mapping[str, Any],
    cyc: Mapping[str, Any],
    comb: Mapping[str, Any],
    struct: Mapping[str, Any],
    offdes: Mapping[str, Any],
    pi_inlet_override: Optional[float] = None,
) -> Dict[str, Any]:
    # Live Subsystem 03 off-design combustor loading (EQ-03-09), LBO/Damkohler (EQ-03-10) & injector turndown (EQ-03-12)
    far_idle = float(offdes["far_combustor_idle"])
    far_st = fuel_stoich_far(str(vals["fuel_type"]))
    f_pz = float(comb["f_pz"])
    phi_pz_idle = (far_idle / far_st) / max(1e-6, f_pz)

    bleed_f = float(vals["secondary_air_bleed_frac"])
    cp4 = offdes["cp4"]
    cp6 = offdes["cp6"]
    cp7 = offdes["cp7"]
    theta_cp6 = combustor_theta_loading_index(
        Pt3_Pa=float(cp6["Pt3_Pa"]),
        Tt3_K=float(cp6["Tt3_K"]),
        A_ref_m2=float(comb["A_ref_m2"]),
        H_L_m=float(comb["H_L_m"]),
        mdot_comb_air_kg_s=max(1e-4, float(cp6["mdot_air_kg_s"]) * (1.0 - bleed_f)),
    )
    theta_cp7 = combustor_theta_loading_index(
        Pt3_Pa=float(cp7["Pt3_Pa"]),
        Tt3_K=float(cp7["Tt3_K"]),
        A_ref_m2=float(comb["A_ref_m2"]),
        H_L_m=float(comb["H_L_m"]),
        mdot_comb_air_kg_s=max(1e-4, float(cp7["mdot_air_kg_s"]) * (1.0 - bleed_f)),
    )
    dp_idle_live, dp_max_live = pressure_atomizer_turndown_dp(
        fuel_injection_type=str(vals["fuel_injection_type"]),
        mdot_fuel_des_kg_s=float(cyc["mdot_fuel_comb_kg_s"]),
        mdot_fuel_idle_kg_s=float(cp7["mdot_fuel_comb_kg_s"]),
        mdot_fuel_max_kg_s=float(cp4["mdot_fuel_comb_kg_s"]),
    )
    spray_smd_live = float(comb["spray_smd_um"])
    if str(vals["fuel_injection_type"]) in ("swirler_simplex", "swirler_dual_orifice"):
        rho3_des = float(cyc["Pt3_Pa"]) / max(1.0, R_AIR * float(cyc["Tt3_K"]))
        n_inj_live = max(1, int(round(float(vals["n_injectors"]))))
        m_des_live = max(1e-6, float(cyc["mdot_fuel_comb_kg_s"]))
        m_max_live = max(m_des_live, float(cp4["mdot_fuel_comb_kg_s"]))
        dp_des_live = max(dp_idle_live, dp_max_live * ((m_des_live / m_max_live) ** 2))
        spray_smd_live = simplex_spray_smd_um(
            fuel_type=str(vals["fuel_type"]),
            fuel_kin_viscosity_m2_s=float(vals["fuel_kin_viscosity_m2_s"]),
            mdot_f_inj_kg_s=m_des_live / n_inj_live,
            nozzle_dp_Pa=dp_des_live,
            rho_3=rho3_des,
        )
    lbo_res = combustor_lbo_damkohler_1d(
        Pt3_idle_Pa=float(cp7["Pt3_Pa"]),
        Tt3_idle_K=float(cp7["Tt3_K"]),
        mdot_comb_idle_kg_s=max(1e-4, float(cp7["mdot_air_kg_s"]) * (1.0 - bleed_f)),
        f_pz=f_pz,
        V_pz_m3=float(comb["V_pz_m3"]),
        phi_pz_idle=phi_pz_idle,
        spray_smd_um=spray_smd_live,
        fuel_injection_type=str(vals["fuel_injection_type"]),
    )

    # Delegate ALL Subsystem 06 equations (EQ-06-01..EQ-06-18) cleanly to inlet_nozzle_control_1d.py
    V0 = float(vals["M0"]) * math.sqrt(1.4 * R_AIR * max(150.0, float(cyc["T0_K"])))
    F_gross_live = float(cyc["F_net_N"]) + float(cyc["mdot_air_kg_s"]) * V0
    sub06 = solve_inlet_nozzle_control_1d(
        inlet_arch_type=str(vals["inlet_arch_type"]),
        M0=float(vals["M0"]),
        T0_K=float(cyc["T0_K"]),
        P0_Pa=float(cyc["P0_Pa"]),
        Tt2_K=float(cyc["Tt2_K"]),
        Pt2_Pa=float(cyc["Pt2_Pa"]),
        Tt3_K=float(cyc["Tt3_K"]),
        Pt3_Pa=float(cyc["Pt3_Pa"]),
        Tt4_K=float(cyc["Tt4_K"]),
        Tt5_K=float(cyc["Tt5_K"]),
        Pt5_Pa=float(cyc["Pt5_Pa"]),
        W_c_W=float(cyc["W_c_W"]),
        W_t_W=float(cyc["W_t_W"]),
        PR_c=float(vals["PR_c"]),
        PR_t=float(cyc["PR_t"]),
        P_elec_W=float(vals["P_elec_W"]),
        eta_m=float(vals["eta_m"]),
        mdot_air_kg_s=float(cyc["mdot_air_kg_s"]),
        mdot_turb_kg_s=float(cyc["mdot_t"]),
        mdot_fuel_comb_kg_s=float(cyc["mdot_fuel_comb_kg_s"]),
        V9_m_s=float(cyc["V9_m_s"]),
        A9_geom_m2=float(cyc["A9_geom_m2"]),
        F_gross_N=F_gross_live,
        SM_nasa_pct=float(offdes["SM_0D_design_pct"]),
        N_des_rpm=float(vals["N_des_rpm"]),
        J_rotor_kg_m2=float(struct["J_rotor_kg_m2"]),
        D1t_imp_m=float(vals["D1t_imp_m"]),
        D1h_imp_m=float(vals["D1h_imp_m"]),
        comp_impeller_material=str(vals["comp_impeller_material"]),
        secondary_air_bleed_frac=bleed_f,
        combustor_dp_frac=float(vals["combustor_dp_frac"]),
        eta_b=float(vals["eta_b"]),
        fuel_lhv_J_kg=float(vals["fuel_lhv_J_kg"]),
        far_combustor_idle=far_idle,
        phi_pz_idle=phi_pz_idle,
        alpha5_exit_swirl_deg=float(vals["alpha5_exit_swirl_deg"]),
        inlet_lip_contraction_ratio=float(vals["inlet_lip_contraction_ratio"]),
        s_duct_area_ratio_A2_A1=float(vals["s_duct_area_ratio_A2_A1"]),
        s_duct_length_to_d1_ratio=float(vals["s_duct_length_to_d1_ratio"]),
        s_duct_offset_to_d1_ratio=float(vals["s_duct_offset_to_d1_ratio"]),
        s_duct_vortex_generators_enabled=bool(vals["s_duct_vortex_generators_enabled"]),
        nozzle_arch_type=str(vals["nozzle_arch_type"]),
        nozzle_velocity_coeff_Cv=float(vals["nozzle_velocity_coeff_Cv"]),
        nozzle_discharge_coeff=float(vals["nozzle_discharge_coeff"]),
        nozzle_conv_half_angle_deg=float(vals["nozzle_conv_half_angle_deg"]),
        tailpipe_pt_recovery=float(vals["tailpipe_pt_recovery"]),
        ejector_lobe_count=int(round(float(vals["ejector_lobe_count"]))),
        fadec_loop_dt_ms=float(vals["fadec_loop_dt_ms"]),
        fuel_pump_tau_s=float(vals["fuel_pump_tau_s"]),
        fuel_pump_dead_time_s=float(vals["fuel_pump_dead_time_s"]),
        egt_thermocouple_tau_s=float(vals["egt_thermocouple_tau_s"]),
        egt_transient_limit_C=float(vals["egt_transient_limit_C"]),
        pmg_regen_brake_power_W=float(vals["pmg_regen_brake_power_W"]),
        N_idle_pct=float(vals["N_idle_pct"]),
        N_hard_fuel_cut_pct=float(vals["N_hard_fuel_cut_pct"]),
        fail_operational_enabled=bool(vals["fail_operational_enabled"]),
        fail_op_rate_limit_onset_pct=float(vals["fail_op_rate_limit_onset_pct"]),
        fail_op_ramp_96_to_100_s=float(vals["fail_op_ramp_96_to_100_s"]),
        starter_bldc_peak_power_W=float(vals["starter_bldc_peak_power_W"]),
        starter_max_torque_Nm=float(vals["starter_max_torque_Nm"]),
        start_lightoff_N_pct=float(vals["start_lightoff_N_pct"]),
        start_starter_cutoff_N_pct=float(vals["start_starter_cutoff_N_pct"]),
        start_arch_type=str(vals["start_arch_type"]),
        ignition_system_type=str(vals["ignition_system_type"]),
        fuel_injection_type=str(vals["fuel_injection_type"]),
        windmill_altitude_max_m=float(vals["windmill_altitude_max_m"]),
        phi_lbo_pred=float(lbo_res["phi_lbo_pred"]),
        cp7_idle=cp7,
        pi_inlet_user_override=pi_inlet_override,
    )

    out: Dict[str, Any] = {
        # Live Sub03 off-design combustor outputs
        "phi_pz_idle": phi_pz_idle,
        "theta_loading_index_cp6": theta_cp6,
        "theta_loading_index_cp7": theta_cp7,
        "phi_lbo_pred": lbo_res["phi_lbo_pred"],
        "damkohler_pz_idle": lbo_res["damkohler_pz_idle"],
        "nozzle_dp_idle_Pa": dp_idle_live,
        "nozzle_dp_max_Pa": dp_max_live,
        "spray_smd_um": spray_smd_live,
        # Complete Subsystem 06 sync (EQ-06-01 .. EQ-06-18)
        "pi_inlet": sub06["pi_inlet"],
        "_pi_inlet_auto": sub06["pi_inlet_auto"],
        "inlet_throat_mach": sub06["inlet_throat_mach"],
        "inlet_dc60_index": sub06["inlet_dc60_index"],
        "inlet_kd2_index": sub06["inlet_kd2_index"],
        "inlet_sm_loss_distortion_pct": sub06["inlet_sm_loss_distortion_pct"],
        "sm_effective_installed_pct": sub06["sm_effective_installed_pct"],
        "inlet_thrust_loss_distortion_pct": sub06["inlet_thrust_loss_distortion_pct"],
        "inlet_egt_rise_distortion_pct": sub06["inlet_egt_rise_distortion_pct"],
        "nozzle_eff": sub06["nozzle_eff"],
        "nozzle_area_eff_m2": sub06["nozzle_area_eff_m2"],
        "nozzle_exit_diameter_m": sub06["nozzle_exit_diameter_m"],
        "NPR": sub06["NPR_tailpipe"],
        "nozzle_npr_crit": sub06["nozzle_npr_crit"],
        "nozzle_choked_sls": bool(sub06["nozzle_choked_sls"]),
        "nozzle_gross_thrust_coeff_Cfg": sub06["nozzle_gross_thrust_coeff_Cfg"],
        "nozzle_swirl_thrust_loss_pct": sub06["nozzle_swirl_thrust_loss_pct"],
        "ejector_thrust_aug_ratio": sub06["ejector_thrust_aug_ratio"],
        "inflight_thrustmeter_Cj": sub06["inflight_thrustmeter_Cj"],
        "inflight_thrustmeter_err_pct": sub06["inflight_thrustmeter_err_pct"],
        "fadec_loop_freq_Hz": sub06["fadec_loop_freq_Hz"],
        "rotor_mech_time_const_s": sub06["rotor_mech_time_const_s"],
        "block1_al_cap_pct": sub06["block1_al_cap_pct"],
        "t_snap_accel_75_100_s": sub06["t_snap_accel_75_100_s"],
        "t_slam_accel_50_100_s": sub06["t_slam_accel_50_100_s"],
        "t_snap_decel_100_50_s": sub06["t_snap_decel_100_50_s"],
        "accel_max_N_overshoot_pct": sub06["accel_max_N_overshoot_pct"],
        "sm_transient_min_pct": sub06["sm_transient_min_pct"],
        "far_decel_min_transient": sub06["far_decel_min_transient"],
        "phi_pz_decel_min_transient": sub06["phi_pz_decel_min_transient"],
        "egt_transient_max_C": sub06["egt_transient_max_C"],
        "Tt4_transient_max_K": sub06["Tt4_transient_max_K"],
        "mdot_f_max_accel_kg_s": sub06["mdot_f_max_accel_kg_s"],
        "mdot_f_min_decel_kg_s": sub06["mdot_f_min_decel_kg_s"],
        "fail_op_detect_time_ms": sub06["fail_op_detect_time_ms"],
        "fail_op_p3_t95_s": sub06["fail_op_p3_t95_s"],
        "fail_op_p3_overshoot_pct": sub06["fail_op_p3_overshoot_pct"],
        "fail_op_p3_final_N_pct": sub06["fail_op_p3_final_N_pct"],
        "fail_op_n_t95_s": sub06["fail_op_n_t95_s"],
        "fail_op_n_overshoot_pct": sub06["fail_op_n_overshoot_pct"],
        "fail_op_n_final_N_pct": sub06["fail_op_n_final_N_pct"],
        "t_ground_start_idle_s": sub06["t_ground_start_idle_s"],
        "start_egt_peak_C": sub06["start_egt_peak_C"],
        "windmill_M0_min": sub06["windmill_M0_min"],
        "windmill_M0_max": sub06["windmill_M0_max"],
        "windmill_lightoff_N_rpm": sub06["windmill_lightoff_N_rpm"],
        "windmill_preheat_T_comb_K": sub06["windmill_preheat_T_comb_K"],
        "digital_twin_model_rel_err_pct": sub06["digital_twin_model_rel_err_pct"],
        "digital_twin_kde_alarm_active": bool(sub06["digital_twin_kde_alarm_active"]),
    }
    return out


# ---------------------------------------------------------------------------
# Tier 3C: DfAM, AM-PCR, 5 GD&T Stack-Up Chains, LPBF VED, Dry Mass & Cost (Subsystem 07)
# ---------------------------------------------------------------------------
def _solve_dfam_gdt_mfg(
    vals: Mapping[str, Any],
    turb_res: Mapping[str, Any],
    struct: Mapping[str, Any],
    cyc: Mapping[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Delegate all Subsystem 07 equations (EQ-07-01..EQ-07-18) cleanly to dfam_gdt_mfg_1d.py."""
    return solve_dfam_gdt_mfg_1d(vals, turb_res, struct, cyc)


def _compute_mdo_utility(vals: Mapping[str, Any], hard_failed: int) -> float:
    """Feasibility-first MDO composite utility score (EQ-08-02)."""
    if hard_failed > 0:
        return 0.0
    u_tsfc = _clamp((0.20 - float(vals["tsfc_total_tank_kg_N_h"])) / 0.10, 0.0, 1.0)
    f_ref = max(20.0, float(vals["F_sls_target_N"]))
    tw_ratio = f_ref / max(0.5, float(vals["engine_dry_mass_total_kg"]) * 9.80665)
    u_mass = _clamp(tw_ratio / 8.0, 0.0, 1.0)
    u_part = _clamp((60.0 - float(vals["total_major_part_count"])) / 30.0, 0.0, 1.0)
    u_marg = _clamp(min(float(vals["SM_0D_pct"]) / 25.0, float(vals["imp_disk_burst_ratio_100pct"]) / 1.5), 0.0, 1.0)
    w_tsfc = float(vals["mdo_objective_weight_tsfc"])
    w_mass = float(vals["mdo_objective_weight_mass"])
    w_part = float(vals["mdo_objective_weight_part_count"])
    w_marg = float(vals["mdo_objective_weight_margin"])
    return _clamp(w_tsfc * u_tsfc + w_mass * u_mass + w_part * u_part + w_marg * u_marg, 0.0, 1.0)


class _SolveValues(UserDict):
    """Route scalar and bulk writes through one guard, including iterative updates."""

    def __init__(self, initial: Mapping[str, Any], protected: FrozenSet[str]):
        self.data = dict(initial)
        self.protected = protected
        self.written: set[str] = set()

    def __setitem__(self, key: str, value: Any) -> None:
        if key not in self.protected:
            self.data[key] = value
            self.written.add(key)


class FastMDAPipeline:
    """Coupled L1..L8 deterministic fast physics pipeline (< 2 s SLA)."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        gate_engine: Optional[ASTGateEngine] = None,
        golden_snapshot: Optional[JE180GoldenSnapshot] = None,
        audit_ledger: Optional[AuditLedger] = None,
        map_repository: Optional[MapRepository] = None,
        network_options: Optional[Mapping[str, float]] = None,
        catalog_repository=DEFAULT_CATALOG,
        calibration_model=None,
    ) -> None:
        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._golden_snapshot = golden_snapshot
        self._ledger = audit_ledger
        self._legacy_calibration = None
        self.map_repository = map_repository
        self.network_options = dict(network_options or {})
        self.catalog_repository = catalog_repository
        self.calibration_model = calibration_model

    def _solve_turbine_stage(
        self,
        vals: Mapping[str, Any],
        cyc: Mapping[str, Any],
        comb_res: Mapping[str, Any],
        N_rpm: float,
    ) -> Dict[str, Any]:
        """Run verified Subsystem 04 axial or radial/mixed-flow solver (EQ-04-01..EQ-04-16)."""
        turb_arch = str(vals["turbine_arch_type"])
        otdf = float(comb_res.get("pattern_factor_otdf", vals["pattern_factor_otdf"]))
        rtdf = float(comb_res.get("radial_profile_factor_rtdf", vals["radial_profile_factor_rtdf"]))
        if turb_arch == "axial_1stage":
            return size_axial_turbine_1d(
                mdot_t=float(cyc["mdot_t"]),
                far=float(cyc["far_combustor"]),
                T_t4=float(cyc["Tt4_K"]),
                P_t4=float(cyc["Pt4_Pa"]),
                T_t5=float(cyc["Tt5_K"]),
                P_t5=float(cyc["Pt5_Pa"]),
                T_t3=float(cyc["Tt3_K"]),
                W_t=float(cyc["W_t_W"]),
                eta_t_hot=float(vals["eta_t_is"]),
                N_rpm=N_rpm,
                D_mean=float(vals["D_turb_mean_m"]),
                M5_abs_target=float(vals["M5_abs_exit"]),
                alpha5_deg=float(vals["alpha5_exit_swirl_deg"]),
                Z_ngv=int(round(float(vals["Z_ngv_vanes"]))),
                Z_rotor=int(round(float(vals["Z_rotor_blades"]))),
                zweifel_ngv=float(vals["zweifel_ngv"]),
                zweifel_rotor=float(vals["zweifel_rotor"]),
                K_taper_blade=float(vals["K_taper_blade"]),
                turb_tip_clearance_hot_m=float(vals["turb_tip_clearance_hot_m"]),
                turb_surface_roughness_Ra_um=float(vals["turb_surface_roughness_Ra_um"]),
                blade_te_thickness_m=float(vals["blade_te_thickness_m"]),
                turbine_rotor_material=str(vals["turbine_rotor_material"]),
                pattern_factor_otdf=otdf,
                radial_profile_factor_rtdf=rtdf,
                Q_ht_turb_W=float(cyc.get("Q_ht_turb_W", 0.0)),
                fuel_type=str(vals["fuel_type"]),
                turb_disk_bore_radius_m=float(vals["turb_disk_bore_radius_m"]),
            )
        return size_radial_or_mixed_turbine_1d(
            turbine_arch_type=turb_arch,
            mdot_t=float(cyc["mdot_t"]),
            far=float(cyc["far_combustor"]),
            T_t4=float(cyc["Tt4_K"]),
            P_t4=float(cyc["Pt4_Pa"]),
            T_t5=float(cyc["Tt5_K"]),
            P_t5=float(cyc["Pt5_Pa"]),
            T_t3=float(cyc["Tt3_K"]),
            W_t=float(cyc["W_t_W"]),
            eta_t_hot=float(vals["eta_t_is"]),
            N_rpm=N_rpm,
            Z_ngv=int(round(float(vals["Z_ngv_vanes"]))),
            Z_rotor=int(round(float(vals["Z_rotor_blades"]))),
            rad_U4_over_C0=vals.get("rad_U4_over_C0"),
            rad_D5_exducer_tip_over_D4=vals.get("rad_D5_exducer_tip_over_D4"),
            rad_D5_hub_over_tip=vals.get("rad_D5_hub_over_tip"),
            rad_alpha4_nozzle_deg=vals.get("rad_alpha4_nozzle_deg"),
            rad_backface_scallop_ratio=vals.get("rad_backface_scallop_ratio"),
            turb_tip_clearance_hot_m=float(vals["turb_tip_clearance_hot_m"]),
            blade_te_thickness_m=float(vals["blade_te_thickness_m"]),
            turbine_rotor_material=str(vals["turbine_rotor_material"]),
            pattern_factor_otdf=otdf,
            radial_profile_factor_rtdf=rtdf,
            Q_ht_turb_W=float(cyc.get("Q_ht_turb_W", 0.0)),
            fuel_type=str(vals["fuel_type"]),
        )

    def propose_geometry_seed(
        self, initial_state: DesignState, policy: Optional[SolvePolicy] = None,
    ) -> Dict[str, Any]:
        """Compute only permitted changes, reading back effective dimensions at each step."""
        effective = resolve_solve_policy(initial_state, policy)
        if not effective.allow_auto_sizing:
            return {}
        vals = _SolveValues(initial_state.values, effective.protected_keys)
        if initial_state.auxiliary_context.get("design_mode") == "blank_sheet":
            return PreliminarySizingEngine(self._graph, self.catalog_repository).propose(initial_state.values, effective)
        F_tgt = float(vals["F_sls_target_N"])
        PR_tgt = max(1.5, float(vals["PR_c"]))
        Tt4_tgt = max(750.0, float(vals["Tt4_K"]))
        f_scale = math.sqrt(F_tgt / 800.0)
        pr_work_ratio = ((PR_tgt ** 0.285714) - 1.0) / ((4.5 ** 0.285714) - 1.0)
        fsp_ratio = max(0.45, math.sqrt(Tt4_tgt / 1173.15) * (max(0.25, pr_work_ratio) ** 0.35))
        mdot_ratio = (F_tgt / 800.0) / fsp_ratio
        tt3_ratio = (1.0 + ((PR_tgt ** 0.285714) - 1.0) / 0.77) / (1.0 + ((4.5 ** 0.285714) - 1.0) / 0.77)
        rho3_ratio = (PR_tgt / 4.5) / max(0.50, tt3_ratio)
        s_inlet = math.sqrt(max(0.01, mdot_ratio))
        s_comb = math.sqrt(max(0.01, mdot_ratio / max(0.35, rho3_ratio)))
        # Micro-turbojets (<110 N) have finite minimum OD/D2 (bearing/shaft envelope) and
        # chemical-kinetic limited combustor length (L_liner >= 0.055 m, bounded by L/H <= 4.45).
        # Smoothly tapering comb_fac from 1.03 (<=50 N) to 0.88 (>=110 N) cures combustor
        # starvation across 35-70 N without oversizing D2 on low-PR 150 N foil-bearing engines.
        comb_fac = 0.88 + 0.15 * max(0.0, min(1.0, (110.0 - F_tgt) / 60.0))
        s_geo = max(0.275, min(1.54, max(s_inlet, comb_fac * s_comb)))
        is_non_axial = str(vals["turbine_arch_type"]) != "axial_1stage"
        if is_non_axial and F_tgt <= 450.0:
            # Smooth radial/mixed nozzle-ring casing allowance across 20..450 N (no 50 N or 250 N cliff)
            s_geo = max(s_geo, 0.290 * ((max(20.0, F_tgt) / 20.0) ** 0.30))
        s_liner_len = max(0.49 if is_non_axial else 0.46, max(s_comb, f_scale) ** 0.45)
        vals["OD_max_m"] = _clamp_to_spec(self._graph, "OD_max_m", 0.220 * s_geo)
        vals["D2_imp_m"] = _clamp_to_spec(self._graph, "D2_imp_m", 0.158 * s_geo)
        vals["D1h_imp_m"] = _clamp_to_spec(self._graph, "D1h_imp_m", 0.040 * s_geo)
        vals["diffuser_vane_length_LB_m"] = _clamp_to_spec(
            self._graph, "diffuser_vane_length_LB_m", 0.47 * float(vals["D2_imp_m"])
        )
        vals["D_case_in_m"] = _clamp_to_spec(self._graph, "D_case_in_m", 0.212 * s_geo)
        vals["D_shaft_tunnel_m"] = _clamp_to_spec(self._graph, "D_shaft_tunnel_m", 0.066 * s_geo)
        vals["D_liner_in_m"] = _clamp_to_spec(self._graph, "D_liner_in_m", max(0.022, 0.078 * s_geo))
        vals["D_liner_out_m"] = _clamp_to_spec(self._graph, "D_liner_out_m", 0.174 * s_geo)
        H_L_sc = 0.5 * (float(vals["D_liner_out_m"]) - float(vals["D_liner_in_m"]))
        L_liner_raw = min(4.42 * H_L_sc, 0.120 * s_liner_len)
        L_liner_scaled = _clamp_to_spec(self._graph, "L_liner_total_m", L_liner_raw)
        if "L_liner_total_m" in vals.protected:
            L_liner_scaled = float(vals["L_liner_total_m"])
        vals["L_pz_m"] = _clamp_to_spec(self._graph, "L_pz_m", 0.30 * L_liner_scaled)
        vals["L_sz_m"] = _clamp_to_spec(self._graph, "L_sz_m", 0.20 * L_liner_scaled)
        vals["L_dz_m"] = _clamp_to_spec(self._graph, "L_dz_m", L_liner_scaled - vals["L_pz_m"] - vals["L_sz_m"])
        vals["L_liner_total_m"] = vals["L_pz_m"] + vals["L_sz_m"] + vals["L_dz_m"]
        vals["D_turb_mean_m"] = _clamp_to_spec(self._graph, "D_turb_mean_m", 0.128 * s_geo)
        # Smith-chart flow-coefficient similarity: M5_abs scales with U_m/a_5 ~ sqrt(pr_work_ratio)
        # keeping phi_t ~ 0.78..0.88 and alpha4 >= 44 deg across PR=1.6..5.5 (exact 0.6339 at PR=4.5)
        s_pr_u = math.sqrt(max(0.20, pr_work_ratio))
        vals["M5_abs_exit"] = _clamp_to_spec(
            self._graph, "M5_abs_exit", min(0.66, max(0.30, 0.6339 * s_pr_u))
        )
        vals["mdot_air_kg_s"] = _clamp_to_spec(self._graph, "mdot_air_kg_s", 1.348827 * mdot_ratio)
        # Scale PMG/ECU electrical offtake with thrust^1.2 (~18 W at 20 N, 1500 W at 800 N, 4500 W at 2000 N)
        vals["P_elec_W"] = _clamp_to_spec(self._graph, "P_elec_W", max(15.0, 1500.0 * ((F_tgt / 800.0) ** 1.2)))
        if is_non_axial and int(round(float(vals["Z_rotor_blades"]))) == 31:
            # Replace JE-180 axial default (31) with Rohlik/GEMJET radial (13) or mixed-flow (11) count
            z_rad_def = 11 if str(vals["turbine_arch_type"]) == "mixed_flow_1stage" else 13
            vals["Z_rotor_blades"] = int(_clamp_to_spec(self._graph, "Z_rotor_blades", z_rad_def))
        # Continuous injector, blade/vane, clearance, shaft/bearing & FADEC scaling across 20..2000 N
        # (reduces identically to JE-180 golden at F=800 N, PR=4.5, Tt4=1200 K)
        is_near_800 = (initial_state.auxiliary_context.get("design_mode") != "blank_sheet"
                       and abs(F_tgt - 800.0) <= 1.0 and abs(PR_tgt - 4.5) <= 0.05)
        if not is_near_800:
            vals["n_injectors"] = int(round(_clamp_to_spec(self._graph, "n_injectors", max(6, round(12 * s_geo)))))
            vals["comp_tip_cl_cold_exit_m"] = _clamp_to_spec(
                self._graph, "comp_tip_cl_cold_exit_m", max(0.00018, 0.00038 * s_geo)
            )
            vals["comp_tip_cl_cold_inducer_m"] = _clamp_to_spec(
                self._graph, "comp_tip_cl_cold_inducer_m", max(0.00018, 0.00036 * s_geo)
            )
            turb_cl_scale = (
                max(0.00030, (0.00060 if F_tgt < 250.0 else 0.00048) * s_geo)
                if is_non_axial
                else max(0.00022, (0.00044 if F_tgt < 250.0 else 0.00037) * s_geo)
            )
            vals["turb_tip_cl_cold_radial_m"] = _clamp_to_spec(
                self._graph, "turb_tip_cl_cold_radial_m", turb_cl_scale
            )
            zero_rub_sc = _clamp_to_spec(
                self._graph, "zero_rub_min_clearance_m", max(0.000055, min(0.00015, 0.00012 * s_geo))
            )
            vals["zero_rub_min_clearance_m"] = zero_rub_sc
            vals["imp_tip_runout_max_m"] = _clamp_to_spec(
                self._graph, "imp_tip_runout_max_m", max(5.0e-6, min(2.5e-5, 0.000010 * s_geo))
            )
            # Subsystem 07 precision grinding tolerances & tie-bolt cold preload similarity across 20..2,000 N
            s_tol = min(1.0, max(0.45, s_geo))
            vals["gdt_impeller_shroud_profile_tol_m"] = _clamp_to_spec(
                self._graph, "gdt_impeller_shroud_profile_tol_m", 3.0e-5 * s_tol
            )
            vals["gdt_bearing_bore_coaxiality_m"] = _clamp_to_spec(
                self._graph, "gdt_bearing_bore_coaxiality_m", 1.5e-5 * s_tol
            )
            vals["gdt_pilot_spigot_coaxiality_m"] = _clamp_to_spec(
                self._graph, "gdt_pilot_spigot_coaxiality_m", 1.8e-5 * s_tol
            )
            vals["gdt_shaft_journal_tir_m"] = _clamp_to_spec(
                self._graph, "gdt_shaft_journal_tir_m", 1.0e-5 * s_tol
            )
            vals["gdt_c5_tiebolt_preload_cold_N"] = _clamp_to_spec(
                self._graph, "gdt_c5_tiebolt_preload_cold_N", max(2500.0, 43100.0 * (s_geo ** 2))
            )
            # Subsystem 05 shaft, bearing, seal & mount physical similarity scaling
            # Keep shaft OD <= D_shaft_tunnel_m - 6.4 mm so shaft-tunnel radial gap >= 3.2 mm (GATE-05-06)
            # without expanding D_shaft_tunnel_m into the micro-engine inner combustor annulus!
            # Compact micro-engine bearing span (<=40 N) keeps 1st bending > 20% above 107% overspeed.
            span_fac = 0.192 if F_tgt <= 40.0 else 0.222
            vals["shaft_bearing_span_m"] = _clamp_to_spec(self._graph, "shaft_bearing_span_m", span_fac * s_geo)
            max_sh_od_for_tunnel = max(0.010, float(vals["D_shaft_tunnel_m"]) - 0.0064)
            sh_od_sc = _clamp_to_spec(
                self._graph, "shaft_hollow_od_m", max(0.010, min(max_sh_od_for_tunnel, 0.048 * s_geo))
            )
            vals["shaft_hollow_od_m"] = sh_od_sc
            if str(vals["shaft_architecture"]) == "solid_shaft_small_micro":
                vals["shaft_hollow_id_m"] = 0.0
            else:
                t_wall_sc = max(0.0022, 0.0040 * s_geo)
                vals["shaft_hollow_id_m"] = _clamp_to_spec(
                    self._graph, "shaft_hollow_id_m", max(0.0, float(vals["shaft_hollow_od_m"]) - 2.0 * t_wall_sc)
                )
            vals["turb_overhang_m"] = _clamp_to_spec(self._graph, "turb_overhang_m", max(0.008, 0.028 * s_geo))
            d_brg_sc = _clamp_to_spec(self._graph, "bearing_bore_d_m", max(0.006, 0.020 * s_geo))
            vals["bearing_bore_d_m"] = d_brg_sc
            d_brg_sc = float(vals["bearing_bore_d_m"])
            D_brg_sc = _clamp_to_spec(self._graph, "bearing_outer_D_m", max(d_brg_sc + 0.009, 0.042 * s_geo))
            vals["bearing_outer_D_m"] = D_brg_sc
            C_dyn_sc = _clamp_to_spec(self._graph, "bearing_dynamic_C_N", max(900.0, 10400.0 * (s_geo ** 2)))
            vals["bearing_dynamic_C_N"] = C_dyn_sc
            C_dyn_sc = float(vals["bearing_dynamic_C_N"])
            preload_sc = max(15.0, min(0.045 * C_dyn_sc, 0.012 * C_dyn_sc))
            vals["bearing_preload_wave_spring_N"] = _clamp_to_spec(
                self._graph, "bearing_preload_wave_spring_N", preload_sc
            )
            # At low PR_c (< 3.5), SL M=0.8 ram pressure Pt2 = 151.4 kPa is >50% of Pt3, reducing
            # compressor forward pressure load relative to turbine aft load; tightening the compressor
            # balance seal radius slightly keeps net axial thrust strictly positive across SLS, CP4, CP7, CP8.
            seal_pr_fac = min(1.0, (PR_tgt / 3.5) ** 0.35)
            r_seal_c_sc = max(0.006, 0.5 * d_brg_sc + 0.002, 0.036 * s_geo * seal_pr_fac)
            vals["comp_balance_seal_radius_m"] = _clamp_to_spec(
                self._graph, "comp_balance_seal_radius_m", r_seal_c_sc
            )
            vals["turb_rim_seal_radius_m"] = _clamp_to_spec(
                self._graph, "turb_rim_seal_radius_m", max(0.008, 0.040 * s_geo)
            )
            # Dimensionless rigid-mode similarity: K_mount ~ m*omega^2 ~ s_geo * pr_work_ratio,
            # C_mount ~ m*omega ~ s_geo^2 * sqrt(pr_work_ratio) keeps f_rigid/N_des & log_dec invariant across (F, PR)!
            k_pr_fac = max(0.35, pr_work_ratio)
            vals["mount_stiffness_radial_N_m"] = _clamp_to_spec(
                self._graph, "mount_stiffness_radial_N_m", 8.0e6 * s_geo * k_pr_fac
            )
            vals["mount_damping_radial_Ns_m"] = _clamp_to_spec(
                self._graph, "mount_damping_radial_Ns_m", 450.0 * (s_geo ** 2) * math.sqrt(k_pr_fac)
            )
            # Subsystem 06 FADEC loop rate, PMG regen braking, coaxial starter & EGT ceiling similarity
            vals["fadec_loop_dt_ms"] = _clamp_to_spec(
                self._graph, "fadec_loop_dt_ms", max(1.0, min(5.0, 5.0 * s_geo))
            )
            vals["pmg_regen_brake_power_W"] = _clamp_to_spec(
                self._graph, "pmg_regen_brake_power_W", max(50.0, 3500.0 * ((F_tgt / 800.0) ** 1.15))
            )
            vals["starter_bldc_peak_power_W"] = _clamp_to_spec(
                self._graph, "starter_bldc_peak_power_W", max(80.0, 3600.0 * ((F_tgt / 800.0) ** 1.15))
            )
            vals["starter_max_torque_Nm"] = _clamp_to_spec(
                self._graph, "starter_max_torque_Nm", max(0.15, 3.8 * ((F_tgt / 800.0) ** 1.40))
            )
            # Scale transient EGT ceiling from Brayton Tt5 ~ Tt4 - dT_comp (+110 C transient margin)
            # so both low-PR (high Tt5/Tt4) and high-TIT engines carry physically consistent EGT limits.
            dT_comp_est = 288.15 * max(0.10, (PR_tgt ** 0.285714) - 1.0) / 0.77
            egt_des_est_C = (Tt4_tgt - dT_comp_est) - 273.15
            vals["egt_transient_limit_C"] = _clamp_to_spec(
                self._graph, "egt_transient_limit_C", max(865.0, egt_des_est_C + 110.0)
            )
            vals["fuel_pump_max_dp_Pa"] = _clamp_to_spec(
                self._graph, "fuel_pump_max_dp_Pa", max(600000.0, 600000.0 * ((PR_tgt / 4.5) ** 1.2))
            )
            if F_tgt < 600.0:
                z_ngv_sc = int(round(_clamp_to_spec(self._graph, "Z_ngv_vanes", max(11, round(23 * s_geo)))))
                if not is_non_axial:
                    z_rot_sc = int(round(_clamp_to_spec(self._graph, "Z_rotor_blades", max(17, round(31 * s_geo)))))
                    # Keep axial rotor coprime with NGV & not a multiple of 3/6 exhaust struts (#038)
                    n_st = max(1, int(round(float(vals["n_exhaust_struts"]))))
                    while (z_rot_sc % n_st == 0 or z_rot_sc % (2 * n_st) == 0) and z_rot_sc < 45:
                        z_rot_sc += 1
                    vals["Z_rotor_blades"] = int(_clamp_to_spec(self._graph, "Z_rotor_blades", z_rot_sc))
                z_rot_ref = int(round(float(vals["Z_rotor_blades"])))
                if z_ngv_sc % 2 == 0:
                    z_ngv_sc += 1
                while math.gcd(z_ngv_sc, max(1, z_rot_ref)) > 1 and z_ngv_sc < 29:
                    z_ngv_sc += 2
                vals["Z_ngv_vanes"] = int(_clamp_to_spec(self._graph, "Z_ngv_vanes", z_ngv_sc))
        # Exact EQ-03-11 vaporizer bore continuity similarity: d_vap ~ sqrt(mdot / (n_inj * Pt3 / sqrt(Tt3)))
        n_inj_sc = max(6, int(round(float(vals["n_injectors"]))))
        s_vap_flow = math.sqrt(
            max(0.01, mdot_ratio / max(0.25, (PR_tgt / 4.5) / math.sqrt(max(0.45, tt3_ratio))))
        )
        d_vap_base = 0.0070 if is_near_800 else 0.0076
        vals["vaporizer_tube_id_m"] = _clamp_to_spec(
            self._graph,
            "vaporizer_tube_id_m",
            max(0.00405, d_vap_base * s_vap_flow * math.sqrt(12.0 / n_inj_sc)),
        )

        return {name: vals[name] for name in vals.written}

    def solve(
        self,
        initial_state: DesignState,
        *,
        auto_scale_geometry: bool = False,
        validate_ranges: bool = True,
        policy: Optional[SolvePolicy] = None,
    ) -> PipelineResult:
        """Run coupled L1..L8 MDA to fixed-point convergence and evaluate all 124 AST gates."""
        t_start = time.perf_counter()
        stage_timings: Dict[str, float] = {}

        blank = initial_state.auxiliary_context.get("design_mode") == "blank_sheet"
        context = initial_state.auxiliary_context
        if blank and self.calibration_model is None and (context.get("calibration_identity")
                or context.get("calibration_status") == "CALIBRATION_UNAVAILABLE"):
            raise ValueError("CALIBRATION_UNAVAILABLE: provide the session model or roll back explicitly")
        mission = MissionSpec.from_dict(context["mission_spec"]) if blank and context.get("mission_spec") else None
        maps = self.map_repository or MapRepository.from_dict(context.get("component_maps", {}))
        eff_policy = resolve_solve_policy(initial_state, policy)
        protected = eff_policy.protected_keys
        auto_scale_geometry = auto_scale_geometry and eff_policy.allow_auto_sizing
        geometry = self.propose_geometry_seed(initial_state, eff_policy) if auto_scale_geometry else {}
        vals = _SolveValues(initial_state.values, protected)
        vals.update(geometry)
        network_options = None
        if blank:
            parts, catalog_summary, seal = self.catalog_repository.resolve(vals,protected)
            if eff_policy.allow_auto_sizing:
                vals.update(parts)
            else:
                parts = {}
            network_options = dict(self.network_options,seal=seal)
        vals.written.clear()  # Track subsequent MDA writes separately from geometry.

        # Track turbine architecture transitions cleanly across chained solves:
        # 1) Switching radial_inflow <-> mixed_flow clears prior auto-filled rad_* defaults while preserving user edits.
        # 2) Switching radial/mixed -> axial restores preserved axial M5_abs_exit unless caller explicitly edited it.
        cur_arch = str(vals["turbine_arch_type"])
        prev_arch = initial_state.auxiliary_context.get("last_turbine_arch_type")
        rad_design_keys = (
            "rad_U4_over_C0",
            "rad_D5_exducer_tip_over_D4",
            "rad_D5_hub_over_tip",
            "rad_alpha4_nozzle_deg",
            "rad_backface_scallop_ratio",
        )
        if prev_arch is not None and prev_arch != cur_arch:
            if cur_arch != "axial_1stage" and prev_arch != "axial_1stage":
                prev_auto_rad = initial_state.auxiliary_context.get("auto_filled_rad_params")
                if isinstance(prev_auto_rad, Mapping):
                    for rk in rad_design_keys:
                        if rk in prev_auto_rad and vals.get(rk) is not None:
                            if abs(float(vals[rk]) - float(prev_auto_rad[rk])) < 1e-6:
                                vals[rk] = None
            elif cur_arch == "axial_1stage" and not auto_scale_geometry:
                prev_rad_m5 = initial_state.auxiliary_context.get("computed_rad_M5_abs_exit")
                saved_ax_m5 = initial_state.auxiliary_context.get("preserved_axial_M5_abs_exit")
                if prev_rad_m5 is not None and saved_ax_m5 is not None:
                    if abs(float(vals["M5_abs_exit"]) - float(prev_rad_m5)) < 1e-6:
                        vals["M5_abs_exit"] = float(saved_ax_m5)
        rad_keys_originally_none = frozenset(rk for rk in rad_design_keys if vals.get(rk) is None)
        preserved_axial_m5 = (
            float(vals["M5_abs_exit"])
            if cur_arch == "axial_1stage"
            else float(initial_state.auxiliary_context.get("preserved_axial_M5_abs_exit", vals["M5_abs_exit"]))
        )

        # Reconcile L_liner_total_m vs (L_pz_m, L_sz_m, L_dz_m) preserving exact EQ-03-02 identity:
        # If caller edited L_liner_total_m directly while zone lengths stayed unchanged from previous solve/golden,
        # scale L_pz_m/L_sz_m/L_dz_m proportionally and sync back into vals!
        if not auto_scale_geometry:
            L_pz_cur = float(vals["L_pz_m"])
            L_sz_cur = float(vals["L_sz_m"])
            L_dz_cur = float(vals["L_dz_m"])
            L_sum_cur = L_pz_cur + L_sz_cur + L_dz_cur
            L_tot_cur = float(vals["L_liner_total_m"])
            prev_zones = initial_state.auxiliary_context.get("computed_L_zones")
            if isinstance(prev_zones, (list, tuple)) and len(prev_zones) == 3:
                ref_pz, ref_sz, ref_dz = float(prev_zones[0]), float(prev_zones[1]), float(prev_zones[2])
            elif blank:
                ref_pz, ref_sz, ref_dz = L_pz_cur, L_sz_cur, L_dz_cur
            else:
                ref_pz = float(self._graph.parameters["L_pz_m"].je180_golden_value)
                ref_sz = float(self._graph.parameters["L_sz_m"].je180_golden_value)
                ref_dz = float(self._graph.parameters["L_dz_m"].je180_golden_value)
            zones_unchanged = (
                abs(L_pz_cur - ref_pz) < 1e-9
                and abs(L_sz_cur - ref_sz) < 1e-9
                and abs(L_dz_cur - ref_dz) < 1e-9
            )
            if abs(L_tot_cur - L_sum_cur) > 1e-6 and zones_unchanged and L_sum_cur > 1e-6:
                scale_L = L_tot_cur / L_sum_cur
                vals["L_pz_m"] = L_pz_cur * scale_L
                vals["L_sz_m"] = L_sz_cur * scale_L
                vals["L_dz_m"] = L_tot_cur - vals["L_pz_m"] - vals["L_sz_m"]
                vals["L_liner_total_m"] = L_tot_cur
            else:
                vals["L_liner_total_m"] = L_sum_cur

        # Detect explicit caller override of dP_diff_dump_frac vs normal live EQ-03-04 Borda-Carnot + Rayleigh solve
        init_dp_dump = float(initial_state["dP_diff_dump_frac"])
        golden_dp_dump = 0.008 if blank else float(self._graph.parameters["dP_diff_dump_frac"].je180_golden_value)
        prev_calc_dp_dump = initial_state.auxiliary_context.get("computed_dP_diff_dump_frac")
        dp_dump_override: Optional[float] = None
        if abs(init_dp_dump - golden_dp_dump) > 1e-9 and (
            prev_calc_dp_dump is None or abs(init_dp_dump - float(prev_calc_dp_dump)) > 1e-9
        ):
            dp_dump_override = init_dp_dump

        # Detect explicit caller override of pi_inlet vs live EQ-06-01 architecture/Mach recovery (Loop L5).
        # Tracks architecture transitions so:
        #   - Explicit user pi_inlet override persists across unrelated edits (e.g. changing Tt4_K), AND
        #   - Switching inlet_arch_type (pitot <-> s_duct <-> flush <-> bellmouth) without editing pi_inlet
        #     cleanly clears any prior override and computes live Loop L5 recovery for the new duct!
        cur_inlet_arch = str(vals["inlet_arch_type"])
        prev_inlet_arch = initial_state.auxiliary_context.get("last_inlet_arch_type")
        init_pi_inlet = float(initial_state["pi_inlet"])
        golden_pi_inlet = 0.99 if blank else float(self._graph.parameters["pi_inlet"].je180_golden_value)
        prev_auto_pi = initial_state.auxiliary_context.get(
            "computed_pi_inlet_auto", initial_state.auxiliary_context.get("computed_pi_inlet")
        )
        prev_user_pi_ov = initial_state.auxiliary_context.get("user_pi_inlet_override")
        inlet_arch_changed = (prev_inlet_arch is not None) and (str(prev_inlet_arch) != cur_inlet_arch)

        pi_inlet_override: Optional[float] = None
        if inlet_arch_changed:
            # Only treat as explicit override if caller ALSO changed pi_inlet away from previous state value
            ref_pis = [golden_pi_inlet]
            if prev_auto_pi is not None:
                ref_pis.append(float(prev_auto_pi))
            if prev_user_pi_ov is not None:
                ref_pis.append(float(prev_user_pi_ov))
            if all(abs(init_pi_inlet - rp) > 1e-9 for rp in ref_pis):
                pi_inlet_override = init_pi_inlet
        elif prev_user_pi_ov is not None and abs(init_pi_inlet - float(prev_user_pi_ov)) <= 1e-9:
            pi_inlet_override = float(prev_user_pi_ov)
        elif prev_auto_pi is not None:
            if abs(init_pi_inlet - float(prev_auto_pi)) > 1e-9:
                pi_inlet_override = init_pi_inlet
        elif abs(init_pi_inlet - golden_pi_inlet) > 1e-9:
            pi_inlet_override = init_pi_inlet

        if "pi_inlet" in protected:
            pi_inlet_override = init_pi_inlet
        if "dP_diff_dump_frac" in protected:
            dp_dump_override = init_dp_dump
        pre_inlet = evaluate_inlet_aerodynamics_and_distortion(
            inlet_arch_type=cur_inlet_arch,
            M0=float(vals["M0"]),
            T0_K=float(vals["T0_K"]),
            P0_Pa=float(vals["P0_Pa"]),
            mdot_air_kg_s=float(vals["mdot_air_kg_s"]),
            D1t_imp_m=float(vals["D1t_imp_m"]),
            D1h_imp_m=float(vals["D1h_imp_m"]),
            inlet_lip_contraction_ratio=float(vals["inlet_lip_contraction_ratio"]),
            s_duct_area_ratio_A2_A1=float(vals["s_duct_area_ratio_A2_A1"]),
            s_duct_length_to_d1_ratio=float(vals["s_duct_length_to_d1_ratio"]),
            s_duct_offset_to_d1_ratio=float(vals["s_duct_offset_to_d1_ratio"]),
            s_duct_vortex_generators_enabled=bool(vals["s_duct_vortex_generators_enabled"]),
            SM_nasa_pct=float(vals["SM_nasa_pct"]),
            pi_inlet_user_override=pi_inlet_override,
        )
        pi_inlet_auto_final = float(pre_inlet["pi_inlet_auto"])
        if pi_inlet_override is None:
            # Update live pi_inlet BEFORE Tier 1 cycle solve so S-duct/flush/Mach recovery feeds into Cycle 01!
            vals["pi_inlet"] = float(pre_inlet["pi_inlet"])

        omega = float(vals["coupled_mda_relaxation_omega"])
        tol = float(vals["coupled_mda_tol_max"])
        max_iters = int(round(float(vals["coupled_mda_max_iters"])))

        if blank:
            calibration_model = self.calibration_model or Analytical3DMarginCalibration()
            calibration = calibration_model.evaluate(vals)
        else:
            if self._legacy_calibration is None:
                self._legacy_calibration = LegacyJE180Calibration(self._graph)
            calibration = self._legacy_calibration.evaluate(vals)

        # Coupled state vector keys for EQ-08-01 residual tracking (includes Loop L4 eta_m/bleed & Loop L5 pi_inlet)
        coupled_keys = (
            "mdot_air_kg_s",
            "pi_inlet",
            "eta_c_is",
            "eta_t_is",
            "eta_m",
            "combustor_dp_frac",
            "N_des_rpm",
            "A4_ngv_throat_m2",
            "tip_clearance_hot_m",
            "turb_tip_clearance_hot_m",
            "secondary_air_bleed_frac",
        )

        # Tier 1 + Tier 2 Outer Fixed-Point MDA Loop (EQ-08-01)
        t_mda0 = time.perf_counter()
        iter_records: List[MDAIterationRecord] = []
        converged = False
        final_res = float("inf")
        mda_failure_reason: Optional[str] = None

        cyc: Dict[str, Any] = {}
        comp_res: Dict[str, Any] = {}
        comb_res: Dict[str, Any] = {}
        turb_res: Dict[str, Any] = {}
        struct_res: Dict[str, Any] = {}

        for it in range(1, max_iters + 1):
            u_prev = {k: float(vals[k]) for k in coupled_keys}

            try:
                # --- 01: Exact 0D Real-Gas Cycle (EQ-01-01..EQ-01-19) ---
                nozzle_eff_live = float(vals["nozzle_velocity_coeff_Cv"]) ** 2
                vals["nozzle_eff"] = nozzle_eff_live
                cyc = _size_cycle_for_target_thrust(
                    target_thrust_N=float(vals["F_sls_target_N"]),
                    mdot_guess=float(vals["mdot_air_kg_s"]),
                    cycle_kwargs={
                        "alt_m": float(vals["alt_m"]),
                        "M0": float(vals["M0"]),
                        "delta_T_isa_K": float(vals["delta_T_isa_K"]),
                        "pi_inlet": float(vals["pi_inlet"]),
                        "PR_c": float(vals["PR_c"]),
                        "eta_c_is": float(vals["eta_c_is"]),
                        "eta_b": float(vals["eta_b"]),
                        "combustor_dp_frac": float(vals["combustor_dp_frac"]),
                        "combustor_heat_loss_frac": float(vals["combustor_heat_loss_frac"]),
                        "fuel_lhv_J_kg": float(vals["fuel_lhv_J_kg"]),
                        "fuel_type": str(vals["fuel_type"]),
                        "Tt4_K": float(vals["Tt4_K"]),
                        "eta_t_is": float(vals["eta_t_is"]),
                        "eta_m": float(vals["eta_m"]),
                        "P_elec_W": float(vals["P_elec_W"]),
                        "secondary_air_bleed_frac": float(vals["secondary_air_bleed_frac"]),
                        "bearing_lube_fuel_frac": float(vals["bearing_lube_fuel_frac"]),
                        "nozzle_eff": nozzle_eff_live,
                        "nozzle_discharge_coeff": float(vals["nozzle_discharge_coeff"]),
                        "tailpipe_pt_recovery": float(vals["tailpipe_pt_recovery"]),
                        "cht_coupling_enabled": bool(vals["cht_coupling_enabled"]),
                        "D2_imp_m": float(vals["D2_imp_m"]),
                        "stator_thermal_break_m": float(vals["stator_thermal_break_m"]),
                    },
                )

                # --- 02: 1D Mixed-Flow Compressor & Crossover/Pipe/Airfoil/Vaneless Diffuser (EQ-02-01..19) ---
                D_case_max = float(vals["OD_max_m"]) - max(0.0025, 0.03 * float(vals["OD_max_m"]))
                pipe_2theta = vals.get("pipe_diffuser_div_angle_2theta_deg")
                comp_res = size_compressor_diffuser_stage(
                    mdot=float(cyc["mdot_air_kg_s"]),
                    T_t1=float(cyc["Tt2_K"]),
                    P_t1=float(cyc["Pt2_Pa"]),
                    PR_stage=float(vals["PR_c"]),
                    eta_target=float(vals["eta_c_is"]),
                    D2=float(vals["D2_imp_m"]),
                    D1h=float(vals["D1h_imp_m"]),
                    M1_axial=float(vals["M1_axial"]),
                    cone_angle_deg=float(vals["cone_angle_deg"]),
                    backsweep_deg=float(vals["backsweep_deg"]),
                    Z_main=int(round(float(vals["Z_imp_main"]))),
                    Z_split=int(round(float(vals["Z_imp_splitter"]))),
                    VGR_meridional=float(vals["VGR_meridional"]),
                    Z_diff=int(round(float(vals["Z_diff_vanes"]))),
                    diffuser_vane_length_LB_m=float(vals["diffuser_vane_length_LB_m"]),
                    tip_clearance_m=float(vals["tip_clearance_hot_m"]),
                    surface_roughness_imp_Ra_um=float(vals["surface_roughness_imp_Ra_um"]),
                    surface_roughness_diff_Ra_um=float(vals["surface_roughness_diff_Ra_um"]),
                    comp_diffuser_type=str(vals["comp_diffuser_type"]),
                    pipe_diffuser_div_angle_2theta_deg=(None if pipe_2theta is None else float(pipe_2theta)),
                    D_case_max_m=D_case_max if blank else min(0.208 * (float(vals["OD_max_m"]) / 0.220), D_case_max),
                )
                eta_c_1d = float(comp_res["loss_breakdown_1d"]["eta_predicted_1d_meanline"])
                if blank:
                    # Use the live gas state even for an MDO probe with sizing disabled.
                    calibration = calibration_model.evaluate({**vals, **cyc})
                eta_c_new = _clamp(eta_c_1d - calibration.eta_c_offset, 0.55, 0.86)
                N_rpm_new = float(comp_res["aerodynamics"]["N_rpm"])

                # --- 03: 1D Annular Combustor (EQ-03-01..EQ-03-16) ---
                comb_res = _solve_combustor_1d(vals, cyc, comp_res, dP_diff_dump_override=dp_dump_override)

                # --- 04: 1D Axial / Radial / Mixed-Flow Turbine (EQ-04-01..EQ-04-16) ---
                turb_res = self._solve_turbine_stage(vals, cyc, comb_res, N_rpm_new)
                A4_new = float(turb_res["flat_si"]["A4_ngv_throat_m2"])
                eta_t_1d = float(turb_res["flat_si"]["eta_t_is_1d_pred"])
                eta_t_new = _clamp(eta_t_1d - calibration.eta_t_offset, 0.65, 0.90)

                # --- 05: 1D Axisymmetric Disk FEM, Cold-to-Hot Clearances & Rotor Modes ---
                struct_res = _solve_structural_rotordynamics(
                    vals, cyc, comp_res, turb_res, network_options=network_options)

                # --- 06 Loop L5: Live inlet pressure recovery coupled to updated mdot & D1t ---
                if pi_inlet_override is None:
                    inlet_iter = evaluate_inlet_aerodynamics_and_distortion(
                        inlet_arch_type=cur_inlet_arch,
                        M0=float(vals["M0"]),
                        T0_K=float(cyc["T0_K"]),
                        P0_Pa=float(cyc["P0_Pa"]),
                        mdot_air_kg_s=float(cyc["mdot_air_kg_s"]),
                        D1t_imp_m=float(comp_res["geometry"]["D1t_mm"]) / 1000.0,
                        D1h_imp_m=float(vals["D1h_imp_m"]),
                        inlet_lip_contraction_ratio=float(vals["inlet_lip_contraction_ratio"]),
                        s_duct_area_ratio_A2_A1=float(vals["s_duct_area_ratio_A2_A1"]),
                        s_duct_length_to_d1_ratio=float(vals["s_duct_length_to_d1_ratio"]),
                        s_duct_offset_to_d1_ratio=float(vals["s_duct_offset_to_d1_ratio"]),
                        s_duct_vortex_generators_enabled=bool(vals["s_duct_vortex_generators_enabled"]),
                        SM_nasa_pct=float(vals["SM_nasa_pct"]),
                        pi_inlet_user_override=None,
                    )
                    pi_inlet_new = float(inlet_iter["pi_inlet"])
                else:
                    pi_inlet_new = float(pi_inlet_override)
            except (ValueError, ZeroDivisionError, OverflowError, RuntimeError) as exc:
                mda_failure_reason = f"iter {it}: {type(exc).__name__}: {exc}"
                converged = False
                final_res = float("inf")
                break

            # Assemble raw F(u^(k)) targets
            u_raw = {
                "mdot_air_kg_s": float(cyc["mdot_air_kg_s"]),
                "pi_inlet": pi_inlet_new,
                "eta_c_is": eta_c_new,
                "eta_t_is": eta_t_new,
                "eta_m": float(struct_res["eta_m"]),
                "combustor_dp_frac": float(comb_res["combustor_dp_frac"]),
                "N_des_rpm": N_rpm_new,
                "A4_ngv_throat_m2": A4_new,
                "tip_clearance_hot_m": float(struct_res["tip_clearance_hot_m"]),
                "turb_tip_clearance_hot_m": float(struct_res["turb_tip_clearance_hot_m"]),
                "secondary_air_bleed_frac": float(struct_res["secondary_air_bleed_frac"]),
            }

            # Apply under-relaxation EQ-08-01 and compute max normalized relative residual
            max_rel = 0.0
            dom_var = coupled_keys[0]
            for k in coupled_keys:
                if k in protected:
                    continue
                u_upd = (1.0 - omega) * u_prev[k] + omega * u_raw[k]
                rel = abs(u_upd - u_prev[k]) / max(abs(u_prev[k]), 1e-12)
                if rel > max_rel:
                    max_rel = rel
                    dom_var = k
                vals[k] = u_upd

            final_res = max_rel
            iter_records.append(
                MDAIterationRecord(
                    iteration=it,
                    residual_rel=max_rel,
                    dominant_var=dom_var,
                    mdot_air_kg_s=float(vals["mdot_air_kg_s"]),
                    eta_c_is=float(vals["eta_c_is"]),
                    eta_t_is=float(vals["eta_t_is"]),
                    N_des_rpm=float(vals["N_des_rpm"]),
                    tip_clearance_hot_m=float(vals["tip_clearance_hot_m"]),
                    turb_tip_clearance_hot_m=float(vals["turb_tip_clearance_hot_m"]),
                )
            )
            if max_rel <= min(tol, 1e-6 if blank else 5e-4) and it >= 2:
                converged = True
                break
            if it == max_iters and max_rel <= tol:
                converged = True
            # Cooperatively yield GIL between MDA iterations so Qt GUI main thread stays responsive
            time.sleep(0)

        # Final synchronized exact cycle evaluation at converged coupled vector (guarantees <1e-12 closure)
        physics_ready = bool(cyc and comp_res and comb_res and turb_res and struct_res) and (mda_failure_reason is None)
        nozzle_eff_final = float(vals["nozzle_velocity_coeff_Cv"]) ** 2
        if physics_ready:
            try:
                # Synchronize exact algebraic & structural cycle/compressor inputs BEFORE final
                # cyc, comp_res, comb_res & Tier 3A off-design so Tier 1, Tier 3A, Tier 3B,
                # and final_state never see stale nozzle_eff, combustor_dp_frac, bleed, or tip gap
                vals["nozzle_eff"] = nozzle_eff_final
                vals["eta_m"] = float(struct_res["eta_m"])
                vals["secondary_air_bleed_frac"] = float(struct_res["secondary_air_bleed_frac"])
                vals["combustor_dp_frac"] = float(comb_res["combustor_dp_frac"])
                vals["tip_clearance_hot_m"] = float(struct_res["tip_clearance_hot_m"])
                vals["turb_tip_clearance_hot_m"] = float(struct_res["turb_tip_clearance_hot_m"])
                cyc = _size_cycle_for_target_thrust(
                    target_thrust_N=float(vals["F_sls_target_N"]),
                    mdot_guess=float(vals["mdot_air_kg_s"]),
                    cycle_kwargs={
                        "alt_m": float(vals["alt_m"]),
                        "M0": float(vals["M0"]),
                        "delta_T_isa_K": float(vals["delta_T_isa_K"]),
                        "pi_inlet": float(vals["pi_inlet"]),
                        "PR_c": float(vals["PR_c"]),
                        "eta_c_is": float(vals["eta_c_is"]),
                        "eta_b": float(vals["eta_b"]),
                        "combustor_dp_frac": float(vals["combustor_dp_frac"]),
                        "combustor_heat_loss_frac": float(vals["combustor_heat_loss_frac"]),
                        "fuel_lhv_J_kg": float(vals["fuel_lhv_J_kg"]),
                        "fuel_type": str(vals["fuel_type"]),
                        "Tt4_K": float(vals["Tt4_K"]),
                        "eta_t_is": float(vals["eta_t_is"]),
                        "eta_m": float(vals["eta_m"]),
                        "P_elec_W": float(vals["P_elec_W"]),
                        "secondary_air_bleed_frac": float(vals["secondary_air_bleed_frac"]),
                        "bearing_lube_fuel_frac": float(vals["bearing_lube_fuel_frac"]),
                        "nozzle_eff": nozzle_eff_final,
                        "nozzle_discharge_coeff": float(vals["nozzle_discharge_coeff"]),
                        "tailpipe_pt_recovery": float(vals["tailpipe_pt_recovery"]),
                        "cht_coupling_enabled": bool(vals["cht_coupling_enabled"]),
                        "D2_imp_m": float(vals["D2_imp_m"]),
                        "stator_thermal_break_m": float(vals["stator_thermal_break_m"]),
                    },
                )
                # Synchronize 1D compressor/diffuser to the final converged cycle state (eliminates 1-iter lag)
                D_case_max_sync = float(vals["OD_max_m"]) - max(0.0025, 0.03 * float(vals["OD_max_m"]))
                pipe_2theta_sync = vals.get("pipe_diffuser_div_angle_2theta_deg")
                comp_res = size_compressor_diffuser_stage(
                    mdot=float(cyc["mdot_air_kg_s"]),
                    T_t1=float(cyc["Tt2_K"]),
                    P_t1=float(cyc["Pt2_Pa"]),
                    PR_stage=float(vals["PR_c"]),
                    eta_target=float(vals["eta_c_is"]),
                    D2=float(vals["D2_imp_m"]),
                    D1h=float(vals["D1h_imp_m"]),
                    M1_axial=float(vals["M1_axial"]),
                    cone_angle_deg=float(vals["cone_angle_deg"]),
                    backsweep_deg=float(vals["backsweep_deg"]),
                    Z_main=int(round(float(vals["Z_imp_main"]))),
                    Z_split=int(round(float(vals["Z_imp_splitter"]))),
                    VGR_meridional=float(vals["VGR_meridional"]),
                    Z_diff=int(round(float(vals["Z_diff_vanes"]))),
                    diffuser_vane_length_LB_m=float(vals["diffuser_vane_length_LB_m"]),
                    tip_clearance_m=float(vals["tip_clearance_hot_m"]),
                    surface_roughness_imp_Ra_um=float(vals["surface_roughness_imp_Ra_um"]),
                    surface_roughness_diff_Ra_um=float(vals["surface_roughness_diff_Ra_um"]),
                    comp_diffuser_type=str(vals["comp_diffuser_type"]),
                    pipe_diffuser_div_angle_2theta_deg=(None if pipe_2theta_sync is None else float(pipe_2theta_sync)),
                    D_case_max_m=D_case_max_sync if blank else min(0.208 * (float(vals["OD_max_m"]) / 0.220), D_case_max_sync),
                )
                comb_res = _solve_combustor_1d(vals, cyc, comp_res, dP_diff_dump_override=dp_dump_override)
                turb_res = self._solve_turbine_stage(vals, cyc, comb_res, float(comp_res["aerodynamics"]["N_rpm"]))
            except (ValueError, ZeroDivisionError, OverflowError, RuntimeError) as exc:
                mda_failure_reason = f"final_cycle: {type(exc).__name__}: {exc}"
                converged = False
                physics_ready = False
        stage_timings["tier1_tier2_mda_s"] = time.perf_counter() - t_mda0

        pipe_feasible: Optional[bool] = None
        if physics_ready:
            # Populate exact synchronized Subsystem 01..05 outputs into vals
            vals.update(
                {
                    # 01 Cycle (complete EQ-01-01..EQ-01-19 state sync)
                    "T0_K": cyc["T0_K"],
                    "P0_Pa": cyc["P0_Pa"],
                    "Tt2_K": cyc["Tt2_K"],
                    "Pt2_Pa": cyc["Pt2_Pa"],
                    "Tt3_K": cyc["Tt3_K"],
                    "Pt3_Pa": cyc["Pt3_Pa"],
                    "Tt4_K": cyc["Tt4_K"],
                    "Pt4_Pa": cyc["Pt4_Pa"],
                    "Tt5_K": cyc["Tt5_K"],
                    "Pt5_Pa": cyc["Pt5_Pa"],
                    "T9_K": cyc["T9_K"],
                    "V9_m_s": cyc["V9_m_s"],
                    "NPR": cyc["NPR"],
                    "nozzle_eff": nozzle_eff_final,
                    "nozzle_npr_crit": cyc["nozzle_npr_crit"],
                    "nozzle_choked_sls": bool(cyc["nozzle_choked_sls"]),
                    "nozzle_area_eff_m2": cyc["nozzle_area_eff_m2"],
                    "A9_geom_m2": cyc["A9_geom_m2"],
                    "mdot_air_kg_s": cyc["mdot_air_kg_s"],
                    "mdot_fuel_comb_kg_s": cyc["mdot_fuel_comb_kg_s"],
                    "mdot_fuel_total_tank_kg_s": cyc["mdot_fuel_total_tank_kg_s"],
                    "far_combustor": cyc["far_combustor"],
                    "W_c_W": cyc["W_c_W"],
                    "W_t_W": cyc["W_t_W"],
                    "PR_t": cyc["PR_t"],
                    "F_net_N": cyc["F_net_N"],
                    "specific_thrust_N_s_kg": cyc["specific_thrust_N_s_kg"],
                    "eta_th": cyc["eta_th"],
                    "tsfc_comb_kg_N_h": cyc["tsfc_comb_kg_N_h"],
                    "tsfc_total_tank_kg_N_h": cyc["tsfc_total_tank_kg_N_h"],
                    "rni_inlet": cyc["rni_inlet"],
                    "ngv_flow_capacity_SI": cyc["ngv_flow_capacity_SI"],
                    "Q_ht_comb_W": cyc["Q_ht_comb_W"],
                    "Q_ht_comp_W": cyc["Q_ht_comp_W"],
                    "Q_ht_turb_W": cyc["Q_ht_turb_W"],
                    "eta_c_diabatic_app": cyc["eta_c_diabatic_app"],
                    "eta_t_diabatic_app": cyc["eta_t_diabatic_app"],
                    # 02 Compressor (complete EQ-02-01..EQ-02-19 state sync)
                    "N_des_rpm": float(comp_res["aerodynamics"]["N_rpm"]),
                    "omega_des_rad_s": float(comp_res["aerodynamics"]["omega_rad_s"]),
                    "U2_tip_m_s": float(comp_res["aerodynamics"]["U2_m_s"]),
                    "Ns_galvas": float(comp_res["aerodynamics"]["Ns_dimensionless"]),
                    "psi_work_factor": float(comp_res["aerodynamics"]["work_factor_psi"]),
                    "slip_factor_wiesner": float(comp_res["aerodynamics"]["slip_factor_wiesner"]),
                    "M1_rel_tip": float(comp_res["aerodynamics"]["M1_rel_tip"]),
                    "u1T_over_Vcr": float(comp_res["aerodynamics"]["u1T_over_Vcr"]),
                    "M2_abs": float(comp_res["aerodynamics"]["M2_abs"]),
                    "alpha2_abs_deg": float(comp_res["aerodynamics"]["alpha2_deg"]),
                    "de_haller_W2_W1t": float(comp_res["aerodynamics"]["de_haller_W2_W1t"]),
                    "diffusion_factor_Df": float(comp_res["aerodynamics"]["diffusion_factor_Df"]),
                    "M3_diff_inlet": float(comp_res["aerodynamics"]["M3_diff_inlet"]),
                    "M4_diff_exit": float(comp_res["aerodynamics"]["M4_diff_exit"]),
                    "alpha4_diff_exit_deg": float(comp_res["aerodynamics"]["alpha4_diff_exit_deg"]),
                    "b2_imp_m": float(comp_res["geometry"]["b2_mm"]) / 1000.0,
                    "hub_tip_ratio_inlet": float(comp_res["geometry"]["hub_tip_ratio_D1h_D1t"]),
                    "impeller_trim_ratio": float(comp_res["geometry"]["trim_D1t_D2_sq"]),
                    "axial_length_imp_m": float(comp_res["geometry"]["axial_length_impeller_mm"]) / 1000.0,
                    "D1m_imp_m": float(comp_res["geometry"]["D1m_mm"]) / 1000.0,
                    "D1t_imp_m": float(comp_res["geometry"]["D1t_mm"]) / 1000.0,
                    "D3_diff_le_m": float(comp_res["geometry"]["D3_diff_le_mm"]) / 1000.0,
                    "D4_diff_max_m": float(comp_res["geometry"]["D4_diff_max_mm"]) / 1000.0,
                    "Dmax_over_D2": float(comp_res["geometry"]["Dmax_over_D2"]),
                    "aungier_loading_L": float(comp_res["aerodynamics"]["aungier_loading_L"]),
                    "diffuser_Cp_actual": float(comp_res["aerodynamics"]["diffuser_Cp_actual"]),
                    "tip_clearance_ratio_pct": float(comp_res["geometry"]["tip_clearance_ratio_pct"]),
                    "eta_imp_is": float(comp_res["aerodynamics"]["eta_imp_is"]),
                    "eta_c_is_1d_pred": float(comp_res["loss_breakdown_1d"]["eta_predicted_1d_meanline"]),
                    "reynolds_imp_exit": float(comp_res["aerodynamics"]["reynolds_imp_exit"]),
                    # 03 Combustor (complete EQ-03-01..EQ-03-15 state sync)
                    "mdot_comb_air_kg_s": comb_res["mdot_comb_air_kg_s"],
                    "A_ref_m2": comb_res["A_ref_m2"],
                    "U_ref_m_s": comb_res["U_ref_m_s"],
                    "M_ref": comb_res["M_ref"],
                    "q_ref_Pa": comb_res["q_ref_Pa"],
                    "A_liner_m2": comb_res["A_liner_m2"],
                    "A_liner_over_A_ref": comb_res["A_liner_over_A_ref"],
                    "A_annulus_out_m2": comb_res["A_annulus_out_m2"],
                    "A_annulus_in_m2": comb_res["A_annulus_in_m2"],
                    "H_L_m": comb_res["H_L_m"],
                    "D_liner_mean_m": comb_res["D_liner_mean_m"],
                    "D_hyd_liner_m": comb_res["D_hyd_liner_m"],
                    "L_liner_total_m": comb_res["L_liner_total_m"],
                    "V_liner_m3": comb_res["V_liner_m3"],
                    "tau_res_hot_ms": comb_res["tau_res_hot_ms"],
                    "tau_res_cold_ms": comb_res["tau_res_cold_ms"],
                    "air_split_sum_pct": comb_res["air_split_sum_pct"],
                    "phi_pz": comb_res["phi_pz"],
                    "phi_sz": comb_res["phi_sz"],
                    "dP_diff_dump_frac": comb_res["dP_diff_dump_frac"],
                    "combustor_dp_frac": comb_res["combustor_dp_frac"],
                    "v_jet_liner_m_s": comb_res["v_jet_liner_m_s"],
                    "d_hole_primary_m": comb_res["d_hole_primary_m"],
                    "d_hole_secondary_m": comb_res["d_hole_secondary_m"],
                    "d_hole_dilution_m": comb_res["d_hole_dilution_m"],
                    "momentum_flux_ratio_J_dil": comb_res["momentum_flux_ratio_J_dil"],
                    "Y_max_dilution_over_HL": comb_res["Y_max_dilution_over_HL"],
                    "Y_max_primary_over_HL": comb_res["Y_max_primary_over_HL"],
                    "combustor_heat_release_W": comb_res["combustor_heat_release_W"],
                    "hrr_intensity_ratio": comb_res["hrr_intensity_ratio"],
                    "injector_pitch_over_HL": comb_res["injector_pitch_over_HL"],
                    "pattern_factor_otdf": comb_res["pattern_factor_otdf"],
                    "radial_profile_factor_rtdf": comb_res["radial_profile_factor_rtdf"],
                    "vaporizer_afr_internal": comb_res["vaporizer_afr_internal"],
                    "vaporizer_cd_req": comb_res["vaporizer_cd_req"],
                    "swirl_number_SN": comb_res["swirl_number_SN"],
                    "nozzle_dp_idle_Pa": comb_res["nozzle_dp_idle_Pa"],
                    "nozzle_dp_max_Pa": comb_res["nozzle_dp_max_Pa"],
                    "slinger_rim_speed_m_s": comb_res["slinger_rim_speed_m_s"],
                    "slinger_weber_num": comb_res["slinger_weber_num"],
                    "spray_smd_um": comb_res["spray_smd_um"],
                    "spray_smd_crit_um": comb_res["spray_smd_crit_um"],
                    "liner_temp_max_K": comb_res["liner_temp_max_K"],
                }
            )
            if str(vals["fuel_injection_type"]) == "rotary_slinger" and vals.get("slinger_orifice_dia_m") is None:
                vals["slinger_orifice_dia_m"] = comb_res["slinger_orifice_dia_m"]

            # Pipe diffuser EQ-02-13 pitch angle (computed natively inside size_compressor_diffuser_stage)
            # Fail-closed across ALL Z_diff_vanes (including Z <= 4) when geometry is imaginary!
            if str(vals["comp_diffuser_type"]) == "pipe":
                pipe_feasible = bool(comp_res["aerodynamics"]["pipe_feasible"])
                if pipe_feasible:
                    vals["beta_pipe_rad"] = float(comp_res["aerodynamics"]["beta_pipe_rad"])
                elif not validate_ranges:
                    # 0.0 cleanly triggers GATE-02-10 FAIL (beta_pipe_rad > 0 is False) with zero ERRORs for any Z
                    vals["beta_pipe_rad"] = 0.0
                elif int(round(float(vals["Z_diff_vanes"]))) >= 5:
                    # Within valid_range [0.05, 1.57]: floor(2*pi/1.57)=4 < Z -> GATE-02-10 FAIL with zero ERRORs
                    vals["beta_pipe_rad"] = 1.57
                else:
                    # Z <= 4 with imaginary geometry: None guarantees GATE-02-10 fails closed (never false PASS)
                    vals["beta_pipe_rad"] = None
            else:
                vals["beta_pipe_rad"] = None

            # 04 Turbine outputs (complete EQ-04-01..EQ-04-16 state sync for axial, radial & mixed-flow)
            turb_flat = dict(turb_res["flat_si"])
            # Preserve exact user design_var M5_abs_exit in axial mode (avoid 1e-10 float jitter on physics SHA)
            if str(vals["turbine_arch_type"]) == "axial_1stage":
                turb_flat.pop("M5_abs_exit", None)
            turb_flat.pop("A4_ngv_cold_build_m2", None)
            vals.update(turb_flat)

            # 05 Structural & Rotordynamics outputs (complete EQ-05-01..EQ-05-18 state sync — 0 frozen vars!)
            # Note: upper-bound display saturation applies ONLY to safe margin/life ceilings when validate_ranges=True
            # (e.g., low-PR solid-cob disk yield SF > 3.0 at 92 N / PR=2.4); lower-bound safety failures are NEVER masked!
            _upper_cap_only_keys = {
                "imp_disk_burst_ratio_100pct": 2.5,
                "turb_disk_burst_ratio_100pct": 2.5,
                "imp_disk_yield_sf_min": 3.0,
                "turb_disk_yield_sf_cent": 3.0,
                "turb_disk_yield_sf_thermo": 3.0,
                "bearing_L10_base_iso281_h": 50000.0,
            }
            for k in (
                "imp_disk_burst_ratio_100pct",
                "imp_disk_sigma_avg_hoop_MPa",
                "imp_disk_sigma_vm_max_MPa",
                "imp_disk_yield_sf_min",
                "turb_disk_burst_ratio_100pct",
                "turb_disk_sigma_avg_hoop_MPa",
                "turb_disk_sigma_vm_max_MPa",
                "turb_disk_yield_sf_cent",
                "turb_disk_yield_sf_thermo",
                "imp_goodman_allow_vib_fillet_MPa",
                "imp_goodman_allow_vib_fod_MPa",
                "turb_goodman_allow_vib_fillet_MPa",
                "imp_diff_nodal_diameter_m",
                "turb_ngv_alias_nodal_diameter",
                "comp_cone_angle_deg",
                "imp_rim_centrifugal_dr_m",
                "turb_rotor_centrifugal_dr_m",
                "tip_clearance_hot_m",
                "comp_tip_cl_hot_107pct_m",
                "comp_tip_cl_pinch_min_m",
                "turb_tip_clearance_hot_m",
                "turb_tip_cl_hot_107pct_m",
                "turb_tip_cl_pinch_min_m",
                "shaft_wall_thickness_m",
                "shaft_tunnel_radial_gap_m",
                "rotor_mode1_bounce_rpm",
                "rotor_mode2_conical_rpm",
                "rotor_mode3_bending_cons_rpm",
                "rotor_margin_rigid_below_idle_pct",
                "rotor_margin_bending_above_107pct",
                "rotor_min_log_dec",
                "iso1940_e_per_G25_um",
                "rotor_op_disp_pp_G25_um",
                "rotor_crit_disp_pp_G25_um",
                "bearing_pitch_dm_m",
                "bearing_dmN_mm_rpm",
                "bearing_dmN_107pct_mm_rpm",
                "bearing_L10_base_iso281_h",
                "bearing_temp_front_K",
                "bearing_temp_rear_K",
                "bearing_cavity_far_ratio",
                "eta_m",
                "J_rotor_kg_m2",
                "m_rotor_kg",
                "F_axial_net_sls_N",
                "F_axial_net_min_corner_N",
                "F_axial_net_max_corner_N",
                "secondary_air_bleed_frac",
                "foil_thrust_load_cap_N",
            ):
                v_out = struct_res[k]
                if validate_ranges and v_out is not None and k in _upper_cap_only_keys:
                    v_out = min(float(v_out), _upper_cap_only_keys[k])
                vals[k] = v_out

        # --- Tier 3A: Off-Design Envelope & Corner Cases ---
        t_od0 = time.perf_counter()
        offdes: Optional[Dict[str, Any]] = None
        air_corners = {}
        if physics_ready:
            try:
                offdes = _solve_off_design_envelope(vals, cyc, mission=mission, maps=maps, blank=blank)
            except (ValueError, ZeroDivisionError, OverflowError, RuntimeError) as exc:
                mda_failure_reason = f"off_design: {type(exc).__name__}: {exc}"
                converged = False
                offdes = None
        stage_timings["tier3_off_design_s"] = time.perf_counter() - t_od0

        if offdes is not None:
            vals["SM_0D_pct"] = offdes["SM_0D_design_pct"]
            vals["SM_nasa_pct"] = offdes["SM_0D_design_pct"]
            vals["SM_flow_stellenbosch_pct"] = offdes["SM_flow_stellenbosch_pct"]
            vals["CM_flow_pct"] = offdes["CM_flow_pct"]
            vals["far_combustor_idle"] = offdes["far_combustor_idle"]

            # Re-evaluate EQ-05-10 axial thrust corners directly on LIVE Tier 3A real-gas CP4 (M=0.8 dash),
            # CP7 (50% idle) & CP8 (107% overspeed) using each corner's OWN exact station pressures/temperatures!
            cp4_d = offdes["cp4"]
            cp7_d = offdes["cp7"]
            cp8_d = offdes["cp8"]
            r_sh_live = 0.5 * max(0.005, float(vals["bearing_bore_d_m"]))
            if str(vals["turbine_arch_type"]) == "axial_1stage":
                D5_hub_ax = float(turb_res["geometry"]["D5_hub_mm"]) / 1000.0
                D5_tip_ax = float(turb_res["geometry"]["D5_tip_mm"]) / 1000.0
            else:
                D5_hub_ax = max(0.024, 0.72 * float(turb_res["geometry"]["D4_tip_mm"]) / 1000.0)
                D5_tip_ax = float(turb_res["geometry"]["D5_exducer_tip_mm"]) / 1000.0
            ax_args = dict(
                D1h_imp_m=float(vals["D1h_imp_m"]),
                D1t_imp_m=float(vals["D1t_imp_m"]),
                D2_imp_m=float(vals["D2_imp_m"]),
                r_seal_c_m=float(vals["comp_balance_seal_radius_m"]),
                r_seal_t_m=float(vals["turb_rim_seal_radius_m"]),
                D5_turb_hub_m=D5_hub_ax,
                D5_turb_tip_m=D5_tip_ax,
                r_shaft_m=r_sh_live,
                turbine_arch_type=str(vals["turbine_arch_type"]),
                comp_cone_angle_deg=float(vals["cone_angle_deg"]),
                M1_axial=float(vals["M1_axial"]),
                M5_exit=float(vals["M5_abs_exit"]),
            )
            ax_cp_vals: Dict[str, float] = {}
            for cp_lbl, cp_d in (("cp4", cp4_d), ("cp7", cp7_d), ("cp8", cp8_d)):
                corner_pressures = None
                if blank:
                    speed = {"cp4":1., "cp7":.5, "cp8":1.07}[cp_lbl]
                    live = {**vals, **cp_d, "N_des_rpm": vals["N_des_rpm"]*speed}
                    corner_air = _solve_air(live, network_options)
                    air_corners[cp_lbl] = dict(converged=corner_air.converged,
                        hot_gas_ingestion_detected=corner_air.hot_gas_ingestion_detected)
                    if not corner_air.converged:
                        converged = False
                        mda_failure_reason = f"secondary_air_network {cp_lbl} not converged"
                    corner_pressures = corner_air.cavity_pressures
                ax_cp = evaluate_axial_thrust_balance(
                    cavity_pressures=corner_pressures,
                    Pt2_Pa=float(cp_d["Pt2_Pa"]),
                    Pt3_Pa=float(cp_d["Pt3_Pa"]),
                    Pt4_Pa=float(cp_d["Pt4_Pa"]),
                    Pt5_Pa=float(cp_d["Pt5_Pa"]),
                    P0_Pa=float(cp_d["P0_Pa"]),
                    mdot_air_kg_s=float(cp_d["mdot_air_kg_s"]),
                    mdot_turb_kg_s=float(cp_d["mdot_t_kg_s"]),
                    Tt2_K=float(cp_d["Tt2_K"]),
                    Tt5_K=float(cp_d["Tt5_K"]),
                    **ax_args,
                )
                ax_cp_vals[cp_lbl] = float(ax_cp["F_axial_net_N"])
            f_corners = [
                float(struct_res["F_axial_net_sls_N"]),
                ax_cp_vals["cp4"],
                ax_cp_vals["cp7"],
                ax_cp_vals["cp8"],
            ]
            vals["F_axial_net_min_corner_N"] = min(f_corners)
            # EQ-05-10 / 05_fea_rotordynamics.yaml: F_axial_net_max_corner_N is Maximum ABSOLUTE axial thrust!
            vals["F_axial_net_max_corner_N"] = max(abs(f) for f in f_corners)
            struct_res["F_axial_net_min_corner_N"] = vals["F_axial_net_min_corner_N"]
            struct_res["F_axial_net_max_corner_N"] = vals["F_axial_net_max_corner_N"]

            # Re-evaluate conservative ISO 281 L10 (a_ISO = 1.0) at worst continuous corner (SLS vs CP4 dash, #022)
            F_ax_cont = max(
                abs(float(struct_res["F_axial_net_sls_N"])),
                abs(ax_cp_vals["cp4"]),
                float(vals["bearing_preload_wave_spring_N"]),
            )
            L10_cont_raw = iso281_ball_bearing_L10_h(
                C_dyn_N=float(vals["bearing_dynamic_C_N"]),
                F_radial_N=float(struct_res["bearing_F_rad_N"]),
                F_axial_N=F_ax_cont,
                N_rpm=float(vals["N_des_rpm"]),
                a_iso=1.0,
                X_factor=0.44,
                Y_factor=1.45,
            )
            struct_res["bearing_L10_base_iso281_h_raw"] = L10_cont_raw
            struct_res["bearing_L10_base_iso281_h"] = L10_cont_raw
            vals["bearing_L10_base_iso281_h"] = min(L10_cont_raw, 50000.0) if validate_ranges else L10_cont_raw

            if blank:
                if vals["bearing_arch_type"] == "gas_foil_oil_free_low_alt":
                    vals["bearing_L10_base_iso281_h"] = None
                # Check the installed part against the actual worst loads, not only sizing estimates.
                installed = protected | {"bearing_bore_d_m","bearing_outer_D_m","bearing_dynamic_C_N"}
                if vals["bearing_arch_type"]=="gas_foil_oil_free_low_alt":
                    installed = installed - {"bearing_dynamic_C_N"}
                audit = self.catalog_repository.bearing_for(
                    vals,installed,loads=(vals["F_axial_net_max_corner_N"],struct_res["bearing_F_rad_N"]))
                if not audit.component and "bearing" not in catalog_summary["missing"]:
                    catalog_summary["status"] = NO_FEASIBLE_COMPONENT
                    catalog_summary["missing"].append("bearing")
                    catalog_summary["rejection_reasons"] = audit.rejection_reasons
                    catalog_summary["components"].pop("bearing",None)

        # --- Tier 3B & 3C: Inlet/Nozzle/Control, DfAM, 5 GD&T Chains, LPBF VED, Dry Mass & Cost ---
        t_c0 = time.perf_counter()
        mfg_aux: Dict[str, Any] = {}
        if physics_ready and offdes is not None:
            ctrl_res = _solve_inlet_nozzle_control(
                vals, cyc, comb_res, struct_res, offdes, pi_inlet_override=pi_inlet_override
            )
            pi_inlet_auto_final = float(ctrl_res.pop("_pi_inlet_auto", pi_inlet_auto_final))
            vals.update(ctrl_res)
            mfg_res, mfg_aux = _solve_dfam_gdt_mfg(vals, turb_res, struct_res, cyc)
            vals.update(mfg_res)
        stage_timings["tier3_ctrl_dfam_gdt_s"] = time.perf_counter() - t_c0

        # --- Tier 4: Orchestrator Telemetry & 124 Deterministic AST Gates ---
        t_g0 = time.perf_counter()
        vm = psutil.virtual_memory()
        proc_rss_bytes = psutil.Process().memory_info().rss
        proc_rss_mb = proc_rss_bytes / (1024.0 * 1024.0)
        proc_ram_pct = 100.0 * proc_rss_bytes / max(1, vm.total)
        host_ram_pct = float(vm.percent)

        raw_elapsed_pre_gate = time.perf_counter() - t_start

        vals["coupled_mda_converged"] = converged
        vals["coupled_mda_residual_rel"] = _clamp_to_spec(
            self._graph, "coupled_mda_residual_rel", final_res if math.isfinite(final_res) else 1.0
        )
        vals["local_fast_pipeline_time_s"] = _clamp_to_spec(
            self._graph, "local_fast_pipeline_time_s", raw_elapsed_pre_gate
        )
        vals["local_app_ram_usage_pct"] = _clamp_to_spec(self._graph, "local_app_ram_usage_pct", proc_ram_pct)
        vals["master_graph_subsystems_loaded"] = len(self._graph.loaded_subsystems)
        vals["master_graph_unique_params_count"] = self._graph.total_unique_parameters
        vals["master_graph_bus_vars_synced_count"] = len(self._graph.canonical_bus_vars)
        vals["total_hard_gates_count"] = len(self._graph.hard_block_gates)
        vals["total_hard_gates_failed_count"] = 0

        aux_context: Dict[str, Any] = {
            "N_mech_pct": 100.0,
            "raw_pipeline_elapsed_s": raw_elapsed_pre_gate,
            "raw_process_rss_mb": proc_rss_mb,
            "raw_process_ram_pct": proc_ram_pct,
        }
        aux_context["calibration_metadata"] = calibration.metadata()
        if blank:
            aux_context["calibration_identity"] = getattr(self.calibration_model, "identity", None)
            aux_context["calibration_status"] = "AVAILABLE" if aux_context["calibration_identity"] else "BASELINE"
            aux_context["secondary_air_corners"] = air_corners
            aux_context["sizing_warnings"] = packaging_warnings(vals)
            aux_context["throughflow_summary"] = (
                solve_engine_throughflow(vals, self._graph).summary() if converged else
                dict(converged=False, valid_for_cad=False, blocking_reasons=("mda_not_converged",)))
            aux_context.update(catalog_sha256=self.catalog_repository.catalog_sha256,catalog_summary=catalog_summary)
            if catalog_summary["status"] == NO_FEASIBLE_COMPONENT:
                aux_context["sizing_warnings"].append(NO_FEASIBLE_COMPONENT+" "+", ".join(catalog_summary["missing"]))
                tf = aux_context["throughflow_summary"]
                tf.update(valid_for_cad=False,blocking_reasons=tf["blocking_reasons"]+(NO_FEASIBLE_COMPONENT,))
            for key in ("secondary_air_summary", "thermal_summary"):
                aux_context[key] = struct_res.get(key, {}) if physics_ready else {"converged": False}
        if mission is not None:
            aux_context["mission_envelope"] = mission.envelope.to_dict()
        payload = maps.to_dict()
        if blank or payload or "component_maps" in context:
            aux_context["component_maps"] = payload
            aux_context["map_sha256"] = offdes["map_hashes"] if offdes else {}
            aux_context["mission_points_results"] = offdes["mission_points_results"] if offdes else {}
        if mfg_aux:
            aux_context.update(mfg_aux)
        if mda_failure_reason is not None or "mda_failure_reason" in context:
            aux_context["mda_failure_reason"] = mda_failure_reason
        if pipe_feasible is not None:
            aux_context["pipe_diffuser_geometrically_feasible"] = pipe_feasible
        if physics_ready and comb_res:
            aux_context["computed_dP_diff_dump_frac"] = float(comb_res["dP_diff_dump_calc"])
            aux_context["computed_L_zones"] = (
                float(vals["L_pz_m"]),
                float(vals["L_sz_m"]),
                float(vals["L_dz_m"]),
            )
        if physics_ready and turb_res:
            aux_context["last_turbine_arch_type"] = cur_arch
            aux_context["preserved_axial_M5_abs_exit"] = preserved_axial_m5
            if cur_arch != "axial_1stage":
                aux_context["computed_rad_M5_abs_exit"] = float(vals["M5_abs_exit"])
                aux_context["auto_filled_rad_params"] = {
                    rk: float(vals[rk]) for rk in rad_keys_originally_none if vals.get(rk) is not None
                }
        if physics_ready and struct_res:
            aux_context["raw_imp_disk_burst_ratio_100pct"] = float(struct_res["imp_disk_burst_ratio_100pct"])
            aux_context["raw_turb_disk_burst_ratio_100pct"] = float(struct_res["turb_disk_burst_ratio_100pct"])
            aux_context["raw_imp_disk_yield_sf_min"] = float(struct_res["imp_disk_yield_sf_min_raw"])
            aux_context["raw_turb_disk_yield_sf_cent"] = float(struct_res["turb_disk_yield_sf_cent_raw"])
            aux_context["raw_turb_disk_yield_sf_thermo"] = float(struct_res["turb_disk_yield_sf_thermo_raw"])
            aux_context["raw_bearing_L10_base_iso281_h"] = (
                None if blank and vals["bearing_arch_type"]=="gas_foil_oil_free_low_alt"
                else float(struct_res["bearing_L10_base_iso281_h_raw"]))
            aux_context["bwd_bending_in_band_rpm"] = struct_res["bwd_bending_in_band_rpm"]
            aux_context["bwd_bending_log_dec"] = struct_res["bwd_bending_log_dec"]
            aux_context["last_inlet_arch_type"] = cur_inlet_arch
            aux_context["computed_pi_inlet"] = float(vals["pi_inlet"])
            aux_context["computed_pi_inlet_auto"] = pi_inlet_auto_final
            aux_context["user_pi_inlet_override"] = pi_inlet_override
        if offdes is not None:
            aux_context.update(
                {
                    "converged_points": offdes["converged_points"],
                    "total_points": offdes["total_points"],
                    "max_residual_norm": offdes["max_residual_norm"],
                    "envelope": offdes["envelope"],
                    "envelope_min": {"SM_0D_pct": offdes["SM_0D_envelope_min_pct"]},
                    "corner_max": {"Tt3_K": offdes["corner_max_Tt3_K"]},
                    "cp2_degraded_thrust_by_eta": (
                        {offdes["cp2_eta_c"]: offdes["cp2_degraded_thrust_N"]}
                        if offdes.get("cp2_converged", False)
                        else {}
                    ),
                }
            )
        else:
            # Explicit empty/fail-closed off-design markers so GATE-01-08 & GATE-01-10 never inherit stale seed context
            aux_context.update(
                {
                    "converged_points": 0,
                    "total_points": 0,
                    "max_residual_norm": 1.0,
                    "envelope": [],
                    "cp2_degraded_thrust_by_eta": {},
                }
            )

        # An impossible envelope can drive derived dimensions outside their
        # nominal ranges. Keep those measurements for the packaging gates.
        if validate_ranges and "OD_max_m" in protected:
            od = float(vals["OD_max_m"])
            if (float(vals["D_case_in_m"]) > od - max(0.0025, 0.025 * od)
                    or float(vals["D2_imp_m"]) >= od
                    or float(vals["D4_diff_max_m"]) > od - max(0.0025, 0.03 * od)):
                # Relax ranges only for derived results. The state constructor
                # still checks types, nullability and finite values throughout.
                for name in initial_state.values.keys() - vals.written - geometry.keys():
                    limits = self._graph.parameters[name].valid_range
                    value = vals[name]
                    if limits and value is not None and not limits[0] <= value <= limits[1]:
                        raise DesignStateValidationError(f"{name}={value} outside valid_range={limits}")
                validate_ranges = False

        # Keep the incoming records through temporary validation passes. Only
        # the final state needs the complete set of stage writes.
        aux_context["parameter_origins"] = initial_state.auxiliary_context.get("parameter_origins", {})
        # Build preliminary state (with fresh cycle_input_signature tying CP2 cache to live cycle inputs)
        prelim_state = initial_state.with_updates(
            vals,
            graph=self._graph,
            provenance="fast_mda_pipeline_prelim",
            aux_updates=aux_context,
            validate_ranges=validate_ranges,
        )
        if offdes is not None:
            aux_context["cycle_input_signature"] = cycle_input_signature(prelim_state)
            prelim_state = initial_state.with_updates(
                vals,
                graph=self._graph,
                provenance="fast_mda_pipeline_prelim",
                aux_updates=aux_context,
                validate_ranges=validate_ranges,
            )

        # Golden JE-180 regression drift update (strictly when solving the exact JE-180 baseline configuration!)
        golden_reg: Optional[GoldenRegressionResult] = None
        if self._golden_snapshot is not None and initial_state.auxiliary_context.get("design_mode") != "blank_sheet":
            golden_reg = compare_against_golden(prelim_state, self._golden_snapshot)
            if _is_je180_baseline_config(vals, self._graph):
                vals["golden_je180_thrust_drift_pct"] = _clamp_to_spec(
                    self._graph, "golden_je180_thrust_drift_pct", golden_reg.thrust_drift_pct
                )
                vals["golden_je180_tsfc_drift_pct"] = _clamp_to_spec(
                    self._graph, "golden_je180_tsfc_drift_pct", golden_reg.tsfc_total_drift_pct
                )
                prelim_state = initial_state.with_updates(
                    vals,
                    graph=self._graph,
                    provenance="fast_mda_pipeline_prelim",
                    aux_updates=aux_context,
                    validate_ranges=validate_ranges,
                )

        # Invalidate stale 3D verification / Design Freeze if physical design changed vs verified snapshot
        had_3d_or_freeze = (
            int(initial_state["remote_3d_gates_passed_count"] or 0) > 0
            or bool(initial_state["design_freeze_engineer_signed"])
            or isinstance(initial_state.auxiliary_context.get("remote_3d_contract_audit"), Mapping)
        )
        if had_3d_or_freeze:
            audit_ctx = initial_state.auxiliary_context.get("remote_3d_contract_audit")
            verified_phys = (
                audit_ctx.get("verified_design_physics_sha256")
                if isinstance(audit_ctx, Mapping)
                else None
            )
            init_phys = compute_design_physics_sha256(initial_state, self._graph)
            live_phys = compute_design_physics_sha256(prelim_state, self._graph)
            if ((verified_phys and live_phys != verified_phys) or live_phys != init_phys
                    or context.get("component_maps", {}) != prelim_state.auxiliary_context.get("component_maps", {})
                    or context.get("calibration_identity") != aux_context.get("calibration_identity")):
                vals.update(build_3d_invalidation_updates(initial_state, self._graph))
                aux_context["remote_3d_contract_audit"] = None
                aux_context["invalidated_verification_sha256"] = verified_phys or init_phys
                prelim_state = initial_state.with_updates(
                    vals,
                    graph=self._graph,
                    provenance="fast_mda_pipeline_prelim",
                    aux_updates=aux_context,
                    validate_ranges=validate_ranges,
                )

        gate_report = self._gate_engine.evaluate_all(prelim_state)

        # Final immutable state with authoritative gate failure count, MDO utility, and exact wall-clock time
        total_elapsed = time.perf_counter() - t_start
        stage_timings["tier4_gates_s"] = time.perf_counter() - t_g0

        vals["total_hard_gates_failed_count"] = gate_report.hard_block_failed
        vals["mdo_composite_utility_score"] = _compute_mdo_utility(vals, gate_report.hard_block_failed)
        vals["local_fast_pipeline_time_s"] = _clamp_to_spec(
            self._graph, "local_fast_pipeline_time_s", total_elapsed
        )
        aux_context["raw_pipeline_elapsed_s"] = total_elapsed

        # A seed may be superseded by a coupled output in the same revision.
        records = dict(initial_state.auxiliary_context.get("parameter_origins", {}))
        revision = initial_state.revision + 1
        auto = ParameterOrigin(ParameterSource.AUTO_SIZING, "propose_geometry_seed", revision).pack()
        mda = ParameterOrigin(ParameterSource.MDA, "FastMDAPipeline.solve", revision).pack()
        records.update(dict.fromkeys(geometry, auto))
        # The cycle sync echoes Tt4_K from its input. Retain its upstream owner.
        if vals["Tt4_K"] == initial_state["Tt4_K"]:
            vals.written.discard("Tt4_K")
        records.update(dict.fromkeys(vals.written, mda))
        if blank:
            catalog_origin = ParameterOrigin(ParameterSource.CATALOG,"CatalogRepository",revision).pack()
            records.update(dict.fromkeys(parts,catalog_origin))
        aux_context["parameter_origins"] = records

        final_state = initial_state.with_updates(
            vals,
            graph=self._graph,
            provenance="fast_mda_pipeline_converged" if converged else "fast_mda_pipeline_unconverged",
            aux_updates=aux_context,
            validate_ranges=validate_ranges,
        )
        # Re-evaluate report on exact final_state so report.state_sha256 == final_state.state_sha256
        final_report = self._gate_engine.evaluate_all(final_state)
        # Guarantee exact postcondition: final_state['total_hard_gates_failed_count'] == final_report.hard_block_failed
        if int(final_state["total_hard_gates_failed_count"]) != final_report.hard_block_failed:
            vals["total_hard_gates_failed_count"] = final_report.hard_block_failed
            vals["mdo_composite_utility_score"] = _compute_mdo_utility(vals, final_report.hard_block_failed)
            final_state = initial_state.with_updates(
                vals,
                graph=self._graph,
                provenance="fast_mda_pipeline_converged" if converged else "fast_mda_pipeline_unconverged",
                aux_updates=aux_context,
                validate_ranges=validate_ranges,
            )
            final_report = self._gate_engine.evaluate_all(final_state)

        if self._ledger is not None:
            self._ledger.record(
                "MDA_SOLVE",
                {
                    "converged": converged,
                    "iterations": len(iter_records),
                    "final_residual_rel": final_res,
                    "elapsed_s": round(total_elapsed, 4),
                    "F_net_N": round(float(final_state["F_net_N"]), 4),
                    "tsfc_total_tank_kg_N_h": round(float(final_state["tsfc_total_tank_kg_N_h"]), 6),
                },
                actor="fast_pipeline",
                state_sha256=final_state.state_sha256,
            )
            self._ledger.record(
                "GATE_EVALUATION",
                {
                    "overall_verdict": final_report.overall_verdict,
                    "hard_block_passed": final_report.hard_block_passed,
                    "hard_block_failed": final_report.hard_block_failed,
                    "warning_triggered": final_report.warning_triggered,
                    "report_sha256": final_report.report_sha256,
                },
                actor="deterministic_ast_gate_engine",
                state_sha256=final_state.state_sha256,
            )

        return PipelineResult(
            final_state=final_state,
            gate_report=final_report,
            iterations=tuple(iter_records),
            converged=converged,
            final_residual_rel=final_res,
            elapsed_s=total_elapsed,
            stage_timings_s=stage_timings,
            process_rss_mb=proc_rss_mb,
            process_ram_pct=proc_ram_pct,
            host_ram_pct=host_ram_pct,
            golden_regression=golden_reg,
        )


def run_fast_mda(
    initial_state: DesignState,
    graph: MasterGraph,
    *,
    gate_engine: Optional[ASTGateEngine] = None,
    golden_snapshot: Optional[JE180GoldenSnapshot] = None,
    audit_ledger: Optional[AuditLedger] = None,
    auto_scale_geometry: bool = False,
    validate_ranges: bool = True,
    policy: Optional[SolvePolicy] = None,
) -> PipelineResult:
    """Convenience functional entry point for executing the L1..L8 Fast MDA Pipeline."""
    pipeline = FastMDAPipeline(
        graph,
        gate_engine=gate_engine,
        golden_snapshot=golden_snapshot,
        audit_ledger=audit_ledger,
    )
    return pipeline.solve(
        initial_state,
        auto_scale_geometry=auto_scale_geometry,
        policy=policy,
        validate_ranges=validate_ranges,
    )
