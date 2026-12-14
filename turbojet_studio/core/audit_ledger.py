"""Append-only SHA-256 hash-chained Audit Ledger (JSONL) with automatic secret redaction.

Enforces GATE-08-09 (`audit_trail_sha256_ledger_enabled == True`, `llm_api_key_redacted_in_logs == True`)
and CFD Forge deterministic governance (#060 p.6, 15).
Refuses to write inside read-only protected directories (JE-180, papers/, docs/software_specs/).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Tuple

from turbojet_studio.core.master_graph_loader import default_repo_root

GENESIS_HASH = "GENESIS"

PROTECTED_ROOT_DIRS = frozenset(
    {
        "cycle",
        "aero1d",
        "mech",
        "cad",
        "dfam",
        "fea",
        "cfd",
        "control",
        "mfg",
        "cloud",
        "configs",
        "papers",
        "scripts",
    }
)

_SENSITIVE_KEY_TOKENS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "token",
    "authorization",
    "bearer",
    "private_key",
    "credential",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),         # Google Gemini / GCP API key
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),      # Anthropic secret key
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),          # OpenAI / generic secret key
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),            # GitHub PAT
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}"),   # Bearer token
)

FORBIDDEN_GATE_ACTORS = frozenset({"llm", "cloud_llm", "llm_advisor", "llm_gate_approval"})
_FORBIDDEN_GATE_ACTOR_TOKENS = (
    "llm",
    "gemini",
    "openai",
    "gpt",
    "claude",
    "anthropic",
    "advisor",
    "agent",
)


def _freeze_payload(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return MappingProxyType({str(k): _freeze_payload(v) for k, v in obj.items()})
    if isinstance(obj, (list, tuple)):
        return tuple(_freeze_payload(v) for v in obj)
    return obj


def _unfreeze_payload(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {str(k): _unfreeze_payload(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_unfreeze_payload(v) for v in obj]
    return obj


class AuditLedgerError(RuntimeError):
    """Raised on ledger integrity violations, forbidden writes, or governance breaches."""


def redact_secrets(obj: Any, *, _parent_key: str = "", _in_sensitive_subtree: bool = False) -> Any:
    """Recursively redact API keys, secrets, and credential-like values before logging."""
    low_key = _parent_key.lower()
    sensitive = _in_sensitive_subtree or any(tok in low_key for tok in _SENSITIVE_KEY_TOKENS)

    if isinstance(obj, Mapping):
        return {
            str(k): redact_secrets(v, _parent_key=str(k), _in_sensitive_subtree=sensitive)
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [
            redact_secrets(v, _parent_key=_parent_key, _in_sensitive_subtree=sensitive)
            for v in obj
        ]
    if sensitive:
        if obj is None or isinstance(obj, bool):
            return obj
        if isinstance(obj, (str, bytes, bytearray)):
            return "[REDACTED_SECRET]" if obj else ""
        return "[REDACTED_SECRET]"
    if isinstance(obj, str):
        redacted = obj
        for pat in _SECRET_VALUE_PATTERNS:
            redacted = pat.sub("[REDACTED_SECRET]", redacted)
        return redacted
    if isinstance(obj, (bool, int, float)) or obj is None:
        return obj
    return str(obj)


def _canonical_json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _compute_entry_hash(
    *,
    seq: int,
    timestamp_utc: str,
    event_type: str,
    actor: str,
    state_sha256: Optional[str],
    payload: Any,
    prev_entry_sha256: str,
) -> str:
    body = {
        "seq": seq,
        "timestamp_utc": timestamp_utc,
        "event_type": event_type,
        "actor": actor,
        "state_sha256": state_sha256,
        "payload": payload,
        "prev_entry_sha256": prev_entry_sha256,
    }
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class AuditEntry:
    seq: int
    timestamp_utc: str
    event_type: str
    actor: str
    state_sha256: Optional[str]
    payload: Mapping[str, Any]
    prev_entry_sha256: str
    entry_sha256: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seq": self.seq,
            "timestamp_utc": self.timestamp_utc,
            "event_type": self.event_type,
            "actor": self.actor,
            "state_sha256": self.state_sha256,
            "payload": _unfreeze_payload(self.payload),
            "prev_entry_sha256": self.prev_entry_sha256,
            "entry_sha256": self.entry_sha256,
        }


def _assert_not_in_protected_tree(path: Path, repo_root: Optional[Path]) -> None:
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    try:
        rel = path.resolve().relative_to(root)
    except ValueError:
        return
    parts = tuple(p.lower() for p in rel.parts)
    if not parts:
        return
    if parts[0] in PROTECTED_ROOT_DIRS:
        raise AuditLedgerError(
            f"Refusing to write audit ledger inside read-only protected directory '{parts[0]}': {path}"
        )
    if len(parts) >= 2 and parts[0] == "docs" and parts[1] == "software_specs":
        raise AuditLedgerError(
            f"Refusing to write audit ledger inside read-only docs/software_specs: {path}"
        )


class AuditLedger:
    """Append-only SHA-256 chained audit trail (in-memory or JSONL file-backed)."""

    def __init__(
        self,
        ledger_path: Optional[Path] = None,
        *,
        repo_root: Optional[Path] = None,
    ) -> None:
        self._path: Optional[Path] = Path(ledger_path).resolve() if ledger_path is not None else None
        if self._path is not None:
            _assert_not_in_protected_tree(self._path, repo_root)
        self._entries: List[AuditEntry] = []

        if self._path is not None and self._path.exists():
            self._load_existing()

    def _load_existing(self) -> None:
        assert self._path is not None
        lines = self._path.read_text(encoding="utf-8").splitlines()
        loaded: List[AuditEntry] = []
        for idx, raw in enumerate(lines):
            if not raw.strip():
                continue
            obj = json.loads(raw)
            entry = AuditEntry(
                seq=int(obj["seq"]),
                timestamp_utc=str(obj["timestamp_utc"]),
                event_type=str(obj["event_type"]),
                actor=str(obj["actor"]),
                state_sha256=obj.get("state_sha256"),
                payload=_freeze_payload(obj.get("payload", {})),
                prev_entry_sha256=str(obj["prev_entry_sha256"]),
                entry_sha256=str(obj["entry_sha256"]),
            )
            loaded.append(entry)
        self._entries = loaded
        ok, errs = self.verify_chain()
        if not ok:
            raise AuditLedgerError(f"Existing ledger failed SHA-256 integrity check: {errs}")

    @property
    def path(self) -> Optional[Path]:
        return self._path

    @property
    def entries(self) -> Tuple[AuditEntry, ...]:
        return tuple(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def head_sha256(self) -> str:
        return self._entries[-1].entry_sha256 if self._entries else GENESIS_HASH

    def record(
        self,
        event_type: str,
        payload: Mapping[str, Any],
        *,
        actor: str = "deterministic_core",
        state_sha256: Optional[str] = None,
        timestamp_utc: Optional[str] = None,
    ) -> AuditEntry:
        """Append a redacted, hash-chained entry to the audit ledger."""
        if not event_type or not isinstance(event_type, str):
            raise AuditLedgerError("event_type must be a non-empty string")
        if not actor or not isinstance(actor, str):
            raise AuditLedgerError("actor must be a non-empty string")

        # Hard governance guard (#060 p.3, GATE-08-07): LLM/advisor actors may never author GATE_EVALUATION
        actor_norm = actor.strip().lower()
        if event_type.upper() == "GATE_EVALUATION" and (
            actor_norm in FORBIDDEN_GATE_ACTORS
            or any(tok in actor_norm for tok in _FORBIDDEN_GATE_ACTOR_TOKENS)
        ):
            raise AuditLedgerError(
                f"GATE-08-07 violation: LLM/advisor actor '{actor}' is prohibited from authoring GATE_EVALUATION entries"
            )

        seq = len(self._entries)
        ts = timestamp_utc or datetime.now(timezone.utc).isoformat()
        clean_payload = redact_secrets(dict(payload))
        prev_hash = self.head_sha256
        entry_hash = _compute_entry_hash(
            seq=seq,
            timestamp_utc=ts,
            event_type=event_type,
            actor=actor,
            state_sha256=state_sha256,
            payload=clean_payload,
            prev_entry_sha256=prev_hash,
        )
        entry = AuditEntry(
            seq=seq,
            timestamp_utc=ts,
            event_type=event_type,
            actor=actor,
            state_sha256=state_sha256,
            payload=_freeze_payload(clean_payload),
            prev_entry_sha256=prev_hash,
            entry_sha256=entry_hash,
        )
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(_canonical_json(entry.to_dict()) + "\n")
        self._entries.append(entry)
        return entry

    def verify_chain(self, *, reload_from_disk: bool = True) -> Tuple[bool, List[str]]:
        """Re-verify the entire SHA-256 hash chain from GENESIS to head."""
        errors: List[str] = []
        raw_entries: List[Dict[str, Any]] = []

        if reload_from_disk and self._path is not None:
            if not self._path.exists():
                if self._entries:
                    return False, [f"Ledger file vanished: {self._path}"]
                return True, []
            for line_no, line in enumerate(self._path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    raw_entries.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    errors.append(f"Line {line_no}: corrupted JSON ({exc})")
                    return False, errors
        else:
            raw_entries = [e.to_dict() for e in self._entries]

        expected_prev = GENESIS_HASH
        for idx, obj in enumerate(raw_entries):
            seq = obj.get("seq")
            if seq != idx:
                errors.append(f"Entry {idx}: sequence gap/mismatch (got seq={seq!r}, expected {idx})")
            prev_h = obj.get("prev_entry_sha256")
            if prev_h != expected_prev:
                errors.append(
                    f"Entry {idx}: broken hash chain (prev={prev_h!r}, expected={expected_prev!r})"
                )
            recomputed = _compute_entry_hash(
                seq=int(obj["seq"]),
                timestamp_utc=str(obj["timestamp_utc"]),
                event_type=str(obj["event_type"]),
                actor=str(obj["actor"]),
                state_sha256=obj.get("state_sha256"),
                payload=obj.get("payload", {}),
                prev_entry_sha256=str(prev_h),
            )
            recorded = obj.get("entry_sha256")
            if recomputed != recorded:
                errors.append(
                    f"Entry {idx}: SHA-256 tamper detected (recorded={recorded!r}, recomputed={recomputed!r})"
                )
            expected_prev = str(recorded)

        return (len(errors) == 0), errors
