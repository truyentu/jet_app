"""Shared constraints and ownership checks for global and local search."""
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType
from typing import Mapping

from ..core.mission_spec import MissionSpec
from ..solvers.fast_pipeline import PipelineResult


def filter_active_architecture_vars(state, design_vars):
    axial = state["turbine_arch_type"] == "axial_1stage"
    duct = state["inlet_arch_type"] in ("s_duct_submerged", "flush_naca_missile")
    inactive = {"s_duct_turn_angle_half_deg", "impeller_te_rake_deg", "impeller_le_lean_deg",
                "splitter_le_meridional_frac", "mdo_pareto_population_size", "mdo_pareto_generations_max"}
    if not axial:
        # Exit swirl still feeds nozzle losses. M5 is an output of the radial stage.
        inactive.update(("zweifel_rotor", "zweifel_ngv", "K_taper_blade", "D_turb_mean_m", "M5_abs_exit"))
    if state["comp_diffuser_type"] != "pipe":
        inactive.add("pipe_diffuser_div_angle_2theta_deg")
    if state["comp_diffuser_type"] == "vaneless":
        inactive.add("diffuser_vane_length_LB_m")
    if state["shaft_architecture"] == "solid_shaft_small_micro":
        inactive.add("shaft_hollow_id_m")
    if duct:
        inactive.add("inlet_lip_contraction_ratio")
    if state["fuel_injection_type"] != "rotary_slinger":
        inactive.add("slinger_orifice_dia_m")
    return tuple(k for k in design_vars if k not in inactive
                 and not (axial and k.startswith("rad_"))
                 and not (not duct and k.startswith("s_duct_")))


def initial_coordinate(graph, state, key):
    # Architecture switches can activate a previously null design parameter.
    return float(state[key]) if state[key] is not None else sum(graph.parameters[key].valid_range)/2


def mission_violations(state):
    aux = state.auxiliary_context
    if not aux.get("mission_spec"):
        return {}
    mission = MissionSpec.from_dict(aux["mission_spec"])
    violations = {}
    if mission.dry_mass_max_kg is not None:
        mass = state["engine_dry_mass_total_kg"]
        if mass > mission.dry_mass_max_kg:
            violations["dry_mass_max_kg"] = (mass - mission.dry_mass_max_kg)/mission.dry_mass_max_kg
    if mission.od_max_m is not None:
        od = max(state["OD_max_m"], state["D_case_in_m"], state["D2_imp_m"],
                 state["D4_diff_max_m"], state["rad_OD_casing_m"] or 0.,
                 state["D_turb_shroud_od_m"] if state["turbine_arch_type"] == "axial_1stage" else 0.)
        if od > mission.od_max_m:
            violations["od_max_m"] = (od - mission.od_max_m)/mission.od_max_m
    results = aux.get("mission_points_results", {})
    for point in mission.verification_points:
        row = results.get(point.point_id, {})
        thrust = row.get("net_thrust_N")
        required = point.required_thrust_N
        if (not row.get("converged") or row.get("out_of_domain", True)
                or thrust is None or not isfinite(thrust) or row.get("residual_norm", 1.) >= 1e-4):
            violations["point:" + point.point_id] = 1.
        elif required is not None and thrust < required:
            violations["thrust:" + point.point_id] = (required - thrust)/max(1., required)
    return violations


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    requested_values: Mapping[str, float]
    result: PipelineResult

    def __post_init__(self):
        object.__setattr__(self, "requested_values", MappingProxyType(dict(self.requested_values)))
        for key, requested in self.requested_values.items():
            actual = self.result.final_state[key]
            if actual is None or not abs(requested - actual) <= 1e-12:
                raise ValueError(f"MDA overwrote active variable {key}: {requested} -> {actual}")

    @property
    def active_design_vars(self):
        return tuple(self.requested_values)

    @property
    def mission_violations(self):
        return mission_violations(self.result.final_state)

    @property
    def constraint_violation(self):
        return (float(self.result.gate_report.hard_block_failed) + (0. if self.result.converged else 0.5)
                + sum(self.mission_violations.values()))

    @property
    def feasible(self):
        return self.constraint_violation == 0.
