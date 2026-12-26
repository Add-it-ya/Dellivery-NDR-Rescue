"""Setup shared by all tests. They use their own database and never the real TMS."""

import os
import tempfile

# Set before the app is imported, because the app reads its settings once.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["TMS_BASE_URL"] = "http://tms.test"
os.environ["TMS_SECOND_URL"] = "http://second.test"
os.environ["TMS_API_KEY"] = "test-key"
os.environ["SARVAM_API_KEY"] = os.environ["GROQ_API_KEY"] = ""  # tests never call an AI
os.environ["EVAL_ENABLED"] = "true"
os.environ["SECRET_KEY"] = "only for tests"

import pytest

from app import models  # noqa: F401  (tells Base about the tables)
from app.db import Base, engine


@pytest.fixture(autouse=True)
def empty_tables():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
