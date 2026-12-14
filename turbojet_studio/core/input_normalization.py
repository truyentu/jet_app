"""Convert legacy spellings at the boundary of the Master Graph."""
from typing import Any, Dict, Mapping

from .design_state import DesignStateValidationError
from .master_graph_loader import MasterGraph

ENUM_ALIASES = {"fuel_injection_type": {"slinger_rotary": "rotary_slinger"}}


def normalize_parameter_updates(
    updates: Mapping[str, Any], *, graph: MasterGraph, validate_enums: bool = True
) -> Dict[str, Any]:
    result = dict(updates)
    for name, value in updates.items():
        spec = graph.parameters.get(name)
        if spec is None or spec.unit != "enum":
            continue
        if isinstance(value, str):
            value = ENUM_ALIASES.get(name, {}).get(value, value)
            result[name] = value
        if validate_enums and spec.allowed_values is not None and value not in spec.allowed_values:
            if value is None and spec.is_nullable:
                continue
            message = f"{name}={value!r} is not an allowed enum value (allowed={list(spec.allowed_values)})"
            raise DesignStateValidationError(message, violations=[message])
    return result
