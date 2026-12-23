"""Pydantic request/response models.

Read-only representations of the four tables, plus the request bodies for
the endpoints that exist so far. Request bodies for /finalize etc. are
built out when those endpoints land, not defined speculatively here.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    status: str


class FieldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    value: str | None
    numeric_value: float | None
    present: bool
    confidence: float | None
    bbox: dict | None
    source_bboxes: list[dict] | None
    page_index: int | None
    decision: str | None
    reason: str | None
    resolved: bool
    resolution_action: str | None
    resolved_value: str | None


class ValidationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_id: str
    severity: str
    result: str
    reason: str | None
    fields_touched: list[str]


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: str
    timestamp: datetime
    actor: str
    action: str
    field_name: str | None
    before_value: str | None
    after_value: str | None
    detail: str | None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    status: str
    error_message: str | None
    created_at: datetime
    finalized_at: datetime | None


class UploadResponse(BaseModel):
    job_id: str


class PageInfo(BaseModel):
    """Derived at read time from jobs.raw_extraction (output.pages[]) --
    not persisted separately. Lets the frontend scale a field's bbox
    against the actual page it came from, without hardcoding dimensions."""

    width: float
    height: float


class ResolveRequest(BaseModel):
    field_name: str
    action: Literal["confirm", "correct"]
    value: str | None = None


class TrustCheckSummary(BaseModel):
    """total_fields/extracted_fields are counted against the 13 top-level
    schema fields (CLAUDE.md Sec 12) -- a job with 3 line items still shows
    at most 13/13, never inflated by per-line-item rows. auto_approved/
    review/blocked are raw per-field-row counts, since individual line
    items can independently land in different states (CLAUDE.md's
    cross-field attribution decision). flagged_reasons is deduplicated,
    insertion-ordered."""

    total_fields: int
    extracted_fields: int
    auto_approved: int
    review: int
    blocked: int
    flagged_reasons: list[str] = []


class JobDetailOut(JobOut):
    """GET /api/jobs/{id}'s full shape -- see CLAUDE.md Sec 6 (frontend
    renders what this returns, never recomputes a decision locally)."""

    fields: list[FieldOut] = []
    validations: list[ValidationOut] = []
    trust_check: TrustCheckSummary
    pages: list[PageInfo] = []
