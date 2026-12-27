"""Reading messages with word lists, without AI."""

import pytest

from app.masking import mask
from app.rules import (
    MENTIONS,
    corrected_number,
    insists,
    mentions,
    number_in,
    read_roughly,
    read_simple,
    says_stop,
    way_to_pay,
)


@pytest.mark.parametrize(
    "text, answer",
    [
        ("Yes, correct", "yes"), ("ok bhaiya", "yes"), ("Haan sahi hai", "yes"), ("haanji 🙏", "yes"),
        ("हाँ, सही है", "yes"), ("ஆம், சரி", "yes"), ("ஆமாங்க", "yes"), ("கரெக்ட்", "yes"), ("aamanga", "yes"), ("yess", "yes"), ("ha ji pakka", "yes"), ("aamam sari", "yes"), ("👍🏽", "yes"), ("OK!!!", "yes"),
        ("No", "no"), ("nahi ji", "no"), ("नहीं", "no"), ("இல்லை", "no"), ("👎", "no"),
    ],
)  # fmt: skip
def test_a_plain_yes_or_no_needs_no_ai(text, answer):
    form = read_simple(text, "confirm")
    assert form.answer == answer and not form.wants and not form.days


@pytest.mark.parametrize(
    "text", ["स्टॉप", "ஸ்டாப்", "unsubscribe", "STOP", "stop", "Stop.", "STOP please", "please stop now"]
)
def test_stop(text):
    assert read_simple(text, "day").wants == ["stop_messages"]


@pytest.mark.parametrize(
    "text, day, slot",
    [
        ("kal shaam", "tomorrow", "evening"), ("haan, parso subah aana", "day_after_tomorrow", "morning"),
        ("tomorrow morning please", "tomorrow", "morning"), ("friday evening", "friday", "evening"),
        ("kal shaam 7 baje ke baad aa jana", "tomorrow", "evening"), ("kal subah 7 baje aana", "tomorrow", "morning"),
        ("कल शाम छह बजे के बाद आइए", "tomorrow", "evening"), ("sevvai kizhamai kaalaila vaanga", "tuesday", "morning"),
        ("कल शाम को", "tomorrow", "evening"), ("நாளை காலை வாங்க", "tomorrow", "morning"),
    ],
)  # fmt: skip
def test_a_day_and_a_time_need_no_ai(text, day, slot):
    form = read_simple(text, "day")
    assert ([day.means for day in form.days], form.slot, form.wants) == ([day], slot, ["delivery"])


@pytest.mark.parametrize(
    "text",
    [
        "kal nahi", "not tomorrow", "no, tomorrow", "nahi, kal shaam ko", "kal shaam ko mat aana", "kal shaam aaye the", "yes but give me 10% off",
        "kal jana hai", "kal shaam 7 baje jana hai", "कल शाम को जाना है", "parso ke baad aana", "kal shaam 7 baje aana tha",
        "haan nahi", "don't stop the delivery", "bus stop ke paas", "stop wasting my time", "kab aayega", "", "...",
    ],
)  # fmt: skip
def test_anything_less_clear_is_left_to_the_ai(text):
    assert read_simple(text, "day") is None


def test_thanks_is_only_a_yes_when_there_is_no_open_question():
    assert read_simple("thank you", "nothing").answer == "yes"
    assert read_simple("thank you", "confirm").answer == "none"


def test_an_address_that_is_not_right():
    text = "pata sahi nahi hai"
    assert read_roughly(text, mask(text)).wants == []


@pytest.mark.parametrize("text, number", [("2", 2), (" 2. ", 2), ("२", 2), ("25", None), ("two", None), ("", None)])
def test_a_number_from_our_list(text, number):
    assert number_in(text) == number


@pytest.mark.parametrize(
    "text, want",
    [
        ("I never ordered this", "return"), ("mujhe nahi chahiye, cancel karo", "return"), ("வேண்டாம்", "return"),
        ("UPI se pay kar sakta hoon?", "pay_online"), ("ऑनलाइन लिंक भेजो", "pay_online"), ("ஆன்லைனில் செலுத்தலாமா?", "pay_online"),
        ("please stop messaging me", "stop_messages"), ("I want to talk to a human", "person"),
        ("give me a discount", "money_off"), ("Unsubscribe me", "stop_messages"), ("pata sahi hai", "same_address"),
    ],
)  # fmt: skip
def test_without_ai_we_still_understand_the_main_wishes(text, want):
    assert want in read_roughly(text, mask(text)).wants


def test_without_ai_the_address_comes_from_the_masking():
    text = "Address galat hai. Flat 302, Shanti Apartments, SBI ATM ke paas, pincode 400021"
    address = read_roughly(text, mask(text)).address
    assert (address.line1, address.landmark, address.pincode) == ("[ADDRESS1]", "[LANDMARK1]", "[PINCODE1]")


@pytest.mark.parametrize(
    "text", ["no problem, that works too", "thats the one", "seri pannidunga", "जी हाँ ले जाइए", "koi baat nahi"]
)
def test_agreeing_in_other_words(text):
    assert read_roughly(text, mask(text)).answer == "yes"


@pytest.mark.parametrize(
    "text", ["haan par time change karna hai", "ஆமா ஆனா காலைல வேண்டாம், சாயங்காலம் வாங்க", "yes, but not there"]
)
def test_yes_but_is_not_a_yes(text):
    form = read_roughly(text, mask(text))
    assert form.answer == "no" and "return" not in form.wants


@pytest.mark.parametrize(
    "text, stop",
    [
        ("Stop messaging me, you idiots", True), ("STOP!! useless people", True), ("message band karo gadhe", True),
        ("मुझे मैसेज मत भेजो", True), ("મને હવે કોઈ મેસેજ ના મોકલો", True), ("ದಯವಿಟ್ಟು ಮೆಸೇಜ್ ಕಳಿಸಬೇಡಿ", True),
        ("मला मेसेज पाठवू नका", True), ("আর মেসেজ পাঠাবেন না", True),
        ("message anuppaadheenga", True), ("inimel message anuppatheenga", True), ("msg anupadinga", True), ("message panna vendaam", True),
        ("message anuppunga", False), ("message panna venum", False), ("message anuppidunga", False), ("message anuppa theriyala", False),
        ("stop wasting my time", False), ("pagal ho kya, baar baar message kyun", False), ("bus stop ke paas", False), ("opposite the bus stop", False),
        ("મને મેસેજ મળ્યો", False), ("dont stop the delivery", False),
        ("please don’t stop", False), ("bring it to the last stop", False), ("you call non-stop!", False),
        ("please stop.", True), ("bus stop ke paas nahi aana, STOP", True),
        ("your driver didn't stop", False), ("where did he stop?", False), ("he won't stop!", False),
        ("is there a pickup stop?", False), ("is my parcel at main stop?", False), ("the van didn’t stop.", False),
        ("stop", True), ("ok, stop", True), ("bas karo, stop!", True), ("bhenchod stop", True),
        ("mujhe nahi chahiye STOP", True), ("I told you to STOP.", True),
        ("drop it at the bus STOP", False), ("please don't STOP!", False),
    ],
)  # fmt: skip
def test_only_a_real_stop_is_a_stop(text, stop):
    assert says_stop(text) == stop


@pytest.mark.parametrize(
    "text, sure",
    [
        ("no, take it back", True), ("We don’t want it. Return it please", True), ("I never ordered this!!", True),
        ("nobody here ordered it, take it back", True), ("nahi, nahi chahiye", True), ("maine order nahi kiya, wapas le jao", True),
        ("नहीं चाहिए, वापस ले जाइए", True), ("வேண்டாம், திருப்பி அனுப்புங்கள்", True), ("thiruppi anuppunga", True),
        ("no, don't take it back", False), ("take it back?", False), ("take it back. no", False), ("no return", False),
        ("I don't want it back", False), ("I don't want to return it", False), ("I did not order it, my brother did", False),
        ("let me ask my brother before you return it", False), ("take it back and bring a red one", False),
        ("nahi nahi chahiye", False), ("nahi nahi, chahiye", False), ("nahi le jao", False), ("wapas mat le jao", False),
        ("नहीं नहीं चाहिए", False), ("नहीं ले जाओ", False), ("வேண்டாம்", False), ("திருப்பி அனுப்ப வேண்டாம்", False), ("no", False),
    ],
)  # fmt: skip
def test_insisting_on_the_return_counts_only_if_we_know_every_word(text, sure):
    form = read_simple(text, "confirm_return")
    assert insists(text) == sure == (form is not None and form.answer == "yes")


def test_insisting_means_nothing_at_other_questions():
    assert read_simple("no, take it back", "deliver_or_return") is None  # so the AI reads it


@pytest.mark.parametrize(
    "text, only_the_return",
    [
        ("stop the return", True), ("Please STOP my return", True), ("return stop karo", True), ("stop return", True),
        ("return ko stop kar do", True), ("रिटर्न स्टॉप करो", True),
        ("STOP return it", False), ("STOP. return it", False), ("return it and stop messaging me", False),
    ],
)  # fmt: skip
def test_stop_the_return_is_about_the_parcel(text, only_the_return):
    assert mentions(text, "stop_the_return") == only_the_return


@pytest.mark.parametrize(
    "text, line1",
    [
        ("it is 72, not 27", "Flat 72, Tilak Road 5"), ("72 नंबर है, 27 नहीं", "Flat 72, Tilak Road 5"),
        ("it is 72", None), ("not 99, it is 72", None), ("come between 5 and 7", None),
    ],
)  # fmt: skip
def test_a_corrected_house_number_keeps_the_street(text, line1):
    assert corrected_number("Flat 27, Tilak Road 5", text) == line1


@pytest.mark.parametrize(
    "text, way",
    [
        ("cash nahi hai abhi, upi se kar du?", "pay_online"), ("nahi cash nahi hai, card se de dunga", "pay_online"),
        ("नकद नहीं है, यूपीआई से दे दूँ?", "pay_online"), ("कैश अभी नहीं है ऑनलाइन कर दूँ", "pay_online"),
        ("I don't have cash, can I pay by UPI?", "pay_online"), ("no cash. gpay ok?", "pay_online"),
        ("cash illa, gpay pannalaama?", "pay_online"), ("பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "pay_online"),
        ("cash abhi ready nahi hai upi se kar du", "pay_online"), ("cash not ready, card?", None),
        ("upi nahi hai, cash dunga", "pay_cash"), ("upi nahi hai cash dunga", "pay_cash"),
        ("online nahi, cash hi dunga", "pay_cash"), ("no UPI, I will pay cash", "pay_cash"),
        ("I'll pay cash not upi", "pay_cash"), ("nahi, cash hi dunga. upi nahi chalta", "pay_cash"),
        ("abhi cash nahi hai, kal cash dunga, upi nahi hai", "pay_cash"),
        # Nothing is clear, so the AI decides
        ("cash nahi hai", None), ("cash nahi hai abhi, kal shaam ko lana", None), ("upi se kar du?", None),
        ("cash nahi hai, upi bhi nahi hai", None), ("I don't have cash or UPI", None), ("cash or upi, both fine", None),
        ("maine online order kiya tha, cash nahi hai", None), ("cashback nahi mila, upi se kiya tha", None),
    ],
)  # fmt: skip
def test_which_way_to_pay_is_left(text, way):
    assert way_to_pay(text) == way


@pytest.mark.parametrize(
    "text, want",
    [
        ("Wrong number, I am not this person", "person"), ("galat number hai bhai", "person"), ("call me", "person"),
        ("don't call me", None), ("my number is wrong in your app", None),
        ("who ordered this? what's inside?", "parcel_details"), ("what is it?", "parcel_details"),
        ("kisne order kiya hai ye", "parcel_details"), ("ये किसने मँगाया?", "parcel_details"), ("யார் ஆர்டர் செய்தது?", "parcel_details"),
        ("I ordered this", None), ("what time is it coming", None),
        ("I already paid online when I ordered!", "already_paid"), ("मैंने तो पहले ही पैसे दे दिए थे", "already_paid"),
        ("paise toh order karte time hi de diye the", "already_paid"), ("payment ho gaya hai", "already_paid"),
        ("I will pay online now", None), ("I have not paid yet", None), ("payment kaise karu", None),
        ("paise maine bhai ko de diye hain, kal aa jao", None),
    ],
)  # fmt: skip
def test_what_the_ai_has_no_word_for_or_often_misses(text, want):
    assert [each for each in MENTIONS if mentions(text, each)] == ([want] if want else [])
