"""The note for the courier, such as "leave it at the door" or "the lift is broken, take the stairs".

The words are the customer's own. An AI only shows us which words of the message they are, and the customer reads them
in our summary. Private details cannot get in: the AI sees the masked message, and an instruction with a hidden word
in it is left out. So is one about money, because a courier could read "no cash, already paid" as an order from us.
"""

import re
from difflib import SequenceMatcher

from app.form import Form
from app.masking import LETTER, NOTE_HINTS, NOTE_WORDS, WORD, Masked, restore
from app.replies import promises_money
from app.rules import NO, is_rude, words_of

A_WORD = re.compile(r"[^\s.,;:!?।]+")
LONGEST_NOTE = 200  # characters. A courier reads it at the door

NOT = NO | set("never dont don't without mat na मत ना न வேண்டாம் வேணாம் கூடாது vendam vendaam venda venaam koodathu".split())
MONEY = set(
    "cash cod pay paid payment prepaid money upi online amount price rupee rupees rs paisa paise nakad otp code password pin "
    "कैश नकद पैसा पैसे पेमेंट भुगतान रुपये रुपए ओटीपी कोड பணம் பணத்தை கேஷ் ரூபாய் ஓடிபி panam kaasu".split()
)


def text_for_note(masked: Masked, form: Form) -> str | None:
    """The message for the question about the note, or None if no word in it looks like a note.

    Words such as "elevator" are hidden in all other questions. Here the AI needs them, so we put those back. The day
    and the time are cut out, because `form` has them already: "leave it at the door tomorrow evening".
    """
    harmless = {
        mark: words for mark, words in masked.hidden.items() if all(word.lower() in NOTE_WORDS for word in WORD.findall(words))
    }
    text = restore(masked.text, harmless)
    for known in filter(None, [*(day.word for day in form.days), form.slot_word]):
        text = re.sub(rf"\s*(?<!\w){re.escape(known)}(?!{LETTER})(?: (?:ko|को)(?!{LETTER}))?", "", text, count=1, flags=re.IGNORECASE)
    text = text.strip(" .,;:!-")
    return text if any(word.lower() in NOTE_HINTS for word in WORD.findall(text)) else None


def note_from(pieces: list[str], text: str) -> tuple[str | None, bool]:
    """The note, and whether we had to leave a part of it out. `pieces` is what the AI has found in `text`."""
    found = [words for piece in pieces if (words := _as_written(piece, text))]
    allowed = [words for words in found if _may_be_passed_on(words)]
    note = ", ".join(dict.fromkeys(allowed))
    if len(note) > LONGEST_NOTE:
        return None, True
    return note or None, len(allowed) < len(found)


def _as_written(piece: str, text: str) -> str | None:
    """The piece as it stands in the message, or None if the AI made it up.

    A "not" or a hidden word right next to it belongs to it. Otherwise "don't leave it at the door" could become "leave
    it at the door", and "leave it with [UNKNOWN1]" could become "leave it with".
    """
    words, length = list(A_WORD.finditer(text)), len(A_WORD.findall(piece))
    if length < 2:
        return None  # one word alone, such as "come", tells the courier nothing
    places = [(words[i].start(), words[i + length - 1].end()) for i in range(len(words) - length + 1)]
    # The AI sometimes corrects a spelling, so nearly the same is enough. We take the customer's own words anyway.
    start, end = max(places, key=lambda place: _likeness(piece, text[slice(*place)]), default=(0, 0))
    if _likeness(piece, text[start:end]) < 0.9:
        return None
    while (before := re.search(r"(\S+)\s+$", text[:start])) and _belongs_to_it(before[1]):
        start = before.start()
    while (after := re.match(rf"\s+({A_WORD.pattern})", text[end:])) and _belongs_to_it(after[1]):
        end += after.end()
    return " ".join(text[start:end].split())


def _likeness(piece: str, words: str) -> float:
    """1.0 means the same words."""
    one, other = (" ".join(A_WORD.findall(part.lower())) for part in (piece, words))
    return SequenceMatcher(None, one, other, autojunk=False).ratio()


def _belongs_to_it(word: str) -> bool:
    return re.fullmatch(r"\[[A-Z]+\d+\]", word) is not None or word.lower().replace("’", "'") in NOT


def _may_be_passed_on(words: str) -> bool:
    about_money = MONEY & set(words_of(words)) or promises_money(words)
    return "[" not in words and not about_money and not is_rude(words)
