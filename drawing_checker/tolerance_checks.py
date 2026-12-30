"""Tolerance format and consistency checks.

* T001 malformed tolerance text (a dangling "+/-", a tolerance with no number)
* T002 a tolerance that is unusually large compared with the dimension
* T003 upper and lower tolerance written with a different number of decimals
* T004 an individual tolerance looser than the drawing's general tolerance
* T005 contradicting general tolerance statements

ISO 2768-1 values are read from ``iso2768_linear`` in config/standards.yaml. They apply only to
drawings explicitly identified in millimetres. Check them against your copy of the standard before
relying on T004.
"""
import re

from .dimension_checks import _tol  # noqa: F401  (shared tolerance helper)
from .models import Finding

# Permissible deviations (+/-, mm) of ISO 2768-1 for linear dimensions. Editable in standards.yaml.
DEFAULT_ISO_2768 = {
    "ranges": [[0.5, 3], [3, 6], [6, 30], [30, 120], [120, 400], [400, 1000], [1000, 2000], [2000, 4000]],
    "f": [0.05, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, None],
    "m": [0.1, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 2],
    "c": [0.2, 0.3, 0.5, 0.8, 1.2, 2, 3, 4],
    "v": [None, 0.5, 1, 1.5, 2.5, 4, 6, 8],
}

_PM = r"(?:\u00b1|\+\s*/\s*-|\+-|%%p)"
_NUM = r"\d*\.?\d+"
_SYMMETRIC = re.compile(rf"(?P<nom>{_NUM})\s*{_PM}\s*(?P<tol>{_NUM})")
_BILATERAL = re.compile(rf"(?P<nom>{_NUM})\s*\+\s*(?P<up>{_NUM})\s*[-\u2212]\s*(?P<lo>{_NUM})")
_DANGLING_PM = re.compile(rf"{_PM}\s*(?![\d.])")
_ISO_CLASS = re.compile(r"ISO\s*2768(?:\s*-\s*1)?\s*[-\s]\s*([fmcv])(?:[HKL])?\b", re.IGNORECASE)
_GENERAL_SCALAR = re.compile(
    rf"(?:GENERAL\s+TOLERANCES?|TOLERANCES?|UNLESS\s+OTHERWISE\s+SPECIFIED)[^\n]{{0,90}}?{_PM}\s*(?P<tol>{_NUM})",
    re.IGNORECASE)
_TIERS = re.compile(rf"\.(?P<x>X{{1,4}})\s*:?\s*{_PM}\s*(?P<tol>{_NUM})", re.IGNORECASE)


def _decimals(number_text):
    return len(number_text.split(".")[1]) if "." in number_text else 0


def _texts(data):
    """Distinct strings that may carry a tolerance: dimension texts and drawing notes."""
    seen, out = set(), []
    for d in data.dims:
        for text in (d.text_override, d.display_text):
            if text and text.strip() not in ("", "<>") and text not in seen:
                seen.add(text)
                out.append((text, d.pos))
    for t in data.texts:
        for line in t.text.splitlines():
            if line.strip() and line not in seen:
                seen.add(line)
                out.append((line, t.pos))
    return out


def _free_texts(data):
    """Notes and free text only. Tolerance text on a dimension entity is checked by TI001/TI002."""
    seen, out = set(), []
    for t in data.texts:
        for line in t.text.splitlines():
            if line.strip() and line not in seen:
                seen.add(line)
                out.append((line, t.pos))
    return out


def _individual(texts):
    """Yield (nominal_text, nominal, tolerance, raw, position) for each tolerance found."""
    for text, pos in texts:
        for m in _SYMMETRIC.finditer(text):
            yield m.group("nom"), float(m.group("nom")), float(m.group("tol")), m.group(0), pos, False
        for m in _BILATERAL.finditer(text):
            up, lo = float(m.group("up")), float(m.group("lo"))
            yield m.group("nom"), float(m.group("nom")), max(up, lo), m.group(0), pos, (m.group("up"), m.group("lo"))


def _iso_tolerance(cls, nominal, cfg):
    table = cfg.get("iso2768_linear") or DEFAULT_ISO_2768
    for index, (lo, hi) in enumerate(table["ranges"]):
        if (nominal > lo or (index == 0 and nominal >= lo)) and nominal <= hi:
            values = table.get(cls.lower())
            return values[index] if values and index < len(values) else None
    return None


def check_tolerance_format(data, cfg, texts):
    """T001, T002 and T003."""
    ratio = float(cfg.get("max_tolerance_ratio", 0.5))
    out = []
    for text, pos in _free_texts(data):          # dimension entities: see TI001 (intelligence package)
        if _DANGLING_PM.search(text) and re.search(r"\d", text):
            out.append(Finding(
                "WARNING", "T001", "Malformed tolerance",
                f"The text '{text.strip()}' has a tolerance sign with no tolerance value.",
                location=pos, evidence=text.strip(),
                suggested_verification="Complete the tolerance, e.g. '50 \u00b10.1'."))
    for nominal_text, nominal, tolerance, raw, pos, pair in _individual(texts):
        if nominal > 0 and tolerance >= ratio * nominal:
            out.append(Finding(
                "WARNING", "T002", "Tolerance unusually large",
                f"The tolerance in '{raw}' is {tolerance / nominal:.0%} of the dimension.",
                location=pos, evidence=raw,
                suggested_verification="Check for a typing error (for example \u00b15 instead of \u00b10.5)."))
        if pair and _decimals(pair[0]) != _decimals(pair[1]):
            out.append(Finding(
                "SUGGESTION", "T003", "Upper and lower tolerance use different decimals",
                f"'{raw}' writes the upper and lower deviation with different numbers of decimals.",
                location=pos, evidence=raw))
    return out


def check_general_vs_individual(data, cfg, texts):
    """T004 and T005."""
    blob = "\n".join(text for text, _ in texts)
    classes = {m.group(1).lower() for m in _ISO_CLASS.finditer(blob)}
    scalars = {float(m.group("tol")) for m in _GENERAL_SCALAR.finditer(blob)}
    tiers = {len(m.group("x")): float(m.group("tol")) for m in _TIERS.finditer(blob)}
    out = []
    if len(classes) > 1:
        out.append(Finding(
            "ERROR", "T005", "Conflicting general tolerance classes",
            f"The drawing states more than one ISO 2768 class: {', '.join(sorted(classes))}.",
            evidence=f"classes={sorted(classes)}",
            suggested_verification="Keep one general tolerance class.",
            standard_reference=(
                "ISO 2768-1; conflicting classes detected: "
                + ", ".join(sorted(classes))
            ),
        ))
    elif classes and scalars and not tiers:
        out.append(Finding(
            "WARNING", "T005", "Two different general tolerance statements",
            f"The drawing gives ISO 2768-{next(iter(classes))} and also a numeric general tolerance "
            f"(±{max(scalars):g}).",
            evidence=f"class={sorted(classes)}, numeric={sorted(scalars)}",
            suggested_verification="Keep one general tolerance statement or say which features each applies to.",
            standard_reference=(
                f"ISO 2768-1 class {next(iter(classes))}; "
                "numeric general tolerance also detected"
                ),
        ))
    metric = data.units == "mm"
    for nominal_text, nominal, tolerance, raw, pos, _ in _individual(texts):
        general = None
        standard_reference = None
        if tiers:
            general = tiers.get(_decimals(nominal_text))
        elif len(scalars) == 1:
            general = next(iter(scalars))
        elif len(classes) == 1 and metric:
            iso_class = next(iter(classes))
            general = _iso_tolerance(iso_class, nominal, cfg)
            if general is not None:
                standard_reference = (
                    f"ISO 2768-1, class {iso_class}, "
                    "configured linear-tolerance table; verify against controlled copy"
                )
        if general is not None and tolerance > general * (1 + 1e-9):
            out.append(Finding(
                "SUGGESTION", "T004",
                "Individual tolerance is looser than the general tolerance",
                f"'{raw}' allows ±{tolerance:g}, but the general tolerance for this size is ±{general:g}.",
                location=pos,
                evidence=f"individual={tolerance:g}, general={general:g}",
                suggested_verification="Confirm the looser tolerance is intended.",
                standard_reference=standard_reference,
            ))
    return out


def run_tolerance_checks(data, cfg, category):
    """Run all tolerance format and consistency checks."""
    texts = _texts(data)
    return check_tolerance_format(data, cfg, texts) + check_general_vs_individual(data, cfg, texts)
