"""Fortress-Grade Safe ZIP Importer for Remote 3D Solver Results (`GATE-08-10`, `#118` p.13).

Two-phase atomic validation-then-write importer guaranteeing ZERO files written on ANY breach:
  1. Protected Read-Only Tree Guard: refuses extraction into `JE-180`, `papers/`, or `docs/software_specs/`.
  2. Strict Path Traversal Blocking: blocks `..`, leading `/` or `\\`, drive letters / ADS `:`,
     NUL/control characters, and resolved-path escapes (`ZipPathTraversalError`).
  3. Symlink & Special File Blocking: inspects POSIX mode bits (`stat.S_ISLNK`, FIFO/dev) in
     ZIP `external_attr` AND verifies zero symlinks along destination directory chains (`ZipSymlinkError`).
  4. Zip-Bomb Protection: checks archive entry count, declared AND live streamed decompressed size
     (defeating spoofed `file_size=0` headers), cumulative total bytes, and compression ratio (`ZipBombError`).
  5. Duplicate ZIP Entry Blocking: blocks parser-differential duplicate normalized names (`ZipDuplicateEntryError`).
  6. Strict Allowlist Enforcement (EQ-08-17): extracts ONLY `cad/step/*.step|stp`, `fea/*.json|csv`,
     `cfd/*.json|csv` (blocks `.py`, `.sh`, `.exe`, `.gcode`, `.cfg`, `.inp`, `.yaml`, etc.).
  7. Cryptographic SHA-256 Manifest Verification: verifies `manifest.json` (`schema_version == "1.0"`),
     `manifest_body_sha256`, exact 1:1 file-set parity, and constant-time per-file `SHA-256` + `size_bytes`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Tuple

from turbojet_studio.core.audit_ledger import (
    AuditLedger,
    AuditLedgerError,
    _assert_not_in_protected_tree,
)
from turbojet_studio.core.master_graph_loader import default_repo_root
from turbojet_studio.remote.job_bundle_v1 import (
    JOB_BUNDLE_SCHEMA_VERSION,
    _is_symlink_or_reparse_point,
    _reject_non_finite_json,
    compute_manifest_body_sha256,
)

ALLOWED_RESULT_PREFIXES: Tuple[str, ...] = ("cad/step/", "fea/", "cfd/")
ALLOWED_RESULT_SUFFIXES: Tuple[str, ...] = (".step", ".stp", ".json", ".csv")

DEFAULT_MAX_ARCHIVE_ENTRIES: int = 256
DEFAULT_MAX_SINGLE_FILE_BYTES: int = 25 * 1024 * 1024       # 25 MiB per file (fits real STEP files)
DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES: int = 100 * 1024 * 1024  # 100 MiB total extracted
DEFAULT_MAX_COMPRESSION_RATIO: float = 100.0
DEFAULT_MIN_BYTES_FOR_RATIO_CHECK: int = 64 * 1024          # Apply ratio bound to files >= 64 KiB
_STREAM_CHUNK_BYTES: int = 65_536

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_RESERVED_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


class SafeImportSecurityError(RuntimeError):
    """Base fail-closed security exception raised by SafeImporter (0 files written)."""


class ProtectedDirectoryError(SafeImportSecurityError):
    """Raised when extraction targets a read-only protected directory."""


class ZipPathTraversalError(SafeImportSecurityError):
    """Raised when a ZIP entry attempts path traversal, absolute path, drive, or ADS escape."""


class ZipSymlinkError(SafeImportSecurityError):
    """Raised when a ZIP entry is a symlink/special file or destination traverses a symlink."""


class ZipBombError(SafeImportSecurityError):
    """Raised when a ZIP exceeds entry count, single-file, cumulative-size, or ratio bomb bounds."""


class ZipDuplicateEntryError(SafeImportSecurityError):
    """Raised when a ZIP archive contains duplicate normalized entry paths."""


class DisallowedEntryError(SafeImportSecurityError):
    """Raised when a ZIP entry falls outside the strict 3D solver result allowlist."""


class ManifestIntegrityError(SafeImportSecurityError):
    """Raised when `manifest.json` is missing, malformed, tampered, or fails SHA-256 parity."""


@dataclass(frozen=True, slots=True)
class SafeImportResult:
    zip_path: Path
    zip_sha256: str
    extract_dir: Path
    extracted_files: Tuple[str, ...]
    skipped_entries: Tuple[Tuple[str, str], ...]
    file_sha256: Mapping[str, str]
    manifest_verified: bool
    manifest_body_sha256: Optional[str]
    manifest_state_sha256: Optional[str]
    total_extracted_bytes: int
    job_id: Optional[str] = None
    evidence_kind: str = 'legacy_evidence'

    def to_dict(self) -> Dict[str, Any]:
        return {
            "zip_path": str(self.zip_path),
            "zip_sha256": self.zip_sha256,
            "extract_dir": str(self.extract_dir),
            "extracted_files": list(self.extracted_files),
            "skipped_entries": [[p, r] for p, r in self.skipped_entries],
            "file_sha256": dict(self.file_sha256),
            "manifest_verified": self.manifest_verified,
            "manifest_body_sha256": self.manifest_body_sha256,
            "manifest_state_sha256": self.manifest_state_sha256,
            "total_extracted_bytes": self.total_extracted_bytes,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(_STREAM_CHUNK_BYTES), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_zip_symlink_or_special(info: zipfile.ZipInfo) -> bool:
    """Detect POSIX symlinks, FIFOs, block/char devices, and sockets encoded in external_attr."""
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode == 0:
        return False
    ftype = stat.S_IFMT(unix_mode)
    if ftype == 0:
        return False
    if stat.S_ISLNK(unix_mode):
        return True
    if ftype in (stat.S_IFIFO, stat.S_IFBLK, stat.S_IFCHR, stat.S_IFSOCK):
        return True
    return False


def _validate_and_normalize_entry_path(raw_filename: str) -> str:
    """Validate raw ZIP entry name against all path traversal / drive / ADS / control-char vectors."""
    if not isinstance(raw_filename, str) or not raw_filename:
        raise ZipPathTraversalError("Empty ZIP entry filename is prohibited")
    if _CONTROL_CHAR_RE.search(raw_filename):
        raise ZipPathTraversalError(f"Control/NUL character in ZIP entry path: {raw_filename!r}")
    if raw_filename.startswith(("/", "\\")):
        raise ZipPathTraversalError(f"Absolute path entry blocked: {raw_filename!r}")
    if ":" in raw_filename:
        raise ZipPathTraversalError(f"Drive letter or Windows ADS ':' blocked: {raw_filename!r}")

    norm = raw_filename.replace("\\", "/")
    segments = [seg for seg in norm.split("/") if seg != ""]
    if not segments:
        raise ZipPathTraversalError(f"Empty normalized ZIP entry path: {raw_filename!r}")
    for seg in segments:
        if seg in (".", ".."):
            raise ZipPathTraversalError(f"Path traversal segment '{seg}' blocked in {raw_filename!r}")
        stem = seg.split(".", 1)[0].strip().lower()
        if stem in _WINDOWS_RESERVED_STEMS:
            raise ZipPathTraversalError(f"Windows reserved device filename '{seg}' blocked in {raw_filename!r}")
    return "/".join(segments)


def is_allowlisted_result_path(norm_rel: str) -> bool:
    """Return True iff normalized POSIX relative path satisfies the 3D result allowlist."""
    low = norm_rel.lower()
    if not any(low.startswith(pref) for pref in ALLOWED_RESULT_PREFIXES):
        return False
    if not any(low.endswith(suf) for suf in ALLOWED_RESULT_SUFFIXES):
        return False
    # Disallow nested hidden dotfiles or trailing dot tricks (Windows normalization safety)
    for part in norm_rel.split("/"):
        if part.startswith(".") or part.endswith(".") or part.endswith(" "):
            return False
    return True


def _assert_no_symlink_components(base_dir: Path, rel_path: Path) -> None:
    """Ensure neither base_dir nor any existing intermediate/target component is a symlink or NTFS junction."""
    cur = base_dir
    if _is_symlink_or_reparse_point(cur):
        raise ZipSymlinkError(f"Extraction root cannot be a symlink or reparse point: {cur}")
    for part in rel_path.parts:
        cur = cur / part
        if _is_symlink_or_reparse_point(cur):
            raise ZipSymlinkError(f"Refusing to traverse or overwrite symlink/junction path: {cur}")


def _stream_read_zip_entry(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_single_file_bytes: int,
    remaining_total_bytes: int,
    max_compression_ratio: float,
    min_bytes_for_ratio_check: int,
) -> bytes:
    """Stream-decompress a ZIP entry while strictly enforcing real byte & ratio zip-bomb bounds."""
    if info.file_size > max_single_file_bytes:
        raise ZipBombError(
            f"Entry '{info.filename}' declared size {info.file_size:,} B exceeds single-file cap "
            f"{max_single_file_bytes:,} B"
        )
    if info.file_size > remaining_total_bytes:
        raise ZipBombError(
            f"Entry '{info.filename}' declared size {info.file_size:,} B exceeds remaining total budget "
            f"{remaining_total_bytes:,} B"
        )
    comp_sz = max(1, int(info.compress_size))
    if info.file_size >= min_bytes_for_ratio_check:
        ratio = float(info.file_size) / float(comp_sz)
        if ratio > max_compression_ratio:
            raise ZipBombError(
                f"Entry '{info.filename}' declared compression ratio {ratio:.1f}x exceeds limit "
                f"{max_compression_ratio:.1f}x"
            )

    chunks: List[bytes] = []
    actual_bytes = 0
    hard_cap = min(max_single_file_bytes, remaining_total_bytes)
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            actual_bytes += len(chunk)
            if actual_bytes > hard_cap:
                raise ZipBombError(
                    f"Entry '{info.filename}' decompressed stream exceeded byte cap ({hard_cap:,} B) "
                    "(possible zip bomb or spoofed ZIP header)"
                )
            if actual_bytes >= min_bytes_for_ratio_check:
                actual_ratio = float(actual_bytes) / float(comp_sz)
                if actual_ratio > max_compression_ratio:
                    raise ZipBombError(
                        f"Entry '{info.filename}' streaming compression ratio {actual_ratio:.1f}x exceeds limit "
                        f"{max_compression_ratio:.1f}x"
                    )
            chunks.append(chunk)

    if actual_bytes != int(info.file_size):
        raise ZipBombError(
            f"Entry '{info.filename}' spoofed ZIP header size mismatch "
            f"(header={info.file_size:,} B, actual={actual_bytes:,} B)"
        )
    return b"".join(chunks)


def _verify_manifest_integrity(
    manifest_bytes: bytes,
    all_non_manifest_entries: Mapping[str, bytes],
    *,
    expected_state_sha256: Optional[str] = None,
    schema_version=JOB_BUNDLE_SCHEMA_VERSION,
) -> Tuple[str, Optional[str]]:
    """Strictly verify manifest.json schema, body hash, file-set parity, and every file SHA-256."""
    try:
        manifest = json.loads(
            manifest_bytes.decode("utf-8"),
            parse_constant=_reject_non_finite_json,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ManifestIntegrityError(f"Corrupt or non-standard manifest.json: {exc}") from exc

    if not isinstance(manifest, dict):
        raise ManifestIntegrityError("manifest.json root must be a JSON object")

    schema_ver = str(manifest.get("schema_version", ""))
    if schema_ver != schema_version:
        raise ManifestIntegrityError(
            f"Unsupported manifest schema_version {schema_ver!r} (expected {schema_version!r})"
        )

    rec_body_sha = manifest.get("manifest_body_sha256")
    try:
        calc_body_sha = compute_manifest_body_sha256(manifest)
    except (TypeError, ValueError) as exc:
        raise ManifestIntegrityError(f"Non-canonical manifest.json body: {exc}") from exc
    if not isinstance(rec_body_sha, str) or not hmac.compare_digest(rec_body_sha, calc_body_sha):
        raise ManifestIntegrityError(
            "GATE-08-10 violation: manifest_body_sha256 mismatch (manifest metadata tampered)"
        )

    manifest_state_sha = manifest.get("state_sha256")
    if expected_state_sha256 is not None:
        if not isinstance(manifest_state_sha, str) or not hmac.compare_digest(
            manifest_state_sha, expected_state_sha256
        ):
            raise ManifestIntegrityError(
                f"Manifest state_sha256 mismatch: expected {expected_state_sha256[:12]}, "
                f"got {str(manifest_state_sha)[:12]}"
            )

    files_obj = manifest.get("files")
    if not isinstance(files_obj, dict) or not files_obj:
        raise ManifestIntegrityError("manifest.json 'files' mapping must be a non-empty object")

    actual_set = set(all_non_manifest_entries.keys())
    expected_set = set(files_obj.keys())
    extra = sorted(actual_set - expected_set)
    missing = sorted(expected_set - actual_set)
    if extra:
        raise ManifestIntegrityError(
            f"GATE-08-10 violation: unmanifested extra file(s) inside archive: {extra[:5]}"
        )
    if missing:
        raise ManifestIntegrityError(
            f"GATE-08-10 violation: manifested file(s) missing from archive: {missing[:5]}"
        )

    for rel in sorted(expected_set):
        meta = files_obj[rel]
        if not isinstance(meta, dict):
            raise ManifestIntegrityError(f"Malformed manifest file record for {rel!r}")
        exp_sha = meta.get("sha256")
        if not isinstance(exp_sha, str) or not _HEX64_RE.match(exp_sha):
            raise ManifestIntegrityError(f"Invalid SHA-256 hex digest in manifest for {rel!r}")
        raw = all_non_manifest_entries[rel]
        actual_sha = hashlib.sha256(raw).hexdigest()
        if not hmac.compare_digest(actual_sha, exp_sha):
            raise ManifestIntegrityError(
                f"GATE-08-10 SHA-256 tamper detected for '{rel}': "
                f"expected {exp_sha[:12]}, got {actual_sha[:12]}"
            )
        exp_sz = meta.get("size_bytes")
        if exp_sz is not None:
            if isinstance(exp_sz, bool) or not isinstance(exp_sz, int) or exp_sz != len(raw):
                raise ManifestIntegrityError(
                    f"Size mismatch for '{rel}': manifest={exp_sz!r}, actual={len(raw)}"
                )

    return calc_body_sha, (manifest_state_sha if isinstance(manifest_state_sha, str) else None)


def safe_import_results_bundle(
    zip_path: Path,
    extract_dir: Path,
    *,
    repo_root: Optional[Path] = None,
    require_manifest: bool = True,
    strict_allowlist: bool = True,
    expected_state_sha256: Optional[str] = None,
    v2_jobs=None,
    max_entries: int = DEFAULT_MAX_ARCHIVE_ENTRIES,
    max_single_file_bytes: int = DEFAULT_MAX_SINGLE_FILE_BYTES,
    max_total_uncompressed_bytes: int = DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO,
    min_bytes_for_ratio_check: int = DEFAULT_MIN_BYTES_FOR_RATIO_CHECK,
    audit_ledger: Optional[AuditLedger] = None,
    state_sha256_for_ledger: Optional[str] = None,
) -> SafeImportResult:
    """Safely verify and atomically extract allowlisted 3D solver results from a `.zip` archive."""
    zp = Path(zip_path).resolve()
    r_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    job_id = None
    raw_extract_dir = Path(extract_dir)
    if v2_jobs is not None:
        from uuid import uuid4
        require_manifest = strict_allowlist = True
        raw_extract_dir /= uuid4().hex

    # 0. Check symlink / NTFS junction BEFORE resolve() (resolve() would follow and hide it!)
    if _is_symlink_or_reparse_point(raw_extract_dir):
        raise ZipSymlinkError(f"Extraction directory cannot be a symlink or NTFS junction: {raw_extract_dir}")

    out_dir = raw_extract_dir.resolve()

    # 1. Refuse writing inside read-only protected trees (JE-180, papers/, docs/software_specs/)
    try:
        _assert_not_in_protected_tree(out_dir, r_root)
    except AuditLedgerError as exc:
        raise ProtectedDirectoryError(str(exc)) from exc

    if not zp.is_file():
        raise SafeImportSecurityError(f"Result archive not found: {zp}")

    zip_sha = _sha256_file(zp)

    try:
        zf = zipfile.ZipFile(zp, "r")
    except zipfile.BadZipFile as exc:
        raise SafeImportSecurityError(f"Corrupt or invalid ZIP archive {zp.name}: {exc}") from exc

    # =========================================================================
    # PHASE 1: Complete in-memory security, bomb, allowlist & SHA-256 audit
    #          (ZERO bytes written to disk until 100% of checks pass!)
    # =========================================================================
    manifest_bytes: Optional[bytes] = None
    all_non_manifest: Dict[str, bytes] = {}
    staged_allowlisted: Dict[str, bytes] = {}
    skipped: List[Tuple[str, str]] = []
    seen_paths_lower: set[str] = set()
    total_read_bytes = 0

    with zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise ZipBombError(
                f"Archive contains {len(infos)} entries, exceeding max_entries={max_entries}"
            )

        for info in infos:
            # Encrypted ZIP entry block
            if info.flag_bits & 0x1:
                raise SafeImportSecurityError(f"Encrypted ZIP entry not permitted: {info.filename!r}")

            # Symlink / special file block (even on directories!)
            if _is_zip_symlink_or_special(info):
                raise ZipSymlinkError(
                    f"GATE-08-10 violation: symlink/special ZIP entry blocked: {info.filename!r}"
                )

            # Raw path traversal / drive / ADS / control-char block
            norm = _validate_and_normalize_entry_path(info.filename)

            if info.is_dir():
                continue

            # Case-insensitive duplicate normalized path block (Windows FS + parser-differential guard)
            low_norm = norm.lower()
            if low_norm in seen_paths_lower:
                raise ZipDuplicateEntryError(f"Duplicate/case-colliding ZIP entry path blocked: {norm!r}")
            seen_paths_lower.add(low_norm)

            remaining = max_total_uncompressed_bytes - total_read_bytes
            try:
                raw_bytes = _stream_read_zip_entry(
                    zf,
                    info,
                    max_single_file_bytes=max_single_file_bytes,
                    remaining_total_bytes=remaining,
                    max_compression_ratio=max_compression_ratio,
                    min_bytes_for_ratio_check=min_bytes_for_ratio_check,
                )
            except SafeImportSecurityError:
                raise
            except (zipfile.BadZipFile, zlib.error, RuntimeError) as exc:
                raise SafeImportSecurityError(f"Failed decompressing ZIP entry {norm!r}: {exc}") from exc
            total_read_bytes += len(raw_bytes)

            if norm == "manifest.json":
                manifest_bytes = raw_bytes
                continue

            all_non_manifest[norm] = raw_bytes

            if is_allowlisted_result_path(norm):
                # Double-check resolved extraction path cannot escape out_dir
                dest_probe = (out_dir / norm).resolve()
                try:
                    dest_probe.relative_to(out_dir)
                except ValueError as exc:
                    raise ZipPathTraversalError(
                        f"Resolved destination escaped extraction root: {norm!r}"
                    ) from exc
                staged_allowlisted[norm] = raw_bytes
            else:
                if strict_allowlist:
                    raise DisallowedEntryError(
                        f"GATE-08-10 allowlist violation: entry '{norm}' is outside "
                        f"prefixes={ALLOWED_RESULT_PREFIXES} and suffixes={ALLOWED_RESULT_SUFFIXES}"
                    )
                skipped.append((norm, "outside_result_allowlist"))

    # Manifest SHA-256 integrity verification (before writing any files!)
    manifest_verified = False
    manifest_body_sha: Optional[str] = None
    manifest_state_sha: Optional[str] = None
    if manifest_bytes is None:
        if require_manifest:
            raise ManifestIntegrityError(
                "GATE-08-10 violation: missing required 'manifest.json' in 3D results archive"
            )
    else:
        manifest_body_sha, manifest_state_sha = _verify_manifest_integrity(
            manifest_bytes,
            all_non_manifest,
            expected_state_sha256=expected_state_sha256,
            schema_version="2.0.0" if v2_jobs is not None else JOB_BUNDLE_SCHEMA_VERSION,
        )
        if v2_jobs is not None:
            from .result_manifest_v2 import validate_results
            try:
                job_id = validate_results(manifest_bytes, all_non_manifest, v2_jobs)
            except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as exc:
                raise ManifestIntegrityError(f"Invalid V2 result: {exc}") from exc
        manifest_verified = True

    if not staged_allowlisted:
        raise SafeImportSecurityError(
            f"Archive {zp.name} contained zero verified allowlisted 3D result files"
        )

    # Pre-flight Phase 1 check: verify ZERO existing symlink/junction components for EVERY staged file
    # BEFORE creating out_dir or writing a single byte (guarantees strict two-phase atomicity!).
    for rel in sorted(staged_allowlisted.keys()):
        _assert_no_symlink_components(out_dir, Path(rel))

    # =========================================================================
    # PHASE 2: Atomic write of strictly verified allowlisted files ONLY
    # =========================================================================
    out_dir.mkdir(parents=True, exist_ok=v2_jobs is None)
    file_hashes: Dict[str, str] = {}
    extracted_list: List[str] = []
    total_written = 0

    for rel in sorted(staged_allowlisted.keys()):
        rel_p = Path(rel)
        _assert_no_symlink_components(out_dir, rel_p)
        dest = (out_dir / rel_p).resolve()
        try:
            dest.relative_to(out_dir)
        except ValueError as exc:
            raise ZipPathTraversalError(f"Post-check escape blocked for {rel!r}") from exc
        dest.parent.mkdir(parents=True, exist_ok=True)
        raw = staged_allowlisted[rel]
        dest.write_bytes(raw)
        file_hashes[rel] = hashlib.sha256(raw).hexdigest()
        extracted_list.append(rel)
        total_written += len(raw)

    result = SafeImportResult(
        zip_path=zp,
        zip_sha256=zip_sha,
        extract_dir=out_dir,
        extracted_files=tuple(extracted_list),
        skipped_entries=tuple(skipped),
        file_sha256=MappingProxyType(file_hashes),
        manifest_verified=manifest_verified,
        manifest_body_sha256=manifest_body_sha,
        manifest_state_sha256=manifest_state_sha,
        total_extracted_bytes=total_written,
        job_id=job_id, evidence_kind="job_v2" if job_id else "legacy_evidence",
    )

    if audit_ledger is not None:
        audit_ledger.record(
            "REMOTE_3D_RESULTS_IMPORTED",
            {
                "zip_name": zp.name,
                "zip_sha256": zip_sha,
                "manifest_verified": manifest_verified,
                "manifest_body_sha256": manifest_body_sha,
                "extracted_count": len(extracted_list),
                "extracted_files": extracted_list,
                "skipped_count": len(skipped),
                "total_extracted_bytes": total_written,
            },
            actor="safe_results_importer",
            state_sha256=state_sha256_for_ledger or manifest_state_sha,
        )

    return result
