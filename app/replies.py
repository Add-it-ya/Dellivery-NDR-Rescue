"""Builds every message to a customer from the fixed texts in texts.py.

say             puts the facts into a text, written the way people read them in that language.
promises_money  is the last check before a message is sent. It finds words such as refund or discount.
"""

import re
import unicodedata
from datetime import date

from app.form import Language, Slot, Tone
from app.texts import CALL, TEXTS, TONES

WEEKDAYS = {
    "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
    "hi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split(),
    "hinglish": "Somvaar Mangalvaar Budhvaar Guruvaar Shukravaar Shanivaar Ravivaar".split(),
    "ta": "திங்கட்கிழமை செவ்வாய்க்கிழமை புதன்கிழமை வியாழக்கிழமை வெள்ளிக்கிழமை சனிக்கிழமை ஞாயிற்றுக்கிழமை".split(),
}
MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split(),
}
MONTHS["hinglish"] = MONTHS["en"]  # people type "26 December", also when they write Hindi
SLOTS = {
    "morning": {"en": "morning", "hi": "सुबह", "hinglish": "subah", "ta": "காலை"},
    "afternoon": {"en": "afternoon", "hi": "दोपहर", "hinglish": "dopahar", "ta": "மதியம்"},
    "evening": {"en": "evening", "hi": "शाम", "hinglish": "shaam", "ta": "மாலை"},
}
LANGUAGE_NAMES = {"en": "English", "hi": "हिन्दी", "hinglish": "Hinglish", "ta": "தமிழ்"}  # as their readers write them
OR = {"en": "or", "hi": "या", "hinglish": "ya", "ta": "அல்லது"}

# Words that no message may contain. We search a text that has one space on each side of every word,
# so " refund" finds all words that start with refund, and " free " finds free but not "freeze".
MONEY_WORDS = re.compile(
    " refund| discount| per ?cent off | cash ?back| money ?back| free | freebie| offer| compensat| guarant| promis"
    # Hindi in Latin letters. "wada" is missing on purpose, because Shaniwar Wada is a place in Pune.
    "| (chhoot|chhut|muft|vaada|waada) | (paise|paisa) (wapas|wapis|waapas|vapas|vapis)| garant| muavz| muawz"
    "| रिफंड| रिफण्ड| डिस्काउंट| कैश ?बैक| ऑफर| मुआवज| गारंटी| (छूट|मुफ्त|फ्री|वादा|वादे) | (पैसे|पैसा) (वापस|वापिस)"
    # Tamil. It often joins two words into one, so its own words have no space in front.
    "|தள்ளுபடி|இலவச|சலுகை|இழப்பீ|உத்தரவாத|வாக்குறுதி| (பணம்|பணத்தை|பணத்தைத்) (திரும்ப|திருப்பி)"
    "| (ரீ|ரி)ஃ?பண்ட| டிஸ்கவுண்ட| கேஷ் ?பேக்| ஆஃபர| கேரண்டி| ஃப்ரீ(யாக)? "
)


def say_on_call(key: str, said: int = 0, **facts) -> str:
    """One text for the ear, always in Hindi. `said` is how often we said it on this call: then we use other words."""
    texts = CALL[key]
    return _with_facts(texts[said % len(texts)], "hi", facts)


def say(key: str, lang: Language, tone: Tone = "neutral", **facts) -> str:
    """One text with its facts put in. An unknown key or a missing fact raises an error."""
    texts = TEXTS | TONES[tone]
    text = texts[key][lang].replace(TEXTS["hello"][lang], texts["hello"][lang])  # every first message begins with it
    return _with_facts(text, lang, facts)


def _with_facts(text: str, lang: Language, facts: dict) -> str:
    needed = re.findall(r"{(\w+)}", text)
    return text.format(**{name: _fact_text(name, facts[name], lang) for name in needed})


def day_text(day: date, lang: Language) -> str:
    return f"{WEEKDAYS[lang][day.weekday()]}, {day.day} {MONTHS[lang][day.month - 1]}"


def slot_text(slot: Slot, lang: Language) -> str:
    return SLOTS[slot][lang]


def promises_money(text: str) -> bool:
    """True if a message contains a word about money off or money back, in any of our languages."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("%", " percent ")  # NFKC reads 𝗙𝗥𝗘𝗘 as FREE
    text = re.sub("[\u093c\u200b-\u200d]", "", text)  # the dot in फ़्री, and characters that nobody can see
    # Letters (L), vowel signs (M) and numbers (N) stay. Everything else separates two words.
    words = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text).split()
    return bool(MONEY_WORDS.search(f" {' '.join(words)} "))


def _fact_text(name: str, value, lang: Language) -> str:
    """One fact, the way a customer reads it."""
    if not value:
        raise ValueError(f"The fact {name} is empty")  # a line such as "Address: " must never go out
    match name:
        case "day" | "other_day":
            return day_text(value, lang)
        case "days":
            return _one_of([day_text(day, lang).replace(",", "") for day in value], lang)
        case "slot":
            return slot_text(value, lang)
        case "slots":
            return _one_of([slot_text(slot, lang) for slot in value], lang)
        case "languages":
            return ", ".join(LANGUAGE_NAMES[name] for name in value)
        case "amount":
            return f"₹{value}"
    return value  # brand, pincode, city, old_city and address are shown as they are


def _one_of(choices: list[str], lang: Language) -> str:
    """["a", "b", "c"] becomes "a, b or c"."""
    *first, last = choices
    return f"{', '.join(first)} {OR[lang]} {last}" if first else last
