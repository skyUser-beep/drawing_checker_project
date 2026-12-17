"""Extract DXF entities into the shared drawing data model."""
import re
import ezdxf
from ezdxf import bbox as ezbbox
from .models import (
    DrawingData,
    DimInfo,
    CircleInfo,
    LineInfo,
    ArcInfo,
    PolylineInfo,
    TextInfo,
    PointInfo,
)

INSUNITS = {0: "unitless", 1: "inch", 2: "foot", 4: "mm", 5: "cm", 6: "m"}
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
    """Extract canonical title-block values from CAD or OCR text."""
    tb = {}
    for t in texts:
        if t.tag:
            key = _norm_tag(t.tag)
            if key in TITLE_PATTERNS:
                tb[key] = t.text.strip()
    pending = {}
    for t in texts:
        for line in t.text.splitlines():
            for key, pat in TITLE_PATTERNS.items():
                if key in tb:
                    continue
                m = re.search(pat, line.strip(), re.IGNORECASE)
                if m:
                    val = _clean_value(key, m.group(1))
                    if val:
                        tb[key] = val
                    else:
                        pending[key] = t
    # A blank title-block label may have its value in an adjacent cell; choose
    # the nearest non-label text to the right on the same row or just below.
    for key, label in pending.items():
        if key in tb:
            continue
        best, best_d = None, None
        for o in texts:
            if o is label or not o.text.strip() or _LABEL_ONLY.search(o.text):
                continue
            dx, dy = o.pos[0] - label.pos[0], label.pos[1] - o.pos[1]
            if (0 < dx <= 80 and abs(dy) <= 3) or (abs(dx) <= 3 and 0 < dy <= 8):
                d = (dx ** 2 + dy ** 2) ** 0.5
                if best is None or d < best_d:
                    best, best_d = o, d
        tb[key] = best.text.strip() if best else ""
    return tb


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
                    )
                )

            elif t == "MTEXT":
                out.append(
                    TextInfo(
                        v.plain_text(),
                        _xy(v.dxf.insert),
                        layer=v.dxf.layer,
                        space=space,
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

    def handle_text_like(e, t, space="model"):
        """Append supported text entities and block attributes to the data."""
        if t == "TEXT":
            data.texts.append(
                TextInfo(
                    e.dxf.text,
                    _xy(e.dxf.insert),
                    layer=e.dxf.layer,
                    space=space,
                )
            )

        elif t == "MTEXT":
            data.texts.append(
                TextInfo(
                    e.plain_text(),
                    _xy(e.dxf.insert),
                    layer=e.dxf.layer,
                    space=space,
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
                    )
                )

            elif t == "POINT":
                data.points.append(
                    PointInfo(
                        _xy(e.dxf.location),
                        e.dxf.layer
                    )
                )  

            elif t == "CIRCLE":
                data.circles.append(
                    CircleInfo(
                        _xy(e.dxf.center),
                        float(e.dxf.radius),
                        e.dxf.layer
                    )
                )

            elif t == "LINE":
                data.lines.append(
                    LineInfo(
                        _xy(e.dxf.start),
                        _xy(e.dxf.end),
                        e.dxf.layer
                    )
                )

            elif t == "ARC":
                data.arcs.append(
                    ArcInfo(
                        _xy(e.dxf.center),
                        float(e.dxf.radius),
                        float(e.dxf.start_angle),
                        float(e.dxf.end_angle),
                        e.dxf.layer
                    )
                )

            elif t == "LWPOLYLINE":
                points = list(e.get_points("xyb"))
                
                data.polylines.append(
                    PolylineInfo(
                        vertices=[
                            (float(p[0]), float(p[1]))
                            for p in points
                            ],
                            closed=bool(e.closed),
                            bulges=[
                                float(p[2])
                                for p in points
                            ],
                            layer=e.dxf.layer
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
                        layer=e.dxf.layer
                    )
                )

            elif t == "TOLERANCE":
                data.fcf_count += 1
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
    data.title_block = parse_title_block(data.texts)
    return data
