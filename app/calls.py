"""Phone calls: who gets one, and how it ended. Bolna carries the sound, and voice.py says the words.

The phone numbers in our data can belong to strangers, so we never call them. Only a visitor of our own page gets a
call, because they ask for it: in their browser, or on a phone that they have confirmed with a code. The number is
stored encrypted and deleted after a day. Without the keys of Bolna there are no calls, and a customer who stays
silent goes to the desk as before.
"""

import hashlib
import hmac
import logging
import re
import secrets
import threading
from datetime import timedelta

import httpx
from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session as DbSession

from app.accounts import cipher
from app.chat import REMIND_AFTER, begin_call, customer_is_silent
from app.config import settings
from app.dates import now_ist
from app.db import Session, utcnow
from app.models import CallNumber, Conversation, Event, Message, Ndr, PhoneCall
from app.texts import CODE_CALL, SPOKEN_DIGITS

log = logging.getLogger("ndr")

DAY = timedelta(days=1)
FOR_ONE, FOR_ALL = 5, 25  # calls a day, with the calls that say a code. 25 calls cost at most 2 dollars
RINGS = timedelta(minutes=2)  # so long can a visitor accept the call in the browser
LONGEST = timedelta(minutes=10)  # after that we do not wait for Bolna's report any more
CODE_TRIES = 5
ENDED = {"completed", "no-answer", "busy", "failed", "canceled", "error", "stopped", "balance-low"}  # Bolna's words

_bolna = httpx.Client(base_url="https://api.bolna.ai", timeout=10)
_one_start = threading.Lock()


def ready() -> bool:
    return bool(settings.voice_key and settings.bolna_api_key and settings.bolna_agent)


def phones_ready() -> bool:
    """Bolna calls the phones of strangers only from a number that we have bought there."""
    return ready() and bool(settings.bolna_code_agent and settings.bolna_number)


# The call to a customer who does not answer


def ring(chat_id: str, visitor: str) -> bool:
    """Call this customer. False: no call is possible, so the desk has to take over."""
    if not ready():
        return False
    with _one_start, Session.begin() as session:
        number = _confirmed(session, chat_id)
        person = number.person if number else None
        if call_of(session, chat_id) or _too_many(session, visitor, person):
            return False
        call = PhoneCall(
            conversation_id=chat_id, visitor=visitor, kind="phone" if number else "browser", person=person
        )
        session.add(call)
    if number:
        opening = _begin(call.id, chat_id)
        if opening:
            _dial(call.id, number, settings.bolna_agent, {"chat": chat_id, "opening": opening})
    return True  # a call in the browser begins when the visitor accepts it


def accept(chat_id: str) -> dict | None:
    """The visitor accepts the call in the browser. Returns what the browser needs to connect with Bolna."""
    with _one_start, Session.begin() as session:
        call = call_of(session, chat_id)
        if not call or call.kind != "browser" or call.status != "ringing":
            return None
        call.status = "talking"
    opening = _begin(call.id, chat_id)
    if not opening:
        return None
    about = {"agent_id": settings.bolna_agent, "user_data": {"chat": chat_id, "opening": opening}}
    session_of_bolna = _ask_bolna("POST", "/web-call/session", about)
    if session_of_bolna is None:
        over(call.id, "failed")
        return None
    _remember_id(call.id, session_of_bolna["run_id"])
    return session_of_bolna


def decline(chat_id: str) -> None:
    with Session() as session:
        call = call_of(session, chat_id)
    if call and call.status == "ringing":
        over(call.id, "declined")


def over(call_id: int, result: str, cents: float | None = None) -> None:
    """The call has ended. If the customer has decided nothing, the desk takes over."""
    with Session.begin() as session:
        call = session.get_one(PhoneCall, call_id)
        if call.status == "over":
            return
        call.status, call.result, call.cents = "over", result, cents
        chat = session.get_one(Conversation, call.conversation_id)
        if call.kind == "code":
            return
        session.add(Event(awb=chat.awb, kind="call_over", detail={"conversation": chat.id, "result": result}))
    if not chat.waiting_for:
        customer_is_silent(chat.id)  # it does nothing if the chat is not open any more


def call_of(session: DbSession, chat_id: str) -> PhoneCall | None:
    """There is one call for each chat. The call that says a code does not count."""
    return session.scalar(select(PhoneCall).where(PhoneCall.conversation_id == chat_id, PhoneCall.kind != "code"))


def _begin(call_id: int, chat_id: str) -> str:
    opening = begin_call(chat_id).replace("\n", " ")
    if not opening:
        over(call_id, "not allowed")
        return ""
    with Session.begin() as session:  # so the page can show where the call begins
        last = select(func.max(Message.id)).where(Message.conversation_id == chat_id)
        session.get_one(PhoneCall, call_id).message_id = session.scalar(last)
    return opening


# What the background worker does


def call_silent_customers() -> None:
    """The reminder got no answer either. Whoever has confirmed a phone now gets the call, but not at night."""
    if not ready() or not 9 <= now_ist().hour < 21:
        return
    silent = select(Conversation, CallNumber.visitor).join(CallNumber, CallNumber.conversation_id == Conversation.id)
    silent = silent.where(
        CallNumber.confirmed,
        Conversation.status == "open",
        Conversation.waiting_for.is_(None),
        Conversation.last_message_at < utcnow() - REMIND_AFTER,
        ~exists().where(PhoneCall.conversation_id == Conversation.id, PhoneCall.kind != "code"),
    )
    with Session() as session:
        found = [(chat.id, visitor) for chat, visitor in session.execute(silent) if chat.state["reminded"]]
    for chat_id, visitor in found:
        ring(chat_id, visitor)


def follow_calls() -> None:
    """Ask Bolna how our calls went. It cannot tell us itself, because its reports are not signed."""
    with Session() as session:
        calls = session.scalars(select(PhoneCall).where(PhoneCall.status != "over")).all()
    for call in calls:
        age = utcnow() - call.at
        if call.bolna_id is None:  # nobody has accepted it in the browser, or we were stopped while it began
            if age > (RINGS if call.status == "ringing" else LONGEST):
                over(call.id, "no answer")
            continue
        report = _ask_bolna("GET", f"/executions/{call.bolna_id}") or {}
        if report.get("status") in ENDED:
            over(call.id, report["status"], report.get("total_cost"))
        elif age > LONGEST:
            over(call.id, "unknown")
        elif report.get("status") == "in-progress" and call.status == "ringing":
            with Session.begin() as session:
                session.get_one(PhoneCall, call.id).status = "talking"


def forget_numbers() -> None:
    with Session.begin() as session:
        session.execute(delete(CallNumber).where(CallNumber.at < utcnow() - DAY))


# The phone of a visitor


def send_code(chat_id: str, visitor: str, typed: str) -> str:
    """Call the phone and say a code. Returns why not, or an empty text."""
    number = re.sub(r"[\s()-]", "", typed)
    number = re.fullmatch(r"(?:\+?91|0)?([6-9][0-9]{9})", number)
    if not number:
        return "bad_number"
    number = number[1]
    person = _scrambled(number)
    code = f"{secrets.randbelow(10_000):04d}"
    with _one_start, Session.begin() as session:
        if _is_in_our_data(session, number) or _said_stop(session, person):
            return "not_this_number"
        if _too_many(session, visitor, person):
            return "too_many_calls"
        session.execute(delete(CallNumber).where(CallNumber.conversation_id == chat_id))
        encrypted = cipher().encrypt(f"+91{number}".encode()).decode()
        row = CallNumber(conversation_id=chat_id, visitor=visitor, encrypted=encrypted, person=person, code=code)
        call = PhoneCall(conversation_id=chat_id, visitor=visitor, kind="code", person=person)
        session.add_all([row, call])
    spoken = ", ".join(SPOKEN_DIGITS[int(digit)] for digit in code)
    dialed = _dial(call.id, row, settings.bolna_code_agent, {"opening": CODE_CALL.format(code=spoken), "chat": "code"})
    return "" if dialed else "no_call"


def confirm(chat_id: str, typed: str) -> bool:
    with Session.begin() as session:
        row = session.scalar(select(CallNumber).where(CallNumber.conversation_id == chat_id))
        if row is None or row.tries >= CODE_TRIES:
            return False
        row.tries += 1
        row.confirmed = row.confirmed or hmac.compare_digest(row.code.encode(), typed.strip().encode())
        return row.confirmed


def _confirmed(session: DbSession, chat_id: str) -> CallNumber | None:
    return session.scalar(select(CallNumber).where(CallNumber.conversation_id == chat_id, CallNumber.confirmed))


def _is_in_our_data(session: DbSession, number: str) -> bool:
    """Is it the number of a customer in the TMS? We never call those."""
    return any(
        session.scalar(select(exists().where(table.ndr["customer"]["phone"].as_string().endswith(number))))
        for table in (Ndr, Conversation)
    )


def _said_stop(session: DbSession, person: str) -> bool:
    """A STOP in one chat counts for the phone, so it covers the next chats too."""
    stopped = select(PhoneCall.id).join(Conversation, Conversation.id == PhoneCall.conversation_id)
    return session.scalar(stopped.where(PhoneCall.person == person, Conversation.status == "stopped")) is not None


def _too_many(session: DbSession, visitor: str, person: str | None) -> bool:
    today = select(func.count(PhoneCall.id)).where(PhoneCall.at > utcnow() - DAY)
    same = PhoneCall.visitor == visitor
    theirs = today.where(or_(same, PhoneCall.person == person) if person else same)
    return session.scalar(theirs) >= FOR_ONE or session.scalar(today) >= FOR_ALL


def _scrambled(number: str) -> str:
    """So we can count the calls to a phone, also after we have forgotten its number."""
    return hmac.new(settings.secret_key.get_secret_value().encode(), number.encode(), hashlib.sha256).hexdigest()


# Talking to Bolna


def _dial(call_id: int, number: CallNumber, agent: str, words: dict) -> bool:
    phone = cipher().decrypt(number.encrypted).decode()
    about = {"agent_id": agent, "recipient_phone_number": phone, "user_data": words}
    about["from_phone_number"] = settings.bolna_number
    answer = _ask_bolna("POST", "/call", about)
    if answer is None:
        over(call_id, "failed")
        return False
    _remember_id(call_id, answer["execution_id"])
    return True


def _remember_id(call_id: int, bolna_id: str) -> None:
    with Session.begin() as session:
        session.get_one(PhoneCall, call_id).bolna_id = bolna_id


def _ask_bolna(method: str, path: str, body: dict | None = None) -> dict | None:
    """None: Bolna did not do it. We log only the number of the error, because its text can hold the phone number."""
    key = {"Authorization": f"Bearer {settings.bolna_api_key.get_secret_value()}"}
    try:
        answer = _bolna.request(method, path, json=body, headers=key)
        if answer.is_success:
            return answer.json()
        log.warning("Bolna refused %s with %s", path.split("/")[1], answer.status_code)
    except (httpx.HTTPError, ValueError) as problem:
        log.warning("Bolna did not answer: %s", type(problem).__name__)
    return None
