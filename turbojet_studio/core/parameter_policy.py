"""Immutable input ownership and per-solve protection."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, FrozenSet, Iterable, Mapping, Optional

from .design_state import DesignState, DesignStateValidationError
from .input_normalization import normalize_parameter_updates
from .master_graph_loader import MasterGraph
from .parameter_provenance import (
    ParameterOrigin, ParameterSource, get_locked_parameters, get_parameter_origin,
)


@dataclass(frozen=True, slots=True)
class SolvePolicy:
    locked_keys: FrozenSet[str] = frozenset()
    optimizer_keys: FrozenSet[str] = frozenset()
    allow_auto_sizing: bool = True

    def __post_init__(self) -> None:
        # Also freeze mutable sets supplied by callers before crossing worker threads.
        object.__setattr__(self, "locked_keys", frozenset(self.locked_keys))
        object.__setattr__(self, "optimizer_keys", frozenset(self.optimizer_keys))

    @property
    def protected_keys(self) -> FrozenSet[str]:
        return self.locked_keys | self.optimizer_keys


def resolve_solve_policy(state: DesignState, policy: Optional[SolvePolicy] = None) -> SolvePolicy:
    policy = policy or SolvePolicy()
    return replace(policy, locked_keys=policy.locked_keys | get_locked_parameters(state))


def apply_parameter_updates(
    state: DesignState, updates: Mapping[str, Any], *, graph: MasterGraph,
    source: ParameterSource, writer: str, lock_keys: Iterable[str] = (),
    unlock_keys: Iterable[str] = (), model_id: Optional[str] = None,
    evidence_ref: Optional[str] = None, provenance: Optional[str] = None,
    aux_updates: Optional[Mapping[str, Any]] = None, validate_ranges: bool = True,
    source_overrides: Optional[Mapping[str, ParameterSource]] = None,
) -> DesignState:
    """Record writes even for unchanged values. Lock-only edits preserve the last writer."""
    updates = normalize_parameter_updates(updates, graph=graph)
    lock, unlock = frozenset(lock_keys), frozenset(unlock_keys)
    unknown = (lock | unlock | updates.keys()) - state.values.keys()
    if unknown or lock & unlock:
        raise DesignStateValidationError(
            f"Unknown parameters {sorted(unknown)} or conflicting locks {sorted(lock & unlock)}"
        )
    aux = dict(aux_updates or {})
    records = dict(aux.get("parameter_origins", {}))
    records.update(state.auxiliary_context.get("parameter_origins", {}))
    for name in lock | unlock | updates.keys():
        previous = get_parameter_origin(state, name)
        locked = name in lock or (previous.locked and name not in unlock)
        if name in updates:
            owner = source_overrides.get(name, source) if source_overrides else source
            origin = ParameterOrigin(owner, writer, state.revision + 1, locked, model_id, evidence_ref)
        else:
            origin = replace(previous, locked=locked)
        records[name] = origin.pack()
    aux["parameter_origins"] = records
    return state.with_updates(
        updates, graph=graph, provenance=provenance or writer,
        aux_updates=aux, validate_ranges=validate_ranges,
    )
