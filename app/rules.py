"""Reads a message with word lists, without any AI.

read_simple   for messages that need no AI, such as "yes", "STOP" or "kal shaam". It returns a form
              only if it knows every single word.
read_roughly  the last resort when both AI services are down. It may miss things, and it takes "ok, wait" for
              a yes. So a return needs more than that, see _correct in chat.py. It also has a second look at
              messages in which the AI found nothing, but there its yes does not count.
"""

import re

from app.dates import find_days, find_slot, time_words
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
BYE = set("bye goodbye namaste namaskar alvida नमस्ते नमस्कार बाय अलविदा".split())
HAAN = set("yes yeah haan haanji हाँ हां हा".split())
STOP = set("stop unsubscribe स्टॉप ஸ்டாப்".split())
NO = set("no nope nah not nahi nahin nai नहीं नही இல்லை இல்ல illai illa 👎 ❌".split())
THANKS = set("thanks thank thankyou thx ty shukriya dhanyavad dhanyavaad धन्यवाद शुक्रिया நன்றி nandri 🙏".split())
POLITE = set(
    "please pls plz you u sir madam ma'am bhai bhaiya bhaiyya ji hai h it is that that's its it's this the all now "
    "ab bas yahi wahi dhan dhaan thaan thaane है जी भाई भैया सर कृपया यह ये यही वही अब बस இது அது அதுதான் தான் தயவுசெய்து".split()
)
DELIVER = set(
    "deliver delivery send bring come at in on by me mein mai ko ke ka tak come aana aao aa jao jana lana lao le "
    "aaiye aaiyega jaiye jaana "
    "bhejo bhej do dena dijiye karo kar kardo karna deliver chahiye parcel order "
    "को में पर तक आना आओ आइए आ जाओ जाइए जाना लाना ले भेजो भेज दो देना दीजिए दें करो कर करना डिलीवरी डिलीवर पार्सल चाहिए "
    "வாங்க வாருங்கள் வரவும் வாங்கள் அனுப்புங்கள் கொண்டு டெலிவரி பார்சல் செய்யுங்கள் பண்ணுங்க "
    "vaanga kizhamai kilamai".split()
)
LEAVE = set("jana jaana jaiye jao जाना जाइए जाओ".split())  # "kal jana hai": they go away. But "aa jana" means come

# How each wish starts, in any language. "cancel" also finds "cancelled".
PHRASES = {
    "stop_messages": (
        "stop messag", "stop sending", "stop texting", "dont message", "unsubscribe", "opt out", "message mat",
        "msg mat", "message band", "msg band", "message bhejna band", "bhejna band", "do not message", "dont text",
        "do not text", "dont send me message", "no more message", "message nahi chahiye", "msg nahi chahiye",
        "do not contact me", "dont contact me", "never contact me again", "remove my number", "delete my number",
        # "Do not send me messages" in Tamil with Latin letters. Everybody spells it differently, see no_messages.
        *(f"{word} {dont}" for word in ("message", "msg", "sms") for dont in (
            "pannadh", "pannath", "panna venda", "anuppadh", "anuppathe", "anuppathi", "anuppade", "anuppadi", "anuppa venda", "venda",
        )),
        "மெசேஜ் பண்ணாதீ", "मैसेज मत", "मैसेज बंद", "मैसेज भेजना बंद", "मैसेज नहीं चाहिए", "संदेश मत", "மெசேஜ் அனுப்பாதீ", "மெசேஜ் அனுப்ப வேண்டாம்",
        "மெசேஜ் வேண்டாம்", "மெசேஜ் அனுப்பாதே",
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
SWEARING = (
    "fuck", "bastard", "asshole", "bullshit", "madarchod", "maderchod", "bhenchod", "behenchod", "bhnchod", "chutiy", "bhosdi",
    "bhosadi", "gandu", "harami", "haramkhor", "haramza", "मादरचोद", "बहनचोद", "भेनचोद", "चूतिय", "भोसड़ी", "हराम", "भाड़ में",
    "நாயே", "போடா", "லூசு", "தேவிடியா", "loosu", "thevidiya",
)  # fmt: skip
ABUSE = (
    "idiot", "useless", "stupid", "worst", "go to hell", "wasting my time", "bekaar", "bekar", "pagal", "dimaag mat",
    "dimag mat", "pareshan mat", "बेकार", "पागल", "परेशान मत", "दिमाग", "பயனற்ற", "தொல்லை", "முட்டாள்",
    *SWEARING,
)  # fmt: skip

# "Your driver didn't stop" and "the last stop" are no opt-out, and an opt-out cannot be undone. So a small "stop" needs
# nothing before it, or one of these words, or an insult. STOP in capitals is how we write it ourselves.
OTHER_STOPS = set("bus metro auto train last next first the dont not never cant didnt doesnt wont wouldnt non-".split())
HELLO = set("हैलो हेलो हलो हेल्लो hello hallo helo halo क्या kya जी".split())  # on a call: I did not hear you
BEFORE_STOP = set("please plz pls kindly just now and so ok okay no nahi bas bhai yaar sir ab abhi said off".split())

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

# "Shall we send it back?" "No, we don't want it, take it back." If they insist, we do not argue, says the client. But
# "no, don't take it back" has almost the same words. So the whole message must be made of these parts.
BEFORE_IT = (
    "no|nope|nah|yes|ok|okay|please|pls|plz|just|we|i|i said|i told you|sir|parcel|nahi|nahin|haan|ji|bhai|bola na|mujhe|humein|"
    "hamein|hume|maine|ise|isko|नहीं|हाँ|जी|भाई|मुझे|हमें|मैंने|इसे|இல்லை|வேண்டாம்|எனக்கு|illai|vendam|venda|enakku"
)
TAKE_IT_BACK = (
    r"(?:take|send) (?:it|this|that|the parcel) back|take it away|return (?:it|this|that|the parcel)"
    r"|(?:dont|do not) (?:want|need) (?:it|this|that|the parcel)(?: anymore)?|(?:never|didnt|did not) order(?:ed)? (?:it|this|that)"
    r"|(?:nobody|no one)(?: here| at home)? ordered (?:it|this|that)|order nahin? kiya|ऑर्डर नहीं किया"
    # "Nahi nahi chahiye" can mean "no no, I want it", and "nahi le jao" can mean "don't take it". With a comma it is clear.
    r"|(?<!nahi )(?<!nahin )(?:nahin? chahiye|(?:[wv]a+p[ai]s )?le (?:jao|jaiye|jaye)"
    r"|[wv]a+p[ai]s (?:karo|kar do|kar dijiye|bhejo|bhej do|bhej dijiye)|return (?:karo|kar do|kar dijiye))"
    r"|(?<!नहीं )(?:नहीं चाहिए|(?:वापस )?ले (?:जाओ|जाइए|जाइये)|वापस (?:करो|कर दो|कर दीजिए|भेजो|भेज दो|भेज दीजिए))"
    r"|(?:திருப்பி )?(?:எடுத்துக்கோங்க|எடுத்துட்டு போங்க|எடுத்துட்டு போயிடுங்க)"
    r"|திருப்பி (?:அனுப்புங்கள்|அனுப்புங்க|அனுப்பிடுங்க)|thiruppi (?:anuppunga|anupunga|anuppidunga)|(?:thirumba |thiruppi )?eduthukonga"
)
AFTER_IT = "please|pls|plz|sir|thanks|now|bhai|ji|na|ok"
INSISTS = re.compile(f"(?:(?:(?:{BEFORE_IT}|,) )*(?:{TAKE_IT_BACK}) )+(?:(?:{AFTER_IT}|,) )*")

# The AI has no word for the last two, and often takes the first two for something else. Teaching it more words made it
# read older chats worse (135 of 140 right instead of 139), so we look for these ourselves.
MENTIONS = {
    "person": re.compile(  # we have the wrong person, or they want a call
        r"\bwrong (?:number|person)\b|\bgalat number hai\b|(?<!not )(?<!dont )(?<!don't )\bcall me\b"
        r"|\bmujhe (?:call|phone) (?:karo|kijiye|kar)"
    ),
    "stop_the_return": re.compile(  # but not "STOP return it", which is both a STOP and a return
        r"\bstop (?:(?:the|this|my) )?return\b(?! (?:the|this|my|it)\b)|\breturn (?:ko )?stop\b|रिटर्न (?:को )?स्टॉप"
    ),
    "parcel_details": re.compile(  # what is inside, or who ordered it?
        r"\bwho (?:has )?ordered\b|\bwhose (?:name|parcel|order)|\bwhat(?:'?s| is) (?:inside|in it|in this|in the parcel|it)\b"
        r"|\bkis ?ne (?:\S+ )?(?:order|manga)|\bkiske naam|\bkya hai (?:is|iss) ?(?:me|mein|parcel)"
        r"|किसने|किसके नाम|யார் ஆர்டர்|யார் பெயர|\byaar order"
    ),
    "already_paid": re.compile(  # but not "I gave the money to my brother"
        r"\balready paid\b|\bpaid already\b|\bhave paid\b|\bpayment (?:already |pehle hi )?(?:ho gaya|kar diya|ho chuka)"
        r"|\bpaise\b(?:\s+\S+){0,6}?(?<! ko)\s+de diye\b|पैसे (?:\S+ ){0,6}दे दिए|पेमेंट (?:कर दिया|हो गया)|ஏற்கனவே பணம்"
    ),
}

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
    if asked == "anything_else" and words & BYE:
        return Form(answer="no")
    if asked == "confirm_return" and insists(text):
        return Form(answer="yes")

    days, slot = find_days(text), find_slot(text)
    # "Shaam 7 baje ke baad": the word already gives the time of day, so the clock time next to it is known too.
    said = [day.word for day in days] + (time_words(text) if slot else [])
    rest = words - {word for part in said for word in words_of(part)}
    yes, no, thanks = rest & YES, rest & NO, rest & THANKS
    if no:
        yes -= POLITE  # "ji" alone is a yes, but "nahi ji" is a no
    if yes and no or no and said or not (said or yes or no or thanks):
        return None  # "not tomorrow" and "no, tomorrow" look the same here, so the AI has to read it
    if rest - YES - NO - THANKS - POLITE - (DELIVER if said else set()):
        return None
    if words & LEAVE and not words & {"aa", "आ"}:
        return None
    if thanks and not yes and asked == "nothing":
        yes = thanks
    if asked == "anything_else":  # "ok" and "thank you" mean that they are finished, only "haan" asks for more
        yes, no = set() if thanks else yes & HAAN, True
    answer = "yes" if yes else "no" if no else "none"
    return Form(
        answer=answer,
        wants=["delivery"] if said else [],
        days=days,
        slot=slot[0] if slot else None,
        slot_word=slot[1] if slot else None,
    )


def insists(text: str) -> bool:
    """Is the whole message a "take it back" in other words, and no question?"""
    parts = [" ".join(words_of(part)).replace("'", "") for part in re.split(r"[.,;:!।\n]+", text)]
    return "?" not in text and INSISTS.fullmatch(" , ".join(filter(None, parts)) + " ") is not None


def says_stop(text: str) -> bool:
    """Does the message really ask for no more messages? "Stop wasting my time" does not."""
    as_written = text.replace("’", "").replace("'", "")
    plain = " " + " ".join(words_of(as_written))
    return (
        any(_is_for_us(*found) for found in re.findall(r"(\S*)\s*\b(stop)\s*(?:[^\w\s]|$)", as_written, re.IGNORECASE))
        or no_messages(plain)
        or any(word in text and any(no in text for no in never) for word, never in STOP_ELSEWHERE.items())
    )


def no_messages(plain: str) -> bool:
    """Is "do not send me messages" in it? A double letter counts as one: anuppaadheenga is anupadhenga."""
    short = _single_letters(plain)
    return any(f" {_single_letters(start)}" in short for start in PHRASES["stop_messages"])


def _single_letters(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", text)


def _is_for_us(before: str, stop: str) -> bool:
    before = before.lower()
    if before in OTHER_STOPS:
        return False
    said_to_us = not before or before in BEFORE_STOP or before[-1] in ".,!?;:।" or before.startswith(SWEARING)
    return stop == "STOP" or said_to_us


# "Kal dopahar tak nahi le paunga", "kal tak ghar par nahi hu": what stands before "tak" is when we must not come.
# But not "kal tak bhej do" (send it by tomorrow) and not "kal tak nahi bhej sakte?" (can't you send it by then).
AWAY_UNTIL = re.compile(
    r"(?:तक|\btak)\b[^।.!?\n]{0,40}?(?:"
    r"(?:नहीं|नही|\b(?:nahi|nahin|nhi)\b)[^।.!?\n]{0,20}?(?:ू[ंँ]गा|ू[ंँ]गी|ऊ[ंँ]गा|ऊ[ंँ]गी|हू[ंँ]|सकता|सकती|ung[ai]\b|\bhu|\bhoon|sakt[ai]\b)"
    r"|busy|बिजी|बिज़ी|bahar|बाहर)",
    re.IGNORECASE,
)


def mentions(text: str, want: str) -> bool:
    return MENTIONS[want].search(text.lower().replace("’", "'")) is not None


def asks_for_person(text: str) -> bool:
    plain = " " + " ".join(words_of(text))
    return any(f" {start}" in plain for start in PHRASES["person"])


def swears(text: str) -> bool:
    plain = " " + " ".join(words_of(text))
    return any(f" {start}" in plain for start in SWEARING)


def is_rude(text: str) -> bool:
    """Is an insult in it, also a mild one such as "useless"?"""
    plain = " " + " ".join(word.replace("'", "") for word in words_of(text))
    return any(f" {start}" in plain for start in ABUSE)


def says_hello(text: str) -> bool:
    """ "Hello?" or "What?" on a call: they did not hear us. Only these words, and nothing else with them."""
    words = words_of(text)
    return bool(words) and words != ["जी"] and all(word in HELLO for word in words)


def says_no_calls(text: str) -> bool:
    """ "Do not call me", said on a call. In a chat it means less: please write, but do not call."""
    plain = f" {' '.join(words_of(text))} ".replace("\u093c", "")
    return re.search(r" (कॉल|फोन|call|phone) (मत|ना|नहीं) (कर|कीजिए|do)", plain) is not None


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
    if no_messages(plain) and "stop_messages" not in wants:
        wants.append("stop_messages")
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
        manner="abusive" if is_rude(text) else "normal",
    )
