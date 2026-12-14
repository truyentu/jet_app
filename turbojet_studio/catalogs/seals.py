"""Preliminary seal geometry families. Gaps scale with the live hot clearances."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Seal:
    code: str
    max_radius_m: float
    teeth: int
    gap_factor: float
    rim_factor: float


SEALS = (Seal("LAB-REF-S",.03,5,.55,.65),Seal("LAB-REF-L",.11,6,.55,.65))
