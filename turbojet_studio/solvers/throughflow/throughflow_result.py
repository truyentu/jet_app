from dataclasses import dataclass
from .blade_sections import BladeSection
from .radial_equilibrium import Distribution


@dataclass(frozen=True, slots=True)
class ThroughflowResult:
    converged: bool
    mass_error_pct: float | None
    energy_error_pct: float | None
    min_hub_reaction: float | None
    valid_for_cad: bool
    blocking_reasons: tuple[str,...]
    stations: tuple[Distribution,...] = ()
    impeller: tuple[BladeSection,...] = ()
    diffuser: tuple[BladeSection,...] = ()
    ngv: tuple[BladeSection,...] = ()
    rotor: tuple[BladeSection,...] = ()

    def summary(self):
        return dict(converged=self.converged, mass_error_pct=self.mass_error_pct,
                    energy_error_pct=self.energy_error_pct, min_hub_reaction=self.min_hub_reaction,
                    valid_for_cad=self.valid_for_cad, blocking_reasons=self.blocking_reasons,
                    n_span=len(self.impeller), fidelity="preliminary")
