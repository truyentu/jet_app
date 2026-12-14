"""Synthetic protocol fixtures, never evidence of solver performance."""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from turbojet_studio.core.design_factory import DesignFactory
from turbojet_studio.core.mission_spec import MissionSpec
from turbojet_studio.remote.job_bundle_v2 import export_job_bundle_v2
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline


def dispatch(cls):
    tmp = TemporaryDirectory()
    cls.addClassCleanup(tmp.cleanup)
    cls.root = Path(tmp.name)
    cls.mission = MissionSpec("Protocol", 300)
    factory = DesignFactory()
    cls.graph = factory.graph
    draft = factory.from_mission(cls.mission)
    cls.baseline = FastMDAPipeline(cls.graph).solve(factory.materialize(draft)).final_state
    cls.state = cls.baseline.with_updates({"D_case_in_m":.130}, graph=cls.graph)
    cls.job = export_job_bundle_v2(cls.state, cls.root/"job.zip", mission=cls.mission,
                                    graph=cls.graph, hitl_approved=True, engineer_id="Brand")
    with ZipFile(cls.job.output_zip_path) as z:
        z.extractall(cls.root)


def cfd(job, domain="inlet_nozzle"):
    return dict(identity=asdict(job.identity), source="CFD", domain=domain,
                solver_completed=True, mesh_sha256="a"*64, mesh_audit_sha256="a"*64,
                skewness_max=.6, orthogonality_min=.2, y_plus_max=2., residual_max=1e-7,
                mass_err_pct=.1, energy_err_pct=.1, grid_cells=[1000,4000,16000],
                grid_delta_eta_pts=.2, gci_pct=.2, sls_thrust_N=300.)
