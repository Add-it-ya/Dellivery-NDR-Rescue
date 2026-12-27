"""Decides what to do with one customer message.

Nothing here talks to the TMS, the database or an AI. `decide` takes what we know and what the
customer said, and returns what to say and what to save. So every rule can be tested on its own.

The idea: put what the customer told us into the wish, then ask for the first thing that is still
missing. When nothing is missing, show the whole wish. Only a yes to that is saved in the TMS.
"""

from datetime import date, datetime

from app.dates import allowed_days, open_slots, plan_delivery
from app.form import ONLY_QUESTIONS, Address, Asked, Day, Form
from app.masking import has_landmark
from app.notes import LONGEST_NOTE
from app.questions import ask, ask_with_numbers, may_ask, next_question, saved_so_far, summary
from app.replies import promises_money
from app.state import BrandSettings, Call, Say, State, Step, Wish, Write

NOT_ORDERED = "Customer says not ordered"  # a remark of the courier
MAX_MISSES = 3  # the third time we get nowhere, or get a pincode we cannot use, a person takes over

# The first 3 digits of a pincode name the area. These are the client's ten cities.
CITIES = {
    "400": "Mumbai", "110": "Delhi", "560": "Bengaluru", "302": "Jaipur", "411": "Pune",
    "641": "Coimbatore", "226": "Lucknow", "500": "Hyderabad", "600": "Chennai", "800": "Patna",
}  # fmt: skip

# The first message for each reason, and the question in it.
OPENINGS: dict[str, tuple[str, Asked]] = {
    "CUSTOMER_NOT_REACHABLE": ("open_day_missed", "day"),
    "FUTURE_DELIVERY_REQUESTED": ("open_day_later", "day"),
    "ADDRESS_ISSUE": ("open_address", "address"),
    "CUSTOMER_REFUSED": ("open_refused", "deliver_or_return"),
    "COD_NOT_READY": ("open_cash", "payment"),
}


def start(ndr: dict, now: datetime, shipment: dict | None = None, brand: BrandSettings = BrandSettings()) -> Step:
    """The first message depends on why the delivery failed.

    `shipment` is the parcel in the TMS. We only need it if the TMS calls this failed delivery closed.
    """
    reason, old = ndr["reason_code"], ndr["address"]
    state = State(brand=brand, paid_online=ndr["payment_mode"] != "COD")
    if shipment:
        state.returned = shipment["status"] == "RTO_CONFIRMED"
        if shipment["next_attempt"]:
            state.booked = (date.fromisoformat(shipment["next_attempt"]["date"]), shipment["next_attempt"]["slot"])
        if state.returned or state.booked:
            return Step(state, saved_so_far(state) + [("stop_hint", {})])
    if reason not in OPENINGS:
        return Step(state, [("status", {})] + ask(state, "day", now))
    text, state.asked = OPENINGS[reason]
    if reason == "ADDRESS_ISSUE":
        state.wish.address = Address()
    if not may_ask(state, state.asked):
        question = _left_to_desk(state) or ask(state, "day", now)
        return Step(state, [("hello", {}), ("status", {})] + question + [("stop_hint", {})])
    # The courier's remark can tell us which part is wrong. Then we keep the other parts, so the
    # customer does not have to type them again.
    whose = []
    match reason, ndr.get("courier_remark"):
        case "ADDRESS_ISSUE", "Pincode mismatch":
            text, state.asked, state.landmark_asked = "open_address_pincode", "pincode", True
            state.wish.address = Address(line1=old["line1"])
        case "ADDRESS_ISSUE", "Address incomplete, house number missing":
            text = "open_address_house"
            state.wish.address = Address(city=old["city"], pincode=old["pincode"])
        case "ADDRESS_ISSUE", "Could not locate, landmark needed":
            text, state.asked = "open_address_landmark", "landmark"
            state.wish.address = Address(line1=old["line1"], city=old["city"], pincode=old["pincode"])
        case "CUSTOMER_REFUSED", remark if remark == NOT_ORDERED:
            text, whose = "open_not_ordered", _whose_parcel(ndr)
    return Step(state, [(text, {})] + whose + [("stop_hint", {})])


def decide(state: State, form: Form, ndr: dict, now: datetime, served: bool | None = None) -> Step:
    """`form` is what the message means. `served` tells if the TMS delivers to the pincode in it."""
    before, state = state, state.model_copy(deep=True)
    if "stop_messages" in form.wants:
        return _stop(state, form, now)
    if "person" in form.wants:
        return _to_team(state, "helpdesk" if state.asked == "anything_else" else "to_team")
    if "already_paid" in form.wants and not state.paid_online:
        return _to_team(state, "to_team")  # the TMS still wants cash, and nobody may ask for the money twice
    if form.language == "other":
        return _to_team(state, "other_language" if len(state.brand.languages) == 4 else "to_team")
    if form.manner == "abusive" and form.answer != "yes" and not _wants_something(form) and not _info(state, form, ndr):
        return _close(state)

    fits = _take_answer(state, form.answer)
    notes = _take_wishes(state, form, ndr, now, served)
    notes += _take_note(state, form)
    only_a_note = state.wish == before.wish  # or nothing new at all
    changed = not only_a_note or state.note != before.note
    if state.returned and (changed or "delivery" in form.wants):
        return _to_team(state, "to_team")  # the parcel is on its way back, and only a person can stop that
    if state.paid_online and "pay_cash" in form.wants:
        return _to_team(state, "to_team")  # the TMS cannot switch back to cash

    if before.asked == "anything_else" and not changed:
        return _anything_else(state, form, now)
    say = _info(state, form, ndr)
    if left := _left_to_desk(state):
        return Step(state, say + (left if not before.with_team else []))
    say += notes
    if state.bad_pincodes > before.bad_pincodes and state.bad_pincodes >= MAX_MISSES:
        return Step(state, say + _to_team(state, "to_team").say)
    if before.asked == "pincode" and before.not_served and form.answer == "no" and not changed:
        return _to_team(state, "to_team")  # there is no other address, so the agent cannot help
    if before.asked in ("confirm", "confirm_return") and only_a_note and "money_off" not in form.wants:
        if form.answer == "yes":  # "yes, and leave it at the door": they need not read their own words before we save
            return _save(state, now)
        # "No, I mean Saturday", when we said Saturday, is not a no. Then we ask once more. The same for a return: the AI
        # fills in the same form for "no, it is not mine, return it" and "no, don't return it", and a return is final.
        same_again = form.slot or any(day.is_wanted for day in form.days) or "return" in form.wants
        if form.answer == "no" and not same_again and not form.note and state.misses + 1 < MAX_MISSES:
            state.misses += 1
            say += [("no_problem", {})] if state.on_call else []
            return Step(state, say + ask(state, "change", now))

    question = next_question(state)
    # The TMS takes a note only together with a booking, and booking the same time twice would send the courier twice.
    if question == "nothing" and _note_needs_a_person(state):
        return _to_team(state, "to_team")
    if state.note != before.note and question != "confirm":  # otherwise it is in the summary
        say.append(("line_note", {"note": state.note}))
    told = "parcel_details" in form.wants or ndr.get("courier_remark") == NOT_ORDERED
    if question == "confirm_return" != before.asked and not told:
        say += _whose_parcel(ndr)  # the last chance to notice that somebody at home wants it
    if before.asked == "day" and form.answer == "no" and not changed:
        question = "deliver_or_return"  # no day suits them, so maybe they do not want the parcel
        if not may_ask(state, question):
            return _to_team(state, "to_team")
    if (fits or _wants_something(form)) and (changed or question != before.asked):
        state.misses, state.with_team, state.closed = 0, False, False
        return Step(state, say + ask(state, question, now))
    return _no_progress(state, form, say, now)


def pick(state: State, number: int) -> tuple[State, Form]:
    """The customer typed a number from our list. Returns what they would have said in words."""
    state = state.model_copy(deep=True)
    choice = state.choices[number - 1]
    if choice in ("yes", "no"):
        return state, Form(answer=choice)
    if choice == "other_day":
        state.wish.day, state.wish.other_day = state.wish.other_day, None
        return state, Form(answer="yes")
    if " " in choice:  # a day and a time, for example "2026-12-25 morning"
        day, slot = choice.split()
        return state, Form(days=[_as_day(date.fromisoformat(day))], slot=slot)
    return state, Form(wants=[choice])


def after_saving(state: State, results: list[tuple[str, str | None]], now: datetime) -> Step:
    """The TMS has answered. `results` has the action and the error of each write.

    We say "done" only if the TMS accepted everything.
    """
    state = state.model_copy(deep=True)
    wish, state.saving, state.tms_late = state.saving or Wish(), None, False
    errors = [error for _, error in results if error]

    if errors and state.stopped:
        return Step(state, [("stopped", {})])  # for us a STOP counts even if the TMS did not save it
    if "OPTED_OUT" in errors:
        state.stopped = True  # the TMS knows of a STOP that we did not know, so we say nothing
        return Step(state)
    if len(results) == 1 and errors in (["NOT_SERVICEABLE"], ["BAD_PINCODE"]):
        note = ("not_served", {"pincode": wish.address.pincode})
        wish.address.pincode, state.wish = None, wish
        state.not_served, state.bad_pincodes = True, state.bad_pincodes + 1
        if state.bad_pincodes >= MAX_MISSES:
            return Step(state, [note] + _to_team(state, "to_team").say)
        return Step(state, [note] + ask(state, "pincode", now))
    if errors:
        return _to_team(state, "to_team")

    say = []
    if wish.send_back:
        state.returned = True
        say.append(("returned", {}))
    elif wish != Wish():
        say += [("done", {})] + summary(wish, state.note_to_show)
    if wish.pay_online:
        state.paid_online = True
        say.append(("link_comes", {}))
    if wish.day:
        state.booked, state.returned = (wish.day, wish.slot), False  # the desk can book again after a return
        if not state.paid_online:
            say.append(("keep_cash", {}))
    if state.stopped:
        return Step(state, say + [("stopped", {})])
    question = next_question(state)
    if question == "nothing" and _note_needs_a_person(state):
        return Step(state, say + _to_team(state, "to_team").say)
    if state.on_call and question == "nothing":
        question = "nothing" if state.last_answer else "anything_else"
    return Step(state, say + ask(state, question, now))


def tms_is_late(state: State) -> Step:
    """The TMS has not answered for half an hour. The chat goes to the desk until it does, and we go on trying."""
    say = [] if state.with_team else [("to_team", {})]
    return Step(state.model_copy(update={"tms_late": True}), say)


def start_call(state: State, now: datetime) -> Step:
    """We phone the customer and ask for a new day. What they had not confirmed in the chat is forgotten."""
    state = state.model_copy(deep=True)
    state.on_call, state.spoken, state.wish, state.misses = True, [], Wish(), 0
    return Step(state, [("open_call", {})] + ask(state, "day", now))


def on_the_phone(step: Step, call: Call, hello: bool) -> Step:
    """The same decision as in the chat, but nobody can read our question again, and every half minute costs money."""
    step.state.last_answer = call.time_is_up
    if call.time_is_up and step.state.asked == "anything_else":
        step.state.asked = "nothing"  # the day is booked, so nobody has to go on
        return Step(step.state, [("bye", {})])
    if call.time_is_up and step.state.asked != "nothing":  # after a yes there is no open question
        return _to_team(step.state, "out_of_time")
    why = "cut_off" if call.cut_in else "here" if hello else "unclear"
    return Step(
        step.state, [(why, {}) if text == "unclear" else (text, facts) for text, facts in step.say], step.writes
    )


def no_answer(state: State, now: datetime) -> Step:
    """The customer is silent. One reminder, and the second time the desk takes over without a message."""
    state = state.model_copy(deep=True)
    if state.reminded:
        state.with_team = True
        return Step(state)
    state.reminded = True
    return Step(state, [("reminder", {})] + ask(state, state.asked, now))


# What the message tells us


def _wants_something(form: Form) -> bool:
    return bool(form.days or form.slot or form.note or form.address != Address() or set(form.wants) - ONLY_QUESTIONS)


def _info(state: State, form: Form, ndr: dict) -> list[Say]:
    """Answers to questions that change nothing."""
    say = []
    if "who_are_you" in form.wants:
        say.append(("bot", {}))
    if "parcel_status" in form.wants:
        say += saved_so_far(state) or [("status", {})]
    if "parcel_details" in form.wants:
        say += _whose_parcel(ndr)
    if "money_off" in form.wants:
        say.append(("no_money_off", {}))
    return say


def _whose_parcel(ndr: dict) -> list[Say]:
    """The first name on the parcel and what is inside, so that a family can find out who ordered it."""
    name = ndr.get("customer", {}).get("name", "").split()
    items = ", ".join(item["name"] for item in ndr.get("items") or [])
    if not name or not items or promises_money(items):  # "Sugar Free Gum" must not look like a promise
        return []
    return [("parcel_is", {"name": name[0], "items": items})]


def _take_answer(state: State, answer: str) -> bool:
    """Use a plain yes or no. Returns False if it does not answer our question."""
    wish = state.wish
    match state.asked, answer:
        case "deliver_or_return", "no":
            wish.send_back = True
        case "confirm_return", "no":
            wish.send_back = False
        case "payment", "yes":
            wish.pay_online = True
        case "confirm", "no" if wish == Wish(pay_online=True):
            wish.pay_online = False
        case ("deliver_or_return", "yes") | ("payment", "no") | ("day", "no") | ("change", "yes"):
            pass  # an answer, but nothing to remember. A yes after a no saves nothing, we show the wish again
        case "landmark", _:
            pass  # we ask for a landmark only once, and then go on without it
        case "nothing", "yes" | "no":
            return not state.with_team
        case _:
            return False
    return True


def _take_wishes(state: State, form: Form, ndr: dict, now: datetime, served: bool | None) -> list[Say]:
    """Put the message into the wish. Returns what the customer should know about it."""
    wish, notes = state.wish, []
    if "return" in form.wants and "delivery" not in form.wants:
        wish.send_back = not state.returned
        return notes

    days = [day for day in form.days if day.is_wanted]
    if days or form.slot or "delivery" in form.wants:
        wish.send_back = False
    if days or form.slot:
        notes += _take_day(state, days, form.slot, now)

    if "same_address" in form.wants:
        wish.address = None
    parts = form.address.model_dump(exclude_none=True)
    if parts or "new_address" in form.wants:
        pincode = parts.pop("pincode", None)
        if _is_only_a_house(wish.address) and "line1" in parts and not digits_of(parts["line1"]):
            parts["line1"] = f"{wish.address.line1}, {parts['line1']}"  # "flat 803", and then the street
        wish.address = (wish.address or Address()).model_copy(update=parts)
        if has_landmark(wish.address.line1 or ""):  # "durga mandir ratu road", without a word like "near"
            state.landmark_asked = True
        if pincode:
            notes += _take_pincode(wish.address, pincode, ndr["address"], served)
            state.not_served = served is False
            state.bad_pincodes += wish.address.pincode is None

    if "pay_online" in form.wants and state.paid_online:
        notes.append(("link_comes", {}))
    elif "pay_online" in form.wants:
        wish.pay_online = True
    if "pay_cash" in form.wants:
        wish.pay_online = False
    return notes


def _take_note(state: State, form: Form) -> list[Say]:
    """A second note is added to the first one. After a no it takes its place."""
    if form.note and form.note not in (state.note or ""):
        first = None if form.answer == "no" or state.asked == "change" else state.note
        both = f"{first}, {form.note}" if first else form.note
        state.note, state.note_sent = both if len(both) <= LONGEST_NOTE else form.note, False
    state.note_left_out = form.note_left_out
    return [("note_left_out", {})] if form.note_left_out else []


def _note_needs_a_person(state: State) -> bool:
    """For when everything is booked. No other booking follows that could take the note to the courier."""
    return not state.returned and (state.note_left_out or state.note is not None and not state.note_sent)


def _take_day(state: State, days: list[Day], slot: str | None, now: datetime) -> list[Say]:
    """ "Evening" alone changes the time of the day we already talk about, and "Friday" alone the day."""
    wish = state.wish
    known_day, known_slot, other_day = wish.day, wish.slot, wish.other_day
    if state.booked and not wish.day:
        known_day, known_slot = state.booked[0], wish.slot or state.booked[1]
    if not days and known_day in allowed_days(now):
        plan = plan_delivery([_as_day(known_day)], slot or known_slot, now)
    else:
        plan = plan_delivery(days, slot or known_slot, now)
        other_day = plan.other_day
    wish.day, wish.slot, wish.other_day = plan.day, plan.slot, other_day
    if _is_booked(state, wish):
        wish.day = wish.slot = wish.other_day = None
    return [(plan.note, {})] if plan.note else []


def _is_booked(state: State, wish: Wish) -> bool:
    """The same day and time again must not become a second booking."""
    saving = (state.saving.day, state.saving.slot) if state.saving else None
    return wish.day is not None and (wish.day, wish.slot) in (state.booked, saving)


def _take_pincode(address: Address, typed: str, old: dict, served: bool | None) -> list[Say]:
    """A pincode is wrong very often, so nothing but a full one that the TMS serves gets through."""
    pincode = digits_of(typed)
    address.pincode = None
    if len(pincode) != 6:
        return [("bad_pincode", {"pincode": typed})]
    if served is False:
        return [("not_served", {"pincode": pincode})]
    address.pincode = pincode
    if pincode == old["pincode"]:
        address.city = old["city"]
        return []
    # A new pincode can mean a new city, so the old city does not count unless the pincode fits it.
    named_by_customer = address.city if address.city != old["city"] else None
    address.city = CITIES.get(pincode[:3], named_by_customer)
    if address.city in (None, old["city"]):
        return []
    return [("other_city", {"city": address.city, "old_city": old["city"]})]


# What we do


def _save(state: State, now: datetime) -> Step:
    """The customer said yes to the whole wish."""
    wish = Wish(send_back=True) if state.wish.send_back else state.wish
    # The yes may come a day later, and then the time we offered can be over.
    if wish.day and (wish.day not in allowed_days(now) or wish.slot not in open_slots(wish.day, now)):
        wish.day = wish.other_day = None
        return Step(state, [("passed", {})] + ask(state, "day", now))
    # From here on a second yes finds no open question, so it cannot save the wish twice.
    state.saving, state.wish = wish, Wish()
    state.asked, state.choices, state.misses = "nothing", [], 0
    return Step(state, writes=_writes(state, wish))


def booking(state: State, day: date, slot: str) -> Write:
    """A new delivery, with the note for the courier if there is one."""
    state.note_sent = True
    return "reattempt", {"date": day.isoformat(), "slot": slot} | ({"note": state.note} if state.note else {})


def _writes(state: State, wish: Wish) -> list[Write]:
    if wish.send_back:
        return [("rto", {"reason": "Customer confirmed the return in chat"})]
    writes = []
    if wish.address is not None:
        writes.append(("address", wish.address.model_dump(exclude_none=True)))
    if wish.pay_online:
        writes.append(("payment-mode", {"mode": "prepaid"}))
    if wish.day:  # last, because a booking closes the case in the TMS
        writes.append(booking(state, wish.day, wish.slot))
    return writes


def _stop(state: State, form: Form, now: datetime) -> Step:
    """STOP. If the same message clearly says what to do with the parcel, that is saved first."""
    plan = plan_delivery(form.days, form.slot, now)
    exact = plan.day and plan.slot and not plan.note and not plan.other_day
    wish = Wish()
    if form.answer == "yes" and state.asked in ("confirm", "confirm_return"):
        wish = state.wish
    elif "return" in form.wants and "return" in state.actions and not state.returned:
        wish = Wish(send_back=True)
    elif exact and not _is_booked(state, Wish(day=plan.day, slot=plan.slot)):
        wish = Wish(day=plan.day, slot=plan.slot)
    state.saving, state.wish = wish, Wish()
    state.asked, state.choices, state.stopped = "nothing", [], True
    return Step(state, writes=_writes(state, wish) + [("opt-out", {})])


def _to_team(state: State, text: str) -> Step:
    """Hand the chat to a person. We say so only once."""
    say = [] if state.with_team else [(text, {})]
    state.with_team, state.asked, state.choices = True, "nothing", []
    return Step(state, say)


def _left_to_desk(state: State) -> list[Say]:
    """What the customer wants, but the agent may not do, see State.actions. The answer says so, and a person helps.

    Such a wish is forgotten, so the customer can still go on without it. Only a new address stays, because
    we must not book a delivery to the old one. It goes when the customer says that the old one is right.
    """
    wish, allowed, say = state.wish, state.actions, []
    if wish.address is not None and "address" not in allowed:
        say.append(("team_address", {}))
    if wish.pay_online and "pay_online" not in allowed:
        wish.pay_online = False
        say.append(("team_online", {}))
    if wish.send_back and "return" not in allowed:
        wish.send_back = False
        say.append(("team_return", {}))
    if say:
        state.with_team, state.asked, state.choices = True, "nothing", []
        say.append(("to_team", {}))
    return say


def _close(state: State) -> Step:
    """End politely, and only once. A real request later is answered as usual."""
    say = [] if state.closed or state.with_team else [("close_politely", {})]
    state.closed, state.asked, state.choices = True, "nothing", []
    return Step(state, say)


def _anything_else(state: State, form: Form, now: datetime) -> Step:
    """The day is booked, and we asked on the phone if there is anything else. After the answer the call ends."""
    more = set(form.wants) - {"delivery", "same_address"}
    if more or form.answer == "yes" and not form.days:  # "yes, Monday" only says the day once more
        return _to_team(state, "helpdesk")
    if form.answer == "none" and not form.days:  # they did not hear our question
        return Step(state, [("unclear", {})] + ask(state, "anything_else", now))
    return Step(state, ask(state, "nothing", now))


def _no_progress(state: State, form: Form, say: list[Say], now: datetime) -> Step:
    """The message did not bring us further. Repeat the question, then offer numbers, then a person."""
    if "money_off" in form.wants and state.asked not in ("confirm", "confirm_return", "anything_else", "nothing"):
        return Step(state, say + ask(state, "deliver_or_return", now))
    if say:  # we answered their question, so now they can answer ours
        return Step(state, say + ask(state, state.asked, now))
    if state.asked == "nothing" and form.answer == "yes" and not state.with_team:
        return Step(state, [("saved_waiting" if state.saving else "thanks", {})])
    if state.asked == "nothing" and state.on_call and not state.with_team:
        return Step(state, [("bye", {})])  # "namaskar, I hang up now" is no problem for the desk

    state.misses += 1
    if state.with_team or state.misses >= MAX_MISSES:
        return _to_team(state, "to_team")
    if form.manner == "off_topic":
        return Step(state, [("off_topic", {})] + ask(state, state.asked, now))
    if state.asked == "nothing":
        return Step(state, saved_so_far(state))
    if state.misses > 1 and not state.on_call:
        return Step(state, ask_with_numbers(state, now))
    understood = form.answer != "none" or _wants_something(form)
    return Step(state, ([] if understood else [("unclear", {})]) + ask(state, state.asked, now))


# Small helpers


def digits_of(text: str) -> str:
    """Only the digits, as 0-9, also when they were typed in Hindi or Tamil."""
    return "".join(str(int(char)) for char in text if char.isdecimal())


def _is_only_a_house(address: Address | None) -> bool:
    """ "Flat 803" without a street."""
    line1 = address.line1 if address else None
    return bool(line1 and digits_of(line1) and len(line1.split()) <= 3)


def _as_day(day: date) -> Day:
    return Day(word=day.isoformat(), means="date", when="future")
