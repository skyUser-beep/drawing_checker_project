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


def variant_image(image, scale=1.0, binarize=None, pad=30):
    """Return (PIL grayscale image, scale, pad) for one OCR pass.

    ``binarize`` is None, ``"otsu"`` or ``"adapt"``. Binarization uses OpenCV when it is
    installed; without it the pass falls back to plain grayscale so OCR still works.
    The returned pad lets callers map OCR boxes back to original-image pixels.
    """
    gray = ImageOps.autocontrast(image.convert("L"))
    if scale != 1.0:
        gray = gray.resize(
            (max(1, round(gray.width * scale)), max(1, round(gray.height * scale))),
            Image.Resampling.BICUBIC,
        )
    if binarize:
        try:
            import cv2
            import numpy as np
        except ImportError:
            binarize = None
        else:
            arr = np.array(gray)
            if binarize == "otsu":
                arr = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
            elif binarize == "adapt":
                arr = cv2.adaptiveThreshold(
                    arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15
                )
            gray = Image.fromarray(arr)
    if pad:
        framed = Image.new("L", (gray.width + 2 * pad, gray.height + 2 * pad), 255)
        framed.paste(gray, (pad, pad))
        gray = framed
    return gray, scale, pad
