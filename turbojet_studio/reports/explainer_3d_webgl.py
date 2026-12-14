"""Self-Contained Offline WebGL2 Interactive 3D Single-Shaft Turbojet Explainer.

Generates a single zero-dependency, zero-CDN HTML5 + WebGL2 file (~400-500 KB) directly from:
  - All 10 read-only watertight binary STL solids in `cad/mesh/` (quantized uint16 + gzip + Base64,
    decompressed natively in-browser via `DecompressionStream('gzip')`, <= 0.002 mm accuracy).
  - Live immutable `DesignState` (690 parameters across 01..08: SAE AS755 stations 0-2-3-4-5-9,
    real-gas temperatures/pressures, speed, clearances, fuel injection architecture, turbine arch).
  - SHA-256 verified literature grounding (#089 Fig. 2-3, #086 Fig. 10-11, #107 Fig. 1, #108 Fig. 2,
    #001 Fig. 6, #007, #010, #013, #018, #019, #022).

Strictly read-only on `cad/`, `JE-180`, `papers/`, and `docs/software_specs/`: refuses writes
inside protected directories via `_assert_not_in_protected_tree`.
"""

from __future__ import annotations

import base64
import gzip
import json
import math
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from ..geometry import is_blank, parametric_provider, provider_for

from turbojet_studio.core.ast_gate_engine import GateReport
from turbojet_studio.core.audit_ledger import AuditLedger, _assert_not_in_protected_tree
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import default_repo_root

_STL_RECORD_DTYPE = np.dtype(
    [("normal", "<f4", (3,)), ("verts", "<f4", (3, 3)), ("attr", "<u2")],
    align=False,
)


def _load_binary_stl_numpy(path: Path) -> np.ndarray:
    """Pure-NumPy zero-Qt binary/ASCII STL reader returning float32 `(N, 3, 3)` in mm."""
    raw = path.read_bytes()
    if len(raw) < 84:
        raise ValueError(f"STL file too small ({len(raw)} bytes): {path}")
    n_tris = struct.unpack_from("<I", raw, 80)[0]
    expected_len = 84 + n_tris * 50
    if len(raw) >= expected_len and n_tris > 0:
        records = np.frombuffer(raw, dtype=_STL_RECORD_DTYPE, count=n_tris, offset=84)
        return np.array(records["verts"], dtype=np.float32, copy=True)

    verts: List[List[float]] = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            if len(parts) >= 4:
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
    n = len(verts) // 3
    if n == 0:
        raise ValueError(f"No readable triangles in STL: {path}")
    return np.asarray(verts[: n * 3], dtype=np.float32).reshape(n, 3, 3)


def _extract_sae_station_rows(state: DesignState) -> List[Dict[str, Any]]:
    """Pure-Python canonical SAE AS755 Station 0-2-3-4-5-9 rows (zero Qt import)."""
    T0 = _sf(state, "T0_K", 288.15)
    P0_kPa = _sf(state, "P0_Pa", 101325.0) / 1000.0
    Tt2 = _sf(state, "Tt2_K", 288.15)
    Pt2_kPa = _sf(state, "Pt2_Pa", 100000.0) / 1000.0
    Tt3 = _sf(state, "Tt3_K", 480.0)
    Pt3_kPa = _sf(state, "Pt3_Pa", 455000.0) / 1000.0
    Tt4 = _sf(state, "Tt4_K", 1200.0)
    Pt4_kPa = _sf(state, "Pt4_Pa", 435000.0) / 1000.0
    Tt5 = _sf(state, "Tt5_K", 990.0)
    Pt5_kPa = _sf(state, "Pt5_Pa", 200000.0) / 1000.0
    T9 = _sf(state, "T9_K", 850.0)
    npr = _sf(state, "NPR", 2.0)
    npr_crit = _sf(state, "nozzle_npr_crit", 1.85)
    choked = bool(state.get("nozzle_choked_sls", False))
    rec = _sf(state, "tailpipe_pt_recovery", 0.985)
    P9_kPa = (Pt5_kPa * rec / max(1.0, npr_crit)) if choked else P0_kPa
    return [
        {
            "station": "0",
            "label": "Ambient / Free-Stream",
            "T_K": T0,
            "T_C": T0 - 273.15,
            "P_kPa": P0_kPa,
            "metric": f"alt={_sf(state, 'alt_m', 0.0):.0f} m | M0={_sf(state, 'M0', 0.0):.2f}",
        },
        {
            "station": "2",
            "label": "Compressor Inlet",
            "T_K": Tt2,
            "T_C": Tt2 - 273.15,
            "P_kPa": Pt2_kPa,
            "metric": f"pi_in={_sf(state, 'pi_inlet', 0.99):.3f} | mdot={_sf(state, 'mdot_air_kg_s', 1.35):.3f} kg/s",
        },
        {
            "station": "3",
            "label": "Compressor / Diffuser Exit",
            "T_K": Tt3,
            "T_C": Tt3 - 273.15,
            "P_kPa": Pt3_kPa,
            "metric": f"PR_c={_sf(state, 'PR_c', 4.5):.3f} | eta_c={_sf(state, 'eta_c_is', 0.77):.4f}",
        },
        {
            "station": "4",
            "label": "Combustor Exit / NGV Inlet",
            "T_K": Tt4,
            "T_C": Tt4 - 273.15,
            "P_kPa": Pt4_kPa,
            "metric": f"dP/P={100.0 * _sf(state, 'combustor_dp_frac', 0.045):.2f}% | FAR={_sf(state, 'far_combustor', 0.02):.4f}",
        },
        {
            "station": "5",
            "label": "Turbine Exit (EGT)",
            "T_K": Tt5,
            "T_C": Tt5 - 273.15,
            "P_kPa": Pt5_kPa,
            "metric": f"PR_t={_sf(state, 'PR_t', 2.1):.3f} | N={_sf(state, 'N_des_rpm', 56000.0):,.0f} rpm",
        },
        {
            "station": "9",
            "label": "Nozzle Exit Plane",
            "T_K": T9,
            "T_C": T9 - 273.15,
            "P_kPa": P9_kPa,
            "metric": f"V9={_sf(state, 'V9_m_s', 590.0):.1f} m/s | NPR={npr:.3f} | F={_sf(state, 'F_net_N', 800.0):.1f} N",
        },
    ]

# Exact 10 read-only STL solids in cad/mesh/ with mechanical grouping & exploded-view Z offsets (mm).
# Note: `crossover_diffuser_vanes` is merged inside `static_monolith_1_front_diffuser` and `turbine_ngv`
# is merged inside `static_monolith_2_combustor_ngv`; marking them `detail_overlay=True` avoids z-fighting
# when assembled opaque and highlights them vividly during X-Ray or Exploded inspection!
EXPLAINER_STL_SPECS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "pmg_nose_rotor",
        "name_vi": "Mũi khởi động & Máy phát PMG",
        "name_en": "PMG Nose Rotor & Spinner",
        "pin_short": "St 0-2: Mũi PMG",
        "pin_side": "top",
        "group": "rotor",
        "color": "#38bdf8",
        "is_static": False,
        "spins": True,
        "detail_overlay": False,
        "explode_z_mm": -160.0,
        "pin_engine_mm": [20.0, 0.0, 18.0],
        "station_tag": "St 0-2",
        "papers": "#089 Fig. 2 (tr. 3), #001 Fig. 7 (tr. 3)",
    },
    {
        "id": "static_monolith_1_front_diffuser",
        "name_vi": "Khối tĩnh M1: Cửa hút + Vỏ nén + Khuếch tán",
        "name_en": "M1: Intake Shroud + Diffuser (LPBF IN718)",
        "pin_short": "M1: Cửa hút & Vỏ nén",
        "pin_side": "bottom",
        "group": "stator",
        "color": "#d97706",
        "is_static": True,
        "spins": False,
        "detail_overlay": False,
        "explode_z_mm": -105.0,
        "pin_engine_mm": [-92.0, 0.0, 82.0],
        "station_tag": "St 2-3",
        "papers": "#089 Fig. 2 (tr. 3), #010, #108 Fig. 2 (tr. 3)",
    },
    {
        "id": "impeller_mixed_flow",
        "name_vi": "Bánh nén hỗn hợp (Impeller)",
        "name_en": "Mixed-Flow Impeller (Ti-6Al-4V CNC)",
        "pin_short": "St 2-3: Bánh nén",
        "pin_side": "top",
        "group": "rotor",
        "color": "#2563eb",
        "is_static": False,
        "spins": True,
        "detail_overlay": False,
        "explode_z_mm": -55.0,
        "pin_engine_mm": [66.0, 0.0, 88.0],
        "station_tag": "St 2-3",
        "papers": "#007, #010, #086 Fig. 10 (tr. 11)",
    },
    {
        "id": "crossover_diffuser_vanes",
        "name_vi": "Cánh khuếch tán & Nắn dòng (25 cánh)",
        "name_en": "Crossover Diffuser & Deswirl Vanes",
        "pin_short": "St 3: 25 Cánh khuếch tán",
        "pin_side": "top",
        "group": "stator_detail",
        "color": "#14b8a6",
        "is_static": True,
        "spins": False,
        "detail_overlay": True,
        "explode_z_mm": -25.0,
        "pin_engine_mm": [96.0, 0.0, 136.0],
        "station_tag": "St 3",
        "papers": "#010, #012, #089 Fig. 2 (tr. 3)",
    },
    {
        "id": "bearings_7004_pair",
        "name_vi": "Cặp Ổ bi Gốm lai 7004C (Trước & Sau)",
        "name_en": "ISO 7004C Hybrid Ceramic Bearings",
        "pin_short": "Ổ bi gốm 7004C",
        "pin_side": "bottom",
        "group": "bearing",
        "color": "#10b981",
        "is_static": False,
        "spins": False,
        "detail_overlay": False,
        "explode_z_mm": 0.0,
        "pin_engine_mm": [-24.0, 0.0, 152.0],
        "station_tag": "Trục / Ổ bi",
        "papers": "#022 Table II, #089 Fig. 3 (tr. 4)",
    },
    {
        "id": "shaft_hollow_drum",
        "name_vi": "Trục rỗng chính & Bu-lông kéo tâm",
        "name_en": "Hollow Drum Shaft + Tie-Bolt",
        "pin_short": "Trục rỗng chính",
        "pin_side": "bottom",
        "group": "rotor",
        "color": "#94a3b8",
        "is_static": False,
        "spins": True,
        "detail_overlay": False,
        "explode_z_mm": 0.0,
        "pin_engine_mm": [-20.0, 0.0, 212.0],
        "station_tag": "Trục chính",
        "papers": "#086 Fig. 10 (tr. 11), #089 Fig. 3 (tr. 4)",
    },
    {
        "id": "static_monolith_2_combustor_ngv",
        "name_vi": "Khối tĩnh M2: Vỏ ngoài + Buồng đốt vòng + Ống bay hơi",
        "name_en": "M2: Casing + Annular Combustor + Vaporizers (LPBF)",
        "pin_short": "M2: Buồng đốt vòng",
        "pin_side": "top",
        "group": "stator",
        "color": "#ea580c",
        "is_static": True,
        "spins": False,
        "detail_overlay": False,
        "explode_z_mm": 55.0,
        "pin_engine_mm": [108.0, 0.0, 210.0],
        "station_tag": "St 3-4",
        "papers": "#013 Fig. 1, #086 Fig. 11 (tr. 12), #089 Fig. 2-3",
    },
    {
        "id": "turbine_ngv",
        "name_vi": "Vòng cánh hướng dòng tĩnh Turbine (NGV)",
        "name_en": "Turbine Nozzle Guide Vanes (NGV)",
        "pin_short": "St 4: Cánh tĩnh NGV",
        "pin_side": "bottom",
        "group": "stator_detail",
        "color": "#f59e0b",
        "is_static": True,
        "spins": False,
        "detail_overlay": True,
        "explode_z_mm": 115.0,
        "pin_engine_mm": [-74.0, 0.0, 272.0],
        "station_tag": "St 4",
        "papers": "#018 (tr. 3, 6), #019, #038 (tr. 17)",
    },
    {
        "id": "turbine_rotor_blisk",
        "name_vi": "Bánh Turbine 1 tầng (Blisk)",
        "name_en": "Single-Stage Turbine Rotor Blisk (IN713C)",
        "pin_short": "St 4-5: Bánh Turbine",
        "pin_side": "top",
        "group": "rotor",
        "color": "#dc2626",
        "is_static": False,
        "spins": True,
        "detail_overlay": False,
        "explode_z_mm": 165.0,
        "pin_engine_mm": [76.0, 0.0, 291.0],
        "station_tag": "St 4-5",
        "papers": "#018, #019, #020, #107 Fig. 1 (tr. 2)",
    },
    {
        "id": "static_monolith_3_exhaust_nozzle",
        "name_vi": "Khối tĩnh M3: Vỏ Turbine + Chóp đuôi + Loa phụt",
        "name_en": "M3: Shroud + Convergent Exhaust Nozzle (LPBF)",
        "pin_short": "M3: Loa phụt hội tụ",
        "pin_side": "bottom",
        "group": "stator",
        "color": "#64748b",
        "is_static": True,
        "spins": False,
        "detail_overlay": False,
        "explode_z_mm": 225.0,
        "pin_engine_mm": [-72.0, 0.0, 342.0],
        "station_tag": "St 5-9",
        "papers": "#086 Fig. 9-10 (tr. 11), #033, #037",
    },
)


@dataclass(frozen=True, slots=True)
class PackedMeshStats:
    part_id: str
    triangle_count: int
    compressed_bytes: int
    overhang_lt45_pct: float


def pack_stl_mesh_quantized_gzip(triangles_mm: np.ndarray) -> Dict[str, Any]:
    """Quantize triangle vertices `(N, 3, 3)` in mm to uint16 + gzip + Base64 (< 0.002 mm error)."""
    tris = np.asarray(triangles_mm, dtype=np.float32)
    if tris.ndim != 3 or tris.shape[1:] != (3, 3) or tris.shape[0] == 0:
        raise ValueError(f"Expected non-empty triangles shape (N, 3, 3), got {tris.shape}")

    n_tris = int(tris.shape[0])
    v0 = tris[:, 0, :]
    v1 = tris[:, 1, :]
    v2 = tris[:, 2, :]
    cross = np.cross(v1 - v0, v2 - v0).astype(np.float64)
    mag = np.linalg.norm(cross, axis=1)
    safe_mag = np.maximum(mag, 1e-12)
    nz_u = cross[:, 2] / safe_mag
    centroids_z = (v0[:, 2] + v1[:, 2] + v2[:, 2]) / 3.0
    z_min = float(tris[:, :, 2].min())
    elev_deg = np.degrees(np.arccos(np.clip(np.abs(nz_u), 0.0, 1.0)))
    overhang_mask = (nz_u < -0.05) & (centroids_z > (z_min + 2.0)) & (elev_deg < 44.5)
    areas = 0.5 * mag
    ov_pct = float(100.0 * areas[overhang_mask].sum() / max(1e-6, float(areas.sum())))

    flat_v = tris.reshape(-1, 3)
    bmin = flat_v.min(axis=0).astype(np.float64)
    bmax = flat_v.max(axis=0).astype(np.float64)
    span = np.maximum(bmax - bmin, 1e-6)
    quant = np.round((flat_v.astype(np.float64) - bmin) / span * 65535.0).clip(0.0, 65535.0).astype("<u2")
    raw_v = quant.tobytes()
    gz_v = gzip.compress(raw_v, compresslevel=6, mtime=0)

    # Bit-pack overhang mask (1 bit per triangle, LSB-first within each byte)
    ov_bits = np.packbits(overhang_mask.astype(np.uint8), bitorder="little").tobytes()
    gz_ov = gzip.compress(ov_bits, compresslevel=6, mtime=0)

    return {
        "n_tris": n_tris,
        "bmin": [round(float(x), 4) for x in bmin],
        "bmax": [round(float(x), 4) for x in bmax],
        "verts_gz_b64": base64.b64encode(gz_v).decode("ascii"),
        "ov_gz_b64": base64.b64encode(gz_ov).decode("ascii"),
        "overhang_lt45_pct": round(ov_pct, 2),
        "compressed_bytes": len(gz_v) + len(gz_ov),
    }


def decode_packed_mesh_for_test(packed: Mapping[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """Decode a `pack_stl_mesh_quantized_gzip` dict back into float32 `(N, 3, 3)` and overhang mask."""
    n_tris = int(packed["n_tris"])
    bmin = np.asarray(packed["bmin"], dtype=np.float64)
    bmax = np.asarray(packed["bmax"], dtype=np.float64)
    span = np.maximum(bmax - bmin, 1e-6)
    raw_v = gzip.decompress(base64.b64decode(packed["verts_gz_b64"]))
    q = np.frombuffer(raw_v, dtype="<u2").reshape(n_tris, 3, 3).astype(np.float64)
    verts = (bmin + (q / 65535.0) * span).astype(np.float32)

    raw_ov = gzip.decompress(base64.b64decode(packed["ov_gz_b64"]))
    ov_arr = np.unpackbits(np.frombuffer(raw_ov, dtype=np.uint8), bitorder="little")[:n_tris].astype(bool)
    return verts, ov_arr


def _sf(state: DesignState, key: str, default: float = 0.0) -> float:
    v = state.get(key, default)
    if v is None or isinstance(v, bool):
        return float(default)
    try:
        fv = float(v)
        return fv if math.isfinite(fv) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _build_part_cards_and_tour(
    state: DesignState,
    stations: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Build Vietnamese engineering explanations & 7-step Guided Tour strictly tied to DesignState & papers."""
    f_net = _sf(state, "F_net_N", 800.0)
    od_mm = _sf(state, "OD_max_m", 0.220) * 1000.0
    d2_mm = _sf(state, "D2_imp_m", 0.158) * 1000.0
    pr_c = _sf(state, "PR_c", 4.5)
    eta_c = _sf(state, "eta_c_is", 0.77) * 100.0
    n_rpm = _sf(state, "N_des_rpm", 56000.0)
    mdot = _sf(state, "mdot_air_kg_s", 1.35)
    t0 = _sf(state, "T0_K", 288.15)
    tt2 = _sf(state, "Tt2_K", 288.15)
    tt3 = _sf(state, "Tt3_K", 480.0)
    pt3_kpa = _sf(state, "Pt3_Pa", 455000.0) / 1000.0
    tt4 = _sf(state, "Tt4_K", 1200.0)
    tt5 = _sf(state, "Tt5_K", 990.0)
    t9 = _sf(state, "T9_K", 850.0)
    v9 = _sf(state, "V9_m_s", 590.0)
    npr = _sf(state, "NPR", 2.0)
    u2 = _sf(state, "U2_tip_m_s", 460.0)
    cl_c_mm = _sf(state, "tip_clearance_hot_m", 0.00025) * 1000.0
    cl_t_mm = _sf(state, "turb_tip_clearance_hot_m", 0.00030) * 1000.0
    l_liner_mm = _sf(state, "L_liner_total_m", 0.120) * 1000.0
    tau_hot_ms = _sf(state, "tau_res_hot_ms", 2.5)
    n_inj = int(round(_sf(state, "n_injectors", 12.0)))
    z_ngv = int(round(_sf(state, "Z_ngv_vanes", 23.0)))
    z_rot = int(round(_sf(state, "Z_rotor_blades", 31.0)))
    a4_cm2 = _sf(state, "A4_ngv_throat_m2", 0.0040) * 1e4
    t_rot_max = _sf(state, "T_rotor_metal_max_K", 1040.0)
    dmn = _sf(state, "bearing_dmN_mm_rpm", 1.7e6)
    t_brg_r = _sf(state, "bearing_temp_rear_K", 380.0) - 273.15
    bleed_pct = _sf(state, "secondary_air_bleed_frac", 0.02) * 100.0
    lube_pct = _sf(state, "bearing_lube_fuel_frac", 0.02) * 100.0
    m_dry = _sf(state, "engine_dry_mass_total_kg", 13.76)
    m_stat = _sf(state, "static_monoliths_mass_kg", 7.35)
    btf = _sf(state, "buy_to_fly_ratio_am", 1.45)
    ved = _sf(state, "lpbf_ved_J_mm3", 74.2)
    f_bolt_kN = _sf(state, "gdt_c5_tiebolt_preload_hot_N", 30700.0) / 1000.0
    fuel_mode = str(state.get("fuel_injection_type", "vaporizer"))
    turb_arch = str(state.get("turbine_arch_type", "axial_1stage"))
    imp_mat = str(state.get("impeller_material", "Ti-6Al-4V"))
    turb_mat = str(state.get("turbine_rotor_material", "IN713C_investment_cast"))
    st_mat = str(state.get("combustor_liner_material", "IN718_LPBF"))
    p_elec = _sf(state, "P_elec_W", 1500.0)

    fuel_label_vi = (
        f"{n_inj} ống bay hơi móc câu (Vaporizer)"
        if "vaporizer" in fuel_mode
        else (
            "Đĩa văng nhiên liệu ly tâm gắn trục (Rotary Slinger)"
            if "slinger" in fuel_mode
            else f"{n_inj} vòi phun xoáy (Swirler)"
        )
    )

    part_cards: Dict[str, Dict[str, Any]] = {
        "pmg_nose_rotor": {
            "role": "Quay mồi khởi động cụm trục từ 0 rpm lên tốc độ tự duy trì, sau đó phát điện nuôi FADEC và bơm nhiên liệu.",
            "material": "Nhôm/Thép từ tính + Nam châm SmCo chịu nhiệt",
            "metrics": [
                f"Tốc độ quay: {n_rpm:,.0f} rpm",
                f"Công suất điện trích: {p_elec:.0f} W",
                f"Nhiệt độ cửa hút Tt2: {tt2:.1f} K ({tt2 - 273.15:.1f} °C)",
            ],
            "papers": "#089 Fig. 2 (tr. 3) · #001 Fig. 7 (tr. 3) · #102 (khởi động)",
        },
        "static_monolith_1_front_diffuser": {
            "role": (
                "Khối in 3D kim loại thứ 1 (M1): gom gọn loa hút, vỏ bao sát mép bánh nén "
                "và khoang khuếch tán thành 1 chi tiết liền khối không cần mối ghép bích."
            ),
            "material": f"Inconel 718 LPBF (VED = {ved:.1f} J/mm³) + CNC mặt côn",
            "metrics": [
                f"Đường kính ngoài OD_max: {od_mm:.1f} mm",
                f"Khe hở đỉnh máy nén nóng: {cl_c_mm:.2f} mm",
                f"Tỷ lệ Buy-to-Fly AM: {btf:.2f}:1 (khối tĩnh {m_stat:.2f} kg)",
            ],
            "papers": "#089 Fig. 2 (tr. 3) · #045 Table 3 (tr. 11) · #108 Fig. 2 (tr. 3)",
        },
        "impeller_mixed_flow": {
            "role": (
                "Hút không khí dọc trục tại tâm (Station 2) và tăng tốc văng nghiêng hỗn hợp để nén "
                "áp suất lên tỷ số PR_c chỉ trong 1 tầng duy nhất."
            ),
            "material": f"{imp_mat} (Phay CNC 5 trục phôi rèn, siêu âm NDT)",
            "metrics": [
                f"Tỷ số áp suất PR_c = {pr_c:.2f} (Pt3 = {pt3_kpa:.1f} kPa)",
                f"Hiệu suất nén eta_c = {eta_c:.1f}% | Lưu lượng {mdot:.3f} kg/s",
                f"Đường kính D2 = {d2_mm:.1f} mm | Vận tốc đỉnh U2 = {u2:.1f} m/s",
            ],
            "papers": "#007 (NASA HECC) · #010 (van Eck) · #086 Fig. 10 (tr. 11)",
        },
        "crossover_diffuser_vanes": {
            "role": (
                "Hãm tốc dòng khí xoáy siêu/cận âm thoát ra từ mép bánh nén, biến động năng thành áp suất tĩnh "
                "và nắn dòng quay lại hướng dọc trục trước khi vào buồng đốt (Station 3)."
            ),
            "material": "Tích hợp liền khối bên trong M1 (Inconel 718 LPBF)",
            "metrics": [
                f"Áp suất sau khuếch tán Pt3: {pt3_kpa:.1f} kPa",
                f"Nhiệt độ khí nén Tt3: {tt3:.1f} K ({tt3 - 273.15:.1f} °C)",
                f"Số cánh khuếch tán Z_diff: {int(round(_sf(state, 'Z_diff_vanes', 25.0)))}",
            ],
            "papers": "#010 · #012 (VGR 1,04–1,12) · #089 Fig. 2 (tr. 3)",
        },
        "bearings_7004_pair": {
            "role": (
                "Đỡ toàn bộ cụm quay tốc độ siêu cao và gánh lực dọc trục dư. Được làm mát và bôi trơn "
                "liên tục bởi luồng khí thứ cấp trích từ máy nén + hỗn hợp dầu nhiên liệu."
            ),
            "material": "Vòng thép chịu nhiệt + Bi gốm Si3N4 (Hybrid Ceramic, a_ISO = 1,0)",
            "metrics": [
                f"Chỉ số tốc độ dm·N: {dmn / 1e6:.2f} triệu mm·rpm",
                f"Nhiệt độ ổ sau: {t_brg_r:.1f} °C | Trích khí làm mát: {bleed_pct:.2f}%",
                f"Bôi trơn nhiên liệu-dầu (total-loss): {lube_pct:.2f}% lưu lượng nhiên liệu",
            ],
            "papers": "#022 Table II (Zaretsky) · #089 Fig. 3 (tr. 4) · #024",
        },
        "shaft_hollow_drum": {
            "role": (
                "Truyền toàn bộ mô-men công suất từ bánh turbine phía sau lên kéo bánh máy nén phía trước "
                "với độ cứng uốn cao; bu-lông kéo tâm giữ chặt cụm quay ở trạng thái nóng."
            ),
            "material": "Thép 4340 / IN718 tiện chính xác, cân bằng động ISO 1940 G2.5",
            "metrics": [
                f"Tốc độ định mức: {n_rpm:,.0f} rpm",
                f"Lực kẹp nóng bu-lông tâm C5: {f_bolt_kN:.1f} kN",
                f"Tỉ lệ lực đẩy / khối lượng khô T/W: {f_net / max(0.1, m_dry * 9.80665):.2f}",
            ],
            "papers": "#086 Fig. 10 (tr. 11) · #089 Fig. 3 (tr. 4) · #039",
        },
        "static_monolith_2_combustor_ngv": {
            "role": (
                f"Khối in 3D kim loại thứ 2 (M2): chứa vỏ chịu áp, ống lửa vòng dài {l_liner_mm:.1f} mm "
                f"với các hàng lỗ sơ/thứ/pha loãng, hệ phun ({fuel_label_vi}) và cánh tĩnh NGV."
            ),
            "material": f"{st_mat} (LPBF + Ủ giảm ứng suất trên bàn + HIP)",
            "metrics": [
                f"Nhiệt độ vào/ra buồng đốt: {tt3:.0f} K → Tt4 = {tt4:.0f} K ({tt4 - 273.15:.0f} °C)",
                f"Thời gian lưu nóng tau_res: {tau_hot_ms:.2f} ms",
                f"Hệ thống nhiên liệu: {fuel_label_vi}",
            ],
            "papers": "#013 Fig. 1 · #086 Fig. 11 (tr. 12) · #089 Fig. 2–3 · #107 Fig. 1",
        },
        "turbine_ngv": {
            "role": (
                "Vòng cánh hướng dòng tĩnh cuối buồng đốt (Station 4): tăng tốc khí cháy nóng 1.200 K "
                "và bẻ góc phun tối ưu đập vào bánh turbine. Diện tích họng A4 quyết định 1:1 lưu lượng khí."
            ),
            "material": "Inconel 718 LPBF + Cắt dây EDM & đánh bóng AFM hiệu chuẩn họng <= ±1,5%",
            "metrics": [
                f"Số cánh tĩnh NGV: {z_ngv} cánh | Diện tích họng A4 = {a4_cm2:.2f} cm²",
                f"Nhiệt độ dòng vào Tt4 = {tt4:.0f} K ({tt4 - 273.15:.0f} °C)",
                f"Độ nhạy lưu lượng: ±1% A4 ≈ ±1% lưu lượng (#018 tr. 3)",
            ],
            "papers": "#018 (NASA TN D-7625 tr. 3, 6) · #038 (tr. 17) · #019",
        },
        "turbine_rotor_blisk": {
            "role": (
                f"Bánh turbine 1 tầng ({turb_arch}, {z_rot} cánh liền đĩa không làm mát): trích đúng "
                "công cơ học từ khí cháy nóng để quay máy nén qua trục chung (Station 4 → 5)."
            ),
            "material": f"{turb_mat} (Đúc mẫu chảy + HIP — CẤM IN718 cho rotor > 650 °C!)",
            "metrics": [
                f"Giãn nở nhiệt: Tt4 {tt4:.0f} K → Tt5 {tt5:.0f} K",
                f"Nhiệt độ kim loại cánh cực đại: {t_rot_max:.0f} K ({t_rot_max - 273.15:.0f} °C)",
                f"Khe hở đỉnh nóng turbine: {cl_t_mm:.2f} mm",
            ],
            "papers": "#018 · #019 (Glassman) · #020 (RTD) · #064 (cấm IN718 rotor)",
        },
        "static_monolith_3_exhaust_nozzle": {
            "role": (
                "Khối in 3D kim loại thứ 3 (M3): bao kín mép cánh turbine, định hướng dòng qua chóp đuôi "
                "(tailcone) và thu hẹp tiết diện tại loa phụt hội tụ (Station 5 → 9) để tăng tốc khí phụt."
            ),
            "material": "Inconel 718 LPBF (tích hợp thanh giằng chóp đuôi tự đỡ >= 45°)",
            "metrics": [
                f"Tỷ số áp suất loa phụt NPR = {npr:.2f} | Vận tốc phụt V9 = {v9:.1f} m/s",
                f"Nhiệt độ tĩnh cửa ra T9 = {t9:.0f} K ({t9 - 273.15:.0f} °C)",
                f"Lực đẩy tịnh đạt được F_net = {f_net:.1f} N",
            ],
            "papers": "#086 Fig. 9–10 (tr. 11) · #033 · #037 (CEAS Nozzle)",
        },
    }

    # 7-step Guided Tour with smooth camera orbits (yaw_deg, pitch_deg, dist_scale, target_z_norm)
    tour_steps: List[Dict[str, Any]] = [
        {
            "step": 1,
            "title": "1. Toàn cảnh Động cơ Turbojet 1 Trục & 3 Khối in LPBF",
            "station": "Toàn động cơ (0 → 9)",
            "focus_parts": [],
            "camera": {"yaw": 34.0, "pitch": 18.0, "dist": 540.0, "target_x": 0.0},
            "cut_mode": "quarter_90",
            "explode": 0.0,
            "xray": False,
            "show_main": True,
            "show_sec": True,
            "show_fuel": True,
            "body": (
                f"Động cơ turbojet 1 trục hiện tại đạt lực đẩy F_net = {f_net:.1f} N (OD = {od_mm:.0f} mm, "
                f"khối lượng khô {m_dry:.2f} kg). Toàn bộ vỏ tĩnh được hợp nhất theo triết lý in 3D kim loại "
                "thành 3 khối M1–M2–M3 bao quanh duy nhất 1 cụm trục quay tốc độ cao."
            ),
            "papers": "#089 Fig. 2 (tr. 3) · #108 Fig. 2 (tr. 3) · #001 Fig. 6 (tr. 3)",
        },
        {
            "step": 2,
            "title": "2. Trạm 0 → 2: Cửa hút khí & Mũi khởi động PMG",
            "station": "Station 0 → 2",
            "focus_parts": ["pmg_nose_rotor", "static_monolith_1_front_diffuser"],
            "camera": {"yaw": -38.0, "pitch": 16.0, "dist": 360.0, "target_x": -135.0},
            "cut_mode": "quarter_90",
            "explode": 0.0,
            "xray": False,
            "show_main": True,
            "show_sec": False,
            "show_fuel": False,
            "body": (
                f"Không khí môi trường ({t0:.1f} K) đi vào loa hút M1, trượt êm quanh chóp mũi khởi động PMG "
                f"vào mặt cửa vào máy nén (Station 2, Tt2 = {tt2:.1f} K) với tổn thất áp suất tối thiểu "
                "để ngăn méo dòng gây đột biến (surge)."
            ),
            "papers": "#089 Fig. 2 (tr. 3) · #086 Fig. 10 (tr. 11) · #035/#036 (S-duct)",
        },
        {
            "step": 3,
            "title": "3. Trạm 2 → 3: Máy nén hỗn hợp & Cánh khuếch tán",
            "station": "Station 2 → 3",
            "focus_parts": ["impeller_mixed_flow", "crossover_diffuser_vanes"],
            "camera": {"yaw": 25.0, "pitch": 22.0, "dist": 340.0, "target_x": -85.0},
            "cut_mode": "quarter_90",
            "explode": 0.0,
            "xray": True,
            "show_main": True,
            "show_sec": False,
            "show_fuel": False,
            "body": (
                f"Bánh nén (Ø{d2_mm:.1f} mm) quay ở {n_rpm:,.0f} rpm (U2 = {u2:.0f} m/s) văng khí nén "
                f"đạt tỷ số áp suất PR_c = {pr_c:.2f} (Pt3 = {pt3_kpa:.0f} kPa, Tt3 = {tt3:.0f} K). "
                "Cánh khuếch tán màu xanh ngọc bên trong M1 hãm tốc và nắn thẳng dòng khí vào buồng đốt."
            ),
            "papers": "#007 (HECC) · #010 & #012 (van Eck Crossover Diffuser) · #089 Fig. 2",
        },
        {
            "step": 4,
            "title": "4. Trạm 3 → 4: Buồng đốt vòng & Phun nhiên liệu",
            "station": "Station 3 → 4",
            "focus_parts": ["static_monolith_2_combustor_ngv"],
            "camera": {"yaw": 12.0, "pitch": 12.0, "dist": 360.0, "target_x": 15.0},
            "cut_mode": "half_180",
            "explode": 0.0,
            "xray": False,
            "show_main": True,
            "show_sec": False,
            "show_fuel": True,
            "body": (
                f"Khí nén ở {tt3:.0f} K đi vào khoang vỏ M2, chia qua các hàng lỗ sơ cấp/thứ cấp/pha loãng "
                f"trên ống lửa dài {l_liner_mm:.0f} mm. Nhiên liệu phun qua {fuel_label_vi} cháy ở áp suất "
                f"gần không đổi, nâng nhiệt độ khí lên đỉnh Tt4 = {tt4:.0f} K ({tt4 - 273.15:.0f} °C)."
            ),
            "papers": "#013 (NASA Annular) · #086 Fig. 11 (tr. 12) · #089 Fig. 3 · #107 Fig. 1",
        },
        {
            "step": 5,
            "title": "5. Trạm 4 → 5: Cánh tĩnh NGV & Bánh Turbine 1 tầng",
            "station": "Station 4 → 5",
            "focus_parts": ["turbine_ngv", "turbine_rotor_blisk"],
            "camera": {"yaw": 42.0, "pitch": 18.0, "dist": 320.0, "target_x": 92.0},
            "cut_mode": "quarter_90",
            "explode": 0.0,
            "xray": True,
            "show_main": True,
            "show_sec": False,
            "show_fuel": False,
            "body": (
                f"Vòng {z_ngv} cánh tĩnh NGV (màu vàng hổ phách, họng A4 = {a4_cm2:.2f} cm²) phun dòng khí "
                f"nóng {tt4:.0f} K đập vào bánh turbine {z_rot} cánh ({turb_mat}), trích công kéo máy nén. "
                f"Khí giãn nở hạ xuống Tt5 = {tt5:.0f} K; cánh chịu nhiệt kim loại cực đại {t_rot_max:.0f} K."
            ),
            "papers": "#018 (tr. 3, 6) · #019 (Glassman) · #020 · #064 (cấm IN718 rotor)",
        },
        {
            "step": 6,
            "title": "6. Trạm 5 → 9: Loa phụt hội tụ & Tạo lực đẩy phản lực",
            "station": "Station 5 → 9",
            "focus_parts": ["static_monolith_3_exhaust_nozzle"],
            "camera": {"yaw": 135.0, "pitch": 16.0, "dist": 360.0, "target_x": 145.0},
            "cut_mode": "quarter_90",
            "explode": 0.0,
            "xray": False,
            "show_main": True,
            "show_sec": False,
            "show_fuel": False,
            "body": (
                f"Phần áp suất dư sau turbine (NPR = {npr:.2f}) giãn nở qua loa phụt hội tụ M3 và chóp đuôi, "
                f"tăng tốc luồng khí phụt đạt V9 = {v9:.1f} m/s (T9 = {t9:.0f} K), sinh ra lực đẩy phản lực "
                f"tịnh F_net = {f_net:.1f} N."
            ),
            "papers": "#086 Fig. 9–10 (tr. 11) · #033 · #037 (CEAS)",
        },
        {
            "step": 7,
            "title": "7. Trục rỗng, Ổ bi gốm & Luồng khí thứ cấp (#089 Fig. 3)",
            "station": "Hệ Cơ khí & Luồng Thứ cấp",
            "focus_parts": ["shaft_hollow_drum", "bearings_7004_pair"],
            "camera": {"yaw": 0.0, "pitch": 6.0, "dist": 430.0, "target_x": -10.0},
            "cut_mode": "half_180",
            "explode": 0.0,
            "xray": True,
            "show_main": False,
            "show_sec": True,
            "show_fuel": False,
            "body": (
                f"Điểm sống còn của micro-turbojet: {bleed_pct:.2f}% khí nén mát trích sau đĩa máy nén "
                "(các hạt xanh lam) thổi xuyên ổ bi trước → dọc ống hầm trục → ổ bi sau (nhiệt độ "
                f"{t_brg_r:.0f} °C, dm·N = {dmn / 1e6:.2f}M) rồi xả ra khe NGV/Turbine để làm mát và "
                "CHẶN khí cháy 1.200 K không lọt vào phá hủy ổ bi!"
            ),
            "papers": "#089 Fig. 3 (tr. 4) · #022 (Zaretsky) · #086 Fig. 10 (tr. 11)",
        },
    ]

    # Add station summary table for HUD
    for st in stations:
        st["T_K"] = round(float(st["T_K"]), 1)
        st["T_C"] = round(float(st["T_C"]), 1)
        st["P_kPa"] = round(float(st["P_kPa"]), 1)
    return part_cards, tour_steps


def _geometry_metadata(assembly, stations):
    if assembly is None:
        return dict(geometry_sha256=None, geometry_source="legacy_stl", is_preview_only=True)
    sae = assembly.station_layout.sae
    for row in stations:
        row["z_mm"] = sae[row["station"]]
    return dict(z_mm=dict(assembly.station_layout.z_mm), r_mm=dict(assembly.station_layout.r_mm),
                geometry_sha256=assembly.geometry_sha256, geometry_source=assembly.geometry_source,
                is_preview_only=assembly.is_preview_only,
                interference_warnings=assembly.validation.interference_warnings)


def build_explainer_payload(
    state: DesignState,
    *,
    gate_report: Optional[GateReport] = None,
    repo_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Assemble full JSON payload (packed 10 STL solids + live DesignState telemetry + Guided Tour)."""
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    assembly = parametric_provider.get(state) if is_blank(state) else None
    meshes = provider_for(state, root).explainer_parts(state)

    parts_payload: List[Dict[str, Any]] = []
    stations = _extract_sae_station_rows(state)
    part_cards, tour_steps = _build_part_cards_and_tour(state, stations)

    z_min_all = float("inf")
    z_max_all = float("-inf")
    total_tris = 0
    total_gz_bytes = 0

    for idx, spec in enumerate(EXPLAINER_STL_SPECS):
        tris = meshes.get(spec["id"])
        if tris is None:
            continue
        packed = pack_stl_mesh_quantized_gzip(tris)
        z_min_all = min(z_min_all, packed["bmin"][2])
        z_max_all = max(z_max_all, packed["bmax"][2])
        total_tris += int(packed["n_tris"])
        total_gz_bytes += int(packed["compressed_bytes"])

        card = part_cards.get(spec["id"], {})
        if assembly:
            description = {
                "shaft_hollow_drum": ("Trục", state["shaft_architecture"]),
                "turbine_rotor_blisk": ("Bánh tuabin", state["turbine_arch_type"]),
                "crossover_diffuser_vanes": ("Khuếch tán", state["comp_diffuser_type"]),
                "bearings_7004_pair": ("Cặp ổ bi", f'{1000*state["bearing_bore_d_m"]:g} mm'),
            }.get(spec["id"])
            if description:
                label, value = description
                spec = dict(spec, name_vi=f"{label} · {value}", pin_short=label, name_en=value)
        pin = list(spec["pin_engine_mm"])
        explode = float(spec["explode_z_mm"])
        if assembly:
            pin = [0., packed["bmax"][1], (packed["bmin"][2]+packed["bmax"][2])/2]
            explode *= assembly.station_layout.total_length_mm/388.
        parts_payload.append(
            {
                "pick_id": idx + 1,
                "id": spec["id"],
                "name_vi": spec["name_vi"],
                "name_en": spec["name_en"],
                "pin_short": spec["pin_short"],
                "pin_side": spec["pin_side"],
                "group": spec["group"],
                "color": spec["color"],
                "is_static": bool(spec["is_static"]),
                "spins": bool(spec["spins"]),
                "detail_overlay": bool(spec["detail_overlay"]),
                "explode_z_mm": explode,
                "pin_engine_mm": pin,
                "station_tag": spec["station_tag"],
                "role": card.get("role", ""),
                "material": card.get("material", ""),
                "metrics": card.get("metrics", []),
                "papers": card.get("papers", spec["papers"]),
                "mesh": packed,
            }
        )

    if not parts_payload:
        raise FileNotFoundError(f"No readable binary STL solids found in {root}")

    od_mm = _sf(state, "OD_max_m", 0.220) * 1000.0
    l_liner_mm = _sf(state, "L_liner_total_m", 0.120) * 1000.0
    r_scale = max(0.25, min(1.80, od_mm / 220.0))
    z_scale = max(0.40, min(1.75, 0.55 * (od_mm / 220.0) + 0.45 * (l_liner_mm / 120.0)))

    if assembly:
        r_scale = z_scale = 1.0
    metadata = _geometry_metadata(assembly, stations)
    verdict = gate_report.overall_verdict if gate_report is not None else "PREVIEW_1D"
    hb_pass = gate_report.hard_block_passed if gate_report is not None else None
    hb_tot = gate_report.hard_block_total if gate_report is not None else None

    return {
        "schema": "turbojet_studio_3d_explainer_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "state_sha256": state.state_sha256,
        "verdict": verdict,
        "hb_passed": hb_pass,
        "hb_total": hb_tot,
        "geometry_frame": {
            **metadata,
            "z_min_mm": round(z_min_all, 2),
            "z_max_mm": round(z_max_all, 2),
            "z_center_mm": round(0.5 * (z_min_all + z_max_all), 2),
            "r_scale": round(r_scale, 4),
            "z_scale": round(z_scale, 4),
            "od_max_mm": round(od_mm, 1),
            "total_length_mm": round((z_max_all - z_min_all) * z_scale, 1),
            "total_triangles": total_tris,
            "total_compressed_bytes": total_gz_bytes,
        },
        "telemetry": {
            "F_net_N": round(_sf(state, "F_net_N", 800.0), 1),
            "F_target_N": round(_sf(state, "F_sls_target_N", 800.0), 1),
            "PR_c": round(_sf(state, "PR_c", 4.5), 3),
            "N_des_rpm": round(_sf(state, "N_des_rpm", 56000.0), 0),
            "T0_K": round(_sf(state, "T0_K", 288.15), 1),
            "Tt2_K": round(_sf(state, "Tt2_K", 288.15), 1),
            "Tt3_K": round(_sf(state, "Tt3_K", 480.0), 1),
            "Tt4_K": round(_sf(state, "Tt4_K", 1200.0), 1),
            "Tt5_K": round(_sf(state, "Tt5_K", 990.0), 1),
            "T9_K": round(_sf(state, "T9_K", 850.0), 1),
            "V9_m_s": round(_sf(state, "V9_m_s", 590.0), 1),
            "mdot_air_kg_s": round(_sf(state, "mdot_air_kg_s", 1.35), 3),
            "tsfc_total_tank_kg_N_h": round(_sf(state, "tsfc_total_tank_kg_N_h", 0.125), 4),
            "engine_dry_mass_total_kg": round(_sf(state, "engine_dry_mass_total_kg", 13.76), 2),
            "fuel_injection_type": str(state.get("fuel_injection_type", "vaporizer")),
            "turbine_arch_type": str(state.get("turbine_arch_type", "axial_1stage")),
            "secondary_air_bleed_pct": round(_sf(state, "secondary_air_bleed_frac", 0.02) * 100.0, 2),
            "n_injectors": int(round(_sf(state, "n_injectors", 12.0))),
        },
        "stations": stations,
        "parts": parts_payload,
        "tour_steps": tour_steps,
    }


def build_explainer_live_delta(
    state: DesignState,
    *,
    gate_report: Optional[GateReport] = None,
    previous_geometry_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Build lightweight (~6 KB) live-sync telemetry & scaling delta without re-packing STLs."""
    assembly = parametric_provider.get(state) if is_blank(state) else None
    stations = _extract_sae_station_rows(state)
    part_cards, tour_steps = _build_part_cards_and_tour(state, stations)
    od_mm = _sf(state, "OD_max_m", 0.220) * 1000.0
    l_liner_mm = _sf(state, "L_liner_total_m", 0.120) * 1000.0
    r_scale = max(0.25, min(1.80, od_mm / 220.0))
    z_scale = max(0.40, min(1.75, 0.55 * (od_mm / 220.0) + 0.45 * (l_liner_mm / 120.0)))
    if assembly:
        r_scale = z_scale = 1.0
    metadata = _geometry_metadata(assembly, stations)
    verdict = gate_report.overall_verdict if gate_report is not None else "PREVIEW_1D"
    reload_mesh = metadata["geometry_sha256"] != previous_geometry_sha256
    metadata["requires_mesh_reload"] = reload_mesh
    return {
        "geometry_sha256": metadata["geometry_sha256"],
        "requires_mesh_reload": reload_mesh,
        "state_sha256": state.state_sha256,
        "verdict": verdict,
        "geometry_frame": {
            **metadata,
            "r_scale": round(r_scale, 4),
            "z_scale": round(z_scale, 4),
            "od_max_mm": round(od_mm, 1),
        },
        "telemetry": {
            "F_net_N": round(_sf(state, "F_net_N", 800.0), 1),
            "F_target_N": round(_sf(state, "F_sls_target_N", 800.0), 1),
            "PR_c": round(_sf(state, "PR_c", 4.5), 3),
            "N_des_rpm": round(_sf(state, "N_des_rpm", 56000.0), 0),
            "T0_K": round(_sf(state, "T0_K", 288.15), 1),
            "Tt2_K": round(_sf(state, "Tt2_K", 288.15), 1),
            "Tt3_K": round(_sf(state, "Tt3_K", 480.0), 1),
            "Tt4_K": round(_sf(state, "Tt4_K", 1200.0), 1),
            "Tt5_K": round(_sf(state, "Tt5_K", 990.0), 1),
            "T9_K": round(_sf(state, "T9_K", 850.0), 1),
            "V9_m_s": round(_sf(state, "V9_m_s", 590.0), 1),
            "mdot_air_kg_s": round(_sf(state, "mdot_air_kg_s", 1.35), 3),
            "tsfc_total_tank_kg_N_h": round(_sf(state, "tsfc_total_tank_kg_N_h", 0.125), 4),
            "engine_dry_mass_total_kg": round(_sf(state, "engine_dry_mass_total_kg", 13.76), 2),
            "fuel_injection_type": str(state.get("fuel_injection_type", "vaporizer")),
            "turbine_arch_type": str(state.get("turbine_arch_type", "axial_1stage")),
            "secondary_air_bleed_pct": round(_sf(state, "secondary_air_bleed_frac", 0.02) * 100.0, 2),
            "n_injectors": int(round(_sf(state, "n_injectors", 12.0))),
        },
        "stations": stations,
        "part_cards": part_cards,
        "tour_steps": tour_steps,
    }


def _render_explainer_html(payload: Mapping[str, Any]) -> str:
    """Render self-contained offline HTML5 + pure WebGL2 interactive 3D explainer."""
    # Escape '</' inside JSON script embedding to prevent accidental </script> termination
    payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return _HTML_TEMPLATE.replace("__PAYLOAD_JSON__", payload_json)


def export_interactive_3d_explainer_html(
    state: DesignState,
    output_path: Path,
    *,
    gate_report: Optional[GateReport] = None,
    repo_root: Optional[Path] = None,
    audit_ledger: Optional[AuditLedger] = None,
) -> Path:
    """Generate and write a 100% offline self-contained WebGL2 Interactive 3D Explainer HTML file."""
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    out_p = Path(output_path).resolve()
    _assert_not_in_protected_tree(out_p, root)

    payload = build_explainer_payload(state, gate_report=gate_report, repo_root=root)
    html = _render_explainer_html(payload)

    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(html, encoding="utf-8")

    if audit_ledger is not None:
        audit_ledger.record(
            "INTERACTIVE_3D_EXPLAINER_EXPORTED",
            {
                "output_path": str(out_p),
                "size_bytes": out_p.stat().st_size,
                "part_count": len(payload["parts"]),
                "total_triangles": payload["geometry_frame"]["total_triangles"],
            },
            actor="explainer_3d_webgl",
            state_sha256=state.state_sha256,
        )
    return out_p


# ---------------------------------------------------------------------------
# Pure WebGL2 Self-Contained Interactive 3D Single-File HTML Template
# Zero external scripts, zero CDN, zero network requests, works offline on file://
# ---------------------------------------------------------------------------
_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Turbojet Studio — Minh họa 3D Tương tác (Động cơ Turbojet 1 Trục)</title>
<style>
:root{
  --bg:#0b1120;--panel:#111827;--panel2:#1e293b;--border:#334155;
  --text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;--accent2:#f59e0b;
  --ok:#10b981;--warn:#f59e0b;--danger:#ef4444;--canvas:#090f1d;
  --pin-bg:rgba(15,23,42,0.88);--pin-fg:#f8fafc;--shadow:rgba(0,0,0,0.45);
}
body.light{
  --bg:#f1f5f9;--panel:#ffffff;--panel2:#f8fafc;--border:#cbd5e1;
  --text:#0f172a;--muted:#475569;--accent:#0284c7;--accent2:#d97706;
  --ok:#059669;--warn:#d97706;--danger:#dc2626;--canvas:#e2e8f0;
  --pin-bg:rgba(255,255,255,0.92);--pin-fg:#0f172a;--shadow:rgba(15,23,42,0.16);
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;overflow:hidden;font-family:'Segoe UI',system-ui,-apple-system,sans-serif;
  background:var(--bg);color:var(--text);font-size:13px}
.app{display:grid;grid-template-rows:48px 1fr;grid-template-columns:282px 1fr 340px;height:100vh}
header{grid-column:1/4;display:flex;align-items:center;gap:8px;padding:0 12px;
  background:var(--panel);border-bottom:1px solid var(--border);z-index:20}
.brand{font-weight:700;font-size:13px;letter-spacing:0.1px;display:flex;align-items:center;gap:7px;white-space:nowrap}
.brand-dot{width:10px;height:10px;border-radius:50%;background:linear-gradient(135deg,#38bdf8,#f97316)}
.kpi-strip{display:flex;gap:5px;flex-wrap:nowrap;overflow:hidden;margin-left:4px}
.pill{background:var(--panel2);border:1px solid var(--border);border-radius:999px;
  padding:2px 7px;font-size:11px;white-space:nowrap}
.pill b{color:var(--accent)}
.honest-badge{margin-left:auto;background:rgba(245,158,11,0.16);color:var(--warn);
  border:1px solid rgba(245,158,11,0.45);border-radius:6px;padding:3px 8px;
  font-size:11px;font-weight:600;white-space:nowrap}
.theme-btn{background:var(--panel2);color:var(--text);border:1px solid var(--border);
  border-radius:6px;padding:4px 9px;cursor:pointer;font-size:12px}
.theme-btn:hover{border-color:var(--accent)}
aside{background:var(--panel);border-right:1px solid var(--border);overflow-y:auto;padding:10px 11px;
  display:flex;flex-direction:column;gap:10px}
aside.right{border-right:none;border-left:1px solid var(--border)}
.card{background:var(--panel2);border:1px solid var(--border);border-radius:8px;padding:9px 10px}
.card h3{font-size:11.5px;text-transform:uppercase;letter-spacing:0.5px;color:var(--muted);
  margin-bottom:7px;display:flex;justify-content:space-between;align-items:center}
.btn-grid{display:grid;grid-template-columns:1fr 1fr;gap:5px}
.btn-grid-4{display:grid;grid-template-columns:repeat(4,1fr);gap:4px}
button.ctrl{background:var(--panel);color:var(--text);border:1px solid var(--border);
  border-radius:6px;padding:5px 7px;font-size:11.5px;cursor:pointer;transition:all .15s}
button.ctrl:hover{border-color:var(--accent)}
button.ctrl.active{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:600}
button.primary{background:linear-gradient(135deg,#0284c7,#2563eb);color:#fff;border:none;
  border-radius:6px;padding:6px 10px;font-size:12px;font-weight:600;cursor:pointer}
button.primary:hover{filter:brightness(1.08)}
.slider-row{margin-top:6px}
.slider-head{display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;color:var(--muted)}
.slider-head b{color:var(--text)}
input[type=range]{width:100%;accent-color:var(--accent);cursor:pointer}
.chk-row{display:flex;align-items:center;gap:7px;font-size:12px;margin:4px 0;cursor:pointer;user-select:none}
.chk-row input{accent-color:var(--accent);cursor:pointer}
.swatch{width:10px;height:10px;border-radius:2px;flex-shrink:0}
.part-item{display:flex;align-items:center;gap:6px;padding:3px 4px;border-radius:5px;cursor:pointer;
  font-size:11.5px;line-height:1.25}
.part-item:hover{background:rgba(56,189,248,0.12)}
.part-item.selected{background:rgba(56,189,248,0.22);outline:1px solid var(--accent)}
.part-item span.lbl{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stage{position:relative;overflow:hidden;background:var(--canvas)}
canvas#glcanvas{width:100%;height:100%;display:block;cursor:grab}
canvas#glcanvas:active{cursor:grabbing}
.pins-layer{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.pin{position:absolute;transform:translate(-50%,-50%);pointer-events:auto;cursor:pointer;
  background:var(--pin-bg);color:var(--pin-fg);border:1px solid var(--border);
  border-radius:999px;padding:2px 8px;font-size:10.5px;font-weight:600;white-space:nowrap;
  box-shadow:0 3px 10px var(--shadow);display:flex;align-items:center;gap:5px;transition:transform .12s}
.pin:hover{transform:translate(-50%,-50%) scale(1.07);border-color:var(--accent)}
.pin.active{border-color:var(--accent);box-shadow:0 0 0 2px rgba(56,189,248,0.4)}
.pin .dot{width:7px;height:7px;border-radius:50%}
.hud-bottom{position:absolute;left:12px;right:12px;bottom:10px;display:flex;
  justify-content:space-between;align-items:flex-end;pointer-events:none;gap:10px}
.legend-box{background:var(--pin-bg);border:1px solid var(--border);border-radius:8px;
  padding:7px 10px;backdrop-filter:blur(6px);pointer-events:auto;max-width:440px}
.cbar{height:8px;border-radius:4px;margin:4px 0;
  background:linear-gradient(90deg,#38bdf8 0%,#22d3ee 22%,#a3e635 42%,#facc15 62%,#f97316 80%,#fef08a 100%)}
.cbar-lbls{display:flex;justify-content:space-between;font-size:10px;color:var(--muted)}
.flow-keys{display:flex;gap:10px;margin-top:5px;font-size:10.5px;flex-wrap:wrap}
.fk{display:flex;align-items:center;gap:4px}
.fk i{width:8px;height:8px;border-radius:50%;display:inline-block}
.hint-box{background:var(--pin-bg);border:1px solid var(--border);border-radius:8px;
  padding:6px 9px;font-size:11px;color:var(--muted);backdrop-filter:blur(6px)}
.tour-pills{display:flex;gap:4px;margin-bottom:7px}
.tour-pill{flex:1;padding:4px 0;border-radius:5px;border:1px solid var(--border);
  background:var(--panel);color:var(--muted);font-weight:700;font-size:11.5px;cursor:pointer}
.tour-pill.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.tour-title{font-size:13.5px;font-weight:700;margin-bottom:4px;color:var(--text)}
.tour-st{display:inline-block;font-size:10.5px;font-weight:600;padding:2px 7px;border-radius:4px;
  background:rgba(56,189,248,0.16);color:var(--accent);margin-bottom:6px}
.tour-body{font-size:12.2px;line-height:1.5;color:var(--text);margin-bottom:7px}
.cite{font-size:11px;color:var(--accent2);background:rgba(245,158,11,0.10);
  border-left:3px solid var(--accent2);padding:4px 7px;border-radius:0 4px 4px 0;margin-top:5px}
.tour-nav{display:flex;gap:6px;margin-top:8px}
.tour-nav button{flex:1}
.metric-list{list-style:none;margin:5px 0}
.metric-list li{font-size:11.8px;padding:3px 0;border-bottom:1px dashed var(--border);color:var(--text)}
.metric-list li:last-child{border-bottom:none}
table.st-tbl{width:100%;border-collapse:collapse;font-size:11px}
table.st-tbl th,table.st-tbl td{padding:3px 4px;border-bottom:1px solid var(--border);text-align:right}
table.st-tbl th:first-child,table.st-tbl td:first-child{text-align:left;font-weight:700;color:var(--accent)}
.loading{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
  justify-content:center;background:var(--canvas);z-index:50;gap:10px;font-size:13px}
.err-box{padding:16px 20px;border:1px solid var(--danger);background:rgba(239,68,68,0.12);
  border-radius:8px;max-width:460px;text-align:center;line-height:1.5}
.compact-bar,.compact-card,.compact-kpi{display:none}
@media(max-width:1180px){.app{grid-template-columns:236px 1fr 280px}}
@media(max-width:1050px){
  .app{grid-template-columns:1fr;grid-template-rows:1fr}
  header,aside{display:none}
  .stage{grid-column:1;grid-row:1}
  .compact-bar{display:flex;align-items:center;gap:4px;flex-wrap:nowrap;overflow-x:auto;
    position:absolute;top:6px;left:8px;right:8px;z-index:25;padding:4px 7px;
    background:var(--pin-bg);border:1px solid var(--border);border-radius:8px;
    backdrop-filter:blur(8px);box-shadow:0 3px 10px var(--shadow)}
  .compact-bar button{background:var(--panel2);color:var(--text);border:1px solid var(--border);
    border-radius:5px;padding:2px 6px;font-size:11px;cursor:pointer;white-space:nowrap;flex-shrink:0}
  .compact-bar button:hover{border-color:var(--accent)}
  .compact-bar button.active{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:700}
  .compact-bar .csep{width:1px;height:16px;background:var(--border);flex-shrink:0;margin:0 2px}
  .compact-bar .ctour{display:flex;gap:2px;flex-shrink:0}
  .compact-bar .ctour button{padding:2px 5px;font-weight:700}
  .compact-card{display:block;position:absolute;right:8px;bottom:8px;z-index:24;width:270px;
    max-height:142px;overflow-y:auto;padding:7px 9px;background:var(--pin-bg);
    border:1px solid var(--border);border-radius:8px;backdrop-filter:blur(8px);
    box-shadow:0 4px 16px var(--shadow);font-size:11px;line-height:1.35}
  .compact-card.hidden{display:none}
  .compact-card .cc-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px}
  .compact-card .cc-title{font-weight:700;font-size:12px;color:var(--text)}
  .compact-card .cc-btns{display:flex;gap:3px;flex-shrink:0}
  .compact-card .cc-btns button{background:var(--panel2);color:var(--text);border:1px solid var(--border);
    border-radius:4px;padding:1px 6px;font-size:11px;cursor:pointer}
  .compact-card .cc-body{color:var(--text);margin-bottom:4px}
  .compact-card .cc-cite{font-size:10.5px;color:var(--accent2);border-left:2px solid var(--accent2);padding-left:5px}
  .compact-kpi{display:flex;gap:5px;flex-wrap:wrap;font-size:10.5px;margin-bottom:4px}
  .compact-kpi span{background:var(--panel2);border:1px solid var(--border);border-radius:4px;padding:1px 5px}
  .compact-kpi span b{color:var(--accent)}
  .compact-kpi .ck-warn{color:var(--warn);border-color:rgba(245,158,11,0.45);font-weight:700}
  .hud-bottom{left:8px;right:8px;bottom:8px}
  .legend-box{padding:5px 8px;max-width:345px}
  .legend-box .leg-title,.hint-box,.flow-keys{display:none}
}
</style>
</head>
<body>
<div class="app">
  <header>
    <div class="brand"><span class="brand-dot"></span>Turbojet Studio — Minh họa 3D Tương tác 1 Trục</div>
    <div class="kpi-strip" id="kpiStrip"></div>
    <div class="honest-badge" title="Luồng khí 0D/1D nội suy từ DesignState, không thay thế 3D CFD/FEA">
      0D/1D Parametric Kinematic — NOT 3D CFD/FEA
    </div>
    <button class="theme-btn" id="themeBtn" title="Chuyển giao diện Sáng / Tối">Sáng / Tối</button>
  </header>

  <aside>
    <div class="card">
      <h3>Cắt bổ (GPU Cutaway)</h3>
      <div class="btn-grid" id="cutBtns">
        <button class="ctrl active" data-cut="quarter_90">Cắt 90° vỏ tĩnh</button>
        <button class="ctrl" data-cut="half_180">Cắt đôi 180°</button>
        <button class="ctrl" data-cut="axial_z">Trượt mặt cắt Z</button>
        <button class="ctrl" data-cut="full_3d">Nguyên khối</button>
      </div>
      <div class="slider-row" id="zSliceWrap" style="display:none">
        <div class="slider-head"><span>Vị trí cắt dọc trục Z</span><b id="zSliceVal">388 mm</b></div>
        <input type="range" id="zSliceSlider" min="25" max="390" value="390"/>
      </div>
      <label class="chk-row" style="margin-top:7px"><input type="checkbox" id="xrayChk"/>X-Ray vỏ tĩnh (soi cánh khuếch tán &amp; NGV)</label>
      <label class="chk-row"><input type="checkbox" id="ovChk"/>Hiện vùng DfAM Overhang &lt; 45° (đỏ)</label>
    </div>

    <div class="card">
      <h3>Tách bung lắp ráp (Exploded View)</h3>
      <div class="slider-head"><span>Mức tách dọc trục Z (#108 Fig. 2)</span><b id="expVal">0%</b></div>
      <input type="range" id="expSlider" min="0" max="100" value="0"/>
      <div class="btn-grid" style="margin-top:6px">
        <button class="ctrl" id="btnAssemble">Lắp kín (0%)</button>
        <button class="ctrl" id="btnExplode">Tách bung (100%)</button>
      </div>
    </div>

    <div class="card">
      <h3>Mô phỏng Hoạt động &amp; Đường dòng</h3>
      <div class="btn-grid">
        <button class="primary" id="playBtn">⏸ Tạm dừng</button>
        <button class="ctrl active" id="pinsBtn">Nhãn 3D: Bật</button>
      </div>
      <div class="slider-row">
        <div class="slider-head"><span>Tốc độ hoạt ảnh</span><b id="spdVal">1.0x</b></div>
        <input type="range" id="spdSlider" min="20" max="220" value="100"/>
      </div>
      <label class="chk-row" style="margin-top:6px"><input type="checkbox" id="flowMainChk" checked/>Khí chính 0 → 9 (màu nhiệt thực NASA-7)</label>
      <label class="chk-row"><input type="checkbox" id="flowSecChk" checked/>Khí thứ cấp làm mát ổ bi (#089 Fig. 3)</label>
      <label class="chk-row"><input type="checkbox" id="flowFuelChk" checked/><span>Đường phun nhiên liệu (<span id="fuelLblShort">Vaporizer</span>)</span></label>
    </div>

    <div class="card">
      <h3>Góc nhìn Camera</h3>
      <div class="btn-grid-4">
        <button class="ctrl" data-cam="iso">Iso</button>
        <button class="ctrl" data-cam="side">Ngang</button>
        <button class="ctrl" data-cam="front">Mũi</button>
        <button class="ctrl" data-cam="rear">Đuôi</button>
      </div>
    </div>

    <div class="card">
      <h3>10 Khối Chi tiết Thật (STL) <span id="triBadge" style="font-weight:400"></span></h3>
      <div id="partsList"></div>
    </div>
  </aside>

  <main class="stage">
    <canvas id="glcanvas"></canvas>
    <svg id="leaderSvg" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible"></svg>
    <div class="pins-layer" id="pinsLayer"></div>
    <div class="compact-bar" id="compactBar">
      <button data-ccut="quarter_90" class="active" title="Cắt 90° vỏ tĩnh">90°</button>
      <button data-ccut="half_180" title="Cắt đôi 180°">180°</button>
      <button data-ccut="full_3d" title="Nguyên khối 3D">Khối</button>
      <span class="csep"></span>
      <button id="cXrayBtn" title="X-Ray vỏ tĩnh soi cánh khuếch tán &amp; NGV">X-Ray</button>
      <button id="cExpBtn" title="Tách bung lắp ráp 0% / 100%">Tách 0%</button>
      <button id="cPlayBtn" class="active" title="Chạy / Tạm dừng mô phỏng">⏸</button>
      <button id="cPinsBtn" class="active" title="Bật / Tắt nhãn 3D">Nhãn</button>
      <span class="csep"></span>
      <span class="ctour" id="cTourPills"></span>
      <button id="cCardBtn" class="active" title="Hiện / Ẩn thẻ giải thích">ℹ</button>
    </div>
    <div class="compact-card" id="compactCard">
      <div class="cc-head">
        <span class="cc-title" id="ccTitle">Toàn cảnh Turbojet 1 Trục</span>
        <span class="cc-btns">
          <button id="ccPrev" title="Bước trước">‹</button>
          <button id="ccNext" title="Bước tiếp">›</button>
          <button id="ccClose" title="Thu gọn thẻ">×</button>
        </span>
      </div>
      <div class="cc-body" id="ccBody"></div>
      <div class="cc-cite" id="ccCite"></div>
    </div>
    <div class="hud-bottom">
      <div class="legend-box">
        <div class="compact-kpi" id="compactKpi"></div>
        <div class="leg-title" style="font-size:11px;font-weight:700">Thang nhiệt độ khí thực NASA-7 (DesignState Live)</div>
        <div class="cbar"></div>
        <div class="cbar-lbls" id="cbarLbls"></div>
        <div class="flow-keys">
          <span class="fk"><i style="background:#f97316"></i>Khí chính (0→9)</span>
          <span class="fk"><i style="background:#22d3ee"></i>Khí thứ cấp ổ bi (#089)</span>
          <span class="fk"><i style="background:#4ade80"></i>Nhiên liệu</span>
        </div>
      </div>
      <div class="hint-box">Kéo chuột trái: Xoay · Chuột phải: Dịch · Cuộn: Zoom · Click khối 3D: Xem chi tiết</div>
    </div>
    <div class="loading" id="loadingOverlay">
      <div>Đang giải nén 10 khối STL thực &amp; khởi tạo WebGL2...</div>
    </div>
  </main>

  <aside class="right">
    <div class="card">
      <h3>Hướng dẫn từng bước (Guided Tour)</h3>
      <div class="tour-pills" id="tourPills"></div>
      <div class="tour-st" id="tourStation"></div>
      <div class="tour-title" id="tourTitle"></div>
      <div class="tour-body" id="tourBody"></div>
      <div class="cite" id="tourCite"></div>
      <div class="tour-nav">
        <button class="ctrl" id="prevStepBtn">← Bước trước</button>
        <button class="primary" id="nextStepBtn">Bước tiếp →</button>
      </div>
    </div>

    <div class="card" id="partInspector">
      <h3>Chi tiết đang chọn <button class="ctrl" id="clearSelBtn" style="padding:2px 6px;font-size:10px">Bỏ chọn</button></h3>
      <div class="tour-title" id="selName">Click vào bất kỳ khối 3D nào</div>
      <div class="tour-body" id="selRole" style="margin-bottom:4px">
        Bạn có thể bấm trực tiếp lên bánh nén, trục, ổ bi, buồng đốt, cánh NGV, bánh turbine hoặc loa phụt trên mô hình 3D để đọc chức năng, vật liệu và thông số thực.
      </div>
      <div id="selMat" style="font-size:11.5px;color:var(--accent);margin-bottom:4px"></div>
      <ul class="metric-list" id="selMetrics"></ul>
      <div class="cite" id="selCite" style="display:none"></div>
    </div>

    <div class="card">
      <h3>6 Trạm Khí động Chuẩn SAE AS755</h3>
      <table class="st-tbl">
        <thead><tr><th>Trạm</th><th>T [K]</th><th>T [°C]</th><th>P [kPa]</th></tr></thead>
        <tbody id="stTableBody"></tbody>
      </table>
    </div>
  </aside>
</div>

<script id="explainer-data" type="application/json">__PAYLOAD_JSON__</script>
<script>
(function(){
"use strict";
const DATA = JSON.parse(document.getElementById("explainer-data").textContent);
const GF = DATA.geometry_frame;
const TEL = DATA.telemetry;

function refreshTelemetryDOM(){
  const kpiStrip = document.getElementById("kpiStrip");
  const kpis = [
    ["F_net", TEL.F_net_N.toFixed(1) + " N"],
    ["PR_c", TEL.PR_c.toFixed(2)],
    ["Tt4", TEL.Tt4_K.toFixed(0) + " K"],
    ["RPM", Math.round(TEL.N_des_rpm).toLocaleString()],
    ["OD", GF.od_max_mm.toFixed(0) + " mm"],
    ["Khô", TEL.engine_dry_mass_total_kg.toFixed(2) + " kg"]
  ];
  kpiStrip.innerHTML = kpis.map(([k,v])=>`<span class="pill">${k}: <b>${v}</b></span>`).join("");
  document.getElementById("compactKpi").innerHTML =
    `<span>F: <b>${TEL.F_net_N.toFixed(0)} N</b></span>` +
    `<span>PR: <b>${TEL.PR_c.toFixed(2)}</b></span>` +
    `<span>Tt4: <b>${TEL.Tt4_K.toFixed(0)} K</b></span>` +
    `<span>OD: <b>${GF.od_max_mm.toFixed(0)} mm</b></span>` +
    `<span class="ck-warn">0D/1D · NOT 3D CFD/FEA</span>`;
  document.getElementById("triBadge").textContent = `${GF.total_triangles.toLocaleString()} tris${GF.geometry_sha256 && GF.is_preview_only ? " · PREVIEW ONLY" : ""}`;
  document.getElementById("fuelLblShort").textContent =
    TEL.fuel_injection_type.includes("slinger") ? "Slinger" :
    (TEL.fuel_injection_type.includes("vaporizer") ? "Vaporizer" : "Swirler");
  document.getElementById("cbarLbls").innerHTML =
    `<span>T0 ${TEL.T0_K.toFixed(0)} K</span><span>Tt3 ${TEL.Tt3_K.toFixed(0)} K</span>` +
    `<span>T9 ${TEL.T9_K.toFixed(0)} K</span><span>Tt4 ${TEL.Tt4_K.toFixed(0)} K</span>`;
  document.getElementById("stTableBody").innerHTML = DATA.stations.map(s =>
    `<tr><td>St ${s.station}</td><td>${s.T_K.toFixed(1)}</td><td>${s.T_C.toFixed(0)}°</td><td>${s.P_kPa.toFixed(1)}</td></tr>`
  ).join("");
}
refreshTelemetryDOM();

// ---- State ----
const ST = {
  cutMode: "quarter_90",
  zSlice: Math.ceil(GF.z_max_mm) + 2,
  explode: 0.0,
  targetExplode: 0.0,
  xray: false,
  overhang: false,
  playing: true,
  speed: 1.0,
  showMain: true,
  showSec: true,
  showFuel: true,
  showPins: true,
  selectedId: null,
  focusIds: new Set(),
  tourIdx: 0,
  rotorAngle: 0.0,
  lightTheme: false,
  cam: { yaw: 0.58, pitch: 0.30, dist: 540.0 * (GF.geometry_sha256 ? GF.total_length_mm/388 : Math.max(0.65, GF.r_scale)), tx: 0.0, ty: 0.0 },
  camGoal: null,
};

// ---- Minimal 3D Matrix Math (column-major Float32Array for WebGL) ----
function mat4Persp(fovy, aspect, near, far){
  const f = 1.0 / Math.tan(fovy * 0.5), nf = 1.0 / (near - far);
  return new Float32Array([f/aspect,0,0,0, 0,f,0,0, 0,0,(far+near)*nf,-1, 0,0,(2*far*near)*nf,0]);
}
function mat4LookAt(eye, ctr, up){
  let zx=eye[0]-ctr[0], zy=eye[1]-ctr[1], zz=eye[2]-ctr[2];
  let zl=Math.hypot(zx,zy,zz)||1; zx/=zl; zy/=zl; zz/=zl;
  let xx=up[1]*zz-up[2]*zy, xy=up[2]*zx-up[0]*zz, xz=up[0]*zy-up[1]*zx;
  let xl=Math.hypot(xx,xy,xz)||1; xx/=xl; xy/=xl; xz/=xl;
  let yx=zy*xz-zz*xy, yy=zz*xx-zx*xz, yz=zx*xy-zy*xx;
  return new Float32Array([
    xx,yx,zx,0, xy,yy,zy,0, xz,yz,zz,0,
    -(xx*eye[0]+xy*eye[1]+xz*eye[2]),
    -(yx*eye[0]+yy*eye[1]+yz*eye[2]),
    -(zx*eye[0]+zy*eye[1]+zz*eye[2]), 1
  ]);
}
function mat4Mul(a,b){
  const o = new Float32Array(16);
  for(let c=0;c<4;c++) for(let r=0;r<4;r++){
    o[c*4+r] = a[r]*b[c*4] + a[4+r]*b[c*4+1] + a[8+r]*b[c*4+2] + a[12+r]*b[c*4+3];
  }
  return o;
}
function projectPoint(vp, wx, wy, wz, w, h){
  const x = vp[0]*wx + vp[4]*wy + vp[8]*wz + vp[12];
  const y = vp[1]*wx + vp[5]*wy + vp[9]*wz + vp[13];
  const z = vp[2]*wx + vp[6]*wy + vp[10]*wz + vp[14];
  const ww = vp[3]*wx + vp[7]*wy + vp[11]*wz + vp[15];
  if(ww <= 1e-4) return null;
  const nx = x/ww, ny = y/ww, nz = z/ww;
  if(nz < -1 || nz > 1) return null;
  return [(nx*0.5+0.5)*w, (0.5-ny*0.5)*h, nz];
}
function hexToRgb01(hex){
  const n = parseInt(hex.slice(1),16);
  return [((n>>16)&255)/255, ((n>>8)&255)/255, (n&255)/255];
}
function tempToRgb(T){
  const t0 = TEL.T0_K, t4 = Math.max(t0 + 200.0, TEL.Tt4_K);
  const u = Math.max(0.0, Math.min(1.0, (T - t0) / (t4 - t0)));
  const stops = [
    [0.00, 0.22, 0.74, 0.97],
    [0.24, 0.13, 0.83, 0.93],
    [0.45, 0.64, 0.90, 0.21],
    [0.65, 0.98, 0.80, 0.08],
    [0.84, 0.98, 0.45, 0.09],
    [1.00, 1.00, 0.95, 0.56],
  ];
  for(let i=0;i<stops.length-1;i++){
    if(u <= stops[i+1][0]){
      const f = (u - stops[i][0]) / (stops[i+1][0] - stops[i][0]);
      return [
        stops[i][1] + f*(stops[i+1][1]-stops[i][1]),
        stops[i][2] + f*(stops[i+1][2]-stops[i][2]),
        stops[i][3] + f*(stops[i+1][3]-stops[i][3]),
      ];
    }
  }
  return [1.0, 0.95, 0.56];
}

// Engine local (x_e, y_e, z_e) -> World (X horizontal inlet->nozzle, Y vertical, Z front)
let ZC = GF.z_center_mm;
let RS = GF.r_scale;
let ZS = GF.z_scale;
function engToWorld(xe, ye, ze, expMm){
  return [(ze - ZC + expMm) * ZS, xe * RS, ye * RS];
}

// ---- WebGL2 Initialization ----
const canvas = document.getElementById("glcanvas");
const gl = canvas.getContext("webgl2", { antialias: true, alpha: false, preserveDrawingBuffer: true });
if(!gl){
  document.getElementById("loadingOverlay").innerHTML =
    '<div class="err-box"><b>Trình duyệt chưa bật WebGL2.</b><br/>Hãy mở bằng Chrome/Edge hiện đại hoặc dùng tab 3D Viewport gốc trong Turbojet Studio.</div>';
  return;
}

function compileShader(type, src){
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if(!gl.getShaderParameter(s, gl.COMPILE_STATUS)){
    throw new Error("Shader compile error: " + gl.getShaderInfoLog(s));
  }
  return s;
}
function makeProgram(vsSrc, fsSrc){
  const p = gl.createProgram();
  gl.attachShader(p, compileShader(gl.VERTEX_SHADER, vsSrc));
  gl.attachShader(p, compileShader(gl.FRAGMENT_SHADER, fsSrc));
  gl.linkProgram(p);
  if(!gl.getProgramParameter(p, gl.LINK_STATUS)){
    throw new Error("Program link error: " + gl.getProgramInfoLog(p));
  }
  return p;
}

// Solid mesh shader: metallic two-sided Blinn-Phong + Fresnel + GPU cutaway clipping + DfAM overhang
const MESH_VS = `#version 300 es
precision highp float;
layout(location=0) in vec3 aEngPos;
layout(location=1) in vec3 aEngNorm;
layout(location=2) in float aOverhang;
uniform mat4 uVP;
uniform float uZCenter;
uniform float uRScale;
uniform float uZScale;
uniform float uExplodeMm;
uniform float uSpinRad;
out vec3 vEngPos;
out vec3 vWorldPos;
out vec3 vWorldNorm;
out float vOverhang;
void main(){
  float c = cos(uSpinRad), s = sin(uSpinRad);
  vec2 rp = vec2(aEngPos.x*c - aEngPos.y*s, aEngPos.x*s + aEngPos.y*c);
  vec2 rn = vec2(aEngNorm.x*c - aEngNorm.y*s, aEngNorm.x*s + aEngNorm.y*c);
  vEngPos = vec3(rp.x, rp.y, aEngPos.z);
  vec3 wp = vec3((aEngPos.z - uZCenter + uExplodeMm) * uZScale, rp.x * uRScale, rp.y * uRScale);
  vec3 wn = normalize(vec3(aEngNorm.z / max(uZScale, 0.01), rn.x / max(uRScale, 0.01), rn.y / max(uRScale, 0.01)));
  vWorldPos = wp;
  vWorldNorm = wn;
  vOverhang = aOverhang;
  gl_Position = uVP * vec4(wp, 1.0);
}`;

const MESH_FS = `#version 300 es
precision highp float;
in vec3 vEngPos;
in vec3 vWorldPos;
in vec3 vWorldNorm;
in float vOverhang;
uniform vec3 uColor;
uniform vec3 uCamPos;
uniform float uAlpha;
uniform int uCutMode;     // 0=full, 1=quarter_90, 2=half_180, 3=axial_z
uniform int uIsStatic;
uniform float uZSlice;
uniform float uHighlight; // 0..1 glow boost
uniform float uDim;       // 0..1 dim unselected
uniform int uShowOverhang;
uniform int uPickMode;
uniform float uPickIdNorm;
out vec4 fragColor;
void main(){
  if(uCutMode == 1 && uIsStatic == 1){
    if(vEngPos.x > 0.0 && vEngPos.y > 0.0) discard;
  } else if(uCutMode == 2 && uIsStatic == 1){
    if(vEngPos.y > 0.0) discard;
  } else if(uCutMode == 3){
    if(vEngPos.z > uZSlice) discard;
  }
  if(uPickMode == 1){
    fragColor = vec4(uPickIdNorm, 0.0, 0.0, 1.0);
    return;
  }
  vec3 N = normalize(vWorldNorm);
  bool backFace = !gl_FrontFacing;
  if(backFace) N = -N;
  vec3 V = normalize(uCamPos - vWorldPos);
  vec3 L1 = normalize(vec3(0.45, 0.80, 0.65));
  vec3 L2 = normalize(vec3(-0.65, -0.35, 0.55));
  float diff1 = max(dot(N, L1), 0.0);
  float diff2 = max(dot(N, L2), 0.0) * 0.38;
  vec3 H1 = normalize(L1 + V);
  float spec = pow(max(dot(N, H1), 0.0), 42.0) * 0.42;
  float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.22;
  vec3 baseCol = uColor;
  if(uShowOverhang == 1 && vOverhang > 0.5){
    baseCol = vec3(0.95, 0.22, 0.22);
  } else if(backFace){
    baseCol = mix(uColor * 0.72, vec3(0.92, 0.76, 0.52), 0.22);
  }
  float hemi = 0.28 + 0.14 * (N.y * 0.5 + 0.5);
  vec3 col = baseCol * (hemi + diff1 * 0.72 + diff2) + vec3(spec + fresnel * 0.5);
  col = mix(col, mix(col, vec3(0.25, 0.82, 1.0), 0.45) + vec3(0.12), uHighlight);
  col = mix(col, col * 0.42 + vec3(0.05), uDim);
  fragColor = vec4(clamp(col, 0.0, 1.0), uAlpha);
}`;

// Glowing circular particle shader for Main Gas Path, Secondary Air, Fuel Injection
const PART_VS = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aCol;
layout(location=2) in float aSize;
uniform mat4 uVP;
uniform float uPixelRatio;
out vec3 vCol;
void main(){
  vCol = aCol;
  gl_Position = uVP * vec4(aPos, 1.0);
  float dist = max(80.0, gl_Position.w);
  gl_PointSize = clamp(aSize * uPixelRatio * (480.0 / dist), 2.5, 18.0);
}`;

const PART_FS = `#version 300 es
precision highp float;
in vec3 vCol;
uniform int uLightTheme;
out vec4 fragColor;
void main(){
  vec2 d = gl_PointCoord - vec2(0.5);
  float r2 = dot(d, d);
  if(r2 > 0.25) discard;
  float glow = smoothstep(0.25, 0.02, r2);
  if(uLightTheme == 1){
    fragColor = vec4(vCol * 0.72, glow * 0.92);
  } else {
    fragColor = vec4(vCol * (0.85 + 0.45 * glow), glow * 0.92);
  }
}`;

const meshProg = makeProgram(MESH_VS, MESH_FS);
const partProg = makeProgram(PART_VS, PART_FS);

const uMesh = {};
["uVP","uZCenter","uRScale","uZScale","uExplodeMm","uSpinRad","uColor","uCamPos","uAlpha",
 "uCutMode","uIsStatic","uZSlice","uHighlight","uDim","uShowOverhang","uPickMode","uPickIdNorm"]
  .forEach(k => uMesh[k] = gl.getUniformLocation(meshProg, k));
const uPart = {
  uVP: gl.getUniformLocation(partProg, "uVP"),
  uPixelRatio: gl.getUniformLocation(partProg, "uPixelRatio"),
  uLightTheme: gl.getUniformLocation(partProg, "uLightTheme"),
};

// Offscreen picking framebuffer
let pickFBO = null, pickTex = null, pickRB = null, pickW = 256, pickH = 256;
function initPickFBO(){
  pickFBO = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, pickFBO);
  pickTex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, pickTex);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, pickW, pickH, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, pickTex, 0);
  pickRB = gl.createRenderbuffer();
  gl.bindRenderbuffer(gl.RENDERBUFFER, pickRB);
  gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, pickW, pickH);
  gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, pickRB);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
}
initPickFBO();

// ---- Decompress STL meshes via native DecompressionStream('gzip') ----
async function gunzipBase64(b64){
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for(let i=0;i<bin.length;i++) bytes[i] = bin.charCodeAt(i);
  const ds = new DecompressionStream("gzip");
  const w = ds.writable.getWriter();
  w.write(bytes);
  w.close();
  return new Uint8Array(await new Response(ds.readable).arrayBuffer());
}

const GPU_PARTS = [];
const PART_VISIBLE = {};

async function loadAllParts(){
  for(const p of DATA.parts){
    const m = p.mesh;
    const rawV = await gunzipBase64(m.verts_gz_b64);
    const rawOv = await gunzipBase64(m.ov_gz_b64);
    const dv = new DataView(rawV.buffer, rawV.byteOffset, rawV.byteLength);
    const nTris = m.n_tris;
    const bmin = m.bmin, span = [
      Math.max(1e-6, m.bmax[0]-m.bmin[0]),
      Math.max(1e-6, m.bmax[1]-m.bmin[1]),
      Math.max(1e-6, m.bmax[2]-m.bmin[2]),
    ];
    // Interleaved [x, y, z, nx, ny, nz, overhang] * 3 verts per triangle
    const vdata = new Float32Array(nTris * 3 * 7);
    let off = 0, voff = 0;
    for(let t=0;t<nTris;t++){
      const ovFlag = ((rawOv[t >> 3] >> (t & 7)) & 1) ? 1.0 : 0.0;
      const vx = [0,0,0], vy = [0,0,0], vz = [0,0,0];
      for(let k=0;k<3;k++){
        vx[k] = bmin[0] + (dv.getUint16(off, true) / 65535.0) * span[0]; off += 2;
        vy[k] = bmin[1] + (dv.getUint16(off, true) / 65535.0) * span[1]; off += 2;
        vz[k] = bmin[2] + (dv.getUint16(off, true) / 65535.0) * span[2]; off += 2;
      }
      const ux = vx[1]-vx[0], uy = vy[1]-vy[0], uz = vz[1]-vz[0];
      const wx = vx[2]-vx[0], wy = vy[2]-vy[0], wz = vz[2]-vz[0];
      let nx = uy*wz - uz*wy, ny = uz*wx - ux*wz, nz = ux*wy - uy*wx;
      const nl = Math.hypot(nx, ny, nz) || 1.0;
      nx /= nl; ny /= nl; nz /= nl;
      for(let k=0;k<3;k++){
        vdata[voff++] = vx[k]; vdata[voff++] = vy[k]; vdata[voff++] = vz[k];
        vdata[voff++] = nx;    vdata[voff++] = ny;    vdata[voff++] = nz;
        vdata[voff++] = ovFlag;
      }
    }
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, vdata, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 28, 12);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 1, gl.FLOAT, false, 28, 24);
    gl.bindVertexArray(null);

    PART_VISIBLE[p.id] = true;
    GPU_PARTS.push({
      spec: p,
      vao,
      vertCount: nTris * 3,
      rgb: hexToRgb01(p.color),
    });
  }
}

// ---- Parametric 0D/1D Kinematic Particle System (Main + Secondary #089 + Fuel) ----
const N_MAIN = 960, N_SEC = 240, N_FUEL = 200;
const MAX_PARTICLES = N_MAIN + N_SEC + N_FUEL;
const partBufData = new Float32Array(MAX_PARTICLES * 7); // x,y,z, r,g,b, size
const partVAO = gl.createVertexArray();
const partVBO = gl.createBuffer();
gl.bindVertexArray(partVAO);
gl.bindBuffer(gl.ARRAY_BUFFER, partVBO);
gl.bufferData(gl.ARRAY_BUFFER, partBufData.byteLength, gl.DYNAMIC_DRAW);
gl.enableVertexAttribArray(0);
gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
gl.enableVertexAttribArray(1);
gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 28, 12);
gl.enableVertexAttribArray(2);
gl.vertexAttribPointer(2, 1, gl.FLOAT, false, 28, 24);
gl.bindVertexArray(null);

// Deterministic pseudo-random seeds so particle distribution is crisp & repeatable
function makeSeeds(n, salt){
  const arr = [];
  let x = (salt * 1664525 + 1013904223) >>> 0;
  function rnd(){ x = (x * 1664525 + 1013904223) >>> 0; return x / 4294967296.0; }
  for(let i=0;i<n;i++) arr.push({ s0: rnd(), th: rnd()*Math.PI*2, rad: rnd(), ph: rnd()*Math.PI*2 });
  return arr;
}
const MAIN_SEEDS = makeSeeds(N_MAIN, 17);
const SEC_SEEDS = makeSeeds(N_SEC, 43);
const FUEL_SEEDS = makeSeeds(N_FUEL, 91);

function updateParticles(timeSec){
  let cnt = 0;
  const exp = ST.explode;
  const speedScale = Math.max(0.4, Math.min(2.2, TEL.V9_m_s / 550.0));
  const fuelType = TEL.fuel_injection_type || "vaporizer";
  const nInj = GF.geometry_sha256 ? TEL.n_injectors : Math.max(6, Math.min(18, TEL.n_injectors || 12));
  const z = GF.z_mm, radius = GF.r_mm;
  const mix = (a,b,t) => a+(b-a)*t;

  function pushP(xe, ye, ze, expMm, col, sz){
    if(z) expMm *= GF.total_length_mm/388;
    const w = engToWorld(xe, ye, ze, expMm * exp);
    const o = cnt * 7;
    partBufData[o] = w[0]; partBufData[o+1] = w[1]; partBufData[o+2] = w[2];
    partBufData[o+3] = col[0]; partBufData[o+4] = col[1]; partBufData[o+5] = col[2];
    partBufData[o+6] = sz;
    cnt++;
  }

  // 1. Main Gas Path (Stations 0 -> 2 -> 3 -> 4 -> 5 -> 9)
  if(ST.showMain){
    for(let i=0;i<N_MAIN;i++){
      const sd = MAIN_SEEDS[i];
      const s = (sd.s0 + timeSec * 0.24 * speedScale) % 1.0;
      let ze, r, th = sd.th, T = TEL.T0_K, expMm = 0.0, sz = 5.0;
      if(s < 0.14){
        const u = s / 0.14;
        ze = -40.0 + u * 94.0;
        r = (58.0 - 18.0 * u) * (0.45 + 0.55 * sd.rad);
        T = TEL.T0_K + u * (TEL.Tt2_K - TEL.T0_K);
        expMm = -105.0 * u;
      } else if(s < 0.34){
        const u = (s - 0.14) / 0.20;
        ze = 54.0 + u * 66.0;
        r = (26.0 + 52.0 * u) + (sd.rad - 0.5) * 14.0 * (1.0 - 0.5 * u);
        th += u * 2.4; // Impeller swirl
        T = TEL.Tt2_K + u * (TEL.Tt3_K - TEL.Tt2_K);
        expMm = -55.0;
      } else if(s < 0.45){
        const u = (s - 0.34) / 0.11;
        ze = 120.0 + u * 35.0;
        r = 78.0 + 16.0 * u + (sd.rad - 0.5) * 8.0;
        th += 2.4 + 0.35 * (1.0 - u); // Deswirl
        T = TEL.Tt3_K;
        expMm = -25.0;
      } else if(s < 0.72){
        const u = (s - 0.45) / 0.27;
        ze = 155.0 + u * 108.0;
        // Annular combustor flame core r ~ 60..84 mm with gentle recirculation wave
        r = 72.0 + Math.sin(u * Math.PI * 2.0 + sd.ph) * 9.0 + (sd.rad - 0.5) * 12.0;
        th += 2.75 + Math.sin(u * 4.0 + sd.ph) * 0.28;
        T = TEL.Tt3_K + Math.pow(u, 0.72) * (TEL.Tt4_K - TEL.Tt3_K);
        expMm = 55.0;
        sz = 5.4 + 2.4 * Math.sin(u * Math.PI);
      } else if(s < 0.82){
        const u = (s - 0.72) / 0.10;
        ze = 263.0 + u * 37.0;
        r = 63.0 + (sd.rad - 0.5) * 12.0;
        th += 2.75 - u * 1.45; // Turbine work extraction turning
        T = TEL.Tt4_K + u * (TEL.Tt5_K - TEL.Tt4_K);
        expMm = u < 0.5 ? 115.0 : 165.0;
        sz = 5.6;
      } else {
        const u = (s - 0.82) / 0.18;
        ze = 300.0 + u * 155.0;
        r = (58.0 - 16.0 * Math.min(1.0, u * 1.5)) * (0.45 + 0.55 * sd.rad);
        th += 1.30;
        T = TEL.Tt5_K + Math.min(1.0, u * 1.3) * (TEL.T9_K - TEL.Tt5_K);
        expMm = 225.0;
        sz = 5.4 * (1.0 - 0.35 * u);
      }
      if(z){
        const eye = mix(radius.hub, radius.eye, sd.rad);
        const liner = mix(radius.liner_in, radius.liner_out, .3+.4*sd.rad);
        const exducer = mix(radius.exit_hub, radius.turb_tip, sd.rad);
        if(s < .14){
          ze = mix(z.ambient,z.imp_start,s/.14);
          r = eye;
        } else if(s < .34){
          const u = (s-.14)/.20;
          ze = mix(z.imp_start,z.imp_end,u);
          r = mix(eye,radius.imp,u*u);
        } else if(s < .45){
          const u = (s-.34)/.11;
          ze = mix(z.imp_end,z.comb_start,u);
          r = u < .6 ? mix(radius.imp,radius.diff,u/.6) : mix(radius.diff,liner,(u-.6)/.4);
        } else if(s < .72){
          ze = mix(z.comb_start,z.comb_end,(s-.45)/.27);
          r = liner;
        } else if(s < .82){
          const u = (s-.72)/.10;
          ze = mix(z.comb_end,z.turb_end,u);
          const entry = mix(radius.turb_hub,radius.turb_in,sd.rad);
          r = u < .4 ? mix(liner,entry,u/.4) : mix(entry,exducer,(u-.4)/.6);
        } else {
          const u = (s-.82)/.18;
          ze = mix(z.turb_end,z.nozzle_end,1.4*u);
          r = mix(exducer,radius.exit*Math.sqrt(sd.rad),Math.min(1,1.4*u));
        }
      }
      // Keep particles visible inside the cut-open sector when cutaway active
      pushP(r * Math.cos(th), r * Math.sin(th), ze, expMm, tempToRgb(T), sz);
    }
  }

  // 2. Secondary Cooling & Bearing Seal Air (#089 Fig. 3 p.4: behind impeller -> bearings -> shaft tunnel -> NGV gap)
  if(ST.showSec){
    const colSec = [0.13, 0.88, 0.98];
    for(let i=0;i<N_SEC;i++){
      const sd = SEC_SEEDS[i];
      const s = (sd.s0 + timeSec * 0.30) % 1.0;
      let ze, r, th = sd.th;
      if(s < 0.18){
        const u = s / 0.18;
        ze = 120.0 - u * 78.0; // Bleed forward behind impeller to front bearing
        r = 46.0 - 23.0 * u;
      } else if(s < 0.85){
        const u = (s - 0.18) / 0.67;
        ze = 42.0 + u * 224.0; // Straight through front bearing -> shaft tunnel -> rear bearing
        r = 25.0 + (sd.rad - 0.5) * 4.5;
      } else {
        const u = (s - 0.85) / 0.15;
        ze = 266.0 + u * 16.0; // Discharge radially into NGV-to-turbine gap sealing hot gas!
        r = 25.0 + u * 30.0;
      }
      if(z){
        ze = s < .18 ? mix(z.imp_end,z.brg_front,s/.18) :
             s < .85 ? mix(z.brg_front,z.brg_rear,(s-.18)/.67) :
             mix(z.brg_rear,z.rotor_start,(s-.85)/.15);
        r = mix(radius.shaft,radius.tunnel,.2+.6*sd.rad);
      }
      pushP(r * Math.cos(th), r * Math.sin(th), ze, 0.0, colSec, 4.6);
    }
  }

  // 3. Fuel Injection Path (adapts dynamically to vaporizer / rotary_slinger / swirler)
  if(ST.showFuel){
    for(let i=0;i<N_FUEL;i++){
      const sd = FUEL_SEEDS[i];
      const s = (sd.s0 + timeSec * 0.35) % 1.0;
      const injIdx = i % nInj;
      const baseTh = (injIdx / nInj) * Math.PI * 2.0;
      let ze, r, th = baseTh, col = [0.29, 0.87, 0.50], expMm = 55.0;
      if(fuelType.includes("slinger")){
        // #107 Fig. 1 J402 rotary slinger: feed down center of shaft, fling radially out at z~195 mm
        if(s < 0.45){
          const u = s / 0.45;
          ze = 290.0 - u * 95.0;
          r = 10.0;
          expMm = 0.0;
        } else {
          const u = (s - 0.45) / 0.55;
          ze = 195.0 + (sd.rad - 0.5) * 14.0;
          r = 24.0 + u * 54.0;
          th = sd.th + u * 1.8;
          col = [0.29 + 0.68*u, 0.87 - 0.12*u, 0.50 - 0.38*u];
        }
      } else if(fuelType.includes("vaporizer")){
        // #089 Fig. 2-3 & #086: fuel enters rear of vaporizer hook (z=240 -> 165), turns 180 deg into flame
        if(s < 0.55){
          const u = s / 0.55;
          ze = 242.0 - u * 72.0;
          r = 76.0;
        } else {
          const u = (s - 0.55) / 0.45;
          ze = 170.0 + u * 35.0;
          r = 72.0 + (sd.rad - 0.5) * 10.0;
          th = baseTh + (sd.rad - 0.5) * 0.25;
          col = [0.29 + 0.68*u, 0.87 - 0.15*u, 0.50 - 0.40*u];
        }
      } else {
        // Axial dome swirlers (#016)
        ze = 152.0 + s * 52.0;
        r = 72.0 + s * 11.0 * Math.cos(sd.ph);
        th = baseTh + s * 1.1;
        col = [0.29 + 0.68*s, 0.87 - 0.15*s, 0.50 - 0.40*s];
      }
      if(z){
        ze = mix(z.comb_start,z.pz_end,s);
        r = mix(radius.liner_in,radius.liner_out,.5+.1*s*Math.cos(sd.ph));
      }
      pushP(r * Math.cos(th), r * Math.sin(th), ze, expMm, col, 4.8);
    }
  }

  gl.bindBuffer(gl.ARRAY_BUFFER, partVBO);
  gl.bufferSubData(gl.ARRAY_BUFFER, 0, partBufData.subarray(0, cnt * 7));
  return cnt;
}

// ---- Build Left Parts List, Guided Tour & 3D Callout Pins ----
const partsListEl = document.getElementById("partsList");
const pinsLayer = document.getElementById("pinsLayer");
const PIN_ELS = [];

function buildSideLists(){
  partsListEl.innerHTML = "";
  pinsLayer.innerHTML = "";
  PIN_ELS.length = 0;

  for(const p of DATA.parts){
    const row = document.createElement("div");
    row.className = "part-item";
    row.dataset.id = p.id;
    row.innerHTML = `<input type="checkbox" checked title="Ẩn / Hiện khối"/>` +
      `<span class="swatch" style="background:${p.color}"></span>` +
      `<span class="lbl" title="${p.name_vi}">${p.name_vi}</span>`;
    const chk = row.querySelector("input");
    chk.addEventListener("click", e => e.stopPropagation());
    chk.addEventListener("change", () => { PART_VISIBLE[p.id] = chk.checked; });
    row.addEventListener("click", () => selectPart(p.id, true));
    partsListEl.appendChild(row);

    const pin = document.createElement("div");
    pin.className = "pin";
    pin.innerHTML = `<span class="dot" style="background:${p.color}"></span>${p.pin_short || p.name_vi.split(":")[0]}`;
    pin.title = p.name_vi;
    pin.addEventListener("click", () => selectPart(p.id, true));
    pinsLayer.appendChild(pin);
    PIN_ELS.push({ el: pin, spec: p });
  }

  const pillsEl = document.getElementById("tourPills");
  const pillsHtml = DATA.tour_steps.map((t, i) =>
    `<button class="tour-pill" data-step="${i}">${t.step}</button>`
  ).join("");
  pillsEl.innerHTML = pillsHtml;
  pillsEl.querySelectorAll("button").forEach(b =>
    b.addEventListener("click", () => goTourStep(parseInt(b.dataset.step, 10)))
  );
  const cPillsEl = document.getElementById("cTourPills");
  cPillsEl.innerHTML = DATA.tour_steps.map((t, i) =>
    `<button data-cstep="${i}" title="${t.title}">${t.step}</button>`
  ).join("");
  cPillsEl.querySelectorAll("button").forEach(b =>
    b.addEventListener("click", () => {
      document.getElementById("compactCard").classList.remove("hidden");
      document.getElementById("cCardBtn").classList.add("active");
      goTourStep(parseInt(b.dataset.cstep, 10));
    })
  );
}

function updateCompactCardFromSelectionOrTour(){
  const p = ST.selectedId ? DATA.parts.find(x => x.id === ST.selectedId) : null;
  const t = DATA.tour_steps[ST.tourIdx] || DATA.tour_steps[0];
  if(p && ST.focusIds.size === 0){
    document.getElementById("ccTitle").textContent = p.name_vi;
    document.getElementById("ccBody").textContent =
      p.role + (p.metrics && p.metrics.length ? " — " + p.metrics.slice(0, 2).join(" · ") : "");
    document.getElementById("ccCite").textContent = "PDF: " + p.papers;
  } else if(t){
    document.getElementById("ccTitle").textContent = t.title;
    document.getElementById("ccBody").textContent = t.body;
    document.getElementById("ccCite").textContent = "PDF: " + t.papers;
  }
}

function selectPart(partId, flyCam){
  ST.selectedId = partId;
  document.querySelectorAll(".part-item").forEach(el =>
    el.classList.toggle("selected", el.dataset.id === partId)
  );
  PIN_ELS.forEach(item => item.el.classList.toggle("active", item.spec.id === partId));
  const p = DATA.parts.find(x => x.id === partId);
  if(!p){
    document.getElementById("selName").textContent = "Click vào bất kỳ khối 3D nào";
    document.getElementById("selRole").textContent = "Chọn trực tiếp một bộ phận trên mô hình 3D hoặc bấm Bước tiếp trên Guided Tour.";
    document.getElementById("selMat").textContent = "";
    document.getElementById("selMetrics").innerHTML = "";
    document.getElementById("selCite").style.display = "none";
    return;
  }
  document.getElementById("selName").textContent = p.name_vi;
  document.getElementById("selRole").textContent = p.role;
  document.getElementById("selMat").textContent = "Vật liệu / Quy trình: " + p.material;
  document.getElementById("selMetrics").innerHTML = p.metrics.map(m => `<li>${m}</li>`).join("");
  const citeEl = document.getElementById("selCite");
  citeEl.textContent = "Nguồn PDF gốc: " + p.papers;
  citeEl.style.display = "block";
  updateCompactCardFromSelectionOrTour();
  if(flyCam){
    document.getElementById("compactCard").classList.remove("hidden");
    document.getElementById("cCardBtn").classList.add("active");
    const w = engToWorld(p.pin_engine_mm[0], p.pin_engine_mm[1], p.pin_engine_mm[2], p.explode_z_mm * ST.explode);
    ST.camGoal = { yaw: ST.cam.yaw, pitch: ST.cam.pitch, dist: Math.min(ST.cam.dist, 390.0 * Math.max(0.65, RS)), tx: w[0], ty: 0.0 };
  }
}

function goTourStep(idx){
  const n = DATA.tour_steps.length;
  ST.tourIdx = ((idx % n) + n) % n;
  const t = DATA.tour_steps[ST.tourIdx];
  document.querySelectorAll(".tour-pill").forEach((b, i) => b.classList.toggle("active", i === ST.tourIdx));
  document.querySelectorAll("#cTourPills button").forEach((b, i) => b.classList.toggle("active", i === ST.tourIdx));
  document.getElementById("tourStation").textContent = t.station;
  document.getElementById("tourTitle").textContent = t.title;
  document.getElementById("tourBody").textContent = t.body;
  document.getElementById("tourCite").textContent = "Đối chứng PDF: " + t.papers;

  ST.focusIds = new Set(t.focus_parts || []);
  if(t.focus_parts && t.focus_parts.length > 0){
    selectPart(t.focus_parts[0], false);
  } else {
    selectPart(null, false);
  }
  updateCompactCardFromSelectionOrTour();
  setCutMode(t.cut_mode);
  setExplodePct(Math.round((t.explode || 0) * 100), false);
  ST.xray = Boolean(t.xray);
  document.getElementById("xrayChk").checked = ST.xray;
  document.getElementById("cXrayBtn").classList.toggle("active", ST.xray);
  ST.showMain = Boolean(t.show_main);
  ST.showSec = Boolean(t.show_sec);
  ST.showFuel = Boolean(t.show_fuel);
  document.getElementById("flowMainChk").checked = ST.showMain;
  document.getElementById("flowSecChk").checked = ST.showSec;
  document.getElementById("flowFuelChk").checked = ST.showFuel;

  const sc = Math.max(0.65, RS);
  ST.camGoal = {
    yaw: t.camera.yaw * Math.PI / 180.0,
    pitch: t.camera.pitch * Math.PI / 180.0,
    dist: t.camera.dist * sc,
    tx: t.camera.target_x * ZS,
    ty: 0.0,
  };
}

function setCutMode(mode){
  ST.cutMode = mode;
  document.querySelectorAll("#cutBtns button").forEach(b => b.classList.toggle("active", b.dataset.cut === mode));
  document.querySelectorAll("#compactBar [data-ccut]").forEach(b => b.classList.toggle("active", b.dataset.ccut === mode));
  document.getElementById("zSliceWrap").style.display = (mode === "axial_z") ? "block" : "none";
}

function setTheme(isLight){
  ST.lightTheme = Boolean(isLight);
  document.body.classList.toggle("light", ST.lightTheme);
}

function applyLiveDelta(delta){
  if(!delta || delta.requires_mesh_reload || delta.geometry_sha256 !== GF.geometry_sha256) return;
  if(delta.geometry_frame){
    Object.assign(GF, delta.geometry_frame);
    RS = GF.r_scale;
    ZS = GF.z_scale;
  }
  if(delta.telemetry) Object.assign(TEL, delta.telemetry);
  if(Array.isArray(delta.stations)) DATA.stations = delta.stations;
  if(Array.isArray(delta.tour_steps)) DATA.tour_steps = delta.tour_steps;
  if(delta.part_cards){
    for(const p of DATA.parts){
      const c = delta.part_cards[p.id];
      if(c){
        p.role = c.role || p.role;
        p.material = c.material || p.material;
        p.metrics = c.metrics || p.metrics;
        p.papers = c.papers || p.papers;
      }
    }
  }
  if(delta.state_sha256) DATA.state_sha256 = delta.state_sha256;
  refreshTelemetryDOM();
  const t = DATA.tour_steps[ST.tourIdx];
  if(t){
    document.getElementById("tourStation").textContent = t.station;
    document.getElementById("tourTitle").textContent = t.title;
    document.getElementById("tourBody").textContent = t.body;
    document.getElementById("tourCite").textContent = "Đối chứng PDF: " + t.papers;
  }
  if(ST.selectedId) selectPart(ST.selectedId, false);
  updateCompactCardFromSelectionOrTour();
  const sc = Math.max(0.65, RS);
  ST.camGoal = {
    yaw: ST.cam.yaw,
    pitch: ST.cam.pitch,
    dist: (540.0 + 460.0 * ST.targetExplode) * sc,
    tx: ST.cam.tx,
    ty: ST.cam.ty,
  };
}

// ---- Wire Controls ----
document.querySelectorAll("#cutBtns button").forEach(b =>
  b.addEventListener("click", () => setCutMode(b.dataset.cut))
);
const zSlider = document.getElementById("zSliceSlider");
zSlider.min = Math.floor(GF.z_min_mm + 20);
zSlider.max = Math.ceil(GF.z_max_mm + 2);
zSlider.value = zSlider.max;
ST.zSlice = Number(zSlider.value);
document.getElementById("zSliceVal").textContent = `${ST.zSlice} mm`;
zSlider.addEventListener("input", () => {
  ST.zSlice = Number(zSlider.value);
  document.getElementById("zSliceVal").textContent = `${Math.round(ST.zSlice * ZS)} mm`;
});
document.getElementById("xrayChk").addEventListener("change", e => {
  ST.xray = e.target.checked;
  document.getElementById("cXrayBtn").classList.toggle("active", ST.xray);
});
document.getElementById("ovChk").addEventListener("change", e => ST.overhang = e.target.checked);

const expSlider = document.getElementById("expSlider");
function setExplodePct(pct, autoFrame = true){
  const clamped = Math.max(0, Math.min(100, pct));
  expSlider.value = clamped;
  const f = clamped / 100.0;
  ST.targetExplode = f;
  document.getElementById("expVal").textContent = `${clamped}%`;
  const cExp = document.getElementById("cExpBtn");
  cExp.textContent = `Tách ${clamped}%`;
  cExp.classList.toggle("active", clamped > 0);
  if(autoFrame){
    const sc = Math.max(0.65, RS);
    ST.camGoal = {
      yaw: ST.cam.yaw,
      pitch: ST.cam.pitch,
      dist: (540.0 + 460.0 * f) * sc,
      tx: 24.0 * f * ZS,
      ty: 0.0,
    };
  }
}
expSlider.addEventListener("input", () => setExplodePct(Number(expSlider.value), true));
document.getElementById("btnAssemble").addEventListener("click", () => setExplodePct(0, true));
document.getElementById("btnExplode").addEventListener("click", () => setExplodePct(100, true));

document.getElementById("playBtn").addEventListener("click", e => {
  ST.playing = !ST.playing;
  e.target.textContent = ST.playing ? "⏸ Tạm dừng" : "▶ Chạy mô phỏng";
  const cp = document.getElementById("cPlayBtn");
  cp.textContent = ST.playing ? "⏸" : "▶";
  cp.classList.toggle("active", ST.playing);
});
document.getElementById("pinsBtn").addEventListener("click", e => {
  ST.showPins = !ST.showPins;
  e.target.textContent = ST.showPins ? "Nhãn 3D: Bật" : "Nhãn 3D: Tắt";
  e.target.classList.toggle("active", ST.showPins);
  document.getElementById("cPinsBtn").classList.toggle("active", ST.showPins);
  pinsLayer.style.display = ST.showPins ? "block" : "none";
  document.getElementById("leaderSvg").style.display = ST.showPins ? "block" : "none";
});

// Wire Compact Floating Toolbar & Card (active when embedded < 1050 px)
document.querySelectorAll("#compactBar [data-ccut]").forEach(b =>
  b.addEventListener("click", () => setCutMode(b.dataset.ccut))
);
document.getElementById("cXrayBtn").addEventListener("click", () => {
  ST.xray = !ST.xray;
  document.getElementById("xrayChk").checked = ST.xray;
  document.getElementById("cXrayBtn").classList.toggle("active", ST.xray);
});
document.getElementById("cExpBtn").addEventListener("click", () => {
  setExplodePct(ST.targetExplode > 0.5 ? 0 : 100, true);
});
document.getElementById("cPlayBtn").addEventListener("click", () => document.getElementById("playBtn").click());
document.getElementById("cPinsBtn").addEventListener("click", () => document.getElementById("pinsBtn").click());
document.getElementById("cCardBtn").addEventListener("click", e => {
  const card = document.getElementById("compactCard");
  const hide = !card.classList.contains("hidden");
  card.classList.toggle("hidden", hide);
  e.target.classList.toggle("active", !hide);
});
document.getElementById("ccClose").addEventListener("click", () => {
  document.getElementById("compactCard").classList.add("hidden");
  document.getElementById("cCardBtn").classList.remove("active");
});
document.getElementById("ccPrev").addEventListener("click", () => goTourStep(ST.tourIdx - 1));
document.getElementById("ccNext").addEventListener("click", () => goTourStep(ST.tourIdx + 1));
document.getElementById("spdSlider").addEventListener("input", e => {
  ST.speed = Number(e.target.value) / 100.0;
  document.getElementById("spdVal").textContent = ST.speed.toFixed(1) + "x";
});
document.getElementById("flowMainChk").addEventListener("change", e => ST.showMain = e.target.checked);
document.getElementById("flowSecChk").addEventListener("change", e => ST.showSec = e.target.checked);
document.getElementById("flowFuelChk").addEventListener("change", e => ST.showFuel = e.target.checked);

document.querySelectorAll("[data-cam]").forEach(b => b.addEventListener("click", () => {
  const sc = Math.max(0.65, RS), mode = b.dataset.cam;
  if(mode === "side") ST.camGoal = { yaw: 0.0, pitch: 0.04, dist: 500.0 * sc, tx: 0.0, ty: 0.0 };
  else if(mode === "front") ST.camGoal = { yaw: -1.52, pitch: 0.08, dist: 460.0 * sc, tx: 0.0, ty: 0.0 };
  else if(mode === "rear") ST.camGoal = { yaw: 1.52, pitch: 0.08, dist: 460.0 * sc, tx: 0.0, ty: 0.0 };
  else ST.camGoal = { yaw: 0.58, pitch: 0.30, dist: 540.0 * sc, tx: 0.0, ty: 0.0 };
}));

document.getElementById("prevStepBtn").addEventListener("click", () => goTourStep(ST.tourIdx - 1));
document.getElementById("nextStepBtn").addEventListener("click", () => goTourStep(ST.tourIdx + 1));
document.getElementById("clearSelBtn").addEventListener("click", () => {
  ST.focusIds.clear();
  selectPart(null, false);
});
document.getElementById("themeBtn").addEventListener("click", () => setTheme(!ST.lightTheme));

// ---- Mouse Orbit, Pan, Zoom & Click Picking ----
let dragMode = 0, lastX = 0, lastY = 0, downX = 0, downY = 0;
canvas.addEventListener("contextmenu", e => e.preventDefault());
canvas.addEventListener("mousedown", e => {
  ST.camGoal = null;
  dragMode = (e.button === 2 || e.shiftKey) ? 2 : 1;
  lastX = downX = e.clientX; lastY = downY = e.clientY;
});
window.addEventListener("mousemove", e => {
  if(!dragMode) return;
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  lastX = e.clientX; lastY = e.clientY;
  if(dragMode === 1){
    ST.cam.yaw += dx * 0.008;
    ST.cam.pitch = Math.max(-1.42, Math.min(1.42, ST.cam.pitch + dy * 0.008));
  } else {
    const panScale = ST.cam.dist * 0.0014;
    ST.cam.tx -= dx * panScale * Math.cos(ST.cam.yaw);
    ST.cam.ty += dy * panScale;
  }
});
window.addEventListener("mouseup", e => {
  if(dragMode === 1 && Math.hypot(e.clientX - downX, e.clientY - downY) < 5){
    performPick(e.clientX, e.clientY);
  }
  dragMode = 0;
});
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  ST.camGoal = null;
  ST.cam.dist = Math.max(120.0, Math.min(1900.0, ST.cam.dist * (e.deltaY > 0 ? 1.09 : 0.92)));
}, { passive: false });

function getCameraMatrices(aspect){
  const cy = Math.cos(ST.cam.yaw), sy = Math.sin(ST.cam.yaw);
  const cp = Math.cos(ST.cam.pitch), sp = Math.sin(ST.cam.pitch);
  const eye = [
    ST.cam.tx + ST.cam.dist * cp * sy,
    ST.cam.ty + ST.cam.dist * sp,
    ST.cam.dist * cp * cy,
  ];
  const view = mat4LookAt(eye, [ST.cam.tx, ST.cam.ty, 0.0], [0.0, 1.0, 0.0]);
  const proj = mat4Persp(38.0 * Math.PI / 180.0, aspect, 4.0, 4000.0);
  return { vp: mat4Mul(proj, view), eye };
}

function cutModeInt(){
  return ST.cutMode === "quarter_90" ? 1 : (ST.cutMode === "half_180" ? 2 : (ST.cutMode === "axial_z" ? 3 : 0));
}

function shouldDrawPart(gp){
  const sp = gp.spec;
  if(!PART_VISIBLE[sp.id]) return false;
  // Show standalone diffuser/NGV detail rings only when X-Ray, Exploded > 10%, selected, or parent monolith hidden
  if(sp.detail_overlay && !GF.geometry_sha256){
    const parentId = sp.id === "crossover_diffuser_vanes"
      ? "static_monolith_1_front_diffuser"
      : "static_monolith_2_combustor_ngv";
    return ST.xray || ST.explode > 0.10 || ST.selectedId === sp.id || ST.focusIds.has(sp.id) || !PART_VISIBLE[parentId];
  }
  return true;
}

function drawMeshList(vp, eye, pickMode){
  gl.useProgram(meshProg);
  gl.uniformMatrix4fv(uMesh.uVP, false, vp);
  gl.uniform1f(uMesh.uZCenter, ZC);
  gl.uniform1f(uMesh.uRScale, RS);
  gl.uniform1f(uMesh.uZScale, ZS);
  gl.uniform3fv(uMesh.uCamPos, eye);
  gl.uniform1i(uMesh.uCutMode, cutModeInt());
  gl.uniform1f(uMesh.uZSlice, ST.zSlice);
  gl.uniform1i(uMesh.uShowOverhang, ST.overhang ? 1 : 0);
  gl.uniform1i(uMesh.uPickMode, pickMode ? 1 : 0);

  const hasFocus = (ST.selectedId !== null) || (ST.focusIds.size > 0);
  const opaqueList = [], alphaList = [];
  for(const gp of GPU_PARTS){
    if(!shouldDrawPart(gp)) continue;
    const isGhost = (!pickMode) && ST.xray && gp.spec.is_static && !gp.spec.detail_overlay;
    (isGhost ? alphaList : opaqueList).push(gp);
  }

  function renderOne(gp, alphaVal){
    const sp = gp.spec;
    const isHi = (ST.selectedId === sp.id) || ST.focusIds.has(sp.id);
    gl.uniform1f(uMesh.uExplodeMm, sp.explode_z_mm * ST.explode);
    gl.uniform1f(uMesh.uSpinRad, sp.spins ? ST.rotorAngle : 0.0);
    gl.uniform3fv(uMesh.uColor, gp.rgb);
    gl.uniform1f(uMesh.uAlpha, alphaVal);
    gl.uniform1i(uMesh.uIsStatic, sp.is_static ? 1 : 0);
    gl.uniform1f(uMesh.uHighlight, isHi ? 0.85 : 0.0);
    gl.uniform1f(uMesh.uDim, (hasFocus && !isHi) ? 0.55 : 0.0);
    gl.uniform1f(uMesh.uPickIdNorm, sp.pick_id / 255.0);
    gl.bindVertexArray(gp.vao);
    gl.drawArrays(gl.TRIANGLES, 0, gp.vertCount);
  }

  gl.disable(gl.BLEND);
  gl.depthMask(true);
  for(const gp of opaqueList) renderOne(gp, 1.0);

  if(alphaList.length > 0 && !pickMode){
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    for(const gp of alphaList) renderOne(gp, 0.24);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }
  gl.bindVertexArray(null);
}

function performPick(clientX, clientY){
  const rect = canvas.getBoundingClientRect();
  const u = (clientX - rect.left) / Math.max(1, rect.width);
  const v = 1.0 - (clientY - rect.top) / Math.max(1, rect.height);
  if(u < 0 || u > 1 || v < 0 || v > 1) return;
  const { vp, eye } = getCameraMatrices(rect.width / Math.max(1, rect.height));
  gl.bindFramebuffer(gl.FRAMEBUFFER, pickFBO);
  gl.viewport(0, 0, pickW, pickH);
  gl.clearColor(0, 0, 0, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);
  drawMeshList(vp, eye, true);
  const px = Math.min(pickW - 1, Math.max(0, Math.floor(u * pickW)));
  const py = Math.min(pickH - 1, Math.max(0, Math.floor(v * pickH)));
  const buf = new Uint8Array(4);
  gl.readPixels(px, py, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  const hitId = buf[0];
  if(hitId > 0){
    const hit = DATA.parts.find(p => p.pick_id === hitId);
    if(hit){
      ST.focusIds.clear();
      selectPart(hit.id, false);
    }
  }
}

// ---- Main Animation Loop ----
let simTime = 0.0, lastMs = performance.now();
function resizeCanvas(){
  const dpr = Math.min(2.0, window.devicePixelRatio || 1.0);
  const w = Math.max(100, Math.floor(canvas.clientWidth * dpr));
  const h = Math.max(100, Math.floor(canvas.clientHeight * dpr));
  if(canvas.width !== w || canvas.height !== h){
    canvas.width = w; canvas.height = h;
  }
  return dpr;
}

function frame(nowMs){
  const dt = Math.min(0.05, Math.max(0.001, (nowMs - lastMs) * 0.001));
  lastMs = nowMs;

  ST.explode += (ST.targetExplode - ST.explode) * Math.min(1.0, dt * 10.0);
  if(ST.camGoal){
    const k = Math.min(1.0, dt * 6.5);
    ST.cam.yaw += (ST.camGoal.yaw - ST.cam.yaw) * k;
    ST.cam.pitch += (ST.camGoal.pitch - ST.cam.pitch) * k;
    ST.cam.dist += (ST.camGoal.dist - ST.cam.dist) * k;
    ST.cam.tx += (ST.camGoal.tx - ST.cam.tx) * k;
    ST.cam.ty += (ST.camGoal.ty - ST.cam.ty) * k;
    if(Math.abs(ST.camGoal.yaw - ST.cam.yaw) < 0.002 && Math.abs(ST.camGoal.dist - ST.cam.dist) < 0.5){
      ST.camGoal = null;
    }
  }
  if(ST.playing){
    simTime += dt * ST.speed;
    // Visual angular speed scaled monotonically with N_des_rpm (readable spin, not aliasing)
    const omegaVis = (3.2 + 3.8 * Math.min(1.5, TEL.N_des_rpm / 65000.0)) * ST.speed;
    ST.rotorAngle = (ST.rotorAngle + dt * omegaVis) % (Math.PI * 2.0);
  }

  const dpr = resizeCanvas();
  gl.viewport(0, 0, canvas.width, canvas.height);
  if(ST.lightTheme) gl.clearColor(0.89, 0.91, 0.94, 1.0);
  else gl.clearColor(0.035, 0.059, 0.114, 1.0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);

  const { vp, eye } = getCameraMatrices(canvas.width / Math.max(1, canvas.height));
  drawMeshList(vp, eye, false);

  const pCount = updateParticles(simTime);
  if(pCount > 0){
    gl.useProgram(partProg);
    gl.uniformMatrix4fv(uPart.uVP, false, vp);
    gl.uniform1f(uPart.uPixelRatio, dpr);
    gl.uniform1i(uPart.uLightTheme, ST.lightTheme ? 1 : 0);
    gl.enable(gl.BLEND);
    if(ST.lightTheme) gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    else gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.depthMask(false);
    gl.bindVertexArray(partVAO);
    gl.drawArrays(gl.POINTS, 0, pCount);
    gl.bindVertexArray(null);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }

  // Update 3D-projected HTML pins with peripheral top/bottom callout shelves + SVG leader lines (zero overlap)
  const leaderSvg = document.getElementById("leaderSvg");
  if(ST.showPins){
    const cw = canvas.clientWidth, ch = canvas.clientHeight;
    const topPins = [], botPins = [];
    for(const item of PIN_ELS){
      const sp = item.spec;
      const gp = GPU_PARTS.find(g => g.spec.id === sp.id);
      if(!gp || !shouldDrawPart(gp)){
        item.el.style.display = "none";
        continue;
      }
      const w = engToWorld(sp.pin_engine_mm[0], sp.pin_engine_mm[1], sp.pin_engine_mm[2], sp.explode_z_mm * ST.explode);
      const pr = projectPoint(vp, w[0], w[1], w[2], cw, ch);
      if(!pr || pr[0] < 6 || pr[0] > cw - 6 || pr[1] < 6 || pr[1] > ch - 6){
        item.el.style.display = "none";
        continue;
      }
      item.el.style.display = "flex";
      const bw = Math.max(88, item.el.offsetWidth || 115);
      const side = (sp.pin_side === "bottom") ? "bottom" : "top";
      const rec = { item, sp, ax: pr[0], ay: pr[1], bw, lx: pr[0], ly: pr[1], side };
      (side === "top" ? topPins : botPins).push(rec);
    }

    function layoutShelf(list, isTop){
      list.sort((a, b) => a.ax - b.ax);
      const isCompact = window.innerWidth <= 1050;
      const baseY = isTop ? (isCompact ? 54 : 26) : Math.max(120, ch - (isCompact ? 86 : 134));
      const stepY = isTop ? 26 : -26;
      const placed = [];
      for(const r of list){
        const half = r.bw * 0.5;
        r.lx = Math.max(half + 10, Math.min(cw - half - 10, r.ax));
        let row = 0;
        while(row < 3){
          const candY = baseY + row * stepY;
          const clash = placed.some(o => Math.abs(o.ly - candY) < 22 && Math.abs(o.lx - r.lx) < (o.bw + r.bw) * 0.5 + 8);
          if(!clash){ r.ly = candY; break; }
          row++;
        }
        if(row >= 3) r.ly = baseY + 2 * stepY;
        placed.push(r);
      }
    }
    layoutShelf(topPins, true);
    layoutShelf(botPins, false);

    let svgParts = "";
    const lineOp = ST.lightTheme ? "0.72" : "0.62";
    for(const r of [...topPins, ...botPins]){
      r.item.el.style.left = r.lx.toFixed(1) + "px";
      r.item.el.style.top = r.ly.toFixed(1) + "px";
      const edgeY = r.side === "top" ? r.ly + 11 : r.ly - 11;
      const hi = (ST.selectedId === r.sp.id || ST.focusIds.has(r.sp.id));
      const sw = hi ? "1.8" : "1.1";
      svgParts += `<line x1="${r.ax.toFixed(1)}" y1="${r.ay.toFixed(1)}" x2="${r.lx.toFixed(1)}" y2="${edgeY.toFixed(1)}" stroke="${r.sp.color}" stroke-opacity="${hi ? '0.95' : lineOp}" stroke-width="${sw}" stroke-dasharray="${hi ? '' : '3,2'}"/>` +
        `<circle cx="${r.ax.toFixed(1)}" cy="${r.ay.toFixed(1)}" r="${hi ? 4.0 : 2.8}" fill="${r.sp.color}" stroke="#0f172a" stroke-width="1"/>`;
    }
    leaderSvg.innerHTML = svgParts;
  } else {
    leaderSvg.innerHTML = "";
  }
  requestAnimationFrame(frame);
}

// Expose test & live-sync hooks for QtWebEngineView & automated verification
window.__TURBOJET_EXPLAINER__ = {
  getState: () => ({
    partCount: GPU_PARTS.length,
    cutMode: ST.cutMode,
    explode: ST.explode,
    tourIdx: ST.tourIdx,
    selectedId: ST.selectedId,
    totalTriangles: GF.total_triangles,
    F_net_N: TEL.F_net_N,
    r_scale: RS,
    fuel_injection_type: TEL.fuel_injection_type,
    lightTheme: ST.lightTheme,
  }),
  goTourStep,
  setExplodePct,
  setCutMode,
  selectPart,
  setTheme,
  applyLiveDelta,
};

loadAllParts().then(() => {
  buildSideLists();
  goTourStep(0);
  document.getElementById("loadingOverlay").style.display = "none";
  requestAnimationFrame(frame);
}).catch(err => {
  document.getElementById("loadingOverlay").innerHTML =
    `<div class="err-box"><b>Lỗi khởi tạo 3D:</b><br/>${String(err)}</div>`;
});
})();
</script>
</body>
</html>
"""
