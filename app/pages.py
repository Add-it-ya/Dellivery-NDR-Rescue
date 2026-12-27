"""Turns our data into web pages. The pages and all their words are in templates/, this file has the formats.

Jinja escapes every value it puts into a page. So a customer can write <script>, and the desk reads it as text.
"""

from datetime import datetime
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.dates import IST
from app.db import utcnow

templates = Jinja2Templates(Path(__file__).with_name("templates"))

HEADERS = {
    # The second wall behind the escaping: the browser runs only the scripts that our own server sends as files.
    # Only the call in the browser talks to another server, the one of Bolna.
    "Content-Security-Policy": "default-src 'self'; connect-src 'self' wss://webcall.bolna.ai; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'",
    "Cache-Control": "no-store",  # pages with personal data must not stay in the browser after logging out
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def page(request: Request, name: str, status_code: int = 200, **facts) -> HTMLResponse:
    return templates.TemplateResponse(request, name, facts, status_code=status_code, headers=HEADERS)


def clock(at: datetime | str) -> str:
    """The time in India, for example "25 Dec, 04:31"."""
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    return f"{at.astimezone(IST):%d %b, %H:%M}".lstrip("0")


def ago(at: datetime | str) -> str:
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    seconds = (utcnow() - at).total_seconds()
    return f"{span(seconds)} ago" if seconds >= 60 else "just now"  # so an open list does not change all the time


def span(seconds: float | None) -> str:
    """A length of time in the unit that fits, for example "12 min" or "3.5 h"."""
    if seconds is None:
        return "–"
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            number = seconds / size
            number = f"{number:.0f}" if unit == "min" or number >= 10 else f"{number:.1f}".removesuffix(".0")
            return f"{number} {unit}"
    return f"{max(seconds, 0):.0f} s"


def rupees(amount: float | None) -> str:
    if amount is None:
        return "–"
    return "under ₹0.01" if 0 < amount < 0.01 else f"₹{amount:,.2f}"


def short_phone(phone: str) -> str:
    return f"•••••• {phone[-4:]}"


templates.env.filters |= {"clock": clock, "ago": ago, "span": span, "short_phone": short_phone, "rupees": rupees}
templates.env.globals["started"] = f"{utcnow():%H%M%S}"  # in the address of style.css, so a new version is loaded
