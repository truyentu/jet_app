"""Turbine capacity normalized to the design corrected speed and choked flow."""
from dataclasses import asdict, dataclass
import math
from typing import Protocol
from cycle.off_design import _turbine_eff_off_design, _turbine_flow_factor
from ._grid import MapData, MapSource, axis, bracket, interpolate, matrix, plain


class TurbineMapProtocol(Protocol):
    map_source: MapSource
    map_sha256: str

    def evaluate(self, Nt_corr: float, PR_t: float) -> dict: ...


@dataclass(frozen=True)
class AnalyticalTurbineMap(MapData):
    pr_des: float
    eta_t_des: float
    map_source = MapSource.ANALYTICAL

    def __post_init__(self):
        if (not all(type(v) in (int, float) and math.isfinite(v) for v in (self.pr_des, self.eta_t_des))
                or self.pr_des <= 1 or not 0 < self.eta_t_des <= 1):
            raise ValueError("Invalid analytical turbine map")

    def to_dict(self):
        return dict(kind="analytical_turbine_v1", **asdict(self))

    def evaluate(self, Nt_corr, PR_t):
        if not math.isfinite(Nt_corr) or not math.isfinite(PR_t):
            raise ValueError("Nonfinite turbine coordinates")
        return dict(flow_factor=_turbine_flow_factor(PR_t),
                    eta_t=_turbine_eff_off_design(PR_t, self.pr_des, self.eta_t_des),
                    choked=PR_t >= 1.85, out_of_domain=not (0.3 <= Nt_corr <= 1.4 and PR_t >= 1))


@dataclass(frozen=True)
class TabularTurbineMap(MapData):
    Nt_corr: tuple
    PR_t: tuple
    flow_factor: tuple
    eta_t: tuple
    map_source: MapSource = MapSource.ANALYTICAL

    def __post_init__(self):
        object.__setattr__(self, "map_source", MapSource(self.map_source))
        object.__setattr__(self, "Nt_corr", axis(self.Nt_corr))
        object.__setattr__(self, "PR_t", axis(self.PR_t))
        if self.Nt_corr[0] <= 0 or self.PR_t[0] < 1:
            raise ValueError("Invalid turbine axes")
        object.__setattr__(self, "flow_factor", matrix(self.flow_factor, self.Nt_corr, self.PR_t, inclusive=True))
        object.__setattr__(self, "eta_t", matrix(self.eta_t, self.Nt_corr, self.PR_t, hi=1))

    def to_dict(self):
        return plain(dict(kind="tabular_turbine_v1", **asdict(self)))

    def evaluate(self, Nt_corr, PR_t):
        x, y = bracket(self.Nt_corr, Nt_corr), bracket(self.PR_t, PR_t)
        flow = interpolate(self.flow_factor,x,y)
        # Choked at unity or when the last two capacity samples form a plateau.
        j = len(self.PR_t)-2
        plateau = (PR_t >= self.PR_t[j] and
                   interpolate(self.flow_factor,x,(j,0.,False)) ==
                   interpolate(self.flow_factor,x,(j,1.,False)))
        return dict(flow_factor=flow, eta_t=interpolate(self.eta_t,x,y),
                    choked=flow >= 1 or plateau, out_of_domain=x[2] or y[2])
