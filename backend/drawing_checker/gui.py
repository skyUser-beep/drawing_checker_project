"""Desktop drawing-review application built with PySide6."""
import base64, os, sys
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QAction, QColor, QPainter, QPixmap, QBrush, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import (QApplication, QMainWindow, QFileDialog, QComboBox, QGraphicsScene, QGraphicsView,
                               QTableWidget, QTableWidgetItem, QSplitter, QTextEdit, QWidget, QVBoxLayout,
                               QHBoxLayout, QPushButton, QLabel, QMessageBox, QInputDialog, QHeaderView,
                               QAbstractItemView)
from .engine import IMAGE_EXTS, load_config, verify
from .report import render_svg, build_html
from .history import HistoryDB
from .review import ReviewStore
from .check_outcomes import collect_check_outcomes, save_check_outcomes
from .ai.dimension_parser import REVIEW_CONFIDENCE

SEV_COLOR = {"ERROR": "#d93025", "WARNING": "#e8a200", "SUGGESTION": "#1a73e8"}
CATEGORIES = ["bracket", "plate", "shaft", "gear", "frame", "default"]


class Viewer(QGraphicsView):
    """Graphics view that displays vector DXF previews or raster image previews."""

    def __init__(self):
        """Create a pannable, zoomable graphics scene."""
        super().__init__()
        self._scene = QGraphicsScene(self)      # keep a Python reference, or Qt may drop it
        self.setScene(self._scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QBrush(QColor("#f3f3f3")))
        self._renderer = None
        self._zoomed = False

    def show_svg(self, svg: str):
        """Display an SVG drawing preview and fit it to the viewport."""
        self._scene.clear(); self._zoomed = False
        self._renderer = QSvgRenderer(svg.encode("utf-8"))
        item = QGraphicsSvgItem(); item.setSharedRenderer(self._renderer)
        self._scene.addItem(item)
        self.fitInView(item, Qt.KeepAspectRatio)

    def show_png_b64(self, b64, data=None):
        """Display a base64 PNG and draw detected OCR/model boxes when supplied."""
        self._scene.clear()
        pm = QPixmap(); pm.loadFromData(base64.b64decode(b64))
        if data and data.image_size and data.preview_size:
            sx = pm.width() / data.image_size[0]
            sy = pm.height() / data.image_size[1]
            # AI boxes use source-image coordinates; scale them to the preview
            # pixmap so detections remain aligned with downsampled previews.
            painter = QPainter(pm)
            for prediction in data.dimension_predictions:
                if not prediction.bbox:
                    continue
                x0, y0, x1, y1 = prediction.bbox
                color = QColor(
                    "#d93025" if prediction.needs_review
                    or prediction.confidence is None
                    or prediction.confidence < REVIEW_CONFIDENCE else "#188038"
                )
                painter.setPen(QPen(color, 2))
                painter.drawRect(QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy))
            for prediction in data.symbol_predictions:
                x0, y0, x1, y1 = prediction["bbox"]
                painter.setPen(QPen(QColor("#7f56d9"), 2))
                painter.drawRect(QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy))
            painter.end()
        self._scene.addPixmap(pm)
        self.fitInView(self._scene.itemsBoundingRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, e):
        """Keep the original fit-to-view behavior until the user zooms manually."""
        super().resizeEvent(e)
        if self._scene.items() and not self._zoomed:
            self.fitInView(self._scene.itemsBoundingRect(), Qt.KeepAspectRatio)

    def wheelEvent(self, e):
        """Zoom the drawing around the graphics view using the mouse wheel."""
        self._zoomed = True
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)


class MainWindow(QMainWindow):
    """Main desktop window for verification, finding review, and sign-off."""

    def __init__(self, data_dir="data"):
        """Build the UI and open the local history/review databases."""
        super().__init__()
        os.makedirs(data_dir, exist_ok=True)
        self.data_dir = data_dir
        self.cfg = load_config()
        self.hist_path = os.path.join(data_dir, "history.db")
        self.store = ReviewStore(os.path.join(data_dir, "reviews.db"))
        self.path = None; self.data = None; self.findings = []; self.n_refs = 0
        self.check_outcomes = None
        self.setWindowTitle("Drawing Checker")
        self.resize(1300, 800)

        self.viewer = Viewer()
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Severity", "Code", "Finding", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.on_select)
        self.detail = QTextEdit(); self.detail.setReadOnly(True); self.detail.setMaximumHeight(130)

        btns = QHBoxLayout()
        for label, status in (("Accept", "accepted"), ("Reject", "rejected"), ("Corrected", "corrected"),
                              ("Not applicable", "not_applicable"), ("Reopen", "open")):
            b = QPushButton(label); b.clicked.connect(lambda _=False, s=status: self.set_status(s)); btns.addWidget(b)
        right = QWidget(); rl = QVBoxLayout(right)
        self.summary = QLabel("Open a drawing and press Run.")
        rl.addWidget(self.summary); rl.addWidget(self.table); rl.addWidget(self.detail); rl.addLayout(btns)
        split = QSplitter(); split.addWidget(self.viewer); split.addWidget(right)
        split.setStretchFactor(0, 3); split.setStretchFactor(1, 2)
        split.setSizes([800, 500]); self.viewer.setMinimumWidth(450)
        self.setCentralWidget(split)

        tb = self.addToolBar("main")
        self.cat = QComboBox(); self.cat.addItems(CATEGORIES); self.cat.setCurrentText("default")
        tb.addWidget(QLabel(" Category: ")); tb.addWidget(self.cat)
        self.image_kind = QComboBox()
        self.image_kind.addItem("2D drawing", "drawing")
        self.image_kind.addItem(
            "CAD inspection (manual review)", "cad_inspection"
        )
        tb.addWidget(QLabel(" Image workflow: ")); tb.addWidget(self.image_kind)
        self.use_hist = QComboBox(); self.use_hist.addItems(["Use history", "No history"])
        tb.addWidget(self.use_hist)
        for text, fn in (("Open drawing", self.open_file), ("Run", self.run),
                         ("Export HTML report", self.export_html), ("Add to approved DB", self.add_approved),
                         ("Sign off", self.sign_off)):
            a = QAction(text, self); a.triggered.connect(fn); tb.addAction(a)

    def open_file(self):
        """Show a file picker and load the selected supported drawing."""
        p, _ = QFileDialog.getOpenFileName(self, "Open drawing", "", "Drawings (*.dxf *.dwg *.pdf *.jpg *.jpeg *.png *.tif *.tiff *.bmp)")
        if p:
            self.load(p)

    def load(self, path, category=None):
        """Select a file/category and immediately run verification."""
        self.path = path
        if category:
            self.cat.setCurrentText(category)
        self.run()

    def run(self):
        """Run the shared engine and refresh preview, finding table, and summary."""
        if not self.path:
            return self.open_file()
        try:
            db = self.hist_path if self.use_hist.currentIndex() == 0 and os.path.isfile(self.hist_path) else None
            image_kind = (
                self.image_kind.currentData()
                if os.path.splitext(self.path)[1].lower() in IMAGE_EXTS
                else "drawing"
            )
            with collect_check_outcomes() as outcome_collector:
                self.data, self.findings, self.n_refs = verify(
                    self.path,
                    self.cat.currentText(),
                    self.cfg,
                    db,
                    image_kind=image_kind,
                )
        except Exception as e:
            QMessageBox.critical(self, "Verification failed", str(e)); return
        self.store.apply_remembered(os.path.basename(self.path), self.findings)
        self.check_outcomes = outcome_collector.build(
            self.data, self.findings, self.cfg, self.cat.currentText()
        )
        if self.data.source == "image" and self.findings and self.findings[0].code == "IMG001":
            QMessageBox.warning(
                self,
                "Image screening",
                self.findings[0].message,
            )
        self.refresh_table(); self.draw(None)
        self.setWindowTitle(f"Drawing Checker - {os.path.basename(self.path)}")

    def draw(self, highlight):
        """Render the current drawing in the viewer, selecting SVG or raster mode."""
        if self.data.source in ("pdf", "image") and self.data.preview_png_b64:
            self.viewer.show_png_b64(self.data.preview_png_b64, self.data)
        elif self.data.dxf_path:
            self.viewer.show_svg(render_svg(self.data.dxf_path, self.findings, highlight, standalone=True))

    def refresh_table(self):
        """Populate finding rows and summarize open severity counts."""
        self.table.setRowCount(len(self.findings))
        for i, f in enumerate(self.findings):
            vals = [f.severity, f.code, f.title, f.status.replace("_", " ")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 0:
                    it.setForeground(QColor(SEV_COLOR[f.severity]))
                self.table.setItem(i, c, it)
        cnt = lambda s: sum(f.severity == s and f.status == "open" for f in self.findings)
        self.summary.setText(f"{cnt('ERROR')} open errors | {cnt('WARNING')} open warnings | "
                             f"{cnt('SUGGESTION')} open suggestions | {self.n_refs} similar approved refs")

    def current(self):
        """Return the selected finding index, or ``None`` when no row is selected."""
        r = self.table.currentRow()
        return r if 0 <= r < len(self.findings) else None

    def on_select(self):
        """Show a finding's explanation and focus its CAD marker when available."""
        i = self.current()
        if i is None:
            return
        f = self.findings[i]
        ev = f"<br><i>{f.evidence}</i>" if f.evidence else ""
        self.detail.setHtml(f"<b>[{f.severity}] {f.code} - {f.title}</b><br>{f.message}{ev}")
        if self.data and self.data.source == "dxf":
            self.draw(i)

    def set_status(self, status):
        """Record a review decision; corrected predictions request an engineer note."""
        i = self.current()
        if i is None:
            return
        if status == "corrected":
            note, ok = QInputDialog.getText(
                self, "Correct prediction", "Corrected reading or symbol:"
            )
            if not ok or not note.strip():
                return
            self.findings[i].note = note.strip()
        self.findings[i].status = status
        if status == "not_applicable":
            self.store.remember(os.path.basename(self.path), self.findings[i])
        self.refresh_table(); self.table.selectRow(i)

    def export_html(self):
        """Ask for an output path and write the current report as HTML."""
        if not self.data:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save report", "report.html", "HTML (*.html)")
        if out:
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(build_html(
                    self.data,
                    self.findings,
                    self.n_refs,
                    self.cat.currentText(),
                    check_outcomes=self.check_outcomes,
                ))

    def add_approved(self):
        """Add a reviewed DXF-derived drawing to the approved-history database."""
        if not self.data or self.data.source != "dxf":
            QMessageBox.information(self, "Not available", "Only DXF/DWG drawings can be added to history."); return
        did, ok = QInputDialog.getText(self, "Approved drawing", "Drawing ID (e.g. BRK-001):")
        if ok and did.strip():
            HistoryDB(self.hist_path).add(did.strip(), self.cat.currentText(), self.data, cfg=self.cfg)
            QMessageBox.information(self, "Saved", f"{did} added to approved history.")

    def sign_off(self):
        """Persist the run and record sign-off after every finding is reviewed."""
        if not self.data:
            return
        if self.data.source == "image" and not any(
            note.startswith("Image validation: likely_drawing")
            for note in self.data.notes
        ):
            if self.data.image_kind == "cad_inspection":
                message = (
                    "CAD inspection images require their dedicated manual review "
                    "workflow; 2D drawing sign-off is not available."
                )
                QMessageBox.warning(self, "Separate review required", message)
                return
            message = (
                self.findings[0].message
                if self.findings else
                "Image validation is not confirmed. Manual review is required."
            )
            QMessageBox.warning(self, "Cannot sign off", message); return
        unresolved = [f for f in self.findings if f.status == "open"]
        if unresolved:
            counts = {
                severity: sum(f.severity == severity for f in unresolved)
                for severity in ("ERROR", "WARNING", "SUGGESTION")
            }
            QMessageBox.warning(
                self,
                "Cannot sign off",
                f"Review all {len(unresolved)} open finding(s) first "
                f"({counts['ERROR']} errors, {counts['WARNING']} warnings, "
                f"{counts['SUGGESTION']} suggestions).",
            )
            return
        name, ok = QInputDialog.getText(self, "Sign off", "Engineer name:")
        if ok and name.strip():
            rid = self.store.save_run(
                os.path.basename(self.path),
                self.cat.currentText(),
                self.findings,
                self.path,
                image_kind=self.data.image_kind,
            )
            if self.check_outcomes is not None:
                save_check_outcomes(self.data_dir, rid, self.check_outcomes)
            self.store.sign_off(rid, name)
            QMessageBox.information(self, "Signed off", f"Recorded sign-off by {name.strip()}.")


def run_gui():
    """Create the Qt application and show the main drawing-review window."""
    app = QApplication(sys.argv)
    w = MainWindow(); w.show()
    sys.exit(app.exec())
