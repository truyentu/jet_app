"""UI-14: MDO Settings Dialog, Explicit Calibration Manager & Revision Compare Dialog.

Lazy-loaded pure PySide6 dialogs (0 MB startup RAM overhead):
  1. `MDOSettingsDialog`: Configure `population_size`, `autonomous_iters_max <= 15`,
     `slsqp_max_iters`, 4 objective weights (`sum == 1.0`), and inspect `ACTIVE / LOCKED /
     INACTIVE (architecture)` design variables via `filter_active_architecture_vars`.
  2. `CalibrationManagerDialog`: Register, benchmark on independent holdout, inspect
     Conformal UQ radius & Mahalanobis OOD threshold, Apply, and Rollback via
     `VersionedCalibrationStore` wired through `StudioController`.
  3. `RevisionCompareDialog`: Compare any 2 `ProjectWorkspace` revisions or `.json`
     project files (parameter diffs, `ParameterSource`, locks, AST Gates, `VerificationSummary`).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.cae.calibration import CalibrationSample
from turbojet_studio.core.design_state import DesignState
from turbojet_studio.core.master_graph_loader import MasterGraph
from turbojet_studio.core.parameter_provenance import get_locked_parameters, get_parameter_origin
from turbojet_studio.core.project_io import load_project
from turbojet_studio.core.verification_status import evaluate_verification_status
from turbojet_studio.mdo.candidate_evaluation import filter_active_architecture_vars
from turbojet_studio.mdo.nsga2_optimizer import MDOConfig
from turbojet_studio.mdo.slsqp_local import DEFAULT_CONTINUOUS_MDO_VARS, HARD_AUTONOMOUS_ITERS_MAX
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


_EXTRA_ARCH_CANDIDATE_VARS: Tuple[str, ...] = (
    "rad_U4_over_C0",
    "rad_D5_exducer_tip_over_D4",
    "rad_D5_hub_over_tip",
    "pipe_diffuser_div_angle_2theta_deg",
    "diffuser_vane_length_LB_m",
    "shaft_hollow_id_m",
    "s_duct_area_ratio_A2_A1",
    "slinger_orifice_dia_m",
    "zweifel_rotor",
    "D_turb_mean_m",
)


class MDOSettingsDialog(QtWidgets.QDialog):
    """Configure NSGA-II + SLSQP MDO settings and inspect Active / Locked / Inactive variables."""

    def __init__(
        self,
        state: DesignState,
        graph: MasterGraph,
        *,
        current_config: Optional[MDOConfig] = None,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._state = state
        self._graph = graph
        self._theme_name = theme_name
        self._cfg = current_config or MDOConfig(
            population_size=6,
            autonomous_iters_max=3,
            enable_slsqp_polish=True,
            slsqp_max_iters=1,
            weights=(
                float(state["mdo_objective_weight_tsfc"]),
                float(state["mdo_objective_weight_mass"]),
                float(state["mdo_objective_weight_part_count"]),
                float(state["mdo_objective_weight_margin"]),
            ),
        )
        self.setWindowTitle("MDO Settings — NSGA-II + SLSQP (GATE-08-05)")
        self.resize(680, 540)
        self._var_checks: Dict[str, QtWidgets.QCheckBox] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        pal = get_palette(self._theme_name)
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(8)

        # Solver hyperparameters
        hp_group = QtWidgets.QGroupBox("Optimizer Budget (GATE-08-05 Hard Cap <= 15 iters)", self)
        hp_grid = QtWidgets.QGridLayout(hp_group)

        hp_grid.addWidget(QtWidgets.QLabel("Population Size (4–200):"), 0, 0)
        self._pop_spin = QtWidgets.QSpinBox(hp_group)
        self._pop_spin.setObjectName("MdoPopSpin")
        self._pop_spin.setRange(4, 200)
        self._pop_spin.setValue(self._cfg.population_size)
        hp_grid.addWidget(self._pop_spin, 0, 1)

        hp_grid.addWidget(QtWidgets.QLabel(f"Max Generations (1–{HARD_AUTONOMOUS_ITERS_MAX}):"), 0, 2)
        self._gen_spin = QtWidgets.QSpinBox(hp_group)
        self._gen_spin.setObjectName("MdoGenSpin")
        self._gen_spin.setRange(1, HARD_AUTONOMOUS_ITERS_MAX)
        self._gen_spin.setValue(self._cfg.autonomous_iters_max)
        hp_grid.addWidget(self._gen_spin, 0, 3)

        self._slsqp_chk = QtWidgets.QCheckBox("Enable SLSQP Local Polish", hp_group)
        self._slsqp_chk.setObjectName("MdoSlsqpChk")
        self._slsqp_chk.setChecked(self._cfg.enable_slsqp_polish)
        hp_grid.addWidget(self._slsqp_chk, 1, 0, 1, 2)

        hp_grid.addWidget(QtWidgets.QLabel(f"SLSQP Max Iters (1–{HARD_AUTONOMOUS_ITERS_MAX}):"), 1, 2)
        self._slsqp_spin = QtWidgets.QSpinBox(hp_group)
        self._slsqp_spin.setObjectName("MdoSlsqpIterSpin")
        self._slsqp_spin.setRange(1, HARD_AUTONOMOUS_ITERS_MAX)
        self._slsqp_spin.setValue(self._cfg.slsqp_max_iters)
        self._slsqp_spin.setEnabled(self._cfg.enable_slsqp_polish)
        self._slsqp_chk.toggled.connect(self._slsqp_spin.setEnabled)
        hp_grid.addWidget(self._slsqp_spin, 1, 3)

        self._autoscale_chk = QtWidgets.QCheckBox("Auto-Scale Geometry on Seed", hp_group)
        self._autoscale_chk.setObjectName("MdoAutoScaleChk")
        self._autoscale_chk.setChecked(self._cfg.auto_scale_geometry)
        hp_grid.addWidget(self._autoscale_chk, 2, 0, 1, 4)
        root.addWidget(hp_group)

        # Objective weights
        w_group = QtWidgets.QGroupBox("Objective Weights (GATE-08-05: sum = 1.000 ± 0.001)", self)
        w_lay = QtWidgets.QHBoxLayout(w_group)
        self._weight_spins: List[QtWidgets.QDoubleSpinBox] = []
        for idx, (lbl, init_w) in enumerate(
            zip(("TSFC:", "Mass:", "Parts:", "Margin:"), self._cfg.weights)
        ):
            w_lay.addWidget(QtWidgets.QLabel(lbl, w_group))
            sp = QtWidgets.QDoubleSpinBox(w_group)
            sp.setObjectName(f"MdoWeightSpin_{idx}")
            sp.setRange(0.0, 1.0)
            sp.setDecimals(3)
            sp.setSingleStep(0.05)
            sp.setValue(float(init_w))
            sp.valueChanged.connect(self._update_weight_sum)
            w_lay.addWidget(sp)
            self._weight_spins.append(sp)
        self._w_sum_lbl = QtWidgets.QLabel("", w_group)
        self._w_sum_lbl.setObjectName("MdoWeightSumLbl")
        w_lay.addWidget(self._w_sum_lbl)
        norm_btn = QtWidgets.QPushButton("Normalize", w_group)
        norm_btn.clicked.connect(self._normalize_weights)
        w_lay.addWidget(norm_btn)
        root.addWidget(w_group)

        # Design variables classification table
        v_group = QtWidgets.QGroupBox("Design Variables — ACTIVE / LOCKED / INACTIVE (by Architecture)", self)
        v_lay = QtWidgets.QVBoxLayout(v_group)
        candidates: List[str] = []
        for k in tuple(self._cfg.design_vars) + DEFAULT_CONTINUOUS_MDO_VARS + _EXTRA_ARCH_CANDIDATE_VARS:
            if k in self._graph.parameters and k not in candidates:
                candidates.append(k)

        locked_keys = get_locked_parameters(self._state)
        arch_active = set(filter_active_architecture_vars(self._state, candidates))

        self._var_table = QtWidgets.QTableWidget(len(candidates), 5, v_group)
        self._var_table.setObjectName("MdoVarsTable")
        self._var_table.setHorizontalHeaderLabels(["Use", "Variable", "Status", "Current Value", "Valid Range"])
        self._var_table.verticalHeader().setVisible(False)
        self._var_table.verticalHeader().setDefaultSectionSize(22)
        self._var_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._var_table.horizontalHeader().setStretchLastSection(True)

        for i, var_name in enumerate(candidates):
            is_arch_ok = var_name in arch_active
            is_locked = var_name in locked_keys
            if not is_arch_ok:
                status = "INACTIVE (architecture)"
                col = pal.text_muted
            elif is_locked:
                status = "LOCKED (provenance)"
                col = pal.warn_fg
            else:
                status = "ACTIVE"
                col = pal.pass_fg

            chk = QtWidgets.QCheckBox(v_group)
            chk.setObjectName(f"MdoVarChk_{var_name}")
            chk.setChecked(is_arch_ok and (not is_locked) and (var_name in self._cfg.design_vars))
            chk.setEnabled(is_arch_ok and not is_locked)
            self._var_checks[var_name] = chk
            self._var_table.setCellWidget(i, 0, chk)

            self._var_table.setItem(i, 1, QtWidgets.QTableWidgetItem(var_name))
            st_item = QtWidgets.QTableWidgetItem(status)
            f = st_item.font()
            f.setBold(True)
            st_item.setFont(f)
            st_item.setForeground(QtGui.QBrush(QtGui.QColor(col)))
            self._var_table.setItem(i, 2, st_item)

            cur_v = self._state[var_name]
            v_str = f"{cur_v:.5g}" if isinstance(cur_v, float) else str(cur_v)
            self._var_table.setItem(i, 3, QtWidgets.QTableWidgetItem(v_str))

            vr = self._graph.parameters[var_name].valid_range
            vr_str = f"[{vr[0]}, {vr[1]}]" if vr else "—"
            self._var_table.setItem(i, 4, QtWidgets.QTableWidgetItem(vr_str))

        self._var_table.resizeColumnsToContents()
        v_lay.addWidget(self._var_table)
        root.addWidget(v_group, stretch=1)

        self._btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = self._btns.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Run MDO with Settings")
        self._btns.accepted.connect(self._on_accept)
        self._btns.rejected.connect(self.reject)
        root.addWidget(self._btns)
        self._update_weight_sum()

    @property
    def vars_table(self) -> QtWidgets.QTableWidget:
        return self._var_table

    def _update_weight_sum(self) -> None:
        pal = get_palette(self._theme_name)
        s = sum(sp.value() for sp in self._weight_spins)
        ok = abs(s - 1.0) <= 0.001
        self._w_sum_lbl.setText(f"Sum={s:.3f} {'OK' if ok else '(!=1.0)'}")
        self._w_sum_lbl.setStyleSheet(f"color: {pal.pass_fg if ok else pal.fail_fg}; font-weight: 700;")

    def _normalize_weights(self) -> None:
        vals = [sp.value() for sp in self._weight_spins]
        tot = sum(vals)
        if tot <= 1e-9:
            normed = [0.35, 0.25, 0.20, 0.20]
        else:
            normed = [round(v / tot, 3) for v in vals]
            normed[-1] = round(1.0 - sum(normed[:-1]), 3)
        for sp, nv in zip(self._weight_spins, normed):
            sp.setValue(max(0.0, nv))

    def mdo_config(self) -> MDOConfig:
        chosen = tuple(k for k, chk in self._var_checks.items() if chk.isEnabled() and chk.isChecked())
        if not chosen:
            raise ValueError("Select at least one ACTIVE unlocked design variable")
        weights = tuple(round(sp.value(), 4) for sp in self._weight_spins)
        cfg = MDOConfig(
            design_vars=chosen,
            population_size=int(self._pop_spin.value()),
            autonomous_iters_max=int(self._gen_spin.value()),
            weights=weights,
            auto_scale_geometry=bool(self._autoscale_chk.isChecked()),
            enable_slsqp_polish=bool(self._slsqp_chk.isChecked()),
            slsqp_max_iters=int(self._slsqp_spin.value()),
        )
        cfg.validate(self._graph)
        return cfg

    def _on_accept(self) -> None:
        try:
            self.mdo_config()
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid MDO Settings", str(exc))
            return
        self.accept()


class CalibrationManagerDialog(QtWidgets.QDialog):
    """Explicit VersionedCalibrationStore Manager (Register, Holdout RMSE, Conformal UQ, Apply, Rollback)."""

    def __init__(
        self,
        controller,
        *,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._theme_name = theme_name
        self.setWindowTitle("Calibration Manager — Residual Kriging, Conformal UQ & Mahalanobis OOD")
        self.resize(800, 520)
        self._build_ui()
        for signal in (controller.state_changed, controller.solve_started, controller.solve_completed,
                       controller.solve_failed, controller.solve_cancelled, controller.mdo_started,
                       controller.mdo_completed, controller.mdo_failed):
            signal.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(8)

        self._active_lbl = QtWidgets.QLabel("", self)
        self._active_lbl.setObjectName("CalibActiveLbl")
        self._active_lbl.setWordWrap(True)
        root.addWidget(self._active_lbl)

        self._state_meta_lbl = QtWidgets.QLabel("", self)
        self._state_meta_lbl.setObjectName("CalibStateMetaLbl")
        self._state_meta_lbl.setWordWrap(True)
        root.addWidget(self._state_meta_lbl)

        btn_row = QtWidgets.QHBoxLayout()
        self._reg_btn = QtWidgets.QPushButton("Register Version from JSON...", self)
        self._reg_btn.setObjectName("CalibRegisterBtn")
        self._reg_btn.setToolTip('Required JSON field "feature_names": ["PR_c", "Tt4_K", "D2_imp_m"]')
        self._reg_btn.clicked.connect(self._on_register_clicked)
        btn_row.addWidget(self._reg_btn)

        self._apply_btn = QtWidgets.QPushButton("Apply Selected Version", self)
        self._apply_btn.setObjectName("CalibApplyBtn")
        self._apply_btn.clicked.connect(self._on_apply_clicked)
        btn_row.addWidget(self._apply_btn)

        self._rollback_btn = QtWidgets.QPushButton("Rollback Active Calibration", self)
        self._rollback_btn.setObjectName("CalibRollbackBtn")
        self._rollback_btn.clicked.connect(self._on_rollback_clicked)
        btn_row.addWidget(self._rollback_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)

        self._ver_table = QtWidgets.QTableWidget(0, 7, split)
        self._ver_table.setObjectName("CalibVersionsTable")
        self._ver_table.setHorizontalHeaderLabels(
            [
                "Version",
                "Active",
                "Cal Rows",
                "Holdout Rows",
                "UQ Rows",
                "Mahalanobis Threshold",
                "Conformal Radius [eta pts]",
            ]
        )
        self._ver_table.verticalHeader().setVisible(False)
        self._ver_table.verticalHeader().setDefaultSectionSize(22)
        self._ver_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._ver_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._ver_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._ver_table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self._ver_table)

        self._bench_table = QtWidgets.QTableWidget(0, 4, split)
        self._bench_table.setObjectName("CalibBenchmarksTable")
        self._bench_table.setHorizontalHeaderLabels(
            ["Active Version", "Holdout Dataset", "Holdout RMSE", "In-Domain Holdout Count"]
        )
        self._bench_table.verticalHeader().setVisible(False)
        self._bench_table.verticalHeader().setDefaultSectionSize(22)
        self._bench_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._bench_table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self._bench_table)
        split.setSizes([200, 160])
        root.addWidget(split, stretch=1)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    @property
    def versions_table(self) -> QtWidgets.QTableWidget:
        return self._ver_table

    @property
    def benchmarks_table(self) -> QtWidgets.QTableWidget:
        return self._bench_table

    def register_from_file(self, path: Path) -> Any:
        def unique(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("Duplicate calibration key")
            return dict(pairs)
        raw = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
        if not isinstance(raw, Mapping):
            raise ValueError("Calibration JSON must be an object")
        version = raw.get("version")
        if not isinstance(version, str) or not version.strip():
            raise ValueError("Expected non-empty version")
        version = version.strip()
        names = list(self._controller.calibration_store.features)
        if raw.get("feature_names") != names or set(raw) - {
                "feature_names", "version", "calibration_set", "holdout_validation_set"}:
            raise ValueError(f"Expected feature order {names}")

        def samples(key):
            if not isinstance(raw.get(key), list):
                raise ValueError(f"Expected array {key}")
            for row in raw[key]:
                if not isinstance(row, dict) or set(row) != {
                        "sample_id", "features", "delta_eta_c_offset", "delta_eta_t_offset"}:
                    raise ValueError(f"Invalid sample in {key}")
                ident, features = row["sample_id"], row["features"]
                if not isinstance(ident, str) or not ident.strip():
                    raise ValueError("Expected sample ID")
                if not isinstance(features, list) or len(features) != len(names):
                    raise ValueError(f"Expected features {names}")
                dc, dt = row["delta_eta_c_offset"], row["delta_eta_t_offset"]
                if any(type(x) not in (float, int) or not math.isfinite(x) for x in (*features, dc, dt)):
                    raise ValueError("Expected finite numbers")
                yield CalibrationSample(ident.strip(), tuple(features), dc, dt)

        cal_rows, hold_rows = list(samples("calibration_set")), list(samples("holdout_validation_set"))
        rec = self._controller.register_calibration_version(
            version, calibration_set=cal_rows, holdout_validation_set=hold_rows
        )
        self.refresh()
        return rec

    def _on_register_clicked(self) -> None:
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Calibration Dataset JSON", "", "JSON (*.json);;All Files (*)"
        )
        if not chosen:
            return
        try:
            self.register_from_file(Path(chosen))
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            QtWidgets.QMessageBox.warning(self, "Calibration Registration Blocked", str(exc))

    def _selected_version(self) -> Optional[str]:
        row = self._ver_table.currentRow()
        if row < 0:
            return None
        it = self._ver_table.item(row, 0)
        return it.text() if it is not None else None

    def _on_apply_clicked(self) -> None:
        ver = self._selected_version()
        if not ver:
            QtWidgets.QMessageBox.information(self, "Select Version", "Select a registered calibration version first.")
            return
        try:
            self._controller.apply_calibration_version(ver, run_solve=True)
            self.refresh()
        except (ValueError, RuntimeError, KeyError) as exc:
            QtWidgets.QMessageBox.warning(self, "Apply Calibration Blocked", str(exc))

    def _on_rollback_clicked(self) -> None:
        try:
            self._controller.rollback_calibration(run_solve=True)
            self.refresh()
        except (ValueError, RuntimeError) as exc:
            QtWidgets.QMessageBox.warning(self, "Rollback Blocked", str(exc))

    def refresh(self) -> None:
        pal = get_palette(self._theme_name)
        store = self._controller.calibration_store
        active = store.active_version
        self._active_lbl.setText(
            f"Active Calibration Version: {active or 'Analytical Baseline (none)'}  |  "
            f"Features: {', '.join(store.features)}  |  "
            f"Note: Calibration never overrides 3D CFD/FEA or experimental verification flags."
        )
        bg = pal.pass_bg if active else pal.bg_card
        fg = pal.pass_fg if active else pal.text_primary
        bd = pal.pass_border if active else pal.border
        self._active_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 4px; padding: 5px 8px; font-weight: 700; font-size: 11px;"
        )

        cm = (self._controller.state.auxiliary_context or {}).get("calibration_metadata") or {}
        if isinstance(cm, Mapping) and cm:
            self._state_meta_lbl.setText(
                f"Current DesignState Calibration Metadata: source={cm.get('source')} | "
                f"eta_c_offset={cm.get('eta_c_offset')} | eta_t_offset={cm.get('eta_t_offset')} | "
                f"uncertainty_eta_pts={cm.get('uncertainty_eta_pts')} | in_domain={cm.get('in_applicability_domain')}"
            )
        else:
            self._state_meta_lbl.setText("Current DesignState Calibration Metadata: analytical default")

        blank = self._controller.design_mode.value == "blank_sheet"
        busy = self._controller.is_solving
        status = self._controller.state.auxiliary_context.get("calibration_status")
        if not blank:
            self._active_lbl.setText("LEGACY_JE180 — session calibration disabled")
        elif status in ("CALIBRATION_UNAVAILABLE", "PENDING_SOLVE"):
            self._active_lbl.setText(status + " | " + str(self._controller.state.auxiliary_context.get("calibration_identity")))
            self._active_lbl.setStyleSheet(f"color: {pal.warn_fg}; background: {pal.warn_bg};")
        elif active and cm.get("in_applicability_domain") is False:
            self._active_lbl.setText(f"{active} | OOD — analytical fallback")
            self._active_lbl.setStyleSheet(f"color: {pal.warn_fg}; background: {pal.warn_bg};")
        self._reg_btn.setEnabled(blank and not busy)
        self._apply_btn.setEnabled(blank and not busy and bool(store.records))
        versions = store.records
        self._ver_table.setRowCount(len(versions))
        for i, rec in enumerate(versions):
            is_act = rec.version == active
            radii_s = ", ".join(f"{r:.4f}" for r in rec.conformal_radius_pts)
            vals = (
                rec.version,
                "ACTIVE" if is_act else "—",
                str(len(rec.calibration_set)),
                str(len(rec.holdout_validation_set)),
                str(len(rec.uq_sample_ids)),
                f"{rec.mahalanobis_threshold:.4f}",
                radii_s,
            )
            for j, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                if j == 1 and is_act:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                    item.setForeground(QtGui.QBrush(QtGui.QColor(pal.pass_fg)))
                self._ver_table.setItem(i, j, item)
        self._ver_table.resizeColumnsToContents()

        benches = store.benchmarks
        self._bench_table.setRowCount(len(benches))
        for i, (act_v, ds_v, rmse, in_dom) in enumerate(benches):
            vals = (str(act_v or "analytical_baseline"), str(ds_v), f"{float(rmse):.6f}", str(in_dom))
            for j, text in enumerate(vals):
                self._bench_table.setItem(i, j, QtWidgets.QTableWidgetItem(text))
        self._bench_table.resizeColumnsToContents()
        self._rollback_btn.setEnabled(blank and not busy and active is not None)


class RevisionCompareDialog(QtWidgets.QDialog):
    """Compare 2 Workspace Revisions or Project JSON files (parameters, sources, locks, gates, verification)."""

    def __init__(
        self,
        controller,
        *,
        theme_name: str = DEFAULT_THEME,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._theme_name = theme_name
        self._state_a: Optional[DesignState] = None
        self._state_b: Optional[DesignState] = None
        self._label_a: str = ""
        self._label_b: str = ""
        self._cached_rows: List[Tuple[str, str, str, str, str, str, str, bool]] = []
        self.setWindowTitle("Compare Project Revisions / Snapshots")
        self.resize(940, 600)
        self._build_ui()
        self._discover_workspace_revisions()
        for combo in (self._combo_a, self._combo_b):
            combo.currentIndexChanged.connect(self._clear_comparison)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)

        pick_grid = QtWidgets.QGridLayout()
        pick_grid.addWidget(QtWidgets.QLabel("Revision A (Baseline):"), 0, 0)
        self._combo_a = QtWidgets.QComboBox(self)
        self._combo_a.setObjectName("RevCompareComboA")
        pick_grid.addWidget(self._combo_a, 0, 1)
        btn_a = QtWidgets.QPushButton("Browse JSON...", self)
        btn_a.clicked.connect(lambda: self._browse_json("A"))
        pick_grid.addWidget(btn_a, 0, 2)

        pick_grid.addWidget(QtWidgets.QLabel("Revision B (Candidate):"), 1, 0)
        self._combo_b = QtWidgets.QComboBox(self)
        self._combo_b.setObjectName("RevCompareComboB")
        pick_grid.addWidget(self._combo_b, 1, 1)
        btn_b = QtWidgets.QPushButton("Browse JSON...", self)
        btn_b.clicked.connect(lambda: self._browse_json("B"))
        pick_grid.addWidget(btn_b, 1, 2)

        self._compare_btn = QtWidgets.QPushButton("Compare Selected", self)
        self._compare_btn.setObjectName("RevCompareRunBtn")
        self._compare_btn.clicked.connect(self._compare_from_combos)
        pick_grid.addWidget(self._compare_btn, 0, 3, 2, 1)
        pick_grid.setColumnStretch(1, 1)
        root.addLayout(pick_grid)

        self._summary_lbl = QtWidgets.QLabel("Select two revisions or project JSON files to compare.", self)
        self._summary_lbl.setObjectName("RevCompareSummaryLbl")
        self._summary_lbl.setWordWrap(True)
        root.addWidget(self._summary_lbl)

        flt_row = QtWidgets.QHBoxLayout()
        self._only_changed_chk = QtWidgets.QCheckBox("Show Only Changed Parameters", self)
        self._only_changed_chk.setObjectName("RevCompareOnlyChangedChk")
        self._only_changed_chk.setChecked(True)
        self._only_changed_chk.toggled.connect(self._render_param_table)
        flt_row.addWidget(self._only_changed_chk)
        self._search_edit = QtWidgets.QLineEdit(self)
        self._search_edit.setPlaceholderText("Filter parameter or subsystem...")
        self._search_edit.textChanged.connect(self._render_param_table)
        flt_row.addWidget(self._search_edit, stretch=1)
        root.addLayout(flt_row)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, self)

        self._param_table = QtWidgets.QTableWidget(0, 7, split)
        self._param_table.setObjectName("RevCompareParamsTable")
        self._param_table.setHorizontalHeaderLabels(
            ["Parameter", "Subsystem", "Value A", "Value B", "Delta", "Source A -> B", "Locked A -> B"]
        )
        self._param_table.verticalHeader().setVisible(False)
        self._param_table.verticalHeader().setDefaultSectionSize(21)
        self._param_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._param_table.setAlternatingRowColors(True)
        self._param_table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self._param_table)

        self._gate_table = QtWidgets.QTableWidget(0, 4, split)
        self._gate_table.setObjectName("RevCompareGatesTable")
        self._gate_table.setHorizontalHeaderLabels(["Gate / Verification Diff", "Status A", "Status B", "Severity / Detail"])
        self._gate_table.verticalHeader().setVisible(False)
        self._gate_table.verticalHeader().setDefaultSectionSize(21)
        self._gate_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._gate_table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self._gate_table)
        split.setSizes([300, 150])
        root.addWidget(split, stretch=1)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    @property
    def param_diff_table(self) -> QtWidgets.QTableWidget:
        return self._param_table

    @property
    def gate_diff_table(self) -> QtWidgets.QTableWidget:
        return self._gate_table

    def _discover_workspace_revisions(self) -> None:
        self._combo_a.clear()
        self._combo_b.clear()
        items: List[Tuple[str, Any]] = [("Current Session State", "__CURRENT__")]
        ws = self._controller.workspace
        if ws is not None:
            rev_dir = Path(ws.root) / "revisions"
            if rev_dir.is_dir():
                for event in reversed(ws.ledger.entries):
                    if event.event_type == "WORKSPACE_SAVE":
                        p = rev_dir / (event.payload["bundle_sha256"] + ".json")
                        items.append((f"Workspace #{event.seq} {p.stem[:16]}...", p))
        for label, data in items:
            self._combo_a.addItem(label, data)
            self._combo_b.addItem(label, data)
        if len(items) >= 2:
            self._combo_a.setCurrentIndex(1)
            self._combo_b.setCurrentIndex(0)
            self._compare_from_combos()

    def _browse_json(self, slot: str) -> None:
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"Select Project JSON ({slot})", "", "Studio Project (*.json);;All Files (*)"
        )
        if not chosen:
            return
        p = Path(chosen)
        combo = self._combo_a if slot == "A" else self._combo_b
        combo.addItem(f"File: {p.name}", p)
        combo.setCurrentIndex(combo.count() - 1)
        self._compare_from_combos()

    def _load_source(self, data: Any) -> Tuple[DesignState, str]:
        if data == "__CURRENT__":
            return self._controller.state, f"Current (rev {self._controller.state.revision})"
        path = Path(data)
        bundle = load_project(path, graph=self._controller.graph)
        st = bundle.current_state
        if st is None:
            raise ValueError(f"DRAFT_ONLY {bundle.design_mode.value} — {path.name}")
        return st, f"{bundle.project_name} ({path.name[:14]})"

    def _clear_comparison(self):
        self._state_a = self._state_b = None
        self._cached_rows = []
        self._param_table.setRowCount(0)
        self._gate_table.setRowCount(0)
        self._summary_lbl.clear()

    def _compare_from_combos(self) -> None:
        try:
            st_a, lbl_a = self._load_source(self._combo_a.currentData())
            st_b, lbl_b = self._load_source(self._combo_b.currentData())
            self.compare_states(st_a, st_b, lbl_a, lbl_b)
        except Exception as exc:
            self._clear_comparison()
            self._summary_lbl.setText(f"Compare error: {exc}")

    def compare_files(self, path_a: Path, path_b: Path) -> None:
        """Directly compare two saved Studio project/revision JSON files."""
        try:
            st_a, lbl_a = self._load_source(Path(path_a))
            st_b, lbl_b = self._load_source(Path(path_b))
            self.compare_states(st_a, st_b, lbl_a, lbl_b)
        except Exception as exc:
            self._clear_comparison()
            self._summary_lbl.setText(f"Compare error: {exc}")
            raise

    def compare_states(
        self,
        state_a: DesignState,
        state_b: DesignState,
        label_a: str = "A",
        label_b: str = "B",
    ) -> None:
        self._clear_comparison()
        label_a += " " + state_a.auxiliary_context.get("design_mode", "legacy_je180").upper()
        label_b += " " + state_b.auxiliary_context.get("design_mode", "legacy_je180").upper()
        self._state_a = state_a
        self._state_b = state_b
        self._label_a = label_a
        self._label_b = label_b

        graph = self._controller.graph
        eng = self._controller.gate_engine
        rep_a = eng.evaluate_all(state_a)
        rep_b = eng.evaluate_all(state_b)
        ver_a = evaluate_verification_status(state_a, rep_a, graph)
        ver_b = evaluate_verification_status(state_b, rep_b, graph)

        locks_a = get_locked_parameters(state_a)
        locks_b = get_locked_parameters(state_b)

        rows: List[Tuple[str, str, str, str, str, str, str, bool]] = []
        changed_count = values = sources = locks = 0
        for pname, pspec in graph.parameters.items():
            va = state_a[pname]
            vb = state_b[pname]
            pa = get_parameter_origin(state_a, pname)
            pb = get_parameter_origin(state_b, pname)
            sa = pa.source.value if pa else "default"
            sb = pb.source.value if pb else "default"
            la = pname in locks_a
            lb = pname in locks_b

            val_changed = va != vb
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool) and not isinstance(vb, bool):
                if math.isfinite(va) and math.isfinite(vb):
                    val_changed = abs(float(va) - float(vb)) > 1e-12
                    delta_s = f"{float(vb) - float(va):+.5g}" if val_changed else "0"
                else:
                    delta_s = "changed" if val_changed else "—"
            else:
                delta_s = "changed" if val_changed else "—"

            values += val_changed
            sources += sa != sb
            locks += la != lb
            meta_changed = (sa != sb) or (la != lb)
            any_changed = val_changed or meta_changed
            if any_changed:
                changed_count += 1

            va_s = f"{va:.6g}" if isinstance(va, float) else str(va)
            vb_s = f"{vb:.6g}" if isinstance(vb, float) else str(vb)
            rows.append(
                (
                    pname,
                    pspec.owner_subsystem,
                    va_s,
                    vb_s,
                    delta_s,
                    f"{sa} -> {sb}" if sa != sb else sa,
                    f"{'LOCK' if la else 'free'} -> {'LOCK' if lb else 'free'}" if la != lb else ("LOCK" if la else "free"),
                    any_changed,
                )
            )
        self._cached_rows = rows

        pal = get_palette(self._theme_name)
        self._summary_lbl.setText(
            f"A: {label_a} [SHA {state_a.state_sha256[:10]}, HB fail={rep_a.hard_block_failed}, {rep_a.overall_verdict}, {ver_a.headline}]\n"
            f"B: {label_b} [SHA {state_b.state_sha256[:10]}, HB fail={rep_b.hard_block_failed}, {rep_b.overall_verdict}, {ver_b.headline}]\n"
            f"Changed {changed_count}/{len(rows)} | Values {values} | Sources {sources} | Locks {locks}"
        )
        self._summary_lbl.setStyleSheet(
            f"background-color: {pal.bg_card}; color: {pal.text_primary}; border: 1px solid {pal.border}; "
            "border-radius: 4px; padding: 5px 8px; font-size: 11px; font-weight: 600;"
        )

        # Gate & Verification diff rows
        g_a = {r.gate_id: r for r in rep_a.results}
        g_b = {r.gate_id: r for r in rep_b.results}
        gate_diffs: List[Tuple[str, str, str, str]] = [
            ("Overall AST Verdict", rep_a.overall_verdict, rep_b.overall_verdict, f"HB fail: {rep_a.hard_block_failed} -> {rep_b.hard_block_failed}"),
            ("Verification Headline", ver_a.headline, ver_b.headline, f"3D verified: {ver_a.verified_3d_gates_count} -> {ver_b.verified_3d_gates_count}"),
        ]
        for gid in sorted(set(g_a) | set(g_b)):
            ra = g_a.get(gid)
            rb = g_b.get(gid)
            sa = ra.status if ra else "—"
            sb = rb.status if rb else "—"
            if sa != sb:
                sev = rb.severity if rb else (ra.severity if ra else "")
                gate_diffs.append((gid, sa, sb, sev))

        self._gate_table.setRowCount(len(gate_diffs))
        for i, grow in enumerate(gate_diffs):
            for j, text in enumerate(grow):
                item = QtWidgets.QTableWidgetItem(text)
                if j in (1, 2):
                    if text == "PASS":
                        item.setForeground(QtGui.QBrush(QtGui.QColor(pal.pass_fg)))
                    elif text in ("FAIL", "REJECT", "ERROR"):
                        item.setForeground(QtGui.QBrush(QtGui.QColor(pal.fail_fg)))
                self._gate_table.setItem(i, j, item)
        self._gate_table.resizeColumnsToContents()
        self._render_param_table()

    def _render_param_table(self) -> None:
        only_changed = self._only_changed_chk.isChecked()
        q = self._search_edit.text().strip().lower()
        filtered = [
            r
            for r in self._cached_rows
            if (not only_changed or r[7]) and (not q or q in r[0].lower() or q in r[1].lower())
        ]
        self._param_table.setRowCount(len(filtered))
        for i, row in enumerate(filtered):
            for j in range(7):
                self._param_table.setItem(i, j, QtWidgets.QTableWidgetItem(row[j]))
        self._param_table.resizeColumnsToContents()
