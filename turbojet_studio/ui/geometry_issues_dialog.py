"""Full validation report, shared by the drawing and 3D preview."""
from PySide6 import QtWidgets as W
from ..geometry import is_blank, parametric_provider


class GeometryIssuesDialog(W.QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Geometry Issues")
        self.resize(690, 410)
        box = W.QVBoxLayout(self)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        box.addWidget(self.details)
        if not is_blank(state):
            self.details.setPlainText("Legacy STL preview. Parametric validation requires a blank-sheet project.")
            return
        try:
            assembly = parametric_provider.get(state)
        except (ValueError, RuntimeError, ArithmeticError, KeyError) as exc:
            self.details.setPlainText(f"PREVIEW ONLY\n{exc}")
            return
        report = assembly.validation
        axial = [w for w in report.interference_warnings if w.startswith("rear bearing / rotor")]
        radial = [w for w in report.interference_warnings if w not in axial]
        lines = ["PREVIEW ONLY" if report.is_preview_only else "Preview",
                 f"geometry_sha256  {assembly.geometry_sha256}",
                 f"Watertight 2-manifold  {report.watertight_2manifold}"]
        for label, values in (("Blocking reasons", report.blocking_reasons),
                              ("Radial interference", radial), ("Axial interference", axial),
                              ("Local intersections", report.local_intersections)):
            lines.extend(["", label, *(values or ("—",))])
        self.details.setPlainText("\n".join(lines))
