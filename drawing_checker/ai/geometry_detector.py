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
            x1, y1, x2, y2 = (float(value) * inverse_scale for value in segment)
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180
            lines.append({
                "start": [x1, y1],
                "end": [x2, y2],
                "length_px": math.hypot(x2 - x1, y2 - y1),
                "angle_deg": angle,
            })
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
            duplicate = any(
                math.hypot(
                    candidate["center"][0] - existing["center"][0],
                    candidate["center"][1] - existing["center"][1],
                ) <= max(4.0, min(candidate["radius_px"], existing["radius_px"]) * 0.3)
                and abs(candidate["radius_px"] - existing["radius_px"])
                <= max(3.0, min(candidate["radius_px"], existing["radius_px"]) * 0.15)
                for existing in circles
            )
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
    arcs, polygons, rectangles, slots = [], [], [], []
    image_area = gray.shape[0] * gray.shape[1]
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < image_area * 0.0002 or area > image_area * 0.9:
            continue
        perimeter = cv2.arcLength(contour, True)
        approximation = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        circularity = 4 * math.pi * area / (perimeter * perimeter) if perimeter else 0
        if len(approximation) > 12 and 0.12 <= circularity < 0.88:
            points = [
                [float(point[0][0] * inverse_scale), float(point[0][1] * inverse_scale)]
                for point in approximation[::max(1, len(approximation) // 80)]
            ]
            arcs.append(points)
            if len(arcs) >= 200:
                break
            continue
        if len(approximation) < 3 or len(approximation) > 12:
            continue
        points = [
            [float(point[0][0] * inverse_scale), float(point[0][1] * inverse_scale)]
            for point in approximation
        ]
        polygons.append(points)
        if len(approximation) == 4 and cv2.isContourConvex(approximation):
            rectangles.append(points)
            rect = cv2.minAreaRect(contour)
            side_a, side_b = rect[1]
            if min(side_a, side_b) > 0 and max(side_a, side_b) / min(side_a, side_b) >= 2.5:
                slots.append(points)
        if len(polygons) >= 300:
            break

    return {
        "units": "pixels",
        "lines": lines,
        "circles": circles,
        "arcs": arcs,
        "polygons": polygons,
        "rectangles": rectangles,
        "slots": slots,
        "parallel_line_pairs": parallel,
        "perpendicular_line_pairs": perpendicular,
        "repeated_circle_groups": _repeated_circle_groups(circles),
        "symmetry_candidates": _symmetry_candidates(circles),
        "scale_calibrated": False,
    }
