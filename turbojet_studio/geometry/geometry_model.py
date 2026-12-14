"""Immutable metric mesh interchange. No GUI, CAD or solver imports."""
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Mapping
import struct

import numpy as np

from ..core.audit_ledger import _assert_not_in_protected_tree
from ..core.design_draft import DesignMode


class GeometryFidelity(str, Enum):
    PREVIEW = "preview"
    ANALYSIS = "analysis"
    MANUFACTURING = "manufacturing"


@dataclass(frozen=True, slots=True)
class GeometryPart:
    part_id: str
    display_name: str
    color_hex: str
    is_static_monolith: bool
    detail_overlay: bool
    triangles_mm: np.ndarray
    normals: np.ndarray
    overhang_lt45_pct: float
    volume_mm3: float
    area_mm2: float
    bounds_mm: tuple[tuple[float, ...], tuple[float, ...]]
    named_surfaces: Mapping[str, tuple[int, int]]  # half-open triangle ranges
    watertight_2manifold: bool
    boundary_edges: int
    degenerate_triangles: int
    nonmanifold_edges: int
    local_intersections: tuple[str, ...]

    @property
    def triangle_count(self):
        return len(self.triangles_mm)


@dataclass(frozen=True, slots=True)
class StationLayout:
    z_mm: Mapping[str, float]
    r_mm: Mapping[str, float]

    @property
    def total_length_mm(self):
        return self.z_mm["nozzle_end"] - self.z_mm["nose"]

    @property
    def sae(self):
        return dict(zip("023459", (self.z_mm[k] for k in (
            "ambient", "imp_start", "diff_end", "comb_end", "turb_end", "nozzle_end"))))


@dataclass(frozen=True, slots=True)
class GeometryValidationReport:
    watertight_2manifold: bool
    interference_warnings: tuple[str, ...]
    local_intersections: tuple[str, ...]
    blocking_reasons: tuple[str, ...]

    @property
    def is_preview_only(self):
        return bool(self.blocking_reasons)


@dataclass(frozen=True, slots=True)
class GeometryAssembly:
    physics_sha256: str
    geometry_sha256: str
    fidelity: GeometryFidelity
    design_mode: DesignMode
    station_layout: StationLayout
    parts: Mapping[str, GeometryPart]
    validation: GeometryValidationReport
    geometry_source: str = "parametric"

    @property
    def is_preview_only(self):
        return self.validation.is_preview_only

    def viewport_parts(self):
        # The native viewer has no separate controls for the two vane rows.
        # Include them in their parents here, but never double pack them in WebGL.
        from .geometry_validation import combine_parts
        result = {k: p for k, p in self.parts.items() if not p.detail_overlay}
        for main, detail in (("static_monolith_1_front_diffuser", "crossover_diffuser_vanes"),
                             ("static_monolith_2_combustor_ngv", "turbine_ngv")):
            result[main] = combine_parts(result[main], self.parts[detail])
        return result

    def explainer_parts(self):
        return dict(self.parts)

    def export_binary_stls(self, out_dir):
        out = Path(out_dir).resolve()
        _assert_not_in_protected_tree(out, None)
        if self.is_preview_only and self.fidelity != GeometryFidelity.PREVIEW:
            raise ValueError("Only PREVIEW export is allowed")
        dtype = np.dtype([("normal", "<f4", 3), ("verts", "<f4", (3, 3)), ("attr", "<u2")])
        paths = {key: out / (key + ".stl") for key in self.parts}
        for path in paths.values():
            _assert_not_in_protected_tree(path, None)
        out.mkdir(parents=True, exist_ok=True)
        header = (self.fidelity.value + " mm " + self.geometry_sha256).encode().ljust(80)
        for key, path in paths.items():
            part = self.parts[key]
            records = np.zeros(part.triangle_count, dtype=dtype)
            records["normal"], records["verts"] = part.normals, part.triangles_mm
            with path.open("wb") as stream:
                stream.write(struct.pack("<80sI", header, len(records)))
                stream.write(records.tobytes())
        return paths
