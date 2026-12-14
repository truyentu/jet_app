"""Zero-eval AST-Sandboxed Deterministic Gatekeeper Engine (102 HARD_BLOCK + 22 WARNING = 124 Gates).

Strictly enforces:
  - EQ-08-13 & GATE-08-07 (#060 CFD Forge p.3, 6): Only deterministic Python AST evaluation
    may emit PASS / FAIL / WARNING / PENDING_3D_SOLVE verdicts — zero `eval()`, zero `exec()`,
    zero LLM self-approval.
  - Fail-closed semantics: any type error, division by zero, missing symbol, NaN comparison,
    or sandbox violation marks the gate as FAIL/ERROR (never silently passes).
  - Exact two-pass evaluation for meta-gates referencing `total_hard_gates_failed_count`
    (GATE-08-03, GATE-08-14) so stale state counters can never mask a failing HARD_BLOCK gate.
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import io
import json
import math
import operator
import tokenize
from dataclasses import dataclass, is_dataclass
from types import MappingProxyType, SimpleNamespace
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Set, Tuple

from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import GateSpec, MasterGraph

MAX_AST_DEPTH = 48
MAX_AST_NODES = 600
MAX_EXPONENT_ABS = 100.0
MAX_COMPREHENSION_ITEMS = 10_000

_ALLOWED_BINOPS: Mapping[type, Callable[[Any, Any], Any]] = MappingProxyType(
    {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
)

_ALLOWED_UNARYOPS: Mapping[type, Callable[[Any], Any]] = MappingProxyType(
    {
        ast.Not: operator.not_,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }
)

_ALLOWED_CMPOPS = (
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
)

ALLOWED_FUNCTION_NAMES: FrozenSet[str] = frozenset(
    {
        "abs",
        "min",
        "max",
        "all",
        "any",
        "ceil",
        "floor",
        "gcd",
        "tan",
        "sqrt",
        "h_air",
        "h_gas",
        "max_corner",
        "F_net_on_design",
        "F_net_CP2_matched",
    }
)

_ALLOWED_NODE_TYPES = (
    ast.Expression,
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Tuple,
    ast.List,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Mod,
    ast.Pow,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
    ast.IfExp,
    ast.Attribute,
    ast.Call,
    ast.GeneratorExp,
    ast.comprehension,
)

_META_GATE_VAR = "total_hard_gates_failed_count"
_BUILTIN_LITERAL_NAMES = frozenset({"True", "False", "None", "true", "false", "null", "pi"})

# Verification / remote-3D / QA / HIL evidence fields excluded from physical design fingerprint
# so importing 3D evidence or signing Design Freeze does not mutate the physics fingerprint,
# whereas editing ANY physical/mission/geometry/material/architecture parameter immediately invalidates it.
VERIFICATION_EVIDENCE_EXCLUSION_KEYS: FrozenSet[str] = frozenset(
    {
        "cad_solids_watertight_2manifold",
        "turb_cfd_ngv_throat_err_pct",
        "cfd_mass_balance_err_pct",
        "cfd_y_plus_actual",
        "SM_cfd_steady_pct",
        "grid_independence_delta_eta_pts",
        "tip_clearance_modeled",
        "cfd_urans_revolutions",
        "cfd_run_completed",
        "comp_map_3d_cfd_updated",
        "comb_cfd_mass_err_pct",
        "comb_cfd_energy_err_pct",
        "comb_cfd_otdf_actual",
        "comb_cfd_rtdf_actual",
        "comb_cfd_eta_b_actual",
        "comb_cfd_run_completed",
        "turb_cfd_mass_err_pct",
        "turb_cfd_y_plus_actual",
        "turb_cfd_grid_delta_eta_pts",
        "turb_cfd_eta_t_is_actual",
        "turb_cfd_tip_clearance_modeled",
        "turb_cfd_fillet_modeled",
        "turb_cfd_run_completed",
        "fea3d_min_burst_ratio",
        "fea3d_min_goodman_MPa",
        "campbell_imp_eo_margin_pct",
        "campbell_turb_eo_margin_pct",
        "campbell_diffuser_eo_margin_pct",
        "fea3d_c3d10_node_order_verified",
        "fea3d_hoop_area_weighted",
        "remote_3d_fea_completed",
        "calculix_3d_inherent_strain_verified",
        "pato_crack_index_mssi_max",
        "lmp_creep_data_verified",
        "ross_min_rigid_margin_pct",
        "ross_min_bending_margin_pct",
        "ross_min_log_dec_107pct",
        "ross_max_op_pp_G25_um",
        "remote_ross_completed",
        "s_duct_3d_cfd_verified",
        "hil_verification_completed",
        "hil_fault_injection_pass_rate_pct",
        "pump_bench_id_completed",
        "qa_build_plate_zero_qualified",
        "inherent_strain_cantilever_calibrated",
        "qa_ngv_coldflow_bench_verified",
        "qa_open_combustor_lightoff_verified",
        "lpbf_relative_density_pct",
        "lpbf_meltpool_D_over_W",
        "lpbf_meltpool_D_over_t",
        "lpbf_lof_overlap_index",
        "lpbf_meltpool_L_over_W",
        "qa_sem_laves_delta_chain_free",
        "qa_astm_e8_rt_ys_MPa",
        "qa_astm_e8_rt_elong_pct",
        "qa_astm_e21_650C_ys_MPa",
        "qa_astm_e21_650C_uts_MPa",
        "qa_astm_e21_650C_elong_pct",
        "qa_xy_z_anisotropy_max_pct",
        "qa_ndt_ct_max_pore_um",
        "fadec_hotfire_signoff_requested",
        "hot_section_signoff_requested",
        "structural_3d_signoff_requested",
        "mrr_freeze_requested",
    }
)

_REMOTE_3D_RESET_SUB08_KEYS: Tuple[str, ...] = (
    "remote_3d_gates_passed_count",
    "remote_cfd_mass_balance_err_max_pct",
    "remote_cfd_yplus_max",
    "remote_dispatch_hitl_approved",
    "design_freeze_hitl_signoff_requested",
    "design_freeze_engineer_signed",
    "system_tr_level_current",
)


def compute_design_physics_sha256(state: DesignState, graph: MasterGraph) -> str:
    """Deterministic SHA-256 over all physical/mission/geometry/material/architecture engine parameters (01..07).

    Invariant under UI backend changes, 3D result imports, and HITL/Design Freeze flags, but
    immediately changes whenever ANY engine design parameter changes (preventing stale 3D ACCEPT).
    """
    payload: Dict[str, Any] = {}
    for pname in sorted(graph.parameters.keys()):
        spec = graph.parameters[pname]
        if spec.owner_subsystem == "08_software_arch_llm_mdo":
            continue
        if pname in VERIFICATION_EVIDENCE_EXCLUSION_KEYS:
            continue
        # A blank-sheet build inspection changes the evidence, not the CAE inputs.
        # Keep this independent of the solver’s shared remote-result reset policy.
        if pname == "qa_preprint_buildfile_audit_passed" and state.auxiliary_context.get("design_mode") == "blank_sheet":
            continue
        val = state[pname]
        if isinstance(val, float) and math.isfinite(val):
            payload[pname] = round(val, 9)
        else:
            payload[pname] = val
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_3d_invalidation_updates(state: DesignState, graph: MasterGraph) -> Dict[str, Any]:
    """Build schema-consistent reset updates clearing stale 3D verification & Design Freeze sign-off."""
    updates: Dict[str, Any] = {}
    for pname in sorted(VERIFICATION_EVIDENCE_EXCLUSION_KEYS | frozenset(_REMOTE_3D_RESET_SUB08_KEYS)):
        if pname in graph.parameters:
            spec = graph.parameters[pname]
            if state.auxiliary_context.get("design_mode") == "blank_sheet":
                updates[pname] = None if spec.is_nullable else (False if spec.unit == "bool" else spec.valid_range[0])
            else:
                updates[pname] = spec.je180_golden_value
    if state.auxiliary_context.get("design_mode") == "blank_sheet":
        # Never restore baseline CAD, CFD or FEA claims on a mission design.
        updates.update(cad_solids_watertight_2manifold=False, turb_cfd_ngv_throat_err_pct=None,
                       fea3d_c3d10_node_order_verified=False, system_tr_level_current=1)
    queue_cnt = int(state["remote_3d_job_queue_count"] or 7)
    updates["remote_3d_gates_passed_count"] = 0
    updates["remote_3d_gates_pending_count"] = max(0, queue_cnt)
    return updates


class GateSandboxSecurityError(ValueError):
    """Raised when an expression violates the strict AST allowlist or security sandbox."""


class _GateEvalRuntimeError(RuntimeError):
    """Internal error captured as a fail-closed gate ERROR verdict."""


def _validate_ast_tree(tree: ast.AST) -> None:
    """Statically validate an expression AST against strict node, depth, and call allowlists."""
    if not isinstance(tree, ast.Expression):
        raise GateSandboxSecurityError("Only single Python expressions are permitted")

    node_count = 0

    def _walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if depth > MAX_AST_DEPTH:
            raise GateSandboxSecurityError(f"AST depth exceeds limit ({MAX_AST_DEPTH})")
        if node_count > MAX_AST_NODES:
            raise GateSandboxSecurityError(f"AST node count exceeds limit ({MAX_AST_NODES})")

        if not isinstance(node, _ALLOWED_NODE_TYPES):
            raise GateSandboxSecurityError(f"Disallowed AST node type: {type(node).__name__}")

        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise GateSandboxSecurityError(f"Access to private/dunder identifier '{node.id}' is forbidden")

        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise GateSandboxSecurityError(f"Access to private/dunder attribute '.{node.attr}' is forbidden")

        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise GateSandboxSecurityError("Only direct calls to allowlisted function names are permitted")
            if node.func.id not in ALLOWED_FUNCTION_NAMES:
                raise GateSandboxSecurityError(f"Call to non-allowlisted function '{node.func.id}' is forbidden")
            if node.keywords:
                raise GateSandboxSecurityError("Keyword arguments are not permitted in gate expressions")

        elif isinstance(node, ast.comprehension):
            if node.is_async:
                raise GateSandboxSecurityError("Async comprehensions are forbidden")
            if not isinstance(node.target, ast.Name):
                raise GateSandboxSecurityError("Comprehension target must be a simple variable name")
            if node.target.id.startswith("_"):
                raise GateSandboxSecurityError(f"Forbidden comprehension target '{node.target.id}'")

        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, str, bool, type(None))):
                raise GateSandboxSecurityError(f"Unsupported constant type: {type(node.value).__name__}")

        for child in ast.iter_child_nodes(node):
            _walk(child, depth + 1)

    _walk(tree, 0)


def _normalize_caret_exponentiation(expression: str) -> str:
    """Rewrite mathematical caret operator `^` to Python exponentiation `**` outside string literals.

    Preserves standard exponentiation precedence (`0.5 * x^2` -> `0.5 * x**2`, NOT `(0.5 * x) ** 2`)
    for read-only YAML gate expressions such as `GATE-01-05` (`V9_m_s^2`).
    """
    if "^" not in expression:
        return expression
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(expression).readline))
    except (tokenize.TokenError, IndentationError) as exc:
        raise GateSandboxSecurityError(f"Tokenization error in expression: {exc}") from exc

    out_tokens: List[Tuple[int, str]] = []
    for tok_type, tok_str, _, _, _ in tokens:
        if tok_type == tokenize.ENDMARKER:
            continue
        if tok_type == tokenize.OP and tok_str == "^":
            out_tokens.append((tokenize.OP, "**"))
        else:
            out_tokens.append((tok_type, tok_str))
    return tokenize.untokenize(out_tokens).strip()


def compile_safe_expression(expression: str) -> ast.Expression:
    """Parse and statically verify an expression against the AST security sandbox."""
    if not isinstance(expression, str) or not expression.strip():
        raise GateSandboxSecurityError("Gate expression must be a non-empty string")
    normalized = _normalize_caret_exponentiation(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise GateSandboxSecurityError(f"Syntax error in expression: {exc}") from exc
    _validate_ast_tree(tree)
    return tree


def extract_expression_variables(expression: str) -> Tuple[str, ...]:
    """Return sorted parameter/context symbol names referenced by a validated gate expression."""
    tree = compile_safe_expression(expression)
    comp_targets: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.comprehension) and isinstance(node.target, ast.Name):
            comp_targets.add(node.target.id)

    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if (
                node.id not in ALLOWED_FUNCTION_NAMES
                and node.id not in _BUILTIN_LITERAL_NAMES
                and node.id not in comp_targets
            ):
                names.add(node.id)
    return tuple(sorted(names))


def _require_finite_real(val: Any, context: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise _GateEvalRuntimeError(f"{context} requires finite real number, got {type(val).__name__}")
    fval = float(val)
    if not math.isfinite(fval):
        raise _GateEvalRuntimeError(f"{context} received non-finite value {val!r}")
    return fval


def _strict_equals(left: Any, right: Any) -> bool:
    if isinstance(left, float) and not math.isfinite(left):
        raise _GateEvalRuntimeError(f"Equality comparison on non-finite float {left!r}")
    if isinstance(right, float) and not math.isfinite(right):
        raise _GateEvalRuntimeError(f"Equality comparison on non-finite float {right!r}")
    if isinstance(left, bool) != isinstance(right, bool):
        if isinstance(left, (bool, int, float)) and isinstance(right, (bool, int, float)):
            return False
    return bool(left == right)


def _strict_contains(left: Any, right: Any) -> bool:
    if not isinstance(right, (tuple, list, frozenset, set, str, Mapping)):
        raise _GateEvalRuntimeError(f"Membership test right operand must be a container, got {type(right).__name__}")
    if isinstance(right, str):
        if not isinstance(left, str):
            raise _GateEvalRuntimeError(f"Substring membership requires str left operand, got {type(left).__name__}")
        return left in right
    if isinstance(right, Mapping):
        return any(_strict_equals(left, k) for k in right.keys())
    return any(_strict_equals(left, elem) for elem in right)


def _check_ordered_operands(left: Any, right: Any) -> None:
    if left is None or right is None:
        raise _GateEvalRuntimeError("Ordered comparison against None/null")
    if isinstance(left, bool) or isinstance(right, bool):
        raise _GateEvalRuntimeError("Ordered comparison on bool operand")
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        if not (math.isfinite(float(left)) and math.isfinite(float(right))):
            raise _GateEvalRuntimeError("Ordered comparison on non-finite float")
        return
    if isinstance(left, str) and isinstance(right, str):
        return
    raise _GateEvalRuntimeError(
        f"Incompatible types for ordered comparison: ({type(left).__name__}, {type(right).__name__})"
    )


def _safe_pow(base: Any, exp: Any) -> float:
    base_f = _require_finite_real(base, "Exponentiation base")
    exp_f = _require_finite_real(exp, "Exponentiation exponent")
    if abs(exp_f) > MAX_EXPONENT_ABS:
        raise GateSandboxSecurityError(f"Exponent magnitude {exp} exceeds sandbox limit {MAX_EXPONENT_ABS}")
    if base_f == 0.0 and exp_f < 0.0:
        raise _GateEvalRuntimeError("Zero raised to negative power")
    if base_f < 0.0 and not exp_f.is_integer():
        raise _GateEvalRuntimeError("Negative base raised to non-integer power")
    try:
        res = base_f ** exp_f
    except OverflowError as exc:
        raise _GateEvalRuntimeError(f"Overflow in exponentiation: {exc}") from exc
    if isinstance(res, complex) or not math.isfinite(float(res)):
        raise _GateEvalRuntimeError("Non-finite or complex result from exponentiation")
    return float(res)


def _safe_gcd(a: Any, b: Any) -> int:
    fa = _require_finite_real(a, "gcd()")
    fb = _require_finite_real(b, "gcd()")
    if not (fa.is_integer() and fb.is_integer()):
        raise _GateEvalRuntimeError(f"gcd() requires integer arguments, got ({a!r}, {b!r})")
    return math.gcd(int(round(fa)), int(round(fb)))


def _safe_abs(x: Any) -> float:
    return abs(_require_finite_real(x, "abs()"))


def _safe_sqrt(x: Any) -> float:
    fx = _require_finite_real(x, "sqrt()")
    if fx < 0.0:
        raise _GateEvalRuntimeError(f"sqrt() domain error for negative argument {fx}")
    return math.sqrt(fx)


def _safe_tan(x: Any) -> float:
    fx = _require_finite_real(x, "tan()")
    res = math.tan(fx)
    if not math.isfinite(res):
        raise _GateEvalRuntimeError(f"tan() non-finite result for {fx}")
    return res


def _safe_ceil(x: Any) -> int:
    return math.ceil(_require_finite_real(x, "ceil()"))


def _safe_floor(x: Any) -> int:
    return math.floor(_require_finite_real(x, "floor()"))


def _safe_h_air(T: Any) -> float:
    from turbojet_studio.solvers.cycle_thermo_cht import DRY_AIR_MIX, mix_h

    ft = _require_finite_real(T, "h_air()")
    return float(mix_h(DRY_AIR_MIX, ft))


def _safe_h_gas(T: Any, f: Any, fuel_type: str = "Jet-A") -> float:
    from turbojet_studio.solvers.cycle_thermo_cht import build_real_gas_mix, mix_h

    ft = _require_finite_real(T, "h_gas(T)")
    ff = _require_finite_real(f, "h_gas(far)")
    return float(mix_h(build_real_gas_mix(ff, fuel_type), ft))


def _eval_ast_node(
    node: ast.AST,
    env: Mapping[str, Any],
    functions: Mapping[str, Callable[..., Any]],
    aux: Mapping[str, Any],
) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, env, functions, aux)

    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise _GateEvalRuntimeError(f"Undefined symbol '{node.id}'")

    if isinstance(node, ast.Tuple):
        return tuple(_eval_ast_node(elt, env, functions, aux) for elt in node.elts)

    if isinstance(node, ast.List):
        return [_eval_ast_node(elt, env, functions, aux) for elt in node.elts]

    if isinstance(node, ast.UnaryOp):
        operand = _eval_ast_node(node.operand, env, functions, aux)
        if isinstance(node.op, ast.Not):
            return not operand
        val = _require_finite_real(operand, "Unary numeric op")
        return _ALLOWED_UNARYOPS[type(node.op)](val)

    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left, env, functions, aux)
        right = _eval_ast_node(node.right, env, functions, aux)
        if isinstance(node.op, ast.Pow):
            return _safe_pow(left, right)
        lf = _require_finite_real(left, "Binary arithmetic left")
        rf = _require_finite_real(right, "Binary arithmetic right")
        if isinstance(node.op, (ast.Div, ast.Mod)) and rf == 0.0:
            raise _GateEvalRuntimeError("Division or modulo by zero")
        res = _ALLOWED_BINOPS[type(node.op)](left, right)
        if isinstance(res, float) and not math.isfinite(res):
            raise _GateEvalRuntimeError("Non-finite binary arithmetic result")
        return res

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for val_node in node.values:
                result = _eval_ast_node(val_node, env, functions, aux)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for val_node in node.values:
                result = _eval_ast_node(val_node, env, functions, aux)
                if result:
                    return result
            return result
        raise GateSandboxSecurityError(f"Unsupported BoolOp: {type(node.op).__name__}")

    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, env, functions, aux)
        for op, comp_node in zip(node.ops, node.comparators):
            right = _eval_ast_node(comp_node, env, functions, aux)
            if isinstance(op, ast.Eq):
                ok = _strict_equals(left, right)
            elif isinstance(op, ast.NotEq):
                ok = not _strict_equals(left, right)
            elif isinstance(op, ast.Is):
                ok = left is right
            elif isinstance(op, ast.IsNot):
                ok = left is not right
            elif isinstance(op, ast.In):
                ok = _strict_contains(left, right)
            elif isinstance(op, ast.NotIn):
                ok = not _strict_contains(left, right)
            elif isinstance(op, ast.Lt):
                _check_ordered_operands(left, right)
                ok = left < right
            elif isinstance(op, ast.LtE):
                _check_ordered_operands(left, right)
                ok = left <= right
            elif isinstance(op, ast.Gt):
                _check_ordered_operands(left, right)
                ok = left > right
            elif isinstance(op, ast.GtE):
                _check_ordered_operands(left, right)
                ok = left >= right
            else:
                raise GateSandboxSecurityError(f"Unsupported Compare op: {type(op).__name__}")
            if not ok:
                return False
            left = right
        return True

    if isinstance(node, ast.IfExp):
        cond = _eval_ast_node(node.test, env, functions, aux)
        return (
            _eval_ast_node(node.body, env, functions, aux)
            if cond
            else _eval_ast_node(node.orelse, env, functions, aux)
        )

    if isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise GateSandboxSecurityError(f"Forbidden attribute '.{node.attr}'")
        obj = _eval_ast_node(node.value, env, functions, aux)
        if isinstance(obj, Mapping):
            if node.attr not in obj:
                raise _GateEvalRuntimeError(f"Missing attribute '{node.attr}' on mapping")
            return obj[node.attr]
        if isinstance(obj, SimpleNamespace) or is_dataclass(obj):
            if not hasattr(obj, node.attr):
                raise _GateEvalRuntimeError(f"Missing attribute '{node.attr}'")
            return getattr(obj, node.attr)
        raise GateSandboxSecurityError(
            f"Attribute access is restricted to data containers, not {type(obj).__name__}"
        )

    if isinstance(node, ast.Call):
        assert isinstance(node.func, ast.Name)
        fname = node.func.id
        if fname not in ALLOWED_FUNCTION_NAMES or fname not in functions:
            raise GateSandboxSecurityError(f"Function '{fname}' is not allowlisted")

        # Special context-aware aggregations preserving exact AST variable identity:
        #   - `min(SM_0D_pct)` checks envelope minimum if available alongside scalar design value
        #   - `max_corner(Tt3_K)` checks corner-case maximum if available alongside scalar design value
        if fname == "min" and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
            var_name = node.args[0].id
            scalar_val = _eval_ast_node(node.args[0], env, functions, aux)
            env_mins = aux.get("envelope_min")
            if isinstance(env_mins, Mapping) and var_name in env_mins and env_mins[var_name] is not None:
                return min(
                    _require_finite_real(scalar_val, f"min({var_name})"),
                    _require_finite_real(env_mins[var_name], f"envelope_min[{var_name}]"),
                )
            if isinstance(scalar_val, (int, float)) and not isinstance(scalar_val, bool):
                return _require_finite_real(scalar_val, f"min({var_name})")
            return _safe_min(scalar_val)

        if fname == "max_corner" and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
            var_name = node.args[0].id
            scalar_val = _require_finite_real(_eval_ast_node(node.args[0], env, functions, aux), f"max_corner({var_name})")
            corner_max = aux.get("corner_max")
            if isinstance(corner_max, Mapping) and var_name in corner_max and corner_max[var_name] is not None:
                return max(scalar_val, _require_finite_real(corner_max[var_name], f"corner_max[{var_name}]"))
            return scalar_val

        args = [_eval_ast_node(arg, env, functions, aux) for arg in node.args]
        return functions[fname](*args)

    if isinstance(node, ast.GeneratorExp):
        return _eval_generator_exp(node, env, functions, aux)

    raise GateSandboxSecurityError(f"Unsupported AST node: {type(node).__name__}")


def _eval_generator_exp(
    node: ast.GeneratorExp,
    env: Mapping[str, Any],
    functions: Mapping[str, Callable[..., Any]],
    aux: Mapping[str, Any],
) -> Iterable[Any]:
    """Bounded, safe generator expression evaluation supporting single or nested loops."""
    if not node.generators:
        return ()

    total_steps = 0

    def _recurse(gen_idx: int, current_env: Dict[str, Any]) -> List[Any]:
        nonlocal total_steps
        if gen_idx >= len(node.generators):
            return [_eval_ast_node(node.elt, current_env, functions, aux)]
        comp = node.generators[gen_idx]
        assert isinstance(comp.target, ast.Name)
        iterable = _eval_ast_node(comp.iter, current_env, functions, aux)
        if not isinstance(iterable, (list, tuple)):
            raise _GateEvalRuntimeError(
                f"Generator iterable must be list/tuple, got {type(iterable).__name__}"
            )
        if len(iterable) > MAX_COMPREHENSION_ITEMS:
            raise GateSandboxSecurityError(
                f"Comprehension iterable exceeds limit ({MAX_COMPREHENSION_ITEMS})"
            )
        out: List[Any] = []
        for item in iterable:
            total_steps += 1
            if total_steps > MAX_COMPREHENSION_ITEMS:
                raise GateSandboxSecurityError(
                    f"Total comprehension iterations exceed limit ({MAX_COMPREHENSION_ITEMS})"
                )
            local_env = dict(current_env)
            local_env[comp.target.id] = item
            # Support GATE-01-10 expression `rni_penalty_applied == true for pt in envelope if pt.rni_inlet < ...`
            if isinstance(item, Mapping):
                for k, v in item.items():
                    if isinstance(k, str) and not k.startswith("_") and k not in local_env:
                        local_env[k] = v
            if all(_eval_ast_node(cond, local_env, functions, aux) for cond in comp.ifs):
                out.extend(_recurse(gen_idx + 1, local_env))
        return out

    return _recurse(0, dict(env))


def _safe_min(*args: Any) -> Any:
    if not args:
        raise _GateEvalRuntimeError("min() requires at least 1 argument")
    if len(args) == 1:
        a = args[0]
        if isinstance(a, (int, float)) and not isinstance(a, bool):
            return _require_finite_real(a, "min()")
        items = list(a)
        if not items:
            raise _GateEvalRuntimeError("min() received empty iterable")
        return min(_require_finite_real(x, "min()") for x in items)
    return min(_require_finite_real(a, "min()") for a in args)


def _safe_max(*args: Any) -> Any:
    if not args:
        raise _GateEvalRuntimeError("max() requires at least 1 argument")
    if len(args) == 1:
        a = args[0]
        if isinstance(a, (int, float)) and not isinstance(a, bool):
            return _require_finite_real(a, "max()")
        items = list(a)
        if not items:
            raise _GateEvalRuntimeError("max() received empty iterable")
        return max(_require_finite_real(x, "max()") for x in items)
    return max(_require_finite_real(a, "max()") for a in args)


def cycle_input_signature(state: DesignState) -> Tuple[Any, ...]:
    """Deterministic fingerprint of all 0D cycle, off-design, CHT & map inputs used to invalidate stale caches."""
    float_keys = (
        "alt_m",
        "M0",
        "delta_T_isa_K",
        "T0_K",
        "P0_Pa",
        "pi_inlet",
        "mdot_air_kg_s",
        "PR_c",
        "eta_c_is",
        "eta_b",
        "combustor_dp_frac",
        "combustor_heat_loss_frac",
        "fuel_lhv_J_kg",
        "Tt4_K",
        "eta_t_is",
        "eta_m",
        "P_elec_W",
        "secondary_air_bleed_frac",
        "nozzle_velocity_coeff_Cv",
        "nozzle_eff",
        "nozzle_discharge_coeff",
        "tailpipe_pt_recovery",
        "rni_threshold",
        "backsweep_deg",
        "tip_clearance_ratio_pct",
        "D2_imp_m",
        "stator_thermal_break_m",
    )
    from ..solvers.maps._grid import digest
    aux = state.auxiliary_context
    return tuple(round(float(state[k]), 9) for k in float_keys) + (
        digest({k: aux.get(k) for k in ("map_sha256", "component_maps", "mission_envelope", "mission_spec")}),
        str(state["fuel_type"]),
        str(state["comp_diffuser_type"]),
        bool(state["cht_coupling_enabled"]),
    )


def _cycle_kwargs_from_state(state: DesignState, *, compressor_eff: Optional[float] = None) -> Dict[str, Any]:
    """Build verified EQ-01-01..EQ-01-20 cycle keyword dict directly from DesignState."""
    return {
        "alt_m": float(state["alt_m"]),
        "M0": float(state["M0"]),
        "delta_T_isa_K": float(state["delta_T_isa_K"]),
        "pi_inlet": float(state["pi_inlet"]),
        "mdot_air_kg_s": float(state["mdot_air_kg_s"]),
        "PR_c": float(state["PR_c"]),
        "eta_c_is": float(state["eta_c_is"] if compressor_eff is None else compressor_eff),
        "eta_b": float(state["eta_b"]),
        "combustor_dp_frac": float(state["combustor_dp_frac"]),
        "combustor_heat_loss_frac": float(state["combustor_heat_loss_frac"]),
        "fuel_lhv_J_kg": float(state["fuel_lhv_J_kg"]),
        "fuel_type": str(state["fuel_type"]),
        "Tt4_K": float(state["Tt4_K"]),
        "eta_t_is": float(state["eta_t_is"]),
        "eta_m": float(state["eta_m"]),
        "P_elec_W": float(state["P_elec_W"]),
        "secondary_air_bleed_frac": float(state["secondary_air_bleed_frac"]),
        "bearing_lube_fuel_frac": float(state["bearing_lube_fuel_frac"]),
        "nozzle_eff": float(state["nozzle_eff"]),
        "nozzle_discharge_coeff": float(state["nozzle_discharge_coeff"]),
        "tailpipe_pt_recovery": float(state["tailpipe_pt_recovery"]),
        "cht_coupling_enabled": bool(state["cht_coupling_enabled"]),
        "D2_imp_m": float(state["D2_imp_m"]),
        "stator_thermal_break_m": float(state["stator_thermal_break_m"]),
    }


def _live_f_net_on_design(state: DesignState, eta_c_val: float) -> float:
    from turbojet_studio.solvers.cycle_thermo_cht import solve_exact_cycle_point

    kw = _cycle_kwargs_from_state(state, compressor_eff=_require_finite_real(eta_c_val, "F_net_on_design"))
    try:
        res = solve_exact_cycle_point(**kw)
    except (ValueError, RuntimeError, ZeroDivisionError, OverflowError) as exc:
        raise _GateEvalRuntimeError(f"F_net_on_design failed at eta_c={eta_c_val}: {exc}") from exc
    return float(res["F_net_N"])


def _live_f_net_cp2_matched(state: DesignState, aux: Mapping[str, Any], eta_c_val: float) -> float:
    eta_f = _require_finite_real(eta_c_val, "F_net_CP2_matched")
    cached = aux.get("cp2_degraded_thrust_by_eta")
    cached_sig = aux.get("cycle_input_signature")
    live_sig = cycle_input_signature(state)
    if (
        isinstance(cached, Mapping)
        and isinstance(cached_sig, (tuple, list))
        and tuple(cached_sig) == live_sig
    ):
        for k, v in cached.items():
            if abs(float(k) - eta_f) < 1e-6:
                return float(v)

    # Fallback: live verified EQ-01-14/15 real-gas off-design CP2 matched evaluation (general 20..2000 N)
    from turbojet_studio.solvers.cycle_thermo_cht import (
        GeneralCompressorMap,
        P_STD,
        T_STD,
        solve_exact_cycle_point,
        solve_off_design_point_general,
    )

    try:
        base_res = solve_exact_cycle_point(**_cycle_kwargs_from_state(state))
        dp_ref: Dict[str, Any] = {
            "inputs": {
                "combustor_eff": float(state["eta_b"]),
                "combustor_dp_frac": float(state["combustor_dp_frac"]),
                "combustor_heat_loss_frac": float(state["combustor_heat_loss_frac"]),
                "fuel_lhv_J_kg": float(state["fuel_lhv_J_kg"]),
                "fuel_type": str(state["fuel_type"]),
                "turbine_inlet_T_K": float(state["Tt4_K"]),
                "turbine_eff": float(state["eta_t_is"]),
                "mechanical_eff": float(state["eta_m"]),
                "shaft_power_offtake_W": float(state["P_elec_W"]),
                "secondary_air_bleed_frac": float(state["secondary_air_bleed_frac"]),
                "bleed_returned_to_nozzle": False,
                "nozzle_eff": float(state["nozzle_eff"]),
                "nozzle_thrust_coeff": 1.0,
                "tailpipe_pt_recovery": float(state["tailpipe_pt_recovery"]),
                "cht_coupling_enabled": bool(state["cht_coupling_enabled"]),
                "D2_imp_m": float(state["D2_imp_m"]),
                "stator_thermal_break_m": float(state["stator_thermal_break_m"]),
            },
            "turbine_pr": float(base_res["PR_t"]),
            "ngv_flow_capacity_SI": float(base_res["ngv_flow_capacity_SI"]),
            "nozzle_area_eff_m2": float(base_res["nozzle_area_eff_m2"]),
        }
        theta_2 = float(base_res["Tt2_K"]) / T_STD
        delta_2 = float(base_res["Pt2_Pa"]) / P_STD
        dp_ref["theta_2_des"] = theta_2
        mdot_c_des = float(state["mdot_air_kg_s"]) * math.sqrt(theta_2) / max(1e-9, delta_2)
        from ..solvers.maps import AnalyticalCompressorMap, AnalyticalTurbineMap, MapRepository
        maps = MapRepository.from_dict(aux.get("component_maps", {}))
        blank = aux.get("design_mode") == "blank_sheet"
        tmap = maps.turbine
        if blank and tmap is None:
            tmap = AnalyticalTurbineMap(dp_ref["turbine_pr"], float(state["eta_t_is"]))
        cmap = maps.compressor or (AnalyticalCompressorMap if blank else GeneralCompressorMap)(
            mdot_c_des=mdot_c_des,
            pr_des=float(state["PR_c"]),
            eta_c_des=float(state["eta_c_is"]),
            rni_threshold=float(state["rni_threshold"]),
            diffuser_type=str(state["comp_diffuser_type"]),
            backsweep_deg=float(state["backsweep_deg"]),
            tip_clearance_ratio_pct=float(state["tip_clearance_ratio_pct"]),
        )
        pt = solve_off_design_point_general(
            altitude_m=float(state["alt_m"]),
            mach=float(state["M0"]),
            delta_T_isa_K=float(state["delta_T_isa_K"]),
            N_mech_target_frac=1.0,
            Tt4_max_K=float(state["Tt4_K"]),
            inlet_rec=float(state["pi_inlet"]),
            cmap=cmap, tmap=tmap,
            dp_ref=dp_ref,
            eta_c_override=eta_f,
        )
    except (ValueError, RuntimeError, ZeroDivisionError, OverflowError) as exc:
        raise _GateEvalRuntimeError(f"F_net_CP2_matched failed at eta_c={eta_f}: {exc}") from exc
    if not pt.get("converged", False):
        raise _GateEvalRuntimeError(f"CP2 degraded off-design point failed to converge at eta_c={eta_f}")
    return float(pt["net_thrust_N"])


@dataclass(frozen=True, slots=True)
class GateEvaluationResult:
    gate_id: str
    subsystem_id: str
    name: str
    severity: str       # "HARD_BLOCK" | "WARNING"
    expression: str
    passed: bool
    status: str         # "PASS" | "FAIL" | "WARNING" | "ERROR"
    error_detail: Optional[str]
    referenced_vars: Tuple[str, ...]
    var_snapshot: Mapping[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "subsystem_id": self.subsystem_id,
            "name": self.name,
            "severity": self.severity,
            "expression": self.expression,
            "passed": self.passed,
            "status": self.status,
            "error_detail": self.error_detail,
            "referenced_vars": list(self.referenced_vars),
            "var_snapshot": dict(self.var_snapshot),
        }


@dataclass(frozen=True, slots=True)
class GateReport:
    state_sha256: str
    results: Tuple[GateEvaluationResult, ...]
    total_gates: int
    hard_block_total: int
    hard_block_passed: int
    hard_block_failed: int
    warning_total: int
    warning_passed: int
    warning_triggered: int
    error_count: int
    hard_gates_all_passed: bool
    overall_verdict: str  # "ACCEPT" | "PENDING_3D_SOLVE" | "REJECT"
    report_sha256: str

    def by_id(self, gate_id: str) -> GateEvaluationResult:
        for r in self.results:
            if r.gate_id == gate_id:
                return r
        raise KeyError(f"Gate ID not found in report: {gate_id}")

    def failed_hard_blocks(self) -> Tuple[GateEvaluationResult, ...]:
        return tuple(r for r in self.results if r.severity == "HARD_BLOCK" and not r.passed)

    def triggered_warnings(self) -> Tuple[GateEvaluationResult, ...]:
        return tuple(r for r in self.results if r.severity == "WARNING" and not r.passed)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state_sha256": self.state_sha256,
            "total_gates": self.total_gates,
            "hard_block_total": self.hard_block_total,
            "hard_block_passed": self.hard_block_passed,
            "hard_block_failed": self.hard_block_failed,
            "warning_total": self.warning_total,
            "warning_passed": self.warning_passed,
            "warning_triggered": self.warning_triggered,
            "error_count": self.error_count,
            "hard_gates_all_passed": self.hard_gates_all_passed,
            "overall_verdict": self.overall_verdict,
            "report_sha256": self.report_sha256,
            "failed_hard_block_ids": [r.gate_id for r in self.failed_hard_blocks()],
            "triggered_warning_ids": [r.gate_id for r in self.triggered_warnings()],
            "results": [r.to_dict() for r in self.results],
        }


class ASTGateEngine:
    """Pre-compiled, AST-sandboxed evaluator for all 102 HARD_BLOCK + 22 WARNING gates."""

    def __init__(self, graph: MasterGraph) -> None:
        self._graph = graph
        self._compiled: Dict[str, ast.Expression] = {}
        self._referenced_vars: Dict[str, Tuple[str, ...]] = {}
        self._meta_gate_ids: Set[str] = set()

        for gate in graph.gates:
            tree = compile_safe_expression(gate.expression)
            ref_vars = extract_expression_variables(gate.expression)
            self._compiled[gate.gate_id] = tree
            self._referenced_vars[gate.gate_id] = ref_vars
            if _META_GATE_VAR in ref_vars:
                self._meta_gate_ids.add(gate.gate_id)

    @property
    def gate_count(self) -> int:
        return len(self._graph.gates)

    @property
    def meta_gate_ids(self) -> FrozenSet[str]:
        return frozenset(self._meta_gate_ids)

    def _build_env_and_functions(
        self, state: DesignState, *, override_failed_count: Optional[int] = None
    ) -> Tuple[Dict[str, Any], Dict[str, Callable[..., Any]]]:
        aux = state.auxiliary_context
        env: Dict[str, Any] = dict(state.values)
        from turbojet_studio.solvers.cycle_thermo_cht import fuel_stoich_far

        fuel_name = str(state.get("fuel_type", "Jet-A") or "Jet-A")
        env.update(
            {
                "true": True,
                "false": False,
                "null": None,
                "True": True,
                "False": False,
                "None": None,
                "pi": math.pi,
                "FAR_stoich": float(fuel_stoich_far(fuel_name)),
                "N_mech_pct": float(aux.get("N_mech_pct", 100.0)),
                # Always compute derived state quantities live from DesignState so stale aux cannot override them
                "mdot_bleed": float(state["mdot_air_kg_s"]) * float(state["secondary_air_bleed_frac"]),
                "mdot_comb_air": float(state["mdot_air_kg_s"]) * (1.0 - float(state["secondary_air_bleed_frac"])),
                "nozzle_choked": bool(state["nozzle_choked_sls"]),
            }
        )
        # Expose off-design convergence & envelope ONLY when non-empty & valid (fail-closed against 0==0 / all([]))
        total_pts = aux.get("total_points")
        if (
            total_pts is not None
            and not isinstance(total_pts, bool)
            and int(total_pts) > 0
            and "converged_points" in aux
            and "max_residual_norm" in aux
        ):
            env["total_points"] = int(total_pts)
            env["converged_points"] = int(aux["converged_points"])
            env["max_residual_norm"] = float(aux["max_residual_norm"])

        env_pts = aux.get("envelope")
        if isinstance(env_pts, (list, tuple)) and len(env_pts) > 0:
            env["envelope"] = env_pts
        # A newly attached map or edited mission invalidates the entire old envelope.
        if aux.get("mission_envelope") or aux.get("component_maps"):
            expected = aux.get("mission_envelope", {}).get("verification_points", ())
            rows = aux.get("mission_points_results", {})
            if (tuple(aux.get("cycle_input_signature", ())) != cycle_input_signature(state)
                    or len(env_pts or ()) != total_pts
                    or any(p["point_id"] not in rows for p in expected)
                    or any(p.get("out_of_domain") or not p.get("converged") for p in env_pts or ())):
                env["converged_points"] = 0

        if override_failed_count is not None:
            env[_META_GATE_VAR] = override_failed_count

        functions: Dict[str, Callable[..., Any]] = {
            "abs": _safe_abs,
            "min": _safe_min,
            "max": _safe_max,
            "all": all,
            "any": any,
            "ceil": _safe_ceil,
            "floor": _safe_floor,
            "gcd": _safe_gcd,
            "tan": _safe_tan,
            "sqrt": _safe_sqrt,
            "h_air": _safe_h_air,
            "h_gas": lambda T, f: _safe_h_gas(T, f, fuel_name),
            "max_corner": lambda v: _require_finite_real(v, "max_corner()"),
            "F_net_on_design": lambda eta_c: _live_f_net_on_design(state, eta_c),
            "F_net_CP2_matched": lambda eta_c: _live_f_net_cp2_matched(state, aux, eta_c),
        }
        return env, functions

    def evaluate_expression(
        self,
        expression: str,
        env: Mapping[str, Any],
        *,
        aux: Optional[Mapping[str, Any]] = None,
        extra_functions: Optional[Mapping[str, Callable[..., Any]]] = None,
    ) -> Any:
        """Safely parse, validate, and evaluate an arbitrary expression in the AST sandbox."""
        from turbojet_studio.solvers.cycle_thermo_cht import fuel_stoich_far

        tree = compile_safe_expression(expression)
        fuel_name = str(env.get("fuel_type", "Jet-A") or "Jet-A")
        eval_env: Dict[str, Any] = {
            "true": True,
            "false": False,
            "null": None,
            "True": True,
            "False": False,
            "None": None,
            "pi": math.pi,
            "FAR_stoich": float(fuel_stoich_far(fuel_name)),
        }
        eval_env.update(env)
        funcs: Dict[str, Callable[..., Any]] = {
            "abs": _safe_abs,
            "min": _safe_min,
            "max": _safe_max,
            "all": all,
            "any": any,
            "ceil": _safe_ceil,
            "floor": _safe_floor,
            "gcd": _safe_gcd,
            "tan": _safe_tan,
            "sqrt": _safe_sqrt,
            "h_air": _safe_h_air,
            "h_gas": lambda T, f: _safe_h_gas(T, f, fuel_name),
            "max_corner": lambda v: _require_finite_real(v, "max_corner()"),
        }
        if extra_functions:
            for k, fn in extra_functions.items():
                if k not in ALLOWED_FUNCTION_NAMES:
                    raise GateSandboxSecurityError(f"Cannot register non-allowlisted function '{k}'")
                funcs[k] = fn
        return _eval_ast_node(tree, eval_env, funcs, aux or {})

    def _eval_single_gate(
        self,
        gate: GateSpec,
        env: Mapping[str, Any],
        functions: Mapping[str, Callable[..., Any]],
        aux: Mapping[str, Any],
    ) -> GateEvaluationResult:
        tree = self._compiled[gate.gate_id]
        ref_vars = self._referenced_vars[gate.gate_id]
        snapshot = {
            v: env[v]
            for v in ref_vars
            if v in env and isinstance(env[v], (int, float, str, bool, type(None)))
        }
        try:
            raw = _eval_ast_node(tree, env, functions, aux)
            if not isinstance(raw, bool):
                raise _GateEvalRuntimeError(f"Gate expression returned non-boolean {type(raw).__name__}")
            passed = raw

            if passed:
                status = "PASS"
            elif gate.severity == "WARNING":
                status = "WARNING"
            else:
                status = "FAIL"
            err_detail = None
        except (GateSandboxSecurityError, _GateEvalRuntimeError, TypeError, ValueError, ZeroDivisionError, KeyError) as exc:
            passed = False
            status = "ERROR"
            err_detail = f"{type(exc).__name__}: {exc}"

        return GateEvaluationResult(
            gate_id=gate.gate_id,
            subsystem_id=gate.subsystem_id,
            name=gate.name,
            severity=gate.severity,
            expression=gate.expression,
            passed=passed,
            status=status,
            error_detail=err_detail,
            referenced_vars=ref_vars,
            var_snapshot=MappingProxyType(snapshot),
        )

    def evaluate_single_gate(self, state: DesignState, gate_id: str) -> GateEvaluationResult:
        """Evaluate one specific gate against a DesignState."""
        gate = self._graph.gates_by_id[gate_id]
        env, functions = self._build_env_and_functions(state)
        return self._eval_single_gate(gate, env, functions, state.auxiliary_context)

    def evaluate_all(self, state: DesignState) -> GateReport:
        """Evaluate all 124 gates (102 HARD_BLOCK + 22 WARNING) with exact two-pass meta-gate closure."""
        env_pass1, functions = self._build_env_and_functions(state)
        aux = state.auxiliary_context

        results_by_id: Dict[str, GateEvaluationResult] = {}

        # Pass 1: Evaluate all non-meta gates (01..07 + non-meta 08)
        for gate in self._graph.gates:
            if gate.gate_id in self._meta_gate_ids:
                continue
            results_by_id[gate.gate_id] = self._eval_single_gate(gate, env_pass1, functions, aux)

        live_non_meta_hb_failed = sum(
            1
            for r in results_by_id.values()
            if r.severity == "HARD_BLOCK" and not r.passed
        )

        # Pass 2: Fixed-point closure across meta-gates (GATE-08-03, GATE-08-14)
        # Always uses exact live failure counts (never poisoned by stale DesignState counters),
        # and propagates failures between meta-gates (e.g. GATE-08-03 FAIL -> blocks GATE-08-14).
        meta_gates = [g for g in self._graph.gates if g.gate_id in self._meta_gate_ids]
        env_init, _ = self._build_env_and_functions(state, override_failed_count=live_non_meta_hb_failed)
        for gate in meta_gates:
            results_by_id[gate.gate_id] = self._eval_single_gate(gate, env_init, functions, aux)

        for _ in range(len(meta_gates) + 1):
            changed = False
            for gate in meta_gates:
                other_meta_failed = sum(
                    1
                    for og in meta_gates
                    if og.gate_id != gate.gate_id
                    and results_by_id[og.gate_id].severity == "HARD_BLOCK"
                    and not results_by_id[og.gate_id].passed
                )
                eff_failed = live_non_meta_hb_failed + other_meta_failed
                env_m, _ = self._build_env_and_functions(state, override_failed_count=eff_failed)
                new_res = self._eval_single_gate(gate, env_m, functions, aux)
                if new_res.passed != results_by_id[gate.gate_id].passed or new_res.status != results_by_id[gate.gate_id].status:
                    changed = True
                results_by_id[gate.gate_id] = new_res
            if not changed:
                break

        # Preserve canonical schema order (01..08)
        ordered_results = tuple(results_by_id[g.gate_id] for g in self._graph.gates)

        hb_total = sum(1 for r in ordered_results if r.severity == "HARD_BLOCK")
        hb_passed = sum(1 for r in ordered_results if r.severity == "HARD_BLOCK" and r.passed)
        hb_failed = hb_total - hb_passed

        w_total = sum(1 for r in ordered_results if r.severity == "WARNING")
        w_passed = sum(1 for r in ordered_results if r.severity == "WARNING" and r.passed)
        w_triggered = w_total - w_passed
        err_count = sum(1 for r in ordered_results if r.status == "ERROR")

        hard_all_passed = hb_failed == 0 and err_count == 0
        pending_3d = int(state["remote_3d_gates_pending_count"] or 0)
        queue_3d = int(state["remote_3d_job_queue_count"] or 0)
        passed_3d = int(state["remote_3d_gates_passed_count"] or 0)
        audit_ctx = aux.get("remote_3d_contract_audit")
        remote_3d_rejected = 0
        remote_3d_stale = False
        if isinstance(audit_ctx, Mapping):
            raw_rej = audit_ctx.get("rejected_count", 0)
            if isinstance(raw_rej, int) and not isinstance(raw_rej, bool):
                remote_3d_rejected = max(0, raw_rej)
            if str(audit_ctx.get("overall_contract_verdict", "")) == "REJECT":
                remote_3d_rejected = max(1, remote_3d_rejected)
            verified_phys = audit_ctx.get("verified_design_physics_sha256")
            if isinstance(verified_phys, str) and verified_phys:
                live_phys = compute_design_physics_sha256(state, self._graph)
                if not hmac.compare_digest(verified_phys, live_phys):
                    remote_3d_stale = True
            identity = audit_ctx.get("job_identity")
            if identity:
                from .parameter_provenance import compute_input_contract_sha256
                if identity.get("input_contract_sha256") != compute_input_contract_sha256(state):
                    remote_3d_stale = True
        gate_08_14 = results_by_id.get("GATE-08-14")
        design_freeze_accepted = (
            not remote_3d_stale
            and bool(state["design_freeze_hitl_signoff_requested"])
            and bool(state["design_freeze_engineer_signed"])
            and bool(state["remote_dispatch_hitl_approved"])
            and queue_3d >= 1
            and pending_3d == 0
            and passed_3d == queue_3d
            and state["remote_cfd_mass_balance_err_max_pct"] is not None
            and state["remote_cfd_yplus_max"] is not None
            and bool(state["remote_ross_completed"])
            and bool(state["calculix_3d_inherent_strain_verified"])
            and bool(state["hil_verification_completed"])
            and bool(state["qa_build_plate_zero_qualified"])
            and (gate_08_14 is not None and gate_08_14.passed)
        )
        if not hard_all_passed or remote_3d_rejected > 0 or (remote_3d_stale and bool(state["design_freeze_hitl_signoff_requested"])):
            verdict = "REJECT"
        elif design_freeze_accepted:
            verdict = "ACCEPT"
        else:
            verdict = "PENDING_3D_SOLVE"

        digest_payload = {
            "state_sha256": state.state_sha256,
            "overall_verdict": verdict,
            "statuses": [(r.gate_id, r.status) for r in ordered_results],
        }
        report_sha = hashlib.sha256(
            json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        return GateReport(
            state_sha256=state.state_sha256,
            results=ordered_results,
            total_gates=len(ordered_results),
            hard_block_total=hb_total,
            hard_block_passed=hb_passed,
            hard_block_failed=hb_failed,
            warning_total=w_total,
            warning_passed=w_passed,
            warning_triggered=w_triggered,
            error_count=err_count,
            hard_gates_all_passed=hard_all_passed,
            overall_verdict=verdict,
            report_sha256=report_sha,
        )
