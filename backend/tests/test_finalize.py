"""Tests for POST /api/jobs/{id}/finalize -- the finalization guard, the
signing orchestration through the route (Nutrient's /sign itself is mocked
here; its own request/response behavior is covered directly in
test_nutrient.py), the persisted signed artifact, and audit events.
"""
import asyncio
import io
from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest

from app import nutrient, routes
from app.models import Job

MINIMAL_PDF = b"%PDF-1.4\n%mock pdf content for testing\n%%EOF"
FAKE_SIGNED_PDF = b"%PDF-1.4\n%signed mock pdf content\n%%EOF"

FUTURE_DATE = (date.today() + timedelta(days=30)).isoformat()
PAST_DATE = (date.today() - timedelta(days=10)).isoformat()


def _upload_and_decide(client, monkeypatch, payload):
    monkeypatch.setattr(nutrient, "extract", AsyncMock(return_value=payload))
    job_id = client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(MINIMAL_PDF), "application/pdf")}
    ).json()["job_id"]
    return job_id


def _resolve(client, job_id, field_name, action, value=None):
    body = {"field_name": field_name, "action": action}
    if value is not None:
        body["value"] = value
    return client.post(f"/api/jobs/{job_id}/resolve", json=body)


def _finalize(client, job_id):
    return client.post(f"/api/jobs/{job_id}/finalize")


def _mock_sign_success(monkeypatch):
    monkeypatch.setattr(nutrient, "sign", AsyncMock(return_value=FAKE_SIGNED_PDF))


def _base_data(total=120, invoice_date=PAST_DATE):
    return {
        "invoice_number": "INV-FINALIZE",
        "invoice_date": invoice_date,
        "due_date": "2026-09-01",
        "seller": "Seller Co",
        "buyer": "Buyer Co",
        "seller_tax_id": "FR11122233344",
        "buyer_tax_id": "FR55566677788",
        "subtotal": 100,
        "tax_rate": 20,
        "tax_amount": 20,
        "total": total,
        "currency": "USD",
    }


def _base_metadata():
    fields = [
        "invoice_number",
        "invoice_date",
        "due_date",
        "seller",
        "buyer",
        "seller_tax_id",
        "buyer_tax_id",
        "subtotal",
        "tax_rate",
        "tax_amount",
        "total",
        "currency",
    ]
    return {name: {"confidence": 0.95} for name in fields}


def _payload(total=120, invoice_date=PAST_DATE):
    return {
        "output": {
            "data": _base_data(total=total, invoice_date=invoice_date),
            "metadata": _base_metadata(),
            "pages": [{"width": 1000, "height": 1400}],
        }
    }


# All fields valid and internally consistent -- the happy path.
CLEAN_PAYLOAD = _payload(total=120)

# invoice_date is in the future (date_sane, soft -> Review). total is wrong
# (total_math, hard -> Blocked, touching subtotal/tax_amount/total too).
# Two independent, separately-resolvable clusters.
MIXED_PAYLOAD = _payload(total=999, invoice_date=FUTURE_DATE)


def _resolve_blocked_cluster(client, job_id):
    return _resolve(client, job_id, "total", "correct", value="120")


def _resolve_review_field(client, job_id):
    return _resolve(client, job_id, "invoice_date", "confirm")


# --- finalization guard ---


def test_finalize_unknown_job_returns_404(client):
    response = _finalize(client, "does-not-exist")
    assert response.status_code == 404


def test_finalize_rejected_with_unresolved_blocked_field(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, MIXED_PAYLOAD)
    _resolve_review_field(client, job_id)  # only the Review field resolved

    response = _finalize(client, job_id)
    assert response.status_code == 400

    session = client.SessionLocal()
    try:
        assert session.get(Job, job_id).status == "decided"  # unchanged
    finally:
        session.close()


def test_finalize_rejected_with_unresolved_review_field(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, MIXED_PAYLOAD)
    _resolve_blocked_cluster(client, job_id)  # only the Blocked cluster resolved

    response = _finalize(client, job_id)
    assert response.status_code == 400


def test_finalize_allowed_when_all_flagged_fields_resolved(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, MIXED_PAYLOAD)
    _resolve_blocked_cluster(client, job_id)
    _resolve_review_field(client, job_id)
    _mock_sign_success(monkeypatch)

    response = _finalize(client, job_id)
    assert response.status_code == 200
    assert response.json()["status"] == "signed"


def test_finalize_allowed_immediately_on_a_fully_clean_invoice(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)

    response = _finalize(client, job_id)
    assert response.status_code == 200
    assert response.json()["status"] == "signed"


def test_finalize_rejects_a_job_not_yet_decided(client, monkeypatch):
    """Backend-side guard against a stale/premature request, independent of
    field resolution state -- CLAUDE.md's requirement that the backend
    enforce this regardless of what the frontend believes."""
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        job.status = "extracting"
        session.commit()
    finally:
        session.close()

    response = _finalize(client, job_id)
    assert response.status_code == 400


def test_finalize_rejects_a_job_already_signed(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)
    first = _finalize(client, job_id)
    assert first.status_code == 200

    second = _finalize(client, job_id)
    assert second.status_code == 400


@pytest.mark.anyio
async def test_concurrent_finalize_requests_sign_exactly_once(client, monkeypatch):
    """Regression: two /finalize requests racing on the same job used to
    both be able to pass the status check before either committed, both
    calling nutrient.sign() -- a real duplicate-signing bug, not a
    theoretical one. Simulated here with two independent sessions (matching
    what two real concurrent HTTP requests get) and a slow sign() to open a
    real race window."""
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)

    sign_call_count = {"n": 0}

    async def slow_sign(pdf_bytes, **kwargs):
        sign_call_count["n"] += 1
        await asyncio.sleep(0.05)
        return FAKE_SIGNED_PDF

    monkeypatch.setattr(nutrient, "sign", slow_sign)

    session1 = client.SessionLocal()
    session2 = client.SessionLocal()
    try:
        results = await asyncio.gather(
            routes.finalize_job(job_id, session1),
            routes.finalize_job(job_id, session2),
            return_exceptions=True,
        )
    finally:
        session1.close()
        session2.close()

    assert sign_call_count["n"] == 1

    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert failures[0].status_code == 400  # "already signed" -- lost the race, no duplicate sign

    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job.status == "signed"
    finally:
        session.close()


# --- signing success ---


def test_finalize_success_marks_job_signed_with_timestamp(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)

    response = _finalize(client, job_id)
    body = response.json()
    assert body["status"] == "signed"
    assert body["signed_at"] is not None


def test_finalize_success_saves_signed_artifact_retrievable_via_signed_endpoint(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)
    _finalize(client, job_id)

    response = client.get(f"/api/jobs/{job_id}/signed")
    assert response.status_code == 200
    assert response.content == FAKE_SIGNED_PDF
    assert response.headers["content-type"] == "application/pdf"


def test_finalize_success_leaves_the_original_pdf_unchanged(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)
    _finalize(client, job_id)

    response = client.get(f"/api/jobs/{job_id}/file")
    assert response.content == MINIMAL_PDF  # the artifact that was actually signed, untouched


def test_signed_endpoint_404_before_finalization(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    response = client.get(f"/api/jobs/{job_id}/signed")
    assert response.status_code == 404


def test_finalize_success_records_requested_and_finalized_audit_events(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    _mock_sign_success(monkeypatch)
    _finalize(client, job_id)

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        actions = [
            row.action for row in session.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.id).all()
        ]
    finally:
        session.close()

    assert "finalize_requested" in actions
    assert "finalized" in actions
    assert "finalize_failed" not in actions


# --- signing failure ---


def test_finalize_signing_failure_does_not_mark_job_signed(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(422, "Signing failed: bad doc.")))

    response = _finalize(client, job_id)
    assert response.status_code == 422

    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job.status == "decided"  # never became "signed"
        assert job.signed_path is None
        assert job.signed_at is None
    finally:
        session.close()


def test_finalize_signing_failure_leaves_original_pdf_retrievable(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(500, "Signing failed.")))
    _finalize(client, job_id)

    response = client.get(f"/api/jobs/{job_id}/file")
    assert response.status_code == 200
    assert response.content == MINIMAL_PDF


def test_finalize_signing_failure_records_audit_event(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(401, "Signing failed: bad creds.")))
    _finalize(client, job_id)

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        row = session.query(AuditLog).filter_by(job_id=job_id, action="finalize_failed").one()
        assert row.actor == "system"
        assert "bad creds" in row.detail
    finally:
        session.close()


def test_finalize_can_be_retried_after_a_signing_failure(client, monkeypatch):
    """A failed sign must not leave the job stuck -- CLAUDE.md Sec 2's
    "never silently discard" principle applies here too."""
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(500, "Signing failed.")))
    first = _finalize(client, job_id)
    assert first.status_code == 500

    _mock_sign_success(monkeypatch)
    second = _finalize(client, job_id)
    assert second.status_code == 200
    assert second.json()["status"] == "signed"


def test_finalize_error_message_never_contains_the_processor_key(client, monkeypatch):
    from app import config

    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(401, "Signing failed: invalid credentials.")))

    response = _finalize(client, job_id)
    if config.DWS_PROCESSOR_API_KEY:
        assert config.DWS_PROCESSOR_API_KEY not in response.text


# --- structured invoice JSON endpoint ---


def test_invoice_json_endpoint_returns_effective_values(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, MIXED_PAYLOAD)
    _resolve_blocked_cluster(client, job_id)  # total: 999 -> 120
    _resolve_review_field(client, job_id)

    response = client.get(f"/api/jobs/{job_id}/invoice.json")
    assert response.status_code == 200
    body = response.json()
    assert body["invoice"]["total"] == 120.0
    assert body["source_job_id"] == job_id


def test_invoice_json_endpoint_unknown_job_returns_404(client):
    response = client.get("/api/jobs/does-not-exist/invoice.json")
    assert response.status_code == 404
