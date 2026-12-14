"""Safe Importer for JE-180 Cloud / Colab 3D Solver Results (`je180_cloud_results.zip`).

Extracts ONLY allowlisted solver result files (`cad/step/*`, `fea/*.json|csv`, `cfd/*.json|csv`),
blocks any path traversal or source-code overwrite, and immediately invokes
`cfd/validate_solver_contracts.py` to update deterministic 3D gate verdicts!

Usage on Windows PC:
    python -X utf8 cloud/import_cloud_results.py path/to/je180_cloud_results.zip
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

from cfd.validate_solver_contracts import validate_templates_and_gates

ALLOWED_PREFIXES = ("cad/step/", "fea/", "cfd/")
ALLOWED_SUFFIXES = (".step", ".stp", ".json", ".csv")


def import_results(zip_path: Path, root: Path = Path(".")) -> int:
    if not zip_path.exists():
        print(f"ERROR: Result archive not found: {zip_path}")
        return 1

    root_resolved = root.resolve()
    extracted = []
    skipped = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename.replace("\\", "/").lstrip("/")
            if ".." in Path(rel).parts:
                skipped.append((rel, "path_traversal_blocked"))
                continue
            if not rel.startswith(ALLOWED_PREFIXES) or not rel.lower().endswith(ALLOWED_SUFFIXES):
                skipped.append((rel, "outside_result_allowlist"))
                continue
            dest = (root_resolved / rel).resolve()
            if not str(dest).startswith(str(root_resolved)):
                skipped.append((rel, "escape_blocked"))
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(info.filename))
            extracted.append(rel)

    print(f"Imported {len(extracted)} verified 3D result files from {zip_path.name}:")
    for f in extracted:
        print(f"  + {f}")
    if skipped:
        print(f"Skipped {len(skipped)} non-result entries:")
        for f, why in skipped:
            print(f"  - {f} ({why})")

    print("\nRunning deterministic contract audit on imported 3D results...")
    rep = validate_templates_and_gates(root_resolved)
    print(f"=== Updated 3D Gate Verdicts (PASSED={rep['passed_3d_gate_count']}, PENDING={rep['pending_3d_gate_count']}) ===")
    for gk, gv in rep["live_3d_solver_gates"].items():
        print(f"  {gk:32s}: {gv['status']}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -X utf8 cloud/import_cloud_results.py <path_to_je180_cloud_results.zip>")
        sys.exit(2)
    root_dir = Path(__file__).resolve().parents[1]
    sys.exit(import_results(Path(sys.argv[1]), root_dir))
