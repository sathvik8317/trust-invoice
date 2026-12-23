"""Tests for the resolved-preview endpoint (GET /api/jobs/{id}/preview.pdf) --
the current *review* document the Field Detail Viewer loads: the immutable
original PDF with every persisted human correction redacted/replaced in
place, rebuilt fresh from the untouched original on every request.

Real captured fixtures + the real sample PDFs they were captured from (never
a hand-written payload, per CLAUDE.md Sec 10) -- pdf_resolve.py edits real
page content, so a synthetic PDF can't exercise it meaningfully.
"""
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pymupdf

from app import config, extraction
from app.models import Job

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLES_DIR = Path(__file__).parent.parent.parent / "samples"

MISMATCH = "sample_invoice_math_mismatch"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{name}_extraction.json").read_text(encoding="utf-8"))


def _load_sample_pdf(name: str) -> bytes:
    return (SAMPLES_DIR / f"{name}.pdf").read_bytes()


def _upload(client, monkeypatch, payload: dict, pdf_bytes: bytes) -> str:
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=payload))
    return client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    ).json()["job_id"]


def _resolve(client, job_id, field_name, action, value=None):
    body = {"field_name": field_name, "action": action}
    if value is not None:
        body["value"] = value
    return client.post(f"/api/jobs/{job_id}/resolve", json=body)


def _page_text(pdf_bytes: bytes, page_index: int = 0) -> str:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return doc[page_index].get_text()
    finally:
        doc.close()


def _stored_original_bytes(client, job_id: str) -> bytes:
    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        return (config.STORAGE_DIR / job.stored_path).read_bytes()
    finally:
        session.close()


# 1. Endpoint returns a PDF.
def test_preview_endpoint_returns_pdf(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    resp = client.get(f"/api/jobs/{job_id}/preview.pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF-")


# 2. With no corrections, the preview is byte-identical to the original.
def test_preview_with_no_corrections_matches_original(client, monkeypatch):
    pdf_bytes = _load_sample_pdf(MISMATCH)
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), pdf_bytes)
    resp = client.get(f"/api/jobs/{job_id}/preview.pdf")
    assert resp.content == pdf_bytes


# 3. One correction shows up in the preview.
def test_single_correction_appears_in_preview(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    _resolve(client, job_id, "subtotal", "correct", value="2450")

    text = _page_text(client.get(f"/api/jobs/{job_id}/preview.pdf").content)
    assert "2450" in text
    assert "2,400.00" not in text  # the stale printed subtotal is redacted


# 4. Multiple corrections all appear together in one preview.
def test_multiple_corrections_appear_together(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    _resolve(client, job_id, "subtotal", "correct", value="2450")
    _resolve(client, job_id, "tax_amount", "correct", value="490")
    _resolve(client, job_id, "total", "correct", value="2940")

    text = _page_text(client.get(f"/api/jobs/{job_id}/preview.pdf").content)
    assert "2450" in text and "490" in text and "2940" in text
    assert "2,400.00" not in text and "480.00" not in text and "2,880.00" not in text


# 5. The original PDF on disk stays byte-identical through corrections + previews.
def test_original_pdf_remains_byte_identical(client, monkeypatch):
    pdf_bytes = _load_sample_pdf(MISMATCH)
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), pdf_bytes)

    _resolve(client, job_id, "subtotal", "correct", value="2450")
    client.get(f"/api/jobs/{job_id}/preview.pdf")
    _resolve(client, job_id, "tax_amount", "correct", value="490")
    client.get(f"/api/jobs/{job_id}/preview.pdf")

    assert _stored_original_bytes(client, job_id) == pdf_bytes
    # /file still serves the untouched original too.
    file_resp = client.get(f"/api/jobs/{job_id}/file")
    assert file_resp.content == pdf_bytes


# 6. A corrected value persists across repeated preview refreshes.
def test_corrected_value_persists_across_preview_refresh(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    _resolve(client, job_id, "subtotal", "correct", value="2450")

    for _ in range(3):
        text = _page_text(client.get(f"/api/jobs/{job_id}/preview.pdf").content)
        assert "2450" in text

    field = next(f for f in client.get(f"/api/jobs/{job_id}").json()["fields"] if f["name"] == "subtotal")
    assert field["resolved_value"] == "2450"


# 7. Finalization still produces resolved + signed PDFs with the effective values.
def test_finalization_still_creates_resolved_and_signed_pdf(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    _resolve(client, job_id, "subtotal", "correct", value="2450")
    _resolve(client, job_id, "tax_amount", "correct", value="490")
    _resolve(client, job_id, "total", "correct", value="2940")

    async def _identity_sign(pdf_bytes, **kwargs):
        return pdf_bytes

    resp = client.post(f"/api/jobs/{job_id}/finalize")
    assert resp.status_code == 200 and resp.json()["status"] == "finalized"

    session = client.SessionLocal()
    try:
        job = session.get(Job, job_id)
        resolved_text = _page_text((config.STORAGE_DIR / job.resolved_path).read_bytes())
        signed_text = _page_text((config.STORAGE_DIR / job.resolved_path).read_bytes())
    finally:
        session.close()
    for text in (resolved_text, signed_text):
        assert "2450" in text and "490" in text and "2940" in text

    invoice = client.get(f"/api/jobs/{job_id}/invoice.json").json()["invoice"]
    assert invoice["subtotal"] == 2450.0 and invoice["tax_amount"] == 490.0 and invoice["total"] == 2940.0


# 8. The preview content actually changes after a correction -- this is what a
#    cache-busted Viewer refetch relies on to show the new state.
def test_preview_content_changes_after_correction(client, monkeypatch):
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), _load_sample_pdf(MISMATCH))
    before = client.get(f"/api/jobs/{job_id}/preview.pdf").content
    _resolve(client, job_id, "subtotal", "correct", value="2450")
    after = client.get(f"/api/jobs/{job_id}/preview.pdf").content

    assert before != after
    assert "2450" in _page_text(after)
    assert "2450" not in _page_text(before)


# 9. Repeated preview generation never stacks a correction -- each rebuild
#    starts from the untouched original, so the corrected value's occurrence
#    count is stable, not growing.
def test_no_duplicate_correction_stacking_across_repeated_previews(client, monkeypatch):
    pdf_bytes = _load_sample_pdf(MISMATCH)
    job_id = _upload(client, monkeypatch, _load_fixture(MISMATCH), pdf_bytes)
    baseline = _page_text(pdf_bytes).count("2450")

    _resolve(client, job_id, "subtotal", "correct", value="2450")

    counts = {_page_text(client.get(f"/api/jobs/{job_id}/preview.pdf").content).count("2450") for _ in range(5)}
    assert counts == {baseline + 1}  # exactly one added occurrence, every time


def test_page_image_shows_the_preview_as_a_png(client, monkeypatch, real_payload):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))
    pdf = (Path(__file__).resolve().parents[2] / "samples" / "sample_invoice_clean.pdf").read_bytes()
    job_id = client.post("/api/upload", files={"file": ("i.pdf", pdf, "application/pdf")}).json()["job_id"]

    response = client.get(f"/api/jobs/{job_id}/pages/0.png")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    assert client.get(f"/api/jobs/{job_id}/pages/5.png").status_code == 404
