"""Whole chats through the two test endpoints: what the customer reads, and what the TMS gets."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import accounts, chat, writes
from app.dates import IST
from app.db import Session, utcnow
from app.form import Address, Day, Form
from app.main import app
from app.models import AiRequest, Conversation, Event, Message, GuestAccount, TmsWrite
from app.reader import AiCall
from app.replies import say
from app.writes import send_due
from tests.fake_tms import FakeTms, two_sandboxes

API = "/api/eval/conversations"
browser = TestClient(app)


class FakeReader:
    """Stands in for the AI. It knows a few messages, and fails for all others."""

    knows = {
        "Please bring it around tomorrow evening after office": Form(
            wants=["delivery"], days=[Day(word="tomorrow", means="tomorrow", when="future")], slot="evening"
        ),
        "call mat karna, msg hi thik hai. parso subah le aana": Form(
            wants=["delivery", "stop_messages"],
            slot="morning",
            days=[Day(word="parso", means="day_after_tomorrow", when="future")],
            language="hinglish",
        ),
        "Send it back and stop messaging me": Form(wants=["return", "stop_messages"]),
        # Real mistakes of the AI
        "माफ़ कीजिए, फ़ोन बंद था। कल शाम को भेज दीजिए।": Form(
            wants=["delivery"], days=[Day(word="कल", means="tomorrow", when="past")], slot="evening", language="hi"
        ),
        "Main ghar pe nahi tha, kal dopahar theek hai": Form(
            wants=["delivery"],
            days=[Day(word="kal", means="tomorrow", when="past")],
            slot="afternoon",
            language="hinglish",
        ),
        "kal subah koi aaya hi nahi, jhooth likha hai": Form(
            wants=["delivery"],
            days=[Day(word="kal", means="tomorrow", when="past")],
            slot="morning",
            language="hinglish",
        ),
        "Office mein tha, kal shaam 7 baje ke baad aa jana": Form(
            wants=["delivery"],
            days=[Day(word="kal", means="tomorrow", when="past")],
            slot="evening",
            language="hinglish",
        ),
        "[UNKNOWN1] ko shaam mein aao": Form(  # the mask hides "mangal", so the AI can only guess the day
            wants=["delivery"],
            days=[Day(word="[UNKNOWN1]", means="date", when="future")],
            slot="evening",
            language="hinglish",
        ),
        "[UNKNOWN1] तारीख को शाम को आइए": Form(
            wants=["delivery"], days=[Day(word="[UNKNOWN1]", means="date", when="future")], slot="evening", language="hi"
        ),
        "You useless idiots, stop wasting my time": Form(wants=["stop_messages"], manner="abusive"),
        "Useless idiots, stop messaging me": Form(wants=["stop_messages"], manner="abusive"),
        "Nobody came again, very disappointing. Around 3 pm please": Form(wants=["delivery"]),
        "Unsubscribe me. I never agreed to this": Form(manner="off_topic"),
        "ஆன்லைனில் செலுத்தலாமா?": Form(language="ta"),
        "cash nahi hai abhi, upi se kar du?": Form(answer="no", wants=["pay_cash"], language="hinglish"),
        "nahi cash nahi hai, card se de dunga": Form(answer="no", wants=["pay_cash"], language="hinglish"),
        "नकद नहीं है, यूपीआई से दे दूँ?": Form(answer="no", wants=["pay_cash", "pay_online"], language="hi"),
        "cash not ready, card?": Form(answer="no", wants=["pay_cash", "pay_online"]),
        "upi nahi hai, cash dunga": Form(answer="no", wants=["pay_online"], language="hinglish"),
        "cash nahi hai abhi": Form(answer="no", wants=["pay_cash"], language="hinglish"),
        "अरे 72 नंबर है, 27 नहीं": Form(wants=["new_address"], language="hi"),
    }

    notes = {}  # the pieces that the second question finds in a message. Tests add their own

    def __init__(self):
        self.asked_about, self.asked_for_note = [], []

    def find_note(self, text):
        self.asked_for_note.append(text)
        return self.notes.get(text, []), []

    def read(self, text, asked, language):
        self.asked_about.append(text)
        form = self.knows.get(text)
        error = None if form else "HTTP_500"
        form = form and form.model_copy(deep=True)  # the real AI fills in a new form every time
        return form, [AiCall("sarvam", "sarvam-105b", text, "", error, ms=5, tokens_in=10, tokens_out=3)]


@pytest.fixture
def tms(monkeypatch):
    fake = FakeTms(today=datetime(2026, 12, 21).date())
    monkeypatch.setattr(accounts, "_clients", {"own": fake.client()})  # all of them, so no test leaves a client behind
    monkeypatch.setattr(chat, "reader", FakeReader())
    monkeypatch.setattr(chat, "now_ist", lambda: datetime(2026, 12, 21, 11, 0, tzinfo=IST))
    monkeypatch.setattr(writes, "now_ist", lambda: chat.now_ist())
    return fake


def begin(awb, key="test-key"):
    answer = browser.post(API, json={"awb": awb, "tms_api_key": key}).json()
    return answer["conversation_id"], [message["text"] for message in answer["messages"]]


def tell(conversation_id, text):
    answer = browser.post(f"{API}/{conversation_id}/messages", json={"text": text})
    assert answer.status_code == 200
    return [message["text"] for message in answer.json()["messages"]]


def test_a_new_day_from_the_first_message_to_the_booking(tms):
    talk, first = begin(tms.add_parcel("DLV1", language="hinglish"))
    assert "Wakefit" in first[0] and "STOP" in first[0]
    assert "22 December" in tell(talk, "kal shaam ko")[0]
    assert tms.bookings("DLV1") == []
    assert "399" in tell(talk, "haan")[0]
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]
    tell(talk, "haan")
    assert len(tms.bookings("DLV1")) == 1
    assert chat.reader.asked_about == []  # such simple messages need no AI


def test_a_slash_at_the_end_of_the_address_is_fine(tms):
    body = {"awb": tms.add_parcel("DLV1"), "tms_api_key": "test-key"}
    assert browser.post(API + "/", json=body, follow_redirects=False).status_code == 200


def test_a_second_chat_about_a_booked_parcel_does_not_book_again(tms):
    for _ in range(2):
        talk, first = begin(tms.add_parcel("DLV1", language="en") if not tms.parcels else "DLV1")
        tell(talk, "tomorrow evening")
        tell(talk, "yes")
    assert "booked for" in first[0]
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def test_each_chat_answers_in_the_customers_language(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="hi"))
    assert "दिसंबर" in tell(talk, "कल शाम को")[0]
    assert "டிசம்பர்" in tell(talk, "நாளை மாலை")[0]
    assert "Tuesday" in tell(talk, "tomorrow morning please")[0]


@pytest.mark.parametrize(
    "city, language, start", [("Chennai", None, "ta"), ("Patna", None, "hi"), ("Delhi", None, "hinglish"),
                              ("Hyderabad", None, "en"), ("Chennai", "en", "en"), ("Mumbai", "xx", "hinglish")],
)  # fmt: skip
def test_the_first_message_uses_the_known_language_or_the_city(tms, city, language, start):
    talk, _ = begin(tms.add_parcel("DLV1", city=city, language=language))
    with Session() as session:
        assert session.get(Conversation, talk).lang == start


def test_personal_data_never_reaches_the_ai(tms):
    talk, _ = begin(tms.add_parcel("DLV1", reason="ADDRESS_ISSUE"))
    tell(talk, "Address galat hai. Flat 302, Shanti Apartments, SBI ATM ke paas, 400021, call 9000000001")
    sent = " ".join(chat.reader.asked_about)
    assert sent and not any(secret in sent for secret in ("302", "Shanti", "SBI", "400021", "9000000001"))
    with Session() as session:
        assert session.scalars(select(AiRequest.sent)).all() == chat.reader.asked_about


def test_the_chat_goes_on_when_both_ai_services_are_down(tms):
    talk, _ = begin(tms.add_parcel("DLV1", reason="ADDRESS_ISSUE", language="hinglish"))
    answer = tell(talk, "Address galat hai. Flat 302, Shanti Apartments, SBI ATM ke paas, pincode 400021")
    assert "Flat 302, Shanti Apartments" in answer[0]
    tell(talk, "haan sahi hai")
    assert tms.parcels["DLV1"]["address"] == {
        "line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "400021",
    }  # fmt: skip


def test_after_stop_there_is_one_confirmation_and_then_silence(tms):
    talk, _ = begin(tms.add_parcel("DLV1", phone="9000000005"))
    assert len(tell(talk, "STOP")) == 1
    assert tms.parcels["DLV1"]["opted_out"]
    assert tell(talk, "hello?") == [] and tell(talk, "Please bring it around tomorrow evening after office") == []
    assert begin(tms.add_parcel("DLV2", phone="9000000005"))[1] == []  # another parcel, the same person
    assert begin(tms.add_parcel("DLV3", phone="9000000006"))[1] != []


def test_after_stop_in_one_chat_the_other_chats_of_this_person_are_silent_too(tms):
    first, _ = begin(tms.add_parcel("DLV1", phone="9000000005", language="en"))
    second, _ = begin(tms.add_parcel("DLV2", phone="9000000005", language="en"))
    third, _ = begin(tms.add_parcel("DLV3", phone="9000000005", language="en"))
    tell(first, "tomorrow evening")
    tms.down = True
    tell(first, "yes")  # the TMS is slow, so the worker has to answer later
    tell(second, "STOP")
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
        before = session.query(Message).count()
    send_due(accounts.client_for)
    chat.tell_waiting_customers()
    assert chat.customer_is_silent(third) == []  # and no reminder
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]  # what they agreed to is still saved
    with Session() as session:
        assert session.query(Message).count() == before
        assert set(session.scalars(select(Conversation.status))) == {"stopped"}


def test_test_parcels_share_a_phone_so_stop_counts_for_one_parcel(tms):
    talk, _ = begin(tms.add_parcel("DLVS0000AAAA"))
    tell(talk, "STOP")
    assert begin("DLVS0000AAAA")[1] == []
    assert begin(tms.add_parcel("DLVS0000BBBB"))[1] != []


def test_the_outcome_is_saved_before_the_opt_out(tms):
    talk, _ = begin(tms.add_parcel("DLV1"))
    tell(talk, "Send it back and stop messaging me")
    events = [e["event"] for e in tms.parcels["DLV1"]["timeline"]]
    assert events == ["DELIVERY_FAILED", "RTO_CONFIRMED", "CUSTOMER_OPTED_OUT"]


def test_done_is_only_said_after_the_tms_accepted(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    tms.down = True
    assert "Done" not in tell(talk, "yes")[0]  # it says that we still have to save it
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(accounts.client_for)
    chat.tell_waiting_customers()
    chat.tell_waiting_customers()  # the second time there is nothing left to tell
    with Session() as session:
        messages = session.scalars(select(Message.text).where(Message.who == "agent").order_by(Message.id)).all()
    assert "Done" in messages[-1] and len(messages) == 4
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def worker_after(minutes):
    """What the worker does after so many more minutes."""
    with Session.begin() as session:
        for write in session.scalars(select(TmsWrite)):
            write.created_at -= timedelta(minutes=minutes)
            write.next_try_at -= timedelta(minutes=minutes)
    send_due(accounts.client_for)
    chat.tell_waiting_customers()


def agent_said_and_status(talk):
    with Session() as session:
        said = select(Message.text).where(Message.conversation_id == talk, Message.who == "agent").order_by(Message.id)
        return session.scalars(said).all(), session.get_one(Conversation, talk).status


def yes_while_the_tms_is_down(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en", phone="9000000005"))
    tell(talk, "tomorrow evening")
    tms.down = True
    tell(talk, "yes")
    return talk


def test_the_desk_hears_about_a_long_outage_once_and_the_booking_still_arrives(tms):
    talk = yes_while_the_tms_is_down(tms)
    worker_after(20)
    assert agent_said_and_status(talk)[1] == "open"
    worker_after(11)
    said, status = agent_said_and_status(talk)
    assert (said[-1], status) == (say("to_team", "en"), "desk")
    worker_after(120)
    chat.take_over(talk)
    worker_after(10)
    chat.hand_back(talk)
    worker_after(10)
    assert agent_said_and_status(talk) == (said, "desk")  # nobody is told a second time
    tms.down = False
    worker_after(10)
    said, status = agent_said_and_status(talk)
    assert "Done" in said[-1] and status == "done"  # it leaves the desk by itself
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def test_who_asked_for_a_person_stays_with_the_desk_after_the_outage(tms):
    talk = yes_while_the_tms_is_down(tms)
    worker_after(31)
    tell(talk, "I want to talk to a human")
    tms.down = False
    worker_after(10)
    said, status = agent_said_and_status(talk)
    assert "Done" in said[-1] and status == "desk"


def test_who_waits_for_a_person_already_is_not_told_so_again(tms):
    talk = yes_while_the_tms_is_down(tms)
    tell(talk, "I want to talk to a human")
    before = agent_said_and_status(talk)
    worker_after(31)
    assert agent_said_and_status(talk) == before and before[1] == "desk"


def test_a_booking_that_never_arrived_in_time_goes_to_the_desk(tms, monkeypatch):
    talk = yes_while_the_tms_is_down(tms)
    worker_after(31)
    tms.down = False
    monkeypatch.setattr(chat, "now_ist", lambda: datetime(2026, 12, 22, 21, 0, tzinfo=IST))
    worker_after(10)
    said, status = agent_said_and_status(talk)
    assert tms.bookings("DLV1") == [] and "Done" not in said[-1] and status == "desk"
    tell(talk, "tomorrow evening")
    tell(talk, "yes")
    assert agent_said_and_status(talk)[1] == "done"  # a new day works as always


def test_after_a_stop_a_long_outage_is_not_mentioned(tms):
    talk = yes_while_the_tms_is_down(tms)
    tell(talk, "STOP")
    said, _ = agent_said_and_status(talk)
    worker_after(60)
    tms.down = False
    worker_after(60)
    assert agent_said_and_status(talk) == (said, "stopped")
    assert tms.bookings("DLV1") == ["2026-12-22 evening"] and tms.parcels["DLV1"]["opted_out"]


def test_lost_answers_do_not_book_twice(tms):
    tms.lose = 0.5
    for number in range(20):
        talk, _ = begin(tms.add_parcel(f"DLV{number}", language="en"))
        tell(talk, "tomorrow evening")
        tell(talk, "yes")
    assert [len(tms.bookings(f"DLV{number}")) for number in range(20)] == [1] * 20


def test_one_reminder_and_then_the_desk(tms):
    talk, _ = begin(tms.add_parcel("DLV1"))

    def an_hour_passes():
        with Session.begin() as session:
            session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(minutes=61)))
        chat.follow_up_silent_customers()
        with Session() as session:
            return session.query(Message).count(), session.get(Conversation, talk).status

    chat.follow_up_silent_customers()  # too early
    assert an_hour_passes() == (2, "open")
    assert an_hour_passes() == (2, "desk")
    assert an_hour_passes() == (2, "desk")


def test_an_empty_message_means_no_answer(tms):
    talk, _ = begin(tms.add_parcel("DLV1"))
    assert len(tell(talk, " ")) == 1  # the reminder
    assert tell(talk, "") == []
    with Session() as session:
        assert session.scalars(select(Event.kind)).all() == ["chat_open", "chat_desk"]


def test_an_answer_just_before_the_reminder_wins(tms):
    talk, _ = begin(tms.add_parcel("DLV1"))
    assert chat.customer_is_silent(talk, since=utcnow() - timedelta(minutes=1)) == []


def test_an_unexpected_error_still_gives_an_answer_and_calls_the_desk(tms, monkeypatch):
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    monkeypatch.setattr(chat, "decide", None)  # calling it now fails
    answer = tell(talk, "tomorrow evening")
    assert answer == [say("to_team", "en")]
    with Session() as session:
        assert session.get(Conversation, talk).status == "desk"


def test_a_forbidden_word_in_an_address_is_not_repeated(tms):
    talk, _ = begin(tms.add_parcel("DLV1", reason="ADDRESS_ISSUE", language="en"))
    answer = tell(talk, "Address is wrong. House 14, 50% Discount Road, near SBI ATM, 400021")
    assert "Discount" not in answer[0]
    with Session() as session:
        assert session.get(Conversation, talk).status == "desk"


def test_a_testers_key_is_encrypted_and_later_deleted(tms, monkeypatch):
    theirs = FakeTms(today=tms.today)
    monkeypatch.setattr(accounts, "TmsClient", lambda url, key, account: theirs.client(account))
    talk, _ = begin(theirs.add_parcel("DLV1", language="en"), key="secret-tester-key")
    with Session() as session:
        saved = session.scalars(select(GuestAccount)).one()
    assert "secret" not in saved.encrypted_key
    accounts._clients.pop(saved.name)  # a restart: only the database remembers the key
    tell(talk, "tomorrow evening")
    tell(talk, "yes")
    assert theirs.bookings("DLV1") == ["2026-12-22 evening"]
    accounts.forget_old_keys(utcnow() - timedelta(days=7))
    with Session.begin() as session:
        assert session.query(GuestAccount).count() == 1
        session.execute(update(TmsWrite).values(status="pending"))
    accounts.forget_old_keys(utcnow() + timedelta(seconds=1))
    with Session.begin() as session:
        assert session.query(GuestAccount).count() == 1  # a write still needs the key
        session.execute(update(TmsWrite).values(status="done"))
    accounts.forget_old_keys(utcnow() + timedelta(seconds=1))
    with Session() as session:
        assert session.query(GuestAccount).count() == 0


@pytest.mark.parametrize("key", ["key of the first", "key of the second"])
def test_a_tester_can_bring_a_key_of_either_sandbox(tms, monkeypatch, key):
    first, second = FakeTms(today=tms.today), FakeTms(today=tms.today)
    first.only_key, second.only_key = "key of the first", "key of the second"
    monkeypatch.setattr(accounts, "TmsClient", two_sandboxes(first, second))
    right, wrong = (first, second) if key == first.only_key else (second, first)
    for sandbox in (right, wrong):
        sandbox.add_parcel("DLV1", language="en")  # the same number in both, so a mix-up would show
    talk, _ = begin("DLV1", key=key)
    tell(talk, "tomorrow evening")
    del accounts._clients[next(name for name in accounts._clients if name != "own")]  # a restart before the yes
    assert "Done" in tell(talk, "yes")[0]
    assert right.bookings("DLV1") == ["2026-12-22 evening"] and wrong.bookings("DLV1") == []


def test_a_key_that_no_sandbox_knows_gets_a_clear_error(tms, monkeypatch):
    first, second = FakeTms(), FakeTms()
    first.only_key = second.only_key = "another key"
    monkeypatch.setattr(accounts, "TmsClient", two_sandboxes(first, second))
    answer = browser.post(API, json={"awb": "DLV1", "tms_api_key": "wrong key"})
    assert answer.status_code == 400 and "UNAUTHORIZED" in answer.json()["detail"]
    assert "wrong key" not in answer.text
    with Session() as session:
        assert session.query(GuestAccount).count() == 0  # a key that does not work is not kept


def test_our_own_key_may_be_from_either_sandbox_too():
    assert [sandbox.base_url.host for sandbox in accounts._clients["own"]._sandboxes] == ["tms.test", "second.test"]


def test_clear_errors_for_testers(tms):
    assert browser.post(API, json={"awb": "NOPE", "tms_api_key": "test-key"}).status_code == 404
    assert browser.post(f"{API}/nope/messages", json={"text": "hi"}).status_code == 404
    tms.down = True
    assert browser.post(API, json={"awb": "DLV1", "tms_api_key": "test-key"}).status_code == 503


# Found with the sample chats and the hard test chats on 25 December


def test_anger_is_not_a_stop_but_an_angry_stop_is(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en", phone="9000000011"))
    assert tell(talk, "You useless idiots, stop wasting my time") == [say("close_politely", "en")]
    assert not tms.parcels["DLV1"]["opted_out"]
    assert tell(talk, "Useless idiots, stop messaging me") == [say("stopped", "en")]
    assert tms.parcels["DLV1"]["opted_out"]


def test_no_phone_calls_is_not_a_stop(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="hinglish", phone="9000000013"))
    assert "23 December" in tell(talk, "call mat karna, msg hi thik hai. parso subah le aana")[0]
    assert not tms.parcels["DLV1"]["opted_out"]


def test_a_clear_sentence_wins_when_the_ai_calls_the_day_past(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="hi"))
    assert "22 दिसंबर, शाम" in tell(talk, "माफ़ कीजिए, फ़ोन बंद था। कल शाम को भेज दीजिए।")[0]
    assert "22 December, dopahar" in tell(talk, "Main ghar pe nahi tha, kal dopahar theek hai")[0]
    talk, _ = begin(tms.add_parcel("DLV2", language="hinglish"))
    assert "sahi hai?" not in tell(talk, "kal subah koi aaya hi nahi, jhooth likha hai")[0]  # that was yesterday


def test_a_clock_time_next_to_shaam_does_not_hide_the_day(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="hinglish"))
    assert "22 December, shaam" in tell(talk, "Office mein tha, kal shaam 7 baje ke baad aa jana")[0]


def test_a_day_that_the_mask_hides_is_looked_up_and_never_guessed(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="hinglish"))
    assert "22 December, shaam" in tell(talk, "mangal ko shaam mein aao")[0]
    assert "23 दिसंबर, शाम" in tell(talk, "तेईस तारीख को शाम को आइए")[0]
    talk, _ = begin(tms.add_parcel("DLV2", language="hinglish"))
    answer = tell(talk, "Pongal ko shaam mein aao")[0]  # no day we know, so we ask for one
    assert "sahi hai?" not in answer and "kaunsa din" in answer


def test_a_time_that_the_ai_misses_is_found_when_we_asked_for_one(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow")
    assert "22 December, afternoon" in tell(talk, "Nobody came again, very disappointing. Around 3 pm please")[0]


def test_unsubscribe_is_never_off_topic(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en", phone="9000000014"))
    assert tell(talk, "Unsubscribe me. I never agreed to this") == [say("stopped", "en")]


def test_a_stop_counts_in_a_language_we_do_not_speak(tms):
    talk, _ = begin(tms.add_parcel("DLV1", phone="9000000012"))
    assert len(tell(talk, "મને હવે કોઈ મેસેજ ના મોકલો")) == 1
    assert tms.parcels["DLV1"]["opted_out"] and tell(talk, "hello?") == []


def test_when_the_ai_finds_nothing_our_word_lists_look_again(tms):
    talk, _ = begin(tms.add_parcel("DLV1", reason="COD_NOT_READY", language="ta"))
    tell(talk, "ஆன்லைனில் செலுத்தலாமா?")
    tell(talk, "ஆம்")
    assert tms.parcels["DLV1"]["payment_mode"] == "PREPAID_PENDING"


@pytest.mark.parametrize(
    "text",
    [
        "cash nahi hai abhi, upi se kar du?",
        "nahi cash nahi hai, card se de dunga",
        "नकद नहीं है, यूपीआई से दे दूँ?",
        "cash not ready, card?",
    ],
)
def test_no_cash_but_upi_means_online_even_if_the_ai_reads_a_no(tms, text):
    talk, _ = begin(tms.add_parcel("DLV1", reason="COD_NOT_READY", language="hinglish"))
    tell(talk, text)
    tell(talk, "haan")
    assert tms.parcels["DLV1"]["payment_mode"] == "PREPAID_PENDING"


@pytest.mark.parametrize("text", ["upi nahi hai, cash dunga", "cash nahi hai abhi"])
def test_nobody_is_switched_to_online_who_did_not_ask(tms, text):
    talk, _ = begin(tms.add_parcel("DLV1", reason="COD_NOT_READY", language="hinglish"))
    assert "December" in tell(talk, text)[0]  # it asks for a day
    tell(talk, "haan")
    assert tms.parcels["DLV1"]["payment_mode"] == "COD"


def test_a_message_of_unknown_words_does_not_go_to_the_ai(tms):
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    assert "did not understand" in tell(talk, "asdfkj")[0]
    assert chat.reader.asked_about == []


def test_only_the_house_number_changes(tms):
    talk, _ = begin(tms.add_parcel("DLV1", reason="ADDRESS_ISSUE", language="hi"))
    tell(talk, "पता गलत है। मकान नंबर 27, तिलक रोड, डाकघर के पास, पिनकोड 400028")
    assert "मकान नंबर 72, तिलक रोड" in tell(talk, "अरे 72 नंबर है, 27 नहीं")[0]


# Found on 26 December, when we played the jury


def test_a_stop_beside_an_insult_or_alone_counts_even_if_the_ai_misses_it(tms, monkeypatch):
    missed = {
        "bhenchod STOP": Form(manner="abusive", wants=["new_address"], language="hinglish"),
        "Remove my number from your list": Form(wants=["person"]),
        "unsubscribe me please": Form(manner="off_topic"),
        "never contact me again": Form(),
    }
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | missed)
    for number, text in enumerate(missed):
        talk, _ = begin(tms.add_parcel(f"DLV{number}", language="en", phone=f"90000001{number:02}"))
        tell(talk, text)
        assert tms.parcels[f"DLV{number}"]["opted_out"], text
        assert tell(talk, "hello?") == []


def test_a_wrong_number_and_a_wish_for_a_call_go_to_a_person(tms, monkeypatch):
    texts = ["Wrong number, I am not this person", "my number is [PHONE1], call me", "mujhe call karo"]
    misread = {text: Form(manner="off_topic") for text in texts}
    misread["galat number hai"] = Form(wants=["who_are_you"], language="hinglish")
    misread["call me when you come tomorrow evening"] = Form(
        days=[Day(word="tomorrow", means="tomorrow", when="future")], slot="evening"
    )
    texts.append("galat number hai")
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | misread)
    for number, text in enumerate(texts):
        talk, _ = begin(tms.add_parcel(f"DLV{number}", language="en", phone=f"90000004{number:02}"))
        said = tell(talk, text.replace("[PHONE1]", "nine eight seven six five four three two one zero"))
        assert said[0] in (say("to_team", "en"), say("to_team", "hinglish")), text
    talk, _ = begin(tms.add_parcel("DLV9", language="en", phone="9000000409"))
    assert tell(talk, "don't call me") != [say("to_team", "en")]
    assert "evening" in tell(talk, "call me when you come tomorrow evening")[0]


def test_the_word_stop_in_another_sense_is_not_an_opt_out(tms, monkeypatch):
    others = {
        "[ADDRESS1], near the [LANDMARK1]": Form(  # what the AI sees of the first message below
            wants=["new_address"], address=Address(line1="[ADDRESS1]", landmark="[LANDMARK1]")
        ),
        "please don't stop": Form(),
        "You did not contact me before coming": Form(manner="abusive"),
        "is my parcel at main STOP?": Form(wants=["parcel_status"]),
        "what the fuck, bring it tomorrow evening to main STOP": Form(
            days=[Day(word="tomorrow", means="tomorrow", when="future")], slot="evening", manner="abusive"
        ),
    }
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | others)
    talk, _ = begin(tms.add_parcel("DLV1", "ADDRESS_ISSUE", language="en", phone="9000000201"))
    assert tell(talk, "Flat 5, near the last stop") == [say("ask_pincode", "en")]
    tell(talk, "please don't stop")
    tell(talk, "You did not contact me before coming")
    tell(talk, "is my parcel at main STOP?")
    tell(talk, "what the fuck, bring it tomorrow evening to main STOP")
    assert not tms.parcels["DLV1"]["opted_out"]


def test_questions_that_the_ai_takes_for_something_else(tms, monkeypatch):
    # What the AI really answered to these.
    others = {
        "who ordered this? what is inside?": Form(wants=["who_are_you", "parcel_status"]),
        "I already paid online when I ordered!": Form(wants=["pay_online"]),
        "I will pay online now": Form(wants=["pay_online"]),
    }
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | others)
    talk, _ = begin(tms.add_parcel("DLV1", "CUSTOMER_REFUSED", language="en", phone="9000000501", customer="Kavya Rao"))
    assert "in the name of Kavya. Inside: Kurta." in tell(talk, "who ordered this? what is inside?")[0]
    talk, _ = begin(tms.add_parcel("DLV2", "COD_NOT_READY", language="en", phone="9000000502"))
    assert tell(talk, "I already paid online when I ordered!") == [say("to_team", "en")]
    talk, _ = begin(tms.add_parcel("DLV3", "COD_NOT_READY", language="en", phone="9000000503"))
    assert "Online payment" in tell(talk, "I will pay online now")[0]


def test_strong_abuse_ends_politely_also_without_an_ai(tms):
    for number, (text, lang) in enumerate(
        [("madarchod", "hinglish"), ("fuck off", "en"), ("मादरचोद", "hi"), ("போடா நாயே", "ta")]
    ):
        talk, _ = begin(tms.add_parcel(f"DLV{number}", language=lang, phone=f"90000003{number:02}"))
        assert tell(talk, text) == [say("close_politely", lang)]
        assert tell(talk, text) == []  # only once


def test_an_insult_that_the_ai_misses_ends_politely_too(tms, monkeypatch):
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | {"no no, fuck this": Form(answer="no")})
    talk, _ = begin(tms.add_parcel("DLV1", language="en", phone="9000000601"))
    assert tell(talk, "no no, fuck this") == [say("close_politely", "en")]


# A yes. Without it nothing is saved, and a return and an opt-out cannot be undone. Found on 27 December


def test_a_parcel_goes_back_only_after_a_clear_yes(tms, monkeypatch):
    # What the AI really answered. It found nothing in the first four, so our word lists had a look at them, too.
    unclear = {
        "wait, let me ask my brother before you return it": Form(),
        "ok wait": Form(),
        "ok, what is in the parcel?": Form(),
        "return mat karo": Form(language="hinglish"),
        "return cancel karo": Form(wants=["return"], language="hinglish"),
        "nahi nahi return mat karo": Form(answer="no", wants=["return"], language="hinglish"),
        "haan chahiye": Form(answer="yes", language="hinglish"),
        "stop the return": Form(wants=["stop_messages"]),
        "stop the return please": Form(answer="no", wants=["return", "stop_messages"]),
        "yes my brother wants it, and stop messaging me": Form(answer="yes", wants=["delivery", "stop_messages"]),
    }
    without_ai = ["yes, my brother ordered it", "haan bhai ne mangaya tha", "ஆமா, என் தம்பி ஆர்டர் பண்ணான்", "yes you idiots"]
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | unclear)
    for number, text in enumerate([*unclear, *without_ai]):
        awb = tms.add_parcel(f"DLV{number}", "CUSTOMER_REFUSED", language="en", phone=f"90000007{number:02}")
        talk, _ = begin(awb)
        assert "Shall we send the parcel back" in tell(talk, "no")[-1]
        tell(talk, text)
        assert tms.parcels[awb]["status"] != "RTO_CONFIRMED", text
        assert tms.parcels[awb]["opted_out"] == ("stop messaging" in text), text
        if not tms.parcels[awb]["opted_out"]:
            tell(talk, "yes")
            assert tms.parcels[awb]["status"] == "RTO_CONFIRMED", text


def test_who_insists_gets_the_return_at_once(tms):
    insisting = ["I never ordered this!", "no, take it back", "nahi chahiye, wapas le jao", "வேண்டாம், திருப்பி அனுப்புங்கள்"]
    for number, text in enumerate(insisting):
        awb = tms.add_parcel(f"DLV{number}", "CUSTOMER_REFUSED", language="en", phone=f"90000010{number:02}")
        talk, _ = begin(awb)
        tell(talk, "no")
        tell(talk, text)
        assert tms.parcels[awb]["status"] == "RTO_CONFIRMED", text
    assert chat.reader.asked_about == []  # we know every word, so we need no AI


def test_who_only_wants_it_gone_does_not_hear_the_name_again(tms, monkeypatch):
    refusal = {"no idea who ordered this, take it back": Form(wants=["return"])}
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | refusal)
    talk, _ = begin(tms.add_parcel("DLV1", "CUSTOMER_REFUSED", language="en", phone="9000000602"))
    assert "in the name of Test" in tell(talk, "no")[0]
    assert tell(talk, "no idea who ordered this, take it back") == [say("confirm_return", "en", brand="Wakefit")]


def test_a_longer_yes_that_names_the_return_or_a_stop_is_clear(tms, monkeypatch):
    clear = {
        "yes, just take the damn thing": Form(answer="yes", wants=["return"], manner="abusive"),
        "yes and stop messaging me": Form(answer="yes", wants=["return", "stop_messages"]),
    }
    without_ai = ["haan isko return kar dena", "yes, no more messages please"]
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | clear)
    for number, text in enumerate([*clear, *without_ai]):
        awb = tms.add_parcel(f"DLV{number}", "CUSTOMER_REFUSED", language="en", phone=f"90000008{number:02}")
        talk, _ = begin(awb)
        tell(talk, "no")
        tell(talk, text)
        assert tms.parcels[awb]["status"] == "RTO_CONFIRMED", text
        assert tms.parcels[awb]["opted_out"] == ("messag" in text), text


def test_ok_wait_books_nothing_but_a_longer_yes_does(tms, monkeypatch):
    answers = {"ok let me check with my wife first": Form(), "yes thats all good": Form(answer="yes")}
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | answers)
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    assert "Is this right" in tell(talk, "ok let me check with my wife first")[-1]
    assert tms.bookings("DLV1") == []
    tell(talk, "yes thats all good")
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def test_where_the_ai_finds_nothing_our_no_and_its_language_still_count(tms, monkeypatch):
    nothing = {"nahi [UNKNOWN1]": Form(language="hinglish"), "[UNKNOWN1] parcel [UNKNOWN2]": Form(language="other")}
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | nothing)
    talk, _ = begin(tms.add_parcel("DLV1", "CUSTOMER_REFUSED", language="hinglish", phone="9000000911"))
    assert say("confirm_return", "hinglish", brand="Wakefit") in tell(talk, "nahi re baba")[-1]
    talk, _ = begin(tms.add_parcel("DLV2", language="hi", phone="9000000912"))
    assert tell(talk, "amar parcel kothay") == [say("other_language", "hi")]  # Bengali


def test_a_driver_who_did_not_stop_is_no_opt_out(tms, monkeypatch):
    complaints = {"your driver didn't stop": Form(), "where did he stop?": Form(manner="off_topic")}
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | complaints)
    talk, _ = begin(tms.add_parcel("DLV1", language="en", phone="9000000901"))
    for text in [*complaints, "the van won't stop!"]:  # the last one without an AI
        tell(talk, text)
    assert not tms.parcels["DLV1"]["opted_out"]
    assert tell(talk, "tomorrow evening") != []


def test_the_name_goes_to_the_customer_but_never_to_the_ai(tms):
    awb = tms.add_parcel("DLV1", "CUSTOMER_REFUSED", "Customer says not ordered", "en", customer="Kavya Sharma")
    talk, first = begin(awb)
    assert "in the name of Kavya. Inside: Kurta." in first[0] and "Sharma" not in first[0]
    tell(talk, "Kavya is my sister, I have no idea what she wants")
    assert not any("Kavya" in text for text in chat.reader.asked_about)
