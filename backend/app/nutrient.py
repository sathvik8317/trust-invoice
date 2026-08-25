"""The only module that talks to Nutrient DWS -- see CLAUDE.md Sec 5.

extract() calls the confirmed extraction endpoint and returns the full raw
response payload, unmodified. flatten() turns that payload into a list of
flat field dicts ready to become `fields` rows, per the confirmed
output.data / output.metadata / output.pages envelope (CLAUDE.md's Response
structure note, verified against a real captured payload in the Phase 0
spike -- backend/tests/fixtures/sample_invoice_clean_extraction.json).
"""
import json

import httpx

from app import config
from app.extraction_schema import INSTRUCTIONS, LINE_ITEM_SUBFIELDS, TOP_LEVEL_SCALAR_FIELDS

EXTRACTION_ENDPOINT = "https://api.nutrient.io/extraction/extract"
SIGN_ENDPOINT = "https://api.nutrient.io/sign"

# Verified guidance from a Nutrient Solutions Engineer (Aug 25, 2026) --
# CLAUDE.md Sec 5 -- for a non-zero-area, visible signature placement. Use
# verbatim: position.rect/pageIndex is the SE's own tested example, not
# something to adapt per-document without new verified guidance.
SIGN_DATA = {
    "signatureType": "cades",
    "cadesLevel": "b-lt",
    "flatten": True,
    "position": {
        "pageIndex": 0,
        "rect": [340, 40, 220, 90],
    },
    "appearance": {
        "mode": "signatureAndDescription",
        "contentType": "image/png",
        "showSigner": True,
        "showReason": True,
        "showLocation": True,
        "showSignDate": True,
        "showWatermark": True,
    },
    "signatureMetadata": {
        "signerName": "TrustInvoice",
        "signatureReason": "Document verified by TrustInvoice",
        "signatureLocation": "Automated verification",
    },
}


class ExtractionError(Exception):
    """Any failure calling or parsing the DWS extraction response."""


class SigningError(Exception):
    """Any failure calling the DWS /sign endpoint. status_code is the HTTP
    status this app should return to its own caller: the Nutrient status
    passed through for a real Nutrient response, or a gateway-style code
    (502/504) for a network-level failure that never reached Nutrient."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(message)


async def extract(pdf_bytes: bytes, *, _transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Calls POST /extraction/extract with the confirmed request shape.

    _transport exists only so tests can inject an httpx.MockTransport
    instead of hitting the network; normal callers never pass it.
    """
    headers = {"Authorization": f"Bearer {config.DWS_EXTRACTION_API_KEY}"}
    files = {"file": ("invoice.pdf", pdf_bytes, "application/pdf")}
    data = {"instructions": json.dumps(INSTRUCTIONS)}

    try:
        async with httpx.AsyncClient(timeout=config.EXTRACTION_TIMEOUT_SECONDS, transport=_transport) as client:
            async with client.stream(
                "POST", EXTRACTION_ENDPOINT, headers=headers, files=files, data=data
            ) as response:
                if response.status_code == 401:
                    raise ExtractionError("Extraction failed: invalid or missing DWS extraction credentials.")
                if response.status_code != 200:
                    body = await response.aread()
                    snippet = body[:300].decode("utf-8", errors="replace")
                    raise ExtractionError(f"Extraction request failed with status {response.status_code}: {snippet}")

                # Streamed: read incrementally rather than response.json() in
                # one call -- TRD Sec 5.1.
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
    except httpx.TimeoutException as exc:
        raise ExtractionError("Extraction request timed out.") from exc
    except httpx.RequestError as exc:
        raise ExtractionError(f"Extraction request failed: {exc}") from exc

    try:
        payload = json.loads(bytes(chunks))
    except json.JSONDecodeError as exc:
        raise ExtractionError("Extraction response was not valid JSON.") from exc

    output = payload.get("output")
    if not isinstance(output, dict) or "data" not in output or "metadata" not in output:
        raise ExtractionError("Extraction response is missing the expected output.data/output.metadata envelope.")

    return payload


async def sign(pdf_bytes: bytes, *, _transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    """Calls POST /sign with the confirmed request shape. Synchronous --
    returns the raw signed PDF binary on success, no job polling.

    _transport exists only so tests can inject an httpx.MockTransport
    instead of hitting the network; normal callers never pass it.
    """
    headers = {"Authorization": f"Bearer {config.DWS_PROCESSOR_API_KEY}", "Accept": "application/pdf"}
    files = {"file": ("invoice.pdf", pdf_bytes, "application/pdf")}
    data = {"data": json.dumps(SIGN_DATA)}

    try:
        async with httpx.AsyncClient(timeout=config.SIGN_TIMEOUT_SECONDS, transport=_transport) as client:
            response = await client.post(SIGN_ENDPOINT, headers=headers, files=files, data=data)
    except httpx.TimeoutException as exc:
        raise SigningError(504, "Signing request timed out.") from exc
    except httpx.RequestError as exc:
        raise SigningError(502, "Signing request failed to reach Nutrient.") from exc

    if response.status_code == 200:
        return response.content

    raise SigningError(response.status_code, _sign_error_message(response))


def _sign_error_message(response: httpx.Response) -> str:
    """Maps each confirmed /sign error status to a distinct, plain-language
    message -- CLAUDE.md Sec 5: never collapse these to one generic
    "signing failed". Never includes response body verbatim (could echo
    internal details); 400's failingPaths array is the one confirmed
    exception, since it's designed to be surfaced to the caller."""
    status = response.status_code
    if status == 400:
        try:
            body = response.json()
        except ValueError:
            body = {}
        failing_paths = body.get("failingPaths")
        if failing_paths:
            return f"Signing request was invalid: {', '.join(str(p) for p in failing_paths)}."
        return "Signing request was invalid."
    if status == 401:
        return "Signing failed: invalid or missing DWS processor credentials."
    if status == 402:
        return "Signing failed: the DWS account has insufficient credits."
    if status == 408:
        return "Signing request timed out."
    if status == 413:
        return "Signing failed: the document is too large to sign."
    if status == 422:
        return "Signing failed: the document could not be processed for signing."
    if status == 500:
        return "Signing failed: Nutrient encountered an internal error."
    return f"Signing failed with status {status}."


def flatten(payload: dict) -> list[dict]:
    """Turns a raw extraction payload into flat field dicts: name, value,
    numeric_value, present, confidence, bbox, page_index.

    Never fabricates a missing value or confidence -- a field DWS didn't
    return, or didn't attach metadata to, comes back with None in the
    corresponding slot rather than an invented default.
    """
    output = payload["output"]
    data = output.get("data") or {}
    metadata = output.get("metadata") or {}

    rows = [_flatten_field(name, data.get(name), metadata.get(name)) for name in TOP_LEVEL_SCALAR_FIELDS]

    line_items_data = data.get("line_items") or []
    line_items_metadata = metadata.get("line_items") or []

    for i, item_data in enumerate(line_items_data):
        item_metadata = line_items_metadata[i] if i < len(line_items_metadata) else {}
        for subfield in LINE_ITEM_SUBFIELDS:
            name = f"line_items[{i}].{subfield}"
            rows.append(
                _flatten_field(name, (item_data or {}).get(subfield), (item_metadata or {}).get(subfield))
            )

    return rows


def _flatten_field(name: str, raw_value, field_metadata: dict | None) -> dict:
    present = raw_value is not None
    is_numeric = isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool)
    field_metadata = field_metadata or {}

    return {
        "name": name,
        # Raw value preserved exactly -- e.g. tax_rate stays "20", never
        # normalized here. See CLAUDE.md Sec 9/Decision 7.
        "value": None if raw_value is None else str(raw_value),
        "numeric_value": float(raw_value) if is_numeric else None,
        "present": present,
        "confidence": field_metadata.get("confidence"),
        "bbox": field_metadata.get("bbox"),
        "source_bboxes": field_metadata.get("source_bboxes"),
        "page_index": field_metadata.get("pageIndex"),
    }
