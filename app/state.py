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
    on_call: bool = False  # the customer's last words were spoken on the phone
    last_answer: bool = False  # the time of the call is up, so after saving we only say goodbye
    spoken: list[str] = []  # the names of the texts we said on the call, so that we vary our words

    @property
    def actions(self) -> list[Action]:
        """What the agent may do beside booking a day. On the phone nothing, because spoken addresses go wrong."""
        return [] if self.on_call else self.brand.actions

    @property
    def note_to_show(self) -> str | None:
        """The note in our summary. On the phone we do not read it out, and we do not take a new one: every second
        costs money, and the note can be in any language. One from the chat still goes along with the booking."""
        return None if self.on_call else self.note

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
        if self.asked in ("nothing", "anything_else") and not self.saving and (self.booked or self.returned):
            return "done"
        return "open"


@dataclass(frozen=True)
class Call:
    """What we know about words that were spoken on the phone, see voice.py."""

    cut_in: bool = False  # the customer spoke before they had heard our question
    time_is_up: bool = False  # a longer call would cost too much, so this is our last answer


@dataclass
class Step:
    """What to do now: remember the state, say something, and maybe save something in the TMS."""

    state: State
    say: list[Say] = field(default_factory=list)
    writes: list[Write] = field(default_factory=list)  # the TMS gets them in this order
