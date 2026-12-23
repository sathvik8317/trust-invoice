import io
from unittest.mock import AsyncMock

import pytest

from app import extraction
from app.models import Job

MINIMAL_PDF = b"%PDF-1.4\n%mock pdf content for testing\n%%EOF"


def _upload(client):
    return client.post("/api/upload", files={"file": ("invoice.pdf", io.BytesIO(MINIMAL_PDF), "application/pdf")})


def test_successful_extraction_transitions_job_to_decided(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "decided"
    assert job["error_message"] is None


def test_successful_extraction_persists_flattened_fields(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    fields_by_name = {f["name"]: f for f in job["fields"]}
    assert fields_by_name["total"]["present"] is True
    assert fields_by_name["total"]["confidence"] == pytest.approx(0.9696927825876808)
    assert fields_by_name["line_items[0].description"]["value"] == "Cloud hosting - August 2026"
    assert fields_by_name["tax_rate"]["numeric_value"] == 20.0  # unnormalized, preserved raw


def test_successful_extraction_updates_coverage(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    trust_check = client.get(f"/api/jobs/{job_id}").json()["trust_check"]
    assert trust_check["total_fields"] == 13
    assert trust_check["extracted_fields"] == 13  # all 12 scalars + line_items as one group


def test_raw_extraction_is_persisted_unmodified(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job.raw_extraction == real_payload
    finally:
        session.close()


def test_failed_extraction_transitions_job_to_error(client, monkeypatch):
    async def failing_extract(pdf_bytes):
        raise extraction.ExtractionError("Extraction failed: invalid or missing DWS extraction credentials.")

    monkeypatch.setattr(extraction, "extract", failing_extract)

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "error"
    assert "credentials" in job["error_message"]
    assert job["fields"] == []


def test_failed_extraction_error_message_has_no_filesystem_path(client, monkeypatch):
    async def failing_extract(pdf_bytes):
        raise extraction.ExtractionError("Extraction request timed out.")

    monkeypatch.setattr(extraction, "extract", failing_extract)

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    from app import config

    assert str(config.STORAGE_DIR) not in job["error_message"]


def test_extraction_records_audit_events(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        actions = [row.action for row in session.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.id)]
        assert actions == ["extracted", "extracted", "validated", "decided"]
    finally:
        session.close()


def test_failure_before_extraction_even_starts_still_marks_job_error(client, monkeypatch):
    """Regression: the job's transition to 'extracting' and its opening
    audit event used to run outside the pipeline's try/except. If either
    raised (e.g. a transient DB error), the job was left stuck at
    'uploaded' forever instead of reaching a terminal 'error' status --
    CLAUDE.md Sec 2's 'never silently discard a document' requirement."""
    from app import audit as audit_module

    real_record_extraction = audit_module.record_extraction
    call_count = {"n": 0}

    def flaky_record_extraction(session, job_id, detail=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("simulated transient DB failure")
        return real_record_extraction(session, job_id, detail=detail)

    monkeypatch.setattr(audit_module, "record_extraction", flaky_record_extraction)

    with pytest.raises(RuntimeError):
        _upload(client)

    session = client.SessionLocal()
    try:
        jobs = session.query(Job).all()
        assert len(jobs) == 1
        assert jobs[0].status == "error"
    finally:
        session.close()


def test_failed_extraction_records_audit_event(client, monkeypatch):
    async def failing_extract(pdf_bytes):
        raise extraction.ExtractionError("Extraction request timed out.")

    monkeypatch.setattr(extraction, "extract", failing_extract)

    job_id = _upload(client).json()["job_id"]

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        rows = session.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.id).all()
        assert [r.action for r in rows] == ["extracted", "extracted"]  # never reaches "validated"
        assert "failed" in rows[-1].detail
    finally:
        session.close()


# --- Phase 5: validation persistence ---


def test_validation_results_are_persisted_for_all_eight_rules(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "decided"
    assert len(job["validations"]) > 0

    rule_ids = {v["rule_id"] for v in job["validations"]}
    assert rule_ids == {
        "line_items_sum_subtotal",
        "line_item_math",
        "tax_math",
        "total_math",
        "tax_id_format",
        "required_fields_present",
        "date_sane",
        "duplicate_invoice",
    }


def test_clean_invoice_validation_results_are_all_passed(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    results = {v["result"] for v in job["validations"]}
    assert results == {"passed"}  # every field present on the clean sample -- nothing skips or fails


def test_validation_records_audit_event(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        rows = session.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.id).all()
        validated_row = next(r for r in rows if r.action == "validated")
        assert "passed" in validated_row.detail
    finally:
        session.close()


def test_validation_pipeline_persists_failed_skipped_and_passed_results(client, monkeypatch):
    """A deliberately inconsistent, minimal synthetic payload -- not a
    stand-in for a real DWS capture, just enough shape to drive the pipeline
    end to end through the failed/skipped/passed persistence paths."""
    broken_payload = {
        "output": {
            "data": {
                "invoice_number": "INV-BROKEN",
                "invoice_date": "2026-08-15",
                "seller": "Seller Co",
                "buyer": "Buyer Co",
                "subtotal": 100,
                "tax_amount": 20,
                "total": 999,  # should be 120 -- total_math fails
                "currency": "USD",
            },
            "metadata": {
                "invoice_number": {"confidence": 0.9},
                "total": {"confidence": 0.9},
            },
            "pages": [{"width": 100, "height": 100}],
        }
    }
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=broken_payload))

    job_id = _upload(client).json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()

    by_rule = {}
    for v in job["validations"]:
        by_rule.setdefault(v["rule_id"], []).append(v["result"])

    assert by_rule["total_math"] == ["failed"]
    assert by_rule["tax_math"] == ["skipped"]  # tax_rate missing
    assert by_rule["line_items_sum_subtotal"] == ["skipped"]  # no line items
    assert by_rule["required_fields_present"] == ["passed"]
    assert by_rule["date_sane"] == ["passed"]
    assert by_rule["tax_id_format"] == ["skipped", "skipped"]  # seller/buyer tax ID both absent
    assert by_rule["line_item_math"] == ["skipped"]  # no line items -> one explicit skip row

    total_math_row = next(v for v in job["validations"] if v["rule_id"] == "total_math")
    assert total_math_row["reason"] == "Invoice total does not match subtotal plus tax."
    assert set(total_math_row["fields_touched"]) == {"subtotal", "tax_amount", "total"}


# --- Phase 6: decision persistence ---


def test_clean_invoice_all_fields_auto_approved(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()

    assert job["status"] == "decided"
    for f in job["fields"]:
        assert f["decision"] == "auto_approved", f"{f['name']}: {f['reason']}"
        assert f["reason"] is None
        assert f["resolved"] is False
        assert f["resolution_action"] is None
        assert f["resolved_value"] is None

    trust_check = job["trust_check"]
    assert trust_check["total_fields"] == 13
    assert trust_check["blocked"] == 0
    assert trust_check["review"] == 0
    assert trust_check["auto_approved"] == len(job["fields"])
    assert trust_check["flagged_reasons"] == []


def test_decision_audit_event_recorded(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    job_id = _upload(client).json()["job_id"]

    from app.models import AuditLog

    session = client.SessionLocal()
    try:
        rows = session.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.id).all()
        assert [r.action for r in rows] == ["extracted", "extracted", "validated", "decided"]
        decided_row = rows[-1]
        assert "auto-approved" in decided_row.detail
    finally:
        session.close()


def test_broken_invoice_pipeline_blocks_touched_fields_despite_high_confidence(client, monkeypatch):
    """Reuses the Phase 5 synthetic broken payload (total_math fails), now
    with high-confidence metadata attached, to prove the decision stage
    actually blocks the touched fields end to end -- not just in isolated
    unit tests -- matching the TRD Sec 13 pattern."""
    broken_payload = {
        "output": {
            "data": {
                "invoice_number": "INV-BROKEN",
                "invoice_date": "2026-08-15",
                "seller": "Seller Co",
                "buyer": "Buyer Co",
                "subtotal": 100,
                "tax_amount": 20,
                "total": 999,  # should be 120 -- total_math fails
                "currency": "USD",
            },
            "metadata": {
                "invoice_number": {"confidence": 0.95},
                "subtotal": {"confidence": 0.95},
                "tax_amount": {"confidence": 0.95},
                "total": {"confidence": 0.95},  # high confidence, still wrong
            },
            "pages": [{"width": 100, "height": 100}],
        }
    }
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=broken_payload))

    job_id = _upload(client).json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()

    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["total"]["decision"] == "blocked"
    assert by_name["subtotal"]["decision"] == "blocked"
    assert by_name["tax_amount"]["decision"] == "blocked"
    assert by_name["total"]["reason"] == "Invoice total does not match subtotal plus tax."

    assert job["trust_check"]["blocked"] == 3
    assert "Invoice total does not match subtotal plus tax." in job["trust_check"]["flagged_reasons"]
