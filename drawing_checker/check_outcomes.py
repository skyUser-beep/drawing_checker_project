"""Capture additive pass/fail outcomes for deterministic rule runners."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import math
import re
from pathlib import Path

from .ai.text_blocks import callout_blocks
from .dimension_checks import _QUANTITY
from .models import TextInfo
from .tolerance_checks import (
    _DANGLING_PM,
    _GENERAL_SCALAR,
    _ISO_CLASS,
    _TIERS,
    _free_texts,
    _individual,
    _iso_tolerance,
    _texts,
)

_ACTIVE_COLLECTOR = ContextVar("drawing_checker_outcome_collector", default=None)

_RULE_CODES = {
    "R001": "Required title block fields",
    "R002": "Drawing units",
    "R003": "General tolerance information",
    "R004": "Surface finish note",
    "R005": "Heat treatment note",
    "R006": "DXF dimensions present",
    "R007": "Thread depth callout",
    "R008": "Geometric tolerances",
    "R009": "Counterbore depth callout",
    "R010": "Countersink angle callout",
    "R011": "Title block detection",
    "R012": "Counterbore diameter callout",
    "R013": "Countersink diameter callout",
    "R014": "Thread designation",
}

_GEOMETRY_CODES = {
    "G001": "Hole specification",
    "G002": "Dimension value consistency",
    "G003": "Duplicate dimensions",
    "G004": "Hole edge distance",
    "G005": "Hole symmetry",
    "G006": "Open outline endpoints",
    "G007": "Duplicate line geometry",
    "G008": "Overlapping line geometry",
    "G009": "Short or zero-length lines",
    "G010": "Isolated outline geometry",
    "G011": "Duplicate polyline geometry",
    "G012": "Duplicate arc geometry",
    "G013": "Duplicate circle geometry",
    "G014": "Intersecting circle geometry",
    "G015": "Duplicate point geometry",
    "G016": "Duplicate text entities",
    "G017": "Overlapping OCR text boxes",
    "G018": "Text outside drawing boundary",
    "G019": "Conflicting dimensions",
    "G020": "Overlapping dimension annotations",
    "G021": "Dimension annotation outside boundary",
    "G022": "Readable dimension annotations",
    "G023": "Valid dimension measurements",
    "G024": "Linear dimension geometry consistency",
    "G025": "Dimension extraction completeness",
    "G026": "Polyline self-intersections",
    "G027": "Short or zero-length polyline segments",
    "G028": "Duplicate consecutive polyline vertices",
    "G029": "Closed polyline vertex sufficiency",
    "G030": "Non-consecutive repeated polyline vertices",
    "G031": "Closed polyline area",
    "G032": "Finite polyline coordinates and bulges",
    "G033": "Near-duplicate polyline vertices",
    "G034": "Nearly collinear polyline segments",
    "G035": "Inconsistent polyline segment lengths",
    "G036": "Closed polyline area ratio",
    "G037": "Open polyline path length",
    "G038": "Open polyline endpoint separation",
    "G039": "Polyline vertex count",
    "G040": "Unusually long polyline segments",
    "G041": "Closed polyline compactness",
    "G042": "Closed polyline narrow clearance",
}

_DIMENSION_CODES = {
    "D001": "Overall size dimensioning",
    "D002": "Arc radius dimensioning",
    "D003": "Angled edge dimensioning",
    "D004": "Dimension chain consistency",
    "D005": "Hole quantity callouts",
    "D006": "Hole position dimensioning",
}

_TOLERANCE_CODES = {
    "T001": "Tolerance format",
    "T002": "Tolerance magnitude",
    "T003": "Tolerance decimal consistency",
    "T004": "Individual and general tolerance consistency",
    "T005": "General tolerance consistency",
}

_POLYLINE_BULGE_UNSUPPORTED = {
    "G011": "all",
    "G026": "all",
    "G027": "segments",
    "G031": "all",
    "G033": "all",
    "G034": "all",
    "G035": "all",
    "G036": "all",
    "G037": "all",
    "G040": "all",
    "G041": "all",
    "G042": "all",
}

_POLYLINE_CODES = {"G006", "G011"} | {
    f"G{code:03d}" for code in range(26, 43)
}
_THREAD_CALLOUT = re.compile(
    r"\bM\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\b|"
    r"\b(?:UNC|UNF|UNEF)\b|\bTAP(?:PED)?\b|\bTHREADED?\s+HOLE\b",
    re.IGNORECASE,
)
_THREAD_DESIGNATION = re.compile(
    r"\bM\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\b|"
    r"\b(?:\d+\s*/\s*\d+|\d+(?:\.\d+)?)\s*-\s*\d+\s*(?:UNC|UNF|UNEF)\b",
    re.IGNORECASE,
)
_THREAD_MARKER = re.compile(r"\bTAP(?:PED)?\b|\bTHREADED?\s+HOLE\b", re.IGNORECASE)
_EXTERNAL_THREAD_CLASS = re.compile(r"\b[123]A\b", re.IGNORECASE)
_COUNTERBORE = re.compile(
    r"\b(?:C\s*['’]?\s*BORE|COUNTER\s*BORE|CB)\b", re.IGNORECASE
)
_COUNTERSINK = re.compile(
    r"\b(?:CSK|C\s*['’]?\s*SINK|COUNTER\s*SINK)\b", re.IGNORECASE
)


@contextmanager
def collect_check_outcomes():
    """Activate a request-local collector without changing the engine API."""
    collector = CheckOutcomeCollector()
    token = _ACTIVE_COLLECTOR.set(collector)
    try:
        yield collector
    finally:
        _ACTIVE_COLLECTOR.reset(token)


def record_check_group(group, findings):
    """Record a runner that returned successfully; a missing group is never a pass."""
    collector = _ACTIVE_COLLECTOR.get()
    if collector is not None:
        collector.record_group(group, findings)


def record_check_outcome(code, finding_count):
    """Record a standalone check, currently used for extraction check G025."""
    collector = _ACTIVE_COLLECTOR.get()
    if collector is not None:
        collector.record_single(code, finding_count)


def save_check_outcomes(data_dir, run_id, outcomes):
    """Persist a run ledger separately from the review database schema."""
    path = Path(data_dir) / "outcomes" / f"{int(run_id)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(outcomes), encoding="utf-8")
    return path


def load_check_outcomes(data_dir, run_id):
    """Load a persisted ledger, leaving historical runs explicitly unavailable."""
    path = Path(data_dir) / "outcomes" / f"{int(run_id)}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete_check_outcomes(data_dir, run_id):
    """Remove only the ledger belonging to a deleted run."""
    path = Path(data_dir) / "outcomes" / f"{int(run_id)}.json"
    if path.exists():
        path.unlink()


class CheckOutcomeCollector:
    """Build a code-level ledger from successfully completed rule runners."""

    def __init__(self):
        self._groups = {}
        self._single = {}

    def record_group(self, group, findings):
        self._groups[group] = tuple(findings)

    def record_single(self, code, finding_count):
        self._single[code] = max(0, int(finding_count))

    def build(self, data, findings, cfg, category):
        """Return a versioned, JSON-compatible outcome ledger."""
        all_finding_counts = {}
        for finding in findings:
            all_finding_counts[finding.code] = all_finding_counts.get(finding.code, 0) + 1

        specs = self._specs(data, cfg, category)
        checks = []
        for group, code, title, applicable, reason, unsupported_reason in specs:
            if code == "G025":
                finding_count = self._single.get(code, all_finding_counts.get(code, 0))
            else:
                group_findings = self._groups.get(group)
                finding_count = (
                    sum(item.code == code for item in group_findings)
                    if group_findings is not None
                    else all_finding_counts.get(code, 0)
                )

            if code == "G025" and not finding_count and data.source != "dxf":
                status = "not_applicable"
                reason = "Dimension extraction completeness applies only to DXF input."
            elif code == "G025" and not finding_count and code not in self._single:
                status = "skipped"
                reason = "The DXF geometry workflow did not reach the extraction check."
            elif finding_count:
                status = "failed"
                if unsupported_reason:
                    reason = unsupported_reason
                else:
                    reason = None
            elif code == "G025":
                status = "passed"
                reason = None
            elif self._blocked(data) and group not in self._groups and code != "G025":
                status = "skipped"
                reason = "The image workflow gate prevented drawing checks from running."
            elif group not in self._groups and code == "G017" and applicable:
                status = "skipped"
                reason = "OCR text-box overlap is supported for images but is not invoked by the current engine workflow."
            elif group not in self._groups and not self._source_supports(group, data):
                status = "not_applicable"
                reason = self._source_reason(group, data)
            elif group not in self._groups:
                status = "skipped"
                reason = "The rule runner did not complete for this run."
            elif unsupported_reason:
                status = "unsupported"
                reason = unsupported_reason
            elif not applicable:
                status = "not_applicable"
                reason = reason or "The drawing has no applicable input for this check."
            else:
                status = "passed"
                reason = None

            checks.append({
                "code": code,
                "title": title,
                "status": status,
                "finding_count": finding_count,
                "reason": reason,
            })

        summary = {status: 0 for status in (
            "passed", "failed", "not_applicable", "skipped", "unsupported",
        )}
        for check in checks:
            summary[check["status"]] += 1
        summary["total"] = len(checks)
        return {"schema_version": 1, "summary": summary, "checks": checks}

    def _specs(self, data, cfg, category):
        cat = cfg["categories"].get(category, cfg["categories"]["default"])
        required = cfg.get("required_title_block", [])
        missing = [field for field in required if not data.title_block.get(field)]
        image_without_title = data.source in ("image", "pdf") and len(missing) == len(required)

        rule_applicability = {
            "R001": (bool(required) and not image_without_title, "No required title-block fields apply in this run."),
            "R002": (True, None),
            "R003": (bool(cat.get("require_general_tolerance")), "This category does not require general tolerance information."),
            "R004": (bool(cat.get("require_surface_finish")), "This category does not require a surface-finish note."),
            "R005": (bool(cat.get("require_heat_treatment")), "This category does not require a heat-treatment note."),
            "R006": (data.source == "dxf", "The no-dimensions check applies only to DXF drawings."),
            "R007": (
                bool((cfg.get("phase1_checks") or {}).get("thread_depth", True))
                and self._has_callout(data, _THREAD_CALLOUT, _EXTERNAL_THREAD_CLASS),
                "No enabled thread callout requiring a depth check was found.",
            ),
            "R008": (bool(cat.get("require_gdt")) and data.source == "dxf", "GD&T is not required for this source/category."),
            "R009": (
                bool((cfg.get("phase1_checks") or {}).get("counterbore_depth", True))
                and self._has_callout(data, _COUNTERBORE),
                "No enabled counterbore callout requiring a depth check was found.",
            ),
            "R010": (
                bool((cfg.get("phase1_checks") or {}).get("countersink_angle", True))
                and self._has_callout(data, _COUNTERSINK),
                "No enabled countersink callout requiring an angle check was found.",
            ),
            "R011": (image_without_title, "The title-block fallback check applies only when no title fields were read from an image or PDF."),
            "R012": (
                bool((cfg.get("phase1_checks") or {}).get("counterbore_diameter", True))
                and self._has_callout(data, _COUNTERBORE),
                "No enabled counterbore callout was found.",
            ),
            "R013": (
                bool((cfg.get("phase1_checks") or {}).get("countersink_diameter", True))
                and self._has_callout(data, _COUNTERSINK),
                "No enabled countersink callout was found.",
            ),
            "R014": (
                bool((cfg.get("phase1_checks") or {}).get("thread_specification", True))
                and self._has_callout(data, _THREAD_MARKER, _THREAD_DESIGNATION),
                "No enabled threaded-hole callout without a designation was found.",
            ),
        }

        specs = [
            ("rules", code, title, *rule_applicability[code], None)
            for code, title in _RULE_CODES.items()
        ]
        specs.extend(self._geometry_specs(data, cfg, cat))
        specs.extend(self._dimension_specs(data, cfg))
        specs.extend(self._tolerance_specs(data, cfg))
        specs.extend(self._note_specs(data, cfg, category))
        skipped_dimensions = any(
            note.startswith("Skipped DIMENSION:") for note in data.notes
        )
        if skipped_dimensions:
            incomplete_codes = {
                "G002", "G003", "G019", "G020", "G021", "G022", "G023", "G024",
                "D004", "D005", "T002", "T003", "T004", "T005",
            }
            if cat.get("require_general_tolerance"):
                incomplete_codes.add("R003")
            if data.circles:
                incomplete_codes.update(("G001", "D006"))
            if data.bbox:
                incomplete_codes.add("D001")
            if any(arc.layer.upper() in self._outline_layers(cfg) for arc in data.arcs):
                incomplete_codes.add("D002")
            if any(
                line.layer.upper() in self._outline_layers(cfg) for line in data.lines
            ) or any(
                poly.layer.upper() in self._outline_layers(cfg) for poly in data.polylines
            ):
                incomplete_codes.add("D003")
            if any(code.startswith("M") for _, code, *_ in specs):
                incomplete_codes.update(code for _, code, *_ in specs if code.startswith("M"))
            reason = (
                "The extractor skipped one or more DIMENSION entities; "
                "this check cannot confirm the omitted information."
            )
            specs = [
                (group, code, title, applicable, check_reason,
                 unsupported_reason or (reason if code in incomplete_codes else None))
                for group, code, title, applicable, check_reason, unsupported_reason in specs
            ]
        return specs

    def _geometry_specs(self, data, cfg, cat):
        dims = data.dims
        circles = data.circles
        lines = data.lines
        polys = data.polylines
        arcs = data.arcs
        points = data.points
        texts = data.texts
        bbox = data.bbox
        eligible = {
            "G001": bool(circles) and bool((cfg.get("phase1_checks") or {}).get("hole_diameter", True)),
            "G002": any(d.text_override and d.measurement is not None for d in dims),
            "G003": sum(bool(d.key_points and len(d.key_points) >= 2) for d in dims) >= 2,
            "G004": bool(cat.get("min_edge_distance_factor") and bbox and circles),
            "G005": bool(bbox and len(circles) == 2),
            "G006": any(
                line.layer.upper() in self._outline_layers(cfg) for line in lines
            ) or any(
                poly.layer.upper() in self._outline_layers(cfg) for poly in polys
            ),
            "G007": len(lines) >= 2,
            "G008": len(lines) >= 2,
            "G009": bool(lines),
            "G010": any(line.layer.upper() in self._outline_layers(cfg) for line in lines),
            "G011": sum(bool(poly.vertices) for poly in polys) >= 2,
            "G012": len(arcs) >= 2,
            "G013": len(circles) >= 2,
            "G014": len(circles) >= 2,
            "G015": len(points) >= 2,
            "G016": len(texts) >= 2,
            "G017": data.source == "image" and sum(
                self._valid_box(text.bbox) for text in texts
            ) >= 2,
            "G018": bool(bbox and any(
                text.text and text.text.strip() and getattr(text, "space", "model") == "model"
                for text in texts
            )),
            "G019": sum(
                d.dtype == "linear" and d.measurement is not None and d.key_points and len(d.key_points) >= 2
                for d in dims
            ) >= 2,
            "G020": sum(self._valid_box(d.text_bbox) for d in dims) >= 2,
            "G021": bool(bbox and any(
                d.text_bbox and getattr(d, "space", "model") == "model" for d in dims
            )),
            "G022": any(getattr(d, "space", "model") == "model" for d in dims),
            "G023": any(
                d.dtype in {"linear", "aligned", "angular", "diameter", "radius", "ordinate"}
                and getattr(d, "space", "model") == "model" for d in dims
            ),
            "G024": any(
                d.dtype == "linear" and d.measurement is not None and d.key_points
                and len(d.key_points) >= 3 and getattr(d, "space", "model") == "model"
                for d in dims
            ),
            "G026": any(len(p.vertices) >= 4 for p in polys),
            "G027": any(len(p.vertices) >= 2 for p in polys),
            "G028": any(len(p.vertices) >= 2 for p in polys),
            "G029": any(p.closed for p in polys),
            "G030": any(len(p.vertices) >= 3 for p in polys),
            "G031": any(p.closed and len(p.vertices) >= 3 for p in polys),
            "G032": bool(polys),
            "G033": any(len(p.vertices) >= 3 for p in polys),
            "G034": any(len(p.vertices) >= 3 for p in polys),
            "G035": any(len(p.vertices) >= 4 for p in polys),
            "G036": any(p.closed and len(p.vertices) >= 3 for p in polys),
            "G037": any(not p.closed and len(p.vertices) >= 3 for p in polys),
            "G038": any(not p.closed and len(p.vertices) >= 3 for p in polys),
            "G039": bool(polys),
            "G040": any(len(p.vertices) >= 4 for p in polys),
            "G041": any(p.closed and len(p.vertices) >= 3 for p in polys),
            "G042": any(p.closed and len(p.vertices) >= 4 for p in polys),
        }
        reasons = {
            "G017": "Fewer than two valid OCR text boxes were extracted.",
        }
        specs = []
        for code, title in _GEOMETRY_CODES.items():
            if code == "G025":
                specs.append(("single", code, title, data.source == "dxf",
                              "Dimension extraction completeness applies only to DXF input.", None))
                continue
            applicable = eligible[code]
            reason = reasons.get(code)
            if not applicable and reason is None:
                reason = "No eligible geometry or annotation was extracted for this check."
            unsupported = self._polyline_unsupported_reason(code, polys) if applicable else None
            if code in _POLYLINE_CODES and code != "G032" and applicable and self._has_nonfinite_polyline(polys):
                unsupported = "Non-finite polyline coordinates or bulges can prevent this geometry check from evaluating all input."
            specs.append(("geometry", code, title, applicable, reason, unsupported))
        return specs

    def _dimension_specs(self, data, cfg):
        dims = data.dims
        bbox = data.bbox
        outlines = self._outline_layers(cfg)
        arcs = [arc for arc in data.arcs if arc.layer.upper() in outlines]
        linear_candidates = [
            d for d in dims
            if d.dtype == "linear" and d.key_points and len(d.key_points) >= 3 and d.angle is not None
        ]
        has_quantity = any(
            _QUANTITY.search(text.replace("<>", ""))
            for text in (
                [
                    t.text for t in data.texts
                    if getattr(t, "space", "model") == "model"
                ]
                + [
                    value
                    for d in dims
                    for value in (d.text_override, d.display_text)
                    if value
                ]
            )
        )
        outline_segments = any(line.layer.upper() in outlines for line in data.lines) or any(
            poly.layer.upper() in outlines for poly in data.polylines
        )
        specs = [
            ("dimensions", "D001", _DIMENSION_CODES["D001"],
             bool((cfg.get("phase1_checks") or {}).get("overall_size", True))
             and bool(bbox and ((bbox[2] - bbox[0]) > 1e-6 or (bbox[3] - bbox[1]) > 1e-6)),
             "A valid outline extent is required, or this check is disabled.", None),
            ("dimensions", "D002", _DIMENSION_CODES["D002"],
             bool((cfg.get("phase1_checks") or {}).get("arc_radius", True)) and bool(arcs),
             "No outline arcs were extracted.", None),
            ("dimensions", "D003", _DIMENSION_CODES["D003"],
             bool((cfg.get("phase1_checks") or {}).get("angular_dimension", True)) and bool(outline_segments),
             "No eligible outline segments were extracted, or this check is disabled.",
             "Curved polyline segments are excluded from the straight-edge review." if self._has_outline_bulges(data, outlines) else None),
            ("dimensions", "D004", _DIMENSION_CODES["D004"],
             bool((cfg.get("phase1_checks") or {}).get("dimension_chain", True)) and len(linear_candidates) >= 3,
             "Fewer than three candidate linear dimensions were extracted for a chain comparison.", None),
            ("dimensions", "D005", _DIMENSION_CODES["D005"],
             bool((cfg.get("phase1_checks") or {}).get("hole_quantity", True)) and has_quantity,
             "No hole-quantity callout was found.", None),
            ("dimensions", "D006", _DIMENSION_CODES["D006"],
             bool((cfg.get("phase1_checks") or {}).get("hole_position", True)) and bool(data.circles),
             "No circular features were extracted, or this check is disabled.", None),
        ]
        return specs

    def _tolerance_specs(self, data, cfg):
        all_texts = _texts(data)
        individual = list(_individual(all_texts))
        free_texts = _free_texts(data)
        dangling = any(
            _DANGLING_PM.search(text) and re.search(r"\d", text)
            for text, _ in free_texts
        )
        blob = "\n".join(text for text, _ in all_texts)
        classes = {match.group(1).lower() for match in _ISO_CLASS.finditer(blob)}
        scalars = {float(match.group("tol")) for match in _GENERAL_SCALAR.finditer(blob)}
        tiers = {len(match.group("x")) for match in _TIERS.finditer(blob)}
        metric = data.units == "mm"
        general_present = bool(classes or scalars or tiers)
        if tiers:
            comparable_general = any(
                (len(nominal_text.split(".", 1)[1]) if "." in nominal_text else 0) in tiers
                for nominal_text, *_ in individual
            )
        elif len(scalars) == 1:
            comparable_general = True
        elif len(classes) == 1 and metric:
            tolerance_class = next(iter(classes))
            comparable_general = any(
                _iso_tolerance(tolerance_class, nominal, cfg) is not None
                for _, nominal, *_ in individual
            )
        else:
            comparable_general = False
        conflicting_general = len(classes) > 1 or bool(classes and scalars and not tiers)
        t004_reason = "An individual tolerance and a comparable general tolerance are required."
        if len(classes) == 1 and not metric and not scalars and not tiers:
            t004_reason = (
                "ISO 2768 linear tolerances are compared only for drawings explicitly "
                f"identified in millimetres; drawing units are '{data.units}'."
            )
        checks = {
            "T001": (dangling, "No malformed tolerance marker was present in free text."),
            "T002": (bool(individual), "No individual tolerance value was found."),
            "T003": (bool(individual), "No individual tolerance value was found."),
            "T004": (bool(individual and general_present and comparable_general), t004_reason),
            "T005": (conflicting_general, "No competing general tolerance statements were found."),
        }
        return [
            ("tolerances", code, title, *checks[code], None)
            for code, title in _TOLERANCE_CODES.items()
        ]

    def _note_specs(self, data, cfg, category):
        rules = cfg.get("manufacturing_notes") or {}
        by_category = rules.get("by_category") or {}
        configured = list(by_category.get(category, [])) + list(by_category.get("all", []))
        conditional = rules.get("conditional") or []
        codes = {}
        for rule in configured:
            code = rule.get("code", "M001")
            codes.setdefault(code, rule.get("name", code))
        text = self._all_note_text(data)
        for rule in conditional:
            code = rule.get("code", "M002")
            codes.setdefault(code, rule.get("title", code))
        specs = []
        for code, title in codes.items():
            always_checked = any(rule.get("code", "M001") == code for rule in configured)
            triggered = any(
                rule.get("code", "M002") == code and re.search(rule["when"], text, re.IGNORECASE)
                for rule in conditional
            )
            applicable = always_checked or triggered
            if code == "M004" and not (cfg.get("phase1_checks") or {}).get("thread_class", True):
                applicable = False
            reason = None if applicable else "No configured conditional note requirement was triggered."
            specs.append(("notes", code, title, applicable, reason, None))
        return specs

    @staticmethod
    def _has_callout(data, expression, exclusion=None, require_number=False):
        texts = list(data.texts)
        for dim in data.dims:
            text = dim.text_override
            if not text or text.strip() in ("", "<>"):
                text = dim.display_text
            if text:
                texts.append(TextInfo(text, dim.pos or (0.0, 0.0)))
        for block, _ in callout_blocks(texts):
            flat = " ".join(block.split())
            if not expression.search(flat):
                continue
            if exclusion and exclusion.search(flat):
                continue
            if require_number and not re.search(r"\d", flat):
                continue
            return True
        return False

    @staticmethod
    def _all_note_text(data):
        parts = [text.text for text in data.texts]
        parts.extend(
            value for dim in data.dims for value in (dim.text_override, dim.display_text) if value
        )
        return "\n".join(parts)

    @staticmethod
    def _outline_layers(cfg):
        return {str(layer).upper() for layer in cfg.get("outline_layers", ["OUTLINE", "0", "VISIBLE"])}

    @staticmethod
    def _valid_box(box):
        if not box or len(box) != 4:
            return False
        try:
            x0, y0, x1, y1 = map(float, box)
        except (TypeError, ValueError):
            return False
        return all(math.isfinite(value) for value in (x0, y0, x1, y1)) and x0 < x1 and y0 < y1

    @staticmethod
    def _has_curved_segments(polyline, segment_only=False):
        bulges = list(polyline.bulges or [])
        if not segment_only:
            return any(abs(bulge) > 1e-9 for bulge in bulges)
        segment_count = len(polyline.vertices) if polyline.closed else max(0, len(polyline.vertices) - 1)
        return any(abs(bulges[index]) > 1e-9 for index in range(min(segment_count, len(bulges))))

    def _polyline_unsupported_reason(self, code, polylines):
        mode = _POLYLINE_BULGE_UNSUPPORTED.get(code)
        if not mode:
            return None
        targets = self._polyline_targets(code, polylines)
        if any(self._has_curved_segments(polyline, segment_only=mode == "segments") for polyline in targets):
            return "This check excludes curved polyline geometry; its result is incomplete for this drawing."
        return None

    @staticmethod
    def _polyline_targets(code, polylines):
        if code in ("G011",):
            return [poly for poly in polylines if poly.vertices]
        if code in ("G026", "G042"):
            return [poly for poly in polylines if len(poly.vertices) >= 4 and (code != "G042" or poly.closed)]
        if code in ("G031", "G036", "G041"):
            return [poly for poly in polylines if poly.closed and len(poly.vertices) >= 3]
        if code == "G037":
            return [poly for poly in polylines if not poly.closed and len(poly.vertices) >= 3]
        if code in ("G033", "G034"):
            return [poly for poly in polylines if len(poly.vertices) >= 3]
        if code in ("G035", "G040"):
            return [poly for poly in polylines if len(poly.vertices) >= 4]
        if code == "G027":
            return [poly for poly in polylines if len(poly.vertices) >= 2]
        return []

    @staticmethod
    def _has_nonfinite_polyline(polylines):
        for polyline in polylines:
            for vertex in polyline.vertices:
                try:
                    if not all(math.isfinite(float(value)) for value in vertex):
                        return True
                except (TypeError, ValueError, OverflowError):
                    return True
            for bulge in polyline.bulges:
                try:
                    if not math.isfinite(float(bulge)):
                        return True
                except (TypeError, ValueError, OverflowError):
                    return True
        return False

    @staticmethod
    def _has_outline_bulges(data, outlines):
        for polyline in data.polylines:
            if polyline.layer.upper() not in outlines:
                continue
            if CheckOutcomeCollector._has_curved_segments(polyline, segment_only=True):
                return True
        return False

    @staticmethod
    def _blocked(data):
        if data.source != "image":
            return False
        if getattr(data, "image_kind", "drawing") == "cad_inspection":
            return True
        return not any(
            note.startswith("Image validation:") and "likely_drawing" in note
            for note in data.notes
        )

    @staticmethod
    def _source_supports(group, data):
        if group in ("geometry", "dimensions"):
            return data.source == "dxf"
        if group in ("tolerances", "notes"):
            return data.source in ("dxf", "pdf")
        return True

    @staticmethod
    def _source_reason(group, data):
        if group in ("geometry", "dimensions"):
            return "This check family applies only to DXF geometry."
        if group in ("tolerances", "notes"):
            return "This check family applies only to DXF or text-PDF input."
        return "The source format does not invoke this rule family."
