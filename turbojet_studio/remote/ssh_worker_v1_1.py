"""Remote SSH/TLS Compute Worker v1.1 Scaffold (`GATE-08-10`, `remote_ssh_api_tls_mfa_enforced == True`).

Defines the hardened v1.1 remote worker protocol & client scaffold for automated job dispatch to
Cloud Ubuntu VM, WSL2, or Slurm HPC while keeping MVP v1.0 strictly offline/bundle-based unless
an explicit verified transport is injected:
  - Hard-locks `remote_ssh_api_tls_mfa_enforced == True` (both in config and DesignState).
  - Enforces minimum `TLSv1.3`, key/mTLS + MFA authentication only (blocks password-only / HTTP),
    `strict_host_key_checking == True`, and external OS env / Windows keyring credential storage.
  - Blocks shell metacharacters, path traversal, and inline private keys in config fields.
  - Enforces mandatory Human-in-the-Loop approval (`hitl_approved == True` + verified human
    `engineer_id`) and full `verify_job_bundle_v1` SHA-256 verification prior to submission.
"""

from __future__ import annotations

import hmac
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from turbojet_studio.core.audit_ledger import AuditLedger, _assert_not_in_protected_tree, AuditLedgerError
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import default_repo_root
from turbojet_studio.remote.job_bundle_v1 import (
    BUNDLE_SIZE_LIMIT_BYTES,
    JobBundleHITLRequiredError,
    JobBundleIntegrityError,
    REMOTE_WORKER_TARGETS,
    _is_symlink_or_reparse_point,
    validate_human_engineer_id,
    verify_job_bundle_v1,
)

SSH_TLS_MFA_ENFORCED_INVARIANT: bool = True
MIN_TLS_VERSION: str = "TLSv1.3"
ALLOWED_TLS_VERSIONS: Tuple[str, ...] = ("TLSv1.3",)
ALLOWED_SSH_AUTH_MODES: Tuple[str, ...] = (
    "ssh_ed25519_key_plus_mfa",
    "ssh_ecdsa_key_plus_mfa",
    "mtls_1_3_client_cert_plus_mfa",
)
REQUIRED_KEY_STORAGE_MODE: str = "os_env_or_windows_keyring_outside_repo"
MIN_JOB_TIMEOUT_S: float = 60.0
MAX_JOB_TIMEOUT_S: float = 172800.0
DEFAULT_JOB_TIMEOUT_S: float = 14400.0

_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,252}$")
_SAFE_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._\-]{0,63}$")
_SAFE_REMOTE_DIR_RE = re.compile(r"^(~/|/)[A-Za-z0-9._/\-]{1,200}$")
_SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,127}$")
_VALID_JOB_STATUSES = frozenset({"QUEUED", "RUNNING", "COMPLETED", "FAILED", "CANCELLED"})
_PRIVATE_KEY_MARKERS = ("-----BEGIN", "PRIVATE KEY", "AIza", "sk-", "ghp_")


def _validate_job_id(job_id: Any) -> str:
    if not isinstance(job_id, str) or not job_id.strip():
        raise SSHWorkerSecurityError("job_id must be a non-empty string")
    cleaned = job_id.strip()
    if not _SAFE_JOB_ID_RE.match(cleaned) or ".." in cleaned:
        raise SSHWorkerSecurityError(
            f"Unsafe or malformed job_id {cleaned!r} (shell metacharacters / traversal blocked)"
        )
    return cleaned


def _validate_status_and_progress(raw_status: Any, raw_progress: Any) -> Tuple[str, float]:
    status = str(raw_status)
    if status not in _VALID_JOB_STATUSES:
        raise SSHWorkerSecurityError(
            f"Invalid remote job status {status!r}; expected one of {sorted(_VALID_JOB_STATUSES)}"
        )
    if isinstance(raw_progress, bool) or not isinstance(raw_progress, (int, float)):
        raise SSHWorkerSecurityError(f"Invalid non-numeric progress_pct {raw_progress!r}")
    prog = float(raw_progress)
    if not math.isfinite(prog) or not (0.0 <= prog <= 100.0):
        raise SSHWorkerSecurityError(f"progress_pct must be finite in [0, 100], got {raw_progress!r}")
    return status, prog


class SSHWorkerSecurityError(RuntimeError):
    """Raised when SSH/TLS v1.1 worker configuration or dispatch violates security locks."""


class RemoteWorkerNotActivatedError(NotImplementedError):
    """Raised when invoking live v1.1 SSH/TLS transport on an MVP v1.0 offline installation."""


@dataclass(frozen=True, slots=True)
class SSHWorkerConfig:
    host: str
    username: str
    port: int = 22
    target: str = "google_colab_or_ubuntu_vm"
    auth_mode: str = "ssh_ed25519_key_plus_mfa"
    tls_min_version: str = MIN_TLS_VERSION
    remote_ssh_api_tls_mfa_enforced: bool = SSH_TLS_MFA_ENFORCED_INVARIANT
    strict_host_key_checking: bool = True
    key_storage_mode: str = REQUIRED_KEY_STORAGE_MODE
    job_timeout_s: float = DEFAULT_JOB_TIMEOUT_S
    remote_work_dir: str = "~/turbojet_studio_jobs"

    def validate(self, state: Optional[DesignState] = None) -> None:
        """Strictly validate all GATE-08-10 / GATE-08-09 SSH/TLS security invariants."""
        if self.remote_ssh_api_tls_mfa_enforced is not True:
            raise SSHWorkerSecurityError(
                "GATE-08-10 violation: remote_ssh_api_tls_mfa_enforced MUST remain True"
            )
        if state is not None and state["remote_ssh_api_tls_mfa_enforced"] is not True:
            raise SSHWorkerSecurityError(
                "GATE-08-10 violation: DesignState has remote_ssh_api_tls_mfa_enforced != True"
            )
        if self.tls_min_version not in ALLOWED_TLS_VERSIONS:
            raise SSHWorkerSecurityError(
                f"Insecure TLS version {self.tls_min_version!r}; minimum required is {MIN_TLS_VERSION!r}"
            )
        if self.auth_mode not in ALLOWED_SSH_AUTH_MODES:
            raise SSHWorkerSecurityError(
                f"Insecure auth_mode {self.auth_mode!r}; allowed key+MFA modes={ALLOWED_SSH_AUTH_MODES}"
            )
        if self.strict_host_key_checking is not True:
            raise SSHWorkerSecurityError("strict_host_key_checking MUST be True (prevents MITM)")
        if self.key_storage_mode != REQUIRED_KEY_STORAGE_MODE:
            raise SSHWorkerSecurityError(
                f"key_storage_mode must be {REQUIRED_KEY_STORAGE_MODE!r}, got {self.key_storage_mode!r}"
            )
        if self.target not in REMOTE_WORKER_TARGETS:
            raise SSHWorkerSecurityError(
                f"Unsupported remote target {self.target!r}; expected one of {REMOTE_WORKER_TARGETS}"
            )
        if isinstance(self.port, bool) or not isinstance(self.port, int) or not (1 <= self.port <= 65535):
            raise SSHWorkerSecurityError(f"Invalid SSH/TLS port: {self.port!r}")
        if (
            isinstance(self.job_timeout_s, bool)
            or not isinstance(self.job_timeout_s, (int, float))
            or not math.isfinite(float(self.job_timeout_s))
            or not (MIN_JOB_TIMEOUT_S <= float(self.job_timeout_s) <= MAX_JOB_TIMEOUT_S)
        ):
            raise SSHWorkerSecurityError(
                f"job_timeout_s must lie in [{MIN_JOB_TIMEOUT_S}, {MAX_JOB_TIMEOUT_S}], got {self.job_timeout_s!r}"
            )

        for field_name, val in (
            ("host", self.host),
            ("username", self.username),
            ("remote_work_dir", self.remote_work_dir),
        ):
            if not isinstance(val, str) or not val.strip():
                raise SSHWorkerSecurityError(f"SSHWorkerConfig.{field_name} must be a non-empty string")
            if any(tok in val for tok in _PRIVATE_KEY_MARKERS):
                raise SSHWorkerSecurityError(
                    f"Embedded credential/private-key material forbidden in SSHWorkerConfig.{field_name}"
                )

        if not _SAFE_HOST_RE.match(self.host):
            raise SSHWorkerSecurityError(
                f"Unsafe or malformed host {self.host!r} (shell metacharacters / spaces blocked)"
            )
        if not _SAFE_USER_RE.match(self.username):
            raise SSHWorkerSecurityError(
                f"Unsafe or malformed username {self.username!r}"
            )
        if not _SAFE_REMOTE_DIR_RE.match(self.remote_work_dir) or ".." in self.remote_work_dir.split("/"):
            raise SSHWorkerSecurityError(
                f"Unsafe or traversal remote_work_dir {self.remote_work_dir!r}"
            )

    def to_safe_dict(self) -> Dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "target": self.target,
            "auth_mode": self.auth_mode,
            "tls_min_version": self.tls_min_version,
            "remote_ssh_api_tls_mfa_enforced": self.remote_ssh_api_tls_mfa_enforced,
            "strict_host_key_checking": self.strict_host_key_checking,
            "key_storage_mode": self.key_storage_mode,
            "job_timeout_s": float(self.job_timeout_s),
            "remote_work_dir": self.remote_work_dir,
        }


@dataclass(frozen=True, slots=True)
class RemoteJobHandle:
    job_id: str
    target: str
    bundle_sha256: str
    state_sha256: str
    engineer_id: str
    submitted_utc: str
    status: str  # "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED"


@dataclass(frozen=True, slots=True)
class RemoteJobStatus:
    job_id: str
    status: str  # "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED"
    progress_pct: float
    message: str
    updated_utc: str


RemoteTransportFn = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


class RemoteWorkerProtocol(ABC):
    """Abstract interface for Hybrid Remote 3D Compute Workers (v1.1 SSH/TLS & Slurm)."""

    @abstractmethod
    def submit_job_bundle(
        self,
        bundle_zip: Path,
        *,
        state: DesignState,
        hitl_approved: bool,
        engineer_id: str,
    ) -> RemoteJobHandle:
        raise NotImplementedError

    @abstractmethod
    def poll_status(self, job_id: str) -> RemoteJobStatus:
        raise NotImplementedError

    @abstractmethod
    def fetch_results_bundle(self, job_id: str, dest_zip: Path) -> Path:
        raise NotImplementedError

    @abstractmethod
    def cancel_job(self, job_id: str) -> RemoteJobStatus:
        raise NotImplementedError


def describe_v1_1_readiness(state: DesignState) -> Dict[str, Any]:
    """Return read-only v1.1 SSH/TLS remote worker security posture for UI display & audits."""
    tls_locked = state["remote_ssh_api_tls_mfa_enforced"] is True
    return {
        "mvp_release_phase": str(state["mvp_release_phase"]),
        "compute_dispatch_mode": str(state["compute_dispatch_mode"]),
        "remote_worker_target": str(state["remote_worker_target"]),
        "remote_ssh_api_tls_mfa_enforced": tls_locked,
        "min_tls_version": MIN_TLS_VERSION,
        "allowed_auth_modes": list(ALLOWED_SSH_AUTH_MODES),
        "key_storage_mode": REQUIRED_KEY_STORAGE_MODE,
        "job_timeout_s": float(state["remote_job_timeout_s"]),
        "live_transport_active": False,
        "status_note": (
            "v1.1 SSH/TLS+MFA scaffold ready (GATE-08-10 locked); MVP v1.0 operates via "
            "portable SHA-256 Job Bundle v1.0 Export/Import."
            if tls_locked
            else "BLOCKED: remote_ssh_api_tls_mfa_enforced must be True (GATE-08-10)."
        ),
    }


class SSHWorkerV1_1Client(RemoteWorkerProtocol):
    """Guarded v1.1 SSH/TLS+MFA Remote Worker Client (zero live network calls unless transport injected)."""

    def __init__(
        self,
        config: SSHWorkerConfig,
        *,
        transport: Optional[RemoteTransportFn] = None,
        repo_root: Optional[Path] = None,
        audit_ledger: Optional[AuditLedger] = None,
    ) -> None:
        config.validate()
        self._config = config
        self._transport = transport
        self._repo_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
        self._ledger = audit_ledger

    @property
    def config(self) -> SSHWorkerConfig:
        return self._config

    @property
    def is_live_transport_configured(self) -> bool:
        return self._transport is not None

    def _require_transport(self, op_name: str) -> RemoteTransportFn:
        if self._transport is None:
            raise RemoteWorkerNotActivatedError(
                f"SSH/TLS Worker v1.1 operation '{op_name}' is not activated in MVP v1.0 "
                "(no live SSH/TLS transport configured). Use Export/Import Job Bundle v1.0 "
                "(`hybrid_local_plus_bundle_v1_0`) or upgrade to v1.1 with an authenticated TLS 1.3 + MFA transport."
            )
        return self._transport

    def submit_job_bundle(
        self,
        bundle_zip: Path,
        *,
        state: DesignState,
        hitl_approved: bool,
        engineer_id: str,
    ) -> RemoteJobHandle:
        # 1. Re-validate security config AND DesignState lock (`remote_ssh_api_tls_mfa_enforced == True`)
        self._config.validate(state)

        # 2. Enforce HITL #2 + human engineer actor (zero AI/LLM self-dispatch)
        if hitl_approved is not True:
            raise JobBundleHITLRequiredError(
                "HITL #2 required: hitl_approved must be True before SSH/TLS v1.1 remote submission"
            )
        valid_eng = validate_human_engineer_id(engineer_id, context="SSH/TLS v1.1 remote dispatch")

        # 3. Verify Job Bundle v1.0 SHA-256 manifest, < 1 MiB budget & exact state_sha256 binding
        ver = verify_job_bundle_v1(
            bundle_zip,
            max_size_bytes=BUNDLE_SIZE_LIMIT_BYTES,
            require_upload_bundle=True,
        )
        if not ver.valid:
            raise JobBundleIntegrityError(
                "Refusing to submit unverified or tampered Job Bundle v1.0: " + "; ".join(ver.errors)
            )
        if not isinstance(ver.state_sha256, str) or not hmac.compare_digest(ver.state_sha256, state.state_sha256):
            raise JobBundleIntegrityError(
                f"Refusing to submit Job Bundle v1.0 for stale/mismatched DesignState "
                f"(bundle={str(ver.state_sha256)[:12]}, state={state.state_sha256[:12]})"
            )

        transport = self._require_transport("submit_job_bundle")
        resp = transport(
            "submit",
            {
                "config": self._config.to_safe_dict(),
                "bundle_path": str(ver.zip_path),
                "bundle_sha256": ver.bundle_sha256,
                "manifest_body_sha256": ver.manifest_body_sha256,
                "state_sha256": state.state_sha256,
                "engineer_id": valid_eng,
                "tls_mfa_enforced": True,
            },
        )
        job_id = _validate_job_id(resp.get("job_id", ""))
        status_str = str(resp.get("status", "QUEUED"))
        if status_str not in _VALID_JOB_STATUSES:
            raise SSHWorkerSecurityError(f"Remote transport returned invalid job status {status_str!r}")
        now_utc = datetime.now(timezone.utc).isoformat()
        handle = RemoteJobHandle(
            job_id=job_id,
            target=self._config.target,
            bundle_sha256=ver.bundle_sha256,
            state_sha256=state.state_sha256,
            engineer_id=valid_eng,
            submitted_utc=str(resp.get("submitted_utc", now_utc)),
            status=status_str,
        )
        if self._ledger is not None:
            self._ledger.record(
                "REMOTE_SSH_V1_1_SUBMITTED",
                {
                    "job_id": handle.job_id,
                    "host": self._config.host,
                    "target": self._config.target,
                    "auth_mode": self._config.auth_mode,
                    "tls_min_version": self._config.tls_min_version,
                    "remote_ssh_api_tls_mfa_enforced": True,
                    "bundle_sha256": handle.bundle_sha256,
                    "engineer_id": valid_eng,
                },
                actor=f"engineer:{valid_eng}",
                state_sha256=state.state_sha256,
            )
        return handle

    def poll_status(self, job_id: str) -> RemoteJobStatus:
        self._config.validate()
        safe_id = _validate_job_id(job_id)
        transport = self._require_transport("poll_status")
        resp = transport("poll", {"job_id": safe_id, "config": self._config.to_safe_dict()})
        st, prog = _validate_status_and_progress(resp.get("status", "RUNNING"), resp.get("progress_pct", 0.0))
        return RemoteJobStatus(
            job_id=safe_id,
            status=st,
            progress_pct=prog,
            message=str(resp.get("message", "")),
            updated_utc=str(resp.get("updated_utc", datetime.now(timezone.utc).isoformat())),
        )

    def fetch_results_bundle(self, job_id: str, dest_zip: Path) -> Path:
        self._config.validate()
        safe_id = _validate_job_id(job_id)
        raw_dest = Path(dest_zip)
        if _is_symlink_or_reparse_point(raw_dest):
            raise SSHWorkerSecurityError(f"Refusing to fetch results into symlink/reparse path: {raw_dest}")
        target = raw_dest.resolve()
        try:
            _assert_not_in_protected_tree(target, self._repo_root)
        except AuditLedgerError as exc:
            raise SSHWorkerSecurityError(str(exc)) from exc
        transport = self._require_transport("fetch_results_bundle")
        resp = transport(
            "fetch",
            {"job_id": safe_id, "dest_zip": str(target), "config": self._config.to_safe_dict()},
        )
        out = Path(str(resp.get("results_zip", target))).resolve()
        if out != target:
            raise SSHWorkerSecurityError(
                f"Remote transport redirected fetched archive path outside requested destination: {out} != {target}"
            )
        try:
            _assert_not_in_protected_tree(out, self._repo_root)
        except AuditLedgerError as exc:
            raise SSHWorkerSecurityError(str(exc)) from exc
        if not out.is_file():
            raise SSHWorkerSecurityError(f"Fetched remote results archive missing: {out}")
        return out

    def cancel_job(self, job_id: str) -> RemoteJobStatus:
        self._config.validate()
        safe_id = _validate_job_id(job_id)
        transport = self._require_transport("cancel_job")
        resp = transport("cancel", {"job_id": safe_id, "config": self._config.to_safe_dict()})
        st, prog = _validate_status_and_progress(resp.get("status", "CANCELLED"), resp.get("progress_pct", 0.0))
        return RemoteJobStatus(
            job_id=safe_id,
            status=st,
            progress_pct=prog,
            message=str(resp.get("message", "Cancelled")),
            updated_utc=str(resp.get("updated_utc", datetime.now(timezone.utc).isoformat())),
        )
