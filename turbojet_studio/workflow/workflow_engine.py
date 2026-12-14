"""Deterministic stage diagnostics. No mesh generation during UI refresh."""
from dataclasses import dataclass
from ..core.ast_gate_engine import ASTGateEngine
from ..core.parameter_provenance import get_parameter_origin, ParameterSource
from ..core.verification_status import evaluate_verification_status

STAGES = (
    ("Mission & Requirements","F_sls_target_N fuel_type alt_m M0","Enter the mission in New Blank-Sheet Project"),
    ("Architecture Selection","turbine_arch_type comp_diffuser_type shaft_architecture bearing_arch_type","Review architecture in Component Spec"),
    ("Preliminary Sizing","D2_imp_m OD_max_m N_des_rpm","Run Fast MDA with auto-sizing"),
    ("Cycle & Performance","PR_c Tt4_K mdot_air_kg_s F_net_N","Run Fast MDA and inspect the envelope"),
    ("Component Design","Z_imp_main Z_ngv_vanes Z_rotor_blades","Inspect the component gates and re-solve"),
    ("Mechanical & Thermal","shaft_bearing_span_m bearing_temp_front_K T_rotor_metal_nom_K","Resolve mechanical and thermal gates"),
    ("MDO & Trade Studies","mdo_pareto_population_size mdo_local_autonomous_iters_used","Run MDO and select a feasible trade"),
    ("Parametric CAD","D_case_in_m D4_diff_max_m D2_imp_m","Check manufacturing geometry for interference"),
    ("CFD / FEA / ROSS","remote_3d_gates_passed_count lmp_creep_data_verified","Dispatch a V2 job and import verified reports"),
    ("Manufacturing & BOM","cnc_allowance_min_m lpbf_gcode_runtime_write_locked","Review stock, process materials, GD&T and BOM"),
    ("Test & Qualification","hil_verification_completed qa_build_plate_zero_qualified qa_ngv_coldflow_bench_verified qa_open_combustor_lightoff_verified","Supply HIL, coupons and MRR bench evidence"),
    ("Design Freeze & Release","design_freeze_engineer_signed mrr_freeze_requested","Sign Design Freeze, review build file and release"),
)


@dataclass(frozen=True)
class WorkflowStage:
    number: int
    title: str
    required_inputs: tuple
    locked: tuple
    sources: dict[str,ParameterSource]
    summary: str
    errors: tuple
    missing_evidence: tuple
    exit_criteria_met: bool
    next_action: str

    @property
    def status(self):
        return "READY" if self.exit_criteria_met else "BLOCKED"


class WorkflowEngine:
    def __init__(self,graph):
        self.graph = graph

    def evaluate(self,state,*,ledger=None,report=None,review=None,catalog_repository=None,quick=False):
        s,aux = state,state.auxiliary_context
        report = report or ASTGateEngine(self.graph).evaluate_all(s)
        v = evaluate_verification_status(s,report,self.graph)
        missing = {i:[] for i in range(1,13)}
        errors = {i:[] for i in range(1,13)}
        if not aux.get("mission_spec") and aux.get("design_mode")=="blank_sheet":
            missing[1].append("MissionSpec")
        if aux.get("catalog_summary",{}).get("missing"):
            missing[3].extend(aux["catalog_summary"]["missing"])
        if not s["coupled_mda_converged"] or not aux.get("envelope"):
            missing[4].append("Converged MDA and envelope")
        for r in report.failed_hard_blocks():
            group = int(r.gate_id.split("-")[1])
            stage = {1:4,2:5,3:5,4:5,5:6,6:11,7:10,8:12}[group]
            errors[stage].append(r.gate_id+" "+self.graph.gates_by_id[r.gate_id].name)
        if not any(x[0]==ParameterSource.MDO.value for x in aux.get("parameter_origins",{}).values()):
            missing[7].append("MDO trade study")
        if v.stale_3d or (review and review.state_sha256!=s.state_sha256):
            missing[10].append("STALE manufacturing geometry / evidence")
            review = None
        if review is None and not quick:
            from ..manufacturing.release_package import review_manufacturing, ReleaseBlockedError
            try:
                kwargs = {} if catalog_repository is None else dict(catalog_repository=catalog_repository)
                review = review_manufacturing(s,graph=self.graph,ledger=ledger,**kwargs)
            except ReleaseBlockedError as exc:
                errors[8].append(exc.blockers[-1])
        if not review:
            missing[8].append("MANUFACTURING CAD validation")
            missing[10].append("Current BOM and GD&T review")
        else:
            missing[10].extend(x for x in review.blockers if x.startswith(("GD&T","Material","Build file","G-code",
                "Missing catalog","Nonmanifold","Residual","Preprint","Process","STALE","Thermal",
                "Missing or STALE","Unsupported","Select one","calculix_3d","inherent_strain")))
        audit = aux.get("remote_3d_contract_audit") or {}
        blank = aux.get("design_mode") == "blank_sheet"
        version = "V2" if blank else "V1"
        if (blank and audit.get("evidence_kind") != "job_v2") or v.verified_3d_gates_count != 7 or v.rejected_3d:
            missing[9].append(f"STALE CAE {version}" if v.stale_3d else f"CAE {version} {v.verified_3d_gates_count}/7")
        if identity := audit.get("job_identity"):
            from ..core.parameter_provenance import compute_input_contract_sha256
            if identity.get("input_contract_sha256")!=compute_input_contract_sha256(s):
                missing[9].append("STALE input contract")
        if not s["lmp_creep_data_verified"]:
            missing[9].append("Process-specific creep")
        if not v.hil_verified:
            missing[11].append("HIL")
        if not v.build_plate_zero_verified:
            missing[11].append("Build Plate #0 dual gate")
        for k in ("qa_ngv_coldflow_bench_verified","qa_open_combustor_lightoff_verified","inherent_strain_cantilever_calibrated"):
            if not s[k]:
                missing[11].append(k)
        missing[12].extend(v.blocking_reasons)
        if review:
            missing[12].extend(review.blockers)
            if not review.blockers:
                from ..manufacturing.release_package import evidence_checks
                current,_,build = evidence_checks(s,self.graph,v,ledger)
                missing[12].extend(current)
                if build!=review.inspections["build_file"]:
                    missing[12].append("STALE build review")
        else:
            missing[12].extend(missing[10])
        stages = []
        for i,(title,fields,action) in enumerate(STAGES,1):
            names = tuple(fields.split())
            origins = {k:get_parameter_origin(s,k) for k in names}
            locks = tuple(k for k,o in origins.items() if o.locked)
            sources = {k:o.source for k,o in origins.items()}
            missing[i].extend(k for k in names if s[k] is None)
            result = ", ".join(f"{k}={s[k]}" for k in names)
            if i==10 and review:
                result += f" | {len(review.bom)} BOM rows | {review.gdt['checks']}"
            if i==12:
                result = v.headline
            ready = not (errors[i] or missing[i])
            if not blank and i == 9:
                action = "Dispatch a V1 job and import verified reports"
            if ready:
                action = "Open "+STAGES[i][0] if i<12 else "Export Manufacturing Release Package"
            stages.append(WorkflowStage(i,title,names,locks,sources,result,tuple(errors[i]),
                          tuple(dict.fromkeys(missing[i])),ready,action))
        return tuple(stages)
