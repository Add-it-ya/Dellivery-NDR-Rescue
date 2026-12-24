"""Reads a message with word lists, without any AI.

read_simple   for messages that need no AI, such as "yes", "STOP" or "kal shaam". It returns a form
              only if it knows every single word.
read_roughly  the last resort when both AI services are down. It may miss things, but it cannot do
              harm, because the customer always confirms before we save anything. It also has a second
              look at messages in which the AI found nothing.
"""

import re

from app.dates import find_days, find_slot
from app.form import Address, Form
from app.masking import NATIVE_DIGITS, Masked
from app.replies import promises_money

YES = set(
    "yes yess yesss yeah yea yep yup y ok okk okay okey okie oki k sure correct right fine good great confirm confirmed "
    "agreed done perfect haan han hn haa ha haanji hanji ji sahi theek thik tik thk bilkul pakka zaroor zarur "
    "हाँ हां हा जी सही ठीक बिल्कुल बिलकुल ओके पक्का ज़रूर जरूर "
    "ஆம் ஆமாம் ஆமா ஆமாங்க சரி சரிங்க சரிதான் ஓகே ஓகேங்க கரெக்ட் "
    "aam aama aamam amam aamanga amanga seri sari seringa saringa paravala paravaillai 👍 👌 ✅".split()
)
STOP = set("stop unsubscribe स्टॉप ஸ்டாப்".split())
NO = set("no nope nah not nahi nahin nai नहीं नही இல்லை இல்ல illai illa 👎 ❌".split())
THANKS = set("thanks thank thankyou thx ty shukriya dhanyavad dhanyavaad धन्यवाद शुक्रिया நன்றி nandri 🙏".split())
POLITE = set(
    "please pls plz you u sir madam ma'am bhai bhaiya bhaiyya ji hai h it is that that's its it's this the all now "
    "ab bas yahi wahi dhan dhaan thaan thaane है जी भाई भैया सर कृपया यह ये यही वही अब बस இது அது அதுதான் தான் தயவுசெய்து".split()
)
DELIVER = set(
    "deliver delivery send bring come at in on by me mein mai ko ke ka tak come aana aao aa jao jana lana lao le "
    "bhejo bhej do dena dijiye karo kar kardo karna deliver chahiye parcel order "
    "को में पर तक आना आओ आइए आ जाओ जाइए लाना ले भेजो भेज दो देना दीजिए दें करो कर करना डिलीवरी डिलीवर पार्सल चाहिए "
    "வாங்க வாருங்கள் வரவும் வாங்கள் அனுப்புங்கள் கொண்டு டெலிவரி பார்சல் செய்யுங்கள் பண்ணுங்க".split()
)

# How each wish starts, in any language. "cancel" also finds "cancelled".
PHRASES = {
    "stop_messages": (
        "stop messag", "stop sending", "stop texting", "dont message", "unsubscribe", "opt out", "message mat",
        "msg mat", "message band", "msg band", "message bhejna band", "bhejna band", "do not message", "dont text",
        "do not text", "dont send me message", "no more message", "message nahi chahiye", "msg nahi chahiye",
        "मैसेज मत", "मैसेज बंद", "मैसेज भेजना बंद", "मैसेज नहीं चाहिए", "संदेश मत", "மெசேஜ் அனுப்பாதீ", "மெசேஜ் அனுப்ப வேண்டாம்",
        "மெசேஜ் வேண்டாம்", "message anuppadh", "message anupadh", "message vendam", "message venda",
    ),
    "return": (
        "never ordered", "not order", "didnt order", "did not order", "cancel", "return", "dont want", "not want",
        "no longer", "take it back", "send it back", "order nahi", "order hi nahi", "nahi chahiye", "nahin chahiye",
        "wapas", "vapas", "ऑर्डर नहीं", "ऑर्डर ही नहीं", "नहीं चाहिए", "वापस", "कैंसिल", "ஆர்டர் செய்யவில்லை",
        "வேண்டா", "திருப்பி", "ரத்து", "vendam", "venda",
    ),
    "same_address": (
        "same address", "address is correct", "address is right", "address correct", "address sahi", "address theek", "pata sahi",
        "ellam correct", "adhe address", "पता सही", "वही पता", "முகவரி சரி", "அதே முகவரி",
    ),
    "pay_online": (
        "online", "upi", "gpay", "google pay", "phonepe", "paytm", "payment link", "ऑनलाइन", "यूपीआई", "ஆன்லைன", "யுபிஐ",
    ),
    "person": (
        "talk to", "speak to", "human", "real person", "agent", "customer care", "baat karni", "baat karao",
        "बात करनी", "बात कराओ", "மனிதர", "பேச வேண்டும்",
    ),
}  # fmt: skip
ABUSE = (
    "idiot", "useless", "stupid", "worst", "go to hell", "wasting my time", "bekaar", "bekar", "pagal", "dimaag mat",
    "dimag mat", "pareshan mat", "बेकार", "पागल", "परेशान मत", "दिमाग", "பயனற்ற", "தொல்லை", "முட்டாள்",
)  # fmt: skip

# "No more messages" in languages that we do not speak: the word for message, and one of the words for "do not send".
STOP_ELSEWHERE = {
    "मेसेज": ("नका", "नको", "बंद"),  # Marathi
    "મેસેજ": ("ના મોકલ", "ન મોકલ", "નહીં મોકલ", "નહિ મોકલ", "બંધ"),  # Gujarati
    "মেসেজ": ("পাঠাবেন না", "পাঠিও না", "পাঠাবে না", "বন্ধ"),  # Bengali
    "మెసేజ్": ("వద్దు", "పంపకండి", "పంపవద్దు", "ఆపండి"),  # Telugu
    "ಮೆಸೇಜ್": ("ಬೇಡ", "ನಿಲ್ಲಿಸಿ"),  # Kannada
    "മെസേജ്": ("വേണ്ട", "അയക്കരുത്", "നിർത്ത"),  # Malayalam
    "ਮੈਸੇਜ": ("ਨਾ ਭੇਜ", "ਬੰਦ"),  # Punjabi
}
BUT = set(
    "but however except par lekin magar change badal badalna लेकिन मगर पर बदल बदलना ஆனா ஆனால் aana aanal maathunga மாத்துங்க".split()
)
AGREED = (
    "no problem", "no issue", "no worries", "koi baat nahi", "thats the one", "thats it", "that works", "go ahead",
)  # fmt: skip

# "Cash nahi hai, UPI se kar du?": what do they have, and what not? See way_to_pay.
CASH = set("cash nakad नकद कैश பணம் கேஷ் panam".split())
ONLINE = (
    "online", "upi", "gpay", "google", "phonepe", "paytm", "card", "ऑनलाइन", "यूपीआई", "जीपे", "कार्ड", "ஆன்லைன", "யுபிஐ",
    "ஜிபே", "கார்ட",
)  # fmt: skip
NO_AFTER = NO - {"no", "nope", "nah", "not"}  # "cash nahi", "cash illa". But "cash not UPI" has cash
NO_BEFORE = set("no not dont didnt havent never without".split())  # "no cash"
BETWEEN = set(  # words that can stand between the two, as in "I don't have any cash"
    "have any got carry the my much enough ready want to pay abhi ab toh bhi hi mere paas अभी तो भी ही मेरे पास "
    "ippo kaila kaiyila இப்போ கையில்".split()
)


def words_of(text: str) -> list[str]:
    """Split at spaces and punctuation. Python's own \\w breaks Hindi and Tamil words apart."""
    text = re.sub(r"[\U0001F3FB-\U0001F3FF\uFE0F]", "", text.lower().replace("’", "'"))  # skin colours of emojis
    text = re.sub(r"([\U0001F300-\U0001FAFF\u2700-\u27BF])", r" \1 ", text)
    return [word for word in re.split(r"[\s.,;:!?।\"()\[\]/*-]+", text) if word]


def number_in(text: str) -> int | None:
    """The number if the message is only a number from a list, such as "2" or "2."."""
    text = text.strip().rstrip(".)")
    return int(text) if len(text) == 1 and text.isdecimal() else None


def read_simple(text: str, asked: str) -> Form | None:
    words = set(words_of(text))
    if words & STOP and words <= STOP | POLITE:
        return Form(wants=["stop_messages"])
    if words == {"team"}:
        return Form(wants=["person"])

    days, slot = find_days(text), find_slot(text)
    said = [day.word for day in days] + ([slot[1]] if slot else [])
    rest = words - {word for part in said for word in words_of(part)}
    yes, no, thanks = rest & YES, rest & NO, rest & THANKS
    if no:
        yes -= POLITE  # "ji" alone is a yes, but "nahi ji" is a no
    if yes and no or no and said or not (said or yes or no or thanks):
        return None  # "not tomorrow" and "no, tomorrow" look the same here, so the AI has to read it
    if rest - YES - NO - THANKS - POLITE - (DELIVER if said else set()):
        return None
    if thanks and not yes and asked == "nothing":
        yes = thanks
    answer = "yes" if yes else "no" if no else "none"
    return Form(
        answer=answer,
        wants=["delivery"] if said else [],
        days=days,
        slot=slot[0] if slot else None,
        slot_word=slot[1] if slot else None,
    )


def says_stop(text: str) -> bool:
    """Does the message really ask for no more messages? "Stop wasting my time" does not."""
    plain = " " + " ".join(words_of(text)).replace("'", "")
    return (
        re.search(r"(?<!bus )\bstop\s*(?:[^\w\s]|$)", text.lower()) is not None
        or any(f" {start}" in plain for start in PHRASES["stop_messages"])
        or any(word in text and any(no in text for no in never) for word, never in STOP_ELSEWHERE.items())
    )


def way_to_pay(text: str) -> str | None:
    """pay_online or pay_cash, if the message names both and says that they do not have one of them."""
    if "or" in words_of(text):
        return None  # "no cash or UPI" and "cash or UPI" need the AI
    cash, online = [], []  # for each time it is named: is it missing?
    for part in re.split(r"[.,;!?।\n]", text.replace("online order", "order")):
        words = [word.replace("'", "") for word in words_of(part)]
        words = [word for word in words if word not in BETWEEN]
        for before, word, after in zip(["", *words], words, [*words[1:], ""]):
            missing = before in NO_BEFORE or after in NO_AFTER
            if word in CASH:
                cash.append(missing)
            elif word.startswith(ONLINE):
                online.append(missing)
    if not cash or not online or all(cash) == all(online):
        return None
    return "pay_online" if all(cash) else "pay_cash"


def corrected_number(line1: str, text: str) -> str | None:
    """ "It is 72, not 27": the street line that we have, with the new number in it."""
    numbers = set(re.findall(r"\d+", text.translate(NATIVE_DIGITS)))
    old = numbers & set(re.findall(r"\d+", line1))
    if len(numbers) != 2 or len(old) != 1 or not NO & set(words_of(text)):
        return None
    return re.sub(rf"(?<!\d){old.pop()}(?!\d)", (numbers - set(re.findall(r"\d+", line1))).pop(), line1)


def read_roughly(text: str, masked: Masked) -> Form:
    words = [word.replace("'", "") for word in words_of(text)]
    plain = " " + " ".join(words)
    wants = [want for want, starts in PHRASES.items() if any(f" {start}" in plain for start in starts)]
    if promises_money(text):
        wants.append("money_off")
    # Masking has already found the address parts.
    kinds = {"line1": "[ADDRESS1]", "landmark": "[LANDMARK1]", "city": "[CITY1]", "pincode": "[PINCODE1]"}
    address = Address(**{part: mark for part, mark in kinds.items() if mark in masked.hidden})
    days, slot = find_days(text), find_slot(text)
    if NO & set(words):  # "pata sahi nahi hai"
        wants = [want for want in wants if want != "same_address"]
    if days or slot:  # "vendam" can also mean "not in the morning"
        wants = [want for want in wants if want != "return"]
    agreed = any(f" {start}" in plain for start in AGREED)  # "no problem" starts with a no
    said_yes = agreed or words[:1] and words[0] in YES
    said_no = not agreed and words[:1] and words[0] in NO or said_yes and BUT & set(words)  # "yes, but" saves nothing
    return Form(
        answer="no" if said_no else "yes" if said_yes else "none",
        wants=wants,
        days=days,
        slot=slot[0] if slot else None,
        slot_word=slot[1] if slot else None,
        address=address,
        manner="abusive" if any(f" {start}" in plain for start in ABUSE) else "normal",
    )
