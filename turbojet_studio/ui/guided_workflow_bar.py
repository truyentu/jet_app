"""Compact navigation. Expensive mesh checks run only on explicit review."""
from PySide6 import QtCore, QtWidgets
from ..workflow.workflow_engine import STAGES


class GuidedWorkflowBar(QtWidgets.QWidget):
    selected = QtCore.Signal(int)

    def __init__(self,parent):
        super().__init__(parent)
        self.setFixedHeight(26)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(3)
        self.buttons = []
        for n,(name,_,_) in enumerate(STAGES,1):
            button = QtWidgets.QToolButton(self)
            button.setText(f"{n:02}")
            button.setAccessibleName(name)
            button.setFixedSize(32,24)
            button.clicked.connect(lambda checked=False,index=n:self.selected.emit(index))
            row.addWidget(button)
            self.buttons.append(button)
        self.hint = QtWidgets.QLabel(self)
        self.hint.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred)
        row.addWidget(self.hint,1)

    def refresh(self,stages):
        current = next((s for s in stages if not s.exit_criteria_met),stages[-1])
        for button,s in zip(self.buttons,stages):
            button.setToolTip(f"{s.title} · {s.status}\n{s.next_action}")
            color = "#178463" if s.exit_criteria_met else "#d97706" if s==current else "#8291a8"
            button.setStyleSheet(f"QToolButton {{border:0; border-bottom:3px solid {color}; padding:0px;}}")
        self.hint.setText(f"{current.number:02}/12  {current.title}  ·  {current.next_action}")
        self.hint.setToolTip("\n".join(current.errors+current.missing_evidence))

    def show_stage(self, stage):
        from .guided_workflow_dialog import GuidedWorkflowDialog
        dlg = GuidedWorkflowDialog(stage, self.window())
        dlg.exec()
        dlg.deleteLater()
