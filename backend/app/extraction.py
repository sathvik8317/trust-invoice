"""Local invoice extraction: PyMuPDF reads the words and their positions,
a local Ollama model picks out the fields.

A value's confidence is not the model's opinion of itself: it is 1.0 when the
value is printed word for word in the PDF (and then boxed there), else 0.0,
which the Decision Engine routes to human review.

extract() returns {"output": {"data", "metadata", "pages"}}; flatten() turns
that into the flat rows that become `fields` rows. Boxes are in PDF points.

ponytail: text-layer PDFs only. Scanned invoices need OCR in _read_pages().
"""
import json
import re
from decimal import Decimal, InvalidOperation

import httpx
import pymupdf

from app import config
from app.extraction_schema import LINE_ITEM_SUBFIELDS, SCHEMA, TOP_LEVEL_SCALAR_FIELDS

PROMPT = (
    "Extract the invoice fields from the text below. Copy every value exactly as printed; "
    "do not reformat, calculate or guess. Use null for a field that is not on the invoice. tax_rate is the printed percentage: 20 for 20%, not 0.2.\n\n"
)


class ExtractionError(Exception):
    """Any failure reading the PDF or getting fields out of the model."""


async def extract(pdf_bytes: bytes, *, _transport: httpx.AsyncBaseTransport | None = None) -> dict:
    pages, words, text = _read_pages(pdf_bytes)
    if not words:
        raise ExtractionError("Extraction failed: the PDF has no text layer (scanned invoices are not supported).")
    data = await _ask_model(text, _transport)
    return {"output": {"data": data, "metadata": _ground(data, words), "pages": pages}}


def _read_pages(pdf_bytes: bytes):
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            pages = [{"width": page.rect.width, "height": page.rect.height} for page in doc]
            words = [(n, pymupdf.Rect(w[:4]), w[4]) for n, page in enumerate(doc) for w in page.get_text("words", sort=True)]
            text = "\n".join(page.get_text(sort=True) for page in doc)
    except Exception as exc:
        raise ExtractionError("Extraction failed: the PDF could not be read.") from exc
    return pages, words, text


async def _ask_model(text: str, transport) -> dict:
    body = {
        "model": config.OLLAMA_MODEL,
        "messages": [{"role": "user", "content": PROMPT + text}],
        "format": _require_all(SCHEMA),
        "stream": False,
        "options": {"temperature": 0},
    }
    try:
        async with httpx.AsyncClient(timeout=config.EXTRACTION_TIMEOUT_SECONDS, transport=transport) as client:
            response = await client.post(f"{config.OLLAMA_URL}/api/chat", json=body)
            response.raise_for_status()
    except httpx.ConnectError as exc:
        raise ExtractionError(f"Extraction failed: Ollama is not running at {config.OLLAMA_URL}.") from exc
    except httpx.TimeoutException as exc:
        raise ExtractionError("Extraction request timed out.") from exc
    except httpx.HTTPStatusError as exc:
        raise ExtractionError(
            f"Extraction failed: Ollama returned {exc.response.status_code} "
            f"(is the model '{config.OLLAMA_MODEL}' pulled?)."
        ) from exc
    except httpx.HTTPError as exc:
        raise ExtractionError(f"Extraction request failed: {exc}") from exc

    try:
        content = response.json()["message"]["content"]
        # 2160.0 -> 2160, so values read as printed.
        data = json.loads(content, parse_float=lambda s: int(float(s)) if float(s).is_integer() else float(s))
    except (ValueError, KeyError, TypeError) as exc:
        raise ExtractionError("Extraction failed: the model did not return valid JSON.") from exc
    if not isinstance(data, dict):
        raise ExtractionError("Extraction failed: the model did not return valid JSON for an invoice.")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    # A row with no numbers is a note printed among the items. Kept, it would
    # make the items-add-up-to-subtotal rule skip.
    data["line_items"] = [
        item for item in data.get("line_items") or []
        if any((item or {}).get(name) is not None for name in LINE_ITEM_SUBFIELDS if name != "description")
    ]
    return data


def _require_all(schema: dict) -> dict:
    """A small model skips whatever the schema marks optional, so ask for every
    field and let it answer null."""
    if schema["type"] == "object":
        properties = {name: _require_all(sub) for name, sub in schema["properties"].items()}
        return schema | {"properties": properties, "required": list(properties)}
    if schema["type"] == "array":
        return schema | {"items": _require_all(schema["items"])}
    return schema | {"type": [schema["type"], "null"]}


def _number(word: str) -> Decimal | None:
    try:
        return Decimal(re.sub(r"[(),%:$\u20ac\u00a3]", "", word))
    except InvalidOperation:
        return None


def _norm(word: str) -> str:
    return word.strip(":,;").casefold()


def _matches(value, words) -> list[list[int]]:
    """Every place `value` is printed, as lists of word indexes."""
    if isinstance(value, (int, float)):
        target = Decimal(str(value))
        return [[i] for i, (_, _, word) in enumerate(words) if _number(word) == target]
    target = [_norm(t) for t in str(value).split()]
    size = len(target)
    return [
        list(range(i, i + size))
        for i in range(len(words) - size + 1)
        if size and [_norm(w[2]) for w in words[i : i + size]] == target
    ]


def _box(run: list[int], words) -> dict:
    page = words[run[0]][0]
    rect = pymupdf.Rect(words[run[0]][1])
    for i in run[1:]:
        rect |= words[i][1]
    return {
        "confidence": 1.0,
        "bbox": {"x": rect.x0, "y": rect.y0, "width": rect.width, "height": rect.height},
        "pageIndex": page,
    }


NOT_FOUND = {"confidence": 0.0}


def _ground(data: dict, words) -> dict:
    """The same amount is often printed several times, so each match is
    claimed once: line items on their description's row (left to right), then
    totals from the bottom up."""
    used: set[int] = set()

    def claim(value, *, last=False, row=None):
        runs = [r for r in _matches(value, words) if not used.intersection(r)]
        if row is not None:
            page, rect = row
            runs = [r for r in runs if words[r[0]][0] == page and rect.y0 <= (words[r[0]][1].y0 + words[r[0]][1].y1) / 2 <= rect.y1]
        if not runs:
            return None
        run = runs[-1] if last else runs[0]
        used.update(run)
        return run

    items = []
    for item in data.get("line_items") or []:
        found, row = {}, None
        for name in LINE_ITEM_SUBFIELDS:  # description comes first
            if (item or {}).get(name) is None:
                continue
            run = claim(item[name], row=row) if name == "description" or row else None
            found[name] = _box(run, words) if run else NOT_FOUND
            if name == "description" and run:
                row = (words[run[0]][0], pymupdf.Rect(words[run[0]][1]))
        items.append(found)

    metadata: dict = {"line_items": items}
    bottom_up = ["total", "tax_amount", "tax_rate", "subtotal"]
    for name in bottom_up + [n for n in TOP_LEVEL_SCALAR_FIELDS if n not in bottom_up]:
        if data.get(name) is None:
            continue
        run = claim(data[name], last=name in bottom_up)
        metadata[name] = _box(run, words) if run else NOT_FOUND
    return metadata


def flatten(payload: dict) -> list[dict]:
    """Turns a raw extraction payload into flat field dicts: name, value,
    numeric_value, present, confidence, bbox, page_index.

    Never fabricates a missing value or confidence -- a field the model didn't
    return, or has no metadata, comes back with None in the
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
