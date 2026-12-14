"""Distinct legacy snapshot and mission-driven initialization paths."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping, Optional

from .ast_gate_engine import VERIFICATION_EVIDENCE_EXCLUSION_KEYS
from .design_draft import DesignDraft, DesignMode
from .design_state import DesignState, DesignStateValidationError, _discover_gate_nullable_params, _validate_single_value
from .input_normalization import normalize_parameter_updates
from .master_graph_loader import MasterGraph, load_master_graph
from .mission_spec import MissionSpec
from .parameter_policy import SolvePolicy
from .parameter_provenance import ParameterOrigin, ParameterSource

if TYPE_CHECKING:
    from ..solvers.fast_pipeline import FastMDAPipeline
    from ..solvers.je180_golden_adapter import JE180GoldenSnapshot


def mission_inputs(mission: MissionSpec) -> dict:
    values = {"F_sls_target_N": mission.sls_thrust_target_N, "fuel_type": mission.fuel_type}
    if mission.od_max_m is not None:
        values["OD_max_m"] = mission.od_max_m
    pt = mission.sizing_point
    values.update(alt_m=pt.altitude_m, M0=pt.mach, delta_T_isa_K=pt.delta_isa_K)
    if pt.required_thrust_N is not None:
        values["F_sls_target_N"] = pt.required_thrust_N
    return values


# Explicit engineering assumptions for initial iteration, distinct from evidence and
# from geometry computed by PreliminarySizingEngine. SI unless encoded in the key.
def _cycle_estimates(thrust: float) -> dict:
    import math
    size = math.log(thrust / 20) / math.log(100)
    return dict(PR_c=2.55 + 2.25 * size, Tt4_K=1070 + 165 * size,
                cht_coupling_enabled=thrust < 300,
                turbine_arch_type="radial_inflow_1stage" if thrust <= 60 else "axial_1stage",
                shaft_architecture=("solid_shaft_small_micro" if thrust <= 100
                                    else "hollow_drum_straddle_compressor"),
                eta_c_is=0.76, eta_t_is=0.82, eta_b=0.96, eta_m=0.98,
                pi_inlet=0.99, nozzle_discharge_coeff=0.98, nozzle_eff=0.97,
                tailpipe_pt_recovery=1.0, combustor_dp_frac=0.05, dP_diff_dump_frac=0.008)


_ASSUMPTIONS = dict(
    comp_diffuser_type="crossover_vaned", comp_impeller_type="mixed_flow",
    comp_impeller_material="Ti-6Al-4V_forged_CNC",
    comp_diffuser_mfg_route="LPBF_IN718_monolith_CNC_finish",
    ngv_material="IN718_LPBF_short_life_static", surrogate_model_type="none_direct_physics_only",
    M1_axial=0.55, cone_angle_deg=72., comp_cone_angle_deg=72., backsweep_deg=-46.,
    VGR_meridional=1.065, splitter_le_meridional_frac=0.35, impeller_le_lean_deg=0.,
    surface_roughness_imp_Ra_um=1.6, surface_roughness_diff_Ra_um=12.,
    inlet_lip_contraction_ratio=1.25, s_duct_area_ratio_A2_A1=1.1,
    s_duct_length_to_d1_ratio=3., s_duct_offset_to_d1_ratio=0.,
    s_duct_turn_angle_half_deg=18., bleed_comp_seal_leak_frac=0.005,
    bleed_rear_bearing_frac=0.008, secondary_air_bleed_frac=0.025,
    dP_liner_frac=0.042, Cd_liner_hole=0.62, combustor_heat_loss_frac=0.03,
    fuel_lhv_J_kg=43.1e6, fuel_smoke_point_mm=25., fuel_kin_viscosity_m2_s=1.8e-6,
    liner_wall_thickness_m=0.0012, vaporizer_wall_m=0.001, am_backside_fin_height_m=0.,
    swirler_angle_deg=55., swirler_hub_outer_ratio=0.42, swirler_vane_count=10,
    air_split_dilution_jets_pct=32., air_split_dome_cooling_pct=4.,
    air_split_inner_film_pct=10., air_split_outer_film_pct=15.,
    air_split_primary_jets_pct=17., air_split_secondary_jets_pct=12.,
    air_split_snout_swirler_pct=10., n_exhaust_struts=3, alpha5_exit_swirl_deg=-10.,
    K_taper_blade=0.65, zweifel_ngv=0.85, zweifel_rotor=0.85,
    turb_disk_bore_radius_m=0., turb_operating_speed_pct=100., turb_mission_life_target_h=5.,
    turb_surface_roughness_Ra_um=3.2, turb_rim_seal_purge_frac=0.012,
    nozzle_conv_half_angle_deg=12., nozzle_velocity_coeff_Cv=0.985, ejector_lobe_count=0,
    N_overspeed_qual_pct=107., N_idle_pct=50., N_hard_fuel_cut_pct=108.5,
    iso1940_balance_grade="G2_5_prod_G1_0_target",
    bearing_inner_race_curvature_fi=0.52, bearing_lube_fuel_frac=0.03,
    mount_stiffness_radial_N_m=8e6, mount_damping_radial_Ns_m=450.,
    oring_radial_squeeze_pct=12., stator_thermal_break_m=0.0025,
    t_ground_start_target_max_s=7., start_lightoff_N_pct=15., start_starter_cutoff_N_pct=38.,
    fuel_pump_dead_time_s=0., fuel_pump_dead_time_max_spec_s=0.025,
    fuel_pump_tau_s=0.035, fuel_pump_tau_max_spec_s=0.05, fuel_line_length_m=0.15,
    fuel_pump_max_dp_Pa=600000., fuel_filtration_rating_um=10., far_combustor_idle=0.015,
    egt_probe_count=4, egt_thermocouple_tau_s=0.3, fadec_loop_dt_ms=5.,
    fail_op_rate_limit_onset_pct=96., fail_op_ramp_96_to_100_s=0.7,
    fail_operational_enabled=True, rpm_backup_emf_enabled=True,
    test_stand_loadcell_err_pct=0.5, test_stand_tare_correction_enabled=True, windmill_altitude_max_m=0.,
    coupled_mda_relaxation_omega=0.7, coupled_mda_max_iters=25, coupled_mda_tol_max=0.002,
    mdo_objective_weight_mass=0.25, mdo_objective_weight_margin=0.2,
    mdo_objective_weight_tsfc=0.35, mdo_objective_weight_part_count=0.2,
    mdo_local_autonomous_iters_max=10, mdo_pareto_population_size=80, mdo_pareto_generations_max=60,
    gdt_surface_ra_as_printed_in718_um=12., gdt_surface_ra_bearing_bore_um=0.8,
    dfam_min_wall_thickness_m=0.001, dfam_min_hole_dia_self_support_m=0.0015,
    dfam_overhang_min_elev_deg=45., am_blade_overhang_max_deg=0., lpbf_monolith_count=3,
    lpbf_build_xy_m=0.25, lpbf_build_z_m=0.3, hybrid_cnc_datum_count=8,
    ngv_throat_tol_pct=1.5, lpbf_chamber_o2_max_pct=0.01,
    lpbf_layer_thickness_um=40., lpbf_scan_speed_m_s=0.95, lpbf_laser_power_W=280.,
    lpbf_hatch_spacing_um=100., lpbf_scan_rotation_deg=67., lpbf_baseplate_preheat_C=120.,
    cnc_allowance_min_m=0.0006, cnc_allowance_max_m=0.0015,
    cnc_allowance_bearing_bore_m=0.0012, cnc_allowance_shroud_flange_m=0.001,
    local_fast_pipeline_target_max_s=2., local_app_ram_limit_pct=65.,
    digital_twin_cycle_time_s=1., llm_max_reflection_iters=5, llm_max_tokens_per_session=150000,
    llm_rag_top_k_chunks=8, llm_ontology_rag_kappa_min=0.6, remote_job_timeout_s=7200,
    surrogate_active_learning_max_hf_budget=200, surrogate_active_learning_pretrain_n=50,
    qa_ping_test_modal_freq_err_max_pct=5.,
    rni_threshold=0.5, disk_burst_muf_factor=0.85, goodman_kt_fillet=1.35, goodman_kt_fod=3.0,
    zero_rub_min_clearance_m=0.00012, cfd_y_plus_max=1., SM_cfd_steady_min_pct=16.,
    urans_min_revolutions=8, dfam_max_horz_bore_unteardrop_m=0.008, dfam_overhang_lt45_area_max_pct=0.5,
    surrogate_ood_mahalanobis_max=3., surrogate_gp_uq_threshold_pct=5.,
)


_RESET = VERIFICATION_EVIDENCE_EXCLUSION_KEYS | {
    "remote_dispatch_hitl_approved", "design_freeze_hitl_signoff_requested",
    "design_freeze_engineer_signed", "llm_discrete_action_hitl_approved",
    "open_atm_ignition_rig_passed", "hot_fire_readiness_requested",
    "suppressed_inlet_cfd_calibrated", "rpm_emi_shielding_verified",
    "coupled_mda_converged", "qa_preprint_buildfile_audit_passed",
    "turb_fea_pnorm_sf", "remote_cfd_mass_balance_err_max_pct", "remote_cfd_yplus_max",
}
_COUNTERS = dict(remote_3d_gates_passed_count=0, remote_3d_gates_pending_count=7,
                 remote_3d_job_queue_count=7, system_tr_level_current=1,
                 golden_je180_tests_passed_count=0, mdo_local_autonomous_iters_used=0,
                 total_hard_gates_failed_count=0)


class DesignFactory:
    __slots__ = ("graph",)

    def __init__(self, graph: Optional[MasterGraph] = None):
        self.graph = graph or load_master_graph()

    def from_je180(self, golden_snapshot: Optional[JE180GoldenSnapshot] = None) -> DesignState:
        from ..solvers.je180_golden_adapter import build_je180_seed_state
        return build_je180_seed_state(self.graph, golden_snapshot)

    def _validate(self, inputs: Mapping[str, Any]) -> dict:
        normalized = normalize_parameter_updates(inputs, graph=self.graph)
        nullable = _discover_gate_nullable_params(self.graph)
        for key, value in normalized.items():
            spec = self.graph.parameters.get(key)
            if not spec:
                raise DesignStateValidationError(f"Unknown parameter {key}")
            if key in _RESET or key in _COUNTERS or (
                spec.kind == "constant" and value != spec.je180_golden_value
            ):
                raise DesignStateValidationError(f"Protected configuration or evidence: {key}")
            error = _validate_single_value(spec, value, nullable_names=nullable, validate_ranges=True)
            if error:
                raise DesignStateValidationError(error)
        return normalized

    def from_mission(self, mission: MissionSpec, *, extra_inputs: Optional[Mapping[str, Any]] = None,
                     lock_mission_constraints: bool = True) -> DesignDraft:
        required = mission_inputs(mission)
        inputs = self._validate({**required, **(extra_inputs or {})})
        locks = frozenset(required) if lock_mission_constraints else frozenset()
        if any(inputs[k] != required[k] for k in locks):
            raise ValueError("Input conflicts with locked mission constraint")
        return DesignDraft(mission, inputs=inputs, locks=locks,
                           unresolved=frozenset(self.graph.parameters.keys() - inputs.keys()))

    def _initial_values(self, thrust: float) -> tuple[dict, set[str]]:
        values = {**_ASSUMPTIONS, **_COUNTERS, **_cycle_estimates(thrust)}
        values.update(master_graph_subsystems_loaded=len(self.graph.loaded_subsystems),
                      master_graph_unique_params_count=len(self.graph.parameters),
                      master_graph_bus_vars_synced_count=len(self.graph.canonical_bus_vars),
                      total_hard_gates_count=len(self.graph.hard_block_gates))
        unresolved = set()
        nullable = _discover_gate_nullable_params(self.graph)
        for key, spec in self.graph.parameters.items():
            if key in values:
                continue
            if key in _RESET:
                values[key] = None if key in nullable else False
            elif spec.kind == "constant":
                # Fixed software and safety policy only.
                values[key] = spec.je180_golden_value
            elif spec.kind in ("input", "design_var"):
                if spec.allowed_values:
                    values[key] = spec.allowed_values[0]
                elif spec.unit == "bool":
                    values[key] = False
                elif spec.is_nullable:
                    values[key] = None
                else:
                    values[key] = sum(spec.valid_range) / 2
            else:
                # Fixed-width DesignState requires finite storage before iteration zero.
                # Mark these slots UNKNOWN until a solver actually writes them.
                unresolved.add(key)
                if key in nullable:
                    values[key] = None
                elif spec.unit == "bool":
                    values[key] = False
                else:
                    lo, hi = spec.valid_range
                    values[key] = lo if spec.owner_subsystem.startswith("08_") else (lo + hi) / 2
        values["coupled_mda_residual_rel"] = self.graph.parameters["coupled_mda_residual_rel"].valid_range[1]
        return values, unresolved

    def materialize(self, draft: DesignDraft, *, pipeline: Optional[FastMDAPipeline] = None,
                    run_initial_mda: bool = False) -> DesignState:
        missing = draft.missing_mandatory_requirements()
        if missing:
            raise ValueError("Missing mandatory requirements: " + ", ".join(missing))
        if draft.mode != DesignMode.BLANK_SHEET:
            raise ValueError("Use from_je180() for legacy projects")
        inputs = self._validate(draft.inputs)
        required = mission_inputs(draft.mission)
        if any(inputs[k] != required[k] for k in draft.locks.intersection(required)):
            raise ValueError("Input conflicts with locked mission constraint")
        if pipeline is None:
            from ..solvers.fast_pipeline import FastMDAPipeline
            pipeline = FastMDAPipeline(self.graph)
        if draft.unresolved != self.graph.parameters.keys() - inputs.keys():
            raise ValueError("Draft does not match the MasterGraph")
        values, unresolved = self._initial_values(inputs["F_sls_target_N"])
        values.update(inputs)
        aux = dict(design_mode=draft.mode.value, mission_spec=draft.mission.to_dict(),
                   mission_envelope=draft.mission.envelope.to_dict())
        initial = DesignState.create(values, graph=self.graph, auxiliary_context=aux)
        geometry = pipeline.propose_geometry_seed(initial, SolvePolicy(locked_keys=frozenset(inputs)))
        values.update(geometry)
        repo = pipeline.catalog_repository
        parts,summary,_ = repo.resolve(values,inputs.keys())
        values.update(parts)
        aux.update(catalog_sha256=repo.catalog_sha256,catalog_summary=summary)
        from ..solvers.preliminary_sizing import packaging_warnings
        aux["sizing_warnings"] = packaging_warnings(values)
        aux["computed_L_zones"] = [values[k] for k in ("L_pz_m", "L_sz_m", "L_dz_m")]
        unresolved.difference_update(geometry)
        records = {}
        for k in self.graph.parameters:
            source = ParameterSource.AUTO_SIZING
            if k in inputs:
                source = (ParameterSource.MISSION if k in required and inputs[k] == required[k]
                          else ParameterSource.USER)
            elif k in parts:
                source = ParameterSource.CATALOG
            elif k in unresolved:
                source = ParameterSource.UNKNOWN
            writer = "unresolved" if source == ParameterSource.UNKNOWN else "DesignFactory"
            if source == ParameterSource.CATALOG:
                writer = "CatalogRepository"
            records[k] = ParameterOrigin(source, writer, 0, k in draft.locks).pack()
        aux["parameter_origins"] = records
        state = DesignState.create(values, graph=self.graph, auxiliary_context=aux, provenance="blank_sheet")
        if run_initial_mda:
            return pipeline.solve(state, auto_scale_geometry=True,
                                  policy=SolvePolicy(locked_keys=draft.locks)).final_state
        return state
