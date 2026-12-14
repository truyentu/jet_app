"""Mission requirements independent of solver state."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Optional, Tuple


def _number(name: str, value: float, lo: float, hi: float) -> None:
    if (type(value) not in (float, int) or not lo <= value <= hi
            or not math.isfinite(value)):
        raise ValueError(f"{name} must be finite and in [{lo}, {hi}]")


def _name(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")


@dataclass(frozen=True, slots=True)
class OperatingPoint:
    point_id: str
    altitude_m: float = 0.0
    mach: float = 0.0
    delta_isa_K: float = 0.0
    required_thrust_N: Optional[float] = None
    role: str = "sizing"

    def __post_init__(self) -> None:
        _name("point_id", self.point_id)
        _name("role", self.role)
        _number("altitude_m", self.altitude_m, -500, 15000)
        _number("mach", self.mach, 0, 1.2)
        _number("delta_isa_K", self.delta_isa_K, -40, 35)
        if self.required_thrust_N is not None:
            _number("required_thrust_N", self.required_thrust_N, 0, math.inf)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> OperatingPoint:
        return cls(**data)


@dataclass(frozen=True, slots=True)
class MissionSpec:
    project_name: str
    sls_thrust_target_N: float
    od_max_m: Optional[float] = None
    length_max_m: Optional[float] = None
    dry_mass_max_kg: Optional[float] = None
    fuel_type: str = "Jet-A1"
    operating_points: Tuple[OperatingPoint, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        _name("project_name", self.project_name)
        _number("sls_thrust_target_N", self.sls_thrust_target_N, 20, 2000)
        for key in ("od_max_m", "length_max_m", "dry_mass_max_kg"):
            value = getattr(self, key)
            if value is not None:
                _number(key, value, 0, math.inf)
                if value <= 0:
                    raise ValueError(f"{key} must be positive")
        if self.fuel_type not in ("Jet-A", "Jet-A1", "JP-8", "JP-10", "Diesel", "SAF"):
            raise ValueError("Unsupported fuel_type")
        if not isinstance(self.notes, str):
            raise ValueError("notes must be text")
        if not isinstance(self.operating_points, (tuple, list)) or not all(
            isinstance(p, OperatingPoint) for p in self.operating_points
        ):
            raise ValueError("operating_points must contain OperatingPoint records")
        points = tuple(self.operating_points)
        if len({p.point_id.strip() for p in points}) != len(points):
            raise ValueError("Duplicate point_id")
        object.__setattr__(self, "operating_points", points)

    @property
    def envelope(self) -> MissionEnvelope:
        return MissionEnvelope.from_mission(self)

    @property
    def sizing_point(self) -> OperatingPoint:
        return self.envelope.sizing_point

    @property
    def verification_points(self) -> Tuple[OperatingPoint, ...]:
        return self.envelope.verification_points

    def to_dict(self) -> dict:
        return {**asdict(self), "operating_points": [p.to_dict() for p in self.operating_points]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MissionSpec:
        fields = dict(data)
        points = fields.pop("operating_points", ())
        if not isinstance(points, (list, tuple)):
            raise ValueError("Invalid operating_points")
        return cls(**fields, operating_points=tuple(OperatingPoint.from_dict(p) for p in points))


@dataclass(frozen=True, slots=True)
class MissionEnvelope:
    sizing_point: OperatingPoint
    verification_points: Tuple[OperatingPoint, ...]

    @classmethod
    def from_mission(cls, mission: MissionSpec) -> MissionEnvelope:
        # Sprint 2 used sizing as the default role. Keep additional points as checks.
        choices = [p for p in mission.operating_points if p.role == "sizing"]
        explicit = [p for p in choices if p.required_thrust_N is not None]
        if len(explicit) > 1:
            raise ValueError("Ambiguous sizing thrust targets")
        point = (explicit or choices or [OperatingPoint("SLS")])[0]
        if point.required_thrust_N == 0:
            raise ValueError("Sizing thrust must be positive")
        return cls(point, tuple(p for p in mission.operating_points if p is not point))

    def to_dict(self) -> dict:
        return dict(sizing_point=self.sizing_point.to_dict(),
                    verification_points=[p.to_dict() for p in self.verification_points])
