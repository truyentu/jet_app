"""One row per fabricated part and one per selected purchasing category."""
from dataclasses import dataclass, replace
from ..catalogs import DEFAULT_CATALOG
from .process_plan import IMP, TURB, SHAFT, NOSE


@dataclass(frozen=True)
class BOMRecord:
    part_id: str
    revision: int
    make_buy: str
    quantity: int
    material: str | None
    heat_treatment: str | None
    catalog_code: str | None
    catalog_sha256: str
    process: str
    mass_kg: float | None
    mass_source: str
    inspection: str
    drawing_ref: str
    state_sha256: str
    hot_geometry_sha256: str
    cold_geometry_sha256: str
    mfg_geometry_sha256: str
    approved_evidence: tuple


def generate_bom(state, chain, *, catalog_repository=DEFAULT_CATALOG, approved_evidence=()):
    if chain.hot.state_sha256 != state.state_sha256:
        raise ValueError("STALE geometry")
    cat = catalog_repository
    common = dict(revision=state.revision, state_sha256=state.state_sha256,
                  hot_geometry_sha256=chain.hot.geometry_sha256, cold_geometry_sha256=chain.cold.geometry_sha256,
                  mfg_geometry_sha256=chain.manufacturing.geometry_sha256, catalog_sha256=cat.catalog_sha256,
                  approved_evidence=tuple(approved_evidence))
    rows = []
    estimated = state.auxiliary_context.get("dfam_mass_breakdown",{})
    for key,route in chain.routes.items():
        rho = route["density_kg_m3"]
        volume = chain.cold.assembly.parts[key].volume_mm3
        mass = volume*rho*1e-9 if rho else None
        if not rho and key.startswith("static_monolith_"):
            mass = estimated.get("m_monolith_M"+key.split("_")[2]+"_kg")
        rotating = key in (IMP,TURB,SHAFT,NOSE)
        qa = "CMM, NDT, dynamic balance, modal ping" if rotating else "CMM, CT/NDT, coupon, surface finish"
        rows.append(BOMRecord(key,make_buy="MAKE",quantity=1, material=route["alloy"],
                    heat_treatment=route["heat_treatment"],catalog_code=None,
                    process=route["process"] or "UNRESOLVED", mass_kg=mass,
                    mass_source="geometry_derived" if rho else "estimated", inspection=qa,
                    drawing_ref=f"DWG-{key}-R{state.revision}",**common))
    codes = state.auxiliary_context.get("catalog_summary",{}).get("components",{})
    for name,field,items in (("bearing","bearing",cat.bearings),("seal","seal",cat.seals),
                             ("fuel_pump","pump",cat.fuel_system),("fuel_valve","valve",cat.fuel_system),
                             ("starter_generator","starter",cat.starters)):
        item = next((x for x in items if x.code==codes.get(field)), None)
        if item and field in ("pump","valve") and item.kind != ("BLDC" if field=="pump" else "valve"):
            item = None
        mass = getattr(item,"mass_kg",None)
        rows.append(BOMRecord(name,make_buy="BUY",quantity=2 if name=="bearing" else 1,
                    material=None,heat_treatment=None,catalog_code=item.code if item else None,
                    process="Procure",mass_kg=mass,mass_source="catalog" if mass else "estimated",
                    inspection="Incoming certificate, dimensions and functional test",
                    drawing_ref=f"ICD-{name}-R{state.revision}",**common))
    # The existing model publishes only a pooled COTS budget. Allocate the
    # unreported balance evenly per unit for planning, never as a vendor mass.
    pool = estimated.get("m_cots_accessories_kg")
    unknown = [r for r in rows if r.make_buy=="BUY" and r.mass_kg is None]
    if pool and unknown:
        known = sum(r.mass_kg*r.quantity for r in rows if r.make_buy=="BUY" and r.mass_kg)
        if pool>known:
            share = (pool-known)/sum(r.quantity for r in unknown)
            rows = [replace(r,mass_kg=share) if r in unknown else r for r in rows]
    return tuple(rows)
