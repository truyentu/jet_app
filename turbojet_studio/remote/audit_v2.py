"""Audit one isolated, manifest-verified return. All state updates are locally allowlisted."""
from dataclasses import asdict
from types import MappingProxyType
import re
from ..cae.job import digest, encode, number
from ..cae.geometry_to_fea import mesh_convergence_audit
from ..cae.campbell_evaluator import evaluate_campbell
from ..cae.clearance_verifier import verify_clearance
from ..cae.cfd.convergence_audit import convergence_audit
from .result_manifest_v2 import REPORT_PATHS, strict_object
from .contract_auditor import REMOTE_3D_GATE_IDS, RemoteGateVerdict, ContractAuditReport


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _audit_g44_calculix_fea(data, receipt, metrics):
    c = receipt.contract["fea"]
    require(data["source"] == "CalculiX" and data["solver_completed"] is True, "FEA incomplete")
    require(data["rotor_config_sha256"] == receipt.rotor_config_sha256, "rotor_config_sha256")
    for name, waves in c["rotors"].items():
        rotor = data["rotors"].get(name, {})
        result = evaluate_campbell(rotor.get("modes", []), waves, c["rpm"], c["campbell_margin_pct"])
        metrics[name] = asdict(result)
        require(result.passed, result.status)
        gap = verify_clearance(rotor.get("load_cases", {}), c["rpm"])
        metrics[name]["clearance_mm"] = gap.min_clearance_mm
        require(gap.passed, gap.status)
        levels = rotor.get("meshes", [])
        require(mesh_convergence_audit(levels, c), "MESH_NOT_CONVERGED")
        require(levels[-1]["frequencies_hz"] == [m["frequency_hz"] for m in rotor["modes"]],
                "Fine mesh modes do not match")
    require(number(data["burst_ratio"]) >= c["min_burst_ratio"]
            and number(data["goodman_MPa"]) >= c["min_goodman_MPa"], "Burst/Goodman")
    if not receipt.creep_available or data.get("creep_data_verified") is not True:
        return "PENDING_VERIFICATION", {}
    require(number(data["creep_life_h"]) >= c["min_creep_h"], "Creep life")
    require(data["inherent_strain_verified"] is True and data["node_order_verified"] is True
            and data["hoop_area_weighted"] is True, "FEA evidence incomplete")
    mssi = number(data["pato_crack_index_mssi_max"])
    require(0 <= mssi < 1, "MSSI")
    metrics.update(creep_life_h=data["creep_life_h"], mssi=mssi)
    return "PASS", dict(pato_crack_index_mssi_max=mssi,
                        campbell_diffuser_eo_margin_pct=metrics["impeller_mixed_flow"]["margin_pct"],
                        fea3d_min_burst_ratio=data["burst_ratio"],
                        fea3d_min_goodman_MPa=data["goodman_MPa"],
                        campbell_imp_eo_margin_pct=metrics["impeller_mixed_flow"]["margin_pct"],
                        campbell_turb_eo_margin_pct=metrics["turbine_rotor_blisk"]["margin_pct"],
                        fea3d_c3d10_node_order_verified=True, fea3d_hoop_area_weighted=True,
                        calculix_3d_inherent_strain_verified=True, lmp_creep_data_verified=True)


def _audit_g45_ross(data, receipt, metrics):
    c = receipt.contract["ross"]
    require(data["rotor_config_sha256"] == receipt.rotor_config_sha256, "rotor_config_sha256")
    require(data["source"] == "ROSS" and data["solver_completed"] is True, "ROSS incomplete")
    updates = {k:number(data[k]) for k in ("ross_min_rigid_margin_pct", "ross_min_bending_margin_pct",
                                           "ross_min_log_dec_107pct", "ross_max_op_pp_G25_um")}
    metrics.update(updates)
    require(min(updates["ross_min_rigid_margin_pct"], updates["ross_min_bending_margin_pct"])
            >= c["margin_pct"] and updates["ross_min_log_dec_107pct"] > c["log_dec_min"]
            and 0 < updates["ross_max_op_pp_G25_um"] <= c["max_op_pp_um"], "ROSS limits")
    return "PASS", updates


def in_band(x, bounds):
    return bounds[0] <= number(x) <= bounds[1]


def audit_report(index, data, receipt, metrics):
    require(data["identity"] == asdict(receipt.identity), "JobIdentity mismatch")
    require(data.get("geometry_sha256", receipt.identity.geometry_sha256)
            == receipt.identity.geometry_sha256, "geometry_sha256 mismatch")
    c = receipt.contract
    if index == 4:
        return _audit_g44_calculix_fea(data, receipt, metrics)
    if index == 5:
        return _audit_g45_ross(data, receipt, metrics)
    if index == 0:
        require(data["source"] == "BRepCheck" and data["valid"] is True
                and number(data["solids"]) > 0 and number(data["open_edges"]) == 0, "STEP")
        return "PASS", {}
    domain = {1:"compressor", 2:"combustor", 3:"turbine", 6:"inlet_nozzle"}[index]
    require(data["source"] == "CFD" and data["domain"] == domain, "Invalid CFD source")
    mesh = data["mesh_sha256"]
    require(re.fullmatch("[a-f0-9]{64}", mesh) and data["mesh_audit_sha256"] == mesh,
            "Mesh mismatch")
    audit = convergence_audit(data, c["cfd"])
    metrics.update(asdict(audit), mesh_sha256=mesh, mass_err_pct=data["mass_err_pct"],
                   y_plus_max=data["y_plus_max"], energy_err_pct=data["energy_err_pct"],
                   gci_pct=data["gci_pct"], grid_delta_eta_pts=data["grid_delta_eta_pts"])
    if index == 3 and "interface_energy_err_pct" in data:
        metrics["interface_energy_err_pct"] = number(data["interface_energy_err_pct"])
    require(audit.verification_passed, str(audit.failed))
    updates = {}
    if index == 1:
        require(in_band(data["PR_c"], c["PR_c"]) and c["eta_c_min"] <= number(data["eta"]) <= 1,
                "Compressor PR/eta")
        updates.update(cfd_mass_balance_err_pct=data["mass_err_pct"], cfd_y_plus_actual=data["y_plus_max"],
                       grid_independence_delta_eta_pts=data["grid_delta_eta_pts"])
    elif index == 2:
        require(data["reacting"] is True, "Reacting flow required")
        updates.update(comb_cfd_mass_err_pct=data["mass_err_pct"], comb_cfd_energy_err_pct=data["energy_err_pct"])
    elif index == 3:
        require(data["cht_converged"] is True and c["eta_t_min"] <= number(data["eta"]) <= 1
                and 0 <= number(data["interface_energy_err_pct"]) <= c["cfd"]["energy_err_pct"], "CHT")
        updates.update(turb_cfd_mass_err_pct=data["mass_err_pct"], turb_cfd_y_plus_actual=data["y_plus_max"],
                       turb_cfd_grid_delta_eta_pts=data["grid_delta_eta_pts"], turb_cfd_eta_t_is_actual=data["eta"])
    else:
        metrics["sls_thrust_N"] = number(data["sls_thrust_N"])
        require(in_band(data["sls_thrust_N"], c["sls_thrust_N"]), "SLS thrust outside mission band")
        for point, band in c["mission_thrust_N"].items():
            require(in_band(data["mission_thrust_N"][point], band), "Thrust outside band at "+point)
    # Partial reports may omit sign-off measurements. Never fill them with defaults.
    fields = {
        1: ("SM_cfd_steady_pct", "cfd_urans_revolutions", "tip_clearance_modeled"),
        2: ("comb_cfd_otdf_actual", "comb_cfd_rtdf_actual", "comb_cfd_eta_b_actual"),
        3: ("turb_cfd_ngv_throat_err_pct", "turb_cfd_tip_clearance_modeled", "turb_cfd_fillet_modeled"),
    }
    for key in fields.get(index, ()):
        if key in data:
            value = data[key]
            if key.endswith("_modeled"):
                require(type(value) is bool, key)
            else:
                require(number(value) >= 0, key)
            metrics[key] = updates[key] = value
    return "PASS", updates


def audit_3d_contracts_v2(imported, receipt):
    from ..core.verification_status import _REMOTE
    require(imported.manifest_verified and imported.job_id == receipt.identity.job_id,
            "Missing V2 manifest")
    gates, updates, masses, wall = {}, {}, [], []
    for i, (gid, path) in enumerate(zip(REMOTE_3D_GATE_IDS, REPORT_PATHS, strict=True)):
        sha = imported.file_sha256.get(path)
        metrics, reasons, status = {}, (), "PENDING_3D_SOLVE"
        if sha:
            raw = (imported.extract_dir/path).read_bytes()
            require(digest(raw) == sha, "Result changed after import")
            try:
                status, values = audit_report(i, strict_object(raw), receipt, metrics)
                updates.update(values)
                if status == "PENDING_VERIFICATION":
                    reasons = ("Missing verified process-specific creep data",)
                if "mass_err_pct" in metrics:
                    masses.append(metrics["mass_err_pct"])
                    wall.append(metrics["y_plus_max"])
            except (KeyError, AttributeError, IndexError, TypeError, ValueError, ArithmeticError) as exc:
                status, reasons = "REJECT", (str(exc),)
        updates[_REMOTE[gid][1]] = status == "PASS"
        gates[gid] = RemoteGateVerdict(gid, status, path, bool(sha), sha, {"verified":status=="PASS"},
                                       metrics, reasons)
    passed = sum(x.status == "PASS" for x in gates.values())
    rejected = sum(x.status == "REJECT" for x in gates.values())
    pending = len(gates) - passed - rejected
    mass, yp = max(masses, default=None), max(wall, default=None)
    fea, ross = updates["remote_3d_fea_completed"], updates["remote_ross_completed"]
    updates.update(remote_3d_job_queue_count=len(gates), remote_3d_gates_passed_count=passed,
                   remote_3d_gates_pending_count=pending, remote_cfd_mass_balance_err_max_pct=mass,
                   remote_cfd_yplus_max=yp, calculix_3d_inherent_strain_verified=fea)
    overall = "REJECT" if rejected else "PENDING_3D_SOLVE" if pending else "PASS_3D_ALL_7"
    sha = digest(encode([imported.manifest_body_sha256, [v.to_dict() for v in gates.values()]]))
    return ContractAuditReport(imported.extract_dir, MappingProxyType(gates), 7, passed, pending,
                               rejected, mass, yp, ross, fea, fea, MappingProxyType(updates),
                               overall, sha, asdict(receipt.identity), imported.manifest_body_sha256)
