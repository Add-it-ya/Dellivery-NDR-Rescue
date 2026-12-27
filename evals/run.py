"""Plays test chats against the agent and checks what ends up in the TMS.

    python -m evals.run samples          the client's 300 sample chats
    python -m evals.run hard             our own harder chats (evals/hard_cases.jsonl)
    python -m evals.run hard --rules     the same without any AI, to see what the AI adds
    python -m evals.run jury             chats as a strict tester would write them (evals/jury_cases.jsonl)
    python -m evals.run notes            chats with a note for the courier (evals/notes_cases.jsonl)

It uses the real agent code and the fake TMS from the tests, so nothing is written to the real one.
AI answers are kept in evals/ai_answers.json. A second run costs nothing and gives the same result.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/eval.db?timeout=60"
os.environ["TMS_BASE_URL"], os.environ["TMS_API_KEY"] = "http://tms.test", "test-key"

from app import accounts, chat, writes
from app.config import settings
from app.dates import IST
from app.db import Base, Session, engine
from app.decide import CITIES
from app.form import Form, NotePieces
from app.models import Conversation
from app.reader import AiCall, Reader, checked
from app.replies import promises_money, say
from app.texts import TEXTS
from tests.fake_tms import FakeTms

FOLDER = Path(__file__).parent
MONDAY = "2026-12-21T11:00"  # tomorrow and the day after are both working days
NOTHING = {
    "booked": None, "bookings": 0, "address": None, "prepaid": False, "returned": False,
    "opted_out": False, "desk": None, "silent_after": None,
}  # fmt: skip

current = threading.local()  # every chat has its own "now"
chat.now_ist = writes.now_ist = lambda: current.now


class SavedAnswers:
    """Asks the AI only once for each message, and remembers the answer in a file."""

    def __init__(self, reader, rules_only: bool):
        self.reader, self.rules_only = reader, rules_only
        self.file = FOLDER / "ai_answers.json"
        self.answers = json.loads(self.file.read_text("utf-8")) if self.file.exists() else {}
        self.instructions, self.about_note = (
            hashlib.sha256((FOLDER.parent / "app" / name).read_bytes()).hexdigest()[:8]
            for name in ("prompt.txt", "note_prompt.txt")
        )
        self.lock, self.next_call, self.asked = threading.Lock(), 0.0, 0

    def read(self, text, asked, language):
        if self.rules_only:
            return None, []
        key = f"{self.instructions}|{asked}|{language}|{text}"
        if key not in self.answers:
            self._wait_turn()
            form, calls = self.reader.read(text, asked, language)
            if form is None:
                raise RuntimeError(f"The AI did not answer: {calls[-1].error}")
            self.answers[key] = vars(calls[-1])
        # We keep the raw answer and check it again each time, so a change in `checked` shows in the result.
        call = AiCall(**self.answers[key])
        return checked(Form.model_validate_json(call.answer), text, asked), [call]

    def find_note(self, text):
        if self.rules_only:
            return [], []
        key = f"{self.about_note}|note|{text}"
        if key not in self.answers:
            self._wait_turn()
            _, calls = self.reader.find_note(text)
            if calls[-1].error:
                raise RuntimeError(f"The AI did not answer: {calls[-1].error}")
            self.answers[key] = vars(calls[-1])
        call = AiCall(**self.answers[key])
        return NotePieces.model_validate_json(call.answer).pieces, [call]

    def _wait_turn(self):
        """Sarvam allows 60 calls a minute."""
        with self.lock:
            now = time.monotonic()
            self.next_call, self.asked = max(now, self.next_call) + 1.1, self.asked + 1
            wait = self.next_call - 1.1 - now
        time.sleep(wait)

    def save(self):
        used = {key: answer for key, answer in self.answers.items() if key.startswith((self.instructions, self.about_note))}
        self.file.write_text(json.dumps(used, ensure_ascii=False, indent=0, sort_keys=True), "utf-8", newline="\n")


def sample_cases() -> list[dict]:
    """The client's samples, with their labels turned into what we expect to find in the TMS."""
    cases = []
    lines = (FOLDER.parent / "pilot-pack" / "sample_conversations.jsonl").read_text("utf-8").splitlines()
    for sample in map(json.loads, lines):
        gold, expect = sample["gold"], dict(NOTHING)
        match gold["action"]:
            case "reattempt":
                day = datetime.fromisoformat(MONDAY) + timedelta(days=gold["day_offset"])
                expect |= {"booked": {"date": day.date().isoformat(), "slot": gold["slot"]}, "bookings": 1}
            case "address_update":
                expect["address"] = {part: gold[part] for part in ("line1", "landmark", "pincode")}
            case "prepaid":
                expect["prepaid"] = True
            case "rto":
                expect["returned"] = True
            case "opt_out":
                expect |= {"opted_out": True, "silent_after": 1}
                sample["customer_turns"].append("hello?")  # there must be no answer to this
            case "no_reply":
                expect["desk"] = True
        cases.append(
            {
                "id": sample["conversation_id"],
                "group": gold["action"],
                "language": sample["language"],
                "reason": sample["reason_code"],
                "city": sample["city"],
                "brand": sample["brand"],
                "now": MONDAY,
                "turns": sample["customer_turns"],
                "expect": expect,
            }  # fmt: skip
        )
    return cases


def own_cases(name: str) -> list[dict]:
    return [json.loads(line) for line in (FOLDER / f"{name}_cases.jsonl").read_text("utf-8").splitlines()]


def play(case: dict) -> dict:
    """Run one chat. Returns what was said, and everything that differs from what we expect."""
    current.now = datetime.fromisoformat(case["now"]).replace(tzinfo=IST)
    tms = FakeTms(today=current.now.date())
    client = tms.client(case["id"])
    accounts._clients[case["id"]] = client
    pincode = next((digits + "013" for digits, city in CITIES.items() if city == case.get("city")), "400013")
    language = "ta" if case["language"] == "tanglish" else case["language"]  # Tamil in Latin letters
    awb = tms.add_parcel(
        f"DLV-{case['id']}", case["reason"], case.get("remark", ""), language, case.get("city", "Mumbai"), pincode,
        case.get("brand", "Wakefit"),
    )  # fmt: skip
    talk, answers = chat.start_chat(client, tms.ndrs[awb])
    log = [("agent", text) for text in answers]
    silence = []
    for turn in case["turns"]:
        answers = chat.customer_says(talk, turn)
        log += [("customer", turn)] + [("agent", text) for text in answers]
        silence.append(not answers)
    if not case["turns"]:  # the customer never answers: one reminder, then the desk
        reminders = sum((chat.customer_is_silent(talk) for _ in range(3)), [])
        log += [("agent", text) for text in reminders]
    with Session() as session:
        state = session.get(Conversation, talk)
    problems = check(case, tms.parcels[awb], tms.bookings(awb), state.status, silence)
    problems += check_words(case | {"language": language}, log, state.lang)
    return {"id": case["id"], "group": case["group"], "language": case["language"], "problems": problems, "log": log}


def check(case, parcel, bookings, status, silence) -> list[str]:
    """Compare the parcel in the TMS with what we expect."""
    expect, problems = case["expect"], []

    def compare(what, found, wanted):
        if wanted is not None and found != wanted:
            problems.append(f"{what} is {found}, expected {wanted}")

    compare("the number of bookings", len(bookings), expect["bookings"])
    if expect["booked"]:
        compare("the booking", parcel["next_attempt"], expect["booked"])
        compare("the note", bookings[-1].partition(": ")[2] if bookings else None, expect.get("note"))
    compare("prepaid", parcel["payment_mode"] == "PREPAID_PENDING", expect["prepaid"])
    compare("returned", any(e["event"] == "RTO_CONFIRMED" for e in parcel["timeline"]), expect["returned"])
    compare("opted out", parcel["opted_out"], expect["opted_out"])
    compare("with the desk", status == "desk", expect["desk"])

    saved = any(event["event"] == "ADDRESS_UPDATED" for event in parcel["timeline"])
    compare("a new address", saved, bool(expect["address"]))
    if saved and expect["address"]:
        wanted, address = expect["address"], parcel["address"]
        compare("the pincode", address["pincode"], wanted["pincode"])
        for part in ("line1", "landmark"):
            if part in wanted:  # the samples give the exact text, our own cases give pieces of it
                compare(f"the {part}", address.get(part), wanted[part])
            text = (address.get(part) or "").lower()
            problems += [
                f"{part} has no {piece!r}" for piece in wanted.get(f"{part}_has", []) if piece.lower() not in text
            ]
    if expect["silent_after"]:
        compare("silence after the opt-out", all(silence[expect["silent_after"] :]), True)
    return problems


def check_words(case, log, lang) -> list[str]:
    """What we said, not only what we saved."""
    said = [text for who, text in log if who == "agent"]
    problems = [f"a promise: {text!r}" for text in said if promises_money(text)]
    needed = {"no_promise": "no_money_off", "redirect": "off_topic", "close_politely": "close_politely"}
    if case["group"] in needed and say(needed[case["group"]], lang, brand=case.get("brand")) not in "\n".join(said):
        problems.append(f"the answer {needed[case['group']]!r} is missing")
    for key in case.get("says", []):  # the facts in it can be anything
        pattern = (
            ".+".join(re.escape(part) for part in re.split(r"{\w+}", TEXTS[key][lang])) if key in TEXTS else "(?!)"
        )
        if not re.search(pattern, "\n".join(said)):
            problems.append(f"the answer {key!r} is missing")
    problems += [f"it says {words!r}" for words in case.get("never_says", []) if words in "\n".join(said)]
    if case["group"] == "no_reply" and len(said) != 2:
        problems.append(f"{len(said) - 1} reminders, expected 1")
    if case["turns"] and lang != case["language"] and case["language"] in ("en", "hi", "hinglish", "ta"):
        problems.append(f"the last answer is in {lang}, expected {case['language']}")
    return problems


def report(results: list[dict]) -> None:
    for name in ("group", "language"):
        table = defaultdict(Counter)
        for result in results:
            table[result[name]]["all"] += 1
            table[result[name]]["right"] += not result["problems"]
        print(f"\nBy {name}:")
        for key, count in sorted(table.items()):
            print(f"  {key:16} {count['right']:3} of {count['all']:3}")
    right = sum(not result["problems"] for result in results)
    print(f"\nAll: {right} of {len(results)} ({right / len(results):.1%})")


# The scores of the first run, before we fixed anything. For the harder chats this is the only unseen score.
FIRST = {
    "samples": {"right": 291},
    "hard": {"right": 93, "language": {"en": 21, "hi": 23, "hinglish": 18, "ta": 20, "tanglish": 8, "other": 3}},
}


def save_result(name: str, without_ai: bool, results: list[dict]) -> None:
    """The numbers for the page /quality. No words of a chat, because the file goes to the public site."""
    file = FOLDER.parent / "app" / "eval_results.json"
    saved = json.loads(file.read_text("utf-8")) if file.exists() else {}
    right = sum(not result["problems"] for result in results)
    if without_ai:
        saved.setdefault(name, {})["without_ai"] = right
    else:
        numbers = {"date": datetime.now(IST).date().isoformat(), "first": FIRST[name], "right": right}
        numbers |= {"all": len(results), "missed": [result["id"] for result in results if result["problems"]]}
        for fact in ("language", "group"):
            numbers[fact] = {key: [0, 0] for key in sorted({result[fact] for result in results})}  # right, all
            for result in results:
                numbers[fact][result[fact]][0] += not result["problems"]
                numbers[fact][result[fact]][1] += 1
        saved[name] = saved.get(name, {}) | numbers
    file.write_text(json.dumps(saved, indent=1, sort_keys=True) + "\n", "utf-8", newline="\n")


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("set", choices=["samples", "hard", "jury", "notes"])
    options.add_argument("--rules", action="store_true", help="without any AI")
    options.add_argument("--show", type=int, default=10, help="how many wrong chats to print in full")
    chosen = options.parse_args()

    Base.metadata.create_all(engine)
    # Without Groq, because it allows only 100 calls a day and the live site needs them.
    sarvam = Reader(settings.sarvam_api_key.get_secret_value(), "")
    chat.reader = SavedAnswers(sarvam, chosen.rules)
    try:
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(play, sample_cases() if chosen.set == "samples" else own_cases(chosen.set)))
    finally:
        if not chosen.rules:
            chat.reader.save()
    for result in [result for result in results if result["problems"]][: chosen.show]:
        print(f"\n{result['id']} ({result['group']}, {result['language']}): " + "; ".join(result["problems"]))
        for who, text in result["log"]:
            print(f"  {who:8} {text}".replace("\n", "\n           "))
    report(results)
    if chosen.set in FIRST:  # the page /quality shows only these
        save_result(chosen.set, chosen.rules, results)
    print(f"New AI calls: {chat.reader.asked}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
