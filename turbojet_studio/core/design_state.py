"""Immutable Single Source of Truth (`DesignState`) for the 690-parameter Master Graph.

Enforces GATE-08-02 (`design_state_immutable_ssot == True`):
  - Every parameter dictionary and auxiliary context is deeply frozen (MappingProxyType / tuple).
  - Exact 690-key completeness invariant against `MasterGraph`.
  - Strict type & finite-number checks (rejecting bool-as-int, NaN, Inf, unknown keys).
  - Deterministic SHA-256 content digest for immutable Audit Ledger linkage.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Tuple

from turbojet_studio.core.master_graph_loader import MasterGraph, ParameterSpec


class DesignStateValidationError(ValueError):
    """Raised when a DesignState violates parameter schema completeness, type, or bounds."""

    def __init__(self, message: str, violations: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.violations: Tuple[str, ...] = tuple(violations or ())


def _deep_freeze(obj: Any) -> Any:
    """Recursively freeze dicts/lists/sets into read-only MappingProxyType/tuple/frozenset."""
    if isinstance(obj, Mapping):
        return MappingProxyType({k: _deep_freeze(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return tuple(_deep_freeze(v) for v in obj)
    if isinstance(obj, tuple):
        # Preserve shared immutable origin tuples across all outputs of a stage.
        if all(type(v) in (str, int, bool, float, type(None)) for v in obj):
            return obj
        return tuple(_deep_freeze(v) for v in obj)
    if isinstance(obj, set):
        return frozenset(_deep_freeze(v) for v in obj)
    return obj


def _deep_unfreeze(obj: Any) -> Any:
    """Convert frozen MappingProxyType/tuple back to plain JSON-serializable dict/list."""
    if isinstance(obj, Mapping):
        return {str(k): _deep_unfreeze(v) for k, v in obj.items()}
    if isinstance(obj, (tuple, list)):
        return [_deep_unfreeze(v) for v in obj]
    if isinstance(obj, frozenset):
        return sorted(_deep_unfreeze(v) for v in obj)
    return obj


_NULLABLE_CACHE: Dict[Tuple[Tuple[str, str], ...], FrozenSet[str]] = {}


def _discover_gate_nullable_params(graph: MasterGraph) -> FrozenSet[str]:
    """Identify parameters explicitly null-checked in any gate expression across 01..08.yaml (cached)."""
    cache_key = tuple(sorted(graph.source_sha256.items()))
    cached = _NULLABLE_CACHE.get(cache_key)
    if cached is not None:
        return cached

    nullable: set[str] = {name for name, spec in graph.parameters.items() if spec.is_nullable}
    for gate in graph.gates:
        try:
            tree = ast.parse(gate.expression, mode="eval")
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                has_null = False
                names: List[str] = []
                for side in (node.left, *node.comparators):
                    if (isinstance(side, ast.Constant) and side.value is None) or (
                        isinstance(side, ast.Name) and side.id == "null"
                    ):
                        has_null = True
                    elif isinstance(side, ast.Name):
                        names.append(side.id)
                if has_null:
                    for nm in names:
                        if nm in graph.parameters:
                            nullable.add(nm)
    frozen = frozenset(nullable)
    _NULLABLE_CACHE[cache_key] = frozen
    return frozen


def _canonicalize_for_digest(val: Any) -> Any:
    """Canonicalize equivalent numeric representations (e.g. 4 vs 4.0, -0.0 vs 0.0) for SHA-256."""
    if isinstance(val, bool) or val is None or isinstance(val, str):
        return val
    if isinstance(val, (int, float)):
        fval = float(val)
        if fval == 0.0:
            return 0
        if fval.is_integer() and abs(fval) < (1 << 53):
            return int(fval)
        return fval
    return val


def _compute_values_sha256(values: Mapping[str, Any]) -> str:
    """Deterministic SHA-256 over the sorted 690 parameter values."""
    canonical = json.dumps(
        {k: _canonicalize_for_digest(values[k]) for k in sorted(values.keys())},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_single_value(
    spec: ParameterSpec,
    value: Any,
    *,
    nullable_names: FrozenSet[str],
    validate_ranges: bool,
) -> Optional[str]:
    if value is None:
        if spec.name in nullable_names:
            return None
        return f"{spec.name}: None is not allowed for non-nullable parameter (unit={spec.unit})"

    if spec.unit == "bool":
        if not isinstance(value, bool):
            return f"{spec.name}: expected bool, got {type(value).__name__} ({value!r})"
        return None

    if spec.unit in ("enum", "string"):
        if not isinstance(value, str):
            return f"{spec.name}: expected str for unit={spec.unit}, got {type(value).__name__} ({value!r})"
        if spec.unit == "enum" and spec.allowed_values is not None:
            if value not in spec.allowed_values:
                return (
                    f"{spec.name}={value!r} is not an allowed enum value "
                    f"(allowed={list(spec.allowed_values)})"
                )
        return None

    # Numeric unit: strictly reject bool (bool subclasses int in Python!) and non-finite floats
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{spec.name}: expected finite number for unit={spec.unit}, got {type(value).__name__} ({value!r})"
    fval = float(value)
    if not math.isfinite(fval):
        return f"{spec.name}: non-finite numeric value {value!r} is prohibited"

    if validate_ranges and spec.valid_range is not None:
        lo, hi = spec.valid_range
        if not (lo <= fval <= hi):
            return f"{spec.name}={fval} outside valid_range=[{lo}, {hi}] ({spec.unit})"
    return None


@dataclass(frozen=True, slots=True)
class DesignState:
    """Immutable 690-parameter engineering state (Single Source of Truth)."""

    values: Mapping[str, Any]
    auxiliary_context: Mapping[str, Any]
    state_sha256: str
    revision: int
    parent_sha256: Optional[str]
    provenance: str
    created_utc: str

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def __contains__(self, key: object) -> bool:
        return key in self.values

    def __len__(self) -> int:
        return len(self.values)

    @classmethod
    def create(
        cls,
        values: Mapping[str, Any],
        *,
        graph: MasterGraph,
        provenance: str = "initial",
        auxiliary_context: Optional[Mapping[str, Any]] = None,
        revision: int = 0,
        parent_sha256: Optional[str] = None,
        validate_ranges: bool = True,
        created_utc: Optional[str] = None,
    ) -> "DesignState":
        """Validate completeness (all 690 keys), types, and bounds, then construct an immutable state."""
        expected_keys = set(graph.parameters.keys())
        provided_keys = set(values.keys())
        violations: List[str] = []

        missing = sorted(expected_keys - provided_keys)
        extra = sorted(provided_keys - expected_keys)
        if missing:
            violations.append(f"Missing {len(missing)} required parameters: {missing[:10]}")
        if extra:
            violations.append(f"Unknown {len(extra)} parameters not in MasterGraph: {extra[:10]}")

        nullable_names = _discover_gate_nullable_params(graph)
        normalized: Dict[str, Any] = {}
        for pname in sorted(expected_keys):
            if pname not in values:
                continue
            spec = graph.parameters[pname]
            val = values[pname]
            err = _validate_single_value(
                spec, val, nullable_names=nullable_names, validate_ranges=validate_ranges
            )
            if err is not None:
                violations.append(err)
            normalized[pname] = val

        if violations:
            raise DesignStateValidationError(
                f"DesignState validation failed with {len(violations)} violation(s): {violations[0]}",
                violations=violations,
            )

        frozen_values = MappingProxyType(normalized)
        frozen_aux = _deep_freeze(dict(auxiliary_context or {}))
        digest = _compute_values_sha256(normalized)
        ts = created_utc or datetime.now(timezone.utc).isoformat()
        return cls(
            values=frozen_values,
            auxiliary_context=frozen_aux,
            state_sha256=digest,
            revision=revision,
            parent_sha256=parent_sha256,
            provenance=provenance,
            created_utc=ts,
        )

    @classmethod
    def from_master_graph_golden(
        cls,
        graph: MasterGraph,
        *,
        auxiliary_context: Optional[Mapping[str, Any]] = None,
        provenance: str = "master_graph_je180_golden",
    ) -> "DesignState":
        """Instantiate an immutable DesignState seeded from all 690 `je180_golden_value` entries."""
        return cls.create(
            graph.golden_values_dict(),
            graph=graph,
            provenance=provenance,
            auxiliary_context={**(auxiliary_context or {}), "parameter_seed": provenance},
            revision=0,
            parent_sha256=None,
            validate_ranges=True,
        )

    def with_updates(
        self,
        updates: Mapping[str, Any],
        *,
        graph: MasterGraph,
        provenance: str = "update",
        aux_updates: Optional[Mapping[str, Any]] = None,
        validate_ranges: bool = True,
    ) -> "DesignState":
        """Functional immutable update returning a new DesignState linked via parent_sha256."""
        unknown = sorted(set(updates.keys()) - set(graph.parameters.keys()))
        if unknown:
            raise DesignStateValidationError(
                f"Unknown parameter(s) in update: {unknown}",
                violations=[f"Unknown parameter: {k}" for k in unknown],
            )
        merged_values = dict(self.values)
        merged_values.update(updates)

        # create() freezes nested containers again. Avoid thawing hundreds of
        # origin records only to replace them in the same update.
        merged_aux = dict(self.auxiliary_context)
        if aux_updates:
            merged_aux.update(aux_updates)
        if self.revision == 0 and "golden" in self.provenance.lower():
            merged_aux.setdefault("parameter_seed", self.provenance)
        if "parameter_origins" not in (aux_updates or {}) and (
            "parameter_seed" in merged_aux or "parameter_origins" in merged_aux
        ):
            # Legacy writers do not declare a source. Never attribute their
            # changed values to the original seed or a prior solver run.
            changed = [k for k, value in updates.items() if self.values[k] != value]
            if changed:
                from .parameter_provenance import ParameterOrigin, ParameterSource, get_locked_parameters

                records = dict(merged_aux.get("parameter_origins", {}))
                locked = get_locked_parameters(self)
                for k in changed:
                    records[k] = ParameterOrigin(
                        ParameterSource.UNKNOWN, provenance, self.revision + 1, k in locked
                    ).pack()
                merged_aux["parameter_origins"] = records

        return DesignState.create(
            merged_values,
            graph=graph,
            provenance=provenance,
            auxiliary_context=merged_aux,
            revision=self.revision + 1,
            parent_sha256=self.state_sha256,
            validate_ranges=validate_ranges,
        )

    def diff(self, other: "DesignState") -> Dict[str, Tuple[Any, Any]]:
        """Return `{param_name: (self_val, other_val)}` for every parameter that differs."""
        changes: Dict[str, Tuple[Any, Any]] = {}
        for k in sorted(self.values.keys()):
            v1 = self.values[k]
            v2 = other.values.get(k)
            if v1 != v2:
                changes[k] = (v1, v2)
        return changes

    def bus_values(self, graph: MasterGraph) -> Dict[str, Any]:
        """Return a snapshot dict of the 32 Canonical Cross-Subsystem Bus variables."""
        return {k: self.values[k] for k in graph.canonical_bus_vars}

    def subsystem_values(
        self, graph: MasterGraph, subsystem_id: str, *, owned_only: bool = False
    ) -> Dict[str, Any]:
        specs = graph.parameters_for_subsystem(subsystem_id, owned_only=owned_only)
        return {s.name: self.values[s.name] for s in specs}

    def to_canonical_dict(self) -> Dict[str, Any]:
        return {
            "state_sha256": self.state_sha256,
            "revision": self.revision,
            "parent_sha256": self.parent_sha256,
            "provenance": self.provenance,
            "created_utc": self.created_utc,
            "values": {k: self.values[k] for k in sorted(self.values.keys())},
            "auxiliary_context": _deep_unfreeze(self.auxiliary_context),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_canonical_dict(), sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        graph: MasterGraph,
        validate_ranges: bool = True,
        require_sha256: bool = True,
    ) -> "DesignState":
        if not isinstance(data, Mapping) or not isinstance(data.get("values"), Mapping):
            raise DesignStateValidationError("Deserialized DesignState must contain a 'values' mapping")
        raw_rev = data.get("revision", 0)
        if isinstance(raw_rev, bool) or not isinstance(raw_rev, int) or raw_rev < 0:
            raise DesignStateValidationError(f"Invalid revision in serialized DesignState: {raw_rev!r}")
        expected_sha = data.get("state_sha256")
        if require_sha256 and (not isinstance(expected_sha, str) or not expected_sha):
            raise DesignStateValidationError(
                "Deserialized DesignState is missing mandatory 'state_sha256' integrity digest"
            )
        state = cls.create(
            data["values"],
            graph=graph,
            provenance=str(data.get("provenance", "deserialized")),
            auxiliary_context=data.get("auxiliary_context", {}),
            revision=raw_rev,
            parent_sha256=data.get("parent_sha256"),
            validate_ranges=validate_ranges,
            created_utc=data.get("created_utc"),
        )
        if expected_sha is not None and state.state_sha256 != expected_sha:
            raise DesignStateValidationError(
                f"Deserialized DesignState SHA-256 mismatch: expected {expected_sha}, got {state.state_sha256}"
            )
        return state
