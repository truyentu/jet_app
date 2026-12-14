"""ANSYS-independent surface inputs from the exact binary STL snapshots (millimeters)."""
from pathlib import Path
import struct
from .job import read_job, local, number


def geometry_to_fea(job_root: Path, *, geometry_sha256):
    job = read_job(job_root)
    geometry = job["geometry_manifest"]
    if geometry["geometry_sha256"] != geometry_sha256:
        raise ValueError("REJECT geometry_sha256 mismatch")
    parts = {}
    for name in job["solver_contracts"]["fea"]["rotors"]:
        part = geometry["parts"][name]
        raw = local(job_root, part["file"]).read_bytes()
        if (raw[:80].strip() != ("analysis mm "+geometry_sha256).encode()
                or struct.unpack_from("<I", raw, 80)[0] != part["triangles"]
                or len(raw) != 84+50*part["triangles"]):
            raise ValueError("Corrupt ANALYSIS STL")
        mat = job["materials"][name]
        parts[name] = dict(surface=part["file"], facets=part["surfaces"], material=mat,
                           material_status="AVAILABLE" if mat["record"] else "PENDING_VERIFICATION")
    return dict(identity=job["identity"], parts=parts, rotor_config=job["rotor_config"],
                rotor_config_sha256=job["rotor_config_sha256"], units="mm",
                element="C3D10", load_cases=["static_100pct", "overspeed_107pct"],
                criteria=job["solver_contracts"]["fea"])


def tetra_quality(nodes, tetrahedra):
    import numpy as np
    xyz = np.asarray(nodes, dtype=float)[np.asarray(tetrahedra)[:, :4]]
    edges = np.array([np.linalg.norm(xyz[:,i]-xyz[:,j], axis=1)
                      for i in range(4) for j in range(i)])
    volume = np.linalg.det(xyz[:,1:]-xyz[:,:1])/6
    if not np.isfinite(xyz).all() or edges.min() <= 0:
        raise ValueError("Invalid tetrahedron")
    return dict(elements=len(xyz), min_volume_mm3=float(volume.min()),
                max_aspect_ratio=float((edges.max(axis=0)/edges.min(axis=0)).max()))


def mesh_quality_ok(mesh, criteria):
    return (type(mesh["elements"]) is int and mesh["elements"] >= criteria["min_elements"]
            and number(mesh["min_volume_mm3"]) > 0
            and 1 <= number(mesh["max_aspect_ratio"]) <= criteria["max_aspect_ratio"])


def mesh_convergence_audit(levels, criteria):
    if len(levels) < 2 or not all(mesh_quality_ok(x, criteria) for x in levels):
        return False
    if any(a["elements"] >= b["elements"] for a,b in zip(levels, levels[1:])):
        return False
    coarse, fine = levels[-2:]
    def close(a, b, limit):
        return min(number(a), number(b)) > 0 and abs(a-b)*100/b <= limit
    a, b = coarse["frequencies_hz"], fine["frequencies_hz"]
    return (close(coarse["stress_MPa"], fine["stress_MPa"], criteria["stress_delta_pct"])
            and bool(a) and len(a) == len(b)
            and all(close(x, y, criteria["frequency_delta_pct"]) for x,y in zip(a,b)))
