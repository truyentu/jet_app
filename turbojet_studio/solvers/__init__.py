"""Fast deterministic local MDA solvers (L1..L8, <2 s SLA) and read-only JE-180 Golden adapter."""

from turbojet_studio.solvers.je180_golden_adapter import (
    GoldenRegressionResult,
    JE180GoldenSnapshot,
    build_je180_seed_state,
    compare_against_golden,
    compute_protected_tree_manifest,
    load_je180_golden_snapshot,
)
from turbojet_studio.solvers.fast_pipeline import (
    FastMDAPipeline,
    MDAIterationRecord,
    PipelineResult,
    run_fast_mda,
)

__all__ = [
    "JE180GoldenSnapshot",
    "GoldenRegressionResult",
    "load_je180_golden_snapshot",
    "build_je180_seed_state",
    "compare_against_golden",
    "compute_protected_tree_manifest",
    "MDAIterationRecord",
    "PipelineResult",
    "FastMDAPipeline",
    "run_fast_mda",
]
