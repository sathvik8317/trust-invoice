import httpx
import pytest

from app import nutrient
from app.extraction_schema import TOP_LEVEL_SCALAR_FIELDS

# --- flatten() -- driven by the real captured Phase 0 payload ---


def test_flatten_covers_all_top_level_fields(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}

    for name in TOP_LEVEL_SCALAR_FIELDS:
        assert name in rows


def test_flatten_top_level_scalar_field(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}

    total = rows["total"]
    assert total["present"] is True
    assert total["value"] == "2160"
    assert total["numeric_value"] == 2160.0


def test_flatten_preserves_confidence(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}
    assert rows["total"]["confidence"] == pytest.approx(0.9696927825876808)


def test_flatten_preserves_bbox(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}
    assert rows["total"]["bbox"] == {"height": 22, "width": 99, "x": 1259, "y": 1135}


def test_flatten_line_items(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}

    assert rows["line_items[0].description"]["value"] == "Cloud hosting - August 2026"
    assert rows["line_items[0].quantity"]["numeric_value"] == 1.0
    assert rows["line_items[0].unit_price"]["numeric_value"] == 1200.0
    assert rows["line_items[0].line_total"]["numeric_value"] == 1200.0
    assert rows["line_items[1].description"]["value"] == "Support & maintenance"
    assert rows["line_items[2].line_total"]["numeric_value"] == 150.0


def test_flatten_line_item_rows_carry_their_own_confidence(real_payload):
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}
    assert rows["line_items[0].description"]["confidence"] == pytest.approx(0.95)
    assert rows["line_items[0].quantity"]["confidence"] == pytest.approx(0.9696927825876808)


def test_flatten_preserves_raw_tax_rate_unnormalized(real_payload):
    """A printed "20%" extracts as 20, not 0.20 -- normalization is
    tax_math's job in Phase 5, never the extraction layer's."""
    rows = {r["name"]: r for r in nutrient.flatten(real_payload)}
    assert rows["tax_rate"]["value"] == "20"
    assert rows["tax_rate"]["numeric_value"] == 20.0


def test_flatten_missing_field_marks_absent_not_fabricated():
    payload = {
        "output": {
            "data": {"invoice_number": "INV-1"},
            "metadata": {"invoice_number": {"confidence": 0.9}},
            "pages": [{"width": 100, "height": 100}],
        }
    }
    rows = {r["name"]: r for r in nutrient.flatten(payload)}

    assert rows["total"]["present"] is False
    assert rows["total"]["value"] is None
    assert rows["total"]["numeric_value"] is None
    assert rows["total"]["confidence"] is None


def test_flatten_missing_metadata_preserves_value_with_null_confidence():
    """DWS returned a value but no metadata block for it -- preserve the
    value, never invent a confidence."""
    payload = {"output": {"data": {"total": 500}, "metadata": {}, "pages": []}}
    rows = {r["name"]: r for r in nutrient.flatten(payload)}

    assert rows["total"]["present"] is True
    assert rows["total"]["value"] == "500"
    assert rows["total"]["confidence"] is None


def test_flatten_no_line_items_produces_no_line_item_rows():
    payload = {"output": {"data": {}, "metadata": {}, "pages": []}}
    rows = nutrient.flatten(payload)
    assert not any(r["name"].startswith("line_items[") for r in rows)


# --- extract() -- mocked transport, no live DWS calls ---


async def _extract_with_transport(transport):
    return await nutrient.extract(b"%PDF-1.4 fake", _transport=transport)


@pytest.mark.anyio
async def test_extract_raises_on_401():
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={"detail": "unauthorized"}))
    with pytest.raises(nutrient.ExtractionError, match="credentials"):
        await _extract_with_transport(transport)


@pytest.mark.anyio
async def test_extract_raises_on_server_error():
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="internal error"))
    with pytest.raises(nutrient.ExtractionError, match="500"):
        await _extract_with_transport(transport)


@pytest.mark.anyio
async def test_extract_raises_on_malformed_json():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"not json{{{"))
    with pytest.raises(nutrient.ExtractionError, match="valid JSON"):
        await _extract_with_transport(transport)


@pytest.mark.anyio
async def test_extract_raises_on_missing_output_envelope():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"unexpected": "shape"}))
    with pytest.raises(nutrient.ExtractionError, match="envelope"):
        await _extract_with_transport(transport)


@pytest.mark.anyio
async def test_extract_returns_full_payload_on_success(real_payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=real_payload))
    result = await _extract_with_transport(transport)
    assert result == real_payload


@pytest.mark.anyio
async def test_extract_never_leaks_the_api_key_in_error_messages():
    """A crude but real check: whatever DWS_EXTRACTION_API_KEY resolves to
    in this environment must never appear inside a raised error message."""
    from app import config

    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="internal error"))
    with pytest.raises(nutrient.ExtractionError) as exc_info:
        await _extract_with_transport(transport)

    if config.DWS_EXTRACTION_API_KEY:
        assert config.DWS_EXTRACTION_API_KEY not in str(exc_info.value)


# --- sign() -- mocked transport, no live DWS calls ---


async def _sign_with_transport(transport):
    return await nutrient.sign(b"%PDF-1.4 fake", _transport=transport)


@pytest.mark.anyio
async def test_sign_returns_signed_pdf_bytes_on_success():
    signed_bytes = b"%PDF-1.4 signed content"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=signed_bytes))
    result = await _sign_with_transport(transport)
    assert result == signed_bytes


@pytest.mark.anyio
async def test_sign_sends_confirmed_request_shape():
    captured = {}

    def handler(request: httpx.Request):
        captured["request"] = request
        return httpx.Response(200, content=b"%PDF-1.4 signed")

    transport = httpx.MockTransport(handler)
    await _sign_with_transport(transport)

    request = captured["request"]
    assert request.method == "POST"
    assert request.url == httpx.URL(nutrient.SIGN_ENDPOINT)
    assert request.headers["accept"] == "application/pdf"
    body = request.content.decode("utf-8", errors="replace")
    # Verified guidance from a Nutrient Solutions Engineer (Aug 25, 2026) --
    # CLAUDE.md Sec 5 -- for a non-zero-area, visible signature placement.
    assert '"signatureType": "cades"' in body
    assert '"cadesLevel": "b-lt"' in body
    assert '"flatten": true' in body
    assert '"pageIndex": 0' in body
    assert '"rect": [340, 40, 220, 90]' in body
    assert '"mode": "signatureAndDescription"' in body
    assert '"showSigner": true' in body
    assert '"showReason": true' in body
    assert '"showLocation": true' in body
    assert '"showSignDate": true' in body
    assert '"showWatermark": true' in body
    assert '"signerName": "TrustInvoice"' in body


@pytest.mark.anyio
@pytest.mark.parametrize("status", [401, 402, 408, 413, 422, 500])
async def test_sign_raises_signing_error_with_matching_status(status):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json={}))
    with pytest.raises(nutrient.SigningError) as exc_info:
        await _sign_with_transport(transport)
    assert exc_info.value.status_code == status


@pytest.mark.anyio
async def test_sign_400_uses_failing_paths_when_present():
    transport = httpx.MockTransport(lambda request: httpx.Response(400, json={"failingPaths": ["/appearance/mode"]}))
    with pytest.raises(nutrient.SigningError, match="appearance/mode"):
        await _sign_with_transport(transport)


@pytest.mark.anyio
async def test_sign_400_without_failing_paths_still_raises_with_status():
    transport = httpx.MockTransport(lambda request: httpx.Response(400, json={}))
    with pytest.raises(nutrient.SigningError) as exc_info:
        await _sign_with_transport(transport)
    assert exc_info.value.status_code == 400


@pytest.mark.anyio
async def test_sign_never_leaks_the_api_key_in_error_messages():
    from app import config

    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="internal error"))
    with pytest.raises(nutrient.SigningError) as exc_info:
        await _sign_with_transport(transport)

    if config.DWS_PROCESSOR_API_KEY:
        assert config.DWS_PROCESSOR_API_KEY not in str(exc_info.value)
