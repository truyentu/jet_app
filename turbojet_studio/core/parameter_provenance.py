"""Per-parameter lineage, separate from the digest of physical values."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import FrozenSet, Optional

from .design_state import DesignState, _canonicalize_for_digest, _deep_unfreeze


class ParameterSource(str, Enum):
    GOLDEN = "golden"
    USER = "user"
    MISSION = "mission"
    PRESET = "preset"
    AUTO_SIZING = "auto_sizing"
    MDO = "mdo"
    MDA = "mda"
    CATALOG = "catalog"
    REMOTE_CAE = "remote_cae"
    EXPERIMENT = "experiment"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ParameterOrigin:
    source: ParameterSource
    writer: str
    revision: int
    locked: bool = False
    model_id: Optional[str] = None
    evidence_ref: Optional[str] = None

    def pack(self) -> tuple:
        """Omit optional metadata for the common solver and geometry records."""
        record = (self.source.value, self.writer, self.revision, self.locked)
        if self.model_id is None and self.evidence_ref is None:
            return record
        return record + (self.model_id, self.evidence_ref)


def get_parameter_origin(state: DesignState, param_name: str) -> ParameterOrigin:
    if param_name not in state:
        raise KeyError(param_name)
    aux = state.auxiliary_context
    record = aux.get("parameter_origins", {}).get(param_name)
    if record is not None:
        return ParameterOrigin(ParameterSource(record[0]), *record[1:])
    seed = aux.get("parameter_seed")
    if seed or (state.revision == 0 and "golden" in state.provenance.lower()):
        return ParameterOrigin(ParameterSource.GOLDEN, seed or state.provenance, 0)
    return ParameterOrigin(ParameterSource.UNKNOWN, state.provenance, state.revision)


def get_locked_parameters(state: DesignState) -> FrozenSet[str]:
    records = state.auxiliary_context.get("parameter_origins", {})
    return frozenset(name for name, record in records.items() if record[3])


def compute_input_contract_sha256(state: DesignState) -> str:
    """Hash input values, ownership and locks, independent of solver revisions."""
    contract = {}
    aux = state.auxiliary_context
    if aux.get("component_maps"):
        maps = json.dumps(_deep_unfreeze(aux["component_maps"]), sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
        contract["component_maps_sha256"] = hashlib.sha256(maps.encode()).hexdigest()
    if aux.get("calibration_identity"):
        contract["calibration_identity"] = _deep_unfreeze(aux["calibration_identity"])
    if state.auxiliary_context.get("design_mode") == "blank_sheet":
        contract["catalog_sha256"] = state.auxiliary_context.get("catalog_sha256")
    for name in state.auxiliary_context.get("parameter_origins", {}):
        origin = get_parameter_origin(state, name)
        if origin.locked or origin.source in (ParameterSource.USER, ParameterSource.MISSION):
            contract[name] = (_canonicalize_for_digest(state[name]), origin.source.value, origin.locked)
    payload = json.dumps(contract, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
