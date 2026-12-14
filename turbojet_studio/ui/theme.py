"""Modern Light & Slate Theme Tokens and Qt Stylesheets for Turbojet Studio (v1.0.1).

Default theme is `light_modern` — a crisp, high-contrast engineering studio light palette
inspired by modern CAD/CAE workspaces (off-white surface `#f4f6f9`, pure white elevated cards
`#ffffff`, hairline slate borders `#d5dde7`, high-contrast `#0f172a` ink, precision cobalt
`#2563eb` primary accent, and accessible semantic PASS/WARNING/REJECT badges).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

THEME_LIGHT_MODERN: str = "light_modern"
THEME_DARK_SLATE: str = "dark_slate"
DEFAULT_THEME: str = THEME_LIGHT_MODERN
VALID_THEMES = (THEME_LIGHT_MODERN, THEME_DARK_SLATE)


@dataclass(frozen=True, slots=True)
class ThemePalette:
    name: str
    is_light: bool
    # Core surfaces
    bg_app: str
    bg_card: str
    bg_card_alt: str
    bg_canvas: str
    bg_canvas_inner: str
    bg_header: str
    bg_status: str
    border: str
    border_strong: str
    grid_line: str
    # Text hierarchy
    text_primary: str
    text_secondary: str
    text_muted: str
    # Brand accents
    accent_blue: str
    accent_blue_hover: str
    accent_blue_soft_bg: str
    accent_blue_soft_fg: str
    accent_teal: str
    accent_teal_hover: str
    # Semantic statuses (high contrast on bg_card)
    pass_fg: str
    pass_bg: str
    pass_border: str
    warn_fg: str
    warn_bg: str
    warn_border: str
    fail_fg: str
    fail_bg: str
    fail_border: str
    # Plot / canvas lines
    plot_temp: str
    plot_temp_label: str
    plot_press_fill: tuple[int, int, int, int]
    plot_press_border: str
    plot_press_label: str
    plot_curve: str
    plot_tol: str
    plot_pareto: str
    hud_bg: tuple[int, int, int, int]
    hud_fg: str


LIGHT_PALETTE = ThemePalette(
    name=THEME_LIGHT_MODERN,
    is_light=True,
    bg_app="#f4f6f9",
    bg_card="#ffffff",
    bg_card_alt="#f8fafc",
    bg_canvas="#f8fafc",
    bg_canvas_inner="#ffffff",
    bg_header="#edf2f7",
    bg_status="#e9eef5",
    border="#d5dde7",
    border_strong="#b8c4d4",
    grid_line="#e2e8f0",
    text_primary="#0f172a",
    text_secondary="#334155",
    text_muted="#64748b",
    accent_blue="#2563eb",
    accent_blue_hover="#1d4ed8",
    accent_blue_soft_bg="#eff6ff",
    accent_blue_soft_fg="#1d4ed8",
    accent_teal="#0d9488",
    accent_teal_hover="#0f766e",
    pass_fg="#047857",
    pass_bg="#ecfdf5",
    pass_border="#10b981",
    warn_fg="#b45309",
    warn_bg="#fffbeb",
    warn_border="#f59e0b",
    fail_fg="#b91c1c",
    fail_bg="#fef2f2",
    fail_border="#ef4444",
    plot_temp="#ea580c",
    plot_temp_label="#c2410c",
    plot_press_fill=(37, 99, 235, 145),
    plot_press_border="#2563eb",
    plot_press_label="#1d4ed8",
    plot_curve="#0284c7",
    plot_tol="#059669",
    plot_pareto="#0891b2",
    hud_bg=(255, 255, 255, 228),
    hud_fg="#0f172a",
)

DARK_PALETTE = ThemePalette(
    name=THEME_DARK_SLATE,
    is_light=False,
    bg_app="#0f172a",
    bg_card="#0b1220",
    bg_card_alt="#111c30",
    bg_canvas="#0f172a",
    bg_canvas_inner="#0b1220",
    bg_header="#1e293b",
    bg_status="#020617",
    border="#334155",
    border_strong="#475569",
    grid_line="#1e293b",
    text_primary="#f1f5f9",
    text_secondary="#cbd5e1",
    text_muted="#94a3b8",
    accent_blue="#2563eb",
    accent_blue_hover="#1d4ed8",
    accent_blue_soft_bg="#172554",
    accent_blue_soft_fg="#bfdbfe",
    accent_teal="#0f766e",
    accent_teal_hover="#115e59",
    pass_fg="#4ade80",
    pass_bg="#166534",
    pass_border="#22c55e",
    warn_fg="#fbbf24",
    warn_bg="#92400e",
    warn_border="#f59e0b",
    fail_fg="#f87171",
    fail_bg="#991b1b",
    fail_border="#ef4444",
    plot_temp="#f97316",
    plot_temp_label="#fdba74",
    plot_press_fill=(37, 99, 235, 165),
    plot_press_border="#60a5fa",
    plot_press_label="#93c5fd",
    plot_curve="#38bdf8",
    plot_tol="#22c55e",
    plot_pareto="#06b6d4",
    hud_bg=(15, 23, 42, 200),
    hud_fg="#e2e8f0",
)

_PALETTES: Dict[str, ThemePalette] = {
    THEME_LIGHT_MODERN: LIGHT_PALETTE,
    THEME_DARK_SLATE: DARK_PALETTE,
}


def get_palette(theme_name: str = DEFAULT_THEME) -> ThemePalette:
    return _PALETTES.get(theme_name, LIGHT_PALETTE)


LIGHT_MODERN_QSS = """
QMainWindow, QWidget {
    background-color: #f4f6f9;
    color: #0f172a;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}
QMenuBar {
    background-color: #ffffff;
    color: #0f172a;
    border-bottom: 1px solid #d5dde7;
    padding: 1px 4px;
}
QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #e2e8f0;
    color: #0f172a;
}
QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px 0;
}
QMenu::item {
    padding: 5px 20px;
}
QMenu::item:selected {
    background-color: #eff6ff;
    color: #1d4ed8;
}
QDockWidget {
    color: #0f172a;
    font-weight: 700;
}
QDockWidget::title {
    background-color: #edf2f7;
    color: #0f172a;
    border-bottom: 1px solid #d5dde7;
    padding: 5px 8px;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #d5dde7;
    border-radius: 6px;
    margin-top: 9px;
    padding-top: 8px;
    font-weight: 700;
    color: #1e293b;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    background-color: #f4f6f9;
    color: #1e293b;
}
QTableWidget {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    gridline-color: #e2e8f0;
    border: 1px solid #d5dde7;
    border-radius: 4px;
    color: #0f172a;
    selection-background-color: #dbeafe;
    selection-color: #0f172a;
}
QHeaderView::section {
    background-color: #edf2f7;
    color: #334155;
    padding: 4px 6px;
    border: none;
    border-right: 1px solid #d5dde7;
    border-bottom: 1px solid #cbd5e1;
    font-weight: 600;
}
QPushButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    padding: 4px 8px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:checked {
    background-color: #2563eb;
    border-color: #1d4ed8;
    color: #ffffff;
    font-weight: 700;
}
QPushButton:disabled {
    background-color: #e2e8f0;
    color: #94a3b8;
    border-color: #cbd5e1;
}
QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 2px 6px;
}
QComboBox:focus, QDoubleSpinBox:focus, QLineEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #2563eb;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    selection-background-color: #dbeafe;
    selection-color: #1e3a8a;
}
QCheckBox {
    color: #1e293b;
    spacing: 5px;
}
QTabWidget::pane {
    background-color: #ffffff;
    border: 1px solid #d5dde7;
    border-radius: 5px;
    top: -1px;
}
QTabBar::tab {
    background-color: #e9eef5;
    color: #475569;
    padding: 6px 12px;
    margin-right: 2px;
    border: 1px solid #d5dde7;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
}
QTabBar::tab:hover {
    background-color: #dfe7f2;
    color: #0f172a;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #1d4ed8;
    border-top: 2px solid #2563eb;
    font-weight: 700;
}
QSplitter::handle {
    background-color: #e2e8f0;
}
QSplitter::handle:hover {
    background-color: #93c5fd;
}
QScrollBar:vertical {
    background: #f1f5f9;
    width: 10px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #cbd5e1;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #94a3b8;
}
QScrollBar:horizontal {
    background: #f1f5f9;
    height: 10px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #cbd5e1;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #94a3b8;
}
QStatusBar {
    background-color: #e9eef5;
    color: #334155;
    border-top: 1px solid #cbd5e1;
    font-size: 11px;
}
QToolTip {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 6px;
}
"""

DARK_SLATE_QSS = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}
QGroupBox {
    border: 1px solid #334155;
    border-radius: 5px;
    margin-top: 8px;
    padding-top: 6px;
    font-weight: 700;
    color: #cbd5e1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QTableWidget {
    background-color: #0b1220;
    alternate-background-color: #111c30;
    gridline-color: #1e293b;
    border: 1px solid #334155;
    selection-background-color: #1d4ed8;
    selection-color: #f8fafc;
}
QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 4px 6px;
    border: 1px solid #334155;
    font-weight: 600;
}
QPushButton {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 4px 8px;
}
QPushButton:hover {
    background-color: #334155;
}
QPushButton:checked {
    background-color: #2563eb;
    border-color: #60a5fa;
    color: #ffffff;
    font-weight: 700;
}
QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit {
    background-color: #0b1220;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 3px;
    padding: 2px 5px;
}
QTabWidget::pane {
    border: 1px solid #334155;
}
QTabBar::tab {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 6px 12px;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}
QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 700;
}
QStatusBar {
    background-color: #020617;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
}
"""


def get_app_qss(theme_name: str = DEFAULT_THEME) -> str:
    return LIGHT_MODERN_QSS if theme_name == THEME_LIGHT_MODERN else DARK_SLATE_QSS
