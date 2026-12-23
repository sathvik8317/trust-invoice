"""Regression tests running the real Phase 7 captured extraction fixtures
through the actual validation + decision pipeline (extraction.flatten ->
validation.run -> decision.decide). Guards against a future refactor
silently breaking the mandatory TRD Sec 13 proof or the other fixture
scenarios -- see samples/README.md for the full evidence report each of
these fixtures was captured from.

All payloads here are real DWS responses, captured verbatim (Phase 7, real
pipeline runs) -- not hand-written.
"""
import json
from datetime import date
from pathlib import Path

import pytest

from app import decision, validation
from app.extraction import flatten

# The missing-field fixture's captured invoice_date, and a "today" strictly
# before it -- used to pin date_sane's clock in the one test below whose
# outcome depends on whether that date is in the future. Production logic is
# untouched; only the date the test reads is frozen.
_MISSING_FIELD_FIXTURE_INVOICE_DATE = date(2026, 8, 27)
_FROZEN_TODAY_BEFORE_FIXTURE_DATE = date(2026, 8, 20)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load(name):
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _run_pipeline(payload):
    fields = {row["name"]: row for row in flatten(payload)}
    results = validation.run(fields)
    decisions = decision.decide(fields, results)
    return fields, results, decisions


def test_high_confidence_wrong_fixture_blocks_touched_fields():
    """The mandatory TRD Sec 13 proof, against a real captured payload
    (not synthetic data): DWS extracted the superseded $5,400 line item at
    ~0.97 confidence -- line_items_sum_subtotal must still Block it."""
    payload = _load("sample_invoice_high_confidence_wrong_extraction.json")
    fields, results, decisions = _run_pipeline(payload)

    # Confirms the real extraction actually reproduced the ambiguity --
    # this test would be meaningless against a payload that extracted the
    # corrected value instead.
    assert fields["line_items[2].line_total"]["numeric_value"] == 5400.0
    assert fields["subtotal"]["numeric_value"] == 4300.0
    assert fields["line_items[2].line_total"]["confidence"] > 0.85  # genuinely high, not low

    rule = next(r for r in results if r.rule_id == "line_items_sum_subtotal")
    assert rule.result == "failed"

    for name in ["subtotal", "line_items[0].line_total", "line_items[1].line_total", "line_items[2].line_total"]:
        assert decisions[name].decision == decision.BLOCKED, f"{name} should be Blocked"

    # unit_price/quantity for the same line item are untouched by this rule
    # (it only reads line_total) -- internally self-consistent, so
    # line_item_math passes and they stay Auto-approved.
    assert decisions["line_items[2].unit_price"].decision == decision.AUTO_APPROVED
    assert decisions["line_items[2].quantity"].decision == decision.AUTO_APPROVED


def test_math_mismatch_fixture_blocks_subtotal_and_all_line_totals():
    payload = _load("sample_invoice_math_mismatch_extraction.json")
    fields, results, decisions = _run_pipeline(payload)

    assert fields["subtotal"]["numeric_value"] == 2400.0  # the printed, wrong subtotal

    rule = next(r for r in results if r.rule_id == "line_items_sum_subtotal")
    assert rule.result == "failed"
    for name in ["subtotal", "line_items[0].line_total", "line_items[1].line_total", "line_items[2].line_total"]:
        assert decisions[name].decision == decision.BLOCKED

    # tax_math and total_math are computed relative to the printed subtotal
    # and are internally consistent -- isolating the failure to exactly
    # one rule.
    assert next(r for r in results if r.rule_id == "tax_math").result == "passed"
    assert next(r for r in results if r.rule_id == "total_math").result == "passed"


def test_invalid_tax_id_fixture_blocks_only_seller_tax_id():
    payload = _load("sample_invoice_invalid_tax_id_extraction.json")
    fields, results, decisions = _run_pipeline(payload)

    assert fields["seller_tax_id"]["value"] == "FR1234567"  # confirms the malformed ID as printed

    seller_rule = next(r for r in results if r.rule_id == "tax_id_format" and r.fields_touched == ["seller_tax_id"])
    assert seller_rule.result == "failed"
    buyer_rule = next(r for r in results if r.rule_id == "tax_id_format" and r.fields_touched == ["buyer_tax_id"])
    assert buyer_rule.result == "passed"

    assert decisions["seller_tax_id"].decision == decision.BLOCKED
    assert decisions["buyer_tax_id"].decision == decision.AUTO_APPROVED

    blocked = [name for name, d in decisions.items() if d.decision == decision.BLOCKED]
    assert blocked == ["seller_tax_id"]  # nothing else tainted


def test_missing_field_fixture_actual_observed_behavior(monkeypatch):
    """Real, honestly-observed outcome -- NOT what the fixture was designed
    to prove. Omitting "Invoice Date" from the page did not make DWS report
    invoice_date as absent: it filled invoice_date with the same value
    printed as Due Date, so required_fields_present sees it as present.
    date_sane then catches it independently, since that date is in the
    future relative to a real invoice_date. Document-level outcome (Human
    review required, not Blocked) still matches the fixture's intent -- the
    mechanism doesn't. See samples/README.md.

    date_sane compares invoice_date against date.today(). The fixture's
    captured invoice_date was in the future when captured but no longer is
    on every machine, so today() is frozen here to a date before it. This
    pins the clock the test reads only -- validation._date_sane's logic is
    unchanged."""
    assert _FROZEN_TODAY_BEFORE_FIXTURE_DATE < _MISSING_FIELD_FIXTURE_INVOICE_DATE

    class _FrozenDate(date):
        @classmethod
        def today(cls):
            return _FROZEN_TODAY_BEFORE_FIXTURE_DATE

    monkeypatch.setattr(validation, "date", _FrozenDate)

    payload = _load("sample_invoice_missing_field_extraction.json")
    fields, results, decisions = _run_pipeline(payload)

    assert fields["invoice_date"]["present"] is True  # not actually absent, contrary to the original design intent
    assert fields["invoice_date"]["value"] == fields["due_date"]["value"]  # DWS reused the only date on the page

    required = next(r for r in results if r.rule_id == "required_fields_present")
    assert required.result == "passed"  # invoice_date counts as present

    date_rule = next(r for r in results if r.rule_id == "date_sane")
    assert date_rule.result == "failed"

    assert decisions["invoice_date"].decision == decision.REVIEW  # right document-level outcome, different rule
