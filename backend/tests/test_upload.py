import io
from unittest.mock import AsyncMock

from app import config, extraction

MINIMAL_PDF = b"%PDF-1.4\n%mock pdf content for testing\n%%EOF"


def _upload(client, filename="invoice.pdf", content=MINIMAL_PDF, content_type="application/pdf"):
    return client.post(
        "/api/upload",
        files={"file": (filename, io.BytesIO(content), content_type)},
    )


def test_upload_valid_pdf_returns_job_id(client):
    response = _upload(client)

    assert response.status_code == 201
    job_id = response.json()["job_id"]
    assert len(job_id) == 36  # uuid4 string length


def test_upload_rejects_non_pdf(client):
    response = _upload(client, filename="notes.txt", content=b"just some text", content_type="text/plain")

    assert response.status_code == 415


def test_upload_rejects_pdf_extension_with_non_pdf_content(client):
    """The magic-byte check catches a renamed non-PDF file that an
    extension/content-type check alone would miss."""
    response = _upload(client, filename="fake.pdf", content=b"not really a pdf", content_type="application/pdf")

    assert response.status_code == 415


def test_upload_rejects_oversized_file(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_SIZE_BYTES", 10)

    response = _upload(client)

    assert response.status_code == 413


def test_upload_rejects_empty_file(client):
    response = _upload(client, content=b"")

    assert response.status_code == 400


def test_upload_stores_file_under_generated_uuid_not_original_name(client):
    response = _upload(client, filename="my secret invoice.pdf")
    job_id = response.json()["job_id"]

    stored_files = list(config.STORAGE_DIR.iterdir())
    assert len(stored_files) == 1
    assert stored_files[0].name == f"{job_id}.pdf"
    assert "secret" not in stored_files[0].name


def test_upload_creates_job_row_with_correct_identity(client, monkeypatch, real_payload):
    """Upload's own DB effects (id, filename), independent of whatever the
    background extraction pipeline later does to `status` -- see
    test_extraction_pipeline.py for status-transition coverage. Mocking
    extraction here keeps this test from depending on a real DWS call,
    since TestClient runs the background task synchronously before
    client.post() returns."""
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=real_payload))

    response = _upload(client)
    job_id = response.json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["id"] == job_id
    assert job["filename"] == "invoice.pdf"
    assert job["error_message"] is None
    assert job["status"] == "decided"  # extraction pipeline ran to completion, mocked-successful


def test_get_job_returns_forward_compatible_shape(client):
    """fields/validations/trust_check exist now, empty/zeroed, so Phase 4-6
    don't need to change this contract -- just populate it."""
    response = _upload(client)
    job_id = response.json()["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["fields"] == []
    assert job["validations"] == []
    assert job["trust_check"] == {
        "total_fields": 13,
        "extracted_fields": 0,
        "auto_approved": 0,
        "review": 0,
        "blocked": 0,
        "flagged_reasons": [],
    }


def test_get_job_unknown_id_returns_404(client):
    response = client.get("/api/jobs/does-not-exist")

    assert response.status_code == 404
    assert "detail" in response.json()


def test_get_job_file_streams_original_pdf(client):
    upload_response = _upload(client)
    job_id = upload_response.json()["job_id"]

    file_response = client.get(f"/api/jobs/{job_id}/file")

    assert file_response.status_code == 200
    assert file_response.headers["content-type"] == "application/pdf"
    assert file_response.content == MINIMAL_PDF


def test_get_job_file_unknown_job_returns_404(client):
    response = client.get("/api/jobs/does-not-exist/file")

    assert response.status_code == 404


def test_get_job_file_missing_stored_file_returns_404(client):
    upload_response = _upload(client)
    job_id = upload_response.json()["job_id"]
    (config.STORAGE_DIR / f"{job_id}.pdf").unlink()  # simulate the file having gone missing on disk

    response = client.get(f"/api/jobs/{job_id}/file")

    assert response.status_code == 404


def test_error_responses_never_include_filesystem_paths(client):
    response = client.get("/api/jobs/does-not-exist/file")

    body = response.text
    assert str(config.STORAGE_DIR) not in body
    assert "Traceback" not in body
