"""Sparse, immutable design inputs. Unresolved quantities have no numeric value."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, FrozenSet, Mapping, Optional, Tuple

from .design_state import _deep_freeze, _deep_unfreeze
from .master_graph_loader import MasterGraph, load_master_graph
from .mission_spec import MissionSpec


class DesignMode(str, Enum):
    LEGACY_JE180 = "legacy_je180"
    BLANK_SHEET = "blank_sheet"


@dataclass(frozen=True, slots=True)
class DesignDraft:
    mission: Optional[MissionSpec] = None
    mode: DesignMode = DesignMode.BLANK_SHEET
    inputs: Mapping[str, Any] = field(default_factory=dict)
    locks: FrozenSet[str] = frozenset()
    unresolved: FrozenSet[str] = frozenset()

    def __post_init__(self) -> None:
        if self.mission is not None and not isinstance(self.mission, MissionSpec):
            raise ValueError("Invalid mission")
        object.__setattr__(self, "mode", DesignMode(self.mode))
        object.__setattr__(self, "inputs", _deep_freeze(dict(self.inputs)))
        object.__setattr__(self, "locks", frozenset(self.locks))
        if self.locks - self.inputs.keys():
            raise ValueError("Cannot lock unresolved parameters")
        keys = self.unresolved or load_master_graph().parameters.keys()
        object.__setattr__(self, "unresolved", frozenset(keys).difference(self.inputs))

    def with_inputs(self, updates: Mapping[str, Any], *, lock_keys=(), unlock_keys=()) -> DesignDraft:
        unknown = updates.keys() - self.inputs.keys() - self.unresolved
        if unknown:
            raise ValueError(f"Unknown parameters: {sorted(unknown)}")
        locks = self.locks.union(lock_keys).difference(unlock_keys)
        return replace(self, inputs={**self.inputs, **updates}, locks=locks,
                       unresolved=self.unresolved.difference(updates))

    def missing_mandatory_requirements(self) -> Tuple[str, ...]:
        missing = [] if self.mission else ["mission"]
        missing.extend(k for k in ("F_sls_target_N", "fuel_type") if self.inputs.get(k) is None)
        return tuple(missing)

    def to_dict(self) -> dict:
        return dict(mission=self.mission.to_dict() if self.mission else None,
                    mode=self.mode.value, inputs=_deep_unfreeze(self.inputs),
                    locks=sorted(self.locks), unresolved=sorted(self.unresolved))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, graph: Optional[MasterGraph] = None) -> DesignDraft:
        graph = graph or load_master_graph()
        inputs = data["inputs"]
        unresolved = graph.parameters.keys() - inputs.keys()
        if inputs.keys() - graph.parameters.keys() or set(data.get("unresolved", unresolved)) != unresolved:
            raise ValueError("Draft does not match the MasterGraph")
        return cls(MissionSpec.from_dict(data["mission"]) if data.get("mission") else None,
                   DesignMode(data["mode"]), inputs, frozenset(data["locks"]), frozenset(unresolved))
