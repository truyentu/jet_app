from pathlib import Path
from .mesh_pipeline import mesh_manifest


def su2_config(job_root: Path, domain, mesh_file):
    if domain not in ("compressor", "turbine"):
        raise ValueError("Invalid SU2 domain")
    spec = mesh_manifest(job_root, domain, mesh_file)
    return dict(spec, solver="SU2_CFD", options=dict(
        SOLVER="RANS", KIND_TURB_MODEL="SST", MESH_FILENAME=spec["mesh_file"],
        MARKER_HEATFLUX="( hub, 0, shroud, 0, blade_walls, 0 )",
        CONV_RESIDUAL_MINVAL=-5))
