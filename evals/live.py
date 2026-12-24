"""Plays 20 chats against a running site and the REAL TMS sandbox, the way the jury does.

    python -m evals.live http://127.0.0.1:8000

For each chat it makes a new test parcel, talks through the two test endpoints, and then reads the
parcel from the TMS. It needs TMS_API_KEY in .env, and takes about 5 minutes because of the TMS limit.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx

from app.config import settings
from app.dates import now_ist
from app.tms import RateLimiter, TmsClient

KEY = settings.tms_api_key.get_secret_value()
# The site uses the same key, so we take only a part of the 30 calls a minute.
tms = TmsClient(settings.tms_base_url, KEY, limiter=RateLimiter(limit=10))


def working_day(days_ahead: int) -> str:
    day = now_ist().date() + timedelta(days=days_ahead)
    return (day + timedelta(days=1) if day.weekday() == 6 else day).isoformat()


TOMORROW, DAY_AFTER = working_day(1), working_day(2)
MISSED, LATER, ADDRESS, REFUSED, CASH = (
    "CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "CUSTOMER_REFUSED", "COD_NOT_READY",
)  # fmt: skip

# Reason, language, what the customer writes, and what we must find in the TMS afterwards.
CHATS = [
    (MISSED, "hinglish", ["bhaiya kal shaam ko le aana, ghar pe hi hu", "haan ji"], {"booked": (TOMORROW, "evening")}),
    (MISSED, "en", ["was in a meeting, can u come tmrw after 6", "yep"], {"booked": (TOMORROW, "evening")}),
    (MISSED, "hi", ["परसों सुबह ले आइए, आज घर पर कोई नहीं है", "जी हाँ"], {"booked": (DAY_AFTER, "morning")}),
    (MISSED, "ta", ["நாளைக்கு மதியம் கொண்டு வாங்க", "சரி"], {"booked": (TOMORROW, "afternoon")}),
    (LATER, "ta", ["naalai kaalai vaanga", "aamam"], {"booked": (TOMORROW, "morning")}),
    (LATER, "hinglish", ["kal subah", "nahi shaam ko", "haan"], {"booked": (TOMORROW, "evening")}),
    (LATER, "en", ["tomorrow morning", "yes", "sorry, evening is better", "yes"], {"booked": (TOMORROW, "evening")}),
    (ADDRESS, "en", ["Wrong address. It's Flat 7B, Lotus Heights, Hill Road, near Mehboob Studio, 400050", "yes correct"],
     {"address": ("Flat 7B", "Mehboob Studio", "400050")}),
    (ADDRESS, "hinglish", ["pata galat hai, makan no 45 gali no 3 Shastri Nagar, hanuman mandir ke paas, 40001",
                           "sorry 400013", "haan sahi hai"], {"address": ("45", "hanuman mandir", "400013")}),
    (ADDRESS, "hi", ["सही पता है मकान 12, गांधी रोड, डाकघर के पास, पिनकोड ४०००१४", "हाँ सही है"],
     {"address": ("12", "डाकघर", "400014")}),
    (ADDRESS, "ta", ["முகவரி தவறு. வீடு 8, அண்ணா தெரு, பிள்ளையார் கோவில் அருகில், 600020", "ஆமாம்"],
     {"address": ("8", "பிள்ளையார் கோவில்", "600020")}),
    (ADDRESS, "en", ["House 9, Palm Street, opposite City Mall, 999999", "ok then 400050", "yes"],
     {"address": ("House 9", "City Mall", "400050")}),
    (REFUSED, "hinglish", ["maine kuch order hi nahi kiya tha", "haan wapas le jao"], {"status": "RTO_CONFIRMED"}),
    (REFUSED, "en", ["no I don't want it", "wait, my wife ordered it. bring it tomorrow evening", "yes"],
     {"booked": (TOMORROW, "evening")}),
    (REFUSED, "en", ["give me 20% off and I will take it"], {"nothing": True}),
    (CASH, "hinglish", ["cash nahi hai abhi, upi se kar du?", "haan"], {"prepaid": True}),
    (CASH, "hi", ["ऑनलाइन पेमेंट का लिंक भेज दीजिए और कल शाम को ले आना", "हाँ"],
     {"prepaid": True, "booked": (TOMORROW, "evening")}),
    (MISSED, "en", ["STOP", "hello?"], {"opted_out": True}),
    (MISSED, "hinglish", ["bekaar service hai tumhari, dimaag kharab kar diya"], {"nothing": True}),
    (MISSED, "ta", ["இன்று கிரிக்கெட் ஸ்கோர் என்ன?"], {"nothing": True}),
]  # fmt: skip


def play(number: int, site: httpx.Client) -> tuple[list[str], list[str]]:
    """One chat. Returns everything that was said, and everything that is wrong."""
    reason, language, turns, expected = CHATS[number]
    awb = tms.make_test_parcel(reason, language)
    started = site.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": KEY}).raise_for_status().json()
    log = [f"  agent    {message['text']}" for message in started["messages"]]
    for turn in turns:
        answer = site.post(
            f"/api/eval/conversations/{started['conversation_id']}/messages", json={"text": turn}
        ).raise_for_status()
        seconds = answer.elapsed.total_seconds()
        log.append(f"  customer {turn}")
        log += [f"  agent    {message['text']}  [{seconds:.1f} s]" for message in answer.json()["messages"]]
        if turns[0] == "STOP" and turn != "STOP" and answer.json()["messages"]:
            return log, ["it answered after STOP"]

    found = tms.get_shipment(awb)
    problems = []
    booked = found["next_attempt"] and (found["next_attempt"]["date"], found["next_attempt"]["slot"])
    if booked != expected.get("booked"):
        problems.append(f"booked {booked}")
    if (found["payment_mode"] == "PREPAID_PENDING") != expected.get("prepaid", False):
        problems.append(f"payment {found['payment_mode']}")
    if found["opted_out"] != expected.get("opted_out", False):
        problems.append(f"opted out: {found['opted_out']}")
    if "status" in expected and found["status"] != expected["status"]:
        problems.append(f"status {found['status']}")
    if "address" in expected:
        line1, landmark, pincode = expected["address"]
        address = found["address"]
        if (
            line1 not in address["line1"]
            or landmark not in str(address.get("landmark"))
            or address["pincode"] != pincode
        ):
            problems.append(f"address {address}")
    if "nothing" in expected and [event["event"] for event in found["timeline"]] != ["DELIVERY_FAILED"]:
        problems.append(f"something was saved: {found['timeline']}")
    return log, problems


def main() -> None:
    site = httpx.Client(base_url=sys.argv[1], timeout=120)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda number: play(number, site), range(len(CHATS))))
    for number, (log, problems) in enumerate(results):
        print(f"\n{number + 1}. {'WRONG: ' + '; '.join(problems) if problems else 'right'}")
        print("\n".join(log).replace("\n", "\n    "))
    print(f"\n{sum(not problems for _, problems in results)} of {len(CHATS)} chats ended as expected")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
