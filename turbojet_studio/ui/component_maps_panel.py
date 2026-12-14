"""UI-09: Lazy-loaded Compressor & Turbine Component Maps Viewer / Importer.

Pure Qt `QPainter` rendering (0 MB Matplotlib/VTK overhead) displaying:
  - Compressor Map (`PR_c` vs `mdot_c`) with constant-`Nc` speed lines, surge/choke lines,
    design operating point, and `MissionEnvelope` / off-design corner overlay.
  - Turbine Map (`flow_factor` & `eta_t` vs `PR_t`) with choke marker and active design point.
  - `MapSource`, `map_sha256`, `out_of_domain` alert banner.
  - Tabular Map JSON Importer (`MapRepository.from_dict`) and Reset to Analytical Maps.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.design_state import DesignState
from turbojet_studio.solvers.maps import (
    AnalyticalCompressorMap,
    AnalyticalTurbineMap,
    MapRepository,
    TabularCompressorMap,
    TabularTurbineMap,
)
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


def _build_active_maps(state: Optional[DesignState]) -> Tuple[Any, Any, bool]:
    """Return `(compressor_map, turbine_map, has_custom_maps)` for the given DesignState."""

    aux = state.auxiliary_context or {}
    raw_maps = aux.get("component_maps", {})
    repo = MapRepository.from_dict(raw_maps)
    has_custom = bool(raw_maps)

    delta_2 = max(1e-6, float(state["Pt2_Pa"]) / 101325.0)
    theta_2 = max(1e-6, float(state["Tt2_K"]) / 288.15)
    mdot_c_des = float(state["mdot_air_kg_s"]) * math.sqrt(theta_2) / delta_2

    cmap = repo.compressor or AnalyticalCompressorMap(
        mdot_c_des=mdot_c_des,
        pr_des=float(state["PR_c"]),
        eta_c_des=float(state["eta_c_is"]),
        rni_threshold=float(state["rni_threshold"]),
        diffuser_type=str(state["comp_diffuser_type"]),
        backsweep_deg=float(state["backsweep_deg"]),
        tip_clearance_ratio_pct=float(state["tip_clearance_ratio_pct"]),
    )
    tmap = repo.turbine or AnalyticalTurbineMap(
        pr_des=float(state["PR_t"]), eta_t_des=float(state["eta_t_is"]),
    )
    return cmap, tmap, has_custom


class CompressorMapCanvas(QtWidgets.QWidget):
    """Pure QPainter Compressor Map (`PR_c` vs `mdot_c`) with Surge/Choke & Operating Point."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(260, 115)
        self._theme_name = DEFAULT_THEME
        self._cmap: Any = None
        self._op_point: Optional[Tuple[float, float, bool]] = None  # (mdot_c, PR_c, out_of_domain)
        self._env_points: List[Tuple[str, float, float, bool]] = []

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_map_data(
        self,
        cmap: Any,
        *,
        op_point: Optional[Tuple[float, float, bool]] = None,
        env_points: Sequence[Tuple[str, float, float, bool]] = (),
    ) -> None:
        self._cmap = cmap
        self._op_point = op_point
        self._env_points = list(env_points)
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
        src_name = getattr(getattr(self._cmap, "map_source", None), "value", "analytical")
        p.drawText(10, 18, f"Compressor Map — PR_c vs mdot_c ({src_name})")

        if self._cmap is None:
            p.end()
            return

        # Sample speed lines & surge/choke envelopes cleanly
        if isinstance(self._cmap, TabularCompressorMap):
            nc_list = list(self._cmap.Nc)
            betas = list(self._cmap.beta)
        else:
            nc_list = [0.55, 0.70, 0.85, 0.95, 1.00, 1.07]
            betas = [i / 14.0 for i in range(15)]

        speed_curves: List[Tuple[float, List[Tuple[float, float]]]] = []
        surge_pts: List[Tuple[float, float]] = []
        choke_pts: List[Tuple[float, float]] = []
        xs: List[float] = []
        ys: List[float] = []

        for nc in nc_list:
            curve: List[Tuple[float, float]] = []
            for b in betas:
                try:
                    ev = self._cmap.evaluate(nc, b, 1.0)
                    mx, py = float(ev["mdot_c"]), float(ev["PR_c"])
                    if math.isfinite(mx) and math.isfinite(py):
                        curve.append((mx, py))
                        xs.append(mx)
                        ys.append(py)
                except Exception:
                    continue
            if curve:
                speed_curves.append((nc, curve))
                choke_pts.append(curve[0])
                surge_pts.append(curve[-1])

        if self._op_point is not None:
            xs.append(self._op_point[0])
            ys.append(self._op_point[1])
        for _, mx, py, _ in self._env_points:
            xs.append(mx)
            ys.append(py)

        if not xs or not ys:
            p.end()
            return

        x_min = max(0.0, min(xs) * 0.90)
        x_max = max(x_min + 0.05, max(xs) * 1.08)
        y_min = max(1.0, min(ys) * 0.92)
        y_max = max(y_min + 0.25, max(ys) * 1.08)

        plot = QtCore.QRectF(48, 28, max(80, w - 62), max(48, h - 56))
        p.fillRect(plot, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.grid_line), 1, QtCore.Qt.PenStyle.DotLine))
        for k in range(5):
            fy = plot.top() + k * plot.height() / 4.0
            fx = plot.left() + k * plot.width() / 4.0
            p.drawLine(QtCore.QPointF(plot.left(), fy), QtCore.QPointF(plot.right(), fy))
            p.drawLine(QtCore.QPointF(fx, plot.top()), QtCore.QPointF(fx, plot.bottom()))

        def to_pt(mx: float, py: float) -> QtCore.QPointF:
            u = (mx - x_min) / (x_max - x_min)
            v = (py - y_min) / (y_max - y_min)
            return QtCore.QPointF(plot.left() + u * plot.width(), plot.bottom() - v * plot.height())

        # Draw speed lines
        p.setFont(QtGui.QFont("Segoe UI", 7))
        for nc, curve in speed_curves:
            pen_col = pal.accent_blue if abs(nc - 1.0) < 0.015 else pal.text_muted
            p.setPen(QtGui.QPen(QtGui.QColor(pen_col), 1.8 if abs(nc - 1.0) < 0.015 else 1.1))
            poly = QtGui.QPolygonF([to_pt(mx, py) for mx, py in curve])
            p.drawPolyline(poly)
            lbl_pt = to_pt(curve[-1][0], curve[-1][1])
            p.setPen(QtGui.QColor(pal.text_muted))
            p.drawText(int(lbl_pt.x()) - 20, int(lbl_pt.y()) - 4, f"{nc*100:.0f}%")

        # Draw surge line (red dashed) & choke line (amber dotted)
        if len(surge_pts) >= 2:
            p.setPen(QtGui.QPen(QtGui.QColor(pal.fail_fg), 1.8, QtCore.Qt.PenStyle.DashLine))
            p.drawPolyline(QtGui.QPolygonF([to_pt(mx, py) for mx, py in surge_pts]))
        if len(choke_pts) >= 2:
            p.setPen(QtGui.QPen(QtGui.QColor(pal.warn_fg), 1.4, QtCore.Qt.PenStyle.DotLine))
            p.drawPolyline(QtGui.QPolygonF([to_pt(mx, py) for mx, py in choke_pts]))

        # Draw envelope/mission points
        for _lbl, mx, py, ood in self._env_points:
            pt = to_pt(mx, py)
            col = pal.fail_fg if ood else pal.pass_fg
            p.setBrush(QtGui.QColor(col))
            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1))
            p.drawEllipse(pt, 3.5, 3.5)

        # Draw design operating point diamond
        if self._op_point is not None:
            mx, py, ood = self._op_point
            pt = to_pt(mx, py)
            col = pal.fail_fg if ood else pal.accent_blue
            diamond = QtGui.QPolygonF(
                [
                    QtCore.QPointF(pt.x(), pt.y() - 6),
                    QtCore.QPointF(pt.x() + 6, pt.y()),
                    QtCore.QPointF(pt.x(), pt.y() + 6),
                    QtCore.QPointF(pt.x() - 6, pt.y()),
                ]
            )
            p.setBrush(QtGui.QColor(col))
            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.2))
            p.drawPolygon(diamond)

        # Axes labels
        p.setPen(QtGui.QColor(pal.text_muted))
        p.setFont(QtGui.QFont("Segoe UI", 8))
        p.drawText(6, int(plot.top()) + 8, f"{y_max:.2f}")
        p.drawText(6, int(plot.bottom()), f"{y_min:.2f}")
        p.drawText(int(plot.left()), h - 8, f"{x_min:.2f}")
        p.drawText(int(plot.right()) - 38, h - 8, f"{x_max:.2f}")
        p.drawText(int(plot.center().x()) - 42, h - 8, "mdot_c [kg/s]")
        p.setPen(QtGui.QColor(pal.fail_fg))
        p.drawText(int(plot.right()) - 118, 18, "--- Surge   ··· Choke")
        p.end()


class TurbineMapCanvas(QtWidgets.QWidget):
    """Pure QPainter Turbine Map (`flow_factor` and `eta_t` vs `PR_t`)."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(240, 115)
        self._theme_name = DEFAULT_THEME
        self._tmap: Any = None
        self._op_pr: Optional[float] = None
        self._op_eta = self._choke_pr = self._y_max = None
        self._env_points = []

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_map_data(self, tmap, *, op_pr=None, op_eta=None, env_points=()) -> None:
        self._env_points = list(env_points)
        self._tmap = tmap
        self._choke_pr = self._y_max = None
        self._op_pr = op_pr
        self._op_eta = op_eta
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
        src_name = getattr(getattr(self._tmap, "map_source", None), "value", "analytical")
        p.drawText(10, 18, f"Turbine Map — Flow Factor & eta_t vs PR_t ({src_name})")

        if self._tmap is None:
            p.end()
            return

        if isinstance(self._tmap, TabularTurbineMap):
            prs = list(self._tmap.PR_t)
        else:
            pr_hi = max(3.2, (self._op_pr or 2.4) * 1.35)
            prs = [1.0 + i * (pr_hi - 1.0) / 24.0 for i in range(25)]
            prs = sorted(set(prs + [1.85]))  # Include the exact analytical choke transition.
        nt_ref = 1.0
        ff_pts: List[Tuple[float, float]] = []
        eta_pts: List[Tuple[float, float]] = []
        choke = None
        for pr in prs:
            try:
                ev = self._tmap.evaluate(nt_ref, pr)
                ff_pts.append((pr, float(ev["flow_factor"])))
                eta_pts.append((pr, float(ev["eta_t"])))
                if ev["choked"] and choke is None:
                    choke = pr
            except (ArithmeticError, ValueError) as exc:
                p.drawText(10, 40, f"Map evaluation failed: {exc}")
                p.end()
                return
        if len(ff_pts) < 2:
            p.end()
            return

        domain = prs + [x for _, x, _, _, _ in self._env_points]
        if self._op_pr is not None:
            domain.append(self._op_pr)
        x_min, x_max = min(domain), max(domain)
        y_min, y_max = 0., 1.10 * max([1.] + [y for _, y in ff_pts + eta_pts] +
                                     [y for _, _, y, _, _ in self._env_points])
        self._choke_pr, self._y_max = choke, y_max
        plot = QtCore.QRectF(48, 34, max(80, w - 62), max(48, h - 60))
        p.fillRect(plot, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.grid_line), 1, QtCore.Qt.PenStyle.DotLine))
        for k in range(5):
            fy = plot.top() + k * plot.height() / 4.0
            p.drawLine(QtCore.QPointF(plot.left(), fy), QtCore.QPointF(plot.right(), fy))

        def to_pt(x_v: float, y_v: float) -> QtCore.QPointF:
            u = (x_v - x_min) / (x_max - x_min)
            v = (y_v - y_min) / (y_max - y_min)
            return QtCore.QPointF(plot.left() + u * plot.width(), plot.bottom() - v * plot.height())

        if choke is not None:
            p.setPen(QtGui.QPen(QtGui.QColor(pal.warn_fg), 1., QtCore.Qt.PenStyle.DashLine))
            p.drawLine(to_pt(choke, 0), to_pt(choke, y_max))
            p.drawText(to_pt(choke, .1), "Choked")
        for _, pr, flow, eta, outside in self._env_points:
            p.setPen(QtGui.QColor(pal.fail_fg if outside else pal.text_primary))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawEllipse(to_pt(pr, eta), 3., 3.)
            p.drawEllipse(to_pt(pr, flow), 3., 3.)

        # Flow factor curve (blue)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.accent_blue), 2.0))
        p.drawPolyline(QtGui.QPolygonF([to_pt(x, y) for x, y in ff_pts]))

        # Efficiency curve (teal/green)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.pass_fg), 2.0))
        p.drawPolyline(QtGui.QPolygonF([to_pt(x, y) for x, y in eta_pts]))

        # Active design point
        if self._op_pr is not None and x_min <= self._op_pr <= x_max:
            ev = self._tmap.evaluate(nt_ref, self._op_pr)
            pt_ff = to_pt(self._op_pr, float(ev["flow_factor"]))
            pt_eta = to_pt(self._op_pr, float(ev["eta_t"]))
            p.setBrush(QtGui.QColor(pal.fail_fg if ev["out_of_domain"] else pal.accent_blue))
            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1))
            p.drawEllipse(pt_ff, 4.5, 4.5)
            p.setBrush(QtGui.QColor(pal.fail_fg if ev["out_of_domain"] else pal.pass_fg))
            p.drawEllipse(pt_eta, 4.5, 4.5)
            if self._op_eta is not None:
                p.setBrush(QtGui.QColor(pal.warn_fg))
                pt = to_pt(self._op_pr, self._op_eta)
                p.drawRect(QtCore.QRectF(pt.x()-3, pt.y()-3, 6, 6))

        p.setFont(QtGui.QFont("Segoe UI", 8))
        p.setPen(QtGui.QColor(pal.text_muted))
        p.drawText(6, int(plot.top()) + 8, f"{y_max:.2f}")
        p.drawText(6, int(plot.bottom()), "0.00")
        p.drawText(int(plot.left()), h - 8, f"{x_min:.2f}")
        p.drawText(int(plot.right()) - 34, h - 8, f"{x_max:.2f}")
        p.drawText(int(plot.center().x()) - 28, h - 8, "PR_t [-]")
        p.drawText(10, 29, "● Map evaluation Nt=1   ■ Cycle design   ○ Envelope")
        p.setPen(QtGui.QColor(pal.accent_blue))
        p.drawText(w - 132, 29, "— flow")
        p.setPen(QtGui.QColor(pal.pass_fg))
        p.drawText(w - 78, 29, "— eta_t")
        p.end()


class ComponentMapsWidget(QtWidgets.QWidget):
    """Interactive Component Maps Viewer + Tabular JSON Map Importer (UI-09)."""

    import_maps_requested = QtCore.Signal(object)  # MapRepository
    reset_maps_requested = QtCore.Signal()

    def __init__(
        self,
        *,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._theme_name = theme_name
        self._state: Optional[DesignState] = None
        self._has_ood = False
        self._build_ui()
        self.apply_theme(theme_name)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self._status_lbl = QtWidgets.QLabel("Maps: analytical | SHA: --", self)
        self._status_lbl.setObjectName("ComponentMapsStatusLbl")
        self._status_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        top.addWidget(self._status_lbl, stretch=1)

        self._import_btn = QtWidgets.QPushButton("Import Tabular Map JSON...", self)
        self._import_btn.setObjectName("ImportComponentMapsBtn")
        self._import_btn.clicked.connect(self._on_import_clicked)
        top.addWidget(self._import_btn)

        self._reset_btn = QtWidgets.QPushButton("Reset Analytical", self)
        self._reset_btn.setObjectName("ResetComponentMapsBtn")
        self._reset_btn.clicked.connect(self.reset_maps_requested.emit)
        top.addWidget(self._reset_btn)
        root.addLayout(top)

        self._ood_banner = QtWidgets.QLabel("", self)
        self._ood_banner.setObjectName("ComponentMapsOodBanner")
        self._ood_banner.setVisible(False)
        root.addWidget(self._ood_banner)

        split = self._splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        self._ood_banner.setWordWrap(True)
        self._ood_banner.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self._comp_canvas = CompressorMapCanvas(split)
        self._turb_canvas = TurbineMapCanvas(split)
        split.addWidget(self._comp_canvas)
        split.addWidget(self._turb_canvas)
        split.setSizes([380, 320])
        root.addWidget(split, stretch=2)

        self._meta_table = QtWidgets.QTableWidget(2, 7, self)
        self._meta_table.setObjectName("ComponentMapsMetaTable")
        self._meta_table.setHorizontalHeaderLabels(
            ["Map", "MapSource", "map_sha256", "Design Point", "Eff / Flow", "Out-of-Domain", "Grid / Mode"]
        )
        self._meta_table.verticalHeader().setVisible(False)
        self._meta_table.verticalHeader().setDefaultSectionSize(22)
        self._meta_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._meta_table.horizontalHeader().setStretchLastSection(True)
        self._meta_table.setFixedHeight(94)
        root.addWidget(self._meta_table)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._splitter.setOrientation(QtCore.Qt.Orientation.Vertical if self.width() < 650
                                      else QtCore.Qt.Orientation.Horizontal)

    def _invalid_payload(self, error):
        self._ood_banner.setText("INVALID MAP PAYLOAD — hover for details")
        self._ood_banner.setToolTip(str(error))
        self._ood_banner.show()
        self._status_lbl.clear()
        self._meta_table.clearContents()
        self._comp_canvas.set_map_data(None)
        self._turb_canvas.set_map_data(None)

    @property
    def import_button(self) -> QtWidgets.QPushButton:
        return self._import_btn

    @property
    def reset_button(self) -> QtWidgets.QPushButton:
        return self._reset_btn

    @property
    def metadata_table(self) -> QtWidgets.QTableWidget:
        return self._meta_table

    @property
    def ood_banner(self) -> QtWidgets.QLabel:
        return self._ood_banner

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._status_lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 700; font-size: 11px;")
        self._ood_banner.setStyleSheet(
            f"background-color: {pal.fail_bg}; color: {pal.fail_fg}; border: 1px solid {pal.fail_border}; "
            "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
        )
        self._comp_canvas.set_theme(theme_name)
        self._turb_canvas.set_theme(theme_name)

    def import_maps_from_file(self, path: Path) -> MapRepository:
        """Load and validate a tabular/analytical MapRepository JSON file and emit `import_maps_requested`."""
        def unique(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("Duplicate map key")
            return dict(pairs)
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
            if not raw:
                raise ValueError("Empty map")
            repo = MapRepository.from_dict(raw)
        except (ValueError, TypeError, OverflowError) as exc:
            self._invalid_payload(exc)
            raise ValueError(f"INVALID MAP PAYLOAD: {exc}") from exc
        self.update_from_state(self._state)
        self.import_maps_requested.emit(repo)
        return repo

    def _on_import_clicked(self) -> None:
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Import Tabular Component Map JSON",
            "",
            "Component Map JSON (*.json);;All Files (*)",
        )
        if not chosen:
            return
        try:
            self.import_maps_from_file(Path(chosen))
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid Component Map JSON", str(exc))

    def update_from_state(self, state: Optional[DesignState]) -> None:
        self._state = state
        if state is None:
            self._meta_table.clearContents()
            self._status_lbl.setText("No design state")
            self._ood_banner.hide()
            self._comp_canvas.set_map_data(None)
            self._turb_canvas.set_map_data(None)
            return
        try:
            cmap, tmap, has_custom = _build_active_maps(state)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self._invalid_payload(exc)
            return
        aux = state.auxiliary_context if state is not None else {}
        env = aux.get("envelope", ()) if isinstance(aux, Mapping) else ()
        ood_cases = [str(p.get("case", "?")) for p in env if isinstance(p, Mapping) and p.get("out_of_domain")]

        op_point = None
        op_pr_t = None
        op_eta_t = None
        comp_ood = False
        turb_ood = False
        if state is not None:
            delta_2 = max(1e-6, float(state["Pt2_Pa"]) / 101325.0)
            theta_2 = max(1e-6, float(state["Tt2_K"]) / 288.15)
            mdot_c = float(state["mdot_air_kg_s"]) * math.sqrt(theta_2) / delta_2
            pr_c = float(state["PR_c"])
            op_pr_t = float(state["PR_t"])
            op_eta_t = float(state["eta_t_is"])
            turb_ood = tmap.evaluate(1.0, op_pr_t)["out_of_domain"]
            op_point = (mdot_c, pr_c, False)

        solved = [r for r in env if r.get("solver_converged") is True]
        env_pts = [(r["case"], r["mdot_c"], r["PR_c"], r["compressor_ood"]) for r in solved]
        turb_pts = [(r["case"], r["PR_t"], r["flow_factor"], r["eta_t"], r["turbine_ood"]) for r in solved]
        comp_ood = any(r.get("compressor_ood") for r in env)
        turb_ood = turb_ood or any(r.get("turbine_ood") for r in env)

        self._comp_canvas.set_map_data(cmap, op_point=op_point, env_points=env_pts)
        self._turb_canvas.set_map_data(tmap, op_pr=op_pr_t, op_eta=op_eta_t, env_points=turb_pts)

        c_src = getattr(getattr(cmap, "map_source", None), "value", "analytical")
        t_src = getattr(getattr(tmap, "map_source", None), "value", "analytical")
        c_sha = getattr(cmap, "map_sha256", "--")
        t_sha = getattr(tmap, "map_sha256", "--")
        self._status_lbl.setText("Custom maps" if has_custom else "Analytical maps")
        self._status_lbl.setToolTip(f"Compressor {c_src} ({c_sha})\nTurbine {t_src} ({t_sha})\n"
                                    f"{len(solved)}/{len(env)} solved coordinates plotted")

        self._has_ood = bool(ood_cases or comp_ood or turb_ood)
        if self._has_ood:
            detail = ", ".join(ood_cases) if ood_cases else "design coordinate out of map domain"
            self._ood_banner.setText(f"OUT OF DOMAIN ALERT · {len(ood_cases)} envelope cases · hover for details")
            self._ood_banner.setToolTip(detail)
            self._ood_banner.setVisible(True)
        else:
            self._ood_banner.setVisible(False)

        c_grid = (
            f"Tabular {len(cmap.Nc)}x{len(cmap.beta)} (Nc {cmap.Nc[0]:.2f}..{cmap.Nc[-1]:.2f})"
            if isinstance(cmap, TabularCompressorMap)
            else "Analytical (GeneralCompressorMap)"
        )
        t_grid = (
            f"Tabular {len(tmap.Nt_corr)}x{len(tmap.PR_t)} (PR {tmap.PR_t[0]:.2f}..{tmap.PR_t[-1]:.2f})"
            if isinstance(tmap, TabularTurbineMap)
            else "Analytical (Off-Design Choke Model)"
        )
        meta_rows = (
            (
                "Compressor",
                c_src,
                c_sha[:16],
                f"PR={cmap.pr_des:.3f}, mdot_c={cmap.mdot_c_des:.3f} kg/s",
                f"eta_c={cmap.eta_c_des:.4f}",
                "YES" if comp_ood else "NO",
                c_grid,
            ),
            (
                "Turbine",
                t_src,
                t_sha[:16],
                f"PR_t={op_pr_t:.3f}" if op_pr_t is not None else "--",
                f"eta_t={op_eta_t:.4f}" if op_eta_t is not None else "--",
                "YES" if turb_ood else "NO",
                t_grid,
            ),
        )
        pal = get_palette(self._theme_name)
        for i, mrow in enumerate(meta_rows):
            for j, val in enumerate(mrow):
                item = QtWidgets.QTableWidgetItem(val)
                item.setToolTip(val)
                if j == 5:
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.fail_fg if val == "YES" else pal.pass_fg)))
                self._meta_table.setItem(i, j, item)
        self._meta_table.resizeColumnsToContents()
