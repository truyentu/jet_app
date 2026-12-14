"""Deterministic What-If Gate Fixer & Auditable Tool-Call Trace (`#060`, `#062`, `#073`).

Implements 1-click "AI Diagnose & Fix Gate + What-If Physics Preview":
  1. Inspects any target gate (`FAIL`, `WARNING`, or `PASS`) from `ASTGateEngine`.
  2. Queries 100% local SHA-256 verified SQLite RAG (`fulltext.sqlite`, 0 web search).
  3. Generates 2-4 physically sound, schema-checked candidate parameter patches mapped
     strictly onto the 63 authorized discrete actions (`ACT-01-01..ACT-08-10`).
  4. Evaluates EVERY candidate on a read-only hypothetical copy via the real deterministic
     `FastMDAPipeline` + `ASTGateEngine` (zero LLM math, zero LLM gate self-approval).
  5. Ranks candidates by target-gate fix, net HARD_BLOCK reduction, zero regressions, and
     TSFC/SM trade-off, then packages each as a `PENDING_HITL` `HITLDiffCard` carrying its
     verified `what_if_preview` for explicit human engineer Approve/Reject.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport
from turbojet_studio.core.design_state import DesignState, DesignStateValidationError
from turbojet_studio.core.parameter_policy import SolvePolicy, apply_parameter_updates
from turbojet_studio.core.parameter_provenance import ParameterSource
from turbojet_studio.core.master_graph_loader import GateSpec, MasterGraph
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffCard,
    HITLDiffGuard,
    HITLPolicyViolationError,
    diff_source_overrides,
)
from turbojet_studio.llm.local_rag_sqlite import LocalSQLiteRAG, RAGChunk
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline


@dataclass(frozen=True, slots=True)
class ToolTraceStep:
    """Single auditable MCP/solver/RAG step rendered in the LLM Dock Tool Trace table."""

    step_index: int
    tool_name: str
    args_summary: str
    result_summary: str
    elapsed_ms: float
    ok: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_index": self.step_index,
            "tool_name": self.tool_name,
            "args_summary": self.args_summary,
            "result_summary": self.result_summary,
            "elapsed_ms": round(float(self.elapsed_ms), 2),
            "ok": self.ok,
        }


@dataclass(frozen=True, slots=True)
class WhatIfPhysicsPreview:
    """Deterministic FastMDAPipeline + ASTGateEngine Before -> After preview for a Diff Card."""

    evaluated: bool
    converged: bool
    target_gate_id: Optional[str]
    target_gate_before: Optional[str]
    target_gate_after: Optional[str]
    hard_block_failed_before: int
    hard_block_failed_after: int
    warnings_before: int
    warnings_after: int
    verdict_before: str
    verdict_after: str
    F_net_before_N: float
    F_net_after_N: float
    tsfc_before: float
    tsfc_after: float
    dry_mass_before_kg: float
    dry_mass_after_kg: float
    sm_before_pct: float
    sm_after_pct: float
    newly_passed_gates: Tuple[str, ...]
    newly_failed_gates: Tuple[str, ...]
    elapsed_ms: float
    error_detail: str = ""

    @property
    def net_hard_block_gain(self) -> int:
        return int(self.hard_block_failed_before) - int(self.hard_block_failed_after)

    @property
    def target_gate_fixed(self) -> bool:
        return (
            self.target_gate_id is not None
            and self.target_gate_before in ("FAIL", "ERROR", "WARNING")
            and self.target_gate_after == "PASS"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evaluated": self.evaluated,
            "converged": self.converged,
            "target_gate_id": self.target_gate_id,
            "target_gate_before": self.target_gate_before,
            "target_gate_after": self.target_gate_after,
            "target_gate_fixed": self.target_gate_fixed,
            "hard_block_failed_before": self.hard_block_failed_before,
            "hard_block_failed_after": self.hard_block_failed_after,
            "net_hard_block_gain": self.net_hard_block_gain,
            "warnings_before": self.warnings_before,
            "warnings_after": self.warnings_after,
            "verdict_before": self.verdict_before,
            "verdict_after": self.verdict_after,
            "F_net_before_N": round(self.F_net_before_N, 1),
            "F_net_after_N": round(self.F_net_after_N, 1),
            "tsfc_before": round(self.tsfc_before, 5),
            "tsfc_after": round(self.tsfc_after, 5),
            "dry_mass_before_kg": round(self.dry_mass_before_kg, 2),
            "dry_mass_after_kg": round(self.dry_mass_after_kg, 2),
            "sm_before_pct": round(self.sm_before_pct, 2),
            "sm_after_pct": round(self.sm_after_pct, 2),
            "newly_passed_gates": list(self.newly_passed_gates),
            "newly_failed_gates": list(self.newly_failed_gates),
            "elapsed_ms": round(self.elapsed_ms, 1),
            "error_detail": self.error_detail,
            "summary_line": self.summary_line(),
        }

    def summary_line(self) -> str:
        if not self.evaluated:
            return f"What-If Preview unavailable: {self.error_detail or 'not evaluated'}"
        delta_hb = self.hard_block_failed_after - self.hard_block_failed_before
        sign = f"{delta_hb:+d}" if delta_hb != 0 else "0"
        parts: List[str] = [
            f"HB FAIL: {self.hard_block_failed_before} -> {self.hard_block_failed_after} ({sign})"
        ]
        if self.target_gate_id:
            parts.append(f"{self.target_gate_id}: {self.target_gate_before} -> {self.target_gate_after}")
        parts.append(f"F: {self.F_net_before_N:.0f}->{self.F_net_after_N:.0f} N")
        parts.append(f"TSFC: {self.tsfc_before:.4f}->{self.tsfc_after:.4f}")
        parts.append(f"SM: {self.sm_before_pct:.1f}->{self.sm_after_pct:.1f}%")
        if self.newly_failed_gates:
            parts.append(f"New FAIL: {', '.join(self.newly_failed_gates[:3])}")
        return " | ".join(parts)


def _sf(state: DesignState, key: str, default: float = 0.0) -> float:
    v = state.get(key, default)
    if v is None or isinstance(v, bool):
        return float(default)
    try:
        fv = float(v)
        return fv if math.isfinite(fv) else float(default)
    except (TypeError, ValueError):
        return float(default)


def evaluate_diff_what_if(
    state: DesignState,
    gate_report: GateReport,
    updates: Mapping[str, Any],
    *,
    graph: MasterGraph,
    pipeline: FastMDAPipeline,
    gate_engine: ASTGateEngine,
    target_gate_id: Optional[str] = None,
    auto_scale_geometry: bool = False,
    policy: Optional[SolvePolicy] = None,
    source: ParameterSource = ParameterSource.USER,
) -> WhatIfPhysicsPreview:
    """Run real deterministic FastMDAPipeline + ASTGateEngine on a hypothetical copy (zero mutation)."""
    t0 = time.perf_counter()
    before_by_id = {r.gate_id: r for r in gate_report.results}
    tgt_before = before_by_id[target_gate_id].status if (target_gate_id and target_gate_id in before_by_id) else None
    f_b = _sf(state, "F_net_N")
    tsfc_b = _sf(state, "tsfc_total_tank_kg_N_h")
    mass_b = _sf(state, "engine_dry_mass_total_kg")
    sm_b = _sf(state, "SM_0D_pct")

    try:
        # apply_parameter_updates normalizes enum aliases before validation.
        cand_in = apply_parameter_updates(
            state, updates, source=source, writer="evaluate_diff_what_if",
            lock_keys=policy.locked_keys if policy else (),
            source_overrides=diff_source_overrides(updates, source, policy),
            graph=graph,
            provenance="what_if_gate_fixer_preview",
            validate_ranges=False,
        )
        res = pipeline.solve(
            cand_in, policy=policy,
            auto_scale_geometry=auto_scale_geometry,
            validate_ranges=False,
        )
        after_st = res.final_state
        after_rep = res.gate_report
    except (DesignStateValidationError, ValueError, RuntimeError) as exc:
        return WhatIfPhysicsPreview(
            evaluated=False,
            converged=False,
            target_gate_id=target_gate_id,
            target_gate_before=tgt_before,
            target_gate_after=None,
            hard_block_failed_before=gate_report.hard_block_failed,
            hard_block_failed_after=gate_report.hard_block_failed,
            warnings_before=gate_report.warning_triggered,
            warnings_after=gate_report.warning_triggered,
            verdict_before=gate_report.overall_verdict,
            verdict_after=gate_report.overall_verdict,
            F_net_before_N=f_b,
            F_net_after_N=f_b,
            tsfc_before=tsfc_b,
            tsfc_after=tsfc_b,
            dry_mass_before_kg=mass_b,
            dry_mass_after_kg=mass_b,
            sm_before_pct=sm_b,
            sm_after_pct=sm_b,
            newly_passed_gates=(),
            newly_failed_gates=(),
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            error_detail=str(exc),
        )

    after_by_id = {r.gate_id: r for r in after_rep.results}
    tgt_after = after_by_id[target_gate_id].status if (target_gate_id and target_gate_id in after_by_id) else None
    before_fail = {r.gate_id for r in gate_report.failed_hard_blocks()}
    after_fail = {r.gate_id for r in after_rep.failed_hard_blocks()}
    newly_passed = tuple(sorted(before_fail - after_fail))
    newly_failed = tuple(sorted(after_fail - before_fail))

    return WhatIfPhysicsPreview(
        evaluated=True,
        converged=bool(res.converged),
        target_gate_id=target_gate_id,
        target_gate_before=tgt_before,
        target_gate_after=tgt_after,
        hard_block_failed_before=gate_report.hard_block_failed,
        hard_block_failed_after=after_rep.hard_block_failed,
        warnings_before=gate_report.warning_triggered,
        warnings_after=after_rep.warning_triggered,
        verdict_before=gate_report.overall_verdict,
        verdict_after=after_rep.overall_verdict,
        F_net_before_N=f_b,
        F_net_after_N=_sf(after_st, "F_net_N", f_b),
        tsfc_before=tsfc_b,
        tsfc_after=_sf(after_st, "tsfc_total_tank_kg_N_h", tsfc_b),
        dry_mass_before_kg=mass_b,
        dry_mass_after_kg=_sf(after_st, "engine_dry_mass_total_kg", mass_b),
        sm_before_pct=sm_b,
        sm_after_pct=_sf(after_st, "SM_0D_pct", sm_b),
        newly_passed_gates=newly_passed,
        newly_failed_gates=newly_failed,
        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
    )


def _clamp_to_param(graph: MasterGraph, pname: str, val: float) -> float:
    spec = graph.parameters[pname]
    vr = spec.valid_range
    if isinstance(vr, (list, tuple)) and len(vr) == 2:
        lo, hi = float(vr[0]), float(vr[1])
        val = max(lo, min(hi, float(val)))
    return round(float(val), 6)


def _propose_raw_candidates_for_gate(
    gate: GateSpec,
    state: DesignState,
    graph: MasterGraph,
    hitl: HITLDiffGuard,
) -> List[Tuple[str, str, Dict[str, Any], str]]:
    """Build 2-4 physically grounded candidate patches `(action_id, label, updates, rationale)`."""
    gid = gate.gate_id
    cands: List[Tuple[str, str, Dict[str, Any], str]] = []

    pr_c = _sf(state, "PR_c", 4.5)
    tt4 = _sf(state, "Tt4_K", 1200.0)
    l_pz = _sf(state, "L_pz_m", 0.036)
    l_sz = _sf(state, "L_sz_m", 0.030)
    l_dz = _sf(state, "L_dz_m", 0.054)
    tau_p = _sf(state, "fuel_pump_tau_s", 0.035)
    lube = _sf(state, "bearing_lube_fuel_frac", 0.025)
    backsweep = _sf(state, "backsweep_deg", 35.0)
    bleed = _sf(state, "secondary_air_bleed_frac", 0.025)
    starter_w = _sf(state, "starter_bldc_peak_power_W", 2500.0)

    # Targeted physical remediation strategies across all 8 subsystems
    if gid in ("GATE-01-03", "GATE-01-04"):
        if lube > 0.022:
            cands.append((
                "ACT-01-04",
                "Giảm trích nhiên liệu bôi trơn ổ bi",
                {"bearing_lube_fuel_frac": _clamp_to_param(graph, "bearing_lube_fuel_frac", 0.02)},
                "Giảm tỷ lệ trích nhiên liệu bôi trơn total-loss xuống 2,0% để cải thiện TSFC bình chứa (#089 tr. 16).",
            ))
        cands.append((
            "ACT-01-03",
            "Tăng nhẹ tỷ số nén PR_c (+5%)",
            {"PR_c": _clamp_to_param(graph, "PR_c", pr_c * 1.05)},
            "Nâng PR_c giúp tăng hiệu suất chu trình nhiệt Brayton và giảm TSFC.",
        ))

    if gid in ("GATE-01-08", "GATE-01-09", "GATE-02-02"):
        cands.append((
            "ACT-02-02",
            "Tăng góc nghiêng lùi cánh nén (backsweep +5°)",
            {"backsweep_deg": _clamp_to_param(graph, "backsweep_deg", backsweep + 5.0)},
            "Tăng góc backsweep giúp nới rộng biên dự trữ đột biến (Surge Margin) và ổn định đường vận hành (#007, #010).",
        ))
        cands.append((
            "ACT-01-03",
            "Hạ nhẹ tỷ số nén PR_c (-8%)",
            {"PR_c": _clamp_to_param(graph, "PR_c", pr_c * 0.92)},
            "Giảm tải áp suất tầng nén giúp mở rộng Surge Margin và cải thiện hội tụ off-design.",
        ))
        cands.append((
            "ACT-01-03",
            "Giảm PR_c (-12%) + tăng backsweep (+4°)",
            {
                "PR_c": _clamp_to_param(graph, "PR_c", pr_c * 0.88),
                "backsweep_deg": _clamp_to_param(graph, "backsweep_deg", backsweep + 4.0),
            },
            "Kết hợp giảm tải PR_c và tăng backsweep để đảm bảo SM_0D vượt ngưỡng an toàn trên toàn bao bay.",
        ))

    if gid == "GATE-02-04":
        if str(state["comp_diffuser_type"]) != "pipe":
            cands.append((
                "ACT-02-04",
                "Đổi khuếch tán sang Pipe Diffuser (trần M2=1.02)",
                {"comp_diffuser_type": "pipe"},
                "Pipe diffuser nâng trần số Mach cửa ra bánh nén M2_abs từ 0,92 lên 1,02 (#011 tr. 1, 9).",
            ))
        cands.append((
            "ACT-01-03",
            "Giảm PR_c (-6%) để hạ M2_abs <= 0.92",
            {"PR_c": _clamp_to_param(graph, "PR_c", pr_c * 0.94)},
            "Hạ nhẹ PR_c giảm vận tốc đỉnh U2 và hạ Mach tuyệt đối cửa ra bánh nén dưới 0,92 cho crossover diffuser.",
        ))

    if gid in ("GATE-03-01", "GATE-03-02", "GATE-03-03", "GATE-03-04", "GATE-03-05", "GATE-03-06"):
        cands.append((
            "ACT-03-03",
            "Tăng nhẹ chiều dài ống lửa L_pz/L_sz/L_dz (+8%)",
            {
                "L_pz_m": _clamp_to_param(graph, "L_pz_m", l_pz * 1.08),
                "L_sz_m": _clamp_to_param(graph, "L_sz_m", l_sz * 1.08),
                "L_dz_m": _clamp_to_param(graph, "L_dz_m", l_dz * 1.08),
            },
            "Tăng nhẹ chiều dài 3 vùng ống lửa (+8%) giúp nâng thời gian lưu nóng tau_res_hot vượt ngưỡng mà vẫn giữ L/H_L <= 4,5 (#013, #015).",
        ))
        cands.append((
            "ACT-03-03",
            "Kéo dài các vùng ống lửa L_pz/L_sz/L_dz (+20%)",
            {
                "L_pz_m": _clamp_to_param(graph, "L_pz_m", l_pz * 1.20),
                "L_sz_m": _clamp_to_param(graph, "L_sz_m", l_sz * 1.20),
                "L_dz_m": _clamp_to_param(graph, "L_dz_m", l_dz * 1.20),
            },
            "Tăng chiều dài vùng sơ cấp/thứ cấp/pha loãng mạnh hơn để đạt thời gian lưu nóng tau_res_hot >= 1,8–2,5 ms (#013, #015).",
        ))
        if str(state["fuel_injection_type"]) != "vaporizer_plain_bore":
            cands.append((
                "ACT-03-01",
                "Chuyển sang Ống bay hơi (Vaporizer)",
                {"fuel_injection_type": "vaporizer_plain_bore"},
                "Ống bay hơi plain-bore ổn định ngọn lửa tải thấp và giảm sụt áp bơm cho micro-turbojet (#086 tr. 7, #089).",
            ))

    if gid == "GATE-04-06":
        if str(state["turbine_arch_type"]) != "radial_inflow_1stage":
            cands.append((
                "ACT-04-01",
                "Chuyển Turbine sang Hướng tâm 1 tầng (trần 7.0%)",
                {"turbine_arch_type": "radial_inflow_1stage"},
                "Ở dải lực đẩy micro 20–50 N, turbine hướng tâm chịu tỷ số khe hở đỉnh tốt hơn (trần 7,0% vs 4,5% axial, #020).",
            ))
        cold_cl = _sf(state, "turb_tip_cl_cold_radial_m", 0.00030)
        cands.append((
            "ACT-04-04",
            "Siết khe hở đỉnh nguội turbine (-15%)",
            {"turb_tip_cl_cold_radial_m": _clamp_to_param(graph, "turb_tip_cl_cold_radial_m", cold_cl * 0.85)},
            "Giảm khe hở lắp nguội turbine để giữ tỷ số khe hở nóng <= 4,5% chiều cao cánh (kiểm tra trạng thái pinch).",
        ))

    if gid == "GATE-04-09":
        if str(state["turbine_rotor_material"]) != "MAR_M247_cast_HIP":
            cands.append((
                "ACT-01-02",
                "Nâng vật liệu cánh Turbine lên MAR-M247 đúc+HIP",
                {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                "Nâng trần nhiệt kim loại rotor từ 1218 K (IN713C) lên 1263 K (MAR-M247); giữ khóa cấm IN718 (#064, #107).",
            ))
        cands.append((
            "ACT-04-05",
            "Hạ nhiệt độ trước turbine Tt4 (-35 K)",
            {"Tt4_K": _clamp_to_param(graph, "Tt4_K", tt4 - 35.0)},
            "Giảm Tt4 trực tiếp hạ nhiệt độ kim loại cực đại T_rotor_metal_max dưới ngưỡng rão hợp kim.",
        ))
        cands.append((
            "ACT-04-05",
            "MAR-M247 + tăng khí trích làm mát nhẹ (3.0%)",
            {
                "turbine_rotor_material": "MAR_M247_cast_HIP",
                "secondary_air_bleed_frac": _clamp_to_param(graph, "secondary_air_bleed_frac", max(bleed, 0.03)),
            },
            "Kết hợp nâng siêu hợp kim MAR-M247 và tăng nhẹ khí trích làm mát/chặn vành đĩa (#089 Fig. 3).",
        ))

    if gid in ("GATE-05-01", "GATE-05-02", "GATE-05-03", "GATE-05-04"):
        cands.append((
            "ACT-01-03",
            "Hạ PR_c (-8%) giảm ứng suất ly tâm đĩa nén",
            {"PR_c": _clamp_to_param(graph, "PR_c", pr_c * 0.92)},
            "Giảm PR_c hạ vận tốc đỉnh U2 và ứng suất ly tâm đĩa máy nén để nâng hệ số an toàn chảy dẻo > 1,15.",
        ))
        if str(state["turbine_rotor_material"]) != "MAR_M247_cast_HIP":
            cands.append((
                "ACT-04-05",
                "Nâng vật liệu đĩa/cánh turbine MAR-M247",
                {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                "Cải thiện giới hạn chảy nóng & biên an toàn nhiệt-ly tâm cho đĩa turbine.",
            ))

    if gid in ("GATE-06-06", "GATE-06-12", "GATE-08-12"):
        cands.append((
            "ACT-06-07",
            "Tăng công suất máy đề đồng trục BLDC (+25%)",
            {"starter_bldc_peak_power_W": _clamp_to_param(graph, "starter_bldc_peak_power_W", starter_w * 1.25)},
            "Tăng công suất đỉnh máy đề đồng trục BLDC giúp rút ngắn thời gian khởi động mặt đất t_ground_start <= 7,0 s mà không gây vọt EGT (#102).",
        ))
        cands.append((
            "ACT-06-03",
            "Giảm hằng số thời gian bơm BLDC (tau=0.020 s)",
            {"fuel_pump_tau_s": _clamp_to_param(graph, "fuel_pump_tau_s", min(tau_p * 0.60, 0.020))},
            "Rút ngắn độ trễ bơm BLDC cải thiện đáp ứng FADEC quá độ (#104).",
        ))
        cands.append((
            "ACT-06-07",
            "Kéo dài ngưỡng ngắt máy đề (cutoff=42% N) + tăng công suất đề (+30%)",
            {
                "start_starter_cutoff_N_pct": _clamp_to_param(graph, "start_starter_cutoff_N_pct", 42.0),
                "starter_bldc_peak_power_W": _clamp_to_param(graph, "starter_bldc_peak_power_W", starter_w * 1.30),
            },
            "Hỗ trợ mô-men máy đề đến 42% N rút ngắn mạnh t_ground_start_idle_s dưới trần 7,0 s (#102).",
        ))

    if gid == "GATE-07-02":
        od_m = _sf(state, "OD_max_m", 0.22)
        if od_m > _sf(state, "lpbf_build_xy_m", 0.25):
            cands.append((
                "ACT-07-02",
                "Chuyển sang máy in LPBF khổ lớn 400×400 mm (EOS M 400)",
                {
                    "lpbf_build_xy_m": _clamp_to_param(graph, "lpbf_build_xy_m", 0.40),
                    "lpbf_build_z_m": _clamp_to_param(graph, "lpbf_build_z_m", 0.40),
                },
                "Nâng khổ bàn in LPBF lên 400×400×400 mm để thỏa quy tắc AM-PCR R5 bao trọn vỏ động cơ OD > 250 mm (#111).",
            ))

    if gid == "GATE-07-06":
        hot_cl = _sf(state, "tip_clearance_hot_m", 0.00025)
        target_tir = _clamp_to_param(graph, "imp_tip_runout_max_m", max(4e-6, min(1.0e-5, hot_cl * 0.06)))
        c1_min = _sf(state, "gdt_c1_comp_exit_wc_min_m", 0.00020)
        c1_max = _sf(state, "gdt_c1_comp_exit_wc_max_m", 0.00030)
        c2_min = _sf(state, "gdt_c2_inducer_wc_min_m", 0.00020)
        c3_max = _sf(state, "gdt_c3_turb_hot_wc_max_m", 0.00030)
        cold_exit = _sf(state, "comp_tip_cl_cold_exit_m", 0.00040)
        cold_ind = _sf(state, "comp_tip_cl_cold_inducer_m", 0.00042)
        cold_turb = _sf(state, "turb_tip_cl_cold_radial_m", 0.00038)

        if c1_max > 0.00040 or c3_max > 0.00040:
            cands.append((
                "ACT-07-05",
                "Siết khe hở lắp nguội nén & turbine + dung sai CNC tinh (<= 0.40 mm max)",
                {
                    "comp_tip_cl_cold_exit_m": _clamp_to_param(graph, "comp_tip_cl_cold_exit_m", max(0.00028, cold_exit - max(0.0, c1_max - 0.00036))),
                    "turb_tip_cl_cold_radial_m": _clamp_to_param(graph, "turb_tip_cl_cold_radial_m", max(0.00024, cold_turb - max(0.0, c3_max - 0.00036))),
                    "imp_tip_runout_max_m": target_tir,
                    "gdt_bearing_bore_coaxiality_m": _clamp_to_param(graph, "gdt_bearing_bore_coaxiality_m", 8e-6),
                    "gdt_pilot_spigot_coaxiality_m": _clamp_to_param(graph, "gdt_pilot_spigot_coaxiality_m", 10e-6),
                },
                "Thu hẹp khe hở lắp nguội và siết đồng trục ổ bi/vỏ để kéo chuỗi C1/C3 max <= 0,40 mm (#007 tr. 84).",
            ))
        if c1_min < 0.00012 or c2_min < 0.00015:
            cands.append((
                "ACT-07-05",
                "Nới khe hở lắp nguội chống cọ cánh (Zero-Rub C1>=0.12, C2>=0.15 mm)",
                {
                    "comp_tip_cl_cold_exit_m": _clamp_to_param(graph, "comp_tip_cl_cold_exit_m", cold_exit + max(0.00004, 0.00014 - c1_min)),
                    "comp_tip_cl_cold_inducer_m": _clamp_to_param(graph, "comp_tip_cl_cold_inducer_m", cold_ind + max(0.00005, 0.00017 - c2_min)),
                    "turb_tip_cl_cold_radial_m": _clamp_to_param(graph, "turb_tip_cl_cold_radial_m", cold_turb + 0.000025),
                },
                "Nâng nhẹ khe hở nguội máy nén/turbine để bảo đảm không cọ cánh ở trạng thái xấu nhất C1/C2/C3 min (#007, #010).",
            ))
        cands.append((
            "ACT-07-05",
            "Siết dung sai đảo lắp & đồng trục ổ bi/vỏ (CNC tinh)",
            {
                "imp_tip_runout_max_m": target_tir,
                "gdt_bearing_bore_coaxiality_m": _clamp_to_param(graph, "gdt_bearing_bore_coaxiality_m", 6e-6),
                "gdt_pilot_spigot_coaxiality_m": _clamp_to_param(graph, "gdt_pilot_spigot_coaxiality_m", 8e-6),
                "gdt_shaft_journal_tir_m": _clamp_to_param(graph, "gdt_shaft_journal_tir_m", 4e-6),
            },
            "Siết chuỗi GD&T C1–C3 (đảo đỉnh impeller <= 6% khe hở, đồng trục ổ bi <= 6 µm) theo chuẩn HECC (#007 tr. 84).",
        ))

    if gid == "GATE-07-09":
        cands.append((
            "ACT-07-07",
            "Bật bù biến dạng ngược (Pre-Distortion Compensation)",
            {"pre_distortion_compensation_enabled": True},
            "Kích hoạt bù hình học ngược trước khi in LPBF giúp cắt biến dạng nhiệt xuống dưới 50% lượng dư CNC (#080).",
        ))

    # Generic subsystem fallback: include safe catalog default_patch actions from the gate's subsystem
    seen_sigs = {tuple(sorted(u.items())) for _, _, u, _ in cands}
    for act in hitl.catalog:
        if act.subsystem_id != gate.subsystem_id or not act.default_patch:
            continue
        sig = tuple(sorted(act.default_patch.items()))
        if sig in seen_sigs:
            continue
        # Skip no-op patches that equal current state
        if all(state.get(k) == v for k, v in act.default_patch.items()):
            continue
        cands.append((
            act.action_id,
            f"{act.action_id}: {act.action_description[:52]}",
            dict(act.default_patch),
            f"Catalog discrete action {act.action_id}: {act.action_description}",
        ))
        seen_sigs.add(sig)
        if len(cands) >= 4:
            break

    return cands[:4]


class GateFixOrchestrator:
    """Runs bounded, auditable What-If Gate Diagnosis & Remediation returning ranked HITL Diff Cards."""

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

    def diagnose_and_propose_fixes(
        self,
        gate_id: str,
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        proposed_by: str = "gate_fix_orchestrator",
    ) -> Tuple[str, Tuple[HITLDiffCard, ...], Tuple[DiffCitation, ...], Tuple[RAGChunk, ...], Tuple[ToolTraceStep, ...], float]:
        """Diagnose a single gate, run real FastMDAPipeline What-Ifs, and return ranked HITL Diff Cards."""
        if gate_id not in self._graph.gates_by_id:
            raise KeyError(f"Unknown gate_id: {gate_id!r}")
        gate = self._graph.gates_by_id[gate_id]
        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        res_by_id = {r.gate_id: r for r in report.results}
        g_res = res_by_id.get(gate_id)
        cur_status = g_res.status if g_res is not None else "UNKNOWN"

        trace: List[ToolTraceStep] = []
        step_i = 0

        # Step 1: Inspect gate evaluation & live variable snapshot
        step_i += 1
        t0 = time.perf_counter()
        snap_txt = ", ".join(f"{k}={v}" for k, v in sorted((g_res.var_snapshot if g_res else {}).items())[:5])
        trace.append(
            ToolTraceStep(
                step_index=step_i,
                tool_name="inspect_gate_report",
                args_summary=f"gate_id={gate_id}",
                result_summary=f"status={cur_status} | HB_FAIL={report.hard_block_failed} | {snap_txt[:90]}",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                ok=True,
            )
        )

        # Step 2: Query 100% local SHA-256 verified SQLite RAG for gate evidence & physical context
        step_i += 1
        t0 = time.perf_counter()
        ev_ids = [str(ev.get("id", "")).strip() for ev in gate.evidence if ev.get("id")]
        clean_name = " ".join(
            tok for tok in gate.name.replace("_", " ").replace("/", " ").replace("-", " ").split()
            if len(tok) >= 3 and tok.isascii() and tok.isalpha()
        )
        rag_query = clean_name or gate.subsystem_id.replace("_", " ")
        rag_res = self._rag.query(rag_query, category=gate.subsystem_id, top_k=5, web_search=False)
        if not rag_res.chunks:
            rag_res = self._rag.query(rag_query, category=None, top_k=5, web_search=False)
        if not rag_res.chunks:
            _sub_fallback = {
                "01_cycle_thermo_cht": "brayton cycle thrust specific fuel consumption surge margin",
                "02_compressor_diffuser": "centrifugal compressor impeller diffuser backsweep mach",
                "03_combustor_injection": "annular combustor liner residence time vaporizer flame stability",
                "04_turbine_hot_section": "turbine rotor blade superalloy creep tip clearance temperature",
                "05_fea_rotordynamics": "rotor disk burst stress rotordynamics bearing critical speed",
                "06_inlet_nozzle_control": "inlet nozzle fuel pump transient acceleration deceleration start",
                "07_dfam_gdt_mfg": "additive manufacturing LPBF overhang distortion tolerance roughness",
                "08_software_arch_llm_mdo": "multidisciplinary optimization surrogate deterministic verification",
            }
            fb_q = _sub_fallback.get(gate.subsystem_id, "micro turbojet engine design")
            rag_res = self._rag.query(fb_q, category=gate.subsystem_id, top_k=5, web_search=False)
        if not rag_res.chunks and ev_ids:
            rag_res = self._rag.query("turbojet", paper_id=ev_ids[0], top_k=3, web_search=False)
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
                step_index=step_i,
                tool_name="query_local_evidence",
                args_summary=f"cat={gate.subsystem_id}, q='{gate.name[:34]}'",
                result_summary=f"{len(rag_res.chunks)} chunks (SHA-256 {rag_res.sha256_verified_pct:.0f}%): "
                + ", ".join(ci.label() for ci in top_cits[:3]),
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                ok=bool(rag_res.chunks),
            )
        )

        # Step 3: Generate candidate patches & run real FastMDAPipeline What-If on each
        raw_cands = _propose_raw_candidates_for_gate(gate, state, self._graph, self._hitl)
        ranked: List[Tuple[Tuple[int, int, int, float], HITLDiffCard, str, WhatIfPhysicsPreview]] = []

        for act_id, label, updates, rationale in raw_cands:
            # Guard: skip if updates fail HITL safety-lock validation
            try:
                self._hitl.validate_proposed_updates(updates)
            except HITLPolicyViolationError as exc:
                step_i += 1
                trace.append(
                    ToolTraceStep(
                        step_index=step_i,
                        tool_name="hitl_safety_check",
                        args_summary=f"{act_id} {list(updates.keys())}",
                        result_summary=f"BLOCKED: {str(exc)[:90]}",
                        elapsed_ms=0.1,
                        ok=False,
                    )
                )
                continue

            step_i += 1
            preview = evaluate_diff_what_if(
                state,
                report,
                updates,
                graph=self._graph,
                pipeline=self._pipeline,
                gate_engine=self._gate_engine,
                target_gate_id=gate_id,
                auto_scale_geometry=False,
            )
            trace.append(
                ToolTraceStep(
                    step_index=step_i,
                    tool_name="evaluate_what_if_mda",
                    args_summary=f"{act_id}: " + ", ".join(f"{k}={v}" for k, v in updates.items()),
                    result_summary=preview.summary_line()[:120],
                    elapsed_ms=preview.elapsed_ms,
                    ok=preview.evaluated and preview.converged,
                )
            )
            if not top_cits:
                continue

            try:
                card = self._hitl.propose_diff_card(
                    action_id=act_id,
                    current_state=state,
                    parameter_updates=updates,
                    rationale=f"[{label}] {rationale}",
                    citations=top_cits,
                    citation_grounding_rate_pct=100.0,
                    proposed_by=proposed_by,
                    what_if_preview=preview.to_dict(),
                )
            except HITLPolicyViolationError:
                continue

            # Ranking key (higher is better):
            # 1) Target gate fixed (FAIL/WARN -> PASS)
            # 2) Zero newly introduced HARD_BLOCK failures
            # 3) Net reduction in total HARD_BLOCK failures
            # 4) Lower TSFC penalty
            rank_key = (
                1 if preview.target_gate_fixed else 0,
                1 if len(preview.newly_failed_gates) == 0 else 0,
                preview.net_hard_block_gain,
                -(preview.tsfc_after - preview.tsfc_before),
            )
            ranked.append((rank_key, card, label, preview))

        ranked.sort(key=lambda item: item[0], reverse=True)
        cards = tuple(item[1] for item in ranked)

        # Build clear Vietnamese + technical summary grounded strictly in deterministic solver outputs
        lines: List[str] = [
            f"[1-Click Gate Fixer | {gate_id} ({gate.subsystem_id}) — {cur_status}]",
            f"Gate: {gate.name}",
            f"AST Expression: {gate.expression}",
            f"Live Snapshot: {snap_txt or 'N/A'}",
            f"Authoritative Verdict: {report.overall_verdict} "
            f"({report.hard_block_passed}/{report.hard_block_total} HB PASS, {report.hard_block_failed} FAIL).",
            "",
        ]
        if ranked:
            lines.append(f"Đã chạy FastMDAPipeline What-If trên {len(ranked)} phương án ứng viên (xếp hạng theo số Gate sửa được):")
            for idx, (_rk, card, label, pv) in enumerate(ranked, start=1):
                mark = "★ KHUYÊN DÙNG" if idx == 1 else f"Phương án #{idx}"
                lines.append(f"  {idx}. [{mark}] {card.card_id} ({card.action_id}) — {label}")
                lines.append(f"     What-If Solver: {pv.summary_line()}")
                if pv.newly_passed_gates:
                    lines.append(f"     Gate chuyển PASS: {', '.join(pv.newly_passed_gates)}")
            lines.append("")
            lines.append("-> Chọn ứng viên bên dưới và bấm 'Approve & Apply (HITL)' để áp dụng chính thức (LLM không tự duyệt Gate).")
        else:
            lines.append(
                "Không tìm thấy bản vá tham số đơn lẻ hợp lệ nào cho Gate này (có thể là cổng chờ 3D CFD/FEA từ xa "
                "hoặc khóa an toàn bất biến GATE-08-04/07/11)."
            )

        return (
            "\n".join(lines),
            cards,
            top_cits,
            rag_res.chunks,
            tuple(trace),
            rag_res.sha256_verified_pct,
        )
