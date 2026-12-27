"""The write queue. Every change we make in the TMS goes through here.

queue_write  saves what we want to do, together with its key, BEFORE the first try.
send_parcel  sends it, with the same key each time, until the TMS gives a clear answer.
send_due     is what the background worker calls, to finish what a crash or an outage left behind.

Sending a write twice is harmless, because the TMS ignores a key it has already seen. So nothing
here needs a lock. What matters is the order: the writes of one parcel go out oldest first.

A write without a clear answer stays in the queue with its key, however long the TMS is down. It may
have worked, so a new write with a new key could book the parcel twice. Only a booking ends without
an answer, when its delivery time is over.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from app.dates import now_ist, open_slots
from app.db import Session, utcnow
from app.models import Event, TmsWrite
from app.tms import PATIENCE, TmsClient, TmsRejected, TmsUnavailable

log = logging.getLogger("ndr")

FIRST_MINUTE = timedelta(seconds=60)  # the request that made a write gets this long to send it itself
LATE_AFTER = timedelta(minutes=30)  # then the desk hears about it, see chat.py. We go on, but with fewer calls
SHORT_TRY = 5  # seconds for a late write. Nobody should wait long for a TMS that has been silent for so long
ACCOUNT_RESTS = timedelta(seconds=60)  # when the TMS is silent, one parcel a minute is enough to see if it is back


def queue_write(
    session: DbSession, awb: str, action: str, payload: dict, decision: str, account: str = "own"
) -> TmsWrite:
    """Save a write. The caller commits it together with the decision that caused it.

    `decision` names one decision, for example a conversation and the number of the message where
    the customer said yes. Friday, then Saturday, then Friday again is three decisions, so it gets
    three keys. Handling the same "yes" twice gives the same key, so it stays one write.
    """
    key = f"{awb}:{action}:{decision}"
    write = session.scalar(select(TmsWrite).where(TmsWrite.key == key))
    if write is None:
        write = _same_as_the_last(session, awb, action, payload, account)
    if write is None:
        write = TmsWrite(
            account=account, awb=awb, action=action, payload=payload, key=key, next_try_at=utcnow() + FIRST_MINUTE
        )
        session.add(write)
        session.flush()  # gives the write its id
    return write


def _same_as_the_last(session: DbSession, awb: str, action: str, payload: dict, account: str) -> TmsWrite | None:
    """The last write of this kind, if it did exactly the same. Then there is nothing left to do.

    It happens when two chats, or a chat and the desk, agree on the same day for one parcel. A
    booking and a return replace each other, so they are one kind.
    """
    kind = ("reattempt", "rto") if action in ("reattempt", "rto") else (action,)
    same_kind = select(TmsWrite).where(
        TmsWrite.account == account,
        TmsWrite.awb == awb,
        TmsWrite.action.in_(kind),
        TmsWrite.status.in_(("pending", "done")),
    )
    last = session.scalar(same_kind.order_by(TmsWrite.id.desc()).limit(1))
    return last if last and (last.action, _without_note(last.payload)) == (action, _without_note(payload)) else None


def _without_note(payload: dict) -> dict:
    """The same day and time with another note is the same delivery. A second booking would send the courier twice."""
    return {name: value for name, value in payload.items() if name != "note"}


def is_late(write: TmsWrite) -> bool:
    return utcnow() - write.created_at >= LATE_AFTER


def send_parcel(client: TmsClient, awb: str, give_up_after: float = PATIENCE) -> bool:
    """Send the unfinished writes of one parcel, oldest first. Returns True if none is left.

    We stop at the first one without a clear answer. If Friday is still unclear, sending Saturday
    now would let the late Friday booking win.
    """
    with Session() as session:
        unfinished = select(TmsWrite).where(
            TmsWrite.awb == awb, TmsWrite.account == client.account, TmsWrite.status == "pending"
        )
        writes = session.scalars(unfinished.order_by(TmsWrite.id)).all()
    for write in writes:
        if not _send(client, write, min(give_up_after, SHORT_TRY) if is_late(write) else give_up_after):
            return False
    return True


def send_due(client_for) -> None:
    """Send every write whose time has come. `client_for` gives the TMS client of an account.

    If the TMS does not answer, the other parcels of this account wait too. So a long outage costs only a
    few calls a minute, however many changes are waiting, and customers still find a free call.
    """
    with Session() as session:
        due = select(TmsWrite.account, TmsWrite.awb).where(
            TmsWrite.status == "pending", TmsWrite.next_try_at <= utcnow()
        )
        # The parcel with the fewest failures first, so one that always fails cannot hold up the others.
        due = due.group_by(TmsWrite.account, TmsWrite.awb).order_by(func.max(TmsWrite.rounds))
        parcels = session.execute(due).all()
    silent = set()
    for account, awb in parcels:
        if account in silent:
            continue
        try:
            # Nobody is waiting for the worker, so it can wait a full minute for a free call.
            if not send_parcel(client_for(account), awb, give_up_after=90):
                silent.add(account)
                _let_rest(account)
        except Exception:
            log.exception("Could not send the writes of %s. The other parcels go on.", awb)


def _let_rest(account: str) -> None:
    rested = utcnow() + ACCOUNT_RESTS
    waiting = (TmsWrite.account == account, TmsWrite.status == "pending", TmsWrite.next_try_at < rested)
    with Session.begin() as session:
        session.execute(update(TmsWrite).where(*waiting).values(next_try_at=rested))


def _send(client: TmsClient, write: TmsWrite, give_up_after: float) -> bool:
    """Try one write. Returns True when it is finished, whatever the result."""
    if _time_is_over(write):
        _finish(write, "gave_up", 0, "TIME_IS_OVER")
        return True
    try:
        answer, tries = client.write(write.awb, write.action, write.payload, write.key, give_up_after)
    except TmsRejected as no:
        _finish(write, "rejected", no.tries, no.code)
    except TmsUnavailable as silence:
        _postpone(write, silence)
        return False
    else:
        if _did_what_we_asked(write, answer):
            _finish(write, "done", tries)
        else:
            _finish(write, "rejected", tries, "ANSWER_DOES_NOT_MATCH")
    return True


def _time_is_over(write: TmsWrite) -> bool:
    """The TMS would still book this morning in the afternoon, so we have to look ourselves."""
    if write.action != "reattempt":
        return False
    return write.payload["slot"] not in open_slots(date.fromisoformat(write.payload["date"]), now_ist())


def _did_what_we_asked(write: TmsWrite, answer: dict) -> bool:
    """The TMS also says OK when it ignores a repeated key, so OK alone proves nothing."""
    if answer.get("awb") != write.awb:
        return False
    match write.action:
        case "reattempt":
            booked = answer.get("next_attempt") or {}  # the TMS writes the note only into the timeline of the parcel
            return all(booked.get(field) == write.payload[field] for field in ("date", "slot"))
        case "address":
            address = answer.get("address") or {}
            return all(address.get(field) == value for field, value in write.payload.items())
        case "payment-mode":
            return answer.get("payment_mode") == "PREPAID_PENDING"
        case "rto":
            return answer.get("status") == "RTO_CONFIRMED"
        case "opt-out":
            return answer.get("opted_out") is True
    return False


def _finish(write: TmsWrite, status: str, tries: int, error: str | None = None) -> None:
    with Session.begin() as session:
        changed = session.execute(
            update(TmsWrite)
            .where(TmsWrite.id == write.id, TmsWrite.status == "pending")
            .values(status=status, tries=TmsWrite.tries + tries, error=error, finished_at=utcnow())
        )
        # The worker and a web request may finish the same write. Only the first one adds a line.
        if changed.rowcount:
            _add_event(session, write, status, tries, error)


def _postpone(write: TmsWrite, silence: TmsUnavailable) -> None:
    """No clear answer. Try again later, with the same key."""
    # With 0 tries we never got a free call. That is our own limit, so it does not count as a round.
    rounds = write.rounds + (1 if silence.tries else 0)
    wait = timedelta(seconds=min(300, 10 * 2**rounds))  # 20, 40, 80, 160, then 300 seconds
    with Session.begin() as session:
        session.execute(
            update(TmsWrite)
            .where(TmsWrite.id == write.id, TmsWrite.status == "pending")
            .values(
                rounds=rounds,
                tries=TmsWrite.tries + silence.tries,
                error=silence.reason,
                next_try_at=utcnow() + wait,
            )
        )
        if not is_late(write):  # later the timeline would fill up with this line
            _add_event(session, write, "waiting", silence.tries, silence.reason)


def _add_event(session: DbSession, write: TmsWrite, result: str, tries: int, error: str | None) -> None:
    detail = {"action": write.action, "key": write.key, "tries": tries, "error": error}
    session.add(Event(awb=write.awb, kind=f"tms_{result}", detail=detail))
