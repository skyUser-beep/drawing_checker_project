"""Extract DXF entities into the shared drawing data model."""
import math
import re
from dataclasses import replace
import ezdxf
from ezdxf import bbox as ezbbox
from .models import (
    DrawingData,
    DimInfo,
    CircleInfo,
    LineInfo,
    ArcInfo,
    SplineInfo,
    PolylineInfo,
    TextInfo,
    PointInfo,
)
from .datum_references import extract_datum_references, parse_tolerance_frame

INSUNITS = {
    0: "unitless",
    1: "inch",
    2: "foot",
    3: "mile",
    4: "mm",
    5: "cm",
    6: "m",
    7: "km",
    8: "microinch",
    9: "mil",
    10: "yard",
    11: "angstrom",
    12: "nm",
    13: "micron",
    14: "dm",
    15: "dam",
    16: "hm",
    17: "gm",
    18: "au",
    19: "lightyear",
    20: "parsec",
    21: "us_survey_foot",
    22: "us_survey_inch",
    23: "us_survey_yard",
}
DIMTYPES = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter",
            4: "radius", 5: "angular", 6: "ordinate"}

# label patterns -> title block field. Add your own company labels here.
# A label may be followed by ":", "=", "-", an en/em dash or nothing ("MATERIAL - AISI 1020").
_SEP = r"\s*[:=\-\u2013\u2014]?\s*"
TITLE_PATTERNS = {
    "material": rf"\b(?:MATERIAL|MATL|MAT'L|MAT)\b\.?{_SEP}(.*)",
    "drawing_no": rf"\b(?:DRG|DWG|DRAWING|PART)\.?\s*(?:NO|NUMBER|NUM|#)\.?{_SEP}(.*)",
    "revision": rf"\bREV(?:ISION)?\b\.?{_SEP}(.*)",
    "scale": rf"\bSCALE\b{_SEP}(.*)",
    "units": rf"\bUNITS?\b{_SEP}(.*)",
}
# Neighbouring title-block cells that share one OCR line with the value we want.
_NEXT_LABEL = re.compile(
    r"\s+(?:NO\.?\s*REQ'?D|REQ'?D|DRAWN|ORAWN|DATE|CHECKED|CHECKEO|APPROVED|SHEET|SIZE|WEIGHT|"
    r"SCALE|MATERIAL|MATL|REV(?:ISION)?|DWG|DRG|FINISH|TOLERANCES?)\b.*$",
    re.IGNORECASE,
)


# 02, B, A1, 2B, 01-A ... (a plain word such as "table" is not a revision)
_PLAUSIBLE_REVISION = re.compile(r"(?:[A-Z]{1,2}|\d{1,3}[A-Z]?|[A-Z]\d{1,2}|\d{1,2}[-.][A-Z0-9]{1,2})", re.I)
_TITLE_BLOCK_MIN_CONFIDENCE = 0.65


def _title_text_is_confident(text):
    return text.confidence is None or text.confidence >= _TITLE_BLOCK_MIN_CONFIDENCE


def _title_text_box(text):
    if not text.bbox or len(text.bbox) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in text.bbox)
    except (TypeError, ValueError):
        return None
    if x1 < x0 or y1 < y0:
        return None
    return x0, y0, x1, y1


def _title_value_distance(label, value):
    """Measure a nearby title-block cell without assuming image/CAD Y direction."""
    label_box = _title_text_box(label)
    value_box = _title_text_box(value)
    if label_box and value_box:
        lx0, ly0, lx1, ly1 = label_box
        vx0, vy0, vx1, vy1 = value_box
        label_height = max(1.0, ly1 - ly0)
        value_height = max(1.0, vy1 - vy0)
        text_height = max(label_height, value_height)
        row_distance = abs((ly0 + ly1 - vy0 - vy1) / 2)
        horizontal_gap = vx0 - lx1
        if (
            row_distance <= text_height * 0.75
            and horizontal_gap >= -text_height * 0.25
            and horizontal_gap <= max(80.0, text_height * 12)
        ):
            return (max(0.0, horizontal_gap) ** 2 + row_distance ** 2) ** 0.5

        overlap = max(0.0, min(lx1, vx1) - max(lx0, vx0))
        narrower_width = max(1.0, min(lx1 - lx0, vx1 - vx0))
        vertical_gap = max(0.0, max(ly0, vy0) - min(ly1, vy1))
        if overlap / narrower_width >= 0.35 and vertical_gap <= max(8.0, text_height * 2.5):
            center_distance = abs((lx0 + lx1 - vx0 - vx1) / 2)
            return (center_distance ** 2 + vertical_gap ** 2) ** 0.5
        return None

    dx = value.pos[0] - label.pos[0]
    dy = abs(value.pos[1] - label.pos[1])
    if 0 < dx <= 80 and dy <= 8:
        return (dx ** 2 + dy ** 2) ** 0.5
    if abs(dx) <= 8 and 0 < dy <= 80:
        return (dx ** 2 + dy ** 2) ** 0.5
    return None


def _clean_value(key, value):
    """Trim OCR/neighbour-cell noise from a title-block value."""
    cut = _NEXT_LABEL.sub("", value).strip()
    value = cut or value.strip()
    value = re.sub(r"^[\s:=\-\u2013\u2014]+", "", value).strip()
    if key == "scale":      # "1 : 2", "1t:2", "1;2" -> "1:2"
        m = re.match(r"\s*(\d+)\D{0,2}[:;/]\D{0,2}(\d+)", value)
        if m:
            value = f"{m.group(1)}:{m.group(2)}"
    if key == "material":   # common OCR slip: AISI -> AIS!
        value = re.sub(r"\bAIS[!1l|]", "AISI", value)
    if key == "revision" and not _PLAUSIBLE_REVISION.fullmatch(value):
        return ""           # e.g. the words "Revision table" are a label, not a revision
    return value


_LABEL_ONLY = re.compile("|".join(f"(?:{p})" for p in TITLE_PATTERNS.values()), re.I)


def _xy(v):
    """Convert an ezdxf point-like value into a plain numeric coordinate pair."""
    return (float(v[0]), float(v[1]))


def _point_segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared <= 1e-24:
        return math.dist(point, start)
    ratio = max(0.0, min(1.0, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length_squared))
    return math.dist(point, (start[0] + ratio * dx, start[1] + ratio * dy))


def _leader_target_candidates(data, point, tolerance=0.00075):
    candidates = []
    for line in data.lines:
        if line.entity_handle and _point_segment_distance(point, line.start, line.end) <= tolerance:
            candidates.append((line.entity_handle, "LINE"))
    for circle in data.circles:
        radial_error = abs(math.dist(point, circle.center) - circle.radius)
        if circle.entity_handle and radial_error <= tolerance:
            candidates.append((circle.entity_handle, "CIRCLE"))
    for arc in data.arcs:
        distance = math.dist(point, arc.center)
        angle = math.degrees(math.atan2(point[1] - arc.center[1], point[0] - arc.center[0])) % 360
        sweep = (arc.end_angle - arc.start_angle) % 360
        offset = (angle - arc.start_angle) % 360
        if arc.entity_handle and abs(distance - arc.radius) <= tolerance and offset <= sweep + 1e-7:
            candidates.append((arc.entity_handle, "ARC"))
    for polyline in data.polylines:
        vertices = polyline.vertices
        count = len(vertices) if polyline.closed else max(0, len(vertices) - 1)
        if not polyline.entity_handle:
            continue
        if any(
            _point_segment_distance(
                point, vertices[index], vertices[(index + 1) % len(vertices)]
            ) <= tolerance
            for index in range(count)
        ):
            candidates.append((polyline.entity_handle, "POLYLINE"))
    for item in data.points:
        if item.entity_handle and math.dist(point, item.location) <= tolerance:
            candidates.append((item.entity_handle, "POINT"))
    for dimension in data.dims:
        if dimension.entity_handle and any(
            math.dist(point, feature_point) <= tolerance
            for feature_point in dimension.key_points[1:]
        ):
            candidates.append((dimension.entity_handle, "DIMENSION"))
    unique = {}
    for handle, entity_type in candidates:
        unique[handle] = entity_type
    return unique


def _link_datum_references(data, leaders):
    linked = []
    for reference in data.datum_references:
        matches = [
            leader for leader in leaders
            if reference.entity_handle
            and leader["annotation_handle"].upper() == reference.entity_handle.upper()
        ]
        if not matches:
            linked.append(reference)
            continue
        target_candidates = {}
        for leader in matches:
            target_candidates.update(
                _leader_target_candidates(data, leader["arrow_point"])
            )
        target_handles = tuple(sorted(target_candidates))
        target_handle = target_handles[0] if len(matches) == 1 and len(target_handles) == 1 else None
        target_type = target_candidates.get(target_handle) if target_handle else None
        if len(matches) > 1:
            status = "multiple_leaders"
        elif len(target_handles) == 1:
            status = "explicit_leader_target_candidate"
        elif target_handles:
            status = "ambiguous_leader_target"
        else:
            status = "leader_target_not_matched"
        evidence = "; ".join(
            f"LEADER {leader['handle']} references TOLERANCE "
            f"{reference.entity_handle} and arrow point {leader['arrow_point']}"
            for leader in matches
        )
        linked.append(
            replace(
                reference,
                leader_handle=matches[0]["handle"] if len(matches) == 1 else None,
                target_entity_handle=target_handle,
                target_entity_type=target_type,
                relationship_status=status,
                target_candidates=target_handles,
                relationship_evidence=evidence,
                relationship_location=matches[0]["arrow_point"] if len(matches) == 1 else None,
            )
        )
    data.datum_references = linked


def _extract_dimension_annotation(dim):
    """Return rendered dimension text and its bounding box, if available."""
    try:
        text_entities = [
            entity
            for entity in dim.virtual_entities()
            if entity.dxftype() in {"TEXT", "MTEXT"}
        ]

        if not text_entities:
            return None, None

        # A dimension normally has one rendered annotation.
        annotation = text_entities[0]

        if annotation.dxftype() == "MTEXT":
            display_text = annotation.text
        else:
            display_text = annotation.dxf.text

        display_text = (display_text or "").strip()

        if not display_text:
            return None, None

        text_box = ezbbox.extents([annotation])

        if not text_box.has_data:
            return display_text, None

        text_bbox = (
            float(text_box.extmin.x),
            float(text_box.extmin.y),
            float(text_box.extmax.x),
            float(text_box.extmax.y),
        )

        return display_text, text_bbox

    except Exception:
        return None, None

def _norm_tag(tag: str) -> str:
    """Normalize common title-block attribute aliases to canonical field names."""
    t = tag.lower().strip().replace(" ", "_").replace("-", "_")
    aliases = {"matl": "material", "mat": "material", "drg_no": "drawing_no", "dwg_no": "drawing_no",
               "drawing_number": "drawing_no", "part_no": "drawing_no", "rev": "revision"}
    return aliases.get(t, t)


def parse_title_block(texts):
    """Extract confident title-block values from CAD or OCR text."""
    candidates = {}
    seen = set()
    pending = []

    def add_candidate(key, value, confidence, distance=0.0):
        if value:
            rank = confidence if confidence is not None else 1.0
            candidates.setdefault(key, []).append((rank, distance, value))

    for t in texts:
        if t.tag:
            key = _norm_tag(t.tag)
            if key in TITLE_PATTERNS:
                seen.add(key)
                if _title_text_is_confident(t):
                    add_candidate(key, _clean_value(key, t.text.strip()), t.confidence)

    for t in texts:
        for line in t.text.splitlines():
            for key, pat in TITLE_PATTERNS.items():
                m = re.search(pat, line.strip(), re.IGNORECASE)
                if m:
                    seen.add(key)
                    val = _clean_value(key, m.group(1))
                    if val:
                        if _title_text_is_confident(t):
                            add_candidate(key, val, t.confidence)
                    else:
                        pending.append((key, t))

    # A blank title-block label may have its value in an adjacent cell.
    for key, label in pending:
        if not _title_text_is_confident(label):
            continue
        for o in texts:
            if (
                o is label
                or not o.text.strip()
                or _LABEL_ONLY.search(o.text)
                or not _title_text_is_confident(o)
            ):
                continue
            distance = _title_value_distance(label, o)
            if distance is not None:
                add_candidate(key, _clean_value(key, o.text.strip()), o.confidence, distance)

    result = {}
    for key in seen:
        values = candidates.get(key, [])
        result[key] = min(values, key=lambda item: (item[1], -item[0]))[2] if values else ""
    return result


def _dim_has_tolerance(e):
    """Check a DXF dimension style for tolerance or limit settings."""
    try:
        from ezdxf.entities import DimStyleOverride
        o = DimStyleOverride(e)
        return bool(o.get("dimtol", 0) or o.get("dimlim", 0))
    except Exception:
        return False


def _collect_texts_from_block(insert, out, depth=0, space="model"):
    """Collect nested block text while preserving its model/paper space."""
    if depth > 3:
        return

    try:
        for v in insert.virtual_entities():
            t = v.dxftype()

            if t == "TEXT":
                out.append(
                    TextInfo(
                        v.dxf.text,
                        _xy(v.dxf.insert),
                        layer=v.dxf.layer,
                        space=space,
                        entity_handle=v.dxf.get("handle"),
                    )
                )

            elif t == "MTEXT":
                out.append(
                    TextInfo(
                        v.plain_text(),
                        _xy(v.dxf.insert),
                        layer=v.dxf.layer,
                        space=space,
                        entity_handle=v.dxf.get("handle"),
                    )
                )

            elif t == "INSERT":
                _collect_texts_from_block(
                    v,
                    out,
                    depth + 1,
                    space,
                )

    except Exception:
        pass


def extract(path, outline_layers=("OUTLINE", "0", "VISIBLE")) -> DrawingData:
    """Read one DXF and normalize its entities into ``DrawingData``."""
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    data = DrawingData(path=path, dxf_path=path)
    data.units = INSUNITS.get(doc.units, "unitless")
    data.layers = [l.dxf.name for l in doc.layers]
    outline = []
    outline_set = {l.upper() for l in outline_layers}
    leaders = []

    def handle_text_like(e, t, space="model"):
        """Append supported text entities and block attributes to the data."""
        if t == "TEXT":
            data.texts.append(
                TextInfo(
                    e.dxf.text,
                    _xy(e.dxf.insert),
                    layer=e.dxf.layer,
                    space=space,
                    entity_handle=e.dxf.get("handle"),
                )
            )

        elif t == "MTEXT":
            data.texts.append(
                TextInfo(
                    e.plain_text(),
                    _xy(e.dxf.insert),
                    layer=e.dxf.layer,
                    space=space,
                    entity_handle=e.dxf.get("handle"),
                )
            )

        elif t == "MULTILEADER":
            try:
                data.texts.append(
                    TextInfo(
                        e.context.mtext.default_content,
                        _xy(e.context.mtext.insert),
                        layer=e.dxf.layer,
                        space=space,
                        entity_handle=e.dxf.get("handle"),
                    )
                )
            except Exception:
                pass

        elif t == "INSERT":
            for a in e.attribs:
                data.texts.append(
                    TextInfo(
                        a.dxf.text,
                        _xy(a.dxf.insert),
                        tag=a.dxf.tag,
                        layer=a.dxf.layer,
                        space=space,
                        entity_handle=a.dxf.get("handle"),
                    )
                )

            _collect_texts_from_block(
                e,
                data.texts,
                space=space,
            )

    # Read model-space entities once, retaining CAD-native dimension values and
    # collecting outline entities only from configured layers.
    for e in msp:
        t = e.dxftype()
        try:
            if t == "DIMENSION":
                dtype = DIMTYPES.get(e.dimtype, "other")
                try:
                    m = e.get_measurement()
                    m = float(m) if isinstance(m, (int, float)) else None
                except Exception:
                    m = None

                txt = (e.dxf.get("text", "") or "").strip()
                pos = e.dxf.get("text_midpoint", None) or e.dxf.get("defpoint", None)

                kp = tuple(
                    tuple(round(c, 3) for c in _xy(e.dxf.get(k)))
                    for k in ("defpoint", "defpoint2", "defpoint3")
                    if e.dxf.hasattr(k)
                )

                display_text, text_bbox = _extract_dimension_annotation(e)

                angle = None

                if dtype == "linear":
                    try:
                        angle = float(e.dxf.get("angle", 0.0))
                    except (TypeError, ValueError):
                        angle = None

                data.dims.append(
                    DimInfo(
                        dtype,
                        m,
                        txt or None,
                        _xy(pos) if pos is not None else None,
                        kp,
                        _dim_has_tolerance(e) or bool(
                            re.search(r"±|%%p|\+/-", txt or "")
                        ),
                        display_text,
                        text_bbox,
                        space="model",
                        angle=angle,
                        entity_handle=e.dxf.get("handle"),
                    )
                )

            elif t == "POINT":
                data.points.append(
                    PointInfo(
                        _xy(e.dxf.location),
                        e.dxf.layer,
                        e.dxf.get("handle"),
                    )
                )  

            elif t == "CIRCLE":
                data.circles.append(
                    CircleInfo(
                        _xy(e.dxf.center),
                        float(e.dxf.radius),
                        e.dxf.layer,
                        e.dxf.get("handle"),
                    )
                )

            elif t == "LINE":
                data.lines.append(
                    LineInfo(
                        _xy(e.dxf.start),
                        _xy(e.dxf.end),
                        e.dxf.layer,
                        e.dxf.get("handle"),
                    )
                )

            elif t == "ARC":
                data.arcs.append(
                    ArcInfo(
                        _xy(e.dxf.center),
                        float(e.dxf.radius),
                        float(e.dxf.start_angle),
                        float(e.dxf.end_angle),
                        e.dxf.layer,
                        e.dxf.get("handle"),
                    )
                )

            elif t == "SPLINE":
                data.splines.append(
                    SplineInfo(
                        control_points=[
                            _xy(point)
                            for point in e.control_points
                        ],
                        fit_points=[
                            _xy(point)
                            for point in e.fit_points
                        ],
                        degree=int(e.dxf.degree),
                        knots=[
                            float(value)
                            for value in e.knots
                        ],
                        weights=[
                            float(value)
                            for value in e.weights
                        ],
                        layer=e.dxf.layer,
                        entity_handle=e.dxf.get("handle"),
                    )
                )

            elif t == "LWPOLYLINE":
                points = list(e.get_points("xyb"))
                closed = bool(e.closed)
                if len(points) > 3 and math.dist(points[0][:2], points[-1][:2]) <= 1e-6:
                    points, closed = points[:-1], True
                
                data.polylines.append(
                    PolylineInfo(
                        vertices=[
                            (float(p[0]), float(p[1]))
                            for p in points
                            ],
                            closed=closed,
                            bulges=[
                                float(p[2])
                                for p in points
                            ],
                            layer=e.dxf.layer,
                            entity_handle=e.dxf.get("handle"),
                    )
                )

            elif t == "POLYLINE":
                vertices = list(e.vertices)
                
                data.polylines.append(
                    PolylineInfo(
                        vertices=[
                            _xy(v.dxf.location)
                            for v in vertices
                        ],
                        closed=bool(e.is_closed),
                        bulges=[
                            float(v.dxf.get("bulge", 0.0))
                            for v in vertices
                        ],
                        layer=e.dxf.layer,
                        entity_handle=e.dxf.get("handle"),
                    )
                )

            elif t == "TOLERANCE":
                data.fcf_count += 1
                insertion = e.dxf.get("insert")
                data.datum_references.extend(
                    parse_tolerance_frame(
                        e.dxf.get("content", ""),
                        source="dxf_tolerance",
                        location=_xy(insertion) if insertion is not None else None,
                        entity_handle=e.dxf.get("handle"),
                    )
                )
            elif t == "LEADER":
                vertices = [_xy(point) for point in e.vertices]
                annotation_handle = e.dxf.get("annotation_handle")
                if annotation_handle and vertices:
                    leaders.append({
                        "handle": e.dxf.get("handle"),
                        "annotation_handle": annotation_handle,
                        "arrow_point": vertices[0],
                    })
            else:
                handle_text_like(e, t)
            if t in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC") and e.dxf.layer.upper() in outline_set:
                outline.append(e)
        except Exception as ex:   # one bad entity must not fail the whole file
            data.notes.append(f"Skipped {t}: {ex}")

    # Title blocks often live in paper-space layouts rather than model space.
    for layout in doc.layouts:
        if layout.name.lower() == "model":
            continue
        for e in layout:
            try:
                handle_text_like(e, e.dxftype(), space="paper")
            except Exception:
                pass

    if outline:
        box = ezbbox.extents(outline)
        if box.has_data:
            data.bbox = (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y)
    data.datum_references.extend(
        extract_datum_references(data.texts, source="dxf_text")
    )
    _link_datum_references(data, leaders)
    data.title_block = parse_title_block(data.texts)
    return data
