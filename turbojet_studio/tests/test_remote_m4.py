"""Milestone M4 Verification Suite: Hybrid Remote Job Bundle v1.0, Safe Importer,
Deterministic CFD Forge (#060) 7-Gate Contract Auditor, SSH/TLS v1.1 Scaffold & Desktop UI.

Verifies:
  1. Job Bundle v1.0 export (`< 1 MB` / `< 1 MiB`), `manifest.json` + per-file `SHA-256`,
     `cloud/package_cloud_bundle.py` compatibility, mandatory HITL `remote_dispatch_hitl_approved`,
     and size/protected-directory/AI-actor blocks.
  2. Template drift audit (`job_bundle_template_drift_max_pct <= 0.1%`), IN718 hot-rotor lock
     violation catch, monitor-token catch, and read-only in-memory template sync for custom designs.
  3. Safe Importer fortress (`GATE-08-10`): path traversal (`../`, abs, drive, ADS), symlink,
     zip-bomb (ratio, stream cap, entry count), duplicate entries, manifest SHA-256 tamper,
     disallowed paths/extensions, and protected-tree refusal (0 files written on ANY breach).
  4. Deterministic CFD Forge (#060) 7-gate 3D Contract Auditor (`G3.1, G4.1-G4.5, G5.1`):
     planted CFD/FEA/ROSS faults (`mass_balance > 0.5%`, `y+ > 5.0`, boolean-only self-cert,
     creep/MSSI/ROSS log-dec failures) caught deterministically; absent gates stay `PENDING_3D_SOLVE`.
  5. Partial (2/7) -> Full (7/7) incremental 3D import transitioning `PENDING_3D_SOLVE -> ACCEPT`
     STRICTLY ONLY when full `Design Freeze HITL (GATE-08-14)` prerequisites pass.
  6. SSH/TLS v1.1 worker scaffold locking `remote_ssh_api_tls_mfa_enforced == True`.
  7. Headless Qt UI (`1366x768` quick LLM dock toggle, `<= 1280x720` min size, M4 buttons,
     `GateInspectorWidget` 7-gate updates, `AuditLedger` SHA-256 chain) + 100% read-only preservation
     of `JE-180`, `papers/` (118/118 PDFs), and `docs/software_specs/`.
"""

from __future__ import annotations

import csv
import gc
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import warnings
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtCore, QtWidgets

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.audit_ledger import AuditLedger
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.remote.contract_auditor import (
    ContractAuditError,
    REMOTE_3D_GATE_IDS,
    apply_contract_audit_to_state,
    apply_design_freeze_hitl,
    audit_3d_contracts,
)
from turbojet_studio.remote.job_bundle_v1 import (
    BUNDLE_SIZE_LIMIT_BYTES,
    JOB_BUNDLE_SCHEMA_VERSION,
    JobBundleError,
    JobBundleHITLRequiredError,
    JobBundleIntegrityError,
    JobBundleSizeLimitError,
    JobBundleTemplateDriftError,
    audit_template_drift,
    compute_manifest_body_sha256,
    export_job_bundle_v1,
    pack_results_bundle_v1,
    verify_job_bundle_v1,
)
from turbojet_studio.remote.safe_importer import (
    DisallowedEntryError,
    ManifestIntegrityError,
    ProtectedDirectoryError,
    SafeImportSecurityError,
    ZipBombError,
    ZipDuplicateEntryError,
    ZipPathTraversalError,
    ZipSymlinkError,
    safe_import_results_bundle,
)
from turbojet_studio.remote.ssh_worker_v1_1 import (
    RemoteWorkerNotActivatedError,
    SSHWorkerConfig,
    SSHWorkerSecurityError,
    SSHWorkerV1_1Client,
)
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import (
    build_je180_seed_state,
    compute_protected_tree_manifest,
    load_je180_golden_snapshot,
)
from turbojet_studio.ui.controller import StudioController
from turbojet_studio.ui.env_probe import BACKEND_OFFSCREEN_PNG
from turbojet_studio.ui.main_window import TurbojetMainWindow


def _pump_until(predicate, timeout_s: float = 15.0, step_ms: int = 10) -> bool:
    app = QtWidgets.QApplication.instance()
    assert app is not None
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, step_ms)
        if predicate():
            return True
        time.sleep(step_ms / 1000.0)
    app.processEvents()
    return bool(predicate())


def _write_passing_g31_and_g45(root: Path) -> None:
    """Create valid non-CFD partial 3D outputs: G3.1 STEP BRepCheck + G4.5 ROSS Timoshenko."""
    (root / "cad" / "step").mkdir(parents=True, exist_ok=True)
    (root / "fea").mkdir(parents=True, exist_ok=True)

    (root / "cad" / "step" / "je180_assembly.step").write_text(
        "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n",
        encoding="utf-8",
    )
    (root / "cad" / "step" / "step_brep_check.json").write_text(
        json.dumps(
            {
                "all_brep_valid": True,
                "failed_parts": [],
                "ngv_throat_3d_vs_1d_err_pct": 0.18,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (root / "fea" / "rotor_campbell_ross.json").write_text(
        json.dumps(
            {
                "mount_sweep": {
                    "soft_6MN": {
                        "K_MN_m": 6.0,
                        "margin_rigid_below_70pct_N_pct": 34.5,
                        "margin_bending_above_107pct_N_pct": 37.8,
                        "min_log_dec_at_107pct": 0.31,
                        "max_op_70_107pct_pp_G2_5_um": 1.4,
                    },
                    "nom_8MN": {
                        "K_MN_m": 8.0,
                        "margin_rigid_below_70pct_N_pct": 31.2,
                        "margin_bending_above_107pct_N_pct": 39.4,
                        "min_log_dec_at_107pct": 0.29,
                        "max_op_70_107pct_pp_G2_5_um": 1.1,
                    },
                },
                "bending_margin_ge_20pct": True,
                "rigid_margin_ge_20pct": True,
                "log_dec_gt_0_1": True,
                "iso1940_g25_pp_le_15um": True,
                "gate_G4_5_pass": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_passing_remaining_5_gates(root: Path) -> None:
    """Create valid live outputs for G4.1, G4.2, G4.3, G4.4 (with Inherent Strain) and G5.1."""
    (root / "cfd").mkdir(parents=True, exist_ok=True)
    (root / "fea").mkdir(parents=True, exist_ok=True)

    # G4.1 Compressor 3D CFD (SU2 RANS+URANS, wall-resolved y+ <= 1.0, mass_bal <= 0.3%)
    with (root / "cfd" / "compressor_map.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "N_pct",
                "PR_tt",
                "eta_is_tt",
                "SM_cfd_pct",
                "M_exit",
                "alpha_exit_deg",
                "y_plus_max",
                "mass_balance_err_pct",
                "grid_independence_delta_eta_pts",
                "tip_clearance_modeled",
                "cfd_urans_revolutions",
            ],
        )
        w.writeheader()
        w.writerow(
            {
                "N_pct": 100.0,
                "PR_tt": 4.48,
                "eta_is_tt": 0.792,
                "SM_cfd_pct": 17.8,
                "M_exit": 0.16,
                "alpha_exit_deg": 11.5,
                "y_plus_max": 0.85,
                "mass_balance_err_pct": 0.14,
                "grid_independence_delta_eta_pts": 0.24,
                "tip_clearance_modeled": "true",
                "cfd_urans_revolutions": 8,
            }
        )

    # G4.2 Combustor 3D Reacting CFD (OpenFOAM reactingFoam + P1)
    (root / "cfd" / "combustor_report.json").write_text(
        json.dumps(
            {
                "mass_energy_balance_pass": True,
                "dP_le_6pct": True,
                "eta_b_ge_96pct": True,
                "pattern_factor_le_035": True,
                "zero_flashback": True,
                "lbo_corners_stable": True,
                "mass_balance_err_pct": 0.18,
                "y_plus_max": 2.1,
                "comb_cfd_energy_err_pct": 0.42,
                "comb_cfd_otdf_actual": 0.21,
                "comb_cfd_rtdf_actual": 0.09,
                "comb_cfd_eta_b_actual": 0.968,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # G4.3 Turbine 3D CFD + CHT
    (root / "cfd" / "turbine_cht_report.json").write_text(
        json.dumps(
            {
                "ngv_flow_match_lt_1pct": True,
                "shaft_power_positive_all_corners": True,
                "eta_t_hot_ge_083": True,
                "rear_bearing_temp_lt_200C": True,
                "mass_balance_err_pct": 0.16,
                "y_plus_max": 1.65,
                "turb_cfd_grid_delta_eta_pts": 0.22,
                "turb_cfd_ngv_throat_err_pct": 0.25,
                "turb_cfd_eta_t_is_actual": 0.842,
                "turb_cfd_tip_clearance_modeled": True,
                "turb_cfd_fillet_modeled": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # G4.4 CalculiX 3D Cyclic FEA + Creep + Inherent Strain (IN713C, zero IN718)
    (root / "fea" / "structural_signoff.json").write_text(
        json.dumps(
            {
                "turbine_rotor_material": "IN713C_cast_HIP",
                "in718_used_on_turbine_rotor": False,
                "fea3d_c3d10_node_order_verified": True,
                "fea3d_hoop_area_weighted": True,
                "fea3d_min_burst_ratio": 1.31,
                "fea3d_min_goodman_MPa": 92.4,
                "campbell_imp_eo_margin_pct": 22.5,
                "campbell_turb_eo_margin_pct": 19.8,
                "campbell_diffuser_eo_margin_pct": 24.0,
                "burst_ratio_ge_1_20": True,
                "goodman_hcf_ge_68_95_MPa": True,
                "campbell_eo_margin_ge_15pct": True,
                "creep_lmp_ge_15h": True,
                "zero_rub_107pct": True,
                "calculix_3d_inherent_strain_verified": True,
                "pato_crack_index_mssi_max": 0.62,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # G5.1 OpenFOAM Wellborn S-Duct + Convergent Nozzle 3D CFD
    (root / "cfd" / "inlet_nozzle_report.json").write_text(
        json.dumps(
            {
                "wellborn_benchmark_validated": True,
                "pi_d_pass": True,
                "nozzle_Cj_ge_096": True,
                "sls_thrust_in_670_890N": True,
                "mass_balance_err_pct": 0.21,
                "y_plus_max": 2.4,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _valid_qa_hil_evidence() -> Dict[str, Any]:
    """Complete HIL + Build Plate #0 QA evidence satisfying GATE-06-13, GATE-07-10/11/12 & GATE-08-14."""
    return {
        "hil_verification_completed": True,
        "hil_fault_injection_pass_rate_pct": 100.0,
        "qa_build_plate_zero_qualified": True,
        "lpbf_relative_density_pct": 99.75,
        "lpbf_meltpool_D_over_W": 0.92,
        "lpbf_meltpool_D_over_t": 2.40,
        "lpbf_lof_overlap_index": 0.65,
        "lpbf_meltpool_L_over_W": 1.85,
        "qa_sem_laves_delta_chain_free": True,
        "qa_astm_e8_rt_ys_MPa": 1020.0,
        "qa_astm_e8_rt_elong_pct": 16.5,
        "qa_astm_e21_650C_ys_MPa": 835.0,
        "qa_astm_e21_650C_uts_MPa": 985.0,
        "qa_astm_e21_650C_elong_pct": 14.2,
        "qa_xy_z_anisotropy_max_pct": 4.5,
        "qa_ndt_ct_max_pore_um": 45.0,
    }


class TestMilestoneM4RemoteAndSignOff(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.graph = load_master_graph()
        cls.snap = load_je180_golden_snapshot(cls.graph.repo_root)
        cls.engine = ASTGateEngine(cls.graph)
        cls.pipeline = FastMDAPipeline(cls.graph, gate_engine=cls.engine, golden_snapshot=cls.snap)
        cls.seed_state = build_je180_seed_state(cls.graph, cls.snap)
        cls.solved_res = cls.pipeline.solve(cls.seed_state, auto_scale_geometry=False)
        cls.solved_state = cls.solved_res.final_state
        cls.protected_before = compute_protected_tree_manifest(
            cls.graph.repo_root,
            include_papers_all=True,
            include_software_specs=True,
        )

    def _cleanup_window(self, win: TurbojetMainWindow) -> None:
        win.close()
        win.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        gc.collect()

    # -----------------------------------------------------------------------
    # 1. Job Bundle v1.0 Export (< 1 MB, SHA-256 manifest, HITL, cloud parity)
    # -----------------------------------------------------------------------
    def test_01_export_job_bundle_v1_under_1mb_sha256_hitl_and_cloud_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_zip = tmp / "je180_job_bundle_v1.zip"

            # Must HARD-BLOCK without HITL approval
            with self.assertRaises(JobBundleHITLRequiredError):
                export_job_bundle_v1(
                    self.solved_state,
                    out_zip,
                    graph=self.graph,
                    hitl_approved=False,
                    engineer_id="brand_lead_eng",
                )
            self.assertFalse(out_zip.exists())

            # Must HARD-BLOCK AI / LLM / empty engineer IDs
            for bad_actor in ("", "   ", "cloud_llm", "gemini_agent", "openai_gpt", "mcp_bot", "auto_script"):
                with self.assertRaises(JobBundleHITLRequiredError, msg=f"Bad actor not blocked: {bad_actor!r}"):
                    export_job_bundle_v1(
                        self.solved_state,
                        out_zip,
                        graph=self.graph,
                        hitl_approved=True,
                        engineer_id=bad_actor,
                    )
            self.assertFalse(out_zip.exists())

            # Must REFUSE writing inside read-only protected trees
            for bad_target in (
                self.graph.repo_root / "cloud" / "illegal_bundle.zip",
                self.graph.repo_root / "papers" / "illegal_bundle.zip",
                self.graph.repo_root / "docs" / "software_specs" / "illegal_bundle.zip",
            ):
                with self.assertRaises(JobBundleError):
                    export_job_bundle_v1(
                        self.solved_state,
                        bad_target,
                        graph=self.graph,
                        hitl_approved=True,
                        engineer_id="brand_lead_eng",
                    )

            # Valid HITL export on Golden JE-180 solved state
            ledger = AuditLedger(repo_root=self.graph.repo_root)
            res = export_job_bundle_v1(
                self.solved_state,
                out_zip,
                graph=self.graph,
                hitl_approved=True,
                engineer_id="brand_lead_eng",
                decision_note="Approved for Colab + Cloud Ubuntu VM 3D verification",
                remote_worker_target="google_colab_or_ubuntu_vm",
                audit_ledger=ledger,
            )
            self.assertTrue(out_zip.is_file())
            self.assertLess(res.size_bytes, 1_000_000, f"Bundle exceeded 1 MB: {res.size_bytes} B")
            self.assertLessEqual(res.size_bytes, BUNDLE_SIZE_LIMIT_BYTES)
            self.assertLessEqual(res.size_pct_of_limit, 100.0)
            self.assertTrue(res.template_audit.passed)
            self.assertLessEqual(res.template_audit.max_drift_pct, 0.1)
            self.assertTrue(res.template_audit.in718_prohibition_verified)

            # Verify cryptographic manifest & 100% file SHA-256 parity
            ver = verify_job_bundle_v1(out_zip, require_upload_bundle=True)
            self.assertTrue(ver.valid, f"Verification errors: {ver.errors}")
            self.assertEqual(ver.schema_version, JOB_BUNDLE_SCHEMA_VERSION)
            self.assertEqual(ver.bundle_type, "upload_job_bundle_v1")
            self.assertEqual(ver.state_sha256, self.solved_state.state_sha256)
            self.assertEqual(ver.file_count, res.file_count)

            # Verify structural compatibility with cloud/package_cloud_bundle.py + zero papers/STL bloat
            names = set(ver.verified_files)
            self.assertFalse(any(n.startswith("papers/") for n in names))
            self.assertFalse(any(n.startswith("debug_output/") for n in names))
            self.assertFalse(any(n.lower().endswith((".stl", ".obj", ".pyc", ".zip")) for n in names))
            for must_have in (
                "configs/solver_contracts.yaml",
                "cycle/design_point.json",
                "aero1d/compressor_1d.json",
                "cad/cadquery/build_je180_assembly.py",
                "fea/calculix/impeller_cyclic.inp",
                "fea/calculix/turbine_rotor_cyclic.inp",
                "fea/calculix/run_3d_fea_pipeline.py",
                "fea/ross/run_je180_ross.py",
                "cfd/su2/compressor_rans.cfg",
                "cfd/su2/turbine_rans.cfg",
                "cfd/openfoam/combustor_reacting/system/controlDict",
                "cfd/openfoam/nozzle_and_sduct/system/controlDict",
                "cloud/setup_ubuntu_cloud_vm.sh",
                "scripts/setup_wsl2_stack.sh",
                "studio/design_state_snapshot.json",
            ):
                self.assertIn(must_have, names)

            self.assertEqual(len(res.manifest["data_gaps_p0_disclosed"]), 20)
            self.assertTrue(res.manifest["hitl_dispatch_approval"]["remote_dispatch_hitl_approved"])
            self.assertEqual(len(ledger), 1)
            self.assertEqual(ledger.entries[0].event_type, "REMOTE_JOB_BUNDLE_EXPORTED")

            # Oversized bundle (> 1 MiB) MUST raise JobBundleSizeLimitError and NOT leave a file on disk
            bloated_zip = tmp / "bloated.zip"
            incompressible = os.urandom(1_100_000)
            with self.assertRaises(JobBundleSizeLimitError):
                export_job_bundle_v1(
                    self.solved_state,
                    bloated_zip,
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    extra_entries={"studio/random_blob.bin": incompressible},
                )
            self.assertFalse(bloated_zip.exists())

    # -----------------------------------------------------------------------
    # 2. Template Drift (> 0.1%), IN718 Safety Lock & In-Memory Sync
    # -----------------------------------------------------------------------
    def test_02_template_drift_in718_lock_and_inmemory_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            tpl_copy = tmp / "tpl_workspace"
            # Copy ONLY the lightweight solver template/script directories into temp
            for d in ("configs", "cycle", "aero1d", "mech", "dfam", "cad/parablade", "cad/cadquery", "fea", "cfd", "control", "mfg", "scripts", "cloud"):
                src = self.graph.repo_root / d
                if src.exists():
                    shutil.copytree(
                        src,
                        tpl_copy / d,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.zip", "*.stl"),
                    )

            # (a) Perturb ROTATION_RATE by +0.5% (> 0.1% limit) -> JobBundleTemplateDriftError
            p_su2_c = tpl_copy / "cfd" / "su2" / "compressor_rans.cfg"
            orig_su2_c = p_su2_c.read_text(encoding="utf-8")
            p_su2_c.write_text(orig_su2_c.replace("6730.800", "6765.000"), encoding="utf-8")
            audit_bad_w = audit_template_drift(self.seed_state, tpl_copy)
            self.assertFalse(audit_bad_w.passed)
            self.assertGreater(audit_bad_w.max_drift_pct, 0.1)
            with self.assertRaises(JobBundleTemplateDriftError):
                export_job_bundle_v1(
                    self.seed_state,
                    tmp / "drift_blocked.zip",
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    template_root=tpl_copy,
                )
            p_su2_c.write_text(orig_su2_c, encoding="utf-8")

            # (b) Inject IN718 inside turbine_rotor_cyclic.inp (at 0% speed drift) -> HARD-BLOCKED!
            p_ccx_t = tpl_copy / "fea" / "calculix" / "turbine_rotor_cyclic.inp"
            orig_ccx_t = p_ccx_t.read_text(encoding="utf-8")
            p_ccx_t.write_text(orig_ccx_t.replace("IN713C_CAST_HIP", "IN718_LPBF"), encoding="utf-8")
            audit_718 = audit_template_drift(self.seed_state, tpl_copy)
            self.assertFalse(audit_718.passed)
            self.assertFalse(audit_718.in718_prohibition_verified)
            with self.assertRaises(JobBundleTemplateDriftError):
                export_job_bundle_v1(
                    self.seed_state,
                    tmp / "in718_blocked.zip",
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    template_root=tpl_copy,
                    sync_templates_from_state=True,  # Even sync MUST NOT bypass IN718 lock!
                )
            p_ccx_t.write_text(orig_ccx_t, encoding="utf-8")

            # (c) Missing required monitor token (MASSFLOW) -> blocked
            p_su2_c.write_text(orig_su2_c.replace("MASSFLOW", "REMOVED_MON"), encoding="utf-8")
            with self.assertRaises(JobBundleTemplateDriftError):
                export_job_bundle_v1(
                    self.seed_state,
                    tmp / "missing_mon.zip",
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    template_root=tpl_copy,
                )
            p_su2_c.write_text(orig_su2_c, encoding="utf-8")

            # (c2) NaN in OpenFOAM YAML BC must fail closed (cannot bypass NaN > 0.1 == False!)
            p_of_comb = tpl_copy / "cfd" / "openfoam" / "combustor_reacting" / "0" / "boundary_conditions_JE180.yaml"
            orig_of_comb = p_of_comb.read_text(encoding="utf-8")
            p_of_comb.write_text(orig_of_comb.replace("451402.88", ".nan"), encoding="utf-8")
            audit_nan = audit_template_drift(self.seed_state, tpl_copy)
            self.assertFalse(audit_nan.passed)
            with self.assertRaises(JobBundleTemplateDriftError):
                export_job_bundle_v1(
                    self.seed_state,
                    tmp / "nan_bc.zip",
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    template_root=tpl_copy,
                )
            p_of_comb.write_text(orig_of_comb, encoding="utf-8")

            # (d) Custom 150 N solved state: fails static JE-180 drift, succeeds with in-memory sync
            seed_150 = self.seed_state.with_updates(
                {"F_sls_target_N": 150.0, "PR_c": 3.4, "Tt4_K": 1150.0, "OD_max_m": 0.135},
                graph=self.graph,
            )
            solved_150 = self.pipeline.solve(seed_150, auto_scale_geometry=True, validate_ranges=False).final_state
            with self.assertRaises(JobBundleTemplateDriftError):
                export_job_bundle_v1(
                    solved_150,
                    tmp / "150n_unsynced.zip",
                    graph=self.graph,
                    hitl_approved=True,
                    engineer_id="brand_lead_eng",
                    template_root=tpl_copy,
                    sync_templates_from_state=False,
                )
            res_150 = export_job_bundle_v1(
                solved_150,
                tmp / "150n_synced.zip",
                graph=self.graph,
                hitl_approved=True,
                engineer_id="brand_lead_eng",
                template_root=tpl_copy,
                sync_templates_from_state=True,
            )
            self.assertLessEqual(res_150.template_audit.max_drift_pct, 0.1)
            # Disk templates in tpl_copy remained untouched!
            self.assertEqual(p_su2_c.read_text(encoding="utf-8"), orig_su2_c)

            # (e) Tampering 1 byte inside exported ZIP fails verify_job_bundle_v1
            tampered = tmp / "tampered.zip"
            with zipfile.ZipFile(tmp / "150n_synced.zip", "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info)
                    if info.filename == "configs/solver_contracts.yaml":
                        data = data + b"\n# tampered\n"
                    zout.writestr(info, data)
            ver_bad = verify_job_bundle_v1(tampered)
            self.assertFalse(ver_bad.valid)
            self.assertTrue(any("SHA-256 mismatch" in e for e in ver_bad.errors))

    # -----------------------------------------------------------------------
    # 3. Safe Importer Fortress (Traversal, Symlink, Zip-Bomb, Tamper, Allowlist)
    # -----------------------------------------------------------------------
    def test_03_safe_importer_blocks_traversal_symlink_zipbomb_tamper_and_disallowed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src_ok = tmp / "src_ok"
            _write_passing_g31_and_g45(src_ok)
            valid_zip = tmp / "valid_results.zip"
            pack_results_bundle_v1(src_ok, valid_zip, state_sha256=self.solved_state.state_sha256)

            # (a) Valid SHA-256 signed archive imports cleanly
            out_ok = tmp / "extract_ok"
            imp = safe_import_results_bundle(
                valid_zip,
                out_ok,
                repo_root=self.graph.repo_root,
                expected_state_sha256=self.solved_state.state_sha256,
            )
            self.assertTrue(imp.manifest_verified)
            self.assertIn("cad/step/step_brep_check.json", imp.extracted_files)
            self.assertIn("fea/rotor_campbell_ross.json", imp.extracted_files)
            self.assertTrue((out_ok / "cad" / "step" / "step_brep_check.json").is_file())

            # (b) Protected read-only directory refusal
            for prot_dir in (
                self.graph.repo_root / "fea",
                self.graph.repo_root / "cfd",
                self.graph.repo_root / "papers" / "tmp_extract",
                self.graph.repo_root / "docs" / "software_specs" / "tmp_extract",
            ):
                with self.assertRaises(ProtectedDirectoryError):
                    safe_import_results_bundle(valid_zip, prot_dir, repo_root=self.graph.repo_root)

            # (c) Path traversal / absolute / drive / ADS / control-char / Windows reserved attacks (0 files written!)
            for idx, bad_name in enumerate(
                (
                    "../escape.json",
                    "cfd/../../escape.json",
                    "/etc/passwd.json",
                    "C:/Windows/evil.json",
                    "cfd/report.json:evil_ads",
                    "cfd/bad\nname.json",
                    "cfd/bad\x07name.json",
                    "cfd/CON.json",
                )
            ):
                z_trav = tmp / f"trav_{idx}.zip"
                with zipfile.ZipFile(z_trav, "w") as zf:
                    zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
                    zf.writestr(bad_name, '{"evil": true}')
                dst = tmp / f"dst_trav_{idx}"
                with self.assertRaises(ZipPathTraversalError, msg=f"Traversal bypassed: {bad_name!r}"):
                    safe_import_results_bundle(z_trav, dst, repo_root=self.graph.repo_root, require_manifest=False)
                self.assertFalse(dst.exists(), "Zero files may be created on path traversal error!")

            # (d) Symlink entry attack (0 files written!)
            z_sym = tmp / "symlink.zip"
            with zipfile.ZipFile(z_sym, "w") as zf:
                zi = zipfile.ZipInfo("fea/link.json")
                zi.create_system = 3  # Unix
                zi.external_attr = (0o120777 & 0xFFFF) << 16  # S_IFLNK
                zf.writestr(zi, "/etc/passwd")
            dst_sym = tmp / "dst_sym"
            with self.assertRaises(ZipSymlinkError):
                safe_import_results_bundle(z_sym, dst_sym, repo_root=self.graph.repo_root, require_manifest=False)
            self.assertFalse(dst_sym.exists())

            # (e) Zip-bomb: high compression ratio (> 100x)
            z_ratio = tmp / "bomb_ratio.zip"
            with zipfile.ZipFile(z_ratio, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                zf.writestr("cfd/combustor_report.json", b"0" * (2 * 1024 * 1024))
            dst_bomb1 = tmp / "dst_bomb1"
            with self.assertRaises(ZipBombError):
                safe_import_results_bundle(z_ratio, dst_bomb1, repo_root=self.graph.repo_root, require_manifest=False)
            self.assertFalse(dst_bomb1.exists())

            # (f) Zip-bomb: single-file & total size cap exceeded (low-ratio random-ish bytes)
            z_big = tmp / "bomb_size.zip"
            with zipfile.ZipFile(z_big, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("cfd/combustor_report.json", b"A" * 50_000)
            dst_bomb2 = tmp / "dst_bomb2"
            with self.assertRaises(ZipBombError):
                safe_import_results_bundle(
                    z_big,
                    dst_bomb2,
                    repo_root=self.graph.repo_root,
                    require_manifest=False,
                    max_single_file_bytes=10_000,
                )
            self.assertFalse(dst_bomb2.exists())

            # (g) Zip-bomb: excessive entry count
            z_many = tmp / "bomb_entries.zip"
            with zipfile.ZipFile(z_many, "w") as zf:
                for i in range(15):
                    zf.writestr(f"cfd/r{i}.json", "{}")
            with self.assertRaises(ZipBombError):
                safe_import_results_bundle(
                    z_many,
                    tmp / "dst_many",
                    repo_root=self.graph.repo_root,
                    require_manifest=False,
                    max_entries=10,
                )

            # (h) Duplicate & Windows case-colliding ZIP entry smuggling
            z_dup = tmp / "dup.zip"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(z_dup, "w") as zf:
                    zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
                    zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": false}')
            with self.assertRaises(ZipDuplicateEntryError):
                safe_import_results_bundle(z_dup, tmp / "dst_dup", repo_root=self.graph.repo_root, require_manifest=False)

            z_case_dup = tmp / "case_dup.zip"
            with zipfile.ZipFile(z_case_dup, "w") as zf:
                zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
                zf.writestr("CAD/STEP/step_brep_check.json", '{"all_brep_valid": false}')
            with self.assertRaises(ZipDuplicateEntryError):
                safe_import_results_bundle(
                    z_case_dup, tmp / "dst_case_dup", repo_root=self.graph.repo_root, require_manifest=False
                )

            # (h2) Cumulative multi-file zip-bomb exceeds max_total_uncompressed_bytes
            z_cum = tmp / "bomb_cum.zip"
            with zipfile.ZipFile(z_cum, "w", compression=zipfile.ZIP_STORED) as zf:
                for i in range(5):
                    zf.writestr(f"cfd/part_{i}.json", b"{" + b" " * 24_998 + b"}")
            with self.assertRaises(ZipBombError):
                safe_import_results_bundle(
                    z_cum,
                    tmp / "dst_cum",
                    repo_root=self.graph.repo_root,
                    require_manifest=False,
                    max_single_file_bytes=50_000,
                    max_total_uncompressed_bytes=100_000,
                )
            self.assertFalse((tmp / "dst_cum").exists())

            # (i) Manifest SHA-256 tampering (file content modified, metadata modified, extra file, missing manifest)
            z_tamper_file = tmp / "tamper_file.zip"
            with zipfile.ZipFile(valid_zip, "r") as zin, zipfile.ZipFile(z_tamper_file, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info)
                    if info.filename == "cad/step/step_brep_check.json":
                        data = b'{"all_brep_valid": false}'
                    zout.writestr(info, data)
            dst_tf = tmp / "dst_tf"
            with self.assertRaises(ManifestIntegrityError):
                safe_import_results_bundle(z_tamper_file, dst_tf, repo_root=self.graph.repo_root)
            self.assertFalse(dst_tf.exists())

            z_tamper_meta = tmp / "tamper_meta.zip"
            with zipfile.ZipFile(valid_zip, "r") as zin, zipfile.ZipFile(z_tamper_meta, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info)
                    if info.filename == "manifest.json":
                        m = json.loads(data.decode("utf-8"))
                        m["remote_worker_target"] = "spoofed_host"
                        data = json.dumps(m).encode("utf-8")
                    zout.writestr(info, data)
            with self.assertRaises(ManifestIntegrityError):
                safe_import_results_bundle(z_tamper_meta, tmp / "dst_tm", repo_root=self.graph.repo_root)

            z_extra = tmp / "tamper_extra.zip"
            with zipfile.ZipFile(valid_zip, "r") as zin, zipfile.ZipFile(z_extra, "w") as zout:
                for info in zin.infolist():
                    zout.writestr(info, zin.read(info))
                zout.writestr("cfd/injected_unmanifested.json", "{}")
            with self.assertRaises(ManifestIntegrityError):
                safe_import_results_bundle(z_extra, tmp / "dst_ex", repo_root=self.graph.repo_root)

            z_no_man = tmp / "no_manifest.zip"
            with zipfile.ZipFile(z_no_man, "w") as zf:
                zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
            with self.assertRaises(ManifestIntegrityError):
                safe_import_results_bundle(z_no_man, tmp / "dst_nm", repo_root=self.graph.repo_root, require_manifest=True)

            # (j) Disallowed files (.py, .sh, .stl) blocked strictly & skipped cleanly when strict_allowlist=False
            z_dis = tmp / "disallowed.zip"
            with zipfile.ZipFile(z_dis, "w") as zf:
                zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
                zf.writestr("fea/evil_override.py", "import os; os.system('calc')")
            dst_dis1 = tmp / "dst_dis1"
            with self.assertRaises(DisallowedEntryError):
                safe_import_results_bundle(
                    z_dis, dst_dis1, repo_root=self.graph.repo_root, require_manifest=False, strict_allowlist=True
                )
            self.assertFalse(dst_dis1.exists())

            dst_dis2 = tmp / "dst_dis2"
            imp_skip = safe_import_results_bundle(
                z_dis, dst_dis2, repo_root=self.graph.repo_root, require_manifest=False, strict_allowlist=False
            )
            self.assertTrue((dst_dis2 / "cad" / "step" / "step_brep_check.json").is_file())
            self.assertFalse((dst_dis2 / "fea" / "evil_override.py").exists())
            self.assertEqual(len(imp_skip.skipped_entries), 1)

    # -----------------------------------------------------------------------
    # 4. Deterministic CFD Forge (#060) Contract Auditor & Planted Faults
    # -----------------------------------------------------------------------
    def test_04_contract_auditor_cfd_forge_planted_faults_and_honest_pending(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)

            # Empty directory -> all 7 gates honestly PENDING_3D_SOLVE
            empty_dir = tmp / "empty"
            empty_dir.mkdir()
            rep_empty = audit_3d_contracts(empty_dir, repo_root=self.graph.repo_root)
            self.assertEqual(rep_empty.queue_count, 7)
            self.assertEqual(rep_empty.passed_count, 0)
            self.assertEqual(rep_empty.pending_count, 7)
            self.assertEqual(rep_empty.rejected_count, 0)
            self.assertEqual(rep_empty.overall_contract_verdict, "PENDING_3D_SOLVE")
            for gid in REMOTE_3D_GATE_IDS:
                self.assertEqual(rep_empty.gate(gid).status, "PENDING_3D_SOLVE")

            # Planted Fault 1: G4.1 mass_balance = 0.85% (> 0.5%) -> REJECT + GATE-08-11 FAIL
            d_mbal = tmp / "fault_mbal"
            _write_passing_remaining_5_gates(d_mbal)
            p_csv = d_mbal / "cfd" / "compressor_map.csv"
            p_csv.write_text(p_csv.read_text(encoding="utf-8").replace("0.14", "0.85"), encoding="utf-8")
            rep_mb = audit_3d_contracts(d_mbal, repo_root=self.graph.repo_root)
            self.assertEqual(rep_mb.gate("G4_1_compressor_3d_cfd").status, "REJECT")
            self.assertEqual(rep_mb.overall_contract_verdict, "REJECT")
            st_mb = apply_contract_audit_to_state(self.solved_state, rep_mb, graph=self.graph)
            gr_mb = self.engine.evaluate_all(st_mb)
            self.assertFalse(gr_mb.by_id("GATE-08-11").passed)
            self.assertEqual(gr_mb.overall_verdict, "REJECT")

            # Planted Fault 2: G4.3 y+ = 6.4 (> 5.0) -> REJECT + GATE-08-11 FAIL
            d_yp = tmp / "fault_yplus"
            _write_passing_remaining_5_gates(d_yp)
            p_t = d_yp / "cfd" / "turbine_cht_report.json"
            tdoc = json.loads(p_t.read_text(encoding="utf-8"))
            tdoc["y_plus_max"] = 6.4
            p_t.write_text(json.dumps(tdoc), encoding="utf-8")
            rep_yp = audit_3d_contracts(d_yp, repo_root=self.graph.repo_root)
            self.assertEqual(rep_yp.gate("G4_3_turbine_3d_cfd_cht").status, "REJECT")
            st_yp = apply_contract_audit_to_state(self.solved_state, rep_yp, graph=self.graph)
            gr_yp = self.engine.evaluate_all(st_yp)
            self.assertFalse(gr_yp.by_id("GATE-08-11").passed)
            self.assertEqual(gr_yp.overall_verdict, "REJECT")

            # Planted Fault 3: G4.2 boolean-only self-certification WITHOUT live numeric mass_balance / y+
            d_bool = tmp / "fault_bool_only"
            (d_bool / "cfd").mkdir(parents=True)
            (d_bool / "cfd" / "combustor_report.json").write_text(
                json.dumps(
                    {
                        "mass_energy_balance_pass": True,
                        "dP_le_6pct": True,
                        "eta_b_ge_96pct": True,
                        "pattern_factor_le_035": True,
                        "zero_flashback": True,
                        "lbo_corners_stable": True,
                    }
                ),
                encoding="utf-8",
            )
            rep_bool = audit_3d_contracts(d_bool, repo_root=self.graph.repo_root)
            self.assertEqual(rep_bool.gate("G4_2_combustor_3d_reacting_cfd").status, "REJECT")
            st_bool = apply_contract_audit_to_state(self.solved_state, rep_bool, graph=self.graph)
            self.assertEqual(self.engine.evaluate_all(st_bool).overall_verdict, "REJECT")

            # Planted Fault 4: G4.5 forged gate_G4_5_pass=True with live log_dec=0.04 (<= 0.10)
            d_ross = tmp / "fault_ross"
            _write_passing_g31_and_g45(d_ross)
            p_r = d_ross / "fea" / "rotor_campbell_ross.json"
            rdoc = json.loads(p_r.read_text(encoding="utf-8"))
            rdoc["mount_sweep"]["soft_6MN"]["min_log_dec_at_107pct"] = 0.04
            p_r.write_text(json.dumps(rdoc), encoding="utf-8")
            rep_r = audit_3d_contracts(d_ross, repo_root=self.graph.repo_root)
            self.assertEqual(rep_r.gate("G4_5_ross_timoshenko").status, "REJECT")
            self.assertFalse(rep_r.remote_ross_completed)
            st_r = apply_contract_audit_to_state(self.solved_state, rep_r, graph=self.graph)
            gr_r = self.engine.evaluate_all(st_r)
            self.assertFalse(gr_r.by_id("GATE-05-07").passed)
            self.assertEqual(gr_r.overall_verdict, "REJECT")

            # Planted Fault 5: G4.4 creep_lmp_ge_15h=False (JE-180 P0 creep gap) & MSSI >= 1.0
            d_fea = tmp / "fault_fea"
            _write_passing_remaining_5_gates(d_fea)
            p_f = d_fea / "fea" / "structural_signoff.json"
            fdoc = json.loads(p_f.read_text(encoding="utf-8"))
            fdoc["creep_lmp_ge_15h"] = False
            fdoc["pato_crack_index_mssi_max"] = 1.18
            p_f.write_text(json.dumps(fdoc), encoding="utf-8")
            rep_f = audit_3d_contracts(d_fea, repo_root=self.graph.repo_root)
            self.assertEqual(rep_f.gate("G4_4_3d_fea_campbell_creep").status, "REJECT")
            self.assertFalse(rep_f.calculix_3d_inherent_strain_verified)
            st_f = apply_contract_audit_to_state(self.solved_state, rep_f, graph=self.graph)
            gr_f = self.engine.evaluate_all(st_f)
            self.assertFalse(gr_f.by_id("GATE-07-09").passed)
            self.assertEqual(gr_f.overall_verdict, "REJECT")

            # Planted Fault 6: G4.1 good 100% N row hiding bad 90% N off-design speedline row (y+=8.2, mbal=1.1%)
            d_off = tmp / "fault_offdesign_csv"
            _write_passing_remaining_5_gates(d_off)
            with (d_off / "cfd" / "compressor_map.csv").open("a", newline="", encoding="utf-8") as fh:
                fh.write("90.0,3.80,0.77,18.0,0.15,10.0,8.2,1.10,0.20,true,8\n")
            rep_off = audit_3d_contracts(d_off, repo_root=self.graph.repo_root)
            self.assertEqual(rep_off.gate("G4_1_compressor_3d_cfd").status, "REJECT")
            self.assertGreater(float(rep_off.cfd_mass_balance_err_max_pct or 0.0), 0.5)
            self.assertGreater(float(rep_off.cfd_yplus_max or 0.0), 5.0)

            # Planted Fault 7: Separate fea/inherent_strain_report.json with MSSI >= 1.0 overrides passing structural_signoff
            d_inh = tmp / "fault_inh_sep"
            _write_passing_remaining_5_gates(d_inh)
            (d_inh / "fea" / "inherent_strain_report.json").write_text(
                json.dumps({"calculix_3d_inherent_strain_verified": True, "pato_crack_index_mssi_max": 1.07}),
                encoding="utf-8",
            )
            rep_inh = audit_3d_contracts(d_inh, repo_root=self.graph.repo_root)
            self.assertEqual(rep_inh.gate("G4_4_3d_fea_campbell_creep").status, "REJECT")
            self.assertFalse(rep_inh.calculix_3d_inherent_strain_verified)

    # -----------------------------------------------------------------------
    # 5. Partial (2/7) -> Full (7/7) 3D Import + Design Freeze HITL -> ACCEPT
    # -----------------------------------------------------------------------
    def test_05_partial_then_full_7_gates_and_design_freeze_hitl_pending_to_accept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ledger = AuditLedger(ledger_path=tmp / "m4_signoff.jsonl", repo_root=self.graph.repo_root)

            # Step 1: Export Remote Job Bundle v1.0 with HITL #2
            exp_res = export_job_bundle_v1(
                self.solved_state,
                tmp / "bundle_v1.zip",
                graph=self.graph,
                hitl_approved=True,
                engineer_id="brand_lead_eng",
                audit_ledger=ledger,
            )
            state_after_export = self.solved_state.with_updates(
                {
                    "remote_dispatch_hitl_approved": True,
                    "job_bundle_manifest_sha256_verified": True,
                    "job_bundle_size_max_pct_limit": round(exp_res.size_pct_of_limit, 3),
                    "job_bundle_template_drift_max_pct": round(exp_res.template_audit.max_drift_pct, 6),
                },
                graph=self.graph,
            )
            rep_exp = self.engine.evaluate_all(state_after_export)
            self.assertTrue(rep_exp.by_id("GATE-08-10").passed)
            self.assertEqual(rep_exp.overall_verdict, "PENDING_3D_SOLVE")

            # Step 2: Partial 2/7 import (G3.1 + G4.5 ROSS) -> stays PENDING_3D_SOLVE honestly!
            src_part = tmp / "src_partial"
            _write_passing_g31_and_g45(src_part)
            z_part = tmp / "results_partial.zip"
            pack_results_bundle_v1(src_part, z_part, state_sha256=state_after_export.state_sha256)

            stage_dir = tmp / "staging"
            safe_import_results_bundle(z_part, stage_dir, repo_root=self.graph.repo_root, audit_ledger=ledger)
            audit_part = audit_3d_contracts(stage_dir, repo_root=self.graph.repo_root, audit_ledger=ledger)
            self.assertEqual(audit_part.passed_count, 2)
            self.assertEqual(audit_part.pending_count, 5)
            self.assertEqual(audit_part.rejected_count, 0)
            self.assertTrue(audit_part.remote_ross_completed)
            self.assertEqual(audit_part.overall_contract_verdict, "PENDING_3D_SOLVE")

            state_part = apply_contract_audit_to_state(state_after_export, audit_part, graph=self.graph)
            gr_part = self.engine.evaluate_all(state_part)
            self.assertEqual(gr_part.hard_block_failed, 0)
            self.assertTrue(gr_part.by_id("GATE-08-11").passed)
            self.assertEqual(gr_part.overall_verdict, "PENDING_3D_SOLVE")

            # Premature Design Freeze on partial 2/7 -> GATE-08-14 FAIL -> REJECT
            _st_pre, gr_pre, rdy_pre = apply_design_freeze_hitl(
                state_part,
                graph=self.graph,
                gate_engine=self.engine,
                engineer_id="brand_lead_eng",
                signed=True,
                audit_ledger=ledger,
            )
            self.assertFalse(rdy_pre.ready)
            self.assertFalse(gr_pre.by_id("GATE-08-14").passed)
            self.assertEqual(gr_pre.overall_verdict, "REJECT")

            # Step 3: Incremental import of remaining 5/7 gates -> all 7/7 PASS, 0 pending!
            src_rest = tmp / "src_rest"
            _write_passing_remaining_5_gates(src_rest)
            z_rest = tmp / "results_rest.zip"
            pack_results_bundle_v1(src_rest, z_rest, state_sha256=state_part.state_sha256)

            safe_import_results_bundle(z_rest, stage_dir, repo_root=self.graph.repo_root, audit_ledger=ledger)
            audit_full = audit_3d_contracts(stage_dir, repo_root=self.graph.repo_root, audit_ledger=ledger)
            self.assertEqual(audit_full.passed_count, 7)
            self.assertEqual(audit_full.pending_count, 0)
            self.assertEqual(audit_full.rejected_count, 0)
            self.assertEqual(audit_full.overall_contract_verdict, "PASS_3D_ALL_7")
            self.assertIsNotNone(audit_full.cfd_mass_balance_err_max_pct)
            self.assertLessEqual(float(audit_full.cfd_mass_balance_err_max_pct), 0.5)
            self.assertIsNotNone(audit_full.cfd_yplus_max)
            self.assertLessEqual(float(audit_full.cfd_yplus_max), 5.0)
            self.assertTrue(audit_full.remote_ross_completed)
            self.assertTrue(audit_full.remote_3d_fea_completed)
            self.assertTrue(audit_full.calculix_3d_inherent_strain_verified)

            state_7of7 = apply_contract_audit_to_state(state_part, audit_full, graph=self.graph)
            gr_7of7 = self.engine.evaluate_all(state_7of7)
            self.assertEqual(
                gr_7of7.hard_block_failed,
                0,
                f"Unexpected HB failures on 7/7 3D import: {[(r.gate_id, r.error_detail) for r in gr_7of7.failed_hard_blocks()]}",
            )
            self.assertTrue(gr_7of7.by_id("GATE-08-11").passed)
            # CRITICAL GATE-08-14 GUARD: even at 7/7 3D PASS, verdict MUST NOT become ACCEPT without Design Freeze HITL!
            self.assertEqual(gr_7of7.overall_verdict, "PENDING_3D_SOLVE")

            # Step 4: AI actor blocked; illegal QA injection blocked; missing HIL/BP0 rejected
            with self.assertRaises(JobBundleHITLRequiredError):
                apply_design_freeze_hitl(
                    state_7of7,
                    graph=self.graph,
                    gate_engine=self.engine,
                    engineer_id="gemini_llm_agent",
                    signed=True,
                )
            with self.assertRaises(ContractAuditError):
                apply_design_freeze_hitl(
                    state_7of7,
                    graph=self.graph,
                    gate_engine=self.engine,
                    engineer_id="brand_lead_eng",
                    signed=True,
                    qa_hil_evidence={"in718_rotor_allowed": True},
                )
            _st_nohil, gr_nohil, rdy_nohil = apply_design_freeze_hitl(
                state_7of7,
                graph=self.graph,
                gate_engine=self.engine,
                engineer_id="brand_lead_eng",
                signed=True,
            )
            self.assertFalse(rdy_nohil.ready)
            self.assertFalse(gr_nohil.by_id("GATE-08-14").passed)
            self.assertEqual(gr_nohil.overall_verdict, "REJECT")

            # Step 5: Full Human Engineer Design Freeze HITL with HIL + Build Plate #0 -> ACCEPT!
            state_acc, gr_acc, rdy_acc = apply_design_freeze_hitl(
                state_7of7,
                graph=self.graph,
                gate_engine=self.engine,
                engineer_id="brand_lead_eng",
                signed=True,
                decision_note="Full 3D + Inherent Strain + HIL + Build Plate #0 Design Freeze",
                qa_hil_evidence=_valid_qa_hil_evidence(),
                audit_ledger=ledger,
            )
            self.assertTrue(rdy_acc.ready, rdy_acc.summary)
            self.assertEqual(gr_acc.hard_block_passed, 102)
            self.assertEqual(gr_acc.hard_block_failed, 0)
            self.assertTrue(gr_acc.by_id("GATE-08-14").passed)
            self.assertTrue(gr_acc.by_id("GATE-08-15").passed)
            self.assertEqual(state_acc["system_tr_level_current"], 6)
            self.assertEqual(gr_acc.overall_verdict, "ACCEPT")

            ok_chain, errs = ledger.verify_chain(reload_from_disk=True)
            self.assertTrue(ok_chain, f"M4 audit ledger hash chain failed: {errs}")

    # -----------------------------------------------------------------------
    # 6. SSH/TLS Remote Worker v1.1 Scaffold (`remote_ssh_api_tls_mfa_enforced == True`)
    # -----------------------------------------------------------------------
    def test_06_ssh_worker_v1_1_tls_mfa_lock_and_mock_lifecycle(self) -> None:
        # Must HARD-BLOCK disabled TLS+MFA, TLS < 1.3, password auth, disabled host check, bad host/path
        bad_configs = [
            SSHWorkerConfig(host="vm.example.com", username="eng", remote_ssh_api_tls_mfa_enforced=False),
            SSHWorkerConfig(host="vm.example.com", username="eng", tls_min_version="TLSv1.2"),
            SSHWorkerConfig(host="vm.example.com", username="eng", auth_mode="password_only"),
            SSHWorkerConfig(host="vm.example.com", username="eng", strict_host_key_checking=False),
            SSHWorkerConfig(host="vm.example.com", username="eng", key_storage_mode="plaintext_in_repo"),
            SSHWorkerConfig(host="vm.example.com; rm -rf /", username="eng"),
            SSHWorkerConfig(host="vm.example.com", username="eng", remote_work_dir="~/jobs/../../etc"),
            SSHWorkerConfig(host="vm.example.com", username="eng", port=99999),
            SSHWorkerConfig(host="vm.example.com", username="eng", job_timeout_s=10.0),
            SSHWorkerConfig(host="-----BEGIN PRIVATE KEY-----", username="eng"),
        ]
        for cfg in bad_configs:
            with self.assertRaises(SSHWorkerSecurityError, msg=f"Unsafe SSH config not blocked: {cfg}"):
                cfg.validate()

        good_cfg = SSHWorkerConfig(
            host="gpu-vm-01.cloud.internal",
            username="turbojet_eng",
            port=22,
            target="google_colab_or_ubuntu_vm",
            auth_mode="ssh_ed25519_key_plus_mfa",
            tls_min_version="TLSv1.3",
            remote_ssh_api_tls_mfa_enforced=True,
        )
        good_cfg.validate(self.solved_state)

        # Must also block if DesignState itself has remote_ssh_api_tls_mfa_enforced == False
        bad_state = self.solved_state.with_updates(
            {"remote_ssh_api_tls_mfa_enforced": False}, graph=self.graph, validate_ranges=False
        )
        with self.assertRaises(SSHWorkerSecurityError):
            good_cfg.validate(bad_state)

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bzip = tmp / "upload_v1.zip"
            export_job_bundle_v1(
                self.solved_state,
                bzip,
                graph=self.graph,
                hitl_approved=True,
                engineer_id="brand_lead_eng",
            )

            # Without live transport (MVP v1.0), raises RemoteWorkerNotActivatedError cleanly
            offline_client = SSHWorkerV1_1Client(good_cfg, repo_root=self.graph.repo_root)
            self.assertFalse(offline_client.is_live_transport_configured)
            with self.assertRaises(RemoteWorkerNotActivatedError):
                offline_client.submit_job_bundle(
                    bzip, state=self.solved_state, hitl_approved=True, engineer_id="brand_lead_eng"
                )
            with self.assertRaises(RemoteWorkerNotActivatedError):
                offline_client.poll_status("job-1")

            # With injectable mock transport: enforces HITL, human actor, bundle SHA-256 & full lifecycle
            calls: List[str] = []
            mock_res_zip = tmp / "fetched_results.zip"
            src_r = tmp / "src_r"
            _write_passing_g31_and_g45(src_r)
            pack_results_bundle_v1(src_r, mock_res_zip)

            def _mock_transport(op: str, payload: Mapping[str, Any]) -> Mapping[str, Any]:
                calls.append(op)
                if op == "submit":
                    assert payload["tls_mfa_enforced"] is True
                    return {"job_id": "vm-job-0042", "status": "QUEUED"}
                if op == "poll":
                    return {"status": "COMPLETED", "progress_pct": 100.0, "message": "All 7 solvers finished"}
                if op == "fetch":
                    shutil.copyfile(mock_res_zip, Path(payload["dest_zip"]))
                    return {"results_zip": payload["dest_zip"]}
                if op == "cancel":
                    return {"status": "CANCELLED", "progress_pct": 0.0, "message": "Cancelled by user"}
                raise AssertionError(op)

            ledger = AuditLedger(repo_root=self.graph.repo_root)
            client = SSHWorkerV1_1Client(
                good_cfg, transport=_mock_transport, repo_root=self.graph.repo_root, audit_ledger=ledger
            )
            with self.assertRaises(JobBundleHITLRequiredError):
                client.submit_job_bundle(
                    bzip, state=self.solved_state, hitl_approved=False, engineer_id="brand_lead_eng"
                )
            with self.assertRaises(JobBundleHITLRequiredError):
                client.submit_job_bundle(
                    bzip, state=self.solved_state, hitl_approved=True, engineer_id="claude_agent"
                )
            handle = client.submit_job_bundle(
                bzip, state=self.solved_state, hitl_approved=True, engineer_id="brand_lead_eng"
            )
            self.assertEqual(handle.job_id, "vm-job-0042")
            st = client.poll_status(handle.job_id)
            self.assertEqual(st.status, "COMPLETED")
            fetched = client.fetch_results_bundle(handle.job_id, tmp / "downloaded_res.zip")
            self.assertTrue(fetched.is_file())
            can = client.cancel_job(handle.job_id)
            self.assertEqual(can.status, "CANCELLED")
            self.assertEqual(calls, ["submit", "poll", "fetch", "cancel"])
            self.assertEqual(ledger.entries[0].event_type, "REMOTE_SSH_V1_1_SUBMITTED")

    # -----------------------------------------------------------------------
    # 7. Headless Qt Desktop UI Integration (1366x768 Dock Toggle, E2E & Read-Only)
    # -----------------------------------------------------------------------
    def test_07_ui_m4_buttons_llm_dock_toggle_1366x768_end_to_end_and_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ledger_file = tmp / "ui_m4_audit.jsonl"
            ctrl = StudioController(
                graph=self.graph,
                golden_snapshot=self.snap,
                gate_engine=self.engine,
                ledger_path=ledger_file,
            )
            win = TurbojetMainWindow(
                controller=ctrl,
                repo_root=self.graph.repo_root,
                requested_backend=BACKEND_OFFSCREEN_PNG,
                ram_limit_pct=65.0,
                ram_usage_pct_override=72.0,
            )
            win.show()
            self.app.processEvents()
            self.addCleanup(self._cleanup_window, win)

            # 1. Verify M4 buttons present & minimumSizeHint still fits <= 1280x720
            self.assertEqual(win.export_bundle_button.objectName(), "ExportJobBundleBtn")
            self.assertEqual(win.import_results_button.objectName(), "Import3DResultsBtn")
            self.assertEqual(win.design_freeze_button.objectName(), "DesignFreezeHitlBtn")
            self.assertEqual(win.toggle_llm_dock_button.objectName(), "ToggleLlmDockBtn")

            ms = win.minimumSizeHint()
            self.assertLessEqual(ms.width(), 1280, f"MainWindow min width {ms.width()} > 1280 px")
            self.assertLessEqual(ms.height(), 720, f"MainWindow min height {ms.height()} > 720 px")

            # 2. Quick LLM Dock hide/show toggle on 1366x768 expands central workspace cleanly!
            win.resize(1366, 768)
            self.app.processEvents()
            self.assertTrue(win.llm_advisor_dock.isVisible())
            self.assertTrue(win.toggle_llm_dock_button.isChecked())
            self.assertEqual(win.toggle_llm_dock_button.text(), "Hide LLM Dock")
            w_central_with_dock = win.centralWidget().width()

            win.toggle_llm_dock_button.click()
            self.app.processEvents()
            self.assertFalse(win.llm_advisor_dock.isVisible())
            self.assertFalse(win.toggle_llm_dock_button.isChecked())
            self.assertEqual(win.toggle_llm_dock_button.text(), "Show LLM Dock")
            w_central_dock_hidden = win.centralWidget().width()
            self.assertGreater(
                w_central_dock_hidden,
                w_central_with_dock + 150,
                "Hiding LLM dock must noticeably widen the engineering workspace on 1366x768!",
            )

            win.toggle_llm_dock_button.click()
            self.app.processEvents()
            self.assertTrue(win.llm_advisor_dock.isVisible())
            self.assertEqual(win.toggle_llm_dock_button.text(), "Hide LLM Dock")

            # 3. E2E M4 Controller + UI workflow: Fast MDA -> Export -> Malicious Block -> Partial -> Full -> Design Freeze -> ACCEPT
            solved_events: List[Any] = []
            win.controller.solve_completed.connect(solved_events.append)
            win.controller.request_fast_mda_solve(auto_scale_geometry=False)
            self.assertTrue(_pump_until(lambda: len(solved_events) == 1, timeout_s=15.0))
            self.assertEqual(win.controller.gate_report.hard_block_passed, 102)
            self.assertEqual(win.controller.gate_report.overall_verdict, "PENDING_3D_SOLVE")

            exported = win.controller.export_remote_job_bundle(
                tmp / "ui_bundle_v1.zip",
                hitl_approved=True,
                engineer_id="brand_lead_eng",
                decision_note="UI M4 E2E dispatch",
            )
            self.assertIsNotNone(exported)
            assert exported is not None
            self.assertLess(exported.size_bytes, 1_000_000)
            self.assertTrue(win.controller.state["remote_dispatch_hitl_approved"])

            # Malicious traversal ZIP blocked via controller without mutating state
            bad_zip = tmp / "ui_traversal.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../pwn.json", "{}")
            sha_before_bad = win.controller.state.state_sha256
            self.assertIsNone(win.controller.import_remote_3d_results(bad_zip))
            self.app.processEvents()
            self.assertEqual(win.controller.state.state_sha256, sha_before_bad)
            self.assertTrue(win._alert_banner.isVisible())

            # Partial import (G3.1 + G4.5) updates GateInspectorWidget honestly (2 PASS, 5 PENDING)
            src_p = tmp / "ui_src_part"
            _write_passing_g31_and_g45(src_p)
            z_p = tmp / "ui_part.zip"
            pack_results_bundle_v1(src_p, z_p)
            res_p = win.controller.import_remote_3d_results(z_p)
            self.assertIsNotNone(res_p)
            self.app.processEvents()
            self.assertEqual(win.gate_inspector.remote_gate_status("G3_1_step_brep_check"), "PASS")
            self.assertEqual(win.gate_inspector.remote_gate_status("G4_5_ross_timoshenko"), "PASS")
            self.assertEqual(win.gate_inspector.remote_gate_status("G4_1_compressor_3d_cfd"), "PENDING_3D_SOLVE")
            self.assertEqual(win.gate_inspector.remote_3d_pending_count, 5)
            self.assertEqual(win.controller.gate_report.overall_verdict, "PENDING_3D_SOLVE")

            # Remaining 5 gates imported -> 7/7 PASS in GateInspectorWidget, still PENDING_3D_SOLVE until HITL #3!
            src_r = tmp / "ui_src_rest"
            _write_passing_remaining_5_gates(src_r)
            z_r = tmp / "ui_rest.zip"
            pack_results_bundle_v1(src_r, z_r)
            res_r = win.controller.import_remote_3d_results(z_r)
            self.assertIsNotNone(res_r)
            self.app.processEvents()
            self.assertEqual(win.gate_inspector.remote_3d_pending_count, 0)
            for gid in REMOTE_3D_GATE_IDS:
                self.assertEqual(win.gate_inspector.remote_gate_status(gid), "PASS")
            self.assertEqual(win.controller.gate_report.overall_verdict, "PENDING_3D_SOLVE")
            self.assertIn("7/7 PASS", win._remote_3d_status_lbl.text())

            # Premature Design Freeze without HIL / Build Plate #0 -> REJECT!
            gr_premature = win.controller.sign_design_freeze_hitl(
                engineer_id="brand_lead_eng",
                signed=True,
                decision_note="Premature attempt without HIL/BP0",
            )
            self.assertIsNotNone(gr_premature)
            assert gr_premature is not None
            self.assertEqual(gr_premature.overall_verdict, "REJECT")
            self.assertFalse(gr_premature.by_id("GATE-08-14").passed)

            # Full Design Freeze HITL -> transitions PENDING_3D_SOLVE -> ACCEPT!
            gr_acc = win.controller.sign_design_freeze_hitl(
                engineer_id="brand_lead_eng",
                signed=True,
                decision_note="UI M4 Final Design Freeze",
                qa_hil_evidence=_valid_qa_hil_evidence(),
            )
            self.assertIsNotNone(gr_acc)
            assert gr_acc is not None
            self.app.processEvents()
            self.assertEqual(gr_acc.overall_verdict, "ACCEPT")
            self.assertEqual(gr_acc.hard_block_passed, 102)
            self.assertIn("ACCEPT", win._kpi_labels["verdict"].text())

            # Re-importing a failing 3D gate invalidates prior ACCEPT signature & flips UI GateInspector to REJECT!
            src_bad_ross = tmp / "ui_bad_ross"
            _write_passing_g31_and_g45(src_bad_ross)
            p_br = src_bad_ross / "fea" / "rotor_campbell_ross.json"
            br_doc = json.loads(p_br.read_text(encoding="utf-8"))
            br_doc["mount_sweep"]["soft_6MN"]["min_log_dec_at_107pct"] = 0.03
            p_br.write_text(json.dumps(br_doc), encoding="utf-8")
            z_br = tmp / "ui_bad_ross.zip"
            pack_results_bundle_v1(src_bad_ross, z_br)
            res_br = win.controller.import_remote_3d_results(z_br)
            self.assertIsNotNone(res_br)
            self.app.processEvents()
            self.assertEqual(win.gate_inspector.remote_gate_status("G4_5_ross_timoshenko"), "REJECT")
            self.assertEqual(win.controller.gate_report.overall_verdict, "REJECT")
            self.assertFalse(win.controller.state["design_freeze_engineer_signed"])
            self.assertIn("REJECT", win._remote_3d_status_lbl.text())

            # Exercise UI button/menu slots cleanly via mocked QDialog/QMessageBox (zero modal hang)
            with mock.patch.object(QtWidgets.QMessageBox, "information") as m_info:
                win._act_ssh_v1_1_info.trigger()
                self.assertEqual(m_info.call_count, 1)
                self.assertIn("True", m_info.call_args.args[2])
            with mock.patch.object(QtWidgets.QDialog, "exec", return_value=int(QtWidgets.QDialog.DialogCode.Rejected)):
                win.export_bundle_button.click()
                win.design_freeze_button.click()
            with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=("", "")):
                win.import_results_button.click()

            # Resetting to Golden JE-180 clears session 3D staging back to 7/7 PENDING_3D_SOLVE
            win.controller.load_golden_je180(run_solve=False)
            self.app.processEvents()
            self.assertEqual(win.gate_inspector.remote_3d_pending_count, 7)

            # AuditLedger on disk has valid unbroken SHA-256 hash chain with all M4 events
            ok_disk, errs_disk = AuditLedger(
                ledger_path=ledger_file, repo_root=self.graph.repo_root
            ).verify_chain(reload_from_disk=True)
            self.assertTrue(ok_disk, f"Persisted M4 UI ledger invalid: {errs_disk}")
            ev_types = {e.event_type for e in win.controller.ledger.entries}
            for req_ev in (
                "REMOTE_JOB_BUNDLE_EXPORTED",
                "REMOTE_3D_IMPORT_BLOCKED",
                "REMOTE_3D_RESULTS_IMPORTED",
                "REMOTE_3D_CONTRACT_AUDIT",
                "DESIGN_FREEZE_HITL_ACCEPTED",
                "GATE_EVALUATION",
            ):
                self.assertIn(req_ev, ev_types)

            # 4. 100% read-only preservation across JE-180, ALL 118/118 PDFs in papers/, and docs/software_specs/
            protected_after = compute_protected_tree_manifest(
                self.graph.repo_root,
                include_papers_all=True,
                include_software_specs=True,
            )
            self.assertEqual(
                self.protected_before,
                protected_after,
                "Read-only protected file under JE-180, papers/, or docs/software_specs/ was modified during M4 tests!",
            )
            pdf_count = sum(1 for k in protected_after if k.startswith("papers/") and k.lower().endswith(".pdf"))
            self.assertEqual(pdf_count, 118, f"Expected 118/118 PDFs preserved under papers/, found {pdf_count}")

    # -----------------------------------------------------------------------
    # 8. Adversarial Hardening: NaN/Junctions/Forged 3D/SSH/Post-ACCEPT & Real QDialog.Accepted GUI
    # -----------------------------------------------------------------------
    def test_08_adversarial_hardening_post_accept_invalidation_and_real_gui_dialogs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)

            # (a) Non-standard JSON NaN/Infinity in manifest.json -> ManifestIntegrityError / valid=False (no ValueError crash!)
            z_nan = tmp / "nan_manifest.zip"
            with zipfile.ZipFile(z_nan, "w") as zf:
                zf.writestr("cad/step/step_brep_check.json", '{"all_brep_valid": true}')
                zf.writestr(
                    "manifest.json",
                    '{"schema_version":"1.0","x":NaN,"manifest_body_sha256":"' + "0" * 64 + '","files":{}}',
                )
            with self.assertRaises(ManifestIntegrityError):
                safe_import_results_bundle(z_nan, tmp / "out_nan", repo_root=self.graph.repo_root)
            self.assertFalse((tmp / "out_nan").exists())
            ver_nan = verify_job_bundle_v1(z_nan)
            self.assertFalse(ver_nan.valid)

            # (b) Non-int size_bytes in manifest.json -> verify_job_bundle_v1 returns valid=False cleanly
            z_sz = tmp / "bad_sz.zip"
            with zipfile.ZipFile(z_sz, "w") as zf:
                zf.writestr("a.txt", b"hello")
                m = {
                    "schema_version": "1.0",
                    "bundle_type": "upload_job_bundle_v1",
                    "hitl_dispatch_approval": {"remote_dispatch_hitl_approved": True, "engineer_id": "brand_eng"},
                    "files": {
                        "a.txt": {
                            "sha256": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
                            "size_bytes": "not_an_int",
                        }
                    },
                }
                m["manifest_body_sha256"] = compute_manifest_body_sha256(m)
                zf.writestr("manifest.json", json.dumps(m))
            ver_sz = verify_job_bundle_v1(z_sz, require_upload_bundle=True)
            self.assertFalse(ver_sz.valid)

            # (c) Spoofed binary ZIP header (file_size=0 in Local & Central Directory) blocked cleanly
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                zf.writestr("cfd/combustor_report.json", b"0" * (2 * 1024 * 1024))
            raw = bytearray(buf.getvalue())
            lh = raw.find(b"PK\x03\x04")
            cd = raw.find(b"PK\x01\x02")
            struct.pack_into("<I", raw, lh + 22, 0)
            struct.pack_into("<I", raw, cd + 24, 0)
            z_spoof = tmp / "spoof_bomb.zip"
            z_spoof.write_bytes(bytes(raw))
            with self.assertRaises(SafeImportSecurityError):
                safe_import_results_bundle(z_spoof, tmp / "out_spoof", repo_root=self.graph.repo_root, require_manifest=False)
            self.assertFalse((tmp / "out_spoof").exists())

            # (d) Windows NTFS Directory Junctions (both root extract_dir & internal subdir) blocked atomically (0 files!)
            if os.name == "nt":
                src_ok = tmp / "junc_src"
                _write_passing_g31_and_g45(src_ok)
                z_ok = tmp / "junc_ok.zip"
                pack_results_bundle_v1(src_ok, z_ok)

                real_dst = tmp / "real_junc_dst"
                real_dst.mkdir()
                junc_root = tmp / "junc_root"
                rc = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc_root), str(real_dst)], capture_output=True)
                if rc.returncode == 0:
                    with self.assertRaises(ZipSymlinkError):
                        safe_import_results_bundle(z_ok, junc_root, repo_root=self.graph.repo_root)
                    self.assertEqual(list(real_dst.iterdir()), [])

                ext_int = tmp / "ext_int_junc"
                ext_int.mkdir()
                alias_dir = ext_int / "inside_alias"
                alias_dir.mkdir()
                rc2 = subprocess.run(["cmd", "/c", "mklink", "/J", str(ext_int / "fea"), str(alias_dir)], capture_output=True)
                if rc2.returncode == 0:
                    with self.assertRaises(ZipSymlinkError):
                        safe_import_results_bundle(z_ok, ext_int, repo_root=self.graph.repo_root)
                    self.assertFalse((ext_int / "cad").exists(), "Two-phase atomicity violated on internal junction!")
                    self.assertEqual(list(alias_dir.iterdir()), [])

            # (e) SU2 comment spoofing cannot mask drifted ROTATION_RATE, and radial turbine sync updates TURBOMACHINERY_KIND= RADIAL
            orig_su2 = (self.graph.repo_root / "cfd" / "su2" / "compressor_rans.cfg").read_text(encoding="utf-8")
            spoofed_su2 = "% ROTATION_RATE= 0.0 0.0 6730.800\n" + orig_su2.replace(
                "ROTATION_RATE= 0.0 0.0 6730.800", "ROTATION_RATE= 0.0 0.0 9999.999"
            )
            aud_cmt = audit_template_drift(
                self.solved_state,
                self.graph.repo_root,
                overrides={"cfd/su2/compressor_rans.cfg": spoofed_su2.encode("utf-8")},
            )
            self.assertFalse(aud_cmt.passed)
            self.assertGreater(aud_cmt.max_drift_pct, 40.0)

            rad_state = self.solved_state.with_updates(
                {"turbine_arch_type": "radial_inflow_1stage"}, graph=self.graph, validate_ranges=False
            )
            res_rad = export_job_bundle_v1(
                rad_state,
                tmp / "radial_synced.zip",
                graph=self.graph,
                hitl_approved=True,
                engineer_id="brand_lead_eng",
                sync_templates_from_state=True,
            )
            self.assertTrue(res_rad.template_audit.passed)
            with zipfile.ZipFile(tmp / "radial_synced.zip", "r") as zf:
                t_cfg = zf.read("cfd/su2/turbine_rans.cfg").decode("utf-8")
                self.assertIn("TURBOMACHINERY_KIND= RADIAL", t_cfg)

            # (f) Contract Auditor hardening: NaN artifacts, boolean-only G4.4, forged G3.1 parts, forged G4.5 top-level, G4.1 urans<6
            d_adv = tmp / "adv_3d"
            _write_passing_g31_and_g45(d_adv)
            _write_passing_remaining_5_gates(d_adv)
            (d_adv / "cad" / "step" / "step_brep_check.json").write_text(
                json.dumps({"all_brep_valid": True, "parts": {"m1": {"brep_valid": False, "volume_cm3": 0.0}}}),
                encoding="utf-8",
            )
            (d_adv / "fea" / "structural_signoff.json").write_text(
                json.dumps(
                    {
                        "burst_ratio_ge_1_20": True,
                        "goodman_hcf_ge_68_95_MPa": True,
                        "campbell_eo_margin_ge_15pct": True,
                        "creep_lmp_ge_15h": True,
                        "zero_rub_107pct": True,
                    }
                ),
                encoding="utf-8",
            )
            rdoc = json.loads((d_adv / "fea" / "rotor_campbell_ross.json").read_text(encoding="utf-8"))
            rdoc["ross_min_log_dec_107pct"] = 0.35
            rdoc["mount_sweep"]["soft_6MN"]["min_log_dec_at_107pct"] = 0.02
            (d_adv / "fea" / "rotor_campbell_ross.json").write_text(json.dumps(rdoc), encoding="utf-8")
            p_csv = d_adv / "cfd" / "compressor_map.csv"
            p_csv.write_text(p_csv.read_text(encoding="utf-8").replace(",8", ",2"), encoding="utf-8")
            (d_adv / "cfd" / "combustor_report.json").write_text(
                '{"mass_energy_balance_pass":true,"dP_le_6pct":true,"eta_b_ge_96pct":true,'
                '"pattern_factor_le_035":true,"zero_flashback":true,"lbo_corners_stable":true,'
                '"mass_balance_err_pct":0.1,"y_plus_max":2.0,"comb_cfd_otdf_actual":NaN}',
                encoding="utf-8",
            )
            rep_adv = audit_3d_contracts(d_adv, repo_root=self.graph.repo_root)
            for gid in (
                "G3_1_step_brep_check",
                "G4_1_compressor_3d_cfd",
                "G4_2_combustor_3d_reacting_cfd",
                "G4_4_3d_fea_campbell_creep",
                "G4_5_ross_timoshenko",
            ):
                self.assertEqual(rep_adv.gate(gid).status, "REJECT", f"Adversarial fault bypassed {gid}!")

            # (g) SSH worker v1.1 hardening: shell-injected job_id, NaN progress, stale state_sha256, fetch path redirect
            cfg = SSHWorkerConfig(host="gpu-vm-01.internal", username="eng")
            bzip_ssh = tmp / "ssh_b.zip"
            export_job_bundle_v1(
                self.solved_state, bzip_ssh, graph=self.graph, hitl_approved=True, engineer_id="brand_lead_eng"
            )
            cl_bad = SSHWorkerV1_1Client(
                cfg,
                transport=lambda op, pl: (
                    {"job_id": "job-1", "status": "QUEUED"}
                    if op == "submit"
                    else (
                        {"status": "RUNNING", "progress_pct": float("nan")}
                        if op == "poll"
                        else {"results_zip": str(self.graph.repo_root / "cloud" / "package_cloud_bundle.py")}
                    )
                ),
                repo_root=self.graph.repo_root,
            )
            with self.assertRaises(SSHWorkerSecurityError):
                cl_bad.poll_status("job1; rm -rf /")
            with self.assertRaises(SSHWorkerSecurityError):
                cl_bad.poll_status("job-1")
            with self.assertRaises(SSHWorkerSecurityError):
                cl_bad.fetch_results_bundle("job-1", tmp / "expected.zip")
            stale_state = self.solved_state.with_updates({"Tt4_K": 1150.0}, graph=self.graph)
            with self.assertRaises(JobBundleIntegrityError):
                cl_bad.submit_job_bundle(bzip_ssh, state=stale_state, hitl_approved=True, engineer_id="brand_lead_eng")

            # (h) Real interactive GUI QDialog.Accepted E2E (Export -> Import 7/7 -> Design Freeze w/ QA JSON -> ACCEPT -> Post-ACCEPT edit invalidates!)
            ctrl = StudioController(
                graph=self.graph,
                golden_snapshot=self.snap,
                gate_engine=self.engine,
                ledger_path=tmp / "gui_e2e_audit.jsonl",
            )
            win = TurbojetMainWindow(
                controller=ctrl,
                repo_root=self.graph.repo_root,
                requested_backend=BACKEND_OFFSCREEN_PNG,
                ram_limit_pct=65.0,
                ram_usage_pct_override=72.0,
            )
            win.show()
            win.resize(1366, 768)
            self.app.processEvents()
            self.addCleanup(self._cleanup_window, win)

            # Verify ToggleLlmDockBtn stays pinned inside visible central widget even at 1280x720 with long status
            win.resize(1280, 720)
            win._remote_3d_status_lbl.setText("3D: 6/7 PASS | 1 REJECT | 0 PEND")
            self.app.processEvents()
            self.assertLessEqual(win.toggle_llm_dock_button.geometry().right(), win.centralWidget().width())
            win.resize(1366, 768)
            self.app.processEvents()

            # Solve Fast MDA first
            done_solve: List[Any] = []
            ctrl.solve_completed.connect(done_solve.append)
            ctrl.request_fast_mda_solve(auto_scale_geometry=False)
            self.assertTrue(_pump_until(lambda: len(done_solve) == 1, timeout_s=15.0))

            # Drive real Export Job Bundle dialog -> OK starts disabled, ticks HITL #2 checkbox -> OK enabled -> exports real ZIP
            gui_bundle_zip = tmp / "gui_dialog_bundle_v1.zip"

            def _accept_export_dialog(dlg_self: QtWidgets.QDialog) -> int:
                eng_ed = dlg_self.findChild(QtWidgets.QLineEdit, "ExportEngineerEdit")
                hitl_chk = dlg_self.findChild(QtWidgets.QCheckBox, "ExportHitlChk")
                btn_box = dlg_self.findChild(QtWidgets.QDialogButtonBox)
                assert eng_ed is not None and hitl_chk is not None and btn_box is not None
                ok_btn = btn_box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
                assert ok_btn is not None and not ok_btn.isEnabled(), "OK must be disabled until HITL #2 checked!"
                eng_ed.setText("brand_gui_eng")
                hitl_chk.setChecked(True)
                assert ok_btn.isEnabled(), "OK must enable once HITL #2 checked!"
                return int(QtWidgets.QDialog.DialogCode.Accepted)

            with (
                mock.patch.object(QtWidgets.QDialog, "exec", new=_accept_export_dialog),
                mock.patch.object(
                    QtWidgets.QFileDialog, "getSaveFileName", return_value=(str(gui_bundle_zip), "ZIP Archive (*.zip)")
                ),
            ):
                win.export_bundle_button.click()
            self.app.processEvents()
            self.assertTrue(gui_bundle_zip.is_file())
            self.assertTrue(verify_job_bundle_v1(gui_bundle_zip, require_upload_bundle=True).valid)
            self.assertTrue(ctrl.state["remote_dispatch_hitl_approved"])

            # Drive real Import 3D Results button with full 7/7 results archive
            src_all7 = tmp / "gui_src_all7"
            _write_passing_g31_and_g45(src_all7)
            _write_passing_remaining_5_gates(src_all7)
            z_all7 = tmp / "gui_results_all7.zip"
            pack_results_bundle_v1(src_all7, z_all7)
            with mock.patch.object(
                QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(z_all7), "ZIP Archive (*.zip)")
            ):
                win.import_results_button.click()
            self.app.processEvents()
            self.assertEqual(win.gate_inspector.remote_3d_pending_count, 0)
            self.assertEqual(ctrl.gate_report.overall_verdict, "PENDING_3D_SOLVE")

            # Drive real Design Freeze HITL #3 dialog: attach QA/HIL JSON -> tick HITL #3 -> ACCEPT!
            qa_json_path = tmp / "verified_qa_hil.json"
            qa_json_path.write_text(json.dumps(_valid_qa_hil_evidence(), indent=2), encoding="utf-8")

            def _accept_freeze_dialog(dlg_self: QtWidgets.QDialog) -> int:
                eng_ed = dlg_self.findChild(QtWidgets.QLineEdit, "FreezeEngineerEdit")
                load_btn = dlg_self.findChild(QtWidgets.QPushButton, "FreezeLoadQaJsonBtn")
                sign_chk = dlg_self.findChild(QtWidgets.QCheckBox, "FreezeSignChk")
                btn_box = dlg_self.findChild(QtWidgets.QDialogButtonBox)
                assert eng_ed is not None and load_btn is not None and sign_chk is not None and btn_box is not None
                ok_btn = btn_box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
                assert ok_btn is not None and not ok_btn.isEnabled(), "OK must be disabled until HITL #3 checked!"
                eng_ed.setText("brand_gui_eng")
                with mock.patch.object(
                    QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(qa_json_path), "JSON Files (*.json)")
                ):
                    load_btn.click()
                sign_chk.setChecked(True)
                assert ok_btn.isEnabled()
                return int(QtWidgets.QDialog.DialogCode.Accepted)

            with mock.patch.object(QtWidgets.QDialog, "exec", new=_accept_freeze_dialog):
                win.design_freeze_button.click()
            self.app.processEvents()
            self.assertEqual(ctrl.gate_report.overall_verdict, "ACCEPT")
            self.assertEqual(ctrl.gate_report.hard_block_passed, 102)
            self.assertTrue(ctrl.state["design_freeze_engineer_signed"])

            # Post-ACCEPT design edit (Tt4_K 1200 -> 1190 K) MUST invalidate stale ACCEPT & 3D sign-off!
            ctrl.request_fast_mda_solve(updates={"Tt4_K": 1190.0}, auto_scale_geometry=False)
            self.assertTrue(_pump_until(lambda: len(done_solve) == 2, timeout_s=15.0))
            self.app.processEvents()
            self.assertEqual(ctrl.gate_report.overall_verdict, "PENDING_3D_SOLVE")
            self.assertFalse(ctrl.state["design_freeze_engineer_signed"])
            self.assertFalse(ctrl.state["remote_dispatch_hitl_approved"])
            self.assertEqual(ctrl.state["remote_3d_gates_passed_count"], 0)
            self.assertEqual(win.gate_inspector.remote_3d_pending_count, 7)
            self.assertIn("REMOTE_3D_VERIFICATION_INVALIDATED", {e.event_type for e in ctrl.ledger.entries})

    # -----------------------------------------------------------------------
    # 9. Regression Hardening: Extreme Thermo Fail-Closed, Mid-Solve Alert Lock,
    #    Pre-MDO 3D Invalidation, Out-of-Range QA/HIL Block & Template Sync/IN718
    # -----------------------------------------------------------------------
    def test_09_regression_extreme_thermo_midsolve_lock_pre_mdo_invalidation_and_qa_bounds(self) -> None:
        from turbojet_studio.remote.job_bundle_v1 import render_synced_templates_from_state

        # 1. Legal valid_range extreme thermo corners MUST fail closed (REJECT, zero RuntimeError crash!)
        for upd in (
            {"PR_c": 6.0, "Tt4_K": 850.0, "eta_c_is": 0.55, "eta_t_is": 0.65, "M0": 0.8, "alt_m": 0.0},
            {"PR_c": 6.0, "Tt4_K": 800.0, "eta_c_is": 0.55, "eta_t_is": 0.65, "M0": 1.2, "alt_m": 15000.0},
        ):
            st_ext = self.seed_state.with_updates(upd, graph=self.graph, validate_ranges=True)
            res_ext = self.pipeline.solve(st_ext, auto_scale_geometry=False, validate_ranges=False)
            self.assertFalse(res_ext.converged)
            self.assertEqual(res_ext.gate_report.overall_verdict, "REJECT")
            self.assertGreater(res_ext.gate_report.hard_block_failed, 0)

        # 2. Out-of-range qa_hil_evidence (e.g. lpbf_relative_density_pct=999%) MUST be blocked by Design Freeze HITL
        with self.assertRaises(ContractAuditError):
            apply_design_freeze_hitl(
                self.solved_state,
                graph=self.graph,
                gate_engine=self.engine,
                engineer_id="brand_lead_eng",
                signed=True,
                qa_hil_evidence={
                    "hil_verification_completed": True,
                    "qa_build_plate_zero_qualified": True,
                    "lpbf_relative_density_pct": 999.0,
                },
            )

        # 3. Template hardening: comment-before-active SU2 sync & CalculiX extra-keyword IN718 material block
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for sub in ("cfd", "fea", "cad/cadquery", "cloud", "scripts"):
                shutil.copytree(self.graph.repo_root / sub, tmp / sub)

            su2_p = tmp / "cfd" / "su2" / "compressor_rans.cfg"
            su2_p.write_text("% Comment mentioning ROTATION_RATE= 0.0 0.0 999.0\n" + su2_p.read_text(encoding="utf-8"), encoding="utf-8")
            st_custom = self.solved_state.with_updates({"N_des_rpm": 85000.0}, graph=self.graph, validate_ranges=False)
            overrides = render_synced_templates_from_state(st_custom, tmp)
            aud_sync = audit_template_drift(st_custom, tmp, overrides=overrides)
            self.assertTrue(aud_sync.passed, f"Comment-before-active SU2 sync failed: {aud_sync.violations}")
            self.assertLessEqual(aud_sync.max_drift_pct, 0.1)

            ccx_p = tmp / "fea" / "calculix" / "turbine_rotor_cyclic.inp"
            ccx_p.write_text(
                ccx_p.read_text(encoding="utf-8").replace(
                    "*MATERIAL, NAME=IN713C_CAST_HIP", "*MATERIAL, ELSET=EALL, NAME=INCONEL_718"
                ),
                encoding="utf-8",
            )
            aud_718 = audit_template_drift(self.solved_state, tmp)
            self.assertFalse(aud_718.passed)
            self.assertFalse(aud_718.in718_prohibition_verified)

            # 4. Mid-solve validation_error MUST NOT unlock UI solving buttons; pre-MDO edit MUST invalidate 3D sign-off
            ctrl = StudioController(graph=self.graph, golden_snapshot=self.snap, gate_engine=self.engine)
            win = TurbojetMainWindow(
                controller=ctrl,
                repo_root=self.graph.repo_root,
                requested_backend=BACKEND_OFFSCREEN_PNG,
                ram_limit_pct=65.0,
                ram_usage_pct_override=72.0,
            )
            win.show()
            self.app.processEvents()
            self.addCleanup(self._cleanup_window, win)

            done_mid: List[Any] = []
            ctrl.solve_completed.connect(done_mid.append)
            ctrl.request_fast_mda_solve(auto_scale_geometry=False)
            self.app.processEvents()
            self.assertTrue(ctrl.is_solving)
            self.assertIsNone(
                ctrl.export_remote_job_bundle(tmp / "blocked_mid_solve.zip", hitl_approved=True, engineer_id="brand_eng")
            )
            self.app.processEvents()
            self.assertTrue(win._alert_banner.isVisible())
            if ctrl.is_solving:
                self.assertFalse(win.spec_editor._solve_btn.isEnabled())
                self.assertFalse(win.export_bundle_button.isEnabled())
            self.assertTrue(_pump_until(lambda: len(done_mid) == 1, timeout_s=15.0))
            self.assertTrue(win.spec_editor._solve_btn.isEnabled())

            # Pre-MDO physics edit on signed state MUST invalidate stale 3D sign-off even if MDO is cancelled!
            ctrl._state = ctrl.state.with_updates(
                {
                    "remote_dispatch_hitl_approved": True,
                    "remote_3d_gates_passed_count": 7,
                    "remote_3d_gates_pending_count": 0,
                    "design_freeze_engineer_signed": True,
                    "design_freeze_hitl_signoff_requested": True,
                },
                graph=self.graph,
                validate_ranges=False,
            )
            ctrl.request_mdo_optimization(
                {"PR_c": 3.8},
                population_size=4,
                autonomous_iters_max=2,
                enable_slsqp_polish=False,
            )
            ctrl.cancel_mdo()
            self.assertTrue(ctrl.wait_for_idle(10_000))
            self.app.processEvents()
            self.assertAlmostEqual(float(ctrl.state["PR_c"]), 3.8, places=6)
            self.assertFalse(ctrl.state["design_freeze_engineer_signed"])
            self.assertFalse(ctrl.state["remote_dispatch_hitl_approved"])
            self.assertEqual(ctrl.state["remote_3d_gates_passed_count"], 0)
            self.assertEqual(ctrl.state["remote_3d_gates_pending_count"], 7)
            self.assertIn("REMOTE_3D_VERIFICATION_INVALIDATED", {e.event_type for e in ctrl.ledger.entries})


if __name__ == "__main__":
    unittest.main()
