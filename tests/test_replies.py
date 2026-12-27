"""The fixed texts, the facts we put into them, and the check for words about money."""

import re
import unicodedata
from datetime import date, timedelta

import pytest

from app.replies import day_text, promises_money, say, slot_text
from app.texts import TEXTS

LANGUAGES = ["en", "hi", "hinglish", "ta"]

# The facts that each text needs. The code that sends the messages relies on exactly these names.
KEYS_WITH = {
    "brand": "open_day_missed open_day_later open_address open_address_pincode open_address_house "
    "open_address_landmark open_refused open_not_ordered ask_deliver_or_return confirm_return status off_topic "
    "returned reminder team_address team_online team_return",
    "brand languages": "only_languages",
    "brand amount": "open_cash",
    "amount": "ask_payment line_online keep_cash",
    "days": "ask_day",
    "day slots": "ask_slot",
    "day slot": "line_delivery already",
    "other_day": "late_night",
    "pincode": "ask_city bad_pincode not_served",
    "city old_city": "other_city",
    "address": "line_address",
    "items name": "parcel_is",
    "note": "line_note",
    "": "hello stop_hint ask_address ask_house ask_landmark ask_pincode ask_other_pincode sunday too_far passed no_money_off bot unclear "
    "please_check is_this_right what_to_change done link_comes stopped thanks close_politely to_team saved_waiting "
    "other_language menu menu_yes menu_no menu_again menu_back menu_cash menu_team address_example note_left_out",
}
FACTS = {key: facts.split() for facts, keys in KEYS_WITH.items() for key in keys.split()}

# The longest brand, the highest amount and the most days we can have in the pilot.
MONDAY = date(2026, 12, 21)
EXAMPLE = {
    "brand": "Bombay Shaving Co",
    "amount": 1649,
    "day": MONDAY,
    "other_day": MONDAY + timedelta(days=1),
    "days": [MONDAY + timedelta(days=n) for n in range(4)],
    "slot": "afternoon",
    "slots": ["morning", "afternoon", "evening"],
    "pincode": "400013",
    "city": "Coimbatore",
    "old_city": "Hyderabad",
    "languages": LANGUAGES,
    "address": "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, 400013",
    "name": "Lakshminarayanan",
    "items": "Bluetooth Earbuds",
    "note": "The lift is not working, please use the stairs",
}

# The texts


def test_every_text_exists_in_all_languages_with_the_same_facts():
    assert set(TEXTS) == set(FACTS)
    for key, by_language in TEXTS.items():
        assert list(by_language) == LANGUAGES, key
        for text in by_language.values():
            assert sorted(re.findall(r"{(\w+)}", text)) == sorted(FACTS[key]), text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_every_text_can_be_filled_in_and_has_no_forbidden_word(lang):
    for key in TEXTS:
        message = say(key, lang, **EXAMPLE)
        assert not re.search(r"[{}]|None", message), message
        assert not promises_money(message), message


@pytest.mark.parametrize("lang", LANGUAGES)
def test_messages_and_sentences_are_short(lang):
    for key in TEXTS:
        message = say(key, lang, **EXAMPLE)
        if key.startswith("open_"):
            message += "\n" + say("stop_hint", lang)
        assert len(message) < 300, message
        assert max(len(sentence.split()) for sentence in re.split(r"[.!?।]\s", message)) <= 18, message


@pytest.mark.parametrize(
    "lang, script", [("en", "LATIN"), ("hi", "DEVANAGARI"), ("hinglish", "LATIN"), ("ta", "TAMIL")]
)
def test_each_language_uses_its_own_script(lang, script):
    for key in TEXTS:
        # Our name stays as it is, and so do the two words that customers type.
        text = re.sub(r"{\w+}|Dellivery|STOP|TEAM", "", TEXTS[key][lang])
        letters = [c for c in text if unicodedata.category(c)[0] in "LM"]
        assert all(unicodedata.name(c).startswith(script) for c in letters), text
        assert all(c in "0123456789" for c in text if c.isdigit()), text


def test_every_opening_names_dellivery():
    for key in TEXTS:
        if key.startswith("open_"):
            assert all("Dellivery" in text for text in TEXTS[key].values()), key


def test_yes_no_questions_show_both_answers():
    answers = {"en": ("YES", "NO"), "hi": ("हाँ", "नहीं"), "hinglish": ("Haan", "Nahi"), "ta": ("ஆம்", "இல்லை")}
    for key in ["open_refused", "open_not_ordered", "open_cash", "ask_deliver_or_return", "is_this_right"]:
        for lang, (yes, no) in answers.items():
            assert yes in TEXTS[key][lang] and no in TEXTS[key][lang], key


def test_stop_and_team_are_the_same_words_in_every_language():
    for lang in LANGUAGES:
        assert "STOP" in TEXTS["stop_hint"][lang]
        assert "STOP" in TEXTS["close_politely"][lang] and "TEAM" in TEXTS["close_politely"][lang]


def test_no_links_mail_addresses_phone_numbers_or_clock_times():
    unwanted = re.compile(r"http|www|@|\d{7}|\d[:.]\d|\d ?(am|pm|baje|बजे|மணி)", re.IGNORECASE)
    for by_language in TEXTS.values():
        for text in by_language.values():
            assert not unwanted.search(text), text


def test_no_other_text_sounds_as_if_the_change_is_saved():
    finished = {"en": "Done|booked", "hi": "हो गया|बुक है", "hinglish": "Ho gaya|book hai", "ta": "முடிந்தது|பதிவு"}
    for lang, words in finished.items():
        keys = {key for key in TEXTS if re.search(words, TEXTS[key][lang])}
        assert keys == {"done", "returned", "already"}


# The facts


def test_facts_are_written_in_the_language_of_the_text():
    facts = {"day": date(2026, 12, 26), "slot": "evening"}
    assert [say("line_delivery", lang, **facts) for lang in LANGUAGES] == [
        "Delivery: Saturday, 26 December, evening",
        "डिलीवरी: शनिवार, 26 दिसंबर, शाम",
        "Delivery: Shanivaar, 26 December, shaam",
        "டெலிவரி: சனிக்கிழமை, 26 டிசம்பர், மாலை",
    ]
    assert say("line_online", "en", amount=399) == "Online payment: ₹399"


@pytest.mark.parametrize(
    "lang, names",
    [
        ("en", "Monday Tuesday Wednesday Thursday Friday Saturday Sunday"),
        ("hi", "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार"),
        ("hinglish", "Somvaar Mangalvaar Budhvaar Guruvaar Shukravaar Shanivaar Ravivaar"),
        ("ta", "திங்கட்கிழமை செவ்வாய்க்கிழமை புதன்கிழமை வியாழக்கிழமை வெள்ளிக்கிழமை சனிக்கிழமை ஞாயிற்றுக்கிழமை"),
    ],
)
def test_all_seven_weekdays(lang, names):
    week = [MONDAY + timedelta(days=n) for n in range(7)]
    assert [day_text(day, lang).split(",")[0] for day in week] == names.split()


@pytest.mark.parametrize(
    "lang, names",
    [
        ("en", "January February March April May June July August September October November December"),
        ("hi", "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर"),
        ("hinglish", "January February March April May June July August September October November December"),
        ("ta", "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்"),
    ],
)
def test_all_twelve_months(lang, names):
    assert [day_text(date(2026, month, 5), lang).split()[-1] for month in range(1, 13)] == names.split()
    assert ", 5 " in day_text(date(2026, 1, 5), lang)


@pytest.mark.parametrize(
    "lang, one, two, three",
    [
        ("en", "morning", "morning or evening", "morning, afternoon or evening"),
        ("hi", "सुबह", "सुबह या शाम", "सुबह, दोपहर या शाम"),
        ("hinglish", "subah", "subah ya shaam", "subah, dopahar ya shaam"),
        ("ta", "காலை", "காலை அல்லது மாலை", "காலை, மதியம் அல்லது மாலை"),
    ],
)
def test_slots_and_lists(lang, one, two, three):
    assert slot_text("morning", lang) == one
    for slots, expected in [
        (["morning"], one),
        (["morning", "evening"], two),
        (["morning", "afternoon", "evening"], three),
    ]:
        assert say("ask_slot", lang, day=MONDAY, slots=slots).endswith(f": {expected}?")
    assert three in say("ask_day", lang, days=[MONDAY])  # this text names the slots itself


def test_days_are_joined_in_the_same_way():
    message = say("ask_day", "en", days=EXAMPLE["days"][:3])
    assert message.startswith("We can come on Monday 21 December, Tuesday 22 December or Wednesday 23 December. ")


def test_an_address_is_put_in_unchanged():
    assert say("line_address", "en", address="B-17 {brand}, गली 4") == "Address: B-17 {brand}, गली 4"


def test_a_missing_fact_raises_an_error():
    for key, facts in FACTS.items():
        for missing in facts:
            others = {name: value for name, value in EXAMPLE.items() if name != missing}
            with pytest.raises(KeyError):
                say(key, "en", **others)


@pytest.mark.parametrize("key, facts", [("line_address", {"address": ""}), ("ask_day", {"days": []})])
def test_an_empty_fact_raises_an_error(key, facts):
    with pytest.raises(ValueError):
        say(key, "en", **facts)


def test_an_unknown_text_raises_an_error():
    with pytest.raises(KeyError):
        say("no_such_text", "en")


# The check for words about money


def test_finds_words_about_money():
    texts = (
        "You will get a refund|REFUNDED!|two discounts|20% off|20 % OFF|10 per cent off|cashback|Cash-back|It is FREE."
        "|free delivery|_free_|𝗙𝗥𝗘𝗘|fr\u200bee|a special offer|we offered it|compensation|guaranteed|I promise"
        "|your money back|chhoot milegi|Muft delivery|paise wapas|paisa vapas milega|vaada karte hain"
        "|रिफंड मिलेगा|रिफ़ंड|10% की छूट।|डिस्काउंट|मुफ्त|मुफ़्त डिलीवरी|फ्री!|फ़्री|पैसे वापस"
        "|कैशबैक|ऑफ़र|मुआवज़ा|गारंटी|वादा"
        "|தள்ளுபடி|தள்ளுபடியை|இலவசம்|இலவசமாக|ரீஃபண்ட்|ரீஃபண்டு|கேஷ்பேக்|டிஸ்கவுண்ட்|சலுகைகள்|ஆஃபர்|ஃப்ரீ"
        "|இழப்பீடு|உத்தரவாதம்|வாக்குறுதி|பணத்தைத் திருப்பி"
    )
    assert [text for text in texts.split("|") if not promises_money(text)] == []


def test_leaves_harmless_words_alone():
    texts = (
        "freeze|deep freezer|Freedom Park|Freeganj, Agra|coffee|Post Office Road|Flat 5, off Carter Road"
        "|100% cotton shop|a compromise|Mufti Mohalla|Shaniwar Wada, Pune|chhota ghar|chutney"
        "|parcel wapas bhej dijiye|paise ready rakhiye"
        "|पार्सल वापस भेज दें|पैसे तैयार रखें|फ्रीजर|फ्रीडम पार्क|मुफ्ती मोहल्ला|छूटी हुई गाड़ी|ऑफ़िस के पास"
        "|பார்சலைத் திருப்பி அனுப்புங்கள்|பணம் தயார்|ஃப்ரீசர்|ப்ரீ ஸ்கூல்|போஸ்ட் ஆபீஸ்|உத்தரவு"
    )
    assert [text for text in texts.split("|") if promises_money(text)] == []


def test_a_customer_cannot_make_us_repeat_such_a_word():
    for lang in LANGUAGES:
        assert promises_money(say("line_address", lang, address="House 12, Free Delivery, Gandhi Road"))
