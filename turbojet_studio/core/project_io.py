"""Portable UTF-8 project bundles. SHA-256 detects corruption, not signer identity."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple

from .audit_ledger import _assert_not_in_protected_tree
from .design_draft import DesignDraft, DesignMode
from .design_state import DesignState, _deep_freeze, _deep_unfreeze
from .master_graph_loader import MasterGraph
from .mission_spec import MissionSpec
from .parameter_provenance import get_parameter_origin

FORMAT_VERSION = 1


class ProjectIntegrityError(ValueError):
    pass


def _digest(payload: dict) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _unique_object(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ProjectIntegrityError("Duplicate JSON keys in project")
    return obj


@dataclass(frozen=True, slots=True)
class ProjectBundle:
    project_name: str
    design_mode: DesignMode
    mission_spec: Optional[MissionSpec] = None
    draft: Optional[DesignDraft] = None
    current_state: Optional[DesignState] = None
    audit_events: Tuple[Mapping[str, Any], ...] = ()
    format_version: int = FORMAT_VERSION
    bundle_sha256: str = ""

    def __post_init__(self) -> None:
        if self.format_version != FORMAT_VERSION or not self.project_name.strip():
            raise ValueError("Invalid project name or format_version")
        if self.draft is None and self.current_state is None:
            raise ValueError("Project requires a draft or a current_state")
        object.__setattr__(self, "design_mode", DesignMode(self.design_mode))
        events = tuple(_deep_freeze(e.to_dict() if hasattr(e, "to_dict") else dict(e))
                       for e in self.audit_events)
        object.__setattr__(self, "audit_events", events)
        if self.draft and (self.draft.mode != self.design_mode or self.draft.mission != self.mission_spec):
            raise ValueError("Inconsistent draft metadata")
        if self.current_state:
            aux = self.current_state.auxiliary_context
            if DesignMode(aux.get("design_mode", "legacy_je180")) != self.design_mode:
                raise ValueError("Inconsistent state design_mode")
            if aux.get("mission_spec") and MissionSpec.from_dict(aux["mission_spec"]) != self.mission_spec:
                raise ValueError("Inconsistent state mission_spec")
        digest = _digest(self._payload())
        if self.bundle_sha256 and self.bundle_sha256 != digest:
            raise ProjectIntegrityError("Project bundle_sha256 SHA-256 mismatch")
        object.__setattr__(self, "bundle_sha256", digest)

    def _payload(self) -> dict:
        return dict(format_version=self.format_version, project_name=self.project_name,
                    design_mode=self.design_mode.value,
                    mission_spec=self.mission_spec.to_dict() if self.mission_spec else None,
                    draft=self.draft.to_dict() if self.draft else None,
                    current_state=self.current_state.to_canonical_dict() if self.current_state else None,
                    audit_events=_deep_unfreeze(self.audit_events))

    def to_dict(self) -> dict:
        return dict(self._payload(), bundle_sha256=self.bundle_sha256)


def save_project(path: Path, bundle: Optional[ProjectBundle] = None, *,
                 project_name: Optional[str] = None, design_mode: Optional[DesignMode] = None,
                 mission_spec: Optional[MissionSpec] = None, draft: Optional[DesignDraft] = None,
                 current_state: Optional[DesignState] = None, audit_events=()) -> ProjectBundle:
    path = Path(path)
    _assert_not_in_protected_tree(path, None)
    if bundle is None:
        aux = current_state.auxiliary_context if current_state else {}
        if mission_spec is None:
            if draft:
                mission_spec = draft.mission
            elif aux.get("mission_spec"):
                mission_spec = MissionSpec.from_dict(aux["mission_spec"])
        mode = design_mode or (draft.mode if draft else aux.get("design_mode", DesignMode.LEGACY_JE180))
        name = project_name or (mission_spec.project_name if mission_spec else "JE-180")
        bundle = ProjectBundle(name, mode, mission_spec, draft, current_state, audit_events)
    data = json.dumps(bundle.to_dict(), ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
    path.write_text(data, encoding="utf-8")
    return bundle


def _read_state(data: dict, graph: MasterGraph) -> DesignState:
    # Canonical JSON stringifies the numeric CP2 cache keys. Restore their
    # original type so even equality of immutable auxiliary contexts survives.
    aux = data.get("auxiliary_context", {})
    cache = aux.get("cp2_degraded_thrust_by_eta")
    if cache:
        aux["cp2_degraded_thrust_by_eta"] = {float(k): v for k, v in cache.items()}
    try:
        # Derived / failed remote measurements can legitimately exceed ranges.
        state = DesignState.from_dict(data, graph=graph, validate_ranges=False)
        for key in aux.get("parameter_origins", {}):
            origin = get_parameter_origin(state, key)
            if type(origin.locked) is not bool or not 0 <= origin.revision <= state.revision:
                raise ValueError("Invalid parameter origin")
        return state
    except ValueError as exc:
        raise ProjectIntegrityError(f"Invalid state_sha256 or DesignState: {exc}") from exc


def load_project(path: Path, *, graph: MasterGraph) -> ProjectBundle:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(data, dict):
            raise ProjectIntegrityError("Expected a project JSON object")
        if "values" in data and not {"format_version", "bundle_sha256", "current_state"}.intersection(data):
            state = _read_state(data, graph)
            aux = state.auxiliary_context
            mission = MissionSpec.from_dict(aux["mission_spec"]) if aux.get("mission_spec") else None
            return ProjectBundle(mission.project_name if mission else "JE-180",
                                 aux.get("design_mode", DesignMode.LEGACY_JE180), mission, current_state=state)
        expected = data.pop("bundle_sha256", None)
        if not expected or expected != _digest(data):
            raise ProjectIntegrityError("Project bundle_sha256 SHA-256 mismatch")
        if data["format_version"] != FORMAT_VERSION:
            raise ProjectIntegrityError("Unsupported project format_version")
        return ProjectBundle(
            data["project_name"], DesignMode(data["design_mode"]),
            MissionSpec.from_dict(data["mission_spec"]) if data["mission_spec"] else None,
            DesignDraft.from_dict(data["draft"], graph=graph) if data["draft"] else None,
            _read_state(data["current_state"], graph) if data["current_state"] is not None else None,
            tuple(data["audit_events"]), bundle_sha256=expected,
        )
    except ProjectIntegrityError:
        raise
    except (TypeError, AttributeError, KeyError, IndexError, ValueError, OverflowError) as exc:
        raise ProjectIntegrityError("Invalid project JSON or integrity metadata") from exc
