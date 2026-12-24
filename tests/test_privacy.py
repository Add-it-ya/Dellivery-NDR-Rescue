"""Addresses and phone numbers must never reach a log."""

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import Session, utcnow
from app.models import TmsWrite


def test_a_database_error_does_not_show_the_address():
    # Two writes with the same key are not allowed, so the database refuses the second one.
    def write():
        payload = {"line1": "12 Secret Street"}
        return TmsWrite(account="own", awb="DLV1", action="address", payload=payload, key="k", next_try_at=utcnow())

    with pytest.raises(IntegrityError) as error, Session.begin() as session:
        session.add_all([write(), write()])
    assert "Secret Street" not in str(error.value)
