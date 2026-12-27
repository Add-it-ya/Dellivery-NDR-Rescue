"""The date rules. The AI only marks the day words, and this file turns them into a real date.

plan_delivery         picks a day and a slot that the TMS accepts.
find_days, find_slot  find day and time words without AI: when the AI is down, and to correct it.

Both put every word into simple English first: "kal shaam 6 baje" becomes "tomorrow evening 6 oclock".
So only the word table knows all the languages. The search patterns below it are in English.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from app.form import Day, Slot
from app.masking import DIGITS

IST = timezone(timedelta(hours=5, minutes=30), "IST")
SLOT_ENDS: dict[Slot, time] = {"morning": time(12), "afternoon": time(17), "evening": time(21)}  # our own assumption
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAYS_AHEAD = ["today", "tomorrow", "day_after_tomorrow", "in_3_days"]

# Our English word, and how customers write it. Tamil words stand here without their endings. English words in
# Hindi letters, such as आफ्टरनून, come from phone calls, because the speech recognition writes them so.
# Left out: sun, sat, mon, wed, sani and mangal, because "sun bhai" means "listen, brother".
WORDS = {
    "yesterday": "netru nethu நேற்ற நேத்த",
    "today": "todays aaj aj आज टुडे indru inru innaiku innaiki inniku iniki இன்ற இன்னை இன்னி",
    "tomorrow": "tmrw tmr tmw tmrow tomo tomoro 2moro 2morrow 2mrw kal kl कल टुमारो टूमारो टुमॉरो naalai naalaiku naalaiki naaliku நாளை நாளிக்கு",
    "day_after_tomorrow": "parso parson परसों परसो naalanniku நாளன்ன நாளைமறு", "next_day": "marunaal மறுநாள மறுதின",
    "in_3_days": "narso narson नरसों",
    "soonest": "asap earliest immediately urgent anyday anytime jaldi turant जल्दी तुरंत seekiram udane சீக்கிர உடனே",
    "monday": "mondays somvar सोमवार मंडे thingal thingatkizhamai திங்கள திங்கட் திங்கக்",
    "tuesday": "tues tuesdays mangalvar मंगलवार ट्यूजडे ट्यूसडे sevvai chevvai sevvaikizhamai செவ்வாய",
    "wednesday": "budh wednsday wensday wednesdays budhvar बुधवार वेडनेसडे वेडनसडे वेंसडे वेन्सडे budhan puthan budhankizhamai புதன",
    "thursday": "thur thurs thursdays guruvar brihaspativar veervar virvar jumerat गुरुवार गुरूवार बृहस्पतिवार थर्सडे वीरवार जुमेरात viyazhan viyazhakizhamai வியாழ",
    "friday": "fridays shukravar shukrvar jumma jumme शुक्रवार जुम्मा फ्राइडे velli vellikizhamai வெள்ளி",
    "saturday": "saturdays saterday weekend shanivar शनिवार सैटरडे सेटरडे सैटर्डे sanikizhamai சனி", "curse": "சனியன",
    "sunday": "sundays ravivar itvar रविवार इतवार संडे nyayiru gnayiru nyayitrukizhamai ஞாயி",
    "morning": "mrng subah subha savere सुबह सवेरे मॉर्निंग मोर्निंग kaalai kaalaila kaalaiyil காலை முற்பகல",
    "afternoon": "noon midday lunch lunchtime dopahar dopehar dophar dupehar दोपहर लंच आफ्टरनून आफ्टर्नून madhiyam mathiyam mathiyanam "
    "மதிய மத்தியான பிற்பகல",
    "evening": "evng night nite shaam raat शाम रात इवनिंग ईवनिंग saayandharam sayandharam maalai maalaila maalaiyil saayangaalam saayanthiram iravu "
    "மாலை சாயங்கால சாயந்த இரவ ராத்திரி",
    "oclock": "o'clock baje bje बजे mani maniku மணி", "oclock_before": "மணிக்குள", "am": "a.m. a.m", "pm": "p.m. p.m",
    "2": "two do दो rendu ரெண்டு இரண்டு", "3": "three teen तीन moonu மூணு மூன்று",
    "day": "days din दिन naal நாள நாட்கள", "day_in": "நாட்களில நாளில", "date": "tareekh tarikh tarik तारीख thethi தேதி",
    "christmas": "xmas क्रिसमस கிறிஸ்துமஸ்",
    "week": "weeks month months hafte hafta mahine हफ्ते सप्ताह महीने vaaram வாரம வாரத மாதம மாதத",
    "next": "agle agla अगले adutha அடுத்த", "later": "baad बाद kalichu kazhichu kazhithu கழி பிற அப்பு மேல",
    "before": "by till until tak pehle pahle तक पहले munnadi முன", "in": "within mein me में", "of": "ke k के",
    "to": "se से", "or": "ya या", "ko": "को", "th": "st nd rd ஆம் ம்", "any": "kisi koi किसी कोई எந்த",
    "when": "kabhi कभी eppo eppa எப்ப", "ever": "bhi भी venalum வேண்டுமானா வேணா",
    "not": "dont don't cant can't cannot wont won't", "nahi": "nahin nhi mat नहीं मत illai vendam venam venaam vena mudiyathu mudiyadhu இல்லை வேண்டா வேணாம் முடியாத vanakkam வணக்க",
    "good": "gud last except pichle पिछले", "place": "peth nagar masjid mandir market நகர नगर",
    "address": "flat house plot door shop gate sector block stage phase cross floor lane street road colony layout lines "
    "apartments मकान फ्लैट गली रोड தெரு சாலை",
    "month1": "jan january जनवरी ஜனவரி", "month2": "feb february फरवरी பிப்ரவரி", "month3": "mar march मार्च மார்ச்",
    "month4": "apr april अप्रैल ஏப்ரல்", "month5": "may मई மே", "month6": "jun june जून ஜூன்",
    "month7": "jul july जुलाई ஜூலை", "month8": "aug august अगस्त ஆகஸ்ட்",
    "month9": "sep sept september सितंबर செப்டம்பர்", "month10": "oct october अक्टूबर அக்டோபர்",
    "month11": "nov november नवंबर नवम्बर நவம்பர்", "month12": "dec december दिसंबर दिसम्बर டிசம்பர்",
}  # fmt: skip
# Short names of days that are also names of people, so the AI does not get to see them. They count only if the AI
# says that the hidden word is a day, see named_day.
SHORT_DAYS = {
    "som": "monday", "सोम": "monday", "mangal": "tuesday", "मंगल": "tuesday", "guru": "thursday", "गुरु": "thursday",
    "shukra": "friday", "shukr": "friday", "शुक्र": "friday", "shani": "saturday", "sani": "saturday", "शनि": "saturday",
}  # fmt: skip
# "chhah baje" is 6 baje, and "pachis tareekh" is the 25th. Each line counts on from 10. They are numbers only in front of
# these words, because "ek" also means "a" and "saat" looks like "sat".
NUMBERS_IN_WORDS = DIGITS | {
    word: str(number)
    for line in (
        "ten eleven twelve",
        "das gyarah barah terah chaudah pandrah solah satrah atharah unnis bees ikkis bais teis chaubis pachis chabbis sattais "
        "atthais untis tees ikattis",
        "दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस "
        "अट्ठाईस उनतीस तीस इकतीस",
    )
    for number, word in enumerate(line.split(), start=10)
}
AFTER_A_NUMBER = ("oclock", "am", "pm", "date")
# These may stand between a day and "not": "not at home today", "aaj main ghar pe nahi hoon".
FILLER = "i i'm am is will be at on in the home available possible come deliver any ko main ghar pe par मैं घर पर வீட்டில்"

WEEKDAY = f"(?:{'|'.join(WEEKDAYS)})"
IN_DAYS = r"(?:in|after) (?:\d-|\d (?:or|to) )?N day|(?:\d-|\d (?:or|to) )?N (?:day (?:of )?(?:later|in)|day_in)"
HOUR = r"(?:1[0-2]|0?[1-9])(?:[:.]\d\d)?"
HOURS = rf"(?:{HOUR}(?:-| | to | and | or ))?{HOUR}"  # 6, or 10-12

# In these tables the upper line wins, so longer phrases stand first. "nothing" only looks like a day or time.
DAYS = {
    "nothing": r"today tomorrow|24/7|(?:bhej|kar|de) 2|\d+ th (?:main|time|attempt)",
    "yesterday": "day before yesterday|yesterday",
    "day_after_tomorrow": "day_after_tomorrow|(?:day )?after tomorrow|tomorrow (?:of later|next_day)|"
    + IN_DAYS.replace("N", "2"),
    "in_3_days": "in_3_days|" + IN_DAYS.replace("N", "3"),
    "tomorrow": "tomorrow",
    "later": rf"next (?:week|{WEEKDAY})|{WEEKDAY} next week|week later|(?:in|after) (?:a|\d+) week|"
    + IN_DAYS.replace("N", r"\d+"),
    # The last line is for "25th", "25/12" and "25 ko". Near an address word they are "2nd Cross" or "12/4 Gandhi Nagar".
    "date": r"\d+[-/.]\d+[-/.]\d+|\d\d?(?: th)?(?: of)? month\d+|month\d+ \d\d?(?: th)?|\d\d?(?: th| am)? date"
    r"|christmas|(?<!address )\d\d?(?: th|/\d\d?| ko)(?!(?: \S+){0,3} (?:address|place))",
    "today": "today|tonight",
    "soonest": "soonest(?: to soonest)?|as soon as possible|any (?:ever )?(?:day|time)|when ever",
    **{day: day for day in WEEKDAYS},
    "saturday": "saturday|sani kizhamai",
}
SLOTS = {
    "morning": "morning|before afternoon|afternoon to before",
    "afternoon": "afternoon",
    "evening": "evening|tonight|after office|office of later",
}
CLOCK = {
    "nothing": r"\d+ am date|(?:after|at|before) \S+ (?:day|week|month\d+|th|date|address|hours?|minutes?|attempts?|calls?)",
    "hour": rf"(?:before )?{HOURS} (?:am|pm|oclock_before|oclock)(?:(?: to)? before|(?: of)? later)?|{HOUR[:-1]}|"
    rf"(?:after|before|at|around|between) {HOURS}(?: (?:am|pm|oclock))?|(?<!address ){HOURS} (?:of later|(?:to )?before)",
}

# Words, numbers such as 25/12, and punctuation. The ranges are vowel signs of Hindi and Tamil, unknown to \w.
TOKEN = re.compile(r"2m(?:orr?ow?|rw)\b|[ap]\.m\b\.?|\d+(?:[-:./]\d+)*|(?:[^\W\d_]|['\u0900-\u0963\u0b80-\u0bff])+|[^\w\s-]")
PLAIN = str.maketrans("०१२३४५६७८९", "0123456789", "\u093c")  # Hindi digits become ours, and the extra dot goes


def _simple(word: str) -> str:
    """One spelling for many: shaam is sham, somwar is somvar. ee and oo stay, because teen (3) is not ten."""
    return re.sub(r"([^\W\deo])\1+", r"\1", word.lower().translate(PLAIN)).replace("w", "v")


ENGLISH = {_simple(word): name for name, words in WORDS.items() for word in [name, *words.split()]}


def _translate(text: str) -> list[str]:
    """Each word in simple English. A word we do not know stays as it is."""
    words = []
    for token in TOKEN.findall(text):
        word = _simple(token)
        while len(word) > 3 and word[-1] > "\u0b80" and word not in ENGLISH:
            word = word[:-1]  # cut a Tamil ending off, letter by letter: நாளைக்கு is நாளை
        words.append(ENGLISH.get(word, token.lower().translate(PLAIN)))
    for i, following in enumerate(words[1:]):
        if following in AFTER_A_NUMBER:
            words[i] = NUMBERS_IN_WORDS.get(words[i], words[i])
    return words


def _find(table: dict[str, str], text: str) -> list[tuple[str, str]]:
    """Every match: its line in the table, and the exact words of the customer."""
    tokens, words = list(TOKEN.finditer(text)), _translate(text)
    lines = "|".join(f"(?P<{name}>{phrases})" for name, phrases in table.items())
    english, found = " ".join(words), []
    for match in re.finditer(rf"(?<!\S)(?:{lines})(?!\S)", english):
        first = english[: match.start()].count(" ")  # each space before the match is one word before it
        last = first + match.group().count(" ")
        before = next((word for word in reversed(words[:first]) if word not in FILLER.split()), "")
        after = next((word for word in words[last + 1 :] if word not in FILLER.split()), "")
        # Not wanted: "not today", "good morning", "kal nahi", "Shaniwar Peth".
        if match.lastgroup != "nothing" and before not in ("not", "good") and after not in ("not", "nahi", "place"):
            found.append((match.lastgroup, text[tokens[first].start() : tokens[last].end()]))
    return found


def find_days(text: str) -> list[Day]:
    """The days in a message, without AI, in the order they appear."""
    days = []
    for name, words in _find(DAYS, text):
        if name == "yesterday":
            # Day has no value for yesterday. "date" is safe, because a date without a number counts as not named.
            days.append(Day(word=words, means="date", when="past"))
        else:
            days.append(Day(word=words, means=name, when="future"))
    return days


def find_slot(text: str) -> tuple[Slot, str] | None:
    """The time of day and the exact words that say it. None if there is none, or if there are two different ones."""
    # Words come first, because in "8 baje subah" only the word tells that 8 is in the morning.
    found = _find(SLOTS, text) or [(_slot_at(words), words) for _, words in _find(CLOCK, text)]
    return found[0] if len({slot for slot, _ in found}) == 1 else None


def time_words(text: str) -> list[str]:
    """The exact words of every time in the message: "shaam" and "7 baje ke baad"."""
    return [words for table in (SLOTS, CLOCK) for _, words in _find(table, text)]


def named_day(text: str) -> str | None:
    """The day in words that the AI could not see but takes for a day, such as "mangal ko"."""
    known = [day.means for day in find_days(text)]
    known += [SHORT_DAYS[word] for word in _translate(text) if word in SHORT_DAYS]
    return known[0] if known else None


def _slot_at(words: str) -> Slot:
    """The slot of a clock time, such as "after 6" or "12 baje se pehle"."""
    english = " ".join(_translate(words))
    hours = re.findall(r"(?<![\d:.])\d+", english)  # without the minutes of 6:30
    hour = int(hours[-1]) % 12
    if "pm" in english or ("am" not in english and hour < 9):
        hour += 12
    if "before" in english or len(hours) == 2:
        hour -= 1  # "before 12" and "10-12" end at 12, so they are in the morning
    return next((slot for slot, end in SLOT_ENDS.items() if hour < end.hour), "evening")


@dataclass(frozen=True)
class Plan:
    """What we offer. Nothing is booked before the customer says yes to it."""

    day: date | None  # None: the customer named no day we understand
    slot: Slot | None  # None: we still have to ask for the time of day
    note: Literal["sunday", "too_far", "passed"] | None = None  # why we offer another day than they asked for
    other_day: date | None = None  # only after midnight: the other day the word could mean


def now_ist() -> datetime:
    return datetime.now(IST)


def open_slots(day: date, now: datetime) -> list[Slot]:
    """The slots of that day that have not ended yet. The TMS does not check this, so we do."""
    return [slot for slot, end in SLOT_ENDS.items() if now < datetime.combine(day, end, IST)]


def allowed_days(now: datetime) -> list[date]:
    """Today, if a slot is left, and the next 3 days. Never a Sunday."""
    today = now.astimezone(IST).date()
    days = [today + timedelta(days=ahead) for ahead in range(4)]
    return [day for day in days if day.weekday() != 6 and open_slots(day, now)]


def delivery_times(now: datetime) -> list[tuple[date, Slot]]:
    """Every day and slot that can still be booked, for the desk to pick from."""
    return [(day, slot) for day in allowed_days(now) for slot in open_slots(day, now)]


def plan_delivery(days: list[Day], slot: Slot | Literal["any"] | None, now: datetime) -> Plan:
    """Take the first day that is allowed as it is. If there is none, move the first one."""
    now = now.astimezone(IST)
    possible = [day for day in allowed_days(now) if slot in (None, "any") or slot in open_slots(day, now)]

    named = [_correct(day) for day in days if day.is_wanted]
    named.sort(key=lambda day: day.means == "soonest")  # last, because "asap, by tomorrow" names tomorrow
    asked = [(day.means, _asked_date(day, now.date(), possible[0])) for day in named]
    asked = [(means, wanted) for means, wanted in asked if wanted]
    if slot == "any" and not asked:
        asked = [("soonest", possible[0])]
    if not asked:
        return Plan(None, slot)

    means, wanted = next((pair for pair in asked if pair[1] in possible), asked[0])
    day, note = _move(wanted, possible)
    other_day = None
    if now.hour < 5 and means in ("tomorrow", "day_after_tomorrow"):
        # Just after midnight, many people say "tomorrow" for the day that has just begun.
        day_before = wanted - timedelta(days=1)
        other_day = day_before if day_before in possible else None
    return Plan(day, open_slots(day, now)[0] if slot == "any" else slot, note, other_day)


def _correct(day: Day) -> Day:
    """The word table wins over the AI. If the word is not in the table, we trust the AI."""
    known = find_days(day.word)
    return day if not known or day.means in [other.means for other in known] else known[0]


def _asked_date(day: Day, today: date, first: date) -> date | None:
    """The date the customer means, even if we cannot deliver then. None if we cannot read it."""
    if day.means == "date":
        return _read_date(day.word, today)
    if day.means in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(day.means) - today.weekday()) % 7)
    if day.means in DAYS_AHEAD:
        return today + timedelta(days=DAYS_AHEAD.index(day.means))
    return first if day.means == "soonest" else date.max  # "later" is too far for us, whatever the day


def _read_date(word: str, today: date) -> date | None:
    """The next date with this number, today included. None if there is no number or no such date."""
    word = re.sub(r"\[[A-Z]+\d+\]", "", word)  # the 1 in [UNKNOWN1] is not a date
    english = " ".join(_translate(word)).replace("christmas", "25 month12")
    number = re.search(r"\b\d{4}\W\d+\W(\d+)", english) or re.search(r"\b(\d+)", english)  # 2026-12-25, or 25
    month = re.search(r"month(\d+)", english) or re.search(r"\d[-/.](\d+)", english)  # 25 dec, or 25/12
    for ahead in range(366):
        day = today + timedelta(days=ahead)
        if number and day.day == int(number[1]) and (not month or day.month == int(month[1])):
            return day
    return None


def _move(wanted: date, possible: list[date]) -> tuple[date, str | None]:
    """The day we can offer instead, and why. A wanted day that is possible stays as it is."""
    if wanted in possible:
        return wanted, None
    if wanted.weekday() == 6:  # Sunday
        return next((day for day in possible if day > wanted), possible[-1]), "sunday"
    if wanted > possible[-1]:
        return possible[-1], "too_far"
    return possible[0], "passed"
