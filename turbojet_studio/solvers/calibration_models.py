"""Efficiency offsets in fractions. Uncertainties are in efficiency percentage points."""
from dataclasses import asdict, dataclass
from enum import Enum
from math import sqrt
from typing import Mapping, Protocol

from .compressor_diffuser_1d import size_compressor_diffuser_stage, sutherland_viscosity
from .turbine_hot_1d import size_axial_turbine_1d


class CalibrationSource(str, Enum):
    LEGACY_JE180 = "legacy_je180"
    ANALYTICAL_CORRELATION = "analytical_correlation"
    CFD_CALIBRATED = "cfd_calibrated"
    RIG_CALIBRATED = "rig_calibrated"


@dataclass(frozen=True, slots=True)
class CalibrationEvaluation:
    source: CalibrationSource
    eta_c_offset: float
    eta_t_offset: float
    in_applicability_domain: bool
    uncertainty_eta_pts: float | None
    terms: Mapping[str, float]

    def metadata(self):
        return dict(asdict(self), source=self.source.value, experimentally_calibrated=False)


class CalibrationModel(Protocol):
    def evaluate(self, values: Mapping) -> CalibrationEvaluation: ...


class LegacyJE180Calibration:
    def __init__(self, graph):
        # Calibrate conservative 1D-to-engine 3D-loss offset once against exact EQ-02-01..17 solver
        # at the JE-180 baseline (~1.6 pts, inside #006 p.14 1.2 pt .. #007 p.104 2.4 pt band)
        ref_comp = size_compressor_diffuser_stage(
            mdot=float(graph.parameters["mdot_air_kg_s"].je180_golden_value),
            T_t1=float(graph.parameters["Tt2_K"].je180_golden_value),
            P_t1=float(graph.parameters["Pt2_Pa"].je180_golden_value),
            PR_stage=float(graph.parameters["PR_c"].je180_golden_value),
            eta_target=float(graph.parameters["eta_c_is"].je180_golden_value),
            D2=float(graph.parameters["D2_imp_m"].je180_golden_value),
            D1h=float(graph.parameters["D1h_imp_m"].je180_golden_value),
            M1_axial=float(graph.parameters["M1_axial"].je180_golden_value),
            cone_angle_deg=float(graph.parameters["cone_angle_deg"].je180_golden_value),
            backsweep_deg=float(graph.parameters["backsweep_deg"].je180_golden_value),
            Z_main=int(graph.parameters["Z_imp_main"].je180_golden_value),
            Z_split=int(graph.parameters["Z_imp_splitter"].je180_golden_value),
            VGR_meridional=float(graph.parameters["VGR_meridional"].je180_golden_value),
            Z_diff=int(graph.parameters["Z_diff_vanes"].je180_golden_value),
            diffuser_vane_length_LB_m=float(graph.parameters["diffuser_vane_length_LB_m"].je180_golden_value),
            tip_clearance_m=float(graph.parameters["tip_clearance_hot_m"].je180_golden_value),
            surface_roughness_imp_Ra_um=float(graph.parameters["surface_roughness_imp_Ra_um"].je180_golden_value),
            surface_roughness_diff_Ra_um=float(graph.parameters["surface_roughness_diff_Ra_um"].je180_golden_value),
            comp_diffuser_type=str(graph.parameters["comp_diffuser_type"].je180_golden_value),
            D_case_max_m=0.208,
        )
        self._eta_c_cal_offset = (
            float(ref_comp["loss_breakdown_1d"]["eta_predicted_1d_meanline"])
            - float(graph.parameters["eta_c_is"].je180_golden_value)
        )
        # Calibrate conservative 1D-to-engine 3D-loss offset once against exact EQ-04-01..07 axial solver
        # at the JE-180 baseline (~1.29 pts 3D endwall/fillet/purge margin, well inside GATE-04-13 +/-2.5 pts)
        ref_turb = size_axial_turbine_1d(
            mdot_t=float(graph.parameters["mdot_turb_kg_s"].je180_golden_value),
            far=float(graph.parameters["far_combustor"].je180_golden_value),
            T_t4=float(graph.parameters["Tt4_K"].je180_golden_value),
            P_t4=float(graph.parameters["Pt4_Pa"].je180_golden_value),
            T_t5=float(graph.parameters["Tt5_K"].je180_golden_value),
            P_t5=float(graph.parameters["Pt5_Pa"].je180_golden_value),
            T_t3=float(graph.parameters["Tt3_K"].je180_golden_value),
            W_t=float(graph.parameters["W_t_W"].je180_golden_value),
            eta_t_hot=float(graph.parameters["eta_t_is"].je180_golden_value),
            N_rpm=float(graph.parameters["N_des_rpm"].je180_golden_value),
            D_mean=float(graph.parameters["D_turb_mean_m"].je180_golden_value),
            M5_abs_target=float(graph.parameters["M5_abs_exit"].je180_golden_value),
            alpha5_deg=float(graph.parameters["alpha5_exit_swirl_deg"].je180_golden_value),
            Z_ngv=int(graph.parameters["Z_ngv_vanes"].je180_golden_value),
            Z_rotor=int(graph.parameters["Z_rotor_blades"].je180_golden_value),
            zweifel_ngv=float(graph.parameters["zweifel_ngv"].je180_golden_value),
            zweifel_rotor=float(graph.parameters["zweifel_rotor"].je180_golden_value),
            K_taper_blade=float(graph.parameters["K_taper_blade"].je180_golden_value),
            turb_tip_clearance_hot_m=float(graph.parameters["turb_tip_clearance_hot_m"].je180_golden_value),
            turb_surface_roughness_Ra_um=float(graph.parameters["turb_surface_roughness_Ra_um"].je180_golden_value),
            blade_te_thickness_m=float(graph.parameters["blade_te_thickness_m"].je180_golden_value),
            turbine_rotor_material=str(graph.parameters["turbine_rotor_material"].je180_golden_value),
            pattern_factor_otdf=float(graph.parameters["pattern_factor_otdf"].je180_golden_value),
            radial_profile_factor_rtdf=float(graph.parameters["radial_profile_factor_rtdf"].je180_golden_value),
            Q_ht_turb_W=0.0,
            fuel_type=str(graph.parameters["fuel_type"].je180_golden_value),
            turb_disk_bore_radius_m=float(graph.parameters["turb_disk_bore_radius_m"].je180_golden_value),
        )
        self._eta_t_cal_offset_axial = (
            float(ref_turb["flat_si"]["eta_t_is_1d_pred"])
            - float(graph.parameters["eta_t_is"].je180_golden_value)
        )
        # Fixed Glassman RTD radial loss stack already matches #020/#021/#108 within +/-1.2 pts
        self._eta_t_cal_offset_radial = 0.005

    def evaluate(self, values):
        axial = values["turbine_arch_type"] == "axial_1stage"
        return CalibrationEvaluation(CalibrationSource.LEGACY_JE180, self._eta_c_cal_offset,
                                     self._eta_t_cal_offset_axial if axial else self._eta_t_cal_offset_radial,
                                     axial, None, {})


class Analytical3DMarginCalibration:
    """Screening priors only. Bounds and uncertainty allowances are engineering assumptions."""

    def evaluate(self, values):
        d = values["D2_imp_m"]
        t = values["Tt2_K"]
        rho = values["Pt2_Pa"] / (287.05 * t)
        speed = sqrt(max(1., values["W_c_W"] / values["mdot_air_kg_s"]) / 0.65)
        re = rho * speed * d / sutherland_viscosity(t)
        low_re = 0.006 * max(0., (4e6 / re) ** 0.25 - 1)
        axial = values["turbine_arch_type"] == "axial_1stage"
        span = max(0.001, 0.12 * (values["D_turb_mean_m"] if axial else d))
        fillet = 0.025 * values["blade_root_fillet_m"] / span
        endwall = 0.007 if axial else 0.003
        leakage = 0.25 * values["bleed_comp_seal_leak_frac"]
        purge = 0.3 * values["turb_rim_seal_purge_frac"]
        valid = (2e5 <= re <= 1.2e7 and 2 <= values["PR_c"] <= 5.5
                 and 950 <= values["Tt4_K"] <= 1350 and fillet < 0.008)
        return CalibrationEvaluation(
            CalibrationSource.ANALYTICAL_CORRELATION, 0.012 + leakage + low_re,
            endwall + fillet + purge + low_re, valid, 2.5 if valid else 5.,
            dict(Re2=re, low_re=low_re, endwall=endwall, fillet=fillet,
                 compressor_endwall=0.012, purge=purge, leakage=leakage))
