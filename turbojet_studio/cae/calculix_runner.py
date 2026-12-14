"""A worker must mesh these surfaces and supply missing process data before solving."""
from pathlib import Path
from .geometry_to_fea import geometry_to_fea
from .runtime import run_worker


def run_calculix(job_root: Path, *, geometry_sha256, worker, timeout=3600):
    spec = geometry_to_fea(job_root, geometry_sha256=geometry_sha256)
    if any(not part["material"]["record"] for part in spec["parts"].values()):
        raise ValueError("PENDING_VERIFICATION: missing process-specific material")
    return run_worker(job_root, "calculix", spec, worker, timeout)
