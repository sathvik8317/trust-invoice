import pytest

from app import extraction
from app.extraction_schema import TOP_LEVEL_SCALAR_FIELDS

# --- flatten() -- driven by the real captured Phase 0 payload ---


def test_flatten_covers_all_top_level_fields(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}

    for name in TOP_LEVEL_SCALAR_FIELDS:
        assert name in rows


def test_flatten_top_level_scalar_field(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}

    total = rows["total"]
    assert total["present"] is True
    assert total["value"] == "2160"
    assert total["numeric_value"] == 2160.0


def test_flatten_preserves_confidence(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}
    assert rows["total"]["confidence"] == pytest.approx(0.9696927825876808)


def test_flatten_preserves_bbox(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}
    assert rows["total"]["bbox"] == {"height": 22, "width": 99, "x": 1259, "y": 1135}


def test_flatten_line_items(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}

    assert rows["line_items[0].description"]["value"] == "Cloud hosting - August 2026"
    assert rows["line_items[0].quantity"]["numeric_value"] == 1.0
    assert rows["line_items[0].unit_price"]["numeric_value"] == 1200.0
    assert rows["line_items[0].line_total"]["numeric_value"] == 1200.0
    assert rows["line_items[1].description"]["value"] == "Support & maintenance"
    assert rows["line_items[2].line_total"]["numeric_value"] == 150.0


def test_flatten_line_item_rows_carry_their_own_confidence(real_payload):
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}
    assert rows["line_items[0].description"]["confidence"] == pytest.approx(0.95)
    assert rows["line_items[0].quantity"]["confidence"] == pytest.approx(0.9696927825876808)


def test_flatten_preserves_raw_tax_rate_unnormalized(real_payload):
    """A printed "20%" extracts as 20, not 0.20 -- normalization is
    tax_math's job in Phase 5, never the extraction layer's."""
    rows = {r["name"]: r for r in extraction.flatten(real_payload)}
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
    rows = {r["name"]: r for r in extraction.flatten(payload)}

    assert rows["total"]["present"] is False
    assert rows["total"]["value"] is None
    assert rows["total"]["numeric_value"] is None
    assert rows["total"]["confidence"] is None


def test_flatten_missing_metadata_preserves_value_with_null_confidence():
    """DWS returned a value but no metadata block for it -- preserve the
    value, never invent a confidence."""
    payload = {"output": {"data": {"total": 500}, "metadata": {}, "pages": []}}
    rows = {r["name"]: r for r in extraction.flatten(payload)}

    assert rows["total"]["present"] is True
    assert rows["total"]["value"] == "500"
    assert rows["total"]["confidence"] is None


def test_flatten_no_line_items_produces_no_line_item_rows():
    payload = {"output": {"data": {}, "metadata": {}, "pages": []}}
    rows = extraction.flatten(payload)
    assert not any(r["name"].startswith("line_items[") for r in rows)
