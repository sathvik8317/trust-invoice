from sqlalchemy import inspect

from app import db


def test_init_db_creates_all_four_tables():
    """Exercises the real db.init_db() against the real configured engine --
    not just the test fixture's parallel setup."""
    db.init_db()
    table_names = set(inspect(db.engine).get_table_names())
    assert {"jobs", "fields", "validations", "audit_log"} <= table_names
