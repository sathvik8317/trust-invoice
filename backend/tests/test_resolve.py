"""Tests for POST /api/jobs/{id}/resolve -- Confirm and Correct, including
cross-field re-validation propagation. Uses the real captured high-
confidence-wrong fixture (Phase 7) as the primary driver, since it's the
one real document with an actual cross-field failure to correct.
"""
import io
import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import extraction

MINIMAL_PDF = b"%PDF-1.4\n%mock pdf content for testing\n%%EOF"
FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _upload_and_decide(client, monkeypatch, payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=payload))
    job_id = client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(MINIMAL_PDF), "application/pdf")}
    ).json()["job_id"]
    return job_id


def _resolve(client, job_id, field_name, action, value=None):
    body = {"field_name": field_name, "action": action}
    if value is not None:
        body["value"] = value
    return client.post(f"/api/jobs/{job_id}/resolve", json=body)


def test_malformed_resolve_body_returns_string_detail_like_every_other_error(client):
    """A request-validation failure (missing/invalid field) must use the
    same {"detail": "<string>"} shape as every HTTPException in this API --
    FastAPI's default validation-error shape is a list, which the frontend's
    `err.response?.data?.detail` display code can't render as text."""
    response = client.post(
        f"/api/jobs/does-not-exist/resolve", json={"field_name": "total", "action": "not_a_real_action"}
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


BROKEN_PAYLOAD = {
    "output": {
        "data": {
            "invoice_number": "INV-BROKEN",
            "invoice_date": "2026-08-15",
            "seller": "Seller Co",
            "buyer": "Buyer Co",
            "subtotal": 100,
            "tax_amount": 20,
            "total": 999,  # total_math fails: should be 120
            "currency": "USD",
        },
        "metadata": {
            "invoice_number": {"confidence": 0.95},
            "total": {"confidence": 0.95},
            "subtotal": {"confidence": 0.95},
            "tax_amount": {"confidence": 0.95},
        },
        "pages": [{"width": 1000, "height": 1400}],
    }
}


# --- basic errors ---


def test_resolve_unknown_job_returns_404(client):
    response = _resolve(client, "does-not-exist", "total", "confirm")
    assert response.status_code == 404


def test_resolve_unknown_field_returns_404(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "not_a_real_field", "confirm")
    assert response.status_code == 404


def test_resolve_auto_approved_field_returns_400(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "seller", "confirm")  # untouched, auto_approved
    assert response.status_code == 400


def test_correct_without_value_returns_400(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "total", "correct")  # no value field
    assert response.status_code == 400


def test_correct_with_blank_value_returns_400(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "total", "correct", value="   ")
    assert response.status_code == 400


# --- confirm ---


def test_confirm_resolves_the_field(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    response = _resolve(client, job_id, "total", "confirm")
    assert response.status_code == 200

    field = next(f for f in response.json()["fields"] if f["name"] == "total")
    assert field["decision"] == "auto_approved"
    assert field["resolved"] is True
    assert field["resolution_action"] == "confirm"
    assert field["reason"] is None
    assert field["resolved_value"] == field["value"]  # unchanged, just accepted


def test_confirm_does_not_touch_other_fields_touched_by_the_same_rule(client, monkeypatch):
    """Confirm is a single-field override, not a re-validation -- unlike
    Correct, it must not ripple to subtotal/tax_amount, which total_math
    also touches."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    _resolve(client, job_id, "total", "confirm")

    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["total"]["decision"] == "auto_approved"
    assert by_name["subtotal"]["decision"] == "blocked"  # untouched
    assert by_name["tax_amount"]["decision"] == "blocked"  # untouched


def test_confirm_records_audit_event(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    _resolve(client, job_id, "total", "confirm")

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        row = session.query(AuditLog).filter_by(job_id=job_id, action="confirm").one()
        assert row.actor == "reviewer"
        assert row.field_name == "total"
        assert row.before_value == row.after_value == "999"
    finally:
        session.close()


def test_confirm_updates_trust_check_counts(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    before = client.get(f"/api/jobs/{job_id}").json()["trust_check"]
    _resolve(client, job_id, "total", "confirm")
    after = client.get(f"/api/jobs/{job_id}").json()["trust_check"]

    assert after["blocked"] == before["blocked"] - 1
    assert after["auto_approved"] == before["auto_approved"] + 1


# --- correct: fixes the problem ---


def test_correct_that_fixes_the_rule_resolves_all_touched_fields(client, monkeypatch):
    """Correcting `total` to the value that actually satisfies
    subtotal + tax_amount == total must clear every field total_math
    touches, not just the one edited -- CLAUDE.md's cross-field
    attribution decision, applied in reverse."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    response = _resolve(client, job_id, "total", "correct", value="120")
    assert response.status_code == 200

    by_name = {f["name"]: f for f in response.json()["fields"]}
    assert by_name["total"]["decision"] == "auto_approved"
    assert by_name["total"]["resolved"] is True
    assert by_name["total"]["resolved_value"] == "120"
    assert by_name["subtotal"]["decision"] == "auto_approved"  # touched by the same rule, now clears too
    assert by_name["tax_amount"]["decision"] == "auto_approved"

    total_math = next(v for v in response.json()["validations"] if v["rule_id"] == "total_math")
    assert total_math["result"] == "passed"


def test_correct_updates_trust_check_and_clears_flagged_reason(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    response = _resolve(client, job_id, "total", "correct", value="120")
    trust_check = response.json()["trust_check"]

    assert trust_check["blocked"] == 0
    # BROKEN_PAYLOAD never sets due_date (optional) -- it's independently
    # missing -> Human review required, unrelated to the total_math fix.
    assert "Invoice total does not match subtotal plus tax." not in trust_check["flagged_reasons"]


def test_correct_records_audit_event_with_before_and_after(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    _resolve(client, job_id, "total", "correct", value="120")

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        row = session.query(AuditLog).filter_by(job_id=job_id, action="correct").one()
        assert row.actor == "reviewer"
        assert row.field_name == "total"
        assert row.before_value == "999"
        assert row.after_value == "120"
    finally:
        session.close()


# --- correct: still fails ---


def test_correct_that_still_fails_keeps_field_flagged(client, monkeypatch):
    """A correction that does not actually satisfy the rule must not be
    silently accepted -- the field stays flagged with a live reason."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    response = _resolve(client, job_id, "total", "correct", value="500")  # still wrong: should be 120
    assert response.status_code == 200

    by_name = {f["name"]: f for f in response.json()["fields"]}
    assert by_name["total"]["decision"] == "blocked"
    assert by_name["total"]["resolved"] is False
    assert by_name["total"]["resolved_value"] == "500"  # the attempt is still recorded
    assert by_name["total"]["reason"] == "Invoice total does not match subtotal plus tax."

    total_math = next(v for v in response.json()["validations"] if v["rule_id"] == "total_math")
    assert total_math["result"] == "failed"


def test_correct_still_failing_does_not_change_http_status(client, monkeypatch):
    """A request that succeeds at the HTTP level is not the same as the
    correction being valid -- callers must check the returned field state,
    never assume 200 means resolved."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "total", "correct", value="500")
    assert response.status_code == 200
    assert response.json()["trust_check"]["blocked"] == 3  # subtotal, tax_amount, total all still touched


# --- corrected values must persist (regression: subtotal reverting to the
# raw extracted value after later confirm/fetch actions) ---

# Mirrors samples/sample_invoice_math_mismatch.pdf: line items sum to 2450
# but the printed subtotal is 2400; tax_amount (480) and total (2880) both
# reconcile against the *printed* 2400, so correcting subtotal to 2450
# newly breaks tax_math and total_math instead of resolving cleanly.
# invoice_date is deliberately in the future -- fails date_sane (soft),
# giving this fixture one field genuinely unrelated to the tax/total cluster
# to confirm in the regression test below.
FUTURE_DATE = (date.today() + timedelta(days=10)).isoformat()
MATH_MISMATCH_PAYLOAD = {
    "output": {
        "data": {
            "invoice_number": "INV-MISMATCH",
            "invoice_date": FUTURE_DATE,
            "seller": "Seller Co",
            "buyer": "Buyer Co",
            "seller_tax_id": "FR11122233344",
            "buyer_tax_id": "FR55566677788",
            "subtotal": 2400,
            "tax_rate": 20,
            "tax_amount": 480,
            "total": 2880,
            "currency": "USD",
            "line_items": [
                {"description": "Item 1", "quantity": 1, "unit_price": 750, "line_total": 750},
                {"description": "Item 2", "quantity": 1, "unit_price": 1200, "line_total": 1200},
                {"description": "Item 3", "quantity": 1, "unit_price": 500, "line_total": 500},
            ],
        },
        "metadata": {
            name: {"confidence": 0.95}
            for name in [
                "invoice_number", "invoice_date", "seller", "buyer", "seller_tax_id",
                "buyer_tax_id", "subtotal", "tax_rate", "tax_amount", "total", "currency",
            ]
        },
        "pages": [{"width": 1000, "height": 1400}],
    }
}


def test_correction_survives_fetch_and_an_unrelated_confirm(client, monkeypatch):
    """The exact reported repro: correct subtotal 2400 -> 2450 (line items
    now reconcile, but tax/total newly fail), fetch the job, confirm an
    unrelated field (invoice_date, flagged only by date_sane), fetch again --
    subtotal must still read 2450 throughout."""
    job_id = _upload_and_decide(client, monkeypatch, MATH_MISMATCH_PAYLOAD)

    response = _resolve(client, job_id, "subtotal", "correct", value="2450")
    assert response.status_code == 200

    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["subtotal"]["resolved_value"] == "2450"

    rules = {v["rule_id"]: v["result"] for v in job["validations"]}
    assert rules["line_items_sum_subtotal"] == "passed"  # do not weaken this to make 2450 "pass" everything
    assert rules["tax_math"] == "failed"
    assert rules["total_math"] == "failed"
    assert by_name["subtotal"]["decision"] == "blocked"
    assert by_name["invoice_date"]["decision"] == "review"  # our unrelated field, flagged by date_sane only

    unrelated = _resolve(client, job_id, "invoice_date", "confirm")
    assert unrelated.status_code == 200

    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["subtotal"]["resolved_value"] == "2450"
    assert by_name["invoice_date"]["decision"] == "auto_approved"


def test_confirming_an_already_corrected_field_keeps_its_corrected_value(client, monkeypatch):
    """Root cause of the reported bug: a field corrected via Correct, but
    still flagged by a cross-field rule (subtotal after tax/total newly
    fail), can reasonably be force-approved via Confirm too -- "yes, 2450 is
    right, stop flagging it." Confirm must not silently discard the
    correction and reset resolved_value back to the raw extraction."""
    job_id = _upload_and_decide(client, monkeypatch, MATH_MISMATCH_PAYLOAD)

    _resolve(client, job_id, "subtotal", "correct", value="2450")
    response = _resolve(client, job_id, "subtotal", "confirm")
    assert response.status_code == 200

    field = next(f for f in response.json()["fields"] if f["name"] == "subtotal")
    assert field["decision"] == "auto_approved"
    assert field["resolved"] is True
    assert field["resolved_value"] == "2450"  # not reverted to the raw "2400"
    assert field["value"] == "2400"  # raw extraction still preserved, unmodified

    # Survives a subsequent fetch too.
    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["subtotal"]["resolved_value"] == "2450"

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        row = session.query(AuditLog).filter_by(job_id=job_id, action="confirm").one()
        assert row.before_value == row.after_value == "2450"  # not "2400"
    finally:
        session.close()


# --- editing an already Auto-approved field ---


def test_correct_action_allowed_on_an_auto_approved_field(client, monkeypatch):
    """Auto-approved fields have nothing to force-approve (Confirm doesn't
    make sense there), but a human can still Edit one via the existing
    Correct semantics -- e.g. catching a value the rules missed."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)  # seller is untouched/auto_approved

    response = _resolve(client, job_id, "seller", "correct", value="Corrected Seller Name")
    assert response.status_code == 200

    field = next(f for f in response.json()["fields"] if f["name"] == "seller")
    assert field["resolved_value"] == "Corrected Seller Name"
    assert field["resolution_action"] == "correct"


def test_confirm_action_still_rejected_on_an_auto_approved_field(client, monkeypatch):
    """Confirm force-approves a flagged field; an already-Auto-approved
    field has nothing to force-approve, so Confirm stays rejected -- only
    Correct (Edit) is meaningful there."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)
    response = _resolve(client, job_id, "seller", "confirm")
    assert response.status_code == 400


def test_editing_an_auto_approved_field_to_an_invalid_value_does_not_auto_approve(client, monkeypatch):
    """The exact reported concern for item 2 (date_sane), realized through
    the new Edit path: editing a currently-valid, Auto-approved
    invoice_date to a future date must re-flag it as Human review required
    -- never Auto-approved purely because the request succeeded."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["invoice_date"]["decision"] == "auto_approved"  # starts valid

    future_date = (date.today() + timedelta(days=10)).isoformat()
    response = _resolve(client, job_id, "invoice_date", "correct", value=future_date)
    assert response.status_code == 200

    field = next(f for f in response.json()["fields"] if f["name"] == "invoice_date")
    assert field["decision"] == "review"
    assert field["reason"] == "Invoice date is in the future."
    assert field["resolved_value"] == future_date


# --- sticky resolution ---


def test_prior_resolution_is_not_undone_by_a_later_unrelated_correction(client, monkeypatch):
    """Confirm `subtotal` first, then correct `tax_amount` to a value that
    still doesn't satisfy total_math -- the earlier human confirm on
    `subtotal` must survive, even though total_math still touches it."""
    job_id = _upload_and_decide(client, monkeypatch, BROKEN_PAYLOAD)

    _resolve(client, job_id, "subtotal", "confirm")
    response = _resolve(client, job_id, "tax_amount", "correct", value="50")  # 100+50=150 != 999, still fails

    by_name = {f["name"]: f for f in response.json()["fields"]}
    assert by_name["subtotal"]["decision"] == "auto_approved"  # confirm survives
    assert by_name["subtotal"]["resolution_action"] == "confirm"
    assert by_name["tax_amount"]["decision"] == "blocked"  # the new correction still fails


# --- real fixture: the mandatory case, resolved via Correct ---


def test_high_confidence_wrong_fixture_resolved_by_correcting_the_bad_line_item(client, monkeypatch):
    """The real captured TRD Sec 13 fixture (Phase 7), corrected the way a
    real reviewer actually would: fix the one field the drawer shows as
    flagged first. That alone clears line_items_sum_subtotal (subtotal +
    the other two line totals), but genuinely introduces a *new*,
    honestly-caught line_item_math failure for the same item, since its
    unit_price (qty=1) is now inconsistent with the corrected line_total --
    the reviewer fixes that too. This is a real, useful finding about how
    corrections interact, not a bug: only correcting half the story
    (line_total but not unit_price) is exactly the kind of drift a
    deterministic check should catch."""
    payload = json.loads(
        (FIXTURES_DIR / "sample_invoice_high_confidence_wrong_extraction.json").read_text(encoding="utf-8")
    )
    job_id = _upload_and_decide(client, monkeypatch, payload)

    before = client.get(f"/api/jobs/{job_id}").json()
    assert before["trust_check"]["blocked"] == 4  # confirms the fixture still reproduces the failure

    step1 = _resolve(client, job_id, "line_items[2].line_total", "correct", value="1850").json()
    by_name = {f["name"]: f for f in step1["fields"]}

    # line_items_sum_subtotal now passes: subtotal and the other two line
    # totals clear immediately.
    assert by_name["subtotal"]["decision"] == "auto_approved"
    assert by_name["line_items[0].line_total"]["decision"] == "auto_approved"
    assert by_name["line_items[1].line_total"]["decision"] == "auto_approved"
    # But line_item_math for item 2 now fails: 1 x 5400 (unit_price,
    # unchanged) != 1850 (the newly corrected line_total).
    assert by_name["line_items[2].unit_price"]["decision"] == "blocked"
    assert by_name["line_items[2].line_total"]["decision"] == "blocked"
    assert (
        by_name["line_items[2].line_total"]["reason"]
        == "Line item quantity x unit price does not match its line total."
    )

    step2 = _resolve(client, job_id, "line_items[2].unit_price", "correct", value="1850").json()
    by_name = {f["name"]: f for f in step2["fields"]}

    assert step2["trust_check"]["blocked"] == 0
    assert by_name["line_items[2].unit_price"]["decision"] == "auto_approved"
    assert by_name["line_items[2].line_total"]["decision"] == "auto_approved"
