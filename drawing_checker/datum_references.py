"""Extract explicit datum labels and references without inferring their meaning."""

import re

from .models import DatumReference

_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)")
_DATUM_DECLARATION = re.compile(
    r"\bDATUM\b(?:\s+FEATURE\b)?\s*[:=]?\s*([A-Z])\b",
    re.IGNORECASE,
)
_DATUM_TOKEN = re.compile(r"(?P<label>[A-Z])(?:\((?P<modifier>[MLS])\))?", re.IGNORECASE)
_DATUM_TOKEN_SCAN = re.compile(
    r"(?<![A-Z0-9])(?P<label>[A-Z])(?:\s*\((?P<modifier>[MLS])\))?(?![A-Z0-9])",
    re.IGNORECASE,
)
_FCF_CONTEXT = re.compile(
    r"%%v|%%p|[⌖⏤⟂∥◎⌓⌒\[\]|]|"
    r"\b(?:POSITION|FLATNESS|PERPENDICULARITY|PARALLELISM|PROFILE|RUNOUT)\b",
    re.IGNORECASE,
)


def _plain_tolerance_content(text):
    """Remove common DXF inline-format codes while retaining datum tokens."""
    text = re.sub(r"%%v", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"%%p", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\\[A-Za-z][^;]*;", " ", text)
    text = text.replace("\\P", " ").replace("\\~", " ")
    text = text.replace("{", " ").replace("}", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_tolerance_frame(
    text,
    *,
    source,
    location=None,
    entity_handle=None,
    space="model",
    confidence=None,
):
    """Parse only a numeric tolerance followed by an unambiguous datum-token list."""
    raw_text = str(text or "")
    plain_text = _plain_tolerance_content(raw_text)
    value = _NUMBER.search(plain_text)
    if value is None:
        return []

    parsed = []
    prefix = plain_text[:value.start()]
    for match in _DATUM_TOKEN_SCAN.finditer(prefix):
        parsed.append(
            (match.group("label").upper(), (
                match.group("modifier").upper()
                if match.group("modifier") else None
            ))
        )

    suffix = plain_text[value.end():].strip()
    suffix = re.sub(r"^\([MLS]\)\s*", "", suffix, flags=re.IGNORECASE)
    suffix = re.sub(r"([A-Z])\s+\(([MLS])\)", r"\1(\2)", suffix, flags=re.IGNORECASE)
    tokens = [token for token in re.split(r"[\s|,]+", suffix) if token]
    suffix_matches = [_DATUM_TOKEN.fullmatch(token) for token in tokens]
    if tokens and all(suffix_matches):
        parsed.extend(
            (
                match.group("label").upper(),
                match.group("modifier").upper() if match.group("modifier") else None,
            )
            for match in suffix_matches
        )

    unique = []
    seen = set()
    for label, modifier in parsed:
        key = (label, modifier)
        if key in seen:
            continue
        seen.add(key)
        unique.append(
            DatumReference(
                label=label,
                role="feature_control_reference",
                source=source,
                raw_text=raw_text,
                modifier=modifier,
                location=location,
                entity_handle=entity_handle,
                space=space,
                confidence=confidence,
            )
        )
    return unique


def extract_datum_references(texts, source):
    """Extract explicit datum declarations and review-only raster FCF candidates."""
    references = []
    for text_info in texts:
        raw_text = str(text_info.text or "")
        for match in _DATUM_DECLARATION.finditer(raw_text):
            references.append(
                DatumReference(
                    label=match.group(1).upper(),
                    role="declaration",
                    source=source,
                    raw_text=raw_text,
                    location=text_info.pos,
                    space=text_info.space,
                    confidence=text_info.confidence,
                )
            )
        if source in ("image_ocr", "pdf_ocr") and _FCF_CONTEXT.search(raw_text):
            references.extend(
                parse_tolerance_frame(
                    raw_text,
                    source=source,
                    location=text_info.pos,
                    space=text_info.space,
                    confidence=text_info.confidence,
                )
            )
    return references
