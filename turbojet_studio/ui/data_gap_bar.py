"""Persistent Immutable 20 `DATA_GAP_P0` Badge Bar (GATE-08-02 Mandatory Uncertainty Disclosure).

Displays all 20 unique `DATA_GAP_P0` gaps from `MasterGraph.unique_data_gaps_p0` (17 inherited
from Pass 01-07 + 3 Pass 08 software/AI/remote-3D gaps) permanently visible without any dismiss
or hide control. Clicking any badge opens a read-only engineering disclosure dialog detailing
the gap, affected parameters, and mandatory software fallback policy.
"""

from __future__ import annotations

import html
from typing import Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.master_graph_loader import DataGapSpec, MasterGraph
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


class DataGapDetailDialog(QtWidgets.QDialog):
    """Read-only modal disclosing full details of a single `DATA_GAP_P0` item."""

    def __init__(self, gap: DataGapSpec, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"DATA_GAP_P0 Disclosure — {gap.gap_id}")
        self.setMinimumWidth(560)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QtWidgets.QLabel(
            f"<b>{html.escape(gap.gap_id)}</b>  "
            f"<span style='color:#b45309;'>[{html.escape(gap.defined_in)}]</span>"
        )
        hdr.setTextFormat(QtCore.Qt.TextFormat.RichText)
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignTop)

        desc_lbl = QtWidgets.QLabel(gap.description)
        desc_lbl.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        desc_lbl.setWordWrap(True)
        desc_lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("<b>Evidence Gap:</b>", desc_lbl)

        params_txt = ", ".join(gap.affected_parameters) if gap.affected_parameters else "(system-wide)"
        params_lbl = QtWidgets.QLabel(params_txt)
        params_lbl.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        params_lbl.setWordWrap(True)
        params_lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("<b>Affected Params:</b>", params_lbl)

        policy_lbl = QtWidgets.QLabel(gap.fallback_policy)
        policy_lbl.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        policy_lbl.setWordWrap(True)
        policy_lbl.setStyleSheet("color: #92400e; font-weight: 600;")
        policy_lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("<b>Mandatory Policy:</b>", policy_lbl)

        layout.addLayout(form)

        note = QtWidgets.QLabel(
            "GATE-08-02 / GATE-08-07 invariant: DATA_GAP_P0 disclosures cannot be dismissed or "
            "filled by LLM fabrication; physical rig / Build Plate #0 / live 3D solver evidence is required."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #475569; font-size: 11px; padding-top: 6px;")
        layout.addWidget(note)

        btn_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        btn_box.rejected.connect(self.reject)
        btn_box.accepted.connect(self.accept)
        layout.addWidget(btn_box)


class DataGapBarWidget(QtWidgets.QFrame):
    """Immutable bottom strip rendering all 20 `DATA_GAP_P0` badges from `MasterGraph`."""

    gap_selected = QtCore.Signal(str)  # emits gap_id when clicked

    def __init__(self, graph: MasterGraph, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("DataGapP0Bar")
        self._graph = graph
        self._gaps: Tuple[DataGapSpec, ...] = graph.unique_data_gaps_p0
        self._gaps_by_id: Dict[str, DataGapSpec] = {g.gap_id: g for g in self._gaps}
        self._buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._dismiss_allowed = False
        self._theme_name = DEFAULT_THEME

        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(70)

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(8, 3, 8, 3)
        outer.setSpacing(2)

        # Header strip (explicit lock badge — zero close/dismiss action)
        header_row = QtWidgets.QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(8)

        self._title_lbl = QtWidgets.QLabel(
            f"DATA_GAP_P0 LOCKED ({len(self._gaps)}/20 — GATE-08-02)"
        )
        self._title_lbl.setToolTip(f"DATA_GAP_P0 LOCKED DISCLOSURE ({len(self._gaps)}/20 ACTIVE — GATE-08-02)")
        header_row.addWidget(self._title_lbl)

        self._hint_lbl = QtWidgets.QLabel(
            "Immutable uncertainty bar (click badge to inspect fallback policy; orange = Pass 08, amber = Pass 01-07)"
        )
        self._hint_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._hint_lbl.setToolTip(self._hint_lbl.text())
        header_row.addWidget(self._hint_lbl, stretch=1)
        outer.addLayout(header_row)

        # Horizontal scrollable badge strip containing all 20 badges
        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFixedHeight(36)
        scroll.setStyleSheet("background: transparent;")

        strip = QtWidgets.QWidget(scroll)
        strip.setStyleSheet("background: transparent;")
        strip_layout = QtWidgets.QHBoxLayout(strip)
        strip_layout.setContentsMargins(0, 0, 0, 0)
        strip_layout.setSpacing(6)

        for gap in self._gaps:
            short_name = gap.gap_id.replace("GAP-P0-", "")
            btn = QtWidgets.QPushButton(short_name, strip)
            is_p08 = gap.defined_in.startswith("08_")
            btn.setProperty("gapRole", "p0_pass08" if is_p08 else "p0_inherited")
            btn.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.PointingHandCursor))
            btn.setToolTip(
                f"{gap.gap_id} [{gap.defined_in}]\n\n"
                f"{gap.description}\n\n"
                f"Fallback: {gap.fallback_policy}"
            )
            btn.clicked.connect(lambda _checked=False, gid=gap.gap_id: self._on_badge_clicked(gid))
            strip_layout.addWidget(btn)
            self._buttons[gap.gap_id] = btn

        strip_layout.addStretch(1)
        scroll.setWidget(strip)
        self._scroll = scroll
        outer.addWidget(scroll)
        self.apply_theme(DEFAULT_THEME)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        if pal.is_light:
            self.setStyleSheet(
                """
                #DataGapP0Bar {
                    background-color: #fffbeb;
                    border-top: 2px solid #f59e0b;
                }
                QPushButton[gapRole="p0_pass08"] {
                    background-color: #ffedd5;
                    color: #9a3412;
                    border: 1px solid #f97316;
                    border-radius: 10px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton[gapRole="p0_pass08"]:hover {
                    background-color: #fed7aa;
                }
                QPushButton[gapRole="p0_inherited"] {
                    background-color: #fef3c7;
                    color: #92400e;
                    border: 1px solid #d97706;
                    border-radius: 10px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 600;
                }
                QPushButton[gapRole="p0_inherited"]:hover {
                    background-color: #fde68a;
                }
                """
            )
            self._title_lbl.setStyleSheet("color: #b45309; font-weight: 700; font-size: 11px; background: transparent;")
            self._hint_lbl.setStyleSheet("color: #78716c; font-size: 10px; background: transparent;")
        else:
            self.setStyleSheet(
                """
                #DataGapP0Bar {
                    background-color: #1c1917;
                    border-top: 2px solid #d97706;
                }
                QPushButton[gapRole="p0_pass08"] {
                    background-color: #7c2d12;
                    color: #ffedd5;
                    border: 1px solid #f97316;
                    border-radius: 10px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 600;
                }
                QPushButton[gapRole="p0_pass08"]:hover {
                    background-color: #9a3412;
                }
                QPushButton[gapRole="p0_inherited"] {
                    background-color: #451a03;
                    color: #fef3c7;
                    border: 1px solid #d97706;
                    border-radius: 10px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 500;
                }
                QPushButton[gapRole="p0_inherited"]:hover {
                    background-color: #78350f;
                }
                """
            )
            self._title_lbl.setStyleSheet("color: #fbbf24; font-weight: 700; font-size: 11px; background: transparent;")
            self._hint_lbl.setStyleSheet("color: #a8a29e; font-size: 10px; background: transparent;")

    @property
    def badge_count(self) -> int:
        return len(self._buttons)

    @property
    def gap_ids(self) -> Tuple[str, ...]:
        return tuple(g.gap_id for g in self._gaps)

    @property
    def dismiss_allowed(self) -> bool:
        return self._dismiss_allowed

    def badge_button(self, gap_id: str) -> QtWidgets.QPushButton:
        return self._buttons[gap_id]

    def gap_spec(self, gap_id: str) -> DataGapSpec:
        return self._gaps_by_id[gap_id]

    def _on_badge_clicked(self, gap_id: str) -> None:
        self.gap_selected.emit(gap_id)
        dlg = self.create_detail_dialog(gap_id)
        dlg.exec()

    def create_detail_dialog(self, gap_id: str) -> DataGapDetailDialog:
        """Factory for read-only detail dialog (separately testable without modal blocking)."""
        return DataGapDetailDialog(self._gaps_by_id[gap_id], parent=self)
