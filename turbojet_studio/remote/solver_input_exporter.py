"""Snapshot only the selected design and the catalog records available at dispatch."""
from dataclasses import asdict
from pathlib import Path
from ..catalogs.catalog_repository import DEFAULT_CATALOG
from ..catalogs.materials import Process, get_material
from ..cae.job import encode
from ..cae.ross_runner import rotor_config
from ..geometry import GeometryBuilder, GeometryFidelity


def analysis(state, graph):
    try:
        return GeometryBuilder.build(state, graph=graph, fidelity=GeometryFidelity.ANALYSIS)
    except ValueError as exc:
        raise ValueError(f"ANALYSIS unavailable: {exc}") from exc


def materials_for(state, catalog=DEFAULT_CATALOG):
    # Never infer LPBF orientation, heat treatment or Ti properties from another alloy.
    choices = {
        ("IN713C_cast_HIP", "investment_cast_HIP_CNC"): ("IN713C", Process.INVESTMENT_CAST_HIP),
        ("IN718_forged_CNC", "forged_CNC"): ("IN718", Process.FORGED_CNC),
        ("IN718_LPBF", "LPBF_HIP_XY"): ("IN718", Process.LPBF_HIP_XY),
        ("IN718_LPBF", "LPBF_HIP_Z"): ("IN718", Process.LPBF_HIP_Z),
    }
    records = {}
    for name, material, route in (
        ("turbine_rotor_blisk", state["turbine_rotor_material"], state["turbine_rotor_mfg_route"]),
        ("impeller_mixed_flow", state["comp_impeller_material"], "forged_CNC"
         if state["comp_impeller_material"].endswith("_forged_CNC") else "unspecified"),
    ):
        match = choices.get((material, route))
        if route=="forged_CNC" and not match:
            alloy = material.removesuffix("_forged_CNC")
            if any(m.alloy==alloy and m.process==Process.FORGED_CNC for m in catalog.materials):
                match = alloy, Process.FORGED_CNC
        records[name] = dict(selection=material, route=route,
                             record=asdict(get_material(*match, materials=catalog.materials)) if match else None)
    return records


def export_inputs(state, mission, assembly, contract, job_root: Path, catalog=DEFAULT_CATALOG):
    if assembly.is_preview_only or assembly.fidelity != GeometryFidelity.ANALYSIS:
        raise ValueError("Expected ANALYSIS geometry")
    if state.auxiliary_context["catalog_sha256"] != catalog.catalog_sha256:
        raise ValueError("Unavailable catalog snapshot")
    code = state.auxiliary_context["catalog_summary"]["components"].get("bearing")
    bearing = next((asdict(x) for x in catalog.bearings if x.code == code), None)
    if not bearing:
        raise ValueError("Missing selected bearing")
    stls = assembly.export_binary_stls(job_root / "geometry")
    geometry = dict(geometry_sha256=assembly.geometry_sha256, fidelity="analysis",
                    z_mm=dict(assembly.station_layout.z_mm), r_mm=dict(assembly.station_layout.r_mm),
                    parts={k: dict(file="geometry/"+stls[k].name, volume_mm3=p.volume_mm3,
                                   surfaces=dict(p.named_surfaces), triangles=p.triangle_count)
                           for k,p in assembly.parts.items()})
    design = state.to_canonical_dict()
    rotor = rotor_config(design, geometry, bearing)
    materials = materials_for(state, catalog)
    inputs = dict(design_state=design, mission=mission.to_dict(), geometry_manifest=geometry,
                  materials=materials, bearing=bearing, rotor_config=rotor,
                  solver_contracts=contract)
    files = {f"inputs/{key}.json": encode(obj) for key, obj in inputs.items()}
    files.update({f"geometry/{path.name}": path.read_bytes() for path in stls.values()})
    from ..cae.cfd.boundary_registry import boundary_registry
    files["inputs/fluid_domains.json"] = encode(boundary_registry(assembly))
    base = Path(__file__).resolve().parents[1] / "cae"
    for path in base.rglob("*.py"):
        if path.name not in {"calibration.py", "result_extractor.py"}:
            files["runners/cae/"+path.relative_to(base).as_posix()] = path.read_bytes()
    return files
