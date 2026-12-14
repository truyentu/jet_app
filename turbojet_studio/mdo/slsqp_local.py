"""Continuous Local MDO Refiner (`SLSQP` via SciPy with Pure-NumPy Projected-SQP Fallback).

Enforces:
  - `EQ-08-02` Feasibility-First objective strictly over `total_hard_gates_failed_count == 0`
    (never accepts an infeasible candidate when a feasible design exists).
  - `GATE-08-05` Hard autonomous iteration cap (`max_iters <= 15`) and normalized objective
    weights (`sum(w_i) == 1.0 +/- 0.001`).
  - Schema role contract: optimizes strictly numeric variables whose `optimization_role` is
    `numerical_optimizer`; refuses to touch `fixed_requirement`, safety locks, or discrete enums.
"""

from __future__ import annotations

import importlib.util
import math
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from .candidate_evaluation import CandidateEvaluation, filter_active_architecture_vars, initial_coordinate
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource, get_locked_parameters
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, PipelineResult, _clamp

# GATE-08-05 immutable autonomous iteration ceiling (#055 Fig.5f, #116 p.12, 63)
HARD_AUTONOMOUS_ITERS_MAX: int = 15

# Default curated continuous MDO variables (all verified `optimization_role == "numerical_optimizer"`)
DEFAULT_CONTINUOUS_MDO_VARS: Tuple[str, ...] = (
    "PR_c",
    "Tt4_K",
    "D2_imp_m",
    "backsweep_deg",
    "D_turb_mean_m",
    "bearing_lube_fuel_frac",
    "fuel_pump_tau_s",
)

# Physically realistic half-widths around seed for local MDO exploration (intersected with valid_range)
_DEFAULT_LOCAL_HALF_WIDTHS: Mapping[str, float] = {
    "PR_c": 0.25,
    "Tt4_K": 25.0,
    "D2_imp_m": 0.004,
    "backsweep_deg": 4.0,
    "cone_angle_deg": 3.0,
    "D_turb_mean_m": 0.004,
    "dP_liner_frac": 0.006,
    "bearing_lube_fuel_frac": 0.012,
    "fuel_pump_tau_s": 0.015,
    "M1_axial": 0.03,
    "VGR_meridional": 0.03,
    "comp_tip_cl_cold_exit_m": 0.00005,
    "turb_tip_cl_cold_radial_m": 0.00005,
}

# Safety-critical parameters that numerical MDO may NEVER modify (defense-in-depth beyond optimization_role)
_PROHIBITED_MDO_PARAMS = frozenset(
    {
        "in718_rotor_allowed",
        "ai_in_fadec_loop_allowed",
        "digital_twin_enabled_ground_only",
        "dfam_hot_hollow_lattice_prohibited",
        "qa_density_alone_sufficient",
        "lpbf_gcode_runtime_write_locked",
        "lpbf_machine_recal_required",
        "surrogate_ood_mahalanobis_max",
        "surrogate_gp_uq_threshold_pct",
        "surrogate_final_physics_reverify_required",
        "llm_gate_self_approval_allowed",
        "llm_numeric_text_arithmetic_allowed",
        "llm_web_search_enabled",
        "llm_rag_backend_local_only",
        "llm_cad_geometry_upload_blocked",
        "llm_station_numbering_sae_as755_locked",
        "remote_3d_honest_pending_enforced",
        "audit_trail_sha256_ledger_enabled",
    }
)


def validate_objective_weights(
    weights: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    """Validate EQ-08-02 / GATE-08-05 objective weights `(w_tsfc, w_mass, w_part, w_marg)`."""
    if len(weights) != 4:
        raise ValueError(f"Expected 4 MDO objective weights, got {len(weights)}")
    vals = []
    for w in weights:
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            raise ValueError(f"Objective weight must be numeric, got {w!r}")
        fw = float(w)
        if not math.isfinite(fw) or fw < 0.0 or fw > 1.0:
            raise ValueError(f"Objective weight must lie in [0, 1], got {fw!r}")
        vals.append(fw)
    w_sum = sum(vals)
    if abs(w_sum - 1.0) > 0.001:
        raise ValueError(
            f"GATE-08-05 violation: MDO objective weights sum to {w_sum:.6f}, must equal 1.0 +/- 0.001"
        )
    return (vals[0], vals[1], vals[2], vals[3])


def validate_autonomous_iter_cap(max_iters: int) -> int:
    """Enforce GATE-08-05 hard cap `1 <= mdo_local_autonomous_iters_max <= 15`."""
    if isinstance(max_iters, bool) or not isinstance(max_iters, int):
        raise ValueError(f"max_iters must be an integer, got {max_iters!r}")
    if max_iters < 1 or max_iters > HARD_AUTONOMOUS_ITERS_MAX:
        raise ValueError(
            f"GATE-08-05 violation: mdo_local_autonomous_iters_max={max_iters} "
            f"must lie in [1, {HARD_AUTONOMOUS_ITERS_MAX}]"
        )
    return int(max_iters)


def validate_mdo_design_vars(
    graph: MasterGraph,
    design_vars: Sequence[str],
) -> Tuple[str, ...]:
    """Ensure every variable is a numeric `numerical_optimizer` parameter in MasterGraph."""
    if not design_vars:
        raise ValueError("design_vars must be non-empty")
    seen: List[str] = []
    for name in design_vars:
        pname = str(name)
        if pname in seen:
            raise ValueError(f"Duplicate design variable in MDO set: {pname!r}")
        if pname in _PROHIBITED_MDO_PARAMS:
            raise ValueError(
                f"Governance violation: safety lock parameter {pname!r} cannot be modified by numerical MDO"
            )
        if pname not in graph.parameters:
            raise ValueError(f"Unknown parameter not in MasterGraph: {pname!r}")
        spec = graph.parameters[pname]
        if spec.optimization_role != "numerical_optimizer":
            raise ValueError(
                f"Parameter {pname!r} has optimization_role={spec.optimization_role!r}; "
                "numerical MDO may only optimize 'numerical_optimizer' parameters"
            )
        if not spec.is_numeric or spec.valid_range is None:
            raise ValueError(
                f"Parameter {pname!r} (unit={spec.unit!r}) must be numeric with finite valid_range"
            )
        seen.append(pname)
    return tuple(seen)


def build_variable_bounds(
    graph: MasterGraph,
    seed_state: DesignState,
    design_vars: Sequence[str],
    *,
    custom_bounds: Optional[Mapping[str, Tuple[float, float]]] = None,
    trust_radius_frac: float = 0.08,
) -> Tuple[np.ndarray, np.ndarray]:
    """Construct tight feasible box bounds `(lb, ub)` strictly within `ParameterSpec.valid_range`."""
    lbs: List[float] = []
    ubs: List[float] = []
    for pname in design_vars:
        spec = graph.parameters[pname]
        assert spec.valid_range is not None
        g_lo, g_hi = float(spec.valid_range[0]), float(spec.valid_range[1])
        x0 = initial_coordinate(graph, seed_state, pname)

        if custom_bounds is not None and pname in custom_bounds:
            raw_lo, raw_hi = custom_bounds[pname]
            if (
                isinstance(raw_lo, bool)
                or isinstance(raw_hi, bool)
                or not isinstance(raw_lo, (int, float))
                or not isinstance(raw_hi, (int, float))
            ):
                raise ValueError(f"Custom bounds for {pname!r} must be finite numbers, got {(raw_lo, raw_hi)!r}")
            c_lo, c_hi = float(raw_lo), float(raw_hi)
            if not (math.isfinite(c_lo) and math.isfinite(c_hi)):
                raise ValueError(f"Custom bounds for {pname!r} contain NaN/Inf: {(raw_lo, raw_hi)!r}")
            if c_lo > c_hi:
                raise ValueError(f"Custom bounds for {pname!r} have lower > upper: {(c_lo, c_hi)!r}")
            lo = max(g_lo, c_lo)
            hi = min(g_hi, c_hi)
            if hi <= lo + 1e-12:
                raise ValueError(
                    f"Custom bounds {(c_lo, c_hi)} for {pname!r} have empty intersection with "
                    f"MasterGraph valid_range [{g_lo}, {g_hi}]"
                )
        else:
            if pname in _DEFAULT_LOCAL_HALF_WIDTHS:
                hw = _DEFAULT_LOCAL_HALF_WIDTHS[pname]
            else:
                hw = max(1e-6, trust_radius_frac * (g_hi - g_lo))
            lo = max(g_lo, x0 - hw)
            hi = min(g_hi, x0 + hw)
            if hi <= lo + 1e-12:
                lo, hi = g_lo, g_hi
        lbs.append(lo)
        ubs.append(hi)
    return np.asarray(lbs, dtype=np.float64), np.asarray(ubs, dtype=np.float64)


def compute_smooth_weighted_utility(
    state: DesignState,
    weights: Tuple[float, float, float, float],
) -> float:
    """Compute raw weighted EQ-08-02 utility (ignoring gate zeroing) for smooth local gradients."""
    w_tsfc, w_mass, w_part, w_marg = weights
    u_tsfc = _clamp((0.20 - float(state["tsfc_total_tank_kg_N_h"])) / 0.10, 0.0, 1.0)
    f_ref = max(20.0, float(state["F_sls_target_N"]))
    tw_ratio = f_ref / max(0.5, float(state["engine_dry_mass_total_kg"]) * 9.80665)
    u_mass = _clamp(tw_ratio / 8.0, 0.0, 1.0)
    u_part = _clamp((60.0 - float(state["total_major_part_count"])) / 30.0, 0.0, 1.0)
    u_marg = _clamp(
        min(float(state["SM_0D_pct"]) / 25.0, float(state["imp_disk_burst_ratio_100pct"]) / 1.5),
        0.0,
        1.0,
    )
    return _clamp(w_tsfc * u_tsfc + w_mass * u_mass + w_part * u_part + w_marg * u_marg, 0.0, 1.0)


@dataclass(frozen=True, slots=True)
class LocalRefinementStep:
    iteration: int
    utility_score: float
    hard_block_failed: int
    tsfc_total_kg_N_h: float
    dry_mass_kg: float
    accepted: bool


@dataclass(frozen=True, slots=True)
class LocalRefinementResult:
    """Result returned by `SLSQPLocalOptimizer.refine()`."""

    initial_state: DesignState
    best_state: DesignState
    best_pipeline_result: PipelineResult
    design_vars: Tuple[str, ...]
    initial_utility: float
    best_utility: float
    utility_gain: float
    initial_hard_failed: int
    best_hard_failed: int
    iterations_used: int
    max_iters_cap: int
    evaluations_count: int
    converged: bool
    elapsed_s: float
    backend_used: str  # "scipy_slsqp" | "numpy_projected_slsqp_fallback"
    history: Tuple[LocalRefinementStep, ...]
    cancelled: bool = False
    all_evaluated: Tuple[CandidateEvaluation, ...] = ()
    best_evaluation: Optional[CandidateEvaluation] = None

    @property
    def constraint_violation(self):
        if self.best_evaluation is None:
            return CandidateEvaluation({}, self.best_pipeline_result).constraint_violation
        return self.best_evaluation.constraint_violation

    @property
    def feasible(self):
        return self.constraint_violation == 0.


class _SLSQPCancelled(Exception):
    """Internal sentinel for cooperative cancellation inside SciPy SLSQP callbacks."""


class SLSQPLocalOptimizer:
    """Local continuous feasibility-first optimizer (SciPy SLSQP with pure-NumPy projected SQP fallback)."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        pipeline: Optional[FastMDAPipeline] = None,
        gate_engine: Optional[ASTGateEngine] = None,
        audit_ledger: Optional[AuditLedger] = None,
        use_scipy_if_available: bool = True,
    ) -> None:
        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._pipeline = pipeline or FastMDAPipeline(graph, gate_engine=self._gate_engine)
        self._ledger = audit_ledger
        self._use_scipy = bool(use_scipy_if_available)

    @staticmethod
    def scipy_available() -> bool:
        try:
            return (
                importlib.util.find_spec("scipy") is not None
                and importlib.util.find_spec("scipy.optimize") is not None
            )
        except (ImportError, ValueError):
            return False

    def refine(
        self,
        seed_state: DesignState,
        *,
        design_vars: Sequence[str] = DEFAULT_CONTINUOUS_MDO_VARS,
        bounds: Optional[Mapping[str, Tuple[float, float]]] = None,
        weights: Optional[Tuple[float, float, float, float]] = None,
        max_iters: int = 5,
        ftol: float = 1e-4,
        fd_rel_step: float = 0.08,
        auto_scale_geometry: bool = False,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> LocalRefinementResult:
        """Locally polish continuous `numerical_optimizer` variables on the feasible manifold."""
        t0 = time.perf_counter()
        locked = get_locked_parameters(seed_state)
        validated = validate_mdo_design_vars(self._graph, design_vars)
        vnames = filter_active_architecture_vars(seed_state, (n for n in validated if n not in locked))
        if not vnames:
            raise ValueError("All requested MDO design variables are locked or inactive")
        iter_cap = validate_autonomous_iter_cap(max_iters)

        if weights is None:
            weights_eff = (
                float(seed_state["mdo_objective_weight_tsfc"]),
                float(seed_state["mdo_objective_weight_mass"]),
                float(seed_state["mdo_objective_weight_part_count"]),
                float(seed_state["mdo_objective_weight_margin"]),
            )
        else:
            weights_eff = weights
        weights_eff = validate_objective_weights(weights_eff)

        lb, ub = build_variable_bounds(self._graph, seed_state, vnames, custom_bounds=bounds)
        span = np.maximum(ub - lb, 1e-12)

        def to_unit(x: np.ndarray) -> np.ndarray:
            return np.clip((x - lb) / span, 0.0, 1.0)

        def from_unit(u: np.ndarray) -> np.ndarray:
            return lb + np.clip(u, 0.0, 1.0) * span

        # Synchronize weights and iteration cap onto base state before evaluation
        base_updates: Dict[str, object] = {
            "mdo_objective_weight_tsfc": weights_eff[0],
            "mdo_objective_weight_mass": weights_eff[1],
            "mdo_objective_weight_part_count": weights_eff[2],
            "mdo_objective_weight_margin": weights_eff[3],
            "mdo_local_autonomous_iters_max": iter_cap,
            "mdo_local_autonomous_iters_used": 0,
        }
        working_seed = apply_parameter_updates(
            seed_state,
            base_updates,
            graph=self._graph,
            source=ParameterSource.MDO, writer="SLSQPLocalOptimizer.refine",
            provenance="slsqp_seed_prep",
            validate_ranges=False,
        )

        policy = SolvePolicy(
            locked_keys=get_locked_parameters(working_seed), optimizer_keys=frozenset(vnames),
        )
        memo: Dict[Tuple[float, ...], Tuple[PipelineResult, float, float]] = {}
        evaluations = []
        eval_count = 0

        def evaluate_u(u: np.ndarray) -> Tuple[PipelineResult, float, float]:
            nonlocal eval_count
            u_c = np.clip(np.asarray(u, dtype=np.float64), 0.0, 1.0)
            key = tuple(map(float, u_c))
            cached = memo.get(key)
            if cached is not None:
                return cached
            # Cooperative GIL release (> Windows 15.6 ms timer tick) when executing on a GUI worker thread
            if threading.current_thread() is not threading.main_thread():
                time.sleep(0.020)
            x = from_unit(u_c)
            upd = {nm: float(val) for nm, val in zip(vnames, x)}
            cand = apply_parameter_updates(
                working_seed, upd, source=ParameterSource.MDO, writer="SLSQPLocalOptimizer.refine",
                graph=self._graph,
                provenance="slsqp_candidate",
                validate_ranges=False,
            )
            res = self._pipeline.solve(
                cand, policy=policy,
                auto_scale_geometry=auto_scale_geometry,
                validate_ranges=False,
            )
            eval_count += 1
            evaluation = CandidateEvaluation(upd, res)
            evaluations.append(evaluation)
            penalty = res.gate_report.hard_block_failed + sum(evaluation.mission_violations.values())
            util = (
                float(res.final_state["mdo_composite_utility_score"])
                if evaluation.feasible
                else 0.0
            )
            entry = (res, util, penalty)
            memo[key] = entry
            return entry

        def is_strictly_better(
            u_cand: float, fail_cand: float, conv_cand: bool,
            u_best: float, fail_best: float, conv_best: bool,
        ) -> bool:
            cand_feas = (fail_cand == 0 and conv_cand)
            best_feas = (fail_best == 0 and conv_best)
            if cand_feas and not best_feas:
                return True
            if not cand_feas and best_feas:
                return False
            if cand_feas and best_feas:
                return u_cand > u_best + 1e-9
            # Both infeasible: prefer fewer failed HARD_BLOCK gates, then converged
            if fail_cand != fail_best:
                return fail_cand < fail_best
            return conv_cand and not conv_best

        x0 = np.asarray([initial_coordinate(self._graph, working_seed, nm) for nm in vnames], dtype=np.float64)
        u_cur = to_unit(x0)
        res0, util0, fail0 = evaluate_u(u_cur)

        best_u = u_cur.copy()
        best_res = res0
        best_util = util0
        best_fail = fail0

        history: List[LocalRefinementStep] = [
            LocalRefinementStep(
                iteration=0,
                utility_score=util0,
                hard_block_failed=res0.gate_report.hard_block_failed,
                tsfc_total_kg_N_h=float(res0.final_state["tsfc_total_tank_kg_N_h"]),
                dry_mass_kg=float(res0.final_state["engine_dry_mass_total_kg"]),
                accepted=True,
            )
        ]

        iterations_used = 0
        converged = False
        cancelled = False

        if self._use_scipy and self.scipy_available():
            backend_used = "scipy_slsqp"
            from scipy.optimize import minimize  # type: ignore[import-not-found]

            def _obj_scipy(u_vec: np.ndarray) -> float:
                if cancel_check is not None and cancel_check():
                    raise _SLSQPCancelled()
                r, u_val, f_cnt = evaluate_u(u_vec)
                nonlocal best_u, best_res, best_util, best_fail
                if is_strictly_better(u_val, f_cnt, r.converged, best_util, best_fail, best_res.converged):
                    best_u = np.clip(u_vec.copy(), 0.0, 1.0)
                    best_res, best_util, best_fail = r, u_val, f_cnt
                raw_u = compute_smooth_weighted_utility(r.final_state, weights_eff)
                return -raw_u + 10.0 * float(f_cnt) + (0.0 if r.converged else 5.0)

            def _constr_scipy(u_vec: np.ndarray) -> float:
                if cancel_check is not None and cancel_check():
                    raise _SLSQPCancelled()
                r, _, f_cnt = evaluate_u(u_vec)
                return -float(f_cnt) - (0.0 if r.converged else 1.0)

            try:
                opt_res = minimize(
                    _obj_scipy,
                    u_cur,
                    method="SLSQP",
                    bounds=[(0.0, 1.0)] * len(vnames),
                    constraints=[{"type": "ineq", "fun": _constr_scipy}],
                    options={"maxiter": iter_cap, "ftol": ftol, "eps": max(1e-3, fd_rel_step * 0.5)},
                )
                iterations_used = min(iter_cap, max(1, int(getattr(opt_res, "nit", 1))))
                converged = bool(getattr(opt_res, "success", False)) or (best_util > util0)
            except _SLSQPCancelled:
                cancelled = True
                converged = False
            history.append(
                LocalRefinementStep(
                    iteration=iterations_used,
                    utility_score=best_util,
                    hard_block_failed=best_res.gate_report.hard_block_failed,
                    tsfc_total_kg_N_h=float(best_res.final_state["tsfc_total_tank_kg_N_h"]),
                    dry_mass_kg=float(best_res.final_state["engine_dry_mass_total_kg"]),
                    accepted=not cancelled,
                )
            )
        else:
            backend_used = "numpy_projected_slsqp_fallback"
            d = len(vnames)
            H_inv = np.eye(d, dtype=np.float64)
            step_h = max(0.02, min(0.25, float(fd_rel_step)))
            u_cur = best_u.copy()
            res_cur, util_cur, fail_cur = best_res, best_util, best_fail
            prev_g: Optional[np.ndarray] = None

            def penalized_loss(r: PipelineResult, f_cnt: float) -> float:
                raw_u = compute_smooth_weighted_utility(r.final_state, weights_eff)
                return -raw_u + 10.0 * float(f_cnt) + (0.0 if r.converged else 5.0)

            for it in range(1, iter_cap + 1):
                if cancel_check is not None and cancel_check():
                    cancelled = True
                    break
                iterations_used = it
                loss_cur = penalized_loss(res_cur, fail_cur)
                grad = np.zeros(d, dtype=np.float64)
                probe_best: Optional[Tuple[np.ndarray, PipelineResult, float, float]] = None

                # Finite-difference gradient + opportunistic probe harvesting
                for j in range(d):
                    if cancel_check is not None and cancel_check():
                        cancelled = True
                        break
                    sign = -1.0 if (u_cur[j] + step_h > 1.0 and u_cur[j] - step_h >= 0.0) else 1.0
                    u_p = u_cur.copy()
                    u_p[j] = _clamp(u_cur[j] + sign * step_h, 0.0, 1.0)
                    delta = u_p[j] - u_cur[j]
                    if abs(delta) < 1e-9:
                        continue
                    r_p, util_p, fail_p = evaluate_u(u_p)
                    loss_p = penalized_loss(r_p, fail_p)
                    grad[j] = (loss_p - loss_cur) / delta

                    if is_strictly_better(util_p, fail_p, r_p.converged, best_util, best_fail, best_res.converged):
                        best_u = u_p.copy()
                        best_res, best_util, best_fail = r_p, util_p, fail_p
                    if is_strictly_better(
                        util_p,
                        fail_p,
                        r_p.converged,
                        probe_best[2] if probe_best else util_cur,
                        probe_best[3] if probe_best else fail_cur,
                        probe_best[1].converged if probe_best else res_cur.converged,
                    ):
                        probe_best = (u_p.copy(), r_p, util_p, fail_p)

                if cancelled:
                    break

                # Projected BFGS / steepest-descent direction with Armijo backtracking
                g_norm = float(np.linalg.norm(grad))
                step_accepted = False
                u_next = u_cur.copy()
                r_next, util_next, fail_next = res_cur, util_cur, fail_cur

                if g_norm > 1e-10:
                    raw_dir = -(H_inv @ grad)
                    if float(np.dot(raw_dir, grad)) >= 0.0:
                        raw_dir = -grad
                    dir_norm = float(np.linalg.norm(raw_dir))
                    if dir_norm > 1e-12:
                        raw_dir = raw_dir / dir_norm

                    for alpha in (step_h * 2.0, step_h, 0.5 * step_h):
                        u_try = np.clip(u_cur + alpha * raw_dir, 0.0, 1.0)
                        if float(np.linalg.norm(u_try - u_cur)) < 1e-9:
                            continue
                        r_t, util_t, fail_t = evaluate_u(u_try)
                        if is_strictly_better(util_t, fail_t, r_t.converged, best_util, best_fail, best_res.converged):
                            best_u = u_try.copy()
                            best_res, best_util, best_fail = r_t, util_t, fail_t
                        if is_strictly_better(util_t, fail_t, r_t.converged, util_next, fail_next, r_next.converged):
                            u_next = u_try
                            r_next, util_next, fail_next = r_t, util_t, fail_t
                            step_accepted = True
                            break

                # Fallback to best feasible finite-difference coordinate step if line search hit a gate wall
                if probe_best is not None and is_strictly_better(
                    probe_best[2], probe_best[3], probe_best[1].converged, util_next, fail_next, r_next.converged
                ):
                    u_next, r_next, util_next, fail_next = probe_best
                    step_accepted = True

                # BFGS inverse-Hessian secant update when moving smoothly
                if step_accepted:
                    s_vec = u_next - u_cur
                    if prev_g is not None:
                        y_vec = grad - prev_g
                        sy = float(np.dot(s_vec, y_vec))
                        if sy > 1e-10:
                            rho = 1.0 / sy
                            I_d = np.eye(d, dtype=np.float64)
                            V = I_d - rho * np.outer(s_vec, y_vec)
                            H_inv = V @ H_inv @ V.T + rho * np.outer(s_vec, s_vec)
                    prev_g = grad.copy()
                    gain_step = util_next - util_cur
                    u_cur = u_next
                    res_cur, util_cur, fail_cur = r_next, util_next, fail_next
                    history.append(
                        LocalRefinementStep(
                            iteration=it,
                            utility_score=util_cur,
                            hard_block_failed=res_cur.gate_report.hard_block_failed,
                            tsfc_total_kg_N_h=float(res_cur.final_state["tsfc_total_tank_kg_N_h"]),
                            dry_mass_kg=float(res_cur.final_state["engine_dry_mass_total_kg"]),
                            accepted=True,
                        )
                    )
                    if abs(gain_step) < ftol and fail_cur == 0 and step_h <= 0.03:
                        converged = True
                        break
                else:
                    history.append(
                        LocalRefinementStep(
                            iteration=it,
                            utility_score=util_cur,
                            hard_block_failed=res_cur.gate_report.hard_block_failed,
                            tsfc_total_kg_N_h=float(res_cur.final_state["tsfc_total_tank_kg_N_h"]),
                            dry_mass_kg=float(res_cur.final_state["engine_dry_mass_total_kg"]),
                            accepted=False,
                        )
                    )
                    step_h *= 0.5
                    H_inv = np.eye(d, dtype=np.float64)
                    if step_h < 0.015:
                        converged = True
                        break

        # Finalize winning state with exact mdo_local_autonomous_iters_used and authoritative gate re-eval
        final_state = apply_parameter_updates(
            best_res.final_state,
            {
                "mdo_local_autonomous_iters_max": iter_cap,
                "mdo_local_autonomous_iters_used": min(iterations_used, iter_cap),
                "mdo_optimizer_family": "SLSQP_local_continuous",
            },
            graph=self._graph,
            source=ParameterSource.MDO, writer="SLSQPLocalOptimizer.refine",
            provenance="slsqp_local_refined",
            validate_ranges=False,
        )
        final_report = self._gate_engine.evaluate_all(final_state)
        final_res = PipelineResult(
            final_state=final_state,
            gate_report=final_report,
            iterations=best_res.iterations,
            converged=best_res.converged,
            final_residual_rel=best_res.final_residual_rel,
            elapsed_s=best_res.elapsed_s,
            stage_timings_s=best_res.stage_timings_s,
            process_rss_mb=best_res.process_rss_mb,
            process_ram_pct=best_res.process_ram_pct,
            host_ram_pct=best_res.host_ram_pct,
            golden_regression=best_res.golden_regression,
        )
        elapsed_s = time.perf_counter() - t0

        if self._ledger is not None:
            self._ledger.record(
                "MDO_LOCAL_SLSQP",
                {
                    "backend": backend_used,
                    "design_vars": list(vnames),
                    "iterations_used": iterations_used,
                    "max_iters_cap": iter_cap,
                    "evaluations_count": eval_count,
                    "initial_utility": round(util0, 6),
                    "best_utility": round(best_util, 6),
                    "best_hard_failed": int(final_report.hard_block_failed),
                    "elapsed_s": round(elapsed_s, 4),
                },
                actor="mdo_slsqp_local",
                state_sha256=final_state.state_sha256,
            )

        return LocalRefinementResult(
            initial_state=seed_state,
            best_state=final_state,
            best_pipeline_result=final_res,
            design_vars=vnames,
            initial_utility=util0,
            best_utility=best_util,
            utility_gain=best_util - util0,
            initial_hard_failed=res0.gate_report.hard_block_failed,
            best_hard_failed=int(final_report.hard_block_failed),
            iterations_used=iterations_used,
            max_iters_cap=iter_cap,
            evaluations_count=eval_count,
            converged=(False if cancelled else (converged or (best_fail == 0))),
            elapsed_s=elapsed_s,
            backend_used=backend_used,
            history=tuple(history),
            cancelled=cancelled,
            all_evaluated=tuple(evaluations),
            best_evaluation=CandidateEvaluation(
                next(e.requested_values for e in evaluations if e.result is best_res), final_res),
        )
