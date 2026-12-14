"""Each sample is one paired rotor/casing location. All displacements are radial, outward positive."""
from dataclasses import dataclass
from .job import number


@dataclass(frozen=True, slots=True)
class ClearanceResult:
    status: str
    min_clearance_mm: float | None
    passed: bool


def verify_clearance(load_cases, design_rpm):
    case = load_cases.get("overspeed_107pct")
    if (not case or case.get("speed_pct") != 107 or not case.get("samples")
            or abs(number(case.get("rpm", 0)) - 1.07*number(design_rpm)) > .01):
        return ClearanceResult("MISSING_LOAD_CASE", None, False)
    gaps = []
    for p in case["samples"]:
        rotor = number(p["tip_radius_mm"]) + number(p["tip_growth_mm"])
        casing = number(p["case_radius_mm"]) + number(p["case_growth_mm"])
        if min(rotor, casing) <= 0:
            raise ValueError("Invalid deformed radius")
        gaps.append(casing - rotor)
    gap = min(gaps)
    return ClearanceResult("PASS" if gap > 0 else "RUB", gap, gap > 0)
