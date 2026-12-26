"""The sandbox makes no new test parcels. A visitor then plays with an older one of ours that nobody has used."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import update

from app import accounts, main
from app.chat import customer_is_silent
from app.db import Session, utcnow
from app.intake import Intake
from app.models import Brand, Ndr
from app.state import BrandSettings
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)
from tests.test_console import click, desk, get, said, visitor  # noqa: F401  (desk is a fixture)
from tests.test_customer import awb_of, many, start, write  # noqa: F401  (many is a fixture)

pytestmark = pytest.mark.usefixtures("tms", "many")
FORM = {"reason": "CUSTOMER_NOT_REACHABLE", "lang": "en"}


def older(tms, *parcels, hours=2) -> list[str]:  # noqa: F811
    """Our own test parcels, (reason, language) each. The polling found them some hours ago, now the sandbox fails."""
    first = len(tms.parcels)
    awbs = [tms.add_parcel(f"DLVS{first + n:08X}", reason, language=lang) for n, (reason, lang) in enumerate(parcels)]
    Intake(accounts.client_for("own"), clock=tms.clock).read_list()
    with Session.begin() as session:
        session.execute(update(Ndr).values(found_at=utcnow() - timedelta(hours=hours)))
    tms.no_new_parcels = True
    return awbs


def refused() -> str:
    """Press the button when there is no parcel. Returns what the page says."""
    answer = visitor().post("/", data=FORM)
    assert answer.status_code == 503 and "Play this customer" in answer.text
    return re.search(r'role="alert">(.*?)</p>', answer.text)[1]


def test_a_visitor_plays_an_older_parcel_until_it_is_booked(tms):  # noqa: F811
    [awb] = older(tms, ("CUSTOMER_NOT_REACHABLE", "en"))
    stranger = visitor()
    talk = start(stranger)
    page = stranger.get(f"/chat/{talk}").text
    assert awb_of(talk) == awb and "this is an older test parcel" in page and "There its reason is" not in page
    assert page.count('<div class="message ') == 1  # not the messages of the chat that the polling had opened
    write(stranger, talk, "tomorrow evening")
    assert "Tuesday, 22 December" in write(stranger, talk, "Yes")
    assert tms.bookings(awb) == ["2026-12-22 evening"]


def test_the_page_says_nothing_about_older_parcels_when_the_sandbox_works(tms):  # noqa: F811
    older(tms, ("CUSTOMER_NOT_REACHABLE", "en"))
    tms.no_new_parcels = False
    stranger = visitor()
    talk = start(stranger)
    assert "older test parcel" not in stranger.get(f"/chat/{talk}").text and len(tms.parcels) == 2


def test_the_parcel_that_fits_best_is_taken(tms):  # noqa: F811
    refused_ta, cash_en, cash_hi = older(
        tms, ("CUSTOMER_REFUSED", "ta"), ("COD_NOT_READY", "en"), ("COD_NOT_READY", "hi")
    )
    assert awb_of(start(visitor(), "COD_NOT_READY", "hi")) == cash_hi
    assert awb_of(start(visitor(), "COD_NOT_READY", "ta")) == cash_en  # the reason counts more than the language
    assert awb_of(start(visitor(), "COD_NOT_READY", "hi")) == refused_ta


def test_without_a_fitting_one_the_chat_still_plays_what_was_picked(tms, desk):  # noqa: F811
    [awb] = older(tms, ("CUSTOMER_REFUSED", "ta"))
    stranger = visitor()
    talk = start(stranger, "COD_NOT_READY", "en")
    page = stranger.get(f"/chat/{talk}").text
    assert "cash" in said("agent")[-1] and get(talk).lang == "en"
    assert "There its reason is “Refused”" in page and "you play “Cash not ready”" in page
    assert "Refused. A visitor plays" in desk.get(f"/console/parcels/own/{awb}?chat={talk}").text


def test_two_visitors_never_get_the_same_parcel(tms):  # noqa: F811
    awbs = older(tms, *[("ADDRESS_ISSUE", "en")] * 6)
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: visitor().post("/", data=FORM), range(8)))
    talks = [answer.headers["location"].removeprefix("/chat/") for answer in answers if answer.status_code == 303]
    assert sorted(map(awb_of, talks)) == awbs
    assert "all our older ones are used" in refused()


def test_a_parcel_that_somebody_used_is_never_given_away(tms, desk):  # noqa: F811
    awbs = older(tms, *[("CUSTOMER_NOT_REACHABLE", "en")] * 5)
    by_tester, stopped, at_desk, elsewhere, silent = awbs
    tell(begin(by_tester)[0], "hello")
    tell(begin(stopped)[0], "STOP")
    with Session() as session:
        chat_of = {row.awb: row.conversation_id for row in session.query(Ndr)}
    click(desk, chat_of[at_desk], "take-over")
    tms.parcels[elsewhere]["timeline"].append({"event": "ADDRESS_UPDATED", "detail": "400050"})
    for _ in range(2):  # the reminder, and then the desk. The customer never wrote, so it is still unused
        customer_is_silent(chat_of[silent])
    assert get(chat_of[silent]).status == "desk"
    assert awb_of(start(visitor())) == silent
    assert "all our older ones are used" in refused()


def test_a_parcel_used_elsewhere_is_looked_at_only_once(tms, monkeypatch):  # noqa: F811
    awbs = older(tms, *[("CUSTOMER_NOT_REACHABLE", "en")] * 12)
    for awb in awbs:
        tms.parcels[awb]["opted_out"] = True
        tms.parcels[awb]["timeline"].append({"event": "CUSTOMER_OPTED_OUT", "detail": ""})
    client, asked = accounts.client_for("own"), []
    look = client.get_shipment
    monkeypatch.setattr(client, "get_shipment", lambda awb, **more: asked.append(awb) or look(awb, **more))
    refused()
    assert len(asked) == 8  # one visitor does not use up our calls
    refused(), refused()
    assert sorted(asked) == awbs


def test_parcels_of_the_client_and_new_ones_are_never_given_away(tms):  # noqa: F811
    tms.add_parcel("DLVSAMPLE100000", language="en")
    tms.add_parcel("DLV1", language="en")
    older(tms)
    assert "all our older ones are used" in refused()
    older(tms, ("CUSTOMER_NOT_REACHABLE", "en"), hours=0.5)  # maybe a test that is just starting
    assert "all our older ones are used" in refused()


def test_the_sandbox_is_asked_again_only_after_two_minutes(tms):  # noqa: F811
    older(tms, *[("CUSTOMER_NOT_REACHABLE", "en")] * 3)
    before = tms.clock.now
    start(visitor())
    tries = tms.asked_for_parcels
    # The first visitor waits 6 seconds at most: tries for 2 seconds, then one last pause of up to 4.
    assert tries <= 4 and tms.clock.now - before <= 6
    before = tms.clock.now
    start(visitor())
    assert tms.asked_for_parcels == tries and tms.clock.now == before  # the next one does not wait at all
    tms.no_new_parcels = False
    tms.clock.sleep(121)
    talk = start(visitor())  # it works again, without anybody doing anything
    assert tms.asked_for_parcels == tries + 1 and "reason_in_tms" not in get(talk).ndr


def test_without_a_free_call_we_do_not_blame_the_sandbox(tms):  # noqa: F811
    older(tms, ("CUSTOMER_NOT_REACHABLE", "en"))
    tms.no_new_parcels = False
    client = accounts.client_for("own")
    while client.limiter.wait_turn(tms.clock.now):
        pass  # customers and the polling need all calls of this minute
    assert "does not answer" in refused()
    tms.clock.sleep(60)
    assert "reason_in_tms" not in get(start(visitor())).ndr


def test_a_failed_look_does_not_use_up_a_parcel(tms):  # noqa: F811
    [awb] = older(tms, ("CUSTOMER_NOT_REACHABLE", "en"))
    tms.down = True
    assert "does not answer" in refused()
    tms.down = False
    assert awb_of(start(visitor())) == awb


def test_another_brand_can_be_played_too(tms):  # noqa: F811
    older(tms, ("CUSTOMER_NOT_REACHABLE", "en"))
    tms.add_parcel("DLV1", brand="Plum")
    older(tms)
    with Session.begin() as session:
        session.add(Brand(name="Plum", settings=BrandSettings(tone="formal", actions=[]).model_dump()))
    stranger = visitor()
    talk = stranger.post("/", data=FORM | {"brand": "Plum"}).headers["location"].removeprefix("/chat/")
    assert get(talk).ndr["brand"] == "Plum" and get(talk).state["brand"]["tone"] == "formal"
    assert "your Plum parcel" in stranger.get(f"/chat/{talk}").text


def test_the_test_endpoints_do_not_notice(tms):  # noqa: F811
    [awb] = older(tms, ("CUSTOMER_REFUSED", "en"))
    start(visitor(), "COD_NOT_READY", "hi")
    _, first = begin(awb)
    assert len(first) == 1 and "cash" not in first[0]
    assert main.app.state.intake is not None
