"""Append-only audit log writer -- see CLAUDE.md Sec 3, requirement 10.

Every public function here inserts exactly one AuditLog row and returns it.
There is deliberately no update/delete helper: audit history is never
rewritten, only appended to (models.py's Job.audit_entries relationship has
no cascade, so the DB itself blocks silently orphaning these rows too).

Reusable by later phases: Phase 4 calls record_extraction, Phase 5 calls
record_validation, Phase 6 calls record_decision, Phase 10 calls
record_confirm/record_correction, Phase 11 calls record_finalization.
"""
from sqlalchemy.orm import Session

from app.models import AuditLog


def _append(
    db: Session,
    job_id: str,
    *,
    actor: str,
    action: str,
    field_name: str | None = None,
    before_value: str | None = None,
    after_value: str | None = None,
    detail: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        job_id=job_id,
        actor=actor,
        action=action,
        field_name=field_name,
        before_value=before_value,
        after_value=after_value,
        detail=detail,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def record_extraction(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """System event: extraction completed for this job."""
    return _append(db, job_id, actor="system", action="extracted", detail=detail)


def record_validation(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """System event: the validation rule engine ran for this job."""
    return _append(db, job_id, actor="system", action="validated", detail=detail)


def record_decision(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """System event: the Trust Decision Engine ran for this job."""
    return _append(db, job_id, actor="system", action="decided", detail=detail)


def record_confirm(db: Session, job_id: str, field_name: str, before_value: str | None) -> AuditLog:
    """Reviewer event: a flagged field was confirmed as-is."""
    return _append(
        db,
        job_id,
        actor="reviewer",
        action="confirm",
        field_name=field_name,
        before_value=before_value,
        after_value=before_value,
    )


def record_correction(
    db: Session, job_id: str, field_name: str, before_value: str | None, after_value: str | None
) -> AuditLog:
    """Reviewer event: a flagged field's value was corrected."""
    return _append(
        db,
        job_id,
        actor="reviewer",
        action="correct",
        field_name=field_name,
        before_value=before_value,
        after_value=after_value,
    )


def record_finalization_requested(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """Reviewer event: Finalize & Sign was requested, before the DWS call."""
    return _append(db, job_id, actor="reviewer", action="finalize_requested", detail=detail)


def record_finalization(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """System event: the document was signed/finalized successfully."""
    return _append(db, job_id, actor="system", action="finalized", detail=detail)


def record_finalization_failed(db: Session, job_id: str, detail: str | None = None) -> AuditLog:
    """System event: signing was attempted but failed -- the job is not
    marked signed and the original PDF is untouched."""
    return _append(db, job_id, actor="system", action="finalize_failed", detail=detail)
