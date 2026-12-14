from pathlib import Path
from .mesh_pipeline import mesh_manifest


def openfoam_config(job_root: Path, domain, mesh_file):
    if domain not in ("combustor", "inlet", "nozzle"):
        raise ValueError("Invalid OpenFOAM domain")
    spec = mesh_manifest(job_root, domain, mesh_file)
    reacting = domain == "combustor"
    return dict(spec, solver="reactingFoam" if reacting else "rhoSimpleFoam",
                chemistry=reacting, turbulence="kOmegaSST", energy="sensibleEnthalpy")
