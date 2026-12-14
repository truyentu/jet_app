from collections import OrderedDict
from dataclasses import replace
from threading import RLock
from typing import Protocol
from ..core.design_draft import DesignMode
from ..solvers.throughflow import solve_engine_throughflow
from .geometry_builder import GeometryBuilder, geometry_digest, physics_digest
from .geometry_model import GeometryFidelity
from .geometry_validation import validate


def is_blank(state):
    return state.auxiliary_context.get("design_mode") == DesignMode.BLANK_SHEET


class GeometryProvider(Protocol):
    def viewport_parts(self, state): ...
    def explainer_parts(self, state): ...


class LegacySTLProvider:
    def __init__(self, repo_root=None):
        self.repo_root = repo_root

    def viewport_parts(self, state=None):
        from ..ui.viewport_3d import load_engine_stl_parts
        return load_engine_stl_parts(self.repo_root)

    def explainer_parts(self, state=None):
        from ..reports.explainer_3d_webgl import EXPLAINER_STL_SPECS, _load_binary_stl_numpy, default_repo_root
        root = (self.repo_root or default_repo_root()) / "cad" / "mesh"
        return {x["id"]: _load_binary_stl_numpy(path) for x in EXPLAINER_STL_SPECS
                if (path := root / (x["id"]+".stl")).is_file()}


class ParametricGeometryProvider:
    def __init__(self, maxsize=4):
        if maxsize < 1:
            raise ValueError("maxsize must be positive")
        self.maxsize = maxsize
        self._cache = OrderedDict()
        self._lock = RLock()
        self._last = None

    def get(self, state, *, graph=None, throughflow=None, fidelity=GeometryFidelity.PREVIEW):
        fidelity = GeometryFidelity(fidelity)
        with self._lock:
            if (throughflow is None and self._last and self._last[0] is state
                    and self._last[1].fidelity == fidelity
                    and (graph is None or self._last[2] is graph)):
                return self._last[1]
            flow = throughflow or solve_engine_throughflow(state, graph)
            key = (geometry_digest(state, flow, fidelity), fidelity)
            if key in self._cache:
                self._cache.move_to_end(key)
                item = self._cache[key]
                report = validate(state, item.station_layout, item.parts, flow)
                if report.is_preview_only and fidelity != GeometryFidelity.PREVIEW:
                    raise ValueError(f"PREVIEW only: {report.blocking_reasons}")
                item = replace(item, physics_sha256=physics_digest(state, graph), validation=report)
            else:
                item = GeometryBuilder.build(state, graph=graph, throughflow=flow, fidelity=fidelity)
                self._cache[key] = item
                if len(self._cache) > self.maxsize:
                    self._cache.popitem(last=False)
            if throughflow is None:
                self._last = (state, item, graph)
            return item

    def viewport_parts(self, state):
        return self.get(state).viewport_parts()

    def explainer_parts(self, state):
        return {k:p.triangles_mm for k,p in self.get(state).explainer_parts().items()}


parametric_provider = ParametricGeometryProvider()


def provider_for(state, repo_root=None):
    return parametric_provider if is_blank(state) else LegacySTLProvider(repo_root)
