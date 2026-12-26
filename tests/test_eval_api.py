"""What can go wrong when a tester opens several chats at once through the test endpoints."""

import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import event

from app import accounts
from app.db import Session
from app.models import GuestAccount
from tests.fake_tms import FakeTms
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)


def test_a_new_key_can_open_two_chats_at_the_same_moment(tms, monkeypatch):
    theirs = FakeTms(today=tms.today)
    monkeypatch.setattr(accounts, "TmsClient", lambda url, key, account: theirs.client(account))
    both_found_no_key = threading.Barrier(2, timeout=10)

    def wait(session, *_):
        if any(isinstance(row, GuestAccount) for row in session.new):
            both_found_no_key.wait()  # nobody saves the key until both want to

    parcels = [theirs.add_parcel("DLV1", language="en"), theirs.add_parcel("DLV2", language="en")]
    event.listen(Session, "before_flush", wait)
    try:
        with ThreadPoolExecutor(2) as pool:
            talks = list(pool.map(lambda awb: begin(awb, key="new-tester-key")[0], parcels))
    finally:
        event.remove(Session, "before_flush", wait)
    for talk in talks:
        tell(talk, "tomorrow evening")
        tell(talk, "yes")
    assert [theirs.bookings(awb) for awb in parcels] == [["2026-12-22 evening"]] * 2
    with Session() as session:
        assert session.query(GuestAccount).count() == 1
