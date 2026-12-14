"""Numerical Multi-Disciplinary Optimization (MDO), OOD Mahalanobis Guard & Conformal UQ (Milestone M3)."""

from turbojet_studio.mdo.nsga2_optimizer import (
    MDOCandidate,
    MDOConfig,
    MDOGenerationSummary,
    MDOResult,
    NSGA2Optimizer,
    crowding_distance,
    fast_non_dominated_sort,
)
from turbojet_studio.mdo.ood_mahalanobis import (
    HARD_GP_UQ_THRESHOLD_PCT,
    HARD_MAHALANOBIS_MAX,
    MahalanobisOODGuard,
    OODCheckResult,
    SurrogateTrustDecision,
)
from turbojet_studio.mdo.slsqp_local import (
    DEFAULT_CONTINUOUS_MDO_VARS,
    HARD_AUTONOMOUS_ITERS_MAX,
    LocalRefinementResult,
    LocalRefinementStep,
    SLSQPLocalOptimizer,
    build_variable_bounds,
    validate_autonomous_iter_cap,
    validate_mdo_design_vars,
    validate_objective_weights,
)
from turbojet_studio.mdo.uq_conformal import (
    HARD_CONFORMAL_MIN_COVERAGE_PCT,
    HARD_CV_NRMSE_MAX_PCT,
    ConformalCoverageReport,
    ConformalInterval,
    SplitConformalUQ,
)

__all__ = [
    "DEFAULT_CONTINUOUS_MDO_VARS",
    "HARD_AUTONOMOUS_ITERS_MAX",
    "HARD_MAHALANOBIS_MAX",
    "HARD_GP_UQ_THRESHOLD_PCT",
    "HARD_CONFORMAL_MIN_COVERAGE_PCT",
    "HARD_CV_NRMSE_MAX_PCT",
    "MDOConfig",
    "MDOCandidate",
    "MDOGenerationSummary",
    "MDOResult",
    "NSGA2Optimizer",
    "fast_non_dominated_sort",
    "crowding_distance",
    "SLSQPLocalOptimizer",
    "LocalRefinementResult",
    "LocalRefinementStep",
    "validate_objective_weights",
    "validate_autonomous_iter_cap",
    "validate_mdo_design_vars",
    "build_variable_bounds",
    "MahalanobisOODGuard",
    "OODCheckResult",
    "SurrogateTrustDecision",
    "SplitConformalUQ",
    "ConformalInterval",
    "ConformalCoverageReport",
]
