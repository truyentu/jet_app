from dataclasses import dataclass
from ..job import number
from .mesh_pipeline import audit_cfd_mesh_quality


@dataclass(frozen=True, slots=True)
class ConvergenceAudit:
    solver_completed: bool
    verification_passed: bool
    failed: tuple


def convergence_audit(data, limits):
    done = data.get("solver_completed") is True
    checks = dict(completed=done, mesh=audit_cfd_mesh_quality(data, limits))
    for key in ("residual_max", "mass_err_pct", "energy_err_pct", "gci_pct", "grid_delta_eta_pts"):
        checks[key] = 0 <= number(data[key]) <= limits[key]
    grids = data["grid_cells"]
    checks["refinement"] = (len(grids) >= 3 and all(type(n) is int and n > 0 for n in grids)
                            and all(a < b for a,b in zip(grids, grids[1:])))
    return ConvergenceAudit(done, all(checks.values()), tuple(k for k,v in checks.items() if not v))
