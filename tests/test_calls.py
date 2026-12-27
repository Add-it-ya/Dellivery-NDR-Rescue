"""Who gets a call, how it begins and how it ends. A stand-in plays Bolna, so no phone ever rings here."""

from datetime import datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select, update

from app import accounts, calls, chat, cost, customer
from app.chat import follow_up_silent_customers
from app.dates import IST
from app.db import Session, utcnow
from app.models import CallNumber, Conversation, Event, PhoneCall
from tests.test_chat import tms  # noqa: F401  (a fixture)
from tests.test_console import get, visitor
from tests.test_customer import many, start, write  # noqa: F401  (many is a fixture)

pytestmark = pytest.mark.usefixtures("tms")
BUTTON = "Don't reply for hours or days"
MY_PHONE = "98111 22333"


class FakeBolna:
    def __init__(self):
        self.asked, self.reports, self.broken = [], {}, False

    def __call__(self, method, path, body=None):
        if self.broken:
            return None
        if method == "GET":
            return self.reports.get(path.removeprefix("/executions/"), {"status": "in-progress"})
        self.asked.append((path, body))
        number = f"b{len(self.asked)}"
        return {"run_id": number, "sip_password": "short"} if path == "/web-call/session" else {"execution_id": number}

    @property
    def code(self):
        """The code as the visitor hears it."""
        words = self.asked[-1][1]["user_data"]["opening"].split("है, ")[1].split("।")[0].split(", ")
        return "".join(str(calls.SPOKEN_DIGITS.index(word)) for word in words)


@pytest.fixture
def bolna(monkeypatch, many):  # noqa: F811
    for name, value in (
        ("voice_key", SecretStr("v")), ("bolna_api_key", SecretStr("b")),
        ("bolna_agent", "talks"), ("bolna_code_agent", "code"), ("bolna_number", "+918000000000"),
    ):  # fmt: skip
        monkeypatch.setattr(calls.settings, name, value)
    fake = FakeBolna()
    monkeypatch.setattr(calls, "_ask_bolna", fake)
    return fake


def silent(browser, talk, hours=48):
    browser.post(f"/chat/{talk}", data={"text": "", "hours": hours})
    return browser.get(f"/chat/{talk}").text


def later(row, minutes):
    """The call or the number is this much older now."""
    with Session.begin() as session:
        session.execute(update(row).values(at=utcnow() - timedelta(minutes=minutes)))


def call_row() -> PhoneCall:
    with Session() as session:
        return session.scalars(select(PhoneCall).order_by(PhoneCall.id.desc())).first()


def sign_up(browser, talk, bolna, number=MY_PHONE):
    browser.post(f"/chat/{talk}/phone", data={"number": number, "agreed": "true"})
    return browser.post(f"/chat/{talk}/code", data={"code": bolna.code})


# The button in the chat, and the call in the browser


def test_the_button_makes_the_page_ring_and_the_call_begins_when_the_visitor_accepts(bolna):
    browser = visitor()
    talk = start(browser)
    assert BUTTON in browser.get(f"/chat/{talk}").text.replace("&#39;", "'")
    page = silent(browser, talk)
    assert "is calling you" in page and bolna.asked == [] and get(talk).state["reminded"]
    answer = browser.post(f"/chat/{talk}/accept")
    assert answer.json()["run_id"] == "b1"
    path, body = bolna.asked[0]
    assert path == "/web-call/session" and body["agent_id"] == "talks" and body["user_data"]["chat"] == talk
    assert "किस दिन" in body["user_data"]["opening"]
    page = browser.get(f"/chat/{talk}").text
    assert "You are on the call" in page and "words of the call" in page and BUTTON not in page
    assert browser.post(f"/chat/{talk}/accept").status_code == 409  # one call for each chat
    assert call_row().status == "talking"  # and the second click does not end it


@pytest.mark.parametrize("how", ["decline", "wait"])
def test_a_call_that_nobody_accepts_goes_to_the_desk(bolna, how):
    browser = visitor()
    talk = start(browser)
    silent(browser, talk)
    calls.follow_calls()
    assert get(talk).status == "open"  # it still rings
    if how == "decline":
        browser.post(f"/chat/{talk}/decline")
    else:
        later(PhoneCall, 3)
        calls.follow_calls()
    assert get(talk).status == "desk" and call_row().status == "over"
    assert "without a new delivery" in browser.get(f"/chat/{talk}").text
    assert browser.post(f"/chat/{talk}/accept").status_code == 409


def test_after_the_call_its_price_is_counted_and_an_open_chat_goes_to_the_desk(bolna):
    browser = visitor()
    talk = start(browser)
    silent(browser, talk)
    browser.post(f"/chat/{talk}/accept")
    calls.follow_calls()
    assert call_row().status == "talking" and get(talk).status == "open"
    bolna.reports["b1"] = {"status": "completed", "total_cost": 5.0}
    calls.follow_calls()
    assert call_row().status == "over" and get(talk).status == "desk"
    lines = {line["part"]: line for line in cost.cost("", 1, 0)["lines"]}
    assert lines["calls"]["count"] == 1 and lines["calls"]["rupees"] == pytest.approx(0.05 * cost.DOLLAR)
    with Session() as session:
        assert session.scalar(select(Event.detail).where(Event.kind == "call_over"))["result"] == "completed"


def test_a_booked_chat_stays_done_after_the_call(bolna):
    browser = visitor()
    talk = start(browser)
    silent(browser, talk)
    browser.post(f"/chat/{talk}/accept")
    chat.customer_says(talk, "tomorrow evening")
    chat.customer_says(talk, "yes")
    bolna.reports["b1"] = {"status": "completed", "total_cost": 5.0}
    calls.follow_calls()
    assert get(talk).status == "done"


def test_one_hour_of_silence_brings_the_reminder_and_the_second_hour_the_call(bolna):
    browser = visitor()
    talk = start(browser)
    assert "is calling you" not in silent(browser, talk, hours=1)
    assert "is calling you" in silent(browser, talk, hours=1)


def test_if_bolna_does_not_answer_the_desk_takes_over(bolna):
    browser = visitor()
    talk = start(browser)
    silent(browser, talk)
    bolna.broken = True
    assert browser.post(f"/chat/{talk}/accept").status_code == 409
    assert get(talk).status == "desk"


def test_a_bolna_that_never_reports_cannot_keep_a_chat_for_ever(bolna):
    browser = visitor()
    talk = start(browser)
    silent(browser, talk)
    browser.post(f"/chat/{talk}/accept")
    later(PhoneCall, 11)
    calls.follow_calls()
    assert call_row().result == "unknown" and get(talk).status == "desk"


def test_only_the_chats_of_our_visitors_can_get_a_call(bolna, tms):  # noqa: F811
    of_a_customer, _ = chat.start_chat(accounts.client_for("own"), tms.client().get_ndr(tms.add_parcel("DLV9")))
    for talk in (of_a_customer, "unknown"):
        for path in ("accept", "decline", "phone", "code"):
            assert visitor().post(f"/chat/{talk}/{path}").status_code == 404
    assert call_row() is None and bolna.asked == []


def test_without_the_keys_everything_is_as_before(many):  # noqa: F811
    browser = visitor()
    talk = start(browser)
    page = browser.get(f"/chat/{talk}").text
    assert BUTTON not in page.replace("&#39;", "'") and "own phone" not in page and "call.js" not in page
    assert browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE, "agreed": "true"}).status_code == 404
    write(browser, talk, "")
    write(browser, talk, "")
    assert get(talk).status == "desk" and call_row() is None


# The visitor's own phone


def test_the_visitor_chooses_between_the_browser_and_the_phone(bolna, monkeypatch):
    browser = visitor()
    talk = start(browser)
    page = browser.get(f"/chat/{talk}").text
    assert BUTTON in page and "In this browser" in page and "On my phone" in page
    monkeypatch.setattr(calls.settings, "bolna_number", "")  # no number of ours, so there is nothing to choose
    page = browser.get(f"/chat/{talk}").text
    assert "In this browser" in page and "On my phone" not in page
    assert browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE, "agreed": "true"}).status_code == 404


def test_a_phone_is_called_only_after_the_code(bolna):
    browser = visitor()
    talk = start(browser)
    page = browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE}).text
    assert "tick the box" in page and bolna.asked == []
    browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE, "agreed": "true"})
    path, body = bolna.asked[0]
    assert path == "/call" and body["agent_id"] == "code" and body["recipient_phone_number"] == "+919811122333"
    assert body["from_phone_number"] == "+918000000000"
    wrong = f"{(int(bolna.code) + 1) % 10_000:04d}"
    right = bolna.code
    assert "not right" in browser.post(f"/chat/{talk}/code", data={"code": wrong}).text
    browser.post(f"/chat/{talk}/code", data={"code": right})
    page = browser.get(f"/chat/{talk}").text
    assert "call my phone now" in page and "In this browser" not in page and "11122" not in page
    assert "Your phone rings" in silent(browser, talk)
    path, body = bolna.asked[-1]
    assert path == "/call" and body["agent_id"] == "talks" and body["recipient_phone_number"] == "+919811122333"
    assert body["user_data"]["chat"] == talk


def test_without_the_code_the_call_comes_in_the_browser(bolna):
    browser = visitor()
    talk = start(browser)
    browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE, "agreed": "true"})
    assert "is calling you" in silent(browser, talk) and len(bolna.asked) == 1


def test_a_code_cannot_be_guessed(bolna):
    browser = visitor()
    talk = start(browser)
    browser.post(f"/chat/{talk}/phone", data={"number": MY_PHONE, "agreed": "true"})
    right = bolna.code
    for guess in range(calls.CODE_TRIES):
        browser.post(f"/chat/{talk}/code", data={"code": f"x{guess}"})
    assert "not right" in browser.post(f"/chat/{talk}/code", data={"code": right}).text


@pytest.mark.parametrize("number", ["12345", "+1 415 555 0100", "1800 123 456", "022 2345 6789", "9811122333 or 1", ""])
def test_only_indian_mobile_numbers_are_called(bolna, number):
    browser = visitor()
    talk = start(browser)
    page = browser.post(f"/chat/{talk}/phone", data={"number": number, "agreed": "true"}).text
    assert "no Indian mobile number" in page and bolna.asked == []


@pytest.mark.parametrize("form", ["{}", "+91 {}", "0{}"])
def test_a_number_from_the_parcel_data_is_never_called(bolna, form):
    browser = visitor()
    talk = start(browser)
    number = form.format(get(talk).ndr["customer"]["phone"][-10:])
    page = browser.post(f"/chat/{talk}/phone", data={"number": number, "agreed": "true"}).text
    assert "do not call this number" in page and bolna.asked == []


def test_a_stop_counts_for_the_phone_and_not_only_for_the_chat(bolna):
    browser = visitor()
    talk = start(browser)
    sign_up(browser, talk, bolna)
    write(browser, talk, "STOP")
    asked = len(bolna.asked)
    assert BUTTON not in browser.get(f"/chat/{talk}").text.replace("&#39;", "'")
    second = start(browser)
    page = browser.post(f"/chat/{second}/phone", data={"number": MY_PHONE, "agreed": "true"}).text
    assert "do not call this number" in page and len(bolna.asked) == asked


def test_calls_have_limits_for_one_visitor_one_phone_and_the_day(bolna, monkeypatch):
    def try_it(browser):
        page = browser.post(
            f"/chat/{start(browser)}/phone", data={"number": MY_PHONE, "agreed": "true"}, follow_redirects=True
        )
        return "no calls left" not in page.text

    first = visitor()
    assert [try_it(first) for _ in range(calls.FOR_ONE + 1)] == [True] * calls.FOR_ONE + [False]
    monkeypatch.setattr(customer, "_visitor", lambda _: "another address")
    assert not try_it(visitor())  # the same phone, whoever asks
    later(PhoneCall, 25 * 60)
    assert try_it(first)
    monkeypatch.setattr(calls, "FOR_ALL", 1)
    monkeypatch.setattr(customer, "_visitor", lambda _: "a third address")
    browser = visitor()
    talk = start(browser)
    assert "is calling you" not in silent(browser, talk) and get(talk).status == "desk"


def test_visitors_of_the_browser_call_do_not_use_up_each_others_calls(bolna, monkeypatch):
    for number in range(calls.FOR_ONE + 1):
        monkeypatch.setattr(customer, "_visitor", lambda _, number=number: f"visitor {number}")
        browser = visitor()
        assert "is calling you" in silent(browser, start(browser))


def test_the_number_is_stored_encrypted_and_deleted_after_a_day(bolna):
    browser = visitor()
    talk = start(browser)
    sign_up(browser, talk, bolna)
    with Session() as session:
        row = session.scalar(select(CallNumber))
        assert "98111" not in row.encrypted + row.person + str(vars(call_row()))
    calls.forget_numbers()
    assert _numbers() == 1
    later(CallNumber, 25 * 60)
    calls.forget_numbers()
    assert _numbers() == 0


def _numbers() -> int:
    with Session() as session:
        return session.query(CallNumber).count()


# A customer who is really silent, without the button


@pytest.mark.parametrize("hour, called", [(11, True), (8, False), (21, False)])
def test_two_hours_of_silence_bring_the_call_but_not_at_night(bolna, monkeypatch, hour, called):
    browser = visitor()
    talk = start(browser)
    sign_up(browser, talk, bolna)
    monkeypatch.setattr(calls, "now_ist", lambda: datetime(2026, 12, 21, hour, tzinfo=IST))
    for _ in range(2):  # what the background worker does, once in each hour
        with Session.begin() as session:
            session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(minutes=61)))
        calls.call_silent_customers()
        follow_up_silent_customers()
    assert (call_row().kind == "phone") is called
    assert get(talk).status == ("open" if called else "desk")


def test_a_customer_from_the_data_is_never_called(bolna, monkeypatch, tms):  # noqa: F811
    monkeypatch.setattr(calls, "now_ist", lambda: datetime(2026, 12, 21, 11, tzinfo=IST))
    talk, _ = chat.start_chat(accounts.client_for("own"), tms.client().get_ndr(tms.add_parcel("DLV9")))
    for _ in range(2):
        with Session.begin() as session:
            session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(minutes=61)))
        calls.call_silent_customers()
        follow_up_silent_customers()
    assert bolna.asked == [] and get(talk).status == "desk"
