"""New failed deliveries come in by themselves, each one starts one chat, and customers always go first."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import accounts, chat, main, writes
from app.dates import IST
from app.db import Session
from app.intake import Intake, take_in
from app.models import Conversation, Message, Ndr
from app.tms import TmsUnavailable
from tests.fake_tms import FakeTms

browser = TestClient(main.app)


@pytest.fixture
def tms(monkeypatch):
    fake = FakeTms(today=datetime(2026, 12, 21).date())
    monkeypatch.setattr(accounts, "_clients", {"own": fake.client()})  # all of them, so no test leaves a client behind
    monkeypatch.setattr(chat, "now_ist", lambda: datetime(2026, 12, 21, 11, 0, tzinfo=IST))
    monkeypatch.setattr(writes, "now_ist", lambda: chat.now_ist())
    return fake


@pytest.fixture
def intake(tms):
    return Intake(accounts.client_for("own"), clock=tms.clock)


def chats() -> list[str]:
    """The parcel number of every chat."""
    with Session() as session:
        return sorted(session.scalars(select(Conversation.awb)))


def count(table) -> int:
    with Session() as session:
        return session.query(table).count()


def test_a_new_failed_delivery_starts_one_chat(tms, intake):
    tms.add_parcel("DLV1", language="en")
    for _ in range(3):
        intake.read_list()
    assert chats() == ["DLV1"] and count(Message) == 1
    with Session() as session:
        assert session.scalar(select(Ndr.conversation_id)) == session.scalar(select(Conversation.id))


def test_a_second_failure_of_the_same_parcel_gets_its_own_chat(tms, intake):
    tms.add_parcel("DLV1")
    intake.read_list()
    tms.ndrs["DLV1"] = tms.ndrs["DLV1"] | {"ndr_id": "NDR-again", "attempt_no": 2}
    intake.read_list()
    assert chats() == ["DLV1", "DLV1"]


def test_an_old_failed_delivery_is_saved_but_nobody_is_messaged(tms, intake):
    tms.add_parcel("OLD", hours_ago=25)
    tms.add_parcel("NEW", hours_ago=23)
    intake.read_list()
    assert count(Ndr) == 2 and chats() == ["NEW"]


def test_a_person_who_said_stop_gets_no_message(tms, intake):
    tms.add_parcel("DLV1", phone="9000000005")
    intake.read_list()
    with Session() as session:
        first = session.scalar(select(Conversation.id))
    chat.customer_says(first, "STOP")
    before = count(Message)
    tms.add_parcel("DLV2", phone="9000000005")
    intake.read_list()
    assert count(Message) == before
    with Session() as session:
        assert set(session.scalars(select(Conversation.status))) == {"stopped"}


# The same one twice


def test_the_database_refuses_a_second_chat_for_the_same_failed_delivery(tms):
    ndr = tms.ndrs[tms.add_parcel("DLV1")]
    client = accounts.client_for("own")
    chat.start_chat(client, ndr, Ndr(id=ndr["ndr_id"], awb="DLV1", ndr=ndr))
    with pytest.raises(IntegrityError):
        chat.start_chat(client, ndr, Ndr(id=ndr["ndr_id"], awb="DLV1", ndr=ndr))
    assert (count(Ndr), count(Conversation), count(Message)) == (1, 1, 1)


def test_eight_at_the_same_moment_make_one_chat(tms):
    ndr = tms.ndrs[tms.add_parcel("DLV1")]
    client, together = accounts.client_for("own"), threading.Barrier(8)

    def work(_):
        together.wait()
        take_in(client, ndr)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(work, range(8)))  # raises if one of them failed
    assert (count(Ndr), count(Conversation), count(Message)) == (1, 1, 1)


def test_a_chat_that_a_tester_opened_with_our_key_is_not_doubled(tms, intake):
    body = {"awb": tms.add_parcel("DLV1"), "tms_api_key": "test-key"}
    first = browser.post("/api/eval/conversations", json=body).json()
    intake.read_list()
    assert chats() == ["DLV1"]
    with Session() as session:
        assert session.scalar(select(Ndr.conversation_id)) == first["conversation_id"]


def test_testers_can_open_a_chat_that_we_have_opened_already(tms, intake):
    tms.add_parcel("DLV1")
    intake.read_list()
    answer = browser.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "test-key"})
    assert answer.status_code == 200 and len(answer.json()["messages"]) == 1


# Which pages we read


def test_all_new_ones_are_found_even_if_they_fill_more_than_one_page(tms, intake):
    for number in range(100):
        tms.add_parcel(f"OLD{number}", hours_ago=100)
    intake.read_list()
    for number in range(60):
        tms.add_parcel(f"NEW{number}")
    intake.read_list()
    assert len(chats()) == 60


def test_without_news_we_read_only_the_last_page_and_one_more(tms, intake):
    for number in range(160):
        tms.add_parcel(f"OLD{number}", hours_ago=100)
    intake.read_list()
    tms.pages_read.clear()
    for _ in range(4):
        intake.read_list()
    assert tms.pages_read == [4, 2, 4, 3, 4, 4, 4, 1]


def test_the_slow_walk_finds_what_did_not_come_at_the_end(tms, intake):
    for number in range(120):
        tms.add_parcel(f"OLD{number}", hours_ago=100)
    intake.read_list()
    late = tms.ndrs["OLD70"]
    tms.ndrs["OLD70"] = late | {"ndr_id": "NDR-again", "attempted_at": tms.ndrs[tms.add_parcel("NEW")]["attempted_at"]}
    for _ in range(3):
        intake.read_list()
    assert chats() == ["NEW", "OLD70"]


def test_a_list_that_became_shorter_is_no_problem(tms, intake):
    for number in range(101):
        tms.add_parcel(f"OLD{number}", hours_ago=100)
    intake.read_list()
    for number in range(60):
        tms.parcels[f"OLD{number}"]["status"] = "RTO_CONFIRMED"
    tms.add_parcel("NEW")
    intake.read_list()
    assert chats() == ["NEW"]


def test_a_strange_record_does_not_stop_the_others(tms, intake):
    tms.add_parcel("DLV1")
    del tms.ndrs["DLV1"]["attempted_at"]
    tms.add_parcel("DLV2")
    intake.read_list()
    assert chats() == ["DLV2"]


# When we ask, and who goes first


def test_we_ask_once_a_minute_and_sooner_after_a_webhook(tms, intake):
    def asks_after(seconds):
        tms.pages_read.clear()
        tms.clock.sleep(seconds)
        intake.ask_if_due()
        return tms.pages_read != []

    assert asks_after(0)
    assert not asks_after(59)
    assert asks_after(1)
    intake.webhook()
    assert not asks_after(9)  # so many webhooks cannot use up our calls
    assert asks_after(1)
    assert not asks_after(10)  # one webhook counts once


def test_a_webhook_only_wakes_us_and_its_content_does_not_matter(tms, intake, monkeypatch):
    monkeypatch.setattr(main, "intake", intake)
    tms.add_parcel("DLV1")
    for body in ({"awb": "FAKE"}, ["nonsense"]):
        assert browser.post("/webhooks/ndr", json=body).json() == {"ok": True}
    assert browser.post("/webhooks/ndr", content=b"\xff not json").status_code == 200
    assert chats() == [] and tms.pages_read == []
    intake.ask_if_due()
    assert chats() == ["DLV1"] and intake.webhooks == 3


def test_reading_the_list_gives_way_to_customers(tms, intake):
    tms.add_parcel("DLV1")
    client = accounts.client_for("own")
    for _ in range(15):
        client.check_pincode("400001")
    before = tms.clock.now
    with pytest.raises(TmsUnavailable):
        intake.read_list()
    assert tms.clock.now - before < 10  # it does not wait, because the worker has other work too
    assert client.get_ndr("DLV1") and tms.clock.now - before < 10  # and customers still find a free call


def test_a_tms_that_is_down_is_asked_again_later(tms, intake):
    tms.add_parcel("DLV1")
    tms.down = True
    intake.ask_if_due()
    tms.down = False
    tms.clock.sleep(60)
    intake.ask_if_due()
    assert chats() == ["DLV1"]


def test_the_worker_reads_the_list_after_its_other_jobs():
    assert main.JOBS[-1] == main.intake.ask_if_due
