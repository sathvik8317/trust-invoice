"""TDD unit tests for the deterministic validation rule engine -- CLAUDE.md
Sec 9. Pure-function tests: no DB, no DWS, no AI calls.

Field dicts here are already-flattened data (validation.py's actual input
shape -- exactly extraction.flatten()'s output shape), constructed directly
for rule-logic coverage. This is not "faking a DWS response": by this point
in the pipeline the data is no longer DWS's response envelope, it's already
normalized. What IS a real DWS response is covered separately by
test_extraction.py's flatten() tests, and by test_run_against_real_clean_invoice
below, which drives this exact module against the real captured fixture.
"""
from datetime import date, timedelta

from app import validation


def num(value):
    return {"value": str(value), "numeric_value": float(value), "present": True}


def text(value):
    return {"value": value, "numeric_value": None, "present": bool(value)}


MISSING = {"value": None, "numeric_value": None, "present": False}


def result_by_rule(results, rule_id):
    matches = [r for r in results if r.rule_id == rule_id]
    assert len(matches) == 1, f"expected exactly one {rule_id} result, got {len(matches)}"
    return matches[0]


def results_by_rule(results, rule_id):
    return [r for r in results if r.rule_id == rule_id]


# --- line_items_sum_subtotal ---


def test_line_items_sum_subtotal_passes_on_correct_sum():
    fields = {
        "subtotal": num(1800),
        "line_items[0].line_total": num(1200),
        "line_items[1].line_total": num(450),
        "line_items[2].line_total": num(150),
    }
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")

    assert result.result == "passed"
    assert result.severity == "hard"
    assert result.reason is None
    assert set(result.fields_touched) == {
        "subtotal",
        "line_items[0].line_total",
        "line_items[1].line_total",
        "line_items[2].line_total",
    }


def test_line_items_sum_subtotal_fails_on_mismatch():
    """The TRD Sec 13 case in miniature: line items don't reconcile with the
    stated subtotal -- must fail regardless of how confidently each value
    was read (confidence isn't even an input to this rule)."""
    fields = {
        "subtotal": num(4300),
        "line_items[0].line_total": num(350),
        "line_items[1].line_total": num(2100),
        "line_items[2].line_total": num(5400),  # the "confidently wrong" value
    }
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")

    assert result.result == "failed"
    assert result.reason == "Line item totals do not match the stated subtotal."
    assert set(result.fields_touched) == {
        "subtotal",
        "line_items[0].line_total",
        "line_items[1].line_total",
        "line_items[2].line_total",
    }


def test_line_items_sum_subtotal_skipped_when_no_line_items():
    fields = {"subtotal": num(1800)}
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")

    assert result.result == "skipped"
    assert result.reason is None
    assert result.fields_touched == []


def test_line_items_sum_subtotal_skipped_when_subtotal_missing():
    fields = {"line_items[0].line_total": num(1200)}
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")

    assert result.result == "skipped"


def test_line_items_sum_subtotal_skipped_when_a_line_total_is_not_numeric():
    fields = {
        "subtotal": num(1800),
        "line_items[0].line_total": num(1200),
        "line_items[1].line_total": MISSING,
    }
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")
    assert result.result == "skipped"


def test_line_items_sum_subtotal_within_tolerance_passes():
    fields = {"subtotal": num(1800.005), "line_items[0].line_total": num(1800.00)}
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")
    assert result.result == "passed"


# --- line_item_math ---


def test_line_item_math_passes_on_correct_multiplication():
    fields = {
        "line_items[0].quantity": num(10),
        "line_items[0].unit_price": num(45),
        "line_items[0].line_total": num(450),
    }
    results = results_by_rule(validation.run(fields), "line_item_math")

    assert len(results) == 1
    assert results[0].result == "passed"
    assert results[0].severity == "hard"
    assert set(results[0].fields_touched) == {
        "line_items[0].quantity",
        "line_items[0].unit_price",
        "line_items[0].line_total",
    }


def test_line_item_math_fails_on_mismatch():
    fields = {
        "line_items[0].quantity": num(10),
        "line_items[0].unit_price": num(45),
        "line_items[0].line_total": num(999),
    }
    results = results_by_rule(validation.run(fields), "line_item_math")

    assert results[0].result == "failed"
    assert results[0].reason == "Line item quantity x unit price does not match its line total."


def test_line_item_math_skipped_when_operand_missing():
    fields = {
        "line_items[0].quantity": num(10),
        "line_items[0].unit_price": MISSING,
        "line_items[0].line_total": num(450),
    }
    results = results_by_rule(validation.run(fields), "line_item_math")

    assert results[0].result == "skipped"
    assert results[0].fields_touched == []


def test_line_item_math_evaluates_each_line_item_independently():
    fields = {
        "line_items[0].quantity": num(10),
        "line_items[0].unit_price": num(45),
        "line_items[0].line_total": num(450),
        "line_items[1].quantity": num(2),
        "line_items[1].unit_price": num(75),
        "line_items[1].line_total": num(999),  # wrong
    }
    results = results_by_rule(validation.run(fields), "line_item_math")

    assert len(results) == 2
    by_touched = {tuple(r.fields_touched): r.result for r in results}
    assert by_touched[("line_items[0].quantity", "line_items[0].unit_price", "line_items[0].line_total")] == "passed"
    assert by_touched[("line_items[1].quantity", "line_items[1].unit_price", "line_items[1].line_total")] == "failed"


def test_line_item_math_skipped_when_no_line_items():
    results = results_by_rule(validation.run({}), "line_item_math")
    assert len(results) == 1
    assert results[0].result == "skipped"
    assert results[0].fields_touched == []


# --- tax_math ---


def test_tax_math_passes_with_raw_percentage_tax_rate():
    """DWS returns tax_rate as a raw percentage (20 for 20%), not a
    fraction -- CLAUDE.md Decision 7."""
    fields = {"subtotal": num(1800), "tax_rate": num(20), "tax_amount": num(360)}
    result = result_by_rule(validation.run(fields), "tax_math")

    assert result.result == "passed"
    assert result.severity == "hard"


def test_tax_math_fails_on_mismatch():
    fields = {"subtotal": num(1800), "tax_rate": num(20), "tax_amount": num(999)}
    result = result_by_rule(validation.run(fields), "tax_math")

    assert result.result == "failed"
    assert result.reason == "Tax calculation does not match the expected value."
    assert set(result.fields_touched) == {"subtotal", "tax_rate", "tax_amount"}


def test_tax_math_skipped_when_tax_rate_missing():
    fields = {"subtotal": num(1800), "tax_amount": num(360)}
    result = result_by_rule(validation.run(fields), "tax_math")

    assert result.result == "skipped"
    assert result.fields_touched == []


def test_tax_math_skipped_when_tax_amount_missing():
    fields = {"subtotal": num(1800), "tax_rate": num(20)}
    result = result_by_rule(validation.run(fields), "tax_math")

    assert result.result == "skipped"


def test_tax_math_never_mutates_the_input_tax_rate():
    """The rule normalizes to a fraction internally for the calculation, but
    must never write back to the field dict it was given."""
    fields = {"subtotal": num(1800), "tax_rate": num(20), "tax_amount": num(360)}
    validation.run(fields)

    assert fields["tax_rate"]["value"] == "20"
    assert fields["tax_rate"]["numeric_value"] == 20.0


# --- total_math ---


def test_total_math_passes_on_correct_total():
    fields = {"subtotal": num(1800), "tax_amount": num(360), "total": num(2160)}
    result = result_by_rule(validation.run(fields), "total_math")

    assert result.result == "passed"
    assert result.severity == "hard"


def test_total_math_fails_on_mismatch():
    fields = {"subtotal": num(1800), "tax_amount": num(360), "total": num(9999)}
    result = result_by_rule(validation.run(fields), "total_math")

    assert result.result == "failed"
    assert result.reason == "Invoice total does not match subtotal plus tax."
    assert set(result.fields_touched) == {"subtotal", "tax_amount", "total"}


def test_total_math_skipped_when_operand_missing():
    fields = {"subtotal": num(1800), "total": num(2160)}
    result = result_by_rule(validation.run(fields), "total_math")

    assert result.result == "skipped"


# --- tax_id_format ---


def test_tax_id_format_passes_for_valid_french_seller_id():
    fields = {"seller_tax_id": text("FR12345678901")}
    results = results_by_rule(validation.run(fields), "tax_id_format")

    seller_result = next(r for r in results if r.fields_touched == ["seller_tax_id"])
    assert seller_result.result == "passed"
    assert seller_result.severity == "hard"


def test_tax_id_format_fails_for_invalid_french_id():
    fields = {"seller_tax_id": text("FR123")}  # wrong length
    results = results_by_rule(validation.run(fields), "tax_id_format")

    seller_result = next(r for r in results if r.fields_touched == ["seller_tax_id"])
    assert seller_result.result == "failed"
    assert seller_result.reason == "Seller tax ID format is invalid for France."


def test_tax_id_format_buyer_reason_names_buyer():
    fields = {"buyer_tax_id": text("FR123")}
    results = results_by_rule(validation.run(fields), "tax_id_format")

    buyer_result = next(r for r in results if r.fields_touched == ["buyer_tax_id"])
    assert buyer_result.result == "failed"
    assert buyer_result.reason == "Buyer tax ID format is invalid for France."


def test_tax_id_format_skipped_for_unknown_country():
    fields = {"seller_tax_id": text("US123456789"), "buyer_tax_id": text("DE987654321")}
    results = results_by_rule(validation.run(fields), "tax_id_format")

    assert len(results) == 2
    assert all(r.result == "skipped" for r in results)
    assert all(r.fields_touched == [] for r in results)
    assert all(r.reason is None for r in results)


def test_tax_id_format_skipped_when_tax_id_absent_entirely():
    results = results_by_rule(validation.run({}), "tax_id_format")
    assert len(results) == 2  # seller + buyer, both skipped
    assert all(r.result == "skipped" for r in results)


# --- required_fields_present ---


def test_required_fields_present_passes_when_all_present():
    fields = {
        "invoice_number": text("INV-1"),
        "invoice_date": text("2026-08-15"),
        "seller": text("Acme"),
        "buyer": text("Bob"),
        "total": num(100),
    }
    result = result_by_rule(validation.run(fields), "required_fields_present")

    assert result.result == "passed"
    assert result.severity == "soft"


def test_required_fields_present_fails_on_one_missing_field():
    fields = {
        "invoice_number": MISSING,
        "invoice_date": text("2026-08-15"),
        "seller": text("Acme"),
        "buyer": text("Bob"),
        "total": num(100),
    }
    result = result_by_rule(validation.run(fields), "required_fields_present")

    assert result.result == "failed"
    assert result.reason == "Required invoice field is missing."
    assert result.fields_touched == ["invoice_number"]


def test_required_fields_present_fails_with_multiple_missing_fields():
    fields = {
        "invoice_number": MISSING,
        "seller": text("Acme"),
        "buyer": MISSING,
        "total": num(100),
        # invoice_date entirely absent from the dict too
    }
    result = result_by_rule(validation.run(fields), "required_fields_present")

    assert result.result == "failed"
    assert set(result.fields_touched) == {"invoice_number", "buyer", "invoice_date"}


def test_required_fields_present_treats_empty_string_as_missing():
    fields = {
        "invoice_number": text(""),
        "invoice_date": text("2026-08-15"),
        "seller": text("Acme"),
        "buyer": text("Bob"),
        "total": num(100),
    }
    result = result_by_rule(validation.run(fields), "required_fields_present")

    assert result.result == "failed"
    assert result.fields_touched == ["invoice_number"]


def test_required_fields_present_never_skips():
    result = result_by_rule(validation.run({}), "required_fields_present")
    assert result.result == "failed"  # not "skipped" -- this rule always evaluates


# --- date_sane ---


def test_date_sane_passes_for_valid_past_date():
    fields = {"invoice_date": text("2026-08-15")}
    result = result_by_rule(validation.run(fields), "date_sane")

    assert result.result == "passed"
    assert result.severity == "soft"


def test_date_sane_passes_for_today():
    fields = {"invoice_date": text(date.today().isoformat())}
    result = result_by_rule(validation.run(fields), "date_sane")

    assert result.result == "passed"


def test_date_sane_fails_for_future_date():
    future = (date.today() + timedelta(days=3650)).isoformat()
    fields = {"invoice_date": text(future)}
    result = result_by_rule(validation.run(fields), "date_sane")

    assert result.result == "failed"
    assert result.reason == "Invoice date is in the future."


def test_date_sane_fails_for_malformed_date():
    fields = {"invoice_date": text("not-a-date")}
    result = result_by_rule(validation.run(fields), "date_sane")

    assert result.result == "failed"
    assert result.reason == "Invoice date is invalid."


def test_date_sane_skipped_when_date_missing():
    """required_fields_present handles the missing-date case -- this rule
    must not manufacture an additional failure."""
    result = result_by_rule(validation.run({}), "date_sane")

    assert result.result == "skipped"
    assert result.fields_touched == []


# --- cross-field attribution ---


def test_failed_rule_attributes_every_field_it_reads():
    fields = {
        "subtotal": num(4300),
        "line_items[0].line_total": num(350),
        "line_items[1].line_total": num(2100),
        "line_items[2].line_total": num(5400),
    }
    result = result_by_rule(validation.run(fields), "line_items_sum_subtotal")

    assert set(result.fields_touched) == {
        "subtotal",
        "line_items[0].line_total",
        "line_items[1].line_total",
        "line_items[2].line_total",
    }


# --- run() against the real captured extraction fixture ---


def test_run_against_real_clean_invoice_all_applicable_rules_pass(real_payload):
    from app.extraction import flatten

    fields = {r["name"]: r for r in flatten(real_payload)}
    results = validation.run(fields)

    for rule_id in ["line_items_sum_subtotal", "tax_math", "total_math", "required_fields_present", "date_sane"]:
        result = result_by_rule(results, rule_id)
        assert result.result == "passed", f"{rule_id}: {result.reason}"

    for result in results_by_rule(results, "line_item_math"):
        assert result.result == "passed"

    # FR12345678901 / FR98765432109 in the sample are valid FR-format IDs
    for result in results_by_rule(results, "tax_id_format"):
        assert result.result == "passed"
