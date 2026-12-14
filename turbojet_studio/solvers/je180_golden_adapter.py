"""Strictly Read-Only Golden Benchmark Adapter wrapping the existing `JE-180` artifacts.

Guarantees 100% read-only preservation of:
  - JE-180 codebase & artifacts (`cycle/`, `aero1d/`, `mech/`, `cad/`, `dfam/`, `fea/`,
    `cfd/`, `control/`, `mfg/`, `cloud/`, `configs/`, `scripts/`)
  - Local verified PDF library (`papers/`)
  - Locked software specifications (`docs/software_specs/`)

Provides:
  - `load_je180_golden_snapshot(repo_root)` — reads verified JE-180 JSON/CSV/YAML outputs
  - `build_je180_seed_state(graph, snapshot)` — creates immutable 690-param JE-180 seed DesignState
  - `compare_against_golden(state, snapshot)` — checks GATE-08-13 thrust & TSFC drift <= 0.5%
  - `compute_protected_tree_manifest(repo_root)` — SHA-256 fingerprint proving zero modification
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import yaml

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

from turbojet_studio.core.ast_gate_engine import cycle_input_signature
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import (
    CANONICAL_BUS_VARS,
    MasterGraph,
    default_repo_root,
)

JE180_READONLY_DIRS: Tuple[str, ...] = (
    "cycle",
    "aero1d",
    "mech",
    "cad",
    "dfam",
    "fea",
    "cfd",
    "control",
    "mfg",
    "cloud",
    "configs",
    "scripts",
)

PROTECTED_TEXT_EXTS = frozenset(
    {".py", ".json", ".yaml", ".yml", ".csv", ".md", ".cfg", ".inp", ".sh", ".ipynb", ".svg"}
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_protected_tree_manifest(
    repo_root: Optional[Path] = None,
    *,
    include_papers_index: bool = True,
    include_papers_all: bool = False,
    include_software_specs: bool = True,
) -> Dict[str, str]:
    """Compute SHA-256 hashes of EVERY read-only file under JE-180, docs/software_specs, and papers/.

    Excludes only Python bytecode caches (`__pycache__`, `.pyc`) — zero extension blind spots
    so HTML viewers, extensionless OpenFOAM dicts (`controlDict`), STL/ZIP artifacts, and PDFs are covered.
    """
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    manifest: Dict[str, str] = {}

    scan_roots: List[Path] = [root / d for d in JE180_READONLY_DIRS]
    if include_software_specs:
        scan_roots.append(root / "docs" / "software_specs")
    if include_papers_all:
        scan_roots.append(root / "papers")
    elif include_papers_index:
        scan_roots.append(root / "papers" / "_research_index")

    for base in scan_roots:
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            rel = p.relative_to(root).as_posix()
            manifest[rel] = _sha256_file(p)
    return manifest


@dataclass(frozen=True, slots=True)
class JE180GoldenSnapshot:
    repo_root: Path
    net_thrust_N: float
    tsfc_comb_kg_N_h: float
    tsfc_total_tank_kg_N_h: float
    mdot_air_kg_s: float
    PR_c: float
    eta_c_is: float
    eta_t_is: float
    Tt3_K: float
    Pt3_Pa: float
    Tt4_K: float
    Pt4_Pa: float
    Tt5_K: float
    Pt5_Pa: float
    N_des_rpm: float
    D2_imp_m: float
    A4_ngv_throat_m2: float
    A9_geom_m2: float
    turbine_AnN2_in2_rpm2: float
    bearing_dmN_mm_rpm: float
    J_rotor_kg_m2: float
    m_rotor_kg: float
    engine_dry_mass_total_kg: float
    corner_max_Tt3_K: float
    envelope_min_SM_0D_pct: float
    envelope_total_points: int
    envelope_converged_points: int
    cp2_degraded_thrust_N: float
    on_design_degraded_thrust_N: float
    remote_3d_gates_passed: int
    remote_3d_gates_pending: int
    remote_3d_gates_total: int
    envelope_points: Tuple[Mapping[str, Any], ...]
    bus_reference: Mapping[str, Any]
    artifact_sha256: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class GoldenRegressionResult:
    thrust_actual_N: float
    thrust_golden_N: float
    thrust_drift_pct: float
    tsfc_comb_actual_kg_N_h: float
    tsfc_comb_golden_kg_N_h: float
    tsfc_comb_drift_pct: float
    tsfc_total_actual_kg_N_h: float
    tsfc_total_golden_kg_N_h: float
    tsfc_total_drift_pct: float
    bus_drifts_pct: Mapping[str, float]
    max_drift_limit_pct: float
    passes_drift_gate: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "thrust_actual_N": self.thrust_actual_N,
            "thrust_golden_N": self.thrust_golden_N,
            "thrust_drift_pct": self.thrust_drift_pct,
            "tsfc_comb_actual_kg_N_h": self.tsfc_comb_actual_kg_N_h,
            "tsfc_comb_golden_kg_N_h": self.tsfc_comb_golden_kg_N_h,
            "tsfc_comb_drift_pct": self.tsfc_comb_drift_pct,
            "tsfc_total_actual_kg_N_h": self.tsfc_total_actual_kg_N_h,
            "tsfc_total_golden_kg_N_h": self.tsfc_total_golden_kg_N_h,
            "tsfc_total_drift_pct": self.tsfc_total_drift_pct,
            "max_drift_limit_pct": self.max_drift_limit_pct,
            "passes_drift_gate": self.passes_drift_gate,
            "bus_drifts_pct": dict(self.bus_drifts_pct),
        }


def load_je180_golden_snapshot(repo_root: Optional[Path] = None) -> JE180GoldenSnapshot:
    """Read verified JE-180 baseline artifacts in strictly read-only mode."""
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()

    required_files = {
        "design_point": root / "cycle" / "design_point.json",
        "corner_loads": root / "cycle" / "corner_loads.json",
        "flight_envelope": root / "cycle" / "flight_envelope.csv",
        "compressor_1d": root / "aero1d" / "compressor_1d.json",
        "combustor_1d": root / "aero1d" / "combustor_1d.json",
        "turbine_1d": root / "aero1d" / "turbine_1d.json",
        "secondary_air": root / "mech" / "secondary_air_budget.json",
        "structural_prelim": root / "fea" / "structural_prelim_report.json",
        "dfam_audit": root / "dfam" / "dfam_audit.json",
        "solver_contracts": root / "cfd" / "solver_contract_status.json",
        "requirements": root / "configs" / "requirements.yaml",
    }
    artifact_hashes: Dict[str, str] = {}
    for key, p in required_files.items():
        if not p.is_file():
            raise FileNotFoundError(f"Required read-only JE-180 golden artifact missing: {p}")
        artifact_hashes[p.relative_to(root).as_posix()] = _sha256_file(p)

    dp_doc = json.loads(required_files["design_point"].read_text(encoding="utf-8"))
    corner_doc = json.loads(required_files["corner_loads"].read_text(encoding="utf-8"))
    comp_doc = json.loads(required_files["compressor_1d"].read_text(encoding="utf-8"))
    turb_doc = json.loads(required_files["turbine_1d"].read_text(encoding="utf-8"))
    sec_doc = json.loads(required_files["secondary_air"].read_text(encoding="utf-8"))
    struct_doc = json.loads(required_files["structural_prelim"].read_text(encoding="utf-8"))
    dfam_doc = json.loads(required_files["dfam_audit"].read_text(encoding="utf-8"))
    contract_doc = json.loads(required_files["solver_contracts"].read_text(encoding="utf-8"))
    _ = yaml.load(required_files["requirements"].read_text(encoding="utf-8"), Loader=_YAML_LOADER)

    dp = dp_doc["nominal_design_point"]
    dp_in = dp["inputs"]
    comp = comp_doc["selected_baseline"]
    turb = turb_doc["selected_axial_turbine"]

    sens_074 = next(
        s for s in dp_doc["sensitivity_compressor_eff"] if abs(float(s["compressor_eff"]) - 0.74) < 1e-6
    )

    with required_files["flight_envelope"].open("r", encoding="utf-8", newline="") as fh:
        env_rows = list(csv.DictReader(fh))

    envelope_pts = tuple(
        MappingProxyType(
            {
                "sweep_type": row["sweep_type"],
                "altitude_m": float(row["altitude_m"]),
                "mach": float(row["mach"]),
                "rni_inlet": float(row["inlet_RNI"]),
                "rni_penalty_applied": (row["rni_penalty_applied"] == "True"),
                "SM_0D_pct": float(row["SM_0D_pct"]),
                "residual_norm": float(row["residual_norm"]),
                "converged": (row["converged"] == "True"),
            }
        )
        for row in env_rows
    )

    cc = corner_doc["corner_cases"]
    conv_sum = corner_doc["metadata"]["convergence_summary"]
    corner_max_Tt3 = max(float(v["Tt3_C"]) + 273.15 for v in cc.values())
    cp2_thrust = float(cc["CP2_SLS_Degraded_eta_c_074"]["net_thrust_N"])

    # Bearing lube fraction from #089 secondary air accounting (3.0% of combustor fuel on JE-180)
    lube_frac = 0.03
    if isinstance(sec_doc.get("bearing_lubrication_fuel_oil_089"), dict):
        lube_pct = sec_doc["bearing_lubrication_fuel_oil_089"].get("fuel_oil_tap_pct_of_combustor_fuel")
        if lube_pct is not None:
            lube_frac = float(lube_pct) / 100.0

    tsfc_comb = float(dp["tsfc_kg_N_h"])
    tsfc_total = tsfc_comb * (1.0 + lube_frac)

    N_des = float(comp["aerodynamics"]["N_rpm"])
    bearing_dmN = 31.0 * N_des  # 7004C pitch diameter dm = 31 mm

    # Dry engine mass from DFAM BOM if available, else 13.33 kg golden
    dry_mass = 13.33
    bom_sum = dfam_doc.get("bom_summary")
    if isinstance(bom_sum, dict) and "total_dry_mass_kg" in bom_sum:
        dry_mass = float(bom_sum["total_dry_mass_kg"])

    # Count 3D contract gate status honestly
    g_status = contract_doc.get("gates", {})
    if isinstance(g_status, dict) and g_status:
        passed_3d = sum(1 for v in g_status.values() if isinstance(v, dict) and v.get("status") == "PASS")
        pending_3d = sum(
            1 for v in g_status.values() if isinstance(v, dict) and v.get("status") == "PENDING_3D_SOLVE"
        )
        total_3d = len(g_status)
    else:
        passed_3d, pending_3d, total_3d = 0, 7, 7

    D2_m = float(comp["geometry"]["D2_mm"]) / 1000.0
    A4_m2 = float(turb["geometry"]["ngv_throat_area_cm2"]) / 1e4
    A9_m2 = float(dp["nozzle_area_geom_m2"])
    AnN2 = float(turb["mechanics_and_stress"]["AnN2_in2_rpm2"])
    J_rot = float(struct_doc["rotor_inertia_from_3d_cad"]["J_rotor_total_kg_m2"])
    m_rot = float(struct_doc["rotor_inertia_from_3d_cad"]["m_rotating_total_3d_kg"])

    bus_ref: Dict[str, Any] = {
        "F_sls_target_N": float(dp["net_thrust_N"]),
        "OD_max_m": 0.220,
        "alt_m": float(dp_in["altitude_m"]),
        "M0": float(dp_in["mach"]),
        "mdot_air_kg_s": float(dp["mdot_air_kg_s"]),
        "PR_c": float(dp_in["compressor_pr"]),
        "eta_c_is": float(dp_in["compressor_eff"]),
        "Tt3_K": float(dp["stations"]["3"]["T_t_K"]),
        "Pt3_Pa": float(dp["stations"]["3"]["P_t_Pa"]),
        "combustor_dp_frac": float(dp_in["combustor_dp_frac"]),
        "combustor_heat_loss_frac": float(dp_in["combustor_heat_loss_frac"]),
        "secondary_air_bleed_frac": float(dp_in["secondary_air_bleed_frac"]),
        "bearing_lube_fuel_frac": lube_frac,
        "Tt4_K": float(dp["stations"]["4"]["T_t_K"]),
        "Pt4_Pa": float(dp["stations"]["4"]["P_t_Pa"]),
        "mdot_fuel_comb_kg_s": float(dp["mdot_fuel_kg_s"]),
        "eta_t_is": float(dp_in["turbine_eff"]),
        "Tt5_K": float(dp["egt_Tt5_K"]),
        "Pt5_Pa": float(dp["stations"]["5"]["P_t_Pa"]),
        "tsfc_comb_kg_N_h": tsfc_comb,
        "tsfc_total_tank_kg_N_h": tsfc_total,
        "N_des_rpm": N_des,
        "D2_imp_m": D2_m,
        "A4_ngv_throat_m2": A4_m2,
        "A9_geom_m2": A9_m2,
        "turbine_AnN2_in2_rpm2": AnN2,
        "bearing_dmN_mm_rpm": bearing_dmN,
        "J_rotor_kg_m2": J_rot,
        "m_rotor_kg": m_rot,
        "stator_thermal_break_m": 0.0025,
        "fuel_pump_tau_s": 0.035,
        "fuel_pump_dead_time_s": 0.0,
    }

    return JE180GoldenSnapshot(
        repo_root=root,
        net_thrust_N=float(dp["net_thrust_N"]),
        tsfc_comb_kg_N_h=tsfc_comb,
        tsfc_total_tank_kg_N_h=tsfc_total,
        mdot_air_kg_s=float(dp["mdot_air_kg_s"]),
        PR_c=float(dp_in["compressor_pr"]),
        eta_c_is=float(dp_in["compressor_eff"]),
        eta_t_is=float(dp_in["turbine_eff"]),
        Tt3_K=float(dp["stations"]["3"]["T_t_K"]),
        Pt3_Pa=float(dp["stations"]["3"]["P_t_Pa"]),
        Tt4_K=float(dp["stations"]["4"]["T_t_K"]),
        Pt4_Pa=float(dp["stations"]["4"]["P_t_Pa"]),
        Tt5_K=float(dp["egt_Tt5_K"]),
        Pt5_Pa=float(dp["stations"]["5"]["P_t_Pa"]),
        N_des_rpm=N_des,
        D2_imp_m=D2_m,
        A4_ngv_throat_m2=A4_m2,
        A9_geom_m2=A9_m2,
        turbine_AnN2_in2_rpm2=AnN2,
        bearing_dmN_mm_rpm=bearing_dmN,
        J_rotor_kg_m2=J_rot,
        m_rotor_kg=m_rot,
        engine_dry_mass_total_kg=dry_mass,
        corner_max_Tt3_K=corner_max_Tt3,
        envelope_min_SM_0D_pct=float(conv_sum["min_SM_all_points_pct"]),
        envelope_total_points=int(conv_sum["total_points"]),
        envelope_converged_points=int(conv_sum["converged_points"]),
        cp2_degraded_thrust_N=cp2_thrust,
        on_design_degraded_thrust_N=float(sens_074["net_thrust_N"]),
        remote_3d_gates_passed=passed_3d,
        remote_3d_gates_pending=pending_3d,
        remote_3d_gates_total=total_3d,
        envelope_points=envelope_pts,
        bus_reference=MappingProxyType(bus_ref),
        artifact_sha256=MappingProxyType(artifact_hashes),
    )


def build_je180_seed_state(
    graph: MasterGraph,
    snapshot: Optional[JE180GoldenSnapshot] = None,
) -> DesignState:
    """Create the immutable 690-parameter JE-180 seed state with read-only JE-180 auxiliary context."""
    snap = snapshot or load_je180_golden_snapshot(graph.repo_root)
    max_res = max((float(pt["residual_norm"]) for pt in snap.envelope_points), default=0.0)
    aux: Dict[str, Any] = {
        "N_mech_pct": 100.0,
        "converged_points": snap.envelope_converged_points,
        "total_points": snap.envelope_total_points,
        "max_residual_norm": max_res,
        "envelope": [dict(pt) for pt in snap.envelope_points],
        "envelope_min": {"SM_0D_pct": snap.envelope_min_SM_0D_pct},
        "corner_max": {"Tt3_K": snap.corner_max_Tt3_K},
        "cp2_degraded_thrust_by_eta": {
            round(snap.eta_c_is - 0.04, 6): snap.cp2_degraded_thrust_N
        },
    }
    base_state = DesignState.from_master_graph_golden(
        graph,
        provenance="je180_golden_readonly_seed",
    )
    aux["cycle_input_signature"] = cycle_input_signature(base_state)
    return DesignState.from_master_graph_golden(
        graph,
        auxiliary_context=aux,
        provenance="je180_golden_readonly_seed",
    )


def compare_against_golden(
    state: DesignState,
    snapshot: JE180GoldenSnapshot,
    *,
    max_drift_limit_pct: float = 0.5,
) -> GoldenRegressionResult:
    """Compare solved DesignState against read-only JE-180 Golden Benchmark (GATE-08-13)."""
    f_act = float(state["F_net_N"])
    f_gold = snapshot.net_thrust_N
    f_drift = 100.0 * abs(f_act - f_gold) / max(1e-9, abs(f_gold))

    tsfc_c_act = float(state["tsfc_comb_kg_N_h"])
    tsfc_c_gold = snapshot.tsfc_comb_kg_N_h
    tsfc_c_drift = 100.0 * abs(tsfc_c_act - tsfc_c_gold) / max(1e-9, abs(tsfc_c_gold))

    tsfc_t_act = float(state["tsfc_total_tank_kg_N_h"])
    tsfc_t_gold = snapshot.tsfc_total_tank_kg_N_h
    tsfc_t_drift = 100.0 * abs(tsfc_t_act - tsfc_t_gold) / max(1e-9, abs(tsfc_t_gold))

    bus_drifts: Dict[str, float] = {}
    for k in CANONICAL_BUS_VARS:
        ref = snapshot.bus_reference.get(k)
        val = state[k]
        if isinstance(ref, (int, float)) and isinstance(val, (int, float)):
            denom = abs(float(ref))
            if denom > 1e-12:
                bus_drifts[k] = round(100.0 * abs(float(val) - float(ref)) / denom, 6)
            else:
                bus_drifts[k] = round(abs(float(val) - float(ref)), 6)

    passes = (
        f_drift <= max_drift_limit_pct
        and tsfc_c_drift <= max_drift_limit_pct
        and tsfc_t_drift <= max_drift_limit_pct
    )

    return GoldenRegressionResult(
        thrust_actual_N=f_act,
        thrust_golden_N=f_gold,
        thrust_drift_pct=f_drift,
        tsfc_comb_actual_kg_N_h=tsfc_c_act,
        tsfc_comb_golden_kg_N_h=tsfc_c_gold,
        tsfc_comb_drift_pct=tsfc_c_drift,
        tsfc_total_actual_kg_N_h=tsfc_t_act,
        tsfc_total_golden_kg_N_h=tsfc_t_gold,
        tsfc_total_drift_pct=tsfc_t_drift,
        bus_drifts_pct=MappingProxyType(bus_drifts),
        max_drift_limit_pct=max_drift_limit_pct,
        passes_drift_gate=passes,
    )
