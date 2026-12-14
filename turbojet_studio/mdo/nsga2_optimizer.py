"""Multi-Objective Feasibility-First NSGA-II Optimizer (`EQ-08-02` + `GATE-08-05`).

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md` & `schemas/08_software_arch_llm_mdo.yaml`:
  - `EQ-08-02`: Multi-objective Pareto optimization over 4 physical objectives:
      f1 = tsfc_total_tank_kg_N_h           (minimize)
      f2 = engine_dry_mass_total_kg         (minimize)
      f3 = total_major_part_count           (minimize)
      f4 = -min(SM_0D/25, Burst_imp/1.5)    (maximize safety margin)
    and Feasibility-First composite utility score `U_mdo` STRICTLY on the feasible domain
    `total_hard_gates_failed_count == 0` (Deb's constrained dominance principle).
  - `GATE-08-05`: Normalized weights `sum(w_i) == 1.0 +/- 0.001` and hard autonomous iteration
    ceiling `mdo_local_autonomous_iters_max <= 15`.
  - Automatic `pymoo` NSGA-II dispatch when installed, with a complete pure-NumPy NSGA-II
    (LHS seeding, Fast Non-Dominated Sort, Crowding Distance, Binary Tournament, SBX, Polynomial
    Mutation, Elitist mu+mu selection) fallback when `pymoo` is absent.
  - Fits a `MahalanobisOODGuard` (EQ-08-08, `d_M <= 3.5`) over the evaluated design cloud for
    v1.2 multi-fidelity surrogate readiness and optional `SLSQPLocalOptimizer` polish.
"""

from __future__ import annotations

import importlib.util
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from .candidate_evaluation import CandidateEvaluation, filter_active_architecture_vars, initial_coordinate
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource, get_locked_parameters
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.mdo.ood_mahalanobis import HARD_MAHALANOBIS_MAX, MahalanobisOODGuard
from turbojet_studio.mdo.slsqp_local import (
    DEFAULT_CONTINUOUS_MDO_VARS,
    HARD_AUTONOMOUS_ITERS_MAX,
    LocalRefinementResult,
    SLSQPLocalOptimizer,
    build_variable_bounds,
    validate_autonomous_iter_cap,
    validate_mdo_design_vars,
    validate_objective_weights,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline, PipelineResult


@dataclass(frozen=True, slots=True)
class MDOConfig:
    """Configuration for a bounded Feasibility-First NSGA-II + SLSQP MDO run."""

    design_vars: Tuple[str, ...] = DEFAULT_CONTINUOUS_MDO_VARS
    population_size: int = 8
    autonomous_iters_max: int = 4  # GATE-08-05: hard-capped <= 15
    weights: Tuple[float, float, float, float] = (0.35, 0.25, 0.20, 0.20)
    custom_bounds: Optional[Mapping[str, Tuple[float, float]]] = None
    auto_scale_geometry: bool = False
    enable_slsqp_polish: bool = True
    slsqp_max_iters: int = 2
    use_pymoo_if_available: bool = True
    seed: int = 42
    sbx_eta: float = 15.0
    mutation_eta: float = 20.0
    crossover_prob: float = 0.9

    def validate(self, graph: MasterGraph) -> None:
        validate_mdo_design_vars(graph, self.design_vars)
        validate_objective_weights(self.weights)
        validate_autonomous_iter_cap(self.autonomous_iters_max)
        if self.population_size < 4 or self.population_size > 200:
            raise ValueError(f"population_size must lie in [4, 200], got {self.population_size}")
        if self.enable_slsqp_polish:
            validate_autonomous_iter_cap(self.slsqp_max_iters)


@dataclass(frozen=True, slots=True)
class MDOCandidate:
    """Evaluated design point in the NSGA-II search."""

    candidate_id: int
    generation: int
    x_values: Mapping[str, float]
    objectives: Tuple[float, float, float, float]  # (tsfc, dry_mass, part_count, -margin)
    utility_score: float
    hard_block_failed: int
    converged: bool
    feasible: bool
    tsfc_total_kg_N_h: float
    dry_mass_kg: float
    total_major_part_count: float
    margin_score: float
    state: DesignState
    pipeline_result: PipelineResult
    mahalanobis_dist: Optional[float] = None

    @property
    def evaluation(self):
        return CandidateEvaluation(self.x_values, self.pipeline_result)

    @property
    def requested_values(self):
        return self.x_values

    @property
    def active_design_vars(self):
        return tuple(self.x_values)

    @property
    def constraint_violation(self):
        return self.evaluation.constraint_violation


@dataclass(frozen=True, slots=True)
class MDOGenerationSummary:
    """Per-generation progress telemetry emitted during async MDO."""

    generation: int
    max_generations: int
    evaluated_total: int
    feasible_count: int
    pareto_size: int
    best_utility: float
    best_tsfc: float
    best_mass_kg: float
    min_hard_failed: int


@dataclass(frozen=True, slots=True)
class MDOResult:
    """Authoritative output of `NSGA2Optimizer.optimize()`."""

    seed_state: DesignState
    best_state: DesignState
    best_pipeline_result: PipelineResult
    pareto_front: Tuple[MDOCandidate, ...]        # STRICTLY feasible (hard_block_failed == 0)
    infeasible_archive: Tuple[MDOCandidate, ...]  # Never mixed into pareto_front
    all_evaluated: Tuple[MDOCandidate, ...]
    generation_history: Tuple[MDOGenerationSummary, ...]
    design_vars: Tuple[str, ...]
    weights: Tuple[float, float, float, float]
    initial_utility: float
    best_utility: float
    feasible_count: int
    evaluations_count: int
    autonomous_iters_used: int
    autonomous_iters_max: int
    backend_used: str  # "pymoo_nsga2" | "numpy_nsga2_fallback"
    elapsed_s: float
    ood_guard: Optional[MahalanobisOODGuard]
    slsqp_refinement: Optional[LocalRefinementResult]
    cancelled: bool = False


def _constrained_dominates(
    f_a: Tuple[float, ...],
    cv_a: float,
    f_b: Tuple[float, ...],
    cv_b: float,
) -> bool:
    """Deb's Feasibility-First Constrained Dominance Principle (EQ-08-02)."""
    feas_a = cv_a <= 0.0
    feas_b = cv_b <= 0.0
    if feas_a and not feas_b:
        return True
    if not feas_a and feas_b:
        return False
    if not feas_a and not feas_b:
        return cv_a < cv_b
    # Both strictly feasible: standard Pareto dominance (minimization)
    le_all = all(a <= b + 1e-12 for a, b in zip(f_a, f_b))
    lt_any = any(a < b - 1e-12 for a, b in zip(f_a, f_b))
    return le_all and lt_any


def fast_non_dominated_sort(
    objectives: Sequence[Tuple[float, ...]],
    cvs: Sequence[float],
) -> List[List[int]]:
    """Deb et al. (2002) Fast Non-Dominated Sorting with Feasibility-First dominance."""
    n = len(objectives)
    if n == 0:
        return []
    dom_sets: List[List[int]] = [[] for _ in range(n)]
    dom_counts = [0] * n
    fronts: List[List[int]] = [[]]

    for p in range(n):
        for q in range(n):
            if p == q:
                continue
            if _constrained_dominates(objectives[p], cvs[p], objectives[q], cvs[q]):
                dom_sets[p].append(q)
            elif _constrained_dominates(objectives[q], cvs[q], objectives[p], cvs[p]):
                dom_counts[p] += 1
        if dom_counts[p] == 0:
            fronts[0].append(p)

    i = 0
    while i < len(fronts) and fronts[i]:
        next_front: List[int] = []
        for p in fronts[i]:
            for q in dom_sets[p]:
                dom_counts[q] -= 1
                if dom_counts[q] == 0:
                    next_front.append(q)
        i += 1
        if next_front:
            fronts.append(next_front)
    return fronts


def crowding_distance(
    front: Sequence[int],
    objectives: Sequence[Tuple[float, ...]],
) -> Dict[int, float]:
    """Compute NSGA-II crowding distance for indices in a single non-dominated front."""
    m_count = len(front)
    if m_count == 0:
        return {}
    if m_count <= 2:
        return {idx: float("inf") for idx in front}

    dist = {idx: 0.0 for idx in front}
    n_obj = len(objectives[front[0]])
    for obj_i in range(n_obj):
        sorted_f = sorted(front, key=lambda idx: objectives[idx][obj_i])
        f_min = objectives[sorted_f[0]][obj_i]
        f_max = objectives[sorted_f[-1]][obj_i]
        dist[sorted_f[0]] = float("inf")
        dist[sorted_f[-1]] = float("inf")
        span = f_max - f_min
        if span <= 1e-12 or not math.isfinite(span):
            continue
        for k in range(1, m_count - 1):
            if math.isinf(dist[sorted_f[k]]):
                continue
            dist[sorted_f[k]] += (objectives[sorted_f[k + 1]][obj_i] - objectives[sorted_f[k - 1]][obj_i]) / span
    return dist


def _latin_hypercube_unit(n_samples: int, n_dim: int, rng: np.random.Generator) -> np.ndarray:
    """Stratified Latin Hypercube samples in `[0, 1]^n_dim`."""
    if n_samples <= 0:
        return np.zeros((0, n_dim), dtype=np.float64)
    samples = np.empty((n_samples, n_dim), dtype=np.float64)
    for j in range(n_dim):
        perm = rng.permutation(n_samples)
        u = rng.uniform(0.0, 1.0, size=n_samples)
        samples[:, j] = (perm + u) / float(n_samples)
    return samples


def _sbx_crossover(
    p1: np.ndarray,
    p2: np.ndarray,
    rng: np.random.Generator,
    *,
    prob: float = 0.9,
    eta_c: float = 15.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Simulated Binary Crossover (SBX) in unit hypercube `[0, 1]^d`."""
    c1 = p1.copy()
    c2 = p2.copy()
    if rng.random() > prob:
        return c1, c2
    for j in range(p1.size):
        if rng.random() <= 0.5 and abs(p1[j] - p2[j]) > 1e-12:
            y1 = min(p1[j], p2[j])
            y2 = max(p1[j], p2[j])
            u = rng.random()
            beta = 1.0 + (2.0 * y1 / (y2 - y1))
            alpha = 2.0 - beta ** (-(eta_c + 1.0))
            beta_q = (u * alpha) ** (1.0 / (eta_c + 1.0)) if u <= (1.0 / alpha) else (
                (1.0 / max(1e-12, 2.0 - u * alpha)) ** (1.0 / (eta_c + 1.0))
            )
            child1 = 0.5 * ((y1 + y2) - beta_q * (y2 - y1))
            beta2 = 1.0 + (2.0 * (1.0 - y2) / (y2 - y1))
            alpha2 = 2.0 - beta2 ** (-(eta_c + 1.0))
            beta_q2 = (u * alpha2) ** (1.0 / (eta_c + 1.0)) if u <= (1.0 / alpha2) else (
                (1.0 / max(1e-12, 2.0 - u * alpha2)) ** (1.0 / (eta_c + 1.0))
            )
            child2 = 0.5 * ((y1 + y2) + beta_q2 * (y2 - y1))
            if rng.random() <= 0.5:
                c1[j], c2[j] = child2, child1
            else:
                c1[j], c2[j] = child1, child2
    return np.clip(c1, 0.0, 1.0), np.clip(c2, 0.0, 1.0)


def _polynomial_mutation(
    u: np.ndarray,
    rng: np.random.Generator,
    *,
    eta_m: float = 20.0,
) -> np.ndarray:
    """Bounded Polynomial Mutation in `[0, 1]^d`."""
    out = u.copy()
    d = out.size
    pm = 1.0 / max(1, d)
    for j in range(d):
        if rng.random() <= pm:
            y = out[j]
            delta1 = y
            delta2 = 1.0 - y
            r = rng.random()
            mut_pow = 1.0 / (eta_m + 1.0)
            if r < 0.5:
                xy = 1.0 - delta1
                val = 2.0 * r + (1.0 - 2.0 * r) * (xy ** (eta_m + 1.0))
                delta_q = (val ** mut_pow) - 1.0
            else:
                xy = 1.0 - delta2
                val = 2.0 * (1.0 - r) + 2.0 * (r - 0.5) * (xy ** (eta_m + 1.0))
                delta_q = 1.0 - (val ** mut_pow)
            out[j] = float(np.clip(y + delta_q, 0.0, 1.0))
    return out


class NSGA2Optimizer:
    """Feasibility-First Multi-Objective NSGA-II (`pymoo` or pure-NumPy fallback) + optional SLSQP polish."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        pipeline: Optional[FastMDAPipeline] = None,
        gate_engine: Optional[ASTGateEngine] = None,
        audit_ledger: Optional[AuditLedger] = None,
    ) -> None:
        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._pipeline = pipeline or FastMDAPipeline(graph, gate_engine=self._gate_engine)
        self._ledger = audit_ledger

    @staticmethod
    def pymoo_available() -> bool:
        return importlib.util.find_spec("pymoo") is not None

    def optimize(
        self,
        seed_state: DesignState,
        *,
        config: Optional[MDOConfig] = None,
        progress_callback: Optional[Callable[[MDOGenerationSummary], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> MDOResult:
        """Execute bounded multi-objective Feasibility-First MDO (`EQ-08-02`, `GATE-08-05`)."""
        t0 = time.perf_counter()
        cfg = config or MDOConfig()
        cfg.validate(self._graph)

        locked = get_locked_parameters(seed_state)
        vnames = filter_active_architecture_vars(seed_state, (n for n in cfg.design_vars if n not in locked))
        if not vnames:
            raise ValueError("All requested MDO design variables are locked or inactive")
        weights = cfg.weights
        total_iter_cap = cfg.autonomous_iters_max
        polish_budget = (
            min(cfg.slsqp_max_iters, total_iter_cap - 1)
            if (cfg.enable_slsqp_polish and total_iter_cap >= 2)
            else 0
        )
        max_gens = max(1, total_iter_cap - polish_budget)
        pop_size = cfg.population_size
        n_dim = len(vnames)

        lb, ub = build_variable_bounds(
            self._graph,
            seed_state,
            vnames,
            custom_bounds=cfg.custom_bounds,
        )
        span = np.maximum(ub - lb, 1e-12)

        def to_unit(x: np.ndarray) -> np.ndarray:
            return np.clip((x - lb) / span, 0.0, 1.0)

        def from_unit(u: np.ndarray) -> np.ndarray:
            return lb + np.clip(u, 0.0, 1.0) * span

        pop_param_lo, pop_param_hi = self._graph.parameters["mdo_pareto_population_size"].valid_range or (20.0, 400.0)
        gen_param_lo, gen_param_hi = self._graph.parameters["mdo_pareto_generations_max"].valid_range or (10.0, 500.0)
        schema_pop_size = int(max(pop_param_lo, min(pop_param_hi, float(pop_size))))
        schema_gen_max = int(max(gen_param_lo, min(gen_param_hi, float(max_gens))))

        working_seed = apply_parameter_updates(
            seed_state,
            {
                "mdo_objective_weight_tsfc": weights[0],
                "mdo_objective_weight_mass": weights[1],
                "mdo_objective_weight_part_count": weights[2],
                "mdo_objective_weight_margin": weights[3],
                "mdo_pareto_population_size": schema_pop_size,
                "mdo_pareto_generations_max": schema_gen_max,
                "mdo_local_autonomous_iters_max": total_iter_cap,
                "mdo_local_autonomous_iters_used": 0,
            },
            graph=self._graph,
            source=ParameterSource.MDO, writer="NSGA2Optimizer.optimize",
            provenance="nsga2_seed_prep",
            validate_ranges=False,
        )

        policy = SolvePolicy(
            locked_keys=get_locked_parameters(working_seed), optimizer_keys=frozenset(vnames),
        )
        memo: Dict[Tuple[float, ...], MDOCandidate] = {}
        all_candidates: List[MDOCandidate] = []
        cand_seq = 0

        def evaluate_u(u: np.ndarray, generation: int) -> MDOCandidate:
            nonlocal cand_seq
            u_c = np.clip(np.asarray(u, dtype=np.float64), 0.0, 1.0)
            key = tuple(map(float, u_c))
            cached = memo.get(key)
            if cached is not None:
                return cached
            # Cooperative GIL release (> Windows 15.6 ms timer tick) when executing on a GUI worker thread
            if threading.current_thread() is not threading.main_thread():
                time.sleep(0.020)
            x = from_unit(u_c)
            x_map = {nm: float(val) for nm, val in zip(vnames, x)}
            cand_state = apply_parameter_updates(
                working_seed, x_map, source=ParameterSource.MDO, writer="NSGA2Optimizer.optimize",
                graph=self._graph,
                provenance=f"nsga2_gen{generation}",
                validate_ranges=False,
            )
            res = self._pipeline.solve(
                cand_state, policy=policy,
                auto_scale_geometry=cfg.auto_scale_geometry,
                validate_ranges=False,
            )
            st = res.final_state
            hb_fail = int(res.gate_report.hard_block_failed)
            evaluation = CandidateEvaluation(x_map, res)
            feasible = evaluation.feasible
            tsfc = float(st["tsfc_total_tank_kg_N_h"])
            mass = float(st["engine_dry_mass_total_kg"])
            parts = float(st["total_major_part_count"])
            margin = min(float(st["SM_0D_pct"]) / 25.0, float(st["imp_disk_burst_ratio_100pct"]) / 1.5)
            util = float(st["mdo_composite_utility_score"]) if feasible else 0.0

            cand_seq += 1
            cand = MDOCandidate(
                candidate_id=cand_seq,
                generation=generation,
                x_values=evaluation.requested_values,
                objectives=(tsfc, mass, parts, -margin),
                utility_score=util,
                hard_block_failed=hb_fail,
                converged=bool(res.converged),
                feasible=feasible,
                tsfc_total_kg_N_h=tsfc,
                dry_mass_kg=mass,
                total_major_part_count=parts,
                margin_score=margin,
                state=st,
                pipeline_result=res,
            )
            memo[key] = cand
            all_candidates.append(cand)
            return cand

        def candidate_cv(c: MDOCandidate) -> float:
            return c.constraint_violation

        rng = np.random.default_rng(cfg.seed)
        x0 = np.asarray([initial_coordinate(self._graph, working_seed, nm) for nm in vnames], dtype=np.float64)
        u0 = to_unit(x0)

        # Evaluate baseline seed first (guarantees monotonicity when seed is already feasible)
        seed_cand = evaluate_u(u0, generation=0)
        initial_utility = seed_cand.utility_score

        gen_summaries: List[MDOGenerationSummary] = []
        cancelled = False
        gens_executed = 0

        if cfg.use_pymoo_if_available and self.pymoo_available():
            backend_used = "pymoo_nsga2"
            from pymoo.algorithms.moo.nsga2 import NSGA2 as PymooNSGA2  # type: ignore[import-not-found]
            from pymoo.core.callback import Callback as PymooCallback  # type: ignore[import-not-found]
            from pymoo.core.problem import ElementwiseProblem  # type: ignore[import-not-found]
            from pymoo.optimize import minimize as pymoo_minimize  # type: ignore[import-not-found]
            from pymoo.termination import get_termination  # type: ignore[import-not-found]

            class _PymooCancelled(Exception):
                pass

            class _TurbojetProblem(ElementwiseProblem):
                def __init__(self) -> None:
                    super().__init__(n_var=n_dim, n_obj=4, n_ieq_constr=1, xl=0.0, xu=1.0)
                    self._cur_gen = 0

                def _evaluate(self, u_vec: np.ndarray, out: Dict[str, object], *args: object, **kwargs: object) -> None:
                    if cancel_check is not None and cancel_check():
                        raise _PymooCancelled()
                    c = evaluate_u(u_vec, generation=self._cur_gen)
                    out["F"] = np.asarray(c.objectives, dtype=np.float64)
                    out["G"] = np.asarray([candidate_cv(c)], dtype=np.float64)

            prob = _TurbojetProblem()

            class _GenProgressCallback(PymooCallback):
                def notify(self, algorithm: Any) -> None:
                    nonlocal gens_executed, cancelled
                    gen_n = int(getattr(algorithm, "n_gen", prob._cur_gen + 1))
                    gens_executed = min(max_gens, max(gens_executed, gen_n))
                    prob._cur_gen = gens_executed
                    feasible_now = [c for c in all_candidates if c.feasible]
                    pareto_now = _extract_feasible_pareto(feasible_now)
                    best_now = (
                        max(feasible_now, key=lambda c: c.utility_score)
                        if feasible_now
                        else min(all_candidates, key=candidate_cv)
                    )
                    summ = MDOGenerationSummary(
                        generation=gens_executed,
                        max_generations=max_gens,
                        evaluated_total=len(all_candidates),
                        feasible_count=len(feasible_now),
                        pareto_size=len(pareto_now),
                        best_utility=best_now.utility_score,
                        best_tsfc=best_now.tsfc_total_kg_N_h,
                        best_mass_kg=best_now.dry_mass_kg,
                        min_hard_failed=min(c.hard_block_failed for c in all_candidates),
                    )
                    gen_summaries.append(summ)
                    if progress_callback is not None:
                        progress_callback(summ)
                    if cancel_check is not None and cancel_check():
                        cancelled = True
                        term = getattr(algorithm, "termination", None)
                        if term is not None and hasattr(term, "force_termination"):
                            term.force_termination = True

            n_local = max(1, (pop_size - 1) // 2)
            n_lhs = max(0, pop_size - 1 - n_local)
            local_pts = np.clip(u0[None, :] + rng.normal(0.0, 0.14, size=(n_local, n_dim)), 0.0, 1.0)
            lhs_pts = _latin_hypercube_unit(n_lhs, n_dim, rng)
            init_u = np.vstack([u0[None, :], local_pts, lhs_pts]) if n_lhs > 0 else np.vstack([u0[None, :], local_pts])
            algo = PymooNSGA2(pop_size=pop_size, sampling=init_u)
            try:
                pymoo_minimize(
                    prob,
                    algo,
                    get_termination("n_gen", max_gens),
                    seed=cfg.seed,
                    callback=_GenProgressCallback(),
                    verbose=False,
                )
            except _PymooCancelled:
                cancelled = True
            if not gen_summaries:
                gens_executed = min(max_gens, max(gens_executed, 0 if cancelled else max_gens))
                feasible_now = [c for c in all_candidates if c.feasible]
                pareto_now = _extract_feasible_pareto(feasible_now)
                best_now = max(feasible_now, key=lambda c: c.utility_score) if feasible_now else min(
                    all_candidates, key=candidate_cv
                )
                summ = MDOGenerationSummary(
                    generation=gens_executed,
                    max_generations=max_gens,
                    evaluated_total=len(all_candidates),
                    feasible_count=len(feasible_now),
                    pareto_size=len(pareto_now),
                    best_utility=best_now.utility_score,
                    best_tsfc=best_now.tsfc_total_kg_N_h,
                    best_mass_kg=best_now.dry_mass_kg,
                    min_hard_failed=min(c.hard_block_failed for c in all_candidates),
                )
                gen_summaries.append(summ)
                if progress_callback is not None:
                    progress_callback(summ)
        else:
            backend_used = "numpy_nsga2_fallback"
            # Seed initial population with: (1) baseline u0, (2) tight local perturbation cluster
            # around u0 so tightly constrained engines (like JE-180) discover feasible neighbors
            # right away, and (3) stratified LHS across the full trust box for global diversity.
            n_local = max(1, (pop_size - 1) // 2)
            n_lhs = max(0, pop_size - 1 - n_local)
            local_pts = np.clip(u0[None, :] + rng.normal(0.0, 0.14, size=(n_local, n_dim)), 0.0, 1.0)
            lhs_pts = _latin_hypercube_unit(n_lhs, n_dim, rng)
            pop_u: List[np.ndarray] = [u0.copy()] + [local_pts[i] for i in range(n_local)] + [
                lhs_pts[i] for i in range(n_lhs)
            ]
            pop_cands: List[MDOCandidate] = [seed_cand]
            for u_vec in pop_u[1:]:
                if cancel_check is not None and cancel_check():
                    cancelled = True
                    break
                pop_cands.append(evaluate_u(u_vec, generation=0))

            for gen in range(1, max_gens + 1):
                if cancelled or (cancel_check is not None and cancel_check()):
                    cancelled = True
                    break
                gens_executed = gen

                # Rank & crowding distance on current parent population
                objs = [c.objectives for c in pop_cands]
                cvs = [candidate_cv(c) for c in pop_cands]
                fronts = fast_non_dominated_sort(objs, cvs)
                ranks: Dict[int, int] = {}
                crowds: Dict[int, float] = {}
                for r_idx, front in enumerate(fronts):
                    cd = crowding_distance(front, objs)
                    for idx in front:
                        ranks[idx] = r_idx
                        crowds[idx] = cd[idx]

                def tournament_pick() -> int:
                    n_p = len(pop_cands)
                    i1 = int(rng.integers(0, n_p))
                    i2 = int(rng.integers(0, n_p))
                    if ranks[i1] < ranks[i2]:
                        return i1
                    if ranks[i2] < ranks[i1]:
                        return i2
                    return i1 if crowds[i1] >= crowds[i2] else i2

                # Generate bounded offspring via SBX + Polynomial Mutation
                off_u: List[np.ndarray] = []
                while len(off_u) < pop_size:
                    p1_idx = tournament_pick()
                    p2_idx = tournament_pick()
                    c1_u, c2_u = _sbx_crossover(
                        pop_u[p1_idx],
                        pop_u[p2_idx],
                        rng,
                        prob=cfg.crossover_prob,
                        eta_c=cfg.sbx_eta,
                    )
                    off_u.append(_polynomial_mutation(c1_u, rng, eta_m=cfg.mutation_eta))
                    if len(off_u) < pop_size:
                        off_u.append(_polynomial_mutation(c2_u, rng, eta_m=cfg.mutation_eta))

                off_cands: List[MDOCandidate] = []
                for u_child in off_u:
                    if cancel_check is not None and cancel_check():
                        cancelled = True
                        break
                    off_cands.append(evaluate_u(u_child, generation=gen))

                if not off_cands:
                    break

                # Elitist (mu + lambda) Feasibility-First environmental selection
                comb_u = pop_u + off_u[: len(off_cands)]
                comb_cands = pop_cands + off_cands
                comb_objs = [c.objectives for c in comb_cands]
                comb_cvs = [candidate_cv(c) for c in comb_cands]
                comb_fronts = fast_non_dominated_sort(comb_objs, comb_cvs)

                next_u: List[np.ndarray] = []
                next_cands: List[MDOCandidate] = []
                for front in comb_fronts:
                    if len(next_cands) + len(front) <= pop_size:
                        for idx in front:
                            next_u.append(comb_u[idx])
                            next_cands.append(comb_cands[idx])
                    else:
                        cd = crowding_distance(front, comb_objs)
                        sorted_f = sorted(front, key=lambda idx: cd[idx], reverse=True)
                        need = pop_size - len(next_cands)
                        for idx in sorted_f[:need]:
                            next_u.append(comb_u[idx])
                            next_cands.append(comb_cands[idx])
                        break

                pop_u = next_u
                pop_cands = next_cands

                feas_all = [c for c in all_candidates if c.feasible]
                pareto_now = _extract_feasible_pareto(feas_all)
                best_now = max(feas_all, key=lambda c: c.utility_score) if feas_all else min(
                    all_candidates, key=candidate_cv
                )
                summ = MDOGenerationSummary(
                    generation=gen,
                    max_generations=max_gens,
                    evaluated_total=len(all_candidates),
                    feasible_count=len(feas_all),
                    pareto_size=len(pareto_now),
                    best_utility=best_now.utility_score,
                    best_tsfc=best_now.tsfc_total_kg_N_h,
                    best_mass_kg=best_now.dry_mass_kg,
                    min_hard_failed=min(c.hard_block_failed for c in all_candidates),
                )
                gen_summaries.append(summ)
                if progress_callback is not None:
                    progress_callback(summ)

        # Optional local SLSQP polish on best feasible NSGA-II solution (strictly within total_iter_cap <= 15)
        nsga2_eval_count = len(all_candidates)
        slsqp_res: Optional[LocalRefinementResult] = None
        feasible_pool = [c for c in all_candidates if c.feasible]
        infeasible_pool = [c for c in all_candidates if not c.feasible]
        remaining_budget = total_iter_cap - gens_executed

        if (
            cfg.enable_slsqp_polish
            and not cancelled
            and feasible_pool
            and remaining_budget >= 1
        ):
            best_pre = max(feasible_pool, key=lambda c: c.utility_score)
            polish_iters = min(cfg.slsqp_max_iters, remaining_budget)
            slsqp = SLSQPLocalOptimizer(
                self._graph,
                pipeline=self._pipeline,
                gate_engine=self._gate_engine,
                audit_ledger=None,
            )
            slsqp_res = slsqp.refine(
                best_pre.state,
                design_vars=vnames,
                bounds={nm: (float(lb[i]), float(ub[i])) for i, nm in enumerate(vnames)},
                weights=weights,
                max_iters=polish_iters,
                auto_scale_geometry=cfg.auto_scale_geometry,
                cancel_check=cancel_check,
            )
            gens_executed = min(total_iter_cap, gens_executed + slsqp_res.iterations_used)
            if slsqp_res.feasible:
                st_p = slsqp_res.best_state
                cand_seq += 1
                margin_p = min(
                    float(st_p["SM_0D_pct"]) / 25.0,
                    float(st_p["imp_disk_burst_ratio_100pct"]) / 1.5,
                )
                polished_cand = MDOCandidate(
                    candidate_id=cand_seq,
                    generation=gens_executed,
                    x_values=slsqp_res.best_evaluation.requested_values,
                    objectives=(
                        float(st_p["tsfc_total_tank_kg_N_h"]),
                        float(st_p["engine_dry_mass_total_kg"]),
                        float(st_p["total_major_part_count"]),
                        -margin_p,
                    ),
                    utility_score=slsqp_res.best_utility,
                    hard_block_failed=0,
                    converged=True,
                    feasible=True,
                    tsfc_total_kg_N_h=float(st_p["tsfc_total_tank_kg_N_h"]),
                    dry_mass_kg=float(st_p["engine_dry_mass_total_kg"]),
                    total_major_part_count=float(st_p["total_major_part_count"]),
                    margin_score=margin_p,
                    state=st_p,
                    pipeline_result=slsqp_res.best_pipeline_result,
                )
                all_candidates.append(polished_cand)
                feasible_pool.append(polished_cand)

        # Fit EQ-08-08 Mahalanobis OOD guard on evaluated cloud for telemetry & v1.2 surrogate readiness
        ood_guard: Optional[MahalanobisOODGuard] = None
        if len(all_candidates) >= 2:
            X_cloud = np.asarray(
                [[c.x_values[nm] for nm in vnames] for c in all_candidates],
                dtype=np.float64,
            )
            ood_guard = MahalanobisOODGuard(threshold=HARD_MAHALANOBIS_MAX).fit(
                X_cloud, feature_names=vnames
            )
            all_candidates = [
                MDOCandidate(
                    candidate_id=c.candidate_id,
                    generation=c.generation,
                    x_values=c.x_values,
                    objectives=c.objectives,
                    utility_score=c.utility_score,
                    hard_block_failed=c.hard_block_failed,
                    converged=c.converged,
                    feasible=c.feasible,
                    tsfc_total_kg_N_h=c.tsfc_total_kg_N_h,
                    dry_mass_kg=c.dry_mass_kg,
                    total_major_part_count=c.total_major_part_count,
                    margin_score=c.margin_score,
                    state=c.state,
                    pipeline_result=c.pipeline_result,
                    mahalanobis_dist=ood_guard.distance([c.x_values[nm] for nm in vnames]),
                )
                for c in all_candidates
            ]
            feasible_pool = [c for c in all_candidates if c.feasible]
            infeasible_pool = [c for c in all_candidates if not c.feasible]

        # Extract STRICTLY feasible Pareto front (EQ-08-02)
        pareto_front = _extract_feasible_pareto(feasible_pool)

        if pareto_front:
            winner = max(pareto_front, key=lambda c: c.utility_score)
        else:
            winner = min(all_candidates, key=candidate_cv)

        effective_cap = min(HARD_AUTONOMOUS_ITERS_MAX, total_iter_cap)
        final_state = apply_parameter_updates(
            winner.state,
            {
                "mdo_optimizer_family": "NSGA2_SLSQP_direct_physics",
                "mdo_local_autonomous_iters_max": effective_cap,
                "mdo_local_autonomous_iters_used": min(gens_executed, effective_cap),
                "mdo_pareto_population_size": schema_pop_size,
                "mdo_pareto_generations_max": schema_gen_max,
            },
            graph=self._graph,
            source=ParameterSource.MDO, writer="NSGA2Optimizer.optimize",
            provenance="mdo_nsga2_slsqp_best",
            aux_updates={
                "mdo_actual_population_size": pop_size,
                "mdo_actual_generations": max_gens,
                "mdo_backend_used": backend_used,
            },
            validate_ranges=False,
        )
        final_report = self._gate_engine.evaluate_all(final_state)
        final_res = PipelineResult(
            final_state=final_state,
            gate_report=final_report,
            iterations=winner.pipeline_result.iterations,
            converged=winner.pipeline_result.converged,
            final_residual_rel=winner.pipeline_result.final_residual_rel,
            elapsed_s=winner.pipeline_result.elapsed_s,
            stage_timings_s=winner.pipeline_result.stage_timings_s,
            process_rss_mb=winner.pipeline_result.process_rss_mb,
            process_ram_pct=winner.pipeline_result.process_ram_pct,
            host_ram_pct=winner.pipeline_result.host_ram_pct,
            golden_regression=winner.pipeline_result.golden_regression,
        )
        total_evals = nsga2_eval_count + (slsqp_res.evaluations_count if slsqp_res else 0)
        elapsed_s = time.perf_counter() - t0

        if self._ledger is not None:
            self._ledger.record(
                "MDO_NSGA2_RUN",
                {
                    "backend": backend_used,
                    "design_vars": list(vnames),
                    "population_size": pop_size,
                    "autonomous_iters_used": min(gens_executed, effective_cap),
                    "autonomous_iters_max": effective_cap,
                    "evaluations_count": total_evals,
                    "feasible_count": len(feasible_pool),
                    "pareto_front_size": len(pareto_front),
                    "initial_utility": round(initial_utility, 6),
                    "best_utility": round(winner.utility_score, 6),
                    "best_hard_failed": int(final_report.hard_block_failed),
                    "elapsed_s": round(elapsed_s, 4),
                    "cancelled": cancelled,
                },
                actor="mdo_nsga2_optimizer",
                state_sha256=final_state.state_sha256,
            )

        return MDOResult(
            seed_state=seed_state,
            best_state=final_state,
            best_pipeline_result=final_res,
            pareto_front=pareto_front,
            infeasible_archive=tuple(sorted(infeasible_pool, key=candidate_cv)),
            all_evaluated=tuple(all_candidates),
            generation_history=tuple(gen_summaries),
            design_vars=vnames,
            weights=weights,
            initial_utility=initial_utility,
            best_utility=winner.utility_score,
            feasible_count=len(feasible_pool),
            evaluations_count=total_evals,
            autonomous_iters_used=min(gens_executed, effective_cap),
            autonomous_iters_max=effective_cap,
            backend_used=backend_used,
            elapsed_s=elapsed_s,
            ood_guard=ood_guard,
            slsqp_refinement=slsqp_res,
            cancelled=cancelled,
        )


def _extract_feasible_pareto(feasible_candidates: Sequence[MDOCandidate]) -> Tuple[MDOCandidate, ...]:
    """Return non-dominated strictly feasible Pareto front sorted by utility descending."""
    strict = [c for c in feasible_candidates if c.feasible and c.hard_block_failed == 0]
    if not strict:
        return ()
    objs = [c.objectives for c in strict]
    cvs = [0.0] * len(strict)
    fronts = fast_non_dominated_sort(objs, cvs)
    if not fronts or not fronts[0]:
        return ()
    front0 = [strict[idx] for idx in fronts[0]]
    return tuple(sorted(front0, key=lambda c: c.utility_score, reverse=True))
