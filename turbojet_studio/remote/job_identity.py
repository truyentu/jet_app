"""Immutable dispatch receipt. The export hash predates any HITL state updates."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class JobIdentity:
    job_id: str
    state_sha256: str
    physics_sha256: str
    geometry_sha256: str
    contract_sha256: str
    input_contract_sha256: str
    design_mode: str
