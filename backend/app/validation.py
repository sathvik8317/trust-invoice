"""Deterministic validation rule engine -- CLAUDE.md Sec 9.

No AI calls, no model calls, no external services. Pure functions over the
already-flattened field dict shape extraction.flatten() produces
(name -> {"value", "numeric_value", "present", ...}).

Every rule returns `passed`, `failed`, or `skipped` -- never raises for a
normal business-data problem (wrong math, bad tax ID, missing field). A rule
runs only when all of its required operands are present and numeric;
otherwise it returns `skipped`, never `failed` -- absent data is not
evidence of error. `required_fields_present` is the one exception: it always
evaluates, since detecting a missing required field *is* its job.
"""
import re
from dataclasses import dataclass, field as dataclass_field
from datetime import date
from decimal import Decimal

from app import config

REQUIRED_FIELDS = ["invoice_number", "invoice_date", "seller", "buyer", "total"]
FR_TAX_ID_PATTERN = re.compile(r"^FR\d{11}$", re.IGNORECASE)
LINE_ITEM_INDEX_PATTERN = re.compile(r"^line_items\[(\d+)\]\.")


@dataclass
class RuleResult:
    rule_id: str
    severity: str  # "hard" | "soft"
    result: str  # "passed" | "failed" | "skipped"
    reason: str | None
    fields_touched: list[str] = dataclass_field(default_factory=list)


def run(fields: dict) -> list[RuleResult]:
    """Runs every validation rule against `fields` (name -> flattened field
    dict). Returns one RuleResult per rule, except line_item_math and
    tax_id_format which return one result per line item / per tax ID field
    respectively (and zero results when there's nothing to evaluate, e.g.
    no line items at all)."""
    results: list[RuleResult] = []
    results.append(_line_items_sum_subtotal(fields))
    results.extend(_line_item_math(fields))
    results.append(_tax_math(fields))
    results.append(_total_math(fields))
    results.extend(_tax_id_format(fields))
    results.append(_required_fields_present(fields))
    results.append(_date_sane(fields))
    return results


# --- helpers ---


def _numeric(fields: dict, name: str) -> Decimal | None:
    row = fields.get(name)
    if row is None:
        return None
    value = row.get("numeric_value")
    if value is None:
        return None
    return Decimal(str(value))


def _text(fields: dict, name: str) -> str | None:
    row = fields.get(name)
    if row is None:
        return None
    return row.get("value")


def _is_empty(fields: dict, name: str) -> bool:
    row = fields.get(name)
    if row is None or not row.get("present"):
        return True
    value = row.get("value")
    return value is None or (isinstance(value, str) and value.strip() == "")


def _line_item_indices(fields: dict) -> list[int]:
    indices = set()
    for name in fields:
        match = LINE_ITEM_INDEX_PATTERN.match(name)
        if match:
            indices.add(int(match.group(1)))
    return sorted(indices)


def _within_tolerance(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= config.MONEY_TOLERANCE


# --- rules ---


def _line_items_sum_subtotal(fields: dict) -> RuleResult:
    rule_id = "line_items_sum_subtotal"
    severity = "hard"

    subtotal = _numeric(fields, "subtotal")
    indices = _line_item_indices(fields)
    if subtotal is None or not indices:
        return RuleResult(rule_id, severity, "skipped", None, [])

    line_total_names = [f"line_items[{i}].line_total" for i in indices]
    line_totals = [_numeric(fields, name) for name in line_total_names]
    if any(v is None for v in line_totals):
        return RuleResult(rule_id, severity, "skipped", None, [])

    touched = ["subtotal"] + line_total_names
    actual_sum = sum(line_totals, Decimal("0"))

    if _within_tolerance(actual_sum, subtotal):
        return RuleResult(rule_id, severity, "passed", None, touched)
    return RuleResult(rule_id, severity, "failed", "Line item totals do not match the stated subtotal.", touched)


def _line_item_math(fields: dict) -> list[RuleResult]:
    rule_id = "line_item_math"
    severity = "hard"

    indices = _line_item_indices(fields)
    if not indices:
        # No line items to iterate over -- an explicit skipped row, not
        # zero rows, so the audit trail shows the rule ran and found
        # nothing applicable rather than looking like it never ran at all.
        return [RuleResult(rule_id, severity, "skipped", None, [])]

    results = []
    for i in indices:
        qty_name = f"line_items[{i}].quantity"
        price_name = f"line_items[{i}].unit_price"
        total_name = f"line_items[{i}].line_total"

        quantity = _numeric(fields, qty_name)
        unit_price = _numeric(fields, price_name)
        line_total = _numeric(fields, total_name)

        if quantity is None or unit_price is None or line_total is None:
            results.append(RuleResult(rule_id, severity, "skipped", None, []))
            continue

        touched = [qty_name, price_name, total_name]
        expected = quantity * unit_price
        if _within_tolerance(expected, line_total):
            results.append(RuleResult(rule_id, severity, "passed", None, touched))
        else:
            results.append(
                RuleResult(
                    rule_id,
                    severity,
                    "failed",
                    "Line item quantity x unit price does not match its line total.",
                    touched,
                )
            )

    return results


def _tax_math(fields: dict) -> RuleResult:
    rule_id = "tax_math"
    severity = "hard"
    touched = ["subtotal", "tax_rate", "tax_amount"]

    subtotal = _numeric(fields, "subtotal")
    tax_rate = _numeric(fields, "tax_rate")
    tax_amount = _numeric(fields, "tax_amount")
    if subtotal is None or tax_rate is None or tax_amount is None:
        return RuleResult(rule_id, severity, "skipped", None, [])

    # tax_rate is stored raw, as a percentage (e.g. 20 for "20%") -- CLAUDE.md
    # Decision 7. Normalized here for calculation only; the stored field
    # value is never touched.
    normalized_rate = tax_rate / Decimal("100")
    expected = subtotal * normalized_rate

    if _within_tolerance(expected, tax_amount):
        return RuleResult(rule_id, severity, "passed", None, touched)
    return RuleResult(rule_id, severity, "failed", "Tax calculation does not match the expected value.", touched)


def _total_math(fields: dict) -> RuleResult:
    rule_id = "total_math"
    severity = "hard"
    touched = ["subtotal", "tax_amount", "total"]

    subtotal = _numeric(fields, "subtotal")
    tax_amount = _numeric(fields, "tax_amount")
    total = _numeric(fields, "total")
    if subtotal is None or tax_amount is None or total is None:
        return RuleResult(rule_id, severity, "skipped", None, [])

    expected = subtotal + tax_amount
    if _within_tolerance(expected, total):
        return RuleResult(rule_id, severity, "passed", None, touched)
    return RuleResult(rule_id, severity, "failed", "Invoice total does not match subtotal plus tax.", touched)


def _tax_id_format(fields: dict) -> list[RuleResult]:
    rule_id = "tax_id_format"
    severity = "hard"
    results = []

    for field_name, label in [("seller_tax_id", "Seller"), ("buyer_tax_id", "Buyer")]:
        value = _text(fields, field_name)
        if not value:
            results.append(RuleResult(rule_id, severity, "skipped", None, []))
            continue

        outcome = _classify_tax_id(value)
        if outcome is None:
            # Unrecognized country -- no pattern to check against. Never
            # invent a hard failure for an unsupported format.
            results.append(RuleResult(rule_id, severity, "skipped", None, []))
        elif outcome:
            results.append(RuleResult(rule_id, severity, "passed", None, [field_name]))
        else:
            results.append(
                RuleResult(
                    rule_id, severity, "failed", f"{label} tax ID format is invalid for France.", [field_name]
                )
            )

    return results


def _classify_tax_id(value: str) -> bool | None:
    """True/False if the ID's country is recognized (FR only, for now --
    CLAUDE.md Sec 14), None if the country can't be determined."""
    stripped = value.strip()
    if stripped.upper().startswith("FR"):
        return bool(FR_TAX_ID_PATTERN.match(stripped))
    return None


def _required_fields_present(fields: dict) -> RuleResult:
    rule_id = "required_fields_present"
    severity = "soft"

    missing = [name for name in REQUIRED_FIELDS if _is_empty(fields, name)]
    if not missing:
        return RuleResult(rule_id, severity, "passed", None, list(REQUIRED_FIELDS))
    return RuleResult(rule_id, severity, "failed", "Required invoice field is missing.", missing)


def _date_sane(fields: dict) -> RuleResult:
    rule_id = "date_sane"
    severity = "soft"
    touched = ["invoice_date"]

    if _is_empty(fields, "invoice_date"):
        # required_fields_present's job -- don't manufacture a second failure.
        return RuleResult(rule_id, severity, "skipped", None, [])

    value = _text(fields, "invoice_date")
    parsed = _parse_date(value)
    if parsed is None:
        return RuleResult(rule_id, severity, "failed", "Invoice date is invalid.", touched)
    if parsed > date.today():
        return RuleResult(rule_id, severity, "failed", "Invoice date is in the future.", touched)
    return RuleResult(rule_id, severity, "passed", None, touched)


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        return None
