"""Simple radial equilibrium with constant total enthalpy and spanwise entropy."""
from math import pi, sqrt
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Triangle:
    span: float
    r: float
    P_Pa: float
    rho: float
    C_m: float
    C_theta: float
    U: float
    blockage: float
    dm_kg_s: float


@dataclass(frozen=True, slots=True)
class Distribution:
    station: object
    points: tuple[Triangle, ...]
    residuals_kg_s: tuple[float, ...]
    converged: bool

    @property
    def power_W(self):
        return sum(x.dm_kg_s*x.U*x.C_theta for x in self.points)


def solve_radial_equilibrium(station, mdot, omega, Tt, Pt, mach, swirl, *,
                             n_span=7, blockage=.97, vortex="free", max_iter=45, gamma=1.4):
    if n_span < 3 or not 0 < blockage <= 1 or mdot <= 0 or station.r_hub <= 0:
        raise ValueError("invalid_span_or_flux")
    dr = (station.r_shroud-station.r_hub)/(n_span-1)
    if dr <= 0 or vortex not in ("free", "controlled"):
        raise ValueError("invalid_annulus_or_vortex")
    # Ctheta = K r^q. dh/dr=Ctheta^2/r, d(Cm^2)/dr=-2(1+q)*Ctheta^2/r.
    q = -1. if vortex == "free" else -.85
    cp = 287.*gamma/(gamma-1)
    tm = Tt/(1+.5*(gamma-1)*mach**2)
    pm = Pt*(tm/Tt)**(gamma/(gamma-1))
    grid = []
    for i in range(n_span):
        f = i/(n_span-1)
        r = station.r_hub+i*dr
        ct = swirl*(r/station.mean)**q
        dh = (ct**2-swirl**2)/(2*q)
        t = tm + dh/cp
        if t <= 0:
            raise ValueError("nonpositive_static_temperature")
        p = pm*(t/tm)**(gamma/(gamma-1))
        rho = p/(287*t)
        weight = pi*r*dr*blockage*rho*(1 if i in (0,n_span-1) else 2)
        grid.append((f,r,p,rho,ct,2*(q+1)*dh,weight))
    lo = max(row[5] for row in grid)
    hi = lo + (2*mdot/sum(row[-1] for row in grid))**2
    history = []
    for it in range(max(1, max_iter)):
        mid = (lo+hi)/2
        speeds = [sqrt(max(0.,mid-row[5])) for row in grid]
        residual = sum(row[-1]*cm for row,cm in zip(grid,speeds))-mdot
        history.append(residual)
        if abs(residual) <= mdot*1e-9:
            break
        if residual > 0:
            hi = mid
        else:
            lo = mid
    points = tuple(Triangle(f,r,p,rho,cm,ct,omega*r,blockage,w*cm)
                   for (f,r,p,rho,ct,_,w),cm in zip(grid,speeds))
    return Distribution(station, points, tuple(history), max_iter > 0 and abs(residual) <= mdot*1e-9)
