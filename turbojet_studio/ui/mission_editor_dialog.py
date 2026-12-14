"""Mission requirements and explicit verification points."""
from PySide6 import QtWidgets as W

from ..core.mission_spec import MissionSpec, OperatingPoint
from .controller import normalize_mission


class MissionEditorDialog(W.QDialog):
    def __init__(self, mission=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Mission" if mission else "New Blank-Sheet Project")
        mission = mission or MissionSpec("New project", 800.)
        self.resize(760, 410)
        layout = W.QVBoxLayout(self)
        self.tabs = W.QTabWidget()
        layout.addWidget(self.tabs)
        page = W.QWidget()
        self.tabs.addTab(page, "Mission")
        form = W.QFormLayout(page)
        self.project_name = W.QLineEdit(mission.project_name)
        self.thrust = W.QDoubleSpinBox()
        self.thrust.setRange(20, 2000)
        self.thrust.setDecimals(6)
        self.thrust.setValue(mission.sls_thrust_target_N)
        self.fuel_type = W.QComboBox()
        self.fuel_type.addItems(["Jet-A", "Jet-A1", "JP-8", "JP-10", "Diesel", "SAF"])
        self.fuel_type.setCurrentText(mission.fuel_type)
        self.notes = W.QPlainTextEdit(mission.notes)
        form.addRow("Project name", self.project_name)
        form.addRow("SLS thrust target (N)", self.thrust)
        form.addRow("Fuel", self.fuel_type)
        form.addRow("Notes", self.notes)
        page = W.QWidget()
        self.tabs.addTab(page, "Constraints")
        form = W.QFormLayout(page)
        self.constraints = {}
        for key, label in (("od_max_m", "Outer diameter (m)"), ("length_max_m", "Length (m)"),
                           ("dry_mass_max_kg", "Dry mass (kg)")):
            value = getattr(mission, key)
            check = W.QCheckBox(label)
            check.setChecked(value is not None)
            field = W.QLineEdit("" if value is None else str(value))
            field.setPlaceholderText("Positive maximum")
            field.setEnabled(check.isChecked())
            check.toggled.connect(field.setEnabled)
            self.constraints[key] = check, field
            form.addRow(check, field)
        form.addRow(W.QLabel("Length is stored as a requirement in MissionSpec."))
        page = W.QWidget()
        self.tabs.addTab(page, "Operating Points")
        box = W.QVBoxLayout(page)
        box.addWidget(W.QLabel("Sizing uses the SLS target. Leave required thrust empty for optional checks."))
        self.points = W.QTableWidget(0, 6)
        self.points.setHorizontalHeaderLabels(["Point ID", "Altitude (m)", "Mach", "Δ ISA (K)", "Required (N)", "Role"])
        self.points.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        self.points.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        box.addWidget(self.points)
        for point in mission.operating_points:
            self.add_point(point)
        row = W.QHBoxLayout()
        for label, fn in (("Add point", lambda: self.add_point(OperatingPoint(f"Point {self.points.rowCount()+1}", role="check"))),
                          ("Remove selected", self.remove_points)):
            button = W.QPushButton(label)
            button.clicked.connect(fn)
            row.addWidget(button)
        box.addLayout(row)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def add_point(self, point):
        i = self.points.rowCount()
        self.points.insertRow(i)
        for col, value in enumerate((point.point_id, point.altitude_m, point.mach, point.delta_isa_K,
                                     point.required_thrust_N)):
            self.points.setItem(i, col, W.QTableWidgetItem("" if value is None else str(value)))
        role = W.QComboBox()
        role.addItems(["sizing", "cruise", "climb", "dash", "check"])
        role.setCurrentText(point.role)
        self.points.setCellWidget(i, 5, role)
        self.points.setCurrentCell(i, 0)

    def remove_points(self):
        for row in sorted(self.points.selectionModel().selectedRows(), key=lambda i: -i.row()):
            self.points.removeRow(row.row())

    def mission_spec(self):
        points = []
        for i in range(self.points.rowCount()):
            name, alt, mach, delta, required = [self.points.item(i, j).text().strip() for j in range(5)]
            role = self.points.cellWidget(i, 5).currentText()
            points.append(OperatingPoint(name, float(alt), float(mach), float(delta),
                                         float(required) if required else None, role))
        if sum(p.role == "sizing" for p in points) > 1:
            raise ValueError("Select at most one sizing point.")
        limits = {k: float(field.text()) if check.isChecked() else None
                  for k, (check, field) in self.constraints.items()}
        return normalize_mission(MissionSpec(self.project_name.text().strip(), self.thrust.value(),
            fuel_type=self.fuel_type.currentText(), notes=self.notes.toPlainText(),
            operating_points=tuple(points), **limits))

    def accept(self):
        try:
            self.mission_spec()
        except ValueError as exc:
            W.QMessageBox.warning(self, "Check mission requirements", str(exc))
            return
        super().accept()
