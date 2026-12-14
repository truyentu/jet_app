"""Asynchronous MVC Application Controller decoupling Qt UI from Deterministic Solvers.

Enforces GATE-08-02 (`mvc_solver_ui_decoupled == True`, `design_state_immutable_ssot == True`):
  - Owns the immutable `MasterGraph`, `ASTGateEngine`, `JE180GoldenSnapshot`, `AuditLedger`,
    and current frozen `DesignState`.
  - Executes `FastMDAPipeline` strictly off the Qt GUI thread via `QThreadPool` + `QRunnable`.
  - Guards against stale/out-of-order async completions using a monotonic `run_id` sequence.
  - Records every state transition, MDA solve, gate verdict, and backend fallback in the
    SHA-256 hash-chained `AuditLedger` strictly on the Qt main thread (zero thread races).
"""

from __future__ import annotations

import math
import sys
import tempfile
import threading
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6 import QtCore

from turbojet_studio.core.ast_gate_engine import (
    ASTGateEngine,
    GateReport,
    build_3d_invalidation_updates,
    compute_design_physics_sha256,
)
from turbojet_studio.core.audit_ledger import AuditLedger, _assert_not_in_protected_tree, _canonical_json
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource, compute_input_contract_sha256
from turbojet_studio.core.design_draft import DesignDraft, DesignMode
from turbojet_studio.core.design_factory import DesignFactory, mission_inputs
from turbojet_studio.core.mission_spec import MissionSpec, OperatingPoint
from turbojet_studio.core.project_io import load_project, save_project
from turbojet_studio.core.verification_status import VerificationSummary, evaluate_verification_status
from turbojet_studio.core.input_normalization import normalize_parameter_updates
from turbojet_studio.core.design_state import (
    DesignState,
    DesignStateValidationError,
    _discover_gate_nullable_params,
    _validate_single_value,
)
from turbojet_studio.core.master_graph_loader import MasterGraph, load_master_graph
from turbojet_studio.llm.cloud_advisor import (
    AdvisorResponse,
    CloudLLMAdvisor,
    CloudTransportFn,
    PROVIDER_OFFLINE,
)
from turbojet_studio.llm.gate_fixer import evaluate_diff_what_if
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffCard,
    HITLDiffGuard,
    HITLPolicyViolationError,
    HITLSelfApprovalError,
    HITLStaleStateError,
)
from turbojet_studio.llm.local_rag_sqlite import LocalSQLiteRAG
from turbojet_studio.llm.privacy_filter import CloudPrivacyViolationError
from turbojet_studio.mdo.nsga2_optimizer import MDOConfig, MDOGenerationSummary, MDOResult, NSGA2Optimizer
from turbojet_studio.remote.contract_auditor import (
    ContractAuditError,
    ContractAuditReport,
    DesignFreezeReadiness,
    apply_contract_audit_to_state,
    apply_design_freeze_hitl,
    audit_3d_contracts,
    evaluate_design_freeze_readiness,
)
from turbojet_studio.remote.job_bundle_v1 import (
    JobBundleError,
    JobBundleExportResult,
    JobBundleHITLRequiredError,
    TemplateDriftAudit,
    audit_template_drift,
    export_job_bundle_v1,
)
from turbojet_studio.remote.safe_importer import (
    SafeImportResult,
    SafeImportSecurityError,
    safe_import_results_bundle,
)
from turbojet_studio.remote.ssh_worker_v1_1 import describe_v1_1_readiness
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, PipelineResult
from turbojet_studio.catalogs import DEFAULT_CATALOG
from turbojet_studio.solvers.je180_golden_adapter import (
    JE180GoldenSnapshot,
    build_je180_seed_state,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.env_probe import VALID_VIEWPORT_BACKENDS


# Curated physically sound initial seed presets spanning the full 20-2000 N envelope
THRUST_PRESETS: Mapping[float, Mapping[str, Any]] = {
    20.0: {"F_sls_target_N": 20.0, "PR_c": 2.6, "Tt4_K": 1080.0, "OD_max_m": 0.085, "alt_m": 0.0, "M0": 0.0},
    150.0: {"F_sls_target_N": 150.0, "PR_c": 3.4, "Tt4_K": 1150.0, "OD_max_m": 0.135, "alt_m": 0.0, "M0": 0.0},
    800.0: {"F_sls_target_N": 800.0, "PR_c": 4.5, "Tt4_K": 1200.0, "OD_max_m": 0.220, "alt_m": 0.0, "M0": 0.0},
    2000.0: {"F_sls_target_N": 2000.0, "PR_c": 4.8, "Tt4_K": 1240.0, "OD_max_m": 0.310, "alt_m": 0.0, "M0": 0.0},
}


@dataclass(frozen=True, slots=True)
class SolveHistoryPoint:
    run_id: int
    label: str
    F_net_N: float
    tsfc_total_kg_N_h: float
    dry_mass_kg: float
    N_des_rpm: float
    utility_score: float
    hard_block_failed: int
    overall_verdict: str
    elapsed_s: float
    state_sha256: str


@dataclass(frozen=True, slots=True)
class RemoteImportAndAuditResult:
    import_result: SafeImportResult
    audit_report: ContractAuditReport
    gate_report: GateReport
    updated_state: DesignState
    design_freeze_readiness: DesignFreezeReadiness


_GIL_GUARD_LOCK = threading.Lock()
_GIL_GUARD_DEPTH = 0
_GIL_GUARD_PREV_INTERVAL: Optional[float] = None
_WORKER_GIL_SWITCH_INTERVAL_S = 0.0005


class _CooperativeGILGuard:
    """Thread-safe ref-counted GIL switch-interval guard for QThreadPool solver workers.

    CPython's default 5 ms switch interval can starve Shiboken C++->Python Qt UI event
    dispatch on Windows while a pure-Python solver thread runs on QThreadPool. Temporarily
    lowering the switch interval to 0.5 ms strictly while solver workers are active keeps
    the Qt main event loop responsive without altering global defaults once workers finish.
    """

    def __init__(self, interval_s: float = _WORKER_GIL_SWITCH_INTERVAL_S) -> None:
        self._interval_s = float(interval_s)

    def __enter__(self) -> "_CooperativeGILGuard":
        global _GIL_GUARD_DEPTH, _GIL_GUARD_PREV_INTERVAL
        with _GIL_GUARD_LOCK:
            if _GIL_GUARD_DEPTH == 0:
                cur = sys.getswitchinterval()
                _GIL_GUARD_PREV_INTERVAL = cur
                if cur > self._interval_s:
                    sys.setswitchinterval(self._interval_s)
            _GIL_GUARD_DEPTH += 1
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        global _GIL_GUARD_DEPTH, _GIL_GUARD_PREV_INTERVAL
        with _GIL_GUARD_LOCK:
            _GIL_GUARD_DEPTH = max(0, _GIL_GUARD_DEPTH - 1)
            if _GIL_GUARD_DEPTH == 0 and _GIL_GUARD_PREV_INTERVAL is not None:
                sys.setswitchinterval(_GIL_GUARD_PREV_INTERVAL)
                _GIL_GUARD_PREV_INTERVAL = None


class _WorkerSignals(QtCore.QObject):
    started = QtCore.Signal(int, int)       # (run_id, worker_thread_ident)
    finished = QtCore.Signal(int, object, int)  # (run_id, PipelineResult, worker_thread_ident)
    failed = QtCore.Signal(int, str)        # (run_id, error_message)


class FastMDAWorker(QtCore.QRunnable):
    """QRunnable executing the deterministic L1..L8 Fast MDA Pipeline off the GUI thread."""

    def __init__(
        self,
        *,
        run_id: int,
        seed_state: DesignState,
        graph: MasterGraph,
        gate_engine: ASTGateEngine,
        golden_snapshot: Optional[JE180GoldenSnapshot],
        auto_scale_geometry: bool,
        validate_ranges: bool,
        policy: Optional[SolvePolicy] = None,
        catalog_repository=DEFAULT_CATALOG,
        calibration_model=None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _WorkerSignals()
        self._run_id = run_id
        self._seed_state = seed_state
        self._graph = graph
        self._gate_engine = gate_engine
        self._golden_snapshot = golden_snapshot
        self._auto_scale_geometry = auto_scale_geometry
        self._validate_ranges = validate_ranges
        self._policy = policy
        self._catalog = catalog_repository
        self._calibration_model = calibration_model

    @QtCore.Slot()
    def run(self) -> None:
        tid = threading.get_ident()
        self.signals.started.emit(self._run_id, tid)
        try:
            with _CooperativeGILGuard():
                pipeline = FastMDAPipeline(
                    self._graph,
                    gate_engine=self._gate_engine,
                    golden_snapshot=self._golden_snapshot,
                    catalog_repository=self._catalog,
                    calibration_model=self._calibration_model,
                    audit_ledger=None,  # Ledger appended safely on Qt main thread
                )
                result = pipeline.solve(
                    self._seed_state,
                    auto_scale_geometry=self._auto_scale_geometry,
                    validate_ranges=self._validate_ranges,
                    policy=self._policy,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=4)}"
            self.signals.failed.emit(self._run_id, detail)
            return
        self.signals.finished.emit(self._run_id, result, tid)


class _MDOWorkerSignals(QtCore.QObject):
    started = QtCore.Signal(int, int)            # (run_id, worker_thread_ident)
    progress = QtCore.Signal(int, object)        # (run_id, MDOGenerationSummary)
    finished = QtCore.Signal(int, object, int)   # (run_id, MDOResult, worker_thread_ident)
    failed = QtCore.Signal(int, str)             # (run_id, error_message)


class MDOWorker(QtCore.QRunnable):
    """QRunnable executing Feasibility-First NSGA-II + SLSQP MDO off the Qt GUI thread."""

    def __init__(
        self,
        *,
        run_id: int,
        seed_state: DesignState,
        config: MDOConfig,
        graph: MasterGraph,
        gate_engine: ASTGateEngine,
        golden_snapshot: Optional[JE180GoldenSnapshot],
        cancel_event: threading.Event,
        catalog_repository=DEFAULT_CATALOG,
        calibration_model=None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _MDOWorkerSignals()
        self._run_id = run_id
        self._seed_state = seed_state
        self._config = config
        self._graph = graph
        self._gate_engine = gate_engine
        self._golden_snapshot = golden_snapshot
        self._cancel_event = cancel_event
        self._catalog = catalog_repository
        self._calibration_model = calibration_model

    @QtCore.Slot()
    def run(self) -> None:
        tid = threading.get_ident()
        self.signals.started.emit(self._run_id, tid)
        try:
            with _CooperativeGILGuard():
                pipeline = FastMDAPipeline(
                    self._graph,
                    gate_engine=self._gate_engine,
                    golden_snapshot=self._golden_snapshot,
                    catalog_repository=self._catalog,
                    calibration_model=self._calibration_model,
                    audit_ledger=None,
                )
                optimizer = NSGA2Optimizer(
                    self._graph,
                    pipeline=pipeline,
                    gate_engine=self._gate_engine,
                    audit_ledger=None,
                )
                result = optimizer.optimize(
                    self._seed_state,
                    config=self._config,
                    progress_callback=lambda summ: self.signals.progress.emit(self._run_id, summ),
                    cancel_check=self._cancel_event.is_set,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=4)}"
            self.signals.failed.emit(self._run_id, detail)
            return
        self.signals.finished.emit(self._run_id, result, tid)


class _LLMWorkerSignals(QtCore.QObject):
    finished = QtCore.Signal(int, object)  # (query_id, AdvisorResponse)
    failed = QtCore.Signal(int, str)       # (query_id, error_message)


class LLMAdvisorWorker(QtCore.QRunnable):
    """QRunnable executing Local-RAG + Cloud/Offline Advisor off the Qt GUI thread."""

    def __init__(
        self,
        *,
        query_id: int,
        advisor: CloudLLMAdvisor,
        query: str,
        state: DesignState,
        gate_report: GateReport,
        provider: str,
        subsystem: Optional[str],
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _LLMWorkerSignals()
        self._query_id = query_id
        self._advisor = advisor
        self._query = query
        self._state = state
        self._gate_report = gate_report
        self._provider = provider
        self._subsystem = subsystem

    @QtCore.Slot()
    def run(self) -> None:
        try:
            with _CooperativeGILGuard():
                cat_hint = self._subsystem or None
                resp = self._advisor.advise(
                    self._query,
                    state=self._state,
                    gate_report=self._gate_report,
                    provider_override=self._provider,
                    category_hint=cat_hint,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            self.signals.failed.emit(self._query_id, detail)
            return
        self.signals.finished.emit(self._query_id, resp)


class GateFixWorker(QtCore.QRunnable):
    """QRunnable executing 1-Click Local-RAG + FastMDAPipeline What-If Gate Fixer off GUI thread."""

    def __init__(
        self,
        *,
        query_id: int,
        advisor: CloudLLMAdvisor,
        gate_id: str,
        state: DesignState,
        gate_report: GateReport,
        provider: str,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _LLMWorkerSignals()
        self._query_id = query_id
        self._advisor = advisor
        self._gate_id = gate_id
        self._state = state
        self._gate_report = gate_report
        self._provider = provider

    @QtCore.Slot()
    def run(self) -> None:
        try:
            with _CooperativeGILGuard():
                resp = self._advisor.diagnose_and_fix_gate(
                    self._gate_id,
                    state=self._state,
                    gate_report=self._gate_report,
                    provider_override=self._provider,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            self.signals.failed.emit(self._query_id, detail)
            return
        self.signals.finished.emit(self._query_id, resp)


class MissionBriefWorker(QtCore.QRunnable):
    """QRunnable translating natural-language Mission Brief into a solver-verified HITL Diff Card."""

    def __init__(
        self,
        *,
        query_id: int,
        advisor: CloudLLMAdvisor,
        brief_text: str,
        state: DesignState,
        gate_report: GateReport,
        provider: str,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _LLMWorkerSignals()
        self._query_id = query_id
        self._advisor = advisor
        self._brief_text = brief_text
        self._state = state
        self._gate_report = gate_report
        self._provider = provider

    @QtCore.Slot()
    def run(self) -> None:
        try:
            with _CooperativeGILGuard():
                resp = self._advisor.translate_mission_brief(
                    self._brief_text,
                    state=self._state,
                    gate_report=self._gate_report,
                    provider_override=self._provider,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            self.signals.failed.emit(self._query_id, detail)
            return
        self.signals.finished.emit(self._query_id, resp)


class MDONarratorWorker(QtCore.QRunnable):
    """QRunnable executing MDO Pareto Trade-Off Narrator off the Qt GUI thread."""

    def __init__(
        self,
        *,
        query_id: int,
        advisor: CloudLLMAdvisor,
        mdo_result: Optional[MDOResult],
        state: DesignState,
        gate_report: GateReport,
        history: Tuple[SolveHistoryPoint, ...],
        provider: str,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.signals = _LLMWorkerSignals()
        self._query_id = query_id
        self._advisor = advisor
        self._mdo_result = mdo_result
        self._state = state
        self._gate_report = gate_report
        self._history = history
        self._provider = provider

    @QtCore.Slot()
    def run(self) -> None:
        try:
            with _CooperativeGILGuard():
                resp = self._advisor.narrate_mdo_tradeoffs(
                    self._mdo_result,
                    state=self._state,
                    gate_report=self._gate_report,
                    history=self._history,
                    provider_override=self._provider,
                )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            self.signals.failed.emit(self._query_id, detail)
            return
        self.signals.finished.emit(self._query_id, resp)


ARCHITECTURE_KEYS = (
    "turbine_arch_type", "comp_diffuser_type", "fuel_injection_type", "shaft_architecture",
    "bearing_arch_type", "inlet_arch_type", "comp_impeller_material", "turbine_rotor_material",
)


def normalize_mission(mission, edits=None):
    """SLS owns the explicit sizing target. Other points keep independent targets."""
    edits = edits or {}
    thrust = edits.get("F_sls_target_N", mission.sls_thrust_target_N)
    point = mission.sizing_point
    changes = {attr: edits[key] for key, attr in (
        ("alt_m", "altitude_m"), ("M0", "mach"), ("delta_T_isa_K", "delta_isa_K")
    ) if key in edits}
    if point.required_thrust_N is not None:
        changes["required_thrust_N"] = thrust
    points = mission.operating_points
    if changes:
        updated = replace(point, **changes)
        if point in points:
            points = tuple(updated if p is point else p for p in points)
        else:
            points = (updated,) + points
    return replace(mission, sls_thrust_target_N=thrust, operating_points=points,
                   od_max_m=edits.get("OD_max_m", mission.od_max_m),
                   fuel_type=edits.get("fuel_type", mission.fuel_type))


class StudioController(QtCore.QObject):
    """MVC Application Controller coordinating immutable DesignState, async Fast MDA, and UI views."""

    state_changed = QtCore.Signal(object)          # DesignState
    gates_updated = QtCore.Signal(object, object)  # (GateReport, DesignState)
    solve_started = QtCore.Signal(int)             # run_id
    solve_completed = QtCore.Signal(object)        # PipelineResult
    solve_cancelled = QtCore.Signal()              # emitted when in-flight solve is invalidated
    state_reset = QtCore.Signal(str)               # provenance tag when baseline/preset resets state
    solve_failed = QtCore.Signal(str)              # error message
    validation_error = QtCore.Signal(str)          # validation error message
    status_message = QtCore.Signal(str)            # transient status bar message
    history_updated = QtCore.Signal(object)        # tuple[SolveHistoryPoint, ...]
    mdo_started = QtCore.Signal(int)               # run_id
    mdo_progress = QtCore.Signal(int, object)      # (run_id, MDOGenerationSummary)
    mdo_completed = QtCore.Signal(object)          # MDOResult
    mdo_failed = QtCore.Signal(str)                # error message
    llm_started = QtCore.Signal(str)               # query preview
    llm_completed = QtCore.Signal(object)          # AdvisoryResponse
    llm_failed = QtCore.Signal(str)                # error message
    hitl_card_updated = QtCore.Signal(object)      # HITLDiffCard
    remote_bundle_exported = QtCore.Signal(object) # JobBundleExportResult
    remote_results_imported = QtCore.Signal(object)  # RemoteImportAndAuditResult
    design_freeze_updated = QtCore.Signal(object)  # GateReport

    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        graph: Optional[MasterGraph] = None,
        golden_snapshot: Optional[JE180GoldenSnapshot] = None,
        design_mode: DesignMode = DesignMode.LEGACY_JE180,
        mission_spec: Optional[MissionSpec] = None,
        extra_inputs: Optional[Mapping[str, Any]] = None,
        catalog_repository=DEFAULT_CATALOG,
        gate_engine: Optional[ASTGateEngine] = None,
        audit_ledger: Optional[AuditLedger] = None,
        ledger_path: Optional[Path] = None,
        thread_pool: Optional[QtCore.QThreadPool] = None,
        initial_viewport_backend: str = "pyvista_vtk_embedded_qt",
        cloud_transport: Optional[CloudTransportFn] = None,
        parent: Optional[QtCore.QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph or load_master_graph(repo_root)
        self.design_mode = DesignMode(design_mode)
        mission_spec = normalize_mission(mission_spec) if mission_spec else None
        self.mission_spec = mission_spec
        self._factory = DesignFactory(self._graph)
        self._catalog = catalog_repository
        self._draft: Optional[DesignDraft] = None
        self._workspace = None
        self._review = None
        self._project_events = ()
        self._project_start = 0
        self._project_name = "JE-180"
        self._golden_snapshot = None
        if self.design_mode == DesignMode.LEGACY_JE180:
            if mission_spec or extra_inputs:
                raise ValueError("Mission inputs require BLANK_SHEET mode")
            self._golden_snapshot = golden_snapshot or load_je180_golden_snapshot(self._graph.repo_root)
        elif mission_spec is None:
            raise ValueError("BLANK_SHEET requires mission_spec")
        self._gate_engine = gate_engine or ASTGateEngine(self._graph)
        self._ledger = (
            audit_ledger
            if audit_ledger is not None
            else AuditLedger(ledger_path=ledger_path, repo_root=self._graph.repo_root)
        )
        self._session_ledger = self._ledger
        self._thread_pool = thread_pool or QtCore.QThreadPool.globalInstance()
        self._main_thread_ident = threading.get_ident()
        self._nullable_names = _discover_gate_nullable_params(self._graph)
        self._cloud_transport = cloud_transport
        self._rag_engine: Optional[LocalSQLiteRAG] = None
        # Ledger entries for HITL/LLM are appended strictly on Qt main thread (zero worker thread races)
        self._hitl_guard = HITLDiffGuard(
            self._graph, gate_engine=self._gate_engine, audit_ledger=None
        )
        self._advisor: Optional[CloudLLMAdvisor] = None

        self._active_viewport_backend = (
            initial_viewport_backend
            if initial_viewport_backend in VALID_VIEWPORT_BACKENDS
            else "pyvista_vtk_embedded_qt"
        )
        self._run_counter = 0
        self._active_run_id: Optional[int] = None
        self._last_worker_thread_ident: Optional[int] = None
        self._latest_result: Optional[PipelineResult] = None
        self._history: List[SolveHistoryPoint] = []
        self._in_flight_signals: Dict[int, _WorkerSignals] = {}
        self._active_mdo_run_id: Optional[int] = None
        self._last_mdo_result: Optional[MDOResult] = None
        self._last_mdo_worker_tid: Optional[int] = None
        self._mdo_cancel_event = threading.Event()
        self._in_flight_mdo_signals: Dict[int, _MDOWorkerSignals] = {}
        self._llm_query_counter = 0
        self._in_flight_llm_signals: Dict[int, _LLMWorkerSignals] = {}
        self._remote_staging_tmp: Optional[tempfile.TemporaryDirectory[str]] = None
        self._last_bundle_export: Optional[JobBundleExportResult] = None
        self._last_attempted_audit = None
        self._pending_calibration = None
        self._pareto_binding = None
        self._project_epoch = 0
        self._last_remote_audit: Optional[ContractAuditReport] = None
        self._v2_jobs = {}
        self._pending_build = None
        self._calibration_store = None

        if mission_spec:
            self._draft = self._factory.from_mission(mission_spec, extra_inputs=extra_inputs)
            self._project_name = mission_spec.project_name
            seed = self._materialize(self._draft)
        else:
            seed = self._factory.from_je180(self._golden_snapshot)
        if seed["viewport_3d_backend"] != self._active_viewport_backend:
            seed = seed.with_updates(
                {"viewport_3d_backend": self._active_viewport_backend},
                graph=self._graph,
                provenance="ui_startup_backend_sync",
            )
        self._state: DesignState = seed
        self._gate_report: GateReport = self._gate_engine.evaluate_all(self._state)

        self._ledger.record(
            "STUDIO_INITIALIZED",
            {
                "subsystems": len(self._graph.loaded_subsystems),
                "unique_params": self._graph.total_unique_parameters,
                "total_gates": self._gate_report.total_gates,
                "viewport_3d_backend": self._active_viewport_backend,
            },
            actor="studio_controller",
            state_sha256=self._state.state_sha256,
        )

    @property
    def graph(self) -> MasterGraph:
        return self._graph

    @property
    def golden_snapshot(self) -> Optional[JE180GoldenSnapshot]:
        return self._golden_snapshot

    @property
    def gate_engine(self) -> ASTGateEngine:
        return self._gate_engine

    @property
    def ledger(self) -> AuditLedger:
        return self._ledger

    @property
    def thread_pool(self) -> QtCore.QThreadPool:
        return self._thread_pool

    @property
    def state(self) -> DesignState:
        return self._state

    @property
    def gate_report(self) -> GateReport:
        return self._gate_report

    @property
    def latest_result(self) -> Optional[PipelineResult]:
        return self._latest_result

    @property
    def history(self) -> Tuple[SolveHistoryPoint, ...]:
        return tuple(self._history)

    @property
    def is_solving(self) -> bool:
        return self._active_run_id is not None or self._active_mdo_run_id is not None

    @property
    def is_mdo_running(self) -> bool:
        return self._active_mdo_run_id is not None

    @property
    def last_mdo_result(self) -> Optional[MDOResult]:
        return self._last_mdo_result

    @property
    def last_mdo_worker_thread_ident(self) -> Optional[int]:
        return self._last_mdo_worker_tid

    @property
    def hitl_guard(self) -> HITLDiffGuard:
        return self._hitl_guard

    @property
    def rag_engine(self) -> LocalSQLiteRAG:
        if self._rag_engine is None:
            self._rag_engine = LocalSQLiteRAG(repo_root=self._graph.repo_root)
        return self._rag_engine

    @property
    def llm_advisor(self) -> CloudLLMAdvisor:
        if self._advisor is None:
            pipeline = FastMDAPipeline(
                self._graph,
                gate_engine=self._gate_engine,
                golden_snapshot=self._golden_snapshot,
                catalog_repository=self._catalog,
                calibration_model=self._active_calibration_model(),
                audit_ledger=None,
            )
            self._advisor = CloudLLMAdvisor(
                self._graph,
                gate_engine=self._gate_engine,
                pipeline=pipeline,
                local_rag=self.rag_engine,
                hitl_guard=self._hitl_guard,
                audit_ledger=None,  # Appended cleanly on Qt main thread
                provider=PROVIDER_OFFLINE,
                transport=self._cloud_transport,
            )
        return self._advisor

    @property
    def main_thread_ident(self) -> int:
        return self._main_thread_ident

    @property
    def last_worker_thread_ident(self) -> Optional[int]:
        return self._last_worker_thread_ident

    @property
    def last_bundle_export(self) -> Optional[JobBundleExportResult]:
        return self._last_bundle_export

    @property
    def last_remote_audit(self) -> Optional[ContractAuditReport]:
        return self._last_remote_audit

    @property
    def last_attempted_audit(self):
        return self._last_attempted_audit

    @property
    def last_applied_audit(self):
        return self._last_remote_audit

    def cleanup_session_staging(self) -> None:
        """Clean up temporary session staging directory used for incremental 3D result imports."""
        if self._remote_staging_tmp is not None:
            try:
                self._remote_staging_tmp.cleanup()
            except OSError:
                pass
            self._remote_staging_tmp = None

    def _ensure_session_staging_dir(self) -> Path:
        if self._remote_staging_tmp is None:
            self._remote_staging_tmp = tempfile.TemporaryDirectory(prefix="turbojet_studio_3d_")
        return Path(self._remote_staging_tmp.name).resolve()

    def _has_active_3d_or_freeze_state(self, state: DesignState) -> bool:
        return bool(
            int(state["remote_3d_gates_passed_count"] or 0) > 0
            or bool(state["design_freeze_engineer_signed"])
            or bool(state["remote_dispatch_hitl_approved"])
            or isinstance(state.auxiliary_context.get("remote_3d_contract_audit"), Mapping)
            or (state.auxiliary_context.get("design_mode") == "blank_sheet" and any(state[k] for k in (
                "qa_preprint_buildfile_audit_passed", "qa_ngv_coldflow_bench_verified",
                "qa_open_combustor_lightoff_verified", "inherent_strain_cantilever_calibrated")))
        )

    def _invalidate_3d_state_if_physics_changed(
        self,
        prev_state: DesignState,
        new_state: DesignState,
        *,
        reason: str,
        preview: bool = False,
    ) -> Tuple[DesignState, bool]:
        """Reset stale 3D verification, staging dir & Design Freeze when engine physics change."""
        if (not self._has_active_3d_or_freeze_state(prev_state)
                and not self._has_active_3d_or_freeze_state(new_state)
                and self._last_bundle_export is None and self._last_remote_audit is None
                and self._last_attempted_audit is None and self._pending_build is None and self._review is None):
            return new_state, False
        prev_phys = compute_design_physics_sha256(prev_state, self._graph)
        new_phys = compute_design_physics_sha256(new_state, self._graph)
        same_contract = (prev_state.auxiliary_context.get("mission_spec") ==
                         new_state.auxiliary_context.get("mission_spec") and
                         compute_input_contract_sha256(prev_state) == compute_input_contract_sha256(new_state))
        if prev_phys == new_phys and same_contract:
            return new_state, False

        reset_updates = build_3d_invalidation_updates(new_state, self._graph)
        if self.design_mode == DesignMode.BLANK_SHEET:
            reset_updates["qa_preprint_buildfile_audit_passed"] = False
        cleaned = new_state.with_updates(
            reset_updates,
            graph=self._graph,
            aux_updates={"remote_3d_contract_audit": None,
                         "invalidated_verification_sha256": prev_phys if prev_state["remote_3d_gates_passed_count"] else None},
            provenance=f"3d_signoff_invalidated:{reason}",
            validate_ranges=False,
        )
        if not preview:
            self._record_invalidation(prev_state, cleaned, reason)
        return cleaned, True

    def _record_invalidation(self, prev_state, cleaned, reason):
        self.cleanup_session_staging()
        self._pending_build = self._review = None
        self._last_attempted_audit = self._last_remote_audit = None
        self._last_bundle_export = None
        self._ledger.record(
            "REMOTE_3D_VERIFICATION_INVALIDATED",
            {
                "reason": reason,
                "prev_physics_sha256": compute_design_physics_sha256(prev_state, self.graph),
                "new_physics_sha256": compute_design_physics_sha256(cleaned, self.graph),
                "prev_input_contract_sha256": compute_input_contract_sha256(prev_state),
                "new_input_contract_sha256": compute_input_contract_sha256(cleaned),
            },
            actor="studio_controller",
            state_sha256=cleaned.state_sha256,
        )

    def emit_initial_snapshot(self) -> None:
        """Broadcast current immutable state and 124-gate report to all connected views."""
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.history_updated.emit(tuple(self._history))

    def set_viewport_backend(self, backend: str, *, reason: str = "") -> None:
        """Record active 3D viewport backend in immutable DesignState & AuditLedger."""
        if backend not in VALID_VIEWPORT_BACKENDS:
            return
        self._active_viewport_backend = backend
        if self._state["viewport_3d_backend"] != backend:
            self._state = self._state.with_updates(
                {"viewport_3d_backend": backend},
                graph=self._graph,
                provenance="viewport_backend_change",
                validate_ranges=False,
            )
            self._gate_report = self._gate_engine.evaluate_all(self._state)
            self._ledger.record(
                "VIEWPORT_BACKEND_CHANGE",
                {"viewport_3d_backend": backend, "reason": reason},
                actor="studio_controller",
                state_sha256=self._state.state_sha256,
            )
            self.state_changed.emit(self._state)
            self.gates_updated.emit(self._gate_report, self._state)

    def _invalidate_in_flight_solve(self) -> None:
        """Invalidate any in-flight QThreadPool MDA or MDO worker so stale results cannot overwrite a manual reset."""
        was_solving = (self._active_run_id is not None) or (self._active_mdo_run_id is not None)
        self._mdo_cancel_event.set()
        self._run_counter += 1
        self._active_run_id = None
        self._active_mdo_run_id = None
        if was_solving:
            self.solve_cancelled.emit()

    def _validate_user_updates(self, updates: Mapping[str, Any]) -> List[str]:
        """Strictly validate ONLY user-supplied parameter edits (type, finite, enum, valid_range).

        Avoids re-failing on stale out-of-range computed outputs from a prior extreme REJECT solve.
        """
        violations: List[str] = []
        for pname in sorted(updates.keys()):
            if pname not in self._graph.parameters:
                violations.append(f"Unknown parameter: {pname}")
                continue
            if pname in {"qa_preprint_buildfile_audit_passed", "lpbf_gcode_runtime_write_locked",
                         "inherent_strain_cantilever_calibrated", "qa_ngv_coldflow_bench_verified",
                         "qa_open_combustor_lightoff_verified", "mrr_freeze_requested"}:
                violations.append(f"{pname} requires a signed review")
                continue
            if pname == "turbine_rotor_material" and "IN718" in str(updates[pname]):
                violations.append("IN718 is prohibited for the hot rotor")
                continue
            spec = self._graph.parameters[pname]
            err = _validate_single_value(
                spec,
                updates[pname],
                nullable_names=self._nullable_names,
                validate_ranges=True,
            )
            if err is not None:
                violations.append(err)
        return violations

    def export_audit_ledger(self, export_path: Path) -> Path:
        """Export the SHA-256 hash-chained audit ledger as JSONL outside read-only protected trees."""
        target = Path(export_path).resolve()
        _assert_not_in_protected_tree(target, self._graph.repo_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [_canonical_json(entry.to_dict()) for entry in self._ledger.entries]
        target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return target

    @property
    def verification_summary(self) -> VerificationSummary:
        return evaluate_verification_status(self._state, self._gate_report, self._graph)

    @property
    def catalog_repository(self):
        return self._catalog

    @property
    def workspace(self):
        return self._workspace

    @property
    def calibration_store(self):
        if self._calibration_store is None:
            from turbojet_studio.cae.calibration import VersionedCalibrationStore
            self._calibration_store = VersionedCalibrationStore(("PR_c", "Tt4_K", "D2_imp_m"))
        return self._calibration_store

    def _active_calibration_model(self):
        if self._pending_calibration:
            return self._pending_calibration[0]
        if self._calibration_store is not None and self._calibration_store.active_version is not None:
            return self._calibration_store
        return None

    def _materialize(self, draft):
        pipeline = FastMDAPipeline(
            self.graph,
            catalog_repository=self._catalog,
        )
        return self._factory.materialize(draft,pipeline=pipeline)

    def workflow_stages(self, *, review=False):
        from ..workflow import WorkflowEngine
        if self._review and self._review.state_sha256 != self.state.state_sha256:
            self._review = None
        if review:
            from ..manufacturing import review_manufacturing, ReleaseBlockedError
            try:
                self._review = review_manufacturing(self.state,graph=self.graph,ledger=self.ledger,
                                                    catalog_repository=self._catalog)
            except ReleaseBlockedError:
                self._review = None
                return WorkflowEngine(self.graph).evaluate(self.state,ledger=self.ledger,catalog_repository=self._catalog)
        return WorkflowEngine(self.graph).evaluate(self.state,report=self.gate_report,ledger=self.ledger,
                                                   quick=True,review=self._review)

    def save_project_folder(self, path):
        from ..workflow import ProjectWorkspace
        from ..core.project_io import ProjectBundle
        if self.is_solving:
            raise ValueError("Wait for the active solve")
        bundle = ProjectBundle(self._project_name,self.design_mode,self.mission_spec,self._draft,self.state)
        ledger = self.ledger
        if self._project_start or self._project_events:
            from ..core.design_state import _deep_unfreeze
            from ..workflow.project_workspace import check_ledger
            check_ledger(ledger)
            ledger = AuditLedger()
            events = [_deep_unfreeze(e) for e in self._project_events]
            events.extend(e.to_dict() for e in self.ledger.entries[self._project_start:])
            for e in events:
                ledger.record(e["event_type"],e["payload"],actor=e["actor"],state_sha256=e["state_sha256"],
                              timestamp_utc=e["timestamp_utc"])
        self._workspace = ProjectWorkspace.save(path, bundle, ledger=ledger, graph=self.graph, v2_jobs=self._v2_jobs)
        self._ledger = self._workspace.ledger
        self._project_start, self._project_events = 0, ()
        return self._workspace

    def open_project_folder(self, path):
        from ..workflow import ProjectWorkspace
        folder = ProjectWorkspace.open(path,graph=self.graph)
        b = folder.bundle
        return self._switch_project(b.current_state or self._materialize(b.draft),b.design_mode,
                                    b.mission_spec,b.draft,b.project_name,"OPEN_PROJECT_FOLDER",workspace=folder)

    def manufacturing_review(self):
        from ..manufacturing import review_manufacturing
        self._require_idle()
        self._review = review_manufacturing(self.state, graph=self.graph, ledger=self.ledger,
                                             catalog_repository=self._catalog)
        return self._review

    def record_qualification_evidence(self, path, *, engineer_id, signed, request_freeze):
        from hashlib import sha256
        from ..remote.job_bundle_v1 import validate_human_engineer_id
        from ..remote.result_manifest_v2 import strict_object
        self._require_idle()
        actor = validate_human_engineer_id(engineer_id, context="MRR qualification")
        if signed is not True or type(request_freeze) is not bool:
            raise ValueError("Engineer signature required")
        raw = Path(path).read_bytes()
        evidence = strict_object(raw)
        allowed = {"inherent_strain_cantilever_calibrated", "qa_ngv_coldflow_bench_verified",
                   "qa_open_combustor_lightoff_verified"}
        if not evidence or evidence.keys() - allowed:
            raise ValueError("Attach only MRR bench records")
        for key, record in evidence.items():
            if (not isinstance(record, dict) or record.get("passed") is not True or
                    not isinstance(record.get("reference"), str) or not record["reference"].strip()):
                raise ValueError(f"Missing verified result or report reference for {key}")
        updates = dict.fromkeys(evidence, True)
        if request_freeze and any(not self.state[k] for k in allowed - evidence.keys()):
            raise ValueError("Missing bench evidence for MRR freeze")
        updates["mrr_freeze_requested"] = request_freeze
        digest = sha256(raw).hexdigest()
        candidate = apply_parameter_updates(
            self.state, updates, graph=self.graph, source=ParameterSource.EXPERIMENT,
            writer="engineer:" + actor, evidence_ref=digest, validate_ranges=False)
        if candidate["design_freeze_engineer_signed"]:
            candidate = candidate.with_updates(dict(design_freeze_engineer_signed=False,
                design_freeze_hitl_signoff_requested=False), graph=self.graph, validate_ranges=False,
                provenance="qualification_changed")
        self._pending_build = None
        return self._publish_edit(candidate, "MRR_QUALIFICATION_EVIDENCE",
            dict(evidence=evidence, evidence_sha256=digest, signed=True, request_freeze=request_freeze),
            actor="engineer:" + actor)

    def review_build_file(self, report_path, source, *, engineer_id):
        """Verify before freeze, bind the final review to the signed revision only."""
        from hashlib import sha256
        from ..manufacturing import build_geometry_chain, record_build_review
        from ..manufacturing.inspection_plan import BUILD_KEYS, run_preprint_buildfile_deterministic_diff
        from ..remote.job_bundle_v1 import validate_human_engineer_id
        from ..remote.result_manifest_v2 import strict_object
        self._require_idle()
        actor = validate_human_engineer_id(engineer_id, context="MRR build review")
        self._pending_build = None
        try:
            build = strict_object(Path(report_path).read_bytes())
            h = sha256()
            with Path(source).open("rb") as stream:
                for chunk in iter(lambda: stream.read(1048576), b""):
                    h.update(chunk)
            if h.hexdigest() != build.get("build_file_sha256"):
                raise ValueError("Build file SHA-256 mismatch")
            params = build["extracted_build_params"]
            if not isinstance(params, dict) or any(type(params.get(k)) not in (int, float) for k in BUILD_KEYS):
                raise ValueError("Missing or invalid extracted build parameters")
            diff = run_preprint_buildfile_deterministic_diff(
                extracted_build_params=params, gcode_runtime_write_locked=build.get("gcode_runtime_write_locked") is True)
            different = [k for k in BUILD_KEYS if params[k] != self.state[k]]
            if not diff["audit_passed"] or different:
                raise ValueError(f"Build diff failed: {diff['deviations']} {different}")
            chain = build_geometry_chain(self.state, graph=self.graph, catalog_repository=self._catalog)
            if build.get("geometry_sha256") != chain.manufacturing.geometry_sha256:
                raise ValueError("STALE manufacturing geometry_sha256")
        except (OSError, KeyError, TypeError, ValueError, RuntimeError, ArithmeticError) as exc:
            rejected = self.state.with_updates({"qa_preprint_buildfile_audit_passed": False,
                "design_freeze_engineer_signed": False}, graph=self.graph, validate_ranges=False,
                provenance="MRR_BUILD_REJECTED")
            self._publish_edit(rejected, "MRR_BUILD_REJECTED", {"reason": str(exc)}, actor="engineer:" + actor)
            raise ValueError(str(exc)) from exc
        flags = dict(qa_preprint_buildfile_audit_passed=diff["audit_passed"],
                     lpbf_gcode_runtime_write_locked=diff["gcode_runtime_write_locked"])
        if any(self.state[k] != v for k, v in flags.items()):
            candidate = apply_parameter_updates(self.state, flags, graph=self.graph,
                source=ParameterSource.EXPERIMENT, writer="MRR_BUILD_DIFF", evidence_ref=h.hexdigest(),
                validate_ranges=False)
            self._publish_edit(candidate, "MRR_BUILD_DIFF", build, actor="engineer:" + actor)
        if self.state["design_freeze_engineer_signed"]:
            record_build_review(self.state, self.ledger, engineer_id=actor, build=build)
            self._review = None
            self.gates_updated.emit(self.gate_report, self.state)
        else:
            self._pending_build = (self.state, actor, build, Path(source))
        return diff

    def export_manufacturing_package(self, path, *, draft=True):
        from ..manufacturing import export_draft_package, release_for_manufacturing
        if self.is_solving:
            raise ValueError("Wait for the active solve")
        export = export_draft_package if draft else release_for_manufacturing
        return export(self.state,path,graph=self.graph,ledger=self.ledger,catalog_repository=self._catalog)

    def _switch_project(self, state: DesignState, mode: DesignMode, mission: Optional[MissionSpec],
                        draft: Optional[DesignDraft], name: str, event: str, events=(), workspace=None) -> DesignState:
        # Validate before retiring any active work or replacing the current session.
        metadata = state.auxiliary_context.get("calibration_metadata") or {}
        if mode == DesignMode.BLANK_SHEET and (state.auxiliary_context.get("calibration_identity")
                or metadata.get("source") == "cfd_calibrated" or metadata.get("in_applicability_domain") is False):
            state = state.with_updates({}, graph=self.graph, validate_ranges=False,
                aux_updates={"calibration_status": "CALIBRATION_UNAVAILABLE"})
        report = self._gate_engine.evaluate_all(state)
        evaluate_verification_status(state, report, self._graph)
        snapshot = None
        if mode == DesignMode.LEGACY_JE180:
            snapshot = self._golden_snapshot or load_je180_golden_snapshot(self._graph.repo_root)
        self._invalidate_in_flight_solve()
        self.cleanup_session_staging()
        self._last_attempted_audit = self._pending_calibration = None
        self._project_epoch += 1
        self._last_remote_audit = self._last_bundle_export = self._latest_result = self._last_mdo_result = None
        self._history.clear()
        self._advisor = None
        self._hitl_guard = HITLDiffGuard(self._graph, gate_engine=self._gate_engine, audit_ledger=None)
        self._golden_snapshot = snapshot
        self._v2_jobs.clear()
        self._pending_build = None
        self._calibration_store = None
        if workspace:
            self._v2_jobs.update(workspace.v2_jobs)
        self.design_mode, self.mission_spec, self._draft = mode, mission, draft
        self._review = None
        self._workspace = workspace
        self._ledger = workspace.ledger if workspace else self._session_ledger
        self._project_name, self._project_events, self._project_start = name, events, 0 if workspace else len(self._ledger)
        self._state, self._gate_report = state, report
        self._ledger.record(event, {"design_mode": mode.value}, actor="studio_controller",
                            state_sha256=state.state_sha256)
        self.emit_initial_snapshot()
        self.state_reset.emit(event.lower())
        self.status_message.emit(f"{event}: {name}")
        return state

    def new_blank_sheet_project(self, mission: MissionSpec, *, extra_inputs=None,
                                run_solve: bool = True) -> DesignState:
        mission = normalize_mission(mission)
        draft = self._factory.from_mission(mission, extra_inputs=extra_inputs)
        seed = self._materialize(draft)
        if seed["viewport_3d_backend"] != self._active_viewport_backend:
            seed = seed.with_updates({"viewport_3d_backend": self._active_viewport_backend},
                                     graph=self._graph, provenance="ui_backend_sync")
        self._switch_project(seed, draft.mode, mission, draft, mission.project_name, "NEW_BLANK_SHEET_PROJECT")
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=True)
        return self._state

    def save_project_file(self, path: Path) -> Path:
        path = Path(path)
        _assert_not_in_protected_tree(path, self._graph.repo_root)
        events = self._project_events + self._ledger.entries[self._project_start:]
        bundle = save_project(path, project_name=self._project_name, design_mode=self.design_mode,
                              mission_spec=self.mission_spec, draft=self._draft,
                              current_state=self._state, audit_events=events)
        self._ledger.record("SAVE_PROJECT", {"bundle_sha256": bundle.bundle_sha256},
                            actor="studio_controller", state_sha256=self._state.state_sha256)
        self.status_message.emit(f"Project saved: {path.name}")
        self.gates_updated.emit(self._gate_report, self._state)
        return path

    def load_project_file(self, path: Path) -> DesignState:
        bundle = load_project(path, graph=self._graph)
        state = bundle.current_state or self._materialize(bundle.draft)
        return self._switch_project(state, bundle.design_mode, bundle.mission_spec, bundle.draft,
                                    bundle.project_name, "LOAD_PROJECT", bundle.audit_events)

    def load_golden_je180(self, *, run_solve: bool = False) -> DesignState:
        """Reset immutable state to read-only JE-180 Golden Benchmark (invalidating any in-flight solve)."""
        self._invalidate_in_flight_solve()
        self.cleanup_session_staging()
        self._last_attempted_audit = self._last_remote_audit = None
        self._last_bundle_export = None
        self._golden_snapshot = self._golden_snapshot or load_je180_golden_snapshot(self._graph.repo_root)
        self._v2_jobs.clear()
        self._pending_build = None
        self._pending_calibration = None
        self._project_epoch += 1
        self._calibration_store = None
        self._history.clear()
        self._last_mdo_result = self._latest_result = None
        self._workspace = self._review = None
        self._ledger = self._session_ledger
        self.design_mode, self.mission_spec, self._draft = DesignMode.LEGACY_JE180, None, None
        self._project_name, self._project_events, self._project_start = "JE-180", (), len(self._ledger)
        self._advisor = None
        seed = self._factory.from_je180(self._golden_snapshot)
        if seed["viewport_3d_backend"] != self._active_viewport_backend:
            seed = seed.with_updates(
                {"viewport_3d_backend": self._active_viewport_backend},
                graph=self._graph,
                provenance="je180_golden_loaded",
            )
        self._state = seed
        self._gate_report = self._gate_engine.evaluate_all(self._state)
        self.history_updated.emit(())
        self._ledger.record(
            "LOAD_GOLDEN_JE180",
            {"F_sls_target_N": float(self._state["F_sls_target_N"]), "PR_c": float(self._state["PR_c"])},
            actor="studio_controller",
            state_sha256=self._state.state_sha256,
        )
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.state_reset.emit("je180_golden_loaded")
        self.status_message.emit("Loaded read-only Golden Benchmark JE-180 (800 N, PR 4.5, Tt4 1200 K).")
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=False)
        return self._state

    def _pareto_fingerprint(self, state):
        identity = self.calibration_store.identity if self._calibration_store else None
        return (self._project_epoch, self.design_mode, self.mission_spec,
                compute_design_physics_sha256(state, self.graph),
                compute_input_contract_sha256(state), self._catalog.catalog_sha256, identity)

    def _discard_pareto(self):
        self._last_mdo_result = self._pareto_binding = None

    def _check_calibration(self):
        aux = self.state.auxiliary_context
        if not self._pending_calibration and (aux.get("calibration_status") == "CALIBRATION_UNAVAILABLE" or
                (aux.get("calibration_identity") and self.calibration_store.identity != aux["calibration_identity"])):
            raise ValueError("CALIBRATION_UNAVAILABLE: register and apply a calibration model")

    def _unsolved_edit(self, candidate):
        """Hide previous solve outputs while inputs are pending or a worker fails."""
        self._latest_result = None
        return candidate.with_updates({"coupled_mda_converged": False}, graph=self.graph,
            validate_ranges=False, aux_updates=dict(envelope=[], mission_points_results={},
                secondary_air_summary=None, thermal_summary=None, secondary_air_corners={},
                throughflow_summary={}, catalog_summary={}, mda_failure_reason=None))

    def _publish_edit(self, candidate, event, payload, *, actor="studio_controller"):
        self._discard_pareto()
        self._review = None
        report = self._gate_engine.evaluate_all(candidate)
        self._ledger.record(event, payload, actor=actor, state_sha256=candidate.state_sha256)
        self._state, self._gate_report = candidate, report
        self.state_changed.emit(candidate)
        self.gates_updated.emit(report, candidate)
        return candidate

    def _require_idle(self):
        if self.is_solving:
            raise ValueError("Wait for Fast MDA or MDO to finish")

    def _mission_draft(self, mission):
        extra = dict(self._draft.inputs) if self._draft else {}
        for key in mission_inputs(self.mission_spec):
            extra.pop(key, None)
        for key in mission_inputs(mission):
            extra.pop(key, None)
        draft = self._factory.from_mission(mission, extra_inputs=extra)
        if self._draft:
            draft = replace(draft, locks=draft.locks | self._draft.locks.intersection(extra))
        return draft

    def update_mission_spec(self, mission: MissionSpec, *, run_solve: bool = True):
        self._require_idle()
        mission = normalize_mission(mission)
        if self.design_mode != DesignMode.BLANK_SHEET:
            return self.new_blank_sheet_project(mission, run_solve=run_solve)
        draft = self._mission_draft(mission)
        values = mission_inputs(mission)
        removed = mission_inputs(self.mission_spec).keys() - values.keys()
        candidate = apply_parameter_updates(
            self.state, values, graph=self.graph, source=ParameterSource.MISSION,
            writer="MissionEditor", lock_keys=values, unlock_keys=removed, validate_ranges=False,
            aux_updates=dict(mission_spec=mission.to_dict(), mission_envelope=mission.envelope.to_dict(),
                             mission_points_results={}, envelope=[]))
        candidate = self._unsolved_edit(candidate)
        candidate, _ = self._invalidate_3d_state_if_physics_changed(self.state, candidate, reason="mission")
        self.mission_spec, self._draft, self._project_name = mission, draft, mission.project_name
        self._publish_edit(candidate, "UPDATE_MISSION_SPEC", mission.to_dict())
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=True)
        return self.state

    def _editor_candidate(self, updates, provenance):
        mission = self.mission_spec
        draft = self._draft
        aux = {}
        if mission and updates.keys() & {"F_sls_target_N", "OD_max_m", "fuel_type", "alt_m", "M0", "delta_T_isa_K"}:
            mission = normalize_mission(mission, updates)
            draft = self._mission_draft(mission)
            aux.update(mission_spec=mission.to_dict(), mission_envelope=mission.envelope.to_dict(),
                       mission_points_results={}, envelope=[])
        locks = {k for k in updates if self.graph.parameters[k].kind in ("input", "design_var")}
        locks.discard("viewport_3d_backend")
        candidate = apply_parameter_updates(
            self.state, updates, source=ParameterSource.USER, writer="SpecEditor", lock_keys=locks,
            graph=self.graph, provenance=provenance, aux_updates=aux, validate_ranges=False)
        self.mission_spec, self._draft = mission, draft
        if updates.keys() - {"viewport_3d_backend"}:
            return self._unsolved_edit(candidate)
        return candidate

    def apply_architecture_updates(self, updates, *, run_solve=True):
        self._require_idle()
        for key, value in updates.items():
            if (key not in ARCHITECTURE_KEYS or value not in self.graph.parameters[key].allowed_values
                    or (key == "turbine_rotor_material" and "IN718" in value)):
                raise ValueError(f"Invalid or prohibited architecture option: {key} = {value}")
        if not updates:
            return self.state
        candidate = apply_parameter_updates(
            self.state, updates, graph=self.graph, source=ParameterSource.USER, writer="ArchitectureDialog",
            lock_keys=updates, validate_ranges=False)
        candidate = self._unsolved_edit(candidate)
        candidate, _ = self._invalidate_3d_state_if_physics_changed(self.state, candidate, reason="architecture")
        if self._draft:
            self._draft = self._draft.with_inputs(updates, lock_keys=updates)
        self._publish_edit(candidate, "APPLY_ARCHITECTURE_UPDATES", dict(updates))
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=True)
        return self.state

    def set_parameter_locks(self, *, lock_keys=(), unlock_keys=()):
        self._require_idle()
        lock, unlock = set(lock_keys), set(unlock_keys)
        if self.mission_spec and unlock.intersection(mission_inputs(self.mission_spec)):
            raise ValueError("Mission constraints are locked. Use Edit Mission...")
        if any(k not in self.graph.parameters or self.graph.parameters[k].kind not in ("input", "design_var")
               for k in lock | unlock):
            raise ValueError("Only inputs and design variables can be locked")
        candidate = apply_parameter_updates(
            self.state, {}, graph=self.graph, source=ParameterSource.USER, writer="SpecEditor",
            lock_keys=lock, unlock_keys=unlock, validate_ranges=False)
        candidate, _ = self._invalidate_3d_state_if_physics_changed(self.state, candidate, reason="locks")
        return self._publish_edit(candidate, "SET_PARAMETER_LOCKS",
                                  dict(lock_keys=sorted(lock), unlock_keys=sorted(unlock)))

    def apply_thrust_preset(self, thrust_N: float, *, run_solve: bool = True) -> Optional[DesignState]:
        """Load a curated thrust preset across 20-2000 N and optionally dispatch Fast MDA."""
        if self.design_mode == DesignMode.BLANK_SHEET:
            if self.mission_spec is None:
                raise ValueError("Missing mission specification")
            if self._state["F_sls_target_N"] == thrust_N == self.mission_spec.sls_thrust_target_N:
                if run_solve:
                    self.request_fast_mda_solve(auto_scale_geometry=True)
                return self._state
            return self.update_mission_spec(replace(self.mission_spec, sls_thrust_target_N=float(thrust_N)),
                                            run_solve=run_solve)
        if abs(thrust_N - 800.0) < 1e-6:
            return self.load_golden_je180(run_solve=run_solve)
        preset = THRUST_PRESETS.get(thrust_N)
        if preset is None:
            preset = {"F_sls_target_N": float(thrust_N)}
        seed = build_je180_seed_state(self._graph, self._golden_snapshot)
        updates = dict(preset)
        updates["viewport_3d_backend"] = self._active_viewport_backend
        try:
            new_state = apply_parameter_updates(
                seed, updates, source=ParameterSource.PRESET, writer="apply_thrust_preset",
                graph=self._graph,
                provenance=f"preset_{thrust_N:.0f}N",
                validate_ranges=True,
            )
        except DesignStateValidationError as exc:
            self.validation_error.emit(str(exc))
            return None

        self._invalidate_in_flight_solve()
        self.cleanup_session_staging()
        self._last_attempted_audit = self._last_remote_audit = None
        self._last_bundle_export = None
        self._discard_pareto()
        self._state = new_state
        self._gate_report = self._gate_engine.evaluate_all(self._state)
        self._ledger.record(
            "APPLY_THRUST_PRESET",
            {"F_sls_target_N": float(self._state["F_sls_target_N"]), "PR_c": float(self._state["PR_c"])},
            actor="studio_controller",
            state_sha256=self._state.state_sha256,
        )
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.state_reset.emit(f"preset_{thrust_N:.0f}N")
        self.status_message.emit(f"Applied {thrust_N:.0f} N mission preset (auto-scaling geometry).")
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=True, validate_ranges=False)
        return self._state

    def request_fast_mda_solve(
        self,
        updates: Optional[Mapping[str, Any]] = None,
        *,
        auto_scale_geometry: bool = False,
        validate_ranges: Optional[bool] = None,
        policy: Optional[SolvePolicy] = None,
    ) -> Optional[int]:
        """Validate parameter updates and dispatch an asynchronous QThreadPool Fast MDA solve."""
        self._check_calibration()
        if self._pending_calibration and self.is_solving:
            raise ValueError("Calibration solve in progress")
        candidate = self._state
        # Strictly validate user-edited keys against ParameterSpec valid_range while letting
        # the deterministic Fast MDA solver run from extreme/out-of-range states so users can
        # always recover via valid edits and 124 AST gates emit honest verdicts.
        eff_validate = False if validate_ranges is None else validate_ranges
        merged_updates = normalize_parameter_updates(updates or {}, graph=self._graph, validate_enums=False)
        if candidate["viewport_3d_backend"] != self._active_viewport_backend:
            merged_updates["viewport_3d_backend"] = self._active_viewport_backend

        if merged_updates:
            violations = self._validate_user_updates(merged_updates)
            if violations:
                msg = (
                    f"Invalid design parameter edit: {len(violations)} violation(s): {violations[0]}"
                )
                self.validation_error.emit(msg)
                self.status_message.emit(msg)
                return None
            try:
                prev_state = candidate
                candidate = self._editor_candidate(merged_updates, "ui_spec_edit")
            except (ValueError, DesignStateValidationError) as exc:
                msg = f"Invalid design parameter edit: {exc}"
                self.validation_error.emit(msg)
                self.status_message.emit(msg)
                return None
            candidate, _ = self._invalidate_3d_state_if_physics_changed(
                prev_state, candidate, reason="ui_spec_edit"
            )
            self._discard_pareto()
            self._state = candidate
            self._gate_report = self._gate_engine.evaluate_all(self._state)
            self.state_changed.emit(self._state)
            self.gates_updated.emit(self._gate_report, self._state)

        # Cancel any in-flight MDO worker cleanly so is_mdo_running can never become stuck True
        if self._active_mdo_run_id is not None:
            self._mdo_cancel_event.set()
            self._active_mdo_run_id = None

        self._run_counter += 1
        run_id = self._run_counter
        self._active_run_id = run_id

        worker = FastMDAWorker(
            run_id=run_id,
            seed_state=candidate,
            graph=self._graph,
            gate_engine=self._gate_engine,
            golden_snapshot=self._golden_snapshot,
            auto_scale_geometry=auto_scale_geometry,
            validate_ranges=eff_validate,
            catalog_repository=self._catalog,
            calibration_model=self._active_calibration_model(),
            policy=policy,
        )
        # Keep Python reference to signals alive until slot finishes
        self._in_flight_signals[run_id] = worker.signals
        worker.signals.started.connect(self._on_worker_started, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_worker_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_worker_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.solve_started.emit(run_id)
        self.status_message.emit(
            f"Solving Fast MDA #{run_id} off UI thread (F={float(candidate['F_sls_target_N']):.1f} N)..."
        )
        self._thread_pool.start(worker)
        return run_id

    @QtCore.Slot(int, int)
    def _on_worker_started(self, run_id: int, worker_tid: int) -> None:
        self._last_worker_thread_ident = worker_tid

    @QtCore.Slot(int, object, int)
    def _on_worker_finished(self, run_id: int, result: PipelineResult, worker_tid: int) -> None:
        self._in_flight_signals.pop(run_id, None)
        self._last_worker_thread_ident = worker_tid

        # Ignore stale completions superseded by a newer dispatch or manual reset
        if run_id != self._run_counter:
            return

        if self._pending_calibration and not result.converged:
            self._on_worker_failed(run_id, "Calibration solve did not converge")
            return
        # Reconcile viewport_3d_backend if user switched 3D backend while worker was in flight
        prev_state = self._state
        final_state = result.final_state
        gate_report = result.gate_report
        final_state, invalidated = self._invalidate_3d_state_if_physics_changed(
            prev_state, final_state, reason="fast_mda_solve"
        )
        if invalidated:
            gate_report = self._gate_engine.evaluate_all(final_state)
        if final_state["viewport_3d_backend"] != self._active_viewport_backend:
            final_state = final_state.with_updates(
                {"viewport_3d_backend": self._active_viewport_backend},
                graph=self._graph,
                provenance="viewport_backend_reconcile",
                validate_ranges=False,
            )
            gate_report = self._gate_engine.evaluate_all(final_state)
        if final_state is not result.final_state:
            result = replace(result, final_state=final_state, gate_report=gate_report)

        if self._pending_calibration:
            self._commit_calibration(final_state)
        if self._last_mdo_result and self._pareto_binding != self._pareto_fingerprint(final_state):
            self._discard_pareto()
        self._active_run_id = None
        self._latest_result = result
        self._state = final_state
        self._gate_report = gate_report

        # Append deterministic SHA-256 audit entries strictly on Qt main thread
        finite_res = (
            float(result.final_residual_rel)
            if math.isfinite(float(result.final_residual_rel))
            else None
        )
        self._ledger.record(
            "MDA_SOLVE",
            {
                "run_id": run_id,
                "converged": result.converged,
                "iterations": len(result.iterations),
                "final_residual_rel": finite_res,
                "final_residual_nonfinite": (finite_res is None),
                "elapsed_s": round(result.elapsed_s, 4),
                "F_net_N": round(float(self._state["F_net_N"]), 4),
                "tsfc_total_tank_kg_N_h": round(float(self._state["tsfc_total_tank_kg_N_h"]), 6),
                "process_rss_mb": round(result.process_rss_mb, 2),
                "host_ram_pct": round(result.host_ram_pct, 2),
                "worker_off_gui_thread": (worker_tid != self._main_thread_ident),
            },
            actor="fast_pipeline",
            state_sha256=self._state.state_sha256,
        )
        self._ledger.record(
            "GATE_EVALUATION",
            {
                "run_id": run_id,
                "overall_verdict": self._gate_report.overall_verdict,
                "hard_block_passed": self._gate_report.hard_block_passed,
                "hard_block_failed": self._gate_report.hard_block_failed,
                "warning_triggered": self._gate_report.warning_triggered,
                "report_sha256": self._gate_report.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )

        f_net = float(self._state["F_net_N"])
        tsfc_tot = float(self._state["tsfc_total_tank_kg_N_h"])
        dry_mass = float(self._state["engine_dry_mass_total_kg"])
        point = SolveHistoryPoint(
            run_id=run_id,
            label=f"#{run_id} ({f_net:.0f}N)",
            F_net_N=f_net,
            tsfc_total_kg_N_h=tsfc_tot,
            dry_mass_kg=dry_mass,
            N_des_rpm=float(self._state["N_des_rpm"]),
            utility_score=float(self._state["mdo_composite_utility_score"]),
            hard_block_failed=self._gate_report.hard_block_failed,
            overall_verdict=self._gate_report.overall_verdict,
            elapsed_s=result.elapsed_s,
            state_sha256=self._state.state_sha256,
        )
        self._history.append(point)
        if len(self._history) > 64:
            self._history = self._history[-64:]

        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.solve_completed.emit(result)
        self.history_updated.emit(tuple(self._history))
        self.status_message.emit(
            f"Fast MDA #{run_id} {'CONVERGED' if result.converged else 'UNCONVERGED'} in "
            f"{result.elapsed_s:.3f} s | F={f_net:.1f} N | TSFC={tsfc_tot:.5f} | "
            f"Gates: {self._gate_report.hard_block_passed}/{self._gate_report.hard_block_total} HB "
            f"({self._gate_report.overall_verdict})"
        )

    @QtCore.Slot(int, str)
    def _on_worker_failed(self, run_id: int, error_message: str) -> None:
        self._in_flight_signals.pop(run_id, None)
        if run_id != self._run_counter:
            return
        self._pending_calibration = None
        self._active_run_id = None
        self.solve_failed.emit(error_message)
        self.status_message.emit(f"Fast MDA #{run_id} failed: {error_message.splitlines()[0]}")

    def cancel_mdo(self) -> bool:
        """Cooperatively cancel an in-flight asynchronous MDO optimization without resetting state."""
        if self._active_mdo_run_id is None:
            return False
        self._mdo_cancel_event.set()
        self._run_counter += 1
        self._active_mdo_run_id = None
        self.solve_cancelled.emit()
        self.status_message.emit("MDO optimization cancelled by user; active DesignState preserved.")
        return True

    def request_mdo_optimization(
        self,
        updates: Optional[Mapping[str, Any]] = None,
        *,
        config: Optional[MDOConfig] = None,
        population_size: int = 6,
        autonomous_iters_max: int = 3,
        enable_slsqp_polish: bool = True,
        slsqp_max_iters: int = 1,
        auto_scale_geometry: bool = False,
    ) -> Optional[int]:
        """Validate GATE-08-05 MDO config & optional edits, then dispatch NSGA-II + SLSQP off GUI thread."""
        self._require_idle()
        self._check_calibration()
        cfg = config or MDOConfig(
            population_size=population_size,
            autonomous_iters_max=autonomous_iters_max,
            enable_slsqp_polish=enable_slsqp_polish,
            slsqp_max_iters=slsqp_max_iters,
            auto_scale_geometry=auto_scale_geometry,
        )
        try:
            cfg.validate(self._graph)
        except ValueError as exc:
            msg = f"Invalid MDO configuration: {exc}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        candidate = self._state
        merged_updates = normalize_parameter_updates(updates or {}, graph=self._graph, validate_enums=False)
        if candidate["viewport_3d_backend"] != self._active_viewport_backend:
            merged_updates["viewport_3d_backend"] = self._active_viewport_backend
        if merged_updates:
            violations = self._validate_user_updates(merged_updates)
            if violations:
                msg = f"Invalid design parameter edit before MDO: {len(violations)} violation(s): {violations[0]}"
                self.validation_error.emit(msg)
                self.status_message.emit(msg)
                return None
            try:
                prev_state = candidate
                candidate = self._editor_candidate(merged_updates, "ui_spec_edit_pre_mdo")
            except (ValueError, DesignStateValidationError) as exc:
                msg = f"Invalid design parameter edit before MDO: {exc}"
                self.validation_error.emit(msg)
                self.status_message.emit(msg)
                return None
            candidate, _ = self._invalidate_3d_state_if_physics_changed(
                prev_state, candidate, reason="ui_spec_edit_pre_mdo"
            )
            self._discard_pareto()
            self._state = candidate
            self._gate_report = self._gate_engine.evaluate_all(self._state)
            self.state_changed.emit(self._state)
            self.gates_updated.emit(self._gate_report, self._state)

        self._mdo_cancel_event.set()
        cancel_ev = threading.Event()
        self._mdo_cancel_event = cancel_ev

        self._pareto_auto_scale = cfg.auto_scale_geometry
        self._run_counter += 1
        run_id = self._run_counter
        self._active_run_id = None
        self._active_mdo_run_id = run_id

        worker = MDOWorker(
            run_id=run_id,
            seed_state=candidate,
            config=cfg,
            graph=self._graph,
            gate_engine=self._gate_engine,
            golden_snapshot=self._golden_snapshot,
            cancel_event=cancel_ev,
            catalog_repository=self._catalog,
            calibration_model=self._active_calibration_model(),
        )
        self._in_flight_mdo_signals[run_id] = worker.signals
        worker.signals.started.connect(self._on_mdo_worker_started, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.progress.connect(self._on_mdo_worker_progress, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_mdo_worker_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_mdo_worker_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.mdo_started.emit(run_id)
        self.status_message.emit(
            f"Running Async MDO #{run_id} (NSGA-II + SLSQP, cap={cfg.autonomous_iters_max}<=15 iters) off UI thread..."
        )
        self._thread_pool.start(worker)
        return run_id

    @QtCore.Slot(int, int)
    def _on_mdo_worker_started(self, run_id: int, worker_tid: int) -> None:
        self._last_mdo_worker_tid = worker_tid

    @QtCore.Slot(int, object)
    def _on_mdo_worker_progress(self, run_id: int, summary: MDOGenerationSummary) -> None:
        if run_id != self._run_counter:
            return
        self.mdo_progress.emit(run_id, summary)
        self.status_message.emit(
            f"MDO #{run_id} gen {summary.generation}/{summary.max_generations}: "
            f"feasible={summary.feasible_count}/{summary.evaluated_total}, "
            f"U_best={summary.best_utility:.4f}, TSFC={summary.best_tsfc:.5f}"
        )

    @QtCore.Slot(int, object, int)
    def _on_mdo_worker_finished(self, run_id: int, result: MDOResult, worker_tid: int) -> None:
        self._in_flight_mdo_signals.pop(run_id, None)
        self._last_mdo_worker_tid = worker_tid
        if run_id == self._active_mdo_run_id:
            self._active_mdo_run_id = None
        if run_id != self._run_counter or result.cancelled:
            return

        prev_state = self._state
        final_state = result.best_state
        gate_report = result.best_pipeline_result.gate_report
        final_state, invalidated = self._invalidate_3d_state_if_physics_changed(
            prev_state, final_state, reason="mdo_optimization"
        )
        if invalidated:
            gate_report = self._gate_engine.evaluate_all(final_state)
        if final_state["viewport_3d_backend"] != self._active_viewport_backend:
            final_state = final_state.with_updates(
                {"viewport_3d_backend": self._active_viewport_backend},
                graph=self._graph,
                provenance="viewport_backend_reconcile_mdo",
                validate_ranges=False,
            )
            gate_report = self._gate_engine.evaluate_all(final_state)

        self._active_mdo_run_id = None
        result = replace(result, best_state=final_state, best_pipeline_result=replace(
            result.best_pipeline_result, final_state=final_state, gate_report=gate_report))
        self._pareto_binding = self._pareto_fingerprint(final_state)
        self._pareto_run_id = run_id
        self._last_mdo_result = result
        self._latest_result = result.best_pipeline_result
        self._state = final_state
        self._gate_report = gate_report

        self._ledger.record(
            "MDO_NSGA2_RUN",
            {
                "run_id": run_id,
                "backend": result.backend_used,
                "autonomous_iters_used": result.autonomous_iters_used,
                "autonomous_iters_max": result.autonomous_iters_max,
                "evaluations_count": result.evaluations_count,
                "feasible_count": result.feasible_count,
                "pareto_front_size": len(result.pareto_front),
                "initial_utility": round(result.initial_utility, 6),
                "best_utility": round(result.best_utility, 6),
                "elapsed_s": round(result.elapsed_s, 4),
                "worker_off_gui_thread": (worker_tid != self._main_thread_ident),
            },
            actor="mdo_nsga2_optimizer",
            state_sha256=self._state.state_sha256,
        )
        self._ledger.record(
            "GATE_EVALUATION",
            {
                "run_id": run_id,
                "trigger": "mdo_optimization_complete",
                "overall_verdict": self._gate_report.overall_verdict,
                "hard_block_passed": self._gate_report.hard_block_passed,
                "hard_block_failed": self._gate_report.hard_block_failed,
                "warning_triggered": self._gate_report.warning_triggered,
                "report_sha256": self._gate_report.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )

        # Record winning feasible MDO point into session trade-off history
        f_net = float(self._state["F_net_N"])
        tsfc_tot = float(self._state["tsfc_total_tank_kg_N_h"])
        dry_mass = float(self._state["engine_dry_mass_total_kg"])
        self._history.append(
            SolveHistoryPoint(
                run_id=run_id,
                label=f"MDO#{run_id}",
                F_net_N=f_net,
                tsfc_total_kg_N_h=tsfc_tot,
                dry_mass_kg=dry_mass,
                N_des_rpm=float(self._state["N_des_rpm"]),
                utility_score=float(self._state["mdo_composite_utility_score"]),
                hard_block_failed=self._gate_report.hard_block_failed,
                overall_verdict=self._gate_report.overall_verdict,
                elapsed_s=result.elapsed_s,
                state_sha256=self._state.state_sha256,
            )
        )
        if len(self._history) > 64:
            self._history = self._history[-64:]

        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.history_updated.emit(tuple(self._history))
        self.mdo_completed.emit(result)
        self.status_message.emit(
            f"MDO #{run_id} done in {result.elapsed_s:.2f} s ({result.backend_used}) | "
            f"Feasible={result.feasible_count}/{result.evaluations_count}, Pareto={len(result.pareto_front)} | "
            f"U: {result.initial_utility:.4f} -> {result.best_utility:.4f} | "
            f"Iters={result.autonomous_iters_used}/{result.autonomous_iters_max}"
        )

    @QtCore.Slot(int, str)
    def _on_mdo_worker_failed(self, run_id: int, error_message: str) -> None:
        self._in_flight_mdo_signals.pop(run_id, None)
        if run_id != self._run_counter:
            return
        self._active_mdo_run_id = None
        self.mdo_failed.emit(error_message)
        self.status_message.emit(f"MDO #{run_id} failed: {error_message.splitlines()[0]}")

    def request_llm_advice(
        self,
        query: str,
        *,
        provider: Optional[str] = None,
        subsystem: Optional[str] = None,
    ) -> int:
        """Dispatch Local-RAG + Cloud/Offline LLM Advisor asynchronously off the Qt GUI thread."""
        eff_provider = provider or "disabled_offline_deterministic"
        eff_sub = subsystem if subsystem else None
        self._llm_query_counter += 1
        qid = self._llm_query_counter

        worker = LLMAdvisorWorker(
            query_id=qid,
            advisor=self.llm_advisor,
            query=query,
            state=self._state,
            gate_report=self._gate_report,
            provider=eff_provider,
            subsystem=eff_sub,
        )
        self._in_flight_llm_signals[qid] = worker.signals
        worker.signals.finished.connect(self._on_llm_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_llm_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.llm_started.emit(query[:80])
        self.status_message.emit(f"Running 100% Local-RAG Advisor ({eff_provider})...")
        self._thread_pool.start(worker)
        return qid

    def request_gate_fix(
        self,
        gate_id: str,
        *,
        provider: Optional[str] = None,
    ) -> int:
        """Dispatch 1-Click AI Diagnose & Fix Selected Gate (with real FastMDAPipeline What-If) off GUI thread."""
        eff_provider = provider or "disabled_offline_deterministic"
        self._llm_query_counter += 1
        qid = self._llm_query_counter

        worker = GateFixWorker(
            query_id=qid,
            advisor=self.llm_advisor,
            gate_id=gate_id,
            state=self._state,
            gate_report=self._gate_report,
            provider=eff_provider,
        )
        self._in_flight_llm_signals[qid] = worker.signals
        worker.signals.finished.connect(self._on_llm_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_llm_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.llm_started.emit(f"Gate Fixer: {gate_id}")
        self.status_message.emit(
            f"Running 1-Click AI Gate Fixer for {gate_id} ({eff_provider}) with deterministic FastMDAPipeline What-If..."
        )
        self._thread_pool.start(worker)
        return qid

    def request_mission_brief(
        self,
        brief_text: str,
        *,
        provider: Optional[str] = None,
    ) -> int:
        """Dispatch Natural-Language Mission Brief -> Preset/Seed translator off the Qt GUI thread."""
        eff_provider = provider or "disabled_offline_deterministic"
        self._llm_query_counter += 1
        qid = self._llm_query_counter

        worker = MissionBriefWorker(
            query_id=qid,
            advisor=self.llm_advisor,
            brief_text=brief_text,
            state=self._state,
            gate_report=self._gate_report,
            provider=eff_provider,
        )
        self._in_flight_llm_signals[qid] = worker.signals
        worker.signals.finished.connect(self._on_llm_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_llm_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.llm_started.emit(f"Mission Brief: {brief_text[:60]}")
        self.status_message.emit(
            f"Translating Mission Brief ({eff_provider}) with deterministic FastMDAPipeline What-If..."
        )
        self._thread_pool.start(worker)
        return qid

    def request_mdo_tradeoff_narrative(
        self,
        *,
        provider: Optional[str] = None,
    ) -> int:
        """Dispatch MDO Pareto Trade-Off Narrator off the Qt GUI thread."""
        eff_provider = provider or "disabled_offline_deterministic"
        self._llm_query_counter += 1
        qid = self._llm_query_counter

        worker = MDONarratorWorker(
            query_id=qid,
            advisor=self.llm_advisor,
            mdo_result=self._last_mdo_result,
            state=self._state,
            gate_report=self._gate_report,
            history=tuple(self._history),
            provider=eff_provider,
        )
        self._in_flight_llm_signals[qid] = worker.signals
        worker.signals.finished.connect(self._on_llm_finished, QtCore.Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_llm_failed, QtCore.Qt.ConnectionType.QueuedConnection)

        self.llm_started.emit("MDO Pareto Trade-Off Narrator")
        self.status_message.emit(f"Analyzing MDO Pareto Trade-Off frontier ({eff_provider})...")
        self._thread_pool.start(worker)
        return qid

    @QtCore.Slot(int, object)
    def _on_llm_finished(self, qid: int, resp: AdvisorResponse) -> None:
        self._in_flight_llm_signals.pop(qid, None)
        if qid != self._llm_query_counter:
            return
        self._ledger.record(
            "LLM_ADVISOR_QUERY",
            {
                "query_id": qid,
                "provider_requested": resp.provider_requested,
                "provider_used": resp.provider_used,
                "citations": [c.label() for c in resp.citations],
                "citation_grounding_rate_pct": resp.citation_grounding_rate_pct,
                "rag_sha256_verified_pct": resp.rag_sha256_verified_pct,
                "proposed_card_ids": [c.card_id for c in resp.proposed_diff_cards],
                "veto_reasons": list(resp.veto_reasons),
                "web_search_enabled": False,
                "cad_upload_blocked": True,
            },
            actor="cloud_llm_advisor",
            state_sha256=self._state.state_sha256,
        )
        for card in resp.proposed_diff_cards:
            self._ledger.record(
                "HITL_DIFF_PROPOSED",
                {
                    "card_id": card.card_id,
                    "action_id": card.action_id,
                    "changed_params": [c.name for c in card.changes],
                    "citations": [ci.label() for ci in card.citations],
                    "card_sha256": card.card_sha256,
                },
                actor=card.proposed_by,
                state_sha256=self._state.state_sha256,
            )
        self.llm_completed.emit(resp)
        # Emit in reverse rank order so card[0] (the top-ranked What-If candidate) stays active in UI
        for card in reversed(resp.proposed_diff_cards):
            self.hitl_card_updated.emit(card)
        self.status_message.emit(
            f"Advisor ({resp.provider_used}) complete: {len(resp.citations)} SHA-256 local citations, "
            f"grounding={resp.citation_grounding_rate_pct:.1f}%, vetoes={len(resp.veto_reasons)}, "
            f"trace={len(resp.tool_trace)} steps"
        )

    @QtCore.Slot(int, str)
    def _on_llm_failed(self, qid: int, error_message: str) -> None:
        self._in_flight_llm_signals.pop(qid, None)
        if qid != self._llm_query_counter:
            return
        self.llm_failed.emit(error_message)
        self.status_message.emit(f"Advisor error: {error_message}")

    def propose_hitl_action(
        self,
        action_id: str,
        *,
        proposed_updates: Optional[Mapping[str, Any]] = None,
        rationale: str = "",
        citations: Optional[Sequence[DiffCitation]] = None,
    ) -> Optional[HITLDiffCard]:
        """Create a PENDING_HITL Diff Card from the 63-action catalog (NEVER auto-applied)."""
        try:
            action = self._hitl_guard.get_action(action_id)
            updates = dict(proposed_updates) if proposed_updates is not None else dict(action.default_patch)
            if not updates:
                msg = (
                    f"Action {action_id} ({action.subsystem_id}) is an advisory/workflow action "
                    "without an automatic single-parameter patch; supply explicit parameter_updates."
                )
                self.validation_error.emit(msg)
                self.status_message.emit(msg)
                return None

            cits: Tuple[DiffCitation, ...]
            if citations is not None:
                cits = tuple(citations)
            else:
                rag_hits = self.rag_engine.query(
                    action.action_description,
                    category=action.subsystem_id,
                    top_k=3,
                    web_search=False,
                )
                if not rag_hits.chunks:
                    rag_hits = self.rag_engine.query(
                        action.action_description,
                        category=None,
                        top_k=3,
                        web_search=False,
                    )
                cits = tuple(
                    DiffCitation(
                        paper_id=c.paper_id,
                        page=c.page,
                        snippet=c.snippet,
                        sha256_verified=c.sha256_verified,
                    )
                    for c in rag_hits.chunks[:3]
                )

            # Pre-validate safety locks and compute real FastMDAPipeline What-If preview before showing card
            self._hitl_guard.validate_proposed_updates(updates)
            what_if_dict = evaluate_diff_what_if(
                self._state,
                self._gate_report,
                updates,
                graph=self._graph,
                pipeline=self.llm_advisor._pipeline,
                gate_engine=self._gate_engine,
            ).to_dict()

            card = self._hitl_guard.propose_diff_card(
                action_id=action_id,
                current_state=self._state,
                parameter_updates=updates,
                rationale=rationale or action.action_description,
                citations=cits,
                citation_grounding_rate_pct=100.0 if cits else 0.0,
                proposed_by="advisor_hitl_proposal",
                what_if_preview=what_if_dict,
            )
        except (HITLPolicyViolationError, HITLSelfApprovalError, KeyError, CloudPrivacyViolationError) as exc:
            msg = f"HITL Diff Card proposal blocked: {exc}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        self._ledger.record(
            "HITL_DIFF_PROPOSED",
            {
                "card_id": card.card_id,
                "action_id": card.action_id,
                "changed_params": [c.name for c in card.changes],
                "citations": [ci.label() for ci in card.citations],
                "card_sha256": card.card_sha256,
            },
            actor="advisor_hitl_proposal",
            state_sha256=self._state.state_sha256,
        )
        self.hitl_card_updated.emit(card)
        self.status_message.emit(
            f"Proposed HITL Diff Card {card.card_id} ({card.action_id}) — awaiting explicit Engineer Approve/Reject."
        )
        return card

    def approve_hitl_card(
        self,
        card_id: str,
        *,
        engineer_id: str = "lead_engineer",
        decision_note: str = "",
        run_solve: bool = True,
    ) -> Optional[HITLDiffCard]:
        """Explicit Engineer HITL Approve: applies Diff Card and runs deterministic AST gates."""
        try:
            outcome = self._hitl_guard.approve(
                card_id,
                current_state=self._state,
                engineer_id=engineer_id,
                note=decision_note,
            )
        except (HITLPolicyViolationError, HITLSelfApprovalError, HITLStaleStateError, KeyError) as exc:
            msg = f"HITL Approve blocked: {exc}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        prev_state = self._state
        new_state, invalidated = self._invalidate_3d_state_if_physics_changed(
            prev_state, outcome.new_state, reason=f"hitl_diff_approved:{outcome.card.card_id}"
        )
        self._discard_pareto()
        self._state = new_state
        self._gate_report = self._gate_engine.evaluate_all(self._state) if invalidated else outcome.gate_report
        updated_card = outcome.card
        self._ledger.record(
            "HITL_DIFF_APPROVED",
            {
                "card_id": updated_card.card_id,
                "action_id": updated_card.action_id,
                "engineer_id": engineer_id,
                "note": updated_card.decision_note,
                "applied_changes": {c.name: c.new_value for c in updated_card.changes},
                "card_sha256": updated_card.card_sha256,
            },
            actor=f"engineer:{engineer_id}",
            state_sha256=self._state.state_sha256,
        )
        self._ledger.record(
            "GATE_EVALUATION",
            {
                "trigger": f"hitl_diff_approved:{updated_card.card_id}",
                "overall_verdict": self._gate_report.overall_verdict,
                "hard_block_passed": self._gate_report.hard_block_passed,
                "hard_block_failed": self._gate_report.hard_block_failed,
                "report_sha256": self._gate_report.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )

        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.hitl_card_updated.emit(updated_card)
        self.status_message.emit(
            f"Engineer APPROVED {updated_card.card_id} ({updated_card.action_id}) -> "
            f"Deterministic Verdict: {self._gate_report.overall_verdict}."
        )
        if run_solve:
            prev_f = float(prev_state["F_sls_target_N"])
            new_f = float(self._state["F_sls_target_N"])
            auto_scale = updated_card.auto_scale_geometry
            if auto_scale is None:
                auto_scale = abs(new_f - prev_f) / max(1.0, prev_f) > 0.05
            self.request_fast_mda_solve(auto_scale_geometry=auto_scale, policy=updated_card.solve_policy)
        return updated_card

    def reject_hitl_card(
        self,
        card_id: str,
        *,
        engineer_id: str = "lead_engineer",
        decision_note: str = "",
    ) -> Optional[HITLDiffCard]:
        """Explicit Engineer HITL Reject: preserves immutable DesignState untouched."""
        try:
            outcome = self._hitl_guard.reject(
                card_id,
                current_state=self._state,
                engineer_id=engineer_id,
                reason=decision_note,
            )
        except (HITLPolicyViolationError, HITLSelfApprovalError, KeyError) as exc:
            msg = f"HITL Reject blocked: {exc}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        updated_card = outcome.card
        self._ledger.record(
            "HITL_DIFF_REJECTED",
            {
                "card_id": updated_card.card_id,
                "action_id": updated_card.action_id,
                "engineer_id": engineer_id,
                "reason": updated_card.decision_note,
                "card_sha256": updated_card.card_sha256,
            },
            actor=f"engineer:{engineer_id}",
            state_sha256=self._state.state_sha256,
        )
        self.hitl_card_updated.emit(updated_card)
        self.status_message.emit(
            f"Engineer REJECTED {updated_card.card_id} ({updated_card.action_id}); DesignState unchanged."
        )
        return updated_card

    # -------------------------------------------------------------------------
    # Milestone M4: Hybrid Remote Job Bundle v1.0, Safe 3D Import, Audit & HITL
    # -------------------------------------------------------------------------
    def preview_template_drift(
        self,
        *,
        template_root: Optional[Path] = None,
    ) -> TemplateDriftAudit:
        """Run read-only template drift & IN718 safety audit against current immutable DesignState."""
        t_root = Path(template_root).resolve() if template_root is not None else self._graph.repo_root
        return audit_template_drift(self._state, t_root)

    def ssh_worker_v1_1_readiness(self) -> Dict[str, Any]:
        """Return read-only v1.1 SSH/TLS+MFA security readiness summary (GATE-08-10)."""
        return describe_v1_1_readiness(self._state)

    def design_freeze_readiness(self) -> DesignFreezeReadiness:
        """Return live GATE-08-14 Design Freeze HITL readiness checklist."""
        return evaluate_design_freeze_readiness(self._state, self._gate_report, graph=self._graph)

    def v2_job_history(self):
        for job in reversed(self._v2_jobs.values()):
            try:
                job.check_live(self.state, self.graph, self.mission_spec)
            except (ValueError, RuntimeError, KeyError, ArithmeticError):
                yield job, "STALE"
            else:
                yield job, "LIVE"

    def export_remote_job_bundle_v2(self, output_zip, *, hitl_approved, engineer_id,
                                    decision_note="", remote_worker_target=None):
        from turbojet_studio.remote.job_bundle_v2 import export_job_bundle_v2
        from turbojet_studio.remote.job_bundle_v1 import REMOTE_WORKER_TARGETS
        try:
            if self.is_solving or self.design_mode != DesignMode.BLANK_SHEET:
                raise ValueError("V2 requires an idle BLANK_SHEET design")
            target = remote_worker_target or self._state["remote_worker_target"]
            if target not in REMOTE_WORKER_TARGETS:
                raise ValueError("Invalid worker target")
            receipt = export_job_bundle_v2(self._state, output_zip, graph=self._graph,
                                           mission=self.mission_spec, hitl_approved=hitl_approved,
                                           engineer_id=engineer_id, decision_note=decision_note,
                                           catalog_repository=self._catalog)
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            return self._v2_blocked("EXPORT", exc)
        self._v2_jobs[receipt.identity.job_id] = self._last_bundle_export = receipt
        self._state = self._state.with_updates(
            dict(remote_dispatch_hitl_approved=True, job_bundle_manifest_sha256_verified=True,
                 remote_worker_target=target), graph=self._graph, provenance="remote_bundle_v2")
        self._gate_report = self._gate_engine.evaluate_all(self._state)
        self._ledger.record("REMOTE_JOB_BUNDLE_V2", dict(job_id=receipt.identity.job_id,
                            bundle_sha256=receipt.bundle_sha256, contract_sha256=receipt.identity.contract_sha256),
                            actor=receipt.engineer_id, state_sha256=receipt.identity.state_sha256)
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.remote_bundle_exported.emit(receipt)
        return receipt

    def _v2_blocked(self, action, exc):
        msg = f"Remote V2 {action} blocked: {exc}"
        self._ledger.record("REMOTE_V2_"+action+"_BLOCKED", dict(reason=str(exc)),
                            actor="studio_controller", state_sha256=self._state.state_sha256)
        self.validation_error.emit(msg)
        self.status_message.emit(msg)

    def export_remote_job_bundle(
        self,
        output_zip: Path,
        *,
        hitl_approved: bool,
        engineer_id: str,
        decision_note: str = "",
        remote_worker_target: Optional[str] = None,
        template_root: Optional[Path] = None,
        sync_templates_from_state: bool = False,
    ) -> Optional[JobBundleExportResult]:
        """Dispatch by design mode. Legacy templates are never used on a blank sheet."""
        if self.design_mode == DesignMode.BLANK_SHEET:
            return self.export_remote_job_bundle_v2(output_zip, hitl_approved=hitl_approved,
                engineer_id=engineer_id, decision_note=decision_note, remote_worker_target=remote_worker_target)
        if self.is_solving:
            msg = "Cannot export Remote Job Bundle v1.0 while Fast MDA or MDO solve is still running."
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None
        try:
            res = export_job_bundle_v1(
                self._state,
                Path(output_zip),
                graph=self._graph,
                hitl_approved=hitl_approved,
                engineer_id=engineer_id,
                decision_note=decision_note,
                remote_worker_target=remote_worker_target,
                repo_root=self._graph.repo_root,
                template_root=template_root,
                sync_templates_from_state=sync_templates_from_state,
                audit_ledger=self._ledger,
            )
        except (JobBundleError, ValueError, OSError) as exc:
            msg = f"Remote Job Bundle v1.0 export blocked: {exc}"
            self._ledger.record(
                "REMOTE_JOB_BUNDLE_EXPORT_BLOCKED",
                {
                    "reason": str(exc),
                    "hitl_approved": bool(hitl_approved),
                    "engineer_id": str(engineer_id),
                },
                actor="studio_controller",
                state_sha256=self._state.state_sha256,
            )
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        self._last_bundle_export = res
        self._state = self._state.with_updates(
            {
                "remote_dispatch_hitl_approved": True,
                "job_bundle_manifest_sha256_verified": True,
                "job_bundle_size_max_pct_limit": round(res.size_pct_of_limit, 3),
                "job_bundle_template_drift_max_pct": round(res.template_audit.max_drift_pct, 6),
                "remote_worker_target": res.remote_worker_target,
            },
            graph=self._graph,
            provenance=f"remote_bundle_v1_exported:{res.engineer_id}",
            validate_ranges=False,
        )
        self._gate_report = self._gate_engine.evaluate_all(self._state)
        self._ledger.record(
            "GATE_EVALUATION",
            {
                "trigger": "remote_job_bundle_v1_export",
                "bundle_sha256": res.bundle_sha256,
                "overall_verdict": self._gate_report.overall_verdict,
                "hard_block_passed": self._gate_report.hard_block_passed,
                "hard_block_failed": self._gate_report.hard_block_failed,
                "report_sha256": self._gate_report.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.remote_bundle_exported.emit(res)
        self.status_message.emit(
            f"Exported Job Bundle v1.0 -> {res.output_zip_path.name} "
            f"({res.size_bytes / 1024.0:.1f} KiB = {res.size_pct_of_limit:.1f}% of 1 MiB, "
            f"{res.file_count} files, drift={res.template_audit.max_drift_pct:.4f}%, "
            f"SHA={res.bundle_sha256[:12]})"
        )
        return res

    def import_remote_3d_results_v2(self, results_zip, *, extract_root=None):
        from turbojet_studio.remote.contract_auditor import audit_3d_contracts_v2
        try:
            if self.is_solving or self.design_mode != DesignMode.BLANK_SHEET:
                raise ValueError("V2 requires an idle BLANK_SHEET design")
            imported = safe_import_results_bundle(results_zip, extract_root or self._ensure_session_staging_dir(),
                repo_root=self._graph.repo_root, v2_jobs=self._v2_jobs, audit_ledger=self._ledger)
            receipt = self._v2_jobs[imported.job_id]
            receipt.check_live(self._state, self._graph, self.mission_spec)
            report = audit_3d_contracts_v2(imported, receipt)
            self._last_attempted_audit = report
            self._ledger.record("REMOTE_3D_CONTRACT_AUDIT_V2", dict(job_id=imported.job_id,
                audit_sha256=report.audit_sha256, verdict=report.overall_contract_verdict),
                actor="deterministic_contract_auditor", state_sha256=self._state.state_sha256)
            if report.rejected_count:
                raise ContractAuditError("REJECT " + str({k:v.reasons for k,v in report.gates.items()
                                                           if v.status == "REJECT"}))
            return self._apply_remote_import(imported, report)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, RecursionError) as exc:
            return self._v2_blocked("IMPORT", exc)

    def import_remote_3d_results(
        self,
        results_zip: Path,
        *,
        extract_root: Optional[Path] = None,
        require_manifest: bool = True,
        strict_allowlist: bool = True,
        expected_state_sha256: Optional[str] = None,
    ) -> Optional[RemoteImportAndAuditResult]:
        """Safely extract and audit in the active design mode."""
        if self.design_mode == DesignMode.BLANK_SHEET:
            return self.import_remote_3d_results_v2(results_zip, extract_root=extract_root)
        if self.is_solving:
            msg = "Cannot import 3D solver results while Fast MDA or MDO solve is still running."
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None
        stage_dir = (
            Path(extract_root)
            if extract_root is not None
            else self._ensure_session_staging_dir()
        )
        try:
            imp_res = safe_import_results_bundle(
                Path(results_zip),
                stage_dir,
                repo_root=self._graph.repo_root,
                require_manifest=require_manifest,
                strict_allowlist=strict_allowlist,
                expected_state_sha256=expected_state_sha256,
                audit_ledger=self._ledger,
                state_sha256_for_ledger=self._state.state_sha256,
            )
        except (SafeImportSecurityError, OSError) as exc:
            msg = f"3D Results import blocked (GATE-08-10): {exc}"
            self._ledger.record(
                "REMOTE_3D_IMPORT_BLOCKED",
                {"zip_name": Path(results_zip).name, "reason": str(exc)},
                actor="safe_results_importer",
                state_sha256=self._state.state_sha256,
            )
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        try:
            audit_rep = audit_3d_contracts(
                stage_dir,
                repo_root=self._graph.repo_root,
                audit_ledger=self._ledger,
                state_sha256_for_ledger=self._state.state_sha256,
            )
        except ContractAuditError as exc:
            msg = f"3D Contract Audit failed: {exc}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        return self._apply_remote_import(imp_res, audit_rep)

    def _apply_remote_import(self, imp_res, audit_rep):
        new_state = apply_contract_audit_to_state(
            self._state,
            audit_rep,
            graph=self._graph,
            provenance=f"remote_3d_import:{imp_res.zip_path.name}",
        )
        gate_rep = self._gate_engine.evaluate_all(new_state)
        freeze_ready = evaluate_design_freeze_readiness(new_state, gate_rep, graph=self._graph)

        self._last_attempted_audit = self._last_remote_audit = audit_rep
        self._state = new_state
        self._gate_report = gate_rep

        self._ledger.record(
            "GATE_EVALUATION",
            {
                "trigger": f"remote_3d_import_audit:{imp_res.zip_path.name}",
                "overall_verdict": gate_rep.overall_verdict,
                "contract_verdict": audit_rep.overall_contract_verdict,
                "passed_3d": audit_rep.passed_count,
                "pending_3d": audit_rep.pending_count,
                "rejected_3d": audit_rep.rejected_count,
                "hard_block_passed": gate_rep.hard_block_passed,
                "hard_block_failed": gate_rep.hard_block_failed,
                "report_sha256": gate_rep.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )

        combined = RemoteImportAndAuditResult(
            import_result=imp_res,
            audit_report=audit_rep,
            gate_report=gate_rep,
            updated_state=new_state,
            design_freeze_readiness=freeze_ready,
        )
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.remote_results_imported.emit(combined)
        self.status_message.emit(
            f"Imported {len(imp_res.extracted_files)} verified 3D files | "
            f"3D Audit: {audit_rep.passed_count}/7 PASS, {audit_rep.pending_count} PENDING, "
            f"{audit_rep.rejected_count} REJECT | Verdict: {gate_rep.overall_verdict}"
        )
        return combined

    def sign_design_freeze_hitl(
        self,
        *,
        engineer_id: str,
        signed: bool = True,
        decision_note: str = "",
        qa_hil_evidence: Optional[Mapping[str, Any]] = None,
    ) -> Optional[GateReport]:
        """Execute Human Engineer HITL #3 Design Freeze Sign-Off (GATE-08-14)."""
        if self.is_solving:
            msg = "Cannot execute Design Freeze HITL sign-off while Fast MDA or MDO solve is still running."
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None
        try:
            new_state, gate_rep, readiness = apply_design_freeze_hitl(
                self._state,
                graph=self._graph,
                gate_engine=self._gate_engine,
                engineer_id=engineer_id,
                signed=signed,
                decision_note=decision_note,
                qa_hil_evidence=qa_hil_evidence,
                audit_ledger=self._ledger,
            )
        except (JobBundleHITLRequiredError, ContractAuditError, DesignStateValidationError) as exc:
            msg = f"Design Freeze HITL blocked: {exc}"
            self._ledger.record(
                "DESIGN_FREEZE_HITL_BLOCKED",
                {"engineer_id": str(engineer_id), "reason": str(exc)},
                actor="studio_controller",
                state_sha256=self._state.state_sha256,
            )
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
            return None

        pending = self._pending_build
        self._pending_build = None
        if (pending and pending[0] is self.state and new_state["design_freeze_engineer_signed"]
                and gate_rep.overall_verdict == "ACCEPT"):
            from ..manufacturing import record_build_review
            from hashlib import file_digest
            _, actor, build, source = pending
            try:
                with source.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != build["build_file_sha256"]:
                        raise ValueError("Build file changed after review")
                record_build_review(new_state, self.ledger, engineer_id=actor, build=build)
            except (OSError, ValueError, RuntimeError) as exc:
                self.validation_error.emit(f"Repeat build review: {exc}")
        self._review = None
        self._state = new_state
        self._gate_report = gate_rep
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.design_freeze_updated.emit(self._gate_report)

        if gate_rep.overall_verdict == "ACCEPT":
            self.status_message.emit(
                f"DESIGN FREEZE ACCEPTED (GATE-08-14 PASS, 102/102 HB) — signed by engineer '{engineer_id}'."
            )
        else:
            msg = f"Design Freeze REJECTED (GATE-08-14): {readiness.summary}"
            self.validation_error.emit(msg)
            self.status_message.emit(msg)
        return gate_rep

    # -------------------------------------------------------------------------
    # UI Sprint 2 MVC Hooks: Maps, Pareto Selection & Explicit Calibration Store
    # -------------------------------------------------------------------------
    def attach_component_maps(self, repo, *, run_solve: bool = True) -> DesignState:
        """Attach validated Tabular/Analytical component maps to immutable state and optionally re-solve."""
        self._require_idle()
        prev = self._state
        from ..solvers.maps.map_repository import MapRepository
        repo = MapRepository.from_dict(repo.to_dict())
        from ..core.design_state import _deep_unfreeze
        if _deep_unfreeze(prev.auxiliary_context.get("component_maps", {})) == repo.to_dict():
            return prev
        candidate = repo.attach(prev, graph=self._graph)
        self._latest_result = self._pending_build = None
        candidate, _ = self._invalidate_3d_state_if_physics_changed(prev, candidate, reason="component_maps")
        self._publish_edit(
            candidate,
            "ATTACH_COMPONENT_MAPS",
            {"map_sha256": repo.map_sha256, "maps": sorted(repo.to_dict().keys())},
        )
        self.status_message.emit(f"Attached component maps (SHA={repo.map_sha256[:12]}).")
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=False)
        return self._state

    def reset_component_maps(self, *, run_solve: bool = True) -> DesignState:
        """Clear attached tabular component maps and revert to analytical maps."""
        self._require_idle()
        prev = self._state
        if not prev.auxiliary_context.get("component_maps"):
            return prev
        from ..solvers.maps.map_repository import MapRepository
        candidate = MapRepository().attach(prev, graph=self._graph)
        self._latest_result = self._pending_build = None
        candidate, _ = self._invalidate_3d_state_if_physics_changed(prev, candidate, reason="reset_component_maps")
        self._publish_edit(candidate, "RESET_COMPONENT_MAPS", {"mode": "analytical"})
        self.status_message.emit("Reset component maps to analytical baseline.")
        if run_solve:
            self.request_fast_mda_solve(auto_scale_geometry=False)
        return self._state

    def apply_pareto_candidate(self, candidate_id: int) -> DesignState:
        """Apply a strictly feasible NSGA-II Pareto candidate from the last MDO run."""
        self._require_idle()
        if self._last_mdo_result is None:
            raise ValueError("No MDO Pareto results available in current session")
        cand = next((c for c in self._last_mdo_result.pareto_front if c.candidate_id == int(candidate_id)), None)
        if cand is None:
            raise ValueError(f"Feasible Pareto candidate #{candidate_id} not found")
        if not cand.feasible or cand.hard_block_failed > 0:
            raise ValueError(f"Pareto candidate #{candidate_id} is not feasible")

        prev_state = self._state
        from ..core.parameter_provenance import get_locked_parameters
        from ..mdo.candidate_evaluation import CandidateEvaluation
        locks = get_locked_parameters(prev_state)
        if self._pareto_binding != self._pareto_fingerprint(prev_state) or locks.intersection(cand.x_values):
            self._discard_pareto()
            raise ValueError("Stale Pareto results. Run MDO again.")
        seed = apply_parameter_updates(prev_state, cand.x_values, graph=self.graph,
            source=ParameterSource.MDO, writer="ParetoApply", validate_ranges=False)
        pipeline = FastMDAPipeline(self.graph, gate_engine=self._gate_engine,
            golden_snapshot=self._golden_snapshot, catalog_repository=self._catalog,
            calibration_model=self._active_calibration_model())
        result = pipeline.solve(seed, validate_ranges=False, auto_scale_geometry=self._pareto_auto_scale,
            policy=SolvePolicy(locked_keys=locks, optimizer_keys=frozenset(cand.x_values)))
        if not CandidateEvaluation(cand.x_values, result).feasible:
            raise ValueError("Re-solved Pareto candidate is infeasible")
        new_state, gate_rep = result.final_state, result.gate_report
        new_state, invalidated = self._invalidate_3d_state_if_physics_changed(
            prev_state, new_state, reason=f"pareto_candidate_{cand.candidate_id}", preview=True
        )
        if invalidated:
            gate_rep = self._gate_engine.evaluate_all(new_state)
        if new_state["viewport_3d_backend"] != self._active_viewport_backend:
            new_state = new_state.with_updates(
                {"viewport_3d_backend": self._active_viewport_backend},
                graph=self._graph,
                provenance="viewport_backend_reconcile_pareto",
                validate_ranges=False,
            )
            gate_rep = self._gate_engine.evaluate_all(new_state)

        result = replace(result, final_state=new_state, gate_report=gate_rep)
        if not CandidateEvaluation(cand.x_values, result).feasible:
            raise ValueError("Pareto candidate failed final verification")
        if invalidated:
            self._record_invalidation(prev_state, new_state, f"pareto_candidate_{cand.candidate_id}")
        self._review = None
        self._run_counter += 1
        self._latest_result = result
        self._pareto_binding = self._pareto_fingerprint(new_state)
        self._state = new_state
        self._gate_report = gate_rep
        self._ledger.record(
            "APPLY_PARETO_CANDIDATE",
            {
                "run_id": self._run_counter, "mdo_run_id": self._pareto_run_id,
                "previous_state_sha256": prev_state.state_sha256,
                "candidate_id": cand.candidate_id,
                "generation": cand.generation,
                "utility_score": float(new_state["mdo_composite_utility_score"]),
                "tsfc_total_kg_N_h": float(new_state["tsfc_total_tank_kg_N_h"]),
                "dry_mass_kg": float(new_state["engine_dry_mass_total_kg"]),
            },
            actor="studio_controller",
            state_sha256=self._state.state_sha256,
        )
        self._ledger.record(
            "GATE_EVALUATION",
            {
                "run_id": self._run_counter,
                "trigger": f"apply_pareto_candidate:{cand.candidate_id}",
                "overall_verdict": gate_rep.overall_verdict,
                "hard_block_passed": gate_rep.hard_block_passed,
                "hard_block_failed": gate_rep.hard_block_failed,
                "report_sha256": gate_rep.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=self._state.state_sha256,
        )
        self._history.append(
            SolveHistoryPoint(
                run_id=self._run_counter,
                label=f"Pareto#{cand.candidate_id}",
                F_net_N=float(new_state["F_net_N"]),
                tsfc_total_kg_N_h=float(new_state["tsfc_total_tank_kg_N_h"]),
                dry_mass_kg=float(new_state["engine_dry_mass_total_kg"]),
                N_des_rpm=float(new_state["N_des_rpm"]),
                utility_score=float(new_state["mdo_composite_utility_score"]),
                hard_block_failed=gate_rep.hard_block_failed,
                overall_verdict=gate_rep.overall_verdict,
                elapsed_s=result.elapsed_s,
                state_sha256=new_state.state_sha256,
            )
        )
        if len(self._history) > 64:
            self._history = self._history[-64:]
        self.state_changed.emit(self._state)
        self.gates_updated.emit(self._gate_report, self._state)
        self.history_updated.emit(tuple(self._history))
        self.solve_completed.emit(result)
        self.status_message.emit(
            f"Applied Pareto Candidate #{cand.candidate_id} | TSFC={new_state['tsfc_total_tank_kg_N_h']:.5f} | "
            f"Mass={new_state['engine_dry_mass_total_kg']:.2f} kg | U={new_state['mdo_composite_utility_score']:.4f}"
        )
        return self._state

    def register_calibration_version(
        self,
        version: str,
        *,
        calibration_set,
        holdout_validation_set,
    ):
        """Register an explicit versioned residual calibration on the session store."""
        self._require_idle()
        rec = self.calibration_store.register(
            version,
            calibration_set=calibration_set,
            holdout_validation_set=holdout_validation_set,
        )
        self._ledger.record(
            "CALIBRATION_REGISTERED",
            {
                "version": rec.version,
                "n_calibration": len(rec.calibration_set),
                "n_holdout": len(rec.holdout_validation_set),
                "mahalanobis_threshold": round(float(rec.mahalanobis_threshold), 6),
                "conformal_radius_pts": [round(float(x), 6) for x in rec.conformal_radius_pts],
            },
            actor="studio_controller",
            state_sha256=self._state.state_sha256,
        )
        return rec

    def _commit_calibration(self, state):
        store, event, rmse = self._pending_calibration
        self._calibration_store = store
        self._pending_calibration = self._advisor = None
        self._discard_pareto()
        self._ledger.record(event, {"version": store.active_version, "identity": store.identity,
            "holdout_rmse": rmse}, actor="studio_controller", state_sha256=state.state_sha256)

    def _change_calibration(self, version, run_solve):
        self._require_idle()
        if self.design_mode != DesignMode.BLANK_SHEET:
            raise ValueError("Calibration requires BLANK_SHEET")
        store = self.calibration_store.fork()
        if version is not None:
            rmse = store.apply(version)
            event = "CALIBRATION_APPLIED"
        else:
            rmse = store.rollback()
            event = "CALIBRATION_ROLLED_BACK"
        self._pending_calibration = store, event, rmse
        try:
            if run_solve:
                if self.request_fast_mda_solve() is None:
                    raise ValueError("Calibration solve blocked")
            else:
                candidate = self._unsolved_edit(self.state).with_updates({}, graph=self.graph,
                    validate_ranges=False, aux_updates={"calibration_identity": store.identity,
                    "calibration_status": "PENDING_SOLVE", "calibration_metadata": {}})
                candidate, _ = self._invalidate_3d_state_if_physics_changed(self.state, candidate, reason="calibration")
                self._commit_calibration(candidate)
                self._publish_edit(candidate, "CALIBRATION_PENDING_SOLVE", {})
        except Exception:
            self._pending_calibration = None
            raise
        return rmse

    def apply_calibration_version(self, version: str, *, run_solve: bool = True) -> float:
        if not isinstance(version, str) or not version:
            raise ValueError("Expected registered calibration version")
        return self._change_calibration(version, run_solve)

    def rollback_calibration(self, *, run_solve: bool = True) -> float:
        return self._change_calibration(None, run_solve)

    def wait_for_idle(self, timeout_ms: int = 10_000) -> bool:
        """Helper for deterministic clean shutdown / tests: wait for QThreadPool tasks."""
        return bool(self._thread_pool.waitForDone(timeout_ms))
