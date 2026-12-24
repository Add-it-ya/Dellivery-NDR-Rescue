"""The write queue: one decision, one change in the TMS, whatever goes wrong."""

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app import writes
from app.db import Session, utcnow
from app.models import Event, TmsWrite
from app.writes import queue_write, send_due, send_parcel
from tests.fake_tms import FakeTms

FRIDAY = {"date": "2026-12-25", "slot": "evening"}
SATURDAY = {"date": "2026-12-26", "slot": "morning"}
SUNDAY = {"date": "2026-12-27", "slot": "morning"}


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


def test_gives_up_after_eight_rounds_so_the_desk_can_step_in():
    tms = FakeTms()
    client, awb = tms.client(), tms.add_parcel("DLV1")
    tms.down = True
    decide(awb, FRIDAY, "yes-1")
    for _ in range(8):
        worker_round(client)
    assert saved(awb)[0].status == "gave_up"
    with Session() as session:
        assert session.scalars(select(Event.kind)).all() == ["tms_waiting"] * 7 + ["tms_gave_up"]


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
