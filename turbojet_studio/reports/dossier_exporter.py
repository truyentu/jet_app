"""Engineering & Manufacturing Dossier Exporter (Markdown + JSON + CSV + 2D Blueprint SVG/PNG).

Generates a complete, traceable, SHA-256 verified engineering & manufacturing recommendation
folder directly from the current immutable `DesignState` (all 690 parameters across 01..08),
deterministic `GateReport` (124 gates), and parametric 2D meridional blueprint:
  - `00_engineering_mfg_dossier.md`: Human-readable calculation sheets for every subsystem
    (01 Cycle -> 06 Inlet/Nozzle/FADEC), full recommended LPBF/CNC/Heat-Treat/GD&T/QA process
    sheet (07), 124-gate summary, 7 remote 3D gates, and 20 `DATA_GAP_P0` disclosures.
  - `01_design_state_690.json`: Structured machine-readable snapshot of all 690 parameters.
  - `02_parameters_all_690.csv`: Spreadsheet table of all 690 parameters.
  - `03_mfg_process_sheet_07.csv`: Dedicated 104-parameter LPBF/CNC/GD&T/QA shop sheet.
  - `04_meridional_blueprint_2d.svg`: Lossless vector 2D parametric blueprint.
  - `05_meridional_blueprint_2d.png`: High-DPI 1600x960 raster 2D blueprint.
  - `06_dossier_manifest_sha256.json`: Per-file SHA-256 + `manifest_body_sha256`.

Strictly read-only on `JE-180`, `papers/`, and `docs/software_specs/`: refuses any export
path inside protected directories via `_assert_not_in_protected_tree`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

from turbojet_studio.core.ast_gate_engine import GateReport
from turbojet_studio.core.audit_ledger import AuditLedger, _assert_not_in_protected_tree
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.parameter_provenance import get_parameter_origin
from turbojet_studio.core.master_graph_loader import (
    CANONICAL_BUS_VARS,
    MasterGraph,
    ParameterSpec,
    SUBSYSTEM_IDS,
    default_repo_root,
)
from turbojet_studio.remote.job_bundle_v1 import compute_manifest_body_sha256

SUBSYSTEM_TITLES: Mapping[str, str] = {
    "01_cycle_thermo_cht": "01 — Thermodynamic Cycle & CHT (SAE AS755 0-2-3-4-5-9)",
    "02_compressor_diffuser": "02 — Mixed-Flow Compressor & Crossover Diffuser",
    "03_combustor_injection": "03 — Annular Combustor, Vaporizers & Cooling",
    "04_turbine_hot_section": "04 — Axial Turbine Blisk, NGV & Hot Section",
    "05_fea_rotordynamics": "05 — FEA Structural, Bearings & Rotordynamics",
    "06_inlet_nozzle_control": "06 — Inlet, Convergent Nozzle & FADEC Control",
    "07_dfam_mfg_qa": "07 — DfAM LPBF IN718, Hybrid CNC, GD&T & QA Coupon",
    "08_software_arch_llm_mdo": "08 — Software Governance, MDO, RAG & Remote 3D",
}

_MDA_COMPUTED_CACHE: Optional[FrozenSet[str]] = None


def discover_mda_computed_parameters(graph: MasterGraph) -> FrozenSet[str]:
    """Return exact set of graph parameter names dynamically written by FastMDAPipeline."""
    global _MDA_COMPUTED_CACHE
    if _MDA_COMPUTED_CACHE is not None:
        return _MDA_COMPUTED_CACHE
    fp_path = Path(__file__).resolve().parents[1] / "solvers" / "fast_pipeline.py"
    if not fp_path.is_file():
        return frozenset()
    txt = fp_path.read_text(encoding="utf-8")
    keys = set(re.findall(r'"([A-Za-z0-9_]+)"\s*:', txt))
    _MDA_COMPUTED_CACHE = frozenset(k for k in keys if k in graph.parameters)
    return _MDA_COMPUTED_CACHE


def parameter_sources(state: DesignState, graph: MasterGraph) -> Dict[str, str]:
    """Shared UI/export labels. Only old static snapshots require source inspection."""
    if state.auxiliary_context.get("parameter_origins") or state.auxiliary_context.get("parameter_seed"):
        return {name: get_parameter_origin(state, name).source.name for name in graph.parameters}
    computed = discover_mda_computed_parameters(graph)
    return {
        name: "NULL_PENDING" if state[name] is None else
        ("COMPUTED_MDA" if name in computed else "BASELINE_OR_REC")
        for name in graph.parameters
    }


def _fmt_val(val: Any) -> str:
    if val is None:
        return "null (PENDING)"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, (int, float)):
        fv = float(val)
        av = abs(fv)
        if av >= 1.0e6 or (0.0 < av < 1.0e-3):
            return f"{fv:.4e}"
        if av >= 1.0e4:
            return f"{fv:,.2f}"
        if av >= 100.0:
            return f"{fv:.3f}"
        if av >= 1.0:
            return f"{fv:.4f}"
        return f"{fv:.6f}"
    return str(val)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class DossierExportResult:
    output_dir: Path
    markdown_path: Path
    json_path: Path
    csv_all_path: Path
    csv_mfg_path: Path
    blueprint_svg_path: Optional[Path]
    blueprint_png_path: Optional[Path]
    manifest_path: Path
    manifest_body_sha256: str
    file_count: int
    state_sha256: str
    explainer_3d_html_path: Optional[Path] = None
    geometry_sha256: Optional[str] = None
    geometry_source: str = "legacy_stl"


def export_engineering_mfg_dossier(
    state: DesignState,
    gate_report: GateReport,
    graph: MasterGraph,
    output_dir: Path,
    *,
    include_blueprints: bool = True,
    draft_only: bool = False,
    include_3d_explainer: bool = False,
    repo_root: Optional[Path] = None,
    audit_ledger: Optional[AuditLedger] = None,
) -> DossierExportResult:
    """Export complete Engineering & Manufacturing Dossier outside read-only protected trees."""
    from turbojet_studio.ui.blueprint_2d import (
        compute_blueprint_geometry,
        export_blueprint_png,
        export_blueprint_svg,
    )
    from turbojet_studio.ui.pareto_plots import extract_sae_station_rows

    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    out_dir = Path(output_dir).resolve()
    _assert_not_in_protected_tree(out_dir, root)
    out_dir.mkdir(parents=True, exist_ok=True)

    sources = parameter_sources(state, graph)
    unresolved = {k for k, record in state.auxiliary_context.get("parameter_origins", {}).items()
                  if record[1] == "unresolved"}
    bus_set = frozenset(CANONICAL_BUS_VARS)
    geom = compute_blueprint_geometry(state)
    stations = extract_sae_station_rows(state)
    now_utc = datetime.now(timezone.utc).isoformat()

    verdict = gate_report.overall_verdict
    from turbojet_studio.core.verification_status import evaluate_verification_status
    verification = evaluate_verification_status(state, gate_report, graph)
    from ..geometry import parametric_provider
    assembly = parametric_provider.get(state) if geom.geometry_sha256 else None
    geometry = dict(geometry_sha256=geom.geometry_sha256, geometry_source=geom.geometry_source,
                    is_preview_only=geom.is_preview_only)
    if assembly:
        report = assembly.validation
        geometry.update(
            watertight_2manifold=report.watertight_2manifold,
            interference_warnings=report.interference_warnings,
            local_intersections=report.local_intersections, blocking_reasons=report.blocking_reasons,
            z_mm=dict(assembly.station_layout.z_mm), r_mm=dict(assembly.station_layout.r_mm),
            overhang_lt45_pct=sum(p.area_mm2*p.overhang_lt45_pct for p in assembly.parts.values())
                             / sum(p.area_mm2 for p in assembly.parts.values()),
            parts={k: dict(overhang_lt45_pct=p.overhang_lt45_pct, area_mm2=p.area_mm2,
                           volume_mm3=p.volume_mm3, watertight_2manifold=p.watertight_2manifold,
                           triangles=p.triangle_count) for k,p in assembly.parts.items()})
    frozen = verification.design_freeze_ready and not (assembly and assembly.is_preview_only)
    status_banner = (
        "DESIGN FROZEN — MANUFACTURING REVIEW PASSED"
        if verification.manufacturing_ready and not (assembly and assembly.is_preview_only)
        else f"{verification.engineering_level.name} / AST {verdict} — NOT FOR MANUFACTURING"
    )

    if draft_only:
        status_banner = "DRAFT_NOT_FOR_MANUFACTURING"
        frozen = False

    # Group all 690 parameters by owner subsystem
    by_sub: Dict[str, List[ParameterSpec]] = {sid: [] for sid in SUBSYSTEM_IDS}
    for pname in sorted(graph.parameters.keys()):
        spec = graph.parameters[pname]
        by_sub.setdefault(spec.owner_subsystem, []).append(spec)

    # ------------------------------------------------------------------
    # 1. Markdown Engineering & Manufacturing Dossier
    # ------------------------------------------------------------------
    md_lines: List[str] = [
        "# Turbojet Studio v1.0.1 — Engineering & Manufacturing Dossier",
        "",
        f"> **STATUS:** `{status_banner}`",
        f"> **Generated (UTC):** `{now_utc}` | **State rev:** `{state.revision}` | **State SHA-256:** `{state.state_sha256}`",
        f"> **Gate Verdict:** `{verdict}` (`{gate_report.hard_block_passed}/{gate_report.hard_block_total}` HARD_BLOCK PASS, `{gate_report.hard_block_failed}` FAIL, `{gate_report.warning_triggered}` WARNING)",
        "",
        "---",
        "",
        "## 1. Executive Mission & Overall Envelope (2D Meridional Layout)",
        "",
        ("| Metric | Solved Value | Unit | Notes |" if state["coupled_mda_converged"]
         else "| Metric | Unsolved initialization only | Unit | Notes |"),
        "|---|---:|---|---|",
        f"| SLS Target Thrust (`F_sls_target_N`) | `{float(state['F_sls_target_N']):.1f}` | N | Design envelope `20–2,000 N` |",
        f"| Net Thrust (`F_net_N`) | `{geom.f_net_N:.2f}` | N | Coupled Fast MDA L1..L8 |",
        f"| Total Tank TSFC (`tsfc_total_tank_kg_N_h`) | `{geom.tsfc_tot:.5f}` | kg/(N·h) | Includes bearing fuel lube |",
        f"| Design Shaft Speed (`N_des_rpm`) | `{geom.n_des_rpm:,.1f}` | rpm | `dm·N = {float(state['bearing_dmN_mm_rpm']):,.0f} mm·rpm` |",
        f"| Compressor Pressure Ratio (`PR_c`) | `{geom.pr_c:.3f}` | - | `eta_c_is = {float(state['eta_c_is']):.4f}` |",
        f"| Turbine Inlet Temp (`Tt4_K`) | `{geom.tt4_K:.1f}` | K | `T_rotor_metal_max = {float(state['T_rotor_metal_max_K']):.1f} K` |",
        f"| Max Outer Diameter (`OD_max_m`) | `{geom.od_max_mm:.1f}` | mm | Total axial length `~{geom.l_total_mm:.1f} mm` |",
        f"| Estimated Dry Mass (`engine_dry_mass_total_kg`) | `{geom.dry_mass_kg:.2f}` | kg | `m_rotor = {float(state['m_rotor_kg']):.3f} kg`, `J_rotor = {float(state['J_rotor_kg_m2']):.6f} kg·m²` |",
        "",
        "## 2. SAE AS755 Thermodynamic Gas-Path Stations (`0 - 2 - 3 - 4 - 5 - 9`)",
        "",
        "| Station | Location | T [K] | T [°C] | P [kPa] | Key Aero / Thermo Telemetry |",
        "|---|---|---:|---:|---:|---|",
    ]
    for st in stations:
        md_lines.append(
            f"| `St {st['station']}` | {st['label']} | `{float(st['T_K']):.2f}` | `{float(st['T_C']):.1f}` | "
            f"`{float(st['P_kPa']):.2f}` | {st['metric']} |"
        )

    md_lines.extend([
        "",
        "## 3. Recommended Manufacturing, Hybrid LPBF+CNC, GD&T & QA Process Sheet (`07_dfam_mfg_qa`)",
        "",
        "### 3.1 Materials & Process Routing (Hard Safety Lock: NO IN718 Turbine Rotor > 650 °C)",
        "",
        "| Component | Material / Route | Critical Constraint |",
        "|---|---|---|",
        f"| Mixed-Flow Impeller | `{geom.mat_impeller}` | 5-axis CNC; `Ra <= {float(state['surface_roughness_imp_Ra_um']):.1f} µm`; ultrasonic Ti billet NDT |",
        f"| Axial Turbine Rotor Blisk | `{geom.mat_turbine}` | `in718_rotor_allowed = {state['in718_rotor_allowed']}`; solid-cob disk; investment cast + HIP + CNC finish |",
        f"| Static Monoliths `M1/M2/M3` | `{geom.mat_combustor}` (`{state['comp_diffuser_mfg_route']}`) | `3` LPBF IN718 monoliths; `+Z` axial build; overhang `>= {geom.dfam_overhang_deg:.0f}°`; wall `>= {geom.dfam_min_wall_mm:.1f} mm` |",
        f"| NGV Stator | `{geom.mat_ngv}` | Throat `A4 = {geom.a4_ngv_cm2:.3f} cm²` (`±{geom.ngv_tol_pct:.1f}%` calibrated cold-flow); `Z = {geom.z_ngv_vanes}` |",
        f"| Hollow Drum Shaft | `{geom.mat_shaft}` | `Ø{geom.d_shaft_od_mm:.1f} mm` OD, wall `{geom.t_shaft_mm:.1f} mm`; `TIR <= {geom.tir_shaft_um:.0f} µm`; ISO 1940 `{state['iso1940_balance_grade']}` |",
        "",
        "### 3.2 Recommended LPBF `IN718` Process Window, Stress-Relief, EDM & Heat Treatment",
        "",
        f"- **Laser Power:** `{geom.lpbf_power_W:.1f} W` | **Scan Speed:** `{geom.lpbf_speed_m_s:.2f} m/s` | **Hatch:** `{geom.lpbf_hatch_um:.0f} µm` | **Layer:** `{geom.lpbf_layer_um:.0f} µm` | **VED:** `{geom.lpbf_ved_J_mm3:.1f} J/mm³`",
        f"- **Scan Rotation:** `{float(state['lpbf_scan_rotation_deg']):.0f}°` | **Baseplate Preheat:** `{float(state['lpbf_baseplate_preheat_C']):.0f} °C` | **Chamber O2:** `<= {float(state['lpbf_chamber_o2_max_pct']):.3f}%`",
        f"- **Stress-Relief (On-Plate Mandatory):** `{float(state['lpbf_stress_relief_temp_K']) - 273.15:.0f} °C` for `{float(state['lpbf_stress_relief_hold_h']):.1f} h` → **Wire-EDM Cutoff:** `{state['wire_edm_cutoff_required']}`",
        f"- **HIP + Double Aging:** `{float(state['lpbf_hip_temp_K']) - 273.15:.0f} °C / {float(state['lpbf_hip_pressure_MPa']):.0f} MPa / {float(state['lpbf_hip_hold_h']):.1f} h` → `{state['lpbf_age_treatment_std']}`",
        f"- **Machine Calibration Lock:** `lpbf_machine_recal_required = {state['lpbf_machine_recal_required']}` (`GAP-P0-LPBF-INHERENT-STRAIN-MACHINE-CAL`), `lpbf_gcode_runtime_write_locked = {state['lpbf_gcode_runtime_write_locked']}`",
        "",
        "### 3.3 Hybrid CNC Finish Allowance Map & GD&T Stack-Up",
        "",
        f"- **CNC Finish Stock:** Bearing bores `+{geom.cnc_allow_brg_mm:.2f} mm` | Shroud/Pilot flanges `+{geom.cnc_allow_flange_mm:.2f} mm` (Envelope `+{float(state['cnc_allowance_min_m'])*1000.0:.2f}..{float(state['cnc_allowance_max_m'])*1000.0:.2f} mm`)",
        f"- **Datum Scheme:** `{state['gdt_datum_scheme_type']}` (`{int(state['hybrid_cnc_datum_count'])}` datums)",
        f"- **Precision Tolerances:** Bearing bore `{state['gdt_bearing_bore_iso_grade']}` | Coaxiality `<= {geom.coax_brg_um:.0f} µm` | Bearing bore `Ra <= {geom.ra_brg_um:.1f} µm` | Shaft journal `TIR <= {geom.tir_shaft_um:.0f} µm`",
        f"- **Tip Clearances:** Compressor `{geom.comp_cl_cold_mm:.2f} mm` cold → `{geom.comp_cl_hot_mm:.2f} mm` hot | Turbine `{geom.turb_cl_cold_mm:.2f} mm` cold → `{geom.turb_cl_hot_mm:.2f} mm` hot",
        f"- **Tie-Bolt Preload:** Cold `{geom.tiebolt_cold_kN:.1f} kN` → Hot `{float(state['gdt_c5_tiebolt_preload_hot_N'])/1000.0:.1f} kN` (`{float(state['gdt_c5_tiebolt_retention_pct']):.1f}%` retention vs min `{float(state['gdt_c5_tiebolt_req_min_N'])/1000.0:.1f} kN`)",
        "",
        "### 3.4 Mandatory Build Plate #0 QA Coupon & NDT Gates",
        "",
        f"- **Build Plate #0 Qualified:** `{state['qa_build_plate_zero_qualified']}` | **Density Alone Sufficient:** `{state['qa_density_alone_sufficient']}` (must pass SEM + ASTM E21 hot tensile + CT/X-ray)",
        f"- **SEM Microstructure (Laves/δ chain-free):** `{_fmt_val(state['qa_sem_laves_delta_chain_free'])}` | **ASTM E21 650°C YS/UTS:** `{_fmt_val(state['qa_astm_e21_650C_ys_MPa'])}` / `{_fmt_val(state['qa_astm_e21_650C_uts_MPa'])}` MPa",
        f"- **Modal Ping-Test Limit (`#007`):** `<= {float(state['qa_ping_test_modal_freq_err_max_pct']):.1f}%` | **NGV Cold-Flow Bench:** `{state['qa_ngv_coldflow_bench_verified']}` | **Ti Billet Ultrasonic NDT:** `{state['qa_ti_billet_ultrasonic_ndt_required']}`",
        "",
        "## 4. Detailed Component-by-Component Parameter Sheets (`690` Parameters Across `01..08`)",
        "",
    ])

    for sid in SUBSYSTEM_IDS:
        specs = by_sub.get(sid, [])
        md_lines.append(f"### {SUBSYSTEM_TITLES.get(sid, sid)} ({len(specs)} params)")
        md_lines.append("")
        md_lines.append("| Parameter | Value | Unit | Source | Valid Range | Description |")
        md_lines.append("|---|---:|---|---|---|---|")
        for sp in specs:
            val = None if sp.name in unresolved else state[sp.name]
            src = sources[sp.name].replace("NULL_PENDING", "NULL (PENDING)")
            if sp.name in bus_set:
                src += " [BUS]"
            vr = f"[{sp.valid_range[0]:g}, {sp.valid_range[1]:g}]" if sp.valid_range else "-"
            desc = sp.description.replace("|", "/").replace("\n", " ")[:110]
            md_lines.append(f"| `{sp.name}` | `{_fmt_val(val)}` | `{sp.unit}` | `{src}` | `{vr}` | {desc} |")
        md_lines.append("")

    # Gate & DATA_GAP_P0 sections
    failed_gates = [r for r in gate_report.results if r.status in ("FAIL", "ERROR")]
    warn_gates = [r for r in gate_report.results if r.status == "WARNING"]
    md_lines.extend([
        "## 5. Deterministic Gate Audit Summary (`124` Gates)",
        "",
        f"- **Overall Verdict:** `{verdict}` | **HARD_BLOCK PASS:** `{gate_report.hard_block_passed}/{gate_report.hard_block_total}` | **FAIL:** `{len(failed_gates)}` | **WARNING:** `{len(warn_gates)}`",
        f"- **Remote 3D Gates:** `{int(state['remote_3d_gates_passed_count'] or 0)}/{int(state['remote_3d_job_queue_count'] or 7)}` PASS, `{int(state['remote_3d_gates_pending_count'] or 0)}` PENDING",
        "",
    ])
    if failed_gates:
        md_lines.append("### Active HARD_BLOCK Failures")
        for r in failed_gates:
            md_lines.append(f"- **`{r.gate_id}` [{r.status}]** ({r.subsystem_id}): `{r.name}` — `{r.expression}`")
        md_lines.append("")

    md_lines.extend([
        f"## 6. Mandatory `DATA_GAP_P0` Uncertainty Disclosure (`{len(graph.unique_data_gaps_p0)}/20` — GATE-08-02)",
        "",
        "| Gap ID | Defined In | Fallback Policy |",
        "|---|---|---|",
    ])
    for gap in graph.unique_data_gaps_p0:
        fb = gap.fallback_policy.replace("|", "/").replace("\n", " ")[:140]
        md_lines.append(f"| `{gap.gap_id}` | `{gap.defined_in}` | {fb} |")
    md_lines.append("")

    md_lines.extend([
        "", "## Verification & Evidence Readiness", "", verification.headline, "",
        f"- HIL verified: {verification.hil_verified}",
        f"- Build Plate #0 verified: {verification.build_plate_zero_verified}",
        f"- Physical testing (HIL and plate only): {verification.physical_testing_status.name}",
        f"- Manufacturing ready: {verification.manufacturing_ready}",
        *[f"- Blocker: {reason}" for reason in verification.blocking_reasons],
        "", "| Evidence status | Gates |", "|---|---:|",
        *[f"| {status.name} | {count} |" for status, count in verification.counts.items()],
        "", "| Gate | AST | Evidence | Basis |", "|---|---|---|---|",
        *[f"| {e.gate_id} | {e.ast_status} | {e.status.name} | {e.reason} |"
          for e in verification.gates.values()],
    ])

    if assembly:
        md_lines.extend([
            "## Geometry and assembly inspection", "",
            f"Geometry SHA-256 `{geom.geometry_sha256}` · Source `{geom.geometry_source}`",
            f"Preview only **{geom.is_preview_only}** · Watertight 2-manifold **{report.watertight_2manifold}**",
            f"Assembly interference · {', '.join(report.interference_warnings) or 'none detected'}",
            f"Blocking reasons · {', '.join(report.blocking_reasons) or 'none'}",
            f"Area-weighted +Z overhang <45° · {geometry['overhang_lt45_pct']:.2f}%",
            "", "| Mesh | Closed | Area (mm²) | Overhang <45° |", "|---|---|---:|---:|",
            *(f"| {k} | {p.watertight_2manifold} | {p.area_mm2:.2f} | {p.overhang_lt45_pct:.2f}% |"
              for k,p in assembly.parts.items()), ""])
    md_path = out_dir / "00_engineering_mfg_dossier.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # ------------------------------------------------------------------
    # 2. Structured JSON Snapshot (690 parameters + provenance)
    # ------------------------------------------------------------------
    grouped_json: Dict[str, Dict[str, Any]] = {}
    for sid in SUBSYSTEM_IDS:
        grouped_json[sid] = {}
        for sp in by_sub.get(sid, []):
            val = None if sp.name in unresolved else state[sp.name]
            grouped_json[sid][sp.name] = {
                "value": val,
                "unit": sp.unit,
                "kind": sp.kind,
                "computed_by_mda": sources[sp.name] in ("MDA", "COMPUTED_MDA"),
                "source": sources[sp.name],
                "locked": get_parameter_origin(state, sp.name).locked,
                "is_canonical_bus": sp.name in bus_set,
                "valid_range": list(sp.valid_range) if sp.valid_range else None,
                "je180_golden_value": sp.je180_golden_value,
                "description": sp.description,
            }

    json_doc = {
        "geometry": geometry,
        "geometry_sha256": geom.geometry_sha256,
        "geometry_source": geom.geometry_source,
        "schema_version": "1.0.1",
        "created_utc": now_utc,
        "status_banner": status_banner,
        "design_freeze_accepted": frozen,
        "verification_summary": verification.to_dict(),
        "state_revision": state.revision,
        "state_sha256": state.state_sha256,
        "gate_report_sha256": gate_report.report_sha256,
        "overall_verdict": verdict,
        "hard_block_passed": gate_report.hard_block_passed,
        "hard_block_total": gate_report.hard_block_total,
        "hard_block_failed": gate_report.hard_block_failed,
        "warning_triggered": gate_report.warning_triggered,
        "sae_stations": list(stations),
        "subsystems": grouped_json,
        "data_gaps_p0": [
            {"gap_id": g.gap_id, "defined_in": g.defined_in, "fallback_policy": g.fallback_policy}
            for g in graph.unique_data_gaps_p0
        ],
    }
    json_path = out_dir / "01_design_state_690.json"
    json_path.write_text(
        json.dumps(json_doc, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 3. CSV Spreadsheets (All 690 params + Dedicated 07 Mfg Sheet)
    # ------------------------------------------------------------------
    def _write_csv(path: Path, specs_list: List[ParameterSpec]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["subsystem", "parameter", "value", "unit", "kind", "source", "is_bus", "valid_range", "golden_je180", "description"])
            for sp in specs_list:
                val = None if sp.name in unresolved else state[sp.name]
                src = sources[sp.name]
                vr = f"[{sp.valid_range[0]:g}, {sp.valid_range[1]:g}]" if sp.valid_range else ""
                w.writerow([
                    sp.owner_subsystem,
                    sp.name,
                    "" if val is None else val,
                    sp.unit,
                    sp.kind,
                    src,
                    sp.name in bus_set,
                    vr,
                    "" if sp.je180_golden_value is None else sp.je180_golden_value,
                    sp.description,
                ])

    csv_all_path = out_dir / "02_parameters_all_690.csv"
    all_specs = [sp for sid in SUBSYSTEM_IDS for sp in by_sub.get(sid, [])]
    _write_csv(csv_all_path, all_specs)

    csv_mfg_path = out_dir / "03_mfg_process_sheet_07.csv"
    _write_csv(csv_mfg_path, by_sub.get("07_dfam_mfg_qa", []))

    # ------------------------------------------------------------------
    # 4. 2D Parametric Blueprints (Vector SVG + High-DPI PNG)
    # ------------------------------------------------------------------
    svg_path: Optional[Path] = None
    png_path: Optional[Path] = None
    if include_blueprints:
        svg_path = export_blueprint_svg(
            state,
            out_dir / "04_meridional_blueprint_2d.svg",
            gate_report=gate_report,
            repo_root=root,
        )
        png_path = export_blueprint_png(
            state,
            out_dir / "05_meridional_blueprint_2d.png",
            gate_report=gate_report,
            repo_root=root,
        )

    # ------------------------------------------------------------------
    # 4b. Optional Offline WebGL2 Interactive 3D Explainer HTML
    # ------------------------------------------------------------------
    explainer_html_path: Optional[Path] = None
    if include_3d_explainer:
        from turbojet_studio.reports.explainer_3d_webgl import export_interactive_3d_explainer_html

        explainer_html_path = export_interactive_3d_explainer_html(
            state,
            out_dir / "07_interactive_3d_explainer.html",
            gate_report=gate_report,
            repo_root=root,
        )

    # ------------------------------------------------------------------
    # 5. SHA-256 Dossier Integrity Manifest
    # ------------------------------------------------------------------
    exported_files = [md_path, json_path, csv_all_path, csv_mfg_path]
    if svg_path is not None:
        exported_files.append(svg_path)
    if png_path is not None:
        exported_files.append(png_path)
    if explainer_html_path is not None:
        exported_files.append(explainer_html_path)

    files_meta = {
        p.name: {"sha256": _sha256_file(p), "size_bytes": p.stat().st_size}
        for p in sorted(exported_files, key=lambda x: x.name)
    }
    manifest: Dict[str, Any] = {
        "schema_version": "1.0.1",
        "bundle_type": "engineering_mfg_dossier_v1",
        "created_utc": now_utc,
        "state_sha256": state.state_sha256,
        "overall_verdict": verdict,
        "design_freeze_accepted": frozen,
        "manufacturing_ready": verification.manufacturing_ready,
        "file_count": len(files_meta),
        "files": files_meta,
    }
    manifest["manifest_body_sha256"] = compute_manifest_body_sha256(manifest)
    manifest_path = out_dir / "06_dossier_manifest_sha256.json"
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )

    if audit_ledger is not None:
        audit_ledger.record(
            "ENGINEERING_DOSSIER_EXPORTED",
            {
                "output_dir": str(out_dir),
                "file_count": len(exported_files) + 1,
                "overall_verdict": verdict,
                "manifest_body_sha256": manifest["manifest_body_sha256"],
            },
            actor="dossier_exporter",
            state_sha256=state.state_sha256,
        )

    return DossierExportResult(
        output_dir=out_dir,
        markdown_path=md_path,
        json_path=json_path,
        csv_all_path=csv_all_path,
        csv_mfg_path=csv_mfg_path,
        blueprint_svg_path=svg_path,
        blueprint_png_path=png_path,
        manifest_path=manifest_path,
        manifest_body_sha256=manifest["manifest_body_sha256"],
        file_count=len(exported_files) + 1,
        state_sha256=state.state_sha256,
        explainer_3d_html_path=explainer_html_path,
        geometry_sha256=geom.geometry_sha256,
        geometry_source=geom.geometry_source,
    )
