"""Portable worker I/O. Never resolve inputs relative to cwd or the Studio repository."""
import json
import math
from hashlib import sha256
from pathlib import Path


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(raw):
    return sha256(raw).hexdigest()


def number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError("Expected a finite scalar")
    return x


def local(job_root: Path, name):
    root = Path(job_root).resolve(strict=True)
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Path escapes job_root")
    return path


def read_job(job_root: Path):
    manifest = json.loads(local(job_root, "manifest.json").read_bytes())
    body = manifest.pop("manifest_body_sha256")
    if (manifest["schema_version"] != "2.0.0" or manifest["kind"] != "inputs"
            or digest(encode(manifest)) != body):
        raise ValueError("Invalid job manifest")
    identity = manifest["identity"]
    inputs = {}
    for name, meta in manifest["files"].items():
        raw = local(job_root, name).read_bytes()
        if digest(raw) != meta["sha256"] or len(raw) != meta["size_bytes"]:
            raise ValueError("Job file integrity failure: " + name)
        if name.startswith("inputs/"):
            inputs[Path(name).stem] = json.loads(raw)
    g = inputs["geometry_manifest"]
    if (g["fidelity"] != "analysis" or g["geometry_sha256"] != identity["geometry_sha256"]
            or inputs["design_state"]["state_sha256"] != identity["state_sha256"]
            or digest(encode(inputs["solver_contracts"])) != identity["contract_sha256"]
            or digest(encode(inputs["rotor_config"])) != manifest["rotor_config_sha256"]):
        raise ValueError("Job identity mismatch")
    return dict(inputs, identity=identity, rotor_config_sha256=manifest["rotor_config_sha256"])
