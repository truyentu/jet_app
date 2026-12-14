"""Generates the schema-valid Google Colab notebook `cloud/JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb`."""

from __future__ import annotations

import json
from pathlib import Path


def _md(lines: list[str]) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": [line + "\n" for line in lines]}


def _code(lines: list[str]) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": [line + "\n" for line in lines],
    }


def build_notebook(root: Path = Path(".")) -> Path:
    cells = [
        _md([
            "# JE-180 Single-Shaft Turbojet — Free Google Colab 3D Verification Pipeline",
            "",
            "Chạy trực tiếp miễn phí trên **Google Colab (`~12 GB RAM, ~80 GB SSD`)** để hoàn tất và chốt thật các cổng 3D nhẹ/trung bình mà không cần cài WSL2 lên máy Windows 4 GB RAM:",
            "1. **Step 3.1 (`CadQuery` / OpenCascade):** Xuất 6 khối `STEP` chuẩn B-Rep + chạy `BRepCheck` (`G3.1`).",
            "2. **Step 4.5 (`ROSS` Timoshenko):** Phân tích tốc độ tới hạn con quay đầy đủ, `K_mount` 0,5×–2,0×, độ ổn định `log_dec` và mất cân bằng **ISO 1940 G2.5** cho cả **Block 2 (`Ti-6Al-4V`, 100% N)** và **Block 1 (`Al 2618-T61`, kẹp 90% N)** (`G4.5`).",
            "3. **Step 4.4 (`Gmsh` C3D10 + `CalculiX` `ccx`):** Tự động chia lưới 3D bậc 2 và giải đối xứng tuần hoàn cho cả **3 cụm**: `1/31` blisk tuốc-bin cổ đặc IN713C + `1/10` bánh nén Block 2 `Ti-6Al-4V` (100% N) + `1/10` bánh nén Block 1 `Al 2618-T61` (90% N) — tính 3D Burst Speed, 3D Goodman, 3D Campbell & 3D giãn nở đỉnh cánh!",
            "4. Tự động nén toàn bộ kết quả vào **`je180_cloud_results.zip`** để tải về máy Windows và chấm cổng bằng `python -X utf8 cloud/import_cloud_results.py`.",
        ]),
        _md(["## Bước 1 — Tải lên `je180_cloud_bundle.zip` từ máy Windows và giải nén"]),
        _code([
            "import os, zipfile",
            "from pathlib import Path",
            "from google.colab import files",
            "",
            "uploaded = files.upload()  # Chọn file cloud/je180_cloud_bundle.zip trên máy Windows",
            "zip_name = next(iter(uploaded.keys()))",
            "work_dir = Path('/content/jet_engine')",
            "work_dir.mkdir(parents=True, exist_ok=True)",
            "with zipfile.ZipFile(zip_name, 'r') as zf:",
            "    zf.extractall(work_dir)",
            "os.chdir(work_dir)",
            "print('Extracted JE-180 bundle into:', os.getcwd())",
            "!ls -la",
        ]),
        _md(["## Bước 2 — Cài đặt `CalculiX (ccx)`, `Gmsh`, `ROSS` và `CadQuery` (~60–90 giây)"]),
        _code([
            "!apt-get -qq update && apt-get -qq install -y calculix-ccx libgl1 libglu1-mesa libxrender1 libxft2",
            "!pip -q install --upgrade pip pyyaml gmsh ross-rotordynamics cadquery",
            "!ccx -v | head -n 3",
            "import cadquery as cq, ross as rs, gmsh",
            "print('ALL TOOLS READY:', 'CadQuery', getattr(cq, '__version__', 'ok'), '| ROSS', getattr(rs, '__version__', 'ok'), '| Gmsh', gmsh.__version__)",
        ]),
        _md(["## Bước 3 — Step 3.1: Xuất CAD 3D chuẩn `STEP` & chạy OpenCascade `BRepCheck`"]),
        _code([
            "!python cad/cadquery/build_je180_assembly.py",
            "!cat cad/step/step_brep_check.json",
        ]),
        _md(["## Bước 4 — Step 4.5: Chạy `ROSS` Timoshenko + Con quay + ISO 1940 G2.5"]),
        _code([
            "!python fea/ross/run_je180_ross.py",
            "!cat fea/rotor_campbell_ross.json",
        ]),
        _md(["## Bước 5 — Step 4.4: Chia lưới 3D `Gmsh` (`C3D10`) & Giải `CalculiX` đối xứng tuần hoàn"]),
        _code([
            "!python fea/calculix/run_3d_fea_pipeline.py",
            "!cat fea/structural_signoff.json",
        ]),
        _md(["## Bước 6 — Kiểm tra Contract tất định & Tải `je180_cloud_results.zip` về máy Windows"]),
        _code([
            "!python -m cfd.validate_solver_contracts",
            "!python cloud/package_cloud_bundle.py --pack-results",
            "from google.colab import files",
            "files.download('cloud/je180_cloud_results.zip')",
        ]),
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11"},
            "colab": {"name": "JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb", "provenance": []},
        },
        "cells": cells,
    }

    out_path = root / "cloud" / "JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(nb, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = build_notebook()
    print(f"Generated Colab notebook -> {p}")
