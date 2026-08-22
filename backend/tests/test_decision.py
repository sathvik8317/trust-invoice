"""TDD unit tests for the Trust Decision Engine -- CLAUDE.md Sec 9, PRD Sec
4.2. Pure-function tests: no DB, no DWS, no AI calls.
"""
from app import config, decision
from app.validation import RuleResult


def field(present=True, confidence=None):
    return {"present": present, "confidence": confidence}


def failed(rule_id, severity, touched, reason="rule failed"):
    return RuleResult(rule_id, severity, "failed", reason, touched)


def passed(rule_id, severity, touched):
    return RuleResult(rule_id, severity, "passed", None, touched)


def skipped(rule_id, severity):
    return RuleResult(rule_id, severity, "skipped", None, [])


HIGH_CONF = config.CONFIDENCE_THRESHOLD + 0.1
LOW_CONF = config.CONFIDENCE_THRESHOLD - 0.1
AT_THRESHOLD = config.CONFIDENCE_THRESHOLD


# --- confidence ---


def test_high_confidence_all_passed_is_auto_approved():
    fields = {"total": field(present=True, confidence=HIGH_CONF)}
    results = [passed("total_math", "hard", ["total"])]
    decisions = decision.decide(fields, results)

    assert decisions["total"].decision == decision.AUTO_APPROVED
    assert decisions["total"].reason is None


def test_low_confidence_with_passed_validation_is_review():
    fields = {"total": field(present=True, confidence=LOW_CONF)}
    results = [passed("total_math", "hard", ["total"])]
    decisions = decision.decide(fields, results)

    assert decisions["total"].decision == decision.REVIEW
    assert "confidence" in decisions["total"].reason.lower()


def test_missing_confidence_is_not_treated_as_low_confidence():
    """confidence=None must never be invented or treated as "low" -- a
    present field with no confidence value and otherwise-clean validation
    is Auto-approved."""
    fields = {"total": field(present=True, confidence=None)}
    results = [passed("total_math", "hard", ["total"])]
    decisions = decision.decide(fields, results)

    assert decisions["total"].decision == decision.AUTO_APPROVED
    assert decisions["total"].reason is None


def test_confidence_exactly_at_threshold_is_not_low():
    fields = {"total": field(present=True, confidence=AT_THRESHOLD)}
    decisions = decision.decide(fields, [])

    assert decisions["total"].decision == decision.AUTO_APPROVED


def test_confidence_below_threshold_is_low():
    fields = {"total": field(present=True, confidence=AT_THRESHOLD - 0.001)}
    decisions = decision.decide(fields, [])

    assert decisions["total"].decision == decision.REVIEW


def test_confidence_above_threshold_is_not_low():
    fields = {"total": field(present=True, confidence=AT_THRESHOLD + 0.001)}
    decisions = decision.decide(fields, [])

    assert decisions["total"].decision == decision.AUTO_APPROVED


# --- hard rules ---


def test_hard_failure_is_blocked_regardless_of_confidence():
    fields = {"subtotal": field(present=True, confidence=HIGH_CONF)}
    results = [failed("total_math", "hard", ["subtotal"], reason="Invoice total does not match subtotal plus tax.")]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].decision == decision.BLOCKED


def test_high_confidence_with_hard_failure_is_blocked():
    fields = {"subtotal": field(present=True, confidence=HIGH_CONF)}
    results = [failed("total_math", "hard", ["subtotal"])]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].decision == decision.BLOCKED


def test_low_confidence_with_hard_failure_is_still_blocked_not_worse():
    fields = {"subtotal": field(present=True, confidence=LOW_CONF)}
    results = [failed("total_math", "hard", ["subtotal"])]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].decision == decision.BLOCKED


# --- soft rules ---


def test_soft_failure_with_high_confidence_is_review():
    fields = {"invoice_date": field(present=True, confidence=HIGH_CONF)}
    results = [failed("date_sane", "soft", ["invoice_date"], reason="Invoice date is in the future.")]
    decisions = decision.decide(fields, results)

    assert decisions["invoice_date"].decision == decision.REVIEW
    assert decisions["invoice_date"].reason == "Invoice date is in the future."


def test_soft_failure_with_low_confidence_is_still_review_not_blocked():
    fields = {"invoice_date": field(present=True, confidence=LOW_CONF)}
    results = [failed("date_sane", "soft", ["invoice_date"], reason="Invoice date is in the future.")]
    decisions = decision.decide(fields, results)

    assert decisions["invoice_date"].decision == decision.REVIEW


# --- missing fields ---


def test_missing_field_is_review():
    fields = {"due_date": field(present=False, confidence=None)}
    decisions = decision.decide(fields, [])

    assert decisions["due_date"].decision == decision.REVIEW
    assert decisions["due_date"].reason == "Field could not be found in the document."


def test_required_field_soft_failure_is_review_not_blocked():
    """required_fields_present is soft -- a missing required field must
    never Block on its own."""
    fields = {"invoice_number": field(present=False, confidence=None)}
    results = [
        failed("required_fields_present", "soft", ["invoice_number"], reason="Required invoice field is missing.")
    ]
    decisions = decision.decide(fields, results)

    assert decisions["invoice_number"].decision == decision.REVIEW


# --- skipped rules ---


def test_skipped_validation_does_not_affect_decision():
    fields = {"tax_rate": field(present=True, confidence=HIGH_CONF)}
    results = [skipped("tax_math", "hard")]
    decisions = decision.decide(fields, results)

    assert decisions["tax_rate"].decision == decision.AUTO_APPROVED


def test_skipped_validation_does_not_taint_fields():
    fields = {
        "tax_rate": field(present=True, confidence=HIGH_CONF),
        "tax_amount": field(present=True, confidence=HIGH_CONF),
    }
    results = [RuleResult("tax_math", "hard", "skipped", None, [])]
    decisions = decision.decide(fields, results)

    assert decisions["tax_rate"].decision == decision.AUTO_APPROVED
    assert decisions["tax_amount"].decision == decision.AUTO_APPROVED


# --- cross-field attribution ---


def test_failed_line_items_sum_subtotal_blocks_every_touched_field():
    touched = ["subtotal", "line_items[0].line_total", "line_items[1].line_total", "line_items[2].line_total"]
    fields = {name: field(present=True, confidence=HIGH_CONF) for name in touched}
    results = [
        failed(
            "line_items_sum_subtotal", "hard", touched, reason="Line item totals do not match the stated subtotal."
        )
    ]
    decisions = decision.decide(fields, results)

    for name in touched:
        assert decisions[name].decision == decision.BLOCKED
        assert decisions[name].reason == "Line item totals do not match the stated subtotal."


def test_failed_tax_math_blocks_all_three_touched_fields():
    touched = ["subtotal", "tax_rate", "tax_amount"]
    fields = {name: field(present=True, confidence=HIGH_CONF) for name in touched}
    results = [failed("tax_math", "hard", touched, reason="Tax calculation does not match the expected value.")]
    decisions = decision.decide(fields, results)

    for name in touched:
        assert decisions[name].decision == decision.BLOCKED


def test_unaffected_fields_remain_auto_approved():
    fields = {
        "subtotal": field(present=True, confidence=HIGH_CONF),
        "line_items[0].line_total": field(present=True, confidence=HIGH_CONF),
        "seller": field(present=True, confidence=HIGH_CONF),  # untouched by the failure below
    }
    results = [failed("line_items_sum_subtotal", "hard", ["subtotal", "line_items[0].line_total"])]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].decision == decision.BLOCKED
    assert decisions["line_items[0].line_total"].decision == decision.BLOCKED
    assert decisions["seller"].decision == decision.AUTO_APPROVED


# --- multiple reasons, deterministic ordering ---


def test_multiple_reasons_are_preserved_in_priority_order():
    fields = {"subtotal": field(present=True, confidence=LOW_CONF)}
    results = [
        failed("total_math", "hard", ["subtotal"], reason="Invoice total does not match subtotal plus tax."),
        failed("required_fields_present", "soft", ["subtotal"], reason="Required invoice field is missing."),
    ]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].decision == decision.BLOCKED
    reason = decisions["subtotal"].reason
    hard_idx = reason.index("Invoice total does not match subtotal plus tax.")
    soft_idx = reason.index("Required invoice field is missing.")
    conf_idx = reason.lower().index("confidence")
    assert hard_idx < soft_idx < conf_idx  # hard, then soft, then low-confidence


def test_reason_ordering_is_deterministic_across_runs():
    fields = {"subtotal": field(present=True, confidence=LOW_CONF)}
    results = [
        failed("total_math", "hard", ["subtotal"], reason="Invoice total does not match subtotal plus tax."),
        failed("required_fields_present", "soft", ["subtotal"], reason="Required invoice field is missing."),
    ]
    reason_1 = decision.decide(fields, results)["subtotal"].reason
    reason_2 = decision.decide(fields, results)["subtotal"].reason
    assert reason_1 == reason_2


def test_duplicate_reasons_are_not_repeated():
    fields = {"subtotal": field(present=True, confidence=HIGH_CONF)}
    results = [
        failed("total_math", "hard", ["subtotal"], reason="Invoice total does not match subtotal plus tax."),
        failed(
            "line_items_sum_subtotal",
            "hard",
            ["subtotal"],
            reason="Invoice total does not match subtotal plus tax.",
        ),
    ]
    decisions = decision.decide(fields, results)

    assert decisions["subtotal"].reason.count("Invoice total does not match subtotal plus tax.") == 1


# --- mandatory TRD Sec 13 gate ---


def test_trd_sec_13_high_confidence_wrong_value_is_blocked():
    """The mandatory trust-engine proof: fields extracted at high confidence
    (0.95-0.97, matching the real observed TRD Sec 13 case) are still
    Blocked because line_items_sum_subtotal failed. Confidence alone would
    have let these fields through as Auto-approved -- only the
    deterministic validation rule catches it."""
    fields = {
        "subtotal": field(present=True, confidence=0.97),
        "line_items[0].line_total": field(present=True, confidence=0.95),
        "line_items[1].line_total": field(present=True, confidence=0.95),
        "line_items[2].line_total": field(present=True, confidence=0.95),  # the "confidently wrong" $5,400 value
    }
    results = [
        failed(
            "line_items_sum_subtotal",
            "hard",
            list(fields.keys()),
            reason="Line item totals do not match the stated subtotal.",
        )
    ]
    decisions = decision.decide(fields, results)

    for name in fields:
        assert decisions[name].decision == decision.BLOCKED, (
            f"{name} at confidence {fields[name]['confidence']} should be Blocked despite high confidence"
        )
