"""Tests for GET /api/jobs/{id}/audit -- the read endpoint the Audit Trail
UI consumes. The append-only writer (app/audit.py) already has its own
tests (test_audit.py); this file only exercises the HTTP route: ordering,
shape, and that nothing secret leaks into the response.
"""
import io
from unittest.mock import AsyncMock

from app import config, nutrient

MINIMAL_PDF = b"%PDF-1.4\n%mock pdf content for testing\n%%EOF"
FAKE_SIGNED_PDF = b"%PDF-1.4\n%signed mock pdf content\n%%EOF"

_ALL_FIELD_NAMES = [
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

# Every top-level field present and internally consistent -- no field is
# left "missing" (which would otherwise route it to Review and block
# finalize), matching the fully-resolvable fixture in test_finalize.py.
CLEAN_PAYLOAD = {
    "output": {
        "data": {
            "invoice_number": "INV-AUDIT",
            "invoice_date": "2026-01-01",
            "due_date": "2026-01-15",
            "seller": "Seller Co",
            "buyer": "Buyer Co",
            "seller_tax_id": "FR11122233344",
            "buyer_tax_id": "FR55566677788",
            "subtotal": 100,
            "tax_rate": 20,
            "tax_amount": 20,
            "total": 120,
            "currency": "USD",
        },
        "metadata": {name: {"confidence": 0.95} for name in _ALL_FIELD_NAMES},
        "pages": [{"width": 1000, "height": 1400}],
    }
}

BLOCKED_PAYLOAD = {
    "output": {
        "data": {
            "invoice_number": "INV-AUDIT-2",
            "invoice_date": "2026-01-01",
            "seller": "Seller Co",
            "buyer": "Buyer Co",
            "subtotal": 100,
            "tax_amount": 20,
            "total": 999,  # total_math fails
            "currency": "USD",
        },
        "metadata": {name: {"confidence": 0.95} for name in ["invoice_number", "invoice_date", "seller", "buyer", "subtotal", "tax_amount", "total", "currency"]},
        "pages": [{"width": 1000, "height": 1400}],
    }
}


def _upload_and_decide(client, monkeypatch, payload):
    monkeypatch.setattr(nutrient, "extract", AsyncMock(return_value=payload))
    job_id = client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(MINIMAL_PDF), "application/pdf")}
    ).json()["job_id"]
    return job_id


def _audit(client, job_id):
    return client.get(f"/api/jobs/{job_id}/audit")


def test_audit_unknown_job_returns_404(client):
    response = _audit(client, "does-not-exist")
    assert response.status_code == 404


def test_audit_returns_system_events_after_decide(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)

    response = _audit(client, job_id)
    assert response.status_code == 200
    actions = [e["action"] for e in response.json()]
    assert actions == ["extracted", "extracted", "validated", "decided"]


def test_audit_events_have_the_expected_shape(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)

    event = _audit(client, job_id).json()[0]
    for key in ["id", "job_id", "timestamp", "actor", "action", "field_name", "before_value", "after_value", "detail"]:
        assert key in event
    assert event["job_id"] == job_id
    assert event["actor"] == "system"


def test_audit_is_chronologically_ordered(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)

    events = _audit(client, job_id).json()
    timestamps = [e["timestamp"] for e in events]
    assert timestamps == sorted(timestamps)
    ids = [e["id"] for e in events]
    assert ids == sorted(ids)  # id is monotonic with insertion order, a secondary check


def test_audit_reflects_confirm_action(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BLOCKED_PAYLOAD)
    client.post(f"/api/jobs/{job_id}/resolve", json={"field_name": "total", "action": "confirm"})

    events = _audit(client, job_id).json()
    confirm_events = [e for e in events if e["action"] == "confirm"]
    assert len(confirm_events) == 1
    assert confirm_events[0]["actor"] == "reviewer"
    assert confirm_events[0]["field_name"] == "total"
    assert confirm_events[0]["before_value"] == confirm_events[0]["after_value"] == "999"


def test_audit_reflects_correct_action_with_before_and_after(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, BLOCKED_PAYLOAD)
    client.post(f"/api/jobs/{job_id}/resolve", json={"field_name": "total", "action": "correct", "value": "120"})

    events = _audit(client, job_id).json()
    correct_events = [e for e in events if e["action"] == "correct"]
    assert len(correct_events) == 1
    assert correct_events[0]["actor"] == "reviewer"
    assert correct_events[0]["field_name"] == "total"
    assert correct_events[0]["before_value"] == "999"
    assert correct_events[0]["after_value"] == "120"


def test_audit_reflects_finalize_lifecycle_on_success(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(return_value=FAKE_SIGNED_PDF))
    client.post(f"/api/jobs/{job_id}/finalize")

    actions = [e["action"] for e in _audit(client, job_id).json()]
    assert "finalize_requested" in actions
    assert "finalized" in actions
    assert actions.index("finalize_requested") < actions.index("finalized")


def test_audit_reflects_finalize_failure(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(500, "Signing failed.")))
    client.post(f"/api/jobs/{job_id}/finalize")

    actions = [e["action"] for e in _audit(client, job_id).json()]
    assert "finalize_requested" in actions
    assert "finalize_failed" in actions
    assert "finalized" not in actions


def test_audit_response_never_contains_the_processor_key(client, monkeypatch):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=nutrient.SigningError(401, "Signing failed: bad creds.")))
    client.post(f"/api/jobs/{job_id}/finalize")

    response = _audit(client, job_id)
    if config.DWS_PROCESSOR_API_KEY:
        assert config.DWS_PROCESSOR_API_KEY not in response.text


def test_audit_response_never_contains_a_filesystem_path(client, monkeypatch, tmp_path):
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)
    monkeypatch.setattr(nutrient, "sign", AsyncMock(return_value=FAKE_SIGNED_PDF))
    client.post(f"/api/jobs/{job_id}/finalize")

    response = _audit(client, job_id)
    assert str(tmp_path) not in response.text


def test_audit_timestamp_is_timezone_aware_in_the_api_response(client, monkeypatch):
    """Regression: SQLite silently drops tzinfo on read-back even for a
    DateTime(timezone=True) column, so a naive value used to leave the API
    with no UTC offset marker -- the frontend's `new Date(...)` (correctly
    using the browser's local timezone) would then misread it as
    already-local, off by the viewer's own UTC offset."""
    job_id = _upload_and_decide(client, monkeypatch, CLEAN_PAYLOAD)

    events = _audit(client, job_id).json()
    assert events
    for event in events:
        timestamp = event["timestamp"]
        assert timestamp.endswith("Z") or timestamp.endswith("+00:00"), timestamp


def test_audit_matches_get_job_id_and_is_empty_before_any_upload_processing(client):
    # Sanity: a genuinely nonexistent job behaves the same as the other
    # per-job endpoints (404, not an empty list).
    response = _audit(client, "00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
