"""Component & Manufacturing Specification Inspector Tab (All 690 Parameters + Mfg Cards).

Exposes every single parameter of the live `DesignState` across all 8 subsystems (`01..08`)
so engineers can inspect detailed component calculations AND recommended hybrid LPBF + CNC +
Heat Treatment + GD&T + QA Coupon specifications directly inside the GUI, plus export the
complete Engineering & Manufacturing Dossier in one click.
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import (
    CANONICAL_BUS_VARS,
    MasterGraph,
    ParameterSpec,
    SUBSYSTEM_IDS,
)
from turbojet_studio.reports.dossier_exporter import parameter_sources
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette

_SUBSYSTEM_SHORT: Tuple[Tuple[str, str], ...] = (
    ("ALL", "All (690)"),
    ("01_cycle_thermo_cht", "01 Cycle"),
    ("02_compressor_diffuser", "02 Comp"),
    ("03_combustor_injection", "03 Comb"),
    ("04_turbine_hot_section", "04 Turb"),
    ("05_fea_rotordynamics", "05 FEA/Rot"),
    ("06_inlet_nozzle_control", "06 Noz/Ctrl"),
    ("07_dfam_mfg_qa", "07 Mfg/QA"),
    ("08_software_arch_llm_mdo", "08 Arch/AI"),
)


def _fmt_cell(val: Any) -> str:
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
            return f"{fv:,.1f}"
        if av >= 100.0:
            return f"{fv:.3f}"
        if av >= 1.0:
            return f"{fv:.4f}"
        return f"{fv:.6f}"
    return str(val)


class ComponentSpecWidget(QtWidgets.QWidget):
    """Tabbed inspector for all 690 engine & manufacturing parameters + live Mfg Recommendation Cards."""

    export_dossier_requested = QtCore.Signal()

    def __init__(
        self,
        graph: MasterGraph,
        *,
        catalog_repository=None,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ComponentSpecWidget")
        self._graph = graph
        self._catalog_repository = catalog_repository
        self._theme_name = theme_name
        self._computed_set: FrozenSet[str] = frozenset()
        self._bus_set: FrozenSet[str] = frozenset(CANONICAL_BUS_VARS)
        self._ordered_specs: Tuple[ParameterSpec, ...] = tuple(
            graph.parameters[k]
            for sid in SUBSYSTEM_IDS
            for k in sorted(n for n, s in graph.parameters.items() if s.owner_subsystem == sid)
        )
        self._row_by_name: Dict[str, int] = {sp.name: i for i, sp in enumerate(self._ordered_specs)}
        self._last_state: Optional[DesignState] = None
        self._table_populated: bool = False
        self._mfg_cards: Dict[str, QtWidgets.QLabel] = {}
        self._mfg_frames: List[QtWidgets.QFrame] = []
        self._subview_widgets: Dict[int, QtWidgets.QWidget] = {}
        self._catalog_widget = None
        self._solving = False
        self._bom_widget = None

        self._build_ui()
        self.apply_theme(theme_name)

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)

        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setContentsMargins(2, 0, 2, 0)
        mode_row.setSpacing(6)
        self._view_mode = QtWidgets.QComboBox(self)
        self._view_mode.setObjectName("ComponentSpecModeCombo")
        self._view_mode.addItems([
            "Parameters (690)",
            "Catalogs & Materials",
            "BOM, Geometry & GD&T",
        ])
        self._view_mode.setFixedHeight(23)
        self._view_mode.currentIndexChanged.connect(self._on_view_mode_changed)
        mode_row.addWidget(self._view_mode)
        self._mode_hint_lbl = QtWidgets.QLabel(
            "Subsystem Parameters, COTS Catalogs & Process Materials, Dynamic BOM & Hot->Cold->Mfg Chain",
            self,
        )
        self._mode_hint_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        mode_row.addWidget(self._mode_hint_lbl, stretch=1)
        outer.addLayout(mode_row)

        self._subview_stack = QtWidgets.QStackedWidget(self)
        outer.addWidget(self._subview_stack, stretch=1)

        params_page = QtWidgets.QWidget(self._subview_stack)
        self._subview_stack.addWidget(params_page)
        self._subview_widgets[0] = params_page

        root = QtWidgets.QVBoxLayout(params_page)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(6)

        # --- Top Strip: 4 Live Manufacturing Recommendation Summary Cards (07_dfam_mfg_qa) ---
        cards_row = QtWidgets.QHBoxLayout()
        cards_row.setSpacing(6)
        for key, title in (
            ("lpbf", "LPBF IN718 Window"),
            ("ht", "Heat-Treat & EDM"),
            ("gdt", "CNC Stock & GD&T"),
            ("qa", "Build Plate #0 QA"),
        ):
            frame = QtWidgets.QFrame(self)
            frame.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
            v = QtWidgets.QVBoxLayout(frame)
            v.setContentsMargins(7, 5, 7, 5)
            v.setSpacing(2)
            t_lbl = QtWidgets.QLabel(title, frame)
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet("font-weight: 700; font-size: 11px;")
            body = QtWidgets.QLabel("--", frame)
            body.setWordWrap(True)
            body.setStyleSheet("font-size: 10px;")
            v.addWidget(t_lbl)
            v.addWidget(body)
            cards_row.addWidget(frame, stretch=1)
            self._mfg_frames.append(frame)
            self._mfg_cards[key] = body
        root.addLayout(cards_row)

        # --- Filter Row 1: Subsystem Pills ---
        sub_scroll = QtWidgets.QScrollArea(self)
        sub_scroll.setWidgetResizable(True)
        sub_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sub_scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sub_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sub_scroll.setFixedHeight(32)
        sub_host = QtWidgets.QWidget(sub_scroll)
        sub_row = QtWidgets.QHBoxLayout(sub_host)
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(4)

        self._sub_buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._sub_group = QtWidgets.QButtonGroup(self)
        self._sub_group.setExclusive(True)
        for sid, lbl in _SUBSYSTEM_SHORT:
            btn = QtWidgets.QPushButton(lbl, sub_host)
            btn.setCheckable(True)
            btn.setStyleSheet("QPushButton { padding: 3px 7px; font-size: 11px; }")
            if sid == "ALL":
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False: self._apply_filters())
            self._sub_group.addButton(btn)
            self._sub_buttons[sid] = btn
            sub_row.addWidget(btn)
        sub_row.addStretch(1)
        sub_scroll.setWidget(sub_host)
        root.addWidget(sub_scroll)

        # --- Filter Row 2: Source filter + Guaranteed-width Search + Compact Dossier Button ---
        bar2 = QtWidgets.QHBoxLayout()
        bar2.setSpacing(6)

        bar2.addWidget(QtWidgets.QLabel("Src:"))
        self._src_combo = QtWidgets.QComboBox(self)
        self._src_combo.addItems(["All (690)", "Computed by MDA", "Mfg / Baseline Recs", "Null / Pending", "Bus Vars (32)"])
        self._src_combo.currentTextChanged.connect(lambda _t: self._apply_filters())
        bar2.addWidget(self._src_combo)

        self._search_edit = QtWidgets.QLineEdit(self)
        self._search_edit.setObjectName("ComponentSpecSearchEdit")
        self._search_edit.setMinimumWidth(135)
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setPlaceholderText("Search parameter, unit, LPBF, CNC, TIR, Ra...")
        self._search_edit.textChanged.connect(lambda _t: self._apply_filters())
        bar2.addWidget(self._search_edit, stretch=1)

        self._count_lbl = QtWidgets.QLabel(f"{len(self._ordered_specs)} / {len(self._ordered_specs)}")
        self._count_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        bar2.addWidget(self._count_lbl)

        self._export_btn = QtWidgets.QPushButton("Export Dossier...", self)
        self._export_btn.setObjectName("ExportDossierFromSpecBtn")
        self._export_btn.setToolTip("Export full 7-file Engineering & Manufacturing Dossier (.md/.json/.csv + 2D SVG/PNG)")
        self._export_btn.clicked.connect(self.export_dossier_requested.emit)
        bar2.addWidget(self._export_btn)
        root.addLayout(bar2)

        # --- 690-Parameter Table (populated lazily on first show/query to save ~18 MB RSS & speed up cold start) ---
        self._table = QtWidgets.QTableWidget(0, 7, self)
        self._table.setObjectName("ComponentSpecTable")
        self._table.setHorizontalHeaderLabels(
            ["Parameter", "Subsystem", "Value", "Unit", "Source", "Valid Range", "Engineering Description"]
        )
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(23)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setColumnWidth(0, 195)
        self._table.setColumnWidth(1, 130)
        self._table.setColumnWidth(2, 115)
        self._table.setColumnWidth(3, 72)
        self._table.setColumnWidth(4, 96)
        self._table.setColumnWidth(5, 115)

        root.addWidget(self._table, stretch=1)

    def _ensure_table_populated(self) -> None:
        if self._table_populated:
            return
        self._table_populated = True
        self._table.setRowCount(len(self._ordered_specs))
        for row, sp in enumerate(self._ordered_specs):
            vr = f"[{sp.valid_range[0]:g}, {sp.valid_range[1]:g}]" if sp.valid_range else "-"
            self._table.setItem(row, 0, QtWidgets.QTableWidgetItem(sp.name))
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(sp.owner_subsystem))
            val_item = QtWidgets.QTableWidgetItem(_fmt_cell(sp.je180_golden_value))
            val_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            self._table.setItem(row, 2, val_item)
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem(sp.unit))
            self._table.setItem(row, 4, QtWidgets.QTableWidgetItem("COMPUTED" if sp.name in self._computed_set else "REC / CFG"))
            self._table.setItem(row, 5, QtWidgets.QTableWidgetItem(vr))
            desc_item = QtWidgets.QTableWidgetItem(sp.description)
            desc_item.setToolTip(sp.description)
            self._table.setItem(row, 6, desc_item)
        if self._last_state is not None:
            self._refresh_table_rows(self._last_state)
        self._apply_filters()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        self._ensure_table_populated()
        super().showEvent(event)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        card_qss = (
            f"QFrame {{ background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 5px; }}"
        )
        for f in self._mfg_frames:
            f.setStyleSheet(card_qss)
        if pal.is_light:
            self._export_btn.setStyleSheet(
                "QPushButton { background-color: #eef2ff; color: #4338ca; border: 1px solid #a5b4fc; font-weight: 700; padding: 3px 8px; border-radius: 5px; }"
                "QPushButton:hover { background-color: #e0e7ff; }"
            )
        else:
            self._export_btn.setStyleSheet(
                "QPushButton { background-color: #1e1b4b; color: #c7d2fe; border: 1px solid #6366f1; font-weight: 700; padding: 3px 8px; border-radius: 5px; }"
                "QPushButton:hover { background-color: #312e81; }"
            )
        self._count_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {pal.text_secondary};")
        self._mode_hint_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        for lazy_w in (self._catalog_widget, self._bom_widget):
            if lazy_w is not None:
                lazy_w.apply_theme(theme_name)
        if self._last_state is not None:
            self.update_from_state(self._last_state)

    @property
    def view_mode_combo(self) -> QtWidgets.QComboBox:
        return self._view_mode

    @property
    def catalog_browser_widget(self):
        return self._catalog_widget

    @property
    def bom_chain_widget(self):
        return self._bom_widget

    def set_solving(self, solving):
        self._solving = solving
        if self._bom_widget is not None:
            self._bom_widget.setEnabled(not solving)

    def show_subview(self, name_or_index: Any) -> None:
        """Switch sub-view by index or key ('parameters', 'catalogs', 'bom')."""
        if isinstance(name_or_index, int):
            self._view_mode.setCurrentIndex(name_or_index)
            return
        idx = {"parameters": 0, "catalogs": 1, "bom": 2}.get(str(name_or_index).lower(), 0)
        self._view_mode.setCurrentIndex(idx)

    def _ensure_subview(self, index: int) -> QtWidgets.QWidget:
        if index in self._subview_widgets:
            return self._subview_widgets[index]
        from ..catalogs import DEFAULT_CATALOG
        cat = self._catalog_repository or DEFAULT_CATALOG
        if index == 1:
            from .catalog_material_panel import CatalogMaterialBrowserWidget
            self._catalog_widget = CatalogMaterialBrowserWidget(
                catalog_repository=cat, theme_name=self._theme_name, parent=self._subview_stack
            )
            w = self._catalog_widget
        elif index == 2:
            from .manufacturing_panels import ManufacturingBomChainWidget
            self._bom_widget = ManufacturingBomChainWidget(
                graph=self._graph, catalog_repository=cat, theme_name=self._theme_name, parent=self._subview_stack
            )
            self._bom_widget.setEnabled(not self._solving)
            w = self._bom_widget
        else:
            return self._subview_widgets[0]
        self._subview_stack.addWidget(w)
        self._subview_widgets[index] = w
        return w

    def _on_view_mode_changed(self, index: int) -> None:
        w = self._ensure_subview(index)
        self._subview_stack.setCurrentWidget(w)
        if self._last_state is not None:
            if index == 1 and self._catalog_widget is not None:
                self._catalog_widget.update_from_state(self._last_state)
            elif index == 2 and self._bom_widget is not None:
                self._bom_widget.update_from_state(self._last_state)

    @property
    def total_parameter_rows(self) -> int:
        self._ensure_table_populated()
        return self._table.rowCount()

    def visible_row_count(self) -> int:
        self._ensure_table_populated()
        return sum(1 for r in range(self._table.rowCount()) if not self._table.isRowHidden(r))

    def set_subsystem_filter(self, subsystem_id: str) -> None:
        self._ensure_table_populated()
        if subsystem_id in self._sub_buttons:
            self._sub_buttons[subsystem_id].setChecked(True)
            self._apply_filters()

    def set_search_text(self, text: str) -> None:
        self._ensure_table_populated()
        self._search_edit.setText(text)

    def update_from_state(self, state: DesignState) -> None:
        self._last_state = state
        pal = get_palette(self._theme_name)

        # Update top 4 live Mfg Recommendation summary cards
        self._mfg_cards["lpbf"].setText(
            f"P={float(state['lpbf_laser_power_W']):.0f}W | v={float(state['lpbf_scan_speed_m_s']):.2f}m/s | "
            f"h={float(state['lpbf_hatch_spacing_um']):.0f}µm | t={float(state['lpbf_layer_thickness_um']):.0f}µm\n"
            f"VED={float(state['lpbf_ved_J_mm3']):.1f} J/mm³ | >={float(state['dfam_overhang_min_elev_deg']):.0f}° | "
            f"wall>={float(state['dfam_min_wall_thickness_m'])*1000:.1f}mm | O2<={float(state['lpbf_chamber_o2_max_pct']):.2f}%"
        )
        self._mfg_cards["ht"].setText(
            f"Stress-relief: {float(state['lpbf_stress_relief_temp_K'])-273.15:.0f}°C/{float(state['lpbf_stress_relief_hold_h']):.1f}h on-plate\n"
            f"Wire-EDM={state['wire_edm_cutoff_required']} | HIP {float(state['lpbf_hip_temp_K'])-273.15:.0f}°C/{float(state['lpbf_hip_pressure_MPa']):.0f}MPa/{float(state['lpbf_hip_hold_h']):.0f}h\n"
            f"Age: {state['lpbf_age_treatment_std']}"
        )
        self._mfg_cards["gdt"].setText(
            f"CNC stock: +{float(state['cnc_allowance_bearing_bore_m'])*1000:.1f}mm bore / +{float(state['cnc_allowance_shroud_flange_m'])*1000:.1f}mm flange\n"
            f"TIR<={float(state['gdt_shaft_journal_tir_m'])*1e6:.0f}µm | Coax<={float(state['gdt_bearing_bore_coaxiality_m'])*1e6:.0f}µm | Ra<={float(state['gdt_surface_ra_bearing_bore_um']):.1f}µm\n"
            f"NGV ±{float(state['ngv_throat_tol_pct']):.1f}% | Datums={int(state['hybrid_cnc_datum_count'])}"
        )
        self._mfg_cards["qa"].setText(
            f"Build Plate #0={state['qa_build_plate_zero_qualified']} | Ping-test<={float(state['qa_ping_test_modal_freq_err_max_pct']):.0f}%\n"
            f"SEM Laves/δ={_fmt_cell(state['qa_sem_laves_delta_chain_free'])} | E21 650°C={_fmt_cell(state['qa_astm_e21_650C_ys_MPa'])}\n"
            f"Ti Billet UT={state['qa_ti_billet_ultrasonic_ndt_required']} | NGV Bench={state['qa_ngv_coldflow_bench_verified']}"
        )

        if self._table_populated:
            self._refresh_table_rows(state)
            self._apply_filters()
        cur_idx = self._view_mode.currentIndex()
        if cur_idx == 1 and self._catalog_widget is not None:
            self._catalog_widget.update_from_state(state)
        elif cur_idx == 2 and self._bom_widget is not None:
            self._bom_widget.update_from_state(state)

    def _refresh_table_rows(self, state: DesignState) -> None:
        pal = get_palette(self._theme_name)
        sources = parameter_sources(state, self._graph)
        self._computed_set = frozenset(k for k, src in sources.items() if src in ("MDA", "COMPUTED_MDA"))
        for row, sp in enumerate(self._ordered_specs):
            val = state[sp.name]
            val_item = self._table.item(row, 2)
            src_item = self._table.item(row, 4)
            if val_item is not None:
                origin = state.auxiliary_context.get("parameter_origins", {}).get(sp.name)
                val_item.setText("--" if origin and origin[1] == "unresolved" else _fmt_cell(val))
                if val is None:
                    val_item.setForeground(QtGui.QBrush(QtGui.QColor(pal.warn_fg)))
                elif sp.name in self._computed_set:
                    val_item.setForeground(QtGui.QBrush(QtGui.QColor(pal.accent_blue_soft_fg if pal.is_light else "#38bdf8")))
                else:
                    val_item.setForeground(QtGui.QBrush(QtGui.QColor(pal.text_primary)))
            if src_item is not None:
                if val is None:
                    src_txt = "NULL (PEND)"
                    scol = pal.warn_fg
                elif sp.name in self._computed_set:
                    src_txt = "MDA CALC"
                    scol = pal.pass_fg
                else:
                    src_txt = "MFG / REC" if sp.owner_subsystem == "07_dfam_mfg_qa" else "CONFIG"
                    scol = pal.text_muted
                source = sources[sp.name]
                if source not in ("COMPUTED_MDA", "BASELINE_OR_REC", "NULL_PENDING"):
                    src_txt = source
                src_item.setText(src_txt)
                src_item.setForeground(QtGui.QBrush(QtGui.QColor(scol)))

    def _active_subsystem(self) -> str:
        for sid, btn in self._sub_buttons.items():
            if btn.isChecked():
                return sid
        return "ALL"

    def _apply_filters(self) -> None:
        if not self._table_populated:
            return
        sub = self._active_subsystem()
        src_mode = self._src_combo.currentText()
        q = self._search_edit.text().strip().lower()
        shown = 0
        for row, sp in enumerate(self._ordered_specs):
            val = self._last_state[sp.name] if self._last_state is not None else sp.je180_golden_value
            ok = True
            if sub != "ALL" and sp.owner_subsystem != sub:
                ok = False
            if ok:
                if src_mode.startswith("Computed"):
                    ok = sp.name in self._computed_set and val is not None
                elif src_mode.startswith("Mfg"):
                    ok = sp.name not in self._computed_set and val is not None
                elif src_mode.startswith("Null"):
                    ok = val is None
                elif src_mode.startswith("Bus"):
                    ok = sp.name in self._bus_set
            if ok and q:
                hay = f"{sp.name} {sp.owner_subsystem} {sp.unit} {sp.description} {val}".lower()
                if q not in hay:
                    ok = False
            self._table.setRowHidden(row, not ok)
            if ok:
                shown += 1
        self._count_lbl.setText(f"{shown} / {len(self._ordered_specs)}")
