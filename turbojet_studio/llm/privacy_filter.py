"""Edge-Cloud Privacy Filter & Secret Guard (`GATE-08-09`, `EQ-08-16`, `#118` Sec. 5.4 p.13).

Enforces:
  - `llm_cad_geometry_upload_blocked == True`: Strictly blocks raw CAD/B-Rep/STEP/STL/IGES/
    mesh/vertex blobs and LPBF G-code/toolpaths from ever leaving the local workstation to
    any Cloud LLM API.
  - `llm_api_key_redacted_in_logs == True`: Strictly blocks API keys, bearer tokens, private
    keys, and credentials from appearing in outbound LLM prompt payloads or logs.
  - Provides `build_safe_state_summary()` to transmit ONLY abstracted numerical KPIs, SAE AS755
    station states `0-2-3-4-5-9`, failed gate IDs, and active `DATA_GAP_P0` IDs.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from turbojet_studio.core.ast_gate_engine import GateReport
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph

# Benign schema telemetry keys whose names include "token" or "api_key" metadata but hold no secrets
_BENIGN_TELEMETRY_KEYS = frozenset(
    {
        "llm_max_tokens_per_session",
        "llm_api_key_storage_mode",
        "llm_api_key_redacted_in_logs",
        "llm_cad_geometry_upload_blocked",
        "tokens_used",
        "max_tokens",
        "token_budget",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    }
)

_FORBIDDEN_SECRET_KEY_TOKENS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "authorization",
    "bearer",
    "private_key",
    "credential",
    "access_token",
    "auth_token",
    "refresh_token",
)

_FORBIDDEN_CAD_KEY_TOKENS = (
    "stl_bytes",
    "stl_data",
    "stl_content",
    "stl_mesh",
    "step_bytes",
    "step_data",
    "step_content",
    "stp_data",
    "cad_geometry",
    "cad_bytes",
    "cad_blob",
    "brep_data",
    "mesh_vertices",
    "mesh_faces",
    "mesh_triangles",
    "vertex_buffer",
    "point_cloud",
    "gcode",
    "g_code",
    "toolpath",
    "scan_vectors",
    "build_file",
    "lpbf_slice",
)

_SECRET_VALUE_REGEXES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Google/Gemini API key", re.compile(r"AIza[0-9A-Za-z_\-]{20,}")),
    ("Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}")),
    ("OpenAI/Project API key", re.compile(r"sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{16,}")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub PAT", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("Bearer token", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}")),
    ("PEM private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
)

_CAD_CONTENT_REGEXES: Tuple[Tuple[str, str, re.Pattern[str]], ...] = (
    (
        "CAD_GEOMETRY",
        "ASCII STL geometry block",
        re.compile(r"(?is)\bfacet\s+normal\b.*\bouter\s+loop\b.*\bvertex\b"),
    ),
    (
        "CAD_GEOMETRY",
        "STEP ISO-10303-21 B-Rep header/entities",
        re.compile(r"(?i)(?:ISO-10303-21;|FILE_DESCRIPTION\s*\(|CARTESIAN_POINT\s*\(|B_SPLINE_SURFACE|ADVANCED_FACE\s*\()"),
    ),
    (
        "CAD_GEOMETRY",
        "IGES geometry section",
        re.compile(r"(?m)^.{72}[SGPD]\s+\d+\s*$"),
    ),
    (
        "CAD_GEOMETRY",
        "CAD/Mesh file path reference",
        re.compile(
            r"(?i)(?:[A-Za-z]:\\|/|[\w.\-/\\]+)\.(?:stl|step|stp|iges|igs|brep|obj|ply|vtk|vtu|msh|cgns|3mf|inp|frd)\b"
        ),
    ),
    (
        "GCODE_TOOLPATH",
        "G-code / LPBF CNC toolpath commands",
        re.compile(
            r"(?im)(?:^\s*G0?[0123]\s+.*[XYZ]\s*[+-]?\d|\bG0?[01]\s+X[+-]?\d+(?:\.\d+)?\s+Y[+-]?\d+|\bM10[49]\s+S\d+|\$\$GEOMETRYSTART|\bSCAN_VECTOR\b)"
        ),
    ),
    (
        "GCODE_TOOLPATH",
        "G-code / LPBF slice file path reference",
        re.compile(r"(?i)(?:[A-Za-z]:\\|/|[\w.\-/\\]+)\.(?:gcode|nc|cli|sli|slm)\b"),
    ),
)

_BASE64_BLOB_RE = re.compile(r"^[A-Za-z0-9+/=\r\n]{4096,}$")
_DATA_URI_BASE64_RE = re.compile(r"(?i)data:[a-z0-9.+-]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]{64,}")


@dataclass(frozen=True, slots=True)
class PrivacyViolation:
    """Single detected Edge-Cloud privacy or credential policy breach."""

    category: str  # "CAD_GEOMETRY" | "GCODE_TOOLPATH" | "RAW_MESH_BLOB" | "API_KEY_SECRET"
    path: str
    detail: str


@dataclass(frozen=True, slots=True)
class PrivacyAuditReport:
    """Outcome of inspecting an outbound Cloud LLM payload."""

    allowed: bool
    violations: Tuple[PrivacyViolation, ...]

    def summary(self) -> str:
        if self.allowed:
            return "Outbound Cloud LLM payload cleared (0 CAD/G-code/secret violations)."
        items = "; ".join(f"[{v.category}] {v.path}: {v.detail}" for v in self.violations[:5])
        return f"BLOCKED ({len(self.violations)} violation(s) — GATE-08-09): {items}"


class CloudPrivacyViolationError(RuntimeError):
    """Raised when an outbound Cloud LLM payload contains CAD, G-code, raw mesh, or secrets."""

    def __init__(self, report: PrivacyAuditReport) -> None:
        super().__init__(report.summary())
        self.report = report
        self.violations = report.violations


def _is_raw_vertex_array(seq: Any) -> bool:
    """Detect raw 3D vertex/coordinate tables (e.g. >= 16 triplets of floats)."""
    if not isinstance(seq, (list, tuple)) or len(seq) < 16:
        return False
    sample = seq[:16]
    for item in sample:
        if not isinstance(item, (list, tuple)) or len(item) not in (3, 4):
            return False
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in item):
            return False
    return True


def _inspect_string_value(text: str, path: str, violations: List[PrivacyViolation]) -> None:
    for label, pat in _SECRET_VALUE_REGEXES:
        if pat.search(text):
            violations.append(
                PrivacyViolation(
                    category="API_KEY_SECRET",
                    path=path,
                    detail=f"Detected {label} pattern in outbound string",
                )
            )
    for cat, label, pat in _CAD_CONTENT_REGEXES:
        if pat.search(text):
            violations.append(
                PrivacyViolation(
                    category=cat,
                    path=path,
                    detail=f"Detected {label} in outbound string",
                )
            )
    if _DATA_URI_BASE64_RE.search(text):
        violations.append(
            PrivacyViolation(
                category="RAW_MESH_BLOB",
                path=path,
                detail="Embedded base64 data URI payload blocked from Cloud upload",
            )
        )
    if len(text) >= 4096 and _BASE64_BLOB_RE.match(text.strip()):
        violations.append(
            PrivacyViolation(
                category="RAW_MESH_BLOB",
                path=path,
                detail=f"Large opaque base64 blob ({len(text)} chars) blocked from Cloud upload",
            )
        )


def _inspect_recursive(obj: Any, path: str, violations: List[PrivacyViolation]) -> None:
    if isinstance(obj, (bytes, bytearray, memoryview)):
        violations.append(
            PrivacyViolation(
                category="RAW_MESH_BLOB",
                path=path,
                detail=f"Raw binary buffer ({len(obj)} bytes) prohibited in Cloud LLM payloads",
            )
        )
        return

    if isinstance(obj, os.PathLike):
        _inspect_string_value(os.fspath(obj), path, violations)
        return

    if isinstance(obj, np.ndarray):
        if obj.dtype.kind in ("S", "V") or obj.size >= 48 or (obj.ndim >= 2 and obj.shape[0] >= 16 and obj.shape[-1] in (2, 3, 4)):
            violations.append(
                PrivacyViolation(
                    category="RAW_MESH_BLOB",
                    path=path,
                    detail=f"Raw NumPy array (shape={obj.shape}, dtype={obj.dtype}) blocked by GATE-08-09",
                )
            )
            return
        if obj.dtype.kind in ("U", "O"):
            for idx, item in enumerate(obj.flat):
                _inspect_recursive(item, f"{path}[{idx}]", violations)
        return

    if isinstance(obj, Mapping):
        for raw_k, val in obj.items():
            key = str(raw_k)
            low_k = key.lower()
            child_path = f"{path}.{key}" if path else key

            # Scan dict keys themselves so secrets/CAD cannot be smuggled in key names
            _inspect_string_value(key, f"{child_path}<key>", violations)

            if low_k not in _BENIGN_TELEMETRY_KEYS:
                if any(tok in low_k for tok in _FORBIDDEN_CAD_KEY_TOKENS):
                    cat = "GCODE_TOOLPATH" if any(g in low_k for g in ("gcode", "g_code", "toolpath", "scan_vector", "slice")) else "CAD_GEOMETRY"
                    violations.append(
                        PrivacyViolation(
                            category=cat,
                            path=child_path,
                            detail=f"Forbidden CAD/mesh/toolpath key '{key}' blocked by GATE-08-09",
                        )
                    )
                    continue
                if any(tok in low_k for tok in _FORBIDDEN_SECRET_KEY_TOKENS):
                    if val is not None and val != "" and not isinstance(val, bool):
                        violations.append(
                            PrivacyViolation(
                                category="API_KEY_SECRET",
                                path=child_path,
                                detail=f"Forbidden credential/secret key '{key}' blocked from Cloud payload",
                            )
                        )
                        continue
            _inspect_recursive(val, child_path, violations)
        return

    if isinstance(obj, (list, tuple)):
        if _is_raw_vertex_array(obj):
            violations.append(
                PrivacyViolation(
                    category="RAW_MESH_BLOB",
                    path=path,
                    detail=f"Raw numeric coordinate/vertex array (len={len(obj)}) blocked by GATE-08-09",
                )
            )
            return
        for idx, item in enumerate(obj):
            _inspect_recursive(item, f"{path}[{idx}]", violations)
        return

    if isinstance(obj, (set, frozenset)):
        for idx, item in enumerate(sorted(obj, key=repr)):
            _inspect_recursive(item, f"{path}{{{idx}}}", violations)
        return

    if isinstance(obj, str):
        _inspect_string_value(obj, path, violations)


def inspect_outbound_payload(payload: Any) -> PrivacyAuditReport:
    """Audit any outbound Cloud LLM payload against GATE-08-09 (CAD/STEP/STL/G-code/API keys)."""
    violations: List[PrivacyViolation] = []
    _inspect_recursive(payload, "$", violations)
    return PrivacyAuditReport(allowed=(len(violations) == 0), violations=tuple(violations))


def assert_payload_safe_for_cloud(payload: Any) -> PrivacyAuditReport:
    """Fail-closed pre-flight firewall: raises `CloudPrivacyViolationError` on any violation."""
    report = inspect_outbound_payload(payload)
    if not report.allowed:
        raise CloudPrivacyViolationError(report)
    return report


def redact_cad_and_secrets_text(text: str) -> str:
    """Scrub secret patterns and CAD/G-code blocks from free text before safe display/logging."""
    out = str(text)
    for _, pat in _SECRET_VALUE_REGEXES:
        out = pat.sub("[REDACTED_SECRET]", out)
    for cat, _, pat in _CAD_CONTENT_REGEXES:
        out = pat.sub(f"[BLOCKED_{cat}]", out)
    return out


def build_safe_state_summary(
    state: DesignState,
    gate_report: GateReport,
    graph: MasterGraph,
) -> Dict[str, Any]:
    """Build an abstracted numerical engineering summary safe for Cloud LLM reasoning (#118 p.13).

    Contains strictly:
      - High-level mission & 32 Canonical Bus KPIs (scalars only)
      - Locked SAE AS755 Station `0-2-3-4-5-9` T/P telemetry
      - Architecture enum selectors (materials, impeller/diffuser/combustor/turbine types)
      - Authoritative deterministic gate counts & failed HARD_BLOCK IDs
      - Active 20 `DATA_GAP_P0` IDs
    Contains ZERO CAD meshes, ZERO STEP/STL/G-code payloads, and ZERO API keys.
    """
    summary: Dict[str, Any] = {
        "state_sha256_prefix": state.state_sha256[:16],
        "revision": state.revision,
        "station_numbering_standard": "SAE_AS755_0_2_3_4_5_9",
        "sae_as755_stations": {
            "0": {"label": "Ambient", "T_K": round(float(state["T0_K"]), 2), "P_Pa": round(float(state["P0_Pa"]), 1)},
            "2": {"label": "Compressor Inlet", "Tt_K": round(float(state["Tt2_K"]), 2), "Pt_Pa": round(float(state["Pt2_Pa"]), 1)},
            "3": {"label": "Compressor Exit", "Tt_K": round(float(state["Tt3_K"]), 2), "Pt_Pa": round(float(state["Pt3_Pa"]), 1)},
            "4": {"label": "Turbine Inlet / NGV", "Tt_K": round(float(state["Tt4_K"]), 2), "Pt_Pa": round(float(state["Pt4_Pa"]), 1)},
            "5": {"label": "Turbine Exit (EGT)", "Tt_K": round(float(state["Tt5_K"]), 2), "Pt_Pa": round(float(state["Pt5_Pa"]), 1)},
            "9": {"label": "Nozzle Exit", "T_K": round(float(state["T9_K"]), 2), "V_m_s": round(float(state["V9_m_s"]), 2), "NPR": round(float(state["NPR"]), 4)},
        },
        "mission_and_kpis": {
            "F_sls_target_N": round(float(state["F_sls_target_N"]), 2),
            "F_net_N": round(float(state["F_net_N"]), 2),
            "OD_max_m": round(float(state["OD_max_m"]), 4),
            "alt_m": round(float(state["alt_m"]), 1),
            "M0": round(float(state["M0"]), 3),
            "PR_c": round(float(state["PR_c"]), 4),
            "eta_c_is": round(float(state["eta_c_is"]), 4),
            "eta_t_is": round(float(state["eta_t_is"]), 4),
            "tsfc_total_tank_kg_N_h": round(float(state["tsfc_total_tank_kg_N_h"]), 6),
            "N_des_rpm": round(float(state["N_des_rpm"]), 1),
            "D2_imp_m": round(float(state["D2_imp_m"]), 5),
            "M2_abs": round(float(state["M2_abs"]), 4),
            "SM_0D_pct": round(float(state["SM_0D_pct"]), 2),
            "T_rotor_metal_max_K": round(float(state["T_rotor_metal_max_K"]), 2),
            "engine_dry_mass_total_kg": round(float(state["engine_dry_mass_total_kg"]), 3),
            "total_major_part_count": int(round(float(state["total_major_part_count"]))),
            "mdo_composite_utility_score": round(float(state["mdo_composite_utility_score"]), 5),
        },
        "architecture_enums": {
            "comp_impeller_type": str(state["comp_impeller_type"]),
            "comp_diffuser_type": str(state["comp_diffuser_type"]),
            "comp_impeller_material": str(state["comp_impeller_material"]),
            "fuel_injection_type": str(state["fuel_injection_type"]),
            "turbine_arch_type": str(state["turbine_arch_type"]),
            "turbine_rotor_material": str(state["turbine_rotor_material"]),
            "bearing_arch_type": str(state["bearing_arch_type"]),
            "in718_rotor_allowed": bool(state["in718_rotor_allowed"]),
        },
        "deterministic_gate_summary": {
            "overall_verdict": gate_report.overall_verdict,
            "hard_block_passed": gate_report.hard_block_passed,
            "hard_block_total": gate_report.hard_block_total,
            "hard_block_failed": gate_report.hard_block_failed,
            "failed_hard_block_ids": [r.gate_id for r in gate_report.failed_hard_blocks()],
            "triggered_warning_ids": [r.gate_id for r in gate_report.triggered_warnings()],
            "remote_3d_gates_pending_count": int(state["remote_3d_gates_pending_count"] or 0),
        },
        "active_data_gaps_p0": [g.gap_id for g in graph.unique_data_gaps_p0],
    }
    assert_payload_safe_for_cloud(summary)
    return summary
