"""DesignState -> reproducible mesh. This module is never called from Fast MDA."""
from hashlib import sha256
import json
from types import MappingProxyType
from ..core.design_draft import DesignMode
from ..core.ast_gate_engine import compute_design_physics_sha256
from ..core.verification_status import default_verification_graph
from ..solvers.throughflow import solve_engine_throughflow
from .assembly_builder import build_parts, SPECS
from .geometry_model import GeometryAssembly, GeometryFidelity
from .geometry_validation import validate
from .layout import make_layout

VERSION = "m3.1"
FIELDS = """D1h_imp_m D1t_imp_m D2_imp_m D3_diff_le_m D4_diff_max_m b2_imp_m
axial_length_imp_m backsweep_deg cone_angle_deg Z_imp_main Z_imp_splitter
comp_diffuser_type Z_diff_vanes comp_tip_cl_cold_exit_m comp_tip_cl_cold_inducer_m
OD_max_m D_case_in_m D_liner_in_m D_liner_out_m D_shaft_tunnel_m liner_wall_thickness_m
L_pz_m L_sz_m L_dz_m n_injectors fuel_injection_type vaporizer_tube_id_m vaporizer_wall_m
slinger_orifice_dia_m shaft_architecture shaft_hollow_od_m shaft_wall_thickness_m
bearing_bore_d_m bearing_outer_D_m shaft_bearing_span_m stator_thermal_break_m
turbine_arch_type Z_rotor_blades Z_ngv_vanes rad_D4_tip_m rad_b4_inlet_m rad_OD_casing_m
rad_D5_exducer_tip_over_D4 rad_D5_hub_over_tip rad_backface_scallop_ratio
D4_turb_hub_m D4_turb_tip_m D5_turb_tip_m D5_turb_hub_m D_turb_shroud_od_m
L_turb_stage_m cx_ngv_m cx_rotor_m turb_tip_cl_cold_radial_m n_exhaust_struts
A9_geom_m2 nozzle_conv_half_angle_deg dfam_min_wall_thickness_m""".split()


def geometry_digest(state, flow, fidelity):
    rows = [[(x.inlet.r, x.outlet.r, x.wrap_angle_deg, x.beta_blade_in_deg,
              x.beta_blade_out_deg, x.thickness_m) for x in row] for row in
            (flow.impeller, flow.diffuser, flow.ngv, flow.rotor)]
    data = (VERSION, fidelity, [p[0] for p in SPECS], {k:state[k] for k in FIELDS}, rows)
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def physics_digest(state, graph):
    return compute_design_physics_sha256(state, graph or default_verification_graph())


class GeometryBuilder:
    @staticmethod
    def build(state, *, graph=None, throughflow=None, fidelity=GeometryFidelity.PREVIEW):
        fidelity = GeometryFidelity(fidelity)
        flow = throughflow or solve_engine_throughflow(state, graph)
        if fidelity != GeometryFidelity.PREVIEW and not (
                flow.valid_for_cad and flow.converged and state["coupled_mda_converged"]):
            raise ValueError("PREVIEW only: invalid throughflow or unconverged MDA")
        if not (flow.impeller and flow.ngv and flow.rotor):
            raise ValueError(f"PREVIEW unavailable without blade sections: {flow.blocking_reasons}")
        layout = make_layout(state)
        parts = build_parts(state, layout, flow, list(GeometryFidelity).index(fidelity)+1)
        validation = validate(state, layout, parts, flow)
        if validation.is_preview_only and fidelity != GeometryFidelity.PREVIEW:
            raise ValueError(f"PREVIEW only: {validation.blocking_reasons}")
        return GeometryAssembly(physics_digest(state, graph), geometry_digest(state, flow, fidelity),
                                fidelity, DesignMode(state.auxiliary_context.get("design_mode", "legacy_je180")),
                                layout, MappingProxyType(parts), validation)
