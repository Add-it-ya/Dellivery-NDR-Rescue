"""What we remember about a chat. Only data, no rules."""

from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.form import Action, Address, Asked, Language, Slot, Tone

Say = tuple[str, dict]  # the name of a text in texts.py, and the facts to put into it
Write = tuple[str, dict]  # a TMS action, and what to send with it


class Wish(BaseModel):
    """What the customer wants, as far as we know."""

    model_config = ConfigDict(hide_input_in_errors=True)  # an error text must not show an address

    day: date | None = None
    slot: Slot | None = None
    other_day: date | None = None  # just after midnight, "tomorrow" can also mean today
    address: Address | None = None  # None: the address stays as it is
    pay_online: bool = False
    send_back: bool = False


class BrandSettings(BaseModel):
    """What a brand can change. As written here, the agent may do everything.

    There are only fixed values to pick from. So a brand can take something away, but never add anything.
    """

    tone: Tone = "neutral"
    actions: list[Action] = ["address", "pay_online", "return"]
    languages: list[Language] = Field(["en", "hi", "hinglish", "ta"], min_length=1)


class State(BaseModel):
    """Everything we remember about one chat. It is saved after every message."""

    model_config = ConfigDict(hide_input_in_errors=True)

    brand: BrandSettings = BrandSettings()  # as they were when the chat began
    told_languages: bool = False  # we told the customer which languages we may write

    asked: Asked = "nothing"  # our last question
    choices: list[str] = []  # what 1, 2 and 3 mean, if our last message had numbers
    landmark_asked: bool = False
    reminded: bool = False
    misses: int = 0  # how many times in a row we got nowhere
    bad_pincodes: int = 0  # how many pincodes in this chat were too short, or in a place we do not serve
    not_served: bool = False  # the last one was in a place we do not serve
    wish: Wish = Wish()  # not confirmed yet
    saving: Wish | None = None  # confirmed, and on its way to the TMS
    note: str | None = None  # what the courier should know. It goes along with every booking of this chat
    note_sent: bool = False  # only a booking can carry it, so after one it needs a person
    note_left_out: bool = False  # their last message had a note that we may not pass on, see notes.py
    tms_late: bool = False  # the TMS has been silent for so long that the desk should look

    # What the TMS has accepted
    booked: tuple[date, Slot] | None = None
    paid_online: bool = False
    returned: bool = False

    with_team: bool = False  # we told the customer that a person will answer
    closed: bool = False  # the customer was angry and we ended the chat politely
    stopped: bool = False  # the customer said STOP
    person_writing: bool = False  # a person at the desk has taken over, so the agent is silent

    @property
    def status(self) -> str:
        """Where this chat stands. The desk filters by it."""
        if self.stopped:
            return "stopped"
        if self.person_writing:
            return "person"
        if self.with_team or self.tms_late:
            return "desk"
        if self.closed:
            return "closed"
        if self.asked == "nothing" and not self.saving and (self.booked or self.returned):
            return "done"
        return "open"


@dataclass
class Step:
    """What to do now: remember the state, say something, and maybe save something in the TMS."""

    state: State
    say: list[Say] = field(default_factory=list)
    writes: list[Write] = field(default_factory=list)  # the TMS gets them in this order
