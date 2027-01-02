"""Conservative analysis of repeated circular CAD features.

A DXF CIRCLE does not by itself prove that the feature is a hole. This module
therefore reports grouped circular features as review suggestions only; it
never assigns a manufacturing meaning or invents a hole pattern.
"""
from __future__ import annotations

import math
from collections import defaultdict

from ..models import Finding


def _finite_circle(circle) -> bool:
    try:
        values = (*circle.center, circle.radius)
        return all(math.isfinite(float(value)) for value in values) and float(circle.radius) > 0
    except (TypeError, ValueError, AttributeError):
        return False


def _nearest_neighbor_distances(centers):
    centers = [getattr(c, 'center', c) for c in centers]
    centers = [getattr(c, 'center', c) for c in centers]
    centers = [getattr(c, 'center', c) for c in centers]
    distances = []
    for index, first in enumerate(centers):
        others = [
            math.hypot(first[0] - second[0], first[1] - second[1])
            for other_index, second in enumerate(centers)
            if other_index != index
        ]
        if others:
            distances.append(min(others))
    return distances

def _fit_circle_to_centers(centers):
    """Estimate a circle center and radius from feature center points."""
    if len(centers) < 3:
        return None

    mean_x = sum(point[0] for point in centers) / len(centers)
    mean_y = sum(point[1] for point in centers) / len(centers)

    a = [
        [2.0 * (x - mean_x), 2.0 * (y - mean_y)]
        for x, y in centers
    ]

    b = [
        x * x + y * y - mean_x * mean_x - mean_y * mean_y
        for x, y in centers
    ]

    sxx = sum(row[0] ** 2 for row in a)
    syy = sum(row[1] ** 2 for row in a)
    sxy = sum(row[0] * row[1] for row in a)

    sx_b = sum(row[0] * value for row, value in zip(a, b))
    sy_b = sum(row[1] * value for row, value in zip(a, b))

    determinant = sxx * syy - sxy * sxy

    if abs(determinant) <= 1e-12:
        return None

    center_x = (sx_b * syy - sy_b * sxy) / determinant
    center_y = (sy_b * sxx - sx_b * sxy) / determinant

    radius_values = [
        math.hypot(x - center_x, y - center_y)
        for x, y in centers
    ]

    radius = sum(radius_values) / len(radius_values)

    if radius <= 1e-9:
        return None

    max_deviation = max(
        abs(value - radius)
        for value in radius_values
    )

    return center_x, center_y, radius, max_deviation

def run_hole_pattern_intelligence(data, cfg) -> list[Finding]:
    """Summarize same-diameter circular groups for engineer review.

    This is intentionally a suggestion, not a missing-hole error. Circular
    entities can represent holes, bosses, counterbores, or other geometry.
    """
    settings = cfg.get("hole_intelligence", {})
    if not settings.get("enabled", True):
        return []

    tolerance = max(float(settings.get("diameter_tolerance", cfg.get("match_tolerance", 0.01))), 1e-9)
    min_count = max(2, int(settings.get("min_group_count", 2)))
    # Greedy diameter clustering avoids bin-edge problems from rounding a
    # diameter/tolerance ratio. Layer separation is deliberate.
    by_layer = defaultdict(list)
    for circle in getattr(data, "circles", ()):
        if _finite_circle(circle):
            by_layer[str(getattr(circle, "layer", "") or "")].append(circle)

    groups = []
    for layer, layer_circles in sorted(by_layer.items()):
        layer_groups = []
        for circle in sorted(layer_circles, key=lambda item: float(item.radius) * 2.0):
            diameter = float(circle.radius) * 2.0
            match = next((group for group in layer_groups
                          if abs(diameter - group["mean_diameter"]) <= tolerance), None)
            if match is None:
                layer_groups.append({"layer": layer, "circles": [circle], "mean_diameter": diameter})
            else:
                match["circles"].append(circle)
                match["mean_diameter"] = sum(float(item.radius) * 2.0 for item in match["circles"]) / len(match["circles"])
        groups.extend(layer_groups)

    findings = []
    group_number = 0
    for group in groups:
        layer, circles = group["layer"], group["circles"]
        if len(circles) < min_count:
            continue
        group_number += 1
        centers = [(float(c.center[0]), float(c.center[1])) for c in circles]
        diameter = sum(float(c.radius) * 2.0 for c in circles) / len(circles)
        xs = [point[0] for point in centers]
        ys = [point[1] for point in centers]
        nearest = _nearest_neighbor_distances(centers)
        centroid = (sum(xs) / len(xs), sum(ys) / len(ys))
        nearest_text = ", ".join(f"{value:.4g}" for value in nearest)

        findings.append(Finding(
            "SUGGESTION",
            "HI001",
            "Repeated circular features identified",
            (
                f"Found {len(circles)} circular entities with an average diameter "
                f"of {diameter:.4g} on layer '{layer or '(unnamed)'}'. These may be "
                "holes, bosses, counterbores, or other circular features. Verify the "
                "intended feature type, quantity, diameter, and position callouts."
            ),
            location=centroid,
            evidence=(
                f"count={len(circles)}; average_diameter={diameter:.8g}; "
                f"bbox=({min(xs):.8g},{min(ys):.8g},{max(xs):.8g},{max(ys):.8g}); "
                f"nearest_neighbor_distances=[{nearest_text}]"
            ),
            issue_id=f"HI001-{group_number:04d}",
            suggested_verification=(
                "Confirm whether these circular entities are holes or another feature, "
                "then compare their quantity and locations with the dimension callouts."
            ),
        ))

    # HI002: Detect approximately equally spaced linear circular patterns.
    position_tolerance = float(
        settings.get(
            "pattern_position_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )
    relative_spacing_tolerance = float(
        settings.get("pattern_spacing_relative_tolerance", 0.02)
    )

    for group_number, group in enumerate(groups, start=1):
        circles = group["circles"]

        # At least three features are needed to identify equal spacing.
        if len(circles) < 3:
            continue

        centers = [
            (float(circle.center[0]), float(circle.center[1]))
            for circle in circles
        ]

        # Find the two most distant centers to estimate the pattern direction.
        farthest_pair = max(
            (
                (first, second)
                for index, first in enumerate(centers)
                for second in centers[index + 1:]
            ),
            key=lambda pair: math.hypot(
                pair[1][0] - pair[0][0],
                pair[1][1] - pair[0][1]
            )
        )

        first, last = farthest_pair
        dx = last[0] - first[0]
        dy = last[1] - first[1]
        length = math.hypot(dx, dy)

        if length <= 1e-9:
            continue

        # Check whether all centers lie approximately on one straight line.
        perpendicular_distances = [
            abs(dx * (point[1] - first[1]) -
                dy * (point[0] - first[0])) / length
            for point in centers
        ]

        if max(perpendicular_distances) > position_tolerance:
            continue

        # Project the centers onto the estimated pattern direction.
        projections = sorted(
            (
                (point[0] - first[0]) * dx +
                (point[1] - first[1]) * dy
            ) / length
            for point in centers
        )

        gaps = [
            projections[index + 1] - projections[index]
            for index in range(len(projections) - 1)
        ]

        if not gaps or min(gaps) <= 1e-9:
            continue

        average_gap = sum(gaps) / len(gaps)
        spacing_tolerance = max(
            position_tolerance,
            average_gap * relative_spacing_tolerance
        )

        if any(
            abs(gap - average_gap) > spacing_tolerance
            for gap in gaps
        ):
            continue

        centroid = (
            sum(point[0] for point in centers) / len(centers),
            sum(point[1] for point in centers) / len(centers)
        )

        findings.append(Finding(
            "SUGGESTION",
            "HI002",
            "Possible equally spaced circular pattern",
            (
                f"Found {len(circles)} similar circular entities arranged "
                f"approximately in a straight line with an average center "
                f"spacing of {average_gap:.4g}. Verify the intended pattern "
                "and its position dimensions in the original drawing."
            ),
            location=centroid,
            evidence=(
                f"layer={group['layer']}; "
                f"average_spacing={average_gap:.8g}; "
                f"gaps={[round(gap, 8) for gap in gaps]}; "
                f"max_perpendicular_deviation="
                f"{max(perpendicular_distances):.8g}"
            ),
            issue_id=f"HI002-{group_number:04d}",
            suggested_verification=(
                "Check the center-to-center spacing dimensions and confirm "
                "that the repeated features are intended to form a linear pattern."
            ),
        ))

    # HI003: Detect circular arrangements of similar circular features.
    pattern_circle_tolerance = float(
        settings.get(
            "pattern_circle_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )

    for group_number, group in enumerate(groups, start=1):
        circles = group["circles"]

        if len(circles) < 3:
            continue

        centers = [
            (float(circle.center[0]), float(circle.center[1]))
            for circle in circles
        ]

        fitted = _fit_circle_to_centers(centers)

        if fitted is None:
            continue

        center_x, center_y, pitch_radius, deviation = fitted

        if deviation > pattern_circle_tolerance:
            continue

        findings.append(Finding(
            "SUGGESTION",
            "HI003",
            "Possible circular arrangement of repeated features",
            (
                f"Found {len(circles)} similar circular entities that appear "
                f"to lie on a common pitch circle with estimated radius "
                f"{pitch_radius:.4g}. Verify the intended arrangement and "
                "position dimensions in the original drawing."
            ),
            location=(center_x, center_y),
            evidence=(
                f"layer={group['layer']}; "
                f"pitch_radius={pitch_radius:.8g}; "
                f"maximum_radial_deviation={deviation:.8g}"
            ),
            issue_id=f"HI003-{group_number:04d}",
            suggested_verification=(
                "Check whether the features are intended to form a circular "
                "pattern and verify the pitch-circle diameter and angular spacing."
            ),
        ))

    # HI004: Detect possible duplicate circular entities.
    duplicate_center_tolerance = float(
        settings.get(
            "duplicate_center_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )

    duplicate_diameter_tolerance = float(
        settings.get(
            "duplicate_diameter_tolerance",
            settings.get("diameter_tolerance", 0.01)
        )
    )

    processed_pairs = set()
    duplicate_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        for index, first in enumerate(layer_circles):
            for second_index in range(index + 1, len(layer_circles)):
                second = layer_circles[second_index]

                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                diameter_difference = abs(
                    float(first.radius) * 2.0 -
                    float(second.radius) * 2.0
                )

                if (
                    center_distance > duplicate_center_tolerance
                    or diameter_difference > duplicate_diameter_tolerance
                ):
                    continue

                pair = (id(first), id(second))

                if pair in processed_pairs:
                    continue

                processed_pairs.add(pair)
                duplicate_number += 1

                duplicate_center = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                average_diameter = (
                    float(first.radius) + float(second.radius)
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI004",
                    "Possible duplicate circular entities",
                    (
                        f"Two circular entities on layer '{layer or '(unnamed)'}' "
                        f"have nearly identical centers and an average diameter "
                        f"of {average_diameter:.4g}. Verify whether these are "
                        "intentional overlapping entities or duplicate CAD geometry."
                    ),
                    location=duplicate_center,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"diameter_difference={diameter_difference:.8g}; "
                        f"average_diameter={average_diameter:.8g}"
                    ),
                    issue_id=f"HI004-{duplicate_number:04d}",
                    suggested_verification=(
                        "Inspect both circular entities in the CAD drawing and "
                        "confirm whether the overlapping geometry is intentional."
                    ),
                ))

    # HI005: Detect concentric circular features with different diameters.
    concentric_center_tolerance = float(
        settings.get(
            "concentric_center_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )

    concentric_diameter_tolerance = float(
        settings.get(
            "concentric_diameter_tolerance",
            settings.get("diameter_tolerance", 0.01)
        )
    )

    concentric_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        for index, first in enumerate(layer_circles):
            for second in layer_circles[index + 1:]:
                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                diameter_first = float(first.radius) * 2.0
                diameter_second = float(second.radius) * 2.0
                diameter_difference = abs(
                    diameter_first - diameter_second
                )

                # Same diameter is handled by HI004.
                if diameter_difference <= concentric_diameter_tolerance:
                    continue

                if center_distance > concentric_center_tolerance:
                    continue

                concentric_number += 1

                center = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI005",
                    "Possible concentric circular features",
                    (
                        f"Two circular entities on layer '{layer or '(unnamed)'}' "
                        f"have approximately the same center but different "
                        f"diameters ({diameter_first:.4g} and "
                        f"{diameter_second:.4g}). Verify whether these represent "
                        "an intentional stepped or concentric feature."
                    ),
                    location=center,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"diameters=({diameter_first:.8g}, "
                        f"{diameter_second:.8g})"
                    ),
                    issue_id=f"HI005-{concentric_number:04d}",
                    suggested_verification=(
                        "Check the drawing dimensions and section view to "
                        "confirm the intended concentric feature geometry."
                    ),
                ))

    # HI006: Detect inconsistent spacing between circular features.
    spacing_ratio_threshold = float(
        settings.get("spacing_ratio_threshold", 1.25)
    )

    spacing_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        if len(layer_circles) < 3:
            continue

        centers = [
            (
                float(circle.center[0]),
                float(circle.center[1])
            )
            for circle in layer_circles
        ]

        # Use the farthest pair to estimate the main direction.
        best_pair = None
        best_distance = 0.0

        for i in range(len(centers)):
            for j in range(i + 1, len(centers)):
                distance = math.hypot(
                    centers[j][0] - centers[i][0],
                    centers[j][1] - centers[i][1]
                )

                if distance > best_distance:
                    best_distance = distance
                    best_pair = (i, j)

        if best_pair is None or best_distance <= 0:
            continue

        first = centers[best_pair[0]]
        second = centers[best_pair[1]]

        dx = (second[0] - first[0]) / best_distance
        dy = (second[1] - first[1]) / best_distance

        # Check that all centers approximately lie on the same line.
        line_tolerance = float(
            settings.get(
                "spacing_line_tolerance",
                cfg.get("match_tolerance", 0.01)
            )
        )

        distances_from_line = []

        for x, y in centers:
            perpendicular_distance = abs(
                (x - first[0]) * dy -
                (y - first[1]) * dx
            )
            distances_from_line.append(perpendicular_distance)

        if max(distances_from_line) > line_tolerance:
            continue

        # Sort centers by their position along the estimated direction.
        projections = sorted(
            (x - first[0]) * dx + (y - first[1]) * dy
            for x, y in centers
        )

        gaps = [
            projections[i + 1] - projections[i]
            for i in range(len(projections) - 1)
        ]

        if len(gaps) < 2:
            continue

        if any(gap <= line_tolerance for gap in gaps):
            continue

        smallest_gap = min(gaps)
        largest_gap = max(gaps)

        spacing_ratio = largest_gap / smallest_gap

        if spacing_ratio <= spacing_ratio_threshold:
            continue

        spacing_number += 1

        findings.append(Finding(
            "SUGGESTION",
            "HI006",
            "Inconsistent spacing between circular features",
            (
                f"{len(centers)} circular entities on layer "
                f"'{layer or '(unnamed)'}' appear approximately aligned, "
                f"but their spacing is inconsistent. "
                f"The spacing ratio is {spacing_ratio:.3f}. "
                "Verify the intended feature positions."
            ),
            location=first,
            evidence=(
                f"gaps={[round(gap, 6) for gap in gaps]}; "
                f"spacing_ratio={spacing_ratio:.6g}"
            ),
            issue_id=f"HI006-{spacing_number:04d}",
            suggested_verification=(
                "Check the drawing dimensions and position callouts "
                "to confirm the intended spacing between circular features."
            ),
        ))

    # HI007: Detect inconsistent diameters in approximately aligned circles.
    diameter_ratio_threshold = float(
        settings.get("diameter_ratio_threshold", 1.25)
    )

    diameter_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        if len(layer_circles) < 3:
            continue

        centers = [
            (
                float(circle.center[0]),
                float(circle.center[1])
            )
            for circle in layer_circles
        ]

        diameters = [
            float(circle.radius) * 2.0
            for circle in layer_circles
        ]

        if any(diameter <= 0 for diameter in diameters):
            continue

        # Find the farthest pair to estimate the alignment direction.
        best_pair = None
        best_distance = 0.0

        for i in range(len(centers)):
            for j in range(i + 1, len(centers)):
                distance = math.hypot(
                    centers[j][0] - centers[i][0],
                    centers[j][1] - centers[i][1]
                )

                if distance > best_distance:
                    best_distance = distance
                    best_pair = (i, j)

        if best_pair is None or best_distance <= 0:
            continue

        first = centers[best_pair[0]]
        second = centers[best_pair[1]]

        dx = (second[0] - first[0]) / best_distance
        dy = (second[1] - first[1]) / best_distance

        line_tolerance = float(
            settings.get(
                "spacing_line_tolerance",
                cfg.get("match_tolerance", 0.01)
            )
        )

        perpendicular_distances = [
            abs(
                (x - first[0]) * dy -
                (y - first[1]) * dx
            )
            for x, y in centers
        ]

        if max(perpendicular_distances) > line_tolerance:
            continue

        # Check whether the circles are separated along the line.
        projections = sorted(
            (x - first[0]) * dx + (y - first[1]) * dy
            for x, y in centers
        )

        gaps = [
            projections[i + 1] - projections[i]
            for i in range(len(projections) - 1)
        ]

        if any(gap <= line_tolerance for gap in gaps):
            continue

        smallest_diameter = min(diameters)
        largest_diameter = max(diameters)

        diameter_ratio = (
            largest_diameter / smallest_diameter
        )

        if diameter_ratio <= diameter_ratio_threshold:
            continue

        diameter_number += 1

        findings.append(Finding(
            "SUGGESTION",
            "HI007",
            "Inconsistent diameters in aligned circular features",
            (
                f"{len(layer_circles)} approximately aligned circular "
                f"entities on layer '{layer or '(unnamed)'}' have "
                f"different diameters. The diameter ratio is "
                f"{diameter_ratio:.3f}. Verify whether these "
                "differences are intentional."
            ),
            location=first,
            evidence=(
                f"diameters={[round(d, 6) for d in diameters]}; "
                f"diameter_ratio={diameter_ratio:.6g}"
            ),
            issue_id=f"HI007-{diameter_number:04d}",
            suggested_verification=(
                "Compare the circular feature diameters with the "
                "drawing dimensions and manufacturing requirements."
            ),
        ))

    # HI008: Detect overlapping or nearly touching circular features.
    boundary_tolerance = float(
        settings.get(
            "circle_boundary_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )

    overlap_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        for index, first in enumerate(layer_circles):
            for second in layer_circles[index + 1:]:

                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                radius_first = float(first.radius)
                radius_second = float(second.radius)

                if radius_first <= 0 or radius_second <= 0:
                    continue

                radius_sum = radius_first + radius_second
                radius_difference = abs(
                    radius_first - radius_second
                )

                # Ignore concentric circles; HI005 handles them.
                if center_distance <= boundary_tolerance:
                    continue

                # Positive gap means separate boundaries.
                # Negative gap means the circles overlap.
                boundary_gap = center_distance - radius_sum

                # Ignore circles that are clearly separate.
                if boundary_gap > boundary_tolerance:
                    continue

                overlap_number += 1

                midpoint = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                if boundary_gap < -boundary_tolerance:
                    relationship = "overlap"
                else:
                    relationship = "nearly touch"

                findings.append(Finding(
                    "SUGGESTION",
                    "HI008",
                    "Circular feature boundaries overlap or nearly touch",
                    (
                        f"Two circular entities on layer "
                        f"'{layer or '(unnamed)'}' have boundaries "
                        f"that {relationship}. Verify whether this "
                        "geometry is intentional."
                    ),
                    location=midpoint,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"radii=({radius_first:.8g}, "
                        f"{radius_second:.8g}); "
                        f"boundary_gap={boundary_gap:.8g}"
                    ),
                    issue_id=f"HI008-{overlap_number:04d}",
                    suggested_verification=(
                        "Check the drawing geometry and dimensions "
                        "to confirm whether the circular features "
                        "are intended to overlap or remain separate."
                    ),
                ))

    # HI009: Detect near-duplicate circular features.
    near_center_tolerance = float(
        settings.get(
            "near_duplicate_center_tolerance",
            cfg.get("match_tolerance", 0.01) * 2.0
        )
    )

    near_diameter_tolerance = float(
        settings.get(
            "near_duplicate_diameter_tolerance",
            cfg.get("match_tolerance", 0.01) * 2.0
        )
    )

    near_duplicate_number = 0

    for layer, layer_circles in sorted(by_layer.items()):
        for index, first in enumerate(layer_circles):
            for second in layer_circles[index + 1:]:

                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                diameter_first = float(first.radius) * 2.0
                diameter_second = float(second.radius) * 2.0

                diameter_difference = abs(
                    diameter_first - diameter_second
                )

                # Exact duplicates are already handled by HI004.
                if center_distance == 0 and diameter_difference == 0:
                    continue

                if center_distance > near_center_tolerance:
                    continue

                if diameter_difference > near_diameter_tolerance:
                    continue

                near_duplicate_number += 1

                midpoint = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI009",
                    "Possible near-duplicate circular features",
                    (
                        f"Two circular entities on layer "
                        f"'{layer or '(unnamed)'}' have very similar "
                        "center positions and diameters. They may "
                        "represent duplicate or unintended geometry."
                    ),
                    location=midpoint,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"diameters=({diameter_first:.8g}, "
                        f"{diameter_second:.8g}); "
                        f"diameter_difference="
                        f"{diameter_difference:.8g}"
                    ),
                    issue_id=f"HI009-{near_duplicate_number:04d}",
                    suggested_verification=(
                        "Inspect the circular entities and confirm "
                        "whether both features are intentionally present."
                    ),
                ))

    # HI010: Detect circular features outside a closed outline.
    outline_layers = {
        str(layer).upper()
        for layer in cfg.get(
            "outline_layers",
            ["OUTLINE", "0", "VISIBLE"]
        )
    }

    closed_outlines = []

    for polyline in getattr(data, "polylines", ()):
        if not getattr(polyline, "closed", False):
            continue

        layer = str(getattr(polyline, "layer", "")).upper()

        if layer not in outline_layers:
            continue

        vertices = getattr(polyline, "vertices", ())
        bulges = getattr(polyline, "bulges", ())

        if len(vertices) < 3:
            continue

        if any(
            abs(float(bulge)) > 1e-9
            for bulge in bulges
        ):
            continue

        try:
            points = [
                (float(point[0]), float(point[1]))
                for point in vertices
            ]
        except (TypeError, ValueError, IndexError):
            continue

        if not all(
            math.isfinite(x) and math.isfinite(y)
            for x, y in points
        ):
            continue

        closed_outlines.append(points)

    # Avoid guessing when the drawing has multiple candidate outlines.
    if len(closed_outlines) == 1:
        outline = closed_outlines[0]

        boundary_tolerance = float(
            settings.get(
                "circle_boundary_tolerance",
                cfg.get("match_tolerance", 0.01)
            )
        )

        if not math.isfinite(boundary_tolerance) or boundary_tolerance < 0:
            boundary_tolerance = 0.01

        def point_inside_polygon(point, polygon):
            x, y = point
            inside = False

            for index, first in enumerate(polygon):
                second = polygon[(index + 1) % len(polygon)]

                x1, y1 = first
                x2, y2 = second

                if (y1 > y) != (y2 > y):
                    crossing_x = (
                        x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                    )

                    if x < crossing_x:
                        inside = not inside

            return inside

        outside_number = 0

        for circle in getattr(data, "circles", ()):
            if not _finite_circle(circle):
                continue

            cx = float(circle.center[0])
            cy = float(circle.center[1])
            radius = float(circle.radius)

            if not point_inside_polygon((cx, cy), outline):
                outside_number += 1

                findings.append(Finding(
                    "SUGGESTION",
                    "HI010",
                    "Circular feature outside drawing outline",
                    (
                        f"A circular entity on layer "
                        f"'{getattr(circle, 'layer', '') or '(unnamed)'}' "
                        "has its center outside the closed outline. "
                        "Verify its position."
                    ),
                    location=(cx, cy),
                    evidence=(
                        f"center=({cx:.8g}, {cy:.8g}); "
                        f"radius={radius:.8g}; "
                        f"outline_layer="
                        f"{getattr(
                            next(
                                (
                                    p for p in data.polylines
                                    if getattr(p, 'closed', False)
                                    and str(getattr(p, 'layer', '')).upper()
                                    in outline_layers
                                ),
                                None
                            ),
                            'layer',
                            ''
                        )}"
                    ),
                    issue_id=f"HI010-{outside_number:04d}",
                    suggested_verification=(
                        "Inspect the circular feature against the "
                        "closed drawing outline."
                    ),
                ))

    # HI011: Detect circular features close to the drawing outline.
    if len(closed_outlines) == 1:
        outline = closed_outlines[0]

        proximity_limit = float(
            settings.get("circle_boundary_proximity", 2.0)
        )

        if not math.isfinite(proximity_limit) or proximity_limit <= 0:
            proximity_limit = 2.0

        near_boundary_number = 0

        for circle in getattr(data, "circles", ()):
            if not _finite_circle(circle):
                continue

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            if not point_inside_polygon((cx, cy), outline):
                continue

            distances = []

            for index, first in enumerate(outline):
                second = outline[(index + 1) % len(outline)]

                dx = second[0] - first[0]
                dy = second[1] - first[1]
                length_squared = dx * dx + dy * dy

                if length_squared <= 1e-18:
                    continue

                projection = (
                    (cx - first[0]) * dx +
                    (cy - first[1]) * dy
                ) / length_squared

                projection = max(0.0, min(1.0, projection))

                closest_x = first[0] + projection * dx
                closest_y = first[1] + projection * dy

                distances.append(
                    math.hypot(cx - closest_x, cy - closest_y)
                )

            if not distances:
                continue

            boundary_distance = min(distances)

            if boundary_distance > proximity_limit:
                continue

            near_boundary_number += 1

            findings.append(Finding(
                "SUGGESTION",
                "HI011",
                "Circular feature near drawing outline",
                (
                    "A circular feature has its center close to "
                    "the closed drawing outline. Verify its clearance."
                ),
                location=(cx, cy),
                evidence=(
                    f"center=({cx:.8g}, {cy:.8g}); "
                    f"boundary_distance={boundary_distance:.8g}; "
                    f"proximity_limit={proximity_limit:.8g}"
                ),
                issue_id=f"HI011-{near_boundary_number:04d}",
                suggested_verification=(
                    "Check the circular feature's clearance from "
                    "the intended drawing profile."
                ),
            ))

    # HI012: Detect circular features with unusually large diameters.
    circles_by_layer = defaultdict(list)

    for circle in getattr(data, "circles", ()):
        if not _finite_circle(circle):
            continue

        layer = str(getattr(circle, "layer", "")).upper()
        diameter = 2.0 * float(circle.radius)

        if diameter > 0:
            circles_by_layer[layer].append((circle, diameter))

    diameter_ratio_limit = float(
        settings.get("large_circle_diameter_ratio", 3.0)
    )

    if (
        not math.isfinite(diameter_ratio_limit)
        or diameter_ratio_limit <= 1.0
    ):
        diameter_ratio_limit = 3.0

    large_circle_number = 0

    for layer, circle_items in circles_by_layer.items():
        if len(circle_items) < 3:
            continue

        diameters = sorted(
            diameter for _, diameter in circle_items
        )

        median_diameter = diameters[len(diameters) // 2]

        if median_diameter <= 0:
            continue

        for circle, diameter in circle_items:
            ratio = diameter / median_diameter

            if ratio < diameter_ratio_limit:
                continue

            large_circle_number += 1

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            findings.append(Finding(
                "SUGGESTION",
                "HI012",
                "Circular feature has unusually large diameter",
                (
                    f"A circular entity on layer '{layer or '(unnamed)'}' "
                    "has a diameter considerably larger than the "
                    "layer's median circular feature diameter. "
                    "Verify whether this difference is intentional."
                ),
                location=(cx, cy),
                evidence=(
                    f"diameter={diameter:.8g}; "
                    f"median_diameter={median_diameter:.8g}; "
                    f"ratio={ratio:.4g}"
                ),
                issue_id=f"HI012-{large_circle_number:04d}",
                suggested_verification=(
                    "Check the diameter and intended purpose "
                    "of this circular feature."
                ),
            ))

    # HI013: Detect circular features with unusually small diameters.
    small_circle_ratio_limit = float(
        settings.get("small_circle_diameter_ratio", 0.33)
    )

    if (
        not math.isfinite(small_circle_ratio_limit)
        or not 0 < small_circle_ratio_limit < 1
    ):
        small_circle_ratio_limit = 0.33

    small_circle_number = 0

    for layer, circle_items in circles_by_layer.items():
        if len(circle_items) < 3:
            continue

        diameters = sorted(
            diameter for _, diameter in circle_items
        )

        median_diameter = diameters[len(diameters) // 2]

        if median_diameter <= 0:
            continue

        for circle, diameter in circle_items:
            ratio = diameter / median_diameter

            if ratio > small_circle_ratio_limit:
                continue

            small_circle_number += 1

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            findings.append(Finding(
                "SUGGESTION",
                "HI013",
                "Circular feature has unusually small diameter",
                (
                    f"A circular entity on layer '{layer or '(unnamed)'}' "
                    "has a diameter considerably smaller than the "
                    "layer's median circular feature diameter. "
                    "Verify whether this difference is intentional."
                ),
                location=(cx, cy),
                evidence=(
                    f"diameter={diameter:.8g}; "
                    f"median_diameter={median_diameter:.8g}; "
                    f"ratio={ratio:.4g}"
                ),
                issue_id=f"HI013-{small_circle_number:04d}",
                suggested_verification=(
                    "Check the diameter and intended purpose "
                    "of this circular feature."
                ),
            ))

    # HI014: Detect unusually small spacing between circular features.
    spacing_ratio_limit = float(
        settings.get("minimum_circle_spacing_ratio", 0.5)
    )

    if (
        not math.isfinite(spacing_ratio_limit)
        or spacing_ratio_limit <= 0
    ):
        spacing_ratio_limit = 0.5

    close_spacing_number = 0
    spacing_tolerance = max(tolerance, 1e-9)

    for layer, circle_items in circles_by_layer.items():
        if len(circle_items) < 2:
            continue

        for index, (first, first_diameter) in enumerate(circle_items):
            for second, second_diameter in circle_items[index + 1:]:
                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                boundary_gap = (
                    center_distance
                    - float(first.radius)
                    - float(second.radius)
                )

                if boundary_gap <= spacing_tolerance:
                    continue

                reference_diameter = min(
                    first_diameter,
                    second_diameter
                )

                if reference_diameter <= 0:
                    continue

                spacing_ratio = boundary_gap / reference_diameter

                if spacing_ratio >= spacing_ratio_limit:
                    continue

                close_spacing_number += 1

                midpoint = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI014",
                    "Circular features have unusually small spacing",
                    (
                        f"Two circular entities on layer "
                        f"'{layer or '(unnamed)'}' have a small "
                        "positive boundary gap relative to their "
                        "diameters. Verify the intended spacing."
                    ),
                    location=midpoint,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"boundary_gap={boundary_gap:.8g}; "
                        f"reference_diameter={reference_diameter:.8g}; "
                        f"spacing_ratio={spacing_ratio:.4g}"
                    ),
                    issue_id=f"HI014-{close_spacing_number:04d}",
                    suggested_verification=(
                        "Check the minimum clearance and spacing "
                        "between the two circular features."
                    ),
                ))

    # HI015: Detect unusually close circular feature centers.
    center_spacing_ratio_limit = float(
        settings.get("minimum_center_spacing_ratio", 1.0)
    )

    if (
        not math.isfinite(center_spacing_ratio_limit)
        or center_spacing_ratio_limit <= 0
    ):
        center_spacing_ratio_limit = 1.0

    close_center_number = 0

    for layer, circle_items in circles_by_layer.items():
        if len(circle_items) < 3:
            continue

        for index, (first, first_diameter) in enumerate(circle_items):
            for second, second_diameter in circle_items[index + 1:]:
                center_distance = math.hypot(
                    float(first.center[0]) - float(second.center[0]),
                    float(first.center[1]) - float(second.center[1])
                )

                reference_diameter = min(
                    first_diameter,
                    second_diameter
                )

                if reference_diameter <= 0:
                    continue

                spacing_ratio = center_distance / reference_diameter

                if spacing_ratio >= center_spacing_ratio_limit:
                    continue

                close_center_number += 1

                midpoint = (
                    (
                        float(first.center[0]) +
                        float(second.center[0])
                    ) / 2.0,
                    (
                        float(first.center[1]) +
                        float(second.center[1])
                    ) / 2.0
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI015",
                    "Circular feature centers are unusually close",
                    (
                        f"Two circular entities on layer "
                        f"'{layer or '(unnamed)'}' have a small "
                        "center-to-center distance relative to "
                        "their diameters. Verify their placement."
                    ),
                    location=midpoint,
                    evidence=(
                        f"center_distance={center_distance:.8g}; "
                        f"reference_diameter={reference_diameter:.8g}; "
                        f"spacing_ratio={spacing_ratio:.4g}"
                    ),
                    issue_id=f"HI015-{close_center_number:04d}",
                    suggested_verification=(
                        "Verify the center locations and intended "
                        "spacing of both circular features."
                    ),
                ))

    # HI016: Detect unusually tight clusters of circular features.
    cluster_ratio_limit = float(
        settings.get("circle_cluster_distance_ratio", 1.5)
    )

    if (
        not math.isfinite(cluster_ratio_limit)
        or cluster_ratio_limit <= 0
    ):
        cluster_ratio_limit = 1.5

    cluster_number = 0

    for layer, circle_items in circles_by_layer.items():
        if len(circle_items) < 3:
            continue

        centers = [
            (
                float(circle.center[0]),
                float(circle.center[1])
            )
            for circle, _ in circle_items
        ]

        nearest_distances = _nearest_neighbor_distances(centers)

        if len(nearest_distances) < 3:
            continue

        median_nearest = sorted(nearest_distances)[
            len(nearest_distances) // 2
        ]

        if median_nearest <= 1e-9:
            continue

        cluster_distances = [
            distance
            for distance in nearest_distances
            if distance <= median_nearest * cluster_ratio_limit
        ]

        if len(cluster_distances) < 3:
            continue

        cluster_number += 1

        findings.append(Finding(
            "SUGGESTION",
            "HI016",
            "Compact cluster of circular features detected",
            (
                f"Circular entities on layer '{layer or '(unnamed)'}' "
                "contain a group with relatively short nearest-neighbor "
                "distances. Verify whether the grouping is intentional."
            ),
            evidence=(
                f"feature_count={len(circle_items)}; "
                f"median_nearest_distance={median_nearest:.8g}; "
                f"cluster_feature_count={len(cluster_distances)}"
            ),
            issue_id=f"HI016-{cluster_number:04d}",
            suggested_verification=(
                "Review the circular feature positions and confirm "
                "whether the apparent cluster is intentional."
            ),
        ))

    # HI017: Detect circular features unusually close to the origin.
    origin_distance_limit = float(
        settings.get("circle_origin_distance_limit", 1.0)
    )

    if (
        not math.isfinite(origin_distance_limit)
        or origin_distance_limit <= 0
    ):
        origin_distance_limit = 1.0

    origin_feature_number = 0

    for circle in getattr(data, "circles", ()):
        if not _finite_circle(circle):
            continue

        cx = float(circle.center[0])
        cy = float(circle.center[1])

        origin_distance = math.hypot(cx, cy)

        if origin_distance > origin_distance_limit:
            continue

        origin_feature_number += 1

        findings.append(Finding(
            "SUGGESTION",
            "HI017",
            "Circular feature located near drawing origin",
            (
                "A circular entity is located unusually close to "
                "the drawing coordinate origin. This may be intentional; "
                "verify its position."
            ),
            location=(cx, cy),
            evidence=(
                f"center=({cx:.8g}, {cy:.8g}); "
                f"origin_distance={origin_distance:.8g}; "
                f"limit={origin_distance_limit:.8g}"
            ),
            issue_id=f"HI017-{origin_feature_number:04d}",
            suggested_verification=(
                "Confirm that the circular feature's position "
                "relative to the drawing origin is intentional."
            ),
        ))

    # HI018: Detect approximately aligned circular features.
    alignment_tolerance = float(
        settings.get("circle_alignment_tolerance", 0.01)
    )

    if (
        not math.isfinite(alignment_tolerance)
        or alignment_tolerance <= 0
    ):
        alignment_tolerance = 0.01

    circles_by_layer = defaultdict(list)

    for circle in getattr(data, "circles", ()):
        if not _finite_circle(circle):
            continue

        circles_by_layer[getattr(circle, "layer", "")].append(circle)

    alignment_number = 0

    for layer, circles in circles_by_layer.items():
        if len(circles) < 3:
            continue

        for axis in ("x", "y"):
            coordinates = [
                float(circle.center[0] if axis == "x" else circle.center[1])
                for circle in circles
            ]

            if max(coordinates) - min(coordinates) > alignment_tolerance:
                continue

            alignment_number += 1

            findings.append(Finding(
                "SUGGESTION",
                "HI018",
                "Circular features are approximately aligned",
                (
                    f"At least three circular features on layer '{layer}' "
                    f"have nearly the same {axis.upper()} coordinate. "
                    "Verify whether this alignment is intentional."
                ),
                location=(
                    float(circles[0].center[0]),
                    float(circles[0].center[1]),
                ),
                evidence=(
                    f"layer={layer}; axis={axis.upper()}; "
                    f"coordinate_range={max(coordinates) - min(coordinates):.8g}; "
                    f"tolerance={alignment_tolerance:.8g}; "
                    f"circle_count={len(circles)}"
                ),
                issue_id=f"HI018-{alignment_number:04d}",
                suggested_verification=(
                    "Check the circular feature center coordinates "
                    "and confirm the intended alignment."
                ),
            ))

    # HI019: Detect unusually large nearest-neighbor spacing.
    spacing_ratio_limit = float(
        settings.get("circle_large_spacing_ratio", 3.0)
    )

    if (
        not math.isfinite(spacing_ratio_limit)
        or spacing_ratio_limit <= 1.0
    ):
        spacing_ratio_limit = 3.0

    large_spacing_number = 0

    for layer, circles in circles_by_layer.items():
        if len(circles) < 3:
            continue

        nearest_distances = _nearest_neighbor_distances(circles)

        if len(nearest_distances) < 3:
            continue

        typical_spacing = sum(nearest_distances) / len(nearest_distances)

        if not math.isfinite(typical_spacing) or typical_spacing <= 0:
            continue

        for index, circle in enumerate(circles):
            distances = [
                math.hypot(
                    float(circle.center[0]) - float(other.center[0]),
                    float(circle.center[1]) - float(other.center[1]),
                )
                for other_index, other in enumerate(circles)
                if other_index != index
            ]

            if not distances:
                continue

            nearest_spacing = min(distances)

            if nearest_spacing <= typical_spacing * spacing_ratio_limit:
                continue

            large_spacing_number += 1

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            findings.append(Finding(
                "SUGGESTION",
                "HI019",
                "Circular feature has unusually large spacing",
                (
                    f"A circular feature on layer '{layer}' has a "
                    "nearest-neighbor distance much larger than the "
                    "typical spacing on that layer. Verify its position."
                ),
                location=(cx, cy),
                evidence=(
                    f"layer={layer}; nearest_spacing={nearest_spacing:.8g}; "
                    f"typical_spacing={typical_spacing:.8g}; "
                    f"ratio={nearest_spacing / typical_spacing:.8g}; "
                    f"limit={spacing_ratio_limit:.8g}"
                ),
                issue_id=f"HI019-{large_spacing_number:04d}",
                suggested_verification=(
                    "Check the feature position and its intended spacing "
                    "relative to neighboring circular features."
                ),
            ))

    # HI020: Detect circular features below the configured minimum radius.
    minimum_circle_radius = float(
        settings.get("minimum_circle_radius", 0.0)
    )

    if (
        math.isfinite(minimum_circle_radius)
        and minimum_circle_radius > 0
    ):
        small_circle_number = 0

        for circle in getattr(data, "circles", ()):
            if not _finite_circle(circle):
                continue

            radius = float(circle.radius)

            if radius >= minimum_circle_radius:
                continue

            small_circle_number += 1

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            findings.append(Finding(
                "SUGGESTION",
                "HI020",
                "Circular feature below minimum radius",
                (
                    f"A circular feature on layer "
                    f"'{getattr(circle, 'layer', '')}' has a radius "
                    "below the configured minimum. Verify its size."
                ),
                location=(cx, cy),
                evidence=(
                    f"radius={radius:.8g}; "
                    f"minimum_radius={minimum_circle_radius:.8g}"
                ),
                issue_id=f"HI020-{small_circle_number:04d}",
                suggested_verification=(
                    "Check the circle radius against the drawing "
                    "requirements and configured minimum."
                ),
            ))

    # HI021: Detect circular features above the configured maximum radius.
    maximum_circle_radius = float(
        settings.get("maximum_circle_radius", 0.0)
    )

    if (
        math.isfinite(maximum_circle_radius)
        and maximum_circle_radius > 0
    ):
        large_circle_number = 0

        for circle in getattr(data, "circles", ()):
            if not _finite_circle(circle):
                continue

            radius = float(circle.radius)

            if radius <= maximum_circle_radius:
                continue

            large_circle_number += 1

            cx = float(circle.center[0])
            cy = float(circle.center[1])

            findings.append(Finding(
                "SUGGESTION",
                "HI021",
                "Circular feature above maximum radius",
                (
                    f"A circular feature on layer "
                    f"'{getattr(circle, 'layer', '')}' has a radius "
                    "above the configured maximum. Verify its size."
                ),
                location=(cx, cy),
                evidence=(
                    f"radius={radius:.8g}; "
                    f"maximum_radius={maximum_circle_radius:.8g}"
                ),
                issue_id=f"HI021-{large_circle_number:04d}",
                suggested_verification=(
                    "Check the circle radius against the drawing "
                    "requirements and configured maximum."
                ),
            ))

    # HI022: Detect similar-sized circles with widely separated centers.
    diameter_tolerance = float(
        settings.get("circle_similar_diameter_tolerance", 0.01)
    )
    spacing_ratio_limit = float(
        settings.get("circle_separated_spacing_ratio", 3.0)
    )

    if (
        not math.isfinite(diameter_tolerance)
        or diameter_tolerance < 0
    ):
        diameter_tolerance = 0.01

    if (
        not math.isfinite(spacing_ratio_limit)
        or spacing_ratio_limit <= 1.0
    ):
        spacing_ratio_limit = 3.0

    separated_circle_number = 0

    for layer, circles in circles_by_layer.items():
        if len(circles) < 3:
            continue

        nearest_distances = _nearest_neighbor_distances(circles)

        if not nearest_distances:
            continue

        typical_spacing = sum(nearest_distances) / len(nearest_distances)

        if not math.isfinite(typical_spacing) or typical_spacing <= 0:
            continue

        for i, circle_a in enumerate(circles):
            for circle_b in circles[i + 1:]:
                radius_a = float(circle_a.radius)
                radius_b = float(circle_b.radius)

                if abs(radius_a - radius_b) > diameter_tolerance:
                    continue

                center_distance = math.hypot(
                    float(circle_a.center[0]) - float(circle_b.center[0]),
                    float(circle_a.center[1]) - float(circle_b.center[1]),
                )

                if center_distance <= typical_spacing * spacing_ratio_limit:
                    continue

                separated_circle_number += 1

                cx = (
                    float(circle_a.center[0]) +
                    float(circle_b.center[0])
                ) / 2.0
                cy = (
                    float(circle_a.center[1]) +
                    float(circle_b.center[1])
                ) / 2.0

                findings.append(Finding(
                    "SUGGESTION",
                    "HI022",
                    "Similar-sized circular features are widely separated",
                    (
                        f"Two similar-sized circular features on layer "
                        f"'{layer}' have centers farther apart than the "
                        "configured spacing ratio. Verify their placement."
                    ),
                    location=(cx, cy),
                    evidence=(
                        f"layer={layer}; center_distance={center_distance:.8g}; "
                        f"typical_spacing={typical_spacing:.8g}; "
                        f"ratio={center_distance / typical_spacing:.8g}; "
                        f"diameter_difference={abs(radius_a - radius_b) * 2:.8g}"
                    ),
                    issue_id=f"HI022-{separated_circle_number:04d}",
                    suggested_verification=(
                        "Review both circular feature positions and confirm "
                        "that their separation is intentional."
                    ),
                ))

    # HI023: Detect duplicate circular features across different layers.
    duplicate_tolerance = float(
        settings.get("match_tolerance", 0.01)
    )

    if (
        not math.isfinite(duplicate_tolerance)
        or duplicate_tolerance < 0
    ):
        duplicate_tolerance = 0.01

    cross_layer_duplicate_number = 0
    all_circles = [
        circle
        for circle in getattr(data, "circles", ())
        if _finite_circle(circle)
    ]

    for i, circle_a in enumerate(all_circles):
        for circle_b in all_circles[i + 1:]:
            layer_a = getattr(circle_a, "layer", "")
            layer_b = getattr(circle_b, "layer", "")

            if layer_a == layer_b:
                continue

            center_distance = math.hypot(
                float(circle_a.center[0]) - float(circle_b.center[0]),
                float(circle_a.center[1]) - float(circle_b.center[1]),
            )

            radius_difference = abs(
                float(circle_a.radius) - float(circle_b.radius)
            )

            if (
                center_distance > duplicate_tolerance
                or radius_difference > duplicate_tolerance
            ):
                continue

            cross_layer_duplicate_number += 1

            cx = (
                float(circle_a.center[0]) +
                float(circle_b.center[0])
            ) / 2.0
            cy = (
                float(circle_a.center[1]) +
                float(circle_b.center[1])
            ) / 2.0

            findings.append(Finding(
                "SUGGESTION",
                "HI023",
                "Duplicate circular features across layers",
                (
                    "Two circular entities on different layers have "
                    "nearly identical centers and radii. They may "
                    "represent duplicated geometry."
                ),
                location=(cx, cy),
                evidence=(
                    f"layer_a={layer_a}; layer_b={layer_b}; "
                    f"center_distance={center_distance:.8g}; "
                    f"radius_difference={radius_difference:.8g}; "
                    f"tolerance={duplicate_tolerance:.8g}"
                ),
                issue_id=f"HI023-{cross_layer_duplicate_number:04d}",
                suggested_verification=(
                    "Check whether the overlapping circular entities "
                    "on different layers are intentional."
                ),
            ))

    # HI028: Detect circular features with unusually large
    # center spacing relative to their diameters.
    diameter_spacing_ratio = float(
        settings.get("circle_spacing_to_diameter_ratio", 10.0)
    )

    if (
        not math.isfinite(diameter_spacing_ratio)
        or diameter_spacing_ratio <= 1.0
    ):
        diameter_spacing_ratio = 10.0

    large_diameter_spacing_number = 0

    for layer, circles in circles_by_layer.items():
        if len(circles) < 2:
            continue

        for i, circle_a in enumerate(circles):
            for circle_b in circles[i + 1:]:
                radius_a = float(circle_a.radius)
                radius_b = float(circle_b.radius)

                if radius_a <= 0 or radius_b <= 0:
                    continue

                center_distance = math.hypot(
                    float(circle_a.center[0]) - float(circle_b.center[0]),
                    float(circle_a.center[1]) - float(circle_b.center[1]),
                )

                average_diameter = radius_a + radius_b

                if average_diameter <= 0:
                    continue

                spacing_ratio = center_distance / average_diameter

                if spacing_ratio <= diameter_spacing_ratio:
                    continue

                large_diameter_spacing_number += 1

                cx = (
                    float(circle_a.center[0]) +
                    float(circle_b.center[0])
                ) / 2.0
                cy = (
                    float(circle_a.center[1]) +
                    float(circle_b.center[1])
                ) / 2.0

                findings.append(Finding(
                    "SUGGESTION",
                    "HI028",
                    "Circular features have large relative spacing",
                    (
                        f"Two circular features on layer '{layer}' "
                        "have a center distance that is large compared "
                        "with their average diameter. Verify their placement."
                    ),
                    location=(cx, cy),
                    evidence=(
                        f"layer={layer}; "
                        f"center_distance={center_distance:.8g}; "
                        f"average_diameter={average_diameter:.8g}; "
                        f"spacing_ratio={spacing_ratio:.8g}; "
                        f"limit={diameter_spacing_ratio:.8g}"
                    ),
                    issue_id=(
                        f"HI028-{large_diameter_spacing_number:04d}"
                    ),
                    suggested_verification=(
                        "Review the spacing between the circular features "
                        "against the intended drawing layout."
                    ),
                ))

    # HI027: Detect concentric circular features across different layers.
    cross_layer_center_tolerance = float(
        settings.get(
            "concentric_center_tolerance",
            cfg.get("match_tolerance", 0.01)
        )
    )

    cross_layer_diameter_tolerance = float(
        settings.get(
            "concentric_diameter_tolerance",
            settings.get("diameter_tolerance", 0.01)
        )
    )

    if (
        not math.isfinite(cross_layer_center_tolerance)
        or cross_layer_center_tolerance < 0
    ):
        cross_layer_center_tolerance = 0.01

    if (
        not math.isfinite(cross_layer_diameter_tolerance)
        or cross_layer_diameter_tolerance < 0
    ):
        cross_layer_diameter_tolerance = 0.01

    cross_layer_concentric_number = 0

    for index, circle_a in enumerate(all_circles):
        for circle_b in all_circles[index + 1:]:
            layer_a = str(getattr(circle_a, "layer", ""))
            layer_b = str(getattr(circle_b, "layer", ""))

            if layer_a == layer_b:
                continue

            center_distance = math.hypot(
                float(circle_a.center[0]) - float(circle_b.center[0]),
                float(circle_a.center[1]) - float(circle_b.center[1])
            )

            diameter_a = 2.0 * float(circle_a.radius)
            diameter_b = 2.0 * float(circle_b.radius)

            diameter_difference = abs(diameter_a - diameter_b)

            if center_distance > cross_layer_center_tolerance:
                continue

            # Equal diameters are handled by HI023.
            if diameter_difference <= cross_layer_diameter_tolerance:
                continue

            cross_layer_concentric_number += 1

            cx = (
                float(circle_a.center[0]) +
                float(circle_b.center[0])
            ) / 2.0

            cy = (
                float(circle_a.center[1]) +
                float(circle_b.center[1])
            ) / 2.0

            findings.append(Finding(
                "SUGGESTION",
                "HI027",
                "Concentric circular features across different layers",
                (
                    "Two circular entities on different layers have "
                    "approximately the same center but different "
                    "diameters. Verify whether they represent an "
                    "intentional stepped or concentric feature."
                ),
                location=(cx, cy),
                evidence=(
                    f"layer_a={layer_a}; layer_b={layer_b}; "
                    f"diameters=({diameter_a:.8g}, {diameter_b:.8g}); "
                    f"center_distance={center_distance:.8g}"
                ),
                issue_id=f"HI027-{cross_layer_concentric_number:04d}",
                suggested_verification=(
                    "Check the drawing dimensions and section view "
                    "to confirm the intended concentric geometry."
                ),
            ))

    # HI024: Detect non-positive or invalid circle radii.
    for circle in data.circles:
        try:
            radius = float(circle.radius)
            center = tuple(float(value) for value in circle.center)

            if not all(math.isfinite(value) for value in center):
                continue

            if not math.isfinite(radius) or radius <= 0:
                findings.append(
                    Finding(
                        "WARNING",
                        "HI024",
                        "Invalid circular feature radius",
                        (
                            "A circular feature has a non-positive or "
                            "invalid radius. Please verify the circle geometry."
                        ),
                        location=(
                            float(circle.center[0]),
                            float(circle.center[1])
                        ),
                        evidence=f"radius={radius!r}",
                        issue_id="HI024",
                        suggested_verification=(
                            "Check the circle radius in the original CAD drawing."
                        ),
                    )
                )
        except (TypeError, ValueError, AttributeError):
            continue

    # HI025: Detect nearby circular features with significantly different diameters.
    diameter_difference_ratio = float(
        settings.get("nearby_circle_diameter_ratio", 2.0)
    )
    nearby_distance_ratio = float(
        settings.get("nearby_circle_distance_ratio", 3.0)
    )

    if (
        not math.isfinite(diameter_difference_ratio)
        or diameter_difference_ratio <= 1.0
    ):
        diameter_difference_ratio = 2.0

    if (
        not math.isfinite(nearby_distance_ratio)
        or nearby_distance_ratio <= 0
    ):
        nearby_distance_ratio = 3.0

    nearby_diameter_number = 0

    for layer, circles in circles_by_layer.items():
        if len(circles) < 2:
            continue

        for i, circle_a in enumerate(circles):
            for circle_b in circles[i + 1:]:
                radius_a = float(circle_a.radius)
                radius_b = float(circle_b.radius)

                smaller_radius = min(radius_a, radius_b)
                larger_radius = max(radius_a, radius_b)

                if smaller_radius <= 0:
                    continue

                diameter_ratio = larger_radius / smaller_radius

                if diameter_ratio < diameter_difference_ratio:
                    continue

                center_distance = math.hypot(
                    float(circle_a.center[0]) - float(circle_b.center[0]),
                    float(circle_a.center[1]) - float(circle_b.center[1]),
                )

                nearby_limit = (
                    (radius_a + radius_b) * nearby_distance_ratio
                )

                if center_distance > nearby_limit:
                    continue

                nearby_diameter_number += 1

                midpoint = (
                    (
                        float(circle_a.center[0]) +
                        float(circle_b.center[0])
                    ) / 2.0,
                    (
                        float(circle_a.center[1]) +
                        float(circle_b.center[1])
                    ) / 2.0,
                )

                findings.append(Finding(
                    "SUGGESTION",
                    "HI025",
                    "Nearby circular features have significantly different diameters",
                    (
                        f"Two nearby circular features on layer "
                        f"'{layer}' have a diameter ratio of "
                        f"{diameter_ratio:.3f}. Verify their dimensions "
                        "and intended design."
                    ),
                    location=midpoint,
                    evidence=(
                        f"layer={layer}; diameter_ratio={diameter_ratio:.6g}; "
                        f"center_distance={center_distance:.8g}"
                    ),
                    issue_id=f"HI025-{nearby_diameter_number:04d}",
                    suggested_verification=(
                        "Compare both circular feature diameters with "
                        "the drawing dimensions and design requirements."
                    ),
                ))

    # HI026: Detect circles whose circumference extends beyond the outline.
    if len(closed_outlines) == 1:
        outline = closed_outlines[0]

        crossing_tolerance = float(
            settings.get(
                "circle_boundary_tolerance",
                cfg.get("match_tolerance", 0.01)
            )
        )

        if (
            not math.isfinite(crossing_tolerance)
            or crossing_tolerance < 0
        ):
            crossing_tolerance = 0.01

        crossing_number = 0

        for circle in getattr(data, "circles", ()):
            if not _finite_circle(circle):
                continue

            cx = float(circle.center[0])
            cy = float(circle.center[1])
            radius = float(circle.radius)

            if not point_inside_polygon((cx, cy), outline):
                continue

            distances = []

            for index, first in enumerate(outline):
                second = outline[(index + 1) % len(outline)]

                dx = second[0] - first[0]
                dy = second[1] - first[1]
                length_squared = dx * dx + dy * dy

                if length_squared <= 1e-18:
                    continue

                projection = (
                    (cx - first[0]) * dx +
                    (cy - first[1]) * dy
                ) / length_squared

                projection = max(0.0, min(1.0, projection))

                closest_x = first[0] + projection * dx
                closest_y = first[1] + projection * dy

                distances.append(
                    math.hypot(cx - closest_x, cy - closest_y)
                )

            if not distances:
                continue

            boundary_distance = min(distances)

            if radius <= boundary_distance + crossing_tolerance:
                continue

            crossing_number += 1

            findings.append(Finding(
                "SUGGESTION",
                "HI026",
                "Circular feature extends beyond drawing outline",
                (
                    "A circular feature has its center inside the "
                    "closed outline, but its circumference extends "
                    "beyond the boundary. Verify its placement."
                ),
                location=(cx, cy),
                evidence=(
                    f"center=({cx:.8g}, {cy:.8g}); "
                    f"radius={radius:.8g}; "
                    f"boundary_distance={boundary_distance:.8g}; "
                    f"crossing_tolerance={crossing_tolerance:.8g}"
                ),
                issue_id=f"HI026-{crossing_number:04d}",
                suggested_verification=(
                    "Check the complete circular feature against "
                    "the drawing outline and required edge clearance."
                ),
            ))

    # HI029: Detect invalid circular feature center coordinates.
    invalid_center_number = 0

    for circle in data.circles:
        try:
            raw_center = getattr(circle, "center", None)

            if raw_center is None:
                center = ()
            else:
                center = tuple(float(value) for value in raw_center)

            if (
                len(center) != 2
                or not all(math.isfinite(value) for value in center)
            ):
                invalid_center_number += 1

                findings.append(
                    Finding(
                        "WARNING",
                        "HI029",
                        "Invalid circular feature center coordinates",
                        (
                            "A circular feature has missing, malformed, "
                            "or non-finite center coordinates. "
                            "Please verify its geometry."
                        ),
                        evidence=f"center={raw_center!r}",
                        issue_id=(
                            f"HI029-{invalid_center_number:04d}"
                        ),
                        suggested_verification=(
                            "Check the circle center coordinates "
                            "in the original CAD drawing."
                        ),
                    )
                )

        except (TypeError, ValueError, AttributeError):
            invalid_center_number += 1

            findings.append(
                Finding(
                    "WARNING",
                    "HI029",
                    "Invalid circular feature center coordinates",
                    (
                        "A circular feature has center coordinates "
                        "that cannot be interpreted as numeric values."
                    ),
                    evidence=(
                        f"center={getattr(circle, 'center', None)!r}"
                    ),
                    issue_id=(
                        f"HI029-{invalid_center_number:04d}"
                    ),
                    suggested_verification=(
                        "Check the circle center coordinates "
                        "in the original CAD drawing."
                    ),
                )
            )

    # HI030: Detect uneven angular spacing in circular patterns.
    angular_spacing_tolerance = float(
        settings.get("angular_spacing_tolerance_degrees", 5.0)
    )

    if angular_spacing_tolerance >= 0:
        angular_pattern_number = 0

        for group in groups:
            circles = group["circles"]

            if len(circles) < 3:
                continue

            centers = [
                (float(circle.center[0]), float(circle.center[1]))
                for circle in circles
            ]

            fitted = _fit_circle_to_centers(centers)

            if fitted is None:
                continue

            center_x, center_y, pitch_radius, deviation = fitted

            if (
                pitch_radius <= 1e-9
                or deviation > pattern_circle_tolerance
            ):
                continue

            angles = sorted(
                math.degrees(
                    math.atan2(y - center_y, x - center_x)
                ) % 360.0
                for x, y in centers
            )

            angular_gaps = [
                angles[index + 1] - angles[index]
                for index in range(len(angles) - 1)
            ]

            angular_gaps.append(
                360.0 - angles[-1] + angles[0]
            )

            ideal_gap = 360.0 / len(angles)

            maximum_deviation = max(
                abs(gap - ideal_gap)
                for gap in angular_gaps
            )

            if maximum_deviation <= angular_spacing_tolerance:
                continue

            angular_pattern_number += 1

            findings.append(
                Finding(
                    "SUGGESTION",
                    "HI030",
                    "Uneven angular spacing in circular pattern",
                    (
                        f"Circular features on layer '{group['layer']}' "
                        "appear to lie on a common pitch circle, but "
                        "their angular spacing is not approximately equal. "
                        "Verify the intended angular dimensions."
                    ),
                    location=(center_x, center_y),
                    evidence=(
                        f"feature_count={len(circles)}; "
                        f"ideal_gap={ideal_gap:.4f} degrees; "
                        f"actual_gaps="
                        f"{[round(gap, 4) for gap in angular_gaps]}; "
                        f"maximum_deviation="
                        f"{maximum_deviation:.4f} degrees"
                    ),
                    issue_id=(
                        f"HI030-{angular_pattern_number:04d}"
                    ),
                    suggested_verification=(
                        "Compare the angular positions of the circular "
                        "features with the original drawing dimensions."
                    ),
                )
            )

    return findings
