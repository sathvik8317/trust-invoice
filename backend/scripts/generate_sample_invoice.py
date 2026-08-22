"""Dev-only tool: generates synthetic but internally-consistent invoice PDFs
for the sample set (backend/tests/fixtures/ captures the real DWS responses
separately -- this script only produces the PDF inputs). Not a project
dependency (reportlab is not in requirements.txt).

Run: venv/Scripts/python.exe scripts/generate_sample_invoice.py [name]
  name omitted -> generates every fixture that doesn't already exist.
  name one of: clean, high_confidence_wrong, math_mismatch, invalid_tax_id, missing_field
"""
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent / "samples"

# --- clean (Phase 0 -- untouched, kept only for reference/regeneration) ---

OUT_PATH = SAMPLES_DIR / "sample_invoice_clean.pdf"

LINE_ITEMS = [
    ("Cloud hosting - August 2026", 1, 1200.00),
    ("Support & maintenance", 10, 45.00),
    ("Data backup service", 2, 75.00),
]
SUBTOTAL = sum(qty * price for _, qty, price in LINE_ITEMS)
TAX_RATE = 0.20
TAX_AMOUNT = round(SUBTOTAL * TAX_RATE, 2)
TOTAL = round(SUBTOTAL + TAX_AMOUNT, 2)


def build():
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(OUT_PATH), pagesize=A4)
    width, height = A4
    y = height - 30 * mm

    c.setFont("Helvetica-Bold", 18)
    c.drawString(20 * mm, y, "INVOICE")
    y -= 12 * mm

    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, "Invoice Number: INV-2026-0819")
    y -= 6 * mm
    c.drawString(20 * mm, y, "Invoice Date: 2026-08-15")
    y -= 6 * mm
    c.drawString(20 * mm, y, "Due Date: 2026-09-15")
    y -= 10 * mm

    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, y, "Seller")
    c.drawString(110 * mm, y, "Buyer")
    y -= 6 * mm
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, "Nimbus Cloud Services SAS")
    c.drawString(110 * mm, y, "Atlas Retail Group Ltd")
    y -= 6 * mm
    c.drawString(20 * mm, y, "Tax ID: FR12345678901")
    c.drawString(110 * mm, y, "Tax ID: FR98765432109")
    y -= 14 * mm

    c.setFont("Helvetica-Bold", 10)
    c.drawString(20 * mm, y, "Description")
    c.drawString(110 * mm, y, "Qty")
    c.drawString(130 * mm, y, "Unit Price")
    c.drawString(160 * mm, y, "Line Total")
    y -= 5 * mm
    c.line(20 * mm, y, 190 * mm, y)
    y -= 6 * mm

    c.setFont("Helvetica", 10)
    for desc, qty, price in LINE_ITEMS:
        c.drawString(20 * mm, y, desc)
        c.drawString(110 * mm, y, str(qty))
        c.drawString(130 * mm, y, f"{price:.2f} EUR")
        c.drawString(160 * mm, y, f"{qty * price:.2f} EUR")
        y -= 7 * mm

    y -= 4 * mm
    c.line(120 * mm, y, 190 * mm, y)
    y -= 7 * mm
    c.drawString(130 * mm, y, "Subtotal:")
    c.drawString(160 * mm, y, f"{SUBTOTAL:.2f} EUR")
    y -= 7 * mm
    c.drawString(130 * mm, y, f"Tax ({TAX_RATE * 100:.0f}%):")
    c.drawString(160 * mm, y, f"{TAX_AMOUNT:.2f} EUR")
    y -= 7 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(130 * mm, y, "Total:")
    c.drawString(160 * mm, y, f"{TOTAL:.2f} EUR")

    c.showPage()
    c.save()
    print(f"Wrote {OUT_PATH} (subtotal={SUBTOTAL}, tax={TAX_AMOUNT}, total={TOTAL})")


# --- Phase 7: shared layout helper for the broken/edge-case fixtures ---


def _draw_header(c, y, invoice_number, invoice_date, due_date):
    c.setFont("Helvetica-Bold", 18)
    c.drawString(20 * mm, y, "INVOICE")
    y -= 12 * mm

    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, f"Invoice Number: {invoice_number}")
    y -= 6 * mm
    if invoice_date is not None:
        c.drawString(20 * mm, y, f"Invoice Date: {invoice_date}")
        y -= 6 * mm
    if due_date is not None:
        c.drawString(20 * mm, y, f"Due Date: {due_date}")
        y -= 6 * mm
    return y - 4 * mm


def _draw_parties(c, y, seller, seller_tax_id, buyer, buyer_tax_id):
    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, y, "Seller")
    c.drawString(110 * mm, y, "Buyer")
    y -= 6 * mm
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, seller)
    c.drawString(110 * mm, y, buyer)
    y -= 6 * mm
    c.drawString(20 * mm, y, f"Tax ID: {seller_tax_id}")
    c.drawString(110 * mm, y, f"Tax ID: {buyer_tax_id}")
    return y - 14 * mm


def _draw_table_header(c, y):
    c.setFont("Helvetica-Bold", 10)
    c.drawString(20 * mm, y, "Description")
    c.drawString(110 * mm, y, "Qty")
    c.drawString(130 * mm, y, "Unit Price")
    c.drawString(160 * mm, y, "Line Total")
    y -= 5 * mm
    c.line(20 * mm, y, 190 * mm, y)
    return y - 6 * mm


def _draw_line_item(c, y, description, quantity, unit_price, line_total, currency, note=None):
    """A normal (non-corrected) line item row."""
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, description)
    c.drawString(110 * mm, y, str(quantity))
    c.drawString(130 * mm, y, f"{unit_price:,.2f} {currency}")
    c.drawString(160 * mm, y, f"{line_total:,.2f} {currency}")
    y -= 7 * mm
    if note:
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(20 * mm, y, note)
        y -= 6 * mm
    return y


def _draw_corrected_line_item(
    c, y, description, quantity, struck_unit_price, struck_line_total, corrected_unit_price, corrected_line_total,
    currency, note,
):
    """A line item whose original price was struck through and hand-
    corrected -- the visual ambiguity behind the TRD Sec 13 case. The struck
    value is drawn with a line through it; the corrected value is drawn
    just below it in the same cell."""
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y, description)
    c.drawString(110 * mm, y, str(quantity))

    struck_price_text = f"{struck_unit_price:,.2f} {currency}"
    struck_total_text = f"{struck_line_total:,.2f} {currency}"
    c.drawString(130 * mm, y, struck_price_text)
    c.drawString(160 * mm, y, struck_total_text)
    price_width = c.stringWidth(struck_price_text, "Helvetica", 10)
    total_width = c.stringWidth(struck_total_text, "Helvetica", 10)
    strike_y = y + 3
    c.setLineWidth(0.8)
    c.line(130 * mm, strike_y, 130 * mm + price_width, strike_y)
    c.line(160 * mm, strike_y, 160 * mm + total_width, strike_y)

    y -= 6 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(130 * mm, y, f"{corrected_unit_price:,.2f} {currency}")
    c.drawString(160 * mm, y, f"{corrected_line_total:,.2f} {currency}")
    y -= 6 * mm

    c.setFont("Helvetica-Oblique", 8)
    c.drawString(20 * mm, y, note)
    return y - 6 * mm


def _draw_totals(c, y, subtotal, tax_rate, tax_amount, total, currency):
    y -= 4 * mm
    c.line(120 * mm, y, 190 * mm, y)
    y -= 7 * mm
    c.setFont("Helvetica", 10)
    c.drawString(130 * mm, y, "Subtotal:")
    c.drawString(160 * mm, y, f"{subtotal:,.2f} {currency}")
    y -= 7 * mm
    c.drawString(130 * mm, y, f"Tax ({tax_rate * 100:.0f}%):")
    c.drawString(160 * mm, y, f"{tax_amount:,.2f} {currency}")
    y -= 7 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(130 * mm, y, "Total:")
    c.drawString(160 * mm, y, f"{total:,.2f} {currency}")
    return y


# --- Fixture 1: high-confidence wrong extraction (TRD Sec 13) ---


def build_high_confidence_wrong():
    out_path = SAMPLES_DIR / "sample_invoice_high_confidence_wrong.pdf"
    c = canvas.Canvas(str(out_path), pagesize=A4)
    width, height = A4
    y = height - 30 * mm

    y = _draw_header(c, y, "INV-2026-0912", "2026-08-20", "2026-09-20")
    y = _draw_parties(c, y, "Meridian Logistics Partners", "FR55566677788", "Harbor & Vine Trading Co", "FR11122233344")
    y = _draw_table_header(c, y)

    y = _draw_line_item(c, y, "Freight handling - Zone 3", 1, 350.00, 350.00, "USD")
    y = _draw_line_item(c, y, "Customs clearance fee", 1, 2100.00, 2100.00, "USD")
    y = _draw_corrected_line_item(
        c, y, "Warehousing - August",
        quantity=1,
        struck_unit_price=5400.00, struck_line_total=5400.00,
        corrected_unit_price=1850.00, corrected_line_total=1850.00,
        currency="USD",
        note="Revised per amended contract terms",
    )

    subtotal = 350.00 + 2100.00 + 1850.00  # 4300.00, reconciles with the corrected value only
    tax_rate = 0.15
    tax_amount = round(subtotal * tax_rate, 2)
    total = round(subtotal + tax_amount, 2)
    _draw_totals(c, y, subtotal, tax_rate, tax_amount, total, "USD")

    c.showPage()
    c.save()
    print(f"Wrote {out_path} (subtotal={subtotal}, tax={tax_amount}, total={total})")


# --- Fixture 2: math mismatch (a plausible manual addition error) ---


def build_math_mismatch():
    out_path = SAMPLES_DIR / "sample_invoice_math_mismatch.pdf"
    c = canvas.Canvas(str(out_path), pagesize=A4)
    width, height = A4
    y = height - 30 * mm

    y = _draw_header(c, y, "INV-2026-0815", "2026-08-10", "2026-09-10")
    y = _draw_parties(c, y, "Bramwell Office Supplies Ltd", "FR22233344455", "Fenwick & Associates", "FR66677788899")
    y = _draw_table_header(c, y)

    items = [
        ("Ergonomic office chairs (x5)", 5, 150.00, 750.00),
        ("Standing desks (x2)", 2, 600.00, 1200.00),
        ("Monitor arms (x10)", 10, 50.00, 500.00),
    ]
    for desc, qty, price, line_total in items:
        y = _draw_line_item(c, y, desc, qty, price, line_total, "USD")

    real_sum = sum(t for _, _, _, t in items)  # 2450.00
    printed_subtotal = 2400.00  # a $50 manual addition error, printed as-is
    tax_rate = 0.20
    tax_amount = round(printed_subtotal * tax_rate, 2)  # computed FROM the (wrong) printed subtotal
    total = round(printed_subtotal + tax_amount, 2)
    _draw_totals(c, y, printed_subtotal, tax_rate, tax_amount, total, "USD")

    c.showPage()
    c.save()
    print(
        f"Wrote {out_path} (line items sum to {real_sum}, printed subtotal={printed_subtotal}, "
        f"tax={tax_amount}, total={total})"
    )


# --- Fixture 3: invalid tax ID ---


def build_invalid_tax_id():
    out_path = SAMPLES_DIR / "sample_invoice_invalid_tax_id.pdf"
    c = canvas.Canvas(str(out_path), pagesize=A4)
    width, height = A4
    y = height - 30 * mm

    y = _draw_header(c, y, "INV-2026-0803", "2026-08-01", "2026-08-31")
    # Seller tax ID is deliberately malformed for France (7 digits after
    # FR, not the required 11). Buyer's is valid, isolating the failure to
    # exactly one field.
    y = _draw_parties(c, y, "Chantry Print & Design", "FR1234567", "Oakfield Realty Group", "FR99988877766")
    y = _draw_table_header(c, y)

    y = _draw_line_item(c, y, "Brochure design & print (500 units)", 500, 2.40, 1200.00, "EUR")

    subtotal = 1200.00
    tax_rate = 0.20
    tax_amount = round(subtotal * tax_rate, 2)
    total = round(subtotal + tax_amount, 2)
    _draw_totals(c, y, subtotal, tax_rate, tax_amount, total, "EUR")

    c.showPage()
    c.save()
    print(f"Wrote {out_path} (subtotal={subtotal}, tax={tax_amount}, total={total})")


# --- Fixture 4: missing required field (invoice_date entirely absent) ---


def build_missing_field():
    out_path = SAMPLES_DIR / "sample_invoice_missing_field.pdf"
    c = canvas.Canvas(str(out_path), pagesize=A4)
    width, height = A4
    y = height - 30 * mm

    # invoice_date is intentionally omitted entirely (no line for it at
    # all) -- due_date is kept present, so this also tests whether
    # extraction correctly avoids confusing the two.
    y = _draw_header(c, y, "INV-2026-0728", None, "2026-08-27")
    y = _draw_parties(c, y, "Thackeray Consulting Group", "FR33344455566", "Bellweather Financial Services", "FR77788899900")
    y = _draw_table_header(c, y)

    y = _draw_line_item(c, y, "Strategic advisory - Q3 engagement", 1, 8500.00, 8500.00, "USD")

    subtotal = 8500.00
    tax_rate = 0.20
    tax_amount = round(subtotal * tax_rate, 2)
    total = round(subtotal + tax_amount, 2)
    _draw_totals(c, y, subtotal, tax_rate, tax_amount, total, "USD")

    c.showPage()
    c.save()
    print(f"Wrote {out_path} (subtotal={subtotal}, tax={tax_amount}, total={total}, invoice_date OMITTED)")


BUILDERS = {
    "clean": build,
    "high_confidence_wrong": build_high_confidence_wrong,
    "math_mismatch": build_math_mismatch,
    "invalid_tax_id": build_invalid_tax_id,
    "missing_field": build_missing_field,
}


if __name__ == "__main__":
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    requested = sys.argv[1] if len(sys.argv) > 1 else None
    if requested:
        BUILDERS[requested]()
    else:
        for name, builder in BUILDERS.items():
            if name == "clean":
                continue  # never regenerate the preserved Phase 0 fixture
            builder()
