"""Hybrid Remote Compute Job Bundle v1.0 Packager, Template-Drift Auditor & SHA-256 Verifier.

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md` (EQ-08-17, GATE-08-10, GATE-08-04):
  - Packages a portable `< 1 MiB` (`job_bundle_size_max_pct_limit <= 100.0%`) `.zip` archive
    structurally compatible with read-only `cloud/package_cloud_bundle.py` for heavy 3D Linux
    solvers (`CadQuery STEP`, `CalculiX`, `ROSS`, `SU2`, `OpenFOAM`) on Google Colab, Cloud
    Ubuntu VM, WSL2, or Slurm HPC.
  - Excludes `papers/`, `debug_output/`, `__pycache__/`, `.pyc`, heavy meshes (`.stl`, `.obj`,
    `.msh`, `.frd`), and any existing `.zip` archives so the bundle stays lightweight (`~265 KiB`).
  - Deterministically audits all SU2 / OpenFOAM / CalculiX templates against the immutable
    `DesignState`, enforcing `job_bundle_template_drift_max_pct <= 0.1%` and the immutable
    hot-rotor `IN718` prohibition lock (`in718_rotor_allowed == False`, `#064` p.27).
  - Enforces mandatory Human-in-the-Loop (HITL #2) dispatch approval
    (`remote_dispatch_hitl_approved == True`) by a verified human `engineer_id` (blocking AI/LLM
    self-dispatch per `#060` p.3 & GATE-08-07).
  - Embeds a cryptographically hashed `manifest.json` (`schema_version == "1.0"`) containing
    per-file `SHA-256` & `size_bytes`, `manifest_body_sha256`, `state_sha256`, template-drift
    audit record, HITL sign-off metadata, and full disclosure of all 20 `DATA_GAP_P0` items.
  - Strictly read-only on `JE-180`, `papers/`, and `docs/software_specs/`: refuses to write any
    output ZIP into protected directories.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import math
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from turbojet_studio.core.ast_gate_engine import compute_design_physics_sha256
from turbojet_studio.core.audit_ledger import (
    AuditLedger,
    AuditLedgerError,
    _assert_not_in_protected_tree,
)
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph, default_repo_root
from turbojet_studio.llm.hitl_diff_guard import _FORBIDDEN_HUMAN_ACTOR_TOKENS

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

JOB_BUNDLE_SCHEMA_VERSION: str = "1.0"
BUNDLE_SIZE_LIMIT_BYTES: int = 1_048_576  # 1 MiB (1024 KiB) reference for job_bundle_size_max_pct_limit
MAX_TEMPLATE_DRIFT_PCT: float = 0.1

REMOTE_SOLVER_STACK: Tuple[str, ...] = (
    "CadQuery STEP",
    "CalculiX",
    "ROSS",
    "SU2",
    "OpenFOAM",
)

REMOTE_WORKER_TARGETS: Tuple[str, ...] = (
    "google_colab_or_ubuntu_vm",
    "wsl2_ubuntu_local",
    "on_prem_hpc_slurm",
)

EXPECTED_3D_GATES: Tuple[str, ...] = (
    "G3_1_step_brep_check",
    "G4_1_compressor_3d_cfd",
    "G4_2_combustor_3d_reacting_cfd",
    "G4_3_turbine_3d_cfd_cht",
    "G4_4_3d_fea_campbell_creep",
    "G4_5_ross_timoshenko",
    "G5_1_inlet_nozzle_3d_cfd",
)

# 1:1 structural compatibility with read-only `cloud/package_cloud_bundle.py`
CLOUD_INCLUDE_DIRS: Tuple[str, ...] = (
    "configs",
    "cycle",
    "aero1d",
    "mech",
    "dfam",
    "cad/parablade",
    "cad/cadquery",
    "fea",
    "cfd",
    "control",
    "mfg",
    "scripts",
    "cloud",
)

CLOUD_EXTRA_LIGHTWEIGHT_FILES: Tuple[str, ...] = (
    "cad/assembly_3d_report.json",
    "cad/blades_3d_report.json",
    "cad/consolidated_bom.csv",
)

CLOUD_SKIP_SUBSTRINGS: Tuple[str, ...] = (
    "__pycache__",
    ".pyc",
    ".pyo",
    ".zip",
    ".stl",
    ".obj",
    ".frd",
    ".cvg",
    ".sta",
    ".12d",
    ".msh",
    "je180_cloud_bundle",
    "je180_cloud_results",
)

CLOUD_RESULT_GLOBS: Tuple[str, ...] = (
    "cad/step/*.step",
    "cad/step/*.stp",
    "cad/step/step_brep_check.json",
    "fea/rotor_campbell_ross.json",
    "fea/structural_signoff.json",
    "fea/inherent_strain_report.json",
    "fea/campbell_3d_calculix.csv",
    "cfd/compressor_map.csv",
    "cfd/compressor_exit_profile.csv",
    "cfd/combustor_report.json",
    "cfd/turbine_inlet_hotstreak.csv",
    "cfd/turbine_map.csv",
    "cfd/turbine_cht_report.json",
    "cfd/inlet_nozzle_report.json",
    "cfd/nozzle_map.csv",
    "cfd/solver_contract_status.json",
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_IN718_MATERIAL_RE = re.compile(r"\*MATERIAL,[^\r\n]*\bNAME\s*=\s*[^\r\n]*718", re.IGNORECASE)
_IN718_SOLID_REF_RE = re.compile(r"\*SOLID\s+SECTION[^\r\n]*\bMATERIAL\s*=\s*[^\r\n]*718", re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_RESERVED_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is prohibited")


def _is_symlink_or_reparse_point(path: Path) -> bool:
    """Return True if path is a POSIX symlink OR a Windows NTFS junction / reparse point."""
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attrs & reparse_flag)


def _is_zip_symlink_or_special_mode(info: zipfile.ZipInfo) -> bool:
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode == 0:
        return False
    ftype = stat.S_IFMT(unix_mode)
    if ftype == 0:
        return False
    return bool(
        stat.S_ISLNK(unix_mode)
        or ftype in (stat.S_IFIFO, stat.S_IFBLK, stat.S_IFCHR, stat.S_IFSOCK)
    )


def _strip_comment_lines(text: str, prefix: str) -> str:
    """Strip full-line comments starting with `prefix` (e.g. '%' for SU2, '**' for CalculiX)."""
    out: List[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith(prefix):
            continue
        out.append(line)
    return "\n".join(out)


def _sub_first_active_line(text: str, comment_prefix: str, pattern: str, repl: str) -> str:
    """Replace the first match on a non-comment line while preserving all line endings and comments."""
    lines = text.splitlines(keepends=True)
    rx = re.compile(pattern)
    for i, line in enumerate(lines):
        if line.lstrip().startswith(comment_prefix):
            continue
        new_line, n = rx.subn(repl, line, count=1)
        if n > 0:
            lines[i] = new_line
            break
    return "".join(lines)


def _sha256_file_stream(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


class JobBundleError(RuntimeError):
    """Base exception for Hybrid Remote Job Bundle v1.0 export/verification failures."""


class JobBundleHITLRequiredError(JobBundleError):
    """Raised when HITL remote dispatch approval is missing or attempted by a non-human/AI actor."""


class JobBundleTemplateDriftError(JobBundleError):
    """Raised when solver templates drift > 0.1% from DesignState or breach safety locks."""


class JobBundleSizeLimitError(JobBundleError):
    """Raised when the compressed Job Bundle archive exceeds the 1 MiB lightweight budget."""


class JobBundleIntegrityError(JobBundleError):
    """Raised when a Job Bundle manifest or file SHA-256 verification fails."""


def validate_human_engineer_id(engineer_id: str, *, context: str = "HITL approval") -> str:
    """Validate that a HITL actor ID belongs to an explicit human engineer (zero AI/LLM self-approval)."""
    if not isinstance(engineer_id, str) or not engineer_id.strip():
        raise JobBundleHITLRequiredError(f"{context} requires a non-empty human engineer_id")
    cleaned = engineer_id.strip()
    if len(cleaned) < 2 or len(cleaned) > 128:
        raise JobBundleHITLRequiredError(f"{context} engineer_id length must be 2..128 chars: {cleaned!r}")
    low = cleaned.lower()
    parts = [tok for tok in _TOKEN_SPLIT_RE.split(low) if tok]
    for bad in _FORBIDDEN_HUMAN_ACTOR_TOKENS:
        if low == bad or bad in parts:
            raise JobBundleHITLRequiredError(
                f"GATE-08-07 / #060 violation: non-human/AI actor {cleaned!r} is prohibited from {context}"
            )
    return cleaned


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json_bytes(obj: Mapping[str, Any]) -> bytes:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_manifest_body_sha256(manifest: Mapping[str, Any]) -> str:
    """Compute deterministic SHA-256 over the manifest payload excluding `manifest_body_sha256`."""
    body = {k: v for k, v in manifest.items() if k != "manifest_body_sha256"}
    return _sha256_bytes(_canonical_json_bytes(body))


def _rel_drift_pct(actual: float, reference: float) -> float:
    denom = max(abs(float(reference)), 1e-12)
    return 100.0 * abs(float(actual) - float(reference)) / denom


def _extract_float(text: str, pattern: str) -> Optional[float]:
    m = re.search(pattern, text)
    if not m:
        return None
    try:
        val = float(m.group(1))
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _read_template_text(
    template_root: Path,
    rel_path: str,
    overrides: Optional[Mapping[str, bytes]] = None,
) -> Optional[str]:
    if overrides is not None and rel_path in overrides:
        return overrides[rel_path].decode("utf-8", errors="replace")
    p = template_root / rel_path
    if not p.is_file():
        return None
    return p.read_text(encoding="utf-8", errors="replace")


@dataclass(frozen=True, slots=True)
class TemplateCheckItem:
    template_id: str
    rel_path: str
    status: str  # "TEMPLATE_READY" | "TEMPLATE_DRIFT" | "TEMPLATE_VIOLATION" | "MISSING"
    max_drift_pct: float
    metrics_checked: Mapping[str, float]
    violations: Tuple[str, ...]
    in718_prohibition_verified: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "template_id": self.template_id,
            "rel_path": self.rel_path,
            "status": self.status,
            "max_drift_pct": round(self.max_drift_pct, 6),
            "metrics_checked": {k: round(float(v), 6) for k, v in self.metrics_checked.items()},
            "violations": list(self.violations),
            "in718_prohibition_verified": self.in718_prohibition_verified,
        }


@dataclass(frozen=True, slots=True)
class TemplateDriftAudit:
    max_drift_pct: float
    threshold_pct: float
    passed: bool
    in718_prohibition_verified: bool
    checks: Tuple[TemplateCheckItem, ...]
    violations: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_drift_pct": round(self.max_drift_pct, 6),
            "threshold_pct": self.threshold_pct,
            "passed": self.passed,
            "in718_prohibition_verified": self.in718_prohibition_verified,
            "checks": [c.to_dict() for c in self.checks],
            "violations": list(self.violations),
        }


@dataclass(frozen=True, slots=True)
class JobBundleExportResult:
    output_zip_path: Path
    bundle_sha256: str
    manifest_body_sha256: str
    size_bytes: int
    size_pct_of_limit: float
    file_count: int
    state_sha256: str
    remote_worker_target: str
    engineer_id: str
    template_audit: TemplateDriftAudit
    manifest: Mapping[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "output_zip_path": str(self.output_zip_path),
            "bundle_sha256": self.bundle_sha256,
            "manifest_body_sha256": self.manifest_body_sha256,
            "size_bytes": self.size_bytes,
            "size_pct_of_limit": round(self.size_pct_of_limit, 4),
            "file_count": self.file_count,
            "state_sha256": self.state_sha256,
            "remote_worker_target": self.remote_worker_target,
            "engineer_id": self.engineer_id,
            "template_audit": self.template_audit.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class JobBundleVerificationResult:
    zip_path: Path
    valid: bool
    schema_version: str
    bundle_type: str
    bundle_sha256: str
    manifest_body_sha256: str
    size_bytes: int
    size_pct_of_limit: float
    file_count: int
    verified_files: Tuple[str, ...]
    state_sha256: Optional[str]
    errors: Tuple[str, ...]


def audit_template_drift(
    state: DesignState,
    template_root: Path,
    *,
    max_drift_pct: float = MAX_TEMPLATE_DRIFT_PCT,
    overrides: Optional[Mapping[str, bytes]] = None,
) -> TemplateDriftAudit:
    """Deterministically audit all 3D solver templates against immutable DesignState (EQ-08-17)."""
    if not math.isfinite(max_drift_pct) or max_drift_pct <= 0.0 or max_drift_pct > MAX_TEMPLATE_DRIFT_PCT:
        raise ValueError(
            f"max_drift_pct must lie in (0, {MAX_TEMPLATE_DRIFT_PCT}], got {max_drift_pct!r}"
        )

    root = Path(template_root).resolve()
    omega_ref = float(state["N_des_rpm"]) * 2.0 * math.pi / 60.0
    pt2_ref = float(state["Pt2_Pa"])
    tt2_ref = float(state["Tt2_K"])
    pt3_ref = float(state["Pt3_Pa"])
    tt3_ref = float(state["Tt3_K"])
    pt4_ref = float(state["Pt4_Pa"])
    tt4_ref = float(state["Tt4_K"])
    pt5_ref = float(state["Pt5_Pa"])
    tt5_ref = float(state["Tt5_K"])
    p0_ref = float(state["P0_Pa"])
    centrif_100_ref = omega_ref ** 2
    centrif_107_ref = (1.07 * omega_ref) ** 2

    checks: List[TemplateCheckItem] = []
    all_violations: List[str] = []
    in718_ok_global = (
        state["in718_rotor_allowed"] is False
        and str(state["turbine_rotor_material"]) != "IN718_PROHIBITED_HOT_ROTOR"
    )
    if not in718_ok_global:
        all_violations.append(
            "GATE-08-04 violation: DesignState breaches immutable IN718 hot-rotor prohibition"
        )

    def _check_bc(
        name: str,
        actual: Any,
        ref: float,
        metrics: Dict[str, float],
        viols: List[str],
    ) -> None:
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            viols.append(f"Missing or non-numeric BC '{name}' (got {actual!r})")
            metrics[name] = 100.0
            return
        act_f = float(actual)
        if not math.isfinite(act_f):
            viols.append(f"Non-finite BC '{name}' (got {actual!r})")
            metrics[name] = 100.0
            return
        d_pct = _rel_drift_pct(act_f, ref)
        metrics[name] = d_pct
        if d_pct > max_drift_pct:
            viols.append(
                f"BC '{name}' drift {d_pct:.4f}% exceeds {max_drift_pct:.2f}% "
                f"(template={act_f:.6g}, state={ref:.6g})"
            )

    # 1. SU2 Step 4.1 Compressor RANS/URANS
    rel_su2_c = "cfd/su2/compressor_rans.cfg"
    txt = _read_template_text(root, rel_su2_c, overrides)
    if txt is None:
        viols = [f"Missing required template: {rel_su2_c}"]
        checks.append(TemplateCheckItem("SU2_Step4_1_Compressor", rel_su2_c, "MISSING", 100.0, {}, tuple(viols)))
        all_violations.extend(viols)
    else:
        active_txt = _strip_comment_lines(txt, "%")
        metrics: Dict[str, float] = {}
        viols = []
        _check_bc("omega_rad_s", _extract_float(active_txt, r"ROTATION_RATE\s*=\s*0\.0\s+0\.0\s+([0-9eE.+\-]+)"), omega_ref, metrics, viols)
        _check_bc("Pt2_Pa", _extract_float(active_txt, r"TOTAL_CONDITIONS_PT,\s*([0-9eE.+\-]+)"), pt2_ref, metrics, viols)
        _check_bc("Tt2_K", _extract_float(active_txt, r"TOTAL_CONDITIONS_PT,\s*[0-9eE.+\-]+,\s*([0-9eE.+\-]+)"), tt2_ref, metrics, viols)
        for req_tok in ("KIND_TURB_MODEL= SST", "MASSFLOW"):
            if req_tok not in active_txt:
                viols.append(f"Missing required active SU2 compressor directive '{req_tok}'")
        if "DUAL_TIME_STEPPING" not in txt:
            viols.append("Missing required SU2 compressor token 'DUAL_TIME_STEPPING'")
        md = max(metrics.values(), default=0.0)
        st = "TEMPLATE_READY" if not viols else ("TEMPLATE_DRIFT" if md > max_drift_pct else "TEMPLATE_VIOLATION")
        checks.append(TemplateCheckItem("SU2_Step4_1_Compressor", rel_su2_c, st, md, MappingProxyType(metrics), tuple(viols)))
        all_violations.extend(viols)

    # 2. SU2 Step 4.3 Turbine RANS
    rel_su2_t = "cfd/su2/turbine_rans.cfg"
    txt = _read_template_text(root, rel_su2_t, overrides)
    if txt is None:
        viols = [f"Missing required template: {rel_su2_t}"]
        checks.append(TemplateCheckItem("SU2_Step4_3_Turbine", rel_su2_t, "MISSING", 100.0, {}, tuple(viols)))
        all_violations.extend(viols)
    else:
        active_txt = _strip_comment_lines(txt, "%")
        metrics = {}
        viols = []
        _check_bc("omega_rad_s", _extract_float(active_txt, r"ROTATION_RATE\s*=\s*0\.0\s+0\.0\s+([0-9eE.+\-]+)"), omega_ref, metrics, viols)
        _check_bc("Pt4_Pa", _extract_float(active_txt, r"TOTAL_CONDITIONS_PT,\s*([0-9eE.+\-]+)"), pt4_ref, metrics, viols)
        _check_bc("Tt4_K", _extract_float(active_txt, r"TOTAL_CONDITIONS_PT,\s*[0-9eE.+\-]+,\s*([0-9eE.+\-]+)"), tt4_ref, metrics, viols)
        turb_arch = str(state["turbine_arch_type"]).lower()
        expected_turb_kind = "TURBOMACHINERY_KIND= RADIAL" if "radial" in turb_arch else "TURBOMACHINERY_KIND= AXIAL"
        for req_tok in ("KIND_TURB_MODEL= SST", expected_turb_kind, "MASSFLOW"):
            if req_tok not in active_txt:
                viols.append(f"Missing required active SU2 turbine directive '{req_tok}'")
        md = max(metrics.values(), default=0.0)
        st = "TEMPLATE_READY" if not viols else ("TEMPLATE_DRIFT" if md > max_drift_pct else "TEMPLATE_VIOLATION")
        checks.append(TemplateCheckItem("SU2_Step4_3_Turbine", rel_su2_t, st, md, MappingProxyType(metrics), tuple(viols)))
        all_violations.extend(viols)

    # 3. OpenFOAM Step 4.2 Combustor Reacting
    rel_of_comb_ctrl = "cfd/openfoam/combustor_reacting/system/controlDict"
    rel_of_comb_bc = "cfd/openfoam/combustor_reacting/0/boundary_conditions_JE180.yaml"
    txt_ctrl = _read_template_text(root, rel_of_comb_ctrl, overrides)
    txt_bc = _read_template_text(root, rel_of_comb_bc, overrides)
    if txt_ctrl is None or txt_bc is None:
        viols = [f"Missing required OpenFOAM combustor template ({rel_of_comb_ctrl} / {rel_of_comb_bc})"]
        checks.append(TemplateCheckItem("OpenFOAM_Step4_2_Combustor", rel_of_comb_bc, "MISSING", 100.0, {}, tuple(viols)))
        all_violations.extend(viols)
    else:
        metrics = {}
        viols = []
        for req_tok in ("reactingFoam", "yPlus", "outletPatternFactor", "inletMassFlow"):
            if req_tok not in txt_ctrl:
                viols.append(f"Missing required OpenFOAM combustor controlDict token '{req_tok}'")
        try:
            bc_doc = yaml.load(txt_bc, Loader=_YAML_LOADER) or {}
            inlet_raw = bc_doc.get("air_inlet_CP1_SLS") if isinstance(bc_doc, dict) else None
            outlet_raw = bc_doc.get("outlet_CP1_SLS") if isinstance(bc_doc, dict) else None
            inlet = inlet_raw if isinstance(inlet_raw, dict) else {}
            outlet = outlet_raw if isinstance(outlet_raw, dict) else {}
            _check_bc("Pt3_Pa", inlet.get("Pt3_Pa"), pt3_ref, metrics, viols)
            _check_bc("Tt3_K", inlet.get("Tt3_K"), tt3_ref, metrics, viols)
            _check_bc("Pt4_target_Pa", outlet.get("Pt4_target_Pa"), pt4_ref, metrics, viols)
            _check_bc("Tt4_target_K", outlet.get("Tt4_target_K"), tt4_ref, metrics, viols)
        except Exception as exc:
            viols.append(f"Failed parsing {rel_of_comb_bc}: {exc}")
            metrics["yaml_parse"] = 100.0
        md = max(metrics.values(), default=0.0)
        st = "TEMPLATE_READY" if not viols else ("TEMPLATE_DRIFT" if md > max_drift_pct else "TEMPLATE_VIOLATION")
        checks.append(TemplateCheckItem("OpenFOAM_Step4_2_Combustor", rel_of_comb_bc, st, md, MappingProxyType(metrics), tuple(viols)))
        all_violations.extend(viols)

    # 4. OpenFOAM Step 5.1 Nozzle & Wellborn S-Duct
    rel_of_noz_ctrl = "cfd/openfoam/nozzle_and_sduct/system/controlDict"
    rel_of_noz_bc = "cfd/openfoam/nozzle_and_sduct/boundary_conditions_JE180.yaml"
    txt_ctrl = _read_template_text(root, rel_of_noz_ctrl, overrides)
    txt_bc = _read_template_text(root, rel_of_noz_bc, overrides)
    if txt_ctrl is None or txt_bc is None:
        viols = [f"Missing required OpenFOAM nozzle/S-duct template ({rel_of_noz_ctrl} / {rel_of_noz_bc})"]
        checks.append(TemplateCheckItem("OpenFOAM_Step5_1_Nozzle_SDuct", rel_of_noz_bc, "MISSING", 100.0, {}, tuple(viols)))
        all_violations.extend(viols)
    else:
        metrics = {}
        viols = []
        for req_tok in ("rhoSimpleFoam", "yPlus", "nozzleThrustForce", "Wellborn"):
            if req_tok not in txt_ctrl:
                viols.append(f"Missing required OpenFOAM nozzle controlDict token '{req_tok}'")
        try:
            bc_doc = yaml.load(txt_bc, Loader=_YAML_LOADER) or {}
            ops_raw = bc_doc.get("operating_points") if isinstance(bc_doc, dict) else None
            cp1_raw = ops_raw.get("CP1_SLS") if isinstance(ops_raw, dict) else None
            cp1 = cp1_raw if isinstance(cp1_raw, dict) else {}
            _check_bc("Pt5_Pa", cp1.get("Pt5_Pa"), pt5_ref, metrics, viols)
            _check_bc("Tt5_K", cp1.get("Tt5_K"), tt5_ref, metrics, viols)
            _check_bc("P0_Pa", cp1.get("P0_Pa"), p0_ref, metrics, viols)
        except Exception as exc:
            viols.append(f"Failed parsing {rel_of_noz_bc}: {exc}")
            metrics["yaml_parse"] = 100.0
        md = max(metrics.values(), default=0.0)
        st = "TEMPLATE_READY" if not viols else ("TEMPLATE_DRIFT" if md > max_drift_pct else "TEMPLATE_VIOLATION")
        checks.append(TemplateCheckItem("OpenFOAM_Step5_1_Nozzle_SDuct", rel_of_noz_bc, st, md, MappingProxyType(metrics), tuple(viols)))
        all_violations.extend(viols)

    # 5. CalculiX Step 4.4 Cyclic-Symmetry FEA (Impeller + Turbine Rotor IN718 lock)
    rel_ccx_imp = "fea/calculix/impeller_cyclic.inp"
    rel_ccx_turb = "fea/calculix/turbine_rotor_cyclic.inp"
    ti_txt = _read_template_text(root, rel_ccx_imp, overrides)
    tu_txt = _read_template_text(root, rel_ccx_turb, overrides)
    if ti_txt is None or tu_txt is None:
        viols = [f"Missing required CalculiX template ({rel_ccx_imp} / {rel_ccx_turb})"]
        checks.append(
            TemplateCheckItem(
                "CalculiX_Step4_4_Cyclic_FEA",
                rel_ccx_turb,
                "MISSING",
                100.0,
                {},
                tuple(viols),
                in718_prohibition_verified=False,
            )
        )
        all_violations.extend(viols)
        in718_ok_global = False
    else:
        ti_active = _strip_comment_lines(ti_txt, "**")
        tu_active = _strip_comment_lines(tu_txt, "**")
        metrics = {}
        viols = []
        in718_assigned = bool(_IN718_MATERIAL_RE.search(tu_active) or _IN718_SOLID_REF_RE.search(tu_active))
        if in718_assigned:
            in718_ok_global = False
            viols.append(
                "GATE-08-04 / #064 p.27 CRITICAL VIOLATION: IN718 assigned inside turbine_rotor_cyclic.inp!"
            )
        _check_bc(
            "imp_centrif_omega2",
            _extract_float(ti_active, r"CENTRIF,\s*([0-9eE.+\-]+)"),
            centrif_100_ref,
            metrics,
            viols,
        )
        _check_bc(
            "turb_centrif_107pct_omega2",
            _extract_float(tu_active, r"CENTRIF,\s*([0-9eE.+\-]+)"),
            centrif_107_ref,
            metrics,
            viols,
        )
        for tok in ("*CYCLIC SYMMETRY MODEL", "*FREQUENCY"):
            if tok not in ti_active:
                viols.append(f"Missing active '{tok}' in {rel_ccx_imp}")
            if tok not in tu_active:
                viols.append(f"Missing active '{tok}' in {rel_ccx_turb}")
        md = max(metrics.values(), default=0.0)
        st = (
            "TEMPLATE_READY"
            if not viols
            else ("TEMPLATE_VIOLATION" if in718_assigned else ("TEMPLATE_DRIFT" if md > max_drift_pct else "TEMPLATE_VIOLATION"))
        )
        checks.append(
            TemplateCheckItem(
                "CalculiX_Step4_4_Cyclic_FEA",
                rel_ccx_turb,
                st,
                md,
                MappingProxyType(metrics),
                tuple(viols),
                in718_prohibition_verified=not in718_assigned,
            )
        )
        all_violations.extend(viols)

    # 6. Turnkey Scripts Presence (CadQuery STEP, ROSS, CalculiX Pipeline, Cloud/WSL2 Setup)
    required_scripts = (
        ("CadQuery_Step3_1_Script", "cad/cadquery/build_je180_assembly.py"),
        ("ROSS_Step4_5_Script", "fea/ross/run_je180_ross.py"),
        ("CalculiX_Pipeline_Script", "fea/calculix/run_3d_fea_pipeline.py"),
        ("Cloud_VM_Setup_Script", "cloud/setup_ubuntu_cloud_vm.sh"),
        ("WSL2_Setup_Script", "scripts/setup_wsl2_stack.sh"),
    )
    for tid, rel_s in required_scripts:
        exists = (overrides is not None and rel_s in overrides) or (root / rel_s).is_file()
        if exists:
            checks.append(TemplateCheckItem(tid, rel_s, "TEMPLATE_READY", 0.0, MappingProxyType({}), ()))
        else:
            viols = [f"Missing required remote script: {rel_s}"]
            checks.append(TemplateCheckItem(tid, rel_s, "MISSING", 100.0, MappingProxyType({}), tuple(viols)))
            all_violations.extend(viols)

    overall_max_drift = max((c.max_drift_pct for c in checks), default=0.0)
    passed = (
        in718_ok_global
        and overall_max_drift <= max_drift_pct
        and len(all_violations) == 0
        and all(c.status == "TEMPLATE_READY" for c in checks)
    )
    return TemplateDriftAudit(
        max_drift_pct=overall_max_drift,
        threshold_pct=max_drift_pct,
        passed=passed,
        in718_prohibition_verified=in718_ok_global,
        checks=tuple(checks),
        violations=tuple(all_violations),
    )


def render_synced_templates_from_state(
    state: DesignState,
    template_root: Path,
) -> Dict[str, bytes]:
    """Generate in-memory BC-synchronized template copies from immutable DesignState (zero disk writes).

    Preserves all solver monitors and NEVER bypasses the IN718 hot-rotor prohibition lock.
    """
    root = Path(template_root).resolve()
    omega = float(state["N_des_rpm"]) * 2.0 * math.pi / 60.0
    pt2 = float(state["Pt2_Pa"])
    tt2 = float(state["Tt2_K"])
    pt3 = float(state["Pt3_Pa"])
    tt3 = float(state["Tt3_K"])
    pt4 = float(state["Pt4_Pa"])
    tt4 = float(state["Tt4_K"])
    pt5 = float(state["Pt5_Pa"])
    tt5 = float(state["Tt5_K"])
    p0 = float(state["P0_Pa"])
    c100 = omega ** 2
    c107 = (1.07 * omega) ** 2

    overrides: Dict[str, bytes] = {}

    p_su2_c = root / "cfd" / "su2" / "compressor_rans.cfg"
    if p_su2_c.is_file():
        txt = p_su2_c.read_text(encoding="utf-8")
        txt = _sub_first_active_line(txt, "%", r"(ROTATION_RATE\s*=\s*0\.0\s+0\.0\s+)[0-9eE.+\-]+", rf"\g<1>{omega:.3f}")
        txt = _sub_first_active_line(
            txt,
            "%",
            r"(TOTAL_CONDITIONS_PT,\s*)[0-9eE.+\-]+(,\s*)[0-9eE.+\-]+",
            rf"\g<1>{pt2:.2f}\g<2>{tt2:.2f}",
        )
        overrides["cfd/su2/compressor_rans.cfg"] = txt.encode("utf-8")

    p_su2_t = root / "cfd" / "su2" / "turbine_rans.cfg"
    if p_su2_t.is_file():
        txt = p_su2_t.read_text(encoding="utf-8")
        txt = _sub_first_active_line(txt, "%", r"(ROTATION_RATE\s*=\s*0\.0\s+0\.0\s+)[0-9eE.+\-]+", rf"\g<1>{omega:.3f}")
        txt = _sub_first_active_line(
            txt,
            "%",
            r"(TOTAL_CONDITIONS_PT,\s*)[0-9eE.+\-]+(,\s*)[0-9eE.+\-]+",
            rf"\g<1>{pt4:.2f}\g<2>{tt4:.2f}",
        )
        turb_arch = str(state["turbine_arch_type"]).lower()
        kind_val = "RADIAL" if "radial" in turb_arch else "AXIAL"
        txt = _sub_first_active_line(txt, "%", r"(TURBOMACHINERY_KIND\s*=\s*)[A-Za-z_]+", rf"\g<1>{kind_val}")
        overrides["cfd/su2/turbine_rans.cfg"] = txt.encode("utf-8")

    p_of_comb = root / "cfd" / "openfoam" / "combustor_reacting" / "0" / "boundary_conditions_JE180.yaml"
    if p_of_comb.is_file():
        doc = yaml.load(p_of_comb.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
        if isinstance(doc, dict):
            if isinstance(doc.get("air_inlet_CP1_SLS"), dict):
                doc["air_inlet_CP1_SLS"]["Pt3_Pa"] = round(pt3, 2)
                doc["air_inlet_CP1_SLS"]["Tt3_K"] = round(tt3, 3)
            if isinstance(doc.get("outlet_CP1_SLS"), dict):
                doc["outlet_CP1_SLS"]["Pt4_target_Pa"] = round(pt4, 2)
                doc["outlet_CP1_SLS"]["Tt4_target_K"] = round(tt4, 2)
            overrides["cfd/openfoam/combustor_reacting/0/boundary_conditions_JE180.yaml"] = yaml.safe_dump(
                doc, sort_keys=False
            ).encode("utf-8")

    p_of_noz = root / "cfd" / "openfoam" / "nozzle_and_sduct" / "boundary_conditions_JE180.yaml"
    if p_of_noz.is_file():
        doc = yaml.load(p_of_noz.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
        if isinstance(doc, dict):
            ops = doc.get("operating_points")
            if isinstance(ops, dict) and isinstance(ops.get("CP1_SLS"), dict):
                ops["CP1_SLS"]["Pt5_Pa"] = round(pt5, 2)
                ops["CP1_SLS"]["Tt5_K"] = round(tt5, 2)
                ops["CP1_SLS"]["P0_Pa"] = round(p0, 2)
                ops["CP1_SLS"]["NPR"] = round(pt5 / max(1.0, p0), 4)
            overrides["cfd/openfoam/nozzle_and_sduct/boundary_conditions_JE180.yaml"] = yaml.safe_dump(
                doc, sort_keys=False
            ).encode("utf-8")

    p_ccx_imp = root / "fea" / "calculix" / "impeller_cyclic.inp"
    if p_ccx_imp.is_file():
        txt = p_ccx_imp.read_text(encoding="utf-8")
        txt = _sub_first_active_line(txt, "**", r"(CENTRIF,\s*)[0-9eE.+\-]+", rf"\g<1>{c100:.6e}")
        z_imp = state.get("Z_imp_main")
        if isinstance(z_imp, (int, float)) and not isinstance(z_imp, bool) and int(round(z_imp)) >= 4:
            txt = _sub_first_active_line(txt, "**", r"(\*CYCLIC SYMMETRY MODEL,\s*N=)\d+", rf"\g<1>{int(round(z_imp))}")
        overrides["fea/calculix/impeller_cyclic.inp"] = txt.encode("utf-8")

    p_ccx_turb = root / "fea" / "calculix" / "turbine_rotor_cyclic.inp"
    if p_ccx_turb.is_file():
        txt = p_ccx_turb.read_text(encoding="utf-8")
        txt = _sub_first_active_line(txt, "**", r"(CENTRIF,\s*)[0-9eE.+\-]+", rf"\g<1>{c107:.6e}")
        z_rot = state.get("Z_rotor_blades")
        if isinstance(z_rot, (int, float)) and not isinstance(z_rot, bool) and int(round(z_rot)) >= 6:
            txt = _sub_first_active_line(txt, "**", r"(\*CYCLIC SYMMETRY MODEL,\s*N=)\d+", rf"\g<1>{int(round(z_rot))}")
        overrides["fea/calculix/turbine_rotor_cyclic.inp"] = txt.encode("utf-8")

    return overrides


def _collect_cloud_bundle_payload(
    template_root: Path,
    overrides: Optional[Mapping[str, bytes]] = None,
    extra_entries: Optional[Mapping[str, bytes]] = None,
) -> Dict[str, bytes]:
    """Collect read-only JE-180 bundle entries matching `cloud/package_cloud_bundle.py` structure."""
    root = template_root.resolve()
    payload: Dict[str, bytes] = {}

    for rel in CLOUD_EXTRA_LIGHTWEIGHT_FILES:
        p = root / rel
        if p.is_file():
            payload[rel] = p.read_bytes()

    for rel_dir in CLOUD_INCLUDE_DIRS:
        base = root / rel_dir
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            low_rel = rel.lower()
            if any(tok in low_rel for tok in CLOUD_SKIP_SUBSTRINGS):
                continue
            payload[rel] = p.read_bytes()

    if overrides:
        for rel, data in overrides.items():
            payload[rel] = bytes(data)

    if extra_entries:
        for rel, data in extra_entries.items():
            if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or ":" in rel or "\x00" in rel:
                raise JobBundleError(f"Illegal extra bundle entry path: {rel!r}")
            norm = rel.replace("\\", "/")
            if any(p in ("", ".", "..") for p in norm.split("/")) or norm.lower() == "manifest.json":
                raise JobBundleError(f"Illegal extra bundle entry path: {rel!r}")
            payload[norm] = bytes(data)

    return payload


def export_job_bundle_v1(
    state: DesignState,
    output_zip_path: Path,
    *,
    graph: MasterGraph,
    hitl_approved: bool,
    engineer_id: str,
    decision_note: str = "",
    remote_worker_target: Optional[str] = None,
    repo_root: Optional[Path] = None,
    template_root: Optional[Path] = None,
    sync_templates_from_state: bool = False,
    max_drift_pct: float = MAX_TEMPLATE_DRIFT_PCT,
    max_size_bytes: int = BUNDLE_SIZE_LIMIT_BYTES,
    extra_entries: Optional[Mapping[str, bytes]] = None,
    audit_ledger: Optional[AuditLedger] = None,
) -> JobBundleExportResult:
    """Export a cryptographically signed Hybrid Remote Job Bundle v1.0 `.zip` (< 1 MiB).

    Hard-blocks:
      - Missing HITL approval (`hitl_approved != True`) or AI/LLM `engineer_id`
      - Template drift > 0.1% (`job_bundle_template_drift_max_pct <= 0.1%`) or IN718 violation
      - Output path inside read-only protected trees (`JE-180`, `papers/`, `docs/software_specs/`)
      - Compressed archive exceeding `max_size_bytes` (`1 MiB`)
    """
    if isinstance(max_size_bytes, bool) or not isinstance(max_size_bytes, int) or not (1 <= max_size_bytes <= BUNDLE_SIZE_LIMIT_BYTES):
        raise ValueError(f"max_size_bytes must lie in [1, {BUNDLE_SIZE_LIMIT_BYTES}], got {max_size_bytes!r}")

    r_root = Path(repo_root).resolve() if repo_root is not None else graph.repo_root
    t_root = Path(template_root).resolve() if template_root is not None else r_root
    raw_out_path = Path(output_zip_path)
    if _is_symlink_or_reparse_point(raw_out_path):
        raise JobBundleError(f"Refusing to write Job Bundle through symlink/reparse path: {raw_out_path}")
    out_path = raw_out_path.resolve()

    # 1. Strictly refuse writing into read-only protected trees
    try:
        _assert_not_in_protected_tree(out_path, r_root)
    except AuditLedgerError as exc:
        raise JobBundleError(str(exc)) from exc

    # 2. Mandatory HITL #2 Remote Dispatch Sign-Off (GATE-08-14, #060, #064)
    if hitl_approved is not True:
        raise JobBundleHITLRequiredError(
            "HITL #2 required: remote_dispatch_hitl_approved must be explicitly True before exporting Job Bundle v1.0"
        )
    valid_eng = validate_human_engineer_id(engineer_id, context="Remote Job Bundle v1.0 dispatch HITL")

    target = remote_worker_target or str(state["remote_worker_target"])
    if target not in REMOTE_WORKER_TARGETS:
        raise JobBundleError(
            f"Unsupported remote_worker_target {target!r}; expected one of {REMOTE_WORKER_TARGETS}"
        )

    # 3. Template integrity & zero-drift audit (<= 0.1% + IN718 lock)
    overrides = render_synced_templates_from_state(state, t_root) if sync_templates_from_state else None
    tpl_audit = audit_template_drift(
        state,
        t_root,
        max_drift_pct=max_drift_pct,
        overrides=overrides,
    )
    if not tpl_audit.passed:
        raise JobBundleTemplateDriftError(
            f"Job Bundle v1.0 export blocked by template audit "
            f"(max_drift={tpl_audit.max_drift_pct:.4f}% > {tpl_audit.threshold_pct:.2f}% or lock violation): "
            + "; ".join(tpl_audit.violations[:5])
        )

    # 4. Collect bundle payload + immutable DesignState snapshot + 20 DATA_GAP_P0 disclosures
    created_utc = datetime.now(timezone.utc).isoformat()
    gap_ids = [g.gap_id for g in graph.unique_data_gaps_p0]
    physics_sha = compute_design_physics_sha256(state, graph)
    snapshot_doc = {
        "schema_version": JOB_BUNDLE_SCHEMA_VERSION,
        "exported_utc": created_utc,
        "state_sha256": state.state_sha256,
        "design_physics_sha256": physics_sha,
        "revision": state.revision,
        "provenance": state.provenance,
        "canonical_bus_32": state.bus_values(graph),
        "data_gaps_p0_disclosed": gap_ids,
        "design_state": state.to_canonical_dict(),
    }
    studio_entries = {
        "studio/design_state_snapshot.json": json.dumps(
            snapshot_doc, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False
        ).encode("utf-8"),
    }
    if extra_entries:
        for k, v in extra_entries.items():
            studio_entries[k] = bytes(v)

    payload = _collect_cloud_bundle_payload(t_root, overrides=overrides, extra_entries=studio_entries)

    # 5. Compute per-file SHA-256 manifest
    files_manifest: Dict[str, Dict[str, Any]] = {}
    for rel in sorted(payload.keys()):
        raw = payload[rel]
        files_manifest[rel] = {
            "sha256": _sha256_bytes(raw),
            "size_bytes": len(raw),
        }

    manifest: Dict[str, Any] = {
        "schema_version": JOB_BUNDLE_SCHEMA_VERSION,
        "bundle_type": "upload_job_bundle_v1",
        "created_utc": created_utc,
        "engine_code": (
            "JE-180"
            if abs(float(state["F_sls_target_N"]) - 800.0) < 1e-3
            else f"TURBOJET-{float(state['F_sls_target_N']):.0f}N"
        ),
        "state_sha256": state.state_sha256,
        "design_physics_sha256": physics_sha,
        "state_revision": state.revision,
        "compute_dispatch_mode": str(state["compute_dispatch_mode"]),
        "remote_worker_target": target,
        "solvers_included": list(REMOTE_SOLVER_STACK),
        "expected_3d_gates": list(EXPECTED_3D_GATES),
        "templates_synced_from_state": bool(sync_templates_from_state),
        "hitl_dispatch_approval": {
            "remote_dispatch_hitl_approved": True,
            "engineer_id": valid_eng,
            "decision_note": str(decision_note or "").strip(),
            "approved_utc": created_utc,
        },
        "template_drift_audit": tpl_audit.to_dict(),
        "data_gaps_p0_disclosed": gap_ids,
        "file_count": len(files_manifest),
        "files": files_manifest,
    }
    manifest_body_sha = compute_manifest_body_sha256(manifest)
    manifest["manifest_body_sha256"] = manifest_body_sha
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False
    ).encode("utf-8")

    # 6. Build deterministic compressed ZIP strictly in memory BEFORE writing to disk
    buf = io.BytesIO()
    fixed_dt = (2026, 12, 9, 0, 0, 0)
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in sorted(payload.keys()):
            zi = zipfile.ZipInfo(filename=rel, date_time=fixed_dt)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o644 & 0xFFFF) << 16
            zf.writestr(zi, payload[rel])
        zi_m = zipfile.ZipInfo(filename="manifest.json", date_time=fixed_dt)
        zi_m.compress_type = zipfile.ZIP_DEFLATED
        zi_m.external_attr = (0o644 & 0xFFFF) << 16
        zf.writestr(zi_m, manifest_bytes)

    zip_bytes = buf.getvalue()
    size_bytes = len(zip_bytes)
    size_pct = 100.0 * float(size_bytes) / float(BUNDLE_SIZE_LIMIT_BYTES)
    if size_bytes > max_size_bytes:
        raise JobBundleSizeLimitError(
            f"GATE-08-10 violation: Job Bundle size {size_bytes:,} B ({size_pct:.1f}% of 1 MiB) "
            f"exceeds maximum limit {max_size_bytes:,} B; archive was NOT written to disk"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(zip_bytes)
    bundle_sha = _sha256_bytes(zip_bytes)

    if audit_ledger is not None:
        audit_ledger.record(
            "REMOTE_JOB_BUNDLE_EXPORTED",
            {
                "output_zip_name": out_path.name,
                "bundle_sha256": bundle_sha,
                "manifest_body_sha256": manifest_body_sha,
                "size_bytes": size_bytes,
                "size_pct_of_limit": round(size_pct, 3),
                "file_count": len(files_manifest),
                "max_template_drift_pct": round(tpl_audit.max_drift_pct, 6),
                "remote_worker_target": target,
                "engineer_id": valid_eng,
                "remote_dispatch_hitl_approved": True,
                "data_gaps_p0_count": len(gap_ids),
            },
            actor=f"engineer:{valid_eng}",
            state_sha256=state.state_sha256,
        )

    return JobBundleExportResult(
        output_zip_path=out_path,
        bundle_sha256=bundle_sha,
        manifest_body_sha256=manifest_body_sha,
        size_bytes=size_bytes,
        size_pct_of_limit=size_pct,
        file_count=len(files_manifest),
        state_sha256=state.state_sha256,
        remote_worker_target=target,
        engineer_id=valid_eng,
        template_audit=tpl_audit,
        manifest=MappingProxyType(manifest),
    )


def verify_job_bundle_v1(
    zip_path: Path,
    *,
    max_size_bytes: int = BUNDLE_SIZE_LIMIT_BYTES,
    require_upload_bundle: bool = False,
) -> JobBundleVerificationResult:
    """Verify a Job Bundle v1.0 archive: size budget, manifest schema, body hash & every file SHA-256."""
    zp = Path(zip_path).resolve()
    if not zp.is_file():
        raise JobBundleIntegrityError(f"Job bundle archive not found: {zp}")

    size_bytes = int(zp.stat().st_size)
    size_pct = 100.0 * float(size_bytes) / float(BUNDLE_SIZE_LIMIT_BYTES)
    bundle_sha = _sha256_file_stream(zp)
    errors: List[str] = []

    if max_size_bytes > 0 and size_bytes > max_size_bytes:
        errors.append(f"Archive size {size_bytes:,} B exceeds limit {max_size_bytes:,} B")

    try:
        zf = zipfile.ZipFile(zp, "r")
    except zipfile.BadZipFile as exc:
        raise JobBundleIntegrityError(f"Corrupt ZIP archive {zp.name}: {exc}") from exc

    verified_files: List[str] = []
    schema_version = ""
    bundle_type = ""
    manifest_body_sha = ""
    state_sha: Optional[str] = None
    max_compression_ratio = 100.0
    min_bytes_for_ratio_check = 64 * 1024

    with zf:
        infos = zf.infolist()
        if len(infos) > 1024:
            errors.append(f"Archive entry count {len(infos)} exceeds safety cap (1024)")
        seen_names_lower: set[str] = set()
        entries_data: Dict[str, bytes] = {}
        total_uncompressed = 0
        max_uncompressed_total = 32 * 1024 * 1024  # 32 MiB anti-zip-bomb read cap
        for info in infos[:1024]:
            if info.flag_bits & 0x1:
                errors.append(f"Encrypted ZIP entry forbidden: {info.filename!r}")
                continue
            if _is_zip_symlink_or_special_mode(info):
                errors.append(f"Symlink/special entry forbidden: {info.filename!r}")
                continue
            raw_name = info.filename
            if (
                not raw_name
                or _CONTROL_CHAR_RE.search(raw_name)
                or raw_name.startswith(("/", "\\"))
                or ":" in raw_name
            ):
                errors.append(f"Illegal absolute/drive/control path entry: {raw_name!r}")
                continue
            norm = raw_name.replace("\\", "/")
            parts = [p for p in norm.split("/") if p]
            if not parts or any(p in (".", "..") for p in parts):
                errors.append(f"Path traversal entry forbidden: {raw_name!r}")
                continue
            if any(p.split(".", 1)[0].strip().lower() in _WINDOWS_RESERVED_STEMS for p in parts):
                errors.append(f"Windows reserved device filename forbidden: {raw_name!r}")
                continue
            if info.is_dir():
                continue
            norm = "/".join(parts)
            low_norm = norm.lower()
            if low_norm in seen_names_lower:
                errors.append(f"Duplicate ZIP entry detected: {norm!r}")
                continue
            seen_names_lower.add(low_norm)
            chunks: List[bytes] = []
            entry_bytes = 0
            comp_sz = max(1, int(info.compress_size))
            bomb_hit = False
            try:
                with zf.open(info, "r") as stream:
                    while True:
                        chunk = stream.read(65_536)
                        if not chunk:
                            break
                        entry_bytes += len(chunk)
                        total_uncompressed += len(chunk)
                        if total_uncompressed > max_uncompressed_total:
                            errors.append(
                                f"Uncompressed archive size exceeded safety cap ({max_uncompressed_total:,} B)"
                            )
                            bomb_hit = True
                            break
                        if entry_bytes >= min_bytes_for_ratio_check and (float(entry_bytes) / float(comp_sz)) > max_compression_ratio:
                            errors.append(
                                f"Entry '{norm}' compression ratio exceeded safety cap ({max_compression_ratio:.1f}x)"
                            )
                            bomb_hit = True
                            break
                        chunks.append(chunk)
            except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError) as exc:
                errors.append(f"Failed decompressing entry '{norm}': {exc}")
                continue
            if total_uncompressed > max_uncompressed_total:
                break
            if bomb_hit:
                continue
            if entry_bytes != int(info.file_size):
                errors.append(
                    f"Entry '{norm}' spoofed ZIP header size mismatch (header={info.file_size}, actual={entry_bytes})"
                )
                continue
            entries_data[norm] = b"".join(chunks)

        if "manifest.json" not in entries_data:
            errors.append("Missing required root manifest.json")
        else:
            try:
                manifest = json.loads(
                    entries_data["manifest.json"].decode("utf-8"),
                    parse_constant=_reject_non_finite_json,
                )
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                errors.append(f"Malformed manifest.json: {exc}")
                manifest = None

            if not isinstance(manifest, dict):
                if manifest is not None:
                    errors.append("manifest.json root must be a JSON object")
            else:
                schema_version = str(manifest.get("schema_version", ""))
                bundle_type = str(manifest.get("bundle_type", ""))
                state_sha = manifest.get("state_sha256")
                if schema_version != JOB_BUNDLE_SCHEMA_VERSION:
                    errors.append(
                        f"Unsupported schema_version {schema_version!r} (expected {JOB_BUNDLE_SCHEMA_VERSION!r})"
                    )
                if require_upload_bundle:
                    if bundle_type != "upload_job_bundle_v1":
                        errors.append(f"Expected upload_job_bundle_v1, got {bundle_type!r}")
                    hitl_obj = manifest.get("hitl_dispatch_approval")
                    if not isinstance(hitl_obj, dict) or hitl_obj.get("remote_dispatch_hitl_approved") is not True:
                        errors.append("Upload Job Bundle missing valid hitl_dispatch_approval (remote_dispatch_hitl_approved != True)")
                    else:
                        try:
                            validate_human_engineer_id(
                                str(hitl_obj.get("engineer_id", "")),
                                context="Job Bundle manifest HITL verification",
                            )
                        except JobBundleHITLRequiredError as exc:
                            errors.append(str(exc))

                rec_body_sha = manifest.get("manifest_body_sha256")
                try:
                    calc_body_sha = compute_manifest_body_sha256(manifest)
                except (TypeError, ValueError) as exc:
                    calc_body_sha = ""
                    errors.append(f"Non-canonical manifest.json body: {exc}")
                manifest_body_sha = calc_body_sha
                if not calc_body_sha or not isinstance(rec_body_sha, str) or not hmac.compare_digest(rec_body_sha, calc_body_sha):
                    errors.append("manifest_body_sha256 mismatch (manifest tampered)")

                files_obj = manifest.get("files")
                if not isinstance(files_obj, dict) or not files_obj:
                    errors.append("manifest.json 'files' must be a non-empty object")
                else:
                    actual_non_manifest = {k for k in entries_data.keys() if k != "manifest.json"}
                    expected_files = set(files_obj.keys())
                    extra = sorted(actual_non_manifest - expected_files)
                    missing = sorted(expected_files - actual_non_manifest)
                    if extra:
                        errors.append(f"Unmanifested extra file(s) in archive: {extra[:5]}")
                    if missing:
                        errors.append(f"Manifested file(s) missing from archive: {missing[:5]}")

                    for rel in sorted(expected_files & actual_non_manifest):
                        meta = files_obj[rel]
                        if not isinstance(meta, dict):
                            errors.append(f"Malformed manifest entry for {rel}")
                            continue
                        exp_sha = meta.get("sha256")
                        exp_sz = meta.get("size_bytes")
                        if not isinstance(exp_sha, str) or not _HEX64_RE.match(exp_sha):
                            errors.append(f"Invalid SHA-256 format in manifest for {rel}")
                            continue
                        actual_bytes = entries_data[rel]
                        actual_sha = _sha256_bytes(actual_bytes)
                        if not hmac.compare_digest(actual_sha, exp_sha):
                            errors.append(f"SHA-256 mismatch for {rel}: expected {exp_sha[:12]}, got {actual_sha[:12]}")
                            continue
                        if exp_sz is not None:
                            if isinstance(exp_sz, bool) or not isinstance(exp_sz, int) or exp_sz != len(actual_bytes):
                                errors.append(f"Size mismatch for {rel}: expected {exp_sz!r}, got {len(actual_bytes)}")
                                continue
                        verified_files.append(rel)

    return JobBundleVerificationResult(
        zip_path=zp,
        valid=(len(errors) == 0),
        schema_version=schema_version,
        bundle_type=bundle_type,
        bundle_sha256=bundle_sha,
        manifest_body_sha256=manifest_body_sha,
        size_bytes=size_bytes,
        size_pct_of_limit=size_pct,
        file_count=len(verified_files),
        verified_files=tuple(verified_files),
        state_sha256=state_sha if isinstance(state_sha, str) else None,
        errors=tuple(errors),
    )


def pack_results_bundle_v1(
    results_root: Path,
    output_zip_path: Path,
    *,
    state_sha256: Optional[str] = None,
    remote_worker_target: str = "google_colab_or_ubuntu_vm",
    repo_root: Optional[Path] = None,
) -> Path:
    """Pack remote 3D solver artifacts matching `cloud/package_cloud_bundle.py --pack-results` + SHA-256 manifest."""
    src_root = Path(results_root).resolve()
    raw_out = Path(output_zip_path)
    if _is_symlink_or_reparse_point(raw_out):
        raise JobBundleError(f"Refusing to write results bundle through symlink/reparse path: {raw_out}")
    out_path = raw_out.resolve()
    r_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    try:
        _assert_not_in_protected_tree(out_path, r_root)
    except AuditLedgerError as exc:
        raise JobBundleError(str(exc)) from exc

    collected: Dict[str, bytes] = {}
    for pat in CLOUD_RESULT_GLOBS:
        for p in sorted(src_root.glob(pat)):
            if not p.is_file():
                continue
            rel = p.relative_to(src_root).as_posix()
            if rel not in collected:
                collected[rel] = p.read_bytes()

    if not collected:
        raise JobBundleError(f"No allowlisted 3D result files found under {src_root}")

    files_manifest = {
        rel: {"sha256": _sha256_bytes(data), "size_bytes": len(data)}
        for rel, data in sorted(collected.items())
    }
    manifest: Dict[str, Any] = {
        "schema_version": JOB_BUNDLE_SCHEMA_VERSION,
        "bundle_type": "results_bundle_v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "state_sha256": state_sha256,
        "remote_worker_target": remote_worker_target,
        "file_count": len(files_manifest),
        "files": files_manifest,
    }
    manifest["manifest_body_sha256"] = compute_manifest_body_sha256(manifest)
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False
    ).encode("utf-8")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fixed_dt = (2026, 12, 9, 0, 0, 0)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, data in sorted(collected.items()):
            zi = zipfile.ZipInfo(filename=rel, date_time=fixed_dt)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o644 & 0xFFFF) << 16
            zf.writestr(zi, data)
        zi_m = zipfile.ZipInfo(filename="manifest.json", date_time=fixed_dt)
        zi_m.compress_type = zipfile.ZIP_DEFLATED
        zi_m.external_attr = (0o644 & 0xFFFF) << 16
        zf.writestr(zi_m, manifest_bytes)

    return out_path
