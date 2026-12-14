"""Local page-level SQLite FTS5 search, SHA-256-verified page reader, and PNG renderer for jet_engine papers."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path
from urllib.parse import unquote

import pymupdf

ROOT_DEFAULT = Path(__file__).resolve().parents[1]
DB_REL = '_research_index/fulltext.sqlite'
INDEX_REL = '_research_index/bang-chung.md'


def sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def parse_evidence_metadata(root: Path):
    """Parse optional bang-chung.md for paper_id, category, verification, and expected sha256."""
    idx_path = root / INDEX_REL
    if not idx_path.exists():
        return {}
    by_id = {}
    hashes = {}
    section = None
    for line in idx_path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('## '):
            section = line[3:].strip()
            continue
        if section == 'Bảng bằng chứng':
            m = re.match(r'^\|\s*(\d{3,})\s*\u00b7\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|', line)
            if m:
                pid = m.group(1)
                links = re.findall(r'\]\(\.\./([^\s#)]+)#page=[1-9]\d*\)', line)
                if links:
                    rel = unquote(links[0])
                    by_id[pid] = {
                        'id': pid,
                        'title': m.group(2).strip(),
                        'category': m.group(3).strip(),
                        'verification': m.group(5).strip(),
                        'rel_path': rel,
                    }
        elif section == 'Dấu vân tay PDF của phiên bản này':
            dm = re.fullmatch(r'\|\s*(\d{3,})\s*\|\s*`([\da-f]{64})`\s*\|', line.strip())
            if dm:
                hashes[dm.group(1)] = dm.group(2)
    by_rel = {}
    for pid, row in by_id.items():
        row['expected_sha256'] = hashes.get(pid, '')
        by_rel[row['rel_path']] = row
    return by_rel


def init_db(conn: sqlite3.Connection):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS papers (
            rel_path TEXT PRIMARY KEY,
            paper_id TEXT,
            title TEXT,
            category TEXT,
            verification TEXT,
            sha256 TEXT NOT NULL,
            page_count INTEGER NOT NULL,
            total_chars INTEGER NOT NULL,
            avg_chars_per_page REAL NOT NULL,
            low_text_flag INTEGER NOT NULL,
            toc_json TEXT
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
            rel_path UNINDEXED,
            paper_id UNINDEXED,
            category UNINDEXED,
            page_num UNINDEXED,
            text,
            tokenize='porter unicode61'
        );
        """
    )


def is_junction(path: Path) -> bool:
    if hasattr(os.path, 'isjunction'):
        return os.path.isjunction(path)
    try:
        st = os.lstat(path)
        tag = getattr(st, 'st_reparse_tag', 0)
        mount_tag = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0)
        return bool(mount_tag and tag == mount_tag)
    except OSError:
        return False


def scan_pdfs(root: Path):
    found = {}
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs
            if d != '_research_index'
            and not (Path(directory) / d).is_symlink()
            and not is_junction(Path(directory) / d)
        )
        for name in sorted(names):
            p = Path(directory) / name
            if p.suffix.lower() == '.pdf' and not p.is_symlink():
                rel = p.relative_to(root).as_posix()
                found[rel] = p
    return found


def build_or_update(root: Path, force_rebuild: bool = False):
    db_path = root / DB_REL
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    init_db(conn)
    if force_rebuild:
        conn.execute('DELETE FROM pages_fts')
        conn.execute('DELETE FROM papers')
        conn.commit()

    ev_meta = parse_evidence_metadata(root)
    existing = {
        row[0]: {'sha256': row[1], 'paper_id': row[2], 'title': row[3], 'category': row[4], 'verification': row[5]}
        for row in conn.execute('SELECT rel_path, sha256, paper_id, title, category, verification FROM papers')
    }
    pdfs = scan_pdfs(root)

    # Remove records for deleted/moved files
    removed = 0
    for rel in list(existing.keys()):
        if rel not in pdfs:
            conn.execute('DELETE FROM pages_fts WHERE rel_path = ?', (rel,))
            conn.execute('DELETE FROM papers WHERE rel_path = ?', (rel,))
            removed += 1

    indexed_new, meta_updated, unchanged = 0, 0, 0
    for rel, path in sorted(pdfs.items()):
        digest = sha256_file(path)
        m = ev_meta.get(rel, {})
        pid = m.get('id', '')
        title = m.get('title', path.stem)
        cat = m.get('category', rel.split('/')[0][:2] if '/' in rel else '')
        verif = m.get('verification', '')

        if rel in existing and existing[rel]['sha256'] == digest:
            # Update metadata columns only if bang-chung.md changed
            if (existing[rel]['paper_id'], existing[rel]['title'], existing[rel]['category'], existing[rel]['verification']) != (pid, title, cat, verif):
                conn.execute(
                    'UPDATE papers SET paper_id=?, title=?, category=?, verification=? WHERE rel_path=?',
                    (pid, title, cat, verif, rel),
                )
                conn.execute(
                    'UPDATE pages_fts SET paper_id=?, category=? WHERE rel_path=?',
                    (pid, cat, rel),
                )
                meta_updated += 1
            else:
                unchanged += 1
            continue

        # Extract all pages via PyMuPDF
        doc = pymupdf.open(path)
        page_count = len(doc)
        toc = doc.get_toc(simple=True)[:40]
        conn.execute('DELETE FROM pages_fts WHERE rel_path = ?', (rel,))
        total_chars = 0
        rows = []
        for idx in range(page_count):
            txt = doc[idx].get_text('text') or ''
            # Normalize excessive whitespace while keeping line breaks readable
            txt_clean = re.sub(r'[ \t]+', ' ', txt).strip()
            total_chars += len(txt_clean)
            rows.append((rel, pid, cat, idx + 1, txt_clean))
        doc.close()

        avg_chars = round(total_chars / max(page_count, 1), 1)
        low_text = 1 if avg_chars < 120.0 else 0
        conn.executemany(
            'INSERT INTO pages_fts (rel_path, paper_id, category, page_num, text) VALUES (?, ?, ?, ?, ?)',
            rows,
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO papers
            (rel_path, paper_id, title, category, verification, sha256, page_count, total_chars, avg_chars_per_page, low_text_flag, toc_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rel, pid, title, cat, verif, digest, page_count, total_chars, avg_chars, low_text, json.dumps(toc, ensure_ascii=False)),
        )
        conn.commit()
        indexed_new += 1

    conn.commit()
    stats = get_stats(conn)
    conn.close()
    print(json.dumps({
        'action': 'rebuild' if force_rebuild else 'update',
        'indexed_new': indexed_new,
        'meta_updated': meta_updated,
        'unchanged': unchanged,
        'removed': removed,
        **stats,
    }, indent=2, ensure_ascii=False))


def get_stats(conn: sqlite3.Connection):
    total_papers, total_pages, total_chars, low_cnt = conn.execute(
        'SELECT COUNT(*), COALESCE(SUM(page_count),0), COALESCE(SUM(total_chars),0), COALESCE(SUM(low_text_flag),0) FROM papers'
    ).fetchone()
    low_list = [
        {'paper_id': r[0], 'rel_path': r[1], 'pages': r[2], 'avg_chars': r[3]}
        for r in conn.execute(
            'SELECT paper_id, rel_path, page_count, avg_chars_per_page FROM papers WHERE low_text_flag = 1 ORDER BY rel_path'
        )
    ]
    return {
        'total_papers': total_papers,
        'total_pages': total_pages,
        'total_chars': total_chars,
        'low_text_ocr_count': low_cnt,
        'low_text_ocr_papers': low_list,
    }


def resolve_paper(root: Path, conn: sqlite3.Connection, selector: str):
    sel = selector.lstrip('#').strip()
    row = conn.execute(
        'SELECT rel_path, paper_id, title, sha256, page_count FROM papers WHERE paper_id = ? OR rel_path = ?',
        (sel.zfill(3) if sel.isdigit() else sel, sel),
    ).fetchone()
    if not row:
        # Substring fallback on filename
        rows = conn.execute(
            'SELECT rel_path, paper_id, title, sha256, page_count FROM papers WHERE rel_path LIKE ? LIMIT 5',
            (f'%{sel}%',),
        ).fetchall()
        if len(rows) == 1:
            row = rows[0]
        elif len(rows) > 1:
            raise ValueError(f'Ambiguous selector "{selector}": {[r[0] for r in rows]}')
        else:
            raise ValueError(f'Paper not found in index: "{selector}"')
    return {'rel_path': row[0], 'paper_id': row[1], 'title': row[2], 'indexed_sha256': row[3], 'page_count': row[4]}


def sanitize_fts5_query(query: str) -> str:
    """Quote unquoted hyphenated tokens (e.g., TDI-J85, J402-CA-400, Larson-Miller) so FTS5 does not parse '-' as column/NOT."""
    parts = re.split(r'("[^"]*")', query)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(
            r'(?<![A-Za-z0-9_"-])([A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+)(?![A-Za-z0-9_"-])',
            r'"\1"',
            parts[i],
        )
    return ''.join(parts)


def run_query(root: Path, query: str, cat: str = None, paper_id: str = None, limit: int = 15):
    conn = sqlite3.connect(root / DB_REL)
    fts_query = sanitize_fts5_query(query)
    clauses = ['pages_fts MATCH ?']
    params = [fts_query]
    if cat:
        clauses.append('(p.category LIKE ? OR p.rel_path LIKE ?)')
        c2 = cat.zfill(2) if cat.isdigit() else cat
        params.extend([f'%{c2}%', f'{c2}_%'])
    if paper_id:
        pid = paper_id.lstrip('#').zfill(3) if paper_id.lstrip('#').isdigit() else paper_id
        clauses.append('p.paper_id = ?')
        params.append(pid)

    sql = f"""
        SELECT f.paper_id, f.rel_path, p.category, p.verification, f.page_num,
               snippet(pages_fts, 4, '[', ']', ' ... ', 28) AS snip,
               bm25(pages_fts) AS rank
        FROM pages_fts f
        JOIN papers p ON p.rel_path = f.rel_path
        WHERE {' AND '.join(clauses)}
        ORDER BY rank
        LIMIT ?
    """
    params.append(limit)
    results = []
    for r in conn.execute(sql, params):
        results.append({
            'id': r[0],
            'rel_path': r[1],
            'category': r[2],
            'verification': r[3],
            'page': r[4],
            'snippet': ' '.join((r[5] or '').split()),
            'bm25': round(r[6], 3),
        })
    conn.close()
    print(json.dumps({'query': query, 'count': len(results), 'hits': results}, indent=2, ensure_ascii=False))


def read_page(root: Path, selector: str, page_num: int):
    conn = sqlite3.connect(root / DB_REL)
    info = resolve_paper(root, conn, selector)
    conn.close()
    pdf_path = root / info['rel_path']
    cur_sha = sha256_file(pdf_path)
    ev = parse_evidence_metadata(root).get(info['rel_path'], {})
    exp_sha = ev.get('expected_sha256') or info['indexed_sha256']
    doc = pymupdf.open(pdf_path)
    if page_num < 1 or page_num > len(doc):
        doc.close()
        raise ValueError(f'Page {page_num} out of range 1..{len(doc)}')
    text = doc[page_num - 1].get_text('text') or ''
    doc.close()
    print(f"=== #{info['paper_id']} | {info['rel_path']} | Page {page_num}/{info['page_count']} ===")
    print(f"SHA-256: {cur_sha} ({'MATCH' if cur_sha == exp_sha else 'MISMATCH!'})")
    print('-' * 72)
    print(text.strip())


def render_page(root: Path, selector: str, page_num: int, out_path: Path = None, dpi: int = 150):
    conn = sqlite3.connect(root / DB_REL)
    info = resolve_paper(root, conn, selector)
    conn.close()
    pdf_path = root / info['rel_path']
    doc = pymupdf.open(pdf_path)
    if page_num < 1 or page_num > len(doc):
        doc.close()
        raise ValueError(f'Page {page_num} out of range 1..{len(doc)}')
    pix = doc[page_num - 1].get_pixmap(dpi=dpi)
    if out_path is None:
        dbg_dir = root.parent / 'debug_output' / 'pdf_renders'
        dbg_dir.mkdir(parents=True, exist_ok=True)
        tag = info['paper_id'] or Path(info['rel_path']).stem[:30]
        out_path = dbg_dir / f'p{tag}_page{page_num}.png'
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(str(out_path))
    doc.close()
    print(json.dumps({
        'rendered': str(out_path),
        'paper_id': info['paper_id'],
        'rel_path': info['rel_path'],
        'page': page_num,
        'width': pix.width,
        'height': pix.height,
        'dpi': dpi,
    }, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT_DEFAULT)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--build', action='store_true', help='Full rebuild of fulltext.sqlite')
    group.add_argument('--update', action='store_true', help='Incremental update of fulltext.sqlite')
    group.add_argument('--stats', action='store_true', help='Show index health statistics')
    group.add_argument('--query', nargs='+', help='FTS5 search query (e.g. vaneless gap OR clearance)')
    group.add_argument('--page', nargs=2, metavar=('ID_OR_PATH', 'PAGE'), help='Print verified text of a PDF page (1-indexed)')
    group.add_argument('--render', nargs=2, metavar=('ID_OR_PATH', 'PAGE'), help='Render a PDF page to PNG for visual inspection')
    parser.add_argument('--cat', help='Filter query by category code (e.g. 02, 08, 10)')
    parser.add_argument('--id', help='Filter query by paper ID (e.g. 005)')
    parser.add_argument('--limit', type=int, default=15)
    parser.add_argument('--out', type=Path, help='Output PNG path for --render')
    parser.add_argument('--dpi', type=int, default=150)
    args = parser.parse_args()

    try:
        root = args.root.resolve(strict=True)
        if args.build:
            build_or_update(root, force_rebuild=True)
        elif args.update:
            build_or_update(root, force_rebuild=False)
        elif args.stats:
            conn = sqlite3.connect(root / DB_REL)
            print(json.dumps(get_stats(conn), indent=2, ensure_ascii=False))
            conn.close()
        elif args.query:
            run_query(root, ' '.join(args.query), cat=args.cat, paper_id=args.id, limit=args.limit)
        elif args.page:
            read_page(root, args.page[0], int(args.page[1]))
        elif args.render:
            render_page(root, args.render[0], int(args.render[1]), out_path=args.out, dpi=args.dpi)
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
