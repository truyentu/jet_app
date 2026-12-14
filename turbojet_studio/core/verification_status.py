"""Evidence overlay on deterministic AST verdicts. No mutation or re-solving."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from types import MappingProxyType
from typing import Mapping, Tuple

from .ast_gate_engine import GateReport, compute_design_physics_sha256
from .design_state import DesignState
from .master_graph_loader import MasterGraph, load_master_graph


@lru_cache(maxsize=1)
def default_verification_graph() -> MasterGraph:
    """Lazy fallback for legacy consumers without a controller-owned graph."""
    return load_master_graph()


class EvidenceStatus(str, Enum):
    NOT_EVALUATED = "not_evaluated"
    PASS_PRELIMINARY = "pass_preliminary"
    PENDING_VERIFICATION = "pending_verification"
    PASS_VERIFIED = "pass_verified"
    FAIL = "fail"
    STALE = "stale"


class EngineeringLevel(str, Enum):
    UNSOLVED = "unsolved"
    PRELIMINARY = "preliminary"
    PARTIAL_VERIFIED = "partial_verified"
    VERIFIED = "verified"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class GateEvidence:
    gate_id: str
    status: EvidenceStatus
    reason: str
    severity: str
    ast_status: str


@dataclass(frozen=True, slots=True)
class VerificationSummary:
    gates: Mapping[str, GateEvidence]
    counts: Mapping[EvidenceStatus, int]
    verified_3d_gates_count: int
    stale_3d: bool
    rejected_3d: bool
    hil_verified: bool
    build_plate_zero_verified: bool
    physical_testing_status: EvidenceStatus
    engineering_level: EngineeringLevel
    manufacturing_ready: bool
    design_freeze_ready: bool
    blocking_reasons: Tuple[str, ...]
    technical_blockers: Tuple[str, ...]

    def by_id(self, gate_id: str) -> GateEvidence:
        return self.gates[gate_id]

    @property
    def headline(self) -> str:
        status = "STALE" if self.stale_3d else "REJECTED" if self.rejected_3d else "VERIFIED"
        return (f"{self.engineering_level.name} | CAE {self.verified_3d_gates_count}/7 {status}"
                f" | Design Freeze: {'READY' if self.design_freeze_ready else 'BLOCKED'}")

    def to_dict(self) -> dict:
        return dict(engineering_level=self.engineering_level.value,
                    counts={k.value: v for k, v in self.counts.items()},
                    verified_3d_gates_count=self.verified_3d_gates_count, total_3d_gates=7,
                    stale_3d=self.stale_3d, rejected_3d=self.rejected_3d,
                    hil_verified=self.hil_verified, build_plate_zero_verified=self.build_plate_zero_verified,
                    physical_testing_status=self.physical_testing_status.value,
                    design_freeze_ready=self.design_freeze_ready, manufacturing_ready=self.manufacturing_ready,
                    blocking_reasons=list(self.blocking_reasons), technical_blockers=list(self.technical_blockers),
                    gates={gid: dict(status=e.status.value, reason=e.reason,
                                     severity=e.severity, ast_status=e.ast_status)
                           for gid, e in self.gates.items()})


# Match the actual names collected by the AST compiler, including null checks
# and short-circuited operands. Aggregate counters never prove a solver ran.
_REMOTE = {
    "G3_1_step_brep_check": ("STEP BRepCheck", "cad_solids_watertight_2manifold"),
    "G4_1_compressor_3d_cfd": ("SU2 Comp CFD", "cfd_run_completed"),
    "G4_2_combustor_3d_reacting_cfd": ("OpenFOAM Comb CFD", "comb_cfd_run_completed"),
    "G4_3_turbine_3d_cfd_cht": ("Turbine CFD/CHT", "turb_cfd_run_completed"),
    "G4_4_3d_fea_campbell_creep": ("CalculiX 3D FEA", "remote_3d_fea_completed"),
    "G4_5_ross_timoshenko": ("ROSS", "remote_ross_completed"),
    "G5_1_inlet_nozzle_3d_cfd": ("Inlet/nozzle CFD", "s_duct_3d_cfd_verified"),
}
_DEPENDENCIES = {
    "cad_solids_watertight_2manifold": "STEP BRepCheck",
    "cfd_run_completed": "SU2 Comp CFD",
    "comb_cfd_run_completed": "OpenFOAM Comb CFD",
    "turb_cfd_run_completed": "Turbine CFD/CHT",
    "turb_cfd_ngv_throat_err_pct": "NGV throat CFD",
    "fea3d_min_burst_ratio": "CalculiX 3D FEA",
    "fea3d_min_goodman_MPa": "CalculiX 3D FEA",
    "campbell_imp_eo_margin_pct": "CalculiX 3D FEA",
    "ross_min_rigid_margin_pct": "ROSS",
    "ross_min_log_dec_107pct": "ROSS",
    "calculix_3d_inherent_strain_verified": "CalculiX Inherent Strain",
    "hil_verification_completed": "HIL",
    "qa_build_plate_zero_qualified": "Build Plate #0",
    "inherent_strain_cantilever_calibrated": "Cantilever calibration",
    "qa_ngv_coldflow_bench_verified": "NGV cold-flow bench",
    "qa_open_combustor_lightoff_verified": "Combustor light-off bench",
    "open_atm_ignition_rig_passed": "Ignition rig",
    "remote_3d_gates_pending_count": "7 CAE contracts",
    "design_freeze_hitl_signoff_requested": "Engineer HITL",
    "mrr_freeze_requested": "MRR request",
}


def effective_remote_status(state, verification, gate_id, reported):
    """Only show a verified PASS for current, individually corroborated evidence."""
    if reported != "PASS":
        return reported
    if verification.stale_3d:
        return "STALE"
    audit = state.auxiliary_context.get("remote_3d_contract_audit") or {}
    digest = audit.get("verified_design_physics_sha256") or state.auxiliary_context.get("verified_design_physics_sha256")
    return "PASS" if digest and state[_REMOTE[gate_id][1]] else "PENDING_VERIFICATION"


def evaluate_verification_status(state: DesignState, gate_report: GateReport,
                                 graph: MasterGraph) -> VerificationSummary:
    if gate_report.state_sha256 != state.state_sha256:
        raise ValueError("GateReport does not belong to this DesignState")
    aux = state.auxiliary_context
    audit = aux.get("remote_3d_contract_audit") or {}
    if not isinstance(audit, Mapping):
        raise ValueError("Invalid remote_3d_contract_audit")
    digest = audit.get("verified_design_physics_sha256") or aux.get("verified_design_physics_sha256")
    stale = bool(digest and digest != compute_design_physics_sha256(state, graph))
    identity = audit.get("job_identity")
    if identity:
        from .parameter_provenance import compute_input_contract_sha256
        stale = stale or identity.get("input_contract_sha256") != compute_input_contract_sha256(state)
    stale = stale or bool(not digest and aux.get("invalidated_verification_sha256"))
    current = bool(digest and not stale)
    contracts = audit.get("gates", {})
    if not isinstance(contracts, Mapping) or not all(isinstance(c, Mapping) for c in contracts.values()):
        raise ValueError("Invalid remote contract gates")
    rejected = bool(audit.get("rejected_count") or audit.get("overall_contract_verdict") == "REJECT"
                    or any(item.get("status") == "REJECT" for item in contracts.values()))
    solved = bool(state["coupled_mda_converged"] and aux.get("envelope"))
    passed = {r.gate_id for r in gate_report.results if r.passed}
    available = {}
    for gid, (label, flag) in _REMOTE.items():
        # A baseline CAD boolean alone is not a G3.1 audit.
        audited = contracts.get(gid, {}).get("status") == "PASS"
        available[label] = bool(current and state[flag] and (audited or (not contracts and (
            label != "STEP BRepCheck" or state["remote_3d_gates_passed_count"] == 7))))
    count = sum(available.values())
    all_remote = (count == 7 and not rejected and state["remote_3d_job_queue_count"] == 7
                  and state["remote_3d_gates_pending_count"] == 0 and state["remote_3d_gates_passed_count"] == 7)
    hil = current and state["hil_verification_completed"] and "GATE-06-13" in passed
    plate = current and state["qa_build_plate_zero_qualified"] and {
        "GATE-07-10", "GATE-07-11", "GATE-07-12"
    }.issubset(passed)
    physical = EvidenceStatus.PENDING_VERIFICATION
    if stale:
        physical = EvidenceStatus.STALE
    elif hil and plate:
        physical = EvidenceStatus.PASS_VERIFIED
    elif current and ((state["hil_verification_completed"] and not hil)
                      or (state["qa_build_plate_zero_qualified"] and not plate)):
        physical = EvidenceStatus.FAIL

    signed = state["design_freeze_hitl_signoff_requested"] and state["design_freeze_engineer_signed"]
    strain = (available["CalculiX 3D FEA"] and state["calculix_3d_inherent_strain_verified"]
              and state["pato_crack_index_mssi_max"] is not None and "GATE-07-09" in passed)
    available.update({
        "7 CAE contracts": all_remote, "CalculiX Inherent Strain": strain,
        "NGV throat CFD": available["Turbine CFD/CHT"] and state["turb_cfd_ngv_throat_err_pct"] is not None,
        "HIL": hil, "Build Plate #0": plate,
        "MRR request": state["mrr_freeze_requested"],
        "Creep data": current and state["lmp_creep_data_verified"],
        "Pump bench": current and state["pump_bench_id_completed"],
        "Inlet calibration": current and state["suppressed_inlet_cfd_calibrated"],
    })
    for flag in ("open_atm_ignition_rig_passed", "qa_ngv_coldflow_bench_verified",
                 "qa_open_combustor_lightoff_verified", "inherent_strain_cantilever_calibrated"):
        available[_DEPENDENCIES[flag]] = current and state[flag]

    blockers = []
    if not solved:
        blockers.append("MDA / envelope incomplete")
    if stale:
        blockers.append("STALE physics SHA-256")
    elif not current:
        blockers.append("Missing verified_design_physics_sha256")
    if rejected:
        blockers.append("Rejected CAE contract")
    if count < 7:
        blockers.append(f"CAE {count}/7 verified. Missing " + ", ".join(k for k, _ in _REMOTE.values() if not available[k]))
    elif not all_remote:
        blockers.append("Inconsistent CAE queue")
    if not strain:
        blockers.append("CalculiX Inherent Strain")
    if not available["NGV throat CFD"]:
        blockers.append("NGV throat CFD")
    if {r.gate_id for r in gate_report.results} != graph.gates_by_id.keys():
        blockers.append("Incomplete gate report")
    if not hil:
        blockers.append("HIL")
    if not plate:
        blockers.append("Build Plate #0")
    if not state["remote_dispatch_hitl_approved"]:
        blockers.append("Remote dispatch HITL")
    failed = [r.gate_id for r in gate_report.failed_hard_blocks() if r.gate_id != "GATE-08-14"]
    if failed:
        blockers.append("HARD_BLOCK " + ", ".join(failed))
    technical = tuple(blockers)
    available["Engineer HITL"] = signed and not technical and gate_report.overall_verdict == "ACCEPT"
    if not signed or gate_report.overall_verdict != "ACCEPT":
        blockers.append("Design Freeze HITL approval")
    ready = not blockers
    manufacturing = ready and state["mrr_freeze_requested"] and "GATE-07-14" in passed

    gates = {}
    for res in gate_report.results:
        refs = set(res.referenced_vars)
        required = {_DEPENDENCIES[key] for key in refs.intersection(_DEPENDENCIES)}
        if "lmp_creep_data_verified" in refs and state["T_rotor_metal_max_K"] >= 1023.15:
            required.add("Creep data")
        if "suppressed_inlet_cfd_calibrated" in refs and state["suppressed_inlet_cfd_calibrated"]:
            required.add("Inlet calibration")
        if "pump_bench_id_completed" in refs and state["fadec_hotfire_signoff_requested"]:
            required.update(("Pump bench", "SU2 Comp CFD"))
            if state["inlet_arch_type"] in ("s_duct_submerged", "flush_naca_missile"):
                required.add("Inlet/nozzle CFD")
        missing = sorted(k for k in required if not available[k])
        if not solved:
            status, reason = EvidenceStatus.NOT_EVALUATED, "MDA / envelope incomplete"
        elif not res.passed or res.status == "ERROR":
            status = EvidenceStatus.FAIL
            reason = res.error_detail or res.severity
            if missing:
                reason += " / pending " + ", ".join(missing)
        elif required and stale:
            status, reason = EvidenceStatus.STALE, "Evidence belongs to a previous physics SHA-256"
        elif missing:
            status, reason = EvidenceStatus.PENDING_VERIFICATION, ", ".join(missing)
        elif required:
            status, reason = EvidenceStatus.PASS_VERIFIED, ", ".join(sorted(required))
        else:
            status, reason = EvidenceStatus.PASS_PRELIMINARY, "Local AST / Fast MDA"
        gates[res.gate_id] = GateEvidence(res.gate_id, status, reason, res.severity, res.status)
    totals = Counter(e.status for e in gates.values())
    if not solved:
        level = EngineeringLevel.UNSOLVED
    elif rejected or gate_report.hard_block_failed:
        level = EngineeringLevel.REJECTED
    elif ready:
        level = EngineeringLevel.VERIFIED
    elif count or hil or plate:
        level = EngineeringLevel.PARTIAL_VERIFIED
    else:
        level = EngineeringLevel.PRELIMINARY
    if not manufacturing:
        blockers.append("Manufacturing review GATE-07-14 (MRR and bench evidence)")
    return VerificationSummary(MappingProxyType(gates), MappingProxyType({s: totals[s] for s in EvidenceStatus}),
                               count, stale, rejected, hil, plate, physical, level, manufacturing,
                               ready, tuple(blockers), technical)
