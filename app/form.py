"""The form that says what one customer message means. The AI fills it in, our code acts on it.

The AI may only pick from the fixed values below, or copy words that are really in the message.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Language = Literal["en", "hi", "hinglish", "ta"]  # hinglish is Hindi in Latin letters
Slot = Literal["morning", "afternoon", "evening"]
Tone = Literal["neutral", "warm", "formal"]
Action = Literal["address", "pay_online", "return"]  # what a brand can keep away from the agent

# The question the customer is answering. It decides what a plain "yes" means.
Asked = Literal[
    "day",  # Which day and time should we come?
    "slot",  # Morning, afternoon or evening?
    "address",  # Please send the full address
    "landmark",  # Is there a landmark near you? If not, reply NO
    "pincode",  # Please send the 6-digit pincode
    "city",  # Which city is that pincode in?
    "deliver_or_return",  # Do you still want the parcel? yes: bring it again, no: send it back
    "payment",  # Would you like to pay online instead of cash?
    "confirm",  # Here is what we understood. Is this right?
    "confirm_return",  # Shall we send the parcel back?
    "change",  # They said no to what we understood. What should we change?
    "anything_else",  # only on a call, after the booking: Can I help you with anything else?
    "nothing",  # Everything is done, we asked nothing
]

Want = Literal[
    "delivery",  # wants the parcel to be brought again
    "new_address",  # says the address is wrong, or gives a new one
    "same_address",  # says the address we have is right
    "pay_online",
    "pay_cash",
    "return",  # does not want the parcel, or never ordered it
    "stop_messages",  # wants no more messages from us
    "person",  # wants to talk to a human, or is not the customer at all
    "money_off",  # asks for a discount, a refund, cashback or something free
    "parcel_status",  # asks where the parcel is
    "parcel_details",  # asks what is inside, who ordered it or whose name is on it
    "already_paid",  # says that they have paid for it
    "who_are_you",  # asks who we are, or whether this is a bot
]
ONLY_QUESTIONS = {"money_off", "parcel_status", "parcel_details", "already_paid", "who_are_you"}  # they change nothing


class Part(BaseModel):
    # The AI cannot add fields of its own, and an error text never shows what the customer wrote.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Day(Part):
    """One day the customer mentioned."""

    word: str  # copied exactly, for example "kal"
    means: Literal[
        "today", "tomorrow", "day_after_tomorrow", "in_3_days",
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "date",  # a date such as "25 tareekh". Our code reads the number
        "soonest",  # any day, or as soon as possible
        "later",  # more than 3 days away, for example "next week"
    ]  # fmt: skip
    when: Literal["past", "future", "no", "unclear"]  # "kal" can be yesterday or tomorrow. "no": not on that day

    @property
    def is_wanted(self) -> bool:
        return self.when in ("future", "unclear")


class Address(Part):
    """Parts of a new address. The AI sees only placeholders such as [ADDRESS1] and [LANDMARK1]."""

    line1: str | None = None
    landmark: str | None = None
    city: str | None = None
    pincode: str | None = None


class NotePieces(Part):
    """The answer to our second question: the words that the courier should read."""

    pieces: list[str]


class Form(Part):
    answer: Literal["yes", "no", "none"] = "none"  # the reply to our last question
    wants: list[Want] = []
    days: list[Day] = []
    slot: Literal["morning", "afternoon", "evening", "any"] | None = None
    slot_word: str | None = None  # copied exactly, for example "shaam"
    address: Address = Address()
    manner: Literal["normal", "abusive", "off_topic"] = "normal"
    language: Literal["en", "hi", "hinglish", "ta", "other"] = "en"

    # Not from the same question. See notes.py
    note: str | None = None  # what the courier should know, in the customer's words
    note_left_out: bool = False  # there was more, but with a private detail in it
