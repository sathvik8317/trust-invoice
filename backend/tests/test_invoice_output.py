"""Tests for invoice_output.build() -- the structured invoice JSON,
CLAUDE.md Sec 5/9 (custom schema first; effective values, never the raw
extraction). A pure transformation over already-decided Field rows, so
these build Field objects directly against db_session rather than running a
full extraction pipeline.
"""
import uuid

from app import invoice_output
from app.models import Field, Job


def _make_job(db_session):
    job = Job(id=str(uuid.uuid4()), filename="invoice.pdf", stored_path="x.pdf", status="decided")
    db_session.add(job)
    db_session.commit()
    return job


def _add_field(db_session, job_id, name, value, **kwargs):
    field = Field(job_id=job_id, name=name, value=value, present=value is not None, **kwargs)
    db_session.add(field)
    db_session.commit()
    return field


def test_top_level_field_uses_raw_value_when_uncorrected(db_session):
    job = _make_job(db_session)
    _add_field(db_session, job.id, "invoice_number", "INV-1", decision="auto_approved", resolved=False)

    result = invoice_output.build(job, job.fields)
    assert result["invoice"]["invoice_number"] == "INV-1"


def test_numeric_schema_field_is_coerced_to_a_number(db_session):
    job = _make_job(db_session)
    _add_field(db_session, job.id, "total", "120", numeric_value=120.0, decision="auto_approved", resolved=False)

    result = invoice_output.build(job, job.fields)
    assert result["invoice"]["total"] == 120.0
    assert isinstance(result["invoice"]["total"], float)


def test_corrected_value_appears_in_output_not_the_raw_one(db_session):
    job = _make_job(db_session)
    _add_field(
        db_session,
        job.id,
        "total",
        "999",
        decision="auto_approved",
        resolved=True,
        resolution_action="correct",
        resolved_value="120",
    )

    result = invoice_output.build(job, job.fields)
    assert result["invoice"]["total"] == 120.0


def test_raw_extraction_on_job_is_never_modified(db_session):
    job = _make_job(db_session)
    job.raw_extraction = {"output": {"data": {"total": 999}}}
    db_session.commit()
    _add_field(
        db_session,
        job.id,
        "total",
        "999",
        decision="auto_approved",
        resolved=True,
        resolution_action="correct",
        resolved_value="120",
    )

    invoice_output.build(job, job.fields)

    db_session.refresh(job)
    assert job.raw_extraction == {"output": {"data": {"total": 999}}}


def test_output_contains_expected_top_level_keys(db_session):
    job = _make_job(db_session)
    result = invoice_output.build(job, job.fields)

    assert result["source_job_id"] == job.id
    assert "generated_at" in result
    assert "invoice" in result
    assert "line_items" in result["invoice"]
    assert "field_resolutions" in result


def test_line_items_use_resolved_values(db_session):
    job = _make_job(db_session)
    _add_field(db_session, job.id, "line_items[0].description", "Widget", decision="auto_approved")
    _add_field(
        db_session,
        job.id,
        "line_items[0].line_total",
        "5400",
        decision="auto_approved",
        resolved=True,
        resolution_action="correct",
        resolved_value="1850",
    )

    result = invoice_output.build(job, job.fields)
    item = result["invoice"]["line_items"][0]
    assert item["description"] == "Widget"
    assert item["line_total"] == 1850.0


def test_line_items_ordered_by_index_regardless_of_insertion_order(db_session):
    job = _make_job(db_session)
    _add_field(db_session, job.id, "line_items[1].description", "Second", decision="auto_approved")
    _add_field(db_session, job.id, "line_items[0].description", "First", decision="auto_approved")

    result = invoice_output.build(job, job.fields)
    descriptions = [item["description"] for item in result["invoice"]["line_items"]]
    assert descriptions == ["First", "Second"]


def test_missing_field_is_null_not_omitted(db_session):
    job = _make_job(db_session)
    result = invoice_output.build(job, job.fields)
    assert result["invoice"]["invoice_number"] is None
    assert "invoice_number" in result["invoice"]


def test_field_resolutions_include_flagged_and_corrected_fields_only(db_session):
    job = _make_job(db_session)
    _add_field(
        db_session,
        job.id,
        "seller_tax_id",
        "FR1234567",
        decision="blocked",
        resolved=False,
        reason="Seller tax ID format is invalid for France.",
    )
    _add_field(
        db_session,
        job.id,
        "total",
        "999",
        decision="auto_approved",
        resolved=True,
        resolution_action="correct",
        resolved_value="120",
    )
    _add_field(db_session, job.id, "buyer", "Acme", decision="auto_approved", resolved=False)

    result = invoice_output.build(job, job.fields)
    names = {r["field_name"] for r in result["field_resolutions"]}
    assert names == {"seller_tax_id", "total"}  # buyer was never flagged or resolved -- excluded


def test_field_resolutions_include_a_confirmed_override(db_session):
    """A Confirmed field passes its rule now (decision=auto_approved) but
    the fact that a human overrode it must still be reported, not silently
    folded into "never had an issue"."""
    job = _make_job(db_session)
    _add_field(
        db_session,
        job.id,
        "buyer_tax_id",
        "FR99988877766",
        decision="auto_approved",
        resolved=True,
        resolution_action="confirm",
        resolved_value="FR99988877766",
    )

    result = invoice_output.build(job, job.fields)
    names = {r["field_name"] for r in result["field_resolutions"]}
    assert "buyer_tax_id" in names
