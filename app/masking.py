"""Hides personal data before a message goes to an AI, and puts it back afterwards.

A word may leave our server only if it is on a list of harmless words (app/safe_words). Everything
else becomes a placeholder. So a name or a street that we have never seen is hidden too.
"""

import re
from collections import Counter
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from typing import Literal

FOLDER = Path(__file__).with_name("safe_words")
NATIVE_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "0123456789" * 2)


class WordList:
    """The words of one file. "அனுப்ப*" stands for every word that starts like this."""

    def __init__(self, words: list[str]):
        self.words = {word for word in words if not word.endswith("*")}
        self.starts = tuple(word[:-1] for word in words if word.endswith("*"))

    def __contains__(self, word: str) -> bool:
        return word in self.words or word.startswith(self.starts)


def _read(name: str) -> list[str]:
    lines = (FOLDER / f"{name}.txt").read_text(encoding="utf-8").splitlines()
    return [word for line in lines if not line.startswith("#") for word in line.split()]


SAFE = {name: WordList(_read(name)) for name in ("en", "hinglish", "tamil_latin", "hi", "ta")}
LATIN_WORDS = sorted(SAFE["en"].words | SAFE["hinglish"].words)
PLACES = WordList([word.lstrip("+") for word in _read("address_words")])
STREETS = WordList([word[1:] for word in _read("address_words") if word.startswith("+")])
NOTE_WORDS = WordList([word.lstrip("+") for word in _read("note_words")])
NOTE_HINTS = WordList([word[1:] for word in _read("note_words") if word.startswith("+")])
CITIES = set(
    "mumbai bombay delhi noida gurgaon gurugram bengaluru bangalore jaipur pune coimbatore lucknow hyderabad chennai madras "
    "patna kolkata ahmedabad surat nagpur indore bhopal kanpur thane kochi mysore mysuru madurai vizag vadodara nashik "
    "मुंबई दिल्ली बेंगलुरु बैंगलोर जयपुर पुणे लखनऊ हैदराबाद चेन्नई पटना कोलकाता अहमदाबाद नागपुर इंदौर भोपाल कानपुर "
    "சென்னை கோயம்புத்தூர் கோவை மும்பை டெல்லி பெங்களூரு பெங்களூர் ஹைதராபாத் மதுரை".split()
)

# The words that point to a landmark. In English it comes after them, in our other languages before them.
LANDMARK_FOLLOWS = set("near nearby opposite opp behind beside landmark लैंडमार्क லேண்ட்மார்க்".split())
AFTER_KE = set(
    "paas pas pass saamne samne peeche piche pichhe peechhe bagal nazdeek opposite पास सामने पीछे बगल नज़दीक नजदीक".split()
)
LANDMARK_BEFORE = WordList(
    "அருகில்* அருகே பக்கத்தில்* பக்கத்துல* பக்கம் எதிரில்* எதிரே எதிர்ல பின்னால்* பின்னாடி* முன்னாடி* "
    "pakkathula pakathula aruge arugil edhiril edhire ethirla pinnadi".split()
)
# Small words, day words and people never belong to the name of a street or a landmark.
NOT_A_NAME = set(
    "a an the is are was am i it its it's in at on of to for from and or but not no my our your his her this that there here you me we "
    "please pls come bring deliver send call today tomorrow day morning afternoon evening night after before wrong right correct "
    "new address pincode pin code house brother wife husband driver friend neighbour neighbor guard "
    "hai h hain tha the ka ki ke ko k se pe par me mein main mai aur ya wala wali yeh ye wo woh mera meri mere hamara hamare aapka aapke "
    "nahi mat koi kuch none any haan ghar kal aaj parso subah dopahar shaam sham raat aana aao bhej bhejo lao bhai bhaiya papa mummy pata galat sahi naya "
    "है हैं था का की के को से पर में और या यह वह मेरा मेरी मेरे हमारा नहीं मत कोई हाँ घर कल आज परसों सुबह दोपहर शाम रात भाई पता गलत सही नया पिनकोड "
    "நாளை நாளைக்கு இன்று காலை மதியம் மாலை இரவு என் எங்கள் வீடு வீட்டு முகவரி தவறு இல்லை இல்ல எதுவும் ஒன்றும் இது ஆம் வாங்க வாருங்கள் "
    "naalai naalaikku kaalai madhiyam maalai en enga veedu illa vaanga mugavari".split()
)
SKIPPED_AFTER_LANDMARK = set("is the a an hai my mera है".split())

# "nine eight double seven": a phone number or a pincode in words. We write it in digits, so it is hidden like one.
DIGIT_WORDS = {
    "0": "zero shunya शून्य பூஜ்யம் poojyam", "1": "one ek एक ஒன்று onnu", "2": "two do दो இரண்டு rendu",
    "3": "three teen तीन மூன்று moonu", "4": "four char chaar चार நான்கு naalu", "5": "five paanch panch पांच पाँच ஐந்து anju",
    "6": "six che chhe chhah छह छः छे ஆறு aaru", "7": "seven saat सात ஏழு ezhu", "8": "eight aath आठ எட்டு ettu",
    "9": "nine nau नौ ஒன்பது onbadhu ombodhu",
}  # fmt: skip
DIGITS = {word: digit for digit, words in DIGIT_WORDS.items() for word in words.split()}
ONE_DIGIT = f"(?:(?:double |triple )?(?:{'|'.join(DIGITS)}))"
SPOKEN_NUMBER = re.compile(rf"(?<!\S)(?:{ONE_DIGIT}[\s,-]+){{4,}}{ONE_DIGIT}(?![^\s.,!?।])", re.IGNORECASE)

PATTERNS = [
    ("EMAIL", r"\S+@\S+|https?://\S+|www\.\S+"),  # UPI ids look like email addresses
    ("PHONE", r"(?<!\d)(?:\+?91[\s-]{0,2}|0)?[6-9](?:[\s-]?\d){9}(?!\d)"),
    ("PINCODE", r"(?<!\d)(?:\d{3}[ -]?\d{3}|\d(?: \d){5}|\d{5}|\d{7})(?!\d)"),
    ("PINCODE", r"(?<=pin )\d{3,8}|(?<=pincode )\d{3,8}|(?<=पिनकोड )\d{3,8}|(?<=பின்கோடு )\d{3,8}"),
]
# "28 decemeber": the month next to a number, with a typing mistake. The short names are too close to other words.
MONTHS = ["january", "february", "september", "october", "november", "december"]
DAY_AND_WORD = re.compile(r"(\b\d\d?(?:st|nd|rd|th)? )([a-z]{6,})", re.IGNORECASE)
# A place with a name, as in "durga mandir", is a landmark. "Temple Street" and "House 12, Temple View" are not.
LANDMARKS = set(
    "mandir temple masjid mosque church gurudwara dargah school college hospital मंदिर मस्जिद चर्च गुरुद्वारा स्कूल कॉलेज अस्पताल kovil koil palli".split()
)
# The AI needs these numbers: dates, clock times, amounts, and how many days or times.
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
USEFUL_NUMBERS = re.compile(
    r"\d\d?(?:[:.]\d\d)? ?(?:(?:-|to|se|से) ?\d\d? ?)?(?:[ap]\.?m\b|ba?je|बजे|o'?clock|mani|மணி)"
    r"|(?:after|before|by|till|until|around|from|between) \d\d?(?:[:.]\d\d)?(?: ?(?:-|to|and) ?\d\d?)?(?!\d)"
    r"|\bat \d\d?(?=\s*(?:[,.!?]|$))|\d\d? (?:ke baad|se pehle|के बाद|से पहले)"
    rf"|\d\d?(?:st|nd|rd|th|ஆம்|ம்)? ?(?:of )?(?:{MONTH}|ta+r[ie]+kh?|date|तारी|தேதி|the[dt]hi)|{MONTH} \d\d?(?!\d)"
    r"|\d\d?(?:st|nd|rd|th)(?= ?(?:$|[.,!?]|ko\b|को|evening|morning|afternoon|time|attempt|delivery))"
    r"|\d\d?[/.-]\d\d?[/.-]\d{2,4}|\d{4}-\d\d-\d\d"
    r"|(?:\d ?(?:-|to|ya|or) ?)?\d+ ?(?:days?|din|दिन|நாள|நாட்|hours?|hrs?|ghant|घंट|min|मिनट|times?\b|baar|बार|weeks?|haft|people|log\b|calls?\b)"
    # 24/12 with a time of day. Alone it can be a house number.
    r"|\d\d?/(?:1[0-2]|0?[1-9])(?= (?:morning|afternoon|evening|subah|dopahar|shaam|sham|ko\b|को))|\d\d? ?ish\b"
    r"|(?:₹|\brs\.? ?|\binr ?)\d[\d,]*|\d[\d,]* ?(?:%|percent|प्रतिशत|rs\b|rupee|rupa[yi]|रुप|ரூபா|/-)",
    re.IGNORECASE,
)
LETTER = r"[\w'’\u0900-\u0963\u0966-\u0dff\u200c\u200d]"  # \w alone cuts Hindi and Tamil words at their vowel signs
WORD = re.compile(rf"\[[A-Z]+\d+\]|(?:[A-Za-z]{{1,2}}[-/])?\d{LETTER}*(?:[-/]\d*[A-Za-z]?\d*)*|{LETTER}+")


@dataclass(frozen=True)
class Masked:
    text: str  # what the AI may see
    hidden: dict[str, str]  # for example {"[PINCODE1]": "560038"}


@dataclass
class Word:
    text: str
    start: int
    end: int
    kind: str  # safe, place, street, unknown, number, city, landmark or done
    starts_new: bool = False  # it does not belong to the hidden words before it


def mask(text: str) -> Masked:
    text = DAY_AND_WORD.sub(_with_the_right_month, text.translate(NATIVE_DIGITS))
    text = SPOKEN_NUMBER.sub(_in_digits, text)
    hidden, count = {}, Counter()

    def hide(kind: str, original: str) -> str:
        count[kind] += 1
        mark = f"[{kind}{count[kind]}]"
        hidden[mark] = re.sub(r"\s*\n\s*", ", ", original)  # an address typed in several lines becomes one line
        return mark

    for kind, pattern in PATTERNS:
        text = re.sub(pattern, lambda found, kind=kind: hide(kind, found.group()), text, flags=re.IGNORECASE)

    shown, copied_until = [], 0
    for group in _groups(_words(text), text):
        kind = _kind_of(group)
        if kind is None:
            continue
        start, end = group[0].start, group[-1].end
        correct = [_spelled_right(word.text) for word in group] if kind == "UNKNOWN" else [None]
        # A typing mistake is replaced by the word from our list, so the AI understands it.
        shown += [text[copied_until:start], " ".join(correct) if all(correct) else hide(kind, text[start:end])]
        copied_until = end
    return Masked("".join(shown) + text[copied_until:], hidden)


def _in_digits(found: re.Match) -> str:
    digits, times = "", 1
    for word in re.split(r"[\s,-]+", found.group().lower()):
        if word in ("double", "triple"):
            times = 2 if word == "double" else 3
        else:
            digits, times = digits + DIGITS[word] * times, 1
    return digits


def _with_the_right_month(found: re.Match) -> str:
    close = get_close_matches(found[2].lower(), MONTHS, n=1, cutoff=0.85)
    return found[1] + (close[0] if close else found[2])


def has_landmark(street: str) -> bool:
    """Is a landmark in it, although the customer did not write "near"?"""
    words = [(found.group().lower(), found.end()) for found in WORD.finditer(street)]
    for (before, end), (name, name_end), (after, _) in zip(words, words[1:], words[2:] + [("", 0)]):
        named = before not in PLACES and not any(char.isdigit() for char in before) and "," not in street[end:name_end]
        if name in LANDMARKS and named and after not in STREETS:
            return True
    return False


def restore(text: str, hidden: dict[str, str]) -> str:
    """Put the real words back in place of the placeholders."""
    return re.sub(r"\[[A-Z]+\d+\]", lambda mark: hidden.get(mark.group(), mark.group()), text)


def _words(text: str) -> list[Word]:
    """Split the text and decide for each word on its own, then look at its neighbours."""
    useful = [found.span() for found in USEFUL_NUMBERS.finditer(text)]
    words = []
    for found in WORD.finditer(text):
        kind = _kind_alone(found.group())
        if kind == "number" and any(start <= found.start() < end for start, end in useful):
            kind = "safe"
        words.append(Word(found.group(), found.start(), found.end(), kind))

    for i, word in enumerate(words):
        before, after = words[i - 1] if i else None, words[i + 1] if i + 1 < len(words) else None
        name = word.text.lower()
        # "No" is part of the address in "house no" and "no 14". "H no 12" is short for house number.
        if name in ("no", "number", "num", "नंबर", "नं", "எண்"):
            if before and before.kind == "place" or after and after.kind == "number":
                word.kind = "place"
                if before and before.text.lower() in ("h", "f", "d"):
                    before.kind = "place"
        if word.kind == "city" and after and after.kind == "street":
            word.kind = "unknown"  # "Delhi Road" is a street
        if word.kind == "street":  # "Old Market Road": the words before it belong to the name
            for j in range(i - 1, max(i - 3, -1), -1):
                other = words[j]
                in_name = j > 0 and words[j - 1].kind == "number"  # "31 Morning Star Society"
                if other.text.lower() in NOT_A_NAME and not in_name or _gap(text, other, words) or other.kind == "done":
                    break
                other.kind = "unknown" if other.kind == "safe" else other.kind
        _find_landmark(text, words, i)
    return words


def _find_landmark(text: str, words: list[Word], i: int) -> None:
    """If word i is "near" or "ke paas", hide the landmark next to it, also if it has ordinary words."""
    name, landmark = words[i].text.lower(), []
    before = [word.text.lower() for word in words[:i]]
    if before[-1:] and before[-1] in ("bilkul", "ekdum", "theek", "बिल्कुल", "एकदम", "ठीक"):
        before.pop()  # "ke bilkul paas"
    if name in LANDMARK_FOLLOWS or name == "to" and before[-1:] == ["next"]:
        words[i].kind = "safe"
        for word in words[i + 1 : i + 7]:
            if not landmark and word.text.lower() in SKIPPED_AFTER_LANDMARK:
                continue
            if word.kind == "done" or word.text.lower() in NOT_A_NAME:
                break
            landmark.append(word)
            if _gap(text, word, words):
                break
    elif name in LANDMARK_BEFORE or name in AFTER_KE and before[-1:] and before[-1] in ("ke", "k", "के"):
        words[i].kind = "safe"
        first = i if name in LANDMARK_BEFORE else len(before) - 1
        for word in reversed(words[:first]):
            if (
                word.kind in ("done", "landmark")
                or word.text.lower() in NOT_A_NAME
                or landmark
                and _gap(text, word, words)
            ):
                break
            landmark.insert(0, word)
        if len(landmark) > 4 or any(word.kind == "number" for word in landmark):
            landmark = landmark[-2:]  # nobody typed a comma. Most landmarks have two words, like "SBI ATM"
    for word in landmark:
        word.kind = "landmark"
    if landmark:
        landmark[0].starts_new = True
        after = words.index(landmark[-1]) + 1
        if after < len(words):
            words[after].starts_new = True


def _kind_alone(word: str) -> str:
    name = word.lower().replace("’", "'")
    if word.startswith("["):
        return "done"  # a placeholder from PATTERNS
    if any(char.isdigit() for char in name) and not _is_safe(name):  # "2moro" is safe
        return "number"
    if name in CITIES:
        return "city"
    if name in STREETS:
        return "street"
    if name in PLACES:
        return "place"
    return "safe" if _is_safe(name) else "unknown"


def _is_safe(name: str) -> bool:
    # "pleaseee" and "sooon": three times the same letter is only a feeling
    forms = {name, re.sub(r"(.)\1{2,}", r"\1\1", name), re.sub(r"(.)\1{2,}", r"\1", name)}
    return any(form in words for form in forms for words in SAFE.values())


def _gap(text: str, word: Word, words: list[Word]) -> bool:
    """Is there a comma, a new line or the end of a sentence after this word?"""
    after = words.index(word) + 1
    return after < len(words) and re.search(r"[,.;:!?।\n]", text[word.end : words[after].start]) is not None


def _groups(words: list[Word], text: str) -> list[list[Word]]:
    """Neighbours that are not safe become one group, also across commas and new lines."""
    groups, previous = [], None
    for word in words:
        if word.kind in ("safe", "done"):
            previous = None
            continue
        between = text[previous.end : word.start] if previous else ""
        new_sentence = re.search(r"[!?।:;]|\.\s", between) and previous.text.lower() not in (
            "no",
            "h",
            "rd",
            "st",
            "opp",
        )
        if previous is None or word.starts_new or new_sentence or "city" in (word.kind, previous.kind):
            groups.append([])
        groups[-1].append(word)
        previous = word
    return groups


def _kind_of(group: list[Word]) -> str | None:
    """The name of the placeholder, or None if the AI may see these words."""
    kinds = {word.kind for word in group}
    long_number = any(word.kind == "number" and len(word.text) > 2 for word in group)
    if kinds == {"city"}:
        return "CITY"
    if "landmark" in kinds:
        return "LANDMARK"
    if kinds == {"number"}:
        return "NUMBER" if long_number else None  # "2" can be an answer to our list
    if kinds == {"place"} or kinds == {"street"} and len(group) == 1:
        return None  # "house no is missing". But "Station Road" is a name
    return "UNKNOWN" if kinds == {"unknown"} else "ADDRESS"


def _spelled_right(word: str) -> str | None:
    """The word from our list that the customer meant, for example "evning" -> "evening"."""
    if len(word) < 6 or not word.isascii():
        return None  # short names are too close to ordinary words: "Divya" and "diya"
    close = get_close_matches(word.lower(), LATIN_WORDS, n=1, cutoff=0.92)
    return close[0] if close and close[0][0] == word[0].lower() else None


# Words that people use in every language. They say nothing about the language of a message.
IN_EVERY_LANGUAGE = set(
    "ok okay okey k yes yeah no hi hello hey sorry please pls plz thanks thank thankyou stop team right correct fine sure "
    "pincode pin code address number landmark near opposite upi online cash card link payment parcel order delivery deliver "
    "courier phone call message sms whatsapp sir madam cancel return refund discount offer office time am pm urgent bro "
    "done perfect great good problem match score cricket customer care service company update status otp cod slot free today".split()
)
MARATHI = set("आहे आहेत नाही मला माझा माझी माझे उद्या पाहिजे आणि तुम्ही आम्ही काय करा होते झाले सकाळी संध्याकाळी नको".split())


def detect_language(text: str) -> Literal["en", "hi", "hinglish", "ta", "other"] | None:
    """The language of a message, or None if it proves nothing, like "OK" or an address alone."""
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    if re.search(r"[\u0600-\u06ff\u0980-\u0b7f\u0c00-\u0dff]", text):
        return "other"  # Bengali, Gujarati, Telugu, Kannada and more, by their letters
    shown = [word.lower() for word in WORD.findall(mask(text).text) if not word.startswith("[")]
    if re.search(r"[\u0900-\u097f]", text):
        return "other" if MARATHI & set(WORD.findall(text)) else "hi"
    proof = Counter()
    for word in shown:
        known_in = [name for name in ("en", "hinglish", "tamil_latin") if word in SAFE[name]]
        if len(known_in) == 1 and word not in IN_EVERY_LANGUAGE and word not in PLACES:
            # Hindi and Tamil chats are full of English words, but not the other way round.
            proof[known_in[0]] += 1 if known_in[0] == "en" else 2
    if not proof:
        return None
    return {"en": "en", "hinglish": "hinglish", "tamil_latin": "ta"}[proof.most_common(1)[0][0]]
