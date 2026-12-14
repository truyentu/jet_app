"""JE-180 Cloud Bundle Packager & Results Collector (Method 2A).

Two modes:
  1. Default (run on Windows PC):
       python -X utf8 cloud/package_cloud_bundle.py
     Packages a clean, lightweight (< 1 MB) `cloud/je180_cloud_bundle.zip` containing all
     configs, Phase 1-6 JSONs/code, and turnkey 3D scripts (excluding `papers/`, `debug_output/`,
     `__pycache__/`, and heavy STL/OBJ meshes) ready to upload to Google Colab or Cloud Ubuntu VM.

  2. `--pack-results` (run on Google Colab / Cloud Ubuntu VM after solving):
       python cloud/package_cloud_bundle.py --pack-results
     Collects all generated 3D solver artifacts (`cad/step/*.step`, `cad/step/step_brep_check.json`,
     `fea/rotor_campbell_ross.json`, `fea/structural_signoff.json`, `fea/campbell_3d_calculix.csv`,
     `cfd/compressor_map.csv`, `cfd/combustor_report.json`, `cfd/turbine_cht_report.json`,
     `cfd/inlet_nozzle_report.json`, `cfd/solver_contract_status.json`) into
     `cloud/je180_cloud_results.zip` for download back to the Windows host.
"""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path
from typing import List


INCLUDE_DIRS = [
    "configs",
    "cycle",
    "aero1d",
    "mech",
    "dfam",
    "cad/parablade",
    "cad/cadquery",
    "fea",
    "cfd",
    "control",
    "mfg",
    "scripts",
    "cloud",
]

SKIP_SUBSTRINGS = (
    "__pycache__",
    ".pyc",
    ".zip",
    ".frd",
    ".cvg",
    ".sta",
    ".12d",
    ".msh",
    "je180_cloud_bundle",
    "je180_cloud_results",
)

RESULT_GLOBS = [
    "cad/step/*.step",
    "cad/step/step_brep_check.json",
    "fea/rotor_campbell_ross.json",
    "fea/structural_signoff.json",
    "fea/campbell_3d_calculix.csv",
    "cfd/compressor_map.csv",
    "cfd/compressor_exit_profile.csv",
    "cfd/combustor_report.json",
    "cfd/turbine_inlet_hotstreak.csv",
    "cfd/turbine_map.csv",
    "cfd/turbine_cht_report.json",
    "cfd/inlet_nozzle_report.json",
    "cfd/nozzle_map.csv",
    "cfd/solver_contract_status.json",
]


def pack_upload_bundle(root: Path = Path(".")) -> Path:
    out_zip = root / "cloud" / "je180_cloud_bundle.zip"
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    added: List[str] = []

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        # Include assembly_3d_report.json (lightweight JSON needed by fea scripts)
        for extra in ("cad/assembly_3d_report.json", "cad/blades_3d_report.json", "cad/consolidated_bom.csv"):
            ep = root / extra
            if ep.exists():
                zf.write(ep, extra)
                added.append(extra)

        for rel_dir in INCLUDE_DIRS:
            base = root / rel_dir
            if not base.exists():
                continue
            for p in sorted(base.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(root).as_posix()
                if any(tok in rel for tok in SKIP_SUBSTRINGS):
                    continue
                zf.write(p, rel)
                added.append(rel)

    size_kb = out_zip.stat().st_size / 1024.0
    print(f"Packed JE-180 cloud upload bundle -> {out_zip} ({len(added)} files, {size_kb:.1f} KB)")
    return out_zip


def pack_solver_results(root: Path = Path(".")) -> Path:
    out_zip = root / "cloud" / "je180_cloud_results.zip"
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    added: List[str] = []

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        seen = set()
        for pat in RESULT_GLOBS:
            for p in sorted(root.glob(pat)):
                if not p.is_file():
                    continue
                rel = p.relative_to(root).as_posix()
                if rel in seen:
                    continue
                seen.add(rel)
                zf.write(p, rel)
                added.append(rel)

    size_kb = out_zip.stat().st_size / 1024.0
    print(f"Packed JE-180 3D solver results -> {out_zip} ({len(added)} files, {size_kb:.1f} KB)")
    for rel in added:
        print(f"  + {rel}")
    return out_zip


def main() -> None:
    parser = argparse.ArgumentParser(description="Package JE-180 cloud bundle or solver results.")
    parser.add_argument("--pack-results", action="store_true", help="Collect 3D solver outputs into je180_cloud_results.zip")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.pack_results:
        pack_solver_results(root)
    else:
        pack_upload_bundle(root)


if __name__ == "__main__":
    main()
