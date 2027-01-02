"""Link raster dimension candidates to drawing features using structural evidence."""

import math

MIN_ASSOCIATION_CONFIDENCE = 0.25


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


def _point_box_distance(point, box):
    x0, y0, x1, y1 = box
    dx = max(x0 - point[0], 0.0, point[0] - x1)
    dy = max(y0 - point[1], 0.0, point[1] - y1)
    return math.hypot(dx, dy)


def _angle_difference(first, second):
    delta = abs(first - second) % 180
    return min(delta, 180 - delta)


def _line_angle(line):
    return math.degrees(math.atan2(
        line["end"][1] - line["start"][1],
        line["end"][0] - line["start"][0],
    )) % 180


def _line_length(line):
    return math.hypot(
        line["end"][0] - line["start"][0],
        line["end"][1] - line["start"][1],
    )


def _feature_hits(point, dimension, lines, geometry, excluded, tolerance, box, reference_line):
    """Find detected feature boundaries that actually meet a line endpoint."""
    hits = []
    for index, circle in enumerate(geometry.get("circles", [])):
        if dimension.dtype not in ("diameter", "radius"):
            continue
        center = circle.get("center")
        radius = circle.get("radius_px")
        if center is None or radius is None:
            continue
        if _point_box_distance(center, box) <= tolerance * 2:
            continue
        distance = abs(math.hypot(point[0] - center[0], point[1] - center[1]) - radius)
        if distance <= tolerance:
            hits.append((
                "circle",
                index,
                distance,
                max(0.0, min(1.0, float(circle.get("edge_support", 0.5)))),
            ))

    for feature_type in ("polygons", "rectangles", "slots"):
        for index, points in enumerate(geometry.get(feature_type, [])):
            if len(points) < 2:
                continue
            distance = min(
                _point_segment_distance(point, start, end)
                for start, end in zip(points, points[1:] + points[:1])
            )
            if distance <= tolerance:
                hits.append((feature_type[:-1], index, distance, 0.75))

    for index, points in enumerate(geometry.get("arcs", [])):
        if len(points) < 2:
            continue
        distance = min(
            _point_segment_distance(point, start, end)
            for start, end in zip(points, points[1:])
        )
        if distance <= tolerance:
            hits.append(("arc", index, distance, 0.65))

    for index, line in enumerate(lines):
        if index in excluded or _line_length(line) < tolerance * 2:
            continue
        if _angle_difference(_line_angle(line), _line_angle(reference_line)) < 25:
            continue
        midpoint = (
            (line["start"][0] + line["end"][0]) / 2,
            (line["start"][1] + line["end"][1]) / 2,
        )
        if _point_box_distance(midpoint, box) < tolerance:
            continue
        distance = _point_segment_distance(point, line["start"], line["end"])
        if distance <= tolerance:
            hits.append(("line", index, distance, 0.6))
    return hits


def _score(text_distance, feature_distance, tolerance, feature_quality, ambiguity):
    text_support = max(0.0, 1.0 - text_distance / max(1.0, tolerance * 2))
    feature_support = max(0.0, 1.0 - feature_distance / max(1.0, tolerance))
    uniqueness = 1.0 / max(1, ambiguity)
    return (
        0.4 * text_support
        + 0.35 * feature_support
        + 0.15 * feature_quality
        + 0.1 * uniqueness
    )


def _direct_feature_links(dimension_index, dimension, line_index, line, lines, geometry, box, height):
    """Find a leader whose one end meets the text and the other a detected feature."""
    tolerance = max(2.0, height * 0.45)
    endpoints = (line["start"], line["end"])
    text_distances = [_point_box_distance(point, box) for point in endpoints]
    text_endpoint = min(range(2), key=lambda index: text_distances[index])
    if text_distances[text_endpoint] > height * 1.5:
        return []
    feature_endpoint = endpoints[1 - text_endpoint]
    if _point_box_distance(feature_endpoint, box) <= height * 1.5:
        return []

    hits = _feature_hits(
        feature_endpoint, dimension, lines, geometry, {line_index}, tolerance, box, line
    )
    links = []
    for feature_type, feature_index, distance, quality in hits:
        confidence = _score(
            text_distances[text_endpoint], distance, tolerance, quality, len(hits)
        )
        if feature_type != "circle" and not (
            feature_type == "arc" and dimension.dtype == "radius"
        ):
            confidence = min(confidence, MIN_ASSOCIATION_CONFIDENCE - 0.01)
        links.append({
            "dimension_index": dimension_index,
            "line_index": line_index,
            "distance_px": _point_segment_distance(dimension.location, *endpoints),
            "confidence": confidence,
            "method": "text_leader_to_feature",
            "feature_type": feature_type,
            "feature_index": feature_index,
        })
    return links


def _extension_pair_links(dimension_index, dimension, line_index, line, lines, geometry, box, height, threshold):
    """Require paired extension strokes that continue to two detected feature edges."""
    line_angle = _line_angle(line)
    text_distance = _point_segment_distance(dimension.location, line["start"], line["end"])
    if text_distance > threshold:
        return []

    tolerance = max(2.0, height * 0.55)
    extensions = []
    for endpoint in (line["start"], line["end"]):
        choices = []
        for extension_index, extension in enumerate(lines):
            if extension_index == line_index:
                continue
            if not 65 <= _angle_difference(line_angle, _line_angle(extension)) <= 115:
                continue
            endpoints = (extension["start"], extension["end"])
            attached = min(
                range(2),
                key=lambda index: math.hypot(
                    endpoints[index][0] - endpoint[0],
                    endpoints[index][1] - endpoint[1],
                ),
            )
            attach_distance = math.hypot(
                endpoints[attached][0] - endpoint[0],
                endpoints[attached][1] - endpoint[1],
            )
            if attach_distance > tolerance:
                continue
            far_endpoint = endpoints[1 - attached]
            if math.hypot(
                far_endpoint[0] - endpoint[0], far_endpoint[1] - endpoint[1]
            ) < height * 1.5:
                continue
            feature_hits = _feature_hits(
                far_endpoint,
                dimension,
                lines,
                geometry,
                {line_index, extension_index},
                tolerance,
                box,
                extension,
            )
            if feature_hits:
                feature = min(feature_hits, key=lambda hit: (hit[2], -hit[3]))
                choices.append((
                    attach_distance,
                    extension_index,
                    feature[0],
                    feature[1],
                    feature[3],
                ))
        if not choices:
            return []
        extensions.append(min(choices))

    if extensions[0][1] == extensions[1][1]:
        return []
    confidence = (
        0.4 * max(0.0, 1.0 - text_distance / max(1.0, threshold))
        + 0.3 * max(0.0, 1.0 - max(item[0] for item in extensions) / tolerance)
        + 0.2 * min(item[4] for item in extensions)
        + 0.1
    )
    feature_type = (
        extensions[0][2]
        if extensions[0][2] == extensions[1][2]
        else "mixed_features"
    )
    return [{
        "dimension_index": dimension_index,
        "line_index": line_index,
        "distance_px": text_distance,
        "confidence": confidence,
        "method": "dimension_extension_pair",
        "feature_type": feature_type,
        "feature_index": [extensions[0][3], extensions[1][3]],
        "extension_line_indices": [extensions[0][1], extensions[1][1]],
    }]


def _nearby_feature_review_candidate(dimension_index, dimension, geometry, box, threshold):
    """Return a weak, explicitly unverified nearby-feature candidate."""
    point = dimension.location
    compatible = (
        ("circles", "arcs")
        if dimension.dtype in ("diameter", "radius")
        else ("polygons", "rectangles", "slots")
    )
    candidates = []

    for feature_type in compatible:
        for index, feature in enumerate(geometry.get(feature_type, [])):
            if feature_type == "circles":
                center = feature.get("center")
                radius = feature.get("radius_px")
                if center is None or radius is None:
                    continue
                distance = abs(
                    math.hypot(point[0] - center[0], point[1] - center[1])
                    - radius
                )
            else:
                if len(feature) < 2:
                    continue
                pairs = (
                    zip(feature, feature[1:] + feature[:1])
                    if feature_type != "arcs"
                    else zip(feature, feature[1:])
                )
                distance = min(
                    _point_segment_distance(point, start, end)
                    for start, end in pairs
                )

            if distance <= threshold * 2.5:
                candidates.append((distance, feature_type, index))

    if not candidates:
        return None

    distance, feature_type, feature_index = min(candidates)
    max_distance = max(1.0, threshold * 2.5)
    confidence = min(
        MIN_ASSOCIATION_CONFIDENCE - 0.01,
        0.24 * max(0.0, 1.0 - distance / max_distance),
    )

    return {
        "dimension_index": dimension_index,
        "distance_px": distance,
        "confidence": confidence,
        "method": "nearby_feature_review_candidate",
        "feature_type": feature_type[:-1],
        "feature_index": feature_index,
        "review_required": True,
        "verified": False,
    }


def associate_dimensions(dimensions, lines, image_geometry=None):
    """Associate text only when linework also supports a feature relationship.

    The original two-argument call remains valid. Without structural evidence the nearest
    line is retained as a zero-confidence hint so existing AI003 review details stay useful.
    """
    geometry = image_geometry or {}
    associations = []
    for dimension_index, dimension in enumerate(dimensions):
        if not dimension.bbox or not lines:
            continue
        box = tuple(float(value) for value in dimension.bbox)
        _, y0, _, y1 = box
        height = max(1.0, y1 - y0)
        threshold = max(12.0, height * 2.5)
        distances = []
        for line_index, line in enumerate(lines):
            distance = _point_segment_distance(
                dimension.location, line["start"], line["end"]
            )
            if distance <= threshold:
                distances.append((distance, line_index))
        if not distances:
            continue
        distances.sort()
        nearest_distance, nearest_index = distances[0]
        proximity = max(0.0, 0.5 * (1 - nearest_distance / threshold))
        separation = (
            1.0
            if len(distances) == 1
            else min(1.0, max(0.0, (distances[1][0] - nearest_distance) / threshold))
        )
        spatial_score = proximity * separation

        supported = []
        for _, line_index in distances:
            line = lines[line_index]
            supported.extend(_direct_feature_links(
                dimension_index, dimension, line_index, line, lines, geometry, box, height
            ))
            supported.extend(_extension_pair_links(
                dimension_index, dimension, line_index, line, lines, geometry, box,
                height, threshold
            ))
        if supported:
            supported.sort(key=lambda item: item["confidence"], reverse=True)
            best = supported[0]
            competing = [
                item for item in supported[1:]
                if best["confidence"] - item["confidence"] < 0.1
                and (
                    item.get("feature_type"),
                    item.get("feature_index"),
                ) != (
                    best.get("feature_type"),
                    best.get("feature_index"),
                )
            ]
            if competing:
                best["confidence"] *= 1.0 / (len(competing) + 1)
            best["spatial_score"] = spatial_score
            associations.append(best)
        else:
            candidate = _nearby_feature_review_candidate(
                dimension_index, dimension, geometry, box, threshold
            )
            if candidate is not None:
                candidate["line_index"] = nearest_index
                candidate["spatial_score"] = spatial_score
                associations.append(candidate)
            else:
                associations.append({
                    "dimension_index": dimension_index,
                    "line_index": nearest_index,
                    "distance_px": nearest_distance,
                    "confidence": 0.0,
                    "spatial_score": spatial_score,
                    "method": "unverified_spatial_candidate",
                    "review_required": True,
                    "verified": False,
                })
    return associations
