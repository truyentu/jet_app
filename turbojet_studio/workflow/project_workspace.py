"""Versioned project folders with an append-only event log and linked snapshots."""
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
import json
from pathlib import Path
from ..core.audit_ledger import AuditLedger, AuditLedgerError, _assert_not_in_protected_tree
from ..core.project_io import load_project, save_project, ProjectBundle, ProjectIntegrityError

FOLDERS = ("revisions","geometry","analyses","evidence","manufacturing","reports","audit")


RECEIPTS = "analyses/v2_job_receipts.json"


def _serialize_jobs(jobs):
    rows = [dict(asdict(job), contract_bytes=job.contract_bytes.decode("utf-8"),
                 output_zip_path=str(job.output_zip_path)) for job in jobs.values()]
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def _load_jobs(root, snapshot, events):
    path = root / RECEIPTS
    expected = snapshot.payload.get("v2_receipts_sha256")
    if expected is None and not path.exists():
        return {}  # Pre-receipt workspace
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Unsafe receipt path")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError("SHA-256 mismatch")
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise ValueError("Expected a receipt list")
        if not rows:
            return {}
        from ..remote.job_bundle_v2 import JobBundleExportResultV2
        from ..remote.job_identity import JobIdentity
        exports = {e.payload["job_id"]: e for e in events if e.event_type == "REMOTE_JOB_BUNDLE_V2"}
        jobs = {}
        for row in rows:
            ident = JobIdentity(**row.pop("identity"))
            job = JobBundleExportResultV2(identity=ident, contract_bytes=row.pop("contract_bytes").encode(),
                                          output_zip_path=Path(row.pop("output_zip_path")), **row)
            event = exports[ident.job_id]
            if (ident.job_id in jobs or event.actor != job.engineer_id or
                    event.state_sha256 != ident.state_sha256 or
                    event.payload["bundle_sha256"] != job.bundle_sha256 or
                    event.payload["contract_sha256"] != ident.contract_sha256 or
                    not isinstance(job.contract, dict)):
                raise ValueError("Receipt does not match dispatch")
            jobs[ident.job_id] = job
        return jobs
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ProjectIntegrityError(f"Invalid V2 job receipts: {exc}") from exc


def check_ledger(ledger):
    if not ledger.verify_chain()[0] or not ledger.verify_chain(reload_from_disk=False)[0]:
        raise AuditLedgerError("Invalid audit chain")
    if ledger.path and AuditLedger(ledger.path).head_sha256 != ledger.head_sha256:
        raise AuditLedgerError("Audit log truncated or changed")


@dataclass
class ProjectWorkspace:
    root: Path
    bundle: ProjectBundle
    ledger: AuditLedger
    v2_jobs: dict = field(default_factory=dict)

    @classmethod
    def open(cls, root, *, graph):
        root = Path(root).resolve()
        bundle = load_project(root/"project.json",graph=graph)
        ledger = AuditLedger(root/"audit"/"audit_ledger.jsonl")
        check_ledger(ledger)
        snapshots = [e for e in ledger.entries if e.event_type=="WORKSPACE_SAVE"]
        if not snapshots or snapshots[-1].payload["bundle_sha256"] != bundle.bundle_sha256:
            raise ProjectIntegrityError("Project snapshot / ledger mismatch")
        if json.loads((root/"mission.json").read_bytes()) != bundle.to_dict()["mission_spec"]:
            raise ProjectIntegrityError("Mission mismatch")
        if bundle.to_dict()["audit_events"] != [e.to_dict() for e in ledger.entries[:snapshots[-1].seq]]:
            raise ProjectIntegrityError("Audit history mismatch")
        revision = root/"revisions"/(bundle.bundle_sha256+".json")
        if revision.read_bytes() != (root/"project.json").read_bytes():
            raise ProjectIntegrityError("Revision mismatch")
        jobs = _load_jobs(root, snapshots[-1], ledger.entries[:snapshots[-1].seq])
        return cls(root, bundle, ledger, jobs)

    @classmethod
    def save(cls, root, bundle, *, ledger=None, graph, v2_jobs=None):
        root = Path(root).resolve()
        paths = [root/x for x in (*FOLDERS,RECEIPTS,"project.json","mission.json","audit/audit_ledger.jsonl")]
        for path in paths:
            _assert_not_in_protected_tree(path,graph.repo_root)
            if not path.resolve().is_relative_to(root) or path.is_symlink():
                raise ValueError("Unsafe project path")
        if ledger is not None:
            check_ledger(ledger)
        existing = (root/"project.json").exists()
        if existing:
            previous = cls.open(root,graph=graph)
            if ledger is None or ledger.head_sha256 != previous.ledger.head_sha256:
                raise ProjectIntegrityError("Open the current project before saving changes")
        elif root.exists() and any(root.iterdir()):
            raise ProjectIntegrityError("Choose an empty project folder")
        if v2_jobs is None:
            v2_jobs = previous.v2_jobs if existing else {}
        receipts = _serialize_jobs(v2_jobs)
        for folder in FOLDERS:
            (root/folder).mkdir(parents=True,exist_ok=True)
        log = root/"audit"/"audit_ledger.jsonl"
        if not existing:
            events = [e.to_dict() for e in ledger.entries] if ledger is not None else bundle.to_dict()["audit_events"]
            with log.open("x",encoding="utf-8") as out:
                for event in events:
                    out.write(json.dumps(event,ensure_ascii=False)+"\n")
        disk = ledger if ledger is not None and ledger.path==log else AuditLedger(log)
        snapshot = replace(bundle,audit_events=disk.entries,bundle_sha256="")
        revision = root/"revisions"/(snapshot.bundle_sha256+".json")
        if revision.exists():
            raise ProjectIntegrityError("Revision already exists")
        save_project(revision,snapshot)
        (root/"mission.json").write_text(json.dumps(snapshot.to_dict()["mission_spec"],ensure_ascii=False),encoding="utf-8")
        save_project(root/"project.json",snapshot)
        (root / RECEIPTS).write_bytes(receipts)
        disk.record("WORKSPACE_SAVE", dict(bundle_sha256=snapshot.bundle_sha256,
                                           v2_receipts_sha256=sha256(receipts).hexdigest()),
                    state_sha256=snapshot.current_state.state_sha256 if snapshot.current_state else None)
        check_ledger(disk)
        return cls(root, snapshot, disk, dict(v2_jobs))
