"""Local extraction: PyMuPDF words + a local Ollama model. The model is faked
with a mock transport; the PDF is the real sample invoice."""
import json
from pathlib import Path

import httpx
import pymupdf
import pytest

from app import extraction

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
FIXTURES = Path(__file__).parent / "fixtures"


def _model_answer(name="clean"):
    fixture = json.loads((FIXTURES / f"sample_invoice_{name}_extraction.json").read_text(encoding="utf-8"))
    return fixture["output"]["data"]


def _sample(name="clean") -> bytes:
    return (SAMPLES / f"sample_invoice_{name}.pdf").read_bytes()


def _transport(answer):
    content = answer if isinstance(answer, str) else json.dumps(answer)
    return httpx.MockTransport(lambda request: httpx.Response(200, json={"message": {"content": content}}))


async def _rows(answer, pdf=None):
    payload = await extraction.extract(pdf or _sample(), _transport=_transport(answer))
    return {r["name"]: r for r in extraction.flatten(payload)}


def _text_in(row, pdf):
    page = pymupdf.open(stream=pdf, filetype="pdf")[row["page_index"]]
    b = row["bbox"]
    return page.get_text("text", clip=pymupdf.Rect(b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"])).strip()


@pytest.mark.anyio
async def test_values_printed_in_the_pdf_get_full_confidence_and_a_box_over_them():
    rows = await _rows(_model_answer())

    assert all(r["confidence"] == 1.0 for r in rows.values())
    assert _text_in(rows["invoice_number"], _sample()) == "INV-2026-0819"
    assert _text_in(rows["seller"], _sample()) == "Nimbus Cloud Services SAS"
    assert _text_in(rows["total"], _sample()) == "2160.00"
    assert _text_in(rows["tax_rate"], _sample()) == "(20%):"


@pytest.mark.anyio
async def test_value_not_printed_in_the_pdf_gets_zero_confidence_and_no_box():
    answer = _model_answer() | {"total": 9999, "seller": "Nimbus Cloud Services Ltd"}

    rows = await _rows(answer)

    for name in ("total", "seller"):
        assert rows[name]["confidence"] == 0.0
        assert rows[name]["bbox"] is None


@pytest.mark.anyio
async def test_repeated_amounts_are_boxed_on_their_own_line_item_and_column():
    """1200.00 is printed twice on row 1 (unit price, line total)."""
    rows = await _rows(_model_answer())

    unit, total = rows["line_items[0].unit_price"]["bbox"], rows["line_items[0].line_total"]["bbox"]
    assert unit["x"] < total["x"]
    assert unit["y"] == total["y"]


@pytest.mark.anyio
async def test_value_the_model_left_out_is_not_present():
    answer = _model_answer()
    del answer["due_date"]

    rows = await _rows(answer)

    assert rows["due_date"]["present"] is False
    assert rows["due_date"]["confidence"] is None


@pytest.mark.anyio
async def test_pdf_without_a_text_layer_is_an_error():
    blank = pymupdf.open()
    blank.new_page()

    with pytest.raises(extraction.ExtractionError, match="no text"):
        await _rows(_model_answer(), pdf=blank.tobytes())


@pytest.mark.anyio
async def test_ollama_not_running_is_an_error_that_says_so():
    def refuse(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(extraction.ExtractionError, match="Ollama"):
        await extraction.extract(_sample(), _transport=httpx.MockTransport(refuse))


@pytest.mark.anyio
async def test_model_reply_that_is_not_json_is_an_error():
    with pytest.raises(extraction.ExtractionError, match="valid JSON"):
        await _rows("sorry, I cannot")


@pytest.mark.anyio
async def test_the_model_is_made_to_answer_every_field_with_null_allowed():
    """A small model constrained by a schema skips whatever is optional."""
    sent = {}

    def capture(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    await extraction.extract(_sample(), _transport=httpx.MockTransport(capture))

    schema = sent["format"]
    item = schema["properties"]["line_items"]["items"]
    for obj in (schema, item):
        assert set(obj["required"]) == set(obj["properties"])
    assert "null" in schema["properties"]["due_date"]["type"]
    assert "null" in item["properties"]["quantity"]["type"]


@pytest.mark.anyio
async def test_a_line_item_with_no_numbers_is_a_note_not_a_line_item():
    """Kept, it would switch off the line-items-add-up-to-subtotal rule."""
    answer = _model_answer()
    answer["line_items"].append({"description": "Revised per amended contract terms", "line_total": None})

    rows = await _rows(answer)

    assert "line_items[2].line_total" in rows
    assert "line_items[3].description" not in rows


@pytest.mark.anyio
async def test_whole_amounts_are_not_shown_with_a_trailing_zero():
    rows = await _rows(_model_answer() | {"total": 2160.0})

    assert rows["total"]["value"] == "2160"
