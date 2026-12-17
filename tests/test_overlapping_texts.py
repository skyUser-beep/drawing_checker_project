
from drawing_checker.models import DrawingData, TextInfo
from drawing_checker.geometry import _find_overlapping_texts


def get_overlaps(texts, source="image"):
    data = DrawingData(
        path="overlapping_texts.png",
        source=source,
        texts=texts,
    )
    return _find_overlapping_texts(data, {"match_tolerance": 0.01})


def test_substantially_overlapping_boxes_are_detected():
    texts = [
        TextInfo("DIMENSION 10", (10, 10), bbox=(10, 10, 50, 30)),
        TextInfo("DIMENSION 20", (20, 15), bbox=(20, 15, 60, 35)),
    ]
    assert len(get_overlaps(texts)) == 1


def test_boxes_that_only_touch_are_ignored():
    texts = [
        TextInfo("FIRST", (10, 10), bbox=(10, 10, 30, 20)),
        TextInfo("SECOND", (30, 10), bbox=(30, 10, 50, 20)),
    ]
    assert not get_overlaps(texts)


def test_non_overlapping_boxes_are_ignored():
    texts = [
        TextInfo("FIRST", (10, 10), bbox=(10, 10, 30, 20)),
        TextInfo("SECOND", (40, 10), bbox=(40, 10, 60, 20)),
    ]
    assert not get_overlaps(texts)


def test_text_without_bbox_is_ignored():
    texts = [
        TextInfo("FIRST", (10, 10)),
        TextInfo("SECOND", (10, 10), bbox=(10, 10, 30, 20)),
    ]
    assert not get_overlaps(texts)


def test_invalid_bbox_is_ignored():
    texts = [
        TextInfo("FIRST", (10, 10), bbox=(10, 10, 10, 20)),
        TextInfo("SECOND", (10, 10), bbox=(10, 10, 30, 20)),
    ]
    assert not get_overlaps(texts)


def test_pdf_text_is_not_compared_yet():
    texts = [
        TextInfo("FIRST", (10, 10), bbox=(10, 10, 50, 30)),
        TextInfo("SECOND", (20, 15), bbox=(20, 15, 60, 35)),
    ]
    assert not get_overlaps(texts, source="pdf")
