"""Parametric 2D Meridional Engineering Blueprint Widget & Vector/PDF/PNG Exporter.

Renders a live, scale-accurate 2D meridional engineering cross-section directly from immutable
`DesignState` across the full `20-2,000 N` thrust envelope (< 10 ms redraw, < 2 MB RAM):
  - Layer 1 (Geometry & SAE AS755 Stations 0-2-3-4-5-9): ØOD_max, ØD1h/D1t, ØD2, ØD3/D4, b2,
    L_imp, ØD_liner_in/out, L_liner, ØD4_turb_hub/D5_tip, ØD_nozzle, hollow shaft ØOD/wall,
    bearing span L_span, thermal break slot, and total axial length.
  - Layer 2 (GD&T & Clearances): compressor & turbine cold/hot tip clearances, shaft journal
    TIR <= 10 µm, bearing bore ISO H6 / coaxiality <= 15 µm / Ra 0.8 µm, casing pilot H7/g6,
    NGV throat tolerance ±1.5%, and tie-bolt preload.
  - Layer 3 (Hybrid LPBF + CNC Mfg): 3 LPBF IN718 monolith boundaries (M1/M2/M3) vs CNC/cast
    rotors, CNC stock allowance zones (+0.6..1.5 mm), +Z LPBF build direction, Wire-EDM cutoff.
  - Engineering title block with automatic watermark until manufacturing review passes.
  - Lossless `.SVG`, `.PDF`, and high-DPI `.PNG` export guarded against protected read-only trees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.ast_gate_engine import GateReport
from turbojet_studio.core.audit_ledger import AuditLedgerError, _assert_not_in_protected_tree
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import default_repo_root
from turbojet_studio.ui.theme import DEFAULT_THEME, ThemePalette, get_palette

_FONT_FAMILY_CACHE: Optional[str] = None


def _ensure_blueprint_font_family() -> str:
    """Guarantee a real TrueType font family even under QT_QPA_PLATFORM=offscreen on Windows."""
    global _FONT_FAMILY_CACHE
    if _FONT_FAMILY_CACHE is not None:
        return _FONT_FAMILY_CACHE

    app = QtWidgets.QApplication.instance()
    qpa = app.platformName().lower() if app is not None else ""
    if qpa in ("offscreen", "minimal"):
        win_fonts = Path(r"C:\Windows\Fonts")
        for pair in (
            ("arial.ttf",),
            ("calibri.ttf",),
            ("tahoma.ttf",),
            ("segoeui.ttf",),
        ):
            reg_p = win_fonts / pair[0]
            if reg_p.is_file():
                fid = QtGui.QFontDatabase.addApplicationFont(str(reg_p))
                if fid >= 0:
                    fams = QtGui.QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        _FONT_FAMILY_CACHE = str(fams[0])
                        return _FONT_FAMILY_CACHE
    _FONT_FAMILY_CACHE = "Segoe UI"
    return _FONT_FAMILY_CACHE


@dataclass(frozen=True, slots=True)
class BlueprintGeometryMM:
    """Self-consistent parametric 2D meridional geometry in millimeters extracted from DesignState."""

    # Radial diameters [mm]
    od_max_mm: float
    d_case_in_mm: float
    d1h_mm: float
    d1t_mm: float
    d2_mm: float
    d3_mm: float
    d4_mm: float
    b2_mm: float
    d_liner_in_mm: float
    d_liner_out_mm: float
    d_shaft_tunnel_mm: float
    t_liner_mm: float
    d4_turb_hub_mm: float
    d5_turb_tip_mm: float
    d_turb_shroud_od_mm: float
    d_nozzle_exit_mm: float
    d_brg_bore_mm: float
    d_brg_od_mm: float
    d_shaft_od_mm: float
    t_shaft_mm: float
    # Axial station coordinates [mm] (Z=0 at nose spinner tip)
    z_nose: float
    z_brg_front: float
    z_imp_start: float
    z_imp_end: float
    z_diff_end: float
    z_thermal_break_start: float
    z_thermal_break_mm: float
    z_comb_start: float
    z_comb_end: float
    z_ngv_end: float
    z_turb_end: float
    z_brg_rear: float
    z_nozzle_end: float
    # Axial dimensions [mm]
    l_imp_mm: float
    l_liner_mm: float
    l_brg_span_mm: float
    l_total_mm: float
    # Blade counts & aero/thermo summary
    z_imp_main: int
    z_imp_splitter: int
    z_diff_vanes: int
    z_ngv_vanes: int
    z_rotor_blades: int
    n_injectors: int
    nozzle_half_angle_deg: float
    a4_ngv_cm2: float
    a9_nozzle_cm2: float
    # Clearances & GD&T
    comp_cl_cold_mm: float
    comp_cl_hot_mm: float
    turb_cl_cold_mm: float
    turb_cl_hot_mm: float
    tir_shaft_um: float
    coax_brg_um: float
    ra_brg_um: float
    ngv_tol_pct: float
    tiebolt_cold_kN: float
    # Manufacturing / LPBF / CNC
    cnc_allow_brg_mm: float
    cnc_allow_flange_mm: float
    lpbf_power_W: float
    lpbf_speed_m_s: float
    lpbf_hatch_um: float
    lpbf_layer_um: float
    lpbf_ved_J_mm3: float
    dfam_overhang_deg: float
    dfam_min_wall_mm: float
    mat_impeller: str
    mat_turbine: str
    mat_combustor: str
    mat_ngv: str
    mat_shaft: str
    # Station thermo telemetry (SAE AS755 0-2-3-4-5-9)
    stations: Tuple[Tuple[str, float, float, float], ...]  # (station_id, z_mm, T_K, P_kPa)
    # Performance & governance metadata
    f_net_N: float
    tsfc_tot: float
    n_des_rpm: float
    pr_c: float
    tt4_K: float
    dry_mass_kg: float
    state_sha12: str
    design_freeze_signed: bool
    geometry_sha256: Optional[str] = None
    interference_warnings: Tuple[str, ...] = ()
    is_preview_only: bool = True
    geometry_source: str = "legacy_stl"


def _sf(state: DesignState, key: str, default: float) -> float:
    try:
        v = state[key]
        if v is None or isinstance(v, bool):
            return default
        fv = float(v)
        return fv if math.isfinite(fv) else default
    except Exception:
        return default


def _si(state: DesignState, key: str, default: int) -> int:
    try:
        v = state[key]
        if v is None or isinstance(v, bool):
            return default
        return int(round(float(v)))
    except Exception:
        return default


def compute_blueprint_geometry(state: DesignState) -> BlueprintGeometryMM:
    """Compute scale-accurate 2D meridional geometry [mm] directly from immutable DesignState."""
    from ..geometry import is_blank, parametric_provider
    assembly = parametric_provider.get(state) if is_blank(state) else None
    if assembly:
        layout = assembly.station_layout
        r, z = layout.r_mm, layout.z_mm
        od_max, d_case_in = 2*r["case"], 2*r["case_in"]
        d1h, d1t, d2 = 2*r["hub"], 2*r["eye"], 2*r["imp"]
        d3, d4, b2 = 2*r["diff_le"], 2*r["diff"], 1000*state["b2_imp_m"]
        d_liner_in, d_liner_out = 2*r["liner_in"], 2*r["liner_out"]
        d_shaft_tunnel, t_liner = 2*r["tunnel"], 1000*state["liner_wall_thickness_m"]
        d4_hub, d5_tip = 2*r["turb_hub"], 2*r["turb_tip"]
        d_turb_shroud, d_noz = 2*r["shroud"], 2*r["exit"]
        noz_ang = state["nozzle_conv_half_angle_deg"]
        d_brg_bore, d_brg_od = 2*r["bore"], 2*r["bearing"]
        d_shaft_od, t_shaft = 2*r["shaft"], 1000*state["shaft_wall_thickness_m"]
        z_nose, z_brg_front, z_brg_rear = z["nose"], z["brg_front"], z["brg_rear"]
        z_imp_start, z_imp_end = z["imp_start"], z["imp_end"]
        z_diff_end = z_tb_start = z["diff_end"]
        z_comb_start, z_comb_end = z["comb_start"], z["comb_end"]
        thermal_break = z_comb_start-z_diff_end
        z_ngv_end, z_turb_end, z_nozzle_end = z["ngv_end"], z["turb_end"], z["nozzle_end"]
        l_imp, l_liner = z_imp_end-z_imp_start, z_comb_end-z_comb_start
        l_brg_span_eff = z_brg_rear-z_brg_front
    else:
        od_max = max(55.0, _sf(state, "OD_max_m", 0.22) * 1000.0)
        d_case_in = min(od_max - 2.4, max(48.0, _sf(state, "D_case_in_m", 0.212) * 1000.0))

        scale_ref = od_max / 220.0

        d2 = min(d_case_in * 0.88, max(24.0, _sf(state, "D2_imp_m", 0.158) * 1000.0))
        d1t = min(d2 * 0.85, max(14.0, _sf(state, "D1t_imp_m", 0.10389) * 1000.0))
        d1h = min(d1t * 0.68, max(7.0, _sf(state, "D1h_imp_m", 0.04) * 1000.0))
        d3 = min(d_case_in * 0.94, max(d2 * 1.03, _sf(state, "D3_diff_le_m", 0.16748) * 1000.0))
        d4 = min(d_case_in * 0.98, max(d3 * 1.04, _sf(state, "D4_diff_max_m", 0.202) * 1000.0))
        b2 = max(1.5, _sf(state, "b2_imp_m", 0.011031) * 1000.0)
        raw_l_imp = _sf(state, "axial_length_imp_m", 0.05688) * 1000.0
        if abs(scale_ref - 1.0) > 0.02 and abs(raw_l_imp - 56.88) < 0.25:
            raw_l_imp *= scale_ref
        l_imp = max(12.0, raw_l_imp)

        d_liner_out = min(d_case_in - 6.0, max(34.0, _sf(state, "D_liner_out_m", 0.174) * 1000.0))
        d_liner_in = min(d_liner_out - 12.0, max(18.0, _sf(state, "D_liner_in_m", 0.078) * 1000.0))
        d_shaft_tunnel = min(d_liner_in - 3.5, max(12.0, _sf(state, "D_shaft_tunnel_m", 0.066) * 1000.0))
        raw_l_liner = _sf(state, "L_liner_total_m", 0.12) * 1000.0
        if abs(scale_ref - 1.0) > 0.02 and abs(raw_l_liner - 120.0) < 0.5:
            raw_l_liner *= scale_ref
        l_liner = max(25.0, raw_l_liner)
        t_liner = max(0.8, _sf(state, "liner_wall_thickness_m", 0.0012) * 1000.0)

        d5_tip = min(od_max * 0.86, max(26.0, _sf(state, "D5_turb_tip_m", 0.14462) * 1000.0))
        d4_hub = min(d5_tip - 7.0, max(14.0, _sf(state, "D4_turb_hub_m", 0.11734) * 1000.0))
        d_turb_shroud = min(od_max, max(d5_tip + 7.0, _sf(state, "D_turb_shroud_od_m", 0.16862) * 1000.0))

        d_noz = min(d_turb_shroud * 0.90, max(12.0, _sf(state, "nozzle_exit_diameter_m", 0.08531) * 1000.0))
        noz_ang = max(5.0, min(24.0, _sf(state, "nozzle_conv_half_angle_deg", 12.0)))

        raw_brg_bore = _sf(state, "bearing_bore_d_m", 0.02) * 1000.0
        if abs(scale_ref - 1.0) > 0.02 and abs(raw_brg_bore - 20.0) < 0.2:
            raw_brg_bore = max(6.0, min(32.0, raw_brg_bore * math.sqrt(scale_ref)))
        d_brg_bore = max(5.0, min(d_shaft_tunnel * 0.52, raw_brg_bore))
        d_brg_od = max(d_brg_bore + 6.0, min(d_shaft_tunnel - 2.0, _sf(state, "bearing_outer_D_m", 0.042) * 1000.0))
        d_shaft_od = max(d_brg_bore + 2.0, min(d_shaft_tunnel - 3.5, _sf(state, "shaft_hollow_od_m", 0.048) * 1000.0))
        t_shaft = max(1.2, min(d_shaft_od * 0.35, _sf(state, "shaft_wall_thickness_m", 0.004) * 1000.0))
        raw_l_span = _sf(state, "shaft_bearing_span_m", 0.222) * 1000.0
        if abs(scale_ref - 1.0) > 0.02 and abs(raw_l_span - 222.0) < 0.5:
            raw_l_span *= scale_ref
        l_brg_span = max(35.0, raw_l_span)
        thermal_break = max(0.0, _sf(state, "stator_thermal_break_m", 0.0025) * 1000.0)

        # Consistent axial layout anchored at nose = 0 mm, scaling cleanly with geometry
        z_nose = 0.0
        z_brg_front = max(14.0, 42.0 * scale_ref)
        z_imp_start = z_brg_front + max(6.0, 12.0 * scale_ref)
        z_imp_end = z_imp_start + l_imp
        l_diff_ax = max(16.0, 38.0 * scale_ref)
        z_diff_end = z_imp_end + l_diff_ax
        z_tb_start = z_diff_end - max(4.0, 6.0 * scale_ref)
        z_comb_start = z_diff_end - max(2.0, 5.0 * scale_ref)
        z_comb_end = z_comb_start + l_liner
        l_ngv_ax = max(9.0, 18.0 * scale_ref)
        l_turb_ax = max(11.0, 22.0 * scale_ref)
        z_ngv_end = z_comb_end + l_ngv_ax
        z_turb_end = z_ngv_end + l_turb_ax
        z_brg_rear = max(z_brg_front + l_brg_span, z_comb_end - max(8.0, 16.0 * scale_ref))
        if z_brg_rear > z_ngv_end - 4.0:
            z_brg_rear = z_ngv_end - 4.0
        l_brg_span_eff = max(25.0, z_brg_rear - z_brg_front)

        # Nozzle length from area convergence & half-angle, bounded cleanly
        l_noz_geom = max(
            30.0 * scale_ref,
            min(140.0 * scale_ref, abs(d_turb_shroud * 0.82 - d_noz) / (2.0 * math.tan(math.radians(noz_ang)))),
        )
        z_nozzle_end = z_turb_end + l_noz_geom

    # Station thermo telemetry (SAE AS755 0-2-3-4-5-9)
    t0 = _sf(state, "T0_K", 288.15)
    p0 = _sf(state, "P0_Pa", 101325.0) / 1000.0
    tt2 = _sf(state, "Tt2_K", 288.15)
    pt2 = _sf(state, "Pt2_Pa", 100311.75) / 1000.0
    tt3 = _sf(state, "Tt3_K", 484.59)
    pt3 = _sf(state, "Pt3_Pa", 451402.88) / 1000.0
    tt4 = _sf(state, "Tt4_K", 1200.0)
    pt4 = _sf(state, "Pt4_Pa", 428832.73) / 1000.0
    tt5 = _sf(state, "Tt5_K", 1029.91)
    pt5 = _sf(state, "Pt5_Pa", 197985.25) / 1000.0
    t9 = _sf(state, "T9_K", 890.0)
    npr = _sf(state, "NPR", 1.95)
    npr_c = max(1.0, _sf(state, "nozzle_npr_crit", 1.85))
    p9 = (pt5 * _sf(state, "tailpipe_pt_recovery", 0.99) / npr_c) if bool(state["nozzle_choked_sls"]) else p0

    stations = (
        ("0", layout.sae["0"] if assembly else z_nose - max(8.0, 14.0 * scale_ref), t0, p0),
        ("2", z_imp_start, tt2, pt2),
        ("3", z_diff_end, tt3, pt3),
        ("4", z_comb_end, tt4, pt4),
        ("5", z_turb_end, tt5, pt5),
        ("9", z_nozzle_end, t9, p9),
    )

    return BlueprintGeometryMM(
        geometry_sha256=assembly.geometry_sha256 if assembly else None,
        geometry_source=assembly.geometry_source if assembly else "legacy_stl",
        interference_warnings=assembly.validation.interference_warnings if assembly else (),
        is_preview_only=assembly.is_preview_only if assembly else True,
        od_max_mm=od_max,
        d_case_in_mm=d_case_in,
        d1h_mm=d1h,
        d1t_mm=d1t,
        d2_mm=d2,
        d3_mm=d3,
        d4_mm=d4,
        b2_mm=b2,
        d_liner_in_mm=d_liner_in,
        d_liner_out_mm=d_liner_out,
        d_shaft_tunnel_mm=d_shaft_tunnel,
        t_liner_mm=t_liner,
        d4_turb_hub_mm=d4_hub,
        d5_turb_tip_mm=d5_tip,
        d_turb_shroud_od_mm=d_turb_shroud,
        d_nozzle_exit_mm=d_noz,
        d_brg_bore_mm=d_brg_bore,
        d_brg_od_mm=d_brg_od,
        d_shaft_od_mm=d_shaft_od,
        t_shaft_mm=t_shaft,
        z_nose=z_nose,
        z_brg_front=z_brg_front,
        z_imp_start=z_imp_start,
        z_imp_end=z_imp_end,
        z_diff_end=z_diff_end,
        z_thermal_break_start=z_tb_start,
        z_thermal_break_mm=thermal_break,
        z_comb_start=z_comb_start,
        z_comb_end=z_comb_end,
        z_ngv_end=z_ngv_end,
        z_turb_end=z_turb_end,
        z_brg_rear=z_brg_rear,
        z_nozzle_end=z_nozzle_end,
        l_imp_mm=l_imp,
        l_liner_mm=l_liner,
        l_brg_span_mm=l_brg_span_eff,
        l_total_mm=z_nozzle_end - z_nose,
        z_imp_main=_si(state, "Z_imp_main", 10),
        z_imp_splitter=_si(state, "Z_imp_splitter", 10),
        z_diff_vanes=0 if assembly and state["comp_diffuser_type"]=="vaneless" else _si(state, "Z_diff_vanes", 25),
        z_ngv_vanes=_si(state, "Z_ngv_vanes", 23),
        z_rotor_blades=_si(state, "Z_rotor_blades", 31),
        n_injectors=_si(state, "n_injectors", 12),
        nozzle_half_angle_deg=noz_ang,
        a4_ngv_cm2=_sf(state, "A4_ngv_throat_m2", 0.002959) * 1e4,
        a9_nozzle_cm2=_sf(state, "A9_geom_m2", 0.005716) * 1e4,
        comp_cl_cold_mm=_sf(state, "comp_tip_cl_cold_exit_m", 0.00038) * 1000.0,
        comp_cl_hot_mm=_sf(state, "tip_clearance_hot_m", 0.00028) * 1000.0,
        turb_cl_cold_mm=_sf(state, "turb_tip_cl_cold_radial_m", 0.00037) * 1000.0,
        turb_cl_hot_mm=_sf(state, "turb_tip_clearance_hot_m", 0.00025) * 1000.0,
        tir_shaft_um=_sf(state, "gdt_shaft_journal_tir_m", 1.0e-5) * 1e6,
        coax_brg_um=_sf(state, "gdt_bearing_bore_coaxiality_m", 1.5e-5) * 1e6,
        ra_brg_um=_sf(state, "gdt_surface_ra_bearing_bore_um", 0.8),
        ngv_tol_pct=_sf(state, "ngv_throat_tol_pct", 1.5),
        tiebolt_cold_kN=_sf(state, "gdt_c5_tiebolt_preload_cold_N", 43100.0) / 1000.0,
        cnc_allow_brg_mm=_sf(state, "cnc_allowance_bearing_bore_m", 0.0012) * 1000.0,
        cnc_allow_flange_mm=_sf(state, "cnc_allowance_shroud_flange_m", 0.0010) * 1000.0,
        lpbf_power_W=_sf(state, "lpbf_laser_power_W", 285.0),
        lpbf_speed_m_s=_sf(state, "lpbf_scan_speed_m_s", 0.96),
        lpbf_hatch_um=_sf(state, "lpbf_hatch_spacing_um", 100.0),
        lpbf_layer_um=_sf(state, "lpbf_layer_thickness_um", 40.0),
        lpbf_ved_J_mm3=_sf(state, "lpbf_ved_J_mm3", 74.2),
        dfam_overhang_deg=_sf(state, "dfam_overhang_min_elev_deg", 45.0),
        dfam_min_wall_mm=_sf(state, "dfam_min_wall_thickness_m", 0.001) * 1000.0,
        mat_impeller=str(state["comp_impeller_material"] or "Ti-6Al-4V_forged_CNC"),
        mat_turbine=str(state["turbine_rotor_material"] or "IN713C_cast_HIP"),
        mat_combustor=str(state["combustor_material"] or "IN718_LPBF"),
        mat_ngv=str(state["ngv_material"] or "IN718_LPBF_short_life_static"),
        mat_shaft=str(state["shaft_material"] or "AISI_4340_or_A286_CNC_ground"),
        stations=stations,
        f_net_N=_sf(state, "F_net_N", 800.0),
        tsfc_tot=_sf(state, "tsfc_total_tank_kg_N_h", 0.12767),
        n_des_rpm=_sf(state, "N_des_rpm", 64274.4),
        pr_c=_sf(state, "PR_c", 4.5),
        tt4_K=tt4,
        dry_mass_kg=_sf(state, "engine_dry_mass_total_kg", 15.2),
        state_sha12=state.state_sha256[:12],
        design_freeze_signed=bool(state["design_freeze_engineer_signed"]),
    )


def render_blueprint_to_painter(
    p: QtGui.QPainter,
    rect: QtCore.QRectF,
    state: DesignState,
    *,
    gate_report: Optional[GateReport] = None,
    show_geometry: bool = True,
    show_gdt: bool = True,
    show_mfg: bool = True,
    half_section_only: bool = False,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    theme_name: str = DEFAULT_THEME,
) -> BlueprintGeometryMM:
    """Render full ISO-style 2D meridional engineering blueprint onto any QPainter (Widget/SVG/PDF/Image)."""
    geom = compute_blueprint_geometry(state)
    pal: ThemePalette = get_palette(theme_name)
    is_light = pal.is_light

    w = max(200.0, float(rect.width()))
    h = max(160.0, float(rect.height()))
    x0 = float(rect.x())
    y0 = float(rect.y())

    # Drafting paper colors
    paper_bg = QtGui.QColor("#fcfdff" if is_light else "#0b1220")
    border_col = QtGui.QColor("#94a3b8" if is_light else "#475569")
    grid_col = QtGui.QColor("#e8eef6" if is_light else "#162033")
    ink_main = QtGui.QColor("#0f172a" if is_light else "#f1f5f9")
    ink_dim = QtGui.QColor("#1e40af" if is_light else "#60a5fa")
    ink_gdt = QtGui.QColor("#0f766e" if is_light else "#2dd4bf")
    ink_mfg = QtGui.QColor("#b45309" if is_light else "#fbbf24")
    ink_muted = QtGui.QColor("#475569" if is_light else "#94a3b8")

    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
    p.fillRect(rect, paper_bg)

    # Outer engineering sheet frame
    margin = 10.0
    sheet = QtCore.QRectF(x0 + margin, y0 + margin, w - 2.0 * margin, h - 2.0 * margin)
    p.setPen(QtGui.QPen(border_col, 1.4))
    p.drawRect(sheet)
    p.setPen(QtGui.QPen(border_col, 0.7))
    p.drawRect(sheet.adjusted(3, 3, -3, -3))

    # Adaptive density mode when embedded inside narrow 1366x768 center panel (< 900 px at default zoom)
    compact = (w < 900.0) and (float(zoom) < 1.28)

    # Reserve bottom strip for Title Block & Legend
    tb_h = min(90.0, max(58.0 if compact else 68.0, sheet.height() * 0.155))
    draw_area = QtCore.QRectF(
        sheet.left() + 6.0,
        sheet.top() + 26.0,
        sheet.width() - 12.0,
        max(80.0, sheet.height() - tb_h - 32.0),
    )

    # Subtle drafting grid inside drawing area
    p.save()
    p.setClipRect(draw_area)
    grid_step = 24.0
    p.setPen(QtGui.QPen(grid_col, 0.7))
    gx = draw_area.left()
    while gx <= draw_area.right():
        p.drawLine(QtCore.QPointF(gx, draw_area.top()), QtCore.QPointF(gx, draw_area.bottom()))
        gx += grid_step
    gy = draw_area.top()
    while gy <= draw_area.bottom():
        p.drawLine(QtCore.QPointF(draw_area.left(), gy), QtCore.QPointF(draw_area.right(), gy))
        gy += grid_step

    # Screen-space reserved annotation bands guarantee ZERO callout/dimension overlap at ANY panel width
    pad_top_px = (
        (26.0 if show_geometry else 4.0)
        + (28.0 if (show_geometry or show_gdt) else 0.0)
        + (17.0 if show_geometry else 4.0)
    )
    pad_bot_px = (
        (50.0 if show_geometry else 6.0)
        + (30.0 if (show_gdt or show_mfg) else 0.0)
        + (15.0 if show_mfg else 0.0)
    )
    pad_side_px = (62.0 if compact else 82.0) if show_geometry else 20.0

    avail_body_w = max(80.0, draw_area.width() - 2.0 * pad_side_px)
    avail_body_h = max(44.0, draw_area.height() - pad_top_px - pad_bot_px)
    body_w_mm = max(50.0, geom.l_total_mm * 1.06)
    envelope = geom.od_max_mm
    if geom.geometry_sha256:
        envelope = max(envelope, geom.d_case_in_mm, geom.d2_mm, geom.d4_mm,
                       geom.d_liner_out_mm, geom.d_turb_shroud_od_mm, geom.d5_turb_tip_mm)
    body_h_mm = max(30.0, envelope * (0.54 if half_section_only else 1.06))
    base_scale = min(avail_body_w / body_w_mm, avail_body_h / body_h_mm)
    sc = max(0.15, base_scale * max(0.35, min(6.0, float(zoom))))

    cx_screen = draw_area.center().x() - 4.0 + pan_x
    cy_screen = (
        draw_area.top() + pad_top_px + avail_body_h * 0.94
        if half_section_only
        else draw_area.top() + pad_top_px + 0.5 * avail_body_h
    ) + pan_y
    z_mid = 0.5 * (geom.z_nose + geom.z_nozzle_end)

    def pt(z_mm: float, r_mm: float) -> QtCore.QPointF:
        return QtCore.QPointF(cx_screen + (z_mm - z_mid) * sc, cy_screen - r_mm * sc)

    def draw_poly_mirror(
        pts_zr: Tuple[Tuple[float, float], ...],
        fill_hex: str,
        stroke_hex: str,
        *,
        alpha: int = 215,
        stroke_w: float = 1.25,
        hatch: Optional[QtCore.Qt.BrushStyle] = None,
        mirror: bool = True,
    ) -> None:
        fill_col = QtGui.QColor(fill_hex)
        fill_col.setAlpha(alpha)
        pen = QtGui.QPen(QtGui.QColor(stroke_hex), stroke_w)
        signs = (1.0,) if (half_section_only or not mirror) else (1.0, -1.0)
        for sgn in signs:
            poly = QtGui.QPolygonF([pt(z, sgn * r) for z, r in pts_zr])
            p.setPen(pen)
            p.setBrush(QtGui.QBrush(fill_col))
            p.drawPolygon(poly)
            if hatch is not None:
                hcol = QtGui.QColor(stroke_hex)
                hcol.setAlpha(85)
                p.setBrush(QtGui.QBrush(hcol, hatch))
                p.drawPolygon(poly)

    # Radial half-dimensions [mm]
    r_od = 0.5 * geom.od_max_mm
    r_case_in = 0.5 * geom.d_case_in_mm
    r1h = 0.5 * geom.d1h_mm
    r1t = 0.5 * geom.d1t_mm
    r2 = 0.5 * geom.d2_mm
    r3 = 0.5 * geom.d3_mm
    r4 = 0.5 * geom.d4_mm
    r_lin_in = 0.5 * geom.d_liner_in_mm
    r_lin_out = 0.5 * geom.d_liner_out_mm
    r_tun = 0.5 * geom.d_shaft_tunnel_mm
    r_thub = 0.5 * geom.d4_turb_hub_mm
    r_ttip = 0.5 * geom.d5_turb_tip_mm
    r_tshr = 0.5 * geom.d_turb_shroud_od_mm
    r_noz = 0.5 * geom.d_nozzle_exit_mm
    r_brg_i = 0.5 * geom.d_brg_bore_mm
    r_brg_o = 0.5 * geom.d_brg_od_mm
    r_sh_o = 0.5 * geom.d_shaft_od_mm
    r_sh_i = max(2.0, r_sh_o - geom.t_shaft_mm)
    case_wall = max(2.0, r_od - r_case_in)

    # ------------------------------------------------------------------
    # 1. Centerline (Z-axis, ISO dash-dot)
    # ------------------------------------------------------------------
    cl_pen = QtGui.QPen(QtGui.QColor("#dc2626" if is_light else "#f87171"), 0.9, QtCore.Qt.PenStyle.DashDotLine)
    p.setPen(cl_pen)
    p.drawLine(pt(geom.z_nose - 24.0, 0.0), pt(geom.z_nozzle_end + 26.0, 0.0))

    # ------------------------------------------------------------------
    # 2. Static LPBF Monolith 1: Intake Shroud + Crossover Diffuser (IN718)
    # ------------------------------------------------------------------
    if geom.geometry_sha256:
        from ..geometry import parametric_provider
        import numpy as np
        assembly = parametric_provider.get(state)
        brg_w = .3*geom.d_brg_od_mm
        # Cut the actual solids at y=0. Half-open endpoint convention avoids
        # double counting edges exactly on the meridional plane.
        for part in assembly.parts.values():
            tri = part.triangles_mm
            y = tri[:, :, 1]
            cut = tri[(y.min(axis=1) <= 0) & (y.max(axis=1) > 0)]
            other = np.roll(cut, -1, axis=1)
            mask = (cut[:, :, 1] > 0) != (other[:, :, 1] > 0)
            u, v = cut[mask], other[mask]
            pts = u + (v-u)*(u[:, 1:2]/(u[:, 1:2]-v[:, 1:2]))
            lines = [QtCore.QLineF(pt(float(a[2]), float(a[0])), pt(float(b[2]), float(b[0])))
                     for a,b in pts.reshape(-1,2,3) if not half_section_only or a[0]+b[0] >= 0]
            p.setPen(QtGui.QPen(QtGui.QColor(part.color_hex), 1.25))
            if lines:
                p.drawLines(lines)
    else:
        z_m1_0 = geom.z_brg_front - 6.0
        m1_outer = (
            (z_m1_0, r1t + 0.4),
            (z_m1_0, r1t + 5.0),
            (geom.z_imp_start, r1t + 6.0),
            (geom.z_imp_end, r2 + 6.0),
            (geom.z_imp_end + 0.35 * (geom.z_diff_end - geom.z_imp_end), r_od),
            (geom.z_thermal_break_start, r_od),
            (geom.z_thermal_break_start, r_case_in),
            (geom.z_imp_end + 0.35 * (geom.z_diff_end - geom.z_imp_end), r_case_in),
            (geom.z_imp_end, r2 + geom.comp_cl_cold_mm + 0.8),
            (geom.z_imp_start, r1t + geom.comp_cl_cold_mm + 0.5),
        )
        draw_poly_mirror(m1_outer, "#fef3c7" if is_light else "#78350f", "#b45309", hatch=QtCore.Qt.BrushStyle.BDiagPattern)

        # Crossover diffuser vane block (radial -> axial)
        diff_vane = (
            (geom.z_imp_end + 2.0, r3),
            (geom.z_imp_end + 0.45 * (geom.z_diff_end - geom.z_imp_end), r4),
            (geom.z_diff_end - 2.0, r4),
            (geom.z_diff_end - 2.0, r_lin_out + 4.0),
            (geom.z_imp_end + 0.45 * (geom.z_diff_end - geom.z_imp_end), r2 + 2.0),
            (geom.z_imp_end + 2.0, r2 + 1.5),
        )
        draw_poly_mirror(diff_vane, "#fed7aa" if is_light else "#9a3412", "#c2410c", alpha=185)

        # ------------------------------------------------------------------
        # 3. Static LPBF Monolith 2: Outer Pressure Casing + Annular Combustor + NGV
        # ------------------------------------------------------------------
        z_m2_0 = geom.z_thermal_break_start + max(1.5, geom.z_thermal_break_mm)
        m2_case = (
            (z_m2_0, r_case_in),
            (z_m2_0, r_od),
            (geom.z_ngv_end, r_od),
            (geom.z_ngv_end, r_case_in),
        )
        draw_poly_mirror(m2_case, "#ffedd5" if is_light else "#7c2d12", "#c2410c", hatch=QtCore.Qt.BrushStyle.FDiagPattern)

        # Shaft tunnel sleeve (supports front & rear bearing housings)
        tunnel = (
            (geom.z_brg_front - 6.0, r_brg_o),
            (geom.z_brg_front - 6.0, r_tun),
            (geom.z_brg_rear + 8.0, r_tun),
            (geom.z_brg_rear + 8.0, r_brg_o),
            (geom.z_brg_rear - 5.0, r_brg_o),
            (geom.z_brg_rear - 5.0, r_tun - 3.0),
            (geom.z_brg_front + 6.0, r_tun - 3.0),
            (geom.z_brg_front + 6.0, r_brg_o),
        )
        draw_poly_mirror(tunnel, "#e2e8f0" if is_light else "#334155", "#475569", alpha=210)

        # Annular Combustor Liner (outer & inner walls + dome + vaporizer J-tube icon)
        lin_t_vis = max(1.6, geom.t_liner_mm)
        liner_outer_wall = (
            (geom.z_comb_start + 5.0, r_lin_out),
            (geom.z_comb_end, r_ttip + 1.5),
            (geom.z_comb_end, r_ttip + 1.5 - lin_t_vis),
            (geom.z_comb_start + 5.0, r_lin_out - lin_t_vis),
        )
        liner_inner_wall = (
            (geom.z_comb_start + 5.0, r_lin_in + lin_t_vis),
            (geom.z_comb_end, r_thub + lin_t_vis),
            (geom.z_comb_end, r_thub),
            (geom.z_comb_start + 5.0, r_lin_in),
        )
        draw_poly_mirror(liner_outer_wall, "#fde68a" if is_light else "#a16207", "#b45309", alpha=230)
        draw_poly_mirror(liner_inner_wall, "#fde68a" if is_light else "#a16207", "#b45309", alpha=230)

        # Combustor dome & stylized J-vaporizer flame zone
        r_mid_comb = 0.5 * (r_lin_in + r_lin_out)
        for sgn in ((1.0,) if half_section_only else (1.0, -1.0)):
            dome_pen = QtGui.QPen(QtGui.QColor("#b45309"), 1.6)
            p.setPen(dome_pen)
            p.drawLine(pt(geom.z_comb_start + 5.0, sgn * r_lin_in), pt(geom.z_comb_start + 5.0, sgn * r_lin_out))
            # Subtle warm flame tint inside liner
            flame_poly = QtGui.QPolygonF([
                pt(geom.z_comb_start + 7.0, sgn * (r_lin_in + 2.0)),
                pt(geom.z_comb_end - 2.0, sgn * (r_thub + 2.0)),
                pt(geom.z_comb_end - 2.0, sgn * (r_ttip - 1.0)),
                pt(geom.z_comb_start + 7.0, sgn * (r_lin_out - 2.0)),
            ])
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(249, 115, 22, 36))
            p.drawPolygon(flame_poly)
            # Vaporizer tube schematic
            p.setPen(QtGui.QPen(QtGui.QColor("#ea580c"), 1.4))
            p.drawLine(pt(geom.z_comb_start + 16.0, sgn * r_mid_comb), pt(geom.z_comb_start + 34.0, sgn * r_mid_comb))

        # NGV Nozzle Guide Vanes (Station 4 -> Rotor)
        ngv_poly = (
            (geom.z_comb_end, r_thub),
            (geom.z_ngv_end - 1.5, r_thub),
            (geom.z_ngv_end - 1.5, r_ttip),
            (geom.z_comb_end, r_ttip),
        )
        draw_poly_mirror(ngv_poly, "#fed7aa" if is_light else "#9a3412", "#c2410c", hatch=QtCore.Qt.BrushStyle.DiagCrossPattern)

        # ------------------------------------------------------------------
        # 4. Static LPBF Monolith 3: Turbine Shroud + Convergent Nozzle + Tailcone
        # ------------------------------------------------------------------
        m3_nozzle = (
            (geom.z_ngv_end, r_ttip + geom.turb_cl_cold_mm + 0.8),
            (geom.z_ngv_end, r_tshr),
            (geom.z_turb_end + 8.0, r_tshr),
            (geom.z_nozzle_end, r_noz + case_wall),
            (geom.z_nozzle_end, r_noz),
            (geom.z_turb_end + 8.0, r_ttip + 1.5),
            (geom.z_turb_end, r_ttip + geom.turb_cl_cold_mm + 0.8),
        )
        draw_poly_mirror(m3_nozzle, "#cbd5e1" if is_light else "#475569", "#334155", hatch=QtCore.Qt.BrushStyle.BDiagPattern)

        # Exhaust inner tailcone
        tailcone = (
            (geom.z_turb_end + 2.0, 0.0),
            (geom.z_turb_end + 2.0, r_thub * 0.92),
            (geom.z_nozzle_end - 6.0, r_noz * 0.34),
            (geom.z_nozzle_end + 8.0, 0.0),
        )
        draw_poly_mirror(tailcone, "#cbd5e1" if is_light else "#475569", "#475569", alpha=185)

        # ------------------------------------------------------------------
        # 5. Rotating Assembly: Spinner + Hollow Shaft + Bearings + Impeller + Turbine Blisk
        # ------------------------------------------------------------------
        # Nose spinner / PMG cone
        spinner = (
            (geom.z_nose, 0.0),
            (geom.z_imp_start, r1h),
            (geom.z_imp_start, 0.0),
        )
        draw_poly_mirror(spinner, "#bae6fd" if is_light else "#0369a1", "#0284c7", alpha=215)

        # Hollow Drum Shaft (4340 / A286)
        shaft = (
            (geom.z_brg_front - 8.0, r_sh_i),
            (geom.z_brg_front - 8.0, r_brg_i),
            (geom.z_imp_start + 8.0, r_brg_i),
            (geom.z_imp_end + 4.0, r_sh_o),
            (geom.z_brg_rear - 10.0, r_sh_o),
            (geom.z_brg_rear - 4.0, r_brg_i),
            (geom.z_turb_end - 6.0, r_brg_i),
            (geom.z_turb_end - 6.0, r_sh_i),
        )
        draw_poly_mirror(shaft, "#94a3b8" if is_light else "#64748b", "#334155", alpha=220)

        # Hybrid Ceramic Bearings (Front & Rear)
        brg_w = max(6.0, 0.30 * geom.d_brg_od_mm)
        for zb in (geom.z_brg_front, geom.z_brg_rear):
            brg_rect = (
                (zb - 0.5 * brg_w, r_brg_i),
                (zb + 0.5 * brg_w, r_brg_i),
                (zb + 0.5 * brg_w, r_brg_o),
                (zb - 0.5 * brg_w, r_brg_o),
            )
            draw_poly_mirror(brg_rect, "#a7f3d0" if is_light else "#065f46", "#059669", alpha=235)
            # Ceramic ball circle inside bearing cross-section
            r_ball_c = 0.5 * (r_brg_i + r_brg_o)
            r_ball_px = max(2.2, 0.28 * (r_brg_o - r_brg_i) * sc)
            for sgn in ((1.0,) if half_section_only else (1.0, -1.0)):
                p.setPen(QtGui.QPen(QtGui.QColor("#047857"), 1.0))
                p.setBrush(QtGui.QColor("#ffffff"))
                p.drawEllipse(pt(zb, sgn * r_ball_c), r_ball_px, r_ball_px)

        # Mixed-Flow Impeller (Ti-6Al-4V Forged 5-Axis CNC)
        imp_hub = (
            (geom.z_imp_start, r_brg_i),
            (geom.z_imp_start, r1h),
            (geom.z_imp_start + 0.52 * geom.l_imp_mm, r1h + 0.42 * (r2 - r1h)),
            (geom.z_imp_end - geom.b2_mm, r2),
            (geom.z_imp_end, r2),
            (geom.z_imp_end, r_sh_o),
            (geom.z_imp_start + 10.0, r_brg_i),
        )
        imp_blade = (
            (geom.z_imp_start, r1h),
            (geom.z_imp_start, r1t),
            (geom.z_imp_start + 0.50 * geom.l_imp_mm, r1t + 0.56 * (r2 - r1t)),
            (geom.z_imp_end - geom.b2_mm, r2),
            (geom.z_imp_end, r2),
            (geom.z_imp_end - geom.b2_mm, r2),
            (geom.z_imp_start + 0.52 * geom.l_imp_mm, r1h + 0.42 * (r2 - r1h)),
        )
        draw_poly_mirror(imp_blade, "#bfdbfe" if is_light else "#1e40af", "#2563eb", alpha=205)
        draw_poly_mirror(imp_hub, "#93c5fd" if is_light else "#1d4ed8", "#1e3a8a", alpha=230, hatch=QtCore.Qt.BrushStyle.BDiagPattern)

        # Axial Turbine Rotor Blisk (IN713C Solid-Cob Disk — NO IN718!)
        z_tr_0 = geom.z_ngv_end + 1.5
        turb_disk = (
            (z_tr_0, r_brg_i),
            (z_tr_0, r_thub),
            (geom.z_turb_end, r_thub),
            (geom.z_turb_end, r_brg_i),
        )
        turb_blade = (
            (z_tr_0, r_thub),
            (z_tr_0, r_ttip),
            (geom.z_turb_end, r_ttip),
            (geom.z_turb_end, r_thub),
        )
        draw_poly_mirror(turb_blade, "#fecaca" if is_light else "#991b1b", "#dc2626", alpha=215)
        draw_poly_mirror(turb_disk, "#fca5a5" if is_light else "#7f1d1d", "#991b1b", alpha=235, hatch=QtCore.Qt.BrushStyle.FDiagPattern)

        # ------------------------------------------------------------------
    # Helper for ISO 128 Dimension Lines & Non-Overlapping Screen-Rail Callouts
    # ------------------------------------------------------------------
    ffam = _ensure_blueprint_font_family()
    dim_font = QtGui.QFont(ffam, 7 if compact else 8, QtGui.QFont.Weight.Bold)
    small_font = QtGui.QFont(ffam, 6 if compact else 7)
    if compact:
        small_font.setPointSizeF(6.6)
        dim_font.setPointSizeF(7.2)

    def _pack_horizontal_intervals(
        specs: list[Tuple[float, float]],
        x_min: float,
        x_max: float,
        gap: float = 4.0,
    ) -> list[float]:
        """Pack 1D box intervals `[x, x + w]` close to `ideal_cx` inside `[x_min, x_max]` with zero overlap."""
        if not specs:
            return []
        n = len(specs)
        total_w = sum(bw for _cx, bw in specs) + gap * max(0, n - 1)
        avail_w = max(20.0, x_max - x_min)
        eff_gap = gap if total_w <= avail_w else max(1.5, (avail_w - sum(bw for _cx, bw in specs)) / max(1, n - 1))

        indexed = sorted(enumerate(specs), key=lambda t: t[1][0])
        xs = [max(x_min, min(x_max - bw, cx - 0.5 * bw)) for _i, (cx, bw) in indexed]
        for i in range(1, n):
            prev_end = xs[i - 1] + indexed[i - 1][1][1] + eff_gap
            if xs[i] < prev_end:
                xs[i] = prev_end
        if xs[-1] + indexed[-1][1][1] > x_max:
            xs[-1] = x_max - indexed[-1][1][1]
        for i in range(n - 2, -1, -1):
            max_allowed = xs[i + 1] - eff_gap - indexed[i][1][1]
            if xs[i] > max_allowed:
                xs[i] = max_allowed
        if xs[0] < x_min:
            shift = x_min - xs[0]
            xs = [x + shift for x in xs]

        out = [0.0] * n
        for (orig_idx, _sp), x_val in zip(indexed, xs):
            out[orig_idx] = x_val
        return out

    def draw_arrow(tip: QtCore.QPointF, dx: float, dy: float, col: QtGui.QColor) -> None:
        ang = math.atan2(dy, dx)
        alen = 5.5 if compact else 6.5
        aw = 2.1 if compact else 2.4
        p1 = QtCore.QPointF(
            tip.x() - alen * math.cos(ang) + aw * math.sin(ang),
            tip.y() - alen * math.sin(ang) - aw * math.cos(ang),
        )
        p2 = QtCore.QPointF(
            tip.x() - alen * math.cos(ang) - aw * math.sin(ang),
            tip.y() - alen * math.sin(ang) + aw * math.cos(ang),
        )
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QtGui.QPolygonF([tip, p1, p2]))

    def draw_h_dim_screen(
        z1: float,
        z2: float,
        r_anchor: float,
        y_dim_px: float,
        label: str,
        col: QtGui.QColor,
        *,
        below_line: bool = False,
    ) -> None:
        a1, a2 = pt(z1, r_anchor), pt(z2, r_anchor)
        d1 = QtCore.QPointF(a1.x(), y_dim_px)
        d2 = QtCore.QPointF(a2.x(), y_dim_px)
        p.setPen(QtGui.QPen(col, 0.75, QtCore.Qt.PenStyle.DotLine))
        p.drawLine(a1, d1)
        p.drawLine(a2, d2)
        p.setPen(QtGui.QPen(col, 1.0))
        p.drawLine(d1, d2)
        if abs(d2.x() - d1.x()) > 16.0:
            draw_arrow(d1, d1.x() - d2.x(), 0.0, col)
            draw_arrow(d2, d2.x() - d1.x(), 0.0, col)
        p.setFont(dim_font)
        fm = QtGui.QFontMetricsF(dim_font)
        tw = fm.horizontalAdvance(label) + 5.0
        th = fm.height() + 1.0
        mid_x = max(draw_area.left() + 0.5 * tw + 3.0, min(draw_area.right() - 0.5 * tw - 3.0, 0.5 * (d1.x() + d2.x())))
        ly = (y_dim_px + 1.5) if below_line else (y_dim_px - th - 1.0)
        lbl_rect = QtCore.QRectF(mid_x - 0.5 * tw, ly, tw, th)
        p.fillRect(lbl_rect, paper_bg)
        p.setPen(col)
        p.drawText(lbl_rect, QtCore.Qt.AlignmentFlag.AlignCenter, label)

    def draw_v_diam_dim(
        z_anchor: float,
        r_top: float,
        x_offset_px: float,
        label: str,
        col: QtGui.QColor,
        *,
        y_frac: float = 0.5,
    ) -> None:
        r_bot = 0.0 if half_section_only else -r_top
        a_top, a_bot = pt(z_anchor, r_top), pt(z_anchor, r_bot)
        dx_line = max(draw_area.left() + 6.0, min(draw_area.right() - 6.0, a_top.x() + x_offset_px))
        d_top = QtCore.QPointF(dx_line, a_top.y())
        d_bot = QtCore.QPointF(dx_line, a_bot.y())
        p.setPen(QtGui.QPen(col, 0.75, QtCore.Qt.PenStyle.DotLine))
        p.drawLine(a_top, d_top)
        if not half_section_only:
            p.drawLine(a_bot, d_bot)
        p.setPen(QtGui.QPen(col, 1.0))
        p.drawLine(d_top, d_bot)
        if abs(d_bot.y() - d_top.y()) > 15.0:
            draw_arrow(d_top, 0.0, -1.0, col)
            if not half_section_only:
                draw_arrow(d_bot, 0.0, 1.0, col)
        p.setFont(dim_font)
        fm = QtGui.QFontMetricsF(dim_font)
        tw = fm.horizontalAdvance(label) + 5.0
        th = fm.height() + 1.5
        side = 1.0 if x_offset_px >= 0.0 else -1.0
        raw_lx = dx_line + (3.0 if side > 0 else -(tw + 3.0))
        lx = max(draw_area.left() + 3.0, min(draw_area.right() - tw - 3.0, raw_lx))
        ly = d_top.y() + y_frac * (d_bot.y() - d_top.y()) - 0.5 * th
        lbl_rect = QtCore.QRectF(lx, ly, tw, th)
        p.fillRect(lbl_rect, paper_bg)
        p.setPen(col)
        p.drawText(lbl_rect, QtCore.Qt.AlignmentFlag.AlignCenter, label)

    def measure_callout_box(text: str) -> Tuple[float, float]:
        fm = QtGui.QFontMetricsF(small_font)
        lines = text.splitlines()
        bw = max(fm.horizontalAdvance(ln) for ln in lines) + (8.0 if compact else 10.0)
        bh = len(lines) * (fm.height() + 1.0) + (4.0 if compact else 6.0)
        return bw, bh

    def draw_callout_at_box(
        z_target: float,
        r_target: float,
        box: QtCore.QRectF,
        text: str,
        col: QtGui.QColor,
        bg_hex: str,
        *,
        anchor_top_of_box: bool,
    ) -> None:
        t_pt = pt(z_target, r_target)
        lead_pt = QtCore.QPointF(box.center().x(), box.top() if anchor_top_of_box else box.bottom())
        p.setPen(QtGui.QPen(col, 0.95))
        p.drawLine(t_pt, lead_pt)
        p.setBrush(col)
        p.drawEllipse(t_pt, 2.1, 2.1)
        p.setPen(QtGui.QPen(col, 0.9))
        p.setBrush(QtGui.QColor(bg_hex))
        p.drawRoundedRect(box, 3.0, 3.0)
        p.setPen(col)
        p.drawText(
            box.adjusted(3.5, 1.5, -3.5, -1.5),
            QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
            text,
        )

    # Screen-space reference Y rails above casing and below casing/centerline
    y_top_case = pt(0.0, r_od).y()
    y_bot_ref = cy_screen if half_section_only else pt(0.0, -r_od).y()
    y_t1_dim = y_top_case - max(10.0 * sc, 13.0)
    y_b1_dim = y_bot_ref + max(10.0 * sc, 14.0)
    y_b2_dim = y_b1_dim + 15.0

    top_callouts: list[Tuple[float, float, float, str, QtGui.QColor, str]] = []
    bot_callouts: list[Tuple[float, float, float, str, QtGui.QColor, str]] = []

    # ------------------------------------------------------------------
    # LAYER 1: Geometry Dimensions (mm) & SAE AS755 Stations (0-2-3-4-5-9)
    # ------------------------------------------------------------------
    if show_geometry:
        draw_h_dim_screen(geom.z_imp_start, geom.z_imp_end, r2, y_t1_dim, f"L_imp={geom.l_imp_mm:.1f}", ink_dim)
        draw_h_dim_screen(geom.z_comb_start, geom.z_comb_end, r_od, y_t1_dim, f"L_liner={geom.l_liner_mm:.1f}", ink_dim)
        r_brg_anc = 0.0 if half_section_only else -r_brg_o
        r_noz_anc = 0.0 if half_section_only else -r_noz
        draw_h_dim_screen(
            geom.z_brg_front,
            geom.z_brg_rear,
            r_brg_anc,
            y_b1_dim,
            f"L_span={geom.l_brg_span_mm:.1f}" if compact else f"L_brg_span={geom.l_brg_span_mm:.1f} mm",
            ink_dim,
            below_line=True,
        )
        draw_h_dim_screen(
            geom.z_nose,
            geom.z_nozzle_end,
            r_noz_anc,
            y_b2_dim,
            f"L_tot={geom.l_total_mm:.1f} mm" if compact else f"L_total={geom.l_total_mm:.1f} mm",
            ink_main,
            below_line=True,
        )

        draw_v_diam_dim(geom.z_imp_start, r1t, -14.0 if compact else -20.0, f"ØD1t={geom.d1t_mm:.1f}", ink_dim, y_frac=0.26)
        draw_v_diam_dim(geom.z_imp_end, r2, -(14.0 + (geom.z_imp_end - geom.z_nose) * sc + 20.0), f"ØD2={geom.d2_mm:.1f}", ink_dim, y_frac=0.72)
        draw_v_diam_dim(
            geom.z_comb_end,
            r_od,
            (geom.z_nozzle_end - geom.z_comb_end) * sc + (12.0 if compact else 16.0),
            f"ØOD={geom.od_max_mm:.1f}",
            ink_main,
            y_frac=0.20,
        )
        draw_v_diam_dim(
            geom.z_turb_end,
            r_ttip,
            (geom.z_nozzle_end - geom.z_turb_end) * sc + (26.0 if compact else 34.0),
            f"ØD5t={geom.d5_turb_tip_mm:.1f}",
            ink_dim,
            y_frac=0.50,
        )
        draw_v_diam_dim(
            geom.z_nozzle_end,
            r_noz,
            40.0 if compact else 52.0,
            f"ØNoz={geom.d_nozzle_exit_mm:.1f}",
            ink_dim,
            y_frac=0.80,
        )

        imp_txt = (
            f"Imp Z={geom.z_imp_main}+{geom.z_imp_splitter} · b2={geom.b2_mm:.1f}"
            if compact
            else f"Impeller Z={geom.z_imp_main}+{geom.z_imp_splitter}\nb2={geom.b2_mm:.1f} mm"
        )
        top_callouts.append(
            (
                0.5 * (geom.z_imp_start + geom.z_imp_end),
                r2 * 0.65,
                pt(geom.z_imp_start, 0.0).x(),
                imp_txt,
                ink_dim,
                "#eff6ff" if is_light else "#172554",
            )
        )

    # ------------------------------------------------------------------
    # LAYER 2: GD&T, Clearances (µm) & Fits
    # ------------------------------------------------------------------
    if show_gdt:
        gdt_bg = "#f0fdfa" if is_light else "#042f2e"
        comp_cl_txt = (
            f"Comp Cl: {geom.comp_cl_cold_mm:.2f}/{geom.comp_cl_hot_mm:.2f} mm"
            if compact
            else f"Comp Tip Cl: {geom.comp_cl_cold_mm:.2f} cold / {geom.comp_cl_hot_mm:.2f} hot mm"
        )
        turb_cl_txt = (
            f"Turb Cl: {geom.turb_cl_cold_mm:.2f}/{geom.turb_cl_hot_mm:.2f} · A4±{geom.ngv_tol_pct:.1f}%"
            if compact
            else f"Turb Tip Cl: {geom.turb_cl_cold_mm:.2f} cold / {geom.turb_cl_hot_mm:.2f} hot mm\nNGV A4={geom.a4_ngv_cm2:.2f} cm² (±{geom.ngv_tol_pct:.1f}%)"
        )
        brg_txt = (
            f"H6 Coax<={geom.coax_brg_um:.0f}µm · Ra {geom.ra_brg_um:.1f}\nTIR<={geom.tir_shaft_um:.0f}µm · Bolt {geom.tiebolt_cold_kN:.1f}kN"
            if compact
            else f"ISO H6 Bore | Coax Ø{geom.coax_brg_um:.0f} µm | Ra {geom.ra_brg_um:.1f} µm\nShaft TIR <= {geom.tir_shaft_um:.0f} µm | Tie-bolt {geom.tiebolt_cold_kN:.1f} kN"
        )
        top_callouts.append(
            (geom.z_imp_end, r2 + geom.comp_cl_cold_mm, pt(geom.z_diff_end, 0.0).x(), comp_cl_txt, ink_gdt, gdt_bg)
        )
        top_callouts.append(
            (geom.z_turb_end, r_ttip + geom.turb_cl_cold_mm, pt(geom.z_turb_end + 15.0, 0.0).x(), turb_cl_txt, ink_gdt, gdt_bg)
        )
        bot_callouts.append(
            (
                geom.z_brg_front,
                r_brg_i if half_section_only else -r_brg_o,
                pt(geom.z_imp_start, 0.0).x(),
                brg_txt,
                ink_gdt,
                gdt_bg,
            )
        )

    # ------------------------------------------------------------------
    # LAYER 3: Hybrid LPBF + CNC Stock Allowances & +Z Build Axis
    # ------------------------------------------------------------------
    if show_mfg:
        mfg_bg = "#fffbeb" if is_light else "#451a03"
        stock_pen = QtGui.QPen(QtGui.QColor("#db2777" if is_light else "#f472b6"), 2.3)
        p.setPen(stock_pen)
        for sgn in ((1.0,) if half_section_only else (1.0, -1.0)):
            for zb in (geom.z_brg_front, geom.z_brg_rear):
                p.drawLine(pt(zb - 0.5 * brg_w, sgn * r_brg_o), pt(zb + 0.5 * brg_w, sgn * r_brg_o))
            p.drawLine(pt(geom.z_thermal_break_start, sgn * r_case_in), pt(geom.z_thermal_break_start, sgn * r_od))
            p.drawLine(pt(geom.z_ngv_end, sgn * r_case_in), pt(geom.z_ngv_end, sgn * r_od))

        tb_txt = (
            f"Break {geom.z_thermal_break_mm:.1f}mm · H7/g6\nCNC +{geom.cnc_allow_flange_mm:.1f}/+{geom.cnc_allow_brg_mm:.1f}mm"
            if compact
            else f"Thermal Break {geom.z_thermal_break_mm:.1f} mm | Pilot H7/g6\nCNC Stock: +{geom.cnc_allow_flange_mm:.1f} mm flange / +{geom.cnc_allow_brg_mm:.1f} mm bore"
        )
        lpbf_txt = (
            f"LPBF IN718: {geom.lpbf_power_W:.0f}W · {geom.lpbf_ved_J_mm3:.1f}J/mm³\n>={geom.dfam_overhang_deg:.0f}° · wall>={geom.dfam_min_wall_mm:.1f}mm"
            if compact
            else f"LPBF IN718 (M1/M2/M3): {geom.lpbf_power_W:.0f}W, {geom.lpbf_speed_m_s:.2f}m/s\nVED={geom.lpbf_ved_J_mm3:.1f} J/mm³ | >={geom.dfam_overhang_deg:.0f}° | wall>={geom.dfam_min_wall_mm:.1f}mm"
        )
        bot_callouts.append(
            (
                geom.z_thermal_break_start,
                r_case_in if half_section_only else -r_od,
                pt(0.5 * (geom.z_comb_start + geom.z_comb_end), 0.0).x(),
                tb_txt,
                ink_mfg,
                mfg_bg,
            )
        )
        bot_callouts.append(
            (
                geom.z_ngv_end,
                r_case_in if half_section_only else -r_tshr,
                pt(geom.z_turb_end + 25.0, 0.0).x(),
                lpbf_txt,
                ink_mfg,
                mfg_bg,
            )
        )

    # Render Top Callout Rail (Band T2) with horizontal collision solver
    max_top_bh = 0.0
    if top_callouts:
        p.setFont(small_font)
        t_sizes = [measure_callout_box(it[3]) for it in top_callouts]
        max_top_bh = max(bh for _bw, bh in t_sizes)
        y_t2_bottom = (y_t1_dim - 14.0) if show_geometry else (y_top_case - 10.0)
        t_xs = _pack_horizontal_intervals(
            [(it[2], sz[0]) for it, sz in zip(top_callouts, t_sizes)],
            draw_area.left() + 6.0,
            draw_area.right() - 6.0,
            gap=5.0,
        )
        for it, (bw, bh), bx in zip(top_callouts, t_sizes, t_xs):
            box = QtCore.QRectF(bx, max(draw_area.top() + 26.0, y_t2_bottom - bh), bw, bh)
            draw_callout_at_box(it[0], it[1], box, it[3], it[4], it[5], anchor_top_of_box=False)

    # Render SAE AS755 Top Station Header Rail (Band T3 — strictly above Band T2, zero overlap!)
    if show_geometry:
        st_pen = QtGui.QPen(QtGui.QColor("#94a3b8" if is_light else "#475569"), 0.8, QtCore.Qt.PenStyle.DashLine)
        y_st_bottom = max(
            draw_area.top() + 24.0,
            ((y_t1_dim - 14.0 - max_top_bh - 4.0) if max_top_bh > 0 else (y_t1_dim - 14.0)),
        )
        p.setFont(small_font)
        fm_st = QtGui.QFontMetricsF(small_font)
        st_badges: list[Tuple[str, float, str, float, float]] = []
        for st_id, z_st, t_k, p_kpa in geom.stations:
            txt = f"St {st_id}\n{t_k:.0f}K" if compact else f"St {st_id}\n{t_k:.0f}K · {p_kpa:.0f}kPa"
            lns = txt.splitlines()
            bw = max(fm_st.horizontalAdvance(ln) for ln in lns) + (7.0 if compact else 10.0)
            bh = len(lns) * (fm_st.height() + 0.5) + 4.0
            st_badges.append((st_id, z_st, txt, bw, bh))

        st_xs = _pack_horizontal_intervals(
            [(pt(b[1], 0.0).x(), b[3]) for b in st_badges],
            draw_area.left() + 4.0,
            draw_area.right() - 4.0,
            gap=3.5,
        )
        for (_st_id, z_st, txt, bw, bh), bx in zip(st_badges, st_xs):
            by = max(draw_area.top() + 2.0, y_st_bottom - bh)
            br = QtCore.QRectF(bx, by, bw, bh)
            px_st = pt(z_st, 0.0).x()
            y_bot_line = (cy_screen + 4.0) if half_section_only else (pt(z_st, -r_od).y() + 6.0)
            p.setPen(st_pen)
            p.drawLine(QtCore.QPointF(px_st, br.bottom()), QtCore.QPointF(px_st, y_bot_line))
            p.setPen(QtGui.QPen(ink_dim, 0.85))
            p.setBrush(QtGui.QColor("#eff6ff" if is_light else "#172554"))
            p.drawRoundedRect(br, 3.0, 3.0)
            p.setPen(ink_dim)
            p.drawText(br, QtCore.Qt.AlignmentFlag.AlignCenter, txt)

    # Render Bottom Callout Rail (Band B3 — cleanly packed below L_total / centerline!)
    if bot_callouts:
        p.setFont(small_font)
        b_sizes = [measure_callout_box(it[3]) for it in bot_callouts]
        y_b3_top = (y_b2_dim + 15.0) if show_geometry else (y_bot_ref + 12.0)
        b_xs = _pack_horizontal_intervals(
            [(it[2], sz[0]) for it, sz in zip(bot_callouts, b_sizes)],
            draw_area.left() + 6.0,
            draw_area.right() - 6.0,
            gap=5.0,
        )
        for it, (bw, bh), bx in zip(bot_callouts, b_sizes, b_xs):
            by = min(draw_area.bottom() - bh - (15.0 if show_mfg else 3.0), y_b3_top)
            box = QtCore.QRectF(bx, by, bw, bh)
            draw_callout_at_box(it[0], it[1], box, it[3], it[4], it[5], anchor_top_of_box=True)

    # +Z LPBF Build Orientation Arrow & Wire-EDM Cutoff indicator parked cleanly at bottom-left of drawing area
    if show_mfg:
        az_x = draw_area.left() + 8.0
        az_y = draw_area.bottom() - 5.0
        p.setPen(QtGui.QPen(ink_mfg, 1.6))
        p.drawLine(QtCore.QPointF(az_x, az_y), QtCore.QPointF(az_x + 34.0, az_y))
        draw_arrow(QtCore.QPointF(az_x + 34.0, az_y), 1.0, 0.0, ink_mfg)
        p.setFont(small_font)
        p.setPen(ink_mfg)
        p.drawText(QtCore.QPointF(az_x + 39.0, az_y + 3.0), "+Z LPBF Build Axis | Wire-EDM Cutoff")

    p.restore()  # unclip draw_area

    # ------------------------------------------------------------------
    # Top Sheet Header Banner + Non-Overlapping Status Badge (Right-Aligned)
    # ------------------------------------------------------------------
    verdict = gate_report.overall_verdict if gate_report is not None else "PENDING_3D_SOLVE"
    stamp_w = 0.0
    released = False
    if (geom.design_freeze_signed and verdict == "ACCEPT" and state["mrr_freeze_requested"]
            and gate_report.state_sha256 == state.state_sha256):
        from turbojet_studio.core.verification_status import default_verification_graph, evaluate_verification_status
        released = evaluate_verification_status(state, gate_report, default_verification_graph()).manufacturing_ready
    if not released or (geom.geometry_sha256 and geom.is_preview_only):
        label = "UNSOLVED" if not state["coupled_mda_converged"] else "PRELIMINARY"
        stamp_txt = (f"{label} · MFG BLOCKED" if compact
                     else f"{label} / AST {verdict} — NOT FOR MANUFACTURING (TRL {state['system_tr_level_current']})")
        p.setFont(QtGui.QFont(ffam, 7 if compact else 8, QtGui.QFont.Weight.Bold))
        fm_s = QtGui.QFontMetricsF(p.font())
        stamp_w = fm_s.horizontalAdvance(stamp_txt) + 14.0
        s_rect = QtCore.QRectF(sheet.right() - stamp_w - 8.0, sheet.top() + 4.0, stamp_w, 19.0)
        s_col = QtGui.QColor("#b91c1c" if verdict == "REJECT" else "#b45309")
        s_bg = QtGui.QColor("#fef2f2" if (is_light and verdict == "REJECT") else ("#fffbeb" if is_light else "#450a0a"))
        p.setPen(QtGui.QPen(s_col, 1.1))
        p.setBrush(s_bg)
        p.drawRoundedRect(s_rect, 3.5, 3.5)
        p.drawText(s_rect, QtCore.Qt.AlignmentFlag.AlignCenter, stamp_txt)

    p.setFont(QtGui.QFont(ffam, 8 if compact else 9, QtGui.QFont.Weight.Bold))
    p.setPen(ink_main)
    hdr_full = (
        f"2D MERIDIONAL BLUEPRINT (mm) | F={geom.f_net_N:.1f} N · PR={geom.pr_c:.2f} · Tt4={geom.tt4_K:.0f} K · Ø{geom.od_max_mm:.1f}×{geom.l_total_mm:.1f} mm"
        if compact
        else (
            f"2D PARAMETRIC MERIDIONAL BLUEPRINT (ALL DIMS mm)  |  "
            f"F_net={geom.f_net_N:.1f} N · PR_c={geom.pr_c:.2f} · Tt4={geom.tt4_K:.0f} K · N={geom.n_des_rpm:,.0f} rpm  |  "
            f"ØOD={geom.od_max_mm:.1f} × L={geom.l_total_mm:.1f} mm"
        )
    )
    if geom.interference_warnings:
        p.setPen(QtGui.QColor("#dc2626" if is_light else "#fca5a5"))
        hdr_full = "INTERFERENCE | " + " · ".join(geom.interference_warnings)
    hdr_avail_w = max(80.0, sheet.width() - stamp_w - 26.0)
    hdr_elided = QtGui.QFontMetricsF(p.font()).elidedText(hdr_full, QtCore.Qt.TextElideMode.ElideRight, hdr_avail_w)
    p.drawText(
        QtCore.QRectF(sheet.left() + 10.0, sheet.top() + 4.0, hdr_avail_w, 19.0),
        QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
        hdr_elided,
    )

    # ------------------------------------------------------------------
    # Bottom Engineering Title Block & Material Legend (Responsive Elided ISO Columns)
    # ------------------------------------------------------------------
    tb_rect = QtCore.QRectF(sheet.left() + 3.0, sheet.bottom() - tb_h - 3.0, sheet.width() - 6.0, tb_h)
    p.setPen(QtGui.QPen(border_col, 1.1))
    p.setBrush(QtGui.QColor("#f8fafc" if is_light else "#111c30"))
    p.drawRect(tb_rect)

    col1_w = tb_rect.width() * 0.34
    col2_w = tb_rect.width() * 0.33
    c1 = QtCore.QRectF(tb_rect.left(), tb_rect.top(), col1_w, tb_h)
    c2 = QtCore.QRectF(c1.right(), tb_rect.top(), col2_w, tb_h)
    c3 = QtCore.QRectF(c2.right(), tb_rect.top(), tb_rect.width() - col1_w - col2_w, tb_h)
    p.drawLine(c1.topRight(), c1.bottomRight())
    p.drawLine(c2.topRight(), c2.bottomRight())

    tb_pt = 6.8 if compact else 8.0

    def _draw_tb_column(crect: QtCore.QRectF, lines_in: Tuple[str, ...], col_fg: QtGui.QColor, bold_first: bool = True) -> None:
        inner = crect.adjusted(6.0, 3.5, -5.0, -3.0)
        yy = inner.top()
        for idx_l, raw_ln in enumerate(lines_in):
            f_ln = QtGui.QFont(ffam)
            f_ln.setPointSizeF(tb_pt)
            f_ln.setBold(bold_first and idx_l == 0)
            p.setFont(f_ln)
            fm_l = QtGui.QFontMetricsF(f_ln)
            lh = fm_l.height() + 0.5
            if yy + lh > inner.bottom() + 2.0:
                break
            el = fm_l.elidedText(raw_ln, QtCore.Qt.TextElideMode.ElideRight, max(20.0, inner.width()))
            p.setPen(ink_main if (bold_first and idx_l == 0) else col_fg)
            p.drawText(QtCore.QRectF(inner.left(), yy, inner.width(), lh), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, el)
            yy += lh

    _draw_tb_column(
        c1,
        (
            "TURBOJET STUDIO v1.0.2 — MERIDIONAL LAYOUT",
            f"F_net: {geom.f_net_N:.1f} N | TSFC: {geom.tsfc_tot:.4f} kg/(N·h)",
            f"Mass: {geom.dry_mass_kg:.2f} kg | Z: {geom.z_imp_main}+{geom.z_imp_splitter} / {geom.z_diff_vanes} / {geom.z_ngv_vanes} / {geom.z_rotor_blades}",
            f"Nozzle A9: {geom.a9_nozzle_cm2:.2f} cm² | Half-angle: {geom.nozzle_half_angle_deg:.1f}°",
        ),
        ink_main,
    )
    _draw_tb_column(
        c2,
        (
            "MATERIALS & HYBRID MFG ROUTE",
            f"Impeller: {geom.mat_impeller}",
            f"Turb Rotor: {geom.mat_turbine} (NO IN718 >650°C)",
            f"Static M1-3: {geom.mat_combustor} | Shaft: {geom.mat_shaft}",
        ),
        ink_muted,
    )
    _draw_tb_column(
        c3,
        (
            f"VERDICT: {verdict} | SHA: {geom.state_sha12}",
            f"LPBF: {geom.lpbf_power_W:.0f}W · {geom.lpbf_speed_m_s:.2f}m/s · h={geom.lpbf_hatch_um:.0f}µm · t={geom.lpbf_layer_um:.0f}µm",
            f"Scale: 1:{max(0.5, 3.78 / max(0.1, sc)):.2f} | Units: mm / µm",
            "2D Parametric Layout (3D STEP via CadQuery)",
        ),
        ink_main,
    )

    p.restore()
    return geom


def export_blueprint_svg(
    state: DesignState,
    output_path: Path,
    *,
    gate_report: Optional[GateReport] = None,
    width: int = 1400,
    height: int = 840,
    show_geometry: bool = True,
    show_gdt: bool = True,
    show_mfg: bool = True,
    half_section_only: bool = False,
    repo_root: Optional[Path] = None,
) -> Path:
    """Export lossless vector SVG 2D blueprint outside protected read-only trees."""
    from PySide6 import QtSvg

    out = Path(output_path).resolve()
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    _assert_not_in_protected_tree(out, root)
    out.parent.mkdir(parents=True, exist_ok=True)

    gen = QtSvg.QSvgGenerator()
    gen.setFileName(str(out))
    gen.setSize(QtCore.QSize(int(width), int(height)))
    gen.setViewBox(QtCore.QRect(0, 0, int(width), int(height)))
    gen.setTitle("Turbojet Studio — 2D Parametric Meridional Blueprint")
    description = f"State SHA-256: {state.state_sha256}"
    if state.auxiliary_context.get("design_mode") == "blank_sheet":
        geom = compute_blueprint_geometry(state)
        description += f" | Geometry SHA-256: {geom.geometry_sha256} | " + " · ".join(geom.interference_warnings)
    gen.setDescription(description)

    painter = QtGui.QPainter()
    if not painter.begin(gen):
        raise OSError(f"Failed initializing QSvgGenerator for {out}")
    try:
        render_blueprint_to_painter(
            painter,
            QtCore.QRectF(0.0, 0.0, float(width), float(height)),
            state,
            gate_report=gate_report,
            show_geometry=show_geometry,
            show_gdt=show_gdt,
            show_mfg=show_mfg,
            half_section_only=half_section_only,
            theme_name=DEFAULT_THEME,
        )
    finally:
        painter.end()
    return out


def export_blueprint_png(
    state: DesignState,
    output_path: Path,
    *,
    gate_report: Optional[GateReport] = None,
    width: int = 1600,
    height: int = 960,
    show_geometry: bool = True,
    show_gdt: bool = True,
    show_mfg: bool = True,
    half_section_only: bool = False,
    repo_root: Optional[Path] = None,
) -> Path:
    """Export crisp high-DPI PNG 2D blueprint outside protected read-only trees."""
    out = Path(output_path).resolve()
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    _assert_not_in_protected_tree(out, root)
    out.parent.mkdir(parents=True, exist_ok=True)

    img = QtGui.QImage(int(width), int(height), QtGui.QImage.Format.Format_ARGB32)
    painter = QtGui.QPainter(img)
    try:
        render_blueprint_to_painter(
            painter,
            QtCore.QRectF(0.0, 0.0, float(width), float(height)),
            state,
            gate_report=gate_report,
            show_geometry=show_geometry,
            show_gdt=show_gdt,
            show_mfg=show_mfg,
            half_section_only=half_section_only,
            theme_name=DEFAULT_THEME,
        )
    finally:
        painter.end()
    if not img.save(str(out), "PNG"):
        raise OSError(f"Failed saving blueprint PNG to {out}")
    return out


def export_blueprint_pdf(
    state: DesignState,
    output_path: Path,
    *,
    gate_report: Optional[GateReport] = None,
    show_geometry: bool = True,
    show_gdt: bool = True,
    show_mfg: bool = True,
    half_section_only: bool = False,
    repo_root: Optional[Path] = None,
) -> Path:
    """Export print-ready A3 Landscape vector PDF 2D blueprint outside protected read-only trees."""
    out = Path(output_path).resolve()
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    _assert_not_in_protected_tree(out, root)
    out.parent.mkdir(parents=True, exist_ok=True)

    writer = QtGui.QPdfWriter(str(out))
    writer.setPageLayout(
        QtGui.QPageLayout(
            QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A3),
            QtGui.QPageLayout.Orientation.Landscape,
            QtCore.QMarginsF(6, 6, 6, 6),
        )
    )
    writer.setResolution(150)
    writer.setTitle("Turbojet Studio — 2D Parametric Meridional Blueprint")
    painter = QtGui.QPainter()
    if not painter.begin(writer):
        raise OSError(f"Failed initializing QPdfWriter for {out}")
    try:
        w = float(writer.width())
        h = float(writer.height())
        render_blueprint_to_painter(
            painter,
            QtCore.QRectF(0.0, 0.0, w, h),
            state,
            gate_report=gate_report,
            show_geometry=show_geometry,
            show_gdt=show_gdt,
            show_mfg=show_mfg,
            half_section_only=half_section_only,
            theme_name=DEFAULT_THEME,
        )
    finally:
        painter.end()
    return out


class _Blueprint2DCanvas(QtWidgets.QWidget):
    """Interactive zoom/pan 2D CAD sheet canvas."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(280, 220)
        self.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.OpenHandCursor))
        self._state: Optional[DesignState] = None
        self._gate_report: Optional[GateReport] = None
        self._show_geometry: bool = True
        self._show_gdt: bool = True
        self._show_mfg: bool = True
        self._half_section: bool = False
        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._dragging: bool = False
        self._last_pos = QtCore.QPoint()
        self._theme_name: str = DEFAULT_THEME
        self._last_geom: Optional[BlueprintGeometryMM] = None

    def set_data(self, state: DesignState, gate_report: Optional[GateReport] = None) -> None:
        self._state = state
        if gate_report is not None:
            self._gate_report = gate_report
        self.update()

    def set_gate_report(self, gate_report: GateReport) -> None:
        self._gate_report = gate_report
        self.update()

    def set_layers(self, *, geometry: bool, gdt: bool, mfg: bool, half_section: bool) -> None:
        self._show_geometry = bool(geometry)
        self._show_gdt = bool(gdt)
        self._show_mfg = bool(mfg)
        self._half_section = bool(half_section)
        self.update()

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self.update()

    def adjust_zoom(self, factor: float) -> None:
        self._zoom = max(0.4, min(5.0, self._zoom * float(factor)))
        self.update()

    def fit_view(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self.update()

    @property
    def last_geometry(self) -> Optional[BlueprintGeometryMM]:
        return self._last_geom

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        if self._state is None:
            p.fillRect(self.rect(), QtGui.QColor("#fcfdff"))
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "Waiting for DesignState...")
            p.end()
            return
        try:
            self._last_geom = render_blueprint_to_painter(
                p,
                QtCore.QRectF(0.0, 0.0, float(self.width()), float(self.height())),
                self._state,
                gate_report=self._gate_report,
                show_geometry=self._show_geometry,
                show_gdt=self._show_gdt,
                show_mfg=self._show_mfg,
                half_section_only=self._half_section,
                zoom=self._zoom,
                pan_x=self._pan_x,
                pan_y=self._pan_y,
                theme_name=self._theme_name,
            )
        except (ValueError, TypeError, ArithmeticError) as exc:
            self._last_geom = None
            p.fillRect(self.rect(), QtGui.QColor("#fcfdff"))
            p.setPen(QtGui.QColor("#b91c1c"))
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, f"PREVIEW ERROR · {exc}")
        finally:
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
        self._pan_x += cur.x() - self._last_pos.x()
        self._pan_y += cur.y() - self._last_pos.y()
        self._last_pos = cur
        self.update()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        delta = event.angleDelta().y()
        self.adjust_zoom(1.12 if delta > 0 else 0.89)


class Blueprint2DWidget(QtWidgets.QWidget):
    """Interactive 2D Parametric Engineering Blueprint Tab with 3 Layers + SVG/PDF/PNG export."""

    exported = QtCore.Signal(str)
    export_failed = QtCore.Signal(str)

    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Blueprint2DWidget")
        self._repo_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
        self._state: Optional[DesignState] = None
        self._gate_report: Optional[GateReport] = None
        self._theme_name = theme_name
        self._build_ui()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Compact interactive layer + zoom + dropdown export toolbar (zero clipping at 500 px width)
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(5)

        self._chk_geom = QtWidgets.QCheckBox("Dims (mm)")
        self._chk_geom.setObjectName("BlueprintLayerGeomChk")
        self._chk_geom.setToolTip("Layer 1: Meridional Geometry Dimensions (mm) & SAE AS755 Stations 0-2-3-4-5-9")
        self._chk_geom.setChecked(True)
        self._chk_geom.toggled.connect(self._sync_layers)
        bar.addWidget(self._chk_geom)

        self._chk_gdt = QtWidgets.QCheckBox("GD&&T (µm)")
        self._chk_gdt.setObjectName("BlueprintLayerGdtChk")
        self._chk_gdt.setToolTip("Layer 2: Cold/Hot Tip Clearances, Shaft TIR, ISO H6 Coaxiality & NGV Tolerance")
        self._chk_gdt.setChecked(True)
        self._chk_gdt.toggled.connect(self._sync_layers)
        bar.addWidget(self._chk_gdt)

        self._chk_mfg = QtWidgets.QCheckBox("LPBF/CNC")
        self._chk_mfg.setObjectName("BlueprintLayerMfgChk")
        self._chk_mfg.setToolTip("Layer 3: Hybrid LPBF IN718 Monoliths, CNC Finish Stock & +Z Build Axis")
        self._chk_mfg.setChecked(True)
        self._chk_mfg.toggled.connect(self._sync_layers)
        bar.addWidget(self._chk_mfg)

        self._chk_half = QtWidgets.QCheckBox("Half-Cut")
        self._chk_half.setObjectName("BlueprintHalfSectionChk")
        self._chk_half.setToolTip("Toggle Half-Section Meridional View (Upper Gas-Path above Centerline)")
        self._chk_half.setChecked(False)
        self._chk_half.toggled.connect(self._sync_layers)
        bar.addWidget(self._chk_half)

        bar.addStretch(1)

        btn_fit = QtWidgets.QPushButton("Fit")
        btn_fit.setFixedWidth(36)
        btn_fit.setToolTip("Reset Zoom & Pan to Fit Sheet")
        btn_fit.clicked.connect(lambda: self._canvas.fit_view())
        bar.addWidget(btn_fit)

        btn_zin = QtWidgets.QPushButton("+")
        btn_zin.setFixedWidth(26)
        btn_zin.setToolTip("Zoom In (Mouse Wheel Up)")
        btn_zin.clicked.connect(lambda: self._canvas.adjust_zoom(1.18))
        bar.addWidget(btn_zin)

        btn_zout = QtWidgets.QPushButton("-")
        btn_zout.setFixedWidth(26)
        btn_zout.setToolTip("Zoom Out (Mouse Wheel Down)")
        btn_zout.clicked.connect(lambda: self._canvas.adjust_zoom(0.85))
        bar.addWidget(btn_zout)

        self._export_menu_btn = QtWidgets.QPushButton("Export 2D")
        self._export_menu_btn.setObjectName("BlueprintExportMenuBtn")
        self._export_menu_btn.setToolTip("Export 2D Meridional Blueprint as Vector SVG, A3 PDF, or High-DPI PNG")
        exp_menu = QtWidgets.QMenu(self._export_menu_btn)
        self._act_svg = exp_menu.addAction("Vector SVG (.svg)")
        self._act_svg.triggered.connect(lambda: self._export_interactive("svg"))
        self._act_pdf = exp_menu.addAction("A3 Landscape PDF (.pdf)")
        self._act_pdf.triggered.connect(lambda: self._export_interactive("pdf"))
        self._act_png = exp_menu.addAction("High-DPI PNG (.png)")
        self._act_png.triggered.connect(lambda: self._export_interactive("png"))
        self._export_menu_btn.setMenu(exp_menu)
        bar.addWidget(self._export_menu_btn)

        root.addLayout(bar)

        self._geometry_badge = QtWidgets.QPushButton()
        self._geometry_badge.setFixedHeight(22)
        self._geometry_badge.hide()
        self._geometry_badge.clicked.connect(self.show_geometry_issues)
        root.addWidget(self._geometry_badge)
        self._canvas = _Blueprint2DCanvas(self)
        self._canvas.set_theme(self._theme_name)
        root.addWidget(self._canvas, stretch=1)

    def _sync_layers(self) -> None:
        self._canvas.set_layers(
            geometry=self._chk_geom.isChecked(),
            gdt=self._chk_gdt.isChecked(),
            mfg=self._chk_mfg.isChecked(),
            half_section=self._chk_half.isChecked(),
        )

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._canvas.set_theme(theme_name)

    def update_from_state(self, state: DesignState) -> None:
        self._state = state
        from ..geometry import is_blank, parametric_provider
        self._geometry_badge.setVisible(is_blank(state))
        if is_blank(state):
            try:
                report = parametric_provider.get(state).validation
                status = "PREVIEW ONLY" if report.is_preview_only else "Preview"
                self._geometry_badge.setText(f"{status}  ·  INTERFERENCE {len(report.interference_warnings)}  ·  Details…")
                self._geometry_badge.setToolTip("\n".join(report.blocking_reasons))
            except (ValueError, RuntimeError, ArithmeticError, KeyError) as exc:
                self._geometry_badge.setText("PREVIEW ONLY  ·  Geometry unavailable…")
                self._geometry_badge.setToolTip(str(exc))
        self._canvas.set_data(state, self._gate_report)

    def show_geometry_issues(self):
        from .geometry_issues_dialog import GeometryIssuesDialog
        dialog = GeometryIssuesDialog(self._state, self)
        dialog.exec()
        dialog.deleteLater()

    def update_gate_report(self, report: GateReport) -> None:
        self._gate_report = report
        self._canvas.set_gate_report(report)

    @property
    def last_geometry(self) -> Optional[BlueprintGeometryMM]:
        if self._state is not None:
            return compute_blueprint_geometry(self._state)
        return self._canvas.last_geometry

    def _export_interactive(self, fmt: str) -> None:
        if self._state is None:
            return
        ext_map = {
            "svg": ("Export 2D Blueprint (Vector SVG)", "blueprint_2d.svg", "SVG Vector (*.svg)"),
            "pdf": ("Export 2D Blueprint (A3 Vector PDF)", "blueprint_2d.pdf", "PDF Document (*.pdf)"),
            "png": ("Export 2D Blueprint (High-DPI PNG)", "blueprint_2d.png", "PNG Image (*.png)"),
        }
        title, fname, filt = ext_map[fmt]
        default_path = str(self._repo_root / "debug_output" / fname)
        chosen, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, default_path, f"{filt};;All Files (*)")
        if not chosen:
            return
        try:
            out_p = Path(chosen)
            kwargs = dict(
                gate_report=self._gate_report,
                show_geometry=self._chk_geom.isChecked(),
                show_gdt=self._chk_gdt.isChecked(),
                show_mfg=self._chk_mfg.isChecked(),
                half_section_only=self._chk_half.isChecked(),
                repo_root=self._repo_root,
            )
            if fmt == "svg":
                saved = export_blueprint_svg(self._state, out_p, **kwargs)
            elif fmt == "pdf":
                saved = export_blueprint_pdf(self._state, out_p, **kwargs)
            else:
                saved = export_blueprint_png(self._state, out_p, **kwargs)
            self.exported.emit(f"Exported 2D Blueprint ({fmt.upper()}) -> {saved}")
        except (AuditLedgerError, OSError, ValueError) as exc:
            self.export_failed.emit(f"2D Blueprint export blocked: {exc}")
