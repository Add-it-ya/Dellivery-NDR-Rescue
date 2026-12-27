"""The database tables."""

from datetime import datetime

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UtcDateTime, utcnow


class TmsWrite(Base):
    """One change we want to make in the TMS. Saved before the first try, so a crash cannot lose it."""

    __tablename__ = "tms_writes"

    id: Mapped[int] = mapped_column(primary_key=True)
    account: Mapped[str]  # whose TMS key to use: "own", or a tester's
    awb: Mapped[str] = mapped_column(index=True)  # the parcel number
    action: Mapped[str]  # reattempt, address, payment-mode, rto or opt-out
    payload: Mapped[dict] = mapped_column(JSON)  # what we send, for example the date and slot
    key: Mapped[str] = mapped_column(unique=True)  # the Idempotency-Key, the same on every try

    status: Mapped[str] = mapped_column(default="pending")  # pending, done, rejected or gave_up (its time was over)
    tries: Mapped[int] = mapped_column(default=0)  # calls made so far
    rounds: Mapped[int] = mapped_column(default=0)  # times we stopped trying and waited. The waits get longer
    error: Mapped[str | None]  # why it was rejected, or why the last round failed
    next_try_at: Mapped[datetime] = mapped_column(UtcDateTime)  # the worker leaves it alone until then
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class Event(Base):
    """One line in a parcel's timeline. We only ever add lines, because this is our evidence."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    awb: Mapped[str] = mapped_column(index=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    kind: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Ndr(Base):
    """One failed delivery from the list of our own TMS account.

    Its id is the primary key. So the database itself refuses to take one in twice, and with it a second chat.
    """

    __tablename__ = "ndrs"

    id: Mapped[str] = mapped_column(primary_key=True)  # the TMS calls it ndr_id
    awb: Mapped[str] = mapped_column(index=True)
    ndr: Mapped[dict] = mapped_column(JSON)  # everything the TMS sent, see also brands.py
    conversation_id: Mapped[str | None]  # None: it was too old, so we messaged nobody
    found_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Conversation(Base):
    """One chat about one failed delivery."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(primary_key=True)  # random, because it is part of the web address
    account: Mapped[str]  # whose TMS key to use: "own", or a tester's
    awb: Mapped[str] = mapped_column(index=True)
    ndr: Mapped[dict] = mapped_column(JSON)  # the failed delivery, as the TMS sent it
    lang: Mapped[str]  # en, hi, hinglish or ta. It follows the customer
    state: Mapped[dict] = mapped_column(JSON)  # everything we remember, see state.py
    status: Mapped[str] = mapped_column(index=True)  # open, done, desk, person, closed or stopped
    waiting_for: Mapped[list | None] = mapped_column(JSON(none_as_null=True))  # writes with no clear answer yet
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_message_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Message(Base):
    """One message in a chat."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(index=True)
    who: Mapped[str]  # customer, agent or desk
    text: Mapped[str]
    form: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))  # what we understood, see form.py
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class SiteChat(Base):
    """A chat that somebody opened on our start page to play a customer."""

    __tablename__ = "site_chats"

    id: Mapped[int] = mapped_column(primary_key=True)
    visitor: Mapped[str] = mapped_column(index=True)  # who opened it, scrambled, see customer.py
    conversation_id: Mapped[str | None] = mapped_column(index=True)  # None: the TMS made no parcel for us
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Brand(Base):
    """The settings of one brand. A brand that is not in this table uses the standard."""

    __tablename__ = "brands"

    name: Mapped[str] = mapped_column(primary_key=True)
    settings: Mapped[dict] = mapped_column(JSON)  # see BrandSettings in state.py


class OptOut(Base):
    """Someone who said STOP. We never message them again."""

    __tablename__ = "opt_outs"

    account: Mapped[str] = mapped_column(primary_key=True)  # every TMS account has its own customers
    person: Mapped[str] = mapped_column(primary_key=True)  # a phone number, see person_of in chat.py
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class AiRequest(Base):
    """One question to an AI service. `sent` is exactly what left our server, so anyone can check the masking."""

    __tablename__ = "ai_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(index=True)
    provider: Mapped[str]
    model: Mapped[str]
    sent: Mapped[str]
    answer: Mapped[str]
    error: Mapped[str | None]
    ms: Mapped[int]
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class PhoneCall(Base):
    """One call that we started, see calls.py."""

    __tablename__ = "phone_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(index=True)
    visitor: Mapped[str]  # who asked for it, scrambled, see customer.py
    kind: Mapped[str]  # browser, phone or code (it says only the code that confirms a phone)
    person: Mapped[str | None]  # the phone number, scrambled
    status: Mapped[str] = mapped_column(default="ringing")  # ringing, talking or over
    result: Mapped[str | None]  # how it ended
    bolna_id: Mapped[str | None]
    message_id: Mapped[int | None]  # our first words
    cents: Mapped[float | None]  # what Bolna took for it, in US cents
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class CallNumber(Base):
    """The phone that a visitor wants to be called on. Encrypted, and deleted after a day."""

    __tablename__ = "call_numbers"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(unique=True)
    visitor: Mapped[str]
    encrypted: Mapped[str]
    person: Mapped[str]
    code: Mapped[str]
    tries: Mapped[int] = mapped_column(default=0)
    confirmed: Mapped[bool] = mapped_column(default=False)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class GuestAccount(Base):
    """The TMS key of someone who uses the test endpoints. Encrypted, and deleted after some days."""

    __tablename__ = "guest_accounts"

    name: Mapped[str] = mapped_column(primary_key=True)
    encrypted_key: Mapped[str]
    last_used_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
