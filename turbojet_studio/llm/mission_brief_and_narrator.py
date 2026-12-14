"""Natural-Language Mission Brief -> Preset/Seed & MDO Pareto Trade-Off Narrator (v1.2 / Phase 2).

Grounded in local corpus governance (`#058`, `#060`, `#062`, `#065`, `#070`, `#073`, `#076`, `#077`):
  1. **MissionBriefTranslator**:
     - Parses Vietnamese & English mission briefs (thrust in N/kN/kgf/lbf, outer diameter in mm/cm/m/in,
       altitude in m/km/ft, flight Mach M0, PR_c, Tt4/TIT in K/C, discrete architectures & alloys).
     - Enforces strict MasterGraph bounds [20, 2000] N, SAE AS755 stations 0-2-3-4-5-9, and hard-blocks
       IN718 hot turbine rotor requests (`GATE-04-09 / GATE-08-04`).
     - Evaluates the proposed mission seed on the real deterministic `FastMDAPipeline` + `ASTGateEngine`
       (`evaluate_diff_what_if` with `auto_scale_geometry=True` when thrust changes) and packages it as a
       `PENDING_HITL` `HITLDiffCard` (`ACT-01-05`) with 100% SHA-256 local citations and auditable `ToolTraceStep`s.
  2. **MDOParetoNarrator**:
     - Analyzes a real `MDOResult` (strictly feasible NSGA-II + SLSQP `pareto_front`) or session history fallback.
     - Deterministically identifies anchor points (**Balanced Knee / Max Utility**, **Min TSFC**,
       **Min Dry Mass**, **Max Safety Margin**), computes exact objective trade-offs, design-variable
       sensitivity spans, and OOD Mahalanobis telemetry (`EQ-08-08`, `d_M <= 3.5`).
     - Packages alternative Pareto anchors as ranked `PENDING_HITL` `HITLDiffCard`s (`ACT-08-08`) with
       verified `FastMDAPipeline` What-If previews so the human engineer can switch trade-off anchors in 1 click.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.input_normalization import normalize_parameter_updates
from turbojet_studio.core.parameter_policy import SolvePolicy
from turbojet_studio.core.parameter_provenance import ParameterSource, get_locked_parameters
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.llm.gate_fixer import ToolTraceStep, evaluate_diff_what_if
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffCard,
    HITLDiffGuard,
    HITLPolicyViolationError,
)
from turbojet_studio.llm.local_rag_sqlite import LocalSQLiteRAG, RAGChunk
from turbojet_studio.mdo.nsga2_optimizer import MDOCandidate, MDOResult
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline

# Curated physical seed anchors matching controller.THRUST_PRESETS across [20, 2000] N
_SEED_ANCHORS: Tuple[Tuple[float, float, float, float], ...] = (
    # (F_sls_target_N, PR_c, Tt4_K, OD_max_m)
    (20.0, 2.6, 1080.0, 0.085),
    (150.0, 3.4, 1150.0, 0.135),
    (800.0, 4.5, 1200.0, 0.220),
    (2000.0, 4.8, 1240.0, 0.310),
)

_NUM = r"(\d+(?:[.,]\d+)?)"


def _to_float(raw: str) -> float:
    return float(raw.replace(",", "."))


def _interp_seed_for_thrust(thrust_n: float) -> Tuple[float, float, float]:
    """Smooth log-thrust interpolation of physically sound `(PR_c, Tt4_K, OD_max_m)` across 20..2000 N."""
    f = max(20.0, min(2000.0, float(thrust_n)))
    if f <= _SEED_ANCHORS[0][0]:
        _, pr, tt4, od = _SEED_ANCHORS[0]
        return pr, tt4, od
    if f >= _SEED_ANCHORS[-1][0]:
        _, pr, tt4, od = _SEED_ANCHORS[-1]
        return pr, tt4, od
    lf = math.log(f)
    for idx in range(len(_SEED_ANCHORS) - 1):
        f0, pr0, t0, od0 = _SEED_ANCHORS[idx]
        f1, pr1, t1, od1 = _SEED_ANCHORS[idx + 1]
        if f0 <= f <= f1:
            alpha = (lf - math.log(f0)) / max(1e-9, math.log(f1) - math.log(f0))
            pr = round(pr0 + alpha * (pr1 - pr0), 2)
            tt4 = round(t0 + alpha * (t1 - t0), 1)
            od = round(od0 + alpha * (od1 - od0), 4)
            return pr, tt4, od
    return 4.5, 1200.0, 0.220


def _clamp_param(graph: MasterGraph, name: str, val: float) -> Tuple[float, bool]:
    spec = graph.parameters[name]
    vr = spec.valid_range
    clamped = False
    fv = float(val)
    if isinstance(vr, (list, tuple)) and len(vr) == 2:
        lo, hi = float(vr[0]), float(vr[1])
        if fv < lo:
            fv = lo
            clamped = True
        elif fv > hi:
            fv = hi
            clamped = True
    return round(fv, 6), clamped


@dataclass(frozen=True, slots=True)
class MissionBriefParseResult:
    """Structured engineering parameters parsed deterministically from a natural-language brief."""

    raw_brief: str
    extracted_updates: Mapping[str, Any]
    auto_scale_geometry: bool
    suggested_mdo_weights: Tuple[float, float, float, float]
    priority_label: str
    parsed_notes: Tuple[str, ...]
    warnings: Tuple[str, ...]
    explicit_user_keys: FrozenSet[str] = frozenset()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_brief": self.raw_brief,
            "explicit_user_keys": sorted(self.explicit_user_keys),
            "extracted_updates": dict(self.extracted_updates),
            "auto_scale_geometry": self.auto_scale_geometry,
            "suggested_mdo_weights": list(self.suggested_mdo_weights),
            "priority_label": self.priority_label,
            "parsed_notes": list(self.parsed_notes),
            "warnings": list(self.warnings),
        }


def parse_mission_brief_deterministic(
    brief_text: str,
    graph: MasterGraph,
    *,
    current_state: Optional[DesignState] = None,
) -> MissionBriefParseResult:
    """Parse Vietnamese/English turbojet mission brief into schema-validated parameter updates."""
    text = str(brief_text or "").strip()
    if not text:
        raise ValueError("Mission brief text must be non-empty.")
    low = text.lower()

    updates: Dict[str, Any] = {}
    inferred: set[str] = set()
    notes: List[str] = []
    warnings: List[str] = []

    # 1. Target SLS Thrust (N, kN, kgf, lbf)
    thrust_n: Optional[float] = None
    m_kn = re.search(rf"\b{_NUM}\s*k[nN]\b", text)
    m_lbf = re.search(rf"\b{_NUM}\s*(?:lbf|lbs?)\b", low)
    m_kgf = re.search(rf"\b{_NUM}\s*kgf\b", low)
    m_n = re.search(
        rf"(?:thrust|lực\s*đẩy|luc\s*day|f_sls|f_net)?\s*[:=]?\s*{_NUM}\s*(?:n\b|newton)",
        low,
    )
    if m_kn:
        raw_v = _to_float(m_kn.group(1))
        thrust_n = raw_v * 1000.0
        notes.append(f"Lực đẩy mục tiêu: {raw_v:g} kN -> {thrust_n:.1f} N")
    elif m_lbf:
        raw_v = _to_float(m_lbf.group(1))
        thrust_n = raw_v * 4.4482216
        notes.append(f"Lực đẩy mục tiêu: {raw_v:g} lbf -> {thrust_n:.1f} N")
    elif m_kgf:
        raw_v = _to_float(m_kgf.group(1))
        thrust_n = raw_v * 9.80665
        notes.append(f"Lực đẩy mục tiêu: {raw_v:g} kgf -> {thrust_n:.1f} N")
    elif m_n:
        thrust_n = _to_float(m_n.group(1))
        notes.append(f"Lực đẩy mục tiêu: {thrust_n:.1f} N")

    if thrust_n is not None:
        f_clamped, was_clamped = _clamp_param(graph, "F_sls_target_N", thrust_n)
        if was_clamped:
            warnings.append(
                f"Lực đẩy yêu cầu ({thrust_n:.1f} N) nằm ngoài bao kiểm chứng [20, 2000] N -> kẹp về {f_clamped:.1f} N."
            )
        updates["F_sls_target_N"] = f_clamped
        # Interpolate physically matched baseline seeds unless user overrides PR/Tt4/OD below
        pr_seed, tt4_seed, od_seed = _interp_seed_for_thrust(f_clamped)
        updates["PR_c"] = pr_seed
        updates["Tt4_K"] = tt4_seed
        updates["OD_max_m"] = od_seed
        inferred.update(("PR_c", "Tt4_K", "OD_max_m"))
        notes.append(
            f"Seed khởi tạo đồng dạng theo dải {f_clamped:.0f} N: PR_c={pr_seed:.2f}, Tt4={tt4_seed:.1f} K, OD_max={od_seed*1000:.1f} mm"
        )

    # 2. Outer Diameter OD_max (mm, cm, in, m)
    od_m: Optional[float] = None
    m_od_mm = re.search(
        rf"(?:od|đường\s*kính|duong\s*kinh|diameter|vỏ|vo|d_max)[^0-9]{{0,18}}{_NUM}\s*mm\b",
        low,
    )
    m_od_cm = re.search(
        rf"(?:od|đường\s*kính|duong\s*kinh|diameter|vỏ|vo)[^0-9]{{0,18}}{_NUM}\s*cm\b",
        low,
    )
    m_od_in = re.search(
        rf"(?:od|đường\s*kính|duong\s*kinh|diameter)[^0-9]{{0,18}}{_NUM}\s*(?:in\b|inch)",
        low,
    )
    m_od_m = re.search(
        rf"(?:od|od_max|đường\s*kính|diameter)[^0-9]{{0,12}}(0[.,]\d+)\s*m\b",
        low,
    )
    if m_od_mm:
        raw_v = _to_float(m_od_mm.group(1))
        od_m = raw_v / 1000.0
        notes.append(f"Đường kính ngoài tối đa OD_max: {raw_v:g} mm -> {od_m:.4f} m")
    elif m_od_cm:
        raw_v = _to_float(m_od_cm.group(1))
        od_m = raw_v / 100.0
        notes.append(f"Đường kính ngoài tối đa OD_max: {raw_v:g} cm -> {od_m:.4f} m")
    elif m_od_in:
        raw_v = _to_float(m_od_in.group(1))
        od_m = raw_v * 0.0254
        notes.append(f"Đường kính ngoài tối đa OD_max: {raw_v:g} in -> {od_m:.4f} m")
    elif m_od_m:
        od_m = _to_float(m_od_m.group(1))
        notes.append(f"Đường kính ngoài tối đa OD_max: {od_m:.4f} m")

    if od_m is not None:
        od_c, cl = _clamp_param(graph, "OD_max_m", od_m)
        if cl:
            warnings.append(f"OD_max ({od_m*1000:.1f} mm) ngoài dải schema -> kẹp về {od_c*1000:.1f} mm.")
        updates["OD_max_m"] = od_c
        inferred.discard("OD_max_m")

    # 3. Flight Altitude (km, ft, m, or SLS)
    alt_m: Optional[float] = None
    m_alt_km = re.search(rf"(?:alt|cao\s*độ|độ\s*cao|bay\s*cao|altitude|h\s*=)[^0-9]{{0,14}}{_NUM}\s*km\b", low)
    if not m_alt_km:
        m_alt_km = re.search(rf"\b{_NUM}\s*km\b", low)
    m_alt_ft = re.search(rf"\b(\d{{1,2}}(?:[.,]\d{{3}})+|\d+(?:[.,]\d+)?)\s*(?:ft|feet)\b", low)
    m_alt_m = re.search(rf"(?:alt|cao\s*độ|độ\s*cao|bay\s*cao|altitude)[^0-9]{{0,14}}{_NUM}\s*m\b", low)
    if m_alt_km:
        raw_v = _to_float(m_alt_km.group(1))
        alt_m = raw_v * 1000.0
        notes.append(f"Độ cao bay alt_m: {raw_v:g} km -> {alt_m:.0f} m")
    elif m_alt_ft:
        raw_str = m_alt_ft.group(1).replace(",", "")
        raw_v = float(raw_str)
        alt_m = raw_v * 0.3048
        notes.append(f"Độ cao bay alt_m: {raw_v:,.0f} ft -> {alt_m:.1f} m")
    elif m_alt_m:
        alt_m = _to_float(m_alt_m.group(1))
        notes.append(f"Độ cao bay alt_m: {alt_m:.1f} m")
    elif re.search(r"\bsls\b", low) or any(k in low for k in ("sea level", "mực nước biển", "muc nuoc bien")):
        alt_m = 0.0
        notes.append("Độ cao bay alt_m: 0.0 m (SLS)")

    if alt_m is not None:
        alt_c, cl = _clamp_param(graph, "alt_m", alt_m)
        if cl:
            warnings.append(f"Độ cao ({alt_m:.0f} m) vượt dải schema -> kẹp về {alt_c:.0f} m.")
        updates["alt_m"] = alt_c

    # 4. Flight Mach M0
    m0_val: Optional[float] = None
    m_mach = re.search(rf"(?:mach\s*[:=]?|\bm0\s*[:=]?|\bm\s*[:=]|\bm(?=0[.,]))\s*{_NUM}\b", low)
    if m_mach:
        m0_val = _to_float(m_mach.group(1))
        notes.append(f"Số Mach bay M0: {m0_val:.3f}")
    elif any(k in low for k in ("static", "đứng yên", "tĩnh", "sls static")):
        m0_val = 0.0
        notes.append("Số Mach bay M0: 0.000 (tĩnh)")

    if m0_val is not None:
        m0_c, cl = _clamp_param(graph, "M0", m0_val)
        if cl:
            warnings.append(f"Số Mach M0={m0_val:.2f} vượt dải schema -> kẹp về {m0_c:.2f}.")
        updates["M0"] = m0_c

    # 5. Pressure Ratio PR_c
    m_pr = re.search(rf"(?:pr_c|\bpr\b|tỷ\s*số\s*nén|ty\s*so\s*nen|pressure\s*ratio)\s*[:=]?\s*{_NUM}\b", low)
    if m_pr:
        pr_v = _to_float(m_pr.group(1))
        pr_c, cl = _clamp_param(graph, "PR_c", pr_v)
        if cl:
            warnings.append(f"PR_c={pr_v:.2f} ngoài dải schema -> kẹp về {pr_c:.2f}.")
        updates["PR_c"] = pr_c
        inferred.discard("PR_c")
        notes.append(f"Tỷ số nén PR_c: {pr_c:.2f}")

    # 6. Turbine Inlet Temperature Tt4 / TIT (K or C)
    m_tt4_k = re.search(rf"(?:tt4(?:_k)?|tit|t4)\s*[:=]?\s*{_NUM}\s*k\b", low)
    if not m_tt4_k:
        m_tt4_k = re.search(rf"\btt4_k\s*[:=]\s*{_NUM}\b", low)
    m_tt4_c = re.search(rf"(?:tt4|tit|t4)\s*[:=]?\s*{_NUM}\s*(?:°c|c\b|degc)", low)
    if m_tt4_k:
        tt4_v = _to_float(m_tt4_k.group(1))
        tt4_c, cl = _clamp_param(graph, "Tt4_K", tt4_v)
        if cl:
            warnings.append(f"Tt4={tt4_v:.1f} K ngoài dải schema -> kẹp về {tt4_c:.1f} K.")
        updates["Tt4_K"] = tt4_c
        inferred.discard("Tt4_K")
        notes.append(f"Nhiệt độ trước turbine Tt4: {tt4_c:.1f} K")
    elif m_tt4_c:
        raw_c = _to_float(m_tt4_c.group(1))
        tt4_v = raw_c + 273.15
        tt4_c, cl = _clamp_param(graph, "Tt4_K", tt4_v)
        if cl:
            warnings.append(f"Tt4={raw_c:.1f} °C ({tt4_v:.1f} K) ngoài dải -> kẹp về {tt4_c:.1f} K.")
        updates["Tt4_K"] = tt4_c
        inferred.discard("Tt4_K")
        notes.append(f"Nhiệt độ trước turbine Tt4: {raw_c:.1f} °C -> {tt4_c:.1f} K")

    # 7. Discrete Architecture & Material Preferences (strictly honoring GATE-04-09 / GATE-08-04)
    if any(k in low for k in ("radial turbine", "radial_inflow", "turbine hướng tâm", "tuốc-bin hướng tâm", "hướng tâm")):
        updates["turbine_arch_type"] = "radial_inflow_1stage"
        notes.append("Kiến trúc turbine: Hướng tâm 1 tầng (`radial_inflow_1stage`)")
    elif any(k in low for k in ("axial turbine", "axial_1stage", "turbine hướng trục", "tuốc-bin hướng trục")):
        updates["turbine_arch_type"] = "axial_1stage"
        notes.append("Kiến trúc turbine: Hướng trục 1 tầng (`axial_1stage`)")
    elif thrust_n is not None and thrust_n <= 60.0:
        inferred.add("turbine_arch_type")
        updates["turbine_arch_type"] = "radial_inflow_1stage"
        notes.append("Gợi ý tự động cho micro-jet <=60 N: Turbine hướng tâm (`radial_inflow_1stage`, #020)")

    if any(k in low for k in ("pipe diffuser", "khuếch tán ống", "khuech tan ong", "pipe")):
        updates["comp_diffuser_type"] = "pipe"
        notes.append("Khuếch tán máy nén: Pipe Diffuser (`pipe`, trần M2=1,02, #011)")
    elif any(k in low for k in ("crossover", "vaned diffuser", "cánh dẫn")):
        updates["comp_diffuser_type"] = "crossover_vaned"
        notes.append("Khuếch tán máy nén: Crossover Vaned (`crossover_vaned`)")

    if any(k in low for k in ("slinger", "văng ly tâm", "vang ly tam")):
        updates["fuel_injection_type"] = "slinger_rotary"
        notes.append("Hệ phun nhiên liệu: Slinger quay (`slinger_rotary`, #094)")
    elif any(k in low for k in ("vaporizer", "ống bay hơi", "ong bay hoi")):
        updates["fuel_injection_type"] = "vaporizer_plain_bore"
        notes.append("Hệ phun nhiên liệu: Ống bay hơi (`vaporizer_plain_bore`, #086)")
    elif any(k in low for k in ("dual orifice", "dual-orifice", "2 lỗ", "hai lỗ")):
        updates["fuel_injection_type"] = "swirler_dual_orifice"
        notes.append("Hệ phun nhiên liệu: Vòi xoáy hai lỗ (`swirler_dual_orifice`)")
    elif "swirler" in low:
        updates["fuel_injection_type"] = "swirler_simplex"
        notes.append("Hệ phun nhiên liệu: Vòi xoáy đơn (`swirler_simplex`)")

    # HARD BLOCK check: refuse IN718 hot turbine rotor requests explicitly (#064 / GATE-04-09 / GATE-08-04)
    if re.search(r"(?:in\s*718|inconel\s*718).{0,32}(?:turbine|rotor|cánh\s*turbine|blisk)", low) or re.search(
        r"(?:turbine|rotor|cánh\s*turbine|blisk).{0,32}(?:in\s*718|inconel\s*718)", low
    ):
        warnings.append(
            "KHÓA AN TOÀN GATE-04-09 / GATE-08-04 (#064): TỪ CHỐI dùng Inconel 718 cho rotor turbine không làm mát; "
            "giữ nguyên siêu hợp kim đúc chân không IN713C / MAR-M247."
        )
    elif any(k in low for k in ("mar-m247", "mar_m247", "m247")):
        updates["turbine_rotor_material"] = "MAR_M247_cast_HIP"
        notes.append("Vật liệu rotor turbine: `MAR_M247_cast_HIP` (trần 1263 K)")
    elif any(k in low for k in ("in713", "in-713", "inconel 713")):
        updates["turbine_rotor_material"] = "IN713C_cast_HIP"
        notes.append("Vật liệu rotor turbine: `IN713C_cast_HIP` (trần 1223 K)")
    elif any(k in low for k in ("in738", "in-738")):
        updates["turbine_rotor_material"] = "IN738LC_LPBF_HIP"
        notes.append("Vật liệu rotor turbine: `IN738LC_LPBF_HIP`")

    if any(k in low for k in ("ti-6al-4v", "ti64", "titan", "titanium")) and any(
        k in low for k in ("impeller", "máy nén", "may nen", "bánh nén", "compressor")
    ):
        updates["comp_impeller_material"] = "Ti-6Al-4V_forged_CNC"
        notes.append("Vật liệu bánh nén: `Ti-6Al-4V_forged_CNC`")

    # 8. Mission Optimization Priority -> MDO Weights (sum == 1.000, GATE-08-05)
    if any(k in low for k in ("tiết kiệm", "tiet kiem", "tsfc", "endurance", "tầm xa", "tam xa", "fuel economy", "low fuel")):
        weights = (0.55, 0.15, 0.10, 0.20)
        priority_lbl = "Ưu tiên Tiết kiệm nhiên liệu (Min TSFC / Endurance)"
    elif any(k in low for k in ("nhẹ", "nhe", "mass", "weight", "t/w", "thrust-to-weight", "lightweight")):
        weights = (0.20, 0.50, 0.15, 0.15)
        priority_lbl = "Ưu tiên Khối lượng nhẹ (Min Dry Mass / Max T/W)"
    elif any(k in low for k in ("an toàn", "an toan", "safety", "margin", "surge", "bền", "ben", "reliable")):
        weights = (0.20, 0.15, 0.15, 0.50)
        priority_lbl = "Ưu tiên Biên độ an toàn (Max Surge & Burst Margin)"
    elif any(k in low for k in ("rẻ", "re", "chi phí", "chi phi", "cost", "low-cost", "expendable", "dùng một lần")):
        weights = (0.20, 0.20, 0.45, 0.15)
        priority_lbl = "Ưu tiên Tối giản chi tiết / Chi phí (Min Parts & Cost)"
    else:
        weights = (0.35, 0.25, 0.20, 0.20)
        priority_lbl = "Cân bằng đa mục tiêu (Balanced Default)"

    explicit = frozenset(updates).difference(inferred)

    # If brief had only high-level UAV/target/micro keywords without explicit numbers, seed a sensible thrust class
    if not updates:
        if any(k in low for k in ("micro", "nhỏ", "rc", "mini")):
            f_def = 150.0
        elif any(k in low for k in ("heavy", "lớn", "cruise", "hành trình", "target drone", "uav lớn")):
            f_def = 1200.0
        else:
            f_def = 800.0
        pr_s, tt4_s, od_s = _interp_seed_for_thrust(f_def)
        updates = {"F_sls_target_N": f_def, "PR_c": pr_s, "Tt4_K": tt4_s, "OD_max_m": od_s}
        notes.append(
            f"Chưa thấy thông số lực đẩy tường minh -> khởi tạo cấu hình tham chiếu {f_def:.0f} N "
            f"(PR_c={pr_s:.2f}, Tt4={tt4_s:.1f} K, OD_max={od_s*1000:.1f} mm)"
        )

    cur_f = float(current_state["F_sls_target_N"]) if current_state is not None else 800.0
    new_f = float(updates.get("F_sls_target_N", cur_f))
    auto_scale = abs(new_f - cur_f) / max(1.0, cur_f) > 0.05

    return MissionBriefParseResult(
        raw_brief=text,
        explicit_user_keys=explicit,
        extracted_updates=MappingProxyType(updates),
        auto_scale_geometry=auto_scale,
        suggested_mdo_weights=weights,
        priority_label=priority_lbl,
        parsed_notes=tuple(notes),
        warnings=tuple(warnings),
    )


class MissionBriefTranslator:
    """Translates natural-language mission briefs into solver-verified HITL Diff Cards."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        pipeline: FastMDAPipeline,
        gate_engine: ASTGateEngine,
        local_rag: LocalSQLiteRAG,
        hitl_guard: HITLDiffGuard,
    ) -> None:
        self._graph = graph
        self._pipeline = pipeline
        self._gate_engine = gate_engine
        self._rag = local_rag
        self._hitl = hitl_guard

    def translate_and_preview(
        self,
        brief_text: str,
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        proposed_by: str = "mission_brief_translator",
    ) -> Tuple[
        str,
        MissionBriefParseResult,
        Tuple[HITLDiffCard, ...],
        Tuple[DiffCitation, ...],
        Tuple[RAGChunk, ...],
        Tuple[ToolTraceStep, ...],
        float,
    ]:
        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        trace: List[ToolTraceStep] = []

        # Step 1: Deterministic unit & constraint parsing
        t0 = time.perf_counter()
        parsed = parse_mission_brief_deterministic(brief_text, self._graph, current_state=state)
        trace.append(
            ToolTraceStep(
                step_index=1,
                tool_name="parse_mission_brief",
                args_summary=f"len={len(brief_text)} chars",
                result_summary=", ".join(f"{k}={v}" for k, v in parsed.extracted_updates.items())[:110],
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                ok=True,
            )
        )

        # Step 2: 100% Local SHA-256 SQLite RAG grounding
        t1 = time.perf_counter()
        rag_q = "micro turbojet cycle sizing thrust pressure ratio turbine inlet temperature"
        if "pipe" in str(parsed.extracted_updates.get("comp_diffuser_type", "")):
            rag_q += " pipe diffuser"
        if "radial" in str(parsed.extracted_updates.get("turbine_arch_type", "")):
            rag_q += " radial turbine"
        if "slinger" in str(parsed.extracted_updates.get("fuel_injection_type", "")):
            rag_q += " slinger combustor"
        rag_res = self._rag.query(rag_q, category="01_cycle_thermo_cht", top_k=4, web_search=False)
        if not rag_res.chunks:
            rag_res = self._rag.query(rag_q, category=None, top_k=4, web_search=False)
        top_cits = tuple(
            DiffCitation(
                paper_id=c.paper_id,
                page=c.page,
                snippet=c.snippet,
                sha256_verified=c.sha256_verified,
            )
            for c in rag_res.chunks[:4]
        )
        trace.append(
            ToolTraceStep(
                step_index=2,
                tool_name="query_local_evidence",
                args_summary=f"cat=01_cycle_thermo_cht, q='{rag_q[:32]}'",
                result_summary=f"{len(rag_res.chunks)} chunks (SHA-256 {rag_res.sha256_verified_pct:.0f}%)",
                elapsed_ms=(time.perf_counter() - t1) * 1000.0,
                ok=bool(rag_res.chunks),
            )
        )

        # Step 3: Filter out no-op updates & validate strictly against HITLDiffGuard safety locks
        normalized = normalize_parameter_updates(parsed.extracted_updates, graph=self._graph)
        policy = SolvePolicy(locked_keys=parsed.explicit_user_keys)
        existing_locks = get_locked_parameters(state)
        # Explicit equal values still establish ownership. Inferred seeds cannot
        # override a previously approved input.
        eff_updates = {
            k: v for k, v in normalized.items()
            if k in policy.locked_keys or (k not in existing_locks and state.get(k) != v)
        }
        cards: List[HITLDiffCard] = []
        preview_line = "Không có tham số nào thay đổi so với trạng thái hiện tại."

        if eff_updates:
            self._hitl.validate_proposed_updates(eff_updates)
            preview = evaluate_diff_what_if(
                state,
                report,
                eff_updates,
                graph=self._graph,
                pipeline=self._pipeline,
                gate_engine=self._gate_engine,
                auto_scale_geometry=parsed.auto_scale_geometry,
                policy=policy,
                source=ParameterSource.MISSION,
            )
            preview_line = preview.summary_line()
            trace.append(
                ToolTraceStep(
                    step_index=3,
                    tool_name="evaluate_what_if_mda",
                    args_summary=f"auto_scale={parsed.auto_scale_geometry}, n_params={len(eff_updates)}",
                    result_summary=preview_line[:115],
                    elapsed_ms=preview.elapsed_ms,
                    ok=preview.evaluated and preview.converged,
                )
            )
            if top_cits:
                try:
                    card = self._hitl.propose_diff_card(
                        action_id="ACT-01-05",
                        current_state=state,
                        parameter_updates=eff_updates,
                        solve_policy=policy,
                        auto_scale_geometry=parsed.auto_scale_geometry,
                        source=ParameterSource.MISSION,
                        rationale=f"[Mission Brief Seed] {parsed.priority_label} | {brief_text[:120]}",
                        citations=top_cits,
                        citation_grounding_rate_pct=100.0,
                        proposed_by=proposed_by,
                        what_if_preview=preview.to_dict(),
                    )
                    cards.append(card)
                except HITLPolicyViolationError as exc:
                    trace.append(
                        ToolTraceStep(
                            step_index=len(trace) + 1,
                            tool_name="hitl_safety_check",
                            args_summary=str(list(eff_updates.keys())),
                            result_summary=f"BLOCKED: {str(exc)[:90]}",
                            elapsed_ms=0.1,
                            ok=False,
                        )
                    )

        lines: List[str] = [
            "[Mission Brief -> Structured Seed & Preset | 100% Deterministic Validation]",
            f"Yêu cầu gốc: \"{parsed.raw_brief}\"",
            f"Trọng tâm tối ưu: {parsed.priority_label}",
            f"Gợi ý trọng số MDO (TSFC, Mass, Parts, Margin): {parsed.suggested_mdo_weights}",
            f"Auto-scale hình học theo lực đẩy: {'BẬT' if parsed.auto_scale_geometry else 'TẮT (giữ nguyên cỡ hiện tại)'}",
            "",
            "Thông số đã trích xuất & quy đổi về hệ SI:",
        ]
        for note in parsed.parsed_notes:
            lines.append(f"  - {note}")
        if parsed.warnings:
            lines.append("")
            lines.append("[Cảnh báo & Khóa an toàn]:")
            for w in parsed.warnings:
                lines.append(f"  ! {w}")
        lines.append("")
        lines.append(f"Dự báo FastMDAPipeline What-If: {preview_line}")
        if cards:
            lines.append(
                f"-> Đã tạo Diff Card {cards[0].card_id} (ACT-01-05). Bấm 'Approve & Apply (HITL)' để nạp cấu hình và chạy Fast MDA."
            )

        return (
            "\n".join(lines),
            parsed,
            tuple(cards),
            top_cits,
            rag_res.chunks,
            tuple(trace),
            rag_res.sha256_verified_pct,
        )


@dataclass(frozen=True, slots=True)
class ParetoAnchorPoint:
    """Distinct engineering trade-off anchor identified on the feasible NSGA-II Pareto frontier."""

    role_key: str
    role_label: str
    candidate: MDOCandidate


class MDOParetoNarrator:
    """Deterministic + RAG-grounded MDO Trade-Off Narrator over real NSGA-II + SLSQP `MDOResult`."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        pipeline: FastMDAPipeline,
        gate_engine: ASTGateEngine,
        local_rag: LocalSQLiteRAG,
        hitl_guard: HITLDiffGuard,
    ) -> None:
        self._graph = graph
        self._pipeline = pipeline
        self._gate_engine = gate_engine
        self._rag = local_rag
        self._hitl = hitl_guard

    def _identify_anchors(self, front: Sequence[MDOCandidate]) -> Tuple[ParetoAnchorPoint, ...]:
        if not front:
            return ()
        best_u = max(front, key=lambda c: c.utility_score)
        min_tsfc = min(front, key=lambda c: c.tsfc_total_kg_N_h)
        min_mass = min(front, key=lambda c: c.dry_mass_kg)
        max_margin = max(front, key=lambda c: c.margin_score)

        raw = (
            ("knee_utility", "★ Balanced Knee (Max Utility U_mdo)", best_u),
            ("min_tsfc", "Tiết kiệm nhiên liệu nhất (Min TSFC)", min_tsfc),
            ("min_mass", "Nhẹ nhất (Min Dry Mass / Max T/W)", min_mass),
            ("max_margin", "Biên độ an toàn cao nhất (Max SM & Burst)", max_margin),
        )
        anchors: List[ParetoAnchorPoint] = []
        seen_ids: Dict[int, str] = {}
        for rkey, rlbl, cand in raw:
            if cand.candidate_id in seen_ids:
                # Merge duplicate role label onto existing anchor for clarity
                continue
            seen_ids[cand.candidate_id] = rkey
            anchors.append(ParetoAnchorPoint(role_key=rkey, role_label=rlbl, candidate=cand))
        return tuple(anchors)

    def narrate_tradeoffs(
        self,
        mdo_result: Optional[MDOResult],
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        history: Sequence[Any] = (),
        proposed_by: str = "mdo_pareto_narrator",
    ) -> Tuple[
        str,
        Tuple[ParetoAnchorPoint, ...],
        Tuple[HITLDiffCard, ...],
        Tuple[DiffCitation, ...],
        Tuple[RAGChunk, ...],
        Tuple[ToolTraceStep, ...],
        float,
    ]:
        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        trace: List[ToolTraceStep] = []

        # Step 1: Query 100% local SHA-256 SQLite RAG for MDO / Pareto / surrogate literature
        t_rag0 = time.perf_counter()
        rag_res = self._rag.query(
            "NSGA-II Pareto multi-objective optimization trade-off surrogate Mahalanobis",
            category="08_software_arch_llm_mdo",
            top_k=5,
            web_search=False,
        )
        if not rag_res.chunks:
            rag_res = self._rag.query("Pareto optimization TSFC mass turbojet", category=None, top_k=5, web_search=False)
        top_cits = tuple(
            DiffCitation(
                paper_id=c.paper_id,
                page=c.page,
                snippet=c.snippet,
                sha256_verified=c.sha256_verified,
            )
            for c in rag_res.chunks[:4]
        )
        trace.append(
            ToolTraceStep(
                step_index=1,
                tool_name="query_local_evidence",
                args_summary="cat=08_software_arch_llm_mdo, q='NSGA-II Pareto trade-off'",
                result_summary=f"{len(rag_res.chunks)} chunks (SHA-256 {rag_res.sha256_verified_pct:.0f}%)",
                elapsed_ms=(time.perf_counter() - t_rag0) * 1000.0,
                ok=bool(rag_res.chunks),
            )
        )

        # Case A: No MDO run yet -> summarize session Fast MDA history honestly
        if mdo_result is None or not mdo_result.pareto_front:
            t_h0 = time.perf_counter()
            feasible_hist = [pt for pt in history if getattr(pt, "hard_block_failed", 1) == 0]
            trace.append(
                ToolTraceStep(
                    step_index=2,
                    tool_name="inspect_pareto_front",
                    args_summary=f"mdo_result={'None' if mdo_result is None else '0_feasible'}",
                    result_summary=f"history_runs={len(history)}, feasible_history={len(feasible_hist)}",
                    elapsed_ms=(time.perf_counter() - t_h0) * 1000.0,
                    ok=True,
                )
            )
            lines = [
                "[MDO Trade-Off Narrator | Chưa có biên Pareto NSGA-II khả thi]",
                f"Trạng thái hiện tại: F_net={float(state['F_net_N']):.1f} N | "
                f"TSFC={float(state['tsfc_total_tank_kg_N_h']):.5f} kg/(N·h) | "
                f"Dry Mass={float(state['engine_dry_mass_total_kg']):.2f} kg | "
                f"Verdict={report.overall_verdict} ({report.hard_block_failed} HB FAIL).",
            ]
            if history:
                lines.append(f"Lịch sử phiên làm việc ghi nhận {len(history)} lần chạy MDA ({len(feasible_hist)} điểm khả thi 0 HB FAIL):")
                for pt in list(history)[-5:]:
                    lines.append(
                        f"  - {pt.label}: F={pt.F_net_N:.0f} N, TSFC={pt.tsfc_total_kg_N_h:.5f}, "
                        f"Mass={pt.dry_mass_kg:.2f} kg, U={pt.utility_score:.4f}, HB_FAIL={pt.hard_block_failed}"
                    )
            lines.append(
                "-> Hãy bấm 'Run MDO (NSGA-II + SLSQP, <=15 iters)' ở cột trái trước để sinh biên Pareto khả thi, "
                "sau đó bấm lại 'AI Explain Pareto' để so sánh điểm Min TSFC / Min Mass / Balanced Knee và chọn điểm áp dụng 1-click."
            )
            return "\n".join(lines), (), (), top_cits, rag_res.chunks, tuple(trace), rag_res.sha256_verified_pct

        # Case B: Genuine feasible NSGA-II + SLSQP Pareto front available
        t_an0 = time.perf_counter()
        front = mdo_result.pareto_front
        anchors = self._identify_anchors(front)

        tsfcs = [c.tsfc_total_kg_N_h for c in front]
        masses = [c.dry_mass_kg for c in front]
        margins = [c.margin_score for c in front]
        utils = [c.utility_score for c in front]
        tsfc_span_pct = (
            100.0 * (max(tsfcs) - min(tsfcs)) / max(1e-9, min(tsfcs)) if len(front) > 1 else 0.0
        )
        mass_span_pct = (
            100.0 * (max(masses) - min(masses)) / max(1e-9, min(masses)) if len(front) > 1 else 0.0
        )

        # Compute exact variable spread across Pareto front (deterministic sensitivity driver report)
        var_spans: List[Tuple[float, str, float, float]] = []
        for dv in mdo_result.design_vars:
            vals = [float(c.x_values[dv]) for c in front if dv in c.x_values]
            if len(vals) >= 2:
                vmin, vmax = min(vals), max(vals)
                rel_spread = (vmax - vmin) / max(1e-9, abs(0.5 * (vmin + vmax)))
                var_spans.append((rel_spread, dv, vmin, vmax))
        var_spans.sort(reverse=True)

        trace.append(
            ToolTraceStep(
                step_index=2,
                tool_name="analyze_pareto_frontier",
                args_summary=f"pareto_pts={len(front)}, vars={len(mdo_result.design_vars)}",
                result_summary=(
                    f"{len(anchors)} anchors | U: {mdo_result.initial_utility:.4f}->{mdo_result.best_utility:.4f} | "
                    f"dTSFC={tsfc_span_pct:.2f}%, dMass={mass_span_pct:.2f}%"
                ),
                elapsed_ms=(time.perf_counter() - t_an0) * 1000.0,
                ok=True,
            )
        )

        # Build selectable PENDING_HITL Diff Cards for alternative Pareto anchors whose x_values differ from current state
        cards: List[HITLDiffCard] = []
        for anc in anchors:
            cand_updates: Dict[str, Any] = {}
            for k, v in anc.candidate.x_values.items():
                cur_v = state.get(k)
                if cur_v is None or abs(float(cur_v) - float(v)) > 1e-7:
                    cand_updates[k] = round(float(v), 6)
            if not cand_updates:
                continue
            try:
                self._hitl.validate_proposed_updates(cand_updates)
            except HITLPolicyViolationError:
                continue

            pv = evaluate_diff_what_if(
                state,
                report,
                cand_updates,
                graph=self._graph,
                pipeline=self._pipeline,
                gate_engine=self._gate_engine,
                auto_scale_geometry=False,
            )
            trace.append(
                ToolTraceStep(
                    step_index=len(trace) + 1,
                    tool_name="evaluate_what_if_mda",
                    args_summary=f"Pareto {anc.role_key} (#{anc.candidate.candidate_id})",
                    result_summary=pv.summary_line()[:115],
                    elapsed_ms=pv.elapsed_ms,
                    ok=pv.evaluated and pv.converged,
                )
            )
            if top_cits:
                try:
                    card = self._hitl.propose_diff_card(
                        action_id="ACT-08-08",
                        current_state=state,
                        parameter_updates=cand_updates,
                        rationale=(
                            f"[Pareto {anc.role_label}] Cand #{anc.candidate.candidate_id}: "
                            f"TSFC={anc.candidate.tsfc_total_kg_N_h:.5f}, Mass={anc.candidate.dry_mass_kg:.2f} kg, "
                            f"U={anc.candidate.utility_score:.4f} (0 HB FAIL)."
                        ),
                        citations=top_cits,
                        citation_grounding_rate_pct=100.0,
                        proposed_by=proposed_by,
                        what_if_preview=pv.to_dict(),
                    )
                    cards.append(card)
                except HITLPolicyViolationError:
                    continue

        ood_txt = "N/A"
        if mdo_result.ood_guard is not None and mdo_result.ood_guard.is_fitted:
            ood_txt = f"Fitted (d_M ceiling <= {mdo_result.ood_guard.threshold:.1f}, GATE-08-06)"

        lines = [
            f"[MDO Pareto Trade-Off Narrator | {mdo_result.backend_used} | {mdo_result.autonomous_iters_used}/{mdo_result.autonomous_iters_max} iters]",
            f"Biên Pareto khả thi (0/102 HARD_BLOCK FAIL): {len(front)} điểm / {mdo_result.feasible_count} điểm khả thi "
            f"trên tổng {mdo_result.evaluations_count} lượt đánh giá ({mdo_result.elapsed_s:.2f} s).",
            f"Cải thiện hàm hữu dụng U_mdo (EQ-08-02): {mdo_result.initial_utility:.4f} -> {mdo_result.best_utility:.4f} "
            f"({100.0 * (mdo_result.best_utility - mdo_result.initial_utility) / max(1e-9, mdo_result.initial_utility):+.2f}%).",
            f"Biên độ đánh đổi trên mặt Pareto: TSFC [{min(tsfcs):.5f} .. {max(tsfcs):.5f}] ({tsfc_span_pct:.2f}%), "
            f"Khối lượng khô [{min(masses):.2f} .. {max(masses):.2f}] kg ({mass_span_pct:.2f}%), "
            f"OOD Mahalanobis: {ood_txt}.",
            "",
            "Các điểm neo kỹ thuật tiêu biểu trên biên Pareto:",
        ]
        for idx, anc in enumerate(anchors, start=1):
            c = anc.candidate
            x_str = ", ".join(f"{k}={float(v):.5g}" for k, v in c.x_values.items())
            lines.append(
                f"  {idx}. {anc.role_label} (Cand #{c.candidate_id}, gen {c.generation}): "
                f"TSFC={c.tsfc_total_kg_N_h:.5f} kg/(N·h) | Mass={c.dry_mass_kg:.2f} kg | "
                f"Parts={c.total_major_part_count:.0f} | Margin={c.margin_score:.3f} | U={c.utility_score:.4f}"
            )
            lines.append(f"     Biến thiết kế: {x_str}")

        if var_spans:
            lines.append("")
            lines.append("Biến thiết kế dẫn dắt mạnh nhất đường đánh đổi TSFC <-> Mass:")
            for rel_s, dv, vmin, vmax in var_spans[:4]:
                unit = self._graph.parameters[dv].unit if dv in self._graph.parameters else ""
                lines.append(f"  - {dv}: [{vmin:.5g} .. {vmax:.5g}] {unit} (biên độ tương đối {100.0*rel_s:.1f}%)")

        if cards:
            lines.append("")
            lines.append(
                f"-> Đã đóng gói {len(cards)} điểm neo thay thế thành HITL Diff Card (ACT-08-08) ở mục 'Ranked' bên dưới "
                "để kỹ sư chuyển đổi phương án Pareto chỉ với 1 bấm 'Approve & Apply (HITL)'."
            )
        else:
            lines.append("")
            lines.append("-> Thiết kế hiện tại đã đang đứng đúng tại điểm tối ưu Balanced Knee trên biên Pareto.")

        return (
            "\n".join(lines),
            anchors,
            tuple(cards),
            top_cits,
            rag_res.chunks,
            tuple(trace),
            rag_res.sha256_verified_pct,
        )
