"""Brings failed deliveries from the TMS into our database, and opens a chat for each new one.

We ask the TMS once a minute. Its webhook drops events, so a webhook only makes us ask sooner.
"""

import logging
import math
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.brands import as_played
from app.chat import start_chat
from app.db import Session, utcnow
from app.models import Conversation, Ndr
from app.tms import PAGE_SIZE, TmsClient, TmsUnavailable

log = logging.getLogger("ndr")
_one_start = threading.Lock()  # so two clicks on "Start chat" open one chat

ASK_EVERY = 60  # seconds
ASK_AFTER_WEBHOOK = 10  # seconds. So nobody can use up our calls by sending many webhooks
NEW_FOR = timedelta(hours=24)  # an older failed delivery is saved for the desk, but we message nobody


class Intake:
    """Remembers where we are in the TMS list. After a restart it simply starts again."""

    def __init__(self, client: TmsClient, clock=time.monotonic):
        self.client, self.clock = client, clock
        self.webhook_came = threading.Event()
        self.webhooks = 0  # this and read_at are shown on the health page
        self.read_at: datetime | None = None
        self._asked_at = -math.inf
        self._last_page = 1
        self._old_page = 1  # the next page of the slow walk through the full list

    def webhook(self) -> None:
        """Something new is in the TMS. We do not trust the message itself, we go and look."""
        self.webhooks += 1
        self.webhook_came.set()

    def ask_if_due(self) -> None:
        """The worker calls this every few seconds."""
        pause = ASK_AFTER_WEBHOOK if self.webhook_came.is_set() else ASK_EVERY
        if self.clock() - self._asked_at < pause:
            return
        self._asked_at = self.clock()
        self.webhook_came.clear()  # before we read, so a webhook that comes while we read still counts
        try:
            self.read_list()
        except TmsUnavailable as silence:  # also when customers need all our calls right now
            log.warning("Could not read the failed deliveries (%s). We ask again in a minute.", silence)

    def read_list(self) -> None:
        """Read the end of the list, where new ones appear, and one more page.

        The full list has 40 pages and we have 30 calls a minute. So we walk through it slowly, one
        page each time. This finds whatever the end of the list did not show us.
        """
        page = self._last_page
        found = self._read_page(page)
        if self._last_page != page:  # the list has become longer or shorter
            page = self._last_page
            found = self._read_page(page)
        while found and page > 1:  # maybe more than one page is new
            page -= 1
            found = self._read_page(page)

        self._read_page(self._old_page)
        self._old_page = self._old_page % self._last_page + 1
        self.read_at = utcnow()

    def _read_page(self, page: int) -> int:
        """Take in one page. Returns how many failed deliveries on it we did not know."""
        answer = self.client.list_ndrs(page)
        self._last_page = max(1, math.ceil(answer["total"] / PAGE_SIZE))
        ids = [ndr["ndr_id"] for ndr in answer["data"]]
        with Session() as session:
            known = set(session.scalars(select(Ndr.id).where(Ndr.id.in_(ids))))
        unknown = [ndr for ndr in answer["data"] if ndr["ndr_id"] not in known]
        for ndr in unknown:
            try:
                take_in(self.client, ndr)
            except Exception:  # one strange record must not stop the others
                log.exception("Could not take in %s", ndr["ndr_id"])
        return len(unknown)


def take_in(client: TmsClient, ndr: dict) -> None:
    """Save a failed delivery, and open a chat if it is new. Doing it twice is harmless."""
    ndr = as_played(ndr)
    row = Ndr(id=ndr["ndr_id"], awb=ndr["awb"], ndr=ndr)
    with Session() as session:
        same = Conversation.ndr["ndr_id"].as_string() == row.id
        row.conversation_id = session.scalar(
            select(Conversation.id).where(Conversation.account == client.account, Conversation.awb == row.awb, same)
        )  # a tester with our own TMS key may have opened the chat already
    is_new = utcnow() - datetime.fromisoformat(ndr["attempted_at"]) < NEW_FOR
    try:
        if is_new and not row.conversation_id:
            start_chat(client, ndr, row)
        else:
            with Session.begin() as session:
                session.add(row)
    except IntegrityError:  # someone else took it in at the same moment. The database keeps only the first one
        log.info("%s was already taken in", row.id)


def contact(client: TmsClient, ndr_id: str) -> Ndr:
    """The desk wants a chat about a failed delivery that was too old for us."""
    with _one_start:
        with Session() as session:
            row = session.get_one(Ndr, ndr_id)
        if row.conversation_id is None:
            now = client.get_ndr(row.awb) or {}  # it may be solved since we read the list
            start_chat(client, row.ndr | {"status": now.get("status")}, row)
    return row
