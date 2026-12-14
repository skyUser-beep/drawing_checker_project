"""Prepare drawing images for local OCR."""

from PIL import Image, ImageOps


def prepare_for_ocr(image, min_side=2000, max_side=8000):
    """Create a grayscale OCR image and return its resize scale."""
    # Contrast normalization helps OCR while retaining the simple linework used
    # by engineering drawings; the maximum size bounds CPU and memory cost.
    gray = ImageOps.autocontrast(image.convert("L"))
    longest = max(gray.size)
    scale = min_side / min(gray.size) if min(gray.size) < min_side else 1.0
    scale = min(scale, max_side / longest)
    if scale != 1.0:
        gray = gray.resize(
            (max(1, round(gray.width * scale)), max(1, round(gray.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return gray, scale
