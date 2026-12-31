"""Evidence-based engineering review recommendations."""

from ..models import Finding


def generate_recommendations(findings):
    """Create grouped review suggestions without changing original findings."""
    ai_codes = {"AI001", "AI002", "AI003"}
    related = [item for item in findings if item.code in ai_codes]

    if not related:
        return []

    counts = {
        code: sum(1 for item in related if item.code == code)
        for code in sorted(ai_codes)
    }

    evidence_parts = []
    labels = {
        "AI001": "OCR dimension candidates",
        "AI002": "symbol candidates",
        "AI003": "unclear dimension associations",
    }

    for code, count in counts.items():
        if count:
            evidence_parts.append(f"{labels[code]}: {count}")

    total = len(related)
    message = (
        f"{total} AI-generated finding(s) need engineering review. "
        "Review the original drawing before accepting any interpretation."
    )

    return [
        Finding(
            severity="SUGGESTION",
            code="AI004",
            title="Combined AI engineering review",
            message=message,
            evidence="; ".join(evidence_parts),
            issue_id="AI004-0001",
            suggested_verification=(
                "Review OCR readings, dimension associations and symbol candidates "
                "against the original drawing. Record each decision separately."
            ),
        )
    ]
