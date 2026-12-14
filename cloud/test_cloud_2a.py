"""Unit & Integrity Tests for JE-180 Method 2A Cloud/Colab Packaging & Import Safety."""

from __future__ import annotations

import json
import py_compile
import tempfile
import unittest
import zipfile
from pathlib import Path

from cloud.import_cloud_results import import_results


class TestCloudMethod2A(unittest.TestCase):
    def test_all_cloud_and_3d_scripts_compile_cleanly(self) -> None:
        root = Path(".")
        scripts = [
            "cad/cadquery/build_je180_assembly.py",
            "fea/ross/run_je180_ross.py",
            "fea/calculix/run_3d_fea_pipeline.py",
            "cloud/build_colab_notebook.py",
            "cloud/package_cloud_bundle.py",
            "cloud/import_cloud_results.py",
        ]
        for s in scripts:
            py_compile.compile(str(root / s), doraise=True)

    def test_colab_notebook_and_upload_bundle_integrity(self) -> None:
        root = Path(".")
        nb_path = root / "cloud" / "JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb"
        zip_path = root / "cloud" / "je180_cloud_bundle.zip"
        self.assertTrue(nb_path.exists())
        self.assertTrue(zip_path.exists())

        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        self.assertEqual(len(code_cells), 6)

        # Bundle must be lightweight (< 2 MB) and exclude papers/
        self.assertLess(zip_path.stat().st_size, 2 * 1024 * 1024)
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
        self.assertFalse(any(n.startswith("papers/") for n in names))
        for must_have in (
            "configs/solver_contracts.yaml",
            "cycle/design_point.json",
            "aero1d/compressor_1d.json",
            "aero1d/turbine_1d.json",
            "cad/cadquery/build_je180_assembly.py",
            "fea/ross/run_je180_ross.py",
            "fea/calculix/run_3d_fea_pipeline.py",
            "cfd/validate_solver_contracts.py",
            "cloud/setup_ubuntu_cloud_vm.sh",
        ):
            self.assertIn(must_have, names)

    def test_importer_blocks_traversal_and_code_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Minimal workspace structure needed by validate_templates_and_gates
            (tmp / "configs").mkdir(parents=True)
            (tmp / "cycle").mkdir(parents=True)
            (tmp / "aero1d").mkdir(parents=True)
            (tmp / "cfd").mkdir(parents=True)
            for rel in ("configs/solver_contracts.yaml", "cycle/design_point.json", "aero1d/compressor_1d.json"):
                (tmp / rel).write_text(Path(rel).read_text(encoding="utf-8"), encoding="utf-8")

            test_zip = tmp / "mock_results.zip"
            with zipfile.ZipFile(test_zip, "w") as zf:
                zf.writestr("../escape.json", '{"bad": true}')
                zf.writestr("fea/evil_override.py", "print('blocked')")
                zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')

            rc = import_results(test_zip, tmp)
            self.assertEqual(rc, 0)
            self.assertTrue((tmp / "cad" / "step" / "step_brep_check.json").exists())
            self.assertFalse((tmp / "fea" / "evil_override.py").exists())
            self.assertFalse((tmp.parent / "escape.json").exists())
            status = json.loads((tmp / "cfd" / "solver_contract_status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["live_3d_solver_gates"]["G3_1_step_brep_check"]["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
