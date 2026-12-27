"""A stand-in for the TMS. Tests never call the real one.

It copies what the real sandbox did when we tested it (docs/discovery.md). It also does the one
thing the sandbox never did for us: it can lose the answer to a write that worked.
"""

import json
import random
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import httpx

from app.tms import RateLimiter, TmsClient

NOT_SERVED = {"999999", "000000", "400001"}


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
        self.no_new_parcels = False  # True: the sandbox makes no test parcels, all other calls work
        self.stuck_date = None  # calls that ask for this date fail, all others work
        self.only_key = None  # set: every other API key is refused, as the real sandboxes do
        self.clock = FakeClock()
        self.parcels: dict[str, dict] = {}
        self.ndrs: dict[str, dict] = {}  # the failed delivery of each parcel
        self.pages_read: list[int] = []
        self.asked_for_parcels = 0
        self.answers: dict[str, dict] = {}  # the first answer given for each key
        self.calls_in_minute = Counter()
        self._luck = random.Random(7)  # the same "luck" on every run
        self._lock = threading.Lock()

    def client(self, account="own") -> TmsClient:
        limiter = RateLimiter(clock=self.clock, sleep=self.clock.sleep)
        transport = httpx.MockTransport(self._handle)
        return TmsClient(["http://tms.test"], "test-key", account, limiter=limiter, transport=transport)

    def add_parcel(
        self, awb: str, reason="CUSTOMER_NOT_REACHABLE", remark="Phone switched off, no answer at door",
        language=None, city="Mumbai", pincode="400013", brand="Wakefit", phone="9000000001",
        hours_ago=1, customer="Test Person",
    ) -> str:  # fmt: skip
        address = {"line1": "108, Civil Lines", "city": city, "pincode": pincode}
        self.parcels[awb] = {
            "awb": awb,
            "status": "NDR",
            "payment_mode": "COD",
            "payment_link": None,
            "address": address,
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"event": "DELIVERY_FAILED", "detail": reason}],
        }
        self.ndrs[awb] = {
            "ndr_id": f"NDR-{awb}",
            "awb": awb,
            "brand": brand,
            "reason_code": reason,
            "courier_remark": remark,
            "attempt_no": 1,
            "attempted_at": (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(),
            "payment_mode": "COD",
            "cod_amount": 399,
            "customer": {"name": customer, "phone": phone, "preferred_language": language},
            "address": address,
            "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}],
        }
        return awb

    def bookings(self, awb: str) -> list[str]:
        """Every re-attempt the courier would see, for example ["2026-12-25 evening"]."""
        return [e["detail"] for e in self.parcels[awb]["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            if self.only_key and request.headers["Authorization"] != f"Bearer {self.only_key}":
                return _error(401, "UNAUTHORIZED")
            minute = int(self.clock.now // 60)
            self.calls_in_minute[minute] += 1
            if self.calls_in_minute[minute] > 30:
                wait = 60 - int(self.clock.now % 60)
                return _error(429, "RATE_LIMITED", {"Retry-After": str(wait)})
            stuck = self.stuck_date and self.stuck_date.encode() in request.content
            if self.down or stuck or self._luck.random() < self.fail:
                return _error(500, "INTERNAL")
            parts = request.url.path.split("/")  # for example /v1/shipments/{awb}/{action}
            if parts[2] == "ndr":
                if "awb" not in request.url.params:
                    return self._list(int(request.url.params["page"]))
                ndr = self.ndrs.get(request.url.params["awb"])
                return httpx.Response(
                    200, json={"data": [ndr | {"status": "closed" if self._solved(ndr) else "open"}] if ndr else []}
                )
            if parts[2] == "sandbox":  # makes a new parcel whose delivery failed
                self.asked_for_parcels += 1
                if self.no_new_parcels:
                    return _error(500, "INTERNAL")
                body, awb = json.loads(request.content), f"DLVS{len(self.parcels):08X}"
                self.add_parcel(
                    awb, body["reason_code"], language=body["language"], hours_ago=0, customer=body["customer_name"]
                )
                return httpx.Response(200, json={"awb": awb})
            if parts[2] == "pincodes":
                valid = len(parts[3]) == 6
                served = valid and parts[3] not in NOT_SERVED
                return httpx.Response(200, json={"pincode": parts[3], "valid": valid, "serviceable": served})
            parcel = self.parcels.get(parts[3])
            if parcel is None:
                return _error(404, "NOT_FOUND")
            if request.method == "GET":
                return httpx.Response(200, json=parcel)
            return self._write(request, parcel, action=parts[4])

    def _solved(self, ndr: dict) -> bool:
        return self.parcels[ndr["awb"]]["status"] in ("REATTEMPT_SCHEDULED", "RTO_CONFIRMED")

    def _list(self, page: int) -> httpx.Response:
        """50 open ones on each page, the newest at the end."""
        self.pages_read.append(page)
        rows = [ndr for ndr in self.ndrs.values() if not self._solved(ndr)]
        return httpx.Response(200, json={"data": rows[(page - 1) * 50 : page * 50], "total": len(rows)})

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
            detail = f"{body['date']} {body['slot']}" + (f": {body['note']}" if body.get("note") else "")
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


def two_sandboxes(first: FakeTms, second: FakeTms):
    """Takes the place of TmsClient in a test. The two addresses lead to these two stand-ins."""
    at = {"tms.test": first, "second.test": second}
    transport = httpx.MockTransport(lambda request: at[request.url.host]._handle(request))

    def client(urls, api_key, account) -> TmsClient:
        limiter = RateLimiter(clock=first.clock, sleep=first.clock.sleep)
        return TmsClient(urls, api_key, account, limiter=limiter, transport=transport)

    return client


def _error(status: int, code: str, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": ""}}, headers=headers)
