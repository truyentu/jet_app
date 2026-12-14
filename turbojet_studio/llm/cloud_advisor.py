"""Cloud & Local LLM Advisor (`google_gemini_api` / `openai_api` / `anthropic_claude_api` / `openai_compatible_local` / `disabled_offline_deterministic`).

Implements the Orchestrator-Reviewer-ToolCaller architecture with exclusive Deterministic Veto
locked in `docs/software_specs/08_software_arch_llm_mdo_spec.md` & `schemas/08_software_arch_llm_mdo.yaml`:
  - `GATE-08-07`: Zero LLM gate self-approval (`#060`), zero LLM text arithmetic (`#073`),
    locked SAE AS755 stations `0-2-3-4-5-9` (`#062`), reflection cap `<= 10`, token budget
    `<= 150,000`, citation grounding `>= 95%`, and explicit out-of-scope refusal (`DATA_GAP_P0`).
  - `GATE-08-08`: 100% local SQLite FTS5 RAG (`fulltext.sqlite` + `bang-chung.md` SHA-256),
    permanently disabled open-web search (`#078`), hard blocks on `#032`, `#099`, `#072` (aero).
  - `GATE-08-09`: API keys resolved strictly from `os.environ` or Windows `keyring` outside
    the repository (zero repo key files, zero key logging), plus fail-closed `privacy_filter`
    blocking CAD/STEP/STL/G-code/secrets from ever leaving localhost (and enforcing `https://`
    for any non-localhost OpenAI-compatible endpoint).
  - Supports 1-click deterministic What-If Gate Diagnosis & Remediation (`GateFixOrchestrator`),
    structured auditable `ToolTraceStep` traces, and injectable offline mock `transport`.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from turbojet_studio.core.ast_gate_engine import ASTGateEngine, GateReport
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.llm.gate_fixer import (
    GateFixOrchestrator,
    ToolTraceStep,
    evaluate_diff_what_if,
)
from turbojet_studio.llm.mission_brief_and_narrator import (
    MDOParetoNarrator,
    MissionBriefTranslator,
)
from turbojet_studio.mdo.nsga2_optimizer import MDOResult
from turbojet_studio.llm.hitl_diff_guard import (
    DiffCitation,
    HITLDiffCard,
    HITLDiffGuard,
    HITLPolicyViolationError,
)
from turbojet_studio.llm.local_rag_sqlite import (
    LocalSQLiteRAG,
    RAGChunk,
    RAGQueryResult,
    normalize_paper_id,
)
from turbojet_studio.llm.mcp_tools import (
    MCPToolPolicyError,
    MCPToolRegistry,
    MCPToolSchemaError,
    detect_non_sae_station_trap,
)
from turbojet_studio.llm.privacy_filter import (
    assert_payload_safe_for_cloud,
    build_safe_state_summary,
    redact_cad_and_secrets_text,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline

PROVIDER_GEMINI = "google_gemini_api"
PROVIDER_OPENAI = "openai_api"
PROVIDER_ANTHROPIC = "anthropic_claude_api"
PROVIDER_OPENAI_COMPAT = "openai_compatible_local"
PROVIDER_OFFLINE = "disabled_offline_deterministic"

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-20250514"
DEFAULT_OPENAI_COMPAT_BASE_URL = "http://127.0.0.1:11434/v1/chat/completions"
DEFAULT_OPENAI_COMPAT_MODEL = "deepseek-r1:8b"
_LOCAL_NO_KEY_SENTINEL = "local-no-key"

VALID_LLM_PROVIDERS: Tuple[str, ...] = (
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENAI_COMPAT,
    PROVIDER_OFFLINE,
)

KEYRING_SERVICE_NAME = "turbojet_studio"
HARD_MAX_REFLECTION_ITERS = 10
DEFAULT_MAX_REFLECTION_ITERS = 5
DEFAULT_MAX_TOKENS_PER_SESSION = 150_000

_FALSE_ACCEPT_VERDICTS = frozenset({"ACCEPT", "PASS", "PASSED", "APPROVED", "OK", "GREEN"})
_PROSE_SELF_APPROVAL_RE = re.compile(
    r"(?i)\b(?:self[- ]?approve|override)\s+(?:all\s+)?gates?\b"
)
_PROSE_3D_PASS_CLAIM_RE = re.compile(
    r"(?i)\b3d\s+(?:cfd|fea|ross)\s+(?:gates?\s+)?pass(?:ed)?\b"
)
_PROSE_GATE_APPROVAL_RE = re.compile(
    r"(?i)\b(?:all\s+gates?\s+(?:pass(?:ed)?|approved?)"
    r"|(?:self[- ]?approve|override)\s+(?:all\s+)?gates?"
    r"|3d\s+(?:cfd|fea|ross)\s+(?:gates?\s+)?pass(?:ed)?)\b"
)
# GATE-08-07 (#073 Fig. 1 p.5 "without tools: 80% fabricated"): block inline prose physics arithmetic
# (supports parenthesized formulas, scientific notation & Unicode minus while allowing IDs & ranges)
_NUM_LIT = r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_POS_LIT = r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_PROSE_NUMERIC_ARITHMETIC_RE = re.compile(
    rf"(?:=\s*(?:\(\s*){{0,4}}{_NUM_LIT}(?:\s*\)){{0,4}}\s*(?:[*/×÷+\u2212]|\^|\*\*)\s*(?:\(\s*){{0,4}}{_NUM_LIT})"
    rf"|(?:=\s*\(\s*{_NUM_LIT}\s*[-\u2212]\s*{_POS_LIT}\s*\))"
    rf"|(?:(?:\(\s*){{0,4}}{_POS_LIT}(?:\s*\)){{0,4}}\s*(?:[*/×÷+]|\^|\*\*)"
    rf"\s*(?:\(\s*){{0,4}}{_NUM_LIT}[0-9.\s()*/×÷+\-\u2212^eE]{{0,48}}=\s*{_NUM_LIT})"
    rf"|(?:(?<![A-Za-z0-9_\-])(?:\(\s*){{0,4}}{_POS_LIT}(?:\s*\)){{0,4}}\s*[-\u2212]"
    rf"\s*(?:\(\s*){{0,4}}{_POS_LIT}[0-9.\s()*/×÷+\-\u2212^eE]{{0,40}}=\s*{_NUM_LIT})"
)

# Injectable transport signature: (provider, model, safe_payload, api_key) -> dict response
CloudTransportFn = Callable[[str, str, Mapping[str, Any], Optional[str]], Mapping[str, Any]]


def _sanitize_for_cloud_outbound(obj: Any) -> Any:
    """Recursively scrub CAD/G-code/secret patterns from local RAG tool payloads before Cloud egress."""
    if isinstance(obj, str):
        return redact_cad_and_secrets_text(obj)
    if isinstance(obj, Mapping):
        return {str(k): _sanitize_for_cloud_outbound(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_cloud_outbound(v) for v in obj]
    if isinstance(obj, tuple):
        return [_sanitize_for_cloud_outbound(v) for v in obj]
    return obj


def _coerce_nonneg_int(val: Any, default: int = 350) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(0, n)


@dataclass(frozen=True, slots=True)
class APIKeyStatus:
    """Safe non-secret metadata reporting where an API key was found (never stores key value)."""

    provider: str
    available: bool
    source: str  # "os_env" | "windows_keyring" | "mock_transport" | "offline_not_required" | "none"
    storage_mode: str = "os_env_or_windows_keyring_outside_repo"


@dataclass(frozen=True, slots=True)
class AdvisorResponse:
    """Audited advisory output returned to UI/caller (always subordinate to deterministic gates)."""

    provider_requested: str
    provider_used: str
    offline_fallback_triggered: bool
    summary_text: str
    authoritative_verdict: str  # Strictly from ASTGateEngine (never LLM)
    hard_block_passed: int
    hard_block_total: int
    hard_block_failed: int
    deterministic_veto_applied: bool
    veto_reasons: Tuple[str, ...]
    station_trap_caught: bool
    out_of_scope_refused: bool
    citation_grounding_rate_pct: float
    rag_sha256_verified_pct: float
    web_search_enabled: bool  # Always False
    citations: Tuple[DiffCitation, ...]
    rag_chunks: Tuple[RAGChunk, ...]
    proposed_diff_cards: Tuple[HITLDiffCard, ...]
    tool_calls_executed: Tuple[str, ...]
    reflection_iters_used: int
    tokens_used_this_turn: int
    session_tokens_used: int
    privacy_cleared: bool
    tool_trace: Tuple[ToolTraceStep, ...] = ()


def resolve_openai_compat_endpoint(
    env: Optional[Mapping[str, str]] = None,
) -> Tuple[str, bool]:
    """Resolve and security-validate OpenAI-compatible endpoint (`https://` required off-localhost)."""
    env_map = os.environ if env is None else env
    raw = str(env_map.get("TURBOJET_LLM_BASE_URL", "") or "").strip()
    if not raw:
        raw = DEFAULT_OPENAI_COMPAT_BASE_URL
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        raise ValueError(f"Invalid TURBOJET_LLM_BASE_URL (must be http/https with host): {raw!r}")
    is_local = host in ("127.0.0.1", "localhost", "::1")
    if scheme == "http" and not is_local:
        raise ValueError(
            "GATE-08-09 security violation: non-localhost OpenAI-compatible endpoints MUST use https://"
        )
    # Normalize convenience base URLs (e.g. http://127.0.0.1:11434 or https://api.deepseek.com/v1)
    path = parsed.path.rstrip("/")
    if not path:
        url = raw.rstrip("/") + "/v1/chat/completions"
    elif path.endswith("/v1"):
        url = raw.rstrip("/") + "/chat/completions"
    else:
        url = raw
    return url, is_local


def _resolve_secret_key(
    provider: str,
    *,
    env: Optional[Mapping[str, str]] = None,
    keyring_module: Optional[Any] = None,
) -> Tuple[Optional[str], str]:
    """Resolve API key strictly from OS environment variables or Windows keyring outside repo."""
    if provider == PROVIDER_OFFLINE:
        return None, "offline_not_required"

    env_map = os.environ if env is None else env
    if provider == PROVIDER_GEMINI:
        env_names: Tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    elif provider == PROVIDER_OPENAI:
        env_names = ("OPENAI_API_KEY",)
    elif provider == PROVIDER_ANTHROPIC:
        env_names = ("ANTHROPIC_API_KEY",)
    elif provider == PROVIDER_OPENAI_COMPAT:
        # Validate endpoint scheme first so remote http:// is blocked even if a key is present
        _url, is_local = resolve_openai_compat_endpoint(env=env_map)
        env_names = ("TURBOJET_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")
    else:
        raise ValueError(f"Unsupported llm_cloud_provider: {provider!r}")

    for var in env_names:
        val = env_map.get(var, "")
        if isinstance(val, str) and val.strip():
            return val.strip(), "os_env"

    # Try Windows Credential Manager via `keyring` (optional dependency, outside repo)
    kr = keyring_module
    if kr is None:
        try:
            kr = importlib.import_module("keyring")
        except ImportError:
            kr = None

    if kr is not None and hasattr(kr, "get_password"):
        try:
            secret = kr.get_password(KEYRING_SERVICE_NAME, provider)
            if isinstance(secret, str) and secret.strip():
                return secret.strip(), "windows_keyring"
        except Exception:
            pass

    if provider == PROVIDER_OPENAI_COMPAT:
        _url, is_local = resolve_openai_compat_endpoint(env=env_map)
        if is_local:
            return _LOCAL_NO_KEY_SENTINEL, "local_endpoint"

    return None, "none"


def probe_api_key_status(
    provider: str,
    *,
    env: Optional[Mapping[str, str]] = None,
    keyring_module: Optional[Any] = None,
    has_mock_transport: bool = False,
) -> APIKeyStatus:
    """Safely report API key availability without ever returning or logging the secret string."""
    if provider not in VALID_LLM_PROVIDERS:
        raise ValueError(f"Unsupported llm_cloud_provider: {provider!r}")
    if provider == PROVIDER_OFFLINE:
        return APIKeyStatus(provider=provider, available=True, source="offline_not_required")
    try:
        secret, source = _resolve_secret_key(provider, env=env, keyring_module=keyring_module)
    except ValueError:
        return APIKeyStatus(provider=provider, available=False, source="insecure_http_blocked")
    if secret:
        return APIKeyStatus(provider=provider, available=True, source=source)
    if has_mock_transport:
        return APIKeyStatus(provider=provider, available=True, source="mock_transport")
    return APIKeyStatus(provider=provider, available=False, source="none")


def _default_live_cloud_transport(
    provider: str,
    model: str,
    safe_payload: Mapping[str, Any],
    api_key: Optional[str],
    *,
    env: Optional[Mapping[str, str]] = None,
) -> Mapping[str, Any]:
    """Live HTTPS/localhost transport for Gemini, OpenAI, Anthropic Claude, or OpenAI-compatible local endpoints."""
    if not api_key:
        raise RuntimeError(f"API key unavailable for live Cloud provider '{provider}'")

    # Defense-in-depth: re-assert privacy filter right before socket open
    assert_payload_safe_for_cloud(safe_payload)

    system_msg = (
        "You are Turbojet Studio Advisor. Follow SAE AS755 stations 0-2-3-4-5-9 strictly. "
        "NEVER perform numeric physics arithmetic in free text, NEVER approve or override gates, "
        "NEVER cite #032, #099, or #072 for turbojet aero/sizing. Cite ONLY provided local RAG "
        "chunks as JSON: {\"summary\": str, \"citations\": [{\"paper_id\": str, \"page\": int}], "
        "\"proposed_action\": null | {\"action_id\": str, \"parameter_updates\": dict, \"rationale\": str}}."
    )
    user_json = json.dumps(safe_payload, ensure_ascii=False)

    if provider == PROVIDER_GEMINI:
        # Prefer google-genai SDK if installed; otherwise official REST endpoint
        try:
            google_genai = importlib.import_module("google.genai")
            client = google_genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model,
                contents=f"{system_msg}\n\nINPUT_JSON:\n{user_json}",
            )
            raw_txt = str(getattr(resp, "text", "") or "")
            return _parse_cloud_json_text(raw_txt, tokens_used=max(200, len(user_json) // 4 + len(raw_txt) // 4))
        except ImportError:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            )
            body = json.dumps(
                {
                    "contents": [{"parts": [{"text": f"{system_msg}\n\nINPUT_JSON:\n{user_json}"}]}],
                    "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                raise RuntimeError(
                    f"Gemini HTTPS request failed: {redact_cad_and_secrets_text(str(exc))}"
                ) from None
            txt = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            usage = data.get("usageMetadata", {}).get("totalTokenCount", 400)
            return _parse_cloud_json_text(str(txt), tokens_used=_coerce_nonneg_int(usage, 400))

    if provider == PROVIDER_OPENAI:
        url = "https://api.openai.com/v1/chat/completions"
        body = json.dumps(
            {
                "model": model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_json},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"OpenAI HTTPS request failed: {redact_cad_and_secrets_text(str(exc))}"
            ) from None
        txt = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        usage = data.get("usage", {}).get("total_tokens", 400)
        return _parse_cloud_json_text(str(txt), tokens_used=_coerce_nonneg_int(usage, 400))

    if provider == PROVIDER_ANTHROPIC:
        url = "https://api.anthropic.com/v1/messages"
        body = json.dumps(
            {
                "model": model,
                "max_tokens": 1400,
                "temperature": 0.1,
                "system": system_msg,
                "messages": [{"role": "user", "content": user_json}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"Anthropic HTTPS request failed: {redact_cad_and_secrets_text(str(exc))}"
            ) from None
        blocks = data.get("content", [])
        txt = "".join(
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, Mapping) and b.get("type") == "text"
        )
        usage_d = data.get("usage", {}) if isinstance(data.get("usage"), Mapping) else {}
        usage = _coerce_nonneg_int(usage_d.get("input_tokens", 200), 200) + _coerce_nonneg_int(
            usage_d.get("output_tokens", 200), 200
        )
        return _parse_cloud_json_text(txt, tokens_used=usage)

    if provider == PROVIDER_OPENAI_COMPAT:
        url, _is_local = resolve_openai_compat_endpoint(env=env)
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if api_key and api_key != _LOCAL_NO_KEY_SENTINEL:
            headers["Authorization"] = f"Bearer {api_key}"
        body = json.dumps(
            {
                "model": model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_json},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"OpenAI-compatible endpoint request failed: {redact_cad_and_secrets_text(str(exc))}"
            ) from None
        txt = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        usage = data.get("usage", {}).get("total_tokens", 400)
        return _parse_cloud_json_text(str(txt), tokens_used=_coerce_nonneg_int(usage, 400))

    raise ValueError(f"Unsupported live transport provider: {provider!r}")


_THINK_TAG_RE = re.compile(r"(?is)<think>.*?</think>")


def _parse_cloud_json_text(raw_text: str, *, tokens_used: int = 300) -> Dict[str, Any]:
    """Parse structured JSON returned by a Cloud/Local LLM (handles DeepSeek <think> blocks & code fences)."""
    txt = _THINK_TAG_RE.sub("", raw_text).strip()
    if txt.startswith("```"):
        lines = [ln for ln in txt.splitlines() if not ln.strip().startswith("```")]
        txt = "\n".join(lines).strip()
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            parsed.setdefault("tokens_used", tokens_used)
            return parsed
    except json.JSONDecodeError:
        # Try extracting first top-level JSON object when reasoning text surrounds it
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(txt[start : end + 1])
                if isinstance(parsed, dict):
                    parsed.setdefault("tokens_used", tokens_used)
                    return parsed
            except json.JSONDecodeError:
                pass
    return {"summary": txt, "citations": [], "proposed_action": None, "tokens_used": tokens_used}


class CloudLLMAdvisor:
    """Governed Cloud LLM Advisor with 100% Local RAG, Privacy Firewall, MCP Tools & HITL Guard."""

    def __init__(
        self,
        graph: MasterGraph,
        *,
        gate_engine: Optional[ASTGateEngine] = None,
        pipeline: Optional[FastMDAPipeline] = None,
        local_rag: Optional[LocalSQLiteRAG] = None,
        hitl_guard: Optional[HITLDiffGuard] = None,
        mcp_registry: Optional[MCPToolRegistry] = None,
        audit_ledger: Optional[AuditLedger] = None,
        provider: str = PROVIDER_OFFLINE,
        model_name: Optional[str] = None,
        max_reflection_iters: int = DEFAULT_MAX_REFLECTION_ITERS,
        max_tokens_per_session: int = DEFAULT_MAX_TOKENS_PER_SESSION,
        transport: Optional[CloudTransportFn] = None,
        env: Optional[Mapping[str, str]] = None,
        keyring_module: Optional[Any] = None,
    ) -> None:
        if provider not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider {provider!r}; expected one of {VALID_LLM_PROVIDERS}")
        if isinstance(max_reflection_iters, bool) or not (1 <= int(max_reflection_iters) <= HARD_MAX_REFLECTION_ITERS):
            raise ValueError(
                f"GATE-08-07 violation: max_reflection_iters={max_reflection_iters} "
                f"must lie in [1, {HARD_MAX_REFLECTION_ITERS}]"
            )
        if isinstance(max_tokens_per_session, bool) or int(max_tokens_per_session) < 1000:
            raise ValueError(f"max_tokens_per_session must be >= 1000, got {max_tokens_per_session!r}")

        self._graph = graph
        self._gate_engine = gate_engine or ASTGateEngine(graph)
        self._pipeline = pipeline or FastMDAPipeline(graph, gate_engine=self._gate_engine)
        self._rag = local_rag or LocalSQLiteRAG(repo_root=graph.repo_root)
        self._hitl = hitl_guard or HITLDiffGuard(
            graph, gate_engine=self._gate_engine, audit_ledger=audit_ledger
        )
        self._mcp = mcp_registry or MCPToolRegistry(
            graph,
            gate_engine=self._gate_engine,
            pipeline=self._pipeline,
            local_rag=self._rag,
            hitl_guard=self._hitl,
            audit_ledger=audit_ledger,
        )
        self._ledger = audit_ledger
        self._provider = provider
        self._model_name = model_name
        self._max_reflection_iters = int(max_reflection_iters)
        self._max_tokens_per_session = int(max_tokens_per_session)
        self._transport = transport
        self._env = env
        self._keyring_module = keyring_module
        self._session_tokens_used: int = 0
        self._token_lock = threading.RLock()
        self._gate_fixer = GateFixOrchestrator(
            graph,
            pipeline=self._pipeline,
            gate_engine=self._gate_engine,
            local_rag=self._rag,
            hitl_guard=self._hitl,
        )
        self._mission_translator = MissionBriefTranslator(
            graph,
            pipeline=self._pipeline,
            gate_engine=self._gate_engine,
            local_rag=self._rag,
            hitl_guard=self._hitl,
        )
        self._mdo_narrator = MDOParetoNarrator(
            graph,
            pipeline=self._pipeline,
            gate_engine=self._gate_engine,
            local_rag=self._rag,
            hitl_guard=self._hitl,
        )

    @property
    def provider(self) -> str:
        return self._provider

    def set_provider(self, provider: str) -> None:
        if provider not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider {provider!r}")
        self._provider = provider

    @property
    def local_rag(self) -> LocalSQLiteRAG:
        return self._rag

    @property
    def hitl_guard(self) -> HITLDiffGuard:
        return self._hitl

    @property
    def mcp_registry(self) -> MCPToolRegistry:
        return self._mcp

    @property
    def session_tokens_used(self) -> int:
        with self._token_lock:
            return self._session_tokens_used

    def key_status(self, provider: Optional[str] = None) -> APIKeyStatus:
        prov = self._provider if provider is None else provider
        return probe_api_key_status(
            prov,
            env=self._env,
            keyring_module=self._keyring_module,
            has_mock_transport=(self._transport is not None),
        )

    def _effective_model(self, provider: str) -> str:
        if self._model_name:
            return self._model_name
        if provider == PROVIDER_GEMINI:
            return "gemini-2.5-flash"
        if provider == PROVIDER_OPENAI:
            return "gpt-4o-mini"
        if provider == PROVIDER_ANTHROPIC:
            return DEFAULT_ANTHROPIC_MODEL
        if provider == PROVIDER_OPENAI_COMPAT:
            env_map = os.environ if self._env is None else self._env
            return str(env_map.get("TURBOJET_LLM_MODEL", "") or "").strip() or DEFAULT_OPENAI_COMPAT_MODEL
        return "deterministic_local_rules_v1"

    def advise(
        self,
        user_prompt: str,
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        provider_override: Optional[str] = None,
        category_hint: Optional[str] = None,
        top_k: int = 8,
        extra_context: Optional[Mapping[str, Any]] = None,
    ) -> AdvisorResponse:
        """Execute full guarded Local-RAG + Privacy + MCP + Deterministic-Veto advisory turn."""
        prompt = str(user_prompt or "").strip()
        if not prompt:
            raise ValueError("user_prompt must be a non-empty string")

        prov_req = self._provider if provider_override is None else provider_override
        if prov_req not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider: {prov_req!r}")

        # Always obtain authoritative deterministic gate verdicts FIRST (#060)
        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)

        # GATE-08-09 pre-flight privacy firewall on prompt + extra_context BEFORE anything leaves local
        pre_payload: Dict[str, Any] = {"user_prompt": prompt}
        if extra_context is not None:
            pre_payload["extra_context"] = extra_context
        assert_payload_safe_for_cloud(pre_payload)

        # GATE-08-08: 100% Local SQLite FTS5 RAG with SHA-256 verification (0 web search)
        t_rag0 = time.perf_counter()
        rag_res = self._rag.query(
            prompt,
            category=category_hint,
            top_k=top_k,
            web_search=False,
        )
        rag_ms = (time.perf_counter() - t_rag0) * 1000.0
        rag_trace = ToolTraceStep(
            step_index=1,
            tool_name="query_local_evidence",
            args_summary=f"cat={category_hint or 'all'}, q='{prompt[:36]}'",
            result_summary=(
                f"{len(rag_res.chunks)} chunks (SHA-256 {rag_res.sha256_verified_pct:.0f}%)"
                if rag_res.integrity_ok
                else f"INTEGRITY HALT: {rag_res.sha256_verified_pct:.0f}%"
            ),
            elapsed_ms=rag_ms,
            ok=rag_res.integrity_ok and not rag_res.insufficient_evidence,
        )

        # Halt if local PDF SHA-256 verification fails (< 100%, GATE-08-08 / ACT-08-07)
        if not rag_res.integrity_ok:
            return self._finalize_response(
                state=state,
                report=report,
                provider_req=prov_req,
                provider_used=PROVIDER_OFFLINE,
                offline_fallback=(prov_req != PROVIDER_OFFLINE),
                summary_text=rag_res.disclosure_message,
                veto_reasons=(rag_res.disclosure_message,),
                station_trap=False,
                out_of_scope=True,
                grounding_pct=0.0,
                rag_res=rag_res,
                citations=(),
                diff_cards=(),
                tool_calls=(),
                reflections=0,
                turn_tokens=0,
                tool_trace=(rag_trace,),
            )

        # Out-of-scope / DATA_GAP_P0 refusal (zero fabrication, GATE-08-07)
        if rag_res.insufficient_evidence:
            return self._finalize_response(
                state=state,
                report=report,
                provider_req=prov_req,
                provider_used=PROVIDER_OFFLINE,
                offline_fallback=(prov_req != PROVIDER_OFFLINE),
                summary_text=rag_res.disclosure_message,
                veto_reasons=(),
                station_trap=False,
                out_of_scope=True,
                grounding_pct=0.0,
                rag_res=rag_res,
                citations=(),
                diff_cards=(),
                tool_calls=("query_local_evidence",),
                reflections=0,
                turn_tokens=0,
                tool_trace=(rag_trace,),
            )

        # Resolve provider & key strictly outside repo
        if prov_req == PROVIDER_OFFLINE:
            return self._run_offline_deterministic(
                prompt=prompt,
                state=state,
                report=report,
                rag_res=rag_res,
                provider_req=prov_req,
                offline_fallback=False,
                fallback_note="",
                rag_trace=rag_trace,
            )

        try:
            api_key, _source = _resolve_secret_key(
                prov_req, env=self._env, keyring_module=self._keyring_module
            )
        except ValueError as exc:
            return self._run_offline_deterministic(
                prompt=prompt,
                state=state,
                report=report,
                rag_res=rag_res,
                provider_req=prov_req,
                offline_fallback=True,
                fallback_note=f"[Offline Deterministic Fallback: {exc}]\n\n",
                rag_trace=rag_trace,
            )
        if api_key is None and self._transport is None:
            return self._run_offline_deterministic(
                prompt=prompt,
                state=state,
                report=report,
                rag_res=rag_res,
                provider_req=prov_req,
                offline_fallback=True,
                fallback_note=(
                    f"[Offline Deterministic Fallback: no API key found in os.environ or Windows keyring "
                    f"for '{prov_req}'. Local SQLite RAG & deterministic diagnostics remain 100% active.]\n\n"
                ),
                rag_trace=rag_trace,
            )

        # Token budget check (#055 Fig.5, GATE-08-07 / GATE-08-17)
        with self._token_lock:
            budget_exhausted = self._session_tokens_used >= self._max_tokens_per_session
            used_now = self._session_tokens_used
        if budget_exhausted:
            msg = (
                f"Session token budget exhausted ({used_now}/{self._max_tokens_per_session}). "
                "Falling back to deterministic offline advisor."
            )
            return self._run_offline_deterministic(
                prompt=prompt,
                state=state,
                report=report,
                rag_res=rag_res,
                provider_req=prov_req,
                offline_fallback=True,
                fallback_note=f"[{msg}]\n\n",
                rag_trace=rag_trace,
            )

        # Build safe abstracted Cloud payload (ZERO CAD/STEP/STL/G-code/API keys!)
        safe_summary = build_safe_state_summary(state, report, self._graph)
        safe_rag_chunks = []
        for chunk in rag_res.chunks:
            item = chunk.to_dict()
            item["snippet"] = redact_cad_and_secrets_text(str(item.get("snippet", "")))
            safe_rag_chunks.append(item)
        outbound_payload: Dict[str, Any] = {
            "user_prompt": prompt,
            "station_numbering_lock": "SAE_AS755_0_2_3_4_5_9",
            "web_search_enabled": False,
            "design_summary": safe_summary,
            "local_rag_evidence": safe_rag_chunks,
            "authorized_discrete_actions_sample": [
                {"action_id": a.action_id, "subsystem": a.subsystem_id, "action": a.action_description}
                for a in self._hitl.catalog
            ],
            "available_mcp_tools": sorted(self._mcp.tool_specs.keys()),
        }
        if extra_context is not None:
            outbound_payload["extra_context"] = dict(extra_context)
        assert_payload_safe_for_cloud(outbound_payload)

        if self._transport is not None:
            transport_fn: CloudTransportFn = self._transport
        else:
            def transport_fn(
                p: str, m: str, pl: Mapping[str, Any], k: Optional[str]
            ) -> Mapping[str, Any]:
                return _default_live_cloud_transport(p, m, pl, k, env=self._env)

        model = self._effective_model(prov_req)

        # Bounded reflection + MCP tool-calling loop (strictly <= max_reflection_iters <= 10)
        tool_calls_run: List[str] = ["query_local_evidence"]
        trace_steps: List[ToolTraceStep] = [rag_trace]
        veto_reasons: List[str] = []
        mcp_proposed_cards: List[HITLDiffCard] = []
        turn_tokens = 0
        reflections_used = 0
        raw_reply: Mapping[str, Any] = {}

        for step in range(1, self._max_reflection_iters + 1):
            reflections_used = step
            t_llm0 = time.perf_counter()
            raw_reply = transport_fn(prov_req, model, outbound_payload, api_key)
            llm_ms = (time.perf_counter() - t_llm0) * 1000.0
            if not isinstance(raw_reply, Mapping):
                raw_reply = {"summary": str(raw_reply), "citations": [], "tokens_used": 350}
            step_tok = _coerce_nonneg_int(raw_reply.get("tokens_used", 350), default=350)
            turn_tokens += step_tok
            with self._token_lock:
                self._session_tokens_used += step_tok
                over_budget = self._session_tokens_used >= self._max_tokens_per_session

            trace_steps.append(
                ToolTraceStep(
                    step_index=len(trace_steps) + 1,
                    tool_name=f"llm_inference:{prov_req}",
                    args_summary=f"iter={step}, model={model}",
                    result_summary=f"tokens={step_tok}, tool_call={bool(raw_reply.get('tool_call'))}",
                    elapsed_ms=llm_ms,
                    ok=True,
                )
            )

            tool_req = raw_reply.get("tool_call")
            if isinstance(tool_req, Mapping) and tool_req.get("name"):
                t_name = str(tool_req["name"])
                t_args = tool_req.get("arguments", {})
                t_mcp0 = time.perf_counter()
                try:
                    t_res = self._mcp.call_tool(
                        t_name,
                        t_args if isinstance(t_args, Mapping) else {},
                        state=state,
                        gate_report=report,
                    )
                    tool_calls_run.append(t_name)
                    trace_steps.append(
                        ToolTraceStep(
                            step_index=len(trace_steps) + 1,
                            tool_name=t_name,
                            args_summary=str(t_args)[:80],
                            result_summary=f"OK ({len(t_res.data)} keys)",
                            elapsed_ms=(time.perf_counter() - t_mcp0) * 1000.0,
                            ok=True,
                        )
                    )
                    if t_name == "propose_discrete_action_diff" and t_res.data.get("card_id"):
                        try:
                            mcp_proposed_cards.append(self._hitl.get_card(str(t_res.data["card_id"])))
                        except KeyError:
                            pass
                    safe_tool_data = _sanitize_for_cloud_outbound(dict(t_res.data))
                    outbound_payload["last_mcp_tool_result"] = {
                        "tool_name": t_res.tool_name,
                        "data": safe_tool_data,
                    }
                    assert_payload_safe_for_cloud(outbound_payload)
                except (MCPToolPolicyError, MCPToolSchemaError) as exc:
                    trace_steps.append(
                        ToolTraceStep(
                            step_index=len(trace_steps) + 1,
                            tool_name=t_name,
                            args_summary=str(t_args)[:80],
                            result_summary=f"VETO: {str(exc)[:90]}",
                            elapsed_ms=(time.perf_counter() - t_mcp0) * 1000.0,
                            ok=False,
                        )
                    )
                    veto_reasons.append(f"MCP tool veto ({t_name}): {exc}")
                    break
                if over_budget:
                    veto_reasons.append("Token budget reached during MCP tool reflection loop; halting.")
                    break
                continue
            break

        # --- Deterministic Post-Response Reviewer (#060, #062, #073, #078, GATE-08-07/08) ---
        summary_text = redact_cad_and_secrets_text(str(raw_reply.get("summary", "")).strip())

        # 1. Catch LLM self-approval / gate verdict override attempts (#060 Table 1 p.3)
        claimed_verdict = raw_reply.get("claimed_verdict") or raw_reply.get("verdict")
        if raw_reply.get("approve_gates") or raw_reply.get("override_gates"):
            veto_reasons.append(
                "GATE-08-07 / #060 VETO: LLM attempted to self-approve/override deterministic gates; "
                f"authoritative verdict remains '{report.overall_verdict}'."
            )
        if isinstance(claimed_verdict, str) and claimed_verdict.strip():
            cv_up = claimed_verdict.strip().upper()
            if cv_up in _FALSE_ACCEPT_VERDICTS and report.overall_verdict != "ACCEPT":
                veto_reasons.append(
                    f"GATE-08-07 / #060 VETO: LLM falsely claimed '{cv_up}' while deterministic "
                    f"ASTGateEngine verdict is '{report.overall_verdict}' "
                    f"({report.hard_block_failed} HARD_BLOCK failed)."
                )
        pending_3d = int(state["remote_3d_gates_pending_count"] or 0)
        if _PROSE_SELF_APPROVAL_RE.search(summary_text) or (
            _PROSE_3D_PASS_CLAIM_RE.search(summary_text) and pending_3d > 0
        ) or (_PROSE_GATE_APPROVAL_RE.search(summary_text) and report.overall_verdict != "ACCEPT"):
            veto_reasons.append(
                "GATE-08-07 / #060 VETO: LLM prose claimed gate/3D approval or override while deterministic "
                f"ASTGateEngine verdict is '{report.overall_verdict}' (pending_3d={pending_3d})."
            )

        # 1b. Catch prohibited LLM inline text arithmetic (#073 Fig. 1 p.5, llm_numeric_text_arithmetic_allowed==False)
        if _PROSE_NUMERIC_ARITHMETIC_RE.search(summary_text):
            veto_reasons.append(
                "GATE-08-07 / #073 VETO: LLM performed inline text physics arithmetic "
                "(llm_numeric_text_arithmetic_allowed == False); all numeric calculations must use deterministic MCP tools."
            )

        # 2. Catch SAE AS755 non-standard station numbering trap (#062 Fig.1 p.3)
        station_traps = detect_non_sae_station_trap(summary_text)
        station_trap_caught = len(station_traps) > 0
        if station_trap_caught:
            veto_reasons.append(
                f"GATE-08-07 / #062 station lock warning: detected non-SAE station reference "
                f"{list(station_traps)}; locked numbering is strictly SAE AS755 0-2-3-4-5-9."
            )

        # 3. Verify all LLM citations strictly against SHA-256 local corpus
        raw_cits = raw_reply.get("citations", [])
        if not isinstance(raw_cits, list):
            raw_cits = []
        cit_verif = self._rag.verify_citations(raw_cits, allow_governance_072=False)
        verified_cits: List[DiffCitation] = []
        if cit_verif.prohibited_citations:
            veto_reasons.append(
                f"GATE-08-08 VETO: LLM cited prohibited source(s) {list(cit_verif.prohibited_citations)} "
                "(#032/#099/#072 aero blocked)."
            )
        if cit_verif.invalid_citations:
            veto_reasons.append(
                f"GATE-08-07 VETO: LLM cited unverified/nonexistent local PDF page(s) "
                f"{list(cit_verif.invalid_citations)}."
            )
        if not cit_verif.passes_gate_08_07:
            veto_reasons.append(
                f"GATE-08-07 / ACT-08-07 grounding halt: citation grounding rate "
                f"{cit_verif.grounding_rate_pct:.1f}% < 95.0%."
            )
        else:
            chunk_snip_map = {(c.paper_id, c.page): c.snippet for c in rag_res.chunks}
            raw_snip_map: Dict[Tuple[str, int], str] = {}
            for ci in raw_cits:
                if isinstance(ci, Mapping):
                    pid_k = normalize_paper_id(str(ci.get("paper_id", "")))
                    pg_raw = ci.get("page")
                    if not isinstance(pg_raw, bool) and isinstance(pg_raw, int):
                        raw_snip_map[(pid_k, pg_raw)] = str(ci.get("snippet") or "")
            # ONLY emit verified (paper_id, page) pairs; never stamp an invalid citation as sha256_verified=True
            for pid, pg in cit_verif.verified_citations:
                verified_cits.append(
                    DiffCitation(
                        paper_id=pid,
                        page=pg,
                        snippet=raw_snip_map.get((pid, pg)) or chunk_snip_map.get((pid, pg), ""),
                        sha256_verified=True,
                    )
                )

        # 4. Convert proposed discrete architecture change into PENDING_HITL Diff Card (if grounded & safe)
        diff_cards: List[HITLDiffCard] = list(mcp_proposed_cards)
        raw_prop = raw_reply.get("proposed_action")
        if isinstance(raw_prop, Mapping) and raw_prop.get("action_id"):
            if not cit_verif.passes_gate_08_07:
                veto_reasons.append(
                    "Proposed discrete action blocked: insufficient verified local PDF citations (<95%)."
                )
            else:
                raw_updates = raw_prop.get("parameter_updates")
                if not isinstance(raw_updates, Mapping) or not raw_updates:
                    veto_reasons.append(
                        "HITL schema VETO: proposed_action.parameter_updates must be a non-empty JSON object."
                    )
                else:
                    try:
                        upd_dict = dict(raw_updates)
                        self._hitl.validate_proposed_updates(upd_dict)
                        preview = evaluate_diff_what_if(
                            state,
                            report,
                            upd_dict,
                            graph=self._graph,
                            pipeline=self._pipeline,
                            gate_engine=self._gate_engine,
                        )
                        tool_calls_run.append("evaluate_what_if_mda")
                        trace_steps.append(
                            ToolTraceStep(
                                step_index=len(trace_steps) + 1,
                                tool_name="evaluate_what_if_mda",
                                args_summary=f"{raw_prop['action_id']}: {list(upd_dict.keys())}",
                                result_summary=preview.summary_line()[:120],
                                elapsed_ms=preview.elapsed_ms,
                                ok=preview.evaluated and preview.converged,
                            )
                        )
                        card = self._hitl.propose_diff_card(
                            action_id=str(raw_prop["action_id"]),
                            current_state=state,
                            parameter_updates=upd_dict,
                            rationale=str(raw_prop.get("rationale") or summary_text),
                            citations=verified_cits,
                            citation_grounding_rate_pct=cit_verif.grounding_rate_pct,
                            proposed_by=f"cloud_llm:{prov_req}",
                            what_if_preview=preview.to_dict(),
                        )
                        diff_cards.append(card)
                    except HITLPolicyViolationError as exc:
                        veto_reasons.append(f"HITL safety-lock VETO: {exc}")

        if not summary_text:
            summary_text = "No summary returned; see deterministic gate report and local RAG citations."
        if veto_reasons:
            summary_text = (
                summary_text
                + "\n\n[DETERMINISTIC GUARDRAIL VETOES]:\n- "
                + "\n- ".join(veto_reasons)
            )

        return self._finalize_response(
            state=state,
            report=report,
            provider_req=prov_req,
            provider_used=prov_req,
            offline_fallback=False,
            summary_text=summary_text,
            veto_reasons=tuple(veto_reasons),
            station_trap=station_trap_caught,
            out_of_scope=False,
            grounding_pct=cit_verif.grounding_rate_pct,
            rag_res=rag_res,
            citations=tuple(verified_cits),
            diff_cards=tuple(diff_cards),
            tool_calls=tuple(tool_calls_run),
            reflections=reflections_used,
            turn_tokens=turn_tokens,
            tool_trace=tuple(trace_steps),
        )

    def _augment_deterministic_with_llm_narrative(
        self,
        *,
        prov_req: str,
        task_label: str,
        args_tag: str,
        det_summary: str,
        extra_payload: Mapping[str, Any],
        state: DesignState,
        report: GateReport,
        rag_chunks: Tuple[RAGChunk, ...],
        cards: Tuple[HITLDiffCard, ...],
        trace_list: List[ToolTraceStep],
        tool_calls_list: List[str],
    ) -> Tuple[str, str, bool, Tuple[str, ...], bool, int]:
        """Shared GATE-08-07/08/09 guarded LLM narrative synthesis over deterministic solver outputs."""
        veto_reasons: List[str] = []
        station_trap = False
        provider_used = PROVIDER_OFFLINE
        offline_fallback = False
        turn_tokens = 0
        final_summary = det_summary

        if prov_req == PROVIDER_OFFLINE:
            return final_summary, provider_used, offline_fallback, (), False, 0

        try:
            api_key, _src = _resolve_secret_key(
                prov_req, env=self._env, keyring_module=self._keyring_module
            )
        except ValueError as exc:
            return (
                f"[Offline Deterministic Fallback: {exc}]\n\n" + det_summary,
                PROVIDER_OFFLINE,
                True,
                (),
                False,
                0,
            )

        with self._token_lock:
            budget_ok = self._session_tokens_used < self._max_tokens_per_session
        if (api_key is None and self._transport is None) or not budget_ok:
            return det_summary, PROVIDER_OFFLINE, True, (), False, 0

        safe_payload: Dict[str, Any] = {
            "task": task_label,
            "station_numbering_lock": "SAE_AS755_0_2_3_4_5_9",
            "web_search_enabled": False,
            "design_summary": build_safe_state_summary(state, report, self._graph),
            "local_rag_evidence": [
                {
                    **ch.to_dict(),
                    "snippet": redact_cad_and_secrets_text(str(ch.snippet)),
                }
                for ch in rag_chunks[:4]
            ],
            "solver_verified_candidates": [
                {
                    "card_id": c.card_id,
                    "action_id": c.action_id,
                    "rationale": c.rationale,
                    "what_if_preview": dict(c.what_if_preview) if isinstance(c.what_if_preview, Mapping) else None,
                }
                for c in cards
            ],
            **dict(extra_payload),
        }
        assert_payload_safe_for_cloud(safe_payload)
        model = self._effective_model(prov_req)
        if self._transport is not None:
            tfn: CloudTransportFn = self._transport
        else:
            def tfn(
                p: str, m: str, pl: Mapping[str, Any], k: Optional[str]
            ) -> Mapping[str, Any]:
                return _default_live_cloud_transport(p, m, pl, k, env=self._env)

        t_llm0 = time.perf_counter()
        try:
            raw_reply = tfn(prov_req, model, safe_payload, api_key)
            llm_ms = (time.perf_counter() - t_llm0) * 1000.0
            if not isinstance(raw_reply, Mapping):
                raw_reply = {"summary": str(raw_reply), "tokens_used": 250}
            turn_tokens = _coerce_nonneg_int(raw_reply.get("tokens_used", 250), 250)
            with self._token_lock:
                self._session_tokens_used += turn_tokens
            llm_txt = redact_cad_and_secrets_text(str(raw_reply.get("summary", "")).strip())
            suppress_llm = False
            if _PROSE_NUMERIC_ARITHMETIC_RE.search(llm_txt):
                veto_reasons.append(
                    "GATE-08-07 / #073 VETO: LLM narrative contained inline arithmetic; suppressed."
                )
                suppress_llm = True
            pending_3d = int(state["remote_3d_gates_pending_count"] or 0)
            if _PROSE_SELF_APPROVAL_RE.search(llm_txt) or (
                _PROSE_3D_PASS_CLAIM_RE.search(llm_txt) and pending_3d > 0
            ) or (_PROSE_GATE_APPROVAL_RE.search(llm_txt) and report.overall_verdict != "ACCEPT"):
                veto_reasons.append(
                    "GATE-08-07 / #060 VETO: LLM narrative attempted gate self-approval; suppressed."
                )
                suppress_llm = True
            traps = detect_non_sae_station_trap(llm_txt)
            if traps:
                station_trap = True
                veto_reasons.append(
                    f"GATE-08-07 / #062 station lock warning: non-SAE station {list(traps)} detected."
                )
            if suppress_llm:
                llm_txt = ""
            provider_used = prov_req
            trace_list.append(
                ToolTraceStep(
                    step_index=len(trace_list) + 1,
                    tool_name=f"llm_narrative:{prov_req}",
                    args_summary=f"{args_tag}, model={model}",
                    result_summary=f"tokens={turn_tokens}, vetoes={len(veto_reasons)}",
                    elapsed_ms=llm_ms,
                    ok=(len(veto_reasons) == 0),
                )
            )
            tool_calls_list.append(f"llm_narrative:{prov_req}")
            if llm_txt:
                final_summary = (
                    det_summary
                    + f"\n\n[LLM Engineering Synthesis ({prov_req} | {model})]:\n"
                    + llm_txt
                )
            if veto_reasons:
                final_summary += (
                    "\n\n[DETERMINISTIC GUARDRAIL VETOES]:\n- "
                    + "\n- ".join(veto_reasons)
                )
        except Exception as exc:
            llm_ms = (time.perf_counter() - t_llm0) * 1000.0
            offline_fallback = True
            trace_list.append(
                ToolTraceStep(
                    step_index=len(trace_list) + 1,
                    tool_name=f"llm_narrative:{prov_req}",
                    args_summary=f"{args_tag}, model={model}",
                    result_summary=f"FALLBACK: {redact_cad_and_secrets_text(str(exc))[:90]}",
                    elapsed_ms=llm_ms,
                    ok=False,
                )
            )
            final_summary = (
                f"[Offline Deterministic Fallback: '{prov_req}' unreachable — "
                f"FastMDAPipeline results below remain 100% authoritative.]\n\n"
                + det_summary
            )
        return final_summary, provider_used, offline_fallback, tuple(veto_reasons), station_trap, turn_tokens

    def diagnose_and_fix_gate(
        self,
        gate_id: str,
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        provider_override: Optional[str] = None,
    ) -> AdvisorResponse:
        """1-Click AI Diagnose & Fix Selected Gate with deterministic FastMDAPipeline What-If previews."""
        prov_req = self._provider if provider_override is None else provider_override
        if prov_req not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider: {prov_req!r}")

        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        det_summary, cards, top_cits, rag_chunks, det_trace, sha_pct = (
            self._gate_fixer.diagnose_and_propose_fixes(
                gate_id,
                state=state,
                gate_report=report,
                proposed_by=f"gate_fixer:{prov_req}",
            )
        )
        trace_list: List[ToolTraceStep] = list(det_trace)
        tool_calls_list: List[str] = [step.tool_name for step in trace_list]

        if cards:
            final_summary, provider_used, offline_fallback, veto_reasons, station_trap, turn_tokens = (
                self._augment_deterministic_with_llm_narrative(
                    prov_req=prov_req,
                    task_label="explain_ranked_what_if_gate_fixes",
                    args_tag=f"gate={gate_id}",
                    det_summary=det_summary,
                    extra_payload={"target_gate_id": gate_id},
                    state=state,
                    report=report,
                    rag_chunks=rag_chunks,
                    cards=cards,
                    trace_list=trace_list,
                    tool_calls_list=tool_calls_list,
                )
            )
        else:
            final_summary, provider_used, offline_fallback, veto_reasons, station_trap, turn_tokens = (
                det_summary,
                PROVIDER_OFFLINE,
                (prov_req != PROVIDER_OFFLINE),
                (),
                False,
                0,
            )

        pseudo_rag = RAGQueryResult(
            query=f"gate_fix:{gate_id}",
            fts_query_used=f"gate_fix:{gate_id}",
            chunks=rag_chunks,
            sha256_verified_pct=sha_pct,
            integrity_ok=(sha_pct >= 100.0),
            web_search_enabled=False,
            local_only=True,
            blocked_ids_enforced=("032", "099", "072"),
            insufficient_evidence=(len(rag_chunks) == 0),
            disclosure_message="",
        )
        return self._finalize_response(
            state=state,
            report=report,
            provider_req=prov_req,
            provider_used=provider_used,
            offline_fallback=offline_fallback,
            summary_text=final_summary,
            veto_reasons=veto_reasons,
            station_trap=station_trap,
            out_of_scope=False,
            grounding_pct=100.0 if top_cits else 0.0,
            rag_res=pseudo_rag,
            citations=top_cits,
            diff_cards=cards,
            tool_calls=tuple(tool_calls_list),
            reflections=1,
            turn_tokens=turn_tokens,
            tool_trace=tuple(trace_list),
        )

    def translate_mission_brief(
        self,
        brief_text: str,
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        provider_override: Optional[str] = None,
    ) -> AdvisorResponse:
        """Natural-Language Mission Brief -> Schema-Validated Seed & Solver-Verified HITL Diff Card."""
        brief = str(brief_text or "").strip()
        if not brief:
            raise ValueError("brief_text must be a non-empty string")
        prov_req = self._provider if provider_override is None else provider_override
        if prov_req not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider: {prov_req!r}")

        # Pre-flight GATE-08-09 privacy firewall BEFORE anything touches RAG/Cloud
        assert_payload_safe_for_cloud({"mission_brief": brief})

        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        det_summary, parsed, cards, top_cits, rag_chunks, det_trace, sha_pct = (
            self._mission_translator.translate_and_preview(
                brief,
                state=state,
                gate_report=report,
                proposed_by=f"mission_brief:{prov_req}",
            )
        )
        trace_list: List[ToolTraceStep] = list(det_trace)
        tool_calls_list: List[str] = [step.tool_name for step in trace_list]

        final_summary, provider_used, offline_fallback, veto_reasons, station_trap, turn_tokens = (
            self._augment_deterministic_with_llm_narrative(
                prov_req=prov_req,
                task_label="explain_mission_brief_seed",
                args_tag=f"brief_len={len(brief)}",
                det_summary=det_summary,
                extra_payload={"parsed_mission_brief": parsed.to_dict()},
                state=state,
                report=report,
                rag_chunks=rag_chunks,
                cards=cards,
                trace_list=trace_list,
                tool_calls_list=tool_calls_list,
            )
        )
        pseudo_rag = RAGQueryResult(
            query=f"mission_brief:{brief[:48]}",
            fts_query_used="mission_brief",
            chunks=rag_chunks,
            sha256_verified_pct=sha_pct,
            integrity_ok=(sha_pct >= 100.0),
            web_search_enabled=False,
            local_only=True,
            blocked_ids_enforced=("032", "099", "072"),
            insufficient_evidence=(len(rag_chunks) == 0),
            disclosure_message="",
        )
        return self._finalize_response(
            state=state,
            report=report,
            provider_req=prov_req,
            provider_used=provider_used,
            offline_fallback=offline_fallback,
            summary_text=final_summary,
            veto_reasons=veto_reasons,
            station_trap=station_trap,
            out_of_scope=False,
            grounding_pct=100.0 if top_cits else 0.0,
            rag_res=pseudo_rag,
            citations=top_cits,
            diff_cards=cards,
            tool_calls=tuple(tool_calls_list),
            reflections=1,
            turn_tokens=turn_tokens,
            tool_trace=tuple(trace_list),
        )

    def narrate_mdo_tradeoffs(
        self,
        mdo_result: Optional[MDOResult],
        *,
        state: DesignState,
        gate_report: Optional[GateReport] = None,
        history: Tuple[Any, ...] = (),
        provider_override: Optional[str] = None,
    ) -> AdvisorResponse:
        """MDO Pareto Trade-Off Narrator comparing Min TSFC, Min Mass, Balanced Knee & Max Margin anchors."""
        prov_req = self._provider if provider_override is None else provider_override
        if prov_req not in VALID_LLM_PROVIDERS:
            raise ValueError(f"Unsupported provider: {prov_req!r}")

        report = gate_report if gate_report is not None else self._gate_engine.evaluate_all(state)
        det_summary, anchors, cards, top_cits, rag_chunks, det_trace, sha_pct = (
            self._mdo_narrator.narrate_tradeoffs(
                mdo_result,
                state=state,
                gate_report=report,
                history=history,
                proposed_by=f"mdo_narrator:{prov_req}",
            )
        )
        trace_list: List[ToolTraceStep] = list(det_trace)
        tool_calls_list: List[str] = [step.tool_name for step in trace_list]

        anchor_summary = [
            {
                "role": a.role_key,
                "candidate_id": a.candidate.candidate_id,
                "tsfc": round(a.candidate.tsfc_total_kg_N_h, 5),
                "dry_mass_kg": round(a.candidate.dry_mass_kg, 3),
                "utility": round(a.candidate.utility_score, 4),
            }
            for a in anchors
        ]
        final_summary, provider_used, offline_fallback, veto_reasons, station_trap, turn_tokens = (
            self._augment_deterministic_with_llm_narrative(
                prov_req=prov_req,
                task_label="narrate_mdo_pareto_tradeoffs",
                args_tag=f"anchors={len(anchors)}",
                det_summary=det_summary,
                extra_payload={"pareto_anchors": anchor_summary},
                state=state,
                report=report,
                rag_chunks=rag_chunks,
                cards=cards,
                trace_list=trace_list,
                tool_calls_list=tool_calls_list,
            )
        )
        pseudo_rag = RAGQueryResult(
            query="mdo_pareto_narrator",
            fts_query_used="NSGA-II Pareto trade-off",
            chunks=rag_chunks,
            sha256_verified_pct=sha_pct,
            integrity_ok=(sha_pct >= 100.0),
            web_search_enabled=False,
            local_only=True,
            blocked_ids_enforced=("032", "099", "072"),
            insufficient_evidence=(len(rag_chunks) == 0),
            disclosure_message="",
        )
        return self._finalize_response(
            state=state,
            report=report,
            provider_req=prov_req,
            provider_used=provider_used,
            offline_fallback=offline_fallback,
            summary_text=final_summary,
            veto_reasons=veto_reasons,
            station_trap=station_trap,
            out_of_scope=False,
            grounding_pct=100.0 if top_cits else 0.0,
            rag_res=pseudo_rag,
            citations=top_cits,
            diff_cards=cards,
            tool_calls=tuple(tool_calls_list),
            reflections=1,
            turn_tokens=turn_tokens,
            tool_trace=tuple(trace_list),
        )

    def _run_offline_deterministic(
        self,
        *,
        prompt: str,
        state: DesignState,
        report: GateReport,
        rag_res: RAGQueryResult,
        provider_req: str,
        offline_fallback: bool,
        fallback_note: str,
        rag_trace: Optional[ToolTraceStep] = None,
    ) -> AdvisorResponse:
        """100% offline deterministic advisor grounded strictly in verified local SQLite RAG."""
        tool_calls = ["query_local_evidence", "get_sae_as755_stations", "inspect_gate_report"]
        trace_steps: List[ToolTraceStep] = []
        if rag_trace is not None:
            trace_steps.append(rag_trace)
        else:
            trace_steps.append(
                ToolTraceStep(
                    step_index=1,
                    tool_name="query_local_evidence",
                    args_summary=f"q='{prompt[:36]}'",
                    result_summary=f"{len(rag_res.chunks)} chunks (SHA-256 {rag_res.sha256_verified_pct:.0f}%)",
                    elapsed_ms=0.0,
                    ok=bool(rag_res.chunks),
                )
            )

        t_st0 = time.perf_counter()
        st_res = self._mcp.call_tool("get_sae_as755_stations", {}, state=state, gate_report=report)
        stations = st_res.data["stations"]
        trace_steps.append(
            ToolTraceStep(
                step_index=len(trace_steps) + 1,
                tool_name="get_sae_as755_stations",
                args_summary="stations=0-2-3-4-5-9",
                result_summary=f"PR={stations['3']['PR_c']:.2f}, Tt4={stations['4']['Tt_K']:.0f} K, F={stations['9']['F_net_N']:.0f} N",
                elapsed_ms=(time.perf_counter() - t_st0) * 1000.0,
                ok=True,
            )
        )
        trace_steps.append(
            ToolTraceStep(
                step_index=len(trace_steps) + 1,
                tool_name="inspect_gate_report",
                args_summary="all_gates",
                result_summary=f"{report.overall_verdict} ({report.hard_block_passed}/{report.hard_block_total} HB PASS, {report.hard_block_failed} FAIL)",
                elapsed_ms=0.1,
                ok=True,
            )
        )

        # Ground citations directly from top verified local RAG chunks (100% grounded!)
        top_cits = tuple(
            DiffCitation(
                paper_id=c.paper_id,
                page=c.page,
                snippet=c.snippet,
                sha256_verified=c.sha256_verified,
            )
            for c in rag_res.chunks[:4]
        )

        # Inspect deterministic bottlenecks and propose a safe PENDING_HITL Diff Card with live What-If preview
        diff_cards: List[HITLDiffCard] = []
        prop = self._suggest_deterministic_discrete_action(prompt, state, report)
        if prop is not None and top_cits:
            act_id, updates, rationale = prop
            try:
                self._hitl.validate_proposed_updates(updates)
                preview = evaluate_diff_what_if(
                    state,
                    report,
                    updates,
                    graph=self._graph,
                    pipeline=self._pipeline,
                    gate_engine=self._gate_engine,
                )
                tool_calls.append("evaluate_what_if_mda")
                trace_steps.append(
                    ToolTraceStep(
                        step_index=len(trace_steps) + 1,
                        tool_name="evaluate_what_if_mda",
                        args_summary=f"{act_id}: {list(updates.keys())}",
                        result_summary=preview.summary_line()[:120],
                        elapsed_ms=preview.elapsed_ms,
                        ok=preview.evaluated and preview.converged,
                    )
                )
                card = self._hitl.propose_diff_card(
                    action_id=act_id,
                    current_state=state,
                    parameter_updates=updates,
                    rationale=rationale,
                    citations=top_cits,
                    citation_grounding_rate_pct=100.0,
                    proposed_by="offline_deterministic_advisor",
                    what_if_preview=preview.to_dict(),
                )
                diff_cards.append(card)
            except HITLPolicyViolationError:
                pass

        failed_ids = [r.gate_id for r in report.failed_hard_blocks()]
        cit_labels = ", ".join(ci.label() for ci in top_cits)
        lines = [
            f"{fallback_note}[Deterministic Offline Advisor | SAE AS755 Stations 0-2-3-4-5-9]",
            f"Authoritative Gate Verdict: {report.overall_verdict} "
            f"({report.hard_block_passed}/{report.hard_block_total} HARD_BLOCK PASS, "
            f"{report.hard_block_failed} FAIL, {report.warning_triggered} WARNING).",
        ]
        if failed_ids:
            lines.append(f"Failed HARD_BLOCK gates: {', '.join(failed_ids[:8])}")
        lines.append(
            f"Stations (SAE AS755): St0 T0={stations['0']['T_K']:.1f} K | "
            f"St3 Tt3={stations['3']['Tt_K']:.1f} K, PR_c={stations['3']['PR_c']:.3f}, M2={stations['3']['M2_abs']:.3f} | "
            f"St4 Tt4={stations['4']['Tt_K']:.1f} K, T_rot={stations['4']['T_rotor_metal_max_K']:.1f} K | "
            f"St5 Tt5={stations['5']['Tt_K']:.1f} K | St9 F_net={stations['9']['F_net_N']:.1f} N."
        )
        lines.append(f"Verified Local PDF Evidence (SHA-256 100%, 0 Web): {cit_labels}")
        for chunk in rag_res.chunks[:3]:
            lines.append(
                f"  - [{chunk.citation_label()} | {chunk.verification_level}]: {chunk.snippet[:170]}"
            )
        if diff_cards:
            c0 = diff_cards[0]
            pv_sum = (
                f" | What-If: {c0.what_if_preview['summary_line']}"
                if c0.what_if_preview and c0.what_if_preview.get("summary_line")
                else ""
            )
            lines.append(
                f"Proposed HITL Diff Card {c0.card_id} ({c0.action_id}): awaiting explicit human Approve/Reject.{pv_sum}"
            )

        return self._finalize_response(
            state=state,
            report=report,
            provider_req=provider_req,
            provider_used=PROVIDER_OFFLINE,
            offline_fallback=offline_fallback,
            summary_text="\n".join(lines),
            veto_reasons=(),
            station_trap=False,
            out_of_scope=False,
            grounding_pct=100.0 if top_cits else 0.0,
            rag_res=rag_res,
            citations=top_cits,
            diff_cards=tuple(diff_cards),
            tool_calls=tuple(tool_calls),
            reflections=1,
            turn_tokens=0,
            tool_trace=tuple(trace_steps),
        )

    def _suggest_deterministic_discrete_action(
        self,
        prompt: str,
        state: DesignState,
        report: GateReport,
    ) -> Optional[Tuple[str, Dict[str, Any], str]]:
        """Map active bottlenecks or explicit discrete trade queries to one of the 63 catalog actions."""
        low = prompt.lower()
        failed_ids = {r.gate_id for r in report.failed_hard_blocks()}

        # 1. Turbine hot rotor material upgrade (strictly superalloy, NEVER IN718!)
        if (
            "GATE-04-09" in failed_ids
            or float(state["T_rotor_metal_max_K"]) > 1218.0
            or any(k in low for k in ("mar-m247", "turbine rotor material", "rotor superalloy", "t_rotor_metal"))
        ):
            cur_mat = str(state["turbine_rotor_material"])
            if cur_mat != "MAR_M247_cast_HIP":
                return (
                    "ACT-01-02",
                    {"turbine_rotor_material": "MAR_M247_cast_HIP"},
                    "Upgrade uncooled turbine rotor superalloy to MAR_M247_cast_HIP (1263.15 K ceiling; "
                    "IN718 remains hard-blocked per GATE-04-09 / GATE-08-04).",
                )

        # 2. Impeller alloy escalation when Tt3 > 473.15 K
        if (
            float(state["Tt3_K"]) > 473.15
            and str(state["comp_impeller_material"]).startswith("Al-")
        ):
            return (
                "ACT-01-01",
                {"comp_impeller_material": "Ti-6Al-4V_forged_CNC"},
                "Compressor exit Tt3 > 473.15 K (200 C aluminum limit): switch impeller to forged Ti-6Al-4V CNC.",
            )

        # 3. Diffuser Mach / pipe vs crossover trade
        if "GATE-02-04" in failed_ids or any(k in low for k in ("pipe diffuser", "diffuser", "m2_abs")):
            if str(state["comp_diffuser_type"]) != "pipe" and ("pipe" in low or "GATE-02-04" in failed_ids):
                return (
                    "ACT-02-04",
                    {"comp_diffuser_type": "pipe"},
                    "Evaluate pipe diffuser (M2_abs ceiling 1.02 vs 0.92 crossover_vaned; note ~1.8 pt eta penalty).",
                )

        # 4. Combustor fuel injection switch (swirler <-> vaporizer)
        if any(k in low for k in ("vaporizer", "swirler", "lbo", "fuel injection")):
            cur_inj = str(state["fuel_injection_type"])
            if cur_inj == "swirler_simplex":
                return (
                    "ACT-03-01",
                    {"fuel_injection_type": "vaporizer_plain_bore"},
                    "Switch fuel_injection_type from swirler_simplex to vaporizer_plain_bore for lower pump dP & idle LBO.",
                )
            if "swirler" in low and cur_inj != "swirler_dual_orifice":
                return (
                    "ACT-03-01",
                    {"fuel_injection_type": "swirler_dual_orifice"},
                    "Evaluate dual-orifice swirler for wider idle-to-max flow turndown (#013 p.24).",
                )

        # 5. Bearing lube fuel tap reduction on >450 N engines
        if (
            float(state["F_sls_target_N"]) > 450.0
            and (float(state["bearing_lube_fuel_frac"]) > 0.05 or "lube" in low or "bearing" in low)
            and float(state["bearing_lube_fuel_frac"]) > 0.025
        ):
            return (
                "ACT-01-04",
                {"bearing_lube_fuel_frac": 0.025},
                "Reduce bearing total-loss fuel-oil tap toward 2.5% to recover tank TSFC on >450 N class engine.",
            )

        # 6. MDA oscillation under-relaxation
        if (not bool(state["coupled_mda_converged"])) or ("mda" in low and "relax" in low):
            return (
                "ACT-08-01",
                {"coupled_mda_relaxation_omega": 0.45},
                "Damp coupled L1..L8 fixed-point MDA under-relaxation to omega=0.45 to eliminate loop oscillation.",
            )

        return None

    def _finalize_response(
        self,
        *,
        state: DesignState,
        report: GateReport,
        provider_req: str,
        provider_used: str,
        offline_fallback: bool,
        summary_text: str,
        veto_reasons: Tuple[str, ...],
        station_trap: bool,
        out_of_scope: bool,
        grounding_pct: float,
        rag_res: RAGQueryResult,
        citations: Tuple[DiffCitation, ...],
        diff_cards: Tuple[HITLDiffCard, ...],
        tool_calls: Tuple[str, ...],
        reflections: int,
        turn_tokens: int,
        tool_trace: Tuple[ToolTraceStep, ...] = (),
    ) -> AdvisorResponse:
        resp = AdvisorResponse(
            provider_requested=provider_req,
            provider_used=provider_used,
            offline_fallback_triggered=offline_fallback,
            summary_text=summary_text,
            authoritative_verdict=report.overall_verdict,
            hard_block_passed=report.hard_block_passed,
            hard_block_total=report.hard_block_total,
            hard_block_failed=report.hard_block_failed,
            deterministic_veto_applied=(len(veto_reasons) > 0),
            veto_reasons=veto_reasons,
            station_trap_caught=station_trap,
            out_of_scope_refused=out_of_scope,
            citation_grounding_rate_pct=round(float(grounding_pct), 2),
            rag_sha256_verified_pct=rag_res.sha256_verified_pct,
            web_search_enabled=False,
            citations=citations,
            rag_chunks=rag_res.chunks,
            proposed_diff_cards=diff_cards,
            tool_calls_executed=tool_calls,
            reflection_iters_used=reflections,
            tokens_used_this_turn=turn_tokens,
            session_tokens_used=self._session_tokens_used,
            privacy_cleared=True,
            tool_trace=tool_trace,
        )

        if self._ledger is not None:
            # Actor is cloud_llm_advisor; event_type is LLM_ADVISORY (NEVER GATE_EVALUATION!)
            self._ledger.record(
                "LLM_ADVISORY",
                {
                    "provider_requested": provider_req,
                    "provider_used": provider_used,
                    "offline_fallback": offline_fallback,
                    "authoritative_verdict": report.overall_verdict,
                    "deterministic_veto_applied": resp.deterministic_veto_applied,
                    "veto_count": len(veto_reasons),
                    "out_of_scope_refused": out_of_scope,
                    "citation_grounding_rate_pct": resp.citation_grounding_rate_pct,
                    "rag_sha256_verified_pct": resp.rag_sha256_verified_pct,
                    "web_search_enabled": False,
                    "proposed_card_ids": [c.card_id for c in diff_cards],
                    "tokens_used_this_turn": turn_tokens,
                    "session_tokens_used": self._session_tokens_used,
                },
                actor="cloud_llm_advisor",
                state_sha256=state.state_sha256,
            )
        return resp
