"""The one validation rule that needs other jobs: has this invoice been seen
before? Soft, so a person decides -- a corrected re-issue can reuse a number.
"""
from sqlalchemy.orm import Session

from app.models import Field, Job
from app.validation import RuleResult

RULE_ID = "duplicate_invoice"


def check(db: Session, job: Job, fields: dict) -> RuleResult:
    """`fields` is this job's effective values, name -> {"value": ...}."""
    earlier = db.query(Job).filter(Job.id != job.id, Job.created_at <= job.created_at, Job.status != "error")

    if job.file_hash and earlier.filter(Job.file_hash == job.file_hash).first():
        return _failed("Possible duplicate: the same file was uploaded before.")

    key = _key(fields.get("seller", {}).get("value"), fields.get("invoice_number", {}).get("value"))
    if key is None:
        return RuleResult(RULE_ID, "soft", "skipped", None, [])
    for other in earlier:
        values = {
            f.name: f.resolved_value if f.resolution_action == "correct" else f.value
            for f in db.query(Field).filter(Field.job_id == other.id, Field.name.in_(["seller", "invoice_number"]))
        }
        if _key(values.get("seller"), values.get("invoice_number")) == key:
            return _failed("Possible duplicate: this seller and invoice number were uploaded before.")
    return RuleResult(RULE_ID, "soft", "passed", None, ["invoice_number"])


def _key(seller: str | None, number: str | None) -> tuple[str, str] | None:
    if not seller or not number:
        return None
    return " ".join(seller.split()).casefold(), number.strip().casefold()


def _failed(reason: str) -> RuleResult:
    return RuleResult(RULE_ID, "soft", "failed", reason, ["invoice_number"])
