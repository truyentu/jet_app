from dataclasses import asdict
import unittest
from unittest.mock import patch
from pathlib import Path
from turbojet_studio.cae.campbell_evaluator import evaluate_campbell
from turbojet_studio.cae.clearance_verifier import verify_clearance
from turbojet_studio.cae.geometry_to_fea import geometry_to_fea, mesh_convergence_audit, tetra_quality
from turbojet_studio.cae.ross_runner import prepare_ross
from turbojet_studio.remote.audit_v2 import audit_report
from .cae_fixtures import dispatch


def loads():
    return dict(overspeed_107pct=dict(speed_pct=107, rpm=10700, samples=[
        dict(tip_radius_mm=30., case_radius_mm=31., tip_growth_mm=.3, case_growth_mm=.2)]))


def levels():
    return [dict(elements=n, stress_MPa=stress, frequencies_hz=[1000], min_volume_mm3=.01,
                 max_aspect_ratio=3) for n, stress in [(2000,100.),(4000,101.)]]


class Structure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dispatch(cls)

    def test_nd(self):
        r = evaluate_campbell([dict(ND=1, frequency_hz=500)], [dict(nd=1,eo=1),dict(nd=2,eo=2)],6000,15)
        self.assertEqual(r.status, "MISSING_MODE")
        self.assertFalse(r.passed)
        self.assertIsNone(r.margin_pct)

    def test_all_modes(self):
        r = evaluate_campbell([dict(ND=1, frequency_hz=f) for f in [400,100]],
                               [dict(nd=1,eo=1)],6000,15)
        self.assertFalse(r.passed)
        self.assertEqual(r.margin_pct,0)

    def test_100_not_107(self):
        case = loads()["overspeed_107pct"]
        for data in ({"static_100pct":case}, {"overspeed_107pct":dict(case, rpm=10000)},
                     {"zero_rub_107pct":True}):
            r = verify_clearance(data, 10000)
            self.assertEqual(r.status, "MISSING_LOAD_CASE")
            self.assertFalse(r.passed)

    def test_rub(self):
        data = loads()
        self.assertAlmostEqual(verify_clearance(data,10000).min_clearance_mm,.9)
        samples = data["overspeed_107pct"]["samples"]
        samples.append(dict(samples[0], tip_growth_mm=1.4))
        self.assertFalse(verify_clearance(data,10000).passed)

    def test_mesh(self):
        c = self.job.contract["fea"]
        self.assertTrue(mesh_convergence_audit(levels(), c))
        self.assertFalse(mesh_convergence_audit(levels()[:1], c))
        for key, bad in (("max_aspect_ratio",50), ("min_volume_mm3",-1), ("stress_MPa",200),
                         ("frequencies_hz",[1500])):
            m = levels()
            m[-1][key] = bad
            self.assertFalse(mesh_convergence_audit(m,c))
        m = tetra_quality([[0,0,0],[1,0,0],[0,1,0],[0,0,1]], [[0,1,2,3]])
        self.assertAlmostEqual(m["min_volume_mm3"],1/6)

    def test_geometry(self):
        with self.assertRaisesRegex(ValueError, "REJECT"):
            geometry_to_fea(self.root, geometry_sha256="0"*64)

    def test_only_job_and_common_rotor(self):
        original = Path.open
        def guard(p,*args,**kwargs):
            self.assertTrue(p.resolve().is_relative_to(self.root))
            return original(p,*args,**kwargs)
        with patch.object(Path,"open",guard):
            ross = prepare_ross(self.root)
            fea = geometry_to_fea(self.root,geometry_sha256=self.job.identity.geometry_sha256)
        self.assertEqual(ross["rotor_config_sha256"],fea["rotor_config_sha256"])
        self.assertEqual(ross["config"],fea["rotor_config"])
        part = fea["parts"]["turbine_rotor_blisk"]
        self.assertEqual(part["material"]["record"]["process"], "INVESTMENT_CAST_HIP")
        self.assertTrue(part["surface"].endswith(".stl"))

    def test_creep_and_modal_audit(self):
        c = self.job.contract["fea"]
        rotors = {}
        for name, waves in c["rotors"].items():
            modes = [dict(ND=w["nd"], frequency_hz=80000.) for w in waves]
            mesh = levels()
            for m in mesh:
                m["frequencies_hz"] = [80000.]*len(modes)
            cases = loads()
            cases["overspeed_107pct"]["rpm"] = c["rpm"]*1.07
            rotors[name] = dict(load_cases=cases, modes=modes, meshes=mesh)
        report = dict(identity=asdict(self.job.identity), source="CalculiX", solver_completed=True,
                      rotor_config_sha256=self.job.rotor_config_sha256, rotors=rotors,
                      burst_ratio=1.4, goodman_MPa=90., creep_data_verified=True)
        self.assertEqual(audit_report(4,report,self.job,{})[0], "PENDING_VERIFICATION")
        rotors["impeller_mixed_flow"]["modes"].clear()
        with self.assertRaisesRegex(ValueError,"MISSING_MODE"):
            audit_report(4,report,self.job,{})

    def test_ross_mismatch(self):
        data = dict(identity=asdict(self.job.identity), rotor_config_sha256="b"*64)
        with self.assertRaisesRegex(ValueError,"rotor_config"):
            audit_report(5, data, self.job,{})
