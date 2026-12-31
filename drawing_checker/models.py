"""Shared data records used throughout drawing extraction and review."""
import uuid
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple

# Coordinates are floats because CAD uses drawing units while raster sources use pixels.
Point = Tuple[float, float]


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

    def key(self) -> str:
        """Build the key used to remember review decisions between runs."""
        loc = f"{self.location[0]:.1f},{self.location[1]:.1f}" if self.location else "-"
        return f"{self.code}|{loc}|{self.message[:60]}"

    def to_dict(self):
        """Return JSON-compatible finding fields for reports and SQLite storage."""
        return {"severity": self.severity, "code": self.code, "title": self.title,
                "message": self.message, "location": self.location,
                "evidence": self.evidence, "status": self.status, "note": self.note,
                "confidence": self.confidence, "issue_id": self.issue_id,
                "finding_id": self.finding_id,
                "standard_reference": self.standard_reference,
                "suggested_verification": self.suggested_verification}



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

@dataclass
class CircleInfo:
    """A CAD circle used by existing geometry checks and history comparison."""

    center: Point
    radius: float
    layer: str = ""

    @property
    def diameter(self) -> float:
        """Return the circle diameter in the source drawing's units."""
        return round(self.radius * 2, 4)

@dataclass
class PointInfo:
    """A CAD point entity extracted from a drawing."""

    location: Point
    layer: str = ""

@dataclass
class LineInfo:
    start: Point
    end: Point
    layer: str = ""


@dataclass
class ArcInfo:
    center: Point
    radius: float
    start_angle: float
    end_angle: float
    layer: str = ""

@dataclass
class SplineInfo:
    """A CAD spline with its defining geometry and parameters."""

    control_points: List[Point] = field(default_factory=list)
    fit_points: List[Point] = field(default_factory=list)
    degree: int = 3
    knots: List[float] = field(default_factory=list)
    weights: List[float] = field(default_factory=list)
    layer: str = ""

@dataclass
class PolylineInfo:
    vertices: List[Point]
    closed: bool
    bulges: List[float] = field(default_factory=list)
    layer: str = ""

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

    @property
    def all_text(self) -> str:
        """Join extracted text for rules that search drawing-wide notes."""
        return "\n".join(t.text for t in self.texts)
