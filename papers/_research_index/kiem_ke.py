"""Read-only audit of the jet_engine evidence index, local PDFs, SHA-256 digests, and optional NotebookLM inventory."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

INDEX = '_research_index/bang-chung.md'
EVIDENCE_SECTION = 'Bảng bằng chứng'
HASH_SECTION = 'Dấu vân tay PDF của phiên bản này'
INBOX_PREFIX = '00_inbox/'


def load_index(root: Path):
    index_path = root / INDEX
    if not index_path.exists():
        raise ValueError(f'Missing evidence index: {index_path}')
    paths, hashes = {}, {}
    section = None
    for line in index_path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('## '):
            section = line[3:].strip()
            continue
        if section == EVIDENCE_SECTION:
            paper = re.match(r'^\|\s*(\d{3,})\s*\u00b7', line)
            if paper:
                paper_id = paper[1]
                links = re.findall(r'\]\(\.\./([^\s#)]+)#page=[1-9]\d*\)', line)
                targets = {unquote(link, errors='strict') for link in links}
                if paper_id in paths or len(targets) != 1:
                    raise ValueError(f'Invalid links or duplicate index row: #{paper_id} (targets={targets})')
                name = targets.pop()
                if (
                    PureWindowsPath(name).anchor
                    or '\\' in name
                    or any(part in ('', '.', '..') for part in name.split('/'))
                    or not name.lower().endswith('.pdf')
                ):
                    raise ValueError(f'Invalid relative PDF path: #{paper_id} -> {name}')
                paths[paper_id] = name
            elif re.match(r'^\|\s*\d+', line):
                raise ValueError(f'Unrecognized numeric evidence row: {line[:48]}')
        elif section == HASH_SECTION:
            digest = re.fullmatch(r'\|\s*(\d{3,})\s*\|\s*`([\da-f]{64})`\s*\|', line.strip())
            if digest:
                if digest[1] in hashes:
                    raise ValueError(f'Duplicate hash row: #{digest[1]}')
                hashes[digest[1]] = digest[2]
            elif re.match(r'^\|\s*\d+', line):
                raise ValueError(f'Unrecognized numeric hash row: {line[:48]}')
    if not paths or paths.keys() != hashes.keys() or len(set(paths.values())) != len(paths):
        missing_h = sorted(set(paths) - set(hashes))
        extra_h = sorted(set(hashes) - set(paths))
        raise ValueError(
            f'Incomplete or inconsistent index rows/paths/SHA-256 '
            f'(rows={len(paths)}, unique_paths={len(set(paths.values()))}, missing_hash={missing_h[:5]}, extra_hash={extra_h[:5]})'
        )
    return {name: {'id': paper_id, 'path': name, 'sha256': hashes[paper_id]} for paper_id, name in paths.items()}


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


def scan(root: Path):
    def fail(error):
        raise error

    files = {}
    for directory, dirs, names in os.walk(root, onerror=fail):
        dirs[:] = sorted(
            name
            for name in dirs
            if name != '_research_index'
            and not (Path(directory) / name).is_symlink()
            and not is_junction(Path(directory) / name)
        )
        for name in sorted(names):
            path = Path(directory) / name
            if path.suffix.lower() == '.pdf' and not path.is_symlink():
                with path.open('rb') as stream:
                    files[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return files


def group(pairs):
    result = defaultdict(list)
    for key, item in pairs:
        result[key].append(item)
    return result


def compare_files(baseline, files):
    by_old = group((row['sha256'], name) for name, row in baseline.items())
    by_new = group((digest, name) for name, digest in files.items())
    missing, added = set(baseline) - files.keys(), set(files) - baseline.keys()
    unchanged = 0
    changed, renamed, ambiguous = [], [], []

    for name in sorted(baseline.keys() & files.keys()):
        if baseline[name]['sha256'] == files[name]:
            unchanged += 1
        else:
            changed.append({**baseline[name], 'current_sha256': files[name]})

    for digest in sorted(by_old.keys() & by_new.keys()):
        old = sorted(missing.intersection(by_old[digest]))
        new = sorted(added.intersection(by_new[digest]))
        if not old or not new:
            continue
        if len(by_old[digest]) == len(by_new[digest]) == 1:
            renamed.append({**baseline[old[0]], 'to': new[0]})
        else:
            ambiguous.append({'sha256': digest, 'missing': [baseline[name] for name in old], 'new': new})
        missing.difference_update(old)
        added.difference_update(new)

    inbox_new = sorted(p for p in added if p.startswith(INBOX_PREFIX))
    new_outside_inbox = sorted(p for p in added if not p.startswith(INBOX_PREFIX))

    # Flag inbox files that duplicate an already-indexed SHA-256
    inbox_duplicates = []
    for p in inbox_new:
        dig = files[p]
        if dig in by_old:
            inbox_duplicates.append({'inbox_path': p, 'sha256': dig, 'existing': [baseline[x] for x in by_old[dig]]})

    next_id_num = max((int(row['id']) for row in baseline.values()), default=0) + 1
    return {
        'indexed': len(baseline),
        'pdf_count': len(files),
        'unchanged_count': unchanged,
        'next_id': f'{next_id_num:03d}',
        'changed': changed,
        'renamed': renamed,
        'inbox_new': inbox_new,
        'inbox_duplicates_of_indexed': inbox_duplicates,
        'new_outside_inbox': new_outside_inbox,
        'missing': [baseline[name] for name in sorted(missing)],
        'ambiguous_moves': ambiguous,
        'duplicate_content': [
            {'sha256': digest, 'paths': sorted(names)}
            for digest, names in sorted(by_new.items())
            if len(names) > 1
        ],
    }


def source_list(payload, expected_notebook=None):
    if isinstance(payload, dict) and set(payload) == {'value'}:
        payload = payload['value']
    if not isinstance(payload, dict) or payload.get('status', 'success') != 'success':
        raise ValueError('Not a successful inventory')
    meta = payload.get('notebook', payload)
    if expected_notebook and (not isinstance(meta, dict) or meta.get('id', meta.get('notebook_id')) != expected_notebook):
        raise ValueError('Wrong or absent notebook ID')
    sources = payload.get('sources')
    count = meta.get('source_count') if isinstance(meta, dict) else None
    if type(count) is not int or not isinstance(sources, list) or len(sources) != count:
        raise ValueError('Incomplete source list or count')
    seen = set()
    for source in sources:
        if (
            not isinstance(source, dict)
            or not all(isinstance(source.get(key), str) and source[key].strip() for key in ('id', 'title'))
            or source['id'] in seen
        ):
            raise ValueError('Missing source ID/title or duplicate source ID')
        seen.add(source['id'])
    return [{'id': row['id'], 'title': row['title']} for row in sources]


def title_key(title):
    name = unicodedata.normalize('NFC', title).strip().casefold().removesuffix('.pdf')
    return ' '.join(name.split())


def compare_titles(files, sources, details):
    local = group((title_key(Path(name).name), name) for name in sorted(files))
    remote = group((title_key(row['title']), row) for row in sources)
    matched, ambiguous, only_local, only_online = [], [], [], []
    for key in sorted(local.keys() | remote.keys()):
        paths, rows = local.get(key, []), remote.get(key, [])
        if not paths:
            only_online.extend(rows)
        elif not rows:
            only_local.extend(paths)
        elif len(paths) == len(rows) == 1:
            matched.append({'path': paths[0], **rows[0]})
        else:
            ambiguous.append({'paths': paths, 'sources': rows})
    report = {
        'status': 'titles_only',
        'source_count': len(sources),
        'title_match_count': len(matched),
        'local_unmatched': only_local,
        'notebook_unmatched': only_online,
        'ambiguous_titles': ambiguous,
    }
    if details:
        report['matches'] = matched
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--notebook', help='Optional NotebookLM JSON output from a UTF-8 file or - for stdin')
    parser.add_argument('--notebook-id', help='Expected NotebookLM ID when --notebook is supplied')
    parser.add_argument('--details', action='store_true', help='Include matching title pairs and source IDs')
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        baseline = load_index(root)
        files = scan(root)
        report = {
            'local': compare_files(baseline, files),
            'notebook': {'status': 'local_only', 'reason': 'No NotebookLM inventory supplied (local-first mode)'},
        }
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        return 1
    code = 0
    if args.notebook is not None:
        try:
            raw = sys.stdin.buffer.read() if args.notebook == '-' else Path(args.notebook).read_bytes()
            report['notebook'] = compare_titles(
                files, source_list(json.loads(raw.decode('utf-8-sig')), args.notebook_id), args.details
            )
        except (OSError, ValueError) as error:
            report['notebook'] = {'status': 'unknown', 'reason': str(error)}
            code = 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())
