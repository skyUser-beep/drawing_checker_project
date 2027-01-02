"""Find scale-free geometric candidates in raster drawings."""

import math


class GeometryUnavailable(RuntimeError):
    """Raised when the optional OpenCV geometry dependency is not installed."""

    pass


def _relationships(lines, tolerance_degrees=3.0):
    """Return pairs of detected lines with nearly parallel or perpendicular angles."""
    parallel, perpendicular = [], []
    for i, first in enumerate(lines):
        a = first["angle_deg"] % 180
        for j in range(i + 1, len(lines)):
            b = lines[j]["angle_deg"] % 180
            delta = abs(a - b)
            delta = min(delta, 180 - delta)
            pair = [i, j]
            if delta <= tolerance_degrees:
                parallel.append(pair)
            elif abs(delta - 90) <= tolerance_degrees:
                perpendicular.append(pair)
    return parallel, perpendicular


def _repeated_circle_groups(circles, relative_tolerance=0.08):
    """Group circle candidates whose pixel diameters are approximately alike."""
    groups = []
    remaining = set(range(len(circles)))
    while remaining:
        seed = min(remaining)
        diameter = circles[seed]["diameter_px"]
        group = [
            index for index in sorted(remaining)
            if abs(circles[index]["diameter_px"] - diameter)
            <= max(diameter * relative_tolerance, 2)
        ]
        remaining.difference_update(group)
        if len(group) > 1:
            groups.append({
                "circle_indices": group,
                "mean_diameter_px": sum(
                    circles[index]["diameter_px"] for index in group
                ) / len(group),
            })
    return groups


def _symmetry_candidates(circles):
    """Suggest symmetry axes from mirrored circle centers; this is not a design check."""
    candidates = []
    if len(circles) < 2:
        return candidates
    for axis, coordinate in (
        ("vertical", sum(circle["center"][0] for circle in circles) / len(circles)),
        ("horizontal", sum(circle["center"][1] for circle in circles) / len(circles)),
    ):
        pairs, used = [], set()
        for index, circle in enumerate(circles):
            x, y = circle["center"]
            mirrored = (2 * coordinate - x, y) if axis == "vertical" else (x, 2 * coordinate - y)
            choices = []
            for other_index, other in enumerate(circles):
                if other_index == index or other_index in used:
                    continue
                radius_delta = abs(circle["radius_px"] - other["radius_px"])
                if radius_delta > max(2, circle["radius_px"] * 0.1):
                    continue
                distance = math.hypot(
                    mirrored[0] - other["center"][0],
                    mirrored[1] - other["center"][1],
                )
                if distance <= max(5, circle["radius_px"] * 0.5):
                    choices.append((distance, other_index))
            if choices:
                _, other_index = min(choices)
                pairs.append([index, other_index])
                used.update((index, other_index))
        if pairs:
            candidates.append({
                "axis": axis,
                "coordinate_px": coordinate,
                "circle_pairs": pairs,
                "confidence": min(0.5, 0.5 * len(pairs) / max(1, len(circles) / 2)),
            })
    return candidates


def _circle_edge_support(edges, x, y, radius):
    """Estimate how much of a proposed circle is supported by nearby edge pixels."""
    import numpy as np

    angles = np.linspace(0, 2 * math.pi, 72, endpoint=False)
    supported = np.zeros(len(angles), dtype=bool)
    for offset in range(-2, 3):
        xs = np.rint(x + (radius + offset) * np.cos(angles)).astype(int)
        ys = np.rint(y + (radius + offset) * np.sin(angles)).astype(int)
        valid = (
            (xs >= 0) & (xs < edges.shape[1])
            & (ys >= 0) & (ys < edges.shape[0])
        )
        supported[valid] |= edges[ys[valid], xs[valid]] > 0
    return float(supported.mean())


def _same_circle(first, second):
    """Compare circle candidates using center and radius tolerances."""
    smaller_radius = min(first["radius_px"], second["radius_px"])
    return (
        math.hypot(
            first["center"][0] - second["center"][0],
            first["center"][1] - second["center"][1],
        ) <= max(4.0, smaller_radius * 0.3)
        and abs(first["radius_px"] - second["radius_px"])
        <= max(3.0, smaller_radius * 0.15)
    )


def _line_projection(line):
    """Return a canonical axis and projected span for a line candidate."""
    x0, y0 = line["start"]
    x1, y1 = line["end"]
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length <= 0:
        return None
    ux, uy = dx / length, dy / length
    if ux < 0 or (abs(ux) < 1e-9 and uy < 0):
        ux, uy = -ux, -uy
    nx, ny = -uy, ux
    projections = (x0 * ux + y0 * uy, x1 * ux + y1 * uy)
    offsets = (x0 * nx + y0 * ny, x1 * nx + y1 * ny)
    return {
        "axis": (ux, uy),
        "normal": (nx, ny),
        "start": min(projections),
        "end": max(projections),
        "offset": sum(offsets) / 2,
        "length": length,
        "angle": math.degrees(math.atan2(uy, ux)) % 180,
    }


def _merge_line_segments(lines, tolerance_px):
    """Merge overlapping, near-collinear Hough segments from the same stroke."""
    merged = []
    ordered = sorted(
        lines,
        key=lambda line: (
            line["angle_deg"],
            (line["start"][0] + line["end"][0]) / 2,
            (line["start"][1] + line["end"][1]) / 2,
        ),
    )
    for candidate in ordered:
        candidate_projection = _line_projection(candidate)
        if candidate_projection is None:
            continue
        for index, existing in enumerate(merged):
            existing_projection = _line_projection(existing)
            delta = abs(candidate_projection["angle"] - existing_projection["angle"])
            delta = min(delta, 180 - delta)
            if delta > 2.0:
                continue
            ux, uy = existing_projection["axis"]
            nx, ny = existing_projection["normal"]
            candidate_offsets = [
                x * nx + y * ny for x, y in (candidate["start"], candidate["end"])
            ]
            offset = sum(candidate_offsets) / 2
            if abs(offset - existing_projection["offset"]) > tolerance_px:
                continue
            c0 = min(
                x * ux + y * uy for x, y in (candidate["start"], candidate["end"])
            )
            c1 = max(
                x * ux + y * uy for x, y in (candidate["start"], candidate["end"])
            )
            overlap = max(
                0.0,
                min(c1, existing_projection["end"])
                - max(c0, existing_projection["start"]),
            )
            shorter = min(c1 - c0, existing_projection["length"])
            gap = max(
                0.0,
                max(c0, existing_projection["start"])
                - min(c1, existing_projection["end"]),
            )
            if shorter <= 0 or (overlap / shorter < 0.6 and gap > tolerance_px):
                continue

            total_length = candidate_projection["length"] + existing_projection["length"]
            combined_offset = (
                offset * candidate_projection["length"]
                + existing_projection["offset"] * existing_projection["length"]
            ) / total_length
            start = min(c0, existing_projection["start"])
            end = max(c1, existing_projection["end"])
            merged_start = [ux * start + nx * combined_offset,
                            uy * start + ny * combined_offset]
            merged_end = [ux * end + nx * combined_offset,
                          uy * end + ny * combined_offset]
            merged[index] = {
                "start": merged_start,
                "end": merged_end,
                "length_px": end - start,
                "angle_deg": existing_projection["angle"],
            }
            break
        else:
            merged.append(candidate)

    return sorted(
        merged,
        key=lambda line: (
            round(line["angle_deg"], 2),
            round(min(line["start"][0], line["end"][0]), 2),
            round(min(line["start"][1], line["end"][1]), 2),
        ),
    )


def _fit_contour_circle(contour, np):
    """Fit a circle to a contour and report angular coverage and radial error."""
    points = contour.reshape(-1, 2).astype(float)
    if len(points) < 8:
        return None
    x, y = points[:, 0], points[:, 1]
    matrix = np.column_stack((2 * x, 2 * y, np.ones(len(points))))
    try:
        center_x, center_y, constant = np.linalg.lstsq(
            matrix, x * x + y * y, rcond=None
        )[0]
    except np.linalg.LinAlgError:
        return None
    radius_squared = constant + center_x * center_x + center_y * center_y
    if radius_squared <= 0:
        return None
    radius = math.sqrt(radius_squared)
    radial_errors = np.abs(np.hypot(x - center_x, y - center_y) - radius)
    if np.percentile(radial_errors, 90) > max(2.0, radius * 0.045):
        return None
    angles = np.sort(np.mod(np.arctan2(y - center_y, x - center_x), 2 * math.pi))
    gaps = np.diff(np.concatenate((angles, [angles[0] + 2 * math.pi])))
    coverage = 2 * math.pi - float(gaps.max())
    return {
        "center": (float(center_x), float(center_y)),
        "radius": radius,
        "coverage_degrees": math.degrees(coverage),
        "points": points,
    }


def _shape_area(points):
    """Calculate polygon area from an ordered list of points."""
    if len(points) < 3:
        return 0.0
    return abs(sum(
        points[index][0] * points[(index + 1) % len(points)][1]
        - points[(index + 1) % len(points)][0] * points[index][1]
        for index in range(len(points))
    )) / 2


def _same_shape(first, second):
    """Identify near-identical contour outlines from opposite sides of one stroke."""
    first_area, second_area = _shape_area(first), _shape_area(second)
    if min(first_area, second_area) <= 0:
        return False
    if min(first_area, second_area) / max(first_area, second_area) < 0.78:
        return False
    first_box = (
        min(point[0] for point in first), min(point[1] for point in first),
        max(point[0] for point in first), max(point[1] for point in first),
    )
    second_box = (
        min(point[0] for point in second), min(point[1] for point in second),
        max(point[0] for point in second), max(point[1] for point in second),
    )
    intersection = max(0.0, min(first_box[2], second_box[2]) - max(first_box[0], second_box[0]))
    intersection *= max(0.0, min(first_box[3], second_box[3]) - max(first_box[1], second_box[1]))
    union = (
        (first_box[2] - first_box[0]) * (first_box[3] - first_box[1])
        + (second_box[2] - second_box[0]) * (second_box[3] - second_box[1])
        - intersection
    )
    return union > 0 and intersection / union >= 0.78


def _circle_matches_slot(circle, slot):
    """Detect a Hough circle that is only one rounded end of a detected slot."""
    x0 = min(point[0] for point in slot)
    y0 = min(point[1] for point in slot)
    x1 = max(point[0] for point in slot)
    y1 = max(point[1] for point in slot)
    width, height = x1 - x0, y1 - y0
    short_side = min(width, height)
    long_side = max(width, height)
    if short_side <= 0 or long_side / short_side < 2.5:
        return False
    expected_radius = short_side / 2
    if abs(circle["radius_px"] - expected_radius) > max(4.0, expected_radius * 0.2):
        return False
    x, y = circle["center"]
    if width >= height:
        cap_centers = ((x0 + expected_radius, (y0 + y1) / 2),
                       (x1 - expected_radius, (y0 + y1) / 2))
    else:
        cap_centers = (((x0 + x1) / 2, y0 + expected_radius),
                       ((x0 + x1) / 2, y1 - expected_radius))
    return any(
        math.hypot(x - cap_x, y - cap_y) <= max(6.0, expected_radius * 0.3)
        for cap_x, cap_y in cap_centers
    )


def analyze_image(image, max_side=2200):
    """Detect likely drawing primitives and relationships in an image."""
    try:
        import cv2  # OpenCV supplies edge, line, circle, and contour algorithms.
        import numpy as np  # NumPy converts Pillow pixels to OpenCV arrays.
    except ImportError as exc:
        raise GeometryUnavailable(
            "Raster geometry needs OpenCV and NumPy. Install opencv-python-headless."
        ) from exc

    # Work at bounded resolution for CPU performance, then map detections back
    # to the original image's pixel coordinate system.
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    scale = min(1.0, max_side / max(height, width))
    if scale < 1:
        rgb = cv2.resize(
            rgb,
            (round(width * scale), round(height * scale)),
            interpolation=cv2.INTER_AREA,
        )
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    inverse_scale = 1 / scale

    # Hough line segments provide useful geometric evidence without inferring
    # real-world lengths or assigning semantic meaning to every line.
    detected_lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=math.pi / 180,
        threshold=45,
        minLineLength=max(18, round(min(gray.shape) * 0.025)),
        maxLineGap=max(4, round(min(gray.shape) * 0.01)),
    )
    lines = []
    if detected_lines is not None:
        for segment in detected_lines.reshape(-1, 4)[:400]:
            x1, y1, x2, y2 = (float(value) for value in segment)
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180
            lines.append({
                "start": [x1, y1],
                "end": [x2, y2],
                "length_px": math.hypot(x2 - x1, y2 - y1),
                "angle_deg": angle,
            })
    line_merge_tolerance = max(2.0, min(8.0, math.hypot(*gray.shape) * 0.008))
    lines = _merge_line_segments(lines, line_merge_tolerance)
    for line in lines:
        line["start"] = [coordinate * inverse_scale for coordinate in line["start"]]
        line["end"] = [coordinate * inverse_scale for coordinate in line["end"]]
        line["length_px"] *= inverse_scale
    parallel, perpendicular = _relationships(lines)

    # Circle candidates are filtered by edge support and near-duplicate
    # suppression because drawing text and overlapping views create false hits.
    detected_circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(12, round(min(gray.shape) * 0.045)),
        param1=100,
        param2=45,
        minRadius=max(4, round(min(gray.shape) * 0.008)),
        maxRadius=max(5, round(min(gray.shape) * 0.18)),
    )
    circles = []
    if detected_circles is not None:
        for x, y, radius in detected_circles[0][:300]:
            support = _circle_edge_support(edges, x, y, radius)
            if support < 0.35:
                continue
            candidate = {
                "center": [float(x * inverse_scale), float(y * inverse_scale)],
                "radius_px": float(radius * inverse_scale),
                "diameter_px": float(2 * radius * inverse_scale),
                "edge_support": support,
            }
            duplicate = any(_same_circle(candidate, existing) for existing in circles)
            if not duplicate:
                circles.append(candidate)
            if len(circles) >= 300:
                break
    circles.sort(key=lambda circle: circle["edge_support"], reverse=True)
    circles = circles[:120]

    # Contours provide polygon/rectangle/slot candidates; curved contours are
    # kept separately as possible arcs rather than exact CAD entities.
    contours, _ = cv2.findContours(
        edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )
    contours = list(contours)
    arc_candidates, polygons, rectangles, slots = [], [], [], []
    image_area = gray.shape[0] * gray.shape[1]
    contours.sort(key=lambda contour: cv2.boundingRect(contour))
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < image_area * 0.0002 or area > image_area * 0.9:
            continue
        perimeter = cv2.arcLength(contour, True)
        approximation = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        fitted = _fit_contour_circle(contour, np)
        x, y, width, height = cv2.boundingRect(contour)
        contour_aspect = max(width, height) / max(1, min(width, height))
        if fitted and fitted["coverage_degrees"] >= 330:
            center_x, center_y = fitted["center"]
            radius = fitted["radius"]
            support = _circle_edge_support(edges, center_x, center_y, radius)
            candidate = {
                "center": [center_x * inverse_scale, center_y * inverse_scale],
                "radius_px": radius * inverse_scale,
                "diameter_px": 2 * radius * inverse_scale,
                "edge_support": support,
            }
            if support >= 0.35 and not any(
                _same_circle(candidate, existing) for existing in circles
            ):
                circles.append(candidate)
            continue
        if (
            fitted
            and contour_aspect <= 3.5
            and 25 <= fitted["coverage_degrees"] < 330
        ):
            center = fitted["center"]
            radius = fitted["radius"]
            duplicate = any(
                math.hypot(center[0] - candidate["center"][0],
                               center[1] - candidate["center"][1])
                <= max(5.0, radius * 0.1)
                and abs(radius - candidate["radius"]) <= max(5.0, radius * 0.1)
                and abs(fitted["coverage_degrees"] - candidate["coverage"]) <= 35
                for candidate in arc_candidates
            )
            if not duplicate and len(arc_candidates) < 200:
                arc_points = fitted["points"][::max(1, len(fitted["points"]) // 80)]
                arc_candidates.append({
                    "center": center,
                    "radius": radius,
                    "coverage": fitted["coverage_degrees"],
                    "points": [
                        [float(point[0] * inverse_scale), float(point[1] * inverse_scale)]
                        for point in arc_points
                    ],
                })
            continue
        if len(approximation) < 3 or len(approximation) > 12:
            continue
        points = [
            [float(point[0][0] * inverse_scale), float(point[0][1] * inverse_scale)]
            for point in approximation
        ]
        if len(approximation) == 4 and cv2.isContourConvex(approximation):
            if not any(_same_shape(existing, points) for existing in rectangles):
                rectangles.append(points)
            continue
        rect = cv2.minAreaRect(contour)
        side_a, side_b = rect[1]
        if min(side_a, side_b) > 0:
            aspect_ratio = max(side_a, side_b) / min(side_a, side_b)
            fill_ratio = area / (side_a * side_b)
            if (
                aspect_ratio >= 2.5
                and len(approximation) >= 6
                and cv2.isContourConvex(approximation)
                and 0.82 <= fill_ratio <= 0.99
            ):
                if not any(_same_shape(existing, points) for existing in slots):
                    slots.append(points)
                continue
        if not any(_same_shape(existing, points) for existing in polygons):
            polygons.append(points)
        if len(polygons) >= 300:
            break

    arc_candidates.sort(
        key=lambda candidate: (
            round(candidate["center"][1], 2),
            round(candidate["center"][0], 2),
            round(candidate["radius"], 2),
        )
    )
    circles = [
        circle for circle in circles
        if not any(_circle_matches_slot(circle, slot) for slot in slots)
        and not any(
            math.hypot(
                circle["center"][0] - candidate["center"][0] * inverse_scale,
                circle["center"][1] - candidate["center"][1] * inverse_scale,
            ) <= max(5.0, circle["radius_px"] * 0.1)
            and abs(
                circle["radius_px"] - candidate["radius"] * inverse_scale
            ) <= max(5.0, circle["radius_px"] * 0.1)
            for candidate in arc_candidates
        )
    ]
    circles.sort(key=lambda circle: circle["edge_support"], reverse=True)
    circles = circles[:120]
    return {
        "units": "pixels",
        "lines": lines,
        "circles": circles,
        "arcs": [candidate["points"] for candidate in arc_candidates],
        "polygons": polygons,
        "rectangles": rectangles,
        "slots": slots,
        "parallel_line_pairs": parallel,
        "perpendicular_line_pairs": perpendicular,
        "repeated_circle_groups": _repeated_circle_groups(circles),
        "symmetry_candidates": _symmetry_candidates(circles),
        "scale_calibrated": False,
    }
