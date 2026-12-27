"""One chat, from the first message to the last. It connects reading, deciding, saving and answering.

What the customer decided, the writes for the TMS and our answer are stored before we rely on
them. So after a crash the worker can finish everything that was under way.
"""

import logging
import re
import secrets
import threading
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session as DbSession

from app import cost, notes, rules
from app.accounts import client_for
from app.brands import settings_of
from app.config import settings
from app.dates import delivery_times, find_slot, named_day, now_ist
from app.db import Session, utcnow
from app.decide import (
    after_saving,
    booking,
    decide,
    digits_of,
    no_answer,
    on_the_phone,
    pick,
    start,
    start_call,
    tms_is_late,
)
from app.form import ONLY_QUESTIONS, Address, Day, Form, Slot
from app.masking import detect_language, mask, restore
from app.models import AiRequest, Conversation, Event, Message, Ndr, OptOut, TmsWrite
from app.reader import ASKED_FOR, AiCall, Reader
from app.replies import promises_money, say, say_on_call
from app.state import BrandSettings, Call, State, Step, Wish
from app.tms import PATIENCE, TmsClient, TmsRejected, TmsUnavailable
from app.writes import is_late, queue_write, send_parcel

log = logging.getLogger("ndr")

REMIND_AFTER = timedelta(hours=1)  # one reminder, and after the same time again a person takes over
LONGEST_MESSAGE = 1000  # characters. Nobody types more in a chat, and it protects our AI budget

LANGUAGE_OF_CITY = {
    "Chennai": "ta", "Coimbatore": "ta", "Patna": "hi", "Lucknow": "hi", "Jaipur": "hi",
    "Delhi": "hinglish", "Mumbai": "hinglish", "Pune": "hinglish",
}  # fmt: skip

reader = Reader(settings.sarvam_api_key.get_secret_value(), settings.groq_api_key.get_secret_value())
_locks: dict[str, threading.Lock] = {}  # one for each chat
TEST_PARCEL = re.compile("DLVS[0-9A-F]{8}")  # the numbers of the parcels that the sandbox makes for us


def start_chat(
    client: TmsClient, ndr: dict, taken_in: Ndr | None = None, of_visitor: bool = False
) -> tuple[str, list[str]]:
    """Open a chat about a failed delivery. Returns its id and our first message.

    `taken_in` is given when we found the failed delivery ourselves. It is saved together with the chat,
    so if the database refuses it, because we already have it, this chat does not exist either. Only such a
    chat, and one that a visitor opens about an older parcel, uses the settings of the brand. The test
    endpoints always get the standard, see brands.py.
    """
    shipment = client.get_shipment(ndr["awb"]) if ndr.get("status") == "closed" else None
    with Session.begin() as session:
        brand = settings_of(session, ndr["brand"]) if taken_in or of_visitor else BrandSettings()
        chat = Conversation(
            id=secrets.token_urlsafe(12),
            account=client.account,
            awb=ndr["awb"],
            ndr=ndr,
            lang=_we_write(brand, _first_language(ndr)),
            state={},
            status="new",
        )
        session.add(chat)
        if taken_in:
            taken_in.conversation_id = chat.id
            session.add(taken_in)
        if _said_stop(session, chat):
            step = Step(State(stopped=True))
        else:
            step = start(ndr, now_ist(), shipment, brand)
        return chat.id, _answer(session, chat, step)


def customer_says(
    conversation_id: str, text: str, use_ai: bool = True, patience: float = PATIENCE, call: Call | None = None
) -> list[str]:
    """Handle one customer message from start to end. Returns our answer: one message, or none.

    `use_ai` is False when the visitors of our own page have used up the AI of the day. `patience` is how many
    seconds we wait for the TMS to accept a change, before we answer that we are still saving it.
    `call` is given when the message was spoken on the phone, see voice.py.
    """
    with _lock_of(conversation_id):  # one message at a time in each chat
        with Session.begin() as session:
            chat = session.get_one(Conversation, conversation_id)
            message = Message(conversation_id=chat.id, who="customer", text=text[:LONGEST_MESSAGE])
            session.add(message)
            chat.last_message_at = utcnow()
            if _said_stop(session, chat):
                chat.status = "stopped"  # they may have said it in a chat about another parcel
                return []
        try:
            return _handle(chat, message, use_ai, patience, call)
        except Exception:  # whatever went wrong, the customer still gets an answer
            log.exception("Chat %s has a problem. A person takes over.", conversation_id)
            with Session.begin() as session:
                chat = session.get_one(Conversation, conversation_id)
                state = State.model_validate(chat.state).model_copy(
                    update={"with_team": True, "on_call": call is not None}
                )
                return _answer(session, chat, Step(state, [("to_team", {})]))


def _handle(chat: Conversation, message: Message, use_ai: bool, patience: float, call: Call | None) -> list[str]:
    # The AI and the TMS can take seconds, so no database connection is kept open here.
    if call is None and chat.state["asked"] == "anything_else":
        chat.state = chat.state | {"asked": "nothing"}  # we asked it on the phone, and now they write
    state = State.model_validate(chat.state)
    hello = call is not None and rules.says_hello(message.text)
    no_calls = call is not None and rules.says_no_calls(message.text)
    if not state.person_writing:
        state, form, language = _understand(chat, message.text, use_ai and not hello, spoken=call is not None)
    elif rules.says_stop(message.text) or no_calls:  # a STOP always works
        form, language = Form(wants=["stop_messages"]), chat.lang
    else:
        return []  # the person at the desk reads it and answers
    state.on_call = call is not None
    if call:
        language = chat.lang  # the chat goes on in the language they write
        if call.cut_in:
            form.answer = "none"  # they had not heard our question, so a yes or a no does not answer it
        elif state.asked == "anything_else" and form.answer == "none" and not hello:
            form.answer = "yes"  # "What colour is it?" fits no field of the form, but it is a question
        if no_calls:
            form.wants.append("stop_messages")
    client = client_for(chat.account)
    step = decide(state, form, chat.ndr, now_ist(), _is_served(client, form))
    if call:
        step = on_the_phone(step, call, hello)
    theirs, language = language, _we_write(state.brand, language)
    if theirs != language and step.say and not state.told_languages:  # once, in their own language
        step.state.told_languages = True
        step.say.insert(0, ("only_languages", {"lang": theirs, "languages": state.brand.languages}))
    with Session.begin() as session:
        session.get_one(Conversation, chat.id).lang = language
        session.get_one(Message, message.id).form = form.model_dump(mode="json")
    return _carry_out(client, chat.id, step, f"{chat.id}-{message.id}", patience)


def _carry_out(
    client: TmsClient, conversation_id: str, step: Step, decision: str, patience: float = PATIENCE
) -> list[str]:
    """Save the decision, send its writes to the TMS, and answer with what really happened."""
    with Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        if step.state.stopped:  # our own list comes first, it must work even when the TMS is down
            session.merge(OptOut(account=chat.account, person=person_of(chat.ndr)))
        if not step.writes:
            return _answer(session, chat, step)
        writes = [
            queue_write(session, chat.awb, action, payload, decision, chat.account) for action, payload in step.writes
        ]
        # The parcel can have this booking already, from another chat and without our note. It is not booked again.
        if any(action == "reattempt" and write.payload != payload for write, (action, payload) in zip(writes, step.writes)):
            step.state.note_sent = False
        _remember(session, chat, step.state)
        chat.waiting_for = (chat.waiting_for or []) + [write.id for write in writes]

    send_parcel(client, chat.awb, patience)
    with Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        told = _tell_result(session, chat)
        if told is not None:
            return told
        # The TMS is slow. The worker goes on trying, and answers when it is done. Only after a STOP
        # there is no later answer, so that one is confirmed now.
        if step.state.stopped:
            chat.waiting_for = None
        return _answer(session, chat, Step(step.state, [("stopped" if step.state.stopped else "saved_waiting", {})]))


def _tell_result(session: DbSession, chat: Conversation) -> list[str] | None:
    """Answer once the TMS has replied to every write we wait for. None: it has not."""
    waiting = select(TmsWrite).where(TmsWrite.id.in_(chat.waiting_for)).order_by(TmsWrite.id)
    writes = session.scalars(waiting).all()
    if any(write.status == "pending" for write in writes):
        return None
    chat.waiting_for = None
    results = [(write.action, write.error) for write in writes]
    return _answer(session, chat, after_saving(State.model_validate(chat.state), results, now_ist()))


# What the background worker does


def tell_waiting_customers() -> None:
    """Send the answers that had to wait for a slow TMS. If it takes too long, the desk hears about it."""
    with Session() as session:
        waiting = session.scalars(select(Conversation.id).where(Conversation.waiting_for.is_not(None))).all()
    for conversation_id in waiting:
        lock = _lock_of(conversation_id)
        if lock.acquire(blocking=False):  # if a web request holds it, that request answers
            try:
                with Session.begin() as session:
                    chat = session.get_one(Conversation, conversation_id)
                    chat.state = chat.state | {"on_call": False}  # a late answer is written, the call is over
                    if chat.waiting_for and _tell_result(session, chat) is None:
                        _call_desk_if_late(session, chat)
            finally:
                lock.release()


def _call_desk_if_late(session: DbSession, chat: Conversation) -> None:
    """After half an hour without an answer from the TMS. The worker goes on trying."""
    state = State.model_validate(chat.state)
    waiting = select(TmsWrite).where(TmsWrite.id.in_(chat.waiting_for), TmsWrite.status == "pending")
    if not state.tms_late and any(is_late(write) for write in session.scalars(waiting)):  # only once
        _answer(session, chat, tms_is_late(state))


def follow_up_silent_customers() -> None:
    """One reminder when a customer does not answer. After that the desk takes over. We do not spam."""
    silent_since = utcnow() - REMIND_AFTER
    silent = select(Conversation.id).where(
        Conversation.status == "open",
        Conversation.waiting_for.is_(None),
        Conversation.last_message_at < silent_since,
    )
    with Session() as session:
        silent_chats = session.scalars(silent).all()
    for conversation_id in silent_chats:
        customer_is_silent(conversation_id, silent_since)


def customer_is_silent(conversation_id: str, since: datetime | None = None) -> list[str]:
    with _lock_of(conversation_id), Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        if since and chat.last_message_at > since:
            return []  # they answered while we waited for the lock
        if chat.status != "open":
            return []
        state = State.model_validate(chat.state).model_copy(update={"on_call": False})  # we write, we do not speak
        return _answer(session, chat, no_answer(state, now_ist()))


# The phone call


def begin_call(conversation_id: str) -> str:
    """Returns the first sentence of the call, or an empty text if this customer must not be called.

    There is one call for each chat, and none if it could bring the cost of this customer over our goal.
    """
    too_dear = cost.of_chat(conversation_id) + cost.CALL > cost.GOAL
    with _lock_of(conversation_id), Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        called = session.scalars(select(Event.detail).where(Event.awb == chat.awb, Event.kind == "called"))
        if chat.status != "open" or too_dear or {"conversation": chat.id} in called:
            return ""
        session.add(Event(awb=chat.awb, kind="called", detail={"conversation": chat.id}))
        return "".join(_answer(session, chat, start_call(State.model_validate(chat.state), now_ist())))


# When a person at the desk writes


def take_over(conversation_id: str) -> None:
    """From now on the agent is silent, until hand_back. A STOP and the TMS queue still work."""
    with _lock_of(conversation_id), Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        state = State.model_validate(chat.state)
        state.person_writing = True
        _remember(session, chat, state)


def hand_back(conversation_id: str) -> None:
    """The agent answers again.

    It forgets its last question and everything that was not confirmed. Otherwise a "yes" to
    something the person wrote could book what the agent had offered before.
    """
    with _lock_of(conversation_id), Session.begin() as session:
        chat = session.get_one(Conversation, conversation_id)
        state = State.model_validate(chat.state)
        if not state.person_writing:
            return  # a second click on the button
        state.person_writing = state.with_team = state.closed = False
        state.asked, state.choices, state.wish, state.misses = "nothing", [], Wish(), 0
        chat.last_message_at = utcnow()  # the hour until the reminder starts now
        _remember(session, chat, state)


def desk_says(conversation_id: str, text: str) -> str:
    """Send what the person wrote. Returns "sent", or why it was not sent."""
    with _lock_of(conversation_id), Session.begin() as session:
        return _send_as_desk(session, session.get_one(Conversation, conversation_id), text)


def desk_books(conversation_id: str, day: date, slot: Slot) -> str:
    """The person books a delivery, or corrects a wrong one. Returns what happened, as one word.

    It goes to the TMS on the same way as a yes from the customer, with a key of its own. So the timeline
    shows both bookings, and the agent knows the new day when it gets the chat back.
    """
    with _lock_of(conversation_id):
        with Session.begin() as session:
            chat = session.get_one(Conversation, conversation_id)
            if problem := _desk_must_wait(session, chat):
                return problem
        state = State.model_validate(chat.state)
        if state.booked == (day, slot):
            return "same"
        if (day, slot) not in delivery_times(now_ist()):
            return "passed"
        try:
            client = client_for(chat.account)
        except NoResultFound:
            return "no_key"  # we delete the key of a tester after some days, see accounts.py
        state.saving = (state.saving or Wish()).model_copy(update={"day": day, "slot": slot, "send_back": False})
        _carry_out(client, chat.id, Step(state, writes=[booking(state, day, slot)]), decision=f"desk-{secrets.token_hex(4)}")

        with Session.begin() as session:  # the customer hears about it only after the TMS has accepted it
            chat = session.get_one(Conversation, conversation_id)
            if State.model_validate(chat.state).booked != (day, slot):
                return "slow" if chat.waiting_for else "refused"
            sent = _send_as_desk(session, chat, say("already", chat.lang, day=day, slot=slot))
            return "booked" if sent == "sent" else sent


def _send_as_desk(session: DbSession, chat: Conversation, text: str) -> str:
    """The only place that writes to a customer as the desk. The rules are the same as for the agent."""
    if problem := _desk_must_wait(session, chat):
        return problem
    if not text.strip():
        return "empty"
    if promises_money(text):
        return "money"
    session.add(Message(conversation_id=chat.id, who="desk", text=text.strip()[:LONGEST_MESSAGE]))
    chat.last_message_at = utcnow()
    return "sent"


def _desk_must_wait(session: DbSession, chat: Conversation) -> str | None:
    if _said_stop(session, chat):
        chat.status = "stopped"  # they may have said it in a chat about another parcel
        return "stopped"
    return None if chat.status == "person" else "not_yours"  # two people must not write at once, and one is the agent


# Reading


def _understand(chat: Conversation, text: str, use_ai: bool, spoken: bool) -> tuple[State, Form, str]:
    """What the message means, and the language to answer in. Numbers and simple words need no AI."""
    state = State.model_validate(chat.state)
    language = detect_language(text)
    if language == "other":
        wants = ["stop_messages"] if rules.says_stop(text) else []  # a STOP counts in every language
        return state, Form(language="other", wants=wants), chat.lang
    answer_in = language or chat.lang

    number = rules.number_in(text)
    if number and number <= len(state.choices):
        return *pick(state, number), answer_in
    form = rules.read_simple(text, state.asked)
    if form:
        return state, form, answer_in

    masked, form = mask(text), None
    can_be_read = re.search(r"\w", re.sub(r"\[UNKNOWN\d+\]", "", masked.text))
    if use_ai and (can_be_read or state.asked in ASKED_FOR):  # if every word is hidden, the AI could only guess
        form, calls = reader.read(masked.text, state.asked, language)
        _log_ai(chat, calls)
    if form is None or form == Form(language=form.language):  # no AI, or it found nothing
        rough = rules.read_roughly(text, masked)
        if form:
            rough.language = form.language
            # "Ok, let me ask my wife first" starts like a yes, but the AI saw that it is none
            if rough.answer == "yes":
                rough.answer = "none"
        form = rough
    form.days = _with_real_words(form.days, masked.hidden)
    if use_ai and not spoken and (for_note := notes.text_for_note(masked, form)):  # a call has no notes, see state.py
        pieces, calls = reader.find_note(for_note)
        _log_ai(chat, calls)
        form.note, form.note_left_out = notes.note_from(pieces, for_note)
        _not_more_than_a_note(form, text, for_note, state)
    _correct(form, text, state)
    for part, value in form.address.model_dump(exclude_none=True).items():
        setattr(form.address, part, restore(value, masked.hidden))
    if "new_address" in form.wants and state.wish.address and state.wish.address.line1:
        form.address.line1 = rules.corrected_number(state.wish.address.line1, text) or form.address.line1
    if form.language == "other" and (language in ("en", "hinglish", "ta") or not can_be_read):
        form.language = language or "en"  # our word lists know these better than the AI
    if form.language == "ta" and language is None:
        answer_in = "ta"  # Tamil in Latin letters, with words that are not on our list
    return state, form, answer_in


def _log_ai(chat: Conversation, calls: list[AiCall]) -> None:
    with Session.begin() as session:
        session.add_all(AiRequest(conversation_id=chat.id, **vars(call)) for call in calls)


def _with_real_words(days: list[Day], hidden: dict[str, str]) -> list[Day]:
    """The AI saw "[UNKNOWN1] ko" and can only guess which day that is. We know the real word, so we look it up.

    If our word table does not know it either, it is no day for us, and we ask for one.
    """
    known = []
    for day in days:
        word = restore(day.word, hidden)
        if word == day.word or re.search(r"\d", re.sub(r"\[\w+\]", "", day.word)):
            known.append(day)  # nothing is hidden, or the number is not: "25 [UNKNOWN1]"
            continue
        if day.means == "date" and not named_day(word):
            word += " date"  # "अट्ठाईस" is only a number, but the AI says that it is a date: the 28th
        if means := named_day(word):
            known.append(Day(word=word, means=means, when=day.when))
    return known


def _not_more_than_a_note(form: Form, text: str, for_note: str, state: State) -> None:
    """The first question knows no notes, so it can take their words for something else."""
    # "Call me before coming" needs no person. "Yes, call my brother on 98..." does, but the yes is saved first.
    yes_and_more = form.note_left_out and form.answer == "yes" and state.asked == "confirm"
    if "person" in form.wants and (form.note or yes_and_more) and not rules.asks_for_person(text):
        form.wants.remove("person")
    if form.note and form.address.landmark and form.address.landmark not in for_note:  # "keep it near the door" is no new address
        form.address.landmark = None
        if form.address == Address():
            form.wants = [want for want in form.wants if want != "new_address"]


def _correct(form: Form, text: str, state: State) -> None:
    """Mistakes that the AI really made in our tests, and that would save something wrong."""
    if away := list(rules.AWAY_UNTIL.finditer(text)):  # "kal tak ghar nahi hu, uske baad lao" is not tomorrow
        rest = text[away[-1].end() :]
        form.days = [day for day in form.days if day.word in rest and day.means != "later"]
        form.slot = (find_slot(rest) or [None])[0]
    if not any(day.is_wanted for day in form.days):
        # "फ़ोन बंद था। कल शाम को भेज दीजिए": the AI can take कल for yesterday, but the second part alone is clear.
        parts = [rules.read_simple(part, state.asked) for part in re.split(r"[.,!?।\n]", text)]
        clear = next((simple for simple in parts if simple and simple.days), None)
        if clear:
            form.days, form.slot = clear.days, clear.slot or form.slot
    if form.slot is None and state.asked in ("slot", "confirm", "change"):  # "nobody came! around 3 pm please"
        form.slot = (find_slot(text) or [None])[0]
    # "Cash nahi hai, upi se kar du?": the AI can take the "nahi" for a no to online payment. If it names both
    # ways and our word lists cannot tell either, we offer online, and the customer still has to say yes.
    way = rules.way_to_pay(text) or ("pay_online" if {"pay_online", "pay_cash"} <= set(form.wants) else None)
    if way:
        form.wants = [want for want in form.wants if want not in ("pay_online", "pay_cash")] + [way]
    # An opt-out cannot be undone. So when the customer is only angry, or wants a delivery but no phone calls, or says
    # "stop the return", the message itself must ask for no more messages.
    unlikely = form.manner == "abusive" or "delivery" in form.wants or rules.mentions(text, "stop_the_return")
    if "stop_messages" in form.wants and unlikely and not rules.says_stop(text):
        form.wants.remove("stop_messages")
    if rules.swears(text):
        form.manner = "abusive"
    # "Unsubscribe me", or a STOP after an insult: the AI can miss it. If it found something else instead, as in "drop it
    # at the last stop", the word can mean something else.
    place_or_time = form.days or form.slot or form.address != Address()
    missed = not place_or_time and (form.manner != "normal" or not set(form.wants) - {"person"})
    if missed and "stop_messages" not in form.wants and rules.says_stop(text):
        form.wants.append("stop_messages")
    if rules.mentions(text, "already_paid"):
        form.wants.append("already_paid")
    if "return" not in form.wants and rules.mentions(text, "parcel_details"):
        form.wants.append("parcel_details")
    no_wish = not place_or_time and not form.note and not set(form.wants) - ONLY_QUESTIONS
    if (form.manner == "off_topic" or no_wish) and rules.mentions(text, "person"):
        form.wants.append("person")
    # "Haan chahiye" (yes, I want it) and "yes, my brother ordered it" are no yes to "Shall we send it back?". A return
    # cannot be undone, so whoever writes more than a simple yes must also say that the parcel can go. If not, we ask once
    # more. Only after "yes, and no more messages" we cannot ask again.
    says_so = "return" in form.wants or set(form.wants) == {"stop_messages"}
    if state.asked == "confirm_return" and form.answer == "yes" and not says_so:
        form.answer, form.manner = "none", "normal"


def _is_served(client: TmsClient, form: Form) -> bool | None:
    """Does the TMS deliver to the new pincode? None: there is no full pincode, or the TMS did not answer."""
    pincode = digits_of(form.address.pincode or "")
    if len(pincode) != 6:
        return None
    try:
        return client.check_pincode(pincode)["serviceable"]
    except TmsRejected:
        return False
    except TmsUnavailable:
        return None  # the TMS checks it once more when we save the address


# Answering


def _answer(session: DbSession, chat: Conversation, step: Step) -> list[str]:
    """Save the state together with our answer. This is the only place that writes to a customer as the agent."""
    if not step.state.stopped and _said_stop(session, chat):  # they said it in a chat about another parcel
        step = Step(step.state.model_copy(update={"stopped": True}))
    if step.state.person_writing and not step.state.stopped:
        step.say = []  # for example when the TMS accepts a change late
    lines = []
    for text, facts in step.say:
        facts = {"brand": chat.ndr["brand"], "amount": chat.ndr["cod_amount"]} | facts
        if step.state.on_call:
            lines.append(say_on_call(text, step.state.spoken.count(text), **facts))
            step.state.spoken.append(text)
            continue
        number = f"{facts.pop('number')}. " if "number" in facts else ""
        lines.append(number + say(text, facts.pop("lang", chat.lang), step.state.brand.tone, **facts))
    answer = "\n".join(lines)
    if promises_money(answer):  # our own texts never do, but we repeat the customer's address
        log.error("Blocked an answer in chat %s", chat.id)
        step.state.with_team = True
        answer = say_on_call("to_team") if step.state.on_call else say("to_team", chat.lang)

    _remember(session, chat, step.state)
    if not answer:
        return []
    session.add(Message(conversation_id=chat.id, who="agent", text=answer))
    chat.last_message_at = utcnow()
    return [answer]


def _remember(session: DbSession, chat: Conversation, state: State) -> None:
    chat.state = state.model_dump(mode="json")
    if chat.status != state.status:
        chat.status = state.status
        session.add(Event(awb=chat.awb, kind=f"chat_{state.status}", detail={"conversation": chat.id}))


def _first_language(ndr: dict) -> str:
    """The language of our first message. After that we use the customer's."""
    preferred = ndr["customer"].get("preferred_language")
    if preferred in ("en", "hi", "hinglish", "ta"):
        return preferred
    return LANGUAGE_OF_CITY.get(ndr["address"]["city"], "en")


def _we_write(brand: BrandSettings, lang: str) -> str:
    """The language if the brand uses it, or the nearest one. We still read all of them."""
    nearest = {"hi": "hinglish", "hinglish": "hi"}.get(lang)  # one language in two scripts
    return next(one for one in (lang, nearest, "en", *brand.languages) if one in brand.languages)


def person_of(ndr: dict) -> str:
    """STOP counts for the phone number, so it covers every parcel of this person.

    Test parcels made in the sandbox all share one phone number, so there it counts for the parcel.
    """
    return ndr["awb"] if TEST_PARCEL.fullmatch(ndr["awb"]) else ndr["customer"]["phone"]


def _said_stop(session: DbSession, chat: Conversation) -> bool:
    return session.get(OptOut, (chat.account, person_of(chat.ndr))) is not None


def _lock_of(conversation_id: str) -> threading.Lock:
    return _locks.setdefault(conversation_id, threading.Lock())
