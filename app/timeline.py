"""Everything that happened to one parcel, as one list. It only reads, the console shows it."""

from datetime import datetime, timedelta

from sqlalchemy import select

from app.db import Session
from app.models import Conversation, Event, Message, Ndr, TmsWrite


def timeline_of(account: str, awb: str) -> list[dict]:
    """Oldest first. Each line has a time, a kind, and the facts of that kind.

    failed    the failed delivery, as the TMS sent it
    message   who said what in which chat, and what we understood
    write     a change we want in the TMS, with its key. Saved before the first try
    tms_...   what the TMS answered: done, rejected, waiting (no answer yet) or gave_up (too late)
    chat_...  the chat got a new status, for example chat_desk
    """
    with Session() as session:
        chats = session.scalars(select(Conversation).where(Conversation.account == account, Conversation.awb == awb))
        chats = {chat.id: chat for chat in chats}
        ndrs = {chat.ndr["ndr_id"]: chat.ndr for chat in chats.values()}
        if account == "own":
            ndrs |= {row.id: row.ndr for row in session.scalars(select(Ndr).where(Ndr.awb == awb))}
        messages = session.scalars(select(Message).where(Message.conversation_id.in_(chats)).order_by(Message.id)).all()
        writes = session.scalars(select(TmsWrite).where(TmsWrite.account == account, TmsWrite.awb == awb)).all()
        events = session.scalars(select(Event).where(Event.awb == awb).order_by(Event.id)).all()

    lines = [_failed(ndr) for ndr in ndrs.values()]
    for message in messages:
        facts = {"chat": message.conversation_id, "who": message.who, "text": message.text}
        lines.append({"at": message.at, "kind": "message", **facts, "understood": message.form})
    for write in writes:
        facts = {"action": write.action, "payload": write.payload, "key": write.key}
        lines.append({"at": write.created_at, "kind": "write", **facts})
    # Two TMS accounts can have a parcel with the same number, so each event must belong to this account.
    keys = {write.key for write in writes}
    for event in events:
        if event.detail.get("conversation") in chats or event.detail.get("key") in keys:
            lines.append({"at": event.at, "kind": event.kind, **event.detail})
    return sorted(lines, key=_place)


def _place(line: dict) -> datetime:
    """The time, but the clock of the TMS can be a little ahead of ours, and the failure always comes before our chat."""
    return line["at"] - timedelta(seconds=5) if line["kind"] == "failed" else line["at"]


def _failed(ndr: dict) -> dict:
    facts = {name: ndr.get(name) for name in ("ndr_id", "reason_code", "courier_remark", "attempt_no")}
    return {"at": datetime.fromisoformat(ndr["attempted_at"]), "kind": "failed", **facts}
