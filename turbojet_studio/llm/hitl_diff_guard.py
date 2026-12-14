"""Human-in-the-Loop (HITL) Diff Card Guard & 63 Discrete Action Registry (`GATE-08-07`, `GATE-08-17`).

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md` & `schemas/01..08.yaml`:
  - Loads all `63` authorized discrete LLM architecture actions (`6+7+7+7+7+9+10+10`) strictly
    read-only from `docs/software_specs/schemas/01..08.yaml`.
  - Every LLM-proposed discrete architecture/material/configuration switch MUST be packaged as
    an immutable `HITLDiffCard` (`status == "PENDING_HITL"`) showing exact `old -> new` diffs
    and verified local PDF `(#ID, page)` citations.
  - Strictly prohibits LLM/agent self-approval (`llm_gate_self_approval_allowed == False`,
    `#060` p.3: LLM falsely accepted 12/13 planted faults) — ONLY an explicit human engineer
    clicking Approve (`engineer_id`) can apply a Diff Card to `DesignState`.
  - Hard-blocks ANY attempt to mutate immutable cross-subsystem safety locks (`GATE-08-04, 07, 08, 09`)
    such as `in718_rotor_allowed=True`, `ai_in_fadec_loop_allowed=True`, `llm_web_search_enabled=True`,
    or selecting `IN718` on an uncooled turbine rotor (`#064` p.27 boundary).
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource, compute_input_contract_sha256
from turbojet_studio.core.design_state import (
    DesignState,
    DesignStateValidationError,
    _discover_gate_nullable_params,
    _validate_single_value,
)
from turbojet_studio.core.master_graph_loader import MasterGraph, SUBSYSTEM_IDS
from turbojet_studio.llm.local_rag_sqlite import (
    GOVERNANCE_ONLY_PAPER_IDS,
    PROHIBITED_PAPER_IDS,
    normalize_paper_id,
)

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

EXPECTED_TOTAL_DISCRETE_ACTIONS: int = 63

# Tokens forbidden in `engineer_id` when deciding a HITL Diff Card (GATE-08-07 / #060)
_FORBIDDEN_HUMAN_ACTOR_TOKENS: Tuple[str, ...] = (
    "ai",
    "llm",
    "gemini",
    "openai",
    "gpt",
    "claude",
    "anthropic",
    "deepseek",
    "qwen",
    "mistral",
    "llama",
    "advisor",
    "agent",
    "bot",
    "auto",
    "autonomous",
    "copilot",
    "model",
    "system",
    "daemon",
    "mcp",
    "script",
    "robot",
    "machine",
    "caller",
)

# Immutable safety-lock parameters and their ONLY permitted invariant values (GATE-07-01/04/08/13, GATE-08-04/06/07/08/09)
IMMUTABLE_SAFETY_LOCK_VALUES: Mapping[str, Any] = MappingProxyType(
    {
        "in718_rotor_allowed": False,
        "grease_packed_thrust_bearing_allowed": False,
        "ai_in_fadec_loop_allowed": False,
        "digital_twin_enabled_ground_only": True,
        "fail_operational_enabled": True,
        "rpm_backup_emf_enabled": True,
        "test_stand_tare_correction_enabled": True,
        "dfam_hot_hollow_lattice_prohibited": True,
        "internal_lattice_or_honeycomb_used": False,
        "dfam_functional_datums_locked": True,
        "lpbf_stress_relief_on_plate_required": True,
        "wire_edm_cutoff_required": True,
        "lpbf_hip_required": True,
        "qa_ti_billet_ultrasonic_ndt_required": True,
        "ping_test_modal_cal_required": True,
        "qa_density_alone_sufficient": False,
        "lpbf_gcode_runtime_write_locked": True,
        "lpbf_machine_recal_required": True,
        "surrogate_final_physics_reverify_required": True,
        "llm_gate_self_approval_allowed": False,
        "llm_numeric_text_arithmetic_allowed": False,
        "llm_mcp_tool_schema_validation_enforced": True,
        "llm_out_of_scope_refusal_enabled": True,
        "llm_station_numbering_sae_as755_locked": True,
        "llm_rag_backend_local_only": True,
        "llm_web_search_enabled": False,
        "llm_rag_prohibited_ids_blocked": True,
        "llm_api_key_storage_mode": "os_env_or_windows_keyring_outside_repo",
        "llm_api_key_redacted_in_logs": True,
        "llm_cad_geometry_upload_blocked": True,
        "audit_trail_sha256_ledger_enabled": True,
        "remote_3d_honest_pending_enforced": True,
        "ui_data_gap_p0_badges_visible": True,
        "design_state_immutable_ssot": True,
        "mvc_solver_ui_decoupled": True,
    }
)

# Safety ceiling parameters whose gate limits can NEVER be relaxed upward by LLM diff cards
_IMMUTABLE_CEILING_PARAMS: Mapping[str, float] = MappingProxyType(
    {
        "surrogate_ood_mahalanobis_max": 3.5,
        "surrogate_gp_uq_threshold_pct": 5.0,
        "mdo_local_autonomous_iters_max": 15.0,
        "llm_max_reflection_iters": 10.0,
        "llm_max_tokens_per_session": 200000.0,
        "coupled_mda_tol_max": 0.002,
        "local_fast_pipeline_target_max_s": 2.0,
        "local_app_ram_limit_pct": 70.0,
        "ngv_throat_tol_pct": 1.5,
        "dfam_overhang_lt45_area_max_pct": 0.50,
        "qa_ping_test_modal_freq_err_max_pct": 5.0,
        "lpbf_chamber_o2_max_pct": 0.015,
        "cnc_allowance_max_m": 0.0020,
        "cfd_y_plus_max": 5.0,
        "disk_burst_muf_factor": 0.85,
        "fuel_pump_tau_max_spec_s": 0.05,
        "fuel_pump_dead_time_max_spec_s": 0.025,
        "fuel_filtration_rating_um": 15.0,
        "test_stand_loadcell_err_pct": 1.5,
    }
)

# Safety floor parameters whose gate limits can NEVER be relaxed downward by LLM diff cards
_IMMUTABLE_FLOOR_PARAMS: Mapping[str, float] = MappingProxyType(
    {
        "dfam_overhang_min_elev_deg": 45.0,
        "stator_thermal_break_m": 0.0020,
        "cnc_allowance_min_m": 0.0005,
        "dfam_min_hole_dia_self_support_m": 0.0008,
        "SM_cfd_steady_min_pct": 16.0,
        "urans_min_revolutions": 6.0,
        "rni_threshold": 0.50,
        "N_overspeed_qual_pct": 107.0,
        "goodman_kt_fillet": 1.35,
        "goodman_kt_fod": 3.0,
        "digital_twin_cycle_time_s": 0.2,
    }
)

# Gate / 3D sign-off / HITL / QA evidence fields that LLM diff cards may NEVER forge (#060, GATE-07-14, GATE-08-07/11/14)
_FORBIDDEN_FORGE_PARAMS = frozenset(
    {
        "total_hard_gates_failed_count",
        "remote_3d_gates_passed_count",
        "remote_3d_gates_pending_count",
        "remote_3d_job_queue_count",
        "remote_cfd_mass_balance_err_max_pct",
        "remote_cfd_yplus_max",
        "remote_ross_completed",
        "remote_3d_fea_completed",
        "remote_dispatch_hitl_approved",
        "llm_discrete_action_hitl_approved",
        "calculix_3d_inherent_strain_verified",
        "hil_verification_completed",
        "qa_build_plate_zero_qualified",
        "inherent_strain_cantilever_calibrated",
        "qa_ngv_coldflow_bench_verified",
        "qa_open_combustor_lightoff_verified",
        "qa_preprint_buildfile_audit_passed",
        "cad_solids_watertight_2manifold",
        "mrr_freeze_requested",
        "design_freeze_engineer_signed",
        "design_freeze_hitl_signoff_requested",
        "fadec_hotfire_signoff_requested",
        "hot_fire_readiness_requested",
        "hot_section_signoff_requested",
        "structural_3d_signoff_requested",
        "lmp_creep_data_verified",
        "pump_bench_id_completed",
        "s_duct_3d_cfd_verified",
        "fea3d_c3d10_node_order_verified",
        "fea3d_hoop_area_weighted",
        "rpm_emi_shielding_verified",
        "campbell_2x_strut_checked",
        "comp_map_3d_cfd_updated",
        "cfd_run_completed",
        "comb_cfd_run_completed",
        "turb_cfd_run_completed",
        "coupled_mda_converged",
        "coupled_mda_residual_rel",
        "system_tr_level_current",
        "llm_rag_sha256_verified_pct",
        "llm_citation_grounding_rate_pct",
        "llm_ontology_rag_kappa_min",
        "master_graph_subsystems_loaded",
        "master_graph_validation_errors",
        "master_graph_validation_warnings",
        "master_graph_bus_vars_synced_count",
        "master_graph_pdf_coverage_pct",
        "job_bundle_manifest_sha256_verified",
        "job_bundle_import_allowlist_enforced",
        "job_bundle_template_drift_max_pct",
        "remote_ssh_api_tls_mfa_enforced",
        "surrogate_ood_mahalanobis_dist",
        "surrogate_gp_uq_rel_std_pct",
        "surrogate_cv_nrmse_pct",
        "surrogate_conformal_coverage_pct",
        "surrogate_hf_lf_correlation_r",
        "golden_je180_tests_passed_count",
        "golden_je180_thrust_drift_pct",
        "golden_je180_tsfc_drift_pct",
    }
)


class HITLPolicyViolationError(PermissionError):
    """Raised when a proposed diff violates safety locks, prohibited actions, or the 63-action contract."""


class HITLSelfApprovalError(PermissionError):
    """Raised when an LLM/agent/bot attempts to approve or reject a HITL Diff Card (GATE-08-07)."""


class HITLStaleStateError(RuntimeError):
    """Raised when attempting to apply a Diff Card whose `base_state_sha256` no longer matches state."""


@dataclass(frozen=True, slots=True)
class DiscreteActionSpec:
    """Single authorized discrete LLM action loaded from `schemas/01..08.yaml` (63 total)."""

    action_id: str          # e.g. "ACT-01-01" .. "ACT-08-10"
    subsystem_id: str
    index_in_subsystem: int
    trigger: str
    action_description: str
    evidence_ids: Tuple[str, ...]
    default_patch: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def action_text(self) -> str:
        return self.action_description


@dataclass(frozen=True, slots=True)
class ParameterDiffEntry:
    """Single parameter `old -> new` transition inside a HITL Diff Card."""

    name: str
    old_value: Any
    new_value: Any
    unit: str
    optimization_role: str


@dataclass(frozen=True, slots=True)
class DiffCitation:
    """Verified PDF citation attached to a HITL Diff Card."""

    paper_id: str
    page: int
    snippet: str = ""
    sha256_verified: bool = True

    def label(self) -> str:
        return f"#{self.paper_id} p.{self.page}"


@dataclass(frozen=True, slots=True)
class HITLDiffCard:
    """Immutable Human-in-the-Loop Diff Card requiring explicit engineer Approve/Reject."""

    card_id: str
    action_id: str
    subsystem_id: str
    action_summary: str
    rationale: str
    base_state_sha256: str
    changes: Tuple[ParameterDiffEntry, ...]
    citations: Tuple[DiffCitation, ...]
    citation_grounding_rate_pct: float
    proposed_by: str
    created_utc: str
    status: str  # "PENDING_HITL" | "APPROVED" | "REJECTED" | "SUPERSEDED"
    decided_by: Optional[str]
    decided_utc: Optional[str]
    decision_note: str
    card_sha256: str
    what_if_preview: Optional[Mapping[str, Any]] = None
    solve_policy: Optional[SolvePolicy] = None
    auto_scale_geometry: Optional[bool] = None
    source: ParameterSource = ParameterSource.USER
    input_contract_sha256: Optional[str] = None

    def parameter_updates_dict(self) -> Dict[str, Any]:
        return {c.name: c.new_value for c in self.changes}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "card_id": self.card_id,
            "action_id": self.action_id,
            "subsystem_id": self.subsystem_id,
            "action_summary": self.action_summary,
            "rationale": self.rationale,
            "base_state_sha256": self.base_state_sha256,
            "input_contract_sha256": self.input_contract_sha256,
            "source": self.source.value,
            "auto_scale_geometry": self.auto_scale_geometry,
            "solve_policy": _policy_dict(self.solve_policy),
            "changes": [
                {
                    "name": c.name,
                    "old_value": c.old_value,
                    "new_value": c.new_value,
                    "unit": c.unit,
                    "optimization_role": c.optimization_role,
                }
                for c in self.changes
            ],
            "citations": [
                {
                    "paper_id": ci.paper_id,
                    "page": ci.page,
                    "snippet": ci.snippet,
                    "sha256_verified": ci.sha256_verified,
                }
                for ci in self.citations
            ],
            "citation_grounding_rate_pct": self.citation_grounding_rate_pct,
            "proposed_by": self.proposed_by,
            "created_utc": self.created_utc,
            "status": self.status,
            "decided_by": self.decided_by,
            "decided_utc": self.decided_utc,
            "decision_note": self.decision_note,
            "card_sha256": self.card_sha256,
            "what_if_preview": dict(self.what_if_preview) if self.what_if_preview is not None else None,
        }


@dataclass(frozen=True, slots=True)
class HITLDecisionOutcome:
    """Result returned after an engineer clicks Approve or Reject on a Diff Card."""

    card: HITLDiffCard
    applied: bool
    new_state: DesignState
    gate_report: GateReport


# Curated concrete parameter patches for representative discrete switches across 01..08
# Every enum/value is verified 1-to-1 against schemas/01..08.yaml & master_parameter_graph.yaml
_DEFAULT_ACTION_PATCHES: Mapping[str, Mapping[str, Any]] = MappingProxyType(
    {
        "ACT-01-01": MappingProxyType({"comp_impeller_material": "Ti-6Al-4V_forged_CNC"}),
        "ACT-01-02": MappingProxyType({"turbine_rotor_material": "MAR_M247_cast_HIP"}),
        "ACT-01-03": MappingProxyType({"cht_coupling_enabled": True, "stator_thermal_break_m": 0.0025}),
        "ACT-01-04": MappingProxyType({"bearing_lube_fuel_frac": 0.025}),
        "ACT-01-05": MappingProxyType({"comp_impeller_type": "mixed_flow", "comp_diffuser_type": "crossover_vaned"}),
        "ACT-02-01": MappingProxyType({"comp_impeller_type": "mixed_flow", "comp_diffuser_type": "crossover_vaned"}),
        "ACT-02-03": MappingProxyType({"backsweep_deg": -50.0}),
        "ACT-02-04": MappingProxyType({"comp_diffuser_type": "pipe"}),
        "ACT-02-05": MappingProxyType({"comp_impeller_material": "Ti-6Al-4V_forged_CNC"}),
        "ACT-03-01": MappingProxyType({"fuel_injection_type": "vaporizer_plain_bore"}),
        "ACT-04-01": MappingProxyType({"turbine_arch_type": "radial_inflow_1stage"}),
        "ACT-04-02": MappingProxyType({"turbine_arch_type": "axial_1stage"}),
        "ACT-04-05": MappingProxyType({"turbine_rotor_material": "MAR_M247_cast_HIP"}),
        "ACT-05-01": MappingProxyType({"turbine_disk_hub_type": "solid_cob_bolted_stub"}),
        "ACT-05-02": MappingProxyType({"bearing_arch_type": "hybrid_ceramic_angular_contact_2brg"}),
        "ACT-05-04": MappingProxyType({"stator_thermal_break_m": 0.0025}),
        "ACT-06-01": MappingProxyType({"s_duct_vortex_generators_enabled": True}),
        "ACT-06-02": MappingProxyType({"fuel_pump_arch_type": "bldc_gear_close_coupled"}),
        "ACT-08-01": MappingProxyType({"coupled_mda_relaxation_omega": 0.45}),
        "ACT-08-02": MappingProxyType({"surrogate_model_type": "none_direct_physics_only"}),
        "ACT-08-04": MappingProxyType({"viewport_3d_backend": "qt3d_lightweight_fallback"}),
    }
)


_ACTION_CATALOG_CACHE_LOCK = threading.Lock()
_ACTION_CATALOG_CACHE: Dict[
    Path,
    Tuple[Tuple[Tuple[int, int], ...], Tuple[DiscreteActionSpec, ...], Tuple[str, ...]],
] = {}


def load_discrete_action_catalog(
    repo_root: Path,
) -> Tuple[Tuple[DiscreteActionSpec, ...], Tuple[str, ...]]:
    """Read-only loader extracting all 63 `llm_discrete_actions` & prohibited rules from `01..08.yaml`."""
    root = Path(repo_root).resolve()
    schemas_dir = root / "docs" / "software_specs" / "schemas"
    schema_paths = tuple(schemas_dir / f"{sub_id}.yaml" for sub_id in SUBSYSTEM_IDS)
    fingerprint = tuple(
        (st.st_mtime_ns, st.st_size) for st in (p.stat() for p in schema_paths)
    )
    with _ACTION_CATALOG_CACHE_LOCK:
        cached = _ACTION_CATALOG_CACHE.get(root)
        if cached is not None and cached[0] == fingerprint:
            return cached[1], cached[2]

    actions: List[DiscreteActionSpec] = []
    prohibited: List[str] = []

    for sub_id, path in zip(SUBSYSTEM_IDS, schema_paths):
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
        contract = doc.get("ai_optimization_contract", {}) if isinstance(doc, dict) else {}
        sub_prefix = sub_id.split("_", 1)[0]
        for idx, item in enumerate(contract.get("llm_discrete_actions", []), 1):
            ev_ids = tuple(normalize_paper_id(str(e)) for e in item.get("evidence_ids", []))
            aid = f"ACT-{sub_prefix}-{idx:02d}"
            actions.append(
                DiscreteActionSpec(
                    action_id=aid,
                    subsystem_id=sub_id,
                    index_in_subsystem=idx,
                    trigger=str(item.get("trigger", "")),
                    action_description=str(item.get("action", "")),
                    evidence_ids=ev_ids,
                    default_patch=_DEFAULT_ACTION_PATCHES.get(aid, MappingProxyType({})),
                )
            )
        for p_item in contract.get("prohibited_llm_actions", []):
            prohibited.append(str(p_item))

    if len(actions) != EXPECTED_TOTAL_DISCRETE_ACTIONS:
        raise RuntimeError(
            f"Expected {EXPECTED_TOTAL_DISCRETE_ACTIONS} discrete LLM actions across schemas 01..08, "
            f"found {len(actions)}"
        )
    res_actions = tuple(actions)
    res_prohibited = tuple(prohibited)
    with _ACTION_CATALOG_CACHE_LOCK:
        _ACTION_CATALOG_CACHE[root] = (fingerprint, res_actions, res_prohibited)
    return res_actions, res_prohibited


def _assert_human_engineer_actor(engineer_id: str) -> str:
    if not isinstance(engineer_id, str) or not engineer_id.strip():
        raise HITLSelfApprovalError("HITL decision requires a non-empty human engineer_id.")
    clean = engineer_id.strip()
    low = clean.lower()
    # Reject exact or token matches to LLM/agent/bot names (#060, GATE-08-07)
    tokens = [t for t in low.replace("-", "_").replace(":", "_").replace(" ", "_").split("_") if t]
    if low in ("ai", "llm", "system") or any(tok in _FORBIDDEN_HUMAN_ACTOR_TOKENS for tok in tokens):
        raise HITLSelfApprovalError(
            f"GATE-08-07 violation: automated/LLM actor '{clean}' is strictly prohibited "
            "from approving or rejecting HITL Diff Cards (#060 p.3)."
        )
    if any(
        bad in low
        for bad in ("llm", "gemini", "openai", "gpt", "claude", "anthropic", "deepseek", "advisor", "agent")
    ):
        raise HITLSelfApprovalError(
            f"GATE-08-07 violation: automated/LLM actor '{clean}' is strictly prohibited "
            "from approving or rejecting HITL Diff Cards (#060 p.3)."
        )
    return clean


def diff_source_overrides(
    updates: Mapping[str, Any], source: ParameterSource, policy: Optional[SolvePolicy],
) -> Dict[str, ParameterSource]:
    """Separate interpolated seeds and system bookkeeping from the input contract."""
    overrides = {}
    if source == ParameterSource.MISSION and policy is not None:
        overrides = dict.fromkeys(updates.keys() - policy.locked_keys, ParameterSource.AUTO_SIZING)
    if "llm_discrete_action_hitl_approved" in updates:
        overrides["llm_discrete_action_hitl_approved"] = ParameterSource.UNKNOWN
    return overrides


def _policy_dict(policy: Optional[SolvePolicy]) -> Optional[dict]:
    if policy is None:
        return None
    return {
        "locked_keys": sorted(policy.locked_keys),
        "optimizer_keys": sorted(policy.optimizer_keys),
        "allow_auto_sizing": policy.allow_auto_sizing,
    }


def _compute_card_sha256(
    *,
    action_id: str,
    base_state_sha256: str,
    changes: Sequence[ParameterDiffEntry],
    rationale: str,
    citations: Sequence[DiffCitation],
    solve_policy: Optional[SolvePolicy],
    auto_scale_geometry: Optional[bool],
    source: ParameterSource,
    input_contract_sha256: str,
) -> str:
    body = {
        "action_id": action_id,
        "base_state_sha256": base_state_sha256,
        "changes": [{"name": c.name, "old": c.old_value, "new": c.new_value} for c in changes],
        "rationale": rationale,
        "citations": [{"id": ci.paper_id, "page": ci.page} for ci in citations],
    }
    if solve_policy is not None:
        body.update(solve_policy=_policy_dict(solve_policy), auto_scale_geometry=auto_scale_geometry,
                    source=source.value, input_contract_sha256=input_contract_sha256)
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class HITLDiffGuard:
    """Enforces 63-action catalog governance and mandatory human Approve/Reject for all LLM proposals."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        gate_engine: Optional[ASTGateEngine] = None,
        audit_ledger: Optional[AuditLedger] = None,
    ) -> None:
        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._ledger = audit_ledger
        self._nullable_names = _discover_gate_nullable_params(graph)
        self._actions, self._prohibited_rules = load_discrete_action_catalog(graph.repo_root)
        self._actions_by_id: Dict[str, DiscreteActionSpec] = {a.action_id: a for a in self._actions}
        self._cards: Dict[str, HITLDiffCard] = {}
        self._card_seq: int = 0
        self._lock = threading.RLock()

    @property
    def catalog(self) -> Tuple[DiscreteActionSpec, ...]:
        return self._actions

    @property
    def catalog_size(self) -> int:
        return len(self._actions)

    @property
    def prohibited_rules(self) -> Tuple[str, ...]:
        return self._prohibited_rules

    def get_action(self, action_id: str) -> DiscreteActionSpec:
        if action_id not in self._actions_by_id:
            raise HITLPolicyViolationError(
                f"Unknown discrete action_id '{action_id}': must be one of the "
                f"{EXPECTED_TOTAL_DISCRETE_ACTIONS} cataloged actions (ACT-01-01..ACT-08-10)."
            )
        return self._actions_by_id[action_id]

    def get_card(self, card_id: str) -> HITLDiffCard:
        with self._lock:
            if card_id not in self._cards:
                raise KeyError(f"Unknown HITL Diff Card ID: {card_id!r}")
            return self._cards[card_id]

    def pending_cards(self) -> Tuple[HITLDiffCard, ...]:
        with self._lock:
            return tuple(c for c in self._cards.values() if c.status == "PENDING_HITL")

    def all_cards(self) -> Tuple[HITLDiffCard, ...]:
        with self._lock:
            return tuple(self._cards.values())

    def validate_proposed_updates(self, updates: Mapping[str, Any]) -> None:
        """Fail-closed check blocking immutable safety-lock tampering & forbidden gate forgery."""
        if not updates:
            raise HITLPolicyViolationError("Diff Card must specify at least one parameter update.")

        for pname, new_val in updates.items():
            if pname not in self._graph.parameters:
                raise HITLPolicyViolationError(f"Unknown parameter '{pname}' not in 690-param MasterGraph.")

            if pname in _FORBIDDEN_FORGE_PARAMS:
                raise HITLPolicyViolationError(
                    f"GATE-08-07 / #060 hard block: LLM Diff Card cannot modify verification/gate "
                    f"evidence field '{pname}'."
                )

            if pname in IMMUTABLE_SAFETY_LOCK_VALUES:
                expected = IMMUTABLE_SAFETY_LOCK_VALUES[pname]
                if new_val != expected:
                    raise HITLPolicyViolationError(
                        f"GATE-08-04/07/08/09 hard block: immutable safety lock '{pname}' "
                        f"cannot be changed to {new_val!r} (locked invariant: {expected!r})."
                    )

            if pname in _IMMUTABLE_CEILING_PARAMS:
                lim = _IMMUTABLE_CEILING_PARAMS[pname]
                if (
                    isinstance(new_val, bool)
                    or not isinstance(new_val, (int, float))
                    or not math.isfinite(float(new_val))
                    or float(new_val) <= 0.0
                    or float(new_val) > lim
                ):
                    raise HITLPolicyViolationError(
                        f"GATE-07/08 hard block: safety ceiling '{pname}' must lie in (0, {lim}] (got {new_val!r})."
                    )

            if pname in _IMMUTABLE_FLOOR_PARAMS:
                flr = _IMMUTABLE_FLOOR_PARAMS[pname]
                if (
                    isinstance(new_val, bool)
                    or not isinstance(new_val, (int, float))
                    or not math.isfinite(float(new_val))
                    or float(new_val) < flr
                ):
                    raise HITLPolicyViolationError(
                        f"GATE-07/08 hard block: safety floor '{pname}' cannot be relaxed below {flr} (got {new_val!r})."
                    )

            # #064 p.27 boundary: block IN718 on uncooled micro-turbojet turbine rotor
            if pname == "turbine_rotor_material" and isinstance(new_val, str) and "718" in new_val.upper():
                raise HITLPolicyViolationError(
                    f"GATE-04-09 / GATE-08-04 hard block: IN718 ('{new_val}') is strictly prohibited "
                    "on uncooled micro-turbojet turbine rotors (#064 Table 3 cooled-blade boundary)."
                )

            spec = self._graph.parameters[pname]
            if spec.optimization_role == "computed_state":
                raise HITLPolicyViolationError(
                    f"GATE-08-07 / #060 hard block: LLM Diff Card cannot directly overwrite "
                    f"solver-computed output parameter '{pname}' (optimization_role='computed_state')."
                )

            # Strictly validate type, finite float, enum membership, and MasterGraph valid_range
            err = _validate_single_value(
                spec,
                new_val,
                nullable_names=self._nullable_names,
                validate_ranges=True,
            )
            if err is not None:
                raise HITLPolicyViolationError(f"Invalid parameter update in Diff Card: {err}")

    def propose_diff_card(
        self,
        *,
        action_id: str,
        current_state: DesignState,
        parameter_updates: Mapping[str, Any],
        rationale: str,
        citations: Sequence[DiffCitation],
        citation_grounding_rate_pct: float = 100.0,
        proposed_by: str = "cloud_llm_advisor",
        what_if_preview: Optional[Mapping[str, Any]] = None,
        solve_policy: Optional[SolvePolicy] = None,
        auto_scale_geometry: Optional[bool] = None,
        source: ParameterSource = ParameterSource.USER,
    ) -> HITLDiffCard:
        """Create a PENDING_HITL Diff Card without mutating `DesignState`."""
        action = self.get_action(action_id)
        self.validate_proposed_updates(parameter_updates)
        if solve_policy and (solve_policy.optimizer_keys or
                             not solve_policy.locked_keys.issubset(parameter_updates)):
            raise HITLPolicyViolationError("A Diff Card can lock only its validated parameter changes.")
        contract = compute_input_contract_sha256(current_state)

        if not citations:
            raise HITLPolicyViolationError(
                "GATE-08-07 hard block: HITL Diff Card requires at least one verified local PDF citation (#ID, page)."
            )
        if isinstance(citation_grounding_rate_pct, bool) or float(citation_grounding_rate_pct) < 95.0:
            raise HITLPolicyViolationError(
                f"GATE-08-07 hard block: citation_grounding_rate_pct={citation_grounding_rate_pct} < 95.0%."
            )

        # Reject citations from #032 / #099 (and #072 on non-08 aero/sizing subsystems)
        for cit in citations:
            pid = normalize_paper_id(cit.paper_id)
            if pid in PROHIBITED_PAPER_IDS:
                raise HITLPolicyViolationError(
                    f"GATE-08-08 hard block: Diff Card cites prohibited source #{pid}."
                )
            if pid in GOVERNANCE_ONLY_PAPER_IDS and not action.subsystem_id.startswith("08_"):
                raise HITLPolicyViolationError(
                    f"GATE-08-08 hard block: Diff Card for {action.subsystem_id} cites #072 "
                    "(Mars landing ideation pilot has 0 turbojet aero/sizing data)."
                )
            if not cit.sha256_verified:
                raise HITLPolicyViolationError(
                    f"GATE-08-08 hard block: Diff Card citation #{pid} p.{cit.page} is not SHA-256 verified."
                )

        # Dry-validate parameter updates against DesignState immutability/type contract
        try:
            _ = current_state.with_updates(
                parameter_updates,
                graph=self._graph,
                provenance="hitl_dry_validation",
                validate_ranges=False,
            )
        except DesignStateValidationError as exc:
            raise HITLPolicyViolationError(f"Invalid parameter update in Diff Card: {exc}") from exc

        changes: List[ParameterDiffEntry] = []
        for pname in sorted(parameter_updates.keys()):
            spec = self._graph.parameters[pname]
            changes.append(
                ParameterDiffEntry(
                    name=pname,
                    old_value=current_state[pname],
                    new_value=parameter_updates[pname],
                    unit=spec.unit,
                    optimization_role=spec.optimization_role,
                )
            )

        with self._lock:
            self._card_seq += 1
            card_id = f"DIFF-{self._card_seq:04d}"
            now_utc = datetime.now(timezone.utc).isoformat()
            card_sha = _compute_card_sha256(
                action_id=action.action_id,
                base_state_sha256=current_state.state_sha256,
                solve_policy=solve_policy,
                auto_scale_geometry=auto_scale_geometry,
                source=source,
                input_contract_sha256=contract,
                changes=changes,
                rationale=rationale,
                citations=citations,
            )
            card = HITLDiffCard(
                card_id=card_id,
                action_id=action.action_id,
                subsystem_id=action.subsystem_id,
                action_summary=action.action_description,
                rationale=rationale.strip(),
                base_state_sha256=current_state.state_sha256,
                solve_policy=solve_policy,
                auto_scale_geometry=auto_scale_geometry,
                source=source,
                input_contract_sha256=contract,
                changes=tuple(changes),
                citations=tuple(citations),
                citation_grounding_rate_pct=round(float(citation_grounding_rate_pct), 2),
                proposed_by=str(proposed_by),
                created_utc=now_utc,
                status="PENDING_HITL",
                decided_by=None,
                decided_utc=None,
                decision_note="",
                card_sha256=card_sha,
                what_if_preview=(
                    MappingProxyType(dict(what_if_preview)) if what_if_preview is not None else None
                ),
            )
            self._cards[card_id] = card

        if self._ledger is not None:
            self._ledger.record(
                "HITL_DIFF_PROPOSED",
                {
                    "card_id": card.card_id,
                    "action_id": card.action_id,
                    "subsystem_id": card.subsystem_id,
                    "changed_params": [c.name for c in card.changes],
                    "citations": [ci.label() for ci in card.citations],
                    "status": card.status,
                    "card_sha256": card.card_sha256,
                },
                actor=str(proposed_by),
                state_sha256=current_state.state_sha256,
            )
        return card

    def approve(
        self,
        card_id: str,
        *,
        current_state: DesignState,
        engineer_id: str,
        note: str = "",
    ) -> HITLDecisionOutcome:
        """Apply a PENDING_HITL Diff Card strictly upon explicit human engineer approval."""
        human = _assert_human_engineer_actor(engineer_id)
        with self._lock:
            card = self.get_card(card_id)
            if card.status != "PENDING_HITL":
                raise HITLPolicyViolationError(
                    f"HITL Diff Card {card_id} is not pending (current status={card.status!r})."
                )
            if (card.base_state_sha256 != current_state.state_sha256 or
                    card.input_contract_sha256 != compute_input_contract_sha256(current_state)):
                superseded = replace(
                    card,
                    status="SUPERSEDED",
                    decided_by=f"engineer:{human}",
                    decided_utc=datetime.now(timezone.utc).isoformat(),
                    decision_note="DesignState changed after Diff Card was proposed",
                )
                self._cards[card_id] = superseded
                raise HITLStaleStateError(
                    f"HITL Diff Card {card_id} is stale (values or input contract changed). "
                    "Re-propose against current state."
                )

            updates = card.parameter_updates_dict()
            self.validate_proposed_updates(updates)
            updates["llm_discrete_action_hitl_approved"] = True

            new_state = apply_parameter_updates(
                current_state, updates, source=card.source, writer="HITLDiffGuard.approve",
                lock_keys=card.solve_policy.locked_keys if card.solve_policy else (),
                source_overrides=diff_source_overrides(updates, card.source, card.solve_policy),
                graph=self._graph,
                provenance=f"hitl_approved_{card.action_id}",
                validate_ranges=False,
            )
            # Authoritative deterministic gate evaluation retains exclusive veto power (#060)
            gate_report = self._gate_engine.evaluate_all(new_state)

            decided_utc = datetime.now(timezone.utc).isoformat()
            approved_card = replace(
                card,
                status="APPROVED",
                decided_by=f"engineer:{human}",
                decided_utc=decided_utc,
                decision_note=note.strip(),
            )
            self._cards[card_id] = approved_card

        if self._ledger is not None:
            self._ledger.record(
                "HITL_DIFF_APPROVED",
                {
                    "card_id": approved_card.card_id,
                    "action_id": approved_card.action_id,
                    "engineer_id": human,
                    "note": approved_card.decision_note,
                    "applied_changes": {c.name: c.new_value for c in approved_card.changes},
                    "card_sha256": approved_card.card_sha256,
                },
                actor=f"engineer:{human}",
                state_sha256=new_state.state_sha256,
            )
            self._ledger.record(
                "GATE_EVALUATION",
                {
                    "trigger": f"hitl_diff_approved:{approved_card.card_id}",
                    "overall_verdict": gate_report.overall_verdict,
                    "hard_block_passed": gate_report.hard_block_passed,
                    "hard_block_failed": gate_report.hard_block_failed,
                    "report_sha256": gate_report.report_sha256,
                },
                actor="deterministic_ast_gate_engine",
                state_sha256=new_state.state_sha256,
            )

        return HITLDecisionOutcome(
            card=approved_card,
            applied=True,
            new_state=new_state,
            gate_report=gate_report,
        )

    def reject(
        self,
        card_id: str,
        *,
        current_state: DesignState,
        engineer_id: str,
        reason: str = "",
    ) -> HITLDecisionOutcome:
        """Reject a PENDING_HITL Diff Card strictly by human engineer (leaves DesignState unchanged)."""
        human = _assert_human_engineer_actor(engineer_id)
        with self._lock:
            card = self.get_card(card_id)
            if card.status != "PENDING_HITL":
                raise HITLPolicyViolationError(
                    f"HITL Diff Card {card_id} is not pending (current status={card.status!r})."
                )
            decided_utc = datetime.now(timezone.utc).isoformat()
            rejected_card = replace(
                card,
                status="REJECTED",
                decided_by=f"engineer:{human}",
                decided_utc=decided_utc,
                decision_note=reason.strip(),
            )
            self._cards[card_id] = rejected_card
        gate_report = self._gate_engine.evaluate_all(current_state)

        if self._ledger is not None:
            self._ledger.record(
                "HITL_DIFF_REJECTED",
                {
                    "card_id": rejected_card.card_id,
                    "action_id": rejected_card.action_id,
                    "engineer_id": human,
                    "reason": rejected_card.decision_note,
                    "card_sha256": rejected_card.card_sha256,
                },
                actor=f"engineer:{human}",
                state_sha256=current_state.state_sha256,
            )

        return HITLDecisionOutcome(
            card=rejected_card,
            applied=False,
            new_state=current_state,
            gate_report=gate_report,
        )
