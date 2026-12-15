"""Read PDF and raster drawings into the shared data model."""
import base64, io
import os
from .models import DrawingData, TextInfo
from .extractor import parse_title_block
from .ai.dimension_parser import infer_drawing_unit, parse_dimensions
from .ai.dimension_association import associate_dimensions
from .ai.geometry_detector import GeometryUnavailable, analyze_image
from .ai.image_classifier import classifier_available
from .ai.ocr_engine import recognize_text
from .ai.image_validator import validate_drawing_image

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")
OCR_HELP = ("OCR needs the Tesseract program. Windows: winget install -e --id UB-Mannheim.TesseractOCR "
            "(then reopen PowerShell), plus: pip install pytesseract pillow")


class OCRUnavailable(RuntimeError):
    """Raised by compatibility helpers when local OCR cannot be started."""

    pass


def _tesseract():
    """Compatibility helper returning the configured local pytesseract module."""
    from .ai.ocr_engine import _tesseract as get_tesseract
    try:
        return get_tesseract()[0]
    except RuntimeError as exc:
        raise OCRUnavailable(str(exc)) from exc


def _ocr_image(img):
    """OCR a PDF page image and convert text positions to PDF-style coordinates."""
    try:
        text_lines = recognize_text(img)
    except RuntimeError as exc:
        raise OCRUnavailable(str(exc)) from exc
    height = img.height
    # PDF coordinates rise from the bottom of the page, while OCR boxes rise
    # from the top of the bitmap; flip Y for consistent downstream positions.
    return [
        TextInfo(
            text=line.text,
            pos=(line.pos[0], height - line.pos[1]),
            confidence=line.confidence,
            bbox=(
                line.bbox[0],
                height - line.bbox[3],
                line.bbox[2],
                height - line.bbox[1],
            ) if line.bbox else None,
        )
        for line in text_lines
    ]


def _b64_png(img, max_side=1600):
    """Encode a bounded-size RGB preview for HTML and desktop viewers."""
    img = img.convert("RGB")
    if max(img.size) > max_side:
        k = max_side / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))))
    buf = io.BytesIO(); img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def extract_image(path) -> DrawingData:
    """Extract OCR, dimension candidates, and pixel geometry from an image."""
    from PIL import Image
    data = DrawingData(path=path, source="image")
    img = Image.open(path).convert("RGB")
    data.image_size = img.size
    data.preview_png_b64 = _b64_png(img)
    preview_scale = min(1.0, 1600 / max(img.size))
    data.preview_size = (
        max(1, round(img.width * preview_scale)),
        max(1, round(img.height * preview_scale)),
    )

    if classifier_available():
        validation_status, validation_message, validation_score = (
            validate_drawing_image([], image=img)
        )
        data.notes.append(
            f"Image validation: {validation_status} "
            f"(score: {validation_score:.4f}) - {validation_message}"
        )
        if validation_status != "likely_drawing":
            return data
    else:
        # Without a checkpoint, retain the original local OCR/geometry screen.
        ocr_available = True
        try:
            data.texts = recognize_text(img)
        except RuntimeError as exc:
            ocr_available = False
            data.notes.append(f"Image input: OCR unavailable: {exc}")

        try:
            data.image_geometry = analyze_image(img)
        except GeometryUnavailable as exc:
            data.notes.append(f"Image input: geometry analysis unavailable: {exc}")

        validation_status, validation_message, validation_score = (
            validate_drawing_image(data.texts, data.image_geometry)
        )
        data.notes.append(
            f"Image validation: {validation_status} "
            f"(score: {validation_score}) - {validation_message}"
        )
        if validation_status != "likely_drawing":
            # Screening text and geometry are not drawing results until the
            # fallback heuristic finds enough evidence to continue.
            data.texts.clear()
            data.image_geometry.clear()
            return data

    if classifier_available():
        ocr_available = True
        try:
            data.texts = recognize_text(img)
        except RuntimeError as exc:
            ocr_available = False
            data.notes.append(f"Image input: OCR unavailable: {exc}")
        try:
            data.image_geometry = analyze_image(img)
        except GeometryUnavailable as exc:
            data.notes.append(f"Image input: geometry analysis unavailable: {exc}")

    model_path = os.environ.get("DC_SYMBOL_MODEL")
    if model_path:
        from .ai.symbol_detector import detect_symbols
        data.symbol_predictions = detect_symbols(img, model_path)
    if not data.texts and ocr_available:
        data.notes.append("Scanned: no text could be recognised in the image (too blurry or too small?).")
    data.title_block = parse_title_block(data.texts)
    data.units = infer_drawing_unit(data.texts, data.title_block) or data.units
    data.dimension_predictions = parse_dimensions(
        data.texts, data.units if data.units != "unitless" else None
    )
    data.dimension_associations = associate_dimensions(
        data.dimension_predictions, data.image_geometry.get("lines", [])
    )
    data.notes.append(
        "Image input: OCR and geometry are heuristic candidates; raster geometry is uncalibrated "
        "and does not replace DXF-based engineering checks."
    )
    return data


def extract_pdf(path, ocr=True) -> DrawingData:
    """Extract text and a preview from a PDF, optionally OCRing scanned pages."""
    try:
        import pymupdf  # Reads PDF text layers and renders page previews locally.
    except ImportError as e:
        raise RuntimeError("PDF support needs PyMuPDF: pip install pymupdf") from e
    from PIL import Image  # Converts rendered scanned pages into OCR input.
    data = DrawingData(path=path, source="pdf")
    doc = pymupdf.open(path)
    used_ocr = False
    for pno, page in enumerate(doc):
        got = False
        for b in page.get_text("blocks"):           # (x0, y0, x1, y1, text, ...)
            txt = (b[4] or "").strip()
            if txt:
                got = True
                data.texts.append(TextInfo(txt, (b[0], page.rect.height - b[1])))
        if not got and ocr:
            try:
                pix = page.get_pixmap(dpi=250)
                data.texts.extend(_ocr_image(Image.open(io.BytesIO(pix.tobytes("png")))))
                used_ocr = True
            except OCRUnavailable:
                data.notes.append("Scanned PDF page without a text layer; " + OCR_HELP)
        if pno == 0:
            data.preview_png_b64 = base64.b64encode(page.get_pixmap(dpi=110).tobytes("png")).decode()
    if used_ocr:
        data.notes.append("OCR used for scanned PDF pages: values may contain mistakes; verify manually.")
    data.title_block = parse_title_block(data.texts)
    data.dimension_predictions = parse_dimensions(
        data.texts, infer_drawing_unit(data.texts, data.title_block)
    )
    data.notes.append("PDF input: geometric checks (hole/dimension geometry) are skipped. Use DXF for full checks.")
    return data