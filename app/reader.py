"""Asks an AI what a customer message means. The AI fills in the form and never writes to the customer.

Reader   asks one AI service, and the other one if the first fails. A second, much smaller question finds the
         words for the courier. As a part of the first question it could change how all other messages are read.
checked  removes everything the AI points at that is not in the message.
"""

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import httpx

from app.dates import find_days, find_slot
from app.form import Address, Asked, Form, NotePieces, Part

INSTRUCTIONS = Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8")
NOTE_INSTRUCTIONS = Path(__file__).with_name("note_prompt.txt").read_text(encoding="utf-8")

# What we asked the customer. Without it the AI cannot know what a plain "yes" answers.
QUESTIONS: dict[Asked, str] = {
    "day": "Which day and time should we come?",
    "slot": "Should we come in the morning, afternoon or evening?",
    "address": "Please send the full address.",
    "landmark": "Is there a landmark near you? If not, reply NO.",
    "pincode": "Please send the 6-digit pincode.",
    "city": "Which city is that pincode in?",
    "deliver_or_return": "Do you still want the parcel? Yes means bring it again, no means send it back.",
    "payment": "Would you like to pay online instead of cash?",
    "confirm": "This is what we understood. Is it right?",
    "confirm_return": "Shall we send the parcel back? Yes means send it back, no means the customer wants it.",
    "change": "You said that something is wrong. What should we change?",
    "anything_else": "Can I help you with anything else? Yes means that there is something else, also when "
    "they ask a question or want to know something, for example about the size or the colour. "
    "No means that the customer is finished, also when they thank us, say goodbye or say that they hang up.",
    "nothing": "We asked nothing. Everything is done.",
}

URLS = {
    "sarvam": "https://api.sarvam.ai/v2/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
}
SETTINGS = {
    "sarvam": {"model": "sarvam-105b", "reasoning_effort": None},  # None: answer without thinking first
    "groq": {"model": "openai/gpt-oss-120b", "reasoning_effort": "low", "include_reasoning": False},
}

# Which hidden words may stand in which part of the address. [UNKNOWN1] can be any word we do not know.
# The AI likes to call it a city, so it counts only as the answer to our question for that part.
MARKS = {"line1": "ADDRESS", "landmark": "LANDMARK|ADDRESS", "city": "CITY", "pincode": "PINCODE|NUMBER"}
ASKED_FOR = {"address": ["line1"], "pincode": ["pincode", "landmark"], "landmark": ["landmark"], "city": ["city"]}

# Our word lists find these two wishes (rules.MENTIONS). The AI does not know them.
OUR_OWN = {"parcel_details", "already_paid"}

# The AI writes the fields in this order. Copying words first helps it to judge the message afterwards.
WRITING_ORDER = ["days", "slot_word", "slot", "address", "manner", "wants", "answer", "language"]


@dataclass(frozen=True)
class AiCall:
    """One line for the AI log page."""

    provider: str
    model: str
    sent: str  # the question and the masked message, not the fixed instructions
    answer: str  # as it came, "" if there was none
    error: str | None  # for example "HTTP_429", "ReadTimeout" or "BAD_ANSWER"
    ms: int
    tokens_in: int
    tokens_out: int


class Reader:
    """Many threads can share one Reader."""

    def __init__(self, sarvam_key: str, groq_key: str, transport=None):
        # Tests pass a transport that gives made-up answers.
        self._http = httpx.Client(timeout=8.0, transport=transport)
        self._headers = {}  # a service without a key is not in here, so we never ask it
        if sarvam_key:
            self._headers["sarvam"] = {"api-subscription-key": sarvam_key}
        if groq_key:
            self._headers["groq"] = {"Authorization": f"Bearer {groq_key}"}
        self._free_at = {"sarvam": 0.0, "groq": 0.0}  # we leave a service alone until then
        self._lock = threading.Lock()

    def read(self, text: str, asked: Asked, language: str | None) -> tuple[Form | None, list[AiCall]]:
        """The filled-in form, or None if no service gave a usable answer. And every call we made."""
        sent = f"Our last question: {QUESTIONS[asked]}\n{_as_data(text)}"
        order = ["groq", "sarvam"] if language == "en" else ["sarvam", "groq"]
        form, calls = self._first_answer(order, INSTRUCTIONS, sent, Form)
        return form and checked(form, text, asked), calls

    def find_note(self, text: str) -> tuple[list[str], list[AiCall]]:
        """The instructions for the courier, as they stand in the message. Sarvam first, Groq has few free calls."""
        sent = f"What should the courier read?\n{_as_data(text)}"
        found, calls = self._first_answer(["sarvam", "groq"], NOTE_INSTRUCTIONS, sent, NotePieces)
        return found.pieces if found else [], calls

    def _first_answer(self, order: list[str], instructions: str, sent: str, shape: type[Part]):
        """Ask one service after the other until one gives a usable answer. Also returns every call we made."""
        calls = []
        for service in order:
            if service in self._headers and monotonic() >= self._free_at[service]:
                answer, call = self._ask(service, instructions, sent, shape)
                calls.append(call)
                if answer:
                    return answer, calls
        return None, calls

    def _ask(self, service: str, instructions: str, sent: str, shape: type[Part]) -> tuple[Part | None, AiCall]:
        """One call. We never try the same service twice, because a customer is waiting."""
        schema = strict_schema(shape)
        body = {
            **SETTINGS[service],
            "messages": messages(sent, instructions),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "form", "strict": True, "schema": schema},
            },
            "temperature": 0,  # the same message should always get the same answer
            "max_tokens": 1000,
        }
        form, answer, error, usage = None, "", None, {}
        started = monotonic()
        try:
            response = self._http.post(URLS[service], headers=self._headers[service], json=body)
            if response.status_code == 200:
                result = response.json()
                answer = result["choices"][0]["message"]["content"] or ""
                usage = result.get("usage") or {}
                form = shape.model_validate_json(answer)
                if form.model_fields_set != set(schema["properties"]):
                    form, error = None, "BAD_ANSWER"  # an answer with gaps would look like "said nothing"
            else:
                error = f"HTTP_{response.status_code}"
                self._leave_alone(service, response)
        except httpx.RequestError as problem:  # timed out, or the connection broke
            error = type(problem).__name__
        except (ValueError, LookupError, TypeError):  # not JSON, or it does not fit the form
            error = "BAD_ANSWER"
        ms = round((monotonic() - started) * 1000)
        tokens = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        return form, AiCall(service, SETTINGS[service]["model"], sent, answer, error, ms, *tokens)

    def _leave_alone(self, service: str, response: httpx.Response) -> None:
        """Too many calls (429): wait as long as the service says. No credit left (402): wait an hour."""
        if response.status_code == 429:
            seconds = float(response.headers.get("Retry-After", 60))
        elif response.status_code == 402:
            seconds = 3600
        else:
            return
        with self._lock:
            self._free_at[service] = max(self._free_at[service], monotonic() + seconds)


def _as_data(text: str) -> str:
    """Without "<" the text cannot close its own place and pretend to be our words."""
    return f"<message>{text.replace('<', ' ')}</message>"


def messages(sent: str, instructions: str = INSTRUCTIONS) -> list[dict]:
    """The rules with their examples, then the question. An AI that answers without thinking reads it better twice."""
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": f"{sent}\n\nThe same again:\n{sent}"},
    ]


def strict_schema(shape: type[Part] = Form) -> dict:
    """The form as a JSON schema. The services want every field listed as required."""
    schema = shape.model_json_schema()
    if shape is not Form:
        return schema
    schema["properties"] = {name: schema["properties"][name] for name in WRITING_ORDER}
    for part in (schema, *schema["$defs"].values()):
        part["required"] = list(part["properties"])
    wants = schema["properties"]["wants"]["items"]
    wants["enum"] = [want for want in wants["enum"] if want not in OUR_OWN]
    return schema


def checked(form: Form, text: str, asked: Asked) -> Form:
    """Keep only what is really in the message, because an AI can make things up."""
    message = _plain(text)

    def found(words: str | None) -> bool:
        return bool(_plain(words or "")) and _plain(words) in message

    def real(name: str, part: str | None) -> str | None:
        words = (part or "").replace(",", " ").split()
        if not words or not all(found(word) for word in words):
            return None
        if name in ASKED_FOR.get(asked, []):  # a landmark can be an ordinary word, such as "temple"
            return part if "[" in part or name == "landmark" else None
        return part if re.search(rf"\[(?:{MARKS[name]})\d", part) else None

    def is_a_day(word: str) -> bool:
        """Not a time such as "subah", and not a day that our word table rejects, as in "not friday"."""
        if not find_days(word):
            return found(word) and (find_slot(word) is None or "[UNKNOWN" in word)  # "mangal ki shaam" with a hidden day
        return found(word) and any(_plain(day.word) in _plain(word) for day in find_days(text))

    slot_is_real = found(form.slot_word)
    address = Address(**{name: real(name, part) for name, part in form.address})
    if "[LANDMARK" in (address.landmark or ""):  # "[LANDMARK1] ke saamne"
        address.landmark = _last_mark("LANDMARK", address.landmark)
    if address.line1:  # the AI sometimes forgets the other parts, or puts them into the street line
        address.landmark = address.landmark or _last_mark("LANDMARK", text)
        address.pincode = address.pincode or _last_mark("PINCODE", text)
        if re.search(r"\[(LANDMARK|PINCODE)", address.line1):
            address.line1 = ", ".join(re.findall(r"\[ADDRESS\d+\]", address.line1)) or None
    return form.model_copy(
        update={
            "days": [day for day in form.days if is_a_day(day.word)],
            "slot": form.slot if slot_is_real else None,
            "slot_word": form.slot_word if slot_is_real else None,
            "address": address,
        }
    )


def _last_mark(kind: str, text: str) -> str | None:
    """The last placeholder of this kind. The last, because in "not X but Y" the customer means Y."""
    marks = re.findall(rf"\[{kind}\d+\]", text)
    return marks[-1] if marks else None


def _plain(text: str) -> str:
    """Ignore capital letters and repeated spaces."""
    return " ".join(text.lower().split())
