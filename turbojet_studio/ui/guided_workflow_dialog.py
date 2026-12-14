"""Stage diagnostics and navigation into the live window."""
from PySide6 import QtCore, QtWidgets as W


class GuidedWorkflowDialog(W.QDialog):
    def __init__(self, stage, window):
        super().__init__(window)
        self._main = window
        self.stage = stage
        self.resize(720, 475)
        self.setWindowTitle(f"{stage.number:02}   {stage.title}   ·   {stage.status}")
        box = W.QVBoxLayout(self)
        title = W.QLabel(f"{stage.status}   ·   {stage.summary}")
        title.setWordWrap(True)
        box.addWidget(title)
        self.inputs = W.QTableWidget(len(stage.required_inputs), 4)
        self.inputs.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.inputs.setHorizontalHeaderLabels(["Required input", "Value", "Source", "Lock"])
        for i, key in enumerate(stage.required_inputs):
            locked = key in stage.locked
            for j, text in enumerate((key, window.controller.state[key], stage.sources[key].name,
                                      "Locked" if locked else "Open")):
                item = W.QTableWidgetItem(str(text))
                if j == 3:
                    item.setIcon(window.spec_editor._icons[locked])
                self.inputs.setItem(i, j, item)
        self.inputs.horizontalHeader().setMinimumSectionSize(82)
        self.inputs.resizeColumnsToContents()
        self.inputs.horizontalHeader().setStretchLastSection(True)
        box.addWidget(self.inputs)
        box.addWidget(W.QLabel("Failed gates and missing evidence"))
        self.issues = W.QListWidget()
        self.issues.setWordWrap(True)
        for error in stage.errors:
            item = W.QListWidgetItem(error)
            gate = error.split()[0]
            if gate in window.controller.graph.gates_by_id:
                item.setData(QtCore.Qt.UserRole, gate)
                font = item.font()
                font.setUnderline(True)
                item.setFont(font)
                item.setToolTip("Open Gate Inspector")
            self.issues.addItem(item)
        self.issues.addItems(stage.missing_evidence)
        self.issues.itemClicked.connect(self._open_gate)
        self.issues.itemActivated.connect(self._open_gate)
        box.addWidget(self.issues)
        grid = W.QGridLayout()
        box.addLayout(grid)
        self.buttons = {}
        for i, (label, callback) in enumerate(window.stage_actions(stage.number)):
            button = self.buttons[label] = W.QPushButton(label)
            button.clicked.connect(self.accept)
            button.clicked.connect(callback)
            grid.addWidget(button, i // 2, i % 2)

    def _open_gate(self, item):
        gate = item.data(QtCore.Qt.UserRole)
        if gate:
            self.accept()
            self._main.gate_inspector.select_gate(gate)
