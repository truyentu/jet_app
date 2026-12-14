"""UI-12 & UI-13: Dynamic BOM, Hot->Cold->Mfg Geometry Chain, GD&T C1-C5 & As-Built CMM / Ping-Test.

Lazy-loaded pure PySide6 panels wired directly to:
  - `turbojet_studio.manufacturing.hot_cold_geometry.build_geometry_chain`
  - `turbojet_studio.manufacturing.hot_cold_geometry.measure_as_built`
  - `turbojet_studio.manufacturing.bom_generator.generate_bom`
  - `turbojet_studio.manufacturing.tolerance_stackup.evaluate_stackup`
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.catalogs import DEFAULT_CATALOG, CatalogRepository
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.manufacturing.bom_generator import BOMRecord, generate_bom
from turbojet_studio.manufacturing.hot_cold_geometry import (
    AsBuiltMeasuredGeometry,
    GeometryChain,
    build_geometry_chain,
    measure_as_built,
)
from turbojet_studio.manufacturing.tolerance_stackup import FITS, evaluate_stackup
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


class AsBuiltCmmDialog(QtWidgets.QDialog):
    """UI-13: Enter CMM part radii, 3 cold fits & modal ping-test frequencies -> `measure_as_built()`."""

    def __init__(
        self,
        state: DesignState,
        graph: Optional[MasterGraph] = None,
        *,
        catalog_repository: CatalogRepository = DEFAULT_CATALOG,
        chain: Optional[GeometryChain] = None,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        chain = chain or build_geometry_chain(state, graph=graph, catalog_repository=catalog_repository)
        super().__init__(parent)
        self._state = state
        self._graph = graph
        self._catalog = catalog_repository
        self._theme_name = theme_name
        self._chain = chain
        self._last_measured: Optional[AsBuiltMeasuredGeometry] = None
        self.setWindowTitle("As-Built CMM & Modal Ping-Test Verification")
        self.resize(740, 560)
        self._build_ui()
        self._inputs = (*self._cmm_spins.values(), *self._fit_spins.values(), self._f_meas_spin, self._f_fea_spin)
        for spin in self._inputs:
            spin.valueChanged.connect(self._clear_results)
        self._clear_results()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)

        hdr = QtWidgets.QLabel(
            f"Manufacturing Geometry SHA: {self._chain.manufacturing.geometry_sha256[:16]}  |  "
            f"Cold Nominal SHA: {self._chain.cold.geometry_sha256[:16]}  |  "
            f"Max Modal Ping-Test Err: {float(self._state['qa_ping_test_modal_freq_err_max_pct']):.2f}%",
            self,
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)
        blockers = QtWidgets.QLabel(f"Manufacturing blockers: {len(self._chain.blockers)} (separate from measured checks)")
        blockers.setToolTip("\n".join(self._chain.blockers))
        root.addWidget(blockers)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)

        # Left: CMM part radii inputs
        rad_group = QtWidgets.QGroupBox("CMM Measured Max Radii [mm]", split)
        rad_form = QtWidgets.QFormLayout(rad_group)
        self._cmm_spins: Dict[str, QtWidgets.QDoubleSpinBox] = {}
        for part_id in self._chain.routes.keys():
            nom_r = self._chain.cold.radius_mm(part_id)
            sp = QtWidgets.QDoubleSpinBox(rad_group)
            sp.setObjectName(f"CmmRadiusSpin_{part_id}")
            sp.setRange(0., 500.)
            sp.setDecimals(4)
            sp.setSingleStep(0.02)
            sp.setSpecialValueText("Required")
            sp.setSuffix(" mm")
            rad_form.addRow(f"{part_id} (nom. {nom_r:.4f} mm)", sp)
            self._cmm_spins[part_id] = sp
        split.addWidget(rad_group)

        # Right: 3 Cold Fits + Modal Ping-Test
        right_box = QtWidgets.QWidget(split)
        right_lay = QtWidgets.QVBoxLayout(right_box)
        right_lay.setContentsMargins(0, 0, 0, 0)

        fit_group = QtWidgets.QGroupBox("Measured Cold Clearances [mm]", right_box)
        fit_form = QtWidgets.QFormLayout(fit_group)
        self._fit_spins: Dict[str, QtWidgets.QDoubleSpinBox] = {}
        for key in FITS:
            sp = QtWidgets.QDoubleSpinBox(fit_group)
            sp.setObjectName(f"CmmFitSpin_{key}")
            sp.setRange(0., 5.)
            sp.setDecimals(4)
            sp.setSingleStep(0.01)
            sp.setSpecialValueText("Required")
            sp.setSuffix(" mm")
            fit_form.addRow(f"{key[:-2]} (nom. {self._state[key]*1000:.4f} mm)", sp)
            self._fit_spins[key] = sp
        right_lay.addWidget(fit_group)

        ping_group = QtWidgets.QGroupBox("Modal Ping-Test Frequencies [Hz]", right_box)
        ping_form = QtWidgets.QFormLayout(ping_group)
        self._f_meas_spin = QtWidgets.QDoubleSpinBox(ping_group)
        self._f_meas_spin.setObjectName("PingFreqMeasSpin")
        self._f_meas_spin.setRange(0., 200000.)
        self._f_meas_spin.setDecimals(1)
        self._f_meas_spin.setSpecialValueText("Required")
        self._f_meas_spin.setSuffix(" Hz")
        ping_form.addRow("Measured f_meas:", self._f_meas_spin)

        self._f_fea_spin = QtWidgets.QDoubleSpinBox(ping_group)
        self._f_fea_spin.setObjectName("PingFreqFeaSpin")
        self._f_fea_spin.setRange(0., 200000.)
        self._f_fea_spin.setDecimals(1)
        self._f_fea_spin.setSpecialValueText("Required")
        self._f_fea_spin.setSuffix(" Hz")
        ping_form.addRow("FEA Predicted f_fea:", self._f_fea_spin)
        right_lay.addWidget(ping_group)
        right_lay.addStretch(1)
        split.addWidget(right_box)
        split.setSizes([360, 360])
        root.addWidget(split)

        self._confirm = QtWidgets.QCheckBox("I confirm the entered measurements and FEA reference", self)
        self._confirm.toggled.connect(self._confirmation_changed)
        root.addWidget(self._confirm)
        eval_row = QtWidgets.QHBoxLayout()
        self._eval_btn = QtWidgets.QPushButton("Evaluate As-Built CMM && Ping-Test", self)
        self._eval_btn.setObjectName("EvaluateAsBuiltBtn")
        self._eval_btn.clicked.connect(self.evaluate)
        eval_row.addWidget(self._eval_btn)
        self._result_lbl = QtWidgets.QLabel("", self)
        self._result_lbl.setObjectName("AsBuiltResultLbl")
        self._result_lbl.setWordWrap(True)
        eval_row.addWidget(self._result_lbl, stretch=1)
        root.addLayout(eval_row)

        self._out_table = QtWidgets.QTableWidget(0, 4, self)
        self._out_table.setObjectName("AsBuiltStackupTable")
        self._out_table.setHorizontalHeaderLabels(["Check / Metric", "Status", "Recomputed Value", "Notes"])
        self._out_table.verticalHeader().setVisible(False)
        self._out_table.verticalHeader().setDefaultSectionSize(22)
        self._out_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._out_table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self._out_table, stretch=1)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    @property
    def last_measured(self) -> Optional[AsBuiltMeasuredGeometry]:
        return self._last_measured

    @property
    def output_table(self) -> QtWidgets.QTableWidget:
        return self._out_table

    def _confirmation_changed(self, checked):
        if not checked:
            self._clear_results()
        else:
            self._eval_btn.setEnabled(True)

    def _clear_results(self):
        self._last_measured = None
        self._out_table.setRowCount(0)
        self._result_lbl.setText("AWAITING MEASUREMENTS")
        self._result_lbl.setStyleSheet("")
        with QtCore.QSignalBlocker(self._confirm):
            self._confirm.setChecked(False)
        self._eval_btn.setEnabled(False)

    def evaluate(self) -> Optional[AsBuiltMeasuredGeometry]:
        if not self._confirm.isChecked() or any(sp.value() <= 0 for sp in self._inputs):
            self._clear_results()
            return None
        pal = get_palette(self._theme_name)
        cmm_radii = {k: float(sp.value()) for k, sp in self._cmm_spins.items()}
        measured_fits = {k: float(sp.value()) / 1000.0 for k, sp in self._fit_spins.items()}
        f_meas = float(self._f_meas_spin.value())
        f_fea = float(self._f_fea_spin.value())
        try:
            res = measure_as_built(
                self._state,
                self._chain,
                cmm_radii_mm=cmm_radii,
                measured_fits_m=measured_fits,
                f_meas_Hz=f_meas,
                f_fea_Hz=f_fea,
            )
        except Exception as exc:
            self._clear_results()
            self._result_lbl.setText(f"Evaluation failed: {exc}")
            self._result_lbl.setStyleSheet(f"color: {pal.fail_fg}; font-weight: 700;")
            return None

        self._last_measured = res
        modal_ok = bool(res.stackup.get("modal_pass", False))
        checks = res.stackup.get("checks", {})
        all_ok = modal_ok and all(checks.values())
        self._result_lbl.setText(
            f"As-Built SHA: {res.geometry_sha256[:12]} | Modal Err: {res.modal_error_pct:.3f}% "
            f"({'PASS' if modal_ok else 'FAIL'}) | Measured fits & modal checks: {'PASS' if all_ok else 'FAIL'}"
        )
        self._result_lbl.setStyleSheet(f"color: {pal.pass_fg if all_ok else pal.fail_fg}; font-weight: 700;")

        cl = res.stackup.get("clearances", {})
        gdt = res.stackup.get("results", {})
        rows = [
            (
                "Modal Ping-Test",
                "PASS" if modal_ok else "FAIL",
                f"{res.modal_error_pct:.3f}%",
                f"limit <= {float(self._state['qa_ping_test_modal_freq_err_max_pct']):.2f}%",
            ),
            (
                "C1 Comp Exit Stackup",
                "PASS" if checks.get("C1") else "FAIL",
                f"min={gdt.get('gdt_c1_comp_exit_wc_min_m', 0)*1000:.3f} mm, max={gdt.get('gdt_c1_comp_exit_wc_max_m', 0)*1000:.3f} mm",
                f"hot_100={cl.get('comp_cl_hot_100_m', 0)*1000:.3f} mm (WC 0.12..0.40 mm, runout <= min(0.025 mm, 10% hot))",
            ),
            (
                "C2 Comp Inducer Stackup",
                "PASS" if checks.get("C2") else "FAIL",
                f"min={gdt.get('gdt_c2_inducer_wc_min_m', 0)*1000:.3f} mm",
                f"hot_inducer={cl.get('comp_inducer_hot_m', 0)*1000:.3f} mm (req >= 0.15 mm)",
            ),
            (
                "C3 Turbine Pinch/Hot",
                "PASS" if checks.get("C3") else "FAIL",
                f"pinch_min={gdt.get('gdt_c3_turb_pinch_wc_min_m', 0)*1000:.3f} mm, hot_max={gdt.get('gdt_c3_turb_hot_wc_max_m', 0)*1000:.3f} mm",
                f"turb_pinch={cl.get('turb_cl_pinch_m', 0)*1000:.3f} mm (req 0.10..0.40 mm)",
            ),
            (
                "C4 NGV Throat Calib",
                "PASS" if checks.get("C4") else "FAIL",
                f"err={gdt.get('gdt_c4_ngv_calibrated_wc_err_pct', 0):.3f}%",
                f"tol <= {float(self._state['ngv_throat_tol_pct']):.2f}% <= 1.5%",
            ),
            (
                "C5 Tie-Bolt Retention",
                "PASS" if checks.get("C5") else "FAIL",
                f"hot={gdt.get('gdt_c5_tiebolt_preload_hot_N', 0):.0f} N ({gdt.get('gdt_c5_tiebolt_retention_pct', 0):.1f}%)",
                f"req >= {gdt.get('gdt_c5_tiebolt_req_min_N', 0):.0f} N & >= 60%",
            ),
        ]
        self._out_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                item = QtWidgets.QTableWidgetItem(text)
                if j == 1:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.pass_fg if text == "PASS" else pal.fail_fg)))
                self._out_table.setItem(i, j, item)
        self._out_table.resizeColumnsToContents()
        return res


class ManufacturingBomChainWidget(QtWidgets.QWidget):
    """UI-12: Dynamic BOM, Hot->Cold->Mfg Geometry Chain & GD&T C1-C5 Inspector."""

    def __init__(
        self,
        graph: Optional[MasterGraph] = None,
        *,
        catalog_repository: CatalogRepository = DEFAULT_CATALOG,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._catalog = catalog_repository
        self._theme_name = theme_name
        self._state: Optional[DesignState] = None
        self._cached_inputs = None
        self._chain: Optional[GeometryChain] = None
        self._bom: Tuple[BOMRecord, ...] = ()
        self._stackup: Dict[str, Any] = {}
        self._build_ui()
        self.apply_theme(theme_name)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self._summary_lbl = QtWidgets.QLabel("Manufacturing Chain: waiting for state...", self)
        self._summary_lbl.setObjectName("MfgChainSummaryLbl")
        self._summary_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        top.addWidget(self._summary_lbl, stretch=1)

        self._cmm_btn = QtWidgets.QPushButton("As-Built CMM && Ping-Test...", self)
        self._cmm_btn.setObjectName("OpenAsBuiltCmmBtn")
        self._cmm_btn.clicked.connect(self.open_as_built_dialog)
        top.addWidget(self._cmm_btn)
        root.addLayout(top)

        self._blocker_banner = QtWidgets.QLabel("", self)
        self._blocker_banner.setObjectName("MfgChainBlockersBanner")
        self._blocker_banner.setVisible(False)
        root.addWidget(self._blocker_banner)
        self._blocker_details = QtWidgets.QPlainTextEdit(self)
        self._blocker_details.setReadOnly(True)
        self._blocker_details.setMaximumHeight(78)
        self._blocker_details.hide()
        root.addWidget(self._blocker_details)

        self._tabs = QtWidgets.QTabWidget(self)
        self._tabs.setObjectName("MfgBomChainTabs")
        root.addWidget(self._tabs, stretch=1)

        # Tab 0: Dynamic BOM
        bom_page = QtWidgets.QWidget(self._tabs)
        bom_lay = QtWidgets.QVBoxLayout(bom_page)
        bom_lay.setContentsMargins(2, 2, 2, 2)
        self._bom_totals_lbl = QtWidgets.QLabel("BOM Totals: --", bom_page)
        self._bom_totals_lbl.setObjectName("BomTotalsLbl")
        bom_lay.addWidget(self._bom_totals_lbl)
        self._bom_table = QtWidgets.QTableWidget(0, 12, bom_page)
        self._bom_table.setObjectName("DynamicBomTable")
        self._bom_table.setHorizontalHeaderLabels(
            [
                "Item",
                "Part ID",
                "MAKE/BUY",
                "Qty",
                "Material",
                "Catalog Code",
                "Process",
                "Mass [kg]",
                "Mass Source",
                "Mfg Geom SHA",
                "Drawing Ref",
                "Inspection / Evidence",
            ]
        )
        self._bom_table.verticalHeader().setVisible(False)
        self._bom_table.verticalHeader().setDefaultSectionSize(22)
        self._bom_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._bom_table.setAlternatingRowColors(True)
        self._bom_table.horizontalHeader().setStretchLastSection(True)
        bom_lay.addWidget(self._bom_table, stretch=1)
        self._tabs.addTab(bom_page, "Dynamic BOM")

        # Tab 1: Hot -> Cold -> Mfg Chain
        chain_page = QtWidgets.QWidget(self._tabs)
        chain_lay = QtWidgets.QVBoxLayout(chain_page)
        chain_lay.setContentsMargins(2, 2, 2, 2)
        self._chain_meta_lbl = QtWidgets.QLabel("", chain_page)
        self._chain_meta_lbl.setObjectName("GeometryChainMetaLbl")
        self._chain_meta_lbl.setWordWrap(True)
        chain_lay.addWidget(self._chain_meta_lbl)
        self._chain_table = QtWidgets.QTableWidget(0, 8, chain_page)
        self._chain_table.setObjectName("HotColdMfgTable")
        self._chain_table.setHorizontalHeaderLabels(
            [
                "Part ID",
                "Hot Max R [mm]",
                "Cold Max R [mm]",
                "Mfg Max R [mm]",
                "Cold - Hot [mm]",
                "Mfg - Cold [mm]",
                "Process",
                "Temp [K] / alpha",
            ]
        )
        self._chain_table.verticalHeader().setVisible(False)
        self._chain_table.verticalHeader().setDefaultSectionSize(22)
        self._chain_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._chain_table.setAlternatingRowColors(True)
        self._chain_table.horizontalHeader().setStretchLastSection(True)
        chain_lay.addWidget(self._chain_table, stretch=1)
        self._tabs.addTab(chain_page, "Hot -> Cold -> Mfg Chain")

        # Tab 2: GD&T C1-C5 Stackup
        gdt_page = QtWidgets.QWidget(self._tabs)
        gdt_lay = QtWidgets.QVBoxLayout(gdt_page)
        gdt_lay.setContentsMargins(2, 2, 2, 2)
        self._gdt_table = QtWidgets.QTableWidget(0, 4, gdt_page)
        self._gdt_table.setObjectName("GdtStackupTable")
        self._gdt_table.setHorizontalHeaderLabels(["Chain", "Status", "Worst-Case Value", "Criterion"])
        self._gdt_table.verticalHeader().setVisible(False)
        self._gdt_table.verticalHeader().setDefaultSectionSize(22)
        self._gdt_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._gdt_table.setAlternatingRowColors(True)
        self._gdt_table.horizontalHeader().setStretchLastSection(True)
        gdt_lay.addWidget(self._gdt_table, stretch=1)
        self._tabs.addTab(gdt_page, "GD&T C1–C5 Stackup")

    @property
    def bom_table(self) -> QtWidgets.QTableWidget:
        return self._bom_table

    @property
    def chain_table(self) -> QtWidgets.QTableWidget:
        return self._chain_table

    @property
    def gdt_table(self) -> QtWidgets.QTableWidget:
        return self._gdt_table

    @property
    def latest_chain(self) -> Optional[GeometryChain]:
        return self._chain

    @property
    def latest_bom(self) -> Tuple[BOMRecord, ...]:
        return self._bom

    def set_catalog_repository(self, repo: CatalogRepository) -> None:
        self._catalog = repo
        self._cached_inputs = None

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._summary_lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 700; font-size: 11px;")
        self._bom_totals_lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 600; font-size: 11px;")
        self._chain_meta_lbl.setStyleSheet(f"color: {pal.text_muted}; font-size: 11px;")
        self._blocker_banner.setStyleSheet(
            f"background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
            "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
        )

    def open_as_built_dialog(self) -> None:
        if self._state is None or self._chain is None or not self.isEnabled():
            return
        dlg = AsBuiltCmmDialog(
            self._state,
            self._graph,
            catalog_repository=self._catalog,
            chain=self._chain,
            theme_name=self._theme_name,
            parent=self,
        )
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _clear_results(self):
        self._cached_inputs = self._chain = None
        self._bom, self._stackup = (), {}
        self._summary_lbl.clear()
        self._bom_totals_lbl.clear()
        self._chain_meta_lbl.clear()
        self._summary_lbl.setToolTip("")
        self._blocker_banner.clear()
        self._blocker_banner.hide()
        self._blocker_details.clear()
        self._blocker_details.hide()
        self._cmm_btn.setEnabled(False)
        for table in (self._bom_table, self._chain_table, self._gdt_table):
            table.setRowCount(0)

    def update_from_state(self, state: Optional[DesignState]) -> None:
        previous, self._state = self._state, state
        inputs = (id(self._graph), id(self._catalog))
        if previous is not state or self._cached_inputs != inputs or state is None:
            self._clear_results()
            if state is None:
                return
            try:
                chain = build_geometry_chain(state, graph=self._graph, catalog_repository=self._catalog)
                bom = generate_bom(state, chain, catalog_repository=self._catalog)
                stackup = evaluate_stackup(state, chain.routes, chain.manufacturing.geometry_sha256)
                self._chain = chain
                self._bom = bom
                self._stackup = stackup
                self._cached_inputs = inputs
                self._cmm_btn.setEnabled(True)
            except Exception as exc:
                self._clear_results()
                self._summary_lbl.setText("Manufacturing chain unavailable")
                self._blocker_details.setPlainText(str(exc))
                self._blocker_details.show()
                return

        chain = self._chain
        assert chain is not None
        pal = get_palette(self._theme_name)
        self._summary_lbl.setText(
            f"Hot={chain.hot.geometry_sha256[:10]}  ->  Cold={chain.cold.geometry_sha256[:10]}  ->  "
            f"Mfg={chain.manufacturing.geometry_sha256[:10]}  |  BOM={len(self._bom)} items"
        )
        self._summary_lbl.setToolTip(self._summary_lbl.text())
        self._blocker_banner.setText(f"Manufacturing blockers ({len(chain.blockers)})")
        self._blocker_banner.setVisible(bool(chain.blockers))
        self._blocker_details.setPlainText("\n".join(chain.blockers))
        self._blocker_details.setVisible(bool(chain.blockers))
        known = sum(r.mass_kg * r.quantity for r in self._bom if r.mass_kg is not None)
        unknown = sum(r.mass_kg is None for r in self._bom)
        self._bom_totals_lbl.setWordWrap(True)
        self._bom_totals_lbl.setText(f"Known mass subtotal {known:.3f} kg | Unknown mass {unknown}/{len(self._bom)} lines")
        self._bom_table.setRowCount(len(self._bom))
        for i, rec in enumerate(self._bom):
            ev_s = ", ".join(rec.approved_evidence) if rec.approved_evidence else "pending_release"
            vals = (
                f"{i + 1:02d}",
                rec.part_id,
                rec.make_buy,
                str(rec.quantity),
                rec.material or "—",
                rec.catalog_code or "—",
                rec.process,
                f"{rec.mass_kg:.4f}" if rec.mass_kg is not None else "n/a",
                rec.mass_source,
                rec.mfg_geometry_sha256[:12],
                rec.drawing_ref,
                f"{rec.inspection} [{ev_s}]",
            )
            for j, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                if j == 2:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    col = pal.accent_blue if text == "MAKE" else pal.accent_teal
                    item.setForeground(QtGui.QBrush(QtGui.QColor(col)))
                self._bom_table.setItem(i, j, item)
        self._bom_table.resizeColumnsToContents()

        # Populate Hot -> Cold -> Mfg Chain
        stock = chain.manufacturing.machining_allowance_mm
        dist = chain.manufacturing.distortion
        self._chain_meta_lbl.setText(
            f"CNC Stock [mm]: datum={stock.get('datum', 0):.3f}, bearing={stock.get('bearing', 0):.3f}, "
            f"spigot={stock.get('spigot', 0):.3f}, shroud={stock.get('shroud', 0):.3f}  |  "
            f"LPBF Distortion Compensation: {'ENABLED' if dist.get('compensation_enabled') else 'DISABLED'}"
        )
        route_items = list(chain.routes.items())
        self._chain_table.setRowCount(len(route_items))
        for i, (pid, route) in enumerate(route_items):
            r_hot = chain.hot.radius_mm(pid)
            r_cold = chain.cold.radius_mm(pid)
            r_mfg = chain.manufacturing.radius_mm(pid)
            vals = (
                pid,
                f"{r_hot:.4f}",
                f"{r_cold:.4f}",
                f"{r_mfg:.4f}",
                f"{r_cold - r_hot:+.4f}",
                f"{r_mfg - r_cold:+.4f}",
                str(route.get("process") or "UNRESOLVED"),
                f"{route.get('temperature_K', 0):.1f} K / {route.get('alpha_per_K', 0)*1e6:.2f} ppm/K",
            )
            for j, text in enumerate(vals):
                self._chain_table.setItem(i, j, QtWidgets.QTableWidgetItem(text))
        self._chain_table.resizeColumnsToContents()

        # Populate GD&T C1-C5 Stackup
        checks = self._stackup.get("checks", {})
        gdt = self._stackup.get("results", {})
        gdt_rows = (
            ("C1 Comp Exit", checks.get("C1"), f"{gdt.get('gdt_c1_comp_exit_wc_min_m',0)*1000:.3f} .. {gdt.get('gdt_c1_comp_exit_wc_max_m',0)*1000:.3f} mm", "0.12 .. 0.40 mm + runout <= min(0.025 mm, 10% hot)"),
            ("C2 Comp Inducer", checks.get("C2"), f"min {gdt.get('gdt_c2_inducer_wc_min_m',0)*1000:.3f} mm", ">= 0.15 mm"),
            ("C3 Turbine Pinch/Hot", checks.get("C3"), f"pinch {gdt.get('gdt_c3_turb_pinch_wc_min_m',0)*1000:.3f} .. hot {gdt.get('gdt_c3_turb_hot_wc_max_m',0)*1000:.3f} mm", "0.10 .. 0.40 mm"),
            ("C4 NGV Throat", checks.get("C4"), f"{gdt.get('gdt_c4_ngv_calibrated_wc_err_pct',0):.3f}%", f"<= {float(state['ngv_throat_tol_pct']):.2f}% (<=1.5%)"),
            ("C5 Tie-Bolt Hot", checks.get("C5"), f"{gdt.get('gdt_c5_tiebolt_preload_hot_N',0):.0f} N ({gdt.get('gdt_c5_tiebolt_retention_pct',0):.1f}%)", f">= {gdt.get('gdt_c5_tiebolt_req_min_N',0):.0f} N & >= 60%"),
        )
        self._gdt_table.setRowCount(len(gdt_rows))
        for i, (name, ok_flag, val_s, crit_s) in enumerate(gdt_rows):
            st_txt = "PASS" if ok_flag else "FAIL"
            for j, text in enumerate((name, st_txt, val_s, crit_s)):
                item = QtWidgets.QTableWidgetItem(text)
                if j == 1:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.pass_fg if ok_flag else pal.fail_fg)))
                self._gdt_table.setItem(i, j, item)
        self._gdt_table.resizeColumnsToContents()
