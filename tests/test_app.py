"""The app starts, answers and creates its own tables."""

from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app


def test_starts_with_an_empty_database_and_reports_healthy():
    Base.metadata.drop_all(engine)
    with TestClient(app) as browser:
        assert browser.get("/").status_code == 200
        assert browser.get("/healthz").json() == {
            "ok": True,
            "writes_waiting": 0,
            "tms_calls": {},
            "failed_deliveries": {"known": 0, "list_read_at": None, "webhooks": 0},
        }
