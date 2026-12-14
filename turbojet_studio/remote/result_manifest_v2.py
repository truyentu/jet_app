"""Manifest binds every returned report to a dispatch, including partial returns."""
from dataclasses import asdict
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from ..cae.job import digest, encode
from ..core.audit_ledger import _assert_not_in_protected_tree


import json

REPORT_PATHS = ("cad/step/brep.json", "cfd/compressor.json", "cfd/combustor.json",
                "cfd/turbine.json", "fea/structural_signoff.json",
                "fea/rotor_campbell_ross.json", "cfd/inlet_nozzle_report.json")


def strict_object(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    encode(obj)
    if not isinstance(obj, dict):
        raise ValueError("Report must be an object")
    return obj


def validate_results(raw, artifacts, jobs):
    manifest = strict_object(raw)
    identity = manifest["identity"]
    receipt = jobs[identity["job_id"]]
    if (manifest["kind"] != "results" or identity != asdict(receipt.identity)
            or manifest["state_sha256"] != receipt.identity.state_sha256
            or manifest["export_state_sha256"] != receipt.identity.state_sha256):
        raise ValueError("Unknown or mismatched JobIdentity")
    for name, data in artifacts.items():
        if (name not in REPORT_PATHS or manifest["files"][name]["size_bytes"] != len(data)
                or strict_object(data)["identity"] != identity):
            raise ValueError("Unexpected artifact or mixed job: " + name)
    return receipt.identity.job_id


def write_archive(output: Path, identity, files, *, kind, **metadata):
    output = Path(output).resolve()
    _assert_not_in_protected_tree(output, None)
    manifest = dict(schema_version="2.0.0", kind=kind, identity=asdict(identity),
                    state_sha256=identity.state_sha256, export_state_sha256=identity.state_sha256,
                    files={k: dict(sha256=digest(v), size_bytes=len(v)) for k,v in files.items()},
                    **metadata)
    manifest["manifest_body_sha256"] = digest(encode(manifest))
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", ZIP_DEFLATED, compresslevel=2) as z:
        z.writestr("manifest.json", encode(manifest))
        for key, raw in files.items():
            z.writestr(key, raw)
    return manifest


def pack_results_bundle_v2(output_zip, identity, reports):
    """Reports must already carry their own identity. Never relabel them."""
    return write_archive(output_zip, identity, {k: encode(v) for k,v in reports.items()},
                         kind="results")
