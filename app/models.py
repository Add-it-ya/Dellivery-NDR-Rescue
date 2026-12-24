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

    status: Mapped[str] = mapped_column(default="pending")  # pending, done, rejected or gave_up
    tries: Mapped[int] = mapped_column(default=0)  # calls made so far
    rounds: Mapped[int] = mapped_column(default=0)  # times we stopped trying and waited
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
