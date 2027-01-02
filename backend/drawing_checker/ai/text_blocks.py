"""Join OCR text lines that belong to one multi-line callout.

A hole callout such as ``Ø.625 CBORE`` / ``X .25 DEEP`` is drawn as one note but OCR returns it
as separate lines. Rules that look for "has a depth" must therefore read the whole block.
CAD text (no bounding boxes) is returned unchanged, one block per text entity.
"""


def callout_blocks(texts, include_page=False):
    """Return ``[(block_text, (x, y))]`` with vertically stacked, left-aligned lines merged."""
    boxed = sorted(
        (t for t in texts if t.bbox),
        key=lambda t: (t.page_number or 0, t.bbox[1], t.bbox[0]),
    )
    blocks = [[t] for t in texts if not t.bbox]
    open_blocks = []
    for text in boxed:
        x0, y0, x1, y1 = text.bbox
        height = max(1.0, y1 - y0)
        for block in open_blocks:
            if block[-1].page_number != text.page_number:
                continue
            last = block[-1].bbox
            gap = y0 - last[3]
            left_aligned = abs(x0 - last[0]) <= 2.5 * height
            overlaps = x0 < last[2] and x1 > last[0]
            if -0.3 * height <= gap <= 0.9 * height and (left_aligned or overlaps):
                block.append(text)
                break
        else:
            block = [text]
            open_blocks.append(block)
            blocks.append(block)
    if include_page:
        return [
            (
                "\n".join(t.text for t in block),
                block[0].pos,
                block[0].page_number,
            )
            for block in blocks
        ]
    return [("\n".join(t.text for t in block), block[0].pos) for block in blocks]
