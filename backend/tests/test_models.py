import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AuditLog, Field, Job, Validation


def _make_job(db_session, **overrides):
    job = Job(
        id=str(uuid.uuid4()),
        filename="invoice.pdf",
        stored_path="/storage/invoice.pdf",
        status=overrides.pop("status", "uploaded"),
        **overrides,
    )
    db_session.add(job)
    db_session.commit()
    return job


def test_job_creation(db_session):
    job = _make_job(db_session)

    fetched = db_session.get(Job, job.id)
    assert fetched.filename == "invoice.pdf"
    assert fetched.status == "uploaded"
    assert fetched.created_at is not None
    assert fetched.error_message is None
    assert fetched.resolved_path is None


def test_field_creation_and_relationship(db_session):
    job = _make_job(db_session)
    field = Field(job_id=job.id, name="total", value="2160", numeric_value=2160.0, present=True, confidence=0.97)
    db_session.add(field)
    db_session.commit()

    db_session.refresh(job)
    assert len(job.fields) == 1
    assert job.fields[0].name == "total"
    assert field.job.id == job.id


def test_field_dotted_line_item_name(db_session):
    """Line items are flattened into fields rows, not a second table --
    CLAUDE.md Sec 16."""
    job = _make_job(db_session)
    field = Field(job_id=job.id, name="line_items[0].line_total", value="1200", numeric_value=1200.0, present=True)
    db_session.add(field)
    db_session.commit()

    assert db_session.query(Field).filter_by(name="line_items[0].line_total").one().job_id == job.id


def test_field_unique_name_per_job(db_session):
    job = _make_job(db_session)
    db_session.add(Field(job_id=job.id, name="total", present=True))
    db_session.commit()

    db_session.add(Field(job_id=job.id, name="total", present=True))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_validation_creation_with_fields_touched(db_session):
    job = _make_job(db_session)
    validation = Validation(
        job_id=job.id,
        rule_id="line_items_sum_subtotal",
        severity="hard",
        result="failed",
        reason="Total does not match line items",
        fields_touched=["subtotal", "line_items[0].line_total"],
    )
    db_session.add(validation)
    db_session.commit()

    fetched = db_session.query(Validation).filter_by(rule_id="line_items_sum_subtotal").one()
    assert fetched.result == "failed"
    assert fetched.fields_touched == ["subtotal", "line_items[0].line_total"]
    assert fetched.job.id == job.id


def test_validation_skipped_result_is_valid(db_session):
    job = _make_job(db_session)
    db_session.add(
        Validation(job_id=job.id, rule_id="tax_math", severity="hard", result="skipped", fields_touched=[])
    )
    db_session.commit()  # must not raise -- "skipped" is a real, allowed result


def test_fields_and_validations_cascade_delete_with_job(db_session):
    job = _make_job(db_session)
    db_session.add(Field(job_id=job.id, name="total", present=True))
    db_session.add(Validation(job_id=job.id, rule_id="total_math", severity="hard", result="passed", fields_touched=[]))
    db_session.commit()

    db_session.delete(job)
    db_session.commit()

    assert db_session.query(Field).count() == 0
    assert db_session.query(Validation).count() == 0


def test_audit_log_creation_and_relationship(db_session):
    job = _make_job(db_session)
    entry = AuditLog(job_id=job.id, actor="system", action="extracted", detail="13 fields extracted")
    db_session.add(entry)
    db_session.commit()

    db_session.refresh(job)
    assert len(job.audit_entries) == 1
    assert job.audit_entries[0].actor == "system"
    assert entry.timestamp is not None


def test_deleting_job_with_audit_entries_is_blocked(db_session):
    """The append-only guarantee: audit_log has no cascade, so a job with
    audit history can't be deleted out from under it -- the FK (enforced via
    PRAGMA foreign_keys=ON) raises instead of silently orphaning the rows."""
    job = _make_job(db_session)
    db_session.add(AuditLog(job_id=job.id, actor="system", action="extracted"))
    db_session.commit()

    db_session.delete(job)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_job_status_check_constraint_rejects_invalid_value(db_session):
    db_session.add(Job(id=str(uuid.uuid4()), filename="x.pdf", stored_path="/x.pdf", status="not-a-real-status"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_field_decision_check_constraint_rejects_invalid_value(db_session):
    job = _make_job(db_session)
    db_session.add(Field(job_id=job.id, name="total", present=True, decision="rejected"))
    with pytest.raises(IntegrityError):
        db_session.commit()
