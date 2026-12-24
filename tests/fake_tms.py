"""A stand-in for the TMS. Tests never call the real one.

It copies what the real sandbox did when we tested it (docs/discovery.md). It also does the one
thing the sandbox never did for us: it can lose the answer to a write that worked.
"""

import json
import random
import threading
from collections import Counter
from datetime import date, timedelta

import httpx

from app.tms import RateLimiter, TmsClient

NOT_SERVED = {"999999", "000000"}


class FakeClock:
    """Sleeping only moves this clock forward, so tests never really wait."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeTms:
    def __init__(self, lose=0.0, fail=0.0, ignore_keys=False, today=date(2026, 12, 24)):
        self.lose = lose  # how often a write works but its answer gets lost
        self.fail = fail  # how often a call fails before anything happens
        self.ignore_keys = ignore_keys  # behave as if we never sent an Idempotency-Key
        self.today = today
        self.down = False  # True: every call fails
        self.stuck_date = None  # calls that ask for this date fail, all others work
        self.clock = FakeClock()
        self.parcels: dict[str, dict] = {}
        self.answers: dict[str, dict] = {}  # the first answer given for each key
        self.calls_in_minute = Counter()
        self._luck = random.Random(7)  # the same "luck" on every run
        self._lock = threading.Lock()

    def client(self, account="own") -> TmsClient:
        limiter = RateLimiter(clock=self.clock, sleep=self.clock.sleep)
        transport = httpx.MockTransport(self._handle)
        return TmsClient("http://tms.test", "test-key", account, limiter=limiter, transport=transport)

    def add_parcel(self, awb: str) -> str:
        self.parcels[awb] = {
            "awb": awb,
            "status": "NDR",
            "payment_mode": "COD",
            "payment_link": None,
            "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
            "next_attempt": None,
            "opted_out": False,
            "timeline": [],
        }
        return awb

    def bookings(self, awb: str) -> list[str]:
        """Every re-attempt the courier would see, for example ["2026-12-25 evening"]."""
        return [e["detail"] for e in self.parcels[awb]["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            minute = int(self.clock.now // 60)
            self.calls_in_minute[minute] += 1
            if self.calls_in_minute[minute] > 30:
                wait = 60 - int(self.clock.now % 60)
                return _error(429, "RATE_LIMITED", {"Retry-After": str(wait)})
            stuck = self.stuck_date and self.stuck_date.encode() in request.content
            if self.down or stuck or self._luck.random() < self.fail:
                return _error(500, "INTERNAL")
            parts = request.url.path.split("/")  # /v1/shipments/{awb} or /v1/shipments/{awb}/{action}
            parcel = self.parcels.get(parts[3])
            if parcel is None:
                return _error(404, "NOT_FOUND")
            if request.method == "GET":
                return httpx.Response(200, json=parcel)
            return self._write(request, parcel, action=parts[4])

    def _write(self, request, parcel, action) -> httpx.Response:
        key = None if self.ignore_keys else request.headers.get("Idempotency-Key")
        answer = self.answers.get(key)
        if answer is None:
            problem = self._apply(parcel, action, json.loads(request.content))
            if problem:
                return _error(409 if problem == "OPTED_OUT" else 422, problem)
            answer = json.loads(json.dumps(parcel))  # a copy, so later changes do not alter it
            if key:
                self.answers[key] = answer
        if self._luck.random() < self.lose:
            raise httpx.ReadTimeout("the write worked, but its answer got lost", request=request)
        return httpx.Response(200, json=answer)

    def _apply(self, parcel, action, body) -> str | None:
        """Change the parcel. Returns an error code if the TMS would refuse."""
        if parcel["opted_out"] and action != "opt-out":
            return "OPTED_OUT"
        event, detail = "", ""
        if action == "reattempt":
            allowed = [(self.today + timedelta(days=n)).isoformat() for n in range(4)]
            if body["date"] not in allowed:
                return "BAD_DATE"
            if date.fromisoformat(body["date"]).weekday() == 6:
                return "SUNDAY"
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return "BAD_SLOT"
            parcel["status"] = event = "REATTEMPT_SCHEDULED"
            parcel["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            detail = f"{body['date']} {body['slot']}"
        elif action == "address":
            if len(body["pincode"]) != 6:
                return "BAD_PINCODE"
            if body["pincode"] in NOT_SERVED:
                return "NOT_SERVICEABLE"
            event, detail = "ADDRESS_UPDATED", body["pincode"]
            parcel["address"] = {**parcel["address"], **body}
        elif action == "payment-mode":
            event = "PAYMENT_LINK_SENT"
            parcel["payment_mode"] = "PREPAID_PENDING"
            parcel["payment_link"] = f"https://pay.dellivery.example/{parcel['awb']}"
        elif action == "rto":
            parcel["status"] = event = "RTO_CONFIRMED"
        elif action == "opt-out":
            event, parcel["opted_out"] = "CUSTOMER_OPTED_OUT", True
        parcel["timeline"].append({"event": event, "detail": detail})
        return None


def _error(status: int, code: str, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": ""}}, headers=headers)
