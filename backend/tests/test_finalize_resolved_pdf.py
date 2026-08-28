"""Tests for the resolved-PDF finalization step (app/pdf_resolve.py): the
signed PDF and structured JSON must reflect resolved/corrected values, not
the stale original ones -- see CLAUDE.md Sec 5's Signing section.

Uses real captured extraction fixtures and the real sample PDFs they were
captured from (never a hand-written fake payload, per CLAUDE.md Sec 10) --
pdf_resolve.py edits real page content, so a synthetic minimal PDF can't
exercise it meaningfully.
"""
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pymupdf
import pytest

from app import config, nutrient
from app.models import AuditLog, Job

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLES_DIR = Path(__file__).parent.parent.parent / "samples"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{name}_extraction.json").read_text(encoding="utf-8"))


def _load_sample_pdf(name: str) -> bytes:
    return (SAMPLES_DIR / f"{name}.pdf").read_bytes()


def _upload_and_decide(client, monkeypatch, payload: dict, pdf_bytes: bytes) -> str:
    monkeypatch.setattr(nutrient, "extract", AsyncMock(return_value=payload))
    job_id = client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    ).json()["job_id"]
    return job_id


def _resolve(client, job_id, field_name, action, value=None):
    body = {"field_name": field_name, "action": action}
    if value is not None:
        body["value"] = value
    return client.post(f"/api/jobs/{job_id}/resolve", json=body)


async def _identity_sign(pdf_bytes, **kwargs):
    """Stands in for the real /sign call -- returns exactly what it was
    given, so tests can assert the signed artifact's content came from the
    resolved PDF, not the original."""
    return pdf_bytes


def _page_text(pdf_bytes: bytes, page_index: int = 0) -> str:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return doc[page_index].get_text()
    finally:
        doc.close()


def _span_styles(pdf_bytes: bytes, text: str, page_index: int = 0) -> list[tuple[float, str]]:
    """(fontsize, font) for every span on the page whose text equals `text`."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        out = []
        for block in doc[page_index].get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip() == text:
                        out.append((round(span["size"], 2), span.get("font", "")))
        return out
    finally:
        doc.close()


def _artifact_bytes(client, job_id: str, attr: str) -> bytes | None:
    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        path = getattr(job, attr)
        if path is None:
            return None
        return (config.STORAGE_DIR / path).read_bytes()
    finally:
        session.close()


# --- Test A: math mismatch ---


def test_math_mismatch_signed_pdf_and_json_reflect_resolved_values(client, monkeypatch):
    payload = _load_fixture("sample_invoice_math_mismatch")
    pdf_bytes = _load_sample_pdf("sample_invoice_math_mismatch")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    _resolve(client, job_id, "subtotal", "correct", value="2450")
    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["subtotal"]["decision"] == "blocked"  # line items now reconcile, tax/total newly don't
    assert by_name["tax_amount"]["decision"] == "blocked"
    assert by_name["total"]["decision"] == "blocked"

    _resolve(client, job_id, "tax_amount", "correct", value="490")
    _resolve(client, job_id, "total", "correct", value="2940")

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["trust_check"]["blocked"] == 0
    assert job["trust_check"]["review"] == 0

    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=_identity_sign))
    response = client.post(f"/api/jobs/{job_id}/finalize")
    assert response.status_code == 200
    assert response.json()["status"] == "signed"

    original_text = _page_text(_artifact_bytes(client, job_id, "stored_path"))
    resolved_text = _page_text(_artifact_bytes(client, job_id, "resolved_path"))
    signed_text = _page_text(_artifact_bytes(client, job_id, "signed_path"))

    # Original PDF is untouched -- still shows the stale printed values.
    assert "2,400.00" in original_text
    assert "480.00" in original_text
    assert "2,880.00" in original_text

    # Resolved and signed PDFs show the corrected values instead.
    for text in (resolved_text, signed_text):
        assert "2450" in text
        assert "490" in text
        assert "2940" in text
        assert "2,400.00" not in text
        assert "2,880.00" not in text

    # JSON agrees with the signed PDF.
    invoice_json = client.get(f"/api/jobs/{job_id}/invoice.json").json()["invoice"]
    assert invoice_json["subtotal"] == 2450.0
    assert invoice_json["tax_amount"] == 490.0
    assert invoice_json["total"] == 2940.0

    # Audit trail records each correction's before/after.
    session = client.SessionLocal()
    try:
        corrections = {
            row.field_name: (row.before_value, row.after_value)
            for row in session.query(AuditLog).filter_by(job_id=job_id, action="correct")
        }
    finally:
        session.close()
    assert corrections["subtotal"] == ("2400", "2450")
    assert corrections["tax_amount"] == ("480", "490")
    assert corrections["total"] == ("2880", "2940")


def test_replacement_value_matches_the_original_font_size_and_weight(client, monkeypatch):
    """Regression: the replacement used to be drawn inside the redaction
    annotation, which PyMuPDF shrinks to fit -- a 10pt value came out ~7.5pt,
    visibly smaller than the rest of the row. It must now match the value it
    replaced exactly: same size, and same weight (the Total row is bold)."""
    payload = _load_fixture("sample_invoice_math_mismatch")
    pdf_bytes = _load_sample_pdf("sample_invoice_math_mismatch")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    _resolve(client, job_id, "subtotal", "correct", value="2450")
    _resolve(client, job_id, "tax_amount", "correct", value="490")
    _resolve(client, job_id, "total", "correct", value="2940")

    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=_identity_sign))
    assert client.post(f"/api/jobs/{job_id}/finalize").status_code == 200

    resolved = _artifact_bytes(client, job_id, "resolved_path")

    # Redaction splits each "<value> USD" span, leaving " USD" untouched at
    # the row's own size/weight -- a stable reference for what the value
    # drawn back in should match.
    usd = _span_styles(resolved, "USD")
    assert {size for size, _ in usd} == {10.0}  # every totals row is 10pt
    assert sum(1 for _, font in usd if "Bold" in font) == 1  # only Total is bold

    for value in ("2450", "490", "2940"):
        styles = _span_styles(resolved, value)
        assert styles, f"{value} not drawn in the resolved PDF"
        for size, _ in styles:
            assert size == 10.0, f"{value} drawn at {size}pt, expected 10pt"

    # The corrected Total keeps the row's bold weight; the others stay regular.
    assert all("Bold" in font for _, font in _span_styles(resolved, "2940"))
    assert all("Bold" not in font for _, font in _span_styles(resolved, "2450"))


# --- Test B: high-confidence-wrong (the struck-through line item) ---


def test_high_confidence_wrong_signed_pdf_reflects_final_values_without_duplication(client, monkeypatch):
    payload = _load_fixture("sample_invoice_high_confidence_wrong")
    pdf_bytes = _load_sample_pdf("sample_invoice_high_confidence_wrong")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    _resolve(client, job_id, "line_items[2].line_total", "correct", value="1850")
    _resolve(client, job_id, "line_items[2].unit_price", "correct", value="1850")

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["trust_check"]["blocked"] == 0

    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=_identity_sign))
    response = client.post(f"/api/jobs/{job_id}/finalize")
    assert response.status_code == 200

    original_text = _page_text(_artifact_bytes(client, job_id, "stored_path"))
    signed_text = _page_text(_artifact_bytes(client, job_id, "signed_path"))

    assert "5,400.00" in original_text  # original untouched
    assert "5,400.00" not in signed_text  # struck-through value is gone from the signed doc

    # The document's own pre-existing "1,850.00" annotation (already printed
    # below the struck-through value in the source PDF) is untouched, and
    # our two corrections (line_total, unit_price) each add exactly one
    # more occurrence -- never an uncontrolled pile-up, never fewer than
    # expected (which would mean a correction silently didn't apply).
    assert original_text.count("1,850.00") == signed_text.count("1,850.00")
    assert signed_text.count("1850") - original_text.count("1850") == 2  # our two corrections, each once


# --- Test C: untouched fields are not rewritten ---


def test_untouched_fields_remain_unchanged_in_resolved_and_signed_pdf(client, monkeypatch):
    payload = _load_fixture("sample_invoice_math_mismatch")
    pdf_bytes = _load_sample_pdf("sample_invoice_math_mismatch")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    original_invoice_number = payload["output"]["data"]["invoice_number"]
    original_seller = payload["output"]["data"]["seller"]

    _resolve(client, job_id, "subtotal", "correct", value="2450")
    _resolve(client, job_id, "tax_amount", "correct", value="490")
    _resolve(client, job_id, "total", "correct", value="2940")

    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=_identity_sign))
    client.post(f"/api/jobs/{job_id}/finalize")

    resolved_text = _page_text(_artifact_bytes(client, job_id, "resolved_path"))
    assert original_invoice_number in resolved_text
    assert original_seller in resolved_text

    # The untouched fields' own Field rows were never given a resolved_value.
    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["invoice_number"]["resolution_action"] is None
    assert by_name["seller"]["resolution_action"] is None


# --- Test D: editing an Auto-approved field ---


def test_editing_an_auto_approved_field_flows_into_resolved_and_signed_pdf(client, monkeypatch):
    payload = _load_fixture("sample_invoice_clean")
    pdf_bytes = _load_sample_pdf("sample_invoice_clean")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    job = client.get(f"/api/jobs/{job_id}").json()
    by_name = {f["name"]: f for f in job["fields"]}
    assert by_name["invoice_number"]["decision"] == "auto_approved"
    original_invoice_number = by_name["invoice_number"]["value"]

    response = _resolve(client, job_id, "invoice_number", "correct", value="INV-CORRECTED-001")
    assert response.status_code == 200
    field = next(f for f in response.json()["fields"] if f["name"] == "invoice_number")
    assert field["resolved_value"] == "INV-CORRECTED-001"
    assert field["resolution_action"] == "correct"
    assert field["decision"] == "auto_approved"  # revalidated, still fine on its own

    monkeypatch.setattr(nutrient, "sign", AsyncMock(side_effect=_identity_sign))
    finalize_response = client.post(f"/api/jobs/{job_id}/finalize")
    assert finalize_response.status_code == 200

    resolved_text = _page_text(_artifact_bytes(client, job_id, "resolved_path"))
    signed_text = _page_text(_artifact_bytes(client, job_id, "signed_path"))
    assert "INV-CORRECTED-001" in resolved_text
    assert "INV-CORRECTED-001" in signed_text
    assert original_invoice_number not in resolved_text


# --- Test E: a failed/still-flagged correction blocks finalize entirely ---


def test_finalize_blocked_by_unresolved_field_produces_no_resolved_or_signed_artifact(client, monkeypatch):
    payload = _load_fixture("sample_invoice_math_mismatch")
    pdf_bytes = _load_sample_pdf("sample_invoice_math_mismatch")
    job_id = _upload_and_decide(client, monkeypatch, payload, pdf_bytes)

    # Only subtotal corrected -- tax_amount/total are still blocked.
    _resolve(client, job_id, "subtotal", "correct", value="2450")
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["trust_check"]["blocked"] > 0

    sign_mock = AsyncMock(side_effect=_identity_sign)
    monkeypatch.setattr(nutrient, "sign", sign_mock)
    response = client.post(f"/api/jobs/{job_id}/finalize")

    assert response.status_code == 400
    sign_mock.assert_not_called()

    session = client.SessionLocal()
    try:
        job_row = session.get(Job, job_id)
        assert job_row.status == "decided"
        assert job_row.resolved_path is None
        assert job_row.signed_path is None
    finally:
        session.close()
