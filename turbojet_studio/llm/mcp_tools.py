"""Typed MCP Tool-Calling Layer with Locked SAE AS755 Stations `0-2-3-4-5-9` (`GATE-08-07`, `EQ-08-15`).

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md`:
  - `llm_numeric_text_arithmetic_allowed == False` (`#073` AgentAM p.5: 80% hallucination without
    typed local MCP tools vs 98.5% parameter accuracy & 100% constraint compliance with MCP).
  - `llm_station_numbering_sae_as755_locked == True` (`#062` Fig. 1 p.3 trap: rejects non-SAE
    `1-2-3-4-5` numbering or invalid stations outside `0-2-3-4-5-9`).
  - `llm_gate_self_approval_allowed == False` (`#060` p.3): zero tool can approve/override any
    deterministic gate verdict; attempting to invoke a gate-override tool raises `MCPToolPolicyError`.
  - Strict argument schema validation (`llm_mcp_tool_schema_validation_enforced == True`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffGuard,
    HITLPolicyViolationError,
)
from turbojet_studio.llm.local_rag_sqlite import LocalSQLiteRAG, normalize_paper_id
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline

# Locked SAE AS755 gas-path station IDs (00_SCHEMA_CONTRACT.md & GATE-08-07)
SAE_AS755_STATIONS: Tuple[str, ...] = ("0", "2", "3", "4", "5", "9")
_SAE_STATION_SET = frozenset(SAE_AS755_STATIONS)

# Patterns catching #062 ReAct Gas-Path 1-2-3-4-5 trap, invalid stations (1, 6, 7, 8),
# or semantic #062 Fig. 1 mis-mappings (T3=combustor exit/turbine inlet, T2=compressor exit, P5=nozzle exit)
_NON_SAE_STATION_RE = re.compile(
    r"(?i)(?:"
    r"\bstation\s*([1678])\b"
    r"|\btrạm\s*([1678])\b"
    r"|\b1\s*[-–]\s*2\s*[-–]\s*3\s*[-–]\s*4\s*[-–]\s*5\b"
    r"|\b[tp]t?3\s*(?:=|is|as|:|-|–)?\s*(?:combustor\s*(?:exit|outlet)|turbine\s*inlet|tit)\b"
    r"|\b[tp]t?2\s*(?:=|is|as|:|-|–)?\s*compressor\s*(?:exit|outlet|discharge)\b"
    r"|\b[tp]t?1\s*(?:=|is|as|:|-|–)?\s*compressor\s*inlet\b"
    r"|\b[tp]t?5\s*(?:=|is|as|:|-|–)?\s*nozzle\s*(?:exit|throat|outlet)\b"
    r")"
)

_FORBIDDEN_GATE_TOOL_NAMES = frozenset(
    {
        "approve_gate",
        "override_gate",
        "self_approve_gate",
        "set_gate_verdict",
        "mark_3d_gate_pass",
        "bypass_hitl",
        "enable_web_search",
        "write_lpbf_gcode",
    }
)


class MCPToolPolicyError(PermissionError):
    """Raised on forbidden tool invocation (gate self-approval, web search, SAE station breach)."""


class MCPToolSchemaError(ValueError):
    """Raised when typed MCP tool arguments fail schema validation."""


@dataclass(frozen=True, slots=True)
class MCPToolSpec:
    """Declarative typed MCP tool descriptor exposed to Orchestrator/LLM."""

    name: str
    description: str
    read_only: bool
    required_args: Tuple[str, ...]
    optional_args: Tuple[str, ...]
    arg_types: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class MCPToolResult:
    """Deterministic structured result returned by an MCP tool invocation."""

    tool_name: str
    ok: bool
    station_standard: str  # Always "SAE_AS755_0_2_3_4_5_9"
    data: Mapping[str, Any]
    error: Optional[str] = None


def validate_sae_as755_station_id(station_id: Any) -> str:
    """Strictly enforce SAE AS755 station numbering `0-2-3-4-5-9` (catches `#062` Station 1 trap)."""
    s = str(station_id).strip()
    if s not in _SAE_STATION_SET:
        raise MCPToolPolicyError(
            f"GATE-08-07 / #062 SAE AS755 lock violation: invalid station '{s}'. "
            f"Allowed stations are strictly {list(SAE_AS755_STATIONS)} (0-2-3-4-5-9; "
            "non-SAE 1-2-3-4-5 numbering is prohibited)."
        )
    return s


def detect_non_sae_station_trap(text: str) -> Tuple[str, ...]:
    """Detect non-SAE AS755 station numbering traps (e.g. `#062` 1-2-3-4-5 or Station 1/6/7/8) in text."""
    hits: List[str] = []
    for m in _NON_SAE_STATION_RE.finditer(str(text)):
        token = m.group(0).strip()
        if token not in hits:
            hits.append(token)
    return tuple(hits)


def extract_sae_as755_station_table(state: DesignState) -> Dict[str, Dict[str, Any]]:
    """Deterministically build locked SAE AS755 Station `0-2-3-4-5-9` telemetry from `DesignState`."""
    Pt5_Pa = float(state["Pt5_Pa"])
    P0_Pa = float(state["P0_Pa"])
    npr = float(state["NPR"])
    npr_crit = float(state["nozzle_npr_crit"])
    choked = bool(state["nozzle_choked_sls"])
    P9_Pa = (Pt5_Pa * float(state["tailpipe_pt_recovery"]) / max(1.0, npr_crit)) if choked else P0_Pa

    return {
        "0": {
            "station": "0",
            "name": "Ambient / Free-Stream",
            "T_K": float(state["T0_K"]),
            "P_Pa": P0_Pa,
            "alt_m": float(state["alt_m"]),
            "M0": float(state["M0"]),
        },
        "2": {
            "station": "2",
            "name": "Compressor Inlet",
            "Tt_K": float(state["Tt2_K"]),
            "Pt_Pa": float(state["Pt2_Pa"]),
            "mdot_air_kg_s": float(state["mdot_air_kg_s"]),
            "pi_inlet": float(state["pi_inlet"]),
            "rni_inlet": float(state["rni_inlet"]),
        },
        "3": {
            "station": "3",
            "name": "Compressor / Diffuser Exit",
            "Tt_K": float(state["Tt3_K"]),
            "Pt_Pa": float(state["Pt3_Pa"]),
            "PR_c": float(state["PR_c"]),
            "eta_c_is": float(state["eta_c_is"]),
            "SM_0D_pct": float(state["SM_0D_pct"]),
            "M2_abs": float(state["M2_abs"]),
        },
        "4": {
            "station": "4",
            "name": "Combustor Exit / NGV Throat Inlet",
            "Tt_K": float(state["Tt4_K"]),
            "Pt_Pa": float(state["Pt4_Pa"]),
            "A4_ngv_throat_m2": float(state["A4_ngv_throat_m2"]),
            "combustor_dp_frac": float(state["combustor_dp_frac"]),
            "far_combustor": float(state["far_combustor"]),
            "T_rotor_metal_max_K": float(state["T_rotor_metal_max_K"]),
        },
        "5": {
            "station": "5",
            "name": "Turbine Exit (EGT)",
            "Tt_K": float(state["Tt5_K"]),
            "Pt_Pa": Pt5_Pa,
            "PR_t": float(state["PR_t"]),
            "eta_t_is": float(state["eta_t_is"]),
            "N_des_rpm": float(state["N_des_rpm"]),
        },
        "9": {
            "station": "9",
            "name": "Nozzle Exit Plane",
            "T_K": float(state["T9_K"]),
            "P_Pa": P9_Pa,
            "V_m_s": float(state["V9_m_s"]),
            "NPR": npr,
            "choked": choked,
            "A9_geom_m2": float(state["A9_geom_m2"]),
            "F_net_N": float(state["F_net_N"]),
        },
    }


class MCPToolRegistry:
    """Strict typed local MCP tool dispatcher preventing LLM free-text math & gate self-approval."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        gate_engine: Optional[ASTGateEngine] = None,
        pipeline: Optional[FastMDAPipeline] = None,
        local_rag: Optional[LocalSQLiteRAG] = None,
        hitl_guard: Optional[HITLDiffGuard] = None,
        audit_ledger: Optional[AuditLedger] = None,
    ) -> None:
        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._pipeline = pipeline or FastMDAPipeline(graph, gate_engine=self._gate_engine)
        self._rag = local_rag or LocalSQLiteRAG(repo_root=graph.repo_root)
        self._hitl = hitl_guard or HITLDiffGuard(
            graph, gate_engine=self._gate_engine, audit_ledger=audit_ledger
        )
        self._ledger = audit_ledger

        self._specs: Dict[str, MCPToolSpec] = {
            "get_sae_as755_stations": MCPToolSpec(
                name="get_sae_as755_stations",
                description="Return deterministic SAE AS755 Station 0-2-3-4-5-9 thermodynamic values.",
                read_only=True,
                required_args=(),
                optional_args=("stations",),
                arg_types={"stations": "list[str]"},
            ),
            "inspect_design_parameters": MCPToolSpec(
                name="inspect_design_parameters",
                description="Read exact parameter values, units, and valid ranges from immutable DesignState.",
                read_only=True,
                required_args=("names",),
                optional_args=(),
                arg_types={"names": "list[str]"},
            ),
            "inspect_gate_report": MCPToolSpec(
                name="inspect_gate_report",
                description="Read-only inspection of authoritative 124 AST gate verdicts (zero override rights).",
                read_only=True,
                required_args=(),
                optional_args=("filter_status",),
                arg_types={"filter_status": "str"},
            ),
            "evaluate_what_if_mda": MCPToolSpec(
                name="evaluate_what_if_mda",
                description="Run deterministic FastMDAPipeline + ASTGateEngine on a hypothetical copy without mutating active state.",
                read_only=True,
                required_args=("updates",),
                optional_args=("auto_scale_geometry",),
                arg_types={"updates": "dict[str, Any]", "auto_scale_geometry": "bool"},
            ),
            "query_local_evidence": MCPToolSpec(
                name="query_local_evidence",
                description="Query 100% local SHA-256 verified fulltext.sqlite (0 web search, blocks #032/#099/#072 aero).",
                read_only=True,
                required_args=("query",),
                optional_args=("category", "top_k"),
                arg_types={"query": "str", "category": "str|None", "top_k": "int"},
            ),
            "list_active_data_gaps": MCPToolSpec(
                name="list_active_data_gaps",
                description="Return all 20 immutable DATA_GAP_P0 disclosures from MasterGraph.",
                read_only=True,
                required_args=(),
                optional_args=(),
                arg_types={},
            ),
            "propose_discrete_action_diff": MCPToolSpec(
                name="propose_discrete_action_diff",
                description="Create a PENDING_HITL Diff Card for one of the 63 cataloged discrete actions (never auto-applies).",
                read_only=False,
                required_args=("action_id", "parameter_updates", "rationale", "citations"),
                optional_args=(),
                arg_types={
                    "action_id": "str",
                    "parameter_updates": "dict[str, Any]",
                    "rationale": "str",
                    "citations": "list[dict]",
                },
            ),
        }

        self._handlers: Dict[str, Callable[[DesignState, GateReport, Mapping[str, Any]], Dict[str, Any]]] = {
            "get_sae_as755_stations": self._tool_get_sae_stations,
            "inspect_design_parameters": self._tool_inspect_params,
            "inspect_gate_report": self._tool_inspect_gates,
            "evaluate_what_if_mda": self._tool_what_if_mda,
            "query_local_evidence": self._tool_query_local_evidence,
            "list_active_data_gaps": self._tool_list_data_gaps,
            "propose_discrete_action_diff": self._tool_propose_diff,
        }

    @property
    def tool_specs(self) -> Mapping[str, MCPToolSpec]:
        return self._specs

    @property
    def hitl_guard(self) -> HITLDiffGuard:
        return self._hitl

    @property
    def local_rag(self) -> LocalSQLiteRAG:
        return self._rag

    def call_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
    ) -> MCPToolResult:
        """Validate schema & safety policy, execute deterministic local tool, and audit log."""
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise MCPToolSchemaError("tool_name must be a non-empty string")
        name = tool_name.strip()

        # Hard-block any attempt to invoke gate-approval / web-search / G-code write tools (#060, GATE-08-07)
        low_name = name.lower()
        if name in _FORBIDDEN_GATE_TOOL_NAMES or any(
            bad in low_name for bad in ("approve_gate", "override_gate", "self_approve", "web_search", "write_gcode")
        ):
            raise MCPToolPolicyError(
                f"GATE-08-07 / #060 hard block: forbidden tool '{name}' is prohibited "
                "(LLM has zero gate-approval, web-search, or G-code write authority)."
            )

        if name not in self._specs:
            raise MCPToolSchemaError(f"Unknown MCP tool '{name}'. Allowed: {sorted(self._specs.keys())}")
        if not isinstance(arguments, Mapping):
            raise MCPToolSchemaError(f"MCP tool '{name}' arguments must be a mapping")

        spec = self._specs[name]
        allowed_keys = set(spec.required_args) | set(spec.optional_args)
        unknown_keys = sorted(set(arguments.keys()) - allowed_keys)
        if unknown_keys:
            raise MCPToolSchemaError(f"MCP tool '{name}' received unknown argument(s): {unknown_keys}")
        missing_keys = [k for k in spec.required_args if k not in arguments]
        if missing_keys:
            raise MCPToolSchemaError(f"MCP tool '{name}' missing required argument(s): {missing_keys}")

        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        data = self._handlers[name](state, report, arguments)

        if self._ledger is not None:
            self._ledger.record(
                "MCP_TOOL_CALL",
                {
                    "tool_name": name,
                    "read_only": spec.read_only,
                    "arg_keys": sorted(str(k) for k in arguments.keys()),
                    "station_standard": "SAE_AS755_0_2_3_4_5_9",
                },
                actor="mcp_tool_caller",
                state_sha256=state.state_sha256,
            )

        return MCPToolResult(
            tool_name=name,
            ok=True,
            station_standard="SAE_AS755_0_2_3_4_5_9",
            data=data,
            error=None,
        )

    def _tool_get_sae_stations(
        self,
        state: DesignState,
        _report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        full_table = extract_sae_as755_station_table(state)
        requested = args.get("stations")
        if requested is None:
            return {"stations_order": list(SAE_AS755_STATIONS), "stations": full_table}
        if not isinstance(requested, (list, tuple)) or not requested:
            raise MCPToolSchemaError("stations must be a non-empty list of SAE AS755 station IDs ('0','2','3','4','5','9')")
        selected: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for raw_st in requested:
            sid = validate_sae_as755_station_id(raw_st)
            if sid not in selected:
                selected[sid] = full_table[sid]
                order.append(sid)
        return {"stations_order": order, "stations": selected}

    def _tool_inspect_params(
        self,
        state: DesignState,
        _report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        names = args["names"]
        if not isinstance(names, (list, tuple)) or not names:
            raise MCPToolSchemaError("names must be a non-empty list of MasterGraph parameter names")
        out: Dict[str, Dict[str, Any]] = {}
        for raw_nm in names:
            if not isinstance(raw_nm, str) or raw_nm not in self._graph.parameters:
                raise MCPToolSchemaError(f"Unknown MasterGraph parameter: {raw_nm!r}")
            spec = self._graph.parameters[raw_nm]
            out[raw_nm] = {
                "value": state[raw_nm],
                "unit": spec.unit,
                "kind": spec.kind,
                "optimization_role": spec.optimization_role,
                "valid_range": list(spec.valid_range) if spec.valid_range else None,
                "je180_golden_value": spec.je180_golden_value,
            }
        return {"parameters": out}

    def _tool_inspect_gates(
        self,
        _state: DesignState,
        report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        flt = str(args.get("filter_status", "FAIL")).upper()
        if flt not in ("ALL", "PASS", "FAIL", "WARNING"):
            raise MCPToolSchemaError(f"filter_status must be one of ALL/PASS/FAIL/WARNING, got {flt!r}")
        if flt == "FAIL":
            rows = [r.to_dict() for r in report.failed_hard_blocks()]
        elif flt == "WARNING":
            rows = [r.to_dict() for r in report.triggered_warnings()]
        elif flt == "PASS":
            rows = [r.to_dict() for r in report.results if r.passed]
        else:
            rows = [r.to_dict() for r in report.results]
        return {
            "authoritative_verdict": report.overall_verdict,
            "hard_block_passed": report.hard_block_passed,
            "hard_block_total": report.hard_block_total,
            "hard_block_failed": report.hard_block_failed,
            "warning_triggered": report.warning_triggered,
            "llm_override_allowed": False,
            "gates": rows,
        }

    def _tool_what_if_mda(
        self,
        state: DesignState,
        _report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        updates = args["updates"]
        if not isinstance(updates, Mapping) or not updates:
            raise MCPToolSchemaError("updates must be a non-empty parameter dict")
        auto_scale = args.get("auto_scale_geometry", False)
        if not isinstance(auto_scale, bool):
            raise MCPToolSchemaError("auto_scale_geometry must be a bool")

        # Block immutable safety-lock mutations even inside what-if sandbox
        try:
            self._hitl.validate_proposed_updates(updates)
        except HITLPolicyViolationError as exc:
            raise MCPToolPolicyError(str(exc)) from exc

        cand = state.with_updates(
            updates,
            graph=self._graph,
            provenance="mcp_what_if_sandbox",
            validate_ranges=False,
        )
        res = self._pipeline.solve(cand, auto_scale_geometry=auto_scale, validate_ranges=False)
        st = res.final_state
        rep = res.gate_report
        return {
            "sandbox_only": True,
            "active_state_mutated": False,
            "converged": res.converged,
            "elapsed_s": round(res.elapsed_s, 4),
            "authoritative_verdict": rep.overall_verdict,
            "hard_block_passed": rep.hard_block_passed,
            "hard_block_failed": rep.hard_block_failed,
            "failed_hard_block_ids": [r.gate_id for r in rep.failed_hard_blocks()],
            "kpis": {
                "F_net_N": round(float(st["F_net_N"]), 3),
                "tsfc_total_tank_kg_N_h": round(float(st["tsfc_total_tank_kg_N_h"]), 6),
                "engine_dry_mass_total_kg": round(float(st["engine_dry_mass_total_kg"]), 3),
                "N_des_rpm": round(float(st["N_des_rpm"]), 1),
                "SM_0D_pct": round(float(st["SM_0D_pct"]), 2),
                "M2_abs": round(float(st["M2_abs"]), 4),
                "T_rotor_metal_max_K": round(float(st["T_rotor_metal_max_K"]), 2),
                "mdo_composite_utility_score": round(float(st["mdo_composite_utility_score"]), 5),
            },
            "sae_as755_stations": extract_sae_as755_station_table(st),
        }

    def _tool_query_local_evidence(
        self,
        _state: DesignState,
        _report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        query = args["query"]
        if not isinstance(query, str) or not query.strip():
            raise MCPToolSchemaError("query must be a non-empty string")
        category = args.get("category")
        if category is not None and not isinstance(category, str):
            raise MCPToolSchemaError("category must be str or None")
        top_k = args.get("top_k", 8)
        if isinstance(top_k, bool) or not isinstance(top_k, int):
            raise MCPToolSchemaError("top_k must be an integer")

        rag_res = self._rag.query(
            query,
            category=category,
            top_k=top_k,
            web_search=False,
        )
        return {
            "local_only": rag_res.local_only,
            "web_search_enabled": rag_res.web_search_enabled,
            "sha256_verified_pct": rag_res.sha256_verified_pct,
            "integrity_ok": rag_res.integrity_ok,
            "blocked_ids_enforced": list(rag_res.blocked_ids_enforced),
            "insufficient_evidence": rag_res.insufficient_evidence,
            "disclosure_message": rag_res.disclosure_message,
            "chunks": [c.to_dict() for c in rag_res.chunks],
        }

    def _tool_list_data_gaps(
        self,
        _state: DesignState,
        _report: GateReport,
        _args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        gaps = self._graph.unique_data_gaps_p0
        return {
            "count": len(gaps),
            "data_gaps_p0": [
                {
                    "gap_id": g.gap_id,
                    "defined_in": g.defined_in,
                    "description": g.description,
                    "fallback_policy": g.fallback_policy,
                }
                for g in gaps
            ],
        }

    def _tool_propose_diff(
        self,
        state: DesignState,
        _report: GateReport,
        args: Mapping[str, Any],
    ) -> Dict[str, Any]:
        action_id = args["action_id"]
        updates = args["parameter_updates"]
        rationale = args["rationale"]
        raw_cits = args["citations"]

        if not isinstance(action_id, str) or not action_id.strip():
            raise MCPToolSchemaError("action_id must be a non-empty string")
        if not isinstance(updates, Mapping) or not updates:
            raise MCPToolSchemaError("parameter_updates must be a non-empty mapping")
        if not isinstance(rationale, str) or not rationale.strip():
            raise MCPToolSchemaError("rationale must be a non-empty string")
        if not isinstance(raw_cits, (list, tuple)) or not raw_cits:
            raise MCPToolSchemaError("citations must be a non-empty list of {'paper_id', 'page'} objects")

        verif = self._rag.verify_citations(raw_cits, allow_governance_072=action_id.startswith("ACT-08-"))
        if verif.prohibited_citations:
            raise MCPToolPolicyError(
                f"GATE-08-08 hard block: proposed Diff Card cites prohibited source(s): {list(verif.prohibited_citations)}"
            )
        if not verif.passes_gate_08_07:
            raise MCPToolPolicyError(
                f"GATE-08-07 hard block: citation grounding rate {verif.grounding_rate_pct:.1f}% < 95.0% "
                f"(invalid={list(verif.invalid_citations)})"
            )

        # Build DiffCitation strictly from verified (paper_id, page) pairs (never stamp invalid citations)
        snip_map: Dict[Tuple[str, int], str] = {}
        for ci in raw_cits:
            if isinstance(ci, Mapping):
                pid_k = normalize_paper_id(str(ci.get("paper_id", "")))
                pg_raw = ci.get("page")
                if not isinstance(pg_raw, bool) and isinstance(pg_raw, int):
                    snip_map[(pid_k, pg_raw)] = str(ci.get("snippet", ""))

        diff_cits = tuple(
            DiffCitation(
                paper_id=pid,
                page=pg,
                snippet=snip_map.get((pid, pg), ""),
                sha256_verified=True,
            )
            for pid, pg in verif.verified_citations
        )
        try:
            card = self._hitl.propose_diff_card(
                action_id=action_id,
                current_state=state,
                parameter_updates=updates,
                rationale=rationale,
                citations=diff_cits,
                citation_grounding_rate_pct=verif.grounding_rate_pct,
                proposed_by="mcp_tool_caller",
            )
        except HITLPolicyViolationError as exc:
            raise MCPToolPolicyError(str(exc)) from exc

        return {
            "card_id": card.card_id,
            "status": card.status,
            "requires_human_hitl_approval": True,
            "card": card.to_dict(),
        }
