"""Everything we say to the TMS goes through this file.

RateLimiter keeps us under the limit of 30 calls a minute for each key.
TmsClient   sends a call, and tries again when trying again can help.
"""

import random
import threading
import time
from collections import Counter, deque
from urllib.parse import quote
from uuid import uuid4

import httpx

WINDOW = 60  # seconds
PAGE_SIZE = 50  # the TMS never gives more on one page
SANDBOX_RESTS = 120  # seconds, after it could not make a test parcel
PATIENCE = 65.0  # seconds. "Too many requests" lasts a minute at most, and then there is time for one more call


class TmsRejected(Exception):
    """The TMS understood the call and said no, for example SUNDAY. Trying again cannot help."""

    def __init__(self, code: str, message: str, tries: int):
        super().__init__(f"{code}: {message}")
        self.code, self.tries = code, tries


class TmsUnavailable(Exception):
    """No clear answer in time. A write may or may not have worked, so it has to be sent again."""

    def __init__(self, reason: str, tries: int):
        super().__init__(reason)
        self.reason, self.tries = reason, tries


class RateLimiter:
    """Allows `limit` calls in any 60 seconds. We stay 2 below the real limit to be safe.

    Background work may use only `background_limit` of them, so a customer who is waiting
    for a reply always finds a free call.
    """

    def __init__(self, limit=28, background_limit=15, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.background_limit = limit, background_limit
        self.clock, self.sleep = clock, sleep  # tests replace these two, so they never really wait
        self._sent = deque()  # when each recent call was sent
        self._paused_until = 0.0  # set when the TMS says "too many requests"
        self._lock = threading.Lock()  # many web requests share one limiter

    def wait_turn(self, stop_at: float, background: bool = False) -> bool:
        """Wait until we may send a call. Returns False if that would be later than stop_at."""
        allowed = self.background_limit if background else self.limit
        while True:
            with self._lock:
                now = self.clock()
                while self._sent and now - self._sent[0] >= WINDOW:
                    self._sent.popleft()
                free_at = max(now, self._paused_until)
                if len(self._sent) >= allowed:
                    # We may send once this older call is more than 60 seconds old.
                    free_at = max(free_at, self._sent[-allowed] + WINDOW)
                if free_at > stop_at:
                    return False
                if free_at <= now:
                    self._sent.append(now)
                    return True
            self.sleep(free_at - now)

    def pause(self, seconds: float) -> None:
        with self._lock:
            self._paused_until = max(self._paused_until, self.clock() + seconds)


class TmsClient:
    """Talks to the TMS with the API key of one account.

    There are two sandboxes, and a key works in one of them only. The client finds out in which.
    """

    def __init__(
        self, urls: list[str], api_key: str, account="own", limiter: RateLimiter | None = None, transport=None
    ):
        # The slowest answer in our tests took 1.2 seconds, so 5 seconds means it is not coming.
        # Tests pass a transport that leads to the fake TMS.
        headers = {"Authorization": f"Bearer {api_key}"}
        self._sandboxes = [
            httpx.Client(base_url=url, headers=headers, timeout=5.0, transport=transport) for url in urls
        ]
        self._home = None  # the sandbox that has accepted our key
        self.account = account  # only the saved writes of this account go out with this key
        self.limiter = limiter or RateLimiter()
        self.counts = Counter()  # shown on the health page
        self._no_parcels_until = 0.0
        self._counts_lock = threading.Lock()

    # Reading

    def list_ndrs(self, page: int = 1, status: str = "open") -> dict:
        """New NDRs are added at the end, so they are on the last page.

        Nobody waits for this. If there is no free call soon, we give up and ask again a minute later.
        """
        params = {"status": status, "page": page, "per_page": PAGE_SIZE}
        return self._call("GET", "/v1/ndr", params=params, background=True, give_up_after=10)[0]

    def get_ndr(self, awb: str, give_up_after: float = PATIENCE) -> dict | None:
        rows = self._call("GET", "/v1/ndr", params={"awb": awb}, give_up_after=give_up_after)[0]["data"]
        return rows[0] if rows else None

    def get_shipment(self, awb: str, give_up_after: float = PATIENCE) -> dict:
        return self._call("GET", f"/v1/shipments/{quote(awb, safe='')}", give_up_after=give_up_after)[0]

    def check_pincode(self, pincode: str) -> dict:
        return self._call("GET", f"/v1/pincodes/{quote(pincode, safe='')}")[0]

    # Writing

    def write(self, awb: str, action: str, payload: dict, key: str, give_up_after: float = PATIENCE):
        """Change a parcel. Returns the answer and the number of tries."""
        path = f"/v1/shipments/{quote(awb, safe='')}/{action}"
        return self._call("POST", path, body=payload, key=key, give_up_after=give_up_after)

    def make_test_parcel(self, reason_code: str, language: str, customer="Test Person", give_up_after=PATIENCE) -> str:
        """Only the sandbox can do this. Returns the number of a new failed delivery.

        After a failure we do not ask again for two minutes, so the next visitors do not wait for the same failure.
        """
        if self.limiter.clock() < self._no_parcels_until:
            raise TmsUnavailable("NO_NEW_PARCELS", 0)
        body = {"reason_code": reason_code, "language": language, "customer_name": customer}
        try:
            answer, _ = self._call("POST", "/v1/sandbox/ndr", body=body, key=uuid4().hex, give_up_after=give_up_after)
        except (TmsUnavailable, TmsRejected) as problem:
            if problem.tries:  # 0: we had no free call, so the sandbox may be fine
                self._no_parcels_until = self.limiter.clock() + SANDBOX_RESTS
            raise
        return answer["awb"]

    # The one place that sends anything

    def _call(self, method, path, params=None, body=None, key=None, background=False, give_up_after=PATIENCE):
        if method != "GET" and not key:
            raise ValueError("A write without a key could be booked twice")
        headers = {"Idempotency-Key": key} if key else None
        stop_at = self.limiter.clock() + give_up_after
        tries, reason, refused_by = 0, "RATE_LIMITED", set()

        while self.limiter.wait_turn(stop_at, background):
            tries += 1
            self._count("calls" if tries == 1 else "retries")
            # Until one has accepted our key they take turns, so a sandbox that is down cannot block the other one.
            left = [sandbox for sandbox in self._sandboxes if sandbox not in refused_by]
            sandbox = self._home or left[(tries - 1) % len(left)]
            try:
                response = sandbox.request(method, path, params=params, json=body, headers=headers)
                if response.status_code < 400:
                    self._home = sandbox
                    return response.json(), tries
            except (httpx.TransportError, ValueError) as error:
                # Timed out, connection dropped, or only half an answer arrived.
                reason = type(error).__name__
                self._count("no_answer")
            else:
                if response.status_code == 429:
                    self._count("rate_limited")
                    self.limiter.pause(float(response.headers.get("Retry-After", 5)))
                    continue  # wait_turn does the waiting
                if response.status_code == 401:
                    # It does not know our key, so it has changed nothing. Only if all of them say so, the key is wrong.
                    self._home = None
                    refused_by.add(sandbox)
                    if len(refused_by) < len(self._sandboxes):
                        continue
                if response.status_code < 500:
                    raise TmsRejected(*_error_of(response), tries)
                reason = f"HTTP_{response.status_code}"
                self._count("server_errors")

            # Wait longer after each failure: about 0.5, 1, 2, 4, then 8 seconds. The random part
            # stops many failed calls from all coming back at the same moment.
            self.limiter.sleep(min(8, 0.5 * 2 ** (tries - 1)) * random.uniform(0.5, 1))

        raise TmsUnavailable(reason, tries)

    def _count(self, name: str) -> None:
        with self._counts_lock:
            self.counts[name] += 1


def _error_of(response: httpx.Response) -> tuple[str, str]:
    """The TMS sends {"error": {"code", "message"}}. Something in between may send anything else."""
    try:
        error = response.json()["error"]
        return error["code"], error["message"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP_{response.status_code}", "no details"
