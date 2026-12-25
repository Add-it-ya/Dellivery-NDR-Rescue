"""The console: nobody gets in without the login, and the desk follows the same rules as the agent."""

import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import accounts, chat, console, login, main, metrics
from app.config import settings
from app.db import Session, utcnow
from app.intake import Intake, contact, take_in
from app.models import AiRequest, Conversation, GuestAccount, Message, Ndr, TmsWrite
from app.state import State
from app.writes import send_due
from tests.fake_tms import FakeTms
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)

SITE = {"origin": "http://testserver"}  # a browser sends this with every form
DEMO = {"user": "desk", "password": "rescue-2026"}


def visitor(**more) -> TestClient:
    return TestClient(main.app, follow_redirects=False, headers=SITE, **more)


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setattr(console, "now_ist", lambda: chat.now_ist())  # the same day as in the chats
    browser = visitor()
    assert browser.post("/login", data=DEMO).headers["location"] == "/console"
    return browser


def click(desk, talk, action, **data):
    """Press a button on the page of a parcel. Returns the note and the new page."""
    answer = desk.post(f"/console/chats/{talk}/{action}", data=data)
    assert answer.status_code == 303
    page = desk.get(answer.headers["location"])
    assert page.status_code == 200
    return answer.headers["location"].split("note=")[1], page.text


def get(talk) -> Conversation:
    with Session() as session:
        return session.get(Conversation, talk)


def said(who=None) -> list[str]:
    with Session() as session:
        lines = session.scalars(select(Message).order_by(Message.id)).all()
    return [line.text for line in lines if who in (None, line.who)]


def found(desk, query="") -> list[str]:
    """The parcel numbers in the list, from top to bottom."""
    return re.findall(r"<b>([A-Z][A-Z0-9]+)</b>", desk.get(f"/console{query}").text)


# The login


def test_no_page_and_no_button_without_login(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    stranger = visitor()
    for path in ("", "/parcels/own/DLV1", "/metrics", "/ai-log", "/tms"):
        answer = stranger.get(f"/console{path}")
        assert (
            answer.status_code == 303 and answer.headers["location"].startswith("/login?") and "DLV1" not in answer.text
        )
    for path in (f"/chats/{talk}/take-over", "/deliveries/NDR-DLV1/start"):
        assert stranger.post(f"/console{path}").headers["location"] == "/login?then=/console"
    assert get(talk).status == "open"


def test_every_address_of_the_console_asks_for_the_login():
    """Also those that somebody adds later."""
    wanted = {login.logged_in, login.from_our_site}
    pages = [route for route in main.console.router.routes]
    assert len(pages) >= 7
    for route in pages:
        assert wanted <= {part.call for part in route.dependant.dependencies}, route.path


def test_a_wrong_password_or_name_does_not_get_in():
    for wrong in ({"user": "desk", "password": "x"}, {"user": "x", "password": "rescue-2026"}, {}, {"user": "é"}):
        browser = visitor()
        assert browser.post("/login", data=wrong).status_code == 401
        assert browser.get("/console").status_code == 303


def test_after_the_login_they_get_the_page_they_wanted(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    browser, wanted = visitor(), f"/console/parcels/own/DLV1?chat={talk}"
    login_page = browser.get(wanted).headers["location"]
    assert f'name="then" value="{wanted}"' in browser.get(login_page).text
    wrong = browser.post("/login", data={"user": "desk", "password": "x", "then": wanted})
    assert f'name="then" value="{wanted}"' in wrong.text  # also after a typing mistake
    assert browser.post("/login", data=DEMO | {"then": wanted}).headers["location"] == wanted


def test_the_login_never_leads_to_another_site():
    for elsewhere in ("https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", ""):
        assert visitor().post("/login", data=DEMO | {"then": elsewhere}).headers["location"] == "/console"


def test_nobody_can_make_a_cookie():
    foreign = login.Fernet(login.Fernet.generate_key()).encrypt(b"desk").decode()
    ours_for_something_else = login._cookies.encrypt(b"a TMS key").decode()
    old = login._cookies.encrypt_at_time(b"desk", int(utcnow().timestamp()) - login.SESSION_LASTS - 60).decode()
    for cookie in ("", "desk", foreign, ours_for_something_else, old):
        assert visitor(cookies={"console": cookie}).get("/console").status_code == 303


def test_the_cookie_is_safe_from_scripts_and_other_sites():
    cookie = visitor().post("/login", data=DEMO).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    https = visitor().post("/login", data=DEMO, headers={"x-forwarded-proto": "https"})
    assert "; secure" in https.headers["set-cookie"].lower()


def test_log_out(desk):
    assert desk.get("/console").status_code == 200
    desk.post("/logout")
    assert desk.get("/console").status_code == 303


def test_a_form_on_another_site_does_nothing(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    for origin in ("https://evil.example", "http://testserver.evil.example", "null", ""):
        assert desk.post(f"/console/chats/{talk}/take-over", headers={"origin": origin}).status_code == 403
        assert desk.post("/login", data=DEMO, headers={"origin": origin}).status_code == 403
    assert get(talk).status == "open"


def test_the_login_page_shows_the_demo_login_only_while_it_is_in_use(monkeypatch):
    assert "rescue-2026" in visitor().get("/login").text
    monkeypatch.setattr(settings, "console_password", type(settings.console_password)("a real one"))
    page = visitor().get("/login").text
    assert "rescue-2026" not in page and "a real one" not in page
    assert visitor().post("/login", data=DEMO).status_code == 401


# The list


def test_the_list_has_every_failed_delivery_and_every_test_chat_once(tms, desk, monkeypatch):  # noqa: F811
    theirs = FakeTms(today=tms.today)
    monkeypatch.setattr(accounts, "TmsClient", lambda url, key, account: theirs.client(account))
    tms.add_parcel("OLD", hours_ago=100)
    tms.add_parcel("NEW")
    Intake(accounts.client_for("own")).read_list()
    begin(theirs.add_parcel("NEW"), key="their-key")  # the same parcel number in another account
    begin(theirs.add_parcel("GUEST"), key="their-key")
    assert found(desk) == ["GUEST", "NEW", "NEW", "OLD"]  # the last message first, without a chat at the end
    assert found(desk, "?source=test") == ["GUEST", "NEW"] and found(desk, "?source=tms") == ["NEW", "OLD"]
    assert desk.get("/console").text.count("Test chat") == 2


def test_the_filters(tms, desk):  # noqa: F811
    one, _ = begin(tms.add_parcel("DLV1", brand="Plum", language="en"))
    begin(tms.add_parcel("DLV2", brand="boAt", language="ta", reason="COD_NOT_READY"))
    take_in(accounts.client_for("own"), tms.ndrs[tms.add_parcel("DLV3", brand="boAt", hours_ago=100)])
    tell(one, "Tomorrow 100% sure")
    tell(one, "team")
    for query, expected in {
        "?brand=Plum": ["DLV1"],
        "?brand=boAt": ["DLV2", "DLV3"],
        "?reason=COD_NOT_READY": ["DLV2"],
        "?lang=ta": ["DLV2"],
        "?status=desk": ["DLV1"],
        "?status=open": ["DLV2"],
        "?status=none": ["DLV3"],
        "?q=dlv2": ["DLV2"],
        "?q=100%25": ["DLV1"],  # a word from the chat, and % is only a percent sign
        "?q=%25": ["DLV1"],
        f"?q={one}": ["DLV1"],
        "?brand=boAt&status=none": ["DLV3"],
        "?q=nothing": [],
    }.items():
        assert found(desk, query) == expected, query


def test_the_list_has_pages(tms, desk):  # noqa: F811
    client = accounts.client_for("own")
    for number in range(30):
        take_in(client, tms.ndrs[tms.add_parcel(f"DLV{number:02}", hours_ago=100 + number)])
    first, second = found(desk), found(desk, "?p=2")
    assert first + second == [f"DLV{number:02}" for number in range(30)] and len(first) == 25
    assert "p=2" in desk.get("/console").text


# The page of a parcel


def test_what_a_customer_writes_is_shown_as_text_and_never_runs(tms, desk):  # noqa: F811
    attack = "<script>alert(1)</script><img src=x onerror=alert(1)>"
    talk, _ = begin(tms.add_parcel("DLV1"))
    tms.ndrs["DLV1"]["customer"]["name"] = attack
    begin("DLV1")
    tell(talk, attack)
    for page in ("", "/parcels/own/DLV1", f"/parcels/own/DLV1?chat={talk}", "/ai-log", "/metrics"):
        answer = desk.get(f"/console{page}")
        assert answer.status_code == 200 and "<script>alert" not in answer.text and "<img" not in answer.text
        assert "default-src 'self'" in answer.headers["content-security-policy"]  # and the browser would refuse it too
        assert answer.headers["cache-control"] == "no-store"
    assert "&lt;script&gt;" in desk.get(f"/console/parcels/own/DLV1?chat={talk}").text


def test_the_phone_number_is_shortened(tms, desk):  # noqa: F811
    begin(tms.add_parcel("DLV1", phone="9123456789"))
    page = desk.get("/console/parcels/own/DLV1").text
    assert "6789" in page and "9123456789" not in page


def test_a_whole_talk_on_the_page(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    tell(talk, "yes")
    page = desk.get("/console/parcels/own/DLV1").text
    with Session() as session:
        key = session.scalar(select(TmsWrite.key))
    for part in ("Tuesday, 22 December, evening", key, "Accepted", "by the customer", "TMS: accepted", "Understood:"):
        assert part in page, part


def test_an_unknown_parcel_or_button_is_not_found(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    assert desk.get("/console/parcels/own/NOPE").status_code == 404
    assert desk.get("/console/parcels/guest-1/DLV1").status_code == 404
    for path in (f"/chats/{talk}/delete", "/chats/nope/take-over", "/deliveries/nope/start"):
        assert desk.post(f"/console{path}").status_code == 404


def test_the_desk_can_start_a_chat_about_an_old_delivery_and_only_one(tms, desk):  # noqa: F811
    client = accounts.client_for("own")
    take_in(client, tms.ndrs[tms.add_parcel("DLV1", hours_ago=100)])
    assert "Start a chat" in desk.get("/console/parcels/own/DLV1").text
    for _ in range(2):
        assert desk.post("/console/deliveries/NDR-DLV1/start").headers["location"].endswith("note=started")
    with Session() as session:
        assert session.query(Conversation).count() == 1
        assert session.get(Ndr, "NDR-DLV1").conversation_id == session.scalar(select(Conversation.id))


def test_a_late_chat_about_a_solved_parcel_asks_for_no_new_day(tms):  # noqa: F811
    client = accounts.client_for("own")
    take_in(client, tms.ndrs[tms.add_parcel("DLV1", hours_ago=100)])
    client.write("DLV1", "reattempt", {"date": "2026-12-22", "slot": "evening"}, "somebody-else")
    contact(client, "NDR-DLV1")
    assert "22 December" in said()[0] or "22 दिसंबर" in said()[0]


def test_a_silent_tms_starts_no_chat(tms, desk):  # noqa: F811
    take_in(accounts.client_for("own"), tms.ndrs[tms.add_parcel("DLV1", hours_ago=100)])
    tms.down = True
    assert desk.post("/console/deliveries/NDR-DLV1/start").headers["location"].endswith("note=no_tms")
    assert said() == []


# Taking over and writing


def test_take_over_write_and_give_back(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    assert click(desk, talk, "take-over")[0] == "taken"
    assert tell(talk, "is anybody there?") == []
    note, page = click(desk, talk, "message", text="  Hello, I am Meera  ")
    assert note == "sent" and said("desk") == ["Hello, I am Meera"] and "is anybody there?" in page
    assert click(desk, talk, "hand-back")[0] == "given"
    assert "22 December" in tell(talk, "tomorrow evening")[0]  # the agent answers again


def test_nobody_writes_without_taking_over(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    assert click(desk, talk, "message", text="Hello")[0] == "not_yours"
    assert click(desk, talk, "booking", when="2026-12-22 evening")[0] == "not_yours"
    assert said("desk") == [] and tms.bookings("DLV1") == []


def test_the_desk_cannot_write_after_a_stop(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    click(desk, talk, "take-over")
    tell(talk, "STOP")
    before = said()
    assert click(desk, talk, "message", text="Please stay")[0] == "stopped"
    note, page = click(desk, talk, "booking", when="2026-12-22 evening")
    assert note == "stopped" and "<textarea" not in page and "Take over" not in page
    assert said() == before and tms.bookings("DLV1") == []


def test_a_stop_in_another_chat_counts_too(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", phone="9000000005"))
    other, _ = begin(tms.add_parcel("DLV2", phone="9000000005"))
    click(desk, talk, "take-over")
    tell(other, "STOP")
    assert "<textarea" not in desk.get("/console/parcels/own/DLV1").text
    assert click(desk, talk, "message", text="Please stay")[0] == "stopped"
    assert click(desk, talk, "booking", when="2026-12-22 evening")[0] == "stopped"
    assert said("desk") == [] and tms.bookings("DLV1") == [] and get(talk).status == "stopped"


def test_the_desk_cannot_promise_money_or_send_nothing(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1"))
    click(desk, talk, "take-over")
    for text in ("You get a 10% discount", "refund aa jayega", "இலவசமாக"):
        assert click(desk, talk, "message", text=text)[0] == "money"
    assert click(desk, talk, "message", text="  \n ")[0] == "empty" and click(desk, talk, "message")[0] == "empty"
    assert said("desk") == []


def test_a_second_click_on_give_back_does_not_disturb_the_agent(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    chat.take_over(talk)
    chat.hand_back(talk)
    tell(talk, "tomorrow evening")
    chat.hand_back(talk)
    tell(talk, "yes")
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


# Correcting a booking


def booked_and_taken_over(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="hinglish"))
    tell(talk, "kal shaam ko")
    tell(talk, "haan")
    click(desk, talk, "take-over")
    return talk


def test_the_desk_corrects_a_booking_and_everybody_knows(tms, desk):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    note, page = click(desk, talk, "booking", when="2026-12-23 morning")
    assert note == "booked" and tms.bookings("DLV1") == ["2026-12-22 evening", "2026-12-23 morning"]
    assert "Wednesday, 23 December, morning" in page and "by the desk" in page
    assert "23 December, subah" in said("desk")[0]  # the customer reads the new day in their own language
    click(desk, talk, "hand-back")
    assert get(talk).status == "done"
    assert tell(talk, "23 december subah")  # the agent knows it is booked already
    tell(talk, "haan")
    assert len(tms.bookings("DLV1")) == 2


def test_two_clicks_make_one_booking(tms, desk):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    notes = [click(desk, talk, "booking", when="2026-12-23 morning")[0] for _ in range(2)]
    assert notes == ["booked", "same"] and len(tms.bookings("DLV1")) == 2 and len(said("desk")) == 1


def test_there_and_back_again_is_three_bookings(tms, desk):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    for when in ("2026-12-23 morning", "2026-12-22 evening"):
        assert click(desk, talk, "booking", when=when)[0] == "booked"
    assert tms.parcels["DLV1"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_only_real_days_can_be_booked(tms, desk):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    for when in ("2026-12-27 morning", "2026-12-25 morning", "2026-12-20 morning", "2026-12-23 night", "", "x"):
        assert click(desk, talk, "booking", when=when)[0] == "passed"
    assert chat.desk_books(talk, date(2026, 12, 27), "morning") == "passed"
    assert len(tms.bookings("DLV1")) == 1


def test_the_customer_hears_nothing_before_the_tms_has_accepted(tms, desk):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    tms.down = True
    note, page = click(desk, talk, "booking", when="2026-12-23 morning")
    assert note == "slow" and "Waiting for the TMS: Wednesday, 23 December, morning" in page and said("desk") == []
    tms.down = False
    with Session.begin() as session:
        session.execute(update(TmsWrite).values(next_try_at=utcnow() - timedelta(seconds=1)))
    send_due(accounts.client_for)
    chat.tell_waiting_customers()
    assert State.model_validate(get(talk).state).booked == (date(2026, 12, 23), "morning") and said("desk") == []


def test_a_refused_correction_changes_nothing(tms, desk, monkeypatch):  # noqa: F811
    talk = booked_and_taken_over(tms, desk)
    monkeypatch.setattr(tms, "_apply", lambda *_: "BAD_DATE")
    note, page = click(desk, talk, "booking", when="2026-12-23 morning")
    assert note == "refused" and "BAD_DATE" in page and said("desk") == []
    assert State.model_validate(get(talk).state).booked == (date(2026, 12, 22), "evening")


def test_the_desk_can_book_after_a_return(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en", reason="CUSTOMER_REFUSED"))
    tell(talk, "no")
    tell(talk, "yes")
    assert tms.parcels["DLV1"]["status"] == "RTO_CONFIRMED"
    click(desk, talk, "take-over")
    assert click(desk, talk, "booking", when="2026-12-23 morning")[0] == "booked"
    state = State.model_validate(get(talk).state)
    assert not state.returned and state.booked


def test_a_correction_keeps_what_the_customer_had_confirmed(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en", reason="COD_NOT_READY"))
    tell(talk, "yes")
    tms.down = True
    tell(talk, "yes")  # the switch to online payment is confirmed, and the TMS does not answer
    click(desk, talk, "take-over")
    tms.down = False
    assert click(desk, talk, "booking", when="2026-12-23 morning")[0] == "booked"
    assert tms.parcels["DLV1"]["payment_mode"] == "PREPAID_PENDING"
    assert State.model_validate(get(talk).state).paid_online


def test_a_booking_for_a_tester_whose_key_is_gone(tms, desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(accounts, "TmsClient", lambda url, key, account: tms.client(account))
    talk, _ = begin(tms.add_parcel("DLV1"), key="a-key-we-forget")
    click(desk, talk, "take-over")
    with Session.begin() as session:
        session.query(GuestAccount).delete()
    accounts._clients.pop(get(talk).account)
    assert click(desk, talk, "booking", when="2026-12-23 morning")[0] == "no_key"
    assert State.model_validate(get(talk).state).saving is None


# The numbers


def test_the_metrics(tms, desk):  # noqa: F811
    def play(awb, *lines, hours_ago=1.0, **more):
        talk, _ = begin(tms.add_parcel(awb, language="en", hours_ago=hours_ago, **more))
        for line in lines:
            tell(talk, line)

    play("DLV1", "tomorrow evening", "yes", hours_ago=0.4)
    play("DLV2", "no", "yes", reason="CUSTOMER_REFUSED")  # a return is resolved, but not rescued
    play("DLV3", "hmm")
    play("DLV4")
    play("DLV5", "STOP", phone="9000000005")
    begin(tms.add_parcel("DLV6", phone="9000000005"))  # said STOP before, so nobody wrote to them
    begin("DLV1")  # a second chat about the same failed delivery is not a second case
    take_in(accounts.client_for("own"), tms.ndrs[tms.add_parcel("OLD", hours_ago=100)])

    total = metrics.sum_up(metrics.cases())
    assert (total["contacted"], total["replied"], total["resolved"]) == (5, 4, 2)
    assert (total["rescued"], total["returned"]) == (1, 1)
    assert total["rescued_share"] == 0.2 and total["in_time_share"] == 0.2
    assert 0.4 * 3600 < total["from_failure"] < 3600 + 60 and 0 <= total["from_message"] < 60
    by_reason = dict(metrics.by(metrics.cases(), "reason"))
    assert by_reason["CUSTOMER_REFUSED"]["contacted"] == 1 and by_reason["CUSTOMER_REFUSED"]["rescued"] == 0
    assert metrics.cases("tms") == [] and len(metrics.cases("test")) == 5
    page = desk.get("/console/metrics").text
    assert "20%" in page and "Address problem" not in page


def test_the_last_change_counts(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    for line in ("tomorrow evening", "yes", "I do not want it, send it back", "yes"):
        tell(talk, line)
    total = metrics.sum_up(metrics.cases())
    assert tms.parcels["DLV1"]["status"] == "RTO_CONFIRMED" and (total["rescued"], total["returned"]) == (0, 1)


def test_the_metrics_page_works_without_any_chat(desk):
    assert "No chats yet" in desk.get("/console/metrics").text


# The AI log and the TMS


def test_the_ai_log_shows_what_was_sent_beside_what_was_written(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "Please bring it around tomorrow evening after office")
    tell(talk, "Nobody came again, very disappointing. Around 3 pm please")
    other, _ = begin(tms.add_parcel("DLV2", language="en"))
    tell(other, "my number is 9876501234, xyzzy")
    page = desk.get("/console/ai-log").text
    assert "xyzzy" in page and "[PHONE1]" in page
    with Session() as session:
        assert all("9876501234" not in sent for sent in session.scalars(select(AiRequest.sent)))
    one = desk.get(f"/console/ai-log?chat={talk}").text
    assert one.count("around tomorrow evening") == 2 and "xyzzy" not in one  # as written, and as sent
    assert one.count("Nobody came again") == 2


def test_the_tms_page_counts_every_account_and_shows_what_failed(tms, desk, monkeypatch):  # noqa: F811
    monkeypatch.setitem(accounts._clients, "guest-1", tms.client("guest-1"))
    before = accounts.call_counts()["calls"]
    accounts.client_for("guest-1").check_pincode("400001")
    assert accounts.call_counts()["calls"] == before + 1
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    tms.down = True
    tell(talk, "yes")
    page = desk.get("/console/tms").text
    assert "DLV1" in page and "Waiting" in page and "HTTP_500" in page
    counts = accounts.call_counts()
    assert counts["server_errors"] >= 1 and str(counts["server_errors"]) in page


def test_the_start_page_leads_to_the_console():
    page = visitor().get("/")
    assert page.status_code == 200 and 'href="/console"' in page.text
