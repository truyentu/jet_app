from dataclasses import dataclass
from ...solvers.maps.compressor_map import TabularCompressorMap, MapSource
from ...solvers.maps.turbine_map import TabularTurbineMap
from .convergence_audit import convergence_audit
from ..job import number


@dataclass(frozen=True, slots=True)
class CFDMap:
    table: TabularCompressorMap | TabularTurbineMap
    geometry_sha256: str
    mesh_sha256: str
    delta_eta: float
    delta_loss: float


def extract_map(report, spec, *, eta_1d, loss_1d):
    domain = spec["domain"]
    if (domain not in ("compressor", "turbine") or report["domain"] != domain
            or report["identity"] != spec["identity"]
            or report["mesh_sha256"] != spec["mesh_sha256"]
            or report["source"] != "CFD"
            or not convergence_audit(report, spec["criteria"]).verification_passed):
        raise ValueError("Unverified CFD map or mesh mismatch")
    cls = TabularCompressorMap if domain == "compressor" else TabularTurbineMap
    table = cls(**report["map"], map_source=MapSource.CFD)
    return CFDMap(table, spec["identity"]["geometry_sha256"], spec["mesh_sha256"],
                  number(report["eta"])-number(eta_1d), number(report["loss"])-number(loss_1d))
