"""Protocol fixtures only. No test value is a qualification or a supplier record."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6 import QtWidgets
from turbojet_studio.catalogs import DEFAULT_CATALOG
from turbojet_studio.catalogs.materials import Material, Process
from turbojet_studio.core.audit_ledger import AuditLedger, AuditLedgerError
from turbojet_studio.core.ast_gate_engine import ASTGateEngine, build_3d_invalidation_updates
from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.design_draft import DesignMode
from turbojet_studio.core.mission_spec import MissionSpec, OperatingPoint
from turbojet_studio.core.project_io import ProjectBundle, ProjectIntegrityError, load_project
from turbojet_studio.core.parameter_provenance import ParameterSource
from turbojet_studio.mdo.nsga2_optimizer import NSGA2Optimizer,MDOConfig
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.preliminary_sizing import PreliminarySizingEngine
from turbojet_studio.solvers.je180_golden_adapter import JE180_READONLY_DIRS
from turbojet_studio.remote.job_bundle_v2 import export_job_bundle_v2
from turbojet_studio.remote.result_manifest_v2 import pack_results_bundle_v2,REPORT_PATHS
from turbojet_studio.remote.safe_importer import safe_import_results_bundle
from turbojet_studio.remote.contract_auditor import (audit_3d_contracts_v2,apply_contract_audit_to_state,
                                                       apply_design_freeze_hitl)
from turbojet_studio.workflow import WorkflowEngine,ProjectWorkspace
from turbojet_studio.manufacturing import (build_geometry_chain,generate_bom,export_draft_package,
    release_for_manufacturing,ReleaseBlockedError,record_build_review)
from turbojet_studio.manufacturing.inspection_plan import BUILD_KEYS
from .cae_fixtures import cfd
from .test_cae_fea_and_ross_verification import loads,levels
from .test_remote_m4 import _valid_qa_hil_evidence


def fixture_catalog():
    def material(name,route,alpha):
        return Material(name,route,"TEST","Synthetic test only","unknown",
            tuple((t,190.,alpha,20.,800.,900.) for t in (200.,1500.)),
            creep=((1200.,100.),),creep_data_verified=True)
    return replace(DEFAULT_CATALOG,version="TEST",materials=(
        material("IN713C",Process.INVESTMENT_CAST_HIP,14.8),
        material("IN718",Process.LPBF_HIP_Z,14.5),
        material("Ti-6Al-4V",Process.FORGED_CNC,8.6),
        material("AISI_4340",Process.FORGED_CNC,12.2)))


def synthetic_reports(job):
    identity = asdict(job.identity)
    c = job.contract["fea"]
    rotors = {}
    for name,waves in c["rotors"].items():
        modes = [dict(ND=w["nd"],frequency_hz=w["eo"]*c["rpm"]/60*1.4) for w in waves]
        mesh = levels()
        for level in mesh:
            level["frequencies_hz"] = [m["frequency_hz"] for m in modes]
        cases = loads()
        cases["overspeed_107pct"]["rpm"] = c["rpm"]*1.07
        rotors[name] = dict(load_cases=cases,modes=modes,meshes=mesh)
    common = dict(identity=identity,solver_completed=True,rotor_config_sha256=job.rotor_config_sha256)
    data = [dict(identity=identity,source="BRepCheck",valid=True,solids=10,open_edges=0),
            dict(cfd(job,"compressor"),PR_c=sum(job.contract["PR_c"])/2,eta=.78,y_plus_max=.8,
                 SM_cfd_steady_pct=20.,cfd_urans_revolutions=10,tip_clearance_modeled=True),
            dict(cfd(job,"combustor"),reacting=True,comb_cfd_otdf_actual=.2,comb_cfd_rtdf_actual=.1,
                 comb_cfd_eta_b_actual=.96),
            dict(cfd(job,"turbine"),cht_converged=True,eta=.83,interface_energy_err_pct=.1,
                 turb_cfd_ngv_throat_err_pct=.1,turb_cfd_tip_clearance_modeled=True,turb_cfd_fillet_modeled=True),
            dict(common,source="CalculiX",rotors=rotors,burst_ratio=1.4,goodman_MPa=90.,creep_data_verified=True,
                 creep_life_h=100.,inherent_strain_verified=True,node_order_verified=True,hoop_area_weighted=True,
                 pato_crack_index_mssi_max=.2),
            dict(common,source="ROSS",ross_min_rigid_margin_pct=30.,ross_min_bending_margin_pct=30.,
                 ross_min_log_dec_107pct=.25,ross_max_op_pp_G25_um=5.),cfd(job)]
    return dict(zip(REPORT_PATHS,data,strict=True))


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.factory = DesignFactory()
        cls.g = cls.factory.graph
        cls.workflow = WorkflowEngine(cls.g)
        cls.mission = MissionSpec("folder",300)
        cls.draft = cls.factory.from_mission(cls.mission)
        cls.seed = cls.factory.materialize(cls.draft)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"MyEngineProject"

    def folder(self):
        b = ProjectBundle("folder",DesignMode.BLANK_SHEET,self.mission,self.draft,self.seed)
        return ProjectWorkspace.save(self.root,b,graph=self.g)

    def test_stages(self):
        stages = self.workflow.evaluate(self.seed,quick=True)
        self.assertEqual(stages,self.workflow.evaluate(self.seed,quick=True))
        self.assertEqual(len(stages),12)
        self.assertIn("F_sls_target_N",stages[0].locked)
        self.assertEqual(stages[0].sources["F_sls_target_N"],ParameterSource.MISSION)
        self.assertEqual(stages[-1].status,"BLOCKED")
        self.assertTrue(all(x.next_action and x.summary for x in stages))

    def test_folder_history(self):
        ws = self.folder()
        ws.ledger.record("HITL",dict(decision="reject"),actor="reviewer")
        ProjectWorkspace.save(self.root,ws.bundle,graph=self.g,ledger=ws.ledger)
        restored = ProjectWorkspace.open(self.root,graph=self.g)
        self.assertEqual(restored.ledger.entries[1].payload["decision"],"reject")
        self.assertEqual(len(list((self.root/"revisions").glob("*.json"))),2)
        self.assertEqual(load_project(self.root/"project.json",graph=self.g).current_state,self.seed)

    def test_folder_tamper(self):
        ws = self.folder()
        ws.ledger.path.write_text("",encoding="utf-8")
        with self.assertRaises((AuditLedgerError,ProjectIntegrityError)):
            ProjectWorkspace.open(self.root,graph=self.g)

    def test_mission_tamper(self):
        self.folder()
        (self.root/"mission.json").write_text("{}")
        with self.assertRaises(ProjectIntegrityError):
            ProjectWorkspace.open(self.root,graph=self.g)

    def test_controller_roundtrip(self):
        from turbojet_studio.ui.controller import StudioController
        ctrl = StudioController(graph=self.g,design_mode=DesignMode.BLANK_SHEET,mission_spec=self.mission)
        ctrl.save_project_folder(self.root)
        state = ctrl.state
        ctrl.open_project_folder(self.root)
        self.assertEqual(ctrl.state,state)
        ctrl.save_project_folder(self.root)
        self.assertTrue(ctrl.ledger.verify_chain()[0])

    def test_ui(self):
        from turbojet_studio.ui.main_window import TurbojetMainWindow
        win = TurbojetMainWindow(requested_backend="auto",ram_usage_pct_override=72.)
        self.addCleanup(win.close)
        win.show()
        for w,h in ((1280,690),(1366,768)):
            win.resize(w,h)
            self.app.processEvents()
            self.assertLessEqual(win.height(),h)
            self.assertLessEqual(win.width(),w)
            self.assertEqual(win.center_tabs.count(),4)
            self.assertEqual(len(win._workflow_bar.buttons),12)
            self.assertLessEqual(win._workflow_bar.height(),28)
            self.assertTrue(win.data_gap_bar.isVisible())
            self.assertTrue(win.statusBar().isVisible())
            self.assertLess(win.statusBar().geometry().bottom(),h)

    def exchange(self,s,mission,cat,ledger,tag):
        job = export_job_bundle_v2(s,self.root/(tag+".zip"),graph=self.g,mission=mission,hitl_approved=True,
                                    engineer_id="TestEngineer",catalog_repository=cat)
        self.assertTrue(job.creep_available)
        s = s.with_updates(dict(remote_dispatch_hitl_approved=True,job_bundle_manifest_sha256_verified=True),
                           graph=self.g)
        path = self.root/(tag+"-results.zip")
        pack_results_bundle_v2(path,job.identity,synthetic_reports(job))
        imported = safe_import_results_bundle(path,self.root/"analyses",repo_root=self.g.repo_root,
                            v2_jobs={job.identity.job_id:job},audit_ledger=ledger)
        job.check_live(s,self.g,mission)
        report = audit_3d_contracts_v2(imported,job)
        self.assertEqual(report.passed_count,7,{k:x.reasons for k,x in report.gates.items()})
        return apply_contract_audit_to_state(s,report,graph=self.g)

    def test_end_to_end_14(self):
        original = Path.open
        def guard(path,*a,**kw):
            if path.suffix.lower() in (".json",".stl") and path.resolve().is_relative_to(self.g.repo_root):
                if path.resolve().relative_to(self.g.repo_root).parts[0] in JE180_READONLY_DIRS:
                    raise AssertionError("Golden access")
            return original(path,*a,**kw)
        with patch.object(Path,"open",guard):
            self.run_protocol()

    def run_protocol(self):
        # 01–03. Explicit cold sizing point, axial architecture, isolated test catalog.
        cat = fixture_catalog()
        m = MissionSpec("MyEngineProject",300,operating_points=(OperatingPoint("cold",delta_isa_K=-32),))
        draft = self.factory.from_mission(m,extra_inputs=dict(turbine_arch_type="axial_1stage",
            shaft_bearing_span_m=.147,bleed_comp_seal_leak_frac=.0075,comp_tip_cl_cold_inducer_m=.00027,
            turb_tip_cl_cold_radial_m=.00029,D_case_in_m=.128,bearing_lube_fuel_frac=.08,vaporizer_tube_id_m=.006))
        # 04–05. Independent sizing, then full coupled solution.
        sized = PreliminarySizingEngine(self.g,cat).size(draft)
        p = FastMDAPipeline(self.g,catalog_repository=cat)
        seed = self.factory.materialize(draft,pipeline=p)
        self.assertEqual(seed["D2_imp_m"],sized["D2_imp_m"])
        result = p.solve(seed)
        self.assertLess(result.elapsed_s,2)
        print(f"S7 TELEMETRY 300 N Fast MDA {result.elapsed_s:.3f} s")
        # 06. Synthetic prerequisite inspections for AST screening only, no V2 audit or sign-off.
        screens = dict(campbell_2x_strut_checked=True,rpm_emi_shielding_verified=True,
            cad_solids_watertight_2manifold=True,turb_cfd_ngv_throat_err_pct=.1,dfam_overhang_lt45_area_pct=.2,
            dfam_sealed_powder_cavities_count=0,dfam_vaporizer_powder_escape_verified=True,
            qa_preprint_buildfile_audit_passed=True,master_graph_pdf_coverage_pct=100.,
            llm_citation_grounding_rate_pct=100.,llm_rag_sha256_verified_pct=100.,golden_je180_tests_passed_count=27)
        screened = result.final_state.with_updates(screens,graph=self.g,provenance="TEST ONLY")
        config = MDOConfig(design_vars=("fuel_pump_tau_s","fuel_pump_dead_time_s"),population_size=4,
            autonomous_iters_max=1,auto_scale_geometry=False,enable_slsqp_polish=False,use_pymoo_if_available=False)
        mdo = NSGA2Optimizer(self.g,pipeline=p).optimize(screened,config=config)
        self.assertTrue(mdo.pareto_front)
        s = mdo.pareto_front[0].state
        # 07–08. Build and preserve the selected revision.
        chain = build_geometry_chain(s,graph=self.g,catalog_repository=cat)
        self.assertFalse(chain.hot.assembly.validation.interference_warnings)
        self.assertTrue(generate_bom(s,chain,catalog_repository=cat))
        bundle = ProjectBundle(m.project_name,draft.mode,m,draft,s)
        ProjectWorkspace.save(self.root,bundle,graph=self.g)
        ws = ProjectWorkspace.open(self.root,graph=self.g)
        self.assertTrue(ws.ledger.verify_chain()[0])
        opts = dict(graph=self.g,ledger=ws.ledger,catalog_repository=cat)
        # 09–12. Real ZIP, importer and V2 audits, pending physical evidence.
        s = self.exchange(ws.bundle.current_state,m,cat,ws.ledger,"first")
        stages = self.workflow.evaluate(s,ledger=ws.ledger,catalog_repository=cat,quick=True)
        self.assertIn("HIL",stages[10].missing_evidence)
        self.assertEqual(stages[11].status,"BLOCKED")
        with self.assertRaisesRegex(ReleaseBlockedError,"Build Plate"):
            release_for_manufacturing(s,self.root/"early",**opts)
        self.assertFalse((self.root/"early").exists())
        draft_pkg = export_draft_package(s,self.root/"reports"/"draft",**opts)
        self.assertTrue(draft_pkg.verify())
        sample = next((draft_pkg.root/"cold").glob("*.stl"))
        self.assertTrue(sample.read_bytes()[:80].startswith(b"DRAFT_NOT_FOR_MANUFACTURING"))
        self.assertEqual(draft_pkg.status,"DRAFT_NOT_FOR_MANUFACTURING")
        # 13. New physical input makes the old audit unusable.
        edited = s.with_updates({"Tt4_K":s["Tt4_K"]+.1},graph=self.g)
        stages = self.workflow.evaluate(edited,ledger=ws.ledger,quick=True)
        for i in (8,9,11):
            self.assertIn("STALE",str(stages[i].missing_evidence))
        self.assertEqual(stages[-1].status,"BLOCKED")
        # 14. Re-solve, redispatch, sign and inspect the new revision.
        reset = edited.with_updates(build_3d_invalidation_updates(edited,self.g),graph=self.g)
        new = p.solve(reset).final_state
        s = self.exchange(new,m,cat,ws.ledger,"second")
        s = s.with_updates(dict(inherent_strain_cantilever_calibrated=True,qa_ngv_coldflow_bench_verified=True,
                          qa_open_combustor_lightoff_verified=True,mrr_freeze_requested=True),graph=self.g)
        signed,report,readiness = apply_design_freeze_hitl(s,graph=self.g,gate_engine=ASTGateEngine(self.g),
             engineer_id="TestEngineer",qa_hil_evidence=_valid_qa_hil_evidence(),audit_ledger=ws.ledger)
        self.assertTrue(readiness.ready,(readiness.summary,[x.gate_id for x in report.failed_hard_blocks()]))
        current = build_geometry_chain(signed,graph=self.g,catalog_repository=cat)
        self.assertNotEqual(current.manufacturing.geometry_sha256,chain.manufacturing.geometry_sha256)
        record_build_review(signed,ws.ledger,engineer_id="TestEngineer",build=dict(
            geometry_sha256=current.manufacturing.geometry_sha256,build_file_sha256="b"*64,
            extracted_build_params={k:signed[k] for k in BUILD_KEYS},gcode_runtime_write_locked=True))
        stages = self.workflow.evaluate(signed,ledger=ws.ledger,catalog_repository=cat)
        self.assertTrue(stages[-1].exit_criteria_met,stages[-1])
        self.assertFalse([x.title for x in stages if not x.exit_criteria_met])
        pkg = release_for_manufacturing(signed,self.root/"manufacturing"/"test",**opts)
        self.assertTrue(pkg.verify())
        for name in ("release_manifest.json","bom.json","bom.csv","gdt_stackup_report.json",
                     "process_and_inspection_plan.json","evidence_traceability.json","audit_ledger.jsonl",
                     "engineering_dossier/00_engineering_mfg_dossier.md"):
            self.assertTrue((pkg.root/name).is_file(),name)
        self.assertEqual(pkg.status,"RELEASED_FOR_MANUFACTURING")
        self.assertTrue(AuditLedger(pkg.root/"audit_ledger.jsonl").verify_chain()[0])
        rows = json.loads((pkg.root/"bom.json").read_bytes())
        self.assertTrue(all(x["approved_evidence"] and x["state_sha256"]==signed.state_sha256 for x in rows))
        self.assertTrue(all(x["mass_kg"]>0 for x in rows))
        # Same numerical design, altered auxiliary V2 report must never re-use the signature.
        from ..core.design_state import _deep_unfreeze
        from turbojet_studio.manufacturing.release_package import evidence_checks
        from turbojet_studio.core.verification_status import evaluate_verification_status
        audit = _deep_unfreeze(signed.auxiliary_context["remote_3d_contract_audit"])
        next(iter(audit["gates"].values()))["artifact_sha256"] = "0"*64
        altered = signed.with_updates({},graph=self.g,aux_updates={"remote_3d_contract_audit":audit})
        summary = evaluate_verification_status(altered,report,self.g)
        self.assertIn("CAE V2 audit SHA-256 mismatch",evidence_checks(altered,self.g,summary,ws.ledger)[0])
        for name in ("cold","manufacturing"):
            self.assertEqual(len(list((pkg.root/name).glob("*.stl"))),len(current.routes))
        (pkg.root/"bom.csv").write_text("modified")
        self.assertFalse(pkg.verify())
