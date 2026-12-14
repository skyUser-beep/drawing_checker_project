"""Run local Tesseract OCR and retain text positions and confidence."""

import os
import shutil

from .preprocessing import prepare_for_ocr
from ..models import TextInfo

OCR_HELP = (
    "Image OCR needs Tesseract. Install it locally (Windows: "
    "winget install -e --id UB-Mannheim.TesseractOCR), then install "
    "pytesseract and Pillow. Set TESSERACT_CMD if it is not on PATH."
)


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


def recognize_text(image, min_side=2000, max_side=8000):
    """Recognize text lines and map their positions to the source image."""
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

        key = (
            result["block_num"][i],
            result["par_num"][i],
            result["line_num"][i],
        )
        # Tesseract reports coordinates on the resized image. Undo that scale
        # so previews and geometry continue to use original-image pixels.
        left = result["left"][i] / scale
        top = result["top"][i] / scale
        right = (result["left"][i] + result["width"][i]) / scale
        bottom = (result["top"][i] + result["height"][i]) / scale
        # Combine word boxes by Tesseract's block/paragraph/line identity.
        line = lines.setdefault(
            key,
            {"words": [], "confidences": [], "left": left, "top": top,
             "right": right, "bottom": bottom},
        )
        line["words"].append((left, text))
        line["confidences"].append(confidence)
        line["left"] = min(line["left"], left)
        line["top"] = min(line["top"], top)
        line["right"] = max(line["right"], right)
        line["bottom"] = max(line["bottom"], bottom)

    recognized = []
    for line in lines.values():
        words = sorted(line["words"])
        text = " ".join(word for _, word in words).strip()
        if text:
            confidence = sum(line["confidences"]) / len(line["confidences"]) / 100
            recognized.append(
                TextInfo(
                    text=text,
                    pos=(line["left"], line["top"]),
                    confidence=max(0.0, min(1.0, confidence)),
                    bbox=(line["left"], line["top"], line["right"], line["bottom"]),
                )
            )
    return recognized
