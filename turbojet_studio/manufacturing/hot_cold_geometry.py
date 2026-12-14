"""Metric, immutable mesh revisions. Stock is expressed in millimetres."""
from dataclasses import dataclass, replace
from hashlib import sha256
from math import isfinite
from types import MappingProxyType
import json
import numpy as np

from ..catalogs import DEFAULT_CATALOG
from ..geometry import GeometryBuilder, GeometryFidelity
from ..geometry.geometry_model import GeometryAssembly
from ..geometry.geometry_validation import make_part
from ..geometry.mesh import Shell
from ..solvers.dfam_gdt_mfg_1d import compute_ping_test_modal_err_pct
from .distortion_compensation import distortion_budget
from .process_plan import process_plan, IMP, TURB, SHAFT, NOSE
from .tolerance_stackup import FITS, evaluate_stackup


@dataclass(frozen=True)
class GeometryRevision:
    assembly: GeometryAssembly
    parent_geometry_sha256: str
    revision: int
    state_sha256: str

    @property
    def physics_sha256(self):
        return self.assembly.physics_sha256

    @property
    def geometry_sha256(self):
        return self.assembly.geometry_sha256

    def radius_mm(self, key):
        t = self.assembly.parts[key].triangles_mm
        return float(np.hypot(t[...,0], t[...,1]).max())


class HotOperatingGeometry(GeometryRevision):
    pass


class ColdNominalGeometry(GeometryRevision):
    pass


@dataclass(frozen=True)
class ManufacturingGeometry(GeometryRevision):
    machining_allowance_mm: dict
    distortion: dict


@dataclass(frozen=True)
class AsBuiltMeasuredGeometry(GeometryRevision):
    measured_fits_m: dict
    modal_error_pct: float
    stackup: dict


@dataclass(frozen=True)
class GeometryChain:
    hot: HotOperatingGeometry
    cold: ColdNominalGeometry
    manufacturing: ManufacturingGeometry
    routes: dict
    blockers: tuple


def _derive(parent, stage, metadata, transform):
    digest = sha256(json.dumps([stage, parent.geometry_sha256, parent.physics_sha256, metadata],
                               sort_keys=True, allow_nan=False).encode())
    parts = {}
    for key, part in parent.assembly.parts.items():
        shells = {}
        for label,(i,j) in part.named_surfaces.items():
            t = part.triangles_mm[i:j].astype(float)
            transform(key, label, t)
            shells[label] = Shell(t)
        p = make_part((key,part.display_name,part.color_hex), shells)
        if not p.watertight_2manifold:
            raise ValueError(f"{stage} nonmanifold {key}")
        digest.update(key.encode())
        digest.update(p.triangles_mm.tobytes())
        parts[key] = p
    return replace(parent.assembly, parts=MappingProxyType(parts), geometry_sha256=digest.hexdigest(),
                   geometry_source=stage)


def _offset(t, amount, mask=True):
    r = np.hypot(t[...,0],t[...,1])
    selected = (r>1e-6) & mask
    if np.any(r[selected]+amount <= 0):
        raise ValueError("Radial stock exceeds feature radius")
    t[...,:2] *= (1+np.divide(amount,r,out=np.zeros_like(r),where=selected))[...,None]


def build_geometry_chain(state, *, graph=None, catalog_repository=DEFAULT_CATALOG, machining_allowance_mm=None):
    assembly = GeometryBuilder.build(state, graph=graph, fidelity=GeometryFidelity.MANUFACTURING)
    routes, blocks = process_plan(state, assembly, catalog_repository)
    rev = state.revision, state.state_sha256
    hot = HotOperatingGeometry(assembly, assembly.physics_sha256, *rev)
    growth = {IMP:1000*state["imp_rim_centrifugal_dr_m"], TURB:1000*state["turb_rotor_centrifugal_dr_m"]}
    def contract(key, label, t):
        if key not in routes:
            return
        route = routes[key]
        thermal = route["alpha_per_K"]*(route["temperature_K"]-293.15)
        t[...,:2] *= (1-growth.get(key,0)/hot.radius_mm(key))/(1+thermal)
        center = (t[...,2].min()+t[...,2].max())/2
        t[...,2] = center+(t[...,2]-center)/(1+thermal)
    cold = ColdNominalGeometry(_derive(hot,"cold",routes,contract),hot.geometry_sha256,*rev)
    dist, missing = distortion_budget(state)
    blocks.extend(missing)
    stock = dict(datum=1000*state["cnc_allowance_min_m"], bearing=1000*state["cnc_allowance_bearing_bore_m"],
                 spigot=1000*state["cnc_allowance_shroud_flange_m"], shroud=1000*state["cnc_allowance_shroud_flange_m"])
    if machining_allowance_mm is not None:
        if not isfinite(machining_allowance_mm) or machining_allowance_mm < 0:
            raise ValueError("Invalid machining_allowance_mm")
        stock = dict.fromkeys(stock,float(machining_allowance_mm))
    def machine(key,label,t):
        if key not in routes:
            return
        r = np.hypot(t[...,0],t[...,1])
        z = t[...,2]
        if key in (IMP,TURB,SHAFT,NOSE):
            _offset(t,stock["datum"],np.isclose(r,r.max()))
        if label in ("casing","diffuser_case","intake","tunnel","shroud_nozzle","shaft"):
            z[np.isclose(z,z.min())] -= stock["datum"]
            z[np.isclose(z,z.max())] += stock["datum"]
        if label in ("casing","diffuser_case"):
            _offset(t,stock["spigot"],np.isclose(r,r.max()))
        if label=="shaft":
            _offset(t,stock["bearing"],np.isclose(r,assembly.station_layout.r_mm["journal"],rtol=.01)
                    & ~np.isclose(r,r.max()))
        if label=="tunnel":
            _offset(t,-stock["bearing"],np.isclose(r,r.min()))
        if label in ("intake","shroud_nozzle"):
            # Offset the inner contour only. The axial stations of a
            # revolved profile share welded vertices on adjacent triangles.
            _, index = np.unique(z.ravel(),return_inverse=True)
            inner = np.full(index.max()+1,np.inf)
            np.minimum.at(inner,index.ravel(),r.ravel())
            _offset(t,-stock["shroud"],np.isclose(r,inner[index].reshape(r.shape)))
        if routes[key]["lpbf"] and dist["compensation_enabled"]:
            feature = {"tunnel":"bearing","intake":"shroud","shroud_nozzle":"shroud"}.get(label,"flange")
            t[...,:2] *= 1+1000*dist[f"distortion_{feature}_m"]/r.max()
    mfg = ManufacturingGeometry(_derive(cold,"manufacturing",[stock,dist],machine),
                                cold.geometry_sha256,*rev,stock,dist)
    return GeometryChain(hot,cold,mfg,routes,tuple(blocks))


def measure_as_built(state, chain, *, cmm_radii_mm, measured_fits_m, f_meas_Hz, f_fea_Hz):
    parent = chain.manufacturing
    if parent.state_sha256 != state.state_sha256:
        raise ValueError("STALE manufacturing geometry")
    if not cmm_radii_mm or set(cmm_radii_mm)-chain.routes.keys() or set(measured_fits_m)!=set(FITS):
        raise ValueError("CMM part IDs and all three measured fits required")
    if not all(isfinite(v) and v>0 for v in [*cmm_radii_mm.values(),*measured_fits_m.values(),f_meas_Hz,f_fea_Hz]):
        raise ValueError("Invalid CMM / fit / modal measurements")
    def measured(key,label,t):
        if key in cmm_radii_mm:
            t[...,:2] *= cmm_radii_mm[key]/chain.cold.radius_mm(key)
    modal = compute_ping_test_modal_err_pct(f_meas_Hz,f_fea_Hz)
    mesh = _derive(chain.cold,"as_built",[parent.geometry_sha256,cmm_radii_mm,measured_fits_m,
                                          f_meas_Hz,f_fea_Hz],measured)
    report = evaluate_stackup(state,chain.routes,mesh.geometry_sha256,measured_fits_m)
    report["modal_pass"] = modal<=state["qa_ping_test_modal_freq_err_max_pct"]
    return AsBuiltMeasuredGeometry(mesh,parent.geometry_sha256,state.revision+1,state.state_sha256,
                                   dict(measured_fits_m),modal,report)
