"""No personal data in a message to the AI, and everyday words stay readable."""

import json
import re
from pathlib import Path

import pytest

from app import rules
from app.dates import WORDS
from app.masking import detect_language, has_landmark, mask, restore

PILOT = Path(__file__).parent.parent / "pilot-pack"


def read(name):
    return [json.loads(line) for line in (PILOT / name).read_text("utf-8").splitlines()]


SAMPLES = read("sample_conversations.jsonl")


def test_sample_addresses_are_cut_out_exactly():
    for sample in SAMPLES:
        gold = sample["gold"]
        parts = [re.escape(gold[part]) for part in ("line1", "landmark") if part in gold] + [r"\b\d{5,6}\b"]
        for turn in sample["customer_turns"]:
            wanted = [found for part in parts for found in re.findall(part, turn)]
            assert sorted(mask(turn).hidden.values()) == sorted(wanted), turn


def test_sample_languages():
    for sample in SAMPLES:
        for turn in sample["customer_turns"]:
            assert detect_language(turn) in (sample["language"], None), turn


TEMPLATES = [
    "My name is {}, please come tomorrow evening",
    "mera naam {} hai, kal shaam ko aana",
    "मेरा नाम {} है, कल शाम को आइए",
    "என் பெயர் {}, நாளை மாலை வாங்க",
    "{} bol raha hu",
]


def test_no_name_phone_or_street_of_any_pilot_customer_gets_out():
    events = read("ndr_events.jsonl")
    secrets = {event["customer"]["name"] for event in events} | {event["address"]["line1"] for event in events}
    secrets |= {event["customer"]["phone"] for event in events[:300]}
    for secret in secrets:
        for template in TEMPLATES:
            seen = set(re.findall(r"[^\s,.]+", mask(template.format(secret)).text.lower()))
            assert not seen & (set(re.findall(r"[^\s,.]+", secret.lower())) - set(template.lower().split())), secret


@pytest.mark.parametrize(
    "text, shown",
    [
        ("flat 302 shanti apartments sector 21 sbi atm ke paas 400021 kal shaam ko aana",
         "[ADDRESS1] [LANDMARK1] ke paas [PINCODE1] kal shaam ko aana"),
        ("H.No. 45/2, Gali No. 3, Laxmi Nagar, opposite metro station, Delhi 110092",
         "[ADDRESS1], opposite [LANDMARK1], [CITY1] [PINCODE1]"),
        ("Old Market Road 14, near big banyan tree, 560 038", "[ADDRESS1], near [LANDMARK1], [PINCODE1]"),
        ("i shifted to 12/4 lake view apartments, 2nd floor, come friday after 6",
         "i shifted to [ADDRESS1], come friday after 6"),
        ("मकान 12, गांधी रोड, डाकघर के पास, पिनकोड ४०००१४", "[ADDRESS1], [LANDMARK1] के पास, पिनकोड [PINCODE1]"),
        ("வீடு 8, அண்ணா தெரு, பிள்ளையார் கோவில் அருகில், 600020", "[ADDRESS1], [LANDMARK1] அருகில், [PINCODE1]"),
        ("veedu 8 anna theru, murugan kovil pakkathula, 600020 naalai kaalai vaanga",
         "[ADDRESS1], [LANDMARK1] pakkathula, [PINCODE1] naalai kaalai vaanga"),
        ("B 702 Harmony heights, bus stop ke bilkul paas, 400050", "[ADDRESS1], [LANDMARK1] ke bilkul paas, [PINCODE1]"),
        ("Room 26, Chapel Lane, next to the old bakery", "[ADDRESS1], next to the [LANDMARK1]"),
        ("drop it at 31 Morning Star Society, Station Road", "drop it at [ADDRESS1]"),
        ("Flat 14, Bajirao Road, Shukrawar Peth 411002", "[ADDRESS1] [PINCODE1]"),
        ("Station Road, Kanpur", "[ADDRESS1], [CITY1]"),
        ("call me on +91 98765 43210 or 098765-43210", "call me on [PHONE1] or [PHONE2]"),
        ("my upi is someone@okbank", "my upi is [EMAIL1]"),
        ("leave it with Ramesh", "leave it with [UNKNOWN1]"),
    ],
)  # fmt: skip
def test_hidden_even_when_it_is_written_badly(text, shown):
    assert mask(text).text == shown


@pytest.mark.parametrize(
    "text",
    [
        "House no is missing", "ghar pe nahi tha", "mere paas cash nahi hai", "bhai ke paas cash hai",
        "landmark nahi hai bhaiya", "25 tareekh ko, 6 baje ke baad", "26th ko aana", "come between 5 and 7 pm",
        "2-3 din baad", "give me 20% off or Rs 100 cashback", "₹399 ready hai", "2", "pleaseee come tomorrow",
        "2moro morning", "tmw or tmrrw", "something came up, make it Tuesday", "24/12 afternoon", "after lunch, 3ish", "23ஆம் தேதி காலைல வாங்க", "लैंडमार्क कोई नहीं है", "naalanniku mathiyam vaanga",
        "aaj raat 8 baje ke aaspaas", "address me koi galti nahi hai", "unsubscribe me", "பார்சல் அதே அட்ரஸுக்கு வேணும்",
        "परसों सुबह 10 बजे ले आइए", "நாளைக்கு காலை 9 மணிக்கு வாங்க", "naalai kaalai vaanga",
    ],
)  # fmt: skip
def test_everyday_messages_stay_readable(text):
    assert mask(text).text == text


def test_the_ai_can_read_every_word_that_our_own_lists_know():
    """If the mask hides "naalanniku", the AI takes it for a city. Tamil letters are left out, those lists hold only word stems."""
    days = {word for name, words in WORDS.items() if name not in ("place", "address") for word in words.split()}
    known = days | rules.YES | rules.NO | rules.STOP | rules.THANKS | rules.POLITE | rules.DELIVER
    hidden = {word for word in known if re.fullmatch(r"[a-z]+|[\u0900-\u097f]+", word) and mask(word).text != word}
    assert not hidden


def test_a_house_number_that_looks_like_a_date_is_hidden():
    assert mask("12/3 Kalbadevi road").text == "[ADDRESS1]"


def test_hindi_and_tamil_digits_become_ours():
    assert mask("पिनकोड ४०००१४").hidden == {"[PINCODE1]": "400014"}


def test_typing_mistakes_are_corrected():
    assert mask("come in the evning").text == "come in the evening"


def test_a_misspelled_month_does_not_get_into_the_address():
    masked = mask("28 decemeber durga mandir ratu road side aajayiega shaam me")
    assert masked.text == "28 december [ADDRESS1] side aajayiega shaam me"
    assert masked.hidden == {"[ADDRESS1]": "durga mandir ratu road"}
    assert mask("12 Novelty Road").hidden == {"[ADDRESS1]": "12 Novelty Road"}  # a street, not November


@pytest.mark.parametrize(
    "street, there",
    [
        ("durga mandir ratu road side", True), ("House 4, St Mary School, Civil Lines", True), ("शिव मंदिर, गांधी रोड", True),
        ("12 anna theru murugan kovil", True), ("14 Old Temple Street", False), ("House 12, Temple View", False), ("Rosewood, Temple View", False),
        ("hanuman mandir marg", False), ("Flat 302, Shanti Apartments", False), ("House 12 school lane", False), ("", False),
    ],
)  # fmt: skip
def test_a_landmark_without_a_word_like_near(street, there):
    assert has_landmark(street) == there


def test_the_real_text_comes_back():
    masked = mask("Flat 12\nRose Villa, near SBI ATM, 400021")
    assert restore("[ADDRESS1] | [LANDMARK1] | [PINCODE1] | [ADDRESS9]", masked.hidden) == (
        "Flat 12, Rose Villa | SBI ATM | 400021 | [ADDRESS9]"
    )


@pytest.mark.parametrize(
    "text, language",
    [
        ("Sorry bhaiya, I was not at home, come tomorrow", "en"), ("tomorrow evening ko aa jana bhaiya", "hinglish"),
        ("haan", "hinglish"), ("naalaikku evening vaanga", "ta"), ("கொஞ்சம் late ஆகும்", "ta"), ("कल आना", "hi"),
        ("OK", None), ("STOP", None), ("yes", None), ("Flat 302, near SBI ATM, 400021", None), ("👍", None),
        ("రేపు రండి", "other"), ("মাল কাল আনবেন", "other"), ("उद्या सकाळी या, मला पाहिजे", "other"),
    ],
)  # fmt: skip
def test_language(text, language):
    assert detect_language(text) == language


# Found on 26 December, when we played the jury


@pytest.mark.parametrize(
    "text, shown",
    [
        ("my number is nine eight seven six five four three two one zero", "my number is [PHONE1]"),
        ("nau aath saat chhe paanch chaar teen do ek shunya pe call karo", "[PHONE1] pe call karo"),
        ("nine double eight seven six five four three two one", "[PHONE1]"),
        ("नौ आठ सात छह पाँच चार तीन दो एक शून्य", "[PHONE1]"),
        ("ஒன்பது எட்டு ஏழு ஆறு ஐந்து நான்கு மூன்று இரண்டு ஒன்று பூஜ்யம்", "[PHONE1]"),
        ("pincode is four zero zero zero five zero", "pincode is [PINCODE1]"),
        ("ek do teen din baad aana", "ek do teen din baad aana"),
    ],
)
def test_a_number_in_words_is_hidden_too(text, shown):
    assert mask(text).text == shown


def test_a_pincode_in_words_comes_back_in_digits():
    assert mask("four zero zero zero five zero").hidden == {"[PINCODE1]": "400050"}


def test_the_ai_can_see_that_a_customer_swears():
    for text in [
        "madarchod",
        "bhenchod STOP",
        "fuck off",
        "you bastards",
        "मादरचोद",
        "भोसड़ी के",
        "போடா நாயே",
        "poda loosu payale",
    ]:
        assert mask(text).text == text


def test_no_word_is_both_an_insult_and_a_name_in_the_client_data():
    names = {part.lower() for event in read("ndr_events.jsonl") for part in event["customer"]["name"].split()}
    assert not [name for name in names if rules.read_roughly(name, mask(name)).manner == "abusive"]
