"""Heuristic spatial grouping of raster drawing view candidates."""


def detect_view_regions(geometry, image_size, gap_ratio=0.025):
    """Group nearby geometric primitives into unclassified view regions."""
    width, height = image_size
    if width <= 0 or height <= 0:
        return []

    gap = max(8.0, min(width, height) * gap_ratio)
    items = []

    def add(kind, points):
        if not points:
            return
        xs = [float(p[0]) for p in points]
        ys = [float(p[1]) for p in points]
        items.append({
            "type": kind,
            "bbox": [min(xs), min(ys), max(xs), max(ys)],
        })

    for line in geometry.get("lines", []):
        add("line", [line["start"], line["end"]])

    for circle in geometry.get("circles", []):
        x, y = circle["center"]
        r = circle["radius_px"]
        add("circle", [[x-r, y-r], [x+r, y+r]])

    for kind in ("arcs", "polygons", "rectangles", "slots"):
        for points in geometry.get(kind, []):
            add(kind[:-1] if kind.endswith("s") else kind, points)

    if len(items) < 2:
        return []

    parents = list(range(len(items)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    ordered = sorted(
        range(len(items)),
        key=lambda index: (
            items[index]["bbox"][0],
            items[index]["bbox"][1],
            index,
        ),
    )
    active = []
    for i in ordered:
        a = items[i]["bbox"]
        active = [
            j for j in active
            if items[j]["bbox"][2] + gap >= a[0]
        ]
        for j in active:
            b = items[j]["bbox"]
            dx = max(0.0, a[0] - b[2], b[0] - a[2])
            dy = max(0.0, a[1] - b[3], b[1] - a[3])
            if dx <= gap and dy <= gap:
                ri, rj = root(i), root(j)
                if ri != rj:
                    parents[rj] = ri
        active.append(i)

    groups = {}
    for index, item in enumerate(items):
        groups.setdefault(root(index), []).append(item)

    regions = []
    for members in groups.values():
        if len(members) < 2:
            continue
        boxes = [item["bbox"] for item in members]
        regions.append({
            "label": "unclassified",
            "bbox": [
                min(box[0] for box in boxes),
                min(box[1] for box in boxes),
                max(box[2] for box in boxes),
                max(box[3] for box in boxes),
            ],
            "primitive_count": len(members),
            "primitive_types": sorted({item["type"] for item in members}),
            "review_required": True,
        })

    regions.sort(key=lambda region: (region["bbox"][1], region["bbox"][0]))
    for index, region in enumerate(regions, start=1):
        region["candidate_id"] = index

    return regions
