"""Synthetic CAE contracts exercise evidence policy, never physical verification."""
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.verification_status import EngineeringLevel, EvidenceStatus, evaluate_verification_status
from turbojet_studio.remote.contract_auditor import (
    apply_contract_audit_to_state, apply_design_freeze_hitl, audit_3d_contracts,
    evaluate_design_freeze_readiness,
)
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.reports.dossier_exporter import export_engineering_mfg_dossier
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state
from turbojet_studio.tests.test_remote_m4 import (
    _valid_qa_hil_evidence, _write_passing_g31_and_g45, _write_passing_remaining_5_gates,
)
from turbojet_studio.ui.gate_inspector import GateInspectorWidget


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph()
        cls.engine = ASTGateEngine(cls.graph)
        cls.solved = FastMDAPipeline(cls.graph).solve(build_je180_seed_state(cls.graph)).final_state
        dispatched = cls.solved.with_updates({"remote_dispatch_hitl_approved": True}, graph=cls.graph)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _write_passing_g31_and_g45(root)
            cls.partial = apply_contract_audit_to_state(dispatched, audit_3d_contracts(root), graph=cls.graph)
            _write_passing_remaining_5_gates(root)
            cls.complete = apply_contract_audit_to_state(cls.partial, audit_3d_contracts(root), graph=cls.graph)

    def summary(self, state):
        return evaluate_verification_status(state, self.engine.evaluate_all(state), self.graph)

    def sign(self, state):
        return apply_design_freeze_hitl(state, graph=self.graph, gate_engine=self.engine,
                                        engineer_id="test_engineer", qa_hil_evidence=_valid_qa_hil_evidence())

    def test_preliminary_not_verified(self):
        report = self.engine.evaluate_all(self.solved)
        self.assertEqual((report.hard_block_passed, report.hard_block_total), (102, 102))
        v = self.summary(self.solved)
        self.assertEqual(sum(v.counts.values()), 124)
        self.assertEqual(v.engineering_level, EngineeringLevel.PRELIMINARY)
        self.assertEqual(v.by_id("GATE-01-01").status, EvidenceStatus.PASS_PRELIMINARY)
        self.assertEqual(v.by_id("GATE-08-15").status, EvidenceStatus.FAIL)
        self.assertEqual(v.by_id("GATE-08-15").severity, "WARNING")
        for suffix in ("02-09", "02-12", "03-12", "03-13", "04-05", "04-11", "05-01", "05-03",
                       "05-04", "05-06", "05-07", "05-12", "06-13", "07-01", "07-09", "07-10",
                       "07-11", "07-12", "07-14", "08-11", "08-14"):
            gate = v.by_id("GATE-" + suffix)
            self.assertEqual(gate.status, EvidenceStatus.PENDING_VERIFICATION, gate)
            self.assertTrue(gate.reason)
        self.assertFalse(v.design_freeze_ready)
        self.assertFalse(v.manufacturing_ready)

    def test_partial_ross_and_step(self):
        v = self.summary(self.partial)
        self.assertEqual(v.verified_3d_gates_count, 2)
        self.assertEqual(v.engineering_level, EngineeringLevel.PARTIAL_VERIFIED)
        self.assertEqual(v.by_id("GATE-05-06").status, EvidenceStatus.PASS_VERIFIED)
        self.assertEqual(v.by_id("GATE-05-12").status, EvidenceStatus.PENDING_VERIFICATION)
        self.assertIn("SU2", v.by_id("GATE-02-12").reason)

    def test_stale_after_physics_edit(self):
        signed, _, _ = self.sign(self.complete)
        edited = signed.with_updates({"Tt4_K": 1190.0}, graph=self.graph)
        v = self.summary(edited)
        self.assertTrue(v.stale_3d)
        self.assertEqual(v.verified_3d_gates_count, 0)
        self.assertEqual(v.by_id("GATE-05-06").status, EvidenceStatus.STALE)
        self.assertFalse(v.design_freeze_ready)
        self.assertFalse(evaluate_design_freeze_readiness(
            edited, self.engine.evaluate_all(edited), graph=self.graph).ready)
        self.assertFalse(self.sign(edited)[0]["design_freeze_engineer_signed"])

    def test_full_hitl_distinct_from_manufacturing(self):
        self.assertFalse(self.summary(self.complete).design_freeze_ready)
        signed, report, readiness = self.sign(self.complete)
        self.assertTrue(readiness.ready)
        self.assertEqual(report.overall_verdict, "ACCEPT")
        v = self.summary(signed)
        self.assertEqual(v.verified_3d_gates_count, 7)
        self.assertTrue(v.design_freeze_ready and v.hil_verified and v.build_plate_zero_verified)
        self.assertEqual(v.engineering_level, EngineeringLevel.VERIFIED)
        self.assertFalse(v.manufacturing_ready)
        for suffix in ("02-12", "03-12", "04-11", "05-12", "06-13", "07-09", "07-12", "08-14"):
            self.assertEqual(v.by_id("GATE-" + suffix).status, EvidenceStatus.PASS_VERIFIED)
        mrr = signed.with_updates(dict(mrr_freeze_requested=True, inherent_strain_cantilever_calibrated=True,
                                      qa_ngv_coldflow_bench_verified=True, qa_open_combustor_lightoff_verified=True),
                                  graph=self.graph)
        self.assertTrue(self.summary(mrr).manufacturing_ready)

    def test_missing_fea_or_hash_cannot_sign(self):
        for state in (self.complete.with_updates({"remote_3d_fea_completed": False}, graph=self.graph),
                      self.complete.with_updates({}, graph=self.graph, aux_updates={"remote_3d_contract_audit": None})):
            signed, report, ready = self.sign(state)
            self.assertFalse(ready.ready)
            self.assertFalse(signed["design_freeze_engineer_signed"])
            self.assertNotEqual(report.overall_verdict, "ACCEPT")

    def test_unsolved_and_rejected(self):
        unsolved = self.solved.with_updates({"coupled_mda_converged": False}, graph=self.graph,
                                            aux_updates={"envelope": []})
        self.assertEqual(self.summary(unsolved).counts[EvidenceStatus.NOT_EVALUATED], 124)
        bad = self.solved.with_updates({"in718_rotor_allowed": True}, graph=self.graph)
        self.assertEqual(self.summary(bad).engineering_level, EngineeringLevel.REJECTED)
        with self.assertRaises(ValueError):
            evaluate_verification_status(bad, self.engine.evaluate_all(self.solved), self.graph)

    def test_inspector_and_dossier(self):
        report = self.engine.evaluate_all(self.partial)
        inspector = GateInspectorWidget(self.graph)
        self.addCleanup(inspector.close)
        inspector.update_report(report, self.partial)
        summary = inspector.verification_summary
        self.assertIn("2/7 VERIFIED", inspector._summary_lbl.text())
        row = inspector._row_by_gate_id["GATE-05-06"]
        self.assertEqual(inspector._table.item(row, 4).text(), "PASS_VERIFIED")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            export_engineering_mfg_dossier(self.partial, report, self.graph, root, include_blueprints=False)
            doc = json.loads((root / "01_design_state_690.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["verification_summary"], summary.to_dict())
            md = (root / "00_engineering_mfg_dossier.md").read_text(encoding="utf-8")
            self.assertIn("Verification & Evidence Readiness", md)
            self.assertIn(summary.headline, md)
            self.assertIn("NOT FOR MANUFACTURING", md)
