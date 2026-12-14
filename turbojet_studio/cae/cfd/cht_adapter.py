from pathlib import Path
from .mesh_pipeline import mesh_manifest


def cht_config(job_root: Path, domain, mesh_file, solid_mesh_file):
    fluid = mesh_manifest(job_root, domain, mesh_file)
    solid = mesh_manifest(job_root, domain, solid_mesh_file)
    if fluid["mesh_sha256"] == solid["mesh_sha256"]:
        raise ValueError("Distinct solid and fluid meshes required")
    return dict(fluid, solver="chtMultiRegionFoam", solid_mesh=solid["mesh_file"],
                solid_mesh_sha256=solid["mesh_sha256"], coupled_patch="cht_interface",
                continuity=["temperature", "normal_heat_flux"])
