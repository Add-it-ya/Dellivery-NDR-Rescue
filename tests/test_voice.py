"""Whole phone calls without a phone: what Bolna sends us, what the customer hears, and what the TMS gets."""

import itertools
import json
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import get_args

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app import accounts, chat, cost, voice
from app.db import Session
from app.decide import decide, on_the_phone, start_call
from app.form import Address, Day, Form, Want
from app.main import app as whole_app
from app.models import AiRequest, Conversation, Event, Message
from app.replies import promises_money, say_on_call
from app.state import Call, State, Wish
from app.texts import CALL
from tests.test_chat import tell, tms, worker_after  # noqa: F401  (tms is a fixture)

HEARD = {  # what the AI makes of sentences that our word lists do not know
    "मेरा पता गलत है": Form(wants=["new_address"], language="hi"),
    "पता गलत है परसों शाम को लाओ": Form(
        wants=["new_address", "delivery"],
        address=Address(line1="12 Gandhi Road", pincode="400013"),
        days=[Day(word="परसों", means="day_after_tomorrow", when="future")],
        slot="evening",
        language="hi",
    ),
    "वापस ले जाओ": Form(wants=["return"], language="hi"),
    "ऑनलाइन पेमेंट कर दूँ": Form(wants=["pay_online"], language="hi"),
    "किसी आदमी से मिलाओ": Form(wants=["person"], language="hi"),
    "मुझे कॉल मत करो": Form(language="hi"),
    "क्या बोल रहे हो": Form(language="hi"),
    "बस इतना ही": Form(answer="no", language="hi"),
    "हां मुझे जानना था कि parcel का color क्या है": Form(answer="yes", wants=["parcel_details"], language="hi"),
    "मेरा पार्सल कहाँ है": Form(wants=["parcel_status"], language="hi"),
    "कल शाम को गार्ड के पास छोड़ देना": Form(
        wants=["delivery"], days=[Day(word="कल", means="tomorrow", when="future")], slot="evening", language="hi"
    ),
}


@pytest.fixture
def phone(tms, monkeypatch):  # noqa: F811
    monkeypatch.setattr(voice.settings, "voice_key", SecretStr("secret"))
    monkeypatch.setattr(voice, "wait_for_more", lambda *_: 0)
    monkeypatch.setattr(voice, "_talks", {})
    monkeypatch.setattr(chat, "reader", HindiReader())
    return Phone(tms)


class HindiReader:
    """Stands in for the AI. It gets the spoken words from the phone below, so the masking plays no part here."""

    spoken = ""

    def read(self, text, asked, language):
        return HEARD.get(self.spoken), []


class Phone:
    """Does what Bolna does: it keeps the talk, and sends all of it each time."""

    tools = [{"type": "function", "function": {"name": "end_call"}}]

    def __init__(self, tms, language="hi"):  # noqa: F811
        app = FastAPI()
        app.include_router(voice.router)
        self.web = TestClient(app, headers={"Authorization": "Bearer secret"})
        self.awb = tms.add_parcel("DLV1", language=language)
        self.tms = tms
        self.chat, _ = chat.start_chat(accounts.client_for("own"), tms.client().get_ndr(self.awb))
        self.opening = chat.begin_call(self.chat)
        self.talk = [
            {"role": "system", "content": f"phone +910000000000 chat={self.chat} call=1"},
            {"role": "assistant", "content": self.opening},
        ]

    def ask(self, talk=None):
        chat.reader.spoken = (talk or self.talk)[-1]["content"].strip("।")
        answer = self.web.post("/voice/v1/chat/completions", json={"messages": talk or self.talk, "stream": True, "tools": self.tools})
        assert answer.status_code == 200
        assert answer.text.endswith("data: [DONE]\n\n")
        parts = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: {")]
        text = "".join(part["choices"][0]["delta"].get("content", "") for part in parts)
        self.hangs_up = any("tool_calls" in part["choices"][0]["delta"] for part in parts)
        if text and self.tools:  # we hang up when no question is left, and only then
            assert self.hangs_up == text.endswith("नमस्ते!") == (self.state.asked == "nothing" or self.status == "person")
        return text

    def say(self, *sentences, until=None):
        """`until`: the customer cuts in there. Bolna then keeps only the part of our answer that was heard."""
        self.talk += [{"role": "user", "content": sentence} for sentence in sentences]
        answer = self.ask()
        heard = answer if until is None else answer[: answer.index(until)].strip()
        if heard:
            self.talk.append({"role": "assistant", "content": heard})
        return answer

    @property
    def status(self):
        with Session() as session:
            return session.get_one(Conversation, self.chat).status

    @property
    def booked(self):
        return self.tms.bookings(self.awb)

    @property
    def state(self):
        with Session() as session:
            return State.model_validate(session.get_one(Conversation, self.chat).state)


def test_a_spoken_day_and_a_yes_become_a_booking(phone):
    assert "Wakefit" in phone.opening and "रिकॉर्ड" in phone.opening and "किस दिन" in phone.opening
    assert "मंगलवार, 22 दिसंबर, शाम" in phone.say("कल शाम को।")
    assert phone.booked == []  # nothing is saved before the yes
    answer = phone.say("हाँ जी।")
    assert "हो गया" in answer and "399" in answer and answer.endswith("क्या मैं आपकी और कोई मदद कर सकती हूँ?")
    assert phone.booked == ["2026-12-22 evening"]
    phone.say("हाँ।")
    assert len(phone.booked) == 1
    with Session() as session:
        assert "कल शाम को" in session.scalars(select(Message.text)).all()  # the desk can read the call


def book(phone):
    phone.say("परसों शाम को।")
    assert phone.say("हाँ जी।").endswith("क्या मैं आपकी और कोई मदद कर सकती हूँ?") and not phone.hangs_up


@pytest.mark.parametrize("words", ["नहीं", "नहीं, धन्यवाद", "ठीक है", "बस इतना ही", "नमस्कार", "no thank you"])
def test_when_the_customer_needs_nothing_else_we_say_goodbye_and_hang_up(phone, words):
    book(phone)
    assert phone.say(words) == "धन्यवाद, नमस्ते!" and phone.hangs_up
    assert phone.say("वापस ले जाओ") == "" and phone.hangs_up  # if the line is still open, nothing counts any more
    assert phone.status == "done"


MORE = ["हाँ", "हाँ जी", "किसी आदमी से मिलाओ", "हां मुझे जानना था कि parcel का color क्या है", "मेरा पार्सल कहाँ है"]


@pytest.mark.parametrize("words", [*MORE, "वापस ले जाओ"])
def test_when_there_is_something_else_we_name_a_person_and_hang_up(phone, words):
    book(phone)
    assert "हेल्पडेस्क" in phone.say(words) or words == "वापस ले जाओ"
    assert phone.hangs_up and phone.status == "desk" and phone.booked == ["2026-12-23 evening"]


def test_a_new_day_after_the_booking_is_booked_too(phone):
    book(phone)
    assert "गुरुवार" in phone.say("गुरुवार सुबह।") and not phone.hangs_up
    phone.say("हाँ")
    assert phone.booked == ["2026-12-23 evening", "2026-12-24 morning"]


def test_what_is_no_clear_no_after_the_booking_goes_to_the_helpdesk(phone):
    book(phone)
    assert "हेल्पडेस्क" in phone.say("क्या बोल रहे हो") and phone.hangs_up


def test_no_but_with_a_question_goes_to_the_helpdesk_too(phone):
    book(phone)
    HEARD["नहीं बस रंग बता दो"] = Form(wants=["parcel_status"], answer="no", language="hi")
    assert "हेल्पडेस्क" in phone.say("नहीं बस रंग बता दो") and phone.hangs_up


def test_who_talks_into_our_goodbye_hears_it_again(phone):
    book(phone)
    phone.say("नहीं।", until="धन्य")
    assert phone.say("क्या बोल रहे हो") == "धन्यवाद, नमस्ते!" and phone.status == "done"


def test_who_did_not_hear_the_last_question_hears_it_again(phone):
    phone.say("कल शाम को।")
    assert phone.say("हाँ।", until="हो गया").endswith("मदद कर सकती हूँ?")
    assert phone.say("नहीं नहीं").endswith("मदद चाहिए?") and not phone.hangs_up
    assert phone.say("हैलो।").startswith("जी, मैं सुन रही हूँ।") and not phone.hangs_up


def test_after_a_minute_a_hello_does_not_bring_the_last_question_again(phone, monkeypatch):
    book(phone)
    monkeypatch.setattr(voice, "LAST_ANSWER_AFTER", -1)
    assert phone.say("हैलो।") == "धन्यवाद, नमस्ते!" and phone.status == "done"


def test_without_bolnas_tool_we_are_silent_after_the_goodbye_and_only_a_stop_counts(phone):
    phone.tools = None
    book(phone)
    answer = phone.web.post("/voice/v1/chat/completions", json={"messages": phone.talk + [{"role": "user", "content": "नहीं"}]})
    assert "नमस्ते!" in json.loads(answer.text.splitlines()[0][6:])["choices"][0]["delta"]["content"]
    assert "end_call" not in answer.text
    phone.talk += [{"role": "user", "content": "नहीं"}, {"role": "assistant", "content": "धन्यवाद, नमस्ते!"}]
    assert phone.say("वापस ले जाओ") == "" and phone.status == "done"
    phone.say("मुझे मैसेज मत भेजो")
    assert phone.status == "stopped"


@pytest.mark.parametrize(
    "words, day",
    [
        ("कल शाम तक तो मैं available नहीं हूं आप उसके बाद ला सकते हैं", None),
        ("kal shaam tak main ghar pe nahi hu uske baad lao", None),
        ("कल शाम तक मैं घर पर नहीं हूं, परसों सुबह लाओ", "बुधवार, 23 दिसंबर, सुबह"),
        ("कल तक बाहर हूं", None),
        ("कल दोपहर तक मैं नहीं ले सकता", None),
        ("कल दोपहर तक तो मैं busy रहूंगा कल दोपहर तक मैं available नहीं हूं तो आप उसके बाद ला सकते हैं", None),
        ("kal dopahar tak nahi le paunga", None),
        ("कल शाम तक भेज दो", "मंगलवार, 22 दिसंबर, शाम"),
    ],
)
def test_until_tomorrow_i_am_not_at_home_is_not_tomorrow(phone, words, day):
    days = [Day(word=word, means=means, when="future") for word, means in
            (("कल", "tomorrow"), ("kal", "tomorrow"), ("परसों", "day_after_tomorrow")) if word in words]  # fmt: skip
    slot = "evening" if "शाम" in words or "shaam" in words else None
    HEARD[words.strip()] = Form(wants=["delivery"], days=days[-1:], slot=slot, language="hi")
    answer = phone.say(words)
    assert day in answer if day else "दिसंबर" not in answer and "दिन" in answer


def test_who_hangs_up_at_the_last_question_is_done_and_gets_no_reminder(phone):
    book(phone)
    assert phone.status == "done" and chat.customer_is_silent(phone.chat) == []
    tell(phone.chat, "हाँ")  # later, in the chat
    assert phone.status == "done"  # this yes does not ask for the helpdesk


@pytest.mark.parametrize("words", ["मुझे कॉल मत करो", "मेरा पता गलत है", "किसी आदमी से मिलाओ"])
def test_we_hang_up_whenever_the_talk_is_over(phone, words):
    phone.say(words)
    assert phone.hangs_up


def test_a_no_asks_for_the_day_again(phone):
    phone.say("कल शाम को।")
    assert "कोई बात नहीं। तो आपको कौन सा दिन" in phone.say("नहीं।")
    assert "सुबह" in phone.say("सुबह।")
    phone.say("हाँ।")
    assert phone.booked == ["2026-12-22 morning"]


@pytest.mark.parametrize("words", ["मेरा पता गलत है।", "पता गलत है परसों शाम को लाओ।"])
def test_an_address_goes_to_the_chat_and_books_nothing(phone, words):
    answer = phone.say(words)
    assert "पता" in answer and "चैट" in answer and answer.endswith("नमस्ते!")
    assert "Gandhi" not in answer and "400013" not in answer
    assert phone.say("हाँ।") == "" and phone.hangs_up  # the call is over
    assert phone.booked == [] and phone.state.status == "desk"


@pytest.mark.parametrize("words", ["वापस ले जाओ।", "ऑनलाइन पेमेंट कर दूँ।", "किसी आदमी से मिलाओ।"])
def test_everything_else_goes_to_the_desk(phone, words):
    assert phone.say(words).endswith("नमस्ते!")
    phone.say("हाँ।")
    timeline = phone.tms.parcels["DLV1"]["timeline"]
    assert [line["event"] for line in timeline] == ["DELIVERY_FAILED"] and phone.state.status == "desk"


def test_after_the_call_the_chat_can_do_everything_again(phone):
    phone.say("मेरा पता गलत है।")
    answer = tell(phone.chat, "कल शाम को")[0]
    assert "पूरा पता भेजें" in answer  # the address is still missing, and in the chat we ask for it
    assert not phone.state.on_call


@pytest.mark.parametrize("words", ["स्टॉप।", "मुझे मैसेज मत भेजो।", "मुझे कॉल मत करो।"])
def test_a_stop_counts_and_after_it_we_are_silent(phone, words):
    assert "न कॉल" in phone.say(words)
    assert phone.tms.parcels["DLV1"]["opted_out"] and phone.state.status == "stopped"
    assert phone.say("हैलो") == ""
    assert chat.begin_call(phone.chat) == ""  # and we never call again


def test_when_we_do_not_understand_there_are_no_numbers_to_press_and_then_the_desk(phone):
    answers = [phone.say("क्या बोल रहे हो।") for _ in range(3)]
    assert "दिन" in answers[0] and "दिन" in answers[1] and "चैट" in answers[2]
    assert len({phone.opening, *answers}) == 4  # a person does not repeat the same sentence
    assert not any("1." in answer or "लिखें" in answer for answer in answers)


def test_an_answer_that_was_never_played_comes_again_and_nothing_counts_twice(phone):
    first = phone.say("कल शाम को।", until="अच्छा")
    assert phone.ask() == first
    again = phone.say("हाँ।")  # Bolna sends the old words again, with the yes behind them
    assert phone.booked == [] and "22 दिसंबर, शाम" in again  # they never heard the day, so we ask once more
    phone.say("हाँ।")
    assert phone.booked == ["2026-12-22 evening"]
    with Session() as session:
        said = session.scalars(select(Message.text).where(Message.who == "customer")).all()
    assert said == ["कल शाम को", "हाँ", "हाँ"]


def test_a_yes_before_our_question_is_no_yes(phone):
    phone.say("कल शाम को।", until="22 दिसंबर")  # they heard "Tuesday", and no date and no question
    answer = phone.say("हाँ हाँ।")
    assert "बात कट गई, फिर से बताइए" in answer and "22 दिसंबर, शाम" in answer and phone.booked == []
    phone.say("हाँ।")
    assert phone.booked == ["2026-12-22 evening"]


def test_a_yes_during_our_question_counts(phone):
    phone.say("कल शाम को।", until="रहेगा")
    phone.say("हाँ।")
    assert phone.booked == ["2026-12-22 evening"]


def test_who_cuts_in_with_a_new_day_gets_it(phone):
    phone.say("कल शाम को।", until="22 दिसंबर")
    assert "बुधवार, 23 दिसंबर, सुबह" in phone.say("नहीं नहीं, परसों सुबह।")


def test_hello_gets_the_question_again_without_an_ai(phone, monkeypatch):
    monkeypatch.setattr(HindiReader, "read", None)
    answer = phone.say("हैलो।")
    assert answer.startswith("जी, मैं सुन रही हूँ।") and "दिन" in answer


def test_after_a_minute_we_say_goodbye_but_a_yes_still_counts(phone, monkeypatch):
    phone.say("कल शाम को।")
    monkeypatch.setattr(voice, "LAST_ANSWER_AFTER", -1)
    assert phone.say("हाँ।").endswith("धन्यवाद, नमस्ते!") and phone.hangs_up
    assert phone.booked == ["2026-12-22 evening"] and phone.status == "done"


def test_after_a_minute_the_desk_goes_on(phone, monkeypatch):
    monkeypatch.setattr(voice, "LAST_ANSWER_AFTER", -1)
    assert phone.say("कल।") == "बाकी बात हमारी टीम आपसे चैट में करेगी। नमस्ते!"
    assert phone.state.status == "desk" and phone.booked == []


def test_the_call_cannot_bring_the_customer_over_the_goal(phone):
    assert cost.of_chat(phone.chat) + cost.CALL < cost.GOAL
    assert voice.LAST_ANSWER_AFTER + 20 <= cost.CALL_SECONDS  # time for our opening and for the goodbye
    script = Path(voice.__file__).with_name("static") / "call.js"
    assert f"{cost.CALL_SECONDS}_000" in script.read_text("utf-8")  # the page ends a call in the browser
    with Session.begin() as session:
        session.query(Event).delete()  # as if we had not called yet
        facts = {"model": "x", "sent": "x", "answer": "x", "ms": 1, "tokens_in": 400_000, "tokens_out": 0}
        session.add(AiRequest(conversation_id=phone.chat, provider="sarvam", **facts))
    assert cost.of_chat(phone.chat) + cost.CALL > cost.GOAL
    assert chat.begin_call(phone.chat) == ""


def test_there_is_only_one_call_for_each_chat(phone):
    assert chat.begin_call(phone.chat) == ""


def test_a_stopped_chat_is_not_called(tms, phone):  # noqa: F811
    talk, _ = chat.start_chat(accounts.client_for("own"), tms.client().get_ndr(tms.add_parcel("DLV2", language="hi")))
    tell(talk, "STOP")
    assert chat.begin_call(talk) == ""


def test_a_slow_tms_answers_later_in_writing(phone):
    phone.say("कल शाम को।")
    phone.tms.down = True
    assert "नोट कर लिया" in phone.say("हाँ।") and phone.booked == []
    phone.tms.down = False
    worker_after(minutes=1)
    assert phone.booked == ["2026-12-22 evening"] and not phone.state.on_call
    with Session() as session:
        last = session.scalars(select(Message.text).order_by(Message.id.desc())).first()
    assert "डिलीवरी: मंगलवार, 22 दिसंबर, शाम" in last  # the words of the chat


def test_we_do_not_keep_the_caller_waiting_for_a_slow_tms(phone, monkeypatch):
    seen = {}
    monkeypatch.setattr(voice, "customer_says", lambda *_, **more: seen.update(more) or ["ठीक है"])
    phone.say("हाँ।")
    assert seen["patience"] <= 5


def test_when_the_customer_hangs_up_we_go_on_in_writing(phone):
    phone.say("कल।")
    assert "इंतज़ार" in chat.customer_is_silent(phone.chat)[0]  # the reminder of the chat
    assert not phone.state.on_call


def test_a_pause_does_not_cut_the_sentence(phone, monkeypatch):
    monkeypatch.setattr(voice, "wait_for_more", lambda *_: 0.5)
    answers = {}
    first = [*phone.talk, {"role": "user", "content": "परसों।"}]
    early = threading.Thread(target=lambda: answers.update(early=phone.ask(first)))
    early.start()
    time.sleep(0.1)
    answers["late"] = phone.ask([*first, {"role": "user", "content": "शाम को।"}])
    early.join()
    assert answers["early"] == "" and "बुधवार, 23 दिसंबर, शाम" in answers["late"]


@pytest.mark.parametrize(
    "words, asked, seconds",
    [("हाँ जी", "confirm", 0.2), ("नहीं", "confirm", 0.2), ("कल शाम को", "day", 0.2), ("शाम", "slot", 0.2),
     ("मुझे मैसेज मत भेजो", "day", 0.2), ("हैलो", "day", 0.2), ("कल", "day", 0.8), ("मतलब ऐसा है", "day", 0.8),
     ("कल और", "day", 2.0), ("हम्म", "day", 2.0)],
)  # fmt: skip
def test_how_long_we_wait(words, asked, seconds):
    assert voice.wait_for_more(words, asked) == seconds
    assert voice.wait_for_more(words, asked, cut_in=True) == max(seconds, 1.2)  # who stops us may finish


def test_only_bolna_can_ask(phone, monkeypatch):
    body = {"messages": phone.talk}
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
        phone.web.headers.pop("authorization", None)
        assert phone.web.post("/voice/v1/chat/completions", json=body, headers=headers).status_code == 401
        assert phone.web.get("/voice/v1/models", headers=headers).status_code == 401
    monkeypatch.setattr(voice.settings, "voice_key", SecretStr(""))
    assert phone.web.get("/voice/v1/models", headers={"Authorization": "Bearer "}).status_code == 401


@pytest.mark.parametrize("system", ["chat=unknown", "nothing"])
def test_an_unknown_chat_is_refused(phone, system):
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": "हाँ"}]}
    assert phone.web.post("/voice/v1/chat/completions", json=body).status_code == 404
    assert phone.web.get("/voice/v1/models").json()["data"][0]["id"] == voice.MODEL


def test_without_a_key_the_app_has_no_voice(phone):
    assert not any("voice" in getattr(route, "path", "") for route in whole_app.routes)


def test_while_a_person_at_the_desk_writes_the_caller_hears_where_to_go(phone):
    chat.take_over(phone.chat)
    assert "चैट" in phone.say("कल शाम को।")
    assert phone.booked == []


def test_a_call_forgets_what_was_not_confirmed(phone):
    with Session.begin() as session:
        row = session.get_one(Conversation, phone.chat)
        session.query(Event).delete()  # as if we had not called yet
        row.state = State(asked="pincode", wish=Wish(address=Address(line1="5 MG Road")), misses=2).model_dump(
            mode="json"
        )
    assert "किस दिन" in chat.begin_call(phone.chat)
    assert phone.state.wish == Wish() and phone.state.misses == 0


def test_a_customer_who_writes_tamil_gets_tamil_in_the_chat_after_the_call(tms, phone):  # noqa: F811
    with Session.begin() as session:
        session.get_one(Conversation, phone.chat).lang = "ta"
    assert "किस समय" in phone.say("कल।")
    with Session() as session:
        assert session.get_one(Conversation, phone.chat).lang == "ta"


def test_a_note_from_the_chat_goes_along_with_the_call_but_is_not_read_out(phone):
    with Session.begin() as session:
        saved = session.get_one(Conversation, phone.chat)
        saved.state = saved.state | {"note": "leave it with the guard"}
    assert "मंगलवार, 22 दिसंबर, शाम" in phone.say("कल शाम को।")
    answer = phone.say("हाँ जी।")
    assert "हो गया" in answer and "guard" not in answer
    assert phone.booked == ["2026-12-22 evening: leave it with the guard"]


def test_a_note_that_is_spoken_on_the_call_does_not_disturb_the_booking(phone):
    assert "मंगलवार, 22 दिसंबर, शाम" in phone.say("कल शाम को गार्ड के पास छोड़ देना।")  # we do not take it, see state.py
    assert "हो गया" in phone.say("हाँ जी।")
    assert phone.booked == ["2026-12-22 evening"] and phone.state.note is None


@pytest.mark.parametrize("paid", [True, False])
@pytest.mark.parametrize("remark", [None, "Customer says not ordered"])
def test_whatever_they_want_there_is_a_sentence_for_the_ear(paid, remark):
    now, ndr = chat.now_ist(), {"brand": "Wakefit", "address": {"pincode": "400001"}, "courier_remark": remark}
    for want, answer, asked in itertools.product(get_args(Want), ("yes", "no", "none"), ("day", "slot", "confirm")):
        state = start_call(State(paid_online=paid), now).state
        state.asked = asked
        if asked != "day":
            state.wish = Wish(day=now.date() + timedelta(days=1), slot="evening")
        step = decide(state, Form(wants=[want], answer=answer), ndr, now)
        assert {text for text, _ in on_the_phone(step, Call(), hello=False).say} <= set(CALL), (want, answer, asked)


def test_the_sentences_for_the_ear():
    facts = {"brand": "Wakefit", "amount": 399, "slot": "evening", "slots": ["morning", "evening"]}
    facts["day"] = chat.now_ist().date()
    for key, said in [(key, said) for key in CALL for said in range(len(CALL[key]))]:
        text = say_on_call(key, said, **facts)
        assert len(text) <= 90 and not promises_money(text), key  # about 13 letters a second
        assert not any(word in text for word in ("लिखें", "STOP", "TEAM", "{")), key
        assert not any(
            letter.isascii() and letter.isalpha() for letter in text.replace("Dellivery", "").replace("Wakefit", "")
        ), key
