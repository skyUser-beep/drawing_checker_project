"""Store approved drawing features and compare similar parts with SQLite."""
import json, re, sqlite3, math
from .models import Finding
from collections import Counter
from .dimension_checks import displayed_number
import logging

logger = logging.getLogger(__name__)


class ApprovedDrawingExists(ValueError):
    """Raised when an import would replace an approved history record."""


class RevisionAlreadyExists(ValueError):
    """Raised when a revision label already stores different drawing features."""


# Specifications a similar approved drawing may state (flag name -> regex over the drawing text).
# The first three reuse the regexes in config/standards.yaml; deburr is defined here.
_DEBURR = r"DEBURR|BREAK\s+(?:ALL\s+)?(?:SHARP\s+)?EDGES?|REMOVE\s+BURRS?"
_SPEC_LABELS = {
    "surface_finish": "surface finish",
    "heat_treatment": "heat treatment",
    "general_tolerance": "a general tolerance note",
    "deburr": "a deburr / edge-break note",
}

def _circle_layout(data):
    """Return normalized pairwise circle-center distances for similarity ranking."""
    circles = getattr(data, "circles", []) or []
    bbox = getattr(data, "bbox", None)

    if not bbox or len(circles) < 2:
        return None

    try:
        xmin, ymin, xmax, ymax = map(float, bbox)
        diagonal = ((xmax - xmin) ** 2 + (ymax - ymin) ** 2) ** 0.5

        if not diagonal or not all(
            math.isfinite(v) for v in (xmin, ymin, xmax, ymax, diagonal)
        ):
            return None

        centers = []
        for circle in circles:
            center = getattr(circle, "center", None)
            if not center or len(center) < 2:
                continue

            x, y = float(center[0]), float(center[1])
            if math.isfinite(x) and math.isfinite(y):
                centers.append((x, y))

        if len(centers) < 2:
            return None

        distances = []
        for i, (x1, y1) in enumerate(centers):
            for x2, y2 in centers[i + 1:]:
                distance = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
                distances.append(round(distance / diagonal, 5))

        return sorted(distances)

    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def _spec_flags(data, cfg=None):
    """Identify specifications using the supplied company configuration."""
    if cfg is None:
        from .engine import load_config
        cfg = load_config()

    text = "\n".join(
        [t.text for t in data.texts]
        + [
            x for d in data.dims
            for x in (d.text_override, d.display_text)
            if x
        ]
    )

    patterns = {
        "surface_finish": cfg["surface_finish_regex"],
        "heat_treatment": cfg["heat_treatment_regex"],
        "general_tolerance": cfg["general_tolerance_regex"],
        "deburr": _DEBURR,
    }

    return {
        name: bool(re.search(rx, text, re.IGNORECASE))
        for name, rx in patterns.items()
    }

def _dimension_patterns(data):
    """Extract a compact summary of drawing dimensions."""
    dims = getattr(data, "dims", []) or []

    type_counts = Counter()
    measurements = []
    tolerance_count = 0
    override_count = 0

    for dim in dims:
        dtype = getattr(dim, "dtype", "other") or "other"
        type_counts[dtype] += 1

        value = displayed_number(dim)

        if value is not None:
            try:
                value = float(value)

                if math.isfinite(value):
                    measurements.append({
                        "type": dtype,
                        "value": round(value, 3),
                    })
            except (TypeError, ValueError, OverflowError):
                pass

        if getattr(dim, "has_tolerance", False):
            tolerance_count += 1

        if getattr(dim, "text_override", None):
            override_count += 1

    measurements.sort(key=lambda item: (item["type"], item["value"]))

    return {
        "dimension_count": len(dims),
        "dimension_types": dict(sorted(type_counts.items())),
        "dimension_values": measurements,
        "tolerance_count": tolerance_count,
        "override_count": override_count,
    }

def _dimension_similarity(current, reference):
    """Return a conservative difference score, or None if data is invalid."""

    if not isinstance(current, dict) or not isinstance(reference, dict):
        return None

    current_types = current.get("dimension_types")
    reference_types = reference.get("dimension_types")

    if not isinstance(current_types, dict) or not isinstance(reference_types, dict):
        return None

    def valid_count(value):
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
        )

    if not all(valid_count(v) for v in current_types.values()):
        return None

    if not all(valid_count(v) for v in reference_types.values()):
        return None

    type_names = set(current_types) | set(reference_types)

    if not type_names:
        return None

    current_count = current.get("dimension_count", 0)
    reference_count = reference.get("dimension_count", 0)
    current_tolerance = current.get("tolerance_count", 0)
    reference_tolerance = reference.get("tolerance_count", 0)

    counts = (
        current_count,
        reference_count,
        current_tolerance,
        reference_tolerance,
    )
    if not all(valid_count(value) for value in counts):
        return None

    type_difference = sum(
        abs(current_types.get(name, 0) - reference_types.get(name, 0))
        for name in type_names
    )

    type_total = max(
        sum(current_types.values()),
        sum(reference_types.values()),
        1,
    )

    type_score = type_difference / type_total

    tolerance_score = abs(
        current_tolerance - reference_tolerance
    ) / max(current_count, reference_count, 1)

    return type_score + tolerance_score

def _unusual_dimensions(current, references, tolerance, agreement):
    """Find current dimensions with insufficient one-to-one reference support."""
    current_values = current.get("dimension_values", [])
    if not current_values or not references:
        return []

    # Keep only valid current dimensions, preserving their original order.
    items = [
        item for item in current_values
        if isinstance(item, dict)
        and item.get("type") is not None
        and isinstance(item.get("value"), (int, float))
        and math.isfinite(item["value"])
    ]

    if not items:
        return []

    # For every reference drawing, calculate one-to-one dimension matches.
    matched_by_reference = []
    reference_values_by_type = {}

    for _, features in references:
        patterns = features.get("dimension_patterns") or {}
        values = patterns.get("dimension_values")

        if not isinstance(values, list):
            values = []

        valid_values = [
            entry for entry in values
            if isinstance(entry, dict)
            and entry.get("type") is not None
            and isinstance(entry.get("value"), (int, float))
            and math.isfinite(entry["value"])
        ]

        for entry in valid_values:
            reference_values_by_type.setdefault(
                entry["type"], []
            ).append(round(entry["value"], 3))

        matched_current = set()

        # Process each dimension type separately.
        dimension_types = {item["type"] for item in items}

        for dtype in dimension_types:
            current_indices = [
                i for i, item in enumerate(items)
                if item["type"] == dtype
            ]

            ref_numbers = [
                entry["value"] for entry in valid_values
                if entry["type"] == dtype
            ]

            # Maximum bipartite matching: each reference dimension
            # can support at most one current dimension.
            assigned_reference = {}

            def try_match(current_index, visited):
                value = items[current_index]["value"]

                for ref_index, ref_value in enumerate(ref_numbers):
                    if ref_index in visited:
                        continue

                    if abs(value - ref_value) > tolerance:
                        continue

                    visited.add(ref_index)

                    if (
                        ref_index not in assigned_reference
                        or try_match(
                            assigned_reference[ref_index], visited
                        )
                    ):
                        assigned_reference[ref_index] = current_index
                        return True

                return False

            for current_index in current_indices:
                try_match(current_index, set())

            matched_current.update(assigned_reference.values())

        matched_by_reference.append(matched_current)

    findings = []

    for index, item in enumerate(items):
        dtype = item["type"]

        # Preserve the existing rule: every reference must contain
        # at least one dimension of this type.
        type_reference_count = 0
        for _, features in references:
            patterns = features.get("dimension_patterns") or {}
            values = patterns.get("dimension_values") or []

            if not isinstance(values, list):
                continue

            if any(
                isinstance(entry, dict) and entry.get("type") == dtype
                for entry in values
                
            ):
                type_reference_count += 1

        if type_reference_count < len(references):
            continue

        supported = sum(
            index in matched
            for matched in matched_by_reference
        )

        reference_count = len(references)

        if supported / reference_count >= agreement:
            continue

        findings.append({
            "type": dtype,
            "value": item["value"],
            "reference_values": sorted(
                reference_values_by_type.get(dtype, [])
            ),
            "support": supported,
            "reference_count": reference_count,
        })

    return findings

def _features(data, cfg=None):
    """Reduce extracted CAD data to units, size, hole-diameter, and material features."""
    w = h = 0.0
    if data.bbox:
        w, h = data.bbox[2] - data.bbox[0], data.bbox[3] - data.bbox[1]
    circle_diameters = sorted(round(c.diameter, 2) for c in data.circles)
    return {
        "w": round(max(w, h), 2), "h": round(min(w, h), 2),
        "units": data.units,
        "holes": circle_diameters,
        # These are circular-entity counts, not guaranteed hole counts. Older
        # database rows remain readable because comparison treats this field as optional.
        "hole_count": len(data.circles),
        "circle_layout": _circle_layout(data),
        "dimension_patterns": _dimension_patterns(data),
        "material": (data.title_block.get("material") or "").strip().lower(),
        "specs": _spec_flags(data, cfg),    # absent in records stored by older versions
    }


class HistoryDB:
    """SQLite access layer for approved drawing feature records."""

    def __init__(self, path="history.db"):
        """Open or create the history database at ``path``."""
        self.con = sqlite3.connect(path)
        self.con.execute("""CREATE TABLE IF NOT EXISTS drawings(
            id TEXT PRIMARY KEY, category TEXT, approved INTEGER, features TEXT)""")
        self.con.execute("""CREATE TABLE IF NOT EXISTS revisions(
            drawing_id TEXT, revision TEXT, features TEXT, saved_at REAL DEFAULT (strftime('%s','now')),
            PRIMARY KEY(drawing_id, revision))""")

    def close(self):
        """Close the SQLite database connection."""
        if self.con:
            self.con.close()

    def add(self, drawing_id, category, data, approved=True, cfg=None):
        """Insert a drawing record without silently replacing approved history."""
        features = json.dumps(_features(data, cfg))
        try:
            self.con.execute("BEGIN IMMEDIATE")
            existing = self.con.execute(
                "SELECT approved FROM drawings WHERE id=?",
                (drawing_id,),
            ).fetchone()
            if existing and bool(existing[0]):
                raise ApprovedDrawingExists(
                    f"Approved drawing '{drawing_id}' already exists."
                )
            if existing:
                self.con.execute(
                    "UPDATE drawings SET category=?, approved=?, features=? WHERE id=?",
                    (category, int(approved), features, drawing_id),
                )
            else:
                self.con.execute(
                    "INSERT INTO drawings(id, category, approved, features) VALUES(?,?,?,?)",
                    (drawing_id, category, int(approved), features),
                )
            self.con.commit()
        except Exception:
            if self.con.in_transaction:
                self.con.rollback()
            raise

    def save_revision(self, drawing_id, revision, features):
        """Store one immutable revision; repeated identical imports are idempotent."""
        encoded = json.dumps(features)
        try:
            self.con.execute("BEGIN IMMEDIATE")
            existing = self.con.execute(
                "SELECT features FROM revisions WHERE drawing_id=? AND revision=?",
                (drawing_id, revision),
            ).fetchone()
            if existing:
                if json.loads(existing[0]) == features:
                    self.con.commit()
                    return False
                raise RevisionAlreadyExists(
                    f"Revision '{revision}' for drawing '{drawing_id}' already exists "
                    "with different features; existing history was preserved."
                )
            self.con.execute(
                "INSERT INTO revisions(drawing_id, revision, features) VALUES(?,?,?)",
                (drawing_id, revision, encoded),
            )
            self.con.commit()
            return True
        except Exception:
            if self.con.in_transaction:
                self.con.rollback()
            raise

    def latest_revision(self, drawing_id):
        """Return (revision, features) of the most recently saved revision, or None."""
        row = self.con.execute("SELECT revision, features FROM revisions WHERE drawing_id=? "
                               "ORDER BY saved_at DESC, rowid DESC LIMIT 1", (drawing_id,)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def list_revisions(self, drawing_id):
        """Return saved revision labels of a drawing, oldest first."""
        return [r[0] for r in self.con.execute(
            "SELECT revision FROM revisions WHERE drawing_id=? ORDER BY saved_at, rowid", (drawing_id,))]

    def list(self):
        """Return stored reference drawings for the API."""
        return [{"id": r[0], "category": r[1], "approved": bool(r[2])}
                for r in self.con.execute("SELECT id,category,approved FROM drawings ORDER BY id")]

    def delete(self, drawing_id):
        """Delete a drawing and its associated revisions."""
        try:
            with self.con:
                cur = self.con.execute(
                    "DELETE FROM drawings WHERE id=?",
                    (drawing_id,),
                )
                
                if cur.rowcount > 0:
                    self.con.execute(
                        "DELETE FROM revisions WHERE drawing_id=?",
                        (drawing_id,),
                    )

            return cur.rowcount > 0

        except sqlite3.Error:
            raise
    
    def similar_with_scores(self, category, feats, size_tol, k):
        """Return ranked approved references with transparent heuristic score details."""
        rows = self.con.execute(
            "SELECT id, features FROM drawings WHERE category=? AND approved=1",
            (category,),
        ).fetchall()

        scored = []

        current_layout = feats.get("circle_layout")
        current_dimensions = feats.get("dimension_patterns")

        for did, raw_features in rows:
            try:
                f = json.loads(raw_features)
            except (json.JSONDecodeError, TypeError) as exc:
                logger.warning(
                    "Skipping corrupt history record %s: %s",
                    did,
                    exc,
                )
                continue

            if not isinstance(f, dict):
                logger.warning(
                    "Skipping history record %s: features must be a JSON object",
                    did,
                )
                continue

            if feats.get("units") and f.get("units") != feats["units"]:
                continue

            current_w = feats.get("w", 0)
            current_h = feats.get("h", 0)
            ref_w = f.get("w", 0)
            ref_h = f.get("h", 0)

            if not current_w or not current_h or not ref_w or not ref_h:
                continue

            dw = abs(ref_w - current_w) / current_w
            dh = abs(ref_h - current_h) / current_h

            if dw > size_tol or dh > size_tol:
                continue

            size_difference = dw + dh
            geometry_score = 0.0
            geometry_difference = None

            reference_layout = f.get("circle_layout")

            # Missing geometry in either record keeps the legacy ranking neutral.
            if current_layout and reference_layout:
                if len(current_layout) == len(reference_layout):
                    geometry_difference = sum(
                        abs(a - b)
                        for a, b in zip(current_layout, reference_layout)
                    ) / max(len(current_layout), 1)
                else:
                    geometry_difference = 1.0
                geometry_score = geometry_difference

            reference_dimensions = f.get("dimension_patterns")
            dimension_score = _dimension_similarity(
                current_dimensions,
                reference_dimensions,
            )
            
            total_score = size_difference + geometry_score
            if dimension_score is not None:
                total_score += dimension_score

            scored.append((
                total_score,
                did,
                f,
                {
                    "size_relative_difference": round(size_difference, 5),
                    "circle_layout_difference": (
                        round(geometry_difference, 5)
                        if geometry_difference is not None else None
                    ),
                    "dimension_pattern_difference": (
                        round(dimension_score, 5)
                        if dimension_score is not None else None
                    ),
                },
            ))

        scored.sort(key=lambda item: (item[0], item[1]))

        return [
            {
                "id": did,
                "features": features,
                "score": round(100 / (1 + distance), 1),
                "total_difference": round(distance, 5),
                "signals": signals,
            }
            for distance, did, features, signals in scored[:k]
        ]

    def similar(self, category, feats, size_tol, k):
        """Return approved drawings ranked by size and available circle layout."""
        return [
            (match["id"], match["features"])
            for match in self.similar_with_scores(category, feats, size_tol, k)
        ]

def compare_history(data, cfg, category, db):
    """Suggest review when similar approved drawings differ from the current part."""
    hc = cfg["history"]
    feats = _features(data, cfg)
    if callable(getattr(db, "similar_with_scores", None)):
        matches = db.similar_with_scores(
            category, feats, hc["size_similarity"], hc["top_k"]
        )
    else:
        # Preserve compatibility with existing HistoryDB-like adapters.
        matches = [
            {
                "id": drawing_id,
                "features": reference,
                "score": None,
                "total_difference": None,
                "signals": {
                    "size_relative_difference": None,
                    "circle_layout_difference": None,
                    "dimension_pattern_difference": None,
                },
            }
            for drawing_id, reference in db.similar(
                category, feats, hc["size_similarity"], hc["top_k"]
            )
        ]
    data.history_matches = [
        {
            "id": match["id"],
            "score": match["score"],
            "total_difference": match["total_difference"],
            "signals": match["signals"],
        }
        for match in matches
    ]
    refs = [(match["id"], match["features"]) for match in matches]
    if len(refs) < hc["min_refs"]:
        return [], len(refs)
    out = []
    valid_ref_dias = []

    # Only references with at least one valid circular diameter count
    # as evidence for H001. Missing or malformed legacy data is ignored.
    for _, reference_features in refs:
        raw_diameters = reference_features.get("holes")
        if not isinstance(raw_diameters, list):
            continue

        diameters = {
            float(value)
            for value in raw_diameters
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and value >= 0
            )
        }

        # An empty list is valid evidence of no detected circular features.
        # A non-empty list with no valid numeric values is malformed.
        if not raw_diameters or diameters:
            valid_ref_dias.append(diameters)

    def safe_history_number(key, default, minimum, maximum=None):
        try:
            value = float(hc.get(key, default))
        except (TypeError, ValueError, OverflowError):
            return default

        if not math.isfinite(value) or value < minimum:
            return default
        if maximum is not None and value > maximum:
            return default
        return value

    hole_agreement = safe_history_number(
        "hole_agreement", 0.8, 0.0, 1.0
    )
    hole_tolerance = safe_history_number(
        "hole_diameter_tolerance", 0.01, 0.0
    )

    for dia in sorted(set(feats["holes"])):
        if not valid_ref_dias:
            break

        supporting_refs = [
            did
            for did, reference_features in refs
            if isinstance(reference_features.get("holes"), list)
            and any(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and value >= 0
                and abs(float(value) - dia) <= hole_tolerance
                for value in reference_features["holes"]
            )
        ]

        support = len(supporting_refs)
        reference_count = len(valid_ref_dias)

        if support / reference_count < hole_agreement:
            ids = ", ".join(supporting_refs) or "none"
            out.append(Finding(
                "SUGGESTION", "H001",
                "Hole diameter differs from similar approved parts",
                (
                    f"Diameter {dia:g} is supported by {support} of "
                    f"{reference_count} references with valid circular-feature "
                    f"data (required agreement: {hole_agreement:.0%}; "
                    f"supporting refs: {ids}). The engineer should verify. "
                    "Do not auto-replace."
                ),
                evidence=(
                    f"diameter={dia}; support={support}; "
                    f"reference_count={reference_count}; refs={ids}"
                ),
            ))
    mats = {f["material"] for _, f in refs if f.get("material")}
    if feats["material"] and mats and feats["material"] not in mats:
        out.append(Finding("SUGGESTION", "H002", "Material differs from similar parts",
                           f"Similar approved parts use {sorted(mats)}, but this drawing specifies '{feats['material']}'."))

    # Newer feature records include circular-entity counts. Do not compare old
    # rows that predate this field, and only flag when all selected references
    # agree on one count. This remains a review suggestion, not a design error.
    reference_counts = [f.get("hole_count") for _, f in refs]
    if (reference_counts and all(count is not None for count in reference_counts)
            and len(set(reference_counts)) == 1
            and feats["hole_count"] != reference_counts[0]):
        ids = ", ".join(d for d, _ in refs)
        out.append(Finding(
            "SUGGESTION", "H003", "Circular feature count differs from similar approved parts",
            (
                f"This drawing contains {feats['hole_count']} circular entities, while "
                f"the selected similar approved drawings ({ids}) each contain "
                f"{reference_counts[0]}. Circular entities may not all be holes; "
                "confirm the component match and intended feature count. No geometry was changed."
            ),
            evidence=f"current_count={feats['hole_count']}; reference_counts={reference_counts}; refs={ids}",
        ))
    # H004: a specification that (almost) all similar approved drawings state but this one does not.
    for flag, label in _SPEC_LABELS.items():
        known = [(did, f["specs"][flag]) for did, f in refs if flag in f.get("specs", {})]
        if len(known) < hc["min_refs"] or feats["specs"][flag]:
            continue
        having = [did for did, has in known if has]
        if len(having) / len(known) >= hc.get("spec_agreement", 0.8):
            ids = ", ".join(having)
            out.append(Finding(
                "SUGGESTION", "H004", f"Similar approved parts state {label}",
                f"{len(having)} of {len(known)} similar approved drawings state {label} (refs: {ids}); "
                "this drawing does not. The engineer should decide whether it is needed.",
                evidence=f"refs={ids}",
                suggested_verification="Compare with the referenced drawings. Nothing is added automatically."))

    # H005: dimension values differ from similar approved drawings.
    dimension_cfg = hc
    tolerance = float(dimension_cfg.get("dimension_tolerance", 0.01))
    agreement = float(dimension_cfg.get("dimension_agreement", 0.8))

    current_dimensions = feats.get("dimension_patterns") or {}

    unusual = _unusual_dimensions(
        current_dimensions,
        refs,
        tolerance,
        agreement,
    )

    for item in unusual:
        ids = ", ".join(
            did for did, _ in refs
        )

        out.append(Finding(
            "SUGGESTION",
            "H005",
            "Dimension differs from similar approved drawings",
            (
                f"{item['type']} dimension value {item['value']:g} "
                f"has support in only {item['support']} of "
                f"{item['reference_count']} similar approved drawings. "
                f"Reference values: {item['reference_values']}. "
                f"References: {ids}. Engineer review required; "
                "do not automatically change this dimension."
            ),
            evidence=(
                f"type={item['type']}; value={item['value']}; "
                f"reference_values={item['reference_values']}; refs={ids}"
            ),
            suggested_verification=(
                "Check the dimension against the approved reference drawings "
                "and applicable engineering requirements."
            ),
        ))

    return out, len(refs)
