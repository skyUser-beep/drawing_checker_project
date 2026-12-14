"""Link raster dimension candidates to nearby lines as a review hint."""

import math


def _point_segment_distance(point, start, end):
    """Return the shortest pixel distance from a point to a finite line segment."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if not length_squared:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    fraction = max(
        0.0,
        min(
            1.0,
            ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy)
            / length_squared,
        ),
    )
    closest = (start[0] + fraction * dx, start[1] + fraction * dy)
    return math.hypot(point[0] - closest[0], point[1] - closest[1])


def associate_dimensions(dimensions, lines):
    """Build proximity-only links between dimension text and detected lines."""
    associations = []
    for dimension_index, dimension in enumerate(dimensions):
        if not dimension.bbox or not lines:
            continue
        x0, y0, x1, y1 = dimension.bbox
        text_height = max(1.0, y1 - y0)
        # Scale the search radius with text height so higher-resolution scans
        # do not require a fixed, drawing-size-specific threshold.
        threshold = max(12.0, text_height * 2.5)
        distances = []
        for line_index, line in enumerate(lines):
            distance = _point_segment_distance(
                dimension.location, line["start"], line["end"]
            )
            if distance <= threshold:
                distances.append((distance, line_index))
        if distances:
            distance, line_index = min(distances)
            associations.append({
                "dimension_index": dimension_index,
                "line_index": line_index,
                "distance_px": distance,
                "confidence": max(0.0, 0.5 * (1 - distance / threshold)),
                "method": "spatial_proximity_only",
            })
    return associations
