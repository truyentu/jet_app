"""100% Local SQLite FTS5 RAG with `bang-chung.md` SHA-256 Verification (`GATE-08-08`, `EQ-08-14`).

Enforces `docs/software_specs/08_software_arch_llm_mdo_spec.md` & `schemas/08_software_arch_llm_mdo.yaml`:
  - `llm_rag_backend_local_only == True`: Opens `papers/_research_index/fulltext.sqlite` strictly
    in SQLite read-only URI mode (`?mode=ro`) — zero modifications or WAL writes inside `papers/`.
  - `llm_web_search_enabled == False`: Permanently disables open-web search (`#078` Fig. 15 p.24:
    open-web RAG collapses Cohen kappa `0.454 -> 0.109`, while Ontology + Local RAG reaches `0.660`).
  - Hard-blocks prohibited sources:
      * `#032` (METU English Language Teaching thesis mislabeled as ECU — 100% quarantined)
      * `#099` (Zhou 2026 7x area contradiction — banned from sizing, gates, surrogates)
      * `#072` (NASA 10/REF Mars fixed-wing landing ideation pilot — strictly blocked for ALL
        turbojet aero/thermo/combustor/turbine/structural/material/sizing queries; allowed ONLY
        when `allow_governance_072=True` on pure HITL ideation-governance queries)
  - Verifies 100% SHA-256 parity between `fulltext.sqlite` / PDF files on disk and the
    authoritative SHA-256 table in `papers/_research_index/bang-chung.md`.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
from urllib.parse import quote, unquote

from turbojet_studio.core.master_graph_loader import default_repo_root

# Immutable GATE-08-08 architectural locks
RAG_BACKEND_LOCAL_ONLY: bool = True
WEB_SEARCH_ENABLED: bool = False
COHEN_KAPPA_MIN_TARGET: float = 0.60

PROHIBITED_PAPER_IDS: frozenset[str] = frozenset({"032", "099"})
GOVERNANCE_ONLY_PAPER_IDS: frozenset[str] = frozenset({"072"})

# Authoritative subsystem -> papers/ folder categories mapping (schemas/01..08.yaml primary_categories)
SUBSYSTEM_TO_PAPER_CATEGORIES: Mapping[str, Tuple[str, ...]] = {
    "01_cycle_thermo_cht": ("01",),
    "02_compressor_diffuser": ("02",),
    "03_combustor_injection": ("03",),
    "04_turbine_hot_section": ("04",),
    "05_fea_rotordynamics": ("05",),
    "06_inlet_nozzle_control": ("06", "07"),
    "07_dfam_mfg_qa": ("08", "11"),
    "08_software_arch_llm_mdo": ("09", "10"),
}

# Engineering/sizing keywords that strictly prohibit #072 (Mars landing pilot has 0 turbojet data)
_AERO_ENGINEERING_KEYWORDS: Tuple[str, ...] = (
    "aero",
    "aerodynamic",
    "compressor",
    "impeller",
    "diffuser",
    "combustor",
    "combustion",
    "liner",
    "vaporizer",
    "swirler",
    "slinger",
    "turbine",
    "turbojet",
    "jet engine",
    "gas turbine",
    "propulsion",
    "ngv",
    "rotor",
    "blade",
    "nozzle",
    "s-duct",
    "inlet",
    "cycle",
    "brayton",
    "tsfc",
    "thrust",
    "surge",
    "stall",
    "pressure",
    "pressure ratio",
    "temperature",
    "mach",
    "efficiency",
    "pr_c",
    "tt4",
    "tt3",
    "in718",
    "in713",
    "mar-m247",
    "ti-6al-4v",
    "al-2618",
    "inconel",
    "titanium",
    "aluminum",
    "material",
    "alloy",
    "superalloy",
    "clearance",
    "bearing",
    "shaft",
    "disk",
    "rotordynamics",
    "campbell",
    "structural",
    "stress",
    "thermal",
    "heat transfer",
    "cfd",
    "fea",
    "su2",
    "openfoam",
    "calculix",
    "ross",
    "fadec",
    "fuel",
    "lpbf",
    "overhang",
    "roughness",
    "sizing",
    "burst",
    "creep",
    "cad",
    "step",
    "stl",
    "gd&t",
    "gdt",
    "tolerance",
    "máy nén",
    "tuốc-bin",
    "tuốc bin",
    "buồng đốt",
    "vòi phụt",
    "khí động",
    "lực đẩy",
    "khe hở",
    "kết cấu",
    "vật liệu",
    "ứng suất",
    "nhiệt độ",
)

# Ontology query expansion mapping (Vietnamese + domain concepts -> verified English PDF terms)
# Supports #078 Config D (Ontology + Local RAG -> Cohen kappa = 0.660 > 0.60)
_ONTOLOGY_SYNONYMS: Tuple[Tuple[str, str], ...] = (
    ("máy nén", "compressor impeller diffuser surge backsweep"),
    ("khí động", "aerodynamic compressor turbine diffuser Mach"),
    ("tuốc bin", "turbine rotor NGV blade alloy temperature"),
    ("tuốc-bin", "turbine rotor NGV blade alloy temperature"),
    ("buồng đốt", "combustor liner vaporizer swirler LBO pattern factor"),
    ("ổ bi", "bearing dmN lubrication hybrid ceramic"),
    ("trục", "rotor shaft critical speed rotordynamics bending"),
    ("vòi phụt", "nozzle exhaust NPR choked S-duct inlet"),
    ("in 3d", "LPBF additive manufacturing overhang roughness distortion"),
    ("chống ảo giác", "hallucination deterministic gate veto MCP citation"),
    ("ngoại suy", "Mahalanobis OOD extrapolation surrogate conformal UQ"),
    ("tối ưu", "NSGA-II MDO Pareto optimization SLSQP surrogate"),
    ("khe hở", "tip clearance radial axial shroud pinch"),
    ("nhiệt độ", "temperature Tt4 metal creep thermal"),
    ("vật liệu", "superalloy IN713C MAR-M247 Ti-6Al-4V IN718"),
)

# External OEM datasheets explicitly absent from the local 118-PDF corpus (GAP-P0-OEM12)
_OEM_GAP_P0_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\btdi[- ]?j85\b", re.IGNORECASE),
    re.compile(r"\bpbs[- ]?tj100\b", re.IGNORECASE),
    re.compile(r"\b(?:p&?w|pratt\s*&?\s*whitney)[- ]?tj150\b", re.IGNORECASE),
    re.compile(r"\btj[- ]?(?:100|150)\b", re.IGNORECASE),
    re.compile(r"\beasa\.e\.098\b", re.IGNORECASE),
)

_FTS_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "what",
        "how", "why", "can", "should", "into", "over", "about", "when", "where", "which",
        "cua", "cho", "voi", "trong", "hay", "nhu", "the", "nao", "bao", "nhieu", "khong",
        "ly", "khe", "khi", "dong", "may", "nen", "truc", "canh", "buong", "dot", "vat", "lieu",
        "của", "với", "trong", "cho", "khi", "nào", "như", "thế", "không", "được", "các",
        "trên", "dưới", "theo", "tại", "bằng", "hoặc", "những", "này", "một", "là", "có",
    }
)


class LocalRAGPolicyError(PermissionError):
    """Raised when a caller violates GATE-08-08 (web search or prohibited paper #032/#099/#072)."""


@dataclass(frozen=True, slots=True)
class EvidenceIndexEntry:
    paper_id: str
    title: str
    category: str
    verification: str
    rel_path: str
    expected_sha256: str


@dataclass(frozen=True, slots=True)
class CorpusIntegrityReport:
    """SHA-256 verification report comparing `fulltext.sqlite` (+ optional PDFs) vs `bang-chung.md`."""

    total_indexed_papers: int
    matched_count: int
    mismatched_ids: Tuple[str, ...]
    missing_from_index_ids: Tuple[str, ...]
    sha256_verified_pct: float
    checked_pdfs_on_disk: bool
    integrity_ok: bool


@dataclass(frozen=True, slots=True)
class RAGChunk:
    """Single SHA-256 verified page snippet returned from local `fulltext.sqlite`."""

    paper_id: str
    title: str
    rel_path: str
    category: str
    verification_level: str
    page: int
    snippet: str
    bm25_score: float
    sha256: str
    sha256_verified: bool
    governance_only_tag: bool = False

    def citation_label(self) -> str:
        return f"#{self.paper_id} p.{self.page}"

    def to_dict(self) -> Dict[str, object]:
        return {
            "paper_id": self.paper_id,
            "title": self.title,
            "rel_path": self.rel_path,
            "category": self.category,
            "verification_level": self.verification_level,
            "page": self.page,
            "snippet": self.snippet,
            "bm25_score": self.bm25_score,
            "sha256_prefix": self.sha256[:12],
            "sha256_verified": self.sha256_verified,
            "governance_only_tag": self.governance_only_tag,
        }


@dataclass(frozen=True, slots=True)
class RAGQueryResult:
    """Structured result of a 100% local SQLite FTS5 RAG query."""

    query: str
    fts_query_used: str
    chunks: Tuple[RAGChunk, ...]
    sha256_verified_pct: float
    integrity_ok: bool
    web_search_enabled: bool  # Always False
    local_only: bool          # Always True
    blocked_ids_enforced: Tuple[str, ...]
    insufficient_evidence: bool
    disclosure_message: str


@dataclass(frozen=True, slots=True)
class CitationVerificationReport:
    """Verification of LLM-emitted citations against local SHA-256 corpus."""

    total_citations: int
    verified_count: int
    grounding_rate_pct: float
    prohibited_citations: Tuple[str, ...]
    invalid_citations: Tuple[str, ...]
    passes_gate_08_07: bool  # >= 95% grounding and zero prohibited citations
    verified_citations: Tuple[Tuple[str, int], ...] = ()


def normalize_paper_id(raw_id: str) -> str:
    cleaned = str(raw_id).strip().lstrip("#").strip()
    return cleaned.zfill(3) if cleaned.isdigit() else cleaned


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_bang_chung_metadata(papers_root: Path) -> Dict[str, EvidenceIndexEntry]:
    """Read-only parser for `papers/_research_index/bang-chung.md` (matches `tra_cuu.py` format)."""
    idx_path = papers_root / "_research_index" / "bang-chung.md"
    if not idx_path.is_file():
        return {}

    by_id: Dict[str, Dict[str, str]] = {}
    hashes: Dict[str, str] = {}
    section: Optional[str] = None
    for line in idx_path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section == "Bảng bằng chứng":
            m = re.match(
                r"^\|\s*(\d{3,})\s*\u00b7\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|",
                line,
            )
            if m:
                pid = normalize_paper_id(m.group(1))
                links = re.findall(r"\]\(\.\./([^\s#)]+)#page=[1-9]\d*\)", line)
                if links:
                    rel = unquote(links[0])
                    by_id[pid] = {
                        "id": pid,
                        "title": m.group(2).strip(),
                        "category": m.group(3).strip(),
                        "verification": m.group(5).strip(),
                        "rel_path": rel,
                    }
        elif section == "Dấu vân tay PDF của phiên bản này":
            dm = re.fullmatch(r"\|\s*(\d{3,})\s*\|\s*`([\da-f]{64})`\s*\|", line.strip())
            if dm:
                hashes[normalize_paper_id(dm.group(1))] = dm.group(2)

    out: Dict[str, EvidenceIndexEntry] = {}
    for pid, row in by_id.items():
        out[pid] = EvidenceIndexEntry(
            paper_id=pid,
            title=row["title"],
            category=row["category"],
            verification=row["verification"],
            rel_path=row["rel_path"],
            expected_sha256=hashes.get(pid, ""),
        )
    return out


def _is_aero_or_sizing_query(text: str) -> bool:
    low = text.lower()
    return any(kw in low for kw in _AERO_ENGINEERING_KEYWORDS)


def _mentions_oem_gap_p0(text: str) -> bool:
    return any(pat.search(text) for pat in _OEM_GAP_P0_PATTERNS)


def _build_safe_fts5_queries(raw_query: str) -> List[str]:
    """Generate safe FTS5 query candidates (strict AND first, then ontology-expanded OR fallback)."""
    q = raw_query.strip()
    if not q:
        return []

    # Expand Vietnamese / ontology concepts into domain terms (#078 Config D)
    low = q.lower()
    expanded_terms: List[str] = []
    for key, syn in _ONTOLOGY_SYNONYMS:
        if key in low:
            expanded_terms.extend(syn.split())

    # Extract whole Unicode word tokens first so Vietnamese accented words are NOT fractured into
    # broken 2-letter ASCII fragments; keep pure ASCII domain tokens + ontology-expanded terms.
    raw_tokens = re.findall(r"[^\W]+(?:-[^\W]+)*", q, flags=re.UNICODE)
    clean_tokens: List[str] = []
    for tok in raw_tokens:
        if not tok.isascii() or len(tok) < 2:
            continue
        tl = tok.lower()
        if tl in _FTS_STOPWORDS:
            continue
        if tl in ("and", "or", "not", "near"):
            continue
        quoted = f'"{tok}"' if "-" in tok else tok
        if quoted not in clean_tokens:
            clean_tokens.append(quoted)

    for tok in expanded_terms:
        quoted = f'"{tok}"' if "-" in tok else tok
        if quoted not in clean_tokens:
            clean_tokens.append(quoted)

    if not clean_tokens:
        return []

    candidates: List[str] = []
    # 1. Focused AND over top technical tokens (if <= 5 tokens) for high precision
    if 1 <= len(clean_tokens) <= 5:
        candidates.append(" AND ".join(clean_tokens))
    elif len(clean_tokens) > 5:
        candidates.append(" AND ".join(clean_tokens[:4]))
    # 2. Ranked BM25 OR over up to 10 domain tokens for strong recall
    or_query = " OR ".join(clean_tokens[:10])
    if or_query not in candidates:
        candidates.append(or_query)
    return candidates


class LocalSQLiteRAG:
    """Strictly local, read-only SQLite FTS5 RAG engine verified against `bang-chung.md` SHA-256."""

    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        papers_root: Optional[Path] = None,
        db_path: Optional[Path] = None,
        bang_chung_path: Optional[Path] = None,
    ) -> None:
        self._repo_root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
        self._papers_root = Path(papers_root).resolve() if papers_root is not None else (self._repo_root / "papers")
        self._db_path = (
            Path(db_path).resolve()
            if db_path is not None
            else (self._papers_root / "_research_index" / "fulltext.sqlite")
        )
        self._bang_chung_path = (
            Path(bang_chung_path).resolve()
            if bang_chung_path is not None
            else (self._papers_root / "_research_index" / "bang-chung.md")
        )
        self._evidence_by_id: Dict[str, EvidenceIndexEntry] = self._load_evidence_index()
        self._pdf_disk_sha_cache: Dict[str, str] = {}
        self._integrity_cache: Optional[CorpusIntegrityReport] = None

    @property
    def web_search_enabled(self) -> bool:
        return WEB_SEARCH_ENABLED

    @property
    def local_only(self) -> bool:
        return RAG_BACKEND_LOCAL_ONLY

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def evidence_by_id(self) -> Mapping[str, EvidenceIndexEntry]:
        return self._evidence_by_id

    def _load_evidence_index(self) -> Dict[str, EvidenceIndexEntry]:
        if self._bang_chung_path == (self._papers_root / "_research_index" / "bang-chung.md"):
            return parse_bang_chung_metadata(self._papers_root)
        # Support custom bang-chung.md path in isolated tamper tests
        if not self._bang_chung_path.is_file():
            return {}
        fake_root = self._bang_chung_path.parents[1]
        if (fake_root / "_research_index" / "bang-chung.md") == self._bang_chung_path:
            return parse_bang_chung_metadata(fake_root)
        # Fallback direct parse
        by_id: Dict[str, Dict[str, str]] = {}
        hashes: Dict[str, str] = {}
        section: Optional[str] = None
        for line in self._bang_chung_path.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("## "):
                section = line[3:].strip()
                continue
            if section == "Bảng bằng chứng":
                m = re.match(
                    r"^\|\s*(\d{3,})\s*\u00b7\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|",
                    line,
                )
                if m:
                    pid = normalize_paper_id(m.group(1))
                    links = re.findall(r"\]\(\.\./([^\s#)]+)#page=[1-9]\d*\)", line)
                    if links:
                        by_id[pid] = {
                            "id": pid,
                            "title": m.group(2).strip(),
                            "category": m.group(3).strip(),
                            "verification": m.group(5).strip(),
                            "rel_path": unquote(links[0]),
                        }
            elif section == "Dấu vân tay PDF của phiên bản này":
                dm = re.fullmatch(r"\|\s*(\d{3,})\s*\|\s*`([\da-f]{64})`\s*\|", line.strip())
                if dm:
                    hashes[normalize_paper_id(dm.group(1))] = dm.group(2)
        return {
            pid: EvidenceIndexEntry(
                paper_id=pid,
                title=row["title"],
                category=row["category"],
                verification=row["verification"],
                rel_path=row["rel_path"],
                expected_sha256=hashes.get(pid, ""),
            )
            for pid, row in by_id.items()
        }

    def _connect_readonly(self) -> sqlite3.Connection:
        """Open SQLite strictly read-only via URI `?mode=ro` (zero writes to `papers/`)."""
        if not self._db_path.is_file():
            raise FileNotFoundError(f"Local SQLite RAG index not found: {self._db_path}")
        uri = f"file:{quote(self._db_path.as_posix(), safe='/:')}?mode=ro"
        return sqlite3.connect(uri, uri=True, check_same_thread=False)

    def verify_corpus_sha256(
        self,
        *,
        check_pdfs_on_disk: bool = False,
        use_cache: bool = True,
    ) -> CorpusIntegrityReport:
        """Verify 100% SHA-256 match between `fulltext.sqlite` and `bang-chung.md` (GATE-08-08)."""
        if use_cache and not check_pdfs_on_disk and self._integrity_cache is not None:
            return self._integrity_cache

        conn = self._connect_readonly()
        try:
            rows = conn.execute("SELECT paper_id, rel_path, sha256 FROM papers").fetchall()
        finally:
            conn.close()

        matched = 0
        mismatched: List[str] = []
        missing_ev: List[str] = []
        seen_db_ids: Set[str] = set()

        for raw_pid, rel_path, db_sha in rows:
            pid = normalize_paper_id(str(raw_pid or ""))
            if pid:
                seen_db_ids.add(pid)
            ev = self._evidence_by_id.get(pid)
            if ev is None or not ev.expected_sha256:
                missing_ev.append(pid or str(rel_path))
                continue
            ok_sha = (str(db_sha).lower() == ev.expected_sha256.lower())
            if ok_sha and check_pdfs_on_disk:
                pdf_file = self._papers_root / str(rel_path)
                if not pdf_file.is_file():
                    ok_sha = False
                else:
                    disk_sha = _sha256_file(pdf_file)
                    self._pdf_disk_sha_cache[str(rel_path)] = disk_sha
                    ok_sha = (disk_sha.lower() == ev.expected_sha256.lower())
            if ok_sha:
                matched += 1
            else:
                mismatched.append(pid or str(rel_path))

        # Bidirectional parity: detect papers registered in bang-chung.md that are missing from SQLite
        for ev_pid in self._evidence_by_id.keys():
            if ev_pid not in seen_db_ids:
                missing_ev.append(ev_pid)

        total = max(len(rows), len(self._evidence_by_id))
        pct = (100.0 * matched / total) if total > 0 else 0.0
        report = CorpusIntegrityReport(
            total_indexed_papers=total,
            matched_count=matched,
            mismatched_ids=tuple(sorted(set(mismatched))),
            missing_from_index_ids=tuple(sorted(set(missing_ev))),
            sha256_verified_pct=round(pct, 4),
            checked_pdfs_on_disk=check_pdfs_on_disk,
            integrity_ok=(total > 0 and matched == total and not mismatched and not missing_ev),
        )
        if not check_pdfs_on_disk:
            self._integrity_cache = report
        return report

    def _verify_single_paper_sha256(
        self,
        paper_id: str,
        rel_path: str,
        db_sha: str,
        *,
        check_disk: bool = True,
    ) -> bool:
        ev = self._evidence_by_id.get(paper_id)
        if ev is None or not ev.expected_sha256:
            return False
        if str(db_sha).lower() != ev.expected_sha256.lower():
            return False
        if check_disk:
            pdf_file = self._papers_root / rel_path
            if not pdf_file.is_file():
                # Fail-closed: missing PDF file on disk cannot be certified SHA-256 verified
                return False
            cached = self._pdf_disk_sha_cache.get(rel_path)
            if cached is None:
                cached = _sha256_file(pdf_file)
                self._pdf_disk_sha_cache[rel_path] = cached
            return cached.lower() == ev.expected_sha256.lower()
        return True

    @staticmethod
    def _resolve_category_codes(
        category: Optional[str | Sequence[str]],
    ) -> Tuple[str, ...]:
        if category is None:
            return ()
        if isinstance(category, str):
            raw = category.strip()
            if not raw:
                return ()
            if raw in SUBSYSTEM_TO_PAPER_CATEGORIES:
                return SUBSYSTEM_TO_PAPER_CATEGORIES[raw]
            return (raw.zfill(2) if raw.isdigit() else raw,)
        codes: List[str] = []
        for item in category:
            s = str(item).strip()
            if not s:
                continue
            if s in SUBSYSTEM_TO_PAPER_CATEGORIES:
                for c in SUBSYSTEM_TO_PAPER_CATEGORIES[s]:
                    if c not in codes:
                        codes.append(c)
            else:
                c = s.zfill(2) if s.isdigit() else s
                if c not in codes:
                    codes.append(c)
        return tuple(codes)

    def query(
        self,
        query_text: str,
        *,
        category: Optional[str | Sequence[str]] = None,
        paper_id: Optional[str] = None,
        top_k: int = 8,
        web_search: bool = False,
        allow_governance_072: bool = False,
        verify_returned_pdfs_on_disk: bool = True,
    ) -> RAGQueryResult:
        """Query local `fulltext.sqlite` with hard policy blocks (#032, #099, #072 aero, 0 web)."""
        if web_search:
            raise LocalRAGPolicyError(
                "GATE-08-08 hard block: open-web search RAG is permanently disabled "
                "(#078 Fig.15 p.24: web search collapses Cohen kappa 0.454 -> 0.109)."
            )

        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1 or top_k > 25:
            raise ValueError(f"top_k must lie in [1, 25], got {top_k!r}")

        cat_codes = self._resolve_category_codes(category)
        eng_only_cats = bool(cat_codes) and ("10" not in cat_codes) and any(
            c in {"01", "02", "03", "04", "05", "06", "07", "08", "09"} for c in cat_codes
        )
        is_eng_query = _is_aero_or_sizing_query(query_text) or eng_only_cats
        block_072 = (not allow_governance_072) or is_eng_query
        blocked_set: Set[str] = set(PROHIBITED_PAPER_IDS)
        if block_072:
            blocked_set.update(GOVERNANCE_ONLY_PAPER_IDS)
        blocked_tuple = tuple(sorted(blocked_set))

        norm_target_pid: Optional[str] = None
        if paper_id is not None and str(paper_id).strip():
            norm_target_pid = normalize_paper_id(paper_id)
            if norm_target_pid in PROHIBITED_PAPER_IDS:
                raise LocalRAGPolicyError(
                    f"GATE-08-08 hard block: paper #{norm_target_pid} is strictly prohibited "
                    "(#032 = METU ELT thesis; #099 = 7x geometric contradiction)."
                )
            if norm_target_pid in GOVERNANCE_ONLY_PAPER_IDS and block_072:
                raise LocalRAGPolicyError(
                    "GATE-08-08 hard block: paper #072 (NASA Mars-landing ideation pilot 10/REF) "
                    "contains ZERO turbojet aero/sizing data and is blocked for engineering queries."
                )

        # Always check corpus-wide SHA-256 parity against bang-chung.md (GATE-08-08)
        integrity = self.verify_corpus_sha256(check_pdfs_on_disk=False, use_cache=True)
        if not integrity.integrity_ok:
            return RAGQueryResult(
                query=query_text,
                fts_query_used="",
                chunks=(),
                sha256_verified_pct=integrity.sha256_verified_pct,
                integrity_ok=False,
                web_search_enabled=False,
                local_only=True,
                blocked_ids_enforced=blocked_tuple,
                insufficient_evidence=True,
                disclosure_message=(
                    f"RAG HALTED (GATE-08-08 / ACT-08-07): SHA-256 parity is "
                    f"{integrity.sha256_verified_pct:.2f}% (<100.0%). Mismatched IDs: "
                    f"{list(integrity.mismatched_ids)}. Web search remains disabled."
                ),
            )

        if _mentions_oem_gap_p0(query_text):
            return RAGQueryResult(
                query=query_text,
                fts_query_used="",
                chunks=(),
                sha256_verified_pct=integrity.sha256_verified_pct,
                integrity_ok=True,
                web_search_enabled=False,
                local_only=True,
                blocked_ids_enforced=blocked_tuple,
                insufficient_evidence=True,
                disclosure_message=(
                    "Chưa đủ bằng chứng trong kho / DATA_GAP_P0 (GAP-P0-OEM12): "
                    "Category 12 OEM datasheets (Kratos TDI-J85, PBS TJ100, P&W TJ150, EASA.E.098) "
                    "are absent from the verified local 118-PDF corpus. Refusing fabrication."
                ),
            )

        fts_candidates = _build_safe_fts5_queries(query_text)
        if not fts_candidates:
            return RAGQueryResult(
                query=query_text,
                fts_query_used="",
                chunks=(),
                sha256_verified_pct=integrity.sha256_verified_pct,
                integrity_ok=True,
                web_search_enabled=False,
                local_only=True,
                blocked_ids_enforced=blocked_tuple,
                insufficient_evidence=True,
                disclosure_message="Chưa đủ bằng chứng trong kho / DATA_GAP_P0 (empty or non-searchable query).",
            )

        conn = self._connect_readonly()
        hits_raw = []
        used_fts = ""
        try:
            placeholders = ",".join("?" for _ in blocked_tuple)
            for fts_q in fts_candidates:
                clauses = [
                    "pages_fts MATCH ?",
                    f"p.paper_id NOT IN ({placeholders})",
                ]
                params: List[object] = [fts_q, *blocked_tuple]
                if cat_codes:
                    cat_parts = []
                    for c2 in cat_codes:
                        cat_parts.append("(p.category LIKE ? OR p.rel_path LIKE ?)")
                        params.extend([f"%{c2}%", f"{c2}_%"])
                    clauses.append("(" + " OR ".join(cat_parts) + ")")
                if norm_target_pid is not None:
                    clauses.append("p.paper_id = ?")
                    params.append(norm_target_pid)

                sql = f"""
                    SELECT f.paper_id, p.title, f.rel_path, p.category, p.verification,
                           f.page_num, p.sha256,
                           snippet(pages_fts, 4, '[', ']', ' ... ', 28) AS snip,
                           bm25(pages_fts) AS rank
                    FROM pages_fts f
                    JOIN papers p ON p.rel_path = f.rel_path
                    WHERE {' AND '.join(clauses)}
                    ORDER BY rank
                    LIMIT ?
                """
                params.append(top_k * 2)
                try:
                    rows = conn.execute(sql, params).fetchall()
                except sqlite3.OperationalError:
                    continue
                if rows:
                    hits_raw = rows
                    used_fts = fts_q
                    break
        finally:
            conn.close()

        verified_chunks: List[RAGChunk] = []
        disk_mismatch_detected = False
        for row in hits_raw:
            pid = normalize_paper_id(str(row[0] or ""))
            # Defense-in-depth Python exclusion even after SQL WHERE filter
            if pid in PROHIBITED_PAPER_IDS or (block_072 and pid in GOVERNANCE_ONLY_PAPER_IDS):
                continue
            title = str(row[1] or "")
            rel_path = str(row[2] or "")
            cat = str(row[3] or "")
            verif = str(row[4] or "")
            page_num = int(row[5])
            db_sha = str(row[6] or "")
            snippet = " ".join(str(row[7] or "").split())
            bm25 = round(float(row[8]), 4)

            ok_sha = self._verify_single_paper_sha256(
                pid, rel_path, db_sha, check_disk=verify_returned_pdfs_on_disk
            )
            if not ok_sha:
                disk_mismatch_detected = True
                continue

            verified_chunks.append(
                RAGChunk(
                    paper_id=pid,
                    title=title,
                    rel_path=rel_path,
                    category=cat,
                    verification_level=verif,
                    page=page_num,
                    snippet=snippet,
                    bm25_score=bm25,
                    sha256=db_sha,
                    sha256_verified=True,
                    governance_only_tag=(pid in GOVERNANCE_ONLY_PAPER_IDS),
                )
            )
            if len(verified_chunks) >= top_k:
                break

        if disk_mismatch_detected:
            return RAGQueryResult(
                query=query_text,
                fts_query_used=used_fts,
                chunks=(),
                sha256_verified_pct=0.0,
                integrity_ok=False,
                web_search_enabled=False,
                local_only=True,
                blocked_ids_enforced=blocked_tuple,
                insufficient_evidence=True,
                disclosure_message=(
                    "RAG HALTED (GATE-08-08): On-disk PDF SHA-256 mismatch detected against bang-chung.md."
                ),
            )

        insuff = len(verified_chunks) == 0
        disclosure = (
            "Chưa đủ bằng chứng trong kho / DATA_GAP_P0: No verified local PDF chunks matched this query."
            if insuff
            else f"Verified {len(verified_chunks)} local SQLite FTS5 chunk(s) (SHA-256 100%, 0 web search)."
        )
        return RAGQueryResult(
            query=query_text,
            fts_query_used=used_fts,
            chunks=tuple(verified_chunks),
            sha256_verified_pct=integrity.sha256_verified_pct,
            integrity_ok=True,
            web_search_enabled=False,
            local_only=True,
            blocked_ids_enforced=blocked_tuple,
            insufficient_evidence=insuff,
            disclosure_message=disclosure,
        )

    def verify_citations(
        self,
        citations: Sequence[Mapping[str, object]],
        *,
        allow_governance_072: bool = False,
    ) -> CitationVerificationReport:
        """Audit emitted LLM citations (`paper_id`, `page`) against local verified SQLite corpus."""
        if not citations:
            return CitationVerificationReport(
                total_citations=0,
                verified_count=0,
                grounding_rate_pct=0.0,
                prohibited_citations=(),
                invalid_citations=(),
                passes_gate_08_07=False,
            )

        conn = self._connect_readonly()
        try:
            paper_meta = {
                normalize_paper_id(str(r[0])): (str(r[1]), str(r[2]), int(r[3]))
                for r in conn.execute("SELECT paper_id, rel_path, sha256, page_count FROM papers")
            }
        finally:
            conn.close()

        verified = 0
        verified_pairs: List[Tuple[str, int]] = []
        prohibited: List[str] = []
        invalid: List[str] = []

        for cit in citations:
            if not isinstance(cit, Mapping):
                invalid.append(f"malformed:{cit!r}")
                continue
            raw_pid = str(cit.get("paper_id", "")).strip()
            pid = normalize_paper_id(raw_pid)
            raw_page = cit.get("page")
            label = f"#{pid} p.{raw_page}"

            if pid in PROHIBITED_PAPER_IDS or (not allow_governance_072 and pid in GOVERNANCE_ONLY_PAPER_IDS):
                prohibited.append(label)
                continue
            if pid not in paper_meta:
                invalid.append(label)
                continue
            rel_path, db_sha, page_count = paper_meta[pid]
            if isinstance(raw_page, bool) or not isinstance(raw_page, int) or raw_page < 1 or raw_page > page_count:
                invalid.append(label)
                continue
            if not self._verify_single_paper_sha256(pid, rel_path, db_sha, check_disk=False):
                invalid.append(label)
                continue
            verified += 1
            verified_pairs.append((pid, raw_page))

        total = len(citations)
        rate = 100.0 * verified / total
        passes = (rate >= 95.0) and (len(prohibited) == 0)
        return CitationVerificationReport(
            total_citations=total,
            verified_count=verified,
            grounding_rate_pct=round(rate, 2),
            prohibited_citations=tuple(prohibited),
            invalid_citations=tuple(invalid),
            passes_gate_08_07=passes,
            verified_citations=tuple(verified_pairs),
        )
