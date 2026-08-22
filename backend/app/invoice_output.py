"""Builds the custom structured invoice JSON -- CLAUDE.md Sec 5/9 (custom
schema first, EN 16931/Factur-X is a later polish step only).

Uses each field's EFFECTIVE value: a reviewer correction if one exists,
otherwise the raw extracted value (CLAUDE.md Decision 7 / the resolve flow's
"effective value" rule). Never touches job.raw_extraction, which stays the
untouched, separate audit artifact -- see the module docstring on
Job.raw_extraction and CLAUDE.md's raw-vs-resolved distinction.
"""
import re
from datetime import datetime, timezone

from app.extraction_schema import LINE_ITEM_SUBFIELDS, TOP_LEVEL_SCALAR_FIELDS
from app.models import Field

_LINE_ITEM_INDEX = re.compile(r"^line_items\[(\d+)\]\.")

# Fields whose effective value should be emitted as a number, not a string --
# matches what the schema itself types as "number" (TRD Sec 5.1.2). Dates,
# names, IDs, and descriptions stay strings, exactly as extracted.
_NUMERIC_TOP_LEVEL = {"subtotal", "tax_rate", "tax_amount", "total"}
_NUMERIC_LINE_ITEM_SUBFIELDS = {"quantity", "unit_price", "line_total"}


def _effective_value(field: Field | None):
    if field is None:
        return None
    if field.resolution_action == "correct" and field.resolved_value is not None:
        return field.resolved_value
    return field.value


def _numeric_if_possible(value, should_be_numeric: bool):
    if value is None or not should_be_numeric:
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return value  # leave as-is rather than silently dropping a bad value


def build(job, fields: list[Field]) -> dict:
    """`job` needs only `.id`; `fields` is that job's full Field row list
    (any order)."""
    by_name = {f.name: f for f in fields}

    invoice = {
        name: _numeric_if_possible(_effective_value(by_name.get(name)), name in _NUMERIC_TOP_LEVEL)
        for name in TOP_LEVEL_SCALAR_FIELDS
    }

    line_item_indices = sorted({int(m.group(1)) for name in by_name if (m := _LINE_ITEM_INDEX.match(name))})
    invoice["line_items"] = [
        {
            sub: _numeric_if_possible(
                _effective_value(by_name.get(f"line_items[{i}].{sub}")), sub in _NUMERIC_LINE_ITEM_SUBFIELDS
            )
            for sub in LINE_ITEM_SUBFIELDS
        }
        for i in line_item_indices
    ]

    field_resolutions = [
        {
            "field_name": f.name,
            "decision": f.decision,
            "resolved": f.resolved,
            "resolution_action": f.resolution_action,
            "reason": f.reason,
        }
        for f in fields
        # Fields still flagged, and fields a reviewer had to act on even
        # though they now pass (e.g. a Confirmed override) -- an
        # untouched, always-auto_approved field has nothing to report.
        if f.resolution_action is not None or (f.decision is not None and f.decision != "auto_approved")
    ]

    return {
        "source_job_id": job.id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "invoice": invoice,
        "field_resolutions": field_resolutions,
    }
