"""Input ownership, persistence and source presentation."""
import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.core.parameter_policy import apply_parameter_updates
from turbojet_studio.core.parameter_provenance import (
    ParameterSource, compute_input_contract_sha256, get_locked_parameters, get_parameter_origin,
)
from turbojet_studio.reports.dossier_exporter import export_engineering_mfg_dossier
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state
from turbojet_studio.ui.component_spec_view import ComponentSpecWidget


class TestParameterProvenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = load_master_graph()
        cls.seed = build_je180_seed_state(cls.graph)
        cls.app = QApplication.instance() or QApplication([])

    def edit(self, state, updates, **kwargs):
        return apply_parameter_updates(
            state, updates, graph=self.graph, source=ParameterSource.USER, writer="editor", **kwargs
        )

    def test_golden_seed_origin(self):
        legacy = DesignState.create(self.seed.values, graph=self.graph, provenance="golden")
        for seed in (legacy, self.seed, DesignState.from_master_graph_golden(self.graph)):
            self.assertEqual(get_parameter_origin(seed, "OD_max_m").source, ParameterSource.GOLDEN)
            self.assertFalse(get_locked_parameters(seed))
            self.assertEqual(seed.state_sha256, self.seed.state_sha256)

    def test_user_edit_origin(self):
        edited = self.edit(self.seed, {"OD_max_m": self.seed["OD_max_m"]})
        self.assertEqual(edited.state_sha256, self.seed.state_sha256)
        origin = get_parameter_origin(edited, "OD_max_m")
        self.assertEqual((origin.source, origin.writer, origin.revision), (ParameterSource.USER, "editor", 1))
        self.assertNotEqual(compute_input_contract_sha256(edited), compute_input_contract_sha256(self.seed))
        self.assertEqual(get_parameter_origin(edited, "PR_c").source, ParameterSource.GOLDEN)

    def test_legacy_write_cannot_keep_a_stale_source(self):
        edited = self.edit(self.seed, {"PR_c": 4.1}, lock_keys=["PR_c"])
        changed = edited.with_updates({"PR_c": 4.2}, graph=self.graph)
        origin = get_parameter_origin(changed, "PR_c")
        self.assertEqual(origin.source, ParameterSource.UNKNOWN)
        self.assertTrue(origin.locked)
        self.assertEqual(get_parameter_origin(changed, "D2_imp_m").source, ParameterSource.GOLDEN)

    def test_parameter_lock_persistence(self):
        first = self.edit(self.seed, {"OD_max_m": 0.16}, lock_keys=["OD_max_m"])
        next_state = self.edit(first, {"PR_c": 4.0}, aux_updates={"tag": "retained"})
        self.assertEqual(get_parameter_origin(first, "OD_max_m"), get_parameter_origin(next_state, "OD_max_m"))
        same = self.edit(next_state, {"OD_max_m": 0.16})
        self.assertEqual(get_locked_parameters(same), {"OD_max_m"})
        self.assertEqual(compute_input_contract_sha256(same), compute_input_contract_sha256(next_state))
        unlocked = self.edit(same, {}, unlock_keys=["OD_max_m"])
        self.assertFalse(get_locked_parameters(unlocked))
        self.assertEqual(same.state_sha256, unlocked.state_sha256)
        self.assertNotEqual(compute_input_contract_sha256(same), compute_input_contract_sha256(unlocked))
        self.assertEqual(unlocked.auxiliary_context["tag"], "retained")

    def test_provenance_serialization_roundtrip(self):
        state = self.edit(self.seed, {"PR_c": 4.1}, model_id="v1", evidence_ref="ref", lock_keys=["PR_c"])
        restored = DesignState.from_dict(json.loads(state.to_json()), graph=self.graph)
        self.assertEqual(get_parameter_origin(restored, "PR_c"), get_parameter_origin(state, "PR_c"))
        self.assertEqual(compute_input_contract_sha256(state), compute_input_contract_sha256(restored))
        with self.assertRaises(TypeError):
            restored.auxiliary_context["parameter_origins"]["PR_c"] = ()
        with patch("turbojet_studio.reports.dossier_exporter.discover_mda_computed_parameters",
                   side_effect=AssertionError("runtime states must not scan source code")):
            widget = ComponentSpecWidget(self.graph)
            widget.update_from_state(restored)
            widget._ensure_table_populated()
            with tempfile.TemporaryDirectory() as folder:
                report = ASTGateEngine(self.graph).evaluate_all(restored)
                dossier = export_engineering_mfg_dossier(
                    restored, report, self.graph, Path(folder), include_blueprints=False
                )
                with dossier.csv_all_path.open(encoding="utf-8-sig", newline="") as f:
                    labels = {row["parameter"]: row["source"] for row in csv.DictReader(f)}
                for name, expected in (("PR_c", "USER"), ("OD_max_m", "GOLDEN")):
                    self.assertEqual(labels[name], expected)
                    self.assertEqual(widget._table.item(widget._row_by_name[name], 4).text(), expected)
            widget.close()
