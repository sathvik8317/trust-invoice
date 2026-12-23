import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import config, models, extraction  # noqa: F401 -- models registers tables on Base.metadata
from app import db as db_module
from app.db import Base, get_db
from app.main import app

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_invoice_clean_extraction.json"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture()
def real_payload():
    """The real captured Phase 0 DWS extraction response -- never hand-write
    a fake one, per CLAUDE.md Sec 10."""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def db_session():
    """An isolated, in-memory SQLite DB per test -- never touches the real
    trustinvoice.db file. FK enforcement is on, matching db.py's real engine
    config, since several tests depend on it."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """A TestClient wired to an isolated in-memory DB and an isolated
    tmp_path storage directory -- never touches the real trustinvoice.db or
    backend/storage/."""
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db():
        session = TestSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    # The background extraction pipeline opens its own session via
    # db_module.SessionLocal directly (not the get_db dependency, which may
    # already be torn down by the time a background task runs) -- point it
    # at this same isolated engine so tests can observe what it wrote.
    monkeypatch.setattr(db_module, "SessionLocal", TestSessionLocal)

    # Default: no test hits live DWS just by uploading through this client --
    # "do not make normal unit tests depend on live DWS calls." TestClient
    # runs the background extraction task synchronously, so an unmocked
    # upload would otherwise make a real network call. Tests that want a
    # specific extraction outcome override this with their own
    # monkeypatch.setattr(extraction, "extract", ...) inside the test body.
    monkeypatch.setattr(
        extraction, "extract", AsyncMock(side_effect=extraction.ExtractionError("Test mode: DWS not called."))
    )

    test_client = TestClient(app)
    test_client.SessionLocal = TestSessionLocal  # test-only: direct DB access for assertions
    try:
        yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
