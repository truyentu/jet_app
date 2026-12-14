"""UI-11: Detailed 7-Gate Remote 3D CAE Evidence Viewer (V1 & V2).

Audits and displays:
  - `evidence_kind` (`job_v2` / `legacy_evidence` / `none`), `overall_contract_verdict`,
    `STALE` state detection via `VerificationSummary`, and `JobIdentity` SHA-256 chain.
  - All 7 remote 3D solver gates (`G3.1`, `G4.1..G4.5`, `G5.1`): status, artifact path,
    `artifact_sha256`, key live metrics, and full rejection/pending reasons.
  - Structured domain inspection for the selected gate:
      * FEA / Campbell (`ND`, `EO`, `margin_pct`, `MISSING_MODE`, 107% clearance, creep/MSSI)
      * ROSS rotordynamics (rigid/bending margins, log-dec 107%, ISO G2.5 displacement)
      * CFD / CHT (`mesh_sha256`, `y_plus_max`, `mass_err_pct`, `energy_err_pct`, GCI)
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.design_state import _deep_unfreeze
from ..core.verification_status import effective_remote_status
from turbojet_studio.remote.contract_auditor import REMOTE_3D_GATE_IDS
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


_GATE_LABELS: Mapping[str, str] = {
    "G3_1_step_brep_check": "G3.1 STEP B-Rep Check",
    "G4_1_compressor_3d_cfd": "G4.1 Compressor 3D CFD",
    "G4_2_combustor_3d_reacting_cfd": "G4.2 Combustor Reacting CFD",
    "G4_3_turbine_3d_cfd_cht": "G4.3 Turbine 3D CFD/CHT",
    "G4_4_3d_fea_campbell_creep": "G4.4 3D FEA / Campbell / Creep",
    "G4_5_ross_timoshenko": "G4.5 ROSS Rotordynamics",
    "G5_1_inlet_nozzle_3d_cfd": "G5.1 Inlet & Nozzle 3D CFD",
}


def _summarize_gate_metrics(gate_id: str, metrics: Mapping[str, Any]) -> str:
    if not metrics:
        return "—"
    parts: List[str] = []
    for key in ("mass_balance_err_pct", "comb_cfd_energy_err_pct", "gci_pct", "interface_energy_err_pct",
                "campbell_imp_eo_margin_pct", "campbell_turb_eo_margin_pct",
                "campbell_diffuser_eo_margin_pct", "pato_crack_index_mssi_max"):
        if metrics.get(key) is not None:
            parts.append(f"{key}={metrics[key]}")
    if gate_id == "G4_4_3d_fea_campbell_creep":
        for rotor_key in ("impeller_mixed_flow", "turbine_rotor_blisk"):
            r = metrics.get(rotor_key)
            if isinstance(r, Mapping):
                short = "Imp" if "impeller" in rotor_key else "Turb"
                st = r.get("status", "?")
                mg = r.get("margin_pct")
                cl = r.get("clearance_mm")
                mg_s = f"{float(mg):.1f}%" if isinstance(mg, (int, float)) else "n/a"
                cl_s = f", cl107={float(cl):.3f}mm" if isinstance(cl, (int, float)) else ""
                parts.append(f"{short}:{st}(m={mg_s}{cl_s})")
        if "mssi" in metrics:
            parts.append(f"MSSI={float(metrics['mssi']):.3f}")
        if "creep_life_h" in metrics:
            parts.append(f"creep={float(metrics['creep_life_h']):.0f}h")
    elif gate_id == "G4_5_ross_timoshenko":
        for k, lbl in (
            ("ross_min_rigid_margin_pct", "rigid"),
            ("ross_min_bending_margin_pct", "bend"),
            ("ross_min_log_dec_107pct", "logdec"),
            ("ross_max_op_pp_G25_um", "pp_um"),
        ):
            if k in metrics and metrics[k] is not None:
                parts.append(f"{lbl}={float(metrics[k]):.3g}")
    else:
        for k, lbl in (
            ("mass_err_pct", "mass%"),
            ("y_plus_max", "y+"),
            ("energy_err_pct", "E%"),
            ("gci", "GCI"),
            ("sls_thrust_N", "F_sls"),
        ):
            if k in metrics and metrics[k] is not None:
                val = metrics[k]
                parts.append(f"{lbl}={float(val):.4g}" if isinstance(val, (int, float)) else f"{lbl}={val}")
        if "mesh_sha256" in metrics:
            parts.append(f"mesh={str(metrics['mesh_sha256'])[:10]}")
    if not parts:
        for k, v in list(metrics.items())[:4]:
            if isinstance(v, (int, float, bool, str)):
                parts.append(f"{k}={v}")
    return " | ".join(parts) if parts else "—"


def _format_gate_detail(gate_id: str, gdata: Mapping[str, Any]) -> str:
    lines: List[str] = [
        f"Gate: {gate_id} ({_GATE_LABELS.get(gate_id, gate_id)})",
        f"Status: {gdata.get('status', 'PENDING_3D_SOLVE')}",
        f"Artifact Path: {gdata.get('artifact_rel_path', '--')} (present={gdata.get('artifact_present', False)})",
        f"Artifact SHA-256: {gdata.get('artifact_sha256') or '--'}",
    ]
    reasons = gdata.get("reasons") or ()
    if reasons:
        lines.append("\nReasons / Blockers:")
        for r in reasons:
            lines.append(f"  - {r}")

    checks = gdata.get("checks") or {}
    if isinstance(checks, Mapping) and checks:
        lines.append("\nContract Checks:")
        for ck, ok in checks.items():
            lines.append(f"  [{'PASS' if ok else 'FAIL'}] {ck}")

    metrics = gdata.get("live_metrics") or {}
    if isinstance(metrics, Mapping) and metrics:
        lines.append("\nStructured Live Metrics:")
        lines.append("  " + _summarize_gate_metrics(gate_id, metrics))
        if gate_id == "G4_4_3d_fea_campbell_creep":
            for rotor_key in ("impeller_mixed_flow", "turbine_rotor_blisk"):
                r = metrics.get(rotor_key)
                if isinstance(r, Mapping):
                    lines.append(
                        f"  Rotor '{rotor_key}': status={r.get('status')} | passed={r.get('passed')} | "
                        f"margin_pct={r.get('margin_pct')} | clearance_107pct_mm={r.get('clearance_mm')}"
                    )
                    if r.get("missing_nd"):
                        lines.append(f"    MISSING_MODE missing_nd={list(r['missing_nd'])}")
                    for cr in r.get("crossings") or ():
                        if isinstance(cr, Mapping):
                            lines.append(
                                f"    Crossing: ND={cr.get('nodal_diameter', cr.get('nd'))}, "
                                f"EO={cr.get('engine_order', cr.get('eo'))}, "
                                f"mode_Hz={cr.get('mode_hz', cr.get('frequency_hz'))}, "
                                f"exc_Hz={cr.get('excitation_hz')}, margin={cr.get('margin_pct')}%"
                            )
        elif gate_id in ("G4_1_compressor_3d_cfd", "G4_2_combustor_3d_reacting_cfd", "G4_3_turbine_3d_cfd_cht", "G5_1_inlet_nozzle_3d_cfd"):
            lines.append(f"  mesh_sha256: {metrics.get('mesh_sha256', '--')}")
            lines.append(
                f"  mass_err_pct={metrics.get('mass_err_pct', metrics.get('mass_balance_err_pct'))} | y_plus_max={metrics.get('y_plus_max')} | "
                f"energy_err_pct={metrics.get('energy_err_pct', metrics.get('comb_cfd_energy_err_pct'))} | "
                f"gci_pct={metrics.get('gci_pct')} | verification_passed={metrics.get('verification_passed')} | failed={metrics.get('failed')}"
            )
        lines.append("\nFull Metrics JSON:")
        lines.append(json.dumps(_deep_unfreeze(metrics), indent=2, sort_keys=True, ensure_ascii=False))
    return "\n".join(lines)


class CAEEvidenceDialog(QtWidgets.QDialog):
    """Detailed 7-gate V1/V2 Remote 3D CAE Audit Evidence Viewer (UI-11)."""

    def __init__(
        self,
        controller,
        parent: Optional[QtWidgets.QWidget] = None,
        *,
        theme_name: str = DEFAULT_THEME,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._theme_name = theme_name
        self._audit_dict: Dict[str, Any] = {}
        self.setWindowTitle("Detailed CAE 3D Evidence Viewer (7 Contracts — V1 / V2)")
        self.resize(920, 580)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(8)

        self._headline_lbl = QtWidgets.QLabel("", self)
        self._headline_lbl.setObjectName("CaeHeadlineLbl")
        self._headline_lbl.setWordWrap(True)
        root.addWidget(self._headline_lbl)

        self._identity_box = QtWidgets.QPlainTextEdit(self)
        self._identity_box.setObjectName("CaeJobIdentityText")
        self._identity_box.setReadOnly(True)
        self._identity_box.setFixedHeight(78)
        root.addWidget(self._identity_box)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)

        self._gate_table = QtWidgets.QTableWidget(0, 6, split)
        self._gate_table.setObjectName("CaeGatesTable")
        self._gate_table.setHorizontalHeaderLabels(
            ["Gate", "Status", "Artifact Path", "Artifact SHA-256", "Key Live Metrics", "Reasons / Blockers"]
        )
        self._gate_table.verticalHeader().setVisible(False)
        self._gate_table.verticalHeader().setDefaultSectionSize(24)
        self._gate_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._gate_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._gate_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._gate_table.setAlternatingRowColors(True)
        self._gate_table.horizontalHeader().setStretchLastSection(True)
        self._gate_table.currentCellChanged.connect(self._on_gate_selected)
        split.addWidget(self._gate_table)

        self._detail_text = QtWidgets.QPlainTextEdit(split)
        self._detail_text.setObjectName("CaeGateDetailText")
        self._detail_text.setReadOnly(True)
        split.addWidget(self._detail_text)
        split.setSizes([240, 220])
        root.addWidget(split, stretch=1)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    @property
    def gate_table(self) -> QtWidgets.QTableWidget:
        return self._gate_table

    @property
    def detail_text(self) -> QtWidgets.QPlainTextEdit:
        return self._detail_text

    @property
    def identity_text(self) -> QtWidgets.QPlainTextEdit:
        return self._identity_box

    def _resolve_audit_dict(self) -> Dict[str, Any]:
        attempted = self._controller.last_attempted_audit
        self._unapplied = attempted is not None and attempted is not self._controller.last_applied_audit
        if attempted is not None:
            return _deep_unfreeze(attempted.to_dict())
        aux = self._controller.state.auxiliary_context or {}
        stored = aux.get("remote_3d_contract_audit")
        if isinstance(stored, Mapping) and stored:
            return _deep_unfreeze(stored)
        return {}

    def refresh(self) -> None:
        pal = get_palette(self._theme_name)
        self._audit_dict = self._resolve_audit_dict()
        ver = self._controller.verification_summary
        st = self._controller.state

        ev_kind = self._audit_dict.get("evidence_kind", "none")
        verdict = self._audit_dict.get("overall_contract_verdict", "PENDING_3D_SOLVE")
        p_cnt = ver.verified_3d_gates_count
        pend_cnt = int(self._audit_dict.get("pending_count", 7))
        if self._unapplied:
            verdict = "REJECTED — NOT APPLIED"
        rej_cnt = int(self._audit_dict.get("rejected_count", 0))
        stale_txt = "  |  STALE 3D EVIDENCE (Physics SHA Changed)" if ver.stale_3d else ""

        self._headline_lbl.setText(
            f"CAE Evidence [{ev_kind}]  |  Contract Verdict: {verdict}  |  "
            f"Effective verified={p_cnt}/7 | Audit PENDING={pend_cnt}, REJECT={rej_cnt}{stale_txt}"
        )
        if ver.stale_3d or rej_cnt > 0:
            bg, fg, bd = pal.fail_bg, pal.fail_fg, pal.fail_border
        elif p_cnt == 7 and pend_cnt == 0:
            bg, fg, bd = pal.pass_bg, pal.pass_fg, pal.pass_border
        else:
            bg, fg, bd = pal.warn_bg, pal.warn_fg, pal.warn_border
        self._headline_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 4px; padding: 6px 10px; font-weight: 700; font-size: 11.5px;"
        )

        # JobIdentity & Audit SHA block
        ident = self._audit_dict.get("job_identity")
        id_lines: List[str] = []
        if isinstance(ident, Mapping) and ident:
            id_lines.append(
                f"JobIdentity: job_id={ident.get('job_id')} | state_sha256={ident.get('state_sha256')} | "
                f"physics_sha256={ident.get('physics_sha256')}"
            )
            id_lines.append(
                f"  input_contract_sha256={ident.get('input_contract_sha256')} | geometry_sha256={ident.get('geometry_sha256')} | contract_sha256={ident.get('contract_sha256')}"
            )
            id_lines.append(
                f"  manifest_body_sha256={self._audit_dict.get('manifest_body_sha256', '--')} | "
                f"audit_sha256={self._audit_dict.get('audit_sha256', '--')}"
            )
        else:
            v2_hist = list(self._controller.v2_job_history())
            id_lines.append(
                f"Audit SHA-256: {self._audit_dict.get('audit_sha256', 'none')} | "
                f"DesignMode: {self._controller.design_mode.value} | "
                f"V2 Dispatched Jobs: {len(v2_hist)}"
            )
            if v2_hist:
                latest_job, status_lbl = v2_hist[0]
                id_lines.append(
                    f"Latest Dispatched V2 Job ({status_lbl}): job_id={latest_job.identity.job_id} | "
                    f"contract_sha256={latest_job.identity.contract_sha256[:16]}"
                )
            elif not self._audit_dict:
                id_lines.append("No remote 3D result archive imported for current state yet (all 7 gates PENDING_3D_SOLVE).")
        self._identity_box.setPlainText("\n".join(id_lines))

        gates_map = self._audit_dict.get("gates") or {}
        self._gate_table.setRowCount(len(REMOTE_3D_GATE_IDS))
        for i, gid in enumerate(REMOTE_3D_GATE_IDS):
            gdata = gates_map.get(gid) if isinstance(gates_map, Mapping) else None
            if not isinstance(gdata, Mapping):
                gdata = {
                    "gate_id": gid,
                    "status": "PENDING_3D_SOLVE",
                    "artifact_rel_path": "--",
                    "artifact_present": False,
                    "artifact_sha256": None,
                    "checks": {},
                    "live_metrics": {},
                    "reasons": ("Awaiting verified remote 3D solver artifact",),
                }
            status_s = str(gdata.get("status", "PENDING_3D_SOLVE"))
            if self._unapplied:
                if status_s == "PASS":
                    status_s = "NOT APPLIED"
            else:
                status_s = effective_remote_status(st, ver, gid, status_s)
            gdata = dict(gdata, status=status_s)
            sha_s = str(gdata.get("artifact_sha256") or "--")
            metrics_s = _summarize_gate_metrics(gid, gdata.get("live_metrics") or {})
            reasons_s = "; ".join(str(r) for r in (gdata.get("reasons") or ())) or "—"
            vals = (
                _GATE_LABELS.get(gid, gid),
                status_s,
                str(gdata.get("artifact_rel_path") or "--"),
                sha_s[:16] if sha_s != "--" else "--",
                metrics_s,
                reasons_s,
            )
            for j, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(sha_s if j == 3 else text)
                if j == 0:
                    item.setData(QtCore.Qt.ItemDataRole.UserRole, (gid, dict(gdata)))
                if j == 1:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    col = (
                        pal.pass_fg
                        if status_s == "PASS"
                        else (pal.fail_fg if status_s == "REJECT" else pal.warn_fg)
                    )
                    item.setForeground(QtGui.QBrush(QtGui.QColor(col)))
                self._gate_table.setItem(i, j, item)
        self._gate_table.resizeColumnsToContents()
        if self._gate_table.rowCount() > 0:
            self._gate_table.selectRow(0)
            self._on_gate_selected(0, 0, -1, -1)

    @QtCore.Slot(int, int, int, int)
    def _on_gate_selected(self, row: int, _col: int, _prev_r: int, _prev_c: int) -> None:
        if row < 0 or row >= self._gate_table.rowCount():
            return
        item = self._gate_table.item(row, 0)
        if item is None:
            return
        payload = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if not payload:
            return
        gid, gdata = payload
        self._detail_text.setPlainText(_format_gate_detail(gid, gdata))
