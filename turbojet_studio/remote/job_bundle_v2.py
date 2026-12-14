"""Blank-sheet export receipt and pre-import freshness check."""
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from ..cae.job import digest, encode
from ..catalogs import DEFAULT_CATALOG
from ..core.ast_gate_engine import compute_design_physics_sha256
from ..core.parameter_provenance import compute_input_contract_sha256
from .job_identity import JobIdentity
from .job_bundle_v1 import validate_human_engineer_id, JobBundleHITLRequiredError
from .contract_profiles import MissionContractProfile
from .result_manifest_v2 import write_archive
from .solver_input_exporter import analysis, export_inputs


@dataclass(frozen=True, slots=True)
class JobBundleExportResultV2:
    identity: JobIdentity
    contract_bytes: bytes
    rotor_config_sha256: str
    creep_available: bool
    output_zip_path: Path
    bundle_sha256: str
    size_bytes: int
    engineer_id: str

    @property
    def contract(self):
        if digest(self.contract_bytes) != self.identity.contract_sha256:
            raise ValueError("Corrupt dispatch contract")
        return json.loads(self.contract_bytes)

    def check_live(self, state, graph, mission):
        i = self.identity
        if (compute_design_physics_sha256(state, graph) != i.physics_sha256
                or compute_input_contract_sha256(state) != i.input_contract_sha256
                or digest(encode(MissionContractProfile(state, mission).to_dict())) != i.contract_sha256
                or analysis(state, graph).geometry_sha256 != i.geometry_sha256):
            raise ValueError("STALE job: physics, inputs, mission or geometry changed")


def export_job_bundle_v2(state, output_zip: Path, *, graph, mission, hitl_approved,
                         engineer_id, decision_note="", catalog_repository=DEFAULT_CATALOG):
    if hitl_approved is not True:
        raise JobBundleHITLRequiredError("V2 requires HITL #2")
    actor = validate_human_engineer_id(engineer_id)
    contract = MissionContractProfile(state, mission).to_dict()
    raw = encode(contract)
    assembly = analysis(state, graph)
    identity = JobIdentity(uuid4().hex, state.state_sha256, assembly.physics_sha256,
                           assembly.geometry_sha256, digest(raw), compute_input_contract_sha256(state),
                           assembly.design_mode.value)
    with TemporaryDirectory() as temp:
        files = export_inputs(state, mission, assembly, contract, Path(temp), catalog_repository)
    rotor = digest(files["inputs/rotor_config.json"])
    record = json.loads(files["inputs/materials.json"])["turbine_rotor_blisk"]["record"] or {}
    creep = bool(record.get("creep_data_verified") and record.get("creep"))
    path = Path(output_zip).resolve()
    write_archive(path, identity, files, kind="inputs", engineer_id=actor,
                  decision_note=decision_note, rotor_config_sha256=rotor)
    return JobBundleExportResultV2(identity, raw, rotor, creep, path, digest(path.read_bytes()),
                                   path.stat().st_size, actor)
