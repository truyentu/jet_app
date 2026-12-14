"""Tests for `turbojet_studio.core.master_graph_loader` verifying 690 params & 124 gates."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from turbojet_studio.core.master_graph_loader import (
    CANONICAL_BUS_VARS,
    MasterGraphError,
    SUBSYSTEM_IDS,
    default_repo_root,
    load_master_graph,
)


class TestMasterGraphLoader(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()

    def test_exact_counts_690_params_124_gates_8_subsystems(self) -> None:
        g = self.graph
        self.assertEqual(g.schema_version, "1.0")
        self.assertEqual(g.loaded_subsystems, SUBSYSTEM_IDS)
        self.assertEqual(len(g.loaded_subsystems), 8)
        self.assertEqual(g.total_unique_parameters, 690)
        self.assertEqual(len(g.parameters), 690)
        self.assertEqual(len(g.hard_block_gates), 102)
        self.assertEqual(len(g.warning_gates), 22)
        self.assertEqual(len(g.gates), 124)
        self.assertEqual(len(g.gates_by_id), 124)
        self.assertEqual(len(g.coupling_loops), 51)
        self.assertEqual(len(g.unique_loop_ids), 30)
        self.assertEqual(len(g.data_gaps_p0), 36)
        self.assertEqual(len(g.unique_data_gaps_p0), 20)
        self.assertEqual(len(g.equations), 145)

    def test_all_32_canonical_bus_vars_present_and_synced(self) -> None:
        self.assertEqual(len(CANONICAL_BUS_VARS), 32)
        for v in CANONICAL_BUS_VARS:
            self.assertIn(v, self.graph.parameters, f"Canonical bus var missing: {v}")
            spec = self.graph.parameters[v]
            self.assertIn(spec.owner_subsystem, SUBSYSTEM_IDS)

    def test_all_golden_values_inside_valid_ranges(self) -> None:
        for pname, spec in self.graph.parameters.items():
            val = spec.je180_golden_value
            if val is None:
                continue
            if spec.valid_range is not None:
                lo, hi = spec.valid_range
                self.assertIsInstance(val, (int, float))
                self.assertNotIsInstance(val, bool)
                self.assertGreaterEqual(val, lo, f"{pname}={val} < {lo}")
                self.assertLessEqual(val, hi, f"{pname}={val} > {hi}")

    def test_source_sha256_covers_master_and_all_8_schemas(self) -> None:
        self.assertEqual(len(self.graph.source_sha256), 9)
        self.assertIn("docs/software_specs/master_parameter_graph.yaml", self.graph.source_sha256)
        for sub in SUBSYSTEM_IDS:
            key = f"docs/software_specs/schemas/{sub}.yaml"
            self.assertIn(key, self.graph.source_sha256)
            self.assertEqual(len(self.graph.source_sha256[key]), 64)

    def test_master_graph_mappings_are_immutable(self) -> None:
        with self.assertRaises(TypeError):
            self.graph.parameters["PR_c"] = None  # type: ignore[index]
        with self.assertRaises(TypeError):
            self.graph.gates_by_id["FAKE"] = None  # type: ignore[index]
        with self.assertRaises(TypeError):
            self.graph.source_sha256["x"] = "y"  # type: ignore[index]

    def test_all_46_enum_parameters_have_strict_allowed_values(self) -> None:
        enums = [p for p in self.graph.parameters.values() if p.unit == "enum"]
        self.assertEqual(len(enums), 46)
        for p in enums:
            self.assertIsNotNone(p.allowed_values, f"Missing allowed_values on enum {p.name}")
            assert p.allowed_values is not None
            self.assertGreaterEqual(len(p.allowed_values), 1)
            self.assertIn(
                p.je180_golden_value,
                p.allowed_values,
                f"Golden value {p.je180_golden_value!r} not in allowed_values for {p.name}",
            )

    def test_missing_or_corrupt_graph_raises_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with self.assertRaises(MasterGraphError):
                load_master_graph(tmp)

            # Copy specs into temp dir and inject a parameter count corruption
            src_specs = default_repo_root() / "docs" / "software_specs"
            dst_specs = tmp / "docs" / "software_specs"
            shutil.copytree(src_specs / "schemas", dst_specs / "schemas")
            mp = dst_specs / "master_parameter_graph.yaml"
            txt = (src_specs / "master_parameter_graph.yaml").read_text(encoding="utf-8")
            mp.write_text(txt.replace("total_unique_parameters: 690", "total_unique_parameters: 689", 1), encoding="utf-8")
            with self.assertRaises(MasterGraphError):
                load_master_graph(tmp)


if __name__ == "__main__":
    unittest.main()
