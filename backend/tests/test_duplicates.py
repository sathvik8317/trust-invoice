"""A repeat invoice goes to human review: same file, or same seller and
invoice number."""
import io
from unittest.mock import AsyncMock

from app import extraction


def _upload(client, monkeypatch, payload, content=b"%PDF-1.4 first"):
    monkeypatch.setattr(extraction, "extract", AsyncMock(return_value=payload))
    job_id = client.post(
        "/api/upload", files={"file": ("invoice.pdf", io.BytesIO(content), "application/pdf")}
    ).json()["job_id"]
    return client.get(f"/api/jobs/{job_id}").json()


def _number_field(job):
    return next(f for f in job["fields"] if f["name"] == "invoice_number")


def _rule(job):
    return next(v for v in job["validations"] if v["rule_id"] == "duplicate_invoice")


def test_first_upload_is_not_a_duplicate(client, monkeypatch, real_payload):
    job = _upload(client, monkeypatch, real_payload)

    assert _rule(job)["result"] == "passed"
    assert _number_field(job)["decision"] == "auto_approved"


def test_same_file_uploaded_twice_is_sent_to_review(client, monkeypatch, real_payload):
    _upload(client, monkeypatch, real_payload)

    second = _upload(client, monkeypatch, real_payload)

    assert _number_field(second)["decision"] == "review"
    assert "same file" in _number_field(second)["reason"]


def test_same_seller_and_number_in_a_different_file_is_sent_to_review(client, monkeypatch, real_payload):
    _upload(client, monkeypatch, real_payload)
    real_payload["output"]["data"]["seller"] = real_payload["output"]["data"]["seller"].upper()

    second = _upload(client, monkeypatch, real_payload, content=b"%PDF-1.4 rescanned")

    assert _number_field(second)["decision"] == "review"
    assert "seller and invoice number" in _number_field(second)["reason"]


def test_same_number_from_a_different_seller_is_not_a_duplicate(client, monkeypatch, real_payload):
    _upload(client, monkeypatch, real_payload)
    real_payload["output"]["data"]["seller"] = "Another Company"

    second = _upload(client, monkeypatch, real_payload, content=b"%PDF-1.4 other")

    assert _rule(second)["result"] == "passed"


def test_correcting_another_field_keeps_the_duplicate_flag(client, monkeypatch, real_payload):
    _upload(client, monkeypatch, real_payload)
    second = _upload(client, monkeypatch, real_payload)

    after = client.post(
        f"/api/jobs/{second['id']}/resolve", json={"field_name": "buyer", "action": "correct", "value": "Buyer Two"}
    ).json()

    assert _rule(after)["result"] == "failed"
    assert _number_field(after)["decision"] == "review"
