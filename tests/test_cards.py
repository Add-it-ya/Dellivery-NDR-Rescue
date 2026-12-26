"""The six customers on the first page. Each one is played to its end, only by pressing what the page offers."""

import html
import re
from datetime import datetime

import pytest

from app import customer
from app.cards import CARDS
from app.dates import IST, allowed_days
from app.decide import OPENINGS
from tests.test_chat import begin, tms  # noqa: F401  (tms is a fixture)
from tests.test_console import click, desk, get, said, visitor  # noqa: F401  (desk is a fixture)
from tests.test_customer import awb_of, many, write  # noqa: F401  (many is a fixture)

pytestmark = pytest.mark.usefixtures("tms", "many")
MONDAY = datetime(2026, 12, 21, 11, 0, tzinfo=IST)  # the tests of the chat live on this day


@pytest.fixture(autouse=True)
def monday(monkeypatch):
    monkeypatch.setattr(customer, "now_ist", lambda: MONDAY)


def pick_card(browser, card) -> str:
    answer = browser.post("/", data={"card": card})
    assert answer.status_code == 303, answer.text
    return answer.headers["location"].removeprefix("/chat/")


def offered(page) -> str | None:
    """The message that the page suggests."""
    found = re.search(r'name="text" value="([^"]*)"><button class="say"', page)
    return html.unescape(found[1]) if found else None


def play(browser, card) -> str:
    """Press the suggested message, or else the first quick answer, until the chat is over. Returns its id."""
    talk = pick_card(browser, card)
    for _ in range(8):
        page = browser.get(f"/chat/{talk}").text
        if get(talk).status != "open":
            return talk
        write(browser, talk, offered(page) or re.search(r'name="text" value="([^"]+)"', page)[1])
    raise AssertionError(said())


def test_the_first_page_shows_six_cards_and_no_lists():
    page = visitor().get("/").text
    assert re.findall(r'name="card" value="(\w+)"', page) == list(CARDS) and len(CARDS) == 6
    assert "<select" not in page
    for card in CARDS.values():
        assert html.escape(card.title) in page and html.escape(card.story) in page


def test_the_cards_show_every_reason_and_every_language():
    assert {card.reason for card in CARDS.values()} == set(OPENINGS)
    assert {card.lang for card in CARDS.values()} == {"en", "hi", "hinglish", "ta"}


def test_missed(tms):  # noqa: F811
    talk = play(visitor(), "missed")
    assert get(talk).status == "done" and tms.bookings(awb_of(talk)) == ["2026-12-22 evening"]


def test_address(tms):  # noqa: F811
    talk = play(visitor(), "address")
    address = tms.parcels[awb_of(talk)]["address"]
    assert address["pincode"] == "400050" and "Flat 12" in address["line1"]
    assert any("400001" in text for text in said("agent"))  # it refused the first pincode
    assert get(talk).status == "done" and tms.bookings(awb_of(talk)) == ["2026-12-22 afternoon"]


def test_cash(tms):  # noqa: F811
    talk = play(visitor(), "cash")
    assert tms.parcels[awb_of(talk)]["payment_mode"] == "PREPAID_PENDING"
    assert get(talk).status == "done" and tms.bookings(awb_of(talk)) == ["2026-12-22 morning"]


def test_refund(tms):  # noqa: F811
    talk = play(visitor(), "refund")
    assert get(talk).status == "done" and tms.parcels[awb_of(talk)]["status"] == "RTO_CONFIRMED"
    assert not any("refund you" in text for text in said("agent"))


def test_change(tms):  # noqa: F811
    talk = play(visitor(), "change")
    assert len(said("customer")) == 3
    assert get(talk).status == "done" and tms.bookings(awb_of(talk)) == ["2026-12-23 morning"]


def test_person(tms, desk):  # noqa: F811
    stranger = visitor()
    talk = play(stranger, "person")
    assert get(talk).status == "desk" and "You can be that person" in stranger.get(f"/chat/{talk}").text
    click(desk, talk, "take-over")
    click(desk, talk, "message", text="Ravi here. When are you at home?")
    assert "Ravi here" in stranger.get(f"/chat/{talk}").text


@pytest.mark.parametrize("day", range(21, 28))
@pytest.mark.parametrize("hour", (0, 11, 23))
def test_no_card_offers_a_day_without_deliveries(day, hour):
    now = datetime(2026, 12, day, hour, 30, tzinfo=IST)
    names = {f"{one:%A}" for one in allowed_days(now) if one > now.date()}
    first = CARDS["missed"].next_message("day", [], now)
    assert any(name in first for name in names) and "Sunday" not in first


def test_a_message_is_offered_only_for_its_question_and_only_once():
    card = CARDS["change"]
    first = card.next_message("day", [], MONDAY)
    second = card.next_message("confirm", [first], MONDAY)
    assert first and second and first != second
    assert card.next_message("confirm", [first, second], MONDAY) is None
    assert card.next_message("slot", [], MONDAY) is None


def test_the_chat_tells_who_you_are_and_what_happened(tms):  # noqa: F811
    stranger = visitor()
    talk = pick_card(stranger, "missed")
    page = stranger.get(f"/chat/{talk}").text
    assert "You play: I missed the courier." in page and "now saved" not in page
    write(stranger, talk, "something of my own, in Tuesday evening words")  # writing freely works too
    talk = play(stranger, "missed")
    page = stranger.get(f"/chat/{talk}").text
    assert "now saved in Dellivery" in page and "play another customer" in page and offered(page) is None


def test_an_unknown_card_is_refused(tms):  # noqa: F811
    assert visitor().post("/", data={"card": "nonsense"}).status_code == 400
    assert visitor().post("/", data={}).status_code == 400
    assert tms.parcels == {}


def test_the_way_from_the_console_to_the_cards(tms, desk):  # noqa: F811
    for page in ("/console", "/console/metrics", "/quality"):
        assert '<a class="play" href="/">Play a customer</a>' in desk.get(page).text
    assert '<a href="/">Play a customer</a>' in visitor().get("/login").text


def test_the_console_says_when_nobody_answers(tms, desk):  # noqa: F811
    from app import accounts
    from app.intake import Intake

    tms.add_parcel("OURS")
    Intake(accounts.client_for("own"), clock=tms.clock).read_list()
    note = "Nobody answers here"
    assert note in desk.get("/console/parcels/own/OURS").text
    mine = awb_of(pick_card(visitor(), "missed"))
    assert note not in desk.get(f"/console/parcels/own/{mine}").text
    begin(tms.add_parcel("TESTER"))
    assert note not in desk.get("/console/parcels/own/TESTER").text
