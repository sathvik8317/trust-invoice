"""The confirmed TrustInvoice extraction schema -- TRD Sec 5.1.2.

Copied verbatim (field keys, types, per-field description text) from the
version first verified against real sample invoices. It is also the JSON
schema the local model is constrained to.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string", "description": "The unique invoice number or identifier."},
        "invoice_date": {"type": "string", "format": "date", "description": "The date the invoice was issued."},
        "due_date": {"type": "string", "format": "date", "description": "The date payment is due for the invoice."},
        "seller": {
            "type": "string",
            "description": (
                "The company issuing/sending the invoice. Do not select the recipient/buyer "
                "even if both company names appear prominently on the page."
            ),
        },
        "buyer": {
            "type": "string",
            "description": (
                "The company receiving/being billed for the invoice. Do not select the sender/seller "
                "even if both company names appear prominently on the page."
            ),
        },
        "seller_tax_id": {
            "type": "string",
            "description": "The seller's tax identification number, exactly as printed.",
        },
        "buyer_tax_id": {
            "type": "string",
            "description": "The buyer's tax identification number, exactly as printed.",
        },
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
        "tax_rate": {"type": "number", "description": "The tax rate as the printed percentage: 20 for 20%, never 0.2."},
        "tax_amount": {"type": "number", "description": "The tax amount charged."},
        "total": {"type": "number", "description": "The final total amount due, including tax."},
        "currency": {
            "type": "string",
            "description": "Currency code for all monetary fields on this invoice, e.g. USD or EUR.",
        },
    },
    "required": ["invoice_number", "invoice_date", "seller", "buyer", "total", "currency"],
}


# Order matches the TRD Sec 5.1.2 table. Used both to build SCHEMA above and
# to drive extraction.py's flatten() -- kept in one place so they can't drift.
# "line_items" is deliberately excluded here: it flattens into dotted
# per-item rows (see extraction.flatten), never a single "line_items" row.
TOP_LEVEL_SCALAR_FIELDS = [
    "invoice_number",
    "invoice_date",
    "due_date",
    "seller",
    "buyer",
    "seller_tax_id",
    "buyer_tax_id",
    "subtotal",
    "tax_rate",
    "tax_amount",
    "total",
    "currency",
]

LINE_ITEM_SUBFIELDS = ["description", "quantity", "unit_price", "line_total"]
