"""What to ask next, and what to say. The sentences themselves are in texts.py."""

from datetime import datetime

from app.dates import IST, allowed_days, open_slots
from app.form import Asked
from app.state import Say, State, Wish


def next_question(state: State) -> Asked:
    """The first thing we still have to know. "nothing" means that we are done."""
    wish = state.wish
    if wish.send_back:
        return "confirm_return"
    if wish.address is not None:
        if not wish.address.line1:
            return "address"
        if not wish.address.pincode:
            return "pincode"
        if not wish.address.landmark and not state.landmark_asked:
            return "landmark"
        if not wish.address.city:
            return "city"
    if wish.day and not wish.slot:
        return "slot"
    if wish.slot and not wish.day:
        return "day"
    if wish != Wish():
        return "confirm"
    return "nothing" if state.saving or state.booked or state.returned else "day"


# These questions offer something that the agent may not always do, see State.actions.
OFFERS = {"address": "address", "change": "address", "deliver_or_return": "return", "payment": "pay_online"}


def may_ask(state: State, question: Asked) -> bool:
    return question not in OFFERS or OFFERS[question] in state.actions


def ask(state: State, question: Asked, now: datetime) -> list[Say]:
    """Remember the question in the state, and return its text."""
    if not may_ask(state, question):
        question = "day"  # a new day is always possible
    state.asked, state.choices = question, []
    wish = state.wish
    match question:
        case "day":
            return [("ask_day", {"days": allowed_days(now)})]
        case "slot":
            return [("ask_slot", {"day": wish.day, "slots": open_slots(wish.day, now)})]
        case "address":
            only_street_missing = wish.address is not None and wish.address.pincode
            return [("ask_house" if only_street_missing else "ask_address", {})]
        case "pincode" if state.not_served:
            return [("ask_other_pincode", {})]
        case "pincode":
            also_landmark = not wish.address.landmark and not state.landmark_asked
            state.landmark_asked = True
            return [("ask_pincode", {})] + ([("ask_landmark", {})] if also_landmark else [])
        case "landmark":
            state.landmark_asked = True
            return [("ask_landmark", {})]
        case "city":
            return [("ask_city", {"pincode": wish.address.pincode})]
        case "deliver_or_return":
            return [("ask_deliver_or_return", {})]
        case "payment":
            return [("ask_payment", {})]
        case "confirm_return":
            return [("confirm_return", {})]
        case "change":
            return [("what_to_change", {})]
        case "anything_else":
            return [("anything_else", {})]
        case "confirm":
            say = [("please_check", {})] + summary(wish, state.note_to_show) + [("is_this_right", {})]
            if wish.other_day and not state.on_call:  # nobody can press 2 on our call, and we have named the date
                state.choices = ["yes", "other_day"]
                say.append(("late_night", {"other_day": wish.other_day}))
            return say
    return [("bye", {})] if state.on_call else []  # "nothing"


def ask_with_numbers(state: State, now: datetime) -> list[Say]:
    """The same question once more, but now one number is enough to answer it."""
    if state.asked in ("address", "pincode", "landmark", "city"):  # no list can help here, an example can
        return ask(state, state.asked, now) + [("address_example", {})]
    if state.asked in ("day", "slot"):
        tomorrow = min(day for day in allowed_days(now) if day > now.astimezone(IST).date())
        day = state.wish.day or tomorrow
        options = [(f"{day} {slot}", ("line_delivery", {"day": day, "slot": slot})) for slot in open_slots(day, now)]
    else:
        if state.asked == "change":  # the list shows the wish again, so its first line is a yes to it
            state.asked = "confirm"
        options = {
            "confirm": [("yes", ("menu_yes", {})), ("no", ("menu_no", {}))],
            "confirm_return": [("yes", ("menu_back", {})), ("delivery", ("menu_again", {}))],
            "deliver_or_return": [("delivery", ("menu_again", {})), ("return", ("menu_back", {}))],
            "payment": [("pay_online", ("line_online", {})), ("pay_cash", ("menu_cash", {}))],
        }[state.asked]
    options.append(("person", ("menu_team", {})))
    state.choices = [choice for choice, _ in options]
    say = summary(state.wish, state.note_to_show) if state.asked == "confirm" else []
    say.append(("menu", {}))
    for number, (_, (text, facts)) in enumerate(options, start=1):
        say.append((text, facts | {"number": number}))
    return say


def summary(wish: Wish, note: str | None = None) -> list[Say]:
    """The wish, one line for each part. The note is shown with the day, because it goes to the TMS with the booking."""
    lines = []
    if wish.address is not None:
        parts = (wish.address.line1, wish.address.landmark, wish.address.city, wish.address.pincode)
        lines.append(("line_address", {"address": ", ".join(part for part in parts if part)}))
    if wish.day:
        lines.append(("line_delivery", {"day": wish.day, "slot": wish.slot}))
        if note:
            lines.append(("line_note", {"note": note}))
    if wish.pay_online:
        lines.append(("line_online", {}))
    return lines


def saved_so_far(state: State) -> list[Say]:
    if state.saving:
        return [("saved_waiting", {})]
    if state.returned:
        return [("returned", {})]
    if state.booked:
        return [("already", {"day": state.booked[0], "slot": state.booked[1]})]
    return []
