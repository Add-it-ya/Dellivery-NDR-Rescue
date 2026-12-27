"""The phone call. Bolna rings, listens and speaks. For every answer it asks us, as it would ask an AI model.

There is no AI in this file. What the customer said goes to customer_says in chat.py, like a typed message.
The hard part is to know when the customer has finished: Bolna sends us the words after half a second of
silence, and that can be the end or only a pause. So we wait a little for more, and fixed rules say how long.

When the customer speaks while we speak, Bolna stops our voice and sends us only the part that was heard.
Then we let them finish. If they said nothing we can use, we ask them to say it again.

When there is no question left, our answer ends with "नमस्ते!". Then the call is over, and only a STOP still counts.
If Bolna offers us its tool "end_call", we use it, and Bolna hangs up after the goodbye. If not, we stay silent, and
Bolna hangs up after some seconds of silence.
"""

import hmac
import json
import re
import threading
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app import rules
from app.chat import customer_says
from app.config import settings
from app.db import Session
from app.models import Conversation
from app.replies import say_on_call
from app.state import Call

MODEL = "ndr-voice"
AT_ONCE, SHORT, CUT_IN, LONG = 0.2, 0.8, 1.2, 2.0  # seconds, on top of Bolna's half second
# After one of these words a sentence is not over, and after a sound like "hmm" it has not begun.
GOES_ON = set("और या लेकिन मगर मेरा मेरी मतलब तो हम्म उम and or but my so hmm umm".split())
TMS_PATIENCE = 4.0  # seconds of silence while we save. After that we say that we go on trying
GOODBYE = "नमस्ते!"
LAST_ANSWER_AFTER = 60  # seconds after the first words. Bolna hangs up at cost.CALL_SECONDS, and that is our cost limit


@dataclass
class Talk:
    """What we remember about one call while it lasts."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    requests: int = 0  # so an old request can see that a newer one has come
    turn: int = -1  # where in the talk the words stand that we have answered
    heard: str = ""  # those words
    answer: str = ""  # and what we said to them
    began: float = field(default_factory=time.monotonic)


_talks: dict[str, Talk] = {}  # one for each chat


def needs_key(request: Request) -> None:
    key = settings.voice_key.get_secret_value()
    shown = request.headers.get("authorization", "")
    if not key or not hmac.compare_digest(shown.encode(), f"Bearer {key}".encode()):
        raise HTTPException(401)


router = APIRouter(prefix="/voice/v1", dependencies=[Depends(needs_key)], include_in_schema=False)


@router.get("/models")
def models() -> dict:
    """Bolna looks here to check the key and the name."""
    return {"object": "list", "data": [{"id": MODEL, "object": "model"}]}


@router.post("/chat/completions")
def answer(body: dict) -> StreamingResponse:
    """Bolna sends the whole talk each time. Never log it, because its first part holds the phone number."""
    chat_id = _chat_of(body["messages"])
    talk = _talks.setdefault(chat_id, Talk())
    with talk.lock:
        talk.requests += 1
        mine = talk.requests
        turn, heard = _last_words(body["messages"])
        # If our answer was never played, the old words come again, with the new ones behind them.
        known = talk.heard if talk.turn == turn and heard.startswith(talk.heard) else ""
        new = heard[len(known) :].strip(" ।.,")
        call = Call(
            cut_in=_was_cut(talk, turn, body["messages"]),
            time_is_up=time.monotonic() - talk.began > LAST_ANSWER_AFTER,
        )
    if new:
        time.sleep(wait_for_more(new, _asked(chat_id), call.cut_in))
    can_hang_up = any(tool["function"]["name"] == "end_call" for tool in body.get("tools") or [])
    with talk.lock:
        if mine != talk.requests:
            return _stream("")  # the customer went on speaking, and the next request has the whole sentence
        if new and talk.answer.endswith(GOODBYE) and not call.cut_in and not rules.says_stop(new):
            return _stream("", can_hang_up)
        if new:
            talk.answer = _answer(chat_id, new, call, talk.answer)
            talk.turn, talk.heard = turn, heard
        return _stream(talk.answer, can_hang_up and talk.answer.endswith(GOODBYE))


def wait_for_more(text: str, asked: str, cut_in: bool = False) -> float:
    """How long can we wait before we answer? A yes needs a quick answer, a half sentence needs time."""
    words = rules.words_of(text)
    if words and words[-1] in GOES_ON:
        return LONG
    if cut_in:
        return CUT_IN  # who stops us has something to say
    form = rules.read_simple(text, asked)
    only_a_day = form is not None and form.days and not form.slot  # "kal ..." and then often "shaam ko"
    clear = form is not None and not only_a_day or rules.says_stop(text) or rules.says_hello(text)
    return AT_ONCE if clear else SHORT


def _was_cut(talk: Talk, turn: int, messages: list[dict]) -> bool:
    """Did the customer speak before our question, which is always our last sentence? Then they do not know it."""
    if not talk.answer:
        return False
    if turn == talk.turn:
        return True  # nothing of our answer was played
    heard = messages[turn - 1]["content"].strip()
    return talk.answer.startswith(heard) and len(heard) < talk.answer.rfind("।")


def _answer(chat_id: str, text: str, call: Call, before: str) -> str:
    said = " ".join(customer_says(chat_id, text, patience=TMS_PATIENCE, call=call)).replace("\n", " ")
    # Without an answer, a person writes in the chat now. We tell it once, and never leave the customer in silence.
    return said or say_on_call("bye" if before.endswith(GOODBYE) else "to_team")


def _chat_of(messages: list[dict]) -> str:
    """We give Bolna the id of the chat when we place the call. It comes back in the system message."""
    found = re.search(r"chat=([\w-]+)", messages[0]["content"]) if messages else None
    with Session() as session:
        if not found or session.get(Conversation, found[1]) is None:
            raise HTTPException(404, "There is no such chat.")
    return found[1]


def _last_words(messages: list[dict]) -> tuple[int, str]:
    """Everything the customer said since our last answer, and where it starts. A pause makes two messages."""
    start = len(messages)
    while messages[start - 1]["role"] == "user":
        start -= 1
    return start, " ".join(message["content"] for message in messages[start:])


def _asked(chat_id: str) -> str:
    with Session() as session:
        return session.get_one(Conversation, chat_id).state["asked"]


def _stream(text: str, hang_up: bool = False) -> StreamingResponse:
    """The answer in the format of OpenAI, because Bolna reads no other."""
    parts = [({"role": "assistant", "content": text}, None), ({}, "stop")]
    if hang_up:
        tool = {"name": "end_call", "arguments": '{"reason": "done"}'}
        parts[1] = ({"tool_calls": [{"index": 0, "id": "end", "type": "function", "function": tool}]}, "tool_calls")

    def lines():
        for delta, end in parts:
            choice = {"index": 0, "delta": delta, "finish_reason": end}
            part = {"id": "ndr", "object": "chat.completion.chunk", "created": int(time.time()), "model": MODEL}
            yield f"data: {json.dumps(part | {'choices': [choice]})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(lines(), media_type="text/event-stream")
