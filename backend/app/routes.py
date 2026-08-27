"""All HTTP endpoints beyond /health -- see CLAUDE.md Sec 4. Mounted under
/api in main.py.

Phase 4-9 wire upload -> background extraction -> flattened fields ->
validation -> decision -> job status, plus the reviewer resolve flow.
Phase 10 adds finalize -> sign -> signed artifact.
"""
import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import audit, config, decision, invoice_output, nutrient, pdf_resolve, schemas, validation
from app import db as db_module
from app.db import get_db
from app.models import AuditLog, Field, Job, Validation

router = APIRouter()

PDF_MAGIC = b"%PDF-"

# ponytail: process-local, never evicted -- fine at this app's single-worker
# demo scale (a handful of jobs per session). Serializes concurrent
# /finalize calls for the same job so two racing requests can't both pass
# the status check and both call nutrient.sign(). A multi-worker deployment
# would need a DB-level guard instead.
_finalize_locks: dict[str, asyncio.Lock] = {}


def _finalize_lock(job_id: str) -> asyncio.Lock:
    lock = _finalize_locks.get(job_id)
    if lock is None:
        lock = asyncio.Lock()
        _finalize_locks[job_id] = lock
    return lock


@router.post("/upload", response_model=schemas.UploadResponse, status_code=201)
async def upload_invoice(
    background_tasks: BackgroundTasks, file: UploadFile = File(...), db: Session = Depends(get_db)
):
    # Bounded read: never buffers more than the configured limit + 1 byte,
    # regardless of how large the actual upload is.
    contents = await file.read(config.MAX_UPLOAD_SIZE_BYTES + 1)

    if len(contents) > config.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {config.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB upload limit.",
        )
    if len(contents) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if not contents.startswith(PDF_MAGIC):
        # Checks actual file content, not the client-supplied (spoofable)
        # content_type or filename extension.
        raise HTTPException(status_code=415, detail="Only PDF files are accepted.")

    job_id = str(uuid.uuid4())
    stored_filename = f"{job_id}.pdf"
    (config.STORAGE_DIR / stored_filename).write_bytes(contents)

    job = Job(
        id=job_id,
        filename=file.filename or "invoice.pdf",
        stored_path=stored_filename,
        status="uploaded",
    )
    db.add(job)
    db.commit()

    background_tasks.add_task(_run_extraction_pipeline, job_id)

    return schemas.UploadResponse(job_id=job_id)


@router.get("/jobs/{job_id}", response_model=schemas.JobDetailOut)
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    return _build_job_detail(job)


@router.get("/jobs/{job_id}/file")
def get_job_file(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    # job.stored_path is always a UUID-derived filename we generated
    # ourselves in upload_invoice -- never taken from request input --
    # so this can't be steered outside STORAGE_DIR.
    stored_path: Path = config.STORAGE_DIR / job.stored_path
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Stored file not found.")

    return FileResponse(stored_path, media_type="application/pdf")


@router.get("/jobs/{job_id}/preview.pdf")
def get_job_preview(job_id: str, db: Session = Depends(get_db)):
    """The current *review* document: the immutable original PDF with every
    persisted human correction (resolved_value present and != the raw
    extracted value) redacted and replaced in place. Rebuilt fresh from the
    untouched original on every request -- never job.stored_path is
    modified, never the finalize-time job.resolved_path artifact is read.
    The Field Detail Viewer loads this instead of /file so it shows the
    effective document state after corrections, not the stale printed one.

    Cache-busting is the caller's job: the frontend appends a deterministic
    ?v=<correction-set> token so the browser refetches only when a
    correction actually changed.
    """
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    try:
        original_bytes = (config.STORAGE_DIR / job.stored_path).read_bytes()
    except OSError:
        raise HTTPException(status_code=404, detail="Stored file not found.")

    fields = db.query(Field).filter_by(job_id=job_id).all()
    # Same Correction list finalize builds, same pdf_resolve.build_resolved_pdf
    # engine -- no second PDF-editing path. With no corrections,
    # build_resolved_pdf returns the original bytes unchanged (byte-identical
    # to /file). Every call starts from `original_bytes`, so repeated
    # previews never stack edits.
    try:
        preview_bytes = pdf_resolve.build_resolved_pdf(original_bytes, _corrections_for_pdf(job, fields))
    except pdf_resolve.PdfResolveError:
        # Best-effort: the drawer already shows corrected values as text next
        # to this Viewer, so a failed redaction pass falls back to the
        # unmodified original rather than erroring the review screen.
        # ponytail: rebuilt per request, no caching -- fine at demo scale
        # (one page, a handful of corrections). Add an in-memory cache keyed
        # on the correction set if this ever gets hot.
        preview_bytes = original_bytes

    return Response(content=preview_bytes, media_type="application/pdf")


@router.post("/jobs/{job_id}/resolve", response_model=schemas.JobDetailOut)
def resolve_field(job_id: str, body: schemas.ResolveRequest, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    field = db.query(Field).filter_by(job_id=job_id, name=body.field_name).first()
    if field is None:
        raise HTTPException(status_code=404, detail="Field not found.")
    if field.decision is None:
        raise HTTPException(status_code=400, detail="This field does not require resolution.")
    # An Auto-approved field has nothing to force-approve (Confirm), but can
    # still be Edited (Correct) -- e.g. a human catches a value DWS/the
    # rules missed. Re-validation below decides the resulting state; editing
    # never approves a field purely because the request succeeded.
    if field.decision == decision.AUTO_APPROVED and body.action != "correct":
        raise HTTPException(status_code=400, detail="This field does not require resolution.")

    if body.action == "confirm":
        _apply_confirm(db, job_id, field)
    else:
        if not body.value or not body.value.strip():
            raise HTTPException(status_code=400, detail="A corrected value is required.")
        _apply_correction(db, job_id, field, body.value)

    db.refresh(job)
    return _build_job_detail(job)


def _apply_confirm(db: Session, job_id: str, field: Field):
    """Human says the field's current effective value -- a prior correction
    if one exists, otherwise the raw extraction -- is correct. Force-resolves
    even if a rule was too strict. No re-validation: overriding IS the
    point. Only ever touches the one confirmed field (App Flow Sec 8).

    A field that was already Corrected (but stayed flagged by a cross-field
    rule, e.g. a still-mismatched tax/total) keeps its corrected value here.
    Unconditionally resetting resolved_value to the raw extraction was a real
    bug: confirming such a field silently reverted a correction the human
    had already made."""
    already_corrected = field.resolution_action == "correct" and field.resolved_value is not None
    effective_value = field.resolved_value if already_corrected else field.value
    before_value = effective_value
    field.decision = decision.AUTO_APPROVED
    field.resolved = True
    if not already_corrected:
        field.resolution_action = "confirm"
        field.resolved_value = field.value
    field.reason = None
    db.commit()
    audit.record_confirm(db, job_id, field_name=field.name, before_value=before_value)


def _apply_correction(db: Session, job_id: str, field: Field, new_value: str):
    """Human provides a new value. Re-runs validation + decision for the
    WHOLE job using each field's current effective value (raw, or a prior
    correction if one exists) -- a correction can fix or fail a cross-field
    rule that touches other fields too (CLAUDE.md's cross-field attribution
    decision), not just the one being corrected. Already-resolved fields
    other than this one are left untouched (sticky: a later correction
    elsewhere must not silently undo an earlier human decision)."""
    before_value = field.value
    field.resolution_action = "correct"
    field.resolved_value = new_value
    db.commit()

    all_fields = db.query(Field).filter_by(job_id=job_id).all()
    fields_by_name = {f.name: _effective_field_data(f) for f in all_fields}
    results = validation.run(fields_by_name)

    db.query(Validation).filter_by(job_id=job_id).delete()
    for result in results:
        db.add(
            Validation(
                job_id=job_id,
                rule_id=result.rule_id,
                severity=result.severity,
                result=result.result,
                reason=result.reason,
                fields_touched=result.fields_touched,
            )
        )

    decisions = decision.decide(fields_by_name, results)
    field_objects = {f.name: f for f in all_fields}
    for field_name, field_decision in decisions.items():
        target = field_objects[field_name]
        if target.resolved and field_name != field.name:
            continue  # sticky -- don't undo a prior human resolution on another field
        target.decision = field_decision.decision
        target.reason = field_decision.reason
        target.resolved = field_decision.decision == decision.AUTO_APPROVED

    db.commit()
    audit.record_correction(db, job_id, field_name=field.name, before_value=before_value, after_value=new_value)


@router.post("/jobs/{job_id}/finalize", response_model=schemas.JobDetailOut)
async def finalize_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    async with _finalize_lock(job_id):
        # Re-read after acquiring: a concurrent request may have finished
        # (or failed) while this one was waiting for the lock.
        db.refresh(job)
        if job.status == "signed":
            raise HTTPException(status_code=400, detail="This job has already been signed.")
        if job.status != "decided":
            raise HTTPException(status_code=400, detail="This job is not ready to finalize yet.")

        fields = db.query(Field).filter_by(job_id=job_id).all()
        # Re-checked server-side regardless of what the frontend believes --
        # a stale UI must not be able to force a premature sign.
        unresolved = [f for f in fields if f.decision in (decision.REVIEW, decision.BLOCKED) and not f.resolved]
        if unresolved:
            raise HTTPException(status_code=400, detail="All flagged fields must be resolved before finalizing.")

        audit.record_finalization_requested(db, job_id, detail="Finalize & Sign requested.")

        try:
            original_bytes = (config.STORAGE_DIR / job.stored_path).read_bytes()
        except OSError:
            audit.record_finalization_failed(db, job_id, detail="The original document could not be read.")
            raise HTTPException(status_code=500, detail="The original document could not be read for signing.")

        # The original PDF (job.stored_path) is never modified -- this
        # builds a separate artifact with resolved corrections applied, so
        # the signed document reflects the effective, human-corrected
        # values rather than the stale printed/extracted ones.
        try:
            resolved_bytes = pdf_resolve.build_resolved_pdf(original_bytes, _corrections_for_pdf(job, fields))
        except pdf_resolve.PdfResolveError as exc:
            audit.record_finalization_failed(db, job_id, detail=f"Could not prepare the corrected document: {exc}")
            raise HTTPException(status_code=500, detail="Could not prepare the corrected document for signing.")

        resolved_filename = f"{job_id}_resolved.pdf"
        (config.STORAGE_DIR / resolved_filename).write_bytes(resolved_bytes)
        job.resolved_path = resolved_filename
        db.commit()

        try:
            signed_bytes = await nutrient.sign(resolved_bytes)
        except nutrient.SigningError as exc:
            audit.record_finalization_failed(db, job_id, detail=str(exc))
            raise HTTPException(status_code=exc.status_code, detail=str(exc))

        signed_filename = f"{job_id}_signed.pdf"
        (config.STORAGE_DIR / signed_filename).write_bytes(signed_bytes)

        job.signed_path = signed_filename
        job.status = "signed"
        job.signed_at = datetime.now(timezone.utc)
        db.commit()

        audit.record_finalization(db, job_id, detail="Document signed successfully.")
        db.refresh(job)
        return _build_job_detail(job)


@router.get("/jobs/{job_id}/signed")
def get_signed_file(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.signed_path:
        raise HTTPException(status_code=404, detail="This job has not been signed yet.")

    stored_path: Path = config.STORAGE_DIR / job.signed_path
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Signed file not found.")

    return FileResponse(stored_path, media_type="application/pdf")


@router.get("/jobs/{job_id}/invoice.json")
def get_invoice_json(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    return invoice_output.build(job, job.fields)


@router.get("/jobs/{job_id}/audit", response_model=list[schemas.AuditEventOut])
def get_job_audit(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    # Chronological order by timestamp, id as a tiebreaker for events
    # recorded in the same instant -- never relies on frontend insertion
    # order. AuditEventOut has no field for secrets or filesystem paths, so
    # nothing here needs redaction.
    return db.query(AuditLog).filter_by(job_id=job_id).order_by(AuditLog.timestamp, AuditLog.id).all()


def _corrections_for_pdf(job: Job, fields: list[Field]) -> list[pdf_resolve.Correction]:
    """Only fields a reviewer actually changed the visible value of --
    resolved_value present and different from the raw extraction. A
    Confirmed field has resolved_value == value (App Flow Sec 8: Confirm
    doesn't change anything, it force-approves the value as printed), so it
    correctly produces no PDF edit here -- CLAUDE.md's "do not rewrite every
    field unnecessarily." Uses only the already-stored bbox/source_bboxes/
    page_index/output.pages[] -- no new coordinate source."""
    pages = (job.raw_extraction or {}).get("output", {}).get("pages", [])
    corrections: list[pdf_resolve.Correction] = []
    for f in fields:
        if f.resolved_value is None or f.resolved_value == f.value:
            continue
        if f.page_index is None or f.page_index < 0 or f.page_index >= len(pages):
            continue
        bbox = f.bbox or (f.source_bboxes[0].get("bbox") if f.source_bboxes else None)
        if not bbox:
            continue
        page_dims = pages[f.page_index]
        if "width" not in page_dims or "height" not in page_dims:
            continue
        corrections.append(
            pdf_resolve.Correction(
                page_index=f.page_index,
                bbox=bbox,
                new_value=f.resolved_value,
                dws_page_width=page_dims["width"],
                dws_page_height=page_dims["height"],
                original_value=f.value,
            )
        )
    return corrections


def _effective_field_data(f: Field) -> dict:
    """The value validation/decision should treat as "current" for this
    field: a prior correction if one was made, otherwise the raw extracted
    value. A prior correction is used even if it didn't end up resolving
    the field -- it's still the human's best current understanding, and
    matters for cross-field rules touching other fields being corrected
    now."""
    if f.resolution_action == "correct" and f.resolved_value is not None:
        return {
            "value": f.resolved_value,
            "numeric_value": _try_parse_numeric(f.resolved_value),
            "present": True,
            "confidence": f.confidence,
        }
    return {"value": f.value, "numeric_value": f.numeric_value, "present": f.present, "confidence": f.confidence}


def _try_parse_numeric(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


async def _run_extraction_pipeline(job_id: str):
    """Runs after the upload response is sent. Opens its own DB session via
    db_module.SessionLocal directly (not the get_db dependency) -- the
    request-scoped session may already be torn down by the time a
    background task runs, and tests monkeypatch db_module.SessionLocal to
    observe what this writes."""
    session = db_module.SessionLocal()
    try:
        job = session.get(Job, job_id)
        if job is None:
            return

        try:
            job.status = "extracting"
            session.commit()
            audit.record_extraction(session, job_id, detail="Extraction started")

            pdf_bytes = (config.STORAGE_DIR / job.stored_path).read_bytes()
            payload = await nutrient.extract(pdf_bytes)
            job.raw_extraction = payload
            rows = nutrient.flatten(payload)
            field_objects: dict[str, Field] = {}
            for row in rows:
                field_obj = Field(job_id=job_id, **row)
                session.add(field_obj)
                field_objects[row["name"]] = field_obj
            session.commit()

            top_level_present = len({_top_level_name(r["name"]) for r in rows if r["present"]})
            audit.record_extraction(
                session,
                job_id,
                detail=f"Extraction completed: {top_level_present}/{config.TOTAL_SCHEMA_FIELDS} top-level fields extracted",
            )

            job.status = "validating"
            session.commit()

            fields_by_name = {row["name"]: row for row in rows}
            results = validation.run(fields_by_name)
            for result in results:
                session.add(
                    Validation(
                        job_id=job_id,
                        rule_id=result.rule_id,
                        severity=result.severity,
                        result=result.result,
                        reason=result.reason,
                        fields_touched=result.fields_touched,
                    )
                )
            session.commit()

            passed = sum(1 for r in results if r.result == "passed")
            failed = sum(1 for r in results if r.result == "failed")
            skipped = sum(1 for r in results if r.result == "skipped")
            audit.record_validation(
                session, job_id, detail=f"Validation completed: {passed} passed, {failed} failed, {skipped} skipped"
            )

            decisions = decision.decide(fields_by_name, results)
            for field_name, field_decision in decisions.items():
                field_objects[field_name].decision = field_decision.decision
                field_objects[field_name].reason = field_decision.reason
            session.commit()

            auto_approved_count = sum(1 for d in decisions.values() if d.decision == decision.AUTO_APPROVED)
            review_count = sum(1 for d in decisions.values() if d.decision == decision.REVIEW)
            blocked_count = sum(1 for d in decisions.values() if d.decision == decision.BLOCKED)
            audit.record_decision(
                session,
                job_id,
                detail=(
                    f"Decision completed: {auto_approved_count} auto-approved, "
                    f"{review_count} review, {blocked_count} blocked"
                ),
            )

            job.status = "decided"
            session.commit()
        except nutrient.ExtractionError as exc:
            session.rollback()
            job.status = "error"
            job.error_message = str(exc)
            session.commit()
            audit.record_extraction(session, job_id, detail=f"Extraction failed: {exc}")
        except OSError:
            session.rollback()
            job.status = "error"
            job.error_message = "Extraction failed: the stored file could not be read."
            session.commit()
            audit.record_extraction(session, job_id, detail="Extraction failed: stored file read error")
        except Exception:
            # Product requirement: never leave a job silently stuck --
            # CLAUDE.md Sec 2. Re-raised so it still surfaces in server logs.
            session.rollback()
            job.status = "error"
            job.error_message = "Extraction failed unexpectedly. See server logs for details."
            session.commit()
            audit.record_extraction(session, job_id, detail="Extraction failed: unexpected error")
            raise
    finally:
        session.close()


def _build_job_detail(job: Job) -> schemas.JobDetailOut:
    return schemas.JobDetailOut(
        id=job.id,
        filename=job.filename,
        status=job.status,
        error_message=job.error_message,
        created_at=job.created_at,
        signed_at=job.signed_at,
        fields=job.fields,
        validations=job.validations,
        trust_check=_trust_check_summary(job.fields),
        pages=_page_info(job.raw_extraction),
    )


def _page_info(raw_extraction: dict | None) -> list[schemas.PageInfo]:
    """Derived at read time from the already-stored raw extraction --
    output.pages[] (TRD Sec 5.1.3) -- rather than a new persisted column,
    since the data already exists and nothing else needs it."""
    if not raw_extraction:
        return []
    pages = raw_extraction.get("output", {}).get("pages", [])
    return [schemas.PageInfo(width=p["width"], height=p["height"]) for p in pages if "width" in p and "height" in p]


def _top_level_name(field_name: str) -> str:
    """"line_items[0].line_total" -> "line_items"; anything without "["
    returns unchanged. Groups dotted line-item rows back into the one
    top-level schema field they belong to, for coverage counting."""
    return field_name.split("[", 1)[0]


def _trust_check_summary(fields: list[Field]) -> schemas.TrustCheckSummary:
    # Coverage is against the 13 top-level schema fields (TRD Sec 5.1.2),
    # not the raw fields-row count -- a job with 3 line items has 12 extra
    # dotted rows, so counting rows directly would blow past the denominator.
    # auto_approved/review/blocked, by contrast, are raw per-row counts:
    # individual line items can land in different states independently
    # (CLAUDE.md's cross-field attribution decision), so collapsing them
    # under one "line_items" bucket wouldn't be coherent.
    present_top_level = {_top_level_name(f.name) for f in fields if f.present}

    flagged_reasons: list[str] = []
    for f in fields:
        if f.decision and f.decision != "auto_approved" and f.reason and f.reason not in flagged_reasons:
            flagged_reasons.append(f.reason)

    return schemas.TrustCheckSummary(
        total_fields=config.TOTAL_SCHEMA_FIELDS,
        extracted_fields=len(present_top_level),
        auto_approved=sum(1 for f in fields if f.decision == "auto_approved"),
        review=sum(1 for f in fields if f.decision == "review"),
        blocked=sum(1 for f in fields if f.decision == "blocked"),
        flagged_reasons=flagged_reasons,
    )
