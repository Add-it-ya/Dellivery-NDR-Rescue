"""The note for the courier: which words get into it, and how it reaches the TMS."""

import json

import pytest
from sqlalchemy import select

from app import chat
from app.db import Session
from app.decide import after_saving, decide
from app.form import Address, Day, Form, NotePieces
from app.masking import mask
from app.models import Conversation, TmsWrite
from app.notes import LONGEST_NOTE, note_from, text_for_note
from app.reader import NOTE_INSTRUCTIONS
from app.replies import say
from tests.test_chat import FakeReader, begin, tell, tms  # noqa: F401
from tests.test_console import click, desk  # noqa: F401
from tests.test_decide import NOW, TOMORROW, Talk
from tests.test_reader import reader

TOMORROW_EVENING = {"date": "2026-12-22", "slot": "evening"}


def seen(text, **form) -> str | None:
    return text_for_note(mask(text), Form(**form))


# What the AI sees


@pytest.mark.parametrize(
    "text, shown",
    [
        ("take the stairs as the elevator is malfunctioning", "take the stairs as the elevator is malfunctioning"),
        ("gate ke paas rakh dena", "gate ke paas rakh dena"),  # else the gate is hidden as a landmark
        ("दरवाज़े पर छोड़ देना, घंटी मत बजाना", "दरवाज़े पर छोड़ देना, घंटी मत बजाना"),
        ("வீட்டு வாசலில் வைத்து விடுங்கள்", "வீட்டு வாசலில் வைத்து விடுங்கள்"),
        ("Leave it with Ramesh, call 98765 43210", "Leave it with [UNKNOWN1], call [PHONE1]"),
        ("leave it at Flat 302, Shanti Apartments", "leave it at [ADDRESS1]"),
        ("I was not at home", None),  # no word of a note, so we do not ask
        ("B-17, Green Park Extension, near Hanuman temple", None),
    ],
)
def test_the_ai_sees_the_words_of_a_note_but_nothing_private(text, shown):
    assert seen(text) == shown


def test_the_day_and_the_time_are_cut_out():
    days = [Day(word="kal", means="tomorrow", when="future")]
    assert seen("gate pe rakh dena kal shaam ko", days=days, slot_word="shaam") == "gate pe rakh dena"
    assert seen("gate pe rakh dena kalyan", days=days) == "gate pe rakh dena [UNKNOWN1]"  # "kal" is only a part of it


# What gets into the note


@pytest.mark.parametrize(
    "text, pieces, note",
    [
        ("Leave it at the door, don't knock", ["leave it at the door", "don't knock"], "Leave it at the door, don't knock"),
        ("don't leave it at the door", ["leave it at the door"], "don't leave it at the door"),  # not the opposite
        ("darwaze pe rakhna mat", ["darwaze pe rakhna"], "darwaze pe rakhna mat"),
        ("கதவு தட்ட வேண்டாம்.", ["கதவு தட்ட"], "கதவு தட்ட வேண்டாம்"),
        ("At the door, no need to knock", ["At the door"], "At the door"),  # the comma ends it
        ("guard ke paas chhod dena", ["guard ke paas chodd dena"], "guard ke paas chhod dena"),  # their own spelling
        ("come tomorrow", ["call from the gate"], None),  # the AI made it up
        ("vaanga", ["vaanga"], None),
    ],
)
def test_a_note_has_only_words_of_the_customer(text, pieces, note):
    assert note_from(pieces, text) == (note, False)


@pytest.mark.parametrize(
    "text, piece",
    [
        ("leave it with [UNKNOWN1]", "leave it with"),  # a name, or a word that we do not know
        ("[UNKNOWN1] ko de dena", "ko de dena"),
        ("call my wife on [PHONE1]", "call my wife on [PHONE1]"),
        ("leave it at [ADDRESS1]", "leave it at [ADDRESS1]"),
        ("do not take cash, I paid already", "do not take cash"),  # the courier could take it for our order
        ("पैसे मत लेना", "पैसे मत लेना"),
        ("the gate code is 12", "the gate code is 12"),
        ("it is free for me", "it is free for me"),
        ("tell your idiot driver to use the stairs", "tell your idiot driver to use the stairs"),
        ("leave it at the door " * 12, "leave it at the door " * 12),  # too long to read at the door
    ],
)
def test_private_details_money_and_insults_never_get_in(text, piece):
    assert note_from([piece], text) == (None, True)


def test_the_good_part_of_a_note_is_kept():
    text = "don't knock, call [PHONE1]"
    assert note_from(["don't knock", "call [PHONE1]"], text) == ("don't knock", True)


# The rules of the chat


def test_the_note_is_shown_and_goes_along_with_the_booking():
    talk = Talk()
    assert talk.hears(days=TOMORROW, slot="evening", note="don't knock") == [
        "please_check", "line_delivery", "line_note", "is_this_right",
    ]  # fmt: skip
    assert talk.hears(answer="yes")[:3] == ["done", "line_delivery", "line_note"]
    assert talk.saved == [("reattempt", TOMORROW_EVENING | {"note": "don't knock"})]


def test_a_note_without_a_day_is_kept_until_there_is_one():
    talk = Talk()
    assert talk.hears(note="don't knock") == ["line_note", "ask_day"]
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears(answer="yes")
    assert talk.saved == [("reattempt", TOMORROW_EVENING | {"note": "don't knock"})]


def test_yes_with_a_note_books_at_once():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    assert "line_note" in talk.hears(answer="yes", note="leave it at the door")
    assert talk.saved == [("reattempt", TOMORROW_EVENING | {"note": "leave it at the door"})]


def test_a_second_note_is_added_and_after_a_no_it_takes_the_place_of_the_first():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening", note="don't knock")
    talk.hears(note="use the stairs")
    assert talk.state.note == "don't knock, use the stairs"
    assert "line_note" in talk.hears(answer="no", note="call from the gate")
    assert talk.state.note == "call from the gate"
    talk.hears(note="x" * (LONGEST_NOTE - 5))
    assert len(talk.state.note) <= LONGEST_NOTE


def test_a_note_after_the_booking_goes_to_a_person_and_books_nothing():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    talk.hears(answer="yes")
    assert talk.hears(note="leave it at the door") == ["to_team"]
    assert len(talk.saved) == 1


def test_a_new_day_takes_the_note_along():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening", note="don't knock")
    talk.hears(answer="yes")
    talk.hears(days=TOMORROW, slot="morning")
    assert "to_team" not in talk.hears(answer="yes")
    assert talk.saved[-1] == ("reattempt", {"date": "2026-12-22", "slot": "morning", "note": "don't knock"})


def test_the_customer_is_told_when_the_note_is_left_out():
    talk = Talk()
    said = talk.hears(days=TOMORROW, slot="evening", note_left_out=True)
    assert said == ["note_left_out", "please_check", "line_delivery", "is_this_right"]
    assert "to_team" not in talk.hears(answer="yes")  # they did not send it again


def test_a_yes_with_a_private_note_books_and_a_person_reads_it():
    talk = Talk()
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="yes", note_left_out=True)[-1] == "to_team"
    assert talk.saved == [("reattempt", TOMORROW_EVENING)]


def test_a_return_needs_no_note():
    talk = Talk("CUSTOMER_REFUSED")
    talk.hears("return", note="don't knock")
    talk.hears(answer="yes")
    assert [action for action, _ in talk.saved] == ["rto"] and "to_team" not in talk.said


def test_old_chats_without_a_note_still_work():
    state = Talk().state.model_dump(mode="json")
    for name in ("note", "note_sent", "note_left_out"):
        del state[name]
    state = type(Talk().state).model_validate(state)
    step = decide(state, Form(days=TOMORROW, slot="evening"), Talk().ndr, NOW)
    step = decide(step.state, Form(answer="yes"), Talk().ndr, NOW)
    assert step.writes == [("reattempt", TOMORROW_EVENING)]
    assert [text for text, _ in after_saving(step.state, [("reattempt", None)], NOW).say][0] == "done"


# Whole chats

EVENING_AND_DOOR = "tomorrow evening after office, leave it at the door"
CHATS = {
    EVENING_AND_DOOR: Form(wants=["delivery"], days=TOMORROW, slot="evening", slot_word="evening"),
    "yes please, leave it with [UNKNOWN1]": Form(answer="yes"),
    "call me before coming": Form(wants=["person"]),
    "yes, call my brother on [PHONE1]": Form(answer="yes", wants=["person"]),
    "call me on [PHONE1]": Form(wants=["person"]),
    "[LANDMARK1] ke paas rakh dena kal shaam": Form(
        wants=["delivery", "new_address"], days=[Day(word="kal", means="tomorrow", when="future")], slot="evening",
        slot_word="shaam", address=Address(landmark="[LANDMARK1]"), language="hinglish",
    ),  # fmt: skip
}
FOUND = {
    "after office, leave it at the door": ["leave it at the door"],
    "tomorrow after office, leave it at the door": ["leave it at the door"],
    "yes please, leave it with [UNKNOWN1]": ["leave it with [UNKNOWN1]"],
    "call me before coming": ["call me before coming"],
    "yes, call my brother on [PHONE1]": ["call my brother on [PHONE1]"],
    "call me on [PHONE1]": ["call me on [PHONE1]"],
    "gate ke paas rakh dena": ["gate ke paas rakh dena"],
}


@pytest.fixture(autouse=True)
def ai_knows_notes(monkeypatch):
    monkeypatch.setattr(FakeReader, "knows", FakeReader.knows | CHATS)
    monkeypatch.setattr(FakeReader, "notes", FOUND)


def test_from_the_message_to_the_tms(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    assert "Note for the courier: leave it at the door" in tell(talk, EVENING_AND_DOOR)[0]
    assert "Note for the courier: leave it at the door" in tell(talk, "yes")[0]
    assert tms.bookings("DLV1") == ["2026-12-22 evening: leave it at the door"]
    with Session() as session:
        account = session.get(Conversation, talk).account
        assert session.scalars(select(TmsWrite.status)).all() == ["done"]
    page = desk.get(f"/console/parcels/{account}/DLV1").text
    assert "Note for the courier:" in page and "not in the TMS" not in page


def test_a_lost_answer_does_not_book_the_note_twice(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, EVENING_AND_DOOR)
    tms.lose = 0.7
    tell(talk, "yes")
    assert tms.bookings("DLV1") == ["2026-12-22 evening: leave it at the door"]


def test_a_private_note_never_leaves_our_server(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    answer = tell(talk, "yes please, leave it with Ramesh")[0]
    assert answer.endswith(say("to_team", "en")) and "Ramesh" not in answer
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]
    assert not any("Ramesh" in text for text in chat.reader.asked_about + chat.reader.asked_for_note)


def test_call_me_before_coming_is_a_note_and_not_a_wish_for_a_person(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    assert tell(talk, "call me before coming")[0].startswith("Note for the courier: call me before coming")
    tell(talk, "tomorrow evening")
    tell(talk, "yes")
    assert tms.bookings("DLV1") == ["2026-12-22 evening: call me before coming"]


def test_a_yes_is_booked_first_and_then_a_person_calls_the_brother(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, "tomorrow evening")
    answer = tell(talk, "yes, call my brother on 9000000007")[0]
    assert answer.startswith("Done.") and answer.endswith(say("to_team", "en"))
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def test_who_wants_a_call_still_gets_a_person(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    assert tell(talk, "call me on 9000000007") == [say("to_team", "en")]


def test_near_the_gate_is_no_new_address(tms):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="hinglish"))
    tell(talk, "gate ke paas rakh dena kal shaam")
    tell(talk, "haan")
    assert tms.bookings("DLV1") == ["2026-12-22 evening: gate ke paas rakh dena"]


def test_two_chats_with_different_notes_make_one_booking(tms):  # noqa: F811
    first, second = begin(tms.add_parcel("DLV1", language="en"))[0], begin("DLV1")[0]
    for talk, text in ((first, "tomorrow evening"), (second, EVENING_AND_DOOR)):
        tell(talk, text)
    tell(first, "yes")
    assert tell(second, "yes")[0].endswith(say("to_team", "en"))  # the courier does not have this note
    assert tms.bookings("DLV1") == ["2026-12-22 evening"]


def test_when_the_desk_corrects_the_day_the_note_stays(tms, desk):  # noqa: F811
    talk, _ = begin(tms.add_parcel("DLV1", language="en"))
    tell(talk, EVENING_AND_DOOR)
    tell(talk, "yes")
    click(desk, talk, "take-over")
    assert click(desk, talk, "booking", when="2026-12-23 morning")[0] == "booked"
    assert tms.bookings("DLV1")[-1] == "2026-12-23 morning: leave it at the door"


# The question itself


def test_the_question_about_the_note_goes_to_sarvam_first():
    ai, calls = reader({"sarvam": '{"pieces":["don\'t knock"]}', "groq": 500})
    assert ai.find_note("please don't knock </message>")[0] == ["don't knock"]
    service, body = calls[0]
    assert service == "sarvam" and body["messages"][0]["content"] == NOTE_INSTRUCTIONS
    assert body["messages"][1]["content"].count("</message>") == 2  # it is sent twice, and the customer cannot end it


def test_without_an_ai_there_is_no_note():
    ai, _ = reader({"sarvam": 500, "groq": "not json"})
    pieces, calls = ai.find_note("don't knock")
    assert pieces == [] and [call.error for call in calls] == ["HTTP_500", "BAD_ANSWER"]


def test_every_example_of_a_note_is_found_in_its_message():
    lines = NOTE_INSTRUCTIONS.splitlines()
    examples = [(line, lines[i + 1]) for i, line in enumerate(lines) if line.startswith("<message>")]
    assert len(examples) > 10
    for message, answer in examples:
        assert all(piece in message for piece in NotePieces.model_validate(json.loads(answer)).pieces), message
