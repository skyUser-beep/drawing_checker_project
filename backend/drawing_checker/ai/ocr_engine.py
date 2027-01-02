"""Run local Tesseract OCR and retain text positions and confidence.

Engineering drawings mix tiny italic numbers, symbols and long lines, so a single OCR setting
cannot read every drawing. ``recognize_text`` therefore runs several complementary passes
(different scale / binarization / page-segmentation mode), merges the recognised words, and
rebuilds text lines from word geometry. Tuned and measured with ``drawing_checker.ai.benchmark``.

Environment switches:
    DC_OCR_STRATEGY = ensemble (default) | fast   ("fast" = the original single pass)
    DC_OCR_PASSES   = "1:none:11,1:otsu:12,3:adapt:11"   (scale:binarize:psm, comma separated)
    DC_OCR_REGIONS  = auto (default: images <= 500 px only) | on | off   (blob-level number pass)
"""

import os
import re
import shutil

from .preprocessing import prepare_for_ocr, variant_image
from .text_regions import recognize_regions
from ..models import TextInfo

OCR_HELP = (
    "Image OCR needs Tesseract. Install it locally (Windows: "
    "winget install -e --id UB-Mannheim.TesseractOCR), then install "
    "pytesseract and Pillow. Set TESSERACT_CMD if it is not on PATH."
)

# (scale, binarize, psm). Native-scale passes preserve sparse layouts; the adaptive passes
# provide larger views of small glyphs while keeping the maximum OCR image bounded.
DEFAULT_PASSES = (
    (1.0, None, 11),
    (1.0, "otsu", 12),
    (3.0, "adapt", 11),
    (3.0, "adapt", 3),
    (4.0, "adapt", 11),
)
_MIN_WORD_CONFIDENCE = 25.0

# Text-only glyph repairs; '@' is handled separately and needs visible slash evidence.
_DIAMETER_MISREAD = re.compile(r"(?<![\w.])[Â©Â®Î˜Î¸âŠ˜âˆ…](?=\s?\.?\d)")
# A leading zero can be a diameter-symbol misread; the parser marks the repair for review.
_ZERO_FOR_DIAMETER = re.compile(r"(?<![\w.])0(?=[1-9]\d*\.\d)")
# "B.406": a letter glued to a decimal point is the diameter symbol, not a part code.
_B_FOR_DIAMETER = re.compile(r"(?<![\w.])B(?=\.\d)")
# Older normalized values may already contain the mojibake form of the diameter symbol.
_LEGACY_DIAMETER = re.compile(r"(?<![\w.])\u00C3(?:\u02DC|\u00B8)(?=\s?\.?\d)")
# ".250-20 UNC-2B" read as "-250-20 UNC-2B": the decimal point became a dash.
_DASH_FOR_POINT = re.compile(r"(?<![\w.])[-\u2013]\s?(?=\d{3}-\d{2}\s*UN[CF])", re.IGNORECASE)


def _tesseract():
    """Find the local Tesseract executable and return its Python wrapper."""
    try:
        import pytesseract
        from pytesseract import Output
        from PIL import Image  # noqa: F401 - confirms Pillow is available with the OCR stack.
    except ImportError as exc:
        raise RuntimeError(OCR_HELP) from exc

    exe = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not exe:
        for candidate in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if os.path.isfile(candidate):
                exe = candidate
                break
    if not exe:
        raise RuntimeError(OCR_HELP)
    pytesseract.pytesseract.tesseract_cmd = exe
    return pytesseract, Output


def normalize_ocr_text(text):
    """Repair systematic OCR misreads without changing real content."""
    diameter = "\u00D8"
    text = _LEGACY_DIAMETER.sub(diameter, text)
    text = _ZERO_FOR_DIAMETER.sub(diameter, _DIAMETER_MISREAD.sub(diameter, text))
    text = _DASH_FOR_POINT.sub(".", _B_FOR_DIAMETER.sub(diameter, text))
    text = re.sub(r"(?<![\w.])\.\s+(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)\s+\.(?=\s*\d)", ".", text)
    text = re.sub(r"(?<=\d)\.\s+(?=\d)", ".", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _has_diameter_slash(image, word):
    """Require a visible diagonal stroke through a circle before normalizing OCR '@'."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return False

    text = word["text"]
    match = re.match(r"^(?P<prefix>\d+\s*[Xx]\s*)?@", text)
    if not match:
        return False

    x0, y0, x1, y1 = (float(word[key]) for key in ("x0", "y0", "x1", "y1"))
    height = max(1.0, y1 - y0)
    prefix_width = len(match.group("prefix") or "") * height * 0.65
    left = max(0, int(x0 + prefix_width))
    right = min(image.width, int(left + max(height * 1.35, (x1 - x0) / max(1, len(text)) * 1.5)))
    top, bottom = max(0, int(y0)), min(image.height, int(y1))
    if right <= left or bottom <= top:
        return False

    crop = image.convert("L").crop((left, top, right, bottom))
    if min(crop.size) < 3:
        return False
    scale = min(10.0, max(4.0, 84.0 / min(crop.size)))
    resized = crop.resize(
        (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
    )
    gray = np.asarray(resized)
    ink = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
    )[1]
    edges = cv2.Canny(ink, 40, 120)
    min_side = min(edges.shape)
    segments = cv2.HoughLinesP(
        edges,
        1,
        3.141592653589793 / 180,
        threshold=max(8, round(min_side * 0.08)),
        minLineLength=max(12, round(min_side * 0.16)),
        maxLineGap=max(3, round(min_side * 0.1)),
    )
    if segments is None:
        return False

    center_x, center_y = edges.shape[1] / 2, edges.shape[0] / 2
    for x0, y0, x1, y1 in segments.reshape(-1, 4):
        dx, dy = x1 - x0, y1 - y0
        length = float(np.hypot(dx, dy))
        angle = abs(float(np.degrees(np.arctan2(dy, dx))))
        if length < min_side * 0.16 or not 25 <= angle <= 65:
            continue
        fraction = max(
            0.0,
            min(1.0, ((center_x - x0) * dx + (center_y - y0) * dy) / (dx * dx + dy * dy)),
        )
        distance = float(np.hypot(center_x - x0 - fraction * dx, center_y - y0 - fraction * dy))
        if distance <= min_side * 0.2:
            return True
    return False


def _line_word_texts(group, image):
    """Normalize only visually supported diameter glyphs; leave raw OCR untouched."""
    normalized = []
    for index, word in enumerate(group):
        raw = word["text"]
        match = re.match(r"^(?P<prefix>\d+\s*[Xx]\s*)?@", raw)
        if match:
            suffix = raw[match.end():]
            followed_by_value = bool(re.match(r"\s*\.?\d", suffix))
            if not followed_by_value and index + 1 < len(group):
                following = group[index + 1]
                height = max(1.0, word["y1"] - word["y0"])
                gap = following["x0"] - word["x1"]
                followed_by_value = (
                    gap <= height * 1.5
                    and bool(re.match(r"\s*\.?\d", following["text"]))
                )
            if followed_by_value and image is not None and _has_diameter_slash(image, word):
                raw = raw[:match.end() - 1] + "\u00D8" + suffix
        normalized.append(raw)
    return normalized


def _passes():
    """Return the configured (scale, binarize, psm) passes."""
    raw = os.environ.get("DC_OCR_PASSES", "").strip()
    if not raw:
        return DEFAULT_PASSES
    passes = []
    for item in raw.split(","):
        scale, binarize, psm = item.strip().split(":")
        passes.append((float(scale), None if binarize.lower() == "none" else binarize, int(psm)))
    return tuple(passes)


def _recognize_single(image, min_side, max_side):
    """Original behaviour: one upscaled page-segmentation-6 pass (``strategy='fast'``)."""
    pytesseract, output = _tesseract()
    processed, scale = prepare_for_ocr(image, min_side=min_side, max_side=max_side)
    result = pytesseract.image_to_data(
        processed, config="--oem 3 --psm 6", output_type=output.DICT
    )
    lines = {}
    for i, raw_text in enumerate(result["text"]):
        text = raw_text.strip()
        try:
            confidence = float(result["conf"][i])
        except (ValueError, TypeError):
            continue
        if not text or confidence <= 0:
            continue
        key = (result["block_num"][i], result["par_num"][i], result["line_num"][i])
        # Tesseract reports coordinates on the resized image. Undo that scale
        # so previews and geometry continue to use original-image pixels.
        left = result["left"][i] / scale
        top = result["top"][i] / scale
        right = (result["left"][i] + result["width"][i]) / scale
        bottom = (result["top"][i] + result["height"][i]) / scale
        line = lines.setdefault(
            key,
            {"words": [], "confidences": [], "left": left, "top": top,
             "right": right, "bottom": bottom},
        )
        line["words"].append({
            "text": text,
            "x0": left,
            "y0": top,
            "x1": right,
            "y1": bottom,
        })
        line["confidences"].append(confidence)
        line["left"] = min(line["left"], left)
        line["top"] = min(line["top"], top)
        line["right"] = max(line["right"], right)
        line["bottom"] = max(line["bottom"], bottom)

    recognized = []
    for line in lines.values():
        words = sorted(line["words"], key=lambda word: word["x0"])
        raw_text = " ".join(word["text"] for word in words)
        text = normalize_ocr_text(" ".join(_line_word_texts(words, image)))
        if text:
            confidence = min(line["confidences"]) / 100
            recognized.append(
                TextInfo(
                    text=text,
                    pos=(line["left"], line["top"]),
                    confidence=max(0.0, min(1.0, confidence)),
                    bbox=(line["left"], line["top"], line["right"], line["bottom"]),
                    raw_text=raw_text,
                )
            )
    return recognized


def _collect_words(image, scale, binarize, psm, pytesseract, output):
    """One OCR pass -> words as dicts in original-image pixel coordinates."""
    processed, scale, pad = variant_image(image, scale, binarize)
    data = pytesseract.image_to_data(
        processed, config=f"--oem 3 --psm {psm}", output_type=output.DICT
    )
    words = []
    for i, raw in enumerate(data["text"]):
        text = raw.strip()
        try:
            conf = float(data["conf"][i])
        except (ValueError, TypeError):
            continue
        if not text or conf < _MIN_WORD_CONFIDENCE:
            continue
        x0 = (data["left"][i] - pad) / scale
        y0 = (data["top"][i] - pad) / scale
        words.append({"text": text, "conf": conf, "x0": x0, "y0": y0,
                      "x1": x0 + data["width"][i] / scale, "y1": y0 + data["height"][i] / scale})
    return words


def _overlap(a, b):
    """Intersection area divided by the smaller box area."""
    iw = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
    ih = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
    if iw <= 0 or ih <= 0:
        return 0.0
    small = min((a["x1"] - a["x0"]) * (a["y1"] - a["y0"]), (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    return (iw * ih) / small if small > 0 else 0.0


def _merge_words(passes_words):
    """Union words from several passes; for overlapping boxes keep the more confident reading."""
    merged = []
    for words in passes_words:
        for word in words:
            for index, kept in enumerate(merged):
                if _overlap(word, kept) > 0.5:
                    if word["conf"] > kept["conf"]:
                        merged[index] = word
                    break
            else:
                merged.append(word)
    return merged


def _median_height(words):
    """Median word height: robust against one oversized noise box."""
    heights = sorted(w["y1"] - w["y0"] for w in words)
    return max(1.0, heights[len(heights) // 2])


def _build_lines(words, image=None):
    """Group words into text lines by row position and horizontal gap."""
    if not words:
        return []
    words = sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2)
    rows, current = [], [words[0]]
    for word in words[1:]:
        height = _median_height(current + [word])
        centre = sum((w["y0"] + w["y1"]) / 2 for w in current) / len(current)
        # Words of one line share a baseline; adjacent lines are about one text height apart.
        if abs((word["y0"] + word["y1"]) / 2 - centre) <= 0.4 * height:
            current.append(word)
        else:
            rows.append(current)
            current = [word]
    rows.append(current)

    lines = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        group = [row[0]]
        for word in row[1:]:
            height = _median_height(group + [word])
            if word["x0"] - group[-1]["x1"] <= 2.5 * height:
                group.append(word)
            else:
                lines.append(group)
                group = [word]
        lines.append(group)

    recognized = []
    for group in lines:
        raw_text = " ".join(w["text"] for w in group)
        normalized_words = _line_word_texts(group, image)
        text = normalize_ocr_text(" ".join(normalized_words))
        if not text:
            continue
        x0, y0 = min(w["x0"] for w in group), min(w["y0"] for w in group)
        x1, y1 = max(w["x1"] for w in group), max(w["y1"] for w in group)
        confidence = min(w["conf"] for w in group) / 100
        recognized.append(TextInfo(text=text, pos=(x0, y0),
                                   confidence=max(0.0, min(1.0, confidence)),
                                   bbox=(x0, y0, x1, y1), raw_text=raw_text))
    recognized.sort(key=lambda t: (round(t.pos[1] / 10), t.pos[0]))
    return recognized


def recognize_text(image, min_side=2000, max_side=8000, strategy=None):
    """Recognize text lines and map their positions to the source image."""
    strategy = (strategy or os.environ.get("DC_OCR_STRATEGY", "ensemble")).lower()
    if strategy == "fast":
        return _recognize_single(image, min_side, max_side)
    pytesseract, output = _tesseract()
    collected = []
    for scale, binarize, psm in _passes():
        # Never let one pass push the image beyond the memory bound.
        scale = min(scale, max_side / max(image.size))
        collected.append(_collect_words(image, scale, binarize, psm, pytesseract, output))
    mode = os.environ.get("DC_OCR_REGIONS", "auto").lower()
    if mode == "on" or (mode == "auto" and min(image.size) <= 500):
        collected.append(recognize_regions(image, pytesseract, output))
    return _build_lines(_merge_words(collected), image=image)

