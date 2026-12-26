"""The limiter and the client: waiting, retrying, giving up, and finding the sandbox of a key."""

import httpx
import pytest

from app.config import Settings
from app.tms import PATIENCE, RateLimiter, TmsClient, TmsRejected, TmsUnavailable
from tests.fake_tms import FakeClock

OK = httpx.Response(200, json={"fine": True})
BROKEN = httpx.Response(500, json={"error": {"code": "INTERNAL", "message": ""}})
SUNDAY = httpx.Response(422, json={"error": {"code": "SUNDAY", "message": "No deliveries on Sunday"}})
TOO_MANY = httpx.Response(429, json={"error": {"code": "RATE_LIMITED", "message": ""}}, headers={"Retry-After": "33"})
NO_KEY = httpx.Response(401, json={"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}})
LOST = httpx.ReadTimeout("no answer")
BOTH = ["http://tms.test", "http://second.test"]


def make_client(*answers, urls=BOTH[:1]):
    """A client whose TMS gives these answers, one after the other."""
    clock, seen = FakeClock(), []

    def handle(request):
        seen.append(request)
        answer = answers[len(seen) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    limiter = RateLimiter(clock=clock, sleep=clock.sleep)
    client = TmsClient(urls, "test-key", limiter=limiter, transport=httpx.MockTransport(handle))
    return client, clock, seen


def book(client):
    return client.write("DLV1", "reattempt", {"date": "2026-12-25", "slot": "evening"}, key="DLV1:reattempt:a")


def test_never_more_than_28_calls_in_any_60_seconds():
    clock = FakeClock()
    limiter = RateLimiter(clock=clock, sleep=clock.sleep)
    sent = []
    for _ in range(100):
        assert limiter.wait_turn(stop_at=clock.now + 600)
        sent.append(clock.now)
        clock.sleep(0.6)
    assert max(sum(1 for t in sent if start <= t < start + 60) for start in sent) == 28


def test_background_work_leaves_room_for_customers():
    clock = FakeClock()
    limiter = RateLimiter(clock=clock, sleep=clock.sleep)
    while limiter.wait_turn(clock.now, background=True):
        pass
    assert limiter.wait_turn(clock.now) is True  # a customer still gets a call at once


def test_retries_a_500_and_a_lost_answer_with_the_same_key():
    client, _, seen = make_client(BROKEN, LOST, OK)
    answer, tries = book(client)
    assert (answer, tries) == ({"fine": True}, 3)
    assert {r.headers["Idempotency-Key"] for r in seen} == {"DLV1:reattempt:a"}


def test_does_not_retry_a_clear_no():
    client, _, seen = make_client(SUNDAY)
    with pytest.raises(TmsRejected) as no:
        book(client)
    assert no.value.code == "SUNDAY" and len(seen) == 1


def test_waits_as_long_as_the_tms_says_after_too_many_calls():
    client, clock, _ = make_client(TOO_MANY, OK)
    before = clock.now
    client.write("DLV1", "rto", {}, key="k", give_up_after=60)
    assert clock.now - before >= 33


def test_gives_up_in_time():
    client, clock, _ = make_client(*[BROKEN] * 50)
    before = clock.now
    with pytest.raises(TmsUnavailable):
        book(client)
    assert clock.now - before < PATIENCE + 8  # the limit, plus at most one last pause


def hosts(seen):
    return [request.url.host.removesuffix(".test") for request in seen]


def test_a_key_of_the_second_sandbox_is_found_and_the_client_stays_there():
    client, _, seen = make_client(NO_KEY, OK, BROKEN, OK, urls=BOTH)
    assert book(client) == ({"fine": True}, 2)
    book(client)
    assert hosts(seen) == ["tms", "second", "second", "second"]
    assert len({request.headers["Idempotency-Key"] for request in seen}) == 1
    assert {request.headers["Authorization"] for request in seen} == {"Bearer test-key"}


def test_a_key_that_no_sandbox_knows_is_refused_after_asking_each_once():
    client, _, seen = make_client(NO_KEY, NO_KEY, urls=BOTH)
    with pytest.raises(TmsRejected) as no:
        book(client)
    assert no.value.code == "UNAUTHORIZED" and hosts(seen) == ["tms", "second"]


def test_any_other_no_is_final():
    client, _, seen = make_client(SUNDAY, urls=BOTH)
    with pytest.raises(TmsRejected) as no:
        book(client)
    assert no.value.code == "SUNDAY" and hosts(seen) == ["tms"]


def test_a_sandbox_that_is_down_does_not_block_a_key_of_the_other_one():
    client, _, seen = make_client(BROKEN, OK, urls=BOTH)
    assert book(client)[1] == 2 and hosts(seen) == ["tms", "second"]
    client, _, seen = make_client(LOST, NO_KEY, BROKEN, OK, urls=BOTH)
    assert book(client)[1] == 4 and hosts(seen) == ["tms", "second", "tms", "tms"]


def test_a_key_is_not_called_wrong_while_one_sandbox_is_silent():
    client, _, _ = make_client(NO_KEY, *[BROKEN] * 20, urls=BOTH)
    with pytest.raises(TmsUnavailable):
        book(client)


def test_a_sandbox_that_refuses_its_own_key_for_a_moment_is_found_again():
    client, _, seen = make_client(OK, NO_KEY, NO_KEY, OK, urls=BOTH)
    book(client)
    with pytest.raises(TmsRejected):
        book(client)
    book(client)
    assert hosts(seen) == ["tms", "tms", "second", "tms"]


def test_without_a_second_address_there_is_only_one_sandbox():
    client, _, seen = make_client(NO_KEY, urls=Settings(tms_base_url=BOTH[0], tms_second_url="").tms_urls)
    with pytest.raises(TmsRejected):
        book(client)
    assert hosts(seen) == ["tms"]


def test_refuses_to_send_a_write_without_a_key():
    client, _, seen = make_client(OK)
    with pytest.raises(ValueError):
        client.write("DLV1", "rto", {}, key="")
    assert seen == []
