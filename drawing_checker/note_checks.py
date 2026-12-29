"""Manufacturing note checks, driven entirely by ``manufacturing_notes`` in config/standards.yaml.

``by_category`` lists notes a category normally carries (M001). ``conditional`` rules fire only when the
drawing mentions a process ("when") and then require a matching note ("require"), for example bending
without a bend radius (M002), welding without a welding specification (M003) or a thread without a
class (M004). The shipped defaults are examples; replace them with your company's requirements.
"""
import re

from .models import Finding


def _all_text(data):
    parts = [t.text for t in data.texts]
    parts += [x for d in data.dims for x in (d.text_override, d.display_text) if x]
    return "\n".join(parts)


def run_note_checks(data, cfg, category):
    """Return findings for manufacturing notes that the drawing should carry but does not."""
    rules = cfg.get("manufacturing_notes") or {}
    text = _all_text(data)
    out = []
    for rule in (rules.get("by_category") or {}).get(category, []) + (rules.get("by_category") or {}).get("all", []):
        if not re.search(rule["regex"], text, re.IGNORECASE):
            out.append(Finding(
                rule.get("severity", "SUGGESTION"), rule.get("code", "M001"),
                f"{rule['name']} note missing",
                rule.get("message") or f"The '{category}' category normally carries a note for: {rule['name']}.",
                suggested_verification="Add the note, or mark this finding not applicable."))
    for rule in rules.get("conditional") or []:
        if (
            rule.get("code") == "M004"
            and not (cfg.get("phase1_checks") or {}).get("thread_class", True)
        ):
            continue
        if re.search(rule["when"], text, re.IGNORECASE) and not re.search(rule["require"], text, re.IGNORECASE):
            out.append(Finding(
                rule.get("severity", "SUGGESTION"), rule.get("code", "M002"), rule["title"], rule["message"],
                suggested_verification="Add the missing information, or mark this finding not applicable."))
    return out
