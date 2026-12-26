"""The rules of a chat: what we ask, what we save, and what we never do."""

import random
from datetime import date, datetime

import pytest

from app.dates import IST
from app.decide import after_saving, decide, no_answer, pick, start
from app.form import Address, Day, Form
from app.state import State

NOW = datetime(2026, 12, 21, 11, 0, tzinfo=IST)  # a Monday morning
TOMORROW = [Day(word="kal", means="tomorrow", when="future")]
SUNDAY = [Day(word="sunday", means="sunday", when="future")]
NEW_HOME = Address(line1="Flat 302, Shanti Apartments", landmark="SBI ATM", pincode="400021")


class Talk:
    """Plays one chat with the rules alone. The TMS accepts everything that is not in `errors`."""

    def __init__(self, reason="CUSTOMER_NOT_REACHABLE", remark="", now=NOW, errors=None):
        address = {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}
        self.ndr = {"reason_code": reason, "courier_remark": remark, "payment_mode": "COD", "address": address}
        self.now, self.errors = now, errors or {}
        self.saved = []  # every write the TMS accepted
        step = start(self.ndr, now)
        self.state, self.said = step.state, [text for text, _ in step.say]

    def hears(self, *wants, served=True, **form) -> list[str]:
        """The customer says something. Returns the names of the texts we answer with."""
        return self._do(decide(self.state, Form(wants=list(wants), **form), self.ndr, self.now, served))

    def picks(self, number) -> list[str]:
        state, form = pick(self.state, number)
        return self._do(decide(state, form, self.ndr, self.now))

    def _do(self, step) -> list[str]:
        if step.writes:
            self.saved += [write for write in step.writes if write[0] not in self.errors]
            step = after_saving(step.state, [(action, self.errors.get(action)) for action, _ in step.writes], self.now)
        self.state, self.facts = step.state, dict(step.say)
        self.said = [text for text, _ in step.say]
        return self.said


def booking(day, slot="evening"):
    return ("reattempt", {"date": day, "slot": slot})


# The first message


@pytest.mark.parametrize(
    "reason, remark, text, asked",
    [
        ("CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door", "open_day_missed", "day"),
        ("FUTURE_DELIVERY_REQUESTED", "Customer asked to come later", "open_day_later", "day"),
        ("ADDRESS_ISSUE", "Phone switched off, no answer at door", "open_address", "address"),
        ("ADDRESS_ISSUE", "Pincode mismatch", "open_address_pincode", "pincode"),
        ("ADDRESS_ISSUE", "Address incomplete, house number missing", "open_address_house", "address"),
        ("ADDRESS_ISSUE", "Could not locate, landmark needed", "open_address_landmark", "landmark"),
        ("CUSTOMER_REFUSED", "Refused at door", "open_refused", "deliver_or_return"),
        ("CUSTOMER_REFUSED", "Customer says not ordered", "open_not_ordered", "deliver_or_return"),
        ("COD_NOT_READY", "Customer did not have cash", "open_cash", "payment"),
    ],
)
def test_every_reason_starts_the_right_chat(reason, remark, text, asked):
    talk = Talk(reason, remark)
    assert (talk.said, talk.state.asked) == ([text, "stop_hint"], asked)


def test_an_unknown_reason_still_gets_a_sensible_question():
    assert Talk("SOMETHING_NEW").said == ["status", "ask_day"]


def test_a_parcel_that_is_solved_already_is_not_asked_about_again():
    friday = {"status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-25", "slot": "evening"}}
    step = start(Talk().ndr, NOW, friday)
    assert step.say[0] == ("already", {"day": date(2026, 12, 25), "slot": "evening"})
    returned = start(Talk().ndr, NOW, {"status": "RTO_CONFIRMED", "next_attempt": None})
    assert (returned.say[0][0], returned.state.status) == ("returned", "done")


# A new delivery day


def test_nothing_is_saved_before_the_yes():
    talk = Talk()
    assert talk.hears(days=TOMORROW, slot="evening") == ["please_check", "line_delivery", "is_this_right"]
    assert talk.saved == []
    assert talk.hears(answer="yes") == ["done", "line_delivery", "keep_cash"]
    assert talk.saved == [booking("2026-12-22")] and talk.state.status == "done"


def test_day_and_time_can_come_one_by_one():
    talk = Talk()
    assert talk.hears(days=TOMORROW) == ["ask_slot"]
    assert talk.hears(slot="morning")[0] == "please_check"
    talk = Talk()
    assert talk.hears(slot="morning") == ["ask_day"]
    assert talk.hears(days=TOMORROW)[0] == "please_check"


@pytest.mark.parametrize("answer", ["yes", "no", "none"])
def test_a_change_is_shown_again_before_it_is_saved(answer):
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    assert "is_this_right" in talk.hears(answer=answer, slot="morning")  # "yes, but in the morning"
    assert talk.saved == []
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22", "morning")]


def test_a_plain_no_asks_what_to_change():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="no") == ["what_to_change"]
    assert "is_this_right" in talk.hears(days=[Day(word="parso", means="day_after_tomorrow", when="future")])
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-23")]


def test_a_second_yes_or_the_same_wish_never_books_twice():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears(answer="yes")
    assert talk.hears(answer="yes") == ["thanks"]
    assert talk.hears("delivery", days=TOMORROW, slot="evening") == ["already"]
    assert len(talk.saved) == 1


def test_a_second_yes_while_the_tms_is_slow_does_not_book_twice():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    waiting = decide(talk.state, Form(answer="yes"), talk.ndr, NOW)
    assert len(waiting.writes) == 1  # sent, but the TMS has not answered yet
    for form in (Form(answer="yes"), Form(wants=["delivery"], days=TOMORROW, slot="evening")):
        again = decide(waiting.state, form, talk.ndr, NOW)
        assert (again.writes, again.say) == ([], [("saved_waiting", {})])


def test_a_new_day_after_a_booking_books_again():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears(answer="yes")
    talk.hears(slot="morning")  # the same day, only earlier
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22"), booking("2026-12-22", "morning")]


def test_we_say_why_we_offer_another_day():
    talk = Talk(now=datetime(2026, 12, 24, 15, 0, tzinfo=IST))
    assert talk.hears(days=SUNDAY, slot="evening")[0] == "sunday"
    assert talk.facts["line_delivery"]["day"] == date(2026, 12, 26)


def test_a_yes_that_comes_too_late_does_not_book_a_time_that_is_over():
    talk = Talk()
    talk.hears(days=[Day(word="aaj", means="today", when="future")], slot="evening")
    talk.now = datetime(2026, 12, 22, 9, 0, tzinfo=IST)
    assert talk.hears(answer="yes") == ["passed", "ask_day"]
    assert talk.saved == []


def test_after_midnight_the_customer_can_choose_between_both_days():
    talk = Talk(now=datetime(2026, 12, 22, 0, 20, tzinfo=IST))
    assert talk.hears(days=TOMORROW, slot="evening")[-1] == "late_night"
    talk.picks(2)
    assert talk.saved == [booking("2026-12-22")]


def test_kal_in_the_past_is_not_a_wish():
    talk = Talk()
    talk.hears(days=[Day(word="kal", means="tomorrow", when="past")])
    assert talk.state.wish.day is None


# A new address


def test_a_short_pincode_is_asked_again_and_the_rest_is_kept():
    talk = Talk("ADDRESS_ISSUE")
    short = NEW_HOME.model_copy(update={"pincode": "40002"})
    assert talk.hears("new_address", address=short) == ["bad_pincode", "ask_pincode"]
    assert "line_address" in talk.hears(address=Address(pincode="400021"))
    talk.hears(answer="yes")
    assert talk.saved == [("address", NEW_HOME.model_dump() | {"city": "Mumbai"})]
    assert talk.said[-1] == "ask_day"  # the parcel still needs a day


def test_a_pincode_we_do_not_serve_is_never_saved():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears(address=NEW_HOME, served=False) == ["not_served", "ask_other_pincode"]
    talk.hears(answer="yes")
    assert talk.saved == []


@pytest.mark.parametrize("pincode, served, note", [("834005", False, "not_served"), ("83400", None, "bad_pincode")])
def test_the_third_pincode_we_cannot_use_brings_a_person(pincode, served, note):
    talk = Talk()
    street = Address(line1="Durga Mandir, Ratu Road", pincode=pincode)
    assert talk.hears(address=street, days=TOMORROW, slot="evening", served=served)[0] == note
    # A new day in between is progress, but it must not start the count again.
    assert talk.hears(address=Address(pincode=pincode), slot="morning", served=served)[0] == note
    assert talk.hears(address=Address(pincode=pincode), served=served) == [note, "to_team"]
    assert (talk.state.status, talk.saved) == ("desk", [])
    # The customer finds a good one after all. Then the agent goes on, and nothing is lost.
    assert talk.hears(address=Address(pincode="400021"))[0] == "please_check"
    talk.hears(answer="yes")
    assert [action for action, _ in talk.saved] == ["address", "reattempt"]


def test_no_other_address_brings_a_person_at_once():
    talk = Talk("ADDRESS_ISSUE")
    talk.hears(address=NEW_HOME, served=False)
    assert (talk.hears(answer="no"), talk.state.status) == (["to_team"], "desk")
    talk = Talk("ADDRESS_ISSUE", "Pincode mismatch")  # here we did not refuse anything yet
    assert "to_team" not in talk.hears(answer="no")


def test_after_a_good_pincode_we_ask_the_usual_question_again():
    talk = Talk("ADDRESS_ISSUE")
    talk.hears(address=NEW_HOME, served=False)
    assert talk.hears(address=Address(pincode="40002")) == ["bad_pincode", "ask_pincode"]


def test_a_landmark_inside_the_street_is_not_asked_again():
    talk = Talk()
    talk.hears(address=Address(line1="durga mandir ratu road side"), days=TOMORROW, slot="evening")
    assert talk.said == ["ask_pincode"]
    assert talk.hears(address=Address(pincode="400021"))[0] == "please_check"
    assert talk.facts["line_address"]["address"] == "durga mandir ratu road side, Mumbai, 400021"


def test_a_landmark_is_asked_only_once():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears(address=Address(line1="House 14", pincode="400021")) == ["ask_landmark"]
    assert talk.hears(answer="no")[0] == "please_check"
    talk.hears(answer="yes")
    assert talk.saved[0][1] == {"line1": "House 14", "city": "Mumbai", "pincode": "400021"}


def test_a_pincode_in_another_city_changes_the_city():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears(address=NEW_HOME.model_copy(update={"pincode": "560038"}))[0] == "other_city"
    talk.hears(answer="yes")
    assert talk.saved[0][1]["city"] == "Bengaluru"


def test_we_ask_for_a_city_we_do_not_know():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears(address=NEW_HOME.model_copy(update={"pincode": "380015"})) == ["ask_city"]
    talk.hears(address=Address(city="Ahmedabad"))
    talk.hears(answer="yes")
    assert talk.saved[0][1]["city"] == "Ahmedabad"


def test_an_unknown_pincode_does_not_keep_the_old_city():
    talk = Talk("ADDRESS_ISSUE", "Address incomplete, house number missing")  # here we know the old city
    assert talk.hears(address=NEW_HOME.model_copy(update={"pincode": "380015"})) == ["ask_city"]


def test_ok_to_our_address_question_just_repeats_it():
    assert Talk("ADDRESS_ISSUE").hears(answer="yes") == ["ask_address"]


def test_address_and_day_in_one_message_need_one_yes():
    talk = Talk("ADDRESS_ISSUE")
    talk.hears(address=NEW_HOME, days=TOMORROW, slot="evening")
    assert talk.said == ["please_check", "line_address", "line_delivery", "is_this_right"]
    talk.hears(answer="yes")
    assert [action for action, _ in talk.saved] == ["address", "reattempt"]  # the address first


def test_with_a_wrong_address_a_day_alone_is_not_enough():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears(days=TOMORROW, slot="evening") == ["ask_address"]
    assert talk.hears(address=NEW_HOME)[1:3] == ["line_address", "line_delivery"]  # we did not forget the day


def test_the_old_address_can_be_right():
    talk = Talk("ADDRESS_ISSUE")
    assert talk.hears("same_address") == ["ask_day"]


def test_the_courier_remark_saves_typing():
    talk = Talk("ADDRESS_ISSUE", "Pincode mismatch")
    talk.hears(address=Address(pincode="400021"))
    talk.hears(answer="yes")
    assert talk.saved[0][1] == {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400021"}


# Paying online


def test_online_payment_needs_a_yes_and_then_a_day():
    talk = Talk("COD_NOT_READY")
    assert talk.hears(answer="yes") == ["please_check", "line_online", "is_this_right"]
    assert talk.hears(answer="yes") == ["done", "line_online", "link_comes", "ask_day"]
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="yes") == ["done", "line_delivery"]  # no cash needed any more
    assert talk.saved == [("payment-mode", {"mode": "prepaid"}), booking("2026-12-22")]


def test_yes_to_online_payment_with_a_day_keeps_both():
    talk = Talk("COD_NOT_READY")
    talk.hears(answer="yes", days=TOMORROW, slot="evening")
    assert talk.said == ["please_check", "line_delivery", "line_online", "is_this_right"]


def test_cash_on_a_new_day():
    talk = Talk("COD_NOT_READY")
    assert talk.hears(answer="no") == ["ask_day"]


def test_only_a_person_can_go_back_to_cash():
    talk = Talk("COD_NOT_READY")
    talk.hears(answer="yes")
    talk.hears(answer="yes")
    assert talk.hears("pay_cash") == ["to_team"]


# Returns


def test_a_return_is_asked_once_and_then_saved():
    talk = Talk("CUSTOMER_REFUSED")
    assert talk.hears("return") == ["confirm_return"]
    assert talk.saved == []
    assert talk.hears(answer="yes") == ["returned"]
    assert [action for action, _ in talk.saved] == ["rto"]


def test_my_brother_ordered_it_stops_the_return():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears(answer="no")
    assert talk.hears("delivery", days=TOMORROW, slot="evening")[0] == "please_check"
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22")]


def test_a_day_in_the_past_does_not_stop_a_return():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return")
    talk.hears(days=[Day(word="yesterday", means="date", when="past")])  # "nobody came yesterday"
    talk.hears(answer="yes")
    assert [action for action, _ in talk.saved] == ["rto"]


def test_a_return_forgets_the_day_we_talked_about():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears("return")
    assert talk.hears(answer="yes") == ["returned"]
    assert ([action for action, _ in talk.saved], talk.state.booked) == (["rto"], None)


def test_only_a_person_can_undo_a_return():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return")
    talk.hears(answer="yes")
    assert talk.hears("delivery", days=TOMORROW, slot="evening") == ["to_team"]
    assert (len(talk.saved), talk.state.status) == (1, "desk")


# STOP


@pytest.mark.parametrize(
    "form, saved",
    [
        ({}, ["opt-out"]),
        ({"days": TOMORROW, "slot": "evening"}, ["reattempt", "opt-out"]),
        ({"days": TOMORROW}, ["opt-out"]),  # we can no longer ask for the time
        ({"days": [Day(word="next week", means="later", when="future")], "slot": "evening"}, ["opt-out"]),
    ],
)
def test_stop_comes_last_and_needs_no_question(form, saved):
    talk = Talk()
    talk.hears("stop_messages", **form)
    assert [action for action, _ in talk.saved] == saved
    assert (talk.said[-1], talk.state.status) == ("stopped", "stopped")


def test_send_it_back_and_stop():
    talk = Talk()
    talk.hears("return", "stop_messages")
    assert [action for action, _ in talk.saved] == ["rto", "opt-out"]


def test_yes_and_stop_saves_what_we_showed():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears("stop_messages", answer="yes")
    assert [action for action, _ in talk.saved] == ["reattempt", "opt-out"]


def test_stop_without_a_yes_drops_what_was_not_confirmed():
    talk = Talk("ADDRESS_ISSUE")
    talk.hears(address=NEW_HOME)
    talk.hears("stop_messages")
    assert [action for action, _ in talk.saved] == ["opt-out"]


# Hard messages


def test_anger_ends_the_chat_politely_and_only_once():
    talk = Talk()
    assert talk.hears(manner="abusive") == ["close_politely"]
    assert (talk.hears(manner="abusive"), talk.saved, talk.state.status) == ([], [], "closed")
    assert talk.hears(days=TOMORROW, slot="evening")[0] == "please_check"  # a real request is welcome


def test_an_insult_with_a_request_is_a_request():
    assert Talk().hears(manner="abusive", days=TOMORROW, slot="evening")[0] == "please_check"


def test_no_discount_and_no_silent_yes_to_one():
    talk = Talk("CUSTOMER_REFUSED")
    assert talk.hears("money_off") == ["no_money_off", "ask_deliver_or_return"]
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears("money_off", answer="yes")[0] == "no_money_off"  # "yes, but give me 10% off"
    assert talk.saved == []


def test_a_question_gets_an_answer_and_our_question_comes_back():
    assert Talk().hears("who_are_you") == ["bot", "ask_day"]
    assert Talk().hears("parcel_status") == ["status", "ask_day"]


def test_unclear_messages_end_with_a_person():
    talk = Talk()
    assert talk.hears() == ["unclear", "ask_day"]
    assert talk.hears()[0] == "menu"
    assert (talk.hears(), talk.state.status) == (["to_team"], "desk")
    assert talk.hears() == []  # we said it once, now a person answers
    assert talk.hears(days=TOMORROW, slot="evening")[0] == "please_check"  # but we still help if we can


def test_a_number_is_enough():
    talk = Talk()
    talk.hears()
    talk.hears()
    assert talk.state.choices == ["2026-12-22 morning", "2026-12-22 afternoon", "2026-12-22 evening", "person"]
    talk.picks(2)
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22", "afternoon")]


def test_no_no_no_also_ends_with_a_person():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="no") == ["what_to_change"]
    assert "menu_team" in talk.hears(answer="no")  # the second time we offer a list
    talk.hears(answer="no")
    assert talk.state.status == "desk"


def test_off_topic_leads_back_to_the_parcel():
    assert Talk().hears(manner="off_topic") == ["off_topic", "ask_day"]


def test_another_language_goes_to_a_person():
    assert Talk().hears(language="other") == ["other_language"]


def test_one_reminder_with_the_open_question_and_then_the_desk():
    first = no_answer(Talk().state, NOW)
    assert [text for text, _ in first.say] == ["reminder", "ask_day"]
    second = no_answer(first.state, NOW)
    assert (second.say, second.state.status) == ([], "desk")


# When the TMS says no


def test_if_the_tms_refuses_the_pincode_we_ask_again():
    talk = Talk("ADDRESS_ISSUE", errors={"address": "NOT_SERVICEABLE"})
    talk.hears(address=NEW_HOME, served=None)  # the pincode check got no answer
    assert talk.hears(answer="yes") == ["not_served", "ask_other_pincode"]
    assert talk.state.wish.address.line1 == NEW_HOME.line1
    for last in ("ask_other_pincode", "to_team"):  # the TMS refuses again, and the third time a person takes over
        talk.hears(address=Address(pincode="400022"), served=None)
        assert talk.hears(answer="yes") == ["not_served", last]


def test_we_never_say_done_when_the_tms_refused():
    talk = Talk(errors={"reattempt": "ANSWER_DOES_NOT_MATCH"})
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="yes") == ["to_team"]


def test_an_opt_out_we_did_not_know_of_means_silence():
    talk = Talk(errors={"reattempt": "OPTED_OUT"})
    talk.hears(days=TOMORROW, slot="evening")
    assert (talk.hears(answer="yes"), talk.state.status) == ([], "stopped")


# Anything can happen


def test_thousands_of_random_chats_never_break_a_rule():
    luck = random.Random(5)
    days = [("today", "aaj"), ("tomorrow", "kal"), ("sunday", "sunday"), ("friday", "friday"), ("later", "next week")]
    wants = ["delivery", "new_address", "same_address", "pay_online", "pay_cash", "return", "money_off", "person"]
    reasons = ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "CUSTOMER_REFUSED", "COD_NOT_READY"]

    def maybe(value, chance=0.2):
        return value if luck.random() < chance else None

    for _ in range(1500):
        talk = Talk(luck.choice(reasons), now=datetime(2026, 12, luck.randint(21, 27), luck.randint(0, 23), tzinfo=IST))
        for _ in range(8):
            asked, wish, saved = talk.state.asked, talk.state.wish, len(talk.saved)
            word = luck.choice(days)
            form = {
                "answer": luck.choice(["yes", "yes", "no", "none"]),
                "days": [Day(means=word[0], word=word[1], when="future")] if luck.random() < 0.3 else [],
                "slot": maybe(luck.choice(["morning", "afternoon", "evening", "any"])),
                "address": Address(
                    line1=maybe("House 14"), landmark=maybe("a temple"), pincode=maybe(luck.choice(["400021", "4000"]))
                ),
                "manner": luck.choice(["normal", "normal", "abusive", "off_topic"]),
            }
            wanted = [want for want in wants if luck.random() < 0.08]
            talk.hears(*wanted, served=luck.random() < 0.9, **form)
            if len(talk.saved) > saved:  # something was saved, so there was a yes to exactly this wish
                assert form["answer"] == "yes" and asked in ("confirm", "confirm_return")
                new = dict(talk.saved[saved:])
                if "reattempt" in new:
                    day = date.fromisoformat(new["reattempt"]["date"])
                    assert day == wish.day and day.weekday() != 6 and 0 <= (day - talk.now.date()).days <= 3
                if "address" in new:
                    assert len(new["address"]["pincode"]) == 6 and new["address"]["city"]
            State.model_validate(talk.state.model_dump(mode="json"))  # it survives a trip through the database
        booked = [str(payload) for action, payload in talk.saved if action == "reattempt"]
        assert all(one != two for one, two in zip(booked, booked[1:]))  # never the same booking twice in a row


# Found with the hard test chats on 25 December


def test_a_day_they_do_not_want_is_not_offered():
    talk = Talk()
    talk.hears("delivery", days=[TOMORROW[0].model_copy(update={"when": "no"}),
               Day(word="parso", means="day_after_tomorrow", when="future")], slot="evening")  # fmt: skip
    assert talk.facts["line_delivery"]["day"] == date(2026, 12, 23)


def test_a_yes_after_a_no_saves_nothing_but_shows_the_wish_again():
    talk = Talk()
    talk.hears("delivery", days=TOMORROW, slot="evening")
    assert talk.hears(answer="no") == ["what_to_change"]
    assert talk.hears(answer="yes") == ["please_check", "line_delivery", "is_this_right"]
    assert talk.saved == []
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22")]


def test_a_no_that_names_the_same_day_shows_it_again():
    talk = Talk()
    talk.hears("delivery", days=TOMORROW, slot="evening")
    assert talk.hears(answer="no", days=TOMORROW) == ["please_check", "line_delivery", "is_this_right"]


def test_after_a_no_a_new_time_is_enough():
    talk = Talk()
    talk.hears("delivery", days=TOMORROW, slot="evening")
    talk.hears(answer="no")
    talk.hears(slot="morning")
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22", "morning")]


def test_an_address_in_two_messages_is_put_together():
    talk = Talk("ADDRESS_ISSUE")
    talk.hears("new_address", address=Address(line1="flat 803"))
    talk.hears("new_address", address=Address(line1="Silver Oak, Lake Lane", landmark="SBI ATM"))
    assert talk.state.wish.address.line1 == "flat 803, Silver Oak, Lake Lane"
    talk.hears("new_address", address=Address(line1="House 9, Palm Street"))  # a complete new line takes its place
    assert talk.state.wish.address.line1 == "House 9, Palm Street"


# Found on 26 December, when we played the jury


def talk_with_details(remark="Refused at door", items="Kurta", reason="CUSTOMER_REFUSED"):
    talk = Talk.__new__(Talk)
    address = {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}
    talk.ndr = {
        "reason_code": reason, "courier_remark": remark, "payment_mode": "COD", "address": address,
        "customer": {"name": "Kavya Sharma"}, "items": [{"name": items}],
    }  # fmt: skip
    talk.now, talk.errors, talk.saved = NOW, {}, []
    step = start(talk.ndr, NOW)
    talk.state, talk.facts, talk.said = step.state, dict(step.say), [text for text, _ in step.say]
    return talk


def test_whoever_did_not_order_it_hears_the_name_and_the_item():
    talk = talk_with_details("Customer says not ordered")
    assert talk.said == ["open_not_ordered", "parcel_is", "stop_hint"]
    assert talk.facts["parcel_is"] == {"name": "Kavya", "items": "Kurta"}  # never the family name
    assert talk.hears(answer="no") == ["confirm_return"]  # they have just read it


def test_the_name_comes_once_before_a_return_and_again_only_on_request():
    talk = talk_with_details()
    assert "parcel_is" not in talk.said
    assert talk.hears("return") == ["parcel_is", "confirm_return"]
    assert talk.hears() == ["unclear", "confirm_return"]
    assert talk.hears("parcel_details") == ["parcel_is", "confirm_return"]
    assert talk.saved == []


def test_an_item_that_sounds_like_a_promise_is_not_named():
    assert talk_with_details("Customer says not ordered", items="Sugar Free Gum").said == [
        "open_not_ordered",
        "stop_hint",
    ]


@pytest.mark.parametrize("answer", ["no", "none"])  # "no, take it back", and "let me ask first, before you return it"
def test_a_return_needs_a_yes_also_when_they_say_it_twice(answer):
    talk = Talk("CUSTOMER_REFUSED", "Customer says not ordered")
    talk.hears("return")
    assert "confirm_return" in talk.hears("return", answer=answer)
    assert talk.saved == []
    assert talk.hears(answer="yes") == ["returned"]
    assert [action for action, _ in talk.saved] == ["rto"]


def test_a_question_beside_the_return_is_answered_first():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return")
    talk.hears("return", "parcel_details")  # "I did not order it, so who did?"
    assert talk.saved == [] and talk.state.asked == "confirm_return"


def test_no_and_a_delivery_do_not_send_it_back():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return")
    talk.hears("return", "delivery", answer="no")
    assert talk.saved == []


def test_who_wants_it_after_the_return_gets_a_person():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return")
    talk.hears(answer="yes")
    assert talk.hears("delivery") == ["to_team"]


def test_nobody_pays_twice():
    talk = Talk("COD_NOT_READY")
    assert talk.hears("already_paid", "pay_online") == ["to_team"]
    assert talk.saved == []


def test_already_paid_is_fine_once_the_tms_knows_it():
    talk = Talk("COD_NOT_READY")
    talk.hears("pay_online")
    talk.hears(answer="yes")
    assert talk.hears("already_paid", days=TOMORROW, slot="evening")[0] == "please_check"
