"""Deterministic CFD Forge (#060) 3D Solver Contract Auditor & Design Freeze HITL Guard.

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md` (EQ-08-13, GATE-08-11, GATE-08-14):
  - Evaluates all 7 heavy 3D verification gates deterministically in pure Python reading read-only
    `configs/solver_contracts.yaml`:
      1. `G3_1_step_brep_check`          (`cad/step/step_brep_check.json`)
      2. `G4_1_compressor_3d_cfd`        (`cfd/compressor_map.csv`)
      3. `G4_2_combustor_3d_reacting_cfd`(`cfd/combustor_report.json`)
      4. `G4_3_turbine_3d_cfd_cht`       (`cfd/turbine_cht_report.json`)
      5. `G4_4_3d_fea_campbell_creep`    (`fea/structural_signoff.json`)
      6. `G4_5_ross_timoshenko`          (`fea/rotor_campbell_ross.json`)
      7. `G5_1_inlet_nozzle_3d_cfd`      (`cfd/inlet_nozzle_report.json`)
  - Strict Honesty Policy (`remote_3d_honest_pending_enforced == True`):
      * Missing artifacts ALWAYS remain `PENDING_3D_SOLVE` (NEVER `PASS`).
      * Only live numeric CFD/FEA/ROSS metrics may promote a gate to `PASS` or trip `REJECT`.
      * Live CFD gates (`G4.1, G4.2, G4.3, G5.1`) MUST report finite `mass_balance_err_pct <= 0.5%`
        and `y_plus_max <= 5.0` (rejecting boolean-only self-certification or planted faults per `#060` p.3).
  - Supports partial incremental imports (e.g. 2/7 PASS + 5/7 PENDING_3D_SOLVE) and full 7/7 imports,
    while enforcing that `overall_verdict` transitions `PENDING_3D_SOLVE -> ACCEPT` ONLY after all
    `GATE-08-14` Design Freeze HITL prerequisites (7/7 3D + live CFD + ROSS + CalculiX Inherent Strain
    + HIL + Build Plate #0 + Human Engineer signature) are satisfied.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport, compute_design_physics_sha256
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.design_state import (
    DesignState,
    _discover_gate_nullable_params,
    _validate_single_value,
)
from turbojet_studio.core.master_graph_loader import MasterGraph, default_repo_root
from turbojet_studio.core.verification_status import default_verification_graph, evaluate_verification_status
from turbojet_studio.remote.job_bundle_v1 import (
    EXPECTED_3D_GATES,
    JobBundleHITLRequiredError,
    _reject_non_finite_json,
    validate_human_engineer_id,
)

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

REMOTE_3D_GATE_IDS: Tuple[str, ...] = EXPECTED_3D_GATES
CFD_GATE_IDS = frozenset(
    {
        "G4_1_compressor_3d_cfd",
        "G4_2_combustor_3d_reacting_cfd",
        "G4_3_turbine_3d_cfd_cht",
        "G5_1_inlet_nozzle_3d_cfd",
    }
)

HARD_MASS_BALANCE_ERR_MAX_PCT: float = 0.5
HARD_YPLUS_MAX: float = 5.0

# Strictly allowlisted HIL & Build Plate #0 QA parameters accepted during Design Freeze HITL
DESIGN_FREEZE_QA_HIL_ALLOWLIST = frozenset(
    {
        "hil_verification_completed",
        "hil_fault_injection_pass_rate_pct",
        "pump_bench_id_completed",
        "qa_build_plate_zero_qualified",
        "inherent_strain_cantilever_calibrated",
        "qa_ngv_coldflow_bench_verified",
        "qa_open_combustor_lightoff_verified",
        "lpbf_relative_density_pct",
        "lpbf_meltpool_D_over_W",
        "lpbf_meltpool_D_over_t",
        "lpbf_lof_overlap_index",
        "lpbf_meltpool_L_over_W",
        "qa_sem_laves_delta_chain_free",
        "qa_astm_e8_rt_ys_MPa",
        "qa_astm_e8_rt_elong_pct",
        "qa_astm_e21_650C_ys_MPa",
        "qa_astm_e21_650C_uts_MPa",
        "qa_astm_e21_650C_elong_pct",
        "qa_xy_z_anisotropy_max_pct",
        "qa_ndt_ct_max_pore_um",
        "lmp_creep_data_verified",
    }
)


class ContractAuditError(RuntimeError):
    """Raised on malformed contract audit configuration or illegal Design Freeze evidence injection."""


@dataclass(frozen=True, slots=True)
class RemoteGateVerdict:
    gate_id: str
    status: str  # "PASS" | "REJECT" | "PENDING_3D_SOLVE"
    artifact_rel_path: str
    artifact_present: bool
    artifact_sha256: Optional[str]
    checks: Mapping[str, bool]
    live_metrics: Mapping[str, Any]
    reasons: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "status": self.status,
            "artifact_rel_path": self.artifact_rel_path,
            "artifact_present": self.artifact_present,
            "artifact_sha256": self.artifact_sha256,
            "checks": dict(self.checks),
            "live_metrics": dict(self.live_metrics),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class ContractAuditReport:
    results_dir: Path
    gates: Mapping[str, RemoteGateVerdict]
    queue_count: int
    passed_count: int
    pending_count: int
    rejected_count: int
    cfd_mass_balance_err_max_pct: Optional[float]
    cfd_yplus_max: Optional[float]
    remote_ross_completed: bool
    remote_3d_fea_completed: bool
    calculix_3d_inherent_strain_verified: bool
    state_updates: Mapping[str, Any]
    overall_contract_verdict: str  # "PASS_3D_ALL_7" | "PENDING_3D_SOLVE" | "REJECT"
    audit_sha256: str
    job_identity: Optional[Mapping[str, str]] = None
    manifest_body_sha256: Optional[str] = None

    @property
    def evidence_kind(self):
        return "job_v2" if self.job_identity else "legacy_evidence"

    def gate(self, gate_id: str) -> RemoteGateVerdict:
        return self.gates[gate_id]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "results_dir": str(self.results_dir),
            "evidence_kind": self.evidence_kind,
            "job_identity": dict(self.job_identity) if self.job_identity else None,
            **({"manifest_body_sha256": self.manifest_body_sha256} if self.job_identity else {}),
            "queue_count": self.queue_count,
            "passed_count": self.passed_count,
            "pending_count": self.pending_count,
            "rejected_count": self.rejected_count,
            "cfd_mass_balance_err_max_pct": self.cfd_mass_balance_err_max_pct,
            "cfd_yplus_max": self.cfd_yplus_max,
            "remote_ross_completed": self.remote_ross_completed,
            "remote_3d_fea_completed": self.remote_3d_fea_completed,
            "calculix_3d_inherent_strain_verified": self.calculix_3d_inherent_strain_verified,
            "overall_contract_verdict": self.overall_contract_verdict,
            "audit_sha256": self.audit_sha256,
            "gates": {gid: self.gates[gid].to_dict() for gid in REMOTE_3D_GATE_IDS if gid in self.gates},
        }


@dataclass(frozen=True, slots=True)
class DesignFreezeReadiness:
    ready: bool
    missing_requirements: Tuple[str, ...]
    summary: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ready": self.ready,
            "missing_requirements": list(self.missing_requirements),
            "summary": self.summary,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def _strict_bool(val: Any) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    return None


def _parse_csv_bool(raw: Any) -> Optional[bool]:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("true", "1", "yes"):
            return True
        if s in ("false", "0", "no"):
            return False
    return None


def _strict_finite_float(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        fv = float(val)
        return fv if math.isfinite(fv) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            fv = float(s)
        except ValueError:
            return None
        return fv if math.isfinite(fv) else None
    return None


def _first_finite_float(data: Mapping[str, Any], keys: Sequence[str]) -> Optional[float]:
    for k in keys:
        if k in data:
            v = _strict_finite_float(data[k])
            if v is not None:
                return v
    return None


def _load_contracts_yaml(contracts_yaml: Optional[Path], repo_root: Optional[Path]) -> Dict[str, Any]:
    if contracts_yaml is not None:
        p = Path(contracts_yaml).resolve()
    else:
        root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
        p = root / "configs" / "solver_contracts.yaml"
    if not p.is_file():
        raise ContractAuditError(f"Read-only solver contracts file missing: {p}")
    doc = yaml.load(p.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
    if not isinstance(doc, dict) or not isinstance(doc.get("gates"), dict):
        raise ContractAuditError(f"Malformed solver_contracts.yaml: {p}")
    return doc


def _key_has_nonnull_value(data: Mapping[str, Any], keys: Sequence[str]) -> bool:
    for k in keys:
        if k in data and data[k] is not None:
            if isinstance(data[k], str) and not data[k].strip():
                continue
            return True
    return False


def _load_json_artifact(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_non_finite_json,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return None, f"Corrupt or non-standard JSON artifact {path.name}: {exc}"
    if not isinstance(raw, dict):
        return None, f"JSON artifact {path.name} root must be an object"
    return raw, None


def _audit_g31_step(results_dir: Path) -> Tuple[RemoteGateVerdict, Dict[str, Any]]:
    rel = "cad/step/step_brep_check.json"
    p = results_dir / rel
    if not p.is_file():
        return (
            RemoteGateVerdict(
                gate_id="G3_1_step_brep_check",
                status="PENDING_3D_SOLVE",
                artifact_rel_path=rel,
                artifact_present=False,
                artifact_sha256=None,
                checks=MappingProxyType({}),
                live_metrics=MappingProxyType({}),
                reasons=("Awaiting CadQuery OpenCascade STEP BRepCheck output",),
            ),
            {},
        )

    sha = _sha256_file(p)
    data, err = _load_json_artifact(p)
    if err is not None or data is None:
        return (
            RemoteGateVerdict(
                gate_id="G3_1_step_brep_check",
                status="REJECT",
                artifact_rel_path=rel,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"json_valid": False}),
                live_metrics=MappingProxyType({}),
                reasons=(err or "Unreadable JSON",),
            ),
            {"cad_solids_watertight_2manifold": False},
        )

    checks: Dict[str, bool] = {}
    metrics: Dict[str, Any] = {}
    reasons: List[str] = []

    brep_ok = _strict_bool(data.get("all_brep_valid"))
    checks["all_brep_valid"] = brep_ok is True
    if brep_ok is not True:
        reasons.append("all_brep_valid is not strictly True")

    failed_parts = data.get("failed_parts")
    if failed_parts is not None:
        fp_ok = isinstance(failed_parts, list) and len(failed_parts) == 0
        checks["zero_failed_parts"] = fp_ok
        if not fp_ok:
            reasons.append(f"STEP BRep check reported failed_parts={failed_parts!r}")

    # Cross-check per-part BRep validity emitted by cad/cadquery/build_je180_assembly.py
    if "parts" in data and data["parts"] is not None:
        parts_obj = data["parts"]
        if not isinstance(parts_obj, dict) or not parts_obj:
            checks["parts_brep_all_valid"] = False
            reasons.append("STEP BRep 'parts' mapping is empty or malformed")
        else:
            bad_parts: List[str] = []
            for pname, pinfo in parts_obj.items():
                if not isinstance(pinfo, dict) or _strict_bool(pinfo.get("brep_valid")) is not True:
                    bad_parts.append(str(pname))
                    continue
                if "volume_cm3" in pinfo and pinfo["volume_cm3"] is not None:
                    vol = _strict_finite_float(pinfo["volume_cm3"])
                    if vol is None or vol <= 0.0:
                        bad_parts.append(f"{pname}(volume_cm3={pinfo['volume_cm3']!r})")
            parts_ok = len(bad_parts) == 0
            checks["parts_brep_all_valid"] = parts_ok
            metrics["parts_checked_count"] = len(parts_obj)
            if not parts_ok:
                reasons.append(f"STEP BRep per-part validation failed for: {bad_parts[:5]}")

    updates: Dict[str, Any] = {}
    if _key_has_nonnull_value(data, ("ngv_throat_3d_vs_1d_err_pct",)):
        ngv_err = _strict_finite_float(data.get("ngv_throat_3d_vs_1d_err_pct"))
        if ngv_err is None:
            checks["ngv_throat_err_le_0_5pct"] = False
            reasons.append(
                f"Malformed/non-finite ngv_throat_3d_vs_1d_err_pct={data.get('ngv_throat_3d_vs_1d_err_pct')!r}"
            )
        else:
            metrics["ngv_throat_3d_vs_1d_err_pct"] = ngv_err
            ngv_ok = abs(ngv_err) <= 0.5
            checks["ngv_throat_err_le_0_5pct"] = ngv_ok
            updates["turb_cfd_ngv_throat_err_pct"] = abs(ngv_err)
            if not ngv_ok:
                reasons.append(f"NGV 3D-vs-1D throat error {ngv_err:.3f}% exceeds 0.5% (#018 p.3)")

    passed = all(checks.values())
    updates["cad_solids_watertight_2manifold"] = passed
    return (
        RemoteGateVerdict(
            gate_id="G3_1_step_brep_check",
            status="PASS" if passed else "REJECT",
            artifact_rel_path=rel,
            artifact_present=True,
            artifact_sha256=sha,
            checks=MappingProxyType(checks),
            live_metrics=MappingProxyType(metrics),
            reasons=tuple(reasons),
        ),
        updates,
    )


def _audit_g41_compressor(
    results_dir: Path,
    g41_cfg: Mapping[str, Any],
) -> Tuple[RemoteGateVerdict, Dict[str, Any], Optional[float], Optional[float]]:
    rel = "cfd/compressor_map.csv"
    p = results_dir / rel
    if not p.is_file():
        return (
            RemoteGateVerdict(
                gate_id="G4_1_compressor_3d_cfd",
                status="PENDING_3D_SOLVE",
                artifact_rel_path=rel,
                artifact_present=False,
                artifact_sha256=None,
                checks=MappingProxyType({}),
                live_metrics=MappingProxyType({}),
                reasons=("Awaiting SU2 3D compressor RANS+URANS map CSV",),
            ),
            {},
            None,
            None,
        )

    sha = _sha256_file(p)
    try:
        with p.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return (
            RemoteGateVerdict(
                gate_id="G4_1_compressor_3d_cfd",
                status="REJECT",
                artifact_rel_path=rel,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"csv_valid": False}),
                live_metrics=MappingProxyType({}),
                reasons=(f"Corrupt CSV {rel}: {exc}",),
            ),
            {},
            None,
            None,
        )

    des_rows = []
    for r in rows:
        n_pct = _strict_finite_float(r.get("N_pct"))
        if n_pct is not None and abs(n_pct - 100.0) < 0.5:
            des_rows.append(r)

    if not des_rows:
        return (
            RemoteGateVerdict(
                gate_id="G4_1_compressor_3d_cfd",
                status="REJECT",
                artifact_rel_path=rel,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"has_100pct_speedline": False}),
                live_metrics=MappingProxyType({}),
                reasons=("No valid 100% N design speedline rows found in cfd/compressor_map.csv",),
            ),
            {},
            None,
            None,
        )

    def _row_eta(r: Mapping[str, Any]) -> float:
        v = _strict_finite_float(r.get("eta_is_tt"))
        return v if v is not None else -1.0

    best = max(des_rows, key=_row_eta)

    # Audit worst-case mass balance & y+ across ALL rows (cannot hide blown-up off-design rows!)
    mbal_vals = [_strict_finite_float(r.get("mass_balance_err_pct")) for r in rows]
    yp_vals = [_strict_finite_float(r.get("y_plus_max")) for r in rows]
    mbal_worst = max((v for v in mbal_vals if v is not None), default=None)
    yp_worst = max((v for v in yp_vals if v is not None), default=None)
    any_missing_mbal = any(v is None or v < 0.0 for v in mbal_vals)
    any_missing_yp = any(v is None or v <= 0.0 for v in yp_vals)

    pr_tt = _strict_finite_float(best.get("PR_tt"))
    eta_tt = _strict_finite_float(best.get("eta_is_tt"))
    sm_cfd = _strict_finite_float(best.get("SM_cfd_pct"))
    m_exit = _strict_finite_float(best.get("M_exit"))
    alpha_exit = _strict_finite_float(best.get("alpha_exit_deg"))

    max_mbal_lim = min(HARD_MASS_BALANCE_ERR_MAX_PCT, float(g41_cfg["mass_balance_err_max_pct"]))
    max_yp_lim = min(HARD_YPLUS_MAX, float(g41_cfg["y_plus_max"]))

    checks: Dict[str, bool] = {
        "mass_bal_ok": (not any_missing_mbal) and (mbal_worst is not None) and (0.0 <= mbal_worst <= max_mbal_lim),
        "y_plus_ok": (not any_missing_yp) and (yp_worst is not None) and (0.0 < yp_worst <= max_yp_lim),
        "PR_ok": (pr_tt is not None) and (pr_tt >= float(g41_cfg["PR_tt_min"])),
        "eta_ok": (eta_tt is not None) and (eta_tt >= float(g41_cfg["eta_is_tt_min"])),
        "SM_cfd_ok": (sm_cfd is not None) and (sm_cfd >= float(g41_cfg["SM_cfd_min_pct"])),
        "M_exit_ok": (m_exit is not None) and (0.0 <= m_exit <= float(g41_cfg["M_exit_max"])),
        "alpha_exit_ok": (alpha_exit is not None) and (abs(alpha_exit) <= float(g41_cfg["alpha_exit_max_deg"])),
    }

    reasons: List[str] = []
    if not checks["mass_bal_ok"]:
        reasons.append(f"Compressor CFD mass_balance_err_pct={mbal_worst} exceeds <= {max_mbal_lim}%")
    if not checks["y_plus_ok"]:
        reasons.append(f"Compressor CFD y_plus_max={yp_worst} exceeds <= {max_yp_lim}")
    if not checks["PR_ok"]:
        reasons.append(f"PR_tt={pr_tt} < {g41_cfg['PR_tt_min']}")
    if not checks["eta_ok"]:
        reasons.append(f"eta_is_tt={eta_tt} < {g41_cfg['eta_is_tt_min']}")
    if not checks["SM_cfd_ok"]:
        reasons.append(f"SM_cfd_pct={sm_cfd} < {g41_cfg['SM_cfd_min_pct']}")
    if not checks["M_exit_ok"]:
        reasons.append(f"M_exit={m_exit} > {g41_cfg['M_exit_max']}")
    if not checks["alpha_exit_ok"]:
        reasons.append(f"alpha_exit_deg={alpha_exit} > {g41_cfg['alpha_exit_max_deg']}")

    metrics: Dict[str, Any] = {
        "mass_balance_err_pct": mbal_worst,
        "y_plus_max": yp_worst,
        "PR_tt": pr_tt,
        "eta_is_tt": eta_tt,
        "SM_cfd_pct": sm_cfd,
        "M_exit": m_exit,
        "alpha_exit_deg": alpha_exit,
    }

    updates: Dict[str, Any] = {}
    if mbal_worst is not None and mbal_worst >= 0.0:
        updates["cfd_mass_balance_err_pct"] = mbal_worst
    if yp_worst is not None and yp_worst > 0.0:
        updates["cfd_y_plus_actual"] = yp_worst
    if sm_cfd is not None:
        updates["SM_cfd_steady_pct"] = sm_cfd

    # Optional rich GATE-02-12 columns if emitted by remote SU2 post-processor (fail-closed if malformed!)
    raw_grid = best.get("grid_independence_delta_eta_pts")
    grid_d_eta = _strict_finite_float(raw_grid)
    if raw_grid is not None and str(raw_grid).strip() != "":
        if grid_d_eta is None or grid_d_eta < 0.0:
            checks["grid_independence_ok"] = False
            reasons.append(f"Malformed/non-finite grid_independence_delta_eta_pts={raw_grid!r}")
        else:
            updates["grid_independence_delta_eta_pts"] = grid_d_eta
            metrics["grid_independence_delta_eta_pts"] = grid_d_eta
            ok_grid = grid_d_eta <= float(g41_cfg["grid_independence_d_eta_max_pct"])
            checks["grid_independence_ok"] = ok_grid
            if not ok_grid:
                reasons.append(
                    f"grid_independence_delta_eta_pts={grid_d_eta} > {g41_cfg['grid_independence_d_eta_max_pct']}"
                )

    raw_tip = best.get("tip_clearance_modeled")
    tip_cl_mod = _parse_csv_bool(raw_tip)
    if raw_tip is not None and str(raw_tip).strip() != "":
        if tip_cl_mod is None:
            checks["tip_clearance_modeled_ok"] = False
            reasons.append(f"Malformed tip_clearance_modeled={raw_tip!r}")
        else:
            updates["tip_clearance_modeled"] = tip_cl_mod
            metrics["tip_clearance_modeled"] = tip_cl_mod
            checks["tip_clearance_modeled_ok"] = tip_cl_mod
            if not tip_cl_mod:
                reasons.append("tip_clearance_modeled is False (prohibited for open micro-impeller)")

    raw_urans = (
        best.get("cfd_urans_revolutions")
        if best.get("cfd_urans_revolutions") not in (None, "")
        else best.get("urans_revolutions")
    )
    urans_revs = _strict_finite_float(raw_urans)
    if raw_urans is not None and str(raw_urans).strip() != "":
        if urans_revs is None or urans_revs < 6.0:
            checks["urans_revolutions_ge_6"] = False
            reasons.append(
                f"GATE-02-12 / #007: cfd_urans_revolutions={raw_urans!r} must be >= 6 near-surge revolutions"
            )
            if urans_revs is not None and urans_revs >= 0.0:
                updates["cfd_urans_revolutions"] = urans_revs
                metrics["cfd_urans_revolutions"] = urans_revs
        else:
            checks["urans_revolutions_ge_6"] = True
            updates["cfd_urans_revolutions"] = urans_revs
            metrics["cfd_urans_revolutions"] = urans_revs

    passed = all(checks.values())
    if passed and grid_d_eta is not None and tip_cl_mod is True and urans_revs is not None and urans_revs >= 6.0:
        updates["cfd_run_completed"] = True
        updates["comp_map_3d_cfd_updated"] = True
    elif not passed:
        updates["cfd_run_completed"] = False

    return (
        RemoteGateVerdict(
            gate_id="G4_1_compressor_3d_cfd",
            status="PASS" if passed else "REJECT",
            artifact_rel_path=rel,
            artifact_present=True,
            artifact_sha256=sha,
            checks=MappingProxyType(checks),
            live_metrics=MappingProxyType(metrics),
            reasons=tuple(reasons),
        ),
        updates,
        mbal_worst,
        yp_worst,
    )


def _audit_cfd_json_gate(
    *,
    gate_id: str,
    rel_path: str,
    expected_desc: str,
    results_dir: Path,
    required_true_keys: Sequence[str],
    mass_keys: Sequence[str],
    yplus_keys: Sequence[str],
    extra_fn: Optional[Any] = None,
) -> Tuple[RemoteGateVerdict, Dict[str, Any], Optional[float], Optional[float]]:
    p = results_dir / rel_path
    if not p.is_file():
        return (
            RemoteGateVerdict(
                gate_id=gate_id,
                status="PENDING_3D_SOLVE",
                artifact_rel_path=rel_path,
                artifact_present=False,
                artifact_sha256=None,
                checks=MappingProxyType({}),
                live_metrics=MappingProxyType({}),
                reasons=(f"Awaiting {expected_desc}",),
            ),
            {},
            None,
            None,
        )

    sha = _sha256_file(p)
    data, err = _load_json_artifact(p)
    if err is not None or data is None:
        return (
            RemoteGateVerdict(
                gate_id=gate_id,
                status="REJECT",
                artifact_rel_path=rel_path,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"json_valid": False}),
                live_metrics=MappingProxyType({}),
                reasons=(err or "Unreadable JSON",),
            ),
            {},
            None,
            None,
        )

    checks: Dict[str, bool] = {}
    metrics: Dict[str, Any] = {}
    reasons: List[str] = []

    for k in required_true_keys:
        val = _strict_bool(data.get(k))
        ok = val is True
        checks[k] = ok
        if not ok:
            reasons.append(f"Contract flag '{k}' is not strictly True (got {data.get(k)!r})")

    # Mandatory CFD Forge (#060) live numeric quality checks (blocks boolean-only self-certification!)
    mbal = _first_finite_float(data, mass_keys)
    yp = _first_finite_float(data, yplus_keys)
    metrics["mass_balance_err_pct"] = mbal
    metrics["y_plus_max"] = yp

    mbal_ok = (mbal is not None) and (0.0 <= mbal <= HARD_MASS_BALANCE_ERR_MAX_PCT)
    yp_ok = (yp is not None) and (0.0 < yp <= HARD_YPLUS_MAX)
    checks["live_mass_balance_le_0_5pct"] = mbal_ok
    checks["live_y_plus_le_5_0"] = yp_ok
    if not mbal_ok:
        reasons.append(
            f"GATE-08-11 / #060: missing or failing live mass_balance_err_pct={mbal!r} (must be in [0, 0.5]%)"
        )
    if not yp_ok:
        reasons.append(
            f"GATE-08-11 / #060: missing or failing live y_plus_max={yp!r} (must be in (0, 5.0])"
        )

    updates: Dict[str, Any] = {}
    if extra_fn is not None:
        extra_fn(data, checks, metrics, reasons, updates)

    passed = all(checks.values())
    return (
        RemoteGateVerdict(
            gate_id=gate_id,
            status="PASS" if passed else "REJECT",
            artifact_rel_path=rel_path,
            artifact_present=True,
            artifact_sha256=sha,
            checks=MappingProxyType(checks),
            live_metrics=MappingProxyType(metrics),
            reasons=tuple(reasons),
        ),
        updates,
        mbal,
        yp,
    )


def _audit_g42_combustor(
    results_dir: Path,
) -> Tuple[RemoteGateVerdict, Dict[str, Any], Optional[float], Optional[float]]:
    def _extra(
        data: Mapping[str, Any],
        checks: Dict[str, bool],
        metrics: Dict[str, Any],
        reasons: List[str],
        updates: Dict[str, Any],
    ) -> None:
        m_err = _first_finite_float(data, ("comb_cfd_mass_err_pct", "mass_balance_err_pct"))
        e_err = _first_finite_float(data, ("comb_cfd_energy_err_pct", "energy_balance_err_pct"))
        otdf = _first_finite_float(data, ("comb_cfd_otdf_actual", "pattern_factor_otdf"))
        rtdf = _first_finite_float(data, ("comb_cfd_rtdf_actual", "pattern_factor_rtdf"))
        eta_b = _first_finite_float(data, ("comb_cfd_eta_b_actual", "eta_b_actual"))

        if m_err is not None and m_err >= 0.0:
            updates["comb_cfd_mass_err_pct"] = m_err
        if _key_has_nonnull_value(data, ("comb_cfd_energy_err_pct", "energy_balance_err_pct")):
            if e_err is None or e_err < 0.0:
                checks["energy_balance_le_1_0pct"] = False
                reasons.append("Malformed/non-finite comb_cfd_energy_err_pct")
            else:
                updates["comb_cfd_energy_err_pct"] = e_err
                metrics["comb_cfd_energy_err_pct"] = e_err
                ok_e = e_err <= 1.0
                checks["energy_balance_le_1_0pct"] = ok_e
                if not ok_e:
                    reasons.append(f"comb_cfd_energy_err_pct={e_err:.3f}% > 1.0%")
        if _key_has_nonnull_value(data, ("comb_cfd_otdf_actual", "pattern_factor_otdf")):
            if otdf is None or otdf < 0.0:
                checks["otdf_le_0_30"] = False
                reasons.append("Malformed/non-finite comb_cfd_otdf_actual")
            else:
                updates["comb_cfd_otdf_actual"] = otdf
                metrics["comb_cfd_otdf_actual"] = otdf
                ok_o = otdf <= 0.30
                checks["otdf_le_0_30"] = ok_o
                if not ok_o:
                    reasons.append(f"comb_cfd_otdf_actual={otdf:.3f} > 0.30")
        if _key_has_nonnull_value(data, ("comb_cfd_rtdf_actual", "pattern_factor_rtdf")):
            if rtdf is None or rtdf < 0.0:
                checks["rtdf_le_0_15"] = False
                reasons.append("Malformed/non-finite comb_cfd_rtdf_actual")
            else:
                updates["comb_cfd_rtdf_actual"] = rtdf
                metrics["comb_cfd_rtdf_actual"] = rtdf
                ok_r = rtdf <= 0.15
                checks["rtdf_le_0_15"] = ok_r
                if not ok_r:
                    reasons.append(f"comb_cfd_rtdf_actual={rtdf:.3f} > 0.15")
        if _key_has_nonnull_value(data, ("comb_cfd_eta_b_actual", "eta_b_actual")):
            if eta_b is None or eta_b <= 0.0 or eta_b > 1.0:
                checks["eta_b_ge_0_96"] = False
                reasons.append("Malformed/non-finite comb_cfd_eta_b_actual")
            else:
                updates["comb_cfd_eta_b_actual"] = eta_b
                metrics["comb_cfd_eta_b_actual"] = eta_b
                ok_eta = eta_b >= 0.96
                checks["eta_b_ge_0_96"] = ok_eta
                if not ok_eta:
                    reasons.append(f"comb_cfd_eta_b_actual={eta_b:.4f} < 0.96 (contradicts eta_b_ge_96pct)")

        if (
            all(checks.values())
            and m_err is not None
            and m_err <= 0.3
            and e_err is not None
            and otdf is not None
            and rtdf is not None
            and eta_b is not None
        ):
            updates["comb_cfd_run_completed"] = True

    return _audit_cfd_json_gate(
        gate_id="G4_2_combustor_3d_reacting_cfd",
        rel_path="cfd/combustor_report.json",
        expected_desc="OpenFOAM reactingFoam + P1 combustor report",
        results_dir=results_dir,
        required_true_keys=(
            "mass_energy_balance_pass",
            "dP_le_6pct",
            "eta_b_ge_96pct",
            "pattern_factor_le_035",
            "zero_flashback",
            "lbo_corners_stable",
        ),
        mass_keys=("mass_balance_err_pct", "comb_cfd_mass_err_pct"),
        yplus_keys=("y_plus_max", "y_plus_actual"),
        extra_fn=_extra,
    )


def _audit_g43_turbine(
    results_dir: Path,
) -> Tuple[RemoteGateVerdict, Dict[str, Any], Optional[float], Optional[float]]:
    def _extra(
        data: Mapping[str, Any],
        checks: Dict[str, bool],
        metrics: Dict[str, Any],
        reasons: List[str],
        updates: Dict[str, Any],
    ) -> None:
        m_err = _first_finite_float(data, ("turb_cfd_mass_err_pct", "mass_balance_err_pct"))
        yp = _first_finite_float(data, ("turb_cfd_y_plus_actual", "y_plus_max"))
        grid_d = _first_finite_float(data, ("turb_cfd_grid_delta_eta_pts", "grid_independence_delta_eta_pts"))
        ngv_err = _first_finite_float(data, ("turb_cfd_ngv_throat_err_pct", "ngv_throat_err_pct"))
        eta_t = _first_finite_float(data, ("turb_cfd_eta_t_is_actual", "eta_t_hot_actual"))
        tip_mod = _strict_bool(data.get("turb_cfd_tip_clearance_modeled"))
        fil_mod = _strict_bool(data.get("turb_cfd_fillet_modeled"))

        if m_err is not None and m_err >= 0.0:
            updates["turb_cfd_mass_err_pct"] = m_err
        if yp is not None and yp > 0.0:
            updates["turb_cfd_y_plus_actual"] = yp
        if _key_has_nonnull_value(data, ("turb_cfd_grid_delta_eta_pts", "grid_independence_delta_eta_pts")):
            if grid_d is None or grid_d < 0.0:
                checks["turb_grid_delta_eta_le_0_5"] = False
                reasons.append("Malformed/non-finite turb_cfd_grid_delta_eta_pts")
            else:
                updates["turb_cfd_grid_delta_eta_pts"] = grid_d
                metrics["turb_cfd_grid_delta_eta_pts"] = grid_d
                ok_g = grid_d <= 0.5
                checks["turb_grid_delta_eta_le_0_5"] = ok_g
                if not ok_g:
                    reasons.append(f"turb_cfd_grid_delta_eta_pts={grid_d:.3f} > 0.5")
        if _key_has_nonnull_value(data, ("turb_cfd_ngv_throat_err_pct", "ngv_throat_err_pct")):
            if ngv_err is None:
                checks["turb_ngv_throat_err_le_0_5pct"] = False
                reasons.append("Malformed/non-finite turb_cfd_ngv_throat_err_pct")
            else:
                updates["turb_cfd_ngv_throat_err_pct"] = abs(ngv_err)
                metrics["turb_cfd_ngv_throat_err_pct"] = abs(ngv_err)
                ok_ngv = abs(ngv_err) <= 0.5
                checks["turb_ngv_throat_err_le_0_5pct"] = ok_ngv
                if not ok_ngv:
                    reasons.append(f"turb_cfd_ngv_throat_err_pct={ngv_err:.3f}% > 0.5%")
        if _key_has_nonnull_value(data, ("turb_cfd_eta_t_is_actual", "eta_t_hot_actual")):
            if eta_t is None or eta_t <= 0.0 or eta_t > 1.0:
                checks["turb_eta_t_ge_0_83"] = False
                reasons.append("Malformed/non-finite turb_cfd_eta_t_is_actual")
            else:
                updates["turb_cfd_eta_t_is_actual"] = eta_t
                metrics["turb_cfd_eta_t_is_actual"] = eta_t
                ok_et = eta_t >= 0.83
                checks["turb_eta_t_ge_0_83"] = ok_et
                if not ok_et:
                    reasons.append(f"turb_cfd_eta_t_is_actual={eta_t:.4f} < 0.83 (contradicts eta_t_hot_ge_083)")
        if "turb_cfd_tip_clearance_modeled" in data and data["turb_cfd_tip_clearance_modeled"] is not None:
            if tip_mod is None or tip_mod is False:
                checks["turb_tip_clearance_modeled_ok"] = False
                reasons.append("turb_cfd_tip_clearance_modeled must be True (GATE-04-11)")
            else:
                checks["turb_tip_clearance_modeled_ok"] = True
            if tip_mod is not None:
                updates["turb_cfd_tip_clearance_modeled"] = tip_mod
        if "turb_cfd_fillet_modeled" in data and data["turb_cfd_fillet_modeled"] is not None:
            if fil_mod is None or fil_mod is False:
                checks["turb_fillet_modeled_ok"] = False
                reasons.append("turb_cfd_fillet_modeled is False or malformed (GATE-04-11)")
            else:
                checks["turb_fillet_modeled_ok"] = True
            if fil_mod is not None:
                updates["turb_cfd_fillet_modeled"] = fil_mod

        if (
            all(checks.values())
            and m_err is not None
            and m_err <= 0.3
            and yp is not None
            and yp <= 5.0
            and grid_d is not None
            and tip_mod is True
        ):
            updates["turb_cfd_run_completed"] = True

    return _audit_cfd_json_gate(
        gate_id="G4_3_turbine_3d_cfd_cht",
        rel_path="cfd/turbine_cht_report.json",
        expected_desc="SU2 + OpenFOAM chtMultiRegionFoam turbine CHT report",
        results_dir=results_dir,
        required_true_keys=(
            "ngv_flow_match_lt_1pct",
            "shaft_power_positive_all_corners",
            "eta_t_hot_ge_083",
            "rear_bearing_temp_lt_200C",
        ),
        mass_keys=("mass_balance_err_pct", "turb_cfd_mass_err_pct"),
        yplus_keys=("y_plus_max", "turb_cfd_y_plus_actual"),
        extra_fn=_extra,
    )


def _audit_g44_calculix_fea(
    results_dir: Path,
    g44_cfg: Mapping[str, Any],
) -> Tuple[RemoteGateVerdict, Dict[str, Any], bool, bool]:
    rel = "fea/structural_signoff.json"
    p = results_dir / rel
    if not p.is_file():
        return (
            RemoteGateVerdict(
                gate_id="G4_4_3d_fea_campbell_creep",
                status="PENDING_3D_SOLVE",
                artifact_rel_path=rel,
                artifact_present=False,
                artifact_sha256=None,
                checks=MappingProxyType({}),
                live_metrics=MappingProxyType({}),
                reasons=("Awaiting CalculiX 3D cyclic FEA + creep + inherent-strain signoff JSON",),
            ),
            {},
            False,
            False,
        )

    sha = _sha256_file(p)
    data, err = _load_json_artifact(p)
    if err is not None or data is None:
        return (
            RemoteGateVerdict(
                gate_id="G4_4_3d_fea_campbell_creep",
                status="REJECT",
                artifact_rel_path=rel,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"json_valid": False}),
                live_metrics=MappingProxyType({}),
                reasons=(err or "Unreadable JSON",),
            ),
            {},
            False,
            False,
        )

    checks: Dict[str, bool] = {}
    metrics: Dict[str, Any] = {}
    reasons: List[str] = []
    updates: Dict[str, Any] = {}

    req_flags = (
        "burst_ratio_ge_1_20",
        "goodman_hcf_ge_68_95_MPa",
        "campbell_eo_margin_ge_15pct",
        "creep_lmp_ge_15h",
        "zero_rub_107pct",
    )
    for k in req_flags:
        ok = _strict_bool(data.get(k)) is True
        checks[k] = ok
        if not ok:
            reasons.append(f"CalculiX 3D FEA flag '{k}' is not strictly True (got {data.get(k)!r})")

    # Material lock check: block IN718 on uncooled turbine rotor
    turb_mat = str(data.get("turbine_rotor_material", ""))
    in718_breach = bool(data.get("in718_used_on_turbine_rotor") is True or "718" in turb_mat)
    checks["in718_prohibition_verified"] = not in718_breach
    if in718_breach:
        reasons.append("GATE-08-04 violation: IN718 detected on uncooled turbine rotor in 3D FEA signoff")

    # Mandatory live numeric cross-checks (blocks boolean-only self-certification per CFD Forge #060!)
    burst_candidates: List[float] = []
    burst_malformed = False
    if _key_has_nonnull_value(data, ("fea3d_min_burst_ratio",)):
        b_top = _strict_finite_float(data.get("fea3d_min_burst_ratio"))
        if b_top is None:
            burst_malformed = True
        else:
            burst_candidates.append(b_top)
    for subk in ("turbine_blisk_3d", "impeller_block2_ti64_3d", "impeller_block1_al2618_90pct_3d"):
        sub = data.get(subk)
        if isinstance(sub, dict) and _key_has_nonnull_value(sub, ("burst_speed_ratio_3d",)):
            bv = _strict_finite_float(sub.get("burst_speed_ratio_3d"))
            if bv is None:
                burst_malformed = True
            else:
                burst_candidates.append(bv)
    min_burst = min(burst_candidates) if (burst_candidates and not burst_malformed) else None
    metrics["fea3d_min_burst_ratio"] = min_burst
    ok_b = (not burst_malformed) and (min_burst is not None) and (min_burst >= float(g44_cfg["burst_speed_ratio_min"]))
    checks["live_burst_ratio_ge_1_20"] = ok_b
    if min_burst is not None:
        updates["fea3d_min_burst_ratio"] = min_burst
    if not ok_b:
        reasons.append(
            f"GATE-08-11 / #060: missing, malformed, or failing live 3D FEA min burst ratio "
            f"{min_burst!r} < {g44_cfg['burst_speed_ratio_min']}"
        )

    goodman_candidates: List[float] = []
    goodman_malformed = False
    if _key_has_nonnull_value(data, ("fea3d_min_goodman_MPa",)):
        gv = _strict_finite_float(data.get("fea3d_min_goodman_MPa"))
        if gv is None:
            goodman_malformed = True
        else:
            goodman_candidates.append(gv)
    if isinstance(data.get("goodman_3d_allowable_MPa"), dict) and _key_has_nonnull_value(
        data["goodman_3d_allowable_MPa"], ("min_allowable_MPa",)
    ):
        gv2 = _strict_finite_float(data["goodman_3d_allowable_MPa"].get("min_allowable_MPa"))
        if gv2 is None:
            goodman_malformed = True
        else:
            goodman_candidates.append(gv2)
    goodman = min(goodman_candidates) if (goodman_candidates and not goodman_malformed) else None
    metrics["fea3d_min_goodman_MPa"] = goodman
    ok_g = (not goodman_malformed) and (goodman is not None) and (goodman >= float(g44_cfg["goodman_hcf_min_MPa"]))
    checks["live_goodman_ge_68_95_MPa"] = ok_g
    if goodman is not None:
        updates["fea3d_min_goodman_MPa"] = goodman
    if not ok_g:
        reasons.append(
            f"GATE-08-11 / #060: missing, malformed, or failing live 3D FEA Goodman HCF "
            f"{goodman!r} MPa < {g44_cfg['goodman_hcf_min_MPa']}"
        )

    camp_imp = _strict_finite_float(data.get("campbell_imp_eo_margin_pct"))
    camp_turb = _strict_finite_float(data.get("campbell_turb_eo_margin_pct"))
    camp_diff = _strict_finite_float(data.get("campbell_diffuser_eo_margin_pct"))
    camp_min_req = float(g44_cfg["campbell_eo_margin_min_pct"])
    live_campbell_samples: List[float] = []
    campbell_malformed = False

    for nm, val in (
        ("campbell_imp_eo_margin_pct", camp_imp),
        ("campbell_turb_eo_margin_pct", camp_turb),
        ("campbell_diffuser_eo_margin_pct", camp_diff),
    ):
        if _key_has_nonnull_value(data, (nm,)):
            if val is None:
                campbell_malformed = True
                checks[f"live_{nm}_ge_15pct"] = False
                reasons.append(f"Malformed/non-finite live 3D Campbell {nm}")
            else:
                live_campbell_samples.append(val)
                metrics[nm] = val
                updates[nm] = val
                ok_c = val >= camp_min_req
                checks[f"live_{nm}_ge_15pct"] = ok_c
                if not ok_c:
                    reasons.append(f"Live 3D Campbell {nm}={val:.2f}% < {camp_min_req}%")

    # Also cross-check nested Campbell EO margins from fea/calculix/run_3d_fea_pipeline.py
    tb_sub = data.get("turbine_blisk_3d")
    if isinstance(tb_sub, dict):
        for nested_k in ("margin_vs_23EO_NGV_pct", "margin_vs_12EO_Vaporizer_pct"):
            if _key_has_nonnull_value(tb_sub, (nested_k,)):
                nv = _strict_finite_float(tb_sub.get(nested_k))
                if nv is None:
                    campbell_malformed = True
                    checks[f"live_{nested_k}_ge_15pct"] = False
                    reasons.append(f"Malformed/non-finite nested Campbell {nested_k}")
                else:
                    live_campbell_samples.append(nv)
                    metrics[nested_k] = nv
                    ok_nc = nv >= camp_min_req
                    checks[f"live_{nested_k}_ge_15pct"] = ok_nc
                    if not ok_nc:
                        reasons.append(f"Live 3D Campbell {nested_k}={nv:.2f}% < {camp_min_req}%")

    if not live_campbell_samples or campbell_malformed:
        checks["live_campbell_eo_margin_present_ge_15pct"] = False
        if not live_campbell_samples:
            reasons.append("GATE-08-11 / #060: missing live numeric 3D Campbell EO margin values")

    # Optional separate or embedded CalculiX 3D Inherent Strain + MSSI crack index report (GATE-07-09)
    inh_data: Mapping[str, Any] = data
    inh_path = results_dir / "fea" / "inherent_strain_report.json"
    if inh_path.is_file():
        inh_loaded, inh_err = _load_json_artifact(inh_path)
        if inh_err is not None or inh_loaded is None:
            checks["inherent_strain_json_valid"] = False
            reasons.append(inh_err or "Corrupt inherent_strain_report.json")
        else:
            inh_data = {**data, **inh_loaded}

    mssi = _first_finite_float(inh_data, ("pato_crack_index_mssi_max", "mssi_max"))
    inh_flag = _strict_bool(inh_data.get("calculix_3d_inherent_strain_verified"))
    if inh_flag is None:
        inh_flag = _strict_bool(inh_data.get("inherent_strain_verified"))
    if _key_has_nonnull_value(inh_data, ("pato_crack_index_mssi_max", "mssi_max")):
        if mssi is None:
            checks["pato_mssi_lt_1_0"] = False
            reasons.append("Malformed/non-finite pato_crack_index_mssi_max")
        else:
            metrics["pato_crack_index_mssi_max"] = mssi
            updates["pato_crack_index_mssi_max"] = mssi
            ok_mssi = 0.0 <= mssi < 1.0
            checks["pato_mssi_lt_1_0"] = ok_mssi
            if not ok_mssi:
                reasons.append(f"CalculiX inherent-strain crack index MSSI={mssi:.3f} >= 1.0 (GATE-07-09)")
    elif inh_flag is True:
        checks["pato_mssi_lt_1_0"] = False
        reasons.append("Inherent strain self-certified True without live numeric pato_crack_index_mssi_max (< 1.0)")

    c3d10_ok = _strict_bool(data.get("fea3d_c3d10_node_order_verified"))
    hoop_ok = _strict_bool(data.get("fea3d_hoop_area_weighted"))
    if "fea3d_c3d10_node_order_verified" in data and data["fea3d_c3d10_node_order_verified"] is not None:
        checks["fea3d_c3d10_node_order_verified"] = c3d10_ok is True
        if c3d10_ok is not True:
            reasons.append("fea3d_c3d10_node_order_verified must be strictly True (GATE-05-12)")
        if c3d10_ok is not None:
            updates["fea3d_c3d10_node_order_verified"] = c3d10_ok
    if "fea3d_hoop_area_weighted" in data and data["fea3d_hoop_area_weighted"] is not None:
        checks["fea3d_hoop_area_weighted"] = hoop_ok is True
        if hoop_ok is not True:
            reasons.append("fea3d_hoop_area_weighted must be strictly True (GATE-05-12)")
        if hoop_ok is not None:
            updates["fea3d_hoop_area_weighted"] = hoop_ok

    passed = all(checks.values())
    inherent_verified = bool(passed and inh_flag is True and mssi is not None and 0.0 <= mssi < 1.0)
    fea3d_completed = bool(
        passed
        and (c3d10_ok is True)
        and (hoop_ok is True)
        and min_burst is not None
        and goodman is not None
        and camp_imp is not None
        and camp_turb is not None
        and camp_diff is not None
    )
    updates["calculix_3d_inherent_strain_verified"] = inherent_verified
    updates["remote_3d_fea_completed"] = fea3d_completed
    if passed and data.get("creep_lmp_ge_15h") is True:
        updates["lmp_creep_data_verified"] = True

    return (
        RemoteGateVerdict(
            gate_id="G4_4_3d_fea_campbell_creep",
            status="PASS" if passed else "REJECT",
            artifact_rel_path=rel,
            artifact_present=True,
            artifact_sha256=sha,
            checks=MappingProxyType(checks),
            live_metrics=MappingProxyType(metrics),
            reasons=tuple(reasons),
        ),
        updates,
        fea3d_completed,
        inherent_verified,
    )


def _audit_g45_ross(results_dir: Path) -> Tuple[RemoteGateVerdict, Dict[str, Any], bool]:
    rel = "fea/rotor_campbell_ross.json"
    p = results_dir / rel
    if not p.is_file():
        return (
            RemoteGateVerdict(
                gate_id="G4_5_ross_timoshenko",
                status="PENDING_3D_SOLVE",
                artifact_rel_path=rel,
                artifact_present=False,
                artifact_sha256=None,
                checks=MappingProxyType({}),
                live_metrics=MappingProxyType({}),
                reasons=("Awaiting Python ROSS Timoshenko rotordynamics JSON",),
            ),
            {},
            False,
        )

    sha = _sha256_file(p)
    data, err = _load_json_artifact(p)
    if err is not None or data is None:
        return (
            RemoteGateVerdict(
                gate_id="G4_5_ross_timoshenko",
                status="REJECT",
                artifact_rel_path=rel,
                artifact_present=True,
                artifact_sha256=sha,
                checks=MappingProxyType({"json_valid": False}),
                live_metrics=MappingProxyType({}),
                reasons=(err or "Unreadable JSON",),
            ),
            {},
            False,
        )

    checks: Dict[str, bool] = {}
    metrics: Dict[str, Any] = {}
    reasons: List[str] = []
    updates: Dict[str, Any] = {}

    req_flags = (
        "bending_margin_ge_20pct",
        "rigid_margin_ge_20pct",
        "log_dec_gt_0_1",
        "iso1940_g25_pp_le_15um",
        "gate_G4_5_pass",
    )
    for k in req_flags:
        ok = _strict_bool(data.get(k)) is True
        checks[k] = ok
        if not ok:
            reasons.append(f"ROSS contract flag '{k}' is not strictly True (got {data.get(k)!r})")

    # Extract live ROSS numeric metrics from BOTH top-level summary AND ALL `mount_sweep` entries
    # (worst-case across every mount prevents forged top-level summaries or missing/NaN mounts!)
    rigid_vals: List[float] = []
    bend_vals: List[float] = []
    ld_vals: List[float] = []
    pp_vals: List[float] = []
    ross_malformed = False

    for k_top, bucket in (
        ("ross_min_rigid_margin_pct", rigid_vals),
        ("ross_min_bending_margin_pct", bend_vals),
        ("ross_min_log_dec_107pct", ld_vals),
        ("ross_max_op_pp_G25_um", pp_vals),
    ):
        if _key_has_nonnull_value(data, (k_top,)):
            v_top = _strict_finite_float(data.get(k_top))
            if v_top is None:
                ross_malformed = True
                reasons.append(f"Malformed/non-finite ROSS top-level metric '{k_top}'")
            else:
                bucket.append(v_top)

    ms = data.get("mount_sweep")
    if ms is not None:
        if not isinstance(ms, dict) or not ms:
            ross_malformed = True
            checks["mount_sweep_complete"] = False
            reasons.append("ROSS mount_sweep is empty or malformed")
        else:
            all_mounts_ok = True
            for mk, mv in ms.items():
                if not isinstance(mv, dict):
                    all_mounts_ok = False
                    reasons.append(f"ROSS mount_sweep[{mk!r}] is not an object")
                    continue
                vr = _strict_finite_float(mv.get("margin_rigid_below_70pct_N_pct"))
                vb = _strict_finite_float(mv.get("margin_bending_above_107pct_N_pct"))
                vl = _strict_finite_float(mv.get("min_log_dec_at_107pct"))
                vp = _strict_finite_float(mv.get("max_op_70_107pct_pp_G2_5_um"))
                if any(x is None for x in (vr, vb, vl, vp)):
                    all_mounts_ok = False
                    reasons.append(f"ROSS mount_sweep[{mk!r}] has missing or non-finite rotordynamics metric(s)")
                else:
                    assert vr is not None and vb is not None and vl is not None and vp is not None
                    rigid_vals.append(vr)
                    bend_vals.append(vb)
                    ld_vals.append(vl)
                    pp_vals.append(vp)
            checks["mount_sweep_complete"] = all_mounts_ok
            if not all_mounts_ok:
                ross_malformed = True

    b1 = data.get("block1_JE180A_al2618_nominal")
    if isinstance(b1, dict) and "block1_ross_pass" in b1 and b1["block1_ross_pass"] is not None:
        b1_ok = _strict_bool(b1.get("block1_ross_pass")) is True
        checks["block1_ross_pass"] = b1_ok
        if not b1_ok:
            reasons.append("ROSS block1_JE180A_al2618_nominal.block1_ross_pass is not strictly True")

    rigid_m = min(rigid_vals) if rigid_vals else None
    bend_m = min(bend_vals) if bend_vals else None
    log_dec = min(ld_vals) if ld_vals else None
    op_pp = max(pp_vals) if pp_vals else None

    metrics["ross_min_rigid_margin_pct"] = rigid_m
    metrics["ross_min_bending_margin_pct"] = bend_m
    metrics["ross_min_log_dec_107pct"] = log_dec
    metrics["ross_max_op_pp_G25_um"] = op_pp

    # Live numeric verification prevents forged boolean-only ROSS reports!
    checks["live_rigid_margin_ge_20pct"] = (not ross_malformed) and (rigid_m is not None) and (rigid_m >= 20.0)
    checks["live_bending_margin_ge_20pct"] = (not ross_malformed) and (bend_m is not None) and (bend_m >= 20.0)
    checks["live_log_dec_gt_0_1"] = (not ross_malformed) and (log_dec is not None) and (log_dec > 0.10)
    checks["live_op_pp_le_15um"] = (not ross_malformed) and (op_pp is not None) and (0.0 < op_pp <= 15.0)

    if not checks["live_rigid_margin_ge_20pct"]:
        reasons.append(f"Live ROSS rigid margin={rigid_m!r}% < 20.0%")
    if not checks["live_bending_margin_ge_20pct"]:
        reasons.append(f"Live ROSS bending margin={bend_m!r}% < 20.0%")
    if not checks["live_log_dec_gt_0_1"]:
        reasons.append(f"Live ROSS log_dec={log_dec!r} <= 0.10")
    if not checks["live_op_pp_le_15um"]:
        reasons.append(f"Live ROSS ISO1940 G2.5 p-p={op_pp!r} um > 15.0 um")

    if rigid_m is not None:
        updates["ross_min_rigid_margin_pct"] = rigid_m
    if bend_m is not None:
        updates["ross_min_bending_margin_pct"] = bend_m
    if log_dec is not None:
        updates["ross_min_log_dec_107pct"] = log_dec
    if op_pp is not None:
        updates["ross_max_op_pp_G25_um"] = op_pp

    passed = all(checks.values())
    updates["remote_ross_completed"] = passed

    return (
        RemoteGateVerdict(
            gate_id="G4_5_ross_timoshenko",
            status="PASS" if passed else "REJECT",
            artifact_rel_path=rel,
            artifact_present=True,
            artifact_sha256=sha,
            checks=MappingProxyType(checks),
            live_metrics=MappingProxyType(metrics),
            reasons=tuple(reasons),
        ),
        updates,
        passed,
    )


def _audit_g51_inlet_nozzle(
    results_dir: Path,
) -> Tuple[RemoteGateVerdict, Dict[str, Any], Optional[float], Optional[float]]:
    def _extra(
        data: Mapping[str, Any],
        checks: Dict[str, bool],
        metrics: Dict[str, Any],
        reasons: List[str],
        updates: Dict[str, Any],
    ) -> None:
        if _key_has_nonnull_value(data, ("nozzle_Cj", "nozzle_thrust_coeff_Cj")):
            cj = _first_finite_float(data, ("nozzle_Cj", "nozzle_thrust_coeff_Cj"))
            if cj is None or cj < 0.96 or cj > 1.05:
                checks["live_nozzle_Cj_ge_096"] = False
                reasons.append(f"Live nozzle_Cj={cj!r} fails >= 0.96 contract")
            else:
                checks["live_nozzle_Cj_ge_096"] = True
                metrics["nozzle_Cj"] = cj
        if _key_has_nonnull_value(data, ("sls_thrust_N",)):
            f_sls = _strict_finite_float(data.get("sls_thrust_N"))
            if f_sls is None or not (670.0 <= f_sls <= 890.0):
                checks["live_sls_thrust_in_670_890N"] = False
                reasons.append(f"Live sls_thrust_N={f_sls!r} outside [670, 890] N")
            else:
                checks["live_sls_thrust_in_670_890N"] = True
                metrics["sls_thrust_N"] = f_sls
        updates["s_duct_3d_cfd_verified"] = all(checks.values())

    return _audit_cfd_json_gate(
        gate_id="G5_1_inlet_nozzle_3d_cfd",
        rel_path="cfd/inlet_nozzle_report.json",
        expected_desc="OpenFOAM Wellborn S-duct + Convergent Nozzle 3D CFD report",
        results_dir=results_dir,
        required_true_keys=(
            "wellborn_benchmark_validated",
            "pi_d_pass",
            "nozzle_Cj_ge_096",
            "sls_thrust_in_670_890N",
        ),
        mass_keys=("mass_balance_err_pct", "inlet_nozzle_mass_err_pct"),
        yplus_keys=("y_plus_max", "y_plus_actual"),
        extra_fn=_extra,
    )


def audit_3d_contracts(
    results_dir: Path,
    *,
    contracts_yaml: Optional[Path] = None,
    repo_root: Optional[Path] = None,
    audit_ledger: Optional[AuditLedger] = None,
    state_sha256_for_ledger: Optional[str] = None,
) -> ContractAuditReport:
    """Run deterministic CFD Forge (#060) audit across all 7 remote 3D solver contract gates."""
    res_dir = Path(results_dir).resolve()
    contracts = _load_contracts_yaml(contracts_yaml, repo_root)
    g41_cfg = contracts["gates"]["G4_1_compressor_cfd"]
    g44_cfg = contracts["gates"]["G4_4_structural_fea"]

    verdicts: Dict[str, RemoteGateVerdict] = {}
    state_updates: Dict[str, Any] = {}
    cfd_mbal_samples: List[float] = []
    cfd_yplus_samples: List[float] = []

    # 1. G3.1 STEP BRepCheck
    v31, u31 = _audit_g31_step(res_dir)
    verdicts[v31.gate_id] = v31
    state_updates.update(u31)

    # 2. G4.1 Compressor 3D CFD (SU2)
    v41, u41, mb41, yp41 = _audit_g41_compressor(res_dir, g41_cfg)
    verdicts[v41.gate_id] = v41
    state_updates.update(u41)
    if mb41 is not None:
        cfd_mbal_samples.append(mb41)
    if yp41 is not None:
        cfd_yplus_samples.append(yp41)

    # 3. G4.2 Combustor 3D Reacting CFD (OpenFOAM)
    v42, u42, mb42, yp42 = _audit_g42_combustor(res_dir)
    verdicts[v42.gate_id] = v42
    state_updates.update(u42)
    if mb42 is not None:
        cfd_mbal_samples.append(mb42)
    if yp42 is not None:
        cfd_yplus_samples.append(yp42)

    # 4. G4.3 Turbine 3D CFD + CHT (SU2 + OpenFOAM)
    v43, u43, mb43, yp43 = _audit_g43_turbine(res_dir)
    verdicts[v43.gate_id] = v43
    state_updates.update(u43)
    if mb43 is not None:
        cfd_mbal_samples.append(mb43)
    if yp43 is not None:
        cfd_yplus_samples.append(yp43)

    # 5. G4.4 CalculiX 3D Cyclic FEA + Creep + Inherent Strain
    v44, u44, fea3d_done, inh_done = _audit_g44_calculix_fea(res_dir, g44_cfg)
    verdicts[v44.gate_id] = v44
    state_updates.update(u44)

    # 6. G4.5 ROSS Timoshenko Rotordynamics
    v45, u45, ross_done = _audit_g45_ross(res_dir)
    verdicts[v45.gate_id] = v45
    state_updates.update(u45)

    # 7. G5.1 Inlet S-Duct + Convergent Nozzle 3D CFD (OpenFOAM)
    v51, u51, mb51, yp51 = _audit_g51_inlet_nozzle(res_dir)
    verdicts[v51.gate_id] = v51
    state_updates.update(u51)
    if mb51 is not None:
        cfd_mbal_samples.append(mb51)
    if yp51 is not None:
        cfd_yplus_samples.append(yp51)

    queue_count = len(REMOTE_3D_GATE_IDS)
    passed_count = sum(1 for v in verdicts.values() if v.status == "PASS")
    pending_count = sum(1 for v in verdicts.values() if v.status == "PENDING_3D_SOLVE")
    rejected_count = sum(1 for v in verdicts.values() if v.status == "REJECT")

    cfd_mbal_max = max(cfd_mbal_samples) if cfd_mbal_samples else None
    cfd_yplus_max = max(cfd_yplus_samples) if cfd_yplus_samples else None

    state_updates["remote_3d_job_queue_count"] = queue_count
    state_updates["remote_3d_gates_passed_count"] = passed_count
    state_updates["remote_3d_gates_pending_count"] = pending_count
    state_updates["remote_cfd_mass_balance_err_max_pct"] = cfd_mbal_max
    state_updates["remote_cfd_yplus_max"] = cfd_yplus_max
    state_updates["remote_ross_completed"] = ross_done
    state_updates["remote_3d_fea_completed"] = fea3d_done
    state_updates["calculix_3d_inherent_strain_verified"] = inh_done

    cfd_metrics_bad = (
        (cfd_mbal_max is not None and cfd_mbal_max > HARD_MASS_BALANCE_ERR_MAX_PCT)
        or (cfd_yplus_max is not None and cfd_yplus_max > HARD_YPLUS_MAX)
    )
    if rejected_count > 0 or cfd_metrics_bad:
        overall_contract = "REJECT"
    elif pending_count > 0:
        overall_contract = "PENDING_3D_SOLVE"
    else:
        overall_contract = "PASS_3D_ALL_7"

    digest_body = {
        "overall_contract_verdict": overall_contract,
        "statuses": [(gid, verdicts[gid].status, verdicts[gid].artifact_sha256) for gid in REMOTE_3D_GATE_IDS],
        "cfd_mass_balance_err_max_pct": cfd_mbal_max,
        "cfd_yplus_max": cfd_yplus_max,
        "remote_ross_completed": ross_done,
        "calculix_3d_inherent_strain_verified": inh_done,
    }
    audit_sha = hashlib.sha256(
        json.dumps(digest_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    report = ContractAuditReport(
        results_dir=res_dir,
        gates=MappingProxyType({gid: verdicts[gid] for gid in REMOTE_3D_GATE_IDS}),
        queue_count=queue_count,
        passed_count=passed_count,
        pending_count=pending_count,
        rejected_count=rejected_count,
        cfd_mass_balance_err_max_pct=cfd_mbal_max,
        cfd_yplus_max=cfd_yplus_max,
        remote_ross_completed=ross_done,
        remote_3d_fea_completed=fea3d_done,
        calculix_3d_inherent_strain_verified=inh_done,
        state_updates=MappingProxyType(state_updates),
        overall_contract_verdict=overall_contract,
        audit_sha256=audit_sha,
    )

    if audit_ledger is not None:
        audit_ledger.record(
            "REMOTE_3D_CONTRACT_AUDIT",
            {
                "overall_contract_verdict": overall_contract,
                "passed_count": passed_count,
                "pending_count": pending_count,
                "rejected_count": rejected_count,
                "cfd_mass_balance_err_max_pct": cfd_mbal_max,
                "cfd_yplus_max": cfd_yplus_max,
                "remote_ross_completed": ross_done,
                "remote_3d_fea_completed": fea3d_done,
                "calculix_3d_inherent_strain_verified": inh_done,
                "gate_statuses": {gid: verdicts[gid].status for gid in REMOTE_3D_GATE_IDS},
                "audit_sha256": audit_sha,
            },
            actor="deterministic_contract_auditor",
            state_sha256=state_sha256_for_ledger,
        )

    return report


def audit_3d_contracts_v2(imported, receipt):
    from .audit_v2 import audit_3d_contracts_v2 as audit
    return audit(imported, receipt)


def apply_contract_audit_to_state(
    state: DesignState,
    report: ContractAuditReport,
    *,
    graph: MasterGraph,
    provenance: str = "remote_3d_contract_audit",
) -> DesignState:
    """Apply deterministic 3D contract audit findings onto an immutable DesignState.

    NEVER modifies Design Freeze HITL flags, HIL/Build Plate #0 flags, or safety locks.
    """
    updates: Dict[str, Any] = {}
    if state.auxiliary_context.get("design_mode") == "blank_sheet":
        if not report.job_identity:
            raise ContractAuditError("legacy_evidence cannot verify BLANK_SHEET")
        from ..core.parameter_provenance import compute_input_contract_sha256
        if (report.job_identity["physics_sha256"] != compute_design_physics_sha256(state, graph)
                or report.job_identity.get("input_contract_sha256") != compute_input_contract_sha256(state)
                or report.rejected_count):
            raise ContractAuditError("STALE or rejected V2 evidence")
        # Replace the previous job's measurements. Preserve independent HIL and QA evidence.
        from ..core.ast_gate_engine import build_3d_invalidation_updates
        defaults = build_3d_invalidation_updates(state, graph)
        previous = state.auxiliary_context.get("remote_3d_contract_audit") or {}
        if previous and previous.get("verified_design_physics_sha256") != report.job_identity["physics_sha256"]:
            # A new dispatch may not re-validate coupon/HIL readings from an older design.
            updates.update(defaults)
        for key in defaults:
            if key.startswith(("cfd_", "comb_cfd_", "turb_cfd_", "campbell_", "fea3d_", "ross_",
                               "calculix_", "pato_", "lmp_creep_", "grid_independence_",
                               "SM_cfd_", "comp_map_3d_", "tip_clearance_modeled")):
                updates[key] = defaults[key]
    for k, v in report.state_updates.items():
        if k in graph.parameters:
            updates[k] = v
    # Any newly imported 3D evidence invalidates prior Design Freeze request/signature (prevents stale sign-off!)
    updates["design_freeze_hitl_signoff_requested"] = False
    updates["design_freeze_engineer_signed"] = False

    # Preserve honest TRL progression: 3D verification without Design Freeze cannot exceed TRL 4
    cur_trl = int(state["system_tr_level_current"] or 3)
    if report.overall_contract_verdict == "PASS_3D_ALL_7" and cur_trl < 4:
        updates["system_tr_level_current"] = 4
    elif report.overall_contract_verdict != "PASS_3D_ALL_7" and cur_trl > 3:
        updates["system_tr_level_current"] = 3

    audit_payload = report.to_dict()
    audit_payload["verified_design_physics_sha256"] = compute_design_physics_sha256(state, graph)

    return state.with_updates(
        updates,
        graph=graph,
        aux_updates={"remote_3d_contract_audit": audit_payload, "invalidated_verification_sha256": None},
        provenance=provenance,
        validate_ranges=False,  # Allow bad live CFD metrics (e.g. y+=20, mbal=2%) to trip GATE-08-11 FAIL
    )


def evaluate_design_freeze_readiness(
    state: DesignState,
    gate_report: GateReport,
    *, graph: Optional[MasterGraph] = None,
) -> DesignFreezeReadiness:
    """Inspect every GATE-08-14 prerequisite and return an explicit missing-item checklist."""
    missing: List[str] = []

    non_freeze_hb_failed = [
        r.gate_id
        for r in gate_report.failed_hard_blocks()
        if r.gate_id != "GATE-08-14"
    ]
    if non_freeze_hb_failed:
        missing.append(f"Failed HARD_BLOCK gates ({len(non_freeze_hb_failed)}): {', '.join(non_freeze_hb_failed[:6])}")

    audit_ctx = state.auxiliary_context.get("remote_3d_contract_audit")
    if state.auxiliary_context.get("design_mode") == "blank_sheet" and not (
            isinstance(audit_ctx, Mapping) and audit_ctx.get("evidence_kind") == "job_v2"
            and audit_ctx.get("job_identity")):
        missing.append("Missing BLANK_SHEET JobIdentity V2")
    if isinstance(audit_ctx, Mapping) and int(audit_ctx.get("rejected_count", 0)) > 0:
        missing.append(f"Rejected 3D contract gates ({int(audit_ctx['rejected_count'])})")

    if state["remote_dispatch_hitl_approved"] is not True:
        version = "v2.0" if state.auxiliary_context.get("design_mode") == "blank_sheet" else "v1.0"
        missing.append(f"HITL #2 remote_dispatch_hitl_approved == True (Export Job Bundle {version})")

    queue = int(state["remote_3d_job_queue_count"] or 0)
    passed = int(state["remote_3d_gates_passed_count"] or 0)
    pending = int(state["remote_3d_gates_pending_count"] or 0)
    if queue < 1 or pending > 0 or passed != queue:
        missing.append(f"All 3D gates must PASS with 0 pending (currently {passed}/{queue} PASS, {pending} PENDING)")

    mbal = state["remote_cfd_mass_balance_err_max_pct"]
    yp = state["remote_cfd_yplus_max"]
    if mbal is None or float(mbal) > HARD_MASS_BALANCE_ERR_MAX_PCT:
        missing.append(f"Live 3D CFD mass_balance <= 0.5% (currently {mbal!r})")
    if yp is None or float(yp) > HARD_YPLUS_MAX:
        missing.append(f"Live 3D CFD y+ <= 5.0 (currently {yp!r})")
    if state["remote_ross_completed"] is not True:
        missing.append("ROSS Timoshenko rotordynamics verified (remote_ross_completed == True)")
    if state["calculix_3d_inherent_strain_verified"] is not True:
        missing.append("CalculiX 3D Inherent Strain verified (calculix_3d_inherent_strain_verified == True)")
    if state["hil_verification_completed"] is not True:
        missing.append("FADEC Hardware-in-the-Loop verified (hil_verification_completed == True)")
    if state["qa_build_plate_zero_qualified"] is not True:
        missing.append("LPBF Build Plate #0 qualified (qa_build_plate_zero_qualified == True)")

    verification = evaluate_verification_status(state, gate_report, graph or default_verification_graph())
    missing.extend(verification.technical_blockers)
    ready = len(missing) == 0
    summary = (
        "All GATE-08-14 technical prerequisites satisfied; ready for Human Engineer Design Freeze signature."
        if ready
        else f"Design Freeze blocked ({len(missing)} prerequisite(s) incomplete): " + "; ".join(missing)
    )
    return DesignFreezeReadiness(ready=ready, missing_requirements=tuple(missing), summary=summary)


def apply_design_freeze_hitl(
    state: DesignState,
    *,
    graph: MasterGraph,
    gate_engine: ASTGateEngine,
    engineer_id: str,
    signed: bool = True,
    decision_note: str = "",
    qa_hil_evidence: Optional[Mapping[str, Any]] = None,
    audit_ledger: Optional[AuditLedger] = None,
) -> Tuple[DesignState, GateReport, DesignFreezeReadiness]:
    """Attempt Human Engineer HITL #3 Design Freeze Sign-Off (GATE-08-14).

    Transitions `PENDING_3D_SOLVE -> ACCEPT` ONLY when all 102/102 HARD_BLOCK gates,
    7/7 remote 3D solver gates, live CFD metrics, ROSS, CalculiX Inherent Strain, HIL,
    Build Plate #0, and verified human engineer signature are simultaneously satisfied.
    """
    valid_eng = validate_human_engineer_id(engineer_id, context="Design Freeze HITL (GATE-08-14)")

    updates: Dict[str, Any] = {}
    if qa_hil_evidence is not None:
        nullable_names = _discover_gate_nullable_params(graph)
        for k, v in qa_hil_evidence.items():
            if k not in DESIGN_FREEZE_QA_HIL_ALLOWLIST:
                raise ContractAuditError(
                    f"Parameter '{k}' is not permitted inside qa_hil_evidence "
                    "(only allowlisted HIL / Build Plate #0 QA parameters allowed)"
                )
            if k not in graph.parameters:
                raise ContractAuditError(f"Unknown parameter '{k}' inside qa_hil_evidence")
            err_v = _validate_single_value(
                graph.parameters[k],
                v,
                nullable_names=nullable_names,
                validate_ranges=True,
            )
            if err_v is not None:
                raise ContractAuditError(
                    f"Invalid/out-of-range qa_hil_evidence for '{k}': {err_v}"
                )
            updates[k] = v

    updates["design_freeze_hitl_signoff_requested"] = True
    updates["design_freeze_engineer_signed"] = bool(signed)

    cand_state = state.with_updates(
        updates,
        graph=graph,
        provenance=f"design_freeze_hitl:{valid_eng}",
        validate_ranges=False,
    )
    report = gate_engine.evaluate_all(cand_state)
    readiness = evaluate_design_freeze_readiness(cand_state, report, graph=graph)

    # An attempted signature cannot persist when only the legacy AST passes.
    if not readiness.ready and cand_state["design_freeze_engineer_signed"]:
        cand_state = cand_state.with_updates(
            {"design_freeze_engineer_signed": False}, graph=graph,
            provenance="design_freeze_evidence_blocked", validate_ranges=False,
        )
        report = gate_engine.evaluate_all(cand_state)
    if readiness.ready and report.overall_verdict == "ACCEPT":
        # Upgrade TRL to 6 on genuine verified Design Freeze so GATE-08-15 clears honestly
        if int(cand_state["system_tr_level_current"] or 3) < 6:
            cand_state = cand_state.with_updates(
                {"system_tr_level_current": 6},
                graph=graph,
                provenance=f"design_freeze_hitl_trl6:{valid_eng}",
                validate_ranges=False,
            )
            report = gate_engine.evaluate_all(cand_state)
            readiness = evaluate_design_freeze_readiness(cand_state, report, graph=graph)
    elif int(cand_state["system_tr_level_current"] or 3) >= 5:
        # Never leave TRL >= 5/6 if Design Freeze sign-off was rejected or revoked
        audit_ctx = cand_state.auxiliary_context.get("remote_3d_contract_audit")
        all7_ok = isinstance(audit_ctx, Mapping) and str(audit_ctx.get("overall_contract_verdict")) == "PASS_3D_ALL_7"
        cand_state = cand_state.with_updates(
            {"system_tr_level_current": 4 if all7_ok else 3},
            graph=graph,
            provenance=f"design_freeze_hitl_trl_downgrade:{valid_eng}",
            validate_ranges=False,
        )
        report = gate_engine.evaluate_all(cand_state)
        readiness = evaluate_design_freeze_readiness(cand_state, report, graph=graph)

    if audit_ledger is not None:
        ev_type = (
            "DESIGN_FREEZE_HITL_ACCEPTED"
            if report.overall_verdict == "ACCEPT"
            else "DESIGN_FREEZE_HITL_REJECTED"
        )
        audit_ledger.record(
            ev_type,
            {
                "engineer_id": valid_eng,
                "signed": bool(signed),
                "cae_audit_sha256": (cand_state.auxiliary_context.get("remote_3d_contract_audit") or {}).get("audit_sha256"),
                "decision_note": str(decision_note or "").strip(),
                "overall_verdict": report.overall_verdict,
                "gate_08_14_status": report.by_id("GATE-08-14").status,
                "hard_block_passed": report.hard_block_passed,
                "hard_block_failed": report.hard_block_failed,
                "missing_requirements": list(readiness.missing_requirements),
            },
            actor=f"engineer:{valid_eng}",
            state_sha256=cand_state.state_sha256,
        )
        audit_ledger.record(
            "GATE_EVALUATION",
            {
                "trigger": "design_freeze_hitl_signoff",
                "overall_verdict": report.overall_verdict,
                "hard_block_passed": report.hard_block_passed,
                "hard_block_failed": report.hard_block_failed,
                "warning_triggered": report.warning_triggered,
                "report_sha256": report.report_sha256,
            },
            actor="deterministic_ast_gate_engine",
            state_sha256=cand_state.state_sha256,
        )

    return cand_state, report, readiness
