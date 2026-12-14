"""Design-speed frequency separation for each matching cyclic wave and mode."""
from dataclasses import dataclass
from .modal_results import ModalResult
from .job import number


@dataclass(frozen=True, slots=True)
class CampbellResult:
    status: str
    margin_pct: float | None
    passed: bool
    missing_nd: tuple = ()
    crossings: tuple = ()


def evaluate_campbell(modes, excitations, rpm, min_margin_pct):
    modes = [m if isinstance(m, ModalResult) else ModalResult.parse(m) for m in modes]
    missing = {e["nd"] for e in excitations} - {m.nodal_diameter for m in modes}
    if missing or not excitations:
        return CampbellResult("MISSING_MODE", None, False, tuple(sorted(missing)))
    crossings = []
    for wave in excitations:
        hz = number(rpm) * number(wave["eo"]) / 60
        if hz <= 0:
            raise ValueError("Expected positive excitation frequency")
        for mode in modes:
            if mode.nodal_diameter == wave["nd"]:
                crossings.append(dict(nd=wave["nd"], eo=wave["eo"], frequency_hz=mode.frequency_hz,
                                      excitation_hz=hz, margin_pct=100*abs(mode.frequency_hz-hz)/hz))
    margin = min(row["margin_pct"] for row in crossings)
    passed = margin >= min_margin_pct
    return CampbellResult("PASS" if passed else "FAIL", margin, passed, crossings=tuple(crossings))
