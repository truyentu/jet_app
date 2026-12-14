"""Zero-Bloat QPainter MDA Convergence Plot, SAE AS755 Station 0-2-3-4-5-9 Summary & Trade-Off Plot.

Implemented with native `PySide6.QtGui.QPainter` (zero `matplotlib` import overhead -> saves
~45 MB RSS and ~1.5 s cold font-cache initialization while rendering deterministically under
both native Windows HiDPI and `QT_QPA_PLATFORM=offscreen`).

Strictly locks SAE AS755 station numbering `0 - 2 - 3 - 4 - 5 - 9` (`GATE-08-07`, `#062` trap).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.design_state import DesignState
from turbojet_studio.mdo.nsga2_optimizer import MDOCandidate, MDOResult
from turbojet_studio.solvers.fast_pipeline import MDAIterationRecord, PipelineResult
from turbojet_studio.ui.controller import SolveHistoryPoint
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette

SAE_AS755_STATIONS: Tuple[str, ...] = ("0", "2", "3", "4", "5", "9")


def extract_sae_station_rows(state: DesignState) -> Tuple[Dict[str, Any], ...]:
    """Extract canonical SAE AS755 Station 0-2-3-4-5-9 thermodynamic summary from immutable DesignState."""
    T0 = float(state["T0_K"])
    P0_kPa = float(state["P0_Pa"]) / 1000.0
    Tt2 = float(state["Tt2_K"])
    Pt2_kPa = float(state["Pt2_Pa"]) / 1000.0
    Tt3 = float(state["Tt3_K"])
    Pt3_kPa = float(state["Pt3_Pa"]) / 1000.0
    Tt4 = float(state["Tt4_K"])
    Pt4_kPa = float(state["Pt4_Pa"]) / 1000.0
    Tt5 = float(state["Tt5_K"])
    Pt5_kPa = float(state["Pt5_Pa"]) / 1000.0
    T9 = float(state["T9_K"])
    # Static/total exhaust reference at Station 9
    npr = float(state["NPR"])
    npr_crit = float(state["nozzle_npr_crit"])
    choked = bool(state["nozzle_choked_sls"])
    P9_kPa = (Pt5_kPa * float(state["tailpipe_pt_recovery"]) / max(1.0, npr_crit)) if choked else P0_kPa

    return (
        {
            "station": "0",
            "label": "Ambient / Free-Stream",
            "T_K": T0,
            "T_C": T0 - 273.15,
            "P_kPa": P0_kPa,
            "metric": f"alt={float(state['alt_m']):.0f} m | M0={float(state['M0']):.2f}",
        },
        {
            "station": "2",
            "label": "Compressor Inlet",
            "T_K": Tt2,
            "T_C": Tt2 - 273.15,
            "P_kPa": Pt2_kPa,
            "metric": f"pi_in={float(state['pi_inlet']):.3f} | RNI={float(state['rni_inlet']):.3f} | mdot={float(state['mdot_air_kg_s']):.3f} kg/s",
        },
        {
            "station": "3",
            "label": "Compressor / Diffuser Exit",
            "T_K": Tt3,
            "T_C": Tt3 - 273.15,
            "P_kPa": Pt3_kPa,
            "metric": f"PR_c={float(state['PR_c']):.3f} | eta_c={float(state['eta_c_is']):.4f} | SM={float(state['SM_0D_pct']):.1f}%",
        },
        {
            "station": "4",
            "label": "Combustor Exit / NGV Inlet",
            "T_K": Tt4,
            "T_C": Tt4 - 273.15,
            "P_kPa": Pt4_kPa,
            "metric": f"dP/P={100.0*float(state['combustor_dp_frac']):.2f}% | FAR={float(state['far_combustor']):.4f} | phi_pz={float(state['phi_pz']):.2f}",
        },
        {
            "station": "5",
            "label": "Turbine Exit (EGT)",
            "T_K": Tt5,
            "T_C": Tt5 - 273.15,
            "P_kPa": Pt5_kPa,
            "metric": f"PR_t={float(state['PR_t']):.3f} | eta_t={float(state['eta_t_is']):.4f} | N={float(state['N_des_rpm']):,.0f} rpm",
        },
        {
            "station": "9",
            "label": "Nozzle Exit Plane",
            "T_K": T9,
            "T_C": T9 - 273.15,
            "P_kPa": P9_kPa,
            "metric": f"V9={float(state['V9_m_s']):.1f} m/s | NPR={npr:.3f} ({'CHOKED' if choked else 'UN-CHOKED'}) | F={float(state['F_net_N']):.1f} N",
        },
    )


class MDAConvergenceCanvas(QtWidgets.QWidget):
    """Log-scale MDA residual convergence chart (`EQ-08-01`, tolerance <= 0.002)."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(180, 102)
        self._records: Tuple[MDAIterationRecord, ...] = ()
        self._tol: float = 0.002
        self._converged: bool = False
        self._elapsed_s: Optional[float] = None
        self._theme_name: str = DEFAULT_THEME

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_convergence_data(
        self,
        records: Sequence[MDAIterationRecord],
        *,
        tol: float = 0.002,
        converged: bool = True,
        elapsed_s: Optional[float] = None,
    ) -> None:
        self._records = tuple(records)
        self._tol = max(1e-8, float(tol))
        self._converged = bool(converged)
        self._elapsed_s = elapsed_s
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        pal = get_palette(self._theme_name)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(pal.bg_canvas_inner))

        # Frame border
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        # Title (elided to available canvas width so narrow 1366x768 splitters never clip)
        p.setPen(QtGui.QColor(pal.text_primary))
        title_font = QtGui.QFont("Segoe UI", 9, QtGui.QFont.Weight.Bold)
        p.setFont(title_font)
        status_str = ""
        if self._elapsed_s is not None:
            tag = "OK" if (w < 380 and self._converged) else ("CONVERGED" if self._converged else "UNCONVERGED")
            status_str = f" · {tag} ({len(self._records)} it, {self._elapsed_s:.3f}s)"
        raw_title = (
            f"MDA Residual (log10 r_rel){status_str}"
            if w < 420
            else f"Coupled MDA Convergence (EQ-08-01, log10 r_rel){status_str}"
        )
        p.drawText(
            8,
            18,
            p.fontMetrics().elidedText(raw_title, QtCore.Qt.TextElideMode.ElideRight, max(40, w - 16)),
        )

        ml, mr, mt, mb = 58, 18, 28, 30
        pw = max(40, w - ml - mr)
        ph = max(40, h - mt - mb)

        if not self._records:
            p.setPen(QtGui.QColor(pal.text_muted))
            p.setFont(QtGui.QFont("Segoe UI", 9))
            p.drawText(
                QtCore.QRect(ml, mt, pw, ph),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                "Run Fast MDA (<2 s) to plot iteration residuals (L1..L8).",
            )
            p.end()
            return

        vals = [
            max(1e-7, min(1e3, float(r.residual_rel))) if math.isfinite(float(r.residual_rel)) else 1e3
            for r in self._records
        ]
        log_vals = [math.log10(v) for v in vals]
        log_tol = math.log10(self._tol)
        y_min = math.floor(min(min(log_vals), log_tol) - 0.4)
        y_max = math.ceil(max(max(log_vals), log_tol) + 0.4)
        if y_max <= y_min:
            y_max = y_min + 2.0

        def map_x(idx: int) -> float:
            if len(self._records) == 1:
                return ml + 0.5 * pw
            return ml + pw * (idx / (len(self._records) - 1))

        def map_y(lv: float) -> float:
            return mt + ph * (1.0 - (lv - y_min) / (y_max - y_min))

        # Grid & Y ticks
        small_font = QtGui.QFont("Segoe UI", 8)
        p.setFont(small_font)
        for tick in range(int(y_min), int(y_max) + 1):
            yy = map_y(float(tick))
            p.setPen(QtGui.QPen(QtGui.QColor(pal.grid_line), 1))
            p.drawLine(ml, int(yy), ml + pw, int(yy))
            p.setPen(QtGui.QColor(pal.text_muted))
            p.drawText(4, int(yy) + 4, f"1e{tick:+d}")

        # Axes
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border_strong), 1))
        p.drawRect(ml, mt, pw, ph)

        # Tolerance dashed line
        y_tol = map_y(log_tol)
        pen_tol = QtGui.QPen(QtGui.QColor(pal.plot_tol), 1.5, QtCore.Qt.PenStyle.DashLine)
        p.setPen(pen_tol)
        p.drawLine(ml, int(y_tol), ml + pw, int(y_tol))
        p.setPen(QtGui.QColor(pal.pass_fg))
        p.drawText(ml + 6, max(mt + 12, int(y_tol) - 4), f"tol = {self._tol:.4f}")

        # Residual polyline
        pts = [QtCore.QPointF(map_x(i), map_y(lv)) for i, lv in enumerate(log_vals)]
        p.setPen(QtGui.QPen(QtGui.QColor(pal.plot_curve), 2.0))
        for i in range(len(pts) - 1):
            p.drawLine(pts[i], pts[i + 1])

        # Nodes & X labels
        for i, (pt, rec) in enumerate(zip(pts, self._records)):
            col = QtGui.QColor(pal.pass_fg) if rec.residual_rel <= self._tol else QtGui.QColor(pal.warn_fg)
            p.setBrush(col)
            p.setPen(QtGui.QPen(QtGui.QColor(pal.bg_canvas_inner), 1))
            p.drawEllipse(pt, 4.0, 4.0)
            p.setPen(QtGui.QColor(pal.text_muted))
            p.drawText(int(pt.x()) - 8, mt + ph + 14, f"k{rec.iteration}")

        # Final dominant variable annotation (elided & right-aligned inside plot area -> zero clipping!)
        last = self._records[-1]
        p.setPen(QtGui.QColor(pal.text_secondary))
        res_txt = f"{last.residual_rel:.2e}" if math.isfinite(float(last.residual_rel)) else "inf"
        ann_full = f"Final r={res_txt} ({last.dominant_var})"
        ann_elided = p.fontMetrics().elidedText(ann_full, QtCore.Qt.TextElideMode.ElideMiddle, max(30, pw - 10))
        p.drawText(
            QtCore.QRect(ml + 4, mt + 2, max(10, pw - 8), 16),
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
            ann_elided,
        )
        p.end()


class StationProfileCanvas(QtWidgets.QWidget):
    """SAE AS755 Station 0-2-3-4-5-9 Dual Tt [K] & Pt [kPa] thermodynamic profile chart."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(180, 102)
        self._rows: Tuple[Dict[str, Any], ...] = ()
        self._theme_name: str = DEFAULT_THEME

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_station_rows(self, rows: Sequence[Dict[str, Any]]) -> None:
        self._rows = tuple(rows)
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        pal = get_palette(self._theme_name)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        p.setPen(QtGui.QColor(pal.text_primary))
        p.setFont(QtGui.QFont("Segoe UI", 9, QtGui.QFont.Weight.Bold))
        st_title = (
            "SAE AS755 Profile (0-2-3-4-5-9): T [K] & P [kPa]"
            if w < 440
            else "SAE AS755 Gas-Path Profile (Stations 0-2-3-4-5-9): T [K] (Orange) & P [kPa] (Blue)"
        )
        p.drawText(
            8,
            18,
            p.fontMetrics().elidedText(st_title, QtCore.Qt.TextElideMode.ElideRight, max(40, w - 16)),
        )

        ml, mr, mt, mb = 52, 52, 30, 30
        pw = max(40, w - ml - mr)
        ph = max(40, h - mt - mb)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border_strong), 1))
        p.drawRect(ml, mt, pw, ph)

        if not self._rows:
            p.end()
            return

        finite_t = [float(r["T_K"]) for r in self._rows if math.isfinite(float(r["T_K"]))]
        finite_p = [float(r["P_kPa"]) for r in self._rows if math.isfinite(float(r["P_kPa"]))]
        t_max = max(1400.0, (max(finite_t) if finite_t else 1400.0) * 1.1)
        p_max = max(500.0, (max(finite_p) if finite_p else 500.0) * 1.15)
        n = len(self._rows)
        slot_w = pw / max(1, n)

        small = QtGui.QFont("Segoe UI", 8)
        p.setFont(small)

        # Draw Pressure bars (blue) and collect Temperature points (orange)
        t_pts: List[QtCore.QPointF] = []
        for idx, r in enumerate(self._rows):
            cx = ml + (idx + 0.5) * slot_w
            p_raw = float(r["P_kPa"])
            t_raw = float(r["T_K"])
            p_val = p_raw if math.isfinite(p_raw) else 0.0
            t_val = t_raw if math.isfinite(t_raw) else 0.0

            bar_h = ph * max(0.0, min(1.0, p_val / p_max))
            bar_w = max(10.0, slot_w * 0.38)
            rect = QtCore.QRectF(cx - 0.5 * bar_w, mt + ph - bar_h, bar_w, bar_h)
            p.fillRect(rect, QtGui.QColor(*pal.plot_press_fill))
            p.setPen(QtGui.QPen(QtGui.QColor(pal.plot_press_border), 1))
            p.drawRect(rect)

            ty = mt + ph * (1.0 - max(0.0, min(1.0, t_val / t_max)))
            t_pts.append(QtCore.QPointF(cx, ty))

            # Station X tick
            p.setPen(QtGui.QColor(pal.text_primary))
            p.drawText(int(cx) - 10, mt + ph + 16, f"St {r['station']}")

        # Temperature polyline
        p.setPen(QtGui.QPen(QtGui.QColor(pal.plot_temp), 2.2))
        for i in range(len(t_pts) - 1):
            p.drawLine(t_pts[i], t_pts[i + 1])

        for pt, r in zip(t_pts, self._rows):
            p.setBrush(QtGui.QColor(pal.plot_temp))
            p.setPen(QtGui.QPen(QtGui.QColor(pal.bg_canvas_inner), 1))
            p.drawEllipse(pt, 4.0, 4.0)
            p.setPen(QtGui.QColor(pal.plot_temp_label))
            p.drawText(int(pt.x()) - 18, max(mt + 12, int(pt.y()) - 7), f"{float(r['T_K']):.0f}K")

        # Left axis (T_K) & Right axis (P_kPa) ticks
        for frac in (0.0, 0.5, 1.0):
            yy = mt + ph * (1.0 - frac)
            p.setPen(QtGui.QColor(pal.plot_temp_label))
            p.drawText(4, int(yy) + 4, f"{t_max * frac:.0f}K")
            p.setPen(QtGui.QColor(pal.plot_press_label))
            p.drawText(ml + pw + 4, int(yy) + 4, f"{p_max * frac:.0f}")
        p.end()


class ParetoScatterCanvas(QtWidgets.QWidget):
    """Multi-run Trade-Off / Pareto scatter (Dry Mass [kg] vs TSFC_total [kg/(N*h)])."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(180, 102)
        self._points: Tuple[SolveHistoryPoint, ...] = ()
        self._pareto_candidates: Tuple[MDOCandidate, ...] = ()
        self._theme_name: str = DEFAULT_THEME

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def set_history(self, points: Sequence[SolveHistoryPoint]) -> None:
        self._points = tuple(points)
        self.update()

    def set_pareto_candidates(self, candidates: Sequence[MDOCandidate]) -> None:
        self._pareto_candidates = tuple(candidates)
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        pal = get_palette(self._theme_name)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        p.setPen(QtGui.QColor(pal.text_primary))
        p.setFont(QtGui.QFont("Segoe UI", 9, QtGui.QFont.Weight.Bold))
        par_title = f"Session Trade-Off / Pareto ({len(self._points)} runs): Dry Mass [kg] vs TSFC_total"
        p.drawText(
            8,
            18,
            p.fontMetrics().elidedText(par_title, QtCore.Qt.TextElideMode.ElideRight, max(40, w - 16)),
        )

        ml, mr, mt, mb = 60, 20, 28, 28
        pw = max(40, w - ml - mr)
        ph = max(40, h - mt - mb)
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border_strong), 1))
        p.drawRect(ml, mt, pw, ph)

        finite_pts = [
            pt
            for pt in self._points
            if math.isfinite(pt.dry_mass_kg) and math.isfinite(pt.tsfc_total_kg_N_h)
        ]
        finite_pareto = [
            c
            for c in self._pareto_candidates
            if c.feasible and math.isfinite(c.dry_mass_kg) and math.isfinite(c.tsfc_total_kg_N_h)
        ]
        if not finite_pts and not finite_pareto:
            p.setPen(QtGui.QColor(pal.text_muted))
            p.setFont(QtGui.QFont("Segoe UI", 8))
            p.drawText(
                QtCore.QRect(ml, mt, pw, ph),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                "Run Fast MDA or MDO (NSGA-II + SLSQP) to populate feasible Pareto trade-off scatter.",
            )
            p.end()
            return

        xs = [pt.dry_mass_kg for pt in finite_pts] + [c.dry_mass_kg for c in finite_pareto]
        ys = [pt.tsfc_total_kg_N_h for pt in finite_pts] + [c.tsfc_total_kg_N_h for c in finite_pareto]
        x_lo, x_hi = min(xs) * 0.85, max(xs) * 1.15
        y_lo, y_hi = min(ys) * 0.90, max(ys) * 1.10
        if x_hi - x_lo < 1e-3:
            x_lo, x_hi = x_lo - 1.0, x_hi + 1.0
        if y_hi - y_lo < 1e-4:
            y_lo, y_hi = max(0.05, y_lo - 0.02), y_hi + 0.02

        small = QtGui.QFont("Segoe UI", 8)
        p.setFont(small)
        p.setPen(QtGui.QColor(pal.text_muted))
        p.drawText(ml, mt + ph + 15, f"{x_lo:.1f} kg")
        p.drawText(ml + pw - 42, mt + ph + 15, f"{x_hi:.1f} kg")
        p.drawText(4, mt + 10, f"{y_hi:.3f}")
        p.drawText(4, mt + ph, f"{y_lo:.3f}")

        # Draw connected NSGA-II feasible Pareto front overlay
        if finite_pareto:
            sorted_p = sorted(finite_pareto, key=lambda c: c.dry_mass_kg)
            p_coords = [
                QtCore.QPointF(
                    ml + pw * (c.dry_mass_kg - x_lo) / (x_hi - x_lo),
                    mt + ph * (1.0 - (c.tsfc_total_kg_N_h - y_lo) / (y_hi - y_lo)),
                )
                for c in sorted_p
            ]
            if len(p_coords) >= 2:
                p.setPen(QtGui.QPen(QtGui.QColor(pal.plot_pareto), 1.6, QtCore.Qt.PenStyle.DashLine))
                for i in range(len(p_coords) - 1):
                    p.drawLine(p_coords[i], p_coords[i + 1])
            for pt_f, c in zip(p_coords, sorted_p):
                p.setBrush(QtGui.QColor(pal.plot_pareto))
                p.setPen(QtGui.QPen(QtGui.QColor(pal.bg_canvas_inner), 1.2))
                p.drawEllipse(pt_f, 4.5, 4.5)

        for idx, pt in enumerate(finite_pts):
            px = ml + pw * (pt.dry_mass_kg - x_lo) / (x_hi - x_lo)
            py = mt + ph * (1.0 - (pt.tsfc_total_kg_N_h - y_lo) / (y_hi - y_lo))
            feasible = pt.hard_block_failed == 0
            col = QtGui.QColor(pal.pass_fg) if feasible else QtGui.QColor(pal.fail_fg)
            p.setBrush(col)
            is_last = idx == len(finite_pts) - 1
            ring = QtGui.QColor("#d97706" if (is_last and pal.is_light) else ("#facc15" if is_last else pal.bg_canvas_inner))
            p.setPen(QtGui.QPen(ring, 2 if is_last else 1))
            p.drawEllipse(QtCore.QPointF(px, py), 5.5 if is_last else 4.0, 5.5 if is_last else 4.0)
            p.setPen(QtGui.QColor(pal.text_secondary))
            p.drawText(int(px) + 7, int(py) + 4, f"{pt.label} U={pt.utility_score:.2f}")
        p.end()


class ParetoPlotsWidget(QtWidgets.QWidget):
    """Combined MDA Convergence + SAE AS755 Station 0-2-3-4-5-9 + Pareto Trade-Off panel."""

    explain_pareto_requested = QtCore.Signal()
    apply_pareto_candidate_requested = QtCore.Signal(int)
    import_maps_requested = QtCore.Signal(object)
    reset_maps_requested = QtCore.Signal()

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        *,
        graph=None,
        catalog_repository=None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._catalog_repository = catalog_repository
        self._station_rows: Tuple[Dict[str, Any], ...] = ()
        self._convergence_records: Tuple[MDAIterationRecord, ...] = ()
        self._history: Tuple[SolveHistoryPoint, ...] = ()
        self._pareto_candidates: Tuple[MDOCandidate, ...] = ()
        self._theme_name: str = DEFAULT_THEME
        self._page_widgets: Dict[int, QtWidgets.QWidget] = {}
        self._solving = False
        self._maps_widget = None
        self._throughflow_widget = None
        self._networks_widget = None
        self._build_ui()
        self.apply_theme(DEFAULT_THEME)

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._mode = QtWidgets.QComboBox()
        self._mode.setObjectName("MdaPlotsModeCombo")
        self._mode.addItems([
            "Overview",
            "Mission Envelope",
            "Component Maps",
            "Quasi-3D Throughflow",
            "Air & Thermal Networks",
        ])
        self._mode.setFixedHeight(23)
        header = QtWidgets.QHBoxLayout()
        header.addWidget(self._mode)
        outer.addLayout(header)
        self._pages = QtWidgets.QStackedWidget()
        outer.addWidget(self._pages, 1)
        overview = QtWidgets.QWidget()
        self._pages.addWidget(overview)
        self._page_widgets[0] = overview
        self._envelope_table = None
        self._envelope_state = None
        self._mode.currentIndexChanged.connect(self._change_page)
        root = QtWidgets.QVBoxLayout(overview)
        root.setContentsMargins(6, 2, 6, 2)
        root.setSpacing(5)

        # Top row: MDA convergence chart + Station 0-2-3-4-5-9 profile chart
        top_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        self._conv_canvas = MDAConvergenceCanvas(self)
        self._station_canvas = StationProfileCanvas(self)
        top_split.addWidget(self._conv_canvas)
        top_split.addWidget(self._station_canvas)
        top_split.setSizes([360, 420])
        root.addWidget(top_split, stretch=2)

        # Middle: SAE AS755 Station 0-2-3-4-5-9 Summary Table (all 6 rows visible with zero vertical scrollbar)
        self._st_lbl = QtWidgets.QLabel("SAE AS755 Thermodynamic Station Summary (0 - 2 - 3 - 4 - 5 - 9 Locked)")
        self._st_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._st_lbl.setToolTip(self._st_lbl.text())
        header.addWidget(self._st_lbl, 1)

        self._station_table = QtWidgets.QTableWidget(len(SAE_AS755_STATIONS), 6, self)
        self._station_table.setHorizontalHeaderLabels(
            ["St", "Location", "T [K]", "T [°C]", "P [kPa]", "Key Aero / Thermo Telemetry"]
        )
        self._station_table.verticalHeader().setVisible(False)
        self._station_table.verticalHeader().setDefaultSectionSize(21)
        self._station_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._station_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._station_table.setAlternatingRowColors(True)
        self._station_table.horizontalHeader().setStretchLastSection(True)
        self._station_table.setColumnWidth(0, 36)
        self._station_table.setColumnWidth(1, 134)
        self._station_table.setColumnWidth(2, 56)
        self._station_table.setColumnWidth(3, 52)
        self._station_table.setColumnWidth(4, 60)
        self._station_table.setFixedHeight(162)
        root.addWidget(self._station_table)

        # Bottom: Compact Pareto Trade-Off Header + 1-Click MDO Narrator CTA + Scatter Canvas
        pareto_hdr = QtWidgets.QHBoxLayout()
        pareto_hdr.setContentsMargins(0, 2, 0, 0)
        pareto_hdr.setSpacing(6)
        self._pareto_hdr_lbl = QtWidgets.QLabel("MDO / Session Pareto Trade-Off (Dry Mass vs TSFC)", self)
        self._pareto_hdr_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        pareto_hdr.addWidget(self._pareto_hdr_lbl, stretch=1)

        self._pareto_cand_combo = QtWidgets.QComboBox(self)
        self._pareto_cand_combo.setObjectName("ParetoCandidateCombo")
        self._pareto_cand_combo.setVisible(False)
        self._pareto_cand_combo.setMaximumWidth(210)
        pareto_hdr.addWidget(self._pareto_cand_combo)

        self._apply_pareto_btn = QtWidgets.QPushButton("Apply Pareto", self)
        self._apply_pareto_btn.setObjectName("ApplyParetoCandidateBtn")
        self._apply_pareto_btn.setVisible(False)
        self._apply_pareto_btn.setToolTip("Apply the selected strictly feasible NSGA-II Pareto candidate to DesignState.")
        self._apply_pareto_btn.clicked.connect(self._on_apply_pareto_clicked)
        pareto_hdr.addWidget(self._apply_pareto_btn)

        self._narrate_btn = QtWidgets.QPushButton("AI Explain Pareto", self)
        self._narrate_btn.setObjectName("ParetoNarrateBtn")
        self._narrate_btn.setToolTip(
            "Analyze feasible NSGA-II Pareto frontier (Min TSFC, Min Mass, Balanced Knee, Max Margin) "
            "and package alternative anchors as 1-click HITL Diff Cards."
        )
        self._narrate_btn.clicked.connect(self.explain_pareto_requested.emit)
        pareto_hdr.addWidget(self._narrate_btn)
        root.addLayout(pareto_hdr)

        self._pareto_canvas = ParetoScatterCanvas(self)
        root.addWidget(self._pareto_canvas, stretch=1)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._st_lbl.setStyleSheet(f"font-weight: 700; color: {pal.text_primary};")
        self._pareto_hdr_lbl.setStyleSheet(f"font-weight: 700; font-size: 11px; color: {pal.text_primary};")
        self._narrate_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.accent_blue}; border-radius: 4px; padding: 2px 8px; font-weight: 700; font-size: 10.5px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_blue}; color: #ffffff; }}"
        )
        self._conv_canvas.set_theme(theme_name)
        self._station_canvas.set_theme(theme_name)
        self._pareto_canvas.set_theme(theme_name)
        for lazy_w in (self._maps_widget, self._throughflow_widget, self._networks_widget):
            if lazy_w is not None:
                lazy_w.apply_theme(theme_name)

    def _on_apply_pareto_clicked(self) -> None:
        cid = self._pareto_cand_combo.currentData()
        if cid is not None:
            self.apply_pareto_candidate_requested.emit(int(cid))

    @property
    def pareto_candidate_combo(self) -> QtWidgets.QComboBox:
        return self._pareto_cand_combo

    @property
    def apply_pareto_button(self) -> QtWidgets.QPushButton:
        return self._apply_pareto_btn

    @property
    def mode_combo(self) -> QtWidgets.QComboBox:
        return self._mode

    @property
    def component_maps_widget(self):
        return self._maps_widget

    @property
    def throughflow_widget(self):
        return self._throughflow_widget

    @property
    def air_thermal_widget(self):
        return self._networks_widget

    def show_mode(self, mode: Any) -> None:
        """Switch MDA & Stations view by index or short name ('overview','envelope','maps','throughflow','networks')."""
        if isinstance(mode, int):
            self._mode.setCurrentIndex(mode)
            return
        mapping = {
            "overview": 0,
            "envelope": 1,
            "maps": 2,
            "throughflow": 3,
            "networks": 4,
        }
        idx = mapping.get(str(mode).lower(), 0)
        self._mode.setCurrentIndex(idx)

    @property
    def explain_pareto_button(self) -> QtWidgets.QPushButton:
        return self._narrate_btn

    @property
    def station_ids(self) -> Tuple[str, ...]:
        return tuple(str(r["station"]) for r in self._station_rows)

    @property
    def station_rows(self) -> Tuple[Dict[str, Any], ...]:
        return self._station_rows

    @property
    def station_table_row_count(self) -> int:
        return self._station_table.rowCount()

    @property
    def convergence_records(self) -> Tuple[MDAIterationRecord, ...]:
        return self._convergence_records

    @property
    def history_points(self) -> Tuple[SolveHistoryPoint, ...]:
        return self._history

    def show_envelope(self, enabled=True):
        self._mode.setCurrentIndex(1 if enabled else 0)

    def _ensure_page(self, index: int) -> QtWidgets.QWidget:
        if index in self._page_widgets:
            return self._page_widgets[index]
        if index == 1:
            self._envelope_table = QtWidgets.QTableWidget(0, 9)
            self._envelope_table.setHorizontalHeaderLabels([
                "point_id", "alt_m", "Mach", "F_net_N", "required_thrust_N", "thrust_met",
                "SM_0D_pct", "converged", "out_of_domain"])
            self._envelope_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
            self._envelope_table.setAlternatingRowColors(True)
            widget = self._envelope_table
        elif index == 2:
            from .component_maps_panel import ComponentMapsWidget
            self._maps_widget = ComponentMapsWidget(theme_name=self._theme_name, parent=self._pages)
            self._maps_widget.setEnabled(not self._solving)
            self._maps_widget.import_maps_requested.connect(self.import_maps_requested.emit)
            self._maps_widget.reset_maps_requested.connect(self.reset_maps_requested.emit)
            widget = self._maps_widget
        elif index == 3:
            from .physics_networks_panel import ThroughflowPanelWidget
            self._throughflow_widget = ThroughflowPanelWidget(
                graph=self._graph, theme_name=self._theme_name, parent=self._pages
            )
            widget = self._throughflow_widget
        elif index == 4:
            from .physics_networks_panel import AirThermalNetworkWidget
            from ..catalogs import DEFAULT_CATALOG
            self._networks_widget = AirThermalNetworkWidget(
                catalog_repository=self._catalog_repository or DEFAULT_CATALOG,
                theme_name=self._theme_name,
                parent=self._pages,
            )
            widget = self._networks_widget
        else:
            return self._page_widgets[0]
        self._pages.addWidget(widget)
        self._page_widgets[index] = widget
        return widget

    def _change_page(self, index):
        self._st_lbl.setVisible(index == 0)
        widget = self._ensure_page(index)
        self._pages.setCurrentWidget(widget)
        self._refresh_active_subpage(index)

    def _refresh_active_subpage(self, index: int) -> None:
        if self._envelope_state is None:
            return
        if index == 1 and self._envelope_table is not None:
            self._refresh_envelope()
        elif index == 2 and self._maps_widget is not None:
            self._maps_widget.update_from_state(self._envelope_state)
        elif index == 3 and self._throughflow_widget is not None:
            self._throughflow_widget.update_from_state(self._envelope_state)
        elif index == 4 and self._networks_widget is not None:
            self._networks_widget.update_from_state(self._envelope_state)

    def _refresh_envelope(self):
        if self._envelope_state is None:
            return
        aux = self._envelope_state.auxiliary_context
        points = aux.get("mission_points_results", {})
        rows = list(points.items())
        rows.extend((p.get("case"), p) for p in aux.get("envelope", ()) if p.get("point_id") not in points)
        table = self._envelope_table
        table.setRowCount(len(rows))
        for i, (name, p) in enumerate(rows):
            values = (name, p.get("altitude_m"), p.get("mach"), p.get("net_thrust_N"),
                      p.get("required_thrust_N"), p.get("thrust_met"), p.get("SM_0D_pct"),
                      p.get("converged"), p.get("out_of_domain"))
            for j, value in enumerate(values):
                text = f"{value:.6g}" if isinstance(value, float) else str(value)
                item = QtWidgets.QTableWidgetItem("—" if value is None else text)
                item.setToolTip(p.get("error") or str(value))
                table.setItem(i, j, item)
        table.resizeColumnsToContents()

    def update_from_state(self, state: DesignState) -> None:
        self._envelope_state = state
        cur_idx = self._mode.currentIndex()
        if cur_idx > 0:
            self._refresh_active_subpage(cur_idx)
        rows = extract_sae_station_rows(state)
        self._station_rows = rows
        self._station_canvas.set_station_rows(rows)
        for idx, r in enumerate(rows):
            self._station_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(str(r["station"])))
            self._station_table.setItem(idx, 1, QtWidgets.QTableWidgetItem(str(r["label"])))
            self._station_table.setItem(idx, 2, QtWidgets.QTableWidgetItem(f"{float(r['T_K']):.2f}"))
            self._station_table.setItem(idx, 3, QtWidgets.QTableWidgetItem(f"{float(r['T_C']):.1f}"))
            self._station_table.setItem(idx, 4, QtWidgets.QTableWidgetItem(f"{float(r['P_kPa']):.2f}"))
            self._station_table.setItem(idx, 5, QtWidgets.QTableWidgetItem(str(r["metric"])))

    def set_solving(self, solving):
        self._solving = solving
        self._apply_pareto_btn.setEnabled(not solving)
        if self._maps_widget is not None:
            self._maps_widget.setEnabled(not solving)

    def clear_pareto(self):
        self._pareto_candidates = ()
        self._pareto_cand_combo.clear()
        self._pareto_cand_combo.setVisible(False)
        self._apply_pareto_btn.setVisible(False)
        self._pareto_canvas.set_pareto_candidates(())
        self._narrate_btn.setText("AI Explain Pareto")

    def clear_convergence(self) -> None:
        self.clear_pareto()
        self.update_history(())
        self._convergence_records = ()
        self._conv_canvas.set_convergence_data((), tol=0.002, converged=False, elapsed_s=None)
        self._narrate_btn.setText("AI Explain Pareto")

    def update_from_pipeline_result(self, result: PipelineResult) -> None:
        self._convergence_records = result.iterations
        tol = float(result.final_state["coupled_mda_tol_max"])
        self._conv_canvas.set_convergence_data(
            result.iterations,
            tol=tol,
            converged=result.converged,
            elapsed_s=result.elapsed_s,
        )
        self.update_from_state(result.final_state)

    def update_history(self, points: Sequence[SolveHistoryPoint]) -> None:
        self._history = tuple(points)
        self._pareto_canvas.set_history(self._history)

    def update_from_mdo_result(self, mdo_result: MDOResult) -> None:
        """Render strictly feasible NSGA-II Pareto frontier & winning state convergence."""
        self._pareto_candidates = tuple(mdo_result.pareto_front)
        self._pareto_canvas.set_pareto_candidates(mdo_result.pareto_front)
        self._pareto_cand_combo.clear()
        for c in self._pareto_candidates:
            self._pareto_cand_combo.addItem(
                f"#{c.candidate_id} | U={c.utility_score:.3f} | m={c.dry_mass_kg:.2f}kg | TSFC={c.tsfc_total_kg_N_h:.4f}",
                c.candidate_id,
            )
        has_pts = len(self._pareto_candidates) > 0
        self._pareto_cand_combo.setVisible(has_pts)
        self._apply_pareto_btn.setVisible(has_pts)
        n_pts = len(mdo_result.pareto_front)
        self._narrate_btn.setText(f"AI Explain Pareto ({n_pts} pts)" if n_pts else "AI Explain Pareto")
        self.update_from_pipeline_result(mdo_result.best_pipeline_result)
