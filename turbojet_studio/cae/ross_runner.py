"""Timoshenko worker specification. Dynamic coefficients must come from the worker."""
from pathlib import Path
from .job import read_job, digest, encode


def rotor_config(state, geometry, bearing):
    s, z = state["values"], geometry["z_mm"]
    if (bearing["code"] != state["auxiliary_context"]["catalog_summary"]["components"]["bearing"]
            or bearing["bore_d_m"] != s["bearing_bore_d_m"]
            or bearing["outer_D_m"] != s["bearing_outer_D_m"]):
        raise ValueError("Bearing selection inconsistent with design")
    discs = []
    for name, start, end in (("impeller_mixed_flow", "imp_start", "imp_end"),
                             ("turbine_rotor_blisk", "rotor_start", "turb_end")):
        part = geometry["parts"][name]
        discs.append(dict(part=name, z_m=(z[start]+z[end])/2000,
                          volume_m3=part["volume_mm3"]*1e-9, surface=part["file"]))
    bearings = [dict(z_m=z[k]/1000, component=bearing) for k in ("brg_front", "brg_rear")]
    nodes = sorted({x["z_m"] for x in discs + bearings})
    solid = s["shaft_architecture"] == "solid_shaft_small_micro"
    shaft = dict(nodes_m=nodes, od_m=geometry["r_mm"]["shaft"]*.002,
                 id_m=0. if solid else s["shaft_hollow_id_m"], material=s["shaft_material"],
                 shear_effects=True, rotary_inertia=True, gyroscopic=True)
    return dict(model="Timoshenko", geometry_sha256=geometry["geometry_sha256"],
                rpm=s["N_des_rpm"], shaft=shaft, disks=discs, bearings=bearings)


def prepare_ross(job_root: Path):
    job = read_job(job_root)
    config = rotor_config(job["design_state"], job["geometry_manifest"], job["bearing"])
    if digest(encode(config)) != job["rotor_config_sha256"]:
        raise ValueError("Inconsistent rotor_config_sha256")
    return dict(config=config, rotor_config_sha256=job["rotor_config_sha256"],
                identity=job["identity"])


def run_ross(job_root: Path, *, worker, timeout=3600):
    from .runtime import run_worker
    return run_worker(job_root, "ross", prepare_ross(job_root), worker, timeout)
