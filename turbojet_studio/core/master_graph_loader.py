"""Read-only loader and integrity validator for `docs/software_specs/master_parameter_graph.yaml`
and subsystem schemas `docs/software_specs/schemas/01..08.yaml`.

Never modifies any file under `docs/software_specs/`, `papers/`, or `JE-180`.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Tuple

import yaml

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

SUBSYSTEM_IDS: Tuple[str, ...] = (
    "01_cycle_thermo_cht",
    "02_compressor_diffuser",
    "03_combustor_injection",
    "04_turbine_hot_section",
    "05_fea_rotordynamics",
    "06_inlet_nozzle_control",
    "07_dfam_mfg_qa",
    "08_software_arch_llm_mdo",
)

# 32 Canonical Cross-Subsystem Bus variables locked in docs/software_specs/00_SCHEMA_CONTRACT.md
CANONICAL_BUS_VARS: Tuple[str, ...] = (
    "F_sls_target_N",
    "OD_max_m",
    "alt_m",
    "M0",
    "mdot_air_kg_s",
    "PR_c",
    "eta_c_is",
    "Tt3_K",
    "Pt3_Pa",
    "combustor_dp_frac",
    "combustor_heat_loss_frac",
    "secondary_air_bleed_frac",
    "bearing_lube_fuel_frac",
    "Tt4_K",
    "Pt4_Pa",
    "mdot_fuel_comb_kg_s",
    "eta_t_is",
    "Tt5_K",
    "Pt5_Pa",
    "tsfc_comb_kg_N_h",
    "tsfc_total_tank_kg_N_h",
    "N_des_rpm",
    "D2_imp_m",
    "A4_ngv_throat_m2",
    "A9_geom_m2",
    "turbine_AnN2_in2_rpm2",
    "bearing_dmN_mm_rpm",
    "J_rotor_kg_m2",
    "m_rotor_kg",
    "stator_thermal_break_m",
    "fuel_pump_tau_s",
    "fuel_pump_dead_time_s",
)

NON_NUMERIC_UNITS = frozenset({"bool", "enum", "string"})


class MasterGraphError(RuntimeError):
    """Raised when master_parameter_graph.yaml or schemas/01..08.yaml fail contract checks."""


def default_repo_root() -> Path:
    """Resolve the repository root containing `docs/software_specs/`."""
    return Path(__file__).resolve().parents[2]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class ParameterSpec:
    name: str
    symbol: str
    unit: str
    owner_subsystem: str
    kind: str
    valid_range: Optional[Tuple[float, float]]
    je180_golden_value: Any
    optimization_role: str
    referenced_by: Tuple[str, ...]
    description: str
    upstream_from: Tuple[str, ...]
    downstream_to: Tuple[str, ...]
    evidence: Tuple[Mapping[str, Any], ...]
    allowed_values: Optional[Tuple[str, ...]] = None

    schema_nullable: Optional[bool] = None

    @property
    def is_numeric(self) -> bool:
        return self.unit not in NON_NUMERIC_UNITS

    @property
    def is_nullable(self) -> bool:
        return self.schema_nullable if self.schema_nullable is not None else self.je180_golden_value is None


@dataclass(frozen=True, slots=True)
class GateSpec:
    gate_id: str
    subsystem_id: str
    name: str
    expression: str
    severity: str  # "HARD_BLOCK" | "WARNING"
    evidence: Tuple[Mapping[str, Any], ...]


@dataclass(frozen=True, slots=True)
class CouplingLoopSpec:
    loop_id: str
    defined_in: str
    from_subsystem: str
    to_subsystem: str
    variables: Tuple[str, ...]
    convergence_criterion: str


@dataclass(frozen=True, slots=True)
class DataGapSpec:
    gap_id: str
    defined_in: str
    description: str
    affected_parameters: Tuple[str, ...]
    fallback_policy: str


@dataclass(frozen=True, slots=True)
class EquationSpec:
    eq_id: str
    subsystem_id: str
    name: str
    formula: str
    variables: Tuple[str, ...]
    validity_bounds: str


@dataclass(frozen=True, slots=True)
class MasterGraph:
    schema_version: str
    loaded_subsystems: Tuple[str, ...]
    parameters: Mapping[str, ParameterSpec]
    gates: Tuple[GateSpec, ...]
    gates_by_id: Mapping[str, GateSpec]
    coupling_loops: Tuple[CouplingLoopSpec, ...]
    data_gaps_p0: Tuple[DataGapSpec, ...]
    equations: Tuple[EquationSpec, ...]
    canonical_bus_vars: Tuple[str, ...]
    source_sha256: Mapping[str, str]
    repo_root: Path

    @property
    def total_unique_parameters(self) -> int:
        return len(self.parameters)

    @property
    def hard_block_gates(self) -> Tuple[GateSpec, ...]:
        return tuple(g for g in self.gates if g.severity == "HARD_BLOCK")

    @property
    def warning_gates(self) -> Tuple[GateSpec, ...]:
        return tuple(g for g in self.gates if g.severity == "WARNING")

    @property
    def unique_loop_ids(self) -> Tuple[str, ...]:
        seen: List[str] = []
        for lp in self.coupling_loops:
            if lp.loop_id not in seen:
                seen.append(lp.loop_id)
        return tuple(seen)

    @property
    def unique_data_gaps_p0(self) -> Tuple[DataGapSpec, ...]:
        seen: Dict[str, DataGapSpec] = {}
        for gp in self.data_gaps_p0:
            if gp.gap_id not in seen:
                seen[gp.gap_id] = gp
        return tuple(seen.values())

    def parameters_for_subsystem(self, subsystem_id: str, *, owned_only: bool = False) -> Tuple[ParameterSpec, ...]:
        if owned_only:
            return tuple(p for p in self.parameters.values() if p.owner_subsystem == subsystem_id)
        return tuple(p for p in self.parameters.values() if subsystem_id in p.referenced_by)

    def gates_for_subsystem(self, subsystem_id: str) -> Tuple[GateSpec, ...]:
        return tuple(g for g in self.gates if g.subsystem_id == subsystem_id)

    def golden_values_dict(self) -> Dict[str, Any]:
        return {name: spec.je180_golden_value for name, spec in self.parameters.items()}


_PAREN_GROUPS_RE = re.compile(r"\(([^()]+)\)")
_BRACKET_NOTE_RE = re.compile(r"\[[^\]]*\]")


def _extract_enum_choices(name: str, unit: str, description: str, golden_value: Any) -> Optional[Tuple[str, ...]]:
    """Deterministically extract allowed enum values from schema parameter description."""
    if unit != "enum":
        return None

    candidates: List[Tuple[str, ...]] = []
    for raw_group in reversed(_PAREN_GROUPS_RE.findall(description)):
        body = raw_group.strip()
        if body.lower().startswith("enum:"):
            body = body[5:].strip()
        if "|" in body:
            parts = [p.strip() for p in body.split("|") if p.strip()]
        elif " vs " in body:
            cleaned = _BRACKET_NOTE_RE.sub("", body)
            parts = [p.strip() for p in cleaned.split(" vs ") if p.strip()]
        elif "," in body:
            parts = [p.strip() for p in body.split(",") if p.strip()]
        else:
            parts = [body] if body else []

        # Strip any inline bracket annotations and validate token shape (no spaces inside enum token)
        cleaned_parts: List[str] = []
        valid_tokens = True
        for tok in parts:
            tok = _BRACKET_NOTE_RE.sub("", tok).strip()
            if not tok or " " in tok:
                valid_tokens = False
                break
            if tok not in cleaned_parts:
                cleaned_parts.append(tok)
        if valid_tokens and cleaned_parts:
            if golden_value is None or str(golden_value) in cleaned_parts:
                return tuple(cleaned_parts)
            candidates.append(tuple(cleaned_parts))

    if candidates:
        vals = list(candidates[0])
        if golden_value is not None and str(golden_value) not in vals:
            vals.append(str(golden_value))
        return tuple(vals)

    if golden_value is not None:
        return (str(golden_value),)
    raise MasterGraphError(f"Could not extract allowed enum choices for '{name}' from description: {description!r}")


def _freeze_mapping_list(items: Any) -> Tuple[Mapping[str, Any], ...]:
    if not isinstance(items, list):
        return ()
    return tuple(MappingProxyType(dict(it)) for it in items if isinstance(it, dict))


def load_master_graph(repo_root: Optional[Path] = None) -> MasterGraph:
    """Load and cross-verify master_parameter_graph.yaml + schemas/01..08.yaml (strictly read-only)."""
    root = Path(repo_root).resolve() if repo_root is not None else default_repo_root()
    specs_dir = root / "docs" / "software_specs"
    master_path = specs_dir / "master_parameter_graph.yaml"
    schemas_dir = specs_dir / "schemas"

    if not master_path.is_file():
        raise MasterGraphError(f"Missing master parameter graph: {master_path}")

    source_hashes: Dict[str, str] = {
        master_path.relative_to(root).as_posix(): _sha256_file(master_path)
    }

    master_doc = yaml.load(master_path.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
    if not isinstance(master_doc, dict):
        raise MasterGraphError("Root of master_parameter_graph.yaml must be a YAML mapping")

    loaded_subs = tuple(str(s) for s in master_doc.get("loaded_subsystems", []))
    if loaded_subs != SUBSYSTEM_IDS:
        raise MasterGraphError(
            f"loaded_subsystems mismatch: got {loaded_subs}, expected {SUBSYSTEM_IDS}"
        )

    # Load all 8 subsystem YAML schemas for gates, equations, and full parameter metadata
    owner_param_meta: Dict[str, Dict[str, Any]] = {}
    unit_registry: Dict[str, Dict[str, str]] = {}
    owner_registry: Dict[str, set[str]] = {}
    gates_list: List[GateSpec] = []
    gates_by_id: Dict[str, GateSpec] = {}
    equations_list: List[EquationSpec] = []

    for sub_id in SUBSYSTEM_IDS:
        schema_path = schemas_dir / f"{sub_id}.yaml"
        if not schema_path.is_file():
            raise MasterGraphError(f"Missing subsystem schema YAML: {schema_path}")
        source_hashes[schema_path.relative_to(root).as_posix()] = _sha256_file(schema_path)
        doc = yaml.load(schema_path.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
        if not isinstance(doc, dict) or doc.get("subsystem_id") != sub_id:
            raise MasterGraphError(f"Subsystem ID mismatch inside {schema_path}")

        for prm in doc.get("parameters", []):
            pname = str(prm["name"])
            unit = str(prm["unit"])
            owner = str(prm["owner_subsystem"])
            unit_registry.setdefault(pname, {})[sub_id] = unit
            owner_registry.setdefault(pname, set()).add(owner)
            if pname not in owner_param_meta or owner == sub_id:
                owner_param_meta[pname] = prm

        for g in doc.get("gates", []):
            gid = str(g["id"])
            sev = str(g["severity"])
            if sev not in ("HARD_BLOCK", "WARNING"):
                raise MasterGraphError(f"Invalid gate severity {sev!r} on {gid}")
            if gid in gates_by_id:
                raise MasterGraphError(f"Duplicate gate ID {gid!r} across schemas")
            gspec = GateSpec(
                gate_id=gid,
                subsystem_id=sub_id,
                name=str(g.get("name", gid)),
                expression=str(g["expression"]),
                severity=sev,
                evidence=_freeze_mapping_list(g.get("evidence", [])),
            )
            gates_list.append(gspec)
            gates_by_id[gid] = gspec

        seen_eq_ids: set[str] = set()
        for eq in doc.get("equations", []):
            eq_id = str(eq["id"])
            if eq_id in seen_eq_ids:
                raise MasterGraphError(f"Duplicate equation ID {eq_id!r} inside {schema_path}")
            seen_eq_ids.add(eq_id)
            equations_list.append(
                EquationSpec(
                    eq_id=eq_id,
                    subsystem_id=sub_id,
                    name=str(eq.get("name", eq_id)),
                    formula=str(eq["formula"]),
                    variables=tuple(str(v) for v in eq.get("variables", [])),
                    validity_bounds=str(eq.get("validity_bounds", "")),
                )
            )

    # Verify zero cross-subsystem unit or ownership conflicts
    for pname, sub_units in unit_registry.items():
        if len(set(sub_units.values())) > 1:
            raise MasterGraphError(f"Cross-subsystem unit conflict for {pname}: {sub_units}")
        if len(owner_registry[pname]) > 1:
            raise MasterGraphError(
                f"Cross-subsystem owner conflict for {pname}: {sorted(owner_registry[pname])}"
            )

    # Build frozen ParameterSpec dictionary directly from master_parameter_graph.yaml
    params_map: Dict[str, ParameterSpec] = {}
    for entry in master_doc.get("parameters", []):
        pname = str(entry["name"])
        if pname in params_map:
            raise MasterGraphError(f"Duplicate parameter {pname!r} in master_parameter_graph.yaml")
        raw_range = entry.get("valid_range")
        vrange: Optional[Tuple[float, float]]
        if raw_range is None:
            vrange = None
        else:
            if not (isinstance(raw_range, list) and len(raw_range) == 2):
                raise MasterGraphError(f"Invalid valid_range for {pname}: {raw_range!r}")
            lo, hi = float(raw_range[0]), float(raw_range[1])
            if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
                raise MasterGraphError(f"Invalid numeric bounds for {pname}: [{lo}, {hi}]")
            vrange = (lo, hi)

        rich = owner_param_meta.get(pname, {})
        if pname in unit_registry and str(entry["unit"]) != next(iter(unit_registry[pname].values())):
            raise MasterGraphError(
                f"Unit drift between master_parameter_graph.yaml and schemas for {pname}"
            )

        desc_str = str(rich.get("description", ""))
        unit_str = str(entry["unit"])
        golden_val = entry.get("je180_golden_value")
        allowed_vals = _extract_enum_choices(pname, unit_str, desc_str, golden_val)

        params_map[pname] = ParameterSpec(
            name=pname,
            symbol=str(entry.get("symbol", pname)),
            unit=unit_str,
            owner_subsystem=str(entry["owner_subsystem"]),
            kind=str(entry["kind"]),
            valid_range=vrange,
            je180_golden_value=golden_val,
            optimization_role=str(entry["optimization_role"]),
            referenced_by=tuple(str(s) for s in entry.get("referenced_by", [])),
            description=desc_str,
            upstream_from=tuple(str(s) for s in rich.get("upstream_from", [])),
            downstream_to=tuple(str(s) for s in rich.get("downstream_to", [])),
            evidence=_freeze_mapping_list(rich.get("evidence", [])),
            allowed_values=allowed_vals,
            schema_nullable=golden_val is None,
        )

    expected_count = int(master_doc.get("total_unique_parameters", -1))
    if len(params_map) != expected_count:
        raise MasterGraphError(
            f"Parameter count mismatch: loaded {len(params_map)}, header says {expected_count}"
        )

    if set(params_map.keys()) != set(owner_param_meta.keys()):
        missing_in_master = sorted(set(owner_param_meta.keys()) - set(params_map.keys()))
        extra_in_master = sorted(set(params_map.keys()) - set(owner_param_meta.keys()))
        raise MasterGraphError(
            f"master_parameter_graph.yaml out of sync with schemas/01..08.yaml "
            f"(missing={missing_in_master}, extra={extra_in_master})"
        )

    missing_bus = [v for v in CANONICAL_BUS_VARS if v not in params_map]
    if missing_bus:
        raise MasterGraphError(f"Missing canonical bus variables: {missing_bus}")

    if len({eq.eq_id for eq in equations_list}) != len(equations_list):
        raise MasterGraphError("Duplicate equation IDs detected across subsystem schemas")

    loops_tuple = tuple(
        CouplingLoopSpec(
            loop_id=str(lp["id"]),
            defined_in=str(lp["defined_in"]),
            from_subsystem=str(lp["from_subsystem"]),
            to_subsystem=str(lp["to_subsystem"]),
            variables=tuple(str(v) for v in lp.get("variables", [])),
            convergence_criterion=str(lp.get("convergence_criterion", "")),
        )
        for lp in master_doc.get("coupling_loops", [])
    )
    for lp in loops_tuple:
        unknown_lp = [v for v in lp.variables if v not in params_map]
        if unknown_lp:
            raise MasterGraphError(f"Coupling loop {lp.loop_id} references unknown parameters: {unknown_lp}")

    gaps_tuple = tuple(
        DataGapSpec(
            gap_id=str(gp["gap_id"]),
            defined_in=str(gp["defined_in"]),
            description=str(gp.get("description", "")),
            affected_parameters=tuple(str(p) for p in gp.get("affected_parameters", [])),
            fallback_policy=str(gp.get("fallback_policy", "")),
        )
        for gp in master_doc.get("data_gaps_p0", [])
    )
    for gp in gaps_tuple:
        unknown_gp = [v for v in gp.affected_parameters if v not in params_map]
        if unknown_gp:
            raise MasterGraphError(f"Data gap {gp.gap_id} references unknown parameters: {unknown_gp}")

    return MasterGraph(
        schema_version=str(master_doc.get("schema_version", "1.0")),
        loaded_subsystems=loaded_subs,
        parameters=MappingProxyType(params_map),
        gates=tuple(gates_list),
        gates_by_id=MappingProxyType(gates_by_id),
        coupling_loops=loops_tuple,
        data_gaps_p0=gaps_tuple,
        equations=tuple(equations_list),
        canonical_bus_vars=CANONICAL_BUS_VARS,
        source_sha256=MappingProxyType(source_hashes),
        repo_root=root,
    )
