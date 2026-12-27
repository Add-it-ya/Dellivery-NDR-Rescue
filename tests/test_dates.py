"""From the customer's words to a day and a time that the TMS accepts."""

from datetime import date, datetime

import pytest

from app.dates import IST, allowed_days, find_days, find_slot, named_day, open_slots, plan_delivery
from app.form import Day

THURSDAY = datetime(2026, 12, 24, 11, 0, tzinfo=IST)
MONDAY = datetime(2026, 12, 21, 11, 0, tzinfo=IST)


def plan(means, slot="evening", now=THURSDAY, word="x"):
    return plan_delivery([Day(word=word, means=means, when="future")], slot, now)


def test_which_days_and_times_are_open():
    assert [day.day for day in allowed_days(MONDAY)] == [21, 22, 23, 24]
    assert [day.day for day in allowed_days(THURSDAY)] == [24, 25, 26]  # never the 27th, a Sunday
    late = datetime(2026, 12, 24, 21, 0, tzinfo=IST)
    assert [day.day for day in allowed_days(late)] == [25, 26]  # today is over
    assert open_slots(date(2026, 12, 24), THURSDAY) == ["morning", "afternoon", "evening"]
    assert open_slots(date(2026, 12, 24), datetime(2026, 12, 24, 12, 0, tzinfo=IST)) == ["afternoon", "evening"]


@pytest.mark.parametrize(
    "means, day, note",
    [
        ("today", 24, None), ("tomorrow", 25, None), ("day_after_tomorrow", 26, None), ("friday", 25, None),
        ("thursday", 24, None), ("soonest", 24, None), ("sunday", 26, "sunday"), ("in_3_days", 26, "sunday"),
        ("monday", 26, "too_far"), ("later", 26, "too_far"),
    ],
)  # fmt: skip
def test_the_nearest_possible_day(means, day, note):
    found = plan(means)
    assert (found.day, found.note) == (date(2026, 12, day), note)


def test_after_a_sunday_we_offer_monday_if_we_can():
    saturday = datetime(2026, 12, 26, 11, 0, tzinfo=IST)
    assert plan("sunday", now=saturday).day == date(2026, 12, 28)


def test_a_slot_that_is_over_moves_to_the_next_day():
    found = plan("today", "morning", datetime(2026, 12, 21, 15, 0, tzinfo=IST))
    assert (found.day, found.note) == (date(2026, 12, 22), "passed")


@pytest.mark.parametrize(
    "word, day", [("25 tareekh", 25), ("26/12", 26), ("Dec 26", 26), ("२५ तारीख", 25), ("pachis tareekh", 25), ("पच्चीस तारीख", 25), ("christmas", 25), ("क्रिसमस वाले दिन", 25), ("2026-12-25", 25)]
)
def test_written_dates(word, day):
    assert plan("date", word=word).day == date(2026, 12, day)


def test_a_date_without_a_day_is_not_guessed():
    assert plan_delivery([Day(word="that day", means="date", when="future")], None, THURSDAY).day is None
    assert plan_delivery([], "evening", THURSDAY).day is None


def test_the_number_of_a_placeholder_is_not_a_date():
    assert plan("date", word="[UNKNOWN1]").day is None  # it was read as the 1st of January
    assert plan("date", word="[NUMBER1]").day is None
    assert plan("date", word="[UNKNOWN1] 25").day == date(2026, 12, 25)


@pytest.mark.parametrize(
    "word, day",
    [("mangal", "tuesday"), ("mangal ki shaam", "tuesday"), ("शुक्र को", "friday"), ("अट्ठाईस तारीख", "date"), ("2moro", "tomorrow"), ("अट्ठाईस", None), ("Ramesh", None)],
)  # fmt: skip
def test_a_hidden_day_word_is_looked_up(word, day):
    assert named_day(word) == day


def test_the_word_list_corrects_the_ai():
    assert plan("tomorrow", word="parso").day == date(2026, 12, 26)


def test_after_midnight_both_days_are_known():
    found = plan("tomorrow", now=datetime(2026, 12, 22, 0, 30, tzinfo=IST))
    assert (found.day, found.other_day) == (date(2026, 12, 23), date(2026, 12, 22))
    assert plan("tomorrow", now=datetime(2026, 12, 22, 6, 0, tzinfo=IST)).other_day is None


def test_any_time_means_the_first_open_slot():
    found = plan_delivery([], "any", datetime(2026, 12, 21, 15, 0, tzinfo=IST))
    assert (found.day, found.slot) == (date(2026, 12, 21), "afternoon")


def test_the_first_day_that_works_is_taken():
    days = [Day(word="sunday", means="sunday", when="future"), Day(word="kal", means="tomorrow", when="future")]
    assert plan_delivery(days, "evening", THURSDAY).day == date(2026, 12, 25)


@pytest.mark.parametrize(
    "text, means",
    [
        ("kal shaam ko", ["tomorrow"]), ("day after tomorrow", ["day_after_tomorrow"]), ("परसों सुबह", ["day_after_tomorrow"]),
        ("நாளை மறுநாள் மாலை", ["day_after_tomorrow"]), ("naalaikku kaalai", ["tomorrow"]), ("friday or saturday", ["friday", "saturday"]),
        ("tmw evening", ["tomorrow"]), ("tmrrw", ["tomorrow"]), ("2moro", ["tomorrow"]), ("2morrow", ["tomorrow"]), ("in 2 months", ["later"]),
        ("veervar ko", ["thursday"]), ("jumeraat", ["thursday"]), ("mangal ko bhejo", []),
        ("25 tareekh ko", ["date"]), ("next week", ["later"]), ("2 din baad", ["day_after_tomorrow"]), ("vellikizhamai", ["friday"]),
        ("not today", []), ("good morning", []), ("मंडे आफ्टरनून", ["monday"]), ("kal nahi", []), ("Shaniwar Peth, 2nd Cross", []), ("sun bhai", []),
    ],
)  # fmt: skip
def test_day_words_without_ai(text, means):
    assert [day.means for day in find_days(text)] == means


@pytest.mark.parametrize(
    "text, slot",
    [
        ("kal shaam ko", "evening"), ("after 6", "evening"), ("6 baje ke baad", "evening"), ("before 12", "morning"),
        ("10-12", None), ("between 10 and 12", "morning"), ("3 pm", "afternoon"), ("மதியம்", "afternoon"), ("raat ko", "evening"),
        ("मंडे आफ्टरनून में", "afternoon"), ("इवनिंग", "evening"),
        ("after 8 am", "morning"), ("after 8 pm", "evening"), ("chhah baje", "evening"), ("ग्यारह बजे", "morning"), ("ek baar", None),
        ("8 baje subah", "morning"), ("morning or evening", None), ("good morning", None), ("302", None),
    ],
)  # fmt: skip
def test_time_words_without_ai(text, slot):
    found = find_slot(text)
    assert (found and found[0]) == slot
