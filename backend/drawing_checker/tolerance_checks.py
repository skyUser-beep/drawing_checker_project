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
_BILATERAL = re.compile(
    rf"(?P<nom>{_NUM})\s*\+\s*(?P<up>{_NUM})\s*(?:/\s*)?[-\u2212]\s*(?P<lo>{_NUM})"
)
_DANGLING_PM = re.compile(rf"{_PM}\s*(?![\d.])")
_ISO_CLASS = re.compile(r"ISO\s*2768(?:\s*-\s*1)?\s*[-\s]\s*([fmcv])(?:[HKL])?\b", re.IGNORECASE)
_GENERAL_SCALAR = re.compile(
    rf"(?:GENERAL\s+TOLERANCES?|TOLERANCES?|UNLESS\s+OTHERWISE\s+SPECIFIED)[^\n]{{0,90}}?{_PM}\s*(?P<tol>{_NUM})",
    re.IGNORECASE)
_TIERS = re.compile(rf"\.(?P<x>X{{1,4}})\s*:?\s*{_PM}\s*(?P<tol>{_NUM})", re.IGNORECASE)


def _decimals(number_text):
    return len(number_text.split(".")[1]) if "." in number_text else 0


def _texts(data, include_page=False):
    """Distinct strings that may carry a tolerance: dimension texts and drawing notes."""
    seen, out = set(), []
    for d in data.dims:
        for text in (d.text_override, d.display_text):
            key = text
            if text and text.strip() not in ("", "<>") and key not in seen:
                seen.add(key)
                out.append((text, d.pos, None) if include_page else (text, d.pos))
    for t in data.texts:
        for line in t.text.splitlines():
            key = (t.page_number, line) if t.page_number is not None else line
            if line.strip() and key not in seen:
                seen.add(key)
                out.append(
                    (line, t.pos, t.page_number)
                    if include_page else (line, t.pos)
                )
    return out


def _free_texts(data, include_page=False):
    """Notes and free text only. Tolerance text on a dimension entity is checked by TI001/TI002."""
    seen, out = set(), []
    for t in data.texts:
        for line in t.text.splitlines():
            key = (t.page_number, line) if t.page_number is not None else line
            if line.strip() and key not in seen:
                seen.add(key)
                out.append(
                    (line, t.pos, t.page_number)
                    if include_page else (line, t.pos)
                )
    return out


def _individual(texts):
    """Yield (nominal_text, nominal, tolerance, raw, position) for each tolerance found."""
    for record in texts:
        text, pos = record[:2]
        page_number = record[2] if len(record) > 2 else None
        for m in _SYMMETRIC.finditer(text):
            yield (
                m.group("nom"), float(m.group("nom")), float(m.group("tol")),
                m.group(0), pos, False, page_number,
            )
        for m in _BILATERAL.finditer(text):
            up, lo = float(m.group("up")), float(m.group("lo"))
            yield (
                m.group("nom"), float(m.group("nom")), max(up, lo),
                m.group(0), pos, (m.group("up"), m.group("lo")), page_number,
            )


def _iso_tolerance(cls, nominal, cfg):
    table = cfg.get("iso2768_linear") or DEFAULT_ISO_2768
    return _table_tolerance(table, cls, nominal)


def _table_tolerance(table, tolerance_class, nominal):
    """Look up one configured class value, returning None when out of range."""
    if not isinstance(table, dict) or not isinstance(table.get("ranges"), list):
        raise ValueError("A configured tolerance table must contain a 'ranges' list.")
    for index, (lo, hi) in enumerate(table["ranges"]):
        if (nominal > lo or (index == 0 and nominal >= lo)) and nominal <= hi:
            values = table.get(tolerance_class.lower())
            return values[index] if values and index < len(values) else None
    return None


def _configured_standard_specs(cfg):
    specs = cfg.get("general_tolerance_standards")
    if specs is None:
        # Backward compatibility for existing standards.yaml files.
        return [{
            "name": "ISO 2768-1",
            "units": "mm",
            "pattern": _ISO_CLASS.pattern,
            "class_group": 1,
            "table_key": "iso2768_linear",
        }]
    if not isinstance(specs, list):
        raise ValueError("'general_tolerance_standards' must be a list.")

    required = ("name", "units", "pattern")
    for spec in specs:
        if not isinstance(spec, dict) or any(
            not isinstance(spec.get(key), str) or not spec[key].strip()
            for key in required
        ):
            raise ValueError(
                "Each general_tolerance_standards entry needs non-empty name, "
                "units, and pattern strings."
            )
        if spec.get("class_group", 1) is not None and not isinstance(
            spec.get("class_group", 1), int
        ):
            raise ValueError("A tolerance standard class_group must be an integer or null.")
    return specs


def _configured_standard_matches(blob, cfg):
    matches = []
    for spec in _configured_standard_specs(cfg):
        pattern = re.compile(spec["pattern"], re.IGNORECASE)
        class_group = spec.get("class_group", 1)
        for match in pattern.finditer(blob):
            tolerance_class = "default"
            if class_group is not None:
                try:
                    tolerance_class = match.group(class_group).lower()
                except IndexError as exc:
                    raise ValueError(
                        f"Configured tolerance standard '{spec['name']}' has an invalid "
                        "class_group for its pattern."
                    ) from exc
            matches.append({
                "name": spec["name"],
                "units": spec["units"].lower(),
                "class": tolerance_class,
                "table_key": spec.get("table_key"),
                "reference": spec.get("reference", spec["name"]),
            })
    return matches


def _general_context(texts, cfg):
    blob = "\n".join(record[0] for record in texts)
    standard_matches = _configured_standard_matches(blob, cfg)
    standards_by_key = {
        (
            item["name"],
            item["units"],
            item["class"],
            item["table_key"],
        ): item
        for item in standard_matches
    }
    standards = list(standards_by_key.values())
    standard_keys = {
        (item["name"], item["units"], item["class"], item["table_key"])
        for item in standards
    }
    scalars = {
        float(match.group("tol"))
        for match in _GENERAL_SCALAR.finditer(blob)
    }
    tier_values = {}
    for match in _TIERS.finditer(blob):
        precision = len(match.group("x"))
        tier_values.setdefault(precision, set()).add(float(match.group("tol")))

    conflicts = []
    if len(standard_keys) > 1:
        conflicts.append("multiple configured standard classes")
    if len(scalars) > 1:
        conflicts.append("multiple numeric general tolerances")
    if any(len(values) > 1 for values in tier_values.values()):
        conflicts.append("conflicting decimal-place tolerance tiers")
    if standards and scalars:
        conflicts.append("a configured standard and numeric general tolerance")

    return {
        "standards": standards,
        "standard_keys": standard_keys,
        "scalars": scalars,
        "tier_values": tier_values,
        "conflicts": conflicts,
    }


def _configured_standard_tolerance(standard, nominal, cfg):
    table_key = standard["table_key"]
    if not table_key:
        return None
    table = cfg.get(table_key)
    if table is None and table_key == "iso2768_linear":
        table = DEFAULT_ISO_2768
    if table is None:
        raise ValueError(
            f"Tolerance standard '{standard['name']}' references missing table '{table_key}'."
        )
    return _table_tolerance(table, standard["class"], nominal)


def _general_for_dimension(nominal_text, nominal, units, context, cfg):
    precision = _decimals(nominal_text)
    if precision in context["tier_values"]:
        values = context["tier_values"][precision]
        return (next(iter(values)) if len(values) == 1 else None), None
    if context["conflicts"]:
        return None, None
    if len(context["scalars"]) == 1:
        return next(iter(context["scalars"])), None
    standards = context["standards"]
    if len(standards) == 1 and units.lower() == standards[0]["units"]:
        standard = standards[0]
        value = _configured_standard_tolerance(standard, nominal, cfg)
        reference = (
            f"{standard['reference']}, class {standard['class']}, "
            "configured tolerance table; verify against the controlled copy"
            if value is not None else None
        )
        return value, reference
    return None, None


def check_tolerance_format(data, cfg, texts):
    """T001, T002 and T003."""
    ratio = float(cfg.get("max_tolerance_ratio", 0.5))
    out = []
    for text, pos, page_number in _free_texts(
        data, include_page=True
    ):  # dimension entities: see TI001
        if _DANGLING_PM.search(text) and re.search(r"\d", text):
            out.append(Finding(
                "WARNING", "T001", "Malformed tolerance",
                f"The text '{text.strip()}' has a tolerance sign with no tolerance value.",
                location=pos, evidence=text.strip(),
                page_number=page_number,
                suggested_verification="Complete the tolerance, e.g. '50 \u00b10.1'."))
    for nominal_text, nominal, tolerance, raw, pos, pair, page_number in _individual(texts):
        if nominal > 0 and tolerance >= ratio * nominal:
            out.append(Finding(
                "WARNING", "T002", "Tolerance unusually large",
                f"The tolerance in '{raw}' is {tolerance / nominal:.0%} of the dimension.",
                location=pos, evidence=raw,
                page_number=page_number,
                suggested_verification="Check for a typing error (for example \u00b15 instead of \u00b10.5)."))
        if pair and _decimals(pair[0]) != _decimals(pair[1]):
            out.append(Finding(
                "SUGGESTION", "T003", "Upper and lower tolerance use different decimals",
                f"'{raw}' writes the upper and lower deviation with different numbers of decimals.",
                location=pos, evidence=raw, page_number=page_number))
    return out


def check_general_vs_individual(data, cfg, texts):
    """T004 and T005."""
    context = _general_context(texts, cfg)
    standards = context["standards"]
    scalars = context["scalars"]
    tier_values = context["tier_values"]
    out = []
    if context["conflicts"]:
        severity = "ERROR" if len(context["standard_keys"]) > 1 else "WARNING"
        details = "; ".join(context["conflicts"])
        standard_names = sorted(
            f"{name} class {tolerance_class}"
            for name, _, tolerance_class, _ in context["standard_keys"]
        )
        out.append(Finding(
            severity,
            "T005",
            "Conflicting general tolerance statements",
            f"The drawing has competing general tolerance definitions: {details}.",
            evidence=(
                f"standards={standard_names}; scalars={sorted(scalars)}; "
                f"tiers={ {key: sorted(value) for key, value in tier_values.items()} }"
            ),
            suggested_verification="Keep one general tolerance class.",
            standard_reference=(
                "; ".join(standard_names)
                if standard_names else None
            ),
        ))

    for nominal_text, nominal, tolerance, raw, pos, _, page_number in _individual(texts):
        general, standard_reference = _general_for_dimension(
            nominal_text, nominal, data.units, context, cfg
        )
        if general is not None and tolerance > general * (1 + 1e-9):
            out.append(Finding(
                "SUGGESTION", "T004",
                "Individual tolerance is looser than the general tolerance",
                f"'{raw}' allows ±{tolerance:g}, but the general tolerance for this size is ±{general:g}.",
                location=pos,
                evidence=f"individual={tolerance:g}, general={general:g}",
                page_number=page_number,
                suggested_verification="Confirm the looser tolerance is intended.",
                standard_reference=standard_reference,
            ))
    return out


def run_tolerance_checks(data, cfg, category):
    """Run all tolerance format and consistency checks."""
    texts = _texts(data, include_page=True)
    return check_tolerance_format(data, cfg, texts) + check_general_vs_individual(data, cfg, texts)
