"""UI-08: Lazy-loaded COTS Catalog & Process-Specific Material Browser.

Displays:
  - COTS catalog screening (`bearings`, `seals`, `fuel_system`, `starter_generator`),
    highlighting selected components, per-bearing rejection reasons, and explicit
    `NO_FEASIBLE_COMPONENT` alerts.
  - Process-specific material records (`FORGED_CNC`, `INVESTMENT_CAST_HIP`,
    `LPBF_HIP_XY`, `LPBF_HIP_Z`), heat treatment, valid temperature domain,
    `creep_data_verified` / `PENDING_VERIFICATION` status, and IN718 hot-rotor lock.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.catalogs import DEFAULT_CATALOG, CatalogRepository, NO_FEASIBLE_COMPONENT
from turbojet_studio.catalogs.materials import PENDING_VERIFICATION
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.parameter_provenance import get_locked_parameters
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


class CatalogMaterialBrowserWidget(QtWidgets.QWidget):
    """Browse COTS catalogs, live selection/rejection reasons, and process-specific materials."""

    def __init__(
        self,
        catalog_repository: CatalogRepository = DEFAULT_CATALOG,
        *,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._catalog = catalog_repository
        self._theme_name = theme_name
        self._state: Optional[DesignState] = None
        self._build_ui()
        self.apply_theme(theme_name)
        self._populate_materials()
        self._populate_cots()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        self._banner = QtWidgets.QLabel(
            f"Catalog v{self._catalog.version} | SHA-256: {self._catalog.catalog_sha256[:12]} | Waiting for state...",
            self,
        )
        self._banner.setObjectName("CatalogStatusBanner")
        self._banner.setWordWrap(True)
        root.addWidget(self._banner)

        self._tabs = QtWidgets.QTabWidget(self)
        self._tabs.setObjectName("CatalogMaterialSubTabs")
        root.addWidget(self._tabs, stretch=1)

        # --- Tab 0: COTS Components ---
        cots_page = QtWidgets.QWidget(self._tabs)
        cots_lay = QtWidgets.QVBoxLayout(cots_page)
        cots_lay.setContentsMargins(4, 4, 4, 4)
        cots_lay.setSpacing(4)

        filter_row = QtWidgets.QHBoxLayout()
        filter_row.setSpacing(6)
        filter_row.addWidget(QtWidgets.QLabel("Category:", cots_page))
        self._cat_combo = QtWidgets.QComboBox(cots_page)
        self._cat_combo.setObjectName("CatalogCategoryCombo")
        self._cat_combo.addItems(["All", "Bearings", "Seals", "Fuel System", "Starter/PMG"])
        self._cat_combo.currentIndexChanged.connect(self._populate_cots)
        filter_row.addWidget(self._cat_combo)

        self._search_edit = QtWidgets.QLineEdit(cots_page)
        self._search_edit.setObjectName("CatalogSearchEdit")
        self._search_edit.setPlaceholderText("Filter by code, kind, or rejection reason...")
        self._search_edit.textChanged.connect(self._populate_cots)
        filter_row.addWidget(self._search_edit, stretch=1)
        cots_lay.addLayout(filter_row)

        self._selection_lbl = QtWidgets.QLabel("Selected COTS: --", cots_page)
        self._selection_lbl.setObjectName("CatalogSelectionSummaryLbl")
        self._selection_lbl.setWordWrap(True)
        cots_lay.addWidget(self._selection_lbl)

        self._cots_table = QtWidgets.QTableWidget(0, 6, cots_page)
        self._cots_table.setObjectName("CatalogCotsTable")
        self._cots_table.setHorizontalHeaderLabels(
            ["Category", "Code", "Status", "Kind", "Key Ratings (SI)", "Rejection Reasons"]
        )
        self._cots_table.verticalHeader().setVisible(False)
        self._cots_table.verticalHeader().setDefaultSectionSize(22)
        self._cots_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._cots_table.setAlternatingRowColors(True)
        self._cots_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._cots_table.horizontalHeader().setStretchLastSection(True)
        cots_lay.addWidget(self._cots_table, stretch=1)
        self._tabs.addTab(cots_page, "COTS Catalogs")

        # --- Tab 1: Process-Specific Materials ---
        mat_page = QtWidgets.QWidget(self._tabs)
        mat_lay = QtWidgets.QVBoxLayout(mat_page)
        mat_lay.setContentsMargins(4, 4, 4, 4)
        mat_lay.setSpacing(4)

        self._mat_policy_lbl = QtWidgets.QLabel(
            "Process-specific records (missing data NEVER inherit another process). "
            "IN718 is strictly prohibited for uncooled turbine rotors; unverified creep stays PENDING_VERIFICATION.",
            mat_page,
        )
        self._mat_policy_lbl.setObjectName("MaterialPolicyLbl")
        self._mat_policy_lbl.setWordWrap(True)
        mat_lay.addWidget(self._mat_policy_lbl)

        probe_row = QtWidgets.QHBoxLayout()
        probe_row.setSpacing(6)
        probe_row.addWidget(QtWidgets.QLabel("Evaluate Property at T [K]:", mat_page))
        self._probe_temp = QtWidgets.QDoubleSpinBox(mat_page)
        self._probe_temp.setObjectName("MaterialTempProbeSpin")
        self._probe_temp.setRange(200.0, 1600.0)
        self._probe_temp.setDecimals(2)
        self._probe_temp.setSingleStep(25.0)
        self._probe_temp.setValue(293.15)
        self._probe_temp.valueChanged.connect(self._populate_materials)
        probe_row.addWidget(self._probe_temp)
        self._record_temp = QtWidgets.QPushButton("Use record T", mat_page)
        self._record_temp.clicked.connect(self._use_record_temperature)
        probe_row.addWidget(self._record_temp)
        probe_row.addStretch(1)
        mat_lay.addLayout(probe_row)

        self._mat_table = QtWidgets.QTableWidget(0, 9, mat_page)
        self._mat_table.setObjectName("ProcessMaterialsTable")
        self._mat_table.setHorizontalHeaderLabels(
            [
                "Alloy",
                "Process",
                "Heat Treatment",
                "Valid T [K]",
                "Properties @ T_probe",
                "Creep Verified",
                "Fatigue/Creep Status",
                "Uncooled Rotor",
                "Source & Uncertainty",
            ]
        )
        self._mat_table.verticalHeader().setVisible(False)
        self._mat_table.verticalHeader().setDefaultSectionSize(24)
        self._mat_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._mat_table.setAlternatingRowColors(True)
        self._mat_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._mat_table.horizontalHeader().setStretchLastSection(True)
        mat_lay.addWidget(self._mat_table, stretch=1)
        self._tabs.addTab(mat_page, "Process Materials")

    @property
    def cots_table(self) -> QtWidgets.QTableWidget:
        return self._cots_table

    @property
    def materials_table(self) -> QtWidgets.QTableWidget:
        return self._mat_table

    @property
    def sub_tabs(self) -> QtWidgets.QTabWidget:
        return self._tabs

    @property
    def status_banner(self) -> QtWidgets.QLabel:
        return self._banner

    def set_catalog_repository(self, repo: CatalogRepository) -> None:
        self._catalog = repo
        self._populate_cots()
        self._populate_materials()

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._mat_policy_lbl.setStyleSheet(
            f"background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
            "border-radius: 4px; padding: 4px 8px; font-size: 11px; font-weight: 600;"
        )
        self._selection_lbl.setStyleSheet(f"color: {pal.text_primary}; font-size: 11px; font-weight: 600;")
        self._update_banner_style()

    def _update_banner_style(self) -> None:
        pal = get_palette(self._theme_name)
        summary = self._effective_catalog_summary()
        status = summary.get("status", "PREVIEW")
        if status == NO_FEASIBLE_COMPONENT:
            bg, fg, bd = pal.fail_bg, pal.fail_fg, pal.fail_border
        elif status == "SELECTED" and summary.get("pipeline"):
            bg, fg, bd = pal.pass_bg, pal.pass_fg, pal.pass_border
        else:
            bg, fg, bd = pal.bg_card, pal.text_primary, pal.border
        self._banner.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 4px; padding: 5px 8px; font-size: 11px; font-weight: 700;"
        )

    def update_from_state(self, state: Optional[DesignState]) -> None:
        self._state = state
        self._populate_cots()
        self._populate_materials()

    def _effective_catalog_summary(self) -> Dict[str, Any]:
        if self._state is None:
            return {"status": "NO_STATE", "components": {}, "missing": [], "rejection_reasons": {}}
        aux = self._state.auxiliary_context or {}
        stored = aux.get("catalog_summary")
        if isinstance(stored, Mapping) and stored:
            return {
                "pipeline": True,
                "status": str(stored.get("status", "UNKNOWN")),
                "components": dict(stored.get("components", {})),
                "missing": list(stored.get("missing", [])),
                "rejection_reasons": dict(stored.get("rejection_reasons", {})),
                "version": str(stored.get("version", self._catalog.version)),
            }
        # Evaluate live preview screening even for LEGACY_JE180 or freshly seeded states
        try:
            protected = get_locked_parameters(self._state)
            _, summary, _ = self._catalog.resolve(self._state.values, protected)
            return dict(summary)
        except Exception as exc:
            return {
                "status": "Not evaluated",
                "components": {},
                "missing": ["screening_error"],
                "rejection_reasons": {"error": (str(exc),)},
            }

    def _populate_cots(self) -> None:
        pal = get_palette(self._theme_name)
        summary = self._effective_catalog_summary()
        selected_map: Dict[str, str] = dict(summary.get("components", {}))
        missing_list: List[str] = list(summary.get("missing", []))
        status = str(summary.get("status", "UNKNOWN"))

        pipeline = bool(summary.get("pipeline"))
        brg_reasons = summary.get("rejection_reasons", {}) or {}

        origin = "Selected by pipeline" if pipeline else "Preview screening"
        if status in ("NO_STATE", "Not evaluated"):
            origin = "Not evaluated"
        banner_parts = [
            f"Catalog v{self._catalog.version}",
            f"SHA-256: {self._catalog.catalog_sha256[:12]}",
            f"Status: {status if pipeline else origin}",
        ]
        if missing_list:
            banner_parts.append("MISSING: " + ", ".join(missing_list))
        self._banner.setText("  |  ".join(banner_parts))
        self._update_banner_style()

        if selected_map:
            sel_txt = "  ·  ".join(f"{k}={v}" for k, v in sorted(selected_map.items()))
        else:
            sel_txt = "None selected"
        if status == NO_FEASIBLE_COMPONENT:
            sel_txt = f"[ALERT: {NO_FEASIBLE_COMPONENT}] Missing: {', '.join(missing_list)}  |  Selected: {sel_txt}"
        self._selection_lbl.setText(f"{origin} | {sel_txt}")

        cat_filter = self._cat_combo.currentText()
        q = self._search_edit.text().strip().lower()
        rows: List[Tuple[str, str, str, str, str, str]] = []

        if cat_filter in ("All", "Bearings"):
            sel_brg = selected_map.get("bearing")
            for b in self._catalog.bearings:
                rej = brg_reasons.get(b.code, ())
                if sel_brg == b.code and "bearing" not in missing_list:
                    st = "SELECTED"
                elif rej:
                    st = "REJECTED"
                else:
                    st = "Not evaluated"
                c_txt = f"C={b.C_dyn_N:.0f} N, C0={b.C_static_N:.0f} N" if b.C_dyn_N is not None else "Foil (no ISO281)"
                mass_txt = f"{b.mass_kg*1000:.0f} g" if b.mass_kg is not None else "n/a"
                ratings = (
                    f"d={b.bore_d_m*1000:.0f} mm, D={b.outer_D_m*1000:.0f} mm, B={b.width_B_m*1000:.0f} mm, "
                    f"{c_txt}, dmN_max={b.dmN_max/1e6:.2f}M, m={mass_txt}"
                )
                rows.append(("Bearings", b.code, st, b.kind, ratings, ", ".join(rej) if rej else "—"))

        if cat_filter in ("All", "Seals"):
            sel_seal = selected_map.get("seal")
            max_r_req = (
                max(float(self._state["comp_balance_seal_radius_m"]), float(self._state["turb_rim_seal_radius_m"]))
                if self._state is not None
                else 0.0
            )
            for s in self._catalog.seals:
                too_small = self._state is not None and s.max_radius_m < max_r_req
                st = "SELECTED" if sel_seal == s.code else ("REJECTED" if too_small else "Preview screening")
                rej_txt = f"max_radius {s.max_radius_m*1000:.1f} < {max_r_req*1000:.1f} mm" if too_small else "—"
                ratings = (
                    f"r_max={s.max_radius_m*1000:.0f} mm, teeth={s.teeth}, "
                    f"gap_fac={s.gap_factor:.2f}, rim_fac={s.rim_factor:.2f}"
                )
                rows.append(("Seals", s.code, st, "labyrinth", ratings, rej_txt))

        if cat_filter in ("All", "Fuel System"):
            sel_pump = selected_map.get("pump")
            sel_valve = selected_map.get("valve")
            for fc in self._catalog.fuel_system:
                is_sel = (fc.kind == "BLDC" and sel_pump == fc.code) or (fc.kind == "valve" and sel_valve == fc.code)
                rej_parts: List[str] = []
                if self._state is not None:
                    req_flow = (
                        1.15
                        * float(self._state["far_combustor"])
                        * float(self._state["mdot_air_kg_s"])
                        * (1.0 + float(self._state["bearing_lube_fuel_frac"]))
                    )
                    req_dp = float(self._state["Pt3_Pa"]) - float(self._state["P0_Pa"]) + 6e5
                    if fc.mdot_fuel_max < req_flow:
                        rej_parts.append(f"mdot<{req_flow*1000:.1f}g/s")
                    if fc.dp_max < req_dp:
                        rej_parts.append(f"dp<{req_dp/1e5:.1f}bar")
                st = "SELECTED" if is_sel else ("REJECTED" if rej_parts else "Preview screening")
                ratings = f"mdot_max={fc.mdot_fuel_max*1000:.1f} g/s, dp_max={fc.dp_max/1e5:.1f} bar"
                rows.append(("Fuel System", fc.code, st, fc.kind, ratings, ", ".join(rej_parts) if rej_parts else "—"))

        if cat_filter in ("All", "Starter/PMG"):
            sel_st = selected_map.get("starter")
            for sg in self._catalog.starters:
                rej_parts = []
                if self._state is not None:
                    n_os = float(self._state["N_des_rpm"]) * float(self._state["N_overspeed_qual_pct"]) / 100.0
                    if sg.peak_power_W < float(self._state["starter_bldc_peak_power_W"]):
                        rej_parts.append("peak_power")
                    if sg.max_torque_Nm < float(self._state["starter_max_torque_Nm"]):
                        rej_parts.append("torque")
                    if sg.N_max_rpm < n_os:
                        rej_parts.append("N_max_rpm")
                    if sg.P_elec_W < float(self._state["P_elec_W"]):
                        rej_parts.append("P_elec")
                st = "SELECTED" if sel_st == sg.code else ("REJECTED" if rej_parts else "Preview screening")
                ratings = (
                    f"P_peak={sg.peak_power_W:.0f} W, T_max={sg.max_torque_Nm:.1f} Nm, "
                    f"N_max={sg.N_max_rpm:,.0f} rpm, P_elec={sg.P_elec_W:.0f} W"
                )
                rows.append(("Starter/PMG", sg.code, st, "BLDC/PMG", ratings, ", ".join(rej_parts) if rej_parts else "—"))

        if q:
            rows = [r for r in rows if q in " ".join(r).lower()]

        self._cots_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            if origin == "Not evaluated" or (not pipeline and row[2] == "SELECTED"):
                row = (*row[:2], origin, *row[3:])
            for j, val in enumerate(row):
                item = QtWidgets.QTableWidgetItem(val)
                item.setToolTip(val)
                if j == 2:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    if val == "SELECTED":
                        item.setForeground(QtGui.QBrush(QtGui.QColor(pal.pass_fg)))
                    elif val == "REJECTED":
                        item.setForeground(QtGui.QBrush(QtGui.QColor(pal.fail_fg)))
                    else:
                        item.setForeground(QtGui.QBrush(QtGui.QColor(pal.accent_blue)))
                self._cots_table.setItem(i, j, item)
        self._cots_table.resizeColumnsToContents()

    def _use_record_temperature(self):
        row = self._mat_table.currentRow()
        if row >= 0:
            self._probe_temp.setValue(self._catalog.materials[row].valid_temperature_K[0])

    def _populate_materials(self) -> None:
        pal = get_palette(self._theme_name)
        t_probe = float(self._probe_temp.value())
        mats = self._catalog.materials
        self._mat_table.setRowCount(len(mats))
        for i, mat in enumerate(mats):
            lo, hi = mat.valid_temperature_K
            t_dom = f"{lo:.2f} .. {hi:.2f}" if hi > lo else f"{lo:.2f} (single-T)"
            try:
                props = mat.at(t_probe)
                e_txt = f"{props['E_Pa']/1e9:.1f}" if props["E_Pa"] is not None else "n/a"
                ys_txt = f"{props['sigma_y_Pa']/1e6:.0f}" if props["sigma_y_Pa"] is not None else "n/a"
                uts_txt = f"{props['UTS_Pa']/1e6:.0f}" if props["UTS_Pa"] is not None else "n/a"
                prop_txt = f"E={e_txt} GPa, YS={ys_txt} MPa, UTS={uts_txt} MPa"
                in_dom = True
            except ValueError:
                prop_txt = f"OUT OF DOMAIN ({t_probe:.2f} K not in [{lo:.2f}, {hi:.2f}])"
                in_dom = False

            rotor_txt = (
                "ALLOWED"
                if mat.uncooled_rotor_allowed
                else ("PROHIBITED (IN718 LOCK)" if mat.alloy == "IN718" else "NOT QUALIFIED")
            )
            creep_txt = "YES" if mat.creep_data_verified else "NO (False)"
            fat_status = mat.fatigue_status
            src_txt = f"{mat.source} | Uncertainty: {mat.uncertainty}"

            vals = (
                mat.alloy,
                mat.process.value,
                mat.heat_treatment,
                t_dom,
                prop_txt,
                creep_txt,
                fat_status,
                rotor_txt,
                src_txt,
            )
            for j, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                if j == 4 and not in_dom:
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.warn_fg)))
                elif j in (5, 6):
                    col = pal.pass_fg if (mat.creep_data_verified and fat_status != PENDING_VERIFICATION) else pal.warn_fg
                    item.setForeground(QtGui.QBrush(QtGui.QColor(col)))
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                elif j == 7:
                    col = pal.pass_fg if mat.uncooled_rotor_allowed else pal.fail_fg
                    item.setForeground(QtGui.QBrush(QtGui.QColor(col)))
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                self._mat_table.setItem(i, j, item)
        self._mat_table.resizeColumnsToContents()
