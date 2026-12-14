"""Lazy GUI package probe, live RAM/RSS telemetry, and 3D viewport fallback selector.

Implements GATE-08-02 & Section 1.2 (Axis 1) of `docs/software_specs/08_software_arch_llm_mdo_spec.md`:
  - Uses `importlib.util.find_spec` so heavy libraries (`vtk`, `pyvista`, `pyvistaqt`) are NEVER
    eagerly imported when host RAM exceeds the 65% threshold (~200 MB RSS savings on Windows).
  - Automatic fallback cascade:
      `pyvista_vtk_embedded_qt` -> `qt3d_lightweight_fallback` -> `offscreen_multiview_png`
    whenever RAM > `ram_limit_pct` (default 65.0%), required packages are absent, or Qt runs
    under a headless/offscreen QPA platform.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import math
import os
import sys
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

import psutil

BACKEND_PYVISTA_VTK = "pyvista_vtk_embedded_qt"
BACKEND_QT3D_LIGHTWEIGHT = "qt3d_lightweight_fallback"
BACKEND_OFFSCREEN_PNG = "offscreen_multiview_png"

VALID_VIEWPORT_BACKENDS: Tuple[str, ...] = (
    BACKEND_PYVISTA_VTK,
    BACKEND_QT3D_LIGHTWEIGHT,
    BACKEND_OFFSCREEN_PNG,
)

DEFAULT_RAM_LIMIT_PCT = 65.0
SEVERE_RAM_LIMIT_PCT = 82.0


@dataclass(frozen=True, slots=True)
class PackageStatus:
    name: str
    available: bool
    version: Optional[str]


@dataclass(frozen=True, slots=True)
class MemorySnapshot:
    process_rss_mb: float
    process_ram_pct: float
    host_ram_pct: float
    host_total_gb: float
    host_available_gb: float


@dataclass(frozen=True, slots=True)
class GUIEnvironmentReport:
    pyside6: PackageStatus
    qt3d: PackageStatus
    pyvista: PackageStatus
    pyvistaqt: PackageStatus
    vtk: PackageStatus
    qpa_platform: str
    is_offscreen_platform: bool
    memory: MemorySnapshot

    def as_dict(self) -> Dict[str, object]:
        return {
            "PySide6": {"available": self.pyside6.available, "version": self.pyside6.version},
            "PySide6.Qt3D": {"available": self.qt3d.available, "version": self.qt3d.version},
            "pyvista": {"available": self.pyvista.available, "version": self.pyvista.version},
            "pyvistaqt": {"available": self.pyvistaqt.available, "version": self.pyvistaqt.version},
            "vtk": {"available": self.vtk.available, "version": self.vtk.version},
            "qpa_platform": self.qpa_platform,
            "is_offscreen_platform": self.is_offscreen_platform,
            "process_rss_mb": round(self.memory.process_rss_mb, 2),
            "process_ram_pct": round(self.memory.process_ram_pct, 2),
            "host_ram_pct": round(self.memory.host_ram_pct, 2),
            "host_total_gb": round(self.memory.host_total_gb, 2),
            "host_available_gb": round(self.memory.host_available_gb, 2),
        }

    @property
    def pyvista_stack_available(self) -> bool:
        return self.pyside6.available and self.pyvista.available and self.pyvistaqt.available and self.vtk.available

    @property
    def qt3d_available(self) -> bool:
        return self.pyside6.available and self.qt3d.available


@dataclass(frozen=True, slots=True)
class ViewportBackendDecision:
    selected_backend: str
    requested_backend: str
    fallback_triggered: bool
    reason: str
    host_ram_pct: float
    process_rss_mb: float
    process_ram_pct: float
    ram_limit_pct: float
    decimation_stride: int
    environment: GUIEnvironmentReport


def _probe_module(module_name: str, dist_name: Optional[str] = None) -> PackageStatus:
    """Non-importing availability & version check using `find_spec` + distribution metadata."""
    try:
        spec = importlib.util.find_spec(module_name)
    except (ModuleNotFoundError, ValueError):
        spec = None
    if spec is None:
        return PackageStatus(name=module_name, available=False, version=None)

    ver: Optional[str] = None
    for candidate in (dist_name or module_name, module_name.split(".")[0]):
        try:
            ver = importlib.metadata.version(candidate)
            break
        except importlib.metadata.PackageNotFoundError:
            continue
    return PackageStatus(name=module_name, available=True, version=ver)


def measure_memory() -> MemorySnapshot:
    """Measure live process RSS and host virtual memory via `psutil`."""
    vm = psutil.virtual_memory()
    rss_bytes = psutil.Process().memory_info().rss
    rss_mb = rss_bytes / (1024.0 * 1024.0)
    proc_pct = 100.0 * rss_bytes / max(1, vm.total)
    return MemorySnapshot(
        process_rss_mb=rss_mb,
        process_ram_pct=proc_pct,
        host_ram_pct=float(vm.percent),
        host_total_gb=vm.total / (1024.0 ** 3),
        host_available_gb=vm.available / (1024.0 ** 3),
    )


def _detect_live_qpa_platform() -> str:
    """Detect active Qt QPA platform from env or already-instantiated QGuiApplication (without importing Qt)."""
    env_plat = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
    if env_plat:
        return env_plat
    qtgui_mod = sys.modules.get("PySide6.QtGui")
    if qtgui_mod is not None:
        qgui_cls = getattr(qtgui_mod, "QGuiApplication", None)
        if qgui_cls is not None and qgui_cls.instance() is not None:
            try:
                live = str(qgui_cls.platformName() or "").strip().lower()
                if live:
                    return live
            except Exception:
                pass
    return ""


def probe_gui_environment(*, qpa_platform: Optional[str] = None) -> GUIEnvironmentReport:
    """Inspect installed GUI/3D packages without importing heavy VTK/PyVista DLLs."""
    plat = (qpa_platform if qpa_platform is not None else _detect_live_qpa_platform()).strip().lower()
    is_offscreen = plat in ("offscreen", "minimal", "minimalegl")
    pyside = _probe_module("PySide6", "PySide6")
    if pyside.available:
        qt3d_core = _probe_module("PySide6.Qt3DCore", "PySide6_Addons")
        qt3d_render = _probe_module("PySide6.Qt3DRender", "PySide6_Addons")
        qt3d_extras = _probe_module("PySide6.Qt3DExtras", "PySide6_Addons")
        qt3d_ok = qt3d_core.available and qt3d_render.available and qt3d_extras.available
        qt3d = PackageStatus(
            name="PySide6.Qt3DExtras",
            available=qt3d_ok,
            version=qt3d_extras.version if qt3d_ok else None,
        )
    else:
        qt3d = PackageStatus(name="PySide6.Qt3DExtras", available=False, version=None)
    return GUIEnvironmentReport(
        pyside6=pyside,
        qt3d=qt3d,
        pyvista=_probe_module("pyvista", "pyvista"),
        pyvistaqt=_probe_module("pyvistaqt", "pyvistaqt"),
        vtk=_probe_module("vtk", "vtk"),
        qpa_platform=plat or "windows",
        is_offscreen_platform=is_offscreen,
        memory=measure_memory(),
    )


def select_viewport_backend(
    requested_backend: str = "auto",
    *,
    ram_limit_pct: float = DEFAULT_RAM_LIMIT_PCT,
    ram_usage_pct_override: Optional[float] = None,
    env_report: Optional[GUIEnvironmentReport] = None,
    prefer_qt3d_on_ram_fallback: bool = True,
    allow_pyvista_when_offscreen: bool = False,
) -> ViewportBackendDecision:
    """Deterministically choose the active 3D viewport backend with automatic RAM > 65% fallback.

    Policy (spec `08_software_arch_llm_mdo` Section 1.2 & GATE-08-02):
      - `requested_backend == "auto"`:
          1. If `effective_ram_pct > ram_limit_pct` (65%):
             - Skip `pyvista_vtk_embedded_qt` (saves ~200 MB VTK RSS + GPU memory).
             - Use `offscreen_multiview_png` when running offscreen/headless, when RAM > 82%,
               or when Qt3D is unavailable.
             - Otherwise use `qt3d_lightweight_fallback` (~13 MB overhead).
          2. Else if `is_offscreen_platform` and not `allow_pyvista_when_offscreen`:
             - Prefer `offscreen_multiview_png` for deterministic zero-GL headless rendering.
          3. Else if `pyvista` + `pyvistaqt` + `vtk` are installed:
             - Select `pyvista_vtk_embedded_qt`.
          4. Else cascade `qt3d_lightweight_fallback` -> `offscreen_multiview_png`.
      - Explicit request (`pyvista_vtk_embedded_qt` / `qt3d_lightweight_fallback` / `offscreen_multiview_png`):
          - Honors the explicit backend if its package stack is installed (still reporting RAM warning
            and decimation stride if RAM > `ram_limit_pct`), or cascades cleanly if missing.
    """
    env = env_report or probe_gui_environment()
    raw_limit = float(ram_limit_pct)
    eff_limit = raw_limit if (math.isfinite(raw_limit) and 0.0 < raw_limit <= 100.0) else DEFAULT_RAM_LIMIT_PCT
    if ram_usage_pct_override is not None:
        raw_ram = float(ram_usage_pct_override)
        eff_ram = raw_ram if math.isfinite(raw_ram) else env.memory.host_ram_pct
    else:
        eff_ram = env.memory.host_ram_pct
    ram_over_limit = eff_ram > eff_limit
    severe_ram = eff_ram > SEVERE_RAM_LIMIT_PCT

    # Lazy mesh decimation stride when RAM pressure is high
    if severe_ram:
        stride = 4
    elif ram_over_limit:
        stride = 2
    else:
        stride = 1

    req = (requested_backend or "auto").strip()
    if req != "auto" and req not in VALID_VIEWPORT_BACKENDS:
        req = "auto"

    def _make(selected: str, fallback: bool, reason: str) -> ViewportBackendDecision:
        return ViewportBackendDecision(
            selected_backend=selected,
            requested_backend=req,
            fallback_triggered=fallback,
            reason=reason,
            host_ram_pct=eff_ram,
            process_rss_mb=env.memory.process_rss_mb,
            process_ram_pct=env.memory.process_ram_pct,
            ram_limit_pct=eff_limit,
            decimation_stride=stride,
            environment=env,
        )

    if req == BACKEND_OFFSCREEN_PNG:
        return _make(
            BACKEND_OFFSCREEN_PNG,
            fallback=False,
            reason="Explicitly selected lightweight software multi-view PNG renderer",
        )

    if req == BACKEND_QT3D_LIGHTWEIGHT:
        if env.qt3d_available:
            return _make(
                BACKEND_QT3D_LIGHTWEIGHT,
                fallback=False,
                reason="Explicitly selected Qt3D lightweight 3D backend",
            )
        return _make(
            BACKEND_OFFSCREEN_PNG,
            fallback=True,
            reason="PySide6.Qt3D unavailable; fell back to offscreen_multiview_png",
        )

    if req == BACKEND_PYVISTA_VTK:
        if env.pyvista_stack_available:
            note = (
                f"Explicitly forced PyVista/VTK (RAM={eff_ram:.1f}% > {eff_limit:.0f}%, decimation={stride}x)"
                if ram_over_limit
                else f"PyVista/VTK embedded QtInteractor active (RAM={eff_ram:.1f}% <= {eff_limit:.0f}%)"
            )
            return _make(BACKEND_PYVISTA_VTK, fallback=False, reason=note)
        if env.qt3d_available and not env.is_offscreen_platform:
            return _make(
                BACKEND_QT3D_LIGHTWEIGHT,
                fallback=True,
                reason="PyVista/VTK stack missing; fell back to qt3d_lightweight_fallback",
            )
        return _make(
            BACKEND_OFFSCREEN_PNG,
            fallback=True,
            reason="PyVista/VTK stack missing; fell back to offscreen_multiview_png",
        )

    # Automatic policy (`requested_backend == "auto"`)
    if ram_over_limit:
        if severe_ram or env.is_offscreen_platform or not (prefer_qt3d_on_ram_fallback and env.qt3d_available):
            return _make(
                BACKEND_OFFSCREEN_PNG,
                fallback=True,
                reason=(
                    f"Auto RAM guard triggered ({eff_ram:.1f}% > {eff_limit:.0f}%): "
                    f"degraded to offscreen_multiview_png (decimation={stride}x, zero VTK DLL overhead)"
                ),
            )
        return _make(
            BACKEND_QT3D_LIGHTWEIGHT,
            fallback=True,
            reason=(
                f"Auto RAM guard triggered ({eff_ram:.1f}% > {eff_limit:.0f}%): "
                f"degraded to qt3d_lightweight_fallback (decimation={stride}x, avoids ~200 MB VTK RSS)"
            ),
        )

    if env.is_offscreen_platform and not allow_pyvista_when_offscreen:
        return _make(
            BACKEND_OFFSCREEN_PNG,
            fallback=True,
            reason=(
                f"Headless Qt platform ({env.qpa_platform}) detected: "
                "using deterministic zero-GL offscreen_multiview_png"
            ),
        )

    if env.pyvista_stack_available:
        return _make(
            BACKEND_PYVISTA_VTK,
            fallback=False,
            reason=f"Host RAM nominal ({eff_ram:.1f}% <= {eff_limit:.0f}%) and PyVista/VTK ready",
        )

    if env.qt3d_available:
        return _make(
            BACKEND_QT3D_LIGHTWEIGHT,
            fallback=True,
            reason="PyVista/VTK packages unavailable; auto-selected qt3d_lightweight_fallback",
        )

    return _make(
        BACKEND_OFFSCREEN_PNG,
        fallback=True,
        reason="PyVista/VTK and Qt3D unavailable; auto-selected offscreen_multiview_png",
    )


def format_environment_summary(report: Optional[GUIEnvironmentReport] = None) -> str:
    """Human-readable single-line environment summary for diagnostics and status bars."""
    env = report or probe_gui_environment()
    parts = [
        f"PySide6={env.pyside6.version or 'MISSING'}",
        f"Qt3D={'OK' if env.qt3d.available else 'MISSING'}",
        f"pyvista={env.pyvista.version or 'MISSING'}",
        f"pyvistaqt={env.pyvistaqt.version or 'MISSING'}",
        f"vtk={env.vtk.version or 'MISSING'}",
        f"HostRAM={env.memory.host_ram_pct:.1f}%",
        f"RSS={env.memory.process_rss_mb:.1f}MB",
    ]
    return " | ".join(parts)
