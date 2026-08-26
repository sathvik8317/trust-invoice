"""SQLAlchemy models -- the four tables from CLAUDE.md Sec 16.

Line items are stored as `fields` rows with dotted names
(`line_items[0].line_total`), one uniform decision/resolution path, no
second table.

Cascade behavior: `fields` and `validations` are derived/regenerable
extraction output, so they cascade-delete with their job. `audit_log` does
not -- it has no cascade, and the FK it holds is left un-castellated
(RESTRICT by default), so deleting a job that has audit rows raises an
IntegrityError instead of silently discarding audit history. There is no
job-delete feature anywhere in this app, so this is a safety rail, not a
used code path.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db import Base


class UTCDateTime(TypeDecorator):
    """SQLite has no real tz-aware storage: SQLAlchemy's DateTime(timezone=True)
    writes a tz-aware value fine, but reads it back *naive*, dropping the
    UTC offset. Every value this app ever writes is UTC (`_utcnow` below),
    so a naive value read back is always UTC too -- this type re-attaches
    that offset on the way out. Without it, the API serializes timestamps
    with no offset marker, and the frontend's `new Date(...)` -- correctly
    using the browser's local timezone -- misreads the naive string as
    already-local, off by the viewer's UTC offset. Same underlying SQLite
    column/storage format either way; this is a read/write-boundary fix,
    not a real schema change."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


JOB_STATUSES = ("uploaded", "extracting", "validating", "decided", "signed", "error")
FIELD_DECISIONS = ("auto_approved", "review", "blocked")
RESOLUTION_ACTIONS = ("confirm", "correct")
VALIDATION_SEVERITIES = ("hard", "soft")
VALIDATION_RESULTS = ("passed", "failed", "skipped")
AUDIT_ACTORS = ("system", "reviewer")


def _utcnow():
    return datetime.now(timezone.utc)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (CheckConstraint(f"status IN {JOB_STATUSES}", name="ck_jobs_status"),)

    id = Column(String, primary_key=True)  # UUID string
    filename = Column(String, nullable=False)
    stored_path = Column(String, nullable=False)
    status = Column(String, nullable=False, default="uploaded")
    error_message = Column(String, nullable=True)
    raw_extraction = Column(JSON, nullable=True)
    # The original PDF (stored_path) with resolved human corrections
    # redacted/replaced in place -- built fresh from stored_path on every
    # finalize attempt, immediately before signing. stored_path itself is
    # never modified. See CLAUDE.md Sec 5's Signing section.
    resolved_path = Column(String, nullable=True)
    signed_path = Column(String, nullable=True)
    created_at = Column(UTCDateTime, nullable=False, default=_utcnow)
    signed_at = Column(UTCDateTime, nullable=True)

    fields = relationship("Field", back_populates="job", cascade="all, delete-orphan")
    validations = relationship("Validation", back_populates="job", cascade="all, delete-orphan")
    audit_entries = relationship("AuditLog", back_populates="job")  # no cascade -- see module docstring


class Field(Base):
    __tablename__ = "fields"
    __table_args__ = (
        UniqueConstraint("job_id", "name", name="uq_fields_job_id_name"),
        CheckConstraint(f"decision IS NULL OR decision IN {FIELD_DECISIONS}", name="ck_fields_decision"),
        CheckConstraint(
            f"resolution_action IS NULL OR resolution_action IN {RESOLUTION_ACTIONS}",
            name="ck_fields_resolution_action",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey("jobs.id"), nullable=False)
    name = Column(String, nullable=False)  # e.g. "total" or "line_items[0].line_total"
    value = Column(String, nullable=True)  # raw extracted value, preserved as-is -- see CLAUDE.md Decision 7
    numeric_value = Column(Float, nullable=True)
    present = Column(Boolean, nullable=False, default=False)
    confidence = Column(Float, nullable=True)  # 0-1 heuristic, never a probability -- CLAUDE.md Sec 5
    bbox = Column(JSON, nullable=True)  # {x, y, width, height}
    source_bboxes = Column(JSON, nullable=True)  # [{bbox, block_id, pageIndex, pageNumber}, ...]
    page_index = Column(Integer, nullable=True)
    decision = Column(String, nullable=True)
    reason = Column(String, nullable=True)
    resolved = Column(Boolean, nullable=False, default=False)
    resolution_action = Column(String, nullable=True)
    resolved_value = Column(String, nullable=True)

    job = relationship("Job", back_populates="fields")


class Validation(Base):
    __tablename__ = "validations"
    __table_args__ = (
        CheckConstraint(f"severity IN {VALIDATION_SEVERITIES}", name="ck_validations_severity"),
        CheckConstraint(f"result IN {VALIDATION_RESULTS}", name="ck_validations_result"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey("jobs.id"), nullable=False)
    rule_id = Column(String, nullable=False)
    severity = Column(String, nullable=False)
    result = Column(String, nullable=False)  # passed | failed | skipped -- "skipped" taints nothing
    reason = Column(String, nullable=True)
    fields_touched = Column(JSON, nullable=False, default=list)

    job = relationship("Job", back_populates="validations")


class AuditLog(Base):
    """Append-only. No update/delete helpers exist anywhere for this table --
    see app/audit.py, whose public API only ever inserts rows."""

    __tablename__ = "audit_log"
    __table_args__ = (CheckConstraint(f"actor IN {AUDIT_ACTORS}", name="ck_audit_log_actor"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey("jobs.id"), nullable=False)
    timestamp = Column(UTCDateTime, nullable=False, default=_utcnow)
    actor = Column(String, nullable=False)
    action = Column(String, nullable=False)
    field_name = Column(String, nullable=True)
    before_value = Column(String, nullable=True)
    after_value = Column(String, nullable=True)
    detail = Column(String, nullable=True)

    job = relationship("Job", back_populates="audit_entries")
