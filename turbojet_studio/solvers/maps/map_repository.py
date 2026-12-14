"""Compact, self-contained map payloads safe for immutable state and project JSON."""
from ._grid import digest
from .compressor_map import AnalyticalCompressorMap, TabularCompressorMap
from .turbine_map import AnalyticalTurbineMap, TabularTurbineMap

_TYPES = {"compressor": {"tabular_compressor_v1": TabularCompressorMap,
                         "analytical_compressor_v1": AnalyticalCompressorMap},
          "turbine": {"tabular_turbine_v1": TabularTurbineMap,
                      "analytical_turbine_v1": AnalyticalTurbineMap}}


class MapRepository:
    def __init__(self, compressor=None, turbine=None):
        self.compressor = compressor
        self.turbine = turbine

    def register(self, *, compressor=None, turbine=None):
        if compressor is not None:
            self.compressor = compressor
        if turbine is not None:
            self.turbine = turbine
        return self

    def to_dict(self):
        return {k: getattr(self,k).to_dict() for k in _TYPES if getattr(self,k) is not None}

    @property
    def map_sha256(self):
        return digest(self.to_dict())

    @classmethod
    def from_dict(cls, data):
        from collections.abc import Mapping
        from math import isfinite

        def numeric(value):
            if isinstance(value, (tuple, list)):
                return all(numeric(v) for v in value)
            return type(value) in (float, int) and isfinite(value)

        if not isinstance(data, Mapping):
            raise ValueError("Expected component maps object")
        maps = {}
        for name, raw in data.items():
            if not isinstance(raw, Mapping) or not isinstance(raw.get("kind"), str):
                raise ValueError(f"Invalid map object: {name}")
            for key, value in raw.items():
                if key in ("kind", "map_source", "diffuser_type"):
                    if not isinstance(value, str):
                        raise ValueError(f"Invalid {key}")
                elif not numeric(value):
                    raise ValueError(f"Expected finite numbers in {name}.{key}")
            kwargs = dict(raw)
            model = _TYPES.get(name, {}).get(kwargs.pop("kind", None))
            if model is None:
                raise ValueError(f"Unsupported component map: {name}")
            try:
                maps[name] = model(**kwargs)
            except (TypeError, OverflowError) as exc:
                raise ValueError(f"Invalid {name} map: {exc}") from exc
        return cls(**maps)

    def attach(self, state, *, graph):
        return state.with_updates({"coupled_mda_converged": False}, graph=graph, validate_ranges=False, aux_updates={
            "secondary_air_summary": None, "thermal_summary": None, "throughflow_summary": {},
            "secondary_air_corners": {}, "catalog_summary": {}, "mda_failure_reason": None,
            "component_maps": self.to_dict(), "map_sha256": self.map_sha256,
            "cp2_degraded_thrust_by_eta": {}, "mission_points_results": {},
            "envelope": [], "converged_points": 0, "total_points": 0})
