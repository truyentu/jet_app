"""Versioned screening policy. Never accepts worker outputs."""
from dataclasses import dataclass
from ..core.design_draft import DesignMode
from ..core.mission_spec import MissionSpec


@dataclass(frozen=True, slots=True)
class LegacyJE180ContractProfile:
    sls_thrust_N: tuple = (670., 890.)
    config: str = "configs/solver_contracts.yaml"


def band(value, tolerance):
    return [value * (1 - tolerance), value * (1 + tolerance)]


@dataclass(frozen=True, slots=True)
class MissionContractProfile:
    state: object
    mission: MissionSpec

    def to_dict(self):
        s, m = self.state, self.mission
        if s.auxiliary_context.get("design_mode") != DesignMode.BLANK_SHEET.value:
            raise ValueError("Mission contract requires BLANK_SHEET")
        if s["F_sls_target_N"] != m.sls_thrust_target_N:
            raise ValueError("Mission and DesignState thrust mismatch")
        rotors = {}
        for part, blades, orders in (
            ("impeller_mixed_flow", s["Z_imp_main"], [s["Z_diff_vanes"]]),
            ("turbine_rotor_blisk", s["Z_rotor_blades"],
             [s["Z_ngv_vanes"], s["n_exhaust_struts"], 2*s["n_exhaust_struts"]]),
        ):
            # Fold traveling waves into the first cyclic sector of the rotor.
            eo = sorted({int(x) for x in orders if x > 0})
            if not eo:
                raise ValueError("No excitation orders for " + part)
            rotors[part] = [dict(eo=x, nd=int(min(x % blades, (-x) % blades))) for x in eo]
        return dict(
            profile="MissionContractProfile", policy_version=1,
            sls_thrust_N=band(s["F_sls_target_N"], .10),
            mission_thrust_N={p.point_id: band(p.required_thrust_N, .10)
                              for p in m.operating_points if p.required_thrust_N is not None},
            PR_c=band(s["PR_c"], .10), eta_c_min=s["eta_c_is"]-.03,
            eta_t_min=s["eta_t_is"]-.03,
            cfd=dict(residual_max=1e-5, mass_err_pct=.3, energy_err_pct=.5,
                     y_plus_max=5., skewness_max=.85, orthogonality_min=.15,
                     gci_pct=1., grid_delta_eta_pts=.5),
            fea=dict(rotors=rotors, rpm=s["N_des_rpm"], overspeed_pct=107,
                     min_elements=1000, max_aspect_ratio=10., stress_delta_pct=5.,
                     frequency_delta_pct=2., campbell_margin_pct=15.,
                     min_burst_ratio=1.2, min_goodman_MPa=68.95,
                     min_creep_h=max(15., s["turb_mission_life_target_h"])),
            ross=dict(margin_pct=20., log_dec_min=.10, max_op_pp_um=15.))
