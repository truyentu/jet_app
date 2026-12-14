"""Architecture choices and read-only preliminary sizing review."""
import json
from PySide6 import QtWidgets as W

from ..core.design_state import _deep_unfreeze
from ..core.parameter_policy import resolve_solve_policy
from ..core.parameter_provenance import get_parameter_origin
from ..solvers.preliminary_sizing import PreliminarySizingEngine
from .controller import ARCHITECTURE_KEYS


class ArchitectureDialog(W.QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Architecture")
        self.controller = controller
        self.combos = {}
        form = W.QFormLayout(self)
        for key in ARCHITECTURE_KEYS:
            combo = self.combos[key] = W.QComboBox()
            combo.addItems(controller.graph.parameters[key].allowed_values)
            combo.setCurrentText(controller.state[key])
            if key == "turbine_rotor_material":
                for i in range(combo.count()):
                    if "IN718" in combo.itemText(i):
                        combo.model().item(i).setEnabled(False)
            form.addRow(key, combo)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        buttons.button(W.QDialogButtonBox.Ok).setText("Apply and run Fast MDA")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def accept(self):
        try:
            self.controller.apply_architecture_updates({
                k: c.currentText() for k, c in self.combos.items() if c.currentText() != self.controller.state[k]})
        except (RuntimeError, ValueError) as exc:
            W.QMessageBox.warning(self, "Architecture blocked", str(exc))
            return
        super().accept()


class SizingReviewDialog(W.QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preliminary Sizing Review")
        self.resize(800, 510)
        box = W.QVBoxLayout(self)
        state = controller.state
        proposals = PreliminarySizingEngine(controller.graph, controller._catalog).propose(
            state.values, resolve_solve_policy(state))
        names = sorted(set(proposals) | set(controller.graph.canonical_bus_vars) | set(ARCHITECTURE_KEYS))
        self.table = W.QTableWidget(len(names), 5)
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setHorizontalHeaderLabels(["Parameter", "Current", "Proposed", "Source", "Locked"])
        for i, key in enumerate(names):
            origin = get_parameter_origin(state, key)
            for j, value in enumerate((key, state[key], proposals.get(key, "—"), origin.source.name, origin.locked)):
                self.table.setItem(i, j, W.QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        box.addWidget(self.table, 2)
        aux = state.auxiliary_context
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlainText("Packaging limits\n" + ("\n".join(aux.get("sizing_warnings", ())) or "—") +
            "\nCatalog\n" + json.dumps(_deep_unfreeze(aux.get("catalog_summary", {})), indent=2, ensure_ascii=False))
        box.addWidget(self.details, 1)
        row = W.QHBoxLayout()
        box.addLayout(row)
        for label, action in (("Run Fast MDA", lambda: controller.request_fast_mda_solve(auto_scale_geometry=True)),
                              ("Edit Mission...", getattr(parent, "_edit_mission", None)),
                              ("Architecture...", getattr(parent, "_architecture", None))):
            button = W.QPushButton(label)
            row.addWidget(button)
            button.setEnabled(action is not None)
            button.clicked.connect(self.accept)
            if action:
                button.clicked.connect(action)


PreliminarySizingReviewDialog = SizingReviewDialog
