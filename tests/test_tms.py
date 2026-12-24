"""The limiter and the client: waiting, retrying and giving up."""

import httpx
import pytest

from app.tms import PATIENCE, RateLimiter, TmsClient, TmsRejected, TmsUnavailable
from tests.fake_tms import FakeClock

OK = httpx.Response(200, json={"fine": True})
BROKEN = httpx.Response(500, json={"error": {"code": "INTERNAL", "message": ""}})
SUNDAY = httpx.Response(422, json={"error": {"code": "SUNDAY", "message": "No deliveries on Sunday"}})
TOO_MANY = httpx.Response(429, json={"error": {"code": "RATE_LIMITED", "message": ""}}, headers={"Retry-After": "33"})
LOST = httpx.ReadTimeout("no answer")


def make_client(*answers):
    """A client whose TMS gives these answers, one after the other."""
    clock, seen = FakeClock(), []

    def handle(request):
        seen.append(request)
        answer = answers[len(seen) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    limiter = RateLimiter(clock=clock, sleep=clock.sleep)
    client = TmsClient("http://tms.test", "test-key", limiter=limiter, transport=httpx.MockTransport(handle))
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


def test_refuses_to_send_a_write_without_a_key():
    client, _, seen = make_client(OK)
    with pytest.raises(ValueError):
        client.write("DLV1", "rto", {}, key="")
    assert seen == []
