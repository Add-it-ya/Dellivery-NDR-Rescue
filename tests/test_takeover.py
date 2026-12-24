"""While a person at the desk writes, the agent is silent. And the timeline of a parcel shows everything."""

from datetime import timedelta

from sqlalchemy import select, update

from app import accounts, chat
from app.db import Session, utcnow
from app.intake import Intake
from app.models import Conversation, Event, Message, TmsWrite
from app.timeline import timeline_of
from app.writes import send_due
from tests.fake_tms import FakeTms
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)


def status(talk):
    with Session() as session:
        return session.get(Conversation, talk).status


def messages():
    with Session() as session:
        return session.scalars(select(Message.text).order_by(Message.id)).all()


def test_the_agent_is_silent_while_a_person_writes(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    chat.take_over(talk)
    assert status(talk) == "person"
    assert tell(talk, "tomorrow evening") == [] and tell(talk, "yes") == []
    assert tms.bookings("DLV1") == []
    assert messages()[-2:] == ["tomorrow evening", "yes"]  # the person can read them
    assert chat.reader.asked_about == []  # and no AI has to


def test_no_reminder_while_a_person_writes(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    chat.take_over(talk)
    with Session.begin() as session:
        session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(hours=3)))
    chat.follow_up_silent_customers()
    assert len(messages()) == 1 and status(talk) == "person"


def test_stop_works_while_a_person_writes(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", phone="9000000005"))
    chat.take_over(talk)
    assert len(tell(talk, "please stop messaging me")) == 1
    assert tms.parcels["DLV1"]["opted_out"] and status(talk) == "stopped"
    chat.hand_back(talk)
    assert status(talk) == "stopped" and tell(talk, "hello?") == []


def test_a_change_that_the_tms_accepts_late_is_not_announced_over_the_person(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    tms.down = True
    tell(talk, "yes")
    chat.take_over(talk)
    before = messages()
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(accounts.client_for)
    chat.tell_waiting_customers()
    assert tms.bookings("DLV1") == ["2026-12-22 evening"] and messages() == before
    chat.hand_back(talk)
    assert status(talk) == "done"  # the agent knows about the booking


def test_after_hand_back_a_yes_does_not_confirm_the_old_offer(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")  # the agent has shown an offer and waits for a yes
    chat.take_over(talk)
    chat.hand_back(talk)
    tell(talk, "yes")
    assert tms.bookings("DLV1") == []
    assert "22 December, morning" in tell(talk, "tomorrow morning")[0]
    tell(talk, "yes")
    assert tms.bookings("DLV1") == ["2026-12-22 morning"]


def test_hand_back_starts_the_hour_until_the_reminder_again(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    tell(talk, "team")  # the customer asks for a person
    assert status(talk) == "desk"
    chat.take_over(talk)
    with Session.begin() as session:
        session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(hours=3)))
    chat.hand_back(talk)
    before = messages()
    chat.follow_up_silent_customers()
    assert status(talk) == "open" and messages() == before


# The timeline


def test_the_timeline_shows_the_whole_way_to_a_booking(tms):  # noqa: F811
    tms.add_parcel("DLV1", language="en")
    Intake(accounts.client_for("own")).read_list()
    with Session() as session:
        talk = session.scalar(select(Conversation.id))
    tell(talk, "tomorrow evening")
    tms.down = True
    tell(talk, "yes")
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(accounts.client_for)
    chat.tell_waiting_customers()

    lines = timeline_of("own", "DLV1")
    assert [line["at"] for line in lines] == sorted(line["at"] for line in lines)
    assert [line.get("who", line["kind"]) for line in lines if not line["kind"].startswith("chat_")] == [
        "failed", "agent", "customer", "agent", "customer", "write", "tms_waiting", "agent", "tms_done", "agent",
    ]  # fmt: skip
    assert lines[0]["reason_code"] == "CUSTOMER_NOT_REACHABLE"
    said = [line for line in lines if line.get("who") == "customer"]
    assert said[0]["understood"]["slot"] == "evening" and said[1]["understood"]["answer"] == "yes"
    write, done = [line for line in lines if line["kind"] in ("write", "tms_done")]
    assert write["key"] == done["key"] and write["payload"] == {"date": "2026-12-22", "slot": "evening"}


def test_the_failed_delivery_comes_first_even_if_the_clock_of_the_tms_is_ahead(tms):  # noqa: F811
    begin(tms.add_parcel("DLV1", hours_ago=-1 / 3600))
    assert timeline_of("own", "DLV1")[0]["kind"] == "failed"


def test_a_timeline_never_shows_the_same_parcel_of_another_account(tms, monkeypatch):  # noqa: F811
    theirs = FakeTms(today=tms.today)
    monkeypatch.setattr(accounts, "TmsClient", lambda url, key, account: theirs.client(account))
    ours, _ = begin(tms.add_parcel("DLV1", language="en"))
    guest, _ = begin(theirs.add_parcel("DLV1", language="en"), key="their-key")
    tell(guest, "tomorrow evening")
    tell(guest, "yes")
    with Session() as session:
        account = session.get(Conversation, guest).account
        assert session.query(Event).count() > 2
    assert {line["kind"] for line in timeline_of("own", "DLV1")} == {"failed", "message", "chat_open"}
    assert len([line for line in timeline_of("own", "DLV1") if line["kind"] == "message"]) == 1
    assert "tms_done" in {line["kind"] for line in timeline_of(account, "DLV1")}


def test_the_desk_is_in_the_timeline_too(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    chat.take_over(talk)
    chat.hand_back(talk)
    kinds = [line["kind"] for line in timeline_of("own", "DLV1")]
    assert kinds[0] == "failed" and kinds[-2:] == ["chat_person", "chat_open"]
