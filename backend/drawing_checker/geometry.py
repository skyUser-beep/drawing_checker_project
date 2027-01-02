"""Check CAD dimensions and geometry for common drawing issues."""
import re
import math
from .models import Finding

DIA_RE = re.compile(r"(?:Ø|⌀|%%c|DIA\.?|φ)\s*([\d.]+)", re.I)


def _stated_diameters(data):
    """Read diameter values from text callouts such as ``Ø12`` or ``2X %%c12``."""
    vals = []
    for t in data.texts:
        for m in DIA_RE.finditer(t.text):
            try:
                vals.append(float(m.group(1)))
            except ValueError:
                pass
    return vals

def _find_open_outline_endpoints(data, cfg, tol):
    """Find unconnected endpoints on configured outline layers."""
    outline_layers = {
        str(layer).upper()
        for layer in cfg.get("outline_layers", ["OUTLINE", "0", "VISIBLE"])
    }

    endpoints = []

    # LINE entities contribute their start and end points.
    for line in data.lines:
        if line.layer.upper() in outline_layers:
            endpoints.extend([line.start, line.end])

    # Open polylines contribute their first and last vertices.
    for poly in data.polylines:
        if poly.layer.upper() in outline_layers and not poly.closed:
            if len(poly.vertices) >= 2:
                endpoints.extend([poly.vertices[0], poly.vertices[-1]])

    # ARC entities contribute their calculated end points.
    for arc in data.arcs:
        if arc.layer.upper() not in outline_layers:
            continue

        start = math.radians(arc.start_angle)
        end = math.radians(arc.end_angle)

        p1 = (
            arc.center[0] + arc.radius * math.cos(start),
            arc.center[1] + arc.radius * math.sin(start),
        )
        p2 = (
            arc.center[0] + arc.radius * math.cos(end),
            arc.center[1] + arc.radius * math.sin(end),
        )

        endpoints.extend([p1, p2])

    # Merge endpoints that are within the drawing tolerance.
    nodes = []

    for point in endpoints:
        matched = False

        for node in nodes:
            distance = math.hypot(
                point[0] - node[0],
                point[1] - node[1],
            )

            if distance <= tol:
                node[2] += 1
                matched = True
                break

        if not matched:
            nodes.append([point[0], point[1], 1])

    # A node connected to only one entity is a possible open endpoint.
    return [
        (node[0], node[1])
        for node in nodes
        if node[2] == 1
    ]

def _find_duplicate_lines(data, cfg):
    """Find identical line segments within tolerance on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    seen = []
    duplicates = []
    starts = {}
    ends = {}

    def cell(point):
        x, y = point
        if not math.isfinite(x) or not math.isfinite(y):
            return None
        scaled_x, scaled_y = x / tol, y / tol
        if not math.isfinite(scaled_x) or not math.isfinite(scaled_y):
            return None
        return math.floor(scaled_x), math.floor(scaled_y)

    def candidates(index, layer, point):
        point_cell = cell(point)
        if point_cell is None:
            return set()
        x, y = point_cell
        found = set()
        for offset_x in (-1, 0, 1):
            for offset_y in (-1, 0, 1):
                found.update(index.get((layer, x + offset_x, y + offset_y), ()))
        return found

    for line in data.lines:
        start = line.start
        end = line.end
        layer = str(line.layer).upper()

        is_duplicate = False
        candidate_indices = candidates(starts, layer, start)
        candidate_indices.update(candidates(ends, layer, start))
        for previous_index in sorted(candidate_indices):
            previous_layer, p_start, p_end = seen[previous_index]

            # Compare endpoints in their original direction.
            direct_match = (
                math.hypot(
                    start[0] - p_start[0],
                    start[1] - p_start[1],
                ) <= tol
                and
                math.hypot(
                    end[0] - p_end[0],
                    end[1] - p_end[1],
                ) <= tol
            )

            # Also compare with reversed endpoint direction.
            reverse_match = (
                math.hypot(
                    start[0] - p_end[0],
                    start[1] - p_end[1],
                ) <= tol
                and
                math.hypot(
                    end[0] - p_start[0],
                    end[1] - p_start[1],
                ) <= tol
            )

            if direct_match or reverse_match:
                is_duplicate = True
                break

        if is_duplicate:
            duplicates.append(line)
        else:
            seen_index = len(seen)
            seen.append((layer, start, end))
            start_cell = cell(start)
            end_cell = cell(end)
            if start_cell is not None:
                starts.setdefault((layer, *start_cell), []).append(seen_index)
            if end_cell is not None:
                ends.setdefault((layer, *end_cell), []).append(seen_index)

    return duplicates


def _find_duplicate_polylines(data, cfg):
    """Find duplicate straight polylines on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if tol <= 0:
        tol = 0.01

    def has_curves(polyline):
        return any(
            abs(bulge) > 1e-9
            for bulge in polyline.bulges
        )

    def points_match(first, second):
        if len(first) != len(second):
            return False

        return all(
            math.hypot(
                p1[0] - p2[0],
                p1[1] - p2[1],
            ) <= tol
            for p1, p2 in zip(first, second)
        )

    def equivalent(first, second):
        if first.closed != second.closed:
            return False

        a = first.vertices
        b = second.vertices

        if len(a) != len(b):
            return False

        if not a:
            return False

        # Open polylines: compare forward and reverse order.
        if not first.closed:
            return (
                points_match(a, b)
                or points_match(a, list(reversed(b)))
            )

        # Closed polylines: allow different starting vertices.
        count = len(a)

        for offset in range(count):
            rotated = b[offset:] + b[:offset]

            if points_match(a, rotated):
                return True

        # Also allow reversed direction and different start.
        reversed_b = list(reversed(b))

        for offset in range(count):
            rotated = (
                reversed_b[offset:] +
                reversed_b[:offset]
            )

            if points_match(a, rotated):
                return True

        return False

    seen = []
    duplicates = []

    for polyline in data.polylines:
        if has_curves(polyline):
            continue

        layer = str(polyline.layer).upper()

        is_duplicate = False

        for previous_layer, previous in seen:
            if layer != previous_layer:
                continue

            if equivalent(previous, polyline):
                is_duplicate = True
                break

        if is_duplicate:
            duplicates.append(polyline)
        else:
            seen.append((layer, polyline))

    return duplicates

def _segments_intersect(a, b, c, d, tol):
    """Check whether two straight segments intersect within tolerance."""

    def orientation(p1, p2, p3):
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        length = math.hypot(dx, dy)

        if length <= tol:
            return None

        cross = (
            dx * (p3[1] - p1[1])
            - dy * (p3[0] - p1[0])
        )

        return cross / length

    def on_segment(p1, p2, point):
        return (
            min(p1[0], p2[0]) - tol <= point[0]
            <= max(p1[0], p2[0]) + tol
            and
            min(p1[1], p2[1]) - tol <= point[1]
            <= max(p1[1], p2[1]) + tol
        )

    o1 = orientation(a, b, c)
    o2 = orientation(a, b, d)
    o3 = orientation(c, d, a)
    o4 = orientation(c, d, b)

    if None in (o1, o2, o3, o4):
        return False

    if (
        ((o1 > tol and o2 < -tol) or
         (o1 < -tol and o2 > tol))
        and
        ((o3 > tol and o4 < -tol) or
         (o3 < -tol and o4 > tol))
    ):
        return True

    if abs(o1) <= tol and on_segment(a, b, c):
        return True

    if abs(o2) <= tol and on_segment(a, b, d):
        return True

    if abs(o3) <= tol and on_segment(c, d, a):
        return True

    if abs(o4) <= tol and on_segment(c, d, b):
        return True

    return False

def _find_self_intersecting_polylines(data, cfg):
    """Find straight polylines that intersect themselves."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol < 0:
        tol = 0.01

    results = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 4:
            continue

        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        segments = [
            (vertices[i], vertices[i + 1])
            for i in range(count - 1)
        ]

        if polyline.closed:
            segments.append((vertices[-1], vertices[0]))

        total = len(segments)
        found = False

        for i in range(total):
            for j in range(i + 1, total):
                if j == i + 1:
                    continue

                if polyline.closed and i == 0 and j == total - 1:
                    continue

                if _segments_intersect(
                    segments[i][0],
                    segments[i][1],
                    segments[j][0],
                    segments[j][1],
                    tol,
                ):
                    results.append((polyline, i, j))
                    found = True
                    break

            if found:
                break

    return results

def _find_narrow_clearance_closed_polylines(data, cfg):
    """Find the minimum narrow clearance in each closed polyline."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    clearance_threshold = tol
    findings = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if not polyline.closed or count < 4:
            continue

        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        segments = [
            (vertices[i], vertices[(i + 1) % count])
            for i in range(count)
        ]

        best_finding = None

        for i in range(count):
            for j in range(i + 1, count):
                if j == i + 1:
                    continue

                if i == 0 and j == count - 1:
                    continue

                a, b = segments[i]
                c, d = segments[j]

                if _segments_intersect(a, b, c, d, 0.0):
                    continue

                distance = min(
                    _point_to_segment_distance(a, c, d),
                    _point_to_segment_distance(b, c, d),
                    _point_to_segment_distance(c, a, b),
                    _point_to_segment_distance(d, a, b),
                )

                if 0 < distance <= clearance_threshold:
                    if (
                        best_finding is None
                        or distance < best_finding[3]
                    ):
                        best_finding = (
                            polyline, i, j, distance
                        )

        if best_finding is not None:
            findings.append(best_finding)

    return findings

def _find_short_polyline_segments(data, cfg):
    """Find zero-length or unusually short straight polyline segments."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    short_segments = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 2:
            continue

        segment_count = count if polyline.closed else count - 1

        for i in range(segment_count):
            j = (i + 1) % count

            # Skip curved segments; their endpoint distance is a chord.
            bulges = polyline.bulges
            bulge = bulges[i] if i < len(bulges) else 0.0

            if abs(bulge) > 1e-9:
                continue

            start = vertices[i]
            end = vertices[j]

            length = math.hypot(
                end[0] - start[0],
                end[1] - start[1],
            )

            if 0 < length <= tol:
                short_segments.append((polyline, i, length))

    return short_segments


def _find_duplicate_polyline_vertices(data):
    """Find exactly repeated consecutive vertices in polylines."""
    duplicates = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 2:
            continue

        segment_count = count if polyline.closed else count - 1

        for i in range(segment_count):
            j = (i + 1) % count

            start = vertices[i]
            end = vertices[j]

            if start[0] == end[0] and start[1] == end[1]:
                duplicates.append((polyline, i, j))

    return duplicates   

def _find_invalid_closed_polylines(data):
    """Find closed polylines with fewer than three distinct vertices."""
    invalid = []

    for polyline in data.polylines:
        if not polyline.closed:
            continue

        distinct_vertices = {
            (vertex[0], vertex[1])
            for vertex in polyline.vertices
        }

        if len(distinct_vertices) < 3:
            invalid.append((polyline, len(distinct_vertices)))

    return invalid

def _find_nonconsecutive_duplicate_vertices(data):
    """Find repeated non-consecutive vertices in polylines."""
    duplicates = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        for i in range(count):
            for j in range(i + 1, count):
                # Skip consecutive vertices.
                if j == i + 1:
                    continue

                # Skip the normal closing connection.
                if polyline.closed and i == 0 and j == count - 1:
                    continue

                first = vertices[i]
                second = vertices[j]

                if first[0] == second[0] and first[1] == second[1]:
                    duplicates.append((polyline, i, j))

    return duplicates

def _find_zero_area_closed_polylines(data, cfg):
    """Find closed straight-segment polylines with near-zero enclosed area."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    area_tolerance = tol * tol
    invalid = []

    for polyline in data.polylines:
        if not polyline.closed:
            continue

        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        # Skip curved polylines; straight vertex area is not accurate for them.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        area_sum = 0.0

        for i in range(count):
            j = (i + 1) % count

            x1, y1 = vertices[i]
            x2, y2 = vertices[j]

            area_sum += (x1 * y2) - (x2 * y1)

        area = abs(area_sum) / 2.0

        if area <= area_tolerance:
            invalid.append((polyline, area))

    return invalid

def _find_small_area_ratio_polylines(data, cfg):
    """Find closed straight polylines with an unusually small area ratio."""
    ratio_threshold = 0.001
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    area_tolerance = tol * tol
    findings = []

    for polyline in data.polylines:
        if not polyline.closed:
            continue

        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        # Skip non-finite coordinates.
        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        xs = [vertex[0] for vertex in vertices]
        ys = [vertex[1] for vertex in vertices]

        width = max(xs) - min(xs)
        height = max(ys) - min(ys)

        if width <= 0 or height <= 0:
            continue

        bbox_area = width * height

        if not math.isfinite(bbox_area) or bbox_area <= 0:
            continue

        area_sum = 0.0

        for i in range(count):
            j = (i + 1) % count
            x1, y1 = vertices[i]
            x2, y2 = vertices[j]
            area_sum += (x1 * y2) - (x2 * y1)

        area = abs(area_sum) / 2.0

        # G031 handles zero or near-zero area.
        if not math.isfinite(area) or area <= area_tolerance:
            continue

        ratio = area / bbox_area

        if ratio <= ratio_threshold:
            findings.append((
                polyline,
                area,
                bbox_area,
                ratio,
            ))

    return findings


def _find_excessive_length_open_polylines(data):
    """Find open polylines with excessive path length vs bbox diagonal."""
    ratio_threshold = 10.0
    findings = []

    for polyline in data.polylines:
        if polyline.closed:
            continue

        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        # Skip non-finite coordinates.
        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        xs = [vertex[0] for vertex in vertices]
        ys = [vertex[1] for vertex in vertices]

        width = max(xs) - min(xs)
        height = max(ys) - min(ys)

        diagonal = math.hypot(width, height)

        if not math.isfinite(diagonal) or diagonal <= 0:
            continue

        total_length = 0.0

        for i in range(count - 1):
            x1, y1 = vertices[i]
            x2, y2 = vertices[i + 1]

            total_length += math.hypot(
                x2 - x1,
                y2 - y1,
            )

        if not math.isfinite(total_length):
            continue

        ratio = total_length / diagonal

        if ratio >= ratio_threshold:
            findings.append((
                polyline,
                total_length,
                diagonal,
                ratio,
            ))

    return findings

def _find_open_polylines_with_closed_endpoints(data, cfg):
    """Find open polylines whose endpoints are nearly coincident."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    findings = []

    for polyline in data.polylines:
        if polyline.closed:
            continue

        vertices = polyline.vertices

        if len(vertices) < 3:
            continue

        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        start = vertices[0]
        end = vertices[-1]

        distance = math.hypot(
            end[0] - start[0],
            end[1] - start[1],
        )

        if distance <= tol:
            findings.append((
                polyline,
                distance,
                start,
                end,
            ))

    return findings

def _find_high_vertex_count_polylines(data, cfg):
    """Find polylines exceeding the configured vertex-count limit."""
    max_vertices = int(cfg.get("max_polyline_vertices", 100))

    if max_vertices < 3:
        max_vertices = 100

    findings = []

    for polyline in data.polylines:
        vertex_count = len(polyline.vertices)

        if vertex_count > max_vertices:
            findings.append((
                polyline,
                vertex_count,
                max_vertices,
            ))

    return findings

def _find_near_duplicate_polyline_vertices(data, cfg):
    """Find near-duplicate non-consecutive vertices in straight polylines."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    near_duplicates = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        for i in range(count):
            for j in range(i + 1, count):
                if j == i + 1:
                    continue

                if polyline.closed and i == 0 and j == count - 1:
                    continue

                first = vertices[i]
                second = vertices[j]

                distance = math.hypot(
                    second[0] - first[0],
                    second[1] - first[1],
                )

                if 0 < distance <= tol:
                    near_duplicates.append(
                        (polyline, i, j, distance)
                    )

    return near_duplicates

def _find_inconsistent_polyline_segment_lengths(data, cfg):
    """Find polylines with unusually inconsistent straight segment lengths."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol <= 0:
        tol = 0.01

    ratio_tolerance = 100.0
    findings = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 4:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        segment_count = count if polyline.closed else count - 1
        lengths = []

        for i in range(segment_count):
            j = (i + 1) % count

            start = vertices[i]
            end = vertices[j]

            length = math.hypot(
                end[0] - start[0],
                end[1] - start[1],
            )

            if length > tol:
                lengths.append(length)

        if len(lengths) < 3:
            continue

        shortest = min(lengths)
        longest = max(lengths)

        ratio = longest / shortest

        if ratio >= ratio_tolerance:
            findings.append(
                (polyline, shortest, longest, ratio)
            )

    return findings

def _find_nearly_collinear_polyline_segments(data):
    """Find consecutive straight polyline segments with very small turning angles."""
    angle_tolerance = 1.0
    findings = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        segment_count = count if polyline.closed else count - 1

        start_index = 0 if polyline.closed else 1
        end_index = count if polyline.closed else count - 1

        for i in range(start_index, end_index):
            previous_index = (i - 1) % count
            current_index = i
            next_index = (i + 1) % count

            p1 = vertices[previous_index]
            p2 = vertices[current_index]
            p3 = vertices[next_index]

            v1 = (p2[0] - p1[0], p2[1] - p1[1])
            v2 = (p3[0] - p2[0], p3[1] - p2[1])

            length1 = math.hypot(*v1)
            length2 = math.hypot(*v2)

            if length1 <= 1e-12 or length2 <= 1e-12:
                continue

            dot = v1[0] * v2[0] + v1[1] * v2[1]
            cross = v1[0] * v2[1] - v1[1] * v2[0]

            angle = math.degrees(math.atan2(abs(cross), dot))

            if 0.0001 < angle <= angle_tolerance:
                findings.append(
                    (polyline, current_index, angle)
                )

    return findings

def _find_unusually_long_polyline_segments(data):
    """Find unusually long segments relative to other segments in a polyline."""
    ratio_threshold = 20.0
    findings = []

    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices)

        if count < 4:
            continue

        # Skip curved polylines.
        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        # Skip non-finite coordinates.
        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        segment_count = count if polyline.closed else count - 1
        lengths = []

        for i in range(segment_count):
            j = (i + 1) % count
            start = vertices[i]
            end = vertices[j]

            length = math.hypot(
                end[0] - start[0],
                end[1] - start[1],
            )

            if length > 0 and math.isfinite(length):
                lengths.append((i, length))

        if len(lengths) < 3:
            continue

        sorted_lengths = sorted(length for _, length in lengths)
        middle = len(sorted_lengths) // 2

        if len(sorted_lengths) % 2:
            typical_length = sorted_lengths[middle]
        else:
            typical_length = (
                sorted_lengths[middle - 1] + sorted_lengths[middle]
            ) / 2

        if typical_length <= 0 or not math.isfinite(typical_length):
            continue

        for segment_index, length in lengths:
            ratio = length / typical_length

            if ratio >= ratio_threshold:
                findings.append((
                    polyline,
                    segment_index,
                    length,
                    typical_length,
                    ratio,
                ))

    return findings

def _find_high_compactness_ratio_polylines(data):
    """Find closed polylines with unusually high perimeter-to-area ratios."""
    ratio_threshold = 5.0
    findings = []

    for polyline in data.polylines:
        if not polyline.closed:
            continue

        vertices = polyline.vertices
        count = len(vertices)

        if count < 3:
            continue

        if any(abs(bulge) > 1e-9 for bulge in polyline.bulges):
            continue

        if any(
            not math.isfinite(value)
            for vertex in vertices
            for value in vertex
        ):
            continue

        perimeter = 0.0
        area_sum = 0.0

        for i in range(count):
            j = (i + 1) % count
            x1, y1 = vertices[i]
            x2, y2 = vertices[j]

            perimeter += math.hypot(x2 - x1, y2 - y1)
            area_sum += (x1 * y2) - (x2 * y1)

        area = abs(area_sum) / 2.0

        if (
            not math.isfinite(perimeter)
            or not math.isfinite(area)
            or perimeter <= 0
            or area <= 0
        ):
            continue

        ratio = (perimeter ** 2) / (4.0 * math.pi * area)

        if math.isfinite(ratio) and ratio >= ratio_threshold:
            findings.append((
                polyline,
                perimeter,
                area,
                ratio,
            ))

    return findings

def _find_nonfinite_polyline_coordinates(data):
    """Find polylines containing non-finite vertex coordinates or bulges."""
    invalid = []

    for polyline in data.polylines:
        for index, vertex in enumerate(polyline.vertices):
            if not all(math.isfinite(value) for value in vertex):
                invalid.append((
                    polyline,
                    "vertex",
                    index,
                    vertex,
                ))

        for index, bulge in enumerate(polyline.bulges):
            if not math.isfinite(bulge):
                invalid.append((
                    polyline,
                    "bulge",
                    index,
                    bulge,
                ))

    return invalid

def _find_duplicate_points(data, cfg):
    """Find duplicate POINT entities at matching coordinates on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if tol <= 0:
        tol = 0.01

    duplicates = []
    points = data.points

    for i, first in enumerate(points):
        for second in points[i + 1:]:
            if str(first.layer).upper() != str(second.layer).upper():
                continue

            distance = (
                (first.location[0] - second.location[0]) ** 2
                + (first.location[1] - second.location[1]) ** 2
            ) ** 0.5

            if distance <= tol:
                duplicates.append(second)

    return duplicates

def _find_duplicate_texts(data, cfg):
    """Find repeated text at nearly identical positions on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))
    if tol <= 0:
        tol = 0.01

    duplicates = []
    texts = data.texts

    for i, first in enumerate(texts):
        first_text = first.text.strip().casefold()

        if not first_text:
            continue

        for second in texts[i + 1:]:
            second_text = second.text.strip().casefold()

            if not second_text or first_text != second_text:
                continue

            if str(first.layer).upper() != str(second.layer).upper():
                continue

            distance = (
                (first.pos[0] - second.pos[0]) ** 2
                + (first.pos[1] - second.pos[1]) ** 2
            ) ** 0.5

            if distance <= tol:
                duplicates.append(second)

    return duplicates

def _find_overlapping_texts(data, cfg):
    """Return connected groups of substantially overlapping OCR text boxes."""
    if getattr(data, "source", "") != "image":
        return []

    texts = data.texts
    parent = list(range(len(texts)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first, second):
        root_a = find(first)
        root_b = find(second)
        if root_a != root_b:
            parent[root_b] = root_a

    valid = {}

    for index, item in enumerate(texts):
        box = item.bbox
        if not box or len(box) != 4:
            continue

        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            continue

        valid[index] = (x0, y0, x1, y1)

    indices = list(valid)

    for position, first_index in enumerate(indices):
        x1_min, y1_min, x1_max, y1_max = valid[first_index]
        area1 = (x1_max - x1_min) * (y1_max - y1_min)

        for second_index in indices[position + 1:]:
            x2_min, y2_min, x2_max, y2_max = valid[second_index]

            overlap_width = min(x1_max, x2_max) - max(x1_min, x2_min)
            overlap_height = min(y1_max, y2_max) - max(y1_min, y2_min)

            if overlap_width <= 0 or overlap_height <= 0:
                continue

            area2 = (x2_max - x2_min) * (y2_max - y2_min)
            smaller_area = min(area1, area2)

            if smaller_area > 0:
                ratio = (overlap_width * overlap_height) / smaller_area
                if ratio >= 0.5:
                    union(first_index, second_index)

    groups = {}
    for index in indices:
        root = find(index)
        groups.setdefault(root, []).append(texts[index])

    return [group for group in groups.values() if len(group) > 1]


def run_image_text_checks(data, cfg=None):
    """Run image-only OCR text-box overlap checks."""
    if getattr(data, "source", "") != "image":
        return []

    overlapping_groups = _find_overlapping_texts(data, cfg or {})
    findings = []

    for group in overlapping_groups:
        first = group[0]
        descriptions = [
            f"'{item.text.strip()}' bbox={item.bbox}"
            for item in group
        ]

        findings.append(Finding(
            "SUGGESTION",
            "G017",
            "Overlapping text regions",
            (
                f"{len(group)} OCR text regions overlap in the same area. "
                "Please verify whether the text is readable and correctly separated."
            ),
            location=first.pos,
            evidence="; ".join(descriptions),
        ))

    return findings


def _find_text_outside_boundary(data, cfg):
    """Find model-space CAD text insertion points outside the drawing boundary."""

    # This check is only for CAD/DXF drawings.
    if getattr(data, "source", "") != "dxf":
        return []

    bbox = data.bbox

    if not bbox or len(bbox) != 4:
        return []

    min_x, min_y, max_x, max_y = map(float, bbox)

    if min_x > max_x or min_y > max_y:
        return []

    tol = float(cfg.get("match_tolerance", 0.01))

    if tol < 0:
        tol = 0.01

    outside = []

    for item in data.texts:
        # Ignore paper-space text.
        if getattr(item, "space", "model") != "model":
            continue

        if not item.text or not item.text.strip():
            continue

        x, y = item.pos

        if (
            x < min_x - tol
            or x > max_x + tol
            or y < min_y - tol
            or y > max_y + tol
        ):
            outside.append(item)

    return outside

def _find_dimension_annotations_outside_boundary(data, cfg):
    """Find model-space dimension annotation boxes outside drawing boundary."""

    if getattr(data, "source", "") != "dxf":
        return []

    bbox = data.bbox

    if not bbox or len(bbox) != 4:
        return []

    min_x, min_y, max_x, max_y = map(float, bbox)

    if (
        not all(math.isfinite(v) for v in (min_x, min_y, max_x, max_y))
        or min_x >= max_x
        or min_y >= max_y
    ):
        return []

    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol < 0:
        tol = 0.01

    outside = []

    for dim in data.dims:
        if getattr(dim, "space", "model") != "model":
            continue

        text_bbox = getattr(dim, "text_bbox", None)

        if text_bbox is None or len(text_bbox) != 4:
            continue

        try:
            text_min_x, text_min_y, text_max_x, text_max_y = map(
                float, text_bbox
            )
        except (TypeError, ValueError):
            continue

        if not all(math.isfinite(v) for v in (
            text_min_x, text_min_y, text_max_x, text_max_y
        )):
            continue

        if text_min_x >= text_max_x or text_min_y >= text_max_y:
            continue

        if (
            text_min_x < min_x - tol
            or text_min_y < min_y - tol
            or text_max_x > max_x + tol
            or text_max_y > max_y + tol
        ):
            outside.append(dim)

    return outside


def _find_dimensions_without_readable_annotation(data):
    """Find model-space DXF dimensions without readable rendered text."""

    if getattr(data, "source", "") != "dxf":
        return []

    missing = []

    for dim in data.dims:
        if getattr(dim, "space", "model") != "model":
            continue

        # A rendered annotation is readable only when it contains text.
        display_text = getattr(dim, "display_text", None)
        text_override = getattr(dim, "text_override", None)

        if (
            isinstance(display_text, str)
            and display_text.strip()
        ):
            continue

        # Empty rendered text needs manual review, even if a custom
        # override exists. Do not assume the dimension is defective.
        missing.append(dim)

    return missing

def _find_dimensions_without_measurement(data):
    """Find supported model-space DXF dimensions without valid measurements."""

    if getattr(data, "source", "") != "dxf":
        return []

    supported_types = {
        "linear",
        "aligned",
        "angular",
        "diameter",
        "radius",
        "ordinate",
    }

    missing = []

    for dim in data.dims:
        if getattr(dim, "space", "model") != "model":
            continue

        if dim.dtype not in supported_types:
            continue

        try:
            value = float(dim.measurement)
        except (TypeError, ValueError, OverflowError):
            missing.append(dim)
            continue

        if not math.isfinite(value):
            missing.append(dim)

    return missing



def _find_linear_dimensions_with_measurement_mismatch(data, cfg):
    """Find linear dimensions whose measurement differs from projected distance."""

    if getattr(data, "source", "") != "dxf":
        return []

    tol = float(cfg.get("match_tolerance", 0.01))

    if not math.isfinite(tol) or tol < 0:
        tol = 0.01

    mismatches = []

    for dim in data.dims:
        if getattr(dim, "space", "model") != "model":
            continue

        if dim.dtype != "linear":
            continue

        if not dim.key_points or len(dim.key_points) < 3:
            continue

        try:
            measurement = float(dim.measurement)
            angle = float(dim.angle)
            x1, y1 = map(float, dim.key_points[1][:2])
            x2, y2 = map(float, dim.key_points[2][:2])
        except (TypeError, ValueError, IndexError, OverflowError):
            continue

        if not all(math.isfinite(v) for v in (
            measurement, angle, x1, y1, x2, y2
        )):
            continue

        angle_rad = math.radians(angle)

        dx = x2 - x1
        dy = y2 - y1

        expected = abs(
            dx * math.cos(angle_rad)
            + dy * math.sin(angle_rad)
        )

        if abs(expected - measurement) > tol:
            mismatches.append((dim, expected))

    return mismatches

def _find_duplicate_circles(data, cfg):
    """Find duplicate circles with matching geometry on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if tol <= 0:
        tol = 0.01

    duplicates = []

    circles = data.circles

    for i, first in enumerate(circles):
        for second in circles[i + 1:]:
            # Circles on different layers are not duplicates.
            if str(first.layer).upper() != str(second.layer).upper():
                continue

            center_distance = (
                (first.center[0] - second.center[0]) ** 2
                + (first.center[1] - second.center[1]) ** 2
            ) ** 0.5

            radius_difference = abs(first.radius - second.radius)

            if center_distance <= tol and radius_difference <= tol:
                duplicates.append(second)

    return duplicates


def _find_intersecting_circles(data, cfg):
    """Find distinct circles whose circumferences intersect."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if tol <= 0:
        tol = 0.01

    intersections = []
    circles = data.circles

    for i, first in enumerate(circles):
        for second in circles[i + 1:]:
            # Different layers are treated independently.
            if str(first.layer).upper() != str(second.layer).upper():
                continue

            distance = math.hypot(
                first.center[0] - second.center[0],
                first.center[1] - second.center[1],
            )

            radius_difference = abs(first.radius - second.radius)

            # G013 handles duplicate or near-duplicate circles.
            if distance <= tol and radius_difference <= tol:
                continue

            # Exclude internal and external tangency.
            internal_limit = abs(first.radius - second.radius)
            external_limit = first.radius + second.radius

            if (
                distance > internal_limit + tol
                and distance < external_limit - tol
            ):
                intersections.append(second)

    return intersections

def _find_duplicate_arcs(data, cfg):
    """Find duplicate arcs with matching geometry on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))

    if tol <= 0:
        tol = 0.01

    angle_tol = 1e-6

    def normalize_angle(angle):
        return float(angle) % 360.0

    def angles_match(first, second):
        difference = abs(
            normalize_angle(first) - normalize_angle(second)
        )
        return min(difference, 360.0 - difference) <= angle_tol

    def equivalent(first, second):
        if str(first.layer).upper() != str(second.layer).upper():
            return False

        center_distance = math.hypot(
            first.center[0] - second.center[0],
            first.center[1] - second.center[1],
        )

        if center_distance > tol:
            return False

        if abs(first.radius - second.radius) > tol:
            return False

        return (
            angles_match(first.start_angle, second.start_angle)
            and angles_match(first.end_angle, second.end_angle)
        )

    seen = []
    duplicates = []

    for arc in data.arcs:
        is_duplicate = any(
            equivalent(previous, arc)
            for previous in seen
        )

        if is_duplicate:
            duplicates.append(arc)
        else:
            seen.append(arc)

    return duplicates

def _find_overlapping_lines(data, cfg):
    """Find partially overlapping collinear line segments on the same layer."""
    tol = float(cfg.get("match_tolerance", 0.01))
    if tol <= 0:
        tol = 0.01

    overlaps = []

    entries = []
    for index, line in enumerate(data.lines):
        x1, y1 = line.start
        x2, y2 = line.end
        entries.append(
            (
                min(x1, x2),
                max(x1, x2),
                min(y1, y2),
                max(y1, y2),
                index,
                line,
            )
        )

    entries.sort(key=lambda item: (item[0], item[4]))
    active = []

    for current in entries:
        min_x, max_x, min_y, max_y, current_index, current_line = current
        active = [entry for entry in active if entry[1] >= min_x - tol]
        for candidate in active:
            _, _, candidate_min_y, candidate_max_y, candidate_index, candidate_line = candidate
            if (
                candidate_max_y < min_y - tol
                or candidate_min_y > max_y + tol
                or str(current_line.layer).upper() != str(candidate_line.layer).upper()
            ):
                continue

            if current_index < candidate_index:
                first, second = current_line, candidate_line
            else:
                first, second = candidate_line, current_line

            ax, ay = first.start
            bx, by = first.end
            cx, cy = second.start
            ex, ey = second.end

            # Ignore identical lines already handled by G007.
            direct = (
                math.hypot(ax - cx, ay - cy) <= tol
                and math.hypot(bx - ex, by - ey) <= tol
            )
            reverse = (
                math.hypot(ax - ex, ay - ey) <= tol
                and math.hypot(bx - cx, by - cy) <= tol
            )

            if direct or reverse:
                continue

            dx = bx - ax
            dy = by - ay
            length = math.hypot(dx, dy)

            if length <= tol:
                continue

            ux = dx / length
            uy = dy / length

            # Both endpoints of the second line must lie near
            # the infinite line containing the first segment.
            distance_c = abs(
                dx * (cy - ay) - dy * (cx - ax)
            ) / length

            distance_e = abs(
                dx * (ey - ay) - dy * (ex - ax)
            ) / length

            if distance_c > tol or distance_e > tol:
                continue

            # Project the second line onto the first line.
            t1 = (cx - ax) * ux + (cy - ay) * uy
            t2 = (ex - ax) * ux + (ey - ay) * uy

            second_min = min(t1, t2)
            second_max = max(t1, t2)

            overlap_start = max(0.0, second_min)
            overlap_end = min(length, second_max)
            overlap_length = overlap_end - overlap_start

            # Ignore endpoint touches and tiny overlaps.
            if overlap_length <= tol:
                continue

            midpoint = (overlap_start + overlap_end) / 2

            location = (
                ax + midpoint * ux,
                ay + midpoint * uy,
            )

            overlaps.append(
                (
                    first,
                    second,
                    location,
                    overlap_length,
                    min(current_index, candidate_index),
                    max(current_index, candidate_index),
                )
            )

        active.append(current)

    overlaps.sort(key=lambda item: (item[4], item[5]))
    return [item[:4] for item in overlaps]

def _find_short_lines(data, cfg):
    """Find zero-length or unusually short LINE entities."""
    tol = float(cfg.get("match_tolerance", 0.01))
    threshold = float(cfg.get("short_line_threshold", tol))

    if threshold <= 0:
        threshold = tol if tol > 0 else 0.01

    short_lines = []

    for line in data.lines:
        length = math.hypot(
            line.end[0] - line.start[0],
            line.end[1] - line.start[1],
        )

        if length <= threshold:
            short_lines.append((line, length))

    return short_lines


def _point_to_segment_distance(point, start, end):
    """Return the minimum distance from a point to a straight segment."""
    px, py = point
    x1, y1 = start
    x2, y2 = end

    dx = x2 - x1
    dy = y2 - y1

    length_squared = dx * dx + dy * dy

    if length_squared == 0:
        return math.hypot(px - x1, py - y1)

    t = (
        (px - x1) * dx +
        (py - y1) * dy
    ) / length_squared

    t = max(0.0, min(1.0, t))

    closest_x = x1 + t * dx
    closest_y = y1 + t * dy

    return math.hypot(
        px - closest_x,
        py - closest_y,
    )


def _find_isolated_lines(data, cfg):
    """Find outline LINE entities not connected to other outline geometry."""
    tol = float(cfg.get("match_tolerance", 0.01))
    if tol <= 0:
        tol = 0.01

    outline_layers = {
        str(layer).upper()
        for layer in cfg.get(
            "outline_layers",
            ["OUTLINE", "0", "VISIBLE"]
        )
    }

    lines = [
        line for line in data.lines
        if str(line.layer).upper() in outline_layers
    ]

    polylines = [
        polyline for polyline in data.polylines
        if str(polyline.layer).upper() in outline_layers
    ]

    arcs = [
        arc for arc in data.arcs
        if str(arc.layer).upper() in outline_layers
    ]

    isolated = []

    for line in lines:
        connected_start = False
        connected_end = False

        other_points = []
        other_segments = []

        # Other LINE endpoints and segments.
        for other in lines:
            if other is line:
                continue
            other_points.extend((other.start, other.end))
            other_segments.append((other.start, other.end))

            # Check whether either endpoint of the other line
            # touches the current line's segment.
            if (
                _point_to_segment_distance(
                other.start, line.start, line.end
                ) <= tol
                or
                _point_to_segment_distance(
                    other.end, line.start, line.end
                ) <= tol
            ):
                connected_start = True
                connected_end = True

        # POLYLINE vertices and straight segments.
        for polyline in polylines:
            other_points.extend(polyline.vertices)

            vertices = polyline.vertices
            count = len(vertices)

            segment_count = count if polyline.closed else count - 1

            for i in range(max(0, segment_count)):
                j = (i + 1) % count

                # A non-zero bulge represents a curved segment.
                bulges = polyline.bulges
                bulge = bulges[i] if i < len(bulges) else 0.0

                if abs(bulge) <= 1e-9:
                    other_segments.append(
                        (vertices[i], vertices[j])
                    )

        # ARC start and end points.
        for arc in arcs:
            start_rad = math.radians(arc.start_angle)
            end_rad = math.radians(arc.end_angle)

            arc_start = (
                arc.center[0] + arc.radius * math.cos(start_rad),
                arc.center[1] + arc.radius * math.sin(start_rad),
            )

            arc_end = (
                arc.center[0] + arc.radius * math.cos(end_rad),
                arc.center[1] + arc.radius * math.sin(end_rad),
            )

            other_points.extend((arc_start, arc_end))

        # Check endpoint-to-endpoint connections.
        for point in other_points:
            if math.hypot(
                line.start[0] - point[0],
                line.start[1] - point[1],
            ) <= tol:
                connected_start = True

            if math.hypot(
                line.end[0] - point[0],
                line.end[1] - point[1],
            ) <= tol:
                connected_end = True

            if connected_start and connected_end:
                break

        # Check endpoint-to-segment connections.
        if not (connected_start and connected_end):
            for start, end in other_segments:
                if not connected_start:
                    if _point_to_segment_distance(
                        line.start, start, end
                    ) <= tol:
                        connected_start = True

                if not connected_end:
                    if _point_to_segment_distance(
                        line.end, start, end
                    ) <= tol:
                        connected_end = True

                if connected_start and connected_end:
                    break

        if not connected_start and not connected_end:
            isolated.append(line)

    return isolated

def _highlight_circle(circle):
    if not all(
        math.isfinite(value)
        for value in (circle.center[0], circle.center[1], circle.radius)
    ):
        return []
    count = 64
    return [
        (
            circle.center[0] + circle.radius * math.cos(2 * math.pi * index / count),
            circle.center[1] + circle.radius * math.sin(2 * math.pi * index / count),
        )
        for index in range(count + 1)
    ]


def _highlight_arc(arc):
    if not all(
        math.isfinite(value)
        for value in (
            arc.center[0], arc.center[1], arc.radius,
            arc.start_angle, arc.end_angle,
        )
    ):
        return []
    start = math.radians(arc.start_angle)
    sweep = math.radians((arc.end_angle - arc.start_angle) % 360.0)
    count = max(2, math.ceil(abs(sweep) / (math.pi / 48)))
    return [
        (
            arc.center[0] + arc.radius * math.cos(start + sweep * index / count),
            arc.center[1] + arc.radius * math.sin(start + sweep * index / count),
        )
        for index in range(count + 1)
    ]


def _highlight_polyline(polyline):
    vertices = polyline.vertices
    if len(vertices) < 2:
        return []
    bulges = (list(polyline.bulges) + [0.0] * len(vertices))[:len(vertices)]
    segments = len(vertices) if polyline.closed else len(vertices) - 1
    points = [vertices[0]]
    for index in range(segments):
        start = vertices[index]
        end = vertices[(index + 1) % len(vertices)]
        if not all(math.isfinite(value) for value in (*start, *end)):
            continue
        bulge = bulges[index]
        if not math.isfinite(bulge) or abs(bulge) <= 1e-12:
            points.append(end)
            continue
        chord = math.dist(start, end)
        if chord <= 1e-12:
            points.append(end)
            continue
        sweep = 4 * math.atan(bulge)
        radius = chord * (1 + bulge * bulge) / (4 * abs(bulge))
        offset = chord * (1 - bulge * bulge) / (4 * bulge)
        if not math.isfinite(radius) or not math.isfinite(offset):
            continue
        midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        left = (-(end[1] - start[1]) / chord, (end[0] - start[0]) / chord)
        center = (midpoint[0] + left[0] * offset, midpoint[1] + left[1] * offset)
        start_angle = math.atan2(start[1] - center[1], start[0] - center[0])
        count = max(2, math.ceil(abs(sweep) / (math.pi / 48)))
        points.extend(
            (
                center[0] + radius * math.cos(start_angle + sweep * step / count),
                center[1] + radius * math.sin(start_angle + sweep * step / count),
            )
            for step in range(1, count + 1)
        )
    return points


def _highlight_dimension(dimension):
    points = dimension.key_points
    paths = []
    if len(points) >= 3:
        paths.extend(([points[0], points[1]], [points[0], points[2]], [points[1], points[2]]))
    elif len(points) >= 2:
        paths.append(list(points[:2]))
    if dimension.text_bbox and len(dimension.text_bbox) == 4:
        x0, y0, x1, y1 = dimension.text_bbox
        if all(math.isfinite(float(value)) for value in (x0, y0, x1, y1)):
            paths.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
    return paths


def _point_segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared <= 1e-24:
        return math.dist(point, start)
    ratio = max(0.0, min(1.0, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length_squared))
    return math.dist(point, (start[0] + ratio * dx, start[1] + ratio * dy))


def attach_geometry_highlights(data, findings, cfg=None):
    """Attach source-entity paths only when a finding maps to extracted geometry."""
    cfg = cfg or {}
    tolerance = float(cfg.get("match_tolerance", 0.01))
    if not math.isfinite(tolerance) or tolerance <= 0:
        tolerance = 0.01

    circle_codes = {
        "G001", "G004", "G005", "G013", "G014", "D006", "H001", "H003",
        "H005", "REV003",
    }
    line_codes = {"G006", "G009", "G010", "D001", "D003", "REV007"}
    arc_codes = {"G012", "D002", "REV009"}
    dimension_codes = {
        "G002", "G003", "G019", "G020", "G021", "G022", "G023", "G024",
        "DI001", "DI002", "DI003", "D004", "T001", "T002", "T003",
        "T004", "TI001", "TI002",
    }
    polyline_codes = {"G011", "REV008"} | {f"G{code:03d}" for code in range(26, 43)}
    text_codes = {"G016", "G017", "G018"}

    for finding in findings:
        if finding.highlight_geometry:
            continue
        if finding.code == "D005":
            callout = re.search(r"callout '([^']+)'", finding.message)
            if callout:
                normalized = re.sub(r"\s+", "", callout.group(1)).casefold()
                paths = []
                for text in data.texts:
                    if (
                        not text.bbox
                        or (
                            data.source == "pdf"
                            and text.page_number != finding.page_number
                        )
                    ):
                        continue
                    text_value = re.sub(r"\s+", "", text.text).casefold()
                    if normalized not in text_value:
                        continue
                    x0, y0, x1, y1 = text.bbox
                    paths.append([
                        (x0, y0), (x1, y0), (x1, y1),
                        (x0, y1), (x0, y0),
                    ])
                if paths:
                    finding.highlight_geometry = paths
            continue
        if not finding.location:
            continue
        location = finding.location
        paths = []
        code = finding.code

        if code in circle_codes or code.startswith("HI"):
            matches = [
                circle for circle in data.circles
                if math.dist(location, circle.center) <= tolerance
            ]
            if code == "G005":
                matches = list(data.circles)
            paths.extend(_highlight_circle(circle) for circle in matches)

        elif code in line_codes:
            paths.extend(
                [line.start, line.end]
                for line in data.lines
                if _point_segment_distance(location, line.start, line.end) <= tolerance
            )
            if not paths:
                for polyline in data.polylines:
                    path = _highlight_polyline(polyline)
                    if any(
                        _point_segment_distance(location, start, end) <= tolerance
                        for start, end in zip(path, path[1:])
                    ):
                        if len(path) >= 2:
                            paths.append(path)
            if not paths and code == "G006":
                paths.extend(
                    _highlight_arc(arc)
                    for arc in data.arcs
                    if any(
                        math.dist(location, point) <= tolerance
                        for point in _highlight_arc(arc)[::4]
                    )
                )

        elif code in arc_codes:
            paths.extend(
                _highlight_arc(arc)
                for arc in data.arcs
                if math.dist(location, arc.center) <= tolerance
            )

        elif code in dimension_codes:
            matches = [
                dimension for dimension in data.dims
                if dimension.pos is not None
                and math.dist(location, dimension.pos) <= tolerance
            ]
            if matches and code in {"G003", "G019"}:
                reference = matches[0]
                feature = reference.key_points[1:3]
                matches.extend(
                    dimension for dimension in data.dims
                    if dimension is not reference
                    and dimension.dtype == reference.dtype
                    and len(dimension.key_points) >= 3
                    and len(feature) == 2
                    and all(
                        math.dist(first, second) <= tolerance
                        for first, second in zip(feature, dimension.key_points[1:3])
                    )
                )
            if matches and code == "D004":
                reference = matches[0]
                if len(reference.key_points) >= 3:
                    line_point = reference.key_points[0]
                    matches.extend(
                        dimension for dimension in data.dims
                        if dimension is not reference
                        and dimension.dtype in ("linear", "aligned")
                        and len(dimension.key_points) >= 3
                        and dimension.angle is not None
                        and reference.angle is not None
                        and abs(dimension.angle - reference.angle) <= 1.0
                        and math.dist(dimension.key_points[0], line_point) <= 0.06
                    )
            if matches and code == "G020":
                boxes = [dimension.text_bbox for dimension in matches if dimension.text_bbox]
                matches.extend(
                    dimension for dimension in data.dims
                    if dimension.text_bbox and any(
                        min(box[2], dimension.text_bbox[2]) > max(box[0], dimension.text_bbox[0])
                        and min(box[3], dimension.text_bbox[3]) > max(box[1], dimension.text_bbox[1])
                        for box in boxes
                    )
                )
            for dimension in matches:
                paths.extend(_highlight_dimension(dimension))

        elif code in text_codes:
            for text in data.texts:
                if (
                    text.bbox
                    and (
                        data.source != "pdf"
                        or text.page_number == finding.page_number
                    )
                    and math.dist(location, text.pos) <= tolerance
                ):
                    x0, y0, x1, y1 = text.bbox
                    paths.append([
                        (x0, y0), (x1, y0), (x1, y1),
                        (x0, y1), (x0, y0),
                    ])

        elif code in polyline_codes:
            for polyline in data.polylines:
                path = _highlight_polyline(polyline)
                if any(
                    _point_segment_distance(location, start, end) <= tolerance
                    for start, end in zip(path, path[1:])
                ):
                    if len(path) >= 2:
                        paths.append(path)

        elif data.source == "image":
            candidates = [
                item.bbox for item in data.texts
                if item.bbox and math.dist(location, item.pos) <= tolerance
            ]
            candidates.extend(
                prediction.bbox for prediction in data.dimension_predictions
                if prediction.bbox and math.dist(location, prediction.location) <= tolerance
            )
            candidates.extend(
                symbol.get("bbox")
                for symbol in data.symbol_predictions
                if symbol.get("bbox")
                and symbol.get("location")
                and math.dist(location, symbol["location"]) <= tolerance
            )
            for bbox in candidates:
                x0, y0, x1, y1 = bbox
                paths.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
        else:
            for item in data.texts:
                if (
                    not item.bbox
                    or (
                        data.source == "pdf"
                        and item.page_number != finding.page_number
                    )
                ):
                    continue
                x0, y0, x1, y1 = item.bbox
                if x0 - tolerance <= location[0] <= x1 + tolerance and y0 - tolerance <= location[1] <= y1 + tolerance:
                    paths.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])

        if data.source == "pdf" and not paths:
            for item in data.texts:
                if (
                    not item.bbox
                    or item.page_number != finding.page_number
                ):
                    continue
                x0, y0, x1, y1 = item.bbox
                if x0 <= location[0] <= x1 and y0 <= location[1] <= y1:
                    paths.append([
                        (x0, y0), (x1, y0), (x1, y1),
                        (x0, y1), (x0, y0),
                    ])

        finite_paths = [
            path for path in paths
            if len(path) >= 2 and all(
                math.isfinite(float(coordinate))
                for point in path
                for coordinate in point
            )
        ]
        if finite_paths:
            finding.highlight_geometry = finite_paths


def run_geometry(data, cfg, category):
    """Compare CAD dimensions, circles, and outline geometry."""

    tol = cfg["match_tolerance"]
    cat = cfg["categories"].get(category, cfg["categories"]["default"])
    out = []

    # G001: hole has no diameter dimension or callout.
    # A diameter/radius dimension is linked to a circle by POSITION.
    text_dias = _stated_diameters(data)

    check_settings = cfg.get("phase1_checks") or {}
    for c in (data.circles if check_settings.get("hole_diameter", True) else ()):
        has_dim = False

        for d in data.dims:
            if d.dtype in ("diameter", "radius"):
                for (x, y) in d.key_points:
                    dist = ((x - c.center[0]) ** 2 +
                            (y - c.center[1]) ** 2) ** 0.5

                    if abs(dist - c.radius) <= max(
                        tol * 5, 0.02 * c.radius
                    ):
                        has_dim = True

        if not has_dim and not any(
            abs(c.diameter - s) <= tol for s in text_dias
        ):
            out.append(Finding(
                "ERROR", "G001", "Missing hole specification",
                f"Hole Ø{c.diameter:g} was detected but no diameter "
                "dimension or callout was found for it.",
                location=c.center,
                evidence=f"center=({c.center[0]:.1f}, "
                         f"{c.center[1]:.1f}), measured Ø{c.diameter:g}"
            ))

    # G002: dimension text override does not match the geometry
    for d in data.dims:
        if d.text_override and d.measurement is not None:
            nums = re.findall(
                r"\d+(?:\.\d+)?",
                d.text_override.replace("<>", "")
            )

            if nums and not any(
                abs(float(n) - d.measurement) <= tol for n in nums
            ):
                out.append(Finding(
                    "ERROR", "G002", "Dimension value overridden",
                    f"Dimension text reads '{d.text_override}' but "
                    f"the actual geometry measures {d.measurement:g}.",
                    location=d.pos,
                    evidence=f"displayed={d.text_override}, "
                             f"measured={d.measurement:g}"
                ))

    
    # G003: duplicate dimensions (same type, same feature points)
    seen = []
    dim_tol = float(cfg.get("match_tolerance", 0.01))

    if dim_tol <= 0:
        dim_tol = 0.01

    for d in data.dims:
        if not d.key_points or len(d.key_points) < 2:
            continue

        # First key point is the dimension-line location.
        # Remaining points define the measured feature.
        feature_points = d.key_points[1:]

        is_duplicate = False

        for previous in seen:
            if d.dtype != previous.dtype:
                continue

            previous_points = previous.key_points[1:]

            if len(feature_points) != len(previous_points):
                continue

            # Dimensions with different measured values are not duplicates.
            if (
                d.measurement is not None
                and previous.measurement is not None
                and abs(float(d.measurement) - float(previous.measurement)) > dim_tol
            ):
                continue

            points_match = all(
                abs(float(p1[0]) - float(p2[0])) <= dim_tol
                and abs(float(p1[1]) - float(p2[1])) <= dim_tol
                for p1, p2 in zip(feature_points, previous_points)
            )

            if points_match:
                is_duplicate = True
                break

        if is_duplicate:
            out.append(Finding(
                "WARNING", "G003", "Duplicate dimension",
                f"The same feature carries a duplicate {d.dtype} dimension.",
                location=d.pos
            ))

        seen.append(d)

    # G019: conflicting measurements on the same linear feature
    conflicting_seen = []

    for d in data.dims:
        # Initially limit this check to linear dimensions.
        # Other dimension types need separate feature-point semantics.
        if d.dtype != "linear":
            continue

        if d.measurement is None:
            continue

        if not d.key_points or len(d.key_points) < 2:
            continue

        feature_points = d.key_points[1:]

        for previous in conflicting_seen:
            if previous.measurement is None:
                continue

            if len(feature_points) != len(previous.key_points[1:]):
                continue

            previous_points = previous.key_points[1:]

            points_match = all(
                abs(float(p1[0]) - float(p2[0])) <= dim_tol
                and abs(float(p1[1]) - float(p2[1])) <= dim_tol
                for p1, p2 in zip(feature_points, previous_points)
            )

            measurements_differ = (
                abs(float(d.measurement) - float(previous.measurement))
                > dim_tol
            )

            # X and Y dimensions between the same two points are not a conflict.
            gap = abs((d.angle or 0.0) - (previous.angle or 0.0)) % 180
            same_direction = min(gap, 180 - gap) <= 0.5

            if points_match and same_direction and measurements_differ:
                out.append(Finding(
                    "WARNING",
                    "G019",
                    "Conflicting dimensions",
                    (
                        "The same linear feature has conflicting "
                        "measurements: "
                        f"{previous.measurement:g} and {d.measurement:g}."
                    ),
                    location=d.pos,
                    evidence=(
                        f"first={previous.measurement:g}, "
                        f"second={d.measurement:g}"
                    ),
                    suggested_verification=(
                        "Manually verify the intended dimension "
                        "against the engineering drawing."
                    ),
                ))
                break

        conflicting_seen.append(d)

    # G004: hole edge distance
    factor = cat.get("min_edge_distance_factor", 0)

    if factor and data.bbox:
        x0, y0, x1, y1 = data.bbox

        for c in data.circles:
            cx, cy = c.center

            edge = min(
                cx - c.radius - x0,
                x1 - (cx + c.radius),
                cy - c.radius - y0,
                y1 - (cy + c.radius)
            )

            need = factor * c.diameter

            if edge < -tol:
                continue

            if edge < need:
                out.append(Finding(
                    "WARNING", "G004", "Hole too close to edge",
                    f"Hole Ø{c.diameter:g} has an edge distance of "
                    f"{edge:.1f}; recommended >= {need:.1f} "
                    f"({factor} x Ø).",
                    location=c.center
                ))

    # G005: symmetry hint
    if data.bbox and len(data.circles) == 2:
        x0, _, x1, _ = data.bbox

        a, b = sorted(
            data.circles,
            key=lambda c: c.center[0]
        )

        left = a.center[0] - x0
        right = x1 - b.center[0]

        if (abs(left - right) > tol and
                abs(a.center[1] - b.center[1]) <= tol):

            out.append(Finding(
                "SUGGESTION", "G005", "Holes not symmetric",
                f"Two holes lie on one line but the left margin is "
                f"{left:.1f} and the right margin is {right:.1f}. "
                "If symmetry is a design requirement, please verify.",
                location=a.center
            ))

    # G006: possible open outline
    open_points = _find_open_outline_endpoints(data, cfg, tol)

    if open_points:
        preview = ", ".join(
            f"({x:.2f}, {y:.2f})"
            for x, y in open_points[:5]
        )

        out.append(Finding(
            "WARNING",
            "G006",
            "Possible open outline",
            f"Found {len(open_points)} unconnected outline endpoint(s). "
            f"Please verify whether the profile is intentionally open. "
            f"Locations: {preview}",
            location=open_points[0],
            evidence=f"Open endpoints: {open_points}",
        ))
    
    # G007: duplicate line geometry
    duplicate_lines = _find_duplicate_lines(data, cfg)

    for line in duplicate_lines:
        out.append(Finding(
            "WARNING",
            "G007",
            "Duplicate line geometry",
            f"A line segment on layer '{line.layer}' appears to be duplicated.",
            location=line.start,
            evidence=f"start={line.start}, end={line.end}, layer={line.layer}",
            highlight_geometry=[[line.start, line.end]],
        ))

    # G008: partially overlapping line geometry
    overlapping_lines = _find_overlapping_lines(data, cfg)

    for first, second, location, overlap_length in overlapping_lines:
        out.append(Finding(
            "WARNING",
            "G008",
            "Possible overlapping line geometry",
            f"Two collinear line segments on layer '{first.layer}' "
            f"overlap by approximately {overlap_length:.2f} drawing units. "
            "Please verify whether this overlap is intentional.",
            location=location,
            evidence=(
                f"first={first.start}->{first.end}, "
                f"second={second.start}->{second.end}, "
                f"overlap={overlap_length:.2f}"
            ),
            highlight_geometry=[
                [first.start, first.end],
                [second.start, second.end],
            ],
        ))

    # G009: zero-length or unusually short lines
    short_lines = _find_short_lines(data, cfg)

    for line, length in short_lines:
        if length == 0:
            description = "Zero-length line"
        else:
            description = "Very short line"

        out.append(Finding(
            "WARNING",
            "G009",
            description,
            f"A line on layer '{line.layer}' has length "
            f"{length:.4f}, which is at or below the "
            f"configured threshold.",
            location=line.start,
            evidence=(
                f"start={line.start}, end={line.end}, "
                f"length={length:.6f}, "
                f"threshold={cfg.get('short_line_threshold', cfg.get('match_tolerance', 0.01))}"
            ),
        ))

    
    # G010: isolated outline line
    isolated_lines = _find_isolated_lines(data, cfg)

    for line in isolated_lines:
        out.append(Finding(
            "SUGGESTION",
            "G010",
            "Possible isolated outline geometry",
            f"A line on outline layer '{line.layer}' is not "
            "connected to another outline LINE. Verify whether "
            "this geometry is intentional.",
            location=line.start,
            evidence=(
                f"start={line.start}, end={line.end}, "
                f"layer={line.layer}"
            ),
        ))
    
    # G011: duplicate polyline geometry
    duplicate_polylines = _find_duplicate_polylines(data, cfg)

    for polyline in duplicate_polylines:
        out.append(Finding(
            "WARNING",
            "G011",
            "Duplicate polyline geometry",
            f"A polyline on layer '{polyline.layer}' "
            "appears to duplicate another polyline. "
            "Please verify whether this geometry is intentional.",
            location=polyline.vertices[0] if polyline.vertices else None,
            evidence=(
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
        ))

    # G026: self-intersecting polyline geometry
    self_intersections = _find_self_intersecting_polylines(data, cfg)

    for polyline, first_index, second_index in self_intersections:
        out.append(Finding(
            "WARNING",
            "G026",
            "Self-intersecting polyline",
            (
                f"A polyline on layer '{polyline.layer}' "
                "intersects itself. Please verify whether "
                "the profile geometry is intentional."
            ),
            location=polyline.vertices[first_index],
            evidence=(
                f"first_segment={first_index}, "
                f"second_segment={second_index}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline in a CAD application "
                "and verify whether the self-intersection is intentional."
            ),
        ))

    # G042: narrow clearance between non-adjacent closed polyline segments
    narrow_clearances = _find_narrow_clearance_closed_polylines(data, cfg)

    for polyline, first_index, second_index, distance in narrow_clearances:
        out.append(Finding(
            "SUGGESTION",
            "G042",
            "Closed polyline has narrow clearance between segments",
            (
                f"Two non-adjacent segments on layer '{polyline.layer}' "
                f"are separated by only {distance:.6f}. "
                "Please verify whether this narrow clearance is intentional."
            ),
            location=polyline.vertices[first_index],
            evidence=(
                f"first_segment={first_index}, "
                f"second_segment={second_index}, "
                f"clearance={distance}, "
                f"vertices={polyline.vertices}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the highlighted segment pair in a CAD application "
                "and verify the minimum clearance."
            ),
        ))

    # G027: zero-length or unusually short polyline segments
    short_polyline_segments = _find_short_polyline_segments(data, cfg)

    for polyline, segment_index, length in short_polyline_segments:
        out.append(Finding(
            "WARNING",
            "G027",
            "Short or zero-length polyline segment",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"contains a very short segment of length {length:g}. "
                "Please verify whether this geometry is intentional."
            ),
            location=polyline.vertices[segment_index],
            evidence=(
                f"segment_index={segment_index}, "
                f"length={length}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline vertices in a CAD application "
                "and verify whether the short segment is intentional."
            ),
        ))

    # G035: inconsistent polyline segment lengths
    inconsistent_polylines = _find_inconsistent_polyline_segment_lengths(data, cfg)

    for polyline, shortest, longest, ratio in inconsistent_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G035",
            "Inconsistent polyline segment lengths",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"has a segment length ratio of {ratio:.2f}. "
                "This may indicate an unusually short segment "
                "relative to the other segments."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"shortest_segment={shortest}, "
                f"longest_segment={longest}, "
                f"length_ratio={ratio}, "
                f"ratio_threshold=100.0, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline segment lengths in a CAD application "
                "and verify whether the length difference is intentional."
            ),
        ))
    # G028: duplicate consecutive polyline vertices
    duplicate_vertices = _find_duplicate_polyline_vertices(data)

    for polyline, first_index, second_index in duplicate_vertices:
        out.append(Finding(
            "WARNING",
            "G028",
            "Duplicate consecutive polyline vertices",
            (
                f"A polyline on layer '{polyline.layer}' "
                "contains two consecutive vertices with identical coordinates. "
                "Please verify whether this geometry is intentional."
            ),
            location=polyline.vertices[first_index],
            evidence=(
                f"first_vertex={first_index}, "
                f"second_vertex={second_index}, "
                f"coordinate={polyline.vertices[first_index]}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the consecutive polyline vertices in a CAD application "
                "and verify whether the duplicate coordinate is intentional."
            ),
        ))

    # G029: closed polyline with insufficient distinct vertices
    invalid_closed_polylines = _find_invalid_closed_polylines(data)

    for polyline, distinct_count in invalid_closed_polylines:
        out.append(Finding(
            "WARNING",
            "G029",
            "Closed polyline has insufficient vertices",
            (
                f"A closed polyline on layer '{polyline.layer}' "
                f"has only {distinct_count} distinct vertices. "
                "At least three distinct vertices are required "
                "to define a closed boundary."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"distinct_vertices={distinct_count}, "
                f"vertices={polyline.vertices}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the closed polyline in a CAD application "
                "and verify whether its boundary geometry is valid."
            ),
        ))

    # G030: non-consecutive repeated polyline vertices
    repeated_vertices = _find_nonconsecutive_duplicate_vertices(data)

    for polyline, first_index, second_index in repeated_vertices:
        out.append(Finding(
            "WARNING",
            "G030",
            "Non-consecutive repeated polyline vertices",
            (
                f"A polyline on layer '{polyline.layer}' "
                "contains repeated non-consecutive vertices. "
                "This may indicate self-touching or unintended geometry."
            ),
            location=polyline.vertices[first_index],
            evidence=(
                f"first_vertex={first_index}, "
                f"second_vertex={second_index}, "
                f"coordinate={polyline.vertices[first_index]}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline in a CAD application "
                "and verify whether the repeated vertices are intentional."
            ),
        ))

    # G033: near-duplicate non-consecutive polyline vertices
    near_duplicate_vertices = _find_near_duplicate_polyline_vertices(data, cfg)

    for polyline, first_index, second_index, distance in near_duplicate_vertices:
        out.append(Finding(
            "SUGGESTION",
            "G033",
            "Near-duplicate non-consecutive polyline vertices",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"contains two non-consecutive vertices only "
                f"{distance:g} units apart. "
                "This may indicate unintended geometry."
            ),
            location=polyline.vertices[first_index],
            evidence=(
                f"first_vertex={first_index}, "
                f"second_vertex={second_index}, "
                f"distance={distance}, "
                f"tolerance={cfg.get('match_tolerance', 0.01)}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect both vertices in a CAD application "
                "and verify whether their proximity is intentional."
            ),
        ))
    # G034: nearly collinear consecutive polyline segments
    nearly_collinear_segments = _find_nearly_collinear_polyline_segments(data)

    for polyline, vertex_index, angle in nearly_collinear_segments:
        out.append(Finding(
            "SUGGESTION",
            "G034",
            "Nearly collinear polyline segments",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"has consecutive segments with a turning angle "
                f"of {angle:.4f} degrees at vertex {vertex_index}. "
                "Please verify whether this geometry is intentional."
            ),
            location=polyline.vertices[vertex_index],
            evidence=(
                f"vertex_index={vertex_index}, "
                f"turning_angle={angle}, "
                f"angle_tolerance=1.0 degrees, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the consecutive segments in a CAD application "
                "and verify whether their near-straight alignment is intentional."
            ),
        ))

    # G031: closed polyline with zero or near-zero area
    zero_area_polylines = _find_zero_area_closed_polylines(data, cfg)

    for polyline, area in zero_area_polylines:
        out.append(Finding(
            "WARNING",
            "G031",
            "Closed polyline has zero or near-zero area",
            (
                f"A closed polyline on layer '{polyline.layer}' "
                f"has an enclosed area of {area:g}. "
                "Please verify whether this boundary geometry is valid."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"area={area}, "
                f"vertices={polyline.vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the closed polyline in a CAD application "
                "and verify whether its enclosed area is intentional."
            ),
        ))
    
    # G036: closed polyline with unusually small area ratio
    small_area_polylines = _find_small_area_ratio_polylines(data, cfg)

    for polyline, area, bbox_area, ratio in small_area_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G036",
            "Closed polyline has unusually small area ratio",
            (
                f"A closed polyline on layer '{polyline.layer}' "
                f"has an area-to-bounding-box ratio of {ratio:.6f}. "
                "This may indicate an unusually thin or irregular boundary."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"enclosed_area={area}, "
                f"bounding_box_area={bbox_area}, "
                f"area_ratio={ratio}, "
                f"ratio_threshold=0.001, "
                f"vertices={polyline.vertices}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the closed polyline in a CAD application "
                "and verify whether its shape and proportions are intentional."
            ),
        ))

    # G037: open polyline with excessive path length
    excessive_length_polylines = _find_excessive_length_open_polylines(data)

    for polyline, total_length, diagonal, ratio in excessive_length_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G037",
            "Open polyline has excessive path length",
            (
                f"An open polyline on layer '{polyline.layer}' "
                f"has a path-length ratio of {ratio:.2f}. "
                "This may indicate excessive winding or irregular geometry."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"total_length={total_length}, "
                f"bounding_box_diagonal={diagonal}, "
                f"path_length_ratio={ratio}, "
                f"ratio_threshold=10.0, "
                f"vertices={polyline.vertices}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the open polyline in a CAD application "
                "and verify whether its path and winding are intentional."
            ),
        ))

    # G038: open polyline with nearly coincident endpoints
    closed_endpoint_polylines = _find_open_polylines_with_closed_endpoints(
        data, cfg
    )

    for polyline, distance, start, end in closed_endpoint_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G038",
            "Open polyline has nearly coincident endpoints",
            (
                f"An open polyline on layer '{polyline.layer}' "
                f"has endpoints separated by only {distance:.6f}. "
                "It may have been intended to be closed."
            ),
            location=start,
            evidence=(
                f"start={start}, "
                f"end={end}, "
                f"endpoint_distance={distance}, "
                f"tolerance={cfg.get('match_tolerance', 0.01)}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline in a CAD application and verify "
                "whether it should be closed or remain open."
            ),
        ))

    # G039: polyline with unusually high vertex count
    high_vertex_count_polylines = _find_high_vertex_count_polylines(
        data, cfg
    )

    for polyline, vertex_count, max_vertices in high_vertex_count_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G039",
            "Polyline has unusually high vertex count",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"contains {vertex_count} vertices, exceeding "
                f"the configured limit of {max_vertices}. "
                "This may indicate unnecessarily complex geometry."
            ),
            location=(
                polyline.vertices[0]
                if polyline.vertices
                else None
            ),
            evidence=(
                f"vertex_count={vertex_count}, "
                f"max_vertices={max_vertices}, "
                f"closed={polyline.closed}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline in a CAD application and verify "
                "whether its vertex count and geometric complexity are intentional."
            ),
        ))
    
    # G040: unusually long polyline segments
    long_segments = _find_unusually_long_polyline_segments(data)

    for polyline, segment_index, length, typical_length, ratio in long_segments:
        start = polyline.vertices[segment_index]
        next_index = (
            (segment_index + 1) % len(polyline.vertices)
        )
        end = polyline.vertices[next_index]

        out.append(Finding(
            "SUGGESTION",
            "G040",
            "Polyline contains an unusually long segment",
            (
                f"A segment on layer '{polyline.layer}' "
                f"has length {length:.6f}, which is "
                f"{ratio:.2f} times the typical segment length. "
                "Please verify whether this geometry is intentional."
            ),
            location=start,
            evidence=(
                f"segment_index={segment_index}, "
                f"start={start}, "
                f"end={end}, "
                f"segment_length={length}, "
                f"typical_length={typical_length}, "
                f"length_ratio={ratio}, "
                f"ratio_threshold=20.0, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the highlighted segment in a CAD application "
                "and verify whether its length is intentional."
            ),
        ))

    # G041: closed polyline with unusually high compactness ratio
    compact_polylines = _find_high_compactness_ratio_polylines(data)

    for polyline, perimeter, area, ratio in compact_polylines:
        out.append(Finding(
            "SUGGESTION",
            "G041",
            "Closed polyline has unusually high compactness ratio",
            (
                f"A closed polyline on layer '{polyline.layer}' "
                f"has a compactness ratio of {ratio:.3f}. "
                "This may indicate an unusually elongated or irregular "
                "boundary. Please verify whether this shape is intentional."
            ),
            location=polyline.vertices[0],
            evidence=(
                f"perimeter={perimeter}, "
                f"area={area}, "
                f"compactness_ratio={ratio}, "
                f"ratio_threshold=5.0, "
                f"vertex_count={len(polyline.vertices)}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the closed polyline in a CAD application "
                "and verify whether its shape is intentional."
            ),
        ))

    # G032: non-finite polyline coordinates or bulges
    invalid_polyline_values = _find_nonfinite_polyline_coordinates(data)

    for polyline, value_type, index, value in invalid_polyline_values:
        out.append(Finding(
            "WARNING",
            "G032",
            "Polyline contains non-finite values",
            (
                f"A polyline on layer '{polyline.layer}' "
                f"contains a non-finite {value_type} value "
                f"at index {index}. "
                "Please verify whether this geometry is valid."
            ),
            location=(
                value
                if value_type == "vertex"
                else None
            ),
            evidence=(
                f"value_type={value_type}, "
                f"index={index}, "
                f"value={value}, "
                f"layer={polyline.layer}"
            ),
            suggested_verification=(
                "Inspect the polyline coordinates and bulge values "
                "in a CAD application and verify whether they are valid."
            ),
        ))

    # G013: duplicate circle geometry
    duplicate_circles = _find_duplicate_circles(data, cfg)

    for circle in duplicate_circles:
        out.append(Finding(
            "WARNING",
            "G013",
            "Duplicate circle geometry",
            f"A circle on layer '{circle.layer}' "
            "appears to duplicate another circle. "
            "Please verify whether this geometry is intentional.",
            location=circle.center,
            evidence=(
                f"center={circle.center}, "
                f"radius={circle.radius}, "
                f"diameter={circle.diameter}, "
                f"layer={circle.layer}"
            ),
        ))

    
    # G014: intersecting circle geometry
    intersecting_circles = _find_intersecting_circles(data, cfg)

    for circle in intersecting_circles:
        out.append(Finding(
            "SUGGESTION",
            "G014",
            "Intersecting circle geometry",
            f"A circle on layer '{circle.layer}' "
            "intersects another circle on the same layer. "
            "Verify whether this geometry is intentional.",
            location=circle.center,
            evidence=(
                f"center={circle.center}, "
                f"radius={circle.radius}, "
                f"diameter={circle.diameter}, "
                f"layer={circle.layer}"
            ),
        ))

    # G015: duplicate POINT entities
    duplicate_points = _find_duplicate_points(data, cfg)

    for point in duplicate_points:
        out.append(Finding(
            "WARNING",
            "G015",
            "Duplicate point geometry",
            f"A POINT entity on layer '{point.layer}' "
            "appears to overlap another POINT entity. "
            "Please verify whether this point is intentional.",
            location=point.location,
            evidence=(
                f"location={point.location}, "
                f"layer={point.layer}"
            ),
        ))

    # G016: duplicate text entities
    duplicate_texts = _find_duplicate_texts(data, cfg)

    for item in duplicate_texts:
        out.append(Finding(
            "WARNING",
            "G016",
            "Duplicate text entity",
            f"Text '{item.text.strip()}' appears more than once "
            "at nearly the same position on the same layer. "
            "Please verify whether this duplication is intentional.",
            location=item.pos,
            evidence=(
                f"text={item.text.strip()}, "
                f"location={item.pos}, "
                f"layer={item.layer}"
            ),
        ))

    # G017: overlapping OCR text boxes
    overlapping_texts = _find_overlapping_texts(data, cfg)

    for item in overlapping_texts:
        out.append(Finding(
            "SUGGESTION",
            "G017",
            "Overlapping text regions",
            f"OCR text '{item.text.strip()}' overlaps another text region. "
            "Please verify whether the text is readable and correctly separated.",
            location=item.pos,
            evidence=(
                f"text={item.text.strip()}, "
                f"bbox={item.bbox}"
            ),
        ))

    # G018: model-space text insertion point outside drawing boundary
    outside_texts = _find_text_outside_boundary(data, cfg)

    for item in outside_texts:
        out.append(Finding(
            "SUGGESTION",
            "G018",
            "Text outside drawing boundary",
            f"The insertion point of text '{item.text.strip()}' "
            "lies outside the configured drawing outline boundary. "
            "This may be intentional for notes or annotations; "
            "please verify its placement.",
            location=item.pos,
            evidence=(
                f"text={item.text.strip()}, "
                f"location={item.pos}, "
                f"layer={item.layer}, "
                f"space={item.space}, "
                f"boundary={data.bbox}"
            ),
        ))

    # G021: dimension annotation outside drawing boundary
    outside_dimensions = _find_dimension_annotations_outside_boundary(
        data, cfg
    )

    for dim in outside_dimensions:
        out.append(Finding(
            "SUGGESTION",
            "G021",
            "Dimension annotation outside drawing boundary",
            (
                "The rendered dimension annotation extends outside "
                "the configured drawing outline boundary. "
                "This may be intentional; please verify its placement."
            ),
            location=dim.pos,
            evidence=(
                f"display_text={dim.display_text!r}, "
                f"text_bbox={dim.text_bbox}, "
                f"space={dim.space}, "
                f"boundary={data.bbox}"
            ),
            suggested_verification=(
                "Verify whether the dimension annotation is intentionally "
                "placed outside the drawing boundary."
            ),
        ))

    # G022: dimension annotation missing or unreadable
    missing_annotations = _find_dimensions_without_readable_annotation(
        data
    )

    for dim in missing_annotations:
        out.append(Finding(
            "SUGGESTION",
            "G022",
            "Dimension annotation missing or unreadable",
            (
                "The dimension entity does not have readable rendered "
                "annotation text. This may be caused by an unsupported "
                "dimension style or rendering issue. Please verify it "
                "manually."
            ),
            location=dim.pos,
            evidence=(
                f"dtype={dim.dtype}, "
                f"measurement={dim.measurement}, "
                f"text_override={dim.text_override!r}, "
                f"display_text={dim.display_text!r}"
            ),
            suggested_verification=(
                "Open the dimension in a CAD application and verify "
                "that its displayed annotation is visible and correct."
            ),
        ))
    
    # G023: dimension measurement missing or invalid
    missing_measurements = _find_dimensions_without_measurement(data)

    for dim in missing_measurements:
        out.append(Finding(
            "SUGGESTION",
            "G023",
            "Dimension measurement unavailable",
            (
                "The dimension entity does not have a valid geometric "
                "measurement. This may be caused by incomplete geometry "
                "or an unsupported CAD dimension definition. "
                "Please verify it manually."
            ),
            location=dim.pos,
            evidence=(
                f"dtype={dim.dtype}, "
                f"measurement={dim.measurement!r}, "
                f"text_override={dim.text_override!r}"
            ),
            suggested_verification=(
                "Open the dimension in a CAD application and verify "
                "its geometric measurement."
            ),
        ))

    
    # G024: linear dimension measurement differs from projected feature distance
    mismatched_dimensions = (
        _find_linear_dimensions_with_measurement_mismatch(data, cfg)
    )

    for dim, expected in mismatched_dimensions:
        out.append(Finding(
            "WARNING",
            "G024",
            "Linear dimension measurement mismatch",
            (
                f"The dimension measurement is {dim.measurement:g}, "
                f"but the projected feature distance is {expected:g}."
            ),
            location=dim.pos,
            evidence=(
                f"measurement={dim.measurement:g}, "
                f"projected_feature_distance={expected:g}"
            ),
            suggested_verification=(
                "Verify the dimension definition and feature points "
                "in a CAD application."
            ),
        ))

    # G012: duplicate arc geometry
    duplicate_arcs = _find_duplicate_arcs(data, cfg)

    for arc in duplicate_arcs:
        out.append(Finding(
            "WARNING",
            "G012",
            "Duplicate arc geometry",
            f"An arc on layer '{arc.layer}' "
            "appears to duplicate another arc. "
            "Please verify whether this geometry is intentional.",
            location=arc.center,
            evidence=(
                f"center={arc.center}, "
                f"radius={arc.radius}, "
                f"start_angle={arc.start_angle}, "
                f"end_angle={arc.end_angle}, "
                f"layer={arc.layer}"
            ),
        ))

    
    # G020: overlapping dimension annotations
    annotation_dims = []

    for d in data.dims:
        if d.text_bbox is None:
            continue

        try:
            if len(d.text_bbox) != 4:
                continue

            min_x, min_y, max_x, max_y = (
                float(value) for value in d.text_bbox
            )

            # Ignore non-finite or invalid bounding boxes.
            values = (min_x, min_y, max_x, max_y)

            if not all(
                value == value
                and value not in (float("inf"), float("-inf"))
                for value in values
            ):
                continue

            if min_x >= max_x or min_y >= max_y:
                continue

        except (TypeError, ValueError):
            continue

        annotation_dims.append((d, (min_x, min_y, max_x, max_y)))

    for index, (d, bbox_a) in enumerate(annotation_dims):
        for previous, bbox_b in annotation_dims[:index]:

            # Skip duplicate dimensions already handled by G003.
            if (
                d.dtype == previous.dtype
                and d.key_points
                and previous.key_points
                and len(d.key_points) >= 2
                and len(previous.key_points) >= 2
            ):
                points_a = d.key_points[1:]
                points_b = previous.key_points[1:]

                same_measurement = (
                    d.measurement is None
                    or previous.measurement is None
                    or abs(
                        float(d.measurement) - float(previous.measurement)
                    ) <= dim_tol
                )

                same_feature = (
                    len(points_a) == len(points_b)
                    and all(
                        abs(float(p1[0]) - float(p2[0])) <= dim_tol
                        and abs(float(p1[1]) - float(p2[1])) <= dim_tol
                        for p1, p2 in zip(points_a, points_b)
                    )
                )

                if same_feature and same_measurement:
                    continue

            overlap_x = (
                min(bbox_a[2], bbox_b[2])
                - max(bbox_a[0], bbox_b[0])
            )
            overlap_y = (
                min(bbox_a[3], bbox_b[3])
                - max(bbox_a[1], bbox_b[1])
            )

            if overlap_x > 0 and overlap_y > 0:
                out.append(Finding(
                    "WARNING",
                    "G020",
                    "Overlapping dimension annotations",
                    (
                        "Two dimension annotations overlap in the drawing. "
                        "Their displayed values may be difficult to read. "
                        "Please verify their placement."
                    ),
                    location=d.pos,
                    evidence=(
                        f"first_bbox={bbox_b}, "
                        f"second_bbox={bbox_a}"
                    ),
                    suggested_verification=(
                        "Manually inspect the dimension text placement "
                        "and adjust spacing if necessary."
                    ),
                ))

    disabled = set(cfg.get("disabled_checks") or [])
    out = [item for item in out if item.code not in disabled]
    return out


