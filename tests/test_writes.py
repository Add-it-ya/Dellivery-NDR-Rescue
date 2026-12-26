"""The write queue: one decision, one change in the TMS, whatever goes wrong."""

import threading
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app import writes
from app.dates import IST
from app.db import Session, utcnow
from app.models import Event, TmsWrite
from app.writes import queue_write, send_due, send_parcel
from tests.fake_tms import FakeTms

FRIDAY = {"date": "2026-12-25", "slot": "evening"}
SATURDAY = {"date": "2026-12-26", "slot": "morning"}
SUNDAY = {"date": "2026-12-27", "slot": "morning"}


@pytest.fixture(autouse=True)
def clock_says(monkeypatch):
    """It is Thursday noon. A test can call this to change the time."""

    def set_time(day, hour):
        monkeypatch.setattr(writes, "now_ist", lambda: datetime(2026, 12, day, hour, tzinfo=IST))

    set_time(24, 12)
    return set_time


def decide(awb, payload, decision, action="reattempt", account="own"):
    with Session.begin() as session:
        queue_write(session, awb, action, payload, decision, account)


def saved(awb):
    with Session() as session:
        return session.scalars(select(TmsWrite).where(TmsWrite.awb == awb).order_by(TmsWrite.id)).all()


def worker_round(client):
    """Pretend the waiting time is over, then do what the background worker does."""
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(lambda account: client)


def minutes_later(minutes):
    """Time passes: move every write into the past."""
    with Session.begin() as session:
        for write in session.scalars(select(TmsWrite)):
            write.created_at -= timedelta(minutes=minutes)
            write.next_try_at -= timedelta(minutes=minutes)


def book_100_parcels(tms):
    client = tms.client()
    parcels = [tms.add_parcel(f"DLV{n:03d}") for n in range(100)]
    for awb in parcels:
        decide(awb, FRIDAY, "yes-1")
        send_parcel(client, awb)
    for _ in range(3):
        worker_round(client)
    return [len(tms.bookings(awb)) for awb in parcels]


def test_100_bookings_stay_100_when_30_percent_of_the_answers_are_lost():
    tms = FakeTms(lose=0.3, fail=0.1)
    assert book_100_parcels(tms) == [1] * 100
    assert max(tms.calls_in_minute.values()) <= 30
    with Session() as session:
        assert set(session.scalars(select(TmsWrite.status))) == {"done"}


def test_the_same_run_double_books_without_keys():
    # Proves that the test above can fail, and shows what the keys are for.
    assert sum(book_100_parcels(FakeTms(lose=0.3, fail=0.1, ignore_keys=True))) > 120


def test_a_crash_after_sending_does_not_book_twice(monkeypatch):
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    decide(awb, FRIDAY, "yes-1")
    with monkeypatch.context() as crash:
        crash.setattr(writes, "_finish", lambda *args: 1 / 0)  # the server dies before saving the answer
        with pytest.raises(ZeroDivisionError):
            send_parcel(client, awb)
    assert saved(awb)[0].status == "pending"
    worker_round(client)  # after the restart
    assert saved(awb)[0].status == "done"
    assert tms.bookings(awb) == ["2026-12-25 evening"]


def test_the_same_yes_handled_twice_is_one_write():
    tms = FakeTms()
    awb = tms.add_parcel("DLV1")
    decide(awb, FRIDAY, "yes-1")
    decide(awb, FRIDAY, "yes-1")
    send_parcel(tms.client(), awb)
    assert len(saved(awb)) == 1 and len(tms.bookings(awb)) == 1


def test_friday_then_saturday_then_friday_again_ends_on_friday():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    for decision, day in [("yes-1", FRIDAY), ("yes-2", SATURDAY), ("yes-3", FRIDAY)]:
        decide(awb, day, decision)
        send_parcel(client, awb)
    assert tms.parcels[awb]["next_attempt"] == FRIDAY
    assert len(tms.bookings(awb)) == 3


def test_two_chats_that_agree_on_the_same_day_make_one_booking():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    for decision in ("chat-1", "chat-2"):
        decide(awb, FRIDAY, decision)
        send_parcel(client, awb)
    assert (len(saved(awb)), tms.bookings(awb)) == (1, ["2026-12-25 evening"])
    decide(awb, {}, "desk-1", action="rto")
    decide(awb, FRIDAY, "desk-2")  # after a return, the same day is a new booking
    send_parcel(client, awb)
    assert len(tms.bookings(awb)) == 2


def test_an_older_booking_never_overtakes_a_newer_one():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.stuck_date = FRIDAY["date"]
    decide(awb, FRIDAY, "yes-1")
    send_parcel(client, awb)
    decide(awb, SATURDAY, "yes-2")  # the customer changes their mind before Friday went through
    send_parcel(client, awb)
    assert tms.bookings(awb) == []  # Saturday would work, but it has to wait for Friday
    tms.stuck_date = None
    worker_round(client)
    assert tms.bookings(awb) == ["2026-12-25 evening", "2026-12-26 morning"]
    assert tms.parcels[awb]["next_attempt"] == SATURDAY


def test_worker_and_web_request_at_the_same_moment_book_once(monkeypatch):
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    decide(awb, FRIDAY, "yes-1")
    both_have_the_answer = threading.Barrier(2, timeout=10)
    write = client.write

    def write_then_wait(*args):
        answer = write(*args)
        both_have_the_answer.wait()  # nobody saves the result until both have sent the write
        return answer

    monkeypatch.setattr(client, "write", write_then_wait)
    threads = [threading.Thread(target=send_parcel, args=(client, awb)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(tms.bookings(awb)) == 1
    with Session() as session:
        assert session.scalars(select(Event.kind)).all() == ["tms_done"]


def test_outcome_first_then_opt_out():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    decide(awb, FRIDAY, "msg-1")
    decide(awb, {}, "msg-1", action="opt-out")
    decide(awb, SATURDAY, "msg-2")
    send_parcel(client, awb)
    assert [(w.status, w.error) for w in saved(awb)] == [("done", None), ("done", None), ("rejected", "OPTED_OUT")]


def test_a_refused_date_is_final_and_does_not_block_the_next_write():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    decide(awb, SUNDAY, "yes-1")
    decide(awb, SATURDAY, "yes-2")
    send_parcel(client, awb)
    assert [(w.status, w.error, w.tries) for w in saved(awb)] == [("rejected", "SUNDAY", 1), ("done", None, 1)]


@pytest.mark.parametrize("odd", [{"awb": "DLV1", "next_attempt": SATURDAY}, {"awb": "DLV2"}, {"awb": "DLV1"}])
def test_ok_is_not_enough_if_the_answer_does_not_show_our_booking(odd):
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.answers["DLV1:reattempt:yes-1"] = odd
    decide(awb, FRIDAY, "yes-1")
    send_parcel(client, awb)
    assert (saved(awb)[0].status, saved(awb)[0].error) == ("rejected", "ANSWER_DOES_NOT_MATCH")


def test_two_accounts_with_the_same_parcel_number_stay_apart():
    ours, theirs = FakeTms(), FakeTms()
    for tms in (ours, theirs):
        tms.add_parcel("DLV1")
    decide("DLV1", FRIDAY, "ours")
    decide("DLV1", SATURDAY, "theirs", account="tester")
    send_parcel(ours.client(), "DLV1")
    assert (ours.bookings("DLV1"), theirs.bookings("DLV1")) == (["2026-12-25 evening"], [])
    send_parcel(theirs.client("tester"), "DLV1")
    assert (len(ours.bookings("DLV1")), theirs.bookings("DLV1")) == (1, ["2026-12-26 morning"])


def test_one_broken_parcel_does_not_stop_the_others():
    tms = FakeTms()
    clients = {"own": tms.client()}  # there is no client for the account "deleted"
    decide(tms.add_parcel("DLV1"), FRIDAY, "a", account="deleted")
    decide(tms.add_parcel("DLV2"), FRIDAY, "b")
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(lambda account: clients[account])
    assert (saved("DLV1")[0].status, saved("DLV2")[0].status) == ("pending", "done")


def long_outage(client):
    """Half an hour of tries, and then some hours more."""
    for wait in (0, 300):
        minutes_later(wait)
        for _ in range(8):
            client.limiter.sleep(60)  # this only moves the clock of the fake TMS
            worker_round(client)
    client.limiter.sleep(60)


def test_the_same_day_booked_again_after_a_long_outage_is_one_booking():
    # Karan's warning. The TMS booked it, but its answer got lost, and then the TMS was down for hours.
    tms = FakeTms(lose=1.0)
    client, awb = tms.client(), tms.add_parcel("DLV1")
    decide(awb, FRIDAY, "yes-1")
    send_parcel(client, awb)
    tms.lose, tms.down = 0, True
    long_outage(client)
    tms.down = False
    decide(awb, FRIDAY, "desk-1")  # the desk books the same day by hand
    send_parcel(client, awb)
    assert tms.bookings(awb) == ["2026-12-25 evening"]
    assert [(w.key, w.status) for w in saved(awb)] == [("DLV1:reattempt:yes-1", "done")]


def test_a_stop_reaches_the_tms_however_long_it_was_down():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.down = True
    decide(awb, {}, "msg-1", action="opt-out")
    long_outage(client)
    assert not tms.parcels[awb]["opted_out"]
    tms.down = False
    worker_round(client)
    assert tms.parcels[awb]["opted_out"] and saved(awb)[0].status == "done"


def test_a_booking_is_not_sent_any_more_when_its_time_is_over(clock_says):
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.down = True
    decide(awb, FRIDAY, "yes-1")
    decide(awb, {}, "msg-2", action="opt-out")
    clock_says(25, 20)  # the evening ends at 9 PM
    worker_round(client)
    assert [w.status for w in saved(awb)] == ["pending", "pending"]
    tms.down = False
    clock_says(25, 21)
    worker_round(client)
    assert [(w.status, w.error) for w in saved(awb)] == [("gave_up", "TIME_IS_OVER"), ("done", None)]
    assert tms.bookings(awb) == [] and tms.parcels[awb]["opted_out"]


def test_a_long_outage_does_not_fill_the_timeline():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.down = True
    decide(awb, FRIDAY, "yes-1")
    long_outage(client)
    tms.down = False
    worker_round(client)
    with Session() as session:
        assert session.scalars(select(Event.kind)).all() == ["tms_waiting"] * 8 + ["tms_done"]


def test_many_waiting_changes_cost_few_calls_and_go_out_together_afterwards():
    tms, theirs = FakeTms(), FakeTms()
    clients = {"own": tms.client(), "tester": theirs.client("tester")}
    for number in range(20):
        decide(tms.add_parcel(f"DLV{number}"), FRIDAY, "yes-1")
    decide(theirs.add_parcel("DLV99"), FRIDAY, "yes-1", account="tester")
    minutes_later(60)
    tms.down = True
    for _ in range(12):  # the worker comes back every 5 seconds, so this is one minute
        send_due(clients.get)
    assert clients["own"].counts["calls"] == 1 and clients["own"].counts["retries"] <= 4
    assert saved("DLV99")[0].status == "done"  # the TMS works for this account

    tms.down = False
    minutes_later(6)
    send_due(clients.get)
    assert all(len(tms.bookings(f"DLV{number}")) == 1 for number in range(20))


def test_only_the_silent_account_rests_and_a_longer_wait_stays_as_it_is():
    tms = FakeTms()
    client = tms.client()
    tms.down = True
    decide(tms.add_parcel("DLV1"), FRIDAY, "yes-1")
    minutes_later(2)
    decide(tms.add_parcel("DLV2"), FRIDAY, "yes-1")
    decide("DLV3", FRIDAY, "yes-1", account="tester")
    soon, later = utcnow() + timedelta(seconds=20), utcnow() + timedelta(minutes=5)
    with Session.begin() as session:
        for awb, when in (("DLV2", later), ("DLV3", soon)):
            session.execute(update(TmsWrite).where(TmsWrite.awb == awb).values(next_try_at=when))
    send_due(lambda account: client)
    assert (saved("DLV2")[0].next_try_at, saved("DLV3")[0].next_try_at) == (later, soon)


def test_one_parcel_that_always_fails_does_not_hold_up_the_others():
    tms = FakeTms()
    client = tms.client()
    tms.stuck_date = FRIDAY["date"]
    decide(tms.add_parcel("DLV1"), FRIDAY, "yes-1")
    decide(tms.add_parcel("DLV2"), SATURDAY, "yes-1")
    for _ in range(3):
        minutes_later(1.1)
        send_due(lambda account: client)
    assert (saved("DLV1")[0].status, saved("DLV2")[0].status) == ("pending", "done")


def test_a_customer_does_not_wait_long_for_a_change_that_is_already_late():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.down = True
    decide(awb, FRIDAY, "yes-1")
    minutes_later(31)
    before = tms.clock.now
    send_parcel(client, awb)
    # Tries for 5 seconds, and then one last pause of up to 8. Usually it is 65 seconds.
    assert 0 < tms.clock.now - before <= 13


def test_waiting_for_our_own_limit_does_not_count_as_a_failed_round():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    while client.limiter.wait_turn(tms.clock.now):  # use up every call of this minute
        pass
    decide(awb, FRIDAY, "yes-1")
    send_parcel(client, awb, give_up_after=20)
    assert (saved(awb)[0].status, saved(awb)[0].tries, saved(awb)[0].rounds) == ("pending", 0, 0)
    send_parcel(client, awb)  # a customer who waits gets over it, because no limit lasts longer than a minute
    assert saved(awb)[0].status == "done"
