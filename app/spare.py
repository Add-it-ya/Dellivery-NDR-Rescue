"""An older test parcel for a visitor, when the sandbox makes no new ones.

Every test parcel in the sandbox is the same copy. Only the reason, the language and the customer's name differ.
So a visitor can play any reason with any of them: our chat remembers what is played, the TMS keeps what it has.
"""

import logging
import threading
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from app.chat import TEST_PARCEL, start_chat
from app.db import Session, utcnow
from app.models import Conversation, Event, Message, Ndr, SiteChat
from app.tms import TmsClient

log = logging.getLogger("ndr")
_one_visitor = threading.Lock()  # from looking for a parcel until it is taken, so two visitors never get the same one

OLD_ENOUGH = timedelta(hours=1)  # a younger one may belong to a visitor or a test that is just starting
MOST_CHECKS = 8  # TMS calls for one visitor. Of our own test parcels about half were used by other programs


def open_spare_chat(client: TmsClient, site_chat_id: int, reason: str, lang: str, brand: str) -> str | None:
    """Open a chat about an older parcel that nobody has used. Returns its id, or None if there is none left."""
    with _one_visitor:
        for _ in range(MOST_CHECKS):
            with Session() as session:
                unused = _unused(session)
            if not unused:
                return None
            played = {"reason_code": reason, "brand": brand, "customer": {"preferred_language": lang}}
            row = min(unused, key=lambda row: _differences(row.ndr, played))
            if not _is_fresh(client.get_shipment(row.awb, give_up_after=10)):
                with Session.begin() as session:  # used by a program that is not this site. We never ask again
                    session.add(Event(awb=row.awb, kind="used_elsewhere"))
                continue
            played["customer"] = row.ndr["customer"] | played["customer"]
            ndr = row.ndr | played | {"reason_in_tms": row.ndr["reason_code"]}
            chat_id, _ = start_chat(client, ndr, of_visitor=True)
            with Session.begin() as session:
                session.get_one(SiteChat, site_chat_id).conversation_id = chat_id
            log.info("A visitor plays with the older parcel %s", row.awb)
            return chat_id
    return None


def _unused(session: DbSession) -> list[Ndr]:
    """Our own test parcels in whose chats only the agent has written.

    The polling opened a chat for each of them, and after two silent hours it went to the desk. That does not count
    as used. Used means: a visitor opened it, somebody wrote in it, or a person at the desk is about to.
    """
    somebody_wrote = select(Message.conversation_id).where(Message.who != "agent")
    by_visitor = select(SiteChat.conversation_id).where(SiteChat.conversation_id.is_not(None))
    used = select(Conversation.awb).where(
        or_(Conversation.id.in_(somebody_wrote), Conversation.id.in_(by_visitor), Conversation.status == "person")
    )
    used_elsewhere = select(Event.awb).where(Event.kind == "used_elsewhere")
    old = Ndr.found_at < utcnow() - OLD_ENOUGH
    rows = session.scalars(select(Ndr).where(old, Ndr.awb.not_in(used), Ndr.awb.not_in(used_elsewhere)))
    return [row for row in rows if TEST_PARCEL.fullmatch(row.awb)]  # never a parcel from the client's records


def _is_fresh(shipment: dict) -> bool:
    """In the TMS only the failed delivery has happened: no booking, no new address, no STOP."""
    return [line["event"] for line in shipment["timeline"]] == ["DELIVERY_FAILED"]


def _differences(ndr: dict, played: dict) -> tuple:
    """The best parcel is the one that is already what the visitor wants to play. The reason counts most."""
    lang = ndr["customer"].get("preferred_language")
    return (
        ndr["reason_code"] != played["reason_code"],
        ndr["brand"] != played["brand"],
        lang != played["customer"]["preferred_language"],
    )
