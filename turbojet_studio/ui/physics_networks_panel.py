"""UI-10: Lazy-loaded Quasi-3D Throughflow & Secondary-Air / Thermal Network Panels.

Pure Qt `QPainter` visualizations (zero Matplotlib/VTK startup overhead):
  1. `ThroughflowPanelWidget`:
     - On-demand cached `solve_engine_throughflow(state, graph)` per blade row
       (`impeller`, `diffuser`, `ngv`, `rotor`).
     - Hub-to-shroud table + spanwise `QPainter` angle (`beta_in`, `beta_out`) & `reaction(r)` plot.
     - Displays `valid_for_cad`, `mass_error_pct`, `energy_error_pct`, `min_hub_reaction`,
       and explicit `blocking_reasons`.
  2. `AirThermalNetworkWidget`:
     - On-demand cached `evaluate_air_and_thermal_transient(state, catalog_repository)`.
     - Cavity pressures, branch mass flows, `hot_gas_ingestion_detected` alert banner,
       steady thermal nodal temperatures & energy residuals.
     - Pure-`QPainter` **0–900 s Post-Shutdown Heat-Soak Transient Curve** for
       `T_front`, `T_rear`, `T_housing`, and `T_disk`.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.catalogs import DEFAULT_CATALOG, CatalogRepository
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.solvers.thermal_network import ThermalResult, evaluate_air_and_thermal_transient
from turbojet_studio.solvers.throughflow import ThroughflowResult, solve_engine_throughflow
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


class ThroughflowSpanCanvas(QtWidgets.QWidget):
    """Pure QPainter spanwise distribution of blade angles (`beta_in`, `beta_out`) and `reaction(r)`."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(280, 175)
        self._theme_name = DEFAULT_THEME
        self._title = "Spanwise Blade Angles & Reaction"
        self._sections: Tuple[Any, ...] = ()

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_sections(self, title: str, sections: Sequence[Any]) -> None:
        self._title = title
        self._sections = tuple(sections)
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        pal = get_palette(self._theme_name)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(pal.bg_canvas))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        p.setPen(QtGui.QColor(pal.text_primary))
        p.setFont(QtGui.QFont("Segoe UI", 9, QtGui.QFont.Weight.Bold))
        p.drawText(10, 18, self._title)

        if len(self._sections) < 2:
            p.setPen(QtGui.QColor(pal.text_muted))
            p.setFont(QtGui.QFont("Segoe UI", 8.5))
            p.drawText(
                QtCore.QRect(12, 32, w - 24, h - 42),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                "No spanwise sections for selected row (e.g. vaneless diffuser or non-converged MDA).",
            )
            p.end()
            return

        n = len(self._sections)
        spans = [i / max(1, n - 1) for i in range(n)]
        b_in = [float(s.beta_blade_in_deg) for s in self._sections]
        b_out = [float(s.beta_blade_out_deg) for s in self._sections]
        react = [float(s.reaction) for s in self._sections]

        ang_min = min(min(b_in), min(b_out)) - 5.0
        ang_max = max(max(b_in), max(b_out)) + 5.0
        if ang_max - ang_min < 10.0:
            ang_max = ang_min + 10.0

        r_min = min(-0.05, min(react) - 0.05)
        r_max = max(1.05, max(react) + 0.05)

        plot = QtCore.QRectF(50, 28, max(80, w - 102), max(70, h - 56))
        p.fillRect(plot, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.grid_line), 1, QtCore.Qt.PenStyle.DotLine))
        for k in range(5):
            fy = plot.top() + k * plot.height() / 4.0
            p.drawLine(QtCore.QPointF(plot.left(), fy), QtCore.QPointF(plot.right(), fy))

        def to_ang(sp: float, val: float) -> QtCore.QPointF:
            v = (val - ang_min) / (ang_max - ang_min)
            return QtCore.QPointF(plot.left() + sp * plot.width(), plot.bottom() - v * plot.height())

        def to_react(sp: float, val: float) -> QtCore.QPointF:
            v = (val - r_min) / (r_max - r_min)
            return QtCore.QPointF(plot.left() + sp * plot.width(), plot.bottom() - v * plot.height())

        # Zero reaction reference line
        y0 = to_react(0.0, 0.0).y()
        p.setPen(QtGui.QPen(QtGui.QColor(pal.fail_fg), 1.0, QtCore.Qt.PenStyle.DashLine))
        p.drawLine(QtCore.QPointF(plot.left(), y0), QtCore.QPointF(plot.right(), y0))

        # Beta_in (blue)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.accent_blue), 2.0))
        p.drawPolyline(QtGui.QPolygonF([to_ang(sp, val) for sp, val in zip(spans, b_in)]))
        # Beta_out (teal/green)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.accent_teal), 2.0))
        p.drawPolyline(QtGui.QPolygonF([to_ang(sp, val) for sp, val in zip(spans, b_out)]))
        # Reaction (amber/red)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.warn_fg), 2.0))
        p.drawPolyline(QtGui.QPolygonF([to_react(sp, val) for sp, val in zip(spans, react)]))
        for sp, rv in zip(spans, react):
            pt = to_react(sp, rv)
            p.setBrush(QtGui.QColor(pal.fail_fg if rv <= 0.0 else pal.warn_fg))
            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1))
            p.drawEllipse(pt, 3.2, 3.2)

        # Left axis (angles deg) & Right axis (reaction)
        p.setFont(QtGui.QFont("Segoe UI", 7.5))
        p.setPen(QtGui.QColor(pal.accent_blue))
        p.drawText(4, int(plot.top()) + 8, f"{ang_max:.0f}°")
        p.drawText(4, int(plot.bottom()), f"{ang_min:.0f}°")
        p.setPen(QtGui.QColor(pal.warn_fg))
        p.drawText(int(plot.right()) + 4, int(plot.top()) + 8, f"R={r_max:.2f}")
        p.drawText(int(plot.right()) + 4, int(plot.bottom()), f"R={r_min:.2f}")

        p.setPen(QtGui.QColor(pal.text_muted))
        p.drawText(int(plot.left()), h - 8, "Hub (0%)")
        p.drawText(int(plot.right()) - 52, h - 8, "Shroud (100%)")

        p.setPen(QtGui.QColor(pal.accent_blue))
        p.drawText(int(plot.left()) + 6, int(plot.top()) + 13, "— beta_in")
        p.setPen(QtGui.QColor(pal.accent_teal))
        p.drawText(int(plot.left()) + 72, int(plot.top()) + 13, "— beta_out")
        p.setPen(QtGui.QColor(pal.warn_fg))
        p.drawText(int(plot.left()) + 148, int(plot.top()) + 13, "— reaction")
        p.end()


class ThroughflowPanelWidget(QtWidgets.QWidget):
    """On-demand Quasi-3D Throughflow viewer (hub-to-shroud blade tables + plots + CAD validity)."""

    _ROW_MAP = (
        ("impeller", "Impeller"),
        ("diffuser", "Diffuser"),
        ("ngv", "Turbine NGV"),
        ("rotor", "Turbine Rotor"),
    )

    def __init__(
        self,
        graph: Optional[MasterGraph] = None,
        *,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._theme_name = theme_name
        self._state: Optional[DesignState] = None
        self._cache_key: Optional[Tuple[int, str]] = None
        self._result: Optional[ThroughflowResult] = None
        self._build_ui()
        self.apply_theme(theme_name)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self._status_lbl = QtWidgets.QLabel("Throughflow: waiting for state...", self)
        self._status_lbl.setObjectName("ThroughflowStatusLbl")
        self._status_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        top.addWidget(self._status_lbl, stretch=1)

        top.addWidget(QtWidgets.QLabel("Row:", self))
        self._row_combo = QtWidgets.QComboBox(self)
        self._row_combo.setObjectName("ThroughflowRowCombo")
        for key, label in self._ROW_MAP:
            self._row_combo.addItem(label, key)
        self._row_combo.currentIndexChanged.connect(self._render_selected_row)
        top.addWidget(self._row_combo)

        top.addWidget(QtWidgets.QLabel("Vortex:", self))
        self._vortex_combo = QtWidgets.QComboBox(self)
        self._vortex_combo.setObjectName("ThroughflowVortexCombo")
        self._vortex_combo.addItems(["free", "forced"])
        self._vortex_combo.currentIndexChanged.connect(self._force_recompute)
        top.addWidget(self._vortex_combo)
        root.addLayout(top)

        self._block_banner = QtWidgets.QLabel("", self)
        self._block_banner.setObjectName("ThroughflowBlockingBanner")
        self._block_banner.setVisible(False)
        root.addWidget(self._block_banner)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)
        self._canvas = ThroughflowSpanCanvas(split)
        split.addWidget(self._canvas)

        self._table = QtWidgets.QTableWidget(0, 11, split)
        self._table.setObjectName("ThroughflowSpanTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Span",
                "r_in [mm]",
                "r_out [mm]",
                "beta_in [°]",
                "beta_out [°]",
                "wrap [°]",
                "chord [mm]",
                "thick [mm]",
                "reaction",
                "Cm_in [m/s]",
                "Cm_out [m/s]",
            ]
        )
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(21)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self._table)
        split.setSizes([200, 180])
        root.addWidget(split, stretch=1)

    @property
    def span_table(self) -> QtWidgets.QTableWidget:
        return self._table

    @property
    def row_combo(self) -> QtWidgets.QComboBox:
        return self._row_combo

    @property
    def latest_result(self) -> Optional[ThroughflowResult]:
        return self._result

    def set_graph(self, graph: Optional[MasterGraph]) -> None:
        self._graph = graph

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._canvas.set_theme(theme_name)
        self._block_banner.setStyleSheet(
            f"background-color: {pal.fail_bg}; color: {pal.fail_fg}; border: 1px solid {pal.fail_border}; "
            "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
        )
        self._update_status_style()

    def _update_status_style(self) -> None:
        pal = get_palette(self._theme_name)
        ok = self._result is not None and self._result.valid_for_cad
        col = pal.pass_fg if ok else (pal.fail_fg if self._result is not None else pal.text_primary)
        self._status_lbl.setStyleSheet(f"color: {col}; font-weight: 700; font-size: 11px;")

    def _force_recompute(self) -> None:
        self._cache_key = None
        if self._state is not None:
            self.update_from_state(self._state)

    def update_from_state(self, state: Optional[DesignState]) -> None:
        previous, self._state = self._state, state
        vortex = self._vortex_combo.currentText()
        key = (id(self._graph), vortex)
        if previous is not state or self._cache_key != key or state is None:
            self._cache_key = self._result = None
            self._render_selected_row()
            self._block_banner.hide()
            self._status_lbl.clear()
            if state is None:
                return
            try:
                self._result = solve_engine_throughflow(state, self._graph, n_span=7, vortex=vortex)
            except Exception as exc:
                self._status_lbl.setText(f"Throughflow unavailable: {exc}")
                return
            self._cache_key = key
        res = self._result
        assert res is not None
        m_err = f"{res.mass_error_pct:.4f}%" if res.mass_error_pct is not None else "n/a"
        e_err = f"{res.energy_error_pct:.4f}%" if res.energy_error_pct is not None else "n/a"
        hub_r = f"{res.min_hub_reaction:.3f}" if res.min_hub_reaction is not None else "n/a"
        badge = "VALID FOR CAD" if res.valid_for_cad else "BLOCKED"
        self._status_lbl.setText(
            f"Quasi-3D Throughflow [{badge}]  |  Mass err={m_err}  |  Energy err={e_err}  |  Min Hub Reaction={hub_r}"
        )
        self._update_status_style()
        if res.blocking_reasons:
            self._block_banner.setText("Blocking reasons: " + ", ".join(res.blocking_reasons))
            self._block_banner.setVisible(True)
        else:
            self._block_banner.setVisible(False)
        self._render_selected_row()

    def _render_selected_row(self) -> None:
        pal = get_palette(self._theme_name)
        if self._result is None:
            self._canvas.set_sections("Spanwise Blade Sections", ())
            self._table.setRowCount(0)
            return
        row_key = str(self._row_combo.currentData() or "impeller")
        row_lbl = self._row_combo.currentText()
        sections = getattr(self._result, row_key, ()) or ()
        self._canvas.set_sections(f"{row_lbl} — Spanwise Angles (deg) & Reaction(r)", sections)

        self._table.setRowCount(len(sections))
        n = len(sections)
        for i, sec in enumerate(sections):
            pct = 100.0 * i / max(1, n - 1)
            vals = (
                f"{pct:.0f}%",
                f"{sec.inlet.r * 1000.0:.2f}",
                f"{sec.outlet.r * 1000.0:.2f}",
                f"{sec.beta_blade_in_deg:.2f}",
                f"{sec.beta_blade_out_deg:.2f}",
                f"{sec.wrap_angle_deg:.2f}",
                f"{sec.chord_m * 1000.0:.2f}",
                f"{sec.thickness_m * 1000.0:.2f}",
                f"{sec.reaction:.3f}",
                f"{sec.inlet.C_m:.1f}",
                f"{sec.outlet.C_m:.1f}",
            )
            for j, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                if j == 8 and row_key in ("impeller", "rotor") and sec.reaction <= 0.0:
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.fail_fg)))
                self._table.setItem(i, j, item)
        self._table.resizeColumnsToContents()


class HeatSoakCurveCanvas(QtWidgets.QWidget):
    """Pure QPainter 0–900 s Post-Shutdown Heat-Soak Transient Curve."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(280, 175)
        self._theme_name = DEFAULT_THEME
        self._history: Tuple[Tuple[float, ...], ...] = ()
        self._soak_K: float = 0.0
        self._limits = ()

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_transient(
        self,
        history: Sequence[Tuple[float, ...]],
        *,
        post_shutdown_heat_soak_K: float,
        bearing_limit_K: float = 473.15,
    ) -> None:
        self._history = tuple(history)
        self._soak_K = float(post_shutdown_heat_soak_K)
        self._limits = (("Foil", 698.15),) if bearing_limit_K == 698.15 else (
            ("Front", 403.15), ("Rear", 473.15))
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        pal = get_palette(self._theme_name)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(pal.bg_canvas))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        if len(self._history) < 2:
            p.end()
            return
        p.setPen(QtGui.QColor(pal.text_primary))
        p.setFont(QtGui.QFont("Segoe UI", 9, QtGui.QFont.Weight.Bold))
        p.drawText(
            10,
            18,
            f"Post-Shutdown Heat-Soak Transient (0–900 s) | Peak Bearing Rise: +{self._soak_K:.2f} K",
        )


        ts = [r[0] for r in self._history]
        t_front = [r[1] for r in self._history]
        t_rear = [r[2] for r in self._history]
        t_hous = [r[3] for r in self._history]
        t_disk = [r[4] for r in self._history]

        all_y = t_front + t_rear + t_hous + t_disk + [k for _, k in self._limits]
        y_min = max(250.0, min(all_y) - 15.0)
        y_max = max(y_min + 30.0, max(all_y) + 20.0)
        x_min, x_max = ts[0], max(ts[-1], 900.0)

        plot = QtCore.QRectF(54, 28, max(80, w - 68), max(70, h - 56))
        p.fillRect(plot, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.grid_line), 1, QtCore.Qt.PenStyle.DotLine))
        for k in range(5):
            fy = plot.top() + k * plot.height() / 4.0
            fx = plot.left() + k * plot.width() / 4.0
            p.drawLine(QtCore.QPointF(plot.left(), fy), QtCore.QPointF(plot.right(), fy))
            p.drawLine(QtCore.QPointF(fx, plot.top()), QtCore.QPointF(fx, plot.bottom()))

        def to_pt(t_s: float, temp_k: float) -> QtCore.QPointF:
            u = (t_s - x_min) / max(1.0, x_max - x_min)
            v = (temp_k - y_min) / (y_max - y_min)
            return QtCore.QPointF(plot.left() + u * plot.width(), plot.bottom() - v * plot.height())

        for label, limit in self._limits:
            y_lim = to_pt(0.0, limit).y()
            p.setPen(QtGui.QPen(QtGui.QColor(pal.fail_fg), 1.2, QtCore.Qt.PenStyle.DashLine))
            p.drawLine(QtCore.QPointF(plot.left(), y_lim), QtCore.QPointF(plot.right(), y_lim))
            p.drawText(int(plot.left()) + 5, int(y_lim) - 2, f"{label} steady {limit:.2f} K")

        disk_col = "#7c3aed" if pal.is_light else "#c084fc"
        series = (
            ("T_front", t_front, pal.accent_blue),
            ("T_rear", t_rear, pal.fail_fg),
            ("T_housing", t_hous, pal.warn_fg),
            ("T_disk", t_disk, disk_col),
        )
        for _lbl, ys_vals, col in series:
            p.setPen(QtGui.QPen(QtGui.QColor(col), 2.0))
            p.drawPolyline(QtGui.QPolygonF([to_pt(t_s, tv) for t_s, tv in zip(ts, ys_vals)]))

        p.setFont(QtGui.QFont("Segoe UI", 7.5))
        p.setPen(QtGui.QColor(pal.text_muted))
        p.drawText(4, int(plot.top()) + 8, f"{y_max:.0f} K")
        p.drawText(4, int(plot.bottom()), f"{y_min:.0f} K")
        p.drawText(int(plot.left()), h - 8, "0 s")
        p.drawText(int(plot.center().x()) - 18, h - 8, "450 s")
        p.drawText(int(plot.right()) - 32, h - 8, f"{x_max:.0f} s")

        lx = int(plot.left()) + 6
        for lbl, _vals, col in series:
            p.setPen(QtGui.QColor(col))
            p.drawText(lx, int(plot.top()) + 13, f"— {lbl}")
            lx += 74
        p.end()


class AirThermalNetworkWidget(QtWidgets.QWidget):
    """On-demand Secondary-Air / Seal Cavity & Thermal Network + 0–900 s Heat-Soak viewer (UI-10)."""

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
        self._cached_catalog = None
        self._air: Any = None
        self._thermal: Optional[ThermalResult] = None
        self._build_ui()
        self.apply_theme(theme_name)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        self._summary_lbl = QtWidgets.QLabel("Air & Thermal Network: waiting for state...", self)
        self._summary_lbl.setObjectName("AirThermalSummaryLbl")
        self._summary_lbl.setWordWrap(True)
        root.addWidget(self._summary_lbl)

        self._ingestion_banner = QtWidgets.QLabel("", self)
        self._ingestion_banner.setObjectName("HotGasIngestionBanner")
        self._ingestion_banner.setWordWrap(True)
        root.addWidget(self._ingestion_banner)

        v_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)
        top_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, v_split)

        self._air_table = QtWidgets.QTableWidget(0, 4, top_split)
        self._air_table.setObjectName("SecondaryAirTable")
        self._air_table.setHorizontalHeaderLabels(["Circuit Item", "Type", "Value", "Units / Note"])
        self._air_table.verticalHeader().setVisible(False)
        self._air_table.verticalHeader().setDefaultSectionSize(21)
        self._air_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._air_table.setAlternatingRowColors(True)
        self._air_table.horizontalHeader().setStretchLastSection(True)
        top_split.addWidget(self._air_table)

        self._thermal_table = QtWidgets.QTableWidget(0, 5, top_split)
        self._thermal_table.setObjectName("ThermalNodesTable")
        self._thermal_table.setHorizontalHeaderLabels(
            ["Node", "T_steady [K]", "T_steady [°C]", "Peak 900s [K]", "Residual [W]"]
        )
        self._thermal_table.verticalHeader().setVisible(False)
        self._thermal_table.verticalHeader().setDefaultSectionSize(21)
        self._thermal_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._thermal_table.setAlternatingRowColors(True)
        self._thermal_table.horizontalHeader().setStretchLastSection(True)
        top_split.addWidget(self._thermal_table)
        top_split.setSizes([380, 340])

        self._soak_canvas = HeatSoakCurveCanvas(v_split)
        v_split.addWidget(top_split)
        v_split.addWidget(self._soak_canvas)
        v_split.setSizes([195, 205])
        root.addWidget(v_split, stretch=1)

    @property
    def air_table(self) -> QtWidgets.QTableWidget:
        return self._air_table

    @property
    def thermal_table(self) -> QtWidgets.QTableWidget:
        return self._thermal_table

    @property
    def heat_soak_canvas(self) -> HeatSoakCurveCanvas:
        return self._soak_canvas

    @property
    def latest_thermal_result(self) -> Optional[ThermalResult]:
        return self._thermal

    @property
    def latest_air_result(self) -> Any:
        return self._air

    def set_catalog_repository(self, repo: CatalogRepository) -> None:
        self._catalog = repo
        self._cached_catalog = None

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
    def _ingesting_corners(self):
        corners = self._state.auxiliary_context.get("secondary_air_corners", {}) if self._state else {}
        return [k for k, data in corners.items() if data.get("hot_gas_ingestion_detected")]

        self._summary_lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 700; font-size: 11px;")
        self._soak_canvas.set_theme(theme_name)
        ing = bool(self._air is not None and self._air.hot_gas_ingestion_detected) or bool(self._ingesting_corners())

    def _style_ingestion_banner(self) -> None:
        pal = get_palette(self._theme_name)
        ing = bool(self._air is not None and self._air.hot_gas_ingestion_detected)
        if ing or self._air is None or (self._state is not None and not self._state['coupled_mda_converged']) or not self._air.converged:
            bg, fg, bd = pal.fail_bg, pal.fail_fg, pal.fail_border
        elif self._state.auxiliary_context.get("secondary_air_summary") is None:
            bg, fg, bd = pal.warn_bg, pal.warn_fg, pal.warn_border
        else:
            bg, fg, bd = pal.pass_bg, pal.pass_fg, pal.pass_border
        self._ingestion_banner.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
        )

    def _clear_results(self):
        self._cached_catalog = self._air = self._thermal = None
        self._air_table.setRowCount(0)
        self._thermal_table.setRowCount(0)
        self._summary_lbl.clear()
        self._ingestion_banner.clear()
        self._soak_canvas.set_transient((), post_shutdown_heat_soak_K=0.)
        self._style_ingestion_banner()

    def update_from_state(self, state: Optional[DesignState]) -> None:
        previous, self._state = self._state, state
        if previous is not state or self._cached_catalog is not self._catalog or state is None:
            self._clear_results()
            if state is None:
                return
            try:
                self._air, self._thermal = evaluate_air_and_thermal_transient(
                    state, catalog_repository=self._catalog)
            except Exception as exc:
                self._summary_lbl.setText(f"Air & Thermal FAILED: {exc}")
                data = state.auxiliary_context.get("secondary_air_summary") or {}
                self._ingestion_banner.setText("HOT GAS INGESTION DETECTED" if
                    data.get("hot_gas_ingestion_detected") else "Ingestion status unavailable")
                return
            self._cached_catalog = self._catalog
        air, th = self._air, self._thermal
        preview = state.auxiliary_context.get("secondary_air_summary") is None
        prefix = "STANDALONE PREVIEW | " if preview else (
            "" if state["coupled_mda_converged"] else "MDA FAILED | ")

        self._summary_lbl.setText(
            prefix +
            f"Secondary Air: {'CONVERGED' if air.converged else 'FAILED'} ({air.iterations} it, "
            f"max|res|={air.mass_balance_residual_kg_s:.2e} kg/s)  |  "
            f"Bleed={air.bleed_kg_s*1000:.2f} g/s, Brg={air.bearing_flow_kg_s*1000:.2f} g/s  |  "
            f"Thermal: {'CONVERGED' if th.converged else 'FAILED'} | Heat Soak (900 s)=+{th.post_shutdown_heat_soak_K:.2f} K"
        )
        ingested = self._ingesting_corners()
        if air.hot_gas_ingestion_detected:
            ingested.insert(0, "design")
        if ingested:
            self._ingestion_banner.setText("ALERT: HOT GAS INGESTION DETECTED — " + ", ".join(ingested))
        elif not air.converged or (not preview and not state["coupled_mda_converged"]):
            self._ingestion_banner.setText("FAILED — ingestion clearance unavailable")
        else:
            self._ingestion_banner.setText(
                f"Design rim_purge={air.branch_flows_kg_s['rim_purge']*1000:.2f} g/s, "
                f"aft_leak={air.branch_flows_kg_s['aft_leak']*1000:.2f} g/s — No Hot Gas Ingestion detected"
            )
        self._style_ingestion_banner()

        # Populate Secondary Air table
        air_rows: List[Tuple[str, str, str, str]] = []
        for k, v in air.cavity_pressures.items():
            air_rows.append((k, "Cavity P", f"{float(v)/1000.0:.2f}", "kPa"))
        for k, v in air.branch_flows_kg_s.items():
            note = "g/s (REVERSE!)" if float(v) < 0.0 else "g/s"
            air_rows.append((k, "Branch Flow", f"{float(v)*1000.0:.3f}", note))
        for k, v in air.mass_residuals_kg_s.items():
            air_rows.append((f"mass_res:{k}", "Residual", f"{float(v):.2e}", "kg/s"))

        pal = get_palette(self._theme_name)
        self._air_table.setRowCount(len(air_rows))
        for i, row in enumerate(air_rows):
            for j, text in enumerate(row):
                item = QtWidgets.QTableWidgetItem(text)
                if "REVERSE" in row[3]:
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.fail_fg)))
                self._air_table.setItem(i, j, item)
        self._air_table.resizeColumnsToContents()

        # Compute 900 s peaks per tracked node
        peaks: Dict[str, float] = {}
        if th.heat_soak_history:
            peaks["front"] = max(r[1] for r in th.heat_soak_history)
            peaks["rear"] = max(r[2] for r in th.heat_soak_history)
            peaks["housing"] = max(r[3] for r in th.heat_soak_history)
            peaks["disk"] = max(r[4] for r in th.heat_soak_history)
            if len(th.heat_soak_history[0]) > 5:
                peaks["back"] = max(r[5] for r in th.heat_soak_history)

        nodes = tuple(th.temperatures_K.keys())
        self._thermal_table.setRowCount(len(nodes))
        for i, n_name in enumerate(nodes):
            t_k = float(th.temperatures_K[n_name])
            pk = f"{peaks[n_name]:.2f}" if n_name in peaks else "N/A"
            res_w = float(th.energy_residuals_W[n_name])
            vals = (n_name, f"{t_k:.2f}", f"{t_k - 273.15:.1f}", pk, f"{res_w:.2e}")
            for j, text in enumerate(vals):
                self._thermal_table.setItem(i, j, QtWidgets.QTableWidgetItem(text))
        self._thermal_table.resizeColumnsToContents()

        limit_k = 698.15 if str(state["bearing_arch_type"]) == "gas_foil_oil_free_low_alt" else 473.15
        self._soak_canvas.set_transient(
            th.heat_soak_history,
            post_shutdown_heat_soak_K=th.post_shutdown_heat_soak_K,
            bearing_limit_K=limit_k,
        )
