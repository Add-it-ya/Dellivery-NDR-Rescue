"""The pages for customers: the start page, and a chat that looks like a messenger. No login.

A visitor plays a customer of our own TMS sandbox. What a message means and what we answer is decided in
chat.py, exactly as for the test endpoints. Anyone can open these pages, so here are also the limits that
protect our TMS calls and our AI money. They count what is in the database, so a restart does not reset them.
"""

import hashlib
import hmac
import json
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app import calls
from app.accounts import client_for
from app.brands import PLAYED, SANDBOX_BRAND, known_brands
from app.cards import CARDS
from app.chat import customer_is_silent, customer_says
from app.config import settings
from app.dates import now_ist
from app.db import Session, utcnow
from app.decide import OPENINGS
from app.form import Language
from app.intake import take_in
from app.login import from_our_site
from app.models import AiRequest, CallNumber, Conversation, Message, Ndr, SiteChat
from app.pages import page
from app.rules import says_stop
from app.spare import open_spare_chat
from app.state import BrandSettings, State
from app.tms import TmsRejected, TmsUnavailable

log = logging.getLogger("ndr")
router = APIRouter(dependencies=[Depends(from_our_site)], include_in_schema=False)

# How long we look back, how much one visitor may do in that time, and how much all visitors together.
# A new chat normally costs 2 TMS calls. So all new chats together use at most 12 of our 28 calls a minute.
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
NEW_CHATS = [(MINUTE, 4, 6), (HOUR, 20, 60)]
MESSAGES = [(MINUTE, 15, 40), (HOUR, 200, 600)]
AI_QUESTIONS = [(DAY, 100, 300)]  # 300 cost about 11 rupees. After that only our word lists read

# What the page of a chat can tell about a click that did not work. The words are in chat.html
PROBLEMS = {"busy": 429, "too_many_calls": 429, "not_agreed": 400, "bad_number": 400, "not_this_number": 400,
            "wrong_code": 400, "no_call": 503}  # fmt: skip

# One request can wait more than a minute for a slow TMS. The server works on 40 requests at once, and
# customers here may use only 10 of them. So the test endpoints and the console always find a free one.
_places = threading.BoundedSemaphore(10)
_one_start = threading.Lock()

EVAL_RESULTS = json.loads(Path(__file__).with_name("eval_results.json").read_text("utf-8"))


@router.get("/")
def home(request: Request, problem: str = "") -> Response:
    """`problem` says why no chat was opened: too_many, no_answer or none_left. The words are in home.html."""
    status = {"": 200, "too_many": 429}.get(problem, 503)
    return page(request, "home.html", status_code=status, problem=problem, cards=CARDS)


@router.post("/")
def start(
    request: Request, card: str = Form(""),
    reason: str = Form(""), lang: Language = Form("en"), brand: str = Form(SANDBOX_BRAND),
) -> Response:  # fmt: skip
    """Make a test parcel whose delivery failed, and open the chat about it.

    The first page sends a card. The page of the brands in the console sends a reason, a language and a brand.
    """
    if card in CARDS:
        reason, lang = CARDS[card].reason, CARDS[card].lang
    with Session() as session:
        if reason not in OPENINGS or brand not in known_brands(session):
            raise HTTPException(400, "We do not know this card, reason or brand.")
    with _place() as free:
        opened, problem = _open_chat(_visitor(request), reason, lang, brand) if free else (None, "too_many")
    if not opened:
        return home(request, problem)
    if card in CARDS:
        with Session.begin() as session:
            chat = session.get_one(Conversation, opened)
            chat.ndr = chat.ndr | {"card": card}
    return RedirectResponse(f"/chat/{opened}", 303)


@router.get("/quality")
def quality(request: Request) -> Response:
    """How many test chats go right. evals/run.py writes the file, and it holds only numbers."""
    return page(request, "quality.html", results=EVAL_RESULTS)


@router.get("/chat/{chat_id}")
def chat_page(request: Request, chat_id: str, problem: str = "") -> Response:
    with Session() as session:
        _owner(session, chat_id)
        chat = session.get_one(Conversation, chat_id)
        messages = select(Message).where(Message.conversation_id == chat_id).order_by(Message.id)
        messages = session.scalars(messages).all()
        call = calls.call_of(session, chat_id)
        number = session.scalar(select(CallNumber).where(CallNumber.conversation_id == chat_id))
    state, card = State.model_validate(chat.state), CARDS.get(chat.ndr.get("card"))
    facts = {"chat": chat, "messages": messages, "state": state, "problem": problem, "standard": BrandSettings()}
    facts |= {"call": call, "number": number, "calls": calls.ready(), "phones": calls.phones_ready()}
    if card:
        facts["next_message"] = card.next_message(state.asked, [message.text for message in messages], now_ist())
    return page(request, "chat.html", status_code=PROBLEMS.get(problem, 200), card=card, **facts)


@router.post("/chat/{chat_id}")
def write(request: Request, chat_id: str, text: str = Form(""), hours: int = Form(1)) -> Response:
    """An empty message means that the customer did not answer for an hour, as in the test endpoints.

    After more `hours` the reminder is over too, and we call.
    """
    with _place() as free:
        with Session() as session:
            visitor = _owner(session, chat_id)
            new_stop = says_stop(text) and session.get_one(Conversation, chat_id).status != "stopped"
            allowed = new_stop or not _too_many(session, visitor, MESSAGES, Message)  # a STOP always works
            use_ai = not _too_many(session, visitor, AI_QUESTIONS, AiRequest)
        if not free or not allowed:
            return chat_page(request, chat_id, "busy")
        if text.strip():
            customer_says(chat_id, text, use_ai, patience=10)  # the page shows a later answer by itself
        else:
            _stay_silent(chat_id, visitor, hours)
    return RedirectResponse(f"/chat/{chat_id}", 303)


@router.post("/chat/{chat_id}/accept")
def accept(chat_id: str) -> dict:
    """The page rings, and the visitor accepts the call. Bolna's script in the browser asks for this."""
    with _place() as free:
        with Session() as session:
            _owner(session, chat_id)
        session_of_bolna = calls.accept(chat_id) if free else None
    if session_of_bolna is None:
        raise HTTPException(409, "There is no call to accept.")
    return session_of_bolna


@router.post("/chat/{chat_id}/decline")
def decline(chat_id: str) -> Response:
    with Session() as session:
        _owner(session, chat_id)
    calls.decline(chat_id)
    return RedirectResponse(f"/chat/{chat_id}", 303)


@router.post("/chat/{chat_id}/phone")
def phone(request: Request, chat_id: str, number: str = Form(""), agreed: bool = Form(False)) -> Response:
    """The visitor wants the call on their phone. First we call it once and say a code."""
    with _place() as free:
        with Session() as session:
            visitor = _owner(session, chat_id)
        if not calls.phones_ready():
            raise HTTPException(404)
        problem = "busy" if not free else "not_agreed" if not agreed else calls.send_code(chat_id, visitor, number)
    if problem:
        return chat_page(request, chat_id, problem)
    return RedirectResponse(f"/chat/{chat_id}", 303)


@router.post("/chat/{chat_id}/code")
def code(request: Request, chat_id: str, code: str = Form("")) -> Response:
    with Session() as session:
        _owner(session, chat_id)
    if not calls.confirm(chat_id, code):
        return chat_page(request, chat_id, "wrong_code")
    return RedirectResponse(f"/chat/{chat_id}", 303)


def _stay_silent(chat_id: str, visitor: str, hours: int) -> None:
    """The first hour of silence brings the reminder, the second one the call. Without a call the desk takes over."""
    with Session() as session:
        reminded = session.get_one(Conversation, chat_id).state["reminded"]
    if not reminded:
        customer_is_silent(chat_id)
    if (reminded or hours > 1) and not calls.ring(chat_id, visitor):
        customer_is_silent(chat_id)


def _open_chat(visitor: str, reason: str, lang: str, brand: str) -> tuple[str | None, str]:
    """Returns the id of the chat, or None and the reason why there is none."""
    with _one_start, Session.begin() as session:  # one at a time, so ten clicks at once are counted as ten
        if _too_many(session, visitor, NEW_CHATS, SiteChat):
            return None, "too_many"
        site_chat = SiteChat(visitor=visitor)  # saved before we call the TMS, so a failed try counts too
        session.add(site_chat)
    client = client_for("own")
    try:
        try:
            awb = client.make_test_parcel(reason, lang, PLAYED + brand, give_up_after=2)
        except (TmsUnavailable, TmsRejected) as problem:
            log.warning("The sandbox makes no test parcel (%s), so we look for an older one.", problem)
            opened = open_spare_chat(client, site_chat.id, reason, lang, brand)
            return opened, "" if opened else "none_left"
        ndr = client.get_ndr(awb, give_up_after=15)
    except (TmsUnavailable, TmsRejected) as problem:
        log.warning("The TMS does not answer: %s", problem)
        return None, "no_answer"
    if ndr is None:
        return None, "no_answer"
    # The polling may find the new parcel before us, after us or at the same moment. take_in saves it only
    # once, together with its chat. So we take in the parcel too, and then use the chat that is there.
    take_in(client, ndr)
    with Session.begin() as session:
        opened = session.get_one(Ndr, ndr["ndr_id"]).conversation_id
        session.get_one(SiteChat, site_chat.id).conversation_id = opened
    return opened, ""


def _owner(session: DbSession, chat_id: str) -> str:
    """The visitor who opened this chat. Chats that did not start on our page cannot be read here."""
    visitor = session.scalar(select(SiteChat.visitor).where(SiteChat.conversation_id == chat_id))
    if visitor is None:
        raise HTTPException(404, "There is no such chat.")
    return visitor


def _too_many(session: DbSession, visitor: str, limits: list, table: type) -> bool:
    """Has this visitor, or have all together, used up one of the limits? We count rows of `table`."""
    for time, for_one, for_all in limits:
        rows = select(SiteChat.visitor, func.count()).where(table.at > utcnow() - time).group_by(SiteChat.visitor)
        if table is not SiteChat:
            rows = rows.join(table, table.conversation_id == SiteChat.conversation_id)
        if table is Message:
            rows = rows.where(Message.who == "customer")
        used = dict(session.execute(rows).all())
        if used.get(visitor, 0) >= for_one or sum(used.values()) >= for_all:
            return True
    return False


@contextmanager
def _place() -> Iterator[bool]:
    free = _places.acquire(blocking=False)
    try:
        yield free
    finally:
        if free:
            _places.release()


def _visitor(request: Request) -> str:
    """The visitor's internet address, scrambled with our secret. So we can count visitors without knowing them."""
    address = request.headers.get("x-real-ip") or request.client.host  # Railway writes the real one into x-real-ip
    return hmac.new(settings.secret_key.get_secret_value().encode(), address.encode(), hashlib.sha256).hexdigest()
