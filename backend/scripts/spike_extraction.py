"""Phase 0 spike: real call to Nutrient DWS Data Extraction API.

Verifies the confirmed request/response shape from TRD Sec 5.1 / CLAUDE.md Sec 5
against a real invoice PDF, and captures the raw response as a permanent test
fixture. This is a one-off verification script, not part of the app pipeline
(app/extraction_schema.py and app/nutrient.py are built in Phase 4).

Run: venv/Scripts/python.exe scripts/spike_extraction.py
"""
import json
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
import os

ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND = ROOT / "backend"
load_dotenv(BACKEND / ".env")

PDF_PATH = ROOT / "samples" / "sample_invoice_clean.pdf"
FIXTURE_PATH = BACKEND / "tests" / "fixtures" / "sample_invoice_clean_extraction.json"

API_KEY = os.environ.get("DWS_EXTRACTION_API_KEY", "")
ENDPOINT = "https://api.nutrient.io/extraction/extract"

# Exact schema from TRD Sec 5.1.2 / CLAUDE.md Sec 5, snake_case keys.
SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string", "description": "The unique invoice number or identifier."},
        "invoice_date": {"type": "string", "format": "date", "description": "The date the invoice was issued."},
        "due_date": {"type": "string", "format": "date", "description": "The date payment is due for the invoice."},
        "seller": {
            "type": "string",
            "description": "The company issuing/sending the invoice. Do not select the recipient/buyer even if both company names appear prominently on the page.",
        },
        "buyer": {
            "type": "string",
            "description": "The company receiving/being billed for the invoice. Do not select the sender/seller even if both company names appear prominently on the page.",
        },
        "seller_tax_id": {"type": "string", "description": "The seller's tax identification number, exactly as printed."},
        "buyer_tax_id": {"type": "string", "description": "The buyer's tax identification number, exactly as printed."},
        "line_items": {
            "type": "array",
            "description": "Each individual line item billed on the invoice.",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "What the line item is for."},
                    "quantity": {"type": "number", "description": "Quantity billed for this line item."},
                    "unit_price": {"type": "number", "description": "Price per unit for this line item."},
                    "line_total": {
                        "type": "number",
                        "description": "The line item's total as printed on the invoice (quantity x unit_price).",
                    },
                },
                "required": ["description"],
            },
        },
        "subtotal": {"type": "number", "description": "Sum of all line item totals before tax."},
        "tax_rate": {"type": "number", "description": "The tax rate applied, as printed."},
        "tax_amount": {"type": "number", "description": "The tax amount charged."},
        "total": {"type": "number", "description": "The final total amount due, including tax."},
        "currency": {"type": "string", "description": "Currency code for all monetary fields on this invoice, e.g. USD or EUR."},
    },
    "required": ["invoice_number", "invoice_date", "seller", "buyer", "total", "currency"],
}

INSTRUCTIONS = {
    "schema": SCHEMA,
    "parseConfig": {"mode": "agentic", "options": {"language": "auto"}},
    "options": {"includeCitations": True, "strict": True, "multimodal": True},
}


def main():
    if not API_KEY:
        print("ERROR: DWS_EXTRACTION_API_KEY is not set in backend/.env", file=sys.stderr)
        sys.exit(1)
    if not PDF_PATH.exists():
        print(f"ERROR: sample PDF not found at {PDF_PATH}", file=sys.stderr)
        sys.exit(1)

    headers = {"Authorization": f"Bearer {API_KEY}"}
    files = {"file": (PDF_PATH.name, PDF_PATH.read_bytes(), "application/pdf")}
    data = {"instructions": json.dumps(INSTRUCTIONS)}

    print(f"POST {ENDPOINT}")
    with httpx.Client(timeout=120.0) as client:
        with client.stream("POST", ENDPOINT, headers=headers, files=files, data=data) as resp:
            print(f"Status: {resp.status_code}")
            if resp.status_code != 200:
                body = resp.read()
                print(body.decode("utf-8", errors="replace"), file=sys.stderr)
                sys.exit(1)
            FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(FIXTURE_PATH, "wb") as f:
                for chunk in resp.iter_bytes():
                    f.write(chunk)

    print(f"Saved raw response to {FIXTURE_PATH}")

    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    metadata = payload.get("output", {}).get("metadata", {})
    pages = payload.get("output", {}).get("pages", [])

    print("\n--- Verification ---")
    print(f"Top-level output keys: {list(payload.get('output', {}).keys())}")
    print(f"Fields with metadata: {list(metadata.keys())}")
    print(f"Page count: {len(pages)}")
    if pages:
        print(f"Page 0 dimensions: width={pages[0].get('width')}, height={pages[0].get('height')}")

    checked = {"confidence": 0, "bbox": 0, "source_bboxes": 0}
    for field_name, meta in metadata.items():
        if isinstance(meta, dict):
            if "confidence" in meta:
                checked["confidence"] += 1
            if "bbox" in meta:
                checked["bbox"] += 1
            if "source_bboxes" in meta:
                checked["source_bboxes"] += 1
    print(f"Fields carrying confidence: {checked['confidence']}")
    print(f"Fields carrying bbox: {checked['bbox']}")
    print(f"Fields carrying source_bboxes: {checked['source_bboxes']}")

    total_conf = metadata.get("total", {}).get("confidence")
    print(f"\n'total' field confidence: {total_conf}")
    print(f"'total' extracted value: {payload.get('output', {}).get('total')}")


if __name__ == "__main__":
    main()
