from dataclasses import asdict
import json
import unittest
from zipfile import ZipFile
from turbojet_studio.ui.controller import StudioController, DesignMode
from turbojet_studio.remote.job_bundle_v2 import export_job_bundle_v2
from turbojet_studio.remote.result_manifest_v2 import pack_results_bundle_v2, REPORT_PATHS
from turbojet_studio.remote.contract_auditor import (audit_3d_contracts, ContractAuditError,
                                                      apply_contract_audit_to_state)
from .cae_fixtures import dispatch, cfd


class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatch(cls)

    def setUp(self):
        self.ctrl = StudioController(design_mode=DesignMode.BLANK_SHEET, graph=self.graph,
                                     mission_spec=self.mission)
        self.ctrl._state = self.state
        self.ctrl._v2_jobs[self.job.identity.job_id] = self.job
        self.errors = []
        self.ctrl.validation_error.connect(self.errors.append)
        self.path = self.root/(self._testMethodName+".zip")

    def result(self, job, **changes):
        pack_results_bundle_v2(self.path, job.identity, {REPORT_PATHS[-1]:dict(cfd(job), **changes)})
        return self.ctrl.import_remote_3d_results(self.path, extract_root=self.root/"stage")

    def test_300_dispatch_and_backend(self):
        job = self.ctrl.export_remote_job_bundle(self.root/"live.zip", hitl_approved=True, engineer_id="Brand")
        self.assertIsNotNone(job, self.errors)
        self.assertNotEqual(self.ctrl.state.state_sha256, job.identity.state_sha256)
        self.ctrl.set_viewport_backend("offscreen_multiview_png")
        self.assertEqual(self.ctrl.state["viewport_3d_backend"], "offscreen_multiview_png")
        result = self.result(job)
        self.assertIsNotNone(result, self.errors)
        self.assertEqual(result.audit_report.passed_count, 1)
        self.assertEqual(result.audit_report.evidence_kind, "job_v2")
        self.assertFalse(result.design_freeze_readiness.ready)

    def test_payload(self):
        m = json.loads((self.root/"manifest.json").read_bytes())
        self.assertEqual(m["identity"], asdict(self.job.identity))
        self.assertEqual(m["schema_version"], "2.0.0")
        for name in ("design_state","mission","geometry_manifest","materials","solver_contracts"):
            self.assertIn("inputs/"+name+".json", m["files"])
        self.assertEqual(len(list((self.root/"geometry").glob("*.stl"))), 10)
        self.assertTrue(any(p.startswith("runners/") for p in m["files"]))

    def test_800_rejected(self):
        self.assertIsNone(self.result(self.job, sls_thrust_N=800.))
        self.assertIn("REJECT", self.errors[-1])
        self.assertIs(self.state, self.ctrl.state)

    def test_stale(self):
        self.ctrl._state = self.state.with_updates({"backsweep_deg":-40.}, graph=self.graph)
        self.assertIsNone(self.result(self.job))
        self.assertIn("STALE", self.errors[-1])

    def test_no_manifest_no_bypass(self):
        with ZipFile(self.path,"w") as z:
            z.writestr(REPORT_PATHS[-1], json.dumps(cfd(self.job)))
        self.assertIsNone(self.ctrl.import_remote_3d_results(self.path, require_manifest=False,
                                                             extract_root=self.root/"stage"))
        self.assertIn("manifest", self.errors[-1])

    def test_interleaved(self):
        other = self.ctrl.export_remote_job_bundle_v2(self.root/"second.zip", hitl_approved=True, engineer_id="Brand")
        first = self.result(self.job)
        self.assertIsNotNone(first, self.errors)
        out = self.root/"other.zip"
        pack_results_bundle_v2(out, other.identity, {REPORT_PATHS[2]:dict(cfd(other,"combustor"), reacting=True)})
        second = self.ctrl.import_remote_3d_results_v2(out, extract_root=self.root/"stage")
        self.assertIsNotNone(second, self.errors)
        self.assertNotEqual(first.import_result.extract_dir, second.import_result.extract_dir)
        self.assertEqual(second.audit_report.passed_count, 1)
        self.assertFalse(self.ctrl.state["s_duct_3d_cfd_verified"])
        self.assertTrue(self.ctrl.state["comb_cfd_run_completed"])

    def test_cross_job_artifact(self):
        self.assertIsNone(self.result(self.job, identity=dict(asdict(self.job.identity), job_id="other")))
        self.assertIn("mixed job", self.errors[-1])

    def test_tamper(self):
        self.assertIsNotNone(self.result(self.job), self.errors)
        out = self.root/"tamper.zip"
        with ZipFile(self.path) as original, ZipFile(out,"w") as z:
            z.writestr("manifest.json", original.read("manifest.json"))
            z.writestr(REPORT_PATHS[-1], b"{}")
        self.assertIsNone(self.ctrl.import_remote_3d_results_v2(out, extract_root=self.root/"stage"))
        self.assertIn("SHA-256", self.errors[-1])

    def test_no_legacy_upgrade(self):
        legacy = audit_3d_contracts(self.root/"absent")
        self.assertEqual(legacy.evidence_kind, "legacy_evidence")
        with self.assertRaises(ContractAuditError):
            apply_contract_audit_to_state(self.state, legacy, graph=self.graph)

    def test_interference_and_mda(self):
        for state in (self.baseline, self.state.with_updates({"coupled_mda_converged":False},graph=self.graph)):
            with self.assertRaisesRegex(ValueError,"ANALYSIS"):
                export_job_bundle_v2(state, self.path, mission=self.mission, graph=self.graph,
                                     hitl_approved=True, engineer_id="Brand")
            self.assertFalse(self.path.exists())
