"""Compressor maps. Nc is relative corrected speed, beta runs choke to surge."""
from dataclasses import asdict, dataclass
import math
from typing import Protocol

from ..cycle_thermo_cht import GeneralCompressorMap
from ._grid import MapData, MapSource, axis, bracket, interpolate, lerp, matrix, plain


class CompressorMapProtocol(Protocol):
    pr_des: float
    mdot_c_des: float
    eta_c_des: float
    map_source: MapSource
    map_sha256: str

    def evaluate(self, Nc: float, beta: float, rni: float = 1.0) -> dict: ...


@dataclass
class AnalyticalCompressorMap(GeneralCompressorMap, MapData):
    map_source = MapSource.ANALYTICAL

    def __post_init__(self):
        numbers = (self.mdot_c_des, self.pr_des, self.eta_c_des, self.beta_des, self.rni_threshold,
                   self.backsweep_deg, self.tip_clearance_ratio_pct)
        if (not all(type(v) in (int, float) and math.isfinite(v) for v in numbers)
                or self.mdot_c_des <= 0 or self.pr_des <= 1 or not 0 < self.eta_c_des <= 1
                or not 0 < self.beta_des < 1 or not 0 < self.rni_threshold <= 1
                or self.tip_clearance_ratio_pct < 0 or not isinstance(self.diffuser_type, str)
                or self.diffuser_type not in ("vaneless", "vaned_airfoil", "pipe", "crossover_vaned")):
            raise ValueError("Invalid analytical compressor map")

    def to_dict(self):
        return dict(kind="analytical_compressor_v1", **asdict(self))

    def evaluate(self, Nc, beta, rni=1.0):
        if not all(map(math.isfinite, (Nc, beta, rni))) or rni <= 0:
            raise ValueError("Invalid compressor coordinates")
        out = super().evaluate(Nc, beta, rni)
        out["out_of_domain"] = not (0.35 <= Nc <= 1.25 and 0 <= beta <= 1)
        return out


@dataclass(frozen=True)
class TabularCompressorMap(MapData):
    """Rows ordered by Nc, columns by beta. First/last nodes are choke/surge lines."""
    Nc: tuple
    beta: tuple
    mdot_c: tuple
    PR_c: tuple
    eta_c: tuple
    map_source: MapSource = MapSource.ANALYTICAL
    rni_threshold: float = 0.5

    def __post_init__(self):
        def set_field(k,v):
            object.__setattr__(self,k,v)
        set_field("map_source", MapSource(self.map_source))
        set_field("Nc", axis(self.Nc))
        set_field("beta", axis(self.beta))
        if self.Nc[0] <= 0 or not 0 < self.rni_threshold <= 1:
            raise ValueError("Invalid speed or RNI threshold")
        set_field("mdot_c", matrix(self.mdot_c, self.Nc, self.beta))
        set_field("PR_c", matrix(self.PR_c, self.Nc, self.beta, lo=1., inclusive=True))
        set_field("eta_c", matrix(self.eta_c, self.Nc, self.beta, hi=1))
        if any(any(a < b for a,b in zip(row,row[1:])) for row in self.mdot_c):
            raise ValueError("Flow must not increase from choke to surge")

    def to_dict(self):
        return plain(dict(kind="tabular_compressor_v1", **asdict(self)))

    @property
    def pr_des(self):
        return self.evaluate(1.,0.5)["PR_c"]

    @property
    def mdot_c_des(self):
        return self.evaluate(1.,0.5)["mdot_c"]

    @property
    def eta_c_des(self):
        return self.evaluate(1.,0.5)["eta_c"]

    def evaluate(self, Nc, beta, rni=1.0):
        if not math.isfinite(rni) or rni <= 0:
            raise ValueError("Invalid RNI")
        x, y = bracket(self.Nc, Nc), bracket(self.beta, beta)
        i,u,_ = x
        def edge(grid,j):
            return lerp(grid[i][j], grid[i+1][j], u)
        ratio = min(1., max(0.15, rni)/self.rni_threshold)
        scale = ratio**0.08
        flow = interpolate(self.mdot_c,x,y)*scale
        pr = interpolate(self.PR_c,x,y)
        eta = interpolate(self.eta_c,x,y)
        if ratio < 1:
            eta = max(0.01, 1-(1-eta)*ratio**-0.16)
        surge, choke = edge(self.mdot_c,-1)*scale, edge(self.mdot_c,0)*scale
        ps = edge(self.PR_c,-1)
        sm, cm = 100*(flow-surge)/flow, 100*(choke-flow)/flow
        return dict(mdot_c=flow, PR_c=pr, eta_c=eta, PR_surge=ps, mdot_c_surge=surge,
                    mdot_c_choke=choke, SM_nasa_pct=100*(ps*flow/(pr*surge)-1),
                    SM_flow_stellenbosch_pct=sm, CM_flow_pct=cm, ORM_pct=sm+cm, K_TCR=1.,
                    rni_penalty_applied=ratio < 1, out_of_domain=x[2] or y[2])
