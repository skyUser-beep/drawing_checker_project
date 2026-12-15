"""Find small text blobs (dimension numbers) by removing long lines, then OCR each blob alone.

Whole-image OCR struggles with tiny numbers touching dimension lines and arrows. This pass removes
long horizontal/vertical strokes, merges neighbouring characters into blobs, crops each blob,
enlarges it and reads it as a single line with a digit-friendly character set. It is a *candidate*
generator: results are merged with the other OCR passes and still need engineer review.
Requires OpenCV + NumPy (both in requirements-full.txt); returns [] when they are unavailable.
"""

import re

_WHITELIST = "0123456789.Ø±+-/XxRM°"


def suppress_annotation_colour(image, min_fraction=0.002):
    """Whiten saturated red strokes (e.g. review boxes drawn on top of a drawing).

    Returns a new PIL image, or ``None`` when the image has no meaningful amount of such red.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    rgb = np.array(image.convert("RGB")).astype(int)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mask = (r > 150) & (g < 90) & (b < 90)
    if mask.mean() < min_fraction:
        return None
    rgb[mask] = 255
    return Image.fromarray(rgb.astype("uint8"))


def find_text_regions(gray):
    """Return candidate text boxes (x0, y0, x1, y1) for a grayscale numpy image."""
    import cv2
    import numpy as np

    inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    height, width = inv.shape
    horizontal = cv2.morphologyEx(
        inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, width // 25), 1)))
    vertical = cv2.morphologyEx(
        inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, height // 25))))
    lines = cv2.dilate(cv2.bitwise_or(horizontal, vertical), np.ones((3, 3), np.uint8))
    rest = cv2.bitwise_and(inv, cv2.bitwise_not(lines))
    merged = cv2.dilate(rest, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 3)))
    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if 6 <= h <= max(60, height // 8) and 4 <= w <= width // 3 and w * h >= 40:
            boxes.append((x, y, x + w, y + h))
    return boxes


def recognize_regions(image, pytesseract, output, min_confidence=45.0):
    """OCR each text blob separately. Returns word dicts in original-image pixels."""
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except ImportError:
        return []
    source = suppress_annotation_colour(image) or image
    gray = np.array(source.convert("L"))
    words = []
    pad = 6
    for x0, y0, x1, y1 in find_text_regions(gray):
        crop = gray[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad]
        scale = max(1.0, 48.0 / max(1, crop.shape[0]))
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        crop = cv2.copyMakeBorder(crop, 15, 15, 15, 15, cv2.BORDER_CONSTANT, value=255)
        data = pytesseract.image_to_data(
            Image.fromarray(crop),
            config=f"--oem 3 --psm 7 -c tessedit_char_whitelist={_WHITELIST}",
            output_type=output.DICT,
        )
        pieces = [(w.strip(), float(c)) for w, c in zip(data["text"], data["conf"])
                  if w.strip() and float(c) >= 0]
        if not pieces:
            continue
        text = " ".join(p[0] for p in pieces)
        confidence = sum(p[1] for p in pieces) / len(pieces)
        # Drop the single-stroke junk produced by arrowheads and dimension ticks.
        if not re.search(r"\d", text) or len(re.sub(r"\W", "", text)) < 2:
            continue
        if confidence < min_confidence:
            # Whitelisted single-line reads often report confidence 0. Keep plain numbers, but at a
            # deliberately low confidence so the finding is flagged for manual review.
            text = text.lstrip("-+ ")
            if not re.fullmatch(r"\d+(?:\.\d+)?", text):
                continue
            confidence = 35.0
        words.append({"text": text, "conf": confidence, "x0": x0, "y0": y0, "x1": x1, "y1": y1})
    return words
