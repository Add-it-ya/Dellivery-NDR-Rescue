"""The numbers of the pilot. The formulas are in docs/discovery.md, and the page explains them.

We count failed deliveries that got a message, not chats. Two chats about one failed delivery are one case.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from sqlalchemy import ColumnElement, and_, exists, select

from app.db import Session
from app.models import Conversation, Message, Ndr, SiteChat, TmsWrite

IN_TIME = 30 * 60  # seconds. The client wants the first message within 30 minutes
OUTCOMES = {"reattempt": "rescued", "address": "rescued", "payment-mode": "rescued", "rto": "returned"}


@dataclass
class Case:
    """One failed delivery that got a message."""

    reason: str
    language: str
    brand: str
    failed_at: datetime
    messaged_at: datetime
    replied: bool = False
    outcome: str | None = None  # rescued or returned. If there are more changes, the last one counts
    resolved_at: datetime | None = None  # when the TMS accepted the first of them


def came_from(source: str) -> ColumnElement[bool]:
    """The condition for "tms" (our own list), "test" (the test endpoints) or "site" (visitors of our page)."""
    by_visitor = exists().where(SiteChat.conversation_id == Conversation.id)
    if source == "site":
        return by_visitor
    return Ndr.id.is_(None) if source == "test" else and_(Ndr.id.is_not(None), ~by_visitor)


def cases(source: str = "") -> list[Case]:
    """`source` is one of the words in came_from, or "" for all."""
    chats = select(Conversation, Ndr.id).outerjoin(Ndr, Ndr.conversation_id == Conversation.id)
    if source:
        chats = chats.where(came_from(source))
    accepted = select(TmsWrite).where(TmsWrite.status == "done", TmsWrite.action.in_(OUTCOMES)).order_by(TmsWrite.id)
    with Session() as session:
        rows = session.scalars(chats.order_by(Conversation.created_at)).all()
        wrote = set(session.execute(select(Message.conversation_id, Message.who).distinct()).all())
        writes = session.scalars(accepted).all()

    found: dict[tuple, Case] = {}
    parcels: dict[tuple, list[Case]] = {}
    for chat in rows:
        if (chat.id, "agent") not in wrote:
            continue  # they had said STOP before, so we never wrote to them
        key = chat.account, chat.ndr["ndr_id"]
        if key not in found:
            failed_at = datetime.fromisoformat(chat.ndr["attempted_at"])
            found[key] = Case(chat.ndr["reason_code"], chat.lang, chat.ndr["brand"], failed_at, chat.created_at)
            parcels.setdefault((chat.account, chat.awb), []).append(found[key])
        found[key].replied |= (chat.id, "customer") in wrote
    for write in writes:
        for case in parcels.get((write.account, write.awb), []):
            if write.created_at >= case.messaged_at:
                case.outcome = OUTCOMES[write.action]
                case.resolved_at = case.resolved_at or write.finished_at
    return list(found.values())


def sum_up(some: list[Case]) -> dict:
    """The numbers for a group of cases. A percentage is a share of the contacted ones."""
    resolved = [case for case in some if case.outcome]
    rescued = sum(case.outcome == "rescued" for case in some)
    waits = [(case.messaged_at - case.failed_at).total_seconds() for case in some]
    return {
        "contacted": len(some),
        "replied": sum(case.replied for case in some),
        "resolved": len(resolved),
        "rescued": rescued,
        "returned": len(resolved) - rescued,
        "rescued_share": rescued / len(some) if some else None,
        "in_time_share": sum(wait <= IN_TIME for wait in waits) / len(some) if some else None,
        "from_failure": _median(case.resolved_at - case.failed_at for case in resolved),
        "from_message": _median(case.resolved_at - case.messaged_at for case in resolved),
    }


def _median(times: Iterable[timedelta]) -> float | None:
    """The time in the middle, in seconds. Unlike an average, one very late case does not change it much."""
    seconds = [time.total_seconds() for time in times]
    return median(seconds) if seconds else None


def by(some: list[Case], fact: str) -> list[tuple[str, dict]]:
    """The same numbers for each reason, language or brand. The largest group first."""
    groups: dict[str, list[Case]] = {}
    for case in some:
        groups.setdefault(getattr(case, fact), []).append(case)
    return sorted(((name, sum_up(group)) for name, group in groups.items()), key=lambda row: -row[1]["contacted"])
