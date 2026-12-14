"""Preliminary BLDC pump and metering valve requirement classes, SI."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FuelComponent:
    code: str
    mdot_fuel_max: float
    dp_max: float
    kind: str


FUEL_SYSTEM = tuple(FuelComponent(f"{kind}-REF-{size}",flow,dp,kind)
                    for kind in ("BLDC","valve")
                    for size,flow,dp in (("micro",.006,1e6),("mini",.025,1.5e6),
                                         ("medium",.05,2e6),("large",.12,3e6)))


def select_fuel_system(mdot_fuel_max,dp_max,components=FUEL_SYSTEM):
    return tuple(min((c for c in components if c.kind==kind and c.mdot_fuel_max>=mdot_fuel_max
                      and c.dp_max>=dp_max),key=lambda c:c.mdot_fuel_max,default=None)
                 for kind in ("BLDC","valve"))
