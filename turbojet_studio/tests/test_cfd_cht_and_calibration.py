import unittest
from turbojet_studio.cae.cfd.convergence_audit import convergence_audit
from turbojet_studio.cae.cfd.su2_adapter import su2_config
from turbojet_studio.cae.cfd.cht_adapter import cht_config
from turbojet_studio.cae.cfd.openfoam_adapter import openfoam_config
from turbojet_studio.cae.cfd.result_extractor import extract_map, MapSource
from turbojet_studio.cae.calibration import VersionedCalibrationStore, CalibrationSample
from turbojet_studio.remote.audit_v2 import audit_report
from .cae_fixtures import cfd, dispatch


def samples():
    return [CalibrationSample(str(i), (3+i*.04,), .002+.0001*i, -.003) for i in range(42)]


class CFD(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatch(cls)
        (cls.root/"fluid.su2").write_bytes(b"test fluid")
        (cls.root/"solid.msh").write_bytes(b"test solid")

    def test_completed_but_unverified(self):
        data = cfd(self.job)
        c = self.job.contract["cfd"]
        self.assertTrue(convergence_audit(data, c).verification_passed)
        for key, bad in (("mass_err_pct",1.),("energy_err_pct",2.), ("residual_max",.1),
                         ("y_plus_max",12),("gci_pct",4.),("grid_cells",[100,200]),
                         ("orthogonality_min",.01), ("skewness_max",.99)):
            r = convergence_audit(dict(data, **{key:bad}), c)
            self.assertTrue(r.solver_completed)
            self.assertFalse(r.verification_passed, key)

    def test_adapters(self):
        spec = cht_config(self.root,"turbine","fluid.su2","solid.msh")
        self.assertNotEqual(spec["mesh_sha256"], spec["solid_mesh_sha256"])
        self.assertTrue(openfoam_config(self.root,"combustor","fluid.su2")["chemistry"])
        self.assertTrue({"inlet","outlet","periodic","hub","shroud","blade_walls","cht_interface"}
                        <= spec["boundaries"].keys())
        with self.assertRaises(ValueError):
            su2_config(self.root,"compressor","../fake.su2")

    def test_maps(self):
        eta = [[.8,.7],[.82,.75]]
        for domain, table in (
            ("compressor", dict(Nc=[.9,1], beta=[0,1], mdot_c=[[1,.9],[1.1,1]], PR_c=[[2,3],[3,4]],eta_c=eta)),
            ("turbine", dict(Nt_corr=[.9,1], PR_t=[2,3],flow_factor=[[.8,.95],[.9,1]],eta_t=eta))):
            spec = su2_config(self.root,domain,"fluid.su2")
            data = dict(cfd(self.job,domain),map=table,eta=.8,loss=.1,mesh_sha256=spec["mesh_sha256"],
                        mesh_audit_sha256=spec["mesh_sha256"])
            out = extract_map(data,spec,eta_1d=.81,loss_1d=.08)
            self.assertEqual(out.table.map_source, MapSource.CFD)
            self.assertEqual(out.geometry_sha256,self.job.identity.geometry_sha256)
            self.assertAlmostEqual(out.delta_eta,-.01)
            self.assertAlmostEqual(out.delta_loss,.02)
            self.assertEqual(out.mesh_sha256,spec["mesh_sha256"])
            with self.assertRaises(ValueError):
                extract_map(dict(data,mesh_sha256="b"*64),spec,eta_1d=.81,loss_1d=.08)

    def test_holdout(self):
        store = VersionedCalibrationStore(["PR_c"])
        rows = samples()
        for bad in ([], rows[:1], [CalibrationSample("other", rows[0].features,.1,.1)]):
            with self.assertRaises(ValueError):
                store.register("a",calibration_set=rows,holdout_validation_set=bad)

    def test_version_and_rollback(self):
        store = VersionedCalibrationStore(["PR_c"])
        rows = samples()
        initial = store.evaluate(self.state)
        rec = store.register("a",calibration_set=rows[:40],holdout_validation_set=rows[40:])
        self.assertEqual(store.evaluate(self.state),initial)
        self.assertGreater(rec.mahalanobis_threshold,0)
        store.apply("a")
        corrected = store.evaluate(self.state)
        self.assertNotEqual(corrected.eta_c_offset,initial.eta_c_offset)
        self.assertGreater(corrected.uncertainty_eta_pts,0)
        self.assertFalse(store.evaluate(dict(self.state.values, PR_c=40.)).in_applicability_domain)
        store.register("b",calibration_set=rows[:39],holdout_validation_set=rows[39:])
        store.apply("b")
        store.rollback()
        self.assertEqual(store.evaluate(self.state),corrected)
        store.rollback()
        self.assertEqual(store.evaluate(self.state),initial)
        self.assertEqual(len(store.benchmarks),4)
        self.assertGreater(store.benchmarks[-1][2],store.benchmarks[0][2])

    def test_no_surrogate_evidence(self):
        store = VersionedCalibrationStore(["PR_c"])
        store.register("a",calibration_set=samples()[:40],holdout_validation_set=samples()[40:])
        store.apply("a")
        metadata = store.evaluate(self.state).metadata()
        self.assertFalse(metadata["experimentally_calibrated"])
        for key in ("cfd_run_completed","remote_3d_fea_completed","hil_verification_completed"):
            self.assertNotIn(key,metadata)
            self.assertFalse(self.state[key])
        with self.assertRaises(ValueError):
            audit_report(6,dict(cfd(self.job), source="Surrogate"),self.job,{})
