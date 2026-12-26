"""The customer page: a stranger plays a customer without a login, and the limits protect the TMS and the AI money."""

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import accounts, customer, main, metrics
from app.db import Session, utcnow
from app.intake import Intake
from app.models import AiRequest, Conversation, Message, Ndr, SiteChat, TmsWrite
from tests.test_chat import begin, chat, tell, tms  # noqa: F401  (tms is a fixture)
from tests.test_console import click, desk, found, get, said, visitor  # noqa: F401  (desk is a fixture)

pytestmark = pytest.mark.usefixtures("tms")
EVENTS = Path(__file__).parent.parent / "pilot-pack" / "ndr_events.jsonl"


@pytest.fixture
def many(monkeypatch):
    """No limits, for tests about something else."""
    for name in ("NEW_CHATS", "MESSAGES", "AI_QUESTIONS"):
        monkeypatch.setattr(customer, name, [])


def start(browser, reason="CUSTOMER_NOT_REACHABLE", lang="en") -> str:
    """Press the button on the start page. Returns the id of the chat."""
    answer = browser.post("/", data={"reason": reason, "lang": lang})
    assert answer.status_code == 303, answer.text
    return answer.headers["location"].removeprefix("/chat/")


def write(browser, talk, text) -> str:
    """Send a message as the customer. Returns the page after it."""
    assert browser.post(f"/chat/{talk}", data={"text": text}).headers["location"] == f"/chat/{talk}"
    return browser.get(f"/chat/{talk}").text


def count_of(table) -> int:
    with Session() as session:
        return session.query(table).count()


def awb_of(talk) -> str:
    return get(talk).awb


# A visitor plays a customer


def test_a_stranger_books_a_delivery_with_one_button_and_a_chat(tms):  # noqa: F811
    stranger = visitor()
    assert "Play this customer" in stranger.get("/").text
    talk = start(stranger)
    assert "Wakefit" in stranger.get(f"/chat/{talk}").text
    write(stranger, talk, "tomorrow evening")
    assert tms.bookings(awb_of(talk)) == []
    assert "Tuesday, 22 December" in write(stranger, talk, "Yes")
    assert tms.bookings(awb_of(talk)) == ["2026-12-22 evening"]


def test_every_reason_and_language_of_the_lists_works(tms, many, desk):  # noqa: F811
    tms.add_parcel("DLV1", brand="Plum", hours_ago=50)  # the two lists stand on the page of a brand
    Intake(accounts.client_for("own"), clock=tms.clock).read_list()
    stranger = visitor()
    page = desk.get("/console/brands?brand=Plum").text
    reasons, langs = (re.findall(r'<option value="(\w+)"', part) for part in page.split('name="lang"'))
    assert len(reasons) == 5 and set(langs) == {"en", "hi", "hinglish", "ta"}
    for reason in reasons:
        talk = get(start(stranger, reason, "ta"))
        assert talk.ndr["reason_code"] == reason and talk.lang == "ta"
    assert len(set(said("agent"))) == 5  # each reason has its own first message
    for lang in langs:
        assert get(start(stranger, lang=lang)).lang == lang


def test_only_our_own_reasons_and_languages(tms):  # noqa: F811
    assert visitor().post("/", data={"reason": "NONSENSE", "lang": "en"}).status_code == 400
    assert visitor().post("/", data={"reason": "ADDRESS_ISSUE", "lang": "xx"}).status_code == 422
    assert tms.parcels == {}


def test_the_buttons_for_a_quick_answer(many):
    stranger = visitor()

    def buttons(page):
        return re.findall(r'name="text" value="(.*?)"', page)

    talk = start(stranger, "CUSTOMER_REFUSED", "hi")
    assert buttons(stranger.get(f"/chat/{talk}").text) == ["हाँ", "नहीं", ""]
    talk = start(stranger, lang="en")
    assert buttons(stranger.get(f"/chat/{talk}").text) == [""]  # "which day?" has no yes or no
    write(stranger, talk, "asdf qwer")
    assert buttons(write(stranger, talk, "asdf qwer"))[:2] == ["1", "2"]
    assert "22 December" in write(stranger, talk, "1")


def test_when_we_ask_for_an_address_the_page_names_pincodes_that_work(many):
    stranger = visitor()
    page = stranger.get(f"/chat/{start(stranger, 'ADDRESS_ISSUE')}").text
    named = set(re.findall(r"\d{6}", page[page.index("These work:") :].split("</p>")[0]))
    assert len(named) == 4 and named <= {
        json.loads(line)["address"]["pincode"] for line in EVENTS.open(encoding="utf-8")
    }
    talk = start(stranger, "CUSTOMER_NOT_REACHABLE")
    assert "These work:" not in stranger.get(f"/chat/{talk}").text  # here we ask for a day


def test_every_yes_and_no_button_is_understood_without_ai():
    source = main.Path(customer.__file__).with_name("templates").joinpath("chat.html").read_text(encoding="utf-8")
    words = re.search(r"YES_NO = (\{.*\}) %", source)[1]
    for yes, no in eval(words).values():
        assert chat.rules.read_simple(yes, "confirm").answer == "yes"
        assert chat.rules.read_simple(no, "confirm").answer == "no"


def test_saying_nothing_gives_one_reminder_and_then_the_desk():
    stranger = visitor()
    talk = start(stranger)
    write(stranger, talk, "")
    assert len(said("agent")) == 2 and get(talk).status == "open"
    page = write(stranger, talk, "  ")
    assert len(said("agent")) == 2 and get(talk).status == "desk" and "Say nothing" not in page
    assert "waits for a person" in page
    assert said("customer") == []


# What the page shows


def test_no_phone_number_and_no_old_address(tms):  # noqa: F811
    stranger = visitor()
    talk = start(stranger, "ADDRESS_ISSUE")
    page = stranger.get(f"/chat/{talk}").text
    ndr = get(talk).ndr
    for secret in (ndr["customer"]["phone"], ndr["customer"]["phone"][-4:], ndr["address"]["line1"], "400013"):
        assert secret not in page


def test_what_the_customer_writes_is_only_text():
    stranger = visitor()
    talk = start(stranger)
    page = write(stranger, talk, "<script>alert(1)</script><img src=x onerror=alert(2)>")
    assert "&lt;script&gt;alert(1)" in page and "<script>alert" not in page and "<img" not in page
    assert "default-src 'self'" in stranger.get(f"/chat/{talk}").headers["content-security-policy"]


def test_only_chats_from_our_page_can_be_read_here(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    for unknown in (talk, "nonsense"):
        assert visitor().get(f"/chat/{unknown}").status_code == 404
        assert visitor().post(f"/chat/{unknown}", data={"text": "hi"}).status_code == 404
    assert said("customer") == []


def test_forms_from_other_sites_are_refused(tms):  # noqa: F811
    stranger = visitor()
    talk = start(stranger)
    evil = {"origin": "https://evil.example"}
    form = {"reason": "ADDRESS_ISSUE", "lang": "en"}
    assert stranger.post("/", data=form, headers=evil).status_code == 403
    assert stranger.post(f"/chat/{talk}", data={"text": "STOP"}, headers=evil).status_code == 403
    assert len(tms.parcels) == 1 and get(talk).status == "open"


def test_after_a_stop_one_confirmation_and_then_silence(tms):  # noqa: F811
    stranger = visitor()
    talk = start(stranger)
    page = write(stranger, talk, "STOP")
    assert len(said("agent")) == 2 and "You said STOP" in page
    for text in ("hello?", "tomorrow evening", "", "STOP"):
        write(stranger, talk, text)
    assert len(said("agent")) == 2 and tms.parcels[awb_of(talk)]["opted_out"]


# The same chat at the desk


def test_the_desk_takes_over_and_the_customer_reads_it(desk):  # noqa: F811
    stranger = visitor()
    talk = start(stranger)
    page = stranger.get(f"/chat/{talk}").text
    link = f"/console/parcels/own/{awb_of(talk)}?chat={talk}"
    assert link in page and "Take over" in desk.get(link).text
    click(desk, talk, "take-over")
    click(desk, talk, "message", text="Ravi here, I am calling the courier")
    page = stranger.get(f"/chat/{talk}").text
    assert "Ravi here, I am calling the courier" in page and "A person from our team" in page
    before = len(said("agent"))
    write(stranger, talk, "thank you")
    assert len(said("agent")) == before


def test_the_console_marks_them_and_keeps_the_three_sources_apart(tms, desk):  # noqa: F811
    tms.add_parcel("OURS")
    tms.add_parcel("OLD", hours_ago=50)
    Intake(accounts.client_for("own"), clock=tms.clock).read_list()
    accounts._clients[accounts.client_for_key("guest").account] = tms.client(accounts.client_for_key("guest").account)
    begin(tms.add_parcel("GUEST"), key="guest")
    talk = start(visitor())
    mine = awb_of(talk)
    assert found(desk) == [mine, "GUEST", "OURS", "OLD"]
    assert found(desk, "?source=site") == [mine]
    assert found(desk, "?source=test") == ["GUEST"]
    assert found(desk, "?source=tms") == ["OURS", "OLD"]
    assert desk.get("/console").text.count('"tag">Site visitor') == 1
    assert desk.get("/console").text.count('"tag">Test chat') == 1
    assert '"tag">Site visitor' in desk.get(f"/console/parcels/own/{mine}").text
    assert '"tag">' not in desk.get("/console/parcels/own/OURS").text
    assert [len(metrics.cases(source)) for source in ("", "site", "test", "tms")] == [3, 1, 1, 1]


# Our polling finds the same parcel


def test_we_are_first_and_the_polling_comes_later(tms):  # noqa: F811
    talk = start(visitor())
    Intake(accounts.client_for("own"), clock=tms.clock).read_list()
    assert (count_of(Conversation), count_of(Ndr), count_of(Message)) == (1, 1, 1)
    with Session() as session:
        assert session.scalar(select(Ndr.conversation_id)) == talk


def test_the_polling_is_first_and_we_use_its_chat(tms, monkeypatch):  # noqa: F811
    client = accounts.client_for("own")
    ask_tms = client.get_ndr

    def polling_first(awb, **more):
        Intake(client, clock=tms.clock).read_list()
        return ask_tms(awb, **more)

    monkeypatch.setattr(client, "get_ndr", polling_first)
    talk = start(visitor())
    assert (count_of(Conversation), count_of(Ndr), count_of(Message)) == (1, 1, 1)
    with Session() as session:
        assert session.scalar(select(Ndr.conversation_id)) == talk == session.scalar(select(SiteChat.conversation_id))


def test_both_at_the_same_moment_make_one_chat(tms, monkeypatch):  # noqa: F811
    from app import intake

    client, together, real = accounts.client_for("own"), threading.Barrier(2, timeout=10), intake.start_chat

    def at_the_same_moment(*args):
        together.wait()  # both have looked, and both saw nothing
        return real(*args)

    monkeypatch.setattr(intake, "start_chat", at_the_same_moment)
    ask_tms = client.get_ndr
    with ThreadPoolExecutor(1) as pool:

        def polling_too(awb, **more):
            ndr = ask_tms(awb, **more)
            pool.submit(intake.take_in, client, ndr)
            return ndr

        monkeypatch.setattr(client, "get_ndr", polling_too)
        talk = start(visitor())
    assert (count_of(Conversation), count_of(Ndr), count_of(Message)) == (1, 1, 1)
    assert get(talk) is not None


# The limits


def from_address(address) -> TestClient:
    browser = visitor()
    browser.headers["x-real-ip"] = address
    return browser


def later(minutes) -> None:
    """Make everything so far older."""
    with Session.begin() as session:
        for table in (SiteChat, Message, AiRequest):
            for row in session.scalars(select(table)):
                row.at -= timedelta(minutes=minutes)


def test_a_visitor_can_open_only_some_chats(tms, monkeypatch):  # noqa: F811
    monkeypatch.setattr(customer, "NEW_CHATS", [(customer.MINUTE, 2, 3), (customer.HOUR, 3, 9)])
    one, two = from_address("1.1.1.1"), from_address("2.2.2.2")
    start(one), start(one)
    refused = one.post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"})
    assert (
        refused.status_code == 429 and "No new chat right now" in refused.text and "Play this customer" in refused.text
    )
    assert len(tms.parcels) == 2
    start(two)  # another visitor still can
    assert two.post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"}).status_code == 429  # the whole site is full
    later(minutes=2)
    start(one)
    later(minutes=2)
    assert one.post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"}).status_code == 429  # three in this hour
    later(minutes=60)
    start(one)


def test_ten_clicks_at_once_are_counted_as_ten(tms, monkeypatch):  # noqa: F811
    monkeypatch.setattr(customer, "NEW_CHATS", [(customer.MINUTE, 3, 9)])
    browser = visitor()
    with ThreadPoolExecutor(8) as pool:
        form = {"reason": "ADDRESS_ISSUE", "lang": "en"}
        answers = list(pool.map(lambda _: browser.post("/", data=form).status_code, range(8)))
    assert sorted(answers) == [303] * 3 + [429] * 5 and len(tms.parcels) == 3


def test_all_new_chats_together_leave_most_tms_calls_free():
    minute = next(for_all for time, _, for_all in customer.NEW_CHATS if time == customer.MINUTE)
    assert minute * 2 <= accounts.client_for("own").limiter.limit / 2


def test_a_tms_that_is_down_gives_a_friendly_page_and_counts(tms):  # noqa: F811
    tms.down = True
    before = tms.clock.now
    answer = visitor().post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"})
    assert answer.status_code == 503 and "No new chat right now" in answer.text and "Play this customer" in answer.text
    assert tms.clock.now - before < 20  # nobody waits a minute for this
    assert count_of(SiteChat) == 1 and count_of(Conversation) == 0


def test_a_tms_that_goes_down_after_making_the_parcel(tms, monkeypatch):  # noqa: F811
    client = accounts.client_for("own")
    make = client.make_test_parcel

    def make_and_go_down(*args, **more):
        awb = make(*args, **more)
        tms.down = True
        return awb

    monkeypatch.setattr(client, "make_test_parcel", make_and_go_down)
    before = tms.clock.now
    answer = visitor().post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"})
    assert answer.status_code == 503 and "does not answer" in answer.text
    assert tms.clock.now - before < 30
    assert count_of(SiteChat) == 1 and count_of(Conversation) == 0  # it counts for the limit too


def test_a_tms_that_accepts_no_changes_does_not_keep_the_visitor_waiting(tms):  # noqa: F811
    stranger = visitor()
    talk = start(stranger)
    write(stranger, talk, "tomorrow evening")
    tms.down, before = True, tms.clock.now
    page = write(stranger, talk, "yes")
    assert tms.clock.now - before < 20 and "does not accept the change right now" in page and "Done" not in page
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow()))
    for job in main.JOBS[:2]:  # the worker sends it later, and tells the customer
        job()
    page = stranger.get(f"/chat/{talk}").text
    assert "Done" in page and "does not accept" not in page
    assert tms.bookings(awb_of(talk)) == ["2026-12-22 evening"]


def test_a_visitor_can_send_only_some_messages_but_a_stop_always_works(tms, monkeypatch):  # noqa: F811
    monkeypatch.setattr(customer, "MESSAGES", [(customer.MINUTE, 2, 3)])
    one, two = from_address("1.1.1.1"), from_address("2.2.2.2")
    first, second = start(one), start(two)
    write(one, first, "tomorrow evening"), write(one, first, "yes")
    refused = one.post(f"/chat/{first}", data={"text": "hello"})
    assert refused.status_code == 429 and "Not sent" in refused.text and "hello" not in said("customer")
    write(two, second, "hello")  # another visitor still can
    assert two.post(f"/chat/{second}", data={"text": "hello"}).status_code == 429  # the whole site is full
    write(two, second, "STOP")
    assert get(second).status == "stopped" and tms.parcels[awb_of(second)]["opted_out"]
    assert two.post(f"/chat/{second}", data={"text": "STOP"}).status_code == 429  # but only the first one


def test_after_the_ai_of_the_day_only_the_word_lists_read(tms, monkeypatch):  # noqa: F811
    monkeypatch.setattr(customer, "AI_QUESTIONS", [(customer.DAY, 1, 2)])
    one, two, three = (from_address(f"{n}.{n}.{n}.{n}") for n in (1, 2, 3))
    hard = "kindly schedule it for tomorrow in the evening hours"
    talks = [start(browser) for browser in (one, two, three)]
    for browser, talk in zip((one, one, two, three), (talks[0], talks[0], talks[1], talks[2])):
        write(browser, talk, hard)
    assert len(chat.reader.asked_about) == 2 == count_of(AiRequest)  # one for each visitor, two for all
    assert "22 December" in said("agent")[-1]  # the word lists understood it
    begin_id, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(begin_id, hard)
    assert len(chat.reader.asked_about) == 3  # the test endpoints still have the AI


def test_no_limit_touches_the_test_endpoints(tms, monkeypatch):  # noqa: F811
    for name in ("NEW_CHATS", "MESSAGES", "AI_QUESTIONS"):
        monkeypatch.setattr(customer, name, [(customer.DAY, 0, 0)])
    monkeypatch.setattr(customer, "_places", threading.BoundedSemaphore(1))
    customer._places.acquire()
    assert visitor().post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"}).status_code == 429
    for number in range(8):
        talk, first = begin(tms.add_parcel(f"DLV{number}", language="en"))
        assert len(first) == 1 and "22 December" in tell(talk, "tomorrow evening")[0]
        assert len(tell(talk, "yes")) == 1 and len(tms.bookings(f"DLV{number}")) == 1


def test_when_all_places_are_taken_nothing_is_done(tms, monkeypatch):  # noqa: F811
    browser = visitor()
    talk = start(browser)
    monkeypatch.setattr(customer, "_places", threading.BoundedSemaphore(2))
    with customer._place() as first, customer._place() as second, customer._place() as third:
        assert (first, second, third) == (True, True, False)
        assert browser.post("/", data={"reason": "ADDRESS_ISSUE", "lang": "en"}).status_code == 429
        assert browser.post(f"/chat/{talk}", data={"text": "hello"}).status_code == 429
    assert len(tms.parcels) == 1 and said("customer") == []
    write(browser, talk, "hello")  # the places are free again


def test_we_do_not_save_the_address_of_a_visitor():
    start(from_address("203.0.113.7"))
    with Session() as session:
        saved = session.scalar(select(SiteChat.visitor))
    assert "203" not in saved[:3] and "." not in saved and len(saved) == 64
    assert saved != customer.hashlib.sha256(b"203.0.113.7").hexdigest()  # needs our secret


def test_old_chats_do_not_count_for_ever():
    start(visitor())
    with Session.begin() as session:
        session.execute(update(SiteChat).values(at=utcnow() - timedelta(days=2)))
    with Session() as session:
        assert not customer._too_many(session, "x", [(customer.DAY, 1, 1)], SiteChat)
