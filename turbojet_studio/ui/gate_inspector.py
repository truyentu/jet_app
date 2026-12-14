"""Deterministic 124-Gate Inspector (102 HARD_BLOCK + 22 WARNING) & Honest 3D Pending Tracker.

Strictly obeys CFD Forge governance (#060 p.3, 6; GATE-08-07 & GATE-08-11):
  - Displays authoritative verdicts strictly from `ASTGateEngine` (`PASS / FAIL / WARNING / ERROR`)
    without allowing any manual override or LLM self-approval.
  - Supports interactive filtering across:
      `ALL` | `PASS` | `FAIL` | `WARNING` | `PENDING_3D_SOLVE`
    plus subsystem (`01..08`), severity (`HARD_BLOCK` / `WARNING`), and text search.
  - Displays the 7 read-only Remote 3D Solver Contract Gates (`G3.1, G4.1..G4.5, G5.1`)
    honestly as `PENDING_3D_SOLVE` until genuine remote CFD/FEA/ROSS results are imported.
"""

from __future__ import annotations

from turbojet_studio.core.verification_status import (
    EvidenceStatus, VerificationSummary, evaluate_verification_status, effective_remote_status,
)

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.ast_gate_engine import GateEvaluationResult, GateReport
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import GateSpec, MasterGraph, SUBSYSTEM_IDS
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette

STATUS_FILTER_OPTIONS: Tuple[str, ...] = (
    "ALL",
    "PASS",
    "FAIL",
    "WARNING",
    "PENDING_3D_SOLVE",
)

# Default 7 JE-180 Remote 3D solver contract gates if json is absent
_FALLBACK_REMOTE_3D_GATES: Tuple[Tuple[str, str], ...] = (
    ("G3_1_step_brep_check", "CadQuery OpenCascade STEP BRepCheck"),
    ("G4_1_compressor_3d_cfd", "SU2 3D Compressor RANS/URANS"),
    ("G4_2_combustor_3d_reacting_cfd", "OpenFOAM 3D Reacting Combustor + P1"),
    ("G4_3_turbine_3d_cfd_cht", "SU2/OpenFOAM 3D Turbine CFD + CHT"),
    ("G4_4_3d_fea_campbell_creep", "CalculiX 3D Cyclic FEA + Creep"),
    ("G4_5_ross_timoshenko", "ROSS Timoshenko Rotordynamics"),
    ("G5_1_inlet_nozzle_3d_cfd", "OpenFOAM Wellborn S-Duct + Nozzle"),
)


def _load_readonly_remote_3d_contracts(repo_root: Path) -> Tuple[Tuple[str, str, str], ...]:
    """Read `cfd/solver_contract_status.json` strictly read-only."""
    path = repo_root / "cfd" / "solver_contract_status.json"
    if not path.is_file():
        return tuple((gid, "PENDING_3D_SOLVE", desc) for gid, desc in _FALLBACK_REMOTE_3D_GATES)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        raw = doc.get("live_3d_solver_gates", {})
        if isinstance(raw, dict) and raw:
            rows: List[Tuple[str, str, str]] = []
            for gid, info in raw.items():
                if isinstance(info, dict):
                    st = str(info.get("status", "PENDING_3D_SOLVE"))
                    art = str(info.get("expected_artifact", ""))
                    rows.append((str(gid), st, art))
            if rows:
                return tuple(rows)
    except (OSError, ValueError, TypeError):
        pass
    return tuple((gid, "PENDING_3D_SOLVE", desc) for gid, desc in _FALLBACK_REMOTE_3D_GATES)


def classify_pending_3d_reason(gate_id: str, state: Optional[DesignState]) -> Optional[str]:
    """Return a concise `PENDING_3D_SOLVE` tag reason if a schema gate awaits remote 3D/physical verification."""
    if state is None:
        return None
    pending_3d = int(state["remote_3d_gates_pending_count"] or 0)
    ross_done = bool(state["remote_ross_completed"])
    fea3d_done = bool(state["remote_3d_fea_completed"])
    calc_done = bool(state["calculix_3d_inherent_strain_verified"])
    hil_done = bool(state["hil_verification_completed"])
    bp0_done = bool(state["qa_build_plate_zero_qualified"])
    comp_cfd_done = bool(state["cfd_run_completed"])
    comb_cfd_done = bool(state["comb_cfd_run_completed"])
    turb_cfd_done = bool(state["turb_cfd_run_completed"])

    if gate_id == "GATE-02-12" and pending_3d > 0 and not comp_cfd_done:
        return "PENDING_3D_SOLVE (SU2 3D Comp CFD)"
    if gate_id == "GATE-03-12" and pending_3d > 0 and not comb_cfd_done:
        return "PENDING_3D_SOLVE (OpenFOAM 3D Comb CFD)"
    if gate_id == "GATE-04-11" and pending_3d > 0 and not turb_cfd_done:
        return "PENDING_3D_SOLVE (SU2/OF 3D Turb CFD)"
    if gate_id in ("GATE-08-11", "GATE-08-14", "GATE-08-15") and pending_3d > 0:
        return f"PENDING_3D_SOLVE ({pending_3d} remote 3D)"
    if gate_id in ("GATE-05-06", "GATE-05-07") and not ross_done:
        return "PENDING_3D_SOLVE (ROSS / 3D FEA)"
    if gate_id == "GATE-05-12" and (not ross_done or (pending_3d > 0 and not fea3d_done)):
        return "PENDING_3D_SOLVE (ROSS / CalculiX 3D FEA)"
    if gate_id in ("GATE-07-09", "GATE-07-16") and not calc_done:
        return "PENDING_3D_SOLVE (CalculiX Inherent Strain)"
    if gate_id == "GATE-07-14" and (not calc_done or not bp0_done):
        return "PENDING_3D_SOLVE (Inherent Strain / Build Plate #0)"
    if gate_id == "GATE-06-13" and not hil_done:
        return "PENDING_3D_SOLVE (HIL / 3D S-Duct CFD)"
    return None


def _resolve_remote_3d_gate_statuses(
    gate_ids: Tuple[str, ...],
    state: DesignState,
) -> Dict[str, str]:
    """Map each Remote 3D Contract Gate honestly from live contract audit or DesignState flags."""
    audit_ctx = state.auxiliary_context.get("remote_3d_contract_audit")
    if isinstance(audit_ctx, Mapping):
        raw_gates = audit_ctx.get("gates")
        if isinstance(raw_gates, Mapping) and raw_gates:
            explicit_audit: Dict[str, str] = {}
            for gid in gate_ids:
                info = raw_gates.get(gid)
                if isinstance(info, Mapping) and "status" in info:
                    explicit_audit[gid] = str(info["status"])
                else:
                    explicit_audit[gid] = "PENDING_3D_SOLVE"
            return explicit_audit

    # Legacy completion flags indicate named solver runs only. Neither the aggregate
    # pass count nor a baseline CAD boolean identifies a successful remote job.
    flags = {
        "G4_1_compressor_3d_cfd": "cfd_run_completed",
        "G4_2_combustor_3d_reacting_cfd": "comb_cfd_run_completed",
        "G4_3_turbine_3d_cfd_cht": "turb_cfd_run_completed",
        "G4_4_3d_fea_campbell_creep": "remote_3d_fea_completed",
        "G4_5_ross_timoshenko": "remote_ross_completed",
        "G5_1_inlet_nozzle_3d_cfd": "s_duct_3d_cfd_verified",
    }
    legacy = state.auxiliary_context.get("design_mode") != "blank_sheet"
    unknown = "PENDING_3D_SOLVE" if state["remote_3d_gates_pending_count"] else "PENDING_VERIFICATION"
    return {gid: "PASS" if legacy and gid in flags and state[flags[gid]] else unknown for gid in gate_ids}


class GateInspectorWidget(QtWidgets.QWidget):
    """Right-hand inspector table for all 124 deterministic gates + 7 remote 3D contract gates."""

    gate_selected = QtCore.Signal(str)          # gate_id
    ai_fix_gate_requested = QtCore.Signal(str)  # gate_id (1-Click AI Diagnose & What-If Fix)
    cae_evidence_requested = QtCore.Signal()    # Detailed 7-gate V1/V2 CAE Evidence Viewer

    def __init__(self, graph: MasterGraph, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._graph = graph
        self._report: Optional[GateReport] = None
        self.verification_summary: Optional[VerificationSummary] = None
        self._state: Optional[DesignState] = None
        self._remote_3d_defs = _load_readonly_remote_3d_contracts(graph.repo_root)
        self._row_by_gate_id: Dict[str, int] = {}
        self._gate_ids_ordered: Tuple[str, ...] = tuple(g.gate_id for g in graph.gates)
        self._pending_tags: Dict[str, Optional[str]] = {}
        self._result_by_id: Dict[str, GateEvaluationResult] = {}
        self._selected_gate_id: Optional[str] = None
        self._theme_name: str = DEFAULT_THEME

        self._build_ui()
        self.apply_theme(DEFAULT_THEME)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # --- Verdict & KPI Summary Banner ---
        banner = QtWidgets.QFrame(self)
        self._banner = banner
        banner.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        b_layout = QtWidgets.QVBoxLayout(banner)
        b_layout.setContentsMargins(8, 5, 8, 5)
        b_layout.setSpacing(2)

        self._verdict_pill = QtWidgets.QLabel("PENDING_3D_SOLVE")
        b_layout.addWidget(self._verdict_pill)

        self._summary_lbl = QtWidgets.QLabel("124 Gates: 102 HARD_BLOCK | 22 WARNING")
        self._summary_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        b_layout.addWidget(self._summary_lbl, stretch=1)
        root.addWidget(banner)

        # --- Filter Toolbar ---
        filt_row1 = QtWidgets.QHBoxLayout()
        filt_row1.setSpacing(3)

        self._status_buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._status_btn_group = QtWidgets.QButtonGroup(self)
        self._status_btn_group.setExclusive(True)
        for mode in STATUS_FILTER_OPTIONS:
            short_lbl = "3D" if mode == "PENDING_3D_SOLVE" else ("WARN" if mode == "WARNING" else mode)
            btn = QtWidgets.QPushButton(short_lbl)
            btn.setCheckable(True)
            btn.setToolTip(f"Filter deterministic gates by status: {mode}")
            btn.setStyleSheet("QPushButton { padding: 2px 4px; font-size: 10.5px; min-width: 36px; }")
            if mode == "ALL":
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False, m=mode: self._apply_filters())
            self._status_btn_group.addButton(btn)
            self._status_buttons[mode] = btn
            filt_row1.addWidget(btn)
        root.addLayout(filt_row1)

        filt_row2 = QtWidgets.QHBoxLayout()
        filt_row2.setSpacing(5)

        self._sev_combo = QtWidgets.QComboBox()
        self._sev_combo.addItems(["ALL", "HARD_BLOCK", "WARNING"])
        self._sev_combo.currentTextChanged.connect(lambda _t: self._apply_filters())
        filt_row2.addWidget(QtWidgets.QLabel("Sev:"))
        filt_row2.addWidget(self._sev_combo)

        self._sub_combo = QtWidgets.QComboBox()
        self._sub_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._sub_combo.setMinimumContentsLength(10)
        self._sub_combo.addItem("All 01..08", "ALL")
        for sub_id in SUBSYSTEM_IDS:
            self._sub_combo.addItem(sub_id, sub_id)
        self._sub_combo.currentIndexChanged.connect(lambda _i: self._apply_filters())
        filt_row2.addWidget(QtWidgets.QLabel("Sub:"))
        filt_row2.addWidget(self._sub_combo)

        self._search_edit = QtWidgets.QLineEdit()
        self._search_edit.setMinimumWidth(80)
        self._search_edit.setPlaceholderText("Filter ID / name / #ref...")
        self._search_edit.textChanged.connect(lambda _t: self._apply_filters())
        filt_row2.addWidget(self._search_edit, stretch=1)
        root.addLayout(filt_row2)

        # --- Vertical Splitter: 124 Schema Gates + 7 Remote 3D Contract Strip + Detail Box ---
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)

        # 1. Main 124-Gate Table
        self._table = QtWidgets.QTableWidget(len(self._gate_ids_ordered), 6, self)
        self._table.setHorizontalHeaderLabels(
            ["Gate ID", "Sub", "Severity", "AST", "Evidence", "Gate Name"]
        )
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(22)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setColumnWidth(0, 82)
        self._table.setColumnWidth(1, 56)
        self._table.setColumnWidth(2, 78)
        self._table.setColumnWidth(3, 62)
        self._table.setColumnWidth(4, max(165, self._table.fontMetrics().horizontalAdvance("PENDING_VERIFICATION") + 16))
        self._table.horizontalHeader().moveSection(4, 1)

        for row, gate in enumerate(self._graph.gates):
            self._row_by_gate_id[gate.gate_id] = row
            self._table.setItem(row, 0, QtWidgets.QTableWidgetItem(gate.gate_id))
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(gate.subsystem_id))
            sev_item = QtWidgets.QTableWidgetItem(gate.severity)
            self._table.setItem(row, 2, sev_item)
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem("-"))
            self._table.setItem(row, 4, QtWidgets.QTableWidgetItem("-"))
            self._table.setItem(row, 5, QtWidgets.QTableWidgetItem(gate.name))

        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self._table)

        # 2. Honest Remote 3D Contract Gates (G3.1, G4.1..G4.5, G5.1)
        remote_box = QtWidgets.QGroupBox("Remote 3D Contract Gates (PENDING_3D_SOLVE — GATE-08-11)")
        r_layout = QtWidgets.QVBoxLayout(remote_box)
        r_layout.setContentsMargins(6, 6, 6, 6)
        r_layout.setSpacing(4)

        self._remote_table = QtWidgets.QTableWidget(len(self._remote_3d_defs), 3, remote_box)
        self._remote_table.setHorizontalHeaderLabels(["3D Contract Gate", "Status", "Artifact / Live Audit"])
        self._remote_table.verticalHeader().setVisible(False)
        self._remote_table.verticalHeader().setDefaultSectionSize(21)
        self._remote_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._remote_table.horizontalHeader().setStretchLastSection(True)
        self._remote_table.setColumnWidth(0, 128)
        self._remote_table.setColumnWidth(1, 96)
        self._remote_table.setMinimumHeight(76)
        for idx, (gid, st, art) in enumerate(self._remote_3d_defs):
            self._remote_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(gid))
            st_item = QtWidgets.QTableWidgetItem(st)
            st_item.setForeground(QtGui.QBrush(QtGui.QColor("#fbbf24")))
            self._remote_table.setItem(idx, 1, st_item)
            self._remote_table.setItem(idx, 2, QtWidgets.QTableWidgetItem(art))
        r_layout.addWidget(self._remote_table)
        splitter.addWidget(remote_box)

        # 3. Deterministic Gate Expression, PDF Evidence & 1-Click AI Fix Action Bar
        detail_box = QtWidgets.QWidget(self)
        d_layout = QtWidgets.QVBoxLayout(detail_box)
        d_layout.setContentsMargins(0, 2, 0, 0)
        d_layout.setSpacing(4)

        d_hdr = QtWidgets.QHBoxLayout()
        d_hdr.setContentsMargins(0, 0, 0, 0)
        d_hdr.setSpacing(6)
        self._detail_hdr_lbl = QtWidgets.QLabel("Gate Detail", detail_box)
        self._detail_hdr_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._detail_hdr_lbl.setStyleSheet("font-weight: 600; font-size: 11px;")
        d_hdr.addWidget(self._detail_hdr_lbl, stretch=1)

        self._cae_details_btn = QtWidgets.QPushButton("CAE Details...", detail_box)
        self._cae_details_btn.setObjectName("GateCaeDetailsBtn")
        self._cae_details_btn.setToolTip(
            "Open Detailed 7-Gate Remote 3D CAE Evidence Viewer (JobIdentity, Campbell/FEA, ROSS, CFD/CHT)."
        )
        self._cae_details_btn.clicked.connect(self.cae_evidence_requested.emit)
        d_hdr.addWidget(self._cae_details_btn)

        self._ai_fix_btn = QtWidgets.QPushButton("AI Fix Gate", detail_box)
        self._ai_fix_btn.setObjectName("GateAIFixBtn")
        self._ai_fix_btn.setEnabled(False)
        self._ai_fix_btn.setToolTip(
            "1-Click Local-RAG + FastMDAPipeline What-If Diagnosis for the selected gate "
            "(proposes ranked HITL Diff Cards; never auto-applies or overrides gates)."
        )
        self._ai_fix_btn.clicked.connect(self._on_ai_fix_clicked)
        d_hdr.addWidget(self._ai_fix_btn)
        d_layout.addLayout(d_hdr)

        self._detail_text = QtWidgets.QPlainTextEdit(detail_box)
        self._detail_text.setReadOnly(True)
        self._detail_text.setMinimumHeight(56)
        self._detail_text.setMaximumHeight(130)
        self._detail_text.setPlaceholderText("Select any gate to inspect deterministic AST expression, live variable values, and PDF #ID citations.")
        d_layout.addWidget(self._detail_text, stretch=1)
        splitter.addWidget(detail_box)

        splitter.setSizes([310, 120, 110])
        root.addWidget(splitter, stretch=1)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._banner.setStyleSheet(
            f"QFrame {{ background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 6px; }}"
        )
        self._summary_lbl.setStyleSheet(
            f"color: {pal.text_primary}; font-weight: 600; font-size: 10px; background: transparent;"
        )
        hb_col = QtGui.QColor("#b91c1c" if pal.is_light else "#fca5a5")
        w_col = QtGui.QColor("#b45309" if pal.is_light else "#fde68a")
        for row, gate in enumerate(self._graph.gates):
            sev_item = self._table.item(row, 2)
            if sev_item is not None:
                sev_item.setForeground(QtGui.QBrush(hb_col if gate.severity == "HARD_BLOCK" else w_col))
        if self._report is not None and self._state is not None:
            self.update_report(self._report, self._state)
        else:
            self._verdict_pill.setStyleSheet(
                f"background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
                "font-weight: 700; padding: 3px 9px; border-radius: 4px;"
            )
            for idx in range(self._remote_table.rowCount()):
                st_it = self._remote_table.item(idx, 1)
                if st_it is not None:
                    st_it.setForeground(QtGui.QBrush(QtGui.QColor(pal.warn_fg)))
        self._refresh_ai_fix_button()

    @property
    def ai_fix_button(self) -> QtWidgets.QPushButton:
        return self._ai_fix_btn

    @property
    def selected_gate_id(self) -> Optional[str]:
        return self._selected_gate_id

    def _refresh_ai_fix_button(self) -> None:
        pal = get_palette(self._theme_name)
        gid = self._selected_gate_id
        if not gid:
            self._ai_fix_btn.setEnabled(False)
            self._ai_fix_btn.setText("AI Fix Gate")
            self._ai_fix_btn.setStyleSheet(
                f"QPushButton {{ background-color: {pal.bg_header}; color: {pal.text_muted}; "
                f"border: 1px solid {pal.border}; border-radius: 4px; padding: 2px 8px; font-size: 10.5px; font-weight: 600; }}"
            )
            return
        res = self._result_by_id.get(gid)
        st = res.status if res is not None else ""
        self._ai_fix_btn.setEnabled(True)
        if st in ("FAIL", "ERROR"):
            self._ai_fix_btn.setText(f"AI Fix {gid}")
            self._ai_fix_btn.setStyleSheet(
                f"QPushButton {{ background-color: {pal.accent_blue}; color: #ffffff; border: none; "
                "border-radius: 4px; padding: 2px 8px; font-size: 10.5px; font-weight: 700; }"
                f"QPushButton:hover {{ background-color: {pal.accent_blue_hover}; }}"
            )
        elif st == "WARNING":
            self._ai_fix_btn.setText(f"AI Fix {gid} (W)")
            self._ai_fix_btn.setStyleSheet(
                f"QPushButton {{ background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
                "border-radius: 4px; padding: 2px 8px; font-size: 10.5px; font-weight: 700; }"
            )
        else:
            self._ai_fix_btn.setText(f"AI Inspect {gid}")
            self._ai_fix_btn.setStyleSheet(
                f"QPushButton {{ background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
                f"border: 1px solid {pal.accent_blue}; border-radius: 4px; padding: 2px 8px; font-size: 10.5px; font-weight: 600; }}"
            )

    def _on_ai_fix_clicked(self) -> None:
        if self._selected_gate_id:
            self.ai_fix_gate_requested.emit(self._selected_gate_id)

    @property
    def total_gate_rows(self) -> int:
        return self._table.rowCount()

    @property
    def remote_3d_gate_count(self) -> int:
        return self._remote_table.rowCount()

    @property
    def remote_3d_pending_count(self) -> int:
        cnt = 0
        for row in range(self._remote_table.rowCount()):
            item = self._remote_table.item(row, 1)
            if item is not None and item.text() == "PENDING_3D_SOLVE":
                cnt += 1
        return cnt

    def remote_gate_status(self, gate_id: str) -> Optional[str]:
        for row in range(self._remote_table.rowCount()):
            id_item = self._remote_table.item(row, 0)
            st_item = self._remote_table.item(row, 1)
            if id_item is not None and st_item is not None and id_item.text() == gate_id:
                return st_item.text()
        return None

    def active_status_filter(self) -> str:
        for mode, btn in self._status_buttons.items():
            if btn.isChecked():
                return mode
        return "ALL"

    def set_status_filter(self, mode: str) -> None:
        norm = mode.strip().upper()
        if norm not in self._status_buttons:
            raise ValueError(f"Unsupported status filter {mode!r}; expected one of {STATUS_FILTER_OPTIONS}")
        self._status_buttons[norm].setChecked(True)
        self._apply_filters()

    def set_severity_filter(self, severity: str) -> None:
        idx = self._sev_combo.findText(severity)
        if idx < 0:
            raise ValueError(f"Unsupported severity filter {severity!r}")
        self._sev_combo.setCurrentIndex(idx)

    def set_subsystem_filter(self, subsystem_id: str) -> None:
        idx = self._sub_combo.findData(subsystem_id)
        if idx < 0:
            raise ValueError(f"Unsupported subsystem filter {subsystem_id!r}")
        self._sub_combo.setCurrentIndex(idx)

    def set_search_text(self, text: str) -> None:
        self._search_edit.setText(text)

    def select_gate(self, gate_id: str) -> bool:
        """Scroll directly to `gate_id`, resetting filters if needed, and display its deterministic AST detail."""
        row = self._row_by_gate_id.get(gate_id)
        if row is None:
            return False
        if self._table.isRowHidden(row):
            self.set_status_filter("ALL")
            self.set_severity_filter("ALL")
            self.set_subsystem_filter("ALL")
            self.set_search_text("")
        self._table.selectRow(row)
        item = self._table.item(row, 0)
        if item is not None:
            self._table.scrollToItem(item, QtWidgets.QAbstractItemView.ScrollHint.PositionAtCenter)
        self._on_selection_changed()
        return True

    def visible_gate_ids(self) -> Tuple[str, ...]:
        visible: List[str] = []
        for gid in self._gate_ids_ordered:
            row = self._row_by_gate_id[gid]
            if not self._table.isRowHidden(row):
                visible.append(gid)
        return tuple(visible)

    def update_report(self, report: GateReport, state: DesignState) -> None:
        """Refresh all 124 gate rows and 7 remote 3D contract rows from deterministic outputs."""
        self._report = report
        self._state = state
        self._result_by_id = {r.gate_id: r for r in report.results}
        evidence = evaluate_verification_status(state, report, self._graph)
        self.verification_summary = evidence

        # Update overall verdict pill
        pal = get_palette(self._theme_name)
        verdict = report.overall_verdict
        if evidence.design_freeze_ready:
            pill_style = (
                f"background-color: {pal.pass_bg}; color: {pal.pass_fg}; border: 1px solid {pal.pass_border}; "
                "font-weight: 700; padding: 3px 9px; border-radius: 4px;"
            )
        elif verdict == "PENDING_3D_SOLVE":
            pill_style = (
                f"background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
                "font-weight: 700; padding: 3px 9px; border-radius: 4px;"
            )
        else:
            pill_style = (
                f"background-color: {pal.fail_bg}; color: {pal.fail_fg}; border: 1px solid {pal.fail_border}; "
                "font-weight: 700; padding: 3px 9px; border-radius: 4px;"
            )
        self._verdict_pill.setText("AST " + verdict)
        self._verdict_pill.setStyleSheet(pill_style + "font-size: 10px;")

        pending_3d = int(state["remote_3d_gates_pending_count"] or 0)
        summary_txt = evidence.headline.replace(" | ", "\n")
        summary_txt += f"\nManufacturing: {'READY' if evidence.manufacturing_ready else 'BLOCKED'}"
        self._summary_lbl.setText(summary_txt)
        self._summary_lbl.setToolTip(summary_txt + "\n" + "\n".join(evidence.blocking_reasons))

        status_colors = {
            "PASS": QtGui.QColor(pal.pass_fg),
            "FAIL": QtGui.QColor(pal.fail_fg),
            "ERROR": QtGui.QColor(pal.fail_fg),
            "WARNING": QtGui.QColor(pal.warn_fg),
        }

        pending_schema_count = 0
        for res in report.results:
            row = self._row_by_gate_id[res.gate_id]
            st_item = self._table.item(row, 3)
            if st_item is not None:
                st_item.setText(res.status)
                st_item.setForeground(QtGui.QBrush(status_colors.get(res.status, QtGui.QColor(pal.text_primary))))
                font = st_item.font()
                font.setBold(res.status in ("FAIL", "ERROR", "WARNING", "PASS"))
                st_item.setFont(font)

            p_tag = classify_pending_3d_reason(res.gate_id, state)
            if not p_tag and pending_3d and evidence.by_id(res.gate_id).status == EvidenceStatus.PENDING_VERIFICATION:
                p_tag = evidence.by_id(res.gate_id).reason
            self._pending_tags[res.gate_id] = p_tag
            if p_tag is not None:
                pending_schema_count += 1
            p_item = self._table.item(row, 4)
            if p_item is not None:
                item = evidence.by_id(res.gate_id)
                p_item.setText(item.status.name)
                p_item.setToolTip(item.reason)
                color = {EvidenceStatus.PASS_VERIFIED: pal.pass_fg,
                         EvidenceStatus.PASS_PRELIMINARY: pal.text_primary,
                         EvidenceStatus.FAIL: pal.warn_fg if res.status == "WARNING" else pal.fail_fg,
                         EvidenceStatus.STALE: pal.fail_fg}.get(item.status, pal.warn_fg)
                p_item.setForeground(QtGui.QBrush(QtGui.QColor(color)))

        # Update filter button badges with concise live counts
        pass_cnt = sum(1 for r in report.results if r.status == "PASS")
        fail_cnt = sum(1 for r in report.results if r.status in ("FAIL", "ERROR"))
        warn_cnt = sum(1 for r in report.results if r.status == "WARNING")
        self._status_buttons["ALL"].setText(f"ALL ({report.total_gates})")
        self._status_buttons["PASS"].setText(f"PASS ({pass_cnt})")
        self._status_buttons["FAIL"].setText(f"FAIL ({fail_cnt})")
        self._status_buttons["WARNING"].setText(f"WARN ({warn_cnt})")
        self._status_buttons["PENDING_3D_SOLVE"].setText(f"3D ({pending_schema_count})")
        self._status_buttons["PENDING_3D_SOLVE"].setToolTip(
            f"PENDING_3D_SOLVE: {pending_schema_count} schema gates / {pending_3d} remote 3D contract gates"
        )

        # Update 7 remote 3D solver contract rows honestly from live contract audit or DesignState flags
        remote_ids = tuple(
            self._remote_table.item(idx, 0).text()
            for idx in range(self._remote_table.rowCount())
            if self._remote_table.item(idx, 0) is not None
        )
        remote_statuses = _resolve_remote_3d_gate_statuses(remote_ids, state)
        audit_ctx = state.auxiliary_context.get("remote_3d_contract_audit")
        audit_gates = (
            audit_ctx.get("gates")
            if isinstance(audit_ctx, Mapping) and isinstance(audit_ctx.get("gates"), Mapping)
            else None
        )
        default_artifacts = {gid: art for gid, _st, art in self._remote_3d_defs}
        remote_colors = {
            "PASS": QtGui.QColor(pal.pass_fg),
            "REJECT": QtGui.QColor(pal.fail_fg),
            "PENDING_3D_SOLVE": QtGui.QColor(pal.warn_fg),
            "UNQUEUED": QtGui.QColor(pal.text_muted),
        }
        for idx in range(self._remote_table.rowCount()):
            id_item = self._remote_table.item(idx, 0)
            st_item = self._remote_table.item(idx, 1)
            art_item = self._remote_table.item(idx, 2)
            if id_item is None or st_item is None:
                continue
            gid = id_item.text()
            st_text = remote_statuses.get(gid, "PENDING_3D_SOLVE")
            flag_only = not audit_gates and st_text == "PASS" and not evidence.stale_3d
            if not flag_only:
                st_text = effective_remote_status(state, evidence, gid, st_text)
            st_item.setText(st_text)
            st_item.setToolTip("Legacy solver completion flag only. No verified audit." if flag_only else st_text)
            color = QtGui.QColor(pal.warn_fg) if flag_only else remote_colors.get(st_text, QtGui.QColor(pal.warn_fg))
            st_item.setForeground(QtGui.QBrush(color))
            if art_item is not None:
                if audit_gates is not None and isinstance(audit_gates.get(gid), Mapping):
                    ginfo = audit_gates[gid]
                    art_rel = str(ginfo.get("artifact_rel_path", default_artifacts.get(gid, "")))
                    reasons = ginfo.get("reasons", ())
                    metrics = ginfo.get("live_metrics", {})
                    if st_text == "REJECT" and reasons:
                        detail = f"{art_rel} | REJECT: {reasons[0]}"
                    elif st_text == "PASS" and isinstance(metrics, Mapping) and metrics:
                        m_parts = [f"{k}={v}" for k, v in list(metrics.items())[:3] if v is not None]
                        detail = f"{art_rel} | " + (", ".join(m_parts) if m_parts else "VERIFIED")
                    else:
                        detail = default_artifacts.get(gid, art_rel)
                    art_item.setText(detail)
                    art_item.setToolTip(detail)
                else:
                    detail = "Legacy completion flag only — unverified" if flag_only else default_artifacts.get(gid, "")
                    art_item.setText(detail)
                    art_item.setToolTip(detail)

        self._apply_filters()
        self._on_selection_changed()

    def _apply_filters(self) -> None:
        status_mode = self.active_status_filter()
        sev_mode = self._sev_combo.currentText()
        sub_mode = self._sub_combo.currentData()
        query = self._search_edit.text().strip().lower()

        for gate in self._graph.gates:
            row = self._row_by_gate_id[gate.gate_id]
            res = self._result_by_id.get(gate.gate_id)
            p_tag = self._pending_tags.get(gate.gate_id)

            show = True
            if sev_mode != "ALL" and gate.severity != sev_mode:
                show = False
            if show and sub_mode != "ALL" and gate.subsystem_id != sub_mode:
                show = False
            if show and status_mode != "ALL":
                if status_mode == "PENDING_3D_SOLVE":
                    show = p_tag is not None
                elif res is None:
                    show = False
                elif status_mode == "PASS":
                    show = res.status == "PASS"
                elif status_mode == "FAIL":
                    show = res.status in ("FAIL", "ERROR")
                elif status_mode == "WARNING":
                    show = res.status == "WARNING"
            if show and query:
                ev_ids = " ".join(f"#{ev.get('id', '')}" for ev in gate.evidence)
                haystack = f"{gate.gate_id} {gate.subsystem_id} {gate.name} {gate.expression} {ev_ids} {p_tag or ''} {self._table.item(row, 4).text()}".lower()
                if query not in haystack:
                    show = False

            self._table.setRowHidden(row, not show)

        # Clear detail box if currently selected row became hidden by active filters
        sel_rows = self._table.selectionModel().selectedRows()
        if sel_rows and self._table.isRowHidden(sel_rows[0].row()):
            self._table.clearSelection()
            self._selected_gate_id = None
            self._detail_text.clear()
            self._refresh_ai_fix_button()

    def _on_selection_changed(self) -> None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            self._selected_gate_id = None
            self._refresh_ai_fix_button()
            return
        row = rows[0].row()
        gid_item = self._table.item(row, 0)
        if gid_item is None:
            return
        gid = gid_item.text()
        self._selected_gate_id = gid
        self._refresh_ai_fix_button()
        self.gate_selected.emit(gid)
        gate: GateSpec = self._graph.gates_by_id[gid]
        res = self._result_by_id.get(gid)
        p_tag = self._pending_tags.get(gid)

        ev_parts: List[str] = []
        for ev in gate.evidence:
            eid = ev.get("id", "?")
            pgs = ev.get("pages", [])
            ev_parts.append(f"#{eid} p.{pgs}")
        ev_str = ", ".join(ev_parts) if ev_parts else "See schema spec"

        lines = [
            f"{gate.gate_id} [{gate.severity}] ({gate.subsystem_id}) — {gate.name}",
            f"Deterministic Status: {res.status if res else 'N/A'}" + (f" | {p_tag}" if p_tag else ""),
            f"Evidence: {self._table.item(row, 4).text()} | {self._table.item(row, 4).toolTip()}",
            f"AST Expression: {gate.expression}",
            f"PDF Evidence: {ev_str}",
        ]
        if res is not None:
            if res.error_detail:
                lines.append(f"Error Detail: {res.error_detail}")
            snap_pairs = ", ".join(f"{k}={v}" for k, v in sorted(res.var_snapshot.items()))
            lines.append(f"Live Snapshot: {snap_pairs}")
        self._detail_text.setPlainText("\n".join(lines))
