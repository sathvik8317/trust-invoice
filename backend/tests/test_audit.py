import uuid

from app import audit
from app.models import AuditLog, Job


def _make_job(db_session):
    job = Job(id=str(uuid.uuid4()), filename="invoice.pdf", stored_path="/storage/invoice.pdf")
    db_session.add(job)
    db_session.commit()
    return job


def test_record_extraction(db_session):
    job = _make_job(db_session)
    entry = audit.record_extraction(db_session, job.id, detail="13 fields extracted")

    assert entry.actor == "system"
    assert entry.action == "extracted"
    assert entry.detail == "13 fields extracted"


def test_record_decision(db_session):
    job = _make_job(db_session)
    entry = audit.record_decision(db_session, job.id, detail="8 auto-approved, 3 review, 1 blocked")

    assert entry.actor == "system"
    assert entry.action == "decided"


def test_record_confirm(db_session):
    job = _make_job(db_session)
    entry = audit.record_confirm(db_session, job.id, field_name="buyer_tax_id", before_value="FR93XXXXXXXX")

    assert entry.actor == "reviewer"
    assert entry.action == "confirm"
    assert entry.field_name == "buyer_tax_id"
    assert entry.before_value == entry.after_value == "FR93XXXXXXXX"


def test_record_correction(db_session):
    job = _make_job(db_session)
    entry = audit.record_correction(
        db_session, job.id, field_name="total", before_value="7850", after_value="4300"
    )

    assert entry.actor == "reviewer"
    assert entry.action == "correct"
    assert entry.before_value == "7850"
    assert entry.after_value == "4300"


def test_record_finalization(db_session):
    job = _make_job(db_session)
    entry = audit.record_finalization(db_session, job.id, detail="finalized")

    assert entry.actor == "system"
    assert entry.action == "finalized"


def test_audit_entries_are_persisted_and_queryable(db_session):
    job = _make_job(db_session)
    audit.record_extraction(db_session, job.id)
    audit.record_decision(db_session, job.id)
    audit.record_confirm(db_session, job.id, field_name="total", before_value="2160")

    rows = db_session.query(AuditLog).filter_by(job_id=job.id).order_by(AuditLog.id).all()
    assert [r.action for r in rows] == ["extracted", "decided", "confirm"]


def test_audit_module_exposes_no_mutation_helpers():
    """Regression guard for the append-only requirement: nothing named
    update_* or delete_* should ever be added to this module."""
    public_names = [name for name in dir(audit) if not name.startswith("_")]
    assert not any("update" in name.lower() or "delete" in name.lower() for name in public_names)
