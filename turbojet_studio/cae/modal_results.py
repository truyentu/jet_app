from dataclasses import dataclass
from .job import number


@dataclass(frozen=True, slots=True)
class ModalResult:
    nodal_diameter: int
    frequency_hz: float
    mode: int = 1

    def __post_init__(self):
        if (type(self.nodal_diameter) is not int or self.nodal_diameter < 0
                or type(self.mode) is not int or self.mode < 1 or number(self.frequency_hz) <= 0):
            raise ValueError("Invalid modal result")

    @classmethod
    def parse(cls, row):
        return cls(row.get("nodal_diameter", row.get("ND")), row["frequency_hz"], row.get("mode", 1))
