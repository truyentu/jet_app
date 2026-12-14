"""Preliminary isothermal Martin/Egli leakage and rotating cavities (SI).

Carryover correlation: Texas A&M TRC-SEAL-01-19 p.16 eqs. 5-6.
Area means use the exact ideal gas pressure integral over the disk face.
"""
from math import exp, expm1, log, pi, sqrt


def labyrinth_leakage(P_in, P_out, T_in, radius_m, hot_gap_m, teeth=5, pitch_m=.0025, Cd=.63):
    if min(P_in,P_out,T_in,radius_m,hot_gap_m,pitch_m,Cd) <= 0 or teeth < 1:
        raise ValueError("invalid seal geometry or boundary")
    high, low = max(P_in,P_out), min(P_in,P_out)
    area = 2*pi*radius_m*hot_gap_m
    carry = 1-(1+16.6*hot_gap_m/pitch_m)**-2
    epsilon = sqrt(teeth/(teeth*(1-carry)+carry))
    flux = sqrt((high**2-low**2)/(287*T_in*(teeth+log(high/low))))
    return (1 if P_in >= P_out else -1)*Cd*area*epsilon*flux


def disk_pressure(P_inner, T, omega, r_inner, r_outer, swirl):
    """Return outer-edge and area-mean pressure. K = tangential gas speed / U."""
    if r_outer <= r_inner or min(P_inner,T) <= 0:
        raise ValueError("invalid disk annulus")
    x = (swirl*omega)**2*(r_outer**2-r_inner**2)/(2*287*T)
    return P_inner*exp(x), P_inner*(expm1(x)/x if x else 1.)
