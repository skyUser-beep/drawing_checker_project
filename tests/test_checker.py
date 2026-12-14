"""Test core drawing extraction, validation, history, and CLI behavior."""
import os
import pytest
from drawing_checker.sample import make_sample
from drawing_checker.engine import verify, load_config
from drawing_checker.extractor import parse_title_block
from drawing_checker.models import TextInfo
from drawing_checker import cli


def codes(path, cat="bracket"):
    """Return the finding codes produced for a temporary drawing."""
    return {f.code for f in verify(str(path), cat, load_config())[1]}


def test_bad_drawing_flags_errors(tmp_path):
    """A sample with deliberate omissions should trigger core checks."""
    p = tmp_path / "bad.dxf"; make_sample(str(p), good=False)
    assert {"R001", "G001", "G002"} <= codes(p)


def test_good_drawing_has_no_errors(tmp_path):
    """A complete sample should not contain ERROR-severity findings."""
    p = tmp_path / "good.dxf"; make_sample(str(p), good=True)
    findings = verify(str(p), "bracket", load_config())[1]
    assert not [f for f in findings if f.severity == "ERROR"], findings


def test_title_block_aliases_and_neighbour_cells():
    """Common title-block labels and separated values should be normalized."""
    texts = [TextInfo("MATL:", (0, 0)), TextInfo("Aluminium 6061", (30, 0)),
             TextInfo("DWG #: A-100", (0, -10)), TextInfo("REV: B", (0, -20))]
    tb = parse_title_block(texts)
    assert tb["material"] == "Aluminium 6061" and tb["drawing_no"] == "A-100" and tb["revision"] == "B"


def test_unsupported_and_missing_file(tmp_path):
    """Unsupported extensions, invalid content, and missing paths fail clearly."""
    with pytest.raises(ValueError):
        verify(str(tmp_path / "x.txt"), "default", load_config())
    with pytest.raises(ValueError):
        (tmp_path / "x.txt").write_text("hi"); verify(str(tmp_path / "x.txt"), "default", load_config())
    with pytest.raises(FileNotFoundError):
        verify(str(tmp_path / "nope.dxf"), "default", load_config())


def test_history_comparison(tmp_path):
    """Approved reference drawings should produce a changed-hole suggestion."""
    from drawing_checker.history import HistoryDB
    from drawing_checker.extractor import extract
    db = str(tmp_path / "h.db")
    for i in range(1, 5):
        p = tmp_path / f"a{i}.dxf"; make_sample(str(p), good=True, hole=10)
        HistoryDB(db).add(f"BRK-{i}", "bracket", extract(str(p)))
    new = tmp_path / "new.dxf"; make_sample(str(new), good=True, hole=12)
    fs = verify(str(new), "bracket", load_config(), db)[1]
    assert "H001" in {f.code for f in fs}


def test_batch_and_cli_errors(tmp_path, capsys):
    """Batch mode writes reports and a missing input gives a CLI error."""
    folder = tmp_path / "in"; folder.mkdir()
    make_sample(str(folder / "a.dxf"), good=True); make_sample(str(folder / "b.dxf"), good=False)
    out = tmp_path / "out"
    cli.main(["batch", str(folder), "--category", "bracket", "--out-dir", str(out)])
    assert (out / "summary.csv").exists() and (out / "b.html").exists() and (out / "b.json").exists()
    with pytest.raises(SystemExit) as e:
        cli.main(["check", str(tmp_path / "missing.dxf")])
    assert "File not found" in str(e.value)


def test_pdf_input(tmp_path):
    """PDF text extraction feeds the shared title-block and annotation checks."""
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((50, 80), "MATERIAL: Steel\nDRG NO: P-1\nREV: A\nSCALE: 1:1\nUNITS: mm\nM8 thread")
    pdf = tmp_path / "d.pdf"; doc.save(str(pdf))
    data, fs, _ = verify(str(pdf), "default", load_config())
    c = {f.code for f in fs}
    assert data.title_block["material"] == "Steel" and "R007" in c and "X001" in c and "R001" not in c


def test_dwg_without_converter_gives_clear_error(tmp_path, monkeypatch):
    """DWG input reports the missing optional ODA converter."""
    monkeypatch.setattr("drawing_checker.converters.find_oda", lambda: None)
    (tmp_path / "x.dwg").write_bytes(b"AC1032")
    with pytest.raises(Exception) as e:
        verify(str(tmp_path / "x.dwg"), "default", load_config())
    assert "ODA" in str(e.value)
