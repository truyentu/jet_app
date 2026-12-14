"""Mission & 32 Canonical Bus Variable Editor Widget (20-2000 N + Golden JE-180 Loader).

Displays all 32 `CANONICAL_BUS_VARS` locked in `docs/software_specs/00_SCHEMA_CONTRACT.md`:
  - Mission envelope controls (`F_sls_target_N` 20..2000 N, `OD_max_m`, `alt_m`, `M0`)
    with quick scale presets (`20 N`, `150 N`, `800 N JE-180`, `2000 N`) and Golden JE-180 button.
  - Editable `QDoubleSpinBox` widgets for all 15 `input` / `design_var` Bus parameters bounded
    strictly to each parameter's `valid_range` from `MasterGraph`.
  - Live formatted read-only telemetry cells for all 17 `output` / `derived` Bus parameters
    showing exact solved values and percentage delta against Golden JE-180.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.parameter_provenance import get_parameter_origin
from turbojet_studio.core.master_graph_loader import (
    CANONICAL_BUS_VARS,
    MasterGraph,
    ParameterSpec,
)
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette

EDITABLE_KINDS = frozenset({"input", "design_var"})

# Precision and step configuration tailored to engineering magnitudes of editable Bus vars
_SPINBOX_FORMAT: Dict[str, Tuple[int, float]] = {
    "F_sls_target_N": (1, 10.0),
    "OD_max_m": (4, 0.005),
    "alt_m": (1, 250.0),
    "M0": (3, 0.05),
    "mdot_air_kg_s": (6, 0.05),
    "PR_c": (3, 0.1),
    "combustor_heat_loss_frac": (4, 0.005),
    "secondary_air_bleed_frac": (4, 0.002),
    "bearing_lube_fuel_frac": (4, 0.005),
    "Tt4_K": (1, 10.0),
    "D2_imp_m": (4, 0.002),
    "A9_geom_m2": (6, 0.0002),
    "stator_thermal_break_m": (5, 0.0002),
    "fuel_pump_tau_s": (4, 0.005),
    "fuel_pump_dead_time_s": (4, 0.005),
}


def _format_readonly_number(val: Any, unit: str) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "True" if val else "False"
    if not isinstance(val, (int, float)):
        return str(val)
    fv = float(val)
    av = abs(fv)
    if av >= 1.0e6 or (0.0 < av < 1.0e-3):
        return f"{fv:.4e}"
    if av >= 1.0e4:
        return f"{fv:,.1f}"
    if av >= 100.0:
        return f"{fv:.2f}"
    if av >= 1.0:
        return f"{fv:.4f}"
    return f"{fv:.6f}"


class SpecEditorWidget(QtWidgets.QWidget):
    """Left-dock editor exposing Mission controls (20-2000 N) and all 32 Canonical Bus variables."""

    lock_requested = QtCore.Signal(str, bool)
    solve_requested = QtCore.Signal(dict, bool)   # (updates_dict, auto_scale_geometry)
    mdo_requested = QtCore.Signal(dict, bool)     # (updates_dict, auto_scale_geometry)
    mdo_cancel_requested = QtCore.Signal()
    load_golden_requested = QtCore.Signal()
    preset_requested = QtCore.Signal(float)       # target thrust N
    mission_brief_requested = QtCore.Signal(str)  # natural-language mission brief (VN/EN)

    def __init__(self, graph: MasterGraph, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._graph = graph
        self._bus_vars: Tuple[str, ...] = CANONICAL_BUS_VARS
        self._spinboxes: Dict[str, QtWidgets.QDoubleSpinBox] = {}
        self._readonly_items: Dict[str, QtWidgets.QTableWidgetItem] = {}
        self._row_index: Dict[str, int] = {}
        self._dirty_vars: set[str] = set()
        self._last_state: Optional[DesignState] = None
        self._mdo_running: bool = False
        self._theme_name: str = DEFAULT_THEME

        self._build_ui()
        self.apply_theme(DEFAULT_THEME)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # --- Mission Header Card ---
        mission_box = QtWidgets.QGroupBox("Mission Envelope (20 - 2,000 N)")
        mission_layout = QtWidgets.QVBoxLayout(mission_box)
        mission_layout.setSpacing(6)

        thrust_row = QtWidgets.QHBoxLayout()
        thrust_lbl = QtWidgets.QLabel("SLS target")
        thrust_lbl.setStyleSheet("font-weight: 600;")
        thrust_row.addWidget(thrust_lbl)

        self._thrust_spin = QtWidgets.QDoubleSpinBox()
        self._thrust_spin.setRange(20.0, 2000.0)
        self._thrust_spin.setDecimals(1)
        self._thrust_spin.setSingleStep(10.0)
        self._thrust_spin.setSuffix(" N")
        self._thrust_spin.setValue(800.0)
        self._thrust_spin.valueChanged.connect(self._on_header_thrust_changed)
        thrust_row.addWidget(self._thrust_spin)
        self.mission_button = QtWidgets.QToolButton()
        self.mission_button.setText("Mission")
        self.mission_button.setToolTip("Edit Mission...")
        thrust_row.addWidget(self.mission_button)
        mission_layout.addLayout(thrust_row)

        self._thrust_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self._thrust_slider.setRange(20, 2000)
        self._thrust_slider.setValue(800)
        self._thrust_slider.setTickPosition(QtWidgets.QSlider.TickPosition.TicksBelow)
        self._thrust_slider.setTickInterval(200)
        self._thrust_slider.valueChanged.connect(self._on_slider_thrust_changed)
        mission_layout.addWidget(self._thrust_slider)

        # Thrust scale quick presets
        preset_row = QtWidgets.QHBoxLayout()
        preset_row.setSpacing(4)
        self._preset_buttons: Dict[float, QtWidgets.QPushButton] = {}
        for f_val, label in (
            (20.0, "20 N"),
            (150.0, "150 N"),
            (800.0, "800 N"),
            (2000.0, "2000 N"),
        ):
            btn = QtWidgets.QPushButton(label)
            tip_suffix = " (Golden JE-180)" if abs(f_val - 800.0) < 1e-6 else ""
            btn.setToolTip(f"Apply {label}{tip_suffix} mission seed across 20-2000 N envelope")
            btn.clicked.connect(lambda _c=False, fv=f_val: self._on_preset_clicked(fv))
            preset_row.addWidget(btn)
            self._preset_buttons[f_val] = btn
        mission_layout.addLayout(preset_row)

        # Compact Natural-Language Mission Brief -> Preset + Seed bar (Phase 2)
        brief_row = QtWidgets.QHBoxLayout()
        brief_row.setSpacing(4)
        self._brief_edit = QtWidgets.QLineEdit()
        self._brief_edit.setObjectName("MissionBriefInput")
        self._brief_edit.setPlaceholderText("AI Brief: vd 450N, 3km, M0.6, OD 165mm...")
        self._brief_edit.setToolTip(
            "Enter a Vietnamese or English mission brief (thrust N/kN/lbf, OD mm/in, alt km/ft, Mach, PR, Tt4, "
            "pipe/radial/slinger/MAR-M247) to generate a solver-verified HITL Diff Card."
        )
        self._brief_edit.returnPressed.connect(self._on_mission_brief_clicked)
        brief_row.addWidget(self._brief_edit, stretch=1)

        self._brief_btn = QtWidgets.QPushButton("AI Seed")
        self._brief_btn.setObjectName("MissionBriefBtn")
        self._brief_btn.setToolTip("Translate Mission Brief -> Structured Preset + FastMDAPipeline What-If Preview")
        self._brief_btn.clicked.connect(self._on_mission_brief_clicked)
        brief_row.addWidget(self._brief_btn)
        mission_layout.addLayout(brief_row)

        self._autoscale_chk = QtWidgets.QCheckBox("Auto-scale geometry")
        self._autoscale_chk.setChecked(False)
        self._autoscale_chk.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self._autoscale_chk.setToolTip(
            "Unchecked preserves exact JE-180 baseline geometry (0.0% drift); "
            "checked scales unlocked geometry. Manual edits stay locked until a preset or Golden reset."
        )
        options = QtWidgets.QHBoxLayout()
        options.addWidget(self._autoscale_chk, 1)
        self._fuel = QtWidgets.QComboBox()
        self._fuel.setToolTip("Mission fuel type")
        self._fuel.setAccessibleName("Fuel type")
        self._fuel.addItems(self._graph.parameters["fuel_type"].allowed_values)
        self._fuel.currentTextChanged.connect(lambda _: self._mark_dirty("fuel_type"))
        self._fuel.hide()
        options.addWidget(self._fuel)
        mission_layout.addLayout(options)

        # This design variable is outside the fixed 32-row canonical bus.
        turbine = self._graph.parameters["D_turb_mean_m"]
        diameter = QtWidgets.QDoubleSpinBox()
        diameter.setDecimals(4)
        diameter.setSingleStep(0.002)
        diameter.setRange(*turbine.valid_range)
        diameter.setValue(float(turbine.je180_golden_value))
        diameter.valueChanged.connect(lambda _: self._mark_dirty(turbine.name))
        self._spinboxes[turbine.name] = diameter
        diameter_row = QtWidgets.QHBoxLayout()
        diameter_row.addWidget(QtWidgets.QLabel("D_turb_mean_m (m)"))
        diameter_row.addWidget(diameter)
        mission_layout.addLayout(diameter_row)

        # Primary Action Buttons
        action_row = QtWidgets.QHBoxLayout()
        action_row.setSpacing(4)
        self._golden_btn = QtWidgets.QPushButton("Golden JE-180")
        self._golden_btn.setObjectName("LoadGoldenBtn")
        self._golden_btn.setToolTip("Load Golden JE-180 800 N baseline")
        self._golden_btn.clicked.connect(self._on_golden_clicked)
        action_row.addWidget(self._golden_btn)

        self._solve_btn = QtWidgets.QPushButton("Run Fast MDA (<2 s)")
        self._solve_btn.setObjectName("RunFastMdaBtn")
        self._solve_btn.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; border: none; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #94a3b8; color: #f1f5f9; }"
        )
        self._solve_btn.clicked.connect(self._on_solve_clicked)
        action_row.addWidget(self._solve_btn, stretch=1)
        mission_layout.addLayout(action_row)

        self._mdo_btn = QtWidgets.QPushButton("Run MDO (NSGA-II + SLSQP, <=15 iters)")
        self._mdo_btn.setObjectName("RunMdoBtn")
        self._mdo_btn.setToolTip(
            "Run asynchronous Feasibility-First NSGA-II + SLSQP MDO off the GUI thread (GATE-08-05 cap <= 15)"
        )
        self._mdo_btn.clicked.connect(self._on_mdo_clicked)
        mission_layout.addWidget(self._mdo_btn)

        root.addWidget(mission_box)

        # --- Filter bar for 32 Bus Vars ---
        bus_hdr = QtWidgets.QHBoxLayout()
        lbl = QtWidgets.QLabel("32 Canonical Bus Vars")
        lbl.setStyleSheet("font-weight: 700;")
        lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        lbl.setToolTip("32 Canonical Cross-Subsystem Bus Variables (01 <-> 08). Hover any row for Kind, Range & Golden delta.")
        bus_hdr.addWidget(lbl, stretch=1)

        self._kind_filter = QtWidgets.QComboBox()
        self._kind_filter.addItems(["All (32)", "Editable (15)", "Computed (17)"])
        self._kind_filter.currentTextChanged.connect(self._apply_row_filter)
        bus_hdr.addWidget(self._kind_filter)
        root.addLayout(bus_hdr)

        # --- 32 Bus Variable Table (3 crisp zero-horizontal-scroll columns: Variable | Value | Unit) ---
        self._table = QtWidgets.QTableWidget(len(self._bus_vars), 3, self)
        self._table.setHorizontalHeaderLabels(["Bus Variable", "Value", "Unit"])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(23)
        self._table.setAlternatingRowColors(True)
        self._table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self._table.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(1, 92)
        self._table.setColumnWidth(2, 54)

        for row, pname in enumerate(self._bus_vars):
            spec = self._graph.parameters[pname]
            self._row_index[pname] = row
            self._populate_bus_row(row, spec)

        self._table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._context_menu)
        self._icons = {v: self._lock_icon(v) for v in (False, True)}
        root.addWidget(self._table, stretch=1)

    @staticmethod
    def _lock_icon(locked):
        pix = QtGui.QPixmap(16, 16)
        pix.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pix)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        color = QtGui.QColor("#d97706" if locked else "#0d9488")
        painter.setPen(QtGui.QPen(color, 1.7))
        painter.drawArc(5 if locked else 8, 2, 6, 10, 0, 180 * 16)
        painter.fillRect(3, 7, 10, 8, color)
        painter.setPen(QtCore.Qt.white)
        painter.drawLine(8, 10, 8, 12)
        painter.end()
        return QtGui.QIcon(pix)

    def provenance_details(self, name):
        origin = get_parameter_origin(self._last_state, name)
        return (f"Source: {origin.source.name}   ·   Locked: {origin.locked}\n"
                f"Writer: {origin.writer}   ·   Revision: {origin.revision}\n"
                f"Model ID: {origin.model_id or '—'}\nEvidence: {origin.evidence_ref or '—'}")

    def _context_menu(self, pos):
        row = self._table.rowAt(pos.y())
        if row < 0 or self._last_state is None:
            return
        name = self._bus_vars[row]
        self._table.selectRow(row)
        locked = get_parameter_origin(self._last_state, name).locked
        menu = QtWidgets.QMenu(self)
        toggle = menu.addAction("Unlock Parameter" if locked else "Lock Parameter")
        toggle.setEnabled(name in self._spinboxes and self._spinboxes[name].isEnabled())
        details = menu.addAction("View Provenance Details...")
        action = menu.exec(self._table.viewport().mapToGlobal(pos))
        if action == toggle:
            self.lock_requested.emit(name, not locked)
        elif action == details:
            QtWidgets.QMessageBox.information(self, name, self.provenance_details(name))
        menu.deleteLater()

    def _populate_bus_row(self, row: int, spec: ParameterSpec) -> None:
        if spec.valid_range is not None:
            lo, hi = spec.valid_range
            range_str = f"[{_format_readonly_number(lo, spec.unit)}, {_format_readonly_number(hi, spec.unit)}]"
        else:
            range_str = "-"
        tooltip = (
            f"{spec.name} ({spec.symbol})\n"
            f"Kind: {spec.kind} | Valid Range: {range_str} {spec.unit}\n"
            f"Owner: {spec.owner_subsystem} | Role: {spec.optimization_role}\n"
            f"Golden JE-180: {spec.je180_golden_value} {spec.unit}\n"
            f"{spec.description}"
        )

        name_item = QtWidgets.QTableWidgetItem(spec.name)
        name_item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
        name_item.setData(QtCore.Qt.UserRole, tooltip)
        name_item.setToolTip(tooltip)
        if spec.kind in EDITABLE_KINDS:
            font = name_item.font()
            font.setBold(True)
            name_item.setFont(font)
        self._table.setItem(row, 0, name_item)

        if spec.kind in EDITABLE_KINDS:
            spin = QtWidgets.QDoubleSpinBox(self._table)
            decimals, step = _SPINBOX_FORMAT.get(spec.name, (4, 0.01))
            spin.setDecimals(decimals)
            spin.setSingleStep(step)
            if spec.valid_range is not None:
                spin.setRange(float(spec.valid_range[0]), float(spec.valid_range[1]))
            else:
                spin.setRange(-1e12, 1e12)
            if spec.je180_golden_value is not None:
                spin.setValue(float(spec.je180_golden_value))
            spin.setToolTip(tooltip)
            spin.valueChanged.connect(lambda _v, p_name=spec.name: self._mark_dirty(p_name))
            if spec.name == "F_sls_target_N":
                spin.valueChanged.connect(self._on_bus_thrust_changed)
            self._table.setCellWidget(row, 1, spin)
            self._spinboxes[spec.name] = spin
        else:
            val_item = QtWidgets.QTableWidgetItem(_format_readonly_number(spec.je180_golden_value, spec.unit))
            val_item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
            val_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            val_item.setToolTip(tooltip)
            self._table.setItem(row, 1, val_item)
            self._readonly_items[spec.name] = val_item

        disp_unit = "—" if spec.unit == "dimensionless" else spec.unit
        unit_item = QtWidgets.QTableWidgetItem(disp_unit)
        unit_item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
        unit_item.setToolTip(f"Unit: {spec.unit} | Valid Range: {range_str}")
        self._table.setItem(row, 2, unit_item)

    def _style_mdo_button(self) -> None:
        pal = get_palette(self._theme_name)
        if self._mdo_running:
            self._mdo_btn.setStyleSheet(
                "QPushButton { background-color: #b45309; color: #ffffff; border: 1px solid #92400e; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
                "QPushButton:hover { background-color: #92400e; }"
            )
        elif pal.is_light:
            self._mdo_btn.setStyleSheet(
                "QPushButton { background-color: #f0fdfa; color: #0f766e; border: 1.5px solid #14b8a6; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
                "QPushButton:hover { background-color: #ccfbf1; border-color: #0d9488; }"
                "QPushButton:disabled { background-color: #f1f5f9; color: #94a3b8; border-color: #cbd5e1; }"
            )
        else:
            self._mdo_btn.setStyleSheet(
                "QPushButton { background-color: #042f2e; color: #5eead4; border: 1.5px solid #0d9488; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
                "QPushButton:hover { background-color: #115e59; }"
                "QPushButton:disabled { background-color: #334155; color: #94a3b8; border-color: #475569; }"
            )

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._style_mdo_button()
        self._brief_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.accent_blue}; border-radius: 4px; padding: 3px 7px; font-weight: 700; font-size: 10.5px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_blue}; color: #ffffff; }}"
        )
        edit_col = QtGui.QColor(pal.accent_blue_soft_fg if pal.is_light else "#38bdf8")
        ro_col = QtGui.QColor(pal.text_primary)
        muted_col = QtGui.QColor(pal.text_muted)
        for pname, row in self._row_index.items():
            spec = self._graph.parameters[pname]
            n_it = self._table.item(row, 0)
            if n_it is not None:
                n_it.setForeground(QtGui.QBrush(edit_col if spec.kind in EDITABLE_KINDS else ro_col))
            v_it = self._readonly_items.get(pname)
            if v_it is not None:
                v_it.setForeground(QtGui.QBrush(ro_col))
            u_it = self._table.item(row, 2)
            if u_it is not None:
                u_it.setForeground(QtGui.QBrush(muted_col))

    @property
    def bus_variable_names(self) -> Tuple[str, ...]:
        return self._bus_vars

    @property
    def bus_row_count(self) -> int:
        return self._table.rowCount()

    @property
    def editable_bus_vars(self) -> Tuple[str, ...]:
        return tuple(k for k in self._bus_vars if k in self._spinboxes)

    @property
    def auto_scale_geometry(self) -> bool:
        return self._autoscale_chk.isChecked()

    @property
    def mission_brief_input(self) -> QtWidgets.QLineEdit:
        return self._brief_edit

    @property
    def mission_brief_button(self) -> QtWidgets.QPushButton:
        return self._brief_btn

    def _on_mission_brief_clicked(self) -> None:
        txt = self._brief_edit.text().strip()
        if not txt:
            txt = "UAV turbojet 450 N, alt 3 km, Mach 0.65, OD 165 mm, ưu tiên tiết kiệm nhiên liệu"
            self._brief_edit.setText(txt)
        self.mission_brief_requested.emit(txt)

    def set_auto_scale_geometry(self, enabled: bool) -> None:
        self._autoscale_chk.setChecked(bool(enabled))

    def set_solving(self, solving: bool) -> None:
        enabled = not solving
        self._solve_btn.setEnabled(enabled)
        self._mdo_btn.setEnabled(enabled)
        self._golden_btn.setEnabled(enabled)
        self._thrust_spin.setEnabled(enabled)
        self._thrust_slider.setEnabled(enabled)
        self._autoscale_chk.setEnabled(enabled)
        self._fuel.setEnabled(enabled)
        self._brief_edit.setEnabled(enabled)
        self._brief_btn.setEnabled(enabled)
        for btn in self._preset_buttons.values():
            btn.setEnabled(enabled)
        for spin in self._spinboxes.values():
            spin.setEnabled(enabled)
        self._solve_btn.setText("Solving MDA..." if solving else "Run Fast MDA (<2 s)")

    def set_mdo_running(self, running: bool) -> None:
        self._mdo_running = bool(running)
        self.set_solving(self._mdo_running)
        if self._mdo_running:
            self._solve_btn.setText("Run Fast MDA (<2 s)")
            self._mdo_btn.setEnabled(True)
            self._mdo_btn.setText("Cancel MDO")
        else:
            self._mdo_btn.setText("Run MDO (NSGA-II + SLSQP, <=15 iters)")
        self._style_mdo_button()

    def get_bus_value(self, name: str) -> Any:
        if name in self._spinboxes:
            return float(self._spinboxes[name].value())
        if self._last_state is not None and name in self._last_state:
            return self._last_state[name]
        return self._graph.parameters[name].je180_golden_value

    def _mark_dirty(self, name: str) -> None:
        self._dirty_vars.add(name)

    def set_bus_value(self, name: str, value: float) -> None:
        if name not in self._spinboxes:
            raise KeyError(f"Bus variable '{name}' is read-only computed output or unknown")
        spin = self._spinboxes[name]
        spin.setValue(float(value))
        self._dirty_vars.add(name)
        if name == "F_sls_target_N":
            with QtCore.QSignalBlocker(self._thrust_spin):
                self._thrust_spin.setValue(spin.value())
            with QtCore.QSignalBlocker(self._thrust_slider):
                self._thrust_slider.setValue(int(round(spin.value())))

    def set_state(self, state: DesignState) -> None:
        """Synchronize all 32 Bus rows and mission controls from an immutable DesignState."""
        self._last_state = state
        blank = state.auxiliary_context.get("design_mode") == "blank_sheet"
        self._preset_buttons[800.0].setToolTip("800 N blank sheet" if blank else "800 N Golden JE-180")
        self._dirty_vars.clear()
        self._fuel.setVisible(blank)
        with QtCore.QSignalBlocker(self._fuel):
            self._fuel.setCurrentText(state["fuel_type"])
        for name, row in self._row_index.items():
            item = self._table.item(row, 0)
            item.setIcon(self._icons[get_parameter_origin(state, name).locked])
            item.setToolTip(self.provenance_details(name) + "\n\n" + item.data(QtCore.Qt.UserRole))
        for pname in (*self._bus_vars, "D_turb_mean_m"):
            val = state[pname]
            spec = self._graph.parameters[pname]
            if pname in self._spinboxes:
                spin = self._spinboxes[pname]
                with QtCore.QSignalBlocker(spin):
                    if val is not None:
                        fval = float(val)
                        spin.setValue(fval)
                        if spec.valid_range is not None and not (spec.valid_range[0] <= fval <= spec.valid_range[1]):
                            spin.setStyleSheet("border: 1px solid #ef4444;")
                            spin.setToolTip(
                                f"{spec.name} solved value {fval:g} {spec.unit} outside valid_range "
                                f"[{spec.valid_range[0]:g}, {spec.valid_range[1]:g}] (clamped for editor display)."
                            )
                        else:
                            spin.setStyleSheet("")
            elif pname in self._readonly_items:
                item = self._readonly_items[pname]
                if blank and not state["coupled_mda_converged"]:
                    item.setText("--")
                    item.setToolTip("Awaiting Fast MDA")
                    continue
                item.setText(_format_readonly_number(val, spec.unit))
                golden_val = spec.je180_golden_value
                if (
                    isinstance(val, (int, float))
                    and not isinstance(val, bool)
                    and isinstance(golden_val, (int, float))
                    and not isinstance(golden_val, bool)
                    and abs(float(golden_val)) > 1e-12
                ):
                    delta_pct = 100.0 * (float(val) - float(golden_val)) / abs(float(golden_val))
                    item.setToolTip(
                        f"{spec.name}: {float(val):g} {spec.unit}\n"
                        f"Golden JE-180: {float(golden_val):g} {spec.unit} ({delta_pct:+.2f}%)"
                    )

        f_val = float(state["F_sls_target_N"])
        with QtCore.QSignalBlocker(self._thrust_spin):
            self._thrust_spin.setValue(f_val)
        with QtCore.QSignalBlocker(self._thrust_slider):
            self._thrust_slider.setValue(int(round(f_val)))

    def collect_edited_updates(self) -> Dict[str, Any]:
        """Collect ONLY parameters explicitly edited by the user (zero spinbox rounding drift)."""
        updates: Dict[str, Any] = {}
        if "fuel_type" in self._dirty_vars and self._fuel.currentText() != self._last_state["fuel_type"]:
            updates["fuel_type"] = self._fuel.currentText()
        for pname in sorted(self._dirty_vars):
            spin = self._spinboxes.get(pname)
            if spin is None:
                continue
            cur = float(spin.value())
            if self._last_state is None:
                updates[pname] = cur
            else:
                prev_rounded = round(float(self._last_state[pname]), spin.decimals())
                if abs(cur - prev_rounded) > 10.0 ** (-(spin.decimals() + 2)):
                    updates[pname] = cur
        return updates

    def _on_header_thrust_changed(self, value: float) -> None:
        self._dirty_vars.add("F_sls_target_N")
        with QtCore.QSignalBlocker(self._thrust_slider):
            self._thrust_slider.setValue(int(round(value)))
        if "F_sls_target_N" in self._spinboxes:
            with QtCore.QSignalBlocker(self._spinboxes["F_sls_target_N"]):
                self._spinboxes["F_sls_target_N"].setValue(value)

    def _on_slider_thrust_changed(self, value: int) -> None:
        fv = float(value)
        self._dirty_vars.add("F_sls_target_N")
        with QtCore.QSignalBlocker(self._thrust_spin):
            self._thrust_spin.setValue(fv)
        if "F_sls_target_N" in self._spinboxes:
            with QtCore.QSignalBlocker(self._spinboxes["F_sls_target_N"]):
                self._spinboxes["F_sls_target_N"].setValue(fv)

    def _on_bus_thrust_changed(self, value: float) -> None:
        with QtCore.QSignalBlocker(self._thrust_spin):
            self._thrust_spin.setValue(value)
        with QtCore.QSignalBlocker(self._thrust_slider):
            self._thrust_slider.setValue(int(round(value)))

    def _on_golden_clicked(self) -> None:
        self._autoscale_chk.setChecked(False)
        self.load_golden_requested.emit()

    def _on_preset_clicked(self, thrust_N: float) -> None:
        blank = self._last_state is not None and self._last_state.auxiliary_context.get("design_mode") == "blank_sheet"
        self._autoscale_chk.setChecked(blank or abs(thrust_N - 800.0) > 1e-6)
        self.preset_requested.emit(thrust_N)

    def _on_solve_clicked(self) -> None:
        updates = self.collect_edited_updates()
        self.solve_requested.emit(updates, self._autoscale_chk.isChecked())

    def _on_mdo_clicked(self) -> None:
        if self._mdo_running:
            self.mdo_cancel_requested.emit()
            return
        updates = self.collect_edited_updates()
        self.mdo_requested.emit(updates, self._autoscale_chk.isChecked())

    def _apply_row_filter(self, choice: str) -> None:
        for pname, row in self._row_index.items():
            is_edit = pname in self._spinboxes
            if choice.startswith("Editable"):
                hidden = not is_edit
            elif choice.startswith("Computed"):
                hidden = is_edit
            else:
                hidden = False
            self._table.setRowHidden(row, hidden)
