# Interactive 3D Single-Shaft Turbojet Explainer (Option 3 — Hybrid) — Design & Implementation Plan

> **Status:** Approved by user (`2026-12-10`)
> **Scope:** Standalone Option 3 (Hybrid) — Self-contained Offline WebGL2 Interactive 3D Explainer (`~400–500 KB` single `.html`) + Native `Viewport3DWidget` Exploded View & WebGL Launcher + Optional Engineering Dossier Bundling + Automated Unit Tests & Live Chrome Verification.
> **Read-Only Invariants:** ZERO edits to `cad/mesh/`, `JE-180` legacy directories (`cycle/`, `aero1d/`, `mech/`, `fea/`, `mfg/`, `dfam/`, `cad/`, `cfd/`, `control/`, `configs/`, `scripts/`), `papers/`, or `docs/software_specs/`.

---

## 1. Engineering Goals & Constraints

1. **Intuitive 3D Understanding Grounded 100% in Local Papers & Live `DesignState`:**
   - Clearly illustrates all rotating parts (`pmg_nose_rotor`, `impeller_mixed_flow`, `shaft_hollow_drum`, `bearings_7004_pair`, `turbine_rotor_blisk`), consolidated LPBF static monoliths (`M1`, `M2`, `M3`), and internal vane rings (`crossover_diffuser_vanes`, `turbine_ngv`).
   - Drives proportions (`OD_max_m / 0.220`, `L_liner_total_m / 0.120`), thermodynamic station temperatures/pressures (`T0, Tt2, Tt3, Tt4, Tt5, T9`, `P0..Pt5`, `V9`), rotor speed (`N_des_rpm`), secondary cooling bleed (`secondary_air_bleed_frac`), and fuel injection mode (`vaporizer` / `rotary_slinger` / `swirler`) directly from the solved immutable `DesignState`.
   - Embeds verified literature citations (`#089 Fig. 2-3`, `#086 Fig. 10-11`, `#107 Fig. 1`, `#108 Fig. 2`, `#001 Fig. 6`, `#007`, `#010`, `#013`, `#018`, `#019`, `#022`) and a permanent scientific boundary badge: **`0D/1D Parametric Kinematic Visualization — NOT 3D CFD/FEA`**.
2. **Strict 8 GB Laptop RAM & Security Hygiene (`GATE-08-02`, `GATE-08-08/09`):**
   - Pure WebGL2 single-file `.html` (zero external CDN, zero `http://`/`https://` runtime fetches, zero `file://` CORS issues, zero Chromium RAM inside PySide6).
   - Opens in default system browser via `QtGui.QDesktopServices.openUrl` (`0 MB` added to PySide6 process RSS).
   - Native `Viewport3DWidget` Exploded View slider (`0–100%`) works across all 3 existing backends (`PyVista/VTK`, `Qt3D`, `Offscreen Software PNG`) with `0 MB` extra RAM.

---

## 2. Exact Read-Only STL Geometry Frame (`cad/mesh/*.stl`)

Verified directly from binary STL headers/vertices (all centered on `+Z` axis, `X/Y` symmetric, units `mm`):

| Part ID | Group | Tris | `Z [min, max]` (mm) | `R_max` (mm) | Explode Z-offset (mm) | Role |
|---|---|---:|---:|---:|---:|---|
| `pmg_nose_rotor` | Rotor (spins) | 576 | `2.0 .. 34.0` | `22.0` | `-160` | Starter / PMG nose cone |
| `static_monolith_1_front_diffuser` | Stator M1 | 5,500 | `33.0 .. 155.1` | `110.0` | `-105` | Intake shroud + diffuser housing (LPBF IN718) |
| `impeller_mixed_flow` | Rotor (spins) | 12,904 | `54.0 .. 120.1` | `80.9` | `-55` | Mixed-flow compressor impeller (Ti-6Al-4V) |
| `crossover_diffuser_vanes` | Stator detail | 4,000 | `116.4 .. 155.1` | `101.0` | `-25` | 25 crossover/deswirl vanes (shown on X-Ray / isolate to avoid z-fighting with M1) |
| `bearings_7004_pair` | Bearing | 768 | `36.0 .. 270.0` | `21.0` | `0` | Front & rear hybrid ceramic bearings |
| `shaft_hollow_drum` | Rotor (spins) | 1,440 | `6.0 .. 300.0` | `24.0` | `0` | Hollow drum main shaft + tie-bolt |
| `static_monolith_2_combustor_ngv` | Stator M2 | 8,940 | `144.0 .. 282.8` | `110.0` | `+55` | Outer casing + annular combustor + vaporizers + NGV (LPBF IN718) |
| `turbine_ngv` | Stator detail | 5,292 | `261.0 .. 283.5` | `72.3` | `+115` | 23 NGV stator vanes (shown on X-Ray / isolate to avoid z-fighting with M2) |
| `turbine_rotor_blisk` | Rotor (spins) | 7,020 | `282.0 .. 299.5` | `72.3` | `+165` | Single-stage turbine rotor blisk (IN713C) |
| `static_monolith_3_exhaust_nozzle` | Stator M3 | 1,728 | `280.0 .. 388.0` | `75.7` | `+225` | Exhaust shroud + convergent nozzle + tailcone (LPBF IN718) |

---

## 3. File Ownership & Implementation Tasks

### Task 1: Create `turbojet_studio/reports/explainer_3d_webgl.py`
- `pack_stl_mesh_quantized_gzip(triangles_mm: np.ndarray) -> dict`: Quantizes vertex coordinates into `int16` (`0.01 mm` resolution, bounding-box scale), packs per-triangle flat vertices + normals? Better: computes exact face normals on client from decoded vertices (cuts payload in half — only 6 bytes/vertex!) and compresses with `zlib/gzip` + Base64. Includes `decode_packed_mesh_for_test()` helper for deterministic round-trip verification (`max_abs_err <= 0.02 mm`).
- `build_explainer_payload(state: DesignState, *, gate_report: Optional[GateReport] = None, repo_root: Optional[Path] = None) -> dict`:
  - Loads all 10 read-only STLs from `cad/mesh/`.
  - Builds live SAE AS755 6-station telemetry (`0-2-3-4-5-9`), physical scale factors (`r_scale = OD_max_m / 0.220`, `z_scale = ...`), mechanical/thermal KPIs, part metadata (Vietnamese name, function, material, live metrics, paper citations), and 7-step Guided Tour script.
- `export_interactive_3d_explainer_html(state: DesignState, output_path: Path, *, gate_report: Optional[GateReport] = None, repo_root: Optional[Path] = None, audit_ledger: Optional[AuditLedger] = None) -> Path`:
  - Enforces `_assert_not_in_protected_tree` (refuses writes inside `cad/`, `papers/`, `JE-180/`, `docs/software_specs/`).
  - Emits self-contained single HTML5 + pure WebGL2 file with:
    - Hardware Z-buffer, metallic two-sided Blinn-Phong + Fresnel rim + hemisphere lighting + distinct cut-wall interior color.
    - GPU fragment-shader clipping (`quarter_90`, `half_180`, `axial_z`, `full_3d`) + **X-Ray static monolith ghosting** exposing `crossover_diffuser_vanes` & `turbine_ngv` cleanly.
    - Smooth **Exploded View slider (`0–100%`)** + **DfAM `< 45°` overhang highlight toggle**.
    - **Play / Pause animation** + speed control: spinning rotor (`N_des_rpm`) + 3 GPU particle streamline layers (`Main Gas Path 0→9` with NASA-7 live temperature colormap, `Secondary Bearing Cooling/Seal Air #089 Fig. 3`, `Fuel Injection Path` adapted to `vaporizer`/`rotary_slinger`/`swirler`).
    - **Pixel-perfect 3D Click-to-Select part picking** (color-ID FBO), toggleable **3D-projected HTML station/part callout pins**, **7-Step Guided Tour** (`Prev / Next / Step pills`) with smooth camera lerp, camera presets (`Iso / Side / Front / Rear`), **Light/Dark studio theme**, and honest **`0D/1D Parametric Kinematic — NOT 3D CFD/FEA`** banner.

### Task 2: Upgrade `turbojet_studio/ui/viewport_3d.py` & `turbojet_studio/ui/main_window.py`
- Add `EXPLODE_Z_OFFSET_MM` mapping and `explode_factor` (`0.0 .. 1.0`) support across `render_software_multiview_image`, `_InteractiveSoftwareCanvas`, `_refresh_qt3d_scene`, and `_refresh_pyvista_scene` (pure Z translation of vertex copies — `0 MB` extra RAM, `0.0` default preserves bit-for-bit behavior).
- Store `self._current_state: Optional[DesignState]` in `Viewport3DWidget.update_from_state(state)`.
- Add compact **Explode slider (`0–100%`)** + **"3D Explainer (WebGL)" button** (`launch_webgl_explainer()`) on `Viewport3DWidget` toolbar (writes to `debug_output/interactive_3d/turbojet_3d_explainer.html` and launches via `QtGui.QDesktopServices.openUrl` unless `open_browser=False` for headless tests).
- In `main_window.py`, pass `include_3d_explainer=True` when the user triggers interactive Dossier export from the GUI.

### Task 3: Upgrade `turbojet_studio/reports/dossier_exporter.py`
- Add optional `include_3d_explainer: bool = False` parameter (default `False` keeps existing `test_04` `file_count == 7` 100% intact!) and `explainer_3d_html_path: Optional[Path] = None` field on `DossierExportResult`.
- When `include_3d_explainer=True`, writes `07_interactive_3d_explainer.html` inside the dossier output directory and includes it in `06_dossier_manifest_sha256.json`.

### Task 4: Verification & Live Browser Inspection
- Create `turbojet_studio/tests/test_interactive_3d_explainer.py` covering:
  1. Quantized gzip STL encode/decode accuracy (`max_err <= 0.02 mm`) across all 10 parts & exact triangle counts.
  2. Zero external URLs/CDN (`http://`, `https://`, `<script src=` absent), protected read-only tree guard.
  3. Live `DesignState` responsiveness across `20 N`, `800 N JE-180`, `2,000 N`, and `rotary_slinger` / `vaporizer` modes.
  4. Native `Viewport3DWidget` `set_explode_factor(0.0 -> 0.5 -> 1.0)` & `export_webgl_explainer(open_browser=False)`.
  5. Dossier export with `include_3d_explainer=True` (`file_count == 8` + SHA-256 manifest parity).
- Open the generated `interactive_3d_explainer.html` in a real Chrome browser via the `browser` subagent to visually verify rendering, 0 JS/WebGL console errors, cutaway, exploded view, particle animation, and Guided Tour.
- Run the entire test suite (`140` existing + new tests = 100% PASS), `py_compile`, AST lint, and `kiem_ke.py` (`118/118 unchanged`).
