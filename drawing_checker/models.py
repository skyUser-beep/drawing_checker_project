"""Shared data records used throughout drawing extraction and review."""
import uuid
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple

# Coordinates are floats because CAD uses drawing units while raster sources use pixels.
Point = Tuple[float, float]


_CODE_VERIFICATION = {
    "R001": "Verify this field against the controlled drawing record; do not infer missing title-block values.",
    "R002": "Confirm units from the source file and controlled drawing notes before interpreting measurements.",
    "R003": "Check the project requirement or authorized reference for the required tolerance note; do not assume a standard value.",
    "R004": "Confirm surface-finish requirements from the approved design or process documentation before adding a callout.",
    "R005": "Confirm heat-treatment requirements from the approved design or process documentation before adding a note.",
    "R006": "Review the source drawing for required dimensions and add none without authoritative design information.",
    "R007": "Verify thread depth or through-condition from the controlled design and inspect the original callout.",
    "R008": "Check whether GD&T is required by the approved design; do not invent a control frame or tolerance.",
    "R009": "Verify counterbore depth from the controlled design and inspect all relevant drawing views.",
    "R010": "Verify countersink angle from the controlled design and inspect the original callout.",
    "R011": "Inspect the source sheet and title-block area; confirm whether a title block is required for this document.",
    "R012": "Verify counterbore diameter from the controlled design and inspect the original callout.",
    "R013": "Verify countersink diameter from the controlled design and inspect the original callout.",
    "R014": "Check the source thread callout against the controlled design; do not infer thread size or class.",
    "D001": "Compare the reported overall extents with the source views and authoritative design; add dimensions only when verified.",
    "D002": "Inspect the cited arc and its radius callout in the source drawing; confirm whether a radius dimension is required.",
    "D003": "Inspect the cited angled edge, related views, and dimension endpoints before deciding whether a dimension is missing.",
    "D004": "Recalculate the displayed chain from its source dimensions and tolerances; resolve any correction from controlled design intent.",
    "D005": "Compare the exact quantity callout with circles in all relevant views; extracted model-space circles may not represent every hole.",
    "D006": "Trace the cited hole centre to its datum or coordinate dimensions; coordinate proximity alone does not establish design intent.",
    "G001": "Inspect the cited circular feature and its dimension/callout; add a size only from authoritative design information.",
    "G002": "Compare the dimension override with its definition geometry and intended value; edit only after engineering confirmation.",
    "G003": "Compare the repeated dimensions and their feature points; remove or revise one only if the duplicate is unintended.",
    "G004": "Measure edge clearance in the source drawing and compare it with an applicable project requirement; the heuristic is not a design limit.",
    "G005": "Compare both cited holes and the drawing intent; symmetry is not assumed to be required.",
    "G006": "Inspect the reported outline endpoints and connected entities; close the profile only if the open geometry is unintended.",
    "G007": "Compare both line entities, layers, and downstream use; remove duplicate geometry only if confirmed unintended.",
    "G008": "Inspect both reported segments and their overlap in CAD; preserve intentional shared or construction geometry.",
    "G009": "Check the reported line length and layer; delete or repair it only after confirming it is not intentional geometry.",
    "G010": "Inspect the isolated outline line and adjacent views; connect or remove it only if the source design confirms an error.",
    "G011": "Compare the duplicate polylines, including bulges and layers; retain intentional overlays or construction geometry.",
    "G012": "Compare the reported arcs and their parameters; remove one only if the duplicate is unintended.",
    "G013": "Compare the reported circles, layers, and intended views; remove a duplicate only after confirming it is not intentional.",
    "G014": "Inspect both intersecting circles in context; intersection alone does not establish a design defect.",
    "G015": "Compare the coincident POINT entities and their layer purpose; remove one only if duplication is unintended.",
    "G016": "Compare the repeated text, insertion points, and layers; preserve intentional annotations in separate views.",
    "G017": "Inspect the overlapping text regions at source scale; rearrange text only if the overlap harms readability.",
    "G018": "Check the text location against the actual sheet boundary and title-block layout; do not move text based only on extracted extents.",
    "G019": "Compare both measurements and the shared feature definition; resolve the conflict only from controlled design intent.",
    "G020": "Inspect the reported annotation boxes and printed drawing; reposition dimensions only if the overlap is unintended.",
    "G021": "Check the annotation against sheet/page extents and view layout; confirm extraction coordinates before editing.",
    "G022": "Inspect the original dimension annotation at sufficient scale and compare it with the source CAD entity.",
    "G023": "Check the dimension entity, definition points, and supported type; do not substitute a guessed measurement.",
    "G024": "Recompute the dimension from its definition geometry and compare with displayed text; correct only after confirming design intent.",
    "G025": "Review extraction notes and the source entities that were skipped; rerun using a supported/repairable source before relying on completeness.",
    "G026": "Inspect the reported polyline intersection and intended profile; repair it only if confirmed unintended.",
    "G027": "Check the reported segment length and units; remove or adjust it only if the controlled geometry confirms an error.",
    "G028": "Inspect adjacent vertices and bulges; remove a repeated vertex only if doing so preserves the intended curve.",
    "G029": "Check the source entity type and intended closed profile; do not add vertices without design information.",
    "G030": "Inspect the repeated non-adjacent vertices and path order; preserve intentional returns or self-touching geometry.",
    "G031": "Verify the closed polyline coordinates and area calculation; correct it only if the intended profile is known.",
    "G032": "Inspect the non-finite coordinate or bulge in the source entity; repair from a valid controlled source rather than guessing values.",
    "G033": "Compare the reported vertices at source precision; merge them only if they are confirmed redundant.",
    "G034": "Inspect the adjacent segments and intended corner; preserve intentional tangencies and nearly straight geometry.",
    "G035": "Compare segment lengths against the source profile and design intent; unequal segments are not inherently defects.",
    "G036": "Verify the polyline area and bounding dimensions in CAD; the ratio is a heuristic and not an acceptance criterion.",
    "G037": "Inspect the open path and drawing context; path length alone does not establish that geometry is incorrect.",
    "G038": "Check both endpoints and their intended connection; join them only if the design requires a closed/continuous path.",
    "G039": "Review the high-vertex polyline and source application; simplify only if an equivalent controlled geometry is available.",
    "G040": "Inspect the long segment and its neighbouring geometry; split or revise it only when the intended profile requires it.",
    "G041": "Check the closed profile and calculated compactness in context; the ratio is a review heuristic, not a design limit.",
    "G042": "Inspect the narrow clearance and relevant manufacturing/design requirement; do not treat the heuristic threshold as a standard.",
    "H001": "Confirm part identity, units, and view correspondence before comparing the hole size with approved history.",
    "H002": "Verify material against the controlled title block or material record; historical similarity does not establish the correct material.",
    "H003": "Compare part identity and all relevant views before interpreting a historical circular-feature count difference.",
    "H004": "Verify the cited metadata field against controlled records; a similar drawing is not authority for this value.",
    "H005": "Compare the dimension, feature association, units, and revisions in both source drawings before deciding whether they differ.",
    "DI001": "Inspect the dimension entity and text rendering; do not replace an unavailable measurement with a value inferred from the image.",
    "DI002": "Check the dimension type, units, and source text; a non-positive measurement requires review, not automatic correction.",
    "DI003": "Compare the definition points and entity geometry in CAD; resolve disagreement only from the controlled source.",
    "T001": "Inspect the original tolerance notation and parsing evidence; correct notation only from the controlled drawing source.",
    "T002": "Compare the reported tolerance with the configured project limits and applicable controlled requirement; do not assume a standard value.",
    "T003": "Check the printed upper/lower deviations and intended precision; retain the notation specified by the design authority.",
    "T004": "Verify both the general and individual tolerance sources and precedence before changing either value.",
    "T005": "Compare each general-tolerance statement with the title-block/project requirements and resolve precedence from an authoritative source.",
    "TI001": "Zoom the original annotation and transcribe it independently; keep the parsed tolerance as an unverified candidate.",
    "TI002": "Inspect the signs and values in the original tolerance notation; do not infer a missing sign.",
    "AI001": "Verify the OCR reading against the original pixels and drawing context; do not accept the candidate as a dimension automatically.",
    "AI002": "Compare the detected symbol region with the source drawing and identify its meaning manually; model output is a candidate only.",
    "AI003": "Trace dimension lines, extension lines, arrows, and feature geometry; pixel proximity alone is not proof of association.",
    "CAD001": "Route the image to the dedicated CAD-inspection workflow; no conventional 2D drawing checks were performed.",
    "IMG001": "Review image classification and source content; do not rely on drawing checks unless the input is confirmed as a 2D drawing.",
    "IMG002": "Review the drawing confirmation record and every unscreened OCR/geometry candidate against the original image.",
    "REV001": "Compare revision identifiers in both title blocks and controlled records; update neither without reviewer confirmation.",
    "REV002": "Inspect the reported dimension change and its definition points in both revisions; confirm the intended change from controlled design data.",
    "REV003": "Compare the hole location, size, and identity in both source files; verify the reported change against the controlled source geometry.",
    "REV004": "Compare the removed note with both revision histories and applicable requirements before restoring or deleting it.",
    "REV005": "Recheck overall dimensions and units in both revisions; confirm any change against the approved design.",
    "REV006": "Confirm drawing identity, units, and comparison scope; no detected difference is not an approval or equivalence claim.",
    "REV007": "Compare the reported line in both revisions and confirm the movement is intended before editing.",
    "REV008": "Check both revisions and all relevant views before treating the polyline removal as intentional.",
    "REV009": "Check both revisions and all relevant views before treating the arc removal as intentional.",
    "REV010": "Check both revisions and all relevant views before treating the spline removal as intentional.",
    "REV011": "Verify drawing number, part identity, units, and revision records; stop comparison interpretation until identity is resolved.",
    "X001": "Review the stated input limitation and source file; resolve it or use a supported source before relying on analysis.",
    "M001": "Check the configured category note against the approved process requirements; add only verified wording, or record that the recommendation does not apply.",
    "M002": "Confirm the bend process and inspect the controlled design for its specified radius; do not infer or invent a bend radius.",
    "M003": "Identify the applicable welding process and verify the required specification or procedure from controlled engineering documentation; do not assume a standard.",
    "M004": "Verify the intended thread system, size, and class from the controlled design; do not infer a thread class from a similar drawing.",
}

_HOLE_GUIDANCE = (
    "Compare the repeated feature count and spacing with all views; confirm the intended pattern before changing geometry.",
    "Measure angular and linear spacing from the referenced datum; equal spacing is not assumed to be required.",
    "Check the candidate pattern across views and confirm the centres belong to the same intended feature group.",
    "Compare the candidate entities, handles, and layers; retain intentional coincident geometry.",
    "Check whether the concentric circles are separate design features, linework from different views, or duplicates.",
    "Recheck the measured centre-to-centre distances and intended pattern; variation alone does not establish an error.",
    "Compare each diameter and its feature association; aligned circles need not share one size.",
    "Inspect the reported boundaries in CAD and confirm the overlap is intentional or unintended from the design.",
    "Compare the candidate centres and radii at source precision before treating the entities as duplicates.",
    "Verify the true part outline, units, and view association; extracted bounds may not represent the intended part boundary.",
    "Check the feature-to-edge clearance against an applicable controlled requirement; proximity alone is not a defect.",
    "Verify the measured diameter and units against the source entity and design; no size limit is inferred.",
    "Verify the measured diameter and units against the source entity and design; no size limit is inferred.",
    "Measure the spacing and review adjacent features against the controlled design; the heuristic is not a minimum clearance.",
    "Inspect the nearby centres and source layers; close centres may represent intentional concentric or separate geometry.",
    "Identify the candidate cluster across views and verify that the circles represent related features.",
    "Confirm drawing origin, coordinate system, and view placement before interpreting proximity to the origin.",
    "Measure centre alignment in the source drawing and confirm whether alignment is a design requirement.",
    "Recheck centre spacing, units, and view grouping; wide separation is not inherently incorrect.",
    "Compare radius with the configured project threshold and any controlled requirement; do not treat the heuristic as a standard.",
    "Compare radius with the configured project threshold and any controlled requirement; do not treat the heuristic as a standard.",
    "Confirm the feature identities and view relationships before interpreting their separation.",
    "Compare entities across layers and views; preserve intentional duplicate representations.",
    "Inspect the source circle radius and DXF data; repair invalid geometry only from controlled design information.",
    "Compare both measured diameters and their intended feature identities; variation may be intentional.",
    "Verify the part outline and coordinate system before concluding that a circle extends beyond the part.",
    "Inspect layer and view semantics before interpreting concentric circles as related features.",
    "Recheck relative spacing against feature sizes and the intended design; this ratio is a heuristic only.",
    "Inspect the invalid centre coordinates in the source entity; do not substitute guessed coordinates.",
    "Measure the angular intervals around the candidate pattern and verify the intended layout in the source drawing.",
)
for _code, _guidance in enumerate(_HOLE_GUIDANCE, 1):
    _CODE_VERIFICATION[f"HI{_code:03d}"] = (
        f"{_guidance} This heuristic does not establish a defect or acceptance limit."
    )


def _default_suggested_verification(code: str, title: str) -> Optional[str]:
    """Provide safe, family-specific review guidance when a finding lacks it."""
    subject = title.strip().rstrip(".")
    normalized_code = code.upper()
    code_guidance = _CODE_VERIFICATION.get(normalized_code)
    if code_guidance:
        return f"{subject}: {code_guidance}" if subject else code_guidance
    if normalized_code.startswith("DI"):
        guidance = (
            "Inspect the source CAD dimension and its definition points. "
            "Correct the entity only after confirming the intended geometry."
        )
    elif normalized_code.startswith("REV"):
        guidance = (
            "Verify revision identity and compare the reported change against "
            "both source files. Update the controlled revision record only "
            "after reviewer confirmation."
        )
    elif normalized_code.startswith("R"):
        guidance = (
            "Check the drawing note or title-block requirement against the "
            "project specification. Add only verified information to the "
            "controlled source drawing."
        )
    elif normalized_code.startswith("D"):
        guidance = (
            "Check the reported feature and dimension against the source CAD "
            "and approved design intent. Add or correct dimensions only from "
            "authoritative design information."
        )
    elif normalized_code.startswith("G"):
        guidance = (
            "Inspect the cited geometry and location in the source CAD. If "
            "the condition is unintended, repair the entity in the controlled "
            "drawing; preserve intentional construction geometry."
        )
    elif normalized_code.startswith("T"):
        guidance = (
            "Recheck the printed tolerance notation and applicable drawing "
            "notes against the configured standard. Change tolerance values "
            "only from an authoritative source."
        )
    elif normalized_code.startswith("H"):
        guidance = (
            "Confirm drawing identity, units, and material context before "
            "comparing approved history. Record the reviewer decision and "
            "update source data only from controlled documentation."
        )
    elif normalized_code.startswith("M"):
        guidance = (
            "Review the configured manufacturing-note requirement and its "
            "applicability to this drawing. Add only information verified "
            "from controlled process or design documentation."
        )
    elif normalized_code.startswith(("AI", "IMG", "CAD")):
        guidance = (
            "Review the original drawing and supporting evidence manually. "
            "Record the engineer's decision; do not treat this candidate as "
            "a confirmed defect or approval."
        )
    elif normalized_code.startswith("X"):
        guidance = (
            "Review the stated input limitation and source file. Resolve the "
            "input issue or use a supported source before relying on analysis."
        )
    else:
        return None

    return f"{subject}: {guidance}" if subject else guidance


@dataclass
class Finding:
    """A validation or AI-review item displayed to an engineer."""

    severity: str            # ERROR | WARNING | SUGGESTION
    code: str                # e.g. R001, G002, H001
    title: str
    message: str
    location: Optional[Point] = None
    evidence: Optional[str] = None
    status: str = "open"     # open | accepted | rejected | not_applicable | corrected
    note: str = ""
    confidence: Optional[float] = None
    issue_id: Optional[str] = None
    finding_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    suggested_verification: Optional[str] = None
    standard_reference: Optional[str] = None
    highlight_geometry: Optional[List[List[Point]]] = None
    page_number: Optional[int] = None

    def __post_init__(self):
        if not self.suggested_verification:
            self.suggested_verification = _default_suggested_verification(
                self.code, self.title
            )

    def key(self) -> str:
        """Build the key used to remember review decisions between runs."""
        loc = f"{self.location[0]:.1f},{self.location[1]:.1f}" if self.location else "-"
        page = f"page={self.page_number}|" if self.page_number is not None else ""
        return f"{self.code}|{page}{loc}|{self.message[:60]}"

    def to_dict(self):
        """Return JSON-compatible finding fields for reports and SQLite storage."""
        return {"severity": self.severity, "code": self.code, "title": self.title,
                "message": self.message, "location": self.location,
                "evidence": self.evidence, "status": self.status, "note": self.note,
                "confidence": self.confidence, "issue_id": self.issue_id,
                "finding_id": self.finding_id,
                "standard_reference": self.standard_reference,
                "suggested_verification": self.suggested_verification,
                "highlight_geometry": self.highlight_geometry,
                "page_number": self.page_number}



@dataclass
class DimInfo:
    """A dimension entity extracted from CAD, with its geometry measurement."""

    dtype: str
    measurement: Optional[float]
    text_override: Optional[str]
    pos: Optional[Point]
    key_points: Tuple = ()
    has_tolerance: bool = False
    display_text: Optional[str] = None
    text_bbox: Optional[Tuple[float, float, float, float]] = None
    space: str = "model"
    angle: Optional[float] = None
    entity_handle: Optional[str] = None

@dataclass
class CircleInfo:
    """A CAD circle used by existing geometry checks and history comparison."""

    center: Point
    radius: float
    layer: str = ""
    entity_handle: Optional[str] = None

    @property
    def diameter(self) -> float:
        """Return the circle diameter in the source drawing's units."""
        return round(self.radius * 2, 4)

@dataclass
class PointInfo:
    """A CAD point entity extracted from a drawing."""

    location: Point
    layer: str = ""
    entity_handle: Optional[str] = None

@dataclass
class LineInfo:
    start: Point
    end: Point
    layer: str = ""
    entity_handle: Optional[str] = None


@dataclass
class ArcInfo:
    center: Point
    radius: float
    start_angle: float
    end_angle: float
    layer: str = ""
    entity_handle: Optional[str] = None

@dataclass
class SplineInfo:
    """A CAD spline with its defining geometry and parameters."""

    control_points: List[Point] = field(default_factory=list)
    fit_points: List[Point] = field(default_factory=list)
    degree: int = 3
    knots: List[float] = field(default_factory=list)
    weights: List[float] = field(default_factory=list)
    layer: str = ""
    entity_handle: Optional[str] = None

@dataclass
class PolylineInfo:
    vertices: List[Point]
    closed: bool
    bulges: List[float] = field(default_factory=list)
    layer: str = ""
    entity_handle: Optional[str] = None

@dataclass
class TextInfo:
    """Extracted text with its origin and optional OCR confidence/bounding box."""

    text: str
    pos: Point
    tag: Optional[str] = None
    confidence: Optional[float] = None
    bbox: Optional[Tuple[float, float, float, float]] = None
    layer: str = ""
    space: str = "model"
    raw_text: Optional[str] = None
    entity_handle: Optional[str] = None
    page_number: Optional[int] = None


@dataclass(frozen=True)
class DatumReference:
    """Explicit datum declaration/reference extracted from drawing text."""

    label: str
    role: str
    source: str
    raw_text: str
    modifier: Optional[str] = None
    location: Optional[Point] = None
    entity_handle: Optional[str] = None
    space: str = "model"
    confidence: Optional[float] = None
    needs_review: bool = True
    leader_handle: Optional[str] = None
    target_entity_handle: Optional[str] = None
    target_entity_type: Optional[str] = None
    relationship_status: str = "unlinked"
    target_candidates: Tuple[str, ...] = ()
    relationship_evidence: Optional[str] = None
    relationship_location: Optional[Point] = None

    def to_dict(self):
        return {
            "label": self.label,
            "role": self.role,
            "source": self.source,
            "raw_text": self.raw_text,
            "modifier": self.modifier,
            "location": self.location,
            "entity_handle": self.entity_handle,
            "space": self.space,
            "confidence": self.confidence,
            "needs_review": self.needs_review,
            "leader_handle": self.leader_handle,
            "target_entity_handle": self.target_entity_handle,
            "target_entity_type": self.target_entity_type,
            "relationship_status": self.relationship_status,
            "target_candidates": self.target_candidates,
            "relationship_evidence": self.relationship_evidence,
            "relationship_location": self.relationship_location,
        }


@dataclass(frozen=True)
class DimensionPrediction:
    """A parsed dimension-like text candidate, not an asserted design value."""

    value: float
    unit: Optional[str]
    dtype: str
    raw_text: str
    confidence: Optional[float]
    location: Point
    bbox: Optional[Tuple[float, float, float, float]]
    tolerance: Optional[float] = None
    value_text: Optional[str] = None
    tolerance_upper: Optional[float] = None
    tolerance_lower: Optional[float] = None
    needs_review: bool = False
    quantity: Optional[int] = None
    page_number: Optional[int] = None

    def to_dict(self):
        """Return the candidate fields in an export-friendly shape."""
        return {
            "value": self.value,
            "unit": self.unit,
            "type": self.dtype,
            "raw_text": self.raw_text,
            "confidence": self.confidence,
            "location": self.location,
            "bbox": self.bbox,
            "tolerance": self.tolerance,
            "value_text": self.value_text,
            "tolerance_upper": self.tolerance_upper,
            "tolerance_lower": self.tolerance_lower,
            "needs_review": self.needs_review,
            "quantity": self.quantity,
            "page_number": self.page_number,
        }


@dataclass
class DrawingData:
    """Normalized drawing content shared across all supported input formats."""

    path: str
    source: str = "dxf"                 # dxf | pdf | image
    dxf_path: Optional[str] = None      # DXF read directly or produced by DWG conversion
    units: str = "unitless"
    layers: List[str] = field(default_factory=list)
    dims: List[DimInfo] = field(default_factory=list)
    circles: List[CircleInfo] = field(default_factory=list)
    points: List[PointInfo] = field(default_factory=list)
    lines: List[LineInfo] = field(default_factory=list)
    arcs: List[ArcInfo] = field(default_factory=list)
    splines: List[SplineInfo] = field(default_factory=list)
    polylines: List[PolylineInfo] = field(default_factory=list)
    texts: List[TextInfo] = field(default_factory=list)
    fcf_count: int = 0                  # GD&T feature control frames (TOLERANCE entities)
    title_block: Dict[str, str] = field(default_factory=dict)
    bbox: Optional[Tuple[float, float, float, float]] = None
    notes: List[str] = field(default_factory=list)   # extraction and input notes
    preview_png_b64: Optional[str] = None            # PDF or raster preview
    image_size: Optional[Tuple[int, int]] = None
    preview_size: Optional[Tuple[int, int]] = None
    dimension_predictions: List[DimensionPrediction] = field(default_factory=list)
    dimension_associations: List[Dict[str, object]] = field(default_factory=list)
    image_geometry: Dict[str, object] = field(default_factory=dict)
    symbol_predictions: List[Dict[str, object]] = field(default_factory=list)
    image_kind: str = "drawing"         # drawing | cad_inspection
    history_matches: Optional[List[Dict[str, object]]] = None
    datum_references: List[DatumReference] = field(default_factory=list)
    page_count: int = 0
    page_sizes: List[Tuple[float, float]] = field(default_factory=list)

    @property
    def all_text(self) -> str:
        """Join extracted text for rules that search drawing-wide notes."""
        return "\n".join(t.text for t in self.texts)
