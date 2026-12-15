"""Tests for OCR ensemble helpers, title-block cleanup, callout rules and the reference benchmark."""
import os
import shutil

import pytest

from drawing_checker.ai.ocr_engine import _build_lines, _merge_words, normalize_ocr_text
from drawing_checker.ai.text_blocks import callout_blocks
from drawing_checker.ai.image_validator import validate_drawing_image
from drawing_checker.engine import load_config
from drawing_checker.extractor import parse_title_block
from drawing_checker.models import DrawingData, TextInfo
from drawing_checker.rules import run_rules


def word(text, x0, y0, x1, y1, conf=80.0):
    return {"text": text, "conf": conf, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def codes(texts, category="plate", source="image"):
    data = DrawingData(path="x", source=source, texts=texts)
    data.title_block = parse_title_block(texts)
    return [f.code for f in run_rules(data, load_config(), category)]


# ---------------------------------------------------------------- OCR helpers
def test_normalize_ocr_text_repairs_diameter_symbol():
    assert normalize_ocr_text("@.406") == "Ø.406"
    assert normalize_ocr_text("©.281 CSK") == "Ø.281 CSK"
    assert normalize_ocr_text("05.90") == "Ø5.90"
    assert normalize_ocr_text("0.406") == "0.406"        # a real number is left alone
    assert normalize_ocr_text("2005-10") == "2005-10"


def test_merge_words_keeps_the_more_confident_duplicate():
    merged = _merge_words([[word("1O20", 10, 10, 50, 20, 40)], [word("1020", 11, 10, 51, 20, 90)]])
    assert [w["text"] for w in merged] == ["1020"]


def test_build_lines_keeps_stacked_lines_separate():
    words = [word("UNLESS", 0, 0, 40, 10), word("OTHERWISE", 45, 0, 110, 10),
             word("SURFACE", 0, 12, 50, 22), word("FINISH", 55, 12, 100, 22)]
    assert [t.text for t in _build_lines(words)] == ["UNLESS OTHERWISE", "SURFACE FINISH"]


# ---------------------------------------------------------------- title block
def test_title_block_accepts_dash_separators_and_trims_neighbour_cells():
    tb = parse_title_block([TextInfo("MATERIAL \u2014 AISI 1020 NO. REQD - 4", (0, 0)),
                            TextInfo("SCALE \u2014 1 : 2 DRAWN - J. HELSEL", (0, 20))])
    assert tb["material"] == "AISI 1020" and tb["scale"] == "1:2"


def test_revision_label_text_is_not_a_revision_value():
    assert parse_title_block([TextInfo("Revision table", (0, 0))]).get("revision", "") == ""
    assert parse_title_block([TextInfo("REV: B", (0, 0))])["revision"] == "B"


# ---------------------------------------------------------------- callout rules
def block(*lines):
    """OCR-like stacked lines that belong to one callout."""
    return [TextInfo(t, (10, 10 + i * 12), bbox=(10, 10 + i * 12, 90, 20 + i * 12))
            for i, t in enumerate(lines)]


def test_multiline_cbore_callout_with_depth_is_not_flagged():
    assert "R009" not in codes(block("Ø.625 CBORE", "X .25 DEEP"))


def test_cbore_without_depth_and_csk_without_angle_are_flagged():
    assert "R009" in codes(block("Ø.625 CBORE"))
    assert "R010" in codes(block("Ø.507 CSK"))
    assert "R010" not in codes(block("Ø.507 CSK X 82\u00b0"))


def test_hole_type_labels_without_numbers_are_ignored():
    assert not {"R009", "R010"} & set(codes([TextInfo("COUNTERBORE", (0, 0)), TextInfo("COUNTERSINK", (0, 30))]))


def test_external_thread_needs_no_depth_but_internal_thread_does():
    assert "R007" not in codes([TextInfo("1.125-12 UNF-2A", (0, 0))])
    assert "R007" in codes([TextInfo(".250-20 UNC-2B", (0, 0))])
    assert "R007" not in codes([TextInfo(".250-20 UNC-2B THRU", (0, 0))])


def test_callout_blocks_do_not_merge_distant_text():
    far = [TextInfo("A", (0, 0), bbox=(0, 0, 40, 10)), TextInfo("B", (0, 200), bbox=(0, 200, 40, 210))]
    assert len(callout_blocks(far)) == 2


# ---------------------------------------------------------------- image validation gate
def test_validator_confirms_drawing_vocabulary_but_not_ordinary_prose():
    drawing = [TextInfo(t, (0, 0)) for t in (
        "Ø.625 CBORE X .25 DEEP", ".250-20 UNC-2B", "UNLESS OTHERWISE SPECIFIED TOLERANCES \u00b1.02",
        "MATERIAL - AISI 1020", "SCALE 1:2")]
    geometry = {"lines": [0] * 30, "rectangles": [0] * 3}
    assert validate_drawing_image(drawing, geometry)[0] == "likely_drawing"
    prose = [TextInfo("The software thread reads each datum and the scale of the data set grows with "
                      "the number of dimensions in the table.", (0, 0))]
    assert validate_drawing_image(prose, {})[0] != "likely_drawing"


# ---------------------------------------------------------------- reference benchmark
BENCH = os.path.join(os.path.dirname(__file__), "..", "benchmarks", "reference_drawings")


@pytest.mark.skipif(not (shutil.which("tesseract") or os.environ.get("TESSERACT_CMD")),
                    reason="Tesseract not installed")
@pytest.mark.skipif(not os.path.isdir(BENCH), reason="reference drawings not present")
def test_reference_benchmark_does_not_regress():
    """Floors sit below the measured values (text 78%, dimensions 41%, confirmed 75%) so a different
    Tesseract build does not cause false alarms; a real OCR regression falls below them."""
    pytest.importorskip("cv2")
    from drawing_checker.ai.benchmark import run_benchmark
    rows, summary = run_benchmark(BENCH)
    assert summary["mean_text_recall"] >= 0.60
    assert summary["mean_dimension_recall"] >= 0.25
    assert summary["drawings_confirmed"] >= 0.50
    assert summary["rule_expectations_met"] >= 0.80
