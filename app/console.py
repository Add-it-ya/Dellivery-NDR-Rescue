"""The console of the desk: the list, one page for each parcel, the numbers, the AI log and the TMS health.

It only shows and passes on. What the desk may do is decided in chat.py, together with the rules of the agent.
"""

import math
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from app import cost, metrics
from app.accounts import call_counts, client_for
from app.brands import SANDBOX_BRAND, known_brands, settings_of
from app.chat import delivery_times, desk_books, desk_says, hand_back, now_ist, person_of, take_over
from app.db import Session
from app.intake import contact
from app.login import from_our_site, logged_in
from app.models import AiRequest, Brand, Conversation, Message, Ndr, OptOut, SiteChat, TmsWrite
from app.pages import page
from app.reader import INSTRUCTIONS, NOTE_INSTRUCTIONS
from app.replies import say
from app.state import BrandSettings, State
from app.texts import TONES
from app.timeline import timeline_of
from app.tms import TmsUnavailable

router = APIRouter(
    prefix="/console", dependencies=[Depends(from_our_site), Depends(logged_in)], include_in_schema=False
)

ROWS = 25  # on one page


# The list


def _fact(name: str):
    """One fact of the failed delivery. Chats of testers are not in our list, so there it comes from the chat."""
    return func.coalesce(Conversation.ndr[name].as_string(), Ndr.ndr[name].as_string())


def _conditions(brand: str, reason: str, lang: str, source: str, q: str) -> list:
    """The filters that are in use, except the status."""
    found = []
    if brand:
        found.append(_fact("brand") == brand)
    if reason:
        found.append(_fact("reason_code") == reason)
    if lang:
        found.append(Conversation.lang == lang)
    if source:
        found.append(metrics.came_from(source))
    if q:  # a parcel number, the id of a chat, or a word that somebody wrote
        said = select(Message.conversation_id).where(Message.text.icontains(q, autoescape=True))
        found.append(or_(_fact("awb").icontains(q, autoescape=True), Conversation.id == q, Conversation.id.in_(said)))
    return found


@router.get("")
def chats(
    request: Request,
    status: str = "", brand: str = "", reason: str = "", lang: str = "", source: str = "", q: str = "", p: int = 1,
) -> Response:  # fmt: skip
    q, p = q.strip(), max(p, 1)
    where = _conditions(brand, reason, lang, source, q)
    # A full join: every failed delivery with its chat, those without a chat, and chats that are not in our list.
    link = {"onclause": Ndr.conversation_id == Conversation.id, "full": True}
    count = select(Conversation.status, func.count()).select_from(Ndr).join(Conversation, **link).where(*where)
    rows = select(Conversation, Ndr).select_from(Ndr).join(Conversation, **link).where(*where)
    if status:
        rows = rows.where(Conversation.status == (None if status == "none" else status))
    newest = Conversation.last_message_at.desc().nulls_last(), _fact("attempted_at").desc(), _fact("ndr_id")
    with Session() as session:
        counts = {name or "none": number for name, number in session.execute(count.group_by(Conversation.status))}
        found = session.execute(rows.order_by(*newest).limit(ROWS).offset((p - 1) * ROWS)).all()
        ids = [chat.id for chat, _ in found if chat]
        last = select(func.max(Message.id)).where(Message.conversation_id.in_(ids)).group_by(Message.conversation_id)
        last = {line.conversation_id: line for line in session.scalars(select(Message).where(Message.id.in_(last)))}
        by_visitor = set(session.scalars(select(SiteChat.conversation_id).where(SiteChat.conversation_id.in_(ids))))
        brands = known_brands(session)

    filters = {"status": status, "brand": brand, "reason": reason, "lang": lang, "source": source, "q": q}

    def link_to(**changes) -> str:
        """The address of this list with some filters changed."""
        return "/console?" + urlencode({name: value for name, value in (filters | changes).items() if value})

    total = counts.get(status, 0) if status else sum(counts.values())
    facts = {"counts": counts, "rows": found, "last": last, "brands": [(name, name) for name in brands]}
    facts |= {"by_visitor": by_visitor, "link_to": link_to, "p": p, "pages": _pages(total)}
    return page(request, "chats.html", **facts, **filters)


def _pages(total: int) -> int:
    return max(1, math.ceil(total / ROWS))


# One parcel


@router.get("/parcels/{account}/{awb}")
def parcel(request: Request, account: str, awb: str, chat: str = "", note: str = "") -> Response:
    its_chats = select(Conversation).where(Conversation.account == account, Conversation.awb == awb)
    writes = select(TmsWrite).where(TmsWrite.account == account, TmsWrite.awb == awb)
    with Session() as session:
        its_chats = session.scalars(its_chats.order_by(Conversation.created_at.desc())).all()
        shown = next((one for one in its_chats if one.id == chat), its_chats[0] if its_chats else None)
        row = session.scalar(select(Ndr).where(Ndr.awb == awb)) if account == "own" and not shown else None
        if not shown and not row:
            raise HTTPException(404, "We do not know this parcel.")
        ndr, chat_id = (shown or row).ndr, shown.id if shown else ""
        messages = select(Message).where(Message.conversation_id == chat_id).order_by(Message.id)
        messages = session.scalars(messages).all()
        writes = session.scalars(writes.order_by(TmsWrite.id.desc())).all()
        stopped = session.get(OptOut, (account, person_of(ndr))) is not None
        in_our_list = session.scalar(select(Ndr.id).where(Ndr.conversation_id == chat_id)) is not None
        by_visitor = session.scalar(select(SiteChat.id).where(SiteChat.conversation_id == chat_id)) is not None
    facts = {"account": account, "ndr": ndr, "row": row, "chat": shown, "chats": its_chats, "messages": messages}
    facts |= {"writes": writes, "lines": timeline_of(account, awb), "times": delivery_times(now_ist()), "note": note}
    facts |= {
        "tag": "Site visitor" if by_visitor else "Test chat" if shown and not in_our_list else "",
        "state": State.model_validate(shown.state if shown else {}),
    }
    return page(request, "parcel.html", **facts, status="stopped" if stopped else shown.status if shown else "none")


def _back_to(account: str, awb: str, chat_id: str, note: str) -> Response:
    """Send the browser to the page of the parcel. So a reload of the page does not repeat the click."""
    return RedirectResponse(f"/console/parcels/{quote(account)}/{quote(awb)}?chat={chat_id}&note={note}", 303)


@router.post("/chats/{chat_id}/{action}")
def act(chat_id: str, action: str, text: str = Form(""), when: str = Form("")) -> Response:
    """The buttons on the page of a parcel."""
    with Session() as session:
        chat = session.get(Conversation, chat_id)
    if chat is None:
        raise HTTPException(404, "There is no such chat.")
    match action:
        case "take-over":
            take_over(chat_id)
            note = "taken"
        case "hand-back":
            hand_back(chat_id)
            note = "given"
        case "message":
            note = desk_says(chat_id, text)
        case "booking":  # for example "2026-12-26 evening"
            times = {f"{day} {slot}": (day, slot) for day, slot in delivery_times(now_ist())}
            note = desk_books(chat_id, *times[when]) if when in times else "passed"
        case _:
            raise HTTPException(404, "There is no such button.")
    return _back_to(chat.account, chat.awb, chat_id, note)


@router.post("/deliveries/{ndr_id}/start")
def start(ndr_id: str) -> Response:
    """Open a chat about a failed delivery that was too old when we found it."""
    with Session() as session:
        row = session.get(Ndr, ndr_id)
    if row is None:
        raise HTTPException(404, "We do not know this failed delivery.")
    try:
        row, note = contact(client_for("own"), ndr_id), "started"
    except TmsUnavailable:
        note = "no_tms"
    return _back_to("own", row.awb, row.conversation_id or "", note)


# The settings of the brands


@router.get("/brands")
def brands(request: Request, brand: str = "", note: str = "") -> Response:
    with Session() as session:
        saved = {name: settings_of(session, name) for name in known_brands(session)}
    others = [name for name in saved if name != SANDBOX_BRAND]
    shown = brand if brand in saved else (others or [SANDBOX_BRAND])[0]
    first = {tone: say("open_day_missed", "en", tone, brand=shown) for tone in TONES}
    facts = {"saved": saved, "brand": shown, "chosen": saved[shown], "standard": BrandSettings(), "first": first}
    return page(request, "brands.html", **facts, fixed=SANDBOX_BRAND, note=note)


@router.post("/brands")
def save_brand(
    brand: str = Form(), tone: str = Form("neutral"), actions: list[str] = Form([]), languages: list[str] = Form([])
) -> Response:
    with Session.begin() as session:
        if brand == SANDBOX_BRAND or brand not in known_brands(session):
            raise HTTPException(400, "This brand has no settings.")
        note = "saved" if languages else "no_language"
        if languages:
            try:
                new = BrandSettings(tone=tone, actions=actions, languages=languages)
            except ValidationError:
                raise HTTPException(400, "We do not know this setting.") from None
            session.merge(Brand(name=brand, settings=new.model_dump()))
    return RedirectResponse(f"/console/brands?{urlencode({'brand': brand, 'note': note})}", 303)


# The numbers, the AI log and the TMS


@router.get("/metrics")
def numbers(request: Request, source: str = "") -> Response:
    cases = metrics.cases(source)
    tables = {name: metrics.by(cases, name) for name in ("reason", "language", "brand")}
    total = metrics.sum_up(cases)
    bill = cost.cost(source, total["contacted"], total["rescued"])
    return page(request, "metrics.html", total=total, tables=tables, source=source, bill=bill, prices=cost)


@router.get("/ai-log")
def ai_log(request: Request, chat: str = "", p: int = 1) -> Response:
    """Every question to an AI, beside the message as the customer wrote it. So anyone can check the masking."""
    wrote = (  # an AI is asked right after a message is saved, so it is the last one before the question
        select(Message.text)
        .where(
            Message.conversation_id == AiRequest.conversation_id, Message.who == "customer", Message.at <= AiRequest.at
        )
        .order_by(Message.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    p, where = max(p, 1), [AiRequest.conversation_id == chat] if chat else []
    calls = select(AiRequest, wrote, Conversation).join(Conversation, Conversation.id == AiRequest.conversation_id)
    calls = calls.where(*where).order_by(AiRequest.id.desc()).limit(ROWS).offset((p - 1) * ROWS)
    with Session() as session:
        rows = session.execute(calls).all()
        total, failed = session.execute(
            select(func.count(), func.count(AiRequest.error)).select_from(AiRequest).where(*where)
        ).one()
    facts = {"rows": rows, "total": total, "failed": failed, "instructions": INSTRUCTIONS, "about_note": NOTE_INSTRUCTIONS}
    return page(request, "ai_log.html", **facts, chat=chat, p=p, pages=_pages(total))


@router.get("/tms")
def tms_health(request: Request) -> Response:
    not_done = select(TmsWrite).where(TmsWrite.status != "done").order_by(TmsWrite.id.desc()).limit(ROWS)
    with Session() as session:
        by_status = dict(session.execute(select(TmsWrite.status, func.count()).group_by(TmsWrite.status)).all())
        repeated = session.scalar(select(func.count()).where(TmsWrite.tries > 1, TmsWrite.status == "done"))
        known = session.scalar(select(func.count(Ndr.id)))
        problems = session.scalars(not_done).all()
    facts = {"by_status": by_status, "repeated": repeated, "known": known, "problems": problems}
    return page(request, "tms.html", **facts, calls=call_counts(), intake=request.app.state.intake)
