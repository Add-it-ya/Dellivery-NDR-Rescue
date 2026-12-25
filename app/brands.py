"""The settings of each brand: tone, allowed actions and languages. BrandSettings in state.py says what is possible.

A chat gets a copy of them when it begins, so the rules never change in the middle of a talk. The chats of the
test endpoints get none. So nobody who plays with the settings can disturb the tests.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.models import Brand, Ndr
from app.state import BrandSettings

SANDBOX_BRAND = "Wakefit"  # the sandbox makes every test parcel for this brand, so it always keeps the standard
PLAYED = "Test customer of "


def settings_of(session: DbSession, brand: str) -> BrandSettings:
    saved = session.get(Brand, brand)
    return BrandSettings.model_validate(saved.settings) if saved else BrandSettings()


def known_brands(session: DbSession) -> list[str]:
    return sorted({SANDBOX_BRAND, *session.scalars(select(Ndr.ndr["brand"].as_string()).distinct())})


def as_played(ndr: dict) -> dict:
    """A visitor can play a customer of another brand than Wakefit. Our start page then writes it into the
    customer's name, because that is the only free text which the sandbox gives back to us."""
    name = ndr["customer"]["name"]
    return ndr | {"brand": name.removeprefix(PLAYED)} if name.startswith(PLAYED) else ndr
