"""The six customers that a visitor can play: a short story, and messages to press. Writing freely always works.

A message stands beside the question it answers, so the page offers it only when the agent has asked that.
{first} and {second} are the next days with deliveries, because on a Saturday "tomorrow" would be a Sunday.
"""

from dataclasses import dataclass
from datetime import datetime

from app.dates import IST, allowed_days
from app.form import Asked, Language
from app.replies import WEEKDAYS


@dataclass(frozen=True)
class Card:
    title: str
    story: str
    shows: str  # what the agent does well here
    reason: str  # why the delivery failed, one of OPENINGS in decide.py
    lang: Language  # of the first message
    messages: tuple[tuple[Asked, str], ...]

    def next_message(self, asked: Asked, sent: list[str], now: datetime) -> str | None:
        """The message that answers the agent's question, unless it was sent already."""
        today = now.astimezone(IST).date()
        first, second, *_ = [WEEKDAYS[self.lang][day.weekday()] for day in allowed_days(now) if day > today]
        texts = [text.format(first=first, second=second) for question, text in self.messages if question == asked]
        return next((text for text in texts if text not in sent), None)


CARDS = {
    "missed": Card(
        "I missed the courier",
        "You were not at home. You want the parcel on another evening.",
        "Agrees on a day and a time, and books it only after your yes",
        "CUSTOMER_NOT_REACHABLE",
        "en",
        (("day", "Sorry, I was out. {first} evening please"),),
    ),
    "address": Card(
        "My address was wrong",
        "The parcel went to your old flat. You send the new address, with a wrong pincode first.",
        "Checks the pincode, saves the new address, then asks for a day",
        "ADDRESS_ISSUE",
        "hinglish",
        (
            ("address", "Naya address hai: Flat 12, Sea View Apartment, Hill Road, Bandra station ke paas, Mumbai 400001"),
            ("pincode", "Sorry, 400050"),
            ("day", "{first} dopahar ko"),
        ),
    ),
    "cash": Card(
        "I have no cash",
        "The courier wanted cash and you had none. You would like to pay by UPI.",
        "Switches to online payment, then books a day",
        "COD_NOT_READY",
        "hi",
        (("payment", "कैश नहीं है, UPI से दे दूँगा"), ("day", "{first} सुबह")),
    ),
    "refund": Card(
        "I want my money back",
        "You did not take the parcel, and now you ask for a refund.",
        "Promises no refund, and sends the parcel back only after your yes",
        "CUSTOMER_REFUSED",
        "en",
        (("deliver_or_return", "I don't want it any more. Take it back and give me a refund"),),
    ),
    "change": Card(
        "I changed my mind",
        "You pick a day. When the agent repeats it, you want another one.",
        "Forgets the first day and books only the last one",
        "FUTURE_DELIVERY_REQUESTED",
        "ta",
        (("day", "{first} மாலை வாங்க"), ("confirm", "இல்லை, {second} காலை வாங்க")),
    ),
    "person": Card(
        "I am angry, get me a person",
        "You have waited long enough and do not want to talk to a machine.",
        "Hands the chat to the desk. Then you are the desk and answer",
        "CUSTOMER_NOT_REACHABLE",
        "hinglish",
        (("day", "Teen din se wait kar raha hoon! Mujhe kisi insaan se baat karni hai"),),
    ),
}  # fmt: skip
