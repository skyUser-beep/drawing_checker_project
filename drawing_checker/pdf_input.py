"""Read PDF and raster drawings into the shared data model."""
import base64, io
import os
from .models import DrawingData, TextInfo
from .datum_references import extract_datum_references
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


def _ocr_image(img, coordinate_scale=1.0, page_number=None):
    """OCR a PDF page image and convert text positions to PDF-style coordinates."""
    try:
        text_lines = recognize_text(img)
    except RuntimeError as exc:
        raise OCRUnavailable(str(exc)) from exc
    return [
        TextInfo(
            text=line.text,
            pos=(
                line.pos[0] * coordinate_scale,
                line.pos[1] * coordinate_scale,
            ),
            confidence=line.confidence,
            raw_text=line.raw_text,
            bbox=(
                line.bbox[0] * coordinate_scale,
                line.bbox[1] * coordinate_scale,
                line.bbox[2] * coordinate_scale,
                line.bbox[3] * coordinate_scale,
            ) if line.bbox else None,
            page_number=page_number,
        )
        for line in text_lines
    ]


def render_pdf_page(page, dpi=110, max_side=1600):
    """Render a page with bounded pixels and return its pixmap and pixel/point scale."""
    import pymupdf

    width, height = float(page.rect.width), float(page.rect.height)
    if width <= 0 or height <= 0:
        raise ValueError("PDF page has invalid dimensions.")
    scale = min(float(dpi) / 72.0, float(max_side) / max(width, height))
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        alpha=False,
    )
    return pixmap, scale


def _b64_png(img, max_side=1600):
    """Encode a bounded-size RGB preview for HTML and desktop viewers."""
    img = img.convert("RGB")
    if max(img.size) > max_side:
        k = max_side / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))))
    buf = io.BytesIO(); img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def extract_image(path, image_kind="drawing", confirmed_by=None) -> DrawingData:
    """Extract OCR, dimension candidates, and pixel geometry from an image.

    ``confirmed_by`` is the name of an engineer who has looked at the image and states that it is a
    2D engineering drawing. It bypasses the automatic screening gate (and is recorded in the
    validation note and as an IMG002 finding); OCR and geometry are then unscreened candidates.
    """
    from PIL import Image
    if image_kind not in ("drawing", "cad_inspection"):
        raise ValueError(f"Unsupported image kind '{image_kind}'.")
    confirmed_by = " ".join((confirmed_by or "").split())[:80]     # one line, bounded length
    if confirmed_by and image_kind != "drawing":
        raise ValueError("Manual drawing confirmation applies only to the 2D drawing workflow.")
    data = DrawingData(path=path, source="image")
    data.image_kind = image_kind
    img = Image.open(path).convert("RGB")
    data.image_size = img.size
    data.preview_png_b64 = _b64_png(img)
    preview_scale = min(1.0, 1600 / max(img.size))
    data.preview_size = (
        max(1, round(img.width * preview_scale)),
        max(1, round(img.height * preview_scale)),
    )

    if image_kind == "cad_inspection":
        data.notes.append(
            "Image validation: cad_inspection - CAD inspection images are engineering-positive "
            "but require dedicated manual review; 2D drawing checks were not run."
        )
        return data

    has_classifier = classifier_available() and not confirmed_by
    initial_validation = None
    if has_classifier:
        validation_status, validation_message, validation_score = (
            validate_drawing_image([], image=img)
        )
        initial_validation = (validation_status, validation_message, validation_score)
        data.notes.append(
            f"Image validation: {validation_status} "
            f"(score: {validation_score:.4f}) - {validation_message}"
        )
        if validation_status == "not_engineering":
            return data

    ocr_available = True
    try:
        data.texts = recognize_text(img)
    except RuntimeError as exc:
        ocr_available = False
        data.notes.append(f"Image input: OCR unavailable: {exc}")

    try:
        data.image_geometry = analyze_image(img)
        from .ai.view_detector import detect_view_regions
        data.image_geometry["view_regions"] = detect_view_regions(
            data.image_geometry, img.size
        )
    except GeometryUnavailable as exc:
        data.notes.append(f"Image input: geometry analysis unavailable: {exc}")

    if confirmed_by:
        validation_status = "likely_drawing"
        data.notes.append(
            "Image validation: likely_drawing (score: manual) - Manually confirmed as an "
            f"engineering drawing by {confirmed_by}. Automatic screening was bypassed."
        )
    elif has_classifier and initial_validation[0] != "likely_drawing":
        validation_status, validation_message, validation_score = (
            validate_drawing_image(data.texts, data.image_geometry, image=img)
        )
        data.notes[0] = (
            f"Image validation: {validation_status} "
            f"(score: {validation_score:.4f}) - {validation_message}"
        )
    elif not has_classifier:
        validation_status, validation_message, validation_score = (
            validate_drawing_image(data.texts, data.image_geometry)
        )
        data.notes.append(
            f"Image validation: {validation_status} "
            f"(score: {validation_score}) - {validation_message}"
        )

    if validation_status != "likely_drawing":
        # Screening text and geometry are not drawing results until screening
        # confirms the image or directs it to manual review.
        data.texts.clear()
        data.image_geometry.clear()
        return data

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
    data.datum_references.extend(
        extract_datum_references(data.texts, source="image_ocr")
    )
    data.dimension_associations = associate_dimensions(
        data.dimension_predictions,
        data.image_geometry.get("lines", []),
        data.image_geometry,
    )
    data.notes.append(
        "Image input: OCR and geometry are heuristic candidates; raster geometry is uncalibrated "
        "and does not replace DXF-based engineering checks."
    )
    return data


def extract_pdf(path, ocr=True) -> DrawingData:
    """Extract PDF text, OCR scanned pages, and detect raster geometry per page."""
    try:
        import pymupdf
    except ImportError as e:
        raise RuntimeError("PDF support needs PyMuPDF: pip install pymupdf") from e

    from PIL import Image

    data = DrawingData(path=path, source="pdf")
    doc = pymupdf.open(path)
    data.page_count = doc.page_count
    used_ocr = False
    geometry_keys = (
        "lines", "circles", "arcs", "polygons", "rectangles",
        "slots", "symmetry_candidates",
    )
    combined_geometry = {key: [] for key in geometry_keys}
    combined_geometry["view_regions"] = []
    page_geometry = []

    try:
        for pno, page in enumerate(doc):
            page_number = pno + 1
            page_rect = page.rect
            data.page_sizes.append(
                (float(page_rect.width), float(page_rect.height))
            )
            got = False
            for block in page.get_text("blocks"):
                txt = (block[4] or "").strip()
                if txt:
                    got = True
                    rect = pymupdf.Rect(block[:4]) * page.rotation_matrix
                    data.texts.append(
                        TextInfo(
                            txt,
                            (float(rect.x0), float(rect.y0)),
                            bbox=(
                                float(rect.x0), float(rect.y0),
                                float(rect.x1), float(rect.y1),
                            ),
                            page_number=page_number,
                        )
                    )

            try:
                geometry_pix, geometry_scale = render_pdf_page(
                    page, dpi=180, max_side=2400
                )
                page_image = Image.open(
                    io.BytesIO(geometry_pix.tobytes("png"))
                ).convert("RGB")
                try:
                    page_result = analyze_image(page_image)
                    from .ai.view_detector import detect_view_regions
                    regions = detect_view_regions(page_result, page_image.size)
                    for region in regions:
                        region["page_number"] = page_number
                    combined_geometry["view_regions"].extend(regions)
                    for key in geometry_keys:
                        combined_geometry[key].extend(page_result.get(key, []))
                    page_geometry.append({
                        "page_number": page_number,
                        "image_size": list(page_image.size),
                        "scale": geometry_scale,
                        "view_regions": regions,
                    })
                finally:
                    page_image.close()
            except GeometryUnavailable as exc:
                data.notes.append(
                    f"PDF page {page_number}: geometry analysis unavailable: {exc}"
                )

            if not got and ocr:
                try:
                    ocr_pixmap, ocr_scale = render_pdf_page(
                        page, dpi=250, max_side=3200
                    )
                    with Image.open(
                        io.BytesIO(ocr_pixmap.tobytes("png"))
                    ) as ocr_image:
                        data.texts.extend(
                            _ocr_image(
                                ocr_image,
                                coordinate_scale=1.0 / ocr_scale,
                                page_number=page_number,
                            )
                        )
                    used_ocr = True
                except OCRUnavailable:
                    data.notes.append(
                        f"Scanned PDF page {page_number} without a text layer; "
                        + OCR_HELP
                    )

            if pno == 0:
                preview_pixmap, _ = render_pdf_page(
                    page, dpi=110, max_side=1600
                )
                data.preview_png_b64 = base64.b64encode(
                    preview_pixmap.tobytes("png")
                ).decode()
                data.preview_size = (
                    preview_pixmap.width,
                    preview_pixmap.height,
                )
    finally:
        doc.close()

    if page_geometry:
        combined_geometry["pages"] = page_geometry
        data.image_geometry = combined_geometry

    if used_ocr:
        data.notes.append(
            "OCR used for scanned PDF pages: values may contain mistakes; verify manually."
        )

    if data.image_geometry:
        data.notes.append(
            "PDF geometry and view regions are heuristic, pixel-based candidates. "
            "They are not calibrated engineering measurements."
        )

    data.title_block = parse_title_block(data.texts)
    data.dimension_predictions = parse_dimensions(
        data.texts, infer_drawing_unit(data.texts, data.title_block)
    )
    data.datum_references.extend(
        extract_datum_references(
            data.texts,
            source="pdf_ocr" if used_ocr else "pdf_text",
        )
    )
    data.notes.append(
        "PDF input: geometric hole/dimension checks are skipped. Use DXF for full checks."
    )
    return data
