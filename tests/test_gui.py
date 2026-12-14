"""Offscreen desktop smoke test for loading and reviewing a DXF drawing."""
import os
import pytest
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from drawing_checker.sample import make_sample


def test_gui_loads_and_reviews(tmp_path):
    """The desktop window should display findings and accept review decisions."""
    app = QApplication.instance() or QApplication([])
    from drawing_checker.gui import MainWindow
    p = tmp_path / "bad.dxf"; make_sample(str(p), good=False)
    w = MainWindow(str(tmp_path / "data"))
    w.load(str(p), "bracket")
    assert w.table.rowCount() >= 5 and "open errors" in w.summary.text()
    w.table.selectRow(0)
    w.set_status("not_applicable")
    assert w.findings[0].status == "not_applicable"
