"""Trust Decision Engine -- CLAUDE.md Sec 9, PRD Sec 4.2.

Combines extraction confidence (is the value printed in the PDF? not a
probability) with Phase 5's validation results into exactly three outcomes per
field: Auto-approved, Human review required, Blocked. Pure function -- no
DB, no AI, no external calls.

A failing rule taints every field in its fields_touched, and each field
takes the worst outcome across all rules touching it -- CLAUDE.md's approved
cross-field attribution decision. Only `failed` results matter here: skipped
rules taint nothing (there was nothing to evaluate), passed rules taint
nothing (by definition).
"""
from dataclasses import dataclass

from app import config
from app.validation import RuleResult

AUTO_APPROVED = "auto_approved"
REVIEW = "review"
BLOCKED = "blocked"

# PRD Sec 4.3's own canonical examples, reused verbatim rather than
# reinvented.
LOW_CONFIDENCE_REASON = "Low extraction confidence: the value is not printed word for word in the document."
MISSING_FIELD_REASON = "Field could not be found in the document."


@dataclass
class FieldDecision:
    decision: str  # "auto_approved" | "review" | "blocked"
    reason: str | None


def decide(fields: dict, validation_results: list[RuleResult]) -> dict[str, FieldDecision]:
    """Returns one FieldDecision per field name present in `fields`
    (name -> {"present": bool, "confidence": float | None, ...} -- the same
    shape extraction.flatten() and validation.run() use)."""
    hard_failures_by_field: dict[str, list[RuleResult]] = {}
    soft_failures_by_field: dict[str, list[RuleResult]] = {}

    for result in validation_results:
        if result.result != "failed":
            continue  # only failed results affect decisions
        bucket = hard_failures_by_field if result.severity == "hard" else soft_failures_by_field
        for field_name in result.fields_touched:
            bucket.setdefault(field_name, []).append(result)

    decisions: dict[str, FieldDecision] = {}
    for field_name, field_data in fields.items():
        hard_failures = hard_failures_by_field.get(field_name, [])
        soft_failures = soft_failures_by_field.get(field_name, [])
        confidence = field_data.get("confidence")
        present = field_data.get("present", False)

        hard_fail = bool(hard_failures)
        soft_fail = bool(soft_failures)
        low_conf = confidence is not None and confidence < config.CONFIDENCE_THRESHOLD
        missing = not present

        if hard_fail:
            outcome = BLOCKED
        elif soft_fail or low_conf or missing:
            outcome = REVIEW
        else:
            outcome = AUTO_APPROVED

        reason = None
        if outcome != AUTO_APPROVED:
            reasons = _ordered_reasons(hard_failures, soft_failures, low_conf, missing)
            reason = " | ".join(reasons) if reasons else None

        decisions[field_name] = FieldDecision(decision=outcome, reason=reason)

    return decisions


def _ordered_reasons(
    hard_failures: list[RuleResult], soft_failures: list[RuleResult], low_conf: bool, missing: bool
) -> list[str]:
    """Priority order: hard failure reasons, then soft, then low-confidence,
    then missing-field -- all applicable reasons are kept (deduplicated),
    none discarded just because a higher-priority one already determined
    the outcome."""
    reasons: list[str] = []
    for result in hard_failures:
        if result.reason and result.reason not in reasons:
            reasons.append(result.reason)
    for result in soft_failures:
        if result.reason and result.reason not in reasons:
            reasons.append(result.reason)
    if low_conf and LOW_CONFIDENCE_REASON not in reasons:
        reasons.append(LOW_CONFIDENCE_REASON)
    if missing and MISSING_FIELD_REASON not in reasons:
        reasons.append(MISSING_FIELD_REASON)
    return reasons
