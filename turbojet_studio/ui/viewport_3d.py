"""Embedded 3D Geometry Viewer for the 8 Read-Only JE-180 STL Solids & Section Cuts.

Implements automatic 3-tier backend selection & fallback (GATE-08-02 & Section 1.2 Axis 1):
  1. `pyvista_vtk_embedded_qt`: Embedded `pyvistaqt.QtInteractor` (lazy-imported ONLY when
     selected so VTK's ~200 MB DLL footprint is avoided whenever RAM > 65%).
  2. `qt3d_lightweight_fallback`: Lightweight `PySide6.Qt3D` (`QMesh` + `QOrbitCameraController`,
     ~13 MB overhead) paired with synchronized software section preview.
  3. `offscreen_multiview_png`: Deterministic zero-GL pure-NumPy + `QPainter`/`QImage` interactive
     multi-view renderer (Isometric 3D + Meridional XZ Section + Front XY Axial) with lazy mesh
     decimation and direct PNG export.

Strictly read-only: reads binary STL files from `cad/mesh/` in memory and NEVER writes to `cad/`.
"""

from __future__ import annotations

import json
import math
import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.design_state import DesignState
from ..geometry import LegacySTLProvider, is_blank, parametric_provider
from ..geometry.geometry_validation import overhang_mask
from turbojet_studio.core.master_graph_loader import default_repo_root
from turbojet_studio.ui.env_probe import (
    BACKEND_OFFSCREEN_PNG,
    BACKEND_PYVISTA_VTK,
    BACKEND_QT3D_LIGHTWEIGHT,
    DEFAULT_RAM_LIMIT_PCT,
    GUIEnvironmentReport,
    ViewportBackendDecision,
    select_viewport_backend,
)
from turbojet_studio.ui.theme import DEFAULT_THEME, THEME_LIGHT_MODERN, get_palette

# Exact 8 watertight 2-manifold STL blocks built by read-only `cad/engine_assembly.py`
ENGINE_STL_SPECS: Tuple[Tuple[str, str, str, bool], ...] = (
    ("impeller_mixed_flow", "Impeller (Mixed-Flow, Ti-6Al-4V)", "#2563eb", False),
    ("turbine_rotor_blisk", "Turbine Rotor Blisk (IN713C)", "#dc2626", False),
    ("shaft_hollow_drum", "Hollow Drum Shaft (4340/IN718)", "#94a3b8", False),
    ("pmg_nose_rotor", "PMG Nose Rotor & Spinner", "#0ea5e9", False),
    ("bearings_7004_pair", "ISO 7004C Hybrid Bearings", "#10b981", False),
    ("static_monolith_1_front_diffuser", "M1: Intake Shroud + Diffuser (LPBF)", "#d97706", True),
    ("static_monolith_2_combustor_ngv", "M2: Casing + Combustor + NGV (LPBF)", "#f97316", True),
    ("static_monolith_3_exhaust_nozzle", "M3: Shroud + Nozzle + Tailcone (LPBF)", "#64748b", True),
)

SECTION_MODES: Tuple[Tuple[str, str], ...] = (
    ("quarter_cutaway", "Quarter Cutaway (90° Static)"),
    ("meridional_xz", "Meridional Half-Section (XZ)"),
    ("axial_z_slice", "Axial Z-Slice Plane"),
    ("full_3d", "Full 3D Solid Assembly"),
)

# Axial Z explode offsets (mm) along engine axis (+Z inlet->nozzle), matched 1:1 with WebGL2 Explainer
EXPLODE_Z_OFFSET_MM: Mapping[str, float] = {
    "pmg_nose_rotor": -160.0,
    "static_monolith_1_front_diffuser": -105.0,
    "impeller_mixed_flow": -55.0,
    "bearings_7004_pair": 0.0,
    "shaft_hollow_drum": 0.0,
    "static_monolith_2_combustor_ngv": 55.0,
    "turbine_rotor_blisk": 165.0,
    "static_monolith_3_exhaust_nozzle": 225.0,
}

_STL_RECORD_DTYPE = np.dtype(
    [("normal", "<f4", (3,)), ("verts", "<f4", (3, 3)), ("attr", "<u2")],
    align=False,
)
assert _STL_RECORD_DTYPE.itemsize == 50


@dataclass(frozen=True, slots=True)
class STLPartMesh:
    """In-memory read-only triangle soup and DfAM overhang telemetry for one STL solid."""

    part_id: str
    display_name: str
    color_hex: str
    is_static_monolith: bool
    stl_path: Optional[Path]
    triangles: np.ndarray        # float32 shape (N, 3, 3), units: mm
    normals: np.ndarray          # float32 shape (N, 3), unit normals
    centroids: np.ndarray        # float32 shape (N, 3), units: mm
    overhang_mask: np.ndarray    # bool shape (N,), True where LPBF +Z angle < 44.5 deg
    overhang_lt45_pct: float
    z_min_mm: float
    z_max_mm: float
    explode_scale: float = 1.0

    @property
    def triangle_count(self) -> int:
        return int(self.triangles.shape[0])


def load_binary_stl_numpy(path: Path) -> np.ndarray:
    """Fast vectorized binary STL reader returning float32 array of shape (N, 3, 3) in mm."""
    raw = path.read_bytes()
    if len(raw) < 84:
        raise ValueError(f"STL file too small ({len(raw)} bytes): {path}")
    n_tris = struct.unpack_from("<I", raw, 80)[0]
    expected_len = 84 + n_tris * 50
    if len(raw) >= expected_len and n_tris > 0:
        records = np.frombuffer(raw, dtype=_STL_RECORD_DTYPE, count=n_tris, offset=84)
        return np.array(records["verts"], dtype=np.float32, copy=True)

    # Fallback ASCII STL parser
    verts: List[List[float]] = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            if len(parts) == 4:
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
    if not verts or len(verts) % 3 != 0:
        raise ValueError(f"Unable to parse STL geometry: {path}")
    return np.asarray(verts, dtype=np.float32).reshape(-1, 3, 3)


_STL_PARTS_CACHE: Dict[Path, Dict[str, STLPartMesh]] = {}


def load_engine_stl_parts(repo_root: Optional[Path] = None, *, use_cache: bool = True) -> Dict[str, STLPartMesh]:
    """Load all 8 read-only JE-180 binary STL blocks and compute exact DfAM +Z overhang masks."""
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    if use_cache and root in _STL_PARTS_CACHE:
        return dict(_STL_PARTS_CACHE[root])
    mesh_dir = root / "cad" / "mesh"
    parts: Dict[str, STLPartMesh] = {}

    for part_id, disp_name, color_hex, is_static in ENGINE_STL_SPECS:
        stl_path = mesh_dir / f"{part_id}.stl"
        if not stl_path.is_file():
            continue
        tris = load_binary_stl_numpy(stl_path)
        v0 = tris[:, 0, :]
        v1 = tris[:, 1, :]
        v2 = tris[:, 2, :]
        cross = np.cross(v1 - v0, v2 - v0).astype(np.float64)
        mag = np.linalg.norm(cross, axis=1)
        safe_mag = np.maximum(mag, 1e-12)
        normals = (cross / safe_mag[:, None]).astype(np.float32)
        centroids = ((v0 + v1 + v2) / 3.0).astype(np.float32)

        areas = 0.5 * mag
        z_min = float(tris[:, :, 2].min())
        z_max = float(tris[:, :, 2].max())

        # Exact DfAM overhang formula matching read-only `dfam/dfam_audit.py` (#080 p.4: >= 45 deg)
        nz_u = normals[:, 2].astype(np.float64)
        elev_deg = np.degrees(np.arccos(np.clip(np.abs(nz_u), 0.0, 1.0)))
        overhang_mask = (nz_u < -0.05) & (centroids[:, 2] > (z_min + 2.0)) & (elev_deg < 44.5)
        tot_area = float(areas.sum())
        ov_area = float(areas[overhang_mask].sum()) if np.any(overhang_mask) else 0.0
        ov_pct = (100.0 * ov_area / max(1e-6, tot_area))

        parts[part_id] = STLPartMesh(
            part_id=part_id,
            display_name=disp_name,
            color_hex=color_hex,
            is_static_monolith=is_static,
            stl_path=stl_path,
            triangles=tris,
            normals=normals,
            centroids=centroids,
            overhang_mask=overhang_mask,
            overhang_lt45_pct=round(ov_pct, 2),
            z_min_mm=z_min,
            z_max_mm=z_max,
        )
    if use_cache and parts:
        _STL_PARTS_CACHE[root] = dict(parts)
    return parts


def _section_triangle_mask(
    part: STLPartMesh,
    section_mode: str,
    z_slice_mm: float,
) -> np.ndarray:
    """Compute boolean retention mask for cutaway / meridional / axial section clipping."""
    cx = part.centroids[:, 0]
    cy = part.centroids[:, 1]
    cz = part.centroids[:, 2]
    if section_mode == "quarter_cutaway":
        if part.is_static_monolith:
            return ~((cx > 0.0) & (cy > 0.0))
        return np.ones(part.triangle_count, dtype=bool)
    if section_mode == "meridional_xz":
        return cy <= 0.5
    if section_mode == "axial_z_slice":
        return cz <= float(z_slice_mm)
    return np.ones(part.triangle_count, dtype=bool)


def _draw_hud_overlay(
    p: QtGui.QPainter,
    w: int,
    h: int,
    hud_lines: Sequence[str],
    *,
    theme_name: str = DEFAULT_THEME,
) -> None:
    """Draw lightweight bottom-left HUD telemetry strip on an active QPainter."""
    if not hud_lines or w < 40 or h < 30:
        return
    pal = get_palette(theme_name)
    p.save()
    p.setFont(QtGui.QFont("Segoe UI", 8))
    y_pos = h - 8 - 14 * (len(hud_lines) - 1)
    box_rect = QtCore.QRect(8, y_pos - 12, min(w - 16, 460), 14 * len(hud_lines) + 8)
    p.fillRect(box_rect, QtGui.QColor(*pal.hud_bg))
    p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
    p.drawRect(box_rect)
    p.setPen(QtGui.QColor(pal.hud_fg))
    for line in hud_lines:
        p.drawText(14, y_pos, line)
        y_pos += 14
    p.restore()


def render_software_multiview_image(
    parts: Mapping[str, STLPartMesh],
    visible_parts: Mapping[str, bool],
    *,
    width: int = 920,
    height: int = 520,
    section_mode: str = "quarter_cutaway",
    z_slice_mm: float = 390.0,
    highlight_overhang: bool = False,
    explode_factor: float = 0.0,
    yaw_rad: float = 0.68,
    pitch_rad: float = 0.34,
    zoom: float = 1.0,
    decimation_stride: int = 1,
    hud_lines: Sequence[str] = (),
    compact_section_only: bool = False,
    theme_name: str = DEFAULT_THEME,
) -> QtGui.QImage:
    """Pure NumPy + QtGui software 3D & section renderer producing crisp multi-view QImage/PNG."""
    exp_f = max(0.0, min(1.0, float(explode_factor)))
    pal = get_palette(theme_name)
    w = max(120, int(width))
    h = max(100, int(height))
    img = QtGui.QImage(w, h, QtGui.QImage.Format.Format_ARGB32)
    img.fill(QtGui.QColor(pal.bg_canvas))

    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

    if not parts:
        p.setPen(QtGui.QColor(pal.fail_fg))
        p.drawText(QtCore.QRect(0, 0, w, h), QtCore.Qt.AlignmentFlag.AlignCenter, hud_lines[0] if hud_lines and "ERROR" in hud_lines[0] else "No STL solids found under cad/mesh/")
        p.end()
        return img

    z_min_all = min(pt.z_min_mm for pt in parts.values())
    z_max_all = max(pt.z_max_mm for pt in parts.values())
    z_center = 0.5 * (z_min_all + z_max_all)

    def _draw_projected_pane(
        rect: QtCore.QRect,
        title: str,
        rot_mat: np.ndarray,
        pane_scale: float,
        max_tris_budget: int,
        force_mode: Optional[str] = None,
    ) -> None:
        p.save()
        p.setClipRect(rect)
        p.fillRect(rect, QtGui.QColor(pal.bg_canvas_inner))
        p.setPen(QtGui.QPen(QtGui.QColor(pal.border), 1))
        p.drawRect(rect.adjusted(0, 0, -1, -1))

        active_mode = force_mode or section_mode
        all_depth: List[np.ndarray] = []
        all_xy: List[np.ndarray] = []
        all_rgb: List[np.ndarray] = []

        # Budget triangles proportionally to pane pixel area to keep cold rendering fast
        active_list = [pt for pid, pt in parts.items() if visible_parts.get(pid, True)]
        tot_tris = sum(pt.triangle_count for pt in active_list)
        area_budget = max(900, (rect.width() * rect.height()) // 24)
        eff_budget = min(max(1, max_tris_budget), area_budget)
        base_stride = max(int(decimation_stride), int(math.ceil(tot_tris / eff_budget)))

        light_dir = np.array([0.32, 0.52, 0.79], dtype=np.float32)
        light_dir /= np.linalg.norm(light_dir)

        for pt in active_list:
            keep = _section_triangle_mask(pt, active_mode, z_slice_mm)
            idx = np.flatnonzero(keep)
            if idx.size == 0:
                continue
            stride = max(1, base_stride)
            if idx.size > stride:
                idx = idx[::stride]

            tris = pt.triangles[idx].copy()
            tris[:, :, 2] += EXPLODE_Z_OFFSET_MM.get(pt.part_id, 0.0) * exp_f * pt.explode_scale - z_center
            # Apply 3x3 rotation: (M, 3, 3) @ R.T
            rot_v = np.einsum("mij,kj->mik", tris, rot_mat)
            rot_n = pt.normals[idx] @ rot_mat.T
            depth = rot_v[:, :, 2].mean(axis=1)

            lit = 0.32 + 0.68 * np.abs(rot_n @ light_dir)
            base_q = QtGui.QColor(pt.color_hex)
            base_rgb = np.array([base_q.red(), base_q.green(), base_q.blue()], dtype=np.float32)
            rgb = np.clip(lit[:, None] * base_rgb[None, :], 0, 255).astype(np.uint8)

            if highlight_overhang:
                ov = pt.overhang_mask[idx]
                if np.any(ov):
                    rgb[ov] = np.array([239, 68, 68], dtype=np.uint8)

            all_depth.append(depth)
            all_xy.append(rot_v[:, :, :2])
            all_rgb.append(rgb)

        if all_depth:
            depths = np.concatenate(all_depth)
            xys = np.concatenate(all_xy, axis=0)
            rgbs = np.concatenate(all_rgb, axis=0)

            order = np.argsort(depths)
            xys = xys[order]
            rgbs = rgbs[order]

            cx = rect.x() + 0.5 * rect.width()
            cy = rect.y() + 0.5 * rect.height()
            exp_zoom = 1.0 / (1.0 + 0.55 * exp_f)
            scale = pane_scale * exp_zoom * min(rect.width(), rect.height()) / 430.0

            sx = cx + xys[:, :, 0] * scale
            sy = cy - xys[:, :, 1] * scale

            p.setPen(QtCore.Qt.PenStyle.NoPen)
            # Disable AA during dense flat-shaded mesh fill for faster rasterization & zero seam gaps
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
            qcolor = QtGui.QColor
            qbrush = QtGui.QBrush
            qpoly = QtGui.QPolygonF
            qpt = QtCore.QPointF
            draw_poly = p.drawPolygon
            set_brush = p.setBrush
            sx_rows = sx.tolist()
            sy_rows = sy.tolist()
            rgb_rows = rgbs.tolist()
            brush_cache: Dict[Tuple[int, int, int], QtGui.QBrush] = {}
            last_rgb: Optional[Tuple[int, int, int]] = None
            for (x0, x1, x2), (y0, y1, y2), rgb_row in zip(sx_rows, sy_rows, rgb_rows):
                rgb_key = (rgb_row[0], rgb_row[1], rgb_row[2])
                if rgb_key != last_rgb:
                    br = brush_cache.get(rgb_key)
                    if br is None:
                        br = qbrush(qcolor(rgb_key[0], rgb_key[1], rgb_key[2]))
                        brush_cache[rgb_key] = br
                    set_brush(br)
                    last_rgb = rgb_key
                draw_poly(qpoly((qpt(x0, y0), qpt(x1, y1), qpt(x2, y2))))
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        # Pane title overlay
        p.setPen(QtGui.QColor(pal.text_secondary))
        p.setFont(QtGui.QFont("Segoe UI", 8, QtGui.QFont.Weight.Bold))
        p.drawText(rect.x() + 8, rect.y() + 16, title)
        p.restore()

    # Rotation matrices
    cy_r, sy_r = math.cos(yaw_rad), math.sin(yaw_rad)
    cp_r, sp_r = math.cos(pitch_rad), math.sin(pitch_rad)
    r_yaw = np.array([[cy_r, 0.0, sy_r], [0.0, 1.0, 0.0], [-sy_r, 0.0, cy_r]], dtype=np.float32)
    r_pitch = np.array([[1.0, 0.0, 0.0], [0.0, cp_r, -sp_r], [0.0, sp_r, cp_r]], dtype=np.float32)
    r_iso = r_pitch @ r_yaw

    # Meridional XZ view: map Z -> screen X (horizontal left-to-right), X -> screen Y (vertical), Y -> depth
    r_merid = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    # Front XY axial view: X -> screen X, Y -> screen Y, Z -> depth
    r_front = np.eye(3, dtype=np.float32)

    if compact_section_only:
        half_w = w // 2
        _draw_projected_pane(
            QtCore.QRect(4, 4, half_w - 6, h - 8),
            f"Meridional Section XZ ({section_mode})",
            r_merid,
            1.15 * zoom,
            max_tris_budget=4200,
            force_mode="meridional_xz" if section_mode == "full_3d" else section_mode,
        )
        _draw_projected_pane(
            QtCore.QRect(half_w + 2, 4, w - half_w - 6, h - 8),
            f"Axial Section XY (Z <= {z_slice_mm:.0f} mm)",
            r_front,
            1.35 * zoom,
            max_tris_budget=3600,
            force_mode="axial_z_slice" if section_mode == "axial_z_slice" else section_mode,
        )
    else:
        left_w = int(w * 0.60)
        right_w = w - left_w - 12
        half_h = (h - 12) // 2

        _draw_projected_pane(
            QtCore.QRect(4, 4, left_w - 4, h - 8),
            f"3D Interactive View ({section_mode}) — Drag to Orbit / Wheel to Zoom",
            r_iso,
            1.05 * zoom,
            max_tris_budget=7500,
        )
        _draw_projected_pane(
            QtCore.QRect(left_w + 6, 4, right_w, half_h),
            (
                f"Axial-Clipped X-Z View (Z <= {z_slice_mm:.0f} mm)"
                if section_mode == "axial_z_slice"
                else "Meridional Section (X-Z Cutaway)"
            ),
            r_merid,
            1.15 * zoom,
            max_tris_budget=4500,
            force_mode="meridional_xz" if section_mode != "axial_z_slice" else "axial_z_slice",
        )
        _draw_projected_pane(
            QtCore.QRect(left_w + 6, half_h + 8, right_w, h - half_h - 12),
            (
                f"Axial Front View (X-Y, Z <= {z_slice_mm:.0f} mm)"
                if section_mode == "axial_z_slice"
                else f"Axial Front View (X-Y, {section_mode})"
            ),
            r_front,
            1.50 * zoom,
            max_tris_budget=3500,
        )

    # HUD overlay bottom-left
    _draw_hud_overlay(p, w, h, hud_lines, theme_name=theme_name)

    p.end()
    return img


class _InteractiveSoftwareCanvas(QtWidgets.QWidget):
    """Interactive mouse-orbit + wheel-zoom canvas backed by `render_software_multiview_image`."""

    def __init__(self, *, compact_section_only: bool = False, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._compact_section_only = compact_section_only
        self.setMinimumSize(220, 130 if compact_section_only else 200)
        self._parts: Mapping[str, STLPartMesh] = {}
        self._visible: Dict[str, bool] = {}
        self._section_mode: str = "quarter_cutaway"
        self._z_slice_mm: float = 390.0
        self._highlight_overhang: bool = False
        self._explode_factor: float = 0.0
        self._yaw_rad: float = 0.68
        self._pitch_rad: float = 0.34
        self._zoom: float = 1.0
        self._decimation_stride: int = 1
        self._hud_lines: Tuple[str, ...] = ()
        self._dragging: bool = False
        self._last_pos = QtCore.QPoint()
        self._cached_image: Optional[QtGui.QImage] = None
        self._cached_size: Optional[Tuple[int, int]] = None
        self._geom_cache_key: Optional[Tuple[Any, ...]] = None
        self._theme_name: str = DEFAULT_THEME
        self.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.OpenHandCursor))

    def set_theme(self, theme_name: str) -> None:
        if self._theme_name != theme_name:
            self._theme_name = theme_name
            self._invalidate_geom_cache()
            self.update()

    def _compute_geom_key(self) -> Tuple[Any, ...]:
        return (
            tuple((pid, id(pt), bool(self._visible.get(pid, True))) for pid, pt in self._parts.items()),
            self._section_mode,
            round(self._z_slice_mm, 3),
            self._highlight_overhang,
            round(self._explode_factor, 3),
            self._decimation_stride,
            round(self._yaw_rad, 4),
            round(self._pitch_rad, 4),
            round(self._zoom, 4),
            self._compact_section_only,
            self._theme_name,
        )

    def _invalidate_geom_cache(self) -> None:
        self._cached_image = None
        self._cached_size = None
        self._geom_cache_key = None

    def configure_scene(
        self,
        parts: Mapping[str, STLPartMesh],
        visible: Mapping[str, bool],
        *,
        section_mode: str,
        z_slice_mm: float,
        highlight_overhang: bool,
        explode_factor: float = 0.0,
        decimation_stride: int,
        hud_lines: Sequence[str],
    ) -> None:
        self._parts = parts
        self._visible = dict(visible)
        self._section_mode = section_mode
        self._z_slice_mm = z_slice_mm
        self._highlight_overhang = highlight_overhang
        self._explode_factor = max(0.0, min(1.0, float(explode_factor)))
        self._decimation_stride = max(1, int(decimation_stride))
        new_hud = tuple(hud_lines)
        new_key = self._compute_geom_key()
        if new_key != self._geom_cache_key:
            self._geom_cache_key = new_key
            self._cached_image = None
            self._cached_size = None
            self._hud_lines = new_hud
            self.update()
        elif new_hud != self._hud_lines:
            self._hud_lines = new_hud
            self.update()

    def set_hud_lines(self, hud_lines: Sequence[str]) -> None:
        """Update bottom-left HUD overlay without invalidating the 3D geometry render cache."""
        new_hud = tuple(hud_lines)
        if new_hud != self._hud_lines:
            self._hud_lines = new_hud
            self.update()

    def set_camera_preset(self, preset: str) -> None:
        if preset == "meridional":
            self._yaw_rad, self._pitch_rad = math.pi * 0.5, 0.0
        elif preset == "front":
            self._yaw_rad, self._pitch_rad = 0.0, 0.0
        else:
            self._yaw_rad, self._pitch_rad = 0.68, 0.34
        self._zoom = 1.0
        self._invalidate_geom_cache()
        self.update()

    def render_image(
        self,
        width: Optional[int] = None,
        height: Optional[int] = None,
        *,
        include_hud: bool = True,
    ) -> QtGui.QImage:
        w = max(120, width if width is not None else (self.width() or 900))
        h = max(100, height if height is not None else (self.height() or 500))
        return render_software_multiview_image(
            self._parts,
            self._visible,
            width=w,
            height=h,
            section_mode=self._section_mode,
            z_slice_mm=self._z_slice_mm,
            highlight_overhang=self._highlight_overhang,
            explode_factor=self._explode_factor,
            yaw_rad=self._yaw_rad,
            pitch_rad=self._pitch_rad,
            zoom=self._zoom,
            decimation_stride=self._decimation_stride,
            hud_lines=self._hud_lines if include_hud else (),
            compact_section_only=self._compact_section_only,
            theme_name=self._theme_name,
        )

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        w = max(1, self.width())
        h = max(1, self.height())
        if self._cached_image is None or self._cached_size != (w, h):
            self._cached_image = self.render_image(w, h, include_hud=False)
            self._cached_size = (w, h)
        p = QtGui.QPainter(self)
        if self._cached_image.width() == w and self._cached_image.height() == h:
            p.drawImage(0, 0, self._cached_image)
        else:
            p.drawImage(self.rect(), self._cached_image)
        _draw_hud_overlay(p, w, h, self._hud_lines, theme_name=self._theme_name)
        p.end()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._dragging = True
            self._last_pos = event.position().toPoint()
            self.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.ClosedHandCursor))

    def mouseReleaseEvent(self, _event: QtGui.QMouseEvent) -> None:
        self._dragging = False
        self.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.OpenHandCursor))

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if not self._dragging:
            return
        cur = event.position().toPoint()
        dx = cur.x() - self._last_pos.x()
        dy = cur.y() - self._last_pos.y()
        self._last_pos = cur
        self._yaw_rad += dx * 0.01
        self._pitch_rad = max(-1.45, min(1.45, self._pitch_rad + dy * 0.01))
        self._invalidate_geom_cache()
        self.update()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        delta = event.angleDelta().y()
        self._zoom = max(0.35, min(3.5, self._zoom * (1.08 if delta > 0 else 0.92)))
        self._invalidate_geom_cache()
        self.update()


class _WebGLPopoutWindow(QtWidgets.QWidget):
    """Independent top-level 3D Explainer window with explicit 'Back to Main App' bar.

    Intercepts close/Esc safely (hide + deferred QTimer.singleShot(0) redock) so closing
    the 3D window NEVER closes TurbojetMainWindow and NEVER triggers synchronous Win32
    reparent faults inside WM_CLOSE (`0x8001010d`).
    """

    def __init__(
        self,
        *,
        on_return_to_tab: Any,
        on_return_to_native: Any,
        on_unload_ram: Any,
        on_open_browser: Any,
    ) -> None:
        super().__init__(None, QtCore.Qt.WindowType.Window)
        self._allow_destroy: bool = False
        self._on_return_to_tab = on_return_to_tab
        self.setWindowTitle("Turbojet Studio — Interactive 3D Explainer (Đóng cửa sổ này KHÔNG tắt App chính)")
        self.resize(1260, 700)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._nav_frame = QtWidgets.QFrame(self)
        nav = QtWidgets.QHBoxLayout(self._nav_frame)
        nav.setContentsMargins(8, 5, 8, 5)
        nav.setSpacing(6)

        self.back_app_btn = QtWidgets.QPushButton("← Quay lại App chính (Thu về Tab 3D)")
        self.back_app_btn.setObjectName("PopoutBackToAppBtn")
        self.back_app_btn.clicked.connect(self._trigger_safe_return)
        nav.addWidget(self.back_app_btn)

        self.back_native_btn = QtWidgets.QPushButton("Về Native STL")
        self.back_native_btn.setObjectName("PopoutBackToNativeBtn")
        self.back_native_btn.clicked.connect(self._make_deferred(on_return_to_native))
        nav.addWidget(self.back_native_btn)

        self.unload_btn = QtWidgets.QPushButton("Giải phóng RAM & Đóng 3D")
        self.unload_btn.setObjectName("PopoutUnloadBtn")
        self.unload_btn.clicked.connect(self._make_deferred(on_unload_ram))
        nav.addWidget(self.unload_btn)

        self.browser_btn = QtWidgets.QPushButton("↗ Trình duyệt")
        self.browser_btn.setObjectName("PopoutBrowserBtn")
        self.browser_btn.clicked.connect(on_open_browser)
        nav.addWidget(self.browser_btn)

        self._hint_lbl = QtWidgets.QLabel("Mẹo: Bấm [X] hoặc Esc chỉ đóng cửa sổ 3D — App chính vẫn chạy nguyên vẹn")
        self._hint_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        nav.addWidget(self._hint_lbl, stretch=1)
        root.addWidget(self._nav_frame)

        self.body_host = QtWidgets.QWidget(self)
        self.body_layout = QtWidgets.QVBoxLayout(self.body_host)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        root.addWidget(self.body_host, stretch=1)

    def apply_palette(self, theme_name: str) -> None:
        pal = get_palette(theme_name)
        self._nav_frame.setStyleSheet(
            f"QFrame {{ background-color: {pal.bg_header}; border-bottom: 1px solid {pal.border}; }}"
        )
        self.back_app_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent_blue}; color: #ffffff; border: none; "
            f"border-radius: 5px; padding: 4px 10px; font-weight: 700; font-size: 11.5px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_blue_hover}; }}"
        )
        sec_style = (
            f"QPushButton {{ background-color: {pal.bg_card}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 5px; padding: 4px 9px; font-size: 11.5px; }}"
            f"QPushButton:hover {{ border-color: {pal.accent_blue}; }}"
        )
        self.back_native_btn.setStyleSheet(sec_style)
        self.unload_btn.setStyleSheet(sec_style)
        self.browser_btn.setStyleSheet(sec_style)
        self._hint_lbl.setStyleSheet(f"color: {pal.text_muted}; font-size: 11px; padding-left: 6px;")

    def _make_deferred(self, cb: Any) -> Any:
        def _handler() -> None:
            self.hide()
            QtCore.QTimer.singleShot(0, cb)
        return _handler

    def _trigger_safe_return(self) -> None:
        self.hide()
        QtCore.QTimer.singleShot(0, self._on_return_to_tab)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            self._trigger_safe_return()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._allow_destroy:
            event.accept()
            return
        event.ignore()
        self._trigger_safe_return()


class Viewport3DWidget(QtWidgets.QWidget):
    """Embedded 3D Engine Viewport with 8 STL solids, section cuts, DfAM overhang overlay,
    and automatic RAM > 65% backend fallback (`pyvista_vtk_embedded_qt` -> `qt3d_lightweight_fallback`
    -> `offscreen_multiview_png`).
    """

    backend_changed = QtCore.Signal(str, str)  # (active_backend, reason)

    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        graph=None,
        catalog_repository=None,
        requested_backend: str = "auto",
        ram_limit_pct: float = DEFAULT_RAM_LIMIT_PCT,
        ram_usage_pct_override: Optional[float] = None,
        env_report: Optional[GUIEnvironmentReport] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
        self._ram_limit_pct = float(ram_limit_pct)
        self._geometry_graph = graph
        from ..catalogs import DEFAULT_CATALOG
        self._catalog = catalog_repository if catalog_repository is not None else DEFAULT_CATALOG
        self._parts: Dict[str, STLPartMesh] = {}
        self._exported_webgl_sha = None
        self.geometry_sha256 = None
        self.geometry_source = None
        self.is_preview_only = True
        self._webgl_geometry_sha256 = None
        self._visible_parts: Dict[str, bool] = {pid: True for pid in self._parts}
        self._z_min_mm: float = min((p.z_min_mm for p in self._parts.values()), default=0.0)
        self._z_max_mm: float = max((p.z_max_mm for p in self._parts.values()), default=388.0)
        self._z_center_mm: float = 0.5 * (self._z_min_mm + self._z_max_mm)
        self._z_slider_min: int = int(max(20, math.floor(self._z_min_mm + 20.0))) if self._parts else 20
        self._z_slider_max: int = int(max(self._z_slider_min + 10, math.ceil(self._z_max_mm + 2.0))) if self._parts else 390
        self._section_mode: str = "quarter_cutaway"
        self._z_slice_mm: float = float(self._z_slider_max)
        self._highlight_overhang: bool = False
        self._explode_factor: float = 0.0
        self._current_state: Optional[DesignState] = None
        self._current_gate_report: Optional[Any] = None
        self._visual_scale_ratio: float = 1.0
        self._state_hud_line: str = "JE-180 Golden STL Assembly | 8 Watertight 2-Manifold Solids (Read-Only)"

        # Active backend objects (created lazily on demand)
        self._active_widget: Optional[QtWidgets.QWidget] = None
        self._pyvista_interactor: Any = None
        self._pyvista_camera_initialized: bool = False
        self._qt3d_window: Any = None
        self._qt3d_window_embedded: bool = False
        self._qt3d_root_entity: Any = None
        self._qt3d_entities: Dict[str, Any] = {}
        self._qt3d_renderers: Dict[str, Tuple[Any, Any, Any, Any]] = {}
        self._qt3d_overhang_entity: Any = None
        self._qt3d_overhang_renderer: Optional[Tuple[Any, Any, Any, Any]] = None
        self._qt3d_section_canvas: Optional[_InteractiveSoftwareCanvas] = None
        self._software_canvas: Optional[_InteractiveSoftwareCanvas] = None
        self._decision: Optional[ViewportBackendDecision] = None
        self._theme_name: str = DEFAULT_THEME
        self._qt3d_placeholder: Optional[QtWidgets.QLabel] = None

        # Lazy in-app WebGL2 Interactive 3D Explainer state (0 MB QtWebEngine RAM at startup)
        self._webgl_embedded_active: bool = False
        self._webgl_view: Any = None
        self._webgl_loaded: bool = False
        self._webgl_html_path: Optional[Path] = None
        self._webgl_popout_dialog: Optional[_WebGLPopoutWindow] = None
        self._webgl_popout_layout: Optional[QtWidgets.QVBoxLayout] = None
        self._webgl_popout_placeholder: Optional[QtWidgets.QPushButton] = None

        self._build_ui()
        self.apply_theme(DEFAULT_THEME)
        self.set_backend(
            requested_backend,
            ram_usage_pct_override=ram_usage_pct_override,
            env_report=env_report,
        )

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._mode_stack = QtWidgets.QStackedWidget(self)
        outer.addWidget(self._mode_stack)

        # =====================================================================
        # Page 0: Native 3D STL Viewport (PyVista / Qt3D / Software PNG)
        # =====================================================================
        self._native_page = QtWidgets.QWidget(self._mode_stack)
        root = QtWidgets.QVBoxLayout(self._native_page)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # --- Top Controls Bar ---
        bar1 = QtWidgets.QHBoxLayout()
        bar1.setSpacing(6)

        bar1.addWidget(QtWidgets.QLabel("3D:"))
        self._backend_combo = QtWidgets.QComboBox()
        self._backend_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._backend_combo.setMinimumContentsLength(12)
        self._backend_combo.addItem("Auto (RAM Guard <= 65%)", "auto")
        self._backend_combo.addItem("PyVista / VTK Embedded", BACKEND_PYVISTA_VTK)
        self._backend_combo.addItem("Qt3D Lightweight Fallback", BACKEND_QT3D_LIGHTWEIGHT)
        self._backend_combo.addItem("Offscreen Multi-View PNG", BACKEND_OFFSCREEN_PNG)
        self._backend_combo.currentIndexChanged.connect(self._on_backend_combo_changed)
        bar1.addWidget(self._backend_combo)

        bar1.addWidget(QtWidgets.QLabel("Cut:"))
        self._section_combo = QtWidgets.QComboBox()
        self._section_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._section_combo.setMinimumContentsLength(12)
        for key, label in SECTION_MODES:
            self._section_combo.addItem(label, key)
        self._section_combo.currentIndexChanged.connect(self._on_section_changed)
        bar1.addWidget(self._section_combo)

        self._geom_stage_combo = QtWidgets.QComboBox()
        self._geom_stage_combo.setObjectName("GeometryStageCombo")
        self._geom_stage_combo.setToolTip(
            "Select Geometry Stage in Blank-Sheet mode: Hot (Operating), Cold (Nominal), or Manufacturing (CNC stock + distortion)"
        )
        self._geom_stage_combo.addItem("Hot", "hot")
        self._geom_stage_combo.addItem("Cold", "cold")
        self._geom_stage_combo.addItem("Mfg", "manufacturing")
        self._geom_stage_combo.setVisible(False)
        self._geom_stage_combo.currentIndexChanged.connect(self._on_geometry_stage_changed)
        bar1.addWidget(self._geom_stage_combo)
        self._geometry_stage: str = "hot"
        self._chain_inputs = None
        self._cached_chain = None

        self._overhang_chk = QtWidgets.QCheckBox("DfAM <45°")
        self._overhang_chk.setToolTip("Highlight LPBF +Z overhang facets < 45 deg in bright red")
        self._overhang_chk.toggled.connect(self.set_overhang_highlight)
        bar1.addWidget(self._overhang_chk)

        for preset, label in (("iso", "Iso"), ("meridional", "Merid"), ("front", "Front")):
            btn = QtWidgets.QPushButton(label)
            btn.setMaximumWidth(48)
            btn.clicked.connect(lambda _c=False, pr=preset: self._apply_camera_preset(pr))
            bar1.addWidget(btn)

        self._backend_pill = QtWidgets.QLabel("Backend: init")
        self._backend_pill.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._backend_pill.setMinimumWidth(80)
        self._backend_pill.setStyleSheet(
            "background-color: #1e293b; color: #38bdf8; border: 1px solid #334155; "
            "border-radius: 4px; padding: 2px 6px; font-weight: 600; font-size: 11px;"
        )
        bar1.addWidget(self._backend_pill, stretch=1)
        root.addLayout(bar1)

        # --- Axial Z-Slice, Exploded View Slider, WebGL2 Explainer Launcher & Status Banner ---
        bar2 = QtWidgets.QHBoxLayout()
        bar2.setSpacing(6)
        self._z_lbl = QtWidgets.QLabel(f"Axial Z-Cut: {self._z_slider_max} mm")
        bar2.addWidget(self._z_lbl)
        self._z_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self._z_slider.setRange(self._z_slider_min, self._z_slider_max)
        self._z_slider.setValue(self._z_slider_max)
        self._z_slider.setMaximumWidth(125)
        self._z_slider.valueChanged.connect(self._on_z_slider_changed)
        bar2.addWidget(self._z_slider)

        self._explode_lbl = QtWidgets.QLabel("Explode: 0%")
        self._explode_lbl.setToolTip("Tách lắp dọc trục 8 khối STL (0-100%) để quan sát cấu tạo bên trong")
        bar2.addWidget(self._explode_lbl)
        self._explode_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self._explode_slider.setRange(0, 100)
        self._explode_slider.setValue(0)
        self._explode_slider.setMaximumWidth(95)
        self._explode_slider.setToolTip("Kéo 0-100% để tách dọc trục 8 khối động cơ theo chuẩn bản vẽ cắt bổ")
        self._explode_slider.valueChanged.connect(self._on_explode_slider_changed)
        bar2.addWidget(self._explode_slider)

        self._webgl_explainer_btn = QtWidgets.QPushButton("Interactive 3D (WebGL)")
        self._webgl_explainer_btn.setObjectName("WebGLExplainerBtn")
        self._webgl_explainer_btn.setToolTip(
            "Bật bộ Minh họa 3D Tương tác WebGL2 NGAY TRONG APP (Cắt bổ 90°/180°, X-Ray, Tách bung, "
            "Luồng khí/nhiên liệu & Guided Tour 7 bước theo PDF gốc; tự đồng bộ Live khi Run Fast MDA)"
        )
        self._webgl_explainer_btn.clicked.connect(self._on_open_webgl_explainer)
        bar2.addWidget(self._webgl_explainer_btn)

        self._webgl_popout_quick_btn = QtWidgets.QPushButton("⛶")
        self._webgl_popout_quick_btn.setObjectName("PopoutWebGLQuickBtn")
        self._webgl_popout_quick_btn.setMaximumWidth(28)
        self._webgl_popout_quick_btn.setToolTip("Mở Interactive 3D WebGL2 trong Cửa sổ rộng (1280×720) của App")
        self._webgl_popout_quick_btn.clicked.connect(self.open_webgl_popout_window)
        bar2.addWidget(self._webgl_popout_quick_btn)

        self._fallback_lbl = QtWidgets.QLabel("")
        self._fallback_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._fallback_lbl.setStyleSheet("color: #fbbf24; font-size: 11px;")
        bar2.addWidget(self._fallback_lbl, stretch=1)
        root.addLayout(bar2)
        self._geometry_badge = QtWidgets.QPushButton()
        self._geometry_badge.setFixedHeight(22)
        self._geometry_badge.hide()
        self._geometry_badge.clicked.connect(self.show_geometry_issues)
        root.addWidget(self._geometry_badge)

        # --- Main Body: 8 STL Solid Layer Toggles + Embedded Viewport Container ---
        body_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)

        self._parts_panel = parts_panel = QtWidgets.QGroupBox(f"8 STL Solids ({len(self._parts)}/8)")
        parts_panel.setMinimumWidth(145)
        parts_panel.setMaximumWidth(235)
        p_outer = QtWidgets.QVBoxLayout(parts_panel)
        p_outer.setContentsMargins(4, 6, 4, 4)
        p_outer.setSpacing(4)

        parts_scroll = QtWidgets.QScrollArea(parts_panel)
        parts_scroll.setWidgetResizable(True)
        parts_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        parts_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        parts_inner = QtWidgets.QWidget(parts_scroll)
        p_layout = QtWidgets.QVBoxLayout(parts_inner)
        p_layout.setContentsMargins(2, 2, 2, 2)
        p_layout.setSpacing(4)

        self._part_checkboxes: Dict[str, QtWidgets.QCheckBox] = {}
        total_tris = 0
        for pid, disp, col_hex, _is_stat in ENGINE_STL_SPECS:
            mesh = self._parts.get(pid)
            tris_n = mesh.triangle_count if mesh else 0
            ov_pct = mesh.overhang_lt45_pct if mesh else 0.0
            total_tris += tris_n
            short_disp = disp.split("(")[0].strip()
            chk = QtWidgets.QCheckBox(f"{short_disp}\n  {tris_n:,}t | <45°:{ov_pct:.1f}%")
            chk.setToolTip(f"{disp}\nTriangles: {tris_n:,} | LPBF +Z Overhang <45°: {ov_pct:.2f}%")
            chk.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Ignored,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            chk.setChecked(mesh is not None)
            chk.setEnabled(mesh is not None)
            chk.setStyleSheet(
                f"QCheckBox {{ color: #e2e8f0; border-left: 4px solid {col_hex}; padding-left: 5px; font-size: 11px; }}"
            )
            chk.toggled.connect(lambda checked, p_id=pid: self.set_part_visible(p_id, checked))
            p_layout.addWidget(chk)
            self._part_checkboxes[pid] = chk

        p_layout.addStretch(1)
        parts_scroll.setWidget(parts_inner)
        p_outer.addWidget(parts_scroll, stretch=1)

        self._tot_lbl = QtWidgets.QLabel(f"Total: {total_tris:,} tris (cad/mesh RO)")
        self._tot_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._tot_lbl.setToolTip(f"Total mesh: {total_tris:,} triangles\nSource: cad/mesh/*.stl (READ-ONLY)")
        p_outer.addWidget(self._tot_lbl)
        body_split.addWidget(parts_panel)

        self._viewport_host = QtWidgets.QFrame(self)
        self._viewport_host.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self._viewport_layout = QtWidgets.QVBoxLayout(self._viewport_host)
        self._viewport_layout.setContentsMargins(0, 0, 0, 0)
        body_split.addWidget(self._viewport_host)
        body_split.setSizes([185, 580])

        root.addWidget(body_split, stretch=1)
        self._mode_stack.addWidget(self._native_page)

        # =====================================================================
        # Page 1: Embedded Interactive WebGL2 3D Explainer (Lazy-Loaded In-App)
        # =====================================================================
        self._webgl_page = QtWidgets.QWidget(self._mode_stack)
        w_root = QtWidgets.QVBoxLayout(self._webgl_page)
        w_root.setContentsMargins(4, 4, 4, 4)
        w_root.setSpacing(4)

        w_bar = QtWidgets.QHBoxLayout()
        w_bar.setSpacing(5)

        self._back_native_btn = QtWidgets.QPushButton("← Quay lại Native STL")
        self._back_native_btn.setObjectName("BackToNative3DBtn")
        self._back_native_btn.setToolTip("Quay lại chế độ Native STL (Qt3D / Software PNG) trong Tab 3D Viewport")
        self._back_native_btn.clicked.connect(self.show_native_viewport)
        w_bar.addWidget(self._back_native_btn)

        self._popout_webgl_btn = QtWidgets.QPushButton("⛶ Cửa sổ rộng (App)")
        self._popout_webgl_btn.setObjectName("PopoutWebGLBtn")
        self._popout_webgl_btn.setToolTip("Mở cửa sổ 3D rộng 1280×720 bên trong App (đủ 3 cột Guided Tour + 6 trạm SAE)")
        self._popout_webgl_btn.clicked.connect(self.open_webgl_popout_window)
        w_bar.addWidget(self._popout_webgl_btn)

        self._browser_webgl_btn = QtWidgets.QPushButton("↗ Trình duyệt")
        self._browser_webgl_btn.setObjectName("OpenBrowserWebGLBtn")
        self._browser_webgl_btn.setToolTip("Mở bản HTML offline trên trình duyệt ngoài (Chrome / Edge)")
        self._browser_webgl_btn.clicked.connect(self._on_open_webgl_in_browser)
        w_bar.addWidget(self._browser_webgl_btn)

        self._unload_webgl_btn = QtWidgets.QPushButton("Giải phóng RAM")
        self._unload_webgl_btn.setObjectName("UnloadWebGLBtn")
        self._unload_webgl_btn.setToolTip("Đóng nhân WebGL2 nhúng để giải phóng ~200 MB RAM và quay về Native STL")
        self._unload_webgl_btn.clicked.connect(self.unload_webgl_embedded)
        w_bar.addWidget(self._unload_webgl_btn)

        self._webgl_status_lbl = QtWidgets.QLabel("WebGL2 · Live Sync")
        self._webgl_status_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        w_bar.addWidget(self._webgl_status_lbl, stretch=1)
        w_root.addLayout(w_bar)

        self._webgl_host = QtWidgets.QFrame(self._webgl_page)
        self._webgl_host.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self._webgl_host_layout = QtWidgets.QVBoxLayout(self._webgl_host)
        self._webgl_host_layout.setContentsMargins(0, 0, 0, 0)
        self._webgl_host_layout.setSpacing(0)

        self._webgl_popout_placeholder = QtWidgets.QPushButton(
            "Interactive 3D WebGL2 đang mở trong Cửa sổ rộng (Live Sync vẫn hoạt động).\n"
            "Bấm vào đây để đưa lại vào Tab 3D Viewport."
        )
        self._webgl_popout_placeholder.setVisible(False)
        self._webgl_popout_placeholder.clicked.connect(self._dock_webgl_back_from_popout)
        self._webgl_host_layout.addWidget(self._webgl_popout_placeholder)

        w_root.addWidget(self._webgl_host, stretch=1)
        self._mode_stack.addWidget(self._webgl_page)
        self._mode_stack.setCurrentIndex(0)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._backend_pill.setStyleSheet(
            f"background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.border}; border-radius: 4px; padding: 2px 6px; font-weight: 600; font-size: 11px;"
        )
        self._webgl_explainer_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.accent_blue}; border-radius: 4px; padding: 2px 8px; font-weight: 700; font-size: 11px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_blue}; color: #ffffff; }}"
        )
        self._webgl_popout_quick_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.border}; border-radius: 4px; padding: 2px 4px; font-weight: 700; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_blue}; color: #ffffff; }}"
        )
        self._webgl_status_lbl.setStyleSheet(
            f"color: {pal.pass_fg}; font-size: 11px; font-weight: 600; padding-left: 4px;"
        )
        self._webgl_host.setStyleSheet(
            f"QFrame {{ background-color: {pal.bg_canvas}; border: 1px solid {pal.border}; border-radius: 4px; }}"
        )
        if self._webgl_popout_dialog is not None:
            self._webgl_popout_dialog.apply_palette(theme_name)
        self._sync_webgl_theme()
        self._tot_lbl.setStyleSheet(f"color: {pal.text_muted}; font-size: 10px; padding-top: 2px;")
        self._viewport_host.setStyleSheet(
            f"QFrame {{ background-color: {pal.bg_canvas}; border: 1px solid {pal.border}; border-radius: 4px; }}"
        )
        for pid, _disp, col_hex, _is_stat in ENGINE_STL_SPECS:
            chk = self._part_checkboxes.get(pid)
            if chk is not None:
                chk.setStyleSheet(
                    f"QCheckBox {{ color: {pal.text_primary}; border-left: 4px solid {col_hex}; padding-left: 5px; font-size: 11px; }}"
                )
        if self._decision is not None:
            fb_col = pal.warn_fg if self._decision.fallback_triggered else pal.pass_fg
            self._fallback_lbl.setStyleSheet(f"color: {fb_col}; font-size: 11px; font-weight: 600;")
        if self._software_canvas is not None:
            self._software_canvas.set_theme(theme_name)
        if self._qt3d_section_canvas is not None:
            self._qt3d_section_canvas.set_theme(theme_name)
        if self._qt3d_window is not None:
            try:
                self._qt3d_window.defaultFrameGraph().setClearColor(QtGui.QColor(pal.bg_canvas))
            except Exception:
                pass
        if self._qt3d_placeholder is not None:
            self._qt3d_placeholder.setStyleSheet(
                f"background-color: {pal.bg_canvas_inner}; color: {pal.text_muted}; border: 1px solid {pal.border}; font-size: 11px;"
            )
        if self._pyvista_interactor is not None:
            try:
                self._pyvista_interactor.set_background(pal.bg_canvas)
            except Exception:
                pass

    @property
    def active_backend(self) -> str:
        assert self._decision is not None
        return self._decision.selected_backend

    @property
    def backend_decision(self) -> ViewportBackendDecision:
        assert self._decision is not None
        return self._decision

    @property
    def loaded_part_names(self) -> Tuple[str, ...]:
        self._ensure_initial_parts()
        return tuple(self._parts.keys())

    @property
    def part_meshes(self) -> Mapping[str, STLPartMesh]:
        self._ensure_initial_parts()
        return self._parts

    @property
    def section_mode(self) -> str:
        return self._section_mode

    @property
    def axial_slice_mm(self) -> float:
        return self._z_slice_mm

    @property
    def overhang_highlight_enabled(self) -> bool:
        return self._highlight_overhang

    def _teardown_active_backend(self) -> None:
        if self._pyvista_interactor is not None:
            try:
                self._pyvista_interactor.close()
            except Exception:
                pass
            self._pyvista_interactor = None
        self._pyvista_camera_initialized = False

        self._qt3d_section_canvas = None
        self._software_canvas = None

        if self._qt3d_window is not None and self._qt3d_window_embedded:
            # Detach Qt3D scene graph before destroying native QWindowContainer so render
            # aspect stops referencing entities prior to HWND teardown on Windows
            try:
                self._qt3d_window.setRootEntity(None)
            except Exception:
                pass

        if self._active_widget is not None:
            widget = self._active_widget
            self._active_widget = None
            widget.hide()
            self._viewport_layout.removeWidget(widget)
            # Delete while still parented (do NOT reparent QWidgetWindowContainer to None,
            # which recreates a top-level native HWND on Windows before destruction!)
            widget.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

        # Release Python references AFTER widget/Qt3DWindow C++ container has been destroyed
        if self._qt3d_window is not None and not self._qt3d_window_embedded:
            try:
                self._qt3d_window.setRootEntity(None)
            except Exception:
                pass
            if self._qt3d_root_entity is not None:
                self._qt3d_root_entity.deleteLater()
            self._qt3d_window.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        elif self._qt3d_root_entity is not None:
            self._qt3d_root_entity.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self._qt3d_window_embedded = False
        self._qt3d_renderers.clear()
        self._qt3d_entities.clear()
        self._qt3d_overhang_renderer = None
        self._qt3d_overhang_entity = None
        self._qt3d_root_entity = None
        self._qt3d_window = None

    def set_backend(
        self,
        requested_backend: str = "auto",
        *,
        ram_usage_pct_override: Optional[float] = None,
        env_report: Optional[GUIEnvironmentReport] = None,
        allow_pyvista_when_offscreen: bool = False,
    ) -> ViewportBackendDecision:
        """Select and initialize the 3D backend with deterministic runtime fallback cascade."""
        decision = select_viewport_backend(
            requested_backend=requested_backend,
            ram_limit_pct=self._ram_limit_pct,
            ram_usage_pct_override=ram_usage_pct_override,
            env_report=env_report,
            allow_pyvista_when_offscreen=allow_pyvista_when_offscreen,
        )

        # Build runtime cascade starting at chosen backend so GL/driver failures degrade gracefully
        if decision.selected_backend == BACKEND_PYVISTA_VTK:
            cascade = (BACKEND_PYVISTA_VTK, BACKEND_QT3D_LIGHTWEIGHT, BACKEND_OFFSCREEN_PNG)
        elif decision.selected_backend == BACKEND_QT3D_LIGHTWEIGHT:
            cascade = (BACKEND_QT3D_LIGHTWEIGHT, BACKEND_OFFSCREEN_PNG)
        else:
            cascade = (BACKEND_OFFSCREEN_PNG,)

        actual_backend = BACKEND_OFFSCREEN_PNG
        actual_reason = decision.reason
        fallback_used = decision.fallback_triggered

        self._teardown_active_backend()

        for candidate in cascade:
            try:
                if candidate == BACKEND_PYVISTA_VTK:
                    self._init_pyvista_backend()
                elif candidate == BACKEND_QT3D_LIGHTWEIGHT:
                    self._init_qt3d_backend()
                else:
                    self._init_software_png_backend()
                actual_backend = candidate
                break
            except Exception as exc:
                self._teardown_active_backend()
                fallback_used = True
                actual_reason = f"{candidate} init failed ({type(exc).__name__}: {exc}); fell back"
                continue

        self._decision = ViewportBackendDecision(
            selected_backend=actual_backend,
            requested_backend=decision.requested_backend,
            fallback_triggered=fallback_used,
            reason=actual_reason,
            host_ram_pct=decision.host_ram_pct,
            process_rss_mb=decision.process_rss_mb,
            process_ram_pct=decision.process_ram_pct,
            ram_limit_pct=decision.ram_limit_pct,
            decimation_stride=decision.decimation_stride,
            environment=decision.environment,
        )

        # Update UI indicators cleanly
        combo_target = decision.requested_backend
        combo_idx = self._backend_combo.findData(combo_target)
        if combo_idx >= 0:
            with QtCore.QSignalBlocker(self._backend_combo):
                self._backend_combo.setCurrentIndex(combo_idx)
        pill_txt = (
            f"Active: {actual_backend} | RAM {self._decision.host_ram_pct:.1f}%/{self._ram_limit_pct:.0f}%"
        )
        self._backend_pill.setText(pill_txt)
        self._backend_pill.setToolTip(pill_txt)
        pal = get_palette(self._theme_name)
        if fallback_used:
            fb_txt = f"[FALLBACK] {actual_reason}"
            self._fallback_lbl.setText(fb_txt)
            self._fallback_lbl.setToolTip(fb_txt)
            self._fallback_lbl.setStyleSheet(f"color: {pal.warn_fg}; font-size: 11px; font-weight: 600;")
        else:
            self._fallback_lbl.setText(actual_reason)
            self._fallback_lbl.setToolTip(actual_reason)
            self._fallback_lbl.setStyleSheet(f"color: {pal.pass_fg}; font-size: 11px; font-weight: 600;")

        self._refresh_active_scene()
        self.backend_changed.emit(actual_backend, actual_reason)
        return self._decision

    def _init_pyvista_backend(self) -> None:
        """Lazily import PyVista/VTK ONLY when pyvista_vtk_embedded_qt is selected."""
        os.environ.setdefault("QT_API", "pyside6")
        import pyvista as pv  # noqa: F401
        from pyvistaqt import QtInteractor

        interactor = QtInteractor(self._viewport_host)
        interactor.set_background(get_palette(self._theme_name).bg_canvas)
        self._pyvista_interactor = interactor
        self._pyvista_camera_initialized = False
        self._active_widget = interactor
        self._viewport_layout.addWidget(interactor)

    def _init_qt3d_backend(self) -> None:
        """Lazily import PySide6.Qt3D lightweight fallback (~13-25 MB RSS, zero VTK DLLs).

        Builds in-memory `QGeometry`/`QBuffer` vertex+normal buffers synchronously from
        our pre-parsed NumPy STL arrays — avoiding Qt3D's async `QMesh` file-loader teardown
        races AND enabling live 3D cutaway/section clipping + RAM-guard decimation.
        """
        from PySide6 import Qt3DCore, Qt3DExtras, Qt3DRender

        q3d_core = Qt3DCore.Qt3DCore
        q3d_render = Qt3DRender.Qt3DRender
        q3d_extras = Qt3DExtras.Qt3DExtras

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self._viewport_host)

        view = q3d_extras.Qt3DWindow()
        view.defaultFrameGraph().setClearColor(QtGui.QColor(get_palette(self._theme_name).bg_canvas))

        root_entity = q3d_core.QEntity()
        camera = view.camera()
        camera.lens().setPerspectiveProjection(40.0, 16.0 / 9.0, 1.0, 4000.0)
        camera.setPosition(QtGui.QVector3D(360.0, 220.0, 320.0))
        camera.setViewCenter(QtGui.QVector3D(0.0, 0.0, 0.0))

        cam_ctrl = q3d_extras.QOrbitCameraController(root_entity)
        cam_ctrl.setLinearSpeed(150.0)
        cam_ctrl.setLookSpeed(180.0)
        cam_ctrl.setCamera(camera)

        # Key + Fill directional lights so QPhongMaterial renders crisp 3D metallic shading
        key_light_ent = q3d_core.QEntity(root_entity)
        key_light = q3d_render.QDirectionalLight(key_light_ent)
        key_light.setColor(QtGui.QColor("#ffffff"))
        key_light.setIntensity(0.95)
        key_light.setWorldDirection(QtGui.QVector3D(-0.4, -0.7, -0.6))
        key_light_ent.addComponent(key_light)

        fill_light_ent = q3d_core.QEntity(root_entity)
        fill_light = q3d_render.QDirectionalLight(fill_light_ent)
        fill_light.setColor(QtGui.QColor("#cbd5e1"))
        fill_light.setIntensity(0.45)
        fill_light.setWorldDirection(QtGui.QVector3D(0.6, 0.4, 0.5))
        fill_light_ent.addComponent(fill_light)

        def _make_mesh_entity(parent_ent, color_hex: str, ambient_darker: int = 160):
            ent = q3d_core.QEntity(parent_ent)
            geom = q3d_core.QGeometry(ent)
            vbuf = q3d_core.QBuffer(geom)

            pos_attr = q3d_core.QAttribute(geom)
            pos_attr.setName(q3d_core.QAttribute.defaultPositionAttributeName())
            pos_attr.setVertexBaseType(q3d_core.QAttribute.VertexBaseType.Float)
            pos_attr.setVertexSize(3)
            pos_attr.setAttributeType(q3d_core.QAttribute.AttributeType.VertexAttribute)
            pos_attr.setBuffer(vbuf)
            pos_attr.setByteStride(24)
            pos_attr.setByteOffset(0)
            geom.addAttribute(pos_attr)

            nrm_attr = q3d_core.QAttribute(geom)
            nrm_attr.setName(q3d_core.QAttribute.defaultNormalAttributeName())
            nrm_attr.setVertexBaseType(q3d_core.QAttribute.VertexBaseType.Float)
            nrm_attr.setVertexSize(3)
            nrm_attr.setAttributeType(q3d_core.QAttribute.AttributeType.VertexAttribute)
            nrm_attr.setBuffer(vbuf)
            nrm_attr.setByteStride(24)
            nrm_attr.setByteOffset(12)
            geom.addAttribute(nrm_attr)

            rend = q3d_render.QGeometryRenderer(ent)
            rend.setGeometry(geom)
            rend.setPrimitiveType(q3d_render.QGeometryRenderer.PrimitiveType.Triangles)

            mat = q3d_extras.QPhongMaterial(ent)
            mat.setDiffuse(QtGui.QColor(color_hex))
            mat.setAmbient(QtGui.QColor(color_hex).darker(ambient_darker))

            ent.addComponent(rend)
            ent.addComponent(mat)
            return ent, (vbuf, pos_attr, nrm_attr, rend)

        self._qt3d_entities = {}
        self._qt3d_renderers = {}
        for pid, _, color, _ in ENGINE_STL_SPECS:
            ent, rtuple = _make_mesh_entity(root_entity, color, ambient_darker=160)
            ent.setEnabled(self._visible_parts.get(pid, False))
            self._qt3d_entities[pid] = ent
            self._qt3d_renderers[pid] = rtuple

        # Dedicated bright-red DfAM <45 deg overhang overlay entity in 3D Qt3D view
        ov_ent, ov_rtuple = _make_mesh_entity(root_entity, "#ef4444", ambient_darker=115)
        ov_ent.setEnabled(False)
        self._qt3d_overhang_entity = ov_ent
        self._qt3d_overhang_renderer = ov_rtuple

        view.setRootEntity(root_entity)
        self._qt3d_window = view
        self._qt3d_root_entity = root_entity

        app = QtWidgets.QApplication.instance()
        qpa_name = (
            app.platformName().lower()
            if app is not None
            else os.environ.get("QT_QPA_PLATFORM", "").lower()
        )
        if qpa_name in ("offscreen", "minimal"):
            # Under headless Qt QPA plugins there is no native OpenGL/RHI swapchain HWND;
            # exposing Qt3DWindow via createWindowContainer triggers an access violation in Qt63DRender
            # on subsequent processEvents() ticks. Keep the full Qt3D scene graph live unexposed and
            # present the synchronized software section view cleanly.
            self._qt3d_window_embedded = False
            placeholder = QtWidgets.QLabel(
                "Qt3D Lightweight Scene Graph Active (headless QPA — native RHI surface unexposed)",
                splitter,
            )
            placeholder.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            placeholder.setMinimumHeight(80)
            pal = get_palette(self._theme_name)
            placeholder.setStyleSheet(
                f"background-color: {pal.bg_canvas_inner}; color: {pal.text_muted}; border: 1px solid {pal.border}; font-size: 11px;"
            )
            self._qt3d_placeholder = placeholder
            splitter.addWidget(placeholder)
        else:
            self._qt3d_window_embedded = True
            container = QtWidgets.QWidget.createWindowContainer(view, splitter)
            container.setMinimumHeight(200)
            splitter.addWidget(container)

        # Synchronized software section strip so meridional / axial slices & overhang <45° stay exact
        sec_canvas = _InteractiveSoftwareCanvas(compact_section_only=True, parent=splitter)
        sec_canvas.set_theme(self._theme_name)
        self._qt3d_section_canvas = sec_canvas
        splitter.addWidget(sec_canvas)
        splitter.setSizes([280, 190])

        self._active_widget = splitter
        self._viewport_layout.addWidget(splitter)

    def _refresh_qt3d_scene(self, decimation_stride: int) -> None:
        """Update interleaved vertex+normal Qt3D buffers for current cutaway/section, decimation, and DfAM overhang."""
        overhang_chunks: List[np.ndarray] = []
        for pid, ent in self._qt3d_entities.items():
            vis = self._visible_parts.get(pid, True)
            if pid not in self._parts:
                ent.setEnabled(False)
                continue
            part = self._parts[pid]
            vbuf, pos_attr, nrm_attr, rend = self._qt3d_renderers[pid]
            if not vis:
                ent.setEnabled(False)
                continue

            keep = _section_triangle_mask(part, self._section_mode, self._z_slice_mm)
            idx = np.flatnonzero(keep)
            if idx.size == 0:
                ent.setEnabled(False)
                continue
            if decimation_stride > 1 and idx.size > decimation_stride:
                idx = idx[::decimation_stride]

            tris = part.triangles[idx].copy()
            tris[:, :, 2] += EXPLODE_Z_OFFSET_MM.get(pid, 0.0) * self._explode_factor * part.explode_scale - self._z_center_mm
            n_tris = tris.shape[0]
            n_verts = n_tris * 3
            nrms = np.repeat(part.normals[idx], 3, axis=0)
            interleaved = np.empty((n_verts, 6), dtype=np.float32)
            interleaved[:, :3] = tris.reshape(n_verts, 3)
            interleaved[:, 3:] = nrms

            vbuf.setData(QtCore.QByteArray(interleaved.tobytes()))
            pos_attr.setCount(n_verts)
            nrm_attr.setCount(n_verts)
            rend.setVertexCount(n_verts)
            ent.setEnabled(True)

            if self._highlight_overhang:
                ov_sel = part.overhang_mask[idx]
                if np.any(ov_sel):
                    ov_tris = tris[ov_sel].copy()
                    ov_nrm_tri = part.normals[idx][ov_sel]
                    # Nudge +0.20 mm along outward normal to avoid z-fighting against base part mesh
                    ov_tris += 0.20 * ov_nrm_tri[:, None, :]
                    ov_n_verts = ov_tris.shape[0] * 3
                    ov_inter = np.empty((ov_n_verts, 6), dtype=np.float32)
                    ov_inter[:, :3] = ov_tris.reshape(ov_n_verts, 3)
                    ov_inter[:, 3:] = np.repeat(ov_nrm_tri, 3, axis=0)
                    overhang_chunks.append(ov_inter)

        if self._qt3d_overhang_entity is not None and self._qt3d_overhang_renderer is not None:
            ov_vbuf, ov_pos, ov_nrm, ov_rend = self._qt3d_overhang_renderer
            if self._highlight_overhang and overhang_chunks:
                merged_ov = np.concatenate(overhang_chunks, axis=0)
                ov_count = int(merged_ov.shape[0])
                ov_vbuf.setData(QtCore.QByteArray(merged_ov.tobytes()))
                ov_pos.setCount(ov_count)
                ov_nrm.setCount(ov_count)
                ov_rend.setVertexCount(ov_count)
                self._qt3d_overhang_entity.setEnabled(True)
            else:
                self._qt3d_overhang_entity.setEnabled(False)

    def _init_software_png_backend(self) -> None:
        canvas = _InteractiveSoftwareCanvas(compact_section_only=False, parent=self._viewport_host)
        canvas.set_theme(self._theme_name)
        self._software_canvas = canvas
        self._active_widget = canvas
        self._viewport_layout.addWidget(canvas)

    def _hud_lines(self) -> Tuple[str, ...]:
        dec = self._decision
        backend = dec.selected_backend if dec else "init"
        stride = dec.decimation_stride if dec else 1
        vis_cnt = sum(1 for v in self._visible_parts.values() if v)
        scale_note = (
            f"Scale {self._visual_scale_ratio:.2f}x vs JE-180 STL (preview)"
            if abs(self._visual_scale_ratio - 1.0) > 0.01
            else "1:1 JE-180 Golden STL Geometry (OD 220 mm x L 388 mm)"
        )
        if self.geometry_source == "parametric":
            scale_note = "1:1 mm | " + (self.geometry_sha256 or "ERROR")[:12]
        return (
            f"{self._state_hud_line} | Parts: {vis_cnt}/{len(self._parts)}",
            f"Backend: {backend} (stride={stride}x) | {scale_note}",
        )

    def _refresh_active_scene(self) -> None:
        dec = self._decision
        stride = dec.decimation_stride if dec else 1
        hud = self._hud_lines()

        if self._pyvista_interactor is not None:
            self._refresh_pyvista_scene(stride)
        if self._qt3d_entities:
            self._refresh_qt3d_scene(stride)
        if self._qt3d_section_canvas is not None:
            self._qt3d_section_canvas.configure_scene(
                self._parts,
                self._visible_parts,
                section_mode=self._section_mode,
                z_slice_mm=self._z_slice_mm,
                highlight_overhang=self._highlight_overhang,
                explode_factor=self._explode_factor,
                decimation_stride=stride,
                hud_lines=hud,
            )
        if self._software_canvas is not None:
            self._software_canvas.configure_scene(
                self._parts,
                self._visible_parts,
                section_mode=self._section_mode,
                z_slice_mm=self._z_slice_mm,
                highlight_overhang=self._highlight_overhang,
                explode_factor=self._explode_factor,
                decimation_stride=stride,
                hud_lines=hud,
            )

    def _refresh_pyvista_scene(self, decimation_stride: int) -> None:
        import pyvista as pv

        plotter = self._pyvista_interactor
        plotter.clear()
        for pid, part in self._parts.items():
            if not self._visible_parts.get(pid, True):
                continue
            keep = _section_triangle_mask(part, self._section_mode, self._z_slice_mm)
            idx = np.flatnonzero(keep)
            if idx.size == 0:
                continue
            if decimation_stride > 1 and idx.size > decimation_stride:
                idx = idx[::decimation_stride]

            tris = part.triangles[idx].copy()
            tris[:, :, 2] += EXPLODE_Z_OFFSET_MM.get(pid, 0.0) * self._explode_factor * part.explode_scale - self._z_center_mm
            n = tris.shape[0]
            points = tris.reshape(-1, 3)
            faces = np.empty((n, 4), dtype=np.int64)
            faces[:, 0] = 3
            faces[:, 1] = np.arange(0, 3 * n, 3, dtype=np.int64)
            faces[:, 2] = faces[:, 1] + 1
            faces[:, 3] = faces[:, 1] + 2
            mesh = pv.PolyData(points, faces.ravel())

            if self._highlight_overhang and np.any(part.overhang_mask[idx]):
                qcol = QtGui.QColor(part.color_hex)
                colors = np.tile(
                    np.array([qcol.red(), qcol.green(), qcol.blue()], dtype=np.uint8),
                    (n, 1),
                )
                colors[part.overhang_mask[idx]] = np.array([239, 68, 68], dtype=np.uint8)
                mesh.cell_data["rgb"] = colors
                plotter.add_mesh(mesh, scalars="rgb", rgb=True, smooth_shading=False, name=pid)
            else:
                plotter.add_mesh(mesh, color=part.color_hex, smooth_shading=False, name=pid)
        if not self._pyvista_camera_initialized:
            plotter.reset_camera()
            self._pyvista_camera_initialized = True
        plotter.render()

    def set_section_mode(self, mode: str) -> None:
        valid = {k for k, _ in SECTION_MODES}
        if mode not in valid:
            raise ValueError(f"Invalid section mode {mode!r}; expected one of {sorted(valid)}")
        self._section_mode = mode
        idx = self._section_combo.findData(mode)
        if idx >= 0:
            with QtCore.QSignalBlocker(self._section_combo):
                self._section_combo.setCurrentIndex(idx)
        self._refresh_active_scene()

    def set_axial_slice_mm(self, z_mm: float, *, activate_axial_mode: bool = True) -> None:
        clamped = max(float(self._z_slider_min), min(float(self._z_slider_max), float(z_mm)))
        self._z_slice_mm = clamped
        self._z_lbl.setText(f"Axial Z-Cut: {clamped:.0f} mm")
        with QtCore.QSignalBlocker(self._z_slider):
            self._z_slider.setValue(int(round(clamped)))
        if activate_axial_mode and self._section_mode != "axial_z_slice":
            self._section_mode = "axial_z_slice"
            idx = self._section_combo.findData("axial_z_slice")
            if idx >= 0:
                with QtCore.QSignalBlocker(self._section_combo):
                    self._section_combo.setCurrentIndex(idx)
        self._refresh_active_scene()

    def set_overhang_highlight(self, enabled: bool) -> None:
        self._highlight_overhang = bool(enabled)
        with QtCore.QSignalBlocker(self._overhang_chk):
            self._overhang_chk.setChecked(self._highlight_overhang)
        self._refresh_active_scene()

    def set_part_visible(self, part_id: str, visible: bool) -> None:
        if part_id not in self._parts:
            return
        self._visible_parts[part_id] = bool(visible)
        if part_id in self._part_checkboxes:
            with QtCore.QSignalBlocker(self._part_checkboxes[part_id]):
                self._part_checkboxes[part_id].setChecked(bool(visible))
        self._refresh_active_scene()

    @property
    def explode_factor(self) -> float:
        return self._explode_factor

    @property
    def webgl_explainer_button(self) -> QtWidgets.QPushButton:
        return self._webgl_explainer_btn

    @property
    def is_webgl_embedded_active(self) -> bool:
        return self._webgl_embedded_active

    @property
    def is_webgl_loaded(self) -> bool:
        return self._webgl_view is not None

    def show_native_viewport(self) -> None:
        """Switch back to Native STL viewport (retains cached WebGL view unless unloaded)."""
        self._webgl_embedded_active = False
        self._mode_stack.setCurrentIndex(0)

    def _ensure_webgl_view_created(
        self,
        *,
        allow_offscreen_webengine: bool = False,
        target_parent: Optional[QtWidgets.QWidget] = None,
        target_layout: Optional[QtWidgets.QLayout] = None,
    ) -> bool:
        """Lazily import PySide6.QtWebEngineWidgets ONLY on explicit user activation (0 MB at startup)."""
        if self._webgl_view is not None:
            return True

        app = QtWidgets.QApplication.instance()
        qpa_name = (
            app.platformName().lower()
            if app is not None
            else os.environ.get("QT_QPA_PLATFORM", "").lower()
        )
        if qpa_name in ("offscreen", "minimal") and not allow_offscreen_webengine:
            self._webgl_status_lbl.setText("WebGL2 headless QPA mode (HTML exported; native GPU surface unexposed)")
            return False

        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--enable-webgl --ignore-gpu-blocklist")
        from PySide6.QtWebEngineCore import QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView

        host_parent = target_parent if target_parent is not None else self._webgl_host
        host_layout = target_layout if target_layout is not None else self._webgl_host_layout

        view = QWebEngineView(host_parent)
        settings = view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        view.loadFinished.connect(self._on_webgl_load_finished)
        host_layout.addWidget(view)
        self._webgl_view = view
        self._webgl_loaded = False
        return True

    def _on_webgl_load_finished(self, ok: bool) -> None:
        if (self._webgl_view is None or self._geometry_stage != "hot" or
                (self.sender() is not None and self.sender() is not self._webgl_view)):
            return
        self._webgl_loaded = bool(ok)
        if ok:
            self._sync_webgl_theme()
            self._sync_webgl_live_state()
            if self._webgl_loaded:
                self._webgl_view.show()
        else:
            self._webgl_status_lbl.setText("WebGL2 load failed — dùng nút ↗ Trình duyệt")

    def _sync_webgl_theme(self) -> None:
        if self._webgl_view is None or not self._webgl_loaded:
            return
        is_light = "true" if self._theme_name == THEME_LIGHT_MODERN else "false"
        self._webgl_view.page().runJavaScript(
            f"window.__TURBOJET_EXPLAINER__ && window.__TURBOJET_EXPLAINER__.setTheme({is_light});"
        )

    def _load_webgl_mesh(self, path, *, exported_sha=None):
        self._webgl_loaded = False
        self._webgl_html_path = path
        self._webgl_geometry_sha256 = exported_sha if exported_sha is not None else self._exported_webgl_sha
        url = QtCore.QUrl.fromLocalFile(str(path))
        if self._webgl_geometry_sha256:
            url.setQuery("geometry=" + self._webgl_geometry_sha256)
        self._webgl_view.load(url)

    def _sync_webgl_live_state(self) -> None:
        if self._geometry_stage != "hot":
            return
        if self._webgl_view is None or not self._webgl_loaded or self._current_state is None:
            return
        from turbojet_studio.reports.explainer_3d_webgl import build_explainer_live_delta

        delta = build_explainer_live_delta(
            self._current_state, gate_report=self._current_gate_report,
            previous_geometry_sha256=self._webgl_geometry_sha256)
        if delta["requires_mesh_reload"]:
            self._webgl_view.hide()
            self._load_webgl_mesh(self.export_webgl_explainer(open_browser=False),
                                  exported_sha=delta["geometry_sha256"])
            return
        delta_js = json.dumps(delta, separators=(",", ":"), ensure_ascii=False)
        self._webgl_view.page().runJavaScript(
            f"window.__TURBOJET_EXPLAINER__ && window.__TURBOJET_EXPLAINER__.applyLiveDelta({delta_js});"
        )
        self._webgl_status_lbl.setText(
            f"WebGL2 Live · F={delta['telemetry']['F_net_N']:.0f} N | "
            f"PR={delta['telemetry']['PR_c']:.2f} | Tt4={delta['telemetry']['Tt4_K']:.0f} K"
        )

    def activate_webgl_embedded(self, *, allow_offscreen_webengine: bool = False) -> Path:
        """Switch Tab 3D Viewport to lazy-loaded in-app Interactive WebGL2 Explainer."""
        out_p = self.export_webgl_explainer(open_browser=False)
        self._webgl_html_path = out_p
        self._webgl_embedded_active = True
        self._mode_stack.setCurrentIndex(1)

        if self._webgl_popout_dialog is not None and self._webgl_popout_dialog.isVisible():
            self._dock_webgl_back_from_popout()

        if self._ensure_webgl_view_created(allow_offscreen_webengine=allow_offscreen_webengine):
            if not self._webgl_loaded:
                self._webgl_status_lbl.setText("Đang nạp WebGL2 trong App...")
                self._load_webgl_mesh(out_p)
            else:
                self._sync_webgl_theme()
                self._sync_webgl_live_state()
        return out_p

    def _bring_main_window_to_front(self) -> None:
        win = self.window()
        if win is not None and win is not self._webgl_popout_dialog:
            win.show()
            win.raise_()
            win.activateWindow()

    def _ensure_popout_window_created(self) -> _WebGLPopoutWindow:
        if self._webgl_popout_dialog is None:
            dlg = _WebGLPopoutWindow(
                on_return_to_tab=self._return_from_popout_to_tab,
                on_return_to_native=self._return_from_popout_to_native,
                on_unload_ram=self._return_from_popout_and_unload,
                on_open_browser=self._on_open_webgl_in_browser,
            )
            dlg.apply_palette(self._theme_name)
            self._webgl_popout_dialog = dlg
            self._webgl_popout_layout = dlg.body_layout
        return self._webgl_popout_dialog

    def open_webgl_popout_window(self) -> Optional[_WebGLPopoutWindow]:
        """Open independent wide 3D Explainer window (0 MB extra RAM; closing NEVER closes main app)."""
        out_p = self.export_webgl_explainer(open_browser=False)
        self._webgl_html_path = out_p
        dlg = self._ensure_popout_window_created()

        if not self._ensure_webgl_view_created(
            allow_offscreen_webengine=False,
            target_parent=dlg.body_host,
            target_layout=dlg.body_layout,
        ):
            return None

        if self._webgl_view.parent() is not dlg.body_host:
            self._webgl_host_layout.removeWidget(self._webgl_view)
            self._webgl_view.setParent(dlg.body_host)
            dlg.body_layout.addWidget(self._webgl_view)
        self._webgl_view.show()
        if self._webgl_popout_placeholder is not None:
            self._webgl_popout_placeholder.setVisible(True)

        if not self._webgl_loaded:
            self._load_webgl_mesh(out_p)
        else:
            self._sync_webgl_theme()
            self._sync_webgl_live_state()

        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _dock_webgl_back_from_popout(self) -> None:
        if self._webgl_popout_placeholder is not None:
            self._webgl_popout_placeholder.setVisible(False)
        if self._webgl_view is not None and self._webgl_popout_layout is not None:
            if self._webgl_view.parent() is not self._webgl_host:
                self._webgl_popout_layout.removeWidget(self._webgl_view)
                self._webgl_view.setParent(self._webgl_host)
                self._webgl_host_layout.addWidget(self._webgl_view)
                self._webgl_view.show()
        if self._webgl_popout_dialog is not None and self._webgl_popout_dialog.isVisible():
            self._webgl_popout_dialog.hide()

    def _return_from_popout_to_tab(self) -> None:
        self._dock_webgl_back_from_popout()
        self._bring_main_window_to_front()

    def _return_from_popout_to_native(self) -> None:
        self._dock_webgl_back_from_popout()
        self.show_native_viewport()
        self._bring_main_window_to_front()

    def _return_from_popout_and_unload(self) -> None:
        self.unload_webgl_embedded()
        self._bring_main_window_to_front()

    def unload_webgl_embedded(self) -> None:
        """Dispose embedded QWebEngineView and popout window to reclaim ~200 MB Chromium RAM."""
        if self._webgl_view is not None:
            try:
                self._webgl_view.stop()
                if self._webgl_popout_layout is not None:
                    self._webgl_popout_layout.removeWidget(self._webgl_view)
                self._webgl_host_layout.removeWidget(self._webgl_view)
                self._webgl_view.setParent(None)
                self._webgl_view.deleteLater()
            except Exception:
                pass
            self._webgl_view = None
        if self._webgl_popout_dialog is not None:
            try:
                self._webgl_popout_dialog._allow_destroy = True
                self._webgl_popout_dialog.close()
                self._webgl_popout_dialog.deleteLater()
            except Exception:
                pass
            self._webgl_popout_dialog = None
            self._webgl_popout_layout = None
        self._webgl_loaded = False
        self._webgl_embedded_active = False
        if self._webgl_popout_placeholder is not None:
            self._webgl_popout_placeholder.setVisible(False)
        self._mode_stack.setCurrentIndex(0)
        self._fallback_lbl.setText("WebGL2 đã giải phóng RAM — đang dùng Native STL")

    def set_explode_factor(self, factor: float) -> None:
        clamped = max(0.0, min(1.0, float(factor)))
        pct = int(round(clamped * 100.0))
        self._explode_factor = clamped
        self._explode_lbl.setText(f"Explode: {pct}%")
        with QtCore.QSignalBlocker(self._explode_slider):
            self._explode_slider.setValue(pct)
        self._refresh_active_scene()

    def update_gate_report(self, gate_report: Optional[Any]) -> None:
        self._current_gate_report = gate_report
        if self._webgl_view is not None and self._webgl_loaded:
            self._sync_webgl_live_state()

    def showEvent(self, event):
        self._ensure_initial_parts()
        super().showEvent(event)

    def _ensure_initial_parts(self):
        # A new widget may receive a blank design before its first paint.
        if self.geometry_source is None and self._current_state is None:
            self._load_legacy()

    def _load_legacy(self):
        self.geometry_source = "legacy_stl"
        self.geometry_sha256 = None
        self.is_preview_only = True
        self._install_parts(LegacySTLProvider(self._repo_root).viewport_parts())

    def _install_parts(self, parts):
        self._parts = parts
        self._visible_parts = {k: self._visible_parts.get(k, True) for k in parts}
        self._z_min_mm = min((x.z_min_mm for x in parts.values()), default=0.)
        self._z_max_mm = max((x.z_max_mm for x in parts.values()), default=388.)
        self._z_center_mm = (self._z_min_mm+self._z_max_mm)/2
        self._z_slider_min = math.floor(self._z_min_mm) + (0 if self.geometry_sha256 else 20)
        self._z_slider_max = math.ceil(self._z_max_mm)+2
        with QtCore.QSignalBlocker(self._z_slider):
            self._z_slider.setRange(self._z_slider_min, self._z_slider_max)
            self._z_slider.setValue(self._z_slider_max)
        self._z_slice_mm = float(self._z_slider_max)
        self._z_lbl.setText(f"Axial Z-Cut: {self._z_slider_max} mm")
        self._parts_panel.setTitle(f"Solids ({len(parts)}/8)")
        for key, box in self._part_checkboxes.items():
            part = parts.get(key)
            with QtCore.QSignalBlocker(box):
                box.setEnabled(bool(part))
                box.setChecked(self._visible_parts.get(key, False))
                text = (f"{part.display_name.split('(')[0]}\n  {part.triangle_count:,}t | <45°:{part.overhang_lt45_pct:.1f}%"
                        if part else "Unavailable")
                box.setText(text)
                box.setToolTip(text)
        self._tot_lbl.setText(f"{sum(x.triangle_count for x in parts.values()):,} tris ({self.geometry_source})")
        self._tot_lbl.setToolTip(self._tot_lbl.text())
        self._pyvista_camera_initialized = False
        self._refresh_active_scene()

    def show_geometry_issues(self):
        from .geometry_issues_dialog import GeometryIssuesDialog
        dialog = GeometryIssuesDialog(self._current_state, self)
        dialog.exec()
        dialog.deleteLater()

    @property
    def geometry_stage(self) -> str:
        return self._geometry_stage

    @property
    def geometry_stage_combo(self) -> QtWidgets.QComboBox:
        return self._geom_stage_combo

    def set_geometry_stage(self, stage: str) -> None:
        if stage not in ("hot", "cold", "manufacturing"):
            raise ValueError(f"Invalid geometry stage {stage!r}")
        previous = self._geometry_stage
        self._geometry_stage = stage
        try:
            if self._current_state is not None and is_blank(self._current_state):
                self._apply_parametric(self._current_state)
            if stage != "hot" and (self._webgl_embedded_active or self._webgl_view is not None):
                self.unload_webgl_embedded()
        except Exception as exc:
            self._geometry_stage = previous
            self._geometry_badge.setText(f"{previous.upper()} · Stage unavailable")
            self._geometry_badge.setToolTip(str(exc))
            raise
        finally:
            with QtCore.QSignalBlocker(self._geom_stage_combo):
                self._geom_stage_combo.setCurrentIndex(self._geom_stage_combo.findData(self._geometry_stage))

    def _on_geometry_stage_changed(self, idx: int) -> None:
        try:
            self.set_geometry_stage(str(self._geom_stage_combo.itemData(idx) or "hot"))
        except Exception:
            return  # The badge exposes the failure. Never propagate through a Qt slot.

    def _apply_parametric(self, state):
        blockers = ()
        if self._geometry_stage in ("cold", "manufacturing"):
            from ..manufacturing.hot_cold_geometry import build_geometry_chain
            inputs = (id(self._geometry_graph), id(self._catalog))
            if self._chain_inputs != inputs or self._cached_chain is None:
                self._cached_chain = build_geometry_chain(state, graph=self._geometry_graph,
                                                           catalog_repository=self._catalog)
                self._chain_inputs = inputs
            blockers = self._cached_chain.blockers
            rev = self._cached_chain.cold if self._geometry_stage == "cold" else self._cached_chain.manufacturing
            assembly = rev.assembly
            stage_tag = self._geometry_stage.upper()
        else:
            assembly = parametric_provider.get(state, graph=self._geometry_graph)
            stage_tag = "HOT PREVIEW"
        self.is_preview_only = assembly.is_preview_only
        status = "PREVIEW ONLY" if self.is_preview_only else "Preview"
        self._state_hud_line = (
            f"{status} [{stage_tag}] | F={state['F_net_N']:.1f} N | "
            f"{len(assembly.validation.interference_warnings)} interference"
        )
        count = len(assembly.validation.interference_warnings)
        self._geometry_badge.setText(f"{status} ({stage_tag})  ·  INTERFERENCE {count}  ·  Details…")
        if blockers:
            self._geometry_badge.setText(f"{stage_tag} · {len(blockers)} manufacturing blockers")
        self._geometry_badge.setToolTip("\n".join((*blockers, *assembly.validation.blocking_reasons)))
        if self.geometry_sha256 == assembly.geometry_sha256:
            for canvas in (self._software_canvas, self._qt3d_section_canvas):
                if canvas is not None:
                    canvas.set_hud_lines(self._hud_lines())
            return
        parts = {}
        for key, block in assembly.viewport_parts().items():
            tri = block.triangles_mm
            parts[key] = STLPartMesh(
                key, block.display_name, block.color_hex, block.is_static_monolith, None,
                tri, block.normals, tri.mean(axis=1), overhang_mask(tri, block.normals),
                block.overhang_lt45_pct, block.bounds_mm[0][2], block.bounds_mm[1][2],
                assembly.station_layout.total_length_mm/388.)
        self.geometry_sha256 = assembly.geometry_sha256
        self._install_parts(parts)

    def update_from_state(self, state: DesignState, *, gate_report: Optional[Any] = None) -> None:
        if self._current_state is not state:
            self._cached_chain = self._chain_inputs = None
        self._current_state = state
        blank_flag = is_blank(state)
        self._geometry_badge.setVisible(blank_flag)
        self._geom_stage_combo.setVisible(blank_flag)
        if not blank_flag:
            self._cached_chain = None
            if self._geometry_stage != "hot":
                self._geometry_stage = "hot"
                with QtCore.QSignalBlocker(self._geom_stage_combo):
                    self._geom_stage_combo.setCurrentIndex(0)
        if blank_flag:
            self.geometry_source = "parametric"
            self._current_gate_report = gate_report
            self._visual_scale_ratio = 1.
            try:
                self._apply_parametric(state)
                self._sync_webgl_live_state()
            except Exception as exc:
                self.geometry_sha256 = None
                self.is_preview_only = True
                self._state_hud_line = f"PREVIEW ERROR | {exc}"
                if self._webgl_view is not None:
                    self.unload_webgl_embedded()
                self._install_parts({})
                self._geometry_badge.setText("PREVIEW ONLY  ·  Geometry unavailable…")
                self._geometry_badge.setToolTip(str(exc))
            return
        if self.geometry_source != "legacy_stl":
            self._load_legacy()
        if gate_report is not None:
            self._current_gate_report = gate_report
        if self._webgl_view is not None and self._webgl_loaded:
            self._sync_webgl_live_state()
        d2_m = float(state["D2_imp_m"])
        f_net = float(state["F_net_N"])
        od_mm = float(state["OD_max_m"]) * 1000.0
        new_scale = d2_m / 0.158
        new_hud_line = (
            f"F={f_net:.1f} N | OD_max={od_mm:.0f} mm | D2={d2_m*1000.0:.1f} mm | "
            f"N={float(state['N_des_rpm']):,.0f} rpm"
        )
        if new_hud_line == self._state_hud_line and abs(new_scale - self._visual_scale_ratio) < 1e-9:
            return
        self._visual_scale_ratio = new_scale
        self._state_hud_line = new_hud_line
        hud = self._hud_lines()
        if self._qt3d_section_canvas is not None:
            self._qt3d_section_canvas.set_hud_lines(hud)
        if self._software_canvas is not None:
            self._software_canvas.set_hud_lines(hud)

    def export_webgl_explainer(
        self,
        output_path: Optional[Path] = None,
        *,
        open_browser: bool = True,
        gate_report: Optional[Any] = None,
    ) -> Path:
        """Export self-contained offline WebGL2 3D Explainer HTML from live DesignState."""
        from turbojet_studio.reports.explainer_3d_webgl import export_interactive_3d_explainer_html

        state = self._current_state
        if state is None:
            from turbojet_studio.core.master_graph_loader import load_master_graph

            state = DesignState.from_master_graph_golden(load_master_graph(self._repo_root))
        out_p = (
            Path(output_path).resolve()
            if output_path is not None
            else (self._repo_root / "debug_output" / "interactive_3d" / "turbojet_3d_explainer.html")
        )
        if self._geometry_stage != "hot":
            self.set_geometry_stage("hot")
        self._exported_webgl_sha = parametric_provider.get(state).geometry_sha256 if is_blank(state) else None
        written = export_interactive_3d_explainer_html(
            state,
            out_p,
            gate_report=gate_report if gate_report is not None else self._current_gate_report,
            repo_root=self._repo_root,
        )
        if open_browser:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(written)))
        return written

    def render_multiview_png(self, width: int = 920, height: int = 520) -> bytes:
        """Render a deterministic PNG snapshot (bytes) of the 8 STL solids + current section."""
        stride = self._decision.decimation_stride if self._decision else 1
        self._ensure_initial_parts()
        img = render_software_multiview_image(
            self._parts,
            self._visible_parts,
            width=width,
            height=height,
            section_mode=self._section_mode,
            z_slice_mm=self._z_slice_mm,
            highlight_overhang=self._highlight_overhang,
            explode_factor=self._explode_factor,
            decimation_stride=stride,
            hud_lines=self._hud_lines(),
            compact_section_only=False,
        )
        buf = QtCore.QBuffer()
        buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    def _on_backend_combo_changed(self, idx: int) -> None:
        req = str(self._backend_combo.itemData(idx) or "auto")
        self.set_backend(req)

    def _on_section_changed(self, idx: int) -> None:
        key = str(self._section_combo.itemData(idx) or "quarter_cutaway")
        self._section_mode = key
        self._refresh_active_scene()

    def _on_z_slider_changed(self, val: int) -> None:
        self._z_slice_mm = float(val)
        self._z_lbl.setText(f"Axial Z-Cut: {val} mm")
        if self._section_mode != "axial_z_slice":
            self.set_section_mode("axial_z_slice")
        else:
            self._refresh_active_scene()

    def _on_explode_slider_changed(self, val: int) -> None:
        self._explode_factor = max(0.0, min(1.0, float(val) / 100.0))
        self._explode_lbl.setText(f"Explode: {val}%")
        self._refresh_active_scene()

    def _on_open_webgl_explainer(self) -> None:
        try:
            self.activate_webgl_embedded()
        except Exception as exc:
            self._fallback_lbl.setText(f"WebGL2 In-App failed ({exc}); fallback browser")
            try:
                self.export_webgl_explainer(open_browser=True)
            except Exception:
                pass

    def _on_open_webgl_in_browser(self) -> None:
        try:
            out_path = self.export_webgl_explainer(open_browser=True)
            self._webgl_status_lbl.setText(f"Đã mở trên trình duyệt -> {out_path.name}")
        except Exception as exc:
            self._webgl_status_lbl.setText(f"Mở trình duyệt thất bại: {exc}")

    def _apply_camera_preset(self, preset: str) -> None:
        if self._software_canvas is not None:
            self._software_canvas.set_camera_preset(preset)
        if self._qt3d_window is not None:
            cam = self._qt3d_window.camera()
            cam.setViewCenter(QtGui.QVector3D(0.0, 0.0, 0.0))
            if preset == "meridional":
                cam.setPosition(QtGui.QVector3D(0.0, 520.0, 0.0))
                cam.setUpVector(QtGui.QVector3D(1.0, 0.0, 0.0))
            elif preset == "front":
                cam.setPosition(QtGui.QVector3D(0.0, 0.0, 520.0))
                cam.setUpVector(QtGui.QVector3D(0.0, 1.0, 0.0))
            else:
                cam.setPosition(QtGui.QVector3D(360.0, 220.0, 320.0))
                cam.setUpVector(QtGui.QVector3D(0.0, 1.0, 0.0))
        if self._pyvista_interactor is not None:
            if preset == "meridional":
                self._pyvista_interactor.view_xz()
            elif preset == "front":
                self._pyvista_interactor.view_xy()
            else:
                self._pyvista_interactor.view_isometric()
            self._pyvista_interactor.reset_camera()
            self._pyvista_interactor.render()

    def shutdown(self) -> None:
        """Cleanly dispose embedded WebGL2 / VTK / Qt3D resources before window destruction."""
        self.unload_webgl_embedded()
        self._teardown_active_backend()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.shutdown()
        super().closeEvent(event)
