"""One gate policy for the wizard and both export modes. Rebuild before release."""
import csv
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import re

from ..catalogs import DEFAULT_CATALOG
from ..core.ast_gate_engine import ASTGateEngine, compute_design_physics_sha256
from ..core.audit_ledger import _assert_not_in_protected_tree, AuditLedger
from ..core.design_state import _deep_unfreeze
from ..core.mission_spec import MissionSpec
from ..core.parameter_provenance import compute_input_contract_sha256
from ..core.verification_status import evaluate_verification_status
from ..remote.contract_auditor import REMOTE_3D_GATE_IDS
from ..remote.job_bundle_v1 import validate_human_engineer_id
from ..workflow.project_workspace import check_ledger
from .hot_cold_geometry import build_geometry_chain
from .inspection_plan import inspection_plan
from .tolerance_stackup import evaluate_stackup
from .bom_generator import generate_bom

DRAFT = "DRAFT_NOT_FOR_MANUFACTURING"
RELEASED = "RELEASED_FOR_MANUFACTURING"


class ReleaseBlockedError(ValueError):
    def __init__(self, blockers):
        self.blockers = tuple(dict.fromkeys(blockers))
        super().__init__("\n".join(self.blockers))


def _hash(path):
    return sha256(path.read_bytes()).hexdigest()


def _write(path,data):
    with path.open("x",encoding="utf-8") as out:
        json.dump(data,out,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)


@dataclass(frozen=True)
class ReleasePackage:
    root: Path
    status: str
    manifest_sha256: str

    def verify(self):
        path = self.root/"release_manifest.json"
        if not path.is_file() or _hash(path)!=self.manifest_sha256:
            return False
        doc = json.loads(path.read_bytes())
        files = {p.relative_to(self.root).as_posix():_hash(p) for p in self.root.rglob("*")
                 if p.is_file() and p!=path and not p.is_symlink()}
        return doc["status"]==self.status and files==doc["files"]


def record_build_review(state,ledger,*,engineer_id,build):
    """Record a human review of extracted slicer data, never infer it from CAD."""
    check_ledger(ledger)
    actor = validate_human_engineer_id(engineer_id)
    if not re.fullmatch("[a-f0-9]{64}",build.get("build_file_sha256","")):
        raise ValueError("Missing build_file_sha256")
    audit = state.auxiliary_context.get("remote_3d_contract_audit") or {}
    if not audit.get("audit_sha256") or not state["design_freeze_engineer_signed"]:
        raise ValueError("Design Freeze signature required before MRR build review")
    from .inspection_plan import BUILD_KEYS
    data = dict(geometry_sha256=build["geometry_sha256"],build_file_sha256=build["build_file_sha256"],
                extracted_build_params={k:build["extracted_build_params"][k] for k in BUILD_KEYS},
                gcode_runtime_write_locked=build["gcode_runtime_write_locked"],
                cae_audit_sha256=audit["audit_sha256"],revision=state.revision)
    return ledger.record("MRR_BUILD_REVIEW",data,actor="engineer:"+actor,state_sha256=state.state_sha256)


def evidence_checks(s, graph, summary, ledger):
    reasons = list(summary.blocking_reasons)
    if not summary.manufacturing_ready:
        reasons.append("manufacturing_ready")
    if not summary.design_freeze_ready:
        reasons.append("design_freeze_ready")
    audit = s.auxiliary_context.get("remote_3d_contract_audit") or {}
    identity = audit.get("job_identity") or {}
    if audit.get("evidence_kind")!="job_v2" or not identity:
        reasons.append("JobIdentity V2")
    elif (identity.get("physics_sha256")!=compute_design_physics_sha256(s,graph)
          or identity.get("input_contract_sha256")!=compute_input_contract_sha256(s)):
        reasons.append("STALE JobIdentity V2")
    if identity:
        from ..cae.job import digest, encode
        artifacts = [_deep_unfreeze(audit.get("gates",{}).get(k)) for k in REMOTE_3D_GATE_IDS]
        if (not audit.get("manifest_body_sha256") or
            digest(encode([audit.get("manifest_body_sha256"),artifacts]))!=audit.get("audit_sha256")):
            reasons.append("CAE V2 audit SHA-256 mismatch")
    for name in REMOTE_3D_GATE_IDS:
        gate = audit.get("gates",{}).get(name,{})
        if gate.get("status")!="PASS" or not re.fullmatch("[a-f0-9]{64}",gate.get("artifact_sha256") or ""):
            reasons.append("CAE V2 "+name)
    for key in ("lmp_creep_data_verified","inherent_strain_cantilever_calibrated",
                "calculix_3d_inherent_strain_verified","qa_ngv_coldflow_bench_verified",
                "qa_open_combustor_lightoff_verified","qa_preprint_buildfile_audit_passed",
                "lpbf_gcode_runtime_write_locked","mrr_freeze_requested"):
        if not s[key]:
            reasons.append(key)
    refs, build = [], {}
    try:
        if ledger is None:
            raise ValueError("Missing ledger")
        check_ledger(ledger)
        for entry in ledger.entries:
            if entry.state_sha256!=s.state_sha256 or not entry.actor.startswith("engineer:"):
                continue
            if entry.payload.get("cae_audit_sha256")!=audit.get("audit_sha256"):
                continue
            if entry.event_type=="DESIGN_FREEZE_HITL_ACCEPTED" and entry.payload.get("signed") is True:
                refs.append(entry.entry_sha256)
            if entry.event_type=="MRR_BUILD_REVIEW" and entry.payload.get("revision")==s.revision and refs:
                build = _deep_unfreeze(entry.payload)
        if not refs:
            reasons.append("Current Design Freeze HITL signature in ledger")
        if not build:
            reasons.append("Current MRR build review in ledger")
    except (RuntimeError,ValueError,TypeError,KeyError,OSError,AttributeError):
        reasons.append("AuditLedger.verify_chain()")
    return reasons,refs,build


@dataclass
class Review:
    state_sha256: str
    chain: object
    bom: tuple
    gdt: dict
    inspections: dict
    blockers: tuple


def review_manufacturing(state, *, graph, ledger=None, catalog_repository=DEFAULT_CATALOG):
    report = ASTGateEngine(graph).evaluate_all(state)
    summary = evaluate_verification_status(state,report,graph)
    reasons,refs,build = evidence_checks(state,graph,summary,ledger)
    try:
        chain = build_geometry_chain(state,graph=graph,catalog_repository=catalog_repository)
        reasons.extend(chain.blockers)
        gdt = evaluate_stackup(state,chain.routes,chain.cold.geometry_sha256)
        reasons.extend("GD&T "+k for k,v in gdt["checks"].items() if not v)
        checks,blocks = inspection_plan(state,chain,build)
        reasons.extend(blocks)
        audit = state.auxiliary_context.get("remote_3d_contract_audit") or {}
        if audit.get("job_identity"):
            from ..remote.contract_profiles import MissionContractProfile
            from ..remote.solver_input_exporter import analysis
            from ..cae.job import digest, encode
            identity = audit["job_identity"]
            mission = MissionSpec.from_dict(state.auxiliary_context["mission_spec"])
            if (identity.get("geometry_sha256")!=analysis(state,graph).geometry_sha256 or
                identity.get("contract_sha256")!=digest(encode(MissionContractProfile(state,mission).to_dict()))):
                reasons.append("STALE CAE geometry / mission contract")
            if not summary.stale_3d and summary.verified_3d_gates_count==7:
                refs.append(audit["audit_sha256"])
        if build:
            refs.append(build["build_file_sha256"])
        bom = generate_bom(state,chain,catalog_repository=catalog_repository,approved_evidence=refs)
        reasons.extend("Missing catalog selection "+r.part_id for r in bom if r.make_buy=="BUY" and not r.catalog_code)
    except (ValueError,KeyError,TypeError,ArithmeticError) as exc:
        raise ReleaseBlockedError([*reasons,str(exc)]) from exc
    return Review(state.state_sha256,chain,bom,gdt,checks,tuple(dict.fromkeys(reasons)))


def _export(state,output_dir,*,graph,ledger,catalog_repository,status):
    from ..reports.dossier_exporter import export_engineering_mfg_dossier
    review = review_manufacturing(state,graph=graph,ledger=ledger,catalog_repository=catalog_repository)
    if status==RELEASED and review.blockers:
        raise ReleaseBlockedError(review.blockers)
    root = Path(output_dir).resolve()
    _assert_not_in_protected_tree(root,graph.repo_root)
    if root.exists() and any(root.iterdir()):
        raise ValueError("Choose an empty package folder")
    root.mkdir(parents=True,exist_ok=True)
    chain = review.chain
    for name,stage in (("cold",chain.cold),("manufacturing",chain.manufacturing)):
        make = {k:stage.assembly.parts[k] for k in chain.routes}
        paths = replace(stage.assembly,parts=make).export_binary_stls(root/name)
        if status==DRAFT:
            for path in paths.values():
                with path.open("r+b") as stream:
                    stream.write((DRAFT+" mm "+stage.geometry_sha256[:40]).encode("ascii").ljust(80))
    rows = [asdict(x) for x in review.bom]
    _write(root/"bom.json",rows)
    with (root/"bom.csv").open("x",encoding="utf-8-sig",newline="") as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    _write(root/"gdt_stackup_report.json",review.gdt)
    _write(root/"process_and_inspection_plan.json",dict(routes=chain.routes,inspection=review.inspections,
           operations={r.part_id:dict(process=r.process,treatment=r.heat_treatment,inspection=r.inspection,
                       drawing=r.drawing_ref) for r in review.bom},
           datum_scheme=state["gdt_datum_scheme_type"],balance_grade=state["iso1940_balance_grade"],
           ping_limit_pct=state["qa_ping_test_modal_freq_err_max_pct"],
           stock_mm=chain.manufacturing.machining_allowance_mm,distortion=chain.manufacturing.distortion))
    report = ASTGateEngine(graph).evaluate_all(state)
    _write(root/"evidence_traceability.json",dict(status=status,verification=evaluate_verification_status(
           state,report,graph).to_dict(),audit=_deep_unfreeze(state.auxiliary_context.get("remote_3d_contract_audit")),
           lineage=[dict(sha256=x.geometry_sha256,parent_geometry_sha256=x.parent_geometry_sha256,
                         revision=x.revision) for x in (chain.hot,chain.cold,chain.manufacturing)]))
    from PySide6.QtWidgets import QApplication
    export_engineering_mfg_dossier(state,report,graph,root/"engineering_dossier",
                                   include_blueprints=isinstance(QApplication.instance(),QApplication),
                                   draft_only=status==DRAFT)
    check_ledger(ledger)
    ledger.record("PACKAGE_EXPORT",dict(status=status,geometry_sha256=chain.manufacturing.geometry_sha256),
                  state_sha256=state.state_sha256)
    check_ledger(ledger)
    with (root/"audit_ledger.jsonl").open("x",encoding="utf-8") as out:
        for event in ledger.entries:
            out.write(json.dumps(event.to_dict(),ensure_ascii=False)+"\n")
    files = {p.relative_to(root).as_posix():_hash(p) for p in root.rglob("*") if p.is_file()}
    path = root/"release_manifest.json"
    _write(path,dict(status=status,revision=state.revision,state_sha256=state.state_sha256,
                     physics_sha256=chain.hot.physics_sha256,blockers=review.blockers,
                     ledger_head=ledger.head_sha256,files=files))
    package = ReleasePackage(root,status,_hash(path))
    if not package.verify():
        raise ValueError("Release SHA-256 mismatch")
    return package


def export_draft_package(state,output_dir,*,graph,ledger=None,catalog_repository=DEFAULT_CATALOG):
    return _export(state,output_dir,graph=graph,ledger=ledger if ledger is not None else AuditLedger(),
                   catalog_repository=catalog_repository,status=DRAFT)


def release_for_manufacturing(state,output_dir,*,graph,ledger=None,catalog_repository=DEFAULT_CATALOG):
    return _export(state,output_dir,graph=graph,ledger=ledger,catalog_repository=catalog_repository,status=RELEASED)
