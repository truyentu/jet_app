"""Bind an actual worker-generated volume mesh to an exported domain."""
from pathlib import Path
from ..job import digest, encode, local, number, read_job


def mesh_manifest(job_root: Path, domain, mesh_file):
    job = read_job(job_root)
    registry = job["fluid_domains"]
    if registry["geometry_sha256"] != job["identity"]["geometry_sha256"]:
        raise ValueError("Geometry mismatch")
    path = local(job_root, mesh_file)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Missing mesh")
    mesh = path.relative_to(Path(job_root).resolve()).as_posix()
    return dict(identity=job["identity"], domain=domain, boundaries=registry["domains"][domain],
                mesh_file=mesh, mesh_sha256=digest(path.read_bytes()),
                criteria=job["solver_contracts"]["cfd"])


def audit_cfd_mesh_quality(metrics, limits):
    return (0 <= number(metrics["skewness_max"]) <= limits["skewness_max"]
            and limits["orthogonality_min"] <= number(metrics["orthogonality_min"]) <= 1
            and 0 < number(metrics["y_plus_max"]) <= limits["y_plus_max"])
