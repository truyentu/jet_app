"""On-demand dispatch history, bench evidence and manufacturing decisions."""
from PySide6 import QtWidgets as W
from ..manufacturing import ReleaseBlockedError


class JobHistoryDialog(W.QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Job History · Remote v2.0")
        self.resize(810, 330)
        box = W.QVBoxLayout(self)
        jobs = list(controller.v2_job_history())
        self.table = W.QTableWidget(len(jobs), 5)
        self.table.setHorizontalHeaderLabels(["Status", "Job ID", "Engineer", "File", "SHA-256"])
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        for i, (job, status) in enumerate(jobs):
            for j, value in enumerate((status, job.identity.job_id, job.engineer_id,
                                       str(job.output_zip_path), job.bundle_sha256)):
                item = W.QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(i, j, item)
        self.table.resizeColumnsToContents()
        box.addWidget(self.table)
        if not jobs:
            box.addWidget(W.QLabel("No V2 dispatch receipts for this project."))


class QualificationEvidenceDialog(W.QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("MRR & Qualification Evidence")
        form = W.QFormLayout(self)
        form.addRow(W.QLabel("Attach a bench report JSON with a record for each verified item."))
        form.addRow(W.QLabel('Each record requires “passed” (boolean) and “reference” (report ID or path).'))
        for key in ("inherent_strain_cantilever_calibrated", "qa_ngv_coldflow_bench_verified",
                    "qa_open_combustor_lightoff_verified"):
            form.addRow(key, W.QLabel("Recorded" if controller.state[key] else "Missing"))
        self.path = W.QLineEdit()
        browse = W.QPushButton("Attach JSON...")
        browse.clicked.connect(self._browse)
        form.addRow(browse, self.path)
        self.engineer = W.QLineEdit()
        form.addRow("Engineer ID", self.engineer)
        self.request = W.QCheckBox("Request MRR freeze with all three records")
        self.signed = W.QCheckBox("I sign and attest to the attached bench evidence")
        form.addRow(self.request)
        form.addRow(self.signed)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _browse(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Bench evidence", "", "JSON (*.json)")
        if path:
            self.path.setText(path)

    def accept(self):
        try:
            self.controller.record_qualification_evidence(self.path.text(), engineer_id=self.engineer.text(),
                signed=self.signed.isChecked(), request_freeze=self.request.isChecked())
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            W.QMessageBox.warning(self, "Qualification blocked", str(exc))
            return
        super().accept()


class ReleaseReviewDialog(W.QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Manufacturing Release Review")
        self.resize(755, 475)
        self.mode = None
        box = W.QVBoxLayout(self)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        try:
            review = controller.manufacturing_review()
        except (ReleaseBlockedError, ValueError, RuntimeError) as exc:
            review = None
            self.blockers = getattr(exc, "blockers", (str(exc),))
        else:
            self.blockers = review.blockers
        summary = [f"{len(self.blockers)} release blockers" if self.blockers else "Ready for release"]
        if review:
            summary.extend([f"{len(review.bom)} BOM rows", "Manufacturing geometry SHA-256",
                            review.chain.manufacturing.geometry_sha256, str(review.gdt["checks"])])
        self.details.setPlainText("\n".join([*summary, "", *self.blockers]))
        box.addWidget(self.details)
        row = W.QHBoxLayout()
        self.draft = W.QPushButton("Export Draft...")
        self.release = W.QPushButton("Manufacturing Release Package...")
        self.draft.setEnabled(review is not None)
        self.release.setEnabled(review is not None and not self.blockers)
        self.draft.clicked.connect(lambda: self.choose("draft"))
        self.release.clicked.connect(lambda: self.choose("release"))
        row.addWidget(self.draft)
        row.addWidget(self.release)
        box.addLayout(row)

    def choose(self, mode):
        if mode == "release" and self.blockers:
            return
        self.mode = mode
        self.accept()
